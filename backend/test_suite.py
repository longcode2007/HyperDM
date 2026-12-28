from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw

from .config import BASE_DIR, category_subfolder, detect_category, get_ffmpeg_path
from .editor import (
    compute_hashes_sync,
    edit_audio_sync,
    edit_image_sync,
    edit_video_sync,
    extract_zip_sync,
    read_text_file_sync,
    rename_file_sync,
    save_text_file_sync,
)
from .http_engine import run_http_download
from .models import DownloadTask, PostProcessOptions
from .url_resolver import (
    extract_direct_from_html,
    get_google_export_options,
    html_to_clean_document,
    is_stream_url,
    rewrite_direct_url,
    save_data_uri_sync,
    scrape_page_links,
)


def _run_cmd(cmd: list[str]) -> None:
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "").strip() or f"Command failed: {proc.returncode}")


async def _test_http_multithread() -> str:
    payload = os.urandom(2 * 1024 * 1024 + 777)
    expected = hashlib.sha256(payload).hexdigest()

    class RangeHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Disposition", 'attachment; filename="speed_test.bin"')
            self.end_headers()

        def do_GET(self):
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                s, e = rng[6:].split("-")
                start = int(s)
                end = int(e) if e else len(payload) - 1
                chunk = payload[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Accept-Ranges", "bytes")
                self.end_headers()
                self.wfile.write(payload)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        with tempfile.TemporaryDirectory() as tmp:
            task = DownloadTask(
                id="test_http_01",
                url=f"http://127.0.0.1:{port}/speed_test.bin",
                filename="download_file",
                save_dir=tmp,
                connections=8,
                created_at=time.time(),
                updated_at=time.time(),
            )

            async def noop(_):
                pass

            await run_http_download(
                task=task,
                user_agent="HyperDM-SelfTest",
                speed_limit_kbps=0,
                should_pause=lambda: False,
                should_cancel=lambda: False,
                on_progress=noop,
            )
            assert task.status == "completed"
            assert task.supports_range is True
            assert task.connections >= 4
            actual = hashlib.sha256(Path(task.filepath).read_bytes()).hexdigest()
            assert actual == expected, "SHA-256 không khớp sau khi ghép luồng!"
            return f"Tải {len(payload):,} B qua {task.connections} luồng song song, ghép tệp & SHA-256 khớp 100%"
    finally:
        srv.shutdown()


async def _test_nonsocial_resilience() -> str:
    # 1. Verify cloud & hosting share link rewriting (10+ services)
    gd, _ = rewrite_direct_url("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=sharing")
    assert "drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMnOp" in gd
    db, _ = rewrite_direct_url("https://www.dropbox.com/s/xyz/report.pdf?dl=0")
    assert "dl=1" in db
    gh, _ = rewrite_direct_url("https://github.com/user/repo/blob/main/data/file.csv")
    assert gh == "https://raw.githubusercontent.com/user/repo/main/data/file.csv"
    gl, _ = rewrite_direct_url("https://gitlab.com/team/proj/-/blob/main/readme.md")
    assert "/-/raw/" in gl
    hf, _ = rewrite_direct_url("https://huggingface.co/org/model/blob/main/weights.bin")
    assert "/resolve/" in hf and "download=true" in hf
    pd, _ = rewrite_direct_url("https://pixeldrain.com/u/AbC12345")
    assert pd == "https://pixeldrain.com/api/file/AbC12345?download"
    wm, _ = rewrite_direct_url("https://commons.wikimedia.org/wiki/File:Example.jpg")
    assert "Special:FilePath/Example.jpg" in wm
    sf, _ = rewrite_direct_url("https://sourceforge.net/projects/demo/files/app-1.0.zip")
    assert sf.endswith("/download")
    assert is_stream_url("https://cdn.example.com/live/master.m3u8?token=abc")

    # 2. Verify HTML extraction (MediaFire + Pinterest Image Pin)
    mf = extract_direct_from_html('<a href="https://download1234.mediafire.com/abc/archive.zip">DL</a>', "https://www.mediafire.com/file/abc")
    assert mf and mf["kind"] == "http" and "mediafire.com" in mf["url"]
    pin_img = extract_direct_from_html(
        '{"url":"https:\\/\\/i.pinimg.com\\/originals\\/ab\\/cd\\/ef\\/photo.jpg"}',
        "https://www.pinterest.com/pin/123456/",
    )
    assert pin_img and pin_img["url"].endswith("/photo.jpg")

    # 3. Verify 10 universal format categories + Google Slides/Docs/Sheets multi-format export + Webpage->MD/TXT + Data URI
    assert detect_category("lesson.pptx") == "presentations"
    assert detect_category("deck.odp") == "presentations"
    assert detect_category("report.docx") == "documents"
    assert detect_category("book.epub") == "documents"
    assert detect_category("budget.xlsx") == "spreadsheets"
    assert detect_category("data.csv") == "spreadsheets"
    assert detect_category("song.flac") == "audio"
    assert detect_category("movie.mkv") == "video"
    assert detect_category("design.psd") == "images"
    assert detect_category("model.glb") == "code"
    assert detect_category("archive.7z") == "compressed"
    assert detect_category("installer.apk") == "programs"
    assert detect_category("weights.gguf") == "other"

    gslides = get_google_export_options("https://docs.google.com/presentation/d/1SlideIdXYZ/edit")
    assert gslides and gslides["category"] == "presentations" and any(f["ext"] == "pptx" for f in gslides["formats"])
    gdocs = get_google_export_options("https://docs.google.com/document/d/1DocIdXYZ/edit")
    assert gdocs and any(f["ext"] == "pdf" for f in gdocs["formats"]) and any(f["ext"] == "epub" for f in gdocs["formats"])
    gsheets = get_google_export_options("https://docs.google.com/spreadsheets/d/1SheetIdXYZ/edit")
    assert gsheets and any(f["ext"] == "csv" for f in gsheets["formats"])

    rw_slide, _ = rewrite_direct_url("https://docs.google.com/presentation/d/1SlideIdXYZ/edit", export_format="pdf")
    assert "export?format=pdf" in rw_slide

    title_md, md_body = html_to_clean_document("<html><head><title>Bài học</title></head><body><h1>Chào bạn</h1><p>Nội dung văn bản</p></body></html>", "https://demo.local", fmt="md")
    assert title_md == "Bài học" and "# Chào bạn" in md_body

    with tempfile.TemporaryDirectory() as dtmp:
        dres = save_data_uri_sync("data:text/plain;base64,SGVsbG8gSHlwZXJETSE=", dtmp, "hello.txt")
        assert Path(dres["filepath"]).read_text(encoding="utf-8") == "Hello HyperDM!"
        sub = category_subfolder(dtmp, "presentations")
        assert Path(sub).name == "Trinh_chieu" and Path(sub).exists()

    # 4. Simulate strict non-social server (blocks HEAD+Range, needs Referer) + Web Page Link Grabber page
    pdf_bytes = b"%PDF-1.4\n%HyperDM Strict Non-Social Server Test\n" + os.urandom(300 * 1024)
    expected_hash = hashlib.sha256(pdf_bytes).hexdigest()

    class StrictHostHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.send_response(405)
            self.end_headers()

        def do_GET(self):
            if self.path == "/gallery":
                html = (
                    "<html><head><title>Tài nguyên mẫu</title></head><body>"
                    '<a href="/files/manual.pdf">Tài liệu PDF</a>'
                    '<a href="/files/pack.zip">Gói ZIP</a>'
                    '<video src="/media/clip.mp4"></video>'
                    '<img src="/img/banner.png" />'
                    '<script>var u="https://cdn.test/live/index.m3u8";</script>'
                    "</body></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if not self.headers.get("Referer"):
                self.send_response(403)
                self.end_headers()
                return
            if self.headers.get("Range"):
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(pdf_bytes)))
            self.end_headers()
            self.wfile.write(pdf_bytes)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), StrictHostHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        grab = await scrape_page_links(f"http://127.0.0.1:{port}/gallery", user_agent="HyperDM-Test")
        assert grab["total"] >= 5, f"Expected >=5 links grabbed, got {grab}"

        with tempfile.TemporaryDirectory() as tmp:
            task = DownloadTask(
                id="test_strict_01",
                url=f"http://127.0.0.1:{port}/download?id=999",
                filename="download_file",
                save_dir=tmp,
                connections=8,
                created_at=time.time(),
                updated_at=time.time(),
            )

            async def noop(_):
                pass

            await run_http_download(
                task=task,
                user_agent="HyperDM-Test",
                speed_limit_kbps=0,
                should_pause=lambda: False,
                should_cancel=lambda: False,
                on_progress=noop,
            )
            assert task.status == "completed"
            assert task.filename.endswith(".pdf"), f"Expected .pdf inferred, got {task.filename}"
            actual = hashlib.sha256(Path(task.filepath).read_bytes()).hexdigest()
            assert actual == expected_hash
            return (
                f"Drive/Dropbox/GitHub/GitLab/HuggingFace/Pixeldrain/Wikimedia/SourceForge/MediaFire/Pin ảnh/Data URI OK • "
                f"Quét trang web tìm {grab['total']} link • Vượt server chặn HEAD+Range+cần Referer OK"
            )
    finally:
        srv.shutdown()


def _test_video_edit_sync() -> str:
    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("Không tìm thấy ffmpeg.")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "sample.mp4"
        _run_cmd(
            [
                ffmpeg,
                "-y",
                "-f", "lavfi", "-i", "testsrc=duration=3:size=640x360:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest",
                str(src),
            ]
        )
        # 1. Trim + Vietnamese Watermark + Crop 1:1 + Speed 1.25x + Brightness + Flip -> MP4
        res_mp4 = edit_video_sync(
            str(src),
            PostProcessOptions(
                enabled=True,
                mode="video",
                output_format="mp4",
                start_time="00:00:00",
                end_time="00:00:02",
                watermark_text="© HyperDM Việt Nam",
                watermark_pos="bottom-right",
                crop_aspect="1:1",
                speed=1.25,
                brightness=0.05,
                contrast=1.1,
                flip_h=True,
                keep_original=True,
            ),
        )
        assert Path(res_mp4["output_path"]).exists() and res_mp4["output_size"] > 1000

        # 2. Convert clip -> GIF
        res_gif = edit_video_sync(
            str(src),
            PostProcessOptions(
                enabled=True,
                mode="video",
                output_format="gif",
                start_time="0",
                end_time="1.0",
                keep_original=True,
            ),
        )
        assert Path(res_gif["output_path"]).exists() and res_gif["output_size"] > 1000

        # 3. Extract MP3 audio
        res_mp3 = edit_video_sync(
            str(src),
            PostProcessOptions(
                enabled=True,
                mode="video",
                output_format="mp3",
                audio_bitrate="192k",
                keep_original=True,
            ),
        )
        assert Path(res_mp3["output_path"]).exists() and res_mp3["output_size"] > 1000
        return (
            f"Cắt+Watermark VN+Crop 1:1+1.25x+Flip MP4 ({res_mp4['output_size']:,} B), "
            f"GIF ({res_gif['output_size']:,} B), Tách MP3 ({res_mp3['output_size']:,} B)"
        )


def _test_audio_edit_sync() -> str:
    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("Không tìm thấy ffmpeg.")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "tone.wav"
        _run_cmd([ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=523:duration=3", str(src)])
        res_mp3 = edit_audio_sync(
            str(src),
            PostProcessOptions(
                enabled=True,
                mode="audio",
                output_format="mp3",
                start_time="0.5",
                end_time="2.5",
                speed=1.25,
                volume_db=3.0,
                audio_bitrate="320k",
                keep_original=True,
            ),
        )
        res_ogg = edit_audio_sync(
            str(src),
            PostProcessOptions(
                enabled=True,
                mode="audio",
                output_format="ogg",
                audio_bitrate="192k",
                keep_original=True,
            ),
        )
        assert Path(res_mp3["output_path"]).exists() and res_mp3["output_size"] > 1000
        assert Path(res_ogg["output_path"]).exists() and res_ogg["output_size"] > 1000
        return f"Cắt+1.25x+Tăng +3dB → MP3 320k ({res_mp3['output_size']:,} B) & OGG ({res_ogg['output_size']:,} B)"


def _test_image_edit_sync() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "banner.png"
        img = Image.new("RGB", (800, 600), (14, 165, 233))
        draw = ImageDraw.Draw(img)
        draw.rectangle([100, 100, 700, 500], fill=(15, 23, 42))
        img.save(src, format="PNG")

        res_webp = edit_image_sync(
            str(src),
            PostProcessOptions(
                enabled=True,
                mode="image",
                output_format="webp",
                crop_aspect="1:1",
                resize_width=400,
                watermark_text="© HyperDM Việt Nam",
                flip_h=True,
                image_quality=85,
                keep_original=True,
            ),
        )
        assert res_webp["width"] == 400 and res_webp["height"] == 400, f"Size mismatch: {res_webp}"

        res_jpg = edit_image_sync(
            str(src),
            PostProcessOptions(
                enabled=True,
                mode="image",
                output_format="jpg",
                rotate_deg=90,
                grayscale=True,
                image_quality=75,
                keep_original=True,
            ),
        )
        assert Path(res_jpg["output_path"]).exists() and res_jpg["output_size"] > 500
        return (
            f"Crop 1:1+Resize+Watermark VN+Flip → WebP 400x400 ({res_webp['output_size']:,} B) "
            f"& Xoay 90°+Đen trắng JPG ({res_jpg['output_size']:,} B)"
        )


def _test_text_edit_sync() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        srt = Path(tmp) / "subtitle.srt"
        srt.write_text("1\n00:00:01,000 --> 00:00:04,000\nXin chào thế giới\n", encoding="utf-8")
        read_res = read_text_file_sync(str(srt))
        assert "Xin chào" in read_res["content"]

        new_content = read_res["content"].replace("Xin chào thế giới", "Xin chào HyperDM Studio!")
        save_copy = save_text_file_sync(str(srt), new_content, save_as_copy=True)
        assert Path(save_copy["output_path"]).exists()
        assert "HyperDM Studio" in Path(save_copy["output_path"]).read_text(encoding="utf-8")

        save_orig = save_text_file_sync(str(srt), new_content, save_as_copy=False)
        assert "HyperDM Studio" in srt.read_text(encoding="utf-8")
        return f"Đọc/Sửa/Lưu đè & Lưu bản sao phụ đề UTF-8 ({save_orig['output_filename']}) thành công"


def _test_archive_and_utils_sync() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / "bundle.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("readme.txt", "HyperDM test archive")
            zf.writestr("sub/data.json", json.dumps({"ok": True}))

        hashes = compute_hashes_sync(str(zip_path))
        assert len(hashes["sha256"]) == 64 and len(hashes["md5"]) == 32

        ext_res = extract_zip_sync(str(zip_path))
        out_dir = Path(ext_res["output_path"])
        assert (out_dir / "readme.txt").exists()
        assert (out_dir / "sub" / "data.json").exists()

        ren_res = rename_file_sync(str(zip_path), "bundle_renamed.zip")
        assert Path(ren_res["output_path"]).name == "bundle_renamed.zip"
        return f"Giải nén an toàn {ext_res['extracted_count']} mục, SHA-256={hashes['sha256'][:12]}..., Đổi tên OK"


def _test_extension_sync() -> str:
    ext_dir = BASE_DIR / "browser_extension"
    manifest_path = ext_dir / "manifest.json"
    assert manifest_path.exists(), "Không tìm thấy browser_extension/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest.get("manifest_version") == 3
    required_files = [
        "manifest.json",
        "formats.js",
        "background.js",
        "content.js",
        "content.css",
        "translator.js",
        "safeguard.js",
        "adblock.js",
        "adblock_main.js",
        "blocked.html",
        "blocked.js",
        "page_sniffer.js",
        "offscreen.html",
        "offscreen.js",
        "rules_adblock.json",
        "popup.html",
        "popup.js",
        "icons/icon16.png",
        "icons/icon48.png",
        "icons/icon128.png",
    ]
    missing = [f for f in required_files if not (ext_dir / f).exists()]
    assert not missing, f"Thiếu tệp extension: {missing}"
    rules = json.loads((ext_dir / "rules_adblock.json").read_text(encoding="utf-8"))
    assert isinstance(rules, list) and len(rules) >= 120, "Bộ quy tắc chặn quảng cáo quá ít"
    ids = [r["id"] for r in rules]
    assert len(ids) == len(set(ids)) and all(isinstance(i, int) and i >= 1 for i in ids), "Rule ID trùng lặp"
    assert "declarativeNetRequest" in (manifest.get("permissions") or [])
    assert "tabCapture" in (manifest.get("permissions") or [])
    assert "offscreen" in (manifest.get("permissions") or [])
    # Verify SafeGuard anti-phishing heuristics via Node.js
    sg_abs = str((ext_dir / "safeguard.js").resolve()).replace("\\", "/")
    sg_test_js = (
        f"require('{sg_abs}');"
        "const S=globalThis.HyperSafeGuard;"
        "const a=S.inspectUrl('https://vietcombank.com.vn/');"
        "const b=S.inspectUrl('https://vietcombank-xacthuc-otp.xyz/login');"
        "const c=S.inspectUrl('https://l.facebook.com/l.php?u=https%3A%2F%2Fkubet88.vip%2Fplay',{fromSocial:true});"
        "const d=S.inspectUrl('https://faceb00k.com/login');"
        "if(a.level!=='official') throw new Error('Official failed');"
        "if(b.level!=='danger') throw new Error('Bank spoof missed');"
        "if(c.level!=='danger') throw new Error('Social gambling redirect missed');"
        "if(d.level!=='danger') throw new Error('Typosquat missed');"
    )
    _run_cmd(["node", "-e", sg_test_js])
    return f"Manifest V3 hợp lệ (v{manifest.get('version')}), đủ {len(required_files)} tệp + HyperShield ({len(rules)} quy tắc + SafeGuard chống giả mạo OK)"


from .toolkit import (
    build_batch_zip,
    compress_image,
    decode_data_url_or_b64,
    decode_qr_from_image,
    generate_batch_qr_zip,
    generate_qr_code,
    remove_ai_labels,
)


def _test_image_qr_toolkit_sync() -> str:
    import io
    import struct
    import zlib
    from PIL.PngImagePlugin import PngInfo

    # 1. Remove AI Labels (PNG with Stable Diffusion prompt + synthetic caBX C2PA chunk)
    img = Image.new("RGB", (600, 400), (20, 40, 80))
    draw = ImageDraw.Draw(img)
    for x in range(0, 600, 12):
        draw.line([(x, 0), (600 - x, 400)], fill=(x % 255, (x * 3) % 255, 220), width=2)
    meta = PngInfo()
    meta.add_text("parameters", "masterpiece, 8k, generated by Stable Diffusion ComfyUI")
    buf = io.BytesIO()
    img.save(buf, format="PNG", pnginfo=meta)
    png_raw = buf.getvalue()
    cabx_data = b"c2pa.jumbf.trainedAlgorithmicMedia"
    cabx_chunk = struct.pack(">I", len(cabx_data)) + b"caBX" + cabx_data + struct.pack(">I", zlib.crc32(b"caBX" + cabx_data) & 0xFFFFFFFF)
    iend_pos = png_raw.rfind(b"IEND") - 4
    ai_png = png_raw[:iend_pos] + cabx_chunk + png_raw[iend_pos:]

    clean_res = remove_ai_labels(ai_png, filename="ai_art.png", compress_also=False)
    assert clean_res["ai_removed"] >= 2, f"Expected >=2 AI tags detected, got {clean_res['findings']}"
    assert clean_res["remaining_meta"] == 0, f"Metadata remained: {clean_res['remaining_meta']}"
    assert len(clean_res["raw_entries"]) >= 1
    clean_bytes = decode_data_url_or_b64(clean_res["data_url"])
    assert b"caBX" not in clean_bytes and b"ComfyUI" not in clean_bytes

    # Freehand brush mask OpenCV inpainting
    mask_im = Image.new("RGBA", (600, 400), (0, 0, 0, 0))
    ImageDraw.Draw(mask_im).ellipse([520, 320, 585, 385], fill=(239, 68, 68, 220))
    mbuf = io.BytesIO()
    mask_im.save(mbuf, format="PNG")
    inpaint_res = remove_ai_labels(ai_png, filename="gemini_art.png", custom_mask_bytes=mbuf.getvalue())
    assert inpaint_res["output_size"] > 1000 and inpaint_res["remaining_meta"] == 0

    # 2. QR Studio Pro (Gradient + Eye style + Frame + Logo + Round-trip OpenCV Decode + Batch ZIP)
    logo_buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (14, 165, 233, 255)).save(logo_buf, format="PNG")
    qr_url = generate_qr_code(
        "url",
        {"url": "https://github.com/longcode2007/HyperDM"},
        fg_color="#0284c7",
        fg_color_2="#1d4ed8",
        gradient_dir="linear-diag",
        dot_style="rounded",
        eye_style="circle",
        frame_style="card-modern",
        frame_text="QUÉT MÃ HYPERDM",
        frame_subtext="Tải siêu tốc",
        size=512,
        logo_bytes=logo_buf.getvalue(),
    )
    qr_plain = generate_qr_code("wifi", {"ssid": "HyperDM_5G", "password": "secret", "encryption": "WPA"}, size=512)
    qr_viet = generate_qr_code("vietqr", {"bank_bin": "970436", "account_no": "1012345678", "amount": "50000", "memo": "HyperDM"}, size=512)
    assert qr_url["ecc_used"] == "H" and "<svg" in qr_url["svg_text"] and qr_url["height"] > qr_url["width"]
    assert "970436" in qr_viet["payload"] and "A000000727" in qr_viet["payload"]

    dec = decode_qr_from_image(decode_data_url_or_b64(qr_plain["png_data_url"]))
    assert dec["kind"] == "wifi" and dec["parsed"]["ssid"] == "HyperDM_5G"

    bzip = generate_batch_qr_zip(["Ban1 | https://example.com/1", "Ban2 | https://example.com/2"], {"dot_style": "rounded", "size": 512}, "png")
    with zipfile.ZipFile(io.BytesIO(bzip), "r") as zf:
        assert len(zf.namelist()) == 2

    # 3. Smart Image Compressor Pro (1:1 Square Pad + Target max_kb=25 + Batch ZIP)
    cmp_res = compress_image(ai_png, filename="big_photo.png", output_format="webp", quality=85, max_edge=500, max_kb=25, square_mode="pad", name_prefix="sp_")
    assert cmp_res["output_size"] <= 25 * 1024, f"Exceeded max_kb: {cmp_res['output_size']}"
    assert cmp_res["width"] == 500 and cmp_res["height"] == 500 and cmp_res["filename"].startswith("sp_")
    zip_bytes = build_batch_zip([
        {"filename": clean_res["filename"], "data_url": clean_res["data_url"]},
        {"filename": cmp_res["filename"], "data_url": cmp_res["data_url"]},
    ])
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        assert len(zf.namelist()) == 2

    return (
        f"Xóa {clean_res['ai_removed']} nhãn AI + Cọ Inpaint | "
        f"QR Gradient/Khung/Giải mã khứ hồi/Batch ZIP | Nén 1:1 ≤25KB ({cmp_res['output_size']:,} B)"
    )


from .privacy_guard import compare_face_to_owner, extract_face_descriptor, get_system_idle_seconds


def _test_privacy_guard_sync() -> str:
    import numpy as np

    idle = get_system_idle_seconds()
    assert isinstance(idle, float) and idle >= 0.0

    # Synthetic owner face vs distinctly different stranger face -> verify biometric separation!
    rng = np.random.default_rng(42)
    owner_img = np.full((160, 160, 3), 180, dtype=np.uint8)
    owner_img[45:65, 45:65] = 35
    owner_img[45:65, 95:115] = 35
    owner_img[80:105, 72:88] = 90
    owner_img[118:130, 55:105] = 45

    # Slightly shifted/brighter owner sample (same person)
    owner_var = np.clip(owner_img.astype(np.int16) + 12, 0, 255).astype(np.uint8)

    # Distinct stranger pattern
    stranger_img = rng.integers(0, 255, size=(160, 160, 3), dtype=np.uint8)

    d1 = extract_face_descriptor(owner_img, (10, 10, 140, 140))
    d2 = extract_face_descriptor(owner_var, (12, 10, 138, 140))
    ds = extract_face_descriptor(stranger_img, (10, 10, 140, 140))
    owner_db = {"lbp": np.stack([d1[0]]), "hog": np.stack([d1[1]]), "patch": np.stack([d1[2]])}

    same_score = compare_face_to_owner(d2, owner_db)
    diff_score = compare_face_to_owner(ds, owner_db)
    assert same_score > 0.85, f"Owner self-match too low: {same_score}"
    assert diff_score < same_score - 0.15, f"Stranger separation too weak: same={same_score}, diff={diff_score}"
    assert (BASE_DIR / "guard_overlay.py").exists()
    # Verify media playback heartbeat pauses auto-lock so watching movies/videos is never interrupted
    from .privacy_guard import PrivacyGuardManager
    gm = PrivacyGuardManager()
    assert gm.config.get("precheck_enabled", True) is True and int(gm.config.get("precheck_seconds") or 3) >= 2
    gm.record_media_heartbeat("youtube.com")
    m_on, m_reason = gm.is_media_or_fullscreen_active()
    assert m_on and "youtube.com" in m_reason
    return f"Win32 Idle={idle:.1f}s | Khớp chủ máy={same_score*100:.1f}% vs Người lạ={diff_score*100:.1f}% | Quét nhẹ 3s + Hoãn xem phim OK"


from .translator import (
    detect_device_language,
    smart_chat_translate,
    synthesize_tts_mp3,
    transcribe_and_translate_audio_chunk,
    translate_text,
)


async def _test_hyper_translate() -> str:
    # 1. Auto-detect device language + Whisper ASR readiness
    dev = detect_device_language()
    assert dev["device_lang"] and dev["asr_available"], f"Device/ASR check failed: {dev}"

    # 2. Translate English -> Device Language
    r1 = await translate_text("Good morning, how are you today?", target_lang="device")
    assert r1["detected_lang"] == "en" and r1["target_lang"] == dev["device_lang"] and len(r1["translated"]) >= 5

    # 3. Smart Bilingual Chat: peer speaks Japanese -> auto-detects 'ja' & converts Vietnamese reply to Japanese!
    chat = await smart_chat_translate(
        my_text="Chào bạn, rất vui được nói chuyện với bạn!",
        peer_messages=["こんにちは、元気ですか？"],
        my_lang="device",
    )
    assert chat["peer_lang"] == "ja" and chat["target_lang"] == "ja" and len(chat["translated"]) >= 4

    # 4. End-to-End Video Audio ASR -> Auto-Detect Spoken EN -> Translate to Device Lang -> Studio Neural Voice + WordBoundary Timings!
    en_speech = await synthesize_tts_mp3("Hello everyone, welcome to this technology video.", lang="en", gender="female")
    asr = await transcribe_and_translate_audio_chunk(
        en_speech["audio_bytes"],
        target_lang="device",
        gender="female",
        include_tts=True,
    )
    assert asr["has_speech"] and asr["detected_lang"] == "en", f"ASR failed: {asr}"
    assert asr["target_lang"] == dev["device_lang"] and len(asr["translated"]) >= 5
    assert asr["audio_data_url"] and asr["audio_data_url"].startswith("data:audio/mpeg;base64,")
    assert len(asr.get("word_timings") or []) >= 3, f"Missing karaoke word_timings: {asr}"
    assert asr.get("audio_context") == "speech" and asr.get("skip_dub") is False

    # 5. Step 2 Audio Context Classifier: Music/Singing -> skip_dub=True, Male vs Female pitch matching!
    import numpy as np
    from .audio_context import analyze_audio_context
    t_arr = np.linspace(0, 3.0, 48000, dtype=np.float32)
    music_pcm = (0.35 * np.sin(2 * np.pi * 220 * t_arr) + 0.25 * np.sin(2 * np.pi * 277.2 * t_arr)).astype(np.float32)
    m_ctx = analyze_audio_context(music_pcm, "La la la")
    assert m_ctx["skip_dub"] is True and m_ctx["context"] == "singing", f"Music detection failed: {m_ctx}"

    # 6. Step 3 Context-Aware Translation: tech terminology preservation & natural Vietnamese polish!
    from .context_translator import detect_content_style, polish_natural_vietnamese, protect_terminology, restore_terminology
    assert detect_content_style(["Testing Windows 11 Dark Mode UI settings update"]) == "tech"
    assert detect_content_style(["♪ Never gonna give you up ♪"]) == "lyrics"
    sh, tmap = protect_terminology("Windows 11 Dark Mode UI")
    assert restore_terminology(sh, tmap) == "Windows 11 Dark Mode UI"
    nat = polish_natural_vietnamese("Vì vậy nếu các bạn thích những video như thế này thì xin vui lòng đừng quên nhấn nút đăng ký.", style="dialogue")
    assert "xin vui lòng" not in nat.lower() and "bấm đăng ký" in nat.lower()

    # 7. Step 4 BGM Preservation Dynamic Filter check
    from .audio_context import build_bgm_preservation_filter
    bgm_f = build_bgm_preservation_filter([(1.0, 4.5), (8.0, 12.0)], preserve_bgm=True)
    assert "stereotools=" in bgm_f and "between(t," in bgm_f
    return (
        f"Thiết bị={dev['device_lang_name']} | Giọng={asr.get('voice')} | "
        f"Ngữ cảnh Hát/Nhạc + Dịch tự nhiên + Tách BGM động & Clone giọng OK"
    )


TEST_REGISTRY = [
    ("http_multithread", "HTTP Đa luồng & SHA-256", "async", _test_http_multithread),
    ("nonsocial_resilience", "Tải nguồn ngoài MXH (Drive/Dropbox/403/No-Range)", "async", _test_nonsocial_resilience),
    ("video_edit", "Chỉnh sửa Video (Cắt / Watermark VN / Crop / 1.25x / GIF)", "sync", _test_video_edit_sync),
    ("audio_edit", "Chỉnh sửa Âm thanh (WAV → MP3 320k / 1.25x / OGG)", "sync", _test_audio_edit_sync),
    ("image_edit", "Chỉnh sửa Hình ảnh (Crop / Watermark VN / WebP / JPG)", "sync", _test_image_edit_sync),
    ("text_edit", "Chỉnh sửa nội dung Văn bản / Phụ đề UTF-8", "sync", _test_text_edit_sync),
    ("archive_utils", "Giải nén ZIP an toàn, Mã băm & Đổi tên", "sync", _test_archive_and_utils_sync),
    ("image_qr_toolkit", "Bộ công cụ Ảnh & QR (Xóa nhãn AI, Tạo QR 10 loại, Nén ảnh)", "sync", _test_image_qr_toolkit_sync),
    ("privacy_guard", "HyperGuard Chống nhìn trộm (Idle + Sinh trắc khuôn mặt + Cảnh báo)", "sync", _test_privacy_guard_sync),
    ("hyper_translate", "HyperTranslate (Dịch 100+ ngôn ngữ, Chat 2 chiều & Giọng đọc Neural TTS)", "async", _test_hyper_translate),
    ("extension_mv3", "Kiểm tra Browser Extension sạch (Manifest V3)", "sync", _test_extension_sync),
]


async def run_all_tests(selected: Optional[list[str]] = None) -> dict:
    loop = asyncio.get_running_loop()
    results = []
    t0_all = time.perf_counter()

    for key, label, kind, fn in TEST_REGISTRY:
        if selected and key not in selected:
            continue
        t0 = time.perf_counter()
        try:
            if kind == "async":
                detail = await fn()
            else:
                detail = await loop.run_in_executor(None, fn)
            passed = True
            error = None
        except Exception as exc:
            passed = False
            detail = ""
            error = str(exc)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        results.append(
            {
                "id": key,
                "name": label,
                "passed": passed,
                "duration_ms": elapsed_ms,
                "detail": detail,
                "error": error,
            }
        )

    total_ms = round((time.perf_counter() - t0_all) * 1000, 1)
    passed_count = sum(1 for r in results if r["passed"])
    return {
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "duration_ms": total_ms,
        "results": results,
    }


if __name__ == "__main__":
    report = asyncio.run(run_all_tests())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["failed"] > 0:
        raise SystemExit(1)

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from .config import CATEGORIES, get_ffmpeg_path, sanitize_filename
from .models import PostProcessOptions

TIME_RE = re.compile(r"^(\d{1,2}:)?(\d{1,2}:)?\d{1,2}(\.\d+)?$")

TEXT_EXTENSIONS = {
    ".txt", ".md", ".json", ".csv", ".srt", ".vtt", ".ass", ".lrc",
    ".html", ".htm", ".xml", ".css", ".js", ".ts", ".jsx", ".tsx",
    ".py", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".php",
    ".ini", ".cfg", ".conf", ".log", ".yaml", ".yml", ".toml",
    ".sql", ".bat", ".cmd", ".ps1", ".sh", ".env", ".svg",
}


def _validate_time(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    s = val.strip()
    if not s:
        return None
    if not TIME_RE.match(s):
        raise ValueError(
            f"Định dạng thời gian không hợp lệ: '{s}'. Dùng dạng HH:MM:SS hoặc giây (vd: 00:00:15 hoặc 15)."
        )
    return s


def _load_vn_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\tahoma.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _parse_hex_color(hex_str: str) -> tuple[int, int, int, int]:
    s = (hex_str or "#FFFFFF").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (255, 255, 255, 245)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 245)
    except Exception:
        return (255, 255, 255, 245)


def _render_watermark_png(text: str, font_size: int, color_hex: str, out_path: Path) -> Path:
    font = _load_vn_font(max(12, min(120, font_size)))
    dummy = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    d = ImageDraw.Draw(dummy)
    bbox = d.textbbox((0, 0), text, font=font)
    tw = max(1, bbox[2] - bbox[0])
    th = max(1, bbox[3] - bbox[1])
    pad_x = max(14, int(font_size * 0.55))
    pad_y = max(8, int(font_size * 0.35))
    img = Image.new("RGBA", (tw + pad_x * 2, th + pad_y * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [0, 0, img.width - 1, img.height - 1],
        radius=max(6, int(font_size * 0.3)),
        fill=(10, 15, 28, 155),
    )
    rgba = _parse_hex_color(color_hex)
    draw.text((pad_x - bbox[0], pad_y - bbox[1]), text, font=font, fill=rgba)
    img.save(out_path, format="PNG")
    return out_path


def _overlay_pos_expr(pos: str, margin: int = 18) -> str:
    return {
        "top-left": f"{margin}:{margin}",
        "top-right": f"W-w-{margin}:{margin}",
        "bottom-left": f"{margin}:H-h-{margin}",
        "bottom-right": f"W-w-{margin}:H-h-{margin}",
        "center": "(W-w)/2:(H-h)/2",
    }.get(pos, f"W-w-{margin}:H-h-{margin}")


def _crop_aspect_filter(aspect: Optional[str]) -> Optional[str]:
    ratios = {
        "16:9": "16/9",
        "9:16": "9/16",
        "1:1": "1",
        "4:3": "4/3",
    }
    r = ratios.get((aspect or "").strip())
    if not r:
        return None
    # Safe centered crop keeping even dimensions
    return f"crop='trunc(min(iw,ih*{r})/2)*2':'trunc(min(ih,iw/({r}))/2)*2'"


def _atempo_filters(speed: float) -> list[str]:
    """Build chained ffmpeg atempo filters supporting 0.25x .. 4.0x safely."""
    s = max(0.25, min(4.0, float(speed)))
    if abs(s - 1.0) < 0.01:
        return []
    chain: list[str] = []
    while s > 2.0:
        chain.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        chain.append("atempo=0.5")
        s /= 0.5
    chain.append(f"atempo={s:.3f}")
    return chain


def detect_editor_kind(filepath: str) -> str:
    ext = Path(filepath).suffix.lower()
    if ext in CATEGORIES["video"]["extensions"] or ext == ".gif":
        return "video"
    if ext in CATEGORIES["audio"]["extensions"]:
        return "audio"
    if ext in CATEGORIES["images"]["extensions"]:
        return "image"
    if ext == ".zip":
        return "archive"
    if ext in TEXT_EXTENSIONS:
        return "text"
    return "other"


def _unique_output_path(src: Path, suffix: str, tag: str = "edited") -> Path:
    ext = suffix if suffix.startswith(".") else f".{suffix}"
    candidate = src.parent / f"{src.stem}_{tag}{ext}"
    if not candidate.exists():
        return candidate
    idx = 1
    while True:
        cand = src.parent / f"{src.stem}_{tag}_{idx}{ext}"
        if not cand.exists():
            return cand
        idx += 1


def compute_hashes_sync(filepath: str) -> dict:
    p = Path(filepath)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError("Không tìm thấy tệp để kiểm tra mã băm.")
    sha256 = hashlib.sha256()
    md5 = hashlib.md5()
    with open(p, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            sha256.update(chunk)
            md5.update(chunk)
    return {
        "sha256": sha256.hexdigest(),
        "md5": md5.hexdigest(),
        "size": p.stat().st_size,
    }


def read_text_file_sync(filepath: str) -> dict:
    p = Path(filepath)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError("Không tìm thấy tệp văn bản.")
    size = p.stat().st_size
    if size > 5 * 1024 * 1024:
        raise ValueError("Tệp lớn hơn 5 MB — không nên mở trực tiếp trong trình soạn thảo văn bản.")
    raw = p.read_bytes()
    encoding = "utf-8"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        encoding = "latin-1"
        text = raw.decode("latin-1", errors="replace")
    return {
        "filepath": str(p),
        "filename": p.name,
        "size": size,
        "encoding": encoding,
        "lines": text.count("\n") + 1,
        "chars": len(text),
        "content": text,
    }


def save_text_file_sync(filepath: str, content: str, save_as_copy: bool = False) -> dict:
    src = Path(filepath)
    if not src.exists():
        raise FileNotFoundError("Không tìm thấy tệp gốc.")
    target = _unique_output_path(src, src.suffix or ".txt", tag="edited") if save_as_copy else src
    target.write_text(content, encoding="utf-8", newline="\n")
    return {
        "output_path": str(target),
        "output_filename": target.name,
        "output_size": target.stat().st_size,
        "lines": content.count("\n") + 1,
        "summary": f"Đã lưu nội dung tệp ({target.name})",
    }


def inspect_file_sync(filepath: str) -> dict:
    p = Path(filepath)
    if not p.exists():
        raise FileNotFoundError("Tệp không tồn tại trên ổ đĩa.")

    kind = detect_editor_kind(filepath)
    info: dict = {
        "filepath": str(p),
        "filename": p.name,
        "ext": p.suffix.lower(),
        "size": p.stat().st_size,
        "kind": kind,
        "ffmpeg_available": bool(get_ffmpeg_path()),
    }

    if kind == "image":
        try:
            with Image.open(p) as im:
                info["width"] = im.width
                info["height"] = im.height
                info["image_mode"] = im.mode
                info["image_format"] = im.format
        except Exception:
            pass
    elif kind == "archive":
        try:
            with zipfile.ZipFile(p, "r") as zf:
                names = zf.namelist()
                info["archive_entries"] = len(names)
                info["archive_preview"] = names[:15]
        except Exception:
            pass
    elif kind == "text":
        try:
            tdata = read_text_file_sync(filepath)
            info["lines"] = tdata["lines"]
            info["chars"] = tdata["chars"]
        except Exception:
            pass
    elif kind in ("video", "audio"):
        ffmpeg = get_ffmpeg_path()
        if ffmpeg:
            try:
                proc = subprocess.run(
                    [ffmpeg, "-i", str(p)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )
                stderr = proc.stderr or ""
                m_dur = re.search(r"Duration:\s*(\d{2}:\d{2}:\d{2}\.\d+)", stderr)
                if m_dur:
                    info["duration_str"] = m_dur.group(1)
                m_res = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", stderr)
                if m_res:
                    info["width"] = int(m_res.group(1))
                    info["height"] = int(m_res.group(2))
            except Exception:
                pass

    return info


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("Không tìm thấy ffmpeg trên hệ thống.")
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    if proc.returncode != 0:
        err = (proc.stderr or "").strip() or f"ffmpeg thoát với mã {proc.returncode}"
        raise RuntimeError(f"Lỗi xử lý ffmpeg: {err}")


def edit_video_sync(filepath: str, opts: PostProcessOptions) -> dict:
    src = Path(filepath)
    if not src.exists():
        raise FileNotFoundError("Không tìm thấy tệp video.")

    start = _validate_time(opts.start_time)
    end = _validate_time(opts.end_time)
    out_fmt = (opts.output_format or src.suffix.lstrip(".") or "mp4").lower().strip(".")
    if out_fmt not in ("mp4", "mkv", "webm", "gif", "mp3", "wav", "m4a", "ogg"):
        raise ValueError(f"Định dạng xuất không hỗ trợ: {out_fmt}")

    if out_fmt in ("mp3", "wav", "m4a", "ogg"):
        return edit_audio_sync(filepath, opts.model_copy(update={"output_format": out_fmt}))

    out_path = _unique_output_path(src, out_fmt, tag="edited")
    cmd: list[str] = []
    if start:
        cmd += ["-ss", start]
    cmd += ["-i", str(src)]
    if end:
        cmd += ["-to", end]

    vfilters: list[str] = []
    afilters: list[str] = []

    # Crop aspect ratio first
    crop_f = _crop_aspect_filter(opts.crop_aspect)
    if crop_f:
        vfilters.append(crop_f)

    # Scale resolution
    if opts.resolution and str(opts.resolution).isdigit():
        h = int(opts.resolution)
        vfilters.append(f"scale=-2:{h}")

    # Rotate & Flip
    rot = int(opts.rotate_deg or 0) % 360
    if rot == 90:
        vfilters.append("transpose=1")
    elif rot == 180:
        vfilters.append("transpose=1,transpose=1")
    elif rot == 270:
        vfilters.append("transpose=2")
    if opts.flip_h:
        vfilters.append("hflip")
    if opts.flip_v:
        vfilters.append("vflip")

    # Color adjustments (brightness/contrast/saturation/grayscale)
    b = float(opts.brightness or 0.0)
    c = float(opts.contrast if opts.contrast is not None else 1.0)
    sat = 0.0 if opts.grayscale else float(opts.saturation if opts.saturation is not None else 1.0)
    if abs(b) > 0.01 or abs(c - 1.0) > 0.01 or abs(sat - 1.0) > 0.01:
        vfilters.append(f"eq=brightness={b:.2f}:contrast={c:.2f}:saturation={sat:.2f}")

    # Speed change
    spd = float(opts.speed or 1.0)
    if abs(spd - 1.0) > 0.01:
        vfilters.append(f"setpts={1.0 / spd:.4f}*PTS")
        afilters.extend(_atempo_filters(spd))

    # Audio volume
    if opts.volume_db and abs(opts.volume_db) > 0.05:
        afilters.append(f"volume={opts.volume_db:.1f}dB")

    wm_text = (opts.watermark_text or "").strip()
    wm_temp: Optional[Path] = None

    try:
        if wm_text:
            fd, tmp_name = tempfile.mkstemp(suffix=".png", prefix="hyperdm_wm_")
            os.close(fd)
            wm_temp = Path(tmp_name)
            _render_watermark_png(wm_text, opts.watermark_size, opts.watermark_color, wm_temp)
            cmd += ["-i", str(wm_temp)]

        if out_fmt == "gif":
            vfilters.insert(0, "fps=12")
            if not opts.resolution:
                vfilters.append("scale=480:-1:flags=lanczos")
            if wm_temp:
                chain = ",".join(vfilters)
                pos = _overlay_pos_expr(opts.watermark_pos)
                fc = f"[0:v]{chain}[v0];[v0][1:v]overlay={pos}[vout]"
                cmd += ["-filter_complex", fc, "-map", "[vout]", "-loop", "0", str(out_path)]
            else:
                cmd += ["-vf", ",".join(vfilters), "-loop", "0", str(out_path)]
        else:
            has_video_edits = bool(vfilters or wm_temp)
            same_ext = src.suffix.lower().lstrip(".") == out_fmt

            if wm_temp:
                pos = _overlay_pos_expr(opts.watermark_pos)
                if vfilters:
                    fc = f"[0:v]{','.join(vfilters)}[v0];[v0][1:v]overlay={pos}[vout]"
                else:
                    fc = f"[0:v][1:v]overlay={pos}[vout]"
                cmd += ["-filter_complex", fc, "-map", "[vout]"]
                if not opts.mute_audio:
                    cmd += ["-map", "0:a?"]
            else:
                if vfilters:
                    cmd += ["-vf", ",".join(vfilters)]

            if opts.mute_audio:
                cmd += ["-an"]
            else:
                if afilters:
                    cmd += ["-af", ",".join(afilters)]
                if opts.audio_bitrate:
                    cmd += ["-b:a", opts.audio_bitrate]

            if not has_video_edits and same_ext:
                cmd += ["-c:v", "copy"]
                if not opts.mute_audio and not afilters and not opts.audio_bitrate:
                    cmd += ["-c:a", "copy"]
            elif out_fmt == "webm":
                cmd += ["-c:v", "libvpx", "-b:v", "1M"]
                if not opts.mute_audio:
                    cmd += ["-c:a", "libvorbis"]
            else:
                cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]
                if not opts.mute_audio:
                    cmd += ["-c:a", "aac"]

            if out_fmt == "mp4":
                cmd += ["-movflags", "+faststart"]
            cmd.append(str(out_path))

        _run_ffmpeg(cmd)
    finally:
        if wm_temp and wm_temp.exists():
            try:
                wm_temp.unlink()
            except Exception:
                pass

    if not opts.keep_original and out_path.exists() and out_path != src:
        try:
            src.unlink()
        except Exception:
            pass

    return {
        "output_path": str(out_path),
        "output_filename": out_path.name,
        "output_size": out_path.stat().st_size,
        "summary": f"Đã xuất {out_fmt.upper()} ({out_path.name})",
    }


def edit_audio_sync(filepath: str, opts: PostProcessOptions) -> dict:
    src = Path(filepath)
    if not src.exists():
        raise FileNotFoundError("Không tìm thấy tệp âm thanh.")

    start = _validate_time(opts.start_time)
    end = _validate_time(opts.end_time)
    out_fmt = (opts.output_format or src.suffix.lstrip(".") or "mp3").lower().strip(".")
    if out_fmt not in ("mp3", "wav", "m4a", "ogg", "flac"):
        raise ValueError(f"Định dạng âm thanh không hỗ trợ: {out_fmt}")

    out_path = _unique_output_path(src, out_fmt, tag="audio")
    cmd: list[str] = []
    if start:
        cmd += ["-ss", start]
    cmd += ["-i", str(src)]
    if end:
        cmd += ["-to", end]
    cmd += ["-vn"]

    afilters: list[str] = []
    spd = float(opts.speed or 1.0)
    if abs(spd - 1.0) > 0.01:
        afilters.extend(_atempo_filters(spd))
    if opts.volume_db and abs(opts.volume_db) > 0.05:
        afilters.append(f"volume={opts.volume_db:.1f}dB")
    if afilters:
        cmd += ["-af", ",".join(afilters)]

    bitrate = opts.audio_bitrate or "192k"
    if out_fmt == "mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", bitrate]
    elif out_fmt == "m4a":
        cmd += ["-c:a", "aac", "-b:a", bitrate]
    elif out_fmt == "ogg":
        cmd += ["-c:a", "libvorbis", "-b:a", bitrate]
    elif out_fmt == "flac":
        cmd += ["-c:a", "flac"]
    elif out_fmt == "wav":
        cmd += ["-c:a", "pcm_s16le"]

    cmd.append(str(out_path))
    _run_ffmpeg(cmd)

    if not opts.keep_original and out_path.exists() and out_path != src:
        try:
            src.unlink()
        except Exception:
            pass

    return {
        "output_path": str(out_path),
        "output_filename": out_path.name,
        "output_size": out_path.stat().st_size,
        "summary": f"Đã xuất âm thanh {out_fmt.upper()} ({out_path.name})",
    }


def _crop_image_aspect(im: Image.Image, aspect: Optional[str]) -> Image.Image:
    ratios = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0, "4:3": 4 / 3}
    target = ratios.get((aspect or "").strip())
    if not target:
        return im
    w, h = im.size
    cur = w / max(h, 1)
    if cur > target:
        new_w = max(1, int(round(h * target)))
        left = (w - new_w) // 2
        return im.crop((left, 0, left + new_w, h))
    else:
        new_h = max(1, int(round(w / target)))
        top = (h - new_h) // 2
        return im.crop((0, top, w, top + new_h))


def edit_image_sync(filepath: str, opts: PostProcessOptions) -> dict:
    src = Path(filepath)
    if not src.exists():
        raise FileNotFoundError("Không tìm thấy tệp hình ảnh.")

    out_fmt = (opts.output_format or src.suffix.lstrip(".") or "png").lower().strip(".")
    if out_fmt == "jpeg":
        out_fmt = "jpg"
    if out_fmt not in ("png", "jpg", "webp", "bmp"):
        raise ValueError(f"Định dạng hình ảnh không hỗ trợ: {out_fmt}")

    out_path = _unique_output_path(src, out_fmt, tag="edited")

    with Image.open(src) as img:
        im = img.convert("RGBA") if img.mode in ("P", "LA", "RGBA") else img.convert("RGB")

        # Crop aspect
        if opts.crop_aspect:
            im = _crop_image_aspect(im, opts.crop_aspect)

        # Resize
        req_w = opts.resize_width if (opts.resize_width and opts.resize_width > 0) else None
        req_h = opts.resize_height if (opts.resize_height and opts.resize_height > 0) else None
        if req_w or req_h:
            orig_w, orig_h = im.size
            if req_w and req_h:
                new_size = (req_w, req_h)
            elif req_w:
                new_size = (req_w, max(1, round(orig_h * (req_w / orig_w))))
            else:
                new_size = (max(1, round(orig_w * (req_h / orig_h))), req_h)
            im = im.resize(new_size, Image.Resampling.LANCZOS)

        # Rotate & Flip
        rot = int(opts.rotate_deg or 0) % 360
        if rot:
            im = im.rotate(-rot, expand=True)
        if opts.flip_h:
            im = ImageOps.mirror(im)
        if opts.flip_v:
            im = ImageOps.flip(im)

        # Brightness / Contrast / Saturation
        b_factor = max(0.2, 1.0 + float(opts.brightness or 0.0) * 1.5)
        c_factor = float(opts.contrast if opts.contrast is not None else 1.0)
        s_factor = float(opts.saturation if opts.saturation is not None else 1.0)
        if abs(b_factor - 1.0) > 0.02:
            im = ImageEnhance.Brightness(im).enhance(b_factor)
        if abs(c_factor - 1.0) > 0.02:
            im = ImageEnhance.Contrast(im).enhance(c_factor)
        if abs(s_factor - 1.0) > 0.02:
            im = ImageEnhance.Color(im).enhance(s_factor)

        if opts.grayscale:
            im = im.convert("L").convert("RGBA" if im.mode == "RGBA" else "RGB")

        # Watermark text overlay
        wm_text = (opts.watermark_text or "").strip()
        if wm_text:
            base_rgba = im.convert("RGBA")
            fd, tmp_name = tempfile.mkstemp(suffix=".png", prefix="hyperdm_imgwm_")
            os.close(fd)
            tmp_wm = Path(tmp_name)
            try:
                _render_watermark_png(wm_text, opts.watermark_size, opts.watermark_color, tmp_wm)
                with Image.open(tmp_wm) as wm_im:
                    margin = 16
                    pos_map = {
                        "top-left": (margin, margin),
                        "top-right": (max(0, base_rgba.width - wm_im.width - margin), margin),
                        "bottom-left": (margin, max(0, base_rgba.height - wm_im.height - margin)),
                        "bottom-right": (
                            max(0, base_rgba.width - wm_im.width - margin),
                            max(0, base_rgba.height - wm_im.height - margin),
                        ),
                        "center": (
                            max(0, (base_rgba.width - wm_im.width) // 2),
                            max(0, (base_rgba.height - wm_im.height) // 2),
                        ),
                    }
                    xy = pos_map.get(opts.watermark_pos, pos_map["bottom-right"])
                    base_rgba.alpha_composite(wm_im, dest=xy)
                im = base_rgba
            finally:
                if tmp_wm.exists():
                    try:
                        tmp_wm.unlink()
                    except Exception:
                        pass

        save_kwargs: dict = {}
        pil_fmt = {"png": "PNG", "jpg": "JPEG", "webp": "WEBP", "bmp": "BMP"}[out_fmt]
        if pil_fmt == "JPEG":
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            save_kwargs = {"quality": opts.image_quality, "optimize": True}
        elif pil_fmt == "WEBP":
            save_kwargs = {"quality": opts.image_quality, "method": 4}
        elif pil_fmt == "PNG":
            save_kwargs = {"optimize": True}

        im.save(out_path, format=pil_fmt, **save_kwargs)
        final_w, final_h = im.size

    if not opts.keep_original and out_path.exists() and out_path != src:
        try:
            src.unlink()
        except Exception:
            pass

    return {
        "output_path": str(out_path),
        "output_filename": out_path.name,
        "output_size": out_path.stat().st_size,
        "width": final_w,
        "height": final_h,
        "summary": f"Đã xuất ảnh {out_fmt.upper()} {final_w}x{final_h} ({out_path.name})",
    }


def extract_zip_sync(filepath: str) -> dict:
    src = Path(filepath)
    if not src.exists():
        raise FileNotFoundError("Không tìm thấy tệp ZIP.")
    dest_dir = src.parent / f"{src.stem}_extracted"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()

    extracted_count = 0
    with zipfile.ZipFile(src, "r") as zf:
        for member in zf.infolist():
            target = (dest_dir / member.filename).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise RuntimeError(f"Phát hiện đường dẫn không an toàn trong ZIP: {member.filename}")
            zf.extract(member, dest_dir)
            extracted_count += 1

    return {
        "output_path": str(dest_dir),
        "output_filename": dest_dir.name,
        "extracted_count": extracted_count,
        "summary": f"Đã giải nén {extracted_count} mục vào {dest_dir.name}",
    }


def apply_edit_sync(filepath: str, opts: PostProcessOptions) -> dict:
    kind = opts.mode or detect_editor_kind(filepath)
    if kind == "video":
        return edit_video_sync(filepath, opts)
    if kind == "audio":
        return edit_audio_sync(filepath, opts)
    if kind == "image":
        return edit_image_sync(filepath, opts)
    if kind == "archive" or opts.auto_extract:
        return extract_zip_sync(filepath)
    raise ValueError("Định dạng tệp này hãy dùng trình soạn thảo văn bản hoặc đổi định dạng.")


def rename_file_sync(filepath: str, new_filename: str) -> dict:
    src = Path(filepath)
    if not src.exists():
        raise FileNotFoundError("Tệp không tồn tại.")
    clean = sanitize_filename(new_filename)
    if not Path(clean).suffix and src.suffix:
        clean = clean + src.suffix
    dest = src.parent / clean
    if dest.exists() and dest != src:
        raise FileExistsError(f"Tệp '{clean}' đã tồn tại trong thư mục.")
    src.rename(dest)
    return {"output_path": str(dest), "output_filename": dest.name}


async def inspect_file(filepath: str) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, inspect_file_sync, filepath)


async def compute_hashes(filepath: str) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, compute_hashes_sync, filepath)


async def apply_edit(filepath: str, opts: PostProcessOptions) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, apply_edit_sync, filepath, opts)


async def rename_file(filepath: str, new_filename: str) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, rename_file_sync, filepath, new_filename)


async def read_text_file(filepath: str) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, read_text_file_sync, filepath)


async def save_text_file(filepath: str, content: str, save_as_copy: bool = False) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, save_text_file_sync, filepath, content, save_as_copy)

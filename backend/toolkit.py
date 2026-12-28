from __future__ import annotations

import base64
import io
import math
import os
import re
import struct
import zipfile
from pathlib import Path
from typing import Any, Optional

import qrcode
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .config import sanitize_filename

try:
    import cv2
    import numpy as np

    HAS_OPENCV = True
except Exception:
    HAS_OPENCV = False


# =============================================================================
# VIETQR BANK DIRECTORY (NAPAS 247 BINs for EMVCo Standard)
# =============================================================================
VIETQR_BANKS: list[dict[str, str]] = [
    {"code": "VCB", "bin": "970436", "name": "Vietcombank"},
    {"code": "TCB", "bin": "970407", "name": "Techcombank"},
    {"code": "MB", "bin": "970422", "name": "MB Bank"},
    {"code": "BIDV", "bin": "970418", "name": "BIDV"},
    {"code": "ICB", "bin": "970415", "name": "VietinBank"},
    {"code": "ACB", "bin": "970416", "name": "ACB"},
    {"code": "VPB", "bin": "970432", "name": "VPBank"},
    {"code": "TPB", "bin": "970423", "name": "TPBank"},
    {"code": "VBA", "bin": "970405", "name": "Agribank"},
    {"code": "STB", "bin": "970403", "name": "Sacombank"},
    {"code": "VIB", "bin": "970441", "name": "VIB"},
    {"code": "HDB", "bin": "970437", "name": "HDBank"},
    {"code": "MSB", "bin": "970426", "name": "MSB"},
    {"code": "OCB", "bin": "970448", "name": "OCB"},
    {"code": "SHB", "bin": "970443", "name": "SHB"},
    {"code": "EIB", "bin": "970431", "name": "Eximbank"},
    {"code": "SEAB", "bin": "970440", "name": "SeABank"},
    {"code": "LPB", "bin": "970449", "name": "LPBank"},
    {"code": "CAKE", "bin": "546034", "name": "CAKE by VPBank"},
    {"code": "TIMO", "bin": "963388", "name": "Timo Digital Bank"},
]


def _load_vn_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load crisp Vietnamese-capable Unicode system font (Segoe UI / Arial / DejaVu)."""
    candidates = (
        [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\tahomabd.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\tahoma.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for fp in candidates:
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


# =============================================================================
# 1. REMOVE AI LABELS & METADATA + FREEHAND BRUSH INPAINTING
# =============================================================================
AI_SIGNATURE_RE = re.compile(
    r"(c2pa|jumbf|trainedAlgorithmicMedia|compositeWithTrainedAlgorithmicMedia|"
    r"DigitalSourceType|midjourney|dall[- ]?e|openai|firefly|imagen|gemini|"
    r"stable\s*diffusion|comfyui|automatic1111|novelai|leonardo\.ai|flux\.1|synthid)",
    re.IGNORECASE,
)

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_KEEP_CHUNKS = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND",
    b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP", b"sBIT", b"bKGD", b"pHYs", b"acTL", b"fcTL", b"fdAT",
}


def _detect_format(data: bytes, filename: str = "") -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if data.startswith(PNG_SIG):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext in ("jpg", "jpeg"):
        return "jpeg"
    if ext in ("png", "webp", "gif", "bmp", "tiff", "tif", "avif", "heic"):
        return ext
    return "unknown"


def _get_exif_orientation(data: bytes) -> int:
    try:
        with Image.open(io.BytesIO(data)) as im:
            exif = im.getexif()
            if exif:
                return int(exif.get(274, 1) or 1)
    except Exception:
        pass
    return 1


def inspect_ai_metadata(data: bytes, filename: str = "") -> dict[str, Any]:
    """Deep byte-level scan for AI labels, C2PA, IPTC, XMP, EXIF, and PNG AI prompts."""
    fmt = _detect_format(data, filename)
    findings: list[dict[str, str]] = []
    raw_entries: list[dict[str, str]] = []
    seen_keys: set[str] = set()

    def add_finding(tag: str, category: str, detail: str = "", raw_value: str = "") -> None:
        key = f"{category}:{tag}"
        if raw_value:
            raw_entries.append({"key": tag, "category": category, "value": raw_value[:1500]})
        if key in seen_keys:
            return
        seen_keys.add(key)
        findings.append({"tag": tag, "category": category, "detail": detail[:180]})

    if fmt == "jpeg":
        pos = 2
        n = len(data)
        while pos + 4 <= n:
            if data[pos] != 0xFF:
                break
            while pos < n and data[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = data[pos]
            pos += 1
            if marker in (0xD9, 0xDA):
                break
            if marker in (0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0x01):
                continue
            if pos + 2 > n:
                break
            seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
            if seg_len < 2 or pos + seg_len > n:
                break
            seg_body = data[pos + 2 : pos + seg_len]
            pos += seg_len

            if marker == 0xEB:  # APP11 = C2PA / JUMBF
                snippet = re.sub(r"[^\x20-\x7e]+", " ", seg_body.decode("latin-1", errors="ignore")).strip()
                add_finding("C2PA / Content Credentials (APP11)", "ai", "Chứng thực nội dung AI (JUMBF/C2PA)", snippet[:900])
            elif marker == 0xED:  # APP13 = IPTC / Photoshop IRB
                txt = seg_body.decode("latin-1", errors="ignore")
                clean_txt = re.sub(r"[^\x20-\x7e]+", " ", txt).strip()
                if "trainedAlgorithmicMedia" in txt or "DigitalSourceType" in txt:
                    add_finding("IPTC DigitalSourceType (AI)", "ai", "Nhãn nguồn tạo ảnh bằng thuật toán AI", clean_txt[:900])
                else:
                    add_finding("IPTC / Photoshop IRB (APP13)", "meta", "Dữ liệu bản quyền / phần mềm chỉnh sửa", clean_txt[:600])
            elif marker == 0xE1:  # APP1 = EXIF or XMP
                if seg_body.startswith(b"http://ns.adobe.com/xap/1.0/"):
                    xmp_txt = seg_body.decode("utf-8", errors="ignore")
                    m = AI_SIGNATURE_RE.search(xmp_txt)
                    if m:
                        add_finding(f"XMP Nhãn AI ({m.group(0)})", "ai", "Dữ liệu XMP chứa dấu hiệu công cụ AI", xmp_txt[:1200])
                    else:
                        add_finding("XMP Metadata", "meta", "Lịch sử chỉnh sửa / phần mềm XMP", xmp_txt[:900])
                elif seg_body.startswith(b"Exif\x00\x00"):
                    exif_txt = seg_body.decode("latin-1", errors="ignore")
                    clean_ex = re.sub(r"[^\x20-\x7e]+", " ", exif_txt).strip()
                    m = AI_SIGNATURE_RE.search(exif_txt)
                    if m:
                        add_finding(f"EXIF Nhãn AI ({m.group(0)})", "ai", "EXIF chứa thông tin trình tạo AI", clean_ex[:900])
                    else:
                        add_finding("EXIF (Thiết bị / Ngày giờ / GPS)", "meta", "Thông tin phần mềm, ngày chụp, vị trí", clean_ex[:700])
            elif marker == 0xFE:  # COM
                com_txt = seg_body.decode("utf-8", errors="ignore").strip()
                if AI_SIGNATURE_RE.search(com_txt):
                    add_finding("JPEG Comment (AI)", "ai", com_txt[:140], com_txt)
                elif com_txt:
                    add_finding("JPEG Comment", "meta", com_txt[:140], com_txt)

    elif fmt == "png":
        pos = 8
        n = len(data)
        while pos + 12 <= n:
            length = struct.unpack(">I", data[pos : pos + 4])[0]
            ctype = data[pos + 4 : pos + 8]
            cdata = data[pos + 8 : pos + 8 + length]
            pos += 12 + length
            if ctype == b"caBX":
                snippet = re.sub(r"[^\x20-\x7e]+", " ", cdata.decode("latin-1", errors="ignore")).strip()
                add_finding("C2PA / Content Credentials (caBX)", "ai", "Chứng thực nội dung AI trong PNG", snippet[:900])
            elif ctype == b"eXIf":
                add_finding("EXIF (eXIf chunk)", "meta", "Thông tin phần mềm / thiết bị trong PNG", "")
            elif ctype in (b"tEXt", b"iTXt", b"zTXt"):
                raw_txt = cdata.decode("utf-8", errors="ignore")
                parts = raw_txt.split("\x00", 1)
                key_name = parts[0].strip() or ctype.decode("ascii", errors="ignore")
                val_txt = parts[1].replace("\x00", " ").strip() if len(parts) > 1 else ""
                if key_name.lower() in ("parameters", "prompt", "workflow", "comment", "description", "software", "source") or AI_SIGNATURE_RE.search(raw_txt):
                    add_finding(
                        f"PNG Prompt / Tag ({key_name})",
                        "ai",
                        "Prompt / thông số sinh ảnh (Stable Diffusion / ComfyUI / AI)",
                        val_txt or raw_txt,
                    )
                else:
                    add_finding(f"PNG Text ({key_name})", "meta", (val_txt or raw_txt)[:140], val_txt or raw_txt)
            elif ctype == b"tIME":
                add_finding("PNG Timestamp (tIME)", "meta", "Dấu thời gian chỉnh sửa", "")

    elif fmt == "webp":
        pos = 12
        n = len(data)
        while pos + 8 <= n:
            fourcc = data[pos : pos + 4]
            clen = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
            cdata = data[pos + 8 : pos + 8 + clen]
            pos += 8 + clen + (clen % 2)
            if fourcc in (b"C2PA", b"JUMB"):
                snippet = re.sub(r"[^\x20-\x7e]+", " ", cdata.decode("latin-1", errors="ignore")).strip()
                add_finding("C2PA / Content Credentials (WebP)", "ai", "Chứng thực nội dung AI trong WebP", snippet[:900])
            elif fourcc == b"XMP ":
                xmp_txt = cdata.decode("utf-8", errors="ignore")
                m = AI_SIGNATURE_RE.search(xmp_txt)
                if m:
                    add_finding(f"XMP Nhãn AI ({m.group(0)})", "ai", "Dữ liệu XMP chứa dấu hiệu AI", xmp_txt[:1200])
                else:
                    add_finding("XMP Metadata (WebP)", "meta", "Thông tin XMP nhúng trong WebP", xmp_txt[:900])
            elif fourcc == b"EXIF":
                add_finding("EXIF Metadata (WebP)", "meta", "Thông tin phần mềm / ngày giờ / GPS", "")

    else:
        try:
            with Image.open(io.BytesIO(data)) as im:
                for k, v in (im.info or {}).items():
                    if k.lower() in ("icc_profile", "transparency", "duration", "loop", "background", "dpi"):
                        continue
                    s = str(v)
                    is_ai = bool(AI_SIGNATURE_RE.search(f"{k} {s}"))
                    add_finding(f"Metadata ({k})", "ai" if is_ai else "meta", s[:140], s[:1000])
        except Exception:
            pass

    return {
        "format": fmt,
        "findings": findings,
        "raw_entries": raw_entries,
        "ai_count": sum(1 for f in findings if f["category"] == "ai"),
        "meta_count": len(findings),
    }


def _strip_jpeg_lossless(data: bytes) -> bytes:
    out = bytearray(b"\xff\xd8")
    pos = 2
    n = len(data)
    while pos < n:
        if data[pos] != 0xFF:
            out.extend(data[pos:])
            break
        marker_start = pos
        while pos < n and data[pos] == 0xFF:
            pos += 1
        if pos >= n:
            break
        marker = data[pos]
        pos += 1

        if marker == 0xDA:
            out.extend(data[marker_start:])
            break
        if marker == 0xD9:
            out.extend(b"\xff\xd9")
            break
        if marker in (0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0x01):
            out.extend(bytes([0xFF, marker]))
            continue
        if pos + 2 > n:
            break
        seg_len = struct.unpack(">H", data[pos : pos + 2])[0]
        if seg_len < 2 or pos + seg_len > n:
            out.extend(data[marker_start:])
            break
        seg_end = pos + seg_len
        seg_body = data[pos + 2 : seg_end]

        drop = False
        if marker in (0xE1, 0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xEB, 0xEC, 0xED, 0xEF, 0xFE):
            drop = True
        elif marker == 0xE2 and not seg_body.startswith(b"ICC_PROFILE\x00"):
            drop = True

        if not drop:
            out.extend(b"\xff")
            out.append(marker)
            out.extend(data[pos:seg_end])
        pos = seg_end

    return bytes(out)


def _strip_png_lossless(data: bytes) -> bytes:
    out = bytearray(PNG_SIG)
    pos = 8
    n = len(data)
    while pos + 12 <= n:
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk_end = pos + 12 + length
        if chunk_end > n:
            break
        if ctype in PNG_KEEP_CHUNKS:
            out.extend(data[pos:chunk_end])
        pos = chunk_end
        if ctype == b"IEND":
            break
    return bytes(out)


def _strip_webp_lossless(data: bytes) -> bytes:
    pos = 12
    n = len(data)
    chunks: list[tuple[bytes, bytes]] = []
    drop_fourccs = {b"EXIF", b"XMP ", b"C2PA", b"JUMB"}

    while pos + 8 <= n:
        fourcc = data[pos : pos + 4]
        clen = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        cdata = data[pos + 8 : pos + 8 + clen]
        pos += 8 + clen + (clen % 2)
        if fourcc in drop_fourccs:
            continue
        if fourcc == b"VP8X" and len(cdata) >= 10:
            b_arr = bytearray(cdata)
            b_arr[0] &= ~(0x08 | 0x04)
            cdata = bytes(b_arr)
        chunks.append((fourcc, cdata))

    body = bytearray(b"WEBP")
    for fourcc, cdata in chunks:
        body.extend(fourcc)
        body.extend(struct.pack("<I", len(cdata)))
        body.extend(cdata)
        if len(cdata) % 2 == 1:
            body.append(0)
    return b"RIFF" + struct.pack("<I", len(body)) + bytes(body)


def _inpaint_with_mask(im: Image.Image, mask_arr: Any, radius: int = 5) -> Image.Image:
    if not HAS_OPENCV:
        return im
    has_alpha = im.mode in ("RGBA", "LA")
    alpha_band = im.getchannel("A") if has_alpha else None
    rgb = im.convert("RGB")
    arr = np.array(rgb)
    # Slight dilation catches anti-aliased edges of white/semi-transparent AI watermarks cleanly
    kernel = np.ones((3, 3), np.uint8)
    dilated = cv2.dilate(mask_arr, kernel, iterations=1)
    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    cleaned_bgr = cv2.inpaint(bgr, dilated, inpaintRadius=radius, flags=cv2.INPAINT_TELEA)
    cleaned_rgb = cv2.cvtColor(cleaned_bgr, cv2.COLOR_BGR2RGB)
    out = Image.fromarray(cleaned_rgb, mode="RGB")
    if alpha_band is not None:
        out.putalpha(alpha_band)
    return out


def _inpaint_corner_watermark(im: Image.Image, corner: str = "bottom-right", size_pct: int = 8) -> Image.Image:
    if not HAS_OPENCV:
        return im
    w, h = im.size
    pct = max(3, min(22, int(size_pct))) / 100.0
    box_w = max(24, int(w * pct))
    box_h = max(24, int(h * pct))
    pad = max(4, int(min(w, h) * 0.008))

    mask = np.zeros((h, w), dtype=np.uint8)
    if corner == "bottom-left":
        mask[max(0, h - box_h - pad) : h, 0 : min(w, box_w + pad)] = 255
    elif corner == "top-right":
        mask[0 : min(h, box_h + pad), max(0, w - box_w - pad) : w] = 255
    elif corner == "top-left":
        mask[0 : min(h, box_h + pad), 0 : min(w, box_w + pad)] = 255
    else:
        mask[max(0, h - box_h - pad) : h, max(0, w - box_w - pad) : w] = 255
    return _inpaint_with_mask(im, mask, radius=5)


def _inpaint_custom_brush_mask(im: Image.Image, mask_bytes: bytes) -> Image.Image:
    if not HAS_OPENCV or not mask_bytes:
        return im
    with Image.open(io.BytesIO(mask_bytes)) as m_im:
        m_rgba = m_im.convert("RGBA").resize(im.size, Image.Resampling.NEAREST)
        alpha = np.array(m_rgba.getchannel("A"))
        mask = np.where(alpha > 16, 255, 0).astype(np.uint8)
    if not np.any(mask):
        return im
    return _inpaint_with_mask(im, mask, radius=6)


def remove_ai_labels(
    data: bytes,
    filename: str = "image.png",
    compress_also: bool = False,
    output_format: str = "keep",
    quality: int = 82,
    max_edge: int = 0,
    erase_corner_logo: bool = False,
    corner_pos: str = "bottom-right",
    corner_size_pct: int = 8,
    custom_mask_bytes: Optional[bytes] = None,
) -> dict[str, Any]:
    """Strip AI labels & metadata (lossless by default) with optional compression, corner eraser, or freehand brush inpainting."""
    inspection = inspect_ai_metadata(data, filename)
    fmt = inspection["format"]
    orig_size = len(data)
    stem = sanitize_filename(Path(filename).stem or "cleaned_image")

    has_brush = bool(custom_mask_bytes)
    needs_reencode = bool(compress_also or erase_corner_logo or has_brush)
    orientation = _get_exif_orientation(data) if fmt in ("jpeg", "webp") else 1
    if orientation != 1:
        needs_reencode = True

    if not needs_reencode and fmt in ("jpeg", "png", "webp"):
        if fmt == "jpeg":
            out_bytes = _strip_jpeg_lossless(data)
            out_ext = "jpg"
            mime = "image/jpeg"
        elif fmt == "png":
            out_bytes = _strip_png_lossless(data)
            out_ext = "png"
            mime = "image/png"
        else:
            out_bytes = _strip_webp_lossless(data)
            out_ext = "webp"
            mime = "image/webp"

        with Image.open(io.BytesIO(out_bytes)) as im:
            w, h = im.size
        mode_note = "Lossless 100% (giữ nguyên điểm ảnh gốc)"
    else:
        with Image.open(io.BytesIO(data)) as raw_im:
            im = ImageOps.exif_transpose(raw_im)
            if has_brush and custom_mask_bytes:
                im = _inpaint_custom_brush_mask(im, custom_mask_bytes)
            if erase_corner_logo:
                im = _inpaint_corner_watermark(im, corner=corner_pos, size_pct=corner_size_pct)

            if compress_also and max_edge and max_edge > 0:
                if max(im.size) > max_edge:
                    im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

            target_fmt = (output_format or "keep").lower()
            if target_fmt == "keep":
                target_fmt = "jpg" if fmt == "jpeg" else (fmt if fmt in ("png", "webp") else "png")

            buf = io.BytesIO()
            q = max(10, min(100, int(quality)))
            if target_fmt in ("jpg", "jpeg"):
                if im.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", im.size, (255, 255, 255))
                    rgba = im.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[3])
                    im_save = bg
                else:
                    im_save = im.convert("RGB")
                im_save.save(buf, format="JPEG", quality=q, optimize=True, progressive=True)
                out_ext = "jpg"
                mime = "image/jpeg"
            elif target_fmt == "webp":
                im_save = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                im_save.save(buf, format="WEBP", quality=q, method=6)
                out_ext = "webp"
                mime = "image/webp"
            else:
                im_save = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                im_save.save(buf, format="PNG", optimize=True, compress_level=9)
                out_ext = "png"
                mime = "image/png"

            w, h = im.size
            out_bytes = buf.getvalue()
            notes = []
            if has_brush:
                notes.append("đã xóa vùng tô cọ (OpenCV)")
            if erase_corner_logo:
                notes.append("đã xóa logo góc AI")
            if compress_also:
                notes.append(f"nén {out_ext.upper()} Q{q}")
            if orientation != 1:
                notes.append("giữ đúng hướng ảnh")
            mode_note = "Đã xóa sạch nhãn AI" + (f" + {', '.join(notes)}" if notes else "")

    verify_after = inspect_ai_metadata(out_bytes, f"{stem}.{out_ext}")
    out_size = len(out_bytes)
    saved = orig_size - out_size
    saved_pct = round((saved / orig_size) * 100, 1) if orig_size > 0 else 0.0

    return {
        "filename": f"{stem}_clean.{out_ext}",
        "mime": mime,
        "width": w,
        "height": h,
        "original_size": orig_size,
        "output_size": out_size,
        "saved_bytes": saved,
        "saved_pct": saved_pct,
        "findings": inspection["findings"],
        "raw_entries": inspection["raw_entries"],
        "ai_removed": inspection["ai_count"],
        "meta_removed": inspection["meta_count"],
        "remaining_meta": verify_after["meta_count"],
        "mode_note": mode_note,
        "data_url": f"data:{mime};base64,{base64.b64encode(out_bytes).decode('ascii')}",
    }


# =============================================================================
# 2. UNIVERSAL QR CODE STUDIO PRO (10 TYPES + GRADIENTS + FRAMES + DECODER + BATCH)
# =============================================================================
def _crc16_ccitt(payload: str) -> str:
    crc = 0xFFFF
    for b in payload.encode("utf-8"):
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def _tlv(tag: str, val: str) -> str:
    return f"{tag}{len(val.encode('utf-8')):02d}{val}"


def _build_vietqr_payload(bank_bin: str, account_no: str, amount: str = "", memo: str = "") -> str:
    bin_clean = re.sub(r"\D", "", bank_bin or "")
    acc_clean = re.sub(r"\s+", "", account_no or "")
    if not bin_clean or not acc_clean:
        raise ValueError("Vui lòng chọn ngân hàng và nhập số tài khoản.")

    ben_info = _tlv("00", bin_clean) + _tlv("01", acc_clean)
    merchant_acc = _tlv("00", "A000000727") + _tlv("01", ben_info) + _tlv("02", "QRIBFTTA")

    parts = [
        _tlv("00", "01"),
        _tlv("01", "12" if amount and re.sub(r"\D", "", amount) else "11"),
        _tlv("38", merchant_acc),
        _tlv("53", "704"),
    ]
    amt_digits = re.sub(r"\D", "", amount or "")
    if amt_digits and int(amt_digits) > 0:
        parts.append(_tlv("54", str(int(amt_digits))))
    parts.append(_tlv("58", "VN"))
    memo_clean = (memo or "").strip()[:70]
    if memo_clean:
        parts.append(_tlv("62", _tlv("08", memo_clean)))

    body = "".join(parts) + "6304"
    return body + _crc16_ccitt(body)


def _wifi_escape(s: str) -> str:
    return re.sub(r"([\\;,:\"])", r"\\\1", s or "")


def build_qr_payload(qr_type: str, fields: dict[str, Any]) -> str:
    t = (qr_type or "url").lower()
    if t == "url":
        u = str(fields.get("url") or "").strip()
        if not u:
            raise ValueError("Vui lòng nhập đường link (URL).")
        if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", u):
            u = "https://" + u
        return u

    if t == "text":
        txt = str(fields.get("text") or "").strip()
        if not txt:
            raise ValueError("Vui lòng nhập nội dung văn bản.")
        return txt

    if t == "wifi":
        ssid = str(fields.get("ssid") or "").strip()
        if not ssid:
            raise ValueError("Vui lòng nhập tên mạng Wi-Fi (SSID).")
        pwd = str(fields.get("password") or "")
        enc = str(fields.get("encryption") or "WPA").upper()
        if enc not in ("WPA", "WEP", "NOPASS"):
            enc = "WPA"
        hidden = "true" if fields.get("hidden") else "false"
        return f"WIFI:T:{enc};S:{_wifi_escape(ssid)};P:{_wifi_escape(pwd)};H:{hidden};;"

    if t == "vcard":
        name = str(fields.get("full_name") or "").strip()
        if not name:
            raise ValueError("Vui lòng nhập họ và tên cho danh thiếp.")
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{name}", f"N:{name};;;;"]
        if fields.get("phone"):
            lines.append(f"TEL;TYPE=CELL:{str(fields['phone']).strip()}")
        if fields.get("email"):
            lines.append(f"EMAIL:{str(fields['email']).strip()}")
        if fields.get("org"):
            lines.append(f"ORG:{str(fields['org']).strip()}")
        if fields.get("title"):
            lines.append(f"TITLE:{str(fields['title']).strip()}")
        if fields.get("website"):
            lines.append(f"URL:{str(fields['website']).strip()}")
        if fields.get("address"):
            lines.append(f"ADR:;;{str(fields['address']).strip()};;;;")
        lines.append("END:VCARD")
        return "\n".join(lines)

    if t == "email":
        to = str(fields.get("to") or "").strip()
        if not to:
            raise ValueError("Vui lòng nhập địa chỉ email người nhận.")
        from urllib.parse import quote

        params = []
        if fields.get("subject"):
            params.append(f"subject={quote(str(fields['subject']).strip())}")
        if fields.get("body"):
            params.append(f"body={quote(str(fields['body']).strip())}")
        return f"mailto:{to}" + ("?" + "&".join(params) if params else "")

    if t == "phone":
        ph = re.sub(r"\s+", "", str(fields.get("phone") or ""))
        if not ph:
            raise ValueError("Vui lòng nhập số điện thoại.")
        return f"tel:{ph}"

    if t == "sms":
        ph = re.sub(r"\s+", "", str(fields.get("phone") or ""))
        if not ph:
            raise ValueError("Vui lòng nhập số điện thoại nhận SMS.")
        msg = str(fields.get("message") or "").strip()
        return f"SMSTO:{ph}:{msg}"

    if t == "vietqr":
        return _build_vietqr_payload(
            bank_bin=str(fields.get("bank_bin") or ""),
            account_no=str(fields.get("account_no") or ""),
            amount=str(fields.get("amount") or ""),
            memo=str(fields.get("memo") or ""),
        )

    if t == "geo":
        lat = str(fields.get("lat") or "").strip()
        lng = str(fields.get("lng") or "").strip()
        if not lat or not lng:
            raise ValueError("Vui lòng nhập đầy đủ Vĩ độ và Kinh độ.")
        return f"geo:{lat},{lng}"

    if t == "event":
        summary = str(fields.get("summary") or "").strip()
        if not summary:
            raise ValueError("Vui lòng nhập tên sự kiện.")

        def fmt_dt(v: str) -> str:
            digits = re.sub(r"\D", "", v or "")
            if len(digits) >= 12:
                return f"{digits[:8]}T{digits[8:12]}00"
            if len(digits) >= 8:
                return f"{digits[:8]}T090000"
            return "20260101T090000"

        lines = [
            "BEGIN:VEVENT",
            f"SUMMARY:{summary}",
            f"DTSTART:{fmt_dt(str(fields.get('start') or ''))}",
            f"DTEND:{fmt_dt(str(fields.get('end') or fields.get('start') or ''))}",
        ]
        if fields.get("location"):
            lines.append(f"LOCATION:{str(fields['location']).strip()}")
        if fields.get("description"):
            lines.append(f"DESCRIPTION:{str(fields['description']).strip()}")
        lines.append("END:VEVENT")
        return "\n".join(lines)

    raise ValueError(f"Loại mã QR không hỗ trợ: {qr_type}")


def _parse_hex_rgba(color: str, fallback: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    c = (color or "").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) == 6:
        try:
            return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255)
        except Exception:
            pass
    return fallback


def _lerp_color(c1: tuple[int, int, int, int], c2: tuple[int, int, int, int], t: float) -> tuple[int, int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
        255,
    )


def _is_finder_module(r: int, c: int, n: int) -> bool:
    return (r < 7 and c < 7) or (r < 7 and c >= n - 7) or (r >= n - 7 and c < 7)


def _apply_qr_frame_png(
    qr_img: Image.Image,
    frame_style: str,
    frame_text: str,
    frame_subtext: str,
    frame_color: str,
    bg_rgba: tuple[int, int, int, int],
) -> Image.Image:
    if not frame_style or frame_style == "none":
        return qr_img

    w, h = qr_img.size
    accent = _parse_hex_rgba(frame_color, (14, 165, 233, 255))
    pad = max(24, int(w * 0.065))
    banner_h = max(84, int(w * 0.19)) if frame_subtext else max(64, int(w * 0.145))
    title_txt = (frame_text or "QUÉT MÃ QR").strip()
    sub_txt = (frame_subtext or "").strip()

    f_title = _load_vn_font(max(22, int(w * 0.058)), bold=True)
    f_sub = _load_vn_font(max(16, int(w * 0.036)), bold=False)

    if frame_style == "top-banner":
        cw = w + pad * 2
        ch = h + pad * 2 + banner_h
        card = Image.new("RGBA", (cw, ch), (255, 255, 255, 255) if bg_rgba[3] == 0 else bg_rgba)
        draw = ImageDraw.Draw(card)
        rad = max(18, int(w * 0.04))
        draw.rounded_rectangle([pad // 2, pad // 2, cw - pad // 2, banner_h + pad // 2], radius=rad, fill=accent)
        # Centered text
        tb = draw.textbbox((0, 0), title_txt, font=f_title)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        ty = pad // 2 + (banner_h - th) // 2 - (int(w * 0.022) if sub_txt else 0)
        draw.text(((cw - tw) // 2, ty), title_txt, fill=(255, 255, 255, 255), font=f_title)
        if sub_txt:
            sb = draw.textbbox((0, 0), sub_txt, font=f_sub)
            sw = sb[2] - sb[0]
            draw.text(((cw - sw) // 2, ty + th + max(6, int(w * 0.014))), sub_txt, fill=(240, 249, 255, 235), font=f_sub)
        card.paste(qr_img, (pad, banner_h + pad), qr_img)
        return card

    if frame_style == "card-modern":
        cw = w + pad * 2
        ch = h + pad * 2 + banner_h + int(pad * 0.5)
        card = Image.new("RGBA", (cw, ch), (248, 250, 252, 255))
        draw = ImageDraw.Draw(card)
        rad = max(24, int(w * 0.05))
        border_w = max(6, int(w * 0.012))
        draw.rounded_rectangle([border_w, border_w, cw - border_w, ch - border_w], radius=rad, fill=(255, 255, 255, 255), outline=accent, width=border_w)
        # Top thin accent bar
        bar_h = max(12, int(w * 0.024))
        draw.rounded_rectangle([pad, pad // 2 + border_w, cw - pad, pad // 2 + border_w + bar_h], radius=bar_h // 2, fill=accent)
        card.paste(qr_img, (pad, pad + bar_h + border_w), qr_img)
        base_y = pad + bar_h + border_w + h + int(pad * 0.35)
        tb = draw.textbbox((0, 0), title_txt, font=f_title)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        draw.text(((cw - tw) // 2, base_y), title_txt, fill=accent, font=f_title)
        if sub_txt:
            sb = draw.textbbox((0, 0), sub_txt, font=f_sub)
            sw = sb[2] - sb[0]
            draw.text(((cw - sw) // 2, base_y + th + max(8, int(w * 0.016))), sub_txt, fill=(71, 85, 105, 255), font=f_sub)
        return card

    # Default: "bottom-banner"
    cw = w + pad * 2
    ch = h + pad * 2 + banner_h
    card = Image.new("RGBA", (cw, ch), (255, 255, 255, 255) if bg_rgba[3] == 0 else bg_rgba)
    draw = ImageDraw.Draw(card)
    rad = max(18, int(w * 0.04))
    card.paste(qr_img, (pad, pad), qr_img)
    by0 = h + pad + pad // 3
    by1 = ch - pad // 2
    draw.rounded_rectangle([pad // 2, by0, cw - pad // 2, by1], radius=rad, fill=accent)
    tb = draw.textbbox((0, 0), title_txt, font=f_title)
    tw, th = tb[2] - tb[0], tb[3] - tb[1]
    ty = by0 + ((by1 - by0) - th) // 2 - (int(w * 0.022) if sub_txt else 0)
    draw.text(((cw - tw) // 2, ty), title_txt, fill=(255, 255, 255, 255), font=f_title)
    if sub_txt:
        sb = draw.textbbox((0, 0), sub_txt, font=f_sub)
        sw = sb[2] - sb[0]
        draw.text(((cw - sw) // 2, ty + th + max(6, int(w * 0.014))), sub_txt, fill=(240, 249, 255, 235), font=f_sub)
    return card


def generate_qr_code(
    qr_type: str,
    fields: dict[str, Any],
    fg_color: str = "#0f172a",
    fg_color_2: Optional[str] = None,
    gradient_dir: str = "none",
    bg_color: str = "#ffffff",
    transparent_bg: bool = False,
    dot_style: str = "square",
    eye_style: Optional[str] = None,
    ecc: str = "M",
    margin: int = 2,
    size: int = 1024,
    logo_bytes: Optional[bytes] = None,
    frame_style: str = "none",
    frame_text: str = "",
    frame_subtext: str = "",
    frame_color: str = "#0ea5e9",
) -> dict[str, Any]:
    """Generate pro custom-styled QR code with optional gradient, eye style, logo, and printable card frame."""
    payload = build_qr_payload(qr_type, fields)
    ecc_map = {
        "L": qrcode.constants.ERROR_CORRECT_L,
        "M": qrcode.constants.ERROR_CORRECT_M,
        "Q": qrcode.constants.ERROR_CORRECT_Q,
        "H": qrcode.constants.ERROR_CORRECT_H,
    }
    effective_ecc = "H" if logo_bytes else (ecc.upper() if ecc.upper() in ecc_map else "M")
    border = max(0, min(8, int(margin)))
    out_size = max(256, min(4096, int(size)))
    style = dot_style if dot_style in ("square", "rounded", "circle", "diamond") else "square"
    e_style = eye_style if eye_style in ("square", "rounded", "circle") else ("rounded" if style != "square" else "square")
    grad = gradient_dir if gradient_dir in ("none", "linear-diag", "linear-vert", "radial") else "none"

    qr = qrcode.QRCode(
        version=None,
        error_correction=ecc_map[effective_ecc],
        box_size=10,
        border=0,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    n = len(matrix)
    total_modules = n + border * 2

    render_size = min(4096, out_size * 2 if style != "square" and out_size <= 1024 else out_size)
    fg1 = _parse_hex_rgba(fg_color, (15, 23, 42, 255))
    fg2 = _parse_hex_rgba(fg_color_2 or fg_color, fg1)
    bg_rgba = (0, 0, 0, 0) if transparent_bg else _parse_hex_rgba(bg_color, (255, 255, 255, 255))

    canvas = Image.new("RGBA", (render_size, render_size), bg_rgba)
    draw = ImageDraw.Draw(canvas)
    mod_px = render_size / total_modules

    def module_color(r: int, c: int) -> tuple[int, int, int, int]:
        if grad == "none" or fg1 == fg2:
            return fg1
        if grad == "linear-vert":
            t = r / max(1, n - 1)
        elif grad == "radial":
            dx = (c - n / 2) / max(1, n / 2)
            dy = (r - n / 2) / max(1, n / 2)
            t = min(1.0, math.hypot(dx, dy))
        else:  # linear-diag
            t = (r + c) / max(1, 2 * (n - 1))
        return _lerp_color(fg1, fg2, t)

    for r in range(n):
        row = matrix[r]
        for c in range(n):
            if not row[c]:
                continue
            x0 = (c + border) * mod_px
            y0 = (r + border) * mod_px
            x1 = x0 + mod_px
            y1 = y0 + mod_px
            col = module_color(r, c)
            is_eye = _is_finder_module(r, c, n)
            cur_style = e_style if is_eye else style

            if cur_style == "circle":
                pad = mod_px * (0.04 if is_eye else 0.08)
                draw.ellipse([x0 + pad, y0 + pad, x1 - pad, y1 - pad], fill=col)
            elif cur_style == "diamond":
                mx, my = (x0 + x1) / 2, (y0 + y1) / 2
                draw.polygon([(mx, y0), (x1, my), (mx, y1), (x0, my)], fill=col)
            elif cur_style == "rounded":
                rad = mod_px * (0.28 if is_eye else 0.36)
                pad = 0.0 if is_eye else mod_px * 0.04
                draw.rounded_rectangle([x0 + pad, y0 + pad, x1 - pad, y1 - pad], radius=rad, fill=col)
            else:
                draw.rectangle([x0, y0, x1 + 0.5, y1 + 0.5], fill=col)

    logo_data_uri = None
    if logo_bytes:
        try:
            with Image.open(io.BytesIO(logo_bytes)) as lim:
                lim = ImageOps.exif_transpose(lim).convert("RGBA")
                max_logo = int(render_size * 0.21)
                lim.thumbnail((max_logo, max_logo), Image.Resampling.LANCZOS)
                lw, lh = lim.size
                pad = max(8, int(render_size * 0.018))
                bx0 = (render_size - lw) // 2 - pad
                by0 = (render_size - lh) // 2 - pad
                bx1 = bx0 + lw + pad * 2
                by1 = by0 + lh + pad * 2
                plate_color = (255, 255, 255, 255) if transparent_bg else bg_rgba
                draw.rounded_rectangle([bx0, by0, bx1, by1], radius=max(10, int(pad * 1.4)), fill=plate_color)
                canvas.paste(lim, ((render_size - lw) // 2, (render_size - lh) // 2), lim)

                lbuf = io.BytesIO()
                lim.save(lbuf, format="PNG")
                logo_data_uri = f"data:image/png;base64,{base64.b64encode(lbuf.getvalue()).decode('ascii')}"
        except Exception:
            pass

    if render_size != out_size:
        canvas = canvas.resize((out_size, out_size), Image.Resampling.LANCZOS)

    if frame_style and frame_style != "none":
        canvas = _apply_qr_frame_png(canvas, frame_style, frame_text, frame_subtext, frame_color, bg_rgba)

    png_buf = io.BytesIO()
    canvas.save(png_buf, format="PNG", optimize=True)
    png_bytes = png_buf.getvalue()

    # --- Build Vector SVG ---
    fg1_hex = f"#{fg1[0]:02x}{fg1[1]:02x}{fg1[2]:02x}"
    fg2_hex = f"#{fg2[0]:02x}{fg2[1]:02x}{fg2[2]:02x}"
    bg_hex = f"#{bg_rgba[0]:02x}{bg_rgba[1]:02x}{bg_rgba[2]:02x}"
    fill_ref = fg1_hex
    defs = ""
    if grad != "none" and fg1_hex != fg2_hex:
        fill_ref = "url(#qrGrad)"
        if grad == "linear-vert":
            defs = f'<defs><linearGradient id="qrGrad" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="{fg1_hex}"/><stop offset="100%" stop-color="{fg2_hex}"/></linearGradient></defs>'
        elif grad == "radial":
            defs = f'<defs><radialGradient id="qrGrad" cx="50%" cy="50%" r="55%"><stop offset="0%" stop-color="{fg1_hex}"/><stop offset="100%" stop-color="{fg2_hex}"/></radialGradient></defs>'
        else:
            defs = f'<defs><linearGradient id="qrGrad" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="{fg1_hex}"/><stop offset="100%" stop-color="{fg2_hex}"/></linearGradient></defs>'

    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_modules} {total_modules}" width="{out_size}" height="{out_size}" shape-rendering="geometricPrecision">',
        defs,
    ]
    if not transparent_bg:
        svg_parts.append(f'<rect width="{total_modules}" height="{total_modules}" fill="{bg_hex}"/>')

    for r in range(n):
        row = matrix[r]
        for c in range(n):
            if not row[c]:
                continue
            x = c + border
            y = r + border
            is_eye = _is_finder_module(r, c, n)
            cur_style = e_style if is_eye else style
            if cur_style == "circle":
                svg_parts.append(f'<circle cx="{x + 0.5:.2f}" cy="{y + 0.5:.2f}" r="0.43" fill="{fill_ref}"/>')
            elif cur_style == "diamond":
                svg_parts.append(f'<polygon points="{x + 0.5:.2f},{y} {x + 1},{y + 0.5:.2f} {x + 0.5:.2f},{y + 1} {x},{y + 0.5:.2f}" fill="{fill_ref}"/>')
            elif cur_style == "rounded":
                rx = "0.28" if is_eye else "0.35"
                svg_parts.append(f'<rect x="{x + 0.03:.2f}" y="{y + 0.03:.2f}" width="0.94" height="0.94" rx="{rx}" fill="{fill_ref}"/>')
            else:
                svg_parts.append(f'<rect x="{x}" y="{y}" width="1.02" height="1.02" fill="{fill_ref}"/>')

    if logo_data_uri:
        ls = total_modules * 0.21
        lpad = total_modules * 0.025
        lx = (total_modules - ls) / 2
        ly = (total_modules - ls) / 2
        plate_hex = "#ffffff" if transparent_bg else bg_hex
        svg_parts.append(
            f'<rect x="{lx - lpad:.2f}" y="{ly - lpad:.2f}" width="{ls + lpad * 2:.2f}" height="{ls + lpad * 2:.2f}" rx="{lpad * 1.4:.2f}" fill="{plate_hex}"/>'
        )
        svg_parts.append(
            f'<image href="{logo_data_uri}" x="{lx:.2f}" y="{ly:.2f}" width="{ls:.2f}" height="{ls:.2f}" preserveAspectRatio="xMidYMid meet"/>'
        )

    svg_parts.append("</svg>")
    svg_text = "".join(svg_parts)

    return {
        "payload": payload,
        "qr_type": qr_type,
        "ecc_used": effective_ecc,
        "modules": n,
        "size": out_size,
        "width": canvas.size[0],
        "height": canvas.size[1],
        "png_size": len(png_bytes),
        "png_data_url": f"data:image/png;base64,{base64.b64encode(png_bytes).decode('ascii')}",
        "svg_text": svg_text,
        "svg_data_url": f"data:image/svg+xml;base64,{base64.b64encode(svg_text.encode('utf-8')).decode('ascii')}",
    }


def decode_qr_from_image(data: bytes) -> dict[str, Any]:
    """Decode QR code from any image (screenshot, photo, pasted PNG) using OpenCV multi-pass detector."""
    if not HAS_OPENCV:
        raise RuntimeError("Thiếu OpenCV để giải mã QR.")
    with Image.open(io.BytesIO(data)) as raw_im:
        im = ImageOps.exif_transpose(raw_im).convert("RGB")
        arr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)

    detector = cv2.QRCodeDetector()
    decoded = ""
    candidates = [arr]
    gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    candidates.append(gray)
    # Add upscaled + adaptive threshold passes for small/low-contrast screenshots
    if min(arr.shape[:2]) < 400:
        candidates.append(cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC))
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    candidates.append(otsu)

    for cand in candidates:
        try:
            txt, _, _ = detector.detectAndDecode(cand)
            if txt and txt.strip():
                decoded = txt.strip()
                break
        except Exception:
            continue

    if not decoded:
        raise ValueError("Không tìm thấy mã QR hợp lệ trong ảnh này. Hãy cắt sát mã QR hoặc chọn ảnh rõ nét hơn.")

    kind = "text"
    parsed: dict[str, str] = {}
    if re.match(r"^https?://", decoded, re.I):
        kind = "url"
        parsed["url"] = decoded
    elif decoded.upper().startswith("WIFI:"):
        kind = "wifi"
        m_s = re.search(r"S:([^;]*)", decoded)
        m_p = re.search(r"P:([^;]*)", decoded)
        m_t = re.search(r"T:([^;]*)", decoded)
        parsed = {"ssid": m_s.group(1) if m_s else "", "password": m_p.group(1) if m_p else "", "encryption": m_t.group(1) if m_t else ""}
    elif decoded.upper().startswith("BEGIN:VCARD"):
        kind = "vcard"
    elif decoded.startswith("000201") and "A000000727" in decoded:
        kind = "vietqr"
    elif decoded.lower().startswith("mailto:"):
        kind = "email"
    elif decoded.lower().startswith("tel:"):
        kind = "phone"
    elif decoded.lower().startswith("geo:"):
        kind = "geo"

    return {"decoded": decoded, "kind": kind, "parsed": parsed}


def generate_batch_qr_zip(
    lines: list[str],
    style_opts: dict[str, Any],
    export_format: str = "png",
) -> bytes:
    """Generate a ZIP archive of styled QR codes from multiple lines (`label | content` or `content`)."""
    buf = io.BytesIO()
    used_names: set[str] = set()
    logo_bytes = decode_data_url_or_b64(style_opts.get("logo_data_url") or "") or None
    fmt = "svg" if str(export_format).lower() == "svg" else "png"

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, raw_line in enumerate(lines):
            line = (raw_line or "").strip()
            if not line:
                continue
            if "|" in line:
                label, content = [p.strip() for p in line.split("|", 1)]
            else:
                label, content = f"qr_{idx + 1:03d}", line
            if not content:
                continue
            qr_type = "url" if re.match(r"^https?://", content, re.I) else "text"
            fields = {"url": content} if qr_type == "url" else {"text": content}
            res = generate_qr_code(
                qr_type=qr_type,
                fields=fields,
                fg_color=str(style_opts.get("fg_color") or "#0f172a"),
                fg_color_2=style_opts.get("fg_color_2"),
                gradient_dir=str(style_opts.get("gradient_dir") or "none"),
                bg_color=str(style_opts.get("bg_color") or "#ffffff"),
                transparent_bg=bool(style_opts.get("transparent_bg", False)),
                dot_style=str(style_opts.get("dot_style") or "rounded"),
                eye_style=style_opts.get("eye_style"),
                ecc=str(style_opts.get("ecc") or "M"),
                margin=int(style_opts.get("margin") if style_opts.get("margin") is not None else 2),
                size=int(style_opts.get("size") or 1024),
                logo_bytes=logo_bytes,
                frame_style=str(style_opts.get("frame_style") or "none"),
                frame_text=label if style_opts.get("frame_style") not in (None, "", "none") else "",
                frame_color=str(style_opts.get("frame_color") or "#0ea5e9"),
            )
            stem = sanitize_filename(label, fallback=f"qr_{idx + 1:03d}")
            fname = f"{stem}.{fmt}"
            c = 1
            while fname.lower() in used_names:
                fname = f"{stem}_{c}.{fmt}"
                c += 1
            used_names.add(fname.lower())
            if fmt == "svg":
                zf.writestr(fname, res["svg_text"].encode("utf-8"))
            else:
                zf.writestr(fname, decode_data_url_or_b64(res["png_data_url"]))
    return buf.getvalue()


# =============================================================================
# 3. SMART IMAGE COMPRESSOR PRO (6 PRESETS + SQUARE 1:1 + TARGET KB + METADATA STRIP)
# =============================================================================
def _encode_pil(im: Image.Image, fmt: str, quality: int) -> bytes:
    buf = io.BytesIO()
    if fmt in ("jpg", "jpeg"):
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            im_s = bg
        else:
            im_s = im.convert("RGB")
        im_s.save(buf, format="JPEG", quality=quality, optimize=True, progressive=True)
    elif fmt == "webp":
        im_s = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
        im_s.save(buf, format="WEBP", quality=quality, method=6)
    else:
        im_s = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
        if quality < 85:
            colors = max(32, min(256, int(quality * 2.8)))
            im_s = im_s.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
        im_s.save(buf, format="PNG", optimize=True, compress_level=9)
    return buf.getvalue()


def _fit_square(im: Image.Image, mode: str, size_px: int = 1000) -> Image.Image:
    """Create 1:1 e-commerce square image (pad white or center crop)."""
    side = min(max(im.size), size_px) if size_px > 0 else max(im.size)
    if mode == "crop":
        return ImageOps.fit(im, (side, side), method=Image.Resampling.LANCZOS)
    if mode == "pad":
        im_c = im.copy()
        im_c.thumbnail((side, side), Image.Resampling.LANCZOS)
        bg_mode = "RGBA" if im_c.mode in ("RGBA", "LA") else "RGB"
        bg_col = (255, 255, 255, 255) if bg_mode == "RGBA" else (255, 255, 255)
        canvas = Image.new(bg_mode, (side, side), bg_col)
        ox = (side - im_c.size[0]) // 2
        oy = (side - im_c.size[1]) // 2
        if im_c.mode in ("RGBA", "LA"):
            canvas.paste(im_c, (ox, oy), im_c)
        else:
            canvas.paste(im_c, (ox, oy))
        return canvas
    return im


def compress_image(
    data: bytes,
    filename: str = "image.jpg",
    output_format: str = "webp",
    quality: int = 80,
    max_edge: int = 2000,
    max_kb: Optional[int] = None,
    square_mode: str = "none",
    name_prefix: str = "",
) -> dict[str, Any]:
    """Compress & resize image while automatically stripping EXIF/GPS/XMP/C2PA; supports target max KB & 1:1 e-commerce."""
    orig_size = len(data)
    stem = sanitize_filename(Path(filename).stem or "compressed_image")
    prefix = sanitize_filename(name_prefix, fallback="") if name_prefix and name_prefix.strip() else ""
    fmt = (output_format or "webp").lower()
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt not in ("webp", "jpg", "png"):
        fmt = "webp"
    mime_map = {"webp": "image/webp", "jpg": "image/jpeg", "png": "image/png"}
    mime = mime_map[fmt]

    with Image.open(io.BytesIO(data)) as raw_im:
        im = ImageOps.exif_transpose(raw_im)
        orig_w, orig_h = im.size

        if square_mode in ("crop", "pad"):
            im = _fit_square(im, square_mode, max_edge if max_edge and max_edge > 0 else 1000)
        elif max_edge and max_edge > 0 and max(im.size) > max_edge:
            im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

        q = max(10, min(100, int(quality)))
        used_q = q
        out_bytes = _encode_pil(im, fmt, q)

        target_bytes = int(max_kb) * 1024 if (max_kb and int(max_kb) > 0) else 0
        if target_bytes > 0 and len(out_bytes) > target_bytes:
            lo, hi = 10, q
            best_bytes: Optional[bytes] = None
            best_q = 10
            while lo <= hi:
                mid = (lo + hi) // 2
                cand = _encode_pil(im, fmt, mid)
                if len(cand) <= target_bytes:
                    best_bytes = cand
                    best_q = mid
                    lo = mid + 1
                else:
                    hi = mid - 1

            if best_bytes is not None:
                out_bytes = best_bytes
                used_q = best_q
            else:
                cur_im = im.copy()
                out_bytes = _encode_pil(cur_im, fmt, 12)
                used_q = 12
                for _ in range(5):
                    if len(out_bytes) <= target_bytes or min(cur_im.size) <= 256:
                        break
                    nw = max(256, int(cur_im.size[0] * 0.78))
                    nh = max(256, int(cur_im.size[1] * 0.78))
                    cur_im = cur_im.resize((nw, nh), Image.Resampling.LANCZOS)
                    out_bytes = _encode_pil(cur_im, fmt, 65 if fmt != "png" else 60)
                    if len(out_bytes) > target_bytes:
                        out_bytes = _encode_pil(cur_im, fmt, 25)
                        used_q = 25
                    else:
                        used_q = 65
                im = cur_im

        out_w, out_h = im.size

    out_size = len(out_bytes)
    saved = orig_size - out_size
    saved_pct = round((saved / orig_size) * 100, 1) if orig_size > 0 else 0.0
    final_name = f"{prefix}{stem}.{fmt}" if prefix else f"{stem}_compressed.{fmt}"

    return {
        "filename": final_name,
        "mime": mime,
        "format": fmt,
        "orig_width": orig_w,
        "orig_height": orig_h,
        "width": out_w,
        "height": out_h,
        "original_size": orig_size,
        "output_size": out_size,
        "saved_bytes": saved,
        "saved_pct": saved_pct,
        "quality_used": used_q,
        "not_smaller": out_size >= orig_size,
        "data_url": f"data:{mime};base64,{base64.b64encode(out_bytes).decode('ascii')}",
    }


def list_recent_local_images(download_dir: str, limit: int = 16) -> list[dict[str, Any]]:
    """Find recently downloaded images in HyperDM download_dir (and Hinh_anh/) for 1-click import."""
    exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
    roots = [Path(download_dir), Path(download_dir) / "Hinh_anh"]
    found: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for p in root.iterdir():
            if p.is_file() and p.suffix.lower() in exts:
                rp = str(p.resolve())
                if rp not in seen:
                    seen.add(rp)
                    found.append(p)
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    out = []
    for p in found[:limit]:
        try:
            st = p.stat()
            out.append({"filename": p.name, "filepath": str(p), "size": st.st_size, "mtime": st.st_mtime})
        except Exception:
            continue
    return out


def decode_data_url_or_b64(payload: str) -> bytes:
    if not payload:
        return b""
    if "," in payload and payload.startswith("data:"):
        payload = payload.split(",", 1)[1]
    return base64.b64decode(payload)


def build_batch_zip(items: list[dict[str, str]]) -> bytes:
    buf = io.BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, it in enumerate(items):
            raw = decode_data_url_or_b64(it.get("data_url") or "")
            if not raw:
                continue
            fname = sanitize_filename(it.get("filename") or f"file_{idx + 1}.png")
            base = Path(fname).stem
            ext = Path(fname).suffix
            candidate = fname
            c = 1
            while candidate.lower() in used_names:
                candidate = f"{base} ({c}){ext}"
                c += 1
            used_names.add(candidate.lower())
            zf.writestr(candidate, raw)
    return buf.getvalue()


def save_output_to_dir(save_dir: str, filename: str, data: bytes) -> str:
    os.makedirs(save_dir, exist_ok=True)
    safe = sanitize_filename(filename or "hyperdm_output.png")
    target = Path(save_dir) / safe
    if target.exists():
        stem, ext = target.stem, target.suffix
        i = 1
        while (Path(save_dir) / f"{stem} ({i}){ext}").exists():
            i += 1
        target = Path(save_dir) / f"{stem} ({i}){ext}"
    target.write_bytes(data)
    return str(target)

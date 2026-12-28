from __future__ import annotations

import base64
import io
import os
import re
import struct
import zipfile
from pathlib import Path
from typing import Any, Optional

import qrcode
from PIL import Image, ImageDraw, ImageOps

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


# =============================================================================
# 1. REMOVE AI LABELS & METADATA (LOSSLESS BYTE-LEVEL + OPTIONAL COMPRESS/INPAINT)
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
    seen_keys: set[str] = set()

    def add_finding(tag: str, category: str, detail: str = "") -> None:
        key = f"{category}:{tag}"
        if key in seen_keys:
            return
        seen_keys.add(key)
        findings.append({"tag": tag, "category": category, "detail": detail[:160]})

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
            if marker in (0xD9, 0xDA):  # EOI or SOS (scan data follows)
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
                add_finding("C2PA / Content Credentials (APP11)", "ai", "Chứng thực nội dung AI (JUMBF/C2PA)")
            elif marker == 0xED:  # APP13 = IPTC / Photoshop IRB
                txt = seg_body.decode("latin-1", errors="ignore")
                if "trainedAlgorithmicMedia" in txt or "DigitalSourceType" in txt:
                    add_finding("IPTC DigitalSourceType (AI)", "ai", "Nhãn nguồn tạo ảnh bằng thuật toán AI")
                else:
                    add_finding("IPTC / Photoshop IRB (APP13)", "meta", "Dữ liệu bản quyền / phần mềm chỉnh sửa")
            elif marker == 0xE1:  # APP1 = EXIF or XMP
                if seg_body.startswith(b"http://ns.adobe.com/xap/1.0/"):
                    xmp_txt = seg_body.decode("utf-8", errors="ignore")
                    m = AI_SIGNATURE_RE.search(xmp_txt)
                    if m:
                        add_finding(f"XMP Nhãn AI ({m.group(0)})", "ai", "Dữ liệu XMP chứa dấu hiệu công cụ AI")
                    else:
                        add_finding("XMP Metadata", "meta", "Lịch sử chỉnh sửa / phần mềm XMP")
                elif seg_body.startswith(b"Exif\x00\x00"):
                    exif_txt = seg_body.decode("latin-1", errors="ignore")
                    m = AI_SIGNATURE_RE.search(exif_txt)
                    if m:
                        add_finding(f"EXIF Nhãn AI ({m.group(0)})", "ai", "EXIF chứa thông tin trình tạo AI")
                    else:
                        add_finding("EXIF (Thiết bị / Ngày giờ / GPS)", "meta", "Thông tin phần mềm, ngày chụp, vị trí")
            elif marker == 0xFE:  # COM
                com_txt = seg_body.decode("utf-8", errors="ignore").strip()
                if AI_SIGNATURE_RE.search(com_txt):
                    add_finding("JPEG Comment (AI)", "ai", com_txt[:120])
                elif com_txt:
                    add_finding("JPEG Comment", "meta", com_txt[:120])

    elif fmt == "png":
        pos = 8
        n = len(data)
        while pos + 12 <= n:
            length = struct.unpack(">I", data[pos : pos + 4])[0]
            ctype = data[pos + 4 : pos + 8]
            cdata = data[pos + 8 : pos + 8 + length]
            pos += 12 + length
            if ctype == b"caBX":
                add_finding("C2PA / Content Credentials (caBX)", "ai", "Chứng thực nội dung AI trong PNG")
            elif ctype == b"eXIf":
                add_finding("EXIF (eXIf chunk)", "meta", "Thông tin phần mềm / thiết bị trong PNG")
            elif ctype in (b"tEXt", b"iTXt", b"zTXt"):
                raw_txt = cdata.decode("utf-8", errors="ignore")
                key_name = raw_txt.split("\x00", 1)[0].strip() or ctype.decode("ascii", errors="ignore")
                if key_name.lower() in ("parameters", "prompt", "workflow", "comment", "description", "software", "source") or AI_SIGNATURE_RE.search(raw_txt):
                    add_finding(
                        f"PNG Prompt / Tag ({key_name})",
                        "ai",
                        "Prompt / thông số sinh ảnh (Stable Diffusion / ComfyUI / AI)",
                    )
                else:
                    add_finding(f"PNG Text ({key_name})", "meta", raw_txt.replace("\x00", ": ")[:120])
            elif ctype == b"tIME":
                add_finding("PNG Timestamp (tIME)", "meta", "Dấu thời gian chỉnh sửa")

    elif fmt == "webp":
        pos = 12
        n = len(data)
        while pos + 8 <= n:
            fourcc = data[pos : pos + 4]
            clen = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
            cdata = data[pos + 8 : pos + 8 + clen]
            pos += 8 + clen + (clen % 2)
            if fourcc in (b"C2PA", b"JUMB"):
                add_finding("C2PA / Content Credentials (WebP)", "ai", "Chứng thực nội dung AI trong WebP")
            elif fourcc == b"XMP ":
                xmp_txt = cdata.decode("utf-8", errors="ignore")
                m = AI_SIGNATURE_RE.search(xmp_txt)
                if m:
                    add_finding(f"XMP Nhãn AI ({m.group(0)})", "ai", "Dữ liệu XMP chứa dấu hiệu AI")
                else:
                    add_finding("XMP Metadata (WebP)", "meta", "Thông tin XMP nhúng trong WebP")
            elif fourcc == b"EXIF":
                add_finding("EXIF Metadata (WebP)", "meta", "Thông tin phần mềm / ngày giờ / GPS")

    else:
        # Generic Pillow metadata inspection for GIF/TIFF/BMP/AVIF
        try:
            with Image.open(io.BytesIO(data)) as im:
                for k, v in (im.info or {}).items():
                    if k.lower() in ("icc_profile", "transparency", "duration", "loop", "background", "dpi"):
                        continue
                    s = str(v)[:140]
                    is_ai = bool(AI_SIGNATURE_RE.search(f"{k} {s}"))
                    add_finding(f"Metadata ({k})", "ai" if is_ai else "meta", s)
        except Exception:
            pass

    return {
        "format": fmt,
        "findings": findings,
        "ai_count": sum(1 for f in findings if f["category"] == "ai"),
        "meta_count": len(findings),
    }


def _strip_jpeg_lossless(data: bytes) -> bytes:
    """Strip APP1 (EXIF/XMP), APP11 (C2PA), APP13 (IPTC/Photoshop), COM without re-encoding pixels."""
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

        if marker == 0xDA:  # SOS -> copy rest of scan data verbatim!
            out.extend(data[marker_start:])
            break
        if marker == 0xD9:  # EOI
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

        # Drop metadata / AI segments; keep JFIF (APP0), ICC_PROFILE (APP2), and all image coding tables!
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
    """Strip caBX (C2PA), eXIf, tEXt, iTXt, zTXt, tIME chunks without re-encoding pixels."""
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
    """Strip EXIF, XMP, C2PA, JUMB RIFF chunks and fix VP8X flags without re-encoding pixels."""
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
            # Clear EXIF (bit 3 = 0x08) and XMP (bit 2 = 0x04) flags in VP8X header byte 0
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


def _inpaint_corner_watermark(im: Image.Image, corner: str = "bottom-right", size_pct: int = 8) -> Image.Image:
    """Optional OpenCV Telea inpainting to erase visual AI corner badges (e.g. Gemini sparkle)."""
    if not HAS_OPENCV:
        return im
    has_alpha = im.mode in ("RGBA", "LA")
    alpha_band = im.getchannel("A") if has_alpha else None
    rgb = im.convert("RGB")
    arr = np.array(rgb)
    h, w = arr.shape[:2]

    pct = max(3, min(20, int(size_pct))) / 100.0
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
    else:  # bottom-right
        mask[max(0, h - box_h - pad) : h, max(0, w - box_w - pad) : w] = 255

    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    cleaned_bgr = cv2.inpaint(bgr, mask, inpaintRadius=5, flags=cv2.INPAINT_TELEA)
    cleaned_rgb = cv2.cvtColor(cleaned_bgr, cv2.COLOR_BGR2RGB)
    out = Image.fromarray(cleaned_rgb, mode="RGB")
    if alpha_band is not None:
        out.putalpha(alpha_band)
    return out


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
) -> dict[str, Any]:
    """Strip AI labels & metadata (lossless by default) with optional compression and corner logo inpainting."""
    inspection = inspect_ai_metadata(data, filename)
    fmt = inspection["format"]
    orig_size = len(data)
    stem = sanitize_filename(Path(filename).stem or "cleaned_image")

    needs_reencode = bool(compress_also or erase_corner_logo)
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
        mode_note = "Lossless 100% (giữ nguyên từng điểm ảnh gốc)"
    else:
        with Image.open(io.BytesIO(data)) as raw_im:
            im = ImageOps.exif_transpose(raw_im)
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
            if erase_corner_logo:
                notes.append("đã xóa logo góc AI (OpenCV)")
            if compress_also:
                notes.append(f"nén {out_ext.upper()} Q{q}")
            if orientation != 1:
                notes.append("đã giữ đúng hướng ảnh")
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
        "ai_removed": inspection["ai_count"],
        "meta_removed": inspection["meta_count"],
        "remaining_meta": verify_after["meta_count"],
        "mode_note": mode_note,
        "data_url": f"data:{mime};base64,{base64.b64encode(out_bytes).decode('ascii')}",
    }


# =============================================================================
# 2. UNIVERSAL QR CODE GENERATOR (10 TYPES + CUSTOM STYLES + LOGO + PNG & SVG)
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
    """Build standard NAPAS 247 VietQR EMVCo string scannable by every Vietnamese banking app."""
    bin_clean = re.sub(r"\D", "", bank_bin or "")
    acc_clean = re.sub(r"\s+", "", account_no or "")
    if not bin_clean or not acc_clean:
        raise ValueError("Vui lòng chọn ngân hàng và nhập số tài khoản.")

    ben_info = _tlv("00", bin_clean) + _tlv("01", acc_clean)
    merchant_acc = _tlv("00", "A000000727") + _tlv("01", ben_info) + _tlv("02", "QRIBFTTA")

    parts = [
        _tlv("00", "01"),  # Payload Format Indicator
        _tlv("01", "12" if amount and re.sub(r"\D", "", amount) else "11"),  # Dynamic if amount given, else static
        _tlv("38", merchant_acc),
        _tlv("53", "704"),  # VND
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


def _is_finder_module(r: int, c: int, n: int) -> bool:
    return (r < 7 and c < 7) or (r < 7 and c >= n - 7) or (r >= n - 7 and c < 7)


def generate_qr_code(
    qr_type: str,
    fields: dict[str, Any],
    fg_color: str = "#0f172a",
    bg_color: str = "#ffffff",
    transparent_bg: bool = False,
    dot_style: str = "square",
    ecc: str = "M",
    margin: int = 2,
    size: int = 1024,
    logo_bytes: Optional[bytes] = None,
) -> dict[str, Any]:
    """Generate crisp custom-styled QR code in both PNG (supersampled) and pure vector SVG."""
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
    style = dot_style if dot_style in ("square", "rounded", "circle") else "square"

    qr = qrcode.QRCode(
        version=None,
        error_correction=ecc_map[effective_ecc],
        box_size=10,
        border=0,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    matrix = qr.get_matrix()  # N x N boolean list
    n = len(matrix)
    total_modules = n + border * 2

    # --- Render high-res PNG (supersampled for silky smooth circles/rounded corners) ---
    render_size = min(4096, out_size * 2 if style != "square" and out_size <= 1024 else out_size)
    fg_rgba = _parse_hex_rgba(fg_color, (15, 23, 42, 255))
    bg_rgba = (0, 0, 0, 0) if transparent_bg else _parse_hex_rgba(bg_color, (255, 255, 255, 255))

    canvas = Image.new("RGBA", (render_size, render_size), bg_rgba)
    draw = ImageDraw.Draw(canvas)
    mod_px = render_size / total_modules

    for r in range(n):
        row = matrix[r]
        for c in range(n):
            if not row[c]:
                continue
            x0 = (c + border) * mod_px
            y0 = (r + border) * mod_px
            x1 = x0 + mod_px
            y1 = y0 + mod_px
            if style == "circle" and not _is_finder_module(r, c, n):
                pad = mod_px * 0.08
                draw.ellipse([x0 + pad, y0 + pad, x1 - pad, y1 - pad], fill=fg_rgba)
            elif style == "rounded":
                rad = mod_px * (0.28 if _is_finder_module(r, c, n) else 0.36)
                pad = mod_px * 0.04 if not _is_finder_module(r, c, n) else 0.0
                draw.rounded_rectangle([x0 + pad, y0 + pad, x1 - pad, y1 - pad], radius=rad, fill=fg_rgba)
            else:
                draw.rectangle([x0, y0, x1 + 0.5, y1 + 0.5], fill=fg_rgba)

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

                # Also prep embedded PNG logo for SVG
                lbuf = io.BytesIO()
                lim.save(lbuf, format="PNG")
                logo_data_uri = f"data:image/png;base64,{base64.b64encode(lbuf.getvalue()).decode('ascii')}"
        except Exception:
            pass

    if render_size != out_size:
        canvas = canvas.resize((out_size, out_size), Image.Resampling.LANCZOS)

    png_buf = io.BytesIO()
    canvas.save(png_buf, format="PNG", optimize=True)
    png_bytes = png_buf.getvalue()

    # --- Build crisp Vector SVG ---
    fg_hex = f"#{fg_rgba[0]:02x}{fg_rgba[1]:02x}{fg_rgba[2]:02x}"
    bg_hex = f"#{bg_rgba[0]:02x}{bg_rgba[1]:02x}{bg_rgba[2]:02x}"
    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_modules} {total_modules}" width="{out_size}" height="{out_size}" shape-rendering="geometricPrecision">'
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
            if style == "circle" and not _is_finder_module(r, c, n):
                svg_parts.append(f'<circle cx="{x + 0.5:.2f}" cy="{y + 0.5:.2f}" r="0.43" fill="{fg_hex}"/>')
            elif style == "rounded":
                rx = "0.28" if _is_finder_module(r, c, n) else "0.35"
                svg_parts.append(f'<rect x="{x + 0.03:.2f}" y="{y + 0.03:.2f}" width="0.94" height="0.94" rx="{rx}" fill="{fg_hex}"/>')
            else:
                svg_parts.append(f'<rect x="{x}" y="{y}" width="1.02" height="1.02" fill="{fg_hex}"/>')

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
        "png_size": len(png_bytes),
        "png_data_url": f"data:image/png;base64,{base64.b64encode(png_bytes).decode('ascii')}",
        "svg_text": svg_text,
        "svg_data_url": f"data:image/svg+xml;base64,{base64.b64encode(svg_text.encode('utf-8')).decode('ascii')}",
    }


# =============================================================================
# 3. SMART IMAGE COMPRESSOR (PRESETS + TARGET MAX KB BINARY SEARCH + METADATA STRIP)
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
            # Lossy palette quantization for smaller PNG when user lowers quality
            colors = max(32, min(256, int(quality * 2.8)))
            im_s = im_s.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
        im_s.save(buf, format="PNG", optimize=True, compress_level=9)
    return buf.getvalue()


def compress_image(
    data: bytes,
    filename: str = "image.jpg",
    output_format: str = "webp",
    quality: int = 80,
    max_edge: int = 2000,
    max_kb: Optional[int] = None,
) -> dict[str, Any]:
    """Compress & resize image while automatically stripping EXIF/GPS/XMP/C2PA; supports target max KB."""
    orig_size = len(data)
    stem = sanitize_filename(Path(filename).stem or "compressed_image")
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
        if max_edge and max_edge > 0 and max(im.size) > max_edge:
            im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)

        q = max(10, min(100, int(quality)))
        used_q = q
        out_bytes = _encode_pil(im, fmt, q)

        target_bytes = int(max_kb) * 1024 if (max_kb and int(max_kb) > 0) else 0
        if target_bytes > 0 and len(out_bytes) > target_bytes:
            # Binary search highest quality <= target_bytes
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
                # Even at quality=10 still larger than target -> smart downscale steps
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

    return {
        "filename": f"{stem}_compressed.{fmt}",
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


def decode_data_url_or_b64(payload: str) -> bytes:
    if not payload:
        return b""
    if "," in payload and payload.startswith("data:"):
        payload = payload.split(",", 1)[1]
    return base64.b64decode(payload)


def build_batch_zip(items: list[dict[str, str]]) -> bytes:
    """Package processed items [{'filename': ..., 'data_url': ...}] into a clean in-memory ZIP."""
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

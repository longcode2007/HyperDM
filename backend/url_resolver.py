from __future__ import annotations

import base64
import html as html_lib
import mimetypes
import os
import re
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse, urlunparse

import aiohttp

from .config import CATEGORIES, detect_category, sanitize_filename
from .fast_net import create_fast_aiohttp_connector

STREAM_EXT_RE = re.compile(r"\.(m3u8|mpd)(\?|#|$)", re.IGNORECASE)

SHORTENER_DOMAINS = (
    "pin.it",
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "1drv.ms",
    "xhslink.com",
    "b23.tv",
    "dai.ly",
    "redd.it",
    "rb.gy",
    "is.gd",
    "cutt.ly",
    "goo.gl",
)

ALL_MEDIA_FILE_EXTS = set().union(*(info["extensions"] for info in CATEGORIES.values()))

GOOGLE_EXPORT_CATALOG = {
    "document": {
        "title": "Google Docs (Văn bản)",
        "category": "documents",
        "formats": [
            {"ext": "docx", "label": "Microsoft Word (.docx) — Khuyên dùng", "category": "documents"},
            {"ext": "pdf", "label": "Tài liệu PDF (.pdf)", "category": "documents"},
            {"ext": "odt", "label": "OpenDocument (.odt)", "category": "documents"},
            {"ext": "rtf", "label": "Rich Text (.rtf)", "category": "documents"},
            {"ext": "txt", "label": "Văn bản thuần (.txt)", "category": "documents"},
            {"ext": "epub", "label": "Sách điện tử EPUB (.epub)", "category": "documents"},
            {"ext": "zip", "label": "Trang web HTML nén (.zip)", "category": "compressed"},
        ],
    },
    "presentation": {
        "title": "Google Slides (Trình chiếu)",
        "category": "presentations",
        "formats": [
            {"ext": "pptx", "label": "Microsoft PowerPoint (.pptx) — Khuyên dùng", "category": "presentations"},
            {"ext": "pdf", "label": "Trình chiếu PDF (.pdf)", "category": "documents"},
            {"ext": "odp", "label": "LibreOffice Impress (.odp)", "category": "presentations"},
            {"ext": "txt", "label": "Trích xuất toàn bộ chữ Slide (.txt)", "category": "documents"},
        ],
    },
    "spreadsheets": {
        "title": "Google Sheets (Bảng tính)",
        "category": "spreadsheets",
        "formats": [
            {"ext": "xlsx", "label": "Microsoft Excel (.xlsx) — Khuyên dùng", "category": "spreadsheets"},
            {"ext": "pdf", "label": "Bảng tính PDF (.pdf)", "category": "documents"},
            {"ext": "ods", "label": "OpenDocument Calc (.ods)", "category": "spreadsheets"},
            {"ext": "csv", "label": "Dữ liệu CSV (.csv)", "category": "spreadsheets"},
            {"ext": "tsv", "label": "Dữ liệu TSV (.tsv)", "category": "spreadsheets"},
        ],
    },
}


def is_stream_url(url: str) -> bool:
    return bool(STREAM_EXT_RE.search(url or ""))


def is_data_uri(url: str) -> bool:
    return (url or "").strip().lower().startswith("data:")


def is_shortener_url(url: str) -> bool:
    host = urlparse(url or "").netloc.lower()
    return any(host == d or host.endswith("." + d) for d in SHORTENER_DOMAINS)


def get_google_export_options(url: str) -> Optional[dict]:
    """If URL is a Google Docs, Google Slides, or Google Sheets link, return all selectable export formats."""
    parsed = urlparse((url or "").strip())
    if "docs.google.com" not in parsed.netloc.lower():
        return None
    m = re.search(r"/(document|spreadsheets|presentation)/d/([a-zA-Z0-9_-]+)", parsed.path)
    if not m:
        return None
    kind, doc_id = m.group(1), m.group(2)
    meta = GOOGLE_EXPORT_CATALOG[kind]
    options = []
    for f in meta["formats"]:
        ext = f["ext"]
        options.append(
            {
                "format_id": ext,
                "ext": ext,
                "label": f["label"],
                "category": f["category"],
                "export_url": f"https://docs.google.com/{kind}/d/{doc_id}/export?format={ext}",
            }
        )
    return {
        "kind": kind,
        "doc_id": doc_id,
        "title": meta["title"],
        "category": meta["category"],
        "default_filename": f"google_{kind}_{doc_id[:8]}.{options[0]['ext']}",
        "formats": options,
    }


async def expand_short_url(url: str, user_agent: str) -> tuple[str, Optional[str]]:
    if not is_shortener_url(url):
        return url, None
    timeout = aiohttp.ClientTimeout(total=12, connect=6)
    connector = create_fast_aiohttp_connector(limit=16, limit_per_host=8)
    headers = {"User-Agent": user_agent, "Accept": "*/*"}
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.get(url, allow_redirects=True, headers=headers) as resp:
                final = str(resp.url)
                if final and final != url:
                    return final, f"Đã giải mã link rút gọn → {urlparse(final).netloc}"
    except Exception:
        pass
    return url, None


def rewrite_direct_url(url: str, export_format: Optional[str] = None) -> tuple[str, str | None]:
    """
    Convert popular cloud storage, docs/slides/sheets, code hosting, and file-sharing links
    into direct download URLs, honoring user-selected export_format when applicable.
    """
    raw = (url or "").strip()
    if is_data_uri(raw):
        return raw, "Nhận diện chuỗi dữ liệu Data URI (base64)"

    parsed = urlparse(raw)
    host = parsed.netloc.lower()
    path = parsed.path

    # 0. TikTok bare /video/<id> without /@user -> canonical /@_/video/<id> (avoids TikTok 404!)
    if "tiktok.com" in host:
        m_tt = re.match(r"^/video/(\d+)$", path.rstrip("/"))
        if m_tt:
            return (
                f"https://www.tiktok.com/@_/video/{m_tt.group(1)}",
                "Đã chuẩn hóa link TikTok sang định dạng /@_/video/...",
            )

    # 1. Google Drive file share link -> direct usercontent download
    if "drive.google.com" in host:
        m = re.search(r"/file/d/([a-zA-Z0-9_-]+)", path)
        if not m:
            qs = parse_qs(parsed.query)
            file_id = (qs.get("id") or [None])[0]
        else:
            file_id = m.group(1)
        if file_id:
            return (
                f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
                "Đã tự động chuyển link Google Drive sang link tải trực tiếp",
            )

    # 2. Google Docs / Sheets / Slides -> export chosen format (docx/pdf/pptx/odp/xlsx/csv/txt/epub...)
    if "docs.google.com" in host:
        m = re.search(r"/(document|spreadsheets|presentation)/d/([a-zA-Z0-9_-]+)", path)
        if m:
            kind, doc_id = m.group(1), m.group(2)
            defaults = {"document": "docx", "spreadsheets": "xlsx", "presentation": "pptx"}
            allowed = {f["ext"] for f in GOOGLE_EXPORT_CATALOG[kind]["formats"]}
            fmt = (export_format or "").lower().strip(".")
            if fmt not in allowed:
                fmt = defaults[kind]
            return (
                f"https://docs.google.com/{kind}/d/{doc_id}/export?format={fmt}",
                f"Xuất {GOOGLE_EXPORT_CATALOG[kind]['title']} sang định dạng .{fmt.upper()}",
            )

    # 3. Dropbox share link -> force dl=1
    if "dropbox.com" in host and "dropboxusercontent.com" not in host:
        qs = parse_qs(parsed.query, keep_blank_values=True)
        qs["dl"] = ["1"]
        qs.pop("raw", None)
        return (
            urlunparse(parsed._replace(query=urlencode(qs, doseq=True))),
            "Đã chuyển link Dropbox sang tải trực tiếp (dl=1)",
        )

    # 4. GitHub blob URL -> raw.githubusercontent.com
    if host == "github.com":
        m = re.match(r"^/([^/]+)/([^/]+)/blob/(.+)$", path)
        if m:
            owner, repo, rest = m.group(1), m.group(2), m.group(3)
            return (
                f"https://raw.githubusercontent.com/{owner}/{repo}/{rest}",
                "Đã chuyển link GitHub sang raw.githubusercontent.com",
            )

    # 5. GitLab blob URL -> raw URL
    if "gitlab.com" in host and "/-/blob/" in path:
        new_path = path.replace("/-/blob/", "/-/raw/", 1)
        return (
            urlunparse(parsed._replace(path=new_path)),
            "Đã chuyển link GitLab sang tệp raw trực tiếp",
        )

    # 6. Hugging Face blob URL -> resolve?download=true
    if "huggingface.co" in host and "/blob/" in path:
        new_path = path.replace("/blob/", "/resolve/", 1)
        qs = parse_qs(parsed.query, keep_blank_values=True)
        qs["download"] = ["true"]
        return (
            urlunparse(parsed._replace(path=new_path, query=urlencode(qs, doseq=True))),
            "Đã chuyển link Hugging Face sang link tải trực tiếp (resolve)",
        )

    # 7. Pixeldrain file link -> direct API file download
    if "pixeldrain.com" in host:
        m = re.match(r"^/u/([a-zA-Z0-9_-]+)", path)
        if m:
            fid = m.group(1)
            return (
                f"https://pixeldrain.com/api/file/{fid}?download",
                "Đã chuyển link Pixeldrain sang link tải trực tiếp",
            )

    # 8. Wikimedia Commons File page -> Special:FilePath original file
    if "commons.wikimedia.org" in host and "/wiki/File:" in path:
        fname = path.split("/wiki/File:", 1)[1]
        if fname:
            return (
                f"https://commons.wikimedia.org/wiki/Special:FilePath/{fname}",
                "Đã chuyển Wikimedia Commons sang tệp gốc độ phân giải đầy đủ",
            )

    # 9. SourceForge file page -> ensure /download
    if "sourceforge.net" in host and "/files/" in path and not path.rstrip("/").endswith("/download"):
        if "." in Path(path).name:
            return (
                raw.rstrip("/") + "/download",
                "Đã chuyển SourceForge sang link tải trực tiếp",
            )

    # 10. OneDrive / SharePoint -> download=1
    if "onedrive.live.com" in host or "sharepoint.com" in host:
        qs = parse_qs(parsed.query, keep_blank_values=True)
        if "download" not in qs:
            qs["download"] = ["1"]
            return (
                urlunparse(parsed._replace(query=urlencode(qs, doseq=True))),
                "Đã thêm tham số download=1 cho OneDrive/SharePoint",
            )

    return raw, None


def extract_direct_from_html(html: str, base_url: str) -> dict | None:
    if not html:
        return None
    low_url = base_url.lower()

    if "mediafire.com" in low_url:
        m = re.search(r'href="(https?://download\d+\.mediafire\.com/[^"]+)"', html)
        if m:
            return {
                "url": m.group(1),
                "kind": "http",
                "note": "Đã trích xuất link tải trực tiếp từ MediaFire",
            }

    if "google.com" in low_url and ("download-form" in html or "confirm" in html):
        m_act = re.search(r'<form[^>]+id="download-form"[^>]+action="([^"]+)"', html)
        if m_act:
            action = m_act.group(1)
            inputs = dict(re.findall(r'<input[^>]+type="hidden"[^>]+name="([^"]+)"[^>]+value="([^"]*)"', html))
            if inputs:
                sep = "&" if "?" in action else "?"
                return {
                    "url": f"{action}{sep}{urlencode(inputs)}",
                    "kind": "http",
                    "note": "Đã xác nhận tải tệp dung lượng lớn từ Google Drive",
                }

    normalized_html = html.replace("\\/", "/")
    m_stream = re.search(
        r"""['"](https?://[^'"\s<>]+\.(?:m3u8|mpd)(?:\?[^'"\s<>]*)?)['"]""",
        normalized_html,
        re.IGNORECASE,
    )
    if m_stream:
        return {
            "url": m_stream.group(1),
            "kind": "video",
            "note": "Phát hiện luồng video HLS/DASH nhúng trong trang",
        }

    m_ogv = re.search(
        r'<meta[^>]+(?:property|name)=["\'](?:og:video(?::url|:secure_url)?|twitter:player:stream)["\'][^>]+content=["\']([^"\']+)["\']',
        html,
        re.IGNORECASE,
    )
    if m_ogv:
        found = urljoin(base_url, m_ogv.group(1))
        return {
            "url": found,
            "kind": "video" if is_stream_url(found) else "http",
            "note": "Phát hiện video từ thẻ meta trang web",
        }

    m_media = re.search(
        r'<(?:video|audio|source)[^>]+src=["\']([^"\']+\.(?:mp4|webm|mkv|mov|mp3|m4a|wav|ogg|m3u8)(?:\?[^"\']*)?)["\']',
        html,
        re.IGNORECASE,
    )
    if m_media:
        found = urljoin(base_url, m_media.group(1))
        return {
            "url": found,
            "kind": "video" if is_stream_url(found) else "http",
            "note": "Phát hiện tệp media nhúng trong trang web",
        }

    if "pinterest.com" in low_url or "pin.it" in low_url:
        m_pin = re.search(
            r'(https?://i\.pinimg\.com/originals/[a-zA-Z0-9/_\-\.]+\.(?:jpg|jpeg|png|webp|gif))',
            normalized_html,
            re.IGNORECASE,
        )
        if m_pin:
            return {
                "url": m_pin.group(1),
                "kind": "http",
                "note": "Phát hiện Pinterest Pin hình ảnh — tự động lấy ảnh gốc độ phân giải cao nhất",
            }

    if any(d in low_url for d in ("imgur.com", "flickr.com", "unsplash.com", "pexels.com", "pixabay.com", "pinterest.com")):
        m_ogi = re.search(
            r'<meta[^>]+(?:property|name)=["\']og:image(?::secure_url)?["\'][^>]+content=["\']([^"\']+)["\']',
            html,
            re.IGNORECASE,
        )
        if m_ogi:
            found = urljoin(base_url, m_ogi.group(1))
            return {
                "url": found,
                "kind": "http",
                "note": "Đã trích xuất hình ảnh chất lượng cao từ trang",
            }

    return None


def html_to_clean_document(raw_html: str, source_url: str, fmt: str = "md") -> tuple[str, str]:
    """Convert a webpage HTML into clean Markdown (.md), Plain Text (.txt), or raw HTML (.html)."""
    m_title = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.IGNORECASE | re.DOTALL)
    title = html_lib.unescape(re.sub(r"\s+", " ", m_title.group(1)).strip()) if m_title else "webpage_document"

    fmt_clean = (fmt or "md").lower().strip(".")
    if fmt_clean == "html":
        return title, raw_html

    # Strip scripts, styles, nav, noscript
    body = re.sub(r"<(script|style|noscript|svg|iframe)[^>]*>.*?</\1>", "", raw_html, flags=re.IGNORECASE | re.DOTALL)
    if fmt_clean == "md":
        body = re.sub(r"<h1[^>]*>(.*?)</h1>", lambda m: f"\n# {re.sub(r'<[^>]+>', '', m.group(1)).strip()}\n", body, flags=re.I | re.S)
        body = re.sub(r"<h2[^>]*>(.*?)</h2>", lambda m: f"\n## {re.sub(r'<[^>]+>', '', m.group(1)).strip()}\n", body, flags=re.I | re.S)
        body = re.sub(r"<h3[^>]*>(.*?)</h3>", lambda m: f"\n### {re.sub(r'<[^>]+>', '', m.group(1)).strip()}\n", body, flags=re.I | re.S)
        body = re.sub(r"<li[^>]*>(.*?)</li>", lambda m: f"\n- {re.sub(r'<[^>]+>', '', m.group(1)).strip()}", body, flags=re.I | re.S)
        body = re.sub(r"<(p|div|br|tr)[^>]*>", "\n", body, flags=re.I)
        text = html_lib.unescape(re.sub(r"<[^>]+>", "", body))
        lines = [ln.strip() for ln in text.splitlines()]
        clean = "\n".join(ln for ln in lines if ln)
        doc = f"# {title}\n\nNguồn: {source_url}\n\n---\n\n{clean}\n"
        return title, doc

    # Plain text (.txt)
    body = re.sub(r"<(p|div|br|li|tr|h[1-6])[^>]*>", "\n", body, flags=re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", "", body))
    lines = [ln.strip() for ln in text.splitlines()]
    clean = "\n".join(ln for ln in lines if ln)
    doc = f"{title}\nNguồn: {source_url}\n{'=' * 50}\n\n{clean}\n"
    return title, doc


async def download_webpage_as_document(
    url: str,
    save_dir: str,
    export_format: str,
    user_agent: str,
    custom_filename: Optional[str] = None,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
) -> dict:
    """Fetch any webpage and save it cleanly as Markdown (.md), Text (.txt), or HTML (.html)."""
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
    }
    if referer and referer.strip():
        headers["Referer"] = referer.strip()
    if cookies and cookies.strip():
        headers["Cookie"] = cookies.strip()

    timeout = aiohttp.ClientTimeout(total=25, connect=12)
    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
        async with session.get(url, allow_redirects=True, headers=headers) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Không thể tải trang web (HTTP {resp.status}).")
            final_url = str(resp.url)
            raw_html = (await resp.content.read(4 * 1024 * 1024)).decode("utf-8", errors="ignore")

    fmt = (export_format or "md").lower().strip(".")
    if fmt not in ("md", "txt", "html"):
        fmt = "md"
    title, doc_text = html_to_clean_document(raw_html, final_url, fmt=fmt)

    stem = sanitize_filename(Path(custom_filename).stem if custom_filename and custom_filename != "download_file" else title)
    fname = f"{stem}.{fmt}"
    os.makedirs(save_dir, exist_ok=True)
    target = Path(save_dir) / fname
    idx = 1
    while target.exists():
        target = Path(save_dir) / f"{stem} ({idx}).{fmt}"
        idx += 1

    target.write_text(doc_text, encoding="utf-8")
    return {
        "filepath": str(target),
        "filename": target.name,
        "size": target.stat().st_size,
        "category": detect_category(target.name),
    }


async def resolve_pinterest_image_fallback(url: str, user_agent: str) -> Optional[dict]:
    timeout = aiohttp.ClientTimeout(total=12, connect=6)
    connector = create_fast_aiohttp_connector(limit=16, limit_per_host=8)
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
    }
    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            async with session.get(url, allow_redirects=True, headers=headers) as resp:
                if resp.status >= 400:
                    return None
                html = (await resp.content.read(512 * 1024)).decode("utf-8", errors="ignore")
                return extract_direct_from_html(html, str(resp.url))
    except Exception:
        return None


def save_data_uri_sync(data_uri: str, save_dir: str, custom_filename: Optional[str] = None) -> dict:
    m = re.match(r"^data:([^;,]+)?(;base64)?,(.*)$", data_uri.strip(), re.DOTALL | re.IGNORECASE)
    if not m:
        raise ValueError("Chuỗi Data URI không hợp lệ.")
    mime = (m.group(1) or "application/octet-stream").strip().lower()
    is_b64 = bool(m.group(2))
    payload = m.group(3)
    raw_bytes = base64.b64decode(payload) if is_b64 else unquote(payload).encode("utf-8")

    ext = mimetypes.guess_extension(mime) or ".bin"
    if ext == ".jpe":
        ext = ".jpg"
    fname = sanitize_filename(custom_filename or f"data_file{ext}")
    if not Path(fname).suffix:
        fname += ext

    os.makedirs(save_dir, exist_ok=True)
    target = Path(save_dir) / fname
    idx = 1
    while target.exists():
        target = Path(save_dir) / f"{Path(fname).stem} ({idx}){Path(fname).suffix}"
        idx += 1

    target.write_bytes(raw_bytes)
    return {
        "filepath": str(target),
        "filename": target.name,
        "size": len(raw_bytes),
        "category": detect_category(target.name),
    }


async def scrape_page_links(
    url: str,
    user_agent: str,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
) -> dict:
    """
    Universal Web Page Link Grabber:
    Scans any webpage for Videos, Streams (.m3u8/.mpd), Audio, Presentations (PPTX/ODP),
    Documents (PDF/DOCX/EPUB/TXT), Spreadsheets (XLSX/CSV), Archives (ZIP/RAR/7Z),
    Programs (EXE/APK), Code/Fonts, and Images.
    """
    expanded, _ = await expand_short_url(url.strip(), user_agent)
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if referer and referer.strip():
        headers["Referer"] = referer.strip()
    if cookies and cookies.strip():
        headers["Cookie"] = cookies.strip()

    timeout = aiohttp.ClientTimeout(total=25, connect=12)
    connector = aiohttp.TCPConnector(ssl=False)
    jar = aiohttp.CookieJar(unsafe=True)

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, cookie_jar=jar) as session:
        async with session.get(expanded, allow_redirects=True, headers=headers) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Không thể đọc trang web (HTTP {resp.status}).")
            final_url = str(resp.url)
            html = (await resp.content.read(1024 * 1024)).decode("utf-8", errors="ignore")

    m_title = re.search(r"<title[^>]*>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    page_title = html_lib.unescape(re.sub(r"\s+", " ", m_title.group(1)).strip()) if m_title else final_url

    items: list[dict] = []
    seen: set[str] = set()

    def add_item(raw_link: str, cat_hint: Optional[str] = None, label: str = "") -> None:
        if not raw_link:
            return
        link = raw_link.strip().replace("&amp;", "&")
        if link.startswith(("javascript:", "mailto:", "tel:", "#", "data:", "blob:")):
            return
        abs_url = urljoin(final_url, link)
        if not abs_url.startswith(("http://", "https://")) or abs_url in seen:
            return

        path_name = unquote(Path(urlparse(abs_url).path).name)
        ext = Path(path_name).suffix.lower()

        if is_stream_url(abs_url):
            cat = "video"
            tag = "STREAM"
        elif ext in ALL_MEDIA_FILE_EXTS:
            cat = detect_category(path_name)
            tag = ext.lstrip(".").upper()
        elif cat_hint:
            cat = cat_hint
            tag = cat.upper()
        else:
            return

        low = abs_url.lower()
        if cat == "images" and any(k in low for k in ("favicon", "sprite", "icon", "logo_small", "1x1", "pixel", "avatar")):
            return
        if cat == "code" and ext in (".html", ".htm", ".css", ".js"):
            # Avoid grabbing page navigation HTML/CSS/JS unless explicitly linked as downloadable asset
            return

        seen.add(abs_url)
        clean_label = (label or path_name or abs_url).strip()[:95]
        items.append(
            {
                "url": abs_url,
                "filename": sanitize_filename(path_name, fallback="") if path_name and "." in path_name else "",
                "label": clean_label,
                "category": cat,
                "ext": tag,
            }
        )

    norm_html = html.replace("\\/", "/")

    for m in re.finditer(r"""['"](https?://[^'"\s<>]+\.(?:m3u8|mpd)(?:\?[^'"\s<>]*)?)['"]""", norm_html, re.IGNORECASE):
        add_item(m.group(1), cat_hint="video", label="Luồng video HLS/DASH")

    for m in re.finditer(r'<(?:video|audio|source)[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE):
        add_item(m.group(1), cat_hint="video")

    for m in re.finditer(
        r'<meta[^>]+(?:property|name)=["\']og:(video|image)(?::secure_url|:url)?["\'][^>]+content=["\']([^"\']+)["\']',
        html,
        re.IGNORECASE,
    ):
        add_item(m.group(2), cat_hint="video" if m.group(1).lower() == "video" else "images", label=f"og:{m.group(1)}")

    for m in re.finditer(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.IGNORECASE | re.DOTALL):
        href = m.group(1)
        text = re.sub(r"<[^>]+>", "", m.group(2))
        text = html_lib.unescape(re.sub(r"\s+", " ", text).strip())
        add_item(href, label=text)

    for m in re.finditer(r'<img[^>]+(?:data-src|src)=["\']([^"\']+)["\']', html, re.IGNORECASE):
        src = m.group(1)
        if Path(urlparse(src).path).suffix.lower() in CATEGORIES["images"]["extensions"]:
            add_item(src, cat_hint="images")

    for m in re.finditer(r'(https?://i\.pinimg\.com/originals/[a-zA-Z0-9/_\-\.]+\.(?:jpg|jpeg|png|webp|gif))', norm_html, re.IGNORECASE):
        add_item(m.group(1), cat_hint="images", label="Pinterest Original Image")

    priority = {
        "video": 0,
        "audio": 1,
        "presentations": 2,
        "documents": 3,
        "spreadsheets": 4,
        "compressed": 5,
        "programs": 6,
        "images": 7,
        "code": 8,
        "other": 9,
    }
    items.sort(key=lambda x: priority.get(x["category"], 9))

    return {
        "page_url": final_url,
        "page_title": page_title,
        "total": len(items),
        "items": items[:150],
    }

from __future__ import annotations

import asyncio
import mimetypes
import os
import re
import shutil
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional
from urllib.parse import unquote, urlparse

import aiohttp

from .config import TEMP_DIR, detect_category, sanitize_filename
from .fast_net import create_fast_aiohttp_connector
from .models import DownloadTask, SegmentInfo
from .url_resolver import extract_direct_from_html, is_stream_url, rewrite_direct_url

CHUNK_SIZE = 256 * 1024  # 256 KB
MIN_SEGMENT_SIZE = 512 * 1024  # 512 KB minimum per segment
MERGE_BUFFER = 4 * 1024 * 1024  # 4 MB merge buffer
MAX_RETRIES = 6
STALL_CHUNK_TIMEOUT = 22.0  # Auto-reconnect a hung segment after 22s of zero bytes!

MIME_EXT_MAP = {
    # Video
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
    "video/quicktime": ".mov",
    "video/x-msvideo": ".avi",
    "video/mpeg": ".mpeg",
    "video/3gpp": ".3gp",
    # Audio
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/aac": ".aac",
    "audio/opus": ".opus",
    "audio/midi": ".mid",
    # Images
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/svg+xml": ".svg",
    "image/tiff": ".tiff",
    "image/avif": ".avif",
    "image/heic": ".heic",
    "image/x-icon": ".ico",
    # Presentations (Slide)
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.oasis.opendocument.presentation": ".odp",
    "application/vnd.openxmlformats-officedocument.presentationml.slideshow": ".ppsx",
    # Documents & Text
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/msword": ".doc",
    "application/vnd.oasis.opendocument.text": ".odt",
    "application/rtf": ".rtf",
    "text/rtf": ".rtf",
    "application/epub+zip": ".epub",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/html": ".html",
    "text/vtt": ".vtt",
    "application/x-subrip": ".srt",
    # Spreadsheets & Structured Data
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.oasis.opendocument.spreadsheet": ".ods",
    "text/csv": ".csv",
    "text/tab-separated-values": ".tsv",
    "application/json": ".json",
    "application/xml": ".xml",
    "text/xml": ".xml",
    "application/x-yaml": ".yaml",
    # Archives
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "application/x-rar-compressed": ".rar",
    "application/vnd.rar": ".rar",
    "application/x-7z-compressed": ".7z",
    "application/gzip": ".gz",
    "application/x-tar": ".tar",
    "application/x-iso9660-image": ".iso",
    "application/x-apple-diskimage": ".dmg",
    # Programs & Fonts
    "application/x-msdownload": ".exe",
    "application/x-msi": ".msi",
    "application/vnd.android.package-archive": ".apk",
    "application/java-archive": ".jar",
    "font/ttf": ".ttf",
    "font/otf": ".otf",
    "font/woff": ".woff",
    "font/woff2": ".woff2",
}


class DownloadPaused(Exception):
    pass


class DownloadCanceled(Exception):
    pass


class RedirectToVideoEngine(Exception):
    """Raised when an HTTP URL turns out to be a streaming video (HLS/DASH/HTML video page)."""

    def __init__(self, target_url: str, reason: str = ""):
        super().__init__(reason)
        self.target_url = target_url
        self.reason = reason


def build_browser_headers(
    url: str,
    user_agent: str,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
) -> dict[str, str]:
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else ""
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "identity",
        "Connection": "keep-alive",
    }
    if referer and referer.strip():
        headers["Referer"] = referer.strip()
    elif origin:
        headers["Referer"] = origin
    if cookies and cookies.strip():
        headers["Cookie"] = cookies.strip()
    return headers


def _parse_content_disposition(header: Optional[str]) -> Optional[str]:
    if not header:
        return None
    m = re.search(r"filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;]+)", header)
    if m:
        return sanitize_filename(unquote(m.group(1).strip().strip('"')))
    m = re.search(r'filename\s*=\s*"([^"]+)"', header)
    if m:
        return sanitize_filename(unquote(m.group(1).strip()))
    m = re.search(r"filename\s*=\s*([^;]+)", header)
    if m:
        return sanitize_filename(unquote(m.group(1).strip()))
    return None


def _filename_from_url(url: str) -> str:
    parsed = urlparse(url)
    name = unquote(Path(parsed.path).name)
    if not name or name in ("download", "uc", "export", "get", "file"):
        return "download_file"
    return sanitize_filename(name, fallback="download_file")


def _ensure_extension(filename: str, content_type: str) -> str:
    p = Path(filename)
    if p.suffix and len(p.suffix) <= 7:
        return filename
    ct = (content_type or "").split(";")[0].strip().lower()
    ext = MIME_EXT_MAP.get(ct) or mimetypes.guess_extension(ct) or ""
    if ext == ".jpe":
        ext = ".jpg"
    if ext and ext not in (".bin", ".exe") or (ext in (".bin", ".exe") and ct != "application/octet-stream"):
        return f"{filename}{ext}"
    return filename


def _unique_filepath(save_dir: str, filename: str) -> str:
    os.makedirs(save_dir, exist_ok=True)
    target = Path(save_dir) / filename
    if not target.exists():
        return str(target)
    stem, suffix = target.stem, target.suffix
    counter = 1
    while True:
        candidate = Path(save_dir) / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return str(candidate)
        counter += 1


def _task_temp_dir(task_id: str) -> Path:
    d = TEMP_DIR / task_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def cleanup_task_temp(task_id: str) -> None:
    d = TEMP_DIR / task_id
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)


async def probe_url(
    url: str,
    user_agent: str,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
    export_format: Optional[str] = None,
) -> dict:
    """
    Resilient HTTP/HTTPS URL probe supporting redirects, cloud share link rewriting,
    fallback when HEAD or Range is rejected, cookie jars, and HTML media extraction.
    """
    resolved_url, rewrite_note = rewrite_direct_url(url, export_format=export_format)
    headers = build_browser_headers(resolved_url, user_agent, referer=referer, cookies=cookies)
    timeout = aiohttp.ClientTimeout(total=20, connect=8)
    connector = create_fast_aiohttp_connector(limit=32, limit_per_host=16)
    jar = aiohttp.CookieJar(unsafe=True)

    filename = _filename_from_url(resolved_url)
    total_bytes = 0
    supports_range = False
    content_type = "application/octet-stream"
    final_url = resolved_url
    html_preview = ""
    probed_ok = False

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, cookie_jar=jar) as session:
        # 1. Try HEAD
        try:
            async with session.head(resolved_url, allow_redirects=True, headers=headers) as resp:
                final_url = str(resp.url)
                if resp.status < 400:
                    probed_ok = True
                    cd = _parse_content_disposition(resp.headers.get("Content-Disposition"))
                    filename = cd or _filename_from_url(final_url)
                    content_type = resp.headers.get("Content-Type", content_type).split(";")[0].strip().lower()
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.isdigit():
                        total_bytes = int(cl)
                    ar = resp.headers.get("Accept-Ranges", "").lower()
                    supports_range = "bytes" in ar
        except Exception:
            pass

        # 2. Try GET with Range: bytes=0-0 if size/range still unknown
        if not probed_ok or total_bytes <= 0 or not supports_range:
            try:
                range_headers = {**headers, "Range": "bytes=0-0"}
                async with session.get(final_url, allow_redirects=True, headers=range_headers) as resp:
                    if resp.status in (200, 206):
                        probed_ok = True
                        final_url = str(resp.url)
                        cd = _parse_content_disposition(resp.headers.get("Content-Disposition"))
                        if cd:
                            filename = cd
                        elif filename == "download_file":
                            filename = _filename_from_url(final_url)
                        content_type = resp.headers.get("Content-Type", content_type).split(";")[0].strip().lower()

                        if resp.status == 206:
                            supports_range = True
                            cr = resp.headers.get("Content-Range", "")
                            m = re.search(r"/(\d+)$", cr)
                            if m:
                                total_bytes = int(m.group(1))
                        elif resp.status == 200:
                            cl = resp.headers.get("Content-Length")
                            if cl and cl.isdigit():
                                total_bytes = int(cl)
                            ar = resp.headers.get("Accept-Ranges", "").lower()
                            supports_range = supports_range or ("bytes" in ar)
                            if "text/html" in content_type:
                                raw_bytes = await resp.content.read(128 * 1024)
                                html_preview = raw_bytes.decode("utf-8", errors="ignore")
            except Exception:
                pass

        # 3. Plain GET fallback (many non-social servers reject HEAD and Range=0-0 with 403/400/416!)
        if not probed_ok or ("text/html" in content_type and not html_preview):
            try:
                async with session.get(final_url, allow_redirects=True, headers=headers) as resp:
                    if resp.status >= 400:
                        raise RuntimeError(f"Máy chủ trả về mã HTTP {resp.status} ({resp.reason})")
                    probed_ok = True
                    final_url = str(resp.url)
                    cd = _parse_content_disposition(resp.headers.get("Content-Disposition"))
                    if cd:
                        filename = cd
                    elif filename == "download_file":
                        filename = _filename_from_url(final_url)
                    content_type = resp.headers.get("Content-Type", content_type).split(";")[0].strip().lower()
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.isdigit():
                        total_bytes = int(cl)
                    ar = resp.headers.get("Accept-Ranges", "").lower()
                    supports_range = supports_range or ("bytes" in ar)
                    if "text/html" in content_type:
                        raw_bytes = await resp.content.read(160 * 1024)
                        html_preview = raw_bytes.decode("utf-8", errors="ignore")
            except Exception as exc:
                if not probed_ok:
                    raise RuntimeError(f"Không thể kết nối tới URL: {exc}") from exc

    # Check if HTML page actually wraps a direct file (MediaFire / Google Drive confirm / embedded video)
    extracted = None
    if "text/html" in content_type and html_preview:
        extracted = extract_direct_from_html(html_preview, final_url)
        if extracted and extracted["url"] != final_url:
            if extracted["kind"] == "http":
                sub = await probe_url(extracted["url"], user_agent, referer=final_url, cookies=cookies)
                sub["note"] = extracted.get("note") or rewrite_note
                return sub
            else:
                return {
                    "url": extracted["url"],
                    "filename": filename,
                    "total_bytes": 0,
                    "supports_range": False,
                    "content_type": "application/vnd.apple.mpegurl",
                    "category": "video",
                    "prefer_video": True,
                    "note": extracted.get("note"),
                }

    is_hls = (
        is_stream_url(final_url)
        or "mpegurl" in content_type
        or "dash+xml" in content_type
    )
    filename = _ensure_extension(filename, content_type)

    return {
        "url": final_url,
        "filename": filename,
        "total_bytes": total_bytes,
        "supports_range": supports_range,
        "content_type": content_type,
        "category": "video" if is_hls else detect_category(filename),
        "prefer_video": is_hls,
        "note": rewrite_note,
    }


def _build_segments(total_bytes: int, requested_connections: int) -> list[SegmentInfo]:
    if total_bytes <= 0:
        return [SegmentInfo(index=0, start=0, end=-1, downloaded=0, done=False)]
    max_by_size = max(1, total_bytes // MIN_SEGMENT_SIZE)
    num = max(1, min(requested_connections, max_by_size, 32))
    seg_size = total_bytes // num
    segments: list[SegmentInfo] = []
    for i in range(num):
        start = i * seg_size
        end = (start + seg_size - 1) if i < num - 1 else total_bytes - 1
        segments.append(SegmentInfo(index=i, start=start, end=end, downloaded=0, done=False))
    return segments


class SpeedLimiter:
    def __init__(self, kbps: int = 0):
        self.bps = max(0, kbps) * 1024
        self._lock = asyncio.Lock()
        self._next_time = time.monotonic()

    async def throttle(self, num_bytes: int) -> None:
        if self.bps <= 0 or num_bytes <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            wait_time = num_bytes / self.bps
            if self._next_time > now:
                sleep_for = self._next_time - now
                self._next_time += wait_time
            else:
                sleep_for = 0.0
                self._next_time = now + wait_time
        if sleep_for > 0:
            await asyncio.sleep(min(sleep_for, 1.0))


async def _single_stream_fallback(
    task: DownloadTask,
    temp_dir: Path,
    headers: dict[str, str],
    limiter: SpeedLimiter,
    should_pause: Callable[[], bool],
    should_cancel: Callable[[], bool],
) -> None:
    """Clean single-connection GET download for servers that reject Range or multi-connections."""
    # Reset segments to 1 single segment
    for p in temp_dir.glob("part_*"):
        try:
            p.unlink()
        except Exception:
            pass
    seg = SegmentInfo(index=0, start=0, end=-1, downloaded=0, done=False)
    task.segments = [seg]
    task.connections = 1
    task.supports_range = False
    part_path = temp_dir / "part_000"

    connector = create_fast_aiohttp_connector(limit=16, limit_per_host=8)
    timeout = aiohttp.ClientTimeout(total=None, connect=15, sock_read=24)
    jar = aiohttp.CookieJar(unsafe=True)

    for attempt in range(1, MAX_RETRIES + 1):
        if should_cancel():
            raise DownloadCanceled()
        if should_pause():
            raise DownloadPaused()
        req_headers = dict(headers)
        # On retries, progressively drop Referer / Cookie in case a strict CDN rejects them with 403/400
        if attempt == 2:
            req_headers.pop("Referer", None)
        elif attempt >= 3:
            req_headers.pop("Referer", None)
            req_headers.pop("Cookie", None)
        try:
            async with aiohttp.ClientSession(connector=connector, timeout=timeout, cookie_jar=jar) as session:
                async with session.get(task.url, headers=req_headers, allow_redirects=True) as resp:
                    if resp.status >= 400:
                        raise RuntimeError(f"HTTP {resp.status} ({resp.reason})")
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.isdigit():
                        task.total_bytes = int(cl)
                    cd = _parse_content_disposition(resp.headers.get("Content-Disposition"))
                    ct = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
                    if cd and (not task.filename or task.filename == "download_file"):
                        task.filename = cd
                    task.filename = _ensure_extension(task.filename, ct)

                    seg.downloaded = 0
                    with open(part_path, "wb") as fh:
                        async for chunk in resp.content.iter_chunked(CHUNK_SIZE):
                            if should_cancel():
                                raise DownloadCanceled()
                            if should_pause():
                                raise DownloadPaused()
                            fh.write(chunk)
                            n = len(chunk)
                            seg.downloaded += n
                            await limiter.throttle(n)
                    seg.done = True
                    if task.total_bytes <= 0:
                        task.total_bytes = seg.downloaded
                    return
        except (DownloadPaused, DownloadCanceled):
            raise
        except Exception as exc:
            if attempt >= MAX_RETRIES:
                raise RuntimeError(f"Lỗi tải đơn luồng: {exc}") from exc
            await asyncio.sleep(min(2 ** attempt, 6))


async def run_http_download(
    task: DownloadTask,
    user_agent: str,
    speed_limit_kbps: int,
    should_pause: Callable[[], bool],
    should_cancel: Callable[[], bool],
    on_progress: Callable[[DownloadTask], Awaitable[None]],
) -> None:
    """Execute a high-speed multi-segment resumable HTTP/HTTPS download with resilient fallback."""
    temp_dir = _task_temp_dir(task.id)

    if not task.segments or (task.total_bytes == 0 and task.downloaded_bytes == 0):
        info = await probe_url(task.url, user_agent, referer=task.referer, cookies=task.cookies)
        task.url = info["url"]

        if info.get("prefer_video"):
            raise RedirectToVideoEngine(task.url, info.get("note") or "Phát hiện luồng video")

        # If server returned an HTML webpage for a non-html URL, route to video engine fallback
        ct = (info.get("content_type") or "").lower()
        if "text/html" in ct and not task.url.lower().endswith((".html", ".htm")):
            raise RedirectToVideoEngine(task.url, "Trang HTML — chuyển sang bộ phân tích media/video")

        if not task.filename or task.filename == "download_file":
            task.filename = info["filename"]
        else:
            task.filename = _ensure_extension(task.filename, ct)
        task.category = detect_category(task.filename)
        task.total_bytes = info["total_bytes"]
        task.supports_range = info["supports_range"]
        if task.supports_range and task.total_bytes > 0:
            task.segments = _build_segments(task.total_bytes, task.connections)
        else:
            task.segments = [SegmentInfo(index=0, start=0, end=max(-1, task.total_bytes - 1))]
        task.connections = len(task.segments)

    # Reconcile segment downloaded bytes with actual .part files
    for seg in task.segments:
        part_path = temp_dir / f"part_{seg.index:03d}"
        if part_path.exists():
            actual = part_path.stat().st_size
            if seg.end >= 0:
                expected = seg.end - seg.start + 1
                actual = min(actual, expected)
                seg.done = actual >= expected
            seg.downloaded = actual
        else:
            seg.downloaded = 0
            seg.done = False

    task.downloaded_bytes = sum(s.downloaded for s in task.segments)
    task.status = "downloading"
    task.error = None
    await on_progress(task)

    limiter = SpeedLimiter(speed_limit_kbps)
    base_headers = build_browser_headers(task.url, user_agent, referer=task.referer, cookies=task.cookies)

    last_report_time = time.monotonic()
    last_report_bytes = task.downloaded_bytes
    smoothed_speed = 0.0

    async def report_loop(stop_event: asyncio.Event) -> None:
        nonlocal last_report_time, last_report_bytes, smoothed_speed
        while not stop_event.is_set():
            await asyncio.sleep(0.25)
            now = time.monotonic()
            dt = max(now - last_report_time, 0.001)
            cur = sum(s.downloaded for s in task.segments)
            inst_speed = max(0.0, (cur - last_report_bytes) / dt)
            smoothed_speed = inst_speed if smoothed_speed == 0 else (smoothed_speed * 0.65 + inst_speed * 0.35)
            last_report_time = now
            last_report_bytes = cur

            task.downloaded_bytes = cur
            task.speed = smoothed_speed
            if task.total_bytes > 0:
                task.progress = min(99.9, (cur / task.total_bytes) * 100.0)
                rem = max(0, task.total_bytes - cur)
                task.eta = int(rem / smoothed_speed) if smoothed_speed > 1 else None
            else:
                task.progress = 0.0
                task.eta = None
            task.updated_at = time.time()
            await on_progress(task)

    async def download_segment(session: aiohttp.ClientSession, seg: SegmentInfo) -> None:
        if seg.done:
            return
        part_path = temp_dir / f"part_{seg.index:03d}"

        for attempt in range(1, MAX_RETRIES + 1):
            if should_cancel():
                raise DownloadCanceled()
            if should_pause():
                raise DownloadPaused()

            headers = dict(base_headers)
            use_range = task.supports_range and seg.end >= 0
            start_pos = seg.start + seg.downloaded
            if use_range:
                if start_pos > seg.end:
                    seg.done = True
                    return
                headers["Range"] = f"bytes={start_pos}-{seg.end}"
                mode = "ab" if seg.downloaded > 0 else "wb"
            else:
                seg.downloaded = 0
                mode = "wb"

            try:
                async with session.get(task.url, headers=headers, allow_redirects=True) as resp:
                    if resp.status not in (200, 206):
                        raise aiohttp.ClientResponseError(
                            resp.request_info,
                            resp.history,
                            status=resp.status,
                            message=f"HTTP {resp.status}",
                        )
                    if use_range and start_pos > 0 and resp.status == 200:
                        if seg.index == 0:
                            seg.downloaded = 0
                            mode = "wb"
                        else:
                            raise RuntimeError("RANGE_IGNORED")

                    with open(part_path, mode) as fh:
                        while True:
                            if should_cancel():
                                raise DownloadCanceled()
                            if should_pause():
                                raise DownloadPaused()
                            chunk = await asyncio.wait_for(
                                resp.content.read(CHUNK_SIZE),
                                timeout=STALL_CHUNK_TIMEOUT,
                            )
                            if not chunk:
                                break
                            if use_range and seg.end >= 0:
                                remaining = (seg.end - seg.start + 1) - seg.downloaded
                                if remaining <= 0:
                                    break
                                if len(chunk) > remaining:
                                    chunk = chunk[:remaining]
                            fh.write(chunk)
                            n = len(chunk)
                            seg.downloaded += n
                            await limiter.throttle(n)

                    if seg.end >= 0:
                        expected = seg.end - seg.start + 1
                        if seg.downloaded >= expected:
                            seg.done = True
                            return
                        raise RuntimeError(f"Luồng {seg.index + 1} chưa đủ dữ liệu ({seg.downloaded}/{expected})")
                    else:
                        seg.done = True
                        task.total_bytes = seg.downloaded
                        return

            except (DownloadPaused, DownloadCanceled):
                raise
            except Exception as exc:
                if attempt >= MAX_RETRIES:
                    raise RuntimeError(f"Lỗi luồng {seg.index + 1}: {exc}") from exc
                await asyncio.sleep(min(1.5 * attempt, 5))

    stop_event = asyncio.Event()
    reporter = asyncio.create_task(report_loop(stop_event))
    try:
        connector = create_fast_aiohttp_connector(limit=64, limit_per_host=64)
        timeout = aiohttp.ClientTimeout(total=None, connect=15, sock_read=24)
        jar = aiohttp.CookieJar(unsafe=True)
        try:
            async with aiohttp.ClientSession(connector=connector, timeout=timeout, cookie_jar=jar) as session:
                await asyncio.gather(*(download_segment(session, s) for s in task.segments))
        except (DownloadPaused, DownloadCanceled):
            raise
        except Exception:
            # Graceful fallback: if multi-segment OR single-segment failed (403/Referer/rate limit/range ignored), try resilient single-stream!
            await _single_stream_fallback(
                task=task,
                temp_dir=temp_dir,
                headers=base_headers,
                limiter=limiter,
                should_pause=should_pause,
                should_cancel=should_cancel,
            )
    finally:
        stop_event.set()
        try:
            await reporter
        except Exception:
            pass

    if should_cancel():
        raise DownloadCanceled()
    if should_pause():
        raise DownloadPaused()

    task.status = "merging"
    task.speed = 0.0
    task.eta = 0
    task.progress = 99.9
    await on_progress(task)

    dest_path = (
        task.filepath
        if (task.filepath and not os.path.exists(task.filepath))
        else _unique_filepath(task.save_dir, task.filename)
    )
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)

    loop = asyncio.get_running_loop()

    def _merge_sync() -> int:
        total_written = 0
        with open(dest_path, "wb") as out_f:
            for seg in sorted(task.segments, key=lambda x: x.index):
                part_path = temp_dir / f"part_{seg.index:03d}"
                if not part_path.exists():
                    continue
                with open(part_path, "rb") as in_f:
                    while True:
                        buf = in_f.read(MERGE_BUFFER)
                        if not buf:
                            break
                        out_f.write(buf)
                        total_written += len(buf)
        return total_written

    final_size = await loop.run_in_executor(None, _merge_sync)
    cleanup_task_temp(task.id)

    if final_size <= 0 and task.total_bytes != 0:
        try:
            if os.path.exists(dest_path):
                os.remove(dest_path)
        except Exception:
            pass
        raise RuntimeError("Tệp tải về bị rỗng (0 byte) — kết nối bị máy chủ từ chối hoặc ngắt giữa chừng.")

    task.filepath = dest_path
    task.filename = Path(dest_path).name
    task.category = detect_category(task.filename)
    task.downloaded_bytes = final_size
    task.total_bytes = max(task.total_bytes, final_size)
    task.progress = 100.0
    task.speed = 0.0
    task.eta = 0
    task.status = "completed"
    task.completed_at = time.time()
    task.updated_at = time.time()
    await on_progress(task)

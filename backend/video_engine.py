from __future__ import annotations

import asyncio
import os
import tempfile
import time
from pathlib import Path
from typing import Awaitable, Callable, Optional
from urllib.parse import urlparse

import yt_dlp

from .config import detect_category, get_ffmpeg_path, sanitize_filename
from .models import DownloadTask

# Public-first platforms where yt-dlp's native extractor works cleanly WITHOUT browser cookies
# (sending mismatched Chrome cookies/UA often triggers 403 Forbidden WAF, e.g. TikTok).
# If the clean attempt fails (e.g. private/age-gated/login-required), we automatically fall back to browser cookies!
_PUBLIC_FIRST_HOSTS = (
    "tiktok.com",
    "douyin.com",
    "youtube.com",
    "youtu.be",
    "pinterest.com",
    "pin.it",
    "vimeo.com",
    "dailymotion.com",
    "dai.ly",
    "bilibili.com",
    "b23.tv",
    "soundcloud.com",
    "twitch.tv",
    "reddit.com",
    "v.redd.it",
    "redd.it",
    "snapchat.com",
    "streamable.com",
    "rumble.com",
    "odysee.com",
    "ted.com",
    "giphy.com",
    "imgur.com",
    "9gag.com",
)


def _is_public_first_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return any(host == d or host.endswith("." + d) for d in _PUBLIC_FIRST_HOSTS)


def _extract_with_cascade(
    url: str,
    base_opts: dict,
    download: bool,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
    user_agent: Optional[str] = None,
    cookie_file: Optional[str] = None,
    audio_only: bool = False,
) -> dict:
    """
    Resilient multi-strategy yt-dlp runner:
    - Public-first sites (TikTok/YouTube/Pinterest/...): try clean native yt-dlp first, then cookie+browser-header fallback.
    - Auth-often sites (FB/IG/X/Threads/...): try cookie+browser-header first when cookies exist, then clean native fallback.
    - Always falls back to `bv*+ba/b/best` when a requested format is unavailable.
    """
    clean_opts = dict(base_opts)
    auth_opts = dict(base_opts)
    headers = _build_ydl_headers(referer, cookies, user_agent)
    if headers:
        auth_opts["http_headers"] = headers
    if cookie_file:
        auth_opts["cookiefile"] = cookie_file

    has_auth = bool(cookie_file or (cookies and cookies.strip()))
    has_extra = bool(has_auth or headers)

    if _is_public_first_url(url):
        strategies = [clean_opts, auth_opts] if has_extra else [clean_opts]
    else:
        if has_auth:
            strategies = [auth_opts, clean_opts]
        elif headers:
            strategies = [clean_opts, auth_opts]
        else:
            strategies = [clean_opts]

    last_err: Optional[Exception] = None
    for strat_opts in strategies:
        try:
            with yt_dlp.YoutubeDL(strat_opts) as ydl:
                info = ydl.extract_info(url, download=download)
            if info is not None:
                return info
        except (VideoDownloadCanceled, VideoDownloadPaused):
            raise
        except yt_dlp.utils.DownloadError as err:
            err_msg = str(err)
            if "Requested format is not available" in err_msg and not audio_only:
                try:
                    fb_opts = dict(strat_opts)
                    fb_opts["format"] = "bv*+ba/b/best"
                    with yt_dlp.YoutubeDL(fb_opts) as ydl:
                        info = ydl.extract_info(url, download=download)
                    if info is not None:
                        return info
                except (VideoDownloadCanceled, VideoDownloadPaused):
                    raise
                except Exception as fb_err:
                    last_err = fb_err
                    continue
            last_err = err
            continue
        except Exception as err:
            last_err = err
            continue

    if last_err:
        raise last_err
    raise RuntimeError("Không thể trích xuất hoặc tải video từ đường dẫn này.")


def _write_temp_netscape_cookies(cookie_entries: Optional[list[dict]]) -> Optional[str]:
    """Convert browser extension chrome.cookies.getAll() entries into a temporary Netscape cookiefile for yt-dlp."""
    if not cookie_entries:
        return None
    lines = ["# Netscape HTTP Cookie File\n"]
    written = 0
    for c in cookie_entries:
        domain = str(c.get("domain") or "").strip()
        name = str(c.get("name") or "").strip()
        value = str(c.get("value") or "")
        if not domain or not name:
            continue
        include_sub = "TRUE" if domain.startswith(".") else "FALSE"
        path = str(c.get("path") or "/")
        secure = "TRUE" if c.get("secure") else "FALSE"
        exp = int(c.get("expirationDate") or 0)
        lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{exp}\t{name}\t{value}\n")
        written += 1
    if written == 0:
        return None
    fd, tmp_path = tempfile.mkstemp(prefix="hyperdm_ck_", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.writelines(lines)
    return tmp_path


def _cleanup_cookiefile(path: Optional[str]) -> None:
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass


class VideoDownloadCanceled(Exception):
    pass


class VideoDownloadPaused(Exception):
    pass


class VideoDownloadStalled(Exception):
    pass


def _human_res(height: Optional[int]) -> str:
    if not height:
        return "Tốt nhất"
    if height >= 2160:
        return f"4K ({height}p)"
    if height >= 1440:
        return f"2K ({height}p)"
    return f"{height}p"


def _build_ydl_headers(referer: Optional[str], cookies: Optional[str], user_agent: Optional[str] = None) -> dict:
    h: dict[str, str] = {}
    if user_agent:
        h["User-Agent"] = user_agent
    if referer and referer.strip():
        h["Referer"] = referer.strip()
    if cookies and cookies.strip():
        h["Cookie"] = cookies.strip()
    return h


def analyze_video_sync(
    url: str,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
    user_agent: Optional[str] = None,
    cookie_entries: Optional[list[dict]] = None,
) -> dict:
    """Extract metadata & curated quality options for social media, HLS/DASH, or general video sites."""
    cookie_file = _write_temp_netscape_cookies(cookie_entries)
    ydl_opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        "nocheckcertificate": True,
    }
    ffmpeg_path = get_ffmpeg_path()
    if ffmpeg_path:
        ydl_opts["ffmpeg_location"] = ffmpeg_path

    try:
        info = _extract_with_cascade(
            url=url,
            base_opts=ydl_opts,
            download=False,
            referer=referer,
            cookies=cookies,
            user_agent=user_agent,
            cookie_file=cookie_file,
            audio_only=False,
        )
    finally:
        _cleanup_cookiefile(cookie_file)

    if not info:
        raise RuntimeError("Không thể lấy thông tin video từ đường dẫn này.")

    if "entries" in info and info["entries"]:
        entries = [e for e in info["entries"] if e]
        if entries:
            info = entries[0]

    title = info.get("title") or "video_download"
    thumbnail = info.get("thumbnail")
    duration = info.get("duration")
    uploader = info.get("uploader") or info.get("channel") or info.get("extractor_key") or "Web"
    extractor = info.get("extractor_key") or "Video"

    formats = info.get("formats") or []
    heights: dict[int, int] = {}
    best_audio_size = 0

    for f in formats:
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        size = f.get("filesize") or f.get("filesize_approx") or 0
        if vcodec == "none" and acodec != "none":
            if size > best_audio_size:
                best_audio_size = size
        elif vcodec != "none":
            h = f.get("height")
            if h and h >= 144:
                if h not in heights or size > heights[h]:
                    heights[h] = size

    options: list[dict] = [
        {
            "format_id": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo*+bestaudio/best",
            "label": "Chất lượng tốt nhất (MP4)",
            "resolution": "Best",
            "ext": "mp4",
            "audio_only": False,
            "filesize": 0,
        }
    ]

    for h in sorted(heights.keys(), reverse=True):
        if h not in (2160, 1440, 1080, 720, 480, 360) and len(options) > 6:
            continue
        est = heights[h] + (best_audio_size if heights[h] else 0)
        options.append(
            {
                "format_id": f"bestvideo*[height<={h}]+bestaudio/best[height<={h}]/best",
                "label": f"{_human_res(h)} (MP4)",
                "resolution": f"{h}p",
                "ext": "mp4",
                "audio_only": False,
                "filesize": est,
            }
        )

    options.extend(
        [
            {
                "format_id": "bestaudio/best",
                "label": "🎵 Âm thanh — MP3 (320 kbps)",
                "resolution": "Audio",
                "ext": "mp3",
                "audio_only": True,
                "audio_format": "mp3",
                "filesize": best_audio_size,
            },
            {
                "format_id": "bestaudio/best",
                "label": "🎵 Âm thanh — M4A (AAC chất lượng cao)",
                "resolution": "Audio",
                "ext": "m4a",
                "audio_only": True,
                "audio_format": "m4a",
                "filesize": best_audio_size,
            },
            {
                "format_id": "bestaudio/best",
                "label": "🎵 Âm thanh — WAV (Lossless không nén)",
                "resolution": "Audio",
                "ext": "wav",
                "audio_only": True,
                "audio_format": "wav",
                "filesize": 0,
            },
            {
                "format_id": "bestaudio/best",
                "label": "🎵 Âm thanh — FLAC (Lossless)",
                "resolution": "Audio",
                "ext": "flac",
                "audio_only": True,
                "audio_format": "flac",
                "filesize": 0,
            },
            {
                "format_id": "bestaudio/best",
                "label": "🎵 Âm thanh — OGG (Vorbis)",
                "resolution": "Audio",
                "ext": "ogg",
                "audio_only": True,
                "audio_format": "ogg",
                "filesize": best_audio_size,
            },
        ]
    )

    return {
        "url": url,
        "title": title,
        "suggested_filename": sanitize_filename(title) + ".mp4",
        "thumbnail": thumbnail,
        "duration": duration,
        "uploader": uploader,
        "platform": extractor,
        "formats": options,
    }


async def analyze_video(
    url: str,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
    user_agent: Optional[str] = None,
    cookie_entries: Optional[list[dict]] = None,
) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, analyze_video_sync, url, referer, cookies, user_agent, cookie_entries
    )


def analyze_playlist_sync(
    url: str,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
    user_agent: Optional[str] = None,
    max_items: int = 80,
) -> dict:
    """Quickly extract entries of a YouTube/SoundCloud/Bilibili/etc. playlist without downloading."""
    ydl_opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "playlistend": max_items,
        "nocheckcertificate": True,
    }
    headers = _build_ydl_headers(referer, cookies, user_agent)
    if headers:
        ydl_opts["http_headers"] = headers

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        raise RuntimeError("Không lấy được danh sách phát từ đường dẫn này.")

    raw_entries = info.get("entries") or []
    items = []
    for idx, entry in enumerate(raw_entries):
        if not entry:
            continue
        eurl = entry.get("url") or entry.get("webpage_url")
        if eurl and not eurl.startswith("http"):
            # YouTube flat playlist gives video ID in `url`
            if "youtube" in (info.get("extractor_key") or "").lower() or "youtube.com" in url.lower():
                eurl = f"https://www.youtube.com/watch?v={eurl}"
        if not eurl or not eurl.startswith("http"):
            continue
        items.append(
            {
                "index": idx + 1,
                "title": entry.get("title") or f"Video #{idx + 1}",
                "url": eurl,
                "duration": entry.get("duration"),
                "uploader": entry.get("uploader") or entry.get("channel") or "",
            }
        )

    return {
        "is_playlist": len(items) > 1,
        "title": info.get("title") or "Danh sách phát",
        "uploader": info.get("uploader") or info.get("channel") or "",
        "platform": info.get("extractor_key") or "Playlist",
        "count": len(items),
        "items": items,
    }


async def analyze_playlist(
    url: str,
    referer: Optional[str] = None,
    cookies: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> dict:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, analyze_playlist_sync, url, referer, cookies, user_agent)


async def run_video_download(
    task: DownloadTask,
    speed_limit_kbps: int,
    should_pause: Callable[[], bool],
    should_cancel: Callable[[], bool],
    on_progress: Callable[[DownloadTask], Awaitable[None]],
    user_agent: Optional[str] = None,
    cookie_entries: Optional[list[dict]] = None,
) -> None:
    """Download social media, HLS/DASH, or general web videos with yt-dlp + concurrent fragments + ffmpeg merge."""
    loop = asyncio.get_running_loop()
    os.makedirs(task.save_dir, exist_ok=True)
    ffmpeg_path = get_ffmpeg_path()

    base_stem = sanitize_filename(Path(task.filename).stem if task.filename else "%(title)s")
    if base_stem in ("download_file", "video_download", "audio_download", ""):
        outtmpl = str(Path(task.save_dir) / "%(title).100s [%(id)s].%(ext)s")
    else:
        outtmpl = str(Path(task.save_dir) / f"{base_stem}.%(ext)s")

    last_emit = 0.0
    last_bytes_seen = 0
    last_bytes_ts = time.monotonic()
    final_filepath: list[str] = []

    def emit() -> None:
        # Completely non-blocking dispatch so yt-dlp's download thread NEVER stalls waiting on disk/WS!
        try:
            loop.call_soon_threadsafe(lambda: asyncio.create_task(on_progress(task)))
        except Exception:
            pass

    def progress_hook(d: dict) -> None:
        nonlocal last_emit, last_bytes_seen, last_bytes_ts
        if should_cancel():
            raise VideoDownloadCanceled("Đã hủy tải xuống.")
        if should_pause():
            raise VideoDownloadPaused("Đã tạm dừng tải xuống.")

        status = d.get("status")
        now = time.monotonic()
        if status == "downloading":
            downloaded = int(d.get("downloaded_bytes") or 0)
            total = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
            speed = float(d.get("speed") or 0.0)
            eta = d.get("eta")

            if downloaded > last_bytes_seen:
                last_bytes_seen = downloaded
                last_bytes_ts = now
            elif (now - last_bytes_ts) >= 28.0 and speed < 1024:
                # Active stall watchdog: reconnect cleanly and resume from .part with fresh CDN URLs!
                last_bytes_ts = now
                raise VideoDownloadStalled("Kết nối video bị khựng quá 28s — đang tự kết nối lại và tải tiếp...")

            task.status = "downloading"
            task.downloaded_bytes = downloaded
            if total > 0:
                task.total_bytes = total
                task.progress = min(99.5, (downloaded / total) * 100.0)
            task.speed = speed
            task.eta = int(eta) if eta is not None else None
            task.updated_at = time.time()

            fn = d.get("filename")
            if fn:
                final_filepath.clear()
                final_filepath.append(fn)

            if now - last_emit >= 0.30:
                last_emit = now
                emit()

        elif status == "finished":
            last_bytes_ts = now
            fn = d.get("filename")
            if fn:
                final_filepath.clear()
                final_filepath.append(fn)
            task.status = "merging"
            task.progress = 99.5
            task.speed = 0.0
            task.eta = 0
            task.updated_at = time.time()
            emit()

    def _download_sync() -> dict:
        cookie_file = _write_temp_netscape_cookies(cookie_entries)
        # Anti-stall yt-dlp configuration:
        # - socket_timeout=20s prevents infinite socket hang when CDN drops mid-stream
        # - http_chunk_size=10MB defeats YouTube/CDN bandwidth throttling stalls
        # - concurrent_fragment_downloads capped at 6 prevents CDN 429/TCP resets
        # - retries=10 + fragment_retries=12 + continuedl=True ensures seamless recovery!
        ydl_opts: dict = {
            "outtmpl": outtmpl,
            "windowsfilenames": True,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "nocheckcertificate": True,
            "socket_timeout": 20,
            "http_chunk_size": 10 * 1024 * 1024,
            "concurrent_fragment_downloads": max(1, min(task.connections, 6)),
            "progress_hooks": [progress_hook],
            "continuedl": True,
            "retries": 10,
            "fragment_retries": 12,
            "extractor_retries": 4,
            "file_access_retries": 5,
            "retry_sleep_functions": {
                "http": lambda n: min(1.5 * n, 6.0),
                "fragment": lambda n: min(1.2 * n, 5.0),
            },
            "merge_output_format": "mp4" if not task.audio_only else None,
        }
        if speed_limit_kbps > 0:
            ydl_opts["ratelimit"] = speed_limit_kbps * 1024
        if ffmpeg_path:
            ydl_opts["ffmpeg_location"] = ffmpeg_path

        if task.audio_only:
            acodec = (task.audio_format or "mp3").lower().strip(".")
            if acodec not in ("mp3", "m4a", "wav", "flac", "ogg", "opus"):
                acodec = "mp3"
            ydl_opts["format"] = "bestaudio/best"
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": acodec,
                    "preferredquality": "320" if acodec in ("mp3", "m4a", "ogg") else "0",
                }
            ]
        else:
            ydl_opts["format"] = (
                task.format_id
                or "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo*+bestaudio/best"
            )
            if task.download_subtitles:
                ydl_opts["writesubtitles"] = True
                ydl_opts["writeautomaticsub"] = True
                ydl_opts["subtitleslangs"] = ["vi", "en"]
                ydl_opts["subtitlesformat"] = "srt/vtt/best"

        try:
            # Up to 3 full anti-stall recovery cycles: if a signed social CDN link stalls/expires mid-download,
            # re-extract fresh URLs and resume cleanly from the existing .part file!
            info = None
            for recovery_try in range(3):
                try:
                    info = _extract_with_cascade(
                        url=task.url,
                        base_opts=ydl_opts,
                        download=True,
                        referer=task.referer,
                        cookies=task.cookies,
                        user_agent=user_agent,
                        cookie_file=cookie_file,
                        audio_only=task.audio_only,
                    )
                    break
                except (VideoDownloadCanceled, VideoDownloadPaused):
                    raise
                except VideoDownloadStalled:
                    if recovery_try >= 2:
                        raise RuntimeError("Luồng tải video bị máy chủ ngắt/khựng nhiều lần — hãy thử Tiếp tục tải lại.")
                    time.sleep(1.5)
                    continue
                except Exception as exc:
                    low_err = str(exc).lower()
                    transient = any(k in low_err for k in ("timed out", "timeout", "connection reset", "eof", "broken pipe", "incomplete", "chunked", "temporarily unavailable", "502", "503", "504", "429"))
                    if transient and recovery_try < 2:
                        time.sleep(2.0 * (recovery_try + 1))
                        continue
                    raise
        finally:
            _cleanup_cookiefile(cookie_file)

        if info and "entries" in info and info["entries"]:
            info = next((e for e in info["entries"] if e), info)
        return info or {}

    task.status = "downloading"
    task.error = None
    await on_progress(task)

    info = await loop.run_in_executor(None, _download_sync)

    resolved = None
    if info:
        req = info.get("requested_downloads") or []
        if req and req[0].get("filepath"):
            resolved = req[0]["filepath"]
    if not resolved and final_filepath:
        cand = Path(final_filepath[-1])
        if task.audio_only:
            aext = "." + ((task.audio_format or "mp3").lower().strip("."))
            a_cand = cand.with_suffix(aext)
            resolved = str(a_cand) if a_cand.exists() else str(cand)
        else:
            mp4_cand = cand.with_suffix(".mp4")
            resolved = str(mp4_cand) if mp4_cand.exists() else str(cand)

    if resolved and os.path.exists(resolved):
        size = os.path.getsize(resolved)
        if size <= 0:
            raise RuntimeError("Tệp video tải về bị rỗng (0 byte) — nguồn bị ngắt kết nối.")
        task.filepath = resolved
        task.filename = Path(resolved).name
        task.total_bytes = size
        task.downloaded_bytes = size
    elif info and info.get("title"):
        ext = "." + ((task.audio_format or "mp3").lower().strip(".")) if task.audio_only else ".mp4"
        task.filename = sanitize_filename(info["title"]) + ext

    if info and info.get("thumbnail"):
        task.thumbnail = info.get("thumbnail")

    task.category = detect_category(task.filename, is_video_task=True)
    task.progress = 100.0
    task.speed = 0.0
    task.eta = 0
    task.status = "completed"
    task.completed_at = time.time()
    task.updated_at = time.time()
    await on_progress(task)

from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import urlparse

from .config import category_subfolder, detect_category, is_social_url, sanitize_filename
from .editor import apply_edit, compute_hashes, inspect_file, rename_file
from .http_engine import (
    DownloadCanceled,
    DownloadPaused,
    RedirectToVideoEngine,
    cleanup_task_temp,
    probe_url,
    run_http_download,
)
from .models import AddDownloadRequest, DownloadTask, PostProcessOptions, SettingsModel
from .storage import Storage
from .url_resolver import (
    download_webpage_as_document,
    expand_short_url,
    get_google_export_options,
    is_data_uri,
    is_stream_url,
    resolve_pinterest_image_fallback,
    rewrite_direct_url,
    save_data_uri_sync,
    scrape_page_links,
)
from .video_engine import (
    VideoDownloadCanceled,
    VideoDownloadPaused,
    analyze_playlist,
    analyze_video,
    run_video_download,
)


class DownloadManager:
    def __init__(self) -> None:
        self.storage = Storage()
        self.settings: SettingsModel = self.storage.load_settings()
        self.tasks: dict[str, DownloadTask] = {}
        self._running: dict[str, asyncio.Task] = {}
        self._pause_flags: dict[str, bool] = {}
        self._cancel_flags: dict[str, bool] = {}
        self._transient_cookies: dict[str, list[dict]] = {}
        self._transient_uas: dict[str, str] = {}
        self._last_disk_save: dict[str, float] = {}
        self._last_status_saved: dict[str, str] = {}
        self._listeners: set[Callable[[dict], None]] = set()
        self._load_existing()

    @staticmethod
    def _cookie_header_from_entries(url: str, entries: Optional[list[dict]]) -> Optional[str]:
        if not entries:
            return None
        try:
            host = (urlparse(url).hostname or "").lower()
        except Exception:
            return None
        if not host:
            return None
        pairs = []
        for c in entries:
            dom = str(c.get("domain") or "").lstrip(".").lower()
            name = str(c.get("name") or "").strip()
            val = str(c.get("value") or "")
            if not dom or not name:
                continue
            if host == dom or host.endswith("." + dom):
                pairs.append(f"{name}={val}")
        return "; ".join(pairs) if pairs else None

    def _load_existing(self) -> None:
        for task in self.storage.load_tasks():
            if task.status in ("downloading", "merging", "processing", "queued"):
                task.status = "paused"
                task.speed = 0.0
                task.eta = None
                self.storage.save_task(task)
            self.tasks[task.id] = task

    def subscribe(self, cb: Callable[[dict], None]) -> None:
        self._listeners.add(cb)

    def unsubscribe(self, cb: Callable[[dict], None]) -> None:
        self._listeners.discard(cb)

    def _emit(self, event: str, payload: dict) -> None:
        message = {"event": event, "data": payload}
        for cb in list(self._listeners):
            try:
                cb(message)
            except Exception:
                self._listeners.discard(cb)

    def list_tasks(self) -> list[DownloadTask]:
        return sorted(self.tasks.values(), key=lambda t: t.created_at, reverse=True)

    def get_settings(self) -> SettingsModel:
        return self.settings

    def update_settings(self, new_settings: SettingsModel) -> SettingsModel:
        os.makedirs(new_settings.download_dir, exist_ok=True)
        self.settings = new_settings
        self.storage.save_settings(new_settings)
        self._emit("settings_updated", new_settings.model_dump())
        asyncio.create_task(self._schedule())
        return self.settings

    async def analyze_url(
        self,
        url: str,
        referer: Optional[str] = None,
        cookies: Optional[str] = None,
        download_profile: str = "auto",
        cookie_entries: Optional[list[dict]] = None,
        browser_ua: Optional[str] = None,
    ) -> dict:
        url = url.strip()
        if not url:
            raise ValueError("URL không được để trống.")
        effective_ua = (browser_ua or "").strip() or self.settings.user_agent
        effective_cookies = cookies or self._cookie_header_from_entries(url, cookie_entries)

        if is_data_uri(url):
            return {
                "type": "http",
                "url": url,
                "filename": "data_file",
                "total_bytes": len(url),
                "supports_range": False,
                "category": "images" if "image/" in url[:40].lower() else "other",
                "note": "Nhận diện dữ liệu Data URI (base64) — sẵn sàng giải mã và lưu thành tệp",
            }

        expanded, expand_note = await expand_short_url(url, self.settings.user_agent)

        # 1. Google Docs / Slides / Sheets -> return ALL export formats (DOCX/PDF/PPTX/ODP/XLSX/CSV/TXT/EPUB)
        gdoc = get_google_export_options(expanded)
        if gdoc:
            return {
                "type": "exportable",
                "url": expanded,
                "title": gdoc["title"],
                "category": gdoc["category"],
                "suggested_filename": gdoc["default_filename"],
                "formats": gdoc["formats"],
                "note": f"Nhận diện {gdoc['title']} — chọn đúng định dạng xuất bạn cần bên dưới!",
            }

        # 2. Explicit webpage document mode -> offer .md / .txt / .html directly
        if download_profile == "documents":
            try:
                info = await probe_url(expanded, self.settings.user_agent, referer=referer, cookies=cookies)
                if "text/html" in (info.get("content_type") or "").lower():
                    return {
                        "type": "webpage",
                        "url": info["url"],
                        "title": info["filename"],
                        "category": "documents",
                        "suggested_filename": Path(info["filename"]).stem + ".md",
                        "formats": [
                            {"format_id": "md", "ext": "md", "label": "📄 Markdown sạch (.md) — Dễ đọc & chỉnh sửa"},
                            {"format_id": "txt", "ext": "txt", "label": "📝 Văn bản thuần (.txt)"},
                            {"format_id": "html", "ext": "html", "label": "🌐 Trang HTML gốc (.html)"},
                        ],
                        "note": "Trang web văn bản — chọn định dạng lưu (.md / .txt / .html)",
                    }
                return {"type": "http", **info}
            except Exception:
                pass

        # 3. Playlist detection
        low_exp = expanded.lower()
        if ("list=" in low_exp and "youtube.com" in low_exp) or "/playlist?" in low_exp or "/sets/" in low_exp:
            try:
                pl = await analyze_playlist(
                    expanded, referer=referer, cookies=cookies, user_agent=self.settings.user_agent
                )
                if pl.get("is_playlist") and pl.get("count", 0) > 1:
                    return {"type": "playlist", "note": expand_note, **pl}
            except Exception:
                pass

        # 4. Social / video / audio / stream URLs (unless user forced raw HTTP)
        if download_profile != "raw" and (
            download_profile in ("video", "audio")
            or (self.settings.auto_detect_social and is_social_url(expanded))
            or is_stream_url(expanded)
        ):
            try:
                info = await analyze_video(
                    expanded,
                    referer=referer,
                    cookies=cookies,
                    user_agent=effective_ua,
                    cookie_entries=cookie_entries,
                )
                return {"type": "video", "note": expand_note, **info}
            except Exception as vid_err:
                img_fb = await resolve_pinterest_image_fallback(expanded, self.settings.user_agent)
                if img_fb and img_fb.get("url"):
                    info = await probe_url(
                        img_fb["url"], self.settings.user_agent, referer=expanded, cookies=cookies
                    )
                    info["note"] = img_fb.get("note") or expand_note
                    return {"type": "http", **info}
                if download_profile in ("video", "audio"):
                    # Maybe it's a direct mp4/mp3 file link -> fall through to HTTP probe!
                    pass
                else:
                    raise vid_err

        # 5. Smart HTTP probe for ANY file format (PDF, PPTX, DOCX, XLSX, ZIP, EXE, MP4, MP3, PNG, BIN...)
        try:
            info = await probe_url(expanded, effective_ua, referer=referer, cookies=effective_cookies)
            if expand_note and not info.get("note"):
                info["note"] = expand_note
            ct = (info.get("content_type") or "").lower()
            if download_profile != "raw" and (info.get("prefer_video") or "text/html" in ct):
                try:
                    vinfo = await analyze_video(
                        info["url"],
                        referer=referer or expanded,
                        cookies=cookies,
                        user_agent=self.settings.user_agent,
                    )
                    return {"type": "video", "note": info.get("note"), **vinfo}
                except Exception:
                    if "text/html" in ct:
                        return {
                            "type": "webpage",
                            "url": info["url"],
                            "title": info["filename"],
                            "category": "documents",
                            "suggested_filename": Path(info["filename"]).stem + ".md",
                            "formats": [
                                {"format_id": "md", "ext": "md", "label": "📄 Lưu trang thành Markdown (.md)"},
                                {"format_id": "txt", "ext": "txt", "label": "📝 Lưu thành Văn bản thuần (.txt)"},
                                {"format_id": "html", "ext": "html", "label": "🌐 Lưu mã HTML gốc (.html)"},
                            ],
                            "note": "Đây là trang web HTML — bạn có thể lưu thành văn bản (.md/.txt/.html) hoặc dùng 🌐 Quét trang web để tìm tệp đính kèm!",
                        }
            return {"type": "http", **info}
        except Exception as http_err:
            try:
                vinfo = await analyze_video(
                    expanded, referer=referer, cookies=cookies, user_agent=self.settings.user_agent
                )
                return {"type": "video", "note": expand_note, **vinfo}
            except Exception:
                raise RuntimeError(
                    f"Không thể phân tích đường dẫn ({http_err}). Nếu trang yêu cầu đăng nhập hoặc chống hotlink, hãy nhập thêm Referer/Cookie hoặc dùng 🌐 Quét trang web."
                )

    async def grab_page_links(
        self,
        url: str,
        referer: Optional[str] = None,
        cookies: Optional[str] = None,
    ) -> dict:
        return await scrape_page_links(
            url, user_agent=self.settings.user_agent, referer=referer, cookies=cookies
        )

    async def add_download(self, req: AddDownloadRequest) -> DownloadTask:
        url = req.url.strip()
        if not url:
            raise ValueError("URL không hợp lệ.")

        now = time.time()
        task_id = uuid.uuid4().hex[:12]
        profile = req.download_profile or "auto"

        # Rewrite Google Drive / Google Docs-Slides-Sheets (with chosen export_format) / Dropbox / GitHub / etc.
        rewritten, _ = rewrite_direct_url(url, export_format=req.export_format)
        audio_only = bool(req.audio_only or profile == "audio")
        audio_format = req.audio_format or ("mp3" if audio_only else None)

        task_type = req.task_type
        if not task_type:
            if profile == "raw" or req.export_format in ("md", "txt", "html", "docx", "pdf", "pptx", "odp", "xlsx", "ods", "csv", "tsv", "epub", "rtf", "odt"):
                task_type = "http"
            elif (self.settings.auto_detect_social and is_social_url(rewritten)) or is_stream_url(rewritten):
                task_type = "video"
            else:
                task_type = "http"

        save_dir = req.save_dir.strip() if req.save_dir else self.settings.download_dir
        os.makedirs(save_dir, exist_ok=True)

        if req.export_format and req.export_format in ("md", "txt", "html", "docx", "pdf", "pptx", "odp", "xlsx", "ods", "csv", "tsv", "epub", "rtf", "odt"):
            default_name = f"document.{req.export_format}"
        elif task_type == "video" and audio_only:
            default_name = f"audio_download.{audio_format or 'mp3'}"
        elif task_type == "video":
            default_name = "video_download.mp4"
        else:
            default_name = "download_file"

        filename = sanitize_filename(req.filename, fallback=default_name) if req.filename else default_name
        connections = req.connections or self.settings.default_connections

        initial_cat = detect_category(filename, is_video_task=(task_type == "video"))
        if initial_cat == "other" and profile in ("video", "audio", "presentations", "documents", "spreadsheets", "images"):
            initial_cat = profile

        task = DownloadTask(
            id=task_id,
            url=rewritten,
            filename=filename,
            save_dir=save_dir,
            task_type=task_type,
            download_profile=profile,
            category=initial_cat,
            status="queued" if req.auto_start else "paused",
            connections=connections,
            format_id=req.format_id,
            audio_only=audio_only,
            audio_format=audio_format,
            download_subtitles=req.download_subtitles,
            export_format=req.export_format,
            organize_by_category=req.organize_by_category,
            thumbnail=req.thumbnail,
            referer=req.referer,
            cookies=req.cookies,
            post_process=req.post_process,
            created_at=now,
            updated_at=now,
        )

        self.tasks[task.id] = task
        if req.cookie_entries:
            self._transient_cookies[task.id] = req.cookie_entries
        if req.browser_ua:
            self._transient_uas[task.id] = req.browser_ua.strip()
        self.storage.save_task(task)
        self._emit("task_updated", task.model_dump())

        if req.auto_start:
            await self._schedule()
        return task

    async def _on_task_progress(self, task: DownloadTask) -> None:
        self.tasks[task.id] = task
        now = time.monotonic()
        status_changed = self._last_status_saved.get(task.id) != task.status
        if status_changed or (now - self._last_disk_save.get(task.id, 0.0)) >= 1.5:
            self.storage.save_task(task)
            self._last_disk_save[task.id] = now
            self._last_status_saved[task.id] = task.status
        self._emit("task_updated", task.model_dump())

    async def _run_post_process_if_enabled(self, task: DownloadTask) -> None:
        pp = task.post_process
        if not pp or not pp.enabled:
            return
        if not task.filepath or not os.path.exists(task.filepath):
            return

        task.status = "processing"
        task.speed = 0.0
        task.eta = None
        task.progress = 99.8
        task.updated_at = time.time()
        await self._on_task_progress(task)

        try:
            result = await apply_edit(task.filepath, pp)
            out_path = result.get("output_path")
            if out_path and os.path.isfile(out_path) and not pp.keep_original:
                task.filepath = out_path
                task.filename = Path(out_path).name
                task.total_bytes = os.path.getsize(out_path)
                task.downloaded_bytes = task.total_bytes
                task.category = detect_category(task.filename)
            task.post_process_note = result.get("summary") or "Đã xử lý hậu kỳ thành công"
        except Exception as exc:
            task.post_process_note = f"Tải xong, nhưng lỗi xử lý hậu kỳ: {exc}"

        task.status = "completed"
        task.progress = 100.0
        task.completed_at = time.time()
        task.updated_at = time.time()
        await self._on_task_progress(task)

    async def _organize_file_if_enabled(self, task: DownloadTask) -> None:
        should_org = (
            task.organize_by_category
            if task.organize_by_category is not None
            else self.settings.organize_by_category
        )
        if not should_org or not task.filepath or not os.path.isfile(task.filepath):
            return
        src = Path(task.filepath)
        target_dir = Path(category_subfolder(task.save_dir, task.category))
        if src.parent.resolve() == target_dir.resolve():
            return
        dest = target_dir / src.name
        idx = 1
        while dest.exists():
            dest = target_dir / f"{src.stem} ({idx}){src.suffix}"
            idx += 1
        try:
            src.replace(dest)
            task.filepath = str(dest)
            task.filename = dest.name
            self.storage.save_task(task)
            self._emit("task_updated", task.model_dump())
        except Exception:
            pass

    async def _run_task(self, task_id: str) -> None:
        task = self.tasks.get(task_id)
        if not task:
            return
        self._pause_flags[task_id] = False
        self._cancel_flags[task_id] = False

        try:
            # 1. Inline Data URI
            if is_data_uri(task.url):
                loop = asyncio.get_running_loop()
                res = await loop.run_in_executor(
                    None,
                    save_data_uri_sync,
                    task.url,
                    task.save_dir,
                    None if task.filename in ("download_file", "data_file") else task.filename,
                )
                task.filepath = res["filepath"]
                task.filename = res["filename"]
                task.total_bytes = res["size"]
                task.downloaded_bytes = res["size"]
                task.category = res["category"]
                task.progress = 100.0
                task.status = "completed"
                task.completed_at = time.time()
                task.updated_at = time.time()
                await self._on_task_progress(task)
            # 2. Explicit webpage -> document export (.md / .txt / .html)
            elif task.export_format in ("md", "txt", "html") and "docs.google.com" not in task.url.lower():
                task.status = "downloading"
                await self._on_task_progress(task)
                res = await download_webpage_as_document(
                    url=task.url,
                    save_dir=task.save_dir,
                    export_format=task.export_format,
                    user_agent=self.settings.user_agent,
                    custom_filename=task.filename,
                    referer=task.referer,
                    cookies=task.cookies,
                )
                task.filepath = res["filepath"]
                task.filename = res["filename"]
                task.total_bytes = res["size"]
                task.downloaded_bytes = res["size"]
                task.category = res["category"]
                task.progress = 100.0
                task.status = "completed"
                task.completed_at = time.time()
                task.updated_at = time.time()
                await self._on_task_progress(task)
            else:
                expanded, _ = await expand_short_url(task.url, self.settings.user_agent)
                if expanded != task.url:
                    rewritten, _ = rewrite_direct_url(expanded, export_format=task.export_format)
                    task.url = rewritten
                    if task.download_profile != "raw" and (
                        (self.settings.auto_detect_social and is_social_url(rewritten)) or is_stream_url(rewritten)
                    ):
                        task.task_type = "video"

                effective_ua = self._transient_uas.get(task_id) or self.settings.user_agent
                task_ck_entries = self._transient_cookies.get(task_id)

                if task.task_type == "video":
                    try:
                        await run_video_download(
                            task=task,
                            speed_limit_kbps=self.settings.speed_limit_kbps,
                            should_pause=lambda: self._pause_flags.get(task_id, False),
                            should_cancel=lambda: self._cancel_flags.get(task_id, False),
                            on_progress=self._on_task_progress,
                            user_agent=effective_ua,
                            cookie_entries=task_ck_entries,
                        )
                    except (VideoDownloadPaused, VideoDownloadCanceled):
                        raise
                    except Exception as vid_err:
                        img_fb = await resolve_pinterest_image_fallback(task.url, effective_ua)
                        if img_fb and img_fb.get("url"):
                            task.url = img_fb["url"]
                            task.task_type = "http"
                            task.filename = "download_file"
                            task.segments = []
                            task.downloaded_bytes = 0
                            task.total_bytes = 0
                            task.post_process_note = img_fb.get("note")
                            await run_http_download(
                                task=task,
                                user_agent=effective_ua,
                                speed_limit_kbps=self.settings.speed_limit_kbps,
                                should_pause=lambda: self._pause_flags.get(task_id, False),
                                should_cancel=lambda: self._cancel_flags.get(task_id, False),
                                on_progress=self._on_task_progress,
                            )
                        else:
                            raise vid_err
                else:
                    # For direct HTTP files from Extension, temporarily supply host-matched session cookies if user didn't provide manual cookies
                    had_manual_cookies = bool(task.cookies)
                    if not had_manual_cookies and task_ck_entries:
                        task.cookies = self._cookie_header_from_entries(task.url, task_ck_entries)
                    try:
                        await run_http_download(
                            task=task,
                            user_agent=effective_ua,
                            speed_limit_kbps=self.settings.speed_limit_kbps,
                            should_pause=lambda: self._pause_flags.get(task_id, False),
                            should_cancel=lambda: self._cancel_flags.get(task_id, False),
                            on_progress=self._on_task_progress,
                        )
                    except RedirectToVideoEngine as redir:
                        task.url = redir.target_url
                        task.task_type = "video"
                        task.segments = []
                        task.downloaded_bytes = 0
                        task.total_bytes = 0
                        cleanup_task_temp(task.id)
                        try:
                            await run_video_download(
                                task=task,
                                speed_limit_kbps=self.settings.speed_limit_kbps,
                                should_pause=lambda: self._pause_flags.get(task_id, False),
                                should_cancel=lambda: self._cancel_flags.get(task_id, False),
                                on_progress=self._on_task_progress,
                                user_agent=effective_ua,
                                cookie_entries=task_ck_entries,
                            )
                        except (VideoDownloadPaused, VideoDownloadCanceled):
                            raise
                        except Exception as vid_err:
                            # If webpage had no video (e.g. GitHub repo or regular article), handle cleanly instead of red error!
                            gh_m = re.match(r"^https?://(?:www\.)?github\.com/([^/]+)/([^/?#]+)/?$", task.url, re.I)
                            if gh_m:
                                owner, repo = gh_m.group(1), gh_m.group(2)
                                task.url = f"https://github.com/{owner}/{repo}/archive/HEAD.zip"
                                task.task_type = "http"
                                task.filename = f"{repo}-main.zip"
                                task.segments = []
                                task.downloaded_bytes = 0
                                task.total_bytes = 0
                                task.post_process_note = "Tự động tải mã nguồn GitHub (.zip)"
                                await run_http_download(
                                    task=task,
                                    user_agent=effective_ua,
                                    speed_limit_kbps=self.settings.speed_limit_kbps,
                                    should_pause=lambda: self._pause_flags.get(task_id, False),
                                    should_cancel=lambda: self._cancel_flags.get(task_id, False),
                                    on_progress=self._on_task_progress,
                                )
                            elif any(k in str(vid_err).lower() for k in ("unsupported url", "no video", "unable to extract")):
                                res = await download_webpage_as_document(
                                    url=task.url,
                                    save_dir=task.save_dir,
                                    export_format="md",
                                    user_agent=effective_ua,
                                    custom_filename=None if task.filename in ("download_file", "video_download.mp4") else task.filename,
                                    referer=task.referer,
                                    cookies=task.cookies,
                                )
                                task.task_type = "http"
                                task.filepath = res["filepath"]
                                task.filename = res["filename"]
                                task.total_bytes = res["size"]
                                task.downloaded_bytes = res["size"]
                                task.category = res["category"]
                                task.post_process_note = "Trang web không chứa video — đã tự lưu nội dung thành Markdown (.md)"
                                task.progress = 100.0
                                task.speed = 0.0
                                task.eta = 0
                                task.status = "completed"
                                task.completed_at = time.time()
                                task.updated_at = time.time()
                                await self._on_task_progress(task)
                            else:
                                raise vid_err
                    finally:
                        if not had_manual_cookies:
                            task.cookies = None

            if task.status == "completed":
                await self._run_post_process_if_enabled(task)
                await self._organize_file_if_enabled(task)

        except (DownloadPaused, VideoDownloadPaused):
            task.status = "paused"
            task.speed = 0.0
            task.eta = None
            task.updated_at = time.time()
            await self._on_task_progress(task)
        except (DownloadCanceled, VideoDownloadCanceled):
            task.status = "canceled"
            task.speed = 0.0
            task.eta = None
            task.updated_at = time.time()
            cleanup_task_temp(task.id)
            await self._on_task_progress(task)
        except Exception as exc:
            task.status = "error"
            task.speed = 0.0
            task.eta = None
            task.error = str(exc)
            task.updated_at = time.time()
            await self._on_task_progress(task)
        finally:
            self._running.pop(task_id, None)
            self._pause_flags.pop(task_id, None)
            self._cancel_flags.pop(task_id, None)
            # Keep transient browser cookies/UA when paused or errored so Resume keeps working seamlessly!
            if task.status in ("completed", "canceled"):
                self._transient_cookies.pop(task_id, None)
                self._transient_uas.pop(task_id, None)
            await self._schedule()

    async def _schedule(self) -> None:
        active_count = len(self._running)
        if active_count >= self.settings.max_concurrent_downloads:
            return
        queued = sorted(
            (t for t in self.tasks.values() if t.status == "queued" and t.id not in self._running),
            key=lambda t: t.created_at,
        )
        for task in queued:
            if len(self._running) >= self.settings.max_concurrent_downloads:
                break
            self._running[task.id] = asyncio.create_task(self._run_task(task.id))

    async def pause_task(self, task_id: str) -> Optional[DownloadTask]:
        task = self.tasks.get(task_id)
        if not task:
            return None
        if task_id in self._running:
            self._pause_flags[task_id] = True
            task.status = "paused"
            task.speed = 0.0
            task.eta = None
        elif task.status == "queued":
            task.status = "paused"
        task.updated_at = time.time()
        self.storage.save_task(task)
        self._emit("task_updated", task.model_dump())
        return task

    async def resume_task(self, task_id: str) -> Optional[DownloadTask]:
        task = self.tasks.get(task_id)
        if not task:
            return None
        if task.status in ("paused", "error", "canceled"):
            task.status = "queued"
            task.error = None
            task.updated_at = time.time()
            self.storage.save_task(task)
            self._emit("task_updated", task.model_dump())
            await self._schedule()
        return task

    async def cancel_task(self, task_id: str) -> Optional[DownloadTask]:
        task = self.tasks.get(task_id)
        if not task:
            return None
        if task_id in self._running:
            self._cancel_flags[task_id] = True
        else:
            task.status = "canceled"
            task.speed = 0.0
            task.eta = None
            cleanup_task_temp(task_id)
            self.storage.save_task(task)
            self._emit("task_updated", task.model_dump())
        return task

    async def delete_task(self, task_id: str, delete_file: bool = False) -> bool:
        task = self.tasks.get(task_id)
        if not task:
            return False
        if task_id in self._running:
            self._cancel_flags[task_id] = True
            await asyncio.sleep(0.1)
        cleanup_task_temp(task_id)
        if delete_file and task.filepath and os.path.exists(task.filepath):
            try:
                os.remove(task.filepath)
            except Exception:
                pass
        self.tasks.pop(task_id, None)
        self.storage.delete_task(task_id)
        self._emit("task_deleted", {"id": task_id})
        return True

    async def pause_all(self) -> None:
        for task in list(self.tasks.values()):
            if task.status in ("downloading", "queued"):
                await self.pause_task(task.id)

    async def resume_all(self) -> None:
        for task in list(self.tasks.values()):
            if task.status in ("paused", "error"):
                await self.resume_task(task.id)

    async def clear_completed(self) -> int:
        ids = [t.id for t in self.tasks.values() if t.status in ("completed", "canceled")]
        for tid in ids:
            await self.delete_task(tid, delete_file=False)
        return len(ids)

    async def inspect_task_file(self, task_id: str) -> dict:
        task = self.tasks.get(task_id)
        if not task or not task.filepath or not os.path.exists(task.filepath):
            raise FileNotFoundError("Tệp đã tải không tồn tại trên ổ đĩa.")
        return await inspect_file(task.filepath)

    async def hash_task_file(self, task_id: str) -> dict:
        task = self.tasks.get(task_id)
        if not task or not task.filepath or not os.path.exists(task.filepath):
            raise FileNotFoundError("Tệp không tồn tại.")
        return await compute_hashes(task.filepath)

    async def edit_task_file(self, task_id: str, opts: PostProcessOptions) -> dict:
        task = self.tasks.get(task_id)
        if not task or not task.filepath or not os.path.exists(task.filepath):
            raise FileNotFoundError("Tệp đã tải không tồn tại trên ổ đĩa.")

        result = await apply_edit(task.filepath, opts)
        out_path = result.get("output_path")
        if out_path and os.path.isfile(out_path) and not opts.keep_original:
            task.filepath = out_path
            task.filename = Path(out_path).name
            task.total_bytes = os.path.getsize(out_path)
            task.downloaded_bytes = task.total_bytes
            task.category = detect_category(task.filename)
        task.post_process_note = result.get("summary")
        task.updated_at = time.time()
        self.storage.save_task(task)
        self._emit("task_updated", task.model_dump())
        return result

    async def rename_task_file(self, task_id: str, new_filename: str) -> DownloadTask:
        task = self.tasks.get(task_id)
        if not task or not task.filepath or not os.path.exists(task.filepath):
            raise FileNotFoundError("Tệp không tồn tại.")
        res = await rename_file(task.filepath, new_filename)
        task.filepath = res["output_path"]
        task.filename = res["output_filename"]
        task.category = detect_category(task.filename)
        task.updated_at = time.time()
        self.storage.save_task(task)
        self._emit("task_updated", task.model_dump())
        return task

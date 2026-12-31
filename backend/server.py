from __future__ import annotations

import asyncio
import mimetypes
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional, Set

from fastapi import Body, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from .fast_net import install_fast_network

install_fast_network()

from .cache_cleaner import cleanup_old_software_caches
from .config import APP_NAME, APP_VERSION, BASE_DIR, IS_FROZEN, get_ffmpeg_path
from .hardware_profile import get_hardware_status, set_hardware_mode
from .editor import (
    apply_edit,
    compute_hashes,
    inspect_file,
    read_text_file,
    rename_file,
    save_text_file,
)
from .github_updater import apply_github_update, check_github_update, request_server_restart
from .manager import DownloadManager
from .privacy_guard import INTRUDER_DIR, OWNER_VOICE_WAV_FILE, PrivacyGuardManager
from .home_devices import HomeDevicesManager
from .sticky_notes import StickyNotesManager
from .wifi_autoconnect import WifiAutoConnectorManager
from .sync_manager import SyncManager
from .system_cleaner import SystemCleanerManager
from .translator import (
    HAS_VIENEU_TTS,
    STYLE_LABELS,
    VIENEU_PRESET_VOICES,
    WORLD_LANGUAGES,
    create_dubbed_video,
    detect_device_language,
    extract_and_translate_video_captions,
    load_llm_config,
    save_llm_config,
    smart_chat_translate,
    synthesize_tts_batch,
    synthesize_tts_mp3,
    test_llm_connection,
    transcribe_and_translate_audio_chunk,
    translate_batch,
    translate_text,
    unload_whisper_if_idle,
)
from .models import (
    AddDownloadRequest,
    AnalyzeRequest,
    BatchDownloadRequest,
    LocalEditRequest,
    PostProcessOptions,
    RenameRequest,
    SettingsModel,
    TextSaveRequest,
)
from .test_suite import run_all_tests
from .toolkit import (
    HAS_OPENCV,
    VIETQR_BANKS,
    build_batch_zip,
    compress_image,
    decode_data_url_or_b64,
    decode_qr_from_image,
    generate_batch_qr_zip,
    generate_qr_code,
    list_recent_local_images,
    remove_ai_labels,
    save_output_to_dir,
)
from .url_shortener import (
    UTM_MEDIUM_PRESETS,
    UTM_SOURCE_PRESETS,
    clear_short_history,
    delete_short_history_item,
    export_history_csv,
    list_short_history,
    shorten_batch_seeding,
    shorten_single_url,
)

app = FastAPI(title=APP_NAME, version=APP_VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _no_cache_frontend(request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response

manager = DownloadManager()
sync_mgr = SyncManager()
privacy_guard = PrivacyGuardManager()
system_cleaner = SystemCleanerManager()
sticky_notes = StickyNotesManager()


def _handle_remote_device_download(url: str, source_device: str) -> None:
    if _loop is not None:
        asyncio.run_coroutine_threadsafe(
            manager.add_download(AddDownloadRequest(url=url)),
            _loop,
        )


home_devices = HomeDevicesManager(
    on_remote_download=_handle_remote_device_download,
    get_notes_tasks=lambda: sticky_notes.get_state().get("tasks", []),
)
wifi_autoconnect = WifiAutoConnectorManager()
ws_clients: Set[WebSocket] = set()
_loop: asyncio.AbstractEventLoop | None = None
_watch_task: asyncio.Task | None = None
_ram_task: asyncio.Task | None = None
_pending_prefill: dict | None = None


def _broadcast(message: dict) -> None:
    if not ws_clients or _loop is None:
        return

    async def _send_all() -> None:
        dead: list[WebSocket] = []
        for ws in list(ws_clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            ws_clients.discard(ws)

    asyncio.run_coroutine_threadsafe(_send_all(), _loop)


@app.on_event("startup")
async def _on_startup() -> None:
    global _loop, _watch_task, _ram_task
    _loop = asyncio.get_running_loop()
    manager.subscribe(_broadcast)

    async def _on_files_changed(scopes: list[str], status: dict) -> None:
        _broadcast({"event": "system_updated", "data": {"scopes": scopes, **status}})

    async def _idle_ram_reaper() -> None:
        while True:
            await asyncio.sleep(30.0)
            try:
                unload_whisper_if_idle()
            except Exception:
                pass

    _watch_task = asyncio.create_task(sync_mgr.watch_loop(_on_files_changed, interval_sec=2.0))
    _ram_task = asyncio.create_task(_idle_ram_reaper())
    await privacy_guard.start_monitor()
    await system_cleaner.start_scheduler()
    await sticky_notes.start_monitor()
    await home_devices.start_monitor()
    await wifi_autoconnect.start_monitor()


@app.on_event("shutdown")
async def _on_shutdown() -> None:
    if _watch_task:
        _watch_task.cancel()
    if _ram_task:
        _ram_task.cancel()
    await privacy_guard.stop_monitor()
    await system_cleaner.stop_scheduler()
    await sticky_notes.stop_monitor()
    await home_devices.stop_monitor()
    await wifi_autoconnect.stop_monitor()


@app.get("/api/health")
async def health():
    return {
        "app": APP_NAME,
        "version": APP_VERSION,
        "extension_version": sync_mgr.ext_version,
        "build_id": sync_mgr.build_id,
        "ffmpeg": bool(get_ffmpeg_path()),
        "active_tasks": sum(1 for t in manager.tasks.values() if t.status == "downloading"),
        "total_tasks": len(manager.tasks),
    }


@app.get("/api/sync/status")
async def sync_status(catalog: bool = Query(True)):
    sync_mgr.refresh(repackage_if_needed=True)
    return sync_mgr.status(include_catalog=catalog)


@app.post("/api/sync/rebuild")
async def sync_rebuild():
    sync_mgr.refresh(repackage_if_needed=True, force_repackage=True)
    st = sync_mgr.status(include_catalog=False)
    _broadcast({"event": "system_updated", "data": {"scopes": ["extension", "frontend"], **st}})
    return st


@app.get("/api/updater/check")
async def updater_check():
    try:
        return await check_github_update()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/updater/apply")
async def updater_apply():
    try:
        res = await apply_github_update()
        if res.get("updated"):
            _broadcast(
                {
                    "event": "system_updated",
                    "data": {
                        "scopes": ["backend", "frontend", "extension"],
                        "build_id": res.get("build_id"),
                        "extension_version": res.get("extension_version"),
                    },
                }
            )
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/updater/restart")
async def updater_restart():
    request_server_restart()
    return {"ok": True, "message": "Đã gửi tín hiệu khởi động lại server."}


@app.post("/api/desktop/open")
async def open_desktop_app(payload: dict = Body(default_factory=dict)):
    """Bring HyperDM.exe native Desktop Window to foreground and optionally prefill a URL + Editor."""
    global _pending_prefill
    url = (payload.get("url") or "").strip()
    open_editor = bool(payload.get("open_editor", False))

    # Signal HyperDM.exe Tray Keeper to focus or open the native Desktop Window (no web browser!)
    try:
        (BASE_DIR / ".hyperdm_show").write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass

    if url:
        data = {"url": url, "open_editor": open_editor}
        if ws_clients:
            _broadcast({"event": "open_prefill", "data": data})
        else:
            _pending_prefill = data
    return {"ok": True, "native_desktop": True}


@app.get("/api/downloads")
async def list_downloads():
    return {"tasks": [t.model_dump() for t in manager.list_tasks()]}


@app.get("/api/downloads/{task_id}")
async def get_download(task_id: str):
    task = manager.tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return task.model_dump()


@app.post("/api/analyze")
async def analyze(req: AnalyzeRequest):
    try:
        result = await manager.analyze_url(
            req.url,
            referer=req.referer,
            cookies=req.cookies,
            download_profile=req.download_profile,
            cookie_entries=req.cookie_entries,
            browser_ua=req.browser_ua,
        )
        return result
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/grab-links")
async def grab_links(req: AnalyzeRequest):
    try:
        return await manager.grab_page_links(req.url, referer=req.referer, cookies=req.cookies)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/downloads")
async def add_download(req: AddDownloadRequest):
    try:
        task = await manager.add_download(req)
        return task.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/downloads/batch")
async def add_batch(req: BatchDownloadRequest):
    created = []
    for raw in req.urls:
        url = raw.strip()
        if not url or not (url.startswith("http://") or url.startswith("https://") or url.lower().startswith("data:")):
            continue
        t = await manager.add_download(
            AddDownloadRequest(
                url=url,
                save_dir=req.save_dir,
                connections=req.connections,
                download_profile=req.download_profile,
                organize_by_category=req.organize_by_category,
                cookie_entries=req.cookie_entries,
                browser_ua=req.browser_ua,
                auto_start=True,
            )
        )
        created.append(t.model_dump())
    return {"created": created, "count": len(created)}


@app.post("/api/downloads/{task_id}/pause")
async def pause_download(task_id: str):
    task = await manager.pause_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return task.model_dump()


@app.post("/api/downloads/{task_id}/resume")
async def resume_download(task_id: str):
    task = await manager.resume_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return task.model_dump()


@app.post("/api/downloads/{task_id}/cancel")
async def cancel_download(task_id: str):
    task = await manager.cancel_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return task.model_dump()


@app.delete("/api/downloads/{task_id}")
async def delete_download(task_id: str, delete_file: bool = Query(False)):
    ok = await manager.delete_task(task_id, delete_file=delete_file)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    return {"deleted": True, "id": task_id}


@app.post("/api/downloads/pause-all")
async def pause_all():
    await manager.pause_all()
    return {"ok": True}


@app.post("/api/downloads/resume-all")
async def resume_all():
    await manager.resume_all()
    return {"ok": True}


@app.post("/api/downloads/clear-completed")
async def clear_completed():
    removed = await manager.clear_completed()
    return {"removed": removed}


@app.post("/api/downloads/{task_id}/open")
async def open_file(task_id: str):
    task = manager.tasks.get(task_id)
    if not task or not task.filepath or not os.path.exists(task.filepath):
        raise HTTPException(status_code=404, detail="Tệp không tồn tại.")
    if sys.platform == "win32":
        os.startfile(task.filepath)
    else:
        subprocess.Popen(["xdg-open", task.filepath])
    return {"ok": True}


@app.post("/api/downloads/{task_id}/folder")
async def open_folder(task_id: str):
    task = manager.tasks.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Không tìm thấy tác vụ.")
    if sys.platform == "win32":
        if task.filepath and os.path.exists(task.filepath):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(task.filepath)])
        else:
            os.makedirs(task.save_dir, exist_ok=True)
            os.startfile(task.save_dir)
    else:
        subprocess.Popen(["xdg-open", task.save_dir])
    return {"ok": True}


# --- Task-based Editor endpoints ---
@app.get("/api/downloads/{task_id}/inspect")
async def inspect_download_file(task_id: str):
    try:
        return await manager.inspect_task_file(task_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/downloads/{task_id}/hash")
async def hash_download_file(task_id: str):
    try:
        return await manager.hash_task_file(task_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/downloads/{task_id}/edit")
async def edit_download_file(task_id: str, opts: PostProcessOptions):
    try:
        return await manager.edit_task_file(task_id, opts)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/downloads/{task_id}/rename")
async def rename_download_file(task_id: str, req: RenameRequest):
    try:
        task = await manager.rename_task_file(task_id, req.new_filename)
        return task.model_dump()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Standalone Local File Editor & Live Preview endpoints (edit ANY file/video on disk!) ---
@app.get("/api/files/preview")
async def preview_local_file(path: str = Query(...)):
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp.")
    media_type, _ = mimetypes.guess_type(str(p))
    return FileResponse(str(p), media_type=media_type or "application/octet-stream")


@app.get("/api/files/inspect")
async def inspect_local_file(path: str = Query(...)):
    try:
        return await inspect_file(path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/files/hash")
async def hash_local_file(path: str = Query(...)):
    try:
        return await compute_hashes(path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/files/text")
async def get_local_text(path: str = Query(...)):
    try:
        return await read_text_file(path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/files/text")
async def save_local_text(req: TextSaveRequest):
    try:
        return await save_text_file(req.filepath, req.content, save_as_copy=req.save_as_copy)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/files/edit")
async def edit_local_file(req: LocalEditRequest):
    try:
        return await apply_edit(req.filepath, req.options)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/files/rename")
async def rename_local_file(path: str = Query(...), req: RenameRequest = Body(...)):
    try:
        return await rename_file(path, req.new_filename)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/files/open-folder")
async def open_local_folder(path: str = Query(...)):
    p = Path(path)
    if not p.exists():
        raise HTTPException(status_code=404, detail="Đường dẫn không tồn tại.")
    if sys.platform == "win32":
        if p.is_file():
            subprocess.Popen(["explorer", "/select,", os.path.normpath(str(p))])
        else:
            os.startfile(str(p))
    else:
        subprocess.Popen(["xdg-open", str(p.parent if p.is_file() else p)])
    return {"ok": True}


@app.post("/api/files/browse")
async def browse_local_file():
    """Open native Windows file picker dialog to choose ANY video/audio/image/text/ZIP file to edit."""
    loop = asyncio.get_running_loop()

    def _pick() -> str:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            chosen = filedialog.askopenfilename(
                title="Chọn tệp / video / ảnh / văn bản để chỉnh sửa trong HyperDM",
                initialdir=manager.get_settings().download_dir,
                filetypes=[
                    ("Tất cả tệp hỗ trợ", "*.mp4 *.mkv *.webm *.mov *.avi *.gif *.mp3 *.wav *.m4a *.ogg *.flac *.png *.jpg *.jpeg *.webp *.bmp *.txt *.md *.json *.csv *.srt *.vtt *.html *.xml *.py *.js *.css *.zip"),
                    ("Video", "*.mp4 *.mkv *.webm *.mov *.avi *.gif"),
                    ("Âm thanh", "*.mp3 *.wav *.m4a *.ogg *.flac"),
                    ("Hình ảnh", "*.png *.jpg *.jpeg *.webp *.bmp"),
                    ("Văn bản / Phụ đề / Code", "*.txt *.md *.json *.csv *.srt *.vtt *.html *.xml *.py *.js *.css *.log"),
                    ("Tệp nén ZIP", "*.zip"),
                    ("Mọi tệp", "*.*"),
                ],
            )
            return chosen or ""
        finally:
            root.destroy()

    selected = await loop.run_in_executor(None, _pick)
    return {"filepath": selected}


# --- Image & QR Toolkit Studio Pro API ---
@app.get("/api/toolkit/info")
async def toolkit_info():
    dl_dir = manager.get_settings().download_dir
    return {
        "has_opencv": HAS_OPENCV,
        "vietqr_banks": VIETQR_BANKS,
        "download_dir": dl_dir,
        "recent_images": list_recent_local_images(dl_dir, limit=16),
    }


@app.post("/api/toolkit/load-local")
async def toolkit_load_local(payload: dict = Body(...)):
    """Load an image file from HyperDM download directory into Toolkit as base64 data URL."""
    import base64 as _b64

    fp = Path(str(payload.get("filepath") or ""))
    if not fp.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp ảnh trên máy.")
    mime, _ = mimetypes.guess_type(str(fp))
    mime = mime or "image/png"
    raw = fp.read_bytes()
    return {
        "filename": fp.name,
        "size": len(raw),
        "data_url": f"data:{mime};base64,{_b64.b64encode(raw).decode('ascii')}",
    }


@app.post("/api/toolkit/remove-ai")
async def toolkit_remove_ai(payload: dict = Body(...)):
    """Batch or single AI metadata/C2PA/EXIF/XMP/PNG-prompt stripper (+ compress, corner or freehand brush inpaint)."""
    items = payload.get("items") or []
    if not items:
        raise HTTPException(status_code=400, detail="Chưa có ảnh nào được gửi lên.")
    loop = asyncio.get_running_loop()

    def _run():
        results = []
        for it in items:
            raw = decode_data_url_or_b64(it.get("data_url") or "")
            if not raw:
                continue
            mask_bytes = decode_data_url_or_b64(it.get("mask_data_url") or "") or None
            res = remove_ai_labels(
                data=raw,
                filename=it.get("filename") or "image.png",
                compress_also=bool(payload.get("compress_also", False)),
                output_format=str(payload.get("output_format") or "keep"),
                quality=int(payload.get("quality") or 82),
                max_edge=int(payload.get("max_edge") or 0),
                erase_corner_logo=bool(payload.get("erase_corner_logo", False)),
                corner_pos=str(payload.get("corner_pos") or "bottom-right"),
                corner_size_pct=int(payload.get("corner_size_pct") or 8),
                custom_mask_bytes=mask_bytes,
            )
            results.append(res)
        return results

    try:
        out = await loop.run_in_executor(None, _run)
        return {"results": out, "count": len(out)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/toolkit/qr/generate")
async def toolkit_qr_generate(payload: dict = Body(...)):
    loop = asyncio.get_running_loop()

    def _run():
        logo_bytes = decode_data_url_or_b64(payload.get("logo_data_url") or "") or None
        return generate_qr_code(
            qr_type=str(payload.get("qr_type") or "url"),
            fields=payload.get("fields") or {},
            fg_color=str(payload.get("fg_color") or "#0f172a"),
            fg_color_2=payload.get("fg_color_2"),
            gradient_dir=str(payload.get("gradient_dir") or "none"),
            bg_color=str(payload.get("bg_color") or "#ffffff"),
            transparent_bg=bool(payload.get("transparent_bg", False)),
            dot_style=str(payload.get("dot_style") or "rounded"),
            eye_style=payload.get("eye_style"),
            ecc=str(payload.get("ecc") or "M"),
            margin=int(payload.get("margin") if payload.get("margin") is not None else 2),
            size=int(payload.get("size") or 1024),
            logo_bytes=logo_bytes,
            frame_style=str(payload.get("frame_style") or "none"),
            frame_text=str(payload.get("frame_text") or ""),
            frame_subtext=str(payload.get("frame_subtext") or ""),
            frame_color=str(payload.get("frame_color") or "#0ea5e9"),
        )

    try:
        return await loop.run_in_executor(None, _run)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/toolkit/qr/decode")
async def toolkit_qr_decode(payload: dict = Body(...)):
    raw = decode_data_url_or_b64(payload.get("data_url") or "")
    if not raw:
        raise HTTPException(status_code=400, detail="Chưa có ảnh chứa mã QR.")
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, decode_qr_from_image, raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/toolkit/qr/batch-zip")
async def toolkit_qr_batch_zip(payload: dict = Body(...)):
    lines = payload.get("lines") or []
    if not lines:
        raise HTTPException(status_code=400, detail="Vui lòng nhập ít nhất 1 dòng nội dung.")
    loop = asyncio.get_running_loop()
    try:
        data = await loop.run_in_executor(
            None,
            generate_batch_qr_zip,
            lines,
            payload.get("style") or {},
            str(payload.get("export_format") or "png"),
        )
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="HyperDM-Batch-QR.zip"'},
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/toolkit/compress")
async def toolkit_compress(payload: dict = Body(...)):
    items = payload.get("items") or []
    if not items:
        raise HTTPException(status_code=400, detail="Chưa có ảnh nào để nén.")
    loop = asyncio.get_running_loop()

    def _run():
        results = []
        max_kb_raw = payload.get("max_kb")
        max_kb = int(max_kb_raw) if (max_kb_raw not in (None, "", 0, "0")) else None
        for it in items:
            raw = decode_data_url_or_b64(it.get("data_url") or "")
            if not raw:
                continue
            res = compress_image(
                data=raw,
                filename=it.get("filename") or "image.jpg",
                output_format=str(payload.get("output_format") or "webp"),
                quality=int(payload.get("quality") or 80),
                max_edge=int(payload.get("max_edge") or 0),
                max_kb=max_kb,
                square_mode=str(payload.get("square_mode") or "none"),
                name_prefix=str(payload.get("name_prefix") or ""),
            )
            results.append(res)
        return results

    try:
        out = await loop.run_in_executor(None, _run)
        return {"results": out, "count": len(out)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/toolkit/zip")
async def toolkit_zip(payload: dict = Body(...)):
    items = payload.get("items") or []
    zip_name = str(payload.get("zip_name") or "HyperDM-Images.zip")
    if not items:
        raise HTTPException(status_code=400, detail="Không có tệp nào để nén ZIP.")
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, build_batch_zip, items)
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{zip_name}"'},
    )


@app.post("/api/toolkit/save-zip")
async def toolkit_save_zip(payload: dict = Body(...)):
    """Build batch ZIP and save directly into HyperDM download directory so user always knows exact path."""
    items = payload.get("items") or []
    zip_name = str(payload.get("zip_name") or "HyperDM-Images.zip")
    if not items:
        raise HTTPException(status_code=400, detail="Không có tệp nào để nén ZIP.")
    loop = asyncio.get_running_loop()
    data = await loop.run_in_executor(None, build_batch_zip, items)
    save_dir = manager.get_settings().download_dir
    saved_path = save_output_to_dir(save_dir, zip_name, data)
    return {"ok": True, "filepath": saved_path, "filename": Path(saved_path).name, "save_dir": save_dir, "size": len(data)}


@app.post("/api/toolkit/save")
async def toolkit_save_to_folder(payload: dict = Body(...)):
    """Save 1 or many processed toolkit outputs directly into HyperDM's download directory."""
    items = payload.get("items") or []
    if not items:
        raise HTTPException(status_code=400, detail="Không có tệp nào để lưu.")
    save_dir = manager.get_settings().download_dir
    saved_paths = []
    for it in items:
        raw = decode_data_url_or_b64(it.get("data_url") or "")
        if not raw:
            continue
        p = save_output_to_dir(save_dir, it.get("filename") or "hyperdm_output.png", raw)
        saved_paths.append(p)
    return {"ok": True, "count": len(saved_paths), "paths": saved_paths, "save_dir": save_dir}


@app.post("/api/toolkit/open-folder")
async def toolkit_open_folder(payload: dict = Body(default_factory=dict)):
    target = str(payload.get("filepath") or manager.get_settings().download_dir)
    p = Path(target)
    if sys.platform == "win32":
        if p.is_file():
            subprocess.Popen(["explorer", "/select,", os.path.normpath(str(p))])
        else:
            os.makedirs(str(p), exist_ok=True)
            os.startfile(str(p))
    else:
        subprocess.Popen(["xdg-open", str(p.parent if p.is_file() else p)])
    return {"ok": True}


# --- HyperGuard Privacy Shield & Face-Recognition Anti-Peek API ---
@app.get("/api/guard/status")
async def guard_status():
    return privacy_guard.get_status()


@app.put("/api/guard/config")
async def guard_update_config(payload: dict = Body(...)):
    try:
        return privacy_guard.update_config(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/guard/enroll")
async def guard_enroll():
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, privacy_guard.enroll_owner_face_sync, 20)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/guard/enroll-voice")
async def guard_enroll_voice(payload: dict = Body(default_factory=dict)):
    loop = asyncio.get_running_loop()
    try:
        append = bool(payload.get("append", False))
        audio_b64 = str(payload.get("audio_b64") or "").strip()
        wav_bytes = decode_data_url_or_b64(audio_b64) if audio_b64 else None
        return await loop.run_in_executor(None, privacy_guard.enroll_owner_voice_sync, append, wav_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/guard/clear-voice")
async def guard_clear_voice():
    return privacy_guard.clear_owner_voice()


@app.get("/api/guard/voice-sample")
async def guard_voice_sample():
    if not OWNER_VOICE_WAV_FILE.is_file():
        raise HTTPException(status_code=404, detail="Chưa có bản thu giọng mẫu.")
    return FileResponse(str(OWNER_VOICE_WAV_FILE), media_type="audio/wav")


@app.post("/api/guard/test-voice")
async def guard_test_voice(payload: dict = Body(default_factory=dict)):
    loop = asyncio.get_running_loop()
    try:
        audio_b64 = str(payload.get("audio_b64") or "").strip()
        wav_bytes = decode_data_url_or_b64(audio_b64) if audio_b64 else None
        return await loop.run_in_executor(None, privacy_guard.test_voice_unlock_sync, wav_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Windows Auto-Start Hidden in System Tray API ---
def _get_windows_autostart_info() -> dict:
    if sys.platform != "win32":
        return {"supported": False, "enabled": False, "hidden": True, "command": ""}
    import winreg
    reg_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, "HyperDM")
            val_s = str(val or "")
            return {
                "supported": True,
                "enabled": bool(val_s),
                "hidden": ("--hidden" in val_s or "--minimized" in val_s or "--tray" in val_s),
                "command": val_s,
            }
    except Exception:
        return {"supported": True, "enabled": False, "hidden": True, "command": ""}


def _set_windows_autostart(enabled: bool, hidden: bool = True) -> dict:
    if sys.platform != "win32":
        return {"supported": False, "enabled": False, "hidden": hidden, "command": ""}
    import winreg
    reg_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    exe_allinone = BASE_DIR / "HyperDM_App" / "HyperDM.exe"
    exe_legacy = BASE_DIR / "HyperDM.exe"
    tray_script = BASE_DIR / "hyperdm_tray.py"
    flag = " --hidden" if hidden else ""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            if getattr(sys, "frozen", False):
                cmd = f'"{Path(sys.executable).resolve()}"{flag}'
            elif exe_allinone.is_file():
                cmd = f'"{exe_allinone}"{flag}'
            elif exe_legacy.is_file():
                cmd = f'"{exe_legacy}"{flag}'
            else:
                pyw = Path(sys.executable).with_name("pythonw.exe")
                py_bin = str(pyw) if pyw.is_file() else sys.executable
                cmd = f'"{py_bin}" "{tray_script}"{flag}'
            winreg.SetValueEx(key, "HyperDM", 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, "HyperDM")
            except FileNotFoundError:
                pass
    return _get_windows_autostart_info()


@app.get("/api/system/autostart")
async def get_system_autostart():
    return _get_windows_autostart_info()


@app.post("/api/system/autostart")
async def set_system_autostart(payload: dict = Body(...)):
    try:
        enabled = bool(payload.get("enabled", True))
        hidden = bool(payload.get("hidden", True))
        return _set_windows_autostart(enabled=enabled, hidden=hidden)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/system/clean-cache")
async def clean_system_software_cache():
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: cleanup_old_software_caches(force=True))


@app.get("/api/system/runtime")
async def get_system_runtime():
    return {
        "app": APP_NAME,
        "version": APP_VERSION,
        "standalone_all_in_one": IS_FROZEN,
        "base_dir": str(BASE_DIR),
        "ffmpeg": bool(get_ffmpeg_path()),
        "hardware": get_hardware_status(),
    }


@app.get("/api/system/hardware")
async def api_get_hardware():
    return get_hardware_status()


@app.post("/api/system/hardware")
async def api_set_hardware(payload: dict = Body(...)):
    try:
        return set_hardware_mode(str(payload.get("mode") or "auto"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- HyperNote: Desktop Sticky Notes + Unlimited Task Reports + Work/Break Bell + PC Auto-Check ---
@app.get("/api/notes/state")
async def notes_get_state():
    return sticky_notes.get_state()


@app.put("/api/notes/config")
async def notes_update_config(payload: dict = Body(...)):
    try:
        return sticky_notes.update_config(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/notes/tasks")
async def notes_create_task(payload: dict = Body(...)):
    try:
        return sticky_notes.create_task(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/notes/tasks/{task_id}")
async def notes_update_task(task_id: str, payload: dict = Body(...)):
    try:
        return sticky_notes.update_task(task_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/notes/tasks/{task_id}")
async def notes_delete_task(task_id: str):
    try:
        return sticky_notes.delete_task(task_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/notes/tasks/{task_id}/reports")
async def notes_add_report(task_id: str, payload: dict = Body(...)):
    try:
        pct = payload.get("progress_pct")
        return sticky_notes.add_report(
            task_id=task_id,
            content=str(payload.get("content") or ""),
            progress_pct=int(pct) if pct is not None and str(pct) != "" else None,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/notes/tasks/{task_id}/reports/{report_id}")
async def notes_delete_report(task_id: str, report_id: str):
    try:
        return sticky_notes.delete_report(task_id, report_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/notes/tasks/{task_id}/check-now")
async def notes_check_task_pc(task_id: str):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, sticky_notes.check_task_on_pc_sync, task_id, 0.0, None)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/notes/timer")
async def notes_control_timer(payload: dict = Body(...)):
    try:
        return sticky_notes.control_timer(
            action=str(payload.get("action") or ""),
            task_id=str(payload.get("task_id") or ""),
            sound_id=str(payload.get("sound_id") or ""),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/notes/sounds")
async def notes_list_sounds():
    return sticky_notes.list_sounds()


@app.post("/api/notes/sounds/upload")
async def notes_upload_sound(payload: dict = Body(...)):
    import base64 as _b64
    loop = asyncio.get_running_loop()
    try:
        filename = str(payload.get("filename") or "custom_sound.wav")
        label = str(payload.get("name") or "")
        activate = bool(payload.get("activate", True))
        raw_b64 = str(payload.get("data_url") or payload.get("base64_data") or "")
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        raw_bytes = _b64.b64decode(raw_b64)
        return await loop.run_in_executor(
            None,
            lambda: sticky_notes.add_custom_sound_bytes(filename, raw_bytes, label=label, activate=activate),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/notes/sounds/import-local")
async def notes_import_local_sound(payload: dict = Body(...)):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            lambda: sticky_notes.import_custom_sound_file(
                str(payload.get("path") or ""),
                label=str(payload.get("name") or ""),
                activate=bool(payload.get("activate", True)),
            ),
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/notes/sounds/{sound_id}")
async def notes_delete_sound(sound_id: str):
    try:
        return sticky_notes.delete_custom_sound(sound_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/notes/widget/toggle")
async def notes_toggle_widget(payload: dict = Body(default_factory=dict)):
    try:
        show = payload.get("show") if "show" in payload else None
        return sticky_notes.toggle_desktop_widget(show=show)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/notes/export-report")
async def notes_export_report(fmt: str = Query(default="md")):
    content, media, filename = sticky_notes.export_report(fmt=fmt)
    return Response(
        content=content.encode("utf-8"),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- HyperNet: Home Connected Devices Manager & Two-Way Access Permission Hub ---
@app.get("/api/devices/state")
async def devices_get_state():
    return home_devices.get_state()


@app.post("/api/devices/scan")
async def devices_scan(payload: dict = Body(default_factory=dict)):
    quick = bool(payload.get("quick", False))
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, home_devices.scan_all_sync, quick)


@app.put("/api/devices/config")
async def devices_update_config(payload: dict = Body(...)):
    try:
        return home_devices.update_config(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/devices/{device_id}")
async def devices_update_one(device_id: str, payload: dict = Body(...)):
    try:
        return home_devices.update_device(device_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/devices/{device_id}")
async def devices_delete_one(device_id: str):
    try:
        return home_devices.delete_device(device_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/devices/{device_id}/ping")
async def devices_ping_one(device_id: str):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, home_devices.ping_device_sync, device_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/devices/{device_id}/wake")
async def devices_wake_one(device_id: str):
    try:
        return home_devices.wake_device(device_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/devices/hub/toggle")
async def devices_hub_toggle(payload: dict = Body(default_factory=dict)):
    try:
        want = payload.get("enable")
        if want is None:
            want = not home_devices.is_hub_running()
        return home_devices.start_pairing_hub() if bool(want) else home_devices.stop_pairing_hub()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/devices/hub/rotate-pin")
async def devices_hub_rotate_pin():
    return home_devices.rotate_pin()


@app.get("/api/devices/hub/qr")
async def devices_hub_qr():
    url = home_devices.get_pairing_url()
    loop = asyncio.get_running_loop()
    try:
        qr = await loop.run_in_executor(
            None,
            lambda: generate_qr_code(qr_type="url", fields={"url": url}, size=320, fg_color="#0f172a", bg_color="#ffffff"),
        )
        return {"ok": True, "url": url, "pin": home_devices.pairing_pin, "data_url": qr.get("png_data_url", "")}
    except Exception as exc:
        return {"ok": False, "url": url, "pin": home_devices.pairing_pin, "detail": str(exc)}


@app.post("/api/devices/events/clear")
async def devices_clear_events():
    return home_devices.clear_events()


# --- HyperWiFi: Smart Legitimate Wi-Fi Auto-Connector & Stability Monitor ---
@app.get("/api/wifi/state")
async def wifi_get_state():
    return wifi_autoconnect.get_state()


@app.post("/api/wifi/scan")
async def wifi_scan(payload: dict = Body(default_factory=dict)):
    check_inet = bool(payload.get("check_internet", True))
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, wifi_autoconnect.scan_sync, check_inet)


@app.post("/api/wifi/auto-cycle")
async def wifi_auto_cycle(payload: dict = Body(default_factory=dict)):
    dry_run = bool(payload.get("dry_run", False))
    force_best = bool(payload.get("force_best", False))
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, wifi_autoconnect.run_auto_cycle_sync, dry_run, force_best)


@app.post("/api/wifi/connect")
async def wifi_connect(payload: dict = Body(...)):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            wifi_autoconnect.connect_ssid_sync,
            str(payload.get("ssid") or ""),
            str(payload.get("password") or ""),
            bool(payload.get("dry_run", False)),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/wifi/disconnect")
async def wifi_disconnect(payload: dict = Body(default_factory=dict)):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, wifi_autoconnect.disconnect_sync, bool(payload.get("flush_dns", True)))


@app.post("/api/wifi/forget")
async def wifi_forget(payload: dict = Body(...)):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, wifi_autoconnect.forget_profile_sync, str(payload.get("ssid") or ""))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/wifi/list-toggle")
async def wifi_list_toggle(payload: dict = Body(...)):
    try:
        return wifi_autoconnect.toggle_list_item(str(payload.get("list") or ""), str(payload.get("ssid") or ""))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.put("/api/wifi/config")
async def wifi_update_config(payload: dict = Body(...)):
    try:
        return wifi_autoconnect.update_config(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/wifi/logs/clear")
async def wifi_clear_logs():
    return wifi_autoconnect.clear_logs()


# --- HyperDM URL Shortener Pro API (UTM + Custom Alias + Seeding Batch + QR + CSV) ---
@app.get("/api/shortener/history")
async def shortener_history():
    return {
        "ok": True,
        "items": list_short_history(),
        "utm_sources": UTM_SOURCE_PRESETS,
        "utm_mediums": UTM_MEDIUM_PRESETS,
    }


@app.post("/api/shortener/shorten")
async def shortener_shorten(payload: dict = Body(...)):
    try:
        return await shorten_single_url(
            url=str(payload.get("url") or ""),
            custom_alias=str(payload.get("custom_alias") or ""),
            provider=str(payload.get("provider") or "auto"),
            utm_source=str(payload.get("utm_source") or ""),
            utm_medium=str(payload.get("utm_medium") or ""),
            utm_campaign=str(payload.get("utm_campaign") or ""),
            utm_content=str(payload.get("utm_content") or ""),
            utm_term=str(payload.get("utm_term") or ""),
            include_qr=bool(payload.get("include_qr", True)),
            save_history=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/shortener/batch")
async def shortener_batch(payload: dict = Body(...)):
    try:
        return await shorten_batch_seeding(
            url=str(payload.get("url") or ""),
            lines=list(payload.get("lines") or []),
            provider=str(payload.get("provider") or "auto"),
            utm_source=str(payload.get("utm_source") or ""),
            utm_medium=str(payload.get("utm_medium") or ""),
            utm_campaign=str(payload.get("utm_campaign") or ""),
            utm_term=str(payload.get("utm_term") or ""),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/shortener/history/{item_id}")
async def shortener_delete_item(item_id: str):
    return {"ok": True, "items": delete_short_history_item(item_id)}


@app.post("/api/shortener/clear")
async def shortener_clear():
    return {"ok": True, "items": clear_short_history()}


@app.get("/api/shortener/export-csv")
async def shortener_export_csv():
    data = export_history_csv().encode("utf-8")
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="HyperDM-ShortLinks.csv"'},
    )


# --- HyperClean: System & All-App Junk Cleaner + Scheduled/Auto/Selective + Date/Time Data Recovery ---
@app.get("/api/cleaner/status")
async def cleaner_status():
    return system_cleaner.get_status()


@app.put("/api/cleaner/config")
async def cleaner_update_config(payload: dict = Body(...)):
    try:
        return system_cleaner.update_config(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/scan")
async def cleaner_scan(payload: dict = Body(default_factory=dict)):
    loop = asyncio.get_running_loop()
    try:
        drives = payload.get("drives") or None
        include_large = bool(payload.get("include_large_files", True))
        large_mb = int(payload.get("large_min_mb") or 120)
        return await loop.run_in_executor(None, system_cleaner.scan_system_sync, drives, include_large, large_mb)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/clean")
async def cleaner_clean(payload: dict = Body(...)):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            system_cleaner.clean_items_sync,
            str(payload.get("mode") or "selective"),
            payload.get("category_ids") or None,
            payload.get("app_names") or None,
            payload.get("item_ids") or None,
            bool(payload.get("safe_only", False)),
            payload.get("use_vault"),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/cleaner/recovery")
async def cleaner_recovery_search(
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    drive: Optional[str] = Query(default=None),
    source: str = Query(default="all"),
    q: str = Query(default=""),
):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            system_cleaner.search_recoverable_items,
            date_from,
            date_to,
            drive,
            source,
            q,
            False,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/restore")
async def cleaner_restore(payload: dict = Body(...)):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            system_cleaner.restore_items_sync,
            payload.get("item_ids") or None,
            str(payload.get("session_id") or "").strip() or None,
            str(payload.get("target_dir") or "").strip() or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/purge-vault")
async def cleaner_purge_vault(payload: dict = Body(default_factory=dict)):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, system_cleaner.purge_vault_sync, payload.get("item_ids") or None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/deep-apps-scan")
async def cleaner_deep_apps_scan():
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, system_cleaner.deep_scan_apps_sync)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/deep-apps-clean")
async def cleaner_deep_apps_clean(payload: dict = Body(...)):
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(
            None,
            system_cleaner.clean_deep_app_sync,
            str(payload.get("mode") or "selective"),
            str(payload.get("app_id") or "").strip() or None,
            payload.get("buckets") or None,
            payload.get("item_ids") or None,
            int(payload.get("min_age_days") or 0),
            payload.get("use_vault"),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/run-app-rules")
async def cleaner_run_app_rules(payload: dict = Body(default_factory=dict)):
    loop = asyncio.get_running_loop()
    try:
        trigger = str(payload.get("trigger") or "scheduled")
        return await loop.run_in_executor(None, system_cleaner.run_app_rules_sync, trigger)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/cleaner/open-path")
async def cleaner_open_path(payload: dict = Body(...)):
    """Open file's containing folder in Windows Explorer (highlighting exact file) OR open the file directly to inspect!"""
    raw = str(payload.get("path") or "").strip()
    mode = str(payload.get("mode") or "select")  # select | folder | open
    if not raw:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn tệp/thư mục.")
    p = Path(raw)
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"Không tìm thấy đường dẫn trên ổ đĩa: {raw}")
    if sys.platform == "win32":
        norm = os.path.normpath(str(p))
        if mode == "open" and p.is_file():
            os.startfile(norm)
        elif mode == "folder":
            target_dir = norm if p.is_dir() else os.path.normpath(str(p.parent))
            os.startfile(target_dir)
        else:
            if p.is_file():
                subprocess.Popen(["explorer", "/select,", norm])
            else:
                os.startfile(norm)
    else:
        subprocess.Popen(["xdg-open", str(p if mode == "open" or p.is_dir() else p.parent)])
    return {"ok": True, "path": str(p), "mode": mode}


@app.post("/api/cleaner/inspect-file")
async def cleaner_inspect_file(payload: dict = Body(...)):
    raw = str(payload.get("path") or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Thiếu đường dẫn tệp.")
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, system_cleaner.inspect_file_for_review_sync, raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/cleaner/stream-preview")
async def cleaner_stream_preview(path: str = Query(...)):
    p = Path((path or "").strip())
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Tệp không tồn tại.")
    mime, _ = mimetypes.guess_type(str(p))
    return FileResponse(str(p), media_type=mime or "application/octet-stream")


@app.post("/api/guard/clear-owner")
async def guard_clear_owner():
    return privacy_guard.clear_owner_face()


@app.post("/api/guard/test-camera")
async def guard_test_camera():
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(None, privacy_guard.test_camera_check_sync)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/guard/lock-now")
async def guard_lock_now():
    return privacy_guard.lock_screen(reason="manual")


@app.post("/api/guard/unlock")
async def guard_unlock():
    return privacy_guard.unlock_screen(reason="api")


@app.post("/api/guard/clear-events")
async def guard_clear_events():
    return privacy_guard.clear_events()


@app.post("/api/guard/media-heartbeat")
async def guard_media_heartbeat(payload: dict = Body(default_factory=dict)):
    privacy_guard.record_media_heartbeat(source=str(payload.get("source") or "browser"))
    return {"ok": True}


@app.get("/api/guard/snapshot/{filename}")
async def guard_snapshot(filename: str):
    safe = Path(filename).name
    fp = INTRUDER_DIR / safe
    if not fp.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh cảnh báo.")
    return FileResponse(str(fp), media_type="image/jpeg")


# --- HyperTranslate Global API (100+ Languages, Neural TTS, Device Language, Audio ASR, Bilingual Chat, Video Dubbing) ---
@app.get("/api/translate/languages")
async def translate_languages():
    return {
        "languages": WORLD_LANGUAGES,
        "device": detect_device_language(),
        "styles": STYLE_LABELS,
        "vieneu_available": HAS_VIENEU_TTS,
        "vieneu_voices": VIENEU_PRESET_VOICES if HAS_VIENEU_TTS else [],
        "llm_enabled": bool(load_llm_config().get("enabled")),
    }


@app.get("/api/translate/llm-config")
async def translate_llm_config_get():
    cfg = load_llm_config()
    # Mask key slightly for safe display while preserving editability
    return {"ok": True, "config": cfg, "styles": STYLE_LABELS}


@app.put("/api/translate/llm-config")
async def translate_llm_config_put(payload: dict = Body(...)):
    cfg = save_llm_config(payload)
    return {"ok": True, "config": cfg}


@app.post("/api/translate/llm-test")
async def translate_llm_test_api(payload: dict = Body(default_factory=dict)):
    return await test_llm_connection(payload or None)


@app.get("/api/translate/device-info")
async def translate_device_info(request: Request, locale: Optional[str] = Query(default=None)):
    bl = locale or request.headers.get("accept-language")
    return detect_device_language(browser_locale=bl)


@app.post("/api/translate/asr-chunk")
async def translate_asr_chunk_api(request: Request, payload: dict = Body(...)):
    try:
        raw_b64 = str(payload.get("audio_b64") or "").strip()
        if not raw_b64:
            raise ValueError("Thiếu dữ liệu âm thanh video.")
        audio_bytes = decode_data_url_or_b64(raw_b64)
        bl = str(payload.get("browser_locale") or request.headers.get("accept-language") or "")
        return await transcribe_and_translate_audio_chunk(
            audio_bytes=audio_bytes,
            target_lang=str(payload.get("target_lang") or "device"),
            gender=str(payload.get("gender") or "female"),
            include_tts=bool(payload.get("include_tts", True)),
            browser_locale=bl or None,
            previous_text=str(payload.get("previous_text") or "").strip() or None,
            region=str(payload.get("region") or "bac"),
            auto_match_gender=bool(payload.get("auto_match_gender", True)),
            mute_during_music=bool(payload.get("mute_during_music", True)),
            prev_gender=str(payload.get("prev_gender") or "").strip() or None,
            style=str(payload.get("style") or "auto"),
            title=str(payload.get("title") or "").strip(),
            locked_lang=str(payload.get("locked_lang") or "").strip() or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/translate/text")
async def translate_text_api(request: Request, payload: dict = Body(...)):
    try:
        bl = str(payload.get("browser_locale") or request.headers.get("accept-language") or "")
        return await translate_text(
            text=str(payload.get("text") or ""),
            target_lang=str(payload.get("target_lang") or "device"),
            source_lang=str(payload.get("source_lang") or "auto"),
            browser_locale=bl or None,
            style=str(payload.get("style") or "auto"),
            title=str(payload.get("title") or "").strip(),
            locked_lang=str(payload.get("locked_lang") or "").strip() or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/translate/batch")
async def translate_batch_api(payload: dict = Body(...)):
    try:
        return await translate_batch(
            texts=list(payload.get("texts") or []),
            target_lang=str(payload.get("target_lang") or "device"),
            source_lang=str(payload.get("source_lang") or "auto"),
            style=str(payload.get("style") or "auto"),
            title=str(payload.get("title") or "").strip(),
            prev_lines=list(payload.get("prev_lines") or []) or None,
            audio_contexts=list(payload.get("audio_contexts") or []) or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/translate/chat")
async def translate_chat_api(payload: dict = Body(...)):
    try:
        return await smart_chat_translate(
            my_text=str(payload.get("my_text") or ""),
            peer_messages=list(payload.get("peer_messages") or []),
            my_lang=str(payload.get("my_lang") or "vi"),
            override_target=str(payload.get("override_target") or "auto"),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/translate/tts")
async def translate_tts_api(payload: dict = Body(...)):
    try:
        res = await synthesize_tts_mp3(
            text=str(payload.get("text") or ""),
            lang=str(payload.get("lang") or "device"),
            gender=str(payload.get("gender") or "female"),
            rate=str(payload.get("rate") or "+12%"),
            engine=str(payload.get("engine") or "auto"),
            voice_name=str(payload.get("voice_name") or "").strip() or None,
        )
        return {
            "voice": res["voice"],
            "lang": res["lang"],
            "size": res["size"],
            "duration_ms": res.get("duration_ms", 0),
            "word_timings": res.get("word_timings") or [],
            "mime": res["mime"],
            "audio_data_url": res["audio_data_url"],
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/translate/tts-batch")
async def translate_tts_batch_api(payload: dict = Body(...)):
    try:
        return await synthesize_tts_batch(
            texts=list(payload.get("texts") or []),
            lang=str(payload.get("lang") or "device"),
            gender=str(payload.get("gender") or "female"),
            rate=str(payload.get("rate") or "+12%"),
            engine=str(payload.get("engine") or "auto"),
            voice_name=str(payload.get("voice_name") or "").strip() or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/translate/video-captions")
async def translate_video_captions_api(request: Request, payload: dict = Body(...)):
    try:
        bl = str(payload.get("browser_locale") or request.headers.get("accept-language") or "")
        return await extract_and_translate_video_captions(
            url=str(payload.get("url") or "").strip(),
            target_lang=str(payload.get("target_lang") or "device"),
            stream_url=str(payload.get("stream_url") or "").strip() or None,
            max_asr_seconds=int(payload.get("max_asr_seconds") or 180),
            browser_locale=bl or None,
            region=str(payload.get("region") or "bac"),
            style=str(payload.get("style") or "auto"),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/translate/dub-video")
async def translate_dub_video_api(request: Request, payload: dict = Body(...)):
    try:
        bl = str(payload.get("browser_locale") or request.headers.get("accept-language") or "")
        tgt = str(payload.get("target_lang") or "device")
        if tgt.lower() in ("device", "auto", ""):
            tgt = detect_device_language(browser_locale=bl or None)["device_lang"]
        return await create_dubbed_video(
            url=str(payload.get("url") or "").strip(),
            save_dir=manager.get_settings().download_dir,
            target_lang=tgt,
            gender=str(payload.get("gender") or "female"),
            max_cues=int(payload.get("max_cues") or 45),
            preserve_bgm=bool(payload.get("preserve_bgm", True)),
            clone_video_voice=bool(payload.get("clone_video_voice", False)),
            style=str(payload.get("style") or "auto"),
            region=str(payload.get("region") or "bac"),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# --- Automated Format & Feature Test Runner ---
@app.post("/api/tests/run")
async def run_tests_endpoint(selected: Optional[list[str]] = Body(default=None, embed=True)):
    try:
        return await run_all_tests(selected=selected)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# --- Browser Extension helpers (dynamically synced from SyncManager) ---
@app.get("/api/extension/info")
async def extension_info():
    sync_mgr.refresh(repackage_if_needed=True)
    st = sync_mgr.status(include_catalog=False)
    return {
        "extension_dir": st["extension_dir"],
        "exists": st["extension_exists"],
        "extension_version": st["extension_version"],
        "ext_hash": st["ext_hash"],
        "zip_path": st["zip_path"],
    }


@app.post("/api/extension/open-folder")
async def open_extension_folder():
    ext_dir = BASE_DIR / "browser_extension"
    if not ext_dir.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy thư mục browser_extension.")
    if sys.platform == "win32":
        os.startfile(str(ext_dir))
    else:
        subprocess.Popen(["xdg-open", str(ext_dir)])
    return {"ok": True, "path": str(ext_dir)}


@app.get("/api/settings")
async def get_settings():
    return manager.get_settings().model_dump()


@app.put("/api/settings")
async def put_settings(settings: SettingsModel):
    updated = manager.update_settings(settings)
    return updated.model_dump()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    global _pending_prefill
    await ws.accept()
    ws_clients.add(ws)
    try:
        prefill = _pending_prefill
        _pending_prefill = None
        await ws.send_json(
            {
                "event": "snapshot",
                "data": {
                    "tasks": [t.model_dump() for t in manager.list_tasks()],
                    "settings": manager.get_settings().model_dump(),
                    "sync": sync_mgr.status(include_catalog=False),
                    "pending_prefill": prefill,
                },
            }
        )
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        ws_clients.discard(ws)
    except Exception:
        ws_clients.discard(ws)


FRONTEND_DIR = BASE_DIR / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
async def serve_index():
    index = FRONTEND_DIR / "index.html"
    if not index.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(str(index))

from __future__ import annotations

import asyncio
import io
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Optional

import aiohttp

from .cache_cleaner import cleanup_old_software_caches
from .config import APP_VERSION, BASE_DIR, DATA_DIR, IS_FROZEN, LIVE_UPDATE_DIR
from .sync_manager import SyncManager

GITHUB_REPO = "longcode2007/HyperDM"
GITHUB_BRANCH = "main"
GITHUB_REPO_URL = f"https://github.com/{GITHUB_REPO}"
GITHUB_API_COMMIT = f"https://api.github.com/repos/{GITHUB_REPO}/commits/{GITHUB_BRANCH}"
GITHUB_API_RELEASE = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_ZIP_URL = f"https://github.com/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"

COMMIT_MARKER = DATA_DIR / ".hyperdm_commit"
RESTART_SIGNAL = DATA_DIR / ".hyperdm_restart"
LEGACY_RESTART_SIGNAL = BASE_DIR / ".hyperdm_restart"

SYNCABLE_PREFIXES = (
    "backend/",
    "frontend/",
    "browser_extension/",
    "docs/",
    ".github/",
)
SYNCABLE_FILES = {
    "launch_desktop.py",
    "desktop_window.py",
    "guard_overlay.py",
    "note_widget.py",
    "launch.bat",
    "auto_publish.py",
    "auto_publish.bat",
    "hyperdm_tray.py",
    "build_exe.py",
    "build_exe.bat",
    "requirements.txt",
    "Dockerfile",
    "render.yaml",
    "README.md",
    ".gitignore",
}


def _run_git(args: list[str], timeout: int = 30) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def get_local_commit() -> dict:
    if (BASE_DIR / ".git").exists():
        code, out, _ = _run_git(["log", "-1", "--format=%H|%h|%s|%ci"])
        if code == 0 and "|" in out:
            parts = out.split("|", 3)
            return {
                "sha": parts[0],
                "short_sha": parts[1],
                "message": parts[2],
                "date": parts[3] if len(parts) > 3 else "",
                "git_enabled": True,
            }
    if COMMIT_MARKER.exists():
        sha = COMMIT_MARKER.read_text(encoding="utf-8").strip()
        return {
            "sha": sha,
            "short_sha": sha[:7],
            "message": "Đã cập nhật từ GitHub ZIP",
            "date": "",
            "git_enabled": False,
        }
    return {
        "sha": "",
        "short_sha": "local",
        "message": "",
        "date": "",
        "git_enabled": False,
    }


def request_server_restart() -> None:
    """Signal HyperDM.exe / launch_desktop.py supervisor to hot-restart with fresh updated code."""
    stamp = str(time.time())
    for fp in (RESTART_SIGNAL, LEGACY_RESTART_SIGNAL):
        try:
            fp.write_text(stamp, encoding="utf-8")
        except Exception:
            pass


async def check_github_update() -> dict:
    local = get_local_commit()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"HyperDM/{APP_VERSION}",
    }
    timeout = aiohttp.ClientTimeout(total=15, connect=8)
    connector = aiohttp.TCPConnector(ssl=False)

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
        async with session.get(GITHUB_API_COMMIT) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Không kiểm tra được GitHub (HTTP {resp.status}).")
            data = await resp.json()

    remote_sha = data.get("sha") or ""
    commit_obj = data.get("commit") or {}
    remote_msg = (commit_obj.get("message") or "").splitlines()[0]
    remote_date = ((commit_obj.get("committer") or {}).get("date") or "")

    has_update = bool(remote_sha and local["sha"] and remote_sha != local["sha"])
    if remote_sha and not local["sha"]:
        has_update = True

    return {
        "repo": GITHUB_REPO,
        "repo_url": GITHUB_REPO_URL,
        "branch": GITHUB_BRANCH,
        "app_version": APP_VERSION,
        "has_update": has_update,
        "local_sha": local["sha"],
        "local_short": local["short_sha"],
        "local_message": local["message"],
        "remote_sha": remote_sha,
        "remote_short": remote_sha[:7] if remote_sha else "",
        "remote_message": remote_msg,
        "remote_date": remote_date,
        "git_enabled": local["git_enabled"],
    }


async def _apply_via_zip(remote_sha: str) -> str:
    headers = {"User-Agent": f"HyperDM/{APP_VERSION}"}
    timeout = aiohttp.ClientTimeout(total=60, connect=15)
    connector = aiohttp.TCPConnector(ssl=False)

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
        async with session.get(GITHUB_ZIP_URL, allow_redirects=True) as resp:
            if resp.status >= 400:
                raise RuntimeError(f"Không tải được gói cập nhật GitHub (HTTP {resp.status}).")
            zip_bytes = await resp.read()

    # In standalone All-in-One EXE running outside a git repo, extract live updates into writable ~/.hyperdm/live_update
    import sys as _sys
    in_meipass = bool(IS_FROZEN and hasattr(_sys, "_MEIPASS") and str(BASE_DIR).startswith(str(_sys._MEIPASS)))
    dest_root = LIVE_UPDATE_DIR if (IS_FROZEN and (in_meipass or not (BASE_DIR / ".git").exists())) else BASE_DIR
    dest_root.mkdir(parents=True, exist_ok=True)

    def _extract() -> int:
        updated = 0
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                parts = member.filename.split("/", 1)
                if len(parts) < 2:
                    continue
                rel = parts[1]
                allowed = rel in SYNCABLE_FILES or any(rel.startswith(p) for p in SYNCABLE_PREFIXES)
                if not allowed:
                    continue
                target = (dest_root / rel).resolve()
                if not str(target).startswith(str(dest_root.resolve())):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src_f, open(target, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)
                updated += 1
        if remote_sha:
            COMMIT_MARKER.write_text(remote_sha, encoding="utf-8")
        return updated

    loop = asyncio.get_running_loop()
    count = await loop.run_in_executor(None, _extract)
    return f"Đã cập nhật {count} tệp mã nguồn từ GitHub ZIP ({remote_sha[:7]})"


async def apply_github_update() -> dict:
    info = await check_github_update()
    loop = asyncio.get_running_loop()
    method = "git"
    summary = ""

    if not info["has_update"]:
        return {
            "updated": False,
            "method": "none",
            "summary": f"Bạn đang dùng phiên bản mới nhất trên GitHub ({info['local_short']}).",
            **info,
        }

    if (BASE_DIR / ".git").exists():
        def _git_update() -> tuple[bool, str]:
            code, _, err = _run_git(["fetch", "origin", GITHUB_BRANCH], timeout=40)
            if code != 0:
                return False, err
            # Attempt fast-forward pull first; if diverged/dirty, reset cleanly to origin/main keeping untracked user downloads safe!
            code, out, err = _run_git(["pull", "--ff-only", "origin", GITHUB_BRANCH], timeout=40)
            if code == 0:
                return True, out or "Đã đồng bộ git pull --ff-only thành công"
            code2, _, err2 = _run_git(["reset", "--hard", f"origin/{GITHUB_BRANCH}"], timeout=25)
            if code2 == 0:
                return True, f"Đã đồng bộ về bản mới nhất origin/{GITHUB_BRANCH}"
            return False, err or err2

        ok, msg = await loop.run_in_executor(None, _git_update)
        if ok:
            summary = msg
        else:
            method = "zip_fallback"
            summary = await _apply_via_zip(info["remote_sha"])
    else:
        method = "zip"
        summary = await _apply_via_zip(info["remote_sha"])

    # Automatically purge old software caches after every update!
    cache_res = await loop.run_in_executor(None, lambda: cleanup_old_software_caches(force=True))

    # Sync & repackage browser extension automatically after update
    sm = SyncManager()
    sm.refresh(repackage_if_needed=True, force_repackage=True)
    request_server_restart()

    new_local = get_local_commit()
    freed_note = f" • Đã tự dọn {cache_res['freed_mb']} MB cache đệm cũ" if cache_res.get("freed_bytes", 0) > 0 else " • Đã kiểm tra sạch cache đệm cũ"
    return {
        "updated": True,
        "method": method,
        "summary": summary + freed_note,
        "new_sha": new_local["short_sha"],
        "extension_version": sm.ext_version,
        "build_id": sm.build_id,
        "cache_cleaned": cache_res,
        "restart_scheduled": True,
    }

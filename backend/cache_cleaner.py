"""
HyperDM Automatic Software Cache Cleaner.
Runs automatically:
- Before & after every HyperDM.exe build (`build_exe.py`)
- On app startup whenever a newer build/version is detected (`hyperdm_tray.py`)
- Immediately after every online GitHub update (`backend/github_updater.py`)
- On-demand via Tray menu or POST /api/system/clean-cache

SAFETY GUARANTEE:
NEVER deletes user downloads, hyperdm.db, HyperGuard 3D face/voice biometrics,
HyperClean Recovery Vault, or URL shortener history!
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from .config import APP_VERSION, BASE_DIR, DATA_DIR, TEMP_DIR

BUILD_STAMP_FILE = DATA_DIR / "last_build_stamp.json"


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for root, _, files in os.walk(path):
            for fn in files:
                try:
                    total += (Path(root) / fn).stat().st_size
                except Exception:
                    pass
    except Exception:
        pass
    return total


def _safe_remove_path(p: Path, stats: dict[str, Any]) -> None:
    try:
        if p.is_symlink() or p.is_file():
            sz = p.stat().st_size
            p.unlink(missing_ok=True)
            stats["removed_files"] += 1
            stats["freed_bytes"] += sz
        elif p.is_dir():
            sz = _dir_size(p)
            shutil.rmtree(p, ignore_errors=False)
            stats["removed_dirs"] += 1
            stats["freed_bytes"] += sz
    except Exception:
        # Locked by currently active process — skip safely!
        pass


def cleanup_old_software_caches(
    *,
    force: bool = False,
    include_pyinstaller_bincache: bool = False,
    repo_dir: Path | None = None,
) -> dict[str, Any]:
    """
    Purge stale software caches (old PyInstaller _MEI* temp extractions, old __pycache__,
    old WebView2 HTTP cache, stale temp chunks, old updater artifacts, oversized logs).
    """
    stats: dict[str, Any] = {
        "ok": True,
        "removed_files": 0,
        "removed_dirs": 0,
        "freed_bytes": 0,
        "freed_mb": 0.0,
        "details": [],
    }
    now = time.time()
    active_meipass = Path(getattr(sys, "_MEIPASS", "")).resolve() if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS") else None

    # 1. Purge stale PyInstaller %TEMP%\_MEI* directories from previous runs/builds
    tmp_root = Path(tempfile.gettempdir())
    mei_before = stats["removed_dirs"]
    try:
        for entry in tmp_root.iterdir():
            if not entry.is_dir() or not entry.name.startswith("_MEI"):
                continue
            try:
                if active_meipass and entry.resolve() == active_meipass:
                    continue
                age = now - entry.stat().st_mtime
                if not force and age < 180:
                    continue
                _safe_remove_path(entry, stats)
            except Exception:
                pass
    except Exception:
        pass
    if stats["removed_dirs"] > mei_before:
        stats["details"].append(f"Đã xóa {stats['removed_dirs'] - mei_before} thư mục đệm PyInstaller (_MEI*) cũ")

    # 2. Purge stale ~/.hyperdm/temp/* & transient caches (tts/translate/webview cache)
    temp_dirs = [
        TEMP_DIR,
        DATA_DIR / "tts_cache",
        DATA_DIR / "translate_cache",
        DATA_DIR / "webview_cache",
        DATA_DIR / "http_cache",
    ]
    for td in temp_dirs:
        if not td.exists():
            continue
        for child in list(td.iterdir()):
            try:
                age = now - child.stat().st_mtime
                if not force and age < 600:
                    continue
                _safe_remove_path(child, stats)
            except Exception:
                pass

    # 3. Purge stale Edge WebView2 browser cache folders for HyperDM
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        wv_candidates = [
            Path(local_app) / "HyperDM" / "EBWebView" / "Default" / "Cache",
            Path(local_app) / "HyperDM" / "EBWebView" / "Default" / "Code Cache",
            Path(local_app) / "HyperDM" / "EBWebView" / "Default" / "GPUCache",
        ]
        for wv in wv_candidates:
            if wv.exists():
                _safe_remove_path(wv, stats)

        if include_pyinstaller_bincache:
            pyi_cache = Path(local_app) / "pyinstaller"
            if pyi_cache.exists():
                for child in list(pyi_cache.glob("bincache*")):
                    _safe_remove_path(child, stats)

    # 4. Purge stale __pycache__, build artifacts, updater leftovers, and old extension ZIPs
    roots = []
    if repo_dir and repo_dir.exists():
        roots.append(repo_dir)
    elif BASE_DIR.exists():
        roots.append(BASE_DIR)
    live_dir = DATA_DIR / "live_update"
    if live_dir.exists():
        roots.append(live_dir)

    for root in roots:
        # Only scan code folders (instant <10ms; never walk huge HyperDM_App/ or user downloads!)
        for sub_name in ("backend", "frontend", "browser_extension", "pyi_hooks"):
            sub_dir = root / sub_name
            if not sub_dir.is_dir():
                continue
            for pyc_dir in list(sub_dir.rglob("__pycache__")):
                _safe_remove_path(pyc_dir, stats)
        for leftover in ("HyperDM.exe.old", "HyperDM.exe.new", "HyperDM.spec", ".hyperdm_restart"):
            lp = root / leftover
            if lp.exists() and (force or (now - lp.stat().st_mtime) > 120):
                _safe_remove_path(lp, stats)
        for tmp_zip in list(root.glob(".HyperDM-Extension-*.tmp")):
            _safe_remove_path(tmp_zip, stats)

    # 5. Truncate oversized server_daemon.log (> 2 MB)
    log_file = DATA_DIR / "server_daemon.log"
    if log_file.is_file():
        try:
            sz = log_file.stat().st_size
            if sz > 2 * 1024 * 1024:
                tail = log_file.read_bytes()[-200_000:]
                log_file.write_bytes(tail)
                stats["freed_bytes"] += max(0, sz - len(tail))
                stats["details"].append("Đã thu gọn tệp log cũ")
        except Exception:
            pass

    stats["freed_mb"] = round(stats["freed_bytes"] / (1024 * 1024), 2)
    return stats


def cleanup_if_version_changed(current_stamp: str) -> dict[str, Any] | None:
    """Run full old-cache cleanup automatically whenever HyperDM launches with a new build/version."""
    prev_stamp = ""
    if BUILD_STAMP_FILE.is_file():
        try:
            prev_stamp = str(json.loads(BUILD_STAMP_FILE.read_text(encoding="utf-8")).get("stamp") or "")
        except Exception:
            pass
    if prev_stamp == current_stamp:
        return None
    res = cleanup_old_software_caches(force=True)
    try:
        BUILD_STAMP_FILE.write_text(
            json.dumps(
                {
                    "version": APP_VERSION,
                    "stamp": current_stamp,
                    "cleaned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "freed_mb": res["freed_mb"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass
    return res

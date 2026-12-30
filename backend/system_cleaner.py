"""
HyperClean — Comprehensive Windows System & All-App Junk Cleaner + Timestamped Data Recovery Vault.
Features:
1) Full Multi-Drive Analysis (C:, D:, E:, ...): disk usage telemetry + deep scan across:
   - Windows System Temp, Update/Delivery cache, Crash Dumps, Logs, Thumbnail/Icon Cache
   - ALL Installed Web Browsers (Chrome, Edge, Brave, Cốc Cốc, Opera/GX, Vivaldi, Firefox) — Cache ONLY (never touches Passwords/Cookies/Bookmarks!)
   - ALL Installed Applications on the PC (auto-discovers EVERY app in LocalAppData & RoamingAppData: Zalo, Telegram, Discord, Spotify, Steam, VS Code, Cursor, Adobe, CapCut, GPU Shader caches, pip/npm/yarn/gradle/nuget, plus generic app cache discovery!)
   - Multi-Drive Safe Junk Files (*.tmp, *.temp, *.bak, *.dmp, old *.log, Thumbs.db, orphaned Office ~$ locks)
   - Large Files Inspector (>100MB, review-only, NEVER auto-deleted!)
2) 3 Cleaning Modes:
   - Selective Clean (pick specific categories, apps, or individual files)
   - Automatic Clean (periodic safe-only auto-cleanup when junk exceeds threshold or drive C: runs low)
   - Scheduled Clean (Daily / Weekly / Monthly at exact HH:MM with chosen categories)
3) Zero-Data-Loss Safety Architecture + Date/Time Recovery Center:
   - Every file cleaned by HyperClean is safely moved to the Quarantine Recovery Vault with exact original path, drive, app, category & timestamp (never permanently destroyed on first delete!)
   - Also natively parses Windows `$Recycle.Bin` ($I/$R metadata across ALL drives) so users can search by exact Date/Time range (From -> To), drive, source, or filename and restore accidentally deleted files back to their exact original folder (or custom folder) — individually or by whole cleanup session rollback!
"""
from __future__ import annotations

import asyncio
import ctypes
import datetime
import json
import os
import re
import shutil
import string
import struct
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from .config import DATA_DIR

CLEANER_DIR = DATA_DIR / "system_cleaner"
VAULT_DIR = CLEANER_DIR / "recovery_vault"
VAULT_INDEX_FILE = CLEANER_DIR / "vault_index.json"
CONFIG_FILE = CLEANER_DIR / "config.json"
HISTORY_FILE = CLEANER_DIR / "clean_history.json"

CLEANER_DIR.mkdir(parents=True, exist_ok=True)
VAULT_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_CLEANER_CONFIG: dict[str, Any] = {
    "auto_enabled": False,
    "auto_interval_minutes": 60,
    "auto_min_junk_mb": 200,
    "auto_low_disk_gb": 15,
    "schedule_enabled": False,
    "schedule_freq": "daily",  # daily | weekly | monthly
    "schedule_time": "22:00",
    "schedule_weekday": 6,     # 0=Mon .. 6=Sun
    "schedule_day": 1,         # 1..28
    "schedule_categories": ["win_temp", "browser_cache", "app_cache", "gpu_dev_cache", "logs_dumps"],
    "vault_retention_days": 30,
    "safe_vault_enabled": True,
    "selected_drives": [],     # empty = all local fixed drives
    "last_auto_run_ts": 0.0,
    "last_schedule_run_key": "",
}

# Hard safety rules: files/folders NEVER touched by automated or cache cleaners!
_CRITICAL_PATH_HINTS = (
    "\\windows\\system32",
    "\\windows\\syswow64",
    "\\windows\\winsxs",
    "\\windows\\boot",
    "\\program files\\",
    "\\program files (x86)\\",
    "\\programdata\\microsoft\\crypto",
    "\\.ssh\\",
    "\\.gnupg\\",
    "\\hyperdm\\.hyperdm\\system_cleaner",
    "\\hyperdm\\.hyperdm\\privacy_guard",
)

_PROTECTED_BROWSER_FILES = {
    "login data", "login data for account", "cookies", "bookmarks", "bookmarks.bak",
    "history", "web data", "preferences", "secure preferences", "local state",
    "places.sqlite", "logins.json", "key4.db", "cert9.db", "cookies.sqlite",
}

_SAFE_CACHE_SUBDIRS = (
    "Cache",
    "Cache\\Cache_Data",
    "Code Cache",
    "GPUCache",
    "DawnCache",
    "DawnGraphiteCache",
    "DawnWebGPUCache",
    "GrShaderCache",
    "ShaderCache",
    "Crashpad\\reports",
    "Crashpad\\completed",
    "Service Worker\\CacheStorage",
    "Service Worker\\ScriptCache",
    "blob_storage",
    "CachedData",
    "CachedExtensionVSIXs",
    "logs",
    "Logs",
    "Temp",
    "temp",
    "tmp",
    "Media Cache",
    "media_cache",
    "ImageCache",
    "image_cache",
    "httpcache",
    "webcache",
)

_JUNK_EXTENSIONS = {
    ".tmp", ".temp", ".dmp", ".mdmp", ".hdmp", ".chk", ".gid", ".old", ".bak",
}

_SKIP_DRIVE_WALK_DIRS = {
    "windows", "program files", "program files (x86)", "programdata", "$recycle.bin",
    "system volume information", "recovery", "perflogs", "msocache", "node_modules",
    ".git", ".svn", "__pycache__", ".venv", "venv", "appdata",
}


def _fmt_dt(ts: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S %d/%m/%Y")
    except Exception:
        return ""


def _fmt_iso_date(ts: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except Exception:
        return ""


def _is_critical_path(path_str: str) -> bool:
    low = os.path.normpath(path_str).lower()
    if any(h in low for h in _CRITICAL_PATH_HINTS):
        return True
    name = os.path.basename(low)
    if name in _PROTECTED_BROWSER_FILES:
        return True
    return False


def list_system_drives() -> list[dict[str, Any]]:
    """List all accessible Windows drives with total/used/free space and drive type."""
    drives: list[dict[str, Any]] = []
    if sys.platform == "win32":
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for idx, letter in enumerate(string.ascii_uppercase):
            if not (bitmask & (1 << idx)):
                continue
            root = f"{letter}:\\"
            dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
            # 2=Removable, 3=Fixed, 4=Network
            if dtype not in (2, 3):
                continue
            try:
                usage = shutil.disk_usage(root)
                used = usage.used
                pct = round((used / float(max(1, usage.total))) * 100.0, 1)
                vol_buf = ctypes.create_unicode_buffer(128)
                ctypes.windll.kernel32.GetVolumeInformationW(root, vol_buf, 128, None, None, None, None, 0)
                label = (vol_buf.value or ("Ổ Hệ thống" if letter == "C" else "Ổ Dữ liệu")).strip()
                drives.append({
                    "drive": f"{letter}:",
                    "root": root,
                    "label": label,
                    "type": "SSD/HDD" if dtype == 3 else "USB/Thẻ nhớ",
                    "total_bytes": usage.total,
                    "used_bytes": used,
                    "free_bytes": usage.free,
                    "used_pct": pct,
                })
            except Exception:
                continue
    else:
        usage = shutil.disk_usage("/")
        drives.append({
            "drive": "/",
            "root": "/",
            "label": "Root",
            "type": "Disk",
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
            "used_pct": round((usage.used / float(max(1, usage.total))) * 100.0, 1),
        })
    return drives


def _collect_dir_files(
    dir_path: Path,
    category_id: str,
    app_name: str,
    safety: str,
    reason: str,
    items_out: list[dict[str, Any]],
    seen_paths: set[str],
    max_files: int = 350,
    min_age_sec: float = 0.0,
    ext_filter: Optional[set[str]] = None,
    max_depth: int = 4,
) -> tuple[int, int]:
    """Fast os.scandir collector returning (added_count, added_bytes) with strict safety checks."""
    if not dir_path.exists() or not dir_path.is_dir():
        return 0, 0
    now = time.time()
    count = 0
    total_sz = 0
    stack: list[tuple[Path, int]] = [(dir_path, 0)]

    while stack and count < max_files:
        cur, depth = stack.pop()
        try:
            with os.scandir(cur) as it:
                for ent in it:
                    if count >= max_files:
                        break
                    try:
                        p_str = ent.path
                        p_key = p_str.lower()
                        if p_key in seen_paths or _is_critical_path(p_str):
                            continue
                        if ent.is_dir(follow_symlinks=False):
                            if depth < max_depth:
                                stack.append((Path(p_str), depth + 1))
                            continue
                        if not ent.is_file(follow_symlinks=False):
                            continue
                        st = ent.stat(follow_symlinks=False)
                        if st.st_size <= 0:
                            continue
                        if min_age_sec > 0 and (now - st.st_mtime) < min_age_sec:
                            continue
                        ext = Path(ent.name).suffix.lower()
                        if ext_filter is not None and ext not in ext_filter:
                            continue
                        seen_paths.add(p_key)
                        drive = os.path.splitdrive(p_str)[0].upper() or "C:"
                        items_out.append({
                            "id": uuid.uuid4().hex[:10],
                            "path": p_str,
                            "name": ent.name,
                            "ext": ext,
                            "size": int(st.st_size),
                            "mtime": float(st.st_mtime),
                            "mtime_str": _fmt_dt(st.st_mtime),
                            "drive": drive,
                            "category": category_id,
                            "app": app_name,
                            "safety": safety,  # safe | review
                            "reason": reason,
                        })
                        count += 1
                        total_sz += int(st.st_size)
                    except Exception:
                        continue
        except Exception:
            continue
    return count, total_sz


def _parse_windows_recycle_i_file(i_path: Path) -> Optional[dict[str, Any]]:
    """Parse Windows $Recycle.Bin $I metadata file -> exact original path, size & deletion timestamp."""
    try:
        raw = i_path.read_bytes()
        if len(raw) < 28:
            return None
        ver, orig_size, filetime = struct.unpack("<QQQ", raw[:24])
        # Windows FILETIME (100ns intervals since 1601-01-01) -> Unix epoch seconds
        deleted_ts = max(0.0, (filetime - 116444736000000000) / 10_000_000.0)
        if ver == 2:
            path_len = struct.unpack("<I", raw[24:28])[0]
            path_bytes = raw[28 : 28 + path_len * 2]
            orig_path = path_bytes.decode("utf-16le", errors="ignore").rstrip("\x00")
        elif ver == 1:
            orig_path = raw[24:544].decode("utf-16le", errors="ignore").split("\x00", 1)[0]
        else:
            return None
        if not orig_path:
            return None
        r_name = "$R" + i_path.name[2:]
        r_path = i_path.parent / r_name
        if not r_path.exists():
            return None
        actual_size = orig_size
        if r_path.is_file():
            try:
                actual_size = r_path.stat().st_size
            except Exception:
                pass
        drive = os.path.splitdrive(orig_path)[0].upper() or os.path.splitdrive(str(i_path))[0].upper() or "C:"
        return {
            "id": f"rb_{i_path.name[2:]}_{drive[0]}",
            "source": "recycle_bin",
            "source_label": "Thùng rác Windows",
            "session_id": "windows_recycle_bin",
            "session_label": "Xóa từ Windows Explorer",
            "original_path": orig_path,
            "filename": Path(orig_path).name or r_name,
            "ext": Path(orig_path).suffix.lower(),
            "drive": drive,
            "size": int(actual_size),
            "is_dir": r_path.is_dir(),
            "category": "recycle_bin",
            "app": "Windows Explorer",
            "deleted_at": deleted_ts,
            "deleted_date": _fmt_iso_date(deleted_ts),
            "deleted_time": _fmt_dt(deleted_ts),
            "recycle_r_path": str(r_path),
            "recycle_i_path": str(i_path),
            "restored": False,
        }
    except Exception:
        return None


def scan_windows_recycle_bin(drives: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Scan Windows $Recycle.Bin across ALL drives and return timestamped restorable entries."""
    if sys.platform != "win32":
        return []
    target_drives = drives or [d["drive"] for d in list_system_drives()]
    out: list[dict[str, Any]] = []
    for dr in target_drives:
        rb_root = Path(f"{dr.rstrip('\\\\')}\\$Recycle.Bin")
        if not rb_root.exists():
            continue
        try:
            for sid_dir in rb_root.iterdir():
                if not sid_dir.is_dir():
                    continue
                try:
                    with os.scandir(sid_dir) as it:
                        for ent in it:
                            if ent.name.startswith("$I") and ent.is_file(follow_symlinks=False):
                                parsed = _parse_windows_recycle_i_file(Path(ent.path))
                                if parsed:
                                    out.append(parsed)
                except Exception:
                    continue
        except Exception:
            continue
    out.sort(key=lambda x: x["deleted_at"], reverse=True)
    return out


class SystemCleanerManager:
    def __init__(self) -> None:
        self.config: dict[str, Any] = self._load_config()
        self.vault_items: list[dict[str, Any]] = self._load_vault_index()
        self.history: list[dict[str, Any]] = self._load_history()
        self.last_scan: Optional[dict[str, Any]] = None
        self._scan_items_by_id: dict[str, dict[str, Any]] = {}
        self._scheduler_task: Optional[asyncio.Task] = None
        self._lock = threading.Lock()
        self._busy = False

    def _load_config(self) -> dict[str, Any]:
        cfg = dict(DEFAULT_CLEANER_CONFIG)
        if CONFIG_FILE.exists():
            try:
                cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
            except Exception:
                pass
        return cfg

    def _save_config(self) -> None:
        CONFIG_FILE.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_vault_index(self) -> list[dict[str, Any]]:
        if not VAULT_INDEX_FILE.exists():
            return []
        try:
            data = json.loads(VAULT_INDEX_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_vault_index(self) -> None:
        VAULT_INDEX_FILE.write_text(json.dumps(self.vault_items[:4000], ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_history(self) -> list[dict[str, Any]]:
        if not HISTORY_FILE.exists():
            return []
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_history(self) -> None:
        HISTORY_FILE.write_text(json.dumps(self.history[:100], ensure_ascii=False, indent=2), encoding="utf-8")

    def _compute_next_schedule_text(self) -> str:
        if not self.config.get("schedule_enabled"):
            return "Đang tắt"
        t_str = str(self.config.get("schedule_time") or "22:00")
        freq = str(self.config.get("schedule_freq") or "daily")
        try:
            hh, mm = [int(x) for x in t_str.split(":")[:2]]
        except Exception:
            hh, mm = 22, 0
        now = datetime.datetime.now()
        if freq == "daily":
            cand = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if cand <= now:
                cand += datetime.timedelta(days=1)
        elif freq == "weekly":
            wd = int(self.config.get("schedule_weekday", 6)) % 7
            days_ahead = (wd - now.weekday()) % 7
            cand = (now + datetime.timedelta(days=days_ahead)).replace(hour=hh, minute=mm, second=0, microsecond=0)
            if cand <= now:
                cand += datetime.timedelta(days=7)
        else:
            day = max(1, min(28, int(self.config.get("schedule_day", 1))))
            cand = now.replace(day=day, hour=hh, minute=mm, second=0, microsecond=0)
            if cand <= now:
                month = now.month + 1
                year = now.year + (1 if month > 12 else 0)
                month = 1 if month > 12 else month
                cand = cand.replace(year=year, month=month, day=day)
        return cand.strftime("%H:%M ngày %d/%m/%Y")

    def get_status(self) -> dict[str, Any]:
        drives = list_system_drives()
        vault_live = [x for x in self.vault_items if not x.get("restored") and (VAULT_DIR / x.get("vault_rel_path", "")).exists()]
        vault_size = sum(int(x.get("size") or 0) for x in vault_live)
        return {
            "ok": True,
            "busy": self._busy,
            "drives": drives,
            "config": self.config,
            "next_schedule": self._compute_next_schedule_text(),
            "vault_count": len(vault_live),
            "vault_bytes": vault_size,
            "history": self.history[:25],
            "has_scan": self.last_scan is not None,
            "last_scan_summary": (
                {
                    "scanned_at": self.last_scan["scanned_at"],
                    "total_bytes": self.last_scan["total_bytes"],
                    "safe_bytes": self.last_scan["safe_bytes"],
                    "total_files": self.last_scan["total_files"],
                    "apps_count": len(self.last_scan["apps"]),
                }
                if self.last_scan
                else None
            ),
        }

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        for k, v in updates.items():
            if k not in DEFAULT_CLEANER_CONFIG:
                continue
            if k in ("auto_interval_minutes",):
                self.config[k] = max(10, min(1440, int(v)))
            elif k in ("auto_min_junk_mb",):
                self.config[k] = max(20, min(50000, int(v)))
            elif k in ("auto_low_disk_gb",):
                self.config[k] = max(2, min(500, int(v)))
            elif k == "schedule_weekday":
                self.config[k] = max(0, min(6, int(v)))
            elif k == "schedule_day":
                self.config[k] = max(1, min(28, int(v)))
            elif k == "vault_retention_days":
                self.config[k] = max(1, min(365, int(v)))
            elif k == "schedule_freq":
                self.config[k] = str(v) if str(v) in ("daily", "weekly", "monthly") else "daily"
            elif k == "schedule_time":
                s = str(v or "22:00").strip()
                if len(s) >= 4 and ":" in s:
                    self.config[k] = s[:5]
            elif k in ("schedule_categories", "selected_drives"):
                self.config[k] = [str(x) for x in (v or [])]
            else:
                self.config[k] = bool(v)
        self._save_config()
        return self.get_status()

    # =========================================================================
    # FULL MULTI-DRIVE + ALL-APP DEEP JUNK SCANNER (SAFE & TRANSPARENT)
    # =========================================================================
    def scan_system_sync(
        self,
        drives: Optional[list[str]] = None,
        include_large_files: bool = True,
        large_min_mb: int = 120,
    ) -> dict[str, Any]:
        """Scan ALL selected drives and EVERY installed application on Windows, returning structured categories + exact file list."""
        t0 = time.time()
        all_drives = list_system_drives()
        chosen_drives = [d.upper().rstrip("\\") for d in (drives or []) if d]
        if not chosen_drives:
            chosen_drives = [d["drive"] for d in all_drives]

        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        user_home = Path.home()
        local_app = Path(os.environ.get("LOCALAPPDATA") or (user_home / "AppData" / "Local"))
        roaming_app = Path(os.environ.get("APPDATA") or (user_home / "AppData" / "Roaming"))
        win_dir = Path(os.environ.get("SystemRoot") or "C:\\Windows")
        prog_data = Path(os.environ.get("ProgramData") or "C:\\ProgramData")

        # 1. Windows System Temp & OS Cache (Safe)
        if "C:" in chosen_drives or not sys.platform == "win32":
            for tmp_dir, lbl in (
                (Path(os.environ.get("TEMP") or (local_app / "Temp")), "Windows User Temp"),
                (win_dir / "Temp", "Windows System Temp"),
                (win_dir / "SoftwareDistribution" / "Download", "Windows Update Cache"),
                (win_dir / "SoftwareDistribution" / "DeliveryOptimization", "Delivery Optimization"),
                (local_app / "Microsoft" / "Windows" / "INetCache", "Windows INetCache"),
                (local_app / "Microsoft" / "Windows" / "Explorer", "Thumbnail / Icon Cache"),
            ):
                ext_f = {".db"} if "Explorer" in str(tmp_dir) else None
                _collect_dir_files(
                    tmp_dir,
                    "win_temp",
                    lbl,
                    "safe",
                    "Tệp tạm hệ điều hành Windows — xóa an toàn 100%",
                    items,
                    seen,
                    max_files=400,
                    min_age_sec=60.0 if "Temp" in lbl else 0.0,
                    ext_filter=ext_f,
                )

            # 2. Crash Dumps, Error Reports & Old Logs (Safe)
            for log_dir, lbl in (
                (local_app / "CrashDumps", "App Crash Dumps"),
                (win_dir / "Minidump", "Windows Minidump"),
                (prog_data / "Microsoft" / "Windows" / "WER" / "ReportQueue", "Windows Error Reports"),
                (prog_data / "Microsoft" / "Windows" / "WER" / "ReportArchive", "Windows Error Archive"),
                (local_app / "Microsoft" / "Windows" / "WER", "User Error Reports"),
                (win_dir / "Logs", "Windows Logs"),
            ):
                _collect_dir_files(
                    log_dir,
                    "logs_dumps",
                    lbl,
                    "safe",
                    "Báo cáo lỗi & nhật ký hệ thống cũ",
                    items,
                    seen,
                    max_files=300,
                )

            # 3. ALL Web Browsers Cache ONLY (Never touches Passwords, Cookies, Bookmarks, History!)
            chromium_browsers = [
                ("Google Chrome", local_app / "Google" / "Chrome" / "User Data"),
                ("Microsoft Edge", local_app / "Microsoft" / "Edge" / "User Data"),
                ("Brave Browser", local_app / "BraveSoftware" / "Brave-Browser" / "User Data"),
                ("Cốc Cốc", local_app / "CocCoc" / "Browser" / "User Data"),
                ("Vivaldi", local_app / "Vivaldi" / "User Data"),
                ("Opera", roaming_app / "Opera Software" / "Opera Stable"),
                ("Opera GX", roaming_app / "Opera Software" / "Opera GX Stable"),
            ]
            for b_name, b_root in chromium_browsers:
                if not b_root.exists():
                    continue
                profile_dirs = [b_root]
                try:
                    for sub in b_root.iterdir():
                        if sub.is_dir() and (sub.name == "Default" or sub.name.startswith("Profile ") or sub.name == "System Profile"):
                            profile_dirs.append(sub)
                except Exception:
                    pass
                for pdir in profile_dirs:
                    for csub in ("Cache\\Cache_Data", "Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "Service Worker\\CacheStorage", "ShaderCache"):
                        _collect_dir_files(
                            pdir / csub,
                            "browser_cache",
                            b_name,
                            "safe",
                            f"Bộ nhớ đệm trình duyệt {b_name} (giữ nguyên Mật khẩu, Cookie & Lịch sử)",
                            items,
                            seen,
                            max_files=350,
                        )

            # Firefox Cache
            ff_root = local_app / "Mozilla" / "Firefox" / "Profiles"
            if ff_root.exists():
                try:
                    for pdir in ff_root.iterdir():
                        if pdir.is_dir():
                            _collect_dir_files(
                                pdir / "cache2",
                                "browser_cache",
                                "Mozilla Firefox",
                                "safe",
                                "Bộ nhớ đệm Firefox (giữ nguyên Mật khẩu & Dấu trang)",
                                items,
                                seen,
                                max_files=350,
                            )
                except Exception:
                    pass

            # 4. GPU Shader & Developer Tool Caches (Safe)
            gpu_dev_targets = [
                ("NVIDIA DXCache / GLCache", local_app / "NVIDIA" / "DXCache"),
                ("NVIDIA GLCache", local_app / "NVIDIA" / "GLCache"),
                ("DirectX Shader Cache", local_app / "D3DSCache"),
                ("AMD Shader Cache", local_app / "AMD" / "DxCache"),
                ("Intel Shader Cache", local_app / "Intel" / "ShaderCache"),
                ("Python pip Cache", local_app / "pip" / "cache"),
                ("Node npm Cache", local_app / "npm-cache"),
                ("Node npm Roaming Cache", roaming_app / "npm-cache"),
                ("Yarn Cache", local_app / "Yarn" / "Cache"),
                ("pnpm Store Cache", local_app / "pnpm-cache"),
                ("NuGet HTTP Cache", local_app / "NuGet" / "v3-cache"),
                ("Gradle Cache", user_home / ".gradle" / "caches"),
                ("HyperDM Temp", DATA_DIR / "temp"),
            ]
            for g_name, g_path in gpu_dev_targets:
                _collect_dir_files(
                    g_path,
                    "gpu_dev_cache",
                    g_name,
                    "safe",
                    f"Bộ nhớ đệm {g_name} (tự tái tạo khi cần)",
                    items,
                    seen,
                    max_files=350,
                )

            # 5. UNIVERSAL ALL-APP AUTO-DISCOVERY across EVERY installed application in LocalAppData & RoamingAppData!
            known_browser_dirs = {"google", "microsoft", "bravesoftware", "coccoc", "vivaldi", "opera software", "mozilla", "nvidia", "amd", "intel", "pip", "npm-cache", "yarn", "pnpm-cache", "nuget", "temp", "crashdumps", "d3dscache", "packages"}
            for base_app_dir in (local_app, roaming_app):
                if not base_app_dir.exists():
                    continue
                try:
                    for app_dir in base_app_dir.iterdir():
                        if not app_dir.is_dir():
                            continue
                        low_name = app_dir.name.lower()
                        if low_name in known_browser_dirs:
                            continue
                        # Check 1-level & 2-level safe cache folders inside EVERY installed application!
                        # Covers Zalo, Telegram, Discord, Spotify, VS Code, Cursor, CapCut, Adobe, Steam, Teams, Zoom, OBS, Figma, Postman, etc.!
                        for sub_rel in _SAFE_CACHE_SUBDIRS:
                            cand = app_dir / sub_rel
                            if cand.exists() and cand.is_dir():
                                _collect_dir_files(
                                    cand,
                                    "app_cache",
                                    app_dir.name,
                                    "safe",
                                    f"Bộ nhớ đệm ứng dụng {app_dir.name} ({sub_rel})",
                                    items,
                                    seen,
                                    max_files=220,
                                    max_depth=3,
                                )
                        # Special common nested app caches (e.g. ZaloPC/<id>/Cache, CapCut/User Data/Cache, Steam/appcache/httpcache)
                        try:
                            for child in app_dir.iterdir():
                                if not child.is_dir():
                                    continue
                                for sub_rel in ("Cache", "Cache_Data", "Code Cache", "GPUCache", "httpcache", "logs", "temp"):
                                    cand2 = child / sub_rel
                                    if cand2.exists() and cand2.is_dir():
                                        _collect_dir_files(
                                            cand2,
                                            "app_cache",
                                            f"{app_dir.name}",
                                            "safe",
                                            f"Bộ nhớ đệm ứng dụng {app_dir.name}/{child.name}/{sub_rel}",
                                            items,
                                            seen,
                                            max_files=180,
                                            max_depth=2,
                                        )
                        except Exception:
                            pass
                except Exception:
                    continue

        # 6. ALL-DRIVE SAFE JUNK + LARGE FILES INSPECTOR (scans C:, D:, E:, ... cleanly!)
        large_threshold = max(50, int(large_min_mb)) * 1024 * 1024
        now_ts = time.time()
        for dr in chosen_drives:
            dr_root = Path(f"{dr}\\")
            if not dr_root.exists():
                continue
            # Scan user-accessible folders on each drive (skip protected OS dirs!)
            walk_roots: list[Path] = []
            if dr == "C:":
                for sub_u in ("Downloads", "Desktop", "Documents"):
                    p = user_home / sub_u
                    if p.exists():
                        walk_roots.append(p)
            else:
                walk_roots.append(dr_root)

            drive_junk_cnt = 0
            drive_large_cnt = 0
            for wroot in walk_roots:
                stack: list[tuple[Path, int]] = [(wroot, 0)]
                while stack and (drive_junk_cnt < 300 or drive_large_cnt < 80):
                    cur, depth = stack.pop()
                    try:
                        with os.scandir(cur) as it:
                            for ent in it:
                                try:
                                    p_str = ent.path
                                    p_key = p_str.lower()
                                    if p_key in seen or _is_critical_path(p_str):
                                        continue
                                    if ent.is_dir(follow_symlinks=False):
                                        if depth < 4 and ent.name.lower() not in _SKIP_DRIVE_WALK_DIRS:
                                            stack.append((Path(p_str), depth + 1))
                                        continue
                                    if not ent.is_file(follow_symlinks=False):
                                        continue
                                    st = ent.stat(follow_symlinks=False)
                                    sz = int(st.st_size)
                                    if sz <= 0:
                                        continue
                                    ext = Path(ent.name).suffix.lower()
                                    lname = ent.name.lower()

                                    is_safe_junk = (
                                        ext in _JUNK_EXTENSIONS
                                        or lname == "thumbs.db"
                                        or (lname.startswith("~$") and (now_ts - st.st_mtime) > 86400)
                                        or (ext == ".log" and (now_ts - st.st_mtime) > 7 * 86400)
                                    )
                                    if is_safe_junk and drive_junk_cnt < 300:
                                        seen.add(p_key)
                                        items.append({
                                            "id": uuid.uuid4().hex[:10],
                                            "path": p_str,
                                            "name": ent.name,
                                            "ext": ext,
                                            "size": sz,
                                            "mtime": float(st.st_mtime),
                                            "mtime_str": _fmt_dt(st.st_mtime),
                                            "drive": dr,
                                            "category": "drive_junk",
                                            "app": f"Ổ {dr}",
                                            "safety": "safe",
                                            "reason": f"Tệp rác / tệp tạm cũ trên ổ {dr} ({ext or lname})",
                                        })
                                        drive_junk_cnt += 1
                                    elif include_large_files and sz >= large_threshold and drive_large_cnt < 80:
                                        seen.add(p_key)
                                        items.append({
                                            "id": uuid.uuid4().hex[:10],
                                            "path": p_str,
                                            "name": ent.name,
                                            "ext": ext,
                                            "size": sz,
                                            "mtime": float(st.st_mtime),
                                            "mtime_str": _fmt_dt(st.st_mtime),
                                            "drive": dr,
                                            "category": "large_files",
                                            "app": f"Ổ {dr} (Tệp lớn)",
                                            "safety": "review",
                                            "reason": f"Tệp dung lượng lớn (>={large_min_mb}MB) — CHỈ xóa khi bạn tự chọn!",
                                        })
                                        drive_large_cnt += 1
                                except Exception:
                                    continue
                    except Exception:
                        continue

        # 7. Windows Recycle Bin across ALL chosen drives (Review/Safe)
        rb_entries = scan_windows_recycle_bin(chosen_drives)
        for rb in rb_entries[:300]:
            items.append({
                "id": rb["id"],
                "path": rb["recycle_r_path"],
                "original_path": rb["original_path"],
                "name": rb["filename"],
                "ext": rb["ext"],
                "size": rb["size"],
                "mtime": rb["deleted_at"],
                "mtime_str": rb["deleted_time"],
                "drive": rb["drive"],
                "category": "recycle_bin",
                "app": f"Thùng rác ({rb['drive']})",
                "safety": "review",
                "reason": f"Đang nằm trong Thùng rác Windows (từ {rb['original_path']})",
                "recycle_i_path": rb["recycle_i_path"],
            })

        # Build rich category & per-app & per-drive summaries
        cat_meta = {
            "win_temp": {"title": "🪟 Rác Hệ điều hành Windows", "safety": "safe", "desc": "Temp, Windows Update Cache, Thumbnail/Icon Cache"},
            "browser_cache": {"title": "🌐 Bộ nhớ đệm Trình duyệt", "safety": "safe", "desc": "Chrome, Edge, Brave, Cốc Cốc, Firefox (giữ nguyên Mật khẩu & Cookie)"},
            "app_cache": {"title": "📦 Cache Mọi Ứng dụng trên máy", "safety": "safe", "desc": "Tự động dò mọi phần mềm (Zalo, Discord, Telegram, VS Code, CapCut, Adobe...)"},
            "gpu_dev_cache": {"title": "🎮 Cache Đồ họa GPU & Lập trình", "safety": "safe", "desc": "NVIDIA/AMD/DirectX Shader, pip, npm, yarn, NuGet, Gradle"},
            "logs_dumps": {"title": "📋 Nhật ký & Crash Dumps", "safety": "safe", "desc": "Báo cáo lỗi hệ thống & tệp dump sự cố cũ"},
            "drive_junk": {"title": "💾 Tệp tạm / Rác trên toàn bộ các ổ", "safety": "safe", "desc": "*.tmp, *.bak, *.old, Thumbs.db, log >7 ngày trên tất cả các ổ đĩa"},
            "recycle_bin": {"title": "🗑️ Thùng rác Windows (Tất cả ổ)", "safety": "review", "desc": "Các tệp đã xóa vào Recycle Bin — có thể khôi phục hoặc dọn sạch"},
            "large_files": {"title": "🐘 Tệp dung lượng lớn (Xem lại)", "safety": "review", "desc": f"Tệp >={large_min_mb}MB — KHÔNG tự động xóa, chỉ liệt kê để bạn tự quyết định"},
        }

        cat_agg: dict[str, dict[str, Any]] = {}
        for cid, meta in cat_meta.items():
            cat_agg[cid] = {
                "id": cid,
                "title": meta["title"],
                "safety": meta["safety"],
                "desc": meta["desc"],
                "file_count": 0,
                "total_bytes": 0,
                "apps": set(),
            }

        app_agg: dict[str, dict[str, Any]] = {}
        drive_agg: dict[str, dict[str, Any]] = {d["drive"]: {"drive": d["drive"], "file_count": 0, "total_bytes": 0} for d in all_drives}

        items.sort(key=lambda x: x["size"], reverse=True)
        self._scan_items_by_id = {it["id"]: it for it in items}

        for it in items:
            cid = it["category"]
            if cid in cat_agg:
                cat_agg[cid]["file_count"] += 1
                cat_agg[cid]["total_bytes"] += it["size"]
                cat_agg[cid]["apps"].add(it["app"])
            aname = it["app"]
            if aname not in app_agg:
                app_agg[aname] = {"app": aname, "category": cid, "safety": it["safety"], "file_count": 0, "total_bytes": 0}
            app_agg[aname]["file_count"] += 1
            app_agg[aname]["total_bytes"] += it["size"]
            dr = it["drive"]
            if dr not in drive_agg:
                drive_agg[dr] = {"drive": dr, "file_count": 0, "total_bytes": 0}
            drive_agg[dr]["file_count"] += 1
            drive_agg[dr]["total_bytes"] += it["size"]

        categories_out = []
        for c in cat_agg.values():
            c["apps"] = sorted(c["apps"])[:12]
            categories_out.append(c)

        apps_out = sorted(app_agg.values(), key=lambda x: x["total_bytes"], reverse=True)
        total_bytes = sum(it["size"] for it in items)
        safe_bytes = sum(it["size"] for it in items if it["safety"] == "safe")
        review_bytes = total_bytes - safe_bytes

        result = {
            "ok": True,
            "scanned_at": _fmt_dt(time.time()),
            "scan_seconds": round(time.time() - t0, 2),
            "drives": all_drives,
            "drive_junk": list(drive_agg.values()),
            "total_files": len(items),
            "total_bytes": total_bytes,
            "safe_bytes": safe_bytes,
            "review_bytes": review_bytes,
            "categories": categories_out,
            "apps": apps_out[:80],
            "items": items[:1200],  # Return top 1,200 largest detailed files for fast UI browsing
        }
        self.last_scan = result
        return result

    # =========================================================================
    # ZERO-DATA-LOSS CLEANING (MOVES FILES TO TIMESTAMPED RECOVERY VAULT!)
    # =========================================================================
    def clean_items_sync(
        self,
        mode: str = "selective",  # selective | auto | scheduled
        category_ids: Optional[list[str]] = None,
        app_names: Optional[list[str]] = None,
        item_ids: Optional[list[str]] = None,
        safe_only: bool = False,
        use_vault: Optional[bool] = None,
    ) -> dict[str, Any]:
        """
        Clean chosen files safely:
        - By default (`safe_vault_enabled=True`), moves every deleted file into `recovery_vault/<session_id>/`
          with exact original path & timestamp so accidental deletion can ALWAYS be restored!
        """
        if self._busy:
            raise RuntimeError("Đang có phiên dọn rác đang chạy — vui lòng chờ giây lát.")
        self._busy = True
        try:
            if self.last_scan is None:
                self.scan_system_sync()

            all_items = list(self._scan_items_by_id.values())
            targets: list[dict[str, Any]] = []

            if item_ids:
                id_set = set(item_ids)
                targets = [it for it in all_items if it["id"] in id_set]
            else:
                cat_set = set(category_ids or [])
                app_set = set(app_names or [])
                for it in all_items:
                    if safe_only and it["safety"] != "safe":
                        continue
                    if cat_set and it["category"] not in cat_set and (not app_set or it["app"] not in app_set):
                        continue
                    if app_set and not cat_set and it["app"] not in app_set:
                        continue
                    if not cat_set and not app_set and it["safety"] != "safe":
                        continue
                    targets.append(it)

            if safe_only:
                targets = [it for it in targets if it["safety"] == "safe"]

            keep_in_vault = self.config.get("safe_vault_enabled", True) if use_vault is None else bool(use_vault)
            now_ts = time.time()
            session_id = f"clean_{datetime.datetime.fromtimestamp(now_ts).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
            mode_labels = {"selective": "Dọn chọn lọc", "auto": "Dọn tự động", "scheduled": "Dọn theo lịch"}
            session_label = f"{mode_labels.get(mode, 'Dọn rác')} ({_fmt_dt(now_ts)})"
            session_dir = VAULT_DIR / session_id

            cleaned_count = 0
            freed_bytes = 0
            skipped_locked = 0
            vault_added: list[dict[str, Any]] = []

            for it in targets:
                src = Path(it["path"])
                if not src.exists():
                    continue
                if _is_critical_path(str(src)):
                    skipped_locked += 1
                    continue
                try:
                    # Windows Recycle Bin item cleanup (only when explicitly chosen in selective mode)
                    if it["category"] == "recycle_bin":
                        i_fp = Path(it.get("recycle_i_path") or "")
                        if keep_in_vault and src.is_file():
                            session_dir.mkdir(parents=True, exist_ok=True)
                            vid = uuid.uuid4().hex[:10]
                            vrel = f"{session_id}/{vid}_{src.name}"
                            dest_v = VAULT_DIR / vrel
                            shutil.move(str(src), str(dest_v))
                            if i_fp.exists():
                                try:
                                    i_fp.unlink()
                                except Exception:
                                    pass
                            vault_added.append({
                                "id": vid,
                                "source": "vault",
                                "source_label": "Kho Khôi phục HyperClean",
                                "session_id": session_id,
                                "session_label": session_label,
                                "original_path": it.get("original_path") or str(src),
                                "filename": it["name"],
                                "ext": it["ext"],
                                "drive": it["drive"],
                                "size": int(it["size"]),
                                "is_dir": False,
                                "category": it["category"],
                                "app": it["app"],
                                "deleted_at": now_ts,
                                "deleted_date": _fmt_iso_date(now_ts),
                                "deleted_time": _fmt_dt(now_ts),
                                "vault_rel_path": vrel,
                                "restored": False,
                            })
                        else:
                            if src.is_dir():
                                shutil.rmtree(str(src), ignore_errors=False)
                            else:
                                src.unlink()
                            if i_fp.exists():
                                try:
                                    i_fp.unlink()
                                except Exception:
                                    pass
                        cleaned_count += 1
                        freed_bytes += int(it["size"])
                        self._scan_items_by_id.pop(it["id"], None)
                        continue

                    # Standard file: move safely to Recovery Vault (or delete if vault disabled)
                    if keep_in_vault:
                        session_dir.mkdir(parents=True, exist_ok=True)
                        vid = uuid.uuid4().hex[:10]
                        safe_name = re.sub(r'[<>:"/\\|?*]+', "_", it["name"])[:100]
                        vrel = f"{session_id}/{vid}_{safe_name}"
                        dest_v = VAULT_DIR / vrel
                        shutil.move(str(src), str(dest_v))
                        vault_added.append({
                            "id": vid,
                            "source": "vault",
                            "source_label": "Kho Khôi phục HyperClean",
                            "session_id": session_id,
                            "session_label": session_label,
                            "original_path": str(src),
                            "filename": it["name"],
                            "ext": it["ext"],
                            "drive": it["drive"],
                            "size": int(it["size"]),
                            "is_dir": False,
                            "category": it["category"],
                            "app": it["app"],
                            "deleted_at": now_ts,
                            "deleted_date": _fmt_iso_date(now_ts),
                            "deleted_time": _fmt_dt(now_ts),
                            "vault_rel_path": vrel,
                            "restored": False,
                        })
                    else:
                        src.unlink()

                    cleaned_count += 1
                    freed_bytes += int(it["size"])
                    self._scan_items_by_id.pop(it["id"], None)
                except Exception:
                    # File currently in use by an open app -> safely skip without crashing!
                    skipped_locked += 1
                    continue

            if vault_added:
                self.vault_items = vault_added + self.vault_items
                self._save_vault_index()

            # Prune expired vault files older than vault_retention_days
            self._prune_expired_vault()

            hist_entry = {
                "id": session_id,
                "mode": mode,
                "mode_label": mode_labels.get(mode, mode),
                "cleaned_count": cleaned_count,
                "freed_bytes": freed_bytes,
                "skipped_locked": skipped_locked,
                "vault_saved": len(vault_added),
                "time": _fmt_dt(now_ts),
                "ts": now_ts,
            }
            self.history.insert(0, hist_entry)
            self._save_history()

            return {
                "ok": True,
                "session_id": session_id,
                "mode": mode,
                "cleaned_count": cleaned_count,
                "freed_bytes": freed_bytes,
                "skipped_locked": skipped_locked,
                "vault_saved": len(vault_added),
                "message": f"Đã dọn an toàn {cleaned_count} tệp (giải phóng {freed_bytes / 1048576.0:.1f} MB) • {len(vault_added)} tệp đã bảo lưu trong Kho Khôi Phục!",
                "status": self.get_status(),
            }
        finally:
            self._busy = False

    def _prune_expired_vault(self) -> None:
        days = max(1, int(self.config.get("vault_retention_days") or 30))
        cutoff = time.time() - days * 86400
        kept = []
        changed = False
        for it in self.vault_items:
            if it.get("restored"):
                kept.append(it)
                continue
            vfp = VAULT_DIR / it.get("vault_rel_path", "")
            if float(it.get("deleted_at") or 0) < cutoff:
                try:
                    if vfp.exists():
                        vfp.unlink()
                except Exception:
                    pass
                changed = True
                continue
            if vfp.exists():
                kept.append(it)
            else:
                changed = True
        if changed:
            self.vault_items = kept
            self._save_vault_index()

    # =========================================================================
    # TIMESTAMPED DATA RECOVERY CENTER (DATE/TIME RANGE + SESSION ROLLBACK)
    # =========================================================================
    def search_recoverable_items(
        self,
        date_from: Optional[str] = None,   # ISO "YYYY-MM-DD" or "YYYY-MM-DDTHH:MM"
        date_to: Optional[str] = None,     # ISO "YYYY-MM-DD" or "YYYY-MM-DDTHH:MM"
        drive: Optional[str] = None,
        source: str = "all",               # all | vault | recycle_bin
        query: str = "",
        include_restored: bool = False,
    ) -> dict[str, Any]:
        """Search recoverable deleted files across HyperClean Vault AND Windows Recycle Bin by exact Date/Time window!"""
        def _parse_bound(s: Optional[str], end_of_day: bool = False) -> Optional[float]:
            raw = (s or "").strip()
            if not raw:
                return None
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    dt = datetime.datetime.strptime(raw, fmt)
                    if fmt == "%Y-%m-%d" and end_of_day:
                        dt = dt.replace(hour=23, minute=59, second=59)
                    return dt.timestamp()
                except Exception:
                    continue
            return None

        ts_from = _parse_bound(date_from, end_of_day=False)
        ts_to = _parse_bound(date_to, end_of_day=True)
        q_low = (query or "").strip().lower()
        dr_norm = (drive or "").strip().upper()

        combined: list[dict[str, Any]] = []
        if source in ("all", "vault"):
            for it in self.vault_items:
                if not include_restored and it.get("restored"):
                    continue
                vfp = VAULT_DIR / it.get("vault_rel_path", "")
                if not it.get("restored") and not vfp.exists():
                    continue
                combined.append(it)

        if source in ("all", "recycle_bin"):
            combined.extend(scan_windows_recycle_bin([dr_norm] if dr_norm else None))

        filtered: list[dict[str, Any]] = []
        sessions_map: dict[str, dict[str, Any]] = {}
        for it in combined:
            ts = float(it.get("deleted_at") or 0.0)
            if ts_from is not None and ts < ts_from:
                continue
            if ts_to is not None and ts > ts_to:
                continue
            if dr_norm and (it.get("drive") or "").upper() != dr_norm:
                continue
            if q_low:
                hay = f"{it.get('filename', '')} {it.get('original_path', '')} {it.get('app', '')}".lower()
                if q_low not in hay:
                    continue
            filtered.append(it)
            sid = str(it.get("session_id") or "")
            if sid and not it.get("restored"):
                if sid not in sessions_map:
                    sessions_map[sid] = {
                        "session_id": sid,
                        "label": it.get("session_label") or sid,
                        "source": it.get("source"),
                        "count": 0,
                        "bytes": 0,
                        "ts": ts,
                        "time": it.get("deleted_time") or _fmt_dt(ts),
                    }
                sessions_map[sid]["count"] += 1
                sessions_map[sid]["bytes"] += int(it.get("size") or 0)

        filtered.sort(key=lambda x: float(x.get("deleted_at") or 0.0), reverse=True)
        sessions = sorted(sessions_map.values(), key=lambda x: x["ts"], reverse=True)
        return {
            "ok": True,
            "count": len(filtered),
            "total_bytes": sum(int(x.get("size") or 0) for x in filtered),
            "sessions": sessions[:30],
            "items": filtered[:500],
        }

    def restore_items_sync(
        self,
        item_ids: Optional[list[str]] = None,
        session_id: Optional[str] = None,
        target_dir: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        Restore 1 or many deleted files (OR rollback an entire cleanup session!) back to their
        exact original location (or a user-specified recovery folder).
        """
        id_set = set(item_ids or [])
        all_rec = self.search_recoverable_items(source="all", include_restored=False)["items"]
        to_restore: list[dict[str, Any]] = []
        for it in all_rec:
            if session_id and it.get("session_id") == session_id:
                to_restore.append(it)
            elif id_set and it.get("id") in id_set:
                to_restore.append(it)

        if not to_restore:
            raise RuntimeError("Không tìm thấy tệp nào khớp để khôi phục.")

        restored_paths: list[str] = []
        failed: list[str] = []
        vault_by_id = {x["id"]: x for x in self.vault_items}
        custom_dir = Path(target_dir.strip()) if (target_dir and target_dir.strip()) else None

        for it in to_restore:
            try:
                if it.get("source") == "recycle_bin":
                    src = Path(it["recycle_r_path"])
                    i_fp = Path(it.get("recycle_i_path") or "")
                else:
                    src = VAULT_DIR / it.get("vault_rel_path", "")
                    i_fp = None

                if not src.exists():
                    failed.append(f"{it.get('filename')}: tệp gốc không còn trong kho lưu")
                    continue

                if custom_dir:
                    custom_dir.mkdir(parents=True, exist_ok=True)
                    dest = custom_dir / it["filename"]
                else:
                    dest = Path(it["original_path"])
                    dest.parent.mkdir(parents=True, exist_ok=True)

                # Never overwrite an existing newer file at destination -> auto-suffix cleanly
                if dest.exists():
                    stem, suf = dest.stem, dest.suffix
                    idx = 1
                    while dest.exists():
                        dest = dest.with_name(f"{stem} (Khôi phục {idx}){suf}")
                        idx += 1

                shutil.move(str(src), str(dest))
                if i_fp and i_fp.exists():
                    try:
                        i_fp.unlink()
                    except Exception:
                        pass

                if it["id"] in vault_by_id:
                    vault_by_id[it["id"]]["restored"] = True
                    vault_by_id[it["id"]]["restored_at"] = _fmt_dt(time.time())
                    vault_by_id[it["id"]]["restored_to"] = str(dest)
                restored_paths.append(str(dest))
            except Exception as exc:
                failed.append(f"{it.get('filename')}: {exc}")

        self._save_vault_index()
        return {
            "ok": True,
            "restored_count": len(restored_paths),
            "failed_count": len(failed),
            "restored_paths": restored_paths,
            "failed": failed[:10],
            "message": f"✅ Đã khôi phục thành công {len(restored_paths)} tệp!" + (f" ({len(failed)} tệp lỗi)" if failed else ""),
        }

    def purge_vault_sync(self, item_ids: Optional[list[str]] = None) -> dict[str, Any]:
        """Permanently purge selected or all files from HyperClean Recovery Vault (explicit user confirmation)."""
        id_set = set(item_ids or [])
        removed = 0
        freed = 0
        kept = []
        for it in self.vault_items:
            should_del = (not id_set) or (it.get("id") in id_set)
            if should_del and not it.get("restored"):
                vfp = VAULT_DIR / it.get("vault_rel_path", "")
                try:
                    if vfp.exists():
                        vfp.unlink()
                except Exception:
                    pass
                removed += 1
                freed += int(it.get("size") or 0)
            else:
                kept.append(it)
        self.vault_items = kept
        self._save_vault_index()
        # Clean empty session subdirs
        for sub in list(VAULT_DIR.iterdir()):
            if sub.is_dir():
                try:
                    if not any(sub.iterdir()):
                        sub.rmdir()
                except Exception:
                    pass
        return {"ok": True, "removed": removed, "freed_bytes": freed, "status": self.get_status()}

    # =========================================================================
    # BACKGROUND SCHEDULER (AUTO CLEAN + SCHEDULED CLEAN)
    # =========================================================================
    async def start_scheduler(self) -> None:
        if self._scheduler_task is None:
            self._scheduler_task = asyncio.create_task(self._scheduler_loop())

    async def stop_scheduler(self) -> None:
        if self._scheduler_task:
            self._scheduler_task.cancel()
            self._scheduler_task = None

    async def _scheduler_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(30.0)
            try:
                if self._busy:
                    continue
                now = datetime.datetime.now()
                now_ts = time.time()

                # 1. Scheduled Clean Check
                if self.config.get("schedule_enabled"):
                    t_str = str(self.config.get("schedule_time") or "22:00")
                    freq = str(self.config.get("schedule_freq") or "daily")
                    try:
                        hh, mm = [int(x) for x in t_str.split(":")[:2]]
                    except Exception:
                        hh, mm = 22, 0
                    due = (now.hour == hh and now.minute == mm)
                    if due and freq == "weekly":
                        due = now.weekday() == (int(self.config.get("schedule_weekday", 6)) % 7)
                    elif due and freq == "monthly":
                        due = now.day == max(1, min(28, int(self.config.get("schedule_day", 1))))
                    run_key = now.strftime("%Y-%m-%d %H:%M")
                    if due and self.config.get("last_schedule_run_key") != run_key:
                        self.config["last_schedule_run_key"] = run_key
                        self._save_config()
                        cats = list(self.config.get("schedule_categories") or ["win_temp", "browser_cache", "app_cache", "gpu_dev_cache", "logs_dumps"])
                        await loop.run_in_executor(None, self.scan_system_sync, self.config.get("selected_drives") or None, False, 150)
                        await loop.run_in_executor(None, self.clean_items_sync, "scheduled", cats, None, None, True, True)
                        continue

                # 2. Automatic Safe Clean Check
                if self.config.get("auto_enabled"):
                    interval_sec = max(600, int(self.config.get("auto_interval_minutes") or 60) * 60)
                    if (now_ts - float(self.config.get("last_auto_run_ts") or 0.0)) >= interval_sec:
                        self.config["last_auto_run_ts"] = now_ts
                        self._save_config()
                        scan = await loop.run_in_executor(None, self.scan_system_sync, self.config.get("selected_drives") or None, False, 150)
                        min_bytes = int(self.config.get("auto_min_junk_mb") or 200) * 1024 * 1024
                        low_gb = int(self.config.get("auto_low_disk_gb") or 15) * 1024 * 1024 * 1024
                        c_drive = next((d for d in scan.get("drives", []) if d["drive"] == "C:"), None)
                        low_disk = bool(c_drive and c_drive["free_bytes"] < low_gb)
                        if scan["safe_bytes"] >= min_bytes or (low_disk and scan["safe_bytes"] > 10 * 1024 * 1024):
                            await loop.run_in_executor(None, self.clean_items_sync, "auto", None, None, None, True, True)
            except asyncio.CancelledError:
                break
            except Exception:
                continue

"""
HyperDM Hardware-Adaptive Performance Engine (v3.0).
Automatically detects PC hardware (Total RAM, Available RAM, CPU cores, architecture)
with ZERO external dependencies (pure Windows ctypes GlobalMemoryStatusEx) and chooses
the optimal profile so HyperDM runs smoothly on EVERY PC — from 4 GB low-spec laptops
to 32+ GB high-end workstations:
  - "low"      (RAM <= 6 GB or CPU <= 4 threads): 6 HTTP threads, Whisper tiny-int8,
               60s idle AI RAM unload, 2-thread disk scan, low-spec UI (no heavy blur)
  - "balanced" (RAM 8..14 GB): 16 HTTP threads, Whisper base-int8, 180s idle AI unload
  - "high"     (RAM >= 16 GB and CPU >= 8 threads): 32 HTTP threads, max parallelism
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

from .config import DATA_DIR

HW_CONFIG_FILE = DATA_DIR / "hardware_profile.json"


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


PROFILES: dict[str, dict[str, Any]] = {
    "low": {
        "id": "low",
        "label": "🟢 Máy yếu / Tiết kiệm RAM (≤6GB RAM)",
        "default_connections": 6,
        "max_concurrent_downloads": 2,
        "whisper_model": "tiny",
        "whisper_threads": 2,
        "whisper_idle_unload_sec": 60,
        "cleaner_threads": 2,
        "guard_poll_sec": 0.45,
        "ui_low_spec": True,
        "lazy_ai_unload": True,
    },
    "balanced": {
        "id": "balanced",
        "label": "🔵 Máy trung bình / Cân bằng (8–12GB RAM)",
        "default_connections": 16,
        "max_concurrent_downloads": 3,
        "whisper_model": "base",
        "whisper_threads": 4,
        "whisper_idle_unload_sec": 180,
        "cleaner_threads": 4,
        "guard_poll_sec": 0.28,
        "ui_low_spec": False,
        "lazy_ai_unload": True,
    },
    "high": {
        "id": "high",
        "label": "🟣 Máy mạnh / Tối đa tốc độ (≥16GB RAM)",
        "default_connections": 32,
        "max_concurrent_downloads": 6,
        "whisper_model": "base",
        "whisper_threads": 6,
        "whisper_idle_unload_sec": 600,
        "cleaner_threads": 8,
        "guard_poll_sec": 0.22,
        "ui_low_spec": False,
        "lazy_ai_unload": False,
    },
}


def _read_ram_bytes() -> tuple[int, int, int]:
    """Return (total_bytes, avail_bytes, load_pct) on Windows or Linux/macOS."""
    if sys.platform == "win32":
        try:
            st = _MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.ullTotalPhys), int(st.ullAvailPhys), int(st.dwMemoryLoad)
        except Exception:
            pass
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_sz = os.sysconf("SC_PAGE_SIZE")
        total = int(pages * page_sz)
        return total, total // 2, 50
    except Exception:
        return 8 * 1024**3, 4 * 1024**3, 50


def detect_hardware_specs() -> dict[str, Any]:
    total_b, avail_b, mem_load = _read_ram_bytes()
    total_gb = round(total_b / (1024**3), 1)
    avail_gb = round(avail_b / (1024**3), 1)
    cpu_cores = int(os.cpu_count() or 4)

    if total_gb <= 6.5 or cpu_cores <= 4:
        recommended = "low"
    elif total_gb >= 15.0 and cpu_cores >= 8:
        recommended = "high"
    else:
        recommended = "balanced"

    return {
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine() or "AMD64",
        "cpu_cores": cpu_cores,
        "ram_total_gb": total_gb,
        "ram_avail_gb": avail_gb,
        "ram_load_pct": mem_load,
        "recommended_mode": recommended,
    }


def get_saved_mode() -> str:
    if HW_CONFIG_FILE.is_file():
        try:
            mode = str(json.loads(HW_CONFIG_FILE.read_text(encoding="utf-8")).get("mode") or "auto").lower()
            if mode in ("auto", "low", "balanced", "high"):
                return mode
        except Exception:
            pass
    return "auto"


def set_hardware_mode(mode: str) -> dict[str, Any]:
    m = (mode or "auto").strip().lower()
    if m not in ("auto", "low", "balanced", "high"):
        raise ValueError("Chế độ phần cứng phải là: auto, low, balanced hoặc high.")
    HW_CONFIG_FILE.write_text(json.dumps({"mode": m}, indent=2), encoding="utf-8")
    return get_hardware_status()


def get_active_profile() -> dict[str, Any]:
    specs = detect_hardware_specs()
    saved = get_saved_mode()
    eff_id = specs["recommended_mode"] if saved == "auto" else saved
    return dict(PROFILES.get(eff_id, PROFILES["balanced"]))


def get_hardware_status() -> dict[str, Any]:
    specs = detect_hardware_specs()
    saved = get_saved_mode()
    eff_id = specs["recommended_mode"] if saved == "auto" else saved
    return {
        "mode_setting": saved,
        "active_mode": eff_id,
        "specs": specs,
        "profile": dict(PROFILES.get(eff_id, PROFILES["balanced"])),
        "available_profiles": {k: v["label"] for k, v in PROFILES.items()},
    }

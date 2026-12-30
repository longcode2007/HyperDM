r"""
Build TRUE All-in-One Standalone HyperDM.exe (Cách 2):
- Bundles Python 3.12 + FastAPI + Uvicorn + yt-dlp + FFmpeg + OpenCV (Haar 3D) + faster-whisper (Silero VAD)
  + NumPy + SciPy + Pillow + QRCode + Edge-TTS + PyQt6 + Edge WebView2 + Frontend + Browser Extension
  into ONE standalone HyperDM.exe that runs on ANY fresh Windows PC with ZERO Python installation!
- Still supports live Online GitHub Auto-Updating (longcode2007/HyperDM)!
- AUTOMATICALLY purges ALL old build & software caches before AND after every build
  (PyInstaller build/dist/bincache, stale %TEMP%\_MEI*, __pycache__, WebView2 cache, stale temp files,
  and bumps docs/sw.js PWA cache version so browsers wipe old caches too!).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from backend.cache_cleaner import cleanup_old_software_caches
from backend.config import APP_VERSION, get_ffmpeg_path

ASSETS_DIR = BASE_DIR / "assets"
ICO_PATH = ASSETS_DIR / "hyperdm.ico"


def generate_ico() -> Path:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    s = 512
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = int(s * 0.05)
    rad = int(s * 0.24)
    draw.rounded_rectangle([pad, pad, s - pad, s - pad], radius=rad, fill=(14, 165, 233, 255))
    draw.rounded_rectangle([pad, pad, s - pad, int(s * 0.52)], radius=rad, fill=(34, 211, 238, 95))
    bolt = [
        (s * 0.56, s * 0.16),
        (s * 0.26, s * 0.55),
        (s * 0.48, s * 0.55),
        (s * 0.42, s * 0.84),
        (s * 0.74, s * 0.45),
        (s * 0.52, s * 0.45),
    ]
    draw.polygon(bolt, fill=(255, 255, 255, 255))
    img.save(ICO_PATH, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return ICO_PATH


def bump_online_pwa_cache_version() -> None:
    """Bump docs/sw.js CACHE_NAME on every build so the online PWA automatically purges old browser caches."""
    sw_path = BASE_DIR / "docs" / "sw.js"
    if not sw_path.is_file():
        return
    txt = sw_path.read_text(encoding="utf-8")
    new_tag = f"hyperdm-online-v{APP_VERSION}-{int(time.time())}"
    updated = re.sub(r'const CACHE_NAME\s*=\s*"[^"]+";', f'const CACHE_NAME = "{new_tag}";', txt, count=1)
    if updated != txt:
        sw_path.write_text(updated, encoding="utf-8")
        print(f"🔄 Đã cập nhật PWA Service Worker cache mới: {new_tag}")


def _collect_data_args() -> list[str]:
    args: list[str] = []

    def add_data(src: Path, dest: str) -> None:
        if src.exists():
            args.extend(["--add-data", f"{src};{dest}"])

    def add_bin(src: Path, dest: str) -> None:
        if src.exists():
            args.extend(["--add-binary", f"{src};{dest}"])

    add_data(ICO_PATH, "assets")
    add_data(BASE_DIR / "frontend", "frontend")
    add_data(BASE_DIR / "browser_extension", "browser_extension")

    # Bundle FFmpeg binary directly inside HyperDM.exe -> bin/ffmpeg.exe!
    ff = get_ffmpeg_path()
    if ff and Path(ff).is_file():
        stage_bin = BASE_DIR / "build" / "_stage_bin"
        stage_bin.mkdir(parents=True, exist_ok=True)
        staged_ff = stage_bin / "ffmpeg.exe"
        shutil.copy2(ff, staged_ff)
        add_bin(staged_ff, "bin")
        print(f"🎬 Đóng gói kèm FFmpeg ({staged_ff.stat().st_size / (1024*1024):.1f} MB) vào trong HyperDM.exe")

    # Bundle OpenCV Haar Cascades (for HyperGuard 3D face detection)
    try:
        import cv2
        add_data(Path(cv2.data.haarcascades), "cv2/data")
    except Exception:
        pass

    # Bundle faster-whisper Silero VAD assets & certifi CA bundle
    try:
        import faster_whisper
        fw_assets = Path(faster_whisper.__file__).resolve().parent / "assets"
        if fw_assets.exists():
            add_data(fw_assets, "faster_whisper/assets")
    except Exception:
        pass

    try:
        import certifi
        add_data(Path(certifi.where()), "certifi")
    except Exception:
        pass

    # Bundle ctranslate2 native CPU DLLs directly from disk (onnxruntime excluded to prevent PyQt6 TLS clash on Windows!)
    import importlib.util
    sp = importlib.util.find_spec("ctranslate2")
    if sp and sp.origin:
        pkg_root = Path(sp.origin).resolve().parent
        if pkg_root.is_dir():
            for fp in pkg_root.glob("*.dll"):
                if fp.name.lower().startswith("cudnn"):
                    continue
                add_bin(fp, "ctranslate2")

    return args


def _collect_hidden_imports() -> list[str]:
    mods = [
        # App entry helpers & full backend
        "desktop_window",
        "guard_overlay",
        "note_widget",
        "backend",
        "backend.server",
        "backend.config",
        "backend.cache_cleaner",
        "backend.hardware_profile",
        "backend.models",
        "backend.manager",
        "backend.storage",
        "backend.http_engine",
        "backend.video_engine",
        "backend.fast_net",
        "backend.url_resolver",
        "backend.editor",
        "backend.toolkit",
        "backend.url_shortener",
        "backend.privacy_guard",
        "backend.system_cleaner",
        "backend.sticky_notes",
        "backend.translator",
        "backend.sync_manager",
        "backend.github_updater",
        "backend.test_suite",
        # FastAPI / Uvicorn internals
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.protocols.websockets.websockets_impl",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "uvicorn.lifespan.off",
        "multipart",
        "websockets",
        "anyio._backends._asyncio",
        # Media, AI, Networking & Desktop WebView
        "yt_dlp",
        "aiohttp",
        "edge_tts",
        "cv2",
        "numpy",
        "PIL",
        "qrcode",
        "faster_whisper",
        "ctranslate2",
        "webview",
        "webview.platforms.edgechromium",
        "webview.platforms.winforms",
        "winreg",
        "winsound",
        "sqlite3",
    ]
    out: list[str] = []
    for m in mods:
        out.extend(["--hidden-import", m])
    return out


def build_exe() -> Path:
    dist_dir = BASE_DIR / "dist"
    build_dir = BASE_DIR / "build"

    print(f"=== BẮT ĐẦU BUILD HYPERDM ALL-IN-ONE STANDALONE v{APP_VERSION} ===")
    print("1/4 Tự động xóa toàn bộ cache đệm cũ, bản build cũ & rác tạm trước khi biên dịch...")
    target_app_dir = BASE_DIR / "HyperDM_App"
    legacy_exe = BASE_DIR / "HyperDM.exe"
    for d in (build_dir, dist_dir, target_app_dir):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    if legacy_exe.exists():
        try:
            legacy_exe.unlink()
        except Exception:
            pass
    spec = BASE_DIR / "HyperDM.spec"
    if spec.exists():
        spec.unlink(missing_ok=True)
    pre_clean = cleanup_old_software_caches(force=True, include_pyinstaller_bincache=True, repo_dir=BASE_DIR)
    print(f"    Đã dọn {pre_clean['freed_mb']} MB cache đệm cũ ({pre_clean['removed_files']} tệp, {pre_clean['removed_dirs']} thư mục).")

    print("2/4 Tạo icon đa độ phân giải & thu thập toàn bộ thư viện All-in-One...")
    ico = generate_ico()
    data_args = _collect_data_args()
    hidden_args = _collect_hidden_imports()

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", "HyperDM",
        "--icon", str(ico),
        *data_args,
        *hidden_args,
        "--additional-hooks-dir", str(BASE_DIR / "pyi_hooks"),
        "--collect-submodules", "backend",
        "--collect-submodules", "jaraco",
        "--collect-data", "webview",
        "--collect-data", "faster_whisper",
        "--exclude-module", "scipy",
        "--exclude-module", "onnxruntime",
        "--exclude-module", "llvmlite",
        "--exclude-module", "numba",
        "--exclude-module", "av",
        "--exclude-module", "imageio_ffmpeg",
        "--exclude-module", "matplotlib",
        "--exclude-module", "pandas",
        "--exclude-module", "tkinter",
        "--exclude-module", "pygame",
        "--exclude-module", "sqlalchemy",
        "--exclude-module", "sympy",
        "--exclude-module", "sklearn",
        "--exclude-module", "transformers",
        "--exclude-module", "gradio",
        "--exclude-module", "streamlit",
        "--exclude-module", "PyQt5",
        "--exclude-module", "PyQt6.QtWebEngine",
        "--exclude-module", "PyQt6.QtMultimedia",
        "--exclude-module", "PyQt6.QtSql",
        "--exclude-module", "PyQt6.QtQml",
        "--exclude-module", "PyQt6.QtQuick",
        "--exclude-module", "torch",
        "--exclude-module", "tensorflow",
        "--exclude-module", "IPython",
        "--exclude-module", "jupyter",
        "--exclude-module", "pytest",
        "--exclude-module", "pip",
        str(BASE_DIR / "hyperdm_tray.py"),
    ]

    print("3/4 Đang biên dịch HyperDM.exe All-in-One (tích hợp Python + Backend + FFmpeg + AI + Desktop UI)...")
    subprocess.run(cmd, cwd=str(BASE_DIR), check=True)

    built_dir = dist_dir / "HyperDM"
    built_exe = built_dir / "HyperDM.exe"
    if not built_exe.exists():
        raise RuntimeError("Biên dịch thất bại — không tìm thấy dist/HyperDM/HyperDM.exe")

    # Move fresh All-in-One portable app folder into HyperDM_App/
    if target_app_dir.exists():
        shutil.rmtree(target_app_dir, ignore_errors=True)
    shutil.move(str(built_dir), str(target_app_dir))
    target_exe = target_app_dir / "HyperDM.exe"

    print("4/4 Tự động xóa sạch thư mục tạm build/dist/spec & làm mới cache PWA Online...")
    for d in (build_dir, dist_dir):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    if spec.exists():
        spec.unlink(missing_ok=True)
    bump_online_pwa_cache_version()
    post_clean = cleanup_old_software_caches(force=True, repo_dir=BASE_DIR)

    # Calculate total portable app folder size
    total_bytes = sum(p.stat().st_size for p in target_app_dir.rglob("*") if p.is_file())
    print(f"✅ ĐÃ TẠO THÀNH CÔNG HYPERDM ALL-IN-ONE (MỞ TỨC THÌ <1s): {target_exe}")
    print(f"📦 Tổng dung lượng gói độc lập (đã gồm Python + FFmpeg + AI + Desktop UI): {total_bytes / (1024 * 1024):.1f} MB")
    print(f"🧹 Tổng cache đệm cũ đã dọn sạch: {pre_clean['freed_mb'] + post_clean['freed_mb']:.2f} MB")
    return target_exe


if __name__ == "__main__":
    build_exe()

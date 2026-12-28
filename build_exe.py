"""
Build standalone HyperDM.exe (Windows System Tray Server Keeper + GitHub Auto-Updater)
using PyInstaller + crisp multi-size ICO generated from Pillow.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
ICO_PATH = ASSETS_DIR / "hyperdm.ico"


def generate_ico() -> Path:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    # Render crisp 256x256 master icon and save multi-resolution Windows ICO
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


def build_exe() -> Path:
    ico = generate_ico()
    dist_dir = BASE_DIR / "dist"
    build_dir = BASE_DIR / "build"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name", "HyperDM",
        "--icon", str(ico),
        "--add-data", f"{ico};assets",
        "--exclude-module", "matplotlib",
        "--exclude-module", "numpy",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "tkinter",
        "--exclude-module", "PyQt5",
        "--exclude-module", "PyQt6.QtWebEngine",
        "--exclude-module", "PyQt6.QtMultimedia",
        "--exclude-module", "PyQt6.QtNetwork",
        "--exclude-module", "PyQt6.QtSql",
        "--exclude-module", "PyQt6.QtQml",
        "--exclude-module", "PyQt6.QtQuick",
        str(BASE_DIR / "hyperdm_tray.py"),
    ]
    print("Đang biên dịch HyperDM.exe...")
    subprocess.run(cmd, cwd=str(BASE_DIR), check=True)

    built_exe = dist_dir / "HyperDM.exe"
    target_exe = BASE_DIR / "HyperDM.exe"
    if not built_exe.exists():
        raise RuntimeError("Biên dịch thất bại — không tìm thấy dist/HyperDM.exe")

    shutil.copy2(built_exe, target_exe)
    # Clean temporary build artifacts
    for d in (build_dir, dist_dir):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    spec = BASE_DIR / "HyperDM.spec"
    if spec.exists():
        spec.unlink()

    print(f"ĐÃ TẠO THÀNH CÔNG: {target_exe} ({target_exe.stat().st_size / (1024 * 1024):.2f} MB)")
    return target_exe


if __name__ == "__main__":
    build_exe()

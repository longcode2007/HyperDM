"""
HyperDM Native Windows Desktop Window (Edge WebView2 — no web browser, no address bar).
Launched and managed by HyperDM.exe (System Tray Server Keeper).
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from pathlib import Path

import webview

WINDOW_TITLE = "HyperDM — Trình Quản Lý Tải Xuống Siêu Tốc"
BASE_DIR = Path(__file__).resolve().parent
ICO_PATH = BASE_DIR / "assets" / "hyperdm.ico"


def _set_app_user_model_id() -> None:
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HyperDM.Desktop.App.1")
    except Exception:
        pass


def _apply_window_icon_async() -> None:
    if not ICO_PATH.exists():
        return
    user32 = ctypes.windll.user32
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x00000010
    LR_DEFAULTSIZE = 0x00000040
    WM_SETICON = 0x0080
    ICON_SMALL = 0
    ICON_BIG = 1

    hicon_big = user32.LoadImageW(None, str(ICO_PATH), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
    hicon_small = user32.LoadImageW(None, str(ICO_PATH), IMAGE_ICON, 16, 16, LR_LOADFROMFILE | LR_DEFAULTSIZE)

    for _ in range(40):
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            if hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
            if hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
            break
        time.sleep(0.15)


def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"
    _set_app_user_model_id()

    threading.Thread(target=_apply_window_icon_async, daemon=True).start()

    webview.create_window(
        title=WINDOW_TITLE,
        url=url,
        width=1240,
        height=760,
        min_size=(900, 560),
        background_color="#0b101a",
        text_select=True,
    )
    webview.start(gui="edgechromium", private_mode=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""
HyperDM.exe — All-in-One Standalone Native Windows App + System Tray Server + GitHub Auto-Updater + Auto Cache Cleaner.
- 100% SELF-CONTAINED: bundles Python, FastAPI, yt-dlp, FFmpeg, OpenCV, faster-whisper, PyQt6 & Edge WebView2
  inside ONE HyperDM.exe — runs cleanly on ANY fresh Windows PC with ZERO Python installation required!
- Supports --hidden (silent Windows Startup in System Tray), --online (GitHub Pages App),
  --run-window (native Edge WebView2 window), and --run-overlay (HyperGuard full-screen shield).
- Automatic Online GitHub Updater (longcode2007/HyperDM): checks on startup & every 15 min,
  applies updates seamlessly and automatically purges old software caches (_MEI*, WebView2 cache, __pycache__, temp).
"""
from __future__ import annotations

import atexit
import ctypes
import glob
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import winreg
import zipfile
from pathlib import Path

GITHUB_REPO = "longcode2007/HyperDM"
GITHUB_BRANCH = "main"
GITHUB_ZIP_URL = f"https://github.com/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"
DEFAULT_PORT = 8765
WINDOW_TITLE = "HyperDM — Trình Quản Lý Tải Xuống Siêu Tốc"
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_REG_NAME = "HyperDM"

IS_FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
DATA_DIR = Path.home() / ".hyperdm"
DATA_DIR.mkdir(parents=True, exist_ok=True)
LIVE_UPDATE_DIR = DATA_DIR / "live_update"
BACKEND_DIR = APP_DIR / "backend"
RESTART_SIGNAL = DATA_DIR / ".hyperdm_restart"
LEGACY_RESTART_SIGNAL = APP_DIR / ".hyperdm_restart"
SHOW_SIGNAL = DATA_DIR / ".hyperdm_show"
LOG_FILE = DATA_DIR / "server_daemon.log"


def _setup_live_override_syspath() -> None:
    """In frozen All-in-One mode, prefer live GitHub-updated backend/ if present and valid."""
    if not IS_FROZEN:
        if str(APP_DIR) not in sys.path:
            sys.path.insert(0, str(APP_DIR))
        return
    for candidate in (APP_DIR, APP_DIR.parent):
        if (candidate / "backend" / "server.py").is_file():
            if str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))
            return
    if (LIVE_UPDATE_DIR / "backend" / "server.py").is_file():
        if str(LIVE_UPDATE_DIR) not in sys.path:
            sys.path.insert(0, str(LIVE_UPDATE_DIR))


def _dispatch_submodes() -> int | None:
    """
    Handle helper child modes inside the single All-in-One HyperDM.exe:
      --run-window <url>      -> Native Edge WebView2 Desktop App Window
      --run-overlay <args...> -> HyperGuard Full-Screen Anti-Peek Overlay
    Returns exit code if handled, else None to continue as main Tray App.
    """
    if "--run-window" in sys.argv:
        idx = sys.argv.index("--run-window")
        url = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else f"http://127.0.0.1:{DEFAULT_PORT}"
        _setup_live_override_syspath()
        sys.argv = [sys.argv[0], url]
        import desktop_window
        return int(desktop_window.main() or 0)

    if "--run-overlay" in sys.argv:
        idx = sys.argv.index("--run-overlay")
        rest = sys.argv[idx + 1 :]
        _setup_live_override_syspath()
        sys.argv = [sys.argv[0], *rest]
        import guard_overlay
        return int(guard_overlay.main() or 0)

    if "--run-note" in sys.argv:
        idx = sys.argv.index("--run-note")
        rest = sys.argv[idx + 1 :]
        _setup_live_override_syspath()
        sys.argv = [sys.argv[0], *rest]
        import note_widget
        return int(note_widget.main() or 0)

    return None


def find_python_exe() -> str:
    if not IS_FROZEN:
        return sys.executable
    for candidate in ("python", "python3"):
        found = shutil.which(candidate)
        if found and "WindowsApps" not in found:
            return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local_app, "Programs", "Python", "Python3*", "python.exe"),
        r"C:\Python3*\python.exe",
        r"C:\Program Files\Python3*\python.exe",
    ]
    for pat in patterns:
        matches = sorted(glob.glob(pat), reverse=True)
        if matches:
            return matches[0]
    return sys.executable


def is_port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_for_server(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_port_open(port):
            return True
        time.sleep(0.2)
    return False


def http_json(url: str, method: str = "GET", timeout: int = 12) -> dict:
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "HyperDM-Desktop/2.15"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def focus_existing_desktop_window() -> bool:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def is_windows_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, STARTUP_REG_NAME)
            return bool(val)
    except Exception:
        return False


def set_windows_startup(enabled: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            if IS_FROZEN:
                cmd = f'"{sys.executable}" --hidden'
            else:
                pyw = Path(sys.executable).with_name("pythonw.exe")
                py_bin = str(pyw) if pyw.is_file() else sys.executable
                cmd = f'"{py_bin}" "{Path(__file__).resolve()}" --hidden'
            winreg.SetValueEx(key, STARTUP_REG_NAME, 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, STARTUP_REG_NAME)
            except FileNotFoundError:
                pass


def _snapshot_backend_mtimes() -> dict[str, float]:
    snap: dict[str, float] = {}
    if not BACKEND_DIR.exists():
        return snap
    for p in BACKEND_DIR.rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        try:
            snap[str(p)] = p.stat().st_mtime
        except Exception:
            continue
    return snap


class DesktopWindowManager:
    """Opens and manages the native Windows WebView2 Desktop App Window (zero web browser, zero Python needed)."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def show_or_launch(self) -> None:
        if focus_existing_desktop_window():
            return
        with self._lock:
            if self.proc and self.proc.poll() is None:
                focus_existing_desktop_window()
                return
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if IS_FROZEN:
                cmd = [sys.executable, "--run-window", self.url]
                cwd = str(APP_DIR)
            else:
                script = APP_DIR / "desktop_window.py"
                if not script.exists():
                    return
                cmd = [sys.executable, str(script), self.url]
                cwd = str(APP_DIR)
            self.proc = subprocess.Popen(cmd, cwd=cwd, creationflags=creationflags)

    def close(self) -> None:
        with self._lock:
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.terminate()
                    self.proc.wait(timeout=3)
                except Exception:
                    try:
                        self.proc.kill()
                    except Exception:
                        pass
            self.proc = None


class EmbeddedServerKeeper:
    """
    Runs FastAPI uvicorn IN-PROCESS inside the frozen All-in-One HyperDM.exe (zero external Python needed!)
    OR as a supervised subprocess in dev/source mode.
    """

    def __init__(self, port: int = DEFAULT_PORT, on_self_restart=None) -> None:
        self.port = port
        self.on_self_restart = on_self_restart
        self.proc: subprocess.Popen | None = None
        self._uvicorn_server = None
        self._uvicorn_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._last_snap = _snapshot_backend_mtimes()
        self._log_fh = None

    def _clear_restart_signals(self) -> bool:
        found = False
        for fp in (RESTART_SIGNAL, LEGACY_RESTART_SIGNAL):
            if fp.exists():
                found = True
                try:
                    fp.unlink()
                except Exception:
                    pass
        return found

    def _start_embedded(self) -> None:
        def _run() -> None:
            try:
                _setup_live_override_syspath()
                import asyncio
                import uvicorn
                from backend.server import app as fastapi_app

                cfg = uvicorn.Config(
                    fastapi_app,
                    host="127.0.0.1",
                    port=self.port,
                    log_config=None,
                    access_log=False,
                    loop="asyncio",
                )
                srv = uvicorn.Server(cfg)
                srv.install_signal_handlers = lambda: None  # safe in non-main thread
                self._uvicorn_server = srv
                asyncio.run(srv.serve())
            except Exception:
                import traceback
                try:
                    with open(LOG_FILE, "a", encoding="utf-8") as lf:
                        lf.write(f"[EmbeddedServer Error] {time.strftime('%Y-%m-%d %H:%M:%S')}:\n{traceback.format_exc()}\n")
                except Exception:
                    pass

        self._uvicorn_thread = threading.Thread(target=_run, daemon=True)
        self._uvicorn_thread.start()

    def _spawn_subprocess(self) -> None:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._log_fh = open(LOG_FILE, "a", encoding="utf-8")
        except Exception:
            self._log_fh = subprocess.DEVNULL
        cmd = [
            find_python_exe(),
            "-m",
            "uvicorn",
            "backend.server:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--log-level",
            "warning",
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(APP_DIR),
            stdout=self._log_fh,
            stderr=self._log_fh,
            creationflags=creationflags,
        )

    def _terminate_subprocess(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=4)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None
        if self._log_fh and self._log_fh is not subprocess.DEVNULL:
            try:
                self._log_fh.close()
            except Exception:
                pass
            self._log_fh = None

    def start(self) -> None:
        self._clear_restart_signals()
        with self._lock:
            if not is_port_open(self.port):
                if IS_FROZEN:
                    self._start_embedded()
                else:
                    self._spawn_subprocess()
        threading.Thread(target=self._watch_loop, daemon=True).start()

    def restart(self) -> None:
        if IS_FROZEN:
            # In frozen mode, cleanly re-exec HyperDM.exe so Python reloads updated GitHub modules & cleans old caches!
            if self.on_self_restart:
                self.on_self_restart()
            return
        with self._lock:
            self._terminate_subprocess()
            self._last_snap = _snapshot_backend_mtimes()
            if not self._stop.is_set():
                self._spawn_subprocess()
                wait_for_server(self.port, timeout=10.0)

    def _watch_loop(self) -> None:
        while not self._stop.is_set():
            time.sleep(2.0)
            if self._stop.is_set():
                break
            restart_requested = self._clear_restart_signals()
            if IS_FROZEN:
                if restart_requested:
                    self.restart()
                    return
                continue
            cur_snap = _snapshot_backend_mtimes()
            code_changed = cur_snap != self._last_snap
            crashed = self.proc is not None and self.proc.poll() is not None
            if restart_requested or code_changed or crashed:
                self._last_snap = cur_snap
                self.restart()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            if self._uvicorn_server is not None:
                try:
                    self._uvicorn_server.should_exit = True
                except Exception:
                    pass
                self._uvicorn_server = None
            self._terminate_subprocess()


def resolve_icon_path() -> str:
    candidates = [
        APP_DIR / "assets" / "hyperdm.ico",
        APP_DIR / "browser_extension" / "icons" / "icon128.png",
    ]
    if IS_FROZEN and hasattr(sys, "_MEIPASS"):
        meipass = Path(sys._MEIPASS)
        candidates.insert(0, meipass / "assets" / "hyperdm.ico")
        candidates.insert(1, meipass / "browser_extension" / "icons" / "icon128.png")
    for p in candidates:
        if p.exists():
            return str(p)
    return ""


def acquire_single_instance_mutex() -> tuple[bool, int | None]:
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, "Local\\HyperDM_ServerKeeper_SingleInstance_v1")
    ERROR_ALREADY_EXISTS = 183
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return False, mutex
    return True, mutex


def _compute_build_stamp() -> str:
    try:
        _setup_live_override_syspath()
        from backend.config import APP_VERSION
    except Exception:
        APP_VERSION = "2.15.0"
    exe_mtime = 0
    try:
        exe_mtime = int(Path(sys.executable if IS_FROZEN else __file__).stat().st_mtime)
    except Exception:
        pass
    commit_sha = ""
    cm = DATA_DIR / ".hyperdm_commit"
    if cm.is_file():
        try:
            commit_sha = cm.read_text(encoding="utf-8").strip()[:10]
        except Exception:
            pass
    return f"{APP_VERSION}-{exe_mtime}-{commit_sha}"


def main() -> int:
    # Ensure stdout/stderr are valid file streams in PyInstaller --windowed mode (prevents NoneType .isatty()/.write() crashes!)
    if sys.stdout is None or sys.stderr is None:
        try:
            _lf = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        except Exception:
            _lf = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = _lf
        if sys.stderr is None:
            sys.stderr = _lf

    # 1. Dispatch internal child modes (--run-window / --run-overlay) BEFORE single-instance mutex!
    sub_rc = _dispatch_submodes()
    if sub_rc is not None:
        return sub_rc

    hidden = any(f in sys.argv for f in ("--hidden", "--tray", "--silent"))
    online_mode = "--online" in sys.argv
    minimized = hidden or "--minimized" in sys.argv or "--no-open" in sys.argv
    restarted_wait = "--restarted" in sys.argv
    url = f"http://127.0.0.1:{DEFAULT_PORT}"
    win_url = "https://longcode2007.github.io/HyperDM/" if online_mode else url

    if restarted_wait:
        # Wait briefly for previous process to release mutex & port 8765
        for _ in range(25):
            if not is_port_open(DEFAULT_PORT):
                break
            time.sleep(0.2)

    is_primary, mutex_handle = acquire_single_instance_mutex()
    if not is_primary:
        if not minimized:
            if not focus_existing_desktop_window():
                try:
                    SHOW_SIGNAL.write_text(str(time.time()), encoding="utf-8")
                except Exception:
                    pass
        return 0

    # 2. Automatic Old-Cache Cleanup whenever a new build / GitHub update launches!
    cache_cleaned_info = None
    try:
        _setup_live_override_syspath()
        from backend.cache_cleaner import cleanup_if_version_changed
        cache_cleaned_info = cleanup_if_version_changed(_compute_build_stamp())
    except Exception:
        pass

    from PyQt6.QtCore import QObject, QTimer, pyqtSignal
    from PyQt6.QtGui import QAction, QIcon
    from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    class TrayBridge(QObject):
        notify = pyqtSignal(str, str)
        status_changed = pyqtSignal(str)
        self_restart_requested = pyqtSignal()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("HyperDM")

    bridge = TrayBridge()
    desktop_win = DesktopWindowManager(win_url)
    keeper = EmbeddedServerKeeper(DEFAULT_PORT, on_self_restart=lambda: bridge.self_restart_requested.emit())
    atexit.register(lambda: (desktop_win.close(), keeper.stop()))
    keeper.start()
    wait_for_server(DEFAULT_PORT, timeout=14.0)

    if not minimized:
        desktop_win.show_or_launch()

    icon_path = resolve_icon_path()
    tray_icon = QIcon(icon_path) if icon_path else QIcon()

    tray = QSystemTrayIcon(tray_icon, app)
    tray.setToolTip("HyperDM All-in-One — Ứng dụng Desktop & Server nền (:8765)")

    menu = QMenu()
    act_status = QAction("⚡ Server: Đang khởi động...", menu)
    act_status.setEnabled(False)
    menu.addAction(act_status)
    menu.addSeparator()

    act_open = QAction("⚡ Mở ứng dụng HyperDM", menu)
    act_open.triggered.connect(desktop_win.show_or_launch)
    menu.addAction(act_open)

    act_note = QAction("📝 Bật / Tắt Bảng Giấy Note Desktop", menu)
    act_note.triggered.connect(lambda: threading.Thread(target=lambda: http_json(f"{url}/api/notes/widget/toggle", method="POST", timeout=5), daemon=True).start())
    menu.addAction(act_note)

    act_update = QAction("⬇️ Kiểm tra & Cập nhật từ GitHub", menu)
    menu.addAction(act_update)

    act_clean_cache = QAction("🧹 Dọn cache đệm cũ của HyperDM", menu)
    menu.addAction(act_clean_cache)

    act_restart = QAction("🔄 Khởi động lại Server", menu)
    menu.addAction(act_restart)

    act_online = QAction("🌐 Mở HyperDM Online (GitHub Pages)", menu)
    act_online.triggered.connect(lambda: os.startfile("https://longcode2007.github.io/HyperDM/"))
    menu.addAction(act_online)

    act_folder = QAction("📂 Mở thư mục HyperDM", menu)
    act_folder.triggered.connect(lambda: os.startfile(str(APP_DIR)))
    menu.addAction(act_folder)

    menu.addSeparator()

    act_startup = QAction("🚀 Tự động khởi động ẩn cùng Windows", menu)
    act_startup.setCheckable(True)
    act_startup.setChecked(is_windows_startup_enabled())
    menu.aboutToShow.connect(lambda: act_startup.setChecked(is_windows_startup_enabled()))

    def _toggle_startup(checked: bool) -> None:
        try:
            set_windows_startup(checked)
            bridge.notify.emit(
                "HyperDM",
                "Đã bật tự khởi động ẩn cùng Windows!" if checked else "Đã tắt khởi động cùng Windows.",
            )
        except Exception as exc:
            bridge.notify.emit("HyperDM — Lỗi", str(exc))

    act_startup.triggered.connect(_toggle_startup)
    menu.addAction(act_startup)

    menu.addSeparator()

    act_quit = QAction("❌ Thoát hoàn toàn HyperDM", menu)

    def _quit_all() -> None:
        tray.hide()
        desktop_win.close()
        keeper.stop()
        app.quit()

    def _do_self_restart() -> None:
        tray.hide()
        desktop_win.close()
        keeper.stop()
        try:
            if mutex_handle:
                ctypes.windll.kernel32.CloseHandle(mutex_handle)
        except Exception:
            pass
        args = [sys.executable, "--hidden", "--restarted"] if IS_FROZEN else [sys.executable, str(Path(__file__).resolve()), "--hidden", "--restarted"]
        subprocess.Popen(args, cwd=str(APP_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        app.quit()

    bridge.self_restart_requested.connect(_do_self_restart)
    act_quit.triggered.connect(_quit_all)
    menu.addAction(act_quit)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: desktop_win.show_or_launch()
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick, QSystemTrayIcon.ActivationReason.Trigger)
        else None
    )

    bridge.notify.connect(
        lambda title, msg: tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Information, 4000)
    )
    bridge.status_changed.connect(lambda txt: (act_status.setText(txt), tray.setToolTip(txt)))

    def check_show_signal() -> None:
        if SHOW_SIGNAL.exists():
            try:
                SHOW_SIGNAL.unlink()
            except Exception:
                pass
            desktop_win.show_or_launch()

    show_timer = QTimer()
    show_timer.timeout.connect(check_show_signal)
    show_timer.start(350)

    def refresh_status() -> None:
        def _worker() -> None:
            try:
                h = http_json(f"{url}/api/health", timeout=3)
                ver = h.get("version", "")
                act = h.get("active_tasks", 0)
                tag = "All-in-One" if IS_FROZEN else "Dev"
                bridge.status_changed.emit(f"⚡ HyperDM v{ver} ({tag}) • :8765 ({act} đang tải)")
            except Exception:
                bridge.status_changed.emit("⚠️ HyperDM Server đang khởi động lại...")

        threading.Thread(target=_worker, daemon=True).start()

    def run_github_update(silent_if_latest: bool = False) -> None:
        def _worker() -> None:
            try:
                chk = http_json(f"{url}/api/updater/check", timeout=15)
                if not chk.get("has_update"):
                    if not silent_if_latest:
                        bridge.notify.emit(
                            "HyperDM đã mới nhất",
                            f"Đang ở bản mới nhất trên GitHub ({chk.get('local_short', '')}).",
                        )
                    return
                bridge.notify.emit(
                    "HyperDM — Đang cập nhật từ GitHub",
                    f"Phát hiện bản mới ({chk.get('remote_short')}): {chk.get('remote_message', '')[:70]}",
                )
                res = http_json(f"{url}/api/updater/apply", method="POST", timeout=90)
                if res.get("updated"):
                    bridge.notify.emit(
                        "HyperDM — Cập nhật & dọn cache hoàn tất!",
                        f"{res.get('summary', 'Đã đồng bộ bản mới')} — đang tự tải lại.",
                    )
            except Exception as exc:
                if not silent_if_latest:
                    bridge.notify.emit("HyperDM — Lỗi cập nhật", str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def run_clean_cache() -> None:
        def _worker() -> None:
            try:
                res = http_json(f"{url}/api/system/clean-cache", method="POST", timeout=30)
                bridge.notify.emit(
                    "HyperDM — Đã dọn sạch cache đệm",
                    f"Giải phóng {res.get('freed_mb', 0)} MB ({res.get('removed_files', 0)} tệp, {res.get('removed_dirs', 0)} thư mục đệm cũ).",
                )
            except Exception as exc:
                bridge.notify.emit("HyperDM — Lỗi dọn cache", str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def run_manual_restart() -> None:
        def _worker() -> None:
            keeper.restart()
            if not IS_FROZEN:
                bridge.notify.emit("HyperDM", "Đã khởi động lại Server thành công!")
                refresh_status()

        threading.Thread(target=_worker, daemon=True).start()

    act_update.triggered.connect(lambda: run_github_update(silent_if_latest=False))
    act_clean_cache.triggered.connect(run_clean_cache)
    act_restart.triggered.connect(run_manual_restart)

    status_timer = QTimer()
    status_timer.timeout.connect(refresh_status)
    status_timer.start(15000)

    update_timer = QTimer()
    update_timer.timeout.connect(lambda: run_github_update(silent_if_latest=True))
    update_timer.start(15 * 60 * 1000)

    QTimer.singleShot(1500, refresh_status)
    QTimer.singleShot(6000, lambda: run_github_update(silent_if_latest=True))

    tray.show()
    if cache_cleaned_info and cache_cleaned_info.get("freed_mb", 0) > 0 and not hidden:
        tray.showMessage(
            "HyperDM — Đã cập nhật & tự dọn cache cũ",
            f"Đã tự động xóa {cache_cleaned_info['freed_mb']} MB cache đệm từ phiên bản trước!",
            QSystemTrayIcon.MessageIcon.Information,
            3500,
        )
    elif minimized and not hidden:
        tray.showMessage(
            "HyperDM đang chạy nền",
            "Server :8765 đã sẵn sàng. Nhấp đúp biểu tượng khay hệ thống để mở ứng dụng Desktop HyperDM.",
            QSystemTrayIcon.MessageIcon.Information,
            3000,
        )

    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback
        try:
            (DATA_DIR / "tray_error.log").write_text(traceback.format_exc(), encoding="utf-8")
        except Exception:
            pass
        raise SystemExit(1)

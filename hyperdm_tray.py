"""
HyperDM.exe — Native Windows Desktop App + System Tray Server Keeper + GitHub Auto-Updater.
- Runs directly as a native Windows Desktop Window (WebView2) — NO web browser tab needed!
- Keeps HyperDM server alive 24/7 in Windows System Tray even when window is closed.
- Single-instance Windows Mutex guard (re-clicking HyperDM.exe focuses/reopens the native desktop app).
- Automatic hot-restart on backend updates + 1-click & periodic GitHub Auto-Updater.
- Optional "Start with Windows" (HKCU Run registry key, starts silently in tray).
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

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

GITHUB_REPO = "longcode2007/HyperDM"
GITHUB_BRANCH = "main"
GITHUB_ZIP_URL = f"https://github.com/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"
DEFAULT_PORT = 8765
WINDOW_TITLE = "HyperDM — Trình Quản Lý Tải Xuống Siêu Tốc"
STARTUP_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_REG_NAME = "HyperDM"

IS_FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR / "backend"
RESTART_SIGNAL = APP_DIR / ".hyperdm_restart"
SHOW_SIGNAL = APP_DIR / ".hyperdm_show"
LOG_FILE = Path.home() / ".hyperdm" / "server_daemon.log"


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
    found = shutil.which("python")
    if found:
        return found
    raise RuntimeError("Không tìm thấy Python 3 trên máy tính để khởi chạy máy chủ HyperDM.")


def is_port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_for_server(port: int, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_port_open(port):
            return True
        time.sleep(0.2)
    return False


def http_json(url: str, method: str = "GET", timeout: int = 12) -> dict:
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "HyperDM-Desktop/1.5"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def focus_existing_desktop_window() -> bool:
    """Bring the native HyperDM desktop window to the foreground if already open."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            SW_RESTORE = 9
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return True
    except Exception:
        pass
    return False


def bootstrap_from_github_if_missing() -> None:
    if (APP_DIR / "backend" / "server.py").exists():
        return
    req = urllib.request.Request(GITHUB_ZIP_URL, headers={"User-Agent": "HyperDM-Bootstrap/1.5"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        data = resp.read()
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            parts = member.filename.split("/", 1)
            if len(parts) < 2:
                continue
            target = (APP_DIR / parts[1]).resolve()
            if not str(target).startswith(str(APP_DIR.resolve())):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src_f, open(target, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)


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
    """Opens and manages the native Windows WebView2 Desktop App Window (zero web browser)."""

    def __init__(self, python_exe: str, url: str) -> None:
        self.python_exe = python_exe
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
            script = APP_DIR / "desktop_window.py"
            if not script.exists():
                return
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self.proc = subprocess.Popen(
                [self.python_exe, str(script), self.url],
                cwd=str(APP_DIR),
                creationflags=creationflags,
            )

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


class ServerKeeper:
    """Supervises the local HyperDM FastAPI server process with keep-alive + hot-restart."""

    def __init__(self, port: int = DEFAULT_PORT) -> None:
        self.port = port
        self.python_exe = find_python_exe()
        self.proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._last_snap = _snapshot_backend_mtimes()
        self._log_fh = None

    def _spawn(self) -> None:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._log_fh = open(LOG_FILE, "a", encoding="utf-8")
        except Exception:
            self._log_fh = subprocess.DEVNULL
        cmd = [
            self.python_exe,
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

    def _terminate(self) -> None:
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
        if RESTART_SIGNAL.exists():
            try:
                RESTART_SIGNAL.unlink()
            except Exception:
                pass
        with self._lock:
            if not is_port_open(self.port):
                self._spawn()
        threading.Thread(target=self._watch_loop, daemon=True).start()

    def restart(self) -> None:
        with self._lock:
            self._terminate()
            self._last_snap = _snapshot_backend_mtimes()
            if not self._stop.is_set():
                self._spawn()
                wait_for_server(self.port, timeout=10.0)

    def _watch_loop(self) -> None:
        while not self._stop.is_set():
            time.sleep(2.0)
            if self._stop.is_set():
                break
            restart_requested = False
            if RESTART_SIGNAL.exists():
                restart_requested = True
                try:
                    RESTART_SIGNAL.unlink()
                except Exception:
                    pass
            cur_snap = _snapshot_backend_mtimes()
            code_changed = cur_snap != self._last_snap
            crashed = self.proc is not None and self.proc.poll() is not None
            if restart_requested or code_changed or crashed:
                self._last_snap = cur_snap
                self.restart()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            self._terminate()


class TrayBridge(QObject):
    notify = pyqtSignal(str, str)
    status_changed = pyqtSignal(str)
    open_desktop_requested = pyqtSignal()


def resolve_icon_path() -> str:
    candidates = [
        APP_DIR / "assets" / "hyperdm.ico",
        APP_DIR / "browser_extension" / "icons" / "icon128.png",
    ]
    if IS_FROZEN and hasattr(sys, "_MEIPASS"):
        meipass = Path(sys._MEIPASS)
        candidates.insert(0, meipass / "assets" / "hyperdm.ico")
        candidates.insert(1, meipass / "icon128.png")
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


def main() -> int:
    hidden = any(f in sys.argv for f in ("--hidden", "--tray", "--silent"))
    online_mode = "--online" in sys.argv
    minimized = hidden or "--minimized" in sys.argv or "--no-open" in sys.argv
    url = f"http://127.0.0.1:{DEFAULT_PORT}"
    win_url = "https://longcode2007.github.io/HyperDM/" if online_mode else url

    # Single-instance check: if HyperDM.exe is already running in tray, focus/reopen NATIVE desktop window!
    is_primary, _mutex = acquire_single_instance_mutex()
    if not is_primary:
        if not minimized:
            if not focus_existing_desktop_window():
                try:
                    SHOW_SIGNAL.write_text(str(time.time()), encoding="utf-8")
                except Exception:
                    pass
        return 0

    try:
        bootstrap_from_github_if_missing()
    except Exception:
        pass

    keeper = ServerKeeper(DEFAULT_PORT)
    desktop_win = DesktopWindowManager(keeper.python_exe, win_url)
    atexit.register(lambda: (desktop_win.close(), keeper.stop()))
    keeper.start()
    wait_for_server(DEFAULT_PORT, timeout=10.0)

    if not minimized:
        desktop_win.show_or_launch()

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("HyperDM")

    icon_path = resolve_icon_path()
    tray_icon = QIcon(icon_path) if icon_path else QIcon()

    tray = QSystemTrayIcon(tray_icon, app)
    tray.setToolTip("HyperDM — Ứng dụng Desktop & Server nền (:8765)")

    bridge = TrayBridge()
    bridge.open_desktop_requested.connect(desktop_win.show_or_launch)

    menu = QMenu()
    act_status = QAction("⚡ Server: Đang khởi động...", menu)
    act_status.setEnabled(False)
    menu.addAction(act_status)
    menu.addSeparator()

    act_open = QAction("⚡ Mở ứng dụng HyperDM", menu)
    act_open.triggered.connect(desktop_win.show_or_launch)
    menu.addAction(act_open)

    act_update = QAction("⬇️ Kiểm tra & Cập nhật từ GitHub", menu)
    menu.addAction(act_update)

    act_restart = QAction("🔄 Khởi động lại Server", menu)
    menu.addAction(act_restart)

    act_publish = QAction("🚀 Tự động Kiểm tra & Đẩy GitHub", menu)
    menu.addAction(act_publish)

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

    # Watch .hyperdm_show signal when user double-clicks HyperDM.exe while already running in tray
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
                bridge.status_changed.emit(f"⚡ HyperDM v{ver} • Server :8765 ({act} đang tải)")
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
                res = http_json(f"{url}/api/updater/apply", method="POST", timeout=60)
                if res.get("updated"):
                    bridge.notify.emit(
                        "HyperDM — Cập nhật hoàn tất!",
                        f"{res.get('summary', 'Đã đồng bộ bản mới')} — Server & ứng dụng đang tự tải lại.",
                    )
            except Exception as exc:
                if not silent_if_latest:
                    bridge.notify.emit("HyperDM — Lỗi cập nhật", str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def run_manual_restart() -> None:
        def _worker() -> None:
            keeper.restart()
            bridge.notify.emit("HyperDM", "Đã khởi động lại Server thành công!")
            refresh_status()

        threading.Thread(target=_worker, daemon=True).start()

    def run_auto_publish() -> None:
        def _worker() -> None:
            bridge.notify.emit("HyperDM", "Đang chạy kiểm tra toàn bộ và đẩy lên GitHub...")
            try:
                proc = subprocess.run(
                    [keeper.python_exe, str(APP_DIR / "auto_publish.py")],
                    cwd=str(APP_DIR),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode == 0:
                    bridge.notify.emit("HyperDM — Đẩy GitHub thành công!", "Toàn bộ kiểm thử đạt & đã push lên GitHub.")
                else:
                    err = (proc.stderr or proc.stdout or "Lỗi").strip()[-180:]
                    bridge.notify.emit("HyperDM — Lỗi đẩy GitHub", err)
            except Exception as exc:
                bridge.notify.emit("HyperDM — Lỗi", str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    act_update.triggered.connect(lambda: run_github_update(silent_if_latest=False))
    act_restart.triggered.connect(run_manual_restart)
    act_publish.triggered.connect(run_auto_publish)

    status_timer = QTimer()
    status_timer.timeout.connect(refresh_status)
    status_timer.start(15000)

    update_timer = QTimer()
    update_timer.timeout.connect(lambda: run_github_update(silent_if_latest=True))
    update_timer.start(15 * 60 * 1000)

    QTimer.singleShot(1500, refresh_status)
    QTimer.singleShot(6000, lambda: run_github_update(silent_if_latest=True))

    tray.show()
    if minimized and not hidden:
        tray.showMessage(
            "HyperDM đang chạy nền",
            "Server :8765 đã sẵn sàng. Nhấp đúp biểu tượng khay hệ thống để mở ứng dụng Desktop HyperDM.",
            QSystemTrayIcon.MessageIcon.Information,
            3000,
        )

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

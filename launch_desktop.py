import atexit
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BASE_DIR / "backend"
RESTART_SIGNAL = BASE_DIR / ".hyperdm_restart"


def find_free_port(preferred: int = 8765) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if s.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_server(port: int, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return True
        time.sleep(0.15)
    return False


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


class HotReloadServerSupervisor:
    """
    Runs FastAPI uvicorn as a managed subprocess and automatically hot-restarts it
    whenever any backend/*.py file is updated — keeping the desktop window open seamlessly!
    """

    def __init__(self, port: int) -> None:
        self.port = port
        self.proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._last_snap = _snapshot_backend_mtimes()

    def _spawn(self) -> None:
        cmd = [
            sys.executable,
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
        self.proc = subprocess.Popen(cmd, cwd=str(BASE_DIR), creationflags=creationflags)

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

    def start(self) -> None:
        with self._lock:
            self._spawn()
        threading.Thread(target=self._watch_loop, daemon=True).start()

    def _watch_loop(self) -> None:
        while not self._stop.is_set():
            time.sleep(1.8)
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
            crashed = self.proc is not None and self.proc.poll() is not None
            if restart_requested or cur_snap != self._last_snap or crashed:
                self._last_snap = cur_snap
                with self._lock:
                    self._terminate()
                    if not self._stop.is_set():
                        self._spawn()
                        wait_for_server(self.port, timeout=8.0)

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            self._terminate()


def main() -> None:
    port = find_free_port(8765)
    url = f"http://127.0.0.1:{port}"
    supervisor = HotReloadServerSupervisor(port)
    atexit.register(supervisor.stop)
    supervisor.start()
    wait_for_server(port)

    try:
        import webview

        webview.create_window(
            title="HyperDM — Trình Quản Lý Tải Xuống Siêu Tốc",
            url=url,
            width=1240,
            height=760,
            min_size=(880, 560),
        )
        webview.start()
    except Exception:
        print(f"HyperDM đang chạy tại: {url}")
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    finally:
        supervisor.stop()


if __name__ == "__main__":
    main()

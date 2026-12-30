"""
HyperNote — Desktop Sticky Notes, Unlimited Task & Report Tracker, Schedule & Work/Break Bell Engine,
and Automatic PC Task Verification (file existence / app usage duration / schedule timer).
100% local persistence in ~/.hyperdm/sticky_notes.json (zero external dependencies).
"""
from __future__ import annotations

import asyncio
import csv
import datetime
import io
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from .config import BASE_DIR, DATA_DIR

NOTES_DIR = DATA_DIR / "sticky_notes"
NOTES_DIR.mkdir(parents=True, exist_ok=True)
NOTES_DB_FILE = NOTES_DIR / "notes_data.json"
WIDGET_STATE_FILE = NOTES_DIR / "widget_state.json"
WIDGET_ACTION_FILE = NOTES_DIR / "widget_action.json"

DEFAULT_NOTE_CONFIG: dict[str, Any] = {
    "work_minutes": 45,
    "break_minutes": 10,
    "bell_enabled": True,
    "bell_sound": "chime",  # chime | bell | gentle
    "auto_start_break": True,
    "auto_check_pc": True,
    "widget_always_on_top": True,
    "widget_opacity": 0.94,
    "widget_theme": "dark_note",  # dark_note | warm_paper
    "widget_auto_open": False,
}


def play_bell_melody_sync(kind: str = "work_start", style: str = "chime") -> None:
    """Play pleasant multi-tone notification bells on Windows via winsound (zero external deps)."""
    if sys.platform != "win32":
        return
    try:
        import winsound
    except Exception:
        return

    patterns: dict[str, list[tuple[int, int]]] = {
        "work_start": [(659, 140), (880, 140), (1175, 260)],
        "break_start": [(988, 160), (784, 160), (659, 300)],
        "task_done": [(523, 110), (659, 110), (784, 110), (1047, 260)],
        "schedule_due": [(880, 160), (1047, 160), (880, 160), (1319, 280)],
        "test": [(784, 140), (988, 140), (1175, 240)],
    }
    notes = patterns.get(kind, patterns["test"])
    if style == "gentle":
        notes = [(int(f * 0.8), int(d * 0.85)) for f, d in notes]
    elif style == "bell":
        notes = [(1047, 180), (1047, 260)] if kind != "break_start" else [(784, 220), (659, 280)]

    def _play() -> None:
        for freq, dur in notes:
            try:
                winsound.Beep(max(37, min(15000, freq)), max(50, dur))
                time.sleep(0.04)
            except Exception:
                break

    threading.Thread(target=_play, daemon=True).start()


def _list_running_process_names() -> set[str]:
    """Fast lightweight check of currently running Windows process names (lowercase without .exe)."""
    names: set[str] = set()
    if sys.platform != "win32":
        return names
    try:
        proc = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="ignore",
            timeout=3,
            creationflags=0x08000000,
        )
        for line in proc.stdout.splitlines():
            if line.startswith('"'):
                img = line.split('"', 2)[1].strip().lower()
                if img.endswith(".exe"):
                    img = img[:-4]
                if img:
                    names.add(img)
    except Exception:
        pass
    return names


class StickyNotesManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.config: dict[str, Any] = dict(DEFAULT_NOTE_CONFIG)
        self.tasks: list[dict[str, Any]] = []
        self.alerts: list[dict[str, Any]] = []
        self.timer: dict[str, Any] = {
            "phase": "idle",  # idle | work | break
            "running": False,
            "remaining_sec": 45 * 60,
            "total_sec": 45 * 60,
            "active_task_id": "",
            "cycles_done": 0,
            "last_tick_ts": 0.0,
        }
        self._widget_proc: Optional[subprocess.Popen] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._last_pc_check_ts: float = 0.0
        self._load()
        self._sync_widget_state()

    def _load(self) -> None:
        if NOTES_DB_FILE.is_file():
            try:
                data = json.loads(NOTES_DB_FILE.read_text(encoding="utf-8"))
                cfg = dict(DEFAULT_NOTE_CONFIG)
                cfg.update(data.get("config") or {})
                self.config = cfg
                self.tasks = list(data.get("tasks") or [])
                self.alerts = list(data.get("alerts") or [])[:40]
                self.timer["remaining_sec"] = int(self.config.get("work_minutes", 45)) * 60
                self.timer["total_sec"] = int(self.config.get("work_minutes", 45)) * 60
            except Exception:
                pass

    def _save(self) -> None:
        payload = {
            "config": self.config,
            "tasks": self.tasks,
            "alerts": self.alerts[:40],
        }
        try:
            tmp = NOTES_DB_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(NOTES_DB_FILE)
        except Exception:
            pass
        self._sync_widget_state()

    def _push_alert(self, kind: str, title: str, message: str, ring_bell: bool = True) -> dict[str, Any]:
        ev = {
            "id": f"al_{uuid.uuid4().hex[:8]}",
            "kind": kind,
            "title": title,
            "message": message,
            "time": datetime.datetime.now().strftime("%H:%M:%S %d/%m"),
            "ts": time.time(),
        }
        self.alerts.insert(0, ev)
        self.alerts = self.alerts[:40]
        if ring_bell and self.config.get("bell_enabled", True):
            play_bell_melody_sync(kind=kind, style=str(self.config.get("bell_sound") or "chime"))
        return ev

    def _compute_stats(self) -> dict[str, Any]:
        today = datetime.date.today().isoformat()
        total = len(self.tasks)
        done = sum(1 for t in self.tasks if t.get("status") == "done")
        in_prog = sum(1 for t in self.tasks if t.get("status") == "in_progress")
        pending = total - done - in_prog
        today_total = sum(1 for t in self.tasks if t.get("date") == today)
        today_done = sum(1 for t in self.tasks if t.get("date") == today and t.get("status") == "done")
        total_reports = sum(len(t.get("reports") or []) for t in self.tasks)
        pct = round((done / total) * 100, 1) if total > 0 else 0.0
        return {
            "total": total,
            "done": done,
            "in_progress": in_prog,
            "pending": pending,
            "today_total": today_total,
            "today_done": today_done,
            "total_reports": total_reports,
            "completion_pct": pct,
        }

    def is_widget_running(self) -> bool:
        return self._widget_proc is not None and self._widget_proc.poll() is None

    def _sync_widget_state(self) -> None:
        try:
            latest_alert = self.alerts[0] if self.alerts and (time.time() - float(self.alerts[0].get("ts") or 0)) < 18 else None
            # Keep active & today tasks prioritized on the desktop sticky note board
            today = datetime.date.today().isoformat()
            sorted_tasks = sorted(
                self.tasks,
                key=lambda t: (
                    1 if t.get("status") == "done" else 0,
                    0 if t.get("date") == today else 1,
                    t.get("date") or "9999-99-99",
                    t.get("start_time") or "99:99",
                ),
            )
            payload = {
                "config": self.config,
                "timer": self.timer,
                "stats": self._compute_stats(),
                "tasks": sorted_tasks[:60],
                "latest_alert": latest_alert,
                "ts": time.time(),
            }
            tmp = WIDGET_STATE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(WIDGET_STATE_FILE)
        except Exception:
            pass

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "ok": True,
                "config": self.config,
                "timer": dict(self.timer),
                "stats": self._compute_stats(),
                "tasks": list(self.tasks),
                "alerts": self.alerts[:15],
                "widget_running": self.is_widget_running(),
                "today": datetime.date.today().isoformat(),
            }

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for k, v in updates.items():
                if k not in DEFAULT_NOTE_CONFIG:
                    continue
                if k == "work_minutes":
                    self.config[k] = max(1, min(240, int(v)))
                elif k == "break_minutes":
                    self.config[k] = max(1, min(90, int(v)))
                elif k == "widget_opacity":
                    self.config[k] = max(0.45, min(1.0, float(v)))
                elif k in ("bell_sound", "widget_theme"):
                    self.config[k] = str(v)
                else:
                    self.config[k] = bool(v)
            if self.timer["phase"] == "idle":
                self.timer["remaining_sec"] = int(self.config["work_minutes"]) * 60
                self.timer["total_sec"] = int(self.config["work_minutes"]) * 60
            self._save()
            return self.get_state()

    def create_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        title = str(payload.get("title") or "").strip()
        if not title:
            raise ValueError("Tên nhiệm vụ không được để trống.")
        now_iso = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        today = datetime.date.today().isoformat()
        ac_type = str(payload.get("auto_check_type") or "none").strip().lower()
        if ac_type not in ("none", "file_exists", "process_used", "timer_end"):
            ac_type = "none"

        task = {
            "id": f"nt_{uuid.uuid4().hex[:10]}",
            "title": title[:180],
            "notes": str(payload.get("notes") or "").strip()[:2000],
            "date": str(payload.get("date") or today).strip()[:10],
            "start_time": str(payload.get("start_time") or "").strip()[:5],
            "end_time": str(payload.get("end_time") or "").strip()[:5],
            "priority": str(payload.get("priority") or "medium").lower(),
            "color": str(payload.get("color") or "yellow").lower(),
            "category": str(payload.get("category") or "Công việc").strip()[:40],
            "status": "pending",  # pending | in_progress | done
            "progress_pct": 0,
            "pinned_desktop": bool(payload.get("pinned_desktop", True)),
            "auto_check": {
                "type": ac_type,
                "target": str(payload.get("auto_check_target") or "").strip()[:400],
                "target_minutes": max(1, min(600, int(payload.get("auto_check_minutes") or 15))),
                "elapsed_sec": 0,
                "last_checked": "",
                "last_note": "",
            },
            "notified_start": False,
            "notified_end": False,
            "reports": [],  # UNLIMITED progress/report entries per task!
            "created_at": now_iso,
            "completed_at": "",
        }
        with self._lock:
            self.tasks.insert(0, task)
            self._save()
            return {"ok": True, "task": task, "state": self.get_state()}

    def update_task(self, task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            t = next((x for x in self.tasks if x["id"] == task_id), None)
            if not t:
                raise KeyError("Không tìm thấy nhiệm vụ.")
            prev_status = t.get("status")
            for k in ("title", "notes", "date", "start_time", "end_time", "priority", "color", "category"):
                if k in payload and payload[k] is not None:
                    t[k] = str(payload[k]).strip()
            if "pinned_desktop" in payload:
                t["pinned_desktop"] = bool(payload["pinned_desktop"])
            if "progress_pct" in payload and payload["progress_pct"] is not None:
                t["progress_pct"] = max(0, min(100, int(payload["progress_pct"])))
            if "auto_check_type" in payload:
                ac = t.setdefault("auto_check", {"type": "none", "target": "", "target_minutes": 15, "elapsed_sec": 0})
                ac["type"] = str(payload.get("auto_check_type") or "none")
                if "auto_check_target" in payload:
                    ac["target"] = str(payload.get("auto_check_target") or "").strip()
                if "auto_check_minutes" in payload:
                    ac["target_minutes"] = max(1, min(600, int(payload.get("auto_check_minutes") or 15)))
            if "status" in payload and payload["status"] in ("pending", "in_progress", "done"):
                t["status"] = payload["status"]
            if t["status"] == "done" and prev_status != "done":
                t["progress_pct"] = 100
                t["completed_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self._push_alert("task_done", "✅ Hoàn thành nhiệm vụ!", f'Đã hoàn thành: "{t["title"]}"')
            elif t["status"] != "done" and prev_status == "done":
                t["completed_at"] = ""
                if t.get("progress_pct") == 100:
                    t["progress_pct"] = 50
            self._save()
            return {"ok": True, "task": t, "state": self.get_state()}

    def delete_task(self, task_id: str) -> dict[str, Any]:
        with self._lock:
            before = len(self.tasks)
            self.tasks = [x for x in self.tasks if x["id"] != task_id]
            if len(self.tasks) == before:
                raise KeyError("Không tìm thấy nhiệm vụ.")
            self._save()
            return {"ok": True, "state": self.get_state()}

    def add_report(self, task_id: str, content: str, progress_pct: Optional[int] = None) -> dict[str, Any]:
        txt = (content or "").strip()
        if not txt:
            raise ValueError("Nội dung báo cáo không được để trống.")
        with self._lock:
            t = next((x for x in self.tasks if x["id"] == task_id), None)
            if not t:
                raise KeyError("Không tìm thấy nhiệm vụ.")
            pct = t.get("progress_pct", 0) if progress_pct is None else max(0, min(100, int(progress_pct)))
            entry = {
                "id": f"rp_{uuid.uuid4().hex[:8]}",
                "time": datetime.datetime.now().strftime("%H:%M %d/%m/%Y"),
                "content": txt[:3000],
                "progress_pct": pct,
            }
            t.setdefault("reports", []).insert(0, entry)
            t["progress_pct"] = pct
            if pct >= 100 and t.get("status") != "done":
                t["status"] = "done"
                t["completed_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self._push_alert("task_done", "✅ Đạt 100% — Tự động tick hoàn thành!", f'Báo cáo đạt 100% cho "{t["title"]}"')
            elif pct > 0 and t.get("status") == "pending":
                t["status"] = "in_progress"
            self._save()
            return {"ok": True, "report": entry, "task": t, "state": self.get_state()}

    def delete_report(self, task_id: str, report_id: str) -> dict[str, Any]:
        with self._lock:
            t = next((x for x in self.tasks if x["id"] == task_id), None)
            if not t:
                raise KeyError("Không tìm thấy nhiệm vụ.")
            t["reports"] = [r for r in (t.get("reports") or []) if r.get("id") != report_id]
            self._save()
            return {"ok": True, "state": self.get_state()}

    def check_task_on_pc_sync(self, task_id: str, elapsed_delta_sec: float = 0.0, running_procs: Optional[set[str]] = None) -> dict[str, Any]:
        """Verify task completion automatically on this Windows PC (file exists / app runtime / schedule end)."""
        with self._lock:
            t = next((x for x in self.tasks if x["id"] == task_id), None)
            if not t:
                raise KeyError("Không tìm thấy nhiệm vụ.")
            ac = t.get("auto_check") or {}
            ac_type = ac.get("type") or "none"
            target = (ac.get("target") or "").strip()
            now_str = datetime.datetime.now().strftime("%H:%M:%S")
            ac["last_checked"] = now_str

            if t.get("status") == "done":
                return {"ok": True, "completed": True, "note": "Nhiệm vụ đã hoàn thành trước đó.", "task": t}

            completed = False
            note = "Chưa có quy tắc kiểm tra tự động."

            if ac_type == "file_exists":
                if not target:
                    note = "Chưa nhập đường dẫn tệp/thư mục cần kiểm tra."
                else:
                    p = Path(os.path.expandvars(os.path.expanduser(target)))
                    if p.exists():
                        completed = True
                        sz = p.stat().st_size if p.is_file() else 0
                        note = f"✅ Đã phát hiện trên máy tính: {p.name}" + (f" ({sz:,} bytes)" if sz else "")
                    else:
                        note = f"⏳ Chưa thấy tệp/thư mục: {target}"

            elif ac_type == "process_used":
                if not target:
                    note = "Chưa nhập tên ứng dụng cần theo dõi (VD: WINWORD, Code, chrome)."
                else:
                    procs = running_procs if running_procs is not None else _list_running_process_names()
                    keys = [k.strip().lower().removesuffix(".exe") for k in target.split(",") if k.strip()]
                    active = any(any(k in pn for pn in procs) for k in keys)
                    target_sec = max(60, int(ac.get("target_minutes") or 15) * 60)
                    if active and elapsed_delta_sec > 0:
                        ac["elapsed_sec"] = int(ac.get("elapsed_sec") or 0) + int(round(elapsed_delta_sec))
                        if t.get("status") == "pending":
                            t["status"] = "in_progress"
                    cur_sec = int(ac.get("elapsed_sec") or 0)
                    pct = min(99, int((cur_sec / target_sec) * 100))
                    if pct > int(t.get("progress_pct") or 0):
                        t["progress_pct"] = pct
                    if cur_sec >= target_sec:
                        completed = True
                        note = f"✅ Đã dùng ứng dụng ({target}) đủ {cur_sec // 60} phút — tự động hoàn thành!"
                    elif active:
                        note = f"🟢 Đang chạy {target}: {cur_sec // 60}p {cur_sec % 60}s / {target_sec // 60}p"
                    else:
                        note = f"⏸️ {target} chưa chạy ({cur_sec // 60}p / {target_sec // 60}p)"

            elif ac_type == "timer_end":
                today = datetime.date.today().isoformat()
                now_hm = datetime.datetime.now().strftime("%H:%M")
                end_t = (t.get("end_time") or "").strip()
                if end_t and (t.get("date") or today) <= today and now_hm >= end_t:
                    completed = True
                    note = f"✅ Đã hoàn tất khung giờ lịch trình ({t.get('start_time') or '--'} → {end_t})!"
                else:
                    note = f"⏳ Đang chờ đến mốc kết thúc {end_t or '(chưa đặt giờ kết thúc)'}"

            ac["last_note"] = note
            t["auto_check"] = ac

            if completed:
                t["status"] = "done"
                t["progress_pct"] = 100
                t["completed_at"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                t.setdefault("reports", []).insert(
                    0,
                    {
                        "id": f"rp_{uuid.uuid4().hex[:8]}",
                        "time": datetime.datetime.now().strftime("%H:%M %d/%m/%Y"),
                        "content": f"🤖 Tự động kiểm tra máy tính: {note}",
                        "progress_pct": 100,
                    },
                )
                self._push_alert("task_done", "🤖 Tự động kiểm tra & Hoàn thành!", f'"{t["title"]}" — {note}')

            self._save()
            return {"ok": True, "completed": completed, "note": note, "task": t, "state": self.get_state()}

    def control_timer(self, action: str, task_id: str = "") -> dict[str, Any]:
        with self._lock:
            act = (action or "").strip().lower()
            work_sec = int(self.config.get("work_minutes", 45)) * 60
            break_sec = int(self.config.get("break_minutes", 10)) * 60

            if act == "test_bell":
                self._push_alert("test", "🔔 Chuông thử nghiệm HyperNote", "Chuông nhắc lịch làm việc & nghỉ giữa quãng hoạt động tốt!")
                self._save()
                return self.get_state()

            if act == "start_work":
                if self.timer["phase"] != "work" or self.timer["remaining_sec"] <= 0:
                    self.timer["phase"] = "work"
                    self.timer["remaining_sec"] = work_sec
                    self.timer["total_sec"] = work_sec
                self.timer["running"] = True
                self.timer["last_tick_ts"] = time.time()
                if task_id:
                    self.timer["active_task_id"] = task_id
                    t = next((x for x in self.tasks if x["id"] == task_id), None)
                    if t and t.get("status") == "pending":
                        t["status"] = "in_progress"
                self._push_alert("work_start", "⚡ Bắt đầu phiên làm việc!", f"Tập trung làm việc trong {work_sec // 60} phút — cố lên!")
            elif act == "start_break":
                self.timer["phase"] = "break"
                self.timer["remaining_sec"] = break_sec
                self.timer["total_sec"] = break_sec
                self.timer["running"] = True
                self.timer["last_tick_ts"] = time.time()
                self._push_alert("break_start", "☕ Giờ nghỉ giữa quãng!", f"Thư giãn mắt và vươn vai trong {break_sec // 60} phút nhé!")
            elif act == "pause":
                self.timer["running"] = False
            elif act == "resume":
                if self.timer["phase"] == "idle":
                    self.timer["phase"] = "work"
                    self.timer["remaining_sec"] = work_sec
                    self.timer["total_sec"] = work_sec
                self.timer["running"] = True
                self.timer["last_tick_ts"] = time.time()
            elif act == "reset":
                self.timer["phase"] = "idle"
                self.timer["running"] = False
                self.timer["remaining_sec"] = work_sec
                self.timer["total_sec"] = work_sec
                self.timer["active_task_id"] = ""

            self._save()
            return self.get_state()

    def open_desktop_widget(self) -> dict[str, Any]:
        with self._lock:
            self._sync_widget_state()
            if self.is_widget_running():
                return {"ok": True, "widget_running": True, "message": "Bảng Giấy Note đã đang hiển thị trên Desktop."}
            flags = 0x08000000 if sys.platform == "win32" else 0
            script = BASE_DIR / "note_widget.py"
            if getattr(sys, "frozen", False):
                # Prefer live note_widget.py via local pythonw/python if running inside dev repo (works even before EXE rebuild!),
                # else dispatch --run-note directly inside standalone HyperDM.exe (zero Python required!).
                import shutil
                py_bin = shutil.which("pythonw") or shutil.which("python")
                if script.is_file() and py_bin and "WindowsApps" not in py_bin:
                    cmd = [py_bin, str(script), str(WIDGET_STATE_FILE), str(WIDGET_ACTION_FILE)]
                    cwd = str(BASE_DIR)
                else:
                    cmd = [sys.executable, "--run-note", str(WIDGET_STATE_FILE), str(WIDGET_ACTION_FILE)]
                    cwd = str(Path(sys.executable).resolve().parent)
            else:
                cmd = [sys.executable, str(script), str(WIDGET_STATE_FILE), str(WIDGET_ACTION_FILE)]
                cwd = str(BASE_DIR)
            log_file = NOTES_DIR / "widget_stderr.log"
            try:
                log_fh = open(log_file, "wb")
            except Exception:
                log_fh = subprocess.DEVNULL
            self._widget_proc = subprocess.Popen(
                cmd,
                cwd=cwd,
                stdout=subprocess.DEVNULL,
                stderr=log_fh,
                creationflags=flags,
            )
            # Brief health check so startup crashes are immediately reported instead of silent failure
            time.sleep(0.55)
            rc = self._widget_proc.poll()
            if rc is not None:
                self._widget_proc = None
                err_tail = ""
                try:
                    err_tail = log_file.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[-1]
                except Exception:
                    pass
                return {
                    "ok": False,
                    "widget_running": False,
                    "message": f"⚠️ Không mở được Bảng Giấy Note Desktop (mã {rc}): {err_tail or 'Vui lòng kiểm tra PyQt6.'}",
                }
            return {"ok": True, "widget_running": True, "message": "📌 Đã mở Bảng Giấy Note trực tiếp trên màn hình máy tính!"}

    def close_desktop_widget(self) -> dict[str, Any]:
        with self._lock:
            if self._widget_proc is not None and self._widget_proc.poll() is None:
                try:
                    self._widget_proc.terminate()
                    self._widget_proc.wait(timeout=2)
                except Exception:
                    try:
                        self._widget_proc.kill()
                    except Exception:
                        pass
            self._widget_proc = None
            return {"ok": True, "widget_running": False, "message": "Đã ẩn Bảng Giấy Note trên Desktop."}

    def toggle_desktop_widget(self, show: Optional[bool] = None) -> dict[str, Any]:
        want_show = (not self.is_widget_running()) if show is None else bool(show)
        return self.open_desktop_widget() if want_show else self.close_desktop_widget()

    def export_report(self, fmt: str = "md") -> tuple[str, str, str]:
        """Export full unlimited task & progress report as Markdown or CSV."""
        with self._lock:
            st = self._compute_stats()
            now_s = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            if fmt.lower() == "csv":
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow(["ID", "Ngày", "Khung giờ", "Nhiệm vụ", "Danh mục", "Ưu tiên", "Trạng thái", "Tiến độ %", "Số báo cáo", "Báo cáo mới nhất", "Hoàn thành lúc"])
                for t in self.tasks:
                    reps = t.get("reports") or []
                    latest = f"[{reps[0]['time']}] {reps[0]['content']}" if reps else ""
                    slot = f"{t.get('start_time') or '--'} - {t.get('end_time') or '--'}"
                    w.writerow([t["id"], t.get("date"), slot, t["title"], t.get("category"), t.get("priority"), t.get("status"), t.get("progress_pct"), len(reps), latest, t.get("completed_at")])
                return "\ufeff" + buf.getvalue(), "text/csv; charset=utf-8", f"HyperNote-Report-{datetime.date.today().isoformat()}.csv"

            lines = [
                f"# 📝 Báo Cáo Nhiệm Vụ & Lịch Trình HyperNote",
                f"- Xuất lúc: **{now_s}**",
                f"- Tổng quan: **{st['done']}/{st['total']} nhiệm vụ hoàn thành ({st['completion_pct']}%)** • Đang làm: **{st['in_progress']}** • Tổng dòng báo cáo: **{st['total_reports']}**",
                "",
            ]
            for idx, t in enumerate(self.tasks, 1):
                mark = "✅" if t.get("status") == "done" else ("⏳" if t.get("status") == "in_progress" else "⬜")
                slot = f"{t.get('start_time') or '--:--'} → {t.get('end_time') or '--:--'}"
                lines.append(f"## {idx}. {mark} {t['title']} ({t.get('progress_pct', 0)}%)")
                lines.append(f"- **Lịch trình:** {t.get('date') or '--'} | {slot} | Nhóm: `{t.get('category')}` | Ưu tiên: `{t.get('priority')}`")
                if t.get("notes"):
                    lines.append(f"- **Ghi chú:** {t['notes']}")
                if t.get("completed_at"):
                    lines.append(f"- **Hoàn thành lúc:** {t['completed_at']}")
                reps = t.get("reports") or []
                if reps:
                    lines.append(f"- **Lịch sử báo cáo ({len(reps)} mục):**")
                    for r in reps:
                        lines.append(f"  - `[{r['time']}] ({r.get('progress_pct', 0)}%)` {r['content']}")
                lines.append("")
            return "\n".join(lines), "text/markdown; charset=utf-8", f"HyperNote-Report-{datetime.date.today().isoformat()}.md"

    def _consume_widget_actions(self) -> None:
        if not WIDGET_ACTION_FILE.is_file():
            return
        try:
            raw = WIDGET_ACTION_FILE.read_text(encoding="utf-8")
            WIDGET_ACTION_FILE.unlink(missing_ok=True)
            act = json.loads(raw)
        except Exception:
            return
        kind = str(act.get("action") or "")
        try:
            if kind == "toggle_done":
                tid = str(act.get("task_id") or "")
                t = next((x for x in self.tasks if x["id"] == tid), None)
                if t:
                    new_st = "pending" if t.get("status") == "done" else "done"
                    self.update_task(tid, {"status": new_st})
            elif kind == "quick_add":
                self.create_task({
                    "title": act.get("title") or "",
                    "start_time": act.get("start_time") or "",
                    "end_time": act.get("end_time") or "",
                    "color": act.get("color") or "yellow",
                })
            elif kind == "timer":
                self.control_timer(str(act.get("cmd") or ""))
            elif kind == "toggle_top":
                self.update_config({"widget_always_on_top": not bool(self.config.get("widget_always_on_top", True))})
        except Exception:
            pass

    def _tick_background_sync(self) -> None:
        now = time.time()
        with self._lock:
            self._consume_widget_actions()
            changed = False

            # 1. Tick Work / Break countdown timer
            if self.timer["running"]:
                dt = now - float(self.timer.get("last_tick_ts") or now)
                if dt >= 1.0:
                    step = int(dt)
                    self.timer["last_tick_ts"] = now
                    self.timer["remaining_sec"] = max(0, int(self.timer["remaining_sec"]) - step)
                    changed = True

                    if self.timer["remaining_sec"] <= 0:
                        if self.timer["phase"] == "work":
                            self.timer["cycles_done"] = int(self.timer.get("cycles_done") or 0) + 1
                            if self.config.get("auto_start_break", True):
                                brk = int(self.config.get("break_minutes", 10)) * 60
                                self.timer["phase"] = "break"
                                self.timer["remaining_sec"] = brk
                                self.timer["total_sec"] = brk
                                self.timer["running"] = True
                                self._push_alert(
                                    "break_start",
                                    "☕ HẾT PHIÊN LÀM VIỆC — GIỜ NGHỈ GIỮA QUÃNG!",
                                    f"Bạn vừa xong 1 phiên làm việc! Hãy nghỉ ngơi {brk // 60} phút nhé.",
                                )
                            else:
                                self.timer["running"] = False
                                self._push_alert("break_start", "☕ Hết giờ làm việc!", "Đã đến lúc nghỉ giữa quãng!")
                        elif self.timer["phase"] == "break":
                            wrk = int(self.config.get("work_minutes", 45)) * 60
                            self.timer["phase"] = "work"
                            self.timer["remaining_sec"] = wrk
                            self.timer["total_sec"] = wrk
                            self.timer["running"] = True
                            self._push_alert(
                                "work_start",
                                "⚡ HẾT GIỜ NGHỈ — QUAY LẠI LÀM VIỆC!",
                                f"Bắt đầu phiên tập trung mới ({wrk // 60} phút)!",
                            )

            # 2. Check scheduled start_time / end_time bell alerts
            today = datetime.date.today().isoformat()
            now_hm = datetime.datetime.now().strftime("%H:%M")
            for t in self.tasks:
                if t.get("status") == "done":
                    continue
                if (t.get("date") or today) != today:
                    continue
                st_hm = (t.get("start_time") or "").strip()
                en_hm = (t.get("end_time") or "").strip()
                if st_hm and not t.get("notified_start") and now_hm >= st_hm and (not en_hm or now_hm < en_hm):
                    t["notified_start"] = True
                    if t.get("status") == "pending":
                        t["status"] = "in_progress"
                    self._push_alert(
                        "schedule_due",
                        f"⏰ Đến giờ làm việc ({st_hm})!",
                        f'Bắt đầu nhiệm vụ: "{t["title"]}"',
                    )
                    changed = True
                if en_hm and not t.get("notified_end") and now_hm >= en_hm:
                    t["notified_end"] = True
                    ac_type = (t.get("auto_check") or {}).get("type")
                    if ac_type == "timer_end":
                        self.check_task_on_pc_sync(t["id"])
                    else:
                        self._push_alert(
                            "break_start",
                            f"🔔 Hết khung giờ ({en_hm})!",
                            f'Kiểm tra tiến độ hoặc tick hoàn thành: "{t["title"]}"',
                        )
                    changed = True

            # 3. Periodic PC Auto-Check every 10 seconds (file exists / app runtime)
            if self.config.get("auto_check_pc", True) and (now - self._last_pc_check_ts) >= 10.0:
                delta = 10.0 if self._last_pc_check_ts > 0 else 0.0
                self._last_pc_check_ts = now
                need_procs = any(
                    t.get("status") != "done" and (t.get("auto_check") or {}).get("type") == "process_used"
                    for t in self.tasks
                )
                procs = _list_running_process_names() if need_procs else None
                for t in list(self.tasks):
                    if t.get("status") == "done":
                        continue
                    ac_type = (t.get("auto_check") or {}).get("type") or "none"
                    if ac_type in ("file_exists", "process_used"):
                        self.check_task_on_pc_sync(t["id"], elapsed_delta_sec=delta, running_procs=procs)
                        changed = True

            if changed:
                self._save()
            elif self.is_widget_running():
                self._sync_widget_state()

    async def start_monitor(self) -> None:
        if self._monitor_task is None:
            self._monitor_task = asyncio.create_task(self._monitor_loop())
        if self.config.get("widget_auto_open", False) and not self.is_widget_running():
            try:
                self.open_desktop_widget()
            except Exception:
                pass

    async def stop_monitor(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
            self._monitor_task = None
        self.close_desktop_widget()

    async def _monitor_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(1.0)
            try:
                await loop.run_in_executor(None, self._tick_background_sync)
            except asyncio.CancelledError:
                break
            except Exception:
                continue

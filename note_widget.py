"""
HyperNote Desktop Sticky Note Board (PyQt6 Frameless Native Windows Widget).
- Displays tasks, schedules, progress bars, work/break bell timer & live alerts
  DIRECTLY on the Windows Desktop (no browser or main window required!).
- Draggable anywhere on screen, toggleable Always-on-Top, collapsible, and supports
  1-click task ticking & quick-adding tasks right from your Desktop!
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QFont, QGuiApplication
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

COLOR_ACCENTS = {
    "yellow": ("#fef08a", "rgba(250, 204, 21, 0.14)", "rgba(250, 204, 21, 0.48)"),
    "sky": ("#7dd3fc", "rgba(56, 189, 248, 0.14)", "rgba(56, 189, 248, 0.48)"),
    "mint": ("#6ee7b7", "rgba(52, 211, 153, 0.14)", "rgba(52, 211, 153, 0.48)"),
    "rose": ("#fda4af", "rgba(251, 113, 133, 0.14)", "rgba(251, 113, 133, 0.48)"),
    "violet": ("#c4b5fd", "rgba(167, 139, 250, 0.14)", "rgba(167, 139, 250, 0.48)"),
}


def fmt_mmss(sec: int) -> str:
    s = max(0, int(sec))
    m, r = divmod(s, 60)
    return f"{m:02d}:{r:02d}"


class DesktopStickyNoteBoard(QWidget):
    def __init__(self, state_file: Path, action_file: Path):
        super().__init__()
        self.state_file = state_file
        self.action_file = action_file
        self._drag_pos: QPoint | None = None
        self._collapsed = False
        self._always_on_top = True
        self._last_tasks_sig = ""
        self._expanded_height = 540

        self.setWindowTitle("HyperNote — Giấy Note HyperDM")
        self._apply_window_flags(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(350)
        self.resize(350, self._expanded_height)

        # Position cleanly near top-right corner of primary screen
        screen = QGuiApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            x = max(avail.left() + 12, avail.right() - 370)
            y = max(avail.top() + 12, avail.top() + 28)
            self.move(x, y)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self.card = QFrame()
        self.card.setObjectName("noteCard")
        self.card.setStyleSheet(
            "#noteCard {"
            "  background-color: rgba(15, 23, 42, 238);"
            "  border: 1.5px solid rgba(250, 204, 21, 0.55);"
            "  border-radius: 14px;"
            "}"
        )
        outer.addWidget(self.card)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Top Drag Header Bar
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.title_lbl = QLabel("📝 Giấy Note HyperDM")
        self.title_lbl.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet("color: #fef08a;")
        hdr.addWidget(self.title_lbl, 1)

        self.stat_lbl = QLabel("0/0")
        self.stat_lbl.setStyleSheet(
            "background: rgba(56,189,248,0.18); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.4);"
            "border-radius: 9px; padding: 2px 7px; font-size: 10.5px; font-weight: 700;"
        )
        hdr.addWidget(self.stat_lbl)

        btn_style = (
            "QPushButton { background: rgba(30,41,59,0.85); color: #e2e8f0; border: 1px solid rgba(148,163,184,0.3);"
            " border-radius: 6px; padding: 2px 6px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(56,189,248,0.3); border-color: #38bdf8; }"
        )

        self.btn_pin = QPushButton("📌")
        self.btn_pin.setToolTip("Bật / Tắt luôn hiện trên cùng")
        self.btn_pin.setStyleSheet(btn_style)
        self.btn_pin.clicked.connect(self._toggle_pin)
        hdr.addWidget(self.btn_pin)

        self.btn_min = QPushButton("➖")
        self.btn_min.setToolTip("Thu gọn / Mở rộng giấy Note")
        self.btn_min.setStyleSheet(btn_style)
        self.btn_min.clicked.connect(self._toggle_collapse)
        hdr.addWidget(self.btn_min)

        self.btn_close = QPushButton("✕")
        self.btn_close.setToolTip("Ẩn Bảng Giấy Note")
        self.btn_close.setStyleSheet(btn_style)
        self.btn_close.clicked.connect(QApplication.quit)
        hdr.addWidget(self.btn_close)
        root.addLayout(hdr)

        # Collapsible Body Container
        self.body = QWidget()
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(8)
        root.addWidget(self.body, 1)

        # Live Alert Banner (appears when bell fires!)
        self.alert_lbl = QLabel("")
        self.alert_lbl.setWordWrap(True)
        self.alert_lbl.setStyleSheet(
            "background: rgba(245, 158, 11, 0.22); color: #fef08a; border: 1px solid rgba(251, 191, 36, 0.7);"
            "border-radius: 8px; padding: 6px 8px; font-size: 11px; font-weight: 700;"
        )
        self.alert_lbl.hide()
        body_lay.addWidget(self.alert_lbl)

        # Work / Break Bell Timer Strip
        timer_box = QFrame()
        timer_box.setStyleSheet(
            "QFrame { background: rgba(7, 11, 20, 0.78); border: 1px solid rgba(51, 65, 85, 0.85); border-radius: 10px; }"
        )
        t_lay = QHBoxLayout(timer_box)
        t_lay.setContentsMargins(9, 7, 9, 7)
        t_lay.setSpacing(6)

        self.timer_lbl = QLabel("⏱️ 45:00 · Sẵn sàng")
        self.timer_lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.timer_lbl.setStyleSheet("color: #38bdf8; border: none;")
        t_lay.addWidget(self.timer_lbl, 1)

        for label, cmd, tip in [
            ("▶", "start_work", "Bắt đầu phiên làm việc"),
            ("☕", "start_break", "Bắt đầu giờ nghỉ giữa quãng"),
            ("⏸", "pause", "Tạm dừng đồng hồ"),
            ("🔔", "test_bell", "Thử chuông thông báo"),
        ]:
            b = QPushButton(label)
            b.setToolTip(tip)
            b.setStyleSheet(btn_style)
            b.clicked.connect(lambda _=False, c=cmd: self._send_action({"action": "timer", "cmd": c}))
            t_lay.addWidget(b)
        body_lay.addWidget(timer_box)

        # Scrollable Sticky Task List
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; } QWidget { background: transparent; }")
        self.tasks_container = QWidget()
        self.tasks_lay = QVBoxLayout(self.tasks_container)
        self.tasks_lay.setContentsMargins(0, 0, 2, 0)
        self.tasks_lay.setSpacing(6)
        self.tasks_lay.addStretch()
        self.scroll.setWidget(self.tasks_container)
        body_lay.addWidget(self.scroll, 1)

        # Quick-Add Task Input right on the Desktop Sticky Note
        add_row = QHBoxLayout()
        add_row.setSpacing(5)
        self.quick_inp = QLineEdit()
        self.quick_inp.setPlaceholderText("+ Thêm nhanh nhiệm vụ rồi nhấn Enter...")
        self.quick_inp.setStyleSheet(
            "QLineEdit { background: rgba(7, 11, 20, 0.9); color: #f8fafc; border: 1px solid rgba(148,163,184,0.35);"
            " border-radius: 8px; padding: 6px 9px; font-size: 11.5px; }"
            "QLineEdit:focus { border-color: #facc15; }"
        )
        self.quick_inp.returnPressed.connect(self._quick_add)
        add_row.addWidget(self.quick_inp, 1)

        btn_add = QPushButton("➕")
        btn_add.setStyleSheet(
            "QPushButton { background: #0ea5e9; color: #ffffff; border: none; border-radius: 8px; padding: 6px 10px; font-weight: 700; }"
            "QPushButton:hover { background: #38bdf8; }"
        )
        btn_add.clicked.connect(self._quick_add)
        add_row.addWidget(btn_add)
        body_lay.addLayout(add_row)

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_state)
        self.poll_timer.start(800)
        self._poll_state()

    def _apply_window_flags(self, on_top: bool) -> None:
        self._always_on_top = on_top
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        pos = self.pos()
        was_vis = self.isVisible()
        self.setWindowFlags(flags)
        if was_vis:
            self.move(pos)
            self.show()

    def _toggle_pin(self) -> None:
        self._apply_window_flags(not self._always_on_top)
        self.btn_pin.setText("📌" if self._always_on_top else "📍")
        self._send_action({"action": "toggle_top"})

    def _toggle_collapse(self) -> None:
        self._collapsed = not self._collapsed
        if self._collapsed:
            self._expanded_height = self.height()
            self.body.hide()
            self.setFixedHeight(54)
            self.btn_min.setText("➕")
        else:
            self.body.show()
            self.setMinimumHeight(340)
            self.setMaximumHeight(900)
            self.resize(345, max(440, self._expanded_height))
            self.btn_min.setText("➖")

    def _send_action(self, payload: dict) -> None:
        try:
            self.action_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _quick_add(self) -> None:
        txt = self.quick_inp.text().strip()
        if not txt:
            return
        self.quick_inp.clear()
        self._send_action({"action": "quick_add", "title": txt, "color": "yellow"})

    def _poll_state(self) -> None:
        if not self.state_file.is_file():
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return

        cfg = data.get("config") or {}
        self.setWindowOpacity(float(cfg.get("widget_opacity", 0.94)))

        st = data.get("stats") or {}
        self.stat_lbl.setText(f"✅ {st.get('done', 0)}/{st.get('total', 0)} ({st.get('completion_pct', 0)}%)")

        tm = data.get("timer") or {}
        phase = tm.get("phase", "idle")
        rem = fmt_mmss(int(tm.get("remaining_sec") or 0))
        running = bool(tm.get("running"))
        if phase == "work":
            self.timer_lbl.setText(f"⚡ {rem} · {'Đang làm việc' if running else 'Tạm dừng'}")
            self.timer_lbl.setStyleSheet("color: #38bdf8; border: none;")
        elif phase == "break":
            self.timer_lbl.setText(f"☕ {rem} · {'Nghỉ giữa quãng' if running else 'Tạm dừng nghỉ'}")
            self.timer_lbl.setStyleSheet("color: #34d399; border: none;")
        else:
            self.timer_lbl.setText(f"⏱️ {rem} · Sẵn sàng")
            self.timer_lbl.setStyleSheet("color: #cbd5e1; border: none;")

        al = data.get("latest_alert")
        if al and (time.time() - float(al.get("ts") or 0)) < 16:
            self.alert_lbl.setText(f"{al.get('title', '')}\n{al.get('message', '')}")
            self.alert_lbl.show()
        else:
            self.alert_lbl.hide()

        tasks = [t for t in (data.get("tasks") or []) if t.get("pinned_desktop", True)]
        sig = json.dumps(
            [(t.get("id"), t.get("title"), t.get("status"), t.get("progress_pct"), t.get("start_time"), t.get("end_time"), t.get("color"), len(t.get("reports") or [])) for t in tasks],
            ensure_ascii=False,
        )
        if sig != self._last_tasks_sig:
            self._last_tasks_sig = sig
            self._rebuild_tasks(tasks)

    def _rebuild_tasks(self, tasks: list[dict]) -> None:
        while self.tasks_lay.count():
            item = self.tasks_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not tasks:
            empty = QLabel("Chưa có nhiệm vụ nào trên giấy Note.\nGõ nhiệm vụ ở ô bên dưới hoặc thêm lịch trình trong HyperDM!")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #94a3b8; font-size: 11.5px; padding: 24px 8px;")
            self.tasks_lay.addWidget(empty)
            self.tasks_lay.addStretch()
            return

        for t in tasks[:35]:
            done = t.get("status") == "done"
            col_key = str(t.get("color") or "yellow")
            fg, bg, brd = COLOR_ACCENTS.get(col_key, COLOR_ACCENTS["yellow"])
            if done:
                bg = "rgba(30, 41, 59, 0.45)"
                brd = "rgba(71, 85, 105, 0.45)"

            row = QFrame()
            row.setStyleSheet(
                f"QFrame {{ background: {bg}; border: 1px solid {brd}; border-radius: 9px; }}"
            )
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(8, 6, 8, 6)
            rlay.setSpacing(7)

            cb = QCheckBox()
            cb.setChecked(done)
            tid = str(t.get("id") or "")
            cb.clicked.connect(lambda _=False, x=tid: self._send_action({"action": "toggle_done", "task_id": x}))
            rlay.addWidget(cb, 0, Qt.AlignmentFlag.AlignTop)

            info = QVBoxLayout()
            info.setSpacing(2)
            title_lbl = QLabel(str(t.get("title") or ""))
            title_lbl.setWordWrap(True)
            title_lbl.setStyleSheet(
                f"color: {'#94a3b8' if done else '#f8fafc'}; font-size: 12px; font-weight: 700; border: none;"
                + (" text-decoration: line-through;" if done else "")
            )
            info.addWidget(title_lbl)

            slot_parts = []
            if t.get("start_time") or t.get("end_time"):
                slot_parts.append(f"🕒 {t.get('start_time') or '--'}→{t.get('end_time') or '--'}")
            slot_parts.append(f"{t.get('progress_pct', 0)}%")
            rep_n = len(t.get("reports") or [])
            if rep_n:
                slot_parts.append(f"📋{rep_n}")
            if (t.get("auto_check") or {}).get("type", "none") != "none":
                slot_parts.append("🤖Tự kiểm tra")

            sub_lbl = QLabel(" • ".join(slot_parts))
            sub_lbl.setStyleSheet(f"color: {fg if not done else '#64748b'}; font-size: 10.5px; border: none;")
            info.addWidget(sub_lbl)
            rlay.addLayout(info, 1)

            self.tasks_lay.addWidget(row)

        self.tasks_lay.addStretch()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None


def main() -> int:
    if len(sys.argv) < 3:
        base = Path.home() / ".hyperdm" / "sticky_notes"
        state_file = base / "widget_state.json"
        action_file = base / "widget_action.json"
    else:
        state_file = Path(sys.argv[1])
        action_file = Path(sys.argv[2])

    try:
        app = QApplication(sys.argv)
        app.setApplicationName("HyperNote")
        w = DesktopStickyNoteBoard(state_file, action_file)
        w.show()
        w.raise_()
        w.activateWindow()
        return app.exec()
    except Exception:
        import traceback
        try:
            err_log = Path.home() / ".hyperdm" / "sticky_notes" / "widget_error.log"
            err_log.parent.mkdir(parents=True, exist_ok=True)
            err_log.write_text(traceback.format_exc(), encoding="utf-8")
        except Exception:
            pass
        raise


if __name__ == "__main__":
    raise SystemExit(main())

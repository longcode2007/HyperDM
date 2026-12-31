"""
HyperNote Desktop Sticky Note Board (PyQt6 Frameless Native Windows Widget).
- Displays tasks, schedules, progress bars, work/break bell timer (with Reset!),
  in-widget Time-Scheduled Task Composer, in-widget Settings (work/break minutes,
  custom notification sounds upload, opacity), and 8 rich visual Note Templates
  DIRECTLY on the Windows Desktop!
"""
from __future__ import annotations

import datetime
import json
import sys
import time
from pathlib import Path

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QFont, QGuiApplication
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

# 8 Rich Visual Themes for the Desktop Sticky Note Board (both dark & light paper templates!)
THEMES: dict[str, dict[str, str]] = {
    "dark_note": {
        "name": "🌙 Midnight Gold",
        "card_bg": "rgba(15, 23, 42, 240)",
        "card_border": "rgba(250, 204, 21, 0.62)",
        "title_fg": "#fef08a",
        "text_fg": "#f8fafc",
        "muted_fg": "#94a3b8",
        "panel_bg": "rgba(7, 11, 20, 0.80)",
        "panel_border": "rgba(51, 65, 85, 0.88)",
        "btn_bg": "rgba(30, 41, 59, 0.90)",
        "btn_fg": "#e2e8f0",
        "btn_border": "rgba(148, 163, 184, 0.34)",
        "btn_hover": "rgba(56, 189, 248, 0.32)",
        "accent": "#38bdf8",
        "break_accent": "#34d399",
        "primary_bg": "#0ea5e9",
        "primary_fg": "#ffffff",
        "input_bg": "rgba(7, 11, 20, 0.92)",
        "input_fg": "#f8fafc",
        "is_light": "0",
        "font": "Segoe UI",
    },
    "warm_paper": {
        "name": "📜 Giấy Post-it Vàng",
        "card_bg": "rgba(254, 243, 199, 246)",
        "card_border": "rgba(217, 119, 6, 0.72)",
        "title_fg": "#78350f",
        "text_fg": "#292524",
        "muted_fg": "#78716c",
        "panel_bg": "rgba(253, 230, 138, 0.62)",
        "panel_border": "rgba(217, 119, 6, 0.42)",
        "btn_bg": "rgba(255, 251, 235, 0.92)",
        "btn_fg": "#451a03",
        "btn_border": "rgba(217, 119, 6, 0.45)",
        "btn_hover": "rgba(245, 158, 11, 0.32)",
        "accent": "#b45309",
        "break_accent": "#047857",
        "primary_bg": "#d97706",
        "primary_fg": "#ffffff",
        "input_bg": "rgba(255, 251, 235, 0.96)",
        "input_fg": "#292524",
        "is_light": "1",
        "font": "Segoe UI",
    },
    "sakura": {
        "name": "🌸 Sakura Pastel",
        "card_bg": "rgba(255, 241, 242, 246)",
        "card_border": "rgba(244, 63, 94, 0.58)",
        "title_fg": "#9f1239",
        "text_fg": "#4c0519",
        "muted_fg": "#9f4a62",
        "panel_bg": "rgba(255, 228, 230, 0.76)",
        "panel_border": "rgba(251, 113, 133, 0.46)",
        "btn_bg": "rgba(255, 255, 255, 0.92)",
        "btn_fg": "#881337",
        "btn_border": "rgba(244, 63, 94, 0.38)",
        "btn_hover": "rgba(244, 63, 94, 0.22)",
        "accent": "#e11d48",
        "break_accent": "#059669",
        "primary_bg": "#f43f5e",
        "primary_fg": "#ffffff",
        "input_bg": "rgba(255, 255, 255, 0.96)",
        "input_fg": "#4c0519",
        "is_light": "1",
        "font": "Segoe UI",
    },
    "matcha": {
        "name": "🍵 Matcha Zen",
        "card_bg": "rgba(236, 253, 245, 246)",
        "card_border": "rgba(16, 185, 129, 0.62)",
        "title_fg": "#065f46",
        "text_fg": "#064e3b",
        "muted_fg": "#4d7c6b",
        "panel_bg": "rgba(209, 250, 229, 0.75)",
        "panel_border": "rgba(16, 185, 129, 0.42)",
        "btn_bg": "rgba(255, 255, 255, 0.92)",
        "btn_fg": "#064e3b",
        "btn_border": "rgba(16, 185, 129, 0.42)",
        "btn_hover": "rgba(16, 185, 129, 0.24)",
        "accent": "#059669",
        "break_accent": "#0284c7",
        "primary_bg": "#10b981",
        "primary_fg": "#ffffff",
        "input_bg": "rgba(255, 255, 255, 0.96)",
        "input_fg": "#064e3b",
        "is_light": "1",
        "font": "Segoe UI",
    },
    "cyber_neon": {
        "name": "⚡ Cyber Neon",
        "card_bg": "rgba(18, 7, 38, 242)",
        "card_border": "rgba(34, 211, 238, 0.80)",
        "title_fg": "#22d3ee",
        "text_fg": "#f5f3ff",
        "muted_fg": "#c4b5fd",
        "panel_bg": "rgba(30, 12, 62, 0.84)",
        "panel_border": "rgba(232, 121, 249, 0.55)",
        "btn_bg": "rgba(46, 16, 101, 0.90)",
        "btn_fg": "#e9d5ff",
        "btn_border": "rgba(34, 211, 238, 0.45)",
        "btn_hover": "rgba(232, 121, 249, 0.36)",
        "accent": "#22d3ee",
        "break_accent": "#f472b6",
        "primary_bg": "#c026d3",
        "primary_fg": "#ffffff",
        "input_bg": "rgba(15, 5, 32, 0.94)",
        "input_fg": "#f5f3ff",
        "is_light": "0",
        "font": "Segoe UI",
    },
    "ocean_glass": {
        "name": "🌊 Ocean Glass",
        "card_bg": "rgba(8, 32, 50, 238)",
        "card_border": "rgba(56, 189, 248, 0.68)",
        "title_fg": "#7dd3fc",
        "text_fg": "#f0f9ff",
        "muted_fg": "#93c5fd",
        "panel_bg": "rgba(12, 45, 72, 0.82)",
        "panel_border": "rgba(56, 189, 248, 0.42)",
        "btn_bg": "rgba(14, 58, 92, 0.90)",
        "btn_fg": "#e0f2fe",
        "btn_border": "rgba(125, 211, 252, 0.38)",
        "btn_hover": "rgba(56, 189, 248, 0.34)",
        "accent": "#38bdf8",
        "break_accent": "#2dd4bf",
        "primary_bg": "#0284c7",
        "primary_fg": "#ffffff",
        "input_bg": "rgba(7, 25, 42, 0.92)",
        "input_fg": "#f0f9ff",
        "is_light": "0",
        "font": "Segoe UI",
    },
    "cork_board": {
        "name": "📌 Bảng Ghim Gỗ",
        "card_bg": "rgba(59, 35, 20, 244)",
        "card_border": "rgba(251, 191, 36, 0.72)",
        "title_fg": "#fde68a",
        "text_fg": "#fef3c7",
        "muted_fg": "#d6b88d",
        "panel_bg": "rgba(42, 24, 13, 0.84)",
        "panel_border": "rgba(217, 119, 6, 0.55)",
        "btn_bg": "rgba(78, 46, 26, 0.92)",
        "btn_fg": "#fef3c7",
        "btn_border": "rgba(251, 191, 36, 0.42)",
        "btn_hover": "rgba(245, 158, 11, 0.34)",
        "accent": "#fbbf24",
        "break_accent": "#86efac",
        "primary_bg": "#d97706",
        "primary_fg": "#ffffff",
        "input_bg": "rgba(34, 19, 10, 0.92)",
        "input_fg": "#fef3c7",
        "is_light": "0",
        "font": "Segoe UI",
    },
    "retro_pixel": {
        "name": "🕹️ Retro Terminal",
        "card_bg": "rgba(4, 18, 8, 244)",
        "card_border": "rgba(74, 222, 128, 0.78)",
        "title_fg": "#4ade80",
        "text_fg": "#dcfce7",
        "muted_fg": "#86efac",
        "panel_bg": "rgba(2, 12, 5, 0.88)",
        "panel_border": "rgba(34, 197, 94, 0.55)",
        "btn_bg": "rgba(8, 32, 16, 0.92)",
        "btn_fg": "#86efac",
        "btn_border": "rgba(74, 222, 128, 0.45)",
        "btn_hover": "rgba(34, 197, 94, 0.34)",
        "accent": "#4ade80",
        "break_accent": "#facc15",
        "primary_bg": "#16a34a",
        "primary_fg": "#021205",
        "input_bg": "rgba(2, 10, 4, 0.96)",
        "input_fg": "#4ade80",
        "is_light": "0",
        "font": "Consolas",
    },
}

THEME_ORDER = list(THEMES.keys())

COLOR_ACCENTS_DARK = {
    "yellow": ("#fef08a", "rgba(250, 204, 21, 0.14)", "rgba(250, 204, 21, 0.52)"),
    "sky": ("#7dd3fc", "rgba(56, 189, 248, 0.14)", "rgba(56, 189, 248, 0.52)"),
    "mint": ("#6ee7b7", "rgba(52, 211, 153, 0.14)", "rgba(52, 211, 153, 0.52)"),
    "rose": ("#fda4af", "rgba(251, 113, 133, 0.14)", "rgba(251, 113, 133, 0.52)"),
    "violet": ("#c4b5fd", "rgba(167, 139, 250, 0.14)", "rgba(167, 139, 250, 0.52)"),
    "orange": ("#fdba74", "rgba(251, 146, 60, 0.15)", "rgba(251, 146, 60, 0.55)"),
    "lime": ("#bef264", "rgba(163, 230, 53, 0.14)", "rgba(163, 230, 53, 0.52)"),
    "pink": ("#f9a8d4", "rgba(244, 114, 182, 0.14)", "rgba(244, 114, 182, 0.52)"),
}

COLOR_ACCENTS_LIGHT = {
    "yellow": ("#92400e", "rgba(254, 240, 138, 0.72)", "rgba(217, 119, 6, 0.55)"),
    "sky": ("#0369a1", "rgba(224, 242, 254, 0.84)", "rgba(14, 165, 233, 0.55)"),
    "mint": ("#047857", "rgba(209, 250, 229, 0.82)", "rgba(16, 185, 129, 0.55)"),
    "rose": ("#be123c", "rgba(255, 228, 230, 0.84)", "rgba(244, 63, 94, 0.55)"),
    "violet": ("#6d28d9", "rgba(237, 233, 254, 0.84)", "rgba(139, 92, 246, 0.55)"),
    "orange": ("#c2410c", "rgba(255, 237, 213, 0.85)", "rgba(249, 115, 22, 0.55)"),
    "lime": ("#3f6212", "rgba(236, 252, 203, 0.84)", "rgba(132, 204, 22, 0.55)"),
    "pink": ("#be185d", "rgba(252, 231, 243, 0.84)", "rgba(236, 72, 153, 0.55)"),
}

COLOR_DOT_HEX = [
    ("yellow", "#facc15", "Vàng Note"),
    ("sky", "#38bdf8", "Xanh dương"),
    ("mint", "#34d399", "Xanh ngọc"),
    ("rose", "#fb7185", "Đỏ hồng"),
    ("violet", "#a78bfa", "Tím"),
    ("orange", "#fb923c", "Cam"),
    ("lime", "#a3e635", "Xanh chanh"),
    ("pink", "#f472b6", "Hồng phấn"),
]

STICKERS = ["📌", "🔥", "📚", "💼", "🎯", "💡", "🎵", "☕", "🚀", "⭐"]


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
        self._last_sounds_sig = ""
        self._theme_id = "dark_note"
        self._expanded_height = 590
        self._timer_running = False
        self._selected_color = "yellow"
        self._settings_dirty = False
        self._settings_open = False
        self._composer_extra_open = False
        self._last_config: dict = {}

        self.setWindowTitle("HyperNote — Giấy Note HyperDM")
        self._apply_window_flags(True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(366)
        self.setMinimumHeight(420)
        self.resize(366, self._expanded_height)

        screen = QGuiApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            x = max(avail.left() + 12, avail.right() - 386)
            y = max(avail.top() + 12, avail.top() + 24)
            self.move(x, y)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self.card = QFrame()
        self.card.setObjectName("noteCard")
        outer.addWidget(self.card)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(7)

        # ---- 1. TOP DRAG HEADER BAR ----
        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self.title_lbl = QLabel("📝 Giấy Note HyperDM")
        self.title_lbl.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        hdr.addWidget(self.title_lbl, 1)

        self.stat_lbl = QLabel("0/0")
        hdr.addWidget(self.stat_lbl)

        self.btn_theme = QPushButton("🎨")
        self.btn_theme.setToolTip("Đổi nhanh mẫu giấy Note (8 giao diện)")
        self.btn_theme.clicked.connect(self._cycle_theme)
        hdr.addWidget(self.btn_theme)

        self.btn_settings = QPushButton("⚙️")
        self.btn_settings.setToolTip("Cài đặt thời gian, chuông, âm thanh & mẫu Note")
        self.btn_settings.clicked.connect(self._toggle_settings_drawer)
        hdr.addWidget(self.btn_settings)

        self.btn_pin = QPushButton("📌")
        self.btn_pin.setToolTip("Bật / Tắt luôn hiện trên cùng")
        self.btn_pin.clicked.connect(self._toggle_pin)
        hdr.addWidget(self.btn_pin)

        self.btn_min = QPushButton("➖")
        self.btn_min.setToolTip("Thu gọn / Mở rộng giấy Note")
        self.btn_min.clicked.connect(self._toggle_collapse)
        hdr.addWidget(self.btn_min)

        self.btn_close = QPushButton("✕")
        self.btn_close.setToolTip("Ẩn Bảng Giấy Note")
        self.btn_close.clicked.connect(QApplication.quit)
        hdr.addWidget(self.btn_close)
        root.addLayout(hdr)

        # ---- 2. COLLAPSIBLE BODY ----
        self.body = QWidget()
        body_lay = QVBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(7)
        root.addWidget(self.body, 1)

        # Alert Banner
        self.alert_lbl = QLabel("")
        self.alert_lbl.setWordWrap(True)
        self.alert_lbl.hide()
        body_lay.addWidget(self.alert_lbl)

        # ---- 3. TIMER STRIP (WITH RESET BUTTON!) ----
        self.timer_box = QFrame()
        t_lay = QHBoxLayout(self.timer_box)
        t_lay.setContentsMargins(8, 6, 8, 6)
        t_lay.setSpacing(4)

        self.timer_lbl = QLabel("⏱️ 45:00 · Sẵn sàng")
        self.timer_lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        t_lay.addWidget(self.timer_lbl, 1)

        self.timer_btns: list[QPushButton] = []
        self.btn_work = QPushButton("▶")
        self.btn_work.setToolTip("Bắt đầu phiên làm việc")
        self.btn_work.clicked.connect(lambda: self._send_action({"action": "timer", "cmd": "start_work"}))

        self.btn_break = QPushButton("☕")
        self.btn_break.setToolTip("Bắt đầu giờ nghỉ giữa quãng")
        self.btn_break.clicked.connect(lambda: self._send_action({"action": "timer", "cmd": "start_break"}))

        self.btn_pause = QPushButton("⏸")
        self.btn_pause.setToolTip("Tạm dừng / Tiếp tục đồng hồ")
        self.btn_pause.clicked.connect(self._toggle_pause_resume)

        self.btn_reset = QPushButton("↺")
        self.btn_reset.setToolTip("Reset đồng hồ về mặc định")
        self.btn_reset.clicked.connect(lambda: self._send_action({"action": "timer", "cmd": "reset"}))

        self.btn_bell = QPushButton("🔔")
        self.btn_bell.setToolTip("Nghe thử chuông thông báo")
        self.btn_bell.clicked.connect(lambda: self._send_action({"action": "timer", "cmd": "test_bell"}))

        for b in (self.btn_work, self.btn_break, self.btn_pause, self.btn_reset, self.btn_bell):
            self.timer_btns.append(b)
            t_lay.addWidget(b)
        body_lay.addWidget(self.timer_box)

        # ---- 4. IN-WIDGET SETTINGS DRAWER (LIKE INSIDE THE APP!) ----
        self.settings_box = QFrame()
        s_lay = QVBoxLayout(self.settings_box)
        s_lay.setContentsMargins(9, 8, 9, 8)
        s_lay.setSpacing(6)

        s_hdr = QHBoxLayout()
        self.s_title = QLabel("⚙️ Cài đặt Giấy Note & Chuông")
        self.s_title.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        s_hdr.addWidget(self.s_title, 1)
        self.btn_close_settings = QPushButton("✕")
        self.btn_close_settings.setToolTip("Đóng cài đặt")
        self.btn_close_settings.clicked.connect(self._toggle_settings_drawer)
        s_hdr.addWidget(self.btn_close_settings)
        s_lay.addLayout(s_hdr)

        # Row: Work min + Break min
        row_tm = QHBoxLayout()
        row_tm.setSpacing(6)
        self.lbl_work_m = QLabel("Làm (p):")
        self.sp_work = QSpinBox()
        self.sp_work.setRange(1, 240)
        self.sp_work.setValue(45)
        self.sp_work.valueChanged.connect(self._mark_settings_dirty)

        self.lbl_break_m = QLabel("Nghỉ (p):")
        self.sp_break = QSpinBox()
        self.sp_break.setRange(1, 90)
        self.sp_break.setValue(10)
        self.sp_break.valueChanged.connect(self._mark_settings_dirty)

        row_tm.addWidget(self.lbl_work_m)
        row_tm.addWidget(self.sp_work, 1)
        row_tm.addWidget(self.lbl_break_m)
        row_tm.addWidget(self.sp_break, 1)
        s_lay.addLayout(row_tm)

        # Row: Theme Selector (8 visual templates!)
        row_th = QHBoxLayout()
        row_th.setSpacing(6)
        self.lbl_theme = QLabel("Mẫu Note:")
        self.cb_theme = QComboBox()
        for tid in THEME_ORDER:
            self.cb_theme.addItem(THEMES[tid]["name"], tid)
        self.cb_theme.currentIndexChanged.connect(self._on_theme_combo_changed)
        row_th.addWidget(self.lbl_theme)
        row_th.addWidget(self.cb_theme, 1)
        s_lay.addLayout(row_th)

        # Row: Sound Selector + Test + Upload Custom Sound + Delete Custom Sound
        row_snd = QHBoxLayout()
        row_snd.setSpacing(4)
        self.lbl_snd = QLabel("Chuông:")
        self.cb_sound = QComboBox()
        self.cb_sound.currentIndexChanged.connect(self._on_sound_combo_changed)

        self.btn_snd_test = QPushButton("🔊")
        self.btn_snd_test.setToolTip("Nghe thử âm thanh đang chọn")
        self.btn_snd_test.clicked.connect(self._test_selected_sound)

        self.btn_snd_add = QPushButton("📂+")
        self.btn_snd_add.setToolTip("Thêm âm thanh thông báo tùy ý (.mp3 / .wav / .ogg / .m4a)")
        self.btn_snd_add.clicked.connect(self._pick_custom_sound)

        self.btn_snd_del = QPushButton("🗑️")
        self.btn_snd_del.setToolTip("Xóa âm thanh tùy chỉnh đang chọn")
        self.btn_snd_del.clicked.connect(self._delete_selected_sound)
        self.btn_snd_del.hide()

        row_snd.addWidget(self.lbl_snd)
        row_snd.addWidget(self.cb_sound, 1)
        row_snd.addWidget(self.btn_snd_test)
        row_snd.addWidget(self.btn_snd_add)
        row_snd.addWidget(self.btn_snd_del)
        s_lay.addLayout(row_snd)

        # Row: Checkboxes + Opacity Slider
        row_chk = QHBoxLayout()
        row_chk.setSpacing(8)
        self.chk_bell = QCheckBox("Bật chuông")
        self.chk_bell.setChecked(True)
        self.chk_bell.stateChanged.connect(self._mark_settings_dirty)

        self.chk_autobreak = QCheckBox("Tự chuyển nghỉ")
        self.chk_autobreak.setChecked(True)
        self.chk_autobreak.stateChanged.connect(self._mark_settings_dirty)
        row_chk.addWidget(self.chk_bell)
        row_chk.addWidget(self.chk_autobreak)
        s_lay.addLayout(row_chk)

        row_op = QHBoxLayout()
        row_op.setSpacing(6)
        self.lbl_opacity = QLabel("Độ mờ: 94%")
        self.sl_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sl_opacity.setRange(55, 100)
        self.sl_opacity.setValue(94)
        self.sl_opacity.valueChanged.connect(self._on_opacity_slide)
        row_op.addWidget(self.lbl_opacity)
        row_op.addWidget(self.sl_opacity, 1)
        s_lay.addLayout(row_op)

        self.btn_save_cfg = QPushButton("💾 Lưu cài đặt & Đồng bộ App")
        self.btn_save_cfg.clicked.connect(self._save_settings)
        s_lay.addWidget(self.btn_save_cfg)

        self.settings_box.hide()
        body_lay.addWidget(self.settings_box)

        # ---- 5. SCROLLABLE TASK LIST ----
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

        # ---- 6. TASK COMPOSER WITH CUSTOM SCHEDULE TIME, STICKER, PRIORITY & COLOR ----
        self.composer_box = QFrame()
        c_lay = QVBoxLayout(self.composer_box)
        c_lay.setContentsMargins(7, 7, 7, 7)
        c_lay.setSpacing(6)

        add_row = QHBoxLayout()
        add_row.setSpacing(4)
        self.quick_inp = QLineEdit()
        self.quick_inp.setPlaceholderText("+ Thêm nhiệm vụ (bấm 🕒 để hẹn giờ)...")
        self.quick_inp.returnPressed.connect(self._quick_add)
        add_row.addWidget(self.quick_inp, 1)

        self.btn_time_toggle = QPushButton("🕒")
        self.btn_time_toggle.setToolTip("Tùy chỉnh thời gian, màu giấy, sticker & ưu tiên")
        self.btn_time_toggle.clicked.connect(self._toggle_composer_extra)
        add_row.addWidget(self.btn_time_toggle)

        self.btn_add = QPushButton("➕")
        self.btn_add.setToolTip("Thêm nhiệm vụ lên Giấy Note")
        self.btn_add.clicked.connect(self._quick_add)
        add_row.addWidget(self.btn_add)
        c_lay.addLayout(add_row)

        # Expandable Time & Style Controls
        self.composer_extra = QWidget()
        ce_lay = QVBoxLayout(self.composer_extra)
        ce_lay.setContentsMargins(0, 2, 0, 0)
        ce_lay.setSpacing(5)

        t_row = QHBoxLayout()
        t_row.setSpacing(4)
        self.inp_start = QLineEdit()
        self.inp_start.setPlaceholderText("Từ HH:MM")
        self.inp_start.setMaxLength(5)
        self.inp_start.setFixedWidth(68)

        self.lbl_arrow = QLabel("→")
        self.inp_end = QLineEdit()
        self.inp_end.setPlaceholderText("Đến HH:MM")
        self.inp_end.setMaxLength(5)
        self.inp_end.setFixedWidth(72)

        self.quick_dur_btns: list[QPushButton] = []
        for label, mins in [("+30p", 30), ("+1h", 60), ("+2h", 120)]:
            qb = QPushButton(label)
            qb.setToolTip(f"Hẹn từ bây giờ đến {label} nữa")
            qb.clicked.connect(lambda _=False, m=mins: self._fill_quick_slot(m))
            self.quick_dur_btns.append(qb)

        self.btn_clear_time = QPushButton("✕")
        self.btn_clear_time.setToolTip("Xóa giờ hẹn")
        self.btn_clear_time.clicked.connect(self._clear_time_slot)
        self.quick_dur_btns.append(self.btn_clear_time)

        t_row.addWidget(self.inp_start)
        t_row.addWidget(self.lbl_arrow)
        t_row.addWidget(self.inp_end)
        for qb in self.quick_dur_btns:
            t_row.addWidget(qb)
        ce_lay.addLayout(t_row)

        # Row: Sticker + Priority + 8 Color Dots
        meta_row = QHBoxLayout()
        meta_row.setSpacing(4)
        self.cb_sticker = QComboBox()
        for st in STICKERS:
            self.cb_sticker.addItem(st, st)
        self.cb_sticker.setFixedWidth(52)

        self.cb_prio = QComboBox()
        self.cb_prio.addItem("🟡 Vừa", "medium")
        self.cb_prio.addItem("🔴 Gấp", "high")
        self.cb_prio.addItem("🟢 Nhẹ", "low")
        self.cb_prio.setFixedWidth(76)

        meta_row.addWidget(self.cb_sticker)
        meta_row.addWidget(self.cb_prio)
        meta_row.addStretch()

        self.color_btns: dict[str, QPushButton] = {}
        for col_id, hex_col, tip in COLOR_DOT_HEX:
            db = QPushButton("")
            db.setFixedSize(18, 18)
            db.setToolTip(tip)
            db.clicked.connect(lambda _=False, c=col_id: self._select_card_color(c))
            self.color_btns[col_id] = db
            meta_row.addWidget(db)
        ce_lay.addLayout(meta_row)

        self.composer_extra.hide()
        c_lay.addWidget(self.composer_extra)
        body_lay.addWidget(self.composer_box)

        self._apply_theme("dark_note")
        self._refresh_color_dots()

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_state)
        self.poll_timer.start(650)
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

    def _apply_theme(self, theme_id: str) -> None:
        if theme_id not in THEMES:
            theme_id = "dark_note"
        self._theme_id = theme_id
        th = THEMES[theme_id]
        font_fam = th.get("font", "Segoe UI")

        self.card.setStyleSheet(
            f"#noteCard {{ background-color: {th['card_bg']}; border: 1.8px solid {th['card_border']}; border-radius: 15px; }}"
        )
        self.title_lbl.setFont(QFont(font_fam, 11, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet(f"color: {th['title_fg']};")
        self.stat_lbl.setStyleSheet(
            f"background: {th['panel_bg']}; color: {th['accent']}; border: 1px solid {th['panel_border']};"
            f"border-radius: 9px; padding: 2px 7px; font-size: 10px; font-weight: 700;"
        )

        btn_css = (
            f"QPushButton {{ background: {th['btn_bg']}; color: {th['btn_fg']}; border: 1px solid {th['btn_border']};"
            f" border-radius: 6px; padding: 2px 6px; font-size: 11px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: {th['btn_hover']}; border-color: {th['accent']}; }}"
        )
        for b in (
            self.btn_theme, self.btn_settings, self.btn_pin, self.btn_min, self.btn_close,
            self.btn_close_settings, self.btn_snd_test, self.btn_snd_add, self.btn_snd_del,
            self.btn_time_toggle, *self.timer_btns, *self.quick_dur_btns,
        ):
            b.setStyleSheet(btn_css)

        primary_css = (
            f"QPushButton {{ background: {th['primary_bg']}; color: {th['primary_fg']}; border: none;"
            f" border-radius: 8px; padding: 5px 10px; font-size: 11.5px; font-weight: 700; }}"
            f"QPushButton:hover {{ opacity: 0.9; }}"
        )
        self.btn_add.setStyleSheet(primary_css)
        self.btn_save_cfg.setStyleSheet(primary_css)

        panel_css = f"QFrame {{ background: {th['panel_bg']}; border: 1px solid {th['panel_border']}; border-radius: 10px; }}"
        self.timer_box.setStyleSheet(panel_css)
        self.settings_box.setStyleSheet(panel_css)
        self.composer_box.setStyleSheet(panel_css)

        self.alert_lbl.setStyleSheet(
            f"background: rgba(245, 158, 11, 0.22); color: {th['title_fg']}; border: 1px solid {th['card_border']};"
            f"border-radius: 8px; padding: 6px 8px; font-size: 11px; font-weight: 700;"
        )

        lbl_css = f"color: {th['text_fg']}; font-size: 11px; border: none;"
        for lb in (self.s_title, self.lbl_work_m, self.lbl_break_m, self.lbl_theme, self.lbl_snd, self.lbl_opacity, self.lbl_arrow):
            lb.setStyleSheet(lbl_css)
        chk_css = f"QCheckBox {{ color: {th['text_fg']}; font-size: 11px; border: none; }}"
        self.chk_bell.setStyleSheet(chk_css)
        self.chk_autobreak.setStyleSheet(chk_css)

        inp_css = (
            f"QLineEdit, QSpinBox, QComboBox {{ background: {th['input_bg']}; color: {th['input_fg']};"
            f" border: 1px solid {th['panel_border']}; border-radius: 7px; padding: 4px 7px; font-size: 11px; }}"
            f"QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color: {th['accent']}; }}"
            f"QComboBox QAbstractItemView {{ background: {th['input_bg']}; color: {th['input_fg']}; selection-background-color: {th['primary_bg']}; }}"
        )
        for w in (self.quick_inp, self.inp_start, self.inp_end, self.sp_work, self.sp_break, self.cb_theme, self.cb_sound, self.cb_sticker, self.cb_prio):
            w.setStyleSheet(inp_css)

        self._last_tasks_sig = ""  # force task rows to re-tint cleanly for light/dark theme!

    def _refresh_color_dots(self) -> None:
        border_active = "#ffffff" if THEMES[self._theme_id]["is_light"] == "0" else "#111827"
        for col_id, hex_col, _ in COLOR_DOT_HEX:
            b = self.color_btns[col_id]
            brd = f"2.5px solid {border_active}" if col_id == self._selected_color else "1px solid rgba(128,128,128,0.45)"
            b.setStyleSheet(f"QPushButton {{ background: {hex_col}; border: {brd}; border-radius: 9px; padding: 0; }}")

    def _select_card_color(self, col_id: str) -> None:
        self._selected_color = col_id
        self._refresh_color_dots()

    def _toggle_pin(self) -> None:
        self._apply_window_flags(not self._always_on_top)
        self.btn_pin.setText("📌" if self._always_on_top else "📍")
        self._send_action({"action": "toggle_top"})

    def _toggle_collapse(self) -> None:
        self._collapsed = not self._collapsed
        if self._collapsed:
            self._expanded_height = self.height()
            self.body.hide()
            self.setMinimumHeight(54)
            self.setFixedHeight(54)
            self.btn_min.setText("➕")
        else:
            self.body.show()
            self.setMinimumHeight(420)
            self.setMaximumHeight(920)
            self.resize(366, max(540, self._expanded_height))
            self.btn_min.setText("➖")

    def _toggle_settings_drawer(self) -> None:
        self._settings_open = not self._settings_open
        self.settings_box.setVisible(self._settings_open)
        if self._settings_open and self.height() < 640 and not self._collapsed:
            self.resize(366, 650)

    def _toggle_composer_extra(self) -> None:
        self._composer_extra_open = not self._composer_extra_open
        self.composer_extra.setVisible(self._composer_extra_open)

    def _fill_quick_slot(self, minutes: int) -> None:
        now = datetime.datetime.now()
        end = now + datetime.timedelta(minutes=minutes)
        self.inp_start.setText(now.strftime("%H:%M"))
        self.inp_end.setText(end.strftime("%H:%M"))

    def _clear_time_slot(self) -> None:
        self.inp_start.clear()
        self.inp_end.clear()

    def _cycle_theme(self) -> None:
        idx = (THEME_ORDER.index(self._theme_id) + 1) % len(THEME_ORDER) if self._theme_id in THEME_ORDER else 0
        nxt = THEME_ORDER[idx]
        self._apply_theme(nxt)
        self._refresh_color_dots()
        c_idx = self.cb_theme.findData(nxt)
        if c_idx >= 0:
            self.cb_theme.blockSignals(True)
            self.cb_theme.setCurrentIndex(c_idx)
            self.cb_theme.blockSignals(False)
        self._send_action({"action": "update_config", "config": {"widget_theme": nxt}})
        self._poll_state()

    def _mark_settings_dirty(self) -> None:
        self._settings_dirty = True

    def _on_theme_combo_changed(self) -> None:
        tid = self.cb_theme.currentData()
        if tid and tid != self._theme_id:
            self._settings_dirty = True
            self._apply_theme(str(tid))
            self._refresh_color_dots()

    def _on_sound_combo_changed(self) -> None:
        sid = str(self.cb_sound.currentData() or "")
        self.btn_snd_del.setVisible(sid.startswith("custom_"))
        self._settings_dirty = True

    def _on_opacity_slide(self, val: int) -> None:
        self.lbl_opacity.setText(f"Độ mờ: {val}%")
        self.setWindowOpacity(val / 100.0)
        self._settings_dirty = True

    def _test_selected_sound(self) -> None:
        sid = str(self.cb_sound.currentData() or "chime")
        self._send_action({"action": "timer", "cmd": "test_bell", "sound_id": sid})

    def _pick_custom_sound(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn âm thanh thông báo tùy ý cho HyperNote",
            str(Path.home()),
            "Tệp âm thanh (*.mp3 *.wav *.ogg *.m4a *.flac *.aac *.wma);;Tất cả (*.*)",
        )
        if path:
            self._settings_dirty = False
            self._send_action({"action": "import_sound", "path": path, "label": Path(path).stem})

    def _delete_selected_sound(self) -> None:
        sid = str(self.cb_sound.currentData() or "")
        if sid.startswith("custom_"):
            self._settings_dirty = False
            self._send_action({"action": "delete_sound", "sound_id": sid})

    def _save_settings(self) -> None:
        cfg = {
            "work_minutes": int(self.sp_work.value()),
            "break_minutes": int(self.sp_break.value()),
            "widget_theme": str(self.cb_theme.currentData() or self._theme_id),
            "bell_sound": str(self.cb_sound.currentData() or "chime"),
            "bell_enabled": bool(self.chk_bell.isChecked()),
            "auto_start_break": bool(self.chk_autobreak.isChecked()),
            "widget_opacity": round(self.sl_opacity.value() / 100.0, 2),
        }
        self._settings_dirty = False
        self._send_action({"action": "update_config", "config": cfg})
        self._toggle_settings_drawer()

    def _toggle_pause_resume(self) -> None:
        cmd = "pause" if self._timer_running else "resume"
        self._send_action({"action": "timer", "cmd": cmd})

    def _send_action(self, payload: dict) -> None:
        try:
            tmp = self.action_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.action_file)
        except Exception:
            try:
                self.action_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass

    def _quick_add(self) -> None:
        txt = self.quick_inp.text().strip()
        if not txt:
            return
        self.quick_inp.clear()
        payload = {
            "action": "quick_add",
            "title": txt,
            "start_time": self.inp_start.text().strip()[:5],
            "end_time": self.inp_end.text().strip()[:5],
            "color": self._selected_color,
            "sticker": str(self.cb_sticker.currentData() or "📌"),
            "priority": str(self.cb_prio.currentData() or "medium"),
        }
        self._send_action(payload)

    def _sync_sounds_combo(self, sounds_obj: dict, active_sound: str) -> None:
        sig = json.dumps([sounds_obj, active_sound], ensure_ascii=False)
        if sig == self._last_sounds_sig:
            return
        self._last_sounds_sig = sig
        self.cb_sound.blockSignals(True)
        self.cb_sound.clear()
        for s in (sounds_obj.get("custom") or []):
            self.cb_sound.addItem(f"{s.get('name', '🎶 Tùy chỉnh')} (Riêng)", s.get("id"))
        for s in (sounds_obj.get("builtin") or []):
            self.cb_sound.addItem(str(s.get("name", s.get("id"))), s.get("id"))
        idx = self.cb_sound.findData(active_sound)
        if idx >= 0:
            self.cb_sound.setCurrentIndex(idx)
        self.cb_sound.blockSignals(False)
        self.btn_snd_del.setVisible(str(self.cb_sound.currentData() or "").startswith("custom_"))

    def _poll_state(self) -> None:
        if not self.state_file.is_file():
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return

        cfg = data.get("config") or {}
        self._last_config = cfg

        if not self._settings_dirty:
            op = float(cfg.get("widget_opacity", 0.94))
            self.setWindowOpacity(op)
            th_id = str(cfg.get("widget_theme") or "dark_note")
            if th_id != self._theme_id and th_id in THEMES:
                self._apply_theme(th_id)
                self._refresh_color_dots()
            self.sp_work.blockSignals(True)
            self.sp_work.setValue(int(cfg.get("work_minutes", 45)))
            self.sp_work.blockSignals(False)
            self.sp_break.blockSignals(True)
            self.sp_break.setValue(int(cfg.get("break_minutes", 10)))
            self.sp_break.blockSignals(False)
            self.chk_bell.blockSignals(True)
            self.chk_bell.setChecked(bool(cfg.get("bell_enabled", True)))
            self.chk_bell.blockSignals(False)
            self.chk_autobreak.blockSignals(True)
            self.chk_autobreak.setChecked(bool(cfg.get("auto_start_break", True)))
            self.chk_autobreak.blockSignals(False)
            self.sl_opacity.blockSignals(True)
            self.sl_opacity.setValue(int(round(op * 100)))
            self.lbl_opacity.setText(f"Độ mờ: {int(round(op * 100))}%")
            self.sl_opacity.blockSignals(False)
            t_idx = self.cb_theme.findData(self._theme_id)
            if t_idx >= 0:
                self.cb_theme.blockSignals(True)
                self.cb_theme.setCurrentIndex(t_idx)
                self.cb_theme.blockSignals(False)
            self._sync_sounds_combo(data.get("sounds") or {}, str(cfg.get("bell_sound") or "chime"))

        st = data.get("stats") or {}
        self.stat_lbl.setText(f"✅ {st.get('done', 0)}/{st.get('total', 0)} ({st.get('completion_pct', 0)}%)")

        th = THEMES[self._theme_id]
        tm = data.get("timer") or {}
        phase = tm.get("phase", "idle")
        rem = fmt_mmss(int(tm.get("remaining_sec") or 0))
        running = bool(tm.get("running"))
        self._timer_running = running
        self.btn_pause.setText("⏸" if running else "⏯")

        if phase == "work":
            self.timer_lbl.setText(f"⚡ {rem} · {'Đang làm' if running else 'Tạm dừng'}")
            self.timer_lbl.setStyleSheet(f"color: {th['accent']}; border: none;")
        elif phase == "break":
            self.timer_lbl.setText(f"☕ {rem} · {'Đang nghỉ' if running else 'Tạm dừng'}")
            self.timer_lbl.setStyleSheet(f"color: {th['break_accent']}; border: none;")
        else:
            self.timer_lbl.setText(f"⏱️ {rem} · Sẵn sàng")
            self.timer_lbl.setStyleSheet(f"color: {th['text_fg']}; border: none;")

        al = data.get("latest_alert")
        if al and (time.time() - float(al.get("ts") or 0)) < 16:
            self.alert_lbl.setText(f"{al.get('title', '')}\n{al.get('message', '')}")
            self.alert_lbl.show()
        else:
            self.alert_lbl.hide()

        tasks = [t for t in (data.get("tasks") or []) if t.get("pinned_desktop", True)]
        sig = json.dumps(
            [
                self._theme_id,
                [
                    (
                        t.get("id"), t.get("title"), t.get("status"), t.get("progress_pct"),
                        t.get("start_time"), t.get("end_time"), t.get("color"),
                        t.get("sticker"), t.get("priority"), len(t.get("reports") or []),
                    )
                    for t in tasks
                ],
            ],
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

        th = THEMES[self._theme_id]
        is_light = th["is_light"] == "1"
        palette = COLOR_ACCENTS_LIGHT if is_light else COLOR_ACCENTS_DARK

        if not tasks:
            empty = QLabel("Chưa có nhiệm vụ nào trên giấy Note.\nGõ nhiệm vụ ở ô bên dưới (bấm 🕒 để hẹn giờ) hoặc thêm trong HyperDM!")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet(f"color: {th['muted_fg']}; font-size: 11px; padding: 24px 8px;")
            self.tasks_lay.addWidget(empty)
            self.tasks_lay.addStretch()
            return

        prio_dot = {"high": "🔴", "medium": "🟡", "low": "🟢"}
        for t in tasks[:40]:
            done = t.get("status") == "done"
            col_key = str(t.get("color") or "yellow")
            fg, bg, brd = palette.get(col_key, palette["yellow"])
            if done:
                bg = "rgba(148, 163, 184, 0.16)" if is_light else "rgba(30, 41, 59, 0.45)"
                brd = "rgba(100, 116, 139, 0.35)"

            row = QFrame()
            row.setStyleSheet(f"QFrame {{ background: {bg}; border: 1px solid {brd}; border-radius: 9px; }}")
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(8, 6, 7, 6)
            rlay.setSpacing(6)

            cb = QCheckBox()
            cb.setChecked(done)
            tid = str(t.get("id") or "")
            cb.clicked.connect(lambda _=False, x=tid: self._send_action({"action": "toggle_done", "task_id": x}))
            rlay.addWidget(cb, 0, Qt.AlignmentFlag.AlignTop)

            info = QVBoxLayout()
            info.setSpacing(2)
            sticker = str(t.get("sticker") or "📌")
            title_lbl = QLabel(f"{sticker} {t.get('title') or ''}")
            title_lbl.setWordWrap(True)
            title_color = th["muted_fg"] if done else th["text_fg"]
            title_lbl.setStyleSheet(
                f"color: {title_color}; font-size: 12px; font-weight: 700; border: none;"
                + (" text-decoration: line-through;" if done else "")
            )
            info.addWidget(title_lbl)

            slot_parts = []
            if t.get("start_time") or t.get("end_time"):
                slot_parts.append(f"🕒 {t.get('start_time') or '--'}→{t.get('end_time') or '--'}")
            slot_parts.append(f"{prio_dot.get(t.get('priority'), '🟡')} {t.get('progress_pct', 0)}%")
            rep_n = len(t.get("reports") or [])
            if rep_n:
                slot_parts.append(f"📋{rep_n}")
            if (t.get("auto_check") or {}).get("type", "none") != "none":
                slot_parts.append("🤖Tự kiểm tra")

            sub_lbl = QLabel(" • ".join(slot_parts))
            sub_lbl.setStyleSheet(f"color: {fg if not done else th['muted_fg']}; font-size: 10px; border: none;")
            info.addWidget(sub_lbl)
            rlay.addLayout(info, 1)

            btn_del = QPushButton("✕")
            btn_del.setFixedSize(20, 20)
            btn_del.setToolTip("Xóa nhiệm vụ này")
            btn_del.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {th['muted_fg']}; border: none; font-size: 11px; font-weight: 700; }}"
                f"QPushButton:hover {{ color: #ef4444; }}"
            )
            btn_del.clicked.connect(lambda _=False, x=tid: self._send_action({"action": "delete_task", "task_id": x}))
            rlay.addWidget(btn_del, 0, Qt.AlignmentFlag.AlignTop)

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

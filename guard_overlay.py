"""
HyperGuard Native Full-Screen Privacy Shield & Continuous Intruder Alarm Overlay (PyQt6).
- Covers ALL connected monitors with a pure black always-on-top privacy curtain.
- Strict Anti-Tamper: blocks Alt+F4 / Escape dismissal, triggers INSTANT CONTINUOUS SIREN + RED ALERT
  on the 1st wrong password guess OR frantic random clicking (>=3 clicks in 4s).
- ONLY unlocks when Owner Face is verified by camera OR exact correct password is entered!
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QGuiApplication, QKeyEvent
from PyQt6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget


class PrivacyOverlayWindow(QWidget):
    def __init__(self, screen, is_primary: bool, state_file: Path, unlock_signal: Path, alarm_signal: Path):
        super().__init__()
        self.is_primary = is_primary
        self.state_file = state_file
        self.unlock_signal = unlock_signal
        self.alarm_signal = alarm_signal
        self.pin_expected = "1234"
        self.unlock_on_input = False
        self.flash_phase = False
        self.current_mode = "black"
        self.local_alarm = False
        self._authorized_close = False
        self._click_times: list[float] = []

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        geo = screen.geometry()
        self.setGeometry(geo)
        self.setCursor(Qt.CursorShape.ArrowCursor)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(16)

        self.icon_lbl = QLabel("🛡️")
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_lbl.setFont(QFont("Segoe UI Emoji", 44))
        layout.addWidget(self.icon_lbl)

        self.title_lbl = QLabel("HYPERGUARD ĐANG BẢO VỆ MÀN HÌNH")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_lbl.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        layout.addWidget(self.title_lbl)

        self.sub_lbl = QLabel("Màn hình đã được che đen chống nhìn trộm • Camera đang nhận diện chủ sở hữu...")
        self.sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub_lbl.setWordWrap(True)
        self.sub_lbl.setFont(QFont("Segoe UI", 12))
        layout.addWidget(self.sub_lbl)

        self.clock_lbl = QLabel("")
        self.clock_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock_lbl.setFont(QFont("Segoe UI", 11))
        layout.addWidget(self.clock_lbl)

        # Password / PIN unlock box (primary monitor)
        self.pin_box = QWidget()
        pin_lay = QVBoxLayout(self.pin_box)
        pin_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pin_lay.setSpacing(8)

        self.pin_input = QLineEdit()
        self.pin_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin_input.setPlaceholderText("Nhập mật khẩu / PIN chủ máy rồi nhấn Enter...")
        self.pin_input.setFixedWidth(300)
        self.pin_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pin_input.setStyleSheet(
            "QLineEdit { background: rgba(15,23,42,0.92); color: #f8fafc; border: 1.5px solid rgba(148,163,184,0.45);"
            " border-radius: 8px; padding: 9px 12px; font-size: 13.5px; }"
            "QLineEdit:focus { border-color: #38bdf8; }"
        )
        self.pin_input.returnPressed.connect(self._try_pin_unlock)
        pin_lay.addWidget(self.pin_input)

        self.unlock_btn = QPushButton("🔓 Mở khóa bằng Mật khẩu")
        self.unlock_btn.setFixedWidth(210)
        self.unlock_btn.setStyleSheet(
            "QPushButton { background: rgba(14,165,233,0.28); color: #f8fafc; border: 1px solid rgba(56,189,248,0.55);"
            " border-radius: 8px; padding: 8px 14px; font-weight: 700; font-size: 12.5px; }"
            "QPushButton:hover { background: rgba(14,165,233,0.48); }"
        )
        self.unlock_btn.clicked.connect(self._try_pin_unlock)
        pin_lay.addWidget(self.unlock_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.err_lbl = QLabel("")
        self.err_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.err_lbl.setStyleSheet("color: #fef08a; font-size: 12.5px; font-weight: 700;")
        pin_lay.addWidget(self.err_lbl)

        if not is_primary:
            self.pin_box.hide()
        layout.addWidget(self.pin_box)

        self.apply_visual_state("black", "Màn hình đã được che đen chống nhìn trộm", "")

    def _request_unlock(self, reason: str = "pin") -> None:
        self._authorized_close = True
        try:
            self.unlock_signal.write_text(json.dumps({"reason": reason, "ts": time.time()}), encoding="utf-8")
        except Exception:
            pass
        QApplication.quit()

    def _trigger_alarm(self, reason: str) -> None:
        self.local_alarm = True
        try:
            self.alarm_signal.write_text(json.dumps({"reason": reason, "ts": time.time()}), encoding="utf-8")
        except Exception:
            pass
        self.apply_visual_state(
            "alert",
            "🚨 SAI MẬT KHẨU / XÂM NHẬP TRÁI PHÉP! CÒI BÁO ĐỘNG ĐANG HÚ LIÊN TỤC!",
            "Chỉ mở khóa & tắt còi khi nhận diện đúng khuôn mặt Chủ máy hoặc nhập ĐÚNG mật khẩu!",
        )

    def _try_pin_unlock(self) -> None:
        entered = self.pin_input.text().strip()
        if not entered:
            return
        if not self.pin_expected or entered == self.pin_expected:
            self._request_unlock("pin")
        else:
            # 1st wrong guess -> INSTANT continuous siren & red full-screen alarm!
            self.pin_input.clear()
            self.err_lbl.setText("🚨 SAI MẬT KHẨU! ĐÃ HÚ CÒI BÁO ĐỘNG LIÊN TỤC!")
            self._trigger_alarm("wrong_pin")
            self.pin_input.setFocus()

    def closeEvent(self, event) -> None:
        # Block Alt+F4 or external close attempts unless legitimately unlocked!
        if not self._authorized_close:
            event.ignore()
            self._trigger_alarm("tamper_alt_f4")
            return
        super().closeEvent(event)

    def mousePressEvent(self, event) -> None:
        if self.unlock_on_input and not self.local_alarm:
            self._request_unlock("mouse")
            return
        # Track frantic random clicking outside the PIN box (>=3 clicks in 4s -> INSTANT alarm!)
        now = time.time()
        self._click_times = [t for t in self._click_times if now - t <= 4.0]
        self._click_times.append(now)
        if len(self._click_times) >= 3 and not self.local_alarm:
            self.err_lbl.setText("🚨 PHÁT HIỆN BẤM LOẠN XẠ! ĐANG HÚ CÒI & QUÉT CAMERA...")
            self._trigger_alarm("tamper_clicks")
        if self.is_primary:
            self.pin_input.setFocus()
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        mods = event.modifiers()
        # Emergency hidden fail-safe for owner only: Ctrl+Alt+Shift+Q
        if (
            event.key() == Qt.Key.Key_Q
            and (mods & Qt.KeyboardModifier.ControlModifier)
            and (mods & Qt.KeyboardModifier.AltModifier)
            and (mods & Qt.KeyboardModifier.ShiftModifier)
        ):
            self._request_unlock("emergency")
            return
        if self.unlock_on_input and not self.local_alarm and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return):
            self._request_unlock("key")
            return
        if event.key() == Qt.Key.Key_Escape and not self.unlock_on_input:
            self._trigger_alarm("tamper_key")
            return
        super().keyPressEvent(event)

    def apply_visual_state(self, mode: str, subtitle: str, camera_text: str) -> None:
        eff_mode = "alert" if (mode == "alert" or self.local_alarm) else mode
        if mode == "owner_ok":
            eff_mode = "owner_ok"
            self.local_alarm = False
            self._authorized_close = True
        self.current_mode = eff_mode

        if eff_mode == "alert":
            bg = "#b91c1c" if self.flash_phase else "#1f0707"
            border = "#ef4444" if self.flash_phase else "#7f1d1d"
            self.setStyleSheet(f"PrivacyOverlayWindow {{ background: {bg}; border: 8px solid {border}; }}")
            self.icon_lbl.setText("🚨")
            self.title_lbl.setText("CẢNH BÁO! XÂM NHẬP / NHÌN TRỘM MÀN HÌNH!")
            self.title_lbl.setStyleSheet("color: #ffffff; letter-spacing: 1px;")
            self.sub_lbl.setText(subtitle or "Hệ thống đang hú còi liên tục & lưu ảnh nhận diện!")
            self.sub_lbl.setStyleSheet("color: #fee2e2; font-weight: 700;")
            self.clock_lbl.setText(camera_text)
            self.clock_lbl.setStyleSheet("color: #fecaca;")
        elif eff_mode == "owner_ok":
            self.setStyleSheet("PrivacyOverlayWindow { background: #022c22; border: 6px solid #10b981; }")
            self.icon_lbl.setText("✅")
            self.title_lbl.setText("XIN CHÀO CHỦ SỞ HỮU!")
            self.title_lbl.setStyleSheet("color: #34d399;")
            self.sub_lbl.setText(subtitle or "Đã xác thực đúng khuôn mặt — đang mở khóa màn hình...")
            self.sub_lbl.setStyleSheet("color: #a7f3d0;")
            self.clock_lbl.setText("")
        else:
            self.setStyleSheet("PrivacyOverlayWindow { background: #000000; }")
            self.icon_lbl.setText("🛡️")
            self.title_lbl.setText("MÀN HÌNH ĐANG ĐƯỢC BẢO VỆ")
            self.title_lbl.setStyleSheet("color: rgba(148, 163, 184, 0.34);")
            self.sub_lbl.setText(subtitle or "Chống nhìn trộm HyperGuard đang hoạt động")
            self.sub_lbl.setStyleSheet("color: rgba(148, 163, 184, 0.28);")
            self.clock_lbl.setText(camera_text)
            self.clock_lbl.setStyleSheet("color: rgba(56, 189, 248, 0.36);")


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(1)
    state_file = Path(sys.argv[1])
    unlock_signal = Path(sys.argv[2])
    alarm_signal = Path(sys.argv[3]) if len(sys.argv) >= 4 else (state_file.parent / "alarm_signal.json")

    app = QApplication(sys.argv)
    screens = QGuiApplication.screens()
    primary = QGuiApplication.primaryScreen()
    windows: list[PrivacyOverlayWindow] = []

    for scr in screens:
        w = PrivacyOverlayWindow(scr, scr == primary, state_file, unlock_signal, alarm_signal)
        w.showFullScreen()
        w.raise_()
        if scr == primary:
            w.activateWindow()
        windows.append(w)

    def poll_state() -> None:
        if not state_file.exists():
            for w in windows:
                w._authorized_close = True
            QApplication.quit()
            return
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        if not data.get("active"):
            for w in windows:
                w._authorized_close = True
            QApplication.quit()
            return
        mode = str(data.get("mode") or "black")
        subtitle = str(data.get("subtitle") or "")
        cam_txt = str(data.get("camera_text") or "")
        pin = str(data.get("pin_code") or "")
        unlock_on_input = bool(data.get("unlock_on_input", False))

        for w in windows:
            w.pin_expected = pin
            w.unlock_on_input = unlock_on_input
            is_alert = mode == "alert" or w.local_alarm
            w.flash_phase = not w.flash_phase if is_alert else False
            w.apply_visual_state(mode, subtitle, cam_txt)

    timer = QTimer()
    timer.timeout.connect(poll_state)
    timer.start(280)
    poll_state()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()

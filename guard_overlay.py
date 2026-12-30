"""
HyperGuard Native Full-Screen Privacy Shield & Continuous Intruder Alarm Overlay (PyQt6).
- Covers ALL connected monitors with a pure black always-on-top privacy curtain.
- Pitch-Dark Soft Fill-Glow (`night_glow`): gently illuminates a warm soft halo rim when room has NO light
  so the webcam can still identify the owner accurately in complete darkness!
- Strict Anti-Tamper: blocks Alt+F4 / Escape dismissal, triggers INSTANT CONTINUOUS SIREN + RED ALERT
  on the 1st wrong password guess OR frantic random clicking (>=3 clicks in 4s).
- Voice Passphrase Unlock via Mic: click "🎙️ Đọc mã qua Mic (F2)" to answer your secret question aloud
  and unlock even after a wrong password guess!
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
    def __init__(
        self,
        screen,
        is_primary: bool,
        state_file: Path,
        unlock_signal: Path,
        alarm_signal: Path,
        voice_signal: Path,
    ):
        super().__init__()
        self.is_primary = is_primary
        self.state_file = state_file
        self.unlock_signal = unlock_signal
        self.alarm_signal = alarm_signal
        self.voice_signal = voice_signal
        self.pin_expected = "1234"
        self.unlock_on_input = False
        self.voice_unlock_enabled = True
        self.voice_question = "Câu mật mã bí mật của chủ máy là gì?"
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
        layout.setSpacing(14)

        self.icon_lbl = QLabel("🛡️")
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_lbl.setFont(QFont("Segoe UI Emoji", 44))
        layout.addWidget(self.icon_lbl)

        self.title_lbl = QLabel("HYPERGUARD ĐANG BẢO VỆ MÀN HÌNH")
        self.title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_lbl.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        layout.addWidget(self.title_lbl)

        self.sub_lbl = QLabel("Màn hình đã được che đen chống nhìn trộm • Camera 3D Ngày/Đêm đang giám sát...")
        self.sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub_lbl.setWordWrap(True)
        self.sub_lbl.setFont(QFont("Segoe UI", 12))
        layout.addWidget(self.sub_lbl)

        self.clock_lbl = QLabel("")
        self.clock_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock_lbl.setFont(QFont("Segoe UI", 11))
        layout.addWidget(self.clock_lbl)

        # Password + Voice Mic Unlock box (primary monitor)
        self.pin_box = QWidget()
        pin_lay = QVBoxLayout(self.pin_box)
        pin_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pin_lay.setSpacing(8)

        self.pin_input = QLineEdit()
        self.pin_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pin_input.setPlaceholderText("Nhập mật khẩu / PIN chủ máy rồi nhấn Enter...")
        self.pin_input.setFixedWidth(320)
        self.pin_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pin_input.setStyleSheet(
            "QLineEdit { background: rgba(15,23,42,0.92); color: #f8fafc; border: 1.5px solid rgba(148,163,184,0.45);"
            " border-radius: 8px; padding: 9px 12px; font-size: 13.5px; }"
            "QLineEdit:focus { border-color: #38bdf8; }"
        )
        self.pin_input.returnPressed.connect(self._try_pin_unlock)
        pin_lay.addWidget(self.pin_input)

        self.unlock_btn = QPushButton("🔓 Mở khóa bằng Mật khẩu")
        self.unlock_btn.setFixedWidth(250)
        self.unlock_btn.setStyleSheet(
            "QPushButton { background: rgba(14,165,233,0.28); color: #f8fafc; border: 1px solid rgba(56,189,248,0.55);"
            " border-radius: 8px; padding: 8px 14px; font-weight: 700; font-size: 12.5px; }"
            "QPushButton:hover { background: rgba(14,165,233,0.48); }"
        )
        self.unlock_btn.clicked.connect(self._try_pin_unlock)
        pin_lay.addWidget(self.unlock_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        # Voice Passphrase Unlock via Microphone
        self.voice_q_lbl = QLabel("")
        self.voice_q_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.voice_q_lbl.setWordWrap(True)
        self.voice_q_lbl.setStyleSheet("color: #7dd3fc; font-size: 11.5px; font-weight: 600; margin-top: 4px;")
        pin_lay.addWidget(self.voice_q_lbl)

        self.voice_btn = QPushButton("🎙️ Đọc mã / Trả lời qua Mic (F2)")
        self.voice_btn.setFixedWidth(270)
        self.voice_btn.setStyleSheet(
            "QPushButton { background: rgba(16,185,129,0.28); color: #ecfdf5; border: 1.5px solid rgba(52,211,153,0.7);"
            " border-radius: 8px; padding: 9px 14px; font-weight: 700; font-size: 12.5px; }"
            "QPushButton:hover { background: rgba(16,185,129,0.52); }"
        )
        self.voice_btn.clicked.connect(self._request_voice_unlock)
        pin_lay.addWidget(self.voice_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self.err_lbl = QLabel("")
        self.err_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.err_lbl.setWordWrap(True)
        self.err_lbl.setStyleSheet("color: #fef08a; font-size: 12.5px; font-weight: 700;")
        pin_lay.addWidget(self.err_lbl)

        if not is_primary:
            self.pin_box.hide()
        layout.addWidget(self.pin_box)

        self.apply_visual_state("black", "Màn hình đã được che đen chống nhìn trộm", "", False, "")

    def _request_unlock(self, reason: str = "pin") -> None:
        self._authorized_close = True
        try:
            self.unlock_signal.write_text(json.dumps({"reason": reason, "ts": time.time()}), encoding="utf-8")
        except Exception:
            pass
        QApplication.quit()

    def _request_voice_unlock(self) -> None:
        if not self.voice_unlock_enabled:
            return
        self.err_lbl.setText("🎙️ ĐANG BẬT MICRO (4 giây) — Hãy đọc rõ câu trả lời bí mật ngay!")
        try:
            self.voice_signal.write_text(json.dumps({"ts": time.time()}), encoding="utf-8")
        except Exception:
            pass

    def _trigger_alarm(self, reason: str) -> None:
        self.local_alarm = True
        try:
            self.alarm_signal.write_text(json.dumps({"reason": reason, "ts": time.time()}), encoding="utf-8")
        except Exception:
            pass
        extra = " Hoặc bấm [🎙️ Đọc mã qua Mic (F2)] để trả lời câu hỏi bí mật!" if self.voice_unlock_enabled else ""
        self.apply_visual_state(
            "alert",
            "🚨 SAI MẬT KHẨU / XÂM NHẬP TRÁI PHÉP! CÒI BÁO ĐỘNG ĐANG HÚ LIÊN TỤC!",
            f"Nhìn Camera 3D, nhập ĐÚNG mật khẩu{extra}",
            False,
            "",
        )

    def _try_pin_unlock(self) -> None:
        entered = self.pin_input.text().strip()
        if not entered:
            return
        if not self.pin_expected or entered == self.pin_expected:
            self._request_unlock("pin")
        else:
            self.pin_input.clear()
            hint = " Bấm [🎙️ Đọc mã qua Mic (F2)] để mở bằng câu trả lời bí mật!" if self.voice_unlock_enabled else ""
            self.err_lbl.setText(f"🚨 SAI MẬT KHẨU! ĐÃ HÚ CÒI BÁO ĐỘNG LIÊN TỤC!{hint}")
            self._trigger_alarm("wrong_pin")
            self.pin_input.setFocus()

    def closeEvent(self, event) -> None:
        if not self._authorized_close:
            event.ignore()
            self._trigger_alarm("tamper_alt_f4")
            return
        super().closeEvent(event)

    def mousePressEvent(self, event) -> None:
        if self.unlock_on_input and not self.local_alarm:
            self._request_unlock("mouse")
            return
        now = time.time()
        self._click_times = [t for t in self._click_times if now - t <= 4.0]
        self._click_times.append(now)
        if len(self._click_times) >= 3 and not self.local_alarm:
            self.err_lbl.setText("🚨 PHÁT HIỆN BẤM LOẠN XẠ! ĐANG HÚ CÒI & QUÉT CAMERA 3D...")
            self._trigger_alarm("tamper_clicks")
        if self.is_primary:
            self.pin_input.setFocus()
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        mods = event.modifiers()
        if (
            event.key() == Qt.Key.Key_Q
            and (mods & Qt.KeyboardModifier.ControlModifier)
            and (mods & Qt.KeyboardModifier.AltModifier)
            and (mods & Qt.KeyboardModifier.ShiftModifier)
        ):
            self._request_unlock("emergency")
            return
        if event.key() == Qt.Key.Key_F2 and self.voice_unlock_enabled:
            self._request_voice_unlock()
            return
        if self.unlock_on_input and not self.local_alarm and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return):
            self._request_unlock("key")
            return
        if event.key() == Qt.Key.Key_Escape and not self.unlock_on_input:
            self._trigger_alarm("tamper_key")
            return
        super().keyPressEvent(event)

    def apply_visual_state(
        self,
        mode: str,
        subtitle: str,
        camera_text: str,
        night_glow: bool = False,
        voice_status: str = "",
    ) -> None:
        if self.is_primary:
            self.voice_btn.setVisible(self.voice_unlock_enabled)
            self.voice_q_lbl.setVisible(self.voice_unlock_enabled)
            if self.voice_unlock_enabled:
                self.voice_q_lbl.setText(f"❓ Câu hỏi giọng nói: {self.voice_question}")
            if voice_status:
                self.err_lbl.setText(voice_status)

        if mode == "voice_listen":
            eff_mode = "voice_listen"
        elif mode == "owner_ok":
            eff_mode = "owner_ok"
            self.local_alarm = False
            self._authorized_close = True
        else:
            eff_mode = "alert" if (mode == "alert" or self.local_alarm) else mode
        self.current_mode = eff_mode

        if eff_mode == "voice_listen":
            self.setStyleSheet("PrivacyOverlayWindow { background: #0c243c; border: 8px solid #38bdf8; }")
            self.icon_lbl.setText("🎙️")
            self.title_lbl.setText("ĐANG THU ÂM MẬT MÃ GIỌNG NÓI...")
            self.title_lbl.setStyleSheet("color: #38bdf8;")
            self.sub_lbl.setText(subtitle or "Hãy đọc rõ câu trả lời bí mật vào Micro!")
            self.sub_lbl.setStyleSheet("color: #e0f2fe; font-weight: 700;")
            self.clock_lbl.setText(camera_text)
            self.clock_lbl.setStyleSheet("color: #7dd3fc;")
        elif eff_mode == "alert":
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
            self.sub_lbl.setText(subtitle or "Đã xác thực thành công — đang mở khóa màn hình...")
            self.sub_lbl.setStyleSheet("color: #a7f3d0;")
            self.clock_lbl.setText("")
        else:
            if night_glow:
                # Soft warm-white outer rim fill-light in pitch-black room (keeps center content black/private while softly lighting face for webcam!)
                self.setStyleSheet(
                    "PrivacyOverlayWindow { background: #05070c; border: 26px solid rgba(248, 250, 252, 0.72); }"
                )
            else:
                self.setStyleSheet("PrivacyOverlayWindow { background: #000000; }")
            self.icon_lbl.setText("🌙" if night_glow else "🛡️")
            self.title_lbl.setText("MÀN HÌNH ĐANG ĐƯỢC BẢO VỆ")
            self.title_lbl.setStyleSheet("color: rgba(148, 163, 184, 0.34);")
            self.sub_lbl.setText(
                "Bóng tối hoàn toàn — Đang bật viền bù sáng nhẹ giúp Camera 3D nhận diện mặt"
                if night_glow
                else (subtitle or "Chống nhìn trộm HyperGuard 3D đang hoạt động")
            )
            self.sub_lbl.setStyleSheet("color: rgba(148, 163, 184, 0.35);")
            self.clock_lbl.setText(camera_text)
            self.clock_lbl.setStyleSheet("color: rgba(56, 189, 248, 0.42);")


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(1)
    state_file = Path(sys.argv[1])
    unlock_signal = Path(sys.argv[2])
    alarm_signal = Path(sys.argv[3]) if len(sys.argv) >= 4 else (state_file.parent / "alarm_signal.json")
    voice_signal = Path(sys.argv[4]) if len(sys.argv) >= 5 else (state_file.parent / "voice_signal.json")

    app = QApplication(sys.argv)
    screens = QGuiApplication.screens()
    primary = QGuiApplication.primaryScreen()
    windows: list[PrivacyOverlayWindow] = []

    for scr in screens:
        w = PrivacyOverlayWindow(scr, scr == primary, state_file, unlock_signal, alarm_signal, voice_signal)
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
        voice_on = bool(data.get("voice_unlock_enabled", True))
        voice_q = str(data.get("voice_question") or "Câu mật mã bí mật của chủ máy là gì?")
        voice_st = str(data.get("voice_status") or "")
        night_glow = bool(data.get("night_glow", False))

        for w in windows:
            w.pin_expected = pin
            w.unlock_on_input = unlock_on_input
            w.voice_unlock_enabled = voice_on
            w.voice_question = voice_q
            is_alert = (mode == "alert" or w.local_alarm) and mode != "voice_listen"
            w.flash_phase = not w.flash_phase if is_alert else False
            w.apply_visual_state(mode, subtitle, cam_txt, night_glow, voice_st)

    timer = QTimer()
    timer.timeout.connect(poll_state)
    timer.start(280)
    poll_state()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()

"""
HyperGuard — Anti-Peek Privacy Shield + Local Owner Face Recognition + Intruder Alarm.
Features:
1) System-wide Windows idle timer (ctypes GetLastInputInfo) -> auto black privacy screen after 10-15s idle.
2) Local OpenCV + NumPy biometric face matcher (Spatial LBP + Gradient HOG + Normalized Patch, 100% offline).
3) Camera watches for configurable minutes after screen locks:
   - Recognizes owner -> auto-unlocks smoothly!
   - Detects stranger -> flashes RED ALERT across all monitors + sounds siren alarm + saves intruder photo!
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import datetime
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from .config import BASE_DIR, DATA_DIR

GUARD_DIR = DATA_DIR / "privacy_guard"
INTRUDER_DIR = GUARD_DIR / "intruders"
CONFIG_FILE = GUARD_DIR / "config.json"
OWNER_EMB_FILE = GUARD_DIR / "owner_embeddings.npz"
OWNER_PREVIEW_FILE = GUARD_DIR / "owner_preview.jpg"
STATE_FILE = GUARD_DIR / "overlay_state.json"
UNLOCK_SIGNAL_FILE = GUARD_DIR / "unlock_signal.json"
LOGS_FILE = GUARD_DIR / "events.json"

GUARD_DIR.mkdir(parents=True, exist_ok=True)
INTRUDER_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_GUARD_CONFIG: dict[str, Any] = {
    "enabled": False,
    "idle_seconds": 15,
    "camera_enabled": True,
    "camera_minutes": 5,
    "sound_alarm": True,
    "red_alert": True,
    "auto_unlock_owner": True,
    "unlock_on_input": False,
    "capture_intruder": True,
    "pin_code": "1234",
    "threshold": 0.72,
    "camera_index": 0,
}

_CASCADE: Optional[cv2.CascadeClassifier] = None


def _get_face_cascade() -> cv2.CascadeClassifier:
    global _CASCADE
    if _CASCADE is None:
        xml_path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        _CASCADE = cv2.CascadeClassifier(xml_path)
    return _CASCADE


def get_system_idle_seconds() -> float:
    """Return exact Windows system-wide idle duration (seconds since last mouse/keyboard input)."""
    if sys.platform != "win32":
        return 0.0
    try:
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick_now = ctypes.windll.kernel32.GetTickCount()
            elapsed_ms = (tick_now - lii.dwTime) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
    except Exception:
        pass
    return 0.0


def _compute_lbp_grid(gray: np.ndarray, grid: int = 4) -> np.ndarray:
    """Fast vectorized 8-neighbor Local Binary Pattern histogram over a 4x4 face grid."""
    h, w = gray.shape
    c = gray[1:-1, 1:-1]
    lbp = np.zeros_like(c, dtype=np.uint8)
    neighbors = [
        (0, 0, 1), (0, 1, 2), (0, 2, 4),
        (1, 2, 8), (2, 2, 16), (2, 1, 32),
        (2, 0, 64), (1, 0, 128),
    ]
    for dy, dx, bit in neighbors:
        nb = gray[dy : h - 2 + dy, dx : w - 2 + dx]
        lbp |= ((nb >= c).astype(np.uint8) * bit)

    # Quantize 256 -> 32 bins per cell (4x4x32 = 512 dims) for strong lighting resilience
    lbp_q = (lbp >> 3).astype(np.uint8)
    ch, cw = lbp_q.shape[0] // grid, lbp_q.shape[1] // grid
    hists = []
    for r in range(grid):
        for col in range(grid):
            cell = lbp_q[r * ch : (r + 1) * ch, col * cw : (col + 1) * cw]
            hist = np.bincount(cell.ravel(), minlength=32).astype(np.float32)
            norm = float(np.linalg.norm(hist)) + 1e-6
            hists.append(hist / norm)
    vec = np.concatenate(hists)
    return vec / (float(np.linalg.norm(vec)) + 1e-6)


def _compute_hog_grid(gray: np.ndarray, grid: int = 4) -> np.ndarray:
    """Fast 4x4 spatial gradient orientation histogram capturing facial structure."""
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)
    ang = (np.arctan2(gy, gx) + np.pi) * (8.0 / (2.0 * np.pi))
    bins = np.clip(ang.astype(np.int32), 0, 7)

    ch, cw = gray.shape[0] // grid, gray.shape[1] // grid
    hists = []
    for r in range(grid):
        for col in range(grid):
            b_cell = bins[r * ch : (r + 1) * ch, col * cw : (col + 1) * cw].ravel()
            m_cell = mag[r * ch : (r + 1) * ch, col * cw : (col + 1) * cw].ravel()
            hist = np.bincount(b_cell, weights=m_cell, minlength=8).astype(np.float32)
            norm = float(np.linalg.norm(hist)) + 1e-6
            hists.append(hist / norm)
    vec = np.concatenate(hists)
    return vec / (float(np.linalg.norm(vec)) + 1e-6)


def extract_face_descriptor(bgr_frame: np.ndarray, box: tuple[int, int, int, int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Extract normalized multi-descriptor face biometrics (LBP + HOG + Z-Score Patch)."""
    x, y, w, h = box
    fh, fw = bgr_frame.shape[:2]
    # Focus on inner 84% face region (reduces hair/background sensitivity)
    mx, my = int(w * 0.08), int(h * 0.08)
    x0, y0 = max(0, x + mx), max(0, y + my)
    x1, y1 = min(fw, x + w - mx), min(fh, y + h - my)
    crop = bgr_frame[y0:y1, x0:x1]
    if crop.size == 0:
        crop = bgr_frame[max(0, y) : min(fh, y + h), max(0, x) : min(fw, x + w)]

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray96 = cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    norm96 = clahe.apply(gray96)

    lbp_vec = _compute_lbp_grid(norm96, grid=4)
    hog_vec = _compute_hog_grid(norm96, grid=4)

    patch = cv2.resize(norm96, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    patch -= float(patch.mean())
    patch /= float(np.linalg.norm(patch)) + 1e-6
    return lbp_vec, hog_vec, patch


def detect_faces(bgr_frame: np.ndarray) -> list[tuple[int, int, int, int]]:
    cascade = _get_face_cascade()
    gray = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2GRAY)
    faces = cascade.detectMultiScale(
        gray,
        scaleFactor=1.14,
        minNeighbors=5,
        minSize=(68, 68),
    )
    if faces is None or len(faces) == 0:
        return []
    # Sort largest (closest to screen) first
    return sorted([(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces], key=lambda b: b[2] * b[3], reverse=True)


def compare_face_to_owner(
    desc: tuple[np.ndarray, np.ndarray, np.ndarray],
    owner_db: dict[str, np.ndarray],
) -> float:
    """Return similarity score in [0.0, 1.0] against enrolled owner embeddings."""
    lbp, hog, patch = desc
    lbp_sims = owner_db["lbp"] @ lbp
    hog_sims = owner_db["hog"] @ hog
    patch_sims = np.clip((owner_db["patch"] @ patch + 1.0) * 0.5, 0.0, 1.0)
    combined = 0.45 * lbp_sims + 0.35 * hog_sims + 0.20 * patch_sims
    top_k = np.sort(combined)[-min(3, len(combined)) :]
    return float(np.mean(top_k))


def _open_webcam(camera_index: int = 0) -> cv2.VideoCapture:
    if sys.platform == "win32":
        cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
        if cap.isOpened():
            return cap
        cap.release()
    return cv2.VideoCapture(camera_index)


class PrivacyGuardManager:
    def __init__(self) -> None:
        self.config: dict[str, Any] = self._load_config()
        self.owner_db: Optional[dict[str, np.ndarray]] = self._load_owner_db()
        self.events: list[dict[str, Any]] = self._load_events()
        self.state: str = "idle"  # idle | locked | alert | owner_ok
        self.camera_active: bool = False
        self.camera_remaining_sec: int = 0
        self.last_score: Optional[float] = None
        self.last_status_msg: str = "Sẵn sàng"
        self.overlay_proc: Optional[subprocess.Popen] = None
        self._stop_lock_event = threading.Event()
        self._siren_active = threading.Event()
        self._camera_thread: Optional[threading.Thread] = None
        self._siren_thread: Optional[threading.Thread] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._lock = threading.Lock()
        self._enrolling = False
        self._last_unlock_ts = 0.0

    def _load_config(self) -> dict[str, Any]:
        cfg = dict(DEFAULT_GUARD_CONFIG)
        if CONFIG_FILE.exists():
            try:
                loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                cfg.update(loaded)
            except Exception:
                pass
        return cfg

    def _save_config(self) -> None:
        CONFIG_FILE.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load_owner_db(self) -> Optional[dict[str, np.ndarray]]:
        if not OWNER_EMB_FILE.exists():
            return None
        try:
            npz = np.load(str(OWNER_EMB_FILE))
            return {"lbp": npz["lbp"], "hog": npz["hog"], "patch": npz["patch"]}
        except Exception:
            return None

    def _load_events(self) -> list[dict[str, Any]]:
        if not LOGS_FILE.exists():
            return []
        try:
            return json.loads(LOGS_FILE.read_text(encoding="utf-8"))[:40]
        except Exception:
            return []

    def _add_event(self, kind: str, message: str, score: Optional[float] = None, snapshot_path: Optional[str] = None) -> None:
        entry = {
            "id": f"ev_{int(time.time() * 1000)}",
            "kind": kind,  # lock | owner_unlock | intruder | enroll | unlock
            "message": message,
            "score": round(score * 100, 1) if score is not None else None,
            "snapshot": Path(snapshot_path).name if snapshot_path else None,
            "time": datetime.datetime.now().strftime("%H:%M:%S %d/%m/%Y"),
            "ts": time.time(),
        }
        self.events.insert(0, entry)
        self.events = self.events[:40]
        try:
            LOGS_FILE.write_text(json.dumps(self.events, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _write_overlay_state(self, active: bool, mode: str = "black", subtitle: str = "", camera_text: str = "") -> None:
        payload = {
            "active": active,
            "mode": mode,
            "subtitle": subtitle,
            "camera_text": camera_text,
            "pin_code": str(self.config.get("pin_code") or "1234"),
            "unlock_on_input": bool(self.config.get("unlock_on_input", False)),
            "ts": time.time(),
        }
        try:
            STATE_FILE.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def get_status(self) -> dict[str, Any]:
        owner_preview_url = None
        if OWNER_PREVIEW_FILE.exists():
            try:
                raw = OWNER_PREVIEW_FILE.read_bytes()
                owner_preview_url = f"data:image/jpeg;base64,{base64.b64encode(raw).decode('ascii')}"
            except Exception:
                pass
        sample_count = int(self.owner_db["lbp"].shape[0]) if self.owner_db is not None else 0
        return {
            "config": self.config,
            "state": self.state,
            "camera_active": self.camera_active,
            "camera_remaining_sec": self.camera_remaining_sec,
            "owner_enrolled": self.owner_db is not None and sample_count > 0,
            "owner_samples": sample_count,
            "owner_preview_url": owner_preview_url,
            "idle_seconds_now": round(get_system_idle_seconds(), 1),
            "last_score": round(self.last_score * 100, 1) if self.last_score is not None else None,
            "last_status_msg": self.last_status_msg,
            "events": self.events[:20],
        }

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        for k, v in updates.items():
            if k not in DEFAULT_GUARD_CONFIG:
                continue
            if k == "idle_seconds":
                self.config[k] = max(5, min(600, int(v)))
            elif k == "camera_minutes":
                self.config[k] = max(1, min(30, int(v)))
            elif k == "threshold":
                self.config[k] = max(0.55, min(0.92, float(v)))
            elif k == "pin_code":
                s = str(v or "").strip()
                if s:
                    self.config[k] = s[:12]
            elif k == "camera_index":
                self.config[k] = max(0, min(5, int(v)))
            else:
                self.config[k] = bool(v)
        self._save_config()
        return self.get_status()

    def clear_owner_face(self) -> dict[str, Any]:
        self.owner_db = None
        for p in (OWNER_EMB_FILE, OWNER_PREVIEW_FILE):
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass
        self._add_event("enroll", "Đã xóa dữ liệu khuôn mặt chủ máy.")
        return self.get_status()

    def clear_events(self) -> dict[str, Any]:
        self.events = []
        try:
            LOGS_FILE.write_text("[]", encoding="utf-8")
        except Exception:
            pass
        for f in INTRUDER_DIR.glob("*.jpg"):
            try:
                f.unlink()
            except Exception:
                pass
        return self.get_status()

    def enroll_owner_face_sync(self, num_samples: int = 12) -> dict[str, Any]:
        """Capture owner face samples from webcam and build offline biometric profile."""
        if self.state != "idle":
            raise RuntimeError("Hãy mở khóa màn hình trước khi đăng ký khuôn mặt.")
        self._enrolling = True
        cap = _open_webcam(int(self.config.get("camera_index") or 0))
        try:
            if not cap.isOpened():
                raise RuntimeError("Không mở được Camera (kiểm tra quyền Camera Windows hoặc ứng dụng khác đang dùng webcam).")

            lbps, hogs, patches = [], [], []
            best_crop = None
            t0 = time.time()
            # Warm up sensor 0.4s
            for _ in range(5):
                cap.read()
                time.sleep(0.05)

            while len(lbps) < num_samples and (time.time() - t0) < 10.0:
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.08)
                    continue
                faces = detect_faces(frame)
                if not faces:
                    time.sleep(0.12)
                    continue
                box = faces[0]
                lbp, hog, patch = extract_face_descriptor(frame, box)
                lbps.append(lbp)
                hogs.append(hog)
                patches.append(patch)
                if best_crop is None or len(lbps) == num_samples // 2:
                    x, y, w, h = box
                    fh, fw = frame.shape[:2]
                    pad = int(max(w, h) * 0.25)
                    best_crop = frame[max(0, y - pad) : min(fh, y + h + pad), max(0, x - pad) : min(fw, x + w + pad)].copy()
                time.sleep(0.18)

            if len(lbps) < 4:
                raise RuntimeError("Không thấy rõ khuôn mặt trước camera — hãy nhìn thẳng vào webcam đủ ánh sáng rồi thử lại!")

            np.savez(
                str(OWNER_EMB_FILE),
                lbp=np.stack(lbps),
                hog=np.stack(hogs),
                patch=np.stack(patches),
            )
            if best_crop is not None and best_crop.size > 0:
                best_crop = cv2.resize(best_crop, (240, 240), interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(OWNER_PREVIEW_FILE), best_crop, [int(cv2.IMWRITE_JPEG_QUALITY), 88])

            self.owner_db = self._load_owner_db()
            self._add_event("enroll", f"Đã đăng ký khuôn mặt chủ sở hữu ({len(lbps)} mẫu sinh trắc cục bộ).")
            self.last_status_msg = f"Đã đăng ký thành công ({len(lbps)} mẫu khuôn mặt)"
            return self.get_status()
        finally:
            cap.release()
            self._enrolling = False

    def test_camera_check_sync(self) -> dict[str, Any]:
        """Single-frame webcam check: detect face, compare against owner, return annotated JPEG preview."""
        if self.state != "idle":
            raise RuntimeError("HyperGuard đang ở trạng thái khóa màn hình.")
        cap = _open_webcam(int(self.config.get("camera_index") or 0))
        try:
            if not cap.isOpened():
                raise RuntimeError("Không mở được Camera trên máy tính.")
            frame = None
            for _ in range(6):
                ok, f = cap.read()
                if ok and f is not None:
                    frame = f
                time.sleep(0.05)
            if frame is None:
                raise RuntimeError("Camera không trả về hình ảnh.")

            faces = detect_faces(frame)
            threshold = float(self.config.get("threshold") or 0.72)
            status = "no_face"
            score = None
            label = "Không phát hiện khuôn mặt"

            if faces:
                box = faces[0]
                x, y, w, h = box
                if self.owner_db is not None:
                    desc = extract_face_descriptor(frame, box)
                    score = compare_face_to_owner(desc, self.owner_db)
                    is_owner = score >= threshold
                    status = "owner" if is_owner else "stranger"
                    color = (52, 211, 153) if is_owner else (68, 68, 239)
                    label = f"{'CHU MAY' if is_owner else 'NGUOI LA'} ({score * 100:.0f}%)"
                else:
                    status = "unregistered"
                    color = (245, 158, 11)
                    label = "Chua dang ky chu may"
                cv2.rectangle(frame, (x, y), (x + w, y + h), color, 3)
                cv2.putText(frame, label, (x, max(24, y - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.75, color, 2, cv2.LINE_AA)

            ok_enc, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            data_url = f"data:image/jpeg;base64,{base64.b64encode(buf.tobytes()).decode('ascii')}" if ok_enc else ""
            return {
                "ok": True,
                "status": status,
                "faces_found": len(faces),
                "score": round(score * 100, 1) if score is not None else None,
                "threshold": round(threshold * 100, 1),
                "label": label,
                "preview_url": data_url,
            }
        finally:
            cap.release()

    def _siren_loop(self) -> None:
        """Play loud alternating warning siren while intruder alert is active."""
        try:
            import winsound
        except Exception:
            return
        while not self._stop_lock_event.is_set():
            if self._siren_active.is_set() and self.config.get("sound_alarm", True):
                try:
                    winsound.Beep(1480, 260)
                    if not self._siren_active.is_set() or self._stop_lock_event.is_set():
                        continue
                    winsound.Beep(960, 260)
                except Exception:
                    time.sleep(0.3)
            else:
                time.sleep(0.15)

    def _camera_watch_loop(self) -> None:
        """Watch via webcam for N minutes while privacy screen is black."""
        self.camera_active = True
        watch_secs = max(60, int(self.config.get("camera_minutes") or 5) * 60)
        end_ts = time.time() + watch_secs
        cap = _open_webcam(int(self.config.get("camera_index") or 0))
        if not cap.isOpened():
            self.camera_active = False
            self.last_status_msg = "Màn hình đã khóa (không mở được camera)"
            self._write_overlay_state(True, "black", "Màn hình đã che đen (không phát hiện camera)", "Nhập PIN chủ máy để mở khóa")
            return

        owner_hits = 0
        stranger_hits = 0
        last_stranger_seen = 0.0
        last_snap_ts = 0.0
        threshold = float(self.config.get("threshold") or 0.72)

        try:
            while not self._stop_lock_event.is_set() and time.time() < end_ts:
                rem = max(0, int(end_ts - time.time()))
                self.camera_remaining_sec = rem
                rem_str = f"Camera đang giám sát (còn {rem // 60:02d}:{rem % 60:02d})"

                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.25)
                    continue

                faces = detect_faces(frame)
                if not faces:
                    owner_hits = 0
                    stranger_hits = 0
                    if self.state == "alert" and (time.time() - last_stranger_seen) > 2.8:
                        self.state = "locked"
                        self._siren_active.clear()
                    if self.state != "alert":
                        self._write_overlay_state(True, "black", "Màn hình đang được che đen chống nhìn trộm", rem_str)
                    time.sleep(0.28)
                    continue

                box = faces[0]
                is_owner = False
                score = 0.0
                if self.owner_db is not None:
                    desc = extract_face_descriptor(frame, box)
                    score = compare_face_to_owner(desc, self.owner_db)
                    self.last_score = score
                    is_owner = score >= threshold
                else:
                    # No owner enrolled yet -> treat any face peeking at locked screen as unknown/stranger!
                    is_owner = False
                    score = 0.0

                if is_owner:
                    owner_hits += 1
                    stranger_hits = 0
                    self._siren_active.clear()
                    if owner_hits >= 2 and self.config.get("auto_unlock_owner", True):
                        self.state = "owner_ok"
                        self.last_status_msg = f"Nhận diện đúng Chủ máy ({score * 100:.0f}%) — Tự mở khóa"
                        self._write_overlay_state(
                            True,
                            "owner_ok",
                            f"Đã xác thực đúng chủ sở hữu ({score * 100:.0f}%) — Đang mở khóa...",
                            "",
                        )
                        self._add_event("owner_unlock", "Camera nhận diện đúng chủ sở hữu → Tự mở khóa.", score=score)
                        time.sleep(0.85)
                        self.unlock_screen(reason="face_owner")
                        return
                else:
                    stranger_hits += 1
                    owner_hits = 0
                    last_stranger_seen = time.time()
                    if stranger_hits >= 2:
                        was_alert = self.state == "alert"
                        self.state = "alert"
                        if self.config.get("sound_alarm", True):
                            self._siren_active.set()
                        mode_show = "alert" if self.config.get("red_alert", True) else "black"
                        self._write_overlay_state(
                            True,
                            mode_show,
                            f"PHÁT HIỆN NGƯỜI LẠ NHÌN TRỘM MÀN HÌNH! (Độ khớp chủ máy: {score * 100:.0f}%)",
                            "Đã bật còi cảnh báo & lưu ảnh • Chủ máy hãy nhìn thẳng camera hoặc nhập PIN",
                        )
                        if not was_alert or (time.time() - last_snap_ts) > 8.0:
                            last_snap_ts = time.time()
                            snap_path = None
                            if self.config.get("capture_intruder", True):
                                snap_name = f"intruder_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
                                snap_fp = INTRUDER_DIR / snap_name
                                x, y, w, h = box
                                cv2.rectangle(frame, (x, y), (x + w, y + h), (68, 68, 239), 3)
                                cv2.putText(frame, f"STRANGER ({score * 100:.0f}%)", (x, max(24, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (68, 68, 239), 2)
                                cv2.imwrite(str(snap_fp), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                                snap_path = str(snap_fp)
                            self._add_event("intruder", "🚨 Phát hiện người lạ nhìn trộm màn hình!", score=score, snapshot_path=snap_path)
                            self.last_status_msg = "🚨 Phát hiện người lạ nhìn trộm!"
                time.sleep(0.25)

            # Camera watch time expired -> turn off webcam cleanly while keeping screen black!
            if not self._stop_lock_event.is_set():
                self._siren_active.clear()
                self.state = "locked"
                self._write_overlay_state(
                    True,
                    "black",
                    "Màn hình vẫn đang che đen bảo vệ (Camera đã tự tắt tiết kiệm điện)",
                    "Nhập mã PIN chủ máy để mở khóa",
                )
        finally:
            cap.release()
            self.camera_active = False
            self.camera_remaining_sec = 0
            self._siren_active.clear()

    def lock_screen(self, reason: str = "manual") -> dict[str, Any]:
        with self._lock:
            if self.state != "idle":
                return self.get_status()
            self._stop_lock_event.clear()
            self._siren_active.clear()
            if UNLOCK_SIGNAL_FILE.exists():
                try:
                    UNLOCK_SIGNAL_FILE.unlink()
                except Exception:
                    pass

            self.state = "locked"
            self.last_status_msg = "Màn hình đã khóa chống nhìn trộm"
            cam_enabled = bool(self.config.get("camera_enabled", True))
            self._write_overlay_state(
                True,
                "black",
                "Màn hình đã được che đen chống nhìn trộm",
                f"Đang bật camera giám sát trong {self.config.get('camera_minutes', 5)} phút..." if cam_enabled else "Nhập PIN chủ máy để mở khóa",
            )

            overlay_script = BASE_DIR / "guard_overlay.py"
            py_exe = sys.executable
            flags = 0x08000000 if sys.platform == "win32" else 0
            self.overlay_proc = subprocess.Popen(
                [py_exe, str(overlay_script), str(STATE_FILE), str(UNLOCK_SIGNAL_FILE)],
                cwd=str(BASE_DIR),
                creationflags=flags,
            )
            self._add_event("lock", f"Đã bật màn hình đen chống nhìn trộm ({'tự động không thao tác' if reason == 'idle' else 'thủ công'}).")

            if cam_enabled:
                self._siren_thread = threading.Thread(target=self._siren_loop, daemon=True)
                self._siren_thread.start()
                self._camera_thread = threading.Thread(target=self._camera_watch_loop, daemon=True)
                self._camera_thread.start()
            return self.get_status()

    def unlock_screen(self, reason: str = "manual") -> dict[str, Any]:
        with self._lock:
            if self.state == "idle" and self.overlay_proc is None:
                return self.get_status()
            self._stop_lock_event.set()
            self._siren_active.clear()
            self._write_overlay_state(False, "black", "", "")
            if self.overlay_proc is not None:
                try:
                    self.overlay_proc.terminate()
                except Exception:
                    pass
                self.overlay_proc = None
            self.state = "idle"
            self.camera_active = False
            self.camera_remaining_sec = 0
            self._last_unlock_ts = time.time()
            if reason != "face_owner":
                self._add_event("unlock", f"Đã mở khóa màn hình ({reason}).")
                self.last_status_msg = "Đã mở khóa màn hình"
            return self.get_status()

    async def start_monitor(self) -> None:
        if self._monitor_task is None:
            self._monitor_task = asyncio.create_task(self._monitor_loop())

    async def stop_monitor(self) -> None:
        if self._monitor_task:
            self._monitor_task.cancel()
            self._monitor_task = None
        self.unlock_screen(reason="shutdown")

    async def _monitor_loop(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            try:
                # 1. Check if overlay requested unlock (PIN / Mouse / Emergency) or exited
                if self.state != "idle":
                    if UNLOCK_SIGNAL_FILE.exists():
                        try:
                            sig = json.loads(UNLOCK_SIGNAL_FILE.read_text(encoding="utf-8"))
                            UNLOCK_SIGNAL_FILE.unlink()
                            self.unlock_screen(reason=sig.get("reason") or "pin")
                        except Exception:
                            self.unlock_screen(reason="pin")
                    elif self.overlay_proc is not None and self.overlay_proc.poll() is not None:
                        self.unlock_screen(reason="overlay_closed")
                    continue

                # 2. Auto-lock on Windows system idle (10-15s+)
                if not self.config.get("enabled") or self._enrolling:
                    continue
                # Cooldown 6s right after unlock so it doesn't immediately re-lock before you move mouse
                if time.time() - self._last_unlock_ts < 6.0:
                    continue
                idle_sec = get_system_idle_seconds()
                target_idle = max(5, int(self.config.get("idle_seconds") or 15))
                if idle_sec >= target_idle:
                    self.lock_screen(reason="idle")
            except asyncio.CancelledError:
                break
            except Exception:
                continue

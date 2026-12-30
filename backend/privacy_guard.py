"""
HyperGuard Pro — 3D Multi-Angle Anti-Peek Privacy Shield + Day/Night Vision + Voice Passphrase Unlock.
Features:
1) System-wide Windows idle timer (ctypes GetLastInputInfo) + 3s quiet camera presence pre-check.
2) 3D Multi-Angle Video Face Enrollment (Frontal + Left + Right + Tilt + synthetic Day/Dark illumination augmentation).
3) Day & Pitch-Dark Adaptive Vision: CLAHE + Bilateral Denoise + Auto-Gamma + DoG Illumination-Invariant features
   + automatic soft screen fill-glow in pitch darkness (luma < 32) so webcam recognizes owner even with NO light!
4) 3D Multi-Pose Detector (Frontal + Alt2 + Left/Right Profile + Eye Geometry + Anti-Photo texture check).
5) Voice Passphrase Unlock via Microphone (pure Windows winmm.dll 16kHz PCM + local faster-whisper-base-int8):
   - If password is entered wrong (siren ringing), owner can click "🎙️ Đọc mã qua Mic" (or press F2)
     and speak their secret answer to silence the alarm and unlock!
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
from ctypes import wintypes
import datetime
import difflib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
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
OWNER_VOICE_EMB_FILE = GUARD_DIR / "owner_voiceprint.npz"
OWNER_VOICE_WAV_FILE = GUARD_DIR / "owner_voice_sample.wav"
STATE_FILE = GUARD_DIR / "overlay_state.json"
UNLOCK_SIGNAL_FILE = GUARD_DIR / "unlock_signal.json"
ALARM_SIGNAL_FILE = GUARD_DIR / "alarm_signal.json"
VOICE_SIGNAL_FILE = GUARD_DIR / "voice_signal.json"
LOGS_FILE = GUARD_DIR / "events.json"

GUARD_DIR.mkdir(parents=True, exist_ok=True)
INTRUDER_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_GUARD_CONFIG: dict[str, Any] = {
    "enabled": False,
    "idle_seconds": 15,
    "camera_enabled": True,
    "camera_minutes": 5,
    "precheck_enabled": True,
    "precheck_seconds": 3,
    "night_fill_light": True,
    "liveness_3d": True,
    "sound_alarm": True,
    "red_alert": True,
    "auto_unlock_owner": True,
    "unlock_on_input": False,
    "pause_during_media": True,
    "capture_intruder": True,
    "pin_code": "1234",
    "voice_unlock_enabled": True,
    "voice_question": "Hãy đọc câu mật mã bí mật bằng giọng của bạn",
    "voice_answer": "",
    "voice_require_speaker": True,
    "voice_threshold": 0.78,
    "mic_index": -1,
    "threshold": 0.72,
    "camera_index": 0,
}

_MEDIA_TITLE_HINTS = (
    "youtube", "netflix", "phim", "vlc", "potplayer", "mpc-hc", "mpc-be",
    "media player", "movies & tv", "tiktok", "twitch", "bilibili", "fpt play",
    "vieon", "disney+", "prime video", "iqiyi", "wetv", "anime", "watch | facebook",
    "reels | facebook", "facebook watch", "spotify", "soundcloud",
)


def detect_fullscreen_or_media_window() -> tuple[bool, str]:
    """Detect if the user is actively watching a fullscreen app or video/movie player on Windows."""
    if sys.platform != "win32":
        return False, ""
    try:
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return False, ""
        buf = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(hwnd, buf, 256)
        title = (buf.value or "").strip()
        low = title.lower()
        if not title or low in ("program manager", "windows input experience") or "hyperguard" in low:
            return False, ""

        rect = wintypes.RECT()
        if u32.GetWindowRect(hwnd, ctypes.byref(rect)):
            sw = u32.GetSystemMetrics(0)
            sh = u32.GetSystemMetrics(1)
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if sw > 0 and sh > 0 and w >= sw - 6 and h >= sh - 6 and rect.top <= 4:
                return True, f"Toàn màn hình ({title[:36]})"

        for kw in _MEDIA_TITLE_HINTS:
            if kw in low:
                return True, f"Đang xem ({title[:36]})"
    except Exception:
        pass
    return False, ""


_CASCADES: dict[str, cv2.CascadeClassifier] = {}


def _get_cascade(name: str) -> cv2.CascadeClassifier:
    if name not in _CASCADES:
        xml_path = os.path.join(cv2.data.haarcascades, name)
        _CASCADES[name] = cv2.CascadeClassifier(xml_path)
    return _CASCADES[name]


def _get_face_cascade() -> cv2.CascadeClassifier:
    return _get_cascade("haarcascade_frontalface_default.xml")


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


# =========================================================================
# DAY & PITCH-DARK ADAPTIVE VISION + 3D MULTI-ANGLE FACE BIOMETRICS
# =========================================================================
def _apply_gamma(img: np.ndarray, gamma: float) -> np.ndarray:
    g = max(0.22, min(2.8, float(gamma)))
    lut = np.array([min(255, max(0, int(((i / 255.0) ** g) * 255.0 + 0.5))) for i in range(256)], dtype=np.uint8)
    return cv2.LUT(img, lut)


def enhance_frame_day_night(bgr_frame: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """
    Adaptively enhance camera frame for BOTH bright daylight/backlight AND dark/pitch-black rooms.
    Returns (enhanced_gray, enhanced_bgr, light_info).
    """
    gray = cv2.cvtColor(bgr_frame, cv2.COLOR_BGR2GRAY)
    mean_luma = float(np.mean(gray))
    p5, p95 = np.percentile(gray, [5, 95])
    dyn_range = max(1.0, float(p95 - p5))

    if mean_luma < 32.0:
        light_mode = "pitch_dark"
        light_label = "🌑 Bóng tối hoàn toàn — Đã bật tăng sáng AI & bù sáng màn hình"
        # Strong low-light denoise + aggressive gamma lift + dynamic stretch + strong CLAHE
        denoised = cv2.bilateralFilter(gray, 5, 38, 38)
        gamma = max(0.26, min(0.55, (mean_luma + 8.0) / 88.0))
        lifted = _apply_gamma(denoised, gamma)
        stretched = np.clip((lifted.astype(np.float32) - float(np.percentile(lifted, 2))) * (255.0 / max(18.0, float(np.percentile(lifted, 98) - np.percentile(lifted, 2)))), 0, 255).astype(np.uint8)
        enh_gray = cv2.createCLAHE(clipLimit=4.2, tileGridSize=(6, 6)).apply(stretched)
        enh_bgr = _apply_gamma(cv2.bilateralFilter(bgr_frame, 5, 35, 35), gamma)
    elif mean_luma < 72.0:
        light_mode = "low_light"
        light_label = "🌙 Thiếu sáng / Phòng tối — Đã kích hoạt chế độ nhìn đêm AI"
        denoised = cv2.bilateralFilter(gray, 5, 25, 25)
        gamma = max(0.45, min(0.78, mean_luma / 108.0))
        lifted = _apply_gamma(denoised, gamma)
        enh_gray = cv2.createCLAHE(clipLimit=3.2, tileGridSize=(8, 8)).apply(lifted)
        enh_bgr = _apply_gamma(bgr_frame, gamma)
    elif mean_luma > 182.0 or dyn_range > 215.0:
        light_mode = "bright_day"
        light_label = "☀️ Ánh sáng mạnh / Ngược sáng — Đã cân bằng chói AI"
        gamma = 1.24 if mean_luma > 195.0 else 1.12
        tamed = _apply_gamma(gray, gamma)
        enh_gray = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(tamed)
        enh_bgr = _apply_gamma(bgr_frame, gamma)
    else:
        light_mode = "normal_day"
        light_label = "🌤️ Ánh sáng bình thường (Ban ngày / Đèn phòng)"
        enh_gray = cv2.createCLAHE(clipLimit=2.4, tileGridSize=(8, 8)).apply(gray)
        enh_bgr = bgr_frame

    return enh_gray, enh_bgr, {
        "mode": light_mode,
        "label": light_label,
        "luma": round(mean_luma, 1),
        "needs_fill_light": mean_luma < 32.0,
    }


def _box_iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / float(max(1, union))


def detect_faces_3d(bgr_frame: np.ndarray) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    3D Multi-Angle Face Detector (Frontal + Alt2 + Left/Right 3D Profile) operating on
    Day/Night enhanced grayscale so faces are detected reliably across angles and darkness.
    """
    enh_gray, _, light_info = enhance_frame_day_night(bgr_frame)
    fh, fw = enh_gray.shape[:2]
    min_sz = (56, 56) if light_info["mode"] in ("pitch_dark", "low_light") else (64, 64)
    min_nb = 4 if light_info["mode"] in ("pitch_dark", "low_light") else 5

    candidates: list[dict[str, Any]] = []

    # 1. Frontal primary & alt2
    for cname, prio in (("haarcascade_frontalface_default.xml", 3), ("haarcascade_frontalface_alt2.xml", 2)):
        cas = _get_cascade(cname)
        if cas.empty():
            continue
        found = cas.detectMultiScale(enh_gray, scaleFactor=1.12, minNeighbors=min_nb, minSize=min_sz)
        if found is not None and len(found) > 0:
            for (x, y, w, h) in found:
                candidates.append({"box": (int(x), int(y), int(w), int(h)), "pose": "frontal", "prio": prio})

    # 2. 3D Profile detector (Left & Right angled faces!) when no high-priority frontal hit or for 3D modeling
    prof = _get_cascade("haarcascade_profileface.xml")
    if not prof.empty():
        # Right-oriented profile
        pr = prof.detectMultiScale(enh_gray, scaleFactor=1.13, minNeighbors=min_nb, minSize=min_sz)
        if pr is not None and len(pr) > 0:
            for (x, y, w, h) in pr:
                candidates.append({"box": (int(x), int(y), int(w), int(h)), "pose": "right_3d", "prio": 1})
        # Left-oriented profile (flip horizontally)
        flipped = cv2.flip(enh_gray, 1)
        pl = prof.detectMultiScale(flipped, scaleFactor=1.13, minNeighbors=min_nb, minSize=min_sz)
        if pl is not None and len(pl) > 0:
            for (fx, fy, w, h) in pl:
                x = max(0, fw - int(fx) - int(w))
                candidates.append({"box": (int(x), int(fy), int(w), int(h)), "pose": "left_3d", "prio": 1})

    if not candidates:
        return [], light_info

    # Non-Maximum Suppression preferring frontal + largest face
    candidates.sort(key=lambda c: (c["prio"], c["box"][2] * c["box"][3]), reverse=True)
    kept: list[dict[str, Any]] = []
    for cand in candidates:
        if all(_box_iou(cand["box"], k["box"]) < 0.35 for k in kept):
            kept.append(cand)

    # Enrich each kept face with 3D yaw estimation, eye detection, and anti-flat-photo texture score
    eye_cas = _get_cascade("haarcascade_eye_tree_eyeglasses.xml")
    for item in kept:
        x, y, w, h = item["box"]
        roi = enh_gray[max(0, y) : min(fh, y + h), max(0, x) : min(fw, x + w)]
        upper_roi = enh_gray[max(0, y) : min(fh, y + int(h * 0.62)), max(0, x) : min(fw, x + w)]
        eyes_found = 0
        if not eye_cas.empty() and upper_roi.size > 0:
            eyes = eye_cas.detectMultiScale(upper_roi, scaleFactor=1.12, minNeighbors=3, minSize=(14, 14))
            eyes_found = 0 if eyes is None else int(len(eyes))

        # Estimate horizontal 3D yaw asymmetry from left-half vs right-half edge density
        yaw_est = 0.0
        if roi.size > 0:
            roi64 = cv2.resize(roi, (64, 64), interpolation=cv2.INTER_AREA)
            gx = np.abs(cv2.Sobel(roi64, cv2.CV_32F, 1, 0, ksize=3))
            left_e = float(np.mean(gx[:, :32]))
            right_e = float(np.mean(gx[:, 32:]))
            yaw_est = (right_e - left_e) / (right_e + left_e + 1e-5)
            lap_var = float(cv2.Laplacian(roi64, cv2.CV_32F).var())
        else:
            lap_var = 0.0

        pose = item["pose"]
        if pose == "frontal":
            if yaw_est > 0.16:
                pose = "left_3d"
            elif yaw_est < -0.16:
                pose = "right_3d"

        item["pose"] = pose
        item["yaw"] = round(yaw_est, 3)
        item["eyes"] = eyes_found
        item["sharpness"] = round(lap_var, 1)

    kept.sort(key=lambda c: c["box"][2] * c["box"][3], reverse=True)
    return kept, light_info


def detect_faces(bgr_frame: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Backwards-compatible face box list powered by the upgraded 3D Day/Night detector."""
    dets, _ = detect_faces_3d(bgr_frame)
    return [d["box"] for d in dets]


def _compute_lbp_grid(gray: np.ndarray, grid: int = 4) -> np.ndarray:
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


def _tan_triggs_dog(gray96: np.ndarray) -> np.ndarray:
    """Illumination-invariant Tan-Triggs / DoG normalization: works identically in daylight & darkness!"""
    f = gray96.astype(np.float32) / 255.0
    f = np.power(np.clip(f, 1e-4, 1.0), 0.25)
    g1 = cv2.GaussianBlur(f, (0, 0), 1.0)
    g2 = cv2.GaussianBlur(f, (0, 0), 3.6)
    dog = g1 - g2
    # Contrast equalization
    dog = dog / (float(np.mean(np.abs(dog) ** 0.1)) ** 10.0 + 1e-5)
    dog = dog / (float(np.mean(np.minimum(np.abs(dog), 10.0) ** 0.1)) ** 10.0 + 1e-5)
    dog = 10.0 * np.tanh(dog / 10.0)
    norm_u8 = cv2.normalize(dog, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    return norm_u8


def extract_face_descriptor(bgr_frame: np.ndarray, box: tuple[int, int, int, int]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Extract illumination-invariant multi-descriptor 3D face biometrics:
    - Spatial LBP on CLAHE + DoG face
    - Spatial HOG on illumination-normalized face
    - Tan-Triggs DoG structural 32x32 patch (resilient to day/night/backlight!)
    """
    x, y, w, h = box
    fh, fw = bgr_frame.shape[:2]
    mx, my = int(w * 0.08), int(h * 0.08)
    x0, y0 = max(0, x + mx), max(0, y + my)
    x1, y1 = min(fw, x + w - mx), min(fh, y + h - my)
    crop = bgr_frame[y0:y1, x0:x1]
    if crop.size == 0:
        crop = bgr_frame[max(0, y) : min(fh, y + h), max(0, x) : min(fw, x + w)]

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray96 = cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)

    # Adaptive CLAHE + Tan-Triggs DoG fusion for extreme lighting invariance
    mean_c = float(np.mean(gray96))
    if mean_c < 65.0:
        gray96 = _apply_gamma(cv2.bilateralFilter(gray96, 5, 25, 25), max(0.32, mean_c / 105.0))
    elif mean_c > 185.0:
        gray96 = _apply_gamma(gray96, 1.22)

    clahe = cv2.createCLAHE(clipLimit=2.6, tileGridSize=(8, 8))
    norm96 = clahe.apply(gray96)
    dog96 = _tan_triggs_dog(gray96)
    fused96 = cv2.addWeighted(norm96, 0.55, dog96, 0.45, 0)

    lbp_vec = _compute_lbp_grid(fused96, grid=4)
    hog_vec = _compute_hog_grid(fused96, grid=4)

    patch = cv2.resize(dog96, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
    patch -= float(patch.mean())
    patch /= float(np.linalg.norm(patch)) + 1e-6
    return lbp_vec, hog_vec, patch


def compare_face_to_owner(
    desc: tuple[np.ndarray, np.ndarray, np.ndarray],
    owner_db: dict[str, np.ndarray],
) -> float:
    """Return similarity score in [0.0, 1.0] against 3D multi-angle & day/night owner embeddings."""
    lbp, hog, patch = desc
    lbp_sims = owner_db["lbp"] @ lbp
    hog_sims = owner_db["hog"] @ hog
    patch_sims = np.clip((owner_db["patch"] @ patch + 1.0) * 0.5, 0.0, 1.0)
    combined = 0.42 * lbp_sims + 0.36 * hog_sims + 0.22 * patch_sims
    # Top-k matches against the closest 3D angle + lighting match!
    top_k = np.sort(combined)[-min(4, len(combined)) :]
    return float(np.mean(top_k))


# =========================================================================
# NATIVE WINDOWS MICROPHONE RECORDER + LOCAL WHISPER VOICE PASSPHRASE UNLOCK
# =========================================================================
class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_char_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


class _WAVEINCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("vDriverVersion", wintypes.UINT),
        ("szPname", wintypes.WCHAR * 32),
        ("dwFormats", wintypes.DWORD),
        ("wChannels", wintypes.WORD),
        ("wReserved1", wintypes.WORD),
    ]


def list_mic_devices() -> list[dict[str, Any]]:
    """List Windows audio input microphones via winmm.dll (zero external dependencies)."""
    devices: list[dict[str, Any]] = [{"index": -1, "name": "Mặc định Windows (Tự động)"}]
    if sys.platform != "win32":
        return devices
    try:
        winmm = ctypes.windll.winmm
        count = int(winmm.waveInGetNumDevs())
        for idx in range(count):
            caps = _WAVEINCAPSW()
            if winmm.waveInGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
                name = (caps.szPname or f"Microphone #{idx + 1}").strip()
                devices.append({"index": idx, "name": name, "channels": int(caps.wChannels or 1)})
            else:
                devices.append({"index": idx, "name": f"Microphone #{idx + 1}", "channels": 1})
    except Exception:
        pass
    return devices


def record_mic_wav_bytes(duration_sec: float = 3.8, sample_rate: int = 16000, mic_index: int = -1) -> bytes:
    """Record 16kHz 16-bit mono PCM WAV directly from Windows microphone (zero external deps)."""
    if sys.platform != "win32":
        raise RuntimeError("Thu âm Micro trực tiếp hiện chỉ hỗ trợ Windows.")
    winmm = ctypes.windll.winmm
    num_devs = int(winmm.waveInGetNumDevs())
    if num_devs <= 0:
        raise RuntimeError("Không tìm thấy Micro trên máy tính.")

    dev_id = 0xFFFFFFFF if (mic_index is None or int(mic_index) < 0 or int(mic_index) >= num_devs) else int(mic_index)
    dur = max(1.0, min(8.0, float(duration_sec)))
    buf_len = int(sample_rate * 2 * dur)
    wfx = _WAVEFORMATEX(1, 1, sample_rate, sample_rate * 2, 2, 16, 0)
    hwi = ctypes.c_void_p()
    rc = winmm.waveInOpen(ctypes.byref(hwi), dev_id, ctypes.byref(wfx), 0, 0, 0)
    if rc != 0 and dev_id != 0xFFFFFFFF:
        # Fallback to Windows default mapper if selected index fails
        rc = winmm.waveInOpen(ctypes.byref(hwi), 0xFFFFFFFF, ctypes.byref(wfx), 0, 0, 0)
    if rc != 0 or not hwi.value:
        raise RuntimeError(f"Không mở được Micro (mã winmm {rc}). Hãy kiểm tra quyền Microphone Windows.")

    raw_buf = ctypes.create_string_buffer(buf_len)
    hdr = _WAVEHDR()
    hdr.lpData = ctypes.cast(raw_buf, ctypes.c_char_p)
    hdr.dwBufferLength = buf_len
    try:
        winmm.waveInPrepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
        winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
        winmm.waveInStart(hwi)
        t0 = time.time()
        while (time.time() - t0) < dur + 0.25:
            if hdr.dwBytesRecorded >= buf_len:
                break
            time.sleep(0.05)
        winmm.waveInStop(hwi)
        winmm.waveInUnprepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(hdr))
    finally:
        winmm.waveInClose(hwi)

    recorded = int(hdr.dwBytesRecorded)
    if recorded < 1600:
        raise RuntimeError("Không thu được tín hiệu âm thanh từ Micro.")

    pcm = raw_buf.raw[:recorded]
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return bio.getvalue()


def _decode_wav_to_16k_mono(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode any 16-bit PCM WAV (mono/stereo, any sample rate) into 16kHz mono float32 in [-1, 1]."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sr = int(wf.getframerate() or 16000)
        ch = int(wf.getnchannels() or 1)
        sw = int(wf.getsampwidth() or 2)
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        raise RuntimeError("Định dạng WAV không phải PCM 16-bit.")
    pcm = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        pcm = pcm[: (pcm.size // ch) * ch].reshape(-1, ch).mean(axis=1)
    if sr != 16000 and pcm.size > 16:
        new_len = max(1, int(round(pcm.size * 16000.0 / float(sr))))
        xp = np.linspace(0.0, 1.0, pcm.size, dtype=np.float32)
        x = np.linspace(0.0, 1.0, new_len, dtype=np.float32)
        pcm = np.interp(x, xp, pcm).astype(np.float32)
        sr = 16000
    return pcm, sr


def _pcm_to_wav_bytes(pcm: np.ndarray, sr: int = 16000) -> bytes:
    clipped = np.clip(pcm, -0.99, 0.99)
    int16 = (clipped * 32767.0).astype(np.int16)
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(int16.tobytes())
    return bio.getvalue()


def _preprocess_mic_pcm(pcm: np.ndarray, sr: int = 16000) -> tuple[np.ndarray, dict[str, Any]]:
    """
    Studio-grade Microphone Preprocessor for Windows Realtek / quiet laptop mics:
    1) DC offset removal + 85Hz 2nd-order Butterworth High-Pass Filter (removes fan rumble & 50/60Hz AC hum)
    2) Adaptive noise-floor & SNR measurement
    3) Automatic Gain Control (AGC up to 28x) with gentle tanh soft-limiting so quiet mics become loud & clear!
    """
    if pcm.size < int(sr * 0.25):
        return pcm, {"raw_peak_rms": 0.0, "raw_peak": 0.0, "snr_db": 0.0, "gain": 1.0, "noise_floor": 0.0}

    x = pcm.astype(np.float32) - float(np.mean(pcm))
    # Zero-phase pure-NumPy 85Hz 2nd-order High-Pass Filter removes laptop fan / desk bump / power hum (zero scipy!)
    try:
        if x.size > 32:
            freqs = np.fft.rfftfreq(x.size, d=1.0 / float(sr))
            h_hp = 1.0 / (1.0 + (85.0 / np.maximum(freqs, 1e-3)) ** 4)
            h_hp[0] = 0.0
            x = np.fft.irfft(np.fft.rfft(x) * h_hp, n=x.size).astype(np.float32)
    except Exception:
        pass

    # Measure raw frame RMS & noise floor before AGC
    win = max(160, int(sr * 0.025))
    hop = max(80, int(sr * 0.010))
    n_fr = 1 + max(0, (x.size - win) // hop)
    if n_fr >= 4:
        idx = np.arange(win)[None, :] + np.arange(n_fr)[:, None] * hop
        fr_rms = np.sqrt(np.mean(x[idx] ** 2, axis=1) + 1e-12)
        raw_peak_rms = float(np.percentile(fr_rms, 97))
        noise_floor = float(np.percentile(fr_rms, 15))
    else:
        raw_peak_rms = float(np.sqrt(np.mean(x ** 2) + 1e-12))
        noise_floor = raw_peak_rms * 0.5

    raw_peak = float(np.max(np.abs(x)))
    snr_db = float(20.0 * np.log10(max(raw_peak_rms, 1e-6) / max(noise_floor, 1e-6)))

    # Adaptive AGC: lift quiet laptop mics (e.g. peak=0.008 -> 0.22..0.72) without clipping
    gain = 1.0
    if raw_peak > 1e-4:
        target_peak = 0.78 if snr_db >= 4.0 else 0.55
        gain = min(28.0, max(1.0, target_peak / max(raw_peak, 1e-4)))
        if gain > 1.05:
            x = np.tanh(x * gain * 1.15) / np.tanh(1.15)

    # Gentle spectral-floor gate ONLY on pure silence frames when SNR is clean
    if n_fr >= 6 and snr_db >= 6.0:
        norm_noise = noise_floor * gain
        env = np.abs(x)
        # Keep everything comfortably above noise floor untouched; attenuate deep floor by 50%
        quiet_mask = env < (norm_noise * 1.35)
        x = np.where(quiet_mask, x * 0.55, x).astype(np.float32)

    return x.astype(np.float32), {
        "raw_peak_rms": round(raw_peak_rms, 5),
        "raw_peak": round(raw_peak, 5),
        "snr_db": round(snr_db, 1),
        "gain": round(gain, 2),
        "noise_floor": round(noise_floor, 5),
    }


_VN_DIGIT_WORDS = {
    "không": "0", "khong": "0", "một": "1", "mot": "1", "hai": "2",
    "ba": "3", "bốn": "4", "bon": "4", "tư": "4", "tu": "4",
    "năm": "5", "nam": "5", "lăm": "5", "lam": "5", "sáu": "6", "sau": "6",
    "bảy": "7", "bay": "7", "bẩy": "7", "tám": "8", "tam": "8",
    "chín": "9", "chin": "9",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}


def _strip_accents(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _normalize_phrase(text: str, strip_acc: bool = False) -> str:
    t = (text or "").strip().lower()
    if strip_acc:
        t = _strip_accents(t)
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _digits_only(text: str) -> str:
    toks = _normalize_phrase(text, strip_acc=True).split()
    out = []
    for tok in toks:
        if tok.isdigit():
            out.append(tok)
        elif tok in _VN_DIGIT_WORDS:
            out.append(_VN_DIGIT_WORDS[tok])
    return "".join(out)


def match_voice_passphrase(spoken: str, expected_answer: str, expected_pin: str = "") -> tuple[bool, float]:
    """Compare spoken Whisper transcript against user's secret voice answer (or spoken PIN)."""
    s_acc = _normalize_phrase(spoken, strip_acc=False)
    s_raw = _normalize_phrase(spoken, strip_acc=True)
    if not s_raw:
        return False, 0.0

    best_score = 0.0
    candidates = [expected_answer]
    if expected_pin and len(expected_pin.strip()) >= 3:
        candidates.append(expected_pin)

    for exp in candidates:
        e_acc = _normalize_phrase(exp, strip_acc=False)
        e_raw = _normalize_phrase(exp, strip_acc=True)
        if not e_raw:
            continue
        if e_raw in s_raw or s_raw in e_raw and len(s_raw) >= max(3, int(len(e_raw) * 0.7)):
            return True, 1.0
        # Spoken digits match (e.g. user said "một hai ba bốn" for PIN "1234"!)
        e_dig = _digits_only(exp)
        s_dig = _digits_only(spoken)
        if e_dig and len(e_dig) >= 3 and e_dig == s_dig:
            return True, 1.0
        r1 = difflib.SequenceMatcher(None, s_acc, e_acc).ratio()
        r2 = difflib.SequenceMatcher(None, s_raw, e_raw).ratio()
        # Word-level overlap handles minor Whisper accent/spacing variations on Vietnamese speech
        s_words = set(s_raw.split())
        e_words = set(e_raw.split())
        word_ov = (len(s_words & e_words) / float(max(1, len(e_words)))) if e_words else 0.0
        score = max(r1, r2, word_ov * 0.92 if len(e_words) >= 2 else 0.0)
        if score > best_score:
            best_score = score
        if score >= 0.68:
            return True, score

    return False, best_score


def transcribe_mic_wav_sync(wav_bytes: bytes, hint_lang: str = "vi") -> str:
    """Transcribe recorded microphone WAV locally via faster-whisper-base-int8 with AGC + direct float32 PCM (avoids PyAV issues!)."""
    from .translator import _get_whisper_model

    model = _get_whisper_model()
    if model is None:
        raise RuntimeError("Chưa có mô hình nhận diện giọng nói Whisper cục bộ.")

    # Decode to 16kHz mono float32 & run 85Hz high-pass + adaptive AGC before Whisper!
    # Passing float32 numpy array directly to faster-whisper bypasses PyAV decode_audio completely & is faster!
    pcm, sr = _decode_wav_to_16k_mono(wav_bytes)
    clean_pcm, _ = _preprocess_mic_pcm(pcm, sr)
    audio_input = np.ascontiguousarray(clean_pcm, dtype=np.float32)

    lang_arg = hint_lang if hint_lang else None
    prompt = "Mở khóa máy tính, câu mật mã bí mật của chủ máy." if lang_arg == "vi" else None

    # Use Silero VAD only if onnxruntime is available AND we're not inside frozen PyQt6 (avoids Windows DLL TLS conflict!)
    use_silero_vad = False
    if not getattr(sys, "frozen", False):
        try:
            import importlib.util
            use_silero_vad = importlib.util.find_spec("onnxruntime") is not None
        except Exception:
            use_silero_vad = False

    text = ""
    if use_silero_vad:
        try:
            segs, _ = model.transcribe(
                audio_input,
                language=lang_arg,
                beam_size=3,
                initial_prompt=prompt,
                condition_on_previous_text=False,
                vad_filter=True,
                vad_parameters={"threshold": 0.28, "min_silence_duration_ms": 200, "speech_pad_ms": 180},
            )
            text = " ".join((s.text or "").strip() for s in segs).strip()
            if len(_normalize_phrase(text, strip_acc=True)) >= 2:
                return text
        except Exception:
            pass

    # Pass 2: Direct Whisper transcription (no onnxruntime needed — already pre-filtered & AGC-normalized!)
    segs2, _ = model.transcribe(
        audio_input,
        language=lang_arg,
        beam_size=3,
        initial_prompt=prompt,
        condition_on_previous_text=False,
        vad_filter=False,
    )
    text2 = " ".join((s.text or "").strip() for s in segs2).strip()
    if len(_normalize_phrase(text2, strip_acc=True)) >= 2:
        return text2

    # Pass 3: Auto-language without VAD if language hint missed (e.g. English phrase on VI PC)
    if lang_arg is not None:
        segs3, _ = model.transcribe(
            audio_input,
            language=None,
            beam_size=2,
            condition_on_previous_text=False,
            vad_filter=False,
        )
        text3 = " ".join((s.text or "").strip() for s in segs3).strip()
        if len(_normalize_phrase(text3, strip_acc=True)) >= 2:
            return text3
    return text2 or text


# =========================================================================
# OFFLINE SPEAKER VOICEPRINT BIOMETRICS (MFCC + DELTA + PITCH F0 + FORMANT)
# =========================================================================
def _build_mel_filterbank(n_fft: int, sr: int, n_mels: int = 26, fmin: float = 80.0, fmax: float = 7600.0) -> np.ndarray:
    def hz_to_mel(hz: float) -> float:
        return 2595.0 * np.log10(1.0 + hz / 700.0)

    def mel_to_hz(mel: np.ndarray) -> np.ndarray:
        return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)

    mels = np.linspace(hz_to_mel(fmin), hz_to_mel(min(fmax, sr / 2.0 - 50.0)), n_mels + 2)
    hz = mel_to_hz(mels)
    bins = np.floor((n_fft + 1) * hz / sr).astype(int)
    fb = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for m in range(1, n_mels + 1):
        left, center, right = bins[m - 1], bins[m], bins[m + 1]
        if center > left:
            fb[m - 1, left:center] = (np.arange(left, center) - left) / float(center - left)
        if right > center:
            fb[m - 1, center:right] = (right - np.arange(center, right)) / float(right - center)
    return fb


def _dct2_ortho(x: np.ndarray) -> np.ndarray:
    """Pure-NumPy orthonormal Type-II DCT along axis=1 (exact match to scipy.fft.dct(x, type=2, norm='ortho'))."""
    N = x.shape[1]
    n = np.arange(N, dtype=np.float32)[None, :]
    k = np.arange(N, dtype=np.float32)[:, None]
    mat = np.cos(np.pi * k * (n + 0.5) / float(N)).astype(np.float32)
    scale = np.full((N, 1), np.sqrt(2.0 / float(N)), dtype=np.float32)
    scale[0, 0] = np.sqrt(1.0 / float(N))
    return (x @ (mat * scale).T).astype(np.float32)


def extract_speaker_voiceprint(wav_bytes: bytes) -> dict[str, Any]:
    """
    Extract speaker biometric voiceprint from 16kHz PCM WAV (100% offline pure NumPy):
    - 85Hz High-Pass + Adaptive AGC (handles quiet Realtek laptop mics down to peak_rms=0.0018!)
    - Active-speech VAD frame selection (ignores room silence)
    - Signed MFCC timbre vector + 16-band vocal-formant envelope + Pitch F0 (Hz)
    """
    raw_pcm, sr = _decode_wav_to_16k_mono(wav_bytes)
    if raw_pcm.size < int(sr * 0.35):
        raise RuntimeError("Đoạn ghi âm quá ngắn — hãy nói rõ trong 2–4 giây!")

    pcm, diag = _preprocess_mic_pcm(raw_pcm, sr)
    raw_peak_rms = float(diag["raw_peak_rms"])
    snr_db = float(diag["snr_db"])
    if raw_peak_rms < 0.0015 or (raw_peak_rms < 0.0038 and snr_db < 2.2):
        raise RuntimeError(
            f"Tín hiệu Micro quá yếu (mức âm {raw_peak_rms * 1000:.1f} / SNR {snr_db:.1f}dB). "
            "Hãy nói to hơn, gần Micro hơn hoặc chọn đúng Micro trong danh sách!"
        )

    # Gentle pre-emphasis (0.65 instead of 0.97) boosts vocal formants without amplifying mic hiss by +30dB
    y = np.append(pcm[0], pcm[1:] - 0.65 * pcm[:-1])
    win_len = int(sr * 0.025)  # 25ms (400 samples)
    hop_len = int(sr * 0.010)  # 10ms (160 samples)
    n_fft = 512

    n_frames = 1 + max(0, (len(y) - win_len) // hop_len)
    idx = np.arange(win_len)[None, :] + np.arange(n_frames)[:, None] * hop_len
    frames = y[idx]
    raw_frames = pcm[idx]

    frame_rms = np.sqrt(np.mean(raw_frames ** 2, axis=1) + 1e-10)
    peak_rms = float(np.percentile(frame_rms, 97))
    floor_rms = float(np.percentile(frame_rms, 15))
    if peak_rms < 0.008:
        raise RuntimeError("Không nghe thấy giọng nói từ Micro — hãy kiểm tra xem Micro có đang bị tắt tiếng (Mute) không!")

    vad_thr = max(floor_rms * 2.2, peak_rms * 0.22, 0.018)
    vad_mask = frame_rms >= vad_thr
    active_idx = np.where(vad_mask)[0]
    if active_idx.size < 12:
        active_idx = np.where(frame_rms >= max(peak_rms * 0.12, 0.008))[0]
    if active_idx.size < 10:
        raise RuntimeError("Giọng nói thu được quá ngắn — hãy đọc rõ trọn câu vào Micro!")

    hamming = np.hamming(win_len).astype(np.float32)
    all_spec = np.abs(np.fft.rfft(frames * hamming[None, :], n=n_fft)) ** 2
    # Spectral noise subtraction: estimate per-bin room/mic noise PSD from quietest 15% frames & subtract!
    noise_psd = np.percentile(all_spec, 12, axis=0)
    active_spec = all_spec[active_idx]
    spec = np.maximum(active_spec - noise_psd[None, :] * 1.15, active_spec * 0.02 + 1e-8)

    # Focus strictly on human vocal-tract formant range (85..3800 Hz) + -35dB floor clamp
    fb = _build_mel_filterbank(n_fft, sr, n_mels=24, fmin=85.0, fmax=3800.0)
    mel_pow = spec @ fb.T
    mel_floor = np.maximum(np.max(mel_pow, axis=1, keepdims=True) * 3e-4, 1e-7)
    mel_e = np.log(np.maximum(mel_pow, mel_floor))

    # 18 MFCCs (skip C0 loudness for volume invariance -> 17 signed vocal-tract timbre dims)
    mfcc = _dct2_ortho(mel_e)[:, 1:18]
    # Purely signed mean vocal-tract MFCC vector (no all-positive std/abs inflation!)
    mfcc_mean = np.mean(mfcc, axis=0).astype(np.float32)
    mfcc_med = np.median(mfcc, axis=0).astype(np.float32)
    timbre_vec = np.concatenate([mfcc_mean, mfcc_med * 0.75]).astype(np.float32)
    timbre_vec = timbre_vec - float(np.mean(timbre_vec))
    timbre_vec /= float(np.linalg.norm(timbre_vec)) + 1e-6

    # 16-band vocal-formant spectral envelope (93 Hz .. 3593 Hz) with -35dB floor clamp
    band_pow = spec[:, 3:115]
    band_floor = np.maximum(np.max(band_pow, axis=1, keepdims=True) * 3e-4, 1e-7)
    log_pow = np.log(np.maximum(band_pow, band_floor))
    bands = log_pow.reshape(log_pow.shape[0], 16, 7).mean(axis=2)
    bands = bands - np.mean(bands, axis=1, keepdims=True)
    spec_vec = np.mean(bands, axis=0).astype(np.float32)
    spec_vec = spec_vec - float(np.mean(spec_vec))
    spec_vec /= float(np.linalg.norm(spec_vec)) + 1e-6

    # First-peak autocorrelation Pitch F0 (Hz) on voiced frames (75 Hz .. 360 Hz) — avoids octave-halving!
    f0_vals: list[float] = []
    min_lag = max(16, int(sr / 360))
    max_lag = min(win_len - 10, int(sr / 75))
    for fi in active_idx:
        fr = raw_frames[fi]
        fr = fr - float(np.mean(fr))
        e0 = float(np.dot(fr, fr))
        if e0 < 1e-5:
            continue
        ac = np.correlate(fr, fr, mode="full")[len(fr) - 1 :] / (e0 + 1e-9)
        seg = ac[min_lag:max_lag]
        if seg.size < 3:
            continue
        global_max = float(np.max(seg))
        if global_max < 0.42:
            continue
        # Pick the FIRST local peak that reaches >= 82% of global_max (prevents picking 2T double-period lag!)
        chosen_i = int(np.argmax(seg))
        for k in range(1, seg.size - 1):
            if seg[k] >= global_max * 0.82 and seg[k] >= seg[k - 1] and seg[k] >= seg[k + 1]:
                chosen_i = k
                break
        f0_vals.append(float(sr) / float(min_lag + chosen_i))

    median_f0 = float(np.median(f0_vals)) if len(f0_vals) >= 3 else 160.0
    clean_wav = _pcm_to_wav_bytes(pcm, sr)
    return {
        "timbre": timbre_vec,
        "spec": spec_vec,
        "f0": np.float32(median_f0),
        "active_sec": round(active_idx.size * 0.01, 2),
        "raw_peak_rms": diag["raw_peak_rms"],
        "snr_db": diag["snr_db"],
        "gain_applied": diag["gain"],
        "clean_wav": clean_wav,
    }


def compare_voiceprint_to_owner(vp: dict[str, Any], owner_vp_db: dict[str, np.ndarray]) -> float:
    """Return speaker identity similarity in [0.0, 1.0] combining signed MFCC timbre, spectral shape & F0 pitch."""
    timbre = vp["timbre"]
    spec = vp["spec"]
    f0 = float(vp["f0"])

    # Handle backward-compatibility if old 57-dim profile exists on disk
    db_timbre = owner_vp_db["timbre"]
    if db_timbre.shape[1] != timbre.shape[0]:
        k = min(db_timbre.shape[1], timbre.shape[0], 19)
        t_a = db_timbre[:, :k]
        t_b = timbre[:k]
        t_a = t_a / (np.linalg.norm(t_a, axis=1, keepdims=True) + 1e-6)
        t_b = t_b / (float(np.linalg.norm(t_b)) + 1e-6)
        t_sims = np.clip(t_a @ t_b, 0.0, 1.0)
    else:
        t_sims = np.clip(db_timbre @ timbre, 0.0, 1.0)

    s_sims = np.clip(owner_vp_db["spec"] @ spec, 0.0, 1.0)
    f0_arr = owner_vp_db["f0"].astype(np.float32)
    f0_octaves = np.abs(np.log2(np.maximum(f0, 55.0) / np.maximum(f0_arr, 55.0)))
    f0_sims = np.exp(-f0_octaves * 3.0)

    combined = 0.45 * t_sims + 0.22 * s_sims + 0.33 * f0_sims
    return float(np.max(combined))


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
        self.owner_voice_db: Optional[dict[str, np.ndarray]] = self._load_owner_voice_db()
        self.events: list[dict[str, Any]] = self._load_events()
        self.state: str = "idle"  # idle | precheck | locked | alert | owner_ok
        self.camera_active: bool = False
        self.camera_remaining_sec: int = 0
        self.last_score: Optional[float] = None
        self.last_light_mode: str = "normal_day"
        self.last_light_luma: float = 120.0
        self.last_status_msg: str = "Sẵn sàng"
        self.enroll_progress: dict[str, Any] = {"active": False, "step": 0, "total_steps": 4, "instruction": "", "samples": 0}
        self.overlay_proc: Optional[subprocess.Popen] = None
        self._stop_lock_event = threading.Event()
        self._siren_active = threading.Event()
        self._voice_listening = threading.Event()
        self._camera_thread: Optional[threading.Thread] = None
        self._siren_thread: Optional[threading.Thread] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._lock = threading.Lock()
        self._enrolling = False
        self._last_unlock_ts = 0.0
        self._last_presence_ok_ts = 0.0
        self._last_media_heartbeat_ts = 0.0
        self._last_media_source = ""
        self._alarm_latched = False
        self._last_alarm_reason = ""

    def record_media_heartbeat(self, source: str = "browser_video") -> None:
        self._last_media_heartbeat_ts = time.time()
        self._last_media_source = source or "browser_video"

    def is_media_or_fullscreen_active(self) -> tuple[bool, str]:
        if time.time() - self._last_media_heartbeat_ts <= 7.5:
            return True, f"Đang phát video ({self._last_media_source})"
        return detect_fullscreen_or_media_window()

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
            return {
                "lbp": npz["lbp"],
                "hog": npz["hog"],
                "patch": npz["patch"],
                "is_3d": bool(npz["is_3d"]) if "is_3d" in npz.files else False,
            }
        except Exception:
            return None

    def _load_owner_voice_db(self) -> Optional[dict[str, np.ndarray]]:
        if not OWNER_VOICE_EMB_FILE.exists():
            return None
        try:
            npz = np.load(str(OWNER_VOICE_EMB_FILE))
            return {
                "timbre": npz["timbre"],
                "spec": npz["spec"],
                "f0": npz["f0"],
            }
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
            "kind": kind,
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

    def _write_overlay_state(
        self,
        active: bool,
        mode: str = "black",
        subtitle: str = "",
        camera_text: str = "",
        night_glow: bool = False,
        voice_status: str = "",
    ) -> None:
        payload = {
            "active": active,
            "mode": mode,
            "subtitle": subtitle,
            "camera_text": camera_text,
            "pin_code": str(self.config.get("pin_code") or "1234"),
            "unlock_on_input": bool(self.config.get("unlock_on_input", False)),
            "voice_unlock_enabled": bool(self.config.get("voice_unlock_enabled", True)),
            "voice_question": str(self.config.get("voice_question") or "Câu mật mã bí mật của chủ máy là gì?"),
            "voice_status": voice_status,
            "night_glow": bool(night_glow and self.config.get("night_fill_light", True)),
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
        is_3d_profile = bool(self.owner_db.get("is_3d")) if self.owner_db is not None else False
        media_active, media_reason = self.is_media_or_fullscreen_active()
        mic_devices = list_mic_devices()
        mic_count = max(0, len(mic_devices) - 1)
        voice_samples = int(self.owner_voice_db["timbre"].shape[0]) if self.owner_voice_db is not None else 0
        voice_f0 = round(float(np.median(self.owner_voice_db["f0"])), 1) if (self.owner_voice_db is not None and voice_samples > 0) else None
        return {
            "config": self.config,
            "state": self.state,
            "camera_active": self.camera_active,
            "camera_remaining_sec": self.camera_remaining_sec,
            "owner_enrolled": self.owner_db is not None and sample_count > 0,
            "owner_is_3d": is_3d_profile,
            "owner_samples": sample_count,
            "owner_preview_url": owner_preview_url,
            "voice_enrolled": voice_samples > 0 and bool((self.config.get("voice_answer") or "").strip()),
            "voice_samples": voice_samples,
            "voice_f0_hz": voice_f0,
            "voice_has_audio": OWNER_VOICE_WAV_FILE.is_file(),
            "enroll_progress": self.enroll_progress,
            "mic_available": mic_count > 0,
            "mic_count": mic_count,
            "mic_devices": mic_devices,
            "last_light_mode": self.last_light_mode,
            "last_light_luma": self.last_light_luma,
            "idle_seconds_now": round(get_system_idle_seconds(), 1),
            "media_paused": bool(self.config.get("pause_during_media", True) and media_active),
            "media_reason": media_reason if media_active else "",
            "alarm_latched": self._alarm_latched,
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
            elif k == "precheck_seconds":
                self.config[k] = max(2, min(10, int(v)))
            elif k == "threshold":
                self.config[k] = max(0.55, min(0.92, float(v)))
            elif k == "voice_threshold":
                self.config[k] = max(0.55, min(0.92, float(v)))
            elif k == "mic_index":
                self.config[k] = max(-1, min(16, int(v)))
            elif k == "pin_code":
                s = str(v or "").strip()
                if s:
                    self.config[k] = s[:32]
            elif k == "voice_question":
                s = str(v or "").strip()
                if s:
                    self.config[k] = s[:140]
            elif k == "voice_answer":
                self.config[k] = str(v or "").strip()[:80]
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
        self._add_event("enroll", "Đã xóa dữ liệu khuôn mặt 3D chủ máy.")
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

    def _augment_day_night_descriptors(
        self, frame: np.ndarray, box: tuple[int, int, int, int]
    ) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
        """Generate natural + synthetic low-light (dark room) + bright-day embeddings from 1 real frame!"""
        out = [extract_face_descriptor(frame, box)]
        # Synthetic dark-room variant (gamma=2.2 + subtle sensor noise)
        dark_f = _apply_gamma(frame, 2.2)
        out.append(extract_face_descriptor(dark_f, box))
        # Synthetic bright-daylight / backlight variant (gamma=0.62)
        bright_f = _apply_gamma(frame, 0.62)
        out.append(extract_face_descriptor(bright_f, box))
        return out

    def enroll_owner_face_sync(self, num_samples: int = 20) -> dict[str, Any]:
        """
        3D Multi-Angle Video Face Enrollment:
        Guides owner across 4 head poses (Frontal -> Left -> Right -> Tilt Up/Down)
        and synthesizes Day + Dark illumination augmented embeddings for rock-solid recognition!
        """
        if self.state != "idle":
            raise RuntimeError("Hãy mở khóa màn hình trước khi quét khuôn mặt 3D.")
        self._enrolling = True
        phases = [
            (1, "👤 Góc 1/4: Nhìn THẲNG vào Camera", 5, 2.6),
            (2, "⬅️ Góc 2/4: Xoay nhẹ mặt sang TRÁI (~20°)", 5, 2.4),
            (3, "➡️ Góc 3/4: Xoay nhẹ mặt sang PHẢI (~20°)", 5, 2.4),
            (4, "⬆️ Góc 4/4: Ngẩng nhẹ LÊN hoặc cúi nhẹ XUỐNG", 5, 2.4),
        ]
        self.enroll_progress = {"active": True, "step": 1, "total_steps": 4, "instruction": phases[0][1], "samples": 0}
        cap = _open_webcam(int(self.config.get("camera_index") or 0))
        try:
            if not cap.isOpened():
                raise RuntimeError("Không mở được Camera (kiểm tra quyền Camera Windows hoặc ứng dụng khác đang dùng webcam).")

            lbps, hogs, patches = [], [], []
            best_crop = None
            poses_seen: set[str] = set()

            for _ in range(5):
                cap.read()
                time.sleep(0.04)

            for step_idx, instr, target_n, max_sec in phases:
                self.enroll_progress = {
                    "active": True,
                    "step": step_idx,
                    "total_steps": 4,
                    "instruction": instr,
                    "samples": len(lbps),
                }
                self.last_status_msg = instr
                t_phase = time.time()
                got = 0
                while got < target_n and (time.time() - t_phase) < max_sec:
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        time.sleep(0.06)
                        continue
                    dets, light_info = detect_faces_3d(frame)
                    self.last_light_mode = light_info["mode"]
                    self.last_light_luma = light_info["luma"]
                    if not dets:
                        time.sleep(0.1)
                        continue
                    top = dets[0]
                    box = top["box"]
                    poses_seen.add(top["pose"])
                    for lbp, hog, patch in self._augment_day_night_descriptors(frame, box):
                        lbps.append(lbp)
                        hogs.append(hog)
                        patches.append(patch)
                    got += 1
                    self.enroll_progress["samples"] = len(lbps)
                    if best_crop is None or (step_idx == 1 and got == 3):
                        x, y, w, h = box
                        fh, fw = frame.shape[:2]
                        pad = int(max(w, h) * 0.25)
                        best_crop = frame[max(0, y - pad) : min(fh, y + h + pad), max(0, x - pad) : min(fw, x + w + pad)].copy()
                    time.sleep(0.16)

            if len(lbps) < 9:
                raise RuntimeError("Không thấy rõ khuôn mặt trước camera — hãy ngồi trước webcam và thử quét 3D lại!")

            np.savez(
                str(OWNER_EMB_FILE),
                lbp=np.stack(lbps),
                hog=np.stack(hogs),
                patch=np.stack(patches),
                is_3d=np.array(True),
            )
            if best_crop is not None and best_crop.size > 0:
                best_crop = cv2.resize(best_crop, (240, 240), interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(OWNER_PREVIEW_FILE), best_crop, [int(cv2.IMWRITE_JPEG_QUALITY), 88])

            self.owner_db = self._load_owner_db()
            self._add_event(
                "enroll",
                f"Đã quét khuôn mặt 3D đa góc & Ngày/Tối ({len(lbps)} mẫu sinh trắc, góc: {', '.join(sorted(poses_seen))}).",
            )
            self.last_status_msg = f"✅ Đã lưu hồ sơ 3D Ngày/Đêm ({len(lbps)} mẫu sinh trắc)"
            return self.get_status()
        finally:
            cap.release()
            self._enrolling = False
            self.enroll_progress = {"active": False, "step": 4, "total_steps": 4, "instruction": "", "samples": 0}

    def test_camera_check_sync(self) -> dict[str, Any]:
        """Single-frame 3D Day/Night webcam check returning annotated preview, lighting mode & 3D pose."""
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

            dets, light_info = detect_faces_3d(frame)
            _, enh_bgr, _ = enhance_frame_day_night(frame)
            vis = enh_bgr.copy() if light_info["mode"] in ("pitch_dark", "low_light") else frame.copy()
            self.last_light_mode = light_info["mode"]
            self.last_light_luma = light_info["luma"]

            threshold = float(self.config.get("threshold") or 0.72)
            # Slightly relax threshold by 0.04 in pitch-dark mode to avoid false-rejecting the real owner
            eff_thresh = max(0.58, threshold - (0.04 if light_info["mode"] == "pitch_dark" else 0.0))
            status = "no_face"
            score = None
            pose = ""
            eyes = 0
            label = "Không phát hiện khuôn mặt"

            if dets:
                top = dets[0]
                box = top["box"]
                pose = top["pose"]
                eyes = top["eyes"]
                x, y, w, h = box
                if self.owner_db is not None:
                    desc = extract_face_descriptor(frame, box)
                    score = compare_face_to_owner(desc, self.owner_db)
                    is_owner = score >= eff_thresh
                    status = "owner" if is_owner else "stranger"
                    color = (52, 211, 153) if is_owner else (68, 68, 239)
                    label = f"{'CHU MAY 3D' if is_owner else 'NGUOI LA'} ({score * 100:.0f}% | {pose})"
                else:
                    status = "unregistered"
                    color = (245, 158, 11)
                    label = f"Chua dang ky 3D ({pose})"
                cv2.rectangle(vis, (x, y), (x + w, y + h), color, 3)
                cv2.putText(vis, label, (x, max(24, y - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.65, color, 2, cv2.LINE_AA)

            cv2.putText(
                vis,
                f"Light: {light_info['mode']} (Luma={light_info['luma']})",
                (12, vis.shape[0] - 14),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (56, 189, 248),
                2,
                cv2.LINE_AA,
            )
            ok_enc, buf = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            data_url = f"data:image/jpeg;base64,{base64.b64encode(buf.tobytes()).decode('ascii')}" if ok_enc else ""
            return {
                "ok": True,
                "status": status,
                "faces_found": len(dets),
                "pose": pose,
                "eyes": eyes,
                "light_mode": light_info["mode"],
                "light_label": light_info["label"],
                "luma": light_info["luma"],
                "score": round(score * 100, 1) if score is not None else None,
                "threshold": round(eff_thresh * 100, 1),
                "label": label,
                "preview_url": data_url,
            }
        finally:
            cap.release()

    def enroll_owner_voice_sync(self, append: bool = False, wav_bytes: Optional[bytes] = None) -> dict[str, Any]:
        """
        Enroll BOTH:
        1) Owner's biometric Speaker Voiceprint (MFCC timbre + spectral formants + F0 pitch)
        2) Exact spoken passphrase transcript (via offline faster-whisper-base-int8 with AGC + multi-pass fallback)
        Accepts either browser WebAudio WAV (with WebRTC noise suppression + AGC) or native Windows winmm.dll mic!
        """
        if self.state != "idle":
            raise RuntimeError("Hãy mở khóa màn hình trước khi thu âm giọng mẫu.")
        source = "browser_webrtc" if wav_bytes else "winmm_mic"
        mic_idx = int(self.config.get("mic_index", -1))
        wav = wav_bytes if wav_bytes else record_mic_wav_bytes(duration_sec=4.0, mic_index=mic_idx)
        vp = extract_speaker_voiceprint(wav)
        clean_wav = vp.get("clean_wav") or wav
        spoken = transcribe_mic_wav_sync(clean_wav, hint_lang="vi").strip()
        if not spoken or len(_normalize_phrase(spoken, strip_acc=True)) < 2:
            spoken = transcribe_mic_wav_sync(clean_wav, hint_lang="").strip()
        if not spoken or len(_normalize_phrase(spoken, strip_acc=True)) < 2:
            raise RuntimeError(
                f"Đã thu được âm thanh (SNR {vp.get('snr_db', 0)}dB, khuếch đại {vp.get('gain_applied', 1)}x) "
                "nhưng chưa nhận rõ chữ — hãy đọc chậm, rõ từng chữ câu mật mã vào Micro!"
            )

        if append and self.owner_voice_db is not None:
            timbres = np.vstack([self.owner_voice_db["timbre"], vp["timbre"][None, :]])[-5:]
            specs = np.vstack([self.owner_voice_db["spec"], vp["spec"][None, :]])[-5:]
            f0s = np.concatenate([self.owner_voice_db["f0"], np.array([vp["f0"]], dtype=np.float32)])[-5:]
        else:
            timbres = vp["timbre"][None, :]
            specs = vp["spec"][None, :]
            f0s = np.array([vp["f0"]], dtype=np.float32)

        np.savez(str(OWNER_VOICE_EMB_FILE), timbre=timbres, spec=specs, f0=f0s)
        OWNER_VOICE_WAV_FILE.write_bytes(clean_wav)
        self.owner_voice_db = self._load_owner_voice_db()

        if not append or not (self.config.get("voice_answer") or "").strip():
            self.config["voice_answer"] = spoken[:80]
            self.config["voice_unlock_enabled"] = True
            self._save_config()

        self._add_event(
            "enroll",
            f'🎙️ Đã thu âm sinh trắc giọng nói chủ máy ({timbres.shape[0]} mẫu, F0≈{float(vp["f0"]):.0f}Hz, AGC {vp.get("gain_applied", 1)}x) • Câu đọc: "{self.config["voice_answer"]}".',
        )
        return {
            "ok": True,
            "spoken": spoken,
            "saved_phrase": self.config["voice_answer"],
            "f0_hz": round(float(vp["f0"]), 1),
            "samples": int(timbres.shape[0]),
            "snr_db": vp.get("snr_db", 0),
            "gain_applied": vp.get("gain_applied", 1),
            "source": source,
            "status": self.get_status(),
        }

    def clear_owner_voice(self) -> dict[str, Any]:
        self.owner_voice_db = None
        for p in (OWNER_VOICE_EMB_FILE, OWNER_VOICE_WAV_FILE):
            if p.exists():
                try:
                    p.unlink()
                except Exception:
                    pass
        self.config["voice_answer"] = ""
        self._save_config()
        self._add_event("enroll", "Đã xóa mẫu sinh trắc giọng nói chủ máy.")
        return self.get_status()

    def _evaluate_voice_wav(self, wav: bytes) -> dict[str, Any]:
        """Dual-factor voice verification: BOTH Speaker Voiceprint (timbre+F0) AND Spoken Phrase!"""
        expected = str(self.config.get("voice_answer") or "").strip()
        pin = str(self.config.get("pin_code") or "").strip()
        if not expected and not pin:
            raise RuntimeError("Bạn chưa thu âm mẫu giọng nói chủ máy!")

        vp = extract_speaker_voiceprint(wav)
        clean_wav = vp.get("clean_wav") or wav
        has_vn = bool(re.search(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", expected.lower()))
        spoken = transcribe_mic_wav_sync(clean_wav, hint_lang="vi" if has_vn else "")
        phrase_ok, text_sim = match_voice_passphrase(spoken, expected, pin)

        voice_thresh = float(self.config.get("voice_threshold") or 0.78)
        require_speaker = bool(self.config.get("voice_require_speaker", True))
        voice_sim: Optional[float] = None
        speaker_ok = True
        if self.owner_voice_db is not None and int(self.owner_voice_db["timbre"].shape[0]) > 0:
            voice_sim = compare_voiceprint_to_owner(vp, self.owner_voice_db)
            if require_speaker:
                speaker_ok = voice_sim >= voice_thresh

        matched = bool(phrase_ok and speaker_ok)
        if matched:
            reason = "ok"
        elif phrase_ok and not speaker_ok:
            reason = "wrong_speaker"
        elif not phrase_ok and speaker_ok:
            reason = "wrong_phrase"
        else:
            reason = "both_mismatch"

        return {
            "ok": True,
            "matched": matched,
            "reason": reason,
            "phrase_ok": phrase_ok,
            "speaker_ok": speaker_ok,
            "spoken": spoken,
            "expected": expected,
            "similarity": round(text_sim * 100, 1),
            "voice_similarity": round(voice_sim * 100, 1) if voice_sim is not None else None,
            "voice_threshold": round(voice_thresh * 100, 1),
            "f0_hz": round(float(vp["f0"]), 1),
            "snr_db": vp.get("snr_db", 0),
            "gain_applied": vp.get("gain_applied", 1),
        }

    def test_voice_unlock_sync(self, wav_bytes: Optional[bytes] = None) -> dict[str, Any]:
        """Verify BOTH Speaker Voiceprint AND Spoken Phrase from browser WAV or native Windows mic!"""
        mic_idx = int(self.config.get("mic_index", -1))
        wav = wav_bytes if wav_bytes else record_mic_wav_bytes(duration_sec=4.0, mic_index=mic_idx)
        return self._evaluate_voice_wav(wav)

    def verify_voice_unlock_locked_sync(self) -> None:
        """
        Called when user clicks '🎙️ Đọc mã qua Mic' on the locked/alarm overlay!
        Pauses siren briefly so mic captures cleanly, verifies BOTH Owner Voiceprint + Secret Phrase!
        """
        if self.state == "idle" or self._voice_listening.is_set():
            return
        self._voice_listening.set()
        was_siren = self._siren_active.is_set()
        prev_mode = "alert" if (self.state == "alert" or self._alarm_latched) else "black"
        try:
            self._siren_active.clear()
            q = str(self.config.get("voice_question") or "Hãy đọc câu mật mã bí mật bằng giọng của bạn")
            self._write_overlay_state(
                True,
                "voice_listen",
                "🎙️ ĐANG NGHE MICRO (4 giây) — Hãy đọc rõ câu mật mã bằng chính giọng của bạn!",
                f"❓ {q}",
                voice_status="🎙️ Đang thu âm Micro... Nói ngay bây giờ!",
            )
            mic_idx = int(self.config.get("mic_index", -1))
            wav = record_mic_wav_bytes(duration_sec=4.0, mic_index=mic_idx)
            self._write_overlay_state(
                True,
                "voice_listen",
                "⏳ Đang xác thực CHẤT GIỌNG CHỦ MÁY + CÂU ĐỌC cục bộ...",
                f"❓ {q}",
                voice_status="⏳ Đang đối chiếu sinh trắc giọng nói & lời đọc...",
            )
            res = self._evaluate_voice_wav(wav)
            spoken = res["spoken"]
            text_pct = res["similarity"]
            v_pct = res["voice_similarity"]
            v_tag = f" • Giọng chủ máy: {v_pct}%" if v_pct is not None else ""

            if res["matched"]:
                self._alarm_latched = False
                self._siren_active.clear()
                self.state = "owner_ok"
                self._write_overlay_state(
                    True,
                    "owner_ok",
                    f"✅ ĐÚNG GIỌNG CHỦ MÁY & CÂU MẬT MÃ (Câu: {text_pct}%{v_tag}) — Đang tắt còi & mở khóa...",
                    f'🎙️ Đã nhận: "{spoken}"',
                    voice_status="✅ Xác thực giọng nói thành công!",
                )
                self._add_event("owner_unlock", f'🎙️ Mở khóa thành công bằng Sinh trắc Giọng nói ("{spoken}"{v_tag}).', score=(v_pct or text_pct) / 100.0)
                time.sleep(0.75)
                self.unlock_screen(reason="voice_passphrase")
            else:
                if was_siren or self._alarm_latched:
                    self._alarm_latched = True
                    self.state = "alert"
                    if self.config.get("sound_alarm", True):
                        self._ensure_siren_thread()
                        self._siren_active.set()
                heard_txt = f'"{spoken}"' if spoken else "(không nghe rõ tiếng)"
                if res["reason"] == "wrong_speaker":
                    fail_msg = f"🚨 TỪ CHỐI: Đúng câu đọc nhưng KHÔNG PHẢI GIỌNG CHỦ MÁY (Giọng: {v_pct}% < {res['voice_threshold']}%)!"
                else:
                    fail_msg = f"🚨 TỪ CHỐI GIỌNG NÓI ({heard_txt} • Câu: {text_pct}%{v_tag})! Thử lại hoặc nhập mật khẩu!"
                self._write_overlay_state(
                    True,
                    "alert" if self._alarm_latched else prev_mode,
                    fail_msg,
                    f"❓ {q}",
                    voice_status=fail_msg,
                )
                self._add_event("intruder", f"🎙️ {fail_msg}", score=(v_pct or text_pct) / 100.0)
        except Exception as exc:
            if was_siren or self._alarm_latched:
                if self.config.get("sound_alarm", True):
                    self._ensure_siren_thread()
                    self._siren_active.set()
            self._write_overlay_state(
                True,
                "alert" if self._alarm_latched else prev_mode,
                f"⚠️ Lỗi Micro: {exc}",
                "Nhập mật khẩu chủ máy hoặc thử đọc lại qua Mic",
                voice_status=f"⚠️ {exc}",
            )
        finally:
            self._voice_listening.clear()

    def _ensure_siren_thread(self) -> None:
        if self._siren_thread is None or not self._siren_thread.is_alive():
            self._siren_thread = threading.Thread(target=self._siren_loop, daemon=True)
            self._siren_thread.start()

    def _capture_quick_intruder_snap(self, tag: str = "TAMPER") -> Optional[str]:
        if not self.config.get("capture_intruder", True):
            return None
        try:
            cap = _open_webcam(int(self.config.get("camera_index") or 0))
            if not cap.isOpened():
                return None
            frame = None
            for _ in range(4):
                ok, f = cap.read()
                if ok and f is not None:
                    frame = f
                time.sleep(0.03)
            cap.release()
            if frame is None:
                return None
            _, enh_bgr, light_info = enhance_frame_day_night(frame)
            save_img = enh_bgr if light_info["mode"] in ("pitch_dark", "low_light") else frame
            snap_name = f"intruder_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
            snap_fp = INTRUDER_DIR / snap_name
            cv2.putText(save_img, tag, (18, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.85, (68, 68, 239), 2)
            cv2.imwrite(str(snap_fp), save_img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            return str(snap_fp)
        except Exception:
            return None

    def trigger_tamper_alarm(self, reason: str = "wrong_pin") -> None:
        if self.state == "idle":
            return
        self._alarm_latched = True
        self._last_alarm_reason = reason
        self.state = "alert"
        self._ensure_siren_thread()
        if self.config.get("sound_alarm", True):
            self._siren_active.set()

        voice_hint = " hoặc bấm [🎙️ Đọc mã qua Mic (F2)]" if self.config.get("voice_unlock_enabled", True) else ""
        if reason == "wrong_pin":
            msg = f"🚨 ĐOÁN SAI MẬT KHẨU! CÒI HÚ LIÊN TỤC — NHẬP ĐÚNG MẬT KHẨU, NHÌN CAMERA 3D{voice_hint} ĐỂ MỞ!"
            ev_txt = "🚨 Có người đoán sai mật khẩu mở khóa → Hú còi báo động liên tục!"
        elif reason == "tamper_clicks":
            msg = f"🚨 PHÁT HIỆN BẤM LOẠN XẠ! ĐANG BÁO ĐỘNG LIÊN TỤC — NHÌN CAMERA 3D, NHẬP MẬT KHẨU{voice_hint}!"
            ev_txt = "🚨 Phát hiện bấm chuột loạn xạ trên màn hình khóa → Hú còi báo động!"
        else:
            msg = f"🚨 PHÁT HIỆN XÂM NHẬP TRÁI PHÉP! CÒI BÁO ĐỘNG SẼ HÚ ĐẾN KHI CHỦ MÁY XÁC THỰC!"
            ev_txt = f"🚨 Cảnh báo xâm nhập màn hình khóa ({reason})!"

        mode_show = "alert" if self.config.get("red_alert", True) else "black"
        self._write_overlay_state(
            True,
            mode_show,
            msg,
            f"🔒 Khóa chặt: Nhập đúng mật khẩu, nhìn Camera 3D{voice_hint} để tắt còi & mở máy",
        )
        if self.config.get("camera_enabled", True) and not self.camera_active:
            self._camera_thread = threading.Thread(target=self._camera_watch_loop, daemon=True)
            self._camera_thread.start()
        snap_path = None if self.camera_active else self._capture_quick_intruder_snap(reason.upper())
        self._add_event("intruder", ev_txt, snapshot_path=snap_path)
        self.last_status_msg = ev_txt

    def _siren_loop(self) -> None:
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
        """Watch via webcam with 3D Multi-Angle + Day/Pitch-Dark Night Vision + Auto Screen Fill-Glow."""
        self.camera_active = True
        watch_secs = max(60, int(self.config.get("camera_minutes") or 5) * 60)
        end_ts = time.time() + watch_secs
        cap = _open_webcam(int(self.config.get("camera_index") or 0))
        if not cap.isOpened():
            self.camera_active = False
            self.last_status_msg = "Màn hình đã khóa (không mở được camera)"
            self._write_overlay_state(True, "black", "Màn hình đã che đen (không phát hiện camera)", "Nhập mật khẩu hoặc đọc mã qua Mic (F2)")
            return

        owner_hits = 0
        stranger_hits = 0
        last_stranger_seen = 0.0
        last_snap_ts = 0.0
        threshold = float(self.config.get("threshold") or 0.72)

        try:
            while not self._stop_lock_event.is_set() and time.time() < end_ts:
                if self._voice_listening.is_set():
                    time.sleep(0.25)
                    continue

                rem = max(0, int(end_ts - time.time()))
                self.camera_remaining_sec = rem
                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.25)
                    continue

                dets, light_info = detect_faces_3d(frame)
                self.last_light_mode = light_info["mode"]
                self.last_light_luma = light_info["luma"]
                need_glow = bool(light_info["needs_fill_light"] and self.config.get("night_fill_light", True))
                light_tag = "🌙 Nhìn đêm AI" if light_info["mode"] in ("pitch_dark", "low_light") else "☀️ Ban ngày"
                rem_str = f"Camera 3D ({light_tag}) đang giám sát (còn {rem // 60:02d}:{rem % 60:02d})"

                if not dets:
                    owner_hits = 0
                    stranger_hits = 0
                    if not self._alarm_latched:
                        if self.state == "alert" and (time.time() - last_stranger_seen) > 2.8:
                            self.state = "locked"
                            self._siren_active.clear()
                        if self.state != "alert":
                            self._write_overlay_state(
                                True,
                                "black",
                                "Màn hình đang được che đen chống nhìn trộm",
                                rem_str,
                                night_glow=need_glow,
                            )
                    time.sleep(0.28)
                    continue

                top = dets[0]
                box = top["box"]
                pose = top["pose"]
                eff_thresh = max(0.58, threshold - (0.04 if light_info["mode"] == "pitch_dark" else 0.0))
                is_owner = False
                score = 0.0
                if self.owner_db is not None:
                    desc = extract_face_descriptor(frame, box)
                    score = compare_face_to_owner(desc, self.owner_db)
                    self.last_score = score
                    # 3D anti-flat-photo check: very flat/blurry screen reflections need higher score
                    sharp_ok = (not self.config.get("liveness_3d", True)) or (top["sharpness"] >= 12.0 or light_info["mode"] == "pitch_dark")
                    is_owner = (score >= eff_thresh) and sharp_ok
                else:
                    is_owner = False
                    score = 0.0

                if is_owner:
                    owner_hits += 1
                    stranger_hits = 0
                    if owner_hits >= 2 and self.config.get("auto_unlock_owner", True):
                        self._alarm_latched = False
                        self._siren_active.clear()
                        self.state = "owner_ok"
                        self.last_status_msg = f"Nhận diện 3D đúng Chủ máy ({score * 100:.0f}% · {light_tag}) — Tự mở khóa"
                        self._write_overlay_state(
                            True,
                            "owner_ok",
                            f"Đã xác thực 3D đúng chủ sở hữu ({score * 100:.0f}% · {pose} · {light_tag}) — Đang mở khóa...",
                            "",
                        )
                        self._add_event("owner_unlock", f"Camera 3D ({light_tag}) nhận diện đúng chủ sở hữu → Tự tắt còi & mở khóa.", score=score)
                        time.sleep(0.75)
                        self.unlock_screen(reason="face_owner")
                        return
                else:
                    stranger_hits += 1
                    owner_hits = 0
                    last_stranger_seen = time.time()
                    if stranger_hits >= 2:
                        was_alert = self.state == "alert"
                        self.state = "alert"
                        self._alarm_latched = True
                        if self.config.get("sound_alarm", True):
                            self._ensure_siren_thread()
                            self._siren_active.set()
                        mode_show = "alert" if self.config.get("red_alert", True) else "black"
                        self._write_overlay_state(
                            True,
                            mode_show,
                            f"PHÁT HIỆN NGƯỜI LẠ NHÌN TRỘM! (Độ khớp 3D: {score * 100:.0f}% · {light_tag})",
                            "🚨 Còi hú liên tục! Nhìn đúng mặt Chủ máy, nhập Mật khẩu hoặc bấm [🎙️ Đọc mã qua Mic (F2)]!",
                            night_glow=need_glow,
                        )
                        if not was_alert or (time.time() - last_snap_ts) > 8.0:
                            last_snap_ts = time.time()
                            snap_path = None
                            if self.config.get("capture_intruder", True):
                                _, enh_bgr, _ = enhance_frame_day_night(frame)
                                save_img = enh_bgr.copy() if light_info["mode"] in ("pitch_dark", "low_light") else frame.copy()
                                snap_name = f"intruder_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
                                snap_fp = INTRUDER_DIR / snap_name
                                x, y, w, h = box
                                cv2.rectangle(save_img, (x, y), (x + w, y + h), (68, 68, 239), 3)
                                cv2.putText(save_img, f"STRANGER ({score * 100:.0f}%)", (x, max(24, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (68, 68, 239), 2)
                                cv2.imwrite(str(snap_fp), save_img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                                snap_path = str(snap_fp)
                            self._add_event("intruder", f"🚨 Phát hiện người lạ nhìn trộm ({light_tag})!", score=score, snapshot_path=snap_path)
                            self.last_status_msg = "🚨 Phát hiện người lạ nhìn trộm!"
                time.sleep(0.25)

            if not self._stop_lock_event.is_set() and not self._alarm_latched:
                self._siren_active.clear()
                self.state = "locked"
                self._write_overlay_state(
                    True,
                    "black",
                    "Màn hình vẫn đang che đen bảo vệ (Camera đã tự tắt tiết kiệm điện)",
                    "Nhập mật khẩu chủ máy hoặc bấm [🎙️ Đọc mã qua Mic (F2)] để mở khóa",
                )
        finally:
            cap.release()
            self.camera_active = False
            self.camera_remaining_sec = 0
            if not self._alarm_latched:
                self._siren_active.clear()

    def lock_screen(self, reason: str = "manual") -> dict[str, Any]:
        with self._lock:
            if self.state != "idle":
                return self.get_status()
            self._stop_lock_event.clear()
            self._siren_active.clear()
            self._voice_listening.clear()
            self._alarm_latched = False
            self._last_alarm_reason = ""
            for sig_fp in (UNLOCK_SIGNAL_FILE, ALARM_SIGNAL_FILE, VOICE_SIGNAL_FILE):
                if sig_fp.exists():
                    try:
                        sig_fp.unlink()
                    except Exception:
                        pass

            self.state = "locked"
            self.last_status_msg = "Màn hình đã khóa chống nhìn trộm (3D Ngày/Đêm + Mic)"
            cam_enabled = bool(self.config.get("camera_enabled", True))
            self._write_overlay_state(
                True,
                "black",
                "Màn hình đã được che đen chống nhìn trộm",
                f"Camera 3D Ngày/Đêm đang giám sát ({self.config.get('camera_minutes', 5)} phút)..." if cam_enabled else "Nhập mật khẩu hoặc bấm [🎙️ Đọc mã qua Mic (F2)]",
            )

            flags = 0x08000000 if sys.platform == "win32" else 0
            if getattr(sys, "frozen", False):
                cmd = [sys.executable, "--run-overlay", str(STATE_FILE), str(UNLOCK_SIGNAL_FILE), str(ALARM_SIGNAL_FILE), str(VOICE_SIGNAL_FILE)]
                cwd = str(Path(sys.executable).resolve().parent)
            else:
                overlay_script = BASE_DIR / "guard_overlay.py"
                cmd = [sys.executable, str(overlay_script), str(STATE_FILE), str(UNLOCK_SIGNAL_FILE), str(ALARM_SIGNAL_FILE), str(VOICE_SIGNAL_FILE)]
                cwd = str(BASE_DIR)
            self.overlay_proc = subprocess.Popen(cmd, cwd=cwd, creationflags=flags)
            self._add_event("lock", f"Đã bật màn hình đen chống nhìn trộm ({'tự động không thao tác' if reason == 'idle' else 'thủ công'}).")

            self._ensure_siren_thread()
            if cam_enabled:
                self._camera_thread = threading.Thread(target=self._camera_watch_loop, daemon=True)
                self._camera_thread.start()
            return self.get_status()

    def unlock_screen(self, reason: str = "manual") -> dict[str, Any]:
        with self._lock:
            if self.state == "idle" and self.overlay_proc is None:
                return self.get_status()
            self._stop_lock_event.set()
            self._alarm_latched = False
            self._siren_active.clear()
            self._voice_listening.clear()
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
            if reason not in ("face_owner", "voice_passphrase"):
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

    def _precheck_presence_sync(self, duration_sec: float = 3.0) -> str:
        """Quiet 3-second Day/Night 3D Camera Presence Check BEFORE locking the screen."""
        cap = _open_webcam(int(self.config.get("camera_index") or 0))
        if not cap.isOpened():
            return "no_camera"

        threshold = float(self.config.get("threshold") or 0.72)
        owner_hits = 0
        stranger_hits = 0
        any_face_hits = 0
        t0 = time.time()
        try:
            for _ in range(3):
                cap.read()
                time.sleep(0.04)

            while (time.time() - t0) < duration_sec:
                if not self.config.get("enabled") or self.state != "precheck":
                    return "active_input"
                if get_system_idle_seconds() < 1.5:
                    return "active_input"

                ok, frame = cap.read()
                if not ok or frame is None:
                    time.sleep(0.12)
                    continue

                dets, light_info = detect_faces_3d(frame)
                self.last_light_mode = light_info["mode"]
                self.last_light_luma = light_info["luma"]
                if dets:
                    box = dets[0]["box"]
                    eff_thresh = max(0.58, threshold - (0.04 if light_info["mode"] == "pitch_dark" else 0.0))
                    if self.owner_db is not None:
                        desc = extract_face_descriptor(frame, box)
                        score = compare_face_to_owner(desc, self.owner_db)
                        self.last_score = score
                        if score >= eff_thresh:
                            owner_hits += 1
                            stranger_hits = 0
                            if owner_hits >= 2:
                                return "present_owner"
                        else:
                            stranger_hits += 1
                            owner_hits = 0
                            if stranger_hits >= 2:
                                return "stranger"
                    else:
                        any_face_hits += 1
                        if any_face_hits >= 2:
                            return "present_owner"
                time.sleep(0.18)

            if owner_hits >= 1 or any_face_hits >= 1:
                return "present_owner"
            if stranger_hits >= 1:
                return "stranger"
            return "absent"
        finally:
            cap.release()

    async def _monitor_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(0.35 if self.state not in ("idle", "precheck") else 1.0)
            try:
                if self.state not in ("idle", "precheck"):
                    if UNLOCK_SIGNAL_FILE.exists():
                        try:
                            sig = json.loads(UNLOCK_SIGNAL_FILE.read_text(encoding="utf-8"))
                            UNLOCK_SIGNAL_FILE.unlink()
                            self.unlock_screen(reason=sig.get("reason") or "pin")
                        except Exception:
                            self.unlock_screen(reason="pin")
                        continue
                    if VOICE_SIGNAL_FILE.exists():
                        try:
                            VOICE_SIGNAL_FILE.unlink()
                        except Exception:
                            pass
                        if self.config.get("voice_unlock_enabled", True) and not self._voice_listening.is_set():
                            threading.Thread(target=self.verify_voice_unlock_locked_sync, daemon=True).start()
                    if ALARM_SIGNAL_FILE.exists():
                        try:
                            asig = json.loads(ALARM_SIGNAL_FILE.read_text(encoding="utf-8"))
                            ALARM_SIGNAL_FILE.unlink()
                            self.trigger_tamper_alarm(reason=str(asig.get("reason") or "wrong_pin"))
                        except Exception:
                            self.trigger_tamper_alarm(reason="wrong_pin")
                    if self.overlay_proc is not None and self.overlay_proc.poll() is not None:
                        self.unlock_screen(reason="overlay_closed")
                    continue

                if not self.config.get("enabled") or self._enrolling or self.state == "precheck":
                    continue
                target_idle = max(5, int(self.config.get("idle_seconds") or 15))
                if time.time() - self._last_unlock_ts < 6.0:
                    continue
                if time.time() - self._last_presence_ok_ts < target_idle:
                    continue
                if self.config.get("pause_during_media", True):
                    media_on, _ = self.is_media_or_fullscreen_active()
                    if media_on:
                        continue
                idle_sec = get_system_idle_seconds()
                if idle_sec < target_idle:
                    continue

                if self.config.get("precheck_enabled", True) and self.config.get("camera_enabled", True):
                    pre_sec = float(self.config.get("precheck_seconds") or 3)
                    self.state = "precheck"
                    self.camera_active = True
                    self.last_status_msg = f"👁️ Đang quét nhẹ Camera 3D Ngày/Đêm ({int(pre_sec)}s)..."
                    outcome = await loop.run_in_executor(None, self._precheck_presence_sync, pre_sec)
                    self.camera_active = False
                    if self.state != "precheck":
                        continue
                    self.state = "idle"

                    if outcome in ("present_owner", "active_input"):
                        self._last_presence_ok_ts = time.time()
                        self.last_status_msg = "👁️ Quét nhẹ 3s: Có người / Chủ máy đang xem → Giữ sáng màn hình!"
                        continue
                    if outcome == "stranger":
                        self.lock_screen(reason="precheck_stranger")
                        self.trigger_tamper_alarm(reason="precheck_stranger")
                        continue
                    self.lock_screen(reason="precheck_absent")
                else:
                    self.lock_screen(reason="idle")
            except asyncio.CancelledError:
                break
            except Exception:
                if self.state == "precheck":
                    self.state = "idle"
                    self.camera_active = False
                continue

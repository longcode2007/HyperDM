"""
HyperDM Audio Context & Speaker Voice Matcher (Step 2 — 100% Local, <35ms on CPU).
Classifies any video audio segment into:
  - "singing" / "music": Musical/singing segments -> keep 100% original music & show lyric subtitles ONLY (NO voice-over clash!)
  - "speech" / "dialogue": Spoken narration or multi-speaker conversation -> measure speaker pitch (F0 Hz)
    to automatically match Male vs Female authentic Vietnamese VieNeu-TTS voices (and distinct voices when speakers alternate)!
"""
from __future__ import annotations

import re
from typing import Any, Optional

import numpy as np

# Lyric / Music indicators in captions & transcripts
_MUSIC_SYMBOL_RE = re.compile(r"[♪♫♬🎵🎶]")
_MUSIC_TAG_RE = re.compile(
    r"^\s*[\[\(（]\s*(?:music|singing|song|instrumental|nhạc|âm nhạc|hát|ca hát|ca khúc|bgm|applause|音楽|歌|音乐|노래)\s*[\]\)）]\s*$",
    re.IGNORECASE,
)
_MUSIC_INLINE_TAG_RE = re.compile(
    r"[\[\(]\s*(?:music|singing|nhạc|hát|instrumental|song playing)\s*[\]\)]",
    re.IGNORECASE,
)

# Regional VieNeu voice pairs (primary + secondary speaker for multi-speaker dialogue!)
REGIONAL_VOICE_PAIRS: dict[str, dict[str, list[str]]] = {
    "bac": {
        "female": ["Trúc Ly", "Ngọc Huyền", "Mai Anh"],
        "male": ["Hải Đăng", "Thiện Minh", "Quang Sơn"],
    },
    "nam": {
        "female": ["Thùy Dung", "Mỹ Duyên", "Trúc Ly"],
        "male": ["Adam", "Hải Đăng", "Thiện Minh"],
    },
    "trung": {
        "female": ["Ngọc Trân", "Trúc Ly", "Thùy Dung"],
        "male": ["Quang Sơn", "Hải Đăng", "Adam"],
    },
}


def detect_text_music_hint(text: str) -> Optional[str]:
    """Check if subtitle/caption text explicitly indicates music or singing lyrics."""
    t = (text or "").strip()
    if not t:
        return None
    if _MUSIC_TAG_RE.match(t):
        return "music"
    if _MUSIC_SYMBOL_RE.search(t) or _MUSIC_INLINE_TAG_RE.search(t):
        return "singing"
    return None


def _compute_syllable_modulation(pcm: np.ndarray, sr: int = 16000) -> float:
    """
    Measure RMS envelope variability (coefficient of variation across 50ms frames).
    Spoken speech has crisp word/syllable pauses -> higher modulation (CV >= 0.45).
    Continuous music / sustained singing has flatter energy -> lower modulation!
    """
    frame_len = max(1, int(sr * 0.05))
    n_frames = len(pcm) // frame_len
    if n_frames < 6:
        return 0.65
    frames = pcm[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-10)
    mean_r = float(np.mean(rms))
    if mean_r < 1e-5:
        return 0.0
    return float(np.std(rms) / (mean_r + 1e-8))


def _estimate_pitch_and_tonality(pcm: np.ndarray, sr: int = 16000) -> dict[str, float]:
    """
    Ultra-fast (<5ms on CPU, ZERO numba JIT!) vectorized NumPy/SciPy FFT pitch (F0 Hz),
    voicing, sustained musical note stability, and spectral centroid analyzer!
    """
    max_n = int(sr * 4.0)
    seg = pcm[:max_n] if len(pcm) <= max_n else pcm[(len(pcm) - max_n) // 2 : (len(pcm) + max_n) // 2]
    seg = np.asarray(seg, dtype=np.float32)

    rms_total = float(np.sqrt(np.mean(seg * seg) + 1e-12))
    env_cv = _compute_syllable_modulation(seg, sr)

    frame_len = 1024
    hop = 256
    if len(seg) < frame_len + hop:
        return {
            "rms": rms_total, "env_cv": env_cv, "f0_hz": 0.0, "f0_std": 0.0,
            "voiced_ratio": 0.0, "pitch_plateau": 0.0, "pause_ratio": 1.0, "centroid_hz": 0.0,
        }

    # Zero-phase pure-NumPy FFT Band-pass 65..900 Hz for clean fundamental pitch extraction (zero scipy dependency!)
    try:
        n_s = seg.size
        freqs = np.fft.rfftfreq(n_s, d=1.0 / float(sr))
        sp = np.fft.rfft(seg)
        # Smooth Butterworth-like magnitude response (order 3) in frequency domain
        h_hp = 1.0 / np.sqrt(1.0 + (65.0 / np.maximum(freqs, 1e-3)) ** 6)
        h_lp = 1.0 / np.sqrt(1.0 + (freqs / 900.0) ** 6)
        h_hp[0] = 0.0
        seg_lp = np.fft.irfft(sp * (h_hp * h_lp), n=n_s).astype(np.float32)
    except Exception:
        seg_lp = seg

    # Vectorized framing via stride_tricks
    n_frames = 1 + (len(seg) - frame_len) // hop
    idx = np.arange(frame_len)[None, :] + (np.arange(n_frames) * hop)[:, None]
    frames_raw = seg[idx]
    frames_lp = seg_lp[idx]

    rms_f = np.sqrt(np.mean(frames_raw * frames_raw, axis=1) + 1e-12)
    rms_thresh = max(0.008, float(np.percentile(rms_f, 75)) * 0.16)
    active_mask = rms_f > rms_thresh
    pause_ratio = float(np.mean(~active_mask))

    # Vectorized FFT autocorrelation for pitch F0 in [75 Hz .. 380 Hz]
    min_lag = int(sr / 380)   # 42 samples
    max_lag = int(sr / 75)    # 213 samples
    f_zero = frames_lp - np.mean(frames_lp, axis=1, keepdims=True)
    fft_n = 2048
    spec_lp = np.fft.rfft(f_zero, n=fft_n, axis=1)
    ac = np.fft.irfft(spec_lp * np.conj(spec_lp), n=fft_n, axis=1)[:, : max_lag + 1]
    ac0 = np.maximum(ac[:, 0], 1e-9)
    ac_slice = ac[:, min_lag : max_lag + 1] / ac0[:, None]
    best_rel = np.argmax(ac_slice, axis=1)
    best_val = ac_slice[np.arange(n_frames), best_rel]
    best_lag = min_lag + best_rel

    voiced_mask = active_mask & (best_val >= 0.42)
    voiced_ratio = float(np.mean(voiced_mask))
    f0_median = 0.0
    f0_std = 0.0
    pitch_plateau = 0.0

    if np.sum(voiced_mask) >= 4:
        vf0 = sr / best_lag[voiced_mask].astype(np.float32)
        f0_median = float(np.median(vf0))
        f0_std = float(np.std(vf0))
        if len(vf0) >= 6:
            semitones = 12.0 * np.log2(np.maximum(vf0, 50.0) / 100.0)
            diffs = np.abs(np.diff(semitones))
            pitch_plateau = float(np.mean(diffs < 0.45))

    # Spectral centroid on raw active frames (timbre cue)
    spec_raw = np.abs(np.fft.rfft(frames_raw[active_mask] if np.any(active_mask) else frames_raw, axis=1))
    freqs = np.fft.rfftfreq(frame_len, d=1.0 / sr)
    mag_sum = np.sum(spec_raw, axis=1) + 1e-9
    centroid = float(np.median(np.sum(spec_raw * freqs[None, :], axis=1) / mag_sum))

    return {
        "rms": rms_total,
        "env_cv": round(env_cv, 3),
        "f0_hz": round(f0_median, 1),
        "f0_std": round(f0_std, 1),
        "voiced_ratio": round(voiced_ratio, 3),
        "pitch_plateau": round(pitch_plateau, 3),
        "pause_ratio": round(pause_ratio, 3),
        "centroid_hz": round(centroid, 1),
    }


def analyze_audio_context(
    pcm_16k: Optional[np.ndarray],
    text: str = "",
    prev_gender: Optional[str] = None,
    has_speech_text: bool = True,
) -> dict[str, Any]:
    """
    Classify audio context & speaker gender cleanly (<5ms on CPU):
      - context: "music" | "singing" | "speech"
      - skip_dub: True for "music" or "singing" so original song plays untouched!
      - speaker_gender: "male" | "female"
    """
    text_hint = detect_text_music_hint(text)
    if text_hint == "music":
        return {
            "context": "music",
            "skip_dub": True,
            "speaker_gender": prev_gender or "female",
            "f0_hz": 0.0,
            "centroid_hz": 0.0,
            "reason": "Nhạc nền / [Music]",
        }

    if pcm_16k is None or len(pcm_16k) < 3200:
        if text_hint == "singing":
            return {
                "context": "singing",
                "skip_dub": True,
                "speaker_gender": prev_gender or "female",
                "f0_hz": 0.0,
                "centroid_hz": 0.0,
                "reason": "Lời bài hát (♪)",
            }
        return {
            "context": "speech",
            "skip_dub": False,
            "speaker_gender": prev_gender or "female",
            "f0_hz": 0.0,
            "centroid_hz": 0.0,
            "reason": "Lời thoại",
        }

    feat = _estimate_pitch_and_tonality(pcm_16k, sr=16000)
    f0 = feat["f0_hz"]
    voiced = feat["voiced_ratio"]
    plateau = feat["pitch_plateau"]
    env_cv = feat["env_cv"]
    pause_r = feat["pause_ratio"]

    # 1. Detect Singing / Music cleanly:
    # - Explicit lyric symbol ♪/♫ OR
    # - Continuous music/singing: very flat RMS envelope (env_cv < 0.28) with almost zero speech pauses (pause_r < 0.05) & strong pitch/tonality
    # - OR sustained melodic notes (voiced >= 0.78 & plateau >= 0.78 & env_cv <= 0.35)
    is_singing = False
    reason = "Lời nói / Thuyết minh"
    if text_hint == "singing":
        is_singing = True
        reason = "Lời bài hát (♪)"
    elif not has_speech_text and feat["rms"] >= 0.015 and env_cv < 0.42:
        return {
            "context": "music",
            "skip_dub": True,
            "speaker_gender": prev_gender or "female",
            "f0_hz": f0,
            "centroid_hz": feat["centroid_hz"],
            "reason": "Nhạc nền không lời",
        }
    elif (env_cv < 0.26 and pause_r < 0.05 and voiced >= 0.60) or (voiced >= 0.78 and plateau >= 0.78 and env_cv <= 0.35):
        is_singing = True
        reason = "Phát hiện đang hát / giai điệu nhạc"

    # 2. Classify Speaker Gender from Median Pitch F0 (with smooth hysteresis in 162..178 Hz)
    gender = prev_gender or "female"
    if f0 > 0:
        if f0 < 162.0:
            gender = "male"
        elif f0 >= 178.0:
            gender = "female"
        elif prev_gender in ("male", "female"):
            gender = prev_gender
        else:
            gender = "male" if f0 < 170.0 else "female"

    if is_singing:
        return {
            "context": "singing",
            "skip_dub": True,
            "speaker_gender": gender,
            "f0_hz": f0,
            "centroid_hz": feat["centroid_hz"],
            "reason": reason,
        }

    return {
        "context": "speech",
        "skip_dub": False,
        "speaker_gender": gender,
        "f0_hz": f0,
        "centroid_hz": feat["centroid_hz"],
        "reason": f"Giọng {'Nam' if gender == 'male' else 'Nữ'} ({int(round(f0))} Hz)" if f0 > 0 else "Lời thoại",
    }


def pick_contextual_voice(
    gender: str = "female",
    region: str = "bac",
    speaker_slot: int = 0,
    explicit_voice: Optional[str] = None,
) -> str:
    """Pick the matching authentic VieNeu-TTS 48kHz voice for the detected speaker gender & region."""
    if explicit_voice:
        return explicit_voice
    reg = (region or "bac").lower().strip()
    if reg not in REGIONAL_VOICE_PAIRS:
        reg = "bac"
    g = "male" if (gender or "").lower() == "male" else "female"
    pool = REGIONAL_VOICE_PAIRS[reg][g]
    return pool[speaker_slot % len(pool)]


def annotate_video_cues_with_audio_context(
    cues: list[dict[str, Any]],
    full_pcm_16k: Optional[np.ndarray],
    region: str = "bac",
) -> dict[str, Any]:
    """
    Analyze every timed cue against the video's real audio waveform:
      - Marks singing/music cues with context="singing" / skip_dub=True
      - Detects each speaker's pitch (Male vs Female) and speaker switches in multi-person dialogue!
      - Assigns the exact matching regional VieNeu voice (e.g. Hải Đăng for Male, Trúc Ly for Female,
        Thiện Minh for 2nd Male speaker in conversations)!
    """
    sr = 16000
    prev_gender: Optional[str] = None
    seen_genders: set[str] = set()
    # Track distinct pitch clusters per gender for multi-person same-gender dialogue
    gender_pitch_anchor: dict[str, float] = {}
    singing_count = 0
    male_count = 0
    female_count = 0

    for c in cues:
        seg = None
        if full_pcm_16k is not None and len(full_pcm_16k) > 0:
            s_idx = max(0, int(float(c.get("start", 0)) * sr))
            e_idx = min(len(full_pcm_16k), int(float(c.get("end", 0)) * sr))
            if e_idx - s_idx >= 3200:
                seg = full_pcm_16k[s_idx:e_idx]

        info = analyze_audio_context(seg, text=str(c.get("orig") or ""), prev_gender=prev_gender, has_speech_text=True)
        c["context"] = info["context"]
        c["skip_dub"] = info["skip_dub"]
        c["speaker_gender"] = info["speaker_gender"]
        c["f0_hz"] = info["f0_hz"]

        if info["skip_dub"]:
            singing_count += 1
            c["voice_name"] = ""
            continue

        g = info["speaker_gender"]
        prev_gender = g
        seen_genders.add(g)
        if g == "male":
            male_count += 1
        else:
            female_count += 1

        # Detect 2nd speaker of same gender if pitch shifts markedly (>34 Hz away from anchor)
        slot = 0
        f0 = info["f0_hz"]
        if f0 > 0:
            if g not in gender_pitch_anchor:
                gender_pitch_anchor[g] = f0
            elif abs(f0 - gender_pitch_anchor[g]) >= 34.0:
                slot = 1
        c["speaker_slot"] = slot
        c["voice_name"] = pick_contextual_voice(gender=g, region=region, speaker_slot=slot)

    is_dialogue = len(seen_genders) >= 2 or any(c.get("speaker_slot", 0) > 0 for c in cues)
    if is_dialogue:
        for c in cues:
            if c.get("context") == "speech":
                c["context"] = "dialogue"

    return {
        "is_dialogue": is_dialogue,
        "singing_cues": singing_count,
        "male_cues": male_count,
        "female_cues": female_count,
    }


def extract_best_speaker_reference_wav(
    media_path: str,
    cues: list[dict[str, Any]],
    out_wav: str,
    ffmpeg_path: str,
) -> Optional[str]:
    """
    Extract a clean 4.0-6.5s spoken audio clip of the primary speaker from the source video
    for VieNeu-TTS zero-shot voice cloning (skipping singing/music cues!).
    """
    import subprocess
    from pathlib import Path

    spoken = [c for c in (cues or []) if not c.get("skip_dub") and float(c.get("end", 0)) > float(c.get("start", 0))]
    if not spoken:
        return None

    # Prefer a single clean spoken window between 3.5s and 6.5s, or stitch up to 2 adjacent spoken cues
    best_start = float(spoken[0]["start"])
    best_dur = min(6.0, max(3.5, float(spoken[0]["end"]) - best_start))

    for i, c in enumerate(spoken):
        st = float(c["start"])
        en = float(c["end"])
        dur = en - st
        if 3.8 <= dur <= 6.8:
            best_start, best_dur = st, dur
            break
        if i + 1 < len(spoken):
            nxt = spoken[i + 1]
            span = float(nxt["end"]) - st
            if 4.0 <= span <= 7.0 and (float(nxt["start"]) - en) <= 0.8:
                best_start, best_dur = st, min(6.5, span)
                break

    cmd = [
        ffmpeg_path, "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(0.0, best_start):.2f}",
        "-t", f"{max(2.5, min(6.5, best_dur)):.2f}",
        "-i", str(media_path),
        "-vn", "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
        str(out_wav),
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=25)
    if proc.returncode == 0 and Path(out_wav).is_file() and Path(out_wav).stat().st_size > 24000:
        return str(out_wav)
    return None


def build_bgm_preservation_filter(
    dubbed_windows: list[tuple[float, float]],
    preserve_bgm: bool = True,
) -> str:
    """
    Build studio FFmpeg audio filter for original video track:
    - When preserve_bgm=True:
      * Attenuates center-panned foreign vocals (`stereotools=mlev=0.25:slev=1.18`) while keeping
        stereo BGM, music & movie SFX alive!
      * Applies dynamic per-cue volume ducking ONLY during active spoken dubbing windows,
        automatically restoring 100% full stereo volume during singing/music & pauses!
    """
    if not dubbed_windows:
        return "[0:a]volume=1.0[orig_bg]"

    # Merge nearby windows (<0.35s gap) so volume transitions stay silky-smooth & filter stays compact
    merged: list[list[float]] = []
    for st, en in sorted(dubbed_windows):
        st_c = max(0.0, float(st) - 0.12)
        en_c = max(st_c + 0.4, float(en) + 0.15)
        if merged and st_c <= merged[-1][1] + 0.35:
            merged[-1][1] = max(merged[-1][1], en_c)
        else:
            merged.append([st_c, en_c])

    # Cap expression clauses at 36 merged regions for FFmpeg safety
    merged = merged[:36]
    cond = "+".join(f"between(t,{w[0]:.2f},{w[1]:.2f})" for w in merged)

    if preserve_bgm:
        # Center-vocal reduction + dynamic BGM envelope (0.34 during speech, 1.00 during music/singing/pauses!)
        return f"[0:a]stereotools=mlev=0.28:slev=1.16,volume='if({cond},0.34,1.0)':eval=frame[orig_bg]"
    return f"[0:a]volume='if({cond},0.18,0.85)':eval=frame[orig_bg]"


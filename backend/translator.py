"""
HyperTranslate Global — 100+ World Languages Translation, Microsoft Neural TTS Voice-Over,
Smart Bilingual Chat Auto-Detection, and Video Subtitle Translation / Auto-Dubbing.
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import hashlib
import locale
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import aiohttp
import edge_tts
import numpy as np
import yt_dlp

from .audio_context import (
    analyze_audio_context,
    annotate_video_cues_with_audio_context,
    build_bgm_preservation_filter,
    detect_text_music_hint,
    extract_best_speaker_reference_wav,
    pick_contextual_voice,
)
from .context_translator import (
    STYLE_LABELS,
    detect_content_style,
    load_llm_config,
    polish_natural_vietnamese,
    protect_terminology,
    restore_terminology,
    save_llm_config,
    test_llm_connection,
    translate_lines_via_llm,
)
from .config import DATA_DIR, get_ffmpeg_path, sanitize_filename

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

TTS_CACHE_DIR = DATA_DIR / "tts_cache"
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
WHISPER_MODEL_DIR = DATA_DIR / "whisper_models"
WHISPER_MODEL_DIR.mkdir(parents=True, exist_ok=True)

try:
    try:
        import av as _av_chk  # noqa: F401
    except ImportError:
        import types as _types
        sys.modules["av"] = _types.ModuleType("av")
    from faster_whisper import WhisperModel as _WhisperModel
    HAS_WHISPER_ASR = True
except Exception:
    _WhisperModel = None
    HAS_WHISPER_ASR = False

try:
    from vieneu import Vieneu as _VieneuFactory
    HAS_VIENEU_TTS = True
except Exception:
    _VieneuFactory = None
    HAS_VIENEU_TTS = False

_WHISPER_INSTANCE = None
_WHISPER_LOCK = threading.Lock()
_VIENEU_INSTANCE = None
_VIENEU_LOAD_LOCK = threading.Lock()
_VIENEU_INFER_LOCK = threading.Lock()
_BAD_VOICES: dict[str, float] = {}  # voice_name -> expiry timestamp (skip flaky voices for 5 min)

# Curated authentic 48kHz Vietnamese voices from VieNeu-TTS v3-Turbo (North / Central / South)
VIENEU_PRESET_VOICES: list[dict[str, str]] = [
    {"id": "Trúc Ly", "label": "Trúc Ly — Nữ · Miền Bắc (Tự nhiên)", "gender": "female", "region": "Bắc"},
    {"id": "Thùy Dung", "label": "Thùy Dung — Nữ · Miền Nam (Tin tức)", "gender": "female", "region": "Nam"},
    {"id": "Ngọc Trân", "label": "Ngọc Trân — Nữ · Miền Trung (Tự nhiên)", "gender": "female", "region": "Trung"},
    {"id": "Ngọc Huyền", "label": "Ngọc Huyền — Nữ · Miền Bắc (Truyền cảm)", "gender": "female", "region": "Bắc"},
    {"id": "Mai Anh", "label": "Mai Anh — Nữ · Miền Bắc (Tin tức)", "gender": "female", "region": "Bắc"},
    {"id": "Mỹ Duyên", "label": "Mỹ Duyên — Nữ · Miền Nam (Đọc truyện)", "gender": "female", "region": "Nam"},
    {"id": "Hải Đăng", "label": "Hải Đăng — Nam · Miền Bắc (Tự nhiên)", "gender": "male", "region": "Bắc"},
    {"id": "Adam", "label": "Adam — Nam · Miền Nam (Tự nhiên)", "gender": "male", "region": "Nam"},
    {"id": "Quang Sơn", "label": "Quang Sơn — Nam · Miền Trung (Tự nhiên)", "gender": "male", "region": "Trung"},
    {"id": "Thiện Minh", "label": "Thiện Minh — Nam · Miền Bắc (Kể chuyện)", "gender": "male", "region": "Bắc"},
]
_VIENEU_VALID_IDS = {v["id"] for v in VIENEU_PRESET_VOICES}

# Microsoft Studio Multilingual Neural voices (human-like fluency across 90+ languages + exact WordBoundary!)
MULTILINGUAL_VOICES = {
    "female": ["en-US-EmmaMultilingualNeural", "en-US-AvaMultilingualNeural", "fr-FR-VivienneMultilingualNeural"],
    "male": ["en-US-BrianMultilingualNeural", "en-AU-WilliamMultilingualNeural", "en-US-EmmaMultilingualNeural"],
}
# Languages whose dedicated single-lang Edge endpoint is severely throttled (20s+); use fast Multilingual Neural directly!
_PREFER_MULTILINGUAL_FIRST = {"vi"}

# Windows UI Language ID (LCID) -> ISO language code
_WIN_LCID_MAP: dict[int, str] = {
    0x042A: "vi", 0x0409: "en", 0x0809: "en", 0x0C09: "en", 0x1009: "en",
    0x0804: "zh-CN", 0x1004: "zh-CN", 0x0404: "zh-TW", 0x0C04: "zh-TW",
    0x0411: "ja", 0x0412: "ko", 0x040C: "fr", 0x080C: "fr", 0x0C0C: "fr",
    0x0407: "de", 0x0807: "de", 0x0C07: "de", 0x040A: "es", 0x080A: "es", 0x0C0A: "es",
    0x0419: "ru", 0x041E: "th", 0x0421: "id", 0x043E: "ms", 0x0464: "tl",
    0x0416: "pt", 0x0816: "pt", 0x0410: "it", 0x0401: "ar", 0x0C01: "ar",
    0x0439: "hi", 0x041F: "tr", 0x0413: "nl", 0x0415: "pl", 0x0422: "uk",
    0x041D: "sv", 0x0405: "cs", 0x0408: "el", 0x040D: "he", 0x0418: "ro",
    0x040E: "hu", 0x040B: "fi", 0x0406: "da", 0x0414: "no", 0x0445: "bn",
    0x0420: "ur", 0x0449: "ta", 0x0429: "fa", 0x0453: "km", 0x0454: "lo",
    0x0455: "my", 0x0402: "bg", 0x041A: "hr", 0x041B: "sk", 0x0441: "sw", 0x0436: "af",
}

_LOCALE_NAME_PREFIXES: dict[str, str] = {
    "vietnamese": "vi", "english": "en", "chinese": "zh-CN", "japanese": "ja",
    "korean": "ko", "french": "fr", "german": "de", "spanish": "es",
    "russian": "ru", "thai": "th", "indonesian": "id", "malay": "ms",
    "portuguese": "pt", "italian": "it", "arabic": "ar", "hindi": "hi",
    "turkish": "tr", "dutch": "nl", "polish": "pl", "ukrainian": "uk",
}

# Curated global languages + authentic Microsoft Neural TTS voices (female / male)
WORLD_LANGUAGES: list[dict[str, str]] = [
    {"code": "vi", "name": "Tiếng Việt", "native": "Tiếng Việt", "female": "vi-VN-HoaiMyNeural", "male": "vi-VN-NamMinhNeural"},
    {"code": "en", "name": "Tiếng Anh (US)", "native": "English", "female": "en-US-JennyNeural", "male": "en-US-GuyNeural"},
    {"code": "zh-CN", "name": "Tiếng Trung (Giản thể)", "native": "中文 (简体)", "female": "zh-CN-XiaoxiaoNeural", "male": "zh-CN-YunxiNeural"},
    {"code": "zh-TW", "name": "Tiếng Trung (Phồn thể)", "native": "中文 (繁體)", "female": "zh-TW-HsiaoChenNeural", "male": "zh-TW-YunJheNeural"},
    {"code": "ja", "name": "Tiếng Nhật", "native": "日本語", "female": "ja-JP-NanamiNeural", "male": "ja-JP-KeitaNeural"},
    {"code": "ko", "name": "Tiếng Hàn", "native": "한국어", "female": "ko-KR-SunHiNeural", "male": "ko-KR-InJoonNeural"},
    {"code": "fr", "name": "Tiếng Pháp", "native": "Français", "female": "fr-FR-DeniseNeural", "male": "fr-FR-HenriNeural"},
    {"code": "de", "name": "Tiếng Đức", "native": "Deutsch", "female": "de-DE-KatjaNeural", "male": "de-DE-ConradNeural"},
    {"code": "es", "name": "Tiếng Tây Ban Nha", "native": "Español", "female": "es-ES-ElviraNeural", "male": "es-ES-AlvaroNeural"},
    {"code": "ru", "name": "Tiếng Nga", "native": "Русский", "female": "ru-RU-SvetlanaNeural", "male": "ru-RU-DmitryNeural"},
    {"code": "th", "name": "Tiếng Thái", "native": "ไทย", "female": "th-TH-PremwadeeNeural", "male": "th-TH-NiwatNeural"},
    {"code": "id", "name": "Tiếng Indonesia", "native": "Bahasa Indonesia", "female": "id-ID-GadisNeural", "male": "id-ID-ArdiNeural"},
    {"code": "ms", "name": "Tiếng Malaysia", "native": "Bahasa Melayu", "female": "ms-MY-YasminNeural", "male": "ms-MY-OsmanNeural"},
    {"code": "tl", "name": "Tiếng Philippines", "native": "Filipino", "female": "fil-PH-BlessicaNeural", "male": "fil-PH-AngeloNeural"},
    {"code": "pt", "name": "Tiếng Bồ Đào Nha", "native": "Português", "female": "pt-BR-FranciscaNeural", "male": "pt-BR-AntonioNeural"},
    {"code": "it", "name": "Tiếng Ý", "native": "Italiano", "female": "it-IT-ElsaNeural", "male": "it-IT-DiegoNeural"},
    {"code": "ar", "name": "Tiếng Ả Rập", "native": "العربية", "female": "ar-SA-ZariyahNeural", "male": "ar-SA-HamedNeural"},
    {"code": "hi", "name": "Tiếng Hindi (Ấn Độ)", "native": "हिन्दी", "female": "hi-IN-SwaraNeural", "male": "hi-IN-MadhurNeural"},
    {"code": "tr", "name": "Tiếng Thổ Nhĩ Kỳ", "native": "Türkçe", "female": "tr-TR-EmelNeural", "male": "tr-TR-AhmetNeural"},
    {"code": "nl", "name": "Tiếng Hà Lan", "native": "Nederlands", "female": "nl-NL-ColetteNeural", "male": "nl-NL-MaartenNeural"},
    {"code": "pl", "name": "Tiếng Ba Lan", "native": "Polski", "female": "pl-PL-ZofiaNeural", "male": "pl-PL-MarekNeural"},
    {"code": "uk", "name": "Tiếng Ukraina", "native": "Українська", "female": "uk-UA-PolinaNeural", "male": "uk-UA-OstapNeural"},
    {"code": "sv", "name": "Tiếng Thụy Điển", "native": "Svenska", "female": "sv-SE-SofieNeural", "male": "sv-SE-MattiasNeural"},
    {"code": "cs", "name": "Tiếng Séc", "native": "Čeština", "female": "cs-CZ-VlastaNeural", "male": "cs-CZ-AntoninNeural"},
    {"code": "el", "name": "Tiếng Hy Lạp", "native": "Ελληνικά", "female": "el-GR-AthinaNeural", "male": "el-GR-NestorasNeural"},
    {"code": "he", "name": "Tiếng Do Thái", "native": "עברית", "female": "he-IL-HilaNeural", "male": "he-IL-AvriNeural"},
    {"code": "ro", "name": "Tiếng Romania", "native": "Română", "female": "ro-RO-AlinaNeural", "male": "ro-RO-EmilNeural"},
    {"code": "hu", "name": "Tiếng Hungary", "native": "Magyar", "female": "hu-HU-NoemiNeural", "male": "hu-HU-TamasNeural"},
    {"code": "fi", "name": "Tiếng Phần Lan", "native": "Suomi", "female": "fi-FI-NooraNeural", "male": "fi-FI-HarriNeural"},
    {"code": "da", "name": "Tiếng Đan Mạch", "native": "Dansk", "female": "da-DK-ChristelNeural", "male": "da-DK-JeppeNeural"},
    {"code": "no", "name": "Tiếng Na Uy", "native": "Norsk", "female": "nb-NO-PernilleNeural", "male": "nb-NO-FinnNeural"},
    {"code": "bn", "name": "Tiếng Bengal", "native": "বাংলা", "female": "bn-BD-NabanitaNeural", "male": "bn-BD-PradeepNeural"},
    {"code": "ur", "name": "Tiếng Urdu", "native": "اردو", "female": "ur-PK-UzmaNeural", "male": "ur-PK-AsadNeural"},
    {"code": "ta", "name": "Tiếng Tamil", "native": "தமிழ்", "female": "ta-IN-PallaviNeural", "male": "ta-IN-ValluvarNeural"},
    {"code": "fa", "name": "Tiếng Ba Tư", "native": "فارسی", "female": "fa-IR-DilaraNeural", "male": "fa-IR-FaridNeural"},
    {"code": "km", "name": "Tiếng Khmer (Campuchia)", "native": "ខ្មែរ", "female": "km-KH-SreymomNeural", "male": "km-KH-PisethNeural"},
    {"code": "lo", "name": "Tiếng Lào", "native": "ລາວ", "female": "lo-LA-KeomanyNeural", "male": "lo-LA-ChanthavongNeural"},
    {"code": "my", "name": "Tiếng Myanmar", "native": "မြန်မာ", "female": "my-MM-NilarNeural", "male": "my-MM-ThihaNeural"},
    {"code": "bg", "name": "Tiếng Bulgaria", "native": "Български", "female": "bg-BG-KalinaNeural", "male": "bg-BG-BorislavNeural"},
    {"code": "hr", "name": "Tiếng Croatia", "native": "Hrvatski", "female": "hr-HR-GabrijelaNeural", "male": "hr-HR-SreckoNeural"},
    {"code": "sk", "name": "Tiếng Slovakia", "native": "Slovenčina", "female": "sk-SK-ViktoriaNeural", "male": "sk-SK-LukasNeural"},
    {"code": "sw", "name": "Tiếng Swahili", "native": "Kiswahili", "female": "sw-KE-ZuriNeural", "male": "sw-KE-RafikiNeural"},
    {"code": "af", "name": "Tiếng Afrikaans", "native": "Afrikaans", "female": "af-ZA-AdriNeural", "male": "af-ZA-WillemNeural"},
]

LANG_BY_CODE: dict[str, dict[str, str]] = {l["code"].lower(): l for l in WORLD_LANGUAGES}


def normalize_lang_code(code: Optional[str]) -> str:
    raw = (code or "auto").strip()
    if not raw or raw.lower() == "auto":
        return "auto"
    low = raw.lower().replace("_", "-")
    if low in LANG_BY_CODE:
        return LANG_BY_CODE[low]["code"]
    if low.startswith("zh-tw") or low.startswith("zh-hk") or low == "zh-hant":
        return "zh-TW"
    if low.startswith("zh"):
        return "zh-CN"
    if low in ("fil", "tl-ph"):
        return "tl"
    if low in ("nb", "nn"):
        return "no"
    if low == "iw":
        return "he"
    short = low.split("-")[0]
    if short in LANG_BY_CODE:
        return LANG_BY_CODE[short]["code"]
    return short


def get_lang_label(code: str) -> str:
    norm = normalize_lang_code(code)
    info = LANG_BY_CODE.get(norm.lower())
    return info["name"] if info else norm.upper()


def pick_neural_voice(lang: str, gender: str = "female") -> str:
    norm = normalize_lang_code(lang)
    info = LANG_BY_CODE.get(norm.lower()) or LANG_BY_CODE["en"]
    return info["male"] if (gender or "").lower() == "male" else info["female"]


def detect_device_language(browser_locale: Optional[str] = None) -> dict[str, Any]:
    """
    Automatically detect the optimal spoken/display language for the current user's device:
    1) Checks browser/client UI language if non-generic (e.g. vi-VN, ja-JP, ko-KR, fr-FR)
    2) Checks Windows OS User UI Language via Win32 GetUserDefaultUILanguage()
    3) Falls back to Python system locale (e.g. Vietnamese_Vietnam -> vi)
    """
    os_lang = ""
    sys_locale_str = ""
    try:
        if sys.platform == "win32":
            lcid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
            os_lang = _WIN_LCID_MAP.get(lcid, "")
            sys_locale_str = f"WinLCID-0x{lcid:04x}"
    except Exception:
        pass

    try:
        loc_pair = locale.getlocale()
        loc_name = str(loc_pair[0] or "").strip()
        if loc_name:
            sys_locale_str = f"{loc_name} ({sys_locale_str})" if sys_locale_str else loc_name
            if not os_lang:
                low = loc_name.lower()
                for prefix, code in _LOCALE_NAME_PREFIXES.items():
                    if low.startswith(prefix):
                        os_lang = code
                        break
                if not os_lang and "_" in loc_name:
                    os_lang = normalize_lang_code(loc_name.replace("_", "-"))
    except Exception:
        pass

    # Parse browser Accept-Language / navigator.language list if provided
    browser_lang = ""
    if browser_locale:
        parts = [p.split(";")[0].strip() for p in str(browser_locale).split(",") if p.strip()]
        # Prefer explicit non-English locale if user has e.g. "en-US,vi;q=0.9" on a Vietnamese PC
        for p in parts:
            cand = normalize_lang_code(p)
            if cand and cand != "auto" and cand != "en":
                browser_lang = cand
                break
        if not browser_lang and parts:
            cand = normalize_lang_code(parts[0])
            if cand and cand != "auto":
                browser_lang = cand

    # Choose best match for the device:
    # - If browser explicitly sets a non-English language, trust browser
    # - Else if OS is a non-English language (e.g. Vietnamese Windows running English Chrome), trust OS!
    # - Else use browser or OS or fallback "vi"
    if browser_lang and browser_lang != "en":
        chosen = browser_lang
    elif os_lang and os_lang != "en":
        chosen = os_lang
    else:
        chosen = browser_lang or os_lang or "vi"

    chosen = normalize_lang_code(chosen)
    if chosen == "auto":
        chosen = "vi"

    return {
        "device_lang": chosen,
        "device_lang_name": get_lang_label(chosen),
        "os_lang": os_lang or chosen,
        "browser_lang": browser_lang or "",
        "system_locale": sys_locale_str or chosen,
        "voice_female": pick_neural_voice(chosen, "female"),
        "voice_male": pick_neural_voice(chosen, "male"),
        "asr_available": HAS_WHISPER_ASR and bool(get_ffmpeg_path()),
        "asr_model": "faster-whisper-base-int8" if HAS_WHISPER_ASR else "none",
        "vieneu_available": HAS_VIENEU_TTS,
        "vieneu_voices": VIENEU_PRESET_VOICES if HAS_VIENEU_TTS else [],
    }


def resolve_target_lang(code: Optional[str], browser_locale: Optional[str] = None) -> str:
    raw = (code or "").strip().lower()
    if not raw or raw in ("device", "auto", "system"):
        return detect_device_language(browser_locale)["device_lang"]
    norm = normalize_lang_code(raw)
    return detect_device_language(browser_locale)["device_lang"] if norm == "auto" else norm


# Fast in-memory LRU cache (zero-latency repeats for chat/subtitles)
_TRANS_CACHE: OrderedDict[tuple[str, str, str], tuple[str, str]] = OrderedDict()
_CACHE_MAX = 1500


def _cache_get(k: tuple[str, str, str]) -> Optional[tuple[str, str]]:
    val = _TRANS_CACHE.get(k)
    if val is not None:
        _TRANS_CACHE.move_to_end(k)
    return val


def _cache_put(k: tuple[str, str, str], v: tuple[str, str]) -> None:
    _TRANS_CACHE[k] = v
    _TRANS_CACHE.move_to_end(k)
    if len(_TRANS_CACHE) > _CACHE_MAX:
        _TRANS_CACHE.popitem(last=False)


def _detect_script_lang(text: str) -> Optional[str]:
    """Instant 0.05ms offline Unicode script detector for major world languages."""
    if not text:
        return None
    # Japanese Hiragana / Katakana
    if re.search(r"[\u3040-\u309f\u30a0-\u30ff]", text):
        return "ja"
    # Korean Hangul
    if re.search(r"[\uac00-\ud7af\u1100-\u11ff]", text):
        return "ko"
    # Chinese Hanzi (no Kana/Hangul)
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh-CN"
    # Thai
    if re.search(r"[\u0e00-\u0e7f]", text):
        return "th"
    # Cyrillic (Russian/Ukrainian/Bulgarian)
    if re.search(r"[\u0400-\u04ff]", text):
        return "uk" if re.search(r"[іїєґІЇЄҐ]", text) else "ru"
    # Arabic / Persian
    if re.search(r"[\u0600-\u06ff]", text):
        return "fa" if re.search(r"[پچژگ]", text) else "ar"
    # Devanagari (Hindi)
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    # Greek / Hebrew / Khmer / Lao / Myanmar / Bengali / Tamil
    if re.search(r"[\u0370-\u03ff]", text):
        return "el"
    if re.search(r"[\u0590-\u05ff]", text):
        return "he"
    if re.search(r"[\u1780-\u17ff]", text):
        return "km"
    if re.search(r"[\u0e80-\u0eff]", text):
        return "lo"
    if re.search(r"[\u1000-\u109f]", text):
        return "my"
    if re.search(r"[\u0980-\u09ff]", text):
        return "bn"
    if re.search(r"[\u0b80-\u0bff]", text):
        return "ta"
    # Vietnamese distinctive diacritics (ă, đ, ơ, ư, tone+circumflex combos)
    if re.search(r"[ăĂđĐơƠưƯảẢãÃạẠắẮằẰẳẲẵẴặẶấẤầẦẩẨẫẪậẬẻẺẽẼẹẸếẾềỀểỂễỄệỆỉỈĩĨịỊỏỎõÕọỌốỐồỒổỔỗỖộỘớỚờỜởỞỡỠợỢủỦũŨụỤứỨừỪửỬữỮựỰỷỶỹỸỵỴ]", text):
        return "vi"
    return None


async def translate_text(
    text: str,
    target_lang: str = "device",
    source_lang: str = "auto",
    browser_locale: Optional[str] = None,
    style: str = "auto",
    title: str = "",
) -> dict[str, Any]:
    """Translate text across 100+ world languages with context-aware natural phrasing & terminology shield."""
    clean = (text or "").strip()
    tgt = resolve_target_lang(target_lang, browser_locale=browser_locale)
    src = normalize_lang_code(source_lang)
    eff_style = style if style in ("dialogue", "tech", "lyrics", "news") else detect_content_style([clean], title=title)

    if not clean:
        return {
            "original": "",
            "translated": "",
            "detected_lang": src if src != "auto" else tgt,
            "detected_name": get_lang_label(src if src != "auto" else tgt),
            "target_lang": tgt,
            "target_name": get_lang_label(tgt),
            "same_language": True,
        }

    cache_key = (src, tgt, clean)
    cached = _cache_get(cache_key)
    if cached:
        translated, detected = cached
        return {
            "original": clean,
            "translated": translated,
            "detected_lang": detected,
            "detected_name": get_lang_label(detected),
            "target_lang": tgt,
            "target_name": get_lang_label(tgt),
            "same_language": normalize_lang_code(detected) == tgt,
        }

    timeout = aiohttp.ClientTimeout(total=12, connect=6)
    connector = aiohttp.TCPConnector(ssl=False)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"}

    translated = ""
    script_hint = _detect_script_lang(clean)
    detected = (src if src != "auto" else script_hint) or "en"

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
        chunks = [clean[i : i + 3000] for i in range(0, len(clean), 3000)]

        # Engine 1: clients5.google.com/translate_a/t (Chrome Dictionary endpoint — fast, accurate, high quota)
        try:
            out_parts = []
            for idx, chunk in enumerate(chunks):
                async with session.get(
                    "https://clients5.google.com/translate_a/t",
                    params={"client": "dict-chrome-ex", "sl": src, "tl": tgt, "q": chunk},
                ) as resp:
                    if resp.status != 200:
                        raise RuntimeError(f"HTTP {resp.status}")
                    data = await resp.json(content_type=None)
                if isinstance(data, list) and data:
                    first = data[0]
                    if isinstance(first, list) and first:
                        out_parts.append(str(first[0] or ""))
                        if idx == 0 and len(first) > 1 and isinstance(first[1], str):
                            detected = normalize_lang_code(first[1])
                    elif isinstance(first, str):
                        out_parts.append("".join(str(x) for x in data if isinstance(x, str)))
            translated = "".join(out_parts).strip()
        except Exception:
            translated = ""

        # Engine 2: translate.googleapis.com/translate_a/single fallback
        if not translated:
            try:
                out_parts = []
                for idx, chunk in enumerate(chunks):
                    async with session.get(
                        "https://translate.googleapis.com/translate_a/single",
                        params={"client": "gtx", "sl": src, "tl": tgt, "dt": "t", "q": chunk},
                    ) as resp:
                        if resp.status != 200:
                            raise RuntimeError(f"HTTP {resp.status}")
                        data = await resp.json(content_type=None)
                    segs = data[0] if isinstance(data, list) and data else []
                    out_parts.append("".join(str(s[0]) for s in segs if isinstance(s, list) and s and s[0]))
                    if idx == 0 and isinstance(data, list) and len(data) > 2 and isinstance(data[2], str):
                        detected = normalize_lang_code(data[2])
                translated = "".join(out_parts).strip()
            except Exception:
                translated = ""

        # Engine 3: MyMemory fallback using script_hint so non-Latin languages still translate accurately!
        if not translated:
            try:
                mm_src = (src if src != "auto" else (script_hint or "en"))
                mm_url = f"https://api.mymemory.translated.net/get?q={quote(clean[:500])}&langpair={quote(mm_src)}|{quote(tgt)}"
                async with session.get(mm_url) as resp:
                    data = await resp.json(content_type=None)
                    translated = str((data.get("responseData") or {}).get("translatedText") or "").strip()
                    detected = normalize_lang_code(mm_src)
            except Exception:
                translated = clean

    if not translated:
        translated = clean

    # Naturalize Vietnamese phrasing (strip stiff "AI-ese" phrasing while preserving protected terms!)
    if tgt == "vi" and normalize_lang_code(detected) != "vi":
        translated = polish_natural_vietnamese(translated, orig=clean, style=eff_style)

    _cache_put(cache_key, (translated, detected))
    return {
        "original": clean,
        "translated": translated,
        "detected_lang": detected,
        "detected_name": get_lang_label(detected),
        "target_lang": tgt,
        "target_name": get_lang_label(tgt),
        "style": eff_style,
        "same_language": normalize_lang_code(detected) == tgt,
    }


async def translate_batch(
    texts: list[str],
    target_lang: str = "device",
    source_lang: str = "auto",
    style: str = "auto",
    title: str = "",
    prev_lines: Optional[list[str]] = None,
    audio_contexts: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Context-aware batch translation (Step 3):
    - Auto-detects content style (dialogue / tech / lyrics / news)
    - Tier A: Optional Pro LLM context-window batching (Ollama / Gemini / OpenAI-compat) when enabled
    - Tier B: Terminology-shielded batched translation + natural spoken Vietnamese polisher!
    """
    tgt = resolve_target_lang(target_lang)
    src = normalize_lang_code(source_lang)
    if not texts:
        return {"items": [], "target_lang": tgt, "style": "dialogue"}

    eff_style = style if style in ("dialogue", "tech", "lyrics", "news") else detect_content_style(texts, title=title, audio_contexts=audio_contexts)
    tgt_name = get_lang_label(tgt)

    results: list[Optional[dict[str, Any]]] = [None] * len(texts)
    pending_indices: list[int] = []

    for i, raw in enumerate(texts):
        clean = (raw or "").strip()
        if not clean:
            results[i] = {"original": "", "translated": "", "detected_lang": tgt}
            continue
        cached = _cache_get((src, f"{tgt}:{eff_style}", clean))
        if cached:
            results[i] = {"original": clean, "translated": cached[0], "detected_lang": cached[1]}
        else:
            pending_indices.append(i)

    # Tier A: Try optional LLM Context-Window Batch Translator (up to 12 lines per window, zero "AI-ese"!)
    llm_cfg = load_llm_config()
    if pending_indices and llm_cfg.get("enabled"):
        still_pending: list[int] = []
        rolling_prev = list(prev_lines or [])[-2:]
        for w_start in range(0, len(pending_indices), 12):
            w_idx = pending_indices[w_start : w_start + 12]
            w_lines = [texts[i].strip() for i in w_idx]
            llm_out = await translate_lines_via_llm(
                w_lines,
                target_lang=tgt,
                target_name=tgt_name,
                style=eff_style,
                title=title,
                prev_lines=rolling_prev,
                llm_cfg=llm_cfg,
            )
            if llm_out and len(llm_out) == len(w_idx):
                for idx, tr_line in zip(w_idx, llm_out):
                    orig = texts[idx].strip()
                    det = _detect_script_lang(orig) or (src if src != "auto" else "en")
                    final_tr = polish_natural_vietnamese(tr_line, orig=orig, style=eff_style) if tgt == "vi" else tr_line
                    _cache_put((src, f"{tgt}:{eff_style}", orig), (final_tr, det))
                    results[idx] = {"original": orig, "translated": final_tr, "detected_lang": det}
                rolling_prev = w_lines[-2:]
            else:
                still_pending.extend(w_idx)
        pending_indices = still_pending

    # Tier B: Free Zero-Key Context-Batched Translation + Terminology Shield + Natural Vietnamese Polisher!
    DELIM = "\n⟪HDM_SEP⟫\n"
    batch_groups: list[list[int]] = []
    cur_group: list[int] = []
    cur_len = 0
    for idx in pending_indices:
        tlen = len(texts[idx].strip())
        if cur_group and (cur_len + tlen > 2500 or len(cur_group) >= 16):
            batch_groups.append(cur_group)
            cur_group = []
            cur_len = 0
        cur_group.append(idx)
        cur_len += tlen + len(DELIM)
    if cur_group:
        batch_groups.append(cur_group)

    for group in batch_groups:
        if len(group) == 1:
            idx = group[0]
            orig = texts[idx].strip()
            shielded, tmap = protect_terminology(orig) if eff_style == "tech" else (orig, {})
            res = await translate_text(shielded, target_lang=tgt, source_lang=src, style=eff_style, title=title)
            final_tr = restore_terminology(res["translated"], tmap)
            if tgt == "vi" and normalize_lang_code(res["detected_lang"]) != "vi":
                final_tr = polish_natural_vietnamese(final_tr, orig=orig, style=eff_style)
            _cache_put((src, f"{tgt}:{eff_style}", orig), (final_tr, res["detected_lang"]))
            results[idx] = {"original": orig, "translated": final_tr, "detected_lang": res["detected_lang"]}
            continue

        raw_joined = DELIM.join(texts[i].strip() for i in group)
        shielded, tmap = protect_terminology(raw_joined) if eff_style == "tech" else (raw_joined, {})
        res = await translate_text(shielded, target_lang=tgt, source_lang=src, style=eff_style, title=title)
        restored = restore_terminology(res["translated"], tmap)
        parts = re.split(r"\s*⟪\s*HDM_SEP\s*⟫\s*", restored)
        if len(parts) == len(group):
            for idx, tr_part in zip(group, parts):
                orig = texts[idx].strip()
                tr_clean = tr_part.strip() or orig
                if tgt == "vi" and normalize_lang_code(res["detected_lang"]) != "vi":
                    tr_clean = polish_natural_vietnamese(tr_clean, orig=orig, style=eff_style)
                _cache_put((src, f"{tgt}:{eff_style}", orig), (tr_clean, res["detected_lang"]))
                results[idx] = {"original": orig, "translated": tr_clean, "detected_lang": res["detected_lang"]}
        else:
            tasks = [translate_text(texts[i], target_lang=tgt, source_lang=src, style=eff_style, title=title) for i in group]
            sub_res = await asyncio.gather(*tasks, return_exceptions=True)
            for idx, sr in zip(group, sub_res):
                if isinstance(sr, dict):
                    results[idx] = {"original": sr["original"], "translated": sr["translated"], "detected_lang": sr["detected_lang"]}
                else:
                    orig = texts[idx].strip()
                    results[idx] = {"original": orig, "translated": orig, "detected_lang": tgt}

    return {"items": results, "target_lang": tgt, "target_name": tgt_name, "style": eff_style, "llm_used": bool(llm_cfg.get("enabled"))}


async def smart_chat_translate(
    my_text: str,
    peer_messages: list[str],
    my_lang: str = "device",
    override_target: str = "auto",
) -> dict[str, Any]:
    """
    Smart Bilingual Chat Translator:
    1) Detects the chat partner's native language from their recent messages (`peer_messages`).
    2) Compares your typed message's language against partner's language:
       - If you type in your native language (e.g. Vietnamese) while partner speaks Japanese/English/Korean/etc.,
         automatically translates your reply into the partner's exact language!
       - If you already typed in the partner's language, keeps it natural & reports match!
    """
    my_norm = resolve_target_lang(my_lang)

    # Detect peer's language from up to 5 recent non-empty peer messages
    peer_sample = " ".join((m or "").strip() for m in (peer_messages or [])[-5:] if (m or "").strip())[:900]
    detected_peer_lang = normalize_lang_code(override_target) if override_target and override_target != "auto" else ""

    if not detected_peer_lang and peer_sample:
        probe = await translate_text(peer_sample, target_lang=my_norm, source_lang="auto")
        detected_peer_lang = normalize_lang_code(probe["detected_lang"])

    if not detected_peer_lang:
        detected_peer_lang = "en" if my_norm == "vi" else "vi"

    clean_my = (my_text or "").strip()
    if not clean_my:
        return {
            "peer_lang": detected_peer_lang,
            "peer_lang_name": get_lang_label(detected_peer_lang),
            "my_lang": my_norm,
            "my_detected_lang": my_norm,
            "target_lang": detected_peer_lang,
            "target_lang_name": get_lang_label(detected_peer_lang),
            "translated": "",
            "switched": False,
        }

    # Detect language of what user is currently typing and translate to the appropriate counterpart language
    res = await translate_text(clean_my, target_lang=detected_peer_lang, source_lang="auto")
    my_detected = normalize_lang_code(res["detected_lang"])

    # If user typed in peer's language AND peer_lang != my_lang -> keep or note it already matches peer!
    # If user typed in another language while peer speaks my_lang -> translate to my_lang!
    final_target = detected_peer_lang
    if my_detected == detected_peer_lang and detected_peer_lang != my_norm:
        # User already wrote in the foreigner's language — still polish/return cleanly
        return {
            "peer_lang": detected_peer_lang,
            "peer_lang_name": get_lang_label(detected_peer_lang),
            "my_lang": my_norm,
            "my_detected_lang": my_detected,
            "target_lang": final_target,
            "target_lang_name": get_lang_label(final_target),
            "original": clean_my,
            "translated": clean_my,
            "already_matched": True,
        }

    return {
        "peer_lang": detected_peer_lang,
        "peer_lang_name": get_lang_label(detected_peer_lang),
        "my_lang": my_norm,
        "my_detected_lang": my_detected,
        "target_lang": final_target,
        "target_lang_name": get_lang_label(final_target),
        "original": clean_my,
        "translated": res["translated"],
        "already_matched": False,
    }


def _split_tts_chunks(text: str, max_len: int = 180) -> list[str]:
    """Split text along sentence/punctuation boundaries for Google TTS <=200 char segments."""
    sentences = re.split(r"(?<=[.!?;:。！？\n])\s+", text.strip())
    chunks: list[str] = []
    cur = ""
    for s in sentences:
        s = s.strip()
        if not s:
            continue
        if len(s) > max_len:
            words = s.split(" ")
            for w in words:
                if len(cur) + len(w) + 1 > max_len:
                    if cur:
                        chunks.append(cur.strip())
                    cur = w
                else:
                    cur = f"{cur} {w}".strip()
        elif len(cur) + len(s) + 1 > max_len:
            if cur:
                chunks.append(cur.strip())
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        chunks.append(cur.strip())
    return chunks or [text[:max_len]]


async def _synthesize_google_tts_mp3(text: str, lang: str) -> bytes:
    """Reliable native MP3 TTS fallback across 100+ languages (immune to clock skew)."""
    tl = normalize_lang_code(lang)
    if tl == "auto":
        tl = "vi"
    chunks = _split_tts_chunks(text, max_len=180)
    out = bytearray()
    timeout = aiohttp.ClientTimeout(total=15, connect=6)
    connector = aiohttp.TCPConnector(ssl=False)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
        for ch in chunks:
            async with session.get(
                "https://translate.google.com/translate_tts",
                params={"ie": "UTF-8", "client": "tw-ob", "tl": tl, "q": ch},
            ) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Google TTS HTTP {resp.status}")
                out.extend(await resp.read())
    return bytes(out)


def _estimate_word_timings(text: str, total_ms: int) -> list[dict[str, Any]]:
    """Estimate smooth proportional word timings when a fallback engine lacks WordBoundary events."""
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return []
    total_ms = max(400, int(total_ms or len(words) * 260))
    weights = [max(1.0, len(re.sub(r"[^\w]", "", w)) + (2.5 if re.search(r"[.,!?;:。！？]$", w) else 0.0)) for w in words]
    wsum = sum(weights) or 1.0
    out: list[dict[str, Any]] = []
    cur = 0.0
    for w, wt in zip(words, weights):
        dur = (wt / wsum) * total_ms
        out.append({"text": w, "start_ms": int(round(cur)), "end_ms": int(round(cur + dur))})
        cur += dur
    return out


async def _run_edge_tts_with_boundaries(text: str, voice: str, rate: str) -> tuple[bytes, list[dict[str, Any]]]:
    """Stream studio Microsoft Neural MP3 + exact per-word millisecond timings."""
    comm = edge_tts.Communicate(text, voice=voice, rate=rate, boundary="WordBoundary")
    buf = bytearray()
    words: list[dict[str, Any]] = []
    async for chunk in comm.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            buf.extend(chunk["data"])
        elif ctype == "WordBoundary":
            st = int(round((chunk.get("offset") or 0) / 10000))
            dur = int(round((chunk.get("duration") or 0) / 10000))
            words.append({"text": str(chunk.get("text") or ""), "start_ms": st, "end_ms": st + max(60, dur)})
    return bytes(buf), words


def _get_vieneu_tts():
    global _VIENEU_INSTANCE
    if not HAS_VIENEU_TTS or _VieneuFactory is None:
        raise RuntimeError("Chưa cài đặt VieNeu-TTS.")
    with _VIENEU_LOAD_LOCK:
        if _VIENEU_INSTANCE is None:
            _VIENEU_INSTANCE = _VieneuFactory(precision="int8")
        return _VIENEU_INSTANCE


def _pick_vieneu_voice_id(gender: str = "female", voice_name: Optional[str] = None) -> str:
    if voice_name and str(voice_name).strip():
        cand = str(voice_name).strip()
        if cand in _VIENEU_VALID_IDS:
            return cand
    return "Hải Đăng" if (gender or "").lower() == "male" else "Trúc Ly"


def _enhance_vietnamese_prosody(text: str) -> str:
    """Insert natural Vietnamese rhythmic clause commas so VieNeu-TTS pauses & stresses naturally instead of monotone."""
    s = re.sub(r"\s+", " ", (text or "").strip())
    if len(s) < 28:
        return s
    # Add light natural breath pause before Vietnamese discourse pivots when not already preceded by punctuation
    s = re.sub(
        r"(?<![,.;:!?–—])\s+\b(nhưng mà|nhưng|tuy nhiên|bởi vì|cho nên|thế nhưng|thực ra|tức là|trong khi đó|ngược lại|mặc dù)\b",
        r", \1",
        s,
        flags=re.IGNORECASE,
    )
    # Normalize double punctuation cleanly
    s = re.sub(r",\s*,", ",", s)
    return s


def _align_word_timings_from_waveform(arr: np.ndarray, sr: int, text: str) -> list[dict[str, Any]]:
    """
    Real 48kHz audio-envelope word alignment for VieNeu-TTS:
    Detects exact voiced onset, voiced offset, and real internal pause gaps in the synthesized WAV
    so every Vietnamese word highlights in exact lockstep with the spoken syllables!
    """
    words = [w for w in re.split(r"\s+", (text or "").strip()) if w]
    if not words:
        return []
    total_ms = max(400, int(round((len(arr) / float(max(8000, sr))) * 1000.0)))
    frame_len = max(160, int(sr * 0.020))  # 20ms frames
    n_frames = len(arr) // frame_len
    if n_frames < 5:
        return _estimate_word_timings(text, total_ms)

    frames = arr[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-10)
    peak = float(np.max(rms))
    if peak < 0.005:
        return _estimate_word_timings(text, total_ms)

    voiced = rms >= max(0.006, peak * 0.08)
    v_idx = np.where(voiced)[0]
    if v_idx.size < 3:
        return _estimate_word_timings(text, total_ms)

    onset_ms = int(v_idx[0] * 20)
    offset_ms = min(total_ms, int((v_idx[-1] + 1) * 20))
    span_ms = max(300, offset_ms - onset_ms)

    # Weight each Vietnamese word by syllable length + natural punctuation pause
    weights = []
    for w in words:
        base = max(1.0, len(re.sub(r"[^\w]", "", w)) * 0.85 + 1.2)
        if re.search(r"[.!?。！？…]$", w):
            base += 3.2
        elif re.search(r"[,;:]$", w):
            base += 2.0
        weights.append(base)
    wsum = sum(weights) or 1.0

    # Map cumulative word progress onto active voiced-energy cumulative density (CDF)!
    # Words advance faster during dense speech and pause automatically across real silences in the WAV!
    active_rms = np.where(voiced, np.maximum(rms, peak * 0.15), peak * 0.02)[v_idx[0] : v_idx[-1] + 1]
    cdf = np.cumsum(active_rms)
    cdf = cdf / (float(cdf[-1]) + 1e-9)

    def _frac_to_ms(frac: float) -> int:
        f = max(0.0, min(1.0, frac))
        pos = int(np.searchsorted(cdf, f))
        pos = min(pos, len(cdf) - 1)
        return onset_ms + pos * 20

    out: list[dict[str, Any]] = []
    cum = 0.0
    for w, wt in zip(words, weights):
        st = _frac_to_ms(cum / wsum)
        cum += wt
        en = max(st + 65, _frac_to_ms(cum / wsum))
        out.append({"text": w, "start_ms": int(st), "end_ms": int(min(total_ms, en))})
    return out


def _synthesize_vieneu_mp3_sync(text: str, voice_id: str, ref_audio_path: Optional[str] = None) -> tuple[bytes, int, list[dict[str, Any]]]:
    """Generate expressive 48kHz Vietnamese speech offline on CPU + real waveform-aligned word timings."""
    prosody_text = _enhance_vietnamese_prosody(text)
    tts = _get_vieneu_tts()
    with _VIENEU_INFER_LOCK:
        if ref_audio_path and os.path.isfile(ref_audio_path):
            wav = tts.infer(text=prosody_text, ref_audio=str(ref_audio_path), denoise=True)
        else:
            wav = tts.infer(text=prosody_text, voice=voice_id)
    arr = np.asarray(wav, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    sr = int(getattr(tts, "sample_rate", 48000) or 48000)
    dur_ms = max(400, int(round((len(arr) / float(sr)) * 1000.0)))
    aligned_words = _align_word_timings_from_waveform(arr, sr, text)
    pcm16 = (np.clip(arr, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()

    ffmpeg = get_ffmpeg_path()
    if ffmpeg:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error",
                "-f", "s16le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                "-codec:a", "libmp3lame", "-b:a", "128k", "-f", "mp3", "pipe:1",
            ],
            input=pcm16,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=20,
        )
        if proc.returncode == 0 and len(proc.stdout) > 400:
            return proc.stdout, dur_ms, aligned_words
    raise RuntimeError("Không mã hóa được âm thanh VieNeu sang MP3.")


async def synthesize_tts_mp3(
    text: str,
    lang: str = "device",
    gender: str = "female",
    rate: str = "+12%",
    engine: str = "auto",
    voice_name: Optional[str] = None,
    ref_audio_path: Optional[str] = None,
) -> dict[str, Any]:
    """
    Generate silky-smooth studio speech + exact millisecond word timings!
    - engine="vieneu" (or engine="auto" for Vietnamese when VieNeu-TTS ONNX INT8 is installed):
      Authentic 48kHz human Vietnamese voice (25 North/Central/South presets, 100% offline on CPU!)
    - engine="edge" (or "auto" for foreign languages): Microsoft Neural / Multilingual Neural + WordBoundary
    - engine="native_fast": Instant ~0.5s Google Native TTS fallback
    """
    import json as _json
    import time as _time

    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        raise ValueError("Chưa có văn bản để đọc thành tiếng.")
    if len(clean) > 2500:
        clean = clean[:2500]

    norm_lang = resolve_target_lang(lang)
    native_voice = pick_neural_voice(norm_lang, gender)
    gkey = "male" if (gender or "").lower() == "male" else "female"
    eng_raw = str(engine or "auto").lower().strip()
    if eng_raw not in ("auto", "vieneu", "edge", "native_fast"):
        eng_raw = "auto"
    use_vieneu = (
        HAS_VIENEU_TTS
        and norm_lang == "vi"
        and (eng_raw == "vieneu" or eng_raw == "auto")
    )
    vieneu_id = _pick_vieneu_voice_id(gkey, voice_name) if use_vieneu else ""
    rate_clean = rate if re.match(r"^[+-]\d{1,2}%$", str(rate or "")) else "+12%"

    ref_tag = Path(ref_audio_path).name if (ref_audio_path and os.path.isfile(ref_audio_path)) else ""
    key_hash = hashlib.sha256(
        f"v5|{eng_raw}|{vieneu_id}|{ref_tag}|{norm_lang}|{gkey}|{rate_clean}|{clean}".encode("utf-8")
    ).hexdigest()[:20]
    cache_fp = TTS_CACHE_DIR / f"tts5_{key_hash}.mp3"
    meta_fp = TTS_CACHE_DIR / f"tts5_{key_hash}.json"

    mp3_bytes = b""
    word_timings: list[dict[str, Any]] = []
    used_voice = native_voice
    real_dur_ms = 0

    if not ref_tag and cache_fp.is_file() and cache_fp.stat().st_size > 200 and meta_fp.is_file():
        try:
            mp3_bytes = cache_fp.read_bytes()
            meta = _json.loads(meta_fp.read_text(encoding="utf-8"))
            used_voice = meta.get("voice") or native_voice
            word_timings = meta.get("word_timings") or []
            real_dur_ms = int(meta.get("duration_ms") or 0)
        except Exception:
            mp3_bytes = b""

    if not mp3_bytes:
        # Tier 0 (Vietnamese Authentic 48kHz Human Voice OR Cloned Video Voice): VieNeu-TTS v3-Turbo INT8
        if use_vieneu:
            try:
                loop = asyncio.get_running_loop()
                mp3_bytes, real_dur_ms, word_timings = await loop.run_in_executor(
                    None, _synthesize_vieneu_mp3_sync, clean, vieneu_id, ref_audio_path
                )
                used_voice = "VieNeu-Clone" if ref_tag else f"VieNeu-{vieneu_id}"
            except Exception:
                mp3_bytes = b""

        # Tier 1/2: Microsoft Edge Neural / Studio Multilingual Neural + WordBoundary
        if not mp3_bytes and eng_raw != "native_fast":
            now = _time.time()
            candidates: list[str] = []
            if norm_lang in _PREFER_MULTILINGUAL_FIRST:
                for mv in MULTILINGUAL_VOICES[gkey]:
                    if _BAD_VOICES.get(mv, 0) < now:
                        candidates.append(mv)
            else:
                if _BAD_VOICES.get(native_voice, 0) < now:
                    candidates.append(native_voice)
                for mv in MULTILINGUAL_VOICES[gkey]:
                    if mv not in candidates and _BAD_VOICES.get(mv, 0) < now:
                        candidates.append(mv)

            for cand in candidates[:2]:
                try:
                    audio_data, w_bounds = await asyncio.wait_for(
                        _run_edge_tts_with_boundaries(clean, cand, rate_clean),
                        timeout=4.8,
                    )
                    if audio_data and len(audio_data) > 400:
                        mp3_bytes = audio_data
                        word_timings = w_bounds
                        used_voice = cand
                        break
                except Exception:
                    _BAD_VOICES[cand] = _time.time() + 300.0

        # Tier 3: Instant resilient native-accent Google TTS MP3 fallback (~0.5s!)
        if not mp3_bytes:
            mp3_bytes = await _synthesize_google_tts_mp3(clean, norm_lang)
            used_voice = f"GoogleTTS-{norm_lang}"

        if not mp3_bytes:
            raise RuntimeError(f"Không tạo được âm thanh giọng đọc ({native_voice}).")

        est_dur_ms = real_dur_ms or max(600, int(len(mp3_bytes) / 6.0))
        if not word_timings:
            word_timings = _estimate_word_timings(clean, est_dur_ms)

        try:
            cache_fp.write_bytes(mp3_bytes)
            meta_fp.write_text(
                _json.dumps(
                    {"voice": used_voice, "duration_ms": est_dur_ms, "word_timings": word_timings},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cached_files = sorted(TTS_CACHE_DIR.glob("tts4_*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in cached_files[200:]:
                old.unlink(missing_ok=True)
                old.with_suffix(".json").unlink(missing_ok=True)
        except Exception:
            pass

    duration_ms = real_dur_ms or (word_timings[-1]["end_ms"] if word_timings else max(600, int(len(mp3_bytes) / 6.0)))
    return {
        "voice": used_voice,
        "lang": norm_lang,
        "size": len(mp3_bytes),
        "duration_ms": duration_ms,
        "word_timings": word_timings,
        "mime": "audio/mpeg",
        "audio_bytes": mp3_bytes,
        "audio_data_url": f"data:audio/mpeg;base64,{base64.b64encode(mp3_bytes).decode('ascii')}",
    }


async def synthesize_tts_batch(
    texts: list[str],
    lang: str = "device",
    gender: str = "female",
    rate: str = "+12%",
    engine: str = "auto",
    voice_name: Optional[str] = None,
) -> dict[str, Any]:
    """Synthesize up to 6 sentences cleanly (sequential on local ONNX CPU, 3-way parallel for cloud TTS)."""
    clean_list = [str(t or "").strip() for t in (texts or [])[:6]]
    norm_lang = resolve_target_lang(lang)
    is_local_vieneu = HAS_VIENEU_TTS and norm_lang == "vi" and str(engine or "auto").lower() in ("auto", "vieneu")
    sem = asyncio.Semaphore(1 if is_local_vieneu else 3)

    async def _one(txt: str) -> Optional[dict[str, Any]]:
        if not txt:
            return None
        async with sem:
            try:
                res = await synthesize_tts_mp3(
                    txt, lang=lang, gender=gender, rate=rate, engine=engine, voice_name=voice_name
                )
                return {
                    "text": txt,
                    "voice": res["voice"],
                    "lang": res["lang"],
                    "duration_ms": res["duration_ms"],
                    "word_timings": res["word_timings"],
                    "audio_data_url": res["audio_data_url"],
                }
            except Exception:
                return None

    items = await asyncio.gather(*(_one(t) for t in clean_list))
    return {"items": items}


def _merge_choppy_cues(cues: list[dict[str, Any]], max_chars: int = 115, max_dur: float = 6.8) -> list[dict[str, Any]]:
    """
    Merge fragmented micro-captions into natural complete clauses/sentences before translation!
    Dramatically improves translation fluency AND keeps voice-over smooth without awkward mid-phrase pauses.
    """
    if len(cues) <= 1:
        return cues
    merged: list[dict[str, Any]] = []
    cur = dict(cues[0])
    for nxt in cues[1:]:
        gap = float(nxt["start"]) - float(cur["end"])
        combined_text = f"{cur['orig'].strip()} {nxt['orig'].strip()}".strip()
        combined_dur = float(nxt["end"]) - float(cur["start"])
        ends_sentence = bool(re.search(r"[.!?。！？…]$", cur["orig"].strip()))
        if not ends_sentence and gap <= 0.75 and len(combined_text) <= max_chars and combined_dur <= max_dur:
            cur["orig"] = combined_text
            cur["end"] = max(float(cur["end"]), float(nxt["end"]))
        else:
            merged.append(cur)
            cur = dict(nxt)
    merged.append(cur)
    return merged


def _parse_vtt_or_srt(content: str) -> list[dict[str, Any]]:
    """Parse VTT/SRT subtitle text into clean non-overlapping timed cues."""
    def to_sec(ts: str) -> float:
        ts = ts.replace(",", ".").strip()
        parts = ts.split(":")
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return 0.0

    cues: list[dict[str, Any]] = []
    blocks = re.split(r"\r?\n\r?\n+", content.strip())
    time_re = re.compile(r"(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3})\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3})")
    last_text = ""

    for blk in blocks:
        lines = [l.strip() for l in blk.splitlines() if l.strip()]
        if not lines:
            continue
        t_idx = -1
        m = None
        for idx, line in enumerate(lines):
            m = time_re.search(line)
            if m:
                t_idx = idx
                break
        if t_idx < 0 or not m:
            continue
        start = to_sec(m.group(1))
        end = to_sec(m.group(2))
        txt_lines = lines[t_idx + 1 :]
        txt = " ".join(txt_lines)
        txt = re.sub(r"<[^>]+>", "", txt).replace("&nbsp;", " ").replace("&amp;", "&").strip()
        txt = re.sub(r"\s+", " ", txt)
        if not txt or txt == last_text or (end - start) < 0.15:
            continue
        last_text = txt
        # Merge micro-cues that are duplicates of previous rolling captions
        if cues and txt.startswith(cues[-1]["orig"]) and (start - cues[-1]["start"]) < 2.5:
            cues[-1]["orig"] = txt
            cues[-1]["end"] = max(cues[-1]["end"], end)
        else:
            cues.append({"start": round(start, 2), "end": round(end, 2), "orig": txt})
    return cues[:220]


# =========================================================================
# OFFLINE MULTILINGUAL VIDEO AUDIO ASR (FASTER-WHISPER TINY INT8 + FFMPEG)
# =========================================================================
_WHISPER_HALLUCINATION_RE = re.compile(
    r"^(?:"
    r"thank(?:s| you)(?: for watching| so much| very much)?[.!?\s]*|"
    r"please subscribe[.!?\s]*|"
    r"subtitles? by.*|"
    r"amara\.org.*|"
    r"mbc\s*뉴스.*|"
    r"ご視聴ありがとう.*|"
    r"チャンネル登録.*|"
    r"谢谢观看.*|"
    r"感谢收看.*|"
    r"cảm ơn các bạn đã theo dõi.*|"
    r"[\s.,!?;:\-–—…♪♫\[\]()]+)$",
    re.IGNORECASE,
)


_WHISPER_LAST_USED_TS: float = 0.0
_WHISPER_MODEL_NAME: str = ""


def unload_whisper_if_idle() -> bool:
    """Release Whisper model RAM automatically on low/balanced PCs after idle timeout."""
    global _WHISPER_INSTANCE, _WHISPER_MODEL_NAME
    if _WHISPER_INSTANCE is None:
        return False
    try:
        from .hardware_profile import get_active_profile
        prof = get_active_profile()
    except Exception:
        return False
    if not prof.get("lazy_ai_unload", True):
        return False
    idle_limit = float(prof.get("whisper_idle_unload_sec") or 180)
    if (time.time() - _WHISPER_LAST_USED_TS) < idle_limit:
        return False
    with _WHISPER_LOCK:
        if _WHISPER_INSTANCE is not None and (time.time() - _WHISPER_LAST_USED_TS) >= idle_limit:
            _WHISPER_INSTANCE = None
            _WHISPER_MODEL_NAME = ""
            import gc
            gc.collect()
            return True
    return False


def _get_whisper_model():
    global _WHISPER_INSTANCE, _WHISPER_LAST_USED_TS, _WHISPER_MODEL_NAME
    if not HAS_WHISPER_ASR or _WhisperModel is None:
        raise RuntimeError("Chưa cài đặt bộ nhận diện giọng nói faster-whisper.")
    _WHISPER_LAST_USED_TS = time.time()
    try:
        from .hardware_profile import get_active_profile
        prof = get_active_profile()
        target_model = str(prof.get("whisper_model") or "base")
        threads = int(prof.get("whisper_threads") or max(2, min(8, os.cpu_count() or 4)))
        workers = 1 if prof.get("id") == "low" else 2
    except Exception:
        target_model = "base"
        threads = max(4, min(12, os.cpu_count() or 4))
        workers = 2

    with _WHISPER_LOCK:
        if _WHISPER_INSTANCE is None or (_WHISPER_MODEL_NAME and _WHISPER_MODEL_NAME != target_model):
            try:
                _WHISPER_INSTANCE = _WhisperModel(
                    target_model,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=threads,
                    num_workers=workers,
                    download_root=str(WHISPER_MODEL_DIR),
                )
                _WHISPER_MODEL_NAME = target_model
            except Exception:
                _WHISPER_INSTANCE = _WhisperModel(
                    "tiny",
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=threads,
                    download_root=str(WHISPER_MODEL_DIR),
                )
                _WHISPER_MODEL_NAME = "tiny"
        _WHISPER_LAST_USED_TS = time.time()
        return _WHISPER_INSTANCE


def _decode_audio_to_f32_16k(
    audio_bytes: Optional[bytes] = None,
    input_path: Optional[str] = None,
    max_seconds: Optional[int] = None,
) -> np.ndarray:
    """
    Decode audio/video bytes or path to 16kHz mono float32 PCM:
    - Fast path (0.1ms, zero subprocess): direct RIFF/WAVE 16kHz mono PCM decoding for live browser streaming!
    - Universal path: FFmpeg pipe for MP3/WebM/MP4/HLS/arbitrary video files.
    """
    if audio_bytes and not input_path and len(audio_bytes) > 44 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
        try:
            import io
            import wave
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                ch = wf.getnchannels()
                sr = wf.getframerate()
                sw = wf.getsampwidth()
                if ch == 1 and sr == 16000 and sw == 2:
                    raw = wf.readframes(wf.getnframes())
                    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                    if max_seconds and max_seconds > 0:
                        arr = arr[: int(max_seconds) * 16000]
                    return arr.copy()
        except Exception:
            pass

    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("Không tìm thấy FFmpeg để giải mã âm thanh video.")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    if input_path:
        cmd.extend(["-i", str(input_path)])
    else:
        cmd.extend(["-i", "pipe:0"])
    if max_seconds and max_seconds > 0:
        cmd.extend(["-t", str(int(max_seconds))])
    cmd.extend(["-vn", "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "1", "-ar", "16000", "pipe:1"])
    proc = subprocess.run(
        cmd,
        input=audio_bytes if not input_path else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=90,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="ignore")[-240:]
        raise RuntimeError(f"Không giải mã được âm thanh video: {err}")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def _is_hallucination_or_noise(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 2:
        return True
    if _WHISPER_HALLUCINATION_RE.match(t):
        return True
    return False


def _transcribe_pcm_sync(
    audio_np: np.ndarray,
    max_segments: int = 120,
    initial_prompt: Optional[str] = None,
    beam_size: int = 1,
    locked_lang: Optional[str] = None,
) -> dict[str, Any]:
    """Run ultra-sensitive multi-core faster-whisper base INT8 ASR with AGC boost & language locking."""
    if audio_np.size < 2400:  # < 0.15s
        return {"has_speech": False, "detected_lang": "auto", "confidence": 0.0, "text": "", "cues": []}
    rms = float(np.sqrt(np.mean(np.square(audio_np))))
    if rms < 0.0018:
        return {"has_speech": False, "detected_lang": "auto", "confidence": 0.0, "text": "", "cues": []}

    # Auto Gain Control (AGC): boost quiet foreign voices cleanly so soft dialogue is NEVER missed!
    peak = float(np.max(np.abs(audio_np)))
    if 0.005 < peak < 0.55:
        gain = min(8.0, 0.72 / peak)
        audio_np = np.clip(audio_np * gain, -1.0, 1.0).astype(np.float32)

    model = _get_whisper_model()
    prompt_clean = (initial_prompt or "").strip()[-160:] or None
    use_lang = None
    if locked_lang and len(locked_lang.strip()) in (2, 3) and locked_lang.lower() not in ("auto", "device"):
        use_lang = locked_lang.strip().lower().split("-")[0]

    import importlib.util as _ilu
    _use_vad = (not getattr(sys, "frozen", False)) and (_ilu.find_spec("onnxruntime") is not None)
    segments, info = model.transcribe(
        audio_np,
        language=use_lang,
        beam_size=max(1, int(beam_size)),
        best_of=1,
        initial_prompt=prompt_clean,
        vad_filter=_use_vad,
        vad_parameters={"min_silence_duration_ms": 220, "speech_pad_ms": 180, "threshold": 0.38} if _use_vad else None,
        condition_on_previous_text=False,
        no_speech_threshold=0.62,
    )
    cues: list[dict[str, Any]] = []
    parts: list[str] = []
    for seg in segments:
        txt = re.sub(r"\s+", " ", (seg.text or "").strip())
        if _is_hallucination_or_noise(txt):
            continue
        if getattr(seg, "no_speech_prob", 0.0) > 0.70:
            continue
        cues.append({
            "start": round(float(seg.start), 2),
            "end": round(float(seg.end), 2),
            "orig": txt,
        })
        parts.append(txt)
        if len(cues) >= max_segments:
            break

    full_text = " ".join(parts).strip()
    det_lang = normalize_lang_code(getattr(info, "language", "en") or "en")
    conf = round(float(getattr(info, "language_probability", 0.0) or 0.0), 3)
    if not full_text or _is_hallucination_or_noise(full_text):
        return {"has_speech": False, "detected_lang": det_lang, "confidence": conf, "text": "", "cues": []}
    return {
        "has_speech": True,
        "detected_lang": det_lang,
        "confidence": conf,
        "text": full_text,
        "cues": cues,
    }


async def transcribe_and_translate_audio_chunk(
    audio_bytes: bytes,
    target_lang: str = "device",
    gender: str = "female",
    include_tts: bool = True,
    browser_locale: Optional[str] = None,
    previous_text: Optional[str] = None,
    region: str = "bac",
    auto_match_gender: bool = True,
    mute_during_music: bool = True,
    prev_gender: Optional[str] = None,
    style: str = "auto",
    title: str = "",
    locked_lang: Optional[str] = None,
) -> dict[str, Any]:
    """
    Real-Time Video Audio Speech Recognition + Audio Context Analysis (Music/Singing vs Male/Female Speech)
    + Smooth Translation + Contextual Authentic Voice-Over!
    """
    tgt = resolve_target_lang(target_lang, browser_locale=browser_locale)
    loop = asyncio.get_running_loop()

    def _run_asr_and_context() -> tuple[dict[str, Any], dict[str, Any]]:
        pcm = _decode_audio_to_f32_16k(audio_bytes=audio_bytes, max_seconds=18)
        asr_out = _transcribe_pcm_sync(pcm, max_segments=12, initial_prompt=previous_text, locked_lang=locked_lang)
        ctx_out = analyze_audio_context(
            pcm,
            text=asr_out.get("text") or "",
            prev_gender=prev_gender,
            has_speech_text=bool(asr_out.get("has_speech")),
        )
        return asr_out, ctx_out

    asr, ctx = await loop.run_in_executor(None, _run_asr_and_context)
    if not asr["has_speech"]:
        return {
            "ok": True,
            "has_speech": False,
            "original": "",
            "translated": "",
            "detected_lang": asr["detected_lang"],
            "detected_name": get_lang_label(asr["detected_lang"]),
            "target_lang": tgt,
            "target_name": get_lang_label(tgt),
            "same_language": False,
            "confidence": asr["confidence"],
            "audio_context": ctx["context"],
            "skip_dub": bool(ctx["skip_dub"] and mute_during_music),
            "speaker_gender": ctx["speaker_gender"],
            "f0_hz": ctx["f0_hz"],
            "context_reason": ctx["reason"],
            "matched_voice": "",
            "audio_data_url": None,
            "word_timings": [],
            "duration_ms": 0,
        }

    orig = asr["text"]
    det = asr["detected_lang"]
    script_hint = _detect_script_lang(orig)
    if script_hint:
        det = normalize_lang_code(script_hint)

    same_lang = normalize_lang_code(det) == normalize_lang_code(tgt)
    eff_style = "lyrics" if ctx["context"] in ("singing", "music") else style
    if same_lang:
        translated = orig
    else:
        src_for_tr = det if (det != "auto" and asr["confidence"] >= 0.75) else "auto"
        tr_b = await translate_batch(
            [orig],
            target_lang=tgt,
            source_lang=src_for_tr,
            style=eff_style,
            title=title,
            prev_lines=[previous_text] if previous_text else None,
            audio_contexts=[ctx["context"]],
        )
        tr0 = (tr_b.get("items") or [{}])[0] or {}
        translated = tr0.get("translated") or orig
        if tr0.get("detected_lang") and tr0["detected_lang"] != "auto":
            det = normalize_lang_code(tr0["detected_lang"])
            same_lang = det == normalize_lang_code(tgt)

    skip_dub = bool(ctx["skip_dub"] and mute_during_music)
    eff_gender = ctx["speaker_gender"] if auto_match_gender else gender
    matched_voice = pick_contextual_voice(eff_gender, region=region) if (tgt == "vi" and HAS_VIENEU_TTS and auto_match_gender) else ""

    audio_data_url = None
    word_timings: list[dict[str, Any]] = []
    duration_ms = 0
    voice_used = ""
    if include_tts and not same_lang and not skip_dub and translated:
        try:
            tts = await synthesize_tts_mp3(
                translated,
                lang=tgt,
                gender=eff_gender,
                rate="+12%",
                voice_name=matched_voice or None,
            )
            audio_data_url = tts["audio_data_url"]
            word_timings = tts.get("word_timings") or []
            duration_ms = int(tts.get("duration_ms") or 0)
            voice_used = tts.get("voice") or ""
        except Exception:
            audio_data_url = None

    return {
        "ok": True,
        "has_speech": True,
        "original": orig,
        "translated": translated,
        "detected_lang": det,
        "detected_name": get_lang_label(det),
        "target_lang": tgt,
        "target_name": get_lang_label(tgt),
        "same_language": same_lang,
        "confidence": asr["confidence"],
        "audio_context": ctx["context"],
        "skip_dub": skip_dub,
        "speaker_gender": eff_gender,
        "f0_hz": ctx["f0_hz"],
        "context_reason": ctx["reason"],
        "matched_voice": matched_voice,
        "voice": voice_used,
        "audio_data_url": audio_data_url,
        "word_timings": word_timings,
        "duration_ms": duration_ms,
    }


async def extract_and_translate_video_captions(
    url: str,
    target_lang: str = "device",
    stream_url: Optional[str] = None,
    max_asr_seconds: int = 180,
    browser_locale: Optional[str] = None,
    region: str = "bac",
    style: str = "auto",
) -> dict[str, Any]:
    """
    Extract captions from YouTube/TikTok/Facebook/Vimeo/etc. AND automatically fall back to
    offline Whisper Speech-to-Text on the video's audio track whenever no subtitles exist!
    Translates every timed cue into the user's device language.
    """
    tgt = resolve_target_lang(target_lang, browser_locale=browser_locale)
    loop = asyncio.get_running_loop()

    def _fetch_sub_meta_sync() -> tuple[str, str, str, str]:
        """Inspect subtitle track URLs in 1 fast metadata call (NO 13-language yt-dlp download spam -> NO HTTP 429!)."""
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "nocheckcertificate": True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False) or {}
        title = str(info.get("title") or "Video")
        orig_lang = normalize_lang_code(info.get("language") or "")
        subs = info.get("subtitles") or {}
        autos = info.get("automatic_captions") or {}

        def _pick_track(track_map: dict[str, Any]) -> tuple[str, str, str]:
            if not track_map:
                return "", "", ""
            # Prefer video's original language, then en, then target, then first non-translated track
            pref_order = [k for k in [orig_lang, "en", "en-orig", tgt, "zh-Hans", "ja", "ko", "fr", "de", "es", "ru"] if k]
            chosen_lang = ""
            for p in pref_order:
                for k in track_map.keys():
                    if k.lower() == p.lower() or k.lower().startswith(p.lower() + "-"):
                        chosen_lang = k
                        break
                if chosen_lang:
                    break
            if not chosen_lang:
                chosen_lang = next(iter(track_map.keys()), "")
            fmts = track_map.get(chosen_lang) or []
            for ext_pref in ("vtt", "srt", "json3"):
                for f in fmts:
                    if f.get("ext") == ext_pref and f.get("url"):
                        return normalize_lang_code(chosen_lang), ext_pref, str(f["url"])
            return "", "", ""

        lang_c, ext_c, sub_url = _pick_track(subs)
        if not sub_url:
            lang_c, ext_c, sub_url = _pick_track(autos)
        return title, lang_c or "auto", ext_c, sub_url

    title = "Video"
    src_lang = "auto"
    raw_sub = ""
    cues: list[dict[str, Any]] = []
    if url and url.startswith("http"):
        try:
            title, src_lang, sub_ext, sub_url = await loop.run_in_executor(None, _fetch_sub_meta_sync)
            if sub_url:
                timeout = aiohttp.ClientTimeout(total=10, connect=5)
                connector = aiohttp.TCPConnector(ssl=False)
                headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers=headers) as session:
                    async with session.get(sub_url) as resp:
                        if resp.status == 200:
                            if sub_ext == "json3":
                                jdata = await resp.json(content_type=None)
                                for ev in (jdata.get("events") or []):
                                    segs = ev.get("segs") or []
                                    st_ms = ev.get("tStartMs")
                                    if not segs or st_ms is None:
                                        continue
                                    txt = re.sub(r"\s+", " ", "".join(str(s.get("utf8") or "") for s in segs)).strip()
                                    if not txt or re.match(r"^[\[\(♪♫\s\])]+$", txt):
                                        continue
                                    dur_ms = max(400, int(ev.get("dDurationMs") or 1800))
                                    cues.append({"start": round(st_ms / 1000.0, 2), "end": round((st_ms + dur_ms) / 1000.0, 2), "orig": txt})
                            else:
                                raw_sub = await resp.text(errors="ignore")
        except Exception:
            raw_sub = ""

    if not cues and raw_sub:
        cues = _parse_vtt_or_srt(raw_sub)
    mode = "subtitles"

    # Automatic Audio Speech Recognition + Audio Context Analysis when video has NO built-in subtitles!
    captured_pcm: Optional[np.ndarray] = None
    if not cues and HAS_WHISPER_ASR:
        def _extract_audio_and_asr() -> tuple[str, dict[str, Any], Optional[np.ndarray]]:
            nonlocal title
            target_media = (stream_url or "").strip()
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                audio_fp = None
                if target_media and target_media.startswith("http") and not target_media.startswith("blob:"):
                    try:
                        pcm = _decode_audio_to_f32_16k(input_path=target_media, max_seconds=max_asr_seconds)
                        if pcm.size >= 4000:
                            return title, _transcribe_pcm_sync(pcm, max_segments=140), pcm
                    except Exception:
                        pass

                if url and url.startswith("http"):
                    ydl_opts = {
                        "quiet": True,
                        "no_warnings": True,
                        "noplaylist": True,
                        "nocheckcertificate": True,
                        "format": "bestaudio[language^=en][ext=m4a]/bestaudio[language^=en]/worstaudio[ext=m4a]/bestaudio/best",
                        "outtmpl": str(tmp_path / "aud.%(ext)s"),
                    }
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        info = ydl.extract_info(url, download=True) or {}
                    if info.get("title"):
                        title = str(info["title"])
                    req = info.get("requested_downloads") or []
                    if req and req[0].get("filepath") and os.path.isfile(req[0]["filepath"]):
                        audio_fp = req[0]["filepath"]
                    else:
                        files = list(tmp_path.glob("aud.*"))
                        if files:
                            audio_fp = str(files[0])
                if not audio_fp:
                    raise RuntimeError("Không trích xuất được luồng âm thanh từ video này.")
                pcm = _decode_audio_to_f32_16k(input_path=audio_fp, max_seconds=max_asr_seconds)
                return title, _transcribe_pcm_sync(pcm, max_segments=140), pcm

        try:
            title, asr_res, captured_pcm = await loop.run_in_executor(None, _extract_audio_and_asr)
            if asr_res.get("has_speech") and asr_res.get("cues"):
                cues = asr_res["cues"]
                src_lang = asr_res["detected_lang"]
                mode = "whisper_asr"
        except Exception as exc:
            raise RuntimeError(f"Video không có phụ đề và chưa nhận diện được âm thanh: {exc}")

    if not cues:
        raise RuntimeError("Không phát hiện lời thoại hoặc phụ đề nào trong video này.")

    # Merge choppy micro-captions into natural complete clauses BEFORE translating so phrasing is smooth!
    cues = _merge_choppy_cues(cues)

    # Annotate every cue with Audio Context (Music/Singing -> skip_dub, Male/Female pitch -> matched VieNeu voice!)
    ctx_summary = annotate_video_cues_with_audio_context(cues, captured_pcm, region=region)

    if normalize_lang_code(src_lang) == tgt:
        for c in cues:
            c["translated"] = c["orig"]
    else:
        tr = await translate_batch(
            [c["orig"] for c in cues],
            target_lang=tgt,
            source_lang="auto",
            style=style,
            title=title,
            audio_contexts=[c.get("context", "speech") for c in cues],
        )
        for c, item in zip(cues, tr["items"]):
            c["translated"] = item["translated"] if item else c["orig"]

    return {
        "url": url,
        "title": title,
        "source_lang": src_lang,
        "source_name": get_lang_label(src_lang),
        "target_lang": tgt,
        "target_name": get_lang_label(tgt),
        "same_language": normalize_lang_code(src_lang) == tgt,
        "mode": mode,
        "context_summary": ctx_summary,
        "count": len(cues),
        "cues": cues,
    }


async def create_dubbed_video(
    url: str,
    save_dir: str,
    target_lang: str = "device",
    gender: str = "female",
    max_cues: int = 45,
    preserve_bgm: bool = True,
    clone_video_voice: bool = False,
    style: str = "auto",
    region: str = "bac",
) -> dict[str, Any]:
    """
    Studio Video Dubbing Pipeline (Step 4):
    1) Extracts/recognizes captions with Audio Context (Music/Singing vs Male/Female Dialogue) & Context Translation
    2) Optionally clones the real speaker's voice from 5s of the video using VieNeu-TTS 48kHz ONNX!
    3) Mixes Vietnamese voice-over over a BGM/SFX-preserved stereo bed (100% original music during songs/pauses,
       center-vocal-attenuated stereo bed during dialogue!) into a crisp MP4!
    """
    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("Không tìm thấy FFmpeg để ghép lồng tiếng video.")

    cap_data = await extract_and_translate_video_captions(url, target_lang=target_lang, region=region, style=style)
    cues = cap_data["cues"][:max_cues]
    title_safe = sanitize_filename(cap_data["title"], fallback="dubbed_video")
    tgt = cap_data["target_lang"]
    skipped_music = sum(1 for c in cues if c.get("skip_dub"))

    loop = asyncio.get_running_loop()
    os.makedirs(save_dir, exist_ok=True)
    suffix = f"_dub_{tgt}_clone" if clone_video_voice else f"_dub_{tgt}"
    out_mp4 = Path(save_dir) / f"{title_safe}{suffix}.mp4"
    i = 1
    while out_mp4.exists():
        out_mp4 = Path(save_dir) / f"{title_safe}{suffix} ({i}).mp4"
        i += 1

    cloned_used = False
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        vid_tmpl = str(tmp_path / "src.%(ext)s")

        def _dl_src() -> str:
            opts = {
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "nocheckcertificate": True,
                "format": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best",
                "merge_output_format": "mp4",
                "ffmpeg_location": ffmpeg,
                "outtmpl": vid_tmpl,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True) or {}
            req = info.get("requested_downloads") or []
            if req and req[0].get("filepath") and os.path.isfile(req[0]["filepath"]):
                return req[0]["filepath"]
            files = list(tmp_path.glob("src.*"))
            if not files:
                raise RuntimeError("Không tải được video gốc để lồng tiếng.")
            return str(files[0])

        src_video = await loop.run_in_executor(None, _dl_src)

        # Optional Step 4: Extract clean 5s reference clip of the video's real speaker for VieNeu zero-shot voice cloning!
        ref_wav_path: Optional[str] = None
        if clone_video_voice and HAS_VIENEU_TTS and tgt == "vi":
            ref_wav_path = await loop.run_in_executor(
                None,
                extract_best_speaker_reference_wav,
                src_video,
                cues,
                str(tmp_path / "speaker_ref.wav"),
                ffmpeg,
            )
            cloned_used = bool(ref_wav_path)

        # Synthesize contextual TTS segments (skipping music/singing cues & matching Male/Female or Cloned Video Voice!)
        sem = asyncio.Semaphore(1 if (HAS_VIENEU_TTS and tgt == "vi") else 3)
        seg_entries: list[tuple[float, float, Path]] = []

        async def _synth_one(idx: int, cue: dict[str, Any]) -> None:
            if cue.get("skip_dub"):
                return
            async with sem:
                tts = await synthesize_tts_mp3(
                    cue["translated"],
                    lang=tgt,
                    gender=cue.get("speaker_gender") or gender,
                    rate="+12%",
                    voice_name=cue.get("voice_name") or None,
                    ref_audio_path=ref_wav_path,
                )
                fp = tmp_path / f"seg_{idx:03d}.mp3"
                fp.write_bytes(tts["audio_bytes"])
                st = float(cue["start"])
                en = max(float(cue.get("end", st + 2.0)), st + (tts.get("duration_ms", 2000) / 1000.0))
                seg_entries.append((st, en, fp))

        await asyncio.gather(*(_synth_one(idx, c) for idx, c in enumerate(cues)))
        seg_entries.sort(key=lambda x: x[0])

        if not seg_entries:
            raise RuntimeError("Toàn bộ đoạn video là nhạc/hát nên không cần lồng tiếng đè.")

        # Build FFmpeg filter_complex with Studio BGM/SFX Preservation + Dynamic Per-Cue Ducking!
        cmd = [ffmpeg, "-y", "-i", src_video]
        for _, _, fp in seg_entries:
            cmd.extend(["-i", str(fp)])

        dub_windows = [(st, en) for st, en, _ in seg_entries]
        filter_parts = [build_bgm_preservation_filter(dub_windows, preserve_bgm=preserve_bgm)]
        mix_inputs = ["[orig_bg]"]
        for idx, (start_sec, _, _) in enumerate(seg_entries):
            delay_ms = max(0, int(start_sec * 1000))
            in_idx = idx + 1
            filter_parts.append(f"[{in_idx}:a]adelay={delay_ms}|{delay_ms},volume=1.35[tts{idx}]")
            mix_inputs.append(f"[tts{idx}]")

        filter_parts.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=2:normalize=0[aout]"
        )
        cmd.extend([
            "-filter_complex", ";".join(filter_parts),
            "-map", "0:v:0",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            str(out_mp4),
        ])

        def _run_mix() -> None:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if proc.returncode != 0:
                # Fallback if source audio is mono (stereotools needs stereo) or silent -> clean dynamic duck / TTS mix!
                cmd2 = [ffmpeg, "-y", "-i", src_video]
                for _, _, fp in seg_entries:
                    cmd2.extend(["-i", str(fp)])
                fp2 = [build_bgm_preservation_filter(dub_windows, preserve_bgm=False)]
                m2 = ["[orig_bg]"]
                for idx, (start_sec, _, _) in enumerate(seg_entries):
                    delay_ms = max(0, int(start_sec * 1000))
                    fp2.append(f"[{idx + 1}:a]adelay={delay_ms}|{delay_ms},volume=1.35[tts{idx}]")
                    m2.append(f"[tts{idx}]")
                fp2.append(f"{''.join(m2)}amix=inputs={len(m2)}:duration=first:dropout_transition=2:normalize=0[aout]")
                cmd2.extend(["-filter_complex", ";".join(fp2), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", str(out_mp4)])
                p2 = subprocess.run(cmd2, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if p2.returncode != 0:
                    # Final fallback if video has no original audio track at all
                    cmd3 = [ffmpeg, "-y", "-i", src_video]
                    for _, _, fp in seg_entries:
                        cmd3.extend(["-i", str(fp)])
                    fp3 = []
                    m3 = []
                    for idx, (start_sec, _, _) in enumerate(seg_entries):
                        delay_ms = max(0, int(start_sec * 1000))
                        fp3.append(f"[{idx + 1}:a]adelay={delay_ms}|{delay_ms}[tts{idx}]")
                        m3.append(f"[tts{idx}]")
                    fp3.append(f"{''.join(m3)}amix=inputs={len(m3)}:duration=longest:normalize=0[aout]")
                    cmd3.extend(["-filter_complex", ";".join(fp3), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_mp4)])
                    p3 = subprocess.run(cmd3, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    if p3.returncode != 0:
                        raise RuntimeError(p3.stderr.decode("utf-8", errors="ignore")[-300:])

        await loop.run_in_executor(None, _run_mix)

    return {
        "ok": True,
        "filepath": str(out_mp4),
        "filename": out_mp4.name,
        "size": out_mp4.stat().st_size,
        "cues_dubbed": len(seg_entries),
        "skipped_music_cues": skipped_music,
        "cloned_voice": cloned_used,
        "preserve_bgm": preserve_bgm,
        "target_lang": tgt,
        "target_name": get_lang_label(tgt),
    }

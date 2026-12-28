"""
HyperTranslate Global — 100+ World Languages Translation, Microsoft Neural TTS Voice-Over,
Smart Bilingual Chat Auto-Detection, and Video Subtitle Translation / Auto-Dubbing.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import re
import subprocess
import tempfile
from collections import OrderedDict
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import aiohttp
import edge_tts
import yt_dlp

from .config import DATA_DIR, get_ffmpeg_path, sanitize_filename

TTS_CACHE_DIR = DATA_DIR / "tts_cache"
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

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
    target_lang: str = "vi",
    source_lang: str = "auto",
) -> dict[str, Any]:
    """Translate text across 100+ world languages using a resilient 3-engine cascade (Clients5 -> GTX -> MyMemory)."""
    clean = (text or "").strip()
    tgt = normalize_lang_code(target_lang)
    if tgt == "auto":
        tgt = "vi"
    src = normalize_lang_code(source_lang)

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

    _cache_put(cache_key, (translated, detected))
    return {
        "original": clean,
        "translated": translated,
        "detected_lang": detected,
        "detected_name": get_lang_label(detected),
        "target_lang": tgt,
        "target_name": get_lang_label(tgt),
        "same_language": normalize_lang_code(detected) == tgt,
    }


async def translate_batch(
    texts: list[str],
    target_lang: str = "vi",
    source_lang: str = "auto",
) -> dict[str, Any]:
    """Translate multiple snippets in minimal batched requests (for web pages, comments, video captions)."""
    tgt = normalize_lang_code(target_lang)
    src = normalize_lang_code(source_lang)
    if not texts:
        return {"items": [], "target_lang": tgt}

    results: list[Optional[dict[str, Any]]] = [None] * len(texts)
    pending_indices: list[int] = []

    for i, raw in enumerate(texts):
        clean = (raw or "").strip()
        if not clean:
            results[i] = {"original": "", "translated": "", "detected_lang": tgt}
            continue
        cached = _cache_get((src, tgt, clean))
        if cached:
            results[i] = {"original": clean, "translated": cached[0], "detected_lang": cached[1]}
        else:
            pending_indices.append(i)

    # Group pending texts into ~2800-char batches using a distinct delimiter
    DELIM = "\n⟪HDM_SEP⟫\n"
    batch_groups: list[list[int]] = []
    cur_group: list[int] = []
    cur_len = 0
    for idx in pending_indices:
        tlen = len(texts[idx].strip())
        if cur_group and (cur_len + tlen > 2600 or len(cur_group) >= 18):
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
            res = await translate_text(texts[idx], target_lang=tgt, source_lang=src)
            results[idx] = {"original": res["original"], "translated": res["translated"], "detected_lang": res["detected_lang"]}
            continue

        joined = DELIM.join(texts[i].strip() for i in group)
        res = await translate_text(joined, target_lang=tgt, source_lang=src)
        parts = re.split(r"\s*⟪\s*HDM_SEP\s*⟫\s*", res["translated"])
        if len(parts) == len(group):
            for idx, tr_part in zip(group, parts):
                orig = texts[idx].strip()
                tr_clean = tr_part.strip() or orig
                _cache_put((src, tgt, orig), (tr_clean, res["detected_lang"]))
                results[idx] = {"original": orig, "translated": tr_clean, "detected_lang": res["detected_lang"]}
        else:
            # Safe individual fallback if delimiter got altered
            tasks = [translate_text(texts[i], target_lang=tgt, source_lang=src) for i in group]
            sub_res = await asyncio.gather(*tasks, return_exceptions=True)
            for idx, sr in zip(group, sub_res):
                if isinstance(sr, dict):
                    results[idx] = {"original": sr["original"], "translated": sr["translated"], "detected_lang": sr["detected_lang"]}
                else:
                    orig = texts[idx].strip()
                    results[idx] = {"original": orig, "translated": orig, "detected_lang": tgt}

    return {"items": results, "target_lang": tgt, "target_name": get_lang_label(tgt)}


async def smart_chat_translate(
    my_text: str,
    peer_messages: list[str],
    my_lang: str = "vi",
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
    my_norm = normalize_lang_code(my_lang)
    if my_norm == "auto":
        my_norm = "vi"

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


async def synthesize_tts_mp3(
    text: str,
    lang: str = "vi",
    gender: str = "female",
    rate: str = "+0%",
) -> dict[str, Any]:
    """Generate native MP3 speech via Microsoft Edge Neural TTS with instant Google TTS fallback."""
    clean = (text or "").strip()
    if not clean:
        raise ValueError("Chưa có văn bản để đọc thành tiếng.")
    if len(clean) > 2500:
        clean = clean[:2500]

    norm_lang = normalize_lang_code(lang)
    voice = pick_neural_voice(norm_lang, gender)
    rate_clean = rate if re.match(r"^[+-]\d{1,2}%$", str(rate or "")) else "+0%"
    key_hash = hashlib.sha256(f"{voice}|{rate_clean}|{clean}".encode("utf-8")).hexdigest()[:20]
    cache_fp = TTS_CACHE_DIR / f"tts_{key_hash}.mp3"

    used_voice = voice
    if cache_fp.is_file() and cache_fp.stat().st_size > 200:
        mp3_bytes = cache_fp.read_bytes()
    else:
        mp3_bytes = b""
        # 1. Try Microsoft Edge Neural TTS
        try:
            comm = edge_tts.Communicate(clean, voice=voice, rate=rate_clean)
            buf = bytearray()
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
            mp3_bytes = bytes(buf)
        except Exception:
            mp3_bytes = b""

        # 2. Automatic resilient fallback: Google Translate TTS MP3 (100+ languages, zero clock-skew failures)
        if not mp3_bytes:
            mp3_bytes = await _synthesize_google_tts_mp3(clean, norm_lang)
            used_voice = f"GoogleTTS-{norm_lang}"

        if not mp3_bytes:
            raise RuntimeError(f"Không tạo được âm thanh giọng đọc ({voice}).")
        try:
            cache_fp.write_bytes(mp3_bytes)
            cached_files = sorted(TTS_CACHE_DIR.glob("tts_*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in cached_files[80:]:
                old.unlink(missing_ok=True)
        except Exception:
            pass

    return {
        "voice": used_voice,
        "lang": norm_lang,
        "size": len(mp3_bytes),
        "mime": "audio/mpeg",
        "audio_bytes": mp3_bytes,
        "audio_data_url": f"data:audio/mpeg;base64,{base64.b64encode(mp3_bytes).decode('ascii')}",
    }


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


async def extract_and_translate_video_captions(
    url: str,
    target_lang: str = "vi",
) -> dict[str, Any]:
    """Extract captions/auto-captions from YouTube/TikTok/Vimeo/etc. and translate them to target_lang."""
    tgt = normalize_lang_code(target_lang)
    loop = asyncio.get_running_loop()

    def _fetch_sub_sync() -> tuple[str, str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            outtmpl = str(Path(tmp) / "vid.%(ext)s")
            ydl_opts = {
                "quiet": True,
                "no_warnings": True,
                "skip_download": True,
                "noplaylist": True,
                "writesubtitles": True,
                "writeautomaticsub": True,
                "subtitlesformat": "vtt/srt/best",
                "subtitleslangs": [tgt, "en", "vi", "zh-Hans", "zh", "ja", "ko", "fr", "de", "es", "ru", "th", "id"],
                "outtmpl": outtmpl,
                "nocheckcertificate": True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True) or {}
            title = str(info.get("title") or "Video")
            sub_files = sorted(list(Path(tmp).glob("*.vtt")) + list(Path(tmp).glob("*.srt")))
            if not sub_files:
                raise RuntimeError("Video này không có phụ đề gốc hoặc phụ đề tự động để trích xuất.")
            # Prefer exact target language subtitle if available, else English/first available
            chosen = sub_files[0]
            for sf in sub_files:
                if f".{tgt}." in sf.name.lower():
                    chosen = sf
                    break
            raw_text = chosen.read_text(encoding="utf-8", errors="ignore")
            m_lang = re.search(r"\.([a-zA-Z]{2,3}(?:-[a-zA-Z0-9]+)?)\.(?:vtt|srt)$", chosen.name)
            src_lang = normalize_lang_code(m_lang.group(1)) if m_lang else "auto"
            return title, src_lang, raw_text

    title, src_lang, raw_sub = await loop.run_in_executor(None, _fetch_sub_sync)
    cues = _parse_vtt_or_srt(raw_sub)
    if not cues:
        raise RuntimeError("Không đọc được dòng phụ đề nào từ video này.")

    if src_lang == tgt:
        for c in cues:
            c["translated"] = c["orig"]
    else:
        tr = await translate_batch([c["orig"] for c in cues], target_lang=tgt, source_lang="auto")
        for c, item in zip(cues, tr["items"]):
            c["translated"] = item["translated"] if item else c["orig"]

    return {
        "url": url,
        "title": title,
        "source_lang": src_lang,
        "target_lang": tgt,
        "target_name": get_lang_label(tgt),
        "count": len(cues),
        "cues": cues,
    }


async def create_dubbed_video(
    url: str,
    save_dir: str,
    target_lang: str = "vi",
    gender: str = "female",
    max_cues: int = 45,
) -> dict[str, Any]:
    """
    Download a social/web video, extract & translate its captions to target_lang,
    synthesize Microsoft Neural TTS voice-over, and mix cleanly over ducked original audio into an MP4!
    """
    ffmpeg = get_ffmpeg_path()
    if not ffmpeg:
        raise RuntimeError("Không tìm thấy FFmpeg để ghép lồng tiếng video.")

    cap_data = await extract_and_translate_video_captions(url, target_lang=target_lang)
    cues = cap_data["cues"][:max_cues]
    title_safe = sanitize_filename(cap_data["title"], fallback="dubbed_video")
    tgt = cap_data["target_lang"]

    loop = asyncio.get_running_loop()
    os.makedirs(save_dir, exist_ok=True)
    out_mp4 = Path(save_dir) / f"{title_safe}_dub_{tgt}.mp4"
    i = 1
    while out_mp4.exists():
        out_mp4 = Path(save_dir) / f"{title_safe}_dub_{tgt} ({i}).mp4"
        i += 1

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

        # Synthesize Neural TTS segments concurrently (bounded semaphore=4)
        sem = asyncio.Semaphore(4)
        seg_entries: list[tuple[float, Path]] = []

        async def _synth_one(idx: int, cue: dict[str, Any]) -> None:
            async with sem:
                tts = await synthesize_tts_mp3(cue["translated"], lang=tgt, gender=gender, rate="+10%")
                fp = tmp_path / f"seg_{idx:03d}.mp3"
                fp.write_bytes(tts["audio_bytes"])
                seg_entries.append((float(cue["start"]), fp))

        await asyncio.gather(*(_synth_one(idx, c) for idx, c in enumerate(cues)))
        seg_entries.sort(key=lambda x: x[0])

        # Build FFmpeg filter_complex: duck original audio to 18%, delay each TTS cue to its timestamp, amix!
        cmd = [ffmpeg, "-y", "-i", src_video]
        for _, fp in seg_entries:
            cmd.extend(["-i", str(fp)])

        filter_parts = ["[0:a]volume=0.18[orig_bg]"]
        mix_inputs = ["[orig_bg]"]
        for idx, (start_sec, _) in enumerate(seg_entries):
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
                # Fallback if source video has no audio stream -> map only TTS mix!
                cmd2 = [ffmpeg, "-y", "-i", src_video]
                for _, fp in seg_entries:
                    cmd2.extend(["-i", str(fp)])
                fp2 = []
                m2 = []
                for idx, (start_sec, _) in enumerate(seg_entries):
                    delay_ms = max(0, int(start_sec * 1000))
                    fp2.append(f"[{idx + 1}:a]adelay={delay_ms}|{delay_ms}[tts{idx}]")
                    m2.append(f"[tts{idx}]")
                fp2.append(f"{''.join(m2)}amix=inputs={len(m2)}:duration=longest:normalize=0[aout]")
                cmd2.extend(["-filter_complex", ";".join(fp2), "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_mp4)])
                p2 = subprocess.run(cmd2, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if p2.returncode != 0:
                    raise RuntimeError(p2.stderr.decode("utf-8", errors="ignore")[-300:])

        await loop.run_in_executor(None, _run_mix)

    return {
        "ok": True,
        "filepath": str(out_mp4),
        "filename": out_mp4.name,
        "size": out_mp4.stat().st_size,
        "cues_dubbed": len(seg_entries),
        "target_lang": tgt,
        "target_name": get_lang_label(tgt),
    }

"""
HyperDM Context-Aware Translation & Natural Vietnamese Polisher (Step 3).
Inspired by Huanshere/VideoLingo (Faithfulness-Expressiveness-Elegance) & machinewrapped/llm-subtrans:
1) Auto-detects content style: dialogue (Vlog/Film/Chat), tech (Review/Tutorial), lyrics (Songs), news (Articles).
2) Tier A (Optional Pro LLM): Context-window batch translation via local Ollama, Google Gemini, or any OpenAI-compatible API.
3) Tier B (Always-On Free Zero-Key Engine):
   - Context-window batched translation with terminology protection (never mangles tech/brand terms!)
   - Natural spoken Vietnamese polisher that strips stiff "AI-ese" phrasing & tightens length to match video speech rhythm!
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

import aiohttp

from .config import DATA_DIR

LLM_CFG_FILE = DATA_DIR / "translator_llm.json"

DEFAULT_LLM_CONFIG: dict[str, Any] = {
    "enabled": False,
    "provider": "ollama",  # ollama | gemini | openai_compat
    "api_base": "http://127.0.0.1:11434/v1",
    "api_key": "",
    "model": "qwen2.5:7b",
    "default_style": "auto",
}

STYLE_LABELS: dict[str, str] = {
    "auto": "Tự động theo ngữ cảnh",
    "dialogue": "Hội thoại / Phim / Vlog tự nhiên",
    "tech": "Review / Công nghệ / Hướng dẫn",
    "lyrics": "Lời bài hát / Thơ giàu cảm xúc",
    "news": "Tin tức / Báo chí / Học thuật",
}

# Tech & brand keywords that machine translators often mistranslate awkwardly
_TECH_KEYWORDS_RE = re.compile(
    r"\b(?:windows|macos|linux|android|ios|iphone|ipad|samsung|microsoft|google|apple|nvidia|amd|intel|"
    r"youtube|tiktok|facebook|instagram|github|python|javascript|docker|ai|llm|gpu|cpu|ram|ssd|"
    r"update|channel|canary|beta|dev|settings|theme|dark mode|plugin|extension|feature|features|"
    r"prompt|whisper|onnx|api|sdk|app|software|laptop|smartphone|review|benchmark)\b",
    re.IGNORECASE,
)

_NEWS_KEYWORDS_RE = re.compile(
    r"\b(?:president|government|minister|parliament|economy|inflation|breaking news|according to|"
    r"officials|report|statement|conference|agreement|election|market|billion|million|researchers)\b",
    re.IGNORECASE,
)

# Protected proper tech terms shielded before Google Translate so they stay crisp & authentic
_PROTECT_TERMS_RE = re.compile(
    r"\b("
    r"Windows\s*(?:11|10|K2|12)?|"
    r"macOS|iOS|Android|iPhone|iPad|MacBook|Surface|"
    r"Microsoft|Google|Apple|OpenAI|NVIDIA|GitHub|YouTube|TikTok|Facebook|Instagram|Discord|Telegram|Zalo|"
    r"ChatGPT|Gemini|Claude|DeepSeek|Copilot|Whisper|Ollama|"
    r"Canary\s+Channel|Dev\s+Channel|Beta\s+Channel|Insider\s+Preview|"
    r"Dark\s+Mode|Light\s+Mode|Start\s+Menu|Taskbar|File\s+Explorer|Control\s+Panel|"
    r"UI|UX|API|SDK|GPU|CPU|RAM|SSD|FPS|HDR|4K|8K|AI|LLM|MP4|MP3|WAV|QR"
    r")\b"
)

# Spoken Vietnamese naturalization rules (removes stiff literal "AI-ese" phrasing!)
_VI_COMMON_POLISH: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bnhững đặc điểm đó\b", re.IGNORECASE), "những tính năng đó"),
    (re.compile(r"\bcác đặc điểm mới\b", re.IGNORECASE), "các tính năng mới"),
    (re.compile(r"\bđặc trưng mới\b", re.IGNORECASE), "tính năng mới"),
    (re.compile(r"\btháng Giêng\b"), "tháng 1"),
    (re.compile(r"\btháng Mười Hai\b"), "tháng 12"),
    (re.compile(r"\bxin vui lòng đừng quên\b", re.IGNORECASE), "nhớ đừng quên"),
    (re.compile(r"\bvui lòng đừng quên\b", re.IGNORECASE), "đừng quên"),
    (re.compile(r"\bxin vui lòng nhấn\b", re.IGNORECASE), "hãy bấm"),
    (re.compile(r"\bxin vui lòng\b", re.IGNORECASE), "hãy"),
    (re.compile(r"\bnhấn nút đăng ký\b", re.IGNORECASE), "bấm đăng ký"),
    (re.compile(r"\bkích hoạt chuông thông báo\b", re.IGNORECASE), "bật chuông thông báo"),
    (re.compile(r"\bthử nghiệm trên kênh thử nghiệm\b", re.IGNORECASE), "trải nghiệm trên bản thử nghiệm"),
    (re.compile(r"\bthử nghiệm ([^.,!?]{1,22}) thử nghiệm\b", re.IGNORECASE), r"trải nghiệm \1 thử nghiệm"),
    (re.compile(r"\bchúng ta sẽ đề cập đến mọi thứ\b", re.IGNORECASE), "mình sẽ điểm qua hết mọi thứ"),
    (re.compile(r"\bchúng tôi sẽ đề cập đến\b", re.IGNORECASE), "mình sẽ nói về"),
    (re.compile(r"\btrong video này,?\s*chúng tôi sẽ\b", re.IGNORECASE), "trong video này mình sẽ"),
    (re.compile(r"\btrong video hôm nay,?\s*chúng tôi sẽ\b", re.IGNORECASE), "hôm nay mình sẽ"),
    (re.compile(r"\bvì vậy nếu (?:các )?bạn thích những video như thế này(?: thì)?\b", re.IGNORECASE), "nên nếu bạn thích kiểu video này thì"),
    (re.compile(r"\bnếu bạn thích video này(?:,)?\s*hãy\b", re.IGNORECASE), "nếu thấy video hay thì bạn nhớ"),
    (re.compile(r"\bcảm ơn rất nhiều vì đã xem\b", re.IGNORECASE), "cảm ơn bạn đã xem hết video"),
    (re.compile(r"\bcảm ơn bạn đã xem video này\b", re.IGNORECASE), "cảm ơn bạn đã xem nhé"),
    (re.compile(r"\bmột cách nhanh chóng\b", re.IGNORECASE), "nhanh chóng"),
    (re.compile(r"\bmột cách dễ dàng\b", re.IGNORECASE), "dễ dàng"),
    (re.compile(r"\bmột cách tự nhiên\b", re.IGNORECASE), "tự nhiên"),
    (re.compile(r"\bđiều này có nghĩa là\b", re.IGNORECASE), "nghĩa là"),
    (re.compile(r"\bnhư bạn có thể thấy\b", re.IGNORECASE), "như bạn thấy đấy"),
    (re.compile(r"\btrước hết,?\s*hãy\b", re.IGNORECASE), "đầu tiên, cùng"),
    (re.compile(r"\btrên thực tế,?\s*", re.IGNORECASE), "thực ra "),
]

_VI_DIALOGUE_POLISH: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bXin chào các bạn,?\s*chào mừng đến với\b", re.IGNORECASE), "Chào mọi người, chào mừng tới"),
    (re.compile(r"\bXin chào mọi người,?\s*chào mừng đến với\b", re.IGNORECASE), "Chào mọi người, chào mừng tới"),
    (re.compile(r"\bTôi thực sự thích\b"), "Mình cực kỳ thích"),
    (re.compile(r"\bTôi nghĩ rằng\b"), "Mình nghĩ là"),
    (re.compile(r"\bBạn có biết không\b"), "Bạn biết không"),
    (re.compile(r"\bĐó là một ý tưởng tuyệt vời\b", re.IGNORECASE), "Ý tưởng đó hay quá"),
    (re.compile(r"\bĐiều đó thật tuyệt vời\b", re.IGNORECASE), "Nghe tuyệt thật"),
    (re.compile(r"\bKhông có gì\b"), "Không có chi đâu"),
]

_VI_LYRICS_POLISH: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\bTôi yêu bạn\b", re.IGNORECASE), "Anh yêu em"),
    (re.compile(r"\bTôi nhớ bạn\b", re.IGNORECASE), "Anh nhớ em"),
    (re.compile(r"\bTôi cần bạn\b", re.IGNORECASE), "Anh cần em"),
    (re.compile(r"\bTôi không bao giờ\b"), "Anh chẳng bao giờ"),
    (re.compile(r"\bBạn là tất cả của tôi\b", re.IGNORECASE), "Em là tất cả của anh"),
    (re.compile(r"\bĐừng bao giờ từ bỏ bạn\b", re.IGNORECASE), "Chẳng bao giờ rời xa em"),
]


def load_llm_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_LLM_CONFIG)
    if LLM_CFG_FILE.exists():
        try:
            loaded = json.loads(LLM_CFG_FILE.read_text(encoding="utf-8"))
            cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_llm_config(updates: dict[str, Any]) -> dict[str, Any]:
    cfg = load_llm_config()
    for k in DEFAULT_LLM_CONFIG:
        if k in updates:
            if k == "enabled":
                cfg[k] = bool(updates[k])
            else:
                cfg[k] = str(updates[k] or "").strip()
    if cfg["default_style"] not in STYLE_LABELS:
        cfg["default_style"] = "auto"
    LLM_CFG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def detect_content_style(
    texts: list[str],
    title: str = "",
    audio_contexts: Optional[list[str]] = None,
) -> str:
    """Automatically classify video/text context into lyrics | tech | news | dialogue."""
    if audio_contexts:
        sing_ratio = sum(1 for c in audio_contexts if c in ("singing", "music")) / max(1, len(audio_contexts))
        if sing_ratio >= 0.45:
            return "lyrics"

    sample = f"{title} " + " ".join((t or "") for t in texts[:15])
    if re.search(r"[♪♫♬🎵🎶]|official\s+(?:music\s+)?video|lyrics|\bmv\b", sample, re.IGNORECASE):
        return "lyrics"
    tech_hits = len(_TECH_KEYWORDS_RE.findall(sample))
    news_hits = len(_NEWS_KEYWORDS_RE.findall(sample))
    if tech_hits >= 3 and tech_hits >= news_hits:
        return "tech"
    if news_hits >= 3:
        return "news"
    return "dialogue"


def protect_terminology(text: str) -> tuple[str, dict[str, str]]:
    """Shield tech/brand names with invariant tokens before machine translation."""
    mapping: dict[str, str] = {}
    idx = 0

    def _rep(m: re.Match) -> str:
        nonlocal idx
        val = m.group(0).strip()
        # Keep short standalone common words untouched if lowercase
        if val.lower() in ("ai",) and val != "AI":
            return val
        tok = f"⟪T{idx}⟫"
        mapping[tok] = val
        idx += 1
        return tok

    shielded = _PROTECT_TERMS_RE.sub(_rep, text)
    return shielded, mapping


def restore_terminology(text: str, mapping: dict[str, str]) -> str:
    if not mapping:
        return text
    out = text
    for tok, val in mapping.items():
        # Tolerate minor whitespace inserted around tokens by MT
        num = tok[2:-1]
        out = re.sub(rf"⟪\s*T\s*{re.escape(num)}\s*⟫", val, out)
    return out


def polish_natural_vietnamese(text: str, orig: str = "", style: str = "dialogue") -> str:
    """
    Remove stiff machine-translation ("AI-ese") phrasing and make Vietnamese sound natural & rhythmic
    for spoken dubbing / subtitles according to the detected context style!
    """
    s = re.sub(r"\s+", " ", (text or "").strip())
    if not s:
        return s

    if style != "news":
        for pat, rep in _VI_COMMON_POLISH:
            s = pat.sub(rep, s)

    if style in ("dialogue", "tech"):
        for pat, rep in _VI_DIALOGUE_POLISH:
            s = pat.sub(rep, s)
    elif style == "lyrics":
        for pat, rep in _VI_LYRICS_POLISH:
            s = pat.sub(rep, s)
        # Keep lyric punctuation soft (strip trailing period)
        s = re.sub(r"\.\s*$", "", s)

    # Fix spacing around punctuation & capitalize first character cleanly
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    if s and s[0].islower():
        s = s[0].upper() + s[1:]
    return s


def _build_llm_system_prompt(target_lang: str, target_name: str, style: str, title: str = "") -> str:
    style_guides = {
        "dialogue": (
            "Ngữ cảnh: Hội thoại / Phim / Vlog đời thường. "
            "Dịch tự nhiên như lời nói thật ngoài đời (dùng ngôi xưng hô linh hoạt: mình/bạn, anh/em, cậu/tớ tùy sắc thái), "
            "ngắn gọn đúng nhịp nói video, TUYỆT ĐỐI không dịch máy từng chữ cứng nhắc."
        ),
        "tech": (
            "Ngữ cảnh: Review công nghệ / Hướng dẫn phần mềm. "
            "Dùng văn phong reviewer chuyên nghiệp, gần gũi; GIỮ NGUYÊN thuật ngữ quốc tế phổ biến "
            "(Windows, UI, Settings, Update, Beta, Dark Mode, AI, GPU, Channel...) không dịch gượng ép."
        ),
        "lyrics": (
            "Ngữ cảnh: Lời bài hát / Ca từ. "
            "Dịch mượt mà, giàu cảm xúc, có nhịp điệu ngắn gọn như lời ca tiếng Việt (ưu tiên xưng anh/em hoặc tôi/em), "
            "không dịch thô như văn bản kỹ thuật."
        ),
        "news": (
            "Ngữ cảnh: Tin tức / Báo chí / Tài liệu học thuật. "
            "Dịch chuẩn xác, trang trọng, câu văn mạch lạc như biên tập viên thời sự."
        ),
    }
    guide = style_guides.get(style, style_guides["dialogue"])
    title_line = f"Tiêu đề video/bài viết: {title[:120]}\n" if title else ""
    return (
        f"Bạn là biên dịch viên bản địa xuất sắc dịch phụ đề sang {target_name} ({target_lang}).\n"
        f"{title_line}"
        f"{guide}\n"
        "Quy tắc đầu ra: Trả về ĐÚNG 1 mảng JSON chứa các chuỗi đã dịch theo đúng thứ tự và số lượng đầu vào, "
        "KHÔNG thêm giải thích, KHÔNG markdown code fence."
    )


async def translate_lines_via_llm(
    lines: list[str],
    target_lang: str,
    target_name: str,
    style: str = "dialogue",
    title: str = "",
    prev_lines: Optional[list[str]] = None,
    llm_cfg: Optional[dict[str, Any]] = None,
) -> Optional[list[str]]:
    """
    Context-window batch translation via local Ollama, Google Gemini, or OpenAI-compatible LLM.
    Returns None cleanly on failure so caller seamlessly falls back to Zero-Key contextual translation.
    """
    cfg = llm_cfg or load_llm_config()
    if not cfg.get("enabled") or not lines:
        return None

    provider = (cfg.get("provider") or "ollama").lower()
    api_key = (cfg.get("api_key") or "").strip()
    model = (cfg.get("model") or "").strip()
    api_base = (cfg.get("api_base") or "").strip().rstrip("/")
    if provider != "ollama" and not api_key:
        return None

    sys_prompt = _build_llm_system_prompt(target_lang, target_name, style, title=title)
    ctx_block = ""
    if prev_lines:
        ctx_clean = [p.strip() for p in prev_lines[-2:] if (p or "").strip()]
        if ctx_clean:
            ctx_block = "Câu liền trước (chỉ để hiểu ngữ cảnh, KHÔNG đưa vào kết quả):\n" + "\n".join(ctx_clean) + "\n\n"
    user_prompt = f"{ctx_block}Dịch {len(lines)} câu sau và trả về mảng JSON đúng {len(lines)} phần tử:\n{json.dumps(lines, ensure_ascii=False)}"

    timeout = aiohttp.ClientTimeout(total=18, connect=4)
    connector = aiohttp.TCPConnector(ssl=False)

    try:
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            raw_content = ""
            if provider == "gemini":
                m_name = model or "gemini-2.5-flash"
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={api_key}"
                body = {
                    "systemInstruction": {"parts": [{"text": sys_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {"temperature": 0.25, "responseMimeType": "application/json"},
                }
                async with session.post(url, json=body) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.json(content_type=None)
                    raw_content = str(
                        ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts", [{}])[0].get("text") or ""
                    )
            else:
                base = api_base or ("http://127.0.0.1:11434/v1" if provider == "ollama" else "https://api.openai.com/v1")
                url = f"{base}/chat/completions"
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                body = {
                    "model": model or ("qwen2.5:7b" if provider == "ollama" else "gpt-4o-mini"),
                    "temperature": 0.25,
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                async with session.post(url, json=body, headers=headers) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.json(content_type=None)
                    raw_content = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")

        cleaned = raw_content.strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
        # Extract JSON array even if wrapped in prose
        m_arr = re.search(r"\[.*\]", cleaned, flags=re.DOTALL)
        if m_arr:
            cleaned = m_arr.group(0)
        parsed = json.loads(cleaned)
        if isinstance(parsed, list) and len(parsed) == len(lines):
            return [str(x or "").strip() or orig for x, orig in zip(parsed, lines)]
    except Exception:
        return None
    return None


async def test_llm_connection(llm_cfg: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    cfg = dict(load_llm_config())
    if llm_cfg:
        cfg.update(llm_cfg)
    cfg["enabled"] = True
    sample = ["Hi guys, welcome back! Today we're testing the new Windows 11 Dark Mode update."]
    res = await translate_lines_via_llm(sample, "vi", "Tiếng Việt", style="tech", llm_cfg=cfg)
    if res and res[0]:
        return {"ok": True, "sample_translated": res[0], "provider": cfg.get("provider"), "model": cfg.get("model")}
    return {"ok": False, "error": "Không kết nối được LLM (kiểm tra Ollama đang chạy hoặc API Key / Model hợp lệ)."}

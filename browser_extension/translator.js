/**
 * HyperTranslate Global Auto-Engine (Extension v2.8.0)
 * 1) AUTO-DETECT FOREIGN WEBSITES / NEWS / SOCIAL FEEDS:
 *    - Automatically detects when the page you're browsing is in a foreign language
 *    - Smoothly translates visible paragraphs, headings, captions, lists, tables, SVG text & social posts as you scroll (IntersectionObserver)
 *    - 3 instant display modes: Song ngữ (Bilingual) | Thay thẳng chữ (Replace) | Gốc (Original)
 *    - Built-in "🔊 Đọc cả bài" Article Voice Reader (highlights & reads each translated paragraph aloud!)
 * 2) AUTO-DETECT FOREIGN VIDEOS -> BILINGUAL SUBTITLES + LIVE AI VOICE-OVER DUBBING:
 *    - Automatically hooks <video> `play` events on YouTube, TikTok, Facebook, news players & embedded iframes
 *    - Shows clean bilingual subtitles (Original + Translated) & speaks translated cues aloud while ducking video audio to 20%
 *    - Supports backend timed captions + HTML5 textTracks + live YouTube/VJS/JW caption DOM
 * 3) SMART BILINGUAL AUTO-CHAT TRANSLATOR (Messenger, Zalo, WhatsApp, Telegram, Discord, IG/X)
 */
(() => {
  if (window.__hyperTranslateInjected) return;
  window.__hyperTranslateInjected = true;

  const HOST = location.hostname.toLowerCase().replace(/^www\./, "");
  if (HOST === "127.0.0.1" || HOST === "localhost") return;

  const IS_TOP_FRAME = window === window.top;
  const CHAT_HOSTS = [
    "messenger.com", "facebook.com", "chat.zalo.me", "zalo.me",
    "web.whatsapp.com", "web.telegram.org", "discord.com",
    "instagram.com", "x.com", "twitter.com", "threads.net", "threads.com",
  ];
  const IS_CHAT_SITE = CHAT_HOSTS.some((d) => HOST === d || HOST.endsWith("." + d));

  const QUICK_LANGS = [
    ["auto", "Tự động theo đối phương"],
    ["vi", "Tiếng Việt (VI)"],
    ["en", "English (EN)"],
    ["zh-CN", "中文 简体 (ZH)"],
    ["ja", "日本語 (JA)"],
    ["ko", "한국어 (KO)"],
    ["fr", "Français (FR)"],
    ["de", "Deutsch (DE)"],
    ["es", "Español (ES)"],
    ["ru", "Русский (RU)"],
    ["th", "ไทย (TH)"],
    ["id", "Indonesia (ID)"],
    ["ar", "العربية (AR)"],
    ["hi", "हिन्दी (HI)"],
    ["pt", "Português (PT)"],
    ["it", "Italiano (IT)"],
    ["tr", "Türkçe (TR)"],
  ];

  let cfg = {
    trEnabled: true,
    trMyLang: "device",      // "device" = auto-match OS/browser language of the current device!
    trVoiceGender: "female",
    trAutoPage: true,        // Automatically detect & translate foreign webpages/news/social as you scroll
    trAutoVideo: true,       // Automatically translate subtitles + dub foreign videos when played
    trVideoSpeak: true,      // Voice-over aloud alongside bilingual subtitles
    trDisplayMode: "bilingual", // "bilingual" | "replace" | "original"
    trAutoChat: true,
    trHighlightPopup: true,
    trExcludedHosts: [],
  };

  let deviceLangCode = (() => {
    try {
      const langs = Array.isArray(navigator.languages) && navigator.languages.length ? navigator.languages : [navigator.language || "vi"];
      const nonEn = langs.find((l) => l && !l.toLowerCase().startsWith("en"));
      const raw = (nonEn || langs[0] || "vi").replace("_", "-").toLowerCase();
      if (raw.startsWith("zh-tw") || raw.startsWith("zh-hk")) return "zh-TW";
      if (raw.startsWith("zh")) return "zh-CN";
      return raw.split("-")[0] || "vi";
    } catch {
      return "vi";
    }
  })();
  let deviceLangName = deviceLangCode.toUpperCase();

  function effectiveMyLang() {
    const raw = String(cfg.trMyLang || "device").trim();
    if (!raw || raw.toLowerCase() === "device" || raw.toLowerCase() === "auto") return deviceLangCode;
    return raw;
  }

  let audioPlayer = null;
  let pageDetectedLang = "";
  let pageAutoRunning = false;
  let pageScrollObserver = null;
  let pageMutObserver = null;
  const pendingTransNodes = [];
  let batchFlushTimer = null;

  // Article Read-Aloud Reader state
  let articleReading = false;
  let articleQueue = [];
  let articleIdx = 0;

  // Video Dubbing & Live Audio Recognition state
  let videoDubActive = false;
  let tabAsrActive = false;
  let inPageAsrRunning = false;
  let inPageRecorder = null;
  let inPageSliceTimer = null;
  let videoVoiceOn = true;
  let videoCues = [];
  let videoModeLabel = "";
  let lastSpokenCueIdx = -1;
  let lastSpokenLiveText = "";
  let videoLoopId = null;
  let origVideoVol = 1.0;
  let autoDubTriggeredUrl = "";
  let liveSubHideTimer = null;

  // Smart Chat state
  let activeInputEl = null;
  let detectedPeerLang = "en";
  let detectedPeerLangName = "English";
  let manualPeerOverride = "auto";
  let lastChatDraft = "";
  let lastChatTranslated = "";
  let chatDebounce = null;

  function safeMsg(msg, cb) {
    try {
      if (!chrome?.runtime?.id) return;
      chrome.runtime.sendMessage(msg, (res) => {
        if (chrome.runtime.lastError) {
          if (cb) cb(null);
          return;
        }
        if (cb) cb(res);
      });
    } catch {
      if (cb) cb(null);
    }
  }

  function esc(s) {
    return String(s || "").replace(/[<>&"]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;" }[c]));
  }

  function isHostExcluded() {
    const list = Array.isArray(cfg.trExcludedHosts) ? cfg.trExcludedHosts : [];
    return list.some((d) => {
      const c = String(d || "").toLowerCase().replace(/^www\./, "").trim();
      return c && (HOST === c || HOST.endsWith("." + c));
    });
  }

  function normLang(code) {
    const low = String(code || "").toLowerCase().replace("_", "-").trim();
    if (!low) return "";
    if (low.startsWith("zh-tw") || low.startsWith("zh-hk")) return "zh-TW";
    if (low.startsWith("zh")) return "zh-CN";
    return low.split("-")[0];
  }

  function quickScriptDetect(text) {
    if (!text) return "";
    if (/[\u3040-\u309f\u30a0-\u30ff]/.test(text)) return "ja";
    if (/[\uac00-\ud7af]/.test(text)) return "ko";
    if (/[\u4e00-\u9fff]/.test(text)) return "zh-CN";
    if (/[\u0e00-\u0e7f]/.test(text)) return "th";
    if (/[\u0400-\u04ff]/.test(text)) return "ru";
    if (/[\u0600-\u06ff]/.test(text)) return "ar";
    if (/[\u0900-\u097f]/.test(text)) return "hi";
    if (/[ăĂđĐơƠưƯảẢãÃạẠắẮằẰẳẲẵẴặẶấẤầẦẩẨẫẪậẬẻẺẽẼẹẸếẾềỀểỂễỄệỆỉỈĩĨịỊỏỎõÕọỌốỐồỒổỔỗỖộỘớỚờỜởỞỡỠợỢủỦũŨụỤứỨừỪửỬữỮựỰỷỶỹỸỵỴ]/.test(text)) return "vi";
    return "";
  }

  // --- STYLES ---
  function injectStyles() {
    if (document.getElementById("htr-style")) return;
    const st = document.createElement("style");
    st.id = "htr-style";
    st.textContent = `
      #htr-sel-pop {
        position: fixed; z-index: 2147483646; background: #0f172a; color: #f1f5f9;
        border: 1px solid rgba(56,189,248,0.55); border-radius: 10px; padding: 8px 10px;
        box-shadow: 0 12px 30px rgba(0,0,0,0.55); font-family: "Segoe UI", system-ui, sans-serif;
        font-size: 12.5px; max-width: 360px; display: none;
      }
      .htr-pop-row { display: flex; gap: 6px; align-items: center; }
      .htr-btn {
        background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 7px;
        padding: 4px 8px; font-size: 11.5px; font-weight: 600; cursor: pointer; white-space: nowrap;
      }
      .htr-btn:hover { border-color: #38bdf8; color: #38bdf8; }
      .htr-btn.pri { background: linear-gradient(135deg,#0ea5e9,#0284c7); border-color: transparent; color: #fff; }
      .htr-btn.ok { background: linear-gradient(135deg,#10b981,#059669); border-color: transparent; color: #fff; }
      .htr-pop-res { margin-top: 7px; padding-top: 7px; border-top: 1px dashed #334155; line-height: 1.45; color: #e2e8f0; }
      .htr-pop-meta { font-size: 10.5px; color: #38bdf8; margin-bottom: 3px; font-weight: 600; }

      .htr-inline-tr {
        display: block; margin-top: 4px; padding: 4px 9px; border-left: 2.5px solid #0ea5e9;
        background: rgba(14,165,233,0.1); border-radius: 0 6px 6px 0;
        font-size: 0.94em; color: inherit; line-height: 1.45; font-weight: normal;
      }
      .htr-reading-now {
        outline: 2px solid #10b981 !important;
        background: rgba(16,185,129,0.16) !important;
        border-radius: 6px !important;
      }
      .htr-inline-spk {
        display: inline-block; margin-left: 6px; cursor: pointer; opacity: 0.85; font-size: 12px;
        background: none; border: none; color: #38bdf8; padding: 0 3px;
      }
      .htr-inline-spk:hover { opacity: 1; }

      /* Compact Auto-Translate & Article Reader Floating Bar */
      #htr-auto-bar {
        position: fixed; left: 16px; bottom: 16px; z-index: 2147483644;
        display: none; align-items: center; gap: 6px; flex-wrap: wrap;
        background: rgba(15,23,42,0.94); backdrop-filter: blur(8px); color: #f1f5f9;
        border: 1px solid rgba(56,189,248,0.45); border-radius: 12px; padding: 6px 10px;
        font-family: "Segoe UI", system-ui, sans-serif; font-size: 11.5px;
        box-shadow: 0 10px 28px rgba(0,0,0,0.45); max-width: 92vw;
      }
      .htr-ab-badge { font-weight: 700; color: #38bdf8; display: inline-flex; align-items: center; gap: 4px; }

      /* Hide YouTube's native CC box while HyperTranslate bilingual overlay is active so there is no overlap */
      body.htr-hide-native-cc .ytp-caption-window-container { opacity: 0 !important; pointer-events: none !important; }

      /* Live Video Bilingual Subtitle & LingTube-Pro Mixer Controls */
      #htr-vid-sub-bar {
        position: fixed; left: 50%; bottom: 72px; transform: translateX(-50%);
        z-index: 2147483645; max-width: 82vw; text-align: center; pointer-events: auto;
        cursor: grab; user-select: none;
        background: rgba(9,13,22,0.88); backdrop-filter: blur(8px);
        border: 1px solid rgba(56,189,248,0.48); border-radius: 13px; padding: 9px 18px;
        font-family: "Segoe UI", system-ui, sans-serif; display: none;
        box-shadow: 0 10px 30px rgba(0,0,0,0.55);
      }
      #htr-vid-sub-bar:active { cursor: grabbing; }
      .htr-sub-orig { font-size: 13px; color: #cbd5e1; margin-bottom: 4px; line-height: 1.4; }
      .htr-orig-w { cursor: pointer; border-radius: 3px; padding: 0 1.5px; transition: background 0.1s, color 0.1s; color: rgba(203,213,225,0.62); }
      .htr-orig-w:hover { background: rgba(56,189,248,0.28); color: #38bdf8; }
      .htr-orig-done { color: #e2e8f0; }
      .htr-orig-now { color: #0f172a !important; background: #7dd3fc !important; font-weight: 700; }
      .htr-sub-tr { font-size: 18px; font-weight: 700; color: #ffffff; text-shadow: 0 1px 4px rgba(0,0,0,0.85); line-height: 1.45; }
      .htr-sub-lyric { color: #f0abfc !important; font-style: italic !important; }
      .htr-ctx-badge {
        display: inline-block; font-size: 10px; font-weight: 700; padding: 1px 6px; border-radius: 999px;
        margin-right: 5px; vertical-align: middle; background: rgba(56,189,248,0.22); color: #7dd3fc;
      }
      .htr-ctx-badge.lyric { background: rgba(217,70,239,0.25); color: #f5d0fe; }
      .htr-w { display: inline-block; margin: 0 2.5px; transition: color 0.08s ease, transform 0.08s ease, background 0.08s ease; border-radius: 4px; padding: 0 2px; }
      .htr-w-next { color: rgba(226, 232, 240, 0.58); }
      .htr-w-done { color: #f8fafc; }
      .htr-w-now { color: #0b1120; background: linear-gradient(135deg, #38bdf8, #facc15); transform: scale(1.07); text-shadow: none; }

      #htr-vid-dub-wrap {
        position: fixed; right: 18px; bottom: 74px; z-index: 2147483645;
        display: none; align-items: center; gap: 5px;
        background: rgba(15,23,42,0.94); color: #f1f5f9; border: 1px solid rgba(56,189,248,0.5);
        border-radius: 999px; padding: 4px 8px; font-family: "Segoe UI", system-ui, sans-serif;
        font-size: 11.5px; box-shadow: 0 8px 24px rgba(0,0,0,0.45);
      }
      #htr-vid-mixer {
        position: fixed; right: 18px; bottom: 116px; z-index: 2147483646;
        display: none; flex-direction: column; gap: 8px; width: 280px;
        background: rgba(11,17,32,0.96); backdrop-filter: blur(10px); color: #e2e8f0;
        border: 1px solid rgba(56,189,248,0.55); border-radius: 12px; padding: 11px 13px;
        font-family: "Segoe UI", system-ui, sans-serif; font-size: 11.5px;
        box-shadow: 0 14px 36px rgba(0,0,0,0.65);
      }
      .htr-mx-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
      .htr-mx-row input[type="range"] { width: 120px; accent-color: #38bdf8; cursor: pointer; }
      .htr-mx-modes { display: flex; gap: 4px; }
      .htr-mx-modes button { flex: 1; padding: 4px 5px; font-size: 11px; }

      /* Smart Bilingual Chat Bar */
      #htr-chat-bar {
        position: fixed; z-index: 2147483645; display: none;
        background: #0f172a; color: #f1f5f9; border: 1px solid rgba(56,189,248,0.55);
        border-radius: 11px; padding: 8px 10px; width: 420px; max-width: 92vw;
        box-shadow: 0 12px 32px rgba(0,0,0,0.55); font-family: "Segoe UI", system-ui, sans-serif;
        font-size: 12px;
      }
      .htr-chat-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 5px; }
      .htr-chat-peer { font-size: 11px; color: #38bdf8; font-weight: 700; }
      .htr-chat-sel {
        background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px;
        padding: 2px 5px; font-size: 11px; max-width: 155px;
      }
      .htr-chat-preview {
        background: #0b101a; border: 1px solid #263248; border-radius: 7px; padding: 6px 8px;
        font-size: 12.5px; color: #34d399; margin-bottom: 6px; min-height: 22px; line-height: 1.4;
        word-break: break-word;
      }
      .htr-chat-actions { display: flex; gap: 6px; align-items: center; }
    `;
    (document.head || document.documentElement).appendChild(st);
  }

  // --- KARAOKE WORD-BY-WORD SUBTITLE & ZERO-STUTTER NEURAL TTS ENGINE ---
  const ttsPrefetchCache = new Map(); // key -> Promise<{ audio_data_url, word_timings, duration_ms }>
  let karaokeRafId = null;
  let activeKaraokeTimings = [];
  let activeKaraokeText = "";

  function stopKaraokeRaf() {
    if (karaokeRafId) {
      cancelAnimationFrame(karaokeRafId);
      karaokeRafId = null;
    }
  }

  function renderKaraokeWords(translatedText, wordTimings) {
    if (!vidSubBar) return;
    const trEl = vidSubBar.querySelector("#htr-sub-tr");
    if (!trEl) return;
    const clean = String(translatedText || "").trim();
    const timings = Array.isArray(wordTimings) && wordTimings.length ? wordTimings : null;
    if (activeKaraokeText === clean && timings && activeKaraokeTimings.length === timings.length && trEl.querySelector(".htr-w")) {
      return;
    }
    activeKaraokeText = clean;
    activeKaraokeTimings = timings || [];
    if (timings) {
      trEl.innerHTML = timings
        .map((w, i) => `<span class="htr-w htr-w-next" data-wi="${i}">${esc(w.text)}</span>`)
        .join(" ");
    } else {
      const words = clean.split(/\s+/).filter(Boolean);
      trEl.innerHTML = words.map((w, i) => `<span class="htr-w htr-w-done" data-wi="${i}">${esc(w)}</span>`).join(" ");
    }
  }

  function syncOriginalWordsByFraction(frac) {
    if (!vidSubBar) return;
    const origSpans = vidSubBar.querySelectorAll("#htr-sub-orig .htr-orig-w");
    if (!origSpans.length) return;
    const f = Math.max(0, Math.min(1, Number(frac) || 0));
    const activeIdx = Math.min(origSpans.length - 1, Math.floor(f * origSpans.length));
    for (let i = 0; i < origSpans.length; i++) {
      const sp = origSpans[i];
      if (f >= 0.995) {
        sp.className = "htr-orig-w htr-orig-done";
      } else if (i === activeIdx) {
        sp.className = "htr-orig-w htr-orig-now";
      } else if (i < activeIdx) {
        sp.className = "htr-orig-w htr-orig-done";
      } else {
        sp.className = "htr-orig-w";
      }
    }
  }

  function updateKaraokeAtMs(currentMs) {
    if (!vidSubBar || !activeKaraokeTimings.length) return;
    const spans = vidSubBar.querySelectorAll("#htr-sub-tr .htr-w");
    if (!spans.length) return;
    let totalEnd = 1;
    for (let i = 0; i < activeKaraokeTimings.length && i < spans.length; i++) {
      const w = activeKaraokeTimings[i];
      if (w.end_ms > totalEnd) totalEnd = w.end_ms;
      const sp = spans[i];
      if (currentMs >= w.start_ms && currentMs <= w.end_ms + 75) {
        sp.className = "htr-w htr-w-now";
      } else if (currentMs > w.end_ms + 75) {
        sp.className = "htr-w htr-w-done";
      } else {
        sp.className = "htr-w htr-w-next";
      }
    }
    // Sync the Original Foreign Subtitle line word-by-word in lockstep with the dubbed speaker!
    syncOriginalWordsByFraction(currentMs / Math.max(300, totalEnd));
  }

  function fetchTtsCached(text, lang, gender, engine = null, voiceName = null) {
    const clean = (text || "").trim();
    const eng = engine || mixer?.voiceEngine || "auto";
    const vname = voiceName || mixer?.voiceName || "";
    const key = `${eng}|${vname}|${lang}|${gender}|${clean}`;
    if (ttsPrefetchCache.has(key)) return ttsPrefetchCache.get(key);
    const p = new Promise((resolve) => {
      safeMsg({ type: "HYPERTR_TTS", text: clean, lang, gender, engine: eng, voice_name: vname, rate: "+12%" }, (res) => {
        resolve(res?.ok && res.audio_data_url ? res : null);
      });
    });
    ttsPrefetchCache.set(key, p);
    if (ttsPrefetchCache.size > 80) {
      const firstKey = ttsPrefetchCache.keys().next().value;
      ttsPrefetchCache.delete(firstKey);
    }
    return p;
  }

  // Parallel 6-Cue Lookahead Batch Pre-Warmer: synthesizes 6 sentences cleanly so video buffer NEVER stalls!
  function prefetchCueTts(startIdx) {
    const lang = effectiveMyLang();
    const gender = cfg.trVoiceGender;
    const eng = mixer?.voiceEngine || "auto";
    const vname = mixer?.voiceName || "";
    const uncachedTexts = [];
    const resolvers = new Map();

    for (let k = Math.max(0, startIdx + 1); k <= startIdx + 6 && k < videoCues.length; k++) {
      const txt = (videoCues[k]?.translated || "").trim();
      if (!txt) continue;
      const key = `${eng}|${vname}|${lang}|${gender}|${txt}`;
      if (ttsPrefetchCache.has(key)) continue;
      uncachedTexts.push(txt);
      let resFn = null;
      const prom = new Promise((resolve) => { resFn = resolve; });
      ttsPrefetchCache.set(key, prom);
      resolvers.set(txt, resFn);
    }
    if (!uncachedTexts.length) return;

    safeMsg({ type: "HYPERTR_TTS_BATCH", texts: uncachedTexts, lang, gender, engine: eng, voice_name: vname, rate: "+12%" }, (res) => {
      const items = Array.isArray(res?.items) ? res.items : [];
      for (let i = 0; i < uncachedTexts.length; i++) {
        const txt = uncachedTexts[i];
        const it = items[i];
        const fn = resolvers.get(txt);
        if (fn) fn(it && it.audio_data_url ? { ok: true, ...it } : null);
      }
    });
  }

  function speakText(text, lang, onEnd = null, opts = {}) {
    const clean = (text || "").trim();
    if (!clean) {
      if (onEnd) onEnd();
      return;
    }
    stopSpeaking();
    stopKaraokeRaf();

    const useLang = lang || effectiveMyLang();
    const useGender = cfg.trVoiceGender;
    fetchTtsCached(clean, useLang, useGender, opts.engine, opts.voiceName).then((res) => {
      if (res?.audio_data_url) {
        const timings = Array.isArray(res.word_timings) ? res.word_timings : [];
        if (opts.karaoke) renderKaraokeWords(clean, timings);
        audioPlayer = new Audio(res.audio_data_url);
        audioPlayer.preservesPitch = true;
        audioPlayer.volume = typeof opts.volume === "number" ? Math.max(0, Math.min(1, opts.volume)) : 1.0;

        // Keep speed silky-smooth and natural (strictly capped at 1.22x so it NEVER sounds rushed/chipmunk!)
        const baseRate = typeof opts.baseRate === "number" ? opts.baseRate : 1.0;
        const applyNaturalRate = (realDurMs) => {
          let r = baseRate;
          if (opts.targetDurationMs && realDurMs > 0) {
            const ratio = realDurMs / Math.max(1200, opts.targetDurationMs);
            if (ratio > r) r = Math.min(1.22, ratio);
          }
          if (audioPlayer) audioPlayer.playbackRate = Math.max(0.85, Math.min(1.25, r));
        };
        applyNaturalRate(res.duration_ms || 0);
        audioPlayer.onloadedmetadata = () => {
          if (audioPlayer && Number.isFinite(audioPlayer.duration) && audioPlayer.duration > 0) {
            applyNaturalRate(Math.round(audioPlayer.duration * 1000));
          }
        };

        const tickKaraoke = () => {
          if (!audioPlayer || audioPlayer.paused || audioPlayer.ended) return;
          updateKaraokeAtMs(Math.round(audioPlayer.currentTime * 1000));
          karaokeRafId = requestAnimationFrame(tickKaraoke);
        };

        audioPlayer.onplay = () => {
          if (opts.karaoke && timings.length) {
            stopKaraokeRaf();
            karaokeRafId = requestAnimationFrame(tickKaraoke);
          }
        };
        audioPlayer.onended = () => {
          stopKaraokeRaf();
          if (opts.karaoke && timings.length) updateKaraokeAtMs(9999999);
          if (onEnd) onEnd();
        };
        audioPlayer.onerror = () => {
          stopKaraokeRaf();
          fallbackWebSpeech(clean, useLang, onEnd);
        };
        audioPlayer.play().catch(() => fallbackWebSpeech(clean, useLang, onEnd));
      } else {
        fallbackWebSpeech(clean, useLang, onEnd);
      }
    });
  }

  function fallbackWebSpeech(text, lang, onEnd) {
    try {
      window.speechSynthesis?.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = lang || effectiveMyLang() || "vi-VN";
      u.rate = 1.06;
      u.onend = () => { if (onEnd) onEnd(); };
      u.onerror = () => { if (onEnd) onEnd(); };
      window.speechSynthesis?.speak(u);
    } catch {
      if (onEnd) onEnd();
    }
  }

  function stopSpeaking() {
    if (audioPlayer) {
      try { audioPlayer.pause(); audioPlayer.currentTime = 0; } catch {}
      audioPlayer = null;
    }
    try { window.speechSynthesis?.cancel(); } catch {}
  }

  // =========================================================================
  // 1. AUTO-DETECT FOREIGN WEBPAGE / NEWS / EMBEDDED TEXT + ARTICLE VOICE READER
  // =========================================================================
  let autoBar = null;

  function ensureAutoBar() {
    if (!IS_TOP_FRAME) return null;
    if (autoBar) return autoBar;
    autoBar = document.createElement("div");
    autoBar.id = "htr-auto-bar";
    autoBar.innerHTML = `
      <span class="htr-ab-badge" id="htr-ab-lbl">🌐 Tự dịch</span>
      <button class="htr-btn pri" id="htr-ab-read">🔊 Đọc cả bài</button>
      <button class="htr-btn" id="htr-ab-mode" title="Đổi chế độ Song ngữ / Thay chữ / Gốc">Song ngữ</button>
      <button class="htr-btn" id="htr-ab-pause" title="Tắt tự dịch trên trang này">Tắt trang này</button>
      <button class="htr-btn" id="htr-ab-close" title="Ẩn thanh">×</button>
    `;
    autoBar.querySelector("#htr-ab-read").addEventListener("click", toggleArticleReader);
    autoBar.querySelector("#htr-ab-mode").addEventListener("click", cycleDisplayMode);
    autoBar.querySelector("#htr-ab-pause").addEventListener("click", () => {
      const next = Array.from(new Set([...(cfg.trExcludedHosts || []), HOST]));
      chrome.storage.sync.set({ trExcludedHosts: next });
      stopAutoPageTranslation(true);
      autoBar.style.display = "none";
    });
    autoBar.querySelector("#htr-ab-close").addEventListener("click", () => { autoBar.style.display = "none"; });
    document.documentElement.appendChild(autoBar);
    return autoBar;
  }

  function updateAutoBarUI() {
    if (!autoBar) return;
    const modeLabels = { bilingual: "👁️ Song ngữ", replace: "📝 Thay chữ", original: "📄 Gốc" };
    autoBar.querySelector("#htr-ab-mode").textContent = modeLabels[cfg.trDisplayMode] || "👁️ Song ngữ";
    const readBtn = autoBar.querySelector("#htr-ab-read");
    readBtn.textContent = articleReading ? "⏹ Dừng đọc" : "🔊 Đọc cả bài";
    readBtn.className = articleReading ? "htr-btn ok" : "htr-btn pri";
  }

  function cycleDisplayMode() {
    const order = ["bilingual", "replace", "original"];
    const next = order[(order.indexOf(cfg.trDisplayMode) + 1) % order.length];
    cfg.trDisplayMode = next;
    chrome.storage.sync.set({ trDisplayMode: next });
    applyDisplayModeToExisting();
    updateAutoBarUI();
  }

  function applyDisplayModeToExisting() {
    document.querySelectorAll("[data-htr-orig]").forEach((el) => {
      const orig = el.dataset.htrOrig || "";
      const tr = el.dataset.htrTr || "";
      if (!tr) return;
      const existingSpan = el.querySelector(":scope > .htr-inline-tr");
      if (cfg.trDisplayMode === "original") {
        if (el.dataset.htrReplaced === "1") {
          el.textContent = orig;
          delete el.dataset.htrReplaced;
        }
        if (existingSpan) existingSpan.style.display = "none";
      } else if (cfg.trDisplayMode === "replace") {
        if (existingSpan) existingSpan.remove();
        el.dataset.htrReplaced = "1";
        el.textContent = tr;
        const btn = document.createElement("button");
        btn.className = "htr-inline-spk";
        btn.title = "Đọc đoạn này";
        btn.textContent = "🔊";
        btn.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); speakText(tr, effectiveMyLang()); });
        el.appendChild(btn);
      } else {
        // bilingual
        if (el.dataset.htrReplaced === "1") {
          el.textContent = orig;
          delete el.dataset.htrReplaced;
        }
        let sp = el.querySelector(":scope > .htr-inline-tr");
        if (!sp) {
          sp = document.createElement("span");
          sp.className = "htr-inline-tr";
          sp.innerHTML = `${esc(tr)} <button class="htr-inline-spk" title="Đọc đoạn này">🔊</button>`;
          sp.querySelector(".htr-inline-spk").addEventListener("click", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            speakText(tr, effectiveMyLang());
          });
          el.appendChild(sp);
        }
        sp.style.display = "block";
      }
    });
  }

  function stopArticleReader() {
    articleReading = false;
    articleQueue = [];
    articleIdx = 0;
    stopSpeaking();
    document.querySelectorAll(".htr-reading-now").forEach((el) => el.classList.remove("htr-reading-now"));
    updateAutoBarUI();
  }

  function readNextArticleParagraph() {
    if (!articleReading) return;
    document.querySelectorAll(".htr-reading-now").forEach((el) => el.classList.remove("htr-reading-now"));
    if (articleIdx >= articleQueue.length) {
      stopArticleReader();
      return;
    }
    const { el, text } = articleQueue[articleIdx++];
    el.classList.add("htr-reading-now");
    try { el.scrollIntoView({ behavior: "smooth", block: "center" }); } catch {}
    speakText(text, effectiveMyLang(), () => {
      if (articleReading) setTimeout(readNextArticleParagraph, 260);
    });
  }

  function toggleArticleReader() {
    if (articleReading) {
      stopArticleReader();
      return;
    }
    // Collect translated readable blocks on screen (or raw visible article paragraphs if already in myLang!)
    const items = [];
    document.querySelectorAll("[data-htr-tr]").forEach((el) => {
      const tr = (el.dataset.htrTr || "").trim();
      if (tr.length >= 6) items.push({ el, text: tr });
    });
    if (!items.length) {
      document.querySelectorAll("article h1, article h2, article p, main h1, main p, p").forEach((el) => {
        if (items.length >= 40) return;
        const t = (el.innerText || "").trim();
        if (t.length >= 18 && t.length <= 900) items.push({ el, text: t });
      });
    }
    if (!items.length) return;
    articleReading = true;
    articleQueue = items;
    articleIdx = 0;
    updateAutoBarUI();
    readNextArticleParagraph();
  }

  const TRANSLATABLE_SEL = [
    "article h1", "article h2", "article h3", "article p", "article li", "article blockquote", "article figcaption",
    "main h1", "main h2", "main h3", "main p", "main figcaption",
    '[data-ad-preview="message"]', '[data-testid="tweetText"]',
    'yt-formatted-string#content-text', '[data-e2e="browse-video-desc"]', '[data-e2e="comment-level-1"]',
    "h1", "h2", "p", "figcaption", "blockquote", "td", "svg text",
  ].join(",");

  function isGoodTextNode(el) {
    if (!el || el.hasAttribute("data-htr-queued") || el.hasAttribute("data-htr-orig")) return false;
    if (el.closest("#htr-sel-pop, #htr-chat-bar, #htr-auto-bar, #htr-vid-sub-bar, #htr-vid-dub-wrap, nav, footer, code, pre, script, style, [contenteditable='true']")) return false;
    // Avoid parent containers that wrap multiple <p> children
    if (el.tagName !== "TEXT" && el.querySelector("p, article, h1, h2")) return false;
    const txt = (el.innerText || el.textContent || "").trim();
    if (txt.length < 12 || txt.length > 950) return false;
    // Skip pure numbers, timestamps, URLs
    if (/^[\d\s.,:/%+-]+$/.test(txt) || /^https?:\/\//i.test(txt)) return false;
    return true;
  }

  function flushPendingTranslations() {
    batchFlushTimer = null;
    if (!pendingTransNodes.length) return;
    const batch = pendingTransNodes.splice(0, 16);
    const texts = batch.map((b) => b.txt);

    safeMsg({ type: "HYPERTR_BATCH", texts, target_lang: effectiveMyLang() }, (res) => {
      if (!res?.ok || !Array.isArray(res.items)) return;
      res.items.forEach((item, idx) => {
        const b = batch[idx];
        if (!b || !item?.translated) return;
        const det = normLang(item.detected_lang);
        const tgt = normLang(effectiveMyLang());
        if (det === tgt || item.translated.toLowerCase() === b.txt.toLowerCase()) return;

        b.el.dataset.htrOrig = b.txt;
        b.el.dataset.htrTr = item.translated;

        // Special handling for embedded <svg><text> elements
        if (b.el.tagName && b.el.tagName.toLowerCase() === "text") {
          b.el.textContent = item.translated;
          return;
        }
        applyDisplayModeToExisting();
      });
      if (pendingTransNodes.length > 0 && !batchFlushTimer) {
        batchFlushTimer = setTimeout(flushPendingTranslations, 250);
      }
    });
  }

  function queueElementForTranslation(el) {
    if (!isGoodTextNode(el)) return;
    const txt = (el.innerText || el.textContent || "").trim();
    // Skip text already clearly in user's native script (e.g. Vietnamese on mixed pages)
    const quick = quickScriptDetect(txt);
    if (quick && normLang(quick) === normLang(effectiveMyLang())) {
      el.setAttribute("data-htr-queued", "1");
      return;
    }
    el.setAttribute("data-htr-queued", "1");
    pendingTransNodes.push({ el, txt });
    if (!batchFlushTimer) {
      batchFlushTimer = setTimeout(flushPendingTranslations, 180);
    }
  }

  function observeTranslatableElements() {
    if (!pageScrollObserver) {
      pageScrollObserver = new IntersectionObserver(
        (entries) => {
          for (const ent of entries) {
            if (ent.isIntersecting) {
              pageScrollObserver.unobserve(ent.target);
              queueElementForTranslation(ent.target);
            }
          }
        },
        { rootMargin: "240px 0px" }
      );
    }
    document.querySelectorAll(TRANSLATABLE_SEL).forEach((el) => {
      if (!el.hasAttribute("data-htr-obs") && isGoodTextNode(el)) {
        el.setAttribute("data-htr-obs", "1");
        pageScrollObserver.observe(el);
      }
    });
  }

  function startAutoPageTranslation(detectedLangLabel = "") {
    if (pageAutoRunning) return;
    pageAutoRunning = true;
    const bar = ensureAutoBar();
    if (bar) {
      bar.querySelector("#htr-ab-lbl").textContent = detectedLangLabel
        ? `🌐 Tự dịch (${detectedLangLabel} → ${effectiveMyLang().toUpperCase()})`
        : `🌐 Tự dịch → ${effectiveMyLang().toUpperCase()}`;
      bar.style.display = "inline-flex";
      updateAutoBarUI();
    }
    observeTranslatableElements();
    if (!pageMutObserver) {
      pageMutObserver = new MutationObserver(() => {
        if (pageAutoRunning) observeTranslatableElements();
      });
      pageMutObserver.observe(document.body || document.documentElement, { childList: true, subtree: true });
    }
  }

  function stopAutoPageTranslation(restoreOriginal = true) {
    pageAutoRunning = false;
    stopArticleReader();
    if (pageScrollObserver) { pageScrollObserver.disconnect(); pageScrollObserver = null; }
    if (pageMutObserver) { pageMutObserver.disconnect(); pageMutObserver = null; }
    if (restoreOriginal) {
      const prev = cfg.trDisplayMode;
      cfg.trDisplayMode = "original";
      applyDisplayModeToExisting();
      cfg.trDisplayMode = prev;
      document.querySelectorAll(".htr-inline-tr").forEach((el) => el.remove());
      document.querySelectorAll("[data-htr-obs], [data-htr-queued], [data-htr-orig], [data-htr-tr]").forEach((el) => {
        el.removeAttribute("data-htr-obs");
        el.removeAttribute("data-htr-queued");
        el.removeAttribute("data-htr-orig");
        el.removeAttribute("data-htr-tr");
      });
    }
  }

  function autoDetectAndTranslatePage() {
    if (!cfg.trEnabled || !cfg.trAutoPage || isHostExcluded()) return;
    const myNorm = normLang(effectiveMyLang());

    // 1. Sample visible title + main paragraphs
    const sampleParts = [document.title || ""];
    document.querySelectorAll("article h1, article p, main h1, main p, h1, p").forEach((el) => {
      if (sampleParts.length >= 6) return;
      const t = (el.innerText || "").trim();
      if (t.length >= 25 && t.length <= 350) sampleParts.push(t);
    });
    const sample = sampleParts.join(" ").trim().slice(0, 400);
    if (sample.length < 25) return;

    // Fast offline check first
    const htmlLang = normLang(document.documentElement.lang || "");
    const scriptLang = normLang(quickScriptDetect(sample));
    if (scriptLang && scriptLang === myNorm) return; // Already user's native language!
    if (scriptLang && scriptLang !== myNorm) {
      pageDetectedLang = scriptLang;
      startAutoPageTranslation(scriptLang.toUpperCase());
      return;
    }
    if (htmlLang && htmlLang !== myNorm && htmlLang.length === 2) {
      pageDetectedLang = htmlLang;
      startAutoPageTranslation(htmlLang.toUpperCase());
      return;
    }

    // Confirm via fast language probe
    safeMsg({ type: "HYPERTR_TRANSLATE", text: sample.slice(0, 220), target_lang: effectiveMyLang() }, (res) => {
      if (!res?.ok) return;
      const det = normLang(res.detected_lang);
      pageDetectedLang = det;
      if (det && det !== myNorm) {
        startAutoPageTranslation(res.detected_name || det.toUpperCase());
      }
    });
  }

  // =========================================================================
  // 2. HIGHLIGHT-TO-TRANSLATE & READ ALOUD POPUP
  // =========================================================================
  let selPop = null;
  let lastSelText = "";
  let lastSelTranslated = "";
  let lastSelLang = "vi";

  function ensureSelPop() {
    if (selPop) return selPop;
    selPop = document.createElement("div");
    selPop.id = "htr-sel-pop";
    selPop.innerHTML = `
      <div class="htr-pop-row">
        <button class="htr-btn pri" id="htr-sel-go">🌐 Dịch (${esc(effectiveMyLang().toUpperCase())})</button>
        <button class="htr-btn" id="htr-sel-spk">🔊 Đọc</button>
        <button class="htr-btn" id="htr-sel-x">×</button>
      </div>
      <div class="htr-pop-res" id="htr-sel-res" style="display:none"></div>
    `;
    selPop.querySelector("#htr-sel-x").addEventListener("click", () => { selPop.style.display = "none"; stopSpeaking(); });
    selPop.querySelector("#htr-sel-go").addEventListener("click", () => runHighlightTranslate(false));
    selPop.querySelector("#htr-sel-spk").addEventListener("click", () => {
      if (lastSelTranslated) speakText(lastSelTranslated, lastSelLang);
      else runHighlightTranslate(true);
    });
    document.documentElement.appendChild(selPop);
    return selPop;
  }

  function runHighlightTranslate(autoSpeak = false, speakOriginalAccent = false) {
    if (!lastSelText || !selPop) return;
    const origWord = lastSelText;
    const box = selPop.querySelector("#htr-sel-res");
    box.style.display = "block";
    box.innerHTML = `<span style="color:#94a3b8">⏳ Đang dịch &amp; phân tích phát âm...</span>`;
    safeMsg({ type: "HYPERTR_TRANSLATE", text: origWord, target_lang: effectiveMyLang() }, (res) => {
      if (!res?.ok) {
        box.innerHTML = `<span style="color:#f87171">Không dịch được lúc này.</span>`;
        return;
      }
      lastSelTranslated = res.translated;
      lastSelLang = res.target_lang || effectiveMyLang();
      const detLang = normLang(res.detected_lang) || "en";
      box.innerHTML = `
        <div class="htr-pop-meta" style="display:flex;justify-content:space-between;align-items:center;gap:6px">
          <span>${esc(res.detected_name || res.detected_lang)} → ${esc(res.target_name || res.target_lang)}</span>
          <button class="htr-btn" id="htr-sel-orig-spk" style="padding:2px 6px;font-size:10.5px" title="Nghe phát âm bản xứ đúng trọng âm">🔊 Phát âm gốc</button>
        </div>
        <div style="font-size:13.5px;font-weight:700;color:#fff;margin-top:2px">${esc(res.translated)}</div>
        <div style="font-size:11px;color:#94a3b8;margin-top:2px">Từ gốc: <strong style="color:#7dd3fc">${esc(origWord)}</strong></div>
      `;
      box.querySelector("#htr-sel-orig-spk")?.addEventListener("click", (ev) => {
        ev.stopPropagation();
        speakText(origWord, detLang, null, { engine: "edge", baseRate: 0.94 });
      });
      if (speakOriginalAccent) {
        // Pronounce the clicked foreign word in its authentic native accent & stress!
        speakText(origWord, detLang, null, { engine: "edge", baseRate: 0.94 });
      } else if (autoSpeak) {
        speakText(lastSelTranslated, lastSelLang);
      }
    });
  }

  document.addEventListener("mouseup", (e) => {
    if (!cfg.trEnabled || !cfg.trHighlightPopup) return;
    if (e.target?.closest?.("#htr-sel-pop, #htr-chat-bar, #htr-auto-bar")) return;
    setTimeout(() => {
      const sel = window.getSelection();
      const txt = (sel?.toString() || "").trim();
      if (!txt || txt.length < 2 || txt.length > 1800) {
        if (selPop) selPop.style.display = "none";
        return;
      }
      if (document.activeElement?.isContentEditable || ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
      lastSelText = txt;
      lastSelTranslated = "";
      const pop = ensureSelPop();
      pop.querySelector("#htr-sel-go").textContent = `🌐 Dịch (${effectiveMyLang().toUpperCase()})`;
      pop.querySelector("#htr-sel-res").style.display = "none";
      const rect = sel.rangeCount ? sel.getRangeAt(0).getBoundingClientRect() : { left: e.clientX, top: e.clientY };
      pop.style.left = `${Math.max(10, Math.min(window.innerWidth - 370, rect.left))}px`;
      pop.style.top = `${Math.max(10, Math.min(window.innerHeight - 160, rect.top - 46))}px`;
      pop.style.display = "block";
    }, 30);
  });

  // =========================================================================
  // 3. LINGTUBE-PRO VIDEO TRANSLATOR: 0.1s YOUTUBE CAPTIONS, FULLSCREEN,
  //    DRAGGABLE BILINGUAL KARAOKE SUBTITLES & DUAL AUDIO MIXER
  // =========================================================================
  let vidSubBar = null;
  let vidDubWrap = null;
  let vidMixerEl = null;
  let ytCaptionCache = null;   // { videoId, title, tracks } from MAIN-world adblock_main.js
  let ytTimedTextCache = null; // { videoId, lang, events, ts } intercepted directly from YT's own /api/timedtext!
  let boundVideoEl = null;

  // Passive real-time <video> pitch (F0 Hz) tracker for automatic Male/Female speaker voice matching!
  let liveVideoGender = "";
  let pitchAudioCtx = null;
  let pitchTimerId = null;
  let pitchHistory = [];

  function pickLiveRegionalVoice(gender) {
    const g = gender === "male" ? "male" : "female";
    const r = mixer.voiceRegion || "bac";
    const map = {
      bac: { female: "Trúc Ly", male: "Hải Đăng" },
      nam: { female: "Thùy Dung", male: "Adam" },
      trung: { female: "Ngọc Trân", male: "Quang Sơn" },
    };
    return (map[r] || map.bac)[g];
  }

  function stopLiveVideoPitchTracker() {
    if (pitchTimerId) { clearInterval(pitchTimerId); pitchTimerId = null; }
    if (pitchAudioCtx) {
      try { pitchAudioCtx.close(); } catch {}
      pitchAudioCtx = null;
    }
    pitchHistory = [];
    liveVideoGender = "";
  }

  function attachLiveVideoPitchTracker(v) {
    stopLiveVideoPitchTracker();
    if (!v) return;
    try {
      const capFn = v.captureStream || v.mozCaptureStream;
      if (typeof capFn !== "function") return;
      const stream = capFn.call(v);
      const aTracks = stream?.getAudioTracks?.() || [];
      if (!aTracks.length) return;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const src = ctx.createMediaStreamSource(new MediaStream(aTracks));
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 2048;
      src.connect(analyser); // Passive tap only: never routed to destination so video audio is untouched!
      pitchAudioCtx = ctx;

      const buf = new Float32Array(analyser.fftSize);
      pitchTimerId = setInterval(() => {
        if (!videoDubActive || !v || v.paused) return;
        if (ctx.state === "suspended") ctx.resume().catch(() => {});
        analyser.getFloatTimeDomainData(buf);
        let rms = 0;
        for (let i = 0; i < buf.length; i++) rms += buf[i] * buf[i];
        rms = Math.sqrt(rms / buf.length);
        if (rms < 0.015) return; // Silence

        const sr = ctx.sampleRate || 48000;
        const minLag = Math.max(16, Math.floor(sr / 310));
        const maxLag = Math.min(buf.length >> 1, Math.ceil(sr / 85));
        let bestLag = -1;
        let bestCorr = 0;
        for (let lag = minLag; lag <= maxLag; lag += 2) {
          let sum = 0, e1 = 0, e2 = 0;
          const n = buf.length - lag;
          for (let i = 0; i < n; i += 2) {
            const a = buf[i], b = buf[i + lag];
            sum += a * b;
            e1 += a * a;
            e2 += b * b;
          }
          const corr = sum / (Math.sqrt(e1 * e2) + 1e-9);
          if (corr > bestCorr) {
            bestCorr = corr;
            bestLag = lag;
          }
        }
        if (bestLag > 0 && bestCorr >= 0.44) {
          const f0 = sr / bestLag;
          if (f0 >= 85 && f0 <= 310) {
            pitchHistory.push(f0);
            if (pitchHistory.length > 7) pitchHistory.shift();
            if (pitchHistory.length >= 3) {
              const sorted = [...pitchHistory].sort((a, b) => a - b);
              const med = sorted[Math.floor(sorted.length / 2)];
              if (med < 162) liveVideoGender = "male";
              else if (med >= 178) liveVideoGender = "female";
            }
          }
        }
      }, 240);
    } catch {}
  }

  // LingTube-style customizable mixer settings
  const mixer = {
    subMode: "bilingual", // "bilingual" | "translated" | "original"
    voiceEngine: "auto",  // "auto" (VieNeu 48kHz VN) | "edge" (Edge Neural) | "native_fast" (0.5s Google)
    voiceName: "Trúc Ly", // Authentic VieNeu-TTS 48kHz Vietnamese voice preset
    voiceRegion: "bac",   // "bac" | "nam" | "trung" when auto-matching Male/Female speakers
    trStyle: "auto",      // "auto" | "dialogue" | "tech" | "lyrics" | "news"
    muteDuringMusic: true,// Automatically stay silent during singing/music so original song plays untouched!
    autoMatchGender: true,// Automatically match Male vs Female speaker voices from video audio pitch!
    dubVol: 1.0,          // 0.0 .. 1.0
    origDuckVol: 0.18,    // 0.0 .. 1.0 (original video volume while dubbing speaks)
    dubRate: 1.0,         // 0.85 .. 1.25 (natural human cadence!)
    fontSize: 18,         // 14 .. 26 px
    bottomPx: 72,
  };
  const MUSIC_CAPTION_RE = /[♪♫♬🎵🎶]|\[\s*(?:music|singing|song|nhạc|hát|instrumental)\s*\]/i;
  const videoDubQueue = []; // Zero-cutoff seamless queue: lets current sentence finish before chaining next!
  let videoDubSpeaking = false;

  window.addEventListener("message", (ev) => {
    if (ev.source !== window || !ev.data) return;
    if (ev.data.__htrYtCaptions?.tracks?.length) {
      ytCaptionCache = ev.data.__htrYtCaptions;
    }
    if (ev.data.__htrYtTimedText?.events?.length) {
      ytTimedTextCache = ev.data.__htrYtTimedText;
    }
  });

  function mountOverlaysInActiveRoot() {
    const root = document.fullscreenElement || document.webkitFullscreenElement || document.documentElement;
    if (!root) return;
    [vidSubBar, vidDubWrap, vidMixerEl].forEach((el) => {
      if (el && el.parentNode !== root) {
        try { root.appendChild(el); } catch {}
      }
    });
  }
  document.addEventListener("fullscreenchange", mountOverlaysInActiveRoot);
  document.addEventListener("webkitfullscreenchange", mountOverlaysInActiveRoot);

  function applySubtitleVisualPrefs() {
    if (!vidSubBar) return;
    const origEl = vidSubBar.querySelector("#htr-sub-orig");
    const trEl = vidSubBar.querySelector("#htr-sub-tr");
    vidSubBar.style.bottom = `${mixer.bottomPx}px`;
    if (trEl) trEl.style.fontSize = `${mixer.fontSize}px`;
    if (origEl) {
      origEl.style.fontSize = `${Math.max(11, mixer.fontSize - 5)}px`;
      origEl.style.display = mixer.subMode === "translated" ? "none" : "block";
    }
    if (trEl) trEl.style.display = mixer.subMode === "original" ? "none" : "block";
  }

  function renderClickableOrigSubtitle(text) {
    if (!vidSubBar) return;
    const origEl = vidSubBar.querySelector("#htr-sub-orig");
    if (!origEl) return;
    const clean = String(text || "").trim();
    if (!clean) { origEl.textContent = ""; return; }
    origEl.innerHTML = clean
      .split(/(\s+)/)
      .map((tok) => (/^\s+$/.test(tok) ? tok : `<span class="htr-orig-w">${esc(tok)}</span>`))
      .join("");
  }

  function ensureVideoDubUI() {
    if (!vidSubBar) {
      vidSubBar = document.createElement("div");
      vidSubBar.id = "htr-vid-sub-bar";
      vidSubBar.title = "Kéo lên/xuống để chỉnh vị trí phụ đề • Bấm vào từ gốc để tra nghĩa";
      vidSubBar.innerHTML = `<div class="htr-sub-orig" id="htr-sub-orig"></div><div class="htr-sub-tr" id="htr-sub-tr"></div>`;

      // Click-any-word instant dictionary lookup (LingTube feature!)
      vidSubBar.addEventListener("click", (e) => {
        const w = e.target?.closest?.(".htr-orig-w");
        if (!w) return;
        const word = (w.textContent || "").replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "").trim();
        if (!word || word.length < 2) return;
        e.stopPropagation();
        lastSelText = word;
        lastSelTranslated = "";
        const pop = ensureSelPop();
        const rect = w.getBoundingClientRect();
        pop.style.left = `${Math.max(10, Math.min(window.innerWidth - 370, rect.left))}px`;
        pop.style.top = `${Math.max(10, rect.top - 96)}px`;
        pop.style.display = "block";
        runHighlightTranslate(true, true);
      });

      // Vertical drag-to-reposition subtitle bar
      let dragging = false;
      let startY = 0;
      let startBottom = mixer.bottomPx;
      vidSubBar.addEventListener("mousedown", (e) => {
        if (e.target?.closest?.(".htr-orig-w")) return;
        dragging = true;
        startY = e.clientY;
        startBottom = mixer.bottomPx;
        e.preventDefault();
      });
      window.addEventListener("mousemove", (e) => {
        if (!dragging) return;
        const dy = startY - e.clientY;
        mixer.bottomPx = Math.max(16, Math.min(window.innerHeight - 110, startBottom + dy));
        if (vidSubBar) vidSubBar.style.bottom = `${mixer.bottomPx}px`;
      });
      window.addEventListener("mouseup", () => { dragging = false; });
      applySubtitleVisualPrefs();
    }

    if (!vidMixerEl) {
      vidMixerEl = document.createElement("div");
      vidMixerEl.id = "htr-vid-mixer";
      vidMixerEl.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;font-weight:700;color:#38bdf8">
          <span>🎛️ Bộ trộn LingTube Pro</span>
          <button class="htr-btn" id="htr-mx-close" style="padding:1px 6px">×</button>
        </div>
        <div class="htr-mx-modes">
          <button class="htr-btn pri" data-subm="bilingual">Song ngữ</button>
          <button class="htr-btn" data-subm="translated">Chỉ dịch</button>
          <button class="htr-btn" data-subm="original">Chỉ gốc</button>
        </div>
        <div class="htr-mx-modes">
          <button class="htr-btn pri" data-veng="auto" title="Giọng Việt bản xứ 48kHz offline (VieNeu-TTS)">🦜 Việt Thật</button>
          <button class="htr-btn" data-veng="edge" title="Giọng Microsoft Neural đa ngôn ngữ">✨ Neural</button>
          <button class="htr-btn" data-veng="native_fast" title="Giọng phản hồi siêu nhanh 0.5s">⚡ 0.5s</button>
        </div>
        <div class="htr-mx-row">
          <span>🎙️ Giọng Việt:</span>
          <select id="htr-mx-vname" style="flex:1;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:6px;padding:3px 6px;font-size:11px">
            <option value="Trúc Ly" selected>Trúc Ly (Nữ · Bắc · Tự nhiên)</option>
            <option value="Thùy Dung">Thùy Dung (Nữ · Nam · Tin tức)</option>
            <option value="Ngọc Trân">Ngọc Trân (Nữ · Trung · Tự nhiên)</option>
            <option value="Ngọc Huyền">Ngọc Huyền (Nữ · Bắc · Truyền cảm)</option>
            <option value="Mai Anh">Mai Anh (Nữ · Bắc · Tin tức)</option>
            <option value="Mỹ Duyên">Mỹ Duyên (Nữ · Nam · Kể chuyện)</option>
            <option value="Hải Đăng">Hải Đăng (Nam · Bắc · Tự nhiên)</option>
            <option value="Adam">Adam (Nam · Nam · Tự nhiên)</option>
            <option value="Quang Sơn">Quang Sơn (Nam · Trung · Tự nhiên)</option>
            <option value="Thiện Minh">Thiện Minh (Nam · Bắc · Kể chuyện)</option>
          </select>
        </div>
        <div class="htr-mx-row">
          <span>🎭 Phong cách dịch:</span>
          <select id="htr-mx-style" style="flex:1;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:6px;padding:3px 6px;font-size:11px">
            <option value="auto" selected>🧠 Tự động theo ngữ cảnh</option>
            <option value="dialogue">💬 Hội thoại / Phim / Vlog</option>
            <option value="tech">💻 Review / Công nghệ</option>
            <option value="lyrics">🎵 Lời bài hát / Thơ</option>
            <option value="news">📰 Tin tức / Tài liệu</option>
          </select>
        </div>
        <div class="htr-mx-row">
          <span>🗺️ Vùng khớp giọng:</span>
          <select id="htr-mx-region" style="flex:1;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:6px;padding:3px 6px;font-size:11px">
            <option value="bac" selected>Miền Bắc (Trúc Ly / Hải Đăng)</option>
            <option value="nam">Miền Nam (Thùy Dung / Adam)</option>
            <option value="trung">Miền Trung (Ngọc Trân / Quang Sơn)</option>
          </select>
        </div>
        <label style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:11px;color:#cbd5e1">
          <input type="checkbox" id="htr-mx-music" checked />
          <span>🎵 Tự im khi Hát / Nhạc (chỉ hiện lời dịch)</span>
        </label>
        <label style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:11px;color:#cbd5e1">
          <input type="checkbox" id="htr-mx-autogender" checked />
          <span>🎭 Tự khớp giọng Nam/Nữ theo video</span>
        </label>
        <div class="htr-mx-row">
          <span>🔊 Lồng tiếng: <strong id="htr-mx-dv-lbl">100%</strong></span>
          <input type="range" id="htr-mx-dv" min="0" max="100" value="100" />
        </div>
        <div class="htr-mx-row">
          <span>🎬 Tiếng gốc: <strong id="htr-mx-ov-lbl">18%</strong></span>
          <input type="range" id="htr-mx-ov" min="0" max="100" value="18" />
        </div>
        <div class="htr-mx-row">
          <span>⚡ Tốc độ: <strong id="htr-mx-rt-lbl">1.00x</strong></span>
          <input type="range" id="htr-mx-rt" min="85" max="125" value="100" />
        </div>
        <div class="htr-mx-row">
          <span>🔤 Cỡ chữ: <strong id="htr-mx-fs-lbl">18px</strong></span>
          <input type="range" id="htr-mx-fs" min="14" max="26" value="18" />
        </div>
      `;
      vidMixerEl.querySelector("#htr-mx-close").addEventListener("click", () => { vidMixerEl.style.display = "none"; });
      vidMixerEl.querySelectorAll("[data-subm]").forEach((b) => {
        b.addEventListener("click", () => {
          mixer.subMode = b.dataset.subm;
          vidMixerEl.querySelectorAll("[data-subm]").forEach((x) => { x.className = x === b ? "htr-btn pri" : "htr-btn"; });
          applySubtitleVisualPrefs();
        });
      });
      vidMixerEl.querySelectorAll("[data-veng]").forEach((b) => {
        b.addEventListener("click", () => {
          mixer.voiceEngine = b.dataset.veng;
          vidMixerEl.querySelectorAll("[data-veng]").forEach((x) => { x.className = x === b ? "htr-btn pri" : "htr-btn"; });
          prefetchCueTts(Math.max(-1, lastSpokenCueIdx));
        });
      });
      vidMixerEl.querySelector("#htr-mx-vname")?.addEventListener("change", (e) => {
        mixer.voiceName = e.target.value;
        chrome.storage.sync.set({ trVoiceName: mixer.voiceName });
        prefetchCueTts(Math.max(-1, lastSpokenCueIdx));
      });
      const pushCtxOptsToOffscreen = () => {
        if (tabAsrActive) {
          safeMsg({
            type: "HYPERTR_SET_TAB_VOICE",
            region: mixer.voiceRegion,
            style: mixer.trStyle,
            autoMatchGender: mixer.autoMatchGender,
            muteDuringMusic: mixer.muteDuringMusic,
          });
        }
      };
      vidMixerEl.querySelector("#htr-mx-style")?.addEventListener("change", (e) => {
        mixer.trStyle = e.target.value;
        pushCtxOptsToOffscreen();
      });
      vidMixerEl.querySelector("#htr-mx-region")?.addEventListener("change", (e) => {
        mixer.voiceRegion = e.target.value;
        pushCtxOptsToOffscreen();
      });
      vidMixerEl.querySelector("#htr-mx-music")?.addEventListener("change", (e) => {
        mixer.muteDuringMusic = e.target.checked;
        pushCtxOptsToOffscreen();
      });
      vidMixerEl.querySelector("#htr-mx-autogender")?.addEventListener("change", (e) => {
        mixer.autoMatchGender = e.target.checked;
        pushCtxOptsToOffscreen();
      });
      vidMixerEl.querySelector("#htr-mx-dv").addEventListener("input", (e) => {
        mixer.dubVol = Number(e.target.value) / 100;
        vidMixerEl.querySelector("#htr-mx-dv-lbl").textContent = `${e.target.value}%`;
        if (audioPlayer) audioPlayer.volume = mixer.dubVol;
      });
      vidMixerEl.querySelector("#htr-mx-ov").addEventListener("input", (e) => {
        mixer.origDuckVol = Number(e.target.value) / 100;
        vidMixerEl.querySelector("#htr-mx-ov-lbl").textContent = `${e.target.value}%`;
        const v = findMainVideo();
        if (v && audioPlayer && !audioPlayer.paused) v.volume = Math.min(origVideoVol, mixer.origDuckVol);
      });
      vidMixerEl.querySelector("#htr-mx-rt").addEventListener("input", (e) => {
        mixer.dubRate = Number(e.target.value) / 100;
        vidMixerEl.querySelector("#htr-mx-rt-lbl").textContent = `${mixer.dubRate.toFixed(2)}x`;
        if (audioPlayer) audioPlayer.playbackRate = mixer.dubRate;
      });
      vidMixerEl.querySelector("#htr-mx-fs").addEventListener("input", (e) => {
        mixer.fontSize = Number(e.target.value);
        vidMixerEl.querySelector("#htr-mx-fs-lbl").textContent = `${mixer.fontSize}px`;
        applySubtitleVisualPrefs();
      });
    }

    if (!vidDubWrap) {
      vidDubWrap = document.createElement("div");
      vidDubWrap.id = "htr-vid-dub-wrap";
      vidDubWrap.innerHTML = `
        <button class="htr-btn pri" id="htr-vd-toggle">🌐 Dịch &amp; Đọc Video</button>
        <button class="htr-btn" id="htr-vd-voice" title="Bật / Tắt giọng đọc lồng tiếng" style="display:none">🔊 Lồng tiếng</button>
        <button class="htr-btn" id="htr-vd-gear" title="Trộn âm lượng, tốc độ & cỡ chữ phụ đề" style="display:none">⚙️</button>
      `;
      vidDubWrap.querySelector("#htr-vd-toggle").addEventListener("click", () => {
        if (tabAsrActive) {
          safeMsg({ type: "HYPERTR_STOP_TAB_ASR" });
          tabAsrActive = false;
          stopVideoVoiceOver();
        } else {
          toggleVideoVoiceOver(true);
        }
      });
      vidDubWrap.querySelector("#htr-vd-voice").addEventListener("click", () => {
        videoVoiceOn = !videoVoiceOn;
        if (tabAsrActive) {
          safeMsg({ type: "HYPERTR_SET_TAB_VOICE", speak: videoVoiceOn });
        }
        if (!videoVoiceOn) {
          stopSpeaking();
          const v = findMainVideo();
          if (v) v.volume = Math.min(1, origVideoVol || 1);
        }
        updateVideoDubUI();
      });
      vidDubWrap.querySelector("#htr-vd-gear").addEventListener("click", () => {
        if (!vidMixerEl) return;
        vidMixerEl.style.display = vidMixerEl.style.display === "flex" ? "none" : "flex";
      });
    }

    mountOverlaysInActiveRoot();
  }

  function updateVideoDubUI() {
    if (!vidDubWrap) return;
    const tBtn = vidDubWrap.querySelector("#htr-vd-toggle");
    const vBtn = vidDubWrap.querySelector("#htr-vd-voice");
    const gBtn = vidDubWrap.querySelector("#htr-vd-gear");
    const tgtCode = effectiveMyLang().toUpperCase();
    if (tabAsrActive) {
      tBtn.className = "htr-btn ok";
      tBtn.textContent = `⏹ 🎙️ Nghe âm thanh → ${tgtCode}`;
      vBtn.style.display = "inline-block";
      vBtn.textContent = videoVoiceOn ? "🔊 Lồng tiếng: BẬT" : "📝 Chỉ phụ đề";
      if (gBtn) gBtn.style.display = "inline-block";
    } else if (videoDubActive) {
      tBtn.className = "htr-btn ok";
      tBtn.textContent = videoModeLabel
        ? `⏹ ${videoModeLabel} (${tgtCode})`
        : `⏹ Đang dịch → ${tgtCode}`;
      vBtn.style.display = "inline-block";
      vBtn.textContent = videoVoiceOn ? "🔊 Lồng tiếng: BẬT" : "📝 Chỉ phụ đề";
      if (gBtn) gBtn.style.display = "inline-block";
    } else {
      tBtn.className = "htr-btn pri";
      tBtn.textContent = `🎙️ Dịch & Lồng tiếng (${tgtCode})`;
      vBtn.style.display = "none";
      if (gBtn) gBtn.style.display = "none";
      if (vidMixerEl) vidMixerEl.style.display = "none";
    }
  }

  // Tight Video Timeline Sync (Pause / Play / Seek immediately syncs dubbing voice!)
  function bindVideoTimelineSync(v) {
    if (!v || boundVideoEl === v) return;
    boundVideoEl = v;
    v.addEventListener("pause", () => {
      if (audioPlayer && !audioPlayer.paused) {
        try { audioPlayer.pause(); } catch {}
      }
    });
    v.addEventListener("play", () => {
      if (videoDubActive && videoVoiceOn && audioPlayer && audioPlayer.paused && audioPlayer.currentTime > 0 && !audioPlayer.ended) {
        try { audioPlayer.play().catch(() => {}); } catch {}
      }
    });
    v.addEventListener("seeked", () => {
      if (!videoDubActive) return;
      videoDubQueue.length = 0;
      videoDubSpeaking = false;
      stopSpeaking();
      stopKaraokeRaf();
      lastSpokenCueIdx = -1;
      v.volume = Math.min(1, origVideoVol || 1);
      // Immediately pre-warm 6 cues ahead of the new seek timestamp!
      if (videoCues.length) {
        const idx = videoCues.findIndex((c) => c.end >= v.currentTime);
        if (idx >= 0) prefetchCueTts(idx - 1);
      }
    });
  }

  // LingTube Smart Sentence Stitching for YouTube json3 captions (0.1s load!)
  function stitchYouTubeJson3Events(events) {
    const rawCues = [];
    for (const ev of events || []) {
      if (!Array.isArray(ev.segs) || typeof ev.tStartMs !== "number") continue;
      const txt = ev.segs.map((s) => s.utf8 || "").join("").replace(/\s+/g, " ").trim();
      if (!txt || /^[\[\(♪♫\s\])]+$/.test(txt)) continue;
      const start = ev.tStartMs / 1000;
      const end = (ev.tStartMs + Math.max(400, ev.dDurationMs || 1800)) / 1000;
      if (rawCues.length && txt === rawCues[rawCues.length - 1].orig) continue;
      rawCues.push({ start, end, orig: txt });
    }
    if (!rawCues.length) return [];

    // Stitch broken auto-caption micro-lines into smooth complete sentences!
    const stitched = [];
    let cur = { ...rawCues[0] };
    for (let i = 1; i < rawCues.length; i++) {
      const nxt = rawCues[i];
      const gap = nxt.start - cur.end;
      const combined = `${cur.orig} ${nxt.orig}`.trim();
      const dur = nxt.end - cur.start;
      const endsSent = /[.!?。！？…]$/.test(cur.orig);
      if (!endsSent && gap <= 0.72 && combined.length <= 118 && dur <= 6.5) {
        cur.orig = combined;
        cur.end = Math.max(cur.end, nxt.end);
      } else {
        stitched.push({ start: Number(cur.start.toFixed(2)), end: Number(cur.end.toFixed(2)), orig: cur.orig, translated: "" });
        cur = { ...nxt };
      }
    }
    stitched.push({ start: Number(cur.start.toFixed(2)), end: Number(cur.end.toFixed(2)), orig: cur.orig, translated: "" });
    return stitched;
  }

  async function buildTranslatedCuesFromYtEvents(events, srcLangRaw, tgtLang) {
    const stitched = stitchYouTubeJson3Events(events);
    if (!stitched.length) return null;

    const srcNorm = normLang(srcLangRaw);
    const tgtNorm = normLang(tgtLang);
    const sameLanguage = Boolean(srcNorm && tgtNorm && srcNorm === tgtNorm);

    if (sameLanguage) {
      stitched.forEach((c) => { c.translated = c.orig; });
      return { cues: stitched, source_lang: srcNorm, same_language: true, mode: "yt_instant" };
    }

    // Translate the first 18 cues IMMEDIATELY (~0.35s) so dubbing starts instantaneously!
    const translateSlice = (fromIdx, toIdx) =>
      new Promise((resolve) => {
        const slice = stitched.slice(fromIdx, toIdx);
        if (!slice.length) return resolve();
        const prev = stitched.slice(Math.max(0, fromIdx - 2), fromIdx).map((c) => c.orig);
        safeMsg(
          {
            type: "HYPERTR_BATCH",
            texts: slice.map((c) => c.orig),
            target_lang: tgtLang,
            style: mixer.trStyle,
            title: document.title || "",
            prev_lines: prev,
          },
          (res) => {
            if (res?.ok && Array.isArray(res.items)) {
              res.items.forEach((it, idx) => {
                if (it?.translated) slice[idx].translated = it.translated;
                else slice[idx].translated = slice[idx].orig;
              });
            } else {
              slice.forEach((c) => { if (!c.translated) c.translated = c.orig; });
            }
            resolve();
          }
        );
      });

    await translateSlice(0, 18);
    // Stream remaining batches smoothly in background so even 2-hour videos work seamlessly!
    (async () => {
      for (let i = 18; i < stitched.length; i += 20) {
        if (!videoDubActive) break;
        await translateSlice(i, i + 20);
      }
    })();

    return { cues: stitched, source_lang: srcNorm || "auto", same_language: false, mode: "yt_instant" };
  }

  function currentYtVideoId() {
    return (
      new URLSearchParams(location.search).get("v") ||
      (location.pathname.match(/\/shorts\/([a-zA-Z0-9_-]{8,15})/) || [])[1] ||
      ""
    );
  }

  async function tryYouTubeInstantCaptions(tgtLang) {
    if (!HOST.endsWith("youtube.com")) return null;
    const vidNow = currentYtVideoId();
    if (!vidNow) return null;

    // PATH 1 (POT-IMMUNE): Intercept YouTube's OWN authenticated /api/timedtext json3 via MAIN world!
    if (!ytTimedTextCache || ytTimedTextCache.videoId !== vidNow || !ytTimedTextCache.events?.length) {
      window.postMessage({ __htrRequestYtCaptions: true }, "*");
      window.postMessage({ __htrForceLoadYtCaptions: true }, "*");
      for (let wait = 0; wait < 13; wait++) {
        await new Promise((r) => setTimeout(r, 120));
        if (ytTimedTextCache && ytTimedTextCache.videoId === vidNow && ytTimedTextCache.events?.length) break;
      }
    }

    if (ytTimedTextCache && ytTimedTextCache.videoId === vidNow && ytTimedTextCache.events?.length) {
      const built = await buildTranslatedCuesFromYtEvents(ytTimedTextCache.events, ytTimedTextCache.lang, tgtLang);
      if (built) return built;
    }

    // PATH 2: Fallback direct captionTracks baseUrl with strict 2.5s timeout (never hangs!)
    if (!ytCaptionCache || ytCaptionCache.videoId !== vidNow || !ytCaptionCache.tracks?.length) return null;
    const tracks = ytCaptionCache.tracks;
    const human = tracks.filter((t) => t.kind !== "asr");
    const chosen = human[0] || tracks[0];
    if (!chosen?.baseUrl) return null;

    const fetchUrl = chosen.baseUrl.includes("fmt=") ? chosen.baseUrl : `${chosen.baseUrl}&fmt=json3`;
    const ac = new AbortController();
    const to = setTimeout(() => ac.abort(), 2500);
    try {
      const resp = await fetch(fetchUrl, { signal: ac.signal });
      clearTimeout(to);
      if (!resp.ok) return null;
      const rawTxt = await resp.text();
      if (!rawTxt || rawTxt.trim().length < 12) return null;
      const data = JSON.parse(rawTxt);
      return await buildTranslatedCuesFromYtEvents(data?.events, chosen.lang, tgtLang);
    } catch {
      clearTimeout(to);
      return null;
    }
  }

  function stopInPageVideoAsr() {
    inPageAsrRunning = false;
    if (inPageSliceTimer) { clearTimeout(inPageSliceTimer); inPageSliceTimer = null; }
    if (inPageRecorder && inPageRecorder.state !== "inactive") {
      try { inPageRecorder.stop(); } catch {}
    }
    inPageRecorder = null;
  }

  function startInPageVideoAsr(v) {
    if (!v || inPageAsrRunning || tabAsrActive) return false;
    try {
      const capFn = v.captureStream || v.mozCaptureStream;
      if (typeof capFn !== "function") return false;
      const stream = capFn.call(v);
      const audioTracks = stream?.getAudioTracks?.() || [];
      if (!audioTracks.length) return false;
      const audioOnly = new MediaStream(audioTracks);
      inPageAsrRunning = true;
      videoModeLabel = "🎙️ Nghe Video";
      updateVideoDubUI();

      let busy = false;
      const runChunk = () => {
        if (!inPageAsrRunning || !videoDubActive) return;
        const chunks = [];
        let mime = "audio/webm;codecs=opus";
        if (!MediaRecorder.isTypeSupported(mime)) mime = "audio/webm";
        try {
          inPageRecorder = new MediaRecorder(audioOnly, MediaRecorder.isTypeSupported(mime) ? { mimeType: mime } : undefined);
        } catch {
          stopInPageVideoAsr();
          return;
        }
        inPageRecorder.ondataavailable = (ev) => {
          if (ev.data && ev.data.size > 0) chunks.push(ev.data);
        };
        inPageRecorder.onstop = () => {
          if (inPageAsrRunning && videoDubActive) runChunk();
          if (!chunks.length || busy || v.paused) return;
          const blob = new Blob(chunks, { type: mime });
          if (blob.size < 1600) return;
          busy = true;
          const reader = new FileReader();
          reader.onloadend = () => {
            safeMsg(
              {
                type: "HYPERTR_ASR_CHUNK",
                audio_b64: String(reader.result || ""),
                target_lang: effectiveMyLang(),
                gender: cfg.trVoiceGender,
                include_tts: videoVoiceOn,
                browser_locale: navigator.languages ? navigator.languages.join(",") : navigator.language,
              },
              (res) => {
                busy = false;
                if (!videoDubActive || !res?.ok || !res.has_speech) return;
                showLiveSubtitleOverlay(res);
                if (videoVoiceOn && !res.same_language && res.audio_data_url && !v.paused) {
                  v.volume = Math.min(origVideoVol, 0.2);
                  try {
                    stopSpeaking();
                    audioPlayer = new Audio(res.audio_data_url);
                    audioPlayer.onended = () => { if (videoDubActive && v) v.volume = Math.min(1, origVideoVol); };
                    audioPlayer.onerror = () => { if (videoDubActive && v) v.volume = Math.min(1, origVideoVol); };
                    audioPlayer.play().catch(() => {});
                  } catch {}
                }
              }
            );
          };
          reader.readAsDataURL(blob);
        };
        try {
          inPageRecorder.start();
          inPageSliceTimer = setTimeout(() => {
            if (inPageRecorder && inPageRecorder.state === "recording") {
              try { inPageRecorder.stop(); } catch {}
            }
          }, 3800);
        } catch {
          stopInPageVideoAsr();
        }
      };
      runChunk();
      return true;
    } catch {
      return false;
    }
  }

  function showLiveSubtitleOverlay(data) {
    ensureVideoDubUI();
    vidSubBar.style.display = "block";
    applySubtitleVisualPrefs();
    const isLyric = Boolean(data.skip_dub || data.audio_context === "singing" || data.audio_context === "music");
    const trEl = vidSubBar.querySelector("#htr-sub-tr");
    if (trEl) trEl.classList.toggle("htr-sub-lyric", isLyric);

    const badge = isLyric
      ? `<span class="htr-ctx-badge lyric">🎵 Đang hát · Giữ nhạc gốc</span>`
      : data.speaker_gender
      ? `<span class="htr-ctx-badge">${data.speaker_gender === "male" ? "🎙️ Nam" : "🎙️ Nữ"}</span>`
      : "";
    const srcTag = data.detected_lang ? `[${String(data.detected_lang).toUpperCase()} → ${String(data.target_lang || effectiveMyLang()).toUpperCase()}] ` : "";
    vidSubBar.querySelector("#htr-sub-orig").innerHTML = `${badge}${data.same_language ? "" : esc(srcTag + (data.original || ""))}`;
    if (trEl) trEl.textContent = data.translated || data.original || "";
    if (liveSubHideTimer) clearTimeout(liveSubHideTimer);
    liveSubHideTimer = setTimeout(() => {
      if (vidSubBar && !videoCues.length) vidSubBar.style.display = "none";
    }, 6500);
  }

  function findMainVideo() {
    const vids = Array.from(document.querySelectorAll("video")).filter((v) => {
      const r = v.getBoundingClientRect();
      return r.width >= 180 && r.height >= 100;
    });
    vids.sort((a, b) => (!a.paused ? 1 : 0) < (!b.paused ? 1 : 0) ? 1 : -1);
    return vids[0] || null;
  }

  let ytHotUpgradeRunning = false;

  function stopVideoVoiceOver() {
    videoDubActive = false;
    ytHotUpgradeRunning = false;
    videoDubQueue.length = 0;
    videoDubSpeaking = false;
    videoCues = [];
    videoModeLabel = "";
    lastSpokenCueIdx = -1;
    lastSpokenLiveText = "";
    stopInPageVideoAsr();
    stopLiveVideoPitchTracker();
    document.body?.classList.remove("htr-hide-native-cc");
    if (videoLoopId) { clearInterval(videoLoopId); videoLoopId = null; }
    stopSpeaking();
    stopKaraokeRaf();
    const v = findMainVideo();
    if (v) v.volume = Math.min(1, origVideoVol || 1);
    if (vidSubBar && !tabAsrActive) vidSubBar.style.display = "none";
    updateVideoDubUI();
  }

  async function startVideoVoiceOver() {
    ensureVideoDubUI();
    const v = findMainVideo();
    if (!v) return;
    bindVideoTimelineSync(v);
    origVideoVol = v.volume || 1.0;
    videoVoiceOn = cfg.trVideoSpeak !== false;
    videoDubActive = true;
    videoModeLabel = "⚡ Đang nạp phụ đề";
    vidDubWrap.style.display = "inline-flex";
    updateVideoDubUI();

    // Start passive real-time pitch (F0 Hz) tracker immediately so Male/Female speaker matching works even on YouTube!
    attachLiveVideoPitchTracker(v);
    if (HOST.endsWith("youtube.com")) {
      document.body?.classList.add("htr-hide-native-cc");
    }

    const tgt = effectiveMyLang();
    vidSubBar.style.display = "block";
    applySubtitleVisualPrefs();
    vidSubBar.querySelector("#htr-sub-orig").textContent = "⚡ Đang nạp phụ đề & đồng bộ giọng Việt 48kHz...";
    vidSubBar.querySelector("#htr-sub-tr").textContent = `Chuyển sang ${deviceLangName || tgt.toUpperCase()} (LingTube Pro)`;

    // FAST PATH (0.1s–1.5s, POT-IMMUNE): Intercepted YouTube /api/timedtext json3 + Smart Sentence Stitching!
    try {
      const ytFast = await tryYouTubeInstantCaptions(tgt);
      if (videoDubActive && ytFast?.cues?.length) {
        videoCues = ytFast.cues;
        videoModeLabel = `⚡ LingTube (${(ytFast.source_lang || "YT").toUpperCase()})`;
        if (ytFast.same_language) videoVoiceOn = false;
        updateVideoDubUI();
        prefetchCueTts(-1);
        startVideoSyncLoop();
        return;
      }
    } catch {}

    if (!videoDubActive) return;

    // ZERO-HANG YOUTUBE FALLBACK: Never wait 60s on backend yt-dlp when watching YouTube!
    // Immediately turn on YouTube's live CC DOM stream (hidden cleanly behind our bilingual overlay)
    // AND hot-upgrade automatically the instant /api/timedtext arrives!
    if (HOST.endsWith("youtube.com")) {
      videoCues = [];
      const ccBtn = document.querySelector(".ytp-subtitles-button[aria-pressed='false']");
      if (ccBtn) ccBtn.click();
      videoModeLabel = "📝 Phụ đề trực tiếp";
      updateVideoDubUI();
      vidSubBar.querySelector("#htr-sub-orig").textContent = "🎙️ Đã bật luồng phụ đề trực tiếp từ YouTube (bấm từ gốc để nghe phát âm)";
      vidSubBar.querySelector("#htr-sub-tr").textContent = "Đang nghe câu thoại tiếp theo...";
      startVideoSyncLoop();
      return;
    }

    // Non-YouTube sites (Facebook, TikTok, Bilibili, news players): try fast backend captions OR live in-page ASR
    videoModeLabel = "🎙️ Nhận diện giọng nói";
    updateVideoDubUI();

    const directSrc = v.currentSrc && v.currentSrc.startsWith("http") && !v.currentSrc.startsWith("blob:") ? v.currentSrc : "";
    if (!directSrc && startInPageVideoAsr(v)) {
      startVideoSyncLoop();
      return;
    }

    safeMsg(
      {
        type: "HYPERTR_VIDEO_CAPTIONS",
        url: location.href,
        stream_url: directSrc,
        target_lang: tgt,
        region: mixer.voiceRegion,
        style: mixer.trStyle,
        browser_locale: navigator.languages ? navigator.languages.join(",") : navigator.language,
      },
      (res) => {
        if (!videoDubActive) return;
        if (res?.ok && Array.isArray(res.cues) && res.cues.length > 0) {
          videoCues = res.cues;
          videoModeLabel = res.mode === "whisper_asr" ? `🎙️ AI Nghe (${(res.source_lang || "").toUpperCase()})` : "📝 Phụ đề AI";
          updateVideoDubUI();
          if (res.same_language) {
            videoVoiceOn = false;
            updateVideoDubUI();
          }
          prefetchCueTts(-1);
          startVideoSyncLoop();
          return;
        }
        videoCues = [];
        const startedLocalAsr = startInPageVideoAsr(v);
        if (!startedLocalAsr) {
          videoModeLabel = "📝 Phụ đề trực tiếp";
          updateVideoDubUI();
          vidSubBar.querySelector("#htr-sub-orig").textContent = "💡 Video không có phụ đề sẵn / khóa CORS";
          vidSubBar.querySelector("#htr-sub-tr").textContent = "Bấm biểu tượng HyperDM trên thanh trình duyệt → [🎙️ Nghe & Lồng tiếng] để nghe âm thanh Tab trực tiếp!";
        }
        startVideoSyncLoop();
      }
    );
  }

  function toggleVideoVoiceOver(manual = true) {
    if (videoDubActive) {
      stopVideoVoiceOver();
      if (manual) autoDubTriggeredUrl = location.href; // Don't auto-re-enable on same video after user turned it off
    } else {
      startVideoVoiceOver();
    }
  }

  function playNextVideoDub(v) {
    if (!videoDubActive || !videoVoiceOn || !videoDubQueue.length) {
      videoDubSpeaking = false;
      if (videoDubActive && v) v.volume = Math.min(1, origVideoVol || 1);
      return;
    }
    const item = videoDubQueue.shift();
    videoDubSpeaking = true;
    ensureVideoDubUI();
    vidSubBar.style.display = "block";
    applySubtitleVisualPrefs();
    const trEl = vidSubBar.querySelector("#htr-sub-tr");
    if (trEl) trEl.classList.remove("htr-sub-lyric");
    const detectedG = item.speakerGender || liveVideoGender || "";
    renderClickableOrigSubtitle(item.origText);
    if (detectedG) {
      const origEl = vidSubBar.querySelector("#htr-sub-orig");
      if (origEl) origEl.insertAdjacentHTML("afterbegin", `<span class="htr-ctx-badge">${detectedG === "male" ? "🎙️ Nam" : "🎙️ Nữ"}</span>`);
    }
    renderKaraokeWords(item.displayTr, null);
    if (item.cueIdx >= 0) prefetchCueTts(item.cueIdx);

    if (v && !v.paused) {
      v.volume = Math.min(origVideoVol, mixer.origDuckVol);
    }
    const effBase = videoDubQueue.length > 0 ? Math.min(1.2, mixer.dubRate + 0.08) : mixer.dubRate;
    const effVoice =
      mixer.autoMatchGender && item.voiceName
        ? item.voiceName
        : mixer.autoMatchGender && detectedG
        ? pickLiveRegionalVoice(detectedG)
        : mixer.voiceName;
    speakText(
      item.displayTr,
      effectiveMyLang(),
      () => {
        if (!videoDubActive) { videoDubSpeaking = false; return; }
        playNextVideoDub(findMainVideo() || v);
      },
      {
        karaoke: true,
        targetDurationMs: item.cueDurationMs,
        volume: mixer.dubVol,
        baseRate: effBase,
        engine: mixer.voiceEngine,
        voiceName: effVoice,
      }
    );
  }

  function speakVideoSubtitle(v, origText, translatedText, cueDurationMs = 0, cueIdx = -1, cueMeta = null) {
    ensureVideoDubUI();
    vidSubBar.style.display = "block";
    applySubtitleVisualPrefs();
    const displayTr = (translatedText || origText || "").trim();
    if (cueIdx >= 0) prefetchCueTts(cueIdx);

    const isLyricOrMusic = Boolean(
      mixer.muteDuringMusic &&
      (cueMeta?.skip_dub || cueMeta?.context === "singing" || cueMeta?.context === "music" || MUSIC_CAPTION_RE.test(origText || ""))
    );

    if (isLyricOrMusic) {
      // Singing / Music detected -> NEVER dub over singer! Restore 100% music volume & show lyric subtitle!
      if (!videoDubSpeaking && v) v.volume = Math.min(1, origVideoVol || 1);
      const trEl = vidSubBar.querySelector("#htr-sub-tr");
      if (trEl) trEl.classList.add("htr-sub-lyric");
      renderClickableOrigSubtitle(origText);
      const origEl = vidSubBar.querySelector("#htr-sub-orig");
      if (origEl) origEl.insertAdjacentHTML("afterbegin", `<span class="htr-ctx-badge lyric">🎵 Đang hát · Giữ nhạc gốc</span>`);
      renderKaraokeWords(displayTr, null);
      return;
    }

    if (!videoVoiceOn || v.paused || !displayTr) {
      renderClickableOrigSubtitle(origText);
      renderKaraokeWords(displayTr, null);
      return;
    }

    // Keep dubbing tightly locked to the CURRENT speaker on screen (never pile up stale backlog cues!)
    videoDubQueue.length = 0;
    videoDubQueue.push({
      origText,
      displayTr,
      cueDurationMs,
      cueIdx,
      voiceName: cueMeta?.voice_name || "",
      speakerGender: cueMeta?.speaker_gender || "",
    });
    if (!videoDubSpeaking) {
      playNextVideoDub(v);
    }
  }

  function readActiveHtml5TrackCue(v) {
    try {
      const tracks = v.textTracks || [];
      for (let i = 0; i < tracks.length; i++) {
        const tr = tracks[i];
        if (tr.mode === "disabled") tr.mode = "hidden";
        if (tr.activeCues && tr.activeCues.length > 0) {
          const txt = Array.from(tr.activeCues).map((c) => c.text || "").join(" ").replace(/<[^>]+>/g, "").trim();
          if (txt) return txt;
        }
      }
    } catch {}
    return "";
  }

  function startVideoSyncLoop() {
    if (videoLoopId) clearInterval(videoLoopId);
    videoLoopId = setInterval(() => {
      if (!videoDubActive) return;
      const v = findMainVideo();
      if (!v) return;

      // Mode A: Timed cues fetched from HyperDM backend (with 6-cue prefetch + dual-line lockstep karaoke!)
      if (videoCues.length > 0) {
        const t = v.currentTime;
        const idx = videoCues.findIndex((c) => t >= c.start - 0.12 && t <= c.end + 0.3);
        if (idx >= 0 && idx !== lastSpokenCueIdx) {
          lastSpokenCueIdx = idx;
          const durMs = Math.round(Math.max(0.8, (videoCues[idx].end || 0) - (videoCues[idx].start || 0)) * 1000);
          speakVideoSubtitle(v, videoCues[idx].orig, videoCues[idx].translated, durMs, idx, videoCues[idx]);
        } else if (idx >= 0 && !videoDubSpeaking) {
          // Even when dubbing is muted or during songs, highlight BOTH original & translated words in sync with speaker's video timestamp!
          const c = videoCues[idx];
          const frac = (t - c.start) / Math.max(0.4, (c.end || c.start + 1) - c.start);
          syncOriginalWordsByFraction(frac);
          const trSpans = vidSubBar?.querySelectorAll("#htr-sub-tr .htr-w") || [];
          if (trSpans.length) {
            const activeI = Math.min(trSpans.length - 1, Math.max(0, Math.floor(frac * trSpans.length)));
            for (let i = 0; i < trSpans.length; i++) {
              trSpans[i].className = i === activeI ? "htr-w htr-w-now" : i < activeI ? "htr-w htr-w-done" : "htr-w htr-w-next";
            }
          }
        }
        return;
      }

      // Hot-upgrade from live CC DOM to full timed cues the moment YouTube's /api/timedtext arrives!
      if (!videoCues.length && !ytHotUpgradeRunning && HOST.endsWith("youtube.com")) {
        const vidNow = currentYtVideoId();
        if (ytTimedTextCache && ytTimedTextCache.videoId === vidNow && ytTimedTextCache.events?.length) {
          ytHotUpgradeRunning = true;
          buildTranslatedCuesFromYtEvents(ytTimedTextCache.events, ytTimedTextCache.lang, effectiveMyLang())
            .then((built) => {
              ytHotUpgradeRunning = false;
              if (!videoDubActive || !built?.cues?.length) return;
              videoCues = built.cues;
              videoModeLabel = `⚡ LingTube (${(built.source_lang || "YT").toUpperCase()})`;
              if (built.same_language) videoVoiceOn = false;
              updateVideoDubUI();
              const curIdx = videoCues.findIndex((c) => c.end >= v.currentTime);
              prefetchCueTts(Math.max(-1, curIdx - 1));
            })
            .catch(() => { ytHotUpgradeRunning = false; });
        }
      }

      // Mode B: Native HTML5 <track> cues OR Live YouTube/VideoJS/JWPlayer caption DOM
      let liveTxt = readActiveHtml5TrackCue(v);
      if (!liveTxt) {
        const segs = Array.from(document.querySelectorAll(".ytp-caption-segment, .vjs-text-track-cue, .jw-text-track-cue"));
        liveTxt = segs.map((s) => s.textContent.trim()).filter(Boolean).join(" ").trim();
      }
      if (liveTxt && liveTxt !== lastSpokenLiveText && liveTxt.length >= 3) {
        lastSpokenLiveText = liveTxt;
        const qLang = normLang(quickScriptDetect(liveTxt));
        if (qLang && qLang === normLang(effectiveMyLang())) {
          speakVideoSubtitle(v, "", liveTxt);
          return;
        }
        safeMsg({ type: "HYPERTR_TRANSLATE", text: liveTxt, target_lang: effectiveMyLang(), style: mixer.trStyle }, (res) => {
          if (!videoDubActive || !res?.ok) return;
          speakVideoSubtitle(v, liveTxt, res.translated);
        });
      }
    }, 110);
  }

  // AUTO-ACTIVATE video translation + voice-over when a foreign video starts playing!
  document.addEventListener(
    "play",
    (e) => {
      if (!cfg.trEnabled || !cfg.trAutoVideo || isHostExcluded()) return;
      const v = e.target;
      if (!v || v.tagName !== "VIDEO") return;
      const r = v.getBoundingClientRect();
      if (r.width < 180 || r.height < 100) return;
      if (videoDubActive || autoDubTriggeredUrl === location.href) return;

      // Check video title / caption text to see if it's foreign language
      const titleSample = (
        document.querySelector("h1.ytd-watch-metadata, h1, [data-e2e='browse-video-desc']")?.textContent ||
        document.title ||
        ""
      ).replace(/\s*-\s*YouTube$/, "").trim();
      if (titleSample.length < 4) return;

      const myNorm = normLang(effectiveMyLang());
      const qLang = normLang(quickScriptDetect(titleSample));
      if (qLang && qLang === myNorm) return; // Already user's native language!

      autoDubTriggeredUrl = location.href;
      if (qLang && qLang !== myNorm) {
        startVideoVoiceOver();
        return;
      }
      safeMsg({ type: "HYPERTR_TRANSLATE", text: titleSample.slice(0, 140), target_lang: effectiveMyLang() }, (res) => {
        if (!res?.ok) return;
        const det = normLang(res.detected_lang);
        if (det && det !== myNorm && !videoDubActive) {
          startVideoVoiceOver();
        }
      });
    },
    true
  );

  // =========================================================================
  // 4. SMART BILINGUAL AUTO-CHAT TRANSLATOR (Messenger, Zalo, WhatsApp, Telegram, Discord, IG/X)
  // =========================================================================
  let chatBar = null;

  function ensureChatBar() {
    if (chatBar) return chatBar;
    chatBar = document.createElement("div");
    chatBar.id = "htr-chat-bar";
    const opts = QUICK_LANGS.map(([c, n]) => `<option value="${c}">${esc(n)}</option>`).join("");
    chatBar.innerHTML = `
      <div class="htr-chat-head">
        <span class="htr-chat-peer" id="htr-chat-peer">💬 Đối phương: Đang phát hiện...</span>
        <select class="htr-chat-sel" id="htr-chat-lang" title="Ngôn ngữ gửi cho đối phương">${opts}</select>
      </div>
      <div class="htr-chat-preview" id="htr-chat-preview">Gõ tin nhắn của bạn — tự động chuyển đúng ngôn ngữ đối phương...</div>
      <div class="htr-chat-actions">
        <button class="htr-btn pri" id="htr-chat-apply" style="flex:1">⚡ Thay bằng bản dịch (Alt+T)</button>
        <button class="htr-btn" id="htr-chat-spk" title="Nghe thử bản dịch">🔊</button>
        <button class="htr-btn" id="htr-chat-hide" title="Ẩn">×</button>
      </div>
    `;
    chatBar.querySelector("#htr-chat-lang").addEventListener("change", (e) => {
      manualPeerOverride = e.target.value;
      triggerSmartChatTranslate();
    });
    chatBar.querySelector("#htr-chat-apply").addEventListener("mousedown", (e) => {
      e.preventDefault();
      applyTranslatedToChatInput();
    });
    chatBar.querySelector("#htr-chat-spk").addEventListener("mousedown", (e) => {
      e.preventDefault();
      if (lastChatTranslated) {
        const tgt = manualPeerOverride === "auto" ? detectedPeerLang : manualPeerOverride;
        speakText(lastChatTranslated, tgt);
      }
    });
    chatBar.querySelector("#htr-chat-hide").addEventListener("mousedown", (e) => {
      e.preventDefault();
      chatBar.style.display = "none";
    });
    document.documentElement.appendChild(chatBar);
    return chatBar;
  }

  function collectRecentPeerMessages() {
    const selectors = [
      '[role="row"] [dir="auto"]',
      '[data-testid="message-container"] [dir="auto"]',
      '.message-in .selectable-text',
      '.Message .text-content',
      '[id^="message-content-"]',
      '.card--text .text',
    ].join(",");
    const found = [];
    const nodes = document.querySelectorAll(selectors);
    const start = Math.max(0, nodes.length - 16);
    for (let i = start; i < nodes.length; i++) {
      const el = nodes[i];
      if (el.closest('[contenteditable="true"]')) continue;
      const clone = el.cloneNode(true);
      clone.querySelectorAll(".htr-inline-tr").forEach((x) => x.remove());
      const txt = (clone.textContent || "").trim();
      if (txt.length >= 3 && txt.length <= 400) found.push(txt);
    }
    return found.slice(-6);
  }

  function scanIncomingChatBubbles() {
    if (!cfg.trEnabled || !cfg.trAutoChat || !IS_CHAT_SITE) return;
    const selectors = [
      '[role="row"] [dir="auto"]',
      '.message-in .selectable-text',
      '.Message .text-content',
      '[id^="message-content-"]',
      '.card--text .text',
    ].join(",");
    const targets = [];
    document.querySelectorAll(selectors).forEach((el) => {
      if (targets.length >= 12) return;
      if (el.hasAttribute("data-htr-chat") || el.closest('[contenteditable="true"], #htr-chat-bar')) return;
      const txt = (el.textContent || "").trim();
      if (txt.length < 3 || txt.length > 450) return;
      el.setAttribute("data-htr-chat", "1");
      targets.push({ el, txt });
    });
    if (!targets.length) return;

    safeMsg({ type: "HYPERTR_BATCH", texts: targets.map((t) => t.txt), target_lang: cfg.trMyLang }, (res) => {
      if (!res?.ok || !Array.isArray(res.items)) return;
      res.items.forEach((item, idx) => {
        const t = targets[idx];
        if (!t || !item?.translated) return;
        if (item.detected_lang && normLang(item.detected_lang) !== normLang(cfg.trMyLang)) {
          detectedPeerLang = item.detected_lang;
          detectedPeerLangName = item.detected_lang.toUpperCase();
          if (item.translated.toLowerCase() !== t.txt.toLowerCase()) {
            const sp = document.createElement("span");
            sp.className = "htr-inline-tr";
            sp.innerHTML = `🌐 ${esc(item.translated)} <button class="htr-inline-spk" title="Đọc">🔊</button>`;
            sp.querySelector(".htr-inline-spk").addEventListener("click", (ev) => {
              ev.preventDefault();
              ev.stopPropagation();
              speakText(item.translated, cfg.trMyLang);
            });
            t.el.appendChild(sp);
          }
        }
      });
    });
  }

  function readInputValue(el) {
    if (!el) return "";
    if (el.tagName === "TEXTAREA" || el.tagName === "INPUT") return (el.value || "").trim();
    return (el.innerText || el.textContent || "").trim();
  }

  function replaceInputValue(el, newText) {
    if (!el || !newText) return;
    el.focus();
    if (el.tagName === "TEXTAREA" || el.tagName === "INPUT") {
      const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
      if (setter) setter.call(el, newText);
      else el.value = newText;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      return;
    }
    try {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(el);
      sel.removeAllRanges();
      sel.addRange(range);
      document.execCommand("insertText", false, newText);
    } catch {
      el.textContent = newText;
      el.dispatchEvent(new InputEvent("input", { bubbles: true, data: newText }));
    }
  }

  function positionChatBar(el) {
    const bar = ensureChatBar();
    const r = el.getBoundingClientRect();
    bar.style.left = `${Math.max(10, Math.min(window.innerWidth - 435, r.left))}px`;
    const topPos = r.top - 118;
    bar.style.top = `${topPos > 10 ? topPos : Math.min(window.innerHeight - 130, r.bottom + 8)}px`;
    bar.style.display = "block";
  }

  function triggerSmartChatTranslate() {
    if (!activeInputEl || !cfg.trEnabled || !cfg.trAutoChat) return;
    const text = readInputValue(activeInputEl);
    const bar = ensureChatBar();
    if (!text) {
      lastChatTranslated = "";
      bar.querySelector("#htr-chat-preview").textContent = "Gõ tin nhắn của bạn — tự động chuyển đúng ngôn ngữ đối phương...";
      return;
    }
    if (text === lastChatDraft && manualPeerOverride === "auto" && lastChatTranslated) return;
    lastChatDraft = text;
    positionChatBar(activeInputEl);

    const peerMsgs = collectRecentPeerMessages();
    bar.querySelector("#htr-chat-preview").textContent = "⏳ Đang phát hiện & dịch phù hợp ngôn ngữ đối phương...";

    safeMsg(
      {
        type: "HYPERTR_CHAT",
        my_text: text,
        peer_messages: peerMsgs,
        my_lang: effectiveMyLang(),
        override_target: manualPeerOverride,
      },
      (res) => {
        if (!res?.ok) return;
        detectedPeerLang = res.peer_lang || detectedPeerLang;
        detectedPeerLangName = res.peer_lang_name || detectedPeerLang.toUpperCase();
        lastChatTranslated = res.translated || text;
        bar.querySelector("#htr-chat-peer").textContent = `💬 Đối phương: ${detectedPeerLangName} (${detectedPeerLang.toUpperCase()})`;
        bar.querySelector("#htr-chat-preview").textContent = res.already_matched
          ? `✅ Đã khớp ngôn ngữ đối phương: ${lastChatTranslated}`
          : lastChatTranslated;
      }
    );
  }

  function applyTranslatedToChatInput() {
    if (!activeInputEl || !lastChatTranslated) return;
    replaceInputValue(activeInputEl, lastChatTranslated);
    lastChatDraft = lastChatTranslated;
  }

  if (IS_CHAT_SITE) {
    document.addEventListener("focusin", (e) => {
      if (!cfg.trEnabled || !cfg.trAutoChat) return;
      const el = e.target;
      const isEd = el?.isContentEditable || el?.tagName === "TEXTAREA" || (el?.tagName === "INPUT" && (el.type === "text" || el.type === "search"));
      if (!isEd || el.closest("#htr-chat-bar")) return;
      activeInputEl = el;
    }, true);

    document.addEventListener("input", (e) => {
      if (!cfg.trEnabled || !cfg.trAutoChat) return;
      const el = e.target;
      if (!el || (!el.isContentEditable && el.tagName !== "TEXTAREA")) return;
      if (el.closest("#htr-chat-bar")) return;
      activeInputEl = el;
      clearTimeout(chatDebounce);
      chatDebounce = setTimeout(triggerSmartChatTranslate, 420);
    }, true);

    document.addEventListener("keydown", (e) => {
      if (e.altKey && (e.key === "t" || e.key === "T") && activeInputEl) {
        e.preventDefault();
        if (lastChatTranslated) applyTranslatedToChatInput();
        else triggerSmartChatTranslate();
      }
    }, true);

    setInterval(scanIncomingChatBubbles, 2500);
  }

  // Keep video dub pill & SPA navigation synced
  let lastPageUrl = location.href;
  setInterval(() => {
    if (!cfg.trEnabled) return;
    if (location.href !== lastPageUrl) {
      lastPageUrl = location.href;
      stopVideoVoiceOver();
      autoDubTriggeredUrl = "";
      if (pageAutoRunning) {
        observeTranslatableElements();
      } else {
        setTimeout(autoDetectAndTranslatePage, 900);
      }
    }
    const v = findMainVideo();
    if (v) {
      ensureVideoDubUI();
      vidDubWrap.style.display = "inline-flex";
      updateVideoDubUI();
      // Tell HyperGuard Anti-Peek that a video is actively playing so screen NEVER locks mid-movie!
      if (!v.paused && !v.ended && v.readyState >= 2) {
        safeMsg({ type: "HYPERGUARD_MEDIA_HEARTBEAT", source: location.hostname || "browser_video" });
      }
    } else if (vidDubWrap && !videoDubActive) {
      vidDubWrap.style.display = "none";
    }
  }, 2000);

  // Popup RPC handlers
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg.type === "HYPERTR_TOGGLE_PAGE") {
      if (pageAutoRunning) {
        stopAutoPageTranslation(true);
        if (autoBar) autoBar.style.display = "none";
        sendResponse({ ok: true, translated: false });
      } else {
        startAutoPageTranslation("");
        sendResponse({ ok: true, translated: true });
      }
      return;
    }
    if (msg.type === "HYPERTR_READ_ARTICLE") {
      if (!pageAutoRunning) startAutoPageTranslation("");
      setTimeout(toggleArticleReader, 400);
      sendResponse({ ok: true, reading: !articleReading });
      return;
    }
    if (msg.type === "HYPERTR_TOGGLE_VIDEO_DUB") {
      toggleVideoVoiceOver(true);
      sendResponse({ ok: true, active: videoDubActive });
      return;
    }
    if (msg.type === "HYPERTR_LIVE_SUB") {
      showLiveSubtitleOverlay(msg);
      if (Array.isArray(msg.word_timings) && msg.word_timings.length) {
        renderKaraokeWords(msg.translated || msg.original, msg.word_timings);
      }
      sendResponse({ ok: true });
      return;
    }
    if (msg.type === "HYPERTR_DUB_SYNC") {
      ensureVideoDubUI();
      vidSubBar.style.display = "block";
      const srcTag = msg.detected_lang ? `[${String(msg.detected_lang).toUpperCase()} → ${String(msg.target_lang || effectiveMyLang()).toUpperCase()}] ` : "";
      vidSubBar.querySelector("#htr-sub-orig").textContent = msg.same_language ? "" : `${srcTag}${msg.original || ""}`;
      renderKaraokeWords(msg.translated || msg.original, msg.word_timings || []);
      updateKaraokeAtMs(Number(msg.current_ms) || 0);
      if (liveSubHideTimer) clearTimeout(liveSubHideTimer);
      liveSubHideTimer = setTimeout(() => {
        if (vidSubBar && !videoCues.length) vidSubBar.style.display = "none";
      }, 6500);
      sendResponse({ ok: true });
      return;
    }
    if (msg.type === "HYPERTR_TAB_ASR_STATE") {
      tabAsrActive = !!msg.active;
      if (tabAsrActive) {
        stopVideoVoiceOver();
        videoVoiceOn = msg.speak !== false;
        ensureVideoDubUI();
        vidDubWrap.style.display = "inline-flex";
        vidSubBar.style.display = "block";
        vidSubBar.querySelector("#htr-sub-orig").textContent = "🎙️ Đang nghe trực tiếp âm thanh Video...";
        vidSubBar.querySelector("#htr-sub-tr").textContent = `Tự động hiện phụ đề & lồng tiếng sang ${deviceLangName || effectiveMyLang().toUpperCase()}`;
        updateVideoDubUI();
      } else {
        if (vidSubBar && !videoDubActive) vidSubBar.style.display = "none";
        updateVideoDubUI();
      }
      sendResponse({ ok: true });
      return;
    }
  });

  function syncDeviceLangInfo(cb) {
    safeMsg({ type: "HYPERTR_DEVICE_INFO" }, (res) => {
      if (res?.ok && res.device_lang) {
        deviceLangCode = res.device_lang;
        deviceLangName = res.device_lang_name || res.device_lang.toUpperCase();
      }
      if (cb) cb();
    });
  }

  function loadCfg(isInit = false) {
    try {
      chrome.storage.sync.get(cfg, (res) => {
        if (chrome.runtime.lastError) return;
        cfg = { ...cfg, ...res };
        if (isInit) {
          syncDeviceLangInfo(() => setTimeout(autoDetectAndTranslatePage, 500));
        } else if (!cfg.trAutoPage && pageAutoRunning) {
          stopAutoPageTranslation(true);
          if (autoBar) autoBar.style.display = "none";
        } else if (cfg.trAutoPage && !pageAutoRunning) {
          autoDetectAndTranslatePage();
        } else if (pageAutoRunning) {
          applyDisplayModeToExisting();
          updateAutoBarUI();
        }
      });
    } catch {}
  }

  chrome.storage.onChanged.addListener((c, area) => {
    if (area === "sync") loadCfg(false);
  });

  injectStyles();
  loadCfg(true);
})();

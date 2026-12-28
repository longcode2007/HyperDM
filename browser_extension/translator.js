/**
 * HyperTranslate Global Content Engine (Extension v2.7.0)
 * 1) Live Video Subtitle Translation + Neural Voice-Over Dubbing (YouTube & HTML5 videos)
 * 2) Web Page & Social Media Post/Comment Translation + Highlight-to-Translate & Read Aloud
 * 3) Smart Bilingual Auto-Chat Translator (Messenger, Zalo Web, WhatsApp, Telegram, Discord, IG/X DM, Comments)
 *    - Auto-detects the foreign chat partner's language from incoming messages
 *    - Auto-translates incoming messages into your language
 *    - Compares what you type & auto-converts your reply into the partner's exact language (Alt+T / 1-click)
 */
(() => {
  if (window.__hyperTranslateInjected) return;
  window.__hyperTranslateInjected = true;

  const HOST = location.hostname.toLowerCase().replace(/^www\./, "");
  if (HOST === "127.0.0.1" || HOST === "localhost") return;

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
    trMyLang: "vi",
    trVoiceGender: "female",
    trAutoChat: true,
    trHighlightPopup: true,
  };

  let audioPlayer = null;
  let pageTranslated = false;
  let videoDubActive = false;
  let videoCues = [];
  let lastSpokenCueIdx = -1;
  let lastSpokenLiveText = "";
  let videoLoopId = null;
  let origVideoVol = 1.0;

  let activeInputEl = null;
  let detectedPeerLang = "en";
  let detectedPeerLangName = "English";
  let manualPeerOverride = "auto";
  let lastChatDraft = "";
  let lastChatTranslated = "";
  let chatDebounce = null;
  let incomingScanTimer = null;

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

  // --- INJECT COMPACT STYLES ---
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
      .htr-pop-res { margin-top: 7px; padding-top: 7px; border-top: 1px dashed #334155; line-height: 1.45; color: #e2e8f0; }
      .htr-pop-meta { font-size: 10.5px; color: #38bdf8; margin-bottom: 3px; font-weight: 600; }

      .htr-inline-tr {
        display: block; margin-top: 4px; padding: 4px 8px; border-left: 2.5px solid #0ea5e9;
        background: rgba(14,165,233,0.1); border-radius: 0 6px 6px 0;
        font-size: 0.92em; color: inherit; line-height: 1.4;
      }
      .htr-inline-spk {
        display: inline-block; margin-left: 6px; cursor: pointer; opacity: 0.8; font-size: 12px;
        background: none; border: none; color: #38bdf8; padding: 0 2px;
      }
      .htr-inline-spk:hover { opacity: 1; }

      /* Live Video Bilingual Subtitle & Dub Overlay */
      #htr-vid-sub-bar {
        position: fixed; left: 50%; bottom: 72px; transform: translateX(-50%);
        z-index: 2147483645; max-width: 76vw; text-align: center; pointer-events: none;
        background: rgba(9,13,22,0.84); backdrop-filter: blur(6px);
        border: 1px solid rgba(56,189,248,0.4); border-radius: 12px; padding: 8px 16px;
        font-family: "Segoe UI", system-ui, sans-serif; display: none;
      }
      .htr-sub-orig { font-size: 12.5px; color: #94a3b8; margin-bottom: 3px; }
      .htr-sub-tr { font-size: 16px; font-weight: 700; color: #ffffff; text-shadow: 0 1px 4px rgba(0,0,0,0.8); }

      #htr-vid-dub-pill {
        position: fixed; right: 18px; bottom: 74px; z-index: 2147483644;
        display: none; align-items: center; gap: 6px;
        background: #0f172a; color: #f1f5f9; border: 1px solid rgba(56,189,248,0.55);
        border-radius: 999px; padding: 6px 12px; font-family: "Segoe UI", system-ui, sans-serif;
        font-size: 12px; font-weight: 600; cursor: pointer; box-shadow: 0 8px 24px rgba(0,0,0,0.45);
      }
      #htr-vid-dub-pill.active { background: linear-gradient(135deg,#10b981,#059669); border-color: transparent; color: #fff; }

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

  // --- NEURAL TTS PLAYER (HyperDM Edge Neural TTS -> Browser SpeechSynthesis fallback) ---
  function speakText(text, lang, onEnd = null) {
    const clean = (text || "").trim();
    if (!clean) {
      if (onEnd) onEnd();
      return;
    }
    stopSpeaking();

    safeMsg(
      { type: "HYPERTR_TTS", text: clean, lang: lang || cfg.trMyLang, gender: cfg.trVoiceGender },
      (res) => {
        if (res?.ok && res.audio_data_url) {
          audioPlayer = new Audio(res.audio_data_url);
          audioPlayer.onended = () => { if (onEnd) onEnd(); };
          audioPlayer.onerror = () => { fallbackWebSpeech(clean, lang, onEnd); };
          audioPlayer.play().catch(() => fallbackWebSpeech(clean, lang, onEnd));
        } else {
          fallbackWebSpeech(clean, lang, onEnd);
        }
      }
    );
  }

  function fallbackWebSpeech(text, lang, onEnd) {
    try {
      window.speechSynthesis?.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = lang || cfg.trMyLang || "vi-VN";
      u.rate = 1.05;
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
  // 1. HIGHLIGHT-TO-TRANSLATE & READ ALOUD POPUP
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
        <button class="htr-btn pri" id="htr-sel-go">🌐 Dịch sang ${esc(cfg.trMyLang.toUpperCase())}</button>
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

  function runHighlightTranslate(autoSpeak = false) {
    if (!lastSelText || !selPop) return;
    const box = selPop.querySelector("#htr-sel-res");
    box.style.display = "block";
    box.innerHTML = `<span style="color:#94a3b8">⏳ Đang dịch...</span>`;
    safeMsg({ type: "HYPERTR_TRANSLATE", text: lastSelText, target_lang: cfg.trMyLang }, (res) => {
      if (!res?.ok) {
        box.innerHTML = `<span style="color:#f87171">Không dịch được lúc này.</span>`;
        return;
      }
      lastSelTranslated = res.translated;
      lastSelLang = res.target_lang || cfg.trMyLang;
      box.innerHTML = `
        <div class="htr-pop-meta">${esc(res.detected_name || res.detected_lang)} → ${esc(res.target_name || res.target_lang)}</div>
        <div>${esc(res.translated)}</div>
      `;
      if (autoSpeak) speakText(lastSelTranslated, lastSelLang);
    });
  }

  document.addEventListener("mouseup", (e) => {
    if (!cfg.trEnabled || !cfg.trHighlightPopup) return;
    if (e.target?.closest?.("#htr-sel-pop, #htr-chat-bar")) return;
    setTimeout(() => {
      const sel = window.getSelection();
      const txt = (sel?.toString() || "").trim();
      if (!txt || txt.length < 2 || txt.length > 1800) {
        if (selPop) selPop.style.display = "none";
        return;
      }
      // Don't pop up while selecting inside an editable chat input
      if (document.activeElement?.isContentEditable || ["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
      lastSelText = txt;
      lastSelTranslated = "";
      const pop = ensureSelPop();
      pop.querySelector("#htr-sel-go").textContent = `🌐 Dịch (${cfg.trMyLang.toUpperCase()})`;
      pop.querySelector("#htr-sel-res").style.display = "none";
      const rect = sel.rangeCount ? sel.getRangeAt(0).getBoundingClientRect() : { left: e.clientX, top: e.clientY };
      pop.style.left = `${Math.max(10, Math.min(window.innerWidth - 370, rect.left))}px`;
      pop.style.top = `${Math.max(10, Math.min(window.innerHeight - 160, rect.top - 46))}px`;
      pop.style.display = "block";
    }, 30);
  });

  // =========================================================================
  // 2. FULL PAGE & SOCIAL POSTS INLINE BILINGUAL TRANSLATION
  // =========================================================================
  function togglePageTranslation() {
    if (pageTranslated) {
      document.querySelectorAll(".htr-inline-tr").forEach((el) => el.remove());
      document.querySelectorAll("[data-htr-done]").forEach((el) => el.removeAttribute("data-htr-done"));
      pageTranslated = false;
      return { translated: false, count: 0 };
    }

    const selectors = [
      "article p", "main p", "h1", "h2", "h3",
      '[data-ad-preview="message"]', '[data-testid="tweetText"]',
      'yt-formatted-string#content-text', '[data-e2e="browse-video-desc"]', '[data-e2e="comment-level-1"]',
      "p",
    ].join(",");

    const nodes = [];
    const seen = new Set();
    document.querySelectorAll(selectors).forEach((el) => {
      if (nodes.length >= 45) return;
      if (el.hasAttribute("data-htr-done") || el.closest("#htr-sel-pop, #htr-chat-bar, nav, header, footer")) return;
      const txt = (el.innerText || "").trim();
      if (txt.length < 14 || txt.length > 900 || seen.has(txt)) return;
      seen.add(txt);
      nodes.push({ el, txt });
    });

    if (!nodes.length) return { translated: false, count: 0 };
    pageTranslated = true;

    safeMsg(
      { type: "HYPERTR_BATCH", texts: nodes.map((n) => n.txt), target_lang: cfg.trMyLang },
      (res) => {
        if (!res?.ok || !Array.isArray(res.items)) return;
        res.items.forEach((item, idx) => {
          const target = nodes[idx];
          if (!target || !item?.translated) return;
          if (item.detected_lang === cfg.trMyLang || item.translated.toLowerCase() === target.txt.toLowerCase()) return;
          target.el.setAttribute("data-htr-done", "1");
          const div = document.createElement("span");
          div.className = "htr-inline-tr";
          div.innerHTML = `${esc(item.translated)} <button class="htr-inline-spk" title="Đọc giọng Neural">🔊</button>`;
          div.querySelector(".htr-inline-spk").addEventListener("click", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            speakText(item.translated, cfg.trMyLang);
          });
          target.el.appendChild(div);
        });
      }
    );
    return { translated: true, count: nodes.length };
  }

  // =========================================================================
  // 3. LIVE VIDEO SUBTITLE TRANSLATION & NEURAL VOICE-OVER DUBBING
  // =========================================================================
  let vidSubBar = null;
  let vidDubPill = null;

  function ensureVideoDubUI() {
    if (!vidSubBar) {
      vidSubBar = document.createElement("div");
      vidSubBar.id = "htr-vid-sub-bar";
      vidSubBar.innerHTML = `<div class="htr-sub-orig" id="htr-sub-orig"></div><div class="htr-sub-tr" id="htr-sub-tr"></div>`;
      document.documentElement.appendChild(vidSubBar);
    }
    if (!vidDubPill) {
      vidDubPill = document.createElement("button");
      vidDubPill.id = "htr-vid-dub-pill";
      vidDubPill.innerHTML = `<span>🌐</span><span id="htr-vid-dub-lbl">Dịch &amp; Đọc Video</span>`;
      vidDubPill.addEventListener("click", toggleVideoVoiceOver);
      document.documentElement.appendChild(vidDubPill);
    }
  }

  function findMainVideo() {
    const vids = Array.from(document.querySelectorAll("video")).filter((v) => {
      const r = v.getBoundingClientRect();
      return r.width >= 200 && r.height >= 120;
    });
    vids.sort((a, b) => (!a.paused ? 1 : 0) < (!b.paused ? 1 : 0) ? 1 : -1);
    return vids[0] || null;
  }

  function stopVideoVoiceOver() {
    videoDubActive = false;
    videoCues = [];
    lastSpokenCueIdx = -1;
    lastSpokenLiveText = "";
    if (videoLoopId) { clearInterval(videoLoopId); videoLoopId = null; }
    stopSpeaking();
    const v = findMainVideo();
    if (v) v.volume = Math.min(1, origVideoVol || 1);
    if (vidSubBar) vidSubBar.style.display = "none";
    if (vidDubPill) {
      vidDubPill.classList.remove("active");
      vidDubPill.querySelector("#htr-vid-dub-lbl").textContent = "Dịch & Đọc Video";
    }
  }

  function toggleVideoVoiceOver() {
    ensureVideoDubUI();
    if (videoDubActive) {
      stopVideoVoiceOver();
      return;
    }
    const v = findMainVideo();
    if (!v) return;
    origVideoVol = v.volume || 1.0;
    videoDubActive = true;
    vidDubPill.classList.add("active");
    vidDubPill.querySelector("#htr-vid-dub-lbl").textContent = "⏳ Đang tải phụ đề dịch...";

    // Try extracting full timed translated captions from HyperDM backend (YouTube/TikTok/Vimeo/etc.)
    safeMsg({ type: "HYPERTR_VIDEO_CAPTIONS", url: location.href, target_lang: cfg.trMyLang }, (res) => {
      if (!videoDubActive) return;
      if (res?.ok && Array.isArray(res.cues) && res.cues.length > 0) {
        videoCues = res.cues;
        vidDubPill.querySelector("#htr-vid-dub-lbl").textContent = `🔊 Đang dịch đọc (${cfg.trMyLang.toUpperCase()})`;
      } else {
        // Fallback: live DOM caption watcher (YouTube CC .ytp-caption-segment / HTML5 textTracks)
        videoCues = [];
        vidDubPill.querySelector("#htr-vid-dub-lbl").textContent = `🔊 Dịch phụ đề trực tiếp (${cfg.trMyLang.toUpperCase()})`;
        // Try turning on YouTube CC automatically if available
        const ccBtn = document.querySelector(".ytp-subtitles-button[aria-pressed='false']");
        if (ccBtn) ccBtn.click();
      }
      startVideoSyncLoop();
    });
  }

  function startVideoSyncLoop() {
    if (videoLoopId) clearInterval(videoLoopId);
    videoLoopId = setInterval(() => {
      if (!videoDubActive) return;
      const v = findMainVideo();
      if (!v) return;

      // Mode A: Timed cues from HyperDM backend
      if (videoCues.length > 0) {
        const t = v.currentTime;
        const idx = videoCues.findIndex((c) => t >= c.start - 0.15 && t <= c.end + 0.35);
        if (idx >= 0) {
          const cue = videoCues[idx];
          vidSubBar.style.display = "block";
          vidSubBar.querySelector("#htr-sub-orig").textContent = cue.orig;
          vidSubBar.querySelector("#htr-sub-tr").textContent = cue.translated;
          if (idx !== lastSpokenCueIdx && !v.paused) {
            lastSpokenCueIdx = idx;
            v.volume = Math.min(origVideoVol, 0.2);
            speakText(cue.translated, cfg.trMyLang, () => {
              if (videoDubActive && v) v.volume = Math.min(1, origVideoVol);
            });
          }
        }
        return;
      }

      // Mode B: Live YouTube CC DOM segments fallback
      const segs = Array.from(document.querySelectorAll(".ytp-caption-segment"));
      const liveTxt = segs.map((s) => s.textContent.trim()).filter(Boolean).join(" ").trim();
      if (liveTxt && liveTxt !== lastSpokenLiveText && liveTxt.length >= 4) {
        lastSpokenLiveText = liveTxt;
        safeMsg({ type: "HYPERTR_TRANSLATE", text: liveTxt, target_lang: cfg.trMyLang }, (res) => {
          if (!videoDubActive || !res?.ok) return;
          vidSubBar.style.display = "block";
          vidSubBar.querySelector("#htr-sub-orig").textContent = liveTxt;
          vidSubBar.querySelector("#htr-sub-tr").textContent = res.translated;
          if (!v.paused) {
            v.volume = Math.min(origVideoVol, 0.2);
            speakText(res.translated, cfg.trMyLang, () => {
              if (videoDubActive && v) v.volume = Math.min(1, origVideoVol);
            });
          }
        });
      }
    }, 300);
  }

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
      // Ignore our own injected translation spans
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
        if (item.detected_lang && item.detected_lang !== cfg.trMyLang) {
          // Automatically learn the foreigner's native language!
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
    // React / Lexical / DraftJS / WhatsApp / Messenger contenteditable safe replacement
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
        my_lang: cfg.trMyLang,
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
    document.addEventListener(
      "focusin",
      (e) => {
        if (!cfg.trEnabled || !cfg.trAutoChat) return;
        const el = e.target;
        const isEditable =
          el?.isContentEditable ||
          (el?.tagName === "TEXTAREA") ||
          (el?.tagName === "INPUT" && (el.type === "text" || el.type === "search"));
        if (!isEditable || el.closest("#htr-chat-bar")) return;
        activeInputEl = el;
      },
      true
    );

    document.addEventListener(
      "input",
      (e) => {
        if (!cfg.trEnabled || !cfg.trAutoChat) return;
        const el = e.target;
        if (!el || (!el.isContentEditable && el.tagName !== "TEXTAREA")) return;
        if (el.closest("#htr-chat-bar")) return;
        activeInputEl = el;
        clearTimeout(chatDebounce);
        chatDebounce = setTimeout(triggerSmartChatTranslate, 420);
      },
      true
    );

    // Hotkey Alt+T immediately replaces your typed message with the auto-matched foreign translation!
    document.addEventListener(
      "keydown",
      (e) => {
        if (e.altKey && (e.key === "t" || e.key === "T") && activeInputEl) {
          e.preventDefault();
          if (lastChatTranslated) applyTranslatedToChatInput();
          else triggerSmartChatTranslate();
        }
      },
      true
    );

    incomingScanTimer = setInterval(scanIncomingChatBubbles, 2500);
  }

  // Show Video Dubbing pill whenever a large <video> exists on the page
  setInterval(() => {
    if (!cfg.trEnabled) return;
    const v = findMainVideo();
    if (v) {
      ensureVideoDubUI();
      vidDubPill.style.display = "inline-flex";
    } else if (vidDubPill && !videoDubActive) {
      vidDubPill.style.display = "none";
    }
  }, 2400);

  // Listen for Popup triggers (Translate Page / Toggle Video Dubbing)
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg.type === "HYPERTR_TOGGLE_PAGE") {
      const res = togglePageTranslation();
      sendResponse({ ok: true, ...res });
      return;
    }
    if (msg.type === "HYPERTR_TOGGLE_VIDEO_DUB") {
      toggleVideoVoiceOver();
      sendResponse({ ok: true, active: videoDubActive });
      return;
    }
  });

  function loadCfg() {
    try {
      chrome.storage.sync.get(cfg, (res) => {
        if (chrome.runtime.lastError) return;
        cfg = { ...cfg, ...res };
      });
    } catch {}
  }

  chrome.storage.onChanged.addListener((c, area) => {
    if (area === "sync") loadCfg();
  });

  injectStyles();
  loadCfg();
})();

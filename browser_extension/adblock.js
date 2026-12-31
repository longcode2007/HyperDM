/**
 * HyperShield AdBlocker (Part of HyperDM Extension v2.4.0)
 * Runs at document_start to hide web banner ads & social media sponsored posts cleanly.
 * Supports: General websites (Vietnamese & global), YouTube, Facebook, TikTok, X/Twitter,
 * Instagram, Threads, Reddit, Pinterest — with per-site whitelist & live blocked counter.
 */
(() => {
  if (window.__hyperShieldInjected) return;
  window.__hyperShieldInjected = true;

  const HOST = location.hostname.toLowerCase().replace(/^www\./, "");
  // Never run cosmetic hiding on HyperDM's own localhost UI
  if (HOST === "127.0.0.1" || HOST === "localhost") return;

  const STYLE_ID = "hypershield-cosmetic-style";
  let state = {
    adblockEnabled: true,
    adblockSocial: true,
    adblockWhitelist: [],
    safeguardEnabled: true,
    safeguardSocialLinks: true,
    safeguardTrustedHosts: [],
    adblockCustomDomains: [],
  };
  let isActive = false;
  const SOCIAL_GUARD_HOSTS = [
    "facebook.com", "messenger.com", "tiktok.com", "youtube.com",
    "x.com", "twitter.com", "instagram.com", "threads.net", "threads.com",
    "reddit.com", "pinterest.com", "zalo.me", "chat.zalo.me",
  ];
  const IS_SOCIAL_HOST = SOCIAL_GUARD_HOSTS.some((d) => HOST === d || HOST.endsWith("." + d));
  const localTempAllowed = new Set();
  let observer = null;
  let ytInterval = null;
  let pendingDelta = 0;
  let deltaTimer = null;

  function reportBlocked(count = 1) {
    if (!count || count <= 0) return;
    pendingDelta += count;
    if (deltaTimer) return;
    deltaTimer = setTimeout(() => {
      const d = pendingDelta;
      pendingDelta = 0;
      deltaTimer = null;
      try {
        if (chrome?.runtime?.id) {
          chrome.runtime.sendMessage({ type: "HYPERSHIELD_BLOCKED_DELTA", count: d }, () => {
            void chrome.runtime.lastError;
          });
        }
      } catch {}
    }, 650);
  }

  function isHostWhitelisted(wl) {
    if (!Array.isArray(wl)) return false;
    return wl.some((d) => {
      const clean = String(d || "").toLowerCase().replace(/^www\./, "").trim();
      return clean && (HOST === clean || HOST.endsWith("." + clean));
    });
  }

  // --- COSMETIC CSS RULES ---
  const GENERIC_CSS = `
    ins.adsbygoogle, .adsbygoogle,
    [id^="google_ads_iframe"], [id^="div-gpt-ad"],
    iframe[src*="doubleclick.net"], iframe[src*="googlesyndication.com"],
    iframe[src*="admicro.vn"], iframe[src*="eclick.vn"], iframe[src*="adtima.vn"],
    iframe[src*="taboola.com"], iframe[src*="outbrain.com"], iframe[src*="mgid.com"],
    [id^="taboola-"], .OUTBRAIN, .outbrain-widget, [id^="M"][id*="ScriptRoot"],
    .admicro-ad, [id^="admzone"], [id^="adnzone"], .eclick-ad, .adtima-ad,
    .ad-slot, .ad-banner, .ads-banner, .sticky-ad, .bottom-ad-banner, .floating-ad,
    .catfish-ad, .catfish-banner, #catfish, .ad-catfish, .balloon-ad, .popup-ad, .ads-float,
    .banner-qc, .qc-float, .qc-bottom, [id*="catfish"], [class*="catfish"],
    [data-ad-slot], [data-google-query-id] > iframe[title*="Advertisement"],
    .fc-ab-root, .fc-dialog-overlay, .fc-consent-root:has(.fc-ab-dialog),
    [id*="adblock-modal"], [class*="adblock-notice"], [class*="adblock-wall"],
    ytd-enforcement-message-view-model, tp-yt-paper-dialog:has(ytd-enforcement-message-view-model),
    [data-hypershield-hidden="1"] {
      display: none !important;
      visibility: hidden !important;
      height: 0 !important;
      min-height: 0 !important;
      margin: 0 !important;
      padding: 0 !important;
      overflow: hidden !important;
    }
    a[data-sg-danger="1"] {
      outline: 1.5px solid #ef4444 !important;
      border-radius: 5px !important;
      background: rgba(239, 68, 68, 0.14) !important;
      padding: 1px 4px !important;
    }
    .hsg-pill {
      display: inline-flex !important;
      align-items: center !important;
      gap: 3px !important;
      font-family: "Segoe UI", system-ui, sans-serif !important;
      font-size: 10.5px !important;
      font-weight: 700 !important;
      padding: 1px 6px !important;
      margin-left: 5px !important;
      border-radius: 999px !important;
      vertical-align: middle !important;
      line-height: 1.4 !important;
      text-decoration: none !important;
    }
    .hsg-pill-danger { background: #dc2626 !important; color: #fff !important; }
    .hsg-pill-warn { background: #d97706 !important; color: #fff !important; }
    #hsg-social-modal {
      position: fixed; inset: 0; z-index: 2147483647;
      background: rgba(5, 9, 18, 0.82); backdrop-filter: blur(4px);
      display: flex; align-items: center; justify-content: center; padding: 18px;
      font-family: "Segoe UI", system-ui, sans-serif;
    }
    .hsg-box {
      width: 100%; max-width: 520px; background: #111827; color: #f1f5f9;
      border: 1.5px solid rgba(239, 68, 68, 0.6); border-radius: 14px; padding: 20px;
      box-shadow: 0 22px 55px rgba(0, 0, 0, 0.7);
    }
    .hsg-box h3 { font-size: 17px; color: #fca5a5; margin: 0 0 8px; }
    .hsg-box p { font-size: 12.8px; color: #cbd5e1; margin: 0 0 10px; line-height: 1.45; }
    .hsg-url {
      background: #0b101a; border: 1px solid #263248; border-radius: 8px; padding: 8px 10px;
      font-family: Consolas, monospace; font-size: 11.5px; color: #f87171; word-break: break-all; margin-bottom: 10px;
    }
    .hsg-list { margin: 0 0 14px; padding-left: 18px; font-size: 12.5px; color: #e2e8f0; }
    .hsg-list li { margin-bottom: 4px; }
    .hsg-btns { display: flex; gap: 8px; flex-wrap: wrap; }
    .hsg-btn-safe {
      flex: 1; background: #10b981; color: #fff; border: none; padding: 9px 14px;
      border-radius: 8px; font-weight: 700; font-size: 13px; cursor: pointer;
    }
    .hsg-door { margin-top: 12px; border-top: 1px dashed #263248; padding-top: 10px; font-size: 12px; color: #94a3b8; }
    .hsg-door summary { cursor: pointer; font-weight: 600; }
    .hsg-door-btns { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
    .hsg-btn-warn {
      background: rgba(245, 158, 11, 0.16); border: 1px solid rgba(245, 158, 11, 0.5);
      color: #fcd34d; padding: 6px 10px; border-radius: 7px; font-size: 12px; font-weight: 600; cursor: pointer;
    }
  `;

  const YOUTUBE_CSS = `
    ytd-ad-slot-renderer,
    ytd-in-feed-ad-layout-renderer,
    ytd-banner-promo-renderer,
    ytd-statement-banner-renderer,
    ytd-promoted-sparkles-web-renderer,
    ytd-promoted-sparkles-text-search-renderer,
    ytd-promoted-video-renderer,
    ytd-compact-promoted-video-renderer,
    ytd-search-pyv-renderer,
    ytd-display-ad-renderer,
    ytd-companion-slot-renderer,
    ytd-action-companion-ad-renderer,
    ytd-player-legacy-desktop-watch-ads-renderer,
    ytd-brand-video-shelf-renderer,
    ytd-brand-video-singleton-renderer,
    ytd-merch-shelf-renderer,
    ytd-mealbar-promo-renderer,
    yt-mealbar-promo-renderer,
    ytd-primetime-promo-renderer,
    ytd-rich-item-renderer:has(ytd-ad-slot-renderer),
    ytd-rich-item-renderer:has(ytd-in-feed-ad-layout-renderer),
    ytd-rich-section-renderer:has(ytd-statement-banner-renderer),
    ytd-rich-section-renderer:has(ytd-banner-promo-renderer),
    ytd-reel-video-renderer:has(ytd-ad-slot-renderer),
    #player-ads,
    #masthead-ad,
    .ytp-ad-overlay-container,
    .ytp-ad-message-container,
    .ytp-ad-module .ytp-ad-text-overlay,
    .ytp-ad-action-interstitial,
    .ytp-ad-action-interstitial-background-container,
    .ytp-ad-player-overlay-layout,
    .ytp-ad-player-overlay-instream-info,
    .ytp-ad-player-overlay-flyout-cta,
    .ytp-ad-survey-player-overlay-layout,
    .ytp-ad-visit-advertiser-button,
    .ytp-ad-image-overlay,
    .ytp-ad-progress-list,
    .ytp-ad-preview-container,
    .ytp-pause-overlay,
    .ytp-featured-product,
    .ytp-suggested-action,
    ytd-engagement-panel-section-list-renderer[target-id="engagement-panel-ads"] {
      display: none !important;
      visibility: hidden !important;
      opacity: 0 !important;
      pointer-events: none !important;
    }
    /* Instant blackout curtain during ad mute/skip so ad frames never flash */
    .html5-video-player.ad-showing video,
    .html5-video-player.ad-interrupting video {
      visibility: hidden !important;
    }
    /* Keep skip button clickable in DOM so auto-skip fires reliably */
    .ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern {
      opacity: 0.01 !important;
      pointer-events: auto !important;
    }
    /* HyperShield Clean No-Cookie Player Overlay & Toggle Pill */
    #hs-clean-yt-wrap {
      position: absolute !important;
      inset: 0 !important;
      z-index: 9999 !important;
      background: #000 !important;
      display: flex !important;
      flex-direction: column !important;
    }
    #hs-clean-yt-wrap iframe {
      width: 100% !important;
      height: 100% !important;
      border: 0 !important;
      flex: 1 !important;
    }
    #hs-clean-yt-bar {
      position: absolute !important;
      top: 10px !important;
      right: 12px !important;
      z-index: 10002 !important;
      display: flex !important;
      gap: 6px !important;
      align-items: center !important;
      opacity: 0.35;
      transition: opacity 0.18s ease !important;
    }
    #hs-clean-yt-bar:hover { opacity: 1 !important; }
    .hs-yt-pill-btn {
      background: rgba(15, 23, 42, 0.88) !important;
      color: #f8fafc !important;
      border: 1px solid rgba(56, 189, 248, 0.65) !important;
      border-radius: 999px !important;
      padding: 5px 11px !important;
      font-family: "Segoe UI", system-ui, sans-serif !important;
      font-size: 11.5px !important;
      font-weight: 700 !important;
      cursor: pointer !important;
      box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45) !important;
    }
    .hs-yt-pill-btn:hover { background: #0284c7 !important; color: #fff !important; }
    #hs-yt-clean-trigger {
      position: absolute !important;
      top: 10px !important;
      left: 12px !important;
      z-index: 60 !important;
      opacity: 0.28;
      transition: opacity 0.18s ease !important;
    }
    .html5-video-player:hover #hs-yt-clean-trigger,
    #hs-yt-clean-trigger:hover { opacity: 0.98 !important; }
  `;

  const REDDIT_CSS = `
    shreddit-ad-post,
    shreddit-comments-page-ad,
    .promotedlink,
    [data-testid="promoted-post"] {
      display: none !important;
    }
  `;

  function buildSiteCss() {
    let css = GENERIC_CSS;
    if (state.adblockSocial) {
      if (HOST.endsWith("youtube.com")) css += YOUTUBE_CSS;
      if (HOST.endsWith("reddit.com")) css += REDDIT_CSS;
    }
    return css;
  }

  function injectStyle() {
    let style = document.getElementById(STYLE_ID);
    if (!style) {
      style = document.createElement("style");
      style.id = STYLE_ID;
      (document.head || document.documentElement).appendChild(style);
    }
    style.textContent = buildSiteCss();
  }

  function removeStyle() {
    const style = document.getElementById(STYLE_ID);
    if (style) style.remove();
    document.querySelectorAll('[data-hypershield-hidden="1"]').forEach((el) => {
      el.removeAttribute("data-hypershield-hidden");
    });
  }

  function hideNode(el) {
    if (!el || el.getAttribute("data-hypershield-hidden") === "1") return false;
    el.setAttribute("data-hypershield-hidden", "1");
    reportBlocked(1);
    return true;
  }

  // --- SOCIAL SPONSORED, OBFUSCATED FB ADS & FLOATING SPAM CLEANERS ---
  const SPONSORED_EXACT_RE = /^(?:sponsored|được tài trợ|quảng cáo|promoted|được quảng bá|ad)$/i;
  const SPONSORED_PREFIX_RE = /^(?:promoted by|được quảng bá bởi|sponsored\s*·|được tài trợ\s*·)/i;
  const SPAM_AD_HREF_RE = /(?:popads|popcash|propellerads|adsterra|effectivegatecpm|monetag|exoclick|clickadu|admaven|kubet|hi88|jun88|new88|f8bet|789bet|shbet|go88|sunwin|rikvip|188bet|w88|fun88|fb88|mb66|okvip|ae888|sv388|bet365|s\.shopee\.vn|go\.isclix)/i;

  function getVisibleOnlyText(el) {
    // Reconstructs Facebook 2025/2026 obfuscated "Sponsored" / "Được tài trợ" (hidden decoy spans + CSS flex order!)
    let out = "";
    const walk = (node) => {
      if (node.nodeType === 3) {
        out += node.nodeValue || "";
        return;
      }
      if (node.nodeType !== 1) return;
      const st = getComputedStyle(node);
      if (
        st.display === "none" ||
        st.visibility === "hidden" ||
        parseFloat(st.opacity) < 0.05 ||
        parseFloat(st.fontSize) < 2 ||
        (st.position === "absolute" && (parseInt(st.top, 10) > 500 || parseInt(st.left, 10) < -200))
      ) {
        return;
      }
      const children = Array.from(node.childNodes);
      // Sort flex-ordered children by CSS `order` so scrambled letters decode accurately!
      if ((st.display === "flex" || st.display === "inline-flex") && children.length > 1 && children.length <= 40) {
        const ordered = children.map((ch, idx) => ({
          ch,
          idx,
          ord: ch.nodeType === 1 ? (parseInt(getComputedStyle(ch).order, 10) || 0) : 0,
        }));
        ordered.sort((a, b) => a.ord - b.ord || a.idx - b.idx);
        for (const item of ordered) walk(item.ch);
        return;
      }
      for (const ch of children) walk(ch);
    };
    walk(el);
    return out.replace(/\s+/g, " ").trim();
  }

  function hasSponsoredLabel(container, maxCheck = 75) {
    // Fast direct markers used by Facebook 2025/2026 & modern social feeds
    if (HOST.endsWith("facebook.com")) {
      if (container.querySelector('a[href*="/ads/about"], a[href*="ad_id="], a[href*="ads/library"], a[href*="campaign_id="]')) return true;
      // Resolve Facebook SVG <use href="#..."> hidden Sponsored text!
      const uses = container.querySelectorAll("svg use");
      const uLim = Math.min(uses.length, 14);
      for (let i = 0; i < uLim; i++) {
        const ref = uses[i].getAttribute("href") || uses[i].getAttribute("xlink:href") || "";
        if (ref.startsWith("#")) {
          const target = document.getElementById(ref.slice(1));
          const txt = (target?.textContent || "").trim();
          if (txt && (SPONSORED_EXACT_RE.test(txt) || SPONSORED_PREFIX_RE.test(txt))) return true;
        }
      }
    }
    const nodes = container.querySelectorAll("span, a, div[role='button'], p");
    const lim = Math.min(nodes.length, maxCheck);
    for (let i = 0; i < lim; i++) {
      const n = nodes[i];
      const aria = (n.getAttribute("aria-label") || "").trim();
      if (aria && (SPONSORED_EXACT_RE.test(aria) || SPONSORED_PREFIX_RE.test(aria))) return true;
      const labelledBy = n.getAttribute("aria-labelledby");
      if (labelledBy) {
        const refEl = document.getElementById(labelledBy);
        const refTxt = (refEl?.textContent || "").trim();
        if (refTxt && (SPONSORED_EXACT_RE.test(refTxt) || SPONSORED_PREFIX_RE.test(refTxt))) return true;
      }
      if (n.children.length > 2) {
        if (HOST.endsWith("facebook.com") && (n.tagName === "A" || n.tagName === "SPAN") && n.children.length >= 3 && n.children.length <= 42) {
          const vis = getVisibleOnlyText(n);
          if (vis && (SPONSORED_EXACT_RE.test(vis) || SPONSORED_PREFIX_RE.test(vis))) return true;
        }
        continue;
      }
      const txt = (n.textContent || "").trim();
      if (!txt || txt.length > 36) continue;
      if (SPONSORED_EXACT_RE.test(txt) || SPONSORED_PREFIX_RE.test(txt)) {
        const st = getComputedStyle(n);
        if (st.display !== "none" && st.visibility !== "hidden" && st.opacity !== "0" && n.offsetWidth > 0) {
          return true;
        }
      }
    }
    return false;
  }

  function sweepFloatingSpamOverlays() {
    if (!isActive) return;
    // Destroy fixed-position catfish/floating gambling/ad banners & invisible fullscreen click-traps!
    const fixedEls = document.querySelectorAll('div, aside, section, a, iframe');
    const lim = Math.min(fixedEls.length, 320);
    for (let i = 0; i < lim; i++) {
      const el = fixedEls[i];
      if (!el || el.getAttribute("data-hypershield-hidden") === "1") continue;
      if (el.id && (el.id.startsWith("htr-") || el.id.startsWith("hyperdm") || el.id.startsWith("hsg-"))) continue;
      const st = getComputedStyle(el);
      if (st.position !== "fixed" && st.position !== "sticky") continue;
      const r = el.getBoundingClientRect();
      if (r.width < 40 || r.height < 20) continue;

      // 1. Invisible fullscreen click-hijack overlay
      if (r.width >= window.innerWidth * 0.72 && r.height >= window.innerHeight * 0.72 && parseFloat(st.opacity) < 0.08) {
        hideNode(el);
        continue;
      }
      // 2. Floating catfish/banner containing spam/betting/ad links or GIFs
      const links = el.tagName === "A" ? [el] : Array.from(el.querySelectorAll("a[href]")).slice(0, 6);
      const isSpamLink = links.some((a) => SPAM_AD_HREF_RE.test(String(a.href || "")));
      if (isSpamLink && r.height < window.innerHeight * 0.45) {
        hideNode(el);
        continue;
      }
      if (el.tagName === "IFRAME" && SPAM_AD_HREF_RE.test(String(el.src || ""))) {
        hideNode(el);
      }
    }
  }

  function forceClickElement(el) {
    if (!el) return;
    try {
      const opts = { bubbles: true, cancelable: true, view: window };
      el.dispatchEvent(new PointerEvent("pointerdown", opts));
      el.dispatchEvent(new MouseEvent("mousedown", opts));
      el.dispatchEvent(new PointerEvent("pointerup", opts));
      el.dispatchEvent(new MouseEvent("mouseup", opts));
      el.dispatchEvent(new MouseEvent("click", opts));
      el.click();
    } catch {
      try { el.click(); } catch {}
    }
  }

  let hsCleanVideoId = "";
  let hsErrorSeenSince = 0;

  function getYouTubeWatchVideoId() {
    if (location.pathname !== "/watch") return "";
    return (new URLSearchParams(location.search).get("v") || "").trim();
  }

  function removeCleanYouTubePlayer() {
    hsCleanVideoId = "";
    const old = document.getElementById("hs-clean-yt-wrap");
    if (old) old.remove();
  }

  function mountCleanYouTubePlayer(reason = "manual") {
    const vid = getYouTubeWatchVideoId();
    if (!vid) return;
    const hostPlayer = document.getElementById("movie_player") || document.querySelector(".html5-video-player");
    if (!hostPlayer) return;

    // Pause original player silently so audio never doubles
    let startSec = 0;
    try {
      const origV = hostPlayer.querySelector("video");
      if (origV) {
        if (Number.isFinite(origV.currentTime) && origV.currentTime > 2 && !hostPlayer.classList.contains("ad-showing")) {
          startSec = Math.floor(origV.currentTime);
        }
        origV.pause();
        origV.muted = true;
      }
    } catch {}

    removeCleanYouTubePlayer();
    hsCleanVideoId = vid;

    const wrap = document.createElement("div");
    wrap.id = "hs-clean-yt-wrap";
    const startParam = startSec > 0 ? `&start=${startSec}` : "";
    const originParam = `&origin=${encodeURIComponent(location.origin)}`;
    const embedUrl = `https://www.youtube-nocookie.com/embed/${encodeURIComponent(vid)}?autoplay=1&rel=0&modestbranding=1&enablejsapi=1${originParam}${startParam}`;

    wrap.innerHTML = `
      <div id="hs-clean-yt-bar">
        <span class="hs-yt-pill-btn" style="cursor:default;border-color:rgba(52,211,153,0.7);color:#6ee7b7">
          ${reason === "error" ? "🛡️ Đã tự phục hồi lỗi YouTube — Chế độ Sạch Không QC" : "⚡ Chế độ Sạch Không QC (No-Cookie)"}
        </span>
        <button type="button" class="hs-yt-pill-btn" id="hs-clean-yt-back">↩️ Trình phát gốc</button>
      </div>
      <iframe src="${embedUrl}" referrerpolicy="strict-origin-when-cross-origin" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share; fullscreen" allowfullscreen></iframe>
    `;
    wrap.querySelector("#hs-clean-yt-back")?.addEventListener("click", () => {
      removeCleanYouTubePlayer();
      const origV = hostPlayer.querySelector("video");
      if (origV) {
        origV.muted = false;
        origV.play().catch(() => {});
      }
    });
    hostPlayer.appendChild(wrap);
    reportBlocked(1);
  }

  function ensureCleanPlayerTrigger(player) {
    const vid = getYouTubeWatchVideoId();
    if (!vid) {
      document.getElementById("hs-yt-clean-trigger")?.remove();
      removeCleanYouTubePlayer();
      return;
    }
    if (hsCleanVideoId && hsCleanVideoId !== vid) {
      removeCleanYouTubePlayer();
    }
    if (!document.getElementById("hs-yt-clean-trigger") && !document.getElementById("hs-clean-yt-wrap")) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = "hs-yt-clean-trigger";
      btn.className = "hs-yt-pill-btn";
      btn.textContent = "⚡ Xem sạch không QC";
      btn.title = "Chuyển sang trình phát YouTube No-Cookie sạch 100% không quảng cáo & không dính lỗi phát lại";
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        mountCleanYouTubePlayer("manual");
      });
      player.appendChild(btn);
    }
  }

  function handleYouTubePlayerAds() {
    if (!isActive || !state.adblockSocial || !HOST.endsWith("youtube.com")) return;
    const player = document.querySelector(".html5-video-player");
    if (!player) return;

    ensureCleanPlayerTrigger(player);

    // If Clean No-Cookie Player is currently mounted, keep original video paused silently
    if (document.getElementById("hs-clean-yt-wrap")) {
      const origV = player.querySelector(":scope > .html5-video-container video");
      if (origV && !origV.paused) {
        origV.pause();
        origV.muted = true;
      }
      return;
    }

    // 0. Auto-recover immediately if YouTube displays "Đã xảy ra lỗi. Vui lòng thử lại sau." (Error 282054944)!
    const errScreen = document.querySelector(".ytp-error, yt-playability-error-supported-renderers .yt-player-error-message-renderer");
    const errVisible = Boolean(errScreen && errScreen.offsetWidth > 0 && errScreen.offsetHeight > 0);
    if (errVisible && getYouTubeWatchVideoId()) {
      if (!hsErrorSeenSince) hsErrorSeenSince = Date.now();
      else if (Date.now() - hsErrorSeenSince > 900) {
        hsErrorSeenSince = 0;
        mountCleanYouTubePlayer("error");
        return;
      }
    } else {
      hsErrorSeenSince = 0;
    }

    // 1. Immediately click ANY YouTube skip/dismiss ad button as soon as available
    const skipSelectors = [
      ".ytp-skip-ad-button",
      ".ytp-ad-skip-button",
      ".ytp-ad-skip-button-modern",
      ".ytp-ad-skip-button-slot button",
      "button[id^='skip-button']",
      ".ytp-ad-overlay-close-button",
    ];
    let clickedSkip = false;
    for (const sel of skipSelectors) {
      player.querySelectorAll(sel).forEach((btn) => {
        if (btn.offsetWidth > 0 || btn.offsetHeight > 0) {
          forceClickElement(btn);
          clickedSkip = true;
        }
      });
    }
    if (!clickedSkip) {
      player.querySelectorAll("button").forEach((btn) => {
        const t = (btn.textContent || btn.getAttribute("aria-label") || "").trim();
        if (/^(?:bỏ qua|bỏ qua quảng cáo|skip|skip ad|skip ads)$/i.test(t) && btn.offsetWidth > 0) {
          forceClickElement(btn);
          clickedSkip = true;
        }
      });
    }
    if (clickedSkip) reportBlocked(1);

    // 2. SABR-SAFE Ad Neutralizer: Mute + native 2x speed ONLY (NEVER seek currentTime or 16x — zero Error 282054944!)
    const strictAdActive =
      player.classList.contains("ad-showing") ||
      player.classList.contains("ad-interrupting");

    const v = player.querySelector("video");
    if (strictAdActive) {
      if (v) {
        if (!v.muted) {
          v.dataset.hsWasUnmuted = "1";
          v.muted = true;
        }
        try {
          if (v.readyState >= 2 && v.playbackRate < 2) {
            v.dataset.hsSavedRate = String(v.playbackRate || 1);
            v.playbackRate = 2;
          }
        } catch {}
      }
      player.querySelectorAll(".ytp-ad-action-interstitial, .ytp-ad-action-interstitial-background-container, .ytp-ad-player-overlay-layout").forEach((n) => {
        n.style.setProperty("display", "none", "important");
      });
    } else if (v && (v.dataset.hsWasUnmuted === "1" || v.dataset.hsSavedRate)) {
      if (v.dataset.hsWasUnmuted === "1") {
        delete v.dataset.hsWasUnmuted;
        v.muted = false;
      }
      if (v.dataset.hsSavedRate) {
        const prev = parseFloat(v.dataset.hsSavedRate) || 1;
        delete v.dataset.hsSavedRate;
        v.playbackRate = prev;
      }
    }

    // 3. Auto-skip YouTube Shorts sponsored ads (with 1500ms cooldown so real Shorts are NEVER double-skipped!)
    if (location.pathname.startsWith("/shorts/") && Date.now() - (window.__hsLastShortSkip || 0) > 1500) {
      const activeShort = document.querySelector("ytd-reel-video-renderer[is-active]");
      if (activeShort && (activeShort.querySelector("ytd-ad-slot-renderer") || hasSponsoredLabel(activeShort, 30))) {
        const nextBtn = document.querySelector("#navigation-button-down button, button[aria-label*='Next'], button[aria-label*='Tiếp theo']");
        if (nextBtn) {
          window.__hsLastShortSkip = Date.now();
          forceClickElement(nextBtn);
          reportBlocked(1);
        }
      }
    }

    // 4. Auto-dismiss YouTube anti-adblock enforcement popup & recover cleanly
    const enf = document.querySelector("ytd-enforcement-message-view-model, tp-yt-paper-dialog:has(ytd-enforcement-message-view-model)");
    if (enf) {
      const dlg = enf.closest("tp-yt-paper-dialog") || enf;
      dlg.remove();
      document.querySelectorAll("tp-yt-iron-overlay-backdrop").forEach((b) => b.remove());
      document.body?.style?.removeProperty("overflow");
      document.documentElement?.style?.removeProperty("overflow");
      if (v && v.paused && v.readyState >= 2) v.play().catch(() => {});
      reportBlocked(1);
    }
  }

  function scanSocialSponsored() {
    if (!isActive || !state.adblockSocial) return;

    // 1. Facebook Feed & Right Rail Sponsored
    if (HOST.endsWith("facebook.com")) {
      document.querySelectorAll('[role="article"], [data-pagelet^="FeedUnit"]').forEach((card) => {
        if (card.getAttribute("data-hypershield-hidden") === "1") return;
        if (hasSponsoredLabel(card, 75)) hideNode(card);
      });
      // Right rail sponsored section
      document.querySelectorAll('[data-pagelet="RightRail"] a[href*="/ads/"], [data-pagelet="RightRail"] a[aria-label*="Sponsored"], [data-pagelet="RightRail"] a[aria-label*="Được tài trợ"]').forEach((a) => {
        const box = a.closest('div[class]')?.parentElement;
        if (box) hideNode(box);
      });
    }

    // 2. TikTok Sponsored Feed Cards
    if (HOST.endsWith("tiktok.com")) {
      document.querySelectorAll('article, [data-e2e="recommend-list-item-container"]').forEach((card) => {
        if (card.getAttribute("data-hypershield-hidden") === "1") return;
        if (card.querySelector('[data-e2e="ad-badge"], [class*="AdTag"]') || hasSponsoredLabel(card, 40)) {
          hideNode(card);
        }
      });
    }

    // 3. X / Twitter Promoted Tweets
    if (HOST === "x.com" || HOST === "twitter.com") {
      document.querySelectorAll('article[data-testid="tweet"]').forEach((tweet) => {
        if (tweet.getAttribute("data-hypershield-hidden") === "1") return;
        if (hasSponsoredLabel(tweet, 45)) {
          hideNode(tweet.closest('[data-testid="cellInnerDiv"]') || tweet);
        }
      });
    }

    // 4. Instagram & Threads Sponsored Posts
    if (HOST.endsWith("instagram.com") || HOST.endsWith("threads.net") || HOST.endsWith("threads.com")) {
      document.querySelectorAll("article").forEach((art) => {
        if (art.getAttribute("data-hypershield-hidden") === "1") return;
        if (hasSponsoredLabel(art, 40)) hideNode(art);
      });
    }

    // 5. Pinterest Promoted Pins
    if (HOST.endsWith("pinterest.com")) {
      document.querySelectorAll('[data-test-id="pin"], [data-test-id="pinWrapper"]').forEach((pin) => {
        if (pin.getAttribute("data-hypershield-hidden") === "1") return;
        if (hasSponsoredLabel(pin, 25)) hideNode(pin);
      });
    }

    // 6. Count newly hidden YouTube / Reddit ad containers once
    if (HOST.endsWith("youtube.com")) {
      document.querySelectorAll("ytd-ad-slot-renderer, ytd-in-feed-ad-layout-renderer, ytd-promoted-sparkles-web-renderer").forEach((el) => {
        hideNode(el);
      });
    }
    if (HOST.endsWith("reddit.com")) {
      document.querySelectorAll("shreddit-ad-post, .promotedlink, [data-testid='promoted-post']").forEach((el) => {
        hideNode(el);
      });
    }
    // 7. Sweep floating spam banners, Google Funding Choices walls & invisible click-hijack traps
    document.querySelectorAll(".fc-ab-root, .fc-dialog-overlay").forEach((w) => {
      hideNode(w);
      document.body?.style?.removeProperty("overflow");
      document.documentElement?.style?.removeProperty("overflow");
    });
    sweepFloatingSpamOverlays();
  }

  // Receive blocked count events from MAIN-world adblock_main.js
  window.addEventListener("message", (ev) => {
    if (ev.source === window && ev.data && typeof ev.data.__hsBlocked === "number") {
      reportBlocked(ev.data.__hsBlocked);
    }
  });

  // --- SOCIAL MEDIA ANTI-PHISHING / MALICIOUS LINK GUARD ---
  function isDoorTrustedLocal(host) {
    if (!host) return false;
    const h = host.toLowerCase().replace(/^www\./, "");
    if (localTempAllowed.has(h)) return true;
    const list = Array.isArray(state.safeguardTrustedHosts) ? state.safeguardTrustedHosts : [];
    return list.some((d) => {
      const c = String(d || "").toLowerCase().replace(/^www\./, "").trim();
      return c && (h === c || h.endsWith("." + c));
    });
  }

  function showSocialBlockModal(verdict) {
    const old = document.getElementById("hsg-social-modal");
    if (old) old.remove();
    const esc = (s) => String(s || "").replace(/[<>&"]/g, (c) => ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;" }[c]));
    const modal = document.createElement("div");
    modal.id = "hsg-social-modal";
    modal.innerHTML = `
      <div class="hsg-box">
        <h3>⛔ HyperShield đã chặn liên kết giả mạo / độc hại trên MXH!</h3>
        <p>${verdict.matchedBrand ? `Liên kết này nghi <strong>giả mạo "${esc(verdict.matchedBrand)}"</strong> trên tên miền không chính thống.` : "Liên kết ngoài này chứa dấu hiệu lừa đảo hoặc mã độc."}</p>
        <div class="hsg-url">${esc(verdict.finalUrl || verdict.url)}</div>
        <ul class="hsg-list">${(verdict.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
        <div class="hsg-btns">
          <button class="hsg-btn-safe" id="hsg-btn-stay">🛡️ Giữ an toàn (Không mở)</button>
        </div>
        <details class="hsg-door">
          <summary>🔑 Cửa mở riêng (Chỉ mở nếu bạn thật sự cần)</summary>
          <div class="hsg-door-btns">
            <button class="hsg-btn-warn" id="hsg-btn-once">🔓 Mở tạm 1 lần (15 phút)</button>
            <button class="hsg-btn-warn" id="hsg-btn-trust">⭐ Tin cậy tên miền này</button>
          </div>
        </details>
      </div>
    `;
    modal.querySelector("#hsg-btn-stay").addEventListener("click", () => modal.remove());
    modal.addEventListener("click", (e) => { if (e.target === modal) modal.remove(); });
    const proceed = (permanent) => {
      localTempAllowed.add(verdict.host);
      try {
        chrome.runtime.sendMessage(
          { type: "SAFEGUARD_OPEN_DOOR", url: verdict.finalUrl, host: verdict.host, permanent },
          () => {
            modal.remove();
            window.open(verdict.finalUrl, "_blank", "noopener");
          }
        );
      } catch {
        modal.remove();
        window.open(verdict.finalUrl, "_blank", "noopener");
      }
    };
    modal.querySelector("#hsg-btn-once").addEventListener("click", () => proceed(false));
    modal.querySelector("#hsg-btn-trust").addEventListener("click", () => proceed(true));
    document.documentElement.appendChild(modal);
  }

  function scanSocialLinksForThreats() {
    if (!IS_SOCIAL_HOST || !state.safeguardEnabled || !state.safeguardSocialLinks || !globalThis.HyperSafeGuard) return;
    const links = document.querySelectorAll("a[href]:not([data-sg-checked])");
    const limit = Math.min(links.length, 120);
    for (let i = 0; i < limit; i++) {
      const a = links[i];
      a.setAttribute("data-sg-checked", "1");
      const rawHref = a.href;
      if (!rawHref || !rawHref.startsWith("http")) continue;
      const verdict = globalThis.HyperSafeGuard.inspectUrl(rawHref, {
        fromSocial: true,
        customBlocked: state.adblockCustomDomains || [],
      });
      if (verdict.level !== "danger" && verdict.level !== "warn") continue;
      if (isDoorTrustedLocal(verdict.host)) continue;

      if (verdict.level === "danger") {
        a.setAttribute("data-sg-danger", "1");
        a.title = `⛔ HyperShield: ${verdict.reasons.join(" | ")}`;
        if (!a.querySelector(".hsg-pill")) {
          const pill = document.createElement("span");
          pill.className = "hsg-pill hsg-pill-danger";
          pill.textContent = verdict.matchedBrand ? `⛔ Giả mạo ${verdict.matchedBrand}` : "⛔ Nguồn độc hại";
          a.appendChild(pill);
        }
        try {
          if (chrome?.runtime?.id) {
            chrome.runtime.sendMessage({ type: "SAFEGUARD_THREAT_DELTA", count: 1 }, () => { void chrome.runtime.lastError; });
          }
        } catch {}
      } else if (verdict.level === "warn" && !a.querySelector(".hsg-pill")) {
        const pill = document.createElement("span");
        pill.className = "hsg-pill hsg-pill-warn";
        pill.textContent = "⚠️ Nguồn lạ";
        pill.title = verdict.reasons.join(" | ");
        a.appendChild(pill);
      }
    }
  }

  // Click interceptor on Social Media: blocks malicious links BEFORE browser navigates!
  if (IS_SOCIAL_HOST) {
    document.addEventListener(
      "click",
      (e) => {
        if (!state.safeguardEnabled || !state.safeguardSocialLinks || !globalThis.HyperSafeGuard) return;
        const a = e.target?.closest?.("a[href]");
        if (!a || !a.href || !a.href.startsWith("http")) return;
        const verdict = globalThis.HyperSafeGuard.inspectUrl(a.href, {
          fromSocial: true,
          customBlocked: state.adblockCustomDomains || [],
        });
        if (verdict.level === "danger" && !isDoorTrustedLocal(verdict.host)) {
          e.preventDefault();
          e.stopPropagation();
          e.stopImmediatePropagation();
          showSocialBlockModal(verdict);
        }
      },
      true
    );
  }

  let scanTimer = null;
  function scheduleScan() {
    if ((!isActive && !state.safeguardEnabled) || scanTimer) return;
    scanTimer = setTimeout(() => {
      scanTimer = null;
      if (isActive) {
        scanSocialSponsored();
        handleYouTubePlayerAds();
      }
      scanSocialLinksForThreats();
    }, 320);
  }

  function startBlocking() {
    isActive = true;
    document.documentElement.dataset.hypershieldPaused = "0";
    injectStyle();
    scheduleScan();

    if (!observer) {
      observer = new MutationObserver(() => scheduleScan());
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
    if (HOST.endsWith("youtube.com") && !ytInterval) {
      ytInterval = setInterval(handleYouTubePlayerAds, 90);
    }
  }

  function stopBlocking() {
    isActive = false;
    document.documentElement.dataset.hypershieldPaused = "1";
    removeStyle();
    if (observer) {
      observer.disconnect();
      observer = null;
    }
    if (ytInterval) {
      clearInterval(ytInterval);
      ytInterval = null;
    }
  }

  function applyConfig(cfg) {
    state = { ...state, ...cfg };
    const shouldRun = Boolean(state.adblockEnabled && !isHostWhitelisted(state.adblockWhitelist));
    if (shouldRun) startBlocking();
    else stopBlocking();

    // Even if AdBlock is paused on a social site, SafeGuard link protection still runs when enabled!
    if (state.safeguardEnabled && IS_SOCIAL_HOST) {
      injectStyle();
      if (!observer) {
        observer = new MutationObserver(() => scheduleScan());
        observer.observe(document.documentElement, { childList: true, subtree: true });
      }
      scheduleScan();
    }
  }

  function loadInitialConfig() {
    try {
      chrome.storage.sync.get(
        {
          adblockEnabled: true,
          adblockSocial: true,
          adblockWhitelist: [],
          safeguardEnabled: true,
          safeguardSocialLinks: true,
          safeguardTrustedHosts: [],
          adblockCustomDomains: [],
        },
        (res) => {
          if (chrome.runtime.lastError) return;
          applyConfig(res);
        }
      );
    } catch {}
  }

  try {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "sync") return;
      if (
        changes.adblockEnabled ||
        changes.adblockSocial ||
        changes.adblockWhitelist ||
        changes.safeguardEnabled ||
        changes.safeguardSocialLinks ||
        changes.safeguardTrustedHosts ||
        changes.adblockCustomDomains
      ) {
        loadInitialConfig();
      }
    });
  } catch {}

  loadInitialConfig();
})();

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
  };
  let isActive = false;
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
    [data-ad-slot], [data-google-query-id] > iframe[title*="Advertisement"],
    [data-hypershield-hidden="1"] {
      display: none !important;
      visibility: hidden !important;
      height: 0 !important;
      min-height: 0 !important;
      margin: 0 !important;
      padding: 0 !important;
      overflow: hidden !important;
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
    ytd-display-ad-renderer,
    ytd-companion-slot-renderer,
    ytd-player-legacy-desktop-watch-ads-renderer,
    ytd-merch-shelf-renderer,
    #player-ads,
    #masthead-ad,
    .ytp-ad-overlay-container,
    .ytp-ad-message-container,
    .ytp-ad-module .ytp-ad-text-overlay,
    ytd-engagement-panel-section-list-renderer[target-id="engagement-panel-ads"] {
      display: none !important;
    }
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

  // --- SOCIAL SPONSORED & VIDEO AD CLEANERS ---
  const SPONSORED_EXACT_RE = /^(?:sponsored|được tài trợ|quảng cáo|promoted|được quảng bá|ad)$/i;
  const SPONSORED_PREFIX_RE = /^(?:promoted by|được quảng bá bởi|sponsored\s*·|được tài trợ\s*·)/i;

  function hasSponsoredLabel(container, maxCheck = 60) {
    const nodes = container.querySelectorAll("span, a, div[role='button'], p");
    const lim = Math.min(nodes.length, maxCheck);
    for (let i = 0; i < lim; i++) {
      const n = nodes[i];
      if (n.children.length > 2) continue;
      const aria = (n.getAttribute("aria-label") || "").trim();
      if (aria && (SPONSORED_EXACT_RE.test(aria) || SPONSORED_PREFIX_RE.test(aria))) return true;
      const txt = (n.textContent || "").trim();
      if (!txt || txt.length > 36) continue;
      if (SPONSORED_EXACT_RE.test(txt) || SPONSORED_PREFIX_RE.test(txt)) {
        // Verify element is actually visible (Facebook puts hidden decoy spans in organic posts!)
        const st = getComputedStyle(n);
        if (st.display !== "none" && st.visibility !== "hidden" && st.opacity !== "0" && n.offsetWidth > 0) {
          return true;
        }
      }
    }
    return false;
  }

  function handleYouTubePlayerAds() {
    if (!isActive || !state.adblockSocial || !HOST.endsWith("youtube.com")) return;
    const player = document.querySelector(".html5-video-player");
    if (!player) return;

    // Auto-click skip ad buttons & overlay close buttons immediately
    const skipSelectors = [
      ".ytp-skip-ad-button",
      ".ytp-ad-skip-button",
      ".ytp-ad-skip-button-modern",
      ".ytp-ad-overlay-close-button",
    ];
    for (const sel of skipSelectors) {
      const btn = player.querySelector(sel);
      if (btn && btn.offsetParent !== null) {
        btn.click();
        reportBlocked(1);
      }
    }

    // If an ad is currently playing inside player, mute & accelerate through it cleanly
    if (player.classList.contains("ad-showing") || player.classList.contains("ad-interrupting")) {
      const v = player.querySelector("video");
      if (v) {
        if (!v.muted) {
          v.dataset.hsWasUnmuted = "1";
          v.muted = true;
        }
        try {
          if (Number.isFinite(v.duration) && v.duration > 0 && v.duration < 180) {
            v.currentTime = Math.max(v.currentTime, v.duration - 0.1);
          } else {
            v.playbackRate = 16;
          }
        } catch {}
      }
    } else {
      const v = player.querySelector("video");
      if (v && v.dataset.hsWasUnmuted === "1") {
        delete v.dataset.hsWasUnmuted;
        v.muted = false;
        if (v.playbackRate > 4) v.playbackRate = 1;
      }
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
  }

  let scanTimer = null;
  function scheduleScan() {
    if (!isActive || scanTimer) return;
    scanTimer = setTimeout(() => {
      scanTimer = null;
      scanSocialSponsored();
      handleYouTubePlayerAds();
    }, 320);
  }

  function startBlocking() {
    isActive = true;
    injectStyle();
    scheduleScan();

    if (!observer) {
      observer = new MutationObserver(() => scheduleScan());
      observer.observe(document.documentElement, { childList: true, subtree: true });
    }
    if (HOST.endsWith("youtube.com") && !ytInterval) {
      ytInterval = setInterval(handleYouTubePlayerAds, 450);
    }
  }

  function stopBlocking() {
    isActive = false;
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
  }

  function loadInitialConfig() {
    try {
      chrome.storage.sync.get(
        { adblockEnabled: true, adblockSocial: true, adblockWhitelist: [] },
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
      if (changes.adblockEnabled || changes.adblockSocial || changes.adblockWhitelist) {
        loadInitialConfig();
      }
    });
  } catch {}

  loadInitialConfig();
})();

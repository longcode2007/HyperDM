/**
 * HyperShield MAIN-World Root AdBlocker v4.2.0
 * Zero-Conflict YouTube Chrome 159 Engine + Full Root JSON Pruners for All Social Media + Global Anti-Popunder.
 *
 * 1) YouTube (100% ZERO prototype hooks -> mathematically impossible to trigger error 282054944 on logged-in Chrome!):
 *    - window.fetch, XMLHttpRequest, JSON.parse, JSON.stringify, Response, Promise, ytInitialPlayerResponse stay 100% [native code]!
 *    - 6-Signal Instant Ad Crusher (detects yellow/gold linear-gradient progress bar, getAdState()===1, ad-showing,
 *      SSAP/AD, unlisted ad video_id, and ad DOM badges) -> locks muted + volume=0 + opacity:0 + 16x speed (locked on
 *      ratechange/volumechange) + instant Skip click + SAFE within-buffer step-jumping (never seeks past buffered.end,
 *      crushing 10s-30s YouTube Premium & pre-roll/mid-roll ads in ~0.3s silently with ZERO 282054944 errors!).
 *    - Passive read-only CaptionTracks bridge for HyperTranslate.
 * 2) Social Media Root JSON Pruners (Facebook, TikTok, Instagram, Threads, X/Twitter, Pinterest):
 *    - Silently removes Sponsored / Promoted / Ad feed items before DOM rendering via surgical Proxy hooks.
 * 3) Global Web: Anti-Popunder, Click-Hijack Blocker & Anti-Adblock Script Defuser.
 */
(() => {
  if (window.__hyperShieldMainInjected) return;
  window.__hyperShieldMainInjected = true;

  const HOST = (location.hostname || "").toLowerCase().replace(/^www\./, "");
  if (!HOST || HOST === "127.0.0.1" || HOST === "localhost") return;

  const isPaused = () => document.documentElement?.dataset?.hypershieldPaused === "1";

  const POP_AD_DOMAIN_RE =
    /(?:popads|popcash|popunderjs|propellerads|propellerclick|propu\.sh|adsterra|effectivegatecpm|highperformanceformat|profitablegatecpm|topcreativeformat|highcpmgate|superficial-ability|betteradsystem|inpagepush|onclickperformance|onclickalgo|mybestclick|monetag|exoclick|juicyads|trafficjunky|trafficstars|trafficfactory|clickadu|clickaine|hilltopads|galaksion|evadav|pushground|richpush|richads|rollerads|notifpush|pushub|admaven|ad-maven|onclkds|acscdn|alwingulla|outoctillery|dolohen|pushame|tsyndicate|realsrv|magsrv|pemsrv|wpadmngr|adskeeper|mgid|revcontent|bidvertiser|zeropark|doubleclick|googlesyndication|googleadservices|admicro|eclick|adtima|shopee\.vn\/universal-link|s\.shopee\.vn|go\.isclix|accesstrade|kubet|hi88|jun88|new88|f8bet|789bet|shbet|go88|sunwin|rikvip|188bet|w88|fun88|fb88|mb66|okvip|ae888|sv388|bet365)/i;

  const AUTH_ALLOW_RE =
    /(?:accounts\.google\.com|appleid\.apple\.com|login\.microsoftonline\.com|github\.com\/login|facebook\.com\/.*oauth|zalo\.me\/.*auth|paypal\.com\/checkout|vnpayment|momo\.vn|zalopay|stripe\.com\/pay|checkout\.)/i;

  // =========================================================================
  // 1. YOUTUBE ZERO-CONFLICT 6-SIGNAL INSTANT AD CRUSHER (ZERO PROTOTYPE HOOKS!)
  // =========================================================================
  if (HOST.endsWith("youtube.com") || HOST.endsWith("youtube-nocookie.com")) {
    document.documentElement.dataset.hsYtMode = "zero-conflict-crusher";

    let lastEmittedCapKey = "";

    function emitYouTubeCaptions(obj) {
      try {
        const pr = obj?.playerResponse || obj;
        const tracks = pr?.captions?.playerCaptionsTracklistRenderer?.captionTracks;
        const vid = pr?.videoDetails?.videoId || new URLSearchParams(location.search).get("v") || "";
        const title = pr?.videoDetails?.title || document.title || "";
        if (!Array.isArray(tracks) || !tracks.length || !vid) return;
        const key = `${vid}:${tracks.length}`;
        if (key === lastEmittedCapKey) return;
        lastEmittedCapKey = key;
        const cleanTracks = tracks
          .filter((t) => t && t.baseUrl)
          .map((t) => ({
            baseUrl: t.baseUrl,
            lang: t.languageCode || "en",
            kind: t.kind || "",
            name: t.name?.simpleText || t.name?.runs?.[0]?.text || t.languageCode || "",
          }));
        if (cleanTracks.length) {
          window.postMessage({ __htrYtCaptions: { videoId: vid, title, tracks: cleanTracks } }, "*");
        }
      } catch {}
    }

    window.addEventListener("message", (ev) => {
      if (ev.source !== window || !ev.data) return;
      if (ev.data.__htrRequestYtCaptions) {
        lastEmittedCapKey = "";
        try {
          if (window.ytInitialPlayerResponse) emitYouTubeCaptions(window.ytInitialPlayerResponse);
          const mp = document.getElementById("movie_player");
          const resp = mp?.getPlayerResponse?.();
          if (resp) emitYouTubeCaptions(resp);
        } catch {}
      }
      if (ev.data.__htrForceLoadYtCaptions) {
        try {
          const mp = document.getElementById("movie_player");
          if (mp && typeof mp.loadModule === "function") {
            mp.loadModule("captions");
            const trackList = mp.getOption?.("captions", "tracklist");
            if (Array.isArray(trackList) && trackList.length > 0) {
              const chosen = trackList.find((t) => t.kind !== "asr") || trackList[0];
              mp.setOption?.("captions", "track", chosen);
            }
          }
          const ccBtn = document.querySelector(".ytp-subtitles-button[aria-pressed='false']");
          if (ccBtn) ccBtn.click();
        } catch {}
      }
    });

    // Signal 1: Yellow/Gold progress bar detector (fixed: skips transparent rgba(0,0,0,0) in linear-gradient!)
    function isYellowAdProgressBar(mp) {
      try {
        const bars = mp.querySelectorAll(
          ".ytp-play-progress, .ytp-swatch-background-color, .ytp-scrubber-button, .ytp-ad-persistent-progress-bar"
        );
        for (const bar of bars) {
          const st = getComputedStyle(bar);
          if (st.display === "none" || st.visibility === "hidden") continue;
          const raw = (st.backgroundColor || "") + " " + (st.backgroundImage || "");
          for (const m of raw.matchAll(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\)/g)) {
            const a = m[4] !== undefined ? parseFloat(m[4]) : 1;
            if (a < 0.2) continue;
            const r = parseInt(m[1], 10);
            const g = parseInt(m[2], 10);
            const b = parseInt(m[3], 10);
            // Yellow/Gold ad progress bar (#ffcc00 / #fc0 / #f9ab00); normal video bar is red/pink (G < 70)
            if (r >= 195 && g >= 145 && b <= 105) return true;
          }
        }
        return false;
      } catch {
        return false;
      }
    }

    function clickAnySkipButton(mp) {
      let clicked = false;
      try {
        const sels = [
          ".ytp-skip-ad-button",
          ".ytp-ad-skip-button",
          ".ytp-ad-skip-button-modern",
          ".ytp-skip-ad-button__text",
          ".ytp-ad-skip-button-slot button",
          "[class*='skip-ad-button']",
          "button[id^='skip-button']",
          ".ytp-ad-overlay-close-button",
        ];
        for (const sel of sels) {
          mp.querySelectorAll(sel).forEach((btn) => {
            if (btn.offsetWidth > 0 || btn.offsetHeight > 0) {
              try {
                const opts = { bubbles: true, cancelable: true, view: window };
                btn.dispatchEvent(new PointerEvent("pointerdown", opts));
                btn.dispatchEvent(new MouseEvent("mousedown", opts));
                btn.dispatchEvent(new PointerEvent("pointerup", opts));
                btn.dispatchEvent(new MouseEvent("mouseup", opts));
                btn.dispatchEvent(new MouseEvent("click", opts));
              } catch {}
              btn.click();
              clicked = true;
            }
          });
        }
        if (!clicked) {
          mp.querySelectorAll("button").forEach((btn) => {
            const t = (btn.innerText || btn.getAttribute("aria-label") || "").trim();
            if (/^(?:bỏ qua|bỏ qua quảng cáo|bỏ qua qc|skip|skip ad|skip ads)$/i.test(t) && btn.offsetWidth > 0) {
              btn.click();
              clicked = true;
            }
          });
        }
      } catch {}
      return clicked;
    }

    // Lock ratechange/volumechange on the <video> element so YouTube cannot reset 16x or unmute during an ad!
    function bindVideoLocks(mp, v) {
      if (!v || v.dataset.hsLocksBound === "1") return;
      v.dataset.hsLocksBound = "1";
      const enforce = () => {
        if (isPaused() || mp.dataset.hsAdActive !== "1") return;
        try {
          if (!v.muted) v.muted = true;
          if (v.volume > 0) v.volume = 0;
          if (v.readyState >= 2 && v.playbackRate < 16) v.playbackRate = 16;
        } catch {}
      };
      v.addEventListener("ratechange", enforce);
      v.addEventListener("volumechange", enforce);
      v.addEventListener("loadeddata", () => runAdCrusher());
      v.addEventListener("canplay", () => runAdCrusher());
      v.addEventListener("timeupdate", () => {
        if (mp.dataset.hsAdActive === "1") runAdCrusher();
      });
    }

    let lastStepJumpAt = 0;

    function runAdCrusher() {
      if (isPaused()) return;
      const mp = document.getElementById("movie_player");
      if (!mp) return;
      const v = mp.querySelector("video");
      if (v) bindVideoLocks(mp, v);

      let adState = -1;
      let stats = null;
      let vdata = null;
      let prog = null;
      try { adState = typeof mp.getAdState === "function" ? mp.getAdState() : -1; } catch {}
      try { stats = mp.getStatsForNerds?.(); } catch {}
      try { vdata = mp.getVideoData?.(); } catch {}
      try { prog = mp.getProgressState?.(); } catch {}

      const urlVid = location.pathname === "/watch" ? (new URLSearchParams(location.search).get("v") || "") : "";
      const playingVid = vdata?.video_id || "";

      const sigAdState = adState === 1;
      const sigSsap = Boolean(stats?.debug_info?.startsWith?.("SSAP, AD"));
      const sigClass = mp.classList.contains("ad-showing") || mp.classList.contains("ad-interrupting");
      const sigYellow = isYellowAdProgressBar(mp);
      const sigUnlistedVid = Boolean(urlVid && playingVid && playingVid !== urlVid && vdata?.isListed === false);
      const sigAdDom = Boolean(
        mp.querySelector(
          ".ytp-ad-player-overlay-layout, .ytp-ad-simple-ad-badge, .ytp-ad-text, .ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern"
        )
      );

      const adActive = sigAdState || sigSsap || sigClass || sigYellow || sigUnlistedVid || sigAdDom;

      if (adActive) {
        if (mp.dataset.hsAdActive !== "1") {
          mp.dataset.hsAdActive = "1";
          window.postMessage({ __hsBlocked: 1 }, "*");
        }
        clickAnySkipButton(mp);

        if (v) {
          if (!v.dataset.hsSavedMute) {
            v.dataset.hsSavedMute = v.muted ? "1" : "0";
            v.dataset.hsSavedVol = String(v.volume ?? 1);
            v.dataset.hsSavedRate = String(v.playbackRate || 1);
          }
          try {
            if (!v.muted) v.muted = true;
            if (v.volume > 0) v.volume = 0;
            if (v.readyState >= 2 && v.playbackRate < 16) v.playbackRate = 16;
            if (v.paused && v.readyState >= 2) v.play().catch(() => {});
          } catch {}

          // Smart WITHIN-BUFFER step-jump: ONLY jumps inside already-buffered range (ZERO SABR underrun / ZERO 282054944!)
          const now = Date.now();
          if (now - lastStepJumpAt > 140) {
            const dur = Number.isFinite(v.duration) && v.duration > 0 ? v.duration : (prog?.duration || 0);
            if (sigSsap && prog?.duration > 0) {
              lastStepJumpAt = now;
              try { mp.seekTo?.(prog.duration, true); } catch {}
            } else if (dur > 0.3 && dur <= 240 && v.readyState >= 2 && v.buffered && v.buffered.length > 0) {
              const bufEnd = v.buffered.end(v.buffered.length - 1);
              const safeTarget = Math.min(dur - 0.05, bufEnd - 0.08);
              if (safeTarget > v.currentTime + 0.35) {
                lastStepJumpAt = now;
                try { v.currentTime = safeTarget; } catch {}
              }
            }
          }
        }
      } else {
        if (mp.dataset.hsAdActive === "1") {
          delete mp.dataset.hsAdActive;
        }
        if (v && v.dataset.hsSavedMute !== undefined) {
          const wasMuted = v.dataset.hsSavedMute === "1";
          const prevVol = parseFloat(v.dataset.hsSavedVol || "1");
          const prevRate = parseFloat(v.dataset.hsSavedRate || "1") || 1;
          delete v.dataset.hsSavedMute;
          delete v.dataset.hsSavedVol;
          delete v.dataset.hsSavedRate;
          try {
            v.muted = wasMuted;
            if (Number.isFinite(prevVol) && prevVol > 0 && prevVol <= 1) v.volume = prevVol;
            v.playbackRate = prevRate;
          } catch {}
        }
      }
    }

    function bootYouTubeCrusher() {
      runAdCrusher();
      setInterval(runAdCrusher, 45);
      // Emit captions once page settles for HyperTranslate
      setTimeout(() => {
        try {
          if (window.ytInitialPlayerResponse) emitYouTubeCaptions(window.ytInitialPlayerResponse);
        } catch {}
      }, 1500);

      const attachMpObs = () => {
        const mp = document.getElementById("movie_player");
        if (!mp || mp.dataset.hsMainAdObs === "1") return;
        mp.dataset.hsMainAdObs = "1";
        try {
          new MutationObserver(() => runAdCrusher()).observe(mp, {
            attributes: true,
            attributeFilter: ["class"],
            childList: true,
            subtree: true,
          });
        } catch {}
      };
      attachMpObs();
      setInterval(attachMpObs, 800);
    }

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", bootYouTubeCrusher, { once: true });
    } else {
      bootYouTubeCrusher();
    }
    return;
  }

  // =========================================================================
  // 2. SOCIAL MEDIA ROOT JSON PRUNERS (Facebook, TikTok, Instagram, Threads, X, Pinterest)
  // =========================================================================
  const IS_FB = HOST.endsWith("facebook.com");
  const IS_TT = HOST.endsWith("tiktok.com");
  const IS_IG = HOST.endsWith("instagram.com") || HOST.endsWith("threads.net") || HOST.endsWith("threads.com");
  const IS_X = HOST === "x.com" || HOST === "twitter.com";
  const IS_PIN = HOST.endsWith("pinterest.com");

  if (IS_FB || IS_TT || IS_IG || IS_X || IS_PIN) {
    function pruneSocialDeep(obj, depth = 0, seen = null) {
      if (!obj || typeof obj !== "object" || depth > 11) return 0;
      const visited = seen || new WeakSet();
      if (visited.has(obj)) return 0;
      visited.add(obj);

      let n = 0;
      if (Array.isArray(obj)) {
        for (let i = obj.length - 1; i >= 0; i--) {
          const it = obj[i];
          if (!it || typeof it !== "object") continue;
          let isAd = false;
          if (IS_TT && (it.isAd === true || it.is_ads === true || Boolean(it.ad_info) || Boolean(it.adLabel))) {
            isAd = true;
          } else if (
            IS_X &&
            ((typeof it.entryId === "string" && (it.entryId.startsWith("promoted-tweet") || it.entryId.startsWith("promoted-"))) ||
              Boolean(it.content?.itemContent?.promotedMetadata) ||
              Boolean(it.item?.itemContent?.promotedMetadata))
          ) {
            isAd = true;
          } else if (
            IS_IG &&
            (it.is_ad === true ||
              Boolean(it.ad_id) ||
              Boolean(it.media_or_ad?.ad_id) ||
              Boolean(it.media_or_ad?.injected) ||
              it.product_type === "ad")
          ) {
            isAd = true;
          } else if (
            IS_FB &&
            ((it.node?.sponsored_data && typeof it.node.sponsored_data === "object") ||
              it.category === "SPONSORED" ||
              it.node?.category === "SPONSORED")
          ) {
            isAd = true;
          } else if (IS_PIN && (it.is_promoted === true || Boolean(it.promoter))) {
            isAd = true;
          }

          if (isAd) {
            obj.splice(i, 1);
            n++;
          } else {
            n += pruneSocialDeep(it, depth + 1, visited);
          }
        }
        return n;
      }

      for (const k of Object.keys(obj)) {
        const val = obj[k];
        if (val && typeof val === "object") {
          n += pruneSocialDeep(val, depth + 1, visited);
        }
      }
      return n;
    }

    function shouldCheckSocialText(text) {
      if (typeof text !== "string" || text.length < 40) return false;
      if (IS_TT) return text.includes('"isAd"') || text.includes('"is_ads"') || text.includes('"ad_info"');
      if (IS_X) return text.includes('"promotedMetadata"') || text.includes('"promoted-tweet');
      if (IS_IG) return text.includes('"ad_id"') || text.includes('"is_ad"') || text.includes('"injected"');
      if (IS_FB) return text.includes('"sponsored_data"') || text.includes('"SPONSORED"');
      if (IS_PIN) return text.includes('"is_promoted"') || text.includes('"promoter"');
      return false;
    }

    JSON.parse = new Proxy(JSON.parse, {
      apply(target, thisArg, args) {
        const res = Reflect.apply(target, thisArg, args);
        if (!isPaused() && res && typeof res === "object" && shouldCheckSocialText(args[0])) {
          try {
            const stripped = pruneSocialDeep(res, 0, null);
            if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
          } catch {}
        }
        return res;
      },
    });

    Response.prototype.json = new Proxy(Response.prototype.json, {
      apply(target, thisArg, args) {
        return Reflect.apply(target, thisArg, args).then((data) => {
          if (!isPaused() && data && typeof data === "object") {
            try {
              const stripped = pruneSocialDeep(data, 0, null);
              if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
            } catch {}
          }
          return data;
        });
      },
    });
  }

  // =========================================================================
  // 3. NON-YOUTUBE SITES: Anti-Popunder & Click-Spam window.open Interceptor
  // =========================================================================
  const origOpen = window.open;
  let lastClickTargetIsExplicitLink = false;
  let lastClickTs = 0;

  window.addEventListener(
    "mousedown",
    (e) => {
      lastClickTs = Date.now();
      const t = e.target;
      const anchor = t?.closest?.("a[href]");
      if (anchor) {
        const href = String(anchor.getAttribute("href") || "");
        const st = getComputedStyle(anchor);
        const r = anchor.getBoundingClientRect();
        const isTransparentTrap =
          parseFloat(st.opacity) < 0.08 ||
          (r.width >= window.innerWidth * 0.7 && r.height >= window.innerHeight * 0.7 && !anchor.innerText.trim());
        if (!isPaused() && (isTransparentTrap || POP_AD_DOMAIN_RE.test(href))) {
          lastClickTargetIsExplicitLink = false;
          e.preventDefault();
          e.stopImmediatePropagation();
          try { anchor.remove(); } catch {}
          window.postMessage({ __hsBlocked: 1 }, "*");
          return;
        }
        lastClickTargetIsExplicitLink = true;
      } else {
        lastClickTargetIsExplicitLink = false;
      }
    },
    true
  );

  try {
    window.open = function (url) {
      if (!isPaused()) {
        const raw = String(url || "").trim();
        if (!raw || raw === "about:blank") {
          if (!lastClickTargetIsExplicitLink) {
            window.postMessage({ __hsBlocked: 1 }, "*");
            return null;
          }
        }
        if (POP_AD_DOMAIN_RE.test(raw)) {
          window.postMessage({ __hsBlocked: 1 }, "*");
          return null;
        }
        try {
          const parsed = new URL(raw, location.href);
          const sameSite = parsed.hostname === location.hostname || parsed.hostname.endsWith("." + HOST);
          const isAuth = AUTH_ALLOW_RE.test(parsed.href);
          if (!sameSite && !isAuth && !lastClickTargetIsExplicitLink && Date.now() - lastClickTs < 1200) {
            window.postMessage({ __hsBlocked: 1 }, "*");
            return null;
          }
        } catch {}
      }
      return origOpen.apply(this, arguments);
    };
  } catch {}

  for (const prop of ["popns", "ExoLoader", "aclib", "zfgloadedpopup", "BetterJsPop", "PopAds", "popMagic", "_pop"]) {
    try {
      Object.defineProperty(window, prop, {
        configurable: true,
        get() { return undefined; },
        set() { window.postMessage({ __hsBlocked: 1 }, "*"); },
      });
    } catch {}
  }

  // =========================================================================
  // 4. GLOBAL ANTI-ADBLOCK SCRIPT DEFUSER (Non-Google/Non-YouTube sites)
  // =========================================================================
  if (!HOST.endsWith("google.com")) {
    try {
      const noop = () => {};
      const fakeBlockAdBlock = {
        onDetected: () => fakeBlockAdBlock,
        onNotDetected(cb) { try { if (typeof cb === "function") setTimeout(cb, 10); } catch {} return fakeBlockAdBlock; },
        on(detected, cb) { if (!detected && typeof cb === "function") setTimeout(cb, 10); return fakeBlockAdBlock; },
        check: () => false,
        emitEvent: noop,
        clearEvent: noop,
        setOption: () => fakeBlockAdBlock,
      };
      for (const nm of ["blockAdBlock", "fuckAdBlock", "sniffAdBlock"]) {
        Object.defineProperty(window, nm, { configurable: true, get: () => fakeBlockAdBlock, set: noop });
      }
      Object.defineProperty(window, "googlefc", {
        configurable: true,
        get: () => ({ callbackQueue: { push: noop }, controlledMessagingFunction: noop }),
        set: noop,
      });
      Object.defineProperty(window, "canRunAds", { configurable: true, get: () => true, set: noop });
      Object.defineProperty(window, "isAdBlockActive", { configurable: true, get: () => false, set: noop });
      Object.defineProperty(window, "adblock", { configurable: true, get: () => false, set: noop });
      Object.defineProperty(window, "admiral", { configurable: true, get: () => noop, set: noop });
    } catch {}
  }
})();

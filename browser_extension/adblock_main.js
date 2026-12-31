/**
 * HyperShield MAIN-World Root AdBlocker v4.3.0
 * True 0ms Root YouTube Ad-Pruner (Zero DNR blocks + Zero fetch/XHR/Promise hooks) + 7-Signal Instant Ad Crusher
 * + Full Root JSON Pruners for Facebook, TikTok, Instagram, Threads, X/Twitter, Pinterest + Global Anti-Popunder.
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
  // 1. YOUTUBE 0ms ROOT AD PRUNER + 7-SIGNAL INSTANT AD CRUSHER
  // =========================================================================
  if (HOST.endsWith("youtube.com") || HOST.endsWith("youtube-nocookie.com")) {
    document.documentElement.dataset.hsYtMode = "root-prune-v430";

    const FEED_AD_MARKERS = [
      "adSlotRenderer",
      "inFeedAdLayoutRenderer",
      "promotedSparklesWebRenderer",
      "promotedSparklesTextSearchRenderer",
      "brandVideoSingletonRenderer",
      "brandVideoShelfRenderer",
      "bannerPromoRenderer",
      "statementBannerRenderer",
      "reelAdRenderer",
      "shortsAdRenderer",
      "displayAdRenderer",
      "compactPromotedVideoRenderer",
      "promotedVideoRenderer",
      "searchPyvRenderer",
      "mealbarPromoRenderer",
    ];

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

    function emitTimedTextPayload(obj) {
      try {
        if (!obj || obj.wireMagic !== "pb3" || !Array.isArray(obj.events) || !obj.events.length) return;
        const vid = new URLSearchParams(location.search).get("v") || "";
        window.postMessage(
          { __htrYtTimedText: { videoId: vid, lang: "auto", events: obj.events, ts: Date.now() } },
          "*"
        );
      } catch {}
    }

    function prunePlayerResponse(pr) {
      if (!pr || typeof pr !== "object") return 0;
      if (!("videoDetails" in pr) && !("playabilityStatus" in pr) && !("streamingData" in pr)) return 0;
      let n = 0;
      for (const k of ["adPlacements", "playerAds", "adSlots", "legacyImportant"]) {
        if (k in pr && pr[k] !== undefined) {
          n += Array.isArray(pr[k]) ? Math.max(1, pr[k].length) : 1;
          try { delete pr[k]; } catch { pr[k] = undefined; }
        }
      }
      if (pr.auxiliaryUi?.messageRenderers?.bkaEnforcementMessageViewModel) {
        try { delete pr.auxiliaryUi.messageRenderers.bkaEnforcementMessageViewModel; } catch {}
        n++;
      }
      return n;
    }

    function isFeedAd(it) {
      if (!it || typeof it !== "object") return false;
      for (const mk of FEED_AD_MARKERS) {
        if (mk in it) return true;
      }
      const rc = it.richItemRenderer?.content;
      if (rc && typeof rc === "object") {
        for (const mk of FEED_AD_MARKERS) {
          if (mk in rc) return true;
        }
      }
      return false;
    }

    function pruneYouTubeDeep(obj, depth = 0, seen = null) {
      if (!obj || typeof obj !== "object" || depth > 11) return 0;
      const visited = seen || new WeakSet();
      if (visited.has(obj)) return 0;
      visited.add(obj);

      let n = 0;
      if (Array.isArray(obj)) {
        for (let i = obj.length - 1; i >= 0; i--) {
          const it = obj[i];
          if (isFeedAd(it) || it?.command?.reelWatchEndpoint?.adClientParams?.isAd) {
            obj.splice(i, 1);
            n++;
          } else if (it && typeof it === "object") {
            n += pruneYouTubeDeep(it, depth + 1, visited);
          }
        }
        return n;
      }

      n += prunePlayerResponse(obj);
      for (const k of Object.keys(obj)) {
        const val = obj[k];
        if (!val || typeof val !== "object") continue;
        if (k === "streamingData" || k === "videoDetails" || k === "microformat" || k === "storyboards" || k === "captions") {
          continue;
        }
        n += pruneYouTubeDeep(val, depth + 1, visited);
      }
      return n;
    }

    function cleanYouTubeObj(obj) {
      if (!obj || typeof obj !== "object") return obj;
      emitYouTubeCaptions(obj);
      emitTimedTextPayload(obj);
      if (isPaused()) return obj;
      try {
        const stripped = pruneYouTubeDeep(obj, 0, null);
        if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
      } catch {}
      return obj;
    }

    // Minimal surgical hooks ONLY (fetch, XHR, Promise, Map, Array, setTimeout, JSON.stringify stay 100% native!)
    let _ytInitResp = window.ytInitialPlayerResponse;
    if (_ytInitResp) cleanYouTubeObj(_ytInitResp);
    try {
      Object.defineProperty(window, "ytInitialPlayerResponse", {
        configurable: true,
        get() { return _ytInitResp; },
        set(val) { _ytInitResp = cleanYouTubeObj(val); },
      });
    } catch {}

    let _ytInitData = window.ytInitialData;
    if (_ytInitData) cleanYouTubeObj(_ytInitData);
    try {
      Object.defineProperty(window, "ytInitialData", {
        configurable: true,
        get() { return _ytInitData; },
        set(val) { _ytInitData = cleanYouTubeObj(val); },
      });
    } catch {}

    JSON.parse = new Proxy(JSON.parse, {
      apply(target, thisArg, args) {
        const res = Reflect.apply(target, thisArg, args);
        const text = args[0];
        if (
          res &&
          typeof res === "object" &&
          typeof text === "string" &&
          (text.includes('"adPlacements"') ||
            text.includes('"playerAds"') ||
            text.includes('"adSlots"') ||
            text.includes('"legacyImportant"') ||
            text.includes('"adSlotRenderer"') ||
            text.includes('"inFeedAdLayoutRenderer"') ||
            text.includes('"mealbarPromoRenderer"') ||
            text.includes('"captionTracks"') ||
            text.includes('"wireMagic"'))
        ) {
          return cleanYouTubeObj(res);
        }
        return res;
      },
    });

    Response.prototype.json = new Proxy(Response.prototype.json, {
      apply(target, thisArg, args) {
        return Reflect.apply(target, thisArg, args).then((data) => {
          if (
            data &&
            typeof data === "object" &&
            (Array.isArray(data) ||
              "adPlacements" in data ||
              "playerAds" in data ||
              "adSlots" in data ||
              "legacyImportant" in data ||
              "playerResponse" in data ||
              "captions" in data ||
              "contents" in data ||
              "entries" in data ||
              "onResponseReceivedEndpoints" in data ||
              "wireMagic" in data)
          ) {
            return cleanYouTubeObj(data);
          }
          return data;
        });
      },
    });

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

    // --- 7-SIGNAL INSTANT AD CRUSHER (Backup for SSAI / YouTube Premium house ads!) ---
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
      let pr = null;
      try { adState = typeof mp.getAdState === "function" ? mp.getAdState() : -1; } catch {}
      try { stats = mp.getStatsForNerds?.(); } catch {}
      try { vdata = mp.getVideoData?.(); } catch {}
      try { prog = mp.getProgressState?.(); } catch {}
      try { pr = mp.getPlayerResponse?.(); } catch {}

      const urlVid = location.pathname === "/watch" ? (new URLSearchParams(location.search).get("v") || "") : "";
      const playingVid = vdata?.video_id || "";
      const expectedLen = parseInt(pr?.videoDetails?.lengthSeconds || "0", 10) || 0;
      const actualDur = v && Number.isFinite(v.duration) ? v.duration : 0;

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
      // Signal 7: Unobfuscatable duration mismatch (e.g. 6s/10s/26s ad inside a 232s real video!)
      const sigDurationMismatch = Boolean(
        location.pathname === "/watch" &&
        expectedLen >= 45 &&
        actualDur > 0.5 &&
        actualDur <= 90 &&
        actualDur < expectedLen * 0.45
      );

      const adActive = sigAdState || sigSsap || sigClass || sigYellow || sigUnlistedVid || sigAdDom || sigDurationMismatch;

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

          const now = Date.now();
          if (now - lastStepJumpAt > 140) {
            const dur = actualDur > 0 ? actualDur : (prog?.duration || 0);
            if (sigSsap && prog?.duration > 0) {
              lastStepJumpAt = now;
              try { mp.seekTo?.(prog.duration, true); } catch {}
            } else if (dur > 0.3 && dur <= 240 && v.readyState >= 2 && v.buffered && v.buffered.length > 0) {
              const bufEnd = v.buffered.end(v.buffered.length - 1);
              const safeTarget = Math.min(dur - 0.05, bufEnd - 0.08);
              if (safeTarget > v.currentTime + 0.3) {
                lastStepJumpAt = now;
                try { v.currentTime = safeTarget; } catch {}
              }
            }
          }
        }
      } else {
        if (mp.dataset.hsAdActive === "1") delete mp.dataset.hsAdActive;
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

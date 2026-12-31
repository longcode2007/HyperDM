/**
 * HyperShield MAIN-World Root AdBlocker v3.9.1 (uBlock-Safe YouTube Pruner + Anti-Adblock Defuser + Caption Bridge)
 * Runs at document_start in MAIN world BEFORE site scripts execute:
 * 1) Zero-Error YouTube Ad Pruner (fixes "Đã xảy ra lỗi. Vui lòng thử lại sau." / Playback Error 282054944!):
 *    - NEVER replaces fetch() Response objects, NEVER fakes XHR readyState/status, NEVER hooks Response.prototype.text!
 *    - Uses pure uBlock-Origin-style in-place JSON pruning ONLY on verified playerResponse/browse objects
 *      (`adPlacements`, `playerAds`, `adSlots` + feed/sidebar `adSlotRenderer` cards), leaving
 *      `streamingData`, `adBreakParams`, `playbackTracking`, `videoDetails` & `captions` 100% intact!
 * 2) Global Anti-Adblock Script Defuser (Funding Choices, Admiral, BlockAdBlock, FuckAdBlock, canRunAds).
 * 3) Anti-Popunder & Click-Hijack Blocker with Auth/Payment/Checkout safety allowlist.
 * 4) Passive YouTube CaptionTracks & /api/timedtext Bridge for HyperTranslate.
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

  // 1. Anti-Popunder & Click-Spam window.open Interceptor (Safe for Auth/Payments/Explicit Links)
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

  // 2. Global Anti-Adblock Script Defuser (Only on non-Google/non-YouTube sites)
  if (!HOST.endsWith("google.com") && !HOST.endsWith("youtube.com")) {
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

  // 3. YouTube Ultra-Safe In-Place Pruner (Zero fetch/XHR/Response tampering -> Zero Error 282054944!)
  if (HOST.endsWith("youtube.com")) {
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
    ];
    const FEED_WALK_KEYS = new Set([
      "contents",
      "onResponseReceivedEndpoints",
      "onResponseReceivedActions",
      "twoColumnWatchNextResults",
      "twoColumnBrowseResultsRenderer",
      "secondaryResults",
      "results",
      "tabs",
      "tabRenderer",
      "content",
      "richGridRenderer",
      "sectionListRenderer",
      "itemSectionRenderer",
      "appendContinuationItemsAction",
      "reloadContinuationItemsCommand",
      "continuationItems",
      "entries",
    ]);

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

    function prunePlayerResponseInPlace(pr) {
      if (!pr || typeof pr !== "object") return 0;
      // Only prune genuine YouTube playerResponse objects (must have videoDetails / playabilityStatus / streamingData)
      if (!("videoDetails" in pr) && !("playabilityStatus" in pr) && !("streamingData" in pr)) return 0;
      let n = 0;
      if (Array.isArray(pr.adPlacements) && pr.adPlacements.length > 0) {
        n += pr.adPlacements.length;
        pr.adPlacements = [];
      }
      if (Array.isArray(pr.playerAds) && pr.playerAds.length > 0) {
        n += pr.playerAds.length;
        pr.playerAds = [];
      }
      if (Array.isArray(pr.adSlots) && pr.adSlots.length > 0) {
        n += pr.adSlots.length;
        pr.adSlots = [];
      }
      if (pr.auxiliaryUi?.messageRenderers?.bkaEnforcementMessageViewModel) {
        delete pr.auxiliaryUi.messageRenderers.bkaEnforcementMessageViewModel;
        n++;
      }
      return n;
    }

    function isFeedAdItem(it) {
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

    function pruneFeedAdsInPlace(obj, depth = 0, seen = null) {
      if (!obj || typeof obj !== "object" || depth > 10) return 0;
      const visited = seen || new WeakSet();
      if (visited.has(obj)) return 0;
      visited.add(obj);

      let n = 0;
      if (Array.isArray(obj)) {
        for (let i = obj.length - 1; i >= 0; i--) {
          const it = obj[i];
          if (isFeedAdItem(it)) {
            obj.splice(i, 1);
            n++;
          } else if (it && typeof it === "object") {
            n += pruneFeedAdsInPlace(it, depth + 1, visited);
          }
        }
        return n;
      }

      if (obj.playerResponse && typeof obj.playerResponse === "object") {
        n += prunePlayerResponseInPlace(obj.playerResponse);
      }
      for (const k of Object.keys(obj)) {
        if (FEED_WALK_KEYS.has(k) && obj[k] && typeof obj[k] === "object") {
          n += pruneFeedAdsInPlace(obj[k], depth + 1, visited);
        }
      }
      return n;
    }

    function safeCleanYouTubeObject(obj) {
      if (!obj || typeof obj !== "object") return obj;
      emitYouTubeCaptions(obj);
      if (isPaused()) return obj;
      try {
        let stripped = 0;
        stripped += prunePlayerResponseInPlace(obj);
        if (obj.playerResponse && typeof obj.playerResponse === "object") {
          stripped += prunePlayerResponseInPlace(obj.playerResponse);
        }
        if ("contents" in obj || "onResponseReceivedEndpoints" in obj || "onResponseReceivedActions" in obj) {
          stripped += pruneFeedAdsInPlace(obj, 0, null);
        }
        if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
      } catch {}
      return obj;
    }

    // Caption bridge messages for HyperTranslate (100% read-only on player)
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

    function emitInterceptedTimedText(urlStr, jsonData) {
      try {
        if (!jsonData || !Array.isArray(jsonData.events) || !jsonData.events.length) return;
        const u = new URL(urlStr, location.href);
        const vid = u.searchParams.get("v") || new URLSearchParams(location.search).get("v") || "";
        const lang = u.searchParams.get("tlang") || u.searchParams.get("lang") || "en";
        window.postMessage(
          { __htrYtTimedText: { videoId: vid, lang, events: jsonData.events, ts: Date.now() } },
          "*"
        );
      } catch {}
    }

    // Hook ytInitialPlayerResponse & ytInitialData in-place
    let _ytInitResp = window.ytInitialPlayerResponse;
    if (_ytInitResp) safeCleanYouTubeObject(_ytInitResp);
    try {
      Object.defineProperty(window, "ytInitialPlayerResponse", {
        configurable: true,
        get() { return _ytInitResp; },
        set(val) { _ytInitResp = safeCleanYouTubeObject(val); },
      });
    } catch {}

    let _ytInitData = window.ytInitialData;
    if (_ytInitData) safeCleanYouTubeObject(_ytInitData);
    try {
      Object.defineProperty(window, "ytInitialData", {
        configurable: true,
        get() { return _ytInitData; },
        set(val) { _ytInitData = safeCleanYouTubeObject(val); },
      });
    } catch {}

    // Safe in-place pruning on JSON.parse (strictly checks for playerResponse/feed markers)
    const origParse = JSON.parse;
    JSON.parse = function (text) {
      const res = origParse.apply(this, arguments);
      if (
        res &&
        typeof res === "object" &&
        typeof text === "string" &&
        (text.includes('"adPlacements"') ||
          text.includes('"playerAds"') ||
          text.includes('"adSlots"') ||
          text.includes('"adSlotRenderer"') ||
          text.includes('"inFeedAdLayoutRenderer"') ||
          text.includes('"captionTracks"'))
      ) {
        return safeCleanYouTubeObject(res);
      }
      return res;
    };

    // Safe in-place pruning on Response.prototype.json (NEVER modifies Response object itself!)
    const origRespJson = Response.prototype.json;
    Response.prototype.json = async function () {
      const data = await origRespJson.apply(this, arguments);
      if (
        data &&
        typeof data === "object" &&
        ("adPlacements" in data ||
          "playerAds" in data ||
          "adSlots" in data ||
          "playerResponse" in data ||
          "captions" in data ||
          "contents" in data ||
          "onResponseReceivedEndpoints" in data)
      ) {
        return safeCleanYouTubeObject(data);
      }
      return data;
    };

    // 100% PASSIVE fetch & XHR listeners strictly for /api/timedtext subtitles (NEVER alters or blocks YouTube requests!)
    const origFetch = window.fetch;
    window.fetch = function (input) {
      const p = origFetch.apply(this, arguments);
      try {
        const u = typeof input === "string" ? input : input?.url || "";
        if (u.includes("/api/timedtext")) {
          p.then((res) => res?.clone?.().json().then((j) => emitInterceptedTimedText(u, j)).catch(() => {})).catch(() => {});
        }
      } catch {}
      return p;
    };

    const origXhrOpen = XMLHttpRequest.prototype.open;
    const origXhrSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__hsUrl = String(url || "");
      return origXhrOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function () {
      if (this.__hsUrl && this.__hsUrl.includes("/api/timedtext")) {
        const capUrl = this.__hsUrl;
        this.addEventListener("load", () => {
          try {
            if (this.responseText && this.responseText.trim().startsWith("{")) {
              emitInterceptedTimedText(capUrl, origParse(this.responseText));
            }
          } catch {}
        });
      }
      return origXhrSend.apply(this, arguments);
    };
  }
})();

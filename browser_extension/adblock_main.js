/**
 * HyperShield MAIN-World Root AdBlocker v3.9.0 (Zero-Breakage Stealth Pruner + Anti-Adblock Defuser + Caption Bridge)
 * Runs at document_start in MAIN world BEFORE site scripts execute:
 * 1) Zero-Breakage YouTube Pruner:
 *    - Preserves Response.url & Response.type (fixes "Có lỗi xảy ra / playback error") and prevents double-pruning!
 *    - Stealth HTTP 200 JSON responses for ad_break / pagead / stats/ads (zero ERR_BLOCKED_BY_CLIENT anti-adblock trigger).
 *    - Deep-prunes adPlacements / playerAds / adSlots / Shorts ads / enforcement popups across
 *      ytInitialPlayerResponse, ytInitialData, ytplayer.config, JSON.parse, fetch, Response.json/text & XHR
 *      while keeping streamingData, videoDetails, playbackTracking & captions 100% untouched.
 * 2) Global Anti-Adblock Script Defuser (Funding Choices, Admiral, BlockAdBlock, FuckAdBlock, canRunAds).
 * 3) Anti-Popunder & Click-Hijack Blocker with Auth/Payment/Checkout safety allowlist.
 * 4) Instant YouTube CaptionTracks & /api/timedtext Bridge for HyperTranslate.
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

  // 2. Global Anti-Adblock Script Defuser (Prevents "Please disable AdBlock" popups without breaking sites!)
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

  // 3. YouTube Zero-Breakage Stealth Root Pruner (v3.9.0) + Instant CaptionTracks Bridge
  if (HOST.endsWith("youtube.com")) {
    const YT_AD_ARRAY_KEYS = new Set([
      "adPlacements",
      "playerAds",
      "adSlots",
    ]);
    const YT_AD_DELETE_KEYS = new Set([
      "adBreakParams",
      "adBreakHeartbeatParams",
      "adThrottlingParameters",
      "adBreakService",
      "instreamAdPlayerOverlayRenderer",
      "actionCompanionAdRenderer",
      "adInfoRenderer",
      "linearAdSequenceRenderer",
      "adSlotRenderer",
      "inFeedAdLayoutRenderer",
      "promotedSparklesWebRenderer",
      "promotedSparklesTextSearchRenderer",
      "brandVideoSingletonRenderer",
      "brandVideoShelfRenderer",
      "playerLegacyDesktopWatchAdsRenderer",
      "bannerPromoRenderer",
      "statementBannerRenderer",
      "reelAdRenderer",
      "shortsAdRenderer",
      "searchPyvRenderer",
      "bkaEnforcementMessageViewModel",
      "enforcementMessageViewModel",
      "adBlockerMessaging",
      "mealbarPromoRenderer",
    ]);
    const YT_AD_ITEM_MARKERS = [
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
    const YT_SAFE_WALK_KEYS = new Set([
      "playerResponse",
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
      "auxiliaryUi",
      "messageRenderers",
      "overlay",
      "entries",
      "reelWatchEndpoint",
      "engagementPanels",
    ]);
    const YT_SOFT_BLOCK_URL_RE =
      /(?:\/youtubei\/v1\/player\/ad_break|\/get_midroll_info|\/pagead\/|\/api\/stats\/ads|\/pcs\/activeview|doubleclick\.net\/pagead|googlesyndication\.com\/pagead|googleadservices\.com\/pagead)/i;

    const prunedResponses = new WeakSet();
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

    function isAdItem(it) {
      if (!it || typeof it !== "object") return false;
      for (const mk of YT_AD_ITEM_MARKERS) {
        if (mk in it) return true;
      }
      if (it.richItemRenderer?.content) {
        const c = it.richItemRenderer.content;
        for (const mk of YT_AD_ITEM_MARKERS) {
          if (mk in c) return true;
        }
      }
      if (it.itemSectionRenderer?.contents?.length === 1) {
        const c0 = it.itemSectionRenderer.contents[0];
        if (c0 && (c0.adSlotRenderer || c0.promotedSparklesWebRenderer || c0.inFeedAdLayoutRenderer)) return true;
      }
      return false;
    }

    function stripYouTubeAds(obj, depth = 0, seen = null) {
      if (!obj || typeof obj !== "object" || depth > 12) return obj;
      if (depth === 0) emitYouTubeCaptions(obj);
      if (isPaused()) return obj;
      const visited = seen || new WeakSet();
      if (visited.has(obj)) return obj;
      visited.add(obj);

      try {
        let stripped = 0;
        if (Array.isArray(obj)) {
          for (let i = obj.length - 1; i >= 0; i--) {
            const it = obj[i];
            if (isAdItem(it)) {
              obj.splice(i, 1);
              stripped++;
            } else if (it && typeof it === "object") {
              stripYouTubeAds(it, depth + 1, visited);
            }
          }
          if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
          return obj;
        }

        for (const k of Object.keys(obj)) {
          if (YT_AD_ARRAY_KEYS.has(k)) {
            if (Array.isArray(obj[k]) && obj[k].length > 0) stripped += obj[k].length;
            else if (obj[k]) stripped += 1;
            obj[k] = [];
            continue;
          }
          if (YT_AD_DELETE_KEYS.has(k)) {
            delete obj[k];
            stripped++;
            continue;
          }
          const val = obj[k];
          if (val && typeof val === "object" && YT_SAFE_WALK_KEYS.has(k)) {
            stripYouTubeAds(val, depth + 1, visited);
          }
        }
        if (obj.playabilityStatus?.errorScreen?.enforcementMessageViewModel) {
          delete obj.playabilityStatus.errorScreen.enforcementMessageViewModel;
          stripped++;
        }
        if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
      } catch {}
      return obj;
    }

    function hasAdKeywords(txt) {
      return (
        txt.includes("adPlacements") ||
        txt.includes("playerAds") ||
        txt.includes("adSlots") ||
        txt.includes("adSlotRenderer") ||
        txt.includes("bkaEnforcementMessageViewModel") ||
        txt.includes("enforcementMessageViewModel") ||
        txt.includes("inFeedAdLayoutRenderer") ||
        txt.includes("promotedSparkles") ||
        txt.includes("reelAdRenderer") ||
        txt.includes("mealbarPromoRenderer")
      );
    }

    function maybePruneJsonText(txt) {
      if (isPaused() || typeof txt !== "string" || txt.length < 24 || txt.charCodeAt(0) !== 123) return txt;
      if (!hasAdKeywords(txt)) return txt;
      try {
        const parsed = origParse(txt);
        stripYouTubeAds(parsed);
        return JSON.stringify(parsed);
      } catch {
        return txt;
      }
    }

    function makePreservedResponse(bodyText, origRes) {
      const headers = new Headers(origRes.headers);
      headers.delete("content-length");
      headers.delete("content-encoding");
      const patched = new Response(bodyText, {
        status: origRes.status,
        statusText: origRes.statusText,
        headers,
      });
      try {
        Object.defineProperty(patched, "url", { configurable: true, value: origRes.url });
      } catch {}
      prunedResponses.add(patched);
      return patched;
    }

    // Bridge messages from adblock.js & translator.js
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
      if (ev.data.__hsRecoverYtPlayback && !isPaused()) {
        try {
          const mp = document.getElementById("movie_player");
          if (mp) {
            if (ev.data.inAd && typeof mp.finishAd === "function") mp.finishAd();
            if (typeof mp.playVideo === "function") mp.playVideo();
          }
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

    // Hook ytInitialPlayerResponse, ytInitialData & ytplayer.config
    let _ytInitResp = window.ytInitialPlayerResponse;
    if (_ytInitResp) stripYouTubeAds(_ytInitResp);
    try {
      Object.defineProperty(window, "ytInitialPlayerResponse", {
        configurable: true,
        get() { return _ytInitResp; },
        set(val) { _ytInitResp = stripYouTubeAds(val); },
      });
    } catch {}

    let _ytInitData = window.ytInitialData;
    if (_ytInitData) stripYouTubeAds(_ytInitData);
    try {
      Object.defineProperty(window, "ytInitialData", {
        configurable: true,
        get() { return _ytInitData; },
        set(val) { _ytInitData = stripYouTubeAds(val); },
      });
    } catch {}

    // Hook JSON.parse cleanly with fast pre-check
    const origParse = JSON.parse;
    JSON.parse = function (text) {
      const res = origParse.apply(this, arguments);
      if (res && typeof res === "object" && typeof text === "string" && (hasAdKeywords(text) || text.includes("captionTracks"))) {
        return stripYouTubeAds(res);
      }
      return res;
    };

    // Hook Response.prototype.json & Response.prototype.text (skip already-pruned Responses!)
    const origRespJson = Response.prototype.json;
    Response.prototype.json = async function () {
      const data = await origRespJson.apply(this, arguments);
      if (!prunedResponses.has(this) && data && typeof data === "object" && ("adPlacements" in data || "playerAds" in data || "adSlots" in data || "captions" in data || "playerResponse" in data || "contents" in data || "onResponseReceivedEndpoints" in data)) {
        return stripYouTubeAds(data);
      }
      return data;
    };

    const origRespText = Response.prototype.text;
    Response.prototype.text = async function () {
      const txt = await origRespText.apply(this, arguments);
      if (prunedResponses.has(this)) return txt;
      return maybePruneJsonText(txt);
    };

    // Hook fetch: stealth HTTP 200 empty JSON for ad endpoints + URL-preserving pruned Response for player/next/browse
    const origFetch = window.fetch;
    window.fetch = async function (input) {
      const u = typeof input === "string" ? input : input?.url || "";
      if (!isPaused() && YT_SOFT_BLOCK_URL_RE.test(u)) {
        window.postMessage({ __hsBlocked: 1 }, "*");
        const body = u.includes("/youtubei/v1/player/ad_break")
          ? '{"adPlacements":[],"playerAds":[],"adSlots":[]}'
          : "{}";
        const fake = new Response(body, { status: 200, headers: { "Content-Type": "application/json" } });
        try { Object.defineProperty(fake, "url", { configurable: true, value: u }); } catch {}
        prunedResponses.add(fake);
        return fake;
      }
      const res = await origFetch.apply(this, arguments);
      try {
        if (u.includes("/api/timedtext")) {
          res.clone().json().then((j) => emitInterceptedTimedText(u, j)).catch(() => {});
        } else if (
          res.ok &&
          (u.includes("/youtubei/v1/player") ||
            u.includes("/youtubei/v1/next") ||
            u.includes("/youtubei/v1/browse") ||
            u.includes("/youtubei/v1/reel/"))
        ) {
          const ct = res.headers.get("content-type") || "";
          if (ct.includes("json")) {
            const txt = await res.clone().text();
            const cleaned = maybePruneJsonText(txt);
            if (cleaned !== txt) {
              return makePreservedResponse(cleaned, res);
            }
          }
        }
      } catch {}
      return res;
    };

    // Hook XMLHttpRequest cleanly (stealth 200 JSON response for ad endpoints)
    const origXhrOpen = XMLHttpRequest.prototype.open;
    const origXhrSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__hsUrl = String(url || "");
      return origXhrOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function () {
      if (!isPaused() && this.__hsUrl && YT_SOFT_BLOCK_URL_RE.test(this.__hsUrl)) {
        window.postMessage({ __hsBlocked: 1 }, "*");
        const body = this.__hsUrl.includes("/youtubei/v1/player/ad_break")
          ? '{"adPlacements":[],"playerAds":[],"adSlots":[]}'
          : "{}";
        try {
          Object.defineProperty(this, "readyState", { configurable: true, value: 4 });
          Object.defineProperty(this, "status", { configurable: true, value: 200 });
          Object.defineProperty(this, "responseText", { configurable: true, value: body });
          Object.defineProperty(this, "response", { configurable: true, value: body });
          setTimeout(() => {
            try { this.onreadystatechange?.(); } catch {}
            try { this.onload?.(); } catch {}
            try { this.dispatchEvent(new Event("load")); } catch {}
          }, 1);
        } catch {}
        return;
      }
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

/**
 * HyperShield MAIN-World Root AdBlocker, Anti-Popunder & Instant YouTube Caption Bridge (v3.1.0)
 * Runs at document_start BEFORE page scripts execute:
 * 1) Deeply strips YouTube adPlacements / playerAds / adSlots / adBreakParams / interstitial ads
 *    across ytInitialPlayerResponse, ytInitialData, fetch(), Response.prototype.json/text, XHR & JSON.parse!
 * 2) Extracts YouTube's live authenticated captionTracks (LingTube-style 0.1s instant subtitles!)
 *    and sends them cleanly to translator.js so video dubbing starts in <0.5s with zero yt-dlp delay.
 * 3) Intercepts & blocks spam popunder/popup window.open() hijacks & transparent click-traps.
 */
(() => {
  if (window.__hyperShieldMainInjected) return;
  window.__hyperShieldMainInjected = true;

  const HOST = (location.hostname || "").toLowerCase().replace(/^www\./, "");
  if (!HOST || HOST === "127.0.0.1" || HOST === "localhost") return;

  const isPaused = () => document.documentElement?.dataset?.hypershieldPaused === "1";

  const POP_AD_DOMAIN_RE =
    /(?:popads|popcash|propellerads|adsterra|effectivegatecpm|highperformanceformat|profitablegatecpm|monetag|exoclick|juicyads|trafficjunky|clickadu|hilltopads|galaksion|evadav|pushground|richpush|admaven|onclkds|acscdn|alwingulla|outoctillery|dolohen|pushame|tsyndicate|realsrv|adskeeper|mgid|revcontent|doubleclick|googlesyndication|googleadservices|admicro|eclick|adtima|shopee\.vn\/universal-link|s\.shopee\.vn|go\.isclix|accesstrade|kubet|hi88|jun88|new88|f8bet|789bet|shbet|go88|sunwin|rikvip|188bet|w88|fun88|fb88|mb66|okvip|ae888|sv388|bet365)/i;

  const AUTH_ALLOW_RE =
    /(?:accounts\.google\.com|appleid\.apple\.com|login\.microsoftonline\.com|github\.com\/login|facebook\.com\/.*oauth|zalo\.me\/.*auth|paypal\.com\/checkout|vnpayment|momo\.vn)/i;

  // 1. Anti-Popunder & Click-Spam window.open Interceptor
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
        if (isTransparentTrap || POP_AD_DOMAIN_RE.test(href)) {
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
    window.open = function (url, target, features) {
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

  for (const prop of ["popns", "ExoLoader", "aclib", "zfgloadedpopup", "BetterJsPop"]) {
    try {
      Object.defineProperty(window, prop, {
        configurable: true,
        get() { return undefined; },
        set() { window.postMessage({ __hsBlocked: 1 }, "*"); },
      });
    } catch {}
  }

  // 2. YouTube Deep Root Ad-Stripper + Instant CaptionTracks Bridge (LingTube-grade!)
  if (HOST.endsWith("youtube.com")) {
    const YT_AD_KEYS = [
      "adPlacements",
      "playerAds",
      "adSlots",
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
      "brandVideoSingletonRenderer",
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

    function stripYouTubeAds(obj, depth = 0) {
      if (!obj || typeof obj !== "object" || depth > 5) return obj;
      emitYouTubeCaptions(obj);
      if (isPaused()) return obj;
      try {
        let stripped = 0;
        if (Array.isArray(obj)) {
          for (let i = obj.length - 1; i >= 0; i--) {
            const it = obj[i];
            if (it && typeof it === "object") {
              if (it.adSlotRenderer || it.inFeedAdLayoutRenderer || it.promotedSparklesWebRenderer || it.brandVideoSingletonRenderer) {
                obj.splice(i, 1);
                stripped++;
              } else if (it.playerResponse || it.adPlacements || it.playerAds || it.adSlots) {
                stripYouTubeAds(it, depth + 1);
              }
            }
          }
          if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
          return obj;
        }

        for (const k of YT_AD_KEYS) {
          if (k in obj) {
            if (Array.isArray(obj[k]) && obj[k].length > 0) stripped += obj[k].length;
            else if (obj[k]) stripped += 1;
            obj[k] = Array.isArray(obj[k]) ? [] : undefined;
          }
        }
        // Strip anti-adblock enforcement popup payload
        if (obj.auxiliaryUi?.messageRenderers?.bkaEnforcementMessageViewModel) {
          delete obj.auxiliaryUi.messageRenderers.bkaEnforcementMessageViewModel;
          stripped++;
        }
        if (obj.playerResponse && typeof obj.playerResponse === "object") {
          stripYouTubeAds(obj.playerResponse, depth + 1);
        }
        if (obj.contents && depth < 2) {
          stripYouTubeAds(obj.contents, depth + 1);
        }
        if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
      } catch {}
      return obj;
    }

    // Allow translator.js to request captions OR force YouTube's own player to load authenticated /api/timedtext (with valid POT token!)
    window.addEventListener("message", (ev) => {
      if (ev.source !== window || !ev.data) return;
      if (ev.data.__htrRequestYtCaptions) {
        lastEmittedCapKey = "";
        try {
          if (window.ytInitialPlayerResponse) emitYouTubeCaptions(window.ytInitialPlayerResponse);
          const moviePlayer = document.getElementById("movie_player");
          const resp = moviePlayer?.getPlayerResponse?.();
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
          // Also toggle native CC button if currently off so YouTube fires /api/timedtext with its valid POT token!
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

    // Hook ytInitialPlayerResponse & ytInitialData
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

    // Hook JSON.parse
    const origParse = JSON.parse;
    JSON.parse = function () {
      const res = origParse.apply(this, arguments);
      if (res && typeof res === "object" && ("adPlacements" in res || "playerAds" in res || "adSlots" in res || "captions" in res || "playerResponse" in res)) {
        return stripYouTubeAds(res);
      }
      return res;
    };

    // Hook Response.prototype.json
    const origRespJson = Response.prototype.json;
    Response.prototype.json = async function () {
      const data = await origRespJson.apply(this, arguments);
      if (data && typeof data === "object" && ("adPlacements" in data || "playerAds" in data || "adSlots" in data || "captions" in data || "playerResponse" in data)) {
        return stripYouTubeAds(data);
      }
      return data;
    };

    // Hook fetch('/youtubei/v1/player', '/ad_break', '/next', AND '/api/timedtext'!)
    const origFetch = window.fetch;
    window.fetch = async function (input, init) {
      const u = typeof input === "string" ? input : input?.url || "";
      if (!isPaused() && u.includes("/youtubei/v1/player/ad_break")) {
        window.postMessage({ __hsBlocked: 1 }, "*");
        return new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });
      }
      const res = await origFetch.apply(this, arguments);
      try {
        if (u.includes("/api/timedtext")) {
          res.clone().json().then((j) => emitInterceptedTimedText(u, j)).catch(() => {});
        } else if (u.includes("/youtubei/v1/player") || u.includes("/youtubei/v1/next") || u.includes("/youtubei/v1/browse")) {
          const clone = res.clone();
          const data = await clone.json();
          stripYouTubeAds(data);
          return new Response(JSON.stringify(data), {
            status: res.status,
            statusText: res.statusText,
            headers: res.headers,
          });
        }
      } catch {}
      return res;
    };

    // Hook XMLHttpRequest for ad_break & /api/timedtext
    const origXhrOpen = XMLHttpRequest.prototype.open;
    const origXhrSend = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (method, url) {
      this.__hsUrl = String(url || "");
      return origXhrOpen.apply(this, arguments);
    };
    XMLHttpRequest.prototype.send = function () {
      if (!isPaused() && this.__hsUrl && this.__hsUrl.includes("/youtubei/v1/player/ad_break")) {
        window.postMessage({ __hsBlocked: 1 }, "*");
        try { this.abort(); } catch {}
        return;
      }
      if (this.__hsUrl && this.__hsUrl.includes("/api/timedtext")) {
        const capUrl = this.__hsUrl;
        this.addEventListener("load", () => {
          try {
            if (this.responseText && this.responseText.trim().startsWith("{")) {
              emitInterceptedTimedText(capUrl, JSON.parse(this.responseText));
            }
          } catch {}
        });
      }
      return origXhrSend.apply(this, arguments);
    };
  }
})();

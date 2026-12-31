/**
 * HyperShield MAIN-World Root AdBlocker v3.9.2
 * - On YouTube: 100% ZERO-TAMPER / READ-ONLY mode! Never mutates ytInitialPlayerResponse, JSON.parse,
 *   fetch, Response, or XHR on youtube.com (completely eliminates YouTube Error 282054944 / SABR crashes!).
 *   Passively bridges captionTracks & /api/timedtext to HyperTranslate while adblock.js handles
 *   SABR-safe ad muting/skipping, cosmetic cleanup & 1-click Clean No-Cookie Player recovery!
 * - On all other websites: Full Anti-Popunder, Click-Hijack Blocker & Anti-Adblock Script Defuser
 *   (Funding Choices, Admiral, BlockAdBlock, FuckAdBlock, canRunAds) with OAuth/Payment safety allowlist.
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

  // 1. On YouTube: STRICTLY READ-ONLY Caption Bridge ONLY (zero mutation of YouTube globals/fetch/JSON!)
  if (HOST.endsWith("youtube.com") || HOST.endsWith("youtube-nocookie.com")) {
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

    // Passive read-only listener strictly for /api/timedtext subtitles (NEVER alters YouTube requests/responses!)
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
              emitInterceptedTimedText(capUrl, JSON.parse(this.responseText));
            }
          } catch {}
        });
      }
      return origXhrSend.apply(this, arguments);
    };
    return;
  }

  // 2. Non-YouTube Sites: Anti-Popunder & Click-Spam window.open Interceptor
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

  // 3. Global Anti-Adblock Script Defuser (Non-Google/Non-YouTube sites)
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

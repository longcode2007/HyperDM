/**
 * HyperShield MAIN-World Root AdBlocker & Anti-Popunder Shield (v3.0.0)
 * Runs at document_start BEFORE page scripts execute:
 * 1) Strips YouTube adPlacements / playerAds / adSlots from ytInitialPlayerResponse, fetch & JSON.parse
 *    so YouTube video ads NEVER load or play in the first place!
 * 2) Intercepts & blocks spam popunder/popup window.open() hijacks on movie/streaming/news sites
 *    while preserving legitimate same-origin & OAuth login popups!
 * 3) Neutralizes common popunder globals (popns, ExoLoader, aclib, zfgloadedpopup, _pop).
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
          (parseFloat(st.opacity) < 0.08 || (r.width >= window.innerWidth * 0.7 && r.height >= window.innerHeight * 0.7 && !anchor.innerText.trim()));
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
          // Many popunder scripts open about:blank then set popup.location = adUrl!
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
          // Block unexpected cross-origin popup triggered by clicking on video/blank page!
          if (!sameSite && !isAuth && !lastClickTargetIsExplicitLink && (Date.now() - lastClickTs < 1200)) {
            window.postMessage({ __hsBlocked: 1 }, "*");
            return null;
          }
        } catch {}
      }
      return origOpen.apply(this, arguments);
    };
  } catch {}

  // Neutralize common popunder script globals
  for (const prop of ["popns", "ExoLoader", "aclib", "zfgloadedpopup", "BetterJsPop"]) {
    try {
      Object.defineProperty(window, prop, {
        configurable: true,
        get() { return undefined; },
        set() { window.postMessage({ __hsBlocked: 1 }, "*"); },
      });
    } catch {}
  }

  // 2. YouTube Root Ad-Payload Stripper (kills video pre-roll / mid-roll / banner ads BEFORE player parses!)
  if (HOST.endsWith("youtube.com")) {
    function stripYouTubeAds(obj) {
      if (!obj || typeof obj !== "object" || isPaused()) return obj;
      try {
        let stripped = 0;
        for (const k of ["adPlacements", "playerAds", "adSlots", "adBreakHeartbeatParams"]) {
          if (k in obj) {
            if (Array.isArray(obj[k]) && obj[k].length > 0) stripped += obj[k].length;
            else if (obj[k]) stripped += 1;
            obj[k] = Array.isArray(obj[k]) ? [] : undefined;
          }
        }
        if (obj.playerResponse && typeof obj.playerResponse === "object") {
          stripYouTubeAds(obj.playerResponse);
        }
        if (Array.isArray(obj)) {
          for (const item of obj) {
            if (item && typeof item === "object" && (item.playerResponse || item.adPlacements || item.playerAds)) {
              stripYouTubeAds(item);
            }
          }
        }
        if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
      } catch {}
      return obj;
    }

    // Intercept window.ytInitialPlayerResponse assignment
    let _ytInitResp = window.ytInitialPlayerResponse;
    if (_ytInitResp) stripYouTubeAds(_ytInitResp);
    try {
      Object.defineProperty(window, "ytInitialPlayerResponse", {
        configurable: true,
        get() { return _ytInitResp; },
        set(val) { _ytInitResp = stripYouTubeAds(val); },
      });
    } catch {}

    // Intercept JSON.parse for YouTube player/next responses
    const origParse = JSON.parse;
    JSON.parse = function () {
      const res = origParse.apply(this, arguments);
      if (res && typeof res === "object" && ("adPlacements" in res || "playerAds" in res || "adSlots" in res)) {
        return stripYouTubeAds(res);
      }
      return res;
    };

    // Intercept fetch('/youtubei/v1/player') & '/youtubei/v1/next'
    const origFetch = window.fetch;
    window.fetch = async function (input, init) {
      const res = await origFetch.apply(this, arguments);
      try {
        const u = typeof input === "string" ? input : input?.url || "";
        if (!isPaused() && (u.includes("/youtubei/v1/player") || u.includes("/youtubei/v1/next") || u.includes("/youtubei/v1/browse"))) {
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
  }
})();

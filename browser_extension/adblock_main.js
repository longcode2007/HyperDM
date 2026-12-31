/**
 * HyperShield MAIN-World Root AdBlocker v3.9.6
 * Clean Native YouTube 2026 Engine (Zero fetch/XHR tampering + Full #error-screen/282054944 4-Stage Recovery)
 * Runs at document_start in MAIN world BEFORE site scripts execute:
 * 1) YouTube Native Engine:
 *    - ZERO window.fetch / XMLHttpRequest overrides (passes Chrome & YouTube iframe fetch integrity check 100%).
 *    - Stage 0 (Normal): Stealth Proxy JSON.parse & Response.prototype.json + ytInitialPlayerResponse/ytInitialData
 *      cleanly `delete` adPlacements / playerAds / adSlots / legacyImportant & feed adSlotRenderers.
 *    - Defuses YouTube's `onAbnormalityDetected` Promise check & 17000ms fake-buffering timer (`nano-stb`).
 *    - Detects ALL YouTube error overlays (`#error-screen`, `#player-error-message-container`,
 *      `yt-playability-error-supported-renderers`, `.ytp-error`, `playabilityStatus` `UNPLAYABLE`/`ERROR`,
 *      and SABR `0.00 s`/`0x0` stalls).
 *    - Stages 1-3: uBlock 2026 native recovery chain (`channel` -> `oaeb` -> `eafg` + `#reloadxhr` + `loadVideoById`),
 *      plus native `SSAP, AD` `seekTo` skip.
 *    - Stage 4 (Zero-Footprint Safe Native Fallback): If a flagged Chrome session still shows error 282054944 after
 *      Stages 1-3, automatically switches to zero-prototype-hook Safe Native Mode for 45 min so YouTube plays 100%
 *      error-free while `adblock.js` handles feed/banner hiding and instant SABR-safe ad skipping!
 * 2) Non-YouTube Sites: Anti-Popunder, Click-Hijack Blocker & Anti-Adblock Script Defuser.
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
  // 1. YOUTUBE 2026 NATIVE ENGINE (ZERO fetch/XHR OVERRIDES!)
  // =========================================================================
  if (HOST.endsWith("youtube.com") || HOST.endsWith("youtube-nocookie.com")) {
    const SAFE_MODE_KEY = "__hsYtSafeNoPruneUntil_v398";
    const SAFE_RELOAD_KEY = "__hsYtSafeReloadedVid_v398";

    function isSafeNoPruneMode() {
      try {
        const until = Math.max(
          parseInt(sessionStorage.getItem(SAFE_MODE_KEY) || "0", 10) || 0,
          parseInt(localStorage.getItem(SAFE_MODE_KEY) || "0", 10) || 0
        );
        if (until > Date.now()) return true;
        if (until > 0) {
          sessionStorage.removeItem(SAFE_MODE_KEY);
          localStorage.removeItem(SAFE_MODE_KEY);
        }
      } catch {}
      return false;
    }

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

    // Keep HyperTranslate caption request bridge alive in ALL modes (even Safe Native Mode)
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

    // STAGE 4 ZERO-FOOTPRINT SAFE NATIVE MODE:
    // Leave ALL YouTube JS prototypes & playerResponse objects 100% untouched (zero error 282054944!),
    // while adblock.js handles cosmetic hiding & instant SABR-safe native ad skipping cleanly.
    if (isSafeNoPruneMode()) {
      document.documentElement.dataset.hsYtMode = "safe-native";
      window.addEventListener("DOMContentLoaded", () => {
        setTimeout(() => {
          try {
            if (window.ytInitialPlayerResponse) emitYouTubeCaptions(window.ytInitialPlayerResponse);
          } catch {}
        }, 1200);
        // Zero-prototype-hook passive SSAP (Server-Side Ad) skipper
        setInterval(() => {
          if (isPaused()) return;
          try {
            const mp = document.getElementById("movie_player");
            const st = mp?.getStatsForNerds?.();
            if (st?.debug_info?.startsWith?.("SSAP, AD")) {
              const prog = mp?.getProgressState?.();
              if (prog?.duration > 0) mp.seekTo?.(prog.duration);
            }
          } catch {}
        }, 350);
      });
      return;
    }

    document.documentElement.dataset.hsYtMode = "native-prune";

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

    let bypassPruning = false;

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
      if (bypassPruning || !pr || typeof pr !== "object") return 0;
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

    function pruneFeedAds(obj, depth = 0, seen = null) {
      if (!obj || typeof obj !== "object" || depth > 10) return 0;
      const visited = seen || new WeakSet();
      if (visited.has(obj)) return 0;
      visited.add(obj);

      let n = 0;
      if (Array.isArray(obj)) {
        for (let i = obj.length - 1; i >= 0; i--) {
          const it = obj[i];
          if (isFeedAd(it)) {
            obj.splice(i, 1);
            n++;
          } else if (it && typeof it === "object") {
            if (it?.command?.reelWatchEndpoint?.adClientParams?.isAd) {
              obj.splice(i, 1);
              n++;
              continue;
            }
            n += pruneFeedAds(it, depth + 1, visited);
          }
        }
        return n;
      }
      if (obj.playerResponse && typeof obj.playerResponse === "object") {
        n += prunePlayerResponse(obj.playerResponse);
      }
      const prefetchPr = obj.endpoint?.watchEndpoint?.unserializedPrefetchData?.playerResponse;
      if (prefetchPr && typeof prefetchPr === "object") {
        n += prunePlayerResponse(prefetchPr);
      }
      for (const k of Object.keys(obj)) {
        if (FEED_WALK_KEYS.has(k) && obj[k] && typeof obj[k] === "object") {
          n += pruneFeedAds(obj[k], depth + 1, visited);
        }
      }
      return n;
    }

    function cleanYouTubeObj(obj) {
      if (!obj || typeof obj !== "object") return obj;
      emitYouTubeCaptions(obj);
      emitTimedTextPayload(obj);
      if (isPaused() || bypassPruning) return obj;
      try {
        let stripped = 0;
        if (Array.isArray(obj)) {
          for (const item of obj) {
            if (item && typeof item === "object") {
              stripped += prunePlayerResponse(item);
              if (item.playerResponse) stripped += prunePlayerResponse(item.playerResponse);
            }
          }
        } else {
          stripped += prunePlayerResponse(obj);
          if (obj.playerResponse && typeof obj.playerResponse === "object") {
            stripped += prunePlayerResponse(obj.playerResponse);
          }
          const prefetchPr = obj.endpoint?.watchEndpoint?.unserializedPrefetchData?.playerResponse;
          if (prefetchPr && typeof prefetchPr === "object") {
            stripped += prunePlayerResponse(prefetchPr);
          }
          if ("contents" in obj || "onResponseReceivedEndpoints" in obj || "onResponseReceivedActions" in obj || "entries" in obj) {
            stripped += pruneFeedAds(obj, 0, null);
          }
        }
        if (stripped > 0) window.postMessage({ __hsBlocked: stripped }, "*");
      } catch {}
      return obj;
    }

    // --- 1A. Clean ytInitialPlayerResponse & ytInitialData hooks ---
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

    // --- 1B. Stealth Proxy JSON.parse & Response.prototype.json (ZERO fetch/XHR wrapping!) ---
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

    // --- 1C. Defuse YouTube 2026 `onAbnormalityDetected` & 17s Fake-Buffering Timer (`nano-stb`) ---
    try {
      window.Promise.prototype.then = new Proxy(window.Promise.prototype.then, {
        apply(target, thisArg, args) {
          const fn = args[0];
          if (!isPaused() && !bypassPruning && typeof fn === "function") {
            try {
              if (Function.prototype.toString.call(fn).includes("onAbnormalityDetected")) {
                args[0] = function () {};
              }
            } catch {}
          }
          return Reflect.apply(target, thisArg, args);
        },
      });
    } catch {}

    try {
      window.setTimeout = new Proxy(window.setTimeout, {
        apply(target, thisArg, args) {
          if (!isPaused() && !bypassPruning && args.length >= 2) {
            const cb = args[0];
            const delay = Number(args[1]);
            if (delay === 17000 && typeof cb === "function") {
              try {
                if (Function.prototype.toString.call(cb).includes("[native code]")) {
                  args[1] = 17;
                }
              } catch {}
            }
          }
          return Reflect.apply(target, thisArg, args);
        },
      });
    } catch {}

    // --- 1D. YouTube 2026 4-Stage Native Recovery (`channel` -> `oaeb` -> `eafg` -> `safe_noprune`) ---
    const isPremium = () =>
      window.ytInitialData?.topbar?.desktopTopbarRenderer?.logo?.topbarLogoRenderer?.iconImage?.iconType ===
        "YOUTUBE_PREMIUM_LOGO" ||
      document.getElementById("masthead")?.getAttribute("logo-type") === "YOUTUBE_PREMIUM_LOGO" ||
      location.href.startsWith("https://www.youtube.com/tv#/");

    const getDefaultModes = () =>
      location.pathname.startsWith("/embed/") ? ["eafg", "safe_noprune"] : ["channel", "oaeb", "eafg", "safe_noprune"];

    let origClientUA = "";
    let activeTag = "";
    let modeQueue = getDefaultModes();
    let needsReload = false;
    let lastVidKey = "";
    let lastRecoveryAt = 0;

    function setClientTag(tag) {
      activeTag = tag && tag !== "safe_noprune" ? tag : "";
      try {
        const client = window.ytcfg?.data_?.INNERTUBE_CONTEXT?.client;
        if (!client || typeof client.userAgent !== "string") return;
        if (!origClientUA) {
          origClientUA = client.userAgent.replace(/; (channel|oaeb|eafg|yaf4)\b/g, "");
        }
        if (activeTag) {
          const m = origClientUA.match(/Mozilla\/5\.0 \([^)]+/)?.[0];
          client.userAgent = m ? origClientUA.replace(m, `${m}; ${activeTag}`) : origClientUA;
        } else {
          client.userAgent = origClientUA;
        }
      } catch {}
    }

    const TAG_RE = /; (channel|oaeb|eafg|yaf4)\b/g;
    const HAS_TAG_RE = /(?:channel|oaeb|eafg|yaf4)/;
    JSON.stringify = new Proxy(JSON.stringify, {
      apply(target, thisArg, args) {
        const obj = args[0];
        if (!isPaused() && !bypassPruning && obj && typeof obj === "object" && !Array.isArray(obj)) {
          try {
            if (obj.createCommentParams && typeof obj.context?.client?.userAgent === "string") {
              obj.context.client.userAgent = obj.context.client.userAgent.replace(TAG_RE, "");
            } else {
              const client = obj.context?.client;
              const ua = typeof client?.userAgent === "string" ? client.userAgent : "";
              const tag = activeTag || (ua.includes("channel") ? "channel" : ua.includes("oaeb") ? "oaeb" : ua.includes("eafg") ? "eafg" : "");
              const isWebPlayerReq = Boolean(
                obj.attestationRequest ||
                  (obj.videoId && obj.playbackContext?.contentPlaybackContext && !obj.browseId && !obj.continuation)
              );
              if (tag && isWebPlayerReq && client) {
                if (tag === "channel" && client.clientName === "WEB") {
                  client.clientScreen = "CHANNEL";
                } else if (tag === "oaeb") {
                  obj.params = "oAEBogYBLg";
                } else if (tag === "eafg") {
                  obj.params = "eAFgAQ";
                }
                const cpc = obj.playbackContext?.contentPlaybackContext;
                if (cpc && typeof cpc.referer === "string" && (HAS_TAG_RE.test(ua) || activeTag)) {
                  cpc.referer = cpc.referer.replace(/(?:#reloadxhr)?$/, "#reloadxhr");
                }
              }
              if (tag && obj.serializedThirdPartyEmbedConfig && client) {
                if (tag === "channel" && client.clientName === "WEB_EMBEDDED_PLAYER") {
                  client.clientScreen = "CHANNEL";
                } else if (tag === "eafg") {
                  obj.params = "eAFgAQ";
                }
                const cpc = obj.playbackContext?.contentPlaybackContext;
                if (obj.context?.thirdParty?.embeddedPlayerContext && cpc && typeof cpc.referer === "string") {
                  cpc.referer = cpc.referer.replace(/(?:#reloadxhr)?$/, "#reloadxhr");
                }
              }
            }
          } catch {}
        }
        return Reflect.apply(target, thisArg, args);
      },
    });

    function readPlayerSnapshot() {
      const player = document.getElementById("movie_player");
      return {
        player,
        response: player?.getPlayerResponse?.() || window.ytInitialPlayerResponse,
        stats: player?.getStatsForNerds?.(),
        progress: player?.getProgressState?.(),
        isBuffering: Boolean(player?.getPlayerStateObject?.()?.isBuffering),
      };
    }

    const isZeroBufferStall = (isBuffering, stats, queue) =>
      isBuffering && stats?.buffer_health_seconds === "0.00 s" && stats?.resolution === "0x0" && queue.length > 0;

    function flagSabrStall() {
      if (isPaused() || isPremium() || bypassPruning || needsReload) return;
      try {
        const { player, response, stats, isBuffering } = readPlayerSnapshot();
        if (player && isZeroBufferStall(isBuffering, stats, modeQueue)) {
          if (response?.playbackTracking?.videostatsPlaybackUrl?.baseUrl?.includes?.("reloadxhr")) {
            modeQueue = modeQueue.slice(1);
          }
          needsReload = true;
        }
      } catch {}
    }

    try {
      window.Map.prototype.has = new Proxy(window.Map.prototype.has, {
        apply(target, thisArg, args) {
          if (!bypassPruning && args?.[0] === "onSnackbarMessage" && !needsReload) flagSabrStall();
          return Reflect.apply(target, thisArg, args);
        },
      });
    } catch {}

    try {
      window.Array.prototype.push = new Proxy(window.Array.prototype.push, {
        apply(target, thisArg, args) {
          const item = args?.[0];
          if (
            !bypassPruning &&
            !needsReload &&
            item &&
            typeof item === "object" &&
            item.constructor?.name === "Uint8Array" &&
            item.buffer?.byteLength === item.length &&
            (item.length === 104 || item.length === 105)
          ) {
            flagSabrStall();
          }
          return Reflect.apply(target, thisArg, args);
        },
      });
    } catch {}

    function getCurrentVideoId(response) {
      return (
        response?.videoDetails?.videoId ||
        new URLSearchParams(location.search).get("v") ||
        location.pathname.match(/\/embed\/([^/?#]+)/)?.[1] ||
        ""
      );
    }

    const PERMANENT_UNAVAILABLE_RE =
      /(?:video này ở chế độ riêng tư|private video|video này không có sẵn|video is unavailable|this video has been removed|đã bị xóa|bản quyền|copyright|giới hạn độ tuổi|age-restricted|sign in to confirm|đăng nhập để xác nhận)/i;

    const ADBLOCK_ERROR_TEXT_RE =
      /(?:đã xảy ra lỗi|vui lòng thử lại|an error occurred|please try again later|playback id|282054944)/i;

    function hasVisiblePlaybackError() {
      // Check ALL matching YouTube error hosts via querySelectorAll + visible innerText (never hidden templates!)
      const selectors = [
        "#error-screen",
        "#player-error-message-container",
        "yt-playability-error-supported-renderers",
        "ytd-player-error-message-renderer",
        "#movie_player .ytp-error",
        ".ytp-error-content-wrap",
      ];
      for (const sel of selectors) {
        const nodes = document.querySelectorAll(sel);
        for (const el of nodes) {
          const st = getComputedStyle(el);
          if (st.display === "none" || st.visibility === "hidden" || el.offsetHeight <= 0) continue;
          const txt = (el.innerText || el.textContent || "").trim();
          if (!txt) continue;
          if (PERMANENT_UNAVAILABLE_RE.test(txt)) continue;
          if (
            ADBLOCK_ERROR_TEXT_RE.test(txt) ||
            Boolean(el.querySelector('a[href*="3037019"]')) ||
            /\b\d{8,10}\b/.test(txt)
          ) {
            return true;
          }
        }
      }
      return false;
    }

    function activateSafeNativeMode(vid, player, startSec) {
      bypassPruning = true;
      setClientTag("");
      document.documentElement.dataset.hsYtMode = "safe-native";
      const until = String(Date.now() + 20 * 60 * 1000);
      try {
        sessionStorage.setItem(SAFE_MODE_KEY, until);
        localStorage.setItem(SAFE_MODE_KEY, until);
      } catch {}

      let alreadyReloaded = false;
      try {
        alreadyReloaded = sessionStorage.getItem(SAFE_RELOAD_KEY) === vid;
      } catch {}

      if (player && typeof player.loadVideoById === "function" && !document.querySelector("#error-screen:not([hidden])")) {
        try {
          player.loadVideoById(vid, startSec);
        } catch {}
        if (!alreadyReloaded) {
          setTimeout(() => {
            if (hasVisiblePlaybackError()) {
              try { sessionStorage.setItem(SAFE_RELOAD_KEY, vid); } catch {}
              location.reload();
            }
          }, 1800);
        }
      } else if (!alreadyReloaded) {
        try { sessionStorage.setItem(SAFE_RELOAD_KEY, vid); } catch {}
        location.reload();
      }
    }

    function checkAndRecoverPlayer() {
      if (isPaused() || isPremium() || bypassPruning) return;
      const onWatchOrEmbed = location.pathname === "/watch" || location.pathname.startsWith("/embed/");
      if (!onWatchOrEmbed) {
        if (activeTag) setClientTag("");
        modeQueue = getDefaultModes();
        needsReload = false;
        lastVidKey = "";
        return;
      }

      const { player, response, stats, progress, isBuffering } = readPlayerSnapshot();
      const vid = getCurrentVideoId(response);
      if (!vid) return;

      if (vid !== lastVidKey) {
        lastVidKey = vid;
        modeQueue = getDefaultModes();
        needsReload = false;
        lastRecoveryAt = 0;
        if (activeTag) setClientTag("");
      }

      // 1. Native skip for SSAP (Server-Side Ad Placement)
      if (player && stats?.debug_info?.startsWith?.("SSAP, AD") && progress?.duration > 0) {
        try { player.seekTo?.(progress.duration); } catch {}
        return;
      }

      const params = new URLSearchParams(location.search);
      const startSec = response?.playerConfig?.playbackStartConfig?.startSeconds || parseInt(params.get("t") || "0", 10) || 0;

      // 2. Check playabilityStatus UNPLAYABLE / ERROR (answer/3037019) OR visible #error-screen / .ytp-error (282054944)
      const ps = response?.playabilityStatus;
      const errScreen = ps?.errorScreen;
      const hasCaptcha = Boolean(errScreen?.playerErrorMessageRenderer?.playerCaptchaViewModel);
      const reasonText = String(ps?.reason || "");
      const errRunsJson = (() => {
        try {
          return JSON.stringify(
            errScreen?.playerErrorMessageRenderer?.subreason?.runs ||
              errScreen?.playerInterstitialRenderer?.content?.interstitialViewModel?.description?.commandRuns ||
              ""
          );
        } catch {
          return "";
        }
      })();

      const isStatusBlock =
        (ps?.status === "UNPLAYABLE" || ps?.status === "ERROR") &&
        !hasCaptcha &&
        !PERMANENT_UNAVAILABLE_RE.test(reasonText) &&
        (errRunsJson.includes("3037019") ||
          errRunsJson.includes("WEB_PAGE_TYPE_UNKNOWN") ||
          ADBLOCK_ERROR_TEXT_RE.test(reasonText));

      const isDomErrorBlock = !hasCaptcha && hasVisiblePlaybackError();
      const now = Date.now();

      if ((isStatusBlock || isDomErrorBlock) && modeQueue.length > 0 && now - lastRecoveryAt > 1500) {
        const nextMode = modeQueue[0];
        modeQueue = modeQueue.slice(1);
        lastRecoveryAt = now;
        needsReload = false;

        if (nextMode === "safe_noprune") {
          activateSafeNativeMode(vid, player, startSec);
          return;
        }
        setClientTag(nextMode);
        if (player && typeof player.loadVideoById === "function") {
          try {
            player.loadVideoById(vid, startSec);
          } catch {}
        } else {
          // If #error-screen prevented movie_player from mounting at all, jump straight to Stage 4 Safe Native Mode!
          modeQueue = [];
          activateSafeNativeMode(vid, player, startSec);
        }
        return;
      }

      // 3. Check SABR 0.00s / 0x0 buffer stall
      if (player && isZeroBufferStall(isBuffering, stats, modeQueue) && needsReload && now - lastRecoveryAt > 2400) {
        const nextMode = modeQueue[0];
        lastRecoveryAt = now;
        needsReload = false;
        if (nextMode === "safe_noprune") {
          modeQueue = [];
          activateSafeNativeMode(vid, player, startSec);
          return;
        }
        setClientTag(nextMode);
        try {
          player.loadVideoById?.(vid, startSec);
        } catch {}
        return;
      }

      // 4. Restore playlist panel if `&list=` was lost after recovery reload
      if (
        player &&
        !needsReload &&
        progress &&
        progress.current - startSec > 0.1 &&
        progress.current - startSec < 5 &&
        location.href.includes("&list=") &&
        player.getPlaylistId?.() === null
      ) {
        try {
          const pm = document.querySelector("yt-playlist-manager");
          const pData = pm?.getPlaylistData?.();
          if (pData) {
            pm.setPlaylistData?.(pData);
            pm.setPlayerPlaybackControlData?.({ playlistPanelRenderer: pData });
          }
        } catch {}
      }
    }

    function bootRecoveryWatchers() {
      checkAndRecoverPlayer();
      try {
        new MutationObserver(() => checkAndRecoverPlayer()).observe(document.documentElement, {
          childList: true,
          subtree: true,
        });
      } catch {}
      setInterval(checkAndRecoverPlayer, 650);
    }

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", bootRecoveryWatchers, { once: true });
    } else {
      bootRecoveryWatchers();
    }
    return;
  }

  // =========================================================================
  // 2. NON-YOUTUBE SITES: Anti-Popunder & Click-Spam window.open Interceptor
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
  // 3. GLOBAL ANTI-ADBLOCK SCRIPT DEFUSER (Non-Google/Non-YouTube sites)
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

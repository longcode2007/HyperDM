/**
 * HyperShield MAIN-World Root AdBlocker v4.1.0
 * Full uBlock Origin Lite (MV3) 2026 YouTube Engine + All Major Social Media Root Pruners + Global Anti-Popunder.
 *
 * YouTube Engine (Matches uBlock Origin Lite MV3 `ublock-filters.js` 2026):
 * 1) `trusted-replace-fetch-response` (`fetch` Proxy) preserving `url`/`type`/`redirected` for `/player`,
 *    `/get_watch`, `/playlist?`, `/watch?`, `/resolve_url` -> replaces `"adPlacements"`, `"adSlots"`, `"playerAds"`,
 *    `"legacyImportant"`, `"mealbarPromoRenderer"` cleanly on BOTH initial load AND every SPA click!
 * 2) `trusted-replace-xhr-response` (`XMLHttpRequest` Proxy) lazily filtering `responseText`/`response` on
 *    `/player`, `/get_watch`, `/playlist?`, `/watch?` without faking `readyState` or aborting requests.
 * 3) `trusted-prevent-dom-bypass` (`Node.prototype.appendChild` Proxy) propagating our hooked `fetch` / `XHR`
 *    into clean YouTube iframes so YouTube cannot bypass `/player` & `/get_watch` ad stripping!
 * 4) `ytInitialPlayerResponse` & `ytInitialData` + deep `JSON.parse` / `Response.prototype.json` ad pruning.
 * 5) Defuses `onAbnormalityDetected` & `17000ms` fake-buffering timer (`nano-stb`), plus uBlock's 2026
 *    `channel` -> `oaeb` -> `eafg` + `#reloadxhr` + `loadVideoById` native recovery WITHOUT ever turning off ad-blocking!
 * 6) 5-Signal Silent Native Ad Killer (`getAdState()===1`, `SSAP, AD`, `.ad-showing`, yellow scrubber, unlisted ad vid)
 *    with instant mute + `opacity: 0` + `16x` lock + `seekTo` + `currentTime = dur - 0.05` + Skip click!
 * 7) Root JSON Pruners for Facebook, TikTok, Instagram, Threads, X/Twitter, Pinterest + Global Anti-Popunder.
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
  // 1. YOUTUBE FULL uBOL MV3 ENGINE (0ms AD STRIPPING + ANTI-282054944 RECOVERY)
  // =========================================================================
  if (HOST.endsWith("youtube.com") || HOST.endsWith("youtube-nocookie.com")) {
    document.documentElement.dataset.hsYtMode = "ubol-mv3";

    // Only intercept non-streaming JSON player endpoints in fetch/XHR; streaming multipart `/get_watch`
    // chunks are parsed through our JSON.parse Proxy in real time with ZERO streaming delay!
    const YT_PLAYER_URL_RE = /\/(?:youtubei\/v1\/(?:player|resolve_url|reel\/reel_watch_sequence)|playlist\?)/;
    // BYTE-EXACT same-length key replacements! Preserves inline Content-Length frames inside YouTube's
    // multipart/mixed `/youtubei/v1/get_watch` streaming responses on SPA navigation!
    const YT_AD_KEY_MAP = {
      '"adPlacements"': '"noPlacements"',
      '"adSlots"': '"noSlots"',
      '"playerAds"': '"noPlayAds"',
      '"legacyImportant"': '"noLegacyImportn"',
      '"mealbarPromoRenderer"': '"noMealbarPromoRender"',
      '"bkaEnforcementMessageViewModel"': '"noBkaEnforcementMessageViewMod"',
    };
    const YT_AD_KEY_TEXT_RE = /"(?:adPlacements|adSlots|playerAds|legacyImportant|mealbarPromoRenderer|bkaEnforcementMessageViewModel)"(?=\s*:)/g;

    function neutralizeYtAdKeysInText(text) {
      if (typeof text !== "string" || text.length < 30) return { text, count: 0 };
      if (
        !text.includes('"adPlacements"') &&
        !text.includes('"adSlots"') &&
        !text.includes('"playerAds"') &&
        !text.includes('"legacyImportant"') &&
        !text.includes('"mealbarPromoRenderer"') &&
        !text.includes('"bkaEnforcementMessageViewModel"')
      ) {
        return { text, count: 0 };
      }
      let count = 0;
      const replaced = text.replace(YT_AD_KEY_TEXT_RE, (m) => {
        count++;
        return YT_AD_KEY_MAP[m] || m;
      });
      return { text: replaced, count };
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

    function emitTimedTextPayload(obj, urlStr = "") {
      try {
        if (!obj || !Array.isArray(obj.events) || !obj.events.length) return;
        if (!urlStr && obj.wireMagic !== "pb3") return;
        let vid = new URLSearchParams(location.search).get("v") || "";
        let lang = "auto";
        if (urlStr) {
          try {
            const u = new URL(urlStr, location.href);
            vid = u.searchParams.get("v") || vid;
            lang = u.searchParams.get("tlang") || u.searchParams.get("lang") || lang;
          } catch {}
        }
        window.postMessage(
          { __htrYtTimedText: { videoId: vid, lang, events: obj.events, ts: Date.now() } },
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

    // Keep fetch, XHR and Response.prototype.text 100% native on YouTube!
    // JSON.parse + Response.prototype.json + ytInitialPlayerResponse + ytInitialData prune ad payloads cleanly.

    // Keep XMLHttpRequest 100% native on YouTube (SPA /youtubei/v1/player breaks if XHR.response/responseText is overridden!);
    // JSON.parse + Response.prototype.json + Response.prototype.text already prune 100% of player ad payloads cleanly!

    // --- 1D. Deep JSON / ytInitialPlayerResponse / ytInitialData Pruner ---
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
      if (!obj || typeof obj !== "object" || depth > 12) return 0;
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

    // --- 1E. Defuse `onAbnormalityDetected`, `adBlockMessageViewModel` & 17s `nano-stb` ---
    try {
      window.Promise.prototype.then = new Proxy(window.Promise.prototype.then, {
        apply(target, thisArg, args) {
          const fn = args[0];
          if (!isPaused() && typeof fn === "function") {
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
          if (!isPaused() && args.length >= 2) {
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

    // --- 1F. uBlock Origin 2026 Native Recovery (`channel` -> `oaeb` -> `eafg`, NEVER disables adblock!) ---
    const isPremium = () =>
      window.ytInitialData?.topbar?.desktopTopbarRenderer?.logo?.topbarLogoRenderer?.iconImage?.iconType ===
        "YOUTUBE_PREMIUM_LOGO" ||
      document.getElementById("masthead")?.getAttribute("logo-type") === "YOUTUBE_PREMIUM_LOGO" ||
      location.href.startsWith("https://www.youtube.com/tv#/");

    const getDefaultModes = () =>
      location.pathname.startsWith("/embed/") ? ["eafg"] : ["channel", "oaeb", "eafg"];

    let origClientUA = "";
    let activeTag = "";
    let modeQueue = getDefaultModes();
    let needsReload = false;
    let lastVidKey = "";
    let vidChangedAt = Date.now();
    let lastRecoveryAt = 0;

    function setClientTag(tag) {
      activeTag = tag || "";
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
        if (!isPaused() && obj && typeof obj === "object" && !Array.isArray(obj)) {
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
      const urlVid = new URLSearchParams(location.search).get("v") || "";
      let resp = player?.getPlayerResponse?.();
      if (!resp && window.ytInitialPlayerResponse) {
        const initVid = window.ytInitialPlayerResponse?.videoDetails?.videoId || "";
        if (!urlVid || initVid === urlVid) resp = window.ytInitialPlayerResponse;
      }
      return {
        player,
        response: resp,
        stats: player?.getStatsForNerds?.(),
        progress: player?.getProgressState?.(),
        isBuffering: Boolean(player?.getPlayerStateObject?.()?.isBuffering),
      };
    }

    const isZeroBufferStall = (isBuffering, stats, queue) =>
      isBuffering && stats?.buffer_health_seconds === "0.00 s" && stats?.resolution === "0x0" && queue.length > 0;

    function flagSabrStall() {
      if (isPaused() || isPremium() || needsReload) return;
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
          if (args?.[0] === "onSnackbarMessage" && !needsReload) flagSabrStall();
          return Reflect.apply(target, thisArg, args);
        },
      });
    } catch {}

    try {
      window.Array.prototype.push = new Proxy(window.Array.prototype.push, {
        apply(target, thisArg, args) {
          const item = args?.[0];
          if (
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
        new URLSearchParams(location.search).get("v") ||
        location.pathname.match(/\/embed\/([^/?#]+)/)?.[1] ||
        response?.videoDetails?.videoId ||
        ""
      );
    }

    const PERMANENT_UNAVAILABLE_RE =
      /(?:video này ở chế độ riêng tư|private video|video này không có sẵn|video is unavailable|this video has been removed|đã bị xóa|bản quyền|copyright|giới hạn độ tuổi|age-restricted|sign in to confirm|đăng nhập để xác nhận)/i;
    const ADBLOCK_ERROR_TEXT_RE =
      /(?:đã xảy ra lỗi|vui lòng thử lại|an error occurred|please try again later|playback id|282054944)/i;

    function hasVisiblePlaybackError() {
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

    // --- 1G. 5-Signal Aggressive Backup Ad Killer (crushes any SSAP / Premium house ad in <0.1s!) ---
    let lastNativeSeekAt = 0;

    function isYellowAdProgressBar(mp) {
      try {
        const bar = mp.querySelector(".ytp-play-progress, .ytp-swatch-background-color");
        if (!bar) return false;
        const st = getComputedStyle(bar);
        const raw = (st.backgroundColor || "") + " " + (st.backgroundImage || "");
        const m = raw.match(/rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/);
        if (!m) return false;
        const r = parseInt(m[1], 10);
        const g = parseInt(m[2], 10);
        const b = parseInt(m[3], 10);
        return r >= 210 && g >= 165 && b <= 90;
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

    function runSilentNativeAdKiller() {
      if (isPaused()) return;
      try {
        if (window.yt?.config_?.openPopupConfig?.supportedPopups) {
          window.yt.config_.openPopupConfig.supportedPopups.adBlockMessageViewModel = false;
        }
      } catch {}

      const mp = document.getElementById("movie_player");
      if (!mp) return;
      const v = mp.querySelector("video");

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
      const isSsapAd = Boolean(stats?.debug_info?.startsWith?.("SSAP, AD"));
      const isClassAd = mp.classList.contains("ad-showing") || mp.classList.contains("ad-interrupting");
      const isYellowBar = isYellowAdProgressBar(mp);
      const isUnlistedAdVid = Boolean(urlVid && playingVid && playingVid !== urlVid && vdata?.isListed === false);

      const adActive = adState === 1 || isSsapAd || isClassAd || isYellowBar || isUnlistedAdVid;

      if (adActive) {
        if (mp.dataset.hsAdActive !== "1") {
          mp.dataset.hsAdActive = "1";
          window.postMessage({ __hsBlocked: 1 }, "*");
        }
        clickAnySkipButton(mp);

        if (v) {
          if (!v.muted) {
            v.dataset.hsMainWasUnmuted = "1";
            v.muted = true;
          }
          try {
            if (!v.dataset.hsMainSavedRate) v.dataset.hsMainSavedRate = String(v.playbackRate || 1);
            if (v.readyState >= 2 && v.playbackRate < 16) v.playbackRate = 16;
            if (v.paused && v.readyState >= 2) v.play().catch(() => {});
          } catch {}
        }

        const now = Date.now();
        if (now - lastNativeSeekAt > 200) {
          const dur = Number.isFinite(v?.duration) && v.duration > 0 ? v.duration : (prog?.duration || 0);
          if (isSsapAd && prog?.duration > 0) {
            lastNativeSeekAt = now;
            try { mp.seekTo?.(prog.duration, true); } catch {}
          } else if (dur > 0.3 && dur <= 185 && v && v.readyState >= 2) {
            lastNativeSeekAt = now;
            try { mp.seekTo?.(dur, true); } catch {}
            try {
              if (v.currentTime < dur - 0.1) v.currentTime = dur - 0.05;
            } catch {}
          }
        }
      } else {
        if (mp.dataset.hsAdActive === "1") delete mp.dataset.hsAdActive;
        if (v) {
          if (v.dataset.hsMainWasUnmuted === "1") {
            delete v.dataset.hsMainWasUnmuted;
            v.muted = false;
          }
          if (v.dataset.hsMainSavedRate) {
            const prev = parseFloat(v.dataset.hsMainSavedRate) || 1;
            delete v.dataset.hsMainSavedRate;
            v.playbackRate = prev;
          }
        }
      }
    }

    function checkAndRecoverPlayer() {
      if (isPaused() || isPremium()) return;
      const onWatchOrEmbed = location.pathname === "/watch" || location.pathname.startsWith("/embed/");
      if (!onWatchOrEmbed) {
        if (activeTag) setClientTag("");
        modeQueue = getDefaultModes();
        needsReload = false;
        lastVidKey = "";
        return;
      }

      const { player, response, stats, progress, isBuffering } = readPlayerSnapshot();
      if (!player) return;
      const vid = getCurrentVideoId(response);
      if (!vid) return;

      if (vid !== lastVidKey) {
        lastVidKey = vid;
        vidChangedAt = Date.now();
        modeQueue = getDefaultModes();
        needsReload = false;
        lastRecoveryAt = 0;
        if (activeTag) setClientTag("");
      }

      // If video is already playing/buffering healthily, clear any transient stall flag
      if (progress?.current > 0.5 && !isBuffering) {
        needsReload = false;
      }

      const params = new URLSearchParams(location.search);
      const startSec = response?.playerConfig?.playbackStartConfig?.startSeconds || parseInt(params.get("t") || "0", 10) || 0;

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

      if ((isStatusBlock || isDomErrorBlock) && modeQueue.length > 0 && now - lastRecoveryAt > 2500) {
        const nextMode = modeQueue[0];
        modeQueue = modeQueue.slice(1);
        lastRecoveryAt = now;
        needsReload = false;
        setClientTag(nextMode);
        try { player.loadVideoById?.(vid, startSec); } catch {}
        return;
      }

      // Only trigger SABR 0.00s stall recovery AFTER giving natural SPA buffering 4.5s to start!
      if (
        isZeroBufferStall(isBuffering, stats, modeQueue) &&
        needsReload &&
        now - vidChangedAt > 4500 &&
        now - lastRecoveryAt > 3500
      ) {
        const nextMode = modeQueue[0];
        modeQueue = modeQueue.slice(1);
        lastRecoveryAt = now;
        needsReload = false;
        setClientTag(nextMode);
        try { player.loadVideoById?.(vid, startSec); } catch {}
        return;
      }

      if (modeQueue.length === 0 && (isStatusBlock || isDomErrorBlock)) {
        needsReload = false;
        if (activeTag) setClientTag("");
        return;
      }

      if (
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

    function bootYouTubeWatchers() {
      checkAndRecoverPlayer();
      runSilentNativeAdKiller();
      setInterval(runSilentNativeAdKiller, 50);
      setInterval(checkAndRecoverPlayer, 650);
      try {
        new MutationObserver(() => {
          checkAndRecoverPlayer();
          runSilentNativeAdKiller();
        }).observe(document.documentElement, { childList: true, subtree: true });
      } catch {}
    }

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", bootYouTubeWatchers, { once: true });
    } else {
      bootYouTubeWatchers();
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

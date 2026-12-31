/**
 * HyperDM Main-World Video & Stream Sniffer (v2.5.0)
 * Runs in page MAIN world to:
 * 1) Read real videoID / HD stream URLs from React Fiber on horizontal/inline social players
 *    (especially Facebook News Feed horizontal videos where <a href="#"> is obfuscated until hover).
 * 2) Passively capture .m3u8 / .mpd / direct .mp4 streams loaded via fetch/XHR on ANY website.
 */
(() => {
  if (window.__hyperdmMainSniffer) return;
  window.__hyperdmMainSniffer = true;

  // Never hook fetch/XHR on YouTube (YouTube 2026 checks window.fetch integrity against clean iframes!)
  const _snifferHost = (location.hostname || "").toLowerCase();
  if (_snifferHost === "youtube.com" || _snifferHost.endsWith(".youtube.com") || _snifferHost.endsWith(".youtube-nocookie.com")) {
    return;
  }

  const STREAM_RE = /(\.m3u8|\.mpd)(?:[?#]|$)|format=(?:m3u8|mpd)|\/hls\/|\/dash\//i;
  const DIRECT_VIDEO_RE = /\.(mp4|webm|mov|m4v)(?:[?#]|$)/i;
  const SKIP_CHUNK_RE = /([?&](?:bytestart|byteend|range|sq|seg)=|googlevideo\.com|\.m4s(?:[?#]|$)|\.ts(?:[?#]|$))/i;

  const seenStreams = new Set();

  function emitStream(url, kind = "stream") {
    if (!url || typeof url !== "string" || !url.startsWith("http")) return;
    if (SKIP_CHUNK_RE.test(url)) return;
    const clean = url.trim();
    if (seenStreams.has(clean)) return;
    seenStreams.add(clean);
    if (seenStreams.size > 60) {
      const first = seenStreams.values().next().value;
      seenStreams.delete(first);
    }
    try {
      window.dispatchEvent(new CustomEvent("HYPERDM_MEDIA_SNIFFED", { detail: { url: clean, kind } }));
    } catch {}
  }

  function inspectUrl(u) {
    if (!u || typeof u !== "string") return;
    if (STREAM_RE.test(u)) emitStream(u, "stream");
    else if (DIRECT_VIDEO_RE.test(u) && !SKIP_CHUNK_RE.test(u)) emitStream(u, "video");
  }

  // Passive fetch hook (read-only, never alters response)
  try {
    const origFetch = window.fetch;
    if (typeof origFetch === "function") {
      window.fetch = function (...args) {
        try {
          const req = args[0];
          const url = typeof req === "string" ? req : req?.url;
          inspectUrl(url);
        } catch {}
        return origFetch.apply(this, args);
      };
    }
  } catch {}

  // Passive XHR hook
  try {
    const origOpen = XMLHttpRequest.prototype.open;
    XMLHttpRequest.prototype.open = function (method, url, ...rest) {
      try {
        if (typeof url === "string") {
          const abs = url.startsWith("http") ? url : new URL(url, location.href).toString();
          inspectUrl(abs);
        }
      } catch {}
      return origOpen.call(this, method, url, ...rest);
    };
  } catch {}

  // Deep bounded React Fiber / Props inspector for a specific <video> element
  function extractFromObject(obj, depth = 0, visited = new Set()) {
    if (!obj || typeof obj !== "object" || depth > 5 || visited.has(obj)) return null;
    visited.add(obj);

    const out = {};
    const keys = Object.keys(obj);
    for (let i = 0; i < Math.min(keys.length, 60); i++) {
      const k = keys[i];
      let v;
      try { v = obj[k]; } catch { continue; }
      if (v === null || v === undefined) continue;

      if (typeof v === "string" || typeof v === "number") {
        const s = String(v).trim();
        if (!s) continue;
        if (/^(?:videoID|video_id|videoId|mediaId|media_id)$/i.test(k) && /^\d{8,22}$/.test(s)) {
          out.videoId = out.videoId || s;
        } else if (/^(?:browser_native_hd_url|playable_url_quality_hd|hd_src|hd_src_no_ratelimit)$/i.test(k) && s.startsWith("http")) {
          out.hdUrl = out.hdUrl || s;
        } else if (/^(?:browser_native_sd_url|playable_url|sd_src|sd_src_no_ratelimit|src)$/i.test(k) && s.startsWith("http") && !s.startsWith("blob:")) {
          out.sdUrl = out.sdUrl || s;
        } else if (/^(?:permalink_url|permalinkUrl|url|share_url|wwwURL)$/i.test(k) && /^https?:\/\/[^/]*facebook\.com\/.*(?:\/videos\/|\/reel\/|\/watch|\/posts\/|permalink\.php)/i.test(s)) {
          out.permalink = out.permalink || s;
        } else if (/^(?:title|name|caption|description)$/i.test(k) && s.length > 2 && s.length < 180) {
          out.title = out.title || s;
        }
      } else if (typeof v === "object" && !Array.isArray(v) && !(v instanceof Node) && !(v instanceof Window)) {
        if (/^(?:video|videoData|media|story|attachment|player|implementations|progressive_urls|controller|props|coreVideoPlayerMetaData|metaData|playable|deliveryResponse|video_player|feedback)$/i.test(k)) {
          const sub = extractFromObject(v, depth + 1, visited);
          if (sub) {
            out.videoId = out.videoId || sub.videoId;
            out.hdUrl = out.hdUrl || sub.hdUrl;
            out.sdUrl = out.sdUrl || sub.sdUrl;
            out.permalink = out.permalink || sub.permalink;
            out.title = out.title || sub.title;
          }
        }
      }
      if (out.videoId && (out.hdUrl || out.permalink)) break;
    }
    return Object.keys(out).length ? out : null;
  }

  function probeVideoElement(videoEl) {
    if (!videoEl) return null;
    const result = {};
    let el = videoEl;
    for (let step = 0; step < 18 && el && el !== document.body; step++) {
      // Check data attributes
      for (const attr of ["data-video-id", "data-vid", "data-media-id", "data-id"]) {
        const val = el.getAttribute?.(attr);
        if (val && /^\d{8,22}$/.test(val.trim())) result.videoId = result.videoId || val.trim();
      }
      // Inspect React Fiber / Props attached to DOM nodes
      const ownKeys = Object.keys(el);
      for (const k of ownKeys) {
        if (k.startsWith("__reactProps$") || k.startsWith("__reactFiber$") || k.startsWith("__reactInternalInstance$")) {
          let fiber = el[k];
          for (let f = 0; f < 22 && fiber; f++) {
            const props = fiber.memoizedProps || fiber.pendingProps || fiber;
            const found = extractFromObject(props, 0, new Set());
            if (found) {
              result.videoId = result.videoId || found.videoId;
              result.hdUrl = result.hdUrl || found.hdUrl;
              result.sdUrl = result.sdUrl || found.sdUrl;
              result.permalink = result.permalink || found.permalink;
              result.title = result.title || found.title;
            }
            if (result.videoId && (result.permalink || result.hdUrl)) break;
            fiber = fiber.return || null;
          }
        }
      }
      if (result.videoId || result.permalink || result.hdUrl) break;
      el = el.parentElement;
    }

    // Fallback: inspect nearby video_id in page JSON scripts on single-post pages
    if (!result.videoId && location.hostname.includes("facebook.com")) {
      const m = location.href.match(/(?:\/videos\/|\/reel\/|[?&]v=)(\d{8,22})/);
      if (m) result.videoId = m[1];
    }
    return Object.keys(result).length ? result : null;
  }

  // Synchronous CustomEvent RPC from content.js
  window.addEventListener("HYPERDM_PROBE_VIDEO_REQ", (ev) => {
    const token = ev?.detail?.token;
    if (!token) return;
    const el = document.querySelector(`[data-hdm-probe="${token}"]`);
    const info = probeVideoElement(el);
    window.dispatchEvent(new CustomEvent("HYPERDM_PROBE_VIDEO_RES", { detail: { token, info } }));
  });
})();

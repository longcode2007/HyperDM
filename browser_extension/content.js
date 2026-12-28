(() => {
  if (window.__hyperdmV21Injected) return;
  window.__hyperdmV21Injected = true;

  const F = globalThis.HyperDMFormats;
  if (!F) return;

  let cfg = {
    showFloatingPill: true,
    showVideoOverlayButtons: true,
    showHoverLinks: true,
    showHoverImage: true,
  };

  let lastScannedItems = [];
  let sniffedMainStreams = [];

  // Receive live HLS / DASH / MP4 URLs captured by Main-World page_sniffer.js
  window.addEventListener("HYPERDM_MEDIA_SNIFFED", (ev) => {
    const d = ev?.detail;
    if (!d?.url) return;
    if (!sniffedMainStreams.some((x) => x.url === d.url)) {
      sniffedMainStreams.unshift({
        url: d.url,
        label: document.title ? `${document.title.slice(0, 50)} (Luồng phát)` : "Luồng video phát trực tiếp",
        category: "video",
        ext: d.url.toLowerCase().includes(".m3u8") ? "M3U8" : d.url.toLowerCase().includes(".mpd") ? "MPD" : "MP4",
        special: d.kind === "stream" ? "stream" : "direct",
      });
      if (sniffedMainStreams.length > 20) sniffedMainStreams.pop();
    }
  });

  /**
   * Synchronous bridge into Main-World React Fiber inspector (page_sniffer.js)
   * Resolves horizontal Facebook Feed videos even when <a href="#"> is obfuscated!
   */
  function probeVideoInMainWorld(el) {
    if (!el || !(el instanceof Element)) return null;
    const token = `hdm_${Math.random().toString(36).slice(2, 10)}`;
    let found = null;
    const onRes = (ev) => {
      if (ev?.detail?.token === token) found = ev.detail.info || null;
    };
    window.addEventListener("HYPERDM_PROBE_VIDEO_RES", onRes);
    try {
      el.setAttribute("data-hdm-probe", token);
      window.dispatchEvent(new CustomEvent("HYPERDM_PROBE_VIDEO_REQ", { detail: { token } }));
    } catch {} finally {
      el.removeAttribute("data-hdm-probe");
      window.removeEventListener("HYPERDM_PROBE_VIDEO_RES", onRes);
    }
    return found;
  }

  let contextAlive = true;
  let mainIntervalId = null;

  function safeSendMessage(msg, cb) {
    if (!contextAlive || !chrome?.runtime?.id) {
      contextAlive = false;
      if (mainIntervalId) clearInterval(mainIntervalId);
      return;
    }
    try {
      chrome.runtime.sendMessage(msg, (res) => {
        if (chrome.runtime.lastError) {
          if (cb) cb(null, chrome.runtime.lastError);
          return;
        }
        if (cb) cb(res, null);
      });
    } catch (err) {
      contextAlive = false;
      if (mainIntervalId) clearInterval(mainIntervalId);
      if (cb) cb(null, err);
    }
  }

  function loadCfg() {
    if (!contextAlive || !chrome?.runtime?.id) return;
    try {
      chrome.storage.sync.get(cfg, (res) => {
        if (chrome.runtime.lastError) return;
        cfg = { ...cfg, ...res };
        refreshFloatingPill();
        syncVideoOverlayButtons();
      });
    } catch {
      contextAlive = false;
    }
  }

  function escapeHtml(s) {
    return String(s || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  function fmtBytes(bytes) {
    if (!bytes || bytes <= 0) return "";
    const u = ["B", "KB", "MB", "GB"];
    let i = 0, v = bytes;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
  }

  function showToast(text, ok = true) {
    let el = document.getElementById("hyperdm-ext-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "hyperdm-ext-toast";
      document.documentElement.appendChild(el);
    }
    el.textContent = text;
    el.className = ok ? "hyperdm-toast show ok" : "hyperdm-toast show err";
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.remove("show"), 3600);
  }

  function sendDownload(url, opts = {}, openEditor = false) {
    if (!url || url.startsWith("blob:") || url.startsWith("data:")) {
      const active = findActiveViewportSocialVideo();
      url = active?.url || location.href;
    }
    if (F.isFeedHomepage(url)) {
      const active = findActiveViewportSocialVideo();
      if (active?.url && !F.isFeedHomepage(active.url)) {
        url = active.url;
      } else {
        showToast("Hãy bấm vào nút ⚡ ngay trên video cụ thể hoặc mở trang chi tiết video để tải!", false);
        return;
      }
    }
    const type = openEditor ? "HYPERDM_OPEN_EDITOR" : "HYPERDM_ADD";
    safeSendMessage({ type, url, opts }, (res, err) => {
      if (err || !res?.ok) {
        showToast(res?.error ? `Lỗi: ${res.error}` : "Hãy mở HyperDM.exe trên máy trước khi tải!", false);
      } else if (openEditor) {
        showToast("⚡ Đang mở ứng dụng Desktop HyperDM...", true);
      } else {
        showToast("⚡ Đã chuyển sang HyperDM tải siêu tốc!", true);
      }
    });
  }

  // =========================================================================
  // PER-PLATFORM SMART SOCIAL VIDEO / POST URL RESOLVER
  // Solves blob: URLs & feed homepages (TikTok, FB, IG, YouTube, X, Pinterest, Reddit, Threads)
  // =========================================================================
  function findAncestor(el, predicate, maxDepth = 16) {
    let cur = el;
    for (let i = 0; i < maxDepth && cur && cur !== document.body; i++) {
      if (predicate(cur)) return cur;
      cur = cur.parentElement;
    }
    return null;
  }

  function resolveSocialPostFromElement(el) {
    if (!el || !(el instanceof Element)) return null;
    const host = location.hostname.toLowerCase();

    // 1. TIKTOK (For You, Following, Explore, Profile, Single Video)
    if (host.includes("tiktok.com")) {
      // Single video page already has full URL
      if (/\/@[^/]+\/(video|photo)\/\d+/.test(location.pathname)) {
        const desc = document.querySelector('[data-e2e="browse-video-desc"], [data-e2e="video-desc"]')?.textContent?.trim();
        return { url: F.cleanSocialUrl(location.href), label: desc || document.title || "TikTok Video", category: "video", ext: "TIKTOK", special: "social" };
      }
      // Feed card container
      const card =
        el.closest('article, [data-e2e="recommend-list-item-container"], [data-e2e="user-post-item"], [class*="DivItemContainer"], [class*="DivContentContainer"]') ||
        findAncestor(el, (n) => n.querySelector && (n.querySelector('a[href*="/video/"]') || n.querySelector('[data-e2e="video-author-uniqueid"]')), 14);

      let foundUrl = null;
      let label = "";

      if (card) {
        const directLink = card.querySelector('a[href*="/video/"], a[href*="/photo/"]');
        if (directLink?.href) foundUrl = F.cleanSocialUrl(directLink.href);
      }

      // Extract TikTok 17-21 digit ID from xgwrapper / ancestor IDs even if TikTok changed card class names!
      if (!foundUrl) {
        let vidId = null;
        const idNodes = [el];
        let cur = el;
        for (let i = 0; i < 12 && cur && cur !== document.body; i++) {
          idNodes.push(cur);
          cur = cur.parentElement;
        }
        if (card) {
          idNodes.push(...Array.from(card.querySelectorAll('[id*="xgwrapper"], [id*="video"], [data-vid], [data-item-id]')));
        }
        for (const node of idNodes) {
          const rawId = `${node.id || ""} ${node.getAttribute?.("data-vid") || ""} ${node.getAttribute?.("data-item-id") || ""}`;
          const m = rawId.match(/(\d{17,21})/);
          if (m) { vidId = m[1]; break; }
        }
        if (vidId) {
          const scope = card || el.parentElement?.parentElement?.parentElement || document;
          const authorEl = scope.querySelector?.('a[href*="/@"], [data-e2e="video-author-uniqueid"]');
          let handle = "";
          if (authorEl?.getAttribute?.("href")) {
            const hm = authorEl.getAttribute("href").match(/\/@([^/?#]+)/);
            if (hm) handle = hm[1];
          } else if (authorEl?.textContent) {
            handle = authorEl.textContent.trim().replace(/^@/, "");
          }
          // TikTok returns 404 for /video/<id> without /@<handle>; /@_/video/<id> always resolves!
          foundUrl = `https://www.tiktok.com/@${handle || "_"}/video/${vidId}`;
        }
      }

      if (card) {
        const descEl = card.querySelector('[data-e2e="video-desc"], [class*="SpanText"]');
        const authorTxt = card.querySelector('[data-e2e="video-author-uniqueid"]')?.textContent?.trim();
        label = (descEl?.textContent?.trim() || (authorTxt ? `TikTok @${authorTxt}` : "TikTok Video")).slice(0, 75);
      }

      if (foundUrl) {
        return { url: foundUrl, label: label || "TikTok Video", category: "video", ext: "TIKTOK", special: "social" };
      }
    }

    // 2. YOUTUBE (Watch, Shorts, Home/Search Cards)
    if (host.includes("youtube.com")) {
      const shortRenderer = el.closest("ytd-reel-video-renderer");
      if (shortRenderer) {
        const title = shortRenderer.querySelector("h2, .title, yt-formatted-string")?.textContent?.trim();
        if (location.pathname.startsWith("/shorts/")) {
          return { url: location.href, label: title || document.title || "YouTube Shorts", category: "video", ext: "YT", special: "social" };
        }
      }
      const card = el.closest("ytd-rich-item-renderer, ytd-video-renderer, ytd-compact-video-renderer, ytd-grid-video-renderer, ytd-reel-item-renderer");
      if (card) {
        const a = card.querySelector('a#thumbnail[href*="/watch"], a[href*="/watch?v="], a[href*="/shorts/"]');
        if (a?.href) {
          const title = card.querySelector("#video-title")?.textContent?.trim() || "YouTube Video";
          return { url: a.href, label: title.slice(0, 80), category: "video", ext: "YT", special: "social" };
        }
      }
      if (!F.isFeedHomepage(location.href)) {
        return { url: location.href, label: document.title.replace(/\s*-\s*YouTube$/, "") || "YouTube", category: "video", ext: "YT", special: "social" };
      }
    }

    // 3. FACEBOOK (Feed horizontal/vertical, Watch, Reels, Groups, Permalink)
    if (host.includes("facebook.com")) {
      // 3a. FIRST query Main-World React Fiber (catches horizontal Feed videos even when <a href="#"> is hidden!)
      const fiber = probeVideoInMainWorld(el);
      if (fiber) {
        if (fiber.videoId) {
          return {
            url: `https://www.facebook.com/watch/?v=${fiber.videoId}`,
            label: fiber.title || "Facebook Video",
            category: "video",
            ext: "FB",
            special: "social",
          };
        }
        if (fiber.permalink) {
          return {
            url: F.cleanSocialUrl(fiber.permalink),
            label: fiber.title || "Facebook Video",
            category: "video",
            ext: "FB",
            special: "social",
          };
        }
        if (fiber.hdUrl || fiber.sdUrl) {
          return {
            url: fiber.hdUrl || fiber.sdUrl,
            label: fiber.title || "Facebook Video HD",
            category: "video",
            ext: "MP4",
            special: "direct",
          };
        }
      }

      // 3b. Expanded DOM permalink & group post selectors (supports horizontal feed posts!)
      const fbSel = [
        'a[href*="/reel/"]',
        'a[href*="/videos/"]',
        'a[href*="/watch/?v="]',
        'a[href*="/watch?v="]',
        'a[href*="/share/v/"]',
        'a[href*="/share/r/"]',
        'a[href*="permalink.php"]',
        'a[href*="story.php"]',
        'a[href*="/posts/"]',
        'a[href*="/permalink/"]',
        'a[href*="pfbid"]',
        'a[href*="fbid="]',
      ].join(",");

      const card =
        el.closest('[role="article"], [data-pagelet*="FeedUnit"], [data-pagelet*="Reels"], [aria-posinset]') ||
        findAncestor(el, (n) => n.querySelector && n.querySelector(fbSel), 18);

      if (card) {
        const links = Array.from(card.querySelectorAll(fbSel));
        // Prefer direct video/reel/watch links over generic post links
        const bestLink =
          links.find((a) => /\/(?:videos|reel|watch|share\/[vr])\b/i.test(a.href)) ||
          links.find((a) => /(?:permalink\.php|story\.php|\/posts\/|\/permalink\/|pfbid|fbid=)/i.test(a.href));
        if (bestLink?.href && bestLink.href.startsWith("http")) {
          const clean = F.cleanSocialUrl(bestLink.href);
          const cap = card.querySelector('[data-ad-preview="message"], [dir="auto"]')?.textContent?.trim() || "Facebook Video";
          return { url: clean, label: cap.slice(0, 75), category: "video", ext: "FB", special: "social" };
        }
      }
      if (!F.isFeedHomepage(location.href)) {
        return { url: F.cleanSocialUrl(location.href), label: document.title || "Facebook Video", category: "video", ext: "FB", special: "social" };
      }
    }

    // 4. INSTAGRAM (Feed, Reels, Posts)
    if (host.includes("instagram.com")) {
      const card = el.closest("article") ||
        findAncestor(el, (n) => n.querySelector && n.querySelector('a[href*="/reel/"], a[href*="/p/"], a[href*="/tv/"]'), 14);
      if (card) {
        const a = card.querySelector('a[href*="/reel/"], a[href*="/p/"], a[href*="/tv/"]');
        if (a?.href) {
          return { url: F.cleanSocialUrl(a.href), label: "Instagram Reel / Post", category: "video", ext: "IG", special: "social" };
        }
      }
      if (!F.isFeedHomepage(location.href)) {
        return { url: F.cleanSocialUrl(location.href), label: document.title || "Instagram Video", category: "video", ext: "IG", special: "social" };
      }
    }

    // 5. X / TWITTER
    if (host.includes("x.com") || host.includes("twitter.com")) {
      const tweet = el.closest('article[data-testid="tweet"], article');
      if (tweet) {
        const a = tweet.querySelector('a[href*="/status/"]');
        if (a?.href) {
          const txt = tweet.querySelector('[data-testid="tweetText"]')?.textContent?.trim() || "X Video";
          return { url: F.cleanSocialUrl(a.href), label: txt.slice(0, 75), category: "video", ext: "X", special: "social" };
        }
      }
      if (!F.isFeedHomepage(location.href)) {
        return { url: F.cleanSocialUrl(location.href), label: document.title || "X Video", category: "video", ext: "X", special: "social" };
      }
    }

    // 6. PINTEREST (Feed / Board / Pin)
    if (host.includes("pinterest.com")) {
      const pin = el.closest('[data-test-id="pin"], [data-test-id="pinWrapper"], [role="listitem"]') ||
        findAncestor(el, (n) => n.querySelector && n.querySelector('a[href*="/pin/"]'), 10);
      if (pin) {
        const a = pin.querySelector('a[href*="/pin/"]');
        if (a?.href) {
          const cap = pin.querySelector("img")?.alt || a.getAttribute("aria-label") || "Pinterest Pin";
          return { url: F.cleanSocialUrl(a.href), label: cap.slice(0, 75), category: "video", ext: "PIN", special: "social" };
        }
      }
      if (!F.isFeedHomepage(location.href)) {
        return { url: F.cleanSocialUrl(location.href), label: document.title || "Pinterest Pin", category: "video", ext: "PIN", special: "social" };
      }
    }

    // 7. REDDIT
    if (host.includes("reddit.com")) {
      const post = el.closest("shreddit-post, [data-testid='post-container'], article");
      if (post) {
        const perm = post.getAttribute("permalink") || post.querySelector('a[href*="/comments/"]')?.getAttribute("href");
        if (perm) {
          const full = new URL(perm, location.origin).toString();
          const title = post.getAttribute("post-title") || post.querySelector("h1, h3")?.textContent?.trim() || "Reddit Video";
          return { url: full, label: title.slice(0, 75), category: "video", ext: "REDDIT", special: "social" };
        }
      }
    }

    // 8. THREADS
    if (host.includes("threads.net") || host.includes("threads.com")) {
      const card = findAncestor(el, (n) => n.querySelector && n.querySelector('a[href*="/post/"]'), 12);
      const a = card?.querySelector('a[href*="/post/"]');
      if (a?.href) return { url: F.cleanSocialUrl(a.href), label: "Threads Video", category: "video", ext: "THREADS", special: "social" };
    }

    // 9. BILIBILI
    if (host.includes("bilibili.com")) {
      const card = findAncestor(el, (n) => n.querySelector && n.querySelector('a[href*="/video/BV"]'), 8);
      const a = card?.querySelector('a[href*="/video/BV"]');
      if (a?.href) return { url: a.href, label: a.title || "Bilibili Video", category: "video", ext: "BILI", special: "social" };
    }

    // Generic HTML5 video with direct non-blob src OR Main-World sniffed HLS/DASH/MP4 stream!
    if (el.tagName === "VIDEO" || el.tagName === "AUDIO") {
      const src = el.currentSrc || el.src || el.querySelector("source")?.src;
      if (src && !src.startsWith("blob:") && !src.startsWith("data:")) {
        const info = F.classifyUrl(src, el.tagName === "AUDIO" ? "audio" : "video");
        return { url: src, label: document.title || "Media", ...info };
      }
      const fiber = probeVideoInMainWorld(el);
      if (fiber && (fiber.hdUrl || fiber.sdUrl)) {
        const u = fiber.hdUrl || fiber.sdUrl;
        const info = F.classifyUrl(u, "video");
        return { url: u, label: fiber.title || document.title || "Video HD", ...info };
      }
      if (sniffedMainStreams.length > 0) {
        return { ...sniffedMainStreams[0] };
      }
    }

    if (!F.isFeedHomepage(location.href) && F.isSocialHost(location.href)) {
      return { url: F.cleanSocialUrl(location.href), label: document.title || location.hostname, category: "video", ext: "MXH", special: "social" };
    }
    return null;
  }

  /**
   * Finds the currently playing or most centered visible <video> in the viewport
   * and resolves its REAL permalink (never returns bare tiktok.com/ or facebook.com/).
   */
  function findActiveViewportSocialVideo() {
    const videos = Array.from(document.querySelectorAll("video")).filter((v) => {
      const r = v.getBoundingClientRect();
      return r.width >= 150 && r.height >= 100 && r.bottom > 40 && r.top < window.innerHeight - 40;
    });
    if (!videos.length) {
      if (!F.isFeedHomepage(location.href) && F.isSocialHost(location.href)) {
        return { url: F.cleanSocialUrl(location.href), label: document.title || location.hostname, category: "video", ext: "MXH", special: "social" };
      }
      return null;
    }

    const vh = window.innerHeight / 2;
    videos.sort((a, b) => {
      const aPlaying = !a.paused && !a.ended && a.readyState >= 2 ? 1 : 0;
      const bPlaying = !b.paused && !b.ended && b.readyState >= 2 ? 1 : 0;
      if (aPlaying !== bPlaying) return bPlaying - aPlaying;
      const ar = a.getBoundingClientRect();
      const br = b.getBoundingClientRect();
      const ad = Math.abs(ar.top + ar.height / 2 - vh);
      const bd = Math.abs(br.top + br.height / 2 - vh);
      return ad - bd;
    });

    for (const v of videos) {
      const resolved = resolveSocialPostFromElement(v);
      if (resolved && !F.isFeedHomepage(resolved.url)) return resolved;
    }
    return null;
  }

  // =========================================================================
  // AUTOMATIC UNIVERSAL + SOCIAL FEED SCANNER
  // =========================================================================
  function scanPageMediaAndFiles() {
    const items = [];
    const seen = new Set();

    function addItem(url, label = "", hint = "", source = "dom", extra = {}) {
      if (!url || typeof url !== "string") return;
      const clean = url.trim();
      if (!clean || clean.startsWith("data:") || clean.startsWith("blob:") || clean.startsWith("javascript:") || clean.startsWith("mailto:")) return;
      if (F.isSocialHost(clean) && F.isFeedHomepage(clean)) return; // NEVER pollute list with bare feed URLs!
      if (seen.has(clean)) return;

      const info = F.classifyUrl(clean, hint);
      const low = clean.toLowerCase();
      if (info.category === "images" && /(favicon|sprite|1x1|pixel|spacer|badge|emoji)/i.test(low)) return;

      seen.add(clean);
      let niceLabel = (label || "").trim();
      if (!niceLabel) {
        try {
          const p = decodeURIComponent(new URL(clean).pathname.split("/").pop() || "");
          niceLabel = p || new URL(clean).hostname;
        } catch {
          niceLabel = clean.slice(0, 60);
        }
      }
      items.push({
        url: clean,
        label: niceLabel.slice(0, 80),
        category: extra.category || info.category,
        ext: extra.ext || info.ext,
        special: extra.special || info.special,
        source,
      });
    }

    // 1. Active video on current social page / feed (highest priority!)
    const activeSocial = findActiveViewportSocialVideo();
    if (activeSocial) {
      addItem(activeSocial.url, `▶ Đang xem: ${activeSocial.label}`, "video", "active", activeSocial);
    }

    // 2. Current Google Docs / Slides / Sheets page
    const pageInfo = F.classifyUrl(location.href);
    if (pageInfo.special?.startsWith("google_")) {
      addItem(location.href, document.title || location.hostname, pageInfo.category, "page", pageInfo);
    }

    // 3. ALL visible <video> elements on the page (resolved to their individual social permalinks!)
    document.querySelectorAll("video").forEach((v) => {
      const resolved = resolveSocialPostFromElement(v);
      if (resolved) addItem(resolved.url, resolved.label, "video", "video", resolved);
    });

    // 3b. Main-World sniffed HLS / DASH / MP4 streams (custom players, horizontal embeds)
    sniffedMainStreams.forEach((s) => {
      addItem(s.url, s.label, s.category, "stream", s);
    });

    // 4. Social feed post links (TikTok / YouTube / FB / IG / X / Pinterest / Reddit cards in view)
    if (F.isSocialHost(location.href)) {
      const socialSelectors = [
        'a[href*="/video/"]',
        'a[href*="/shorts/"]',
        'a[href*="/watch?v="]',
        'a[href*="/reel/"]',
        'a[href*="/videos/"]',
        'a[href*="/p/"]',
        'a[href*="/status/"]',
        'a[href*="/pin/"]',
      ].join(",");
      document.querySelectorAll(socialSelectors).forEach((a) => {
        if (items.length >= 60) return;
        const href = a.href;
        if (!href || !href.startsWith("http")) return;
        const clean = F.cleanSocialUrl(href);
        if (F.isFeedHomepage(clean)) return;
        const label =
          a.getAttribute("title") ||
          a.getAttribute("aria-label") ||
          a.querySelector("img")?.alt ||
          (a.textContent || "").trim() ||
          clean.split("/").filter(Boolean).slice(-2).join("/");
        addItem(clean, label, "video", "feed", { category: "video", special: "social" });
      });
    }

    // 5. HTML5 <audio>
    document.querySelectorAll("audio, audio source").forEach((el) => {
      const src = el.currentSrc || el.src;
      if (src && !src.startsWith("blob:")) addItem(src, "Âm thanh HTML5", "audio", "dom");
    });

    // 6. Embedded PDF / Docs / Slides
    document.querySelectorAll("embed[src], object[data], iframe[src]").forEach((el) => {
      const src = el.src || el.data;
      if (!src) return;
      const ext = F.getExt(src);
      const gtype = F.detectGoogleType(src);
      if (gtype || (ext && F.EXT_TO_CAT[ext])) addItem(src, el.title || "", "", "embed");
    });

    // 7. All downloadable file links (<a href>)
    document.querySelectorAll("a[href]").forEach((a) => {
      const href = a.href;
      if (!href || !href.startsWith("http")) return;
      const ext = F.getExt(href);
      const gtype = F.detectGoogleType(href);
      const isCloud = /(drive\.google\.com\/file|dropbox\.com\/s|mediafire\.com\/file|pixeldrain\.com\/u|huggingface\.co\/.*\/blob|github\.com\/.*\/releases\/download)/i.test(href);
      if (gtype || isCloud || (ext && F.EXT_TO_CAT[ext])) {
        const cat = F.EXT_TO_CAT[ext];
        if (cat === "code" && ["js", "css"].includes(ext)) return;
        addItem(href, (a.textContent || "").trim() || a.getAttribute("download") || "", "", "link");
      }
    });

    // 8. Large visible images (>= 200x150)
    document.querySelectorAll("img[src]").forEach((img) => {
      const r = img.getBoundingClientRect();
      if (r.width >= 200 && r.height >= 150) {
        addItem(img.currentSrc || img.src, img.alt || `Ảnh ${Math.round(r.width)}×${Math.round(r.height)}`, "images", "img");
      }
    });

    // 9. Performance Resource Timing API (catches JS-loaded .m3u8/.mpd/.mp4/.mp3/.pdf/.pptx/.docx/.xlsx/.zip)
    // Skip ephemeral CDN media segments on social sites (googlevideo/tiktokcdn/fbcdn/range=) which fail 403 or download partial chunks!
    const onSocialSite = F.isSocialHost(location.href);
    const ephemeralChunkRe = /(googlevideo\.com|tiktokcdn|ttwstatic|fbcdn\.net\/v\/|cdninstagram\.com|[?&](?:bytestart|byteend|range|sq|seg)=|\.m4s(?:[?#]|$)|\.ts(?:[?#]|$))/i;
    try {
      const perfEntries = performance.getEntriesByType("resource") || [];
      for (const entry of perfEntries) {
        const u = entry.name;
        if (!u || !u.startsWith("http")) continue;
        if (ephemeralChunkRe.test(u)) continue;
        const ext = F.getExt(u);
        if (!ext || !F.EXT_TO_CAT[ext]) continue;
        const cat = F.EXT_TO_CAT[ext];
        if (onSocialSite && (cat === "video" || cat === "audio")) continue;
        if (["video", "audio", "presentations", "documents", "spreadsheets", "compressed", "programs"].includes(cat)) {
          addItem(u, "", cat, "network");
        }
      }
    } catch {}

    const prio = { video: 0, audio: 1, presentations: 2, documents: 3, spreadsheets: 4, compressed: 5, programs: 6, images: 7, code: 8, other: 9 };
    items.sort((a, b) => {
      if (a.source === "active" && b.source !== "active") return -1;
      if (b.source === "active" && a.source !== "active") return 1;
      return (prio[a.category] ?? 9) - (prio[b.category] ?? 9);
    });

    lastScannedItems = items.slice(0, 80);
    return lastScannedItems;
  }

  function updateAutoScanBadge() {
    if (!contextAlive || !chrome?.runtime?.id) return [];
    const items = scanPageMediaAndFiles();
    safeSendMessage({ type: "HYPERDM_BADGE_COUNT", count: items.length });
    const countEl = document.getElementById("hdm-pill-count");
    if (countEl) {
      countEl.textContent = items.length > 0 ? String(items.length) : "";
      countEl.style.display = items.length > 0 ? "inline-flex" : "none";
    }
    return items;
  }

  // =========================================================================
  // DIRECT OVERLAY-PIERCING VIDEO DOWNLOAD BUTTONS (Never blocked by TikTok/FB/IG/Shorts overlays!)
  // =========================================================================
  function syncVideoOverlayButtons() {
    let layer = document.getElementById("hyperdm-video-overlay-layer");
    if (!cfg.showVideoOverlayButtons) {
      if (layer) layer.remove();
      return;
    }
    if (!layer) {
      layer = document.createElement("div");
      layer.id = "hyperdm-video-overlay-layer";
      document.documentElement.appendChild(layer);
    }

    const videos = Array.from(document.querySelectorAll("video")).filter((v) => {
      const r = v.getBoundingClientRect();
      return r.width >= 150 && r.height >= 95 && r.bottom > 40 && r.top < window.innerHeight - 25 && r.right > 40 && r.left < window.innerWidth - 25;
    });

    layer.innerHTML = "";
    const placed = [];

    for (const v of videos.slice(0, 6)) {
      const r = v.getBoundingClientRect();
      const top = Math.max(10, Math.min(window.innerHeight - 44, r.top + 12));
      const left = Math.max(10, Math.min(window.innerWidth - 118, r.right - 108));

      // Skip overlapping buttons
      if (placed.some((p) => Math.abs(p.top - top) < 36 && Math.abs(p.left - left) < 95)) continue;
      placed.push({ top, left });

      const btn = document.createElement("button");
      btn.className = "hdm-vid-pin-btn";
      btn.style.top = `${top}px`;
      btn.style.left = `${left}px`;
      btn.title = "Tải video này bằng HyperDM (chọn chất lượng / MP3)";
      btn.innerHTML = `<span>⚡</span><span>Tải ▾</span>`;

      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const rect = btn.getBoundingClientRect();
        const resolved = resolveSocialPostFromElement(v) || findActiveViewportSocialVideo();
        if (resolved && !F.isFeedHomepage(resolved.url)) {
          openFormatMenuForItem(resolved, rect, false);
          return;
        }
        // Fallback: ask background.js webRequest IDM Media Sniffer for real playing stream on this tab!
        safeSendMessage({ type: "HYPERDM_GET_SNIFFED_MEDIA" }, (sRes) => {
          const sniffed = sRes?.items?.[0];
          if (sniffed?.url) {
            openFormatMenuForItem(
              {
                url: sniffed.url,
                label: document.title || "Video đang phát (IDM Sniffer)",
                category: sniffed.category || "video",
                ext: sniffed.ext || "MP4",
                special: sniffed.special || "stream",
              },
              rect,
              false
            );
          } else {
            showToast("Hãy bấm phát video 1 giây hoặc bấm mở trang chi tiết video để HyperDM bắt luồng!", false);
          }
        });
      });

      layer.appendChild(btn);
    }
  }

  // =========================================================================
  // ON-PAGE RECOMMENDED FORMAT PICKER + LIVE REAL-QUALITY ANALYZER
  // =========================================================================
  let activeMenu = null;

  function closeFormatMenu() {
    if (activeMenu) {
      activeMenu.remove();
      activeMenu = null;
    }
  }

  document.addEventListener("click", (e) => {
    if (
      activeMenu &&
      !activeMenu.contains(e.target) &&
      !e.target.closest("#hyperdm-hover-badge") &&
      !e.target.closest("#hyperdm-universal-pill") &&
      !e.target.closest("#hyperdm-video-overlay-layer")
    ) {
      closeFormatMenu();
    }
  });

  function openFormatMenuForItem(item, anchorRect, fixedBottomRight = false) {
    closeFormatMenu();
    const presets = F.getRecommendedFormats(item);
    const meta = F.CATEGORY_META[item.category] || F.CATEGORY_META.other;
    const canAnalyzeVideo = item.category === "video" || item.special === "social" || item.special === "stream";

    const menu = document.createElement("div");
    menu.id = "hyperdm-format-menu";
    menu.style.position = "fixed";
    if (fixedBottomRight || !anchorRect) {
      menu.style.right = "18px";
      menu.style.bottom = "66px";
    } else {
      const top = Math.min(window.innerHeight - 360, Math.max(10, anchorRect.bottom + 6));
      const left = Math.min(window.innerWidth - 335, Math.max(10, anchorRect.left - 180));
      menu.style.top = `${top}px`;
      menu.style.left = `${left}px`;
    }

    const scanned = fixedBottomRight ? updateAutoScanBadge().slice(0, 8) : [];

    menu.innerHTML = `
      <div class="hdm-fm-header">
        <span class="hdm-fm-badge" style="color:${meta.color};border-color:${meta.color}55">${escapeHtml(item.ext || meta.short)}</span>
        <span class="hdm-fm-title" title="${escapeHtml(item.url)}">${escapeHtml(item.label || "Chọn định dạng đề xuất")}</span>
        <button class="hdm-fm-x">&times;</button>
      </div>
      <div class="hdm-fm-url" title="${escapeHtml(item.url)}">${escapeHtml(item.url)}</div>
      <div class="hdm-fm-section">Định dạng tải nhanh đề xuất:</div>
      <div class="hdm-fm-list" id="hdm-fm-preset-list">
        ${presets.map((p, idx) => `<button class="hdm-fm-opt ${idx === 0 ? "hdm-fm-primary" : ""}" data-pidx="${idx}">${escapeHtml(p.label)}</button>`).join("")}
        ${canAnalyzeVideo ? `<button class="hdm-fm-opt hdm-fm-analyze" data-analyze="1">🔍 Quét chất lượng thật (4K / 2K / 1080p / dung lượng)...</button>` : ""}
        <button class="hdm-fm-opt hdm-fm-edit" data-edit="1">✂️ Mở trong HyperDM để tùy chỉnh / chỉnh sửa...</button>
      </div>
      ${
        fixedBottomRight && scanned.length > 0
          ? `<div class="hdm-fm-section">Video / Tệp quét tự động trên trang (${lastScannedItems.length}):</div>
             <div class="hdm-fm-scanned">
               ${scanned
                 .map((it, idx) => {
                   const m = F.CATEGORY_META[it.category] || F.CATEGORY_META.other;
                   return `<button class="hdm-fm-scan-row" data-sidx="${idx}" title="${escapeHtml(it.url)}">
                     <span class="hdm-fm-badge" style="color:${m.color};border-color:${m.color}55">${escapeHtml(it.ext || m.short)}</span>
                     <span class="hdm-fm-scan-name">${escapeHtml(it.label)}</span>
                     <span class="hdm-fm-arrow">▸</span>
                   </button>`;
                 })
                 .join("")}
             </div>`
          : ""
      }
    `;

    menu.querySelector(".hdm-fm-x").addEventListener("click", closeFormatMenu);

    menu.querySelectorAll("[data-pidx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const chosen = presets[Number(btn.dataset.pidx)];
        closeFormatMenu();
        if (chosen) sendDownload(item.url, chosen.opts, false);
      });
    });

    menu.querySelector("[data-edit]")?.addEventListener("click", () => {
      closeFormatMenu();
      sendDownload(item.url, {}, true);
    });

    // Live quality fetch via HyperDM /api/analyze (uses local cookies automatically!)
    menu.querySelector("[data-analyze]")?.addEventListener("click", (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = "⏳ Đang quét chất lượng từ máy chủ...";
      safeSendMessage({ type: "HYPERDM_ANALYZE", url: item.url }, (res, err) => {
        if (err || !res?.ok || !res.info?.formats?.length) {
          btn.disabled = false;
          btn.textContent = `❌ ${res?.error || "Không phân tích được — kiểm tra HyperDM đang mở"}`;
          return;
        }
        const realFormats = res.info.formats;
        const listEl = menu.querySelector("#hdm-fm-preset-list");
        listEl.innerHTML =
          realFormats
            .map(
              (f, idx) =>
                `<button class="hdm-fm-opt ${idx === 0 ? "hdm-fm-primary" : ""}" data-ridx="${idx}">
                  ${escapeHtml(f.label)}${f.filesize ? ` (~${fmtBytes(f.filesize)})` : ""}
                </button>`
            )
            .join("") +
          `<button class="hdm-fm-opt hdm-fm-edit" data-edit="1">✂️ Mở trong HyperDM để chỉnh sửa...</button>`;

        listEl.querySelectorAll("[data-ridx]").forEach((rb) => {
          rb.addEventListener("click", () => {
            const rf = realFormats[Number(rb.dataset.ridx)];
            closeFormatMenu();
            if (rf) {
              sendDownload(item.url, {
                task_type: res.info.type === "video" ? "video" : "http",
                format_id: rf.format_id,
                audio_only: !!rf.audio_only,
                audio_format: rf.audio_format || null,
                export_format: res.info.type === "exportable" || res.info.type === "webpage" ? rf.ext : null,
                filename: res.info.suggested_filename || null,
                thumbnail: res.info.thumbnail || null,
              });
            }
          });
        });
        listEl.querySelector("[data-edit]")?.addEventListener("click", () => {
          closeFormatMenu();
          sendDownload(item.url, {}, true);
        });
      });
    });

    menu.querySelectorAll("[data-sidx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const subItem = scanned[Number(btn.dataset.sidx)];
        if (subItem) openFormatMenuForItem(subItem, null, true);
      });
    });

    document.documentElement.appendChild(menu);
    activeMenu = menu;
  }

  // --- UNIVERSAL FLOATING PILL ---
  function refreshFloatingPill() {
    const existing = document.getElementById("hyperdm-universal-pill");
    if (!cfg.showFloatingPill) {
      if (existing) existing.remove();
      return;
    }

    const items = updateAutoScanBadge();
    const pageInfo = F.classifyUrl(location.href);
    const shouldShow =
      pageInfo.special === "social" ||
      pageInfo.special?.startsWith("google_") ||
      items.length > 0;

    if (!shouldShow) {
      if (existing) existing.remove();
      return;
    }
    if (existing) return;

    const pill = document.createElement("div");
    pill.id = "hyperdm-universal-pill";
    pill.innerHTML = `
      <button class="hdm-btn-main" title="Bấm để tải video đang xem hoặc chọn định dạng đề xuất">
        <span>⚡</span>
        <span>Tải HyperDM</span>
        <span id="hdm-pill-count" class="hdm-pill-count" style="display:${items.length ? "inline-flex" : "none"}">${items.length || ""}</span>
      </button>
      <button class="hdm-btn-close" title="Ẩn nút trên trang này">&times;</button>
    `;

    pill.querySelector(".hdm-btn-main").addEventListener("click", (e) => {
      e.stopPropagation();
      // ALWAYS prefer the active viewport video on social feeds instead of bare feed URL!
      const activeVid = findActiveViewportSocialVideo();
      let targetItem = activeVid;
      if (!targetItem) {
        const pInfo = F.classifyUrl(location.href);
        targetItem = {
          url: location.href,
          label: document.title || location.hostname,
          category: pInfo.category,
          ext: pInfo.ext,
          special: pInfo.special,
        };
      }
      openFormatMenuForItem(targetItem, null, true);
    });

    pill.querySelector(".hdm-btn-close").addEventListener("click", (e) => {
      e.stopPropagation();
      closeFormatMenu();
      pill.remove();
    });

    document.documentElement.appendChild(pill);
  }

  // --- SMART HOVER DOWNLOAD BADGE FOR LINKS & IMAGES ---
  let hoverBadge = null;
  let activeHoverItem = null;
  let hideTimer = null;

  function ensureHoverBadge() {
    if (hoverBadge) return hoverBadge;
    hoverBadge = document.createElement("div");
    hoverBadge.id = "hyperdm-hover-badge";
    hoverBadge.innerHTML = `
      <button class="hdm-hb-dl" title="Chọn định dạng tải đề xuất">⚡ Tải xuống ▾</button>
      <button class="hdm-hb-ed" title="Mở trong HyperDM để chỉnh sửa">✂️</button>
    `;
    hoverBadge.addEventListener("mouseenter", () => clearTimeout(hideTimer));
    hoverBadge.addEventListener("mouseleave", () => scheduleHide());
    hoverBadge.querySelector(".hdm-hb-dl").addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (activeHoverItem) {
        openFormatMenuForItem(activeHoverItem, hoverBadge.getBoundingClientRect(), false);
      }
    });
    hoverBadge.querySelector(".hdm-hb-ed").addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (activeHoverItem) sendDownload(activeHoverItem.url, {}, true);
    });
    document.documentElement.appendChild(hoverBadge);
    return hoverBadge;
  }

  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (hoverBadge) hoverBadge.classList.remove("visible");
    }, 420);
  }

  function inspectHoverElement(el) {
    if (!el || !(el instanceof Element)) return null;

    if (el.tagName === "IMG" && cfg.showHoverImage) {
      const r = el.getBoundingClientRect();
      if (r.width >= 220 && r.height >= 160) {
        // On Pinterest, prefer the /pin/ URL over a cropped thumbnail!
        if (location.hostname.includes("pinterest.com")) {
          const pin = resolveSocialPostFromElement(el);
          if (pin) return pin;
        }
        const url = el.currentSrc || el.src;
        if (url && !url.startsWith("data:")) {
          const info = F.classifyUrl(url, "images");
          return { url, label: el.alt || `Ảnh ${Math.round(r.width)}×${Math.round(r.height)}`, ...info };
        }
      }
    }

    const link = el.closest?.("a[href]");
    if (link && cfg.showHoverLinks) {
      const href = link.href;
      if (href && href.startsWith("http")) {
        const ext = F.getExt(href);
        const gtype = F.detectGoogleType(href);
        const isCloud = /(drive\.google\.com\/file|dropbox\.com\/s|mediafire\.com\/file|pixeldrain\.com\/u)/i.test(href);
        if (gtype || isCloud || (ext && F.EXT_TO_CAT[ext] && !["js", "css"].includes(ext))) {
          const info = F.classifyUrl(href);
          return { url: href, label: (link.textContent || "").trim().slice(0, 60) || info.ext, ...info, anchorEl: link };
        }
      }
    }
    return null;
  }

  document.addEventListener(
    "mouseover",
    (e) => {
      const found = inspectHoverElement(e.target);
      if (!found) return;
      const boxEl = found.anchorEl || e.target;
      const rect = boxEl.getBoundingClientRect();
      if (rect.width < 24 || rect.height < 14) return;

      clearTimeout(hideTimer);
      activeHoverItem = found;
      const badge = ensureHoverBadge();
      const meta = F.CATEGORY_META[found.category] || F.CATEGORY_META.other;
      badge.querySelector(".hdm-hb-dl").textContent = `⚡ Tải ${found.ext || meta.short} ▾`;
      badge.style.top = `${Math.max(8, rect.top + window.scrollY + (found.anchorEl ? -32 : 8))}px`;
      badge.style.left = `${Math.max(8, rect.left + window.scrollX + 6)}px`;
      badge.classList.add("visible");
    },
    true
  );

  document.addEventListener(
    "mouseout",
    (e) => {
      if (e.target && (e.target.tagName === "IMG" || e.target.closest?.("a[href]"))) {
        scheduleHide();
      }
    },
    true
  );

  // --- MESSAGE HANDLER ---
  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg.type === "HYPERDM_TOAST") {
      showToast(msg.text, msg.ok);
      return;
    }
    if (msg.type === "HYPERDM_GET_ACTIVE_VIDEO") {
      const active = findActiveViewportSocialVideo();
      sendResponse({ url: active?.url || null, label: active?.label || null });
      return;
    }
    if (msg.type === "HYPERDM_SCAN_PAGE") {
      const items = updateAutoScanBadge();
      const activeVid = findActiveViewportSocialVideo();
      const pInfo = F.classifyUrl(location.href);
      const pageItem = activeVid || {
        url: location.href,
        label: document.title || location.hostname,
        category: pInfo.category,
        ext: pInfo.ext,
        special: pInfo.special,
      };
      sendResponse({
        pageUrl: location.href,
        pageTitle: document.title || location.hostname,
        pageItem,
        items,
      });
    }
  });

  // Keep video overlay buttons & SPA navigation in sync smoothly
  let scrollRaf = null;
  function scheduleSync() {
    if (scrollRaf) return;
    scrollRaf = requestAnimationFrame(() => {
      scrollRaf = null;
      syncVideoOverlayButtons();
    });
  }
  window.addEventListener("scroll", scheduleSync, { passive: true, capture: true });
  window.addEventListener("resize", scheduleSync, { passive: true });

  let lastHref = location.href;
  mainIntervalId = setInterval(() => {
    if (!contextAlive || !chrome?.runtime?.id) {
      clearInterval(mainIntervalId);
      return;
    }
    if (location.href !== lastHref) {
      lastHref = location.href;
      closeFormatMenu();
      refreshFloatingPill();
    } else {
      updateAutoScanBadge();
    }
    syncVideoOverlayButtons();
  }, 2200);

  chrome.storage.onChanged.addListener(() => loadCfg());
  loadCfg();
})();

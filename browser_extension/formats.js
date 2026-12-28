// Shared universal format detector, social feed detector & recommended presets for HyperDM Extension v2.1
(() => {
  const SOCIAL_HOSTS = [
    "youtube.com", "youtu.be", "music.youtube.com",
    "tiktok.com", "vt.tiktok.com", "vm.tiktok.com", "douyin.com", "v.douyin.com",
    "facebook.com", "fb.watch", "fb.com", "instagram.com", "threads.net", "threads.com",
    "x.com", "twitter.com", "pinterest.com", "pin.it",
    "reddit.com", "v.redd.it", "redd.it", "snapchat.com",
    "xiaohongshu.com", "xhslink.com", "kuaishou.com", "kwai.com", "weibo.com", "likee.video",
    "vimeo.com", "dailymotion.com", "dai.ly", "bilibili.com", "b23.tv",
    "twitch.tv", "clips.twitch.tv", "kick.com", "rumble.com", "odysee.com", "streamable.com",
    "loom.com", "wistia.com", "ok.ru", "vk.com", "vkvideo.ru", "rutube.ru", "nicovideo.jp",
    "ted.com", "coub.com", "giphy.com", "imgur.com", "9gag.com",
    "soundcloud.com", "on.soundcloud.com", "bandcamp.com", "mixcloud.com", "audiomack.com", "podbean.com",
  ];

  const CATEGORY_META = {
    video: { label: "Video", short: "VID", color: "#f472b6" },
    audio: { label: "Âm thanh", short: "AUD", color: "#c084fc" },
    presentations: { label: "Trình chiếu", short: "PPT", color: "#fb923c" },
    documents: { label: "Văn bản", short: "DOC", color: "#60a5fa" },
    spreadsheets: { label: "Bảng tính", short: "XLS", color: "#2dd4bf" },
    images: { label: "Hình ảnh", short: "IMG", color: "#22d3ee" },
    compressed: { label: "Tệp nén", short: "ZIP", color: "#fbbf24" },
    programs: { label: "Phần mềm", short: "APP", color: "#34d399" },
    code: { label: "Mã/Font/3D", short: "CODE", color: "#a5b4fc" },
    other: { label: "Khác", short: "FILE", color: "#94a3b8" },
  };

  const EXT_MAP = {
    video: ["mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "m4v", "ts", "3gp", "mpeg", "mpg", "m3u8", "mpd"],
    audio: ["mp3", "wav", "flac", "aac", "ogg", "m4a", "wma", "opus", "aiff", "mid", "midi"],
    presentations: ["ppt", "pptx", "odp", "key", "pps", "ppsx", "potx"],
    documents: ["pdf", "doc", "docx", "odt", "rtf", "txt", "md", "epub", "mobi", "djvu", "srt", "vtt", "ass"],
    spreadsheets: ["xls", "xlsx", "xlsm", "ods", "csv", "tsv", "json", "xml", "yaml", "yml", "sql", "parquet"],
    images: ["jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "ico", "tiff", "avif", "heic", "psd", "ai", "fig"],
    compressed: ["zip", "rar", "7z", "tar", "gz", "bz2", "xz", "tgz", "zst", "iso", "img", "dmg"],
    programs: ["exe", "msi", "msix", "pkg", "deb", "rpm", "apk", "xapk", "ipa", "appimage", "jar"],
    code: ["py", "js", "ts", "java", "c", "cpp", "cs", "go", "rs", "php", "ttf", "otf", "woff", "woff2", "obj", "fbx", "stl", "glb", "gltf"],
  };

  const EXT_TO_CAT = {};
  Object.entries(EXT_MAP).forEach(([cat, exts]) => {
    exts.forEach((e) => { EXT_TO_CAT[e] = cat; });
  });

  function isSocialHost(url) {
    try {
      const h = new URL(url).hostname.toLowerCase();
      return SOCIAL_HOSTS.some((d) => h === d || h.endsWith("." + d));
    } catch {
      return false;
    }
  }

  /**
   * Returns true if the URL is a bare social feed/homepage (like tiktok.com/, facebook.com/, x.com/home)
   * rather than an individual video/post permalink.
   */
  function isFeedHomepage(url) {
    try {
      const u = new URL(url);
      const h = u.hostname.toLowerCase();
      const p = u.pathname.replace(/\/+$/, "") || "/";
      if (h.includes("tiktok.com")) {
        return !/\/(video|photo)\/\d+/.test(p) && !h.startsWith("vt.") && !h.startsWith("vm.");
      }
      if (h.includes("youtube.com")) {
        return !(p === "/watch" && u.searchParams.get("v")) && !p.startsWith("/shorts/") && !p.startsWith("/live/") && !u.searchParams.get("list");
      }
      if (h.includes("facebook.com")) {
        return !/\/(reel|videos|posts|share\/v|share\/r)\//.test(p) && !(p === "/watch" && u.searchParams.get("v"));
      }
      if (h.includes("instagram.com")) {
        return !/\/(reel|reels|p|tv|stories)\/[^/]+/.test(p);
      }
      if (h.includes("x.com") || h.includes("twitter.com")) {
        return !/\/status\/\d+/.test(p);
      }
      if (h.includes("pinterest.com")) {
        return !/\/pin\/\d+/.test(p);
      }
      if (h.includes("reddit.com")) {
        return !/\/comments\//.test(p);
      }
      if (h.includes("threads.net") || h.includes("threads.com")) {
        return !/\/post\//.test(p);
      }
    } catch {}
    return false;
  }

  function cleanSocialUrl(rawUrl) {
    try {
      const u = new URL(rawUrl);
      const h = u.hostname.toLowerCase();
      if (h.includes("facebook.com")) {
        for (const k of ["__cft__[0]", "__tn__", "ref", "rdid", "share_url"]) {
          u.searchParams.delete(k);
        }
      }
      if (h.includes("tiktok.com") || h.includes("instagram.com") || h.includes("x.com") || h.includes("twitter.com") || h.includes("pinterest.com")) {
        u.search = "";
        u.hash = "";
      }
      return u.toString();
    } catch {
      return rawUrl;
    }
  }

  function detectGoogleType(url) {
    try {
      const u = new URL(url);
      if (!u.hostname.toLowerCase().includes("docs.google.com")) return null;
      if (u.pathname.includes("/presentation/d/")) return "google_presentation";
      if (u.pathname.includes("/document/d/")) return "google_document";
      if (u.pathname.includes("/spreadsheets/d/")) return "google_spreadsheet";
    } catch {}
    return null;
  }

  function getExt(url) {
    try {
      const p = new URL(url).pathname;
      const base = p.split("/").pop() || "";
      const m = base.match(/\.([a-zA-Z0-9]{1,8})$/);
      return m ? m[1].toLowerCase() : "";
    } catch {
      return "";
    }
  }

  function classifyUrl(url, hint = "") {
    const gtype = detectGoogleType(url);
    if (gtype === "google_presentation") return { category: "presentations", ext: "SLIDE", special: gtype };
    if (gtype === "google_document") return { category: "documents", ext: "DOCS", special: gtype };
    if (gtype === "google_spreadsheet") return { category: "spreadsheets", ext: "SHEET", special: gtype };

    const ext = getExt(url);
    if (ext && EXT_TO_CAT[ext]) {
      return {
        category: EXT_TO_CAT[ext],
        ext: ext === "m3u8" || ext === "mpd" ? "STREAM" : ext.toUpperCase(),
        special: ext === "m3u8" || ext === "mpd" ? "stream" : null,
      };
    }

    if (isSocialHost(url)) {
      return { category: "video", ext: "MXH", special: "social" };
    }

    try {
      const host = new URL(url).hostname.toLowerCase();
      if (host.includes("drive.google.com") || host.includes("dropbox.com") || host.includes("mediafire.com") || host.includes("pixeldrain.com")) {
        return { category: "other", ext: "CLOUD", special: "cloud" };
      }
    } catch {}

    if (hint && CATEGORY_META[hint]) {
      return { category: hint, ext: CATEGORY_META[hint].short, special: hint === "documents" ? "webpage" : null };
    }
    return { category: "documents", ext: "WEB", special: "webpage" };
  }

  function getRecommendedFormats(item) {
    const info = classifyUrl(item.url, item.category);
    const special = item.special || info.special;
    const cat = item.category || info.category;
    const ext = (item.ext || info.ext || "").toLowerCase();

    if (special === "google_presentation") {
      return [
        { label: "📊 PowerPoint (.pptx) — Đề xuất", opts: { export_format: "pptx", download_profile: "presentations" } },
        { label: "📄 Trình chiếu PDF (.pdf)", opts: { export_format: "pdf", download_profile: "documents" } },
        { label: "📊 LibreOffice (.odp)", opts: { export_format: "odp", download_profile: "presentations" } },
        { label: "📝 Trích xuất chữ Slide (.txt)", opts: { export_format: "txt", download_profile: "documents" } },
      ];
    }

    if (special === "google_document") {
      return [
        { label: "📄 Microsoft Word (.docx) — Đề xuất", opts: { export_format: "docx", download_profile: "documents" } },
        { label: "📄 Tài liệu PDF (.pdf)", opts: { export_format: "pdf", download_profile: "documents" } },
        { label: "📚 Sách điện tử (.epub)", opts: { export_format: "epub", download_profile: "documents" } },
        { label: "📝 Văn bản thuần (.txt)", opts: { export_format: "txt", download_profile: "documents" } },
      ];
    }

    if (special === "google_spreadsheet") {
      return [
        { label: "📈 Microsoft Excel (.xlsx) — Đề xuất", opts: { export_format: "xlsx", download_profile: "spreadsheets" } },
        { label: "📄 Bảng tính PDF (.pdf)", opts: { export_format: "pdf", download_profile: "documents" } },
        { label: "📊 Dữ liệu CSV (.csv)", opts: { export_format: "csv", download_profile: "spreadsheets" } },
      ];
    }

    if (cat === "video" || special === "social" || special === "stream") {
      const isDirectVideoFile = ["mp4", "mkv", "webm", "mov", "avi"].includes(ext);
      if (isDirectVideoFile) {
        return [
          { label: `🎬 Tải video gốc (.${ext.toUpperCase()}) — Siêu tốc`, opts: { task_type: "http", download_profile: "video" } },
          { label: "🎵 Tải & Tách nhạc MP3 (320k)", opts: { task_type: "http", post_process: { enabled: true, mode: "video", output_format: "mp3", audio_bitrate: "320k", keep_original: false } } },
          { label: "🎞️ Tải & Xuất ảnh động GIF", opts: { task_type: "http", post_process: { enabled: true, mode: "video", output_format: "gif", start_time: "0", end_time: "6", keep_original: true } } },
        ];
      }
      return [
        { label: "🎬 Video chất lượng tốt nhất (MP4)", opts: { task_type: "video", download_profile: "video" } },
        { label: "🎬 Full HD 1080p (MP4)", opts: { task_type: "video", download_profile: "video", format_id: "bestvideo*[height<=1080]+bestaudio/best[height<=1080]/best" } },
        { label: "🎬 HD 720p (MP4 nhẹ nhanh)", opts: { task_type: "video", download_profile: "video", format_id: "bestvideo*[height<=720]+bestaudio/best[height<=720]/best" } },
        { label: "🎬 Video MP4 + Phụ đề (.srt VI/EN)", opts: { task_type: "video", download_profile: "video", download_subtitles: true } },
        { label: "🎵 Chỉ âm thanh — MP3 (320 kbps)", opts: { task_type: "video", download_profile: "audio", audio_only: true, audio_format: "mp3" } },
        { label: "🎵 Chỉ âm thanh — WAV (Lossless)", opts: { task_type: "video", download_profile: "audio", audio_only: true, audio_format: "wav" } },
      ];
    }

    if (cat === "audio") {
      return [
        { label: `🎵 Tải âm thanh gốc (.${(ext || "AUDIO").toUpperCase()})`, opts: { task_type: "http", download_profile: "audio" } },
        { label: "🎵 Chuyển sang MP3 (320 kbps)", opts: { task_type: "http", post_process: { enabled: true, mode: "audio", output_format: "mp3", audio_bitrate: "320k", keep_original: false } } },
        { label: "🎵 Chuyển sang WAV (Lossless)", opts: { task_type: "http", post_process: { enabled: true, mode: "audio", output_format: "wav", keep_original: false } } },
        { label: "🎵 Chuyển sang FLAC", opts: { task_type: "http", post_process: { enabled: true, mode: "audio", output_format: "flac", keep_original: false } } },
      ];
    }

    if (cat === "images") {
      return [
        { label: `🖼️ Tải ảnh gốc (.${(ext || "IMG").toUpperCase()}) — Đề xuất`, opts: { task_type: "http", download_profile: "images" } },
        { label: "🖼️ Chuyển sang PNG (Không mất nét)", opts: { task_type: "http", post_process: { enabled: true, mode: "image", output_format: "png", keep_original: false } } },
        { label: "🖼️ Chuyển sang JPG (Nhẹ)", opts: { task_type: "http", post_process: { enabled: true, mode: "image", output_format: "jpg", image_quality: 90, keep_original: false } } },
        { label: "🖼️ Chuyển sang WebP (Siêu nhẹ)", opts: { task_type: "http", post_process: { enabled: true, mode: "image", output_format: "webp", image_quality: 88, keep_original: false } } },
      ];
    }

    if (cat === "compressed") {
      const list = [
        { label: `📦 Tải gốc siêu tốc đa luồng (.${(ext || "ZIP").toUpperCase()})`, opts: { task_type: "http", download_profile: "raw" } },
      ];
      if (ext === "zip") {
        list.push({ label: "📂 Tải & Tự động giải nén ZIP", opts: { task_type: "http", post_process: { enabled: true, mode: "archive", auto_extract: true, keep_original: true } } });
      }
      return list;
    }

    if (special === "webpage") {
      return [
        { label: "📄 Lưu trang thành Markdown (.md) — Đề xuất", opts: { export_format: "md", download_profile: "documents" } },
        { label: "📝 Lưu thành Văn bản thuần (.txt)", opts: { export_format: "txt", download_profile: "documents" } },
        { label: "🌐 Lưu mã HTML gốc (.html)", opts: { export_format: "html", download_profile: "documents" } },
        { label: "🎬 Thử tải video nhúng trên trang này", opts: { task_type: "video", download_profile: "video" } },
      ];
    }

    const meta = CATEGORY_META[cat] || CATEGORY_META.other;
    return [
      { label: `⚡ Tải siêu tốc đa luồng (${meta.label} .${(ext || "FILE").toUpperCase()})`, opts: { task_type: "http", download_profile: "auto" } },
      { label: "📂 Tải & Tự chia vào thư mục theo loại", opts: { task_type: "http", download_profile: "auto", organize_by_category: true } },
    ];
  }

  function applySyncCatalog(catalog) {
    if (!catalog || typeof catalog !== "object") return;
    if (Array.isArray(catalog.social_hosts)) {
      catalog.social_hosts.forEach((h) => {
        const clean = String(h || "").toLowerCase().trim();
        if (clean && !SOCIAL_HOSTS.includes(clean)) SOCIAL_HOSTS.push(clean);
      });
    }
    if (catalog.ext_map && typeof catalog.ext_map === "object") {
      Object.entries(catalog.ext_map).forEach(([cat, exts]) => {
        if (!Array.isArray(exts)) return;
        exts.forEach((e) => {
          const clean = String(e || "").toLowerCase().replace(/^\./, "");
          if (clean) EXT_TO_CAT[clean] = cat;
        });
      });
    }
  }

  // Automatically load the latest catalog synced from local HyperDM backend
  if (typeof chrome !== "undefined" && chrome.storage?.local) {
    try {
      chrome.storage.local.get({ sync_catalog: null }, (res) => {
        if (res?.sync_catalog) applySyncCatalog(res.sync_catalog);
      });
      chrome.storage.onChanged.addListener((changes, area) => {
        if (area === "local" && changes.sync_catalog?.newValue) {
          applySyncCatalog(changes.sync_catalog.newValue);
        }
      });
    } catch {}
  }

  globalThis.HyperDMFormats = {
    SOCIAL_HOSTS,
    CATEGORY_META,
    EXT_TO_CAT,
    applySyncCatalog,
    isSocialHost,
    isFeedHomepage,
    cleanSocialUrl,
    detectGoogleType,
    getExt,
    classifyUrl,
    getRecommendedFormats,
  };
})();

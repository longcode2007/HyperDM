try {
  importScripts("safeguard.js");
} catch {}

const DEFAULT_CFG = {
  port: 8765,
  showFloatingPill: true,
  showVideoOverlayButtons: true,
  showHoverLinks: true,
  showHoverImage: true,
  organizeByCategory: false,
  sendSocialCookies: true,
  autoReloadExtension: true,
  adblockEnabled: true,
  adblockSocial: true,
  adblockWhitelist: [],
  adblockCustomDomains: [],
  safeguardEnabled: true,
  safeguardSocialLinks: true,
  safeguardTrustedHosts: [],
  trEnabled: true,
  trMyLang: "device",
  trVoiceGender: "female",
  trVoiceName: "Trúc Ly",
  trAutoPage: true,
  trAutoVideo: true,
  trVideoSpeak: true,
  trDisplayMode: "bilingual",
  trExcludedHosts: [],
  trAutoChat: true,
  trHighlightPopup: true,
};

let cachedDeviceInfo = null;
let liveAsrTabId = null;

function guessBrowserLocaleCode() {
  try {
    const ui = (chrome.i18n?.getUILanguage?.() || navigator.language || "vi").replace("_", "-");
    const low = ui.toLowerCase();
    if (low.startsWith("zh-tw") || low.startsWith("zh-hk")) return "zh-TW";
    if (low.startsWith("zh")) return "zh-CN";
    return low.split("-")[0] || "vi";
  } catch {
    return "vi";
  }
}

async function fetchDeviceLanguageInfo(cfg) {
  const uiLocale = (() => {
    try { return chrome.i18n?.getUILanguage?.() || navigator.language || "vi-VN"; } catch { return "vi-VN"; }
  })();
  try {
    const r = await fetch(`${baseUrl(cfg.port)}/api/translate/device-info?locale=${encodeURIComponent(uiLocale)}`);
    if (r.ok) {
      cachedDeviceInfo = await r.json();
      return cachedDeviceInfo;
    }
  } catch {}
  if (cachedDeviceInfo) return cachedDeviceInfo;
  const fallback = guessBrowserLocaleCode();
  return {
    device_lang: fallback,
    device_lang_name: fallback.toUpperCase(),
    system_locale: uiLocale,
    asr_available: false,
    asr_model: "offline",
  };
}

async function resolveEffectiveTargetLang(requested, cfg) {
  const raw = String(requested || cfg?.trMyLang || "device").trim();
  if (!raw || raw.toLowerCase() === "device" || raw.toLowerCase() === "auto") {
    const info = await fetchDeviceLanguageInfo(cfg);
    return info.device_lang || "vi";
  }
  return raw;
}

async function ensureOffscreenDocument() {
  if (!chrome.offscreen) throw new Error("Trình duyệt không hỗ trợ Offscreen Audio Capture.");
  try {
    if (chrome.offscreen.hasDocument && (await chrome.offscreen.hasDocument())) return;
  } catch {}
  try {
    await chrome.offscreen.createDocument({
      url: "offscreen.html",
      reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
      justification: "Nhận diện âm thanh video trực tiếp để hiện phụ đề và đọc lồng tiếng AI theo ngôn ngữ thiết bị",
    });
  } catch (e) {
    if (!String(e?.message || e).includes("Only a single offscreen")) throw e;
  }
}

async function stopTabAudioAsr() {
  const prevTab = liveAsrTabId;
  liveAsrTabId = null;
  try {
    await new Promise((resolve) => {
      chrome.runtime.sendMessage({ target: "offscreen", type: "OFFSCREEN_STOP_TAB_ASR" }, () => {
        void chrome.runtime.lastError;
        resolve();
      });
    });
  } catch {}
  if (prevTab) {
    chrome.tabs.sendMessage(prevTab, { type: "HYPERTR_TAB_ASR_STATE", active: false }, () => { void chrome.runtime.lastError; });
  }
}

async function startTabAudioAsr(tabId) {
  if (!tabId) throw new Error("Không tìm thấy tab đang xem video.");
  if (!chrome.tabCapture?.getMediaStreamId) throw new Error("Trình duyệt không hỗ trợ bắt âm thanh Tab.");
  await stopTabAudioAsr();
  const cfg = await getConfig();
  const targetLang = await resolveEffectiveTargetLang(cfg.trMyLang, cfg);
  const streamId = await new Promise((resolve, reject) => {
    chrome.tabCapture.getMediaStreamId({ targetTabId: tabId }, (id) => {
      if (chrome.runtime.lastError || !id) {
        reject(new Error(chrome.runtime.lastError?.message || "Không xin được quyền nghe âm thanh Tab này."));
      } else {
        resolve(id);
      }
    });
  });
  await ensureOffscreenDocument();
  const startRes = await new Promise((resolve) => {
    chrome.runtime.sendMessage(
      {
        target: "offscreen",
        type: "OFFSCREEN_START_TAB_ASR",
        streamId,
        tabId,
        targetLang,
        gender: cfg.trVoiceGender || "female",
        speak: cfg.trVideoSpeak !== false,
      },
      (res) => {
        if (chrome.runtime.lastError) resolve({ ok: false, error: chrome.runtime.lastError.message });
        else resolve(res || { ok: false, error: "Offscreen không phản hồi." });
      }
    );
  });
  if (!startRes?.ok) throw new Error(startRes?.error || "Không khởi động được bộ nghe âm thanh Video.");
  liveAsrTabId = tabId;
  chrome.tabs.sendMessage(
    tabId,
    { type: "HYPERTR_TAB_ASR_STATE", active: true, targetLang, speak: cfg.trVideoSpeak !== false },
    () => { void chrome.runtime.lastError; }
  );
  return { ok: true, active: true, tabId, targetLang };
}

// Direct fallback translation when HyperDM desktop app isn't running
async function directFallbackTranslate(text, targetLang = "vi", sourceLang = "auto") {
  try {
    const c5 = `https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=${encodeURIComponent(sourceLang || "auto")}&tl=${encodeURIComponent(targetLang || "vi")}&q=${encodeURIComponent(text)}`;
    const r = await fetch(c5);
    if (r.ok) {
      const data = await r.json();
      if (Array.isArray(data) && Array.isArray(data[0])) {
        const translated = String(data[0][0] || text);
        const detected = typeof data[0][1] === "string" ? data[0][1] : "en";
        return { ok: true, original: text, translated, detected_lang: detected, detected_name: detected.toUpperCase(), target_lang: targetLang, target_name: targetLang.toUpperCase() };
      }
    }
  } catch {}
  const url = `https://translate.googleapis.com/translate_a/single?client=gtx&sl=${encodeURIComponent(sourceLang || "auto")}&tl=${encodeURIComponent(targetLang || "vi")}&dt=t&q=${encodeURIComponent(text)}`;
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const data = await r.json();
  const translated = (data[0] || []).map((s) => (Array.isArray(s) ? s[0] || "" : "")).join("");
  const detected = typeof data[2] === "string" ? data[2] : "en";
  return { ok: true, original: text, translated: translated || text, detected_lang: detected, detected_name: detected.toUpperCase(), target_lang: targetLang, target_name: targetLang.toUpperCase() };
}

// Temporary "Private Door" ("Cửa mở riêng") allowances: hostname -> expiry timestamp (ms)
const tempDoorAllow = new Map();

function isHostDoorAllowed(host, cfg) {
  const h = normalizeHost(host);
  if (!h) return false;
  const exp = tempDoorAllow.get(h);
  if (exp && Date.now() < exp) return true;
  if (exp && Date.now() >= exp) tempDoorAllow.delete(h);
  const trusted = Array.isArray(cfg?.safeguardTrustedHosts) ? cfg.safeguardTrustedHosts : [];
  return trusted.some((d) => {
    const c = normalizeHost(d);
    return c && (h === c || h.endsWith("." + c));
  });
}

async function recordThreatBlocked(delta = 1) {
  const n = Math.max(1, Number(delta) || 1);
  try {
    const cur = await chrome.storage.local.get({ totalThreatsBlocked: 0 });
    await chrome.storage.local.set({ totalThreatsBlocked: (cur.totalThreatsBlocked || 0) + n });
  } catch {}
}

async function checkAndBlockTabNavigation(tabId, rawUrl) {
  if (!tabId || !rawUrl || !rawUrl.startsWith("http")) return;
  if (!globalThis.HyperSafeGuard) return;
  try {
    const cfg = await getConfig();
    if (cfg.safeguardEnabled === false) return;
    const verdict = globalThis.HyperSafeGuard.inspectUrl(rawUrl, {
      customBlocked: cfg.adblockCustomDomains || [],
    });
    if (verdict.level !== "danger") return;
    if (isHostDoorAllowed(verdict.host, cfg)) return;

    await recordThreatBlocked(1);
    const params = new URLSearchParams({
      url: verdict.finalUrl || rawUrl,
      host: verdict.host || "",
      score: String(verdict.score || 80),
      brand: verdict.matchedBrand || "",
      reasons: JSON.stringify(verdict.reasons || []),
    });
    const blockedUrl = chrome.runtime.getURL(`blocked.html?${params.toString()}`);
    chrome.tabs.update(tabId, { url: blockedUrl }, () => { void chrome.runtime.lastError; });
  } catch {}
}

// =========================================================================
// HYPERSHIELD ADBLOCKER — MV3 DECLARATIVE NET REQUEST ENGINE & LIVE STATS
// =========================================================================
const tabBlockedMap = new Map();

function normalizeHost(input) {
  try {
    const raw = String(input || "").trim().toLowerCase();
    if (!raw) return "";
    const host = raw.includes("://") ? new URL(raw).hostname : raw.split("/")[0];
    return host.replace(/^www\./, "").replace(/[^a-z0-9.-]/g, "");
  } catch {
    return "";
  }
}

async function applyAdblockDnrRules(cfg) {
  if (!chrome.declarativeNetRequest) return;
  try {
    const enabled = cfg.adblockEnabled !== false;
    await chrome.declarativeNetRequest.updateEnabledRulesets({
      enableRulesetIds: enabled ? ["hypershield_ads"] : [],
      disableRulesetIds: enabled ? [] : ["hypershield_ads"],
    });

    const existing = await chrome.declarativeNetRequest.getDynamicRules();
    const removeRuleIds = existing.map((r) => r.id);
    const addRules = [];

    if (enabled) {
      // Priority 100: per-site whitelist allow rules
      const wl = Array.isArray(cfg.adblockWhitelist) ? cfg.adblockWhitelist : [];
      wl.slice(0, 200).forEach((dom, idx) => {
        const host = normalizeHost(dom);
        if (!host) return;
        addRules.push({
          id: 10001 + idx,
          priority: 100,
          action: { type: "allow" },
          condition: {
            initiatorDomains: [host],
            resourceTypes: ["main_frame", "script", "image", "sub_frame", "xmlhttprequest", "media", "other", "ping"],
          },
        });
      });

      // Priority 50: user custom blocked domains
      const custom = Array.isArray(cfg.adblockCustomDomains) ? cfg.adblockCustomDomains : [];
      custom.slice(0, 200).forEach((dom, idx) => {
        const host = normalizeHost(dom);
        if (!host) return;
        addRules.push({
          id: 20001 + idx,
          priority: 50,
          action: { type: "block" },
          condition: {
            urlFilter: `||${host}^`,
            resourceTypes: ["script", "image", "sub_frame", "xmlhttprequest", "media", "other", "ping"],
          },
        });
      });
    }

    await chrome.declarativeNetRequest.updateDynamicRules({ removeRuleIds, addRules });
  } catch {}
}

async function recordBlockedDelta(tabId, delta) {
  const n = Math.max(0, Number(delta) || 0);
  if (!n) return;
  if (tabId) {
    tabBlockedMap.set(tabId, (tabBlockedMap.get(tabId) || 0) + n);
  }
  try {
    const cur = await chrome.storage.local.get({ totalAdsBlocked: 0 });
    await chrome.storage.local.set({ totalAdsBlocked: (cur.totalAdsBlocked || 0) + n });
  } catch {}
}

// =========================================================================
// IDM-GRADE NETWORK MEDIA SNIFFER (Captures HLS .m3u8, DASH .mpd, MP4/WebM per tab)
// =========================================================================
const tabSniffedMedia = new Map();
const SNIFF_STREAM_RE = /(\.m3u8|\.mpd)(?:[?#]|$)|format=(?:m3u8|mpd)/i;
const SNIFF_SKIP_RE = /(googlevideo\.com|doubleclick\.net|googlesyndication|admicro\.vn|[?&](?:range|sq|seg)=|\.m4s(?:[?#]|$)|\.ts(?:[?#]|$))/i;

function recordSniffedMedia(tabId, entry) {
  if (!tabId || tabId < 0 || !entry?.url) return;
  let list = tabSniffedMedia.get(tabId);
  if (!list) {
    list = [];
    tabSniffedMedia.set(tabId, list);
  }
  const idx = list.findIndex((x) => x.url === entry.url);
  if (idx >= 0) {
    list[idx] = { ...list[idx], ...entry, ts: Date.now() };
  } else {
    list.unshift({ ...entry, ts: Date.now() });
    if (list.length > 25) list.pop();
  }
}

if (chrome.webRequest?.onHeadersReceived) {
  chrome.webRequest.onHeadersReceived.addListener(
    (details) => {
      const { tabId, url, responseHeaders, statusCode } = details;
      if (!tabId || tabId < 0 || !url || !url.startsWith("http") || statusCode >= 400) return;
      if (SNIFF_SKIP_RE.test(url)) return;

      let ct = "";
      let cl = 0;
      for (const h of responseHeaders || []) {
        const n = (h.name || "").toLowerCase();
        if (n === "content-type") ct = (h.value || "").split(";")[0].trim().toLowerCase();
        else if (n === "content-length") cl = parseInt(h.value || "0", 10) || 0;
      }

      const isStream =
        SNIFF_STREAM_RE.test(url) ||
        ct.includes("mpegurl") ||
        ct.includes("dash+xml");
      const isDirectVideo =
        (ct.startsWith("video/") || ct.startsWith("audio/")) &&
        (cl === 0 || cl >= 180 * 1024);

      if (!isStream && !isDirectVideo) return;

      // For Facebook fbcdn segmented mp4 requests (bytestart/byteend), normalize to clean full-stream URL!
      let finalUrl = url;
      if (/fbcdn\.net/i.test(url) && /[?&]bytestart=/i.test(url)) {
        try {
          const u = new URL(url);
          u.searchParams.delete("bytestart");
          u.searchParams.delete("byteend");
          finalUrl = u.toString();
        } catch {}
      }

      recordSniffedMedia(tabId, {
        url: finalUrl,
        contentType: ct,
        size: cl,
        category: ct.startsWith("audio/") ? "audio" : "video",
        ext: isStream ? (url.toLowerCase().includes(".mpd") || ct.includes("dash") ? "MPD" : "M3U8") : (ct.split("/")[1] || "MP4").toUpperCase().slice(0, 5),
        special: isStream ? "stream" : "direct",
      });
    },
    { urls: ["http://*/*", "https://*/*"] },
    ["responseHeaders"]
  );
}

if (chrome.tabs?.onRemoved) {
  chrome.tabs.onRemoved.addListener((tabId) => {
    tabBlockedMap.delete(tabId);
    tabSniffedMedia.delete(tabId);
    if (liveAsrTabId === tabId) stopTabAudioAsr();
  });
}
if (chrome.tabs?.onUpdated) {
  chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
    if (changeInfo.url) {
      tabSniffedMedia.delete(tabId);
      checkAndBlockTabNavigation(tabId, changeInfo.url);
    }
    if (changeInfo.status === "loading") {
      tabBlockedMap.set(tabId, 0);
    }
  });
}
if (chrome.storage?.onChanged) {
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "sync" && (changes.adblockEnabled || changes.adblockWhitelist || changes.adblockCustomDomains)) {
      getConfig().then(applyAdblockDnrRules);
    }
  });
}

async function getConfig() {
  const data = await chrome.storage.sync.get(DEFAULT_CFG);
  return { ...DEFAULT_CFG, ...data };
}

function baseUrl(port) {
  return `http://127.0.0.1:${port || 8765}`;
}

async function syncWithHyperDM(allowAutoReload = true) {
  try {
    const cfg = await getConfig();
    const res = await fetch(`${baseUrl(cfg.port)}/api/sync/status?catalog=true`);
    if (!res.ok) return { ok: false };
    const st = await res.json();

    const prev = await chrome.storage.local.get({
      loadedExtHash: "",
      lastReloadAt: 0,
    });

    await chrome.storage.local.set({
      sync_catalog: st.sync_catalog || null,
      server_version: st.app_version || "",
      server_ext_version: st.extension_version || "",
      server_build_id: st.build_id || "",
      last_sync_at: Date.now(),
    });

    if (!prev.loadedExtHash && st.ext_hash) {
      await chrome.storage.local.set({ loadedExtHash: st.ext_hash });
      return { ok: true, status: st, reloaded: false };
    }

    const hashChanged = Boolean(st.ext_hash && prev.loadedExtHash && st.ext_hash !== prev.loadedExtHash);
    const cooldownOk = Date.now() - (prev.lastReloadAt || 0) > 6000;

    if (allowAutoReload && cfg.autoReloadExtension && hashChanged && cooldownOk) {
      await chrome.storage.local.set({
        loadedExtHash: st.ext_hash,
        lastReloadAt: Date.now(),
      });
      // Automatically reload unpacked extension from disk when HyperDM detects updated extension files!
      setTimeout(() => {
        try { chrome.runtime.reload(); } catch {}
      }, 250);
      return { ok: true, status: st, reloaded: true };
    }

    return { ok: true, status: st, reloaded: false };
  } catch {
    return { ok: false };
  }
}

function setupSyncAlarm() {
  try {
    chrome.alarms?.create("hyperdm-auto-sync", { periodInMinutes: 1 });
  } catch {}
}

if (chrome.alarms?.onAlarm) {
  chrome.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === "hyperdm-auto-sync") {
      syncWithHyperDM(true);
    }
  });
}

if (chrome.runtime.onStartup) {
  chrome.runtime.onStartup.addListener(() => {
    setupSyncAlarm();
    syncWithHyperDM(true);
    getConfig().then(applyAdblockDnrRules);
  });
}

const _cookieCache = new Map(); // rootDomain -> { ts, entries }

async function collectLocalCookies(targetUrl, cfg) {
  if (!cfg.sendSocialCookies || !chrome.cookies?.getAll) return null;
  try {
    const u = new URL(targetUrl);
    if (!u.protocol.startsWith("http")) return null;
    const parts = u.hostname.split(".");
    const rootDomain = parts.length >= 2 ? parts.slice(-2).join(".") : u.hostname;
    const cached = _cookieCache.get(rootDomain);
    if (cached && Date.now() - cached.ts < 30000) return cached.entries;
    const list = await chrome.cookies.getAll({ domain: rootDomain });
    const entries =
      list && list.length
        ? list.map((c) => ({
            domain: c.domain,
            name: c.name,
            value: c.value,
            path: c.path || "/",
            secure: !!c.secure,
            expirationDate: c.expirationDate ? Math.floor(c.expirationDate) : 0,
          }))
        : null;
    _cookieCache.set(rootDomain, { ts: Date.now(), entries });
    return entries;
  } catch {
    return null;
  }
}

function sanitizeDownloadUrl(rawUrl) {
  try {
    const u = new URL(rawUrl);
    // Strip ephemeral partial-byte CDN query parameters (fbcdn/tiktok/range) that cause mid-video stalls!
    if (/fbcdn\.net|tiktokcdn|cdninstagram/i.test(u.hostname)) {
      u.searchParams.delete("bytestart");
      u.searchParams.delete("byteend");
      u.searchParams.delete("range");
    }
    return u.toString();
  } catch {
    return rawUrl;
  }
}

async function fetchWithTimeout(url, options = {}, timeoutMs = 15000) {
  const ac = new AbortController();
  const tid = setTimeout(() => ac.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: ac.signal });
  } finally {
    clearTimeout(tid);
  }
}

async function sendToHyperDM(url, opts = {}) {
  const cfg = await getConfig();
  const cleanUrl = sanitizeDownloadUrl(url);
  const cookieEntries = await collectLocalCookies(cleanUrl, cfg);
  const payload = {
    url: cleanUrl,
    filename: opts.filename || null,
    task_type: opts.task_type || null,
    download_profile: opts.download_profile || "auto",
    format_id: opts.format_id || null,
    audio_only: !!opts.audio_only,
    audio_format: opts.audio_format || null,
    download_subtitles: !!opts.download_subtitles,
    export_format: opts.export_format || null,
    organize_by_category:
      opts.organize_by_category !== undefined ? opts.organize_by_category : cfg.organizeByCategory,
    referer: opts.referer || null,
    cookie_entries: cookieEntries,
    browser_ua: navigator.userAgent || null,
    post_process: opts.post_process || null,
    auto_start: true,
  };

  let lastErr = null;
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const res = await fetchWithTimeout(
        `${baseUrl(cfg.port)}/api/downloads`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        },
        15000
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      return { task: await res.json(), port: cfg.port };
    } catch (e) {
      lastErr = e;
      if (attempt === 0) await new Promise((r) => setTimeout(r, 700));
    }
  }
  throw lastErr || new Error("Không kết nối được máy chủ HyperDM.");
}

function watchTaskCompletion(taskId, port, tabId) {
  if (!taskId || !tabId) return;
  let tries = 0;
  const maxTries = 180; // ~4.5 minutes for long HD/4K videos
  const poll = async () => {
    tries++;
    try {
      const r = await fetchWithTimeout(`${baseUrl(port)}/api/downloads/${encodeURIComponent(taskId)}`, {}, 6000);
      if (!r.ok) return;
      const t = await r.json();
      if (t.status === "completed") {
        notifyTab(tabId, `✅ Tải hoàn tất 100%: ${t.filename || "Tệp đã lưu vào HyperDM"}`, true);
        return;
      }
      if (t.status === "error") {
        const msg = (t.error || "Không thể tải xuống").slice(0, 120);
        notifyTab(tabId, `❌ Lỗi tải: ${msg}`, false);
        return;
      }
      if (t.status === "canceled" || t.status === "paused") return;
    } catch {
      // Transient hiccup while app is busy — keep watching instead of giving up!
    }
    if (tries < maxTries) {
      setTimeout(poll, 1500);
    }
  };
  setTimeout(poll, 1500);
}

async function analyzeWithHyperDM(url, opts = {}) {
  const cfg = await getConfig();
  const cookieEntries = await collectLocalCookies(url, cfg);
  const res = await fetch(`${baseUrl(cfg.port)}/api/analyze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      url,
      referer: opts.referer || null,
      cookie_entries: cookieEntries,
      browser_ua: navigator.userAgent || null,
      download_profile: opts.download_profile || "auto",
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

async function sendBatchToHyperDM(urls, opts = {}) {
  const cfg = await getConfig();
  const firstUrl = (urls || []).find((u) => typeof u === "string" && u.startsWith("http"));
  const cookieEntries = firstUrl ? await collectLocalCookies(firstUrl, cfg) : null;
  const res = await fetch(`${baseUrl(cfg.port)}/api/downloads/batch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      urls,
      connections: 8,
      download_profile: opts.download_profile || "auto",
      organize_by_category:
        opts.organize_by_category !== undefined ? opts.organize_by_category : cfg.organizeByCategory,
      cookie_entries: cookieEntries,
      browser_ua: navigator.userAgent || null,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

async function openInHyperDMEditor(url = "", openEditor = true) {
  const cfg = await getConfig();
  // Prefer opening the NATIVE Windows Desktop App (HyperDM.exe) — no web browser tab!
  const res = await fetch(`${baseUrl(cfg.port)}/api/desktop/open`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url: url || null, open_editor: !!openEditor }),
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return res.json();
}

chrome.runtime.onInstalled.addListener(() => {
  setupSyncAlarm();
  syncWithHyperDM(false);
  getConfig().then(applyAdblockDnrRules);
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "hyperdm-root",
      title: "⚡ HyperDM — Tải Siêu Tốc",
      contexts: ["link", "video", "audio", "image", "page"],
    });
    chrome.contextMenus.create({
      id: "hyperdm-dl-auto",
      parentId: "hyperdm-root",
      title: "⚡ Tải ngay (Tự nhận diện video/định dạng)",
      contexts: ["link", "video", "audio", "image", "page"],
    });
    chrome.contextMenus.create({
      id: "hyperdm-dl-mp3",
      parentId: "hyperdm-root",
      title: "🎵 Tải chỉ Âm thanh (MP3 320kbps)",
      contexts: ["link", "video", "audio", "page"],
    });
    chrome.contextMenus.create({
      id: "hyperdm-dl-md",
      parentId: "hyperdm-root",
      title: "📄 Lưu trang/tài liệu thành Markdown (.md)",
      contexts: ["link", "page"],
    });
    chrome.contextMenus.create({
      id: "hyperdm-dl-edit",
      parentId: "hyperdm-root",
      title: "✂️ Chọn định dạng & Chỉnh sửa trong HyperDM",
      contexts: ["link", "video", "audio", "image", "page"],
    });
  });
});

function notifyTab(tabId, text, ok = true) {
  if (!tabId) return;
  chrome.tabs.sendMessage(tabId, { type: "HYPERDM_TOAST", text, ok }).catch(() => {});
}

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  let url = info.srcUrl || info.linkUrl || info.pageUrl || tab?.url;
  // If user right-clicked on a social feed page (e.g., TikTok For You), ask content script for the active video URL!
  if ((!info.linkUrl && (!info.srcUrl || info.srcUrl.startsWith("blob:"))) && tab?.id) {
    try {
      const activeRes = await chrome.tabs.sendMessage(tab.id, { type: "HYPERDM_GET_ACTIVE_VIDEO" });
      if (activeRes?.url) url = activeRes.url;
    } catch {}
  }
  if (!url) return;

  if (info.menuItemId === "hyperdm-dl-edit") {
    await openInHyperDMEditor(url);
    return;
  }

  const referer = tab?.url || info.pageUrl || null;
  let opts = { referer };
  let label = "định dạng tự động";
  if (info.menuItemId === "hyperdm-dl-mp3") {
    opts = { ...opts, download_profile: "audio", audio_only: true, audio_format: "mp3" };
    label = "MP3 320kbps";
  } else if (info.menuItemId === "hyperdm-dl-md") {
    opts = { ...opts, download_profile: "documents", export_format: "md" };
    label = "Markdown (.md)";
  }

  try {
    const { task, port } = await sendToHyperDM(url, opts);
    notifyTab(tab?.id, `⚡ Đã gửi sang HyperDM (${label}) — đang tải...`, true);
    if (task?.id && tab?.id) watchTaskCompletion(task.id, port, tab.id);
  } catch {
    notifyTab(tab?.id, "Không kết nối được HyperDM — hãy mở ứng dụng HyperDM trên máy trước.", false);
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "HYPERDM_ADD") {
    const opts = { referer: sender?.tab?.url || null, ...(msg.opts || {}) };
    sendToHyperDM(msg.url, opts)
      .then(({ task, port }) => {
        if (task?.id && sender?.tab?.id) watchTaskCompletion(task.id, port, sender.tab.id);
        sendResponse({ ok: true, task });
      })
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "HYPERDM_ANALYZE") {
    const opts = { referer: sender?.tab?.url || null, ...(msg.opts || {}) };
    analyzeWithHyperDM(msg.url, opts)
      .then((info) => sendResponse({ ok: true, info }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "HYPERDM_BATCH") {
    sendBatchToHyperDM(msg.urls || [], msg.opts || {})
      .then((res) => sendResponse({ ok: true, res }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "HYPERDM_OPEN_EDITOR") {
    openInHyperDMEditor(msg.url || "", true)
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "HYPERDM_OPEN_APP") {
    openInHyperDMEditor("", false)
      .then(() => sendResponse({ ok: true }))
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "HYPERDM_UPDATER_CHECK") {
    getConfig()
      .then(async (cfg) => {
        const r = await fetch(`${baseUrl(cfg.port)}/api/updater/check`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        sendResponse({ ok: true, data: await r.json() });
      })
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "HYPERDM_UPDATER_APPLY") {
    getConfig()
      .then(async (cfg) => {
        const r = await fetch(`${baseUrl(cfg.port)}/api/updater/apply`, { method: "POST" });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const data = await r.json();
        setTimeout(() => syncWithHyperDM(true), 2500);
        sendResponse({ ok: true, data });
      })
      .catch((err) => sendResponse({ ok: false, error: err.message }));
    return true;
  }

  if (msg.type === "HYPERDM_BADGE_COUNT") {
    const tabId = sender?.tab?.id;
    if (tabId) {
      const n = Number(msg.count) || 0;
      try {
        chrome.action.setBadgeText({ text: n > 0 ? (n > 99 ? "99+" : String(n)) : "", tabId }, () => { void chrome.runtime.lastError; });
        chrome.action.setBadgeBackgroundColor({ color: "#0ea5e9", tabId }, () => { void chrome.runtime.lastError; });
      } catch {}
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "HYPERDM_SYNC_NOW") {
    syncWithHyperDM(true)
      .then((res) => sendResponse(res))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (msg.type === "HYPERDM_RELOAD_EXT") {
    sendResponse({ ok: true });
    setTimeout(() => {
      try { chrome.runtime.reload(); } catch {}
    }, 150);
    return false;
  }

  if (msg.type === "HYPERTR_DEVICE_INFO") {
    getConfig()
      .then(async (cfg) => {
        const info = await fetchDeviceLanguageInfo(cfg);
        sendResponse({ ok: true, ...info, configured: cfg.trMyLang || "device" });
      })
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (msg.type === "HYPERTR_OFFSCREEN_SUB_SYNC") {
    if (msg.tabId) {
      chrome.tabs.sendMessage(
        msg.tabId,
        {
          type: "HYPERTR_DUB_SYNC",
          phase: msg.phase,
          current_ms: msg.current_ms,
          duration_ms: msg.duration_ms,
          word_timings: msg.word_timings || [],
          original: msg.original,
          translated: msg.translated,
          detected_lang: msg.detected_lang,
          target_lang: msg.target_lang,
          same_language: !!msg.same_language,
        },
        () => { void chrome.runtime.lastError; }
      );
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "HYPERGUARD_MEDIA_HEARTBEAT") {
    getConfig()
      .then((cfg) => {
        fetch(`${baseUrl(cfg.port)}/api/guard/media-heartbeat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ source: msg.source || "browser_video" }),
        }).catch(() => {});
      })
      .catch(() => {});
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "HYPERTR_ASR_CHUNK") {
    getConfig()
      .then(async (cfg) => {
        const effLang = await resolveEffectiveTargetLang(msg.target_lang, cfg);
        const r = await fetch(`${baseUrl(cfg.port)}/api/translate/asr-chunk`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            audio_b64: msg.audio_b64 || "",
            target_lang: effLang,
            gender: msg.gender || cfg.trVoiceGender || "female",
            region: msg.region || "bac",
            auto_match_gender: msg.auto_match_gender !== false,
            mute_during_music: msg.mute_during_music !== false,
            prev_gender: msg.prev_gender || "",
            locked_lang: msg.locked_lang || "",
            style: msg.style || "auto",
            title: msg.title || "",
            include_tts: msg.include_tts !== false,
            previous_text: msg.previous_text || "",
            browser_locale: msg.browser_locale || "",
          }),
        });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const data = await r.json();
        const tid = msg.tabId || sender?.tab?.id;
        if (tid && data?.has_speech) {
          chrome.tabs.sendMessage(
            tid,
            {
              type: "HYPERTR_LIVE_SUB",
              original: data.original,
              translated: data.translated,
              detected_lang: data.detected_lang,
              detected_name: data.detected_name,
              target_lang: data.target_lang,
              target_name: data.target_name,
              same_language: !!data.same_language,
              audio_context: data.audio_context || "speech",
              skip_dub: !!data.skip_dub,
              speaker_gender: data.speaker_gender || "",
              matched_voice: data.matched_voice || "",
              context_reason: data.context_reason || "",
              word_timings: data.word_timings || [],
              duration_ms: data.duration_ms || 0,
            },
            () => { void chrome.runtime.lastError; }
          );
        }
        sendResponse({ ok: true, ...data });
      })
      .catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === "HYPERTR_TOGGLE_TAB_ASR") {
    (async () => {
      try {
        const tid = msg.tabId || sender?.tab?.id;
        if (liveAsrTabId && liveAsrTabId === tid) {
          await stopTabAudioAsr();
          sendResponse({ ok: true, active: false });
        } else {
          const res = await startTabAudioAsr(tid);
          sendResponse(res);
        }
      } catch (e) {
        sendResponse({ ok: false, error: e?.message || String(e) });
      }
    })();
    return true;
  }

  if (msg.type === "HYPERTR_STOP_TAB_ASR") {
    stopTabAudioAsr().then(() => sendResponse({ ok: true, active: false }));
    return true;
  }

  if (msg.type === "HYPERTR_SET_TAB_VOICE") {
    chrome.runtime.sendMessage(
      {
        target: "offscreen",
        type: "OFFSCREEN_UPDATE_OPTS",
        speak: typeof msg.speak === "boolean" ? msg.speak : undefined,
        region: msg.region,
        autoMatchGender: msg.autoMatchGender,
        muteDuringMusic: msg.muteDuringMusic,
        style: msg.style,
      },
      () => { void chrome.runtime.lastError; sendResponse({ ok: true }); }
    );
    return true;
  }

  if (msg.type === "HYPERTR_TAB_ASR_STATUS") {
    const tid = msg.tabId || sender?.tab?.id;
    sendResponse({ ok: true, active: Boolean(liveAsrTabId && liveAsrTabId === tid), tabId: liveAsrTabId });
    return false;
  }

  if (msg.type === "OFFSCREEN_CAPTURE_ENDED") {
    if (msg.tabId && liveAsrTabId === msg.tabId) {
      liveAsrTabId = null;
      chrome.tabs.sendMessage(msg.tabId, { type: "HYPERTR_TAB_ASR_STATE", active: false }, () => { void chrome.runtime.lastError; });
    }
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "HYPERTR_TRANSLATE") {
    getConfig()
      .then(async (cfg) => {
        const effLang = await resolveEffectiveTargetLang(msg.target_lang, cfg);
        try {
          const r = await fetch(`${baseUrl(cfg.port)}/api/translate/text`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: msg.text, target_lang: effLang, source_lang: msg.source_lang || "auto" }),
          });
          if (r.ok) return sendResponse({ ok: true, ...(await r.json()) });
        } catch {}
        sendResponse(await directFallbackTranslate(msg.text || "", effLang, msg.source_lang || "auto"));
      })
      .catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === "HYPERTR_BATCH") {
    getConfig()
      .then(async (cfg) => {
        const effLang = await resolveEffectiveTargetLang(msg.target_lang, cfg);
        try {
          const r = await fetch(`${baseUrl(cfg.port)}/api/translate/batch`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              texts: msg.texts || [],
              target_lang: effLang,
              style: msg.style || "auto",
              title: msg.title || "",
              prev_lines: msg.prev_lines || [],
            }),
          });
          if (r.ok) return sendResponse({ ok: true, ...(await r.json()) });
        } catch {}
        const items = [];
        for (const t of (msg.texts || []).slice(0, 20)) {
          try { items.push(await directFallbackTranslate(t, effLang)); }
          catch { items.push({ original: t, translated: t, detected_lang: "en" }); }
        }
        sendResponse({ ok: true, items });
      })
      .catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === "HYPERTR_CHAT") {
    getConfig()
      .then(async (cfg) => {
        const effLang = await resolveEffectiveTargetLang(msg.my_lang, cfg);
        try {
          const r = await fetch(`${baseUrl(cfg.port)}/api/translate/chat`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              my_text: msg.my_text || "",
              peer_messages: msg.peer_messages || [],
              my_lang: effLang,
              override_target: msg.override_target || "auto",
            }),
          });
          if (r.ok) return sendResponse({ ok: true, ...(await r.json()) });
        } catch {}
        let peerLang = msg.override_target && msg.override_target !== "auto" ? msg.override_target : "";
        if (!peerLang && (msg.peer_messages || []).length) {
          const p = await directFallbackTranslate((msg.peer_messages || []).slice(-3).join(" "), effLang);
          peerLang = p.detected_lang || "en";
        }
        if (!peerLang) peerLang = "en";
        const tr = await directFallbackTranslate(msg.my_text || "", peerLang);
        sendResponse({ ok: true, peer_lang: peerLang, peer_lang_name: peerLang.toUpperCase(), translated: tr.translated, already_matched: tr.detected_lang === peerLang });
      })
      .catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === "HYPERTR_TTS") {
    getConfig()
      .then(async (cfg) => {
        const effLang = await resolveEffectiveTargetLang(msg.lang, cfg);
        const r = await fetch(`${baseUrl(cfg.port)}/api/translate/tts`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text: msg.text || "",
            lang: effLang,
            gender: msg.gender || cfg.trVoiceGender,
            rate: msg.rate || "+12%",
            engine: msg.engine || "auto",
            voice_name: msg.voice_name || cfg.trVoiceName || "",
          }),
        });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        sendResponse({ ok: true, ...(await r.json()) });
      })
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (msg.type === "HYPERTR_TTS_BATCH") {
    getConfig()
      .then(async (cfg) => {
        const effLang = await resolveEffectiveTargetLang(msg.lang, cfg);
        const r = await fetch(`${baseUrl(cfg.port)}/api/translate/tts-batch`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            texts: msg.texts || [],
            lang: effLang,
            gender: msg.gender || cfg.trVoiceGender,
            rate: msg.rate || "+12%",
            engine: msg.engine || "auto",
            voice_name: msg.voice_name || cfg.trVoiceName || "",
          }),
        });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        sendResponse({ ok: true, ...(await r.json()) });
      })
      .catch(() => sendResponse({ ok: false, items: [] }));
    return true;
  }

  if (msg.type === "HYPERTR_VIDEO_CAPTIONS") {
    getConfig()
      .then(async (cfg) => {
        const effLang = await resolveEffectiveTargetLang(msg.target_lang, cfg);
        const tid = sender?.tab?.id;
        let streamUrl = msg.stream_url || "";
        if (!streamUrl && tid) {
          const sniffed = tabSniffedMedia.get(tid) || [];
          const vidStream = sniffed.find((x) => x.category === "video" || x.category === "audio");
          if (vidStream?.url) streamUrl = vidStream.url;
        }
        const r = await fetch(`${baseUrl(cfg.port)}/api/translate/video-captions`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url: msg.url || "",
            stream_url: streamUrl,
            target_lang: effLang,
            region: msg.region || "bac",
            style: msg.style || "auto",
            browser_locale: msg.browser_locale || "",
          }),
        });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        sendResponse({ ok: true, ...(await r.json()) });
      })
      .catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === "SAFEGUARD_INSPECT_URL") {
    getConfig()
      .then((cfg) => {
        const verdict = globalThis.HyperSafeGuard
          ? globalThis.HyperSafeGuard.inspectUrl(msg.url || "", { customBlocked: cfg.adblockCustomDomains || [], fromSocial: !!msg.fromSocial })
          : { level: "safe", score: 0, reasons: [] };
        const doorOpen = isHostDoorAllowed(verdict.host, cfg);
        sendResponse({ ok: true, verdict, doorOpen });
      })
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (msg.type === "SAFEGUARD_OPEN_DOOR") {
    (async () => {
      const cfg = await getConfig();
      const host = normalizeHost(msg.host || msg.url || "");
      if (!host) return sendResponse({ ok: false });
      if (msg.permanent) {
        const cur = (Array.isArray(cfg.safeguardTrustedHosts) ? cfg.safeguardTrustedHosts : []).map(normalizeHost).filter(Boolean);
        const next = Array.from(new Set([...cur, host]));
        await chrome.storage.sync.set({ safeguardTrustedHosts: next });
      } else {
        tempDoorAllow.set(host, Date.now() + 15 * 60 * 1000); // 15 minutes private door
      }
      sendResponse({ ok: true, host, permanent: !!msg.permanent });
    })();
    return true;
  }

  if (msg.type === "SAFEGUARD_REVOKE_DOOR") {
    (async () => {
      const cfg = await getConfig();
      const host = normalizeHost(msg.host || "");
      if (!host) return sendResponse({ ok: false });
      tempDoorAllow.delete(host);
      const cur = (Array.isArray(cfg.safeguardTrustedHosts) ? cfg.safeguardTrustedHosts : []).map(normalizeHost).filter(Boolean);
      const next = cur.filter((d) => d !== host);
      await chrome.storage.sync.set({ safeguardTrustedHosts: next });
      sendResponse({ ok: true, trustedHosts: next });
    })();
    return true;
  }

  if (msg.type === "SAFEGUARD_GET_STATUS") {
    (async () => {
      const cfg = await getConfig();
      const loc = await chrome.storage.local.get({ totalThreatsBlocked: 0 });
      const activeTemp = [];
      const now = Date.now();
      for (const [h, exp] of tempDoorAllow.entries()) {
        if (exp > now) activeTemp.push({ host: h, minutesLeft: Math.max(1, Math.ceil((exp - now) / 60000)) });
        else tempDoorAllow.delete(h);
      }
      const verdict = msg.url && globalThis.HyperSafeGuard
        ? globalThis.HyperSafeGuard.inspectUrl(msg.url, { customBlocked: cfg.adblockCustomDomains || [] })
        : null;
      sendResponse({
        ok: true,
        safeguardEnabled: cfg.safeguardEnabled !== false,
        safeguardSocialLinks: cfg.safeguardSocialLinks !== false,
        totalThreatsBlocked: loc.totalThreatsBlocked || 0,
        trustedHosts: Array.isArray(cfg.safeguardTrustedHosts) ? cfg.safeguardTrustedHosts : [],
        tempDoors: activeTemp,
        pageVerdict: verdict,
      });
    })();
    return true;
  }

  if (msg.type === "SAFEGUARD_THREAT_DELTA") {
    recordThreatBlocked(msg.count || 1);
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "HYPERDM_GET_SNIFFED_MEDIA") {
    const tid = msg.tabId || sender?.tab?.id;
    const list = tid ? tabSniffedMedia.get(tid) || [] : [];
    sendResponse({ ok: true, items: list });
    return false;
  }

  if (msg.type === "HYPERDM_SHORTEN_URL") {
    getConfig()
      .then(async (cfg) => {
        const r = await fetchWithTimeout(
          `${baseUrl(cfg.port)}/api/shortener/shorten`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: msg.url || "", provider: "auto", include_qr: false }),
          },
          15000
        );
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
        sendResponse({ ok: true, data: d });
      })
      .catch((e) => sendResponse({ ok: false, error: e.message }));
    return true;
  }

  if (msg.type === "HYPERSHIELD_BLOCKED_DELTA") {
    recordBlockedDelta(sender?.tab?.id, msg.count || 1);
    sendResponse({ ok: true });
    return false;
  }

  if (msg.type === "HYPERSHIELD_GET_STATS") {
    (async () => {
      const cfg = await getConfig();
      const loc = await chrome.storage.local.get({ totalAdsBlocked: 0 });
      const host = normalizeHost(msg.url || "");
      const wl = Array.isArray(cfg.adblockWhitelist) ? cfg.adblockWhitelist : [];
      const isWhitelisted = Boolean(host && wl.some((d) => host === normalizeHost(d) || host.endsWith("." + normalizeHost(d))));
      sendResponse({
        ok: true,
        adblockEnabled: cfg.adblockEnabled !== false,
        adblockSocial: cfg.adblockSocial !== false,
        host,
        isWhitelisted,
        tabBlocked: msg.tabId ? tabBlockedMap.get(msg.tabId) || 0 : 0,
        totalBlocked: loc.totalAdsBlocked || 0,
        customDomains: Array.isArray(cfg.adblockCustomDomains) ? cfg.adblockCustomDomains : [],
      });
    })();
    return true;
  }

  if (msg.type === "HYPERSHIELD_TOGGLE_SITE") {
    (async () => {
      const cfg = await getConfig();
      const host = normalizeHost(msg.host || msg.url || "");
      if (!host) return sendResponse({ ok: false });
      const wl = (Array.isArray(cfg.adblockWhitelist) ? cfg.adblockWhitelist : []).map(normalizeHost).filter(Boolean);
      const exists = wl.includes(host);
      const next = exists ? wl.filter((d) => d !== host) : [...wl, host];
      await chrome.storage.sync.set({ adblockWhitelist: next });
      await applyAdblockDnrRules({ ...cfg, adblockWhitelist: next });
      sendResponse({ ok: true, isWhitelisted: !exists, host });
    })();
    return true;
  }

  if (msg.type === "HYPERSHIELD_CUSTOM_DOMAIN") {
    (async () => {
      const cfg = await getConfig();
      const host = normalizeHost(msg.domain || "");
      if (!host) return sendResponse({ ok: false, error: "Tên miền không hợp lệ" });
      const list = (Array.isArray(cfg.adblockCustomDomains) ? cfg.adblockCustomDomains : []).map(normalizeHost).filter(Boolean);
      const next = msg.action === "remove" ? list.filter((d) => d !== host) : Array.from(new Set([...list, host]));
      await chrome.storage.sync.set({ adblockCustomDomains: next });
      await applyAdblockDnrRules({ ...cfg, adblockCustomDomains: next });
      sendResponse({ ok: true, customDomains: next });
    })();
    return true;
  }

  if (msg.type === "HYPERDM_HEALTH") {
    getConfig()
      .then(async (cfg) => {
        const r = await fetch(`${baseUrl(cfg.port)}/api/health`);
        if (!r.ok) throw new Error("Offline");
        const j = await r.json();
        syncWithHyperDM(true);
        sendResponse({ ok: true, data: j, port: cfg.port });
      })
      .catch(() => sendResponse({ ok: false }));
    return true;
  }
});

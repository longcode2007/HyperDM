const DEFAULT_CFG = {
  port: 8765,
  showFloatingPill: true,
  showVideoOverlayButtons: true,
  showHoverLinks: true,
  showHoverImage: true,
  organizeByCategory: false,
  sendSocialCookies: true,
  autoReloadExtension: true,
};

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
  });
}

async function collectLocalCookies(targetUrl, cfg) {
  if (!cfg.sendSocialCookies || !chrome.cookies?.getAll) return null;
  try {
    const u = new URL(targetUrl);
    if (!u.protocol.startsWith("http")) return null;
    // Collect cookies for the root domain so subdomains (api/www/m) work for TikTok, FB, IG, X, YouTube
    const parts = u.hostname.split(".");
    const rootDomain = parts.length >= 2 ? parts.slice(-2).join(".") : u.hostname;
    const list = await chrome.cookies.getAll({ domain: rootDomain });
    if (!list || !list.length) return null;
    return list.map((c) => ({
      domain: c.domain,
      name: c.name,
      value: c.value,
      path: c.path || "/",
      secure: !!c.secure,
      expirationDate: c.expirationDate ? Math.floor(c.expirationDate) : 0,
    }));
  } catch {
    return null;
  }
}

async function sendToHyperDM(url, opts = {}) {
  const cfg = await getConfig();
  const cookieEntries = await collectLocalCookies(url, cfg);
  const payload = {
    url,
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

  const res = await fetch(`${baseUrl(cfg.port)}/api/downloads`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return { task: await res.json(), port: cfg.port };
}

function watchTaskCompletion(taskId, port, tabId) {
  if (!taskId || !tabId) return;
  let tries = 0;
  const maxTries = 75; // ~90s
  const poll = async () => {
    tries++;
    try {
      const r = await fetch(`${baseUrl(port)}/api/downloads/${encodeURIComponent(taskId)}`);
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
      return;
    }
    if (tries < maxTries) {
      setTimeout(poll, 1200);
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

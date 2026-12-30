const $ = (id) => document.getElementById(id);
const F = globalThis.HyperDMFormats;

let currentTabUrl = "";
let currentTabId = null;
let currentHost = "";
let activePageItem = null;
let scannedItems = [];
let activeFilter = "all";

function setMsg(text, isErr = false) {
  const el = $("msg");
  el.textContent = text;
  el.className = isErr ? "msg err" : "msg";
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

function checkHealth() {
  chrome.runtime.sendMessage({ type: "HYPERDM_HEALTH" }, (res) => {
    const pill = $("status-pill");
    if (res?.ok) {
      const appVer = res.data?.version ? `v${res.data.version}` : `:${res.port}`;
      pill.textContent = `Online ${appVer}`;
      pill.className = "status on";
      // Also check if GitHub has a newer update
      chrome.runtime.sendMessage({ type: "HYPERDM_UPDATER_CHECK" }, (uRes) => {
        if (uRes?.ok && uRes.data?.has_update) {
          $("gh-update-bar").style.display = "block";
          $("gh-update-text").textContent = `🆕 Có bản mới (${uRes.data.remote_short}) trên GitHub!`;
        }
      });
    } else {
      pill.textContent = "Chưa mở HyperDM";
      pill.className = "status";
    }
  });
}

function loadSettings() {
  chrome.storage.sync.get(
    {
      port: 8765,
      showFloatingPill: true,
      showVideoOverlayButtons: true,
      showHoverLinks: true,
      showHoverImage: true,
      organizeByCategory: false,
      sendSocialCookies: true,
      autoReloadExtension: true,
      trMyLang: "device",
      trVoiceGender: "female",
      trAutoPage: true,
      trAutoVideo: true,
      trDisplayMode: "bilingual",
      trAutoChat: true,
    },
    (cfg) => {
      $("opt-port").value = cfg.port;
      $("opt-cookies").checked = cfg.sendSocialCookies;
      $("opt-vidbtn").checked = cfg.showVideoOverlayButtons;
      $("opt-pill").checked = cfg.showFloatingPill;
      $("opt-org").checked = cfg.organizeByCategory;
      $("opt-autoreload").checked = cfg.autoReloadExtension;
      if ($("opt-tr-lang")) $("opt-tr-lang").value = cfg.trMyLang || "device";
      if ($("opt-tr-gender")) $("opt-tr-gender").value = cfg.trVoiceGender || "female";
      if ($("opt-tr-autopage")) $("opt-tr-autopage").checked = cfg.trAutoPage !== false;
      if ($("opt-tr-autovideo")) $("opt-tr-autovideo").checked = cfg.trAutoVideo !== false;
      if ($("opt-tr-mode")) $("opt-tr-mode").value = cfg.trDisplayMode || "bilingual";
      if ($("opt-tr-chat")) $("opt-tr-chat").checked = cfg.trAutoChat !== false;
      loadDeviceTranslateInfo();
    }
  );
}

function saveSettings() {
  const pillOn = $("opt-pill").checked;
  chrome.storage.sync.set(
    {
      port: Number($("opt-port").value) || 8765,
      sendSocialCookies: $("opt-cookies").checked,
      showVideoOverlayButtons: $("opt-vidbtn").checked,
      showFloatingPill: pillOn,
      showHoverLinks: pillOn,
      showHoverImage: pillOn,
      organizeByCategory: $("opt-org").checked,
      autoReloadExtension: $("opt-autoreload").checked,
    },
    () => {
      checkHealth();
      setMsg("Đã lưu cài đặt Extension.");
    }
  );
}

function sendDownload(url, opts = {}, openEditor = false) {
  if (F.isFeedHomepage(url)) {
    setMsg("Đây là trang chủ Feed — hãy chọn 1 video cụ thể trong danh sách bên dưới!", true);
    return;
  }
  const type = openEditor ? "HYPERDM_OPEN_EDITOR" : "HYPERDM_ADD";
  chrome.runtime.sendMessage({ type, url, opts: { referer: currentTabUrl, ...opts } }, (res) => {
    if (res?.ok) {
      setMsg(openEditor ? "Đang mở HyperDM Editor..." : "⚡ Đã chuyển sang HyperDM tải siêu tốc!");
    } else {
      setMsg(res?.error ? `Lỗi: ${res.error}` : "Không kết nối được HyperDM — hãy mở ứng dụng HyperDM trước.", true);
    }
  });
}

function renderPagePresets(pageItem) {
  activePageItem = pageItem;
  $("active-target-url").textContent = pageItem.url;
  $("active-target-url").title = pageItem.url;

  const isBareFeed = F.isFeedHomepage(pageItem.url);
  const wrap = $("page-presets");
  if (isBareFeed) {
    $("active-target-heading").textContent = "Đang ở trang Feed MXH";
    wrap.innerHTML = `<div class="empty">Cuộn tới video bạn muốn xem hoặc chọn từng video trong danh sách quét tự động bên dưới!</div>`;
    return;
  }

  $("active-target-heading").textContent =
    pageItem.special === "social" ? `🎬 Video đang xem (${pageItem.ext || "MXH"})` : "Định dạng đề xuất cho trang";

  const presets = F.getRecommendedFormats(pageItem);
  const canAnalyze = pageItem.category === "video" || pageItem.special === "social" || pageItem.special === "stream";

  wrap.innerHTML =
    presets
      .map((p, i) => `<button class="preset-btn ${i === 0 ? "primary" : ""}" data-pidx="${i}">${escapeHtml(p.label)}</button>`)
      .join("") +
    (canAnalyze ? `<button class="preset-btn analyze-btn" id="btn-live-analyze">🔍 Quét chất lượng thật (4K / 2K / 1080p / dung lượng)...</button>` : "");

  wrap.querySelectorAll("[data-pidx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const chosen = presets[Number(btn.dataset.pidx)];
      if (chosen) sendDownload(pageItem.url, chosen.opts, false);
    });
  });

  $("btn-live-analyze")?.addEventListener("click", (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "⏳ Đang quét chất lượng thật qua HyperDM...";
    chrome.runtime.sendMessage({ type: "HYPERDM_ANALYZE", url: pageItem.url }, (res) => {
      if (chrome.runtime.lastError || !res?.ok || !res.info?.formats?.length) {
        btn.disabled = false;
        btn.textContent = `❌ ${res?.error || "Không phân tích được — hãy mở HyperDM"}`;
        return;
      }
      const realFormats = res.info.formats;
      wrap.innerHTML = realFormats
        .map(
          (f, idx) =>
            `<button class="preset-btn ${idx === 0 ? "primary" : ""}" data-ridx="${idx}">
              ${escapeHtml(f.label)}${f.filesize ? ` (~${fmtBytes(f.filesize)})` : ""}
            </button>`
        )
        .join("");
      wrap.querySelectorAll("[data-ridx]").forEach((rb) => {
        rb.addEventListener("click", () => {
          const rf = realFormats[Number(rb.dataset.ridx)];
          if (rf) {
            sendDownload(pageItem.url, {
              task_type: res.info.type === "video" ? "video" : "http",
              format_id: rf.format_id,
              audio_only: !!rf.audio_only,
              audio_format: rf.audio_format || null,
              filename: res.info.suggested_filename || null,
              thumbnail: res.info.thumbnail || null,
            });
          }
        });
      });
    });
  });
}

function renderFilters() {
  const counts = {};
  scannedItems.forEach((it) => { counts[it.category] = (counts[it.category] || 0) + 1; });
  const cats = Object.keys(counts);
  const el = $("cat-filters");
  el.innerHTML = [
    `<button class="f-pill ${activeFilter === "all" ? "active" : ""}" data-cat="all">Tất cả (${scannedItems.length})</button>`,
    ...cats.map((c) => {
      const m = F.CATEGORY_META[c] || F.CATEGORY_META.other;
      return `<button class="f-pill ${activeFilter === c ? "active" : ""}" data-cat="${c}">${m.label} (${counts[c]})</button>`;
    }),
  ].join("");

  el.querySelectorAll("[data-cat]").forEach((b) => {
    b.addEventListener("click", () => {
      activeFilter = b.dataset.cat;
      renderFilters();
      renderMediaList();
    });
  });
}

function renderMediaList() {
  const filtered = activeFilter === "all" ? scannedItems : scannedItems.filter((x) => x.category === activeFilter);
  const list = $("media-list");
  if (!filtered.length) {
    list.innerHTML = `<div class="empty">Chưa phát hiện thêm video/tệp nào thuộc mục này.</div>`;
    return;
  }

  list.innerHTML = filtered
    .map((it, idx) => {
      const m = F.CATEGORY_META[it.category] || F.CATEGORY_META.other;
      const presets = F.getRecommendedFormats(it);
      return `
        <div class="media-row" data-fidx="${idx}">
          <div class="media-top">
            <span class="tag" style="color:${m.color};border-color:${m.color}55">${escapeHtml(it.ext || m.short)}</span>
            <span class="media-label" title="${escapeHtml(it.url)}">${escapeHtml(it.label)}</span>
            <button class="mini-btn primary" data-toggle-pick="${idx}">Tải ▾</button>
            <button class="mini-btn" data-edit-item="${idx}" title="Chỉnh sửa trong HyperDM">✂️</button>
          </div>
          <div class="inline-picker hidden" id="picker-${idx}">
            ${presets
              .map((p, pi) => `<button class="preset-btn" data-run-fidx="${idx}" data-run-pidx="${pi}">${escapeHtml(p.label)}</button>`)
              .join("")}
          </div>
        </div>`;
    })
    .join("");

  list.querySelectorAll("[data-toggle-pick]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const el = $(`picker-${btn.dataset.togglePick}`);
      if (el) el.classList.toggle("hidden");
    });
  });
  list.querySelectorAll("[data-edit-item]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const it = filtered[Number(btn.dataset.editItem)];
      if (it) sendDownload(it.url, {}, true);
    });
  });
  list.querySelectorAll("[data-run-fidx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const it = filtered[Number(btn.dataset.runFidx)];
      const presets = F.getRecommendedFormats(it);
      const chosen = presets[Number(btn.dataset.runPidx)];
      if (it && chosen) sendDownload(it.url, chosen.opts, false);
    });
  });
}

async function scanActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab?.id) return;
  currentTabId = tab.id;
  currentTabUrl = tab.url || "";
  loadShieldStats();
  loadSafeGuardStats();

  const fallbackInfo = F.classifyUrl(currentTabUrl);
  renderPagePresets({
    url: currentTabUrl,
    label: tab.title || currentTabUrl,
    category: fallbackInfo.category,
    ext: fallbackInfo.ext,
    special: fallbackInfo.special,
  });

  chrome.tabs.sendMessage(tab.id, { type: "HYPERDM_SCAN_PAGE" }, (res) => {
    const domItems = (!chrome.runtime.lastError && res?.items) ? res.items : [];
    if (!chrome.runtime.lastError && res?.pageItem) renderPagePresets(res.pageItem);

    // Also merge IDM-style webRequest sniffed streams (HLS .m3u8, DASH .mpd, horizontal FB/embedded MP4)
    chrome.runtime.sendMessage({ type: "HYPERDM_GET_SNIFFED_MEDIA", tabId: tab.id }, (sRes) => {
      const seen = new Set(domItems.map((x) => x.url));
      const extra = [];
      for (const s of sRes?.items || []) {
        if (!s?.url || seen.has(s.url)) continue;
        seen.add(s.url);
        extra.push({
          url: s.url,
          label: `🎬 Luồng đang phát (${s.ext || "MP4"})${s.size ? ` ~${fmtBytes(s.size)}` : ""}`,
          category: s.category || "video",
          ext: s.ext || "MP4",
          special: s.special || "stream",
        });
      }
      scannedItems = [...extra, ...domItems];
      // If active page is bare social feed and we sniffed a real stream, promote it cleanly!
      if (activePageItem && F.isFeedHomepage(activePageItem.url) && scannedItems[0]) {
        renderPagePresets(scannedItems[0]);
      }
      $("item-count").textContent = String(scannedItems.length);
      activeFilter = "all";
      renderFilters();
      renderMediaList();
    });
  });
}

$("btn-edit-page").addEventListener("click", () => {
  const target = activePageItem?.url || currentTabUrl;
  if (target) sendDownload(target, {}, true);
});
$("btn-shorten-page")?.addEventListener("click", () => {
  const target = activePageItem?.url || currentTabUrl;
  if (!target || !target.startsWith("http")) {
    setMsg("Trang hiện tại không phải đường dẫn web hợp lệ.", true);
    return;
  }
  const btn = $("btn-shorten-page");
  const out = $("short-page-res");
  btn.disabled = true;
  btn.textContent = "⏳...";
  chrome.runtime.sendMessage({ type: "HYPERDM_SHORTEN_URL", url: target }, async (res) => {
    btn.disabled = false;
    btn.textContent = "🔗 Rút gọn";
    if (res?.ok && res.data?.short_url) {
      const shortUrl = res.data.short_url;
      try { await navigator.clipboard.writeText(shortUrl); } catch {}
      if (out) {
        out.style.display = "block";
        out.textContent = `✅ Đã rút gọn & sao chép: ${shortUrl}`;
      }
      setMsg(`🔗 Đã sao chép link ngắn: ${shortUrl}`);
    } else {
      setMsg(`Lỗi rút gọn: ${res?.error || "Hãy mở HyperDM trước."}`, true);
    }
  });
});
$("btn-rescan").addEventListener("click", () => {
  setMsg("Đang quét lại toàn bộ video & định dạng...");
  scanActiveTab();
});
$("btn-dl-filtered").addEventListener("click", () => {
  const filtered = activeFilter === "all" ? scannedItems : scannedItems.filter((x) => x.category === activeFilter);
  if (!filtered.length) return setMsg("Chưa có mục nào để tải.", true);
  chrome.runtime.sendMessage(
    { type: "HYPERDM_BATCH", urls: filtered.map((x) => x.url) },
    (res) => {
      if (res?.ok) setMsg(`⚡ Đã chuyển ${filtered.length} mục sang HyperDM tải hàng loạt!`);
      else setMsg("Không kết nối được HyperDM — hãy mở app HyperDM trước.", true);
    }
  );
});

$("opt-cookies").addEventListener("change", saveSettings);
$("opt-vidbtn").addEventListener("change", saveSettings);
$("opt-pill").addEventListener("change", saveSettings);
$("opt-org").addEventListener("change", saveSettings);
$("opt-autoreload").addEventListener("change", saveSettings);
$("opt-port").addEventListener("change", saveSettings);
$("btn-open-desktop").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "HYPERDM_OPEN_APP" }, (res) => {
    if (res?.ok) setMsg("⚡ Đã mở ứng dụng Desktop HyperDM!");
    else setMsg("Hãy mở HyperDM.exe trên máy trước.", true);
  });
});

$("btn-gh-update").addEventListener("click", (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  btn.textContent = "⏳...";
  setMsg("⬇️ Đang cập nhật từ GitHub & đồng bộ lại Extension...");
  chrome.runtime.sendMessage({ type: "HYPERDM_UPDATER_APPLY" }, (res) => {
    if (res?.ok) {
      setMsg(`✅ ${res.data?.summary || "Đã cập nhật!"} Server & Extension đang tự reload.`);
      $("gh-update-bar").style.display = "none";
    } else {
      setMsg(`Lỗi cập nhật: ${res?.error || "Thử lại sau"}`, true);
      btn.disabled = false;
      btn.textContent = "⬇️ Cập nhật";
    }
  });
});

$("btn-sync-now").addEventListener("click", () => {
  setMsg("🔄 Đang đồng bộ định dạng & kiểm tra bản cập nhật...");
  chrome.runtime.sendMessage({ type: "HYPERDM_SYNC_NOW" }, (res) => {
    if (res?.ok) {
      setMsg(
        res.reloaded
          ? "🔄 Phát hiện bản mới — đang tự động tải lại Extension!"
          : `✅ Đã đồng bộ HyperDM v${res.status?.app_version || ""} (Ext v${res.status?.extension_version || ""})`
      );
    } else {
      setMsg("Không kết nối được HyperDM để đồng bộ.", true);
    }
  });
});

// =========================================================================
// HYPERSHIELD ADBLOCKER POPUP CONTROLS
// =========================================================================
function renderCustomDomains(list) {
  const box = $("shield-custom-list");
  if (!box) return;
  if (!list || !list.length) {
    box.innerHTML = `<span style="font-size:10.5px;color:#64748b">Chưa thêm tên miền riêng (đã chặn sẵn 80+ mạng QC &amp; MXH).</span>`;
    return;
  }
  box.innerHTML = list
    .map((d) => `<span class="shield-chip">${escapeHtml(d)} <button data-rm-dom="${escapeHtml(d)}" title="Gỡ">×</button></span>`)
    .join("");
  box.querySelectorAll("[data-rm-dom]").forEach((btn) => {
    btn.addEventListener("click", () => {
      chrome.runtime.sendMessage(
        { type: "HYPERSHIELD_CUSTOM_DOMAIN", action: "remove", domain: btn.dataset.rmDom },
        (res) => {
          if (res?.ok) {
            renderCustomDomains(res.customDomains);
            setMsg(`Đã gỡ chặn ${btn.dataset.rmDom}.`);
          }
        }
      );
    });
  });
}

function loadShieldStats() {
  chrome.runtime.sendMessage({ type: "HYPERSHIELD_GET_STATS", url: currentTabUrl, tabId: currentTabId }, (res) => {
    if (!res?.ok) return;
    currentHost = res.host || "";
    $("opt-adblock").checked = !!res.adblockEnabled;
    $("opt-adblock-social").checked = !!res.adblockSocial;
    $("shield-tab-count").textContent = String(res.tabBlocked || 0);
    $("shield-total-count").textContent = String(res.totalBlocked || 0);
    const active = res.adblockEnabled && !res.isWhitelisted;
    $("shield-card").classList.toggle("paused", !active);
    $("shield-state-txt").textContent = !res.adblockEnabled ? "Đã tắt" : res.isWhitelisted ? "Tạm dừng trang này" : "Đang bảo vệ";
    const siteBtn = $("btn-shield-site");
    if (!currentHost || currentHost === "127.0.0.1" || currentHost === "localhost") {
      siteBtn.disabled = true;
      siteBtn.textContent = "Trang nội bộ";
    } else {
      siteBtn.disabled = false;
      siteBtn.textContent = res.isWhitelisted ? `▶ Bật lại (${currentHost})` : `⏸ Tạm dừng (${currentHost})`;
    }
    renderCustomDomains(res.customDomains || []);
  });
}

$("opt-adblock")?.addEventListener("change", (e) => {
  chrome.storage.sync.set({ adblockEnabled: e.target.checked }, () => {
    loadShieldStats();
  loadSafeGuardStats();
    setMsg(e.target.checked ? "🛡️ Đã bật chặn quảng cáo HyperShield!" : "Đã tạm tắt chặn quảng cáo HyperShield.");
  });
});

$("opt-adblock-social")?.addEventListener("change", (e) => {
  chrome.storage.sync.set({ adblockSocial: e.target.checked }, () => {
    loadShieldStats();
  loadSafeGuardStats();
    setMsg(e.target.checked ? "🛡️ Đã bật ẩn bài tài trợ & quảng cáo MXH!" : "Đã tắt ẩn bài tài trợ MXH.");
  });
});

$("btn-shield-site")?.addEventListener("click", () => {
  if (!currentHost) return;
  chrome.runtime.sendMessage({ type: "HYPERSHIELD_TOGGLE_SITE", host: currentHost }, (res) => {
    if (res?.ok) {
      loadShieldStats();
  loadSafeGuardStats();
      setMsg(res.isWhitelisted ? `⏸ Đã tạm dừng chặn QC trên ${currentHost}.` : `🛡️ Đã bật lại chặn QC trên ${currentHost}!`);
    }
  });
});

$("btn-shield-add-dom")?.addEventListener("click", () => {
  const inp = $("shield-custom-input");
  const dom = (inp.value || "").trim();
  if (!dom) return;
  chrome.runtime.sendMessage({ type: "HYPERSHIELD_CUSTOM_DOMAIN", action: "add", domain: dom }, (res) => {
    if (res?.ok) {
      inp.value = "";
      renderCustomDomains(res.customDomains);
      setMsg(`🛡️ Đã thêm ${dom} vào danh sách chặn quảng cáo!`);
    } else {
      setMsg(res?.error || "Tên miền không hợp lệ.", true);
    }
  });
});

function renderSafeGuardDoors(trusted, tempDoors) {
  const box = $("sg-doors-list");
  if (!box) return;
  const chips = [];
  (tempDoors || []).forEach((t) => {
    chips.push(`<span class="shield-chip" style="border-color:rgba(245,158,11,0.45);color:#fcd34d">🔓 ${escapeHtml(t.host)} (${t.minutesLeft}p) <button data-rev-door="${escapeHtml(t.host)}" title="Đóng cửa riêng">×</button></span>`);
  });
  (trusted || []).forEach((h) => {
    chips.push(`<span class="shield-chip" style="border-color:rgba(56,189,248,0.45)">⭐ ${escapeHtml(h)} <button data-rev-door="${escapeHtml(h)}" title="Gỡ tin cậy">×</button></span>`);
  });
  box.innerHTML = chips.length
    ? chips.join("")
    : `<span style="font-size:10.5px;color:#64748b">Chưa mở cửa riêng cho tên miền nào (bảo vệ tối đa).</span>`;
  box.querySelectorAll("[data-rev-door]").forEach((btn) => {
    btn.addEventListener("click", () => {
      chrome.runtime.sendMessage({ type: "SAFEGUARD_REVOKE_DOOR", host: btn.dataset.revDoor }, () => {
        loadSafeGuardStats();
        setMsg(`🔒 Đã đóng cửa riêng cho ${btn.dataset.revDoor}.`);
      });
    });
  });
}

function loadSafeGuardStats() {
  chrome.runtime.sendMessage({ type: "SAFEGUARD_GET_STATUS", url: currentTabUrl }, (res) => {
    if (!res?.ok) return;
    $("opt-safeguard").checked = !!res.safeguardEnabled;
    $("sg-threat-count").textContent = String(res.totalThreatsBlocked || 0);
    renderSafeGuardDoors(res.trustedHosts || [], res.tempDoors || []);

    const vEl = $("sg-page-verdict");
    const v = res.pageVerdict;
    if (!v || !v.host) {
      vEl.textContent = "🛡️ SafeGuard đang sẵn sàng bảo vệ";
      vEl.style.color = "#94a3b8";
      vEl.style.background = "rgba(148,163,184,0.1)";
      vEl.style.borderColor = "rgba(148,163,184,0.25)";
    } else if (v.level === "danger") {
      vEl.textContent = `⛔ NGUY HIỂM (${v.score}/100): ${v.reasons[0] || "Nguồn giả mạo/độc hại"}`;
      vEl.style.color = "#fca5a5";
      vEl.style.background = "rgba(239,68,68,0.16)";
      vEl.style.borderColor = "rgba(239,68,68,0.45)";
    } else if (v.level === "warn") {
      vEl.textContent = `⚠️ CẢNH BÁO (${v.score}/100): ${v.reasons[0] || "Nguồn lạ cần cẩn trọng"}`;
      vEl.style.color = "#fcd34d";
      vEl.style.background = "rgba(245,158,11,0.14)";
      vEl.style.borderColor = "rgba(245,158,11,0.4)";
    } else if (v.level === "official") {
      vEl.textContent = `⭐ Trang chính thống đã xác thực (${v.host})`;
      vEl.style.color = "#34d399";
      vEl.style.background = "rgba(16,185,129,0.12)";
      vEl.style.borderColor = "rgba(16,185,129,0.32)";
    } else {
      vEl.textContent = `✅ Chưa thấy dấu hiệu giả mạo (${v.host})`;
      vEl.style.color = "#34d399";
      vEl.style.background = "rgba(16,185,129,0.1)";
      vEl.style.borderColor = "rgba(16,185,129,0.28)";
    }
  });
}

$("opt-safeguard")?.addEventListener("change", (e) => {
  const on = e.target.checked;
  chrome.storage.sync.set({ safeguardEnabled: on, safeguardSocialLinks: on }, () => {
    loadSafeGuardStats();
    setMsg(on ? "🛡️ Đã bật chống trang giả mạo & chặn link xấu MXH!" : "Đã tắt SafeGuard chống giả mạo.");
  });
});

$("btn-sg-check")?.addEventListener("click", () => {
  const raw = ($("sg-check-input").value || "").trim();
  const out = $("sg-check-out");
  if (!raw) return;
  chrome.runtime.sendMessage({ type: "SAFEGUARD_INSPECT_URL", url: raw, fromSocial: true }, (res) => {
    if (!res?.ok || !res.verdict) return;
    const v = res.verdict;
    out.style.display = "block";
    if (v.level === "danger") {
      out.style.borderColor = "rgba(239,68,68,0.5)";
      out.style.color = "#fca5a5";
      out.innerHTML = `<strong>⛔ NGUY HIỂM (${v.score}/100) — Đích thật: ${escapeHtml(v.host)}</strong><br/>• ${v.reasons.map(escapeHtml).join("<br/>• ")}`;
    } else if (v.level === "warn") {
      out.style.borderColor = "rgba(245,158,11,0.45)";
      out.style.color = "#fcd34d";
      out.innerHTML = `<strong>⚠️ NGHI NGỜ (${v.score}/100) — ${escapeHtml(v.host)}</strong><br/>• ${v.reasons.map(escapeHtml).join("<br/>• ")}`;
    } else if (v.level === "official") {
      out.style.borderColor = "rgba(16,185,129,0.45)";
      out.style.color = "#34d399";
      out.innerHTML = `<strong>⭐ CHÍNH THỐNG AN TOÀN (${escapeHtml(v.host)})</strong>`;
    } else {
      out.style.borderColor = "rgba(16,185,129,0.35)";
      out.style.color = "#34d399";
      out.innerHTML = `<strong>✅ Không thấy dấu hiệu giả mạo (${escapeHtml(v.host || raw)})</strong>`;
    }
  });
});

function loadDeviceTranslateInfo() {
  chrome.runtime.sendMessage({ type: "HYPERTR_DEVICE_INFO" }, (res) => {
    const badge = $("tr-device-badge");
    if (!badge) return;
    if (res?.ok) {
      const asrTxt = res.asr_available ? "🎙️ Whisper AI nghe âm thanh sẵn sàng" : "🌐 Phụ đề trực tiếp";
      badge.textContent = `📱 Thiết bị: ${res.device_lang_name || res.device_lang} • ${asrTxt}`;
    } else {
      badge.textContent = `📱 Tự động theo ngôn ngữ thiết bị (${(navigator.language || "vi").toUpperCase()})`;
    }
  });
  if (currentTabId) {
    chrome.runtime.sendMessage({ type: "HYPERTR_TAB_ASR_STATUS", tabId: currentTabId }, (st) => {
      const btn = $("btn-tr-video");
      if (!btn) return;
      if (st?.ok && st.active) {
        btn.textContent = "⏹ Dừng nghe Video";
        btn.style.background = "linear-gradient(135deg,#ef4444,#dc2626)";
      } else {
        btn.textContent = "🎙️ Nghe & Lồng tiếng";
        btn.style.background = "";
      }
    });
  }
}

$("opt-tr-lang")?.addEventListener("change", (e) => {
  const val = e.target.value;
  chrome.storage.sync.set({ trMyLang: val }, () => {
    setMsg(val === "device" ? "📱 Đã bật tự chuyển ngôn ngữ phù hợp với thiết bị đang dùng!" : `🌐 Đã chọn ngôn ngữ dịch: ${val.toUpperCase()}`);
    loadDeviceTranslateInfo();
  });
});
$("opt-tr-gender")?.addEventListener("change", (e) => {
  chrome.storage.sync.set({ trVoiceGender: e.target.value }, () => setMsg("🔊 Đã đổi giọng đọc AI!"));
});
$("opt-tr-autopage")?.addEventListener("change", (e) => {
  chrome.storage.sync.set({ trAutoPage: e.target.checked }, () =>
    setMsg(e.target.checked ? "🌍 Đã bật tự động phát hiện & dịch web/báo nước ngoài!" : "Đã tắt tự động dịch trang web.")
  );
});
$("opt-tr-autovideo")?.addEventListener("change", (e) => {
  chrome.storage.sync.set({ trAutoVideo: e.target.checked }, () =>
    setMsg(e.target.checked ? "🎬 Đã bật tự nhận diện âm thanh & lồng tiếng khi xem Video!" : "Đã tắt tự động lồng tiếng Video.")
  );
});
$("opt-tr-mode")?.addEventListener("change", (e) => {
  chrome.storage.sync.set({ trDisplayMode: e.target.value }, () =>
    setMsg(`👁️ Đã đổi kiểu hiển thị bản dịch: ${e.target.options[e.target.selectedIndex]?.text || e.target.value}`)
  );
});
$("opt-tr-chat")?.addEventListener("change", (e) => {
  chrome.storage.sync.set({ trAutoChat: e.target.checked }, () => setMsg(e.target.checked ? "💬 Đã bật tự dịch 2 chiều khi Chat!" : "Đã tắt tự dịch Chat."));
});
$("btn-tr-page")?.addEventListener("click", () => {
  if (!currentTabId) return;
  chrome.tabs.sendMessage(currentTabId, { type: "HYPERTR_TOGGLE_PAGE" }, (res) => {
    if (chrome.runtime.lastError || !res?.ok) setMsg("Hãy tải lại trang (F5) rồi thử lại.", true);
    else setMsg(res.translated ? "🌐 Đã bật dịch tự động trang hiện tại (cuộn đâu dịch đó)!" : "Đã trả về ngôn ngữ gốc.");
  });
});
$("btn-tr-read-article")?.addEventListener("click", () => {
  if (!currentTabId) return;
  chrome.tabs.sendMessage(currentTabId, { type: "HYPERTR_READ_ARTICLE" }, (res) => {
    if (chrome.runtime.lastError || !res?.ok) setMsg("Hãy tải lại trang (F5) rồi thử lại.", true);
    else setMsg(res.reading ? "🔊 Đang đọc thành tiếng từng đoạn bài báo đã dịch!" : "⏹ Đã dừng đọc bài báo.");
  });
});
$("btn-tr-video")?.addEventListener("click", () => {
  if (!currentTabId) return;
  setMsg("🎙️ Đang kết nối bộ nhận diện âm thanh Video trực tiếp...");
  chrome.runtime.sendMessage({ type: "HYPERTR_TOGGLE_TAB_ASR", tabId: currentTabId }, (res) => {
    if (res?.ok) {
      loadDeviceTranslateInfo();
      setMsg(
        res.active
          ? `🎙️ Đang nghe âm thanh Video trực tiếp → hiện phụ đề & lồng tiếng (${(res.targetLang || "VI").toUpperCase()})!`
          : "⏹ Đã tắt nhận diện âm thanh Video."
      );
      return;
    }
    // Fallback to in-page timed captions / Whisper URL ASR
    chrome.tabs.sendMessage(currentTabId, { type: "HYPERTR_TOGGLE_VIDEO_DUB" }, (r2) => {
      if (chrome.runtime.lastError || !r2?.ok) setMsg(res?.error || "Hãy mở trang có video rồi thử lại.", true);
      else setMsg(r2.active ? "🔊 Đã bật nhận diện âm thanh & lồng tiếng Video!" : "Đã tắt đọc lồng tiếng video.");
    });
  });
});

loadSettings();
checkHealth();
scanActiveTab();

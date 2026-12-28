(() => {
  const $ = (id) => document.getElementById(id);

  const tkState = {
    activeTab: "remove-ai",
    aiResults: [],
    cmpOriginals: [],
    cmpResults: [],
    qrType: "url",
    qrLogoDataUrl: "",
    qrLast: null,
    qrTimer: null,
    banks: [],
  };

  function tkToast(msg, type = "info") {
    const container = $("toasts");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4000);
  }

  function fmtBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    const u = ["B", "KB", "MB", "GB"];
    let i = 0, v = bytes;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${u[i]}`;
  }

  function esc(s) {
    return String(s || "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  function readFileAsDataUrl(file) {
    return new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve(String(r.result || ""));
      r.onerror = reject;
      r.readAsDataURL(file);
    });
  }

  function triggerBrowserDownload(dataUrl, filename) {
    const a = document.createElement("a");
    a.href = dataUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  async function downloadBatchZip(items, zipName) {
    try {
      const res = await fetch("/api/toolkit/zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items, zip_name: zipName }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      triggerBrowserDownload(url, zipName);
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      tkToast(`📦 Đã tải gói ZIP (${items.length} tệp)!`, "success");
    } catch (e) {
      tkToast(`Lỗi tạo ZIP: ${e.message}`, "error");
    }
  }

  async function saveItemsToHyperDM(items) {
    try {
      const res = await fetch("/api/toolkit/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      tkToast(`💾 Đã lưu ${data.count} tệp vào ${data.save_dir}`, "success");
    } catch (e) {
      tkToast(`Lỗi lưu tệp: ${e.message}`, "error");
    }
  }

  // --- MODAL & TAB NAVIGATION ---
  function switchTab(tab) {
    tkState.activeTab = tab;
    document.querySelectorAll("#tk-tabs .tk-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tkTab === tab);
    });
    ["remove-ai", "qr", "compress"].forEach((t) => {
      const pane = $(`tk-pane-${t}`);
      if (pane) pane.classList.toggle("hidden", t !== tab);
    });
    if (tab === "qr" && !tkState.qrLast) {
      scheduleQrGenerate(50);
    }
  }

  async function loadToolkitInfo() {
    if (tkState.banks.length) return;
    try {
      const r = await fetch("/api/toolkit/info");
      if (r.ok) {
        const d = await r.json();
        tkState.banks = d.vietqr_banks || [];
      }
    } catch {}
  }

  async function openToolkit(tab = "remove-ai") {
    await loadToolkitInfo();
    $("modal-toolkit").classList.remove("hidden");
    switchTab(tab);
  }

  $("btn-open-toolkit")?.addEventListener("click", () => openToolkit("remove-ai"));
  document.querySelectorAll(".toolkit-nav-item").forEach((btn) => {
    btn.addEventListener("click", () => openToolkit(btn.dataset.toolkitTab || "remove-ai"));
  });
  document.querySelectorAll("#tk-tabs .tk-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tkTab));
  });

  // Global Ctrl+V clipboard image paste when Toolkit modal is open
  document.addEventListener("paste", async (e) => {
    const modal = $("modal-toolkit");
    if (!modal || modal.classList.contains("hidden")) return;
    if (tkState.activeTab === "qr") return;
    const files = [];
    for (const item of e.clipboardData?.items || []) {
      if (item.type?.startsWith("image/")) {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
    if (!files.length) return;
    e.preventDefault();
    if (tkState.activeTab === "remove-ai") {
      await handleRemoveAiFiles(files);
    } else if (tkState.activeTab === "compress") {
      await handleCompressFiles(files);
    }
  });

  function wireDropzone(zoneId, inputId, handler) {
    const zone = $(zoneId);
    const input = $(inputId);
    if (!zone || !input) return;
    zone.addEventListener("click", () => input.click());
    input.addEventListener("change", () => {
      if (input.files?.length) {
        handler(Array.from(input.files));
        input.value = "";
      }
    });
    zone.addEventListener("dragover", (e) => {
      e.preventDefault();
      zone.classList.add("dragover");
    });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("dragover");
      const files = Array.from(e.dataTransfer?.files || []).filter((f) => f.type.startsWith("image/"));
      if (files.length) handler(files);
    });
  }

  // =========================================================================
  // TAB 1: REMOVE AI LABELS FROM IMAGES
  // =========================================================================
  $("tk-ai-compress")?.addEventListener("change", (e) => {
    $("tk-ai-compress-opts").classList.toggle("hidden", !e.target.checked);
  });
  $("tk-ai-inpaint")?.addEventListener("change", (e) => {
    $("tk-ai-inpaint-opts").classList.toggle("hidden", !e.target.checked);
  });
  $("tk-ai-q")?.addEventListener("input", (e) => {
    $("tk-ai-q-val").textContent = e.target.value;
  });
  $("tk-ai-corner-pct")?.addEventListener("input", (e) => {
    $("tk-ai-corner-val").textContent = `${e.target.value}%`;
  });

  async function handleRemoveAiFiles(files) {
    if (!files.length) return;
    tkToast(`🛡️ Đang quét & xóa nhãn AI cho ${files.length} ảnh...`);
    const items = [];
    for (const f of files) {
      const dataUrl = await readFileAsDataUrl(f);
      items.push({ filename: f.name || "pasted_image.png", data_url: dataUrl });
    }
    try {
      const res = await fetch("/api/toolkit/remove-ai", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items,
          compress_also: $("tk-ai-compress").checked,
          output_format: $("tk-ai-fmt").value,
          quality: Number($("tk-ai-q").value) || 82,
          max_edge: Number($("tk-ai-maxedge").value) || 0,
          erase_corner_logo: $("tk-ai-inpaint").checked,
          corner_pos: $("tk-ai-corner").value,
          corner_size_pct: Number($("tk-ai-corner-pct").value) || 8,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      tkState.aiResults.push(...(data.results || []));
      renderAiResults();
      tkToast(`✅ Đã làm sạch ${data.count} ảnh thành công!`, "success");
    } catch (e) {
      tkToast(`Lỗi xóa nhãn AI: ${e.message}`, "error");
    }
  }

  function renderAiResults() {
    const list = $("tk-ai-results");
    const bar = $("tk-ai-batch-bar");
    if (!tkState.aiResults.length) {
      bar.classList.add("hidden");
      list.innerHTML = "";
      return;
    }
    bar.classList.remove("hidden");
    const totalRemoved = tkState.aiResults.reduce((s, r) => s + (r.meta_removed || 0), 0);
    $("tk-ai-summary").textContent = `Đã làm sạch ${tkState.aiResults.length} ảnh • Gỡ bỏ ${totalRemoved} nhãn AI & metadata`;

    list.innerHTML = tkState.aiResults
      .map((r, idx) => {
        const tags = (r.findings || []).length
          ? r.findings
              .map((f) => `<span class="tk-tag ${f.category === "ai" ? "ai" : ""}" title="${esc(f.detail)}">✕ ${esc(f.tag)}</span>`)
              .join("")
          : `<span class="tk-tag">Không có nhãn AI ẩn (đã kiểm tra sạch)</span>`;
        const saveText = r.saved_bytes > 0 ? `(-${r.saved_pct}%)` : "";
        return `
          <div class="tk-item-card">
            <img class="tk-thumb" src="${r.data_url}" alt="" />
            <div class="tk-item-info">
              <div class="tk-item-name" title="${esc(r.filename)}">${esc(r.filename)}</div>
              <div class="tk-item-stats">
                <span>${r.width}×${r.height}</span>
                <span>•</span>
                <span>${fmtBytes(r.original_size)} → <strong>${fmtBytes(r.output_size)}</strong> ${saveText}</span>
                <span>•</span>
                <span>${esc(r.mode_note)}</span>
              </div>
              <div class="tk-tags">
                ${tags}
                <span class="tk-tag clean">✅ Còn lại ${r.remaining_meta} metadata</span>
              </div>
            </div>
            <div class="tk-item-actions">
              <button class="btn" data-ai-save="${idx}" title="Lưu vào thư mục HyperDM">💾</button>
              <button class="btn btn-primary" data-ai-dl="${idx}">⬇️ Tải về</button>
            </div>
          </div>`;
      })
      .join("");

    list.querySelectorAll("[data-ai-dl]").forEach((b) => {
      b.addEventListener("click", () => {
        const r = tkState.aiResults[Number(b.dataset.aiDl)];
        if (r) triggerBrowserDownload(r.data_url, r.filename);
      });
    });
    list.querySelectorAll("[data-ai-save]").forEach((b) => {
      b.addEventListener("click", () => {
        const r = tkState.aiResults[Number(b.dataset.aiSave)];
        if (r) saveItemsToHyperDM([{ filename: r.filename, data_url: r.data_url }]);
      });
    });
  }

  $("tk-ai-clear")?.addEventListener("click", () => { tkState.aiResults = []; renderAiResults(); });
  $("tk-ai-zip-all")?.addEventListener("click", () => {
    downloadBatchZip(tkState.aiResults.map((r) => ({ filename: r.filename, data_url: r.data_url })), "HyperDM-Clean-AI.zip");
  });
  $("tk-ai-save-all")?.addEventListener("click", () => {
    saveItemsToHyperDM(tkState.aiResults.map((r) => ({ filename: r.filename, data_url: r.data_url })));
  });
  wireDropzone("tk-ai-dropzone", "tk-ai-file-input", handleRemoveAiFiles);

  // =========================================================================
  // TAB 2: UNIVERSAL QR CODE STUDIO (10 TYPES + LIVE PREVIEW)
  // =========================================================================
  function renderQrFields() {
    const box = $("tk-qr-fields");
    const t = tkState.qrType;
    let html = "";
    if (t === "url") {
      html = `<label class="field"><span>Đường link (URL)</span><input type="text" data-qrf="url" value="https://github.com/longcode2007/HyperDM" placeholder="https://example.com" /></label>`;
    } else if (t === "text") {
      html = `<label class="field"><span>Nội dung văn bản</span><textarea rows="4" data-qrf="text" placeholder="Nhập bất kỳ nội dung văn bản nào..."></textarea></label>`;
    } else if (t === "wifi") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Tên Wi-Fi (SSID)</span><input type="text" data-qrf="ssid" placeholder="Ten_WiFi_Nha_Ban" /></label>
          <label class="field"><span>Mật khẩu Wi-Fi</span><input type="text" data-qrf="password" placeholder="Nhập mật khẩu" /></label>
        </div>
        <div class="grid-2">
          <label class="field"><span>Bảo mật</span>
            <select data-qrf="encryption">
              <option value="WPA" selected>WPA / WPA2 / WPA3</option>
              <option value="WEP">WEP</option>
              <option value="NOPASS">Không mật khẩu</option>
            </select>
          </label>
          <label class="checkbox-field" style="align-self:end;padding-bottom:6px">
            <input type="checkbox" data-qrf="hidden" /><span>Mạng ẩn (Hidden SSID)</span>
          </label>
        </div>`;
    } else if (t === "vcard") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Họ và tên *</span><input type="text" data-qrf="full_name" placeholder="Nguyễn Văn A" /></label>
          <label class="field"><span>Số điện thoại</span><input type="text" data-qrf="phone" placeholder="0901234567" /></label>
        </div>
        <div class="grid-2">
          <label class="field"><span>Email</span><input type="email" data-qrf="email" placeholder="ten@company.com" /></label>
          <label class="field"><span>Website</span><input type="text" data-qrf="website" placeholder="https://..." /></label>
        </div>
        <div class="grid-2">
          <label class="field"><span>Công ty / Tổ chức</span><input type="text" data-qrf="org" placeholder="Tên công ty" /></label>
          <label class="field"><span>Chức danh</span><input type="text" data-qrf="title" placeholder="Chức vụ" /></label>
        </div>
        <label class="field"><span>Địa chỉ</span><input type="text" data-qrf="address" placeholder="Số nhà, Quận/Huyện, Tỉnh/Thành" /></label>`;
    } else if (t === "email") {
      html = `
        <label class="field"><span>Gửi tới (Email) *</span><input type="email" data-qrf="to" placeholder="nguoinhan@example.com" /></label>
        <label class="field"><span>Tiêu đề</span><input type="text" data-qrf="subject" placeholder="Tiêu đề thư" /></label>
        <label class="field"><span>Nội dung</span><textarea rows="3" data-qrf="body" placeholder="Nội dung email..."></textarea></label>`;
    } else if (t === "phone") {
      html = `<label class="field"><span>Số điện thoại</span><input type="tel" data-qrf="phone" placeholder="+84901234567" /></label>`;
    } else if (t === "sms") {
      html = `
        <label class="field"><span>Số điện thoại nhận SMS *</span><input type="tel" data-qrf="phone" placeholder="0901234567" /></label>
        <label class="field"><span>Nội dung tin nhắn</span><textarea rows="3" data-qrf="message" placeholder="Nội dung tin nhắn điền sẵn..."></textarea></label>`;
    } else if (t === "vietqr") {
      const opts = (tkState.banks.length ? tkState.banks : [
        { code: "VCB", bin: "970436", name: "Vietcombank" },
        { code: "TCB", bin: "970407", name: "Techcombank" },
        { code: "MB", bin: "970422", name: "MB Bank" },
        { code: "BIDV", bin: "970418", name: "BIDV" },
        { code: "ACB", bin: "970416", name: "ACB" },
      ]).map((b) => `<option value="${b.bin}">${esc(b.name)} (${b.code})</option>`).join("");
      html = `
        <div class="grid-2">
          <label class="field"><span>Ngân hàng (NAPAS 247)</span><select data-qrf="bank_bin">${opts}</select></label>
          <label class="field"><span>Số tài khoản *</span><input type="text" data-qrf="account_no" placeholder="VD: 1012345678" /></label>
        </div>
        <div class="grid-2">
          <label class="field"><span>Số tiền VND (tùy chọn)</span><input type="number" data-qrf="amount" placeholder="VD: 150000" /></label>
          <label class="field"><span>Nội dung chuyển khoản</span><input type="text" data-qrf="memo" placeholder="Thanh toan don hang" /></label>
        </div>`;
    } else if (t === "geo") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Vĩ độ (Latitude)</span><input type="text" data-qrf="lat" value="21.0285" placeholder="21.0285" /></label>
          <label class="field"><span>Kinh độ (Longitude)</span><input type="text" data-qrf="lng" value="105.8542" placeholder="105.8542" /></label>
        </div>`;
    } else if (t === "event") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Tên sự kiện *</span><input type="text" data-qrf="summary" placeholder="Họp triển khai dự án" /></label>
          <label class="field"><span>Địa điểm</span><input type="text" data-qrf="location" placeholder="Phòng họp A / Google Meet" /></label>
        </div>
        <div class="grid-2">
          <label class="field"><span>Bắt đầu</span><input type="datetime-local" data-qrf="start" /></label>
          <label class="field"><span>Kết thúc</span><input type="datetime-local" data-qrf="end" /></label>
        </div>
        <label class="field"><span>Mô tả</span><textarea rows="2" data-qrf="description" placeholder="Ghi chú sự kiện..."></textarea></label>`;
    }

    box.innerHTML = html;
    box.querySelectorAll("[data-qrf]").forEach((inp) => {
      inp.addEventListener("input", () => scheduleQrGenerate(220));
      inp.addEventListener("change", () => scheduleQrGenerate(80));
    });
    scheduleQrGenerate(80);
  }

  function collectQrFields() {
    const out = {};
    document.querySelectorAll("#tk-qr-fields [data-qrf]").forEach((el) => {
      out[el.dataset.qrf] = el.type === "checkbox" ? el.checked : el.value;
    });
    return out;
  }

  function scheduleQrGenerate(delay = 200) {
    clearTimeout(tkState.qrTimer);
    tkState.qrTimer = setTimeout(runQrGenerate, delay);
  }

  async function runQrGenerate() {
    const fields = collectQrFields();
    const img = $("tk-qr-preview-img");
    const ph = $("tk-qr-placeholder");
    const meta = $("tk-qr-meta");
    const pbox = $("tk-qr-payload-box");
    const btns = ["tk-qr-dl-png", "tk-qr-dl-svg", "tk-qr-copy", "tk-qr-save"].map($);

    try {
      const res = await fetch("/api/toolkit/qr/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          qr_type: tkState.qrType,
          fields,
          fg_color: $("tk-qr-fg").value,
          bg_color: $("tk-qr-bg").value,
          transparent_bg: $("tk-qr-transparent").checked,
          dot_style: $("tk-qr-dot").value,
          ecc: $("tk-qr-ecc").value,
          margin: Number($("tk-qr-margin").value),
          size: Number($("tk-qr-size").value),
          logo_data_url: tkState.qrLogoDataUrl || null,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        tkState.qrLast = null;
        img.style.display = "none";
        ph.style.display = "block";
        ph.textContent = data.detail || "Nhập đầy đủ thông tin để tạo mã QR...";
        meta.textContent = "";
        pbox.classList.add("hidden");
        btns.forEach((b) => (b.disabled = true));
        return;
      }
      tkState.qrLast = data;
      img.src = data.png_data_url;
      img.style.display = "block";
      ph.style.display = "none";
      meta.textContent = `${data.size}×${data.size} px • ECC ${data.ecc_used} • Ma trận ${data.modules}×${data.modules} • PNG ${fmtBytes(data.png_size)}`;
      pbox.textContent = data.payload;
      pbox.classList.remove("hidden");
      btns.forEach((b) => (b.disabled = false));
    } catch {
      // ignore transient typing errors
    }
  }

  document.querySelectorAll("#tk-qr-types .tk-pill").forEach((b) => {
    b.addEventListener("click", () => {
      tkState.qrType = b.dataset.qrType;
      document.querySelectorAll("#tk-qr-types .tk-pill").forEach((x) => x.classList.toggle("active", x === b));
      renderQrFields();
    });
  });

  // Sync color pickers with hex text inputs
  $("tk-qr-fg")?.addEventListener("input", (e) => { $("tk-qr-fg-hex").value = e.target.value; scheduleQrGenerate(150); });
  $("tk-qr-fg-hex")?.addEventListener("input", (e) => { if (/^#[0-9a-f]{6}$/i.test(e.target.value)) { $("tk-qr-fg").value = e.target.value; scheduleQrGenerate(150); } });
  $("tk-qr-bg")?.addEventListener("input", (e) => { $("tk-qr-bg-hex").value = e.target.value; scheduleQrGenerate(150); });
  $("tk-qr-bg-hex")?.addEventListener("input", (e) => { if (/^#[0-9a-f]{6}$/i.test(e.target.value)) { $("tk-qr-bg").value = e.target.value; scheduleQrGenerate(150); } });
  ["tk-qr-dot", "tk-qr-ecc", "tk-qr-margin", "tk-qr-size", "tk-qr-transparent"].forEach((id) => {
    $(id)?.addEventListener("change", () => scheduleQrGenerate(80));
  });

  $("tk-qr-logo-btn")?.addEventListener("click", () => $("tk-qr-logo-input").click());
  $("tk-qr-logo-input")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    tkState.qrLogoDataUrl = await readFileAsDataUrl(f);
    $("tk-qr-logo-clear").classList.remove("hidden");
    $("tk-qr-ecc").value = "H";
    scheduleQrGenerate(50);
  });
  $("tk-qr-logo-clear")?.addEventListener("click", () => {
    tkState.qrLogoDataUrl = "";
    $("tk-qr-logo-input").value = "";
    $("tk-qr-logo-clear").classList.add("hidden");
    scheduleQrGenerate(50);
  });

  $("tk-qr-dl-png")?.addEventListener("click", () => {
    if (!tkState.qrLast) return;
    triggerBrowserDownload(tkState.qrLast.png_data_url, `HyperDM-QR-${tkState.qrType}.png`);
  });
  $("tk-qr-dl-svg")?.addEventListener("click", () => {
    if (!tkState.qrLast) return;
    triggerBrowserDownload(tkState.qrLast.svg_data_url, `HyperDM-QR-${tkState.qrType}.svg`);
  });
  $("tk-qr-copy")?.addEventListener("click", async () => {
    if (!tkState.qrLast) return;
    try {
      const blob = await (await fetch(tkState.qrLast.png_data_url)).blob();
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      tkToast("📋 Đã sao chép ảnh mã QR vào Clipboard!", "success");
    } catch {
      tkToast("Trình duyệt chặn sao chép trực tiếp — hãy dùng nút Tải PNG hoặc Lưu vào HyperDM.", "error");
    }
  });
  $("tk-qr-save")?.addEventListener("click", () => {
    if (!tkState.qrLast) return;
    saveItemsToHyperDM([{ filename: `HyperDM-QR-${tkState.qrType}.png`, data_url: tkState.qrLast.png_data_url }]);
  });

  // =========================================================================
  // TAB 3: SMART IMAGE COMPRESSOR
  // =========================================================================
  const CMP_PRESETS = {
    website: { fmt: "webp", q: 80, maxedge: "2000", maxkb: "" },
    social: { fmt: "jpg", q: 85, maxedge: "1920", maxkb: "1000" },
    email: { fmt: "jpg", q: 80, maxedge: "1280", maxkb: "300" },
  };

  document.querySelectorAll("#tk-cmp-presets .tk-pill").forEach((b) => {
    b.addEventListener("click", () => {
      document.querySelectorAll("#tk-cmp-presets .tk-pill").forEach((x) => x.classList.toggle("active", x === b));
      const p = CMP_PRESETS[b.dataset.cmpPreset];
      if (p) {
        $("tk-cmp-fmt").value = p.fmt;
        $("tk-cmp-q").value = p.q;
        $("tk-cmp-q-val").textContent = String(p.q);
        $("tk-cmp-maxedge").value = p.maxedge;
        $("tk-cmp-maxkb").value = p.maxkb;
      }
    });
  });

  function markCustomPreset() {
    document.querySelectorAll("#tk-cmp-presets .tk-pill").forEach((x) => {
      x.classList.toggle("active", x.dataset.cmpPreset === "custom");
    });
  }
  $("tk-cmp-q")?.addEventListener("input", (e) => { $("tk-cmp-q-val").textContent = e.target.value; markCustomPreset(); });
  ["tk-cmp-fmt", "tk-cmp-maxedge", "tk-cmp-maxkb"].forEach((id) => $(id)?.addEventListener("change", markCustomPreset));

  async function runCompressBatch(rawItems, replace = false) {
    if (!rawItems.length) return;
    tkToast(`🗜️ Đang nén ${rawItems.length} ảnh...`);
    try {
      const res = await fetch("/api/toolkit/compress", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: rawItems,
          output_format: $("tk-cmp-fmt").value,
          quality: Number($("tk-cmp-q").value) || 80,
          max_edge: Number($("tk-cmp-maxedge").value) || 0,
          max_kb: $("tk-cmp-maxkb").value ? Number($("tk-cmp-maxkb").value) : null,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (replace) tkState.cmpResults = data.results || [];
      else tkState.cmpResults.push(...(data.results || []));
      renderCompressResults();
      tkToast(`✅ Đã nén xong ${data.count} ảnh!`, "success");
    } catch (e) {
      tkToast(`Lỗi nén ảnh: ${e.message}`, "error");
    }
  }

  async function handleCompressFiles(files) {
    const newItems = [];
    for (const f of files) {
      const dataUrl = await readFileAsDataUrl(f);
      newItems.push({ filename: f.name || "pasted_image.png", data_url: dataUrl });
    }
    tkState.cmpOriginals.push(...newItems);
    await runCompressBatch(newItems, false);
  }

  function renderCompressResults() {
    const list = $("tk-cmp-results");
    const bar = $("tk-cmp-batch-bar");
    if (!tkState.cmpResults.length) {
      bar.classList.add("hidden");
      list.innerHTML = "";
      return;
    }
    bar.classList.remove("hidden");
    const origSum = tkState.cmpResults.reduce((s, r) => s + r.original_size, 0);
    const outSum = tkState.cmpResults.reduce((s, r) => s + r.output_size, 0);
    const pct = origSum > 0 ? Math.round(((origSum - outSum) / origSum) * 1000) / 10 : 0;
    $("tk-cmp-summary").textContent = `${tkState.cmpResults.length} ảnh • ${fmtBytes(origSum)} → ${fmtBytes(outSum)} (${pct >= 0 ? `giảm ${pct}%` : `tăng ${Math.abs(pct)}%`})`;

    list.innerHTML = tkState.cmpResults
      .map((r, idx) => {
        const badge = r.not_smaller
          ? `<span class="tk-tag warn">⚠️ Không nhẹ hơn bản gốc (hãy giảm chất lượng hoặc đổi sang WebP)</span>`
          : `<span class="tk-tag clean">📉 Giảm ${r.saved_pct}% (-${fmtBytes(r.saved_bytes)})</span>`;
        return `
          <div class="tk-item-card">
            <img class="tk-thumb" src="${r.data_url}" alt="" />
            <div class="tk-item-info">
              <div class="tk-item-name" title="${esc(r.filename)}">${esc(r.filename)}</div>
              <div class="tk-item-stats">
                <span>${r.orig_width}×${r.orig_height} → <strong>${r.width}×${r.height}</strong></span>
                <span>•</span>
                <span>${fmtBytes(r.original_size)} → <strong>${fmtBytes(r.output_size)}</strong></span>
                <span>•</span>
                <span>${r.format.toUpperCase()} Q${r.quality_used}</span>
              </div>
              <div class="tk-tags">${badge}</div>
            </div>
            <div class="tk-item-actions">
              <button class="btn" data-cmp-save="${idx}" title="Lưu vào thư mục HyperDM">💾</button>
              <button class="btn btn-primary" data-cmp-dl="${idx}">⬇️ Tải về</button>
            </div>
          </div>`;
      })
      .join("");

    list.querySelectorAll("[data-cmp-dl]").forEach((b) => {
      b.addEventListener("click", () => {
        const r = tkState.cmpResults[Number(b.dataset.cmpDl)];
        if (r) triggerBrowserDownload(r.data_url, r.filename);
      });
    });
    list.querySelectorAll("[data-cmp-save]").forEach((b) => {
      b.addEventListener("click", () => {
        const r = tkState.cmpResults[Number(b.dataset.cmpSave)];
        if (r) saveItemsToHyperDM([{ filename: r.filename, data_url: r.data_url }]);
      });
    });
  }

  $("tk-cmp-recompress")?.addEventListener("click", () => runCompressBatch(tkState.cmpOriginals, true));
  $("tk-cmp-clear")?.addEventListener("click", () => { tkState.cmpOriginals = []; tkState.cmpResults = []; renderCompressResults(); });
  $("tk-cmp-zip-all")?.addEventListener("click", () => {
    downloadBatchZip(tkState.cmpResults.map((r) => ({ filename: r.filename, data_url: r.data_url })), "HyperDM-Compressed.zip");
  });
  $("tk-cmp-save-all")?.addEventListener("click", () => {
    saveItemsToHyperDM(tkState.cmpResults.map((r) => ({ filename: r.filename, data_url: r.data_url })));
  });
  wireDropzone("tk-cmp-dropzone", "tk-cmp-file-input", handleCompressFiles);

  // Initialize default QR fields
  renderQrFields();
})();

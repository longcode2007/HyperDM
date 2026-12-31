(() => {
  const $ = (id) => document.getElementById(id);

  const QR_HIST_KEY = "hyperdm_qr_history_v1";

  const tk = {
    open: false,
    activeTab: "remove-ai",
    qrSubMode: "create",
    // Remove AI Studio state
    aiItems: [], // { origName, origUrl, result, maskUrl }
    aiSelectedIdx: -1,
    aiStageMode: "compare", // "compare" | "brush"
    brushStrokes: [], // array of { size, points: [[x,y],...] } in canvas pixel coords
    brushDrawing: false,
    // QR Studio state
    qrType: "url",
    qrLogoDataUrl: "",
    qrLast: null,
    qrTimer: null,
    qrDecodedLast: null,
    banks: [],
    // Compress Studio state
    cmpItems: [], // { origName, origUrl, result }
    cmpSelectedIdx: -1,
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

  let lastSavedFilePath = "";

  function showSavedPathBanner(filepath) {
    lastSavedFilePath = filepath || "";
    const bar = $("tk-saved-banner");
    const txt = $("tk-saved-path");
    if (!bar || !txt || !filepath) return;
    txt.textContent = filepath;
    txt.title = filepath;
    bar.classList.remove("hidden");
    bar.style.display = "flex";
  }

  $("tk-saved-open")?.addEventListener("click", () => {
    if (!lastSavedFilePath) return;
    fetch("/api/toolkit/open-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filepath: lastSavedFilePath }),
    }).catch(() => {});
  });
  $("tk-saved-copy")?.addEventListener("click", async () => {
    if (!lastSavedFilePath) return;
    try {
      await navigator.clipboard.writeText(lastSavedFilePath);
      tkToast("📋 Đã sao chép đường dẫn tệp!", "success");
    } catch {}
  });
  $("tk-saved-close")?.addEventListener("click", () => {
    const bar = $("tk-saved-banner");
    if (bar) { bar.style.display = "none"; bar.classList.add("hidden"); }
  });

  async function triggerDownload(dataUrl, filename) {
    // Always save directly to HyperDM disk folder & highlight in Explorer so user NEVER loses track of saved files!
    if (typeof dataUrl === "string" && dataUrl.startsWith("data:")) {
      try {
        const res = await fetch("/api/toolkit/save", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: [{ filename, data_url: dataUrl }] }),
        });
        const data = await res.json();
        if (res.ok && data.paths?.[0]) {
          const savedPath = data.paths[0];
          showSavedPathBanner(savedPath);
          tkToast(`✅ Đã lưu tại: ${savedPath}`, "success");
          fetch("/api/toolkit/open-folder", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ filepath: savedPath }),
          }).catch(() => {});
          return;
        }
      } catch {}
    }
    const a = document.createElement("a");
    a.href = dataUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  async function downloadBatchZip(items, zipName) {
    try {
      const res = await fetch("/api/toolkit/save-zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items, zip_name: zipName }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      showSavedPathBanner(data.filepath);
      tkToast(`📦 Đã lưu gói ZIP (${items.length} tệp) tại: ${data.filepath}`, "success");
      fetch("/api/toolkit/open-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filepath: data.filepath }),
      }).catch(() => {});
    } catch (e) {
      tkToast(`Lỗi tạo ZIP: ${e.message}`, "error");
    }
  }

  async function saveItemsToHyperDM(items, openAfter = false) {
    try {
      const res = await fetch("/api/toolkit/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (data.paths?.[0]) showSavedPathBanner(data.paths[0]);
      tkToast(`💾 Đã lưu ${data.count} tệp tại: ${data.paths?.[0] || data.save_dir}`, "success");
      if (openAfter && data.paths?.[0]) {
        fetch("/api/toolkit/open-folder", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filepath: data.paths[0] }),
        }).catch(() => {});
      }
    } catch (e) {
      tkToast(`Lỗi lưu tệp: ${e.message}`, "error");
    }
  }

  // =========================================================================
  // FULL-WINDOW WORKSPACE NAVIGATION (SEAMLESS SWITCH WITH DOWNLOADS VIEW)
  // =========================================================================
  function showDownloadsView() {
    tk.open = false;
    document.querySelector(".app-shell")?.classList.remove("toolkit-mode");
    $("toolkit-workspace")?.classList.add("hidden");
    $("downloads-content-area")?.classList.remove("hidden");
    document.querySelectorAll(".toolkit-nav-item").forEach((b) => b.classList.remove("active"));
  }

  async function loadToolkitInfo() {
    try {
      const r = await fetch("/api/toolkit/info");
      if (r.ok) {
        const d = await r.json();
        tk.banks = d.vietqr_banks || [];
        return d;
      }
    } catch {}
    return null;
  }

  async function openToolkitWorkspace(tab = "remove-ai") {
    tk.open = true;
    document.querySelector(".app-shell")?.classList.add("toolkit-mode");
    $("downloads-content-area")?.classList.add("hidden");
    $("toolkit-workspace")?.classList.remove("hidden");
    document.querySelectorAll(".nav-item[data-filter]").forEach((b) => b.classList.remove("active"));
    await loadToolkitInfo();
    switchTab(tab);
  }

  function switchTab(tab) {
    tk.activeTab = tab;
    document.querySelectorAll("#tk-tabs .tk-seg-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.tkTab === tab);
    });
    document.querySelectorAll(".toolkit-nav-item").forEach((b) => {
      b.classList.toggle("active", b.dataset.toolkitTab === tab);
    });
    ["remove-ai", "qr", "compress", "guard", "translate", "shortener", "cleaner", "notes", "devices", "wifi"].forEach((t) => {
      $(`tk-pane-${t}`)?.classList.toggle("hidden", t !== tab);
    });
    if (tab === "qr") {
      renderQrHistory();
      if (!tk.qrLast) scheduleQrGenerate(40);
    }
    if (tab === "guard") {
      refreshGuardStatus();
    }
    if (tab === "translate") {
      initTranslateLanguages();
    }
    if (tab === "shortener") {
      initShortenerWorkspace();
    }
    if (tab === "cleaner") {
      initCleanerWorkspace();
    }
    if (tab === "notes") {
      initNotesWorkspace();
    }
    if (tab === "devices") {
      initDevicesWorkspace();
    }
    if (tab === "wifi") {
      initWifiWorkspace();
    }
  }

  // Clicking any download filter in Sidebar returns immediately to Downloads view
  document.querySelectorAll(".nav-item[data-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (tk.open) showDownloadsView();
    });
  });
  $("tk-btn-back")?.addEventListener("click", () => {
    showDownloadsView();
    document.querySelector('.nav-item[data-filter="all"]')?.classList.add("active");
  });
  $("btn-open-toolkit")?.addEventListener("click", () => openToolkitWorkspace(tk.activeTab || "remove-ai"));
  document.querySelectorAll(".toolkit-nav-item").forEach((btn) => {
    btn.addEventListener("click", () => openToolkitWorkspace(btn.dataset.toolkitTab || "remove-ai"));
  });
  document.querySelectorAll("#tk-tabs .tk-seg-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tkTab));
  });
  $("tk-btn-open-dir")?.addEventListener("click", () => {
    fetch("/api/toolkit/open-folder", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  });
  // Quick-start empty stage buttons
  $("tk-ai-quick-pick")?.addEventListener("click", () => $("tk-ai-file-input")?.click());
  $("tk-ai-quick-recent")?.addEventListener("click", () => $("tk-btn-import-recent")?.click());
  $("tk-cmp-quick-pick")?.addEventListener("click", () => $("tk-cmp-file-input")?.click());
  $("tk-cmp-quick-recent")?.addEventListener("click", () => $("tk-btn-import-recent")?.click());

  // 1-Click Import Recent Images from HyperDM download folder
  $("tk-btn-import-recent")?.addEventListener("click", async () => {
    const info = await loadToolkitInfo();
    const list = info?.recent_images || [];
    const grid = $("tk-recent-grid");
    if (!list.length) {
      grid.innerHTML = `<div class="tk-queue-empty" style="grid-column:1/-1">Chưa có ảnh nào trong thư mục tải xuống của HyperDM (${esc(info?.download_dir || "")}).</div>`;
    } else {
      grid.innerHTML = list
        .map(
          (img, i) => `
          <button class="tk-recent-item" data-rec-idx="${i}">
            <div class="tk-recent-name" title="${esc(img.filename)}">🖼️ ${esc(img.filename)}</div>
            <div class="tk-recent-size">${fmtBytes(img.size)}</div>
          </button>`
        )
        .join("");
      grid.querySelectorAll("[data-rec-idx]").forEach((b) => {
        b.addEventListener("click", async () => {
          const item = list[Number(b.dataset.recIdx)];
          $("modal-recent-images").classList.add("hidden");
          try {
            const res = await fetch("/api/toolkit/load-local", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ filepath: item.filepath }),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || "Không đọc được ảnh");
            if (tk.activeTab === "compress") {
              await addCompressRawItems([{ origName: data.filename, origUrl: data.data_url }]);
            } else if (tk.activeTab === "qr" && tk.qrSubMode === "decode") {
              await runDecodeQr(data.data_url);
            } else {
              switchTab("remove-ai");
              await addRemoveAiRawItems([{ origName: data.filename, origUrl: data.data_url }]);
            }
          } catch (e) {
            tkToast(`Lỗi nạp ảnh: ${e.message}`, "error");
          }
        });
      });
    }
    $("modal-recent-images").classList.remove("hidden");
  });

  // Global Ctrl+V Paste anywhere inside Toolkit Workspace
  document.addEventListener("paste", async (e) => {
    if (!tk.open) return;
    if (["INPUT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
    const files = [];
    for (const item of e.clipboardData?.items || []) {
      if (item.type?.startsWith("image/")) {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
    if (!files.length) return;
    e.preventDefault();
    if (tk.activeTab === "remove-ai") {
      await handleRemoveAiFiles(files);
    } else if (tk.activeTab === "compress") {
      await handleCompressFiles(files);
    } else if (tk.activeTab === "qr") {
      switchQrSubMode("decode");
      const url = await readFileAsDataUrl(files[0]);
      await runDecodeQr(url);
    }
  });

  function wireDropzone(zoneId, inputId, handler, single = false) {
    const zone = $(zoneId);
    const input = $(inputId);
    if (!zone || !input) return;
    zone.addEventListener("click", () => input.click());
    input.addEventListener("change", () => {
      if (input.files?.length) {
        const arr = Array.from(input.files);
        handler(single ? [arr[0]] : arr);
        input.value = "";
      }
    });
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("dragover"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", (e) => {
      e.preventDefault();
      zone.classList.remove("dragover");
      const files = Array.from(e.dataTransfer?.files || []).filter((f) => f.type.startsWith("image/"));
      if (files.length) handler(single ? [files[0]] : files);
    });
  }

  // Reusable Before/After Curtain Slider binding
  function bindBaSlider(rangeId, clipId, dividerId) {
    const range = $(rangeId);
    const clip = $(clipId);
    const div = $(dividerId);
    if (!range || !clip || !div) return;
    const sync = () => {
      const v = Number(range.value);
      clip.style.clipPath = `inset(0 ${100 - v}% 0 0)`;
      div.style.left = `${v}%`;
    };
    range.addEventListener("input", sync);
    sync();
  }
  bindBaSlider("tk-ai-ba-range", "tk-ai-before-clip", "tk-ai-divider");
  bindBaSlider("tk-cmp-ba-range", "tk-cmp-before-clip", "tk-cmp-divider");

  // =========================================================================
  // WORKSPACE 1: REMOVE AI LABELS + FREEHAND BRUSH ERASER + INSPECTOR
  // =========================================================================
  $("tk-ai-compress")?.addEventListener("change", (e) => {
    $("tk-ai-compress-opts").classList.toggle("hidden", !e.target.checked);
  });
  $("tk-ai-inpaint")?.addEventListener("change", (e) => {
    $("tk-ai-inpaint-opts").classList.toggle("hidden", !e.target.checked);
  });
  $("tk-ai-q")?.addEventListener("input", (e) => { $("tk-ai-q-val").textContent = e.target.value; });
  $("tk-ai-corner-pct")?.addEventListener("input", (e) => { $("tk-ai-corner-val").textContent = `${e.target.value}%`; });
  $("tk-brush-size")?.addEventListener("input", (e) => { $("tk-brush-size-val").textContent = `${e.target.value}px`; });

  function getAiPayloadOpts() {
    return {
      compress_also: $("tk-ai-compress").checked,
      output_format: $("tk-ai-fmt").value,
      quality: Number($("tk-ai-q").value) || 82,
      max_edge: Number($("tk-ai-maxedge").value) || 0,
      erase_corner_logo: $("tk-ai-inpaint").checked,
      corner_pos: $("tk-ai-corner").value,
      corner_size_pct: Number($("tk-ai-corner-pct").value) || 8,
    };
  }

  async function processAiEntries(entries, replaceAll = false) {
    if (!entries.length) return;
    tkToast(`🛡️ Đang xử lý ${entries.length} ảnh...`);
    try {
      const res = await fetch("/api/toolkit/remove-ai", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...getAiPayloadOpts(),
          items: entries.map((e) => ({
            filename: e.origName,
            data_url: e.origUrl,
            mask_data_url: e.maskUrl || null,
          })),
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const results = data.results || [];
      if (replaceAll) {
        tk.aiItems = entries.map((e, i) => ({ ...e, result: results[i] || e.result }));
      } else {
        const startIdx = tk.aiItems.length;
        entries.forEach((e, i) => {
          if (results[i]) tk.aiItems.push({ ...e, result: results[i] });
        });
        tk.aiSelectedIdx = startIdx;
      }
      renderAiWorkspace();
      tkToast(`✅ Đã làm sạch ${results.length} ảnh!`, "success");
    } catch (e) {
      tkToast(`Lỗi xóa nhãn AI: ${e.message}`, "error");
    }
  }

  async function addRemoveAiRawItems(rawEntries) {
    await processAiEntries(rawEntries.map((r) => ({ ...r, maskUrl: null })), false);
  }

  async function handleRemoveAiFiles(files) {
    const entries = [];
    for (const f of files) {
      entries.push({ origName: f.name || "pasted_image.png", origUrl: await readFileAsDataUrl(f) });
    }
    await addRemoveAiRawItems(entries);
  }

  function renderAiWorkspace() {
    const q = $("tk-ai-queue");
    const has = tk.aiItems.length > 0;
    $("tk-ai-clear").classList.toggle("hidden", !has);
    $("tk-ai-batch-bar").classList.toggle("hidden", !has);
    $("tk-ai-reprocess").classList.toggle("hidden", !has);

    const totalAi = tk.aiItems.reduce((s, x) => s + (x.result?.ai_removed || 0), 0);
    $("tk-ai-summary").textContent = has
      ? `Danh sách (${tk.aiItems.length} ảnh • Đã gỡ ${totalAi} nhãn AI)`
      : "Danh sách ảnh (0)";

    if (!has) {
      q.innerHTML = `<div class="tk-queue-empty">Chưa có ảnh nào. Thả ảnh, dán <code>Ctrl+V</code> hoặc bấm <strong>Nạp ảnh từ HyperDM</strong>.</div>`;
      tk.aiSelectedIdx = -1;
      renderAiStage();
      return;
    }

    if (tk.aiSelectedIdx < 0 || tk.aiSelectedIdx >= tk.aiItems.length) tk.aiSelectedIdx = 0;

    q.innerHTML = tk.aiItems
      .map((it, idx) => {
        const r = it.result;
        const badge = r.ai_removed > 0 ? `🛡️ -${r.ai_removed} AI` : r.meta_removed > 0 ? `🧹 -${r.meta_removed} meta` : "✅ Sạch";
        return `
          <div class="tk-q-item ${idx === tk.aiSelectedIdx ? "selected" : ""}" data-ai-sel="${idx}">
            <img class="tk-q-thumb" src="${r.data_url}" alt="" />
            <div class="tk-q-meta">
              <div class="tk-q-name" title="${esc(r.filename)}">${esc(r.filename)}</div>
              <div class="tk-q-sub">${badge} • ${fmtBytes(r.original_size)} → ${fmtBytes(r.output_size)}</div>
            </div>
            <button class="btn" style="padding:4px 8px;font-size:11px" data-ai-qdl="${idx}" title="Tải về">⬇️</button>
          </div>`;
      })
      .join("");

    q.querySelectorAll("[data-ai-sel]").forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target.closest("[data-ai-qdl]")) return;
        tk.aiSelectedIdx = Number(el.dataset.aiSel);
        tk.brushStrokes = [];
        renderAiWorkspace();
      });
    });
    q.querySelectorAll("[data-ai-qdl]").forEach((b) => {
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        const it = tk.aiItems[Number(b.dataset.aiQdl)];
        if (it?.result) triggerDownload(it.result.data_url, it.result.filename);
      });
    });

    renderAiStage();
  }

  function setAiStageMode(mode) {
    tk.aiStageMode = mode;
    document.querySelectorAll("#tk-ai-stage-modes .tk-mode-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.aiMode === mode);
    });
    $("tk-ai-brush-bar").classList.toggle("hidden", mode !== "brush");
    renderAiStage();
  }

  document.querySelectorAll("#tk-ai-stage-modes .tk-mode-btn").forEach((b) => {
    b.addEventListener("click", () => setAiStageMode(b.dataset.aiMode));
  });

  function renderAiStage() {
    const it = tk.aiItems[tk.aiSelectedIdx];
    const empty = $("tk-ai-stage-empty");
    const ba = $("tk-ai-ba-wrap");
    const brush = $("tk-ai-brush-wrap");
    const insp = $("tk-ai-inspector");

    if (!it || !it.result) {
      empty.classList.remove("hidden");
      ba.classList.add("hidden");
      brush.classList.add("hidden");
      insp.classList.add("hidden");
      return;
    }

    const r = it.result;
    empty.classList.add("hidden");
    insp.classList.remove("hidden");

    if (tk.aiStageMode === "brush") {
      ba.classList.add("hidden");
      brush.classList.remove("hidden");
      setupBrushCanvas(r.data_url);
    } else {
      brush.classList.add("hidden");
      ba.classList.remove("hidden");
      $("tk-ai-img-before").src = it.origUrl;
      $("tk-ai-img-after").src = r.data_url;
    }

    $("tk-ai-insp-name").textContent = r.filename;
    const pctTxt = r.saved_bytes > 0 ? `(-${r.saved_pct}%)` : "";
    $("tk-ai-insp-stats").textContent = `${r.width}×${r.height} px • ${fmtBytes(r.original_size)} → ${fmtBytes(r.output_size)} ${pctTxt} • ${r.mode_note}`;

    const tagsHtml = (r.findings || []).length
      ? r.findings.map((f) => `<span class="tk-tag ${f.category === "ai" ? "ai" : ""}" title="${esc(f.detail)}">✕ ${esc(f.tag)}</span>`).join("")
      : `<span class="tk-tag">Không có nhãn AI ẩn</span>`;
    $("tk-ai-insp-tags").innerHTML = tagsHtml + `<span class="tk-tag clean">✅ Còn lại ${r.remaining_meta} metadata</span>`;

    const rawEntries = r.raw_entries || [];
    const rawBox = $("tk-ai-raw-details");
    const copyBtn = $("tk-ai-copy-prompt");
    if (rawEntries.length) {
      rawBox.classList.remove("hidden");
      copyBtn.classList.remove("hidden");
      $("tk-ai-raw-pre").textContent = rawEntries.map((e) => `[${e.key}]\n${e.value}`).join("\n\n");
    } else {
      rawBox.classList.add("hidden");
      copyBtn.classList.add("hidden");
    }
  }

  // --- Freehand Brush Canvas for Erasing ANY Logo/Watermark ---
  function setupBrushCanvas(imgSrc) {
    const img = $("tk-ai-brush-img");
    const canvas = $("tk-ai-brush-canvas");
    img.onload = () => {
      canvas.width = img.naturalWidth || 800;
      canvas.height = img.naturalHeight || 600;
      redrawBrushStrokes();
    };
    if (img.src !== imgSrc) {
      img.src = imgSrc;
    } else if (img.complete) {
      canvas.width = img.naturalWidth || 800;
      canvas.height = img.naturalHeight || 600;
      redrawBrushStrokes();
    }
  }

  function redrawBrushStrokes() {
    const canvas = $("tk-ai-brush-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(239, 68, 68, 0.72)";
    for (const st of tk.brushStrokes) {
      if (!st.points.length) continue;
      ctx.lineWidth = st.size;
      ctx.beginPath();
      ctx.moveTo(st.points[0][0], st.points[0][1]);
      for (let i = 1; i < st.points.length; i++) ctx.lineTo(st.points[i][0], st.points[i][1]);
      if (st.points.length === 1) ctx.lineTo(st.points[0][0] + 0.1, st.points[0][1] + 0.1);
      ctx.stroke();
    }
  }

  function canvasPointFromEvent(e) {
    const canvas = $("tk-ai-brush-canvas");
    const rect = canvas.getBoundingClientRect();
    const scaleX = canvas.width / Math.max(1, rect.width);
    const scaleY = canvas.height / Math.max(1, rect.height);
    return [(e.clientX - rect.left) * scaleX, (e.clientY - rect.top) * scaleY, scaleX];
  }

  const brushCanvas = $("tk-ai-brush-canvas");
  if (brushCanvas) {
    brushCanvas.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      brushCanvas.setPointerCapture(e.pointerId);
      const [x, y, scaleX] = canvasPointFromEvent(e);
      const uiBrush = Number($("tk-brush-size").value) || 26;
      tk.brushDrawing = true;
      tk.brushStrokes.push({ size: Math.max(8, uiBrush * scaleX), points: [[x, y]] });
      redrawBrushStrokes();
    });
    brushCanvas.addEventListener("pointermove", (e) => {
      if (!tk.brushDrawing) return;
      const [x, y] = canvasPointFromEvent(e);
      const cur = tk.brushStrokes[tk.brushStrokes.length - 1];
      if (cur) cur.points.push([x, y]);
      redrawBrushStrokes();
    });
    const endDraw = () => { tk.brushDrawing = false; };
    brushCanvas.addEventListener("pointerup", endDraw);
    brushCanvas.addEventListener("pointercancel", endDraw);
  }

  $("tk-brush-undo")?.addEventListener("click", () => { tk.brushStrokes.pop(); redrawBrushStrokes(); });
  $("tk-brush-clear")?.addEventListener("click", () => { tk.brushStrokes = []; redrawBrushStrokes(); });
  $("tk-brush-apply")?.addEventListener("click", async () => {
    const it = tk.aiItems[tk.aiSelectedIdx];
    if (!it) return;
    if (!tk.brushStrokes.length) {
      tkToast("Hãy tô chuột lên vùng logo / watermark cần xóa trước!", "error");
      return;
    }
    const maskUrl = $("tk-ai-brush-canvas").toDataURL("image/png");
    // Apply inpaint on top of the current cleaned image so user can erase multiple logos sequentially!
    tkToast("✨ Đang xóa vùng đã tô bằng OpenCV Inpaint...");
    try {
      const res = await fetch("/api/toolkit/remove-ai", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...getAiPayloadOpts(),
          erase_corner_logo: false,
          items: [{ filename: it.origName, data_url: it.result.data_url, mask_data_url: maskUrl }],
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      if (data.results?.[0]) {
        // Keep original AI metadata findings for display, update image output!
        const prevFindings = it.result.findings;
        const prevRaw = it.result.raw_entries;
        const prevOrigSize = it.result.original_size;
        const prevAi = it.result.ai_removed;
        const prevMeta = it.result.meta_removed;
        it.result = {
          ...data.results[0],
          findings: prevFindings,
          raw_entries: prevRaw,
          original_size: prevOrigSize,
          ai_removed: prevAi,
          meta_removed: prevMeta,
        };
        tk.brushStrokes = [];
        setAiStageMode("compare");
        renderAiWorkspace();
        tkToast("✨ Đã xóa sạch vùng logo đã tô! Kéo thanh giữa để so sánh.", "success");
      }
    } catch (e) {
      tkToast(`Lỗi xóa vùng tô: ${e.message}`, "error");
    }
  });

  $("tk-ai-reprocess")?.addEventListener("click", () => processAiEntries(tk.aiItems, true));
  $("tk-ai-clear")?.addEventListener("click", () => { tk.aiItems = []; tk.brushStrokes = []; renderAiWorkspace(); });
  $("tk-ai-copy-prompt")?.addEventListener("click", async () => {
    const txt = $("tk-ai-raw-pre")?.textContent || "";
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      tkToast("📋 Đã sao chép toàn bộ Prompt / Metadata gốc!", "success");
    } catch {}
  });
  $("tk-ai-dl-one")?.addEventListener("click", () => {
    const it = tk.aiItems[tk.aiSelectedIdx];
    if (it?.result) triggerDownload(it.result.data_url, it.result.filename);
  });
  $("tk-ai-save-one")?.addEventListener("click", () => {
    const it = tk.aiItems[tk.aiSelectedIdx];
    if (it?.result) saveItemsToHyperDM([{ filename: it.result.filename, data_url: it.result.data_url }], true);
  });
  $("tk-ai-zip-all")?.addEventListener("click", () => {
    downloadBatchZip(tk.aiItems.map((x) => ({ filename: x.result.filename, data_url: x.result.data_url })), "HyperDM-Clean-AI.zip");
  });
  $("tk-ai-save-all")?.addEventListener("click", () => {
    saveItemsToHyperDM(tk.aiItems.map((x) => ({ filename: x.result.filename, data_url: x.result.data_url })), true);
  });
  $("tk-ai-send-cmp")?.addEventListener("click", async () => {
    if (!tk.aiItems.length) return;
    const raw = tk.aiItems.map((x) => ({ origName: x.result.filename, origUrl: x.result.data_url }));
    switchTab("compress");
    await addCompressRawItems(raw);
  });
  wireDropzone("tk-ai-dropzone", "tk-ai-file-input", handleRemoveAiFiles);

  // =========================================================================
  // WORKSPACE 2: QR STUDIO PRO (TEMPLATES + GRADIENTS + FRAMES + DECODER + BATCH)
  // =========================================================================
  function switchQrSubMode(sub) {
    tk.qrSubMode = sub;
    document.querySelectorAll("#tk-qr-submodes .tk-mode-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.qrSub === sub);
    });
    ["create", "decode", "batch"].forEach((s) => {
      $(`tk-qr-sub-${s}`)?.classList.toggle("hidden", s !== sub);
    });
  }
  document.querySelectorAll("#tk-qr-submodes .tk-mode-btn").forEach((b) => {
    b.addEventListener("click", () => switchQrSubMode(b.dataset.qrSub));
  });
  $("tk-qr-dec-back")?.addEventListener("click", () => switchQrSubMode("create"));
  $("tk-qr-batch-back")?.addEventListener("click", () => switchQrSubMode("create"));

  // Clean 3-tab QR Style switcher (Màu & Kiểu | Khung in | Logo & Xuất)
  document.querySelectorAll("#tk-qr-style-tabs .tk-mode-btn").forEach((b) => {
    b.addEventListener("click", () => {
      const target = b.dataset.qrStab;
      document.querySelectorAll("#tk-qr-style-tabs .tk-mode-btn").forEach((x) => x.classList.toggle("active", x === b));
      ["colors", "frame", "export"].forEach((s) => {
        $(`tk-qr-stab-${s}`)?.classList.toggle("hidden", s !== target);
      });
    });
  });

  const QR_TEMPLATES = {
    minimal: { fg: "#0f172a", fg2: "#0f172a", grad: "none", bg: "#ffffff", dot: "square", eye: "square", frame: "none", ftext: "", fsub: "", fcol: "#0f172a" },
    ocean: { fg: "#0284c7", fg2: "#1d4ed8", grad: "linear-diag", bg: "#ffffff", dot: "rounded", eye: "rounded", frame: "bottom-banner", ftext: "QUÉT MÃ QR", fsub: "", fcol: "#0284c7" },
    sunset: { fg: "#ea580c", fg2: "#e11d48", grad: "linear-diag", bg: "#ffffff", dot: "circle", eye: "rounded", frame: "bottom-banner", ftext: "QUÉT NGAY", fsub: "", fcol: "#e11d48" },
    cyber: { fg: "#7c3aed", fg2: "#06b6d4", grad: "radial", bg: "#0f172a", dot: "circle", eye: "circle", frame: "none", ftext: "", fsub: "", fcol: "#7c3aed" },
    vietqr: { fg: "#047857", fg2: "#0284c7", grad: "linear-vert", bg: "#ffffff", dot: "rounded", eye: "rounded", frame: "card-modern", ftext: "QUÉT CHUYỂN KHOẢN VIETQR", fsub: "Hỗ trợ mọi app Ngân hàng 24/7", fcol: "#059669" },
    wifi: { fg: "#0f766e", fg2: "#0d9488", grad: "linear-diag", bg: "#ffffff", dot: "rounded", eye: "circle", frame: "top-banner", ftext: "QUÉT KẾT NỐI WI-FI", fsub: "Mở Camera để tự vào mạng", fcol: "#0f766e" },
    luxury: { fg: "#b45309", fg2: "#1e293b", grad: "linear-diag", bg: "#fffbeb", dot: "diamond", eye: "rounded", frame: "card-modern", ftext: "QUÉT MÃ VIP", fsub: "", fcol: "#b45309" },
    ruby: { fg: "#dc2626", fg2: "#991b1b", grad: "linear-diag", bg: "#ffffff", dot: "rounded", eye: "rounded", frame: "bottom-banner", ftext: "ƯU ĐÃI ĐẶC BIỆT", fsub: "", fcol: "#dc2626" },
  };

  function applyQrTemplate(tplKey) {
    const t = QR_TEMPLATES[tplKey];
    if (!t) return;
    document.querySelectorAll("#tk-qr-templates .qr-tpl-btn").forEach((b) => b.classList.toggle("active", b.dataset.qrTpl === tplKey));
    $("tk-qr-fg").value = t.fg; $("tk-qr-fg-hex").value = t.fg;
    $("tk-qr-fg2").value = t.fg2; $("tk-qr-fg2-hex").value = t.fg2;
    $("tk-qr-grad").value = t.grad;
    $("tk-qr-bg").value = t.bg; $("tk-qr-bg-hex").value = t.bg;
    $("tk-qr-dot").value = t.dot;
    $("tk-qr-eye").value = t.eye;
    $("tk-qr-frame").value = t.frame;
    if (t.ftext) $("tk-qr-frame-text").value = t.ftext;
    if (t.fsub !== undefined) $("tk-qr-frame-sub").value = t.fsub;
    $("tk-qr-frame-color").value = t.fcol; $("tk-qr-frame-color-hex").value = t.fcol;
    $("tk-qr-transparent").checked = false;
    scheduleQrGenerate(50);
  }

  document.querySelectorAll("#tk-qr-templates .qr-tpl-btn").forEach((b) => {
    b.addEventListener("click", () => applyQrTemplate(b.dataset.qrTpl));
  });

  function renderQrFields(presetValues = null) {
    const box = $("tk-qr-fields");
    const t = tk.qrType;
    let html = "";
    if (t === "url") {
      html = `<label class="field"><span>Đường link (URL)</span><input type="text" data-qrf="url" value="https://github.com/longcode2007/HyperDM" placeholder="https://example.com" /></label>`;
    } else if (t === "text") {
      html = `<label class="field"><span>Nội dung văn bản</span><textarea rows="3" data-qrf="text" placeholder="Nhập bất kỳ nội dung nào..."></textarea></label>`;
    } else if (t === "wifi") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Tên Wi-Fi (SSID) *</span><input type="text" data-qrf="ssid" placeholder="Ten_WiFi_Nha_Ban" /></label>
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
            <input type="checkbox" data-qrf="hidden" /><span>Mạng ẩn (Hidden)</span>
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
          <label class="field"><span>Công ty</span><input type="text" data-qrf="org" placeholder="Tên công ty" /></label>
          <label class="field"><span>Chức danh</span><input type="text" data-qrf="title" placeholder="Chức vụ" /></label>
        </div>
        <label class="field"><span>Địa chỉ</span><input type="text" data-qrf="address" placeholder="Số nhà, Quận/Huyện, Tỉnh/Thành" /></label>`;
    } else if (t === "vietqr") {
      const opts = (tk.banks.length ? tk.banks : [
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
    } else if (t === "email") {
      html = `
        <label class="field"><span>Gửi tới (Email) *</span><input type="email" data-qrf="to" placeholder="nguoinhan@example.com" /></label>
        <div class="grid-2">
          <label class="field"><span>Tiêu đề</span><input type="text" data-qrf="subject" placeholder="Tiêu đề thư" /></label>
          <label class="field"><span>Nội dung</span><input type="text" data-qrf="body" placeholder="Nội dung email..." /></label>
        </div>`;
    } else if (t === "phone") {
      html = `<label class="field"><span>Số điện thoại</span><input type="tel" data-qrf="phone" placeholder="+84901234567" /></label>`;
    } else if (t === "sms") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Số điện thoại nhận SMS *</span><input type="tel" data-qrf="phone" placeholder="0901234567" /></label>
          <label class="field"><span>Nội dung tin nhắn</span><input type="text" data-qrf="message" placeholder="Nội dung tin nhắn..." /></label>
        </div>`;
    } else if (t === "geo") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Vĩ độ (Latitude)</span><input type="text" data-qrf="lat" value="21.0285" /></label>
          <label class="field"><span>Kinh độ (Longitude)</span><input type="text" data-qrf="lng" value="105.8542" /></label>
        </div>`;
    } else if (t === "event") {
      html = `
        <div class="grid-2">
          <label class="field"><span>Tên sự kiện *</span><input type="text" data-qrf="summary" placeholder="Họp triển khai dự án" /></label>
          <label class="field"><span>Địa điểm</span><input type="text" data-qrf="location" placeholder="Phòng họp A / Online" /></label>
        </div>
        <div class="grid-2">
          <label class="field"><span>Bắt đầu</span><input type="datetime-local" data-qrf="start" /></label>
          <label class="field"><span>Kết thúc</span><input type="datetime-local" data-qrf="end" /></label>
        </div>
        <label class="field"><span>Mô tả</span><input type="text" data-qrf="description" placeholder="Ghi chú sự kiện..." /></label>`;
    }

    box.innerHTML = html;
    if (presetValues) {
      box.querySelectorAll("[data-qrf]").forEach((el) => {
        const k = el.dataset.qrf;
        if (presetValues[k] !== undefined) {
          if (el.type === "checkbox") el.checked = !!presetValues[k];
          else el.value = presetValues[k];
        }
      });
    }
    box.querySelectorAll("[data-qrf]").forEach((inp) => {
      inp.addEventListener("input", () => scheduleQrGenerate(200));
      inp.addEventListener("change", () => scheduleQrGenerate(70));
    });
    scheduleQrGenerate(60);
  }

  function collectQrFields() {
    const out = {};
    document.querySelectorAll("#tk-qr-fields [data-qrf]").forEach((el) => {
      out[el.dataset.qrf] = el.type === "checkbox" ? el.checked : el.value;
    });
    return out;
  }

  function collectQrStyle() {
    return {
      fg_color: $("tk-qr-fg").value,
      fg_color_2: $("tk-qr-fg2").value,
      gradient_dir: $("tk-qr-grad").value,
      bg_color: $("tk-qr-bg").value,
      transparent_bg: $("tk-qr-transparent").checked,
      dot_style: $("tk-qr-dot").value,
      eye_style: $("tk-qr-eye").value,
      ecc: $("tk-qr-ecc").value,
      margin: Number($("tk-qr-margin").value),
      size: Number($("tk-qr-size").value),
      logo_data_url: tk.qrLogoDataUrl || null,
      frame_style: $("tk-qr-frame").value,
      frame_text: $("tk-qr-frame-text").value,
      frame_subtext: $("tk-qr-frame-sub").value,
      frame_color: $("tk-qr-frame-color").value,
    };
  }

  function scheduleQrGenerate(delay = 180) {
    clearTimeout(tk.qrTimer);
    tk.qrTimer = setTimeout(runQrGenerate, delay);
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
        body: JSON.stringify({ qr_type: tk.qrType, fields, ...collectQrStyle() }),
      });
      const data = await res.json();
      if (!res.ok) {
        tk.qrLast = null;
        img.style.display = "none";
        ph.style.display = "block";
        ph.textContent = data.detail || "Nhập đầy đủ thông tin để tạo mã QR...";
        meta.textContent = "";
        pbox.classList.add("hidden");
        btns.forEach((b) => (b.disabled = true));
        return;
      }
      tk.qrLast = { ...data, fields, style: collectQrStyle() };
      $("tk-qr-preview-box")?.classList.toggle("is-transparent", $("tk-qr-transparent").checked);
      img.src = data.png_data_url;
      img.style.display = "block";
      ph.style.display = "none";
      meta.textContent = `${data.width}×${data.height} px • ECC ${data.ecc_used} • Ma trận ${data.modules}×${data.modules} • PNG ${fmtBytes(data.png_size)}`;
      pbox.textContent = data.payload;
      pbox.classList.remove("hidden");
      btns.forEach((b) => (b.disabled = false));
    } catch {}
  }

  // --- QR Local History ---
  function saveQrToHistory() {
    if (!tk.qrLast) return;
    try {
      const list = JSON.parse(localStorage.getItem(QR_HIST_KEY) || "[]");
      const entry = {
        qr_type: tk.qrType,
        fields: tk.qrLast.fields,
        payload: tk.qrLast.payload,
        thumb: tk.qrLast.png_data_url,
        ts: Date.now(),
      };
      const filtered = list.filter((x) => x.payload !== entry.payload);
      filtered.unshift(entry);
      localStorage.setItem(QR_HIST_KEY, JSON.stringify(filtered.slice(0, 8)));
      renderQrHistory();
    } catch {}
  }

  function renderQrHistory() {
    const box = $("tk-qr-history");
    if (!box) return;
    let list = [];
    try { list = JSON.parse(localStorage.getItem(QR_HIST_KEY) || "[]"); } catch {}
    if (!list.length) {
      box.innerHTML = `<div class="tk-queue-empty">Các mã QR bạn tải/lưu sẽ hiện tại đây để mở lại nhanh.</div>`;
      return;
    }
    box.innerHTML = list
      .map(
        (h, i) => `
        <div class="tk-hist-row" data-qrh="${i}">
          <img class="tk-hist-thumb" src="${h.thumb}" alt="" />
          <div class="tk-hist-info">
            <div class="tk-hist-title">${esc(h.payload.slice(0, 60))}</div>
            <div class="tk-hist-sub">${esc(h.qr_type.toUpperCase())}</div>
          </div>
        </div>`
      )
      .join("");
    box.querySelectorAll("[data-qrh]").forEach((row) => {
      row.addEventListener("click", () => {
        const h = list[Number(row.dataset.qrh)];
        if (!h) return;
        tk.qrType = h.qr_type;
        document.querySelectorAll("#tk-qr-types .tk-pill").forEach((x) => x.classList.toggle("active", x.dataset.qrType === h.qr_type));
        renderQrFields(h.fields);
      });
    });
  }
  $("tk-qr-hist-clear")?.addEventListener("click", () => { localStorage.removeItem(QR_HIST_KEY); renderQrHistory(); });

  document.querySelectorAll("#tk-qr-types .tk-pill").forEach((b) => {
    b.addEventListener("click", () => {
      tk.qrType = b.dataset.qrType;
      document.querySelectorAll("#tk-qr-types .tk-pill").forEach((x) => x.classList.toggle("active", x === b));
      renderQrFields();
    });
  });

  function syncColorPair(colId, hexId) {
    $(colId)?.addEventListener("input", (e) => { $(hexId).value = e.target.value; scheduleQrGenerate(130); });
    $(hexId)?.addEventListener("input", (e) => {
      if (/^#[0-9a-f]{6}$/i.test(e.target.value)) { $(colId).value = e.target.value; scheduleQrGenerate(130); }
    });
  }
  syncColorPair("tk-qr-fg", "tk-qr-fg-hex");
  syncColorPair("tk-qr-fg2", "tk-qr-fg2-hex");
  syncColorPair("tk-qr-bg", "tk-qr-bg-hex");
  syncColorPair("tk-qr-frame-color", "tk-qr-frame-color-hex");

  ["tk-qr-grad", "tk-qr-dot", "tk-qr-eye", "tk-qr-ecc", "tk-qr-margin", "tk-qr-size", "tk-qr-transparent", "tk-qr-frame"].forEach((id) => {
    $(id)?.addEventListener("change", () => scheduleQrGenerate(60));
  });
  ["tk-qr-frame-text", "tk-qr-frame-sub"].forEach((id) => {
    $(id)?.addEventListener("input", () => scheduleQrGenerate(200));
  });

  $("tk-qr-logo-btn")?.addEventListener("click", () => $("tk-qr-logo-input").click());
  $("tk-qr-logo-input")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    tk.qrLogoDataUrl = await readFileAsDataUrl(f);
    $("tk-qr-logo-clear").classList.remove("hidden");
    $("tk-qr-ecc").value = "H";
    scheduleQrGenerate(50);
  });
  $("tk-qr-logo-clear")?.addEventListener("click", () => {
    tk.qrLogoDataUrl = "";
    $("tk-qr-logo-input").value = "";
    $("tk-qr-logo-clear").classList.add("hidden");
    scheduleQrGenerate(50);
  });

  $("tk-qr-dl-png")?.addEventListener("click", () => {
    if (!tk.qrLast) return;
    saveQrToHistory();
    triggerDownload(tk.qrLast.png_data_url, `HyperDM-QR-${tk.qrType}.png`);
  });
  $("tk-qr-dl-svg")?.addEventListener("click", () => {
    if (!tk.qrLast) return;
    saveQrToHistory();
    triggerDownload(tk.qrLast.svg_data_url, `HyperDM-QR-${tk.qrType}.svg`);
  });
  $("tk-qr-copy")?.addEventListener("click", async () => {
    if (!tk.qrLast) return;
    saveQrToHistory();
    try {
      const blob = await (await fetch(tk.qrLast.png_data_url)).blob();
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      tkToast("📋 Đã sao chép ảnh mã QR vào Clipboard!", "success");
    } catch {
      tkToast("Hãy dùng Tải PNG hoặc Lưu vào HyperDM.", "error");
    }
  });
  $("tk-qr-save")?.addEventListener("click", () => {
    if (!tk.qrLast) return;
    saveQrToHistory();
    saveItemsToHyperDM([{ filename: `HyperDM-QR-${tk.qrType}.png`, data_url: tk.qrLast.png_data_url }], true);
  });

  // --- QR Submode 2: Built-in QR Scanner / Decoder ---
  async function runDecodeQr(dataUrl) {
    tkToast("📷 Đang quét & giải mã QR...");
    try {
      const res = await fetch("/api/toolkit/qr/decode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data_url: dataUrl }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Không đọc được mã QR");
      tk.qrDecodedLast = data;
      const labels = { url: "🔗 Đường link URL", wifi: "📶 Thông tin Wi-Fi", vcard: "👤 Danh thiếp vCard", vietqr: "🏦 Mã chuyển khoản VietQR", email: "✉️ Email", phone: "📞 Số điện thoại", geo: "📍 Vị trí GPS", text: "📝 Văn bản" };
      $("tk-qr-dec-kind").textContent = `Đã giải mã thành công • Loại: ${labels[data.kind] || data.kind}`;
      let pretty = data.decoded;
      if (data.kind === "wifi" && data.parsed) {
        pretty = `Tên Wi-Fi: ${data.parsed.ssid}\nMật khẩu: ${data.parsed.password}\nBảo mật: ${data.parsed.encryption}\n\n[Gốc]: ${data.decoded}`;
      }
      $("tk-qr-dec-text").textContent = pretty;
      $("tk-qr-dec-download-link").classList.toggle("hidden", data.kind !== "url");
      $("tk-qr-dec-result").classList.remove("hidden");
      tkToast("✅ Đã giải mã QR thành công!", "success");
    } catch (e) {
      tkToast(e.message, "error");
    }
  }

  wireDropzone("tk-qr-dec-dropzone", "tk-qr-dec-input", async (files) => {
    if (files[0]) await runDecodeQr(await readFileAsDataUrl(files[0]));
  }, true);

  $("tk-qr-dec-copy")?.addEventListener("click", async () => {
    if (!tk.qrDecodedLast) return;
    await navigator.clipboard.writeText(tk.qrDecodedLast.decoded).catch(() => {});
    tkToast("📋 Đã sao chép nội dung mã QR!", "success");
  });
  $("tk-qr-dec-download-link")?.addEventListener("click", async () => {
    if (!tk.qrDecodedLast?.decoded) return;
    try {
      const r = await fetch("/api/downloads", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: tk.qrDecodedLast.decoded, auto_start: true }),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      tkToast("⚡ Đã gửi link từ mã QR sang HyperDM tải ngay!", "success");
      showDownloadsView();
    } catch (e) {
      tkToast(`Lỗi gửi tải: ${e.message}`, "error");
    }
  });
  $("tk-qr-dec-edit")?.addEventListener("click", () => {
    if (!tk.qrDecodedLast) return;
    switchQrSubMode("create");
    tk.qrType = tk.qrDecodedLast.kind === "url" ? "url" : "text";
    document.querySelectorAll("#tk-qr-types .tk-pill").forEach((x) => x.classList.toggle("active", x.dataset.qrType === tk.qrType));
    renderQrFields(tk.qrType === "url" ? { url: tk.qrDecodedLast.decoded } : { text: tk.qrDecodedLast.decoded });
  });

  // --- QR Submode 3: Batch QR Generator ---
  $("tk-qr-batch-run")?.addEventListener("click", async () => {
    const lines = ($("tk-qr-batch-lines").value || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!lines.length) {
      tkToast("Hãy nhập ít nhất 1 dòng nội dung để tạo hàng loạt!", "error");
      return;
    }
    tkToast(`📦 Đang tạo ${lines.length} mã QR...`);
    try {
      const res = await fetch("/api/toolkit/qr/batch-zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lines,
          export_format: $("tk-qr-batch-fmt").value,
          style: collectQrStyle(),
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      triggerDownload(url, "HyperDM-Batch-QR.zip");
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      tkToast(`✅ Đã xuất ${lines.length} mã QR vào tệp ZIP!`, "success");
    } catch (e) {
      tkToast(`Lỗi tạo QR hàng loạt: ${e.message}`, "error");
    }
  });

  // =========================================================================
  // WORKSPACE 3: SMART IMAGE COMPRESSOR PRO (6 PRESETS + BEFORE/AFTER SLIDER)
  // =========================================================================
  const CMP_PRESETS = {
    website: { fmt: "webp", q: 80, maxedge: "2000", maxkb: "", sq: "none" },
    social: { fmt: "jpg", q: 85, maxedge: "1920", maxkb: "1000", sq: "none" },
    email: { fmt: "jpg", q: 80, maxedge: "1280", maxkb: "300", sq: "none" },
    shopee: { fmt: "jpg", q: 85, maxedge: "1000", maxkb: "500", sq: "pad" },
    doc: { fmt: "jpg", q: 80, maxedge: "1280", maxkb: "200", sq: "none" },
    tiny: { fmt: "webp", q: 72, maxedge: "1280", maxkb: "100", sq: "none" },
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
        $("tk-cmp-square").value = p.sq;
        if (tk.cmpItems.length) processCompressEntries(tk.cmpItems, true);
      }
    });
  });

  $("tk-cmp-q")?.addEventListener("input", (e) => { $("tk-cmp-q-val").textContent = e.target.value; });

  async function processCompressEntries(entries, replaceAll = false) {
    if (!entries.length) return;
    tkToast(`🗜️ Đang nén ${entries.length} ảnh...`);
    try {
      const res = await fetch("/api/toolkit/compress", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          items: entries.map((e) => ({ filename: e.origName, data_url: e.origUrl })),
          output_format: $("tk-cmp-fmt").value,
          quality: Number($("tk-cmp-q").value) || 80,
          max_edge: Number($("tk-cmp-maxedge").value) || 0,
          max_kb: $("tk-cmp-maxkb").value ? Number($("tk-cmp-maxkb").value) : null,
          square_mode: $("tk-cmp-square").value,
          name_prefix: $("tk-cmp-prefix").value || "",
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      const results = data.results || [];
      if (replaceAll) {
        tk.cmpItems = entries.map((e, i) => ({ ...e, result: results[i] || e.result }));
      } else {
        const startIdx = tk.cmpItems.length;
        entries.forEach((e, i) => {
          if (results[i]) tk.cmpItems.push({ ...e, result: results[i] });
        });
        tk.cmpSelectedIdx = startIdx;
      }
      renderCompressWorkspace();
      tkToast(`✅ Đã nén xong ${results.length} ảnh!`, "success");
    } catch (e) {
      tkToast(`Lỗi nén ảnh: ${e.message}`, "error");
    }
  }

  async function addCompressRawItems(rawEntries) {
    await processCompressEntries(rawEntries, false);
  }

  async function handleCompressFiles(files) {
    const entries = [];
    for (const f of files) {
      entries.push({ origName: f.name || "pasted_image.png", origUrl: await readFileAsDataUrl(f) });
    }
    await addCompressRawItems(entries);
  }

  function renderCompressWorkspace() {
    const q = $("tk-cmp-queue");
    const has = tk.cmpItems.length > 0;
    $("tk-cmp-clear").classList.toggle("hidden", !has);
    $("tk-cmp-batch-bar").classList.toggle("hidden", !has);
    $("tk-cmp-recompress").classList.toggle("hidden", !has);
    $("tk-cmp-savings-bar").classList.toggle("hidden", !has);

    if (!has) {
      $("tk-cmp-summary").textContent = "Danh sách nén (0)";
      q.innerHTML = `<div class="tk-queue-empty">Thả nhiều ảnh vào đây để nén tức thì và kéo thanh so sánh độ nét bên phải!</div>`;
      tk.cmpSelectedIdx = -1;
      renderCompressStage();
      return;
    }

    if (tk.cmpSelectedIdx < 0 || tk.cmpSelectedIdx >= tk.cmpItems.length) tk.cmpSelectedIdx = 0;

    const origSum = tk.cmpItems.reduce((s, x) => s + x.result.original_size, 0);
    const outSum = tk.cmpItems.reduce((s, x) => s + x.result.output_size, 0);
    const pct = origSum > 0 ? Math.round(((origSum - outSum) / origSum) * 1000) / 10 : 0;
    $("tk-cmp-summary").textContent = `${tk.cmpItems.length} ảnh • ${fmtBytes(origSum)} → ${fmtBytes(outSum)} (${pct >= 0 ? `-${pct}%` : `+${Math.abs(pct)}%`})`;
    $("tk-cmp-savings-fill").style.width = `${Math.max(0, Math.min(100, pct))}%`;

    q.innerHTML = tk.cmpItems
      .map((it, idx) => {
        const r = it.result;
        const badge = r.not_smaller ? `⚠️ +${Math.abs(r.saved_pct)}%` : `📉 -${r.saved_pct}%`;
        return `
          <div class="tk-q-item ${idx === tk.cmpSelectedIdx ? "selected" : ""}" data-cmp-sel="${idx}">
            <img class="tk-q-thumb" src="${r.data_url}" alt="" />
            <div class="tk-q-meta">
              <div class="tk-q-name" title="${esc(r.filename)}">${esc(r.filename)}</div>
              <div class="tk-q-sub">${badge} • ${fmtBytes(r.original_size)} → ${fmtBytes(r.output_size)}</div>
            </div>
            <button class="btn" style="padding:4px 8px;font-size:11px" data-cmp-qdl="${idx}" title="Tải về">⬇️</button>
          </div>`;
      })
      .join("");

    q.querySelectorAll("[data-cmp-sel]").forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target.closest("[data-cmp-qdl]")) return;
        tk.cmpSelectedIdx = Number(el.dataset.cmpSel);
        renderCompressWorkspace();
      });
    });
    q.querySelectorAll("[data-cmp-qdl]").forEach((b) => {
      b.addEventListener("click", (e) => {
        e.stopPropagation();
        const it = tk.cmpItems[Number(b.dataset.cmpQdl)];
        if (it?.result) triggerDownload(it.result.data_url, it.result.filename);
      });
    });

    renderCompressStage();
  }

  function renderCompressStage() {
    const it = tk.cmpItems[tk.cmpSelectedIdx];
    const empty = $("tk-cmp-stage-empty");
    const ba = $("tk-cmp-ba-wrap");
    const insp = $("tk-cmp-inspector");
    const acts = $("tk-cmp-stage-actions");

    if (!it || !it.result) {
      empty.classList.remove("hidden");
      ba.classList.add("hidden");
      insp.classList.add("hidden");
      acts.classList.add("hidden");
      return;
    }

    const r = it.result;
    empty.classList.add("hidden");
    ba.classList.remove("hidden");
    insp.classList.remove("hidden");
    acts.classList.remove("hidden");

    $("tk-cmp-img-before").src = it.origUrl;
    $("tk-cmp-img-after").src = r.data_url;
    $("tk-cmp-lbl-before").textContent = `Ảnh gốc (${fmtBytes(r.original_size)})`;
    $("tk-cmp-lbl-after").textContent = `Sau nén (${fmtBytes(r.output_size)})`;

    $("tk-cmp-insp-name").textContent = r.filename;
    $("tk-cmp-insp-stats").textContent = `${r.orig_width}×${r.orig_height} → ${r.width}×${r.height} px • ${r.format.toUpperCase()} Q${r.quality_used}`;
    $("tk-cmp-insp-tags").innerHTML = r.not_smaller
      ? `<span class="tk-tag warn">⚠️ Không nhẹ hơn bản gốc (hãy chọn WebP hoặc giảm chất lượng)</span>`
      : `<span class="tk-tag clean">📉 Tiết kiệm ${r.saved_pct}% (-${fmtBytes(r.saved_bytes)})</span><span class="tk-tag">🧹 Đã xóa EXIF/GPS/C2PA</span>`;
  }

  $("tk-cmp-recompress")?.addEventListener("click", () => processCompressEntries(tk.cmpItems, true));
  $("tk-cmp-clear")?.addEventListener("click", () => { tk.cmpItems = []; renderCompressWorkspace(); });
  $("tk-cmp-dl-one")?.addEventListener("click", () => {
    const it = tk.cmpItems[tk.cmpSelectedIdx];
    if (it?.result) triggerDownload(it.result.data_url, it.result.filename);
  });
  $("tk-cmp-save-one")?.addEventListener("click", () => {
    const it = tk.cmpItems[tk.cmpSelectedIdx];
    if (it?.result) saveItemsToHyperDM([{ filename: it.result.filename, data_url: it.result.data_url }], true);
  });
  $("tk-cmp-zip-all")?.addEventListener("click", () => {
    downloadBatchZip(tk.cmpItems.map((x) => ({ filename: x.result.filename, data_url: x.result.data_url })), "HyperDM-Compressed.zip");
  });
  $("tk-cmp-save-all")?.addEventListener("click", () => {
    saveItemsToHyperDM(tk.cmpItems.map((x) => ({ filename: x.result.filename, data_url: x.result.data_url })), true);
  });
  wireDropzone("tk-cmp-dropzone", "tk-cmp-file-input", handleCompressFiles);

  // =========================================================================
  // WORKSPACE 4: HYPERGUARD ANTI-PEEK PRIVACY SHIELD + CAMERA AI
  // =========================================================================
  let guardPollId = null;

  function renderGuardStatus(data, isPolling = false) {
    if (!data || !data.config) return;
    const c = data.config;
    // Never overwrite editable form inputs during background polling or while user is typing!
    if (!isPolling) {
      $("guard-enabled").checked = !!c.enabled;
      if (document.activeElement !== $("guard-idle-sec")) $("guard-idle-sec").value = c.idle_seconds ?? 15;
      if (document.activeElement !== $("guard-cam-min")) $("guard-cam-min").value = c.camera_minutes ?? 5;
      if (document.activeElement !== $("guard-pin")) $("guard-pin").value = c.pin_code ?? "1234";
      $("guard-threshold").value = String(c.threshold ?? 0.72);
      $("guard-cam-on").checked = c.camera_enabled !== false;
      if ($("guard-night-glow")) $("guard-night-glow").checked = c.night_fill_light !== false;
      if ($("guard-liveness-3d")) $("guard-liveness-3d").checked = c.liveness_3d !== false;
      $("guard-auto-unlock").checked = c.auto_unlock_owner !== false;
      $("guard-red-alert").checked = c.red_alert !== false;
      $("guard-sound-alarm").checked = c.sound_alarm !== false;
      if ($("guard-precheck")) $("guard-precheck").checked = c.precheck_enabled !== false;
      if ($("guard-precheck-sec")) $("guard-precheck-sec").value = c.precheck_seconds ?? 3;
      if ($("guard-pause-media")) $("guard-pause-media").checked = c.pause_during_media !== false;
      $("guard-capture").checked = c.capture_intruder !== false;
      $("guard-unlock-input").checked = !!c.unlock_on_input;
      if ($("guard-voice-on")) $("guard-voice-on").checked = c.voice_unlock_enabled !== false;
      if ($("guard-voice-strict")) $("guard-voice-strict").checked = c.voice_require_speaker !== false;
      if ($("guard-voice-thresh")) $("guard-voice-thresh").value = String(c.voice_threshold ?? 0.78);
      if ($("guard-mic-select") && Array.isArray(data.mic_devices)) {
        const sel = $("guard-mic-select");
        const curVal = String(c.mic_index ?? -1);
        sel.innerHTML = data.mic_devices
          .map((d) => `<option value="${d.index}">${esc(d.name)}</option>`)
          .join("");
        sel.value = curVal;
      }
      if ($("guard-voice-q") && document.activeElement !== $("guard-voice-q")) {
        $("guard-voice-q").value = c.voice_question || "Hãy đọc câu mật mã bí mật bằng giọng của bạn";
      }
    }

    const vStat = $("guard-voice-status-lbl");
    const vPhrase = $("guard-voice-phrase-lbl");
    if (vStat && vPhrase) {
      if (data.voice_enrolled) {
        const f0Str = data.voice_f0_hz ? ` · Cao độ F0≈${data.voice_f0_hz}Hz` : "";
        vStat.textContent = `✅ Đã thu sinh trắc giọng chủ máy (${data.voice_samples} mẫu${f0Str})`;
        vStat.style.color = "#34d399";
        vPhrase.innerHTML = `Câu đọc đã nhận từ giọng bạn: <strong style="color:#f8fafc">"${esc(c.voice_answer || "")}"</strong>`;
        $("guard-voice-append")?.classList.remove("hidden");
        $("guard-voice-clear")?.classList.remove("hidden");
        if (data.voice_has_audio) $("guard-voice-play")?.classList.remove("hidden");
      } else {
        vStat.textContent = "⚠️ Chưa thu âm giọng mẫu chủ máy";
        vStat.style.color = "#fbbf24";
        vPhrase.innerHTML = `Bấm <strong>Thu âm Giọng mẫu (4s)</strong> rồi đọc câu mật mã của bạn vào Micro — hệ thống sẽ nhận diện cả <strong>chất giọng chủ máy</strong> lẫn <strong>câu đọc</strong>.`;
        $("guard-voice-append")?.classList.add("hidden");
        $("guard-voice-clear")?.classList.add("hidden");
        $("guard-voice-play")?.classList.add("hidden");
      }
    }

    const micBadge = $("guard-mic-badge");
    if (micBadge) {
      if (data.mic_available) {
        micBadge.textContent = `🎙️ Mic sẵn sàng (${data.mic_count})`;
        micBadge.className = "tk-tag clean";
      } else {
        micBadge.textContent = "⚠️ Chưa thấy Mic";
        micBadge.className = "tk-tag warn";
      }
    }

    const stepBox = $("guard-enroll-step");
    if (stepBox) {
      if (data.enroll_progress?.active) {
        stepBox.textContent = `${data.enroll_progress.instruction} • Đã thu ${data.enroll_progress.samples} mẫu 3D Ngày/Tối...`;
        stepBox.classList.remove("hidden");
      } else {
        stepBox.classList.add("hidden");
      }
    }

    $("guard-master-card")?.classList.toggle("active-guard", !!c.enabled);
    const pill = $("guard-state-pill");
    if (data.state === "alert") {
      pill.textContent = "🚨 CẢNH BÁO NGƯỜI LẠ";
      pill.className = "tk-tag ai";
    } else if (data.state === "precheck") {
      pill.textContent = `👁️ Đang quét nhẹ Camera (${c.precheck_seconds ?? 3}s)...`;
      pill.className = "tk-tag warn";
    } else if (data.state === "locked") {
      pill.textContent = "🔒 Đang che đen màn hình";
      pill.className = "tk-tag warn";
    } else if (c.enabled && data.media_paused) {
      pill.textContent = "🎬 Tạm hoãn (đang xem video)";
      pill.className = "tk-tag";
    } else if (c.enabled) {
      pill.textContent = "🛡️ Đang canh gác";
      pill.className = "tk-tag clean";
    } else {
      pill.textContent = "Đang tắt";
      pill.className = "tk-tag";
    }

    $("guard-idle-now").textContent = data.media_paused
      ? `🎬 ${data.media_reason || "Đang xem video/phim"} (không tự khóa)`
      : `${data.idle_seconds_now ?? 0}s / ${c.idle_seconds ?? 15}s`;

    const badge = $("guard-owner-badge");
    const img = $("guard-owner-img");
    const ph = $("guard-avatar-ph");
    const clrBtn = $("guard-btn-clear-owner");
    if (data.owner_enrolled) {
      const mode3d = data.owner_is_3d ? "3D Ngày/Đêm" : "Cơ bản";
      badge.textContent = `✅ Đã đăng ký ${mode3d} (${data.owner_samples} mẫu)`;
      badge.className = "tk-tag clean";
      clrBtn.classList.remove("hidden");
      if (data.owner_preview_url) {
        img.src = data.owner_preview_url;
        img.classList.remove("hidden");
        ph.classList.add("hidden");
      }
      $("guard-owner-desc").innerHTML = `Đã lưu hồ sơ sinh trắc <strong>${mode3d}</strong> cục bộ (${data.owner_samples} mẫu đa góc + nhân bản sáng/tối). Nhận diện chuẩn cả ban ngày lẫn bóng tối!`;
    } else {
      badge.textContent = "Chưa đăng ký";
      badge.className = "tk-tag warn";
      clrBtn.classList.add("hidden");
      img.classList.add("hidden");
      ph.classList.remove("hidden");
    }

    const evList = $("guard-events-list");
    const events = data.events || [];
    if (!events.length) {
      evList.innerHTML = `<div class="tk-queue-empty">Chưa có sự kiện nào. Khi phát hiện người lạ nhìn trộm, ảnh chụp và thời điểm sẽ hiện ngay tại đây.</div>`;
    } else {
      evList.innerHTML = events
        .map((ev) => {
          const snapHtml = ev.snapshot
            ? `<img class="guard-ev-snap" src="/api/guard/snapshot/${encodeURIComponent(ev.snapshot)}" alt="Intruder" title="Bấm xem ảnh lớn" onclick="window.open(this.src,'_blank')" />`
            : "";
          const scoreTxt = ev.score !== null && ev.score !== undefined ? ` • Độ khớp chủ máy: ${ev.score}%` : "";
          return `
            <div class="guard-ev-row ${ev.kind === "intruder" ? "intruder" : ""}">
              ${snapHtml}
              <div class="guard-ev-body">
                <div class="guard-ev-msg">${esc(ev.message)}</div>
                <div class="guard-ev-time">${esc(ev.time)}${scoreTxt}</div>
              </div>
            </div>`;
        })
        .join("");
    }
  }

  async function refreshGuardStatus(isPolling = false) {
    try {
      const r = await fetch("/api/guard/status");
      if (r.ok) renderGuardStatus(await r.json(), isPolling);
    } catch {}
  }

  async function saveGuardConfig(customSuccessMsg = null) {
    const rawPin = ($("guard-pin").value || "").trim();
    if (!rawPin) {
      tkToast("Mật khẩu / PIN không được để trống!", "error");
      $("guard-pin").focus();
      return;
    }
    const payload = {
      enabled: $("guard-enabled").checked,
      idle_seconds: Number($("guard-idle-sec").value) || 15,
      camera_minutes: Number($("guard-cam-min").value) || 5,
      pin_code: rawPin,
      threshold: Number($("guard-threshold").value) || 0.72,
      camera_enabled: $("guard-cam-on").checked,
      night_fill_light: $("guard-night-glow") ? $("guard-night-glow").checked : true,
      liveness_3d: $("guard-liveness-3d") ? $("guard-liveness-3d").checked : true,
      auto_unlock_owner: $("guard-auto-unlock").checked,
      red_alert: $("guard-red-alert").checked,
      sound_alarm: $("guard-sound-alarm").checked,
      precheck_enabled: $("guard-precheck") ? $("guard-precheck").checked : true,
      precheck_seconds: $("guard-precheck-sec") ? (Number($("guard-precheck-sec").value) || 3) : 3,
      pause_during_media: $("guard-pause-media") ? $("guard-pause-media").checked : true,
      capture_intruder: $("guard-capture").checked,
      unlock_on_input: $("guard-unlock-input").checked,
      voice_unlock_enabled: $("guard-voice-on") ? $("guard-voice-on").checked : true,
      voice_require_speaker: $("guard-voice-strict") ? $("guard-voice-strict").checked : true,
      voice_threshold: $("guard-voice-thresh") ? (Number($("guard-voice-thresh").value) || 0.78) : 0.78,
      mic_index: $("guard-mic-select") ? Number($("guard-mic-select").value) : -1,
      voice_question: ($("guard-voice-q")?.value || "").trim() || "Hãy đọc câu mật mã bí mật bằng giọng của bạn",
    };
    try {
      const r = await fetch("/api/guard/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (r.ok) {
        renderGuardStatus(await r.json(), false);
        tkToast(
          customSuccessMsg || (payload.enabled ? `🛡️ HyperGuard đang bật (tự đen sau ${payload.idle_seconds}s)!` : "Đã lưu cấu hình HyperGuard."),
          "success"
        );
      }
    } catch (e) {
      tkToast(`Lỗi lưu HyperGuard: ${e.message}`, "error");
    }
  }

  [
    "guard-enabled", "guard-idle-sec", "guard-cam-min", "guard-threshold",
    "guard-cam-on", "guard-night-glow", "guard-liveness-3d", "guard-auto-unlock", "guard-red-alert", "guard-sound-alarm",
    "guard-precheck", "guard-precheck-sec", "guard-pause-media", "guard-capture", "guard-unlock-input",
    "guard-voice-on", "guard-voice-strict", "guard-voice-thresh", "guard-mic-select",
  ].forEach((id) => $(id)?.addEventListener("change", () => saveGuardConfig()));

  // Encode Float32 mono PCM array -> 16kHz 16-bit PCM WAV base64 (with WebRTC AGC + Noise Suppression!)
  function encodeFloat32ToWavBase64(samples, inputRate) {
    const targetRate = 16000;
    let mono = samples;
    if (inputRate !== targetRate && samples.length > 0) {
      const ratio = inputRate / targetRate;
      const newLen = Math.max(1, Math.round(samples.length / ratio));
      const resampled = new Float32Array(newLen);
      for (let i = 0; i < newLen; i++) {
        const srcIdx = i * ratio;
        const i0 = Math.floor(srcIdx);
        const i1 = Math.min(samples.length - 1, i0 + 1);
        const frac = srcIdx - i0;
        resampled[i] = samples[i0] * (1 - frac) + samples[i1] * frac;
      }
      mono = resampled;
    }
    const buf = new ArrayBuffer(44 + mono.length * 2);
    const view = new DataView(buf);
    const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + mono.length * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, targetRate, true);
    view.setUint32(28, targetRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, mono.length * 2, true);
    let offset = 44;
    for (let i = 0; i < mono.length; i++) {
      const s = Math.max(-1, Math.min(1, mono[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      offset += 2;
    }
    const bytes = new Uint8Array(buf);
    let bin = "";
    const step = 0x8000;
    for (let i = 0; i < bytes.length; i += step) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + step));
    }
    return btoa(bin);
  }

  async function captureBrowserMicWav(durationSec = 4.0) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return null;
    const meterWrap = $("guard-mic-meter-wrap");
    const meterBar = $("guard-mic-meter-bar");
    const meterTxt = $("guard-mic-meter-txt");
    const meterDb = $("guard-mic-meter-db");
    let stream = null;
    let ctx = null;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      ctx = new AudioCtx();
      const src = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      const chunks = [];
      let totalLen = 0;
      const tStart = performance.now();
      const durMs = durationSec * 1000;

      if (meterWrap) meterWrap.classList.remove("hidden");
      return await new Promise((resolve) => {
        let finished = false;
        const finish = () => {
          if (finished) return;
          finished = true;
          try { proc.disconnect(); src.disconnect(); } catch {}
          try { stream.getTracks().forEach((t) => t.stop()); } catch {}
          const sr = ctx.sampleRate || 48000;
          try { ctx.close(); } catch {}
          if (meterWrap) meterWrap.classList.add("hidden");
          const merged = new Float32Array(totalLen);
          let pos = 0;
          for (const c of chunks) { merged.set(c, pos); pos += c.length; }
          resolve(totalLen > 1600 ? encodeFloat32ToWavBase64(merged, sr) : null);
        };
        proc.onaudioprocess = (ev) => {
          if (finished) return;
          const inp = ev.inputBuffer.getChannelData(0);
          const copy = new Float32Array(inp.length);
          copy.set(inp);
          chunks.push(copy);
          totalLen += copy.length;
          let sumSq = 0;
          for (let i = 0; i < copy.length; i++) sumSq += copy[i] * copy[i];
          const rms = Math.sqrt(sumSq / copy.length);
          const pct = Math.min(100, Math.max(4, Math.round(rms * 420)));
          const rem = Math.max(0, (durMs - (performance.now() - tStart)) / 1000);
          if (meterBar) meterBar.style.width = `${pct}%`;
          if (meterTxt) meterTxt.textContent = `🔴 Đang thu Micro WebRTC (còn ${rem.toFixed(1)}s) — Nói rõ câu mật mã!`;
          if (meterDb) meterDb.textContent = `${pct}%`;
          if (performance.now() - tStart >= durMs) finish();
        };
        src.connect(proc);
        proc.connect(ctx.destination);
        setTimeout(finish, durMs + 450);
      });
    } catch {
      if (meterWrap) meterWrap.classList.add("hidden");
      try { stream?.getTracks().forEach((t) => t.stop()); } catch {}
      try { ctx?.close(); } catch {}
      return null;
    }
  }

  $("guard-voice-save")?.addEventListener("click", () => saveGuardConfig("✅ Đã lưu câu hỏi nhắc mở khóa giọng nói!"));
  async function runEnrollVoice(append = false) {
    const btn = append ? $("guard-voice-append") : $("guard-voice-enroll");
    const out = $("guard-voice-test-res");
    const origTxt = btn?.textContent || "";
    if (btn) {
      btn.disabled = true;
      btn.textContent = "🔴 Đang thu Micro (4s)... NÓI NGAY!";
    }
    if (out) out.innerHTML = `<span style="color:#38bdf8;font-weight:700">🎙️ Đang thu âm Micro 4 giây (tự lọc ồn & khuếch đại AGC) — Hãy đọc to, rõ câu mật mã!</span>`;
    tkToast("🔴 Đang thu âm Micro 4 giây — đọc câu mật mã ngay!", "info");
    try {
      const audioB64 = await captureBrowserMicWav(4.0);
      if (btn) btn.textContent = "⏳ Đang phân tích sinh trắc giọng & nhận diện chữ...";
      const r = await fetch("/api/guard/enroll-voice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ append, audio_b64: audioB64 || "" }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Không thu âm được giọng mẫu");
      if (d.status) renderGuardStatus(d.status, false);
      const srcTag = d.source === "browser_webrtc" ? "WebRTC lọc ồn" : `WinMM + AGC ${d.gain_applied || 1}x`;
      if (out) {
        out.innerHTML = `<span style="color:#34d399;font-weight:700">✅ Đã lưu sinh trắc giọng chủ máy (${d.samples} mẫu · F0≈${d.f0_hz}Hz · ${srcTag}) • Câu đã nhận: "${esc(d.saved_phrase)}"</span>`;
      }
      tkToast(`✅ Đã thu mẫu giọng chủ máy ("${d.saved_phrase}")!`, "success");
    } catch (err) {
      if (out) out.innerHTML = `<span style="color:#f87171">❌ ${esc(err.message)}</span>`;
      tkToast(err.message, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = origTxt;
      }
    }
  }
  $("guard-voice-enroll")?.addEventListener("click", () => runEnrollVoice(false));
  $("guard-voice-append")?.addEventListener("click", () => runEnrollVoice(true));
  $("guard-voice-clear")?.addEventListener("click", async () => {
    const r = await fetch("/api/guard/clear-voice", { method: "POST" });
    if (r.ok) {
      renderGuardStatus(await r.json(), false);
      $("guard-voice-audio")?.classList.add("hidden");
      tkToast("Đã xóa mẫu sinh trắc giọng nói.", "info");
    }
  });
  $("guard-voice-play")?.addEventListener("click", () => {
    const ap = $("guard-voice-audio");
    if (!ap) return;
    ap.src = `/api/guard/voice-sample?t=${Date.now()}`;
    ap.classList.remove("hidden");
    ap.play().catch(() => {});
  });
  $("guard-voice-test")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    const out = $("guard-voice-test-res");
    btn.disabled = true;
    btn.textContent = "🎙️ Đang nghe Micro (4s)... Hãy đọc câu mật mã!";
    if (out) out.innerHTML = `<span style="color:#38bdf8">🎙️ Đang thu âm 4 giây (tự lọc ồn & AGC) để kiểm tra CHẤT GIỌNG + CÂU ĐỌC...</span>`;
    try {
      const audioB64 = await captureBrowserMicWav(4.0);
      btn.textContent = "⏳ Đang đối chiếu sinh trắc giọng nói...";
      const r = await fetch("/api/guard/test-voice", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ audio_b64: audioB64 || "" }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Không thu được Micro");
      const vTxt = d.voice_similarity !== null && d.voice_similarity !== undefined
        ? ` • Chất giọng chủ máy: <strong>${d.voice_similarity}%</strong> (ngưỡng ${d.voice_threshold}%)`
        : "";
      if (out) {
        if (d.matched) {
          out.innerHTML = `<span style="color:#34d399;font-weight:700">✅ XÁC THỰC THÀNH CÔNG! Câu đọc: ${d.similarity}% ("${esc(d.spoken)}")${vTxt}</span>`;
        } else if (d.reason === "wrong_speaker") {
          out.innerHTML = `<span style="color:#f87171;font-weight:700">🚨 TỪ CHỐI: Đúng câu đọc ("${esc(d.spoken)}") nhưng KHÔNG PHẢI GIỌNG CHỦ MÁY${vTxt}!</span>`;
        } else {
          out.innerHTML = `<span style="color:#f87171;font-weight:700">❌ Chưa khớp! Nghe được: "${esc(d.spoken || "(im lặng)")}" (Câu: ${d.similarity}%)${vTxt}</span>`;
        }
      }
      tkToast(d.matched ? "✅ Khớp cả Chất giọng & Câu đọc!" : "Chưa khớp sinh trắc giọng nói", d.matched ? "success" : "error");
    } catch (err) {
      if (out) out.textContent = `❌ ${err.message}`;
      tkToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "🎤 Thử mở khóa (Kiểm tra Giọng + Câu đọc 4s)";
    }
  });

  $("guard-pin-save")?.addEventListener("click", () => saveGuardConfig("✅ Đã đổi mật khẩu / PIN mở khóa riêng thành công!"));
  $("guard-pin")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      saveGuardConfig("✅ Đã đổi mật khẩu / PIN mở khóa riêng thành công!");
    }
  });
  $("guard-pin-eye")?.addEventListener("click", () => {
    const inp = $("guard-pin");
    if (!inp) return;
    inp.type = inp.type === "password" ? "text" : "password";
  });

  $("guard-btn-enroll")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "⏳ Đang quét Video 3D (4 góc · ~10 giây)...";
    tkToast("🎥 Hãy xoay nhẹ đầu theo hướng dẫn: Thẳng → Trái → Phải → Ngẩng/Cúi!");
    const fastPoll = setInterval(() => refreshGuardStatus(true), 450);
    try {
      const r = await fetch("/api/guard/enroll", { method: "POST" });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "Không đăng ký được");
      renderGuardStatus(data);
      tkToast(`✅ Đã lưu khuôn mặt 3D Ngày/Đêm (${data.owner_samples} mẫu)!`, "success");
    } catch (err) {
      tkToast(err.message, "error");
    } finally {
      clearInterval(fastPoll);
      btn.disabled = false;
      btn.textContent = "🎥 Quét Video 3D (Đa góc · Ngày/Tối)";
    }
  });

  $("guard-btn-testcam")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "⏳ Đang quét 3D...";
    try {
      const r = await fetch("/api/guard/test-camera", { method: "POST" });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || "Không mở được camera");
      const box = $("guard-test-result");
      $("guard-test-img").src = data.preview_url;
      const lightInfo = data.light_label ? ` • ${data.light_label} (Luma: ${data.luma})` : "";
      const poseInfo = data.pose ? ` • Góc 3D: ${data.pose}` : "";
      $("guard-test-msg").textContent =
        (data.status === "owner"
          ? `✅ NHẬN DIỆN 3D ĐÚNG CHỦ MÁY (${data.score}% ≥ ${data.threshold}%)`
          : data.status === "stranger"
          ? `🚨 PHÁT HIỆN NGƯỜI LẠ (${data.score}% < ${data.threshold}%) — Sẽ hú còi & báo đỏ khi khóa!`
          : data.status === "unregistered"
          ? `⚠️ Đã thấy khuôn mặt nhưng bạn chưa bấm Quét Video 3D chủ máy.`
          : "Không phát hiện khuôn mặt trước camera.") + poseInfo + lightInfo;
      box.classList.remove("hidden");
    } catch (err) {
      tkToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "📷 Thử nhận diện Ngày/Đêm";
    }
  });

  $("guard-btn-clear-owner")?.addEventListener("click", async () => {
    const r = await fetch("/api/guard/clear-owner", { method: "POST" });
    if (r.ok) {
      renderGuardStatus(await r.json());
      tkToast("Đã xóa dữ liệu khuôn mặt chủ máy.", "info");
    }
  });

  $("guard-lock-now")?.addEventListener("click", async () => {
    tkToast("🔒 Đang bật màn hình đen chống nhìn trộm & kích hoạt Camera...");
    const r = await fetch("/api/guard/lock-now", { method: "POST" });
    if (r.ok) renderGuardStatus(await r.json());
  });

  $("guard-clear-events")?.addEventListener("click", async () => {
    const r = await fetch("/api/guard/clear-events", { method: "POST" });
    if (r.ok) {
      renderGuardStatus(await r.json());
      tkToast("Đã xóa sạch nhật ký cảnh báo.", "info");
    }
  });

  guardPollId = setInterval(() => {
    if (tk.open && tk.activeTab === "guard") refreshGuardStatus(true);
  }, 1500);

  // =========================================================================
  // WORKSPACE 5: HYPERTRANSLATE & VIDEO DUBBING STUDIO
  // =========================================================================
  let trLangsLoaded = false;
  let lastTtsDataUrl = "";

  async function initTranslateLanguages() {
    if (trLangsLoaded) return;
    try {
      const r = await fetch("/api/translate/languages");
      if (!r.ok) return;
      const d = await r.json();
      const langs = d.languages || [];
      const dev = d.device || {};
      const devLabel = dev.device_lang_name ? `📱 Tự động theo thiết bị (${dev.device_lang_name})` : "📱 Tự động theo thiết bị";
      const srcSel = $("tr-src-lang");
      const tgtSel = $("tr-tgt-lang");
      srcSel.innerHTML = `<option value="auto" selected>Tự nhận diện (100+ ngôn ngữ)</option>` +
        langs.map((l) => `<option value="${l.code}">${esc(l.name)} — ${esc(l.native)}</option>`).join("");
      tgtSel.innerHTML = `<option value="device" selected>${esc(devLabel)}</option>` +
        langs.map((l) => `<option value="${l.code}">${esc(l.name)} — ${esc(l.native)}</option>`).join("");
      if (dev.device_lang_name && $("tr-detected-pill")) {
        $("tr-detected-pill").textContent = `📱 Thiết bị: ${dev.device_lang_name}${dev.asr_available ? " • Whisper AI" : ""}`;
      }
      trLangsLoaded = true;
      loadStudioLlmConfig();
    } catch {}
  }

  async function loadStudioLlmConfig() {
    try {
      const r = await fetch("/api/translate/llm-config");
      if (!r.ok) return;
      const d = await r.json();
      const c = d.config || {};
      if ($("tr-llm-enabled")) $("tr-llm-enabled").checked = !!c.enabled;
      if ($("tr-llm-provider")) $("tr-llm-provider").value = c.provider || "ollama";
      if ($("tr-llm-model")) $("tr-llm-model").value = c.model || "qwen2.5:7b";
      if ($("tr-llm-base")) $("tr-llm-base").value = c.api_base || "http://127.0.0.1:11434/v1";
      if ($("tr-llm-key")) $("tr-llm-key").value = c.api_key || "";
      if ($("tr-style") && c.default_style) $("tr-style").value = c.default_style;
    } catch {}
  }

  function collectStudioLlmPayload() {
    return {
      enabled: !!$("tr-llm-enabled")?.checked,
      provider: $("tr-llm-provider")?.value || "ollama",
      model: ($("tr-llm-model")?.value || "").trim(),
      api_base: ($("tr-llm-base")?.value || "").trim(),
      api_key: ($("tr-llm-key")?.value || "").trim(),
      default_style: $("tr-style")?.value || "auto",
    };
  }

  $("tr-llm-save")?.addEventListener("click", async () => {
    try {
      const r = await fetch("/api/translate/llm-config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectStudioLlmPayload()),
      });
      if (r.ok) {
        $("tr-llm-status").textContent = "✅ Đã lưu cấu hình dịch ngữ cảnh LLM!";
        tkToast("✅ Đã lưu cấu hình LLM dịch ngữ cảnh!", "success");
      }
    } catch (e) {
      tkToast(e.message, "error");
    }
  });

  $("tr-llm-test")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    $("tr-llm-status").textContent = "⏳ Đang gửi câu mẫu kiểm tra kết nối LLM...";
    try {
      const r = await fetch("/api/translate/llm-test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(collectStudioLlmPayload()),
      });
      const d = await r.json();
      if (d.ok) {
        $("tr-llm-status").textContent = `✅ Kết nối thành công (${d.provider}/${d.model}): "${d.sample_translated}"`;
        tkToast("✅ Kết nối LLM thành công!", "success");
      } else {
        $("tr-llm-status").textContent = `❌ ${d.error || "Chưa kết nối được"}`;
      }
    } catch (err) {
      $("tr-llm-status").textContent = `❌ ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  });

  async function runStudioTranslate() {
    const text = ($("tr-input").value || "").trim();
    if (!text) return tkToast("Hãy nhập nội dung cần dịch.", "error");
    try {
      const r = await fetch("/api/translate/text", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          source_lang: $("tr-src-lang").value,
          target_lang: $("tr-tgt-lang").value,
          style: $("tr-style")?.value || "auto",
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Lỗi dịch");
      $("tr-output").value = d.translated;
      $("tr-detected-pill").textContent = `${d.detected_name} → ${d.target_name}`;
      $("tr-detected-pill").className = "tk-tag clean";
      return d;
    } catch (e) {
      tkToast(e.message, "error");
      return null;
    }
  }

  async function runStudioSpeak(textOverride = null, langOverride = null) {
    let text = textOverride || ($("tr-output").value || "").trim();
    if (!text) {
      const tr = await runStudioTranslate();
      if (!tr) return;
      text = tr.translated;
    }
    const lang = langOverride || $("tr-tgt-lang").value || "device";
    const gRaw = $("tr-gender")?.value || "vieneu:Trúc Ly";
    const isVieneu = gRaw.startsWith("vieneu:");
    const voiceName = isVieneu ? gRaw.slice(7) : "";
    const gender = isVieneu ? (["Hải Đăng", "Adam", "Quang Sơn", "Thiện Minh"].includes(voiceName) ? "male" : "female") : gRaw;
    tkToast(isVieneu ? `🦜 Đang tạo giọng Việt bản xứ 48kHz (${voiceName})...` : "🔊 Đang tổng hợp giọng đọc Neural...");
    try {
      const r = await fetch("/api/translate/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, lang, gender, engine: isVieneu ? "auto" : "edge", voice_name: voiceName }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Lỗi tạo giọng đọc");
      lastTtsDataUrl = d.audio_data_url;
      const ap = $("tr-audio-player");
      ap.src = d.audio_data_url;
      ap.classList.remove("hidden");
      ap.play().catch(() => {});
      tkToast(`🔊 Đang đọc bằng giọng ${d.voice}`, "success");
    } catch (e) {
      tkToast(e.message, "error");
    }
  }

  $("tr-btn-go")?.addEventListener("click", runStudioTranslate);
  $("tr-btn-speak")?.addEventListener("click", () => runStudioSpeak());
  $("tr-btn-dl-mp3")?.addEventListener("click", async () => {
    if (!lastTtsDataUrl) await runStudioSpeak();
    if (lastTtsDataUrl) triggerDownload(lastTtsDataUrl, `HyperTranslate_${$("tr-tgt-lang").value || "vi"}.mp3`);
  });

  $("tr-btn-captions")?.addEventListener("click", async (e) => {
    const url = ($("tr-vid-url").value || "").trim();
    if (!url) return tkToast("Hãy dán đường link video!", "error");
    const btn = e.currentTarget;
    btn.disabled = true;
    $("tr-vid-status").textContent = "⏳ Đang trích xuất phụ đề hoặc tự nhận diện âm thanh video (Whisper AI)...";
    try {
      const r = await fetch("/api/translate/video-captions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, target_lang: $("tr-tgt-lang").value || "device", style: $("tr-style")?.value || "auto" }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Không trích được phụ đề/âm thanh");
      const modeTxt = d.mode === "whisper_asr" ? "🎙️ Nhận diện từ âm thanh Video (Whisper AI)" : "📝 Phụ đề gốc";
      $("tr-vid-status").textContent = `✅ ${modeTxt}: ${d.count} câu (${d.source_name || d.source_lang} → ${d.target_name}) — "${d.title}"`;
      $("tr-cues-title").textContent = `Phụ đề song ngữ (${d.count} dòng)`;
      const list = $("tr-cues-list");
      list.innerHTML = (d.cues || [])
        .map(
          (c, i) => `
          <div class="tk-q-item" style="grid-template-columns:1fr auto">
            <div class="tk-q-meta">
              <div class="tk-q-sub">${c.start}s → ${c.end}s • ${esc(c.orig)}</div>
              <div class="tk-q-name" style="white-space:normal">${esc(c.translated)}</div>
            </div>
            <button class="btn" style="padding:4px 8px;font-size:11px" data-cue-spk="${i}">🔊</button>
          </div>`
        )
        .join("");
      list.querySelectorAll("[data-cue-spk]").forEach((b) => {
        b.addEventListener("click", () => {
          const cue = d.cues[Number(b.dataset.cueSpk)];
          if (cue) runStudioSpeak(cue.translated, d.target_lang);
        });
      });
    } catch (err) {
      $("tr-vid-status").textContent = `❌ ${err.message}`;
      tkToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  $("tr-btn-dub")?.addEventListener("click", async (e) => {
    const url = ($("tr-vid-url").value || "").trim();
    if (!url) return tkToast("Hãy dán đường link video cần lồng tiếng!", "error");
    const btn = e.currentTarget;
    btn.disabled = true;
    const preserveBgm = $("tr-dub-bgm") ? $("tr-dub-bgm").checked : true;
    const cloneVoice = $("tr-dub-clone") ? $("tr-dub-clone").checked : false;
    const gRaw = $("tr-gender")?.value || "vieneu:Trúc Ly";
    const effGender = gRaw.startsWith("vieneu:")
      ? (["Hải Đăng", "Adam", "Quang Sơn", "Thiện Minh"].includes(gRaw.slice(7)) ? "male" : "female")
      : gRaw;
    $("tr-vid-status").textContent = cloneVoice
      ? "🧬 Đang tải video, trích 5s giọng nhân vật gốc để nhân bản VieNeu 48kHz, giữ nhạc nền & ghép MP4..."
      : "⏳ Đang tải video, dịch ngữ cảnh, tách nhạc nền động, lồng giọng Việt 48kHz & ghép MP4...";
    try {
      const r = await fetch("/api/translate/dub-video", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          target_lang: $("tr-tgt-lang").value || "device",
          gender: effGender,
          style: $("tr-style")?.value || "auto",
          preserve_bgm: preserveBgm,
          clone_video_voice: cloneVoice,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Lỗi lồng tiếng video");
      const extraTag = [
        d.cloned_voice ? "🧬 Clone giọng nhân vật" : "🦜 Giọng Việt 48kHz",
        d.preserve_bgm ? "🎼 Giữ nhạc nền" : "",
        d.skipped_music_cues > 0 ? `🎵 Bỏ qua ${d.skipped_music_cues} đoạn hát` : "",
      ].filter(Boolean).join(" • ");
      $("tr-vid-status").textContent = `✅ Hoàn tất! "${d.filename}" (${fmtBytes(d.size)}, ${d.cues_dubbed} câu • ${extraTag})`;
      if (d.filepath) showSavedPathBanner(d.filepath);
      tkToast(`🎬 Đã xuất Video Lồng Tiếng: ${d.filename}`, "success");
      fetch("/api/toolkit/open-folder", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filepath: d.filepath }),
      }).catch(() => {});
    } catch (err) {
      $("tr-vid-status").textContent = `❌ ${err.message}`;
      tkToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  // =========================================================================
  // WORKSPACE 6: URL SHORTENER PRO (UTM + CUSTOM ALIAS + SEEDING + QR)
  // =========================================================================
  const SH_UTM_KEY = "hyperdm_shortener_utm_v1";
  let shMode = "single"; // "single" | "batch"
  let shLastSingle = null;
  let shLastBatch = null;
  let shInitialized = false;

  function loadSavedUtmPrefs() {
    try {
      const saved = JSON.parse(localStorage.getItem(SH_UTM_KEY) || "{}");
      if (saved.utm_source && $("sh-utm-source")) $("sh-utm-source").value = saved.utm_source;
      if (saved.utm_medium && $("sh-utm-medium")) $("sh-utm-medium").value = saved.utm_medium;
      if (saved.utm_campaign && $("sh-utm-campaign")) $("sh-utm-campaign").value = saved.utm_campaign;
      if (saved.utm_term && $("sh-utm-term")) $("sh-utm-term").value = saved.utm_term;
      syncUtmChipHighlights();
    } catch {}
  }

  function saveUtmPrefs() {
    try {
      localStorage.setItem(
        SH_UTM_KEY,
        JSON.stringify({
          utm_source: ($("sh-utm-source")?.value || "").trim(),
          utm_medium: ($("sh-utm-medium")?.value || "").trim(),
          utm_campaign: ($("sh-utm-campaign")?.value || "").trim(),
          utm_term: ($("sh-utm-term")?.value || "").trim(),
        })
      );
    } catch {}
  }

  function syncUtmChipHighlights() {
    const src = ($("sh-utm-source")?.value || "").trim().toLowerCase();
    const med = ($("sh-utm-medium")?.value || "").trim().toLowerCase();
    document.querySelectorAll("#sh-src-chips [data-utm-src]").forEach((b) => {
      b.classList.toggle("btn-primary", b.dataset.utmSrc === src);
    });
    document.querySelectorAll("#sh-med-chips [data-utm-med]").forEach((b) => {
      b.classList.toggle("btn-primary", b.dataset.utmMed === med);
    });
  }

  function updateShortenerPreview() {
    const prev = $("sh-preview-url");
    if (!prev) return;
    let raw = ($("sh-url")?.value || "").trim();
    if (!raw) {
      prev.textContent = "Nhập link đích ở trên...";
      return;
    }
    if (!/^https?:\/\//i.test(raw)) raw = "https://" + raw;
    try {
      const u = new URL(raw);
      const pairs = [
        ["utm_source", ($("sh-utm-source")?.value || "").trim()],
        ["utm_medium", ($("sh-utm-medium")?.value || "").trim()],
        ["utm_campaign", ($("sh-utm-campaign")?.value || "").trim()],
        ["utm_content", shMode === "single" ? ($("sh-utm-content")?.value || "").trim() : "{dong_seeding}"],
        ["utm_term", ($("sh-utm-term")?.value || "").trim()],
      ];
      pairs.forEach(([k, v]) => {
        if (v) u.searchParams.set(k, v);
      });
      prev.textContent = u.toString();
    } catch {
      prev.textContent = raw;
    }
  }

  function setShortenerMode(mode) {
    shMode = mode;
    $("sh-mode-single")?.classList.toggle("btn-primary", mode === "single");
    $("sh-mode-batch")?.classList.toggle("btn-primary", mode === "batch");
    $("sh-single-opts")?.classList.toggle("hidden", mode !== "single");
    $("sh-batch-opts")?.classList.toggle("hidden", mode !== "batch");
    $("sh-utm-content-wrap")?.classList.toggle("hidden", mode !== "single");
    const goBtn = $("sh-btn-go");
    if (goBtn) goBtn.textContent = mode === "batch" ? "⚡ Rút gọn hàng loạt (Seeding)" : "⚡ Rút gọn link ngay";
    updateShortenerPreview();
  }

  async function renderShortenerHistory() {
    try {
      const r = await fetch("/api/shortener/history");
      if (!r.ok) return;
      const d = await r.json();
      const items = d.items || [];
      const title = $("sh-hist-title");
      const list = $("sh-hist-list");
      if (title) title.textContent = `Link đã tạo trên máy này (${items.length})`;
      if (!list) return;
      if (!items.length) {
        list.innerHTML = `<div class="tk-queue-empty">Chưa có link rút gọn nào.</div>`;
        return;
      }
      list.innerHTML = items
        .map(
          (it) => `
          <div class="tk-q-item" style="grid-template-columns:1fr auto">
            <div class="tk-q-meta">
              <div class="tk-q-name" style="color:#38bdf8">${esc(it.short_url)} <span style="font-size:10.5px;color:#64748b;font-weight:400">(${esc(it.provider || "")} · ${esc(it.created_at || "")})</span></div>
              <div class="tk-q-sub" title="${esc(it.target_url)}">${esc(it.target_url)}</div>
            </div>
            <div style="display:flex;gap:4px">
              <button class="btn" style="padding:4px 7px;font-size:11px" data-sh-copy="${esc(it.short_url)}" title="Sao chép">📋</button>
              <button class="btn" style="padding:4px 7px;font-size:11px" data-sh-qr="${esc(it.short_url)}" title="Tạo mã QR tùy chỉnh">📱</button>
              <button class="btn" style="padding:4px 7px;font-size:11px" data-sh-del="${esc(it.id)}" title="Xóa">✕</button>
            </div>
          </div>`
        )
        .join("");

      list.querySelectorAll("[data-sh-copy]").forEach((b) => {
        b.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(b.dataset.shCopy);
            tkToast(`📋 Đã sao chép: ${b.dataset.shCopy}`, "success");
          } catch {}
        });
      });
      list.querySelectorAll("[data-sh-qr]").forEach((b) => {
        b.addEventListener("click", () => {
          jumpShortUrlToQrStudio(b.dataset.shQr);
        });
      });
      list.querySelectorAll("[data-sh-del]").forEach((b) => {
        b.addEventListener("click", async () => {
          await fetch(`/api/shortener/history/${encodeURIComponent(b.dataset.shDel)}`, { method: "DELETE" });
          renderShortenerHistory();
        });
      });
    } catch {}
  }

  function jumpShortUrlToQrStudio(shortUrl) {
    tk.qrType = "url";
    switchTab("qr");
    document.querySelectorAll("#tk-qr-types [data-qr-type]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.qrType === "url");
    });
    renderQrFields();
    const urlInp = document.querySelector('#tk-qr-fields [data-qr-field="url"]');
    if (urlInp) {
      urlInp.value = shortUrl;
      scheduleQrGenerate(20);
    }
    tkToast("🎨 Đã nạp link ngắn sang Trình tạo mã QR — bạn có thể đổi màu, chèn logo tùy ý!", "success");
  }

  function initShortenerWorkspace() {
    if (!shInitialized) {
      shInitialized = true;
      loadSavedUtmPrefs();
      $("sh-mode-single")?.addEventListener("click", () => setShortenerMode("single"));
      $("sh-mode-batch")?.addEventListener("click", () => setShortenerMode("batch"));

      document.querySelectorAll("#sh-src-chips [data-utm-src]").forEach((b) => {
        b.addEventListener("click", () => {
          const inp = $("sh-utm-source");
          if (!inp) return;
          inp.value = inp.value.trim().toLowerCase() === b.dataset.utmSrc ? "" : b.dataset.utmSrc;
          syncUtmChipHighlights();
          saveUtmPrefs();
          updateShortenerPreview();
        });
      });
      document.querySelectorAll("#sh-med-chips [data-utm-med]").forEach((b) => {
        b.addEventListener("click", () => {
          const inp = $("sh-utm-medium");
          if (!inp) return;
          inp.value = inp.value.trim().toLowerCase() === b.dataset.utmMed ? "" : b.dataset.utmMed;
          syncUtmChipHighlights();
          saveUtmPrefs();
          updateShortenerPreview();
        });
      });

      ["sh-url", "sh-utm-source", "sh-utm-medium", "sh-utm-campaign", "sh-utm-content", "sh-utm-term"].forEach((id) => {
        $(id)?.addEventListener("input", () => {
          syncUtmChipHighlights();
          saveUtmPrefs();
          updateShortenerPreview();
        });
      });

      $("sh-btn-reset")?.addEventListener("click", () => {
        ["sh-url", "sh-alias", "sh-utm-content", "sh-batch-lines"].forEach((id) => {
          if ($(id)) $(id).value = "";
        });
        updateShortenerPreview();
      });

      $("sh-btn-go")?.addEventListener("click", async (e) => {
        const btn = e.currentTarget;
        const url = ($("sh-url")?.value || "").trim();
        const provider = $("sh-provider")?.value || "auto";
        const utm_source = ($("sh-utm-source")?.value || "").trim();
        const utm_medium = ($("sh-utm-medium")?.value || "").trim();
        const utm_campaign = ($("sh-utm-campaign")?.value || "").trim();
        const utm_content = ($("sh-utm-content")?.value || "").trim();
        const utm_term = ($("sh-utm-term")?.value || "").trim();
        saveUtmPrefs();

        btn.disabled = true;
        btn.textContent = "⏳ Đang rút gọn link...";
        $("sh-res-err")?.classList.add("hidden");
        try {
          if (shMode === "batch") {
            const lines = ($("sh-batch-lines")?.value || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
            if (!lines.length) throw new Error("Hãy nhập ít nhất 1 dòng nơi đăng hoặc URL!");
            const r = await fetch("/api/shortener/batch", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ url, lines, provider, utm_source, utm_medium, utm_campaign, utm_term }),
            });
            const d = await r.json();
            if (!r.ok) throw new Error(d.detail || "Lỗi rút gọn hàng loạt");
            shLastBatch = d;
            $("sh-res-empty")?.classList.add("hidden");
            $("sh-res-single")?.classList.add("hidden");
            const bWrap = $("sh-res-batch");
            bWrap?.classList.remove("hidden");
            $("sh-res-prov").textContent = `${d.count}/${d.total} link OK`;
            $("sh-batch-summary").textContent = `✅ Đã tạo xong ${d.count}/${d.total} link seeding!`;
            $("sh-batch-list").innerHTML = (d.items || [])
              .map((it) =>
                it.ok
                  ? `<div class="tk-q-item" style="grid-template-columns:1fr auto">
                      <div class="tk-q-meta">
                        <div class="tk-q-name" style="color:#38bdf8">${esc(it.short_url)}</div>
                        <div class="tk-q-sub">📌 ${esc(it.label)}</div>
                      </div>
                      <button class="btn" style="padding:4px 7px;font-size:11px" data-bcopy="${esc(it.short_url)}">📋</button>
                    </div>`
                  : `<div class="tk-q-item" style="grid-template-columns:1fr"><div class="tk-q-sub" style="color:#f87171">❌ ${esc(it.label)}: ${esc(it.error)}</div></div>`
              )
              .join("");
            $("sh-batch-list").querySelectorAll("[data-bcopy]").forEach((b) => {
              b.addEventListener("click", async () => {
                await navigator.clipboard.writeText(b.dataset.bcopy).catch(() => {});
                tkToast(`📋 Đã sao chép: ${b.dataset.bcopy}`, "success");
              });
            });
            tkToast(`✅ Đã rút gọn xong ${d.count} link seeding!`, "success");
          } else {
            if (!url) throw new Error("Vui lòng nhập Link đích cần rút gọn!");
            const r = await fetch("/api/shortener/shorten", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                url,
                custom_alias: ($("sh-alias")?.value || "").trim(),
                provider,
                utm_source,
                utm_medium,
                utm_campaign,
                utm_content,
                utm_term,
                include_qr: true,
              }),
            });
            const d = await r.json();
            if (!r.ok) throw new Error(d.detail || "Không thể rút gọn link");
            shLastSingle = d;
            $("sh-res-empty")?.classList.add("hidden");
            $("sh-res-batch")?.classList.add("hidden");
            $("sh-res-single")?.classList.remove("hidden");
            $("sh-res-prov").textContent = d.provider || "OK";
            const a = $("sh-res-link");
            a.textContent = d.short_url;
            a.href = d.short_url;
            $("sh-res-target").textContent = `→ ${d.target_url}`;
            if (d.qr_data_url) {
              $("sh-res-qr-img").src = d.qr_data_url;
              $("sh-res-qr-img").style.display = "block";
            } else {
              $("sh-res-qr-img").style.display = "none";
            }
            try { await navigator.clipboard.writeText(d.short_url); } catch {}
            tkToast(`🔗 Đã rút gọn & tự sao chép: ${d.short_url}`, "success");
          }
          renderShortenerHistory();
        } catch (err) {
          const errEl = $("sh-res-err");
          if (errEl) {
            errEl.textContent = `❌ ${err.message}`;
            errEl.classList.remove("hidden");
          }
          tkToast(err.message, "error");
        } finally {
          btn.disabled = false;
          setShortenerMode(shMode);
        }
      });

      $("sh-res-copy")?.addEventListener("click", async () => {
        if (!shLastSingle?.short_url) return;
        await navigator.clipboard.writeText(shLastSingle.short_url).catch(() => {});
        tkToast(`📋 Đã sao chép: ${shLastSingle.short_url}`, "success");
      });
      $("sh-res-qr-dl")?.addEventListener("click", () => {
        if (shLastSingle?.qr_data_url) triggerDownload(shLastSingle.qr_data_url, `QR_${shLastSingle.id || "shortlink"}.png`);
      });
      $("sh-res-qr-custom")?.addEventListener("click", () => {
        if (shLastSingle?.short_url) jumpShortUrlToQrStudio(shLastSingle.short_url);
      });
      $("sh-batch-copy-all")?.addEventListener("click", async () => {
        if (!shLastBatch?.items) return;
        const txt = shLastBatch.items.filter((x) => x.ok).map((x) => `${x.label}\t${x.short_url}`).join("\n");
        await navigator.clipboard.writeText(txt).catch(() => {});
        tkToast("📋 Đã sao chép toàn bộ bảng link seeding (dán thẳng vào Google Sheets)!", "success");
      });
      $("sh-batch-csv")?.addEventListener("click", () => {
        if (!shLastBatch?.csv) return;
        const blob = new Blob([shLastBatch.csv], { type: "text/csv;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "HyperDM-Seeding-Links.csv";
        a.click();
      });
      $("sh-hist-csv")?.addEventListener("click", () => {
        window.open("/api/shortener/export-csv", "_blank");
      });
      $("sh-hist-clear")?.addEventListener("click", async () => {
        await fetch("/api/shortener/clear", { method: "POST" });
        renderShortenerHistory();
        tkToast("Đã xóa lịch sử link rút gọn.", "info");
      });
    }
    updateShortenerPreview();
    renderShortenerHistory();
  }

  // =========================================================================
  // WORKSPACE 7: HYPERCLEAN — PC JUNK CLEANER + 3 MODES + DATE/TIME RECOVERY
  // =========================================================================
  let clInitialized = false;
  let clSubMode = "scan"; // scan | deep | auto | schedule | recovery
  let clLastScan = null;
  let clLastDeep = null;
  let clActiveAppId = "";
  let clDeepSelectedBuckets = new Set();
  let clDeepSelectedFileIds = new Set();
  let clAppRules = [];
  let clSelectedDrives = new Set();
  let clSelectedFileIds = new Set();
  let clRecSelectedIds = new Set();
  let clLastRecItems = [];

  function setCleanerSubView(sub) {
    clSubMode = sub;
    document.querySelectorAll("#cl-subtabs [data-cl-sub]").forEach((b) => {
      b.classList.toggle("btn-primary", b.dataset.clSub === sub);
    });
    ["scan", "deep", "auto", "schedule", "recovery"].forEach((k) => {
      $(`cl-view-${k}`)?.classList.toggle("hidden", k !== sub);
    });
    if (sub === "recovery") searchCleanerRecovery();
    if (sub === "deep" && !clLastDeep) runDeepAppsScan();
  }

  function renderCleanerDrives(drives, driveJunkMap = null) {
    const bar = $("cl-drives-bar");
    if (!bar) return;
    if (!clSelectedDrives.size && drives?.length) {
      drives.forEach((d) => clSelectedDrives.add(d.drive));
    }
    bar.innerHTML = (drives || [])
      .map((d) => {
        const checked = clSelectedDrives.has(d.drive) ? "checked" : "";
        const barCol = d.used_pct >= 88 ? "#ef4444" : d.used_pct >= 72 ? "#f59e0b" : "#10b981";
        const jInfo = driveJunkMap?.[d.drive];
        const jTag = jInfo && jInfo.total_bytes > 0 ? `<span style="color:#38bdf8;font-weight:700"> • Rác: ${fmtBytes(jInfo.total_bytes)}</span>` : "";
        return `
          <label style="display:flex;flex-direction:column;gap:4px;padding:8px 10px;border-radius:9px;background:#0b101a;border:1px solid #243249;cursor:pointer">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:12px">
              <span style="display:flex;align-items:center;gap:6px;font-weight:700;color:#f8fafc">
                <input type="checkbox" class="cl-drv-chk" value="${esc(d.drive)}" ${checked} />
                💾 ${esc(d.drive)} ${esc(d.label)}
              </span>
              <span style="font-size:11px;color:#94a3b8">${d.used_pct}%</span>
            </div>
            <div style="height:6px;border-radius:999px;background:#1e293b;overflow:hidden">
              <div style="height:100%;width:${Math.min(100, d.used_pct)}%;background:${barCol}"></div>
            </div>
            <div style="font-size:11px;color:#94a3b8">Trống <strong style="color:#e2e8f0">${fmtBytes(d.free_bytes)}</strong> / ${fmtBytes(d.total_bytes)}${jTag}</div>
          </label>`;
      })
      .join("");

    bar.querySelectorAll(".cl-drv-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        if (chk.checked) clSelectedDrives.add(chk.value);
        else clSelectedDrives.delete(chk.value);
      });
    });

    // Populate recovery drive selector too
    const recDrv = $("cl-rec-drive");
    if (recDrv) {
      const cur = recDrv.value;
      recDrv.innerHTML = `<option value="">Tất cả ổ</option>` + (drives || []).map((d) => `<option value="${esc(d.drive)}">Ổ ${esc(d.drive)} (${esc(d.label)})</option>`).join("");
      recDrv.value = cur;
    }
  }

  function renderCleanerStatus(st) {
    if (!st) return;
    const c = st.config || {};
    renderCleanerDrives(st.drives || [], clLastScan ? Object.fromEntries((clLastScan.drive_junk || []).map((x) => [x.drive, x])) : null);
    if ($("cl-vault-badge")) $("cl-vault-badge").textContent = String(st.vault_count || 0);
    if ($("cl-safe-vault")) $("cl-safe-vault").checked = c.safe_vault_enabled !== false;
    if ($("cl-sched-pill")) {
      $("cl-sched-pill").textContent = c.schedule_enabled ? `🗓️ Lịch: ${st.next_schedule}` : (c.auto_enabled ? "🤖 Tự động: BẬT" : "Lịch: Đang tắt");
      $("cl-sched-pill").className = (c.schedule_enabled || c.auto_enabled) ? "tk-tag clean" : "tk-tag";
    }
    if ($("cl-auto-pill")) {
      $("cl-auto-pill").textContent = c.auto_enabled ? "🤖 Đang bật" : "Đang tắt";
      $("cl-auto-pill").className = c.auto_enabled ? "tk-tag clean" : "tk-tag";
    }
    if ($("cl-sched-next")) {
      $("cl-sched-next").textContent = c.schedule_enabled ? `Chạy kế: ${st.next_schedule}` : "Đang tắt";
      $("cl-sched-next").className = c.schedule_enabled ? "tk-tag clean" : "tk-tag";
    }

    if ($("cl-auto-enabled")) $("cl-auto-enabled").checked = !!c.auto_enabled;
    if ($("cl-auto-interval")) $("cl-auto-interval").value = c.auto_interval_minutes ?? 60;
    if ($("cl-auto-minmb")) $("cl-auto-minmb").value = c.auto_min_junk_mb ?? 200;
    if ($("cl-auto-lowgb")) $("cl-auto-lowgb").value = c.auto_low_disk_gb ?? 15;
    if ($("cl-vault-days")) $("cl-vault-days").value = c.vault_retention_days ?? 30;

    if ($("cl-sched-enabled")) $("cl-sched-enabled").checked = !!c.schedule_enabled;
    if ($("cl-sched-freq")) {
      $("cl-sched-freq").value = c.schedule_freq || "daily";
      syncScheduleFreqInputs();
    }
    if ($("cl-sched-time")) $("cl-sched-time").value = c.schedule_time || "22:00";
    if ($("cl-sched-wd")) $("cl-sched-wd").value = String(c.schedule_weekday ?? 6);
    if ($("cl-sched-day")) $("cl-sched-day").value = String(c.schedule_day ?? 1);
    const scSet = new Set(c.schedule_categories || []);
    document.querySelectorAll("#cl-sched-cats input[type='checkbox']").forEach((cb) => {
      cb.checked = scSet.has(cb.value);
    });
    clAppRules = Array.isArray(c.app_rules) ? c.app_rules : [];
    renderAppRulesLists();

    const histEl = $("cl-history-list");
    if (histEl) {
      const h = st.history || [];
      histEl.innerHTML = !h.length
        ? `<div class="tk-queue-empty">Chưa có lịch sử dọn rác nào.</div>`
        : h
            .map(
              (ev) => `
            <div class="tk-q-item" style="grid-template-columns:1fr auto">
              <div class="tk-q-meta">
                <div class="tk-q-name">${esc(ev.mode_label)} • Giải phóng <strong style="color:#34d399">${fmtBytes(ev.freed_bytes)}</strong> (${ev.cleaned_count} tệp)</div>
                <div class="tk-q-sub">${esc(ev.time)} • Bảo lưu Kho Khôi Phục: ${ev.vault_saved || 0} tệp</div>
              </div>
              <button class="btn" style="padding:3px 7px;font-size:11px" data-hist-rb="${esc(ev.id)}" title="Hoàn tác phiên này">↩️</button>
            </div>`
            )
            .join("");
      histEl.querySelectorAll("[data-hist-rb]").forEach((b) => {
        b.addEventListener("click", () => restoreCleanerItems(null, b.dataset.histRb));
      });
    }
  }

  function syncScheduleFreqInputs() {
    const f = $("cl-sched-freq")?.value || "daily";
    if ($("cl-sched-wd-wrap")) $("cl-sched-wd-wrap").style.display = f === "weekly" ? "flex" : "none";
    if ($("cl-sched-day-wrap")) $("cl-sched-day-wrap").style.display = f === "monthly" ? "flex" : "none";
  }

  async function refreshCleanerStatus() {
    try {
      const r = await fetch("/api/cleaner/status");
      if (r.ok) renderCleanerStatus(await r.json());
    } catch {}
  }

  function updateCleanerSelectedBadge() {
    const items = clLastScan?.items || [];
    let bytes = 0;
    let cnt = 0;
    for (const it of items) {
      if (clSelectedFileIds.has(it.id)) {
        cnt++;
        bytes += it.size || 0;
      }
    }
    if ($("cl-sel-count")) $("cl-sel-count").textContent = `Đã chọn: ${cnt} tệp (${fmtBytes(bytes)})`;
    if ($("cl-btn-clean-selected")) $("cl-btn-clean-selected").disabled = cnt === 0;
  }

  function getFilteredCleanerFiles() {
    const items = clLastScan?.items || [];
    const cat = $("cl-filter-cat")?.value || "all";
    const drv = $("cl-filter-drive")?.value || "all";
    const q = ($("cl-filter-q")?.value || "").trim().toLowerCase();
    return items.filter((it) => {
      if (cat !== "all" && it.category !== cat) return false;
      if (drv !== "all" && it.drive !== drv) return false;
      if (q && !`${it.name} ${it.path} ${it.app}`.toLowerCase().includes(q)) return false;
      return true;
    });
  }

  function renderCleanerFilesList() {
    const list = $("cl-files-list");
    if (!list || !clLastScan) return;
    const filtered = getFilteredCleanerFiles();
    if ($("cl-files-title")) $("cl-files-title").textContent = `Chi tiết từng tệp (${filtered.length} / ${clLastScan.total_files})`;
    if (!filtered.length) {
      list.innerHTML = `<div class="tk-queue-empty">Không có tệp nào khớp bộ lọc hiện tại.</div>`;
      updateCleanerSelectedBadge();
      return;
    }
    list.innerHTML = filtered
      .slice(0, 350)
      .map((it) => {
        const chk = clSelectedFileIds.has(it.id) ? "checked" : "";
        const safeTag = it.safety === "safe"
          ? `<span class="tk-tag clean" style="font-size:10px;padding:1px 6px">🟢 An toàn</span>`
          : `<span class="tk-tag warn" style="font-size:10px;padding:1px 6px">🟡 Xem lại</span>`;
        return `
          <div class="tk-q-item" style="grid-template-columns:auto 1fr auto;align-items:center">
            <input type="checkbox" class="cl-file-chk" value="${esc(it.id)}" ${chk} style="cursor:pointer" />
            <div class="tk-q-meta" data-cl-preview-id="${esc(it.id)}" data-cl-preview-path="${esc(it.path)}" style="cursor:pointer">
              <div class="tk-q-name" title="${esc(it.path)}">${esc(it.name)} ${safeTag} <span style="font-size:10.5px;color:#38bdf8">${esc(it.app)}</span></div>
              <div class="tk-q-sub" title="${esc(it.path)}">📂 ${esc(it.path)} • ${esc(it.mtime_str)}</div>
            </div>
            <div style="display:flex;align-items:center;gap:4px">
              <strong style="font-size:11.2px;color:#e2e8f0;white-space:nowrap;margin-right:2px">${fmtBytes(it.size)}</strong>
              <button class="btn" style="padding:2px 6px;font-size:11px" data-cl-prev-btn="${esc(it.id)}" data-cl-prev-p="${esc(it.path)}" title="Xem kiểm tra tệp này">👁️</button>
              <button class="btn" style="padding:2px 6px;font-size:11px" data-cl-open-p="${esc(it.path)}" title="Mở thư mục chứa tệp trên ổ đĩa">📂</button>
            </div>
          </div>`;
      })
      .join("");

    list.querySelectorAll(".cl-file-chk").forEach((cb) => {
      cb.addEventListener("change", () => {
        if (cb.checked) clSelectedFileIds.add(cb.value);
        else clSelectedFileIds.delete(cb.value);
        updateCleanerSelectedBadge();
      });
    });
    list.querySelectorAll("[data-cl-open-p]").forEach((b) => {
      b.addEventListener("click", (e) => { e.stopPropagation(); openCleanerPath(b.dataset.clOpenP, "select"); });
    });
    list.querySelectorAll("[data-cl-prev-btn]").forEach((b) => {
      b.addEventListener("click", (e) => { e.stopPropagation(); openCleanerFilePreview(b.dataset.clPrevP, b.dataset.clPrevBtn, "scan"); });
    });
    list.querySelectorAll("[data-cl-preview-id]").forEach((el) => {
      el.addEventListener("click", () => openCleanerFilePreview(el.dataset.clPreviewPath, el.dataset.clPreviewId, "scan"));
    });
    updateCleanerSelectedBadge();
  }

  function renderCleanerScanResults(data) {
    clLastScan = data;
    clSelectedFileIds.clear();
    // Auto-select ONLY 🟢 safe items by default — NEVER auto-check large files or Recycle Bin!
    (data.items || []).forEach((it) => {
      if (it.safety === "safe") clSelectedFileIds.add(it.id);
    });

    const jMap = Object.fromEntries((data.drive_junk || []).map((x) => [x.drive, x]));
    renderCleanerDrives(data.drives || [], jMap);

    $("cl-summary-box")?.classList.remove("hidden");
    if ($("cl-scan-meta")) $("cl-scan-meta").textContent = `Quét xong trong ${data.scan_seconds}s (${data.total_files} tệp)`;
    if ($("cl-sum-total")) $("cl-sum-total").textContent = fmtBytes(data.total_bytes);
    if ($("cl-sum-safe")) $("cl-sum-safe").textContent = fmtBytes(data.safe_bytes);
    if ($("cl-sum-review")) $("cl-sum-review").textContent = fmtBytes(data.review_bytes);
    if ($("cl-btn-clean-safe")) $("cl-btn-clean-safe").disabled = (data.safe_bytes || 0) <= 0;

    // Categories
    const catList = $("cl-cat-list");
    const fCat = $("cl-filter-cat");
    if (fCat) {
      fCat.innerHTML = `<option value="all">Tất cả nhóm (${data.total_files})</option>` +
        (data.categories || []).map((c) => `<option value="${esc(c.id)}">${esc(c.title)} (${c.file_count})</option>`).join("");
    }
    const fDrv = $("cl-filter-drive");
    if (fDrv) {
      fDrv.innerHTML = `<option value="all">Tất cả ổ</option>` +
        (data.drives || []).map((d) => `<option value="${esc(d.drive)}">Ổ ${esc(d.drive)}</option>`).join("");
    }
    if (catList) {
      catList.innerHTML = (data.categories || [])
        .map((c) => {
          const isSafe = c.safety === "safe";
          const checked = isSafe && c.file_count > 0 ? "checked" : "";
          const badge = isSafe ? "🟢" : "🟡";
          return `
            <div class="tk-q-item" style="grid-template-columns:auto 1fr auto;align-items:center">
              <input type="checkbox" class="cl-cat-chk" data-cat-id="${esc(c.id)}" ${checked} ${c.file_count === 0 ? "disabled" : ""} />
              <div class="tk-q-meta" data-cat-focus="${esc(c.id)}" style="cursor:pointer">
                <div class="tk-q-name">${badge} ${esc(c.title)}</div>
                <div class="tk-q-sub">${c.file_count} tệp • ${esc(c.desc)}</div>
              </div>
              <strong style="font-size:11.5px;color:${isSafe ? "#34d399" : "#fbbf24"};white-space:nowrap">${fmtBytes(c.total_bytes)}</strong>
            </div>`;
        })
        .join("");

      catList.querySelectorAll(".cl-cat-chk").forEach((cb) => {
        cb.addEventListener("change", () => {
          const cid = cb.dataset.catId;
          (clLastScan?.items || []).forEach((it) => {
            if (it.category === cid) {
              if (cb.checked) clSelectedFileIds.add(it.id);
              else clSelectedFileIds.delete(it.id);
            }
          });
          renderCleanerFilesList();
        });
      });
      catList.querySelectorAll("[data-cat-focus]").forEach((el) => {
        el.addEventListener("click", () => {
          if ($("cl-filter-cat")) $("cl-filter-cat").value = el.dataset.catFocus;
          renderCleanerFilesList();
        });
      });
    }

    // Apps breakdown
    const apps = data.apps || [];
    if ($("cl-apps-title")) $("cl-apps-title").textContent = `Ứng dụng & Nguồn phát hiện (${apps.length})`;
    const appsList = $("cl-apps-list");
    if (appsList) {
      appsList.innerHTML = !apps.length
        ? `<div class="tk-queue-empty">Máy rất sạch! Không thấy rác ứng dụng.</div>`
        : apps
            .map(
              (a) => `
            <div class="tk-q-item" style="grid-template-columns:1fr auto;cursor:pointer" data-app-pick="${esc(a.app)}">
              <div class="tk-q-meta">
                <div class="tk-q-name">${a.safety === "safe" ? "🟢" : "🟡"} ${esc(a.app)}</div>
                <div class="tk-q-sub">${a.file_count} tệp</div>
              </div>
              <strong style="font-size:11.5px;color:#38bdf8">${fmtBytes(a.total_bytes)}</strong>
            </div>`
            )
            .join("");
      appsList.querySelectorAll("[data-app-pick]").forEach((el) => {
        el.addEventListener("click", () => {
          if ($("cl-filter-q")) $("cl-filter-q").value = el.dataset.appPick;
          renderCleanerFilesList();
        });
      });
    }

    renderCleanerFilesList();
  }

  async function runCleanerScan() {
    const btn = $("cl-btn-scan");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Đang quét toàn ổ & mọi ứng dụng...";
    }
    tkToast("🔍 Đang phân tích tất cả các ổ đĩa, trình duyệt & mọi ứng dụng trên máy...");
    try {
      const r = await fetch("/api/cleaner/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ drives: Array.from(clSelectedDrives), include_large_files: true, large_min_mb: 120 }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Lỗi quét máy tính");
      renderCleanerScanResults(d);
      tkToast(`✅ Quét xong ${d.total_files} mục (${fmtBytes(d.total_bytes)}, an toàn dọn ngay ${fmtBytes(d.safe_bytes)})!`, "success");
    } catch (e) {
      tkToast(e.message, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "🔍 Quét toàn bộ máy tính";
      }
    }
  }

  async function runCleanerExecute(opts) {
    tkToast("🧹 Đang dọn an toàn & bảo lưu vào Kho Khôi Phục...");
    try {
      const r = await fetch("/api/cleaner/clean", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...opts,
          use_vault: $("cl-safe-vault") ? $("cl-safe-vault").checked : true,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Lỗi dọn rác");
      if (d.status) renderCleanerStatus(d.status);
      tkToast(`✅ ${d.message}`, "success");
      await runCleanerScan();
    } catch (e) {
      tkToast(e.message, "error");
    }
  }

  async function saveCleanerConfig(msg = "✅ Đã lưu cấu hình HyperClean!") {
    const schedCats = Array.from(document.querySelectorAll("#cl-sched-cats input:checked")).map((cb) => cb.value);
    const payload = {
      safe_vault_enabled: $("cl-safe-vault") ? $("cl-safe-vault").checked : true,
      auto_enabled: $("cl-auto-enabled") ? $("cl-auto-enabled").checked : false,
      auto_interval_minutes: Number($("cl-auto-interval")?.value) || 60,
      auto_min_junk_mb: Number($("cl-auto-minmb")?.value) || 200,
      auto_low_disk_gb: Number($("cl-auto-lowgb")?.value) || 15,
      vault_retention_days: Number($("cl-vault-days")?.value) || 30,
      schedule_enabled: $("cl-sched-enabled") ? $("cl-sched-enabled").checked : false,
      schedule_freq: $("cl-sched-freq")?.value || "daily",
      schedule_time: $("cl-sched-time")?.value || "22:00",
      schedule_weekday: Number($("cl-sched-wd")?.value ?? 6),
      schedule_day: Number($("cl-sched-day")?.value ?? 1),
      schedule_categories: schedCats,
      selected_drives: Array.from(clSelectedDrives),
      app_rules: clAppRules,
    };
    const r = await fetch("/api/cleaner/config", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (r.ok) {
      renderCleanerStatus(await r.json());
      tkToast(msg, "success");
    }
  }

  function toDatetimeLocalValue(dt) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  }

  function applyRecoveryTimePreset(preset) {
    document.querySelectorAll(".cl-rec-preset").forEach((b) => {
      b.classList.toggle("btn-primary", b.dataset.recPreset === preset);
    });
    const now = new Date();
    const fromEl = $("cl-rec-from");
    const toEl = $("cl-rec-to");
    if (!fromEl || !toEl) return;
    if (preset === "all") {
      fromEl.value = "";
      toEl.value = "";
    } else if (preset === "today") {
      const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0);
      fromEl.value = toDatetimeLocalValue(start);
      toEl.value = toDatetimeLocalValue(now);
    } else if (preset === "24h") {
      fromEl.value = toDatetimeLocalValue(new Date(now.getTime() - 24 * 3600 * 1000));
      toEl.value = toDatetimeLocalValue(now);
    } else if (preset === "7d") {
      fromEl.value = toDatetimeLocalValue(new Date(now.getTime() - 7 * 24 * 3600 * 1000));
      toEl.value = toDatetimeLocalValue(now);
    } else if (preset === "30d") {
      fromEl.value = toDatetimeLocalValue(new Date(now.getTime() - 30 * 24 * 3600 * 1000));
      toEl.value = toDatetimeLocalValue(now);
    }
    searchCleanerRecovery();
  }

  async function searchCleanerRecovery() {
    const params = new URLSearchParams();
    if ($("cl-rec-from")?.value) params.set("date_from", $("cl-rec-from").value);
    if ($("cl-rec-to")?.value) params.set("date_to", $("cl-rec-to").value);
    if ($("cl-rec-drive")?.value) params.set("drive", $("cl-rec-drive").value);
    if ($("cl-rec-source")?.value) params.set("source", $("cl-rec-source").value);
    if ($("cl-rec-q")?.value) params.set("q", $("cl-rec-q").value.trim());

    try {
      const r = await fetch(`/api/cleaner/recovery?${params.toString()}`);
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Lỗi tra cứu khôi phục");
      clLastRecItems = d.items || [];
      clRecSelectedIds.clear();
      if ($("cl-rec-restore-sel")) $("cl-rec-restore-sel").disabled = true;
      if ($("cl-rec-title")) $("cl-rec-title").textContent = `Dữ liệu tìm thấy theo mốc giờ (${d.count} tệp • ${fmtBytes(d.total_bytes)})`;

      const sessEl = $("cl-rec-sessions");
      if (sessEl) {
        const sess = d.sessions || [];
        sessEl.innerHTML = !sess.length
          ? `<div class="tk-queue-empty">Không có mốc phiên xóa nào trong khung thời gian đã chọn.</div>`
          : sess
              .map(
                (s) => `
              <div class="tk-q-item" style="grid-template-columns:1fr auto;align-items:center">
                <div class="tk-q-meta">
                  <div class="tk-q-name">${s.source === "recycle_bin" ? "🗑️" : "🛡️"} ${esc(s.label)}</div>
                  <div class="tk-q-sub">${s.count} tệp • ${fmtBytes(s.bytes)} • ${esc(s.time)}</div>
                </div>
                <button class="btn btn-primary" style="padding:4px 8px;font-size:11px" data-rb-sess="${esc(s.session_id)}">↩️ Hoàn tác cả mốc</button>
              </div>`
              )
              .join("");
        sessEl.querySelectorAll("[data-rb-sess]").forEach((b) => {
          b.addEventListener("click", () => restoreCleanerItems(null, b.dataset.rbSess));
        });
      }

      const listEl = $("cl-rec-list");
      if (listEl) {
        listEl.innerHTML = !clLastRecItems.length
          ? `<div class="tk-queue-empty">Không tìm thấy tệp đã xóa nào trong khung thời gian này. Hãy mở rộng mốc ngày hoặc chọn "Tất cả mốc"!</div>`
          : clLastRecItems
              .map(
                (it) => `
              <div class="tk-q-item" style="grid-template-columns:auto 1fr auto;align-items:center">
                <input type="checkbox" class="cl-rec-chk" value="${esc(it.id)}" />
                <div class="tk-q-meta">
                  <div class="tk-q-name" title="${esc(it.original_path)}">
                    ${it.source === "recycle_bin" ? "🗑️" : "🛡️"} ${esc(it.filename)}
                    <span style="font-size:10.5px;color:#38bdf8">(${fmtBytes(it.size)} · Ổ ${esc(it.drive)})</span>
                  </div>
                  <div class="tk-q-sub" title="${esc(it.original_path)}">🕒 Xóa lúc: <strong>${esc(it.deleted_time)}</strong> • Vị trí gốc: ${esc(it.original_path)}</div>
                </div>
                <button class="btn" style="padding:4px 8px;font-size:11px" data-rb-one="${esc(it.id)}">↩️ Khôi phục</button>
              </div>`
              )
              .join("");

        listEl.querySelectorAll(".cl-rec-chk").forEach((cb) => {
          cb.addEventListener("change", () => {
            if (cb.checked) clRecSelectedIds.add(cb.value);
            else clRecSelectedIds.delete(cb.value);
            if ($("cl-rec-restore-sel")) $("cl-rec-restore-sel").disabled = clRecSelectedIds.size === 0;
          });
        });
        listEl.querySelectorAll("[data-rb-one]").forEach((b) => {
          b.addEventListener("click", () => restoreCleanerItems([b.dataset.rbOne], null));
        });
      }
    } catch (e) {
      tkToast(e.message, "error");
    }
  }

  async function restoreCleanerItems(itemIds, sessionId) {
    const targetDir = ($("cl-rec-target-dir")?.value || "").trim() || null;
    try {
      const r = await fetch("/api/cleaner/restore", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_ids: itemIds, session_id: sessionId, target_dir: targetDir }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Không khôi phục được dữ liệu");
      tkToast(d.message, "success");
      if (d.restored_paths?.[0]) showSavedPathBanner(d.restored_paths[0]);
      await refreshCleanerStatus();
      await searchCleanerRecovery();
    } catch (e) {
      tkToast(e.message, "error");
    }
  }

  // --- OPEN PATH IN EXPLORER, INLINE FILE PREVIEW & PRE-CLEAN REVIEW MODAL ---
  let clReviewContext = { items: [], keptIds: new Set(), source: "deep", title: "" };
  let clPreviewActive = { path: "", id: "", source: "deep" };

  async function openCleanerPath(targetPath, mode = "select") {
    if (!targetPath) return;
    try {
      const r = await fetch("/api/cleaner/open-path", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: targetPath, mode }),
      });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw new Error(d.detail || "Không mở được đường dẫn");
      }
    } catch (e) {
      tkToast(e.message, "error");
    }
  }

  async function openCleanerFilePreview(filePath, itemId = "", source = "deep") {
    if (!filePath) return;
    clPreviewActive = { path: filePath, id: itemId, source };
    const modal = $("modal-cleaner-preview");
    const stage = $("cl-prv-stage");
    $("cl-prv-name").textContent = "⏳ Đang kiểm tra thông tin tệp...";
    $("cl-prv-path").textContent = filePath;
    $("cl-prv-meta").textContent = "";
    stage.innerHTML = `<div style="color:#94a3b8;font-size:12px">Đang đọc thông tin &amp; xem trước dữ liệu...</div>`;
    modal?.classList.remove("hidden");
    try {
      const r = await fetch("/api/cleaner/inspect-file", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: filePath }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Không đọc được tệp");
      $("cl-prv-name").textContent = `👁️ Kiểm tra: ${d.name}`;
      $("cl-prv-path").textContent = d.path;
      const dims = d.image_dims ? ` • Kích thước ảnh: ${d.image_dims}` : "";
      $("cl-prv-meta").textContent = `Ổ ${d.drive} • Dung lượng: ${fmtBytes(d.size)}${dims} • Sửa gần nhất: ${d.modified_str} (${d.age_days} ngày trước) • Tạo: ${d.created_str}`;

      if (d.preview_kind === "image" && d.preview_data_url) {
        stage.innerHTML = `<img src="${d.preview_data_url}" alt="Preview" style="max-width:100%;max-height:330px;border-radius:7px" />`;
      } else if (d.preview_kind === "video") {
        const u = `/api/cleaner/stream-preview?path=${encodeURIComponent(d.path)}`;
        stage.innerHTML = `<video src="${u}" controls style="max-width:100%;max-height:330px;border-radius:7px"></video>`;
      } else if (d.preview_kind === "audio") {
        const u = `/api/cleaner/stream-preview?path=${encodeURIComponent(d.path)}`;
        stage.innerHTML = `<audio src="${u}" controls style="width:92%"></audio>`;
      } else if (d.preview_kind === "text") {
        stage.innerHTML = `<pre style="margin:0;width:100%;max-height:320px;overflow:auto;font-size:11.5px;color:#cbd5e1;white-space:pre-wrap;word-break:break-word;font-family:Consolas,monospace">${esc(d.preview_text || "(Tệp văn bản rỗng)")}</pre>`;
      } else if (d.preview_kind === "zip" && d.zip_entries?.length) {
        stage.innerHTML = `<div style="width:100%;font-size:11.5px;color:#cbd5e1"><div style="color:#38bdf8;font-weight:700;margin-bottom:6px">📦 Nội dung bên trong tệp nén (${d.zip_entries.length} mục đầu):</div>` +
          d.zip_entries.map((z) => `<div style="display:flex;justify-content:space-between;padding:2px 0;border-bottom:1px dashed #1e293b"><span>${esc(z.name)}</span><span>${fmtBytes(z.size)}</span></div>`).join("") +
          `</div>`;
      } else {
        stage.innerHTML = `<div style="text-align:center;color:#94a3b8;font-size:12px;line-height:1.6">📄 Định dạng <strong>${esc(d.ext || d.mime)}</strong> (${fmtBytes(d.size)})<br/>Bấm <strong>▶️ Mở xem tệp gốc</strong> hoặc <strong>📂 Mở thư mục chứa tệp</strong> để kiểm tra trực tiếp trên Windows!</div>`;
      }
    } catch (e) {
      stage.innerHTML = `<div style="color:#f87171;font-size:12px">❌ ${esc(e.message)}</div>`;
    }
  }

  function renderCleanerReviewModal() {
    const q = ($("cl-rev-search")?.value || "").trim().toLowerCase();
    const activeItems = clReviewContext.items.filter((it) => !clReviewContext.keptIds.has(it.id));
    const totalCleanBytes = activeItems.reduce((s, x) => s + (x.size || 0), 0);
    const byDrive = {};
    activeItems.forEach((it) => { byDrive[it.drive || "C:"] = (byDrive[it.drive || "C:"] || 0) + (it.size || 0); });
    const drvStr = Object.entries(byDrive).map(([dr, b]) => `Ổ ${dr} giải phóng ${fmtBytes(b)}`).join(" • ") || "Chưa chọn tệp nào";
    const vaultOn = $("cl-safe-vault") ? $("cl-safe-vault").checked : true;

    $("cl-rev-summary").innerHTML = `<strong>${esc(clReviewContext.title)}</strong> — Sẽ dọn <strong>${activeItems.length} tệp (${fmtBytes(totalCleanBytes)})</strong> (${esc(drvStr)}) • ${vaultOn ? "🛡️ Đều được lưu Kho Khôi Phục theo mốc giờ" : "⚠️ Xóa trực tiếp"}`;
    $("cl-rev-keep-info").textContent = clReviewContext.keptIds.size > 0
      ? `🛡️ Đang giữ lại: ${clReviewContext.keptIds.size} tệp`
      : "Chưa giữ lại tệp nào";
    const confirmBtn = $("cl-rev-confirm");
    if (confirmBtn) {
      confirmBtn.disabled = activeItems.length === 0;
      confirmBtn.textContent = `✅ Xác nhận Dọn ổ (${activeItems.length} tệp · ${fmtBytes(totalCleanBytes)})`;
    }

    const visible = clReviewContext.items.filter((it) => !q || `${it.name} ${it.path} ${it.app}`.toLowerCase().includes(q));
    const listEl = $("cl-rev-list");
    if (!listEl) return;
    listEl.innerHTML = visible
      .slice(0, 400)
      .map((it) => {
        const isKept = clReviewContext.keptIds.has(it.id);
        return `
          <div class="tk-q-item" style="grid-template-columns:1fr auto;align-items:center;opacity:${isKept ? "0.52" : "1"};border-color:${isKept ? "#10b981" : ""}">
            <div class="tk-q-meta">
              <div class="tk-q-name" title="${esc(it.path)}">
                ${isKept ? "🛡️ [GIỮ LẠI]" : "🧹"} ${esc(it.name)}
                <span style="font-size:10.5px;color:#38bdf8">(${fmtBytes(it.size)} · ${esc(it.app)})</span>
              </div>
              <div class="tk-q-sub" title="${esc(it.path)}">📂 ${esc(it.path)} • ${esc(it.mtime_str)}</div>
            </div>
            <div style="display:flex;gap:4px;align-items:center">
              <button class="btn" style="padding:3px 7px;font-size:11px" data-rev-prev="${esc(it.id)}" data-rev-p="${esc(it.path)}" title="Xem nội dung kiểm tra">👁️ Xem</button>
              <button class="btn" style="padding:3px 7px;font-size:11px" data-rev-open="${esc(it.path)}" title="Mở thư mục chứa trên ổ đĩa">📂</button>
              <button class="btn" style="padding:3px 8px;font-size:11px;border-color:${isKept ? "#38bdf8" : "#10b981"};color:${isKept ? "#38bdf8" : "#34d399"}" data-rev-keep="${esc(it.id)}">
                ${isKept ? "↩️ Dọn lại" : "🛡️ Giữ lại"}
              </button>
            </div>
          </div>`;
      })
      .join("");

    listEl.querySelectorAll("[data-rev-prev]").forEach((b) => {
      b.addEventListener("click", () => openCleanerFilePreview(b.dataset.revP, b.dataset.revPrev, "review"));
    });
    listEl.querySelectorAll("[data-rev-open]").forEach((b) => {
      b.addEventListener("click", () => openCleanerPath(b.dataset.revOpen, "select"));
    });
    listEl.querySelectorAll("[data-rev-keep]").forEach((b) => {
      b.addEventListener("click", () => {
        const id = b.dataset.revKeep;
        if (clReviewContext.keptIds.has(id)) clReviewContext.keptIds.delete(id);
        else clReviewContext.keptIds.add(id);
        renderCleanerReviewModal();
      });
    });
  }

  function openCleanerReviewModal(items, source = "deep", title = "Kiểm tra danh sách dọn ổ") {
    if (!items || !items.length) {
      tkToast("Chưa có tệp nào được chọn để dọn!", "error");
      return;
    }
    clReviewContext = { items: [...items], keptIds: new Set(), source, title };
    if ($("cl-rev-search")) $("cl-rev-search").value = "";
    renderCleanerReviewModal();
    $("modal-cleaner-review")?.classList.remove("hidden");
  }

  // --- DEEP PER-APPLICATION ANALYZER & AUTO/SCHEDULED APP RULES ---
  function renderAppRulesLists() {
    const bucketNames = {
      videos: "🎬 Video",
      images: "🖼️ Ảnh",
      documents: "📄 Tài liệu",
      audio: "🎙️ Âm thanh",
      archives: "📦 Tệp nén",
      stickers_media: "😊 Sticker/Media",
      chat_cache: "⚡ Cache",
      logs_temp: "📋 Logs/Temp",
      other_files: "📎 Khác",
    };
    const html = !clAppRules.length
      ? `<div class="tk-queue-empty">Chưa có luật dọn sâu ứng dụng nào. Sang tab <strong>🔬 Phân tích Sâu Ứng dụng</strong> chọn Zalo/Telegram/App rồi bấm Lưu luật!</div>`
      : clAppRules
          .map((r) => {
            const bLabels = (r.buckets || []).map((b) => bucketNames[b] || b).join(", ");
            const ageStr = r.min_age_days > 0 ? `Cũ >${r.min_age_days} ngày` : "Mọi ngày";
            const modes = [r.apply_auto ? "🤖 Tự động" : "", r.apply_schedule ? "🗓️ Lên lịch" : ""].filter(Boolean).join(" • ") || "Tạm tắt";
            return `
              <div class="tk-q-item" style="grid-template-columns:1fr auto;align-items:center">
                <div class="tk-q-meta">
                  <div class="tk-q-name">${esc(r.app_name)} <span style="font-size:10.5px;color:#38bdf8">(${ageStr})</span></div>
                  <div class="tk-q-sub">${esc(bLabels)} • <strong style="color:#34d399">${modes}</strong></div>
                </div>
                <button class="btn" style="padding:3px 7px;font-size:11px;color:#f87171" data-del-rule="${esc(r.id)}" title="Xóa luật này">✕</button>
              </div>`;
          })
          .join("");

    ["cl-app-rules-list-auto", "cl-app-rules-list-sched"].forEach((id) => {
      const el = $(id);
      if (!el) return;
      el.innerHTML = html;
      el.querySelectorAll("[data-del-rule]").forEach((b) => {
        b.addEventListener("click", async () => {
          clAppRules = clAppRules.filter((x) => x.id !== b.dataset.delRule);
          await saveCleanerConfig("Đã xóa luật dọn sâu ứng dụng.");
        });
      });
    });
  }

  let clDeepAppCat = "all"; // all | chat | browser | other
  let clDeepQuickFilter = "all"; // all | safe | big

  function _appMatchesCat(app, cat) {
    if (cat === "all") return true;
    const text = `${app.app_name || ""} ${app.kind || ""} ${app.app_id || ""}`.toLowerCase();
    const isChat = /zalo|telegram|discord|messenger|viber|whatsapp|skype|teams|slack|chat|nhắn tin/.test(text);
    const isBrowser = /chrome|edge|cốc cốc|coccoc|brave|firefox|opera|trình duyệt|browser/.test(text);
    if (cat === "chat") return isChat;
    if (cat === "browser") return isBrowser;
    return !isChat && !isBrowser;
  }

  function _fileTypeIcon(name, bucket) {
    const ext = (name || "").split(".").pop().toLowerCase();
    if (["mp4", "mkv", "mov", "avi", "webm", "flv"].includes(ext) || /video/i.test(bucket || "")) return "🎬";
    if (["jpg", "jpeg", "png", "webp", "gif", "bmp", "heic"].includes(ext) || /image|ảnh/i.test(bucket || "")) return "🖼️";
    if (["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt"].includes(ext) || /doc|tài liệu/i.test(bucket || "")) return "📄";
    if (["mp3", "wav", "m4a", "ogg", "opus", "aac"].includes(ext) || /voice|audio|thoại/i.test(bucket || "")) return "🎤";
    if (["zip", "rar", "7z", "tar", "gz"].includes(ext)) return "📦";
    return "🗂️";
  }

  function getFilteredDeepFiles() {
    if (!clLastDeep || !clActiveAppId) return [];
    const minAge = Number($("cl-deep-age-filter")?.value || 0);
    const sortBy = $("cl-deep-sort")?.value || "size_desc";
    const q = ($("cl-deep-q")?.value || "").trim().toLowerCase();
    const isAllApps = clActiveAppId === "__all__";

    const out = (clLastDeep.items || []).filter((it) => {
      if (!isAllApps && it.app_id !== clActiveAppId) return false;
      if (!isAllApps && clDeepSelectedBuckets.size > 0 && !clDeepSelectedBuckets.has(it.bucket)) return false;
      if (clDeepQuickFilter === "safe" && it.safety !== "safe") return false;
      if (clDeepQuickFilter === "big" && (it.size || 0) < 10 * 1024 * 1024) return false;
      if (minAge > 0 && (it.age_days || 0) < minAge) return false;
      if (q && !`${it.name} ${it.path} ${it.bucket_title} ${it.app_name || ""}`.toLowerCase().includes(q)) return false;
      return true;
    });

    if (sortBy === "size_desc") out.sort((a, b) => (b.size || 0) - (a.size || 0));
    else if (sortBy === "age_desc") out.sort((a, b) => (b.age_days || 0) - (a.age_days || 0));
    else if (sortBy === "age_asc") out.sort((a, b) => (a.age_days || 0) - (b.age_days || 0));
    else if (sortBy === "name_asc") out.sort((a, b) => (a.name || "").localeCompare(b.name || ""));
    return out;
  }

  function updateDeepSelectionBadge() {
    const items = clLastDeep?.items || [];
    let cnt = 0;
    let bytes = 0;
    for (const it of items) {
      if (clDeepSelectedFileIds.has(it.id)) {
        cnt++;
        bytes += it.size || 0;
      }
    }
    if ($("cl-deep-sel-info")) $("cl-deep-sel-info").textContent = `Đã chọn: ${cnt} tệp (${fmtBytes(bytes)})`;
    const btn = $("cl-deep-btn-clean");
    if (btn) {
      btn.disabled = cnt === 0;
      btn.textContent = cnt > 0 ? `🔍 Kiểm tra & Dọn ngay (${fmtBytes(bytes)})` : "🔍 Kiểm tra & Dọn mục chọn";
    }
  }

  function renderDeepFilesList() {
    const list = $("cl-deep-files-list");
    if (!list) return;
    const files = getFilteredDeepFiles();
    const isAllApps = clActiveAppId === "__all__";
    const appObj = (clLastDeep?.apps || []).find((a) => a.app_id === clActiveAppId);
    const totalFilteredBytes = files.reduce((acc, x) => acc + (x.size || 0), 0);
    if ($("cl-deep-files-title")) {
      const scopeName = isAllApps ? "Tất cả ứng dụng" : (appObj ? appObj.app_name : "");
      $("cl-deep-files-title").textContent = scopeName
        ? `Hiển thị ${files.length} tệp (${fmtBytes(totalFilteredBytes)}) trong ${scopeName}`
        : `Danh sách tệp (0)`;
    }
    if (!files.length) {
      list.innerHTML = `<div class="tk-queue-empty">Không có tệp nào khớp bộ lọc hiện tại — thử chọn lại nhóm dữ liệu ở trên hoặc đổi từ khóa tìm kiếm.</div>`;
      updateDeepSelectionBadge();
      return;
    }
    const appNameMap = new Map((clLastDeep?.apps || []).map((a) => [a.app_id, `${a.icon} ${a.app_name}`]));
    list.innerHTML = files
      .slice(0, 400)
      .map((it) => {
        const isSel = clDeepSelectedFileIds.has(it.id);
        const chk = isSel ? "checked" : "";
        const icon = _fileTypeIcon(it.name, it.bucket_title);
        const tag = it.safety === "safe"
          ? `<span class="tk-tag clean" style="font-size:10px;padding:1px 6px">🟢 Cache</span>`
          : `<span class="tk-tag warn" style="font-size:10px;padding:1px 6px">🟡 Dữ liệu</span>`;
        const appPill = isAllApps && appNameMap.has(it.app_id)
          ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">${esc(appNameMap.get(it.app_id))}</span>`
          : "";
        return `
          <div class="cld-file-row ${isSel ? "is-selected" : ""}">
            <input type="checkbox" class="cl-deep-fchk" value="${esc(it.id)}" ${chk} style="cursor:pointer;width:15px;height:15px" />
            <div class="tk-q-meta" data-df-prev-id="${esc(it.id)}" data-df-prev-p="${esc(it.path)}" style="cursor:pointer;min-width:0">
              <div class="tk-q-name" style="display:flex;align-items:center;gap:5px;flex-wrap:wrap" title="${esc(it.path)}">
                <span>${icon} ${esc(it.name)}</span> ${tag} ${appPill}
              </div>
              <div class="tk-q-sub" title="${esc(it.path)}" style="margin-top:2px">
                ${esc(it.bucket_title)} • ${it.age_days} ngày trước • 📂 ${esc(it.path)}
              </div>
            </div>
            <div style="display:flex;align-items:center;gap:5px;flex-shrink:0">
              <strong style="font-size:12px;color:${it.safety === "safe" ? "#34d399" : "#f8fafc"};min-width:64px;text-align:right">${fmtBytes(it.size)}</strong>
              <button class="btn" style="padding:3px 7px;font-size:11.5px" data-df-btn-prev="${esc(it.id)}" data-df-btn-p="${esc(it.path)}" title="Xem nội dung tệp">👁️</button>
              <button class="btn" style="padding:3px 7px;font-size:11.5px" data-df-open-p="${esc(it.path)}" title="Mở thư mục chứa tệp">📂</button>
            </div>
          </div>`;
      })
      .join("");

    list.querySelectorAll(".cl-deep-fchk").forEach((cb) => {
      cb.addEventListener("change", () => {
        if (cb.checked) clDeepSelectedFileIds.add(cb.value);
        else clDeepSelectedFileIds.delete(cb.value);
        cb.closest(".cld-file-row")?.classList.toggle("is-selected", cb.checked);
        updateDeepSelectionBadge();
      });
    });
    list.querySelectorAll("[data-df-open-p]").forEach((b) => {
      b.addEventListener("click", (e) => { e.stopPropagation(); openCleanerPath(b.dataset.dfOpenP, "select"); });
    });
    list.querySelectorAll("[data-df-btn-prev]").forEach((b) => {
      b.addEventListener("click", (e) => { e.stopPropagation(); openCleanerFilePreview(b.dataset.dfBtnP, b.dataset.dfBtnPrev, "deep"); });
    });
    list.querySelectorAll("[data-df-prev-id]").forEach((el) => {
      el.addEventListener("click", () => openCleanerFilePreview(el.dataset.dfPrevP, el.dataset.dfPrevId, "deep"));
    });
    updateDeepSelectionBadge();
  }

  function selectDeepApp(appId) {
    clActiveAppId = appId;
    clDeepSelectedBuckets.clear();
    clDeepSelectedFileIds.clear();
    document.querySelectorAll("#cl-deep-apps-list [data-deep-app]").forEach((el) => {
      el.classList.toggle("selected", el.dataset.deepApp === appId);
    });
    const bList = $("cl-deep-buckets-list");
    const pathsBox = $("cl-deep-app-paths");
    const ruleBtn = $("cl-deep-toggle-rule");
    const ruleBox = $("cl-deep-rule-box");
    if (!bList) return;

    // Special global view: ALL Apps at once!
    if (appId === "__all__") {
      if ($("cl-deep-buckets-title")) {
        $("cl-deep-buckets-title").textContent = `🌐 Tất cả ${clLastDeep?.apps_count || 0} Ứng dụng — ${fmtBytes(clLastDeep?.total_bytes || 0)}`;
      }
      pathsBox?.classList.add("hidden");
      ruleBtn?.classList.add("hidden");
      ruleBox?.classList.add("hidden");
      bList.innerHTML = `<div style="font-size:12px;color:#94a3b8">Đang hiển thị toàn bộ tệp của mọi ứng dụng trên máy — dùng ô tìm kiếm hoặc bộ lọc <strong>🟢 Chỉ Cache / 📦 ≥10 MB</strong> bên dưới để lọc và dọn cực nhanh!</div>`;
      renderDeepFilesList();
      return;
    }

    const app = (clLastDeep?.apps || []).find((a) => a.app_id === appId);
    if (!app) return;
    if ($("cl-deep-buckets-title")) {
      $("cl-deep-buckets-title").textContent = `${app.icon} ${app.app_name} — ${fmtBytes(app.total_bytes)} (${app.file_count} tệp)`;
    }
    ruleBtn?.classList.remove("hidden");
    ruleBox?.classList.add("hidden");

    // Compact 1-line clickable folder path pills!
    if (pathsBox) {
      const roots = app.roots || [];
      if (roots.length) {
        pathsBox.classList.remove("hidden");
        pathsBox.innerHTML = roots
          .slice(0, 3)
          .map((rp) => {
            const shortRp = rp.length > 48 ? "…" + rp.slice(-45) : rp;
            return `<button class="cld-pill" data-app-root-open="${esc(rp)}" title="Mở thư mục: ${esc(rp)}">📂 ${esc(shortRp)}</button>`;
          })
          .join("");
        pathsBox.querySelectorAll("[data-app-root-open]").forEach((b) => {
          b.addEventListener("click", () => openCleanerPath(b.dataset.appRootOpen, "folder"));
        });
      } else {
        pathsBox.classList.add("hidden");
      }
    }

    // Pre-select safe buckets by default (user can freely click any Video/Image/Doc chip to toggle!)
    (app.buckets || []).forEach((b) => {
      if (b.safety === "safe") clDeepSelectedBuckets.add(b.id);
    });
    if (!clDeepSelectedBuckets.size && app.buckets?.length) {
      clDeepSelectedBuckets.add(app.buckets[0].id);
    }

    const renderBucketChips = () => {
      bList.innerHTML = (app.buckets || [])
        .map((b) => {
          const isChk = clDeepSelectedBuckets.has(b.id);
          const isSafe = b.safety === "safe";
          const firstDir = (b.dirs && b.dirs[0]) ? b.dirs[0] : (app.roots?.[0] || "");
          return `
            <div class="cld-bucket-chip ${isSafe ? "safe" : ""} ${isChk ? "checked" : ""}" data-bucket-toggle="${esc(b.id)}" title="${esc(firstDir || b.desc)}">
              <input type="checkbox" class="cl-deep-bchk" value="${esc(b.id)}" ${isChk ? "checked" : ""} style="pointer-events:none" />
              <div class="cld-bucket-meta">
                <span class="cld-bucket-title">${isSafe ? "🟢" : "🟡"} ${esc(b.title)}</span>
                <span class="cld-bucket-sub">${b.file_count} tệp • <strong style="color:${isSafe ? "#34d399" : "#fbbf24"}">${fmtBytes(b.total_bytes)}</strong></span>
              </div>
              <div style="display:flex;gap:3px;margin-left:4px">
                ${firstDir ? `<button class="btn" style="padding:2px 5px;font-size:10.5px" data-bdir-open="${esc(firstDir)}" title="Mở thư mục mục này">📂</button>` : ""}
                <button class="btn" style="padding:2px 5px;font-size:10.5px" data-bclean="${esc(b.id)}" title="Kiểm tra & Dọn riêng mục này">🧹</button>
              </div>
            </div>`;
        })
        .join("");

      bList.querySelectorAll("[data-bucket-toggle]").forEach((chip) => {
        chip.addEventListener("click", () => {
          const bid = chip.dataset.bucketToggle;
          if (clDeepSelectedBuckets.has(bid)) clDeepSelectedBuckets.delete(bid);
          else clDeepSelectedBuckets.add(bid);
          renderBucketChips();
          syncBucketFiles();
        });
      });
      bList.querySelectorAll("[data-bdir-open]").forEach((btn) => {
        btn.addEventListener("click", (e) => { e.stopPropagation(); openCleanerPath(btn.dataset.bdirOpen, "folder"); });
      });
      bList.querySelectorAll("[data-bclean]").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          const bid = btn.dataset.bclean;
          const bObj = (app.buckets || []).find((x) => x.id === bid);
          const minAge = Number($("cl-deep-age-filter")?.value || 0);
          const bItems = (clLastDeep?.items || []).filter(
            (it) => it.app_id === app.app_id && it.bucket === bid && (minAge <= 0 || (it.age_days || 0) >= minAge)
          );
          openCleanerReviewModal(bItems, "deep", `${app.icon} ${app.app_name} → ${bObj?.title || bid}`);
        });
      });
    };

    const syncBucketFiles = () => {
      clDeepSelectedFileIds.clear();
      const minAge = Number($("cl-deep-age-filter")?.value || 0);
      (clLastDeep?.items || []).forEach((it) => {
        if (it.app_id === clActiveAppId && clDeepSelectedBuckets.has(it.bucket) && (minAge <= 0 || (it.age_days || 0) >= minAge)) {
          clDeepSelectedFileIds.add(it.id);
        }
      });
      renderDeepFilesList();
    };

    renderBucketChips();
    syncBucketFiles();
  }

  function renderDeepAppsList() {
    const list = $("cl-deep-apps-list");
    if (!list || !clLastDeep) return;
    const q = ($("cl-deep-app-search")?.value || "").trim().toLowerCase();
    const allApps = clLastDeep.apps || [];
    const maxBytes = Math.max(1, ...allApps.map((a) => a.total_bytes || 0));
    const apps = allApps.filter((a) => {
      if (!_appMatchesCat(a, clDeepAppCat)) return false;
      if (q && !`${a.app_name} ${a.kind} ${(a.roots || []).join(" ")}`.toLowerCase().includes(q)) return false;
      return true;
    });
    if ($("cl-deep-apps-title")) $("cl-deep-apps-title").textContent = `Ứng dụng (${apps.length}/${clLastDeep.apps_count})`;

    const allCard = !q && clDeepAppCat === "all"
      ? `
        <div class="cld-app-card ${clActiveAppId === "__all__" ? "selected" : ""}" data-deep-app="__all__">
          <div class="cld-app-top">
            <span class="cld-app-name">🌐 Tất cả ứng dụng (Tìm toàn bộ)</span>
            <span class="cld-app-size">${fmtBytes(clLastDeep.total_bytes)}</span>
          </div>
          <div class="cld-app-sub"><span>${clLastDeep.apps_count} ứng dụng</span><span>${(clLastDeep.items || []).length} tệp</span></div>
        </div>`
      : "";

    list.innerHTML = allCard + (!apps.length
      ? `<div class="tk-queue-empty">Không tìm thấy ứng dụng nào khớp "${esc(q)}".</div>`
      : apps
          .map((a) => {
            const pct = Math.max(4, Math.min(100, Math.round(((a.total_bytes || 0) / maxBytes) * 100)));
            return `
              <div class="cld-app-card ${a.app_id === clActiveAppId ? "selected" : ""}" data-deep-app="${esc(a.app_id)}">
                <div class="cld-app-top">
                  <span class="cld-app-name" title="${esc(a.app_name)}">${a.icon} ${esc(a.app_name)}</span>
                  <span class="cld-app-size">${fmtBytes(a.total_bytes)}</span>
                </div>
                <div class="cld-bar"><div class="cld-bar-fill" style="width:${pct}%"></div></div>
                <div class="cld-app-sub">
                  <span>${a.buckets.length} nhóm • ${a.file_count} tệp</span>
                  <span>${esc(a.kind)}</span>
                </div>
              </div>`;
          })
          .join(""));

    list.querySelectorAll("[data-deep-app]").forEach((el) => {
      el.addEventListener("click", () => selectDeepApp(el.dataset.deepApp));
    });
  }

  async function runDeepAppsScan() {
    const btn = $("cl-deep-btn-scan");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ Đang quét sâu toàn bộ ứng dụng trên máy...";
    }
    tkToast("🔬 Đang phân tích sâu dữ liệu bên trong TẤT CẢ các ứng dụng cài trên máy...");
    try {
      const r = await fetch("/api/cleaner/deep-apps-scan", { method: "POST" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Lỗi phân tích ứng dụng");
      clLastDeep = d;
      if ($("cl-deep-meta")) $("cl-deep-meta").textContent = `${d.apps_count} ứng dụng • ${fmtBytes(d.total_bytes)} (${d.scan_seconds}s)`;
      renderDeepAppsList();
      const apps = d.apps || [];
      if (apps.length) {
        const keepCur = apps.find((a) => a.app_id === clActiveAppId);
        selectDeepApp((keepCur || apps[0]).app_id);
      }
      tkToast(`✅ Đã phân tích sâu ${d.apps_count} ứng dụng (${fmtBytes(d.total_bytes)})!`, "success");
    } catch (e) {
      tkToast(e.message, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "🔬 Quét Sâu Mọi Ứng Dụng";
      }
    }
  }

  function initCleanerWorkspace() {
    if (!clInitialized) {
      clInitialized = true;
      document.querySelectorAll("#cl-subtabs [data-cl-sub]").forEach((b) => {
        b.addEventListener("click", () => setCleanerSubView(b.dataset.clSub));
      });
      $("cl-goto-deep-from-auto")?.addEventListener("click", () => setCleanerSubView("deep"));
      $("cl-goto-deep-from-sched")?.addEventListener("click", () => setCleanerSubView("deep"));

      // Deep Per-App Analyzer events
      $("cl-deep-btn-scan")?.addEventListener("click", runDeepAppsScan);
      $("cl-deep-app-search")?.addEventListener("input", renderDeepAppsList);
      $("cl-deep-age-filter")?.addEventListener("change", renderDeepFilesList);
      $("cl-deep-sort")?.addEventListener("change", renderDeepFilesList);
      $("cl-deep-q")?.addEventListener("input", renderDeepFilesList);
      $("cl-deep-toggle-rule")?.addEventListener("click", () => {
        $("cl-deep-rule-box")?.classList.toggle("hidden");
      });
      document.querySelectorAll("#cl-deep-cat-tabs [data-app-cat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          clDeepAppCat = btn.dataset.appCat || "all";
          document.querySelectorAll("#cl-deep-cat-tabs [data-app-cat]").forEach((x) => x.classList.toggle("active", x === btn));
          renderDeepAppsList();
        });
      });
      document.querySelectorAll("#cl-view-deep [data-df-quick]").forEach((btn) => {
        btn.addEventListener("click", () => {
          clDeepQuickFilter = btn.dataset.dfQuick || "all";
          document.querySelectorAll("#cl-view-deep [data-df-quick]").forEach((x) => x.classList.toggle("active", x === btn));
          renderDeepFilesList();
        });
      });
      $("cl-deep-quick-safe")?.addEventListener("click", () => {
        if (!clLastDeep) {
          runDeepAppsScan();
          return;
        }
        // Re-enable all safe buckets for the active app so 1-click always picks every safe cache item!
        if (clActiveAppId && clActiveAppId !== "__all__") {
          const app = (clLastDeep.apps || []).find((a) => a.app_id === clActiveAppId);
          if (app) {
            clDeepSelectedBuckets.clear();
            (app.buckets || []).forEach((b) => {
              if (b.safety === "safe") clDeepSelectedBuckets.add(b.id);
            });
            selectDeepApp(clActiveAppId);
          }
        }
        clDeepSelectedFileIds.clear();
        let cnt = 0;
        getFilteredDeepFiles().forEach((it) => {
          if (it.safety === "safe") {
            clDeepSelectedFileIds.add(it.id);
            cnt++;
          }
        });
        renderDeepFilesList();
        tkToast(cnt > 0 ? `🟢 Đã chọn nhanh ${cnt} tệp Cache an toàn!` : "Không có tệp Cache nào trong mục đang xem.", cnt > 0 ? "success" : "info");
      });
      $("cl-deep-sel-all")?.addEventListener("click", () => {
        getFilteredDeepFiles().forEach((it) => clDeepSelectedFileIds.add(it.id));
        renderDeepFilesList();
      });
      $("cl-deep-sel-none")?.addEventListener("click", () => {
        getFilteredDeepFiles().forEach((it) => clDeepSelectedFileIds.delete(it.id));
        renderDeepFilesList();
      });
      $("cl-deep-btn-clean")?.addEventListener("click", () => {
        const chosen = (clLastDeep?.items || []).filter((it) => clDeepSelectedFileIds.has(it.id));
        const app = (clLastDeep?.apps || []).find((a) => a.app_id === clActiveAppId);
        const title = clActiveAppId === "__all__"
          ? "Dọn chọn lọc trên Tất cả ứng dụng"
          : (app ? `Dọn chọn lọc: ${app.icon} ${app.app_name}` : "Dọn chọn lọc Ứng dụng");
        openCleanerReviewModal(chosen, "deep", title);
      });

      // Review & Preview Modal events
      $("cl-rev-close")?.addEventListener("click", () => $("modal-cleaner-review")?.classList.add("hidden"));
      $("cl-rev-cancel")?.addEventListener("click", () => $("modal-cleaner-review")?.classList.add("hidden"));
      $("cl-rev-search")?.addEventListener("input", renderCleanerReviewModal);
      $("cl-rev-confirm")?.addEventListener("click", async () => {
        const finalIds = clReviewContext.items.filter((it) => !clReviewContext.keptIds.has(it.id)).map((it) => it.id);
        if (!finalIds.length) return;
        $("modal-cleaner-review")?.classList.add("hidden");
        if (clReviewContext.source === "deep") {
          tkToast("🧹 Đang dọn an toàn các tệp đã xác nhận vào Kho Khôi Phục...");
          try {
            const r = await fetch("/api/cleaner/deep-apps-clean", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                mode: "selective",
                item_ids: finalIds,
                use_vault: $("cl-safe-vault") ? $("cl-safe-vault").checked : true,
              }),
            });
            const d = await r.json();
            if (!r.ok) throw new Error(d.detail || "Lỗi dọn dữ liệu ứng dụng");
            if (d.status) renderCleanerStatus(d.status);
            tkToast(`✅ ${d.message}`, "success");
            await runDeepAppsScan();
          } catch (e) {
            tkToast(e.message, "error");
          }
        } else {
          await runCleanerExecute({ mode: "selective", item_ids: finalIds });
        }
      });

      $("cl-prv-close")?.addEventListener("click", () => $("modal-cleaner-preview")?.classList.add("hidden"));
      $("cl-prv-ok")?.addEventListener("click", () => $("modal-cleaner-preview")?.classList.add("hidden"));
      $("cl-prv-open-folder")?.addEventListener("click", () => openCleanerPath(clPreviewActive.path, "select"));
      $("cl-prv-open-native")?.addEventListener("click", () => openCleanerPath(clPreviewActive.path, "open"));
      $("cl-prv-keep")?.addEventListener("click", () => {
        if (clPreviewActive.id) {
          clSelectedFileIds.delete(clPreviewActive.id);
          clDeepSelectedFileIds.delete(clPreviewActive.id);
          clReviewContext.keptIds.add(clPreviewActive.id);
          renderCleanerFilesList();
          renderDeepFilesList();
          if (!$("modal-cleaner-review")?.classList.contains("hidden")) renderCleanerReviewModal();
          tkToast("🛡️ Đã đánh dấu GIỮ LẠI tệp này (loại khỏi danh sách xóa)!", "success");
        }
        $("modal-cleaner-preview")?.classList.add("hidden");
      });
      $("cl-deep-save-rule")?.addEventListener("click", async () => {
        const app = (clLastDeep?.apps || []).find((a) => a.app_id === clActiveAppId);
        const buckets = Array.from(clDeepSelectedBuckets);
        if (!app || !buckets.length) {
          tkToast("Hãy tick ít nhất 1 loại dữ liệu bên trong ứng dụng trước khi lưu luật!", "error");
          return;
        }
        const newRule = {
          id: `rule_${Date.now().toString(36)}`,
          app_id: app.app_id,
          app_name: `${app.icon} ${app.app_name}`,
          buckets,
          min_age_days: Math.max(0, Number($("cl-deep-rule-days")?.value) || 0),
          apply_auto: !!$("cl-deep-rule-auto")?.checked,
          apply_schedule: !!$("cl-deep-rule-sched")?.checked,
          enabled: true,
        };
        // Replace existing rule for same app if present, else append
        clAppRules = [...clAppRules.filter((r) => r.app_id !== app.app_id), newRule];
        await saveCleanerConfig(`✅ Đã lưu luật dọn sâu cho ${app.app_name} (áp dụng cho Tự động / Lên lịch)!`);
      });

      $("cl-btn-scan")?.addEventListener("click", runCleanerScan);
      $("cl-btn-clean-safe")?.addEventListener("click", () => {
        const safeItems = (clLastScan?.items || []).filter((it) => it.safety === "safe");
        openCleanerReviewModal(safeItems, "scan", "Dọn nhanh các mục 🟢 An toàn trên toàn ổ");
      });
      $("cl-btn-clean-selected")?.addEventListener("click", () => {
        const selItems = (clLastScan?.items || []).filter((it) => clSelectedFileIds.has(it.id));
        openCleanerReviewModal(selItems, "scan", "Dọn chọn lọc trên toàn ổ");
      });
      $("cl-cat-safe-sel")?.addEventListener("click", () => {
        clSelectedFileIds.clear();
        (clLastScan?.items || []).forEach((it) => { if (it.safety === "safe") clSelectedFileIds.add(it.id); });
        document.querySelectorAll(".cl-cat-chk").forEach((cb) => {
          const cat = (clLastScan?.categories || []).find((c) => c.id === cb.dataset.catId);
          cb.checked = Boolean(cat && cat.safety === "safe" && cat.file_count > 0);
        });
        renderCleanerFilesList();
      });
      $("cl-sel-all")?.addEventListener("click", () => {
        getFilteredCleanerFiles().forEach((it) => clSelectedFileIds.add(it.id));
        renderCleanerFilesList();
      });
      $("cl-sel-none")?.addEventListener("click", () => {
        getFilteredCleanerFiles().forEach((it) => clSelectedFileIds.delete(it.id));
        renderCleanerFilesList();
      });
      ["cl-filter-cat", "cl-filter-drive"].forEach((id) => $(id)?.addEventListener("change", renderCleanerFilesList));
      $("cl-filter-q")?.addEventListener("input", renderCleanerFilesList);
      $("cl-safe-vault")?.addEventListener("change", () => saveCleanerConfig("🛡️ Đã cập nhật chế độ Kho Khôi Phục!"));

      // Auto & Schedule
      $("cl-auto-save")?.addEventListener("click", () => saveCleanerConfig("🤖 Đã lưu cấu hình Dọn Tự Động!"));
      $("cl-auto-run-now")?.addEventListener("click", async () => {
        await runCleanerScan();
        await runCleanerExecute({ mode: "auto", safe_only: true });
        await fetch("/api/cleaner/run-app-rules", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ trigger: "auto" }),
        }).catch(() => {});
        await refreshCleanerStatus();
      });
      $("cl-sched-freq")?.addEventListener("change", syncScheduleFreqInputs);
      $("cl-sched-save")?.addEventListener("click", () => saveCleanerConfig("🗓️ Đã lưu Lịch Dọn Rác định kỳ!"));
      $("cl-sched-run-now")?.addEventListener("click", async () => {
        const cats = Array.from(document.querySelectorAll("#cl-sched-cats input:checked")).map((cb) => cb.value);
        await runCleanerScan();
        await runCleanerExecute({ mode: "scheduled", category_ids: cats, safe_only: true });
        await fetch("/api/cleaner/run-app-rules", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ trigger: "scheduled" }),
        }).catch(() => {});
        await refreshCleanerStatus();
      });

      // Recovery
      document.querySelectorAll(".cl-rec-preset").forEach((b) => {
        b.addEventListener("click", () => applyRecoveryTimePreset(b.dataset.recPreset));
      });
      $("cl-rec-search")?.addEventListener("click", searchCleanerRecovery);
      $("cl-rec-drive")?.addEventListener("change", searchCleanerRecovery);
      $("cl-rec-source")?.addEventListener("change", searchCleanerRecovery);
      $("cl-rec-q")?.addEventListener("keydown", (e) => { if (e.key === "Enter") searchCleanerRecovery(); });
      $("cl-rec-restore-sel")?.addEventListener("click", () => restoreCleanerItems(Array.from(clRecSelectedIds), null));
      $("cl-rec-purge-all")?.addEventListener("click", async () => {
        if (!confirm("Xóa vĩnh viễn toàn bộ tệp trong Kho Khôi Phục HyperClean? Sau khi xóa vĩnh viễn sẽ không thể khôi phục các tệp này nữa!")) return;
        const r = await fetch("/api/cleaner/purge-vault", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        if (r.ok) {
          const d = await r.json();
          if (d.status) renderCleanerStatus(d.status);
          tkToast(`🔥 Đã xóa vĩnh viễn ${d.removed} tệp (${fmtBytes(d.freed_bytes)}) khỏi Kho Khôi Phục.`, "info");
          searchCleanerRecovery();
        }
      });
    }
    refreshCleanerStatus();
  }

  // =========================================================================
  // WORKSPACE 8: HYPERNOTE — DESKTOP STICKY NOTES, SCHEDULE, BELL & UNLIMITED REPORTS
  // =========================================================================
  let hnInitialized = false;
  let hnState = null;
  let hnFilter = "all";
  let hnSelectedColor = "yellow";
  let hnSelectedSticker = "📌";
  let hnOpenReports = new Set();
  let hnPollId = null;
  let hnLastSoundsSig = "";
  let hnLastThemesSig = "";

  function fmtNoteTimer(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function applyBoardThemeClass(themeId) {
    const stage = $("hn-board-stage");
    if (!stage) return;
    Array.from(stage.classList).forEach((c) => {
      if (c.startsWith("hn-board-theme-")) stage.classList.remove(c);
    });
    stage.classList.add(`hn-board-theme-${themeId || "dark_note"}`);
  }

  function renderNotesThemes(themes, activeTheme) {
    const box = $("hn-theme-picker");
    if (!box || !Array.isArray(themes)) return;
    const sig = JSON.stringify([themes, activeTheme]);
    if (sig === hnLastThemesSig) return;
    hnLastThemesSig = sig;
    box.innerHTML =
      `<span style="font-size:11.5px;font-weight:700;opacity:0.88">🎨 Mẫu Note:</span>` +
      themes
        .map(
          (th) => `
        <button type="button" class="hn-theme-chip ${th.id === activeTheme ? "active" : ""}" data-hn-theme="${esc(th.id)}">
          <span class="hn-theme-swatch" style="background:${esc(th.preview)};border-color:${esc(th.accent)}"></span>
          <span>${esc(th.name)}</span>
        </button>`
        )
        .join("");
    box.querySelectorAll("[data-hn-theme]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const tid = btn.dataset.hnTheme || "dark_note";
        applyBoardThemeClass(tid);
        const r = await fetch("/api/notes/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ widget_theme: tid }),
        });
        if (r.ok) {
          renderNotesState(await r.json(), false);
          tkToast(`🎨 Đã đổi mẫu Giấy Note (đồng bộ cả Desktop)!`, "success");
        }
      });
    });
  }

  function renderNotesSounds(sounds, activeSound) {
    const sel = $("hn-cfg-sound");
    const listBox = $("hn-custom-sounds-list");
    if (!sel || !sounds) return;
    const sig = JSON.stringify([sounds, activeSound]);
    if (sig === hnLastSoundsSig) return;
    hnLastSoundsSig = sig;

    const custom = sounds.custom || [];
    const builtin = sounds.builtin || [];
    const opts = [];
    if (custom.length) {
      opts.push(
        `<optgroup label="🎶 Âm thanh riêng của bạn">${custom
          .map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`)
          .join("")}</optgroup>`
      );
    }
    opts.push(
      `<optgroup label="🔔 Âm thanh có sẵn">${builtin
        .map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`)
        .join("")}</optgroup>`
    );
    sel.innerHTML = opts.join("");
    sel.value = activeSound || "chime";

    if (listBox) {
      if (!custom.length) {
        listBox.innerHTML = "";
      } else {
        listBox.innerHTML = custom
          .map(
            (s) => `
          <div class="hn-snd-row">
            <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(s.name)}</span>
            <div style="display:flex;gap:4px;flex-shrink:0">
              <button type="button" class="btn" data-hn-splay="${esc(s.id)}" style="padding:2px 6px;font-size:10.5px" title="Nghe thử">🔊</button>
              <button type="button" class="btn" data-hn-sdel="${esc(s.id)}" style="padding:2px 6px;font-size:10.5px;color:#f87171" title="Xóa âm thanh">🗑️</button>
            </div>
          </div>`
          )
          .join("");
        listBox.querySelectorAll("[data-hn-splay]").forEach((b) => {
          b.addEventListener("click", async () => {
            await fetch("/api/notes/timer", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ action: "test_bell", sound_id: b.dataset.hnSplay }),
            });
          });
        });
        listBox.querySelectorAll("[data-hn-sdel]").forEach((b) => {
          b.addEventListener("click", async () => {
            const r = await fetch(`/api/notes/sounds/${encodeURIComponent(b.dataset.hnSdel)}`, { method: "DELETE" });
            if (r.ok) {
              const d = await r.json();
              hnLastSoundsSig = "";
              if (d.state) renderNotesState(d.state, false);
              tkToast("Đã xóa âm thanh tùy chỉnh.", "info");
            }
          });
        });
      }
    }
  }

  function renderNotesState(data, isPoll = false) {
    if (!data) return;
    hnState = data;
    const cfg = data.config || {};
    const tm = data.timer || {};
    const st = data.stats || {};

    applyBoardThemeClass(cfg.widget_theme || "dark_note");
    renderNotesThemes(data.themes || [], cfg.widget_theme || "dark_note");
    if (document.activeElement !== $("hn-cfg-sound")) {
      renderNotesSounds(data.sounds, cfg.bell_sound || "chime");
    }

    if (!isPoll) {
      if ($("hn-cfg-work")) $("hn-cfg-work").value = cfg.work_minutes ?? 45;
      if ($("hn-cfg-break")) $("hn-cfg-break").value = cfg.break_minutes ?? 10;
      if ($("hn-cfg-sound")) $("hn-cfg-sound").value = cfg.bell_sound || "chime";
      if ($("hn-cfg-bell")) $("hn-cfg-bell").checked = cfg.bell_enabled !== false;
      if ($("hn-cfg-autobreak")) $("hn-cfg-autobreak").checked = cfg.auto_start_break !== false;
      if ($("hn-cfg-autoopen")) $("hn-cfg-autoopen").checked = !!cfg.widget_auto_open;
      if ($("hn-date") && !$("hn-date").value) $("hn-date").value = data.today || new Date().toISOString().slice(0, 10);
    }

    const clk = $("hn-clock");
    const ph = $("hn-phase-lbl");
    if (clk) {
      clk.textContent = fmtNoteTimer(tm.remaining_sec);
      clk.classList.toggle("is-break", tm.phase === "break");
    }
    if (ph) {
      if (tm.phase === "work") ph.textContent = tm.running ? `⚡ Đang làm việc (Phiên #${(tm.cycles_done || 0) + 1})` : "⏸️ Đang tạm dừng làm việc";
      else if (tm.phase === "break") ph.textContent = tm.running ? "☕ Đang nghỉ giữa quãng — thư giãn nhé!" : "⏸️ Tạm dừng giờ nghỉ";
      else ph.textContent = `⏱️ Sẵn sàng (${cfg.work_minutes || 45}p làm / ${cfg.break_minutes || 10}p nghỉ)`;
    }

    if ($("hn-stat-pill")) {
      $("hn-stat-pill").textContent = `✅ ${st.done || 0}/${st.total || 0} (${st.completion_pct || 0}%) • 📋 ${st.total_reports || 0} báo cáo`;
    }
    const wBtn = $("hn-btn-widget");
    if (wBtn) {
      wBtn.textContent = data.widget_running ? "✅ Đang hiện Giấy Note Desktop (Bấm ẩn)" : "📌 Bật Bảng Giấy Note trên Desktop";
      wBtn.className = data.widget_running ? "btn btn-accent-soft" : "btn btn-primary";
    }

    const alBar = $("hn-alerts-bar");
    const latestAl = (data.alerts || [])[0];
    if (alBar) {
      if (latestAl && (Date.now() / 1000 - Number(latestAl.ts || 0)) < 25) {
        alBar.innerHTML = `<strong>${esc(latestAl.title)}</strong> — ${esc(latestAl.message)} <span style="opacity:0.75">(${esc(latestAl.time)})</span>`;
        alBar.classList.remove("hidden");
      } else {
        alBar.classList.add("hidden");
      }
    }

    // Avoid clobbering active report text inputs during background polling
    const ae = document.activeElement;
    if (isPoll && ae && ae.closest("#hn-notes-grid") && (ae.tagName === "INPUT" || ae.tagName === "TEXTAREA")) {
      return;
    }
    renderNotesCards();
  }

  function renderNotesCards() {
    const grid = $("hn-notes-grid");
    if (!grid || !hnState) return;
    const today = hnState.today || new Date().toISOString().slice(0, 10);
    const q = ($("hn-search")?.value || "").trim().toLowerCase();
    const tasks = (hnState.tasks || []).filter((t) => {
      if (hnFilter === "today" && t.date !== today) return false;
      if (hnFilter === "active" && t.status === "done") return false;
      if (hnFilter === "done" && t.status !== "done") return false;
      if (hnFilter === "auto" && (!t.auto_check || t.auto_check.type === "none")) return false;
      if (q) {
        const repTxt = (t.reports || []).map((r) => r.content).join(" ");
        if (!`${t.title} ${t.notes} ${t.category} ${repTxt}`.toLowerCase().includes(q)) return false;
      }
      return true;
    });

    if (!tasks.length) {
      grid.innerHTML = `<div class="tk-queue-empty" style="grid-column:1/-1">Không có nhiệm vụ nào trong mục này — hãy thêm nhiệm vụ mới ở cột bên trái!</div>`;
      return;
    }

    const prioMap = { high: "🔴 Gấp", medium: "🟡 Vừa", low: "🟢 Nhẹ" };
    grid.innerHTML = tasks
      .map((t) => {
        const done = t.status === "done";
        const reps = t.reports || [];
        const ac = t.auto_check || { type: "none" };
        const hasAc = ac.type && ac.type !== "none";
        const repOpen = hnOpenReports.has(t.id);
        const timeStr = (t.start_time || t.end_time) ? `🕒 ${t.start_time || "--:--"} → ${t.end_time || "--:--"}` : "";
        return `
          <div class="hn-note-card col-${esc(t.color || "yellow")} ${done ? "is-done" : ""}" data-hn-card="${esc(t.id)}">
            <div class="hn-note-head">
              <input type="checkbox" class="hn-tchk" data-hn-tid="${esc(t.id)}" ${done ? "checked" : ""} style="width:16px;height:16px;margin-top:2px;cursor:pointer" />
              <div style="flex:1;min-width:0">
                <div class="hn-note-title">${esc(t.sticker || "📌")} ${esc(t.title)}</div>
                <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px;font-size:10.8px;color:#cbd5e1">
                  ${t.date ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">📅 ${esc(t.date)}</span>` : ""}
                  ${timeStr ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">${esc(timeStr)}</span>` : ""}
                  <span class="tk-tag" style="font-size:10px;padding:1px 6px">${prioMap[t.priority] || "🟡 Vừa"}</span>
                  <span class="tk-tag" style="font-size:10px;padding:1px 6px">${esc(t.category || "Công việc")}</span>
                </div>
              </div>
              <button class="btn" data-hn-del="${esc(t.id)}" style="padding:2px 6px;font-size:11px" title="Xóa nhiệm vụ">🗑️</button>
            </div>
            ${t.notes ? `<div style="font-size:11.8px;color:#cbd5e1;white-space:pre-wrap">${esc(t.notes)}</div>` : ""}
            <div style="display:flex;align-items:center;gap:8px">
              <div class="cld-bar" style="flex:1;height:6px"><div class="cld-bar-fill" style="width:${t.progress_pct || 0}%"></div></div>
              <strong style="font-size:11px;color:#38bdf8">${t.progress_pct || 0}%</strong>
            </div>
            ${hasAc ? `
              <div style="font-size:11px;color:#7dd3fc;background:rgba(14,165,233,0.1);padding:5px 8px;border-radius:7px;display:flex;justify-content:space-between;align-items:center;gap:6px">
                <span style="min-width:0;overflow:hidden;text-overflow:ellipsis">${esc(ac.last_note || `🤖 Tự kiểm tra: ${ac.type} (${ac.target || t.end_time || ""})`)}</span>
                <button class="btn" data-hn-check="${esc(t.id)}" style="padding:2px 7px;font-size:10.5px;flex-shrink:0">🔍 Kiểm tra PC</button>
              </div>` : ""}
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">
              <div style="display:flex;gap:5px;flex-wrap:wrap">
                <button class="btn" data-hn-rep-toggle="${esc(t.id)}" style="padding:3px 9px;font-size:11.2px">📋 Báo cáo (${reps.length})</button>
                ${!done ? `<button class="btn" data-hn-focus="${esc(t.id)}" style="padding:3px 8px;font-size:11.2px" title="Bấm giờ làm nhiệm vụ này">▶ Làm ngay</button>` : ""}
              </div>
              <span style="font-size:10.5px;color:#94a3b8">${done && t.completed_at ? `✅ ${esc(t.completed_at)}` : (t.pinned_desktop ? "📌 Trên Desktop" : "")}</span>
            </div>
            ${repOpen ? `
              <div class="hn-reports-box">
                <div style="display:flex;gap:5px;align-items:center">
                  <input type="text" class="hn-rep-inp" data-hn-rinp="${esc(t.id)}" placeholder="Ghi báo cáo tiến độ (không giới hạn số lần)..." style="flex:1;padding:5px 8px;font-size:11.5px" />
                  <input type="number" class="hn-rep-pct" data-hn-rpct="${esc(t.id)}" min="0" max="100" value="${Math.min(100, (t.progress_pct || 0) + 25)}" style="width:54px;padding:4px 5px;font-size:11.5px;text-align:center" title="Tiến độ % (100% sẽ tự tick xong!)" />
                  <button class="btn btn-primary" data-hn-radd="${esc(t.id)}" style="padding:5px 9px;font-size:11.5px">Gửi</button>
                </div>
                ${reps.length ? reps.map((r) => `
                  <div class="hn-rep-item">
                    <div><strong style="color:#38bdf8">[${esc(r.time)} · ${r.progress_pct}%]</strong> ${esc(r.content)}</div>
                    <button class="btn-link" data-hn-rdel="${esc(t.id)}|${esc(r.id)}" style="font-size:11px;color:#f87171">✕</button>
                  </div>`).join("") : `<div style="font-size:11px;color:#94a3b8">Chưa có dòng báo cáo nào — nhập ở trên (nhập 100% sẽ tự động tick hoàn thành!).</div>`}
              </div>` : ""}
          </div>`;
      })
      .join("");

    grid.querySelectorAll(".hn-tchk").forEach((cb) => {
      cb.addEventListener("change", async () => {
        const r = await fetch(`/api/notes/tasks/${encodeURIComponent(cb.dataset.hnTid)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: cb.checked ? "done" : "pending" }),
        });
        if (r.ok) renderNotesState((await r.json()).state, false);
      });
    });
    grid.querySelectorAll("[data-hn-del]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await fetch(`/api/notes/tasks/${encodeURIComponent(b.dataset.hnDel)}`, { method: "DELETE" });
        if (r.ok) { renderNotesState((await r.json()).state, false); tkToast("Đã xóa nhiệm vụ.", "info"); }
      });
    });
    grid.querySelectorAll("[data-hn-check]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await fetch(`/api/notes/tasks/${encodeURIComponent(b.dataset.hnCheck)}/check-now`, { method: "POST" });
        const d = await r.json();
        if (r.ok) {
          if (d.state) renderNotesState(d.state, false);
          tkToast(d.note || "Đã kiểm tra trên máy tính!", d.completed ? "success" : "info");
        }
      });
    });
    grid.querySelectorAll("[data-hn-focus]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await fetch("/api/notes/timer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "start_work", task_id: b.dataset.hnFocus }),
        });
        if (r.ok) { renderNotesState(await r.json(), false); tkToast("⚡ Đã bật đồng hồ tập trung làm nhiệm vụ!", "success"); }
      });
    });
    grid.querySelectorAll("[data-hn-rep-toggle]").forEach((b) => {
      b.addEventListener("click", () => {
        const id = b.dataset.hnRepToggle;
        if (hnOpenReports.has(id)) hnOpenReports.delete(id);
        else hnOpenReports.add(id);
        renderNotesCards();
      });
    });
    grid.querySelectorAll("[data-hn-radd]").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = b.dataset.hnRadd;
        const inp = grid.querySelector(`[data-hn-rinp="${id}"]`);
        const pctEl = grid.querySelector(`[data-hn-rpct="${id}"]`);
        const txt = (inp?.value || "").trim();
        if (!txt) return tkToast("Hãy nhập nội dung báo cáo!", "error");
        const r = await fetch(`/api/notes/tasks/${encodeURIComponent(id)}/reports`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ content: txt, progress_pct: Number(pctEl?.value ?? 50) }),
        });
        const d = await r.json();
        if (r.ok) {
          if (d.state) renderNotesState(d.state, false);
          tkToast("✅ Đã lưu báo cáo nhiệm vụ!", "success");
        } else tkToast(d.detail || "Lỗi lưu báo cáo", "error");
      });
    });
    grid.querySelectorAll("[data-hn-rdel]").forEach((b) => {
      b.addEventListener("click", async () => {
        const [tid, rid] = b.dataset.hnRdel.split("|");
        const r = await fetch(`/api/notes/tasks/${encodeURIComponent(tid)}/reports/${encodeURIComponent(rid)}`, { method: "DELETE" });
        if (r.ok) renderNotesState((await r.json()).state, false);
      });
    });
  }

  async function refreshNotesState(isPoll = false) {
    try {
      const r = await fetch("/api/notes/state");
      if (r.ok) renderNotesState(await r.json(), isPoll);
    } catch {}
  }

  function initNotesWorkspace() {
    if (!hnInitialized) {
      hnInitialized = true;
      // Left Studio Tabs (Add Task vs Bell & Sound Settings — prevents awkward scrolling/clipping!)
      document.querySelectorAll(".hn-left-tabs [data-hn-ltab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const mode = btn.dataset.hnLtab || "create";
          document.querySelectorAll(".hn-left-tabs [data-hn-ltab]").forEach((x) => x.classList.toggle("active", x === btn));
          $("hn-left-create")?.classList.toggle("hidden", mode !== "create");
          $("hn-left-settings")?.classList.toggle("hidden", mode !== "settings");
        });
      });
      // Full-Width Board Expand Toggle
      $("hn-btn-expand-board")?.addEventListener("click", () => {
        const lay = $("hn-layout");
        if (!lay) return;
        const expanded = lay.classList.toggle("board-expanded");
        const b = $("hn-btn-expand-board");
        if (b) b.textContent = expanded ? "⤡ Hiện bảng thêm" : "⤢ Toàn màn hình";
      });
      document.querySelectorAll("#hn-color-picker .hn-cdot").forEach((dot) => {
        dot.addEventListener("click", () => {
          hnSelectedColor = dot.dataset.col || "yellow";
          document.querySelectorAll("#hn-color-picker .hn-cdot").forEach((x) => x.classList.toggle("active", x === dot));
        });
      });
      document.querySelectorAll("#hn-sticker-picker .hn-sticker-btn").forEach((b) => {
        b.addEventListener("click", () => {
          hnSelectedSticker = b.dataset.st || "📌";
          document.querySelectorAll("#hn-sticker-picker .hn-sticker-btn").forEach((x) => x.classList.toggle("active", x === b));
        });
      });
      document.querySelectorAll("#hn-quick-slots [data-hn-slot]").forEach((b) => {
        b.addEventListener("click", () => {
          const v = b.dataset.hnSlot;
          const pad2 = (n) => String(n).padStart(2, "0");
          const now = new Date();
          if (v === "morning") {
            if ($("hn-start")) $("hn-start").value = "08:00";
            if ($("hn-end")) $("hn-end").value = "11:30";
          } else if (v === "afternoon") {
            if ($("hn-start")) $("hn-start").value = "13:30";
            if ($("hn-end")) $("hn-end").value = "17:30";
          } else if (v === "evening") {
            if ($("hn-start")) $("hn-start").value = "19:30";
            if ($("hn-end")) $("hn-end").value = "22:00";
          } else {
            const mins = Number(v) || 60;
            const end = new Date(now.getTime() + mins * 60000);
            if ($("hn-start")) $("hn-start").value = `${pad2(now.getHours())}:${pad2(now.getMinutes())}`;
            if ($("hn-end")) $("hn-end").value = `${pad2(end.getHours())}:${pad2(end.getMinutes())}`;
          }
          if ($("hn-date") && !$("hn-date").value) $("hn-date").value = now.toISOString().slice(0, 10);
        });
      });
      $("hn-ac-type")?.addEventListener("change", () => {
        const v = $("hn-ac-type").value;
        $("hn-ac-extra")?.classList.toggle("hidden", v !== "file_exists" && v !== "process_used");
        $("hn-ac-min-wrap")?.classList.toggle("hidden", v !== "process_used");
        if ($("hn-ac-target")) {
          $("hn-ac-target").placeholder = v === "file_exists"
            ? "Nhập đường dẫn tệp/thư mục đích (VD: D:\\BaoCao.docx)"
            : "Nhập tên ứng dụng (VD: WINWORD, Code, EXCEL, chrome)";
        }
      });
      $("hn-btn-add")?.addEventListener("click", async () => {
        const title = ($("hn-title")?.value || "").trim();
        if (!title) return tkToast("Hãy nhập tên nhiệm vụ!", "error");
        const r = await fetch("/api/notes/tasks", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title,
            notes: $("hn-notes")?.value || "",
            date: $("hn-date")?.value || "",
            start_time: $("hn-start")?.value || "",
            end_time: $("hn-end")?.value || "",
            category: $("hn-cat")?.value || "Công việc",
            priority: $("hn-prio")?.value || "medium",
            color: hnSelectedColor,
            sticker: hnSelectedSticker,
            pinned_desktop: !!$("hn-pin-desktop")?.checked,
            auto_check_type: $("hn-ac-type")?.value || "none",
            auto_check_target: $("hn-ac-target")?.value || "",
            auto_check_minutes: Number($("hn-ac-min")?.value || 25),
          }),
        });
        const d = await r.json();
        if (!r.ok) return tkToast(d.detail || "Không thêm được nhiệm vụ", "error");
        if ($("hn-title")) $("hn-title").value = "";
        if ($("hn-notes")) $("hn-notes").value = "";
        renderNotesState(d.state, false);
        tkToast("📝 Đã ghim nhiệm vụ lên Giấy Note & Lịch trình!", "success");
      });
      const sendTimer = async (action) => {
        const r = await fetch("/api/notes/timer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action }),
        });
        if (r.ok) renderNotesState(await r.json(), false);
      };
      $("hn-tm-work")?.addEventListener("click", () => sendTimer("start_work"));
      $("hn-tm-break")?.addEventListener("click", () => sendTimer("start_break"));
      $("hn-tm-pause")?.addEventListener("click", () => sendTimer(hnState?.timer?.running ? "pause" : "resume"));
      $("hn-tm-reset")?.addEventListener("click", () => sendTimer("reset"));
      $("hn-tm-bell")?.addEventListener("click", () => {
        const sid = $("hn-cfg-sound")?.value || "";
        fetch("/api/notes/timer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "test_bell", sound_id: sid }),
        }).then((r) => r.ok ? r.json() : null).then((d) => { if (d) renderNotesState(d, false); });
        tkToast("🔔 Đang phát chuông thử nghiệm!", "info");
      });
      $("hn-snd-preview")?.addEventListener("click", () => {
        const sid = $("hn-cfg-sound")?.value || "chime";
        fetch("/api/notes/timer", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action: "test_bell", sound_id: sid }),
        });
        tkToast("🔊 Đang phát thử âm thanh đã chọn!", "info");
      });
      $("hn-snd-upload-btn")?.addEventListener("click", () => $("hn-sound-file")?.click());
      $("hn-sound-file")?.addEventListener("change", async (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        try {
          tkToast(`⏳ Đang xử lý âm thanh "${file.name}"...`, "info");
          const dataUrl = await readFileAsDataUrl(file);
          const r = await fetch("/api/notes/sounds/upload", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ filename: file.name, name: file.name.replace(/\.[^.]+$/, ""), data_url: dataUrl, activate: true }),
          });
          const d = await r.json();
          if (!r.ok) return tkToast(d.detail || "Không thêm được âm thanh!", "error");
          hnLastSoundsSig = "";
          if (d.state) renderNotesState(d.state, false);
          tkToast(`🎶 Đã thêm & kích hoạt âm thanh "${d.sound?.name || file.name}"!`, "success");
        } catch (err) {
          tkToast(`Lỗi tải âm thanh: ${err.message}`, "error");
        } finally {
          e.target.value = "";
        }
      });

      $("hn-btn-widget")?.addEventListener("click", async () => {
        const r = await fetch("/api/notes/widget/toggle", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        const d = await r.json();
        if (r.ok) {
          tkToast(d.message || "Đã bật/tắt Bảng Giấy Note Desktop!", "success");
          refreshNotesState(false);
        }
      });
      $("hn-cfg-save")?.addEventListener("click", async () => {
        const r = await fetch("/api/notes/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            work_minutes: Number($("hn-cfg-work")?.value || 45),
            break_minutes: Number($("hn-cfg-break")?.value || 10),
            bell_sound: $("hn-cfg-sound")?.value || "chime",
            bell_enabled: !!$("hn-cfg-bell")?.checked,
            auto_start_break: !!$("hn-cfg-autobreak")?.checked,
            widget_auto_open: !!$("hn-cfg-autoopen")?.checked,
          }),
        });
        if (r.ok) { renderNotesState(await r.json(), false); tkToast("✅ Đã lưu cấu hình Chuông & Giờ làm việc/nghỉ!", "success"); }
      });
      document.querySelectorAll("#hn-filter-tabs [data-hn-f]").forEach((b) => {
        b.addEventListener("click", () => {
          hnFilter = b.dataset.hnF || "all";
          document.querySelectorAll("#hn-filter-tabs [data-hn-f]").forEach((x) => x.classList.toggle("active", x === b));
          renderNotesCards();
        });
      });
      $("hn-search")?.addEventListener("input", renderNotesCards);
      hnPollId = setInterval(() => {
        if (tk.open && tk.activeTab === "notes") refreshNotesState(true);
      }, 1500);
    }
    refreshNotesState(false);
  }

  // =========================================================================
  // WORKSPACE 9: HYPERNET — HOME CONNECTED DEVICES & TWO-WAY PERMISSION HUB
  // =========================================================================
  let hdInitialized = false;
  let hdState = null;
  let hdFilter = "all";
  let hdOpenPerms = new Set();
  let hdPollId = null;
  let hdLastQrUrl = "";

  async function refreshDevicesQr() {
    try {
      const r = await fetch("/api/devices/hub/qr");
      if (!r.ok) return;
      const d = await r.json();
      if ($("hd-pin-code")) $("hd-pin-code").textContent = d.pin || "------";
      if ($("hd-pair-url")) $("hd-pair-url").textContent = d.url || "";
      if ($("hd-qr-img") && d.data_url) {
        $("hd-qr-img").src = d.data_url;
        hdLastQrUrl = d.url || "";
      }
    } catch {}
  }

  function renderDevicesState(data, isPoll = false) {
    if (!data) return;
    hdState = data;
    const net = data.network || {};
    const wifi = net.wifi || {};
    const st = data.stats || {};
    const cfg = data.config || {};

    const linkParts = [];
    if (wifi.ssid) {
      linkParts.push(`📶 Wi-Fi: ${wifi.ssid}`);
      if (wifi.band) linkParts.push(wifi.band);
      if (wifi.signal) linkParts.push(`Sóng ${wifi.signal}`);
      if (wifi.rx_mbps) linkParts.push(`${wifi.rx_mbps} Mbps`);
    } else {
      linkParts.push(`🔌 ${net.active_channel || "LAN / Ethernet"}`);
    }
    if ($("hd-link-pill")) $("hd-link-pill").textContent = linkParts.join(" • ");
    if ($("hd-net-sub")) {
      $("hd-net-sub").textContent = `PC: ${net.hostname || "--"} (${net.local_ip || "--"}) • Gateway Router: ${net.gateway_ip || "--"} • Mạng: ${net.cidr || "--"} • Quét lúc: ${data.last_scan_at || "Chưa quét"}`;
    }
    const rBtn = $("hd-btn-router");
    if (rBtn) {
      if (net.gateway_ip) {
        rBtn.href = `http://${net.gateway_ip}`;
        rBtn.classList.remove("hidden");
      } else {
        rBtn.classList.add("hidden");
      }
    }

    if ($("hd-st-online")) $("hd-st-online").textContent = `🟢 Trực tuyến: ${st.online || 0}/${st.total || 0}`;
    if ($("hd-st-lan")) $("hd-st-lan").textContent = `📶 Wi-Fi/LAN: ${st.wifi_lan || 0}`;
    if ($("hd-st-usb")) $("hd-st-usb").textContent = `🔌 USB/Cáp: ${st.usb || 0}`;
    if ($("hd-st-bt")) $("hd-st-bt").textContent = `🔵 Bluetooth: ${st.bluetooth || 0}`;
    if ($("hd-st-pending")) $("hd-st-pending").textContent = `⏳ Chờ duyệt quyền: ${st.pending || 0}`;
    if ($("hd-st-trusted")) $("hd-st-trusted").textContent = `✅ Tin cậy: ${st.trusted || 0}`;

    // Pairing Hub state
    const hubOn = !!data.pairing_hub_running;
    if ($("hd-hub-pill")) {
      $("hd-hub-pill").textContent = hubOn ? "🟢 Đang mở" : "Đang tắt";
      $("hd-hub-pill").className = hubOn ? "tk-tag clean" : "tk-tag";
    }
    if ($("hd-btn-hub-toggle")) {
      $("hd-btn-hub-toggle").textContent = hubOn ? "🔒 Tắt Cổng Cấp quyền Nội bộ" : "🔗 Bật Cổng Cấp quyền Thiết bị trong Nhà";
      $("hd-btn-hub-toggle").className = hubOn ? "btn" : "btn btn-primary";
    }
    $("hd-hub-box")?.classList.toggle("hidden", !hubOn);
    if (hubOn) {
      if ($("hd-pin-code")) $("hd-pin-code").textContent = data.pairing_pin || "------";
      if ($("hd-pair-url")) $("hd-pair-url").textContent = data.pairing_url || "";
      if ($("hd-qr-img") && (hdLastQrUrl !== (data.pairing_url || "") || !$("hd-qr-img").src.startsWith("data:"))) {
        refreshDevicesQr();
      }
    }

    // Prominent Top Banner for incoming Two-Way QR Pairing Requests!
    const pBanner = $("hd-pending-banner");
    const pendReqs = data.pending_pair_requests || [];
    if (pBanner) {
      if (pendReqs.length) {
        pBanner.classList.remove("hidden");
        pBanner.innerHTML = pendReqs
          .map(
            (d) => `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:9px 12px;border-radius:10px;background:rgba(245,158,11,0.16);border:1.5px solid rgba(251,191,36,0.72)">
            <div style="font-size:12.5px;color:#fef08a">
              <strong>🤝 Yêu cầu cấp quyền 2 chiều từ "${esc(d.custom_name)}"</strong> (${esc(d.ip)}) — Thiết bị đã xác nhận đồng ý, chờ bạn duyệt!
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button class="btn btn-primary" data-hd-quick-app="${esc(d.id)}|trusted" style="padding:5px 11px;font-size:11.8px;font-weight:700">✅ Duyệt &amp; Cấp quyền ngay</button>
              <button class="btn" data-hd-quick-app="${esc(d.id)}|blocked" style="padding:5px 9px;font-size:11.8px;color:#f87171">🚫 Từ chối</button>
            </div>
          </div>`
          )
          .join("");
        pBanner.querySelectorAll("[data-hd-quick-app]").forEach((b) => {
          b.addEventListener("click", async () => {
            const [did, trust] = b.dataset.hdQuickApp.split("|");
            const r = await fetch(`/api/devices/${encodeURIComponent(did)}`, {
              method: "PUT",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ trust }),
            });
            if (r.ok) {
              const res = await r.json();
              if (res.state) renderDevicesState(res.state, false);
              tkToast(trust === "trusted" ? "✅ Đã duyệt & cấp quyền 2 chiều thành công!" : "🚫 Đã từ chối yêu cầu kết nối.", trust === "trusted" ? "success" : "info");
            }
          });
        });
      } else {
        pBanner.classList.add("hidden");
        pBanner.innerHTML = "";
      }
    }

    if (!isPoll) {
      if ($("hd-cfg-auto")) $("hd-cfg-auto").checked = cfg.auto_scan_enabled !== false;
      if ($("hd-cfg-alert")) $("hd-cfg-alert").checked = cfg.alert_on_new_device !== false;
      if ($("hd-cfg-interval")) $("hd-cfg-interval").value = cfg.auto_scan_interval_sec ?? 60;
      if ($("hd-cfg-policy")) $("hd-cfg-policy").value = cfg.default_new_device_policy || "pending";
    }

    // Event log
    const evBox = $("hd-events-list");
    if (evBox) {
      const evs = data.events || [];
      evBox.innerHTML = evs.length
        ? evs
            .map(
              (ev) => `
            <div class="hd-ev-item">
              <div style="display:flex;justify-content:space-between;gap:6px">
                <strong style="color:#e2e8f0">${esc(ev.title)}</strong>
                <span style="color:#64748b;font-size:10.5px;flex-shrink:0">${esc(ev.time)}</span>
              </div>
              <div style="color:#94a3b8;margin-top:2px">${esc(ev.detail)}</div>
            </div>`
            )
            .join("")
        : `<div class="tk-queue-empty">Chưa có sự kiện nào.</div>`;
    }

    const ae = document.activeElement;
    if (isPoll && ae && ae.closest("#hd-devices-list") && (ae.tagName === "INPUT" || ae.tagName === "SELECT")) return;
    renderDevicesList();
  }

  function renderDevicesList() {
    const box = $("hd-devices-list");
    if (!box || !hdState) return;
    const q = ($("hd-search")?.value || "").trim().toLowerCase();
    const devs = (hdState.devices || []).filter((d) => {
      if (hdFilter === "wifi_lan" && d.channel !== "wifi_lan" && d.channel !== "paired_mobile") return false;
      if (hdFilter === "usb" && d.channel !== "usb") return false;
      if (hdFilter === "bluetooth" && d.channel !== "bluetooth") return false;
      if (hdFilter === "pending" && d.trust !== "pending") return false;
      if (hdFilter === "trusted" && d.trust !== "trusted") return false;
      if (hdFilter === "blocked" && d.trust !== "blocked") return false;
      if (q) {
        const hay = `${d.custom_name} ${d.hostname} ${d.ip} ${d.mac} ${d.vendor} ${d.channel_label}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (!devs.length) {
      box.innerHTML = `<div class="tk-queue-empty">Không có thiết bị nào khớp bộ lọc — bấm <strong>📡 Quét toàn bộ nhà</strong> ở trên để phát hiện tất cả thiết bị!</div>`;
      return;
    }

    const icons = { router: "🌐", phone: "📱", tablet: "📟", pc: "💻", tv: "📺", iot: "🏠", bluetooth: "🔵", usb: "🔌", unknown: "📡" };
    const trustMeta = {
      trusted: { cls: "clean", lbl: "✅ Tin cậy" },
      pending: { cls: "warn", lbl: "⏳ Chờ duyệt quyền" },
      restricted: { cls: "", lbl: "🔒 Giới hạn" },
      blocked: { cls: "ai", lbl: "🚫 Đã chặn PC" },
    };

    box.innerHTML = devs
      .map((d) => {
        const tm = trustMeta[d.trust] || trustMeta.pending;
        const p = d.permissions || {};
        const open = hdOpenPerms.has(d.id);
        const icon = icons[d.device_type] || "📡";
        return `
          <div class="hd-dev-card trust-${esc(d.trust || "pending")}">
            <div style="display:flex;align-items:flex-start;justify-content:space-between;gap:8px;flex-wrap:wrap">
              <div style="display:flex;align-items:flex-start;gap:9px;min-width:0;flex:1">
                <span style="font-size:20px;line-height:1.1">${icon}</span>
                <div style="min-width:0;flex:1">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                    <strong style="font-size:13.2px;color:#f8fafc">${esc(d.custom_name || d.hostname || d.ip)}</strong>
                    <span style="font-size:11px;color:${d.online ? "#34d399" : "#94a3b8"}">${d.online ? "● Trực tuyến" : "○ Ngoại tuyến"}${d.latency_ms != null ? ` (${d.latency_ms}ms)` : ""}</span>
                    ${d.device_consented ? `<span class="tk-tag clean" style="font-size:10px">🤝 Đã xác nhận phía thiết bị</span>` : ""}
                  </div>
                  <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px;font-size:11px;color:#94a3b8">
                    <span class="tk-tag" style="font-size:10px;padding:1px 6px">${esc(d.channel_label || d.channel)}</span>
                    ${d.ip ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">IP: ${esc(d.ip)}</span>` : ""}
                    ${d.mac ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">MAC: ${esc(d.mac)}</span>` : ""}
                    ${d.vendor ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">${esc(d.vendor)}</span>` : ""}
                  </div>
                </div>
              </div>
              <span class="tk-tag ${tm.cls}">${tm.lbl}</span>
            </div>

            <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap">
              <div style="display:flex;gap:5px;flex-wrap:wrap">
                ${!d.is_self ? `
                  <button class="btn ${d.trust === "trusted" ? "btn-primary" : ""}" data-hd-trust="${esc(d.id)}|trusted" style="padding:3px 9px;font-size:11px">✅ Cấp quyền Tin cậy</button>
                  <button class="btn" data-hd-trust="${esc(d.id)}|restricted" style="padding:3px 8px;font-size:11px">🔒 Giới hạn</button>
                  <button class="btn" data-hd-trust="${esc(d.id)}|blocked" style="padding:3px 8px;font-size:11px;color:#f87171">🚫 Chặn PC</button>
                ` : `<span style="font-size:11px;color:#34d399;font-weight:600">💻 Máy chủ quản lý hiện tại</span>`}
                <button class="btn" data-hd-ptoggle="${esc(d.id)}" style="padding:3px 9px;font-size:11px">⚙️ Quyền &amp; Đường truyền</button>
                ${d.ip && !d.is_self ? `<button class="btn" data-hd-ping="${esc(d.id)}" style="padding:3px 8px;font-size:11px">📡 Ping</button>` : ""}
                ${d.mac && !d.is_self && !d.is_gateway ? `<button class="btn" data-hd-wol="${esc(d.id)}" style="padding:3px 8px;font-size:11px" title="Gửi gói Wake-on-LAN bật máy">⚡ Bật máy</button>` : ""}
              </div>
              <span style="font-size:10.5px;color:#64748b">Thấy gần nhất: ${esc(d.last_seen || "--")}</span>
            </div>

            ${open ? `
              <div class="hd-dev-perm-panel">
                <div class="grid-2">
                  <label class="field">
                    <span>Đặt tên gợi nhớ cho thiết bị</span>
                    <input type="text" data-hd-pname="${esc(d.id)}" value="${esc(d.custom_name || "")}" />
                  </label>
                  <label class="field">
                    <span>Mức ưu tiên đường truyền</span>
                    <select data-hd-pband="${esc(d.id)}">
                      <option value="high" ${p.bandwidth_tier === "high" ? "selected" : ""}>🚀 Ưu tiên cao (5GHz / LAN)</option>
                      <option value="standard" ${(!p.bandwidth_tier || p.bandwidth_tier === "standard") ? "selected" : ""}>⚖️ Tiêu chuẩn gia đình</option>
                      <option value="eco" ${p.bandwidth_tier === "eco" ? "selected" : ""}>🐢 Tiết kiệm (IoT / 2.4GHz)</option>
                    </select>
                  </label>
                </div>
                <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:12px">
                  <label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-hd-ppc="${esc(d.id)}" ${p.allow_pc_access ? "checked" : ""} /> Cho phép kết nối tới PC này</label>
                  <label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-hd-pdl="${esc(d.id)}" ${p.allow_download_send ? "checked" : ""} /> Cho phép gửi link tải sang HyperDM</label>
                  <label style="display:flex;align-items:center;gap:6px;cursor:pointer"><input type="checkbox" data-hd-pnote="${esc(d.id)}" ${p.allow_notes_view ? "checked" : ""} /> Cho phép đồng bộ Giấy Note</label>
                </div>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">
                  <button class="btn btn-primary" data-hd-psave="${esc(d.id)}" style="padding:5px 12px;font-size:11.5px">💾 Lưu quyền thiết bị</button>
                  ${!d.is_self ? `<button class="btn" data-hd-del="${esc(d.id)}" style="padding:4px 9px;font-size:11px;color:#f87171">🗑️ Xóa khỏi danh sách</button>` : ""}
                </div>
              </div>` : ""}
          </div>`;
      })
      .join("");

    box.querySelectorAll("[data-hd-trust]").forEach((b) => {
      b.addEventListener("click", async () => {
        const [did, trust] = b.dataset.hdTrust.split("|");
        const r = await fetch(`/api/devices/${encodeURIComponent(did)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ trust }),
        });
        if (r.ok) {
          const d = await r.json();
          if (d.state) renderDevicesState(d.state, false);
          tkToast("✅ Đã cập nhật quyền truy cập thiết bị!", "success");
        }
      });
    });
    box.querySelectorAll("[data-hd-ptoggle]").forEach((b) => {
      b.addEventListener("click", () => {
        const did = b.dataset.hdPtoggle;
        if (hdOpenPerms.has(did)) hdOpenPerms.delete(did);
        else hdOpenPerms.add(did);
        renderDevicesList();
      });
    });
    box.querySelectorAll("[data-hd-psave]").forEach((b) => {
      b.addEventListener("click", async () => {
        const did = b.dataset.hdPsave;
        const payload = {
          custom_name: box.querySelector(`[data-hd-pname="${did}"]`)?.value || "",
          permissions: {
            bandwidth_tier: box.querySelector(`[data-hd-pband="${did}"]`)?.value || "standard",
            allow_pc_access: !!box.querySelector(`[data-hd-ppc="${did}"]`)?.checked,
            allow_download_send: !!box.querySelector(`[data-hd-pdl="${did}"]`)?.checked,
            allow_notes_view: !!box.querySelector(`[data-hd-pnote="${did}"]`)?.checked,
          },
        };
        const r = await fetch(`/api/devices/${encodeURIComponent(did)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (r.ok) {
          const d = await r.json();
          if (d.state) renderDevicesState(d.state, false);
          tkToast("💾 Đã lưu cấu hình quyền & đường truyền cho thiết bị!", "success");
        }
      });
    });
    box.querySelectorAll("[data-hd-ping]").forEach((b) => {
      b.addEventListener("click", async () => {
        b.disabled = true;
        const r = await fetch(`/api/devices/${encodeURIComponent(b.dataset.hdPing)}/ping`, { method: "POST" });
        const d = await r.json();
        b.disabled = false;
        if (d.state) renderDevicesState(d.state, false);
        tkToast(d.message || "Đã kiểm tra đường truyền!", d.online ? "success" : "info");
      });
    });
    box.querySelectorAll("[data-hd-wol]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await fetch(`/api/devices/${encodeURIComponent(b.dataset.hdWol)}/wake`, { method: "POST" });
        const d = await r.json();
        if (r.ok) {
          if (d.state) renderDevicesState(d.state, false);
          tkToast(d.message || "⚡ Đã gửi tín hiệu bật máy!", "success");
        } else tkToast(d.detail || "Lỗi Wake-on-LAN", "error");
      });
    });
    box.querySelectorAll("[data-hd-del]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await fetch(`/api/devices/${encodeURIComponent(b.dataset.hdDel)}`, { method: "DELETE" });
        if (r.ok) {
          const d = await r.json();
          if (d.state) renderDevicesState(d.state, false);
          tkToast("Đã xóa thiết bị khỏi danh sách.", "info");
        }
      });
    });
  }

  async function refreshDevicesState(isPoll = false) {
    try {
      const r = await fetch("/api/devices/state");
      if (r.ok) renderDevicesState(await r.json(), isPoll);
    } catch {}
  }

  function initDevicesWorkspace() {
    if (!hdInitialized) {
      hdInitialized = true;
      document.querySelectorAll("#tk-pane-devices [data-hd-ltab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const m = btn.dataset.hdLtab || "pair";
          document.querySelectorAll("#tk-pane-devices [data-hd-ltab]").forEach((x) => x.classList.toggle("active", x === btn));
          $("hd-left-pair")?.classList.toggle("hidden", m !== "pair");
          $("hd-left-log")?.classList.toggle("hidden", m !== "log");
        });
      });
      document.querySelectorAll("#hd-ch-filters [data-hd-f]").forEach((btn) => {
        btn.addEventListener("click", () => {
          hdFilter = btn.dataset.hdF || "all";
          document.querySelectorAll("#hd-ch-filters [data-hd-f]").forEach((x) => x.classList.toggle("active", x === btn));
          renderDevicesList();
        });
      });
      $("hd-search")?.addEventListener("input", renderDevicesList);

      const triggerScan = async (quick) => {
        const b1 = $("hd-btn-scan-full");
        const b2 = $("hd-btn-scan-quick");
        if (b1) b1.disabled = true;
        if (b2) b2.disabled = true;
        tkToast(quick ? "⚡ Đang quét nhanh thiết bị kết nối..." : "📡 Đang quét toàn bộ mạng trong nhà (Wi-Fi/LAN + USB + Bluetooth)...", "info");
        try {
          const r = await fetch("/api/devices/scan", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ quick }),
          });
          if (r.ok) {
            const d = await r.json();
            renderDevicesState(d, false);
            tkToast(`✅ Quét hoàn tất: phát hiện ${d.stats?.online || 0} thiết bị trực tuyến!`, "success");
          }
        } finally {
          if (b1) b1.disabled = false;
          if (b2) b2.disabled = false;
        }
      };
      $("hd-btn-scan-full")?.addEventListener("click", () => triggerScan(false));
      $("hd-btn-scan-quick")?.addEventListener("click", () => triggerScan(true));

      $("hd-btn-hub-toggle")?.addEventListener("click", async () => {
        const r = await fetch("/api/devices/hub/toggle", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        const d = await r.json();
        if (r.ok) {
          renderDevicesState(d, false);
          if (d.pairing_hub_running) await refreshDevicesQr();
          tkToast(d.pairing_hub_running ? "🔗 Đã bật Cổng Cấp quyền 2 chiều — quét QR bằng điện thoại!" : "🔒 Đã tắt Cổng Cấp quyền nội bộ.", "success");
        } else tkToast(d.detail || "Không bật được cổng ghép nối", "error");
      });
      $("hd-btn-rot-pin")?.addEventListener("click", async () => {
        const r = await fetch("/api/devices/hub/rotate-pin", { method: "POST" });
        if (r.ok) {
          renderDevicesState(await r.json(), false);
          await refreshDevicesQr();
          tkToast("🔄 Đã tạo mã PIN & QR mới!", "info");
        }
      });
      $("hd-btn-copy-url")?.addEventListener("click", async () => {
        const u = $("hd-pair-url")?.textContent || "";
        if (!u) return;
        try { await navigator.clipboard.writeText(u); tkToast("📋 Đã sao chép đường dẫn ghép nối!", "success"); } catch {}
      });
      $("hd-cfg-save")?.addEventListener("click", async () => {
        const r = await fetch("/api/devices/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            auto_scan_enabled: !!$("hd-cfg-auto")?.checked,
            alert_on_new_device: !!$("hd-cfg-alert")?.checked,
            auto_scan_interval_sec: Number($("hd-cfg-interval")?.value || 60),
            default_new_device_policy: $("hd-cfg-policy")?.value || "pending",
          }),
        });
        if (r.ok) { renderDevicesState(await r.json(), false); tkToast("💾 Đã lưu chính sách giám sát thiết bị!", "success"); }
      });
      $("hd-btn-clear-log")?.addEventListener("click", async () => {
        const r = await fetch("/api/devices/events/clear", { method: "POST" });
        if (r.ok) renderDevicesState(await r.json(), false);
      });
      hdPollId = setInterval(() => {
        if (tk.open && tk.activeTab === "devices") refreshDevicesState(true);
      }, 4000);
    }
    refreshDevicesState(false);
  }

  // =========================================================================
  // WORKSPACE 10: HYPERWIFI — SMART WI-FI AUTO-CONNECTOR & STABILITY MONITOR
  // =========================================================================
  let hwInitialized = false;
  let hwState = null;
  let hwFilter = "all";
  let hwOpenPwSsid = "";
  let hwPollId = null;

  function renderSignalBars(sig) {
    const n = Number(sig) || 0;
    const cls = n >= 70 ? "sig-high" : n >= 40 ? "sig-mid" : "sig-low";
    const lvl = n >= 75 ? 4 : n >= 50 ? 3 : n >= 25 ? 2 : n > 0 ? 1 : 0;
    return `<span class="hw-sig-bars ${cls}" title="Tín hiệu ${n}%">${[1, 2, 3, 4].map((i) => `<span class="${i <= lvl ? "on" : ""}"></span>`).join("")}</span>`;
  }

  function showWifiBanner(msg) {
    const el = $("hw-action-banner");
    if (!el) return;
    if (!msg) { el.classList.add("hidden"); return; }
    el.textContent = msg;
    el.classList.remove("hidden");
  }

  function renderWifiState(data, isPoll = false) {
    if (!data) return;
    hwState = data;
    const st = data.status || {};
    const cfg = data.config || {};
    const nets = data.networks || [];

    const radar = $("hw-radar");
    if (radar) radar.classList.toggle("is-offline", !st.connected);
    if ($("hw-cur-ssid")) $("hw-cur-ssid").textContent = st.connected ? `📶 ${st.ssid}` : "⚠️ Chưa kết nối Wi-Fi";
    if ($("hw-cur-sig")) {
      const sig = Number(st.signal) || 0;
      $("hw-cur-sig").textContent = st.connected ? `${sig}% sóng` : "0%";
      $("hw-cur-sig").className = sig >= 60 ? "tk-tag clean" : sig >= 35 ? "tk-tag warn" : "tk-tag ai";
    }
    if ($("hw-cur-inet")) {
      if (!st.connected) { $("hw-cur-inet").textContent = "○ Ngoại tuyến"; $("hw-cur-inet").className = "tk-tag"; }
      else if (data.internet_ok === true) { $("hw-cur-inet").textContent = "🌐 Internet OK"; $("hw-cur-inet").className = "tk-tag clean"; }
      else if (data.internet_ok === false) { $("hw-cur-inet").textContent = "⚠️ Mất Internet"; $("hw-cur-inet").className = "tk-tag ai"; }
      else { $("hw-cur-inet").textContent = "🌐 Chưa đo"; $("hw-cur-inet").className = "tk-tag"; }
    }
    if ($("hw-monitor-badge")) {
      $("hw-monitor-badge").textContent = cfg.auto_monitor ? `🤖 Theo dõi nền: BẬT (${cfg.interval_sec || 15}s)` : "⏸️ Theo dõi nền: Tắt";
      $("hw-monitor-badge").className = cfg.auto_monitor ? "tk-tag clean" : "tk-tag";
    }
    if ($("hw-btn-monitor-toggle")) {
      $("hw-btn-monitor-toggle").textContent = cfg.auto_monitor ? "⏸️ Tắt Tự động Kết nối nền" : "🤖 Bật Tự động Kết nối nền";
      $("hw-btn-monitor-toggle").className = cfg.auto_monitor ? "btn" : "btn btn-primary";
    }
    if ($("hw-cur-meta")) {
      $("hw-cur-meta").textContent = `Card: ${st.interface || "Wi-Fi"} • Băng tần: ${st.band || "--"} • Tốc độ: ${st.rx_mbps ? st.rx_mbps + " Mbps" : "--"} • Quét lúc: ${data.last_scan_at || "--"}`;
    }

    if ($("hw-cnt-all")) $("hw-cnt-all").textContent = String(nets.length);
    if ($("hw-cnt-saved")) $("hw-cnt-saved").textContent = String(nets.filter((n) => n.is_saved).length);
    if ($("hw-cnt-open")) $("hw-cnt-open").textContent = String(nets.filter((n) => n.is_open).length);

    if ($("hw-pref-summary")) $("hw-pref-summary").textContent = (cfg.prefer || []).length ? cfg.prefer.join(" → ") : "Chưa chọn (bấm ⭐ ở danh sách bên phải)";
    if ($("hw-excl-summary")) $("hw-excl-summary").textContent = (cfg.exclude || []).length ? cfg.exclude.join(", ") : "Không có";

    if (!isPoll) {
      if ($("hw-cfg-monitor")) $("hw-cfg-monitor").checked = !!cfg.auto_monitor;
      if ($("hw-cfg-inet")) $("hw-cfg-inet").checked = cfg.check_internet !== false;
      if ($("hw-cfg-open")) $("hw-cfg-open").checked = !!cfg.allow_open;
      if ($("hw-cfg-minsig")) $("hw-cfg-minsig").value = cfg.min_signal ?? 25;
      if ($("hw-cfg-swbelow")) $("hw-cfg-swbelow").value = cfg.switch_below ?? 35;
      if ($("hw-cfg-margin")) $("hw-cfg-margin").value = cfg.switch_margin ?? 15;
      if ($("hw-cfg-interval")) $("hw-cfg-interval").value = cfg.interval_sec ?? 15;
    }

    const logBox = $("hw-logs-list");
    if (logBox) {
      const logs = data.logs || [];
      logBox.innerHTML = logs.length
        ? logs.map((l) => `<div class="hd-ev-item"><strong style="color:#38bdf8">[${esc(l.time)}]</strong> ${esc(l.message)}</div>`).join("")
        : `<div class="tk-queue-empty">Chưa có nhật ký hoạt động nào.</div>`;
    }

    const ae = document.activeElement;
    if (isPoll && ae && ae.closest("#hw-networks-list") && ae.tagName === "INPUT") return;
    renderWifiNetworks();
  }

  function renderWifiNetworks() {
    const box = $("hw-networks-list");
    if (!box || !hwState) return;
    const q = ($("hw-search")?.value || "").trim().toLowerCase();
    const nets = (hwState.networks || []).filter((n) => {
      if (hwFilter === "saved" && !n.is_saved) return false;
      if (hwFilter === "open" && !n.is_open) return false;
      if (hwFilter === "prefer" && !(n.prefer_rank > 0)) return false;
      if (q && !n.ssid.toLowerCase().includes(q)) return false;
      return true;
    });

    if (!nets.length) {
      box.innerHTML = `<div class="tk-queue-empty">Không tìm thấy mạng Wi-Fi nào khớp bộ lọc — bấm <strong>📡 Quét Wi-Fi</strong> để làm mới!</div>`;
      return;
    }

    box.innerHTML = nets
      .map((n) => {
        const sig = Number(n.signal) || 0;
        const barCol = sig >= 70 ? "#34d399" : sig >= 40 ? "#fbbf24" : "#f87171";
        const pwOpen = hwOpenPwSsid === n.ssid;
        return `
          <div class="hw-net-card ${n.is_current ? "is-current" : ""} ${n.is_excluded ? "is-excluded" : ""}">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap">
              <div style="display:flex;align-items:center;gap:9px;min-width:0;flex:1">
                ${renderSignalBars(sig)}
                <div style="min-width:0;flex:1">
                  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                    <strong style="font-size:13.5px;color:#f8fafc">${esc(n.ssid)}</strong>
                    ${n.is_current ? `<span class="tk-tag clean" style="font-size:10px">★ ĐANG DÙNG</span>` : ""}
                    ${n.prefer_rank > 0 ? `<span class="tk-tag warn" style="font-size:10px">⭐ Ưu tiên #${n.prefer_rank}</span>` : ""}
                    ${n.is_excluded ? `<span class="tk-tag ai" style="font-size:10px">🚫 Đã loại trừ</span>` : ""}
                  </div>
                  <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:3px;font-size:11px;color:#94a3b8">
                    <span class="tk-tag ${n.is_saved ? "clean" : n.is_open ? "warn" : ""}" style="font-size:10px;padding:1px 6px">${n.is_saved ? "💾 Đã lưu" : n.is_open ? "🔓 Open (Không MK)" : "🔒 Cần mật khẩu"}</span>
                    <span class="tk-tag" style="font-size:10px;padding:1px 6px">${esc(n.authentication || "?")} / ${esc(n.encryption || "?")}</span>
                    ${n.band ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">${esc(n.band)}</span>` : ""}
                    ${n.bssid_count > 1 ? `<span class="tk-tag" style="font-size:10px;padding:1px 6px">${n.bssid_count} điểm phát</span>` : ""}
                  </div>
                </div>
              </div>
              <strong style="font-size:14px;color:${barCol};font-variant-numeric:tabular-nums">${sig}%</strong>
            </div>
            <div class="hw-sig-track"><div class="hw-sig-fill" style="width:${sig}%;background:${barCol}"></div></div>
            <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center">
              ${!n.is_current ? `<button class="btn ${n.is_saved || n.is_open ? "btn-primary" : ""}" data-hw-conn="${esc(n.ssid)}" data-hw-needpw="${n.is_saved || n.is_open ? "0" : "1"}" style="padding:4px 10px;font-size:11.3px">${n.is_saved || n.is_open ? "🔌 Kết nối ngay" : "🔑 Nhập MK kết nối"}</button>` : `<span style="font-size:11px;color:#34d399;font-weight:700">✅ Đang kết nối mạng này</span>`}
              <button class="btn" data-hw-pref="${esc(n.ssid)}" style="padding:4px 8px;font-size:11px">${n.prefer_rank > 0 ? "★ Bỏ ưu tiên" : "⭐ Ưu tiên"}</button>
              <button class="btn" data-hw-excl="${esc(n.ssid)}" style="padding:4px 8px;font-size:11px">${n.is_excluded ? "↩️ Bỏ loại trừ" : "🚫 Loại trừ"}</button>
              ${n.is_saved ? `<button class="btn" data-hw-forget="${esc(n.ssid)}" style="padding:4px 8px;font-size:11px;color:#f87171" title="Xóa profile Wi-Fi khỏi Windows">🗑️ Quên</button>` : ""}
            </div>
            ${pwOpen ? `
              <div style="display:flex;gap:6px;align-items:center;padding-top:4px;border-top:1px dashed rgba(148,163,184,0.25)">
                <input type="password" data-hw-pwinp="${esc(n.ssid)}" placeholder="Nhập mật khẩu hợp lệ của mạng '${esc(n.ssid)}'..." style="flex:1;padding:6px 9px;font-size:12px" />
                <button class="btn btn-primary" data-hw-pwgo="${esc(n.ssid)}" style="padding:6px 12px;font-size:11.5px">Kết nối</button>
                <button class="btn" data-hw-pwcancel="1" style="padding:6px 8px;font-size:11.5px">Hủy</button>
              </div>` : ""}
          </div>`;
      })
      .join("");

    box.querySelectorAll("[data-hw-conn]").forEach((b) => {
      b.addEventListener("click", async () => {
        const ssid = b.dataset.hwConn;
        if (b.dataset.hwNeedpw === "1") {
          hwOpenPwSsid = hwOpenPwSsid === ssid ? "" : ssid;
          renderWifiNetworks();
          return;
        }
        b.disabled = true;
        showWifiBanner(`⏳ Đang kết nối tới Wi-Fi "${ssid}"...`);
        const r = await fetch("/api/wifi/connect", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ssid }),
        });
        const d = await r.json();
        b.disabled = false;
        showWifiBanner(d.message || "");
        if (d.state) renderWifiState(d.state, false);
        tkToast(d.message || "Hoàn tất", d.ok ? "success" : "error");
      });
    });
    box.querySelectorAll("[data-hw-pwgo]").forEach((b) => {
      b.addEventListener("click", async () => {
        const ssid = b.dataset.hwPwgo;
        const pw = box.querySelector(`[data-hw-pwinp="${CSS.escape(ssid)}"]`)?.value || "";
        if (!pw) return tkToast("Hãy nhập mật khẩu Wi-Fi!", "error");
        b.disabled = true;
        showWifiBanner(`⏳ Đang tạo profile & kết nối tới "${ssid}"...`);
        const r = await fetch("/api/wifi/connect", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ssid, password: pw }),
        });
        const d = await r.json();
        b.disabled = false;
        hwOpenPwSsid = "";
        showWifiBanner(d.message || "");
        if (d.state) renderWifiState(d.state, false);
        tkToast(d.message || "Hoàn tất", d.ok ? "success" : "error");
      });
    });
    box.querySelectorAll("[data-hw-pwcancel]").forEach((b) => {
      b.addEventListener("click", () => { hwOpenPwSsid = ""; renderWifiNetworks(); });
    });
    box.querySelectorAll("[data-hw-pref]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await fetch("/api/wifi/list-toggle", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ list: "prefer", ssid: b.dataset.hwPref }),
        });
        if (r.ok) renderWifiState(await r.json(), false);
      });
    });
    box.querySelectorAll("[data-hw-excl]").forEach((b) => {
      b.addEventListener("click", async () => {
        const r = await fetch("/api/wifi/list-toggle", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ list: "exclude", ssid: b.dataset.hwExcl }),
        });
        if (r.ok) renderWifiState(await r.json(), false);
      });
    });
    box.querySelectorAll("[data-hw-forget]").forEach((b) => {
      b.addEventListener("click", async () => {
        const ssid = b.dataset.hwForget;
        if (!confirm(`Xóa profile Wi-Fi "${ssid}" khỏi Windows?`)) return;
        const r = await fetch("/api/wifi/forget", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ssid }),
        });
        if (r.ok) { renderWifiState(await r.json(), false); tkToast(`🗑️ Đã quên mạng "${ssid}".`, "info"); }
      });
    });
  }

  async function refreshWifiState(isPoll = false) {
    try {
      const r = await fetch("/api/wifi/state");
      if (r.ok) renderWifiState(await r.json(), isPoll);
    } catch {}
  }

  function initWifiWorkspace() {
    if (!hwInitialized) {
      hwInitialized = true;
      document.querySelectorAll("#tk-pane-wifi [data-hw-ltab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const m = btn.dataset.hwLtab || "rules";
          document.querySelectorAll("#tk-pane-wifi [data-hw-ltab]").forEach((x) => x.classList.toggle("active", x === btn));
          $("hw-left-rules")?.classList.toggle("hidden", m !== "rules");
          $("hw-left-logs")?.classList.toggle("hidden", m !== "logs");
        });
      });
      document.querySelectorAll("#hw-filters [data-hw-f]").forEach((btn) => {
        btn.addEventListener("click", () => {
          hwFilter = btn.dataset.hwF || "all";
          document.querySelectorAll("#hw-filters [data-hw-f]").forEach((x) => x.classList.toggle("active", x === btn));
          renderWifiNetworks();
        });
      });
      $("hw-search")?.addEventListener("input", renderWifiNetworks);

      $("hw-btn-scan")?.addEventListener("click", async () => {
        const b = $("hw-btn-scan");
        if (b) b.disabled = true;
        showWifiBanner("📡 Đang quét các mạng Wi-Fi xung quanh & kiểm tra Internet...");
        try {
          const r = await fetch("/api/wifi/scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"check_internet":true}' });
          if (r.ok) {
            const d = await r.json();
            renderWifiState(d, false);
            showWifiBanner(`✅ Đã quét xong: phát hiện ${(d.networks || []).length} mạng Wi-Fi xung quanh!`);
          }
        } finally { if (b) b.disabled = false; }
      });

      $("hw-btn-monitor-toggle")?.addEventListener("click", async () => {
        const want = !(hwState?.config?.auto_monitor);
        const r = await fetch("/api/wifi/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ auto_monitor: want }),
        });
        if (r.ok) {
          renderWifiState(await r.json(), false);
          tkToast(want ? "🤖 Đã BẬT Tự động theo dõi & chuyển Wi-Fi chạy nền!" : "⏸️ Đã TẮT theo dõi nền.", "success");
        }
      });

      $("hw-btn-auto-now")?.addEventListener("click", async () => {
        const b = $("hw-btn-auto-now");
        if (b) b.disabled = true;
        showWifiBanner("⚡ Đang chọn mạng Wi-Fi tốt nhất theo quy tắc...");
        try {
          const r = await fetch("/api/wifi/auto-cycle", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"dry_run":false,"force_best":true}' });
          const d = await r.json();
          if (d.state) renderWifiState(d.state, false);
          showWifiBanner(d.message || "");
          tkToast(d.message || "Hoàn tất!", d.ok ? "success" : "info");
        } finally { if (b) b.disabled = false; }
      });

      $("hw-btn-dryrun")?.addEventListener("click", async () => {
        const r = await fetch("/api/wifi/auto-cycle", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"dry_run":true,"force_best":true}' });
        const d = await r.json();
        if (d.state) renderWifiState(d.state, false);
        showWifiBanner(d.message || "");
        tkToast(d.message || "Đã chạy thử!", "info");
      });

      $("hw-btn-disconnect")?.addEventListener("click", async () => {
        if (!confirm("Ngắt kết nối Wi-Fi hiện tại và làm mới bộ đệm DNS?")) return;
        const r = await fetch("/api/wifi/disconnect", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"flush_dns":true}' });
        if (r.ok) { renderWifiState(await r.json(), false); showWifiBanner("🔌 Đã ngắt Wi-Fi hiện tại & flush DNS."); }
      });

      $("hw-cfg-save")?.addEventListener("click", async () => {
        const r = await fetch("/api/wifi/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            auto_monitor: !!$("hw-cfg-monitor")?.checked,
            check_internet: !!$("hw-cfg-inet")?.checked,
            allow_open: !!$("hw-cfg-open")?.checked,
            min_signal: Number($("hw-cfg-minsig")?.value || 25),
            switch_below: Number($("hw-cfg-swbelow")?.value || 35),
            switch_margin: Number($("hw-cfg-margin")?.value || 15),
            interval_sec: Number($("hw-cfg-interval")?.value || 15),
          }),
        });
        if (r.ok) { renderWifiState(await r.json(), false); tkToast("💾 Đã lưu cấu hình Auto Wi-Fi!", "success"); }
      });

      $("hw-btn-clear-logs")?.addEventListener("click", async () => {
        const r = await fetch("/api/wifi/logs/clear", { method: "POST" });
        if (r.ok) renderWifiState(await r.json(), false);
      });

      hwPollId = setInterval(() => {
        if (tk.open && tk.activeTab === "wifi") refreshWifiState(true);
      }, 5000);
    }
    fetch("/api/wifi/scan", { method: "POST", headers: { "Content-Type": "application/json" }, body: '{"check_internet":true}' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d) renderWifiState(d, false); })
      .catch(() => refreshWifiState(false));
  }

  // Init default QR fields
  renderQrFields();
})();

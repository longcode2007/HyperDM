(() => {
  const state = {
    tasks: new Map(),
    filter: "all",
    search: "",
    settings: null,
    buildId: null,
    analyzed: null,
    detailTaskId: null,
    editorTaskId: null,
    editorFilePath: "",
    editorKind: "",
    editorLastOutput: "",
    speedHistory: Array(60).fill(0),
    ws: null,
  };

  const $ = (id) => document.getElementById(id);

  function fmtBytes(bytes) {
    if (!bytes || bytes <= 0) return "—";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    let v = bytes;
    while (v >= 1024 && i < units.length - 1) {
      v /= 1024;
      i++;
    }
    return `${v.toFixed(v >= 100 || i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function fmtSpeed(bps) {
    if (!bps || bps <= 0) return "0 B/s";
    return `${fmtBytes(bps)}/s`;
  }

  function fmtEta(sec) {
    if (sec === null || sec === undefined || sec < 0) return "—";
    if (sec === 0) return "Xong";
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (h > 0) return `${h}g ${m}p`;
    if (m > 0) return `${m}p ${s}s`;
    return `${s}s`;
  }

  function fmtDuration(sec) {
    if (!sec) return "";
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = Math.floor(sec % 60);
    return h > 0
      ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
      : `${m}:${String(s).padStart(2, "0")}`;
  }

  function fmtHMS(sec) {
    const s = Math.max(0, Number(sec) || 0);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = (s % 60).toFixed(1).padStart(4, "0");
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${r}`;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("toasts").appendChild(el);
    setTimeout(() => el.remove(), 4000);
  }

  function statusLabel(s) {
    return {
      queued: "Đang chờ",
      downloading: "Đang tải",
      merging: "Đang ghép tệp",
      processing: "Đang chỉnh sửa",
      paused: "Tạm dừng",
      completed: "Hoàn thành",
      error: "Lỗi",
      canceled: "Đã hủy",
    }[s] || s;
  }

  function catShort(cat) {
    return {
      video: "VID",
      audio: "AUD",
      presentations: "PPT",
      documents: "DOC",
      spreadsheets: "XLS",
      images: "IMG",
      compressed: "ZIP",
      programs: "APP",
      code: "CODE",
      other: "FILE",
    }[cat] || "FILE";
  }

  function openModal(id) { $(id).classList.remove("hidden"); }
  function closeModal(id) {
    $(id).classList.add("hidden");
    if (id === "modal-editor") {
      $("ed-video-player").pause();
      $("ed-audio-player").pause();
    }
  }

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.close));
  });
  document.querySelectorAll(".modal-overlay").forEach((overlay) => {
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) closeModal(overlay.id);
    });
  });

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        detail = j.detail || detail;
      } catch {}
      throw new Error(detail);
    }
    return res.json();
  }

  // WebSocket live connection
  function connectWS() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    state.ws = ws;

    ws.onopen = () => {
      $("ws-indicator").classList.add("online");
      $("ws-text").textContent = "Đã kết nối trực tiếp";
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.event === "snapshot") {
          const incomingBuild = msg.data.sync?.build_id;
          if (state.buildId && incomingBuild && incomingBuild !== state.buildId) {
            toast("🔄 Phát hiện bản cập nhật mới — đang tự động tải lại hệ thống...", "success");
            setTimeout(() => location.reload(), 700);
            return;
          }
          if (incomingBuild) state.buildId = incomingBuild;
          state.tasks.clear();
          (msg.data.tasks || []).forEach((t) => state.tasks.set(t.id, t));
          state.settings = msg.data.settings;
          applyTheme(state.settings?.theme || "dark");
          render();
          checkUrlPrefill();
          if (msg.data.pending_prefill?.url) {
            triggerPrefillModal(msg.data.pending_prefill.url, !!msg.data.pending_prefill.open_editor);
          }
        } else if (msg.event === "open_prefill" && msg.data?.url) {
          triggerPrefillModal(msg.data.url, !!msg.data.open_editor);
        } else if (msg.event === "system_updated") {
          const scopes = msg.data?.scopes || [];
          if (scopes.includes("frontend") || scopes.includes("backend")) {
            toast("🔄 Hệ thống vừa cập nhật — tự động tải lại giao diện...", "success");
            setTimeout(() => location.reload(), 850);
          } else if (scopes.includes("extension")) {
            toast(`🧩 Đã tự đồng bộ & đóng gói lại Extension v${msg.data?.extension_version || ""}! Extension sẽ tự reload.`, "success");
          }
        } else if (msg.event === "task_updated") {
          const prev = state.tasks.get(msg.data.id);
          state.tasks.set(msg.data.id, msg.data);
          if (prev && prev.status !== "completed" && msg.data.status === "completed") {
            const extra = msg.data.post_process_note ? ` — ${msg.data.post_process_note}` : "";
            toast(`Hoàn tất: ${msg.data.filename}${extra}`, "success");
          }
          render();
          if (state.detailTaskId === msg.data.id) renderDetail(msg.data);
        } else if (msg.event === "task_deleted") {
          state.tasks.delete(msg.data.id);
          render();
        } else if (msg.event === "settings_updated") {
          state.settings = msg.data;
          applyTheme(state.settings?.theme || "dark");
        }
      } catch {}
    };

    ws.onclose = () => {
      $("ws-indicator").classList.remove("online");
      $("ws-text").textContent = "Mất kết nối — thử lại...";
      setTimeout(connectWS, 2000);
    };
  }

  function triggerPrefillModal(url, openEditor = false) {
    if (!url) return;
    resetAddModal();
    $("add-url").value = url;
    if (openEditor) {
      $("pp-enabled").checked = true;
      $("pp-controls").classList.remove("hidden");
    }
    openModal("modal-add");
    $("btn-analyze").click();
  }

  let prefillHandled = false;
  function checkUrlPrefill() {
    if (prefillHandled) return;
    prefillHandled = true;
    const params = new URLSearchParams(location.search);
    const url = params.get("prefill_url");
    if (!url) return;
    triggerPrefillModal(url, params.get("open_editor") === "1");
    history.replaceState({}, "", "/");
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
  }

  function matchesFilter(task) {
    if (state.search) {
      const q = state.search.toLowerCase();
      if (
        !(task.filename || "").toLowerCase().includes(q) &&
        !(task.url || "").toLowerCase().includes(q)
      ) return false;
    }
    if (state.filter === "all") return true;
    if (state.filter === "active") {
      return ["downloading", "queued", "merging", "processing", "paused"].includes(task.status);
    }
    if (state.filter === "completed") return task.status === "completed";
    if (state.filter && state.filter.startsWith("cat:")) return task.category === state.filter.slice(4);
    return true;
  }

  function updateCounts(allTasks) {
    $("count-all").textContent = allTasks.length;
    $("count-active").textContent = allTasks.filter((t) =>
      ["downloading", "queued", "merging", "processing"].includes(t.status)
    ).length;
    $("count-completed").textContent = allTasks.filter((t) => t.status === "completed").length;
    for (const c of [
      "video",
      "audio",
      "presentations",
      "documents",
      "spreadsheets",
      "images",
      "compressed",
      "programs",
      "code",
      "other",
    ]) {
      const el = $(`count-${c}`);
      if (el) el.textContent = allTasks.filter((t) => t.category === c).length;
    }
  }

  function render() {
    const allTasks = Array.from(state.tasks.values()).sort((a, b) => b.created_at - a.created_at);
    updateCounts(allTasks);

    const visible = allTasks.filter(matchesFilter);
    const listEl = $("task-list");
    $("empty-state").classList.toggle("hidden", visible.length > 0);

    listEl.innerHTML = visible
      .map((t) => {
        const isLive = ["downloading", "merging", "processing"].includes(t.status);
        const pct = Math.min(100, Math.max(0, t.progress || 0)).toFixed(1);
        const typeTag = t.task_type === "video" ? "Video/Stream" : `${t.connections} luồng`;
        const canResume = ["paused", "error", "canceled"].includes(t.status);
        const canPause = ["downloading", "queued"].includes(t.status);
        const sizeText =
          t.total_bytes > 0
            ? `${fmtBytes(t.downloaded_bytes)} / ${fmtBytes(t.total_bytes)}`
            : fmtBytes(t.downloaded_bytes);

        return `
          <div class="task-row" data-id="${escapeHtml(t.id)}">
            <div class="col-name">
              <div class="cat-icon ${escapeHtml(t.category)}">${catShort(t.category)}</div>
              <div class="file-info">
                <div class="file-name" title="${escapeHtml(t.filename)}">${escapeHtml(t.filename)}</div>
                <div class="file-sub">
                  <span class="pill ${escapeHtml(t.status)}">${statusLabel(t.status)}</span>
                  <span class="pill">${typeTag}</span>
                  ${t.post_process?.enabled ? `<span class="pill" style="border-color:var(--accent-2);color:var(--accent-2)">✂️ Hậu kỳ</span>` : ""}
                  ${t.post_process_note ? `<span style="color:var(--success)" title="${escapeHtml(t.post_process_note)}">${escapeHtml(t.post_process_note)}</span>` : ""}
                  ${t.error ? `<span style="color:var(--danger)" title="${escapeHtml(t.error)}">${escapeHtml(t.error)}</span>` : ""}
                </div>
              </div>
            </div>
            <div class="col-progress">
              <div class="progress-wrap">
                <div class="progress-bar">
                  <div class="progress-fill ${escapeHtml(t.status)}" style="width:${pct}%"></div>
                </div>
                <div class="progress-text">
                  <span>${pct}%</span>
                  <span>${t.status === "processing" ? "Đang chỉnh sửa..." : t.status === "merging" ? "Ghép luồng..." : t.status === "downloading" ? `${t.connections} luồng` : ""}</span>
                </div>
              </div>
            </div>
            <div class="col-size tabular">${sizeText}</div>
            <div class="col-speed tabular ${isLive ? "speed-live" : ""}">${isLive ? fmtSpeed(t.speed) : "—"}</div>
            <div class="col-eta tabular">${isLive ? fmtEta(t.eta) : t.status === "completed" ? "Xong" : "—"}</div>
            <div class="col-actions">
              ${canPause ? `<button class="act-btn" data-act="pause" title="Tạm dừng"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg></button>` : ""}
              ${canResume ? `<button class="act-btn" data-act="resume" title="Tiếp tục / Thử lại"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><polygon points="5 3 19 12 5 21 5 3"/></svg></button>` : ""}
              ${
                t.status === "completed"
                  ? `<button class="act-btn edit" data-act="edit" title="Chỉnh sửa nội dung tệp / video"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><line x1="20" y1="4" x2="8.12" y2="15.88"/><line x1="14.47" y1="14.48" x2="20" y2="20"/><line x1="8.12" y1="8.12" x2="12" y2="12"/></svg></button>`
                  : ""
              }
              <button class="act-btn" data-act="detail" title="Chi tiết luồng tải">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="4" y1="9" x2="20" y2="9"/><line x1="4" y1="15" x2="20" y2="15"/><circle cx="8" cy="9" r="2"/><circle cx="16" cy="15" r="2"/></svg>
              </button>
              ${
                t.status === "completed"
                  ? `<button class="act-btn" data-act="open" title="Mở tệp"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg></button>`
                  : ""
              }
              <button class="act-btn" data-act="folder" title="Mở thư mục">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 19a2 2 0 01-2 2H4a2 2 0 01-2-2V5a2 2 0 012-2h5l2 3h9a2 2 0 012 2z"/></svg>
              </button>
              <button class="act-btn danger" data-act="delete" title="Xóa">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/></svg>
              </button>
            </div>
          </div>
        `;
      })
      .join("");

    const active = allTasks.filter((t) => t.status === "downloading");
    const totalSpeed = active.reduce((acc, t) => acc + (t.speed || 0), 0);
    const totalConns = active.reduce((acc, t) => acc + (t.connections || 0), 0);
    $("total-speed").textContent = fmtSpeed(totalSpeed);
    $("active-count").textContent = `${active.length} tác vụ`;
    $("total-conns").textContent = `${totalConns} luồng`;
  }

  function renderDetail(task) {
    $("detail-title").textContent = task.filename;
    $("detail-meta").innerHTML = `
      <div><span>Trạng thái</span><strong>${statusLabel(task.status)} (${(task.progress || 0).toFixed(1)}%)</strong></div>
      <div><span>Tốc độ hiện tại</span><strong>${fmtSpeed(task.speed)}</strong></div>
      <div><span>Dung lượng</span><strong>${fmtBytes(task.downloaded_bytes)} / ${fmtBytes(task.total_bytes)}</strong></div>
      <div><span>Loại / Luồng</span><strong>${task.task_type === "video" ? "Video/Stream (yt-dlp)" : `HTTP Đa luồng (${task.connections})`}</strong></div>
      <div class="span-2"><span>Đường dẫn lưu</span><strong>${escapeHtml(task.filepath || task.save_dir)}</strong></div>
      <div class="span-2"><span>URL nguồn</span><strong>${escapeHtml(task.url)}</strong></div>
    `;

    const segs = task.segments || [];
    const grid = $("segment-grid");
    if (segs.length === 0) {
      $("detail-seg-summary").textContent =
        task.task_type === "video" ? `Tải phân mảnh song song (${task.connections} luồng)` : "Đơn luồng";
      grid.innerHTML = `<div class="seg-card" style="grid-column:1/-1">
        <div class="seg-top"><span>Tiến độ tổng thể</span><span>${(task.progress || 0).toFixed(1)}%</span></div>
        <div class="seg-bar"><div class="seg-fill ${task.status === "completed" ? "done" : ""}" style="width:${Math.min(100, task.progress || 0)}%"></div></div>
      </div>`;
      return;
    }

    const doneCount = segs.filter((s) => s.done).length;
    $("detail-seg-summary").textContent = `${doneCount}/${segs.length} luồng hoàn tất`;
    grid.innerHTML = segs
      .map((s) => {
        const total = s.end >= 0 ? s.end - s.start + 1 : 0;
        const pct = total > 0 ? Math.min(100, (s.downloaded / total) * 100) : task.status === "completed" ? 100 : 0;
        return `<div class="seg-card">
          <div class="seg-top"><span>Luồng #${s.index + 1}</span><span>${pct.toFixed(0)}%</span></div>
          <div class="seg-bar"><div class="seg-fill ${s.done ? "done" : ""}" style="width:${pct}%"></div></div>
        </div>`;
      })
      .join("");
  }

  // --- Post-process UI switching (Add Modal) ---
  function switchPPPanel(mode) {
    $("pp-mode").value = mode;
    document.querySelectorAll("[data-pp-panel]").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.ppPanel !== mode);
    });
  }
  $("pp-enabled").addEventListener("change", () => {
    $("pp-controls").classList.toggle("hidden", !$("pp-enabled").checked);
  });
  $("pp-mode").addEventListener("change", (e) => switchPPPanel(e.target.value));

  function readAddPostProcess() {
    if (!$("pp-enabled").checked) return null;
    const mode = $("pp-mode").value;
    const base = { enabled: true, mode, keep_original: $("pp-keep").checked };
    if (mode === "video") {
      return {
        ...base,
        output_format: $("pp-v-fmt").value || null,
        start_time: $("pp-v-start").value.trim() || null,
        end_time: $("pp-v-end").value.trim() || null,
        watermark_text: $("pp-v-wm").value.trim() || null,
        crop_aspect: $("pp-v-crop").value || null,
        speed: Number($("pp-v-spd").value) || 1.0,
        resolution: $("pp-v-res").value || null,
        rotate_deg: Number($("pp-v-rot").value) || 0,
        mute_audio: $("pp-v-mute").checked,
      };
    }
    if (mode === "audio") {
      return {
        ...base,
        output_format: $("pp-a-fmt").value || "mp3",
        start_time: $("pp-a-start").value.trim() || null,
        end_time: $("pp-a-end").value.trim() || null,
        audio_bitrate: $("pp-a-br").value || "192k",
        speed: Number($("pp-a-spd").value) || 1.0,
        volume_db: Number($("pp-a-vol").value) || 0,
      };
    }
    if (mode === "image") {
      return {
        ...base,
        output_format: $("pp-i-fmt").value || "webp",
        resize_width: Number($("pp-i-w").value) || null,
        watermark_text: $("pp-i-wm").value.trim() || null,
        image_quality: Number($("pp-i-q").value) || 88,
        rotate_deg: Number($("pp-i-rot").value) || 0,
        grayscale: $("pp-i-gray").checked,
      };
    }
    return { ...base, auto_extract: true };
  }

  // --- FULL CONTENT EDITOR STUDIO (Works on ANY local file OR completed task!) ---
  function switchEditorPanel(mode) {
    $("ed-mode").value = mode;
    document.querySelectorAll("[data-ed-panel]").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.edPanel !== mode);
    });
  }
  $("ed-mode").addEventListener("change", (e) => switchEditorPanel(e.target.value));

  function resetEditorView() {
    $("ed-meta").classList.add("hidden");
    $("ed-preview-stage").classList.add("hidden");
    $("ed-video-player").classList.add("hidden");
    $("ed-audio-player").classList.add("hidden");
    $("ed-img-preview").classList.add("hidden");
    $("ed-timeline-bar").classList.add("hidden");
    $("ed-text-wrap").classList.add("hidden");
    $("ed-util-row").classList.add("hidden");
    $("ed-tools-wrap").classList.add("hidden");
    $("ed-hash-box").classList.add("hidden");
    $("ed-result").classList.add("hidden");
    $("btn-ed-apply").classList.add("hidden");
    $("btn-ed-load-output").classList.add("hidden");
    $("ed-video-player").pause();
    $("ed-video-player").removeAttribute("src");
    $("ed-audio-player").pause();
    $("ed-audio-player").removeAttribute("src");
  }

  async function loadFileIntoEditor(filepath, taskId = null) {
    if (!filepath) return;
    resetEditorView();
    state.editorTaskId = taskId;
    state.editorFilePath = filepath;
    state.editorLastOutput = "";
    $("ed-filepath").value = filepath;
    $("ed-meta").classList.remove("hidden");
    $("ed-meta").innerHTML = "Đang đọc thông tin tệp...";

    try {
      const info = await api(`/api/files/inspect?path=${encodeURIComponent(filepath)}`);
      state.editorKind = info.kind;
      $("ed-title").textContent = `✂️ Editor Studio: ${info.filename}`;
      $("ed-rename-input").value = info.filename;
      $("ed-util-row").classList.remove("hidden");

      const extras = [];
      if (info.width && info.height) extras.push(`${info.width} × ${info.height} px`);
      if (info.duration_str) extras.push(`Thời lượng: ${info.duration_str}`);
      if (info.lines) extras.push(`${info.lines} dòng (${info.chars} ký tự)`);
      if (info.archive_entries !== undefined) extras.push(`${info.archive_entries} mục trong ZIP`);

      $("ed-meta").innerHTML = `
        <div><span>Tên tệp</span><strong>${escapeHtml(info.filename)}</strong></div>
        <div><span>Dung lượng</span><strong>${fmtBytes(info.size)}</strong></div>
        <div><span>Loại tệp</span><strong>${escapeHtml(info.kind.toUpperCase())} (${escapeHtml(info.ext || "file")})</strong></div>
        <div><span>Thông số</span><strong>${escapeHtml(extras.join(" • ") || "Sẵn sàng")}</strong></div>
      `;

      const previewUrl = `/api/files/preview?path=${encodeURIComponent(filepath)}&t=${Date.now()}`;

      if (info.kind === "text") {
        const td = await api(`/api/files/text?path=${encodeURIComponent(filepath)}`);
        $("ed-text-area").value = td.content;
        $("ed-text-stats").textContent = `${td.lines} dòng • ${td.chars} ký tự (${td.encoding})`;
        $("ed-text-wrap").classList.remove("hidden");
      } else {
        if (info.kind === "video") {
          $("ed-preview-stage").classList.remove("hidden");
          const vp = $("ed-video-player");
          vp.src = previewUrl;
          vp.classList.remove("hidden");
          $("ed-timeline-bar").classList.remove("hidden");
          switchEditorPanel("video");
        } else if (info.kind === "audio") {
          $("ed-preview-stage").classList.remove("hidden");
          const ap = $("ed-audio-player");
          ap.src = previewUrl;
          ap.classList.remove("hidden");
          $("ed-timeline-bar").classList.remove("hidden");
          switchEditorPanel("audio");
        } else if (info.kind === "image") {
          $("ed-preview-stage").classList.remove("hidden");
          const ip = $("ed-img-preview");
          ip.src = previewUrl;
          ip.classList.remove("hidden");
          switchEditorPanel("image");
        } else if (info.kind === "archive") {
          switchEditorPanel("archive");
        } else {
          switchEditorPanel("video");
        }
        $("ed-tools-wrap").classList.remove("hidden");
        $("btn-ed-apply").classList.remove("hidden");
      }
    } catch (err) {
      $("ed-meta").innerHTML = `<div class="span-2" style="color:var(--danger)">${escapeHtml(err.message)}</div>`;
    }
  }

  // Live video/audio current time display & 1-click trim marker buttons
  function activeMediaEl() {
    if (!$("ed-video-player").classList.contains("hidden")) return $("ed-video-player");
    if (!$("ed-audio-player").classList.contains("hidden")) return $("ed-audio-player");
    return null;
  }
  ["ed-video-player", "ed-audio-player"].forEach((id) => {
    $(id).addEventListener("timeupdate", () => {
      $("ed-cur-time").textContent = fmtHMS($(id).currentTime);
    });
  });
  $("btn-mark-start").addEventListener("click", () => {
    const el = activeMediaEl();
    if (!el) return;
    const t = fmtHMS(el.currentTime);
    if ($("ed-mode").value === "audio") $("ed-a-start").value = t;
    else $("ed-v-start").value = t;
    toast(`Đã đặt mốc Bắt đầu = ${t}`);
  });
  $("btn-mark-end").addEventListener("click", () => {
    const el = activeMediaEl();
    if (!el) return;
    const t = fmtHMS(el.currentTime);
    if ($("ed-mode").value === "audio") $("ed-a-end").value = t;
    else $("ed-v-end").value = t;
    toast(`Đã đặt mốc Kết thúc = ${t}`);
  });

  // Open standalone Editor Studio from Toolbar
  function openStandaloneStudio() {
    resetEditorView();
    state.editorTaskId = null;
    state.editorFilePath = "";
    $("ed-title").textContent = "✂️ Editor Studio — Chỉnh Sửa Nội Dung Tệp & Video";
    $("ed-filepath").value = "";
    openModal("modal-editor");
  }
  $("btn-open-studio").addEventListener("click", openStandaloneStudio);
  $("btn-empty-studio").addEventListener("click", openStandaloneStudio);

  $("btn-ed-browse").addEventListener("click", async () => {
    try {
      const res = await api("/api/files/browse", { method: "POST" });
      if (res.filepath) await loadFileIntoEditor(res.filepath, null);
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("btn-ed-load").addEventListener("click", () => {
    const p = $("ed-filepath").value.trim();
    if (p) loadFileIntoEditor(p, null);
  });
  $("btn-ed-openfolder").addEventListener("click", async () => {
    if (!state.editorFilePath) return;
    await api(`/api/files/open-folder?path=${encodeURIComponent(state.editorFilePath)}`, { method: "POST" }).catch((e) => toast(e.message, "error"));
  });

  // Text content editing actions
  $("ed-text-area").addEventListener("input", () => {
    const v = $("ed-text-area").value;
    $("ed-text-stats").textContent = `${v.split("\n").length} dòng • ${v.length} ký tự (chưa lưu)`;
  });
  $("btn-text-replace").addEventListener("click", () => {
    const find = $("ed-find").value;
    const rep = $("ed-replace").value;
    if (!find) return toast("Nhập chuỗi cần tìm.", "error");
    const ta = $("ed-text-area");
    const count = ta.value.split(find).length - 1;
    ta.value = ta.value.split(find).join(rep);
    toast(`Đã thay thế ${count} vị trí.`, "success");
  });
  $("btn-text-json").addEventListener("click", () => {
    try {
      const obj = JSON.parse($("ed-text-area").value);
      $("ed-text-area").value = JSON.stringify(obj, null, 2);
      toast("Đã định dạng đẹp JSON!", "success");
    } catch (e) {
      toast("Nội dung không phải JSON hợp lệ: " + e.message, "error");
    }
  });

  async function saveText(saveAsCopy) {
    if (!state.editorFilePath) return;
    try {
      const res = await api("/api/files/text", {
        method: "POST",
        body: JSON.stringify({
          filepath: state.editorFilePath,
          content: $("ed-text-area").value,
          save_as_copy: saveAsCopy,
        }),
      });
      const box = $("ed-result");
      box.className = "info-banner success";
      box.textContent = `✅ ${res.summary} (${res.lines} dòng) — ${res.output_path}`;
      toast(res.summary, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }
  $("btn-text-save").addEventListener("click", () => saveText(false));
  $("btn-text-save-copy").addEventListener("click", () => saveText(true));

  // Rename & Hash in Editor
  $("btn-ed-rename").addEventListener("click", async () => {
    const name = $("ed-rename-input").value.trim();
    if (!name || !state.editorFilePath) return;
    try {
      if (state.editorTaskId) {
        const updated = await api(`/api/downloads/${state.editorTaskId}/rename`, {
          method: "POST",
          body: JSON.stringify({ new_filename: name }),
        });
        await loadFileIntoEditor(updated.filepath, state.editorTaskId);
        toast(`Đã đổi tên thành: ${updated.filename}`, "success");
      } else {
        const res = await api(`/api/files/rename?path=${encodeURIComponent(state.editorFilePath)}`, {
          method: "POST",
          body: JSON.stringify({ new_filename: name }),
        });
        await loadFileIntoEditor(res.output_path, null);
        toast(`Đã đổi tên thành: ${res.output_filename}`, "success");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-ed-hash").addEventListener("click", async () => {
    if (!state.editorFilePath) return;
    const box = $("ed-hash-box");
    box.className = "info-banner";
    box.textContent = "Đang tính mã băm SHA-256 & MD5...";
    try {
      const h = await api(`/api/files/hash?path=${encodeURIComponent(state.editorFilePath)}`);
      box.innerHTML = `<div><strong>SHA-256:</strong> ${escapeHtml(h.sha256)}</div><div><strong>MD5:</strong> ${escapeHtml(h.md5)}</div>`;
    } catch (err) {
      box.className = "info-banner error";
      box.textContent = err.message;
    }
  });

  // Apply Media / Archive Edits
  $("btn-ed-apply").addEventListener("click", async () => {
    if (!state.editorFilePath) return toast("Chưa chọn tệp để chỉnh sửa.", "error");
    const mode = $("ed-mode").value;
    const opts = { enabled: true, mode, keep_original: $("ed-keep").checked };
    if (mode === "video") {
      opts.output_format = $("ed-v-fmt").value;
      opts.start_time = $("ed-v-start").value.trim() || null;
      opts.end_time = $("ed-v-end").value.trim() || null;
      opts.speed = Number($("ed-v-spd").value) || 1.0;
      opts.watermark_text = $("ed-v-wm").value.trim() || null;
      opts.watermark_pos = $("ed-v-wmpos").value;
      opts.watermark_size = Number($("ed-v-wmsize").value) || 28;
      opts.watermark_color = $("ed-v-wmcolor").value || "#ffffff";
      opts.crop_aspect = $("ed-v-crop").value || null;
      opts.resolution = $("ed-v-res").value || null;
      opts.rotate_deg = Number($("ed-v-rot").value) || 0;
      opts.volume_db = Number($("ed-v-vol").value) || 0;
      opts.brightness = Number($("ed-v-bright").value) || 0;
      opts.contrast = Number($("ed-v-contrast").value) || 1;
      opts.flip_h = $("ed-v-fliph").checked;
      opts.mute_audio = $("ed-v-mute").checked;
    } else if (mode === "audio") {
      opts.output_format = $("ed-a-fmt").value;
      opts.start_time = $("ed-a-start").value.trim() || null;
      opts.end_time = $("ed-a-end").value.trim() || null;
      opts.speed = Number($("ed-a-spd").value) || 1.0;
      opts.audio_bitrate = $("ed-a-br").value;
      opts.volume_db = Number($("ed-a-vol").value) || 0;
    } else if (mode === "image") {
      opts.output_format = $("ed-i-fmt").value;
      opts.crop_aspect = $("ed-i-crop").value || null;
      opts.resize_width = Number($("ed-i-w").value) || null;
      opts.resize_height = Number($("ed-i-h").value) || null;
      opts.watermark_text = $("ed-i-wm").value.trim() || null;
      opts.watermark_pos = $("ed-i-wmpos").value;
      opts.watermark_size = Number($("ed-i-wmsize").value) || 28;
      opts.watermark_color = $("ed-i-wmcolor").value || "#ffffff";
      opts.image_quality = Number($("ed-i-q").value) || 88;
      opts.rotate_deg = Number($("ed-i-rot").value) || 0;
      opts.flip_h = $("ed-i-fliph").checked;
      opts.grayscale = $("ed-i-gray").checked;
    } else {
      opts.auto_extract = true;
    }

    const btn = $("btn-ed-apply");
    const resBox = $("ed-result");
    btn.disabled = true;
    btn.textContent = "Đang xử lý...";
    resBox.className = "info-banner";
    resBox.textContent = "Đang thực thi chỉnh sửa nội dung (ffmpeg / Pillow)...";

    try {
      let r;
      if (state.editorTaskId) {
        r = await api(`/api/downloads/${state.editorTaskId}/edit`, {
          method: "POST",
          body: JSON.stringify(opts),
        });
      } else {
        r = await api("/api/files/edit", {
          method: "POST",
          body: JSON.stringify({ filepath: state.editorFilePath, options: opts }),
        });
      }
      state.editorLastOutput = r.output_path || "";
      resBox.className = "info-banner success";
      resBox.textContent = `✅ ${r.summary} — Đã lưu tại: ${r.output_path}`;
      if (state.editorLastOutput && mode !== "archive") {
        $("btn-ed-load-output").classList.remove("hidden");
      }
      toast(r.summary, "success");
    } catch (err) {
      resBox.className = "info-banner error";
      resBox.textContent = `❌ Lỗi: ${err.message}`;
    } finally {
      btn.disabled = false;
      btn.textContent = "Xuất bản chỉnh sửa";
    }
  });

  $("btn-ed-load-output").addEventListener("click", () => {
    if (state.editorLastOutput) loadFileIntoEditor(state.editorLastOutput, null);
  });

  // --- Automated Test Runner Modal ---
  function openTestModal() { openModal("modal-tests"); }
  $("btn-open-tests").addEventListener("click", openTestModal);
  $("btn-empty-test").addEventListener("click", openTestModal);

  $("btn-run-tests").addEventListener("click", async () => {
    const selected = Array.from(document.querySelectorAll(".test-chk:checked")).map((c) => c.value);
    if (!selected.length) return toast("Hãy chọn ít nhất 1 hạng mục để test.", "error");

    const btn = $("btn-run-tests");
    const sum = $("test-summary");
    const out = $("test-results");
    btn.disabled = true;
    btn.textContent = "Đang chạy kiểm thử...";
    sum.className = "info-banner";
    sum.textContent = `Đang chạy ${selected.length} bài kiểm thử thực tế...`;
    out.innerHTML = "";

    try {
      const report = await api("/api/tests/run", {
        method: "POST",
        body: JSON.stringify({ selected }),
      });
      const allOk = report.failed === 0;
      sum.className = allOk ? "info-banner success" : "info-banner error";
      sum.textContent = `${allOk ? "✅ TẤT CẢ ĐẠT" : "⚠️ CÓ LỖI"}: ${report.passed}/${report.total} bài test đạt trong ${report.duration_ms} ms`;

      out.innerHTML = report.results
        .map(
          (r) => `
          <div class="test-card ${r.passed ? "" : "fail"}">
            <div class="test-card-top">
              <span>${r.passed ? "✅" : "❌"} ${escapeHtml(r.name)}</span>
              <span class="pill">${r.duration_ms} ms</span>
            </div>
            <div class="test-card-detail">${escapeHtml(r.passed ? r.detail : r.error)}</div>
          </div>`
        )
        .join("");
    } catch (err) {
      sum.className = "info-banner error";
      sum.textContent = `Lỗi chạy test: ${err.message}`;
    } finally {
      btn.disabled = false;
      btn.textContent = "▶ Chạy toàn bộ Test";
    }
  });

  // --- GitHub Auto-Updater Modal ---
  async function checkUpdaterStatus() {
    $("updater-info").innerHTML = "Đang kết nối GitHub API...";
    $("updater-status").classList.add("hidden");
    try {
      const u = await api("/api/updater/check");
      $("updater-info").innerHTML = `
        <div><span>Phiên bản hiện tại</span><strong>v${escapeHtml(u.app_version)} (${escapeHtml(u.local_short || "local")})</strong></div>
        <div><span>Bản mới nhất trên GitHub</span><strong>${escapeHtml(u.remote_short || "—")} ${u.has_update ? "🆕 Có bản mới!" : "✅ Mới nhất"}</strong></div>
        <div class="span-2"><span>Commit mới nhất</span><strong>${escapeHtml(u.remote_message || "—")}</strong></div>
        <div class="span-2"><span>Trạng thái</span><strong>${u.has_update ? "Có bản cập nhật mới — nhấn Cập nhật ngay để đồng bộ & tự reload!" : "Hệ thống của bạn đang ở bản mới nhất trên GitHub."}</strong></div>
      `;
    } catch (err) {
      $("updater-info").innerHTML = `<div class="span-2" style="color:var(--danger)">${escapeHtml(err.message)}</div>`;
    }
  }

  $("btn-open-updater").addEventListener("click", () => {
    openModal("modal-updater");
    checkUpdaterStatus();
  });
  $("btn-updater-check").addEventListener("click", checkUpdaterStatus);
  $("btn-updater-apply").addEventListener("click", async () => {
    const btn = $("btn-updater-apply");
    const st = $("updater-status");
    btn.disabled = true;
    st.className = "info-banner";
    st.textContent = "Đang tải bản cập nhật từ GitHub, đồng bộ Extension & khởi động lại Server...";
    try {
      const res = await api("/api/updater/apply", { method: "POST" });
      st.className = "info-banner success";
      st.textContent = `✅ ${res.summary}`;
      toast(res.summary, "success");
      if (res.updated) setTimeout(() => location.reload(), 2000);
    } catch (err) {
      st.className = "info-banner error";
      st.textContent = `❌ Lỗi cập nhật: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  });
  $("btn-updater-restart").addEventListener("click", async () => {
    await api("/api/updater/restart", { method: "POST" }).catch(() => {});
    toast("🔄 Đã gửi lệnh khởi động lại Server...", "info");
    setTimeout(() => location.reload(), 2200);
  });

  // --- Extension Guide & Live Sync Modal ---
  async function refreshExtensionInfoBox() {
    try {
      const info = await api("/api/extension/info");
      $("ext-path-box").innerHTML = `
        <div><strong>Phiên bản Extension đang đồng bộ:</strong> v${escapeHtml(info.extension_version || "—")} (hash: <code>${escapeHtml(info.ext_hash || "")}</code>)</div>
        <div style="margin-top:4px"><strong>Thư mục Extension (Load unpacked):</strong> ${escapeHtml(info.extension_dir)}</div>
        ${info.zip_path ? `<div style="margin-top:4px"><strong>Tệp nén tự đồng bộ mới nhất:</strong> ${escapeHtml(info.zip_path)}</div>` : ""}
      `;
    } catch {
      $("ext-path-box").textContent = "browser_extension/";
    }
  }

  $("btn-open-ext").addEventListener("click", async () => {
    openModal("modal-ext");
    await refreshExtensionInfoBox();
  });

  $("btn-ext-sync-rebuild").addEventListener("click", async () => {
    try {
      const st = await api("/api/sync/rebuild", { method: "POST" });
      await refreshExtensionInfoBox();
      toast(`✅ Đã đồng bộ & đóng gói Extension v${st.extension_version} (build ${st.build_id})!`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });
  $("btn-open-ext-folder").addEventListener("click", async () => {
    try {
      await api("/api/extension/open-folder", { method: "POST" });
      toast("Đã mở thư mục Extension trong Explorer!", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Row click delegation
  $("task-list").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-act]");
    if (!btn) return;
    const row = btn.closest("[data-id]");
    const id = row.dataset.id;
    const act = btn.dataset.act;
    const task = state.tasks.get(id);
    try {
      if (act === "pause") await api(`/api/downloads/${id}/pause`, { method: "POST" });
      else if (act === "resume") await api(`/api/downloads/${id}/resume`, { method: "POST" });
      else if (act === "open") await api(`/api/downloads/${id}/open`, { method: "POST" });
      else if (act === "folder") await api(`/api/downloads/${id}/folder`, { method: "POST" });
      else if (act === "edit" && task && task.filepath) {
        openModal("modal-editor");
        await loadFileIntoEditor(task.filepath, task.id);
      } else if (act === "detail" && task) {
        state.detailTaskId = id;
        renderDetail(task);
        openModal("modal-detail");
      } else if (act === "delete") {
        await api(`/api/downloads/${id}`, { method: "DELETE" });
        toast("Đã xóa khỏi danh sách.");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Sidebar filters
  document.querySelectorAll(".nav-item[data-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.filter = btn.dataset.filter || "all";
      render();
    });
  });

  $("search-input").addEventListener("input", (e) => {
    state.search = e.target.value.trim();
    render();
  });

  // Add URL modal
  function updateProfileUI() {
    const p = $("add-profile").value;
    $("add-audio-fmt-wrap").style.display = p === "audio" ? "flex" : "none";
    $("add-sub-wrap").style.display = p === "audio" ? "none" : "flex";
  }
  $("add-profile").addEventListener("change", updateProfileUI);

  function resetAddModal() {
    state.analyzed = null;
    $("add-url").value = "";
    $("add-filename").value = "";
    $("add-referer").value = "";
    $("add-cookies").value = "";
    $("add-profile").value = "auto";
    $("add-audio-fmt").value = "mp3";
    $("add-subtitles").checked = false;
    $("add-organize").checked = !!state.settings?.organize_by_category;
    updateProfileUI();
    $("add-savedir").value = state.settings?.download_dir || "";
    $("add-connections").value = String(state.settings?.default_connections || 8);
    $("analyze-status").classList.add("hidden");
    $("video-preview").classList.add("hidden");
    $("playlist-preview").classList.add("hidden");
    $("format-field").classList.add("hidden");
    $("add-format").innerHTML = "";
    $("pp-enabled").checked = false;
    $("pp-controls").classList.add("hidden");
    switchPPPanel("video");
  }

  $("btn-pl-all").addEventListener("click", () => {
    document.querySelectorAll(".pl-chk").forEach((c) => (c.checked = true));
  });
  $("btn-pl-none").addEventListener("click", () => {
    document.querySelectorAll(".pl-chk").forEach((c) => (c.checked = false));
  });

  $("btn-open-add").addEventListener("click", () => {
    resetAddModal();
    openModal("modal-add");
    setTimeout(() => $("add-url").focus(), 60);
  });
  $("btn-empty-add").addEventListener("click", () => $("btn-open-add").click());

  $("btn-analyze").addEventListener("click", async () => {
    const url = $("add-url").value.trim();
    if (!url) return toast("Vui lòng nhập đường dẫn URL.", "error");
    const status = $("analyze-status");
    status.className = "info-banner";
    status.textContent = "Đang phân tích đường dẫn & phân loại định dạng phù hợp...";
    $("video-preview").classList.add("hidden");
    $("playlist-preview").classList.add("hidden");
    $("format-field").classList.add("hidden");

    try {
      const info = await api("/api/analyze", {
        method: "POST",
        body: JSON.stringify({
          url,
          referer: $("add-referer").value.trim() || null,
          cookies: $("add-cookies").value.trim() || null,
          download_profile: $("add-profile").value || "auto",
        }),
      });
      state.analyzed = info;
      const notePrefix = info.note ? `${info.note} • ` : "";
      if (info.type === "playlist") {
        status.className = "info-banner success";
        status.textContent = `${notePrefix}Phát hiện Playlist (${info.platform}) gồm ${info.count} mục! Chọn các video muốn tải rồi bấm Bắt đầu tải ngay.`;
        $("pl-title").textContent = `${info.title} (${info.count} mục)`;
        $("pl-list").innerHTML = (info.items || [])
          .map(
            (it) => `
            <div class="grab-item">
              <label>
                <input type="checkbox" class="pl-chk" value="${escapeHtml(it.url)}" checked />
                <span class="pill">#${it.index}</span>
                <span class="grab-label" title="${escapeHtml(it.title)}">${escapeHtml(it.title)}</span>
              </label>
              <span class="tabular" style="color:var(--text-muted)">${fmtDuration(it.duration)}</span>
            </div>`
          )
          .join("");
        $("playlist-preview").classList.remove("hidden");
      } else if (info.type === "exportable" || info.type === "webpage") {
        status.className = "info-banner success";
        status.textContent = info.note || `Đã nhận diện ${info.title}. Chọn định dạng xuất bên dưới!`;
        $("add-filename").value = info.suggested_filename || "";
        $("format-field-label").textContent =
          info.type === "exportable"
            ? "Chọn định dạng tài liệu / trình chiếu / bảng tính muốn xuất"
            : "Chọn định dạng lưu trang web thành văn bản";
        const sel = $("add-format");
        sel.innerHTML = (info.formats || [])
          .map((f, idx) => `<option value="${idx}">${escapeHtml(f.label)}</option>`)
          .join("");
        $("format-field").classList.remove("hidden");
      } else if (info.type === "video") {
        status.className = "info-banner success";
        status.textContent = `${notePrefix}Đã nhận diện video từ ${info.platform}. Chọn chất lượng Video hoặc Âm thanh bên dưới!`;
        $("vp-thumb").src = info.thumbnail || "";
        $("vp-platform").textContent = info.platform || "VIDEO";
        $("vp-title").textContent = info.title || "";
        $("vp-sub").textContent = [info.uploader, fmtDuration(info.duration)].filter(Boolean).join(" • ");
        $("video-preview").classList.remove("hidden");
        $("add-filename").value = info.suggested_filename || "";
        $("format-field-label").textContent = "Chọn chất lượng Video / định dạng Âm thanh";
        const sel = $("add-format");
        sel.innerHTML = (info.formats || [])
          .map((f, idx) => `<option value="${idx}">${escapeHtml(f.label)}${f.filesize ? ` (~${fmtBytes(f.filesize)})` : ""}</option>`)
          .join("");
        $("format-field").classList.remove("hidden");
        switchPPPanel("video");
      } else {
        const rangeTxt = info.supports_range ? "Đa luồng siêu tốc ✅" : "Tải đơn luồng an toàn";
        status.className = "info-banner success";
        status.textContent = `${notePrefix}Tệp: ${info.filename} • Nhóm: ${catShort(info.category)} • Dung lượng: ${fmtBytes(info.total_bytes)} • ${rangeTxt}`;
        $("add-filename").value = info.filename || "";
        if (info.category === "images") switchPPPanel("image");
        else if (info.category === "audio") switchPPPanel("audio");
        else if ((info.filename || "").toLowerCase().endsWith(".zip")) switchPPPanel("archive");
        else switchPPPanel("video");
      }
    } catch (err) {
      status.className = "info-banner error";
      status.textContent = `Không thể phân tích: ${err.message}`;
    }
  });

  async function submitAdd(autoStart) {
    if (state.analyzed && state.analyzed.type === "playlist") {
      const urls = Array.from(document.querySelectorAll(".pl-chk:checked")).map((c) => c.value);
      if (!urls.length) return toast("Hãy chọn ít nhất 1 video trong Playlist.", "error");
      try {
        const res = await api("/api/downloads/batch", {
          method: "POST",
          body: JSON.stringify({
            urls,
            connections: Number($("add-connections").value) || 8,
            save_dir: $("add-savedir").value.trim() || null,
            download_profile: $("add-profile").value || "auto",
            organize_by_category: $("add-organize").checked,
          }),
        });
        closeModal("modal-add");
        toast(`Đã thêm ${res.count} video từ Playlist vào hàng đợi tải!`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
      return;
    }

    const url = $("add-url").value.trim();
    if (!url) return toast("Vui lòng nhập đường dẫn URL.", "error");
    const profile = $("add-profile").value || "auto";
    const payload = {
      url,
      filename: $("add-filename").value.trim() || null,
      save_dir: $("add-savedir").value.trim() || null,
      connections: Number($("add-connections").value) || 8,
      download_profile: profile,
      audio_only: profile === "audio",
      audio_format: profile === "audio" ? $("add-audio-fmt").value : null,
      download_subtitles: $("add-subtitles").checked,
      organize_by_category: $("add-organize").checked,
      referer: $("add-referer").value.trim() || null,
      cookies: $("add-cookies").value.trim() || null,
      post_process: readAddPostProcess(),
      auto_start: autoStart,
    };

    if (state.analyzed && state.analyzed.type === "video") {
      payload.task_type = "video";
      payload.thumbnail = state.analyzed.thumbnail || null;
      const idx = Number($("add-format").value || 0);
      const chosen = (state.analyzed.formats || [])[idx];
      if (chosen) {
        payload.format_id = chosen.format_id;
        payload.audio_only = !!chosen.audio_only;
        if (chosen.audio_format) payload.audio_format = chosen.audio_format;
      }
    } else if (state.analyzed && (state.analyzed.type === "exportable" || state.analyzed.type === "webpage")) {
      const idx = Number($("add-format").value || 0);
      const chosen = (state.analyzed.formats || [])[idx];
      if (chosen) {
        payload.export_format = chosen.ext || chosen.format_id;
        payload.task_type = "http";
        if (payload.filename && payload.export_format && !payload.filename.toLowerCase().endsWith("." + payload.export_format)) {
          payload.filename = payload.filename.replace(/\.[^.]+$/, "") + "." + payload.export_format;
        }
      }
    }

    try {
      await api("/api/downloads", { method: "POST", body: JSON.stringify(payload) });
      closeModal("modal-add");
      toast(autoStart ? "Đã thêm và bắt đầu tải!" : "Đã thêm vào danh sách chờ.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // --- Web Page Link Grabber (IDM Site Grabber) ---
  let grabbedItems = [];
  let grabFilter = "all";

  function renderGrabList() {
    const filtered = grabFilter === "all" ? grabbedItems : grabbedItems.filter((x) => x.category === grabFilter);
    $("grab-list").innerHTML = filtered.length
      ? filtered
          .map(
            (it) => `
          <div class="grab-item">
            <label>
              <input type="checkbox" class="grab-chk" value="${escapeHtml(it.url)}" checked />
              <span class="pill">${escapeHtml(it.ext || it.category)}</span>
              <span class="grab-label" title="${escapeHtml(it.url)}">${escapeHtml(it.label)}</span>
            </label>
          </div>`
          )
          .join("")
      : `<div style="padding:14px;text-align:center;color:var(--text-muted)">Không có liên kết thuộc danh mục này.</div>`;
  }

  $("btn-open-grabber").addEventListener("click", () => {
    $("grab-url").value = "";
    $("grab-status").classList.add("hidden");
    $("grab-results-wrap").classList.add("hidden");
    grabbedItems = [];
    grabFilter = "all";
    openModal("modal-grabber");
    setTimeout(() => $("grab-url").focus(), 60);
  });

  $("grab-filters").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-gf]");
    if (!btn) return;
    grabFilter = btn.dataset.gf;
    $("grab-filters").querySelectorAll(".btn").forEach((b) => b.classList.remove("btn-accent-soft"));
    btn.classList.add("btn-accent-soft");
    renderGrabList();
  });

  $("btn-grab-all").addEventListener("click", () => document.querySelectorAll(".grab-chk").forEach((c) => (c.checked = true)));
  $("btn-grab-none").addEventListener("click", () => document.querySelectorAll(".grab-chk").forEach((c) => (c.checked = false)));

  $("btn-grab-scan").addEventListener("click", async () => {
    const url = $("grab-url").value.trim();
    if (!url) return toast("Hãy nhập địa chỉ trang web cần quét.", "error");
    const st = $("grab-status");
    const btn = $("btn-grab-scan");
    btn.disabled = true;
    st.className = "info-banner";
    st.textContent = "Đang quét toàn bộ video, .m3u8, tài liệu, tệp nén và hình ảnh trên trang...";
    $("grab-results-wrap").classList.add("hidden");

    try {
      const res = await api("/api/grab-links", { method: "POST", body: JSON.stringify({ url }) });
      grabbedItems = res.items || [];
      if (!grabbedItems.length) {
        st.className = "info-banner error";
        st.textContent = "Không phát hiện liên kết tải trực tiếp nào trên trang này (trang có thể tải nội dung bằng JavaScript động — hãy dùng Extension trên trình duyệt!).";
      } else {
        st.className = "info-banner success";
        st.textContent = `Đã tìm thấy ${grabbedItems.length} liên kết tải xuống trên "${res.page_title}".`;
        grabFilter = "all";
        renderGrabList();
        $("grab-results-wrap").classList.remove("hidden");
      }
    } catch (err) {
      st.className = "info-banner error";
      st.textContent = `Lỗi quét trang: ${err.message}`;
    } finally {
      btn.disabled = false;
    }
  });

  $("btn-grab-download").addEventListener("click", async () => {
    const urls = Array.from(document.querySelectorAll(".grab-chk:checked")).map((c) => c.value);
    if (!urls.length) return toast("Hãy chọn ít nhất 1 liên kết để tải.", "error");
    try {
      const res = await api("/api/downloads/batch", {
        method: "POST",
        body: JSON.stringify({
          urls,
          connections: state.settings?.default_connections || 8,
        }),
      });
      closeModal("modal-grabber");
      toast(`Đã thêm ${res.count} mục từ trang web vào hàng đợi tải siêu tốc!`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("btn-add-start").addEventListener("click", () => submitAdd(true));
  $("btn-add-paused").addEventListener("click", () => submitAdd(false));

  // Batch modal
  $("btn-open-batch").addEventListener("click", () => {
    $("batch-urls").value = "";
    $("batch-savedir").value = state.settings?.download_dir || "";
    openModal("modal-batch");
  });

  $("btn-batch-start").addEventListener("click", async () => {
    const urls = $("batch-urls").value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!urls.length) return toast("Chưa nhập đường dẫn nào.", "error");
    try {
      const res = await api("/api/downloads/batch", {
        method: "POST",
        body: JSON.stringify({
          urls,
          connections: Number($("batch-connections").value) || 8,
          save_dir: $("batch-savedir").value.trim() || null,
        }),
      });
      closeModal("modal-batch");
      toast(`Đã thêm ${res.count} tác vụ tải xuống!`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Bulk toolbar actions
  $("btn-resume-all").addEventListener("click", () => api("/api/downloads/resume-all", { method: "POST" }));
  $("btn-pause-all").addEventListener("click", () => api("/api/downloads/pause-all", { method: "POST" }));
  $("btn-clear-completed").addEventListener("click", async () => {
    const res = await api("/api/downloads/clear-completed", { method: "POST" });
    toast(`Đã xóa ${res.removed} mục đã xong.`);
  });

  // Theme toggle
  $("btn-theme").addEventListener("click", async () => {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    const next = cur === "dark" ? "light" : "dark";
    applyTheme(next);
    if (state.settings) {
      state.settings.theme = next;
      await api("/api/settings", { method: "PUT", body: JSON.stringify(state.settings) }).catch(() => {});
    }
  });

  // Settings modal
  $("btn-settings").addEventListener("click", async () => {
    const s = state.settings || {};
    $("set-dir").value = s.download_dir || "";
    $("set-conns").value = s.default_connections || 8;
    $("set-max").value = s.max_concurrent_downloads || 3;
    $("set-limit").value = s.speed_limit_kbps || 0;
    $("set-social").checked = s.auto_detect_social !== false;
    $("set-organize").checked = !!s.organize_by_category;
    openModal("modal-settings");
    try {
      const auto = await api("/api/system/autostart");
      if ($("set-autostart")) $("set-autostart").checked = !!auto.enabled;
      if ($("set-autostart-info")) {
        $("set-autostart-info").textContent = auto.enabled
          ? "✅ Đang bật: HyperDM tự khởi động ẩn trong khay hệ thống mỗi khi bật máy."
          : "Tắt: chỉ chạy khi bạn mở HyperDM thủ công.";
      }
    } catch {}
    try {
      const hw = await api("/api/system/hardware");
      if ($("set-hw-mode")) $("set-hw-mode").value = hw.mode_setting || "auto";
      if ($("set-hw-info") && hw.specs) {
        $("set-hw-info").textContent = `Phần cứng máy: ${hw.specs.cpu_cores} luồng CPU • ${hw.specs.ram_total_gb} GB RAM (còn trống ${hw.specs.ram_avail_gb} GB) → Đang chạy: ${hw.profile?.label || hw.active_mode}`;
      }
      document.body.classList.toggle("low-spec-mode", !!hw.profile?.ui_low_spec);
    } catch {}
  });

  // Auto-apply low-spec UI optimizations on startup
  api("/api/system/hardware").then((hw) => {
    if (hw?.profile?.ui_low_spec) document.body.classList.add("low-spec-mode");
  }).catch(() => {});

  $("btn-save-settings").addEventListener("click", async () => {
    const payload = {
      ...(state.settings || {}),
      download_dir: $("set-dir").value.trim(),
      default_connections: Math.min(32, Math.max(1, Number($("set-conns").value) || 8)),
      max_concurrent_downloads: Math.min(10, Math.max(1, Number($("set-max").value) || 3)),
      speed_limit_kbps: Math.max(0, Number($("set-limit").value) || 0),
      auto_detect_social: $("set-social").checked,
      organize_by_category: $("set-organize").checked,
    };
    try {
      state.settings = await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
      if ($("set-autostart")) {
        await api("/api/system/autostart", {
          method: "POST",
          body: JSON.stringify({ enabled: $("set-autostart").checked, hidden: true }),
        }).catch(() => {});
      }
      if ($("set-hw-mode")) {
        const hw = await api("/api/system/hardware", {
          method: "POST",
          body: JSON.stringify({ mode: $("set-hw-mode").value }),
        }).catch(() => null);
        if (hw?.profile) document.body.classList.toggle("low-spec-mode", !!hw.profile.ui_low_spec);
      }
      closeModal("modal-settings");
      toast("Đã lưu cài đặt!", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Speed sparkline loop
  function drawSparkline() {
    const active = Array.from(state.tasks.values()).filter((t) => t.status === "downloading");
    const speed = active.reduce((a, t) => a + (t.speed || 0), 0);
    state.speedHistory.push(speed);
    if (state.speedHistory.length > 60) state.speedHistory.shift();

    const canvas = $("speed-chart");
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const max = Math.max(...state.speedHistory, 1024 * 100);
    const step = w / (state.speedHistory.length - 1);

    ctx.beginPath();
    state.speedHistory.forEach((v, i) => {
      const x = i * step;
      const y = h - (v / max) * (h - 6) - 2;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 1.8;
    ctx.stroke();

    ctx.lineTo(w, h);
    ctx.lineTo(0, h);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, "rgba(34, 211, 238, 0.28)");
    grad.addColorStop(1, "rgba(34, 211, 238, 0.0)");
    ctx.fillStyle = grad;
    ctx.fill();
  }

  setInterval(drawSparkline, 500);
  connectWS();
})();

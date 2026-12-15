const state = {
  mode: "profile",
  activeJobId: null,
  pollTimer: null,
  selectedFolder: "",
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

// Tabs
$$(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    const mode = btn.dataset.mode;
    state.mode = mode;
    hideDupBox();
    $$(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    $$(".mode-section").forEach((sec) =>
      sec.classList.toggle("active", sec.dataset.section === mode)
    );
  });
});

// Session Modal
function openSessionModal() {
  $("#sessionModal").classList.remove("hidden");
  $("#sessionModalStatus").classList.add("hidden");
}

function closeSessionModal() {
  $("#sessionModal").classList.add("hidden");
}

$("#btnOpenSessionModal").addEventListener("click", openSessionModal);
$("#btnCloseSessionModal").addEventListener("click", closeSessionModal);
$("#sessionModal .modal-backdrop").addEventListener("click", closeSessionModal);

function showModalStatus(message, isOk) {
  const el = $("#sessionModalStatus");
  el.textContent = message;
  el.className = `alert ${isOk ? "alert-ok" : "alert-err"}`;
}

function updateSessionBadge(summary, verifiedUsername = null) {
  const badge = $("#sessionBadge");
  const text = $("#sessionBadgeText");
  if (verifiedUsername) {
    badge.className = "session-badge status-ok";
    text.textContent = `Đã đăng nhập: @${verifiedUsername}`;
    if (summary && summary.incomplete) {
      badge.className = "session-badge status-warn";
      text.textContent += " · cookie thiếu, nên dán lại đủ (Export JSON)";
    }
  } else if (summary && summary.has_cookies) {
    badge.className = summary.incomplete ? "session-badge status-warn" : "session-badge status-ok";
    text.textContent = summary.incomplete
      ? `Cookie thiếu (${summary.missing_cookies.join(", ")}) — dán lại bằng Export JSON`
      : `Đã lưu cookie (${summary.masked_sessionid})`;
  } else {
    badge.className = "session-badge status-warn";
    text.textContent = "Chưa cấu hình cookie";
  }
}

async function fetchSession() {
  try {
    const res = await fetch("/api/session");
    const data = await res.json();
    updateSessionBadge(data);
  } catch (err) {
    console.error(err);
  }
}

$("#btnSaveSession").addEventListener("click", async () => {
  const raw = $("#cookieInput").value.trim();
  if (!raw) {
    showModalStatus("Vui lòng dán chuỗi Cookie hoặc sessionid trước khi lưu.", false);
    return;
  }
  const btn = $("#btnSaveSession");
  btn.disabled = true;
  btn.textContent = "Đang xác thực...";
  try {
    const res = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raw_cookies: raw, verify: true }),
    });
    const data = await res.json();
    if (!res.ok) {
      showModalStatus(data.detail || "Lỗi lưu cookie.", false);
    } else {
      showModalStatus(data.message, Boolean(data.verified));
      updateSessionBadge(data.summary, data.username);
      if (data.verified) {
        $("#cookieInput").value = "";
      }
    }
  } catch (err) {
    showModalStatus("Không thể kết nối server: " + err.message, false);
  } finally {
    btn.disabled = false;
    btn.textContent = "Lưu & Xác thực";
  }
});

$("#btnVerifySession").addEventListener("click", async () => {
  const btn = $("#btnVerifySession");
  btn.disabled = true;
  btn.textContent = "Đang kiểm tra...";
  try {
    const res = await fetch("/api/session/verify", { method: "POST" });
    const data = await res.json();
    showModalStatus(data.message, Boolean(data.verified));
    updateSessionBadge(data.summary, data.username);
  } catch (err) {
    showModalStatus("Lỗi kiểm tra phiên: " + err.message, false);
  } finally {
    btn.disabled = false;
    btn.textContent = "Kiểm tra phiên hiện tại";
  }
});

$("#btnDeleteSession").addEventListener("click", async () => {
  const res = await fetch("/api/session", { method: "DELETE" });
  const data = await res.json();
  updateSessionBadge(data.summary);
  showModalStatus("Đã xóa cookie đã lưu.", true);
});

// Download Form
function parseLines(text) {
  return text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
}

// ===== Check trùng link (theo ID bài) =====
// Lần bấm "Bắt đầu tải" đầu: hỏi server bài nào đã tải. Có trùng thì hiện khung chọn và dừng;
// bấm lại (danh sách link không đổi) thì tải theo lựa chọn Bỏ qua / Vẫn tải.
let dupState = null; // { sig, dups }

function hideDupBox() {
  dupState = null;
  const box = $("#dupBox");
  box.classList.add("hidden");
  box.innerHTML = "";
}

function renderDupBox(dups, newCount) {
  const box = $("#dupBox");
  const rows = dups
    .map((d, i) => {
      const where = d.repeat && !d.at
        ? "Trùng với link khác trong danh sách"
        : `Đã tải ${escapeHtml(d.at)} · ${d.where.length ? d.where.map(escapeHtml).join("; ") : "chưa chia vào thư viện"}`;
      return `<div class="dup-row">
        <div class="dup-info">${escapeHtml(d.id)}<small>${where}</small></div>
        <div class="dup-choice">
          <label><input type="radio" name="dup${i}" value="skip" checked /> Bỏ qua</label>
          <label><input type="radio" name="dup${i}" value="keep" /> Vẫn tải</label>
        </div>
      </div>`;
    })
    .join("");
  box.innerHTML = `<div class="dup-title">${dups.length} bài đã tải trước đây</div>${rows}
    <div class="dup-foot">${newCount} bài mới sẽ được tải. Chọn xong bấm "Bắt đầu tải" lần nữa.</div>`;
  box.classList.remove("hidden");
}

async function checkDuplicateLinks(targets) {
  const sig = targets.join("\n");
  if (dupState && dupState.sig === sig) {
    const skip = new Set();
    dupState.dups.forEach((d, i) => {
      const choice = document.querySelector(`input[name="dup${i}"]:checked`);
      if (!choice || choice.value === "skip") skip.add(d.target);
    });
    hideDupBox();
    const kept = targets.filter((t) => !skip.has(t));
    if (kept.length === 0) {
      alert("Tất cả link đều đã tải trước đây, không còn link nào để tải.");
      return null;
    }
    return kept;
  }

  const btn = $("#btnStartDownload");
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Đang kiểm tra trùng…";
  try {
    const res = await fetch("/api/check-duplicates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ targets }),
    });
    if (!res.ok) return targets; // không check được thì vẫn cho tải như trước
    const data = await res.json();
    if (!data.duplicates || data.duplicates.length === 0) {
      hideDupBox();
      return targets;
    }
    dupState = { sig, dups: data.duplicates };
    renderDupBox(data.duplicates, data.new_count);
    return null;
  } catch (err) {
    return targets;
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

["#postTargets", "#tiktokPostTargets", "#threadsPostTargets"].forEach((sel) => {
  $(sel)?.addEventListener("input", () => {
    if (dupState) hideDupBox();
  });
});

$("#downloadForm").addEventListener("submit", async (e) => {
  e.preventDefault();

  let targets = [];
  const options = {
    download_videos: $("#optDownloadVideos").checked,
    download_captions: $("#optDownloadCaptions").checked,
    save_metadata: $("#optSaveMetadata").checked,
    delay_min: parseFloat($("#optDelayMin").value || "1.5"),
    delay_max: parseFloat($("#optDelayMax").value || "3.5"),
    library_gender: $("#optLibGender")?.value || "",
    library_collection: libCollectionValue(),
    library_concept: libConceptValue(),
  };

  if (!!options.library_gender !== !!options.library_collection) {
    alert("Hãy chọn đủ cả giới tính và bộ sưu tập (hoặc để cả hai là 'Không chia').");
    return;
  }

  if (state.mode === "profile") {
    targets = parseLines($("#profileTargets").value);
    options.max_posts = parseInt($("#profileMaxPosts").value || "20", 10);
    options.date_from = $("#profileDateFrom").value || null;
    options.date_to = $("#profileDateTo").value || null;
    options.include_avatar = $("#profileIncludeAvatar").checked;
    options.use_browser = $("#profileUseBrowser")?.checked ?? false;
  } else if (state.mode === "posts") {
    targets = parseLines($("#postTargets").value);
    options.use_browser = $("#postUseBrowser")?.checked ?? false;
  } else if (state.mode === "stories") {
    targets = parseLines($("#storyTargets").value);
    options.fetch_stories = $("#optFetchStories").checked;
    options.fetch_highlights = $("#optFetchHighlights").checked;
    options.fetch_reels = $("#optFetchReels").checked;
    options.max_reels = parseInt($("#storyMaxReels").value || "10", 10);
  } else if (state.mode === "hashtag") {
    targets = parseLines($("#hashtagTargets").value);
    options.max_posts = parseInt($("#hashtagMaxPosts").value || "20", 10);
    options.top_posts = $("#hashtagTopOnly").checked;
  } else if (state.mode === "tiktok_profile") {
    targets = parseLines($("#tiktokProfileTargets").value);
    options.max_posts = parseInt($("#tiktokMaxPosts").value || "20", 10);
    options.only_slideshows = $("#tiktokOnlySlideshows").checked;
    options.download_cover = $("#tiktokProfileCover").checked;
  } else if (state.mode === "tiktok_posts") {
    targets = parseLines($("#tiktokPostTargets").value);
    options.download_cover = $("#tiktokPostCover").checked;
  } else if (state.mode === "ig_search") {
    targets = parseLines($("#searchTargets").value);
    options.max_posts = parseInt($("#searchMaxPosts").value || "20", 10);
    options.browser_visible = $("#searchVisible").checked;
  } else if (state.mode === "threads_profile") {
    targets = parseLines($("#threadsProfileTargets").value);
    options.max_posts = parseInt($("#threadsMaxPosts").value || "20", 10);
    options.browser_visible = $("#threadsProfileVisible").checked;
  } else if (state.mode === "threads_posts") {
    targets = parseLines($("#threadsPostTargets").value);
    options.browser_visible = $("#threadsPostVisible").checked;
  }

  if (targets.length === 0) {
    alert("Vui lòng nhập ít nhất 1 mục tiêu (username, link bài viết hoặc hashtag).");
    return;
  }

  if (["posts", "tiktok_posts", "threads_posts"].includes(state.mode)) {
    const kept = await checkDuplicateLinks(targets);
    if (!kept) return;
    targets = kept;
  }

  const btnStart = $("#btnStartDownload");
  btnStart.disabled = true;
  try {
    const res = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: state.mode, targets, options }),
    });
    const job = await res.json();
    if (!res.ok) {
      alert(job.detail || "Không thể khởi chạy tác vụ.");
      btnStart.disabled = false;
      return;
    }
    state.activeJobId = job.id;
    renderJob(job);
    startPollingJob(job.id);
    fetchJobHistory();
  } catch (err) {
    alert("Lỗi kết nối server: " + err.message);
    btnStart.disabled = false;
  }
});

$("#btnCancelJob").addEventListener("click", async () => {
  if (!state.activeJobId) return;
  await fetch(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
  $("#btnCancelJob").disabled = true;
});

$("#btnUndoLibrary")?.addEventListener("click", async () => {
  if (!state.activeJobId) return;
  if (!confirm("Xóa các tệp lần tải này đã chia vào thư viện ảnh (cả ảnh gốc và ảnh nén)? Thư mục downloads/ không bị ảnh hưởng.")) return;
  const res = await fetch(`/api/jobs/${state.activeJobId}/undo-library`, { method: "POST" });
  const data = await res.json();
  if (!res.ok) {
    alert(data.detail || "Không thể hoàn tác.");
    return;
  }
  alert(`Đã xóa ${data.removed} tệp khỏi thư viện ảnh.`);
  const r = await fetch(`/api/jobs/${state.activeJobId}`);
  if (r.ok) renderJob(await r.json());
});

function startPollingJob(jobId) {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const res = await fetch(`/api/jobs/${jobId}`);
      if (!res.ok) return;
      const job = await res.json();
      renderJob(job);
      if (["completed", "cancelled", "failed"].includes(job.status)) {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        $("#btnStartDownload").disabled = false;
        $("#btnCancelJob").disabled = true;
        fetchJobHistory();
        fetchGallery();
        fetchChannels();
      }
    } catch (err) {
      console.error(err);
    }
  }, 1200);
}

const STATUS_LABELS = {
  queued: ["Đang chờ", "pill-running"],
  running: ["Đang tải...", "pill-running"],
  completed: ["Hoàn tất", "pill-completed"],
  cancelled: ["Đã dừng", "pill-cancelled"],
  failed: ["Lỗi", "pill-failed"],
};

function renderJob(job) {
  const [label, cls] = STATUS_LABELS[job.status] || ["Sẵn sàng", "pill-idle"];
  const pill = $("#jobStatusPill");
  pill.textContent = label;
  pill.className = `pill ${cls}`;

  const isRunning = job.status === "running" || job.status === "queued";
  $("#btnCancelJob").disabled = !isRunning;
  $("#btnStartDownload").disabled = isRunning;

  const undoBtn = $("#btnUndoLibrary");
  if (undoBtn) {
    undoBtn.hidden = isRunning || !job.library_count;
    undoBtn.textContent = `Hoàn tác chia thư viện (${job.library_count || 0} tệp)`;
  }

  $("#statProcessed").textContent = `${job.processed_items} / ${job.total_items || "?"}`;
  $("#statDownloaded").textContent = job.downloaded_count;
  $("#statSkipped").textContent = job.skipped_items;
  $("#statErrors").textContent = job.errors.length;

  let pct = 0;
  if (job.status === "completed") {
    pct = 100;
  } else if (job.total_items > 0) {
    pct = Math.min(100, Math.round((job.processed_items / job.total_items) * 100));
  }
  $("#progressBar").style.width = `${pct}%`;

  const logBox = $("#logBox");
  if (!job.logs || job.logs.length === 0) {
    logBox.innerHTML = `<div class="log-empty">Đang khởi tạo...</div>`;
  } else {
    logBox.innerHTML = job.logs
      .map(
        (l) =>
          `<div class="log-line log-${l.level}"><span class="log-time">[${l.time}]</span>${escapeHtml(l.message)}</div>`
      )
      .join("");
    logBox.scrollTop = logBox.scrollHeight;
  }
}

async function fetchJobHistory() {
  try {
    const res = await fetch("/api/jobs");
    const jobs = await res.json();
    const list = $("#jobHistoryList");
    if (!jobs.length) {
      list.innerHTML = `<div class="hint">Chưa có lịch sử chạy.</div>`;
      return;
    }
    list.innerHTML = jobs
      .slice(0, 8)
      .map((j) => {
        const [label, cls] = STATUS_LABELS[j.status] || ["?", "pill-idle"];
        const targetPreview = j.targets.slice(0, 2).join(", ");
        return `
          <div class="job-item" data-job-id="${j.id}">
            <span><b>[${j.mode}]</b> ${escapeHtml(targetPreview)} (${j.downloaded_count} tệp)</span>
            <span class="pill ${cls}">${label}</span>
          </div>
        `;
      })
      .join("");

    list.querySelectorAll(".job-item").forEach((el) => {
      el.addEventListener("click", async () => {
        const id = el.dataset.jobId;
        state.activeJobId = id;
        const r = await fetch(`/api/jobs/${id}`);
        if (r.ok) renderJob(await r.json());
      });
    });
  } catch (err) {
    console.error(err);
  }
}

// Gallery
async function fetchGallery() {
  try {
    const params = new URLSearchParams();
    if (state.selectedFolder) params.set("folder", state.selectedFolder);
    const res = await fetch(`/api/gallery?${params.toString()}`);
    const data = await res.json();

    $("#downloadsPathLabel").textContent = `Thư mục lưu: ${data.downloads_dir}`;

    const select = $("#galleryFolderSelect");
    const current = state.selectedFolder;
    select.innerHTML = `<option value="">Tất cả thư mục (${data.folders.length})</option>`;
    data.folders.forEach((f) => {
      const opt = document.createElement("option");
      opt.value = f.path;
      opt.textContent = `[${f.category}] ${f.name} (${f.count})`;
      if (f.path === current) opt.selected = true;
      select.appendChild(opt);
    });

    const grid = $("#galleryGrid");
    if (!data.items.length) {
      grid.innerHTML = `<div class="gallery-empty">Chưa có ảnh/video nào trong thư mục này.</div>`;
      return;
    }

    grid.innerHTML = data.items
      .map((item) => {
        const mediaEl =
          item.type === "video"
            ? `<video class="media-thumb" src="${encodeURI(item.url)}" muted preload="metadata"></video>`
            : `<img class="media-thumb" src="${encodeURI(item.url)}" loading="lazy" alt="${escapeHtml(item.name)}" />`;
        return `
          <div class="media-card">
            ${item.type === "video" ? `<span class="media-badge">VIDEO</span>` : ""}
            ${mediaEl}
            <div class="media-meta">
              <span class="media-name" title="${escapeHtml(item.path)}">${escapeHtml(item.name)}</span>
              <button class="media-del" data-path="${escapeHtml(item.path)}" title="Xóa tệp">&times;</button>
            </div>
          </div>
        `;
      })
      .join("");

    grid.querySelectorAll(".media-thumb").forEach((el, idx) => {
      el.addEventListener("click", () => openLightbox(data.items[idx]));
    });

    grid.querySelectorAll(".media-del").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const path = btn.dataset.path;
        if (!confirm(`Xóa tệp ${path}?`)) return;
        await fetch(`/api/gallery?subpath=${encodeURIComponent(path)}`, { method: "DELETE" });
        fetchGallery();
      });
    });
  } catch (err) {
    console.error(err);
  }
}

$("#galleryFolderSelect").addEventListener("change", (e) => {
  state.selectedFolder = e.target.value;
  fetchGallery();
});

$("#btnRefreshGallery").addEventListener("click", fetchGallery);

$("#btnDownloadZip").addEventListener("click", () => {
  const url = `/api/download-zip?subpath=${encodeURIComponent(state.selectedFolder)}`;
  window.location.href = url;
});

async function openFolder(payload, button) {
  const old = button.textContent;
  try {
    const res = await fetch("/api/open-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Không mở được thư mục.");
    button.textContent = "Đã mở (xem taskbar). Đã chép đường dẫn";
    button.title = data.path;
    try { await navigator.clipboard.writeText(data.path); } catch (_) { /* không chép được thì thôi */ }
    alert("Đã gửi lệnh mở thư mục:\n" + data.path + "\n\nNếu không thấy cửa sổ hiện ra, hãy nhìn thanh taskbar hoặc dán đường dẫn này (đã chép sẵn) vào thanh địa chỉ của File Explorer.");
  } catch (err) {
    button.textContent = "Lỗi: " + err.message;
  }
  setTimeout(() => (button.textContent = old), 3500);
}

$("#btnOpenFolder").addEventListener("click", (e) => openFolder({ subpath: state.selectedFolder }, e.currentTarget));
$("#btnOpenLibrary").addEventListener("click", (e) => openFolder({ library: true }, e.currentTarget));

// Lightbox
function openLightbox(item) {
  const container = $("#lightboxMedia");
  if (item.type === "video") {
    container.innerHTML = `<video src="${encodeURI(item.url)}" controls autoplay></video>`;
  } else {
    container.innerHTML = `<img src="${encodeURI(item.url)}" alt="${escapeHtml(item.name)}" />`;
  }
  $("#lightboxName").textContent = `${item.path} (${item.size_kb} KB)`;
  $("#lightboxDownloadLink").href = encodeURI(item.url);
  $("#lightboxModal").classList.remove("hidden");
}

function closeLightbox() {
  $("#lightboxModal").classList.add("hidden");
  $("#lightboxMedia").innerHTML = "";
}

$("#btnCloseLightbox").addEventListener("click", closeLightbox);
$("#lightboxModal .modal-backdrop").addEventListener("click", closeLightbox);

function escapeHtml(str) {
  return String(str)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

// Chủ đề thư viện (thêm / sửa / xóa) — danh sách chủ đề nạp từ /api/topics
let topicData = { topics: [], fallback: "khác" };
let editingTopic = null;

// Thông báo nổi (góc phải trên) cho thành công / thất bại, thấy được dù đang ở đâu trên trang
function showToast(message, isOk = true) {
  let box = document.getElementById("toastBox");
  if (!box) {
    box = document.createElement("div");
    box.id = "toastBox";
    box.className = "toast-box";
    document.body.appendChild(box);
  }
  const el = document.createElement("div");
  el.className = `toast ${isOk ? "toast-ok" : "toast-err"}`;
  el.innerHTML = `<span class="toast-icon">${isOk ? "✓" : "✕"}</span><span>${escapeHtml(message)}</span>`;
  box.appendChild(el);
  setTimeout(() => el.remove(), isOk ? 4000 : 7000);
}

// Lỗi JavaScript bất ngờ cũng hiện ra để dễ báo lại
window.addEventListener("error", (e) => showToast("Lỗi giao diện: " + (e.message || "không rõ"), false));
window.addEventListener("unhandledrejection", (e) =>
  showToast("Lỗi giao diện: " + ((e.reason && e.reason.message) || e.reason || "không rõ"), false)
);

function showTopicAlert(message, isOk) {
  const el = $("#topicAlert");
  el.textContent = message;
  el.className = `alert ${isOk ? "alert-ok" : "alert-err"}`;
  showToast(message, isOk);
}

function resetTopicForm() {
  editingTopic = null;
  $("#topicName").value = "";
  $("#topicSubmit").textContent = "Thêm chủ đề";
  $("#topicCancel").hidden = true;
  if (typeof renderTopicList === "function" && $("#topicList")) renderTopicList();
}

async function loadTopics() {
  try {
    const res = await fetch("/api/topics");
    topicData = await res.json();
  } catch (err) {
    console.error(err);
    return;
  }
  // Chủ đề giờ là nhãn của bộ sưu tập: đổ vào ô lọc và các ô tick khi tạo/sửa bộ sưu tập
  for (const sel of [$("#optColTopicFilter"), $("#colTopicFilter")]) {
    if (!sel) continue;
    const current = sel.value;
    sel.innerHTML =
      `<option value="">Tất cả chủ đề</option>` +
      topicData.topics.map((t) => `<option value="${escapeHtml(t.name)}">${escapeHtml(t.name)}</option>`).join("");
    if ([...sel.options].some((o) => o.value === current)) sel.value = current;
  }
  for (const box of [$("#newColTopics"), $("#colTopics")]) {
    if (!box) continue;
    const checked = new Set(getCheckedTopics(box));
    box.innerHTML =
      `<span class="topic-chips-label">Chủ đề:</span>` +
      topicData.topics
        .map(
          (t) =>
            `<label><input type="checkbox" value="${escapeHtml(t.name)}"${checked.has(t.name) ? " checked" : ""} />${escapeHtml(t.name)}</label>`
        )
        .join("");
  }
  renderTopicList();
}

function renderTopicList() {
  const q = ($("#topicSearch")?.value || "").trim().toLowerCase();
  const shown = topicData.topics.filter((t) => !q || t.name.toLowerCase().includes(q));
  $("#topicCount").textContent = topicData.topics.length;
  if (!shown.length) {
    $("#topicList").innerHTML = `<div class="topic-empty">${q ? "Không có chủ đề nào khớp." : "Chưa có chủ đề nào."}</div>`;
    return;
  }
  $("#topicList").innerHTML = shown
    .map((t) => {
      const locked = t.name === topicData.fallback;
      const editing = t.name === editingTopic;
      return `
        <div class="topic-row${editing ? " is-editing" : ""}">
          <span class="topic-name">📁 ${escapeHtml(t.name)}${locked ? ' <span class="channel-badge">mặc định</span>' : ""}</span>
          <span class="topic-actions">
            ${
              locked
                ? ""
                : `<button type="button" class="btn btn-secondary btn-sm" data-topic-edit="${escapeHtml(t.name)}">Sửa</button>
                   <button type="button" class="btn btn-danger-ghost btn-sm" data-topic-remove="${escapeHtml(t.name)}">Xóa</button>`
            }
          </span>
        </div>`;
    })
    .join("");
}

$("#topicSearch").addEventListener("input", renderTopicList);

$("#topicForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("#topicName").value.trim();
  if (!name) {
    showTopicAlert("Hãy nhập tên chủ đề.", false);
    return;
  }
  const url = editingTopic ? `/api/topics/${encodeURIComponent(editingTopic)}` : "/api/topics";
  try {
    const res = await fetch(url, {
      method: editingTopic ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const data = await res.json();
    if (!res.ok) {
      const detail = Array.isArray(data.detail) ? "Tên chủ đề không hợp lệ." : data.detail;
      showTopicAlert(detail || "Không lưu được chủ đề.", false);
      return;
    }
    showTopicAlert(editingTopic ? `Đã lưu chủ đề "${data.name}".` : `Đã thêm chủ đề "${data.name}".`, true);
    resetTopicForm();
    await loadTopics();
    await loadCollections();
    fetchChannels();
  } catch (err) {
    showTopicAlert("Không thể kết nối server: " + err.message, false);
  }
});

$("#topicCancel").addEventListener("click", () => {
  resetTopicForm();
  $("#topicAlert").className = "alert hidden";
});

$("#topicList").addEventListener("click", async (e) => {
  const editBtn = e.target.closest("[data-topic-edit]");
  const removeBtn = e.target.closest("[data-topic-remove]");
  if (editBtn) {
    const topic = topicData.topics.find((t) => t.name === editBtn.dataset.topicEdit);
    if (!topic) return;
    editingTopic = topic.name;
    $("#topicName").value = topic.name;
    $("#topicSubmit").textContent = "Lưu thay đổi";
    $("#topicCancel").hidden = false;
    $("#topicName").focus();
    renderTopicList();
  } else if (removeBtn) {
    const name = removeBtn.dataset.topicRemove;
    if (!confirm(`Xóa chủ đề "${name}" khỏi danh sách chọn?\nThư mục và ảnh đã có trong thư viện ảnh vẫn được giữ nguyên.`)) return;
    const res = await fetch(`/api/topics/${encodeURIComponent(name)}`, { method: "DELETE" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showTopicAlert(data.detail || "Không xóa được chủ đề.", false);
      return;
    }
    if (editingTopic === name) resetTopicForm();
    showTopicAlert(`Đã xóa chủ đề "${name}" khỏi danh sách.`, true);
    await loadTopics();
    loadCollections();
  }
});

// Kênh theo dõi
$("#chGender").innerHTML = $("#optLibGender").innerHTML;

function showChannelAlert(message, isOk) {
  const el = $("#channelAlert");
  el.textContent = message;
  el.className = `alert ${isOk ? "alert-ok" : "alert-err"}`;
}

async function fetchChannels() {
  try {
    const res = await fetch("/api/channels");
    const channels = await res.json();
    const list = $("#channelList");
    if (!channels.length) {
      list.innerHTML = `<div class="gallery-empty">Chưa có kênh nào được theo dõi.</div>`;
      return;
    }
    list.innerHTML = channels
      .map((c) => {
        const col = c.collection ? colData.find((x) => x.id === c.collection) : null;
        const label = c.gender && c.collection
          ? `${c.gender} / ${col ? col.label : c.collection + " (đã xóa)"} / _chưa xếp`
          : c.gender && c.topic
          ? `${c.gender} / ${c.topic} (kiểu cũ)`
          : "không chia thư viện";
        const scanned = c.last_scan_at ? `quét lần cuối ${c.last_scan_at}` : "chưa quét";
        const limit = c.max_posts > 0 ? `${c.max_posts} bài/lần` : "tất cả bài";
        let badge = `<span class="channel-badge">Chưa chấm điểm</span>`;
        if (c.score_status === "running") {
          badge = `<span class="channel-badge">Đang chấm điểm...</span>`;
        } else if (c.score_status === "error") {
          badge = `<span class="channel-badge channel-badge-bad" title="${escapeHtml(c.score_error || "")}">Chấm điểm lỗi</span>`;
        } else if (c.score_status === "done") {
          const pct = Math.round((c.score_ratio || 0) * 100);
          badge = c.score_ok
            ? `<span class="channel-badge channel-badge-ok">Ảnh ${pct}% (${c.score_photos}/${c.score_checked})</span>`
            : `<span class="channel-badge channel-badge-bad" title="Kênh chủ yếu đăng video, nên bỏ">Ảnh ${pct}% (${c.score_photos}/${c.score_checked}) · nên bỏ</span>`;
        }
        return `
          <div class="channel-item">
            <div>
              <div class="channel-name">@${escapeHtml(c.username)} ${badge}</div>
              <div class="channel-meta">${escapeHtml(label)} · ${limit} · ${scanned}</div>
            </div>
            <div class="channel-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-score="${escapeHtml(c.username)}"${c.score_status === "running" ? " disabled" : ""}>Chấm điểm</button>
              <button type="button" class="btn btn-secondary btn-sm" data-scan="${escapeHtml(c.username)}">Quét</button>
              <button type="button" class="btn btn-danger-ghost btn-sm" data-remove="${escapeHtml(c.username)}">Xóa</button>
            </div>
          </div>`;
      })
      .join("");
  } catch (err) {
    console.error(err);
  }
}

$("#channelForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {
    username: $("#chUsername").value.trim(),
    gender: $("#chGender").value,
    collection: $("#chCollection").value,
    max_posts: parseInt($("#chMaxPosts").value || "20", 10),
  };
  if (!body.username) {
    showChannelAlert("Hãy nhập tên kênh hoặc link kênh TikTok.", false);
    return;
  }
  if (!!body.gender !== !!body.collection) {
    showChannelAlert("Hãy chọn đủ cả giới tính và bộ sưu tập (hoặc để cả hai là 'Không chia').", false);
    return;
  }
  try {
    const res = await fetch("/api/channels", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      showChannelAlert(data.detail || "Không thêm được kênh.", false);
      return;
    }
    showChannelAlert(`Đã thêm @${data.username}, đang chấm điểm tỉ lệ bài ảnh...`, true);
    $("#chUsername").value = "";
    fetchChannels();
    startChannelScorePolling();
  } catch (err) {
    showChannelAlert("Không thể kết nối server: " + err.message, false);
  }
});

$("#channelList").addEventListener("click", async (e) => {
  const scanBtn = e.target.closest("[data-scan]");
  const removeBtn = e.target.closest("[data-remove]");
  const scoreBtn = e.target.closest("[data-score]");
  if (scoreBtn) {
    const res = await fetch(`/api/channels/${encodeURIComponent(scoreBtn.dataset.score)}/score`, { method: "POST" });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      showChannelAlert(data.detail || "Không chấm điểm được kênh.", false);
    } else {
      showChannelAlert("Đang chấm điểm kênh (khoảng 30–60 giây)...", true);
    }
    fetchChannels();
    startChannelScorePolling();
  } else if (scanBtn) {
    const name = scanBtn.dataset.scan;
    scanBtn.disabled = true;
    try {
      const res = await fetch(`/api/channels/${encodeURIComponent(name)}/scan`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        showChannelAlert(data.detail || "Không quét được kênh.", false);
        return;
      }
      showChannelAlert(`Đang quét @${name}, xem tiến độ ở khung "Tiến độ & Nhật ký".`, true);
      state.activeJobId = data.id;
      renderJob(data);
      startPollingJob(data.id);
      fetchJobHistory();
      fetchChannels();
      $(".status-panel").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      showChannelAlert("Lỗi kết nối server: " + err.message, false);
    } finally {
      scanBtn.disabled = false;
    }
  } else if (removeBtn) {
    const name = removeBtn.dataset.remove;
    if (!confirm(`Bỏ theo dõi @${name}? Ảnh đã tải không bị xóa.`)) return;
    await fetch(`/api/channels/${encodeURIComponent(name)}`, { method: "DELETE" });
    fetchChannels();
  }
});

let channelScoreTimer = null;
function startChannelScorePolling() {
  if (channelScoreTimer) return;
  channelScoreTimer = setInterval(async () => {
    await fetchChannels();
    if (!$("#channelList").textContent.includes("Đang chấm điểm")) {
      clearInterval(channelScoreTimer);
      channelScoreTimer = null;
    }
  }, 3000);
}

// Init
loadTopics().then(loadCollections).then(fetchChannels).then(() => {
  if ($("#channelList").textContent.includes("Đang chấm điểm")) startChannelScorePolling();
});
fetchSession();
fetchJobHistory();
fetchGallery();


// Thư mục gốc của thư viện ảnh (chọn bằng hộp thoại Windows hoặc gõ đường dẫn)
async function loadLibraryRoot() {
  try {
    const info = await (await fetch("/api/library-root")).json();
    $("#libRootPath").value = info.path;
    $("#libRootMsg").textContent = info.is_default ? "Đang dùng thư mục mặc định." : "Đang dùng thư mục bạn đã chọn.";
  } catch (err) {
    console.error(err);
  }
}

async function saveLibraryRoot(path) {
  const res = await fetch("/api/library-root", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  const data = await res.json();
  if (!res.ok) {
    $("#libRootMsg").textContent = data.detail || "Không đặt được thư mục.";
    showToast(data.detail || "Không đặt được thư mục.", false);
    return;
  }
  $("#libRootPath").value = data.path;
  $("#libRootMsg").textContent = (data.is_default ? "Đã về thư mục mặc định: " : "Đã lưu. Ảnh sẽ chia vào: ") + data.path;
  showToast((data.is_default ? "Đã về thư mục mặc định: " : "Đã lưu thư mục thư viện: ") + data.path, true);
}

// Trình chọn thư mục ngay trong trang (không dùng hộp thoại Windows)
const folderPicker = { path: "", parent: null };

async function loadFolder(path) {
  $("#folderMsg").textContent = "Đang đọc...";
  try {
    const res = await fetch(`/api/browse-dirs?path=${encodeURIComponent(path)}`);
    const data = await res.json();
    if (!res.ok) {
      $("#folderMsg").textContent = data.detail || "Không mở được thư mục này.";
      return;
    }
    folderPicker.path = data.path;
    folderPicker.parent = data.parent;
    $("#folderCurrent").textContent = data.path || "Chọn một ổ đĩa";
    $("#folderUp").disabled = data.parent === null;
    $("#folderPick").disabled = !data.path;
    $("#folderMsg").textContent = data.entries.length ? "" : "Thư mục này không có thư mục con.";
    $("#folderList").innerHTML = data.entries
      .map(
        (e) =>
          `<button type="button" class="folder-item" data-path="${escapeHtml(e.path)}">📁 ${escapeHtml(e.name)}</button>`
      )
      .join("");
  } catch (err) {
    $("#folderMsg").textContent = "Lỗi kết nối server: " + err.message;
  }
}

function closeFolderPicker() {
  $("#folderModal").classList.add("hidden");
}

$("#libRootBrowse").addEventListener("click", () => {
  $("#folderModal").classList.remove("hidden");
  const start = $("#libRootPath").value.trim();
  loadFolder(start).then(() => {
    // Đường dẫn gõ tay chưa tồn tại → quay về danh sách ổ đĩa
    if (!folderPicker.path) loadFolder("");
  });
});
$("#folderList").addEventListener("click", (e) => {
  const btn = e.target.closest(".folder-item");
  if (btn) loadFolder(btn.dataset.path);
});
$("#folderUp").addEventListener("click", () => loadFolder(folderPicker.parent ?? ""));
$("#folderDrives").addEventListener("click", () => loadFolder(""));
$("#folderClose").addEventListener("click", closeFolderPicker);
$("#folderCancel").addEventListener("click", closeFolderPicker);
$("#folderBackdrop").addEventListener("click", closeFolderPicker);
$("#folderPick").addEventListener("click", async () => {
  if (!folderPicker.path) return;
  await saveLibraryRoot(folderPicker.path);
  closeFolderPicker();
});
$("#libRootSave").addEventListener("click", () => saveLibraryRoot($("#libRootPath").value.trim()));
$("#libRootReset").addEventListener("click", () => saveLibraryRoot(""));
loadLibraryRoot();


// ===================== Bộ sưu tập & concept =====================
let colData = [];
let editingCol = null; // id BST đang sửa ở khung "Bộ sưu tập"
let conceptEdit = null; // { cid, kid|null } khi đang thêm/sửa concept ở khung "Bộ sưu tập"
const NEW_VALUE = "__new__";

function getCheckedTopics(box) {
  return [...box.querySelectorAll("input:checked")].map((i) => i.value);
}
function setCheckedTopics(box, topics) {
  const set = new Set(topics || []);
  box.querySelectorAll("input").forEach((i) => (i.checked = set.has(i.value)));
}

async function apiJson(url, method, body) {
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? "Dữ liệu không hợp lệ (tên quá dài hoặc trống)." : data.detail;
    throw new Error(detail || "Thao tác không thành công.");
  }
  return data;
}

function libCollectionValue() {
  const v = $("#optLibCollection").value;
  return v === NEW_VALUE ? "" : v;
}
function libConceptValue() {
  const v = $("#optLibConcept").value;
  return v === NEW_VALUE ? "" : v;
}

async function loadCollections() {
  try {
    colData = (await apiJson("/api/collections", "GET")).collections;
  } catch (err) {
    console.error(err);
    return;
  }
  renderCollectionSelects();
  renderColList();
}

function collectionOptionsHtml(filterTopic, withNew) {
  const shown = colData.filter((c) => !filterTopic || c.topics.includes(filterTopic));
  let html = `<option value="">— Không chia —</option>`;
  html += shown
    .map((c) => {
      const tags = c.topics.length ? ` [${c.topics.join(", ")}]` : "";
      return `<option value="${escapeHtml(c.id)}">${escapeHtml(c.label + tags)}</option>`;
    })
    .join("");
  if (withNew) html += `<option value="${NEW_VALUE}">＋ Bộ sưu tập mới…</option>`;
  return html;
}

function renderCollectionSelects() {
  const sel = $("#optLibCollection");
  const current = sel.value;
  sel.innerHTML = collectionOptionsHtml($("#optColTopicFilter").value, true);
  if ([...sel.options].some((o) => o.value === current) && current !== NEW_VALUE) sel.value = current;
  const ch = $("#chCollection");
  const chCurrent = ch.value;
  ch.innerHTML = collectionOptionsHtml("", false);
  if ([...ch.options].some((o) => o.value === chCurrent)) ch.value = chCurrent;
  renderConceptSelect();
}

function renderConceptSelect(selectId) {
  const sel = $("#optLibConcept");
  const col = colData.find((c) => c.id === libCollectionValue());
  if (!col) {
    sel.innerHTML = `<option value="">— Chọn bộ sưu tập trước —</option>`;
    sel.disabled = true;
  } else {
    const current = selectId ?? sel.value;
    sel.disabled = false;
    sel.innerHTML =
      `<option value="">Chưa xếp concept (thư mục _chưa xếp)</option>` +
      col.concepts.map((k) => `<option value="${escapeHtml(k.id)}">${escapeHtml(k.label)}</option>`).join("") +
      `<option value="${NEW_VALUE}">＋ Concept mới…</option>`;
    if ([...sel.options].some((o) => o.value === current) && current !== NEW_VALUE) sel.value = current;
  }
  updateLibTargetHint();
}

function updateLibTargetHint() {
  const gender = $("#optLibGender").value;
  const col = colData.find((c) => c.id === libCollectionValue());
  const hint = $("#libTargetHint");
  if (!gender || !col) {
    hint.innerHTML = "Chọn giới tính và bộ sưu tập: ảnh tải xong sẽ copy vào <b>ảnh gốc</b>, bản nén vào <b>ảnh nén</b>.";
    return;
  }
  const k = col.concepts.find((x) => x.id === libConceptValue());
  const path = `${gender}/${col.folder}/${k ? k.folder : "_chưa xếp"}`;
  hint.innerHTML = `Ảnh sẽ vào: <code>ảnh gốc/${escapeHtml(path)}</code> (bản nén vào <code>ảnh nén/…</code> cùng chỗ).`;
}

$("#optLibGender").addEventListener("change", updateLibTargetHint);
$("#optColTopicFilter").addEventListener("change", renderCollectionSelects);

$("#optLibCollection").addEventListener("change", () => {
  const isNew = $("#optLibCollection").value === NEW_VALUE;
  $("#newColRow").hidden = !isNew;
  $("#newConceptRow").hidden = true;
  if (isNew) {
    $("#newColName").value = "";
    setCheckedTopics($("#newColTopics"), $("#optColTopicFilter").value ? [$("#optColTopicFilter").value] : []);
    $("#newColName").focus();
  }
  renderConceptSelect("");
});

$("#optLibConcept").addEventListener("change", () => {
  const isNew = $("#optLibConcept").value === NEW_VALUE;
  $("#newConceptRow").hidden = !isNew;
  if (isNew) {
    const col = colData.find((c) => c.id === libCollectionValue());
    $("#newConceptCol").textContent = col ? col.label : "";
    $("#newConceptOutfit").value = "";
    $("#newConceptPlace").value = "";
    $("#newConceptOutfit").focus();
  }
  updateLibTargetHint();
});

$("#newColCancel").addEventListener("click", () => {
  $("#newColRow").hidden = true;
  $("#optLibCollection").value = "";
  renderConceptSelect("");
});

$("#newColCreate").addEventListener("click", async () => {
  try {
    const col = await apiJson("/api/collections", "POST", {
      name: $("#newColName").value.trim(),
      topics: getCheckedTopics($("#newColTopics")),
    });
    showToast(`Đã tạo bộ sưu tập ${col.label}.`, true);
    $("#newColRow").hidden = true;
    $("#optColTopicFilter").value = "";
    await loadCollections();
    $("#optLibCollection").value = col.id;
    renderConceptSelect("");
  } catch (err) {
    showToast(err.message, false);
  }
});

$("#newConceptCancel").addEventListener("click", () => {
  $("#newConceptRow").hidden = true;
  $("#optLibConcept").value = "";
  updateLibTargetHint();
});

$("#newConceptCreate").addEventListener("click", async () => {
  const cid = libCollectionValue();
  try {
    const k = await apiJson(`/api/collections/${encodeURIComponent(cid)}/concepts`, "POST", {
      outfit: $("#newConceptOutfit").value.trim(),
      place: $("#newConceptPlace").value.trim(),
    });
    showToast(`Đã tạo concept ${k.label}.`, true);
    $("#newConceptRow").hidden = true;
    await loadCollections();
    $("#optLibCollection").value = cid;
    renderConceptSelect(k.id);
  } catch (err) {
    showToast(err.message, false);
  }
});

// ----- Khung quản lý "Bộ sưu tập" -----
function renderColList() {
  $("#colCount").textContent = colData.length;
  const q = ($("#colSearch").value || "").trim().toLowerCase();
  const topic = $("#colTopicFilter").value;
  const shown = colData.filter((c) => {
    if (topic && !c.topics.includes(topic)) return false;
    if (!q) return true;
    return (
      c.label.toLowerCase().includes(q) || c.concepts.some((k) => k.label.toLowerCase().includes(q))
    );
  });
  if (!shown.length) {
    $("#colList").innerHTML = `<div class="topic-empty">${
      colData.length ? "Không có bộ sưu tập nào khớp." : "Chưa có bộ sưu tập nào. Nhập tên ở trên để tạo."
    }</div>`;
    return;
  }
  $("#colList").innerHTML = shown
    .map((c) => {
      const concepts = c.concepts.length
        ? c.concepts
            .map(
              (k) => `
          <div class="concept-row">
            <span>${escapeHtml(k.label)} <code>${escapeHtml(k.folder)}</code></span>
            <span class="topic-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-concept-edit="${escapeHtml(c.id)}|${escapeHtml(k.id)}">Sửa</button>
              <button type="button" class="btn btn-danger-ghost btn-sm" data-concept-remove="${escapeHtml(c.id)}|${escapeHtml(k.id)}">Xóa</button>
            </span>
          </div>`
            )
            .join("")
        : `<div class="col-meta">Chưa có concept nào.</div>`;
      return `
        <div class="col-item${editingCol === c.id ? " is-editing" : ""}">
          <div class="col-head">
            <div>
              <div class="col-title">📁 ${escapeHtml(c.label)}</div>
              <div class="col-meta">Chủ đề: ${c.topics.length ? escapeHtml(c.topics.join(", ")) : "chưa gắn"} · <code>${escapeHtml(c.folder)}</code></div>
            </div>
            <span class="topic-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-concept-add="${escapeHtml(c.id)}">＋ Concept</button>
              <button type="button" class="btn btn-secondary btn-sm" data-col-edit="${escapeHtml(c.id)}">Sửa</button>
              <button type="button" class="btn btn-danger-ghost btn-sm" data-col-remove="${escapeHtml(c.id)}">Xóa</button>
            </span>
          </div>
          <div class="col-concepts">${concepts}</div>
        </div>`;
    })
    .join("");
}

$("#colSearch").addEventListener("input", renderColList);
$("#colTopicFilter").addEventListener("change", renderColList);

function resetColForm() {
  editingCol = null;
  $("#colName").value = "";
  setCheckedTopics($("#colTopics"), []);
  $("#colSubmit").textContent = "Thêm bộ sưu tập";
  $("#colCancel").hidden = true;
  renderColList();
}

function closeConceptForm() {
  conceptEdit = null;
  $("#conceptForm").hidden = true;
}

$("#colForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = { name: $("#colName").value.trim(), topics: getCheckedTopics($("#colTopics")) };
  try {
    const col = editingCol
      ? await apiJson(`/api/collections/${encodeURIComponent(editingCol)}`, "PUT", body)
      : await apiJson("/api/collections", "POST", body);
    showToast(editingCol ? `Đã lưu ${col.label}.` : `Đã tạo bộ sưu tập ${col.label}.`, true);
    resetColForm();
    await loadCollections();
    fetchChannels();
  } catch (err) {
    showToast(err.message, false);
  }
});

$("#colCancel").addEventListener("click", resetColForm);
$("#conceptCancel").addEventListener("click", closeConceptForm);

$("#conceptForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!conceptEdit) return;
  const { cid, kid } = conceptEdit;
  const body = { outfit: $("#conceptOutfit").value.trim(), place: $("#conceptPlace").value.trim() };
  try {
    const url = `/api/collections/${encodeURIComponent(cid)}/concepts` + (kid ? `/${encodeURIComponent(kid)}` : "");
    const k = await apiJson(url, kid ? "PUT" : "POST", body);
    showToast(kid ? `Đã lưu concept ${k.label}.` : `Đã tạo concept ${k.label}.`, true);
    closeConceptForm();
    await loadCollections();
  } catch (err) {
    showToast(err.message, false);
  }
});

$("#colList").addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  const d = btn.dataset;
  if (d.colEdit) {
    const c = colData.find((x) => x.id === d.colEdit);
    if (!c) return;
    editingCol = c.id;
    $("#colName").value = c.name;
    setCheckedTopics($("#colTopics"), c.topics);
    $("#colSubmit").textContent = `Lưu ${c.id}`;
    $("#colCancel").hidden = false;
    $("#colName").focus();
    renderColList();
  } else if (d.colRemove) {
    const c = colData.find((x) => x.id === d.colRemove);
    if (!c || !confirm(`Xóa ${c.label} khỏi danh sách?\nThư mục và ảnh đã có trong thư viện ảnh vẫn được giữ nguyên.`)) return;
    try {
      await apiJson(`/api/collections/${encodeURIComponent(c.id)}`, "DELETE");
      showToast(`Đã xóa ${c.label} khỏi danh sách.`, true);
      if (editingCol === c.id) resetColForm();
      await loadCollections();
    } catch (err) {
      showToast(err.message, false);
    }
  } else if (d.conceptAdd || d.conceptEdit) {
    const [cid, kid] = (d.conceptAdd || d.conceptEdit).split("|");
    const c = colData.find((x) => x.id === cid);
    const k = kid ? c?.concepts.find((x) => x.id === kid) : null;
    if (!c) return;
    conceptEdit = { cid, kid: k ? k.id : null };
    $("#conceptFormTitle").textContent = k ? `Sửa ${k.id} trong ${c.id}:` : `Concept mới trong ${c.id}:`;
    $("#conceptOutfit").value = k ? k.outfit : "";
    $("#conceptPlace").value = k ? k.place || "" : "";
    $("#conceptForm").hidden = false;
    $("#conceptOutfit").focus();
    $("#conceptForm").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } else if (d.conceptRemove) {
    const [cid, kid] = d.conceptRemove.split("|");
    if (!confirm(`Xóa concept ${kid} của ${cid} khỏi danh sách?\nThư mục và ảnh giữ nguyên. Số ${kid} sẽ không được dùng lại.`)) return;
    try {
      await apiJson(`/api/collections/${encodeURIComponent(cid)}/concepts/${encodeURIComponent(kid)}`, "DELETE");
      showToast(`Đã xóa concept ${kid}.`, true);
      await loadCollections();
    } catch (err) {
      showToast(err.message, false);
    }
  }
});

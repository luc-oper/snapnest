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
    library_topic: $("#optLibTopic")?.value || "",
  };

  if (!!options.library_gender !== !!options.library_topic) {
    alert("Hãy chọn đủ cả giới tính và chủ đề (hoặc để cả hai là 'Không chia').");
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
  }

  if (targets.length === 0) {
    alert("Vui lòng nhập ít nhất 1 mục tiêu (username, link bài viết hoặc hashtag).");
    return;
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

$("#btnOpenFolder").addEventListener("click", async () => {
  await fetch("/api/open-folder", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ subpath: state.selectedFolder }),
  });
});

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

// Kênh theo dõi
$("#chGender").innerHTML = $("#optLibGender").innerHTML;
$("#chTopic").innerHTML = $("#optLibTopic").innerHTML;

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
        const label = c.gender && c.topic ? `${c.gender} / ${c.topic}` : "không chia thư viện";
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
    topic: $("#chTopic").value,
    max_posts: parseInt($("#chMaxPosts").value || "20", 10),
  };
  if (!body.username) {
    showChannelAlert("Hãy nhập tên kênh hoặc link kênh TikTok.", false);
    return;
  }
  if (!!body.gender !== !!body.topic) {
    showChannelAlert("Hãy chọn đủ cả giới tính và chủ đề (hoặc để cả hai là 'Không chia').", false);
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
fetchChannels().then(() => {
  if ($("#channelList").textContent.includes("Đang chấm điểm")) startChannelScorePolling();
});
fetchSession();
fetchJobHistory();
fetchGallery();

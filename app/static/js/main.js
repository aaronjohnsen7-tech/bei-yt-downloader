/**
 * Main frontend application controller: state management, form bindings,
 * SSE real-time queue rendering, and persisted settings synchronization.
 */

import { api, connectEventStream } from "./api.js";
import {
  copyToClipboard,
  createEl,
  createFolderBrowserController,
  createStatusSvg,
  formatBytes,
  formatDuration,
  formatSpeed,
  renderHealthStatus,
  renderMediaPreview,
  showToast,
} from "./ui.js";

const ACTIVE_STATUSES = new Set(["queued", "fetching", "downloading", "converting"]);
const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled"]);

const state = {
  health: null,
  settings: null,
  mode: "audio_mp3",
  filter: "all",
  jobs: new Map(), // id -> JobRecord
  jobOrder: [],    // newest first
  expandedErrorJobs: new Set(),
};

// DOM References
const urlInput = document.getElementById("url-input");
const urlCountBadge = document.getElementById("url-count-badge");
const formErrorMsg = document.getElementById("form-error-msg");
const downloadForm = document.getElementById("download-form");
const inspectBtn = document.getElementById("inspect-btn");
const enqueueBtn = document.getElementById("enqueue-btn");
const enqueueBtnLabel = document.getElementById("enqueue-btn-label");
const pasteUrlBtn = document.getElementById("paste-url-btn");
const clearUrlBtn = document.getElementById("clear-url-btn");
const closePreviewBtn = document.getElementById("close-preview-btn");
const previewContainer = document.getElementById("preview-container");

const modeAudioBtn = document.getElementById("mode-audio-btn");
const modeVideoBtn = document.getElementById("mode-video-btn");
const audioOptionsPanel = document.getElementById("audio-options-panel");
const videoOptionsPanel = document.getElementById("video-options-panel");

const audioBitrateSelect = document.getElementById("audio-bitrate-select");
const embedMetadataCheckbox = document.getElementById("embed-metadata-checkbox");
const embedThumbnailCheckbox = document.getElementById("embed-thumbnail-checkbox");
const videoQualitySelect = document.getElementById("video-quality-select");
const videoContainerSelect = document.getElementById("video-container-select");
const concurrencySelect = document.getElementById("concurrency-select");
const expandPlaylistsCheckbox = document.getElementById("expand-playlists-checkbox");
const outputDirInput = document.getElementById("output-dir-input");
const outputDirStatus = document.getElementById("output-dir-status");
const saveDirBtn = document.getElementById("save-dir-btn");
const browseDirBtn = document.getElementById("browse-dir-btn");
const cookiesSourceSelect = document.getElementById("cookies-source-select");
const importCookiesBtn = document.getElementById("import-cookies-btn");
const clearCookiesBtn = document.getElementById("clear-cookies-btn");
const cookiesFileInput = document.getElementById("cookies-file-input");
const cookiesStatusText = document.getElementById("cookies-status-text");

const jobsList = document.getElementById("jobs-list");
const queueEmptyState = document.getElementById("queue-empty-state");
const queueSummaryText = document.getElementById("queue-summary-text");
const clearFinishedBtn = document.getElementById("clear-finished-btn");

const sseIndicator = document.getElementById("sse-indicator");
const envStatusBtn = document.getElementById("env-status-btn");
const envDetailsPopover = document.getElementById("env-details-popover");
const themeToggleBtn = document.getElementById("theme-toggle-btn");
const themeIconSun = document.getElementById("theme-icon-sun");
const themeIconMoon = document.getElementById("theme-icon-moon");

function parseUrlsFromInput() {
  return urlInput.value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
}

function setFormError(message) {
  if (message) {
    formErrorMsg.textContent = message;
    formErrorMsg.classList.remove("hidden");
  } else {
    formErrorMsg.textContent = "";
    formErrorMsg.classList.add("hidden");
  }
}

function updateUrlCounter() {
  const count = parseUrlsFromInput().length;
  urlCountBadge.textContent = count === 1 ? "1 URL" : `${count} URLs`;
  urlCountBadge.className = count > 0 ? "badge badge--accent" : "badge badge--neutral";
}

function setMode(mode, persist = false) {
  state.mode = mode;
  const isAudio = mode === "audio_mp3";

  modeAudioBtn.classList.toggle("is-active", isAudio);
  modeAudioBtn.setAttribute("aria-checked", String(isAudio));
  modeVideoBtn.classList.toggle("is-active", !isAudio);
  modeVideoBtn.setAttribute("aria-checked", String(!isAudio));

  audioOptionsPanel.classList.toggle("hidden", !isAudio);
  videoOptionsPanel.classList.toggle("hidden", isAudio);

  enqueueBtnLabel.textContent = isAudio ? "Download MP3" : "Download Video";
  syncModeAvailability();

  if (persist) {
    persistSettingsPatch({ default_mode: mode });
  }
}

function syncCookiesUi(settings) {
  const source = (settings && settings.cookies_source) || "none";
  cookiesSourceSelect.value = source;
  clearCookiesBtn.classList.toggle("hidden", source === "none");

  if (source === "file") {
    cookiesStatusText.textContent = "Active: cookies.txt imported and saved locally.";
  } else if (source !== "none") {
    const label = source.charAt(0).toUpperCase() + source.slice(1);
    cookiesStatusText.textContent = `Active: using cookies from ${label} browser.`;
  } else {
    cookiesStatusText.textContent =
      "Only needed if YouTube requests sign-in verification. On Windows, use Firefox or import a cookies.txt file.";
  }
}

function syncModeAvailability() {
  const ffmpegMissing = Boolean(state.health && !state.health.ffmpeg_available);
  const ytdlpMissing = Boolean(state.health && !state.health.ytdlp_available);
  const blocked = ytdlpMissing || (state.mode === "audio_mp3" && ffmpegMissing);

  enqueueBtn.disabled = blocked;
  if (ytdlpMissing) {
    enqueueBtn.title = "yt-dlp is required before downloading";
  } else if (state.mode === "audio_mp3" && ffmpegMissing) {
    enqueueBtn.title = "Install FFmpeg to enable MP3 audio extraction, or switch to Video mode";
  } else {
    enqueueBtn.title = "";
  }
}

async function persistSettingsPatch(patch, notifyMessage = null) {
  try {
    const updated = await api.updateSettings(patch);
    state.settings = updated;
    if (notifyMessage) {
      showToast(notifyMessage, "success");
    }
    return updated;
  } catch (err) {
    showToast(err.message || "Failed to save setting.", "error");
    return null;
  }
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("bei_yt_downloader_theme", theme);
  const isDark = theme === "dark";
  themeIconSun.classList.toggle("hidden", !isDark);
  themeIconMoon.classList.toggle("hidden", isDark);
}

function initTheme() {
  const saved = localStorage.getItem("bei_yt_downloader_theme");
  applyTheme(saved === "light" ? "light" : "dark");
}

function updateSseIndicator(status) {
  sseIndicator.classList.remove("status-chip--neutral", "status-chip--ok", "status-chip--warn");
  const textEl = sseIndicator.querySelector(".status-chip-text");
  if (status === "connected") {
    sseIndicator.classList.add("status-chip--ok");
    textEl.textContent = "Live";
  } else if (status === "reconnecting") {
    sseIndicator.classList.add("status-chip--warn");
    textEl.textContent = "Reconnecting...";
  } else {
    sseIndicator.classList.add("status-chip--neutral");
    textEl.textContent = "Connecting...";
  }
}

// --- Queue Rendering ---

function statusBadgeMeta(status) {
  switch (status) {
    case "queued":
      return { label: "Queued", cls: "badge--neutral" };
    case "fetching":
      return { label: "Fetching", cls: "badge--info" };
    case "downloading":
      return { label: "Downloading", cls: "badge--accent" };
    case "converting":
      return { label: "Converting", cls: "badge--warning" };
    case "completed":
      return { label: "Completed", cls: "badge--success" };
    case "failed":
      return { label: "Failed", cls: "badge--danger" };
    case "cancelled":
      return { label: "Cancelled", cls: "badge--neutral" };
    default:
      return { label: status, cls: "badge--neutral" };
  }
}

function buildJobCard(job) {
  const li = createEl("li", "job-card");
  li.dataset.jobId = job.id;

  // Top row: Thumbnail + Title + Status Pill
  const top = createEl("div", "job-top");

  const thumbBox = createEl("div", "job-thumb-box");
  if (job.thumbnail_url) {
    const img = document.createElement("img");
    img.src = job.thumbnail_url;
    img.alt = "";
    img.loading = "lazy";
    thumbBox.appendChild(img);
  } else {
    thumbBox.textContent = job.mode === "audio_mp3" ? "MP3" : "VID";
  }

  const main = createEl("div", "job-main");
  const titleRow = createEl("div", "job-title-row");

  const titleEl = createEl("h3", "job-title", job.title || job.url);
  titleEl.title = job.title || job.url;

  const badgeMeta = statusBadgeMeta(job.status);
  const statusBadge = createEl("span", `badge ${badgeMeta.cls}`);
  statusBadge.appendChild(createStatusSvg(job.status));
  statusBadge.appendChild(createEl("span", "", badgeMeta.label));

  titleRow.appendChild(titleEl);
  titleRow.appendChild(statusBadge);

  const metaRow = createEl("div", "job-meta-row");
  const formatLabel =
    job.mode === "audio_mp3"
      ? `MP3 · ${job.audio_bitrate} kbps`
      : `${job.video_quality === "best" ? "Best" : `${job.video_quality}p`} · ${job.video_container.toUpperCase()}`;
  metaRow.appendChild(createEl("span", "badge badge--neutral mono", formatLabel));

  if (job.uploader) {
    metaRow.appendChild(createEl("span", "", job.uploader));
  }
  if (job.duration_seconds) {
    metaRow.appendChild(createEl("span", "mono", formatDuration(job.duration_seconds)));
  }

  main.appendChild(titleRow);
  main.appendChild(metaRow);
  top.appendChild(thumbBox);
  top.appendChild(main);
  li.appendChild(top);

  // Progress bar
  const track = createEl("div", "progress-track");
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", "100");
  track.setAttribute("aria-valuenow", String(Math.round(job.progress_percent || 0)));

  const fill = createEl("div", "progress-fill");
  const isIndeterminate =
    job.status === "fetching" ||
    job.status === "converting" ||
    (job.status === "downloading" && (!job.total_bytes || job.progress_percent === 0));

  if (job.status === "completed") {
    fill.classList.add("progress-fill--completed");
    fill.style.width = "100%";
  } else if (job.status === "failed") {
    fill.classList.add("progress-fill--failed");
    fill.style.width = `${Math.max(job.progress_percent || 0, 12)}%`;
  } else if (job.status === "cancelled") {
    fill.classList.add("progress-fill--cancelled");
    fill.style.width = `${job.progress_percent || 0}%`;
  } else if (isIndeterminate) {
    fill.classList.add("progress-fill--indeterminate");
  } else {
    fill.style.width = `${job.progress_percent || 0}%`;
  }
  track.appendChild(fill);
  li.appendChild(track);

  // Telemetry line
  const telemetry = createEl("div", "job-telemetry");
  const leftText = createEl("span", job.status === "completed" ? "job-filename mono" : "");
  const rightText = createEl("span", "mono");

  if (job.status === "completed") {
    leftText.textContent = job.output_filename || "Saved to output directory";
    leftText.title = job.output_path || job.output_filename || "";
    rightText.textContent = job.file_size_bytes ? formatBytes(job.file_size_bytes) : "Done";
  } else if (job.status === "downloading") {
    const pct = `${(job.progress_percent || 0).toFixed(1)}%`;
    const sizePart =
      job.downloaded_bytes && job.total_bytes
        ? `${formatBytes(job.downloaded_bytes)} / ${formatBytes(job.total_bytes)}`
        : job.downloaded_bytes
          ? formatBytes(job.downloaded_bytes)
          : "";
    leftText.textContent = [job.stage_label || "Downloading", sizePart].filter(Boolean).join(" · ");
    const speedPart = formatSpeed(job.speed_bytes_per_sec);
    const etaPart = job.eta_seconds != null ? `ETA ${formatDuration(job.eta_seconds)}` : "";
    rightText.textContent = [pct, speedPart, etaPart].filter(Boolean).join(" · ");
  } else {
    leftText.textContent = job.stage_label || badgeMeta.label;
    rightText.textContent = job.status === "converting" ? "FFmpeg working..." : "";
  }

  telemetry.appendChild(leftText);
  telemetry.appendChild(rightText);
  li.appendChild(telemetry);

  // Error block with expandable technical diagnostics
  if (job.status === "failed" && job.error_message) {
    const errBox = createEl("div", "job-error-box");
    errBox.appendChild(createEl("div", "", job.error_message));

    if (job.error_details) {
      const details = createEl("details", "job-error-details");
      if (state.expandedErrorJobs.has(job.id)) {
        details.open = true;
      }
      details.addEventListener("toggle", () => {
        if (details.open) {
          state.expandedErrorJobs.add(job.id);
        } else {
          state.expandedErrorJobs.delete(job.id);
        }
      });
      const summary = createEl("summary", "", "Show technical details");
      const pre = createEl("pre", "job-error-pre mono", job.error_details);
      const copyBtn = createEl("button", "btn btn--ghost btn--xs", "Copy Log");
      copyBtn.type = "button";
      copyBtn.style.marginTop = "6px";
      copyBtn.addEventListener("click", () => copyToClipboard(job.error_details, "Copied error log"));

      details.appendChild(summary);
      details.appendChild(pre);
      details.appendChild(copyBtn);
      errBox.appendChild(details);
    }

    li.appendChild(errBox);
  }

  // Action buttons
  const actions = createEl("div", "job-actions");

  if (ACTIVE_STATUSES.has(job.status)) {
    const cancelBtn = createEl("button", "btn btn--danger btn--xs", "Cancel");
    cancelBtn.type = "button";
    cancelBtn.addEventListener("click", async () => {
      cancelBtn.disabled = true;
      try {
        await api.cancelJob(job.id);
      } catch (err) {
        showToast(err.message || "Could not cancel job.", "error");
        cancelBtn.disabled = false;
      }
    });
    actions.appendChild(cancelBtn);
  }

  if (job.status === "failed" || job.status === "cancelled") {
    const retryBtn = createEl("button", "btn btn--secondary btn--xs", "Retry");
    retryBtn.type = "button";
    retryBtn.addEventListener("click", async () => {
      retryBtn.disabled = true;
      try {
        await api.retryJob(job.id);
        showToast("Re-queued download.", "info");
      } catch (err) {
        showToast(err.message || "Could not retry job.", "error");
        retryBtn.disabled = false;
      }
    });
    actions.appendChild(retryBtn);
  }

  if (job.status === "completed") {
    const revealBtn = createEl("button", "btn btn--secondary btn--xs", "Reveal in Folder");
    revealBtn.type = "button";
    revealBtn.addEventListener("click", async () => {
      try {
        await api.revealJob(job.id);
      } catch (err) {
        showToast(err.message || "Unable to open folder.", "error");
      }
    });
    actions.appendChild(revealBtn);
  }

  if (TERMINAL_STATUSES.has(job.status)) {
    const removeBtn = createEl("button", "btn btn--ghost btn--xs", "Remove");
    removeBtn.type = "button";
    removeBtn.addEventListener("click", async () => {
      try {
        await api.removeJob(job.id);
      } catch (err) {
        showToast(err.message || "Unable to remove job.", "error");
      }
    });
    actions.appendChild(removeBtn);
  }

  li.appendChild(actions);
  return li;
}

function matchesFilter(job) {
  if (state.filter === "active") return ACTIVE_STATUSES.has(job.status);
  if (state.filter === "completed") return job.status === "completed";
  if (state.filter === "failed") return job.status === "failed" || job.status === "cancelled";
  return true;
}

function renderQueue() {
  const allJobs = state.jobOrder.map((id) => state.jobs.get(id)).filter(Boolean);
  const activeCount = allJobs.filter((j) => ACTIVE_STATUSES.has(j.status)).length;
  const completedCount = allJobs.filter((j) => j.status === "completed").length;
  const failedCount = allJobs.filter((j) => j.status === "failed" || j.status === "cancelled").length;
  const finishedCount = completedCount + failedCount;

  document.getElementById("count-all").textContent = String(allJobs.length);
  document.getElementById("count-active").textContent = String(activeCount);
  document.getElementById("count-completed").textContent = String(completedCount);
  document.getElementById("count-failed").textContent = String(failedCount);

  clearFinishedBtn.disabled = finishedCount === 0;

  if (activeCount > 0) {
    queueSummaryText.textContent = `${activeCount} active · ${completedCount} completed`;
  } else if (allJobs.length > 0) {
    queueSummaryText.textContent = `${allJobs.length} item(s) in history · ${completedCount} completed`;
  } else {
    queueSummaryText.textContent = "No active downloads";
  }

  const visibleJobs = allJobs.filter(matchesFilter);

  if (visibleJobs.length === 0) {
    jobsList.classList.add("hidden");
    queueEmptyState.classList.remove("hidden");
    const emptyTitle = queueEmptyState.querySelector(".empty-state-title");
    if (allJobs.length === 0) {
      emptyTitle.textContent = "Your queue is empty";
    } else {
      emptyTitle.textContent = `No ${state.filter} downloads`;
    }
    return;
  }

  queueEmptyState.classList.add("hidden");
  jobsList.classList.remove("hidden");
  jobsList.innerHTML = "";
  visibleJobs.forEach((job) => {
    jobsList.appendChild(buildJobCard(job));
  });
}

function patchJobProgressInPlace(cardEl, job) {
  const track = cardEl.querySelector(".progress-track");
  const fill = cardEl.querySelector(".progress-fill");
  const telemetry = cardEl.querySelector(".job-telemetry");
  if (!track || !fill || !telemetry) return false;

  const pctNum = Math.round(job.progress_percent || 0);
  track.setAttribute("aria-valuenow", String(pctNum));

  const isIndeterminate = !job.total_bytes || job.progress_percent === 0;
  fill.classList.toggle("progress-fill--indeterminate", isIndeterminate);
  if (!isIndeterminate) {
    fill.style.width = `${job.progress_percent || 0}%`;
  }

  const spans = telemetry.querySelectorAll("span");
  if (spans.length >= 2) {
    const pct = `${(job.progress_percent || 0).toFixed(1)}%`;
    const sizePart =
      job.downloaded_bytes && job.total_bytes
        ? `${formatBytes(job.downloaded_bytes)} / ${formatBytes(job.total_bytes)}`
        : job.downloaded_bytes
          ? formatBytes(job.downloaded_bytes)
          : "";
    spans[0].textContent = [job.stage_label || "Downloading", sizePart].filter(Boolean).join(" · ");
    const speedPart = formatSpeed(job.speed_bytes_per_sec);
    const etaPart = job.eta_seconds != null ? `ETA ${formatDuration(job.eta_seconds)}` : "";
    spans[1].textContent = [pct, speedPart, etaPart].filter(Boolean).join(" · ");
  }
  return true;
}

function upsertJob(job) {
  const prev = state.jobs.get(job.id);
  state.jobs.set(job.id, job);
  if (!prev) {
    state.jobOrder.unshift(job.id);
    renderQueue();
    return;
  }

  // Fast in-place DOM patch for progress ticks to preserve focus and open <details> drawers
  if (
    prev.status === "downloading" &&
    job.status === "downloading" &&
    prev.title === job.title &&
    prev.thumbnail_url === job.thumbnail_url
  ) {
    const existingCard = jobsList.querySelector(`[data-job-id="${CSS.escape(job.id)}"]`);
    if (existingCard && patchJobProgressInPlace(existingCard, job)) {
      return;
    }
  }

  renderQueue();
}

function handleServerEvent(msg) {
  if (!msg || !msg.event) return;

  if (msg.event === "snapshot" && Array.isArray(msg.data)) {
    state.jobs.clear();
    state.jobOrder = [];
    msg.data.forEach((job) => {
      state.jobs.set(job.id, job);
      state.jobOrder.push(job.id);
    });
    renderQueue();
    return;
  }

  if (msg.event === "job_updated" && msg.data) {
    upsertJob(msg.data);
    return;
  }

  if (msg.event === "job_removed" && msg.data && msg.data.id) {
    state.jobs.delete(msg.data.id);
    state.jobOrder = state.jobOrder.filter((id) => id !== msg.data.id);
    renderQueue();
    return;
  }

  if (msg.event === "jobs_cleared" && msg.data && Array.isArray(msg.data.ids)) {
    const removedSet = new Set(msg.data.ids);
    removedSet.forEach((id) => state.jobs.delete(id));
    state.jobOrder = state.jobOrder.filter((id) => !removedSet.has(id));
    renderQueue();
  }
}

// --- Enqueue & Inspect Handlers ---

async function enqueueUrls(urls, overrideExpand = null) {
  setFormError(null);
  if (!urls || urls.length === 0) {
    setFormError("Please paste at least one http:// or https:// media URL.");
    urlInput.focus();
    return;
  }

  if (state.mode === "audio_mp3" && state.health && !state.health.ffmpeg_available) {
    setFormError("FFmpeg is required for MP3 audio conversion. Install FFmpeg first or switch to Video mode.");
    return;
  }

  enqueueBtn.disabled = true;
  const originalLabel = enqueueBtnLabel.textContent;
  enqueueBtnLabel.textContent = "Queuing...";

  try {
    const payload = {
      urls,
      mode: state.mode,
      video_quality: videoQualitySelect.value,
      video_container: videoContainerSelect.value,
      audio_bitrate: audioBitrateSelect.value,
      embed_metadata: embedMetadataCheckbox.checked,
      embed_thumbnail: embedThumbnailCheckbox.checked,
      expand_playlists: overrideExpand !== null ? overrideExpand : expandPlaylistsCheckbox.checked,
      output_dir: outputDirInput.value.trim() || null,
    };

    const result = await api.createJobs(payload);
    (result.jobs || []).forEach(upsertJob);

    const count = (result.jobs || []).length;
    showToast(`Added ${count} item${count === 1 ? "" : "s"} to the download queue.`, "success");
    (result.warnings || []).forEach((w) => showToast(w, "warning", 5000));

    urlInput.value = "";
    updateUrlCounter();
    previewContainer.classList.add("hidden");
  } catch (err) {
    setFormError(err.message || "Could not enqueue download.");
  } finally {
    enqueueBtnLabel.textContent = originalLabel;
    syncModeAvailability();
  }
}

async function handleInspect() {
  setFormError(null);
  const urls = parseUrlsFromInput();
  if (urls.length === 0) {
    setFormError("Paste a URL first to inspect its metadata.");
    urlInput.focus();
    return;
  }

  inspectBtn.disabled = true;
  const labelSpan = inspectBtn.querySelector("span");
  const prevText = labelSpan.textContent;
  labelSpan.textContent = "Inspecting...";

  try {
    const preview = await api.inspectUrl(urls[0]);
    renderMediaPreview(preview, {
      onQueuePlaylistUrls: (selectedUrls) => enqueueUrls(selectedUrls, false),
    });
  } catch (err) {
    setFormError(err.message || "Failed to inspect media URL.");
  } finally {
    inspectBtn.disabled = false;
    labelSpan.textContent = prevText;
  }
}

// --- Bootstrap ---

async function init() {
  initTheme();

  const folderBrowser = createFolderBrowserController({
    onSelectFolder: async (selectedPath) => {
      outputDirInput.value = selectedPath;
      const saved = await persistSettingsPatch(
        { output_dir: selectedPath },
        "Output directory updated."
      );
      if (saved) {
        outputDirInput.value = saved.output_dir;
        outputDirStatus.textContent = `Verified writable folder: ${saved.output_dir}`;
      }
    },
  });

  // Wire UI Events
  themeToggleBtn.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    applyTheme(current === "dark" ? "light" : "dark");
  });

  envStatusBtn.addEventListener("click", () => {
    const isHidden = envDetailsPopover.classList.toggle("hidden");
    envStatusBtn.setAttribute("aria-expanded", String(!isHidden));
  });

  urlInput.addEventListener("input", () => {
    updateUrlCounter();
    setFormError(null);
  });

  urlInput.addEventListener("keydown", (evt) => {
    if ((evt.metaKey || evt.ctrlKey) && evt.key === "Enter") {
      evt.preventDefault();
      enqueueUrls(parseUrlsFromInput());
    }
  });

  pasteUrlBtn.addEventListener("click", async () => {
    try {
      const clip = await navigator.clipboard.readText();
      if (clip && clip.trim()) {
        urlInput.value = urlInput.value.trim()
          ? `${urlInput.value.trim()}\n${clip.trim()}`
          : clip.trim();
        updateUrlCounter();
        setFormError(null);
      } else {
        showToast("Clipboard is empty.", "warning");
      }
    } catch {
      showToast("Clipboard read blocked by browser — paste manually with Ctrl/Cmd+V.", "warning");
      urlInput.focus();
    }
  });

  clearUrlBtn.addEventListener("click", () => {
    urlInput.value = "";
    updateUrlCounter();
    setFormError(null);
    previewContainer.classList.add("hidden");
    urlInput.focus();
  });

  closePreviewBtn.addEventListener("click", () => {
    previewContainer.classList.add("hidden");
  });

  inspectBtn.addEventListener("click", handleInspect);

  downloadForm.addEventListener("submit", (evt) => {
    evt.preventDefault();
    enqueueUrls(parseUrlsFromInput());
  });

  modeAudioBtn.addEventListener("click", () => setMode("audio_mp3", true));
  modeVideoBtn.addEventListener("click", () => setMode("video", true));

  audioBitrateSelect.addEventListener("change", () =>
    persistSettingsPatch({ default_audio_bitrate: audioBitrateSelect.value })
  );
  videoQualitySelect.addEventListener("change", () =>
    persistSettingsPatch({ default_video_quality: videoQualitySelect.value })
  );
  videoContainerSelect.addEventListener("change", () =>
    persistSettingsPatch({ default_video_container: videoContainerSelect.value })
  );
  embedMetadataCheckbox.addEventListener("change", () =>
    persistSettingsPatch({ embed_metadata: embedMetadataCheckbox.checked })
  );
  embedThumbnailCheckbox.addEventListener("change", () =>
    persistSettingsPatch({ embed_thumbnail: embedThumbnailCheckbox.checked })
  );
  expandPlaylistsCheckbox.addEventListener("change", () =>
    persistSettingsPatch({ expand_playlists: expandPlaylistsCheckbox.checked })
  );
  concurrencySelect.addEventListener("change", () =>
    persistSettingsPatch({ max_concurrent_downloads: Number(concurrencySelect.value) })
  );

  saveDirBtn.addEventListener("click", async () => {
    const candidate = outputDirInput.value.trim();
    if (!candidate) {
      showToast("Output directory path cannot be empty.", "error");
      return;
    }
    const saved = await persistSettingsPatch(
      { output_dir: candidate },
      "Output directory verified and saved."
    );
    if (saved) {
      outputDirInput.value = saved.output_dir;
      outputDirStatus.textContent = `Verified writable folder: ${saved.output_dir}`;
    }
  });

  browseDirBtn.addEventListener("click", () => {
    folderBrowser.open(outputDirInput.value.trim() || null);
  });

  cookiesSourceSelect.addEventListener("change", async () => {
    const chosen = cookiesSourceSelect.value;
    if (chosen === "file" && !(state.settings && state.settings.cookies_file)) {
      syncCookiesUi(state.settings);
      cookiesFileInput.click();
      return;
    }
    const updated = await persistSettingsPatch(
      { cookies_source: chosen },
      chosen === "none" ? "YouTube cookies disabled." : `YouTube cookies set to ${chosen}.`
    );
    if (updated) {
      syncCookiesUi(updated);
    } else {
      syncCookiesUi(state.settings);
    }
  });

  importCookiesBtn.addEventListener("click", () => {
    cookiesFileInput.click();
  });

  cookiesFileInput.addEventListener("change", async () => {
    const file = cookiesFileInput.files && cookiesFileInput.files[0];
    if (!file) return;
    try {
      const text = await file.text();
      const updated = await api.uploadCookies(text);
      state.settings = updated;
      syncCookiesUi(updated);
      showToast("cookies.txt imported and activated.", "success");
    } catch (err) {
      showToast(err.message || "Failed to import cookies.txt.", "error");
      syncCookiesUi(state.settings);
    } finally {
      cookiesFileInput.value = "";
    }
  });

  clearCookiesBtn.addEventListener("click", async () => {
    try {
      const updated = await api.clearCookies();
      state.settings = updated;
      syncCookiesUi(updated);
      showToast("Cleared saved YouTube cookies.", "info");
    } catch (err) {
      showToast(err.message || "Failed to clear YouTube cookies.", "error");
    }
  });

  clearFinishedBtn.addEventListener("click", async () => {
    try {
      const res = await api.clearFinishedJobs();
      showToast(res.message, "info");
    } catch (err) {
      showToast(err.message || "Failed to clear finished items.", "error");
    }
  });

  document.querySelectorAll(".filter-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      state.filter = tab.dataset.filter || "all";
      document.querySelectorAll(".filter-tab").forEach((t) => {
        const active = t === tab;
        t.classList.toggle("is-active", active);
        t.setAttribute("aria-selected", String(active));
      });
      renderQueue();
    });
  });

  // Load initial health & persisted settings
  try {
    const [health, settings] = await Promise.all([api.getHealth(), api.getSettings()]);
    state.health = health;
    state.settings = settings;
    renderHealthStatus(health);

    setMode(settings.default_mode, false);
    audioBitrateSelect.value = settings.default_audio_bitrate;
    videoQualitySelect.value = settings.default_video_quality;
    videoContainerSelect.value = settings.default_video_container;
    embedMetadataCheckbox.checked = Boolean(settings.embed_metadata);
    embedThumbnailCheckbox.checked = Boolean(settings.embed_thumbnail);
    expandPlaylistsCheckbox.checked = Boolean(settings.expand_playlists);
    concurrencySelect.value = String(settings.max_concurrent_downloads);
    outputDirInput.value = settings.output_dir;
    syncCookiesUi(settings);
  } catch (err) {
    showToast(err.message || "Failed to load initial app configuration.", "error");
  }

  // Open SSE connection for live progress updates
  connectEventStream({
    onEvent: handleServerEvent,
    onStatusChange: updateSseIndicator,
  });
}

init();

/**
 * Safe DOM builders, formatting helpers, toast system, media preview renderer,
 * and cross-platform Folder Browser modal controller.
 */

import { api } from "./api.js";

export function formatBytes(bytes) {
  if (bytes == null || Number.isNaN(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[unitIdx]}`;
}

export function formatDuration(seconds) {
  if (seconds == null || seconds < 0) return "";
  const total = Math.floor(seconds);
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function formatSpeed(bytesPerSec) {
  if (!bytesPerSec || bytesPerSec <= 0) return "";
  return `${formatBytes(bytesPerSec)}/s`;
}

export function showToast(message, variant = "info", durationMs = 3600) {
  const region = document.getElementById("toast-region");
  if (!region) return;

  const toast = document.createElement("div");
  toast.className = `toast toast--${variant}`;
  toast.textContent = message;
  region.appendChild(toast);

  window.setTimeout(() => {
    toast.remove();
  }, durationMs);
}

export async function copyToClipboard(text, successLabel = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(text);
    showToast(successLabel, "success", 2200);
  } catch {
    showToast("Clipboard write not permitted by browser.", "warning");
  }
}

export function createEl(tag, className = "", text = null) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== null) el.textContent = text;
  return el;
}

export function createStatusSvg(status) {
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("width", "12");
  svg.setAttribute("height", "12");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2.4");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");

  const addPath = (d) => {
    const path = document.createElementNS(svgNS, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  };

  if (status === "completed") {
    addPath("M20 6L9 17l-5-5");
  } else if (status === "failed") {
    addPath("M18 6L6 18M6 6l12 12");
  } else if (status === "cancelled") {
    addPath("M12 2a10 10 0 1 0 10 10A10 10 0 0 0 12 2zm-4 10h8");
  } else if (status === "downloading") {
    addPath("M12 3v12m0 0l-4-4m4 4l4-4M4 20h16");
  } else if (status === "converting") {
    addPath("M21 12a9 9 0 1 1-3-6.7M21 3v6h-6");
  } else {
    addPath("M12 6v6l4 2M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z");
  }
  return svg;
}

export function renderHealthStatus(health) {
  const envBtn = document.getElementById("env-status-btn");
  const envLabel = document.getElementById("env-status-label");
  const envGrid = document.getElementById("env-details-grid");
  const banner = document.getElementById("dependency-banner");
  const bannerTitle = document.getElementById("dependency-banner-title");
  const bannerText = document.getElementById("dependency-banner-text");
  const installList = document.getElementById("install-commands-list");

  const sourceLabels = {
    local_bin: "Local bin/",
    system: "System PATH",
    imageio_ffmpeg: "Bundled fallback",
    missing: "Missing",
  };

  envBtn.classList.remove("status-chip--neutral", "status-chip--ok", "status-chip--warn", "status-chip--error");

  if (health.ytdlp_available && health.ffmpeg_available && !health.youtube_runtime_warning) {
    envBtn.classList.add("status-chip--ok");
    envLabel.textContent = `Engine Ready (${sourceLabels[health.ffmpeg_source] || health.ffmpeg_source})`;
    banner.classList.add("hidden");
  } else if (!health.ytdlp_available) {
    envBtn.classList.add("status-chip--error");
    envLabel.textContent = "yt-dlp Missing";
    banner.classList.remove("hidden");
    bannerTitle.textContent = "yt-dlp Is Not Installed";
    bannerText.textContent = "Run `pip install -r requirements.txt` in your Python environment and restart the server.";
  } else if (!health.ffmpeg_available) {
    envBtn.classList.add("status-chip--warn");
    envLabel.textContent = "FFmpeg Missing";
    banner.classList.remove("hidden");
    bannerTitle.textContent = "FFmpeg Not Detected";
    bannerText.textContent =
      "MP3 conversion and high-resolution video merging require FFmpeg. Install it below or place an ffmpeg binary into the project's bin/ folder, then refresh.";
  } else {
    envBtn.classList.add("status-chip--warn");
    envLabel.textContent = "YouTube Runtime Warning";
    banner.classList.remove("hidden");
    bannerTitle.textContent = "Upgrade Required for Reliable YouTube Downloads";
    bannerText.textContent = health.youtube_runtime_warning;
  }

  // Render install command chips
  installList.innerHTML = "";
  const instructions = !health.ffmpeg_available
    ? health.install_instructions || {}
    : {
        "Install Deno (macOS/Linux)": "curl -fsSL https://deno.land/install.sh | sh",
        "Install Python 3.12 + Deno (macOS)": "brew install python@3.12 deno",
        "Install Deno (Windows)": "irm https://deno.land/install.ps1 | iex",
      };
  Object.entries(instructions).forEach(([osKey, cmd]) => {
    const chip = createEl("div", "install-cmd-chip");
    chip.appendChild(createEl("strong", "", `${osKey}:`));
    chip.appendChild(createEl("code", "mono", cmd));
    const copyBtn = createEl("button", "btn btn--ghost btn--xs", "Copy");
    copyBtn.type = "button";
    copyBtn.addEventListener("click", () => copyToClipboard(cmd, `Copied ${osKey} command`));
    chip.appendChild(copyBtn);
    installList.appendChild(chip);
  });

  // Render environment drawer details
  envGrid.innerHTML = "";
  const items = [
    { label: "yt-dlp", value: health.ytdlp_version || "Not installed" },
    {
      label: "JS Runtime (YouTube)",
      value: health.js_runtime_available
        ? `${health.js_runtime_name} (${health.js_runtime_path})`
        : "Not found (install Deno or Node.js)",
      mono: health.js_runtime_available,
    },
    {
      label: "FFmpeg Source",
      value: health.ffmpeg_available
        ? `${sourceLabels[health.ffmpeg_source] || health.ffmpeg_source}`
        : "Not found",
    },
    { label: "FFmpeg Version", value: health.ffmpeg_version || "Unavailable" },
    { label: "FFmpeg Path", value: health.ffmpeg_path || "N/A", mono: true },
    {
      label: "MP3 Tags & Artwork",
      value: `mutagen: ${health.mutagen_available ? "OK" : "missing"} | Pillow: ${health.pillow_available ? "OK" : "missing"}`,
    },
    {
      label: "Runtime",
      value: `${health.os_name} · Python ${health.python_version}${health.python_supported_for_latest_ytdlp ? "" : " (upgrade to 3.10+)"}`,
    },
  ];

  items.forEach((item) => {
    const card = createEl("div", "env-item");
    card.appendChild(createEl("div", "env-item-label", item.label));
    card.appendChild(createEl("div", `env-item-value${item.mono ? " mono" : ""}`, item.value));
    envGrid.appendChild(card);
  });
}

export function renderMediaPreview(preview, { onQueuePlaylistUrls }) {
  const container = document.getElementById("preview-container");
  const thumb = document.getElementById("preview-thumb");
  const badgesEl = document.getElementById("preview-badges");
  const titleEl = document.getElementById("preview-title");
  const submetaEl = document.getElementById("preview-submeta");
  const playlistSection = document.getElementById("playlist-preview-section");
  const entriesList = document.getElementById("playlist-entries-list");
  const selectionCountEl = document.getElementById("playlist-selection-count");
  const selectAllBtn = document.getElementById("playlist-select-all");
  const selectNoneBtn = document.getElementById("playlist-select-none");
  const queueSelectedBtn = document.getElementById("playlist-queue-selected");

  container.classList.remove("hidden");

  if (preview.thumbnail_url) {
    thumb.src = preview.thumbnail_url;
    thumb.classList.remove("hidden");
  } else {
    thumb.removeAttribute("src");
    thumb.classList.add("hidden");
  }

  badgesEl.innerHTML = "";
  if (preview.extractor) {
    badgesEl.appendChild(createEl("span", "badge badge--neutral", preview.extractor));
  }
  if (preview.is_playlist) {
    badgesEl.appendChild(createEl("span", "badge badge--accent", `Playlist · ${preview.entry_count} items`));
  } else if (preview.available_heights && preview.available_heights.length > 0) {
    const maxH = preview.available_heights[0];
    badgesEl.appendChild(createEl("span", "badge badge--info", `Up to ${maxH}p`));
  }

  titleEl.textContent = preview.title;
  titleEl.title = preview.title;

  const metaParts = [];
  if (preview.uploader) metaParts.push(preview.uploader);
  if (preview.duration_seconds) metaParts.push(formatDuration(preview.duration_seconds));
  submetaEl.textContent = metaParts.join(" · ") || preview.url;

  if (preview.is_playlist && preview.entries && preview.entries.length > 0) {
    playlistSection.classList.remove("hidden");
    entriesList.innerHTML = "";

    const checkboxes = [];
    const updateCount = () => {
      const checked = checkboxes.filter((cb) => cb.checked).length;
      selectionCountEl.textContent = `${checked} of ${checkboxes.length} track(s) selected`;
      queueSelectedBtn.disabled = checked === 0;
    };

    preview.entries.forEach((entry) => {
      const li = createEl("li", "playlist-entry-item");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = true;
      cb.value = entry.url;
      cb.setAttribute("aria-label", `Select ${entry.title}`);
      cb.addEventListener("change", updateCount);
      checkboxes.push(cb);

      const titleSpan = createEl("span", "playlist-entry-title", `${entry.index}. ${entry.title}`);
      titleSpan.title = entry.title;

      li.appendChild(cb);
      li.appendChild(titleSpan);
      if (entry.duration_seconds) {
        li.appendChild(createEl("span", "playlist-entry-dur mono", formatDuration(entry.duration_seconds)));
      }
      entriesList.appendChild(li);
    });

    selectAllBtn.onclick = () => {
      checkboxes.forEach((cb) => (cb.checked = true));
      updateCount();
    };
    selectNoneBtn.onclick = () => {
      checkboxes.forEach((cb) => (cb.checked = false));
      updateCount();
    };
    queueSelectedBtn.onclick = () => {
      const urls = checkboxes.filter((cb) => cb.checked).map((cb) => cb.value);
      if (urls.length > 0) {
        onQueuePlaylistUrls(urls);
      }
    };

    updateCount();
  } else {
    playlistSection.classList.add("hidden");
  }
}

/**
 * Interactive server-backed Folder Browser Modal (works across macOS, Windows, and Linux).
 */
export function createFolderBrowserController({ onSelectFolder }) {
  const modal = document.getElementById("folder-modal");
  const closeBtn = document.getElementById("folder-modal-close");
  const cancelBtn = document.getElementById("folder-cancel-btn");
  const selectBtn = document.getElementById("folder-select-btn");
  const upBtn = document.getElementById("folder-up-btn");
  const shortcutsEl = document.getElementById("folder-shortcuts");
  const breadcrumbsEl = document.getElementById("folder-breadcrumbs");
  const entriesList = document.getElementById("folder-entries-list");
  const selectedPathEl = document.getElementById("folder-selected-path");
  const errorEl = document.getElementById("folder-modal-error");
  const newFolderInput = document.getElementById("new-folder-input");
  const createFolderBtn = document.getElementById("create-folder-btn");

  let currentBrowse = null;
  let lastFocusedEl = null;

  function setError(msg) {
    if (msg) {
      errorEl.textContent = msg;
      errorEl.classList.remove("hidden");
    } else {
      errorEl.textContent = "";
      errorEl.classList.add("hidden");
    }
  }

  async function loadPath(path = null) {
    setError(null);
    entriesList.innerHTML = "";
    entriesList.appendChild(createEl("li", "folder-item-empty", "Loading directories..."));

    try {
      const data = await api.browseDirectory(path);
      currentBrowse = data;
      renderBrowse(data);
    } catch (err) {
      setError(err.message || "Unable to open folder.");
      entriesList.innerHTML = "";
      entriesList.appendChild(createEl("li", "folder-item-empty", "Directory unavailable."));
    }
  }

  function renderBrowse(data) {
    selectedPathEl.textContent = data.current_path === "__DRIVES__" ? "Select a drive" : data.current_path;
    selectedPathEl.title = data.current_path;
    upBtn.disabled = !data.parent_path;
    selectBtn.disabled = data.current_path === "__DRIVES__" || !data.writable;
    createFolderBtn.disabled = data.current_path === "__DRIVES__" || !data.writable;

    if (data.current_path !== "__DRIVES__" && !data.writable) {
      setError("This folder is read-only. Navigate to a writable folder such as Downloads or Home.");
    }

    // Quick shortcuts
    shortcutsEl.innerHTML = "";
    (data.shortcuts || []).forEach((sc) => {
      const btn = createEl("button", "btn btn--secondary btn--xs", sc.label);
      btn.type = "button";
      btn.addEventListener("click", () => loadPath(sc.path));
      shortcutsEl.appendChild(btn);
    });

    // Breadcrumbs
    breadcrumbsEl.innerHTML = "";
    (data.breadcrumbs || []).forEach((crumb, idx) => {
      if (idx > 0) {
        breadcrumbsEl.appendChild(createEl("span", "crumb-sep", "/"));
      }
      const btn = createEl("button", "crumb-btn mono", crumb.label);
      btn.type = "button";
      btn.addEventListener("click", () => loadPath(crumb.path));
      breadcrumbsEl.appendChild(btn);
    });

    // Subdirectories
    entriesList.innerHTML = "";
    if (!data.entries || data.entries.length === 0) {
      entriesList.appendChild(createEl("li", "folder-item-empty", "No subfolders in this directory."));
      return;
    }

    data.entries.forEach((entry) => {
      const li = document.createElement("li");
      const btn = createEl("button", "folder-item-btn");
      btn.type = "button";
      btn.appendChild(createEl("span", "", "📁"));
      btn.appendChild(createEl("span", "", entry.name));
      btn.addEventListener("click", () => loadPath(entry.path));
      li.appendChild(btn);
      entriesList.appendChild(li);
    });
  }

  function close() {
    modal.classList.add("hidden");
    newFolderInput.value = "";
    setError(null);
    if (lastFocusedEl && typeof lastFocusedEl.focus === "function") {
      lastFocusedEl.focus();
    }
  }

  async function open(initialPath) {
    lastFocusedEl = document.activeElement;
    modal.classList.remove("hidden");
    await loadPath(initialPath || null);
    closeBtn.focus();
  }

  closeBtn.addEventListener("click", close);
  cancelBtn.addEventListener("click", close);
  modal.addEventListener("click", (evt) => {
    if (evt.target === modal) close();
  });

  document.addEventListener("keydown", (evt) => {
    if (evt.key === "Escape" && !modal.classList.contains("hidden")) {
      close();
    }
  });

  upBtn.addEventListener("click", () => {
    if (currentBrowse && currentBrowse.parent_path) {
      loadPath(currentBrowse.parent_path);
    }
  });

  createFolderBtn.addEventListener("click", async () => {
    if (!currentBrowse || currentBrowse.current_path === "__DRIVES__") return;
    const name = newFolderInput.value.trim();
    if (!name) {
      setError("Enter a folder name first.");
      newFolderInput.focus();
      return;
    }
    setError(null);
    try {
      const updated = await api.createFolder(currentBrowse.current_path, name);
      newFolderInput.value = "";
      currentBrowse = updated;
      renderBrowse(updated);
      showToast(`Created folder "${name}"`, "success");
    } catch (err) {
      setError(err.message || "Could not create folder.");
    }
  });

  newFolderInput.addEventListener("keydown", (evt) => {
    if (evt.key === "Enter") {
      evt.preventDefault();
      createFolderBtn.click();
    }
  });

  selectBtn.addEventListener("click", () => {
    if (currentBrowse && currentBrowse.current_path !== "__DRIVES__") {
      onSelectFolder(currentBrowse.current_path);
      close();
    }
  });

  return { open, close };
}

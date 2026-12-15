# DESIGN_AUDIT.md — UI/UX & Frontend Specification Checklist

> **Purpose:** Strict self-audit specification governing UI/UX quality, responsiveness, visual hierarchy, accessibility, error feedback, and workflow clarity for the Local Media Downloader & Audio Converter.
> **Phase Status:** Phase 3 (Self-Audit Complete — All Items Passing).

---

## 1. Visual Hierarchy & Layout Clarity

- [x] **Primary Action Dominance:** The URL / batch input area and primary "Download MP3 / Download Video" CTA sit immediately above the fold in the top workspace card and stand out visually from secondary controls (`app/static/index.html`, `app/static/css/app.css`).
- [x] **Logical Sectioning:** The single-page web interface is organized into four scannable zones:
  1. **Header & Environment Bar:** App title, `yt-dlp` / `FFmpeg` health badge + expandable drawer, SSE status pill, and theme toggle.
  2. **Source & Media Inspector Card:** Single URL or multi-line batch/playlist input, one-click Paste/Clear, "Inspect Preview" button, and live media preview card with playlist track selection.
  3. **Format, Quality & Output Config Panel:** Mode toggle (`MP3 Audio` vs. `Video`), resolution selector (`Best`, `4K / 2160p`, `1080p`, `720p`, `480p`), container (`MP4`/`MKV`), MP3 bitrate selector (`320`, `256`, `192`, `128 kbps`), ID3 metadata & cover art embedding toggles, playlist expansion option, concurrency control, and output directory bar with interactive Folder Browser modal.
  4. **Download Queue & History Panel:** Filterable/clearable job list showing live progress bars, stage badges, transfer speed/ETA, and per-item actions (`Cancel`, `Retry`, `Reveal in Folder`, `Remove`, `Show technical details`).
- [x] **Consistent Spacing & Typography:** Cohesive design token system, sans-serif UI font + monospace for URLs, paths, bitrates, telemetry, and diagnostic logs.
- [x] **Minimal Visual Clutter:** Context-aware controls hide irrelevant fields (`#audio-options-panel` vs `#video-options-panel` toggled cleanly in `setMode()`).
- [x] **Theme & Contrast Polish:** Dark and light themes with distinct surface elevation levels, subtle borders, and semantic status accents.

## 2. Responsiveness & Window / Viewport Adaptation

- [x] **Fluid Responsive Layout:** Adapts cleanly across desktop wide (`> 1080px` two-column dashboard), tablet (`641px–1080px` single-column stack), and narrow viewports (`≤ 640px` down to `360px`) without horizontal overflow or clipped controls.
- [x] **Long Text Handling:** Long video/playlist titles, URLs, filenames, and output directory paths truncate cleanly (`text-overflow: ellipsis` / `-webkit-line-clamp`) with full text accessible via `title` tooltips.
- [x] **Independent Scrollable Queue:** Queue lists (`.jobs-list`), playlist entry selectors (`.playlist-entries`), and Folder Browser lists (`.folder-list`) scroll within bounded containers.
- [x] **Minimum Viewport Support:** Responsive wrapping rules on header, path bar, filter tabs, and modal footer preserve full usability down to `360px` width.

## 3. User Workflow Clarity & Progressive Feedback

- [x] **3-Click Core Flow:** Users can paste one or more URLs, confirm `MP3` or `Video`, and click `Download` in ≤ 3 actions using persisted defaults.
- [x] **Single URL & Batch / Playlist Support:**
  - Single URLs can be inspected before downloading or queued immediately.
  - Multi-line input accepts batch URLs (one per line) with live URL count badge.
  - Playlist URLs render an expandable track checklist (`Select All`, `None`, `Queue Selected`).
- [x] **Distinct Live Progress Stages (via SSE):** Each job card visibly reflects `Queued`, `Fetching`, `Downloading` (%, size, speed, ETA), `Converting`, `Completed` (filename, size, `Reveal in Folder`), `Cancelled`, and `Failed`.
- [x] **Non-Blocking Real-Time UI:** SSE stream updates active progress bars **in place** (`patchJobProgressInPlace`) without collapsing open `<details>` error drawers or breaking keyboard focus, with live reconnection status badge.
- [x] **Cancellability & Queue Controls:** Per-job `Cancel`, `Retry`, `Remove`, and `Clear Finished` actions work cleanly via REST + SSE sync.
- [x] **Persistent User Preferences:** Mode, video resolution/container, MP3 bitrate, ID3/thumbnail toggles, playlist expansion, concurrency, and custom output directory persist via `PUT /api/settings`.

## 4. Error States, Edge Cases & Empty States

- [x] **Plain-Language Error Feedback:** Raw exceptions are translated in `app/core/errors.py` to clear user-facing guidance rendered inside inline alerts and job error boxes.
- [x] **Expandable Technical Diagnostics:** Failed jobs include a collapsible `<details>` drawer ("Show technical details") with persistent open state across SSE updates and a one-click `Copy Log` button.
- [x] **Startup Dependency Banner:** Header displays live `yt-dlp` and `FFmpeg` status (`Local bin/`, `System PATH`, `Bundled fallback`, or `Missing`). When FFmpeg is missing, a prominent warning banner shows copyable OS-specific install commands and `syncModeAvailability()` disables incompatible MP3 download submissions cleanly.
- [x] **Meaningful Empty States:** Empty queue and filtered empty views display clear instructional guidance.
- [x] **Output Directory Validation & Creation:** Direct path `Save` verifies writability, and the Folder Browser modal supports creating new subfolders inline.

## 5. Accessibility (a11y) & Usability

- [x] **Keyboard Navigation:** Full Tab order, skip link, `Escape` closes Folder Browser modal with focus restoration, and visible `:focus-visible` rings across all controls.
- [x] **WCAG AA Color Contrast:** Verified ≥ 4.5:1 contrast for body/secondary/muted text and buttons in both Dark and Light themes.
- [x] **Non-Color Status Indicators:** Every status pill combines semantic color with an inline SVG icon (`createStatusSvg`) and explicit text label.
- [x] **Semantic HTML & ARIA:** Explicit `<label for>`, `aria-label`, `role="radiogroup"`, `role="tablist"`, `role="progressbar"`, `role="dialog"` + `aria-modal="true"`, and `aria-live="polite"` toast region.
- [x] **Clipboard & Keyboard Shortcuts:** One-click `Paste` / `Clear` buttons and `Ctrl/Cmd + Enter` quick submit.

## 6. Finalized Stack-Specific UI Criteria (Phase 2 Locked)

- [x] **Zero-Build Self-Contained Frontend:** Served directly by FastAPI from `app/static/` (`index.html`, `css/app.css`, `js/{api,ui,main}.js`) with zero external CDN dependencies and safe `textContent` DOM rendering (no unescaped `innerHTML` on untrusted metadata).
- [x] **Cross-Platform Folder Browser Modal:** Server-backed `/api/fs/browse` and `/api/fs/mkdir` supporting POSIX `/` and Windows drive roots (`__DRIVES__`), quick shortcuts, breadcrumbs, writable indicators, and new subfolder creation.
- [x] **Auto-Launch Local Browser UX:** `run.py` auto-selects an available port from `8765`, opens `http://127.0.0.1:<port>` (unless `--no-browser`), and prints a clear startup status banner.

---

## Audit Sign-Off (Phase 3)

| Section | Status | Notes |
| :--- | :--- | :--- |
| 1. Visual Hierarchy & Layout | **PASS** | Verified in `index.html` and `app.css` |
| 2. Responsiveness & Adaptation | **PASS** | Breakpoints at `1080px` & `640px`, safe down to `360px` |
| 3. Workflow & Progressive Feedback | **PASS** | Fixed during audit: added in-place progress DOM patching & preserved open `<details>` state during SSE ticks |
| 4. Error States & Empty States | **PASS** | Fixed during audit: added `syncModeAvailability()` to disable incompatible MP3 submit when FFmpeg is absent |
| 5. Accessibility & Usability | **PASS** | Full ARIA roles, contrast ratios ≥ 4.5:1, keyboard shortcuts, modal focus management |
| 6. Stack-Specific UI Criteria | **PASS** | Self-contained static assets, cross-platform folder browser, `run.py` launcher |

# SYSTEM_AUDIT.md — Backend, Dependency & Reliability Specification Checklist

> **Purpose:** Strict self-audit specification governing backend architecture, `yt-dlp`/`FFmpeg` integration, subprocess safety, error handling, path sanitization, resource/memory management, and cross-platform compatibility.
> **Phase Status:** Phase 3 (Self-Audit Complete — All Items Passing, 36/36 `pytest` Tests Passing).

---

## 1. Backend Architecture & Modularity

- [x] **Clean Separation of Concerns:** Strictly modular layout under `app/` (`main.py`, `api/routes.py`, `core/{config,dependencies,errors,paths}.py`, `models/schemas.py`, `services/{media_engine,job_manager}.py`).
- [x] **Deterministic Job State Machine:** Explicit `VALID_TRANSITIONS` table in `app/services/job_manager.py` enforces valid transitions (`queued` → `fetching` → `downloading` → `converting` → `completed` | `failed` | `cancelled`); verified by `test_rejects_invalid_state_transition_from_completed`.
- [x] **Strict Input/Output Contracts:** Pydantic v2 schemas in `app/models/schemas.py` (Python 3.9+ compatible) validate all API requests, settings, job records, and responses.
- [x] **Thin Route Handlers:** `app/api/routes.py` delegates all work cleanly to services and offloads blocking I/O via `asyncio.to_thread`.

## 2. `yt-dlp` & `FFmpeg` Dependency Handling

- [x] **Multi-Tier FFmpeg Resolution Chain:** `app/core/dependencies.py` resolves FFmpeg in strict priority order (`./bin/` → system `PATH` → `imageio-ffmpeg` fallback), returning source, version, path, and OS install instructions; verified by `tests/test_dependencies.py` and live runtime test (`imageio-ffmpeg` 7.1 detected).
- [x] **Graceful Degradation:** Missing FFmpeg surfaces `ffmpeg_available: false` in `/api/health` and fails fast with `DependencyMissingError` when MP3 extraction is attempted.
- [x] **Explicit `ffmpeg_location` Injection:** `_ensure_ytdlp_ffmpeg_location()` passes an explicit `yt-dlp`-compatible binary location (including clean `.app_data/bin/ffmpeg` aliasing for `imageio-ffmpeg` binaries).
- [x] **Audio MP3 & Metadata Pipeline:** Configured with `FFmpegExtractAudio` (`128`/`192`/`256`/`320` kbps), `FFmpegMetadata`, `FFmpegThumbnailsConvertor` (`jpg`), and `EmbedThumbnail`; verified end-to-end by synthesizing a WAV + cover image and confirming `TPE1`, `TIT2`, `TSSE`, and `APIC:Album cover` ID3 frames on the produced MP3.
- [x] **Video Resolution Fallback:** `build_video_format_selector()` builds resilient codec/resolution fallbacks both with and without FFmpeg.

## 3. Subprocess, Network & Execution Safety

- [x] **Zero Shell Injection:** All `subprocess.run` (`dependencies.py`) and `subprocess.Popen` (`paths.py`) calls pass argument arrays with explicit `shell=False` and timeouts where applicable.
- [x] **Loopback-Only Binding by Default:** `run.py` binds to `127.0.0.1` by default.
- [x] **URL Validation & SSRF Hygiene:** `validate_media_url()` enforces `http`/`https`, rejects `file://`, `javascript:`, whitespace, control characters, malformed hosts, and URLs > 4096 chars; verified by `TestUrlValidation`.
- [x] **Cooperative & Clean Cancellation:** Per-job `threading.Event` checked inside `yt-dlp` progress & postprocessor hooks (`JobCancelledError`), plus clean worker shutdown in FastAPI lifespan; verified by `test_cancel_running_job_transitions_to_cancelled`.
- [x] **Bounded Concurrency & Timeouts:** `ThreadPoolExecutor` bounded `1–4` workers (default `2`) and `SOCKET_TIMEOUT_SECONDS = 20` on `yt-dlp` extraction.

## 4. Error & Exception Catching

- [x] **Structured Domain Exceptions:** `app/core/errors.py` defines typed `AppError` subclasses (`InvalidURLError`, `MediaUnavailableError`, `NetworkDownloadError`, `DependencyMissingError`, `ConversionError`, `FileSystemError`, `JobNotFoundError`, `JobCancelledError`) plus `translate_exception()` mapping raw errors to plain language.
- [x] **Zero Unhandled Worker Crashes:** `_run_job()` wraps all execution in `try/except`, logs tracebacks, and transitions failed jobs cleanly without stalling other workers.
- [x] **Structured Rotating Logs:** `configure_logging()` writes UTF-8 logs to `.app_data/app.log` via `RotatingFileHandler` (5 MB, 3 backups).

## 5. File Path Sanitization & Filesystem Integrity

- [x] **Cross-Platform Filename Sanitization:** `sanitize_filename()` normalizes Unicode NFC, strips `<>:"/\|?*` and control chars, trims trailing dots/spaces, and prefixes Windows reserved names (`CON`, `PRN`, `AUX`, `NUL`, `COM1–9`, `LPT1–9`).
- [x] **Path Traversal Prevention:** `ensure_within_directory()` verifies `resolved_target.is_relative_to(resolved_base)`, and `create_subdirectory()` rejects `..`, `/`, and `\`; verified by `TestPathSafetyAndCollisions`.
- [x] **Filename Length Guard:** Byte-safe UTF-8 truncation (`≤ 180` bytes) prevents exceeding 255-byte component limits even with multi-byte Unicode titles.
- [x] **Writable Output & Disk Space Check:** `verify_output_directory()` creates missing folders, tests real file creation writability, and enforces a 100 MB minimum free space guard.
- [x] **Deterministic Collision Safety:** `resolve_collision()` appends ` (1)`, ` (2)`, etc. so existing files are never silently overwritten.

## 6. Memory, Disk & Performance Management

- [x] **Direct-to-Disk Streaming:** Media streams directly to disk via `yt-dlp`/`FFmpeg` — never buffered in Python memory.
- [x] **Bounded In-Memory State:** `MAX_HISTORY_RECORDS = 200`, `MAX_DIAGNOSTIC_CHARS = 8192`, `_YtdlpLogger(max_lines=120)`, and subscriber queues capped at `maxsize=256`.
- [x] **Temp File Hygiene:** Each job downloads and converts inside an isolated `<output_dir>/.ytdl_tmp_<job_id[:8]>` directory (allowing instant atomic rename on the same volume) and cleans it up unconditionally in a `finally:` block.
- [x] **Throttled SSE Progress Broadcasts:** Progress emissions are throttled (`PROGRESS_THROTTLE_SECONDS = 0.15`) while state transitions emit immediately via `loop.call_soon_threadsafe`.

## 7. Cross-Platform Compatibility & Packaging

- [x] **OS-Agnostic Path Handling:** Strict `pathlib.Path` usage across all modules; Windows drive-root (`__DRIVES__`) and POSIX `/` both supported in `browse_directory()`.
- [x] **UTF-8 Everywhere:** Explicit `encoding="utf-8"` on config persistence, log files, and subprocess text decoding.
- [x] **Cross-Platform "Reveal in Folder":** Safe `shell=False` dispatch for macOS (`open -R`), Windows (`explorer /select,`), and Linux (`xdg-open`).
- [x] **Reproducible Python Environment:** `requirements.txt`, `README.md`, `.gitignore`, and `run.py` verified on Python 3.9.6 inside `.venv`.

## 8. Finalized Stack-Specific System Criteria (Phase 2 Locked)

- [x] **Runtime & Entry Point:** `python run.py` binds `127.0.0.1:8765` (with auto-port increment, `--host`, `--port`, `--no-browser`, `--reload`).
- [x] **Batch & Playlist Engine:** Multi-line batch URLs + fast `extract_flat="in_playlist"` playlist expansion into individual tracked jobs; fixed during audit to use `ydl.process_ie_result(info, download=True)` so single-video downloads avoid double-fetching metadata.
- [x] **Automated Verification Suite:** 36/36 tests passing in `tests/` (`test_paths.py`, `test_dependencies.py`, `test_job_manager.py`, `test_api.py`).

---

## Audit Sign-Off (Phase 3)

| Section | Status | Notes |
| :--- | :--- | :--- |
| 1. Backend Architecture & Modularity | **PASS** | Clean 4-layer FastAPI + service layout, Python 3.9+ compatible |
| 2. `yt-dlp` & `FFmpeg` Dependency Handling | **PASS** | Verified live MP3 320 kbps + ID3 + cover art via `imageio-ffmpeg` alias |
| 3. Subprocess, Network & Execution Safety | **PASS** | Fixed during audit: added explicit `shell=False` to all `Popen` calls |
| 4. Error & Exception Catching | **PASS** | Typed exceptions, plain-language error translator, rotating UTF-8 logs |
| 5. File Path Sanitization & Integrity | **PASS** | Traversal, Windows reserved names, UTF-8 byte cap, disk space & collisions tested |
| 6. Memory, Disk & Performance | **PASS** | Isolated per-job temp dirs, bounded buffers, 150ms throttled SSE |
| 7. Cross-Platform Compatibility | **PASS** | `pathlib`, UTF-8, Windows drives + POSIX browse, cross-OS reveal |
| 8. Stack-Specific System Criteria | **PASS** | Fixed during audit: avoided double extraction via `process_ie_result`; 36/36 `pytest` passing |

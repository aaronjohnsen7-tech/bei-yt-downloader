# Bei YT Downloader — Local Media Downloader & MP3 Audio Converter

A clean, cross-platform local web application for downloading videos and extracting high-quality MP3 audio (with automatic ID3 tags and embedded cover art) from YouTube and hundreds of `yt-dlp`-supported media URLs.

---

## Features

- **Audio & Video Modes:** Extract MP3 audio (`128` / `192` / `256` / `320 kbps`) or download video (`Best`, `4K / 2160p`, `1080p`, `720p`, `480p`) in `MP4` or `MKV`.
- **Automatic ID3 Metadata & Cover Art:** Embeds title, artist, release metadata, and JPEG album artwork into MP3 files via `FFmpeg`, `mutagen`, and `Pillow`.
- **Single URL, Multi-Line Batch & Playlist Support:** Paste one link, a playlist URL, or multiple URLs at once. Use **Inspect Preview** to view metadata and choose specific tracks from a playlist before queuing.
- **Real-Time Live Progress (SSE):** Tracks every job through `Queued → Fetching → Downloading → Converting → Completed` with speed, ETA, transfer size, cancellation, retry, and expandable error diagnostics.
- **Cross-Platform Folder Browser:** Pick any custom output directory directly inside the web UI (supports macOS, Windows drives, and Linux paths), create subfolders, and persist preferences across sessions.
- **Smart Multi-Tier FFmpeg Detection:** Automatically locates `FFmpeg` in order:
  1. Local project `bin/` folder (`./bin/ffmpeg` or `./bin/ffmpeg.exe`)
  2. System `PATH` (`ffmpeg`)
  3. Bundled Python fallback (`imageio-ffmpeg`, installed automatically via `requirements.txt`)
- **Local-First Security:** Binds strictly to `127.0.0.1` by default, executes all system helpers with `shell=False`, sanitizes cross-platform filenames, blocks path traversal, and isolates per-job temp files cleanly.

---

## Prerequisites

- **Python 3.10+** (recommended — Python 3.9 pins `yt-dlp` to legacy `2025.10.14`, which YouTube now blocks with HTTP 403 / reload errors)
- **JavaScript Runtime for YouTube** (**Deno** recommended, or Node.js / Bun) — required by modern `yt-dlp` to solve YouTube's player challenges:
  - **macOS / Linux:** `curl -fsSL https://deno.land/install.sh | sh` (or `brew install deno`)
  - **Windows (PowerShell):** `irm https://deno.land/install.ps1 | iex`
- **FFmpeg** (optional if using the bundled `imageio-ffmpeg` fallback included in `requirements.txt`, though installing system FFmpeg is recommended for `ffprobe` support):
  - **macOS:** `brew install ffmpeg`
  - **Windows:** `winget install Gyan.FFmpeg`
  - **Linux (Ubuntu/Debian):** `sudo apt update && sudo apt install -y ffmpeg`

---

## Installation & Setup

1. **Create and activate a virtual environment:**

   **macOS / Linux:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

   **Windows (PowerShell):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

2. **Install Python dependencies:**
   ```bash
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

---

## Running the Application

Start the local server and open the web interface automatically:

```bash
python run.py
```

By default, the app starts on `http://127.0.0.1:8765` (if busy, it automatically selects the next available port).

### CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--port <int>` | `8765` | Preferred TCP port |
| `--host <addr>` | `127.0.0.1` | Bind interface (keep `127.0.0.1` for local-only security) |
| `--no-browser` | `false` | Start server without opening the browser tab automatically |
| `--reload` | `false` | Enable Uvicorn auto-reload for development |

---

## Running Automated Tests

```bash
pytest -v
```

---

## Building Portable Executables (Windows / macOS / Linux)

Native executables are OS-specific (`.exe` on Windows, native binaries on macOS and Linux), so PyInstaller compiles for the current host OS. Each portable build bundles Python, FastAPI, `yt-dlp[default]`, `FFmpeg`, `Deno`, and the web UI into a single self-contained file and stores settings next to itself in `bei_yt_downloader_data/`.

### Build Locally on Your Current OS
```bash
pip install pyinstaller
python build_portable.py
```
- **Windows:** creates `dist/Bei-YT-Downloader-Portable.exe`
- **macOS:** creates `dist/Bei-YT-Downloader-Portable`
- **Linux:** creates `dist/Bei-YT-Downloader-Portable`

### Build All 3 Platforms Automatically (Windows `.exe` + macOS + Linux)
Push this repo to GitHub and trigger the included workflow **`.github/workflows/build-portable.yml`** (manually via **Actions → Run workflow**, or automatically on a `v*` tag). It compiles and uploads ready-to-download portable binaries for Windows (`Bei-YT-Downloader-Portable-Windows-x64.exe`), macOS (`Bei-YT-Downloader-Portable-macOS-arm64`), and Linux (`Bei-YT-Downloader-Portable-Linux-x64`).

---

## Project Structure

```text
YT Downloader/
├── DESIGN_AUDIT.md          # UI/UX audit checklist
├── SYSTEM_AUDIT.md          # Backend & reliability audit checklist
├── README.md                # Setup & usage documentation
├── requirements.txt         # Python dependency manifest
├── run.py                   # Single-command launcher
├── bin/                     # Optional local FFmpeg drop-in folder
├── app/
│   ├── main.py              # FastAPI app factory & lifespan hooks
│   ├── api/routes.py        # REST & SSE endpoints
│   ├── core/                # Config, dependency checks, error mapping, path safety
│   ├── models/schemas.py    # Pydantic v2 schemas & enums
│   ├── services/            # yt-dlp/FFmpeg media engine & bounded job manager
│   └── static/              # Self-contained HTML5, CSS, and ES6 JS frontend
└── tests/                   # Automated pytest verification suite
```

---

## Troubleshooting

- **YouTube download returns HTTP 403 or extractor errors:** YouTube changes its APIs frequently; update `yt-dlp` via `pip install -U yt-dlp` and restart `python run.py`.
- **FFmpeg warning banner appears:** Install system FFmpeg using the command shown in the banner, or place an `ffmpeg` binary inside `./bin/`, then refresh the page.
- **Application logs:** Rotating UTF-8 diagnostic logs are stored at `.app_data/app.log`, and user settings persist in `.app_data/settings.json`.

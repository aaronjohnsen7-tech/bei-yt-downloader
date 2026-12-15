# Bei YT Downloader

Download YouTube videos and extract high-quality MP3 audio (with automatic ID3 tags and embedded cover art) — **completely portable, with zero installation required.**

---

## Download

Pick the build for your computer:

| Platform | Download | Notes |
| :--- | :--- | :--- |
| **Windows (64-bit)** | [**Bei-YT-Downloader-Portable-Windows-x64.exe**](https://github.com/aaronjohnsen7-tech/bei-yt-downloader/releases/latest/download/Bei-YT-Downloader-Portable-Windows-x64.exe) | Direct `.exe` — double-click to run |
| **macOS (Apple Silicon)** | [**Bei-YT-Downloader-Portable-macOS-arm64.zip**](https://github.com/aaronjohnsen7-tech/bei-yt-downloader/releases/latest/download/Bei-YT-Downloader-Portable-macOS-arm64.zip) | Unzip and run |
| **Linux (64-bit)** | [**Bei-YT-Downloader-Portable-Linux-x64.zip**](https://github.com/aaronjohnsen7-tech/bei-yt-downloader/releases/latest/download/Bei-YT-Downloader-Portable-Linux-x64.zip) | Unzip and run |

👉 [**View all releases**](https://github.com/aaronjohnsen7-tech/bei-yt-downloader/releases/latest)

---

## How to Run

When you start **Bei YT Downloader**, a local web interface opens automatically in your default browser at `http://127.0.0.1:8765`. Keep the console window open while downloading, and press `Ctrl+C` (or close the window) when finished.

### Windows
1. Download `Bei-YT-Downloader-Portable-Windows-x64.exe`.
2. Double-click it to launch.
3. If Windows SmartScreen shows *"Windows protected your PC"*, click **More info** → **Run anyway**.

### macOS (Apple Silicon)
1. Download `Bei-YT-Downloader-Portable-macOS-arm64.zip` and double-click to unzip it.
2. Right-click `Bei-YT-Downloader-Portable-macOS-arm64` → **Open** (or run `xattr -cr Bei-YT-Downloader-Portable-macOS-arm64` in Terminal if macOS blocks an unidentified app), then double-click to launch.

### Linux (x64)
1. Download and extract `Bei-YT-Downloader-Portable-Linux-x64.zip`.
2. Run it in Terminal:
   ```bash
   ./Bei-YT-Downloader-Portable-Linux-x64
   ```

---

## Features

- **MP3 Audio & HD/4K Video:** Extract MP3 audio (`128` / `192` / `256` / `320 kbps`) or download video (`Best`, `4K / 2160p`, `1080p`, `720p`, `480p`) in `MP4` or `MKV`.
- **Automatic ID3 Tags & Cover Art:** Embeds title, artist, metadata, and album artwork directly into MP3 files.
- **Single Links, Playlists & Batches:** Paste one link, multiple URLs (one per line), or a playlist URL — use **Inspect Preview** to pick specific tracks before downloading.
- **Built-In Folder Picker & Live Queue:** Choose any save folder in the UI with real-time progress, speed, ETA, cancel, and retry controls.
- **All-in-One Portable Bundle:** `FFmpeg`, `Deno`, and `yt-dlp` are already bundled inside — nothing extra to install.

---

## Troubleshooting

- **YouTube asks to confirm you're not a bot / sign-in verification:**
  1. In the app under **YouTube Cookies (Optional)**, select **Firefox** (recommended on Windows if you are signed into YouTube in Firefox), **or**
  2. Export a Netscape `cookies.txt` file from your browser while signed into YouTube and click **Import cookies.txt** (or place `cookies.txt` in the same folder next to the executable).
- **Where settings and logs are saved:** A `bei_yt_downloader_data/` folder is created automatically next to the executable to store your preferences (`settings.json`) and logs (`app.log`).

#!/usr/bin/env python3
"""Cross-platform portable executable builder powered by PyInstaller.

Bundles:
  - Python runtime + FastAPI + Uvicorn + yt-dlp + yt-dlp-ejs + mutagen + Pillow + certifi
  - Self-contained web frontend (`app/static`)
  - FFmpeg binary (from local `bin/`, system PATH, or `imageio-ffmpeg`)
  - Deno JS runtime (from local `bin/`, `~/.deno/bin`, or system PATH)

Produces:
  - Windows : dist/Bei-YT-Downloader-Portable.exe
  - macOS   : dist/Bei-YT-Downloader-Portable
  - Linux   : dist/Bei-YT-Downloader-Portable

Note: PyInstaller produces native binaries for the host OS. To build a Windows `.exe`
from macOS/Linux, either run this script on Windows or trigger `.github/workflows/build-portable.yml`.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from app.core.dependencies import resolve_ffmpeg, resolve_js_runtime

PROJECT_ROOT = Path(__file__).resolve().parent


def _copy_executable(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    if platform.system().lower() != "windows":
        mode = dst.stat().st_mode
        dst.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a standalone portable Bei YT Downloader executable.")
    parser.add_argument(
        "--name",
        default="Bei-YT-Downloader-Portable",
        help="Base output executable name (default: Bei-YT-Downloader-Portable).",
    )
    parser.add_argument(
        "--onedir",
        action="store_true",
        help="Build a portable folder instead of a single-file executable (faster startup).",
    )
    args = parser.parse_args()

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed. Run: pip install pyinstaller", file=sys.stderr)
        return 1

    is_win = platform.system().lower() == "windows"
    sep = ";" if is_win else ":"
    exe_ext = ".exe" if is_win else ""

    ffmpeg_info = resolve_ffmpeg()
    js_info = resolve_js_runtime()

    if not ffmpeg_info.available or not ffmpeg_info.ffmpeg_path:
        print("ERROR: FFmpeg binary not found. Install FFmpeg or `imageio-ffmpeg` before building.", file=sys.stderr)
        return 1

    staging_dir = Path(tempfile.mkdtemp(prefix="bei_yt_downloader_build_stage_"))
    staged_bin = staging_dir / "bin"
    staged_bin.mkdir(parents=True, exist_ok=True)

    try:
        # Stage FFmpeg as canonical `ffmpeg` / `ffmpeg.exe`
        ffmpeg_src = Path(ffmpeg_info.ffmpeg_path)
        ffmpeg_dst = staged_bin / f"ffmpeg{exe_ext}"
        _copy_executable(ffmpeg_src, ffmpeg_dst)
        print(f"[stage] FFmpeg : {ffmpeg_src} -> bin/{ffmpeg_dst.name}")

        # Stage sibling ffprobe if present
        probe_src = ffmpeg_src.parent / f"ffprobe{exe_ext}"
        if probe_src.exists() and probe_src.is_file():
            probe_dst = staged_bin / f"ffprobe{exe_ext}"
            _copy_executable(probe_src, probe_dst)
            print(f"[stage] ffprobe: {probe_src} -> bin/{probe_dst.name}")

        # Stage Deno (or detected JS runtime) if available
        if js_info.available and js_info.path and js_info.name:
            js_src = Path(js_info.path)
            js_bin_name = "qjs" if js_info.name == "quickjs" else js_info.name
            js_dst = staged_bin / f"{js_bin_name}{exe_ext}"
            _copy_executable(js_src, js_dst)
            print(f"[stage] JS     : {js_src} -> bin/{js_dst.name}")
        else:
            print("[warn]  No JS runtime (Deno/Node) found; YouTube downloads will require Deno on the target machine.")

        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--onedir" if args.onedir else "--onefile",
            "--name",
            args.name,
            "--add-data",
            f"{PROJECT_ROOT / 'app' / 'static'}{sep}app/static",
            "--add-binary",
            f"{ffmpeg_dst}{sep}bin",
            "--collect-data",
            "certifi",
            "--collect-all",
            "yt_dlp_ejs",
            "--collect-submodules",
            "yt_dlp",
            "--collect-submodules",
            "uvicorn",
            "--collect-submodules",
            "starlette",
            "--collect-submodules",
            "fastapi",
            "--collect-submodules",
            "mutagen",
            "--collect-submodules",
            "Cryptodome",
            "--hidden-import",
            "uvicorn.logging",
            "--hidden-import",
            "uvicorn.loops.auto",
            "--hidden-import",
            "uvicorn.protocols.http.auto",
            "--hidden-import",
            "uvicorn.protocols.websockets.auto",
            "--hidden-import",
            "uvicorn.lifespan.on",
            str(PROJECT_ROOT / "run.py"),
        ]

        if (staged_bin / f"ffprobe{exe_ext}").exists():
            cmd.extend(["--add-binary", f"{staged_bin / f'ffprobe{exe_ext}'}{sep}bin"])

        for js_file in staged_bin.iterdir():
            if js_file.name not in (f"ffmpeg{exe_ext}", f"ffprobe{exe_ext}"):
                cmd.extend(["--add-binary", f"{js_file}{sep}bin"])

        print("\n[build] Running PyInstaller...")
        result = subprocess.run(cmd, cwd=str(PROJECT_ROOT), shell=False, check=False)
        if result.returncode != 0:
            return result.returncode

        artifact = PROJECT_ROOT / "dist" / (args.name if args.onedir else f"{args.name}{exe_ext}")
        if artifact.exists():
            size_mb = (
                sum(p.stat().st_size for p in artifact.rglob("*") if p.is_file())
                if artifact.is_dir()
                else artifact.stat().st_size
            ) / (1024 * 1024)
            print(f"\n[done] Portable build created: {artifact} ({size_mb:.1f} MB)")
        return 0
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

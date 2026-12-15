#!/usr/bin/env python3
"""Assemble a self-contained, zero-install Windows x64 portable ZIP from macOS/Linux.

Bundles:
  - Official Python Windows x64 embeddable runtime
  - Windows x64 (`win_amd64`) wheels for all runtime dependencies via `uv`
  - Windows `ffmpeg.exe` (extracted from `imageio-ffmpeg`'s Windows wheel)
  - Windows `deno.exe` (official Deno x86_64 Windows release)
  - Bei YT Downloader application (`run.py`, `app/`) and `Bei-YT-Downloader.bat` launcher

Produces:
  - dist/Bei-YT-Downloader-Portable-Windows-x64.zip
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import List

PROJECT_ROOT = Path(__file__).resolve().parent

DEFAULT_PYTHON_VERSION = "3.12.10"
DEFAULT_DENO_URL = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"
ARCHIVE_ROOT_NAME = "Bei-YT-Downloader-Portable-Windows-x64"
DEFAULT_OUTPUT_ZIP = PROJECT_ROOT / "dist" / f"{ARCHIVE_ROOT_NAME}.zip"

LAUNCHER_BAT = (
    "@echo off\r\n"
    "setlocal\r\n"
    "chcp 65001 >nul 2>&1\r\n"
    "title Bei YT Downloader - Local Media Downloader ^& Audio Converter\r\n"
    "\r\n"
    'set "APP_DIR=%~dp0"\r\n'
    'set "PYTHON_EXE=%APP_DIR%python\\python.exe"\r\n'
    'set "PYTHONUTF8=1"\r\n'
    'set "PYTHONNOUSERSITE=1"\r\n'
    'set "PATH=%APP_DIR%bin;%APP_DIR%python;%PATH%"\r\n'
    "\r\n"
    'if not exist "%PYTHON_EXE%" (\r\n'
    "    echo [ERROR] Bundled Python runtime not found at:\r\n"
    "    echo   %PYTHON_EXE%\r\n"
    "    echo Make sure you extracted the entire ZIP archive before running Bei-YT-Downloader.bat.\r\n"
    "    pause\r\n"
    "    exit /b 1\r\n"
    ")\r\n"
    "\r\n"
    'cd /d "%APP_DIR%"\r\n'
    '"%PYTHON_EXE%" "%APP_DIR%run.py" %*\r\n'
    'set "EXIT_CODE=%ERRORLEVEL%"\r\n'
    "\r\n"
    'if not "%EXIT_CODE%"=="0" (\r\n'
    "    echo.\r\n"
    "    echo Bei YT Downloader exited with error code %EXIT_CODE%.\r\n"
    "    pause\r\n"
    ")\r\n"
    "exit /b %EXIT_CODE%\r\n"
)

README_WINDOWS_TXT = (
    "Bei YT Downloader - Portable Windows x64 Edition\r\n"
    "================================================\r\n"
    "\r\n"
    "How to Run:\r\n"
    "1. Extract the ENTIRE ZIP archive to a folder (do not run from inside the ZIP preview).\r\n"
    "2. Double-click Bei-YT-Downloader.bat.\r\n"
    "3. Your browser will open http://127.0.0.1:8765 automatically.\r\n"
    "   (Press Ctrl+C in the console window or close the window to stop the server.)\r\n"
    "\r\n"
    "Included Components:\r\n"
    "- python\\     : Self-contained Windows x64 Python runtime & dependencies\r\n"
    "- bin\\        : Bundled ffmpeg.exe and deno.exe\r\n"
    "- app\\        : Bei YT Downloader server & web interface\r\n"
    "\r\n"
    "Data & Logs:\r\n"
    "Settings and diagnostic logs are stored alongside the app in .app_data\\.\r\n"
    "\r\n"
    "Troubleshooting YouTube Verification:\r\n"
    "If YouTube requests sign-in verification (\"not a bot\") on your network:\r\n"
    "1. In the Bei YT Downloader web UI under \"YouTube Cookies (Optional)\":\r\n"
    "   - Select \"Firefox\" if you are signed into YouTube in Firefox, OR\r\n"
    "   - Export a Netscape cookies.txt file from your browser and click \"Import cookies.txt\".\r\n"
    "2. Alternatively, place a cookies.txt file directly in this folder next to Bei-YT-Downloader.bat.\r\n"
)


def _require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required tool '{name}' was not found on PATH.")
    return path


def _run(cmd: List[str], *, desc: str) -> None:
    print(f"[run] {desc}...")
    completed = subprocess.run(cmd, cwd=str(PROJECT_ROOT), shell=False, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"{desc} failed with exit code {completed.returncode}.")


def _download_file(curl_bin: str, url: str, dest: Path, desc: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run([curl_bin, "-fsSL", "-o", str(dest), url], desc=f"Downloading {desc}")


def _read_runtime_requirements(req_path: Path) -> List[str]:
    if not req_path.exists():
        raise FileNotFoundError(f"Requirements file not found: {req_path}")
    reqs: List[str] = []
    for raw_line in req_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        lowered = line.lower()
        if lowered.startswith("pytest") or lowered.startswith("imageio-ffmpeg"):
            continue
        reqs.append(line)
    if not reqs:
        raise RuntimeError("No runtime requirements remained after filtering.")
    return reqs


def _stage_embeddable_python(
    curl_bin: str, python_version: str, temp_dir: Path, python_dir: Path
) -> str:
    """Download and configure Windows x64 embeddable Python; return major.minor string."""
    parts = python_version.split(".")
    if len(parts) < 2:
        raise ValueError(f"Invalid --python-version '{python_version}' (expected e.g. 3.12.10)")
    py_major_minor = f"{parts[0]}.{parts[1]}"

    embed_url = f"https://www.python.org/ftp/python/{python_version}/python-{python_version}-embed-amd64.zip"
    embed_zip = temp_dir / f"python-{python_version}-embed-amd64.zip"
    _download_file(curl_bin, embed_url, embed_zip, f"Python {python_version} embeddable (amd64)")

    python_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(embed_zip, "r") as zf:
        zf.extractall(python_dir)

    pth_files = sorted(python_dir.glob("python*._pth"))
    if not pth_files:
        raise RuntimeError(f"Could not find python*._pth in extracted embeddable archive at {python_dir}")
    pth_file = pth_files[0]

    py_zips = sorted(python_dir.glob("python*.zip"))
    if not py_zips:
        raise RuntimeError(f"Could not find python*.zip in extracted embeddable archive at {python_dir}")
    py_zip_name = py_zips[0].name

    pth_content = (
        f"{py_zip_name}\r\n"
        ".\r\n"
        "Lib\\site-packages\r\n"
        "..\r\n"
        "import site\r\n"
    )
    pth_file.write_bytes(pth_content.encode("utf-8"))
    print(f"[stage] Configured {pth_file.name} with site-packages and parent path")
    return py_major_minor


def _install_windows_packages(
    uv_bin: str,
    requirements: List[str],
    site_packages: Path,
    py_major_minor: str,
    python_dir: Path,
) -> None:
    site_packages.mkdir(parents=True, exist_ok=True)
    cmd = [
        uv_bin,
        "pip",
        "install",
        "--target",
        str(site_packages),
        "--python-platform",
        "x86_64-pc-windows-msvc",
        "--python-version",
        py_major_minor,
        "--only-binary",
        ":all:",
        *requirements,
    ]
    _run(cmd, desc="Installing Windows x64 wheels via uv")

    # Clean bytecode caches so the bundle stays lean and clean
    for cache_dir in list(site_packages.rglob("__pycache__")):
        if cache_dir.is_dir():
            shutil.rmtree(cache_dir, ignore_errors=True)
    for pyc_file in list(site_packages.rglob("*.pyc")) + list(site_packages.rglob("*.pyo")):
        pyc_file.unlink(missing_ok=True)

    # Guardrail: ensure no macOS/Linux native libraries slipped in
    non_win = [
        p
        for p in python_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in (".so", ".dylib")
    ]
    if non_win:
        sample = ", ".join(str(p.relative_to(python_dir)) for p in non_win[:5])
        raise RuntimeError(f"Non-Windows native binaries found in python/: {sample}")


def _stage_windows_ffmpeg(
    uv_bin: str, temp_dir: Path, bin_dir: Path, py_major_minor: str
) -> None:
    tmp_ffmpeg_dir = temp_dir / "imageio_ffmpeg_win"
    tmp_ffmpeg_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        uv_bin,
        "pip",
        "install",
        "--target",
        str(tmp_ffmpeg_dir),
        "--python-platform",
        "x86_64-pc-windows-msvc",
        "--python-version",
        py_major_minor,
        "--only-binary",
        ":all:",
        "imageio-ffmpeg>=0.5.1",
    ]
    _run(cmd, desc="Downloading Windows ffmpeg.exe via imageio-ffmpeg wheel")

    binaries_dir = tmp_ffmpeg_dir / "imageio_ffmpeg" / "binaries"
    candidates = sorted(binaries_dir.glob("ffmpeg-win-x86_64-*.exe"))
    if not candidates:
        candidates = sorted(binaries_dir.glob("ffmpeg*.exe"))
    if not candidates:
        candidates = sorted(tmp_ffmpeg_dir.rglob("*.exe"))
    if not candidates:
        raise RuntimeError(f"No ffmpeg*.exe binary found inside {tmp_ffmpeg_dir}")

    bin_dir.mkdir(parents=True, exist_ok=True)
    dest = bin_dir / "ffmpeg.exe"
    shutil.copy2(candidates[0], dest)
    print(f"[stage] FFmpeg : {candidates[0].name} -> bin/ffmpeg.exe")


def _stage_windows_deno(curl_bin: str, deno_url: str, temp_dir: Path, bin_dir: Path) -> None:
    deno_zip = temp_dir / "deno-x86_64-pc-windows-msvc.zip"
    _download_file(curl_bin, deno_url, deno_zip, "Deno Windows x64")

    bin_dir.mkdir(parents=True, exist_ok=True)
    extracted = False
    with zipfile.ZipFile(deno_zip, "r") as zf:
        for member in zf.infolist():
            if Path(member.filename).name.lower() == "deno.exe" and not member.is_dir():
                dest = bin_dir / "deno.exe"
                with zf.open(member, "r") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted = True
                break
    if not extracted:
        raise RuntimeError("deno.exe was not found inside the downloaded Deno Windows ZIP.")
    print("[stage] Deno   : deno.exe -> bin/deno.exe")


def _copy_app_files(bundle_dir: Path) -> None:
    shutil.copy2(PROJECT_ROOT / "run.py", bundle_dir / "run.py")
    shutil.copytree(
        PROJECT_ROOT / "app",
        bundle_dir / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store"),
    )
    print("[stage] Copied run.py and app/")


def _write_windows_launchers(bundle_dir: Path) -> None:
    (bundle_dir / "Bei-YT-Downloader.bat").write_bytes(LAUNCHER_BAT.encode("utf-8"))
    (bundle_dir / "README-WINDOWS.txt").write_bytes(README_WINDOWS_TXT.encode("utf-8"))
    print("[stage] Wrote Bei-YT-Downloader.bat and README-WINDOWS.txt")


def _create_zip_archive(bundle_dir: Path, output_zip: Path) -> int:
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    with zipfile.ZipFile(
        output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as zf:
        for path in sorted(bundle_dir.rglob("*")):
            if path.is_file():
                arcname = f"{ARCHIVE_ROOT_NAME}/{path.relative_to(bundle_dir).as_posix()}"
                zf.write(path, arcname=arcname)
                file_count += 1
    return file_count


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Assemble a portable Windows x64 ZIP bundle for Bei YT Downloader."
    )
    parser.add_argument(
        "--python-version",
        default=DEFAULT_PYTHON_VERSION,
        help=f"Windows embeddable Python version (default: {DEFAULT_PYTHON_VERSION}).",
    )
    parser.add_argument(
        "--deno-url",
        default=DEFAULT_DENO_URL,
        help="URL to deno-x86_64-pc-windows-msvc.zip.",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_ZIP),
        help=f"Output ZIP path (default: {DEFAULT_OUTPUT_ZIP}).",
    )
    args = parser.parse_args()

    uv_bin = _require_tool("uv")
    curl_bin = _require_tool("curl")
    output_zip = Path(args.output).resolve()

    requirements = _read_runtime_requirements(PROJECT_ROOT / "requirements.txt")
    staging_dir = Path(tempfile.mkdtemp(prefix="bei_yt_downloader_win_zip_"))
    bundle_dir = staging_dir / ARCHIVE_ROOT_NAME
    bundle_dir.mkdir(parents=True, exist_ok=True)

    try:
        python_dir = bundle_dir / "python"
        bin_dir = bundle_dir / "bin"
        site_packages = python_dir / "Lib" / "site-packages"

        py_major_minor = _stage_embeddable_python(
            curl_bin, args.python_version, staging_dir, python_dir
        )
        _install_windows_packages(
            uv_bin, requirements, site_packages, py_major_minor, python_dir
        )
        _stage_windows_ffmpeg(uv_bin, staging_dir, bin_dir, py_major_minor)
        _stage_windows_deno(curl_bin, args.deno_url, staging_dir, bin_dir)
        _copy_app_files(bundle_dir)
        _write_windows_launchers(bundle_dir)

        print(f"[zip] Creating {output_zip}...")
        file_count = _create_zip_archive(bundle_dir, output_zip)
        size_mb = output_zip.stat().st_size / (1024 * 1024)
        print(f"[done] Created {output_zip} ({file_count} files, {size_mb:.1f} MB)")
        return 0
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

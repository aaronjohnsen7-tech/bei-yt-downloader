"""Dependency detection for yt-dlp, FFmpeg (multi-tier fallback), mutagen, and Pillow."""

from __future__ import annotations

import importlib.util
import logging
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

from app import __version__
from app.core.config import PROJECT_ROOT, is_frozen
from app.models.schemas import FFmpegSource, HealthResponse

logger = logging.getLogger(__name__)

INSTALL_INSTRUCTIONS: Dict[str, str] = {
    "macos": "brew install ffmpeg",
    "windows": "winget install Gyan.FFmpeg",
    "linux": "sudo apt update && sudo apt install -y ffmpeg",
}


@dataclass(frozen=True)
class FFmpegResolution:
    available: bool
    source: FFmpegSource
    ffmpeg_path: Optional[str]
    ffprobe_available: bool
    version: Optional[str]


@dataclass(frozen=True)
class JsRuntimeResolution:
    available: bool
    name: Optional[str]
    path: Optional[str]


def _candidate_bin_dirs(local_bin_dir: Optional[Path] = None) -> list:
    if local_bin_dir is not None:
        return [local_bin_dir]
    dirs = []
    if is_frozen():
        dirs.append(Path(sys.executable).resolve().parent / "bin")
    dirs.append(PROJECT_ROOT / "bin")
    return dirs


def resolve_js_runtime(local_bin_dir: Optional[Path] = None) -> JsRuntimeResolution:
    """Detect a supported JS runtime (`deno`, `node`, `bun`, `qjs`) needed by modern yt-dlp for YouTube."""
    bin_dirs = _candidate_bin_dirs(local_bin_dir)
    home = Path.home()
    is_win = platform.system().lower() == "windows"
    ext = ".exe" if is_win else ""

    candidates = [
        (
            "deno",
            [d / f"deno{ext}" for d in bin_dirs]
            + [Path(sys.executable).parent / f"deno{ext}", home / ".deno" / "bin" / f"deno{ext}"],
        ),
        (
            "node",
            [d / f"node{ext}" for d in bin_dirs]
            + [Path("/opt/homebrew/bin/node"), Path("/usr/local/bin/node")],
        ),
        (
            "bun",
            [d / f"bun{ext}" for d in bin_dirs] + [home / ".bun" / "bin" / f"bun{ext}"],
        ),
        ("quickjs", [d / f"qjs{ext}" for d in bin_dirs]),
    ]

    for runtime_name, explicit_paths in candidates:
        for path in explicit_paths:
            if path.exists() and path.is_file():
                return JsRuntimeResolution(available=True, name=runtime_name, path=str(path.resolve()))
        which_name = "qjs" if runtime_name == "quickjs" else runtime_name
        found = shutil.which(which_name)
        if found:
            return JsRuntimeResolution(available=True, name=runtime_name, path=found)

    return JsRuntimeResolution(available=False, name=None, path=None)


def _probe_ffmpeg_version(binary_path: str) -> Optional[str]:
    """Run `[binary_path, '-version']` safely (`shell=False`) and parse the first version line."""
    try:
        completed = subprocess.run(
            [binary_path, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            shell=False,
            check=False,
        )
        output = (completed.stdout or completed.stderr or "").strip()
        if not output:
            return None
        first_line = output.splitlines()[0].strip()
        return first_line[:120]
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Failed to probe FFmpeg version at %s: %s", binary_path, exc)
        return None


def _has_ffprobe_for(ffmpeg_path: str) -> bool:
    ffmpeg_file = Path(ffmpeg_path)
    probe_name = "ffprobe.exe" if platform.system().lower() == "windows" else "ffprobe"
    sibling = ffmpeg_file.parent / probe_name
    if sibling.exists() and sibling.is_file():
        return True
    return shutil.which("ffprobe") is not None


def resolve_ffmpeg(local_bin_dir: Optional[Path] = None) -> FFmpegResolution:
    """Resolve FFmpeg in deterministic priority order:

    1. Local project `bin/` directory (`./bin/ffmpeg` or `./bin/ffmpeg.exe`)
    2. System `PATH` via `shutil.which("ffmpeg")`
    3. Bundled Python fallback via `imageio-ffmpeg`
    """
    bin_dirs = _candidate_bin_dirs(local_bin_dir)
    exe_names = ("ffmpeg.exe", "ffmpeg") if platform.system().lower() == "windows" else ("ffmpeg", "ffmpeg.exe")

    # Tier 1: Local project / bundled bin/ directory
    for bin_dir in bin_dirs:
        for name in exe_names:
            candidate = bin_dir / name
            if candidate.exists() and candidate.is_file():
                version = _probe_ffmpeg_version(str(candidate))
                if version is not None:
                    return FFmpegResolution(
                        available=True,
                        source=FFmpegSource.LOCAL_BIN,
                        ffmpeg_path=str(candidate.resolve()),
                        ffprobe_available=_has_ffprobe_for(str(candidate)),
                        version=version,
                    )

    # Tier 2: System PATH
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        version = _probe_ffmpeg_version(system_ffmpeg)
        return FFmpegResolution(
            available=True,
            source=FFmpegSource.SYSTEM,
            ffmpeg_path=system_ffmpeg,
            ffprobe_available=_has_ffprobe_for(system_ffmpeg),
            version=version,
        )

    # Tier 3: imageio-ffmpeg fallback package
    try:
        import imageio_ffmpeg  # type: ignore

        bundled_exe = imageio_ffmpeg.get_ffmpeg_exe()
        if bundled_exe and Path(bundled_exe).exists():
            version = _probe_ffmpeg_version(bundled_exe)
            return FFmpegResolution(
                available=True,
                source=FFmpegSource.IMAGEIO_FFMPEG,
                ffmpeg_path=str(Path(bundled_exe).resolve()),
                ffprobe_available=_has_ffprobe_for(bundled_exe),
                version=version,
            )
    except Exception as exc:
        logger.debug("imageio-ffmpeg fallback not available: %s", exc)

    return FFmpegResolution(
        available=False,
        source=FFmpegSource.MISSING,
        ffmpeg_path=None,
        ffprobe_available=False,
        version=None,
    )


def get_ytdlp_version() -> Optional[str]:
    """Return installed `yt-dlp` version string or None if not importable."""
    try:
        import yt_dlp  # type: ignore

        return getattr(yt_dlp.version, "__version__", "unknown")
    except Exception:
        return None


def _module_available(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def build_health_report(local_bin_dir: Optional[Path] = None) -> HealthResponse:
    """Compile full startup/runtime dependency status report."""
    ffmpeg_info = resolve_ffmpeg(local_bin_dir=local_bin_dir)
    js_info = resolve_js_runtime(local_bin_dir=local_bin_dir)
    ytdlp_version = get_ytdlp_version()
    py_supported = sys.version_info >= (3, 10)

    os_label = platform.system()
    if os_label == "Darwin":
        os_label = "macOS"

    yt_warning: Optional[str] = None
    if not py_supported and not js_info.available:
        yt_warning = (
            "YouTube downloads require Python 3.10+ (for current yt-dlp) and a JS runtime such as Deno or Node.js. "
            "Python 3.9 is pinned to legacy yt-dlp 2025.10.14, which YouTube frequently blocks with HTTP 403 / reload errors."
        )
    elif not py_supported:
        yt_warning = (
            "Python 3.9 is pinned to legacy yt-dlp 2025.10.14. Upgrade to Python 3.10+ and reinstall requirements "
            "for reliable YouTube downloads."
        )
    elif not js_info.available:
        yt_warning = (
            "No JavaScript runtime (Deno, Node.js, or Bun) was detected. Modern YouTube downloads in yt-dlp require "
            "Deno (recommended) or Node.js to solve YouTube's JS player challenges."
        )

    return HealthResponse(
        status="ok" if ytdlp_version else "degraded",
        app_version=__version__,
        os_name=f"{os_label} ({platform.machine()})",
        python_version=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        python_supported_for_latest_ytdlp=py_supported,
        ytdlp_available=ytdlp_version is not None,
        ytdlp_version=ytdlp_version,
        js_runtime_available=js_info.available,
        js_runtime_name=js_info.name,
        js_runtime_path=js_info.path,
        ffmpeg_available=ffmpeg_info.available,
        ffmpeg_source=ffmpeg_info.source,
        ffmpeg_version=ffmpeg_info.version,
        ffmpeg_path=ffmpeg_info.ffmpeg_path,
        ffprobe_available=ffmpeg_info.ffprobe_available,
        mutagen_available=_module_available("mutagen"),
        pillow_available=_module_available("PIL"),
        install_instructions=INSTALL_INSTRUCTIONS,
        youtube_runtime_warning=yt_warning,
    )

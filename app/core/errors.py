"""Typed domain exception hierarchy and user-friendly error translation."""

from __future__ import annotations

import re
from typing import Optional, Tuple

MAX_DIAGNOSTIC_CHARS = 8192


class AppError(Exception):
    """Base application error with HTTP status code and user-safe message."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(
        self,
        user_message: str,
        *,
        details: Optional[str] = None,
        status_code: Optional[int] = None,
        error_code: Optional[str] = None,
    ) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.details = truncate_diagnostic(details) if details else None
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code


class InvalidURLError(AppError):
    status_code = 400
    error_code = "invalid_url"


class MediaUnavailableError(AppError):
    status_code = 422
    error_code = "media_unavailable"


class NetworkDownloadError(AppError):
    status_code = 502
    error_code = "network_error"


class DependencyMissingError(AppError):
    status_code = 503
    error_code = "dependency_missing"


class ConversionError(AppError):
    status_code = 500
    error_code = "conversion_error"


class FileSystemError(AppError):
    status_code = 400
    error_code = "filesystem_error"


class JobNotFoundError(AppError):
    status_code = 404
    error_code = "job_not_found"


class JobCancelledError(AppError):
    status_code = 499
    error_code = "job_cancelled"


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """Remove ANSI color escape sequences from CLI/yt-dlp messages."""
    return _ANSI_ESCAPE_RE.sub("", text)


def truncate_diagnostic(text: str, limit: int = MAX_DIAGNOSTIC_CHARS) -> str:
    """Bound diagnostic error text in memory to avoid unbounded buffers."""
    cleaned = strip_ansi(text).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 24] + "\n... [truncated output]"


def translate_exception(exc: BaseException) -> Tuple[str, Optional[str]]:
    """Map raw exceptions (yt-dlp, FFmpeg, OS, network) to actionable plain-language text.

    Returns:
        A tuple of `(user_message, technical_details)`.
    """
    if isinstance(exc, AppError):
        return exc.user_message, exc.details

    raw = truncate_diagnostic(f"{type(exc).__name__}: {exc}")
    lowered = raw.lower()

    if "private video" in lowered:
        return (
            "This video is private and cannot be downloaded without authorization.",
            raw,
        )
    if "sign in to confirm your age" in lowered or "age-restricted" in lowered:
        return (
            "This video is age-restricted and requires authentication on the source platform.",
            raw,
        )
    if (
        "sign in to confirm you’re not a bot" in lowered
        or "sign in to confirm you're not a bot" in lowered
        or "not a bot" in lowered
    ):
        return (
            "YouTube requested sign-in verification for this network. "
            "Select Firefox or import a cookies.txt file under YouTube Cookies, then retry.",
            raw,
        )
    if (
        "could not copy chrome cookie database" in lowered
        or "failed to decrypt with dpapi" in lowered
        or "app-bound" in lowered
        or "cookieloaderror" in lowered
        or "failed to load cookies" in lowered
    ):
        return (
            "Could not read cookies from the selected browser. On Windows, Chrome/Edge lock or encrypt cookies "
            "— use Firefox or import a cookies.txt file instead.",
            raw,
        )
    if (
        "video unavailable" in lowered
        or "this video is unavailable" in lowered
        or "removed by the uploader" in lowered
        or "has been removed" in lowered
    ):
        return (
            "This video is unavailable or has been removed from the source platform.",
            raw,
        )
    if "not available in your country" in lowered or "geo" in lowered and "blocked" in lowered:
        return (
            "This media is geo-restricted and unavailable in your current region.",
            raw,
        )
    if "the page needs to be reloaded" in lowered or "sabr streaming" in lowered:
        return (
            "YouTube rejected the default web player client (SABR restriction). "
            "Retry the download or upgrade Python to 3.10+ and run `pip install -U yt-dlp`.",
            raw,
        )
    if "unsupported url" in lowered:
        return (
            "This URL is not supported by yt-dlp. Please verify the link points to a supported video or audio page.",
            raw,
        )
    if "ffmpeg" in lowered or "ffprobe" in lowered or "postprocessing" in lowered:
        return (
            "Audio/video conversion failed in FFmpeg. Verify FFmpeg is installed and working in the header status panel.",
            raw,
        )
    if (
        "timed out" in lowered
        or "timeout" in lowered
        or "temporary failure in name resolution" in lowered
        or "getaddrinfo failed" in lowered
        or "nodename nor servname" in lowered
        or "connection reset" in lowered
        or "connection refused" in lowered
        or "network is unreachable" in lowered
    ):
        return (
            "Network error while contacting the media server. Check your internet connection and retry.",
            raw,
        )
    if "http error 429" in lowered or "too many requests" in lowered:
        return (
            "The source platform is rate-limiting requests (HTTP 429). Wait a moment and retry.",
            raw,
        )
    if "http error 403" in lowered or "forbidden" in lowered:
        return (
            "Access was denied by the media server (HTTP 403). Updating yt-dlp often resolves this.",
            raw,
        )
    if "http error 404" in lowered:
        return (
            "The requested media could not be found (HTTP 404). Double-check the URL.",
            raw,
        )
    if "no space left on device" in lowered or "disk full" in lowered:
        return (
            "Not enough free disk space in the selected output directory.",
            raw,
        )
    if "permission denied" in lowered or "read-only file system" in lowered:
        return (
            "Permission denied when writing to the output folder. Choose a writable directory.",
            raw,
        )
    if "requested format is not available" in lowered:
        return (
            "The selected quality format is not available for this media. Try 'Best' quality or another resolution.",
            raw,
        )

    return (
        "Download failed due to an unexpected media or network error. Expand technical details for more info.",
        raw,
    )

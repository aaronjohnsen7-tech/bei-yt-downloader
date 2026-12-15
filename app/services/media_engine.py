"""yt-dlp & FFmpeg media inspection, playlist expansion, downloading, and MP3 conversion engine."""

from __future__ import annotations

import logging
import os
import platform
import shutil
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.core.config import DATA_DIR, PROJECT_ROOT, SettingsStore, is_frozen
from app.core.dependencies import FFmpegResolution, resolve_ffmpeg, resolve_js_runtime
from app.core.errors import (
    ConversionError,
    DependencyMissingError,
    FileSystemError,
    JobCancelledError,
    translate_exception,
)
from app.core.paths import (
    ensure_within_directory,
    resolve_collision,
    sanitize_filename,
    validate_media_url,
    verify_output_directory,
)
from app.models.schemas import (
    AudioBitrate,
    CookieBrowser,
    InspectResponse,
    MediaMode,
    PlaylistEntryPreview,
    VideoContainer,
    VideoQuality,
)

logger = logging.getLogger(__name__)

SOCKET_TIMEOUT_SECONDS = 20
MAX_PLAYLIST_ITEMS = 200
_TEMP_NON_MEDIA_SUFFIXES = {".part", ".ytdl", ".webp", ".jpg", ".jpeg", ".png", ".json", ".txt", ".vtt", ".srt"}

def _youtube_profiles_for_env(has_cookies: bool = False) -> Tuple[Optional[List[str]], ...]:
    """Choose optimal YouTube client fallback order based on cookies and JS runtime."""
    if has_cookies:
        # Authenticated requests must use cookie-supporting clients (yt-dlp defaults: tv_downgraded, web)
        return (None, ["web", "mweb"])
    js_info = resolve_js_runtime()
    if js_info.available:
        # With modern yt-dlp + JS runtime (Deno/Node), yt-dlp defaults work best first
        return (None, ["android_vr", "tv_simply"], ["web", "mweb"])
    return (["android_vr", "tv_simply", "tv"], None)


def _is_youtube_url(url: str) -> bool:
    lowered = url.lower()
    return any(host in lowered for host in ("youtube.com", "youtu.be", "music.youtube.com"))


def _is_cookie_load_error(exc: BaseException) -> bool:
    if type(exc).__name__ == "CookieLoadError":
        return True
    lowered = str(exc).lower()
    return any(
        token in lowered
        for token in (
            "failed to load cookies",
            "could not copy chrome cookie database",
            "failed to decrypt with dpapi",
            "app-bound",
        )
    )


def _with_client_profile(
    base_opts: Dict[str, Any],
    url: str,
    clients: Optional[List[str]],
    cookie_opts: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    opts = dict(base_opts)
    if cookie_opts:
        opts.update(cookie_opts)
    if _is_youtube_url(url):
        js_info = resolve_js_runtime()
        if js_info.available and js_info.name and js_info.path:
            opts["js_runtimes"] = {js_info.name: {"path": js_info.path}}
        if clients:
            existing = dict(opts.get("extractor_args") or {})
            yt_args = dict(existing.get("youtube") or {})
            yt_args["player_client"] = clients
            existing["youtube"] = yt_args
            opts["extractor_args"] = existing
    return opts


@dataclass(frozen=True)
class DownloadResult:
    title: str
    uploader: Optional[str]
    thumbnail_url: Optional[str]
    duration_seconds: Optional[int]
    output_path: Path
    output_filename: str
    file_size_bytes: int


class _YtdlpLogger:
    """Captures yt-dlp warnings/errors into a bounded buffer for diagnostics."""

    def __init__(self, max_lines: int = 120) -> None:
        self.max_lines = max_lines
        self.lines: List[str] = []

    def debug(self, msg: str) -> None:
        if msg and not msg.startswith("[debug] "):
            self._append(msg)

    def info(self, msg: str) -> None:
        if msg:
            self._append(msg)

    def warning(self, msg: str) -> None:
        if msg:
            self._append(f"WARNING: {msg}")

    def error(self, msg: str) -> None:
        if msg:
            self._append(f"ERROR: {msg}")

    def _append(self, msg: str) -> None:
        if len(self.lines) >= self.max_lines:
            self.lines.pop(0)
        self.lines.append(msg)

    def dump(self) -> str:
        return "\n".join(self.lines)


def _import_yt_dlp() -> Any:
    try:
        import yt_dlp  # type: ignore

        return yt_dlp
    except ImportError as exc:
        raise DependencyMissingError(
            "yt-dlp is not installed in the Python environment. Run `pip install -r requirements.txt`.",
            details=str(exc),
        ) from exc


def _ensure_ytdlp_ffmpeg_location(ffmpeg_info: FFmpegResolution) -> Optional[str]:
    """Return a yt-dlp-compatible `ffmpeg_location` path.

    `imageio-ffmpeg` ships binaries named like `ffmpeg-macos-aarch64-v7.1`. Creating a clean
    alias named `ffmpeg` (or `ffmpeg.exe`) inside `.app_data/bin/` guarantees all yt-dlp
    versions discover the binary reliably.
    """
    if not ffmpeg_info.available or not ffmpeg_info.ffmpeg_path:
        return None

    source = Path(ffmpeg_info.ffmpeg_path)
    if source.stem.lower() == "ffmpeg":
        return str(source)

    alias_dir = DATA_DIR / "bin"
    alias_dir.mkdir(parents=True, exist_ok=True)
    is_win = platform.system().lower() == "windows"
    alias_path = alias_dir / ("ffmpeg.exe" if is_win else "ffmpeg")

    try:
        if alias_path.is_symlink() or alias_path.exists():
            if alias_path.is_symlink() and alias_path.resolve() == source.resolve():
                return str(alias_dir)
            try:
                alias_path.unlink()
            except OSError:
                return str(source)

        if not is_win:
            alias_path.symlink_to(source)
            return str(alias_dir)

        try:
            os.link(source, alias_path)
            return str(alias_dir)
        except OSError:
            shutil.copy2(source, alias_path)
            return str(alias_dir)
    except OSError as exc:
        logger.debug("Falling back to direct FFmpeg binary path (%s): %s", source, exc)
        return str(source)


def build_video_format_selector(quality: VideoQuality, container: VideoContainer, has_ffmpeg: bool) -> str:
    """Build a resilient yt-dlp format selector with safe fallbacks."""
    if not has_ffmpeg:
        # Without FFmpeg we must select single pre-muxed streams
        if quality == VideoQuality.BEST:
            return "best[ext=mp4]/best"
        return f"best[height<={quality.value}][ext=mp4]/best[height<={quality.value}]/best"

    if quality == VideoQuality.BEST:
        if container == VideoContainer.MP4:
            return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
        return "bestvideo+bestaudio/best"

    height = quality.value
    if container == VideoContainer.MP4:
        return (
            f"bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={height}]+bestaudio/"
            f"best[height<={height}][ext=mp4]/best[height<={height}]/best"
        )
    return f"bestvideo[height<={height}]+bestaudio/best[height<={height}]/best"


def _extract_entry_url(entry: Dict[str, Any], parent_url: str) -> Optional[str]:
    """Reconstruct a navigable media URL from a flat playlist entry."""
    for key in ("webpage_url", "original_url", "url"):
        val = entry.get(key)
        if isinstance(val, str) and (val.startswith("http://") or val.startswith("https://")):
            return val

    entry_id = entry.get("id") or entry.get("url")
    if isinstance(entry_id, str) and entry_id and "youtube" in parent_url.lower():
        return f"https://www.youtube.com/watch?v={entry_id}"
    return None


def _pick_thumbnail_url(info: Dict[str, Any]) -> Optional[str]:
    thumb = info.get("thumbnail")
    if isinstance(thumb, str) and thumb.startswith(("http://", "https://")):
        return thumb
    thumbnails = info.get("thumbnails")
    if isinstance(thumbnails, list) and thumbnails:
        for item in reversed(thumbnails):
            url = item.get("url") if isinstance(item, dict) else None
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                return url
    return None


def _coerce_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


class MediaEngine:
    """Encapsulates all yt-dlp metadata extraction, playlist expansion, and download execution."""

    def __init__(self, settings_store: Optional[SettingsStore] = None) -> None:
        self._settings_store = settings_store

    def _resolve_cookie_opts(self) -> Dict[str, Any]:
        """Resolve yt-dlp cookie options from settings or a drop-in `cookies.txt` file."""
        if self._settings_store is not None:
            settings = self._settings_store.get()
            if settings.cookies_source == CookieBrowser.FILE:
                if settings.cookies_file:
                    cookie_path = Path(settings.cookies_file).expanduser()
                    if cookie_path.is_file():
                        return {"cookiefile": str(cookie_path.resolve())}
                raise ConversionError(
                    "Configured cookies.txt file was not found. Re-import cookies.txt or switch YouTube Cookies to None.",
                    status_code=422,
                )
            if settings.cookies_source != CookieBrowser.NONE:
                return {"cookiesfrombrowser": (settings.cookies_source.value,)}

        dropin_candidates = (
            [Path(sys.executable).resolve().parent / "cookies.txt", PROJECT_ROOT / "cookies.txt"]
            if is_frozen()
            else [PROJECT_ROOT / "cookies.txt"]
        )
        for dropin in dropin_candidates:
            if dropin.exists() and dropin.is_file():
                return {"cookiefile": str(dropin.resolve())}

        return {}

    def inspect_url(self, raw_url: str) -> InspectResponse:
        """Probe URL metadata quickly without downloading media."""
        url = validate_media_url(raw_url)
        yt_dlp = _import_yt_dlp()
        ydl_logger = _YtdlpLogger()
        cookie_opts = self._resolve_cookie_opts()

        ydl_opts: Dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
            "socket_timeout": SOCKET_TIMEOUT_SECONDS,
            "playlistend": MAX_PLAYLIST_ITEMS,
            "logger": ydl_logger,
        }

        profiles = _youtube_profiles_for_env(has_cookies=bool(cookie_opts)) if _is_youtube_url(url) else (None,)
        info: Any = None
        last_exc: Optional[Exception] = None

        for clients in profiles:
            attempt_opts = _with_client_profile(ydl_opts, url, clients, cookie_opts=cookie_opts)
            try:
                with yt_dlp.YoutubeDL(attempt_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                logger.info("Metadata inspect attempt (clients=%s) failed for %s: %s", clients, url, exc)
                if _is_cookie_load_error(exc):
                    break

        if last_exc is not None:
            user_msg, details = translate_exception(last_exc)
            combined_details = details or ydl_logger.dump() or None
            raise ConversionError(user_msg, details=combined_details, status_code=422) from last_exc

        if not isinstance(info, dict):
            raise ConversionError(
                "Could not read media metadata from this URL.",
                details=ydl_logger.dump() or None,
                status_code=422,
            )

        is_playlist = info.get("_type") == "playlist" or bool(info.get("entries"))
        entries_preview: List[PlaylistEntryPreview] = []
        available_heights: List[int] = []

        if is_playlist:
            raw_entries = list(info.get("entries") or [])[:MAX_PLAYLIST_ITEMS]
            for idx, entry in enumerate(raw_entries, start=1):
                if not isinstance(entry, dict):
                    continue
                entry_url = _extract_entry_url(entry, url)
                if not entry_url:
                    continue
                entries_preview.append(
                    PlaylistEntryPreview(
                        index=idx,
                        id=str(entry.get("id")) if entry.get("id") else None,
                        title=str(entry.get("title") or f"Track {idx}"),
                        url=entry_url,
                        duration_seconds=_coerce_int(entry.get("duration")),
                        uploader=entry.get("uploader") or entry.get("channel"),
                    )
                )
        else:
            formats = info.get("formats") or []
            heights_set = set()
            for fmt in formats:
                if isinstance(fmt, dict):
                    h = _coerce_int(fmt.get("height"))
                    if h and h >= 144:
                        heights_set.add(h)
            available_heights = sorted(heights_set, reverse=True)

        return InspectResponse(
            url=url,
            is_playlist=is_playlist and len(entries_preview) > 0,
            title=str(info.get("title") or "Untitled Media"),
            uploader=info.get("uploader") or info.get("channel"),
            duration_seconds=_coerce_int(info.get("duration")),
            thumbnail_url=_pick_thumbnail_url(info),
            extractor=info.get("extractor_key") or info.get("extractor"),
            available_heights=available_heights,
            entry_count=len(entries_preview) if (is_playlist and entries_preview) else 1,
            entries=entries_preview,
        )

    def expand_url_if_playlist(
        self, raw_url: str, expand_playlists: bool
    ) -> Tuple[List[Tuple[str, Optional[str], Optional[str], Optional[int]]], Optional[str]]:
        """Expand a playlist URL into `(url, title, uploader, duration)` tuples when enabled.

        Returns `(items, optional_warning)`.
        """
        url = validate_media_url(raw_url)
        if not expand_playlists:
            return [(url, None, None, None)], None

        # Quick heuristic: only probe upfront when URL looks like a playlist/channel/album
        lowered = url.lower()
        looks_like_playlist = any(
            token in lowered
            for token in ("list=", "/playlist", "/sets/", "/album/", "/albums/", "/channel/", "/@")
        )
        if not looks_like_playlist:
            return [(url, None, None, None)], None

        try:
            preview = self.inspect_url(url)
            if preview.is_playlist and preview.entries:
                items = [
                    (entry.url, entry.title, entry.uploader, entry.duration_seconds)
                    for entry in preview.entries
                ]
                warning = None
                if len(items) >= MAX_PLAYLIST_ITEMS:
                    warning = f"Playlist capped at {MAX_PLAYLIST_ITEMS} items."
                return items, warning
            return [(url, preview.title, preview.uploader, preview.duration_seconds)], None
        except Exception as exc:
            logger.info("Playlist pre-expansion skipped for %s (%s); queuing URL directly.", url, exc)
            return [(url, None, None, None)], None

    def download_media(
        self,
        *,
        job_id: str,
        raw_url: str,
        mode: MediaMode,
        video_quality: VideoQuality,
        video_container: VideoContainer,
        audio_bitrate: AudioBitrate,
        embed_metadata: bool,
        embed_thumbnail: bool,
        output_dir_str: str,
        cancel_event: threading.Event,
        on_stage: Callable[[str, str], None],
        on_metadata: Callable[[str, Optional[str], Optional[str], Optional[int]], None],
        on_progress: Callable[[float, Optional[int], Optional[int], Optional[float], Optional[int]], None],
    ) -> DownloadResult:
        """Download and optionally convert media inside an isolated temp directory."""
        url = validate_media_url(raw_url)
        yt_dlp = _import_yt_dlp()
        output_dir = verify_output_directory(output_dir_str, create_if_missing=True)
        ffmpeg_info = resolve_ffmpeg()

        if mode == MediaMode.AUDIO_MP3 and not ffmpeg_info.available:
            raise DependencyMissingError(
                "FFmpeg is required to extract and convert audio to MP3. "
                "Install FFmpeg (see header instructions) or reinstall dependencies (`pip install imageio-ffmpeg`)."
            )

        if cancel_event.is_set():
            raise JobCancelledError("Download cancelled before start.")

        ffmpeg_location = _ensure_ytdlp_ffmpeg_location(ffmpeg_info)
        temp_dir = output_dir / f".ytdl_tmp_{job_id[:8]}"
        temp_dir.mkdir(parents=True, exist_ok=True)
        ydl_logger = _YtdlpLogger()

        def check_cancelled() -> None:
            if cancel_event.is_set():
                raise JobCancelledError("Download cancelled by user.")

        def progress_hook(data: Dict[str, Any]) -> None:
            check_cancelled()
            status = data.get("status")
            if status == "downloading":
                downloaded = _coerce_int(data.get("downloaded_bytes")) or 0
                total = _coerce_int(data.get("total_bytes") or data.get("total_bytes_estimate"))
                percent = 0.0
                if total and total > 0:
                    percent = max(0.0, min(100.0, (downloaded / total) * 100.0))
                speed = data.get("speed")
                speed_f = float(speed) if isinstance(speed, (int, float)) else None
                eta = _coerce_int(data.get("eta"))
                on_stage("downloading", "Downloading media stream")
                on_progress(percent, downloaded, total, speed_f, eta)
            elif status == "finished":
                total = _coerce_int(data.get("total_bytes") or data.get("downloaded_bytes"))
                on_progress(100.0, total, total, None, 0)
                if mode == MediaMode.AUDIO_MP3:
                    on_stage("converting", "Converting audio to MP3")
                elif ffmpeg_info.available:
                    on_stage("converting", "Merging video & audio streams")

        def postprocessor_hook(data: Dict[str, Any]) -> None:
            check_cancelled()
            pp_name = str(data.get("postprocessor") or "")
            pp_status = str(data.get("status") or "")
            if pp_status in ("started", "processing"):
                if "ExtractAudio" in pp_name:
                    on_stage("converting", f"Converting to {audio_bitrate.value} kbps MP3")
                elif "Thumbnail" in pp_name:
                    on_stage("converting", "Embedding cover art thumbnail")
                elif "Metadata" in pp_name:
                    on_stage("converting", "Writing ID3 metadata tags")
                else:
                    on_stage("converting", "Finalizing media file")

        postprocessors: List[Dict[str, Any]] = []
        ydl_opts: Dict[str, Any] = {
            "outtmpl": str(temp_dir / "%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": False,
            "noprogress": True,
            "socket_timeout": SOCKET_TIMEOUT_SECONDS,
            "retries": 3,
            "fragment_retries": 3,
            "continuedl": False,
            "overwrites": True,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "logger": ydl_logger,
        }

        if ffmpeg_location:
            ydl_opts["ffmpeg_location"] = ffmpeg_location

        if mode == MediaMode.AUDIO_MP3:
            ydl_opts["format"] = "bestaudio/best"
            postprocessors.append(
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": audio_bitrate.value,
                }
            )
            if embed_metadata:
                postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})
            if embed_thumbnail:
                ydl_opts["writethumbnail"] = True
                postprocessors.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg"})
                postprocessors.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})
        else:
            ydl_opts["format"] = build_video_format_selector(
                video_quality, video_container, ffmpeg_info.available
            )
            if ffmpeg_info.available:
                ydl_opts["merge_output_format"] = video_container.value
                if embed_metadata:
                    postprocessors.append({"key": "FFmpegMetadata", "add_metadata": True})

        if postprocessors:
            ydl_opts["postprocessors"] = postprocessors

        try:
            on_stage("fetching", "Fetching media metadata")
            check_cancelled()

            cookie_opts = self._resolve_cookie_opts()
            profiles = _youtube_profiles_for_env(has_cookies=bool(cookie_opts)) if _is_youtube_url(url) else (None,)
            result_info: Any = None
            title = "Untitled Media"
            uploader: Optional[str] = None
            thumbnail_url: Optional[str] = None
            duration: Optional[int] = None
            last_exc: Optional[Exception] = None

            for clients in profiles:
                check_cancelled()
                attempt_opts = _with_client_profile(ydl_opts, url, clients, cookie_opts=cookie_opts)
                try:
                    with yt_dlp.YoutubeDL(attempt_opts) as ydl:
                        info = ydl.extract_info(url, download=False)
                        check_cancelled()

                        if not isinstance(info, dict):
                            raise ConversionError(
                                "Unable to retrieve media information for this URL.",
                                details=ydl_logger.dump() or None,
                            )

                        # If user submitted a playlist with expand_playlists=False, pick first entry
                        if info.get("_type") == "playlist" and info.get("entries"):
                            first_entry = next((e for e in info["entries"] if isinstance(e, dict)), None)
                            if first_entry:
                                info = first_entry

                        title = str(info.get("title") or "Untitled Media")
                        uploader = info.get("uploader") or info.get("channel")
                        thumbnail_url = _pick_thumbnail_url(info)
                        duration = _coerce_int(info.get("duration"))
                        on_metadata(title, uploader, thumbnail_url, duration)

                        on_stage("downloading", "Starting download")
                        result_info = ydl.process_ie_result(info, download=True)
                        check_cancelled()
                    last_exc = None
                    break
                except JobCancelledError:
                    raise
                except Exception as exc:
                    last_exc = exc
                    logger.info(
                        "Download attempt (clients=%s) failed for %s: %s",
                        clients,
                        url,
                        exc,
                    )
                    if _is_cookie_load_error(exc):
                        break

            if last_exc is not None:
                raise last_exc

            artifact = self._locate_output_artifact(temp_dir, result_info, mode)
            if artifact is None or not artifact.exists():
                raise ConversionError(
                    "Download completed, but the final media file could not be located.",
                    details=ydl_logger.dump() or None,
                )

            final_ext = artifact.suffix.lower() or (".mp3" if mode == MediaMode.AUDIO_MP3 else f".{video_container.value}")
            safe_stem = sanitize_filename(title)
            candidate = ensure_within_directory(output_dir, output_dir / f"{safe_stem}{final_ext}")
            destination = resolve_collision(candidate)

            shutil.move(str(artifact), str(destination))
            file_size = destination.stat().st_size

            return DownloadResult(
                title=title,
                uploader=uploader,
                thumbnail_url=thumbnail_url,
                duration_seconds=duration,
                output_path=destination,
                output_filename=destination.name,
                file_size_bytes=file_size,
            )

        except JobCancelledError:
            raise
        except (DependencyMissingError, FileSystemError, ConversionError):
            raise
        except Exception as exc:
            if cancel_event.is_set():
                raise JobCancelledError("Download cancelled by user.") from exc
            user_msg, details = translate_exception(exc)
            log_dump = ydl_logger.dump()
            merged_details = details if not log_dump else f"{details}\n\n--- yt-dlp log ---\n{log_dump}"
            raise ConversionError(user_msg, details=merged_details) from exc
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    @staticmethod
    def _locate_output_artifact(
        temp_dir: Path, info: Any, mode: MediaMode
    ) -> Optional[Path]:
        """Locate the final produced media artifact inside the isolated per-job temp directory."""
        # 1. Inspect yt-dlp requested_downloads metadata
        if isinstance(info, dict):
            req_downloads = info.get("requested_downloads")
            if isinstance(req_downloads, list):
                for item in req_downloads:
                    if not isinstance(item, dict):
                        continue
                    fp = item.get("filepath") or item.get("_filename")
                    if fp:
                        path = Path(fp)
                        if mode == MediaMode.AUDIO_MP3:
                            mp3_candidate = path.with_suffix(".mp3")
                            if mp3_candidate.exists():
                                return mp3_candidate
                        if path.exists() and path.suffix.lower() not in _TEMP_NON_MEDIA_SUFFIXES:
                            return path

        # 2. Scan isolated temp directory for final media artifact
        candidates = [
            p
            for p in temp_dir.iterdir()
            if p.is_file() and p.suffix.lower() not in _TEMP_NON_MEDIA_SUFFIXES
        ]
        if not candidates:
            return None

        if mode == MediaMode.AUDIO_MP3:
            mp3s = [p for p in candidates if p.suffix.lower() == ".mp3"]
            if mp3s:
                return max(mp3s, key=lambda p: p.stat().st_size)

        return max(candidates, key=lambda p: p.stat().st_size)

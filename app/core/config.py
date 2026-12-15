"""Persistent application configuration store and rotating UTF-8 logger setup."""

from __future__ import annotations

import json
import logging
import os
import platform
import sys
import tempfile
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from app.core.errors import FileSystemError
from app.core.paths import get_default_output_dir, is_directory_writable, verify_output_directory
from app.models.schemas import AppSettings, CookieBrowser, SettingsUpdateRequest

logger = logging.getLogger(__name__)


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller portable bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def _resolve_bundle_root() -> Path:
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parents[2]


def _resolve_data_dir(bundle_root: Path) -> Path:
    if not is_frozen():
        return bundle_root / ".app_data"

    # Portable mode: persist settings & logs alongside the executable if writable
    exe_dir = Path(sys.executable).resolve().parent
    portable_data = exe_dir / "bei_yt_downloader_data"
    try:
        portable_data.mkdir(parents=True, exist_ok=True)
        if is_directory_writable(portable_data):
            return portable_data
    except OSError:
        pass

    # Fallback when placed in a read-only system directory (e.g., /Applications, Program Files)
    system = platform.system().lower()
    if system == "windows":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "Bei YT Downloader"
    if system == "darwin":
        return Path.home() / "Library" / "Application Support" / "Bei YT Downloader"
    return Path.home() / ".local" / "share" / "bei-yt-downloader"


BUNDLE_ROOT = _resolve_bundle_root()
PROJECT_ROOT = BUNDLE_ROOT
DATA_DIR = _resolve_data_dir(BUNDLE_ROOT)
SETTINGS_FILE = DATA_DIR / "settings.json"
LOG_FILE = DATA_DIR / "app.log"


def configure_logging(log_file: Optional[Path] = None) -> None:
    """Configure root logging with a rotating UTF-8 file handler and clean console stream."""
    target_log = log_file or LOG_FILE
    target_log.parent.mkdir(parents=True, exist_ok=True)

    root_logger = logging.getLogger()
    if getattr(root_logger, "_ytdl_configured", False):
        return

    root_logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        filename=str(target_log),
        maxBytes=5 * 1024 * 1024,  # 5 MB
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    setattr(root_logger, "_ytdl_configured", True)


class SettingsStore:
    """Thread-safe JSON-backed settings repository with atomic writes."""

    def __init__(self, settings_path: Optional[Path] = None) -> None:
        self._path = settings_path or SETTINGS_FILE
        self._lock = threading.RLock()
        self._settings: AppSettings = self._load_or_init()

    def _default_settings(self) -> AppSettings:
        return AppSettings(output_dir=str(get_default_output_dir()))

    def _load_or_init(self) -> AppSettings:
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                return AppSettings.model_validate(raw)
            except Exception as exc:
                logger.warning("Corrupt settings file at %s (%s); resetting defaults.", self._path, exc)

        defaults = self._default_settings()
        self._persist_atomic(defaults)
        return defaults

    def _persist_atomic(self, settings: AppSettings) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(settings.model_dump(mode="json"), indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".settings_", suffix=".tmp", dir=str(self._path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self._path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def get(self) -> AppSettings:
        with self._lock:
            return self._settings.model_copy(deep=True)

    def update(self, patch: SettingsUpdateRequest) -> AppSettings:
        with self._lock:
            data = self._settings.model_dump()
            updates = patch.model_dump(exclude_none=True)

            if "output_dir" in updates:
                verified = verify_output_directory(
                    updates["output_dir"], create_if_missing=True, min_free_bytes=0
                )
                updates["output_dir"] = str(verified)

            if "cookies_file" in updates:
                raw_cookie_file = str(updates["cookies_file"]).strip()
                if not raw_cookie_file:
                    updates["cookies_file"] = None
                else:
                    cookie_path = Path(raw_cookie_file).expanduser().resolve()
                    if not cookie_path.is_file():
                        raise FileSystemError(
                            f"Cookies file '{cookie_path}' was not found."
                        )
                    updates["cookies_file"] = str(cookie_path)

            data.update(updates)
            updated = AppSettings.model_validate(data)
            self._persist_atomic(updated)
            self._settings = updated
            return updated.model_copy(deep=True)

    def save_cookies_file(self, content: str) -> AppSettings:
        """Validate, atomically store `cookies.txt` next to settings, and activate file cookies."""
        if not content or not content.strip() or "\x00" in content:
            raise FileSystemError(
                "Invalid cookies.txt file. Please export a plain-text Netscape cookies.txt file."
            )

        lines = content.splitlines()
        has_netscape_header = any(
            line.lstrip().startswith(("# Netscape", "# HTTP Cookie File"))
            for line in lines[:10]
        )
        has_cookie_row = any(
            line.strip() and not line.lstrip().startswith("#") and "\t" in line
            for line in lines
        )
        if not has_netscape_header and not has_cookie_row:
            raise FileSystemError(
                "The uploaded file does not look like a valid Netscape cookies.txt file."
            )

        saved_path = (self._path.parent / "cookies.txt").resolve()
        saved_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=".cookies_", suffix=".tmp", dir=str(saved_path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(content)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, saved_path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

        with self._lock:
            data = self._settings.model_dump()
            data["cookies_source"] = CookieBrowser.FILE
            data["cookies_file"] = str(saved_path)
            updated = AppSettings.model_validate(data)
            self._persist_atomic(updated)
            self._settings = updated
            return updated.model_copy(deep=True)

    def clear_cookies(self) -> AppSettings:
        """Delete any stored `cookies.txt` and reset cookie authentication to None."""
        stored_cookies = self._path.parent / "cookies.txt"
        stored_cookies.unlink(missing_ok=True)

        with self._lock:
            data = self._settings.model_dump()
            data["cookies_source"] = CookieBrowser.NONE
            data["cookies_file"] = None
            updated = AppSettings.model_validate(data)
            self._persist_atomic(updated)
            self._settings = updated
            return updated.model_copy(deep=True)

"""Cross-platform URL validation, filename sanitization, path safety, and OS folder utilities."""

from __future__ import annotations

import os
import platform
import re
import shutil
import string
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import List, Optional, Tuple
from urllib.parse import urlparse

from app.core.errors import FileSystemError, InvalidURLError
from app.models.schemas import BrowseResponse, DirectoryEntry, QuickShortcut

# Characters illegal on Windows / macOS / Linux or unsafe in file paths
_ILLEGAL_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WHITESPACE_RE = re.compile(r"\s+")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

# Reserved Windows device filenames (case-insensitive, with or without extension)
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

DEFAULT_MIN_FREE_BYTES = 100 * 1024 * 1024  # 100 MB safety floor


def validate_media_url(raw_url: str) -> str:
    """Validate that a user-supplied URL is a safe http/https URL.

    Rejects `file://`, `javascript:`, control characters, whitespace, and missing hosts.
    """
    if not isinstance(raw_url, str):
        raise InvalidURLError("URL must be a text string.")

    url = raw_url.strip()
    if not url:
        raise InvalidURLError("URL cannot be empty.")

    if len(url) > 4096:
        raise InvalidURLError("URL exceeds maximum allowed length (4096 characters).")

    if _CONTROL_CHARS_RE.search(url) or any(ch.isspace() for ch in url):
        raise InvalidURLError(
            "URL contains whitespace or invalid control characters. Paste one URL per line."
        )

    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise InvalidURLError(
            f"Unsupported URL scheme '{scheme or 'none'}'. URLs must start with http:// or https://."
        )

    hostname = parsed.hostname or ""
    if not hostname or "." not in hostname and hostname != "localhost":
        raise InvalidURLError(
            "URL is missing a valid domain name (e.g., https://www.youtube.com/watch?v=...)."
        )

    return url


def sanitize_filename(name: str, max_bytes: int = 180, fallback: str = "media") -> str:
    """Sanitize an untrusted media title into a safe cross-platform filename stem.

    - Normalizes Unicode (NFC)
    - Replaces illegal characters (`<>:"/\\|?*` and ASCII control chars)
    - Collapses repeated whitespace and strips trailing dots/spaces (Windows rule)
    - Guards against Windows reserved device names (`CON`, `NUL`, `COM1`, ...)
    - Enforces UTF-8 byte length ceiling (≤ 180 bytes)
    """
    if not name or not isinstance(name, str):
        return fallback

    normalized = unicodedata.normalize("NFC", name)
    cleaned = _ILLEGAL_FILENAME_CHARS_RE.sub("_", normalized)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    # Strip leading/trailing dots and spaces so hidden files and Windows trailing-dot issues are avoided
    cleaned = cleaned.strip(" .")

    if not cleaned or cleaned in (".", ".."):
        return fallback

    # Guard against reserved Windows device names (match stem before first dot)
    base_token = cleaned.split(".", 1)[0].upper()
    if base_token in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"

    # Byte-safe UTF-8 truncation so ext4/APFS/NTFS 255-byte component limits are never exceeded
    encoded = cleaned.encode("utf-8")
    if len(encoded) > max_bytes:
        truncated = encoded[:max_bytes].decode("utf-8", errors="ignore")
        cleaned = truncated.rstrip(" ._")
        if not cleaned:
            return fallback

    return cleaned


def ensure_within_directory(base_dir: Path, target_path: Path) -> Path:
    """Verify `target_path` resolves strictly inside `base_dir` (blocks path traversal)."""
    resolved_base = base_dir.resolve()
    resolved_target = target_path.resolve()
    if not resolved_target.is_relative_to(resolved_base):
        raise FileSystemError(
            "Blocked unsafe file path outside the selected output directory.",
            details=f"base={resolved_base} target={resolved_target}",
        )
    return resolved_target


def resolve_collision(target_path: Path) -> Path:
    """Return a non-colliding file path by appending ` (1)`, ` (2)`, etc. when needed."""
    if not target_path.exists():
        return target_path

    stem = target_path.stem
    suffix = target_path.suffix
    parent = target_path.parent

    for index in range(1, 10000):
        candidate = parent / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate

    raise FileSystemError(
        f"Too many existing files with the same name '{target_path.name}' in the output folder."
    )


def get_default_output_dir() -> Path:
    """Return a sensible cross-platform default download directory."""
    home = Path.home()
    downloads = home / "Downloads"
    if downloads.exists() and downloads.is_dir():
        return downloads / "Bei YT Downloader"
    return home / "Bei YT Downloader"


def is_directory_writable(directory: Path) -> bool:
    """Check whether `directory` is genuinely writable by creating and deleting a probe file."""
    if not directory.exists() or not directory.is_dir():
        return False
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".ytdl_write_test_", dir=str(directory), delete=True
        ):
            return True
    except OSError:
        return False


def verify_output_directory(
    path_str: str,
    *,
    create_if_missing: bool = True,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
) -> Path:
    """Validate, optionally create, test writability, and verify disk space for an output directory."""
    if not path_str or not path_str.strip():
        raise FileSystemError("Output directory path cannot be empty.")

    try:
        target = Path(path_str.strip()).expanduser().resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise FileSystemError(
            "The specified output directory path is invalid.",
            details=str(exc),
        ) from exc

    if target.exists() and not target.is_dir():
        raise FileSystemError(
            f"The selected output path '{target}' is a file, not a directory."
        )

    if not target.exists():
        if not create_if_missing:
            raise FileSystemError(f"Output directory '{target}' does not exist.")
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise FileSystemError(
                f"Unable to create output directory '{target}'. Check folder permissions.",
                details=str(exc),
            ) from exc

    if not is_directory_writable(target):
        raise FileSystemError(
            f"Output directory '{target}' is not writable. Please select another folder."
        )

    try:
        usage = shutil.disk_usage(str(target))
        if usage.free < min_free_bytes:
            free_mb = usage.free / (1024 * 1024)
            raise FileSystemError(
                f"Insufficient free disk space in '{target}' ({free_mb:.1f} MB remaining). Free up space before downloading."
            )
    except FileSystemError:
        raise
    except OSError:
        # Some virtual/network mounts may not report disk usage reliably; allow proceeding
        pass

    return target


def _list_windows_drives() -> List[DirectoryEntry]:
    drives: List[DirectoryEntry] = []
    for letter in string.ascii_uppercase:
        drive_path = Path(f"{letter}:\\")
        if drive_path.exists():
            drives.append(DirectoryEntry(name=f"{letter}:\\", path=str(drive_path), is_dir=True))
    return drives


def _build_quick_shortcuts() -> List[QuickShortcut]:
    home = Path.home()
    candidates: List[Tuple[str, Path]] = [
        ("Home", home),
        ("Downloads", home / "Downloads"),
        ("Music", home / "Music"),
        ("Videos", home / "Videos"),
        ("Movies", home / "Movies"),
        ("Desktop", home / "Desktop"),
    ]
    shortcuts: List[QuickShortcut] = []
    seen = set()
    for label, path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved.exists() and resolved.is_dir() and str(resolved) not in seen:
            seen.add(str(resolved))
            shortcuts.append(QuickShortcut(label=label, path=str(resolved)))
    return shortcuts


def _build_breadcrumbs(current: Path) -> List[QuickShortcut]:
    crumbs: List[QuickShortcut] = []
    parts = list(current.parents)[::-1] + [current]
    for p in parts:
        label = p.name if p.name else str(p)
        crumbs.append(QuickShortcut(label=label, path=str(p)))
    return crumbs


def browse_directory(path_str: Optional[str] = None) -> BrowseResponse:
    """Safely browse local directories for the cross-platform Folder Browser modal."""
    shortcuts = _build_quick_shortcuts()
    is_windows = platform.system().lower() == "windows"

    # Special virtual root on Windows to list drive letters
    if is_windows and path_str == "__DRIVES__":
        return BrowseResponse(
            current_path="__DRIVES__",
            parent_path=None,
            is_root=True,
            writable=False,
            entries=_list_windows_drives(),
            shortcuts=shortcuts,
            breadcrumbs=[QuickShortcut(label="This PC", path="__DRIVES__")],
        )

    if path_str and path_str.strip():
        try:
            target = Path(path_str.strip()).expanduser().resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise FileSystemError("Invalid directory path.", details=str(exc)) from exc
    else:
        target = Path.home().resolve()

    if not target.exists() or not target.is_dir():
        # Fall back cleanly to nearest existing parent or home
        fallback = target.parent
        while not fallback.exists() and fallback != fallback.parent:
            fallback = fallback.parent
        target = fallback if fallback.exists() and fallback.is_dir() else Path.home().resolve()

    entries: List[DirectoryEntry] = []
    try:
        with os.scandir(target) as it:
            for entry in it:
                if entry.name.startswith("."):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        entries.append(
                            DirectoryEntry(
                                name=entry.name,
                                path=str(Path(entry.path).resolve()),
                                is_dir=True,
                            )
                        )
                except OSError:
                    continue
    except PermissionError as exc:
        raise FileSystemError(
            f"Permission denied while opening '{target}'.",
            details=str(exc),
        ) from exc
    except OSError as exc:
        raise FileSystemError(
            f"Unable to read directory '{target}'.",
            details=str(exc),
        ) from exc

    entries.sort(key=lambda item: item.name.lower())

    parent = target.parent
    is_at_fs_root = parent == target
    if is_at_fs_root:
        parent_path: Optional[str] = "__DRIVES__" if is_windows else None
    else:
        parent_path = str(parent)

    return BrowseResponse(
        current_path=str(target),
        parent_path=parent_path,
        is_root=is_at_fs_root and not is_windows,
        writable=is_directory_writable(target),
        entries=entries,
        shortcuts=shortcuts,
        breadcrumbs=_build_breadcrumbs(target),
    )


def create_subdirectory(parent_path: str, folder_name: str) -> Path:
    """Create a sanitized subfolder strictly inside `parent_path`."""
    parent = verify_output_directory(parent_path, create_if_missing=False, min_free_bytes=0)

    if "/" in folder_name or "\\" in folder_name or ".." in folder_name:
        raise FileSystemError("Folder name cannot contain path separators or '..'.")

    safe_name = sanitize_filename(folder_name, max_bytes=100, fallback="")
    if not safe_name:
        raise FileSystemError("Please enter a valid folder name.")

    new_dir = ensure_within_directory(parent, parent / safe_name)
    try:
        new_dir.mkdir(parents=False, exist_ok=True)
    except OSError as exc:
        raise FileSystemError(
            f"Could not create folder '{safe_name}'.",
            details=str(exc),
        ) from exc
    return new_dir


def reveal_in_file_manager(target_path: Path) -> None:
    """Reveal a downloaded file or open its directory in the OS native file manager (shell=False)."""
    resolved = target_path.resolve()
    if not resolved.exists():
        # Fall back to parent folder if the file was moved or renamed
        if resolved.parent.exists():
            resolved = resolved.parent
        else:
            raise FileSystemError("The downloaded file or folder no longer exists on disk.")

    system = platform.system().lower()
    try:
        if system == "darwin":
            cmd = ["open", "-R", str(resolved)] if resolved.is_file() else ["open", str(resolved)]
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False)
        elif system == "windows":
            if resolved.is_file():
                subprocess.Popen(
                    ["explorer", f"/select,{resolved}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
            else:
                subprocess.Popen(
                    ["explorer", str(resolved)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
        else:
            folder = resolved.parent if resolved.is_file() else resolved
            subprocess.Popen(
                ["xdg-open", str(folder)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=False,
            )
    except OSError as exc:
        raise FileSystemError(
            "Could not launch the system file manager.",
            details=str(exc),
        ) from exc

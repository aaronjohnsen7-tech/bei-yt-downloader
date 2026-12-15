"""Unit tests for URL validation, filename sanitization, traversal guards, and directory helpers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from app.core.errors import FileSystemError, InvalidURLError
from app.core.paths import (
    browse_directory,
    create_subdirectory,
    ensure_within_directory,
    resolve_collision,
    sanitize_filename,
    validate_media_url,
    verify_output_directory,
)


class TestUrlValidation:
    def test_accepts_valid_http_and_https(self) -> None:
        assert validate_media_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == (
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )
        assert validate_media_url("  http://example.com/video  ") == "http://example.com/video"

    @pytest.mark.parametrize(
        "bad_url",
        [
            "",
            "   ",
            "file:///etc/passwd",
            "javascript:alert(1)",
            "ftp://example.com/file.mp3",
            "https://youtube.com/watch?v=1; rm -rf /",
            "https://youtube.com/watch\nfoo",
            "not-a-url",
            "https://",
            "https://no_tld_host",
        ],
    )
    def test_rejects_unsafe_or_malformed_urls(self, bad_url: str) -> None:
        with pytest.raises(InvalidURLError):
            validate_media_url(bad_url)


class TestFilenameSanitization:
    def test_strips_illegal_characters_and_trailing_dots(self) -> None:
        result = sanitize_filename('My <Video>: "Best" / Track? *1* . . .')
        assert "<" not in result
        assert ">" not in result
        assert ":" not in result
        assert '"' not in result
        assert "/" not in result
        assert "?" not in result
        assert "*" not in result
        assert not result.endswith(".")
        assert not result.endswith(" ")

    @pytest.mark.parametrize("reserved", ["CON", "prn", "AUX", "nul", "COM1", "lpt9", "CON.mp3"])
    def test_guards_windows_reserved_device_names(self, reserved: str) -> None:
        sanitized = sanitize_filename(reserved)
        assert sanitized.startswith("_")

    def test_handles_empty_or_dot_names(self) -> None:
        assert sanitize_filename("") == "media"
        assert sanitize_filename("...") == "media"
        assert sanitize_filename("..") == "media"

    def test_enforces_utf8_byte_limit(self) -> None:
        long_unicode = "音楽トラック🎵" * 50
        sanitized = sanitize_filename(long_unicode, max_bytes=180)
        assert len(sanitized.encode("utf-8")) <= 180
        assert len(sanitized) > 0


class TestPathSafetyAndCollisions:
    def test_blocks_path_traversal(self, tmp_path: Path) -> None:
        with pytest.raises(FileSystemError):
            ensure_within_directory(tmp_path, tmp_path / ".." / "escape.mp3")

    def test_allows_nested_child_path(self, tmp_path: Path) -> None:
        safe = ensure_within_directory(tmp_path, tmp_path / "song.mp3")
        assert safe == (tmp_path / "song.mp3").resolve()

    def test_resolves_filename_collisions(self, tmp_path: Path) -> None:
        first = tmp_path / "track.mp3"
        first.write_bytes(b"a")
        second = resolve_collision(first)
        assert second.name == "track (1).mp3"
        second.write_bytes(b"b")
        third = resolve_collision(first)
        assert third.name == "track (2).mp3"

    def test_verify_output_directory_creates_and_checks_disk_space(self, tmp_path: Path) -> None:
        target = tmp_path / "downloads" / "audio"
        verified = verify_output_directory(str(target), create_if_missing=True)
        assert verified.exists() and verified.is_dir()

        # Simulate low disk space (< 100 MB)
        fake_usage = type("Usage", (), {"total": 1000, "used": 990, "free": 10})()
        with patch("app.core.paths.shutil.disk_usage", return_value=fake_usage):
            with pytest.raises(FileSystemError, match="Insufficient free disk space"):
                verify_output_directory(str(target))

    def test_browse_and_create_subdirectory_blocks_traversal(self, tmp_path: Path) -> None:
        created = create_subdirectory(str(tmp_path), "My Music")
        assert created.exists() and created.parent == tmp_path.resolve()

        listing = browse_directory(str(tmp_path))
        assert any(e.name == "My Music" for e in listing.entries)

        with pytest.raises(FileSystemError):
            create_subdirectory(str(tmp_path), "../evil")

        with pytest.raises(FileSystemError):
            create_subdirectory(str(tmp_path), "a/b")

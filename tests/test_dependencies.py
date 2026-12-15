"""Unit tests for multi-tier FFmpeg detection and health report generation."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.core.dependencies import build_health_report, resolve_ffmpeg
from app.models.schemas import FFmpegSource


class TestFFmpegResolution:
    def test_prefers_local_bin_first(self, tmp_path: Path) -> None:
        local_ffmpeg = tmp_path / "ffmpeg"
        local_ffmpeg.write_text("#!/bin/sh\n", encoding="utf-8")

        with patch("app.core.dependencies._probe_ffmpeg_version", return_value="ffmpeg version 7.0"):
            res = resolve_ffmpeg(local_bin_dir=tmp_path)

        assert res.available is True
        assert res.source == FFmpegSource.LOCAL_BIN
        assert res.ffmpeg_path == str(local_ffmpeg.resolve())
        assert res.version == "ffmpeg version 7.0"

    def test_falls_back_to_system_path(self, tmp_path: Path) -> None:
        with patch("app.core.dependencies.shutil.which", return_value="/usr/local/bin/ffmpeg"), patch(
            "app.core.dependencies._probe_ffmpeg_version", return_value="ffmpeg version 6.1"
        ):
            res = resolve_ffmpeg(local_bin_dir=tmp_path)

        assert res.available is True
        assert res.source == FFmpegSource.SYSTEM
        assert res.ffmpeg_path == "/usr/local/bin/ffmpeg"

    def test_falls_back_to_imageio_ffmpeg(self, tmp_path: Path) -> None:
        bundled = tmp_path / "ffmpeg-macos-v7"
        bundled.write_text("binary", encoding="utf-8")
        fake_mod = SimpleNamespace(get_ffmpeg_exe=lambda: str(bundled))

        with patch("app.core.dependencies.shutil.which", return_value=None), patch.dict(
            sys.modules, {"imageio_ffmpeg": fake_mod}
        ), patch("app.core.dependencies._probe_ffmpeg_version", return_value="ffmpeg version 7.1"):
            res = resolve_ffmpeg(local_bin_dir=tmp_path / "empty_bin")

        assert res.available is True
        assert res.source == FFmpegSource.IMAGEIO_FFMPEG
        assert res.ffmpeg_path == str(bundled.resolve())

    def test_reports_missing_with_install_instructions(self, tmp_path: Path) -> None:
        with patch("app.core.dependencies.shutil.which", return_value=None), patch.dict(
            sys.modules, {"imageio_ffmpeg": None}
        ):
            report = build_health_report(local_bin_dir=tmp_path / "no_bin")

        assert report.ffmpeg_available is False
        assert report.ffmpeg_source == FFmpegSource.MISSING
        assert "macos" in report.install_instructions
        assert "windows" in report.install_instructions
        assert "linux" in report.install_instructions

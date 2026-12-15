"""Unit tests for MediaEngine cookie resolution and YouTube client fallback profiles."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import SettingsStore
from app.core.errors import ConversionError
from app.models.schemas import CookieBrowser, SettingsUpdateRequest
from app.services import media_engine as media_engine_mod
from app.services.media_engine import MediaEngine, _youtube_profiles_for_env


class TestMediaEngineCookies:
    def test_resolve_cookie_opts_none_and_dropin(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(media_engine_mod, "PROJECT_ROOT", tmp_path)
        store = SettingsStore(settings_path=tmp_path / "settings.json")
        engine = MediaEngine(settings_store=store)

        assert engine._resolve_cookie_opts() == {}

        dropin = tmp_path / "cookies.txt"
        dropin.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
        assert engine._resolve_cookie_opts() == {"cookiefile": str(dropin.resolve())}

    def test_resolve_cookie_opts_frozen_dropin_beside_exe(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        exe_dir = tmp_path / "exe_dir"
        meipass_dir = tmp_path / "meipass"
        exe_dir.mkdir()
        meipass_dir.mkdir()
        fake_exe = exe_dir / "Bei-YT-Downloader-Portable.exe"
        fake_exe.write_text("", encoding="utf-8")

        monkeypatch.setattr(media_engine_mod, "PROJECT_ROOT", meipass_dir)
        monkeypatch.setattr(media_engine_mod, "is_frozen", lambda: True)
        monkeypatch.setattr(media_engine_mod.sys, "executable", str(fake_exe))

        store = SettingsStore(settings_path=tmp_path / "settings.json")
        engine = MediaEngine(settings_store=store)
        assert engine._resolve_cookie_opts() == {}

        exe_dropin = exe_dir / "cookies.txt"
        exe_dropin.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
        assert engine._resolve_cookie_opts() == {"cookiefile": str(exe_dropin.resolve())}

    def test_resolve_cookie_opts_browser_and_uploaded_file(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setattr(media_engine_mod, "PROJECT_ROOT", tmp_path)
        store = SettingsStore(settings_path=tmp_path / "settings.json")
        engine = MediaEngine(settings_store=store)

        store.update(SettingsUpdateRequest(cookies_source=CookieBrowser.FIREFOX))
        assert engine._resolve_cookie_opts() == {"cookiesfrombrowser": ("firefox",)}

        store.save_cookies_file(
            "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tabc\n"
        )
        expected_file = str((tmp_path / "cookies.txt").resolve())
        assert engine._resolve_cookie_opts() == {"cookiefile": expected_file}

        (tmp_path / "cookies.txt").unlink()
        with pytest.raises(ConversionError):
            engine._resolve_cookie_opts()

    def test_youtube_profiles_with_cookies_excludes_android_vr(self) -> None:
        profiles = _youtube_profiles_for_env(has_cookies=True)
        assert profiles == (None, ["web", "mweb"])
        for profile in profiles:
            if profile is not None:
                assert "android_vr" not in profile

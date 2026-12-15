"""Integration tests for FastAPI routes using TestClient."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.models.schemas import InspectResponse
from app.services.media_engine import DownloadResult


class _MockApiEngine:
    def inspect_url(self, raw_url: str) -> InspectResponse:
        return InspectResponse(
            url=raw_url,
            is_playlist=False,
            title="Mock Inspected Video",
            uploader="Test Channel",
            duration_seconds=240,
            extractor="YouTube",
            available_heights=[1080, 720, 480],
            entry_count=1,
            entries=[],
        )

    def expand_url_if_playlist(self, raw_url: str, expand_playlists: bool):
        return [(raw_url, "Mock Inspected Video", "Test Channel", 240)], None

    def download_media(self, *, job_id: str, output_dir_str: str, on_stage, on_metadata, on_progress, **kwargs):
        on_stage("downloading", "Downloading")
        on_progress(100.0, 2048, 2048, 1024.0, 0)
        out = Path(output_dir_str) / f"mock_{job_id}.mp3"
        out.write_bytes(b"mp3data")
        return DownloadResult(
            title="Mock Inspected Video",
            uploader="Test Channel",
            thumbnail_url=None,
            duration_seconds=240,
            output_path=out,
            output_filename=out.name,
            file_size_bytes=out.stat().st_size,
        )


def test_api_end_to_end_contracts(tmp_path: Path) -> None:
    app = create_app(
        settings_path=tmp_path / "settings.json",
        media_engine=_MockApiEngine(),
    )

    with TestClient(app) as client:
        # Root HTML served cleanly
        root_res = client.get("/")
        assert root_res.status_code == 200
        assert "Bei YT Downloader" in root_res.text

        # Health endpoint
        health_res = client.get("/api/health")
        assert health_res.status_code == 200
        health = health_res.json()
        assert "ffmpeg_available" in health
        assert "ytdlp_available" in health

        # Settings GET & PUT
        out_dir = tmp_path / "custom_downloads"
        put_res = client.put(
            "/api/settings",
            json={
                "output_dir": str(out_dir),
                "default_audio_bitrate": "192",
                "max_concurrent_downloads": 3,
            },
        )
        assert put_res.status_code == 200
        assert put_res.json()["output_dir"] == str(out_dir.resolve())
        assert put_res.json()["default_audio_bitrate"] == "192"
        assert put_res.json()["max_concurrent_downloads"] == 3

        # Inspect endpoint
        inspect_res = client.post("/api/inspect", json={"url": "https://www.youtube.com/watch?v=test"})
        assert inspect_res.status_code == 200
        assert inspect_res.json()["title"] == "Mock Inspected Video"

        # Reject unsafe file:// URL cleanly with 400
        bad_res = client.post("/api/jobs", json={"urls": ["file:///etc/passwd"]})
        assert bad_res.status_code == 400
        assert bad_res.json()["error"] == "invalid_url"

        # Enqueue valid download job
        enq_res = client.post(
            "/api/jobs",
            json={
                "urls": ["https://www.youtube.com/watch?v=test"],
                "mode": "audio_mp3",
                "audio_bitrate": "320",
            },
        )
        assert enq_res.status_code == 201
        job_id = enq_res.json()["jobs"][0]["id"]

        # Wait briefly for completion
        for _ in range(50):
            jobs_res = client.get("/api/jobs")
            assert jobs_res.status_code == 200
            matched = [j for j in jobs_res.json() if j["id"] == job_id]
            if matched and matched[0]["status"] == "completed":
                break
            time.sleep(0.02)
        assert matched[0]["status"] == "completed"

        # Clear finished jobs
        clear_res = client.post("/api/jobs/clear")
        assert clear_res.status_code == 200
        assert client.get("/api/jobs").json() == []

        # Folder browser & mkdir endpoints
        browse_res = client.get("/api/fs/browse", params={"path": str(tmp_path)})
        assert browse_res.status_code == 200
        assert browse_res.json()["writable"] is True

        mkdir_res = client.post(
            "/api/fs/mkdir",
            json={"parent_path": str(tmp_path), "folder_name": "Podcasts"},
        )
        assert mkdir_res.status_code == 200
        assert (tmp_path / "Podcasts").is_dir()

        # Cookies upload, invalid rejection, delete, and browser selection persistence
        netscape_cookies = (
            "# Netscape HTTP Cookie File\n"
            ".youtube.com\tTRUE\t/\tTRUE\t2147483647\tPREF\ttz=UTC\n"
        )
        cook_res = client.post("/api/cookies", json={"content": netscape_cookies})
        assert cook_res.status_code == 200
        assert cook_res.json()["cookies_source"] == "file"
        assert (tmp_path / "cookies.txt").is_file()

        bad_cook = client.post("/api/cookies", json={"content": "not valid cookie data"})
        assert bad_cook.status_code == 400

        del_cook = client.delete("/api/cookies")
        assert del_cook.status_code == 200
        assert del_cook.json()["cookies_source"] == "none"
        assert del_cook.json()["cookies_file"] is None
        assert not (tmp_path / "cookies.txt").exists()

        ff_res = client.put("/api/settings", json={"cookies_source": "firefox"})
        assert ff_res.status_code == 200
        assert ff_res.json()["cookies_source"] == "firefox"

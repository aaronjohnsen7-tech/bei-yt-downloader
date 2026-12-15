"""Unit tests for JobManager state transitions, cancellation, retry, and error translation."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional

from app.core.config import SettingsStore
from app.core.errors import JobCancelledError, translate_exception
from app.models.schemas import DownloadCreateRequest, JobStatus, MediaMode
from app.services.job_manager import JobManager
from app.services.media_engine import DownloadResult


class _FakeEngine:
    def __init__(self, mode: str = "succeed") -> None:
        self.mode = mode
        self.started_event = threading.Event()

    def expand_url_if_playlist(self, raw_url: str, expand_playlists: bool):
        return [(raw_url, None, None, None)], None

    def download_media(
        self,
        *,
        job_id: str,
        raw_url: str,
        output_dir_str: str,
        cancel_event: threading.Event,
        on_stage,
        on_metadata,
        on_progress,
        **kwargs,
    ) -> DownloadResult:
        on_stage("fetching", "Fetching metadata")
        on_metadata("Sample Track", "Sample Artist", None, 185)
        self.started_event.set()

        if self.mode == "wait_for_cancel":
            for _ in range(50):
                if cancel_event.is_set():
                    raise JobCancelledError("Cancelled")
                time.sleep(0.02)
            raise JobCancelledError("Timed out waiting for cancel")

        if self.mode == "fail_once":
            self.mode = "succeed"
            raise RuntimeError("ERROR: Private video. Sign in if you've been granted access.")

        on_stage("downloading", "Downloading stream")
        on_progress(50.0, 500, 1000, 100000.0, 2)
        on_stage("converting", "Converting to MP3")
        out = Path(output_dir_str) / f"Sample Track_{job_id}.mp3"
        out.write_bytes(b"ID3fake_mp3_data")
        return DownloadResult(
            title="Sample Track",
            uploader="Sample Artist",
            thumbnail_url=None,
            duration_seconds=185,
            output_path=out,
            output_filename=out.name,
            file_size_bytes=out.stat().st_size,
        )


def _wait_for_status(manager: JobManager, job_id: str, target: JobStatus, timeout: float = 3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = manager.get_job(job_id)
        if job.status == target:
            return job
        time.sleep(0.02)
    return manager.get_job(job_id)


class TestJobManagerLifecycle:
    def test_successful_job_transitions_to_completed(self, tmp_path: Path) -> None:
        store = SettingsStore(settings_path=tmp_path / "settings.json")
        manager = JobManager(settings_store=store, media_engine=_FakeEngine("succeed"))
        try:
            res = manager.enqueue(
                DownloadCreateRequest(
                    urls=["https://www.youtube.com/watch?v=abc123"],
                    mode=MediaMode.AUDIO_MP3,
                    output_dir=str(tmp_path / "out"),
                )
            )
            assert len(res.jobs) == 1
            job = _wait_for_status(manager, res.jobs[0].id, JobStatus.COMPLETED)
            assert job.status == JobStatus.COMPLETED
            assert job.progress_percent == 100.0
            assert job.title == "Sample Track"
            assert job.output_filename is not None
            assert job.file_size_bytes and job.file_size_bytes > 0
        finally:
            manager.shutdown()

    def test_failed_job_translates_error_and_can_retry(self, tmp_path: Path) -> None:
        store = SettingsStore(settings_path=tmp_path / "settings.json")
        manager = JobManager(settings_store=store, media_engine=_FakeEngine("fail_once"))
        try:
            res = manager.enqueue(
                DownloadCreateRequest(
                    urls=["https://www.youtube.com/watch?v=private1"],
                    mode=MediaMode.AUDIO_MP3,
                    output_dir=str(tmp_path / "out"),
                )
            )
            job_id = res.jobs[0].id
            failed = _wait_for_status(manager, job_id, JobStatus.FAILED)
            assert failed.status == JobStatus.FAILED
            assert failed.error_message and "private" in failed.error_message.lower()
            assert failed.error_details is not None

            manager.retry_job(job_id)
            retried = _wait_for_status(manager, job_id, JobStatus.COMPLETED)
            assert retried.status == JobStatus.COMPLETED
            assert retried.error_message is None
        finally:
            manager.shutdown()

    def test_cancel_running_job_transitions_to_cancelled(self, tmp_path: Path) -> None:
        store = SettingsStore(settings_path=tmp_path / "settings.json")
        engine = _FakeEngine("wait_for_cancel")
        manager = JobManager(settings_store=store, media_engine=engine)
        try:
            res = manager.enqueue(
                DownloadCreateRequest(
                    urls=["https://www.youtube.com/watch?v=cancel1"],
                    mode=MediaMode.VIDEO,
                    output_dir=str(tmp_path / "out"),
                )
            )
            job_id = res.jobs[0].id
            assert engine.started_event.wait(timeout=2.0)
            manager.cancel_job(job_id)
            cancelled = _wait_for_status(manager, job_id, JobStatus.CANCELLED)
            assert cancelled.status == JobStatus.CANCELLED
        finally:
            manager.shutdown()

    def test_rejects_invalid_state_transition_from_completed(self, tmp_path: Path) -> None:
        store = SettingsStore(settings_path=tmp_path / "settings.json")
        manager = JobManager(settings_store=store, media_engine=_FakeEngine("succeed"))
        try:
            res = manager.enqueue(
                DownloadCreateRequest(
                    urls=["https://www.youtube.com/watch?v=done1"],
                    mode=MediaMode.AUDIO_MP3,
                    output_dir=str(tmp_path / "out"),
                )
            )
            job_id = res.jobs[0].id
            done = _wait_for_status(manager, job_id, JobStatus.COMPLETED)
            assert done.status == JobStatus.COMPLETED

            # Attempting to transition a completed job back to downloading must be ignored
            after = manager._transition(job_id, JobStatus.DOWNLOADING)
            assert after is not None
            assert after.status == JobStatus.COMPLETED
        finally:
            manager.shutdown()


class TestErrorTranslator:
    def test_maps_common_ytdlp_and_os_errors(self) -> None:
        msg_age, _ = translate_exception(RuntimeError("Sign in to confirm your age"))
        assert "age-restricted" in msg_age.lower()

        msg_429, _ = translate_exception(RuntimeError("HTTP Error 429: Too Many Requests"))
        assert "rate-limiting" in msg_429.lower()

        msg_space, _ = translate_exception(OSError("No space left on device"))
        assert "disk space" in msg_space.lower()

        msg_bot_curly, _ = translate_exception(RuntimeError("Sign in to confirm you’re not a bot"))
        assert "cookies" in msg_bot_curly.lower() and "verification" in msg_bot_curly.lower()

        msg_bot_straight, _ = translate_exception(RuntimeError("Sign in to confirm you're not a bot"))
        assert "cookies" in msg_bot_straight.lower() and "verification" in msg_bot_straight.lower()

        msg_chrome_db, _ = translate_exception(RuntimeError("Could not copy Chrome cookie database"))
        assert "firefox" in msg_chrome_db.lower() and "cookies.txt" in msg_chrome_db.lower()

        msg_dpapi, _ = translate_exception(RuntimeError("Failed to decrypt with DPAPI"))
        assert "firefox" in msg_dpapi.lower() and "cookies.txt" in msg_dpapi.lower()

"""Bounded background job queue, deterministic state machine, cancellation, and SSE broadcaster."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.core.config import SettingsStore
from app.core.errors import AppError, JobCancelledError, JobNotFoundError, translate_exception
from app.core.paths import reveal_in_file_manager, validate_media_url, verify_output_directory
from app.models.schemas import (
    DownloadCreateRequest,
    EnqueueResponse,
    JobRecord,
    JobStatus,
)
from app.services.media_engine import MediaEngine

logger = logging.getLogger(__name__)

MAX_HISTORY_RECORDS = 200
PROGRESS_THROTTLE_SECONDS = 0.15

# Deterministic finite-state transition table
VALID_TRANSITIONS: Dict[JobStatus, Set[JobStatus]] = {
    JobStatus.QUEUED: {JobStatus.FETCHING, JobStatus.DOWNLOADING, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.FETCHING: {
        JobStatus.DOWNLOADING,
        JobStatus.CONVERTING,
        JobStatus.COMPLETED,
        JobStatus.CANCELLED,
        JobStatus.FAILED,
    },
    JobStatus.DOWNLOADING: {
        JobStatus.CONVERTING,
        JobStatus.COMPLETED,
        JobStatus.CANCELLED,
        JobStatus.FAILED,
    },
    JobStatus.CONVERTING: {JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.COMPLETED: set(),
    JobStatus.FAILED: {JobStatus.QUEUED},
    JobStatus.CANCELLED: {JobStatus.QUEUED},
}

TERMINAL_STATES: Set[JobStatus] = {
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.CANCELLED,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class JobManager:
    """Manages media download jobs, worker concurrency, cancellation, and SSE fanout."""

    def __init__(
        self,
        settings_store: SettingsStore,
        media_engine: Optional[MediaEngine] = None,
    ) -> None:
        self._settings_store = settings_store
        self._engine = media_engine or MediaEngine()
        self._lock = threading.RLock()
        self._jobs: Dict[str, JobRecord] = {}
        self._job_order: List[str] = []
        self._cancel_events: Dict[str, threading.Event] = {}
        self._last_progress_emit: Dict[str, float] = {}

        max_workers = self._settings_store.get().max_concurrent_downloads
        self._max_workers = max_workers
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="media-worker",
        )
        self._shutting_down = False

        # SSE subscribers (managed on the FastAPI asyncio event loop)
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._subscribers: Set[asyncio.Queue] = set()

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def reconfigure_concurrency(self, max_workers: int) -> None:
        """Resize the worker pool cleanly for subsequent jobs."""
        clamped = max(1, min(4, max_workers))
        with self._lock:
            if clamped == self._max_workers or self._shutting_down:
                return
            old_executor = self._executor
            self._max_workers = clamped
            self._executor = ThreadPoolExecutor(
                max_workers=clamped,
                thread_name_prefix="media-worker",
            )
            # Let in-flight tasks on old executor drain without blocking the request
            old_executor.shutdown(wait=False)

    def shutdown(self) -> None:
        """Signal all active jobs to cancel and shut down workers cleanly."""
        with self._lock:
            self._shutting_down = True
            for ev in self._cancel_events.values():
                ev.set()
        self._executor.shutdown(wait=True, cancel_futures=True)

    # --- SSE Subscription Management ---

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers.discard(queue)

    def _broadcast(self, event_type: str, payload: Any) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        message = json.dumps({"event": event_type, "data": payload}, default=str)
        with self._lock:
            targets = list(self._subscribers)

        def _dispatch() -> None:
            for q in targets:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    q.put_nowait(message)
                except asyncio.QueueFull:
                    pass

        try:
            loop.call_soon_threadsafe(_dispatch)
        except RuntimeError:
            pass

    # --- State Transitions & History Bounding ---

    def _transition(
        self,
        job_id: str,
        new_status: JobStatus,
        *,
        stage_label: Optional[str] = None,
        error_message: Optional[str] = None,
        error_details: Optional[str] = None,
        progress_percent: Optional[float] = None,
    ) -> Optional[JobRecord]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None

            if job.status != new_status:
                allowed = VALID_TRANSITIONS.get(job.status, set())
                if new_status not in allowed:
                    logger.debug(
                        "Ignored invalid transition for job %s: %s -> %s",
                        job_id,
                        job.status.value,
                        new_status.value,
                    )
                    return job.model_copy(deep=True)
                job.status = new_status

            if stage_label is not None:
                job.stage_label = stage_label
            if error_message is not None:
                job.error_message = error_message
            if error_details is not None:
                job.error_details = error_details
            if progress_percent is not None:
                job.progress_percent = max(0.0, min(100.0, progress_percent))

            job.updated_at = _utc_now()
            snapshot = job.model_copy(deep=True)

        self._broadcast("job_updated", snapshot.model_dump(mode="json"))
        return snapshot

    def _prune_history_locked(self) -> None:
        """Keep total finished job records bounded by MAX_HISTORY_RECORDS."""
        finished_ids = [
            jid for jid in self._job_order if jid in self._jobs and self._jobs[jid].status in TERMINAL_STATES
        ]
        excess = len(finished_ids) - MAX_HISTORY_RECORDS
        if excess <= 0:
            return
        for stale_id in finished_ids[:excess]:
            self._jobs.pop(stale_id, None)
            self._cancel_events.pop(stale_id, None)
            self._last_progress_emit.pop(stale_id, None)
            if stale_id in self._job_order:
                self._job_order.remove(stale_id)

    # --- Public Queue Operations ---

    def list_jobs(self) -> List[JobRecord]:
        with self._lock:
            return [
                self._jobs[jid].model_copy(deep=True)
                for jid in reversed(self._job_order)
                if jid in self._jobs
            ]

    def get_job(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' was not found.")
            return job.model_copy(deep=True)

    def enqueue(self, req: DownloadCreateRequest) -> EnqueueResponse:
        settings = self._settings_store.get()
        target_dir = verify_output_directory(
            req.output_dir or settings.output_dir, create_if_missing=True
        )

        # Validate all submitted URLs first so malformed lines fail fast with clear feedback
        validated_urls = [validate_media_url(u) for u in req.urls]

        expanded_items: List[tuple] = []
        warnings: List[str] = []
        for url in validated_urls:
            items, warn = self._engine.expand_url_if_playlist(url, req.expand_playlists)
            expanded_items.extend(items)
            if warn:
                warnings.append(warn)

        created_jobs: List[JobRecord] = []
        now = _utc_now()

        with self._lock:
            if self._shutting_down:
                raise AppError("Server is shutting down and not accepting new jobs.", status_code=503)

            for item_url, item_title, item_uploader, item_duration in expanded_items:
                job_id = uuid.uuid4().hex[:12]
                job = JobRecord(
                    id=job_id,
                    url=item_url,
                    title=item_title or item_url,
                    uploader=item_uploader,
                    duration_seconds=item_duration,
                    mode=req.mode,
                    video_quality=req.video_quality,
                    video_container=req.video_container,
                    audio_bitrate=req.audio_bitrate,
                    embed_metadata=req.embed_metadata,
                    embed_thumbnail=req.embed_thumbnail,
                    output_dir=str(target_dir),
                    status=JobStatus.QUEUED,
                    stage_label="Queued",
                    progress_percent=0.0,
                    created_at=now,
                    updated_at=now,
                )
                self._jobs[job_id] = job
                self._job_order.append(job_id)
                self._cancel_events[job_id] = threading.Event()
                snapshot = job.model_copy(deep=True)
                created_jobs.append(snapshot)
                self._executor.submit(self._run_job, job_id)

            self._prune_history_locked()

        for job in created_jobs:
            self._broadcast("job_updated", job.model_dump(mode="json"))

        return EnqueueResponse(jobs=created_jobs, warnings=warnings)

    def cancel_job(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' was not found.")
            if job.status in TERMINAL_STATES:
                return job.model_copy(deep=True)
            ev = self._cancel_events.get(job_id)
            if ev is not None:
                ev.set()
            if job.status == JobStatus.QUEUED:
                job.status = JobStatus.CANCELLED
                job.stage_label = "Cancelled"
                job.error_message = None
                job.updated_at = _utc_now()
            else:
                job.stage_label = "Cancelling..."
                job.updated_at = _utc_now()
            snapshot = job.model_copy(deep=True)

        self._broadcast("job_updated", snapshot.model_dump(mode="json"))
        return snapshot

    def retry_job(self, job_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' was not found.")
            if job.status not in (JobStatus.FAILED, JobStatus.CANCELLED):
                return job.model_copy(deep=True)

            job.status = JobStatus.QUEUED
            job.stage_label = "Queued"
            job.progress_percent = 0.0
            job.downloaded_bytes = None
            job.total_bytes = None
            job.speed_bytes_per_sec = None
            job.eta_seconds = None
            job.error_message = None
            job.error_details = None
            job.output_filename = None
            job.output_path = None
            job.file_size_bytes = None
            job.updated_at = _utc_now()

            self._cancel_events[job_id] = threading.Event()
            self._last_progress_emit.pop(job_id, None)
            snapshot = job.model_copy(deep=True)
            self._executor.submit(self._run_job, job_id)

        self._broadcast("job_updated", snapshot.model_dump(mode="json"))
        return snapshot

    def remove_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise JobNotFoundError(f"Job '{job_id}' was not found.")
            if job.status not in TERMINAL_STATES:
                raise AppError(
                    "Cancel the active download before removing it from the list.",
                    status_code=409,
                )
            self._jobs.pop(job_id, None)
            self._cancel_events.pop(job_id, None)
            self._last_progress_emit.pop(job_id, None)
            if job_id in self._job_order:
                self._job_order.remove(job_id)

        self._broadcast("job_removed", {"id": job_id})

    def clear_finished(self) -> int:
        removed_ids: List[str] = []
        with self._lock:
            for jid in list(self._job_order):
                job = self._jobs.get(jid)
                if job and job.status in TERMINAL_STATES:
                    removed_ids.append(jid)
                    self._jobs.pop(jid, None)
                    self._cancel_events.pop(jid, None)
                    self._last_progress_emit.pop(jid, None)
                    self._job_order.remove(jid)

        if removed_ids:
            self._broadcast("jobs_cleared", {"ids": removed_ids})
        return len(removed_ids)

    def reveal_job_file(self, job_id: str) -> None:
        job = self.get_job(job_id)
        target = Path(job.output_path) if job.output_path else Path(job.output_dir)
        reveal_in_file_manager(target)

    # --- Background Worker Execution ---

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            cancel_event = self._cancel_events.get(job_id)
            if job is None or cancel_event is None:
                return
            if cancel_event.is_set() or job.status == JobStatus.CANCELLED:
                self._transition(job_id, JobStatus.CANCELLED, stage_label="Cancelled")
                return
            job_snapshot = job.model_copy(deep=True)

        def on_stage(status_key: str, label: str) -> None:
            status_map = {
                "fetching": JobStatus.FETCHING,
                "downloading": JobStatus.DOWNLOADING,
                "converting": JobStatus.CONVERTING,
            }
            mapped = status_map.get(status_key, JobStatus.DOWNLOADING)
            self._transition(job_id, mapped, stage_label=label)

        def on_metadata(
            title: str,
            uploader: Optional[str],
            thumbnail_url: Optional[str],
            duration_seconds: Optional[int],
        ) -> None:
            with self._lock:
                rec = self._jobs.get(job_id)
                if rec is None:
                    return
                rec.title = title
                rec.uploader = uploader
                rec.thumbnail_url = thumbnail_url
                rec.duration_seconds = duration_seconds
                rec.updated_at = _utc_now()
                snap = rec.model_copy(deep=True)
            self._broadcast("job_updated", snap.model_dump(mode="json"))

        def on_progress(
            percent: float,
            downloaded: Optional[int],
            total: Optional[int],
            speed: Optional[float],
            eta: Optional[int],
        ) -> None:
            now_mono = time.monotonic()
            with self._lock:
                rec = self._jobs.get(job_id)
                if rec is None:
                    return
                rec.progress_percent = max(0.0, min(100.0, round(percent, 1)))
                rec.downloaded_bytes = downloaded
                rec.total_bytes = total
                rec.speed_bytes_per_sec = speed
                rec.eta_seconds = eta
                rec.updated_at = _utc_now()

                last_emit = self._last_progress_emit.get(job_id, 0.0)
                if percent < 100.0 and (now_mono - last_emit) < PROGRESS_THROTTLE_SECONDS:
                    return
                self._last_progress_emit[job_id] = now_mono
                snap = rec.model_copy(deep=True)

            self._broadcast("job_updated", snap.model_dump(mode="json"))

        try:
            result = self._engine.download_media(
                job_id=job_id,
                raw_url=job_snapshot.url,
                mode=job_snapshot.mode,
                video_quality=job_snapshot.video_quality,
                video_container=job_snapshot.video_container,
                audio_bitrate=job_snapshot.audio_bitrate,
                embed_metadata=job_snapshot.embed_metadata,
                embed_thumbnail=job_snapshot.embed_thumbnail,
                output_dir_str=job_snapshot.output_dir,
                cancel_event=cancel_event,
                on_stage=on_stage,
                on_metadata=on_metadata,
                on_progress=on_progress,
            )

            with self._lock:
                rec = self._jobs.get(job_id)
                if rec is not None:
                    rec.title = result.title
                    rec.uploader = result.uploader
                    rec.thumbnail_url = result.thumbnail_url
                    rec.duration_seconds = result.duration_seconds
                    rec.output_path = str(result.output_path)
                    rec.output_filename = result.output_filename
                    rec.file_size_bytes = result.file_size_bytes
                    rec.speed_bytes_per_sec = None
                    rec.eta_seconds = 0
                    rec.error_message = None
                    rec.error_details = None

            self._transition(
                job_id,
                JobStatus.COMPLETED,
                stage_label="Completed",
                progress_percent=100.0,
            )

        except JobCancelledError:
            self._transition(
                job_id,
                JobStatus.CANCELLED,
                stage_label="Cancelled",
                error_message=None,
                error_details=None,
            )
        except Exception as exc:
            logger.exception("Job %s failed: %s", job_id, exc)
            user_msg, details = translate_exception(exc)
            self._transition(
                job_id,
                JobStatus.FAILED,
                stage_label="Failed",
                error_message=user_msg,
                error_details=details,
            )

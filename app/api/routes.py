"""Thin REST & SSE endpoints delegating all business logic to services."""

from __future__ import annotations

import asyncio
import json
from typing import AsyncGenerator, List, Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from app.core.dependencies import build_health_report
from app.core.paths import browse_directory, create_subdirectory
from app.models.schemas import (
    ActionMessageResponse,
    AppSettings,
    BrowseResponse,
    CookiesUploadRequest,
    CreateFolderRequest,
    DownloadCreateRequest,
    EnqueueResponse,
    HealthResponse,
    InspectRequest,
    InspectResponse,
    JobRecord,
    SettingsUpdateRequest,
)

router = APIRouter(prefix="/api", tags=["api"])


@router.get("/health", response_model=HealthResponse)
async def get_health() -> HealthResponse:
    """Return startup/runtime health for yt-dlp, FFmpeg, mutagen, and Pillow."""
    return await asyncio.to_thread(build_health_report)


@router.get("/settings", response_model=AppSettings)
async def get_settings(request: Request) -> AppSettings:
    """Return persisted user preferences."""
    return request.app.state.settings_store.get()


@router.put("/settings", response_model=AppSettings)
async def update_settings(payload: SettingsUpdateRequest, request: Request) -> AppSettings:
    """Validate and persist updated user settings."""
    updated = await asyncio.to_thread(request.app.state.settings_store.update, payload)
    if payload.max_concurrent_downloads is not None:
        request.app.state.job_manager.reconfigure_concurrency(updated.max_concurrent_downloads)
    return updated


@router.post("/cookies", response_model=AppSettings)
async def upload_cookies(payload: CookiesUploadRequest, request: Request) -> AppSettings:
    """Validate and save an uploaded Netscape cookies.txt file."""
    return await asyncio.to_thread(
        request.app.state.settings_store.save_cookies_file, payload.content
    )


@router.delete("/cookies", response_model=AppSettings)
async def delete_cookies(request: Request) -> AppSettings:
    """Clear stored cookies and reset YouTube cookie source to none."""
    return await asyncio.to_thread(request.app.state.settings_store.clear_cookies)


@router.post("/inspect", response_model=InspectResponse)
async def inspect_media(payload: InspectRequest, request: Request) -> InspectResponse:
    """Probe URL metadata and playlist entries without downloading media."""
    return await asyncio.to_thread(request.app.state.media_engine.inspect_url, payload.url)


@router.get("/jobs", response_model=List[JobRecord])
async def list_jobs(request: Request) -> List[JobRecord]:
    """Return all tracked download jobs (newest first)."""
    return request.app.state.job_manager.list_jobs()


@router.post("/jobs", response_model=EnqueueResponse, status_code=201)
async def create_jobs(payload: DownloadCreateRequest, request: Request) -> EnqueueResponse:
    """Enqueue one or more URLs (with optional playlist expansion)."""
    return await asyncio.to_thread(request.app.state.job_manager.enqueue, payload)


@router.post("/jobs/{job_id}/cancel", response_model=JobRecord)
async def cancel_job(job_id: str, request: Request) -> JobRecord:
    """Cancel a queued or running job."""
    return request.app.state.job_manager.cancel_job(job_id)


@router.post("/jobs/{job_id}/retry", response_model=JobRecord)
async def retry_job(job_id: str, request: Request) -> JobRecord:
    """Retry a failed or cancelled job."""
    return request.app.state.job_manager.retry_job(job_id)


@router.delete("/jobs/{job_id}", response_model=ActionMessageResponse)
async def delete_job(job_id: str, request: Request) -> ActionMessageResponse:
    """Remove a finished job from the queue list."""
    request.app.state.job_manager.remove_job(job_id)
    return ActionMessageResponse(ok=True, message="Job removed from history.")


@router.post("/jobs/clear", response_model=ActionMessageResponse)
async def clear_finished_jobs(request: Request) -> ActionMessageResponse:
    """Clear all completed, failed, and cancelled jobs."""
    count = request.app.state.job_manager.clear_finished()
    return ActionMessageResponse(ok=True, message=f"Cleared {count} finished item(s).")


@router.post("/jobs/{job_id}/reveal", response_model=ActionMessageResponse)
async def reveal_job(job_id: str, request: Request) -> ActionMessageResponse:
    """Open the downloaded file or its output directory in the OS file manager."""
    await asyncio.to_thread(request.app.state.job_manager.reveal_job_file, job_id)
    return ActionMessageResponse(ok=True, message="Opened in file manager.")


@router.get("/fs/browse", response_model=BrowseResponse)
async def fs_browse(path: Optional[str] = Query(default=None)) -> BrowseResponse:
    """Browse local directories for the cross-platform Folder Browser modal."""
    return await asyncio.to_thread(browse_directory, path)


@router.post("/fs/mkdir", response_model=BrowseResponse)
async def fs_mkdir(payload: CreateFolderRequest) -> BrowseResponse:
    """Create a safe subfolder inside the selected parent directory and browse into it."""
    created = await asyncio.to_thread(create_subdirectory, payload.parent_path, payload.folder_name)
    return await asyncio.to_thread(browse_directory, str(created))


@router.get("/events")
async def stream_events(request: Request) -> StreamingResponse:
    """Server-Sent Events stream for live job progress and queue state transitions."""
    job_manager = request.app.state.job_manager
    queue = job_manager.subscribe()

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            # Send initial full snapshot on connect
            snapshot = [job.model_dump(mode="json") for job in job_manager.list_jobs()]
            init_payload = json.dumps({"event": "snapshot", "data": snapshot})
            yield f"data: {init_payload}\n\n"

            while True:
                if await request.is_disconnected():
                    break
                try:
                    raw_msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"data: {raw_msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            job_manager.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

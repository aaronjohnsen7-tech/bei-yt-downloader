"""FastAPI application factory, lifespan hooks, static UI mounting, and global error handlers."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api.routes import router as api_router
from app.core.config import BUNDLE_ROOT, SettingsStore, configure_logging
from app.core.dependencies import build_health_report
from app.core.errors import AppError
from app.services.job_manager import JobManager
from app.services.media_engine import MediaEngine

logger = logging.getLogger(__name__)
STATIC_DIR = BUNDLE_ROOT / "app" / "static"


def create_app(
    *,
    settings_path: Optional[Path] = None,
    media_engine: Optional[MediaEngine] = None,
) -> FastAPI:
    """Create and wire the FastAPI application instance."""
    configure_logging()

    settings_store = SettingsStore(settings_path=settings_path)
    engine = media_engine or MediaEngine(settings_store=settings_store)
    job_manager = JobManager(settings_store=settings_store, media_engine=engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        loop = asyncio.get_running_loop()
        job_manager.set_event_loop(loop)
        health = build_health_report()
        logger.info(
            "Startup complete | v%s | yt-dlp=%s | ffmpeg=%s (%s)",
            __version__,
            health.ytdlp_version or "missing",
            "ok" if health.ffmpeg_available else "missing",
            health.ffmpeg_source.value,
        )
        yield
        logger.info("Shutting down worker pool and cancelling active jobs...")
        job_manager.shutdown()

    app = FastAPI(
        title="Bei YT Downloader — Local Media Downloader & Audio Converter",
        version=__version__,
        lifespan=lifespan,
    )

    app.state.settings_store = settings_store
    app.state.media_engine = engine
    app.state.job_manager = job_manager

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": exc.error_code,
                "message": exc.user_message,
                "details": exc.details,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        first_err = exc.errors()[0] if exc.errors() else {}
        msg = first_err.get("msg") or "Invalid request payload."
        return JSONResponse(
            status_code=422,
            content={
                "error": "validation_error",
                "message": str(msg),
                "details": str(exc.errors()),
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content={
                "error": "internal_error",
                "message": "An unexpected server error occurred. Please check the application logs.",
                "details": f"{type(exc).__name__}: {exc}",
            },
        )

    app.include_router(api_router)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def serve_index() -> FileResponse:
        return FileResponse(str(STATIC_DIR / "index.html"))

    return app


app = create_app()

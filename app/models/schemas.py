"""Pydantic v2 schemas and enums shared across API, services, and frontend."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class MediaMode(str, Enum):
    AUDIO_MP3 = "audio_mp3"
    VIDEO = "video"


class VideoQuality(str, Enum):
    BEST = "best"
    UHD_4K = "2160"
    FHD_1080 = "1080"
    HD_720 = "720"
    SD_480 = "480"


class VideoContainer(str, Enum):
    MP4 = "mp4"
    MKV = "mkv"


class AudioBitrate(str, Enum):
    KBPS_320 = "320"
    KBPS_256 = "256"
    KBPS_192 = "192"
    KBPS_128 = "128"


class JobStatus(str, Enum):
    QUEUED = "queued"
    FETCHING = "fetching"
    DOWNLOADING = "downloading"
    CONVERTING = "converting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FFmpegSource(str, Enum):
    LOCAL_BIN = "local_bin"
    SYSTEM = "system"
    IMAGEIO_FFMPEG = "imageio_ffmpeg"
    MISSING = "missing"


class CookieBrowser(str, Enum):
    NONE = "none"
    FIREFOX = "firefox"
    CHROME = "chrome"
    EDGE = "edge"
    BRAVE = "brave"
    OPERA = "opera"
    VIVALDI = "vivaldi"
    SAFARI = "safari"
    FILE = "file"


class HealthResponse(BaseModel):
    status: str = "ok"
    app_version: str
    os_name: str
    python_version: str
    python_supported_for_latest_ytdlp: bool = True
    ytdlp_available: bool
    ytdlp_version: Optional[str] = None
    js_runtime_available: bool = False
    js_runtime_name: Optional[str] = None
    js_runtime_path: Optional[str] = None
    ffmpeg_available: bool
    ffmpeg_source: FFmpegSource
    ffmpeg_version: Optional[str] = None
    ffmpeg_path: Optional[str] = None
    ffprobe_available: bool = False
    mutagen_available: bool = False
    pillow_available: bool = False
    install_instructions: Dict[str, str] = Field(default_factory=dict)
    youtube_runtime_warning: Optional[str] = None


class AppSettings(BaseModel):
    output_dir: str
    default_mode: MediaMode = MediaMode.AUDIO_MP3
    default_video_quality: VideoQuality = VideoQuality.FHD_1080
    default_video_container: VideoContainer = VideoContainer.MP4
    default_audio_bitrate: AudioBitrate = AudioBitrate.KBPS_320
    embed_metadata: bool = True
    embed_thumbnail: bool = True
    expand_playlists: bool = True
    max_concurrent_downloads: int = Field(default=2, ge=1, le=4)
    cookies_source: CookieBrowser = CookieBrowser.NONE
    cookies_file: Optional[str] = None


class SettingsUpdateRequest(BaseModel):
    output_dir: Optional[str] = None
    default_mode: Optional[MediaMode] = None
    default_video_quality: Optional[VideoQuality] = None
    default_video_container: Optional[VideoContainer] = None
    default_audio_bitrate: Optional[AudioBitrate] = None
    embed_metadata: Optional[bool] = None
    embed_thumbnail: Optional[bool] = None
    expand_playlists: Optional[bool] = None
    max_concurrent_downloads: Optional[int] = Field(default=None, ge=1, le=4)
    cookies_source: Optional[CookieBrowser] = None
    cookies_file: Optional[str] = None


class CookiesUploadRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=5_000_000)


class InspectRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=4096)


class PlaylistEntryPreview(BaseModel):
    index: int
    id: Optional[str] = None
    title: str
    url: str
    duration_seconds: Optional[int] = None
    uploader: Optional[str] = None


class InspectResponse(BaseModel):
    url: str
    is_playlist: bool = False
    title: str
    uploader: Optional[str] = None
    duration_seconds: Optional[int] = None
    thumbnail_url: Optional[str] = None
    extractor: Optional[str] = None
    available_heights: List[int] = Field(default_factory=list)
    entry_count: int = 1
    entries: List[PlaylistEntryPreview] = Field(default_factory=list)


class DownloadCreateRequest(BaseModel):
    urls: List[str] = Field(..., min_length=1, max_length=200)
    mode: MediaMode = MediaMode.AUDIO_MP3
    video_quality: VideoQuality = VideoQuality.FHD_1080
    video_container: VideoContainer = VideoContainer.MP4
    audio_bitrate: AudioBitrate = AudioBitrate.KBPS_320
    embed_metadata: bool = True
    embed_thumbnail: bool = True
    expand_playlists: bool = True
    output_dir: Optional[str] = None

    @field_validator("urls")
    @classmethod
    def strip_and_filter_urls(cls, v: List[str]) -> List[str]:
        cleaned = [item.strip() for item in v if item and item.strip()]
        if not cleaned:
            raise ValueError("Please enter at least one valid URL.")
        return cleaned


class JobRecord(BaseModel):
    id: str
    url: str
    title: str
    uploader: Optional[str] = None
    thumbnail_url: Optional[str] = None
    duration_seconds: Optional[int] = None
    mode: MediaMode
    video_quality: VideoQuality
    video_container: VideoContainer = VideoContainer.MP4
    audio_bitrate: AudioBitrate
    embed_metadata: bool = True
    embed_thumbnail: bool = True
    output_dir: str
    status: JobStatus = JobStatus.QUEUED
    stage_label: str = "Queued"
    progress_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    downloaded_bytes: Optional[int] = None
    total_bytes: Optional[int] = None
    speed_bytes_per_sec: Optional[float] = None
    eta_seconds: Optional[int] = None
    output_filename: Optional[str] = None
    output_path: Optional[str] = None
    file_size_bytes: Optional[int] = None
    error_message: Optional[str] = None
    error_details: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class EnqueueResponse(BaseModel):
    jobs: List[JobRecord]
    warnings: List[str] = Field(default_factory=list)


class DirectoryEntry(BaseModel):
    name: str
    path: str
    is_dir: bool = True


class QuickShortcut(BaseModel):
    label: str
    path: str


class BrowseResponse(BaseModel):
    current_path: str
    parent_path: Optional[str] = None
    is_root: bool = False
    writable: bool = True
    entries: List[DirectoryEntry] = Field(default_factory=list)
    shortcuts: List[QuickShortcut] = Field(default_factory=list)
    breadcrumbs: List[QuickShortcut] = Field(default_factory=list)


class CreateFolderRequest(BaseModel):
    parent_path: str = Field(..., min_length=1)
    folder_name: str = Field(..., min_length=1, max_length=120)


class ActionMessageResponse(BaseModel):
    ok: bool = True
    message: str

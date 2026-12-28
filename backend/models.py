from __future__ import annotations
from typing import Literal, Optional
from pydantic import BaseModel, Field

TaskStatus = Literal[
    "queued",
    "downloading",
    "merging",
    "processing",
    "paused",
    "completed",
    "error",
    "canceled",
]
TaskType = Literal["http", "video"]
DownloadProfile = Literal[
    "auto",
    "video",
    "audio",
    "presentations",
    "documents",
    "spreadsheets",
    "images",
    "raw",
]


class SegmentInfo(BaseModel):
    index: int
    start: int
    end: int
    downloaded: int = 0
    done: bool = False


class PostProcessOptions(BaseModel):
    enabled: bool = False
    mode: Optional[Literal["video", "audio", "image", "text", "archive"]] = None
    output_format: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    resolution: Optional[str] = None  # "1080", "720", "480", "360"
    mute_audio: bool = False
    speed: float = Field(default=1.0, ge=0.25, le=4.0)
    crop_aspect: Optional[str] = None  # "16:9", "9:16", "1:1", "4:3"
    brightness: float = Field(default=0.0, ge=-0.5, le=0.5)
    contrast: float = Field(default=1.0, ge=0.5, le=2.0)
    saturation: float = Field(default=1.0, ge=0.0, le=2.0)
    watermark_text: Optional[str] = None
    watermark_pos: str = "bottom-right"
    watermark_size: int = Field(default=28, ge=10, le=120)
    watermark_color: str = "#FFFFFF"
    flip_h: bool = False
    flip_v: bool = False
    audio_bitrate: Optional[str] = None  # "320k", "192k", "128k"
    volume_db: float = Field(default=0.0, ge=-20.0, le=20.0)
    resize_width: Optional[int] = None
    resize_height: Optional[int] = None
    image_quality: int = Field(default=88, ge=10, le=100)
    rotate_deg: int = 0  # 0, 90, 180, 270
    grayscale: bool = False
    auto_extract: bool = False
    keep_original: bool = True


class DownloadTask(BaseModel):
    id: str
    url: str
    filename: str
    save_dir: str
    filepath: str = ""
    task_type: TaskType = "http"
    download_profile: DownloadProfile = "auto"
    category: str = "other"
    status: TaskStatus = "queued"
    total_bytes: int = 0
    downloaded_bytes: int = 0
    progress: float = 0.0
    speed: float = 0.0  # bytes/sec
    eta: Optional[int] = None  # seconds
    connections: int = 8
    supports_range: bool = False
    segments: list[SegmentInfo] = Field(default_factory=list)
    format_id: Optional[str] = None
    audio_only: bool = False
    audio_format: Optional[str] = None  # mp3, m4a, wav, flac, ogg
    download_subtitles: bool = False
    export_format: Optional[str] = None  # md, txt, html, docx, pdf, pptx, xlsx...
    organize_by_category: Optional[bool] = None
    thumbnail: Optional[str] = None
    referer: Optional[str] = None
    cookies: Optional[str] = None
    post_process: Optional[PostProcessOptions] = None
    post_process_note: Optional[str] = None
    error: Optional[str] = None
    created_at: float
    updated_at: float
    completed_at: Optional[float] = None


class AddDownloadRequest(BaseModel):
    url: str
    filename: Optional[str] = None
    save_dir: Optional[str] = None
    connections: Optional[int] = Field(default=None, ge=1, le=32)
    task_type: Optional[TaskType] = None
    download_profile: DownloadProfile = "auto"
    format_id: Optional[str] = None
    audio_only: bool = False
    audio_format: Optional[str] = None
    download_subtitles: bool = False
    export_format: Optional[str] = None
    organize_by_category: Optional[bool] = None
    thumbnail: Optional[str] = None
    referer: Optional[str] = None
    cookies: Optional[str] = None
    cookie_entries: Optional[list[dict]] = None
    browser_ua: Optional[str] = None
    post_process: Optional[PostProcessOptions] = None
    auto_start: bool = True


class BatchDownloadRequest(BaseModel):
    urls: list[str]
    save_dir: Optional[str] = None
    connections: Optional[int] = Field(default=None, ge=1, le=32)
    download_profile: DownloadProfile = "auto"
    organize_by_category: Optional[bool] = None
    cookie_entries: Optional[list[dict]] = None
    browser_ua: Optional[str] = None


class AnalyzeRequest(BaseModel):
    url: str
    referer: Optional[str] = None
    cookies: Optional[str] = None
    cookie_entries: Optional[list[dict]] = None
    browser_ua: Optional[str] = None
    download_profile: DownloadProfile = "auto"


class RenameRequest(BaseModel):
    new_filename: str


class LocalEditRequest(BaseModel):
    filepath: str
    options: PostProcessOptions


class TextSaveRequest(BaseModel):
    filepath: str
    content: str
    save_as_copy: bool = False


class SettingsModel(BaseModel):
    download_dir: str
    default_connections: int = Field(default=8, ge=1, le=32)
    max_concurrent_downloads: int = Field(default=3, ge=1, le=10)
    speed_limit_kbps: int = Field(default=0, ge=0)  # 0 = unlimited
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    )
    auto_detect_social: bool = True
    organize_by_category: bool = False
    theme: str = "dark"

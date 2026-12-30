from pathlib import Path
import os
import shutil
import sys

APP_NAME = "HyperDM"
APP_VERSION = "2.15.0"

IS_FROZEN = bool(getattr(sys, "frozen", False))
DATA_DIR = Path.home() / ".hyperdm"
DATA_DIR.mkdir(parents=True, exist_ok=True)
LIVE_UPDATE_DIR = DATA_DIR / "live_update"


def _resolve_base_dir() -> Path:
    if IS_FROZEN:
        exe_dir = Path(sys.executable).resolve().parent
        # 1. Running inside repo root OR inside HyperDM_App/ subfolder of repo
        for candidate in (exe_dir, exe_dir.parent):
            if (candidate / "frontend" / "index.html").is_file() and (candidate / "backend" / "server.py").is_file():
                return candidate
        # 2. Running standalone App that has pulled an online GitHub update into ~/.hyperdm/live_update
        if (LIVE_UPDATE_DIR / "frontend" / "index.html").is_file():
            return LIVE_UPDATE_DIR
        # 3. Bundled All-in-One assets inside PyInstaller _MEIPASS / _internal
        if hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS)
        return exe_dir
    return Path(__file__).resolve().parent.parent


BASE_DIR = _resolve_base_dir()

DB_PATH = DATA_DIR / "hyperdm.db"
TEMP_DIR = DATA_DIR / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_DOWNLOAD_DIR = str(Path.home() / "Downloads" / "HyperDM")
os.makedirs(DEFAULT_DOWNLOAD_DIR, exist_ok=True)

CATEGORIES = {
    "video": {
        "label": "Video & Phim",
        "folder": "Video",
        "extensions": {
            ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
            ".ts", ".3gp", ".mpeg", ".mpg", ".ogv", ".vob", ".m3u8", ".mpd",
        },
    },
    "audio": {
        "label": "Âm thanh & Nhạc",
        "folder": "Am_thanh",
        "extensions": {
            ".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".opus",
            ".aiff", ".aif", ".mid", ".midi", ".amr", ".alac",
        },
    },
    "presentations": {
        "label": "Trình chiếu (Slide)",
        "folder": "Trinh_chieu",
        "extensions": {
            ".ppt", ".pptx", ".odp", ".key", ".pps", ".ppsx", ".potx", ".ppsm",
        },
    },
    "documents": {
        "label": "Văn bản & Tài liệu",
        "folder": "Van_ban",
        "extensions": {
            ".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".epub",
            ".mobi", ".azw3", ".djvu", ".pages", ".tex", ".srt", ".vtt", ".ass", ".sub",
        },
    },
    "spreadsheets": {
        "label": "Bảng tính & Dữ liệu",
        "folder": "Bang_tinh",
        "extensions": {
            ".xls", ".xlsx", ".xlsm", ".ods", ".csv", ".tsv", ".numbers",
            ".json", ".xml", ".yaml", ".yml", ".sql", ".parquet", ".db", ".sqlite",
        },
    },
    "images": {
        "label": "Hình ảnh & Thiết kế",
        "folder": "Hinh_anh",
        "extensions": {
            ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".ico",
            ".tiff", ".tif", ".avif", ".heic", ".heif", ".psd", ".ai", ".eps", ".fig",
        },
    },
    "compressed": {
        "label": "Tệp nén & Ảnh đĩa",
        "folder": "Tep_nen",
        "extensions": {
            ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".tgz",
            ".zst", ".iso", ".img", ".dmg", ".cab",
        },
    },
    "programs": {
        "label": "Phần mềm & Ứng dụng",
        "folder": "Phan_mem",
        "extensions": {
            ".exe", ".msi", ".msix", ".appx", ".pkg", ".deb", ".rpm", ".apk",
            ".xapk", ".ipa", ".appimage", ".jar", ".bat", ".cmd", ".ps1", ".sh",
        },
    },
    "code": {
        "label": "Mã nguồn, Font & 3D",
        "folder": "Ma_nguon",
        "extensions": {
            ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css", ".scss",
            ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".php", ".rb", ".swift", ".kt",
            ".ttf", ".otf", ".woff", ".woff2", ".obj", ".fbx", ".stl", ".glb", ".gltf", ".blend",
        },
    },
}

SOCIAL_DOMAINS = (
    # Major video & short-video platforms
    "youtube.com",
    "youtu.be",
    "music.youtube.com",
    "tiktok.com",
    "vt.tiktok.com",
    "vm.tiktok.com",
    "douyin.com",
    "v.douyin.com",
    "facebook.com",
    "fb.watch",
    "fb.com",
    "instagram.com",
    "threads.net",
    "threads.com",
    "twitter.com",
    "x.com",
    "pinterest.com",
    "pin.it",
    "reddit.com",
    "v.redd.it",
    "redd.it",
    "snapchat.com",
    "xiaohongshu.com",
    "xhslink.com",
    "kuaishou.com",
    "kwai.com",
    "weibo.com",
    "likee.video",
    # Long-form, livestream, indie & global video platforms
    "vimeo.com",
    "dailymotion.com",
    "dai.ly",
    "bilibili.com",
    "b23.tv",
    "twitch.tv",
    "clips.twitch.tv",
    "kick.com",
    "rumble.com",
    "odysee.com",
    "streamable.com",
    "loom.com",
    "wistia.com",
    "ok.ru",
    "vk.com",
    "vkvideo.ru",
    "rutube.ru",
    "nicovideo.jp",
    "ted.com",
    "coub.com",
    "giphy.com",
    "imgur.com",
    "9gag.com",
    # Audio & podcast platforms
    "soundcloud.com",
    "on.soundcloud.com",
    "bandcamp.com",
    "mixcloud.com",
    "audiomack.com",
    "podbean.com",
)


def detect_category(filename: str, is_video_task: bool = False) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext:
        for cat, info in CATEGORIES.items():
            if ext in info["extensions"]:
                return cat
    if is_video_task:
        return "video"
    return "other"


def category_subfolder(base_dir: str, category: str) -> str:
    folder = CATEGORIES.get(category, {}).get("folder", "Khac")
    target = str(Path(base_dir) / folder)
    os.makedirs(target, exist_ok=True)
    return target


def is_social_url(url: str) -> bool:
    u = (url or "").lower()
    return any(domain in u for domain in SOCIAL_DOMAINS)


def sanitize_filename(name: str, fallback: str = "download_file") -> str:
    invalid = '<>:"/\\|?*\x00'
    cleaned = "".join("_" if ch in invalid else ch for ch in (name or "")).strip().strip(".")
    if not cleaned:
        return fallback
    if len(cleaned) > 180:
        p = Path(cleaned)
        cleaned = p.stem[:150] + p.suffix[:20]
    return cleaned


def get_ffmpeg_path() -> str | None:
    # 1. Check bundled FFmpeg inside All-in-One EXE (_MEIPASS/bin/ffmpeg.exe or BASE_DIR/bin/ffmpeg.exe)
    candidates: list[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "bin" / "ffmpeg.exe")
    candidates.append(BASE_DIR / "bin" / "ffmpeg.exe")
    if IS_FROZEN:
        candidates.append(Path(sys.executable).resolve().parent / "bin" / "ffmpeg.exe")
    for c in candidates:
        if c.is_file():
            return str(c)
    # 2. imageio_ffmpeg package
    try:
        import imageio_ffmpeg
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.isfile(p):
            return p
    except Exception:
        pass
    # 3. System PATH
    return shutil.which("ffmpeg")

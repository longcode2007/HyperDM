from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import sys
import time
import zipfile
from pathlib import Path
from typing import Awaitable, Callable, Optional

from .config import APP_NAME, APP_VERSION, BASE_DIR, CATEGORIES, SOCIAL_DOMAINS
from .url_resolver import SHORTENER_DOMAINS

EXT_DIR = BASE_DIR / "browser_extension"
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIR = BASE_DIR / "frontend"


def _hash_directory(directory: Path, ignore_dirs: tuple[str, ...] = ("__pycache__", ".git", "_metadata")) -> str:
    if not directory.exists():
        return "missing"
    h = hashlib.sha256()
    for p in sorted(directory.rglob("*")):
        if not p.is_file():
            continue
        if any(part in ignore_dirs for part in p.parts):
            continue
        rel = str(p.relative_to(directory)).replace("\\", "/")
        try:
            data = p.read_bytes()
        except Exception:
            continue
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        h.update(hashlib.sha256(data).digest())
    return h.hexdigest()[:16]


def get_extension_manifest() -> dict:
    manifest_path = EXT_DIR / "manifest.json"
    if not manifest_path.exists():
        return {}
    try:
        return json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def build_sync_catalog() -> dict:
    """Single source of truth exported to the Browser Extension so formats & domains stay 100% synced."""
    ext_map = {
        cat: sorted(ext.lstrip(".") for ext in info["extensions"])
        for cat, info in CATEGORIES.items()
    }
    cat_labels = {cat: info["label"] for cat, info in CATEGORIES.items()}
    return {
        "social_hosts": list(SOCIAL_DOMAINS),
        "shorteners": list(SHORTENER_DOMAINS),
        "ext_map": ext_map,
        "category_labels": cat_labels,
    }


class SyncManager:
    def __init__(self) -> None:
        self.backend_hash: str = ""
        self.frontend_hash: str = ""
        self.ext_hash: str = ""
        self.ext_version: str = "0.0.0"
        self.zip_path: Optional[Path] = None
        self.last_sync_at: float = 0.0
        self.refresh(repackage_if_needed=True)

    def _package_extension(self, version: str) -> Optional[Path]:
        if not EXT_DIR.exists():
            return None
        from .config import DATA_DIR, IS_FROZEN
        # When running frozen from a read-only _MEIPASS temp dir, package ZIP into writable DATA_DIR
        out_dir = DATA_DIR if (IS_FROZEN and hasattr(sys, "_MEIPASS") and str(BASE_DIR).startswith(str(sys._MEIPASS))) else BASE_DIR
        target_zip = out_dir / f"HyperDM-Extension-v{version}.zip"
        # Clean stale older extension ZIPs so there is always 1 canonical synced package
        for old_zip in out_dir.glob("HyperDM-Extension-v*.zip"):
            if old_zip.resolve() != target_zip.resolve():
                try:
                    old_zip.unlink()
                except Exception:
                    pass
        tmp_zip = out_dir / f".HyperDM-Extension-v{version}.zip.tmp"
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(EXT_DIR.rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and "_metadata" not in p.parts:
                    zf.write(p, p.relative_to(EXT_DIR))
        tmp_zip.replace(target_zip)

        # Also mirror the latest clean Extension ZIP + metadata into docs/downloads/ for GitHub Pages Online direct download!
        docs_dir = BASE_DIR / "docs"
        if docs_dir.is_dir():
            try:
                dl_dir = docs_dir / "downloads"
                dl_dir.mkdir(parents=True, exist_ok=True)
                online_zip = dl_dir / "HyperDM-Extension-latest.zip"
                shutil.copy2(target_zip, online_zip)
                meta = {
                    "app_version": APP_VERSION,
                    "extension_version": version,
                    "ext_hash": _hash_directory(EXT_DIR),
                    "zip_size_kb": round(online_zip.stat().st_size / 1024, 1),
                    "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "download_url": "./downloads/HyperDM-Extension-latest.zip",
                }
                (dl_dir / "extension-meta.json").write_text(
                    json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except Exception:
                pass

        # Also mirror updated files into any existing unpacked HyperDM-Extension-* folder (including Downloads\HyperDM-Extension-latest*)
        mirror_targets = list(BASE_DIR.glob("HyperDM-Extension-v*"))
        for dl_latest in BASE_DIR.parent.glob("HyperDM-Extension-latest*"):
            if dl_latest.is_dir():
                mirror_targets.append(dl_latest)
        for unpacked_dir in mirror_targets:
            if unpacked_dir.is_dir():
                try:
                    for p in EXT_DIR.rglob("*"):
                        if p.is_file() and "__pycache__" not in p.parts and "_metadata" not in p.parts:
                            dst = unpacked_dir / p.relative_to(EXT_DIR)
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(p, dst)
                except Exception:
                    pass
        return target_zip

    def refresh(self, repackage_if_needed: bool = False, force_repackage: bool = False) -> list[str]:
        changed: list[str] = []
        new_be = _hash_directory(BACKEND_DIR)
        new_fe = _hash_directory(FRONTEND_DIR)
        new_ext = _hash_directory(EXT_DIR)
        manifest = get_extension_manifest()
        new_ext_ver = str(manifest.get("version") or "0.0.0")

        if self.backend_hash and new_be != self.backend_hash:
            changed.append("backend")
        if self.frontend_hash and new_fe != self.frontend_hash:
            changed.append("frontend")
        if self.ext_hash and (new_ext != self.ext_hash or new_ext_ver != self.ext_version):
            changed.append("extension")

        self.backend_hash = new_be
        self.frontend_hash = new_fe
        self.ext_hash = new_ext
        self.ext_version = new_ext_ver
        self.last_sync_at = time.time()

        expected_zip = BASE_DIR / f"HyperDM-Extension-v{self.ext_version}.zip"
        need_zip = force_repackage or (repackage_if_needed and (not expected_zip.exists() or "extension" in changed))
        if need_zip:
            self.zip_path = self._package_extension(self.ext_version)
        elif expected_zip.exists():
            self.zip_path = expected_zip

        return changed

    @property
    def build_id(self) -> str:
        return f"{APP_VERSION}-{self.backend_hash[:6]}-{self.frontend_hash[:6]}-{self.ext_hash[:6]}"

    def status(self, include_catalog: bool = True) -> dict:
        data = {
            "app": APP_NAME,
            "app_version": APP_VERSION,
            "extension_version": self.ext_version,
            "backend_hash": self.backend_hash,
            "frontend_hash": self.frontend_hash,
            "ext_hash": self.ext_hash,
            "build_id": self.build_id,
            "extension_dir": str(EXT_DIR),
            "extension_exists": EXT_DIR.exists(),
            "zip_path": str(self.zip_path) if (self.zip_path and self.zip_path.exists()) else None,
            "last_sync_at": self.last_sync_at,
        }
        if include_catalog:
            data["sync_catalog"] = build_sync_catalog()
        return data

    async def watch_loop(
        self,
        on_change: Callable[[list[str], dict], Awaitable[None]],
        interval_sec: float = 2.0,
    ) -> None:
        loop = asyncio.get_running_loop()
        while True:
            await asyncio.sleep(interval_sec)
            try:
                changed = await loop.run_in_executor(None, self.refresh, True, False)
                if changed:
                    await on_change(changed, self.status(include_catalog=False))
            except asyncio.CancelledError:
                break
            except Exception:
                continue

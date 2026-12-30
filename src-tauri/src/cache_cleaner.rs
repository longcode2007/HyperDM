use serde::Serialize;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime};
use walkdir::WalkDir;

#[derive(Debug, Clone, Serialize)]
pub struct CacheCleanResult {
    pub ok: bool,
    pub removed_files: u64,
    pub removed_dirs: u64,
    pub freed_bytes: u64,
    pub freed_mb: f64,
}

fn dir_size(path: &Path) -> u64 {
    WalkDir::new(path)
        .into_iter()
        .filter_map(|e| e.ok())
        .filter_map(|e| e.metadata().ok())
        .filter(|m| m.is_file())
        .map(|m| m.len())
        .sum()
}

fn safe_remove(p: &Path, res: &mut CacheCleanResult) {
    if p.is_file() {
        let sz = p.metadata().map(|m| m.len()).unwrap_or(0);
        if fs::remove_file(p).is_ok() {
            res.removed_files += 1;
            res.freed_bytes += sz;
        }
    } else if p.is_dir() {
        let sz = dir_size(p);
        if fs::remove_dir_all(p).is_ok() {
            res.removed_dirs += 1;
            res.freed_bytes += sz;
        }
    }
}

/// Automatically purges stale HyperDM caches (_MEI* old temp folders, WebView2 HTTP cache,
/// stale ~/.hyperdm/temp files). NEVER touches user downloads, hyperdm.db, HyperGuard, or HyperClean vault.
pub fn cleanup_old_caches(force: bool) -> CacheCleanResult {
    let mut res = CacheCleanResult {
        ok: true,
        removed_files: 0,
        removed_dirs: 0,
        freed_bytes: 0,
        freed_mb: 0.0,
    };

    let now = SystemTime::now();

    // 1. Clean stale %TEMP%\_MEI* folders from older Python builds
    let tmp = std::env::temp_dir();
    if let Ok(entries) = fs::read_dir(&tmp) {
        for entry in entries.flatten() {
            let p = entry.path();
            let name = entry.file_name().to_string_lossy().to_string();
            if p.is_dir() && name.starts_with("_MEI") {
                let old_enough = force
                    || p.metadata()
                        .and_then(|m| m.modified())
                        .ok()
                        .and_then(|mt| now.duration_since(mt).ok())
                        .map(|d| d > Duration::from_secs(180))
                        .unwrap_or(false);
                if old_enough {
                    safe_remove(&p, &mut res);
                }
            }
        }
    }

    // 2. Clean transient caches under ~/.hyperdm/
    if let Some(home) = dirs::home_dir() {
        let data_dir = home.join(".hyperdm");
        for sub in ["temp", "tts_cache", "translate_cache", "webview_cache", "http_cache"] {
            let d = data_dir.join(sub);
            if let Ok(entries) = fs::read_dir(&d) {
                for entry in entries.flatten() {
                    let p = entry.path();
                    let old_enough = force
                        || p.metadata()
                            .and_then(|m| m.modified())
                            .ok()
                            .and_then(|mt| now.duration_since(mt).ok())
                            .map(|d| d > Duration::from_secs(600))
                            .unwrap_or(false);
                    if old_enough {
                        safe_remove(&p, &mut res);
                    }
                }
            }
        }
    }

    // 3. Clean stale Edge WebView2 HTTP cache for HyperDM
    if let Ok(local_app) = std::env::var("LOCALAPPDATA") {
        let base = PathBuf::from(local_app).join("HyperDM").join("EBWebView").join("Default");
        for sub in ["Cache", "Code Cache", "GPUCache"] {
            let p = base.join(sub);
            if p.exists() {
                safe_remove(&p, &mut res);
            }
        }
    }

    res.freed_mb = ((res.freed_bytes as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0;
    res
}

pub fn cleanup_if_version_changed(current_version: &str) -> Option<CacheCleanResult> {
    let home = dirs::home_dir()?;
    let data_dir = home.join(".hyperdm");
    let _ = fs::create_dir_all(&data_dir);
    let stamp_file = data_dir.join("tauri_version_stamp.txt");
    let prev = fs::read_to_string(&stamp_file).unwrap_or_default();
    if prev.trim() == current_version {
        return None;
    }
    let res = cleanup_old_caches(true);
    let _ = fs::write(&stamp_file, current_version);
    Some(res)
}

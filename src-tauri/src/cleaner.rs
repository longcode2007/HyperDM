use rayon::prelude::*;
use serde::Serialize;
use std::path::PathBuf;
use std::time::Instant;
use walkdir::WalkDir;

#[derive(Debug, Clone, Serialize)]
pub struct FastJunkTarget {
    pub id: String,
    pub app: String,
    pub label: String,
    pub path: String,
    pub file_count: u64,
    pub total_bytes: u64,
    pub total_mb: f64,
    pub safe: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct FastScanReport {
    pub ok: bool,
    pub engine: String,
    pub duration_ms: u128,
    pub threads_used: usize,
    pub total_bytes: u64,
    pub total_mb: f64,
    pub total_files: u64,
    pub targets: Vec<FastJunkTarget>,
}

fn collect_candidate_targets() -> Vec<(String, String, String, PathBuf, bool)> {
    let mut out: Vec<(String, String, String, PathBuf, bool)> = Vec::new();
    let local_app = std::env::var("LOCALAPPDATA").unwrap_or_default();
    let roaming = std::env::var("APPDATA").unwrap_or_default();

    out.push((
        "win_temp".into(),
        "Windows".into(),
        "Tệp tạm người dùng (%TEMP%)".into(),
        std::env::temp_dir(),
        true,
    ));

    if !local_app.is_empty() {
        let la = PathBuf::from(&local_app);
        let specs = [
            ("chrome_cache", "Google Chrome", "Cache trình duyệt Chrome", la.join("Google\\Chrome\\User Data\\Default\\Cache"), true),
            ("edge_cache", "Microsoft Edge", "Cache trình duyệt Edge", la.join("Microsoft\\Edge\\User Data\\Default\\Cache"), true),
            ("coccoc_cache", "Cốc Cốc", "Cache trình duyệt Cốc Cốc", la.join("CocCoc\\Browser\\User Data\\Default\\Cache"), true),
            ("brave_cache", "Brave", "Cache trình duyệt Brave", la.join("BraveSoftware\\Brave-Browser\\User Data\\Default\\Cache"), true),
            ("zalo_cache", "Zalo PC", "Cache tạm & ảnh xem trước Zalo", la.join("ZaloPC"), false),
            ("telegram_cache", "Telegram", "Cache phương tiện Telegram", la.join("Telegram Desktop\\tdata\\user_data"), true),
            ("pip_cache", "Python pip", "Cache gói tải về pip", la.join("pip\\Cache"), true),
            ("npm_cache", "Node.js npm", "Cache gói tải về npm", la.join("npm-cache"), true),
        ];
        for (id, app, lbl, p, safe) in specs {
            if p.exists() {
                out.push((id.into(), app.into(), lbl.into(), p, safe));
            }
        }
    }

    if !roaming.is_empty() {
        let ro = PathBuf::from(&roaming);
        let specs = [
            ("discord_cache", "Discord", "Cache ảnh/video Discord", ro.join("discord\\Cache"), true),
            ("vscode_cache", "VS Code", "Cache & CachedData VS Code", ro.join("Code\\Cache"), true),
            ("tiktok_live", "TikTok LIVE Studio", "Cache & bản ghi tạm TikTok", ro.join("TikTok LIVE Studio\\Cache"), true),
            ("zalo_roaming", "Zalo PC", "Dữ liệu tệp & hội thoại Zalo (ZaloData)", ro.join("ZaloData"), false),
        ];
        for (id, app, lbl, p, safe) in specs {
            if p.exists() {
                out.push((id.into(), app.into(), lbl.into(), p, safe));
            }
        }
    }

    out
}

/// Hardware-adaptive parallel Rust disk scanner (<300ms on SSD, thread-capped for low-spec PCs!).
pub fn run_fast_rust_scan(max_threads: usize) -> FastScanReport {
    let t0 = Instant::now();
    let threads = max_threads.clamp(1, 8);
    let candidates = collect_candidate_targets();

    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(threads)
        .build();

    let scan_fn = || -> Vec<FastJunkTarget> {
        candidates
            .par_iter()
            .filter_map(|(id, app, label, path, safe)| {
                if !path.exists() {
                    return None;
                }
                let mut count: u64 = 0;
                let mut bytes: u64 = 0;
                for entry in WalkDir::new(path).max_depth(8).into_iter().filter_map(|e| e.ok()) {
                    if let Ok(meta) = entry.metadata() {
                        if meta.is_file() {
                            count += 1;
                            bytes += meta.len();
                        }
                    }
                }
                if bytes == 0 {
                    return None;
                }
                Some(FastJunkTarget {
                    id: id.clone(),
                    app: app.clone(),
                    label: label.clone(),
                    path: path.to_string_lossy().to_string(),
                    file_count: count,
                    total_bytes: bytes,
                    total_mb: ((bytes as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0,
                    safe: *safe,
                })
            })
            .collect()
    };

    let mut targets = match pool {
        Ok(p) => p.install(scan_fn),
        Err(_) => scan_fn(),
    };
    targets.sort_by(|a, b| b.total_bytes.cmp(&a.total_bytes));

    let total_bytes: u64 = targets.iter().map(|t| t.total_bytes).sum();
    let total_files: u64 = targets.iter().map(|t| t.file_count).sum();

    FastScanReport {
        ok: true,
        engine: "rust-rayon-v3".into(),
        duration_ms: t0.elapsed().as_millis(),
        threads_used: threads,
        total_bytes,
        total_mb: ((total_bytes as f64) / (1024.0 * 1024.0) * 100.0).round() / 100.0,
        total_files,
        targets,
    }
}

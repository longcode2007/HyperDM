use futures_util::StreamExt;
use reqwest::header::{ACCEPT_RANGES, CONTENT_LENGTH, RANGE};
use serde::Serialize;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Instant;
use tokio::fs::{self, OpenOptions};
use tokio::io::{AsyncSeekExt, AsyncWriteExt, SeekFrom};

#[derive(Debug, Clone, Serialize)]
pub struct RustDownloadResult {
    pub ok: bool,
    pub engine: String,
    pub filepath: String,
    pub total_bytes: u64,
    pub segments_used: usize,
    pub duration_ms: u128,
    pub speed_mbps: f64,
}

/// Native Rust Multi-Segment HTTP Downloader (zero Python GIL, ~12 MB RAM even on 4 GB PCs).
pub async fn download_http_multithread(
    url: String,
    dest_path: String,
    requested_segments: usize,
) -> Result<RustDownloadResult, String> {
    let t0 = Instant::now();
    let client = reqwest::Client::builder()
        .user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) HyperDM/3.0")
        .pool_max_idle_per_host(32)
        .build()
        .map_err(|e| format!("Lỗi khởi tạo HTTP client: {e}"))?;

    let out_path = PathBuf::from(&dest_path);
    if let Some(parent) = out_path.parent() {
        fs::create_dir_all(parent)
            .await
            .map_err(|e| format!("Không tạo được thư mục đích: {e}"))?;
    }

    // Probe HEAD for total size and Range support
    let mut total_size: u64 = 0;
    let mut supports_range = false;
    if let Ok(head) = client.head(&url).send().await {
        if head.status().is_success() {
            if let Some(cl) = head.headers().get(CONTENT_LENGTH) {
                if let Ok(s) = cl.to_str() {
                    total_size = s.parse::<u64>().unwrap_or(0);
                }
            }
            if let Some(ar) = head.headers().get(ACCEPT_RANGES) {
                if let Ok(s) = ar.to_str() {
                    supports_range = s.to_lowercase().contains("bytes");
                }
            }
        }
    }

    let segs = if supports_range && total_size >= 512 * 1024 {
        requested_segments.clamp(2, 32)
    } else {
        1
    };

    if segs == 1 {
        let resp = client
            .get(&url)
            .send()
            .await
            .map_err(|e| format!("Lỗi kết nối: {e}"))?;
        if !resp.status().is_success() {
            return Err(format!("Máy chủ trả về HTTP {}", resp.status()));
        }
        let mut file = fs::File::create(&out_path)
            .await
            .map_err(|e| format!("Không tạo được tệp: {e}"))?;
        let mut stream = resp.bytes_stream();
        let mut written: u64 = 0;
        while let Some(chunk) = stream.next().await {
            let bytes = chunk.map_err(|e| format!("Lỗi đọc luồng: {e}"))?;
            file.write_all(&bytes)
                .await
                .map_err(|e| format!("Lỗi ghi tệp: {e}"))?;
            written += bytes.len() as u64;
        }
        file.flush().await.ok();
        let elapsed_ms = t0.elapsed().as_millis().max(1);
        let speed_mbps = ((written as f64) / (1024.0 * 1024.0)) / (elapsed_ms as f64 / 1000.0);
        return Ok(RustDownloadResult {
            ok: true,
            engine: "rust-tokio-single".into(),
            filepath: dest_path,
            total_bytes: written,
            segments_used: 1,
            duration_ms: elapsed_ms,
            speed_mbps: (speed_mbps * 100.0).round() / 100.0,
        });
    }

    // Pre-allocate destination file so all parallel segments write cleanly to exact byte offsets
    {
        let f = OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&out_path)
            .await
            .map_err(|e| format!("Không mở được tệp đích: {e}"))?;
        f.set_len(total_size)
            .await
            .map_err(|e| format!("Không cấp phát được dung lượng tệp: {e}"))?;
    }

    let chunk_size = total_size / (segs as u64);
    let client = Arc::new(client);
    let url_arc = Arc::new(url);
    let path_arc = Arc::new(out_path);
    let mut handles = Vec::with_capacity(segs);

    for i in 0..segs {
        let start = (i as u64) * chunk_size;
        let end = if i == segs - 1 {
            total_size - 1
        } else {
            start + chunk_size - 1
        };
        let c = Arc::clone(&client);
        let u = Arc::clone(&url_arc);
        let p = Arc::clone(&path_arc);

        handles.push(tokio::spawn(async move {
            let range_hdr = format!("bytes={start}-{end}");
            let resp = c
                .get(u.as_str())
                .header(RANGE, range_hdr)
                .send()
                .await
                .map_err(|e| format!("Lỗi tải luồng #{i}: {e}"))?;
            if !resp.status().is_success() {
                return Err(format!("Luồng #{i} lỗi HTTP {}", resp.status()));
            }
            let mut f = OpenOptions::new()
                .write(true)
                .open(p.as_ref())
                .await
                .map_err(|e| format!("Lỗi mở tệp luồng #{i}: {e}"))?;
            f.seek(SeekFrom::Start(start))
                .await
                .map_err(|e| format!("Lỗi seek luồng #{i}: {e}"))?;
            let mut stream = resp.bytes_stream();
            while let Some(chunk) = stream.next().await {
                let bytes = chunk.map_err(|e| format!("Lỗi đọc luồng #{i}: {e}"))?;
                f.write_all(&bytes)
                    .await
                    .map_err(|e| format!("Lỗi ghi luồng #{i}: {e}"))?;
            }
            f.flush().await.ok();
            Ok::<(), String>(())
        }));
    }

    for h in handles {
        h.await.map_err(|e| format!("Lỗi join luồng: {e}"))??;
    }

    let elapsed_ms = t0.elapsed().as_millis().max(1);
    let speed_mbps = ((total_size as f64) / (1024.0 * 1024.0)) / (elapsed_ms as f64 / 1000.0);
    Ok(RustDownloadResult {
        ok: true,
        engine: "rust-tokio-multithread".into(),
        filepath: dest_path,
        total_bytes: total_size,
        segments_used: segs,
        duration_ms: elapsed_ms,
        speed_mbps: (speed_mbps * 100.0).round() / 100.0,
    })
}

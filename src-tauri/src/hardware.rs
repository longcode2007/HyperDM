use serde::Serialize;
use sysinfo::System;

#[derive(Debug, Clone, Serialize)]
pub struct HardwareProfile {
    pub active_mode: String,
    pub label: String,
    pub cpu_cores: usize,
    pub ram_total_gb: f64,
    pub ram_avail_gb: f64,
    pub default_connections: usize,
    pub max_concurrent_downloads: usize,
    pub cleaner_threads: usize,
    pub ui_low_spec: bool,
    pub whisper_model: String,
}

pub fn detect_hardware_profile() -> HardwareProfile {
    let mut sys = System::new();
    sys.refresh_memory();
    sys.refresh_cpu_list(sysinfo::CpuRefreshKind::nothing());

    let total_gb = (sys.total_memory() as f64) / (1024.0 * 1024.0 * 1024.0);
    let avail_gb = (sys.available_memory() as f64) / (1024.0 * 1024.0 * 1024.0);
    let cpu_cores = sys.cpus().len().max(2);

    if total_gb <= 6.5 || cpu_cores <= 4 {
        HardwareProfile {
            active_mode: "low".into(),
            label: "Máy yếu / Tiết kiệm RAM (<=6GB RAM)".into(),
            cpu_cores,
            ram_total_gb: (total_gb * 10.0).round() / 10.0,
            ram_avail_gb: (avail_gb * 10.0).round() / 10.0,
            default_connections: 6,
            max_concurrent_downloads: 2,
            cleaner_threads: 2,
            ui_low_spec: true,
            whisper_model: "tiny".into(),
        }
    } else if total_gb >= 15.0 && cpu_cores >= 8 {
        HardwareProfile {
            active_mode: "high".into(),
            label: "Máy mạnh / Hiệu năng cao (>=16GB RAM)".into(),
            cpu_cores,
            ram_total_gb: (total_gb * 10.0).round() / 10.0,
            ram_avail_gb: (avail_gb * 10.0).round() / 10.0,
            default_connections: 32,
            max_concurrent_downloads: 6,
            cleaner_threads: 8,
            ui_low_spec: false,
            whisper_model: "base".into(),
        }
    } else {
        HardwareProfile {
            active_mode: "balanced".into(),
            label: "Máy trung bình / Cân bằng (8-12GB RAM)".into(),
            cpu_cores,
            ram_total_gb: (total_gb * 10.0).round() / 10.0,
            ram_avail_gb: (avail_gb * 10.0).round() / 10.0,
            default_connections: 16,
            max_concurrent_downloads: 3,
            cleaner_threads: 4,
            ui_low_spec: false,
            whisper_model: "base".into(),
        }
    }
}

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod cache_cleaner;
mod cleaner;
mod downloader;
mod hardware;

use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;
use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, WindowEvent};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

const APP_VERSION: &str = "3.0.0";
const SERVER_PORT: u16 = 8765;

struct SidecarState(Mutex<Option<Child>>);

fn is_sidecar_alive() -> bool {
    TcpStream::connect_timeout(
        &std::net::SocketAddr::from(([127, 0, 0, 1], SERVER_PORT)),
        Duration::from_millis(350),
    )
    .is_ok()
}

fn find_sidecar_exe() -> Option<PathBuf> {
    let exe_dir = std::env::current_exe().ok()?.parent()?.to_path_buf();
    let candidates = [
        exe_dir.join("HyperDM_Sidecar").join("HyperDM.exe"),
        exe_dir.join("HyperDM_App").join("HyperDM.exe"),
        exe_dir.parent().map(|p| p.join("HyperDM_App").join("HyperDM.exe")).unwrap_or_default(),
    ];
    candidates.into_iter().find(|p| p.is_file())
}

fn spawn_sidecar_if_needed(state: &SidecarState) -> bool {
    if is_sidecar_alive() {
        return true;
    }
    if let Some(sidecar) = find_sidecar_exe() {
        let mut cmd = Command::new(&sidecar);
        cmd.arg("--hidden");
        if let Some(dir) = sidecar.parent() {
            cmd.current_dir(dir);
        }
        #[cfg(windows)]
        {
            const CREATE_NO_WINDOW: u32 = 0x08000000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        if let Ok(child) = cmd.spawn() {
            if let Ok(mut guard) = state.0.lock() {
                *guard = Some(child);
            }
            for _ in 0..20 {
                if is_sidecar_alive() {
                    return true;
                }
                std::thread::sleep(Duration::from_millis(200));
            }
        }
    }
    is_sidecar_alive()
}

fn stop_sidecar(app: &AppHandle) {
    if let Some(state) = app.try_state::<SidecarState>() {
        if let Ok(mut guard) = state.0.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
            }
        }
    }
}

#[cfg(windows)]
fn set_windows_autostart_reg(enabled: bool) -> Result<bool, String> {
    use winreg::enums::HKEY_CURRENT_USER;
    use winreg::RegKey;
    let hkcu = RegKey::predef(HKEY_CURRENT_USER);
    let (key, _) = hkcu
        .create_subkey("Software\\Microsoft\\Windows\\CurrentVersion\\Run")
        .map_err(|e| format!("Không mở được Registry Startup: {e}"))?;
    if enabled {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        let cmd = format!("\"{}\" --hidden", exe.display());
        key.set_value("HyperDM", &cmd)
            .map_err(|e| format!("Không ghi được khóa Startup: {e}"))?;
        Ok(true)
    } else {
        let _ = key.delete_value("HyperDM");
        Ok(false)
    }
}

#[cfg(not(windows))]
fn set_windows_autostart_reg(_enabled: bool) -> Result<bool, String> {
    Ok(false)
}

#[tauri::command]
fn get_hardware_profile() -> hardware::HardwareProfile {
    hardware::detect_hardware_profile()
}

#[tauri::command]
fn clean_old_caches() -> cache_cleaner::CacheCleanResult {
    cache_cleaner::cleanup_old_caches(true)
}

#[tauri::command]
async fn rust_fast_scan_junk() -> Result<cleaner::FastScanReport, String> {
    let hw = hardware::detect_hardware_profile();
    let threads = hw.cleaner_threads;
    tokio::task::spawn_blocking(move || cleaner::run_fast_rust_scan(threads))
        .await
        .map_err(|e| format!("Lỗi tác vụ quét Rust: {e}"))
}

#[tauri::command]
async fn rust_download_http(
    url: String,
    dest_path: String,
    connections: Option<usize>,
) -> Result<downloader::RustDownloadResult, String> {
    let hw = hardware::detect_hardware_profile();
    let segs = connections.unwrap_or(hw.default_connections);
    downloader::download_http_multithread(url, dest_path, segs).await
}

#[tauri::command]
fn toggle_windows_autostart(enabled: bool) -> Result<bool, String> {
    set_windows_autostart_reg(enabled)
}

#[tauri::command]
fn ensure_sidecar_running(state: tauri::State<'_, SidecarState>) -> bool {
    spawn_sidecar_if_needed(&state)
}

fn show_main_window(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

fn main() {
    let hidden_start = std::env::args().any(|a| a == "--hidden" || a == "--minimized" || a == "--tray");

    // Auto-clean stale caches whenever a new HyperDM version launches
    let _ = cache_cleaner::cleanup_if_version_changed(APP_VERSION);

    tauri::Builder::default()
        .manage(SidecarState(Mutex::new(None)))
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_single_instance::init(|app, argv, _cwd| {
            let is_hidden = argv.iter().any(|a| a == "--hidden" || a == "--minimized");
            if !is_hidden {
                show_main_window(app);
            }
        }))
        .invoke_handler(tauri::generate_handler![
            get_hardware_profile,
            clean_old_caches,
            rust_fast_scan_junk,
            rust_download_http,
            toggle_windows_autostart,
            ensure_sidecar_running
        ])
        .setup(move |app| {
            let app_handle = app.handle().clone();

            // Build native Windows System Tray (zero PyQt6 overhead!)
            let i_open = MenuItem::with_id(app, "open", "⚡ Mở ứng dụng HyperDM v3.0", true, None::<&str>)?;
            let i_online = MenuItem::with_id(app, "online", "🌐 Mở HyperDM Online (GitHub Pages)", true, None::<&str>)?;
            let i_clean = MenuItem::with_id(app, "clean", "🧹 Dọn cache đệm cũ của HyperDM", true, None::<&str>)?;
            let i_auto = MenuItem::with_id(app, "autostart", "🚀 Bật tự khởi động ẩn cùng Windows", true, None::<&str>)?;
            let i_quit = MenuItem::with_id(app, "quit", "❌ Thoát hoàn toàn HyperDM", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&i_open, &i_online, &i_clean, &i_auto, &i_quit])?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("HyperDM v3.0 (Rust + Tauri) — Chạy nền siêu nhẹ")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show_main_window(app),
                    "online" => {
                        let _ = Command::new("cmd")
                            .args(["/C", "start", "", "https://longcode2007.github.io/HyperDM/"])
                            .spawn();
                    }
                    "clean" => {
                        let _ = cache_cleaner::cleanup_old_caches(true);
                    }
                    "autostart" => {
                        let _ = set_windows_autostart_reg(true);
                    }
                    "quit" => {
                        stop_sidecar(app);
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon() {
                tray_builder = tray_builder.icon(icon.clone());
            }
            let _tray = tray_builder.build(app)?;

            // Start AI/Video sidecar lazily in background & redirect desktop window to full Local Dashboard if ready
            let bg_handle = app_handle.clone();
            std::thread::spawn(move || {
                if let Some(state) = bg_handle.try_state::<SidecarState>() {
                    if spawn_sidecar_if_needed(&state) {
                        if let Some(win) = bg_handle.get_webview_window("main") {
                            if let Ok(url) = "http://127.0.0.1:8765/".parse::<tauri::Url>() {
                                let _ = win.navigate(url);
                            }
                        }
                    }
                }
            });

            if !hidden_start {
                show_main_window(&app_handle);
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            // Closing window hides to System Tray cleanly (keeps downloads & HyperGuard alive!)
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .run(tauri::generate_context!())
        .expect("Lỗi khởi chạy HyperDM v3.0 (Tauri)");
}

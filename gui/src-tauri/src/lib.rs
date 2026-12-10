//! LZY Agentic 桌面壳（Tauri 2）
//!
//! 职责仅限窗口生命周期：拦截系统关闭并交给前端二次确认、按确认结果关窗、
//! 启动时先最大化再显示、单实例唤醒。停止后端的语义在前端（POST /api/shutdown）。

use tauri::{Emitter, Manager, WebviewWindowBuilder, WindowEvent};

const DEFAULT_URL: &str = "http://127.0.0.1:8765/";
const CLOSE_REQUESTED_EVENT: &str = "shell://close-requested";

/// 解析后端地址：LZY_SHELL_URL 优先；否则向上查找 backend/data/token 拼 URL；
/// 都找不到时回退默认地址（无 token，页面会提示未授权）。
fn resolve_target_url() -> String {
    if let Ok(v) = std::env::var("LZY_SHELL_URL") {
        if !v.is_empty() {
            return v;
        }
    }
    let port = std::env::var("LZY_PORT").unwrap_or_else(|_| "8765".to_string());
    let mut bases: Vec<std::path::PathBuf> = Vec::new();
    if let Ok(cwd) = std::env::current_dir() {
        bases.push(cwd);
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut p = exe.parent().map(|d| d.to_path_buf());
        for _ in 0..6 {
            if let Some(dir) = p {
                bases.push(dir.clone());
                p = dir.parent().map(|d| d.to_path_buf());
            } else {
                break;
            }
        }
    }
    for base in bases {
        let token_path = base.join("backend").join("data").join("token");
        if token_path.exists() {
            if let Ok(token) = std::fs::read_to_string(&token_path) {
                let token = token.trim();
                if !token.is_empty() {
                    return format!("http://127.0.0.1:{}/?token={}", port, token);
                }
            }
        }
    }
    DEFAULT_URL.to_string()
}

/// 前端页面就绪后调用：先最大化再显示，避免启动时闪现默认尺寸白窗。
#[tauri::command]
fn show_window(app: tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.maximize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// 前端确认退出后调用。destroy 强制关窗且不触发 CloseRequested，不会陷入拦截死循环。
#[tauri::command]
fn close_ui(app: tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.destroy();
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .setup(|app| {
            let config = app
                .config()
                .app
                .windows
                .first()
                .expect("window config missing")
                .clone();

            let window = WebviewWindowBuilder::from_config(app.handle(), &config)?
                .initialization_script(include_str!("bridge.js"))
                .build()?;

            if let Ok(url) = resolve_target_url().parse() {
                window.navigate(url)?;
            }

            // 拦截系统关闭：页面未就绪（未加载/加载失败）时直接放行，
            // 否则交给前端弹确认框。用 app.emit 全局广播，前端普通 listen 才能收到。
            let win_for_url = window.clone();
            let app_handle = app.handle().clone();
            window.on_window_event(move |event| {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    let page_ready = win_for_url
                        .url()
                        .map(|u| u.as_str().starts_with("http"))
                        .unwrap_or(false);
                    if page_ready {
                        api.prevent_close();
                        let _ = app_handle.emit(CLOSE_REQUESTED_EVENT, ());
                    }
                }
            });

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![close_ui, show_window])
        .run(tauri::generate_context!())
        .expect("error while running lzy-agentic shell");
}

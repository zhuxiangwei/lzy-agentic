//! LZY Agentic 桌面壳（Tauri 2）
//!
//! 职责仅限窗口生命周期：拦截系统关闭并交给前端二次确认、按确认结果关窗、
//! 启动时先最大化再显示、单实例唤醒。停止后端的语义在前端（POST /api/shutdown）。
//!
//! 只能由 start.sh 创建的桌面快捷方式启动：必须由环境变量或命令行参数
//! 提供 LZY_SHELL_URL；直接双击 exe 缺少该参数时弹窗拒绝并退出。

use tauri::{Emitter, Manager, WebviewWindowBuilder, WindowEvent};

const CLOSE_REQUESTED_EVENT: &str = "shell://close-requested";
const URL_ARG_PREFIX: &str = "LZY_SHELL_URL=";

/// 解析后端地址：环境变量 LZY_SHELL_URL 优先，其次命令行参数 `LZY_SHELL_URL=<url>`。
/// 没有任何来源时返回 None —— 直接双击 exe 会被拒绝，不回退到 token 文件或默认地址。
fn resolve_target_url() -> Option<String> {
    if let Ok(v) = std::env::var(URL_ARG_PREFIX) {
        if !v.is_empty() {
            return Some(v);
        }
    }
    for arg in std::env::args().skip(1) {
        if let Some(v) = arg.strip_prefix(URL_ARG_PREFIX) {
            if !v.is_empty() {
                return Some(v.to_string());
            }
        }
    }
    None
}

/// 缺少 LZY_SHELL_URL：弹窗提示并不允许启动，随后退出进程。
fn refuse_launch() -> ! {
    #[cfg(windows)]
    {
        use std::ffi::OsStr;
        use std::os::windows::ffi::OsStrExt;

        fn wide(s: &str) -> Vec<u16> {
            OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
        }
        #[link(name = "user32")]
        extern "system" {
            fn MessageBoxW(
                hwnd: *mut std::ffi::c_void,
                text: *const u16,
                caption: *const u16,
                flags: u32,
            ) -> i32;
        }
        let text = wide("不允许私自启动，请通过桌面快捷方式启动 LZY AGENTIC。");
        let caption = wide("LZY AGENTIC");
        unsafe {
            MessageBoxW(std::ptr::null_mut(), text.as_ptr(), caption.as_ptr(), 0x40);
        }
    }
    #[cfg(not(windows))]
    {
        eprintln!("不允许私自启动，请通过桌面快捷方式启动 LZY AGENTIC。");
    }
    std::process::exit(1);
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
    // 无 LZY_SHELL_URL 一律拒绝：单实例唤醒前先校验，防止直接双击 exe。
    let target_url = match resolve_target_url() {
        Some(u) => u,
        None => refuse_launch(),
    };

    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .setup(move |app| {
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

            match target_url.parse() {
                Ok(url) => window.navigate(url)?,
                Err(_) => refuse_launch(),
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

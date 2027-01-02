#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod cursor_overlay;
mod hud_overlay;
mod media_controls;
mod server;
mod shell_ext;
mod startup;
mod webview2_shim;
mod win32;

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::Duration;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tao::dpi::{LogicalSize, PhysicalPosition, PhysicalSize};
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder, EventLoopProxy};
use tao::platform::windows::WindowExtWindows;
use tao::window::WindowBuilder;
use wry::{
    DragDropEvent, PageLoadEvent, Rect as WryRect, WebContext, WebViewBuilder,
    WebViewBuilderExtWindows, WebViewExtWindows,
};

use crate::cursor_overlay::{ClusterCursorItem, ClusterCursorOverlayManager};
use crate::hud_overlay::{ComputerHudManager, ComputerHudPayload, HudAction};
use crate::server::{
    post_local_computer_action, upload_file_to_local, ServerManager, ServerPhase, ServerSnapshot,
    UploadedFile,
};
use crate::shell_ext::{
    begin_window_drag, begin_window_resize, clamp_window_pos_to_monitor, force_redraw_window,
    get_client_physical_size, install_webview_hit_test_hook, is_autostart_enabled,
    is_context_menu_enabled, is_window_maximized, minimize_window, read_os_dark_theme,
    restore_and_focus_window, set_autostart, set_close_to_tray_flag, set_context_menu,
    set_max_button_rect, set_shell_theme_dark, set_taskbar_progress, show_tray_notification,
    toggle_maximize_window, NativeShellGuard, ShellAction,
};
use crate::startup::StartupPayload;
use crate::win32::{
    apply_embedded_window_icon, copy_to_clipboard, open_external, reveal_in_explorer,
    set_window_dark_mode, show_error_box, show_info_box, HostInfo, SingleInstanceGuard,
};

#[derive(Debug)]
enum AppEvent {
    ServerUpdated(ServerSnapshot),
    IpcMessage(String),
    WatchdogExpired(u64),
    FilesDropped(Vec<PathBuf>),
    DragOverlay(bool),
    FolderPicked(PathBuf),
    PageLoadFailed(String),
    UploadFinished(Result<UploadedFile, String>),
    Shell(ShellAction),
    Hud(HudAction),
    SyncWebViewSurface { generation: u64, pulse: bool },
    RevealInitialWindow,
    CheckStartupExit,
    RequestClose,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
struct WinPrefs {
    theme: String,
    is_dark: bool,
    #[serde(default = "default_win_width")]
    width: f64,
    #[serde(default = "default_win_height")]
    height: f64,
    #[serde(default)]
    pos_x: Option<i32>,
    #[serde(default)]
    pos_y: Option<i32>,
    #[serde(default)]
    maximized: bool,
    #[serde(default = "default_zoom")]
    zoom: f64,
    #[serde(default)]
    disable_gpu: bool,
    #[serde(default)]
    close_to_tray: bool,
    #[serde(default)]
    close_behavior: String,
    #[serde(default)]
    close_choice_initialized: bool,
    #[serde(default)]
    follow_system_theme: bool,
}

fn effective_close_behavior(prefs: &WinPrefs) -> &'static str {
    match prefs.close_behavior.as_str() {
        "tray" => "tray",
        "minimize" => "minimize",
        "exit" => "exit",
        "ask" => "ask",
        _ => {
            if prefs.close_to_tray {
                "tray"
            } else {
                "ask"
            }
        }
    }
}

fn default_win_width() -> f64 {
    1360.0
}
fn default_win_height() -> f64 {
    880.0
}
fn default_zoom() -> f64 {
    1.0
}

impl Default for WinPrefs {
    fn default() -> Self {
        Self {
            theme: "system".to_string(),
            is_dark: true,
            width: default_win_width(),
            height: default_win_height(),
            pos_x: None,
            pos_y: None,
            maximized: false,
            zoom: default_zoom(),
            disable_gpu: false,
            close_to_tray: false,
            close_behavior: "ask".to_string(),
            close_choice_initialized: true,
            follow_system_theme: true,
        }
    }
}

fn prefs_path(data_dir: &Path) -> PathBuf {
    data_dir.join("win-prefs.json")
}

fn load_prefs(data_dir: &Path) -> WinPrefs {
    let mut prefs: WinPrefs = fs::read_to_string(prefs_path(data_dir))
        .ok()
        .and_then(|s| serde_json::from_str(&s).ok())
        .unwrap_or_default();
    // Previous builds persisted "exit" even when the user never picked a mode.
    if !prefs.close_choice_initialized {
        if effective_close_behavior(&prefs) == "exit" {
            prefs.close_behavior = "ask".into();
        }
        prefs.close_choice_initialized = true;
    }
    prefs
}

fn ask_window_close(hwnd: isize) -> Option<(&'static str, bool)> {
    use windows_sys::core::w;
    use windows_sys::Win32::UI::Controls::{
        TaskDialogIndirect, TASKDIALOGCONFIG, TASKDIALOG_BUTTON,
        TDF_ALLOW_DIALOG_CANCELLATION, TDF_POSITION_RELATIVE_TO_WINDOW,
    };
    const MINIMIZE: i32 = 101;
    const EXIT: i32 = 102;
    let buttons = [
        TASKDIALOG_BUTTON { nButtonID: MINIMIZE, pszButtonText: w!("最小化") },
        TASKDIALOG_BUTTON { nButtonID: EXIT, pszButtonText: w!("直接退出") },
        TASKDIALOG_BUTTON { nButtonID: 2, pszButtonText: w!("取消") },
    ];
    // Unused optional fields in TASKDIALOGCONFIG must be null/zero.
    let config = TASKDIALOGCONFIG {
        cbSize: std::mem::size_of::<TASKDIALOGCONFIG>() as u32,
        hwndParent: hwnd as _,
        dwFlags: TDF_ALLOW_DIALOG_CANCELLATION | TDF_POSITION_RELATIVE_TO_WINDOW,
        pszWindowTitle: w!("Ccode"),
        pszMainInstruction: w!("要最小化还是退出 Ccode？"),
        pszContent: w!("最小化到任务栏后，任务会继续运行。直接退出将中断正在执行的任务。"),
        pszVerificationText: w!("记住本次选择（可在设置 → Windows 桌面中修改）"),
        cButtons: buttons.len() as u32,
        pButtons: buttons.as_ptr(),
        nDefaultButton: MINIMIZE,
        #[cfg(test)]
        pfCallback: Some(tests::choose_close_button),
        ..unsafe { std::mem::zeroed() }
    };
    let mut button = 0;
    let mut remember = 0;
    // The modal call borrows the button array and its static UTF-16 strings.
    let result = unsafe {
        TaskDialogIndirect(&config, &mut button, std::ptr::null_mut(), &mut remember)
    };
    if result < 0 {
        eprintln!("Close dialog unavailable: {result:#x}");
        return Some(("minimize", false));
    }
    match button {
        MINIMIZE => Some(("minimize", remember != 0)),
        EXIT => Some(("exit", remember != 0)),
        _ => None,
    }
}

fn save_prefs(data_dir: &Path, prefs: &WinPrefs) {
    if let Ok(json) = serde_json::to_string_pretty(prefs) {
        let _ = fs::write(prefs_path(data_dir), json);
    }
}

fn js_str(value: &str) -> String {
    serde_json::to_string(value).unwrap_or_else(|_| "\"\"".to_string())
}

fn extract_port_from_url(url: &str) -> Option<u16> {
    let rest = url
        .strip_prefix("http://127.0.0.1:")
        .or_else(|| url.strip_prefix("http://localhost:"))?;
    let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
    digits.parse::<u16>().ok()
}

fn build_init_script(host: &HostInfo, prefs: &WinPrefs) -> String {
    let full = js_str(&host.full_name);
    let user = js_str(&host.username);
    let hostname = js_str(&host.host_name);
    let initials = js_str(&host.initials);
    let theme = js_str(&prefs.theme);
    let close_behavior_val = effective_close_behavior(prefs);
    let close_to_tray = if close_behavior_val == "tray" { "true" } else { "false" };
    let close_behavior = js_str(close_behavior_val);
    let follow_sys = if prefs.follow_system_theme { "true" } else { "false" };
    let init_max = if prefs.maximized { "true" } else { "false" };
    let autostart = if is_autostart_enabled() { "true" } else { "false" };
    let ctx_menu = if is_context_menu_enabled() { "true" } else { "false" };
    let safe_render = if prefs.disable_gpu { "true" } else { "false" };

    format!(
        r##"
(function() {{
  if (window.__ccodeWinInitInstalled) return;
  window.__ccodeWinInitInstalled = true;

  const isLocal = (location.hostname === '127.0.0.1' || location.hostname === 'localhost');

  function post(payload) {{
    try {{
      window.ipc && window.ipc.postMessage(JSON.stringify(payload));
    }} catch (_) {{}}
  }}

  // Surface Chromium / WebView2 navigation error pages immediately instead of hanging 30s.
  if (location.protocol === 'chrome-error:') {{
    const notifyErr = () => post({{
      type: 'pageError',
      message: '工作区页面载入失败（本地服务连接被拒绝或被代理拦截），请点击重新载入。'
    }});
    if (document.readyState === 'loading') {{
      document.addEventListener('DOMContentLoaded', notifyErr, {{ once: true }});
    }} else {{
      notifyErr();
    }}
    return;
  }}

  // Native bridge + webkit.messageHandlers shim for parity with macOS client
  window.ccodeNative = {{
    platform: 'windows',
    initialTheme: {theme},
    frameless: true,
    maximized: {init_max},
    closeToTray: {close_to_tray},
    closeBehavior: {close_behavior},
    followSystemTheme: {follow_sys},
    autostart: {autostart},
    contextMenu: {ctx_menu},
    safeRender: {safe_render},
    chooseFolder: () => post({{ type: 'chooseFolder' }}),
    revealPath: (path) => post({{ type: 'revealPath', path: String(path || '') }}),
    openDataDir: () => post({{ type: 'openDataDir' }}),
    zoom: (dir) => post({{ type: 'zoom', dir: String(dir || 'reset') }}),
    reload: () => post({{ type: 'reloadPage' }}),
    serviceStatus: () => post({{ type: 'serviceStatus' }}),
    restartServer: () => post({{ type: 'restartServer' }}),
    toggleSafeRender: () => post({{ type: 'toggleSafeRender' }}),
    clearCacheAndRestart: () => post({{ type: 'clearCacheAndRestart' }}),
    windowDrag: () => post({{ type: 'windowDrag' }}),
    windowResize: (dir) => post({{ type: 'windowResize', dir: String(dir || '') }}),
    windowMinimize: () => post({{ type: 'windowMinimize' }}),
    windowToggleMaximize: () => post({{ type: 'windowToggleMaximize' }}),
    taskCompleteSound: () => post({{ type: 'taskCompleteSound' }}),
    windowClose: () => post({{ type: 'windowClose' }}),
    setMaxButtonRect: (rect) => post({{ type: 'setMaxButtonRect', rect: rect || null }}),
    setTaskbarProgress: (state, value, total) => post({{ type: 'setTaskbarProgress', state: String(state || 'none'), value: value ?? null, total: total ?? null }}),
    notifyBackground: (title, body) => post({{ type: 'notifyBackground', title: String(title || 'ccode'), body: String(body || '') }}),
    toggleCloseToTray: () => post({{ type: 'toggleCloseToTray' }}),
    setCloseBehavior: (mode) => post({{ type: 'setCloseBehavior', mode: String(mode || 'ask') }}),
    toggleFollowSystemTheme: () => post({{ type: 'toggleFollowSystemTheme' }}),
    toggleAutostart: () => post({{ type: 'toggleAutostart' }}),
    toggleContextMenu: () => post({{ type: 'toggleContextMenu' }}),
    hasNativeComputerHud: true,
    updateComputerHud: (state) => post({{ type: 'computerHud', state: state || {{}} }}),
    updateComputerCursor: (cursor) => post({{ type: 'computerCursor', cursor }}),
    hasNativeClusterCursors: true,
    updateClusterCursors: (cursors) => post({{ type: 'clusterCursors', cursors: Array.isArray(cursors) ? cursors : [] }}),
    quit: () => post({{ type: 'quitApp' }}),
  }};

  window.webkit = window.webkit || {{}};
  window.webkit.messageHandlers = window.webkit.messageHandlers || {{}};
  if (!window.webkit.messageHandlers.chooseFolder) {{
    window.webkit.messageHandlers.chooseFolder = {{
      postMessage: () => post({{ type: 'chooseFolder' }})
    }};
  }}
  if (!window.webkit.messageHandlers.threadTitle) {{
    window.webkit.messageHandlers.threadTitle = {{
      postMessage: (title) => post({{ type: 'threadTitle', title: String(title || '') }})
    }};
  }}
  if (!window.webkit.messageHandlers.themeChanged) {{
    window.webkit.messageHandlers.themeChanged = {{
      postMessage: (dark) => post({{ type: 'themeChanged', dark: Boolean(dark) }})
    }};
  }}

  if (!isLocal) return;

  window.__cfUser = {{ full: {full}, user: {user}, host: {hostname}, initials: {initials} }};

  let readyPosted = false;
  function sendReady() {{
    if (readyPosted) return;
    readyPosted = true;
    post({{ type: 'pageReady' }});
  }}

  function finalizeWorkspace() {{
    try {{
      if (!document.getElementById('userInput')) {{
        post({{ type: 'pageError', message: '工作区页面不完整，请重试载入。' }});
        return;
      }}
      // Defer to next macrotask so app.js DOMContentLoaded listeners finish registering
      // window.ccodeApplyTheme and window.updateUserBadge before we invoke them.
      setTimeout(() => {{
        try {{
          if (typeof window.updateUserBadge === 'function') window.updateUserBadge();
          if (!localStorage.getItem('cyberfox_theme') && typeof window.ccodeApplyTheme === 'function') {{
            window.ccodeApplyTheme({theme});
          }}
          const titleEl = document.getElementById('workspaceThreadTitle');
          if (titleEl) {{
            const syncTitle = () => post({{ type: 'threadTitle', title: (titleEl.textContent || '').trim() || 'ccode' }});
            window.__ccodeTitleObserver && window.__ccodeTitleObserver.disconnect();
            window.__ccodeTitleObserver = new MutationObserver(syncTitle);
            window.__ccodeTitleObserver.observe(titleEl, {{ childList: true, characterData: true, subtree: true }});
            syncTitle();
          }}
          const syncTheme = () => post({{ type: 'themeChanged', preference: document.body.dataset.theme, dark: document.body.classList.contains('theme-dark') }});
          window.__ccodeThemeObserver && window.__ccodeThemeObserver.disconnect();
          window.__ccodeThemeObserver = new MutationObserver(syncTheme);
          window.__ccodeThemeObserver.observe(document.body, {{ attributes: true, attributeFilter: ['class', 'data-theme'] }});
          syncTheme();

          // Always include a timeout fallback: Chromium pauses rAF when a window is occluded/minimized.
          const fallback = setTimeout(sendReady, 180);
          requestAnimationFrame(() => requestAnimationFrame(() => {{
            clearTimeout(fallback);
            sendReady();
          }}));
        }} catch (err) {{
          post({{ type: 'pageError', message: '工作区初始化失败：' + (err && err.message ? err.message : String(err)) }});
        }}
      }}, 0);
    }} catch (err) {{
      post({{ type: 'pageError', message: '工作区初始化失败：' + (err && err.message ? err.message : String(err)) }});
    }}
  }}

  if (document.readyState === 'loading') {{
    document.addEventListener('DOMContentLoaded', finalizeWorkspace, {{ once: true }});
  }} else {{
    finalizeWorkspace();
  }}
}})();
"##
    )
}

fn spawn_watchdog(proxy: EventLoopProxy<AppEvent>, attempt_id: u64, secs: u64) {
    thread::spawn(move || {
        thread::sleep(Duration::from_secs(secs));
        let _ = proxy.send_event(AppEvent::WatchdogExpired(attempt_id));
    });
}

fn clean_webview_gpu_cache(webview_data_dir: &Path) {
    let eb = webview_data_dir.join("EBWebView");
    for rel in [
        "GPUCache",
        "GrShaderCache",
        "GraphiteDawnCache",
        "ShaderCache",
        "Default\\GPUCache",
        "Default\\Code Cache",
        "Default\\Cache",
    ] {
        let p = eb.join(rel);
        if p.exists() {
            let _ = fs::remove_dir_all(&p);
        }
    }
}

fn spawn_folder_picker(proxy: EventLoopProxy<AppEvent>) {
    thread::spawn(move || {
        if let Some(folder) = rfd::FileDialog::new()
            .set_title("选择项目文件夹")
            .pick_folder()
        {
            let _ = proxy.send_event(AppEvent::FolderPicked(folder));
        }
    });
}

fn save_window_prefs(window: &tao::window::Window, data_dir: &Path, prefs: &mut WinPrefs) {
    prefs.maximized = window.is_maximized();
    if !prefs.maximized && !window.is_minimized() {
        let scale = window.scale_factor();
        let logical = window.inner_size().to_logical::<f64>(scale);
        if logical.width >= 760.0 && logical.height >= 520.0 {
            prefs.width = logical.width;
            prefs.height = logical.height;
        }
        if let Ok(pos) = window.outer_position() {
            // Avoid persisting Windows' minimized off-screen sentinel (-32000, -32000)
            if pos.x > -20_000 && pos.y > -20_000 {
                prefs.pos_x = Some(pos.x);
                prefs.pos_y = Some(pos.y);
            }
        }
    }
    save_prefs(data_dir, prefs);
}

fn install_panic_hook(data_dir: PathBuf) {
    std::panic::set_hook(Box::new(move |info| {
        let log_path = data_dir.join("crash.log");
        let hms = crate::win32::local_hms();
        let location = info
            .location()
            .map(|l| format!("{}:{}:{}", l.file(), l.line(), l.column()))
            .unwrap_or_else(|| "unknown".to_string());
        let msg = if let Some(s) = info.payload().downcast_ref::<&str>() {
            (*s).to_string()
        } else if let Some(s) = info.payload().downcast_ref::<String>() {
            s.clone()
        } else {
            "unexpected panic".to_string()
        };
        let entry = format!("[{hms}] PANIC at {location}: {msg}\n");
        if let Ok(mut fh) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&log_path)
        {
            let _ = std::io::Write::write_all(&mut fh, entry.as_bytes());
        }
    }));
}

fn classify_cli_target(path: &Path) -> (Option<PathBuf>, Option<PathBuf>) {
    if path.is_dir() {
        (Some(path.to_path_buf()), None)
    } else if path.is_file() {
        let parent = path.parent().map(|p| p.to_path_buf());
        (parent, Some(path.to_path_buf()))
    } else {
        (None, None)
    }
}

// WebView2 owns the native context menu. Auto also restores the OS media query.
fn webview_theme(prefs: &WinPrefs) -> wry::Theme {
    if prefs.follow_system_theme {
        wry::Theme::Auto
    } else if prefs.is_dark {
        wry::Theme::Dark
    } else {
        wry::Theme::Light
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.get(1).map(String::as_str) == Some("--media-controls") {
        media_controls::run(&args[2..]);
        return;
    }
    let check_startup_window = args.iter().any(|a| a == "--check-startup-window");
    let smoke_test = args.iter().any(|a| a == "--smoke-test");
    let start_minimized = args.iter().any(|a| a == "--minimized");
    let cli_disable_gpu = args.iter().any(|a| a == "--disable-gpu")
        || std::env::var("CCODE_DISABLE_GPU")
            .map(|v| v == "1" || v.eq_ignore_ascii_case("true"))
            .unwrap_or(false);
    let clean_cache = args.iter().any(|a| a == "--clean-webview-cache");
    let pending_target: Option<PathBuf> = args
        .iter()
        .skip(1)
        .find(|a| !a.starts_with("--"))
        .map(PathBuf::from)
        .filter(|p| p.exists());
    let (mut pending_folder, mut pending_file) = pending_target
        .as_deref()
        .map(classify_cli_target)
        .unwrap_or((None, None));

    let data_dir = server::resolve_data_dir();
    let _ = fs::create_dir_all(&data_dir);
    install_panic_hook(data_dir.clone());
    let handoff_file = data_dir.join("pending-open-folder.txt");

    // Prevent two interactive instances from colliding on WebView2 profile & port 8765.
    // If launched with a folder or file path (e.g. from Explorer context menu or "Open with"),
    // hand it off to the existing instance before waking it.
    let mut single_instance = if !check_startup_window && !smoke_test {
        if let Some(ref target) = pending_target {
            let _ = fs::write(&handoff_file, target.to_string_lossy().as_bytes());
        }
        let mutex_name = if server::is_preview() {
            "Local\\ccode-windows-preview"
        } else {
            "Local\\ccode-windows-single-instance"
        };
        match SingleInstanceGuard::acquire(mutex_name) {
            Some(guard) => {
                let _ = fs::remove_file(&handoff_file);
                Some(guard)
            }
            None => return,
        }
    } else {
        None
    };

    let event_loop = EventLoopBuilder::<AppEvent>::with_user_event().build();
    win32::park_event_target();
    let proxy = event_loop.create_proxy();

    // Start the Python backend immediately on a background thread so it boots in parallel
    // with Edge WebView2 initialization (~1-2s), shaving a full cold-start cycle off launch.
    let srv_proxy = proxy.clone();
    let server = Arc::new(ServerManager::new(Arc::new(move |snap| {
        let _ = srv_proxy.send_event(AppEvent::ServerUpdated(snap));
    })));
    if !check_startup_window {
        server.start();
    }

    let host_info = HostInfo::collect();
    let mut prefs = load_prefs(&data_dir);
    if prefs.follow_system_theme {
        prefs.is_dark = read_os_dark_theme();
        prefs.theme = "system".to_string();
    }
    let disable_gpu = cli_disable_gpu || prefs.disable_gpu;

    let init_w = prefs.width.clamp(760.0, 3840.0);
    let init_h = prefs.height.clamp(520.0, 2160.0);
    // Keep the native window hidden while Edge WebView2 initializes so the user
    // never sees an unpainted black/unresponsive ghost frame on launch.
    let window = WindowBuilder::new()
        .with_title("ccode")
        .with_inner_size(LogicalSize::new(init_w, init_h))
        .with_min_inner_size(LogicalSize::new(760.0, 520.0))
        .with_maximized(false)
        .with_visible(false)
        .build(&event_loop)
        .expect("Failed to create window");
    let hwnd = window.hwnd();
    if !prefs.maximized {
        if let (Some(px), Some(py)) = (prefs.pos_x, prefs.pos_y) {
            let outer = window.outer_size();
            let (cx, cy) =
                clamp_window_pos_to_monitor(px, py, outer.width as i32, outer.height as i32);
            window.set_outer_position(PhysicalPosition::new(cx, cy));
        }
    }
    apply_embedded_window_icon(hwnd);
    set_shell_theme_dark(prefs.is_dark);
    set_window_dark_mode(hwnd, prefs.is_dark);
    let shell_proxy = proxy.clone();
    let mut shell_guard = NativeShellGuard::install(
        hwnd,
        !check_startup_window && !smoke_test && !server::is_preview(),
        prefs.close_to_tray,
        move |action| {
            let _ = shell_proxy.send_event(AppEvent::Shell(action));
        },
    );

    // Persistent WebView2 profile directory (preserves localStorage across restarts).
    // Use an isolated temporary directory for `--check-startup-window` so smoke checks
    // never collide with an already-running interactive instance's WebView2 profile.
    let webview_data_dir = if check_startup_window {
        std::env::temp_dir().join("ccode-startup-check-wv2")
    } else {
        data_dir.join("WebView2")
    };
    let _ = fs::create_dir_all(&webview_data_dir);
    if clean_cache {
        // Brief pause in case a relaunching parent instance is still releasing WebView2 file locks.
        thread::sleep(Duration::from_millis(450));
        clean_webview_gpu_cache(&webview_data_dir);
    }
    let mut web_context = WebContext::new(Some(webview_data_dir));

    let ipc_proxy = proxy.clone();
    let drag_proxy = proxy.clone();
    let load_proxy = proxy.clone();
    let init_script = build_init_script(&host_info, &prefs);
    let boot_html = startup::render_html(prefs.is_dark);

    // Ensure local loopback traffic bypasses Windows system proxies (Clash/VPN) and
    // Chromium never stalls rAF/timers when backgrounded or occluded.
    let mut browser_args = String::from(
        "--proxy-bypass-list=127.0.0.1;localhost;[::1];<-loopback> --disable-backgrounding-occluded-windows --disable-renderer-backgrounding",
    );
    if disable_gpu {
        browser_args.push_str(" --disable-gpu --disable-gpu-compositing");
    }

    let webview = match WebViewBuilder::new_with_web_context(&mut web_context)
        .with_theme(webview_theme(&prefs))
        .with_additional_browser_args(&browser_args)
        .with_html(&boot_html)
        .with_initialization_script(&init_script)
        .with_background_color(if prefs.is_dark {
            (24, 24, 24, 255)
        } else {
            (252, 252, 253, 255)
        })
        .with_ipc_handler(move |req| {
            let _ = ipc_proxy.send_event(AppEvent::IpcMessage(req.body().to_string()));
        })
        .with_on_page_load_handler(move |event, url| {
            if matches!(event, PageLoadEvent::Finished) && !url.starts_with("chrome-error:") {
                let _ = load_proxy.send_event(AppEvent::RevealInitialWindow);
            }
            if matches!(event, PageLoadEvent::Finished) && url.starts_with("chrome-error:") {
                let _ = load_proxy.send_event(AppEvent::PageLoadFailed(
                    "工作区页面载入失败（本地连接中断或被系统代理拦截），请点击重新载入。".into(),
                ));
            }
        })
        .with_navigation_handler(|url| {
            if url.starts_with("http://127.0.0.1:")
                || url.starts_with("http://localhost:")
                || url.starts_with("about:")
                || url.starts_with("data:")
                || url.starts_with("blob:")
            {
                true
            } else {
                if url.starts_with("http://") || url.starts_with("https://") {
                    open_external(&url);
                }
                false
            }
        })
        .with_new_window_req_handler(|url, _features| {
            if url.starts_with("http://") || url.starts_with("https://") {
                open_external(&url);
            }
            wry::NewWindowResponse::Deny
        })
        .with_drag_drop_handler(move |event| match event {
            DragDropEvent::Enter { .. } => {
                let _ = drag_proxy.send_event(AppEvent::DragOverlay(true));
                true
            }
            DragDropEvent::Leave => {
                let _ = drag_proxy.send_event(AppEvent::DragOverlay(false));
                true
            }
            DragDropEvent::Drop { paths, .. } => {
                let _ = drag_proxy.send_event(AppEvent::DragOverlay(false));
                if !paths.is_empty() {
                    let _ = drag_proxy.send_event(AppEvent::FilesDropped(paths));
                    return true;
                }
                false
            }
            _ => false,
        })
        .build(&window)
    {
        Ok(wv) => wv,
        Err(err) => {
            show_error_box(
                0,
                "ccode 启动失败",
                &format!(
                    "无法初始化 Microsoft Edge WebView2 运行时：\n{err}\n\n请确认系统已安装 Edge WebView2 Runtime（Windows 11 默认自带，Windows 10 可从微软官网安装 Evergreen Standalone Installer）。"
                ),
            );
            return;
        }
    };
    if (prefs.zoom - 1.0).abs() > 0.01 {
        let _ = webview.zoom(prefs.zoom.clamp(0.75, 1.5));
    }
    // WebView construction returns before the initial document is ready.
    let restore_maximized = prefs.maximized;
    let mut reveal_pending = !start_minimized;
    if reveal_pending {
        let fallback = proxy.clone();
        thread::spawn(move || {
            thread::sleep(Duration::from_secs(3));
            let _ = fallback.send_event(AppEvent::RevealInitialWindow);
        });
    }

    if check_startup_window {
        let exit_proxy = proxy.clone();
        thread::spawn(move || {
            thread::sleep(Duration::from_millis(600));
            let _ = exit_proxy.send_event(AppEvent::CheckStartupExit);
        });
    }

    let mut showing_workspace = false;
    let mut navigating_url: Option<String> = None;
    let mut page_attempt: u64 = 0;
    let mut page_error: Option<String> = None;
    let mut cluster_cursors = ClusterCursorOverlayManager::new();
    let hud_proxy = proxy.clone();
    let mut computer_hud = ComputerHudManager::new(move |action| {
        let _ = hud_proxy.send_event(AppEvent::Hud(action));
    });
    // A board refresh must not clear the active chat pointer.
    let mut chat_cursor = cursor_overlay::ChatCursor::new();
    let surface_sync_gen = Arc::new(AtomicU64::new(0));
    let surface_sync_armed = Arc::new(AtomicBool::new(false));
    let mut latest_snapshot = server.snapshot();
    if let ServerPhase::Running(ref url) = latest_snapshot.phase {
        navigating_url = Some(url.clone());
        page_attempt = 1;
        spawn_watchdog(proxy.clone(), page_attempt, 30);
        let nav_url = latest_snapshot
            .auth_launch_url()
            .unwrap_or_else(|| url.clone());
        let _ = webview.load_url(&nav_url);
    }

    let push_boot_state =
        |webview: &wry::WebView, snap: &ServerSnapshot, dark: bool, pg_err: Option<&str>| {
            let (failure, retries_page, caption) = match &snap.phase {
                ServerPhase::Failed(msg) => (Some(msg.clone()), false, "本地服务启动失败"),
                ServerPhase::Running(_) if pg_err.is_some() => (
                    pg_err.map(|s| s.to_string()),
                    true,
                    "工作区页面暂未就绪",
                ),
                other => (None, false, other.caption()),
            };
            let mut logs = Vec::new();
            if let Some(ref prev) = snap.previous_failure {
                logs.push(format!("上次失败：{prev}"));
                logs.push("本次启动日志".to_string());
            }
            logs.extend(snap.logs.iter().cloned());

            let payload = StartupPayload {
                dark,
                caption: caption.to_string(),
                failure,
                retries_page,
                logs,
            };
            if let Ok(json) = serde_json::to_string(&payload) {
                let js = format!("window.__ccodeBoot && window.__ccodeBoot.update({json});");
                let _ = webview.evaluate_script(&js);
            }
        };

    fn sync_webview_surface(hwnd: isize, webview: &wry::WebView, pulse: bool) {
        let Some((w, h)) = get_client_physical_size(hwnd) else {
            return;
        };
        if pulse && h > 2 {
            // 1px bounds pulse synchronously forces Edge WebView2's ICoreWebView2Controller
            // to recommit its DirectComposition D3D11 swapchain, preventing persistent black
            // screens after `Shift+Win+Up` vertical maximize, multi-monitor snaps, or restore.
            let _ = webview.set_bounds(WryRect {
                position: PhysicalPosition::new(0i32, 0i32).into(),
                size: PhysicalSize::new(w, h - 1).into(),
            });
        }
        let _ = webview.set_bounds(WryRect {
            position: PhysicalPosition::new(0i32, 0i32).into(),
            size: PhysicalSize::new(w, h).into(),
        });
        let _ = webview.set_visible(true);
        force_redraw_window(hwnd);
        if pulse {
            install_webview_hit_test_hook(hwnd);
            let _ = webview.evaluate_script(
                "requestAnimationFrame(function(){ window.dispatchEvent(new Event('resize')); });",
            );
        }
    }

    fn schedule_surface_sync(
        hwnd: isize,
        webview: &wry::WebView,
        proxy: &EventLoopProxy<AppEvent>,
        gen_counter: &Arc<AtomicU64>,
        armed: &Arc<AtomicBool>,
        pulse: bool,
    ) {
        let generation = gen_counter.fetch_add(1, Ordering::AcqRel).wrapping_add(1);
        sync_webview_surface(hwnd, webview, false);
        if armed.swap(true, Ordering::AcqRel) {
            return;
        }
        let p = proxy.clone();
        let gen_ref = Arc::clone(gen_counter);
        let armed_ref = Arc::clone(armed);
        thread::spawn(move || {
            thread::sleep(Duration::from_millis(60));
            let latest = gen_ref.load(Ordering::Acquire);
            let _ = p.send_event(AppEvent::SyncWebViewSurface {
                generation: latest,
                pulse,
            });
            if pulse {
                thread::sleep(Duration::from_millis(140));
                let settled = gen_ref.load(Ordering::Acquire);
                let _ = p.send_event(AppEvent::SyncWebViewSurface {
                    generation: settled,
                    pulse: true,
                });
            }
            armed_ref.store(false, Ordering::Release);
            let after = gen_ref.load(Ordering::Acquire);
            if after != generation && !armed_ref.swap(true, Ordering::AcqRel) {
                thread::sleep(Duration::from_millis(80));
                let _ = p.send_event(AppEvent::SyncWebViewSurface {
                    generation: gen_ref.load(Ordering::Acquire),
                    pulse: true,
                });
                armed_ref.store(false, Ordering::Release);
            }
        });
    }

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;

        match event {
            Event::RedrawEventsCleared => {
                let now = std::time::Instant::now();
                if chat_cursor.tick(now) {
                    *control_flow = ControlFlow::WaitUntil(now + Duration::from_millis(16));
                }
            }
            Event::WindowEvent {
                event: WindowEvent::CloseRequested,
                ..
            } | Event::UserEvent(AppEvent::RequestClose) => {
                let mode = if check_startup_window || smoke_test {
                    "exit"
                } else {
                    effective_close_behavior(&prefs)
                };
                let action = if mode == "ask" {
                    let Some((choice, remember)) = ask_window_close(hwnd) else { return };
                    if remember {
                        prefs.close_behavior = choice.into();
                        prefs.close_to_tray = false;
                        set_close_to_tray_flag(false);
                        let _ = webview.evaluate_script(&format!(
                            "window.__ccodeWinState?.({{closeBehavior:{},closeToTray:false}});",
                            js_str(choice)
                        ));
                    }
                    choice
                } else {
                    mode
                };
                save_window_prefs(&window, server.data_dir(), &mut prefs);
                match action {
                    "tray" => window.set_visible(false),
                    "minimize" => window.set_minimized(true),
                    _ => {
                        chat_cursor.shutdown();
                        computer_hud.shutdown();
                        cluster_cursors.shutdown();
                        shell_guard.cleanup();
                        server.stop();
                        *control_flow = ControlFlow::Exit;
                    }
                }
            }

            Event::WindowEvent {
                event: WindowEvent::Destroyed,
                ..
            } => {
                save_window_prefs(&window, server.data_dir(), &mut prefs);
                chat_cursor.shutdown();
                computer_hud.shutdown();
                cluster_cursors.shutdown();
                shell_guard.cleanup();
                server.stop();
                *control_flow = ControlFlow::Exit;
            }

            Event::LoopDestroyed => {
                chat_cursor.shutdown();
                computer_hud.shutdown();
                cluster_cursors.shutdown();
                shell_guard.cleanup();
                server.stop();
            }

            Event::UserEvent(AppEvent::Shell(action)) => match action {
                ShellAction::ShowWindow => {
                    window.set_visible(true);
                    restore_and_focus_window(hwnd);
                    schedule_surface_sync(
                        hwnd,
                        &webview,
                        &proxy,
                        &surface_sync_gen,
                        &surface_sync_armed,
                        true,
                    );
                    let _ = webview.focus();
                    // Pick up any folder or file path handed off by Explorer context menu / Open With
                    if let Ok(raw) = fs::read_to_string(&handoff_file) {
                        let _ = fs::remove_file(&handoff_file);
                        let p = PathBuf::from(raw.trim());
                        let (folder_opt, file_opt) = classify_cli_target(&p);
                        if let Some(folder) = folder_opt {
                            if showing_workspace {
                                let js = format!(
                                    "window.ccodeAttachFolder && window.ccodeAttachFolder({});",
                                    js_str(&folder.to_string_lossy())
                                );
                                let _ = webview.evaluate_script(&js);
                            } else {
                                pending_folder = Some(folder);
                            }
                        }
                        if let Some(file) = file_opt {
                            if showing_workspace {
                                let _ = proxy.send_event(AppEvent::FilesDropped(vec![file]));
                            } else {
                                pending_file = Some(file);
                            }
                        }
                    }
                }
                ShellAction::ToggleVisible => {
                    if window.is_visible() && !window.is_minimized() {
                        window.set_visible(false);
                    } else {
                        window.set_visible(true);
                        restore_and_focus_window(hwnd);
                        let _ = webview.focus();
                    }
                }
                ShellAction::OpenControlCenter => {
                    window.set_visible(true);
                    restore_and_focus_window(hwnd);
                    let _ = webview.focus();
                    if showing_workspace {
                        let _ = webview.evaluate_script(
                            "window.ccodeWinControl && window.ccodeWinControl.open();",
                        );
                    }
                }
                ShellAction::TakeScreenshot => {
                    window.set_visible(true);
                    restore_and_focus_window(hwnd);
                    if showing_workspace {
                        let _ = webview.evaluate_script(
                            "window.ccodeWinControl && window.ccodeWinControl.screenshot();",
                        );
                    }
                }
                ShellAction::ToggleCloseToTray => {
                    let next_tray = effective_close_behavior(&prefs) != "tray";
                    prefs.close_to_tray = next_tray;
                    prefs.close_behavior = if next_tray { "tray" } else { "exit" }.to_string();
                    set_close_to_tray_flag(prefs.close_to_tray);
                    save_prefs(server.data_dir(), &prefs);
                    let js = format!(
                        "window.__ccodeWinState && window.__ccodeWinState({{ closeToTray: {}, closeBehavior: {} }});",
                        if prefs.close_to_tray { "true" } else { "false" },
                        js_str(effective_close_behavior(&prefs))
                    );
                    let _ = webview.evaluate_script(&js);
                }
                ShellAction::RestartServer => {
                    showing_workspace = false;
                    navigating_url = None;
                    page_error = None;
                    let _ = webview.load_html(&startup::render_html(prefs.is_dark));
                    server.retry();
                }
                ShellAction::QuitApp => {
                    save_window_prefs(&window, server.data_dir(), &mut prefs);
                    chat_cursor.shutdown();
                    computer_hud.shutdown();
                    cluster_cursors.shutdown();
                    shell_guard.cleanup();
                    server.stop();
                    *control_flow = ControlFlow::Exit;
                }
                ShellAction::MaximizedChanged(maxed) => {
                    let js = format!(
                        "window.__ccodeWinState && window.__ccodeWinState({{ maximized: {} }});",
                        if maxed { "true" } else { "false" }
                    );
                    let _ = webview.evaluate_script(&js);
                }
                ShellAction::OsThemeChanged(dark) => {
                    if prefs.follow_system_theme {
                        prefs.is_dark = dark;
                        prefs.theme = "system".to_string();
                        set_shell_theme_dark(dark);
                        set_window_dark_mode(hwnd, dark);
                        save_prefs(server.data_dir(), &prefs);
                        let js = format!(
                            "window.ccodeApplyTheme && window.ccodeApplyTheme('system', {dark});"
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                }
                ShellAction::MaxButtonState { hovered, pressed } => {
                    let js = format!(
                        "window.__ccodeWinState && window.__ccodeWinState({{ maxHover: {}, maxActive: {} }});",
                        if hovered { "true" } else { "false" },
                        if pressed { "true" } else { "false" }
                    );
                    let _ = webview.evaluate_script(&js);
                }
                ShellAction::DpiChanged => {
                    set_shell_theme_dark(prefs.is_dark);
                    set_window_dark_mode(hwnd, prefs.is_dark);
                    schedule_surface_sync(
                        hwnd,
                        &webview,
                        &proxy,
                        &surface_sync_gen,
                        &surface_sync_armed,
                        true,
                    );
                    let _ = webview.evaluate_script(
                        "window.__ccodeWinState && window.__ccodeWinState({ dpiChanged: true });",
                    );
                }
                ShellAction::SurfaceSync { force_recommit } => {
                    if window.is_visible() && !window.is_minimized() {
                        schedule_surface_sync(
                            hwnd,
                            &webview,
                            &proxy,
                            &surface_sync_gen,
                            &surface_sync_armed,
                            force_recommit,
                        );
                    }
                }
                ShellAction::EmergencyStop => {
                    // CU-06: Fire backend emergency stop immediately even when another app has focus.
                    cluster_cursors.shutdown();
                    chat_cursor.shutdown();
                    computer_hud.mark_emergency_stopped();
                    if let Some(port) = latest_snapshot
                        .active_url
                        .as_deref()
                        .and_then(extract_port_from_url)
                    {
                        let tok = latest_snapshot.auth_token.clone();
                        thread::spawn(move || {
                            let _ = post_local_computer_action(
                                port,
                                tok.as_deref(),
                                "emergency-stop",
                                "default",
                                "Windows 系统级全局紧急停止热键触发",
                            );
                        });
                    }
                    if showing_workspace {
                        let _ = webview.evaluate_script(
                            "(function(){ window.ccodeRefreshComputerPanel?.(false); if (typeof toast === 'function') toast('已触发系统级全局紧急停止', 'err'); })();",
                        );
                    }
                }
            },

            Event::UserEvent(AppEvent::Hud(action)) => match action {
                HudAction::ReturnToChat => {
                    window.set_visible(true);
                    restore_and_focus_window(hwnd);
                    let _ = webview.focus();
                    if showing_workspace {
                        let _ = webview.evaluate_script(
                            "document.getElementById('userInput')?.focus();",
                        );
                    }
                }
                HudAction::TogglePause {
                    conversation_id,
                    resume,
                } => {
                    if let Some(port) = latest_snapshot
                        .active_url
                        .as_deref()
                        .and_then(extract_port_from_url)
                    {
                        let tok = latest_snapshot.auth_token.clone();
                        let ep = if resume { "resume" } else { "pause" };
                        thread::spawn(move || {
                            let _ = post_local_computer_action(
                                port,
                                tok.as_deref(),
                                ep,
                                &conversation_id,
                                "悬浮 HUD 按钮操作",
                            );
                        });
                    }
                    if showing_workspace {
                        let _ = webview.evaluate_script("window.ccodeRefreshComputerPanel?.(false);");
                    }
                }
                HudAction::Takeover { conversation_id } => {
                    if let Some(port) = latest_snapshot
                        .active_url
                        .as_deref()
                        .and_then(extract_port_from_url)
                    {
                        let tok = latest_snapshot.auth_token.clone();
                        thread::spawn(move || {
                            let _ = post_local_computer_action(
                                port,
                                tok.as_deref(),
                                "takeover",
                                &conversation_id,
                                "悬浮 HUD 手动接管",
                            );
                        });
                    }
                    if showing_workspace {
                        let _ = webview.evaluate_script("window.ccodeRefreshComputerPanel?.(false);");
                    }
                }
                HudAction::Stop {
                    conversation_id,
                    reset_emergency,
                } => {
                    if !reset_emergency {
                        cluster_cursors.shutdown();
                        chat_cursor.shutdown();
                        computer_hud.shutdown();
                    }
                    if let Some(port) = latest_snapshot
                        .active_url
                        .as_deref()
                        .and_then(extract_port_from_url)
                    {
                        let tok = latest_snapshot.auth_token.clone();
                        let ep = if reset_emergency {
                            "emergency-stop/reset"
                        } else {
                            "stop"
                        };
                        thread::spawn(move || {
                            let _ = post_local_computer_action(
                                port,
                                tok.as_deref(),
                                ep,
                                &conversation_id,
                                "悬浮 HUD 停止任务",
                            );
                        });
                    }
                    if showing_workspace {
                        let _ = webview.evaluate_script("window.ccodeRefreshComputerPanel?.(false);");
                    }
                }
            },

            Event::UserEvent(AppEvent::SyncWebViewSurface { generation, pulse }) => {
                if generation == surface_sync_gen.load(Ordering::Acquire)
                    && window.is_visible()
                    && !window.is_minimized()
                {
                    sync_webview_surface(hwnd, &webview, pulse);
                }
            }

            Event::WindowEvent {
                event: WindowEvent::Resized(_) | WindowEvent::ScaleFactorChanged { .. },
                ..
            } => {
                if window.is_visible() && !window.is_minimized() {
                    schedule_surface_sync(
                        hwnd,
                        &webview,
                        &proxy,
                        &surface_sync_gen,
                        &surface_sync_armed,
                        true,
                    );
                }
            }

            Event::WindowEvent {
                event: WindowEvent::Focused(true),
                ..
            } => {
                let _ = webview.focus();
            }

            Event::UserEvent(AppEvent::RevealInitialWindow) => {
                if reveal_pending {
                    reveal_pending = false;
                    if restore_maximized { window.set_maximized(true); }
                    window.set_visible(true);
                    let _ = webview.focus();
                }
            }
            Event::UserEvent(AppEvent::CheckStartupExit) => {
                cluster_cursors.shutdown();
                shell_guard.cleanup();
                server.stop();
                *control_flow = ControlFlow::Exit;
            }

            Event::UserEvent(AppEvent::PageLoadFailed(detail)) => {
                if !showing_workspace {
                    page_error = Some(detail);
                    let _ = webview.load_html(&startup::render_html(prefs.is_dark));
                }
            }

            Event::UserEvent(AppEvent::DragOverlay(show)) => {
                if showing_workspace {
                    let js = if show {
                        "document.getElementById('fileDropOverlay')?.classList.add('on');"
                    } else {
                        "document.getElementById('fileDropOverlay')?.classList.remove('on');"
                    };
                    let _ = webview.evaluate_script(js);
                }
            }

            Event::UserEvent(AppEvent::FolderPicked(folder)) => {
                let js = format!(
                    "window.ccodeAttachFolder && window.ccodeAttachFolder({});",
                    js_str(&folder.to_string_lossy())
                );
                let _ = webview.evaluate_script(&js);
            }

            Event::UserEvent(AppEvent::ServerUpdated(snap)) => {
                let target_url = match &snap.phase {
                    ServerPhase::Running(url) => Some(url.clone()),
                    _ => None,
                };
                latest_snapshot = snap;

                if let Some(url) = target_url {
                    if navigating_url.as_deref() != Some(url.as_str()) {
                        navigating_url = Some(url.clone());
                        page_error = None;
                        page_attempt += 1;
                        spawn_watchdog(proxy.clone(), page_attempt, 30);
                        let nav_url = latest_snapshot
                            .auth_launch_url()
                            .unwrap_or_else(|| url.clone());
                        let _ = webview.load_url(&nav_url);
                    }
                } else {
                    if showing_workspace {
                        showing_workspace = false;
                        navigating_url = None;
                        let _ = webview.load_html(&startup::render_html(prefs.is_dark));
                    }
                    push_boot_state(
                        &webview,
                        &latest_snapshot,
                        prefs.is_dark,
                        page_error.as_deref(),
                    );
                }
            }

            Event::UserEvent(AppEvent::WatchdogExpired(token)) => {
                if token == page_attempt && !showing_workspace && navigating_url.is_some() {
                    page_error = Some(
                        "工作区页面加载超时。本地服务可能仍在运行，可以重试载入页面。".to_string(),
                    );
                    let _ = webview.load_html(&startup::render_html(prefs.is_dark));
                }
            }

            Event::UserEvent(AppEvent::IpcMessage(raw)) => {
                let Ok(msg) = serde_json::from_str::<Value>(&raw) else {
                    return;
                };
                let kind = msg.get("type").and_then(|v| v.as_str()).unwrap_or("");
                match kind {
                    "bootScreenReady" => {
                        if !showing_workspace {
                            push_boot_state(
                                &webview,
                                &latest_snapshot,
                                prefs.is_dark,
                                page_error.as_deref(),
                            );
                        }
                    }
                    "pageReady" => {
                        showing_workspace = true;
                        page_error = None;
                        install_webview_hit_test_hook(hwnd);
                        let maxed = is_window_maximized(hwnd);
                        let js = format!(
                            "window.__ccodeWinState && window.__ccodeWinState({{ maximized: {}, closeToTray: {}, closeBehavior: {}, followSystemTheme: {}, autostart: {}, contextMenu: {}, safeRender: {} }});",
                            if maxed { "true" } else { "false" },
                            if effective_close_behavior(&prefs) == "tray" { "true" } else { "false" },
                            js_str(effective_close_behavior(&prefs)),
                            if prefs.follow_system_theme { "true" } else { "false" },
                            if is_autostart_enabled() { "true" } else { "false" },
                            if is_context_menu_enabled() { "true" } else { "false" },
                            if prefs.disable_gpu { "true" } else { "false" }
                        );
                        let _ = webview.evaluate_script(&js);
                        if let Some(folder) = pending_folder.take() {
                            let attach_js = format!(
                                "setTimeout(() => window.ccodeAttachFolder && window.ccodeAttachFolder({}), 200);",
                                js_str(&folder.to_string_lossy())
                            );
                            let _ = webview.evaluate_script(&attach_js);
                        }
                        if let Some(file) = pending_file.take() {
                            let _ = proxy.send_event(AppEvent::FilesDropped(vec![file]));
                        }
                        if smoke_test {
                            let exit_proxy = proxy.clone();
                            thread::spawn(move || {
                                thread::sleep(Duration::from_millis(500));
                                let _ = exit_proxy.send_event(AppEvent::CheckStartupExit);
                            });
                        }
                    }
                    "pageError" => {
                        let detail = msg
                            .get("message")
                            .and_then(|v| v.as_str())
                            .unwrap_or("工作区页面载入失败。")
                            .to_string();
                        showing_workspace = false;
                        page_error = Some(detail);
                        let _ = webview.load_html(&startup::render_html(prefs.is_dark));
                    }
                    "retryServer" => {
                        showing_workspace = false;
                        navigating_url = None;
                        page_error = None;
                        let _ = webview.load_html(&startup::render_html(prefs.is_dark));
                        server.retry();
                    }
                    "retryPage" => {
                        if let Some(ref err) = page_error {
                            server.record_page_retry(err);
                        }
                        if let Some(url) = latest_snapshot.auth_launch_url() {
                            showing_workspace = false;
                            page_error = None;
                            page_attempt += 1;
                            spawn_watchdog(proxy.clone(), page_attempt, 30);
                            let _ = webview.load_url(&url);
                        } else {
                            server.retry();
                        }
                    }
                    "copyText" => {
                        if let Some(text) = msg.get("text").and_then(|v| v.as_str()) {
                            let _ = copy_to_clipboard(text);
                        }
                    }
                    "threadTitle" => {
                        if let Some(title) = msg.get("title").and_then(|v| v.as_str()) {
                            let clean = title.trim();
                            if clean.is_empty() || clean.eq_ignore_ascii_case("ccode") {
                                window.set_title("ccode");
                            } else {
                                window.set_title(&format!("{clean} — ccode"));
                            }
                        }
                    }
                    "themeChanged" => {
                        if let Some(dark) = msg.get("dark").and_then(|v| v.as_bool()) {
                            let preference = msg.get("preference")
                                .and_then(|v| v.as_str())
                                .filter(|v| matches!(*v, "light" | "dark" | "system"))
                                .unwrap_or(&prefs.theme)
                                .to_owned();
                            if prefs.is_dark != dark || prefs.theme != preference {
                                prefs.is_dark = dark;
                                prefs.follow_system_theme = preference == "system";
                                prefs.theme = preference;
                                set_shell_theme_dark(dark);
                                set_window_dark_mode(hwnd, dark);
                                let _ = webview.set_theme(webview_theme(&prefs));
                                save_prefs(server.data_dir(), &prefs);
                            }
                        }
                    }
                    "chooseFolder" => {
                        spawn_folder_picker(proxy.clone());
                    }
                    "revealPath" => {
                        let raw_path = msg.get("path").and_then(|v| v.as_str()).unwrap_or("").trim();
                        if raw_path.is_empty() {
                            thread::spawn(move || {
                                show_info_box(hwnd, "ccode", "请先为当前对话选择项目文件夹。");
                            });
                        } else {
                            let p = Path::new(raw_path);
                            if p.exists() {
                                reveal_in_explorer(p);
                            } else {
                                thread::spawn(move || {
                                    show_info_box(hwnd, "ccode", "找不到当前项目路径，请重新选择。");
                                });
                            }
                        }
                    }
                    "openDataDir" => {
                        reveal_in_explorer(server.data_dir());
                    }
                    "reloadPage" => {
                        if let Some(url) = latest_snapshot.auth_launch_url() {
                            let _ = webview.load_url(&url);
                        }
                    }
                    "zoom" => {
                        let dir = msg.get("dir").and_then(|v| v.as_str()).unwrap_or("reset");
                        match dir {
                            "in" => prefs.zoom = (prefs.zoom + 0.1).clamp(0.75, 1.5),
                            "out" => prefs.zoom = (prefs.zoom - 0.1).clamp(0.75, 1.5),
                            _ => prefs.zoom = 1.0,
                        }
                        let _ = webview.zoom(prefs.zoom);
                        save_prefs(server.data_dir(), &prefs);
                        let pct = (prefs.zoom * 100.0).round() as i32;
                        let label = if pct == 100 {
                            "界面缩放已重置为 100%".to_string()
                        } else {
                            format!("界面缩放 {pct}%")
                        };
                        let js = format!(
                            "typeof toast === 'function' && toast({}, 'ok');",
                            js_str(&label)
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                    "serviceStatus" => {
                        let snap = server.snapshot();
                        let url_line = snap.active_url.as_deref().unwrap_or("未就绪");
                        let tail: String = snap
                            .logs
                            .iter()
                            .rev()
                            .take(12)
                            .cloned()
                            .collect::<Vec<_>>()
                            .into_iter()
                            .rev()
                            .collect::<Vec<_>>()
                            .join("\n");
                        let gpu_mode = if disable_gpu {
                            "安全渲染（已禁用 GPU）"
                        } else {
                            "硬件加速（默认）"
                        };
                        let text = format!(
                            "ccode Windows 客户端 2.0.1\n\n服务状态：{}\n服务地址：{}\n渲染模式：{}\n数据目录：{}\n\n最近日志：\n{}",
                            snap.phase.status_short(),
                            url_line,
                            gpu_mode,
                            server.data_dir().display(),
                            if tail.is_empty() { "（无日志）" } else { &tail }
                        );
                        thread::spawn(move || {
                            show_info_box(hwnd, "ccode 本地服务状态", &text);
                        });
                    }
                    "restartServer" => {
                        showing_workspace = false;
                        navigating_url = None;
                        page_error = None;
                        let _ = webview.load_html(&startup::render_html(prefs.is_dark));
                        server.retry();
                    }
                    "toggleSafeRender" => {
                        prefs.disable_gpu = !prefs.disable_gpu;
                        save_window_prefs(&window, server.data_dir(), &mut prefs);
                        let exe = std::env::current_exe().ok();
                        cluster_cursors.shutdown();
                        shell_guard.cleanup();
                        server.stop();
                        drop(single_instance.take());
                        if let Some(exe_path) = exe {
                            let _ = Command::new(exe_path).spawn();
                        }
                        *control_flow = ControlFlow::Exit;
                    }
                    "clearCacheAndRestart" => {
                        save_window_prefs(&window, server.data_dir(), &mut prefs);
                        let exe = std::env::current_exe().ok();
                        cluster_cursors.shutdown();
                        shell_guard.cleanup();
                        server.stop();
                        drop(single_instance.take());
                        if let Some(exe_path) = exe {
                            let _ = Command::new(exe_path)
                                .arg("--clean-webview-cache")
                                .spawn();
                        }
                        *control_flow = ControlFlow::Exit;
                    }
                    "windowDrag" => {
                        begin_window_drag(hwnd);
                    }
                    "windowResize" => {
                        if let Some(dir) = msg.get("dir").and_then(|v| v.as_str()) {
                            begin_window_resize(hwnd, dir);
                        }
                    }
                    "windowMinimize" => {
                        minimize_window(hwnd);
                    }
                    "windowToggleMaximize" => {
                        let maxed = toggle_maximize_window(hwnd);
                        let js = format!(
                            "window.__ccodeWinState && window.__ccodeWinState({{ maximized: {} }});",
                            if maxed { "true" } else { "false" }
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                    "windowClose" => {
                        let _ = proxy.send_event(AppEvent::RequestClose);
                    }
                    "taskCompleteSound" => {
                        unsafe { windows_sys::Win32::System::Diagnostics::Debug::MessageBeep(0); }
                    }
                    "setMaxButtonRect" => {
                        install_webview_hit_test_hook(hwnd);
                        let parsed = msg.get("rect").and_then(|r| {
                            let l = r.get("left")?.as_f64()?.round() as i32;
                            let t = r.get("top")?.as_f64()?.round() as i32;
                            let ri = r.get("right")?.as_f64()?.round() as i32;
                            let b = r.get("bottom")?.as_f64()?.round() as i32;
                            Some((l, t, ri, b))
                        });
                        set_max_button_rect(parsed);
                    }
                    "setTaskbarProgress" => {
                        let state = msg.get("state").and_then(|v| v.as_str()).unwrap_or("none");
                        let value = msg.get("value").and_then(|v| v.as_u64());
                        let total = msg.get("total").and_then(|v| v.as_u64());
                        set_taskbar_progress(hwnd, state, value, total);
                    }
                    "notifyBackground" => {
                        let title = msg
                            .get("title")
                            .and_then(|v| v.as_str())
                            .unwrap_or("ccode");
                        let body = msg
                            .get("body")
                            .and_then(|v| v.as_str())
                            .unwrap_or("后台任务已完成，点击恢复窗口查看。");
                        show_tray_notification(hwnd, title, body);
                    }
                    "toggleCloseToTray" => {
                        let next_tray = effective_close_behavior(&prefs) != "tray";
                        prefs.close_to_tray = next_tray;
                        prefs.close_behavior = if next_tray { "tray" } else { "exit" }.to_string();
                        set_close_to_tray_flag(prefs.close_to_tray);
                        save_prefs(server.data_dir(), &prefs);
                        let js = format!(
                            "window.__ccodeWinState && window.__ccodeWinState({{ closeToTray: {}, closeBehavior: {} }});",
                            if prefs.close_to_tray { "true" } else { "false" },
                            js_str(effective_close_behavior(&prefs))
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                    "setCloseBehavior" => {
                        let raw_mode = msg.get("mode").and_then(|v| v.as_str()).unwrap_or("ask");
                        let mode = match raw_mode {
                            "tray" => "tray",
                            "minimize" => "minimize",
                            "exit" => "exit",
                            _ => "ask",
                        };
                        prefs.close_behavior = mode.to_string();
                        prefs.close_to_tray = mode == "tray";
                        set_close_to_tray_flag(prefs.close_to_tray);
                        save_prefs(server.data_dir(), &prefs);
                        let js = format!(
                            "window.__ccodeWinState && window.__ccodeWinState({{ closeToTray: {}, closeBehavior: {} }});",
                            if prefs.close_to_tray { "true" } else { "false" },
                            js_str(mode)
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                    "toggleFollowSystemTheme" => {
                        prefs.follow_system_theme = !prefs.follow_system_theme;
                        if prefs.follow_system_theme {
                            prefs.is_dark = read_os_dark_theme();
                        }
                        prefs.theme = if prefs.follow_system_theme {
                            "system"
                        } else if prefs.is_dark {
                            "dark"
                        } else {
                            "light"
                        }.to_owned();
                        set_shell_theme_dark(prefs.is_dark);
                        set_window_dark_mode(hwnd, prefs.is_dark);
                        let _ = webview.set_theme(webview_theme(&prefs));
                        let script = format!("window.ccodeApplyTheme?.({}, {});", js_str(&prefs.theme), prefs.is_dark);
                        let _ = webview.evaluate_script(&script);
                        save_prefs(server.data_dir(), &prefs);
                        let js = format!(
                            "window.__ccodeWinState && window.__ccodeWinState({{ followSystemTheme: {} }});",
                            if prefs.follow_system_theme { "true" } else { "false" }
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                    "toggleAutostart" => {
                        let next = !is_autostart_enabled();
                        let _ = set_autostart(next);
                        let actual = is_autostart_enabled();
                        let js = format!(
                            "window.__ccodeWinState && window.__ccodeWinState({{ autostart: {} }});",
                            if actual { "true" } else { "false" }
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                    "toggleContextMenu" => {
                        let next = !is_context_menu_enabled();
                        let _ = set_context_menu(next);
                        let actual = is_context_menu_enabled();
                        let js = format!(
                            "window.__ccodeWinState && window.__ccodeWinState({{ contextMenu: {} }});",
                            if actual { "true" } else { "false" }
                        );
                        let _ = webview.evaluate_script(&js);
                    }
                    "computerHud" => {
                        if let Some(payload) = msg
                            .get("state")
                            .cloned()
                            .and_then(|v| serde_json::from_value::<ComputerHudPayload>(v).ok())
                        {
                            computer_hud.update(&payload);
                        }
                    }
                    "computerCursor" => {
                        let item: Option<ClusterCursorItem> = msg
                            .get("cursor")
                            .cloned()
                            .and_then(|v| serde_json::from_value(v).ok());
                        let animate = msg
                            .pointer("/cursor/animate")
                            .and_then(|v| v.as_bool())
                            .unwrap_or(false);
                        chat_cursor.update(item, animate);
                    }
                    "clusterCursors" => {
                        let items: Vec<ClusterCursorItem> = msg
                            .get("cursors")
                            .cloned()
                            .and_then(|v| serde_json::from_value(v).ok())
                            .unwrap_or_default();
                        cluster_cursors.update(&items);
                    }
                    "quitApp" => {
                        save_window_prefs(&window, server.data_dir(), &mut prefs);
                        chat_cursor.shutdown();
                        computer_hud.shutdown();
                        cluster_cursors.shutdown();
                        shell_guard.cleanup();
                        server.stop();
                        *control_flow = ControlFlow::Exit;
                    }
                    _ => {}
                }
            }

            Event::UserEvent(AppEvent::FilesDropped(paths)) => {
                if !showing_workspace {
                    return;
                }
                let Some(port) = latest_snapshot
                    .active_url
                    .as_deref()
                    .and_then(extract_port_from_url)
                else {
                    return;
                };
                for path in paths {
                    if path.is_dir() {
                        let js = format!(
                            "window.ccodeAttachFolder && window.ccodeAttachFolder({});",
                            js_str(&path.to_string_lossy())
                        );
                        let _ = webview.evaluate_script(&js);
                    } else if path.is_file() {
                        let upload_proxy = proxy.clone();
                        let auth_token = latest_snapshot.auth_token.clone();
                        thread::spawn(move || {
                            let result = upload_file_to_local(port, auth_token.as_deref(), &path);
                            let _ = upload_proxy.send_event(AppEvent::UploadFinished(result));
                        });
                    }
                }
            }

            Event::UserEvent(AppEvent::UploadFinished(result)) => {
                let js = match result {
                    Ok(uploaded) => format!(
                        "(function(){{ var handled = false; if ({p} && typeof window.ccodeHandleUploadedFile === 'function') {{ handled = Boolean(window.ccodeHandleUploadedFile({p}, {{ source: 'native_drop' }})); }} if (!handled) {{ var after = function() {{ if ({id} && typeof selectFile === 'function') selectFile({id}); if (typeof toast === 'function') toast({m}, 'ok'); }}; if (typeof loadFiles === 'function') Promise.resolve(loadFiles()).then(after, after); else after(); }} }})();",
                        p = js_str(&uploaded.payload_json),
                        id = js_str(&uploaded.file_id),
                        m = js_str(&format!("文件已上传: {}", uploaded.filename)),
                    ),
                    Err(reason) => format!(
                        "(function(){{ if (typeof toast === 'function') toast({m}, 'err'); }})();",
                        m = js_str(&reason),
                    ),
                };
                let _ = webview.evaluate_script(&js);
            }

            _ => {}
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    thread_local! {
        static DIALOG_CHOICE: std::cell::Cell<(usize, bool)> = const { std::cell::Cell::new((2, false)) };
    }

    pub(super) unsafe extern "system" fn choose_close_button(
        dialog: windows_sys::Win32::Foundation::HWND, notification: i32,
        _: usize, _: isize, _: isize,
    ) -> i32 {
        use windows_sys::Win32::UI::Controls::{TDM_CLICK_BUTTON, TDM_CLICK_VERIFICATION, TDN_CREATED};
        use windows_sys::Win32::UI::WindowsAndMessaging::PostMessageW;
        if notification == TDN_CREATED {
            let (button, remember) = DIALOG_CHOICE.with(|choice| choice.get());
            PostMessageW(dialog, TDM_CLICK_VERIFICATION as u32, remember as usize, 0);
            PostMessageW(dialog, TDM_CLICK_BUTTON as u32, button, 0);
        }
        0
    }

    #[test]
    #[ignore = "opens a native Windows task dialog"]
    fn native_close_dialog() {
        for (button, remember, expected) in [
            (101, false, Some(("minimize", false))),
            (101, true, Some(("minimize", true))),
            (102, true, Some(("exit", true))),
            (102, false, Some(("exit", false))),
            (2, true, None),
        ] {
            DIALOG_CHOICE.with(|choice| choice.set((button, remember)));
            assert_eq!(ask_window_close(0), expected);
        }
    }

    #[test]
    fn close_choice_migrates_and_survives_restart() {
        let dir = std::env::temp_dir().join(format!("ccode_close_{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        assert_eq!(effective_close_behavior(&WinPrefs::default()), "ask");
        for (old, expected) in [("exit", "ask"), ("minimize", "minimize"), ("tray", "tray")] {
            let mut prefs = WinPrefs::default();
            prefs.close_behavior = old.into();
            prefs.close_choice_initialized = false;
            save_prefs(&dir, &prefs);
            let mut loaded = load_prefs(&dir);
            assert_eq!(effective_close_behavior(&loaded), expected);
            loaded.close_behavior = old.into();
            save_prefs(&dir, &loaded);
            assert_eq!(effective_close_behavior(&load_prefs(&dir)), old);
        }
        fs::remove_file(prefs_path(&dir)).unwrap();
        fs::remove_dir(dir).unwrap();
    }

    #[test]
    fn classifies_cli_folder_and_file_targets() {
        let dir = std::env::temp_dir().join(format!("ccode_cli_t_{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let file = dir.join("sample.py");
        let _ = fs::write(&file, "print(1)\n");

        let (f_dir, f_file) = classify_cli_target(&dir);
        assert_eq!(f_dir.as_deref(), Some(dir.as_path()));
        assert_eq!(f_file, None);

        let (p_dir, p_file) = classify_cli_target(&file);
        assert_eq!(p_dir.as_deref(), Some(dir.as_path()));
        assert_eq!(p_file.as_deref(), Some(file.as_path()));

        let _ = fs::remove_dir_all(&dir);
    }
}

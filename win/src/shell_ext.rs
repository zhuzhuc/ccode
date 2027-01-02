//! Native Windows 11 desktop shell integration:
//! - Frameless custom titlebar (WM_NCCALCSIZE + WM_NCHITTEST resize borders + DWM shadow/Mica)
//! - Native System Tray icon with context menu & close-to-tray support
//! - Global hotkey (Ctrl+Alt+C) to summon/focus ccode from anywhere
//! - Windows OS dark/light theme detection & live WM_SETTINGCHANGE tracking

use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::sync::atomic::{AtomicBool, AtomicIsize, Ordering};
use std::sync::{Mutex, OnceLock};

use windows_sys::Win32::Foundation::{BOOL, HWND, LPARAM, LRESULT, POINT, RECT, WPARAM};
use windows_sys::Win32::Graphics::Dwm::{DwmExtendFrameIntoClientArea, DwmSetWindowAttribute};
use windows_sys::Win32::Graphics::Gdi::{
    CreateSolidBrush, DeleteObject, FillRect, GetMonitorInfoW, MonitorFromRect, MonitorFromWindow,
    RedrawWindow, ScreenToClient, HDC, MONITORINFO, MONITOR_DEFAULTTONEAREST, RDW_ALLCHILDREN,
    RDW_FRAME, RDW_INVALIDATE, RDW_UPDATENOW,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegCreateKeyExW, RegDeleteTreeW, RegDeleteValueW, RegOpenKeyExW, RegQueryValueExW,
    RegSetValueExW, HKEY, HKEY_CURRENT_USER, KEY_READ, KEY_WRITE, REG_DWORD, REG_OPTION_NON_VOLATILE,
    REG_SZ,
};
use windows_sys::Win32::UI::Controls::MARGINS;
use windows_sys::Win32::UI::HiDpi::{GetDpiForWindow, GetSystemMetricsForDpi};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
    RegisterHotKey, ReleaseCapture, TrackMouseEvent, UnregisterHotKey, MOD_ALT, MOD_CONTROL,
    MOD_NOREPEAT, MOD_SHIFT, TME_LEAVE, TME_NONCLIENT, TRACKMOUSEEVENT,
};
use windows_sys::Win32::UI::Shell::{
    DefSubclassProc, SetWindowSubclass, Shell_NotifyIconW, NIF_ICON, NIF_INFO, NIF_MESSAGE,
    NIF_TIP, NIIF_INFO, NIIF_NOSOUND, NIM_ADD, NIM_DELETE, NIM_MODIFY, NOTIFYICONDATAW,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    AppendMenuW, CallWindowProcW, CreatePopupMenu, DestroyMenu, EnumChildWindows, GetClientRect,
    GetCursorPos, GetWindowRect, IsIconic, IsZoomed, LoadImageW, PostMessageW, SendMessageW,
    SetForegroundWindow, SetWindowLongPtrW, SetWindowPos, ShowWindow, TrackPopupMenu, GWLP_WNDPROC,
    HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT, HTCAPTION, HTCLIENT, HTLEFT, HTMAXBUTTON, HTRIGHT,
    HTTOP, HTTOPLEFT, HTTOPRIGHT, HTTRANSPARENT, IMAGE_ICON, LR_DEFAULTSIZE, LR_SHARED, MF_CHECKED,
    MF_SEPARATOR, MF_STRING, MF_UNCHECKED, SIZE_MINIMIZED, SM_CXPADDEDBORDER, SM_CXSIZEFRAME,
    SM_CYSIZEFRAME, SWP_FRAMECHANGED, SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SW_MAXIMIZE,
    SW_MINIMIZE, SW_RESTORE, TPM_BOTTOMALIGN, TPM_LEFTALIGN, TPM_RIGHTBUTTON, WINDOWPOS, WM_APP,
    WM_CAPTURECHANGED, WM_CONTEXTMENU, WM_DISPLAYCHANGE, WM_ENTERSIZEMOVE, WM_ERASEBKGND,
    WM_EXITSIZEMOVE, WM_HOTKEY, WM_LBUTTONDBLCLK, WM_LBUTTONUP, WM_MOVE, WM_NCCALCSIZE,
    WM_NCHITTEST, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCMOUSELEAVE, WM_NCMOUSEMOVE, WM_NULL,
    WM_RBUTTONUP, WM_SETTINGCHANGE, WM_SIZE, WM_WINDOWPOSCHANGED, WNDPROC,
};

#[derive(Clone, Copy, Debug)]
pub enum ShellAction {
    ShowWindow,
    ToggleVisible,
    OpenControlCenter,
    TakeScreenshot,
    ToggleCloseToTray,
    RestartServer,
    QuitApp,
    MaximizedChanged(bool),
    OsThemeChanged(bool),
    MaxButtonState { hovered: bool, pressed: bool },
    DpiChanged,
    SurfaceSync { force_recommit: bool },
    EmergencyStop,
}

const WM_APP_TRAY: u32 = WM_APP + 101;
const WM_APP_WAKE: u32 = WM_APP + 102;
const WM_DPICHANGED: u32 = 0x02E0;
const WVR_REDRAW: LRESULT = 0x0300;
const NIN_BALLOONUSERCLICK: u32 = 0x0405;
const HOTKEY_SUMMON_ID: i32 = 0xCC01;
const WEBVIEW_HITTEST_SUBCLASS_ID: usize = 0xCC02;
pub const HOTKEY_EMERGENCY_STOP_ID: i32 = 0xCC03;
const VK_C: u32 = 0x43;
const VK_ESCAPE: u32 = 0x1B;
const VK_BACK: u32 = 0x08;

/// CU-06: Global OS-level emergency stop hotkey candidates (safe, non-conflicting with Task Manager).
pub fn emergency_stop_hotkey_candidates() -> [(u32, u32, &'static str); 2] {
    [
        (MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_ESCAPE, "Ctrl+Alt+Shift+Esc"),
        (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_BACK, "Ctrl+Alt+Backspace"),
    ]
}

const CMD_SHOW: usize = 1001;
const CMD_CONTROL_CENTER: usize = 1002;
const CMD_SCREENSHOT: usize = 1003;
const CMD_TOGGLE_TRAY: usize = 1004;
const CMD_RESTART: usize = 1005;
const CMD_QUIT: usize = 1006;

#[repr(C)]
struct NccalcsizeParams {
    rgrc: [RECT; 3],
    lppos: *mut std::ffi::c_void,
}

static LAST_MONITOR: AtomicIsize = AtomicIsize::new(0);
static ORIG_WNDPROC: AtomicIsize = AtomicIsize::new(0);
static CLOSE_TO_TRAY_FLAG: AtomicBool = AtomicBool::new(false);
static LAST_OS_DARK: AtomicBool = AtomicBool::new(true);
static SHELL_THEME_DARK: AtomicBool = AtomicBool::new(true);
static IN_SIZE_MOVE: AtomicBool = AtomicBool::new(false);
static MAX_BTN_HOVERED: AtomicBool = AtomicBool::new(false);
static MAX_BTN_PRESSED: AtomicBool = AtomicBool::new(false);
static MAX_BTN_RECT: Mutex<Option<RECT>> = Mutex::new(None);
static SHELL_CALLBACK: OnceLock<Box<dyn Fn(ShellAction) + Send + Sync>> = OnceLock::new();

/// Keeps the Win32 `WM_ERASEBKGND` fallback brush matched to the active app theme
/// so rapid Snap / `Shift+Win+Up` resizes never flash a black DWM void behind WebView2.
pub fn set_shell_theme_dark(dark: bool) {
    SHELL_THEME_DARK.store(dark, Ordering::Relaxed);
}

/// Returns the current client area in physical pixels if non-empty.
pub fn get_client_physical_size(hwnd: isize) -> Option<(i32, i32)> {
    if hwnd == 0 {
        return None;
    }
    unsafe {
        let mut rc = RECT {
            left: 0,
            top: 0,
            right: 0,
            bottom: 0,
        };
        if GetClientRect(hwnd as HWND, &mut rc) == 0 {
            return None;
        }
        let w = rc.right - rc.left;
        let h = rc.bottom - rc.top;
        (w > 0 && h > 0).then_some((w, h))
    }
}

/// Forces immediate invalidation and repaint across the host window and WebView2 child HWNDs.
pub fn force_redraw_window(hwnd: isize) {
    if hwnd == 0 {
        return;
    }
    unsafe {
        let _ = RedrawWindow(
            hwnd as HWND,
            std::ptr::null(),
            std::ptr::null_mut(),
            RDW_INVALIDATE | RDW_UPDATENOW | RDW_FRAME | RDW_ALLCHILDREN,
        );
    }
}

/// Updates the client-relative physical pixel rectangle of the custom Maximize
/// button so `WM_NCHITTEST` returns `HTMAXBUTTON` (enabling Windows 11 Snap Layouts).
/// Pass `None` (or an empty rect) when a modal overlay covers the titlebar.
pub fn set_max_button_rect(rect: Option<(i32, i32, i32, i32)>) {
    let mut guard = MAX_BTN_RECT.lock().unwrap();
    *guard = rect
        .filter(|&(l, t, r, b)| r > l && b > t)
        .map(|(left, top, right, bottom)| RECT {
            left,
            top,
            right,
            bottom,
        });
}

fn rect_contains(rect: &RECT, x: i32, y: i32) -> bool {
    rect.right > rect.left
        && rect.bottom > rect.top
        && x >= rect.left
        && x < rect.right
        && y >= rect.top
        && y < rect.bottom
}

unsafe fn point_in_max_button(top_hwnd: HWND, screen_x: i32, screen_y: i32) -> bool {
    let rect = match MAX_BTN_RECT.lock().ok().and_then(|g| *g) {
        Some(r) => r,
        None => return false,
    };
    let mut pt = POINT {
        x: screen_x,
        y: screen_y,
    };
    if ScreenToClient(top_hwnd, &mut pt) == 0 {
        return false;
    }
    rect_contains(&rect, pt.x, pt.y)
}

unsafe fn hit_test_resize_border(top_hwnd: HWND, screen_x: i32, screen_y: i32) -> Option<LRESULT> {
    if IsZoomed(top_hwnd) != 0 {
        return None;
    }
    let mut rect = RECT {
        left: 0,
        top: 0,
        right: 0,
        bottom: 0,
    };
    if GetWindowRect(top_hwnd, &mut rect) == 0 {
        return None;
    }
    let border = 6;
    let left = screen_x < rect.left + border;
    let right = screen_x >= rect.right - border;
    let top = screen_y < rect.top + border;
    let bottom = screen_y >= rect.bottom - border;
    if top && left {
        return Some(HTTOPLEFT as LRESULT);
    }
    if top && right {
        return Some(HTTOPRIGHT as LRESULT);
    }
    if bottom && left {
        return Some(HTBOTTOMLEFT as LRESULT);
    }
    if bottom && right {
        return Some(HTBOTTOMRIGHT as LRESULT);
    }
    if left {
        return Some(HTLEFT as LRESULT);
    }
    if right {
        return Some(HTRIGHT as LRESULT);
    }
    if top {
        return Some(HTTOP as LRESULT);
    }
    if bottom {
        return Some(HTBOTTOM as LRESULT);
    }
    None
}

unsafe extern "system" fn webview_child_subclass_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
    _uid: usize,
    dw_ref_data: usize,
) -> LRESULT {
    if msg == WM_NCHITTEST {
        let top_hwnd = dw_ref_data as HWND;
        let x = (lparam & 0xFFFF) as i16 as i32;
        let y = ((lparam >> 16) & 0xFFFF) as i16 as i32;
        if !top_hwnd.is_null()
            && (point_in_max_button(top_hwnd, x, y)
                || hit_test_resize_border(top_hwnd, x, y).is_some())
        {
            return HTTRANSPARENT as LRESULT;
        }
    }
    DefSubclassProc(hwnd, msg, wparam, lparam)
}

unsafe extern "system" fn enum_subclass_webview_child(child: HWND, lparam: LPARAM) -> BOOL {
    let top_hwnd = lparam as usize;
    let _ = SetWindowSubclass(
        child,
        Some(webview_child_subclass_proc),
        WEBVIEW_HITTEST_SUBCLASS_ID,
        top_hwnd,
    );
    1
}

/// Hooks WebView2 child HWNDs (`Chrome_WidgetWin_0` / `Chrome_RenderWidgetHostHWND`)
/// so `WM_NCHITTEST` over the Maximize button and frameless resize edges bubbles up
/// to our top-level window (required for Windows 11 Snap Layouts). Idempotent.
pub fn install_webview_hit_test_hook(top_hwnd: isize) {
    if top_hwnd == 0 {
        return;
    }
    unsafe {
        let _ = EnumChildWindows(
            top_hwnd as HWND,
            Some(enum_subclass_webview_child),
            top_hwnd as LPARAM,
        );
    }
}

fn to_wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(Some(0)).collect()
}

fn emit(action: ShellAction) {
    if let Some(cb) = SHELL_CALLBACK.get() {
        cb(action);
    }
}

pub fn set_close_to_tray_flag(enabled: bool) {
    CLOSE_TO_TRAY_FLAG.store(enabled, Ordering::Relaxed);
}

/// Reads Windows' current App theme (`AppsUseLightTheme == 0` -> dark).
pub fn read_os_dark_theme() -> bool {
    let subkey = to_wide("Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize");
    let value_name = to_wide("AppsUseLightTheme");
    unsafe {
        let mut hkey: HKEY = std::ptr::null_mut();
        if RegOpenKeyExW(HKEY_CURRENT_USER, subkey.as_ptr(), 0, KEY_READ, &mut hkey) != 0 {
            return true;
        }
        let mut data: u32 = 0;
        let mut data_len = std::mem::size_of::<u32>() as u32;
        let mut reg_type: u32 = 0;
        let status = RegQueryValueExW(
            hkey,
            value_name.as_ptr(),
            std::ptr::null_mut(),
            &mut reg_type,
            &mut data as *mut u32 as *mut u8,
            &mut data_len,
        );
        RegCloseKey(hkey);
        if status == 0 && reg_type == REG_DWORD {
            data == 0
        } else {
            true
        }
    }
}

/// Apply Windows 11 Mica backdrop & 1px DWM shadow frame margin for frameless windows.
pub fn apply_mica_and_frame(hwnd: isize) {
    unsafe {
        let margins = MARGINS {
            cxLeftWidth: 0,
            cxRightWidth: 0,
            cyTopHeight: 1,
            cyBottomHeight: 0,
        };
        let _ = DwmExtendFrameIntoClientArea(hwnd as HWND, &margins);

        // Windows 11 22H2+ DWMWA_SYSTEMBACKDROP_TYPE (38): 2 = DWMSBT_MAINWINDOW (Mica)
        let mica: u32 = 2;
        let _ = DwmSetWindowAttribute(
            hwnd as HWND,
            38,
            &mica as *const u32 as *const _,
            std::mem::size_of::<u32>() as u32,
        );

        let _ = SetWindowPos(
            hwnd as HWND,
            std::ptr::null_mut(),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
        );
    }
}

pub fn begin_window_drag(hwnd: isize) {
    unsafe {
        ReleaseCapture();
        SendMessageW(hwnd as HWND, WM_NCLBUTTONDOWN, HTCAPTION as WPARAM, 0);
    }
}

pub fn resize_direction_to_hit(dir: &str) -> Option<u32> {
    match dir {
        "n" => Some(HTTOP),
        "s" => Some(HTBOTTOM),
        "w" => Some(HTLEFT),
        "e" => Some(HTRIGHT),
        "nw" => Some(HTTOPLEFT),
        "ne" => Some(HTTOPRIGHT),
        "sw" => Some(HTBOTTOMLEFT),
        "se" => Some(HTBOTTOMRIGHT),
        _ => None,
    }
}

/// Initiates a native OS border/corner resize loop (`WM_NCLBUTTONDOWN` + `HT*`).
/// Works reliably even when Edge WebView2 (`msedgewebview2.exe`) occupies the
/// full client area and swallows cross-process `WM_NCHITTEST` events.
pub fn begin_window_resize(hwnd: isize, dir: &str) {
    let Some(hit) = resize_direction_to_hit(dir) else {
        return;
    };
    unsafe {
        let h = hwnd as HWND;
        if IsZoomed(h) != 0 {
            return;
        }
        ReleaseCapture();
        SendMessageW(h, WM_NCLBUTTONDOWN, hit as WPARAM, 0);
    }
}

pub fn minimize_window(hwnd: isize) {
    unsafe {
        ShowWindow(hwnd as HWND, SW_MINIMIZE);
    }
}

pub fn toggle_maximize_window(hwnd: isize) -> bool {
    unsafe {
        let h = hwnd as HWND;
        if IsZoomed(h) != 0 {
            ShowWindow(h, SW_RESTORE);
            false
        } else {
            ShowWindow(h, SW_MAXIMIZE);
            true
        }
    }
}

pub fn is_window_maximized(hwnd: isize) -> bool {
    unsafe { IsZoomed(hwnd as HWND) != 0 }
}

pub fn restore_and_focus_window(hwnd: isize) {
    unsafe {
        let h = hwnd as HWND;
        if IsIconic(h) != 0 {
            ShowWindow(h, SW_RESTORE);
        }
        SetForegroundWindow(h);
    }
}

unsafe fn show_tray_context_menu(hwnd: HWND) {
    let menu = CreatePopupMenu();
    if menu.is_null() {
        return;
    }
    let add = |id: usize, text: &str, flags: u32| {
        let w = to_wide(text);
        AppendMenuW(menu, flags, id, w.as_ptr());
    };
    add(CMD_SHOW, "显示 ccode 主窗口", MF_STRING);
    add(CMD_CONTROL_CENTER, "Windows 操控中心\tCtrl+Shift+D", MF_STRING);
    add(CMD_SCREENSHOT, "截取全屏并附加\tCtrl+Shift+X", MF_STRING);
    AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
    let tray_flag = if CLOSE_TO_TRAY_FLAG.load(Ordering::Relaxed) {
        MF_STRING | MF_CHECKED
    } else {
        MF_STRING | MF_UNCHECKED
    };
    add(CMD_TOGGLE_TRAY, "关闭窗口时最小化到托盘", tray_flag);
    add(CMD_RESTART, "重启本地服务", MF_STRING);
    AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
    add(CMD_QUIT, "退出 ccode", MF_STRING);

    let mut pt = POINT { x: 0, y: 0 };
    GetCursorPos(&mut pt);
    SetForegroundWindow(hwnd);
    let chosen = TrackPopupMenu(
        menu,
        TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON | 0x0100, // TPM_RETURNCMD
        pt.x,
        pt.y,
        0,
        hwnd,
        std::ptr::null(),
    ) as usize;
    PostMessageW(hwnd, WM_NULL, 0, 0);
    DestroyMenu(menu);

    match chosen {
        CMD_SHOW => emit(ShellAction::ShowWindow),
        CMD_CONTROL_CENTER => emit(ShellAction::OpenControlCenter),
        CMD_SCREENSHOT => emit(ShellAction::TakeScreenshot),
        CMD_TOGGLE_TRAY => emit(ShellAction::ToggleCloseToTray),
        CMD_RESTART => emit(ShellAction::RestartServer),
        CMD_QUIT => emit(ShellAction::QuitApp),
        _ => {}
    }
}

// Work areas are in signed physical screen coordinates, including monitors
// above or to the left of the primary. Never return a client outside the window.
fn maximized_client_rect(proposed: RECT, work: RECT, monitor: RECT) -> Option<RECT> {
    let mut client = RECT {
        left: proposed.left.max(work.left),
        top: proposed.top.max(work.top),
        right: proposed.right.min(work.right),
        bottom: proposed.bottom.min(work.bottom),
    };
    // Leave one pixel for the auto-hidden taskbar, only at the monitor edge.
    if work.left == monitor.left
        && work.top == monitor.top
        && work.right == monitor.right
        && work.bottom == monitor.bottom
        && client.bottom == monitor.bottom
    {
        client.bottom = client.bottom.saturating_sub(1);
    }
    (client.left < client.right && client.top < client.bottom).then_some(client)
}

// `Shift+Win+Up` stretches a non-maximized (`IsZoomed == 0`) window vertically
// from `work.top` to `work.bottom`, often overhanging by the invisible resize
// frame (`frame_y`). Clamp top/bottom cleanly without interfering with drags.
fn vertical_snap_client_rect(
    proposed: RECT,
    work: RECT,
    monitor: RECT,
    frame_y: i32,
) -> Option<RECT> {
    let tol = frame_y.max(4) + 6;
    let spans_vertical = proposed.top <= work.top
        && proposed.bottom >= work.bottom
        && (work.top - proposed.top) <= tol
        && (proposed.bottom - work.bottom) <= tol;
    if !spans_vertical {
        return None;
    }
    let mut client = RECT {
        left: proposed.left,
        top: proposed.top.max(work.top),
        right: proposed.right,
        bottom: proposed.bottom.min(work.bottom),
    };
    if work.left == monitor.left
        && work.top == monitor.top
        && work.right == monitor.right
        && work.bottom == monitor.bottom
        && client.bottom == monitor.bottom
    {
        client.bottom = client.bottom.saturating_sub(1);
    }
    (client.left < client.right && client.top < client.bottom).then_some(client)
}

unsafe extern "system" fn subclass_wndproc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_NCCALCSIZE if wparam != 0 => {
            let params = &mut *(lparam as *mut NccalcsizeParams);
            let proposed = params.rgrc[0];
            let hmon = MonitorFromRect(&proposed, MONITOR_DEFAULTTONEAREST);
            let mut mi: MONITORINFO = std::mem::zeroed();
            mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
            let has_mi = !hmon.is_null() && GetMonitorInfoW(hmon, &mut mi) != 0;

            if IsZoomed(hwnd) != 0 {
                // During Win+Shift+Arrow the HWND can still be on the source
                // display. rgrc[0] is the proposed outer rect on the destination.
                if has_mi {
                    params.rgrc[0] = maximized_client_rect(proposed, mi.rcWork, mi.rcMonitor)
                        .unwrap_or(proposed);
                } else {
                    let dpi = GetDpiForWindow(hwnd);
                    let dpi = if dpi == 0 { 96 } else { dpi };
                    let fx = GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi)
                        + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi);
                    let fy = GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi)
                        + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi);
                    params.rgrc[0].left += fx;
                    params.rgrc[0].top += fy;
                    params.rgrc[0].right -= fx;
                    params.rgrc[0].bottom -= fy;
                }
            } else if has_mi {
                let dpi = GetDpiForWindow(hwnd);
                let dpi = if dpi == 0 { 96 } else { dpi };
                let fy = GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi)
                    + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi);
                if let Some(snapped) =
                    vertical_snap_client_rect(proposed, mi.rcWork, mi.rcMonitor, fy)
                {
                    params.rgrc[0] = snapped;
                }
            }
            // Return WVR_REDRAW (WVR_HREDRAW | WVR_VREDRAW) instead of 0 so Windows
            // discards stale DWM bits on vertical-only stretches (`Shift+Win+Up`).
            return WVR_REDRAW;
        }
        WM_ERASEBKGND => {
            // Paint theme-matched background color instead of letting DefWindowProc
            // expose a black DWM/Mica void while WebView2 reallocates its swapchain.
            let hdc = wparam as HDC;
            if !hdc.is_null() {
                let mut rc = RECT {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                };
                if GetClientRect(hwnd, &mut rc) != 0 {
                    // COLORREF 0x00BBGGRR matched to WebView2 background (#181818 / #FCFCFD)
                    let color: u32 = if SHELL_THEME_DARK.load(Ordering::Relaxed) {
                        0x0018_1818
                    } else {
                        0x00FD_FCFC
                    };
                    let brush = CreateSolidBrush(color);
                    if !brush.is_null() {
                        let _ = FillRect(hdc, &rc, brush);
                        let _ = DeleteObject(brush as _);
                    }
                }
            }
            return 1;
        }
        WM_NCHITTEST => {
            let x = (lparam & 0xFFFF) as i16 as i32;
            let y = ((lparam >> 16) & 0xFFFF) as i16 as i32;
            // Prioritize HTMAXBUTTON over the top resize strip (except top 3px edge when unmaximized)
            // so hovering the custom Maximize button reliably triggers Windows 11 Snap Layouts.
            let mut rect = RECT {
                left: 0,
                top: 0,
                right: 0,
                bottom: 0,
            };
            let on_outer_top_edge = IsZoomed(hwnd) == 0
                && GetWindowRect(hwnd, &mut rect) != 0
                && y < rect.top + 3;
            if !on_outer_top_edge && point_in_max_button(hwnd, x, y) {
                return HTMAXBUTTON as LRESULT;
            }
            if let Some(hit) = hit_test_resize_border(hwnd, x, y) {
                return hit;
            }
            return HTCLIENT as LRESULT;
        }
        WM_NCMOUSEMOVE => {
            if wparam == HTMAXBUTTON as WPARAM {
                let mut tme = TRACKMOUSEEVENT {
                    cbSize: std::mem::size_of::<TRACKMOUSEEVENT>() as u32,
                    dwFlags: TME_NONCLIENT | TME_LEAVE,
                    hwndTrack: hwnd,
                    dwHoverTime: 0,
                };
                let _ = TrackMouseEvent(&mut tme);
                if !MAX_BTN_HOVERED.swap(true, Ordering::Relaxed) {
                    emit(ShellAction::MaxButtonState {
                        hovered: true,
                        pressed: MAX_BTN_PRESSED.load(Ordering::Relaxed),
                    });
                }
                return 0;
            } else if MAX_BTN_HOVERED.swap(false, Ordering::Relaxed)
                || MAX_BTN_PRESSED.swap(false, Ordering::Relaxed)
            {
                emit(ShellAction::MaxButtonState {
                    hovered: false,
                    pressed: false,
                });
            }
        }
        WM_NCMOUSELEAVE => {
            let had_hover = MAX_BTN_HOVERED.swap(false, Ordering::Relaxed);
            let had_press = MAX_BTN_PRESSED.swap(false, Ordering::Relaxed);
            if had_hover || had_press {
                emit(ShellAction::MaxButtonState {
                    hovered: false,
                    pressed: false,
                });
            }
        }
        WM_NCLBUTTONDOWN if wparam == HTMAXBUTTON as WPARAM => {
            MAX_BTN_HOVERED.store(true, Ordering::Relaxed);
            MAX_BTN_PRESSED.store(true, Ordering::Relaxed);
            emit(ShellAction::MaxButtonState {
                hovered: true,
                pressed: true,
            });
            // Swallow so DefWindowProc never paints a legacy Win32 maximize button over WebView2.
            return 0;
        }
        WM_NCLBUTTONUP if wparam == HTMAXBUTTON as WPARAM => {
            let was_pressed = MAX_BTN_PRESSED.swap(false, Ordering::Relaxed);
            emit(ShellAction::MaxButtonState {
                hovered: MAX_BTN_HOVERED.load(Ordering::Relaxed),
                pressed: false,
            });
            if was_pressed {
                let _ = toggle_maximize_window(hwnd as isize);
            }
            return 0;
        }
        WM_CAPTURECHANGED => {
            if MAX_BTN_PRESSED.swap(false, Ordering::Relaxed) {
                emit(ShellAction::MaxButtonState {
                    hovered: MAX_BTN_HOVERED.load(Ordering::Relaxed),
                    pressed: false,
                });
            }
        }
        WM_ENTERSIZEMOVE => {
            IN_SIZE_MOVE.store(true, Ordering::Relaxed);
        }
        WM_SIZE => {
            emit(ShellAction::MaximizedChanged(IsZoomed(hwnd) != 0));
            if wparam != SIZE_MINIMIZED as WPARAM && !IN_SIZE_MOVE.load(Ordering::Relaxed) {
                emit(ShellAction::SurfaceSync {
                    force_recommit: true,
                });
            }
        }
        WM_EXITSIZEMOVE => {
            IN_SIZE_MOVE.store(false, Ordering::Relaxed);
            if IsIconic(hwnd) == 0 {
                emit(ShellAction::SurfaceSync {
                    force_recommit: true,
                });
            }
        }
        WM_APP_TRAY => {
            let ev = (lparam & 0xFFFF) as u32;
            match ev {
                WM_LBUTTONUP | WM_LBUTTONDBLCLK | NIN_BALLOONUSERCLICK => {
                    emit(ShellAction::ShowWindow)
                }
                WM_RBUTTONUP | WM_CONTEXTMENU => show_tray_context_menu(hwnd),
                _ => {}
            }
            return 0;
        }
        WM_DPICHANGED => {
            emit(ShellAction::DpiChanged);
        }
        WM_APP_WAKE => {
            emit(ShellAction::ShowWindow);
            return 0;
        }
        WM_HOTKEY if wparam as i32 == HOTKEY_SUMMON_ID => {
            emit(ShellAction::ToggleVisible);
            return 0;
        }
        WM_HOTKEY if wparam as i32 == HOTKEY_EMERGENCY_STOP_ID => {
            emit(ShellAction::EmergencyStop);
            return 0;
        }
        WM_SETTINGCHANGE => {
            let dark = read_os_dark_theme();
            if LAST_OS_DARK.swap(dark, Ordering::Relaxed) != dark {
                emit(ShellAction::OsThemeChanged(dark));
            }
        }
        _ => {}
    }

    let orig = ORIG_WNDPROC.load(Ordering::Acquire);
    let result = if orig != 0 {
        let orig_fn: WNDPROC = std::mem::transmute(orig);
        CallWindowProcW(orig_fn, hwnd, msg, wparam, lparam)
    } else {
        0
    };

    // Same-size display moves (`Win+Shift+Arrow`) and vertical snaps (`Shift+Win+Up`)
    // can leave WebView2's DirectComposition swapchain stale even when GDI thinks
    // nothing changed. Invalidate + emit a debounced WebView2 bounds re-sync.
    if matches!(
        msg,
        WM_MOVE | WM_DPICHANGED | WM_DISPLAYCHANGE | WM_WINDOWPOSCHANGED
    ) && IsIconic(hwnd) == 0
    {
        let monitor = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) as isize;
        let monitor_changed = if monitor != 0 {
            LAST_MONITOR.swap(monitor, Ordering::Relaxed) != monitor
        } else {
            false
        };
        let pos_resized = msg == WM_WINDOWPOSCHANGED
            && lparam != 0
            && ((*(lparam as *const WINDOWPOS)).flags & SWP_NOSIZE) == 0;
        if monitor_changed
            || (pos_resized && !IN_SIZE_MOVE.load(Ordering::Relaxed))
            || matches!(msg, WM_DPICHANGED | WM_DISPLAYCHANGE)
        {
            RedrawWindow(
                hwnd,
                std::ptr::null(),
                std::ptr::null_mut(),
                RDW_INVALIDATE | RDW_FRAME | RDW_ALLCHILDREN,
            );
            emit(ShellAction::SurfaceSync {
                force_recommit: true,
            });
        }
    }
    result
}

/// Manages native frameless subclass, system tray icon, and global hotkey lifecycle.
pub struct NativeShellGuard {
    hwnd: HWND,
    tray_added: bool,
    hotkey_registered: bool,
    emergency_hotkey_registered: bool,
}

impl NativeShellGuard {
    pub fn install<F>(
        hwnd: isize,
        enable_tray_and_hotkey: bool,
        close_to_tray: bool,
        on_action: F,
    ) -> Self
    where
        F: Fn(ShellAction) + Send + Sync + 'static,
    {
        LAST_OS_DARK.store(read_os_dark_theme(), Ordering::Relaxed);
        CLOSE_TO_TRAY_FLAG.store(close_to_tray, Ordering::Relaxed);
        let _ = SHELL_CALLBACK.set(Box::new(on_action));

        let h = hwnd as HWND;
        unsafe {
            let prev = SetWindowLongPtrW(
                h,
                GWLP_WNDPROC,
                subclass_wndproc as *const () as usize as isize,
            );
            ORIG_WNDPROC.store(prev, Ordering::Release);
        }
        apply_mica_and_frame(hwnd);

        let mut tray_added = false;
        let mut hotkey_registered = false;
        let mut emergency_hotkey_registered = false;

        if enable_tray_and_hotkey {
            unsafe {
                let hinst = GetModuleHandleW(std::ptr::null());
                let icon_id = 1usize as *const u16;
                let icon = LoadImageW(
                    hinst,
                    icon_id,
                    IMAGE_ICON,
                    16,
                    16,
                    LR_DEFAULTSIZE | LR_SHARED,
                );
                let mut nid: NOTIFYICONDATAW = std::mem::zeroed();
                nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
                nid.hWnd = h;
                nid.uID = 1;
                nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
                nid.uCallbackMessage = WM_APP_TRAY;
                nid.hIcon = icon;
                let tip = to_wide("ccode — Windows 智能工作区 (Ctrl+Alt+C)");
                let max_len = nid.szTip.len().saturating_sub(1);
                for (dst, &src) in nid.szTip.iter_mut().zip(tip.iter().take(max_len)) {
                    *dst = src;
                }
                if Shell_NotifyIconW(NIM_ADD, &nid) != 0 {
                    tray_added = true;
                }

                if RegisterHotKey(h, HOTKEY_SUMMON_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_C)
                    != 0
                {
                    hotkey_registered = true;
                }

                for (mods, vk, _label) in emergency_stop_hotkey_candidates() {
                    if RegisterHotKey(h, HOTKEY_EMERGENCY_STOP_ID, mods, vk) != 0 {
                        emergency_hotkey_registered = true;
                        break;
                    }
                }
            }
        }

        Self {
            hwnd: h,
            tray_added,
            hotkey_registered,
            emergency_hotkey_registered,
        }
    }

    pub fn cleanup(&mut self) {
        unsafe {
            if self.hotkey_registered {
                let _ = UnregisterHotKey(self.hwnd, HOTKEY_SUMMON_ID);
                self.hotkey_registered = false;
            }
            if self.emergency_hotkey_registered {
                let _ = UnregisterHotKey(self.hwnd, HOTKEY_EMERGENCY_STOP_ID);
                self.emergency_hotkey_registered = false;
            }
            if self.tray_added {
                let mut nid: NOTIFYICONDATAW = std::mem::zeroed();
                nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
                nid.hWnd = self.hwnd;
                nid.uID = 1;
                let _ = Shell_NotifyIconW(NIM_DELETE, &nid);
                self.tray_added = false;
            }
        }
    }
}

impl Drop for NativeShellGuard {
    fn drop(&mut self) {
        self.cleanup();
    }
}

#[allow(dead_code)]
fn _assert_bool_size() {
    let _: BOOL = 0;
}

unsafe fn set_hkcu_sz(subkey: &str, name: Option<&str>, value: &str) -> bool {
    let w_sub = to_wide(subkey);
    let mut hkey: HKEY = std::ptr::null_mut();
    let st = RegCreateKeyExW(
        HKEY_CURRENT_USER,
        w_sub.as_ptr(),
        0,
        std::ptr::null(),
        REG_OPTION_NON_VOLATILE,
        KEY_WRITE,
        std::ptr::null(),
        &mut hkey,
        std::ptr::null_mut(),
    );
    if st != 0 || hkey.is_null() {
        return false;
    }
    let w_name = name.map(to_wide);
    let name_ptr = w_name.as_ref().map(|v| v.as_ptr()).unwrap_or(std::ptr::null());
    let w_val = to_wide(value);
    let byte_len = (w_val.len() * std::mem::size_of::<u16>()) as u32;
    let res = RegSetValueExW(
        hkey,
        name_ptr,
        0,
        REG_SZ,
        w_val.as_ptr() as *const u8,
        byte_len,
    );
    RegCloseKey(hkey);
    res == 0
}

unsafe fn hkcu_value_exists(subkey: &str, name: Option<&str>) -> bool {
    let w_sub = to_wide(subkey);
    let mut hkey: HKEY = std::ptr::null_mut();
    if RegOpenKeyExW(HKEY_CURRENT_USER, w_sub.as_ptr(), 0, KEY_READ, &mut hkey) != 0 {
        return false;
    }
    let w_name = name.map(to_wide);
    let name_ptr = w_name.as_ref().map(|v| v.as_ptr()).unwrap_or(std::ptr::null());
    let mut reg_type: u32 = 0;
    let mut len: u32 = 0;
    let status = RegQueryValueExW(
        hkey,
        name_ptr,
        std::ptr::null_mut(),
        &mut reg_type,
        std::ptr::null_mut(),
        &mut len,
    );
    RegCloseKey(hkey);
    status == 0
}

/// Check if ccode is registered in HKCU\...\Run for silent startup.
pub fn is_autostart_enabled() -> bool {
    unsafe {
        hkcu_value_exists(
            "Software\\Microsoft\\Windows\\CurrentVersion\\Run",
            Some("ccode"),
        )
    }
}

/// Enable or disable silent start-with-Windows (`--minimized` to tray) in HKCU (no admin required).
pub fn set_autostart(enabled: bool) -> bool {
    let run_key = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    unsafe {
        if enabled {
            let Ok(exe) = std::env::current_exe() else {
                return false;
            };
            let cmd = format!("\"{}\" --minimized", exe.display());
            set_hkcu_sz(run_key, Some("ccode"), &cmd)
        } else {
            let w_sub = to_wide(run_key);
            let mut hkey: HKEY = std::ptr::null_mut();
            if RegOpenKeyExW(HKEY_CURRENT_USER, w_sub.as_ptr(), 0, KEY_WRITE, &mut hkey) != 0 {
                return true;
            }
            let w_name = to_wide("ccode");
            let _ = RegDeleteValueW(hkey, w_name.as_ptr());
            RegCloseKey(hkey);
            true
        }
    }
}

/// Check if the Explorer right-click "使用 ccode 打开" context menu is registered under HKCU.
pub fn is_context_menu_enabled() -> bool {
    unsafe { hkcu_value_exists("Software\\Classes\\Directory\\shell\\ccode", None) }
}

/// Register or remove "使用 ccode 打开" for folders & folder background under HKCU (no admin required).
pub fn set_context_menu(enabled: bool) -> bool {
    let dir_key = "Software\\Classes\\Directory\\shell\\ccode";
    let dir_cmd = "Software\\Classes\\Directory\\shell\\ccode\\command";
    let bg_key = "Software\\Classes\\Directory\\Background\\shell\\ccode";
    let bg_cmd = "Software\\Classes\\Directory\\Background\\shell\\ccode\\command";
    unsafe {
        if enabled {
            let Ok(exe) = std::env::current_exe() else {
                return false;
            };
            let exe_str = exe.display().to_string();
            let icon = format!("\"{exe_str}\",0");
            let ok1 = set_hkcu_sz(dir_key, None, "使用 ccode 打开")
                && set_hkcu_sz(dir_key, Some("Icon"), &icon)
                && set_hkcu_sz(dir_cmd, None, &format!("\"{exe_str}\" \"%1\""));
            let ok2 = set_hkcu_sz(bg_key, None, "在此处打开 ccode")
                && set_hkcu_sz(bg_key, Some("Icon"), &icon)
                && set_hkcu_sz(bg_cmd, None, &format!("\"{exe_str}\" \"%V\""));
            ok1 && ok2
        } else {
            let w_dir = to_wide(dir_key);
            let w_bg = to_wide(bg_key);
            let _ = RegDeleteTreeW(HKEY_CURRENT_USER, w_dir.as_ptr());
            let _ = RegDeleteTreeW(HKEY_CURRENT_USER, w_bg.as_ptr());
            true
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn max_button_rect_hit_boundaries() {
        let r = RECT {
            left: 1200,
            top: 0,
            right: 1255,
            bottom: 55,
        };
        assert!(rect_contains(&r, 1200, 0));
        assert!(rect_contains(&r, 1254, 54));
        assert!(!rect_contains(&r, 1199, 10));
        assert!(!rect_contains(&r, 1255, 10));
        assert!(!rect_contains(&r, 1220, 55));

        set_max_button_rect(Some((1200, 0, 1255, 55)));
        assert!(MAX_BTN_RECT.lock().unwrap().is_some());
        set_max_button_rect(Some((0, 0, 0, 0)));
        assert!(MAX_BTN_RECT.lock().unwrap().is_none());
        set_max_button_rect(None);
        assert!(MAX_BTN_RECT.lock().unwrap().is_none());
    }

    #[test]
    fn maps_all_eight_resize_directions() {
        assert_eq!(resize_direction_to_hit("n"), Some(HTTOP));
        assert_eq!(resize_direction_to_hit("s"), Some(HTBOTTOM));
        assert_eq!(resize_direction_to_hit("w"), Some(HTLEFT));
        assert_eq!(resize_direction_to_hit("e"), Some(HTRIGHT));
        assert_eq!(resize_direction_to_hit("nw"), Some(HTTOPLEFT));
        assert_eq!(resize_direction_to_hit("ne"), Some(HTTOPRIGHT));
        assert_eq!(resize_direction_to_hit("sw"), Some(HTBOTTOMLEFT));
        assert_eq!(resize_direction_to_hit("se"), Some(HTBOTTOMRIGHT));
        assert_eq!(resize_direction_to_hit("invalid"), None);
    }

    #[test]
    fn maps_taskbar_progress_states() {
        assert_eq!(taskbar_state_flag("none"), 0);
        assert_eq!(taskbar_state_flag("indeterminate"), 1);
        assert_eq!(taskbar_state_flag("normal"), 2);
        assert_eq!(taskbar_state_flag("error"), 4);
        assert_eq!(taskbar_state_flag("paused"), 8);
    }

    #[test]
    fn maximized_client_uses_destination_work_area_in_all_directions() {
        for (x, y, w, h, bar) in [
            (-2560, 0, 2560, 1440, 60),
            (1920, 0, 1920, 1080, 40),
            (0, -1200, 1920, 1200, 50),
            (0, 1080, 1920, 1080, 0),
            (0, 0, 1920, 1080, 40),
        ] {
            let screen = RECT {
                left: x,
                top: y,
                right: x + w,
                bottom: y + h,
            };
            let work = RECT {
                bottom: screen.bottom - bar,
                ..screen
            };
            let outer = RECT {
                left: x - 8,
                top: y - 8,
                right: x + w + 8,
                bottom: work.bottom + 8,
            };
            let client = maximized_client_rect(outer, work, screen).unwrap();
            assert_eq!((client.left, client.top), (x, y));
            assert_eq!((client.right, client.bottom), (x + w, y + h - bar.max(1)));
        }
    }

    #[test]
    fn maximized_client_handles_transient_bounds_during_dpi_change() {
        let screen = RECT {
            left: 1920,
            top: 0,
            right: 4480,
            bottom: 1440,
        };
        let work = RECT { top: 60, ..screen };
        let outer = RECT {
            left: 1908,
            top: -12,
            right: 3840,
            bottom: 1080,
        };
        let client = maximized_client_rect(outer, work, screen).unwrap();
        assert_eq!((client.left, client.top), (1920, 60));
        assert_eq!((client.right, client.bottom), (3840, 1080));
        let stale = RECT {
            left: 0,
            top: 0,
            right: 1920,
            bottom: 1080,
        };
        assert!(maximized_client_rect(screen, stale, stale).is_none());
    }

    #[test]
    fn vertical_snap_clamps_shift_win_up_overhang_without_breaking_normal_drags() {
        let screen = RECT {
            left: 0,
            top: 0,
            right: 1920,
            bottom: 1080,
        };
        let work = RECT {
            left: 0,
            top: 0,
            right: 1920,
            bottom: 1040,
        };
        // Shift+Win+Up stretches height from work.top to work.bottom (+ invisible 8px frame)
        let snapped = RECT {
            left: 240,
            top: -8,
            right: 1440,
            bottom: 1048,
        };
        let client = vertical_snap_client_rect(snapped, work, screen, 8).unwrap();
        assert_eq!((client.left, client.top, client.right, client.bottom), (240, 0, 1440, 1040));

        // Normal window (not spanning full vertical height) is left untouched
        let normal = RECT {
            left: 240,
            top: 100,
            right: 1440,
            bottom: 900,
        };
        assert!(vertical_snap_client_rect(normal, work, screen, 8).is_none());

        // Auto-hide taskbar reserves 1px at bottom monitor edge
        let full_work = screen;
        let auto_hide_snap = RECT {
            left: 200,
            top: 0,
            right: 1400,
            bottom: 1088,
        };
        let ah_client = vertical_snap_client_rect(auto_hide_snap, full_work, screen, 8).unwrap();
        assert_eq!(ah_client.bottom, 1079);
    }

    #[test]
    fn clamps_offscreen_window_back_into_work_area() {
        let work = RECT {
            left: 0,
            top: 0,
            right: 1920,
            bottom: 1040,
        };
        // Normal visible position stays unchanged
        assert_eq!(clamp_pos_to_rect(200, 120, 1360, 880, work), (200, 120));
        // Previously on an unplugged right monitor -> clamped safely inside primary work area
        assert_eq!(clamp_pos_to_rect(2500, 100, 1360, 880, work), (560, 100));
        // Previously on an unplugged left/top monitor or minimized sentinel (-32000)
        assert_eq!(clamp_pos_to_rect(-1600, -300, 1360, 880, work), (0, 0));
        // Window taller/wider than work area pins top-left cleanly
        assert_eq!(clamp_pos_to_rect(100, 100, 2200, 1200, work), (0, 0));
    }

    #[test]
    fn defines_non_conflicting_global_emergency_stop_hotkey_candidates() {
        let cands = emergency_stop_hotkey_candidates();
        assert_eq!(cands.len(), 2);
        // Primary Ctrl+Alt+Shift+Esc avoids Task Manager (Ctrl+Shift+Esc)
        assert_eq!(cands[0].0, MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT);
        assert_eq!(cands[0].1, VK_ESCAPE);
        assert_ne!(HOTKEY_EMERGENCY_STOP_ID, HOTKEY_SUMMON_ID);
    }
}

fn clamp_pos_to_rect(x: i32, y: i32, w: i32, h: i32, work: RECT) -> (i32, i32) {
    let max_x = (work.right - w).max(work.left);
    let max_y = (work.bottom - h).max(work.top);
    (x.clamp(work.left, max_x), y.clamp(work.top, max_y))
}

/// Clamp a saved physical outer window position into the nearest active monitor's
/// work area so unplugging a secondary monitor never leaves the app off-screen.
pub fn clamp_window_pos_to_monitor(x: i32, y: i32, w: i32, h: i32) -> (i32, i32) {
    let safe_w = w.max(760);
    let safe_h = h.max(520);
    unsafe {
        let probe = RECT {
            left: x,
            top: y,
            right: x.saturating_add(safe_w),
            bottom: y.saturating_add(safe_h),
        };
        let mon = MonitorFromRect(&probe, MONITOR_DEFAULTTONEAREST);
        if mon.is_null() {
            return (x.max(0), y.max(0));
        }
        let mut mi: MONITORINFO = std::mem::zeroed();
        mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
        if GetMonitorInfoW(mon, &mut mi) == 0 {
            return (x.max(0), y.max(0));
        }
        clamp_pos_to_rect(x, y, safe_w, safe_h, mi.rcWork)
    }
}

/// Show a native Windows tray toast/balloon notification when a long task completes
/// while the window is unfocused or hidden to tray. Clicking it wakes the window.
pub fn show_tray_notification(hwnd: isize, title: &str, body: &str) {
    if hwnd == 0 {
        return;
    }
    unsafe {
        let mut nid: NOTIFYICONDATAW = std::mem::zeroed();
        nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        nid.hWnd = hwnd as HWND;
        nid.uID = 1;
        nid.uFlags = NIF_INFO;
        // Completion audio is dispatched once per task, independently of this balloon.
        nid.dwInfoFlags = NIIF_INFO | NIIF_NOSOUND;

        let w_title = to_wide(title);
        let max_t = nid.szInfoTitle.len().saturating_sub(1);
        for (dst, &src) in nid.szInfoTitle.iter_mut().zip(w_title.iter().take(max_t)) {
            *dst = src;
        }
        let w_body = to_wide(body);
        let max_b = nid.szInfo.len().saturating_sub(1);
        for (dst, &src) in nid.szInfo.iter_mut().zip(w_body.iter().take(max_b)) {
            *dst = src;
        }
        let _ = Shell_NotifyIconW(NIM_MODIFY, &nid);
    }
}

fn taskbar_state_flag(state: &str) -> u32 {
    match state {
        "indeterminate" | "busy" | "working" => 0x1, // TBPF_INDETERMINATE
        "normal" => 0x2,                             // TBPF_NORMAL
        "error" => 0x4,                              // TBPF_ERROR
        "paused" => 0x8,                             // TBPF_PAUSED
        _ => 0x0,                                    // TBPF_NOPROGRESS
    }
}

#[repr(C)]
struct ComGuid {
    data1: u32,
    data2: u16,
    data3: u16,
    data4: [u8; 8],
}

/// Update native Windows 11 taskbar button progress (`ITaskbarList3`) using pure COM
/// vtable calls without external crate dependencies.
pub fn set_taskbar_progress(hwnd: isize, state: &str, value: Option<u64>, total: Option<u64>) {
    if hwnd == 0 {
        return;
    }
    #[link(name = "ole32")]
    extern "system" {
        fn CoCreateInstance(
            rclsid: *const ComGuid,
            punk_outer: *mut std::ffi::c_void,
            clsctx: u32,
            riid: *const ComGuid,
            ppv: *mut *mut std::ffi::c_void,
        ) -> i32;
    }

    const CLSID_TASKBAR_LIST: ComGuid = ComGuid {
        data1: 0x56FD_F344,
        data2: 0xFD6D,
        data3: 0x11D0,
        data4: [0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90],
    };
    const IID_ITASKBAR_LIST3: ComGuid = ComGuid {
        data1: 0xEA1A_FB91,
        data2: 0x9E28,
        data3: 0x4B86,
        data4: [0x90, 0xE9, 0x9E, 0x9F, 0x8A, 0x5E, 0xEF, 0xAF],
    };
    const CLSCTX_INPROC_SERVER: u32 = 0x1;

    let flag = taskbar_state_flag(state);
    unsafe {
        let mut obj: *mut std::ffi::c_void = std::ptr::null_mut();
        let hr = CoCreateInstance(
            &CLSID_TASKBAR_LIST,
            std::ptr::null_mut(),
            CLSCTX_INPROC_SERVER,
            &IID_ITASKBAR_LIST3,
            &mut obj,
        );
        if hr < 0 || obj.is_null() {
            return;
        }
        let vtbl = *(obj as *const *const usize);
        let release: unsafe extern "system" fn(*mut std::ffi::c_void) -> u32 =
            std::mem::transmute(*vtbl.add(2));
        let hr_init: unsafe extern "system" fn(*mut std::ffi::c_void) -> i32 =
            std::mem::transmute(*vtbl.add(3));
        let set_val: unsafe extern "system" fn(*mut std::ffi::c_void, HWND, u64, u64) -> i32 =
            std::mem::transmute(*vtbl.add(9));
        let set_state: unsafe extern "system" fn(*mut std::ffi::c_void, HWND, u32) -> i32 =
            std::mem::transmute(*vtbl.add(10));

        if hr_init(obj) >= 0 {
            let _ = set_state(obj, hwnd as HWND, flag);
            if let (Some(v), Some(t)) = (value, total) {
                if t > 0 {
                    let _ = set_val(obj, hwnd as HWND, v.min(t), t);
                }
            }
        }
        let _ = release(obj);
    }
}

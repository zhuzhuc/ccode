//! Thin Win32 helpers: Job Object for orphan-free child processes, single-instance
//! mutex, dark/light title bar sync, host/user metadata, Explorer reveal, clipboard,
//! and native alerts.

use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::path::Path;
use std::process::Command;
use std::thread;
use std::time::Duration;

use windows_sys::Win32::Foundation::{
    CloseHandle, GetLastError, GlobalFree, BOOL, ERROR_ALREADY_EXISTS, HANDLE, HWND, LPARAM,
    SYSTEMTIME,
};
use windows_sys::Win32::Graphics::Dwm::{DwmSetWindowAttribute, DWMWA_USE_IMMERSIVE_DARK_MODE};
use windows_sys::Win32::System::DataExchange::{
    CloseClipboard, EmptyClipboard, OpenClipboard, SetClipboardData,
};
use windows_sys::Win32::System::JobObjects::{
    AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
    SetInformationJobObject, TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::System::Memory::{
    GlobalAlloc, GlobalLock, GlobalUnlock, GMEM_MOVEABLE,
};
use windows_sys::Win32::System::SystemInformation::GetLocalTime;
use windows_sys::Win32::System::Threading::{
    CreateMutexW, GetExitCodeProcess, OpenProcess, QueryFullProcessImageNameW,
    PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows_sys::Win32::UI::Shell::ShellExecuteW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetWindowTextLengthW, GetWindowTextW, GetWindowThreadProcessId, IsIconic,
    IsWindowVisible, LoadImageW, MessageBoxW, PostMessageW, SendMessageW, SetForegroundWindow,
    SetWindowPos, ShowWindow, ICON_BIG, ICON_SMALL, IMAGE_ICON, LR_DEFAULTSIZE, LR_SHARED,
    MB_ICONERROR, MB_ICONINFORMATION, MB_OK, SWP_FRAMECHANGED, SWP_NOMOVE, SWP_NOSIZE,
    SWP_NOZORDER, SW_RESTORE, SW_SHOW, SW_SHOWNORMAL, WM_APP, WM_SETICON,
};

pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const CF_UNICODETEXT: u32 = 13;
const STILL_ACTIVE: u32 = 259;

fn to_wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(Some(0)).collect()
}

/// Ensures only one interactive `ccode.exe` owns the shared WebView2 profile
/// and local backend port at a time.
pub struct SingleInstanceGuard {
    handle: HANDLE,
}

impl SingleInstanceGuard {
    /// Returns `Some(guard)` if this process is the primary instance, or `None`
    /// if another instance already holds the mutex (in which case that window
    /// is restored and focused).
    pub fn acquire(name: &str) -> Option<Self> {
        let wide = to_wide(name);
        unsafe {
            let handle = CreateMutexW(std::ptr::null(), 0, wide.as_ptr());
            if handle.is_null() {
                // Fail open if mutex creation itself fails.
                return Some(Self { handle });
            }
            if GetLastError() == ERROR_ALREADY_EXISTS {
                CloseHandle(handle);
                if !focus_existing_ccode_window() {
                    // Brief retry in case the primary instance is mid-startup.
                    thread::sleep(Duration::from_millis(250));
                    let _ = focus_existing_ccode_window();
                }
                return None;
            }
            Some(Self { handle })
        }
    }
}

impl Drop for SingleInstanceGuard {
    fn drop(&mut self) {
        if !self.handle.is_null() {
            unsafe {
                CloseHandle(self.handle);
            }
            self.handle = std::ptr::null_mut();
        }
    }
}

pub const WM_APP_WAKE: u32 = WM_APP + 102;

unsafe extern "system" fn enum_find_ccode_window(hwnd: HWND, lparam: LPARAM) -> BOOL {
    // Do NOT filter out hidden windows: when `close_to_tray` hides the main window,
    // double-clicking the desktop icon must still locate and wake it.
    let len = GetWindowTextLengthW(hwnd);
    if len <= 0 || len > 512 {
        return 1;
    }
    let mut buf = vec![0u16; (len + 1) as usize];
    let copied = GetWindowTextW(hwnd, buf.as_mut_ptr(), buf.len() as i32);
    if copied <= 0 {
        return 1;
    }
    let title = String::from_utf16_lossy(&buf[..copied as usize]);
    if title == "ccode" || title.ends_with("— ccode") || title.ends_with("- ccode") {
        let mut pid: u32 = 0;
        GetWindowThreadProcessId(hwnd, &mut pid);
        if pid != std::process::id() {
            if let Some(name) = process_image_name(pid) {
                if name.eq_ignore_ascii_case("ccode.exe") {
                    *(lparam as *mut HWND) = hwnd;
                    return 0;
                }
            }
        }
    }
    1
}

pub fn focus_existing_ccode_window() -> bool {
    unsafe {
        let mut found: HWND = std::ptr::null_mut();
        EnumWindows(
            Some(enum_find_ccode_window),
            &mut found as *mut HWND as LPARAM,
        );
        if !found.is_null() {
            if IsWindowVisible(found) == 0 {
                ShowWindow(found, SW_SHOW);
            }
            if IsIconic(found) != 0 {
                ShowWindow(found, SW_RESTORE);
            }
            let _ = PostMessageW(found, WM_APP_WAKE, 0, 0);
            SetForegroundWindow(found);
            return true;
        }
        false
    }
}

/// Returns the executable basename (e.g. `python.exe`) for a running PID, if accessible.
pub fn process_image_name(pid: u32) -> Option<String> {
    if pid <= 4 {
        return None;
    }
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if handle.is_null() {
            return None;
        }
        let mut buf = [0u16; 512];
        let mut size = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(handle, 0, buf.as_mut_ptr(), &mut size);
        CloseHandle(handle);
        if ok == 0 || size == 0 {
            return None;
        }
        let full = String::from_utf16_lossy(&buf[..size as usize]);
        Path::new(&full)
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
    }
}

/// Format current local wall-clock time as `HH:MM:SS`.
pub fn local_hms() -> String {
    unsafe {
        let mut st: SYSTEMTIME = std::mem::zeroed();
        GetLocalTime(&mut st);
        format!("{:02}:{:02}:{:02}", st.wHour, st.wMinute, st.wSecond)
    }
}

/// Keeps a Win32 Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` so every
/// spawned backend process terminates automatically if `ccode.exe` exits or crashes.
pub struct ChildJobObject {
    handle: HANDLE,
}

unsafe impl Send for ChildJobObject {}
unsafe impl Sync for ChildJobObject {}

impl ChildJobObject {
    pub fn new() -> Option<Self> {
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() {
                return None;
            }
            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let ok = SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &info as *const _ as *const _,
                std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if ok == 0 {
                CloseHandle(handle);
                return None;
            }
            Some(Self { handle })
        }
    }

    pub fn assign(&self, process_handle: HANDLE) {
        if !self.handle.is_null() && !process_handle.is_null() {
            unsafe {
                let _ = AssignProcessToJobObject(self.handle, process_handle);
            }
        }
    }

    pub fn terminate_all(&self) {
        if !self.handle.is_null() {
            unsafe {
                let _ = TerminateJobObject(self.handle, 0);
            }
        }
    }
}

impl Drop for ChildJobObject {
    fn drop(&mut self) {
        if !self.handle.is_null() {
            unsafe {
                CloseHandle(self.handle);
            }
            self.handle = std::ptr::null_mut();
        }
    }
}

/// Enable or disable immersive dark mode, Windows 11 rounded corners, and
/// theme-matched titlebar caption/text colors on the native Win32 frame.
pub fn set_window_dark_mode(hwnd: isize, dark: bool) {
    let value: BOOL = if dark { 1 } else { 0 };
    // COLORREF is 0x00BBGGRR — matched pixel-for-pixel to `--h-sidebar` in win-ui.css
    // Dark: #0E1015 (R=0E, G=10, B=15 -> 0x0015100E); Light: #F5F7FB (R=F5, G=F7, B=FB -> 0x00FBF7F5)
    let caption_color: u32 = if dark { 0x0015_100E } else { 0x00FB_F7F5 };
    let text_color: u32 = if dark { 0x00F5_F0ED } else { 0x0024_1F1B };
    let border_color: u32 = if dark { 0x002A_221D } else { 0x00E6_DFE0 };
    let corner_round: u32 = 2; // DWMWCP_ROUND

    unsafe {
        // Dark mode attribute (Windows 11 / Windows 10 20H1+: 20; 1903: 19)
        let _ = DwmSetWindowAttribute(
            hwnd as HWND,
            DWMWA_USE_IMMERSIVE_DARK_MODE as u32,
            &value as *const _ as *const _,
            std::mem::size_of::<BOOL>() as u32,
        );
        let _ = DwmSetWindowAttribute(
            hwnd as HWND,
            19,
            &value as *const _ as *const _,
            std::mem::size_of::<BOOL>() as u32,
        );
        // Windows 11 DWMWA_WINDOW_CORNER_PREFERENCE (33)
        let _ = DwmSetWindowAttribute(
            hwnd as HWND,
            33,
            &corner_round as *const _ as *const _,
            std::mem::size_of::<u32>() as u32,
        );
        // Windows 11 DWMWA_BORDER_COLOR (34)
        let _ = DwmSetWindowAttribute(
            hwnd as HWND,
            34,
            &border_color as *const _ as *const _,
            std::mem::size_of::<u32>() as u32,
        );
        // Windows 11 DWMWA_CAPTION_COLOR (35)
        let _ = DwmSetWindowAttribute(
            hwnd as HWND,
            35,
            &caption_color as *const _ as *const _,
            std::mem::size_of::<u32>() as u32,
        );
        // Windows 11 DWMWA_TEXT_COLOR (36)
        let _ = DwmSetWindowAttribute(
            hwnd as HWND,
            36,
            &text_color as *const _ as *const _,
            std::mem::size_of::<u32>() as u32,
        );
        // Trigger non-client frame repaint immediately so caption colors update without resizing.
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

/// Check whether a process with the given PID is still active.
pub fn pid_is_alive(pid: u32) -> bool {
    if pid <= 4 {
        return false;
    }
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if handle.is_null() {
            return false;
        }
        let mut code: u32 = 0;
        let ok = GetExitCodeProcess(handle, &mut code);
        CloseHandle(handle);
        ok != 0 && code == STILL_ACTIVE
    }
}

/// Open an external URL or file with the default Windows handler.
pub fn open_external(target: &str) {
    let verb = to_wide("open");
    let file = to_wide(target);
    unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            verb.as_ptr(),
            file.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            SW_SHOWNORMAL,
        );
    }
}

/// Reveal a directory or file in Windows Explorer.
pub fn reveal_in_explorer(path: &Path) {
    use std::os::windows::process::CommandExt;
    if path.is_file() {
        let mut arg = std::ffi::OsString::from("/select,");
        arg.push(path.as_os_str());
        let _ = Command::new("explorer.exe")
            .arg(arg)
            .creation_flags(CREATE_NO_WINDOW)
            .spawn();
    } else {
        let _ = Command::new("explorer.exe")
            .arg(path)
            .creation_flags(CREATE_NO_WINDOW)
            .spawn();
    }
}

/// Copy UTF-8 text to the Windows clipboard with brief retry on transient lock.
pub fn copy_to_clipboard(text: &str) -> bool {
    let wide = to_wide(text);
    let byte_len = wide.len() * std::mem::size_of::<u16>();
    unsafe {
        let mut opened = false;
        for _ in 0..6 {
            if OpenClipboard(std::ptr::null_mut()) != 0 {
                opened = true;
                break;
            }
            thread::sleep(Duration::from_millis(25));
        }
        if !opened {
            return false;
        }
        let _ = EmptyClipboard();
        let hmem = GlobalAlloc(GMEM_MOVEABLE, byte_len);
        if hmem.is_null() {
            CloseClipboard();
            return false;
        }
        let dst = GlobalLock(hmem) as *mut u16;
        if dst.is_null() {
            GlobalFree(hmem);
            CloseClipboard();
            return false;
        }
        std::ptr::copy_nonoverlapping(wide.as_ptr(), dst, wide.len());
        GlobalUnlock(hmem);
        let ok = !SetClipboardData(CF_UNICODETEXT, hmem).is_null();
        if !ok {
            GlobalFree(hmem);
        }
        CloseClipboard();
        ok
    }
}

/// Show a native informational MessageBox owned by `hwnd`.
pub fn show_info_box(hwnd: isize, title: &str, message: &str) {
    let w_title = to_wide(title);
    let w_msg = to_wide(message);
    unsafe {
        MessageBoxW(
            hwnd as HWND,
            w_msg.as_ptr(),
            w_title.as_ptr(),
            MB_OK | MB_ICONINFORMATION,
        );
    }
}

/// Show a native error MessageBox (works even before a window exists by passing 0).
pub fn show_error_box(hwnd: isize, title: &str, message: &str) {
    let w_title = to_wide(title);
    let w_msg = to_wide(message);
    unsafe {
        MessageBoxW(
            hwnd as HWND,
            w_msg.as_ptr(),
            w_title.as_ptr(),
            MB_OK | MB_ICONERROR,
        );
    }
}

/// Collect Windows user & host details to inject into `window.__cfUser`.
#[derive(Clone, Debug)]
pub struct HostInfo {
    pub full_name: String,
    pub username: String,
    pub host_name: String,
    pub initials: String,
}

impl HostInfo {
    pub fn collect() -> Self {
        let username = std::env::var("USERNAME").unwrap_or_else(|_| "user".to_string());
        let full_name = if username.trim().is_empty() {
            "本地用户".to_string()
        } else {
            username.clone()
        };
        let host_name = std::env::var("COMPUTERNAME").unwrap_or_else(|_| "Windows".to_string());
        let initials = compute_initials(&full_name, &username);
        Self {
            full_name,
            username,
            host_name,
            initials,
        }
    }
}

fn compute_initials(full_name: &str, username: &str) -> String {
    let source = if full_name != "本地用户" {
        full_name
    } else {
        username
    };
    let parts: Vec<&str> = source.split_whitespace().collect();
    if parts.len() >= 2 {
        let a = parts[0].chars().next().unwrap_or('C');
        let b = parts[1].chars().next().unwrap_or('C');
        format!("{a}{b}").to_uppercase()
    } else {
        source.chars().take(2).collect::<String>().to_uppercase()
    }
}

/// Apply the executable's embedded resource icon (ID 1 from `ccode.rc`) to
/// both the window title bar (ICON_SMALL) and taskbar / Alt+Tab (ICON_BIG).
pub fn apply_embedded_window_icon(hwnd: isize) {
    unsafe {
        let hinst = GetModuleHandleW(std::ptr::null());
        if hinst.is_null() {
            return;
        }
        let icon_id = 1usize as *const u16;
        let big = LoadImageW(hinst, icon_id, IMAGE_ICON, 0, 0, LR_DEFAULTSIZE | LR_SHARED);
        if !big.is_null() {
            SendMessageW(hwnd as HWND, WM_SETICON, ICON_BIG as usize, big as isize);
        }
        let small = LoadImageW(hinst, icon_id, IMAGE_ICON, 16, 16, LR_SHARED);
        if !small.is_null() {
            SendMessageW(hwnd as HWND, WM_SETICON, ICON_SMALL as usize, small as isize);
        }
    }
}

// Tao needs WS_VISIBLE for resize events. Keep its zero-size message target
// off the desktop without hiding it or changing its message handling.
pub fn park_event_target() {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        EnumThreadWindows, GetClassNameW, SWP_NOACTIVATE,
    };
    unsafe extern "system" fn visit(hwnd: HWND, _: isize) -> i32 {
        let mut class = [0u16; 64];
        let len = GetClassNameW(hwnd, class.as_mut_ptr(), class.len() as i32);
        if class[..len as usize].iter().copied().eq("Tao Thread Event Target".encode_utf16()) {
            SetWindowPos(hwnd, std::ptr::null_mut(), -32000, -32000, 0, 0,
                SWP_NOACTIVATE | SWP_NOZORDER);
            return 0;
        }
        1
    }
    unsafe {
        EnumThreadWindows(windows_sys::Win32::System::Threading::GetCurrentThreadId(), Some(visit), 0);
    }
}

//! Self-contained WebView2 loader shim for the MinGW/GNU toolchain.
//!
//! `webview2-com-sys` links `WebView2Loader.dll` through a normal import on
//! non-MSVC targets, so Windows refuses to even start `ccode.exe` when the DLL
//! is missing next to the executable ("由于找不到 WebView2Loader.dll…").
//!
//! This module defines the five loader entry points (and their `__imp_`
//! pointers) inside the executable itself. Because the linker resolves them
//! here, it never pulls the import-library members and the PE import table no
//! longer references `WebView2Loader.dll`. On first use the real loader is
//! resolved lazily:
//!   1. `WebView2Loader.dll` next to `ccode.exe` (keeps installs patchable);
//!   2. otherwise the copy embedded in this binary, extracted once to
//!      `%LOCALAPPDATA%\ccode\runtime\<sha>\WebView2Loader.dll`.
#![cfg(all(windows, target_env = "gnu", target_arch = "x86_64"))]
#![allow(non_upper_case_globals, non_snake_case)]

use std::ffi::c_void;
use std::os::windows::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use sha2::{Digest, Sha256};
use windows_sys::Win32::Foundation::HMODULE;
use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};

static EMBEDDED_LOADER: &[u8] = include_bytes!("../Resources/WebView2Loader.x64.dll");

/// HRESULT_FROM_WIN32(ERROR_MOD_NOT_FOUND)
const E_MOD_NOT_FOUND: i32 = 0x8007_007Eu32 as i32;
/// HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND)
const E_PROC_NOT_FOUND: i32 = 0x8007_007Fu32 as i32;

type Pcwstr = *const u16;
type Pwstr = *mut u16;

struct Loader(HMODULE);
unsafe impl Send for Loader {}
unsafe impl Sync for Loader {}

static LOADER: OnceLock<Option<Loader>> = OnceLock::new();

fn wide(path: &Path) -> Vec<u16> {
    path.as_os_str().encode_wide().chain(std::iter::once(0)).collect()
}

fn try_load(path: &Path) -> Option<HMODULE> {
    if !path.is_file() {
        return None;
    }
    let w = wide(path);
    let module = unsafe { LoadLibraryW(w.as_ptr()) };
    if module.is_null() {
        None
    } else {
        Some(module)
    }
}

fn extracted_loader_path() -> Option<PathBuf> {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("TEMP").map(PathBuf::from))?;
    let digest = Sha256::digest(EMBEDDED_LOADER);
    let tag: String = digest.iter().take(6).map(|b| format!("{b:02x}")).collect();
    let dir = base.join("ccode").join("runtime").join(tag);
    let path = dir.join("WebView2Loader.dll");
    let up_to_date = std::fs::metadata(&path)
        .map(|m| m.len() == EMBEDDED_LOADER.len() as u64)
        .unwrap_or(false);
    if !up_to_date {
        std::fs::create_dir_all(&dir).ok()?;
        // Write to a unique temp name then rename so concurrent launches
        // never observe a half-written DLL.
        let tmp = dir.join(format!("WebView2Loader.{}.tmp", std::process::id()));
        std::fs::write(&tmp, EMBEDDED_LOADER).ok()?;
        if std::fs::rename(&tmp, &path).is_err() {
            let _ = std::fs::remove_file(&tmp);
            if !path.is_file() {
                return None;
            }
        }
    }
    Some(path)
}

fn loader() -> Option<HMODULE> {
    LOADER
        .get_or_init(|| {
            let beside_exe = std::env::current_exe()
                .ok()
                .and_then(|exe| exe.parent().map(|dir| dir.join("WebView2Loader.dll")));
            if let Some(module) = beside_exe.as_deref().and_then(try_load) {
                return Some(Loader(module));
            }
            extracted_loader_path()
                .as_deref()
                .and_then(try_load)
                .map(Loader)
        })
        .as_ref()
        .map(|l| l.0)
}

/// Where the active loader came from — surfaced in diagnostics/self-checks.
#[allow(dead_code)]
pub fn loader_available() -> bool {
    loader().is_some()
}

unsafe fn resolve(name: &'static [u8]) -> Option<*const c_void> {
    let module = loader()?;
    GetProcAddress(module, name.as_ptr()).map(|f| f as *const c_void)
}

macro_rules! forward {
    ($imp:ident, $name:ident, $sym:literal, ($($arg:ident : $ty:ty),*)) => {
        #[no_mangle]
        pub unsafe extern "system" fn $name($($arg: $ty),*) -> i32 {
            type F = unsafe extern "system" fn($($ty),*) -> i32;
            static CACHE: OnceLock<usize> = OnceLock::new();
            let addr = *CACHE.get_or_init(|| {
                resolve(concat!($sym, "\0").as_bytes()).map(|p| p as usize).unwrap_or(0)
            });
            if addr == 0 {
                return if loader().is_some() { E_PROC_NOT_FOUND } else { E_MOD_NOT_FOUND };
            }
            let f: F = std::mem::transmute::<usize, F>(addr);
            f($($arg),*)
        }

        #[no_mangle]
        pub static $imp: unsafe extern "system" fn($($ty),*) -> i32 = $name;
    };
}

forward!(
    __imp_CompareBrowserVersions,
    CompareBrowserVersions,
    "CompareBrowserVersions",
    (version1: Pcwstr, version2: Pcwstr, result: *mut i32)
);
forward!(
    __imp_CreateCoreWebView2Environment,
    CreateCoreWebView2Environment,
    "CreateCoreWebView2Environment",
    (handler: *mut c_void)
);
forward!(
    __imp_CreateCoreWebView2EnvironmentWithOptions,
    CreateCoreWebView2EnvironmentWithOptions,
    "CreateCoreWebView2EnvironmentWithOptions",
    (browser_folder: Pcwstr, user_data_folder: Pcwstr, options: *mut c_void, handler: *mut c_void)
);
forward!(
    __imp_GetAvailableCoreWebView2BrowserVersionString,
    GetAvailableCoreWebView2BrowserVersionString,
    "GetAvailableCoreWebView2BrowserVersionString",
    (browser_folder: Pcwstr, version_info: *mut Pwstr)
);
forward!(
    __imp_GetAvailableCoreWebView2BrowserVersionStringWithOptions,
    GetAvailableCoreWebView2BrowserVersionStringWithOptions,
    "GetAvailableCoreWebView2BrowserVersionStringWithOptions",
    (browser_folder: Pcwstr, options: *mut c_void, version_info: *mut Pwstr)
);

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn embedded_loader_is_a_pe_dll() {
        assert!(EMBEDDED_LOADER.len() > 64 * 1024);
        assert_eq!(&EMBEDDED_LOADER[..2], b"MZ");
    }

    #[test]
    fn shim_resolves_real_loader_and_compares_versions() {
        let a: Vec<u16> = "2.0.0\0".encode_utf16().collect();
        let b: Vec<u16> = "1.0.1\0".encode_utf16().collect();
        let mut result = 0i32;
        let hr = unsafe { CompareBrowserVersions(a.as_ptr(), b.as_ptr(), &mut result) };
        assert_eq!(hr, 0);
        assert_eq!(result, 1);
        assert!(loader_available());
    }
}

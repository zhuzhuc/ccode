//! Native always-on-top Codex-style floating Computer Use PiP mini-window and
//! click-through screen cursor pulse ring for Windows (mirrors macOS `DesktopControlView.swift`).

use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Once};
use std::thread;
use std::time::Duration;

use base64::{engine::general_purpose::STANDARD, Engine};
use serde::Serialize;
use serde_json::Value;
use tao::dpi::{LogicalSize, PhysicalPosition, PhysicalSize};
use tao::event_loop::{EventLoopProxy, EventLoopWindowTarget};
use tao::platform::windows::{WindowBuilderExtWindows, WindowExtWindows};
use tao::window::{Window, WindowBuilder, WindowId};
use windows_sys::Win32::Foundation::{BOOL, HWND, LPARAM, LRESULT, POINT, RECT, SIZE, WPARAM};
use windows_sys::Win32::Graphics::Dwm::{
    DwmExtendFrameIntoClientArea, DwmSetWindowAttribute, DWMWA_USE_IMMERSIVE_DARK_MODE,
};
use windows_sys::Win32::Graphics::Gdi::{
    CreateCompatibleDC, CreateDIBSection, CreateSolidBrush, DeleteDC, DeleteObject, FillRect,
    GetDC, GetMonitorInfoW, MonitorFromWindow, ReleaseDC, SelectObject, AC_SRC_ALPHA, AC_SRC_OVER,
    BITMAPINFO, BITMAPINFOHEADER, BI_RGB, BLENDFUNCTION, DIB_RGB_COLORS, HDC, MONITORINFO,
    MONITOR_DEFAULTTONEAREST, MONITOR_DEFAULTTOPRIMARY,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::Controls::MARGINS;
use windows_sys::Win32::UI::Shell::{DefSubclassProc, SetWindowSubclass};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, GetClientRect, GetWindowLongPtrW, PeekMessageW,
    RegisterClassExW, SetWindowLongPtrW, SetWindowPos, ShowWindow, UpdateLayeredWindow,
    GWL_EXSTYLE, HWND_TOPMOST, MA_NOACTIVATE, MSG, PM_REMOVE, SWP_FRAMECHANGED, SWP_NOACTIVATE,
    SWP_NOMOVE, SWP_NOSIZE, SWP_SHOWWINDOW, SW_HIDE, SW_SHOWNOACTIVATE, ULW_ALPHA,
    WM_ERASEBKGND, WM_MOUSEACTIVATE, WNDCLASSEXW, WS_EX_APPWINDOW, WS_EX_LAYERED,
    WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP,
};
use wry::{Rect as WryRect, WebContext, WebView, WebViewBuilder, WebViewBuilderExtWindows};

use crate::server::{fetch_local_bytes, post_local_json};
use crate::shell_ext::{begin_window_drag, force_redraw_window, get_client_physical_size};

pub const HUD_LOGICAL_WIDTH: f64 = 312.0;
pub const HUD_LOGICAL_HEIGHT: f64 = 196.0;
const HUD_MARGIN_RIGHT_LOGICAL: f64 = 20.0;
const HUD_MARGIN_BOTTOM_LOGICAL: f64 = 24.0;
const HUD_SUBCLASS_ID: usize = 0xCC11;
const RING_SIZE: i32 = 58;

static RING_CLASS_INIT: Once = Once::new();
static RING_GENERATION: AtomicU64 = AtomicU64::new(0);

#[derive(Clone, Debug)]
pub enum HudEvent {
    Ready,
    PreviewLoaded { generation: u64, data_url: String },
    ActionRequested { action: String, conversation_id: String },
    ActionFinished { stopped: bool },
    DragRequested,
    ResetPositionRequested,
}

#[derive(Clone, Debug, Default, Serialize)]
pub struct HudRenderState {
    pub visible: bool,
    pub active: bool,
    pub state: String,
    pub is_paused: bool,
    pub emergency_stopped: bool,
    pub conversation_id: String,
    pub app: String,
    pub cursor_rel_x: Option<f64>,
    pub cursor_rel_y: Option<f64>,
    pub cursor_ripple_tick: u64,
}

#[derive(Clone, Debug, Default)]
pub struct ParsedHudDelta {
    pub preview_key: Option<String>,
    pub preview_url: Option<String>,
    pub preview_ts: i64,
    pub clear_preview: bool,
    pub flash_ring_at: Option<(i32, i32)>,
}

/// Applies an incoming `computerHud` JSON payload from the main workspace WebView
/// into `HudRenderState` and reports side-effects (preview fetch, screen ring pulse).
pub fn apply_hud_payload(
    state: &mut HudRenderState,
    last_cursor_seq: &mut i64,
    last_preview_key: &mut String,
    payload: &Value,
) -> ParsedHudDelta {
    let mut delta = ParsedHudDelta::default();

    let visible = payload
        .get("visible")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);
    let active = payload
        .get("active")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);
    let st_key = payload
        .get("state")
        .and_then(|v| v.as_str())
        .unwrap_or("idle")
        .to_string();
    let emergency_stopped = payload
        .get("emergencyStopped")
        .and_then(|v| v.as_bool())
        .unwrap_or(false);

    state.visible = visible;
    state.active = active;
    state.is_paused = st_key.starts_with("paused") || st_key == "awaiting_user_auth";
    state.state = st_key;
    state.emergency_stopped = emergency_stopped;
    if let Some(app) = payload.get("app").and_then(|v| v.as_str()) {
        if !app.trim().is_empty() {
            state.app = app.trim().to_string();
        }
    }
    if let Some(cid) = payload.get("conversationId").and_then(|v| v.as_str()) {
        if !cid.trim().is_empty() {
            state.conversation_id = cid.trim().to_string();
        }
    }
    if state.conversation_id.is_empty() {
        state.conversation_id = "default".to_string();
    }

    if let Some(cur) = payload.get("cursor").and_then(|v| v.as_object()) {
        let rel_x = cur.get("rel_x").and_then(|v| v.as_f64());
        let rel_y = cur.get("rel_y").and_then(|v| v.as_f64());
        if let (Some(rx), Some(ry)) = (rel_x, rel_y) {
            state.cursor_rel_x = Some(rx.clamp(0.02, 0.98));
            state.cursor_rel_y = Some(ry.clamp(0.02, 0.98));
            let act = cur.get("action").and_then(|v| v.as_str()).unwrap_or("move");
            let seq = cur.get("seq").and_then(|v| v.as_i64()).unwrap_or(0);
            if seq > 0 && seq != *last_cursor_seq {
                *last_cursor_seq = seq;
                if act != "preview" {
                    state.cursor_ripple_tick = state.cursor_ripple_tick.wrapping_add(1);
                    if let (Some(sx), Some(sy)) = (
                        cur.get("x").and_then(|v| v.as_f64()),
                        cur.get("y").and_then(|v| v.as_f64()),
                    ) {
                        delta.flash_ring_at = Some((sx.round() as i32, sy.round() as i32));
                    }
                }
            }
        }
    } else if !state.active && state.state == "idle" {
        state.cursor_rel_x = None;
        state.cursor_rel_y = None;
    }

    let preview_url = payload
        .get("previewUrl")
        .and_then(|v| v.as_str())
        .unwrap_or("")
        .trim();
    let preview_ts = payload
        .get("previewTs")
        .and_then(|v| v.as_f64())
        .map(|v| v as i64)
        .unwrap_or(0);
    if !preview_url.is_empty() {
        let key = format!("{preview_url}#{preview_ts}");
        if key != *last_preview_key {
            *last_preview_key = key.clone();
            delta.preview_key = Some(key);
            delta.preview_url = Some(preview_url.to_string());
            delta.preview_ts = preview_ts;
        }
    } else if !state.active && state.state == "idle" {
        if !last_preview_key.is_empty() {
            last_preview_key.clear();
        }
        delta.clear_preview = true;
    }

    delta
}

/// Maps HUD pill button action names to backend `/api/computer/*` endpoints.
pub fn computer_action_endpoint(action: &str) -> Option<&'static str> {
    match action {
        "pause" => Some("/api/computer/pause"),
        "resume" => Some("/api/computer/resume"),
        "takeover" => Some("/api/computer/takeover"),
        "stop" => Some("/api/computer/stop"),
        "resetEmergency" => Some("/api/computer/emergency-stop/reset"),
        _ => None,
    }
}

/// Computes the default bottom-right anchor position for the floating HUD inside `work`.
pub fn compute_hud_pos_in_work_area(
    work: RECT,
    phys_w: i32,
    phys_h: i32,
    margin_r: i32,
    margin_b: i32,
) -> (i32, i32) {
    let max_x = (work.right - phys_w).max(work.left);
    let max_y = (work.bottom - phys_h).max(work.top);
    let x = (work.right - phys_w - margin_r).clamp(work.left, max_x);
    let y = (work.bottom - phys_h - margin_b).clamp(work.top, max_y);
    (x, y)
}

fn to_wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(Some(0)).collect()
}

unsafe extern "system" fn hud_subclass_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
    _uid: usize,
    _dw_ref_data: usize,
) -> LRESULT {
    match msg {
        WM_MOUSEACTIVATE => {
            // Never steal foreground focus from the target desktop app being automated,
            // while still delivering clicks, hover, and native caption drags to the HUD.
            return MA_NOACTIVATE as LRESULT;
        }
        WM_ERASEBKGND => {
            let hdc = wparam as HDC;
            if !hdc.is_null() {
                let mut rc = RECT {
                    left: 0,
                    top: 0,
                    right: 0,
                    bottom: 0,
                };
                if GetClientRect(hwnd, &mut rc) != 0 {
                    // #0B1020 -> COLORREF 0x0020100B
                    let brush = CreateSolidBrush(0x0020_100B);
                    if !brush.is_null() {
                        let _ = FillRect(hdc, &rc, brush);
                        let _ = DeleteObject(brush as _);
                    }
                }
            }
            return 1;
        }
        _ => {}
    }
    DefSubclassProc(hwnd, msg, wparam, lparam)
}

fn configure_hud_win32(hwnd: isize) {
    if hwnd == 0 {
        return;
    }
    unsafe {
        let h = hwnd as HWND;
        let ex = GetWindowLongPtrW(h, GWL_EXSTYLE) as u32;
        let next_ex =
            (ex | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE) & !WS_EX_APPWINDOW;
        let _ = SetWindowLongPtrW(h, GWL_EXSTYLE, next_ex as isize);

        // Dark frame, Windows 11 rounded corners, subtle border, and 1px DWM drop shadow.
        let dark_val: BOOL = 1;
        let _ = DwmSetWindowAttribute(
            h,
            DWMWA_USE_IMMERSIVE_DARK_MODE as u32,
            &dark_val as *const _ as *const _,
            std::mem::size_of::<BOOL>() as u32,
        );
        let corner_round: u32 = 2; // DWMWCP_ROUND
        let _ = DwmSetWindowAttribute(
            h,
            33,
            &corner_round as *const _ as *const _,
            std::mem::size_of::<u32>() as u32,
        );
        // Subtle border matching rgba(255,255,255,0.14) over #0b1020 -> #2A3244 (BGR: 0x0044322A)
        let border_color: u32 = 0x0044_322A;
        let _ = DwmSetWindowAttribute(
            h,
            34,
            &border_color as *const _ as *const _,
            std::mem::size_of::<u32>() as u32,
        );
        let margins = MARGINS {
            cxLeftWidth: 0,
            cxRightWidth: 0,
            cyTopHeight: 1,
            cyBottomHeight: 0,
        };
        let _ = DwmExtendFrameIntoClientArea(h, &margins);

        let _ = SetWindowSubclass(h, Some(hud_subclass_proc), HUD_SUBCLASS_ID, 0);
        let _ = SetWindowPos(
            h,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        );
    }
}

fn show_hud_noactivate(hwnd: isize) {
    if hwnd == 0 {
        return;
    }
    unsafe {
        let h = hwnd as HWND;
        let _ = ShowWindow(h, SW_SHOWNOACTIVATE);
        let _ = SetWindowPos(
            h,
            HWND_TOPMOST,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        );
    }
}

fn hide_hud_win32(hwnd: isize) {
    if hwnd == 0 {
        return;
    }
    unsafe {
        let _ = ShowWindow(hwnd as HWND, SW_HIDE);
    }
}

fn monitor_work_area_for(reference_hwnd: isize) -> RECT {
    unsafe {
        let mon = if reference_hwnd != 0 {
            MonitorFromWindow(reference_hwnd as HWND, MONITOR_DEFAULTTONEAREST)
        } else {
            MonitorFromWindow(std::ptr::null_mut(), MONITOR_DEFAULTTOPRIMARY)
        };
        let mut mi: MONITORINFO = std::mem::zeroed();
        mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
        if !mon.is_null() && GetMonitorInfoW(mon, &mut mi) != 0 {
            return mi.rcWork;
        }
    }
    RECT {
        left: 0,
        top: 0,
        right: 1920,
        bottom: 1040,
    }
}

/// Self-contained minimal Codex-style PiP HUD HTML rendered inside the native floating window.
/// Pure target-window preview + smooth cursor/ripple by default; hover/focus reveals only 3
/// minimal pill controls (Pause/Resume, Takeover, Stop/Reset).
pub fn render_hud_html() -> &'static str {
    r##"<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Computer Use</title>
<style>
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: #0b1020;
    user-select: none;
    -webkit-user-select: none;
    font-family: "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", sans-serif;
  }
  .stage {
    position: relative;
    width: 100%;
    height: 100%;
    overflow: hidden;
    background: radial-gradient(circle at 50% 45%, #162033 0%, #0b1020 100%);
    cursor: grab;
  }
  .stage:active { cursor: grabbing; }
  .preview {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: contain;
    background: #0b1020;
    pointer-events: none;
  }
  .preview[hidden] { display: none; }
  .empty {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    pointer-events: none;
  }
  .empty[hidden] { display: none; }
  .radar {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    border: 2px solid rgba(96, 165, 250, 0.35);
    border-top-color: #60a5fa;
    animation: spin 1s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  .cursor {
    position: absolute;
    left: 50%;
    top: 50%;
    pointer-events: none;
    z-index: 4;
    transform: translate(-2px, -2px);
    transition: left 260ms cubic-bezier(.22, 1, .36, 1), top 260ms cubic-bezier(.22, 1, .36, 1), opacity 180ms ease;
    filter: drop-shadow(0 2px 6px rgba(15, 23, 42, 0.72));
  }
  .cursor[hidden] { display: none; }
  .cursor svg { display: block; }
  .ripple {
    position: absolute;
    left: 1px;
    top: 1px;
    width: 26px;
    height: 26px;
    margin: -13px 0 0 -13px;
    border-radius: 50%;
    border: 2px solid #38bdf8;
    background: rgba(56, 189, 248, 0.22);
    opacity: 0;
    transform: scale(0.35);
    pointer-events: none;
  }
  .ripple.pop {
    animation: ripplePop 620ms cubic-bezier(.16, 1, .3, 1) forwards;
  }
  @keyframes ripplePop {
    0% { opacity: 0.95; transform: scale(0.35); }
    70% { opacity: 0.45; transform: scale(1.45); }
    100% { opacity: 0; transform: scale(1.85); }
  }

  .controls {
    position: absolute;
    left: 50%;
    bottom: 10px;
    transform: translate(-50%, 6px);
    z-index: 6;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 5px 6px;
    border-radius: 999px;
    background: rgba(15, 23, 42, 0.78);
    border: 1px solid rgba(255, 255, 255, 0.16);
    box-shadow: 0 8px 22px rgba(0, 0, 0, 0.42);
    backdrop-filter: blur(12px) saturate(1.3);
    opacity: 0;
    pointer-events: none;
    transition: opacity 140ms ease, transform 160ms cubic-bezier(.22, 1, .36, 1);
  }
  .stage:hover .controls,
  .stage:focus-within .controls,
  .stage.is-hovered .controls {
    opacity: 1;
    pointer-events: auto;
    transform: translate(-50%, 0);
  }
  .btn {
    height: 25px;
    padding: 0 10px;
    border-radius: 999px;
    border: 1px solid rgba(255, 255, 255, 0.18);
    background: rgba(255, 255, 255, 0.10);
    color: #f8fafc;
    font: 500 11px/1 "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", sans-serif;
    white-space: nowrap;
    cursor: pointer;
    transition: background 120ms ease, border-color 120ms ease;
  }
  .btn:hover { background: rgba(255, 255, 255, 0.22); }
  .btn:focus-visible { outline: 2px solid #60a5fa; outline-offset: 1px; }
  .btn.danger {
    color: #fecaca;
    border-color: rgba(248, 113, 113, 0.42);
    background: rgba(239, 68, 68, 0.24);
  }
  .btn.danger:hover { background: rgba(239, 68, 68, 0.38); }
</style>
</head>
<body>
  <div class="stage" id="stage" role="region" aria-label="Computer Use 窗口预览" tabindex="0">
    <img class="preview" id="img" alt="" hidden>
    <div class="empty" id="empty"><span class="radar" aria-hidden="true"></span></div>
    <div class="cursor" id="cursor" hidden aria-hidden="true">
      <span class="ripple" id="ripple"></span>
      <svg width="16" height="20" viewBox="0 0 18 22" fill="none">
        <path d="M2 1.8L15.6 11.4L9.7 12.6L12.5 19.2L9.7 20.4L6.9 13.7L2.6 17.5V1.8Z" fill="#2563EB" stroke="#FFFFFF" stroke-width="1.6" stroke-linejoin="round"/>
      </svg>
    </div>
    <div class="controls" id="controls">
      <button type="button" class="btn" id="pauseBtn">暂停</button>
      <button type="button" class="btn" id="takeoverBtn">接管</button>
      <button type="button" class="btn danger" id="stopBtn">停止</button>
    </div>
  </div>
<script>
(function() {
  const stage = document.getElementById('stage');
  const img = document.getElementById('img');
  const empty = document.getElementById('empty');
  const cursor = document.getElementById('cursor');
  const ripple = document.getElementById('ripple');
  const pauseBtn = document.getElementById('pauseBtn');
  const takeoverBtn = document.getElementById('takeoverBtn');
  const stopBtn = document.getElementById('stopBtn');
  let latest = { is_paused: false, emergency_stopped: false, conversation_id: 'default', cursor_ripple_tick: 0 };
  let lastRipple = 0;

  function post(payload) {
    try { window.ipc && window.ipc.postMessage(JSON.stringify(payload)); } catch (_) {}
  }

  stage.addEventListener('mouseenter', () => stage.classList.add('is-hovered'));
  stage.addEventListener('mouseleave', () => stage.classList.remove('is-hovered'));
  stage.addEventListener('pointerleave', () => stage.classList.remove('is-hovered'));
  window.addEventListener('blur', () => stage.classList.remove('is-hovered'));
  stage.addEventListener('mousedown', (ev) => {
    if (ev.button !== 0 || ev.target.closest('button')) return;
    stage.classList.remove('is-hovered');
    post({ type: 'hudDrag' });
  });
  stage.addEventListener('dblclick', (ev) => {
    if (ev.target.closest('button')) return;
    post({ type: 'hudResetPos' });
  });
  stage.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') {
      stage.classList.remove('is-hovered');
      stage.blur();
    }
  });

  pauseBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    post({ type: 'hudAction', action: latest.is_paused ? 'resume' : 'pause', conversationId: latest.conversation_id || 'default' });
  });
  takeoverBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    post({ type: 'hudAction', action: 'takeover', conversationId: latest.conversation_id || 'default' });
  });
  stopBtn.addEventListener('click', (ev) => {
    ev.stopPropagation();
    post({ type: 'hudAction', action: latest.emergency_stopped ? 'resetEmergency' : 'stop', conversationId: latest.conversation_id || 'default' });
  });

  window.__ccodeHud = {
    update(st) {
      if (!st) return;
      latest = st;
      stage.setAttribute('aria-label', st.app ? (st.app + ' 窗口预览') : 'Computer Use 窗口预览');
      pauseBtn.textContent = st.is_paused ? '恢复' : '暂停';
      stopBtn.textContent = st.emergency_stopped ? '解除' : '停止';
      if (typeof st.cursor_rel_x === 'number' && typeof st.cursor_rel_y === 'number') {
        cursor.hidden = false;
        cursor.style.left = (st.cursor_rel_x * 100).toFixed(1) + '%';
        cursor.style.top = (st.cursor_rel_y * 100).toFixed(1) + '%';
        const tick = Number(st.cursor_ripple_tick || 0);
        if (tick > 0 && tick !== lastRipple) {
          lastRipple = tick;
          ripple.classList.remove('pop');
          void ripple.offsetWidth;
          ripple.classList.add('pop');
        }
      } else {
        cursor.hidden = true;
      }
    },
    setPreview(dataUrl) {
      if (dataUrl) {
        img.src = dataUrl;
        img.hidden = false;
        empty.hidden = true;
      } else {
        img.removeAttribute('src');
        img.hidden = true;
        empty.hidden = false;
      }
    }
  };

  post({ type: 'hudReady' });
})();
</script>
</body>
</html>"##
}

/// Renders one premultiplied-BGRA animation frame (`progress` in `0.0..=1.0`) of the
/// click-through screen target ring (matching macOS `CursorRingPulseView`).
pub fn render_cursor_ring_frame(size: i32, progress: f32) -> Vec<u8> {
    let dim = size.max(1) as usize;
    let mut pixels = vec![0u8; dim * dim * 4];
    let t = progress.clamp(0.0, 1.0);
    // Ease-out cubic curve matching macOS `.easeOut`
    let eased = 1.0 - (1.0 - t).powi(3);
    let fade = (1.0 - eased).clamp(0.0, 1.0);
    if fade <= 0.004 {
        return pixels;
    }

    let half = (dim as f32) * 0.5;
    let radius = half * (0.28 + 0.66 * eased);
    let stroke_half = 1.45_f32;
    let dot_radius = 3.5_f32;

    for y in 0..dim {
        let dy = (y as f32 + 0.5) - half;
        for x in 0..dim {
            let dx = (x as f32 + 0.5) - half;
            let dist = (dx * dx + dy * dy).sqrt();

            // Outer cyan ring (#38BDF8 -> R=56, G=189, B=248) + translucent cyan fill
            let ring_edge = (stroke_half - (dist - radius).abs()).clamp(0.0, 1.0);
            let ring_a = ring_edge * 0.95 * fade;
            let fill_edge = (radius - dist).clamp(0.0, 1.0);
            let fill_a = fill_edge * 0.22 * fade;
            let cyan_a = ring_a.max(fill_a);

            // White center target dot
            let dot_edge = (dot_radius - dist).clamp(0.0, 1.0);
            let dot_a = dot_edge * fade;

            // Composite white dot over cyan ring (premultiplied BGRA)
            let inv_dot = 1.0 - dot_a;
            let out_a = (dot_a + cyan_a * inv_dot).clamp(0.0, 1.0);
            if out_a <= 0.002 {
                continue;
            }
            let r = (255.0 * dot_a + 56.0 * cyan_a * inv_dot).clamp(0.0, 255.0) as u8;
            let g = (255.0 * dot_a + 189.0 * cyan_a * inv_dot).clamp(0.0, 255.0) as u8;
            let b = (255.0 * dot_a + 248.0 * cyan_a * inv_dot).clamp(0.0, 255.0) as u8;
            let a = (out_a * 255.0).round().clamp(0.0, 255.0) as u8;

            let idx = (y * dim + x) * 4;
            pixels[idx] = b;
            pixels[idx + 1] = g;
            pixels[idx + 2] = r;
            pixels[idx + 3] = a;
        }
    }
    pixels
}

/// Briefly flashes a click-through glowing target ring on the real Windows desktop at
/// physical virtual-screen coordinates `(screen_x, screen_y)` without stealing focus.
pub fn flash_screen_cursor_ring(screen_x: i32, screen_y: i32) {
    let gen = RING_GENERATION.fetch_add(1, Ordering::AcqRel).wrapping_add(1);
    thread::spawn(move || unsafe {
        let class_name = to_wide("CCodeCursorRingOverlay");
        let hinst = GetModuleHandleW(std::ptr::null());
        RING_CLASS_INIT.call_once(|| {
            let wc = WNDCLASSEXW {
                cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
                style: 0,
                lpfnWndProc: Some(DefWindowProcW),
                cbClsExtra: 0,
                cbWndExtra: 0,
                hInstance: hinst,
                hIcon: std::ptr::null_mut(),
                hCursor: std::ptr::null_mut(),
                hbrBackground: std::ptr::null_mut(),
                lpszMenuName: std::ptr::null(),
                lpszClassName: class_name.as_ptr(),
                hIconSm: std::ptr::null_mut(),
            };
            let _ = RegisterClassExW(&wc);
        });

        let left = screen_x - RING_SIZE / 2;
        let top = screen_y - RING_SIZE / 2;
        let ex_style = WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_TOPMOST
            | WS_EX_TOOLWINDOW
            | WS_EX_NOACTIVATE;
        let hwnd = CreateWindowExW(
            ex_style,
            class_name.as_ptr(),
            std::ptr::null(),
            WS_POPUP,
            left,
            top,
            RING_SIZE,
            RING_SIZE,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
            hinst,
            std::ptr::null(),
        );
        if hwnd.is_null() {
            return;
        }

        let screen_dc = GetDC(std::ptr::null_mut());
        let mem_dc = CreateCompatibleDC(screen_dc);
        let bmi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: RING_SIZE,
                biHeight: -RING_SIZE, // top-down DIB
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                biSizeImage: 0,
                biXPelsPerMeter: 0,
                biYPelsPerMeter: 0,
                biClrUsed: 0,
                biClrImportant: 0,
            },
            bmiColors: [std::mem::zeroed()],
        };
        let mut bits: *mut std::ffi::c_void = std::ptr::null_mut();
        let dib = CreateDIBSection(mem_dc, &bmi, DIB_RGB_COLORS, &mut bits, std::ptr::null_mut(), 0);
        if !dib.is_null() && !bits.is_null() {
            let old_obj = SelectObject(mem_dc, dib as _);
            let _ = ShowWindow(hwnd, SW_SHOWNOACTIVATE);
            let dst_pt = POINT { x: left, y: top };
            let size = SIZE {
                cx: RING_SIZE,
                cy: RING_SIZE,
            };
            let src_pt = POINT { x: 0, y: 0 };
            let blend = BLENDFUNCTION {
                BlendOp: AC_SRC_OVER as u8,
                BlendFlags: 0,
                SourceConstantAlpha: 255,
                AlphaFormat: AC_SRC_ALPHA as u8,
            };

            let frames = 14usize;
            for step in 0..=frames {
                if RING_GENERATION.load(Ordering::Acquire) != gen {
                    break;
                }
                let progress = step as f32 / frames as f32;
                let frame = render_cursor_ring_frame(RING_SIZE, progress);
                std::ptr::copy_nonoverlapping(frame.as_ptr(), bits as *mut u8, frame.len());
                let _ = UpdateLayeredWindow(
                    hwnd,
                    screen_dc,
                    &dst_pt,
                    &size,
                    mem_dc,
                    &src_pt,
                    0,
                    &blend,
                    ULW_ALPHA,
                );
                let mut msg: MSG = std::mem::zeroed();
                while PeekMessageW(&mut msg, hwnd, 0, 0, PM_REMOVE) != 0 {}
                if step < frames {
                    thread::sleep(Duration::from_millis(40));
                }
            }
            let _ = SelectObject(mem_dc, old_obj);
            let _ = DeleteObject(dib as _);
        }
        let _ = DeleteDC(mem_dc);
        let _ = ReleaseDC(std::ptr::null_mut(), screen_dc);
        let _ = DestroyWindow(hwnd);
    });
}

fn place_window_bottom_right(win: &Window, main_hwnd: isize) {
    let scale = win.scale_factor();
    let outer = win.outer_size();
    let phys_w = if outer.width > 0 {
        outer.width as i32
    } else {
        (HUD_LOGICAL_WIDTH * scale).round() as i32
    };
    let phys_h = if outer.height > 0 {
        outer.height as i32
    } else {
        (HUD_LOGICAL_HEIGHT * scale).round() as i32
    };
    let margin_r = (HUD_MARGIN_RIGHT_LOGICAL * scale).round() as i32;
    let margin_b = (HUD_MARGIN_BOTTOM_LOGICAL * scale).round() as i32;
    let work = monitor_work_area_for(main_hwnd);
    let (x, y) = compute_hud_pos_in_work_area(work, phys_w, phys_h, margin_r, margin_b);
    win.set_outer_position(PhysicalPosition::new(x, y));
}

/// Manages the lifecycle, positioning, preview fetching, and IPC of the native
/// always-on-top Windows floating Computer Use HUD window.
pub struct ComputerHudController {
    window: Option<Window>,
    webview: Option<WebView>,
    ready: bool,
    positioned: bool,
    state: HudRenderState,
    last_cursor_seq: i64,
    last_preview_key: String,
    cached_preview_data_url: Option<String>,
    preview_gen: Arc<AtomicU64>,
}

impl ComputerHudController {
    pub fn new() -> Self {
        Self {
            window: None,
            webview: None,
            ready: false,
            positioned: false,
            state: HudRenderState::default(),
            last_cursor_seq: 0,
            last_preview_key: String::new(),
            cached_preview_data_url: None,
            preview_gen: Arc::new(AtomicU64::new(0)),
        }
    }

    pub fn matches_window(&self, id: WindowId) -> bool {
        self.window.as_ref().is_some_and(|w| w.id() == id)
    }

    pub fn hide(&mut self) {
        self.state.visible = false;
        if let Some(ref wv) = self.webview {
            let _ = wv.set_visible(false);
        }
        if let Some(ref win) = self.window {
            hide_hud_win32(win.hwnd());
        }
    }

    pub fn shutdown(&mut self) {
        self.hide();
        self.webview = None;
        self.window = None;
        self.ready = false;
        self.positioned = false;
    }

    pub fn start_drag(&self) {
        if let Some(ref win) = self.window {
            begin_window_drag(win.hwnd());
        }
    }

    pub fn reset_position(&mut self, main_hwnd: isize) {
        if let Some(ref win) = self.window {
            place_window_bottom_right(win, main_hwnd);
            self.positioned = true;
        }
    }

    pub fn sync_surface(&self) {
        let (Some(ref win), Some(ref wv)) = (&self.window, &self.webview) else {
            return;
        };
        let hwnd = win.hwnd();
        if let Some((w, h)) = get_client_physical_size(hwnd) {
            let _ = wv.set_bounds(WryRect {
                position: PhysicalPosition::new(0i32, 0i32).into(),
                size: PhysicalSize::new(w, h).into(),
            });
            let _ = wv.set_visible(true);
            force_redraw_window(hwnd);
        }
    }

    pub fn on_ready(&mut self) {
        self.ready = true;
        self.push_state_to_webview();
        if let Some(ref data_url) = self.cached_preview_data_url.clone() {
            self.push_preview_to_webview(Some(data_url));
        }
        self.sync_surface();
    }

    pub fn on_preview_loaded(&mut self, generation: u64, data_url: String) {
        if generation != self.preview_gen.load(Ordering::Acquire) {
            return;
        }
        self.cached_preview_data_url = Some(data_url.clone());
        if self.ready {
            self.push_preview_to_webview(Some(&data_url));
        }
    }

    fn ensure_created<T: 'static + Send>(
        &mut self,
        target: &EventLoopWindowTarget<T>,
        web_context: &mut WebContext,
        browser_args: &str,
        main_hwnd: isize,
        proxy: &EventLoopProxy<T>,
        wrap_event: fn(HudEvent) -> T,
    ) -> Result<(), String> {
        if self.window.is_some() && self.webview.is_some() {
            return Ok(());
        }
        let hud_win = WindowBuilder::new()
            .with_title("ccode Computer Use")
            .with_decorations(false)
            .with_resizable(false)
            .with_always_on_top(true)
            .with_skip_taskbar(true)
            .with_inner_size(LogicalSize::new(HUD_LOGICAL_WIDTH, HUD_LOGICAL_HEIGHT))
            .with_visible(false)
            .build(target)
            .map_err(|e| format!("create hud window failed: {e}"))?;

        configure_hud_win32(hud_win.hwnd());
        place_window_bottom_right(&hud_win, main_hwnd);
        self.positioned = true;

        let ipc_proxy = proxy.clone();
        let hud_wv = WebViewBuilder::new_with_web_context(web_context)
            .with_theme(wry::Theme::Dark)
            .with_additional_browser_args(browser_args)
            .with_background_color((11, 16, 32, 255))
            .with_html(render_hud_html())
            .with_ipc_handler(move |req| {
                let Ok(msg) = serde_json::from_str::<Value>(req.body()) else {
                    return;
                };
                match msg.get("type").and_then(|v| v.as_str()).unwrap_or("") {
                    "hudReady" => {
                        let _ = ipc_proxy.send_event(wrap_event(HudEvent::Ready));
                    }
                    "hudDrag" => {
                        let _ = ipc_proxy.send_event(wrap_event(HudEvent::DragRequested));
                    }
                    "hudResetPos" => {
                        let _ = ipc_proxy.send_event(wrap_event(HudEvent::ResetPositionRequested));
                    }
                    "hudAction" => {
                        let action = msg
                            .get("action")
                            .and_then(|v| v.as_str())
                            .unwrap_or("")
                            .to_string();
                        let conversation_id = msg
                            .get("conversationId")
                            .and_then(|v| v.as_str())
                            .unwrap_or("default")
                            .to_string();
                        if !action.is_empty() {
                            let _ = ipc_proxy.send_event(wrap_event(HudEvent::ActionRequested {
                                action,
                                conversation_id,
                            }));
                        }
                    }
                    _ => {}
                }
            })
            .with_navigation_handler(|url| url.starts_with("about:") || url.starts_with("data:"))
            .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny)
            .build(&hud_win)
            .map_err(|e| format!("create hud webview failed: {e}"))?;

        self.window = Some(hud_win);
        self.webview = Some(hud_wv);
        self.ready = false;
        self.sync_surface();
        Ok(())
    }

    /// Processes an incoming `computerHud` state update from the main WebView.
    /// Returns `Err` only if lazily creating the native HUD window fails (caller can
    /// fall back to the in-window WebView HUD).
    #[allow(clippy::too_many_arguments)]
    pub fn update<T: 'static + Send>(
        &mut self,
        payload: &Value,
        target: &EventLoopWindowTarget<T>,
        web_context: &mut WebContext,
        browser_args: &str,
        main_hwnd: isize,
        server_port: Option<u16>,
        auth_token: Option<String>,
        proxy: &EventLoopProxy<T>,
        wrap_event: fn(HudEvent) -> T,
    ) -> Result<(), String> {
        let delta = apply_hud_payload(
            &mut self.state,
            &mut self.last_cursor_seq,
            &mut self.last_preview_key,
            payload,
        );

        if let Some((sx, sy)) = delta.flash_ring_at {
            flash_screen_cursor_ring(sx, sy);
        }

        if delta.clear_preview {
            self.preview_gen.fetch_add(1, Ordering::AcqRel);
            self.cached_preview_data_url = None;
            if self.ready {
                self.push_preview_to_webview(None);
            }
        } else if let Some(preview_url) = delta.preview_url {
            if preview_url.starts_with("data:") {
                let gen = self.preview_gen.fetch_add(1, Ordering::AcqRel).wrapping_add(1);
                self.on_preview_loaded(gen, preview_url);
            } else if let Some(port) = server_port {
                let gen = self.preview_gen.fetch_add(1, Ordering::AcqRel).wrapping_add(1);
                let fetch_path = if preview_url.contains('?') {
                    format!("{preview_url}&t={}", delta.preview_ts)
                } else {
                    format!("{preview_url}?t={}", delta.preview_ts)
                };
                let p = proxy.clone();
                let gen_ref = Arc::clone(&self.preview_gen);
                thread::spawn(move || {
                    if let Ok((mime, bytes)) =
                        fetch_local_bytes(port, auth_token.as_deref(), &fetch_path)
                    {
                        if gen_ref.load(Ordering::Acquire) == gen {
                            let encoded = STANDARD.encode(bytes);
                            let data_url = format!("data:{mime};base64,{encoded}");
                            let _ = p.send_event(wrap_event(HudEvent::PreviewLoaded {
                                generation: gen,
                                data_url,
                            }));
                        }
                    }
                });
            }
        }

        if self.state.visible {
            self.ensure_created(target, web_context, browser_args, main_hwnd, proxy, wrap_event)?;
            if !self.positioned {
                if let Some(ref win) = self.window {
                    let scale = win.scale_factor();
                    let outer = win.outer_size();
                    let phys_w = (outer.width as i32)
                        .max((HUD_LOGICAL_WIDTH * scale).round() as i32);
                    let phys_h = (outer.height as i32)
                        .max((HUD_LOGICAL_HEIGHT * scale).round() as i32);
                    let margin_r = (HUD_MARGIN_RIGHT_LOGICAL * scale).round() as i32;
                    let margin_b = (HUD_MARGIN_BOTTOM_LOGICAL * scale).round() as i32;
                    let work = monitor_work_area_for(main_hwnd);
                    let (x, y) =
                        compute_hud_pos_in_work_area(work, phys_w, phys_h, margin_r, margin_b);
                    win.set_outer_position(PhysicalPosition::new(x, y));
                    self.positioned = true;
                }
            }
            if let Some(ref win) = self.window {
                show_hud_noactivate(win.hwnd());
            }
            self.sync_surface();
            if self.ready {
                self.push_state_to_webview();
            }
        } else {
            self.hide();
        }
        Ok(())
    }

    /// Dispatches a HUD capsule button action (`pause` / `resume` / `takeover` / `stop` / `resetEmergency`).
    pub fn trigger_action<T: 'static + Send>(
        &mut self,
        action: &str,
        conversation_id: &str,
        server_port: Option<u16>,
        auth_token: Option<String>,
        proxy: &EventLoopProxy<T>,
        wrap_event: fn(HudEvent) -> T,
    ) {
        let Some(endpoint) = computer_action_endpoint(action) else {
            return;
        };
        let stopped = action == "stop";
        if stopped {
            self.hide();
        }
        let Some(port) = server_port else {
            return;
        };
        let body = serde_json::json!({ "conversation_id": conversation_id }).to_string();
        let p = proxy.clone();
        thread::spawn(move || {
            let _ = post_local_json(port, auth_token.as_deref(), endpoint, &body);
            let _ = p.send_event(wrap_event(HudEvent::ActionFinished { stopped }));
        });
    }

    fn push_state_to_webview(&self) {
        let Some(ref wv) = self.webview else {
            return;
        };
        if let Ok(json) = serde_json::to_string(&self.state) {
            let js = format!("window.__ccodeHud && window.__ccodeHud.update({json});");
            let _ = wv.evaluate_script(&js);
        }
    }

    fn push_preview_to_webview(&self, data_url: Option<&str>) {
        let Some(ref wv) = self.webview else {
            return;
        };
        let arg = match data_url {
            Some(url) => serde_json::to_string(url).unwrap_or_else(|_| "null".to_string()),
            None => "null".to_string(),
        };
        let js = format!("window.__ccodeHud && window.__ccodeHud.setPreview({arg});");
        let _ = wv.evaluate_script(&js);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn parses_hud_payload_clamps_cursor_and_tracks_ripples() {
        let mut st = HudRenderState::default();
        let mut seq = 0i64;
        let mut prev_key = String::new();

        // Preview-only cursor update must NOT trigger click ripple or desktop ring
        let d0 = apply_hud_payload(
            &mut st,
            &mut seq,
            &mut prev_key,
            &json!({
                "visible": true,
                "active": true,
                "state": "running",
                "app": "QQMusic.exe",
                "previewUrl": "/api/computer/screenshots/abc123",
                "previewTs": 1700000000,
                "cursor": { "x": 500, "y": 300, "rel_x": 1.2, "rel_y": -0.5, "action": "preview", "seq": 1 },
                "conversationId": "conv-1"
            }),
        );
        assert!(st.visible);
        assert!(st.active);
        assert!(!st.is_paused);
        assert_eq!(st.app, "QQMusic.exe");
        assert_eq!(st.conversation_id, "conv-1");
        assert_eq!(st.cursor_rel_x, Some(0.98));
        assert_eq!(st.cursor_rel_y, Some(0.02));
        assert_eq!(st.cursor_ripple_tick, 0);
        assert_eq!(d0.flash_ring_at, None);
        assert_eq!(d0.preview_url.as_deref(), Some("/api/computer/screenshots/abc123"));

        // Click cursor update with new seq increments ripple tick and flashes screen ring
        let d1 = apply_hud_payload(
            &mut st,
            &mut seq,
            &mut prev_key,
            &json!({
                "visible": true,
                "active": true,
                "state": "paused_user_takeover",
                "previewUrl": "/api/computer/screenshots/abc123",
                "previewTs": 1700000000,
                "cursor": { "x": 640.4, "y": 420.6, "rel_x": 0.42, "rel_y": 0.35, "action": "click", "seq": 2 }
            }),
        );
        assert!(st.is_paused);
        assert_eq!(st.cursor_ripple_tick, 1);
        assert_eq!(d1.flash_ring_at, Some((640, 421)));
        // Unchanged preview key skips redundant fetch
        assert_eq!(d1.preview_url, None);

        // Idle + hidden clears cursor and preview cleanly
        let d2 = apply_hud_payload(
            &mut st,
            &mut seq,
            &mut prev_key,
            &json!({
                "visible": false,
                "active": false,
                "state": "idle",
                "previewUrl": "",
                "cursor": null
            }),
        );
        assert!(!st.visible);
        assert_eq!(st.cursor_rel_x, None);
        assert!(d2.clear_preview);
    }

    #[test]
    fn maps_only_known_hud_actions() {
        assert_eq!(computer_action_endpoint("pause"), Some("/api/computer/pause"));
        assert_eq!(computer_action_endpoint("resume"), Some("/api/computer/resume"));
        assert_eq!(computer_action_endpoint("takeover"), Some("/api/computer/takeover"));
        assert_eq!(computer_action_endpoint("stop"), Some("/api/computer/stop"));
        assert_eq!(
            computer_action_endpoint("resetEmergency"),
            Some("/api/computer/emergency-stop/reset")
        );
        assert_eq!(computer_action_endpoint("exec"), None);
    }

    #[test]
    fn anchors_hud_to_bottom_right_of_work_area_including_secondary_monitors() {
        let primary = RECT {
            left: 0,
            top: 0,
            right: 1920,
            bottom: 1040,
        };
        assert_eq!(
            compute_hud_pos_in_work_area(primary, 312, 196, 20, 24),
            (1588, 820)
        );
        let left_monitor = RECT {
            left: -1920,
            top: 0,
            right: 0,
            bottom: 1040,
        };
        assert_eq!(
            compute_hud_pos_in_work_area(left_monitor, 312, 196, 20, 24),
            (-332, 820)
        );
        let tiny = RECT {
            left: 0,
            top: 0,
            right: 200,
            bottom: 150,
        };
        assert_eq!(compute_hud_pos_in_work_area(tiny, 312, 196, 20, 24), (0, 0));
    }

    #[test]
    fn hud_html_keeps_codex_minimalist_layout() {
        let html = render_hud_html();
        assert!(html.contains("暂停"));
        assert!(html.contains("接管"));
        assert!(html.contains("停止"));
        assert!(html.contains("hudDrag"));
        assert!(html.contains("hudResetPos"));
        for removed in [
            "cuHudApp",
            "cuHudState",
            "cuHudRes",
            "cuHudCoord",
            "cuHudStep",
            "cuHudApproval",
        ] {
            assert!(!html.contains(removed), "HUD must stay minimal without {removed}");
        }
    }

    #[test]
    fn cursor_ring_frame_renders_visible_pulse_and_fades_out() {
        let mid = render_cursor_ring_frame(58, 0.25);
        assert_eq!(mid.len(), 58 * 58 * 4);
        assert!(mid.chunks_exact(4).any(|px| px[3] > 120));

        let end = render_cursor_ring_frame(58, 1.0);
        assert!(end.iter().all(|&b| b == 0));
    }
}

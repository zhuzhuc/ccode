//! CU-11: Native Windows always-on-top, non-activating floating Computer Use HUD.
//!
//! Uses pure Win32 (`WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`) + Unicode GDI
//! `DrawTextW` so full Chinese/CJK labels render crisply and clicking HUD controls
//! (Collapse, Pause/Resume, Takeover, Stop, Return to Chat) never steals focus from
//! the target desktop window.

use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::sync::{Mutex, Once, OnceLock};

use serde::Deserialize;
use windows_sys::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, RECT, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{
    BeginPaint, CreateFontW, CreatePen, CreateSolidBrush, DeleteObject, DrawTextW, EndPaint,
    FillRect, GetMonitorInfoW, InvalidateRect, MonitorFromPoint, MonitorFromRect, RoundRect,
    SelectObject, SetBkMode, SetTextColor, CLIP_DEFAULT_PRECIS, DEFAULT_CHARSET, DEFAULT_PITCH,
    DT_CENTER, DT_END_ELLIPSIS, DT_LEFT, DT_SINGLELINE, DT_VCENTER, FF_SWISS, FW_MEDIUM,
    FW_SEMIBOLD, MONITORINFO, MONITOR_DEFAULTTONEAREST, OUT_DEFAULT_PRECIS, PAINTSTRUCT, PS_SOLID,
    TRANSPARENT,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, GetClientRect, RegisterClassExW, SetWindowPos,
    ShowWindow, HWND_TOPMOST, HTCLIENT, MA_NOACTIVATE, SWP_NOACTIVATE, SWP_SHOWWINDOW, SW_HIDE,
    SW_SHOWNOACTIVATE, WM_ERASEBKGND, WM_LBUTTONUP, WM_MOUSEACTIVATE, WM_NCHITTEST, WM_PAINT,
    WNDCLASSEXW, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_POPUP,
};

const HUD_EXPANDED_W: i32 = 348;
const HUD_EXPANDED_H: i32 = 92;
const HUD_COLLAPSED_W: i32 = 228;
const HUD_COLLAPSED_H: i32 = 42;
const CLEARTYPE_QUALITY_VAL: u32 = 5;

static REGISTER_HUD_CLASS: Once = Once::new();
static HUD_CALLBACK: OnceLock<Box<dyn Fn(HudAction) + Send + Sync>> = OnceLock::new();
static HUD_SHARED_STATE: Mutex<HudRenderState> = Mutex::new(HudRenderState::empty());

#[allow(dead_code)]
#[derive(Clone, Debug, Deserialize, Default)]
#[serde(rename_all = "camelCase")]
pub struct ComputerHudCursor {
    #[serde(default)]
    pub x: Option<f64>,
    #[serde(default)]
    pub y: Option<f64>,
    #[serde(default)]
    pub action: String,
    #[serde(default)]
    pub label: String,
}

#[allow(dead_code)]
#[derive(Clone, Debug, Deserialize, Default)]
#[serde(rename_all = "camelCase")]
pub struct ComputerHudPayload {
    #[serde(default)]
    pub visible: bool,
    #[serde(default)]
    pub active: bool,
    #[serde(default)]
    pub collapsed: Option<bool>,
    #[serde(default)]
    pub state: String,
    #[serde(default)]
    pub state_label: String,
    #[serde(default)]
    pub app: String,
    #[serde(default)]
    pub window_title: String,
    #[serde(default)]
    pub step: String,
    #[serde(default)]
    pub conversation_id: String,
    #[serde(default)]
    pub emergency_stopped: bool,
    #[serde(default)]
    pub cursor: Option<ComputerHudCursor>,
    #[serde(default)]
    pub target_rect: Option<[i32; 4]>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum HudAction {
    TogglePause {
        conversation_id: String,
        resume: bool,
    },
    Takeover {
        conversation_id: String,
    },
    Stop {
        conversation_id: String,
        reset_emergency: bool,
    },
    ReturnToChat,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum HudButtonKind {
    Collapse,
    PauseResume,
    Takeover,
    Stop,
    ReturnToChat,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HudButton {
    pub kind: HudButtonKind,
    pub label: &'static str,
    pub left: i32,
    pub top: i32,
    pub right: i32,
    pub bottom: i32,
    pub danger: bool,
}

impl HudButton {
    pub fn contains(&self, x: i32, y: i32) -> bool {
        x >= self.left && x < self.right && y >= self.top && y < self.bottom
    }
}

#[derive(Clone, Debug)]
struct HudRenderState {
    visible: bool,
    collapsed: bool,
    state: String,
    state_label: String,
    app: String,
    conversation_id: String,
    emergency_stopped: bool,
}

impl HudRenderState {
    const fn empty() -> Self {
        Self {
            visible: false,
            collapsed: false,
            state: String::new(),
            state_label: String::new(),
            app: String::new(),
            conversation_id: String::new(),
            emergency_stopped: false,
        }
    }

    fn is_paused(&self) -> bool {
        self.state.starts_with("paused") || self.state == "awaiting_user_auth"
    }
}

/// Pure, unit-testable corner placement avoiding both the target window and the active click point.
/// `target_rect` and `work_area` are `(left, top, right, bottom)` in screen coordinates.
pub fn compute_hud_position(
    hud_w: i32,
    hud_h: i32,
    target_rect: Option<(i32, i32, i32, i32)>,
    focus_point: Option<(i32, i32)>,
    work_area: (i32, i32, i32, i32),
) -> (i32, i32) {
    let (wa_l, wa_t, wa_r, wa_b) = work_area;
    let margin = 20;
    let safe_w = hud_w.max(1);
    let safe_h = hud_h.max(1);
    let max_x = (wa_r - safe_w).max(wa_l);
    let max_y = (wa_b - safe_h).max(wa_t);

    let candidates = [
        ((wa_r - safe_w - margin).clamp(wa_l, max_x), (wa_b - safe_h - margin).clamp(wa_t, max_y)),
        ((wa_r - safe_w - margin).clamp(wa_l, max_x), (wa_t + margin).clamp(wa_t, max_y)),
        ((wa_l + margin).clamp(wa_l, max_x), (wa_b - safe_h - margin).clamp(wa_t, max_y)),
        ((wa_l + margin).clamp(wa_l, max_x), (wa_t + margin).clamp(wa_t, max_y)),
    ];

    let mut best = candidates[0];
    let mut best_score = i64::MAX;

    for (idx, &(cx, cy)) in candidates.iter().enumerate() {
        let cr = cx + safe_w;
        let cb = cy + safe_h;
        let mut score: i64 = idx as i64; // natural preference tie-breaker

        if let Some((px, py)) = focus_point {
            let pad = 28;
            if px >= cx - pad && px <= cr + pad && py >= cy - pad && py <= cb + pad {
                score += 10_000_000_000;
            }
        }
        if let Some((tl, tt, tr, tb)) = target_rect {
            let ix0 = cx.max(tl);
            let iy0 = cy.max(tt);
            let ix1 = cr.min(tr);
            let iy1 = cb.min(tb);
            if ix1 > ix0 && iy1 > iy0 {
                let area = (ix1 - ix0) as i64 * (iy1 - iy0) as i64;
                score += area * 10;
            }
        }
        if score < best_score {
            best_score = score;
            best = (cx, cy);
        }
    }
    best
}

/// Deterministic button hit regions for both collapsed and expanded HUD states.
pub fn compute_hud_buttons(
    collapsed: bool,
    is_paused: bool,
    emergency_stopped: bool,
) -> Vec<HudButton> {
    if collapsed {
        return vec![HudButton {
            kind: HudButtonKind::Collapse,
            label: "展开",
            left: HUD_COLLAPSED_W - 56,
            top: 8,
            right: HUD_COLLAPSED_W - 10,
            bottom: 34,
            danger: false,
        }];
    }
    let collapse = HudButton {
        kind: HudButtonKind::Collapse,
        label: "收起",
        left: HUD_EXPANDED_W - 56,
        top: 8,
        right: HUD_EXPANDED_W - 10,
        bottom: 32,
        danger: false,
    };
    let y0 = 50;
    let y1 = 80;
    vec![
        collapse,
        HudButton {
            kind: HudButtonKind::PauseResume,
            label: if is_paused { "恢复" } else { "暂停" },
            left: 12,
            top: y0,
            right: 84,
            bottom: y1,
            danger: false,
        },
        HudButton {
            kind: HudButtonKind::Takeover,
            label: "接管",
            left: 92,
            top: y0,
            right: 164,
            bottom: y1,
            danger: false,
        },
        HudButton {
            kind: HudButtonKind::Stop,
            label: if emergency_stopped { "解除" } else { "停止" },
            left: 172,
            top: y0,
            right: 244,
            bottom: y1,
            danger: true,
        },
        HudButton {
            kind: HudButtonKind::ReturnToChat,
            label: "回对话",
            left: 252,
            top: y0,
            right: HUD_EXPANDED_W - 12,
            bottom: y1,
            danger: false,
        },
    ]
}

fn hud_dimensions(collapsed: bool) -> (i32, i32) {
    if collapsed {
        (HUD_COLLAPSED_W, HUD_COLLAPSED_H)
    } else {
        (HUD_EXPANDED_W, HUD_EXPANDED_H)
    }
}

fn default_state_label(state: &str, emergency_stopped: bool) -> &'static str {
    if emergency_stopped || state == "emergency_stopped" {
        return "已急停";
    }
    match state {
        "running" => "执行中",
        "paused" => "已暂停",
        "paused_focus_lost" => "已失焦",
        "paused_window_closed" => "窗口已关闭",
        "paused_identity_change" => "窗口已变化",
        "paused_user_takeover" => "用户接管",
        "awaiting_user_auth" => "需验证",
        _ => "待命",
    }
}

fn status_dot_color(state: &str, emergency_stopped: bool) -> COLORREF {
    // Win32 COLORREF is 0x00BBGGRR
    if emergency_stopped || state == "emergency_stopped" || state == "paused_window_closed" {
        0x0044_44EF // red
    } else if state.starts_with("paused") || state == "awaiting_user_auth" {
        0x000B_9EF5 // amber
    } else if state == "running" {
        0x0081_B910 // emerald
    } else {
        0x00A3_948C // slate
    }
}

pub struct ComputerHudManager {
    hwnd: HWND,
    last_target: Option<(i32, i32, i32, i32)>,
    last_focus: Option<(i32, i32)>,
}

impl ComputerHudManager {
    pub fn new<F>(on_action: F) -> Self
    where
        F: Fn(HudAction) + Send + Sync + 'static,
    {
        let _ = HUD_CALLBACK.set(Box::new(on_action));
        Self {
            hwnd: std::ptr::null_mut(),
            last_target: None,
            last_focus: None,
        }
    }

    pub fn update(&mut self, payload: &ComputerHudPayload) {
        let mut st = HUD_SHARED_STATE.lock().unwrap();
        st.visible = payload.visible;
        if let Some(c) = payload.collapsed {
            st.collapsed = c;
        }
        st.state = payload.state.clone();
        st.state_label = if payload.state_label.trim().is_empty() {
            default_state_label(&payload.state, payload.emergency_stopped).to_string()
        } else {
            payload.state_label.trim().to_string()
        };
        st.app = if payload.app.trim().is_empty() {
            "Computer Use".to_string()
        } else {
            payload.app.trim().to_string()
        };
        if !payload.conversation_id.trim().is_empty() {
            st.conversation_id = payload.conversation_id.trim().to_string();
        }
        st.emergency_stopped = payload.emergency_stopped;
        let collapsed = st.collapsed;
        let visible = st.visible;
        drop(st);

        if let Some([l, t, r, b]) = payload.target_rect {
            if r > l && b > t {
                self.last_target = Some((l, t, r, b));
            }
        }
        if let Some(ref cur) = payload.cursor {
            if let (Some(cx), Some(cy)) = (cur.x, cur.y) {
                if cx.is_finite() && cy.is_finite() {
                    self.last_focus = Some((cx.round() as i32, cy.round() as i32));
                }
            }
        }

        if !visible {
            if !self.hwnd.is_null() {
                unsafe {
                    ShowWindow(self.hwnd, SW_HIDE);
                }
            }
            return;
        }

        ensure_hud_class_registered();
        let (w, h) = hud_dimensions(collapsed);
        let work_area = active_work_area(self.last_target, self.last_focus);
        let (x, y) = compute_hud_position(w, h, self.last_target, self.last_focus, work_area);

        if self.hwnd.is_null() {
            self.hwnd = create_hud_hwnd(x, y, w, h);
        }
        if !self.hwnd.is_null() {
            unsafe {
                SetWindowPos(
                    self.hwnd,
                    HWND_TOPMOST,
                    x,
                    y,
                    w,
                    h,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                );
                ShowWindow(self.hwnd, SW_SHOWNOACTIVATE);
                InvalidateRect(self.hwnd, std::ptr::null(), 1);
            }
        }
    }

    pub fn mark_emergency_stopped(&mut self) {
        let mut st = HUD_SHARED_STATE.lock().unwrap();
        st.emergency_stopped = true;
        st.state = "emergency_stopped".to_string();
        st.state_label = "已急停".to_string();
        let visible = st.visible;
        drop(st);
        if visible && !self.hwnd.is_null() {
            unsafe {
                InvalidateRect(self.hwnd, std::ptr::null(), 1);
            }
        }
    }

    pub fn shutdown(&mut self) {
        if !self.hwnd.is_null() {
            unsafe {
                DestroyWindow(self.hwnd);
            }
            self.hwnd = std::ptr::null_mut();
        }
        if let Ok(mut st) = HUD_SHARED_STATE.lock() {
            st.visible = false;
        }
    }
}

impl Drop for ComputerHudManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn to_wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(Some(0)).collect()
}

fn active_work_area(
    target_rect: Option<(i32, i32, i32, i32)>,
    focus_point: Option<(i32, i32)>,
) -> (i32, i32, i32, i32) {
    unsafe {
        let mon = if let Some((l, t, r, b)) = target_rect {
            let rc = RECT {
                left: l,
                top: t,
                right: r,
                bottom: b,
            };
            MonitorFromRect(&rc, MONITOR_DEFAULTTONEAREST)
        } else if let Some((px, py)) = focus_point {
            MonitorFromPoint(POINT { x: px, y: py }, MONITOR_DEFAULTTONEAREST)
        } else {
            MonitorFromPoint(POINT { x: 0, y: 0 }, MONITOR_DEFAULTTONEAREST)
        };
        if !mon.is_null() {
            let mut mi: MONITORINFO = std::mem::zeroed();
            mi.cbSize = std::mem::size_of::<MONITORINFO>() as u32;
            if GetMonitorInfoW(mon, &mut mi) != 0 {
                return (mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom);
            }
        }
    }
    (0, 0, 1920, 1040)
}

fn ensure_hud_class_registered() {
    REGISTER_HUD_CLASS.call_once(|| unsafe {
        let class_name = to_wide("CCodeComputerHudWindow");
        let hinst = GetModuleHandleW(std::ptr::null());
        let wc = WNDCLASSEXW {
            cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
            style: 0,
            lpfnWndProc: Some(hud_wnd_proc),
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
        RegisterClassExW(&wc);
    });
}

fn create_hud_hwnd(x: i32, y: i32, w: i32, h: i32) -> HWND {
    unsafe {
        let class_name = to_wide("CCodeComputerHudWindow");
        let title = to_wide("ccode Computer Use");
        let hinst = GetModuleHandleW(std::ptr::null());
        let ex_style = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
        CreateWindowExW(
            ex_style,
            class_name.as_ptr(),
            title.as_ptr(),
            WS_POPUP,
            x,
            y,
            w,
            h,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
            hinst,
            std::ptr::null(),
        )
    }
}

unsafe fn paint_hud(hwnd: HWND) {
    let snapshot = HUD_SHARED_STATE.lock().unwrap().clone();
    let mut ps: PAINTSTRUCT = std::mem::zeroed();
    let hdc = BeginPaint(hwnd, &mut ps);
    if hdc.is_null() {
        return;
    }
    let mut rc = RECT {
        left: 0,
        top: 0,
        right: 0,
        bottom: 0,
    };
    GetClientRect(hwnd, &mut rc);

    // Dark slate background + subtle border
    let bg_brush = CreateSolidBrush(0x0021_1710); // #101721
    FillRect(hdc, &rc, bg_brush);
    DeleteObject(bg_brush as _);

    let border_pen = CreatePen(PS_SOLID as i32, 1, 0x004A_3B33);
    let card_brush = CreateSolidBrush(0x0024_1A12);
    let old_pen = SelectObject(hdc, border_pen as _);
    let old_brush = SelectObject(hdc, card_brush as _);
    RoundRect(hdc, 0, 0, rc.right, rc.bottom, 12, 12);

    // Status indicator dot
    let dot_color = status_dot_color(&snapshot.state, snapshot.emergency_stopped);
    let dot_brush = CreateSolidBrush(dot_color);
    let dot_pen = CreatePen(PS_SOLID as i32, 1, dot_color);
    SelectObject(hdc, dot_brush as _);
    SelectObject(hdc, dot_pen as _);
    RoundRect(hdc, 12, 16, 22, 26, 10, 10);
    DeleteObject(dot_brush as _);
    DeleteObject(dot_pen as _);

    // Unicode font supporting Chinese / CJK cleanly
    let font_face = to_wide("Microsoft YaHei UI");
    let title_font = CreateFontW(
        -13,
        0,
        0,
        0,
        FW_SEMIBOLD as i32,
        0,
        0,
        0,
        DEFAULT_CHARSET as u32,
        OUT_DEFAULT_PRECIS as u32,
        CLIP_DEFAULT_PRECIS as u32,
        CLEARTYPE_QUALITY_VAL,
        (DEFAULT_PITCH | FF_SWISS) as u32,
        font_face.as_ptr(),
    );
    let btn_font = CreateFontW(
        -12,
        0,
        0,
        0,
        FW_MEDIUM as i32,
        0,
        0,
        0,
        DEFAULT_CHARSET as u32,
        OUT_DEFAULT_PRECIS as u32,
        CLIP_DEFAULT_PRECIS as u32,
        CLEARTYPE_QUALITY_VAL,
        (DEFAULT_PITCH | FF_SWISS) as u32,
        font_face.as_ptr(),
    );

    SetBkMode(hdc, TRANSPARENT as i32);
    let old_font = SelectObject(hdc, title_font as _);
    SetTextColor(hdc, 0x00F8_F4F0);

    let header_text = format!("{} · {}", snapshot.app, snapshot.state_label);
    let mut header_w = to_wide(&header_text);
    let mut title_rc = RECT {
        left: 28,
        top: 8,
        right: rc.right - 64,
        bottom: 34,
    };
    DrawTextW(
        hdc,
        header_w.as_mut_ptr(),
        (header_w.len().saturating_sub(1)) as i32,
        &mut title_rc,
        DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS,
    );

    // Render interactive buttons
    SelectObject(hdc, btn_font as _);
    let buttons = compute_hud_buttons(
        snapshot.collapsed,
        snapshot.is_paused(),
        snapshot.emergency_stopped,
    );
    for btn in &buttons {
        let fill = if btn.danger { 0x002B_245A } else { 0x003B_2C22 };
        let stroke = if btn.danger { 0x0052_49B8 } else { 0x0058_473B };
        let text_col = if btn.danger { 0x00CB_C8FF } else { 0x00F2_EDE8 };
        let b_brush = CreateSolidBrush(fill);
        let b_pen = CreatePen(PS_SOLID as i32, 1, stroke);
        SelectObject(hdc, b_brush as _);
        SelectObject(hdc, b_pen as _);
        RoundRect(hdc, btn.left, btn.top, btn.right, btn.bottom, 8, 8);
        SetTextColor(hdc, text_col);
        let mut lbl = to_wide(btn.label);
        let mut b_rc = RECT {
            left: btn.left,
            top: btn.top,
            right: btn.right,
            bottom: btn.bottom,
        };
        DrawTextW(
            hdc,
            lbl.as_mut_ptr(),
            (lbl.len().saturating_sub(1)) as i32,
            &mut b_rc,
            DT_CENTER | DT_VCENTER | DT_SINGLELINE,
        );
        DeleteObject(b_brush as _);
        DeleteObject(b_pen as _);
    }

    SelectObject(hdc, old_font);
    SelectObject(hdc, old_pen);
    SelectObject(hdc, old_brush);
    DeleteObject(title_font as _);
    DeleteObject(btn_font as _);
    DeleteObject(border_pen as _);
    DeleteObject(card_brush as _);
    EndPaint(hwnd, &ps);
}

unsafe extern "system" fn hud_wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    match msg {
        WM_MOUSEACTIVATE => return MA_NOACTIVATE as LRESULT,
        WM_NCHITTEST => return HTCLIENT as LRESULT,
        WM_ERASEBKGND => return 1,
        WM_PAINT => {
            paint_hud(hwnd);
            return 0;
        }
        WM_LBUTTONUP => {
            let x = (lparam & 0xFFFF) as i16 as i32;
            let y = ((lparam >> 16) & 0xFFFF) as i16 as i32;
            let mut toggled_collapse: Option<bool> = None;
            let mut emitted: Option<HudAction> = None;
            {
                let mut st = HUD_SHARED_STATE.lock().unwrap();
                let buttons = compute_hud_buttons(st.collapsed, st.is_paused(), st.emergency_stopped);
                if let Some(hit) = buttons.into_iter().find(|b| b.contains(x, y)) {
                    let cid = if st.conversation_id.is_empty() {
                        "default".to_string()
                    } else {
                        st.conversation_id.clone()
                    };
                    match hit.kind {
                        HudButtonKind::Collapse => {
                            st.collapsed = !st.collapsed;
                            toggled_collapse = Some(st.collapsed);
                        }
                        HudButtonKind::PauseResume => {
                            emitted = Some(HudAction::TogglePause {
                                conversation_id: cid,
                                resume: st.is_paused(),
                            });
                        }
                        HudButtonKind::Takeover => {
                            emitted = Some(HudAction::Takeover {
                                conversation_id: cid,
                            });
                        }
                        HudButtonKind::Stop => {
                            emitted = Some(HudAction::Stop {
                                conversation_id: cid,
                                reset_emergency: st.emergency_stopped,
                            });
                        }
                        HudButtonKind::ReturnToChat => {
                            emitted = Some(HudAction::ReturnToChat);
                        }
                    }
                }
            }
            if let Some(collapsed) = toggled_collapse {
                let (w, h) = hud_dimensions(collapsed);
                let work = active_work_area(None, None);
                let (nx, ny) = compute_hud_position(w, h, None, None, work);
                SetWindowPos(
                    hwnd,
                    HWND_TOPMOST,
                    nx,
                    ny,
                    w,
                    h,
                    SWP_NOACTIVATE | SWP_SHOWWINDOW,
                );
                InvalidateRect(hwnd, std::ptr::null(), 1);
            }
            if let Some(action) = emitted {
                if let Some(cb) = HUD_CALLBACK.get() {
                    cb(action);
                }
            }
            return 0;
        }
        _ => {}
    }
    DefWindowProcW(hwnd, msg, wparam, lparam)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn avoids_target_window_and_focus_click_point() {
        let work = (0, 0, 1920, 1040);
        // Default with no target -> bottom-right corner
        let (x0, y0) = compute_hud_position(HUD_EXPANDED_W, HUD_EXPANDED_H, None, None, work);
        assert_eq!((x0, y0), (1920 - HUD_EXPANDED_W - 20, 1040 - HUD_EXPANDED_H - 20));

        // Target window occupies bottom-right -> HUD moves to an unoccluded corner (top-right or bottom-left)
        let target_br = Some((1200, 600, 1900, 1020));
        let (x1, y1) = compute_hud_position(HUD_EXPANDED_W, HUD_EXPANDED_H, target_br, None, work);
        assert!(y1 < 600 || x1 + HUD_EXPANDED_W <= 1200);

        // Active click point right over bottom-right corner -> avoids click point cleanly
        let click_br = Some((1750, 960));
        let (x2, y2) = compute_hud_position(HUD_EXPANDED_W, HUD_EXPANDED_H, None, click_br, work);
        assert!(y2 < 600 || x2 < 1200);
    }

    #[test]
    fn computes_chinese_hud_buttons_for_expanded_and_collapsed_states() {
        let expanded = compute_hud_buttons(false, false, false);
        assert_eq!(expanded.len(), 5);
        assert_eq!(expanded[0].label, "收起");
        assert_eq!(expanded[1].label, "暂停");
        assert_eq!(expanded[2].label, "接管");
        assert_eq!(expanded[3].label, "停止");
        assert_eq!(expanded[4].label, "回对话");
        assert!(expanded[1].contains(40, 65));
        assert!(!expanded[1].contains(120, 65));

        let paused = compute_hud_buttons(false, true, true);
        assert_eq!(paused[1].label, "恢复");
        assert_eq!(paused[3].label, "解除");

        let collapsed = compute_hud_buttons(true, false, false);
        assert_eq!(collapsed.len(), 1);
        assert_eq!(collapsed[0].label, "展开");
    }
}

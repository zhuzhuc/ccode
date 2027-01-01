//! MC-13: Windows multi-cursor transparent click-through desktop overlay pool.
//!
//! Renders per-worker colored pointer + label capsule windows using Win32
//! `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`
//! and `UpdateLayeredWindow`, so multiple parallel cursor workers are clearly visible
//! on screen without ever stealing focus or intercepting physical mouse clicks.

use std::collections::{HashMap, HashSet};
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;
use std::sync::Once;
use std::time::Instant;

use serde::Deserialize;
use windows_sys::Win32::Foundation::{COLORREF, HWND, LPARAM, LRESULT, POINT, RECT, SIZE, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{
    CreateCompatibleDC, CreateDIBSection, CreateFontW, DeleteDC, DeleteObject, DrawTextW, GetDC,
    ReleaseDC, SelectObject, SetBkMode, SetTextColor, AC_SRC_ALPHA, AC_SRC_OVER, BITMAPINFO,
    BITMAPINFOHEADER, BI_RGB, BLENDFUNCTION, CLIP_DEFAULT_PRECIS, DEFAULT_CHARSET, DEFAULT_PITCH,
    DIB_RGB_COLORS, DT_END_ELLIPSIS, DT_LEFT, DT_SINGLELINE, DT_VCENTER, FF_SWISS, FW_SEMIBOLD,
    OUT_DEFAULT_PRECIS, TRANSPARENT,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, RegisterClassExW, SetWindowPos, ShowWindow,
    UpdateLayeredWindow, HWND_TOPMOST, SWP_NOACTIVATE, SWP_NOSIZE, SWP_SHOWWINDOW,
    SW_SHOWNOACTIVATE, ULW_ALPHA, WM_NCHITTEST, WNDCLASSEXW, WS_EX_LAYERED, WS_EX_NOACTIVATE,
    WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT, WS_POPUP,
};

const OVERLAY_W: i32 = 176;
const TIP: i32 = 14;
const OVERLAY_H: i32 = 34;
const HTTRANSPARENT: LRESULT = -1;
const MAX_CLUSTER_CURSORS: usize = 12;

static REGISTER_CLASS: Once = Once::new();

#[derive(Clone, Debug, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ClusterCursorItem {
    #[serde(default)]
    pub worker_id: String,
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub color: String,
    #[serde(default)]
    pub action: String,
    #[serde(default)]
    pub x: f64,
    #[serde(default)]
    pub y: f64,
}

/// Animate the marker only. No cursor warping or synthetic OS input here.
pub struct ChatCursor {
    overlay: ClusterCursorOverlayManager,
    current: Option<(f64, f64)>,
    motion: Option<(Instant, (f64, f64), ClusterCursorItem)>,
}

impl ChatCursor {
    pub fn new() -> Self {
        Self {
            overlay: ClusterCursorOverlayManager::new(),
            current: None,
            motion: None,
        }
    }

    pub fn shutdown(&mut self) {
        self.motion = None;
        self.current = None;
        self.overlay.shutdown();
    }

    fn draw(&mut self, frame: &ClusterCursorItem) {
        self.current = Some((frame.x, frame.y));
        self.overlay.update(std::slice::from_ref(frame));
    }

    pub fn update(&mut self, item: Option<ClusterCursorItem>, animate: bool) {
        let Some(item) = item.filter(|i| i.x.is_finite() && i.y.is_finite()) else {
            self.shutdown();
            return;
        };
        self.motion = None;
        if let Some(from) = self.current {
            if animate && (item.x - from.0).hypot(item.y - from.1) > 4.0 {
                self.motion = Some((Instant::now(), from, item));
                return;
            }
        }
        self.draw(&item);
    }

    pub fn tick(&mut self, now: Instant) -> bool {
        let Some((start, from, target)) = self.motion.as_ref() else {
            return false;
        };
        let progress = now.duration_since(*start).as_secs_f64() / 0.18;
        let mut frame = target.clone();
        if progress < 1.0 {
            let t = 1.0 - (1.0 - progress).powi(3);
            frame.x = from.0 + (frame.x - from.0) * t;
            frame.y = from.1 + (frame.y - from.1) * t;
            frame.action = "move".into();
            frame.label = "Ccode".into();
        } else {
            self.motion = None;
        }
        self.draw(&frame);
        self.motion.is_some()
    }
}

struct OverlayEntry {
    hwnd: HWND,
    meta_key: String,
}

pub struct ClusterCursorOverlayManager {
    entries: HashMap<String, OverlayEntry>,
}

impl ClusterCursorOverlayManager {
    pub fn new() -> Self {
        Self {
            entries: HashMap::new(),
        }
    }

    pub fn update(&mut self, items: &[ClusterCursorItem]) {
        if items.is_empty() {
            self.shutdown();
            return;
        }
        ensure_overlay_class_registered();

        let mut alive = HashSet::new();
        for (idx, item) in items.iter().take(MAX_CLUSTER_CURSORS).enumerate() {
            let wid = item.worker_id.trim();
            if wid.is_empty() || !item.x.is_finite() || !item.y.is_finite() {
                continue;
            }
            alive.insert(wid.to_string());
            let pos_x = item.x.round() as i32 - TIP;
            let pos_y = item.y.round() as i32 - TIP;
            let badge_text = compact_badge_text(&item.label, idx + 1);
            let rgb = parse_hex_rgb(&item.color);
            let clicking = matches!(
                item.action.as_str(),
                "click" | "visual_click" | "click_point" | "double_click" | "right_click"
            );
            let meta_key = format!("{badge_text}|{:02x}{:02x}{:02x}|{clicking}", rgb.0, rgb.1, rgb.2);

            let needs_redraw = match self.entries.get(wid) {
                Some(entry) => entry.meta_key != meta_key,
                None => true,
            };

            let hwnd = if let Some(entry) = self.entries.get_mut(wid) {
                entry.meta_key = meta_key;
                entry.hwnd
            } else {
                let created = create_overlay_hwnd(pos_x, pos_y);
                if created.is_null() {
                    continue;
                }
                self.entries.insert(
                    wid.to_string(),
                    OverlayEntry {
                        hwnd: created,
                        meta_key,
                    },
                );
                created
            };

            if needs_redraw {
                let mut bgra = render_cursor_badge_bgra(OVERLAY_W, OVERLAY_H, rgb, &badge_text, clicking);
                if !badge_text.is_ascii() {
                    composite_unicode_label_into_bgra(&mut bgra, OVERLAY_W, OVERLAY_H, &badge_text);
                }
                apply_layered_surface(hwnd, pos_x, pos_y, OVERLAY_W, OVERLAY_H, &bgra);
            } else {
                unsafe {
                    SetWindowPos(
                        hwnd,
                        HWND_TOPMOST,
                        pos_x,
                        pos_y,
                        0,
                        0,
                        SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                    );
                }
            }
        }

        let stale: Vec<String> = self
            .entries
            .keys()
            .filter(|k| !alive.contains(*k))
            .cloned()
            .collect();
        for key in stale {
            if let Some(entry) = self.entries.remove(&key) {
                unsafe {
                    if !entry.hwnd.is_null() {
                        DestroyWindow(entry.hwnd);
                    }
                }
            }
        }
    }

    pub fn shutdown(&mut self) {
        for (_, entry) in self.entries.drain() {
            unsafe {
                if !entry.hwnd.is_null() {
                    DestroyWindow(entry.hwnd);
                }
            }
        }
    }
}

impl Drop for ClusterCursorOverlayManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn to_wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(Some(0)).collect()
}

unsafe extern "system" fn overlay_wnd_proc(
    hwnd: HWND,
    msg: u32,
    wparam: WPARAM,
    lparam: LPARAM,
) -> LRESULT {
    if msg == WM_NCHITTEST {
        return HTTRANSPARENT;
    }
    DefWindowProcW(hwnd, msg, wparam, lparam)
}

fn ensure_overlay_class_registered() {
    REGISTER_CLASS.call_once(|| unsafe {
        let class_name = to_wide("CCodeClusterCursorOverlay");
        let hinst = GetModuleHandleW(std::ptr::null());
        let wc = WNDCLASSEXW {
            cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
            style: 0,
            lpfnWndProc: Some(overlay_wnd_proc),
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

fn create_overlay_hwnd(x: i32, y: i32) -> HWND {
    unsafe {
        let class_name = to_wide("CCodeClusterCursorOverlay");
        let hinst = GetModuleHandleW(std::ptr::null());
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
            x,
            y,
            OVERLAY_W,
            OVERLAY_H,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
            hinst,
            std::ptr::null(),
        );
        if !hwnd.is_null() {
            ShowWindow(hwnd, SW_SHOWNOACTIVATE);
        }
        hwnd
    }
}

fn apply_layered_surface(hwnd: HWND, x: i32, y: i32, w: i32, h: i32, bgra: &[u8]) {
    if hwnd.is_null() || bgra.len() < (w * h * 4) as usize {
        return;
    }
    unsafe {
        let screen_dc = GetDC(std::ptr::null_mut());
        if screen_dc.is_null() {
            return;
        }
        let mem_dc = CreateCompatibleDC(screen_dc);
        if mem_dc.is_null() {
            ReleaseDC(std::ptr::null_mut(), screen_dc);
            return;
        }
        let bmi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: w,
                biHeight: -h, // top-down DIB
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                biSizeImage: 0,
                biXPelsPerMeter: 0,
                biYPelsPerMeter: 0,
                biClrUsed: 0,
                biClrImportant: 0,
            },
            bmiColors: [std::mem::zeroed(); 1],
        };
        let mut bits: *mut std::ffi::c_void = std::ptr::null_mut();
        let dib = CreateDIBSection(mem_dc, &bmi, DIB_RGB_COLORS, &mut bits, std::ptr::null_mut(), 0);
        if !dib.is_null() && !bits.is_null() {
            std::ptr::copy_nonoverlapping(bgra.as_ptr(), bits as *mut u8, (w * h * 4) as usize);
            let old = SelectObject(mem_dc, dib as _);
            let dst_pt = POINT { x, y };
            let src_pt = POINT { x: 0, y: 0 };
            let size = SIZE { cx: w, cy: h };
            let blend = BLENDFUNCTION {
                BlendOp: AC_SRC_OVER as u8,
                BlendFlags: 0,
                SourceConstantAlpha: 255,
                AlphaFormat: AC_SRC_ALPHA as u8,
            };
            UpdateLayeredWindow(
                hwnd,
                screen_dc,
                &dst_pt,
                &size,
                mem_dc,
                &src_pt,
                0 as COLORREF,
                &blend,
                ULW_ALPHA,
            );
            ShowWindow(hwnd, SW_SHOWNOACTIVATE);
            SelectObject(mem_dc, old);
            DeleteObject(dib as _);
        }
        DeleteDC(mem_dc);
        ReleaseDC(std::ptr::null_mut(), screen_dc);
    }
}

pub fn parse_hex_rgb(hex: &str) -> (u8, u8, u8) {
    let clean = hex.trim().trim_start_matches('#');
    if clean.len() == 6 {
        if let Ok(val) = u32::from_str_radix(clean, 16) {
            return (
                ((val >> 16) & 0xFF) as u8,
                ((val >> 8) & 0xFF) as u8,
                (val & 0xFF) as u8,
            );
        }
    }
    (0x3B, 0x82, 0xF6)
}

pub fn compact_badge_text(label: &str, ordinal: usize) -> String {
    let cleaned: String = label
        .chars()
        .filter(|c| !c.is_control())
        .collect();
    let trimmed = cleaned.trim();
    if trimmed.is_empty() {
        format!("C#{ordinal}")
    } else {
        // Respect visual column width so CJK characters fit cleanly inside the capsule pill
        let mut out = String::new();
        let mut units = 0usize;
        for ch in trimmed.chars() {
            let w = if ch.is_ascii() { 1 } else { 2 };
            if units + w > 16 {
                break;
            }
            out.push(ch);
            units += w;
        }
        if out.trim().is_empty() {
            format!("C#{ordinal}")
        } else {
            out
        }
    }
}

fn composite_unicode_label_into_bgra(bgra: &mut [u8], w: i32, h: i32, text: &str) {
    if bgra.len() < (w * h * 4) as usize || text.is_empty() {
        return;
    }
    unsafe {
        let screen_dc = GetDC(std::ptr::null_mut());
        if screen_dc.is_null() {
            return;
        }
        let mem_dc = CreateCompatibleDC(screen_dc);
        if mem_dc.is_null() {
            ReleaseDC(std::ptr::null_mut(), screen_dc);
            return;
        }
        let bmi = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: w,
                biHeight: -h,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                biSizeImage: 0,
                biXPelsPerMeter: 0,
                biYPelsPerMeter: 0,
                biClrUsed: 0,
                biClrImportant: 0,
            },
            bmiColors: [std::mem::zeroed(); 1],
        };
        let mut bits: *mut std::ffi::c_void = std::ptr::null_mut();
        let dib = CreateDIBSection(mem_dc, &bmi, DIB_RGB_COLORS, &mut bits, std::ptr::null_mut(), 0);
        if !dib.is_null() && !bits.is_null() {
            std::ptr::write_bytes(bits as *mut u8, 0, (w * h * 4) as usize);
            let old_bmp = SelectObject(mem_dc, dib as _);
            let face = to_wide("Microsoft YaHei UI");
            let font = CreateFontW(
                -12,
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
                4, // ANTIALIASED_QUALITY
                (DEFAULT_PITCH | FF_SWISS) as u32,
                face.as_ptr(),
            );
            let old_font = SelectObject(mem_dc, font as _);
            SetBkMode(mem_dc, TRANSPARENT as i32);
            SetTextColor(mem_dc, 0x00FF_FFFF);
            let mut wide = to_wide(text);
            let mut rc = RECT {
                left: 40,
                top: 7,
                right: w - 8,
                bottom: 27,
            };
            DrawTextW(
                mem_dc,
                wide.as_mut_ptr(),
                (wide.len().saturating_sub(1)) as i32,
                &mut rc,
                DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS,
            );
            let mask_slice = std::slice::from_raw_parts(bits as *const u8, (w * h * 4) as usize);
            for py in 7..27.min(h) {
                for px in 28..(w - 6) {
                    let idx = ((py * w + px) * 4) as usize;
                    let luma = mask_slice[idx].max(mask_slice[idx + 1]).max(mask_slice[idx + 2]);
                    if luma > 0 {
                        blend_pixel(bgra, w, h, px, py, 255, 255, 255, luma);
                    }
                }
            }
            SelectObject(mem_dc, old_font);
            SelectObject(mem_dc, old_bmp);
            DeleteObject(font as _);
            DeleteObject(dib as _);
        }
        DeleteDC(mem_dc);
        ReleaseDC(std::ptr::null_mut(), screen_dc);
    }
}

fn blend_pixel(buf: &mut [u8], w: i32, h: i32, x: i32, y: i32, r: u8, g: u8, b: u8, a: u8) {
    if x < 0 || y < 0 || x >= w || y >= h || a == 0 {
        return;
    }
    let idx = ((y * w + x) * 4) as usize;
    let af = a as f32 / 255.0;
    let inv = 1.0 - af;
    let dst_b = buf[idx] as f32;
    let dst_g = buf[idx + 1] as f32;
    let dst_r = buf[idx + 2] as f32;
    let dst_a = buf[idx + 3] as f32;

    buf[idx] = (b as f32 * af + dst_b * inv).clamp(0.0, 255.0) as u8;
    buf[idx + 1] = (g as f32 * af + dst_g * inv).clamp(0.0, 255.0) as u8;
    buf[idx + 2] = (r as f32 * af + dst_r * inv).clamp(0.0, 255.0) as u8;
    buf[idx + 3] = (a as f32 + dst_a * inv).clamp(0.0, 255.0) as u8;
}

/// Render a premultiplied BGRA bitmap with a colored pointer, optional click ring, and capsule badge.
pub fn render_cursor_badge_bgra(
    w: i32,
    h: i32,
    rgb: (u8, u8, u8),
    text: &str,
    clicking: bool,
) -> Vec<u8> {
    let mut buf = vec![0u8; (w * h * 4) as usize];
    let (r, g, b) = rgb;

    // 1. Optional click halo centered on the hotspot, with room for the entire ring
    if clicking {
        for py in 0..=2 * TIP {
            for px in 0..=2 * TIP {
                let dx = (px - TIP) as f32;
                let dy = (py - TIP) as f32;
                let dist = (dx * dx + dy * dy).sqrt();
                if (dist - 11.0).abs() <= 1.4 {
                    blend_pixel(&mut buf, w, h, px, py, r, g, b, 215);
                }
            }
        }
    }

    // 2. Crisp pointer triangle with white rim
    for row in 0..16 {
        let max_col = ((row as f32) * 0.72).ceil() as i32;
        for col in 0..=max_col {
            let on_edge = col == 0 || col == max_col || row == 15;
            if on_edge {
                blend_pixel(&mut buf, w, h, TIP + col, TIP + row, 255, 255, 255, 255);
            } else {
                blend_pixel(&mut buf, w, h, TIP + col, TIP + row, r, g, b, 250);
            }
        }
    }

    // 3. Rounded capsule pill for worker label
    let pill_x0 = 32;
    let pill_y0 = 7;
    let pill_h = 20;
    let visual_units: i32 = text
        .chars()
        .map(|c| if c.is_ascii() { 1 } else { 2 })
        .sum::<i32>()
        .clamp(2, 16);
    let pill_w = (visual_units * 6 + 18).min(w - pill_x0 - 4);
    let radius = pill_h as f32 / 2.0;

    for py in pill_y0..(pill_y0 + pill_h) {
        for px in pill_x0..(pill_x0 + pill_w) {
            let lx = (px - pill_x0) as f32 + 0.5;
            let ly = (py - pill_y0) as f32 + 0.5;
            let cx = lx.clamp(radius, pill_w as f32 - radius);
            let cy = radius;
            let d = ((lx - cx).powi(2) + (ly - cy).powi(2)).sqrt();
            if d <= radius {
                if d >= radius - 1.2 {
                    blend_pixel(&mut buf, w, h, px, py, 255, 255, 255, 130);
                } else {
                    blend_pixel(&mut buf, w, h, px, py, r, g, b, 236);
                }
            }
        }
    }

    // 4. Compact crisp white 5x7 ASCII glyph text inside the pill (non-ASCII labels are composited via GDI DrawTextW)
    if text.is_ascii() {
        let mut cx = pill_x0 + 8;
        let cy = pill_y0 + 7;
        for ch in text.chars().take(16) {
            if cx + 5 >= pill_x0 + pill_w - 4 {
                break;
            }
            draw_glyph_5x7(&mut buf, w, h, cx, cy, ch);
            cx += 6;
        }
    }

    buf
}

fn draw_glyph_5x7(buf: &mut [u8], w: i32, h: i32, ox: i32, oy: i32, ch: char) {
    let rows = glyph_rows(ch.to_ascii_uppercase());
    for (ry, bits) in rows.iter().enumerate() {
        for rx in 0..5 {
            if (bits >> (4 - rx)) & 1 == 1 {
                blend_pixel(buf, w, h, ox + rx, oy + ry as i32, 255, 255, 255, 255);
            }
        }
    }
}

fn glyph_rows(ch: char) -> [u8; 7] {
    match ch {
        '#' => [0x0A, 0x1F, 0x0A, 0x0A, 0x1F, 0x0A, 0x00],
        '-' => [0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00],
        '.' => [0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C],
        '0' => [0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E],
        '1' => [0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E],
        '2' => [0x0E, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1F],
        '3' => [0x1E, 0x01, 0x01, 0x0E, 0x01, 0x01, 0x1E],
        '4' => [0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02],
        '5' => [0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E],
        '6' => [0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E],
        '7' => [0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08],
        '8' => [0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E],
        '9' => [0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C],
        'A' => [0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
        'B' => [0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E],
        'C' => [0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E],
        'D' => [0x1E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1E],
        'E' => [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F],
        'F' => [0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10],
        'G' => [0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F],
        'H' => [0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11],
        'I' => [0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E],
        'J' => [0x07, 0x02, 0x02, 0x02, 0x12, 0x12, 0x0C],
        'K' => [0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11],
        'L' => [0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F],
        'M' => [0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11],
        'N' => [0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11],
        'O' => [0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
        'P' => [0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10],
        'Q' => [0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D],
        'R' => [0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11],
        'S' => [0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E],
        'T' => [0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04],
        'U' => [0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E],
        'V' => [0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04],
        'W' => [0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11],
        'X' => [0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11],
        'Y' => [0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04],
        'Z' => [0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F],
        _ => [0x00; 7],
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[ignore = "shows a click-through pointer on an interactive Windows desktop"]
    fn live_chat_pointer_moves_and_clears() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{GetWindowRect, IsWindowVisible, IsWindow};
        let mut cursor = ChatCursor::new();
        let mut item = ClusterCursorItem {
            worker_id: "chat".into(),
            label: "Ccode".into(),
            color: "#3454DB".into(),
            action: "move".into(),
            x: 360.0,
            y: 240.0,
        };
        cursor.update(Some(item.clone()), false);
        let hwnd = cursor.overlay.entries["chat"].hwnd;
        let position = || unsafe {
            let mut r: RECT = std::mem::zeroed();
            assert_ne!(IsWindowVisible(hwnd), 0);
            assert_ne!(GetWindowRect(hwnd, &mut r), 0);
            (r.left + TIP, r.top + TIP)
        };
        assert_eq!(position(), (360, 240));
        item.x = 720.0;
        item.y = 510.0;
        item.action = "click".into();
        item.label = "Click".into();
        cursor.update(Some(item), true);
        let mut frames = 0;
        while cursor.tick(Instant::now()) {
            let (x, y) = position();
            if x > 360 && x < 720 && y > 240 && y < 510 {
                frames += 1;
            }
            std::thread::sleep(std::time::Duration::from_millis(16));
        }
        assert!(frames > 1);
        assert_eq!(position(), (720, 510));
        assert!(cursor.overlay.entries["chat"].meta_key.ends_with("|true"));
        println!("visible intermediate frames: {frames}");
        std::thread::sleep(std::time::Duration::from_millis(400));
        cursor.shutdown();
        assert_eq!(unsafe { IsWindow(hwnd) }, 0);
    }

    #[test]
    #[ignore = "shows three click-through pointers on an interactive Windows desktop"]
    fn live_cluster_moves_clicks_and_retires_independently() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{GetWindowRect, IsWindow, IsWindowVisible};
        let mut overlay = ClusterCursorOverlayManager::new();
        let mut items: Vec<_> = ["#3454DB", "#10B981", "#CA5380"]
            .iter()
            .enumerate()
            .map(|(i, color)| ClusterCursorItem {
                worker_id: format!("worker-{i}"),
                label: format!("Test {}", i + 1),
                color: color.to_string(),
                action: "move".into(),
                x: 220.0 + 180.0 * i as f64,
                y: 240.0,
            })
            .collect();
        overlay.update(&items);
        let handles: Vec<_> = items.iter().map(|it| overlay.entries[&it.worker_id].hwnd).collect();
        assert_eq!(handles.iter().collect::<std::collections::HashSet<_>>().len(), 3);
        for frame in 1..=24 {
            for (i, it) in items.iter_mut().enumerate() {
                it.y += (i + 1) as f64 * 3.0;
                if frame == 24 {
                    it.action = ["click", "double_click", "right_click"][i].into();
                }
            }
            overlay.update(&items);
            for (it, &hwnd) in items.iter().zip(&handles) {
                let entry = &overlay.entries[&it.worker_id];
                assert_eq!(entry.hwnd, hwnd);
                assert_eq!(entry.meta_key.ends_with("|true"), frame == 24);
                unsafe {
                    let mut r: RECT = std::mem::zeroed();
                    assert_ne!(IsWindowVisible(hwnd), 0);
                    assert_ne!(GetWindowRect(hwnd, &mut r), 0);
                    assert_eq!((r.left + TIP, r.top + TIP), (it.x as i32, it.y as i32));
                }
            }
            std::thread::sleep(std::time::Duration::from_millis(16));
        }
        std::thread::sleep(std::time::Duration::from_millis(350));
        overlay.update(&items[1..]);
        assert_eq!(unsafe { IsWindow(handles[0]) }, 0);
        assert_eq!(overlay.entries.len(), 2);
        overlay.shutdown();
        assert!(handles.iter().all(|&h| unsafe { IsWindow(h) } == 0));
    }

    #[test]
    fn parses_hex_rgb_with_fallback() {
        assert_eq!(parse_hex_rgb("#10b981"), (0x10, 0xB9, 0x81));
        assert_eq!(parse_hex_rgb("invalid"), (0x3B, 0x82, 0xF6));
    }

    #[test]
    fn renders_premultiplied_cursor_overlay_with_transparent_corners() {
        let buf = render_cursor_badge_bgra(OVERLAY_W, OVERLAY_H, (0x3B, 0x82, 0xF6), "C#1", true);
        assert_eq!(buf.len(), (OVERLAY_W * OVERLAY_H * 4) as usize);
        // Bottom-right corner remains fully transparent
        let corner = ((OVERLAY_H - 1) * OVERLAY_W + (OVERLAY_W - 1)) as usize * 4;
        assert_eq!(buf[corner + 3], 0);
        // Arrow tip is opaque white
        let tip = (TIP * OVERLAY_W + TIP) as usize * 4;
        assert_eq!(buf[tip + 3], 255);
        for (x, y) in [(TIP - 11, TIP), (TIP + 11, TIP), (TIP, TIP - 11)] {
            assert_ne!(buf[((y * OVERLAY_W + x) * 4 + 3) as usize], 0);
        }
    }

    #[test]
    fn preserves_cjk_unicode_labels_with_safe_fallback() {
        assert_eq!(compact_badge_text("记事本", 1), "记事本");
        assert_eq!(compact_badge_text("微信 #2", 2), "微信 #2");
        assert_eq!(compact_badge_text("   \n\t  ", 3), "C#3");
        // Long Chinese title truncates safely by visual width without stripping CJK
        let long = compact_badge_text("企业微信会议日程窗口标题很长", 4);
        assert!(!long.is_empty() && long.starts_with("企业微信"));
        let buf = render_cursor_badge_bgra(OVERLAY_W, OVERLAY_H, (0x10, 0xB9, 0x81), "记事本", false);
        assert_eq!(buf.len(), (OVERLAY_W * OVERLAY_H * 4) as usize);
    }
}

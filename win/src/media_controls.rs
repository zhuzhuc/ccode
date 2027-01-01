//! Bounded, read-only UIA3 probe for player windows whose transport bar is
//! invisible to the managed automation client. Runs outside the UI thread.
use windows::core::Result;
use windows::Win32::Foundation::HWND;
use windows::Win32::System::Com::{
    CoCreateInstance, CoInitializeEx, CoUninitialize, CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED,
};
use windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, TreeScope_Descendants, UIA_ButtonControlTypeId,
};

fn inspect(hwnd: usize, pid: i32) -> Result<Vec<serde_json::Value>> {
    let mut rows = Vec::new();
    unsafe {
        let client: IUIAutomation = CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER)?;
        let root = client.ElementFromHandle(HWND(hwnd as _))?;
        if root.CurrentProcessId()? != pid {
            return Ok(rows);
        }
        let frame = root.CurrentBoundingRectangle()?;
        let elements = root.FindAll(TreeScope_Descendants, &client.CreateTrueCondition()?)?;
        for i in 0..elements.Length()?.min(2048) {
            let Ok(el) = elements.GetElement(i) else {
                continue;
            };
            if el.CurrentControlType().ok() != Some(UIA_ButtonControlTypeId)
                || el.CurrentIsPassword()?.as_bool()
                || el.CurrentIsOffscreen()?.as_bool()
                || !el.CurrentIsEnabled()?.as_bool()
            {
                continue;
            }
            let name = el.CurrentName()?.to_string();
            if !matches!(
                name.as_str(),
                "播放" | "暂停" | "上一首" | "下一首" | "Play" | "Pause" | "Next" | "Previous"
            ) {
                continue;
            }
            let r = el.CurrentBoundingRectangle()?;
            if r.right <= r.left || r.bottom <= r.top {
                continue;
            }
            rows.push(serde_json::json!({
                "control_id": format!("transport-{}-{}", r.left, r.top),
                "role": "ControlType.Button", "name": name,
                "frame": [frame.left, frame.top, frame.right-frame.left, frame.bottom-frame.top],
                "x": r.left, "y": r.top, "width": r.right-r.left, "height":r.bottom-r.top
            }));
        }
    }
    Ok(rows)
}

pub fn run(args: &[String]) {
    let [handle, process] = args else { return };
    let (Ok(hwnd), Ok(pid)) = (handle.parse::<usize>(), process.parse::<i32>()) else {
        return;
    };
    if hwnd == 0 || pid <= 0 {
        return;
    }
    unsafe {
        use windows_sys::Win32::UI::HiDpi::{
            SetThreadDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,
        };
        // This helper exits before Tao initializes the main window's DPI context.
        SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        if CoInitializeEx(None, COINIT_MULTITHREADED).is_err() {
            return;
        }
        let rows = inspect(hwnd, pid).unwrap_or_default();
        CoUninitialize();
        println!("{}", serde_json::Value::Array(rows));
    }
}

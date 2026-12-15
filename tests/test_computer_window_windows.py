"""Opt-in native integration check. Only the test's own non-activating window is read."""
import asyncio
import os
import threading

import pytest


@pytest.mark.skipif(os.name != "nt" or os.getenv("CCODE_TEST_WINDOW") != "1",
                    reason="requires an interactive Windows test desktop")
def test_native_preview_and_readback(tmp_path):
    import ctypes
    import ctypes.wintypes as wt
    from ccode.api_models import ChatRequest
    from ccode.computer_use import ComputerUseController
    from ccode.computer_use.agent_loop import DesktopRun

    ui = ctypes.WinDLL("user32", use_last_error=True)
    create = ui.CreateWindowExW
    create.restype = wt.HWND
    create.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                       ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    ready = threading.Event()
    handles = []

    def show_fixture():
        # A non-activating window with a single native edit field. No keystrokes or mouse input.
        hwnd = create(0x08000080, "STATIC", "ccode preview test", 0x00C00000,
                      50, 50, 360, 140, None, None, None, None)
        edit = create(0, "EDIT", "ccode sample", 0x50800000, 12, 12, 240, 32, hwnd, None, None, None)
        create(0, "EDIT", "dummy masked", 0x50800020, 12, 52, 240, 32, hwnd, None, None, None)
        handles.extend([hwnd, edit])
        ui.ShowWindow(wt.HWND(hwnd), 4)
        ready.set()
        msg = wt.MSG()
        while ui.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            ui.TranslateMessage(ctypes.byref(msg))
            ui.DispatchMessageW(ctypes.byref(msg))
        ui.DestroyWindow(wt.HWND(hwnd))

    thread = threading.Thread(target=show_fixture, daemon=True)
    thread.start()
    assert ready.wait(5)
    hwnd, edit = handles
    ctrl = ComputerUseController(base_dir=tmp_path)
    try:
        assert hwnd and edit
        ctrl.authorize_window("fixture", hwnd=hwnd, capture_initial_preview=False)
        req = ChatRequest(conversation_id="fixture", message="截图", sandbox_mode="computer_use")
        run = DesktopRun(ctrl, req, lambda *_: None)
        assert "未发送" in asyncio.run(run.run("preview"))
        preview = ctrl.screenshots.latest("fixture")
        assert preview.hwnd == hwnd and preview.width > 100 and preview.height > 50
        controls = ctrl.adapter.inspect_controls(hwnd)
        assert any(c.value == "ccode sample" and "ccode sample" not in c.name for c in controls), controls
        assert any(c.sensitive for c in controls) and "dummy masked" not in str(controls)
        assert preview.redacted_regions >= 1
        # Change only the test-owned field through its explicit HWND and confirm native UIA reads it.
        assert ui.SetWindowTextW(wt.HWND(edit), "ccode updated")
        assert any(c.value == "ccode updated" for c in ctrl.adapter.inspect_controls(hwnd))
        ctrl.takeover("fixture")
        assert "接管" in asyncio.run(DesktopRun(ctrl, req, lambda *_: None).run("preview"))
    finally:
        ctrl.stop("fixture")
        ui.PostThreadMessageW(thread.native_id, 0x0012, 0, 0)
        thread.join(3)

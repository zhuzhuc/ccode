"""Acceptance test suite for v0.1.3 (Roadmap Stage 3: Computer Use C01-C20)."""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import fitz
import httpx
import pytest

import ccode
import ccode.web as web
from ccode.computer_use import (
    AppInfo,
    ComputerUseController,
    DisplayInfo,
    OCRBlock,
    SystemDesktopAdapter,
    UIControl,
    WindowInfo,
    classify_action_risk,
    find_display_for_point,
    logical_to_physical,
    physical_to_logical,
    screen_to_window_relative,
    window_relative_to_screen,
)
from ccode.sandbox import SandboxManager


def test_screenshot_polling_during_registration_and_wipe(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from ccode.computer_use.adapter import PrivacyScreenshotManager

    image = tmp_path / "synthetic.png"
    with fitz.open() as pdf:
        pdf.new_page(width=40, height=40).get_pixmap().save(str(image))
    cache = PrivacyScreenshotManager(tmp_path / "shots", max_retained=4)

    def add(cid):
        return cache.register(conversation_id=cid, hwnd=1, app="fixture", png_path=image)

    first = add("a")
    other = add("b")
    original = Path.is_file
    with ThreadPoolExecutor(1) as pool:
        def interleave(path):
            # Mutate the cache on a separate thread every time polling performs I/O.
            if threading.current_thread() is threading.main_thread() and path == first.path:
                pool.submit(add, "a").result(timeout=3)
            return original(path)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "is_file", interleave)
            current = cache.latest("a")
        assert current and current.shot_id != first.shot_id
        assert cache.count() == 3 and cache.get(first.shot_id) is first
        assert cache.latest("b") is other

        def remove_during_read(path):
            if threading.current_thread() is threading.main_thread() and path == current.path:
                pool.submit(cache.wipe_conversation, "a").result(timeout=3)
            return original(path)

        monkeypatch.setattr(Path, "is_file", remove_during_read)
        assert cache.latest("a") is None
        assert cache.count("a") == 0 and cache.get(other.shot_id) is other
        assert cache.wipe_all() == 1


def _run(coro):
    return asyncio.run(coro)


def _make_sample_png(path: Path, width: int = 320, height: int = 200) -> Path:
    doc = fitz.open()
    try:
        page = doc.new_page(width=width, height=height)
        page.draw_rect(fitz.Rect(0, 0, width, height), color=(1, 1, 1), fill=(1, 1, 1))
        page.insert_text((20, 40), "Public Header", fontsize=14, color=(0, 0, 0))
        page.insert_text((20, 100), "Password: secret-value", fontsize=14, color=(0, 0, 0))
        pix = page.get_pixmap(dpi=72)
        path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(path))
    finally:
        doc.close()
    return path


class FakeDesktopAdapter:
    """Deterministic desktop harness for testing C01-C20 including focus loss, window close, and user preemption."""

    def __init__(self) -> None:
        self.displays = [
            DisplayInfo("d1", "Built-in Retina", 0.0, 0.0, 1440.0, 900.0, 2.0, True),
            DisplayInfo("d2", "External 4K", -1920.0, 0.0, 1920.0, 1080.0, 1.5, False),
        ]
        self.apps = [
            AppInfo("TextEdit", 1001, "com.apple.TextEdit", active=True),
            AppInfo("Safari", 1002, "com.apple.Safari", active=False),
        ]
        self.windows = [
            WindowInfo(101, 1001, "TextEdit", "Draft.txt", 100.0, 100.0, 640.0, 400.0, active=True),
            WindowInfo(202, 1002, "Safari", "Docs Portal", 200.0, 120.0, 900.0, 600.0, active=False),
        ]
        self.controls: dict[int, list[UIControl]] = {
            101: [
                UIControl("btn-save", "AXButton", "Save", value="", x=140, y=140, width=80, height=30, focused=False, enabled=True),
                UIControl("txt-note", "AXTextField", "Notes", value="hello", x=140, y=200, width=220, height=30, focused=True, enabled=True),
                UIControl("txt-pass", "AXSecureTextField", "Password", value="s3cr3t", x=140, y=250, width=220, height=30, focused=False, enabled=True, sensitive=True),
                UIControl("scroll-main", "AXScrollArea", "Document", x=110, y=110, width=600, height=360, scrollable=True, scroll_y=0.0, scroll_max_y=1200.0),
            ],
            202: [
                UIControl("web-btn", "AXButton", "Export Report", x=240, y=180, width=120, height=32, enabled=True),
                UIControl("web-text", "AXStaticText", "Summary", value="Q4 Revenue +18%", x=240, y=230, width=300, height=24),
                UIControl("web-otp", "AXTextField", "Verification Code", value="123456", x=240, y=270, width=120, height=24, sensitive=True),
            ],
        }
        self.click_calls: list[tuple[float, float]] = []
        self.type_calls: list[str] = []
        self.scroll_calls: list[int] = []
        self.drag_calls: list[tuple[float, float, float, float]] = []

    def platform_capabilities(self):
        return {"platform": "mock", "c01_apps": "mock", "c02_windows": "mock", "c03_capture": "mock", "c04_controls": "mock", "c05_ocr": "mock", "c06_displays": "mock"}

    def system_permissions(self):
        return {"platform": "mock", "accessibility": True, "screen_recording": True}

    def list_displays(self):
        return list(self.displays)

    def list_apps(self):
        return list(self.apps)

    def list_windows(self, query: str = ""):
        q = (query or "").strip().lower()
        return [w for w in self.windows if not q or q in w.app.lower() or q in w.title.lower()]

    def focus_window(self, hwnd: int) -> bool:
        found = False
        for w in self.windows:
            w.active = (w.hwnd == hwnd)
            if w.active:
                found = True
        return found

    def capture_window(self, hwnd: int, dest_dir: Path) -> Path:
        return _make_sample_png(dest_dir / f"raw_{hwnd}_{time.time_ns()}.png", width=640, height=400)

    def inspect_controls(self, hwnd: int):
        return [UIControl(**{k: getattr(c, k) for k in UIControl.__slots__}) for c in self.controls.get(hwnd, [])]

    def ocr_image(self, image_path: Path):
        return [
            OCRBlock("Public Header", 0.99, 20, 24, 140, 22, sensitive=False),
            OCRBlock("Password: secret-value", 0.98, 20, 84, 210, 24, sensitive=True),
        ]

    def click(self, x: float, y: float, *, button: str = "left", double: bool = False) -> bool:
        self.click_calls.append((x, y))
        for ctrls in self.controls.values():
            for c in ctrls:
                if c.x <= x <= c.x + c.width and c.y <= y <= c.y + c.height:
                    c.focused = True
                    c.value = (c.value or "") + "[clicked]"
        return True

    def type_text(self, text: str) -> bool:
        self.type_calls.append(text)
        for ctrls in self.controls.values():
            for c in ctrls:
                if c.focused and not c.sensitive:
                    c.value += text
        return True

    def scroll(self, x: float, y: float, delta_y: int) -> bool:
        self.scroll_calls.append(delta_y)
        for ctrls in self.controls.values():
            for c in ctrls:
                if c.scrollable:
                    c.scroll_y = max(0.0, min(c.scroll_max_y, c.scroll_y + abs(delta_y)))
        return True

    def drag_drop(self, src_x: float, src_y: float, dst_x: float, dst_y: float) -> bool:
        self.drag_calls.append((src_x, src_y, dst_x, dst_y))
        return True


# ─── C01-C06: Discovery, Multi-Display Coordinates & C19 Privacy Redaction ───

def test_c01_to_c06_and_c19_coordinates_privacy_redaction_and_retention(tmp_path):
    # C06: Multi-display Retina (2x) and negative-origin external display (1.5x) coordinate round-trips
    d_retina = DisplayInfo("d1", "Retina", 0.0, 0.0, 1440.0, 900.0, 2.0, True)
    d_left = DisplayInfo("d2", "Left 4K", -1920.0, 0.0, 1920.0, 1080.0, 1.5, False)
    px, py = logical_to_physical(100.0, 200.0, d_retina)
    assert (px, py) == (200, 400)
    assert physical_to_logical(px, py, d_retina) == (100.0, 200.0)

    px2, py2 = logical_to_physical(-1000.0, 100.0, d_left)
    assert (px2, py2) == (1380, 150)
    assert physical_to_logical(px2, py2, d_left) == (-1000.0, 100.0)
    assert find_display_for_point(-500.0, 50.0, [d_retina, d_left]).display_id == "d2"

    win = WindowInfo(101, 1001, "TextEdit", "Draft.txt", 100.0, 100.0, 640.0, 400.0, active=True)
    sx, sy = window_relative_to_screen(50.0, 60.0, win, d_retina)
    assert (sx, sy) == (150.0, 160.0)
    assert screen_to_window_relative(sx, sy, win) == (50.0, 60.0)

    # Real SystemDesktopAdapter discovery check (C01-C06 metadata & displays)
    sys_adapter = SystemDesktopAdapter()
    caps = sys_adapter.platform_capabilities()
    assert caps["platform"] == {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
    assert len(sys_adapter.list_displays()) >= 1

    # C01-C05 + C19 Privacy masking & bounded retention
    sb = SandboxManager(tmp_path / "sb")
    sb.initialize()
    adapter = FakeDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path / "cu", sandbox=sb, adapter=adapter, max_screenshots=2, screenshot_retention_s=60.0)

    assert len(ctrl.list_apps()) == 2
    assert len(ctrl.list_windows("TextEdit")) == 1
    auth = ctrl.authorize_window("c1", hwnd=101, purpose="编辑草稿")
    assert auth["ok"] is True
    preview = auth["preview"]
    assert preview is not None
    # Sensitive control (txt-pass) + sensitive OCR line BOTH masked!
    assert preview["redacted_regions"] >= 2

    # Verify pixel at masked OCR region (30, 90) is now solid dark privacy mask (not white background!)
    rec = ctrl.screenshots.get(preview["shot_id"])
    assert rec is not None and rec.path.is_file()
    pix = fitz.Pixmap(str(rec.path))
    r, g, b = pix.pixel(30, 90)[:3]
    assert r < 40 and g < 40 and b < 40

    # C04 sensitive control value NEVER exposed
    inspected = ctrl.inspect_controls("c1")
    pass_ctrl = next(c for c in inspected if c["control_id"] == "txt-pass")
    assert pass_ctrl["sensitive"] is True
    assert pass_ctrl["value"] == "[PROTECTED]"

    # C05 sensitive OCR block redacted
    ocr_blocks = ctrl.ocr_screenshot(preview["shot_id"])
    assert any(b["sensitive"] and b["text"] == "[REDACTED]" for b in ocr_blocks)

    # C19 max_retained=2 prunes oldest screenshot automatically
    p2 = ctrl.capture_preview("c1")
    p3 = ctrl.capture_preview("c1")
    assert ctrl.screenshots.count("c1") == 2
    assert ctrl.screenshots.get(preview["shot_id"]) is None
    assert ctrl.screenshots.get(p2["shot_id"]) is not None
    assert ctrl.screenshots.get(p3["shot_id"]) is not None


# ─── C07-C10 + C16 + C20: Click, Type, Scroll, Verification & Timeline ───────

def test_c07_to_c10_c16_c20_verified_actions_and_focus_safety(tmp_path):
    sb = SandboxManager(tmp_path / "sb")
    sb.initialize()
    adapter = FakeDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path / "cu", sandbox=sb, adapter=adapter)
    cid = "c-actions"
    ctrl.authorize_window(cid, hwnd=101, purpose="测试交互")

    # C08 Click requires approval card -> approve once -> executes & verifies state change (C16)
    req1 = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"}, purpose="保存草稿")
    assert req1["approval_required"] is True
    card = req1["approval_card"]
    assert card["action"] == "click" and card["scope"] and card["purpose"] and card["data_destination"]
    ctrl.resolve_approval(card["token"], "allow_once")
    res_click = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"}, approval_token=card["token"])
    assert res_click["ok"] is True
    assert res_click["verified"] is True
    assert len(adapter.click_calls) == 1

    # C09 Type text: password/secure field MUST hand control back to user (NEVER auto-type!)
    res_pw = ctrl.execute_action(cid, action="type_text", params={"control_id": "txt-pass", "text": "hunter2"})
    assert res_pw["ok"] is False
    assert res_pw["handoff_to_user"] is True
    assert ctrl.status(cid)["session"]["state"] == "awaiting_user_auth"
    assert adapter.type_calls == []
    ctrl.resume(cid)

    # C09 Type text: unfocused target field blocked before input!
    adapter.controls[101][1].focused = False
    res_unfocused = ctrl.execute_action(cid, action="type_text", params={"control_id": "txt-note", "text": " world"})
    assert res_unfocused["ok"] is False
    assert res_unfocused["paused"] is True
    assert adapter.type_calls == []
    ctrl.resume(cid)

    # C09 Type text: focused normal field succeeds & verifies value updated (C16)
    adapter.controls[101][1].focused = True
    req_t = ctrl.execute_action(cid, action="type_text", params={"control_id": "txt-note", "text": " world"})
    assert req_t["approval_required"] is True
    ctrl.resolve_approval(req_t["approval_card"]["token"], "allow_session")
    res_type = ctrl.execute_action(cid, action="type_text", params={"control_id": "txt-note", "text": " world"}, approval_token=req_t["approval_card"]["token"])
    assert res_type["ok"] is True
    assert res_type["verified"] is True
    assert adapter.type_calls == [" world"]

    # C10 Scroll verifies visible region shift
    req_s = ctrl.execute_action(cid, action="scroll", params={"delta_y": -240})
    ctrl.resolve_approval(req_s["approval_card"]["token"], "allow_once")
    res_scroll = ctrl.execute_action(cid, action="scroll", params={"delta_y": -240}, approval_token=req_s["approval_card"]["token"])
    assert res_scroll["ok"] is True
    assert res_scroll["verified"] is True
    assert res_scroll["scroll_y"]["after"] == 240.0

    # C20 Timeline captures every step with target, timing, verification & failure reason
    tl = ctrl.timeline(cid)
    assert len(tl) >= 5
    assert all("action" in e and "target" in e and "duration_ms" in e for e in tl)


# ─── C11-C15 (P1): Drag-Drop, Browser Office, Word, Excel, PDF ───────────────

def test_c11_to_c15_drag_drop_browser_word_excel_pdf(tmp_path):
    import docx
    import openpyxl

    sb = SandboxManager(tmp_path / "sb")
    sb.initialize()
    cid = "c-office"
    sb.set_mode(cid, "office")
    sb.authorize_directory(cid, tmp_path)

    adapter = FakeDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path / "cu", sandbox=sb, adapter=adapter)

    # C11 File drag-and-drop: explicit sources + destination, boundary check, multi-file high-risk extra confirm
    f1 = tmp_path / "a.txt"
    f2 = tmp_path / "b.txt"
    f1.write_text("a", encoding="utf-8")
    f2.write_text("b", encoding="utf-8")
    ctrl.authorize_window(cid, hwnd=101, purpose="文件拖放")

    # Out-of-bounds source blocked by Sandbox S02!
    oob = ctrl.execute_action(cid, action="drag_drop", params={"sources": ["/etc/hosts"], "destination": "TextEdit"})
    assert oob["ok"] is False and oob["blocked"] is True

    # Batch drag-drop (2 files) -> high-risk extra confirmation required & session scope disallowed
    dd_req = ctrl.execute_action(cid, action="drag_drop", params={"sources": [str(f1), str(f2)], "destination": "TextEdit/DropZone"})
    assert dd_req["approval_required"] is True
    dd_card = dd_req["approval_card"]
    assert dd_card["requires_extra_confirm"] is True
    assert dd_card["allow_session_scope"] is False
    with pytest.raises(PermissionError):
        ctrl.resolve_approval(dd_card["token"], "allow_once", extra_confirmed=False)
    ctrl.resolve_approval(dd_card["token"], "allow_once", extra_confirmed=True)
    dd_ok = ctrl.execute_action(cid, action="drag_drop", params={"sources": [str(f1), str(f2)], "destination": "TextEdit/DropZone"}, approval_token=dd_card["token"])
    assert dd_ok["ok"] is True and dd_ok["verified"] is True

    # C12 Browser office: gated by NetworkPolicyManager (S03) & strips sensitive OCR/controls
    adapter.focus_window(202)
    ctrl.authorize_window(cid, hwnd=202, purpose="浏览器办公")
    br_blocked = ctrl.execute_action(cid, action="browser_office", params={"op": "navigate", "url": "https://portal.example.com/report"})
    assert br_blocked["ok"] is False and br_blocked["blocked"] is True
    sb.grant_network(cid, "https://portal.example.com", purpose="读取报表")
    unsupported = ctrl.execute_action(cid, action="browser_office", params={"op": "navigate", "url": "https://portal.example.com/report"})
    assert not unsupported["ok"] and not unsupported["verified"] and "内建浏览器" in unsupported["reason"]
    br_req = ctrl.execute_action(cid, action="browser_office", params={"op": "extract_visible_text", "url": "https://portal.example.com/report"})
    ctrl.resolve_approval(br_req["approval_card"]["token"], "allow_once")
    br_ok = ctrl.execute_action(cid, action="browser_office", params={"op": "extract_visible_text", "url": "https://portal.example.com/report"}, approval_token=br_req["approval_card"]["token"])
    assert br_ok["ok"] is True
    assert "Q4 Revenue +18%" in br_ok["visible_texts"]
    assert all("123456" not in t for t in br_ok["visible_texts"])

    # C13 Word (.docx): copy-first edit + verification
    word_path = tmp_path / "memo.docx"
    d = docx.Document()
    d.add_paragraph("Draft status: PENDING")
    d.save(str(word_path))
    w_read = ctrl.execute_action(cid, action="word", params={"path": str(word_path), "op": "read_summary"})
    assert w_read["ok"] is True and "PENDING" in w_read["preview"]
    w_req = ctrl.execute_action(cid, action="word", params={"path": str(word_path), "op": "replace_text", "old_text": "PENDING", "new_text": "APPROVED", "copy_first": True})
    ctrl.resolve_approval(w_req["approval_card"]["token"], "allow_once")
    w_edit = ctrl.execute_action(cid, action="word", params={"path": str(word_path), "op": "replace_text", "old_text": "PENDING", "new_text": "APPROVED", "copy_first": True}, approval_token=w_req["approval_card"]["token"])
    assert w_edit["ok"] is True and w_edit["verified"] is True
    assert Path(w_edit["output_path"]).name == "memo.edited.docx"
    assert "PENDING" in docx.Document(str(word_path)).paragraphs[0].text
    assert "APPROVED" in docx.Document(w_edit["output_path"]).paragraphs[0].text

    # C14 Excel (.xlsx): copy-first update_cells + append_rows + readback verification
    xlsx_path = tmp_path / "budget.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Q4"
    ws["A1"] = "Item"
    ws["B1"] = "Cost"
    ws["A2"] = "Cloud"
    ws["B2"] = 100
    wb.save(str(xlsx_path))
    wb.close()
    e_sheets = ctrl.execute_action(cid, action="excel", params={"path": str(xlsx_path), "op": "list_sheets"})
    assert e_sheets["ok"] is True and e_sheets["sheets"] == ["Q4"]
    e_req = ctrl.execute_action(cid, action="excel", params={"path": str(xlsx_path), "op": "update_cells", "sheet": "Q4", "cells": {"B2": 250}, "append_rows": [["AI", 500]], "copy_first": True})
    ctrl.resolve_approval(e_req["approval_card"]["token"], "allow_once")
    e_ok = ctrl.execute_action(cid, action="excel", params={"path": str(xlsx_path), "op": "update_cells", "sheet": "Q4", "cells": {"B2": 250}, "append_rows": [["AI", 500]], "copy_first": True}, approval_token=e_req["approval_card"]["token"])
    assert e_ok["ok"] is True and e_ok["verified"] is True and e_ok["appended_rows"] == 1

    # C15 PDF: read_page & search_text
    pdf_path = tmp_path / "spec.pdf"
    pdoc = fitz.open()
    pg = pdoc.new_page()
    pg.insert_text((50, 80), "Ccode Architecture Milestone: Computer Use Verified", fontsize=14)
    pdoc.save(str(pdf_path))
    pdoc.close()
    pdf_read = ctrl.execute_action(cid, action="pdf", params={"path": str(pdf_path), "op": "read_page", "page": 1})
    assert pdf_read["ok"] is True and "Computer Use Verified" in pdf_read["text"]
    pdf_search = ctrl.execute_action(cid, action="pdf", params={"path": str(pdf_path), "op": "search_text", "query": "Milestone"})
    assert pdf_search["ok"] is True and len(pdf_search["matches"]) == 1 and pdf_search["matches"][0]["page"] == 1


# ─── ALL 6 Safety Acceptance Tests: Focus Loss, Window Close, Preemption, Deny, Timeout, Emergency Stop ───

def test_all_six_acceptance_safety_scenarios_and_http_api(tmp_path, monkeypatch):
    sb = SandboxManager(tmp_path / "sb")
    sb.initialize()
    adapter = FakeDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path / "cu", sandbox=sb, adapter=adapter, approval_timeout_s=0.25)
    cid = "c-safety"
    ctrl.authorize_window(cid, hwnd=101, purpose="安全验收")

    # 1. 拒绝 (Deny) -> NEVER executes (remains denied even after expiry window passes)
    r_deny_req = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    tok_deny = r_deny_req["approval_card"]["token"]
    ctrl.resolve_approval(tok_deny, "deny")
    r_deny = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"}, approval_token=tok_deny)
    assert r_deny["ok"] is False and r_deny["denied"] is True
    # Even if the card's original deadline later passes, an already-denied card must STILL report denied=True
    ctrl.approvals.get(tok_deny).expires_at = time.time() - 1.0
    r_deny_late = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"}, approval_token=tok_deny)
    assert r_deny_late["ok"] is False and r_deny_late["denied"] is True
    assert adapter.click_calls == []

    # 2. 超时 (Timeout) -> expired approval NEVER executes
    r_to_req = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    tok_to = r_to_req["approval_card"]["token"]
    time.sleep(0.30)
    r_to = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"}, approval_token=tok_to)
    assert r_to["ok"] is False and r_to["timed_out"] is True
    assert adapter.click_calls == []

    # 3. 高风险额外确认 + 禁止会话允许 (High-risk extra confirm)
    for high_act in ("delete", "payment", "upload", "system_settings", "install", "account_action", "send_message"):
        risk = classify_action_risk(high_act)
        assert risk["requires_extra_confirm"] is True
        assert risk["allow_session_scope"] is False

    # 4. 失焦 (Focus lost) -> pauses cleanly, NEVER clicks
    adapter.windows[0].active = False
    adapter.windows[1].active = False
    r_blur = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    assert r_blur["ok"] is False and r_blur["paused"] is True
    assert ctrl.status(cid)["session"]["state"] == "paused_focus_lost"
    assert adapter.click_calls == []
    ctrl.resume(cid)

    # 5. 用户抢占 (User preemption / C18 Takeover) -> another app takes foreground -> paused_user_takeover!
    adapter.windows[0].active = False
    adapter.windows[1].active = True  # User switched to Safari!
    r_preempt = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    assert r_preempt["ok"] is False and r_preempt["paused"] is True
    assert ctrl.status(cid)["session"]["state"] == "paused_user_takeover"
    assert adapter.click_calls == []
    # Explicit user takeover button also blocks automated input
    ctrl.resume(cid)
    adapter.focus_window(101)
    ctrl.takeover(cid)
    assert ctrl.status(cid)["session"]["state"] == "paused_user_takeover"
    r_after_takeover = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    assert r_after_takeover["ok"] is False and adapter.click_calls == []
    ctrl.resume(cid)

    # 6. 窗口身份变化 (C07 identity change) -> paused_identity_change
    adapter.windows[0].pid = 9999
    r_id = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    assert r_id["ok"] is False and ctrl.status(cid)["session"]["state"] == "paused_identity_change"
    adapter.windows[0].pid = 1001
    ctrl.resume(cid)

    # 7. 窗口关闭 (Window closed) -> paused_window_closed
    adapter.windows = [adapter.windows[1]]
    r_closed = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    assert r_closed["ok"] is False and ctrl.status(cid)["session"]["state"] == "paused_window_closed"

    # 8. 紧急停止 (C17 Global Emergency Stop) -> halts ALL sessions, wipes screenshots, blocks actions!
    assert ctrl.screenshots.count(cid) >= 1
    estop = ctrl.emergency_stop(reason="验收紧急停止")
    assert estop["emergency_stopped"] is True
    assert estop["wiped_screenshots"] >= 1
    assert ctrl.screenshots.count(cid) == 0
    assert ctrl.status(cid)["emergency_stopped"] is True
    r_after_estop = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    assert r_after_estop["ok"] is False and r_after_estop["emergency_stopped"] is True
    with pytest.raises(PermissionError):
        ctrl.resume(cid)

    # HTTP E2E check on /api/computer/* + /api/version
    async def http_scenario():
        ctrl.reset_emergency_stop()
        monkeypatch.setattr(web, "computer_use", ctrl)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
            ver = (await client.get("/api/version")).json()
            assert ver["version"] == ccode.__version__
            assert "computer_use" in ver["features"]

            st = (await client.get(f"/api/computer/status?conversation_id={cid}")).json()
            assert st["emergency_stopped"] is False
            assert "emergency_hotkey" in st

            apps = (await client.get("/api/computer/apps")).json()
            assert len(apps["apps"]) == 2
            disps = (await client.get("/api/computer/displays")).json()
            assert len(disps["displays"]) == 2

            es = (await client.post("/api/computer/emergency-stop", json={"conversation_id": cid})).json()
            assert es["emergency_stopped"] is True
            rst = (await client.post("/api/computer/emergency-stop/reset")).json()
            assert rst["emergency_stopped"] is False

    _run(http_scenario())


def test_system_desktop_adapter_macos_and_windows_parity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verify macOS TCC items flattening and full Windows Win32/UIA/WinRT/SendInput wiring."""
    import sys
    import types
    import ccode.computer_use.adapter as adapter_mod
    from ccode.computer_use.adapter import SystemDesktopAdapter

    adapter = SystemDesktopAdapter()

    # 1. macOS TCC items[] flattening to top-level accessibility/screen_recording booleans
    fake_mac = types.SimpleNamespace(
        get_permissions_status=lambda: {
            "supported": True,
            "all_granted": True,
            "items": [
                {"id": "accessibility", "granted": True},
                {"id": "screen_recording", "granted": False},
            ],
        }
    )
    monkeypatch.setattr(adapter_mod.sys, "platform", "darwin")
    monkeypatch.setitem(sys.modules, "ccode.macos_tools", fake_mac)
    monkeypatch.setattr(ccode, "macos_tools", fake_mac, raising=False)
    mac_perms = adapter.system_permissions()
    assert mac_perms["platform"] == "macos"
    assert mac_perms["accessibility"] is True
    assert mac_perms["screen_recording"] is False
    assert mac_perms["all_granted"] is False

    # 2. Windows full native bridge: permissions, displays, UIA controls, OCR, click/type/scroll/drag
    input_calls: list[tuple[str, dict]] = []

    def fake_send_input_action(kind: str, *, text: str = "", keys: str = "", x=None, y=None, dst_x=None, dst_y=None, delta: int = 0, button: str = "left"):
        input_calls.append((kind, {"text": text, "keys": keys, "x": x, "y": y, "dst_x": dst_x, "dst_y": dst_y, "delta": delta, "button": button}))
        return {"ok": True, "action": kind}

    fake_win = types.SimpleNamespace(
        is_elevated=lambda: False,
        list_displays=lambda: [
            {"display_id": "display-0", "name": r"\\.\DISPLAY1", "x": 0.0, "y": 0.0, "width": 2560.0, "height": 1440.0, "scale": 1.5, "is_primary": True},
        ],
        list_windows=lambda q="": [
            {"hwnd": 777, "pid": 4321, "process": "notepad.exe", "title": "notes.txt", "x": 100, "y": 100, "width": 800, "height": 600, "active": True, "minimized": False},
        ],
        inspect_window_controls=lambda hwnd: [
            {"control_id": "uia-0", "role": "ControlType.Edit", "name": "Password", "value": "topsecret", "x": 120, "y": 150, "width": 200, "height": 28, "focused": True, "enabled": True, "sensitive": True},
            {"control_id": "uia-1", "role": "ControlType.Button", "name": "Save", "value": "", "x": 340, "y": 150, "width": 80, "height": 28, "focused": False, "enabled": True, "sensitive": False},
        ],
        ocr_image_winrt=lambda path: [
            {"text": "API_KEY=sk-secret-1234567890", "confidence": 0.9, "x": 10, "y": 10, "width": 180, "height": 20},
            {"text": "Save Document", "confidence": 0.95, "x": 10, "y": 40, "width": 120, "height": 20},
        ],
        send_input_action=fake_send_input_action,
    )
    monkeypatch.setattr(adapter_mod.sys, "platform", "win32")
    monkeypatch.setattr(adapter_mod.os, "name", "nt")
    monkeypatch.setitem(sys.modules, "ccode.windows_tools", fake_win)
    monkeypatch.setattr(ccode, "windows_tools", fake_win, raising=False)

    win_perms = adapter.system_permissions()
    assert win_perms["platform"] == "windows"
    assert win_perms["accessibility"] is True
    assert win_perms["screen_recording"] is True
    assert win_perms["elevated"] is False
    assert "UAC" in win_perms["uac_note"]

    disps = adapter.list_displays()
    assert len(disps) == 1 and disps[0].scale == 1.5 and disps[0].width == 2560.0

    ctrls = adapter.inspect_controls(777)
    assert len(ctrls) == 2
    assert ctrls[0].sensitive is True and ctrls[0].value == ""  # Never leak password value
    assert ctrls[1].name == "Save" and ctrls[1].sensitive is False

    img = tmp_path / "win_sample.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")
    ocr_blocks = adapter.ocr_image(img)
    assert len(ocr_blocks) == 2
    assert ocr_blocks[0].sensitive is True
    assert ocr_blocks[1].sensitive is False

    assert adapter.click(150.4, 220.6) is True
    assert adapter.click(150.0, 220.0, button="right") is True
    assert adapter.click(150.0, 220.0, double=True) is True
    assert adapter.type_text("hello windows") is True
    assert adapter.scroll(150.0, 220.0, -3) is True
    assert adapter.drag_drop(10.0, 20.0, 300.0, 400.0) is True

    assert [k for k, _ in input_calls] == ["click", "right_click", "double_click", "type", "scroll", "drag"]
    assert input_calls[3][1]["text"] == "hello windows"
    assert input_calls[4][1]["delta"] == -3
    assert input_calls[5][1]["dst_x"] == 300 and input_calls[5][1]["dst_y"] == 400

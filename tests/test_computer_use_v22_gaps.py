"""Comprehensive regression suite for Issue #26 Computer Use gaps (CU-06/07/11/13/14/15/16/18/23) & v3.0 verification harness."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import fitz
import httpx
import pytest

from ccode.api_models import ChatRequest
from ccode.computer_use import (
    CANONICAL_ERROR_CATEGORIES,
    ComputerUseController,
    OCRBlock,
    PrivacyScreenshotManager,
    SystemDesktopAdapter,
    UIControl,
    WindowInfo,
    build_sanitized_diagnostic,
    classify_action_risk,
    classify_computer_error,
    is_dangerous_hotkey,
)
from ccode.computer_use.agent_loop import DesktopRun, intent
from ccode.computer_use.planner import DECISION, planner_prompt
from test_computer_agent_loop import CID, drive, request
from test_computer_use_v013 import FakeDesktopAdapter, _make_sample_png


# ─── 1. CU-14 / CU-15: Windows & macOS Control / Scroll Mapping Fix ──────────

def test_windows_control_mapping_preserves_edit_hwnd_multiline_and_scroll(monkeypatch):
    from ccode import windows_tools

    adapter = SystemDesktopAdapter()
    win = WindowInfo(101, 2001, "notepad.exe", "Draft.txt", 0, 0, 800, 600, active=True)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(adapter, "list_windows", lambda query="": [win])
    monkeypatch.setattr(
        windows_tools,
        "inspect_window_controls",
        lambda hwnd: [
            {
                "control_id": "uia-0",
                "role": "ControlType.Edit",
                "name": "Editor",
                "value": "line1",
                "x": 10.0,
                "y": 40.0,
                "width": 760.0,
                "height": 500.0,
                "focused": True,
                "enabled": True,
                "sensitive": False,
                "edit_hwnd": 555777,
                "multiline": True,
                "scrollable": True,
                "scroll_y": 35.0,
            }
        ],
    )
    controls = adapter.inspect_controls(101)
    assert len(controls) == 1
    ctrl = controls[0]
    assert ctrl.native_handle == 555777
    assert ctrl.multiline is True
    assert ctrl.scrollable is True
    assert ctrl.scroll_y == 35.0
    assert ctrl.scroll_max_y == 100.0


def test_macos_jxa_control_mapping_supports_axscrollarea_and_axtextarea(monkeypatch):
    from ccode.computer_use import adapter as adapter_mod

    desktop = SystemDesktopAdapter()
    win = WindowInfo(301, 4001, "TextEdit", "Notes.rtf", 10, 20, 640, 480, active=True)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(desktop, "list_windows", lambda query="": [win])
    captured_scripts: list[str] = []

    def fake_run(cmd, *args, **kwargs):
        captured_scripts.append(cmd[-1])
        payload = [
            {
                "control_id": "ax-0",
                "role": "AXScrollArea",
                "name": "Document",
                "value": "",
                "x": 10,
                "y": 40,
                "width": 620,
                "height": 420,
                "focused": False,
                "enabled": True,
                "sensitive": False,
                "multiline": False,
                "scrollable": True,
                "scroll_y": 42.5,
                "scroll_max_y": 100.0,
            },
            {
                "control_id": "ax-1",
                "role": "AXTextArea",
                "name": "Body",
                "value": "hello",
                "x": 20,
                "y": 50,
                "width": 600,
                "height": 380,
                "focused": True,
                "enabled": True,
                "sensitive": False,
                "multiline": True,
                "scrollable": False,
                "scroll_y": 0.0,
                "scroll_max_y": 0.0,
            },
        ]
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(adapter_mod.subprocess, "run", fake_run)
    controls = desktop.inspect_controls(301)
    assert len(controls) == 2
    assert "AXVerticalScrollBar" in captured_scripts[0]
    assert "AXTextArea" in captured_scripts[0]
    assert controls[0].scrollable is True
    assert controls[0].scroll_y == 42.5
    assert controls[0].scroll_max_y == 100.0
    assert controls[1].multiline is True


# ─── 2. CU-13: Automatic Local OCR Fallback (Non-Vision & Declined Image) ────

def test_cu13_non_vision_model_auto_ocr_fallback_observes_and_clicks_without_image(tmp_path):
    from test_computer_vision_live import Cards

    adapter = Cards()
    win = adapter.windows[0]
    win.app, win.title = "CustomCanvas", "Canvas App"
    adapter.left[101] = True
    adapter.controls = {101: []}
    # Local OCR returns one public button inside the blue tile (50..290, 110..310) + one sensitive secret block!
    adapter.ocr_image = lambda _path: [
        OCRBlock("Play Music", 0.96, 120, 180, 100, 32, sensitive=False),
        OCRBlock("Password: sk-supersecret1234567890", 0.99, 20, 20, 260, 24, sensitive=True),
    ]
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)

    seen = []
    decisions = [
        {"action": "click_point", "x": 265, "y": 525, "label": "Play Music", "ocr_id": 1},
        {"action": "done", "summary": "已通过本机 OCR 点击 Play Music"},
    ]

    async def plan(state, image):
        seen.append((state, image))
        # Image is NEVER sent to non-vision model, and sensitive OCR text is strictly stripped!
        assert image is None
        assert "sk-supersecret" not in json.dumps(state)
        assert "Password" not in json.dumps(state)
        return DECISION.validate_python(decisions.pop(0))

    def report(phase, _msg):
        if phase == "approval":
            for card in ctrl.approvals.pending_for(CID):
                ctrl.resolve_approval(card["token"], "allow_once")

    req = request("点击 Play Music", provider="deepseek", model="deepseek-chat", computer_images=False)
    run = DesktopRun(ctrl, req, report, plan)
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "completed"
    assert reply == "已通过本机 OCR 点击 Play Music"
    assert len(seen) == 2
    assert seen[0][0]["recognition_mode"] == "ocr"
    assert seen[0][0]["ocr_blocks"][0]["text"] == "Play Music"
    assert len(seen[0][0]["ocr_blocks"]) == 1
    assert 101 in adapter.done
    assert len(adapter.click_calls) == 1
    # Verify prompt exposes ocr_blocks guidance
    assert "ocr_blocks" in planner_prompt(seen[0][0])


def test_cu13_declined_screenshot_share_falls_back_to_local_ocr_without_image(tmp_path):
    adapter = FakeDesktopAdapter()
    adapter.controls[101] = []
    adapter.ocr_image = lambda _path: [
        OCRBlock("Quarterly Report Ready", 0.98, 40, 60, 220, 26, sensitive=False),
        OCRBlock("API_KEY: sk-abcdefghijklmnop1234", 0.97, 40, 100, 220, 24, sensitive=False),
    ]
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)

    seen = []
    card_decisions = []

    async def plan(state, image):
        seen.append((state, image))
        assert image is None
        return DECISION.validate_python({"action": "done", "summary": "窗口显示 Quarterly Report Ready"})

    def report(phase, _msg):
        if phase == "approval":
            for card in ctrl.approvals.pending_for(CID):
                # User declines screenshot sharing, but approves text-only OCR sharing
                wants_img = "隐私遮挡后截图" in card["purpose"]
                decision = "deny" if wants_img else "allow_once"
                card_decisions.append((wants_img, decision))
                ctrl.resolve_approval(card["token"], decision)

    req = request("看看当前窗口显示什么", provider="openai", model="gpt-4o", computer_images=False)
    run = DesktopRun(ctrl, req, report, plan)
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "completed"
    assert "Quarterly Report Ready" in reply
    assert card_decisions == [(True, "deny"), (False, "allow_once")]
    assert len(seen) == 1
    assert seen[0][1] is None
    assert [b["text"] for b in seen[0][0]["ocr_blocks"]] == ["Quarterly Report Ready"]
    # Preview stays marked local-only (not shared with model)
    latest = ctrl.screenshots.latest(CID)
    assert latest is not None and latest.shared_with_model is False


# ─── 3. CU-14: Hotkey Action, Risk Classification & macOS CJK Input ──────────

def test_cu14_hotkey_risk_classification_and_guarded_execution(tmp_path):
    # Dangerous hotkeys require high-risk extra confirm and NEVER allow session scope
    for combo in ("alt+f4", "cmd+q", "ctrl+alt+del", "delete", "shift+delete", "cmd+backspace"):
        assert is_dangerous_hotkey(combo) is True
        risk = classify_action_risk("hotkey", combo, f"发送快捷键 {combo}")
        assert risk["risk_level"] == "high"
        assert risk["requires_extra_confirm"] is True
        assert risk["allow_session_scope"] is False

    # Standard hotkeys are standard risk
    for combo in ("ctrl+s", "cmd+c", "enter", "tab"):
        assert is_dangerous_hotkey(combo) is False
        risk = classify_action_risk("hotkey", combo, f"发送快捷键 {combo}")
        assert risk["risk_level"] == "standard"
        assert risk["requires_extra_confirm"] is False

    # Planner validates hotkey schema
    parsed = DECISION.validate_python({"action": "hotkey", "keys": ["Ctrl", "S"]})
    assert parsed.action == "hotkey" and parsed.keys == ["ctrl", "s"]

    # Controller perform_hotkey enforces approval, high-risk extra confirm, e-stop & timeline logging
    adapter = FakeDesktopAdapter()
    sent_hotkeys: list[list[str]] = []
    adapter.send_hotkey = lambda win, keys: sent_hotkeys.append(list(keys)) or True
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)

    # High-risk hotkey (alt+f4) requires extra_confirmed=True
    gate_hi = ctrl.perform_hotkey(CID, ["alt", "f4"])
    assert gate_hi["approval_required"] is True
    assert gate_hi["approval_card"]["requires_extra_confirm"] is True
    assert gate_hi["approval_card"]["allow_session_scope"] is False
    with pytest.raises(PermissionError):
        ctrl.resolve_approval(gate_hi["approval_card"]["token"], "allow_once", extra_confirmed=False)

    # Standard hotkey (ctrl+s) succeeds after approval and records timeline entry
    gate_std = ctrl.perform_hotkey(CID, ["ctrl", "s"])
    assert gate_std["approval_required"] is True
    tok = gate_std["approval_card"]["token"]
    ctrl.resolve_approval(tok, "allow_once")
    res = ctrl.perform_hotkey(CID, ["ctrl", "s"], approval_token=tok)
    assert res["ok"] is True and res["verified"] is True
    assert sent_hotkeys == [["ctrl", "s"]]
    assert ctrl.timeline(CID)[-1]["action"] == "hotkey"
    assert ctrl.timeline(CID)[-1]["target"] == "ctrl+s"

    # E-stop blocks hotkey immediately
    ctrl.emergency_stop()
    blocked = ctrl.perform_hotkey(CID, ["ctrl", "s"])
    assert blocked["ok"] is False and blocked["emergency_stopped"] is True
    assert len(sent_hotkeys) == 1


def test_cu14_macos_cjk_type_text_uses_clipboard_save_paste_restore_and_skips_sensitive(monkeypatch):
    from ccode.computer_use import adapter as adapter_mod

    desktop = SystemDesktopAdapter()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(adapter_mod.time, "sleep", lambda _: None)

    clipboard_state = {"data": b"original-user-clipboard"}
    calls: list[tuple[str, bytes | str]] = []

    def fake_run(cmd, *args, **kwargs):
        exe = Path(cmd[0]).name
        if exe == "pbpaste":
            calls.append(("pbpaste", b""))
            return SimpleNamespace(returncode=0, stdout=clipboard_state["data"], stderr=b"")
        if exe == "pbcopy":
            data = kwargs.get("input", b"")
            clipboard_state["data"] = data
            calls.append(("pbcopy", data))
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        if exe == "osascript":
            calls.append(("osascript", cmd[-1]))
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    monkeypatch.setattr(adapter_mod.subprocess, "run", fake_run)

    # CJK / Unicode text uses pbcopy + Cmd+V and restores previous clipboard
    assert desktop.type_text("你好，世界！\n第二行") is True
    assert calls[0][0] == "pbpaste"
    assert calls[1] == ("pbcopy", "你好，世界！\n第二行".encode("utf-8"))
    assert calls[2][0] == "osascript" and "command down" in str(calls[2][1])
    assert calls[3] == ("pbcopy", b"original-user-clipboard")
    assert clipboard_state["data"] == b"original-user-clipboard"

    # Sensitive field NEVER touches clipboard
    calls.clear()
    assert desktop.type_text("密码123", sensitive=True) is False
    assert calls == []


# ─── 4. CU-16: 5 Canonical Error Categories + Single Next Step + Recheck ─────

@pytest.mark.parametrize(
    "kwargs, expected_cat, expected_action",
    [
        ({"message": "缺少屏幕录制权限", "permissions": {"accessibility": True, "screen_recording": False}}, "permission_missing", "open_permissions"),
        ({"message": "已授权窗口 TextEdit#101 已关闭", "state": "paused_window_closed"}, "target_closed", "reselect_window"),
        ({"message": "当前通道不支持图片输入", "recovery_kind": "switch_vision_model"}, "model_offline", "switch_model"),
        ({"message": "模型请求触发速率限制", "status_code": 429}, "quota_limit", "switch_account"),
        ({"message": "点击结果待确认，不会重复操作。", "pending_action": True}, "action_unconfirmed", "recheck_state"),
    ],
)
def test_cu16_canonical_five_categories_and_single_primary_next_step(kwargs, expected_cat, expected_action):
    err = classify_computer_error(**kwargs)
    assert err is not None
    assert err["category"] == expected_cat
    assert err["category"] in CANONICAL_ERROR_CATEGORIES
    assert set(err.keys()) == {"category", "message", "next_step"}
    assert isinstance(err["next_step"], dict)
    assert err["next_step"]["action"] == expected_action
    assert err["next_step"]["label"] and err["next_step"]["detail"]


def test_cu16_reconnect_recheck_verifies_state_without_replaying_actions(tmp_path, monkeypatch):
    from ccode import web

    adapter = FakeDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)
    monkeypatch.setattr(web, "computer_use", ctrl)

    # Simulate target window disappearing while disconnected
    adapter.windows = [w for w in adapter.windows if w.hwnd != 101]
    adapter.window_present = lambda hwnd, pid: False

    st = asyncio.run(web.computer_status(CID, recheck=1))
    assert st["recheck"]["replayed"] is False
    assert st["recheck"]["window_present"] is False
    assert st["session"]["state"] == "paused_window_closed"
    assert st["error"]["category"] == "target_closed"
    assert st["error"]["next_step"]["action"] == "reselect_window"
    # Zero input actions replayed during reconnect recheck
    assert adapter.click_calls == [] and adapter.type_calls == [] and adapter.scroll_calls == []


# ─── 5. CU-07: Pre-Write In-Memory Redaction & OCR Fallback Warning ──────────

def test_cu07_in_memory_redaction_before_disk_write_and_ocr_warning(tmp_path, monkeypatch):
    raw_png = _make_sample_png(tmp_path / "source.png", width=320, height=200)
    raw_bytes = raw_png.read_bytes()

    written_blobs: list[bytes] = []
    orig_write_bytes = Path.write_bytes

    def spy_write_bytes(self: Path, data: bytes):
        if self.parent.name == "shots":
            written_blobs.append(bytes(data))
        return orig_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", spy_write_bytes)

    mgr = PrivacyScreenshotManager(tmp_path / "shots", max_retained=4)
    rec = mgr.register(
        conversation_id=CID,
        hwnd=101,
        app="TextEdit",
        png_bytes=raw_bytes,
        privacy_boxes=[(15.0, 80.0, 220.0, 35.0)],
        redaction_mode="controls_and_ocr",
        ocr_redaction_warning=False,
        shared_with_model=False,
    )
    # Exactly ONE write to disk, and the written bytes are ALREADY redacted (pixel (30, 95) is dark mask)!
    assert len(written_blobs) == 1
    assert written_blobs[0] != raw_bytes
    pix = fitz.Pixmap(written_blobs[0])
    r, g, b = pix.pixel(30, 95)[:3]
    assert r < 40 and g < 40 and b < 40
    assert rec.to_dict()["shared_with_model"] is False
    assert rec.to_dict()["redaction_mode"] == "controls_and_ocr"

    # When OCR fails during capture_preview, warning flag and controls_only mode are recorded
    adapter = FakeDesktopAdapter()
    adapter.ocr_image = lambda _p: (_ for _ in ()).throw(RuntimeError("OCR engine unavailable"))
    ctrl = ComputerUseController(base_dir=tmp_path / "cu", adapter=adapter)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)
    preview = ctrl.capture_preview(CID)
    assert preview["ocr_redaction_warning"] is True
    assert preview["redaction_mode"] == "controls_only"
    assert preview["shared_with_model"] is False
    assert preview["redacted_regions"] >= 1


# ─── 6. CU-18: Permission TTL Cache & Complete Stage Timings ─────────────────

def test_cu18_permission_ttl_cache_and_all_stage_timings(tmp_path, monkeypatch):
    from ccode import web

    adapter = FakeDesktopAdapter()
    perm_calls = []
    orig_perms = adapter.system_permissions

    def counting_perms():
        perm_calls.append(1)
        return orig_perms()

    adapter.system_permissions = counting_perms
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    ctrl._perm_cache_ttl_s = 10.0

    ctrl.status(CID)
    ctrl.status(CID)
    ctrl.status(CID)
    assert len(perm_calls) == 1

    # Explicit recheck invalidates cache and re-probes immediately
    ctrl.status(CID, force_recheck=True)
    assert len(perm_calls) == 2

    # Stage timings are surfaced cleanly in status["diagnostic"]["duration_ms"]
    monkeypatch.setattr(web, "computer_use", ctrl)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)
    reply, _ = drive(
        ctrl,
        request("点击保存按钮", computer_images=True),
        [{"action": "click", "target": 1}, {"action": "done", "summary": "ok"}],
    )
    assert reply == "ok"
    diag = asyncio.run(web.computer_status(CID))["diagnostic"]
    dur = diag["duration_ms"]
    for key in ("queue_ms", "window_ms", "controls_ms", "capture_ms", "first_frame_ms", "plan_ms", "model_ms", "exec_ms", "verification_ms"):
        assert key in dur and isinstance(dur[key], int) and dur[key] >= 0


# ─── 7. CU-23: Sanitized Diagnostic Endpoint (Zero Secret Leakage) ───────────

def test_cu23_sanitized_diagnostic_endpoint_excludes_all_sensitive_data(tmp_path, monkeypatch):
    from ccode import web

    adapter = FakeDesktopAdapter()
    adapter.windows[0].title = "Secret Payroll - alice@corp.example C:\\Users\\alice\\payroll.xlsx"
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=True)
    sess = ctrl._session(CID)
    sess.metrics.update(
        phase="execute",
        category="quota_limit",
        queue_ms=5,
        model_ms=120,
        secret_token="sk-ant-1234567890abcdef",
        bearer="Bearer super-secret-jwt-token",
        local_path=r"C:\Users\alice\Documents\keys.txt",
        mac_path="/Users/alice/.ssh/id_rsa",
        email="alice@corp.example",
        image="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB",
    )
    ctrl._record_step(
        sess,
        action="click",
        target=r"Secret Button C:\Users\alice\secret.docx sk-live999999999999",
        status="failed",
        started=time.monotonic(),
        verified=False,
        failure_reason="API token sk-1234567890abcdef failed for alice@corp.example at /Users/alice/secret.txt",
    )
    monkeypatch.setattr(web, "computer_use", ctrl)

    async def _fetch():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
            resp = await client.get("/api/computer/diagnostic", params={"conversation_id": CID})
            assert resp.status_code == 200
            return resp.json()

    report = asyncio.run(_fetch())
    assert set(report.keys()) == {
        "version",
        "platform",
        "os_version",
        "phase",
        "category",
        "failed_step",
        "permissions",
        "duration_ms",
        "generated_at",
    }
    assert report["category"] == "quota_limit"
    assert report["failed_step"] == {
        "step": 1,
        "action_type": "click",
        "verification_status": "failed",
        "reason_code": "action_unconfirmed",
    }
    assert all(isinstance(v, bool) for v in report["permissions"].values())
    assert set(report["duration_ms"].keys()) == {"queue_ms", "first_frame_ms", "model_ms"}
    assert report["duration_ms"]["queue_ms"] == 5
    assert report["duration_ms"]["model_ms"] == 120
    assert isinstance(report["duration_ms"]["first_frame_ms"], int) and report["duration_ms"]["first_frame_ms"] >= 0

    serialized = json.dumps(report, ensure_ascii=False)
    for forbidden in (
        "sk-ant-",
        "sk-1234567890",
        "sk-live",
        "Bearer",
        "super-secret",
        "alice@corp.example",
        "C:\\Users\\alice",
        "/Users/alice",
        "Payroll",
        "data:image",
        "iVBORw0KGgo",
        "screenshots",
        "Secret Button",
    ):
        assert forbidden not in serialized, f"Leaked forbidden content: {forbidden}"


# ─── 8. v3.0 Cross-Platform Release Verification Harness ─────────────────────

def test_verify_v3_release_dry_run_emits_honest_json_and_markdown(tmp_path):
    script = Path(__file__).resolve().parent.parent / "scripts" / "verify_v3_release.py"
    out_prefix = tmp_path / "evidence"
    proc = subprocess.run(
        [sys.executable, str(script), "--dry-run", "--out", str(out_prefix)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    json_path = tmp_path / "evidence.json"
    md_path = tmp_path / "evidence.md"
    assert json_path.is_file() and md_path.is_file()

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["dry_run"] is True
    assert data["version"] and data["commit_sha"] and data["platform"]
    assert data["summary"]["automated_failed"] == 0
    assert data["summary"]["manual_device_required"] >= 3

    # Manual real-device rows are NEVER falsely marked passed
    manual_rows = [r for r in data["matrix"] if r["automation_mode"] == "manual_device_required"]
    assert len(manual_rows) >= 3
    assert all(r["status"] == "manual_device_required" for r in manual_rows)

    md_text = md_path.read_text(encoding="utf-8")
    assert "V3-02" in md_text and "manual_device_required" in md_text

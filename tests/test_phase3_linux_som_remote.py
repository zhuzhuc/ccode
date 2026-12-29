"""Phase 3 tests: MC-16 (Linux adapter + MPX), MC-17 (Set-of-Mark grounding), MC-18 (RemoteDesktopAdapter)."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import fitz
import httpx
import pytest

from ccode.computer_use import ComputerUseController
from ccode.computer_use.adapter import OCRBlock, UIControl, WindowInfo
from ccode.computer_use.linux_adapter import LinuxDesktopAdapter, LinuxMPXManager, parse_xrandr_displays
from ccode.computer_use.planner import Click, Finish
from ccode.computer_use.remote_adapter import RemoteDesktopAdapter, RemoteNodeRegistry
from ccode.computer_use.som_grounding import build_som_overlay, resolve_som_mark
from ccode.computer_use.worker_pool import ComputerWorkerPool
from test_computer_use_v013 import FakeDesktopAdapter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from ccode_remote_node import create_remote_node_app  # noqa: E402


# ─── MC-16: Linux Native Desktop Adapter + X11 MPX ───────────────────────────

def test_mc16_parse_xrandr_multi_monitor_and_mpx_lifecycle(monkeypatch):
    sample = (
        "Screen 0: minimum 320 x 200, current 3840 x 1080, maximum 8192 x 8192\n"
        "DP-1 connected primary 1920x1080+0+0 (normal left inverted right) 527mm x 296mm\n"
        "   1920x1080     60.00*+\n"
        "HDMI-1 connected 1920x1080+1920+0 (normal left inverted right) 527mm x 296mm\n"
    )
    displays = parse_xrandr_displays(sample)
    assert len(displays) == 2
    assert displays[0].name == "DP-1" and displays[0].is_primary is True and displays[0].width == 1920
    assert displays[1].name == "HDMI-1" and displays[1].x == 1920 and displays[1].is_primary is False

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")

    created_masters: list[tuple[str, int]] = []
    removed_ids: list[str] = []

    def _fake_run(cmd, **_kwargs):
        if cmd[:2] == ["xinput", "create-master"]:
            mid = 10 + len(created_masters) * 2
            created_masters.append((f"{cmd[2]} pointer", mid))
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:2] == ["xinput", "list"]:
            lines = ["⎡ Virtual core pointer\tid=2\t[master pointer (3)]"]
            for name, mid in created_masters:
                lines.append(f"⎡ {name}\tid={mid}\t[master pointer ({mid + 1})]")
            return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(lines), stderr="")
        if cmd[:2] == ["xinput", "remove-master"]:
            removed_ids.append(cmd[2])
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    monkeypatch.setattr("ccode.computer_use.native_bridge.subprocess.run", _fake_run)

    mpx = LinuxMPXManager()
    assert mpx.supported() is True
    m1 = mpx.allocate_master("cursor-1")
    m2 = mpx.allocate_master("cursor-2")
    assert m1 is not None and m2 is not None and m1["id"] != m2["id"]
    assert len(mpx.active_allocations()) == 2
    assert mpx.cleanup_all() == 2
    assert len(removed_ids) == 2 and mpx.active_allocations() == []


# ─── MC-17: Local Set-of-Mark (SoM) Grounding Pipeline ───────────────────────

def test_mc17_som_overlay_marks_controls_excludes_sensitive_and_resolves(tmp_path):
    png = tmp_path / "win.png"
    doc = fitz.open()
    try:
        page = doc.new_page(width=800, height=500)
        page.draw_rect(fitz.Rect(0, 0, 800, 500), color=(0.1, 0.1, 0.14), fill=(0.1, 0.1, 0.14))
        page.get_pixmap(dpi=72, alpha=False).save(str(png))
    finally:
        doc.close()

    win = WindowInfo(hwnd=101, pid=1001, app="Demo", title="Form", x=100, y=50, width=800, height=500, active=True)
    controls = [
        UIControl("btn-save", "AXButton", "Save", x=140, y=100, width=100, height=34),
        # Duplicate overlapping box -> must be deduplicated
        UIControl("btn-save-dup", "AXButton", "Save", x=141, y=101, width=99, height=33),
        # Sensitive password field -> MUST NEVER receive a clickable SoM mark!
        UIControl("fld-pwd", "AXSecureTextField", "Password", x=140, y=180, width=200, height=34, sensitive=True),
    ]
    ocr_blocks = [
        OCRBlock(text="Export CSV", confidence=0.95, x=400, y=220, width=120, height=28, sensitive=False),
        OCRBlock(text="sk-secret123456789", confidence=0.95, x=400, y=280, width=160, height=28, sensitive=True),
    ]

    som = build_som_overlay(png, win, controls=controls, ocr_blocks=ocr_blocks, max_dim=640)
    assert som.jpeg_bytes[:2] == b"\xff\xd8"  # valid JPEG
    assert som.width == 640 and som.height == 400
    assert len(som.marks) == 2  # Save + Export CSV (duplicate & sensitive excluded!)
    assert all("Password" not in m.label and "sk-secret" not in m.label for m in som.marks)

    resolved = resolve_som_mark(1, som.marks)
    assert resolved is not None
    assert resolved["control_id"] == "btn-save"
    assert resolved["screen_x"] == 190.0 and resolved["screen_y"] == 117.0


# ─── MC-18: RemoteDesktopAdapter + Standalone Worker Node + WorkerPool ───────

def test_mc18_remote_desktop_node_auth_protocol_and_parallel_worker(tmp_path):
    fake_desktop = FakeDesktopAdapter()
    node_app = create_remote_node_app(adapter=fake_desktop, token="node-secret-xyz")

    # Sync WSGI-like client via TestClient / custom transport for RemoteDesktopAdapter
    from fastapi.testclient import TestClient

    client = TestClient(node_app)

    class _SyncTestTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            r = client.request(
                request.method,
                str(request.url.raw_path.decode("ascii")),
                headers=dict(request.headers),
                content=request.content,
            )
            return httpx.Response(r.status_code, headers=r.headers, content=r.content, request=request)

    transport = _SyncTestTransport()

    # 1. Wrong bearer token -> rejected with 401
    bad_adapter = RemoteDesktopAdapter(
        node_id="bad",
        base_url="http://remote-node.local",
        token="wrong-token",
        transport=transport,
    )
    with pytest.raises(httpx.HTTPStatusError):
        bad_adapter.health()
    bad_adapter.close()

    # 2. Registry registration + probe + masked token + full DesktopAdapter round-trip
    reg = RemoteNodeRegistry()
    pub = reg.register(
        name="Docker Xvfb #1",
        base_url="http://remote-node.local",
        token="node-secret-xyz",
        platform="docker-xvfb",
        node_id="xvfb-1",
        transport=transport,
    )
    assert "node-secret-xyz" not in str(pub)
    assert pub["token_masked"].startswith("no")

    probed = reg.probe("xvfb-1")
    assert probed["healthy"] is True and probed["last_rtt_ms"] >= 0.0

    remote = reg.adapter_for("xvfb-1")
    wins = remote.list_windows()
    assert len(wins) == 2 and wins[0].hwnd == 101
    shot = remote.capture_window(101, tmp_path / "shots")
    assert shot.is_file() and shot.read_bytes()[:4] == b"\x89PNG"
    ctrls = remote.inspect_controls(101)
    assert any(c.control_id == "btn-save" for c in ctrls)
    assert remote.click(120, 140) is True
    assert len(fake_desktop.click_calls) == 1
    remote.close()

    # 3. Spawn a ComputerWorkerPool worker directly targeting the registered remote node!
    from ccode.computer_use import remote_adapter as ra_mod

    orig_reg = ra_mod._GLOBAL_NODE_REGISTRY
    ra_mod._GLOBAL_NODE_REGISTRY = reg
    try:
        local_ctrl = ComputerUseController(base_dir=tmp_path / "local", adapter=FakeDesktopAdapter())
        pool = ComputerWorkerPool(local_ctrl)

        def _make_remote_plan(_r, _wid):
            step = 0

            async def _plan(_obs, _img):
                nonlocal step
                step += 1
                if step == 1:
                    return Click(action="click", target=1)
                return Finish(action="done", summary="远程容器节点任务完成")

            return _plan

        async def _run_remote_worker():
            w = pool.spawn(
                goal="在 TextEdit 中点击检查文档",
                hwnd=101,
                node_id="xvfb-1",
                planner_factory=_make_remote_plan,
            )
            await asyncio.wait_for(w.task, timeout=4)
            return w

        worker = asyncio.run(_run_remote_worker())
        assert worker.status == "completed"
        assert "远程容器节点任务完成" in worker.reply
        snap = pool.board_snapshot()
        assert len(snap["remote_nodes"]) == 1 and snap["remote_nodes"][0]["node_id"] == "xvfb-1"
    finally:
        ra_mod._GLOBAL_NODE_REGISTRY = orig_reg

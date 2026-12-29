"""Regression & unit tests for Phase 1 Multi-API-Key Pool, Dual-Channel Router,
Fast Image/Fingerprint Path, Action Chunking (ActionBatch), and REST endpoints."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ccode.api_models import ChatRequest
from ccode.computer_use import ComputerUseController, WindowInfo
from ccode.computer_use.adapter import UIControl
from ccode.computer_use.agent_loop import DesktopRun
from ccode.computer_use.fast_path import (
    ScreenFingerprintCache,
    StageTimer,
    compute_dhash64,
    controls_signature,
    encode_window_image_fast,
    hamming_distance,
)
from ccode.computer_use.planner import ActionBatch, Click, DECISION, DesktopPlanner, Finish, TypeText, messages_for, planner_prompt, select_channel
from ccode.key_pool import KeyPoolRouter, classify_retryable_error, reset_key_pool_router


def _make_router(tmp_path: Path, monkeypatch) -> KeyPoolRouter:
    """Create an isolated KeyPoolRouter with mocked OS keychain/DPAPI for deterministic tests."""
    monkeypatch.setattr("ccode.key_pool._dpapi_protect", lambda _: None)
    monkeypatch.setattr("ccode.key_pool._keychain_set", lambda _k, _v: False)
    return KeyPoolRouter(store_path=tmp_path / "key_pool.json", autoload=True)


def test_key_pool_persistence_masking_and_cooldown(tmp_path: Path, monkeypatch):
    router = _make_router(tmp_path, monkeypatch)
    k1 = router.upsert_key(
        provider="openai",
        api_key="sk-fast-key-11112222",
        label="Fast-A1",
        role="fast",
        model="gpt-4o-mini",
        weight=2,
        rpm_limit=120,
    )
    assert k1["masked"] == "sk-••••2222"
    assert "11112222" not in str(k1)
    assert k1["healthy"] is True

    # Reload from disk and verify secret resolves cleanly while status stays masked
    reloaded = KeyPoolRouter(store_path=tmp_path / "key_pool.json", autoload=True)
    st = reloaded.status()
    assert st["summary"]["total"] == 1
    assert st["summary"]["healthy"] == 1
    assert "sk-fast-key-11112222" not in str(st)

    lease = reloaded.acquire(channel="fast", preferred_provider="openai", default_model="gpt-4o", worker_id="w1")
    assert lease.api_key == "sk-fast-key-11112222"
    assert lease.model == "gpt-4o-mini"

    # Trip 429 cooldown -> becomes unhealthy until reset
    cd = reloaded.report_failure(lease, status_code=429, error="HTTP 429 Too Many Requests")
    assert cd >= 8.0
    st2 = reloaded.status()
    assert st2["summary"]["cooling"] == 1
    assert st2["keys"][0]["rate_limits"] == 1

    assert reloaded.reset_key_cooldown(k1["key_id"]) is True
    assert reloaded.status()["summary"]["healthy"] == 1
    assert reloaded.remove_key(k1["key_id"]) is True
    assert reloaded.status()["summary"]["total"] == 0


def test_sticky_worker_routing_and_rpm_overflow(tmp_path: Path, monkeypatch):
    router = _make_router(tmp_path, monkeypatch)
    router.update_config({"sticky_worker_affinity": True, "sticky_max_in_flight": 1})
    s1 = router.upsert_key(provider="gemini", api_key="AIza-key-alpha-1111", label="G1", role="fast", rpm_limit=60)
    s2 = router.upsert_key(provider="gemini", api_key="AIza-key-beta-2222", label="G2", role="fast", rpm_limit=60)

    # Same worker stays sticky on consecutive turns (maximizes Prompt Cache hit rate)
    l1 = router.acquire(channel="fast", preferred_provider="gemini", worker_id="cursor-1")
    router.report_success(l1, latency_ms=180.0, tokens_used=500)
    l2 = router.acquire(channel="fast", preferred_provider="gemini", worker_id="cursor-1")
    assert l2.key_id == l1.key_id

    # While l2 is in-flight (at sticky_max_in_flight=1), a concurrent request overflows to the sibling key
    l3 = router.acquire(channel="fast", preferred_provider="gemini", worker_id="cursor-1")
    assert l3.key_id != l2.key_id
    assert {l2.key_id, l3.key_id} == {s1["key_id"], s2["key_id"]}
    router.report_success(l2, latency_ms=190.0)
    router.report_success(l3, latency_ms=210.0)


def test_429_millisecond_failover_and_cross_provider_fallback(tmp_path: Path, monkeypatch):
    router = _make_router(tmp_path, monkeypatch)
    router.update_config({
        "enabled": True,
        "fast_provider": "openai",
        "fast_model": "gpt-4o-mini",
        "fallback_providers": ["gemini"],
    })
    k1 = router.upsert_key(provider="openai", api_key="sk-oa-11111111", label="OA-1", role="fast")
    k2 = router.upsert_key(provider="openai", api_key="sk-oa-22222222", label="OA-2", role="fast")
    k3 = router.upsert_key(provider="gemini", api_key="AIza-gm-33333333", label="GM-Backup", role="fast", model="gemini-2.5-flash")

    calls: list[str] = []

    async def fake_call(lease):
        calls.append(lease.key_id)
        if lease.provider == "openai":
            raise RuntimeError("Upstream returned HTTP 429 rate limit exceeded")
        return f"ok:{lease.provider}:{lease.model}", 320

    result, lease, meta = asyncio.run(
        router.execute_with_failover(
            channel="fast",
            preferred_provider="openai",
            default_model="gpt-4o-mini",
            worker_id="cursor-2",
            max_attempts=3,
            call_fn=fake_call,
        )
    )
    assert result == "ok:gemini:gemini-2.5-flash"
    assert lease.key_id == k3["key_id"]
    assert len(calls) == 3
    assert set(calls[:2]) == {k1["key_id"], k2["key_id"]}
    assert meta["failovers"] == 2
    assert router.status()["summary"]["failovers"] == 2
    assert router.status()["summary"]["cooling"] == 2


def test_dual_channel_planner_routes_fast_and_slow_with_failover(tmp_path: Path, monkeypatch):
    router = _make_router(tmp_path, monkeypatch)
    router.update_config({
        "enabled": True,
        "fast_provider": "openai",
        "fast_model": "gpt-4o-mini",
        "slow_provider": "gemini",
        "slow_model": "gemini-2.5-pro",
    })
    router.upsert_key(provider="openai", api_key="sk-fast-0001", label="Fast-1", role="fast")
    router.upsert_key(provider="openai", api_key="sk-fast-0002", label="Fast-2", role="fast")
    router.upsert_key(provider="gemini", api_key="AIza-slow-0001", label="Slow-1", role="slow")

    seen: list[tuple[str, str, str]] = []

    class FakeClient:
        def __init__(self, provider, model, api_key, base_url=""):
            self.provider = provider
            self.model = model
            self.api_key = api_key
            self.max_tokens = 1024
            self.reasoning_effort = "low"
            self.usage = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}

        async def chat_tools(self, messages, tools):
            seen.append((self.provider, self.model, self.api_key))
            if self.api_key == "sk-fast-0001":
                raise RuntimeError("429 Too Many Requests")
            return {"content": '{"action":"done","summary":"ok"}', "tool_calls": []}

    monkeypatch.setattr("ccode.llm.create_llm", lambda **kw: FakeClient(**kw))

    req = ChatRequest(conversation_id="conv-route", message="读取窗口", provider="openai", model="gpt-4o")
    planner = DesktopPlanner(req, router=router, worker_id="w-fast-slow")

    # 1. Routine grounding step -> fast channel (fails over automatically if sk-fast-0001 hits 429)
    assert select_channel({"mode": "act"}) == "fast"
    d_fast = asyncio.run(planner({"mode": "act", "controls": []}, None))
    assert isinstance(d_fast, Finish)
    assert planner.last_route["channel"] == "fast"
    assert planner.last_route["provider"] == "openai"
    assert planner.last_route["model"] == "gpt-4o-mini"

    # 2. Recovery / verification step -> escalates to slow channel
    assert select_channel({"mode": "observe", "verification": "reread"}) == "slow"
    d_slow = asyncio.run(planner({"mode": "observe", "verification": "reread", "controls": []}, None))
    assert isinstance(d_slow, Finish)
    assert planner.last_route["channel"] == "slow"
    assert planner.last_route["provider"] == "gemini"
    assert planner.last_route["model"] == "gemini-2.5-pro"
    assert any(p == "gemini" and m == "gemini-2.5-pro" for p, m, _ in seen)


def test_fast_image_compression_dhash_and_fingerprint_cache(tmp_path: Path):
    import fitz

    # Create a large 2000x1000 colorful PNG (2:1 aspect ratio)
    doc = fitz.open()
    page = doc.new_page(width=2000, height=1000)
    page.draw_rect(fitz.Rect(0, 0, 2000, 1000), color=(0.1, 0.2, 0.3), fill=(0.1, 0.2, 0.3))
    for i in range(0, 2000, 100):
        page.draw_rect(fitz.Rect(i, 120, i + 60, 880), color=(0.8, 0.4, 0.2), fill=(0.2 + (i % 500) / 800, 0.5, 0.7))
    png_path = tmp_path / "large.png"
    page.get_pixmap(dpi=72).save(str(png_path))
    doc.close()

    mime, b64, out_w, out_h = encode_window_image_fast(png_path, max_dim=1000, quality=72)
    assert mime == "image/jpeg"
    assert out_w == 1000 and out_h == 500  # strict 2:1 aspect ratio preserved
    assert len(b64) > 100

    # messages_for with fast_image=True uses compressed JPEG data URI
    msgs = messages_for("openai", "{}", png_path, fast_image=True, max_dim=1000, quality=72)
    img_url = msgs[1]["content"][1]["image_url"]["url"]
    assert img_url.startswith("data:image/jpeg;base64,")

    # dHash + fuzzy fingerprint cache
    h1 = compute_dhash64(png_path)
    assert hamming_distance(h1, h1) == 0
    sig = controls_signature([{"role": "button", "name": "Search", "focused": False, "scrollable": False}])
    cache = ScreenFingerprintCache(max_entries=16, ttl_s=60.0, max_hamming=4)
    assert cache.lookup(app="Chrome", title="Home", controls_sig=sig, dhash=h1, goal="click search") is None
    cache.store(app="Chrome", title="Home", controls_sig=sig, dhash=h1, goal="click search", payload={"target": 1})
    # 2-bit flipped hash still hits cache
    hit = cache.lookup(app="Chrome", title="Home", controls_sig=sig, dhash=h1 ^ 0b101, goal="  Click   Search ")
    assert hit == {"target": 1}
    assert cache.stats()["hits"] == 1
    assert cache.invalidate_app("chrome") == 1
    assert cache.lookup(app="Chrome", title="Home", controls_sig=sig, dhash=h1, goal="click search") is None

    # StageTimer summary
    timer = StageTimer()
    timer.record("capture_ms", 12.0)
    timer.record("capture_ms", 20.0)
    timer.record("capture_ms", 16.0)
    summary = timer.summary()
    assert summary["capture_ms"]["count"] == 3
    assert summary["capture_ms"]["p50_ms"] == 16.0


def test_action_batch_schema_and_safe_execution_in_desktop_run(tmp_path: Path, monkeypatch):
    # Schema validation accepts 1-4 deterministic steps and rejects >4
    parsed = DECISION.validate_json(
        '{"action":"batch","steps":[{"action":"click","target":1},{"action":"type_text","target":1,"text":"hello"}]}'
    )
    assert isinstance(parsed, ActionBatch)
    assert len(parsed.steps) == 2
    assert isinstance(parsed.steps[0], Click)
    assert isinstance(parsed.steps[1], TypeText)

    with pytest.raises(Exception):
        DECISION.validate_json('{"action":"batch","steps":[]}')

    prompt_with_batch = planner_prompt({"mode": "act", "can_act": True, "allow_batch": True, "max_batch_steps": 3, "controls": [{"id": 1}]})
    assert '"action":"batch"' in prompt_with_batch

    # End-to-end DesktopRun executes a 2-step ActionBatch in ONE planning call
    class FakeBatchAdapter:
        def __init__(self):
            self.win = WindowInfo(101, 200, "Notepad", "Draft.txt", 10, 10, 800, 600, True)
            self.focused = False
            self.text = ""

        def system_permissions(self):
            return {"accessibility": True, "screen_recording": True, "all_granted": True}

        def list_displays(self):
            return [SimpleNamespace(display_id="d1", name="Primary", x=0, y=0, width=1920, height=1080, scale=1.0, is_primary=True)]

        def list_windows(self):
            return [self.win]

        def window_present(self, hwnd, pid):
            return hwnd == self.win.hwnd and pid == self.win.pid

        def focus_window(self, hwnd):
            self.win.active = True
            return True

        def inspect_controls(self, hwnd):
            return [
                UIControl("edit-1", "Edit", "Editor", value=self.text, x=40, y=80, width=400, height=120,
                          focused=self.focused, enabled=True, visible=True, multiline=True)
            ]

        def click(self, x, y, *, button="left", double=False):
            self.focused = True
            return True

        def type_into_control(self, win, ctrl, text):
            self.text += text
            return True

        def capture_window_image(self, hwnd, out_path):
            import fitz
            doc = fitz.open()
            page = doc.new_page(width=800, height=600)
            page.get_pixmap(dpi=72).save(str(out_path))
            doc.close()
            return True

    fake = FakeBatchAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=fake)
    ctrl.authorize_window("c-batch", hwnd=101, capture_initial_preview=False)
    req = ChatRequest(conversation_id="c-batch", message="在 Notepad 里输入 hello", provider="openai", model="gpt-4o", mode="agent")

    plans = iter([
        ActionBatch(action="batch", steps=[Click(action="click", target=1), TypeText(action="type_text", target=1, text="hello")]),
        Finish(action="done", summary="已输入 hello"),
    ])
    plan_calls = 0

    async def fake_plan(obs, img):
        nonlocal plan_calls
        plan_calls += 1
        return next(plans)

    run = DesktopRun(ctrl, req, lambda *_: None, planner=fake_plan)
    reply = asyncio.run(run.run("act"))
    assert "hello" in reply
    assert fake.text == "hello"
    # Executed 2 actions (click + type_text) using only 2 total planner calls (1 batch + 1 finish) instead of 3!
    assert plan_calls == 2
    assert "stages" in ctrl._session("c-batch").metrics


def test_key_pool_rest_endpoints(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("ccode.key_pool._dpapi_protect", lambda _: None)
    monkeypatch.setattr("ccode.key_pool._keychain_set", lambda _k, _v: False)
    reset_key_pool_router(store_path=tmp_path / "api_pool.json", autoload=True)
    try:
        from ccode.web import app

        client = TestClient(app)
        r0 = client.get("/api/computer/key-pool")
        assert r0.status_code == 200
        assert r0.json()["summary"]["total"] == 0

        r1 = client.post("/api/computer/key-pool/keys", json={
            "provider": "openai",
            "api_key": "sk-test-api-99887766",
            "label": "Fast-1",
            "role": "fast",
            "model": "gpt-4o-mini",
            "weight": 3,
            "rpm_limit": 90,
        })
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["ok"] is True
        assert body1["key"]["masked"] == "sk-••••7766"
        assert "99887766" not in r1.text
        kid = body1["key"]["key_id"]

        r2 = client.post("/api/computer/key-pool/config", json={
            "enabled": True,
            "fast_provider": "openai",
            "fast_model": "gpt-4o-mini",
            "slow_provider": "gemini",
            "slow_model": "gemini-2.5-pro",
            "max_parallel_workers": 4,
        })
        assert r2.status_code == 200
        assert r2.json()["config"]["enabled"] is True
        assert r2.json()["config"]["max_parallel_workers"] == 4

        r3 = client.post(f"/api/computer/key-pool/keys/{kid}/reset")
        assert r3.status_code == 200

        r4 = client.delete(f"/api/computer/key-pool/keys/{kid}")
        assert r4.status_code == 200
        assert r4.json()["pool"]["summary"]["total"] == 0

        # Invalid provider returns 400
        r_bad = client.post("/api/computer/key-pool/keys", json={"provider": "unknown_prov", "api_key": "sk-12345678"})
        assert r_bad.status_code == 400
    finally:
        reset_key_pool_router(autoload=False)


def test_retryable_error_classification():
    assert classify_retryable_error(TimeoutError("timed out")) == (True, 408, True)
    assert classify_retryable_error(RuntimeError("HTTP 429 rate limit")) == (True, 429, False)
    assert classify_retryable_error(RuntimeError("HTTP 503 overloaded")) == (True, 503, False)
    assert classify_retryable_error(ValueError("bad schema")) == (False, None, False)

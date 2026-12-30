"""Comprehensive tests for Issue #25 (v2.8 performance & stability + CU-18 cold start)."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ccode.runtime.events import (
    EventBus,
    StreamManager,
    StreamTurnState,
    begin_active_approval,
    end_active_approval,
    set_active_stream_manager,
)
from ccode.runtime.retry import (
    RetryBudget,
    RetryPolicy,
    SideEffectGuard,
    is_mutating_tool,
    is_transient_network_error,
    run_with_retry,
)


# ─── 1. CU-18 Cold Start & Lazy Import Hygiene ───────────────────────────────


def test_cold_imports_avoid_heavy_frameworks():
    """Importing account_profile, context_policy, computer_use.agent_loop, and build_info stays lightweight."""
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    script = """
import sys
import ccode.account_profile
assert "starlette" not in sys.modules, "starlette eagerly imported by account_profile"
import ccode.context_policy
assert "pydantic" not in sys.modules, "pydantic eagerly imported by context_policy"
assert "starlette" not in sys.modules, "starlette eagerly imported by context_policy"
import ccode.build_info
assert "BUILD_ID" not in ccode.build_info.__dict__, "BUILD_ID eagerly hashed on import"
from ccode.computer_use import ComputerUseController
from ccode.computer_use.agent_loop import DesktopRun
for forbidden in ("starlette", "fastapi", "pydantic", "fitz", "httpx"):
    assert forbidden not in sys.modules, f"{forbidden} eagerly imported on Computer Use cold path"
print("OK")
"""
    env = {**os.environ, "PYTHONPATH": src_dir}
    out = subprocess.check_output([sys.executable, "-c", script], env=env, text=True)
    assert out.strip() == "OK"


def test_computer_use_lazy_exports_and_build_info_fast_path(monkeypatch):
    import ccode.build_info as bi
    import ccode.computer_use as cu

    assert "ComputerUseController" in cu.__all__
    assert cu.ComputerUseController is not None
    assert "DesktopAdapter" in dir(cu)
    with pytest.raises(AttributeError):
        _ = cu.DoesNotExistSymbol123

    monkeypatch.setenv("CCODE_BUILD_ID", "deadbeef12345678extra")
    assert bi.source_build_id() == "deadbeef12345678"
    assert isinstance(bi.BUILD_ID, str) and len(bi.BUILD_ID) >= 8


def test_cu_cold_start_benchmark_meets_p95_target():
    """Verify real cold-start first_status P95 stays well under 300ms target without dropping samples."""
    from benchmark_cu_status import run_benchmark

    summary = run_benchmark(samples=6)
    assert summary["cold"]["first_status"]["n"] == 6
    assert summary["warm"]["first_status"]["n"] == 6
    assert summary["cold"]["first_status"]["p95_ms"] <= 300.0
    assert summary["warm"]["first_status"]["median_ms"] < 25.0


# ─── 2. Unified Retry Limits & SideEffectGuard ───────────────────────────────


def test_retry_policy_enforces_max_retries():
    calls = 0
    sleeps: list[float] = []

    async def flaky():
        nonlocal calls
        calls += 1
        raise TimeoutError("transient timeout")

    async def fake_sleep(d: float) -> None:
        sleeps.append(d)

    policy = RetryPolicy(max_retries=2, max_total_elapsed_s=60.0, base_delay_s=0.5, max_delay_s=4.0)
    with pytest.raises(TimeoutError):
        asyncio.run(run_with_retry(flaky, policy=policy, sleep_fn=fake_sleep))

    assert calls == 3  # 1 initial + 2 retries
    assert sleeps == [0.5, 1.0]


def test_retry_policy_enforces_max_total_elapsed_duration():
    """Stops retrying immediately when cumulative elapsed duration exceeds max_total_elapsed_s."""
    now = [0.0]
    calls = 0
    sleeps: list[float] = []

    def fake_clock() -> float:
        return now[0]

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)
        now[0] += delay

    async def slow_fail():
        nonlocal calls
        calls += 1
        now[0] += 4.0  # Each failed attempt consumes 4s of wall time
        raise ConnectionError("network drop")

    policy = RetryPolicy(max_retries=10, max_total_elapsed_s=10.0, base_delay_s=1.0, max_delay_s=8.0)
    with pytest.raises(ConnectionError):
        asyncio.run(run_with_retry(slow_fail, policy=policy, sleep_fn=fake_sleep, clock=fake_clock))

    # Attempt 1: 0->4s, sleep 1s (5s). Attempt 2: 5->9s, remaining=1s -> sleep 1s (10s -> budget exhausted -> stop!).
    assert calls == 2
    assert now[0] <= 10.0 + 1e-6
    assert sum(sleeps) <= 10.0


def test_side_effect_guard_blocks_retry_after_output_or_mutation():
    guard = SideEffectGuard()
    assert guard.can_retry() is True

    calls = 0

    async def emit_then_fail():
        nonlocal calls
        calls += 1
        guard.mark_output()
        raise ConnectionError("mid-stream disconnect")

    with pytest.raises(ConnectionError):
        asyncio.run(run_with_retry(emit_then_fail, guard=guard, sleep_fn=lambda _: asyncio.sleep(0)))
    assert calls == 1  # Refused retry because output was already emitted

    guard2 = SideEffectGuard()
    guard2.record_side_effect("project_file_write:a.py")
    assert guard2.can_retry() is False
    assert "side_effect_executed" in guard2.block_reason()

    calls2 = 0

    async def post_side_effect_fail():
        nonlocal calls2
        calls2 += 1
        raise TimeoutError("after write")

    with pytest.raises(TimeoutError):
        asyncio.run(run_with_retry(post_side_effect_fail, guard=guard2, sleep_fn=lambda _: asyncio.sleep(0)))
    assert calls2 == 1


def test_cancelled_error_never_retried():
    calls = 0

    async def cancel_me():
        nonlocal calls
        calls += 1
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run_with_retry(cancel_me, sleep_fn=lambda _: asyncio.sleep(0)))
    assert calls == 1
    assert is_transient_network_error(asyncio.CancelledError()) is False


def test_is_mutating_tool_classification():
    assert is_mutating_tool("project_file_write") is True
    assert is_mutating_tool("project_file_patch") is True
    assert is_mutating_tool("terminal_run") is True
    assert is_mutating_tool("computer_click") is True
    assert is_mutating_tool("browser_click") is True
    assert is_mutating_tool("mcp_create_issue") is True

    assert is_mutating_tool("project_file_read") is False
    assert is_mutating_tool("host_info") is False
    assert is_mutating_tool("browser_snapshot") is False
    assert is_mutating_tool("mcp_list_repos") is False


def test_streaming_provider_retries_before_first_chunk_but_never_after(monkeypatch):
    """OpenAI-compat stream retries 503 before output and emits phases, but NEVER replays after first chunk."""
    from ccode import llm

    class _FakeStreamResp:
        def __init__(self, status_code: int, lines: list[str], fail_after: int | None = None):
            self.status_code = status_code
            self.headers = {"content-type": "text/event-stream"}
            self._lines = lines
            self._fail_after = fail_after
            self.request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aread(self):
            return b"transient error"

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=self.request, response=self)

        async def aiter_lines(self):
            for idx, line in enumerate(self._lines):
                yield line
                if self._fail_after is not None and idx == self._fail_after:
                    raise httpx.ReadError("connection reset mid-stream")

    # Case 1: 503 before first token -> retries once, emits retrying + waiting, succeeds!
    seq1 = [
        _FakeStreamResp(503, []),
        _FakeStreamResp(
            200,
            [
                'data: {"choices":[{"delta":{"content":"hello"},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
                "data: [DONE]",
            ],
        ),
    ]
    attempts1 = 0

    class _FakeClient1:
        def stream(self, *args, **kwargs):
            nonlocal attempts1
            attempts1 += 1
            return seq1[attempts1 - 1]

        async def aclose(self):
            pass

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _fake_session1(*args, **kwargs):
        yield _FakeClient1()

    monkeypatch.setattr(llm, "client_session", _fake_session1)
    monkeypatch.setattr(asyncio, "sleep", lambda _: asyncio.sleep(0))

    provider = llm.OpenAICompatProvider("gpt-4o", "https://api.example.com/v1", api_key="k", provider_id="openai")
    phases: list[str] = []
    provider.set_phase_sink(phases.append)

    async def collect1():
        return [c async for c in provider.stream_chat_tools([{"role": "user", "content": "hi"}], [])]

    chunks1 = asyncio.run(collect1())
    assert attempts1 == 2
    assert "retrying" in phases and "waiting" in phases
    assert "".join(c["delta"] for c in chunks1) == "hello"

    # Case 2: Mid-stream disconnect AFTER first token -> MUST NOT retry!
    attempts2 = 0

    class _FakeClient2:
        def stream(self, *args, **kwargs):
            nonlocal attempts2
            attempts2 += 1
            return _FakeStreamResp(
                200,
                ['data: {"choices":[{"delta":{"content":"partial"},"finish_reason":null}]}'],
                fail_after=0,
            )

        async def aclose(self):
            pass

    @asynccontextmanager
    async def _fake_session2(*args, **kwargs):
        yield _FakeClient2()

    monkeypatch.setattr(llm, "client_session", _fake_session2)

    async def collect2():
        out = []
        async for c in provider.stream_chat_tools([{"role": "user", "content": "hi"}], []):
            out.append(c)
        return out

    with pytest.raises(httpx.ReadError):
        asyncio.run(collect2())
    assert attempts2 == 1  # Zero replay after partial output!


def test_chat_agent_blocks_replaying_executed_mutating_tool(tmp_path, monkeypatch):
    """If a mutating tool (project_file_write) already succeeded, SideEffectGuard refuses replaying the same action."""
    from ccode.api_models import ChatRequest
    from ccode.chat_agent import run_chat_turn
    from ccode.project_files import project_root

    import hashlib
    target_file = tmp_path / "demo.txt"
    target_file.write_text("old", encoding="utf-8")
    old_sha = hashlib.sha256(b"old").hexdigest()

    class _ReplayLlm:
        usage = {}

        def __init__(self):
            self.calls = 0

        def set_phase_sink(self, sink):
            self._sink = sink

        async def chat_tools(self, messages, tools):
            self.calls += 1
            if getattr(self, "_sink", None):
                self._sink("waiting")
            # Model tries to emit the exact same project_file_write twice in a row
            return {
                "content": "",
                "tool_calls": [
                    {
                        "id": f"call-{self.calls}",
                        "type": "function",
                        "function": {
                            "name": "project_file_write",
                            "arguments": json.dumps({
                                "path": "demo.txt",
                                "content": "new content",
                                "expected_sha256": old_sha,
                                "reason": "update demo",
                            }),
                        },
                    }
                ],
            }

    fake_llm = _ReplayLlm()
    req = ChatRequest(
        conversation_id="replay-test",
        message="修改 demo.txt",
        folder_path=str(tmp_path),
        use_tools=True,
        stream=False,
        mode="agent",
    )
    tok = project_root.set(str(tmp_path))
    try:
        res = asyncio.run(
            run_chat_turn(
                req,
                conversations={},
                files={},
                create_llm=lambda **kw: fake_llm,
            )
        )
    finally:
        project_root.reset(tok)
    write_steps = [s for s in res["steps"] if s.get("tool") == "project_file_write"]
    assert len(write_steps) == 1  # Executed ONCE, second replay blocked!
    assert "拒绝自动重放" in str(res["response"])
    assert target_file.read_text(encoding="utf-8") == "new content"


# ─── 3. Full Timing Breakdown & Multi-Kind Overlapping Approval Waits ────────


def test_stream_turn_state_merges_overlapping_approvals_across_all_5_kinds():
    """Overlapping read/terminal/computer_use/browser/sandbox waits are counted ONCE and excluded from active/net times."""
    state = StreamTurnState(
        conversation_id="t-overlap",
        task_id="task-1",
        provider="ollama",
        model="qwen2.5",
        sent_monotonic=100.0,
    )
    # Pre-ack sandbox approval wait: [100.1, 100.6] -> 500ms before ack at 101.0
    t_sb = state.begin_approval("sandbox", "sb1", now=100.1)
    state.end_approval(t_sb, now=100.6)
    state.accepted_monotonic = 101.0  # raw send->ack = 1000ms, minus 500ms pre-ack wait = 500ms!

    # Overlapping read [101.2, 103.2] (2000ms) + terminal [102.0, 104.0] (2000ms) + computer_use [103.5, 105.0] (1500ms)
    # Union = [101.2, 105.0] = 3800ms!
    t_read = state.begin_approval("read", "r1", now=101.2)
    t_term = state.begin_approval("terminal", "tm1", now=102.0)
    state.end_approval(t_read, now=103.2)
    t_cu = state.begin_approval("computer_use", "cu1", now=103.5)
    state.end_approval(t_term, now=104.0)
    state.end_approval(t_cu, now=105.0)

    # First token at 105.5 -> raw ack->ft = 4500ms, minus 3800ms wait = 700ms!
    state.first_token_monotonic = 105.5

    # Browser approval during generation: [106.0, 107.0] (1000ms)
    t_br = state.begin_approval("browser", "br1", now=106.0)
    state.end_approval(t_br, now=107.0)

    state.finished_monotonic = 108.0  # total = 8000ms

    timing = state.timing(now=108.0)
    # Total merged waits: 500 + 3800 + 1000 = 5300ms (NOT 500+2000+2000+1500+1000 = 7000ms!)
    assert timing["total_ms"] == 8000
    assert timing["approval_wait_ms"] == 5300
    assert timing["active_ms"] == 2700
    assert timing["send_to_ack_ms"] == 500
    assert timing["preparation_ms"] == 500
    assert timing["ack_to_first_token_ms"] == 700
    assert timing["after_accept_ms"] == 700
    assert timing["first_token_ms"] == 5500
    assert timing["net_first_token_ms"] == 1200  # 5500 - (500 + 3800)
    assert timing["generation_ms"] == 2500
    assert timing["net_generation_ms"] == 1500  # 2500 - 1000
    assert timing["approval_waits_by_kind"] == {
        "sandbox": 500,
        "read": 2000,
        "terminal": 2000,
        "computer_use": 1500,
        "browser": 1000,
    }


def test_sandbox_network_approval_wait_hooks_into_active_stream_manager(tmp_path):
    from ccode.sandbox import SandboxManager

    bus = EventBus()
    streams = StreamManager(bus)
    prev_mgr = None
    try:
        from ccode.runtime.events import get_active_stream_manager
        prev_mgr = get_active_stream_manager()
        set_active_stream_manager(streams)

        sb = SandboxManager(tmp_path / "sb")
        sb.initialize()
        sb.set_mode("sb-cid", "workspace")

        streams.begin("sb-cid", "task-sb", provider="openai", model="gpt-4o")
        tok = sb.begin_network_approval_wait("sb-cid", "https://api.github.com/repos", purpose="fetch repo")
        assert tok
        sb.grant_network("sb-cid", "https://api.github.com/repos", purpose="fetch repo")
        timing = streams.complete("sb-cid", response="ok")
        assert "sandbox" in timing["approval_waits_by_kind"]
    finally:
        set_active_stream_manager(prev_mgr)


def test_active_approval_helpers_track_overlapping_kinds():
    bus = EventBus()
    streams = StreamManager(bus)
    from ccode.runtime.events import get_active_stream_manager
    prev_mgr = get_active_stream_manager()
    try:
        set_active_stream_manager(streams)
        streams.begin("cid-x", "t-x", provider="ollama", model="m")
        streams.mark_phase("cid-x", "waiting")
        tok1 = begin_active_approval("cid-x", kind="terminal", label="ls")
        tok2 = begin_active_approval("cid-x", kind="computer_use", label="click")
        end_active_approval("cid-x", token=tok1, kind="terminal")
        end_active_approval("cid-x", token=tok2, kind="computer_use")
        streams.emit_delta("cid-x", "hello")
        timing = streams.complete("cid-x", response="hello")
        assert timing["send_to_ack_ms"] is not None
        assert timing["ack_to_first_token_ms"] is not None
        assert timing["net_first_token_ms"] is not None
        assert timing["active_ms"] <= timing["total_ms"]
    finally:
        set_active_stream_manager(prev_mgr)

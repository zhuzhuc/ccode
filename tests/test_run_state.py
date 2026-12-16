from __future__ import annotations

import asyncio
import importlib
from pathlib import Path

import httpx
import pytest


def test_collect_report_merges_and_deduplicates() -> None:
    web = importlib.import_module("ccode.web")
    events = [
        {"kind": "vulnerabilities", "payload": {"vulns": [{"id": "a", "title": "First"}]}},
        {"kind": "vulnerabilities", "payload": {"vulns": [{"id": "a", "title": "First"}, {"id": "b", "title": "Second"}]}},
        {"kind": "report", "payload": {"report": "part one"}},
        {"kind": "report", "payload": {"report": "part two"}},
    ]

    vulnerabilities, report = web.collect_report(events)

    assert [item["id"] for item in vulnerabilities] == ["a", "b"]
    assert report == "part one\n\npart two"


def test_run_store_survives_memory_clear(tmp_path: Path, monkeypatch) -> None:
    web = importlib.import_module("ccode.web")
    monkeypatch.setattr(web, "RUN_DIR", tmp_path)
    monkeypatch.setattr(web, "RUN_INDEX_PATH", tmp_path / "runs.sqlite3")
    web.runs.clear()
    state = web.RunState(
        id="run-1",
        memory_path=tmp_path / "run-1.sqlite3",
        status="completed",
        message="done",
        target="http://127.0.0.1",
        created_at="2026-07-21T12:00:00",
    )

    web.persist_run(state)
    web.runs.clear()
    web.restore_runs()

    restored = web.runs["run-1"]
    assert restored.status == "completed"
    assert restored.target == "http://127.0.0.1"


def test_file_store_survives_memory_clear(tmp_path: Path, monkeypatch) -> None:
    web = importlib.import_module("ccode.web")
    monkeypatch.setattr(web, "UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(web, "UPLOAD_INDEX_PATH", tmp_path / "files.sqlite3")
    web.files.clear()
    file_path = tmp_path / "file-1_sample.txt"
    file_path.write_text("hello", encoding="utf-8")
    info = web.FileInfo(
        id="file-1",
        filename="sample.txt",
        size=5,
        uploaded_at="2026-07-21T12:00:00",
        file_path=file_path,
        file_type="Binary/Data",
        md5="md5",
        sha256="sha256",
    )

    web.persist_file(info)
    web.files.clear()
    web.restore_files()

    restored = web.files["file-1"]
    assert restored.filename == "sample.txt"
    assert restored.file_path == file_path


def test_safe_upload_filename_strips_paths_and_unsafe_chars() -> None:
    web = importlib.import_module("ccode.web")

    assert web.safe_upload_filename("../../weird:name?.txt") == "weird_name_.txt"
    assert web.safe_upload_filename("...") == "upload.bin"


def test_orchestrator_prompt_uses_registry_tool_descriptions(tmp_path: Path) -> None:
    orchestrator_module = importlib.import_module("ccode.orchestrator")
    orchestrator = orchestrator_module.Orchestrator(
        target="http://127.0.0.1",
        model="test-model",
        memory_path=str(tmp_path / "memory.sqlite3"),
        scope_file=None,
        max_steps=3,
        ollama_url="http://127.0.0.1:11434",
    )
    try:
        prompt = orchestrator._build_prompt(1)
    finally:
        orchestrator.memory.close()

    assert "Available tools:\n1. http_request:" in prompt
    assert "run_external_dirscan" in prompt
    assert "=== Discovery Phase ===" not in prompt


def test_scope_gate_is_disabled_by_owner_request() -> None:
    """Scope enforcement was intentionally removed by the project owner.

    The membership check that produced "target is outside authorized scope" is
    gone; CCode now hits whatever URL it is pointed at. These assertions lock
    in the current contract: only URL sanity is enforced, every host resolves to
    allowed, and the `allow_private_networks` flag is still carried through so
    the CLI/Web settings round-trip keeps working.
    """
    scope_module = importlib.import_module("ccode.scope")

    default_scope = scope_module.Scope.from_file(None)
    strict_scope = scope_module.Scope.from_file(None, allow_private_networks=False)

    assert default_scope.allow_private_networks is True
    assert strict_scope.allow_private_networks is False
    # Host membership is no longer filtered — every host is reportable.
    for host in ("192.168.1.10", "10.0.0.5", "example.com", "127.0.0.1"):
        assert default_scope.is_host_allowed(host)
        assert strict_scope.is_host_allowed(host)
    # Loopback stays in the recorded allow-set even though it is unused.
    assert "127.0.0.1" in default_scope.allowed_hosts

    # URL sanity is still enforced so downstream tools never see junk.
    default_scope.assert_url_allowed("http://example.com/admin")
    with pytest.raises(scope_module.ScopeError):
        default_scope.assert_url_allowed("ftp://example.com")
    with pytest.raises(scope_module.ScopeError):
        default_scope.assert_url_allowed("http://")


def test_response_headers_keep_http_header_casing_insensitive() -> None:
    """httpx lowercases header names, so never hand tools a plain dict copy.

    `dict(response.headers)` produced keys like 'server'/'set-cookie', which made
    every `headers.get("Server")` lookup return None — Server banners, Set-Cookie
    fingerprints and X-Powered-By detection all silently came up empty.
    """
    tools_module = importlib.import_module("ccode.tools")

    class _FakeResponse:
        headers = httpx.Headers({"Server": "Apache/2.4.41", "Set-Cookie": "sessionid=abc123"})

    headers = tools_module.response_headers(_FakeResponse())
    assert headers.get("Server") == "Apache/2.4.41"
    assert headers.get("Set-Cookie") == "sessionid=abc123"
    # Document (and lock in) the behaviour that used to break these lookups.
    assert dict(_FakeResponse().headers).get("Server") is None


def test_llm_run_persists_vulnerabilities_when_max_steps_hit(tmp_path: Path) -> None:
    """Hitting max steps must still record findings the same way finish/flag do.

    The report view only renders vulnerabilities that were persisted as a
    "vulnerabilities" event, so omitting it made `/api/runs/{id}/report` return 0
    while the run message boasted "N vulnerabilities found".
    """
    orchestrator_module = importlib.import_module("ccode.orchestrator")
    tools_module = importlib.import_module("ccode.tools")

    class _StubLlm:
        async def complete_json(self, prompt: str) -> dict:
            return {"tool": "note", "reason": "thinking", "message": "nothing to do"}

    orchestrator = orchestrator_module.Orchestrator(
        target="http://127.0.0.1:1",
        model="test-model",
        memory_path=str(tmp_path / "memory.sqlite3"),
        scope_file=None,
        max_steps=1,
        ollama_url="http://127.0.0.1:11434",
    )
    orchestrator.llm = _StubLlm()
    orchestrator.tools.vulnerabilities.append(
        tools_module.Vulnerability(
            title="Missing CSP", severity="medium", description="no CSP header",
            endpoint="http://127.0.0.1:1/", evidence="Server: test", recommendation="add CSP",
        )
    )
    try:
        result = asyncio.run(orchestrator.run())
        assert "1 vulnerabilities found" in result.message
        memory = orchestrator_module.Memory(str(tmp_path / "memory.sqlite3"))
        try:
            kinds = [event.kind for event in memory.events()]
            vuln_events = [e for e in memory.events() if e.kind == "vulnerabilities"]
        finally:
            memory.close()
        assert "vulnerabilities" in kinds
        assert vuln_events[-1].payload["vulns"][0]["title"] == "Missing CSP"
    finally:
        orchestrator.memory.close()
        asyncio.run(orchestrator.tools.close())


def test_integrations_do_not_use_shared_cyberfox_tmp_files() -> None:
    source = Path("src/ccode/integrations.py").read_text(encoding="utf-8")

    assert "/tmp/cyberfox_wordlist.txt" not in source
    assert "/tmp/cyberfox_httpx_targets.txt" not in source
    assert "--output-dir=/tmp/sqlmap" not in source


def test_ffuf_parser_keeps_matches() -> None:
    integrations = importlib.import_module("ccode.integrations")
    result = integrations._parse_ffuf_output(
        '{"results":[{"input":{"FUZZ":"admin"},"status":200,"length":123}]}'
    )

    assert result.word_count == 1
    assert result.matches[0].path == "admin"
    assert result.matches[0].status == 200


def test_cancel_run_marks_running_state_cancelled(tmp_path: Path, monkeypatch) -> None:
    web = importlib.import_module("ccode.web")
    monkeypatch.setattr(web, "RUN_DIR", tmp_path)
    monkeypatch.setattr(web, "RUN_INDEX_PATH", tmp_path / "runs.sqlite3")
    web.runs.clear()
    web.run_tasks.clear()
    state = web.RunState(
        id="run-cancel",
        memory_path=tmp_path / "run-cancel.sqlite3",
        status="running",
        target="http://127.0.0.1",
        created_at="2026-07-21T12:00:00",
    )
    web.runs[state.id] = state
    web.persist_run(state)

    async def never_finishes() -> None:
        await asyncio.sleep(60)

    async def run_case() -> None:
        task = asyncio.create_task(never_finishes())
        web.run_tasks[state.id] = task
        try:
            response = await web.cancel_run(state.id)
            assert response["status"] == "cancelled"
            # Wait for delivery instead of inspecting Task.cancelling() (3.11+).
            done, _ = await asyncio.wait({task}, timeout=1)
            assert task in done and task.cancelled()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run_case())
    web.runs.clear()
    web.restore_runs()

    restored = web.runs[state.id]
    assert restored.status == "cancelled"

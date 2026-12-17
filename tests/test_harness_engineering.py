"""Tests for DeepSeek Harness / Codex-style tool ergonomics and model adaptation."""
import pytest

from ccode.chat_agent import _model_prompt_hint
from ccode.project_files import patch_project_file, project_root, read_project_file, search_project_files
from ccode.tools import PROJECT_TOOL_ARGS, validate_project_action


def test_patch_reports_exact_duplicate_count_and_line_numbers(tmp_path):
    target = tmp_path / "sample.py"
    target.write_text("x = 1\nfoo = 2\nfoo = 2\nfoo = 2\n")
    token = project_root.set(str(tmp_path))
    try:
        sha = read_project_file("sample.py")["sha256"]
        with pytest.raises(ValueError) as exc:
            patch_project_file("sample.py", [{"old_text": "foo = 2", "new_text": "foo = 3"}], sha)
        msg = str(exc.value)
        assert "出现了 3 次" in msg
        assert "[2, 3, 4]" in msg
    finally:
        project_root.reset(token)


def test_patch_reports_zero_match_with_line_hint_and_accepts_old_string_alias(tmp_path):
    target = tmp_path / "app.py"
    target.write_text("def greet():\n    return 'hi'\n")
    token = project_root.set(str(tmp_path))
    try:
        sha = read_project_file("app.py")["sha256"]
        with pytest.raises(ValueError) as exc:
            patch_project_file("app.py", [{"old_text": "def greet():\n  return 'hi'", "new_text": "pass"}], sha)
        assert "出现 0 次" in str(exc.value)
        assert "[1]" in str(exc.value)

        res = patch_project_file(
            "app.py",
            [{"old_string": "    return 'hi'", "new_string": "    return 'hello'"}],
            sha,
        )
        assert res["changed"] is True
        assert "hello" in target.read_text()
    finally:
        project_root.reset(token)


def test_search_project_files_returns_line_numbers_skips_ignored_and_truncates(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("alpha = 1\nneedle_token = 42\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "skip.js").write_text("needle_token = 99\n")
    token = project_root.set(str(tmp_path))
    try:
        res = search_project_files("needle_token", ".")
        assert res["total_matches"] == 1
        assert res["matches"] == ["src/main.py:2: needle_token = 42"]
        assert res["truncated"] is False

        (tmp_path / "src" / "many.txt").write_text("needle_token\n" * 60)
        res2 = search_project_files("needle_token", "src", max_results=10)
        assert res2["truncated"] is True
        assert len(res2["matches"]) == 10
        assert res2["total_matches"] == 61
    finally:
        project_root.reset(token)


def test_project_file_search_is_registered_and_validated():
    assert "project_file_search" in PROJECT_TOOL_ARGS
    action = validate_project_action({"tool": "project_file_search", "reason": "find symbol", "query": "main", "path": "."})
    assert action.tool == "project_file_search"
    assert action.query == "main"


def test_model_prompt_hint_adapts_by_provider_and_model():
    assert "DeepSeek" in _model_prompt_hint("deepseek", "deepseek-reasoner")
    assert "Codex" in _model_prompt_hint("openai", "gpt-4.1")
    assert "project_file_search" in _model_prompt_hint("ollama", "qwen2.5-coder:14b")


def test_usage_tracker_records_and_aggregates_today_month_and_hourly(tmp_path):
    from ccode.usage_tracker import UsageTracker
    tracker = UsageTracker(tmp_path / "usage.sqlite3")
    now = 1_795_000_000.0
    tracker.record(provider="deepseek", model="deepseek-chat", prompt_tokens=1000, completion_tokens=200, cached_tokens=800, duration_ms=1500, conversation_id="c1", ts=now - 120)
    tracker.record(provider="ollama", model="qwen2.5:14b", prompt_tokens=500, completion_tokens=100, cached_tokens=200, duration_ms=900, conversation_id="c2", ts=now - 3600)
    summary = tracker.summary(now=now)
    assert summary["today"]["turns"] == 2
    assert summary["today"]["total_tokens"] == 1800
    assert summary["today"]["cache_hit_rate"] == 67
    assert summary["month"]["total_tokens"] == 1800
    assert len(summary["hourly"]) == 12
    assert sum(summary["hourly"]) == 1800
    assert summary["providers"][0]["provider"] == "deepseek"


def test_parse_ls_supports_chinese_numeric_and_lc_all_c_formats():
    from ccode.chat_support import _parse_ls, is_schema_or_tutorial_dump

    steps = [{
        "tool": "terminal_run",
        "summary": "LC_ALL=C ls -la ~/Desktop",
        "output": (
            "total 16\n"
            "drwxr-xr-x@ 5 Apple staff 160 11 19 16:00 Projects\n"
            "-rw-r--r--  1 Apple staff 2048 11月 19 16:05 notes.md\n"
            "-rw-r--r--  1 Apple staff 512 2026-11-19 16:10 todo.txt\n"
        ),
    }]
    parsed = _parse_ls(steps)
    assert parsed is not None
    cmd, folders, files = parsed
    assert cmd == "LC_ALL=C ls -la ~/Desktop"
    assert folders == ["Projects"]
    assert files == [("notes.md", 2048), ("todo.txt", 512)]

    assert is_schema_or_tutorial_dump(
        '好的，以下是列出的函数调用：\n```json\n{"name": "terminal_logs", "arguments": {"job_id": "string", "reason": "string"}}\n```'
    ) is True
    assert is_schema_or_tutorial_dump(
        "你可以使用以下命令来列出桌面上的文件：\n```bash\nls ~/Desktop\n```"
    ) is True


def test_followup_list_uses_prior_directory_and_replaces_schema_dump(monkeypatch):
    import asyncio
    from ccode import web

    cid = "ls-followup-test"
    key = web.policy.target_id(web.ChatRequest(message="fixture"))
    web.conversations[cid] = [
        {"role": "user", "content": "桌面有哪些文件？", "_origin": key},
        {"role": "assistant", "content": "你可以使用以下命令：\n```bash\nls ~/Desktop\n```", "_origin": key},
    ]
    web.conversation_store.save(cid, web.conversations[cid])

    class FakeModel:
        async def complete_text(self, prompt):
            return '好的，以下是列出的函数调用：\n```json\n{"name": "terminal_logs", "arguments": {"job_id": "string"}}\n```'

    from ccode import tools as tools_mod

    executed = []

    async def fake_execute(self, action):
        executed.append(action)
        return tools_mod.ToolResult(
            ok=True,
            output="total 8\ndrwxr-xr-x 3 Apple staff 96 Nov 19 16:00 CyberFox\n-rw-r--r-- 1 Apple staff 1024 Nov 19 16:00 report.pdf\n",
            metadata={"exit_code": 0},
        )

    monkeypatch.setattr(web, "create_llm", lambda **kw: FakeModel())
    monkeypatch.setattr(tools_mod.ToolRegistry, "execute", fake_execute)

    res = asyncio.run(web.chat(web.ChatRequest(message="你列出来", conversation_id=cid, use_tools=True)))
    import os
    expected_ls = "ls -Force ~/Desktop" if os.name == "nt" else "ls -la ~/Desktop"
    assert any(a.tool == "terminal_run" and expected_ls in (a.command or "") for a in executed)
    assert "CyberFox" in res["response"]
    assert "report.pdf" in res["response"]
    assert "terminal_logs" not in res["response"]

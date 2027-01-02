"""Regression tests for editor launch parsing, Path 1 (draft-to-file) and Path 2 (live Computer Use drafting)."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from ccode.api_models import ChatRequest
from ccode.computer_use import ComputerUseController, SystemDesktopAdapter, UIControl, WindowInfo
from ccode.computer_use import adapter as adapter_mod
from ccode.computer_use.agent_loop import (
    DesktopRun,
    _draft_filename_from_goal,
    _save_editor_draft_file,
    extract_launch_app,
    intent,
    is_editor_compose_goal,
)
from ccode.computer_use.feedback import Receipt
from ccode.computer_use.planner import DesktopPlanner, sanitize_draft_text
from test_computer_use_v013 import FakeDesktopAdapter

CID = "editor-draft-test"


@pytest.mark.parametrize(
    "message, expected_app",
    [
        ("打开系统的记事本写一篇校园言情小说", "记事本"),
        ("打开Notepad写一篇校园言情小说", "Notepad"),
        ("打开系统自带的记事本，写一篇校园言情小说", "记事本"),
        ("打开电脑自带的记事本写一段日记", "记事本"),
        ("打开Windows自带的Notepad写一篇作文", "Notepad"),
        ("open the system Notepad and write a short story", "Notepad"),
        ("open Notepad write a poem", "Notepad"),
        ("打开系统的记事本", "记事本"),
        ("打开系统设置", "系统设置"),
        ("打开Notepad++写一篇日记", "Notepad++"),
        ("打开微信读书", "微信读书"),
        ("打开微信输入法", "微信输入法"),
        ("打开画图画一只猫", "画图"),
        ("打开计算器算1+1", "计算器"),
        ("打开写字板写一篇日记", "写字板"),
        ("打开Typora写博客", "Typora"),
        ("打开记事本并输入 docs/notes.txt", "记事本"),
    ],
)
def test_extract_launch_app_handles_qualifiers_and_compose_verbs(message, expected_app):
    assert extract_launch_app(message) == expected_app


def test_editor_compose_intent_routes_path1_and_path2_cleanly():
    for msg in (
        "打开系统的记事本写一篇校园言情小说",
        "打开Notepad写一篇校园言情小说",
        "open the system Notepad and write a short story",
    ):
        # Computer Use mode -> Path 2 (live window drafting)
        assert intent(ChatRequest(message=msg, sandbox_mode="computer_use")) == "act"
        # Explicit @computer mention -> Path 2 even from workspace mode
        assert intent(ChatRequest(message="@computer " + msg, sandbox_mode="workspace")) == "act"
        # Workspace / Office mode -> Path 1 (save .txt & open in Notepad/TextEdit)
        assert intent(ChatRequest(message=msg, sandbox_mode="workspace")) == "draft_file"
        assert intent(ChatRequest(message=msg, sandbox_mode="office")) == "draft_file"
        # Restricted sandboxes stay blocked
        assert intent(ChatRequest(message=msg, sandbox_mode="read_only")) == "enable"
        assert intent(ChatRequest(message=msg, sandbox_mode="chat_only")) == "enable"
        assert intent(ChatRequest(message=msg, sandbox_mode="isolated")) == "enable"

    # Plain launch without writing stays preview
    assert intent(ChatRequest(message="打开系统的记事本", sandbox_mode="computer_use")) == "preview"
    assert intent(ChatRequest(message="打开系统的记事本", sandbox_mode="workspace")) == "preview"

    # Explicit literal input stays "act" (never treated as free-form compose)
    assert not is_editor_compose_goal("打开记事本并输入 docs/notes.txt")
    assert intent(ChatRequest(message="打开记事本并输入 docs/notes.txt", sandbox_mode="workspace")) == "act"

    # Follow-up write prompt on an already-authorized Notepad window routes to Path 2,
    # while a non-editor authorized window (e.g. Chrome) does not hijack writing prompts.
    assert intent(
        ChatRequest(message="写一篇校园言情小说", sandbox_mode="computer_use"),
        has_authorized_window=True,
        authorized_app="Notepad.exe",
    ) == "act"
    assert intent(
        ChatRequest(message="写一篇校园言情小说", sandbox_mode="computer_use"),
        has_authorized_window=True,
        authorized_app="chrome.exe",
    ) == ""


def test_sanitize_draft_text_and_safe_filename_generation(tmp_path):
    raw = "<think>构思角色和情节...</think>\n```txt\n第一章 梧桐树下\r\n\r\n\r\n九月的风吹过操场。\x07\n```"
    cleaned = sanitize_draft_text(raw)
    assert "<think>" not in cleaned
    assert "```" not in cleaned
    assert "\x07" not in cleaned
    assert cleaned == "第一章 梧桐树下\n\n九月的风吹过操场。"

    assert _draft_filename_from_goal("打开记事本写一篇校园言情小说并保存为 novel.txt") == "novel.txt"
    assert _draft_filename_from_goal("打开记事本写一篇校园言情小说并保存为 ../../evil.txt").startswith("校园言情小说_")
    assert _draft_filename_from_goal("打开系统的记事本写一篇校园言情小说").startswith("校园言情小说_")

    first = _save_editor_draft_file("正文一", goal="打开记事本写一篇故事并保存为 novel.txt", folder_path=str(tmp_path))
    second = _save_editor_draft_file("正文二", goal="打开记事本写一篇故事并保存为 novel.txt", folder_path=str(tmp_path))
    assert first.name == "novel.txt" and second.name == "novel_1.txt"
    assert first.read_text(encoding="utf-8") == "正文一\n"
    assert second.read_text(encoding="utf-8") == "正文二\n"


def test_receipt_verifies_truncated_multiline_notepad_and_dirty_title(monkeypatch):
    monkeypatch.setattr(adapter_mod, "sys", SimpleNamespace(platform="win32"))
    win = WindowInfo(101, 22, "Notepad.exe", "无标题 - 记事本", 100, 100, 800, 600, active=True)
    doc = UIControl("uia-1", "ControlType.Document", "文本编辑器", value="", x=110, y=150, width=760, height=500, focused=True, multiline=True)
    long_novel = "第一章 初见\n\n" + ("九月的风掠过教学楼后的梧桐树，林知夏抱着一摞画稿转过楼梯口。" * 8)
    receipt = Receipt.before("type_text", win, [doc], doc, text=long_novel)

    # Simulate Windows 11 RichEditD2DPT readback: 120-char truncation, CR line endings, and "*" dirty title
    truncated_cr = long_novel.replace("\n", "\r")[:120].rstrip("\r")
    dirty_win = replace(win, title="*无标题 - 记事本")
    doc_after = replace(doc, value=truncated_cr)
    assert receipt.compare([doc_after], dirty_win)[0] == "verified"

    # Unrelated content must still be rejected even with dirty title
    wrong_doc = replace(doc, value="完全不相关的文本")
    assert receipt.compare([wrong_doc], dirty_win)[0] == "window_changed"

    # Non-editor apps must never bypass title change check
    chrome = WindowInfo(202, 33, "chrome.exe", "New Tab", 100, 100, 800, 600, active=True)
    chrome_receipt = Receipt.before("type_text", chrome, [doc], doc, text="abc")
    assert chrome_receipt.compare([replace(doc, value="abc")], replace(chrome, title="Other Tab"))[0] == "window_changed"


def test_windows_multiline_document_uses_clipboard_paste_and_open_target_app(monkeypatch):
    from ccode import windows_tools

    desktop = SystemDesktopAdapter()
    win = WindowInfo(101, 22, "Notepad.exe", "无标题 - 记事本", 0, 0, 800, 600, active=True)
    doc = UIControl("uia-1", "ControlType.Document", "文本编辑器", x=10, y=40, width=700, height=500, focused=True, multiline=True)
    single = UIControl("uia-2", "ControlType.Edit", "单行框", x=10, y=40, width=300, height=30, focused=True, multiline=False)

    monkeypatch.setattr(adapter_mod, "os", SimpleNamespace(name="nt"))
    pasted: list[str] = []
    monkeypatch.setattr(desktop, "_win_type_via_clipboard", lambda w, t, sensitive=False: pasted.append(t) or True)
    assert desktop.type_into_control(win, doc, "第一段\n\n第二段") is True
    assert pasted == ["第一段\n\n第二段"]
    # Single-line field refuses newlines
    assert desktop.type_into_control(win, single, "第一段\n第二段") is False

    # windows_tools.open_target(..., app="notepad") spawns notepad.exe with the file path
    launched_cmds: list[list[str]] = []
    monkeypatch.setattr(windows_tools, "_require_windows", lambda: None)
    monkeypatch.setattr(
        windows_tools.subprocess,
        "Popen",
        lambda cmd, **kw: launched_cmds.append(list(cmd)) or SimpleNamespace(pid=1234),
    )
    res = windows_tools.open_target(r"C:\tmp\novel.txt", app="notepad")
    assert res["ok"] is True and res["mode"] == "open_with_app"
    assert launched_cmds == [["notepad.exe", r"C:\tmp\novel.txt"]]


@pytest.mark.parametrize(
    "prompt, expected_launch",
    [
        ("打开系统的记事本写一篇校园言情小说", "记事本"),
        ("打开Notepad写一篇校园言情小说", "Notepad"),
    ],
)
def test_path2_live_computer_use_composes_into_notepad_with_truncated_readback(tmp_path, monkeypatch, prompt, expected_launch):
    monkeypatch.setattr(adapter_mod, "sys", SimpleNamespace(platform="win32"))
    adapter = FakeDesktopAdapter()
    win = WindowInfo(101, 2001, "Notepad.exe", "无标题 - 记事本", 100.0, 100.0, 800.0, 600.0, active=True)
    doc = UIControl(
        "uia-doc",
        "ControlType.Document",
        "文本编辑器",
        value="",
        x=120,
        y=160,
        width=760,
        height=500,
        focused=False,  # Deliberately unfocused to verify auto-focus click before typing
        enabled=True,
        multiline=True,
    )
    adapter.windows = [win]
    adapter.controls = {101: [doc]}
    launches: list[str] = []
    adapter.launch_app = lambda query: launches.append(query) or win

    def fake_click(x, y, **kw):
        adapter.click_calls.append((x, y))
        adapter.controls[101][0].focused = True
        return True

    def fake_type_into(w, ctrl, text):
        adapter.type_calls.append(text)
        # Simulate Win11 Notepad 120-char UIA readback truncation + dirty title "*"
        adapter.controls[101][0].value = ((ctrl.value or "") + text).replace("\n", "\r")[:120].rstrip("\r")
        adapter.windows[0].title = "*无标题 - 记事本"
        return True

    adapter.click = fake_click
    adapter.type_into_control = fake_type_into

    novel = "第一章 初秋操场\n\n" + ("九月的阳光穿过教学楼旁的香樟树叶，落在林知夏摊开的素描本上。" * 6)

    async def fake_draft(goal, *, app_label="Notepad"):
        assert app_label == "Notepad"
        return f"<think>先构思</think>\n{novel}"

    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    req = ChatRequest(
        conversation_id=CID,
        message=prompt,
        sandbox_mode="computer_use",
        provider="ollama",
        model="qwen3-abliterated:30b",
        stream=True,
    )
    approvals: list[str] = []

    def report(phase, _detail):
        if phase == "approval":
            approvals.extend(c["action"] for c in ctrl.approvals.pending_for(CID))

    run = DesktopRun(ctrl, req, report, draft_generator=fake_draft)
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "completed"
    assert launches == [expected_launch]
    assert approvals == []  # Explicit app single-task grant requires zero extra approvals
    assert len(adapter.click_calls) == 1  # Focused the editor control automatically
    assert adapter.type_calls == [novel]
    assert "Notepad" in reply and "第一章 初秋操场" in reply
    assert ctrl._session(CID).authorized_title == "*无标题 - 记事本"


def test_path2_refuses_overwriting_existing_long_document_and_sensitive_drafts(tmp_path, monkeypatch):
    monkeypatch.setattr(adapter_mod, "sys", SimpleNamespace(platform="win32"))
    adapter = FakeDesktopAdapter()
    win = WindowInfo(101, 2001, "Notepad.exe", "已有笔记.txt - 记事本", 100.0, 100.0, 800.0, 600.0, active=True)
    long_existing = "已有内容" * 40
    adapter.windows = [win]
    adapter.controls = {
        101: [UIControl("uia-doc", "ControlType.Document", "文本编辑器", value=long_existing, x=120, y=160, width=760, height=500, focused=True, multiline=True)]
    }
    adapter.launch_app = lambda query: win
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    req = ChatRequest(conversation_id=CID, message="打开系统的记事本写一篇校园言情小说", sandbox_mode="computer_use", stream=True)

    async def should_not_generate(*a, **kw):
        pytest.fail("draft generator should not be invoked when editor already holds a long document")

    run = DesktopRun(ctrl, req, lambda *_: None, draft_generator=should_not_generate)
    reply = asyncio.run(run.run("act"))
    assert run.status == "failed" and "Ctrl+N" in reply and not adapter.type_calls

    # Empty editor + sensitive generated draft -> blocked before typing
    adapter.controls[101][0].value = ""
    ctrl2 = ComputerUseController(base_dir=tmp_path / "s2", adapter=adapter)

    async def leaky_draft(*a, **kw):
        return "密码：12345678"

    run2 = DesktopRun(ctrl2, req, lambda *_: None, draft_generator=leaky_draft)
    reply2 = asyncio.run(run2.run("act"))
    assert run2.status == "failed" and "敏感" in reply2 and not adapter.type_calls


def test_path1_workspace_draft_file_saves_utf8_and_opens_notepad_without_switching_mode(tmp_path, monkeypatch):
    import uuid
    from ccode import llm, web

    monkeypatch.setattr(adapter_mod, "sys", SimpleNamespace(platform="win32"))

    cid = "draft-file-" + uuid.uuid4().hex
    adapter = FakeDesktopAdapter()
    opened: list[tuple[str, Path]] = []
    adapter.open_file_in_app = lambda app_q, path: opened.append((app_q, Path(path))) or True
    adapter.launch_app = lambda query: pytest.fail("Path 1 should open the saved file directly, not live-authorize a blank window")
    ctrl = ComputerUseController(base_dir=tmp_path / "cu", adapter=adapter)
    monkeypatch.setattr(web, "computer_use", ctrl)

    novel = "第一章 图书馆的偶遇\n\n秋日的阳光斜照在靠窗的木桌上，林知夏合上了手里的素描本。"
    ollama_payloads: list[dict] = []

    async def fake_post(self, url, payload, **kw):
        ollama_payloads.append(payload)
        return httpx.Response(
            200,
            json={
                "message": {"content": f"<think>思考中</think>\n{novel}"},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 20,
                "eval_count": 80,
            },
        )

    monkeypatch.setattr(llm.LLMProvider, "_post_with_retry", fake_post)
    workspace_dir = tmp_path / "workspace"
    workspace_dir.mkdir()

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
            response = await client.post(
                "/api/chat",
                json={
                    "conversation_id": cid,
                    "message": "打开系统的记事本写一篇校园言情小说并保存为 campus_story.txt",
                    "sandbox_mode": "workspace",
                    "folder_path": str(workspace_dir),
                    "provider": "ollama",
                    "model": "qwen3-abliterated:30b",
                },
            )
            response.raise_for_status()
            return response.json()

    result = asyncio.run(scenario())
    assert result["status"] == "completed"
    assert result["sandbox_mode"] == "workspace"
    assert web.sandbox.get_mode(cid) == "workspace"
    assert len(ollama_payloads) == 1
    assert "format" not in ollama_payloads[0]  # Prose drafting must NOT force JSON schema format
    assert len(opened) == 1 and opened[0][0] == "记事本"
    saved_path = opened[0][1]
    assert saved_path.parent == workspace_dir.resolve()
    assert saved_path.name == "campus_story.txt"
    assert saved_path.read_text(encoding="utf-8") == novel + "\n"
    assert "campus_story.txt" in result["response"] and "Notepad" in result["response"]

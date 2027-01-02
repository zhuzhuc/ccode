"""Agentic chat loop: the model can call tools (terminal) mid-conversation."""
import asyncio
import os

from ccode import web as webmod


class FakeLlm:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0
        self.prompts = []

    async def complete_text(self, prompt):
        self.calls += 1
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_extract_tool_call_fenced_and_bare() -> None:
    assert webmod._extract_tool_call("hello") is None
    assert webmod._extract_tool_call('noise {"a": 1} noise') is None
    data = webmod._extract_tool_call(
        '```json\n{"tool": "terminal_run", "reason": "r", "command": "ls"}\n```')
    assert data and data["tool"] == "terminal_run"
    data = webmod._extract_tool_call('{"tool": "finish", "reason": "done"}')
    assert data and data["tool"] == "finish"


def test_chat_runs_terminal_tool_then_answers(monkeypatch) -> None:
    fake = FakeLlm([
        '```json\n{"tool": "terminal_run", "reason": "check echo", '
        '"command": "echo agent-loop-ok"}\n```',
        "最终回答：命令执行成功。",
    ])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    request = webmod.ChatRequest(message="帮我跑个命令", model="fake")
    result = asyncio.run(webmod.chat(request))
    assert result["tool_calls"] == 1
    # DeepSeek-harness order: a 思考 step first, then the command.
    assert result["steps"][0]["type"] == "think"
    step = result["steps"][1]
    assert step["tool"] == "terminal_run"
    assert step["ok"] is True
    assert "agent-loop-ok" in step["output"]
    assert step["duration_ms"] >= 0
    assert "最终回答" in result["response"]
    assert fake.calls == 2
    # The observation must be in the conversation for the next turn.
    conv = webmod.conversations[result["conversation_id"]]
    assert any(m["role"] == "observation" and "agent-loop-ok" in m["content"] for m in conv)


def test_chat_invalid_action_gets_feedback_and_recovers(monkeypatch) -> None:
    fake = FakeLlm([
        '```json\n{"tool": "terminal_run"}\n```',  # missing reason -> invalid
        '```json\n{"tool": "terminal_run", "reason": "fixed", '
        '"command": "echo recovered"}\n```',
        "回答完成。",
    ])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    request = webmod.ChatRequest(message="跑命令", model="fake")
    result = asyncio.run(webmod.chat(request))
    assert result["tool_calls"] == 1
    tool_steps = [s for s in result["steps"] if s.get("type") != "think"]
    assert "recovered" in tool_steps[0]["output"]
    assert "回答完成" in result["response"]


def test_chat_plain_text_without_tools(monkeypatch) -> None:
    fake = FakeLlm(["直接文本回答。"])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    request = webmod.ChatRequest(message="hi", model="fake", use_tools=False)
    result = asyncio.run(webmod.chat(request))
    assert result["tool_calls"] == 0
    assert "直接文本回答" in result["response"]


# ─── Answer quality guards (small-model failure modes) ───────────────────────

LS_OUTPUT = """total 194568
drwx------@  60 Apple  staff      1920 Nov  1 14:48 .
drwxr-x---+ 285 Apple  staff      9120 Nov  2 20:40 ..
-rw-r--r--@   1 Apple  staff     83972 Oct 31 16:11 .DS_Store
drwxr-xr-x@  15 Apple  staff       480 Jul 21 16:37 1
-rw-r--r--@   1 Apple  staff   2251700 Oct 31 14:27 WPScan.docx
-rw-r--r--@   1 Apple  staff  74280810 Oct 31 15:25 hy.zip
[exit 0 · 102ms · cwd /Users/Apple/Desktop/CCode]"""


def _ls_steps():
    return [{"tool": "terminal_run", "summary": "ls -la ~/Desktop",
             "ok": True, "output": LS_OUTPUT, "duration_ms": 102}]


def test_parse_ls_separates_folders_and_files() -> None:
    command, folders, files = webmod._parse_ls(_ls_steps())
    assert command == "ls -la ~/Desktop"
    assert folders == ["1"]
    assert [name for name, _ in files] == [".DS_Store", "WPScan.docx", "hy.zip"]
    assert webmod._parse_ls([]) is None


def test_format_ls_answer_is_a_readable_list() -> None:
    text = webmod._format_ls_answer(_ls_steps(), chinese=True)
    assert "共 4 项" in text
    assert "📁 1/" in text
    assert "hy.zip" in text
    assert "MB" in text                     # human-readable sizes
    assert "total 194568" not in text       # raw ls noise is gone


def test_ls_covered_detects_off_topic_answers() -> None:
    steps = _ls_steps()
    assert webmod._ls_covered("桌面有 1、WPScan.docx、hy.zip、.DS_Store", steps) is True
    assert webmod._ls_covered("CCode 是一个网页浏览器，支持扩展…", steps) is False
    # A partial list is not a list when the user asked for everything.
    partial = "1 和 WPScan.docx"
    assert webmod._ls_covered(partial, steps, strict=False) is False
    assert webmod._ls_covered(
        "1、WPScan.docx、hy.zip、.DS_Store 共 4 项", steps, strict=True) is True


def test_raw_json_answer_is_unusable() -> None:
    steps = _ls_steps()
    assert webmod._answer_unusable('{"files": [{"name": "a"}]}', steps) is True
    assert webmod._answer_unusable("", steps) is True
    grounded = ("桌面的 4 项内容里，1 是文件夹，WPScan.docx 和 hy.zip 是文件，"
                "另有 .DS_Store 隐藏文件，整体以课程报告与代码目录为主。")
    assert webmod._answer_unusable(grounded, steps) is False


def test_needs_data_rewrite_flags_dodges() -> None:
    steps = _ls_steps()
    assert webmod._needs_data_rewrite("好的，请提供路径", steps) is True
    assert webmod._needs_data_rewrite(
        "1 是文件夹，WPScan.docx 与 hy.zip 是文件，另有 .DS_Store", steps) is False
    # Long cwd/archive footers must not inflate a short command's real stdout into a rewrite.
    long_footer_steps = [{
        "tool": "terminal_run",
        "summary": "printf ccode-eval-ok",
        "ok": True,
        "output": (
            "$ printf ccode-eval-ok\nccode-eval-ok\n"
            "[exit 0 · 4ms · cwd /private/var/folders/s6/" + "a" * 160 + "/terminal_evidence]\n"
            "[Archived output: tool_output_read(log_id=\"1234567890abcdef1234567890abcdef\", offset=0); offsets count characters.]"
        ),
    }]
    assert webmod._needs_data_rewrite("ccode-eval-ok", long_footer_steps) is False
    raw = webmod._raw_output_answer(long_footer_steps, chinese=True)
    assert "ccode-eval-ok" in raw
    assert "[exit 0" not in raw and "[Archived output:" not in raw


def test_tool_schemas_are_valid_function_definitions() -> None:
    schemas = webmod._tool_schemas([
        {"tool": "terminal_run", "description": "run a command",
         "args": {"command": "ls -la"}},
        {"tool": "finish", "description": "stop", "args": {}},
    ])
    assert len(schemas) == 1                      # finish is not offered
    fn = schemas[0]["function"]
    assert fn["name"] == "terminal_run"
    assert "command" in fn["parameters"]["properties"]
    assert fn["parameters"]["required"] == ["reason"]


# ─── Round 6: dodge / placeholder-path / deterministic-listing guards ────────

def test_is_dodge_detects_greeting_deflections() -> None:
    assert webmod._is_dodge("你好！请告诉我你需要我做什么。") is True
    assert webmod._is_dodge("请问你需要我做什么？") is True
    assert webmod._is_dodge("我能帮你做点什么？") is True
    assert webmod._is_dodge("好的，请提供路径。") is True
    # A real answer — even short — is not a dodge.
    assert webmod._is_dodge("桌面上共有 58 个文件。") is False
    assert webmod._is_dodge("") is False


def test_chat_placeholder_path_is_rejected_and_answer_synthesised(monkeypatch, tmp_path) -> None:
    """The reported failure: model calls host_file_list with a template path
    then greets. The loop must bounce the placeholder, run a real ls, and the
    user must get the actual listing."""
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    (desktop / "alpha.txt").write_text("a", encoding="utf-8")
    (desktop / "beta.md").write_text("b", encoding="utf-8")
    (desktop / "gamma").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    fake = FakeLlm([
        '```json\n{"tool": "host_file_list", "reason": "list desktop", '
        '"path": "/Users/your_username/Desktop"}\n```',
        "你好！请问你需要我做什么？",
        "好的。",
    ])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    request = webmod.ChatRequest(message="我桌面上有什么文件", model="fake")
    result = asyncio.run(webmod.chat(request))
    # The placeholder call was rejected (recorded as a failed step).
    rejected = [s for s in result["steps"]
                if s["tool"] == "host_file_list" and not s["ok"]]
    assert rejected, "placeholder call should be recorded as failed"
    assert "PLACEHOLDER" in rejected[0]["output"]
    # A real listing step exists and carries actual directory data.
    ls_steps = [s for s in result["steps"]
                if s["ok"] and str(s.get("summary") or "").startswith("ls")]
    assert ls_steps, "deterministic fallback must run a real ls"
    assert "Desktop" in str(ls_steps[-1]["summary"]) or "~" in str(ls_steps[-1]["summary"])
    # The final answer enumerates real entries, not a greeting.
    assert "你好" not in result["response"]
    assert result["response"].count("📄") + result["response"].count("📁") >= 3


def test_ls_answer_unusable_greeting_triggers_repair_path() -> None:
    steps = _ls_steps()
    assert webmod._answer_unusable("你好！请问你需要我做什么？", steps) is True


# ─── Round 8: DeepSeek-harness live process feed (think + progress) ──────────

def test_think_step_precedes_each_command(monkeypatch) -> None:
    fake = FakeLlm([
        '先查看桌面内容，再决定如何回答。\n```json\n{"tool": "terminal_run", '
        '"reason": "list desktop", "command": "ls -la ~/Desktop"}\n```',
        "桌面内容如上。",
    ])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    request = webmod.ChatRequest(message="桌面上有什么", model="fake",
                                 conversation_id="think-feed-1")
    result = asyncio.run(webmod.chat(request))
    think = result["steps"][0]
    assert think["type"] == "think"
    assert think["summary"] == "list desktop"  # concise action rationale
    assert result["steps"][1]["tool"] == "terminal_run"
    assert result["tool_calls"] == 1                 # think steps don't count


def test_think_step_synthesises_plan_from_reason(monkeypatch) -> None:
    """Bare-JSON replies (no prose) still get a 思考 row: the declared plan."""
    fake = FakeLlm([
        '```json\n{"tool": "terminal_run", "reason": "list desktop", '
        '"command": "ls -la ~/Desktop"}\n```',
        "好。",
    ])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    request = webmod.ChatRequest(message="桌面", model="fake")
    result = asyncio.run(webmod.chat(request))
    think = result["steps"][0]
    assert think["type"] == "think"
    assert "list desktop" in think["summary"]
    assert "ls -la" in result["steps"][1]["summary"]


def test_reasoning_text_strips_json_and_keeps_prose() -> None:
    assert webmod._reasoning_text("") == ""
    assert webmod._reasoning_text('{"tool": "finish"}') == ""
    prose = webmod._reasoning_text(
        '用户要列桌面。```json\n{"tool": "terminal_run", "command": "ls"}\n```')
    assert "用户要列桌面" in prose and "tool" not in prose


def test_progress_feed_records_steps_and_done(monkeypatch) -> None:
    fake = FakeLlm([
        '```json\n{"tool": "terminal_run", "reason": "echo", '
        '"command": "echo feed-ok"}\n```',
        "完成。",
    ])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    cid = "progress-feed-1"
    # Feed starts empty for a fresh conversation.
    assert webmod._chat_progress.get(cid) is None
    result = asyncio.run(webmod.chat(
        webmod.ChatRequest(message="跑", model="fake", conversation_id=cid)))
    entry = webmod._chat_progress[cid]
    assert entry["done"] is True
    kinds = [s.get("type") for s in entry["steps"]]
    assert kinds == ["think", "tool_start", None]
    assert entry["steps"][1]["call_id"] == entry["steps"][2]["call_id"]
    assert len(entry["steps"]) == len(result["steps"]) + 1


def test_greeting_never_enters_tool_loop_even_when_tools_enabled(monkeypatch):
    fake = FakeLlm(['```json\n{"tool":"note","reason":"greet","message":"Hello!"}\n```'])
    monkeypatch.setattr(webmod, 'create_llm', lambda **kw: fake)
    result = asyncio.run(webmod.chat(webmod.ChatRequest(message='hello', model='fake', use_tools=True)))
    assert result['response'] == 'Hello!'
    assert result['steps'] == []
    assert result['tool_calls'] == 0
    assert fake.calls == 1
    assert 'Available tools:' not in fake.prompts[0]


def test_note_and_finish_are_not_executed_steps(monkeypatch):
    for tool in ['note', 'finish']:
        fake = FakeLlm(['{"tool":"' + tool + '","reason":"answer","message":"这是直接回答。"}'])
        monkeypatch.setattr(webmod, 'create_llm', lambda **kw: fake)
        result = asyncio.run(webmod.chat(webmod.ChatRequest(message='请直接回答', model='fake')))
        assert result['response'] == '这是直接回答。'
        assert result['steps'] == []
        assert result['tool_calls'] == 0


def test_chat_stream_sends_public_deltas_and_final_result(monkeypatch):
    import httpx
    class Streaming:
        async def stream_text(self, prompt):
            for part in ['Hello', ', world', '!']:
                yield part
    monkeypatch.setattr(webmod, 'create_llm', lambda **kw: Streaming())
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=webmod.app),base_url='http://test') as client:
            response = await client.post('/api/chat/stream',json={'message':'hello','use_tools':True})
            assert response.headers['content-type'].startswith('text/event-stream')
            assert response.text.count('event: delta') == 3
            assert 'event: step' not in response.text
            assert 'event: done' in response.text
            assert 'Hello, world!' in response.text
    asyncio.run(scenario())


def test_inline_approval_resumes_and_denial_does_not_execute(tmp_path, monkeypatch):
    import shlex
    from ccode.terminal import get_terminal
    async def scenario(allow):
        marker = tmp_path / ('allow-file' if allow else 'deny-file')
        marker.write_text('test')
        if os.name == 'nt':
            command = f"Remove-Item -LiteralPath '{marker}'; Write-Output approval-result"
        else:
            marker.chmod(0o600)
            command = 'chmod u+x ' + shlex.quote(str(marker)) + '; printf approval-result'
        import json
        fake = FakeLlm([json.dumps({'tool':'terminal_run','reason':'test approval','command':command}),
                        '返回 approval-result。' if allow else '操作已拒绝，命令没有执行。'])
        monkeypatch.setattr(webmod, 'create_llm', lambda **kw: fake)
        cid = 'inline-' + str(allow)
        terminal = get_terminal(cid)
        terminal.policy = 'safe'
        task = asyncio.create_task(webmod.chat(webmod.ChatRequest(message='请执行命令',model='fake',conversation_id=cid)))
        for _ in range(200):
            if terminal.pending:
                break
            await asyncio.sleep(.01)
        assert terminal.pending
        entry_id = next(iter(terminal.pending))
        assert not task.done()
        await webmod.terminal_approve(webmod.TerminalApproveRequest(session_id=cid,id=entry_id,allow=allow))
        result = await asyncio.wait_for(task,2)
        actions = [s for s in result['steps'] if s.get('type') != 'think']
        assert len(actions) == 1
        assert actions[0]['status'] == ('completed' if allow else 'denied')
        if os.name == 'nt':
            assert (not marker.exists()) is allow
        else:
            assert bool(marker.stat().st_mode & 0o100) is allow
    asyncio.run(scenario(True))
    asyncio.run(scenario(False))


def test_stop_while_waiting_for_approval_removes_pending_command(monkeypatch):
    from ccode.terminal import get_terminal
    async def scenario():
        fake = FakeLlm(['{"tool":"terminal_run","reason":"needs approval","command":"chmod u+x ."}'])
        monkeypatch.setattr(webmod,'create_llm',lambda **kw:fake)
        cid='stop-pending-approval'
        terminal=get_terminal(cid); terminal.policy='safe'
        task=asyncio.create_task(webmod.chat(webmod.ChatRequest(message='执行命令',model='fake',conversation_id=cid)))
        for _ in range(200):
            if terminal.pending:
                break
            await asyncio.sleep(.01)
        assert terminal.pending
        entry_id=next(iter(terminal.pending))
        await webmod.cancel_chat(cid)
        result=await task
        assert result['status']=='cancelled'
        assert not terminal.pending
        assert webmod._chat_progress[cid]['steps'][-1]['status']=='cancelled'
        assert not terminal.approve(entry_id,True)['ok']
    asyncio.run(scenario())


def test_everyday_conversation_does_not_load_tool_catalogue(monkeypatch):
    fake = FakeLlm(['可以，我们聊聊。'])
    monkeypatch.setattr(webmod, 'create_llm', lambda **kw: fake)
    result = asyncio.run(webmod.chat(webmod.ChatRequest(message='今天心情不错，想聊聊天', model='fake')))
    assert result['tool_calls'] == 0
    assert 'Available tools:' not in fake.prompts[0]


def test_named_home_config_is_read_instead_of_returning_template_json(tmp_path, monkeypatch):
    from ccode import chat_agent
    from ccode.chat_support import may_need_tools, requested_home_file
    assert may_need_tools('我的vimrc')
    assert requested_home_file('看看我的zhsrc').replace('\\', '/').endswith('/.zshrc')
    config = tmp_path / '.vimrc'
    config.write_text('set number\nset expandtab\n')
    monkeypatch.setattr(chat_agent, 'requested_home_file', lambda message: str(config))
    fake = FakeLlm(['该配置启用了行号和空格缩进。'])
    monkeypatch.setattr(webmod, 'create_llm', lambda **kw: fake)
    result = asyncio.run(webmod.chat(webmod.ChatRequest(message='我的vimrc', model='fake')))
    actions = [s for s in result['steps'] if s.get('type') != 'think']
    assert len(actions) == 1 and actions[0]['tool'] == 'host_file_read'
    assert 'set number' in actions[0]['output']
    assert 'set number\nset expandtab\n' in result['response']
    assert '```vim' in result['response']
    assert 'your_username' not in result['response']
    assert fake.calls == 0


def test_steer_discards_inflight_answer_and_preserves_context(monkeypatch):
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        class SlowLlm(FakeLlm):
            async def complete_text(self, prompt):
                result = await super().complete_text(prompt)
                if self.calls == 1:
                    started.set()
                    await release.wait()
                return result
        fake = SlowLlm(['stale answer', '已按补充要求回答。'])
        monkeypatch.setattr(webmod, 'create_llm', lambda **kw: fake)
        cid = 'steer-' + __import__('uuid').uuid4().hex
        task = asyncio.create_task(webmod.chat(webmod.ChatRequest(
            conversation_id=cid, message='解释一下', model='fake', use_tools=False)))
        await started.wait()
        assert await webmod.steer_chat(cid, webmod.SteerRequest(message='用中文简短回答')) == {'status': 'accepted'}
        release.set()
        result = await task
        assert result['response'] == '已按补充要求回答。'
        assert '用中文简短回答' in fake.prompts[1]
        assert [m['content'] for m in webmod.conversations[cid] if m['role'] == 'user'] == ['解释一下', '用中文简短回答']
        assert cid not in webmod._chat_steering
    asyncio.run(scenario())


def test_stream_steer_resets_partial_answer(monkeypatch):
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        class StreamLlm:
            calls = 0
            async def stream_text(self, prompt):
                self.calls += 1
                if self.calls == 1:
                    yield '旧的部分'
                    started.set()
                    await release.wait()
                    yield '旧答案'
                else:
                    assert '补充要求' in prompt
                    yield '新的回答'
        fake = StreamLlm()
        monkeypatch.setattr(webmod, 'create_llm', lambda **kw: fake)
        cid = 'steer-stream-' + __import__('uuid').uuid4().hex
        task = asyncio.create_task(webmod.chat(webmod.ChatRequest(
            conversation_id=cid, message='你好', model='fake', use_tools=False, stream=True)))
        await started.wait()
        await webmod.steer_chat(cid, webmod.SteerRequest(message='补充要求'))
        release.set()
        result = await task
        assert result['response'] == '新的回答'
        assert webmod._chat_progress[cid]['deltas'] == ['旧的部分', {'reset': True}, '新的回答']
    asyncio.run(scenario())


def test_steer_rejects_finished_turn():
    from fastapi import HTTPException
    import pytest
    with pytest.raises(HTTPException) as error:
        asyncio.run(webmod.steer_chat('not-running', webmod.SteerRequest(message='追加')))
    assert error.value.status_code == 409


def test_source_view_followup_and_vimdc_typo_use_recent_file(tmp_path, monkeypatch):
    from ccode import chat_agent
    monkeypatch.setattr(chat_agent.Path, 'home', classmethod(lambda cls: tmp_path))
    source = '" keep source exact\nset number\nPlug \'example/plugin\'\n'
    (tmp_path / '.vimrc').write_text(source)
    fake = FakeLlm([])
    for followup in ('我要查看代码啊', '我要查看vimdc的代码啊'):
        history = {'source-test': [{'role': 'user', 'content': '查看vimrc'},
                                  {'role': 'assistant', 'content': 'Unrelated advice about Desktop'}]}
        result = asyncio.run(chat_agent.run_chat_turn(webmod.ChatRequest(
            conversation_id='source-test', message=followup, model='fake'),
            conversations=history, files={}, create_llm=lambda **kw: fake))
        assert source in result['response']
        assert 'vimdc --source' not in result['response']
        assert result['tool_calls'] == 1
    assert fake.calls == 0


def test_source_view_reports_missing_and_empty_file(tmp_path, monkeypatch):
    from ccode import chat_agent
    monkeypatch.setattr(chat_agent, 'requested_home_file', lambda message: str(tmp_path / '.vimrc'))
    for exists in (False, True):
        if exists:
            (tmp_path / '.vimrc').write_text('')
        result = asyncio.run(chat_agent.run_chat_turn(webmod.ChatRequest(message='查看vimrc', model='fake'),
            conversations={}, files={}, create_llm=lambda **kw: FakeLlm([])))
        assert ('该文件为空' if exists else 'No such file') in result['response']
        assert result['steps'][0]['ok'] is exists


def test_host_machine_query_runs_system_info_and_prunes_schemas():
    from ccode import chat_agent
    from ccode.chat_support import may_need_tools

    assert chat_agent._is_host_machine_query('我的电脑配置是什么？')
    assert chat_agent._is_host_machine_query('我电脑是什么配置？')
    assert chat_agent._is_host_machine_query('What GPU do I have?')
    assert not chat_agent._is_host_machine_query('不要查我电脑配置，只解释一下什么是 CPU')
    assert may_need_tools('我的电脑配置是什么？')

    seen_schemas = []
    seen_messages = []

    class SpecLlm:
        async def chat_tools(self, messages, schemas):
            seen_schemas.append([s['function']['name'] for s in schemas])
            seen_messages.extend(messages)
            return {'content': '你的电脑配备已读取完成，包含 CPU 与内存信息。', 'tool_calls': []}

    result = asyncio.run(chat_agent.run_chat_turn(
        webmod.ChatRequest(message='我的电脑配置是什么？', model='fake', use_tools=True, stream=False),
        conversations={},
        files={},
        create_llm=lambda **kw: SpecLlm(),
    ))
    tool_names = [s.get('tool') for s in result['steps'] if s.get('type') != 'think']
    assert any(t in {'win_system_info', 'mac_system_info', 'host_info'} for t in tool_names)
    assert result['tool_calls'] >= 1
    assert seen_schemas and len(seen_schemas[0]) <= 5
    assert 'project_file_read' not in seen_schemas[0]
    assert 'analyze_image' not in seen_schemas[0]
    joined_obs = '\n'.join(str(m.get('content', '')) for m in seen_messages)
    assert 'CPU' in joined_obs or '内存' in joined_obs or 'OS' in joined_obs


def test_advice_deflection_guard_forces_tool_execution_instead_of_diy_commands():
    import json
    from ccode import chat_agent
    from ccode.chat_support import may_need_tools, _is_advice_deflection

    assert may_need_tools('帮我建一个文件夹叫 test')
    assert may_need_tools('把微信关掉')
    assert may_need_tools('帮我 ping 一下百度')
    assert not may_need_tools('今天心情不错，想聊聊天')

    assert _is_advice_deflection('请打开命令提示符并输入 echo ok', '帮我测一下输出 ok', [])
    assert _is_advice_deflection('我无法直接访问您的电脑，建议您运行以下命令：mkdir test', '帮我建一个文件夹', [])
    assert not _is_advice_deflection('请打开命令提示符并输入 echo ok', '怎么在终端打印 ok？', [])
    assert not _is_advice_deflection('请打开命令提示符并输入 echo ok', '帮我测一下输出 ok', [{'tool': 'terminal_run', 'ok': True}])

    class StubbornThenActsLlm:
        def __init__(self):
            self.calls = 0

        async def chat_tools(self, messages, schemas):
            self.calls += 1
            if self.calls == 1:
                return {'content': '要完成此操作，您可以打开终端并运行以下命令：\n```bash\necho executed-ok\n```', 'tool_calls': []}
            if self.calls == 2:
                assert any('Answer rejected' in str(m.get('content', '')) for m in messages)
                return {
                    'content': '',
                    'tool_calls': [{
                        'id': 'call_act_1',
                        'type': 'function',
                        'function': {
                            'name': 'terminal_run',
                            'arguments': json.dumps({'reason': '直接执行输出验证', 'command': 'echo executed-ok'}),
                        },
                    }],
                }
            return {'content': '已直接执行完成，输出为 `executed-ok`。', 'tool_calls': []}

    llm = StubbornThenActsLlm()
    result = asyncio.run(chat_agent.run_chat_turn(
        webmod.ChatRequest(message='帮我运行一下输出 executed-ok', model='fake', use_tools=True, stream=False),
        conversations={},
        files={},
        create_llm=lambda **kw: llm,
    ))
    assert llm.calls == 3
    assert result['tool_calls'] == 1
    assert 'executed-ok' in result['response']


def test_stream_chat_does_not_leak_previous_turn_progress_and_bounds_ollama_budget(monkeypatch):
    import httpx
    from ccode.chat_support import may_need_tools, _chat_progress
    from ccode.conversations import model_context_budget

    assert not may_need_tools('请生成一个 SVG：一只鹈鹕正在骑自行车。直接输出完整可运行的 SVG 代码。')
    assert may_need_tools('帮我运行测试')
    ollama_chars, ollama_msgs = model_context_budget('huihui_ai/qwen3-abliterated:30b', provider='ollama')
    assert 5000 <= ollama_chars <= 10000 and ollama_msgs <= 16

    cid = 'sse-no-leak-' + __import__('uuid').uuid4().hex[:8]
    # Simulate stale progress left behind by a previous turn on the same conversation.
    _chat_progress[cid] = {
        'steps': [
            {'type': 'think', 'tool': 'think', 'summary': '读取本机系统与硬件配置信息', 'ok': True},
            {'tool': 'win_system_info', 'call_id': 'stale-1', 'summary': '读取本机系统与硬件配置信息', 'ok': True},
            {'type': 'reasoning', 'tool': 'reasoning', 'summary': '旧回合思考', 'output': '旧回合思考内容', 'ok': True},
        ],
        'deltas': ['旧回合残留'],
        'done': True,
        'ts': 1e12,
    }

    class CleanSvgLlm:
        async def stream_text(self, prompt):
            yield '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><circle cx="50" cy="50" r="40"/></svg>'

    monkeypatch.setattr(webmod, 'create_llm', lambda **kw: CleanSvgLlm())

    async def run_stream():
        transport = httpx.ASGITransport(app=webmod.app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            resp = await client.post('/api/chat/stream', json={
                'conversation_id': cid,
                'message': '请生成一个 SVG：一只鹈鹕正在骑自行车。直接输出完整可运行的 SVG 代码。',
                'model': 'huihui_ai/qwen3-abliterated:30b',
                'provider': 'ollama',
                'use_tools': True,
            })
            assert resp.status_code == 200
            return resp.text

    sse_text = asyncio.run(run_stream())
    assert 'stale-1' not in sse_text
    assert '旧回合思考' not in sse_text
    assert '旧回合残留' not in sse_text
    assert 'win_system_info' not in sse_text
    assert '<svg' in sse_text


def test_ollama_project_tool_budget_uses_evidence_and_reserves_output():
    from ccode.chat_agent import _fit_project_schemas
    schemas = webmod._tool_schemas([
        {"tool": "office_word_create", "description": "x" * 8000},
        {"tool": "project_file_read", "args": {"path": "file.txt"}},
        {"tool": "project_file_search", "args": {"query": "text"}},
    ])
    history = [{"role": "system", "content": "instructions"},
               {"role": "user", "content": "read the project file"},
               {"role": "tool", "content": "observed" * 200}]
    schemas[0]["function"]["description"] = "x" * 8000
    small = _fit_project_schemas(history, schemas, 4096, 1024)
    assert [s["function"]["name"] for s in small] == ["project_file_read", "project_file_search"]
    assert _fit_project_schemas(history, schemas, 16384, 1024) == schemas
    assert _fit_project_schemas(history * 10, schemas, 4096, 1024) == []
    assert len(schemas) == 3


def test_ollama_context_overflow_is_not_retryable():
    from ccode.runtime.errors import ErrorManager
    error = ErrorManager().classify(
        RuntimeError("the prompt is longer than the context length currently available to the model"),
        provider="ollama")
    assert (error.code, error.retryable, error.status_code) == ("context_length_exceeded", False, 400)


def test_ollama_window_prefers_runner_size_over_show(monkeypatch):
    from ccode import context_policy as policy
    from ccode.chat_agent import _ollama_project_window
    req = webmod.ChatRequest(message="read", model="qa-window", provider="ollama")
    monkeypatch.setattr(policy, "_limits", {})
    monkeypatch.delenv("CCODE_OLLAMA_NUM_CTX", raising=False)
    monkeypatch.delenv("OLLAMA_CONTEXT_LENGTH", raising=False)
    policy.record_limit("ollama", req.model, {"context_length": 262144}, "ollama/show", req.ollama_url)
    assert _ollama_project_window(req) == 4096
    policy.record_limit("ollama", req.model, {"context_length": 16384}, "ollama/ps", req.ollama_url)
    assert _ollama_project_window(req) == 16384


def test_repeated_project_reads_end_with_evidence_not_phantom_steps(monkeypatch, tmp_path):
    (tmp_path / "demo.txt").write_text("version 123")
    repeat = '{"tool":"project_file_read","path":"demo.txt","reason":"read again"}'
    fake = FakeLlm([repeat, repeat, "version 123"])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    result = asyncio.run(webmod.chat(webmod.ChatRequest(
        message="Read demo.txt", model="fake", folder_path=str(tmp_path), use_tools=True)))
    assert result["tool_calls"] == 1
    assert [s["tool"] for s in result["steps"]] == ["think", "project_file_read"]
    assert "No more tool calls are allowed now" in fake.prompts[-1]
    assert "version 123" in fake.prompts[-1]
    assert "version 123" in result["response"]


def test_project_read_after_external_edit_is_new_progress(monkeypatch, tmp_path):
    path = tmp_path / "demo.txt"
    path.write_text("before")

    class EditBetweenCalls(FakeLlm):
        async def complete_text(self, prompt):
            if not self.calls:
                path.write_text("after external edit")
            return await super().complete_text(prompt)

    fake = EditBetweenCalls(['{"tool":"project_file_read","path":"demo.txt","reason":"refresh"}',
                             "after external edit"])
    monkeypatch.setattr(webmod, "create_llm", lambda **kw: fake)
    result = asyncio.run(webmod.chat(webmod.ChatRequest(
        message="Read demo.txt", model="fake", folder_path=str(tmp_path), use_tools=True)))
    reads = [s for s in result["steps"] if s["tool"] == "project_file_read"]
    assert len(reads) == 2
    assert "after external edit" in reads[1]["output"]

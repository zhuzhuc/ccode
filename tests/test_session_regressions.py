"""Real regressions at the model/terminal/conversation boundaries."""
import asyncio
import os
from pathlib import Path

import httpx
import pytest

from ccode import web
from ccode.conversations import ConversationStore, context_window
from ccode.terminal import TerminalSession, get_terminal, close_terminals
from ccode.tools import Action, ToolRegistry
from ccode.scope import Scope


def test_custom_provider_url_used_for_chat_and_models(monkeypatch):
    seen = []
    class Model:
        async def complete_text(self, prompt):
            return 'custom reply'
        async def list_models(self):
            return [{'name': 'custom model'}]
    monkeypatch.setattr(web, 'create_llm', lambda **kw: (seen.append(kw) or Model()))
    asyncio.run(web.chat(web.ChatRequest(message='hi', provider='custom',
                ollama_url='http://127.0.0.1:9876/v1', use_tools=False)))
    asyncio.run(web.list_models(provider='custom', ollama_url='http://127.0.0.1:9876/v1'))
    assert all(s['base_url'] == 'http://127.0.0.1:9876/v1' for s in seen)


def test_restart_restores_model_memory_and_delete_removes_it(tmp_path, monkeypatch):
    store = ConversationStore(tmp_path / 'chat.sqlite3')
    monkeypatch.setattr(web, 'conversation_store', store)
    prompts = []
    class Model:
        async def complete_text(self, prompt):
            prompts.append(prompt)
            return '记住了'
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    cid = 'restart-test'
    asyncio.run(web.chat(web.ChatRequest(message='暗号是橘子', conversation_id=cid, use_tools=False)))
    web.conversations.pop(cid)  # simulate lost process memory
    monkeypatch.setattr(web, 'conversation_store', ConversationStore(store.path))
    asyncio.run(web.chat(web.ChatRequest(message='暗号是什么', conversation_id=cid, use_tools=False)))
    assert '暗号是橘子' in prompts[-1]
    asyncio.run(web.clear_conversation(cid))
    assert store.load(cid) == []


def test_context_window_keeps_recent_messages_with_bounded_size():
    messages = [{'role': 'user', 'content': str(i) * 1000} for i in range(80)]
    window = context_window(messages)
    assert sum(len(m['content']) for m in window) <= 48000
    assert window[-1] == messages[-1]
    assert len(messages) == 80


def test_concurrent_turn_rejected_and_cancel_releases_session(monkeypatch):
    async def scenario():
        entered = asyncio.Event()
        class Slow:
            async def complete_text(self, prompt):
                entered.set()
                await asyncio.sleep(30)
        monkeypatch.setattr(web, 'create_llm', lambda **kw: Slow())
        cid = 'cancel-test'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url='http://test') as client:
            body = {'message': '等待', 'conversation_id': cid, 'use_tools': False}
            first = asyncio.create_task(client.post('/api/chat', json=body))
            await entered.wait()
            duplicate = await client.post('/api/chat', json=body)
            assert duplicate.status_code == 409
            assert (await client.delete('/api/chat/' + cid)).status_code == 409
            await client.post('/api/chat/' + cid + '/cancel')
            result = await asyncio.wait_for(first, timeout=2)
            assert result.json()['status'] == 'cancelled'
            assert cid not in web._chat_tasks
            assert web.conversation_store.load(cid)[-1]['role'] == 'assistant'
    asyncio.run(scenario())


def test_stale_or_settling_chat_task_does_not_block_next_turn(monkeypatch):
    async def scenario():
        class Fast:
            async def complete_text(self, prompt):
                return 'ok-next'

        monkeypatch.setattr(web, 'create_llm', lambda **kw: Fast())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url='http://test') as client:
            # 1. Stale completed task left in _chat_tasks is pruned automatically
            cid1 = 'stale-done-task'
            done_task = asyncio.create_task(asyncio.sleep(0))
            await done_task
            web._chat_tasks[cid1] = done_task
            r1 = await client.post('/api/chat', json={'message': 'hi', 'conversation_id': cid1, 'use_tools': False})
            assert r1.status_code == 200
            assert r1.json()['response'] == 'ok-next'
            assert cid1 not in web._chat_tasks

            # 2. A task already in post-turn teardown (_chat_finishing) is awaited smoothly instead of 409
            cid2 = 'settling-task'
            async def slow_cleanup():
                await asyncio.sleep(0.08)
                web._chat_tasks.pop(cid2, None)
                web._chat_finishing.discard(cid2)
            finishing = asyncio.create_task(slow_cleanup())
            web._chat_tasks[cid2] = finishing
            web._chat_finishing.add(cid2)
            r2 = await client.post('/api/chat', json={'message': 'hi again', 'conversation_id': cid2, 'use_tools': False})
            assert r2.status_code == 200
            assert r2.json()['response'] == 'ok-next'
            assert cid2 not in web._chat_tasks

            # 3. CancelledError during studio.start never leaks _chat_tasks
            cid3 = 'cancel-during-start'
            entered = asyncio.Event()
            release = asyncio.Event()
            orig_start = web.studio.start
            def blocking_start(*args, **kwargs):
                loop.call_soon_threadsafe(entered.set)
                import time as _t
                for _ in range(50):
                    if release.is_set():
                        break
                    _t.sleep(0.02)
                return orig_start(*args, **kwargs)
            loop = asyncio.get_running_loop()
            monkeypatch.setattr(web.studio, 'start', blocking_start)
            req = web.ChatRequest(message='cancel me', conversation_id=cid3, use_tools=False)
            t = asyncio.create_task(web.chat(req))
            await entered.wait()
            t.cancel()
            release.set()
            try:
                await t
            except asyncio.CancelledError:
                pass
            assert cid3 not in web._chat_tasks
            monkeypatch.setattr(web.studio, 'start', orig_start)
            r3 = await client.post('/api/chat', json={'message': 'after cancel', 'conversation_id': cid3, 'use_tools': False})
            assert r3.status_code == 200
            assert r3.json()['response'] == 'ok-next'
    asyncio.run(scenario())


def test_background_approval_starts_job_not_foreground(tmp_path, monkeypatch):
    async def scenario():
        term = TerminalSession(cwd=str(tmp_path), policy='safe')
        term.audit_path = tmp_path / 'audit'
        monkeypatch.setattr(web, '_terminal', lambda session_id=None: term)
        cmd = (
            'Remove-Item -ErrorAction SilentlyContinue __ccode_missing__; Write-Output background-approved'
            if os.name == 'nt'
            else 'chmod u+x .; printf background-approved'
        )
        queued = await term.start_job(cmd)
        assert queued['approval_id'] in term.pending
        result = await web.terminal_approve(web.TerminalApproveRequest(id=queued['approval_id'], allow=True))
        assert result['approved'] is True
        job_id = result['result']['job_id']
        await asyncio.gather(*term._pump_tasks)
        assert 'background-approved' in term.job_logs(job_id)['output']
        assert len(term.history) == 1
        assert term.history[0].status == 'ok'
        assert term.pending == {}
    asyncio.run(scenario())


def test_truncation_keeps_cwd_exit_status_and_notice(tmp_path):
    async def scenario():
        target = tmp_path / 'sub'
        target.mkdir()
        term = TerminalSession(cwd=str(tmp_path), policy='trust')
        term.audit_path = tmp_path / 'audit'
        term.max_output = 64
        if os.name == 'nt':
            cmd = f"Write-Output ('x' * 300); Set-Location -LiteralPath '{target}'; $global:LASTEXITCODE = 1"
            pwd_cmd = "(Get-Location).Path"
        else:
            cmd = f"printf '%300s' x; cd '{target}'; false"
            pwd_cmd = "pwd"
        result = await term.run(cmd)
        assert Path(result['cwd']).resolve() == target.resolve()
        assert result['exit_code'] == 1
        assert 'output truncated' in result['output']
        assert '__CF_DONE_' not in result['output']
        term.max_output = 4096
        assert Path((await term.run(pwd_cmd))['output'].strip()).resolve() == target.resolve()
    asyncio.run(scenario())


def test_terminal_sessions_isolate_and_restore_cwd(tmp_path, monkeypatch):
    monkeypatch.setenv('CYBERFOX_DATA_DIR', str(tmp_path))
    target = tmp_path / 'isolated'
    target.mkdir()
    async def scenario():
        one, two = get_terminal('isolate-one'), get_terminal('isolate-two')
        original = two.cwd
        cd_cmd = f"Set-Location -LiteralPath '{target}'" if os.name == 'nt' else f"cd '{target}'"
        await one.run(cd_cmd)
        assert Path(one.cwd).resolve() == target.resolve() and two.cwd == original
        await close_terminals()  # process shutdown preserves cwd
        assert Path(get_terminal('isolate-one').cwd).resolve() == target.resolve()
        await close_terminals('isolate-one')  # deleting a chat removes cwd too
        assert get_terminal('isolate-one').cwd == original
        await close_terminals()
    asyncio.run(scenario())


def test_model_cannot_self_approve_and_legacy_host_tool_obeys_policy(tmp_path):
    async def scenario():
        reg = ToolRegistry('http://127.0.0.1/', Scope.from_file(None), terminal_session_id='approval-boundary')
        reg.terminal.policy = 'safe'
        for name in ['terminal_run', 'host_control']:
            result = await reg.execute(Action(tool=name, reason='test', command='chmod u+x .', approved=True))
            assert result.metadata['status'] == 'pending'
        await reg.close()
        await close_terminals('approval-boundary')
    asyncio.run(scenario())


def test_cancelled_foreground_kills_process(tmp_path):
    async def scenario():
        term = TerminalSession(cwd=str(tmp_path), policy='trust')
        term.audit_path = tmp_path / 'audit'
        task = asyncio.create_task(term.run('sleep 2; touch should-not-exist'))
        await asyncio.sleep(.15)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(2.1)
        assert not (tmp_path / 'should-not-exist').exists()
        assert term.history[-1].status == 'cancelled'
    asyncio.run(scenario())


def test_background_long_line_does_not_break_reader(tmp_path):
    async def scenario():
        term = TerminalSession(cwd=str(tmp_path), policy='trust')
        term.audit_path = tmp_path / 'audit'
        cmd = "Write-Output ('x' * 100000)" if os.name == 'nt' else "printf '%100000s' x"
        result = await term.start_job(cmd)
        await asyncio.wait_for(asyncio.gather(*term._pump_tasks), timeout=3)
        job = term.jobs[result['job_id']]
        assert job.status == 'exited'
        assert job.truncated
        assert sum(map(len, job.lines)) <= 24000
    asyncio.run(scenario())


def test_external_process_timeout_and_cancellation_do_not_leave_children(tmp_path):
    import sys
    from ccode.integrations import _run_process
    async def scenario():
        marker = tmp_path / 'leaked'
        command = [sys.executable, '-c', f'import time; from pathlib import Path; time.sleep(1); Path({str(marker)!r}).touch()']
        with pytest.raises(asyncio.TimeoutError):
            await _run_process(command, timeout=.1)
        task = asyncio.create_task(_run_process(command, timeout=30))
        await asyncio.sleep(.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(1.1)
        assert not marker.exists()
    asyncio.run(scenario())


def test_terminal_cancel_endpoint_finishes_manual_command(tmp_path, monkeypatch):
    async def scenario():
        term = TerminalSession(cwd=str(tmp_path))
        term.audit_path = tmp_path / 'audit'
        monkeypatch.setattr(web, '_terminal', lambda session_id=None: term)
        running = asyncio.create_task(web.terminal_run(web.TerminalRunRequest(command='sleep 30')))
        for _ in range(100):
            if term.state()['running']:
                break
            await asyncio.sleep(.01)
        assert (await web.terminal_cancel())['status'] == 'cancelling'
        result = await asyncio.wait_for(running, timeout=2)
        assert result['status'] == 'cancelled'
        assert (await term.run('echo ready'))['ok']
    asyncio.run(scenario())

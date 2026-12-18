import asyncio
import subprocess
import time
from pathlib import Path

import pytest
from ccode.api_models import ChatRequest
from ccode.task_studio import TaskStudio, active_task, snapshot
from ccode.chat_support import _progress_add


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / 'project'
    root.mkdir()
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    return root


def make_store(tmp_path):
    return TaskStudio(tmp_path / 'data' / 'studio.sqlite3')


def test_revert_preserves_preexisting_dirty_content(workspace, tmp_path):
    path = workspace / 'code.py'
    path.write_text('user unsaved baseline\n')
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='fix', folder_path=str(workspace)), workspace)
    path.write_text('agent edit\n')
    store.finish(tid, 'completed')
    assert 'agent edit' in store.public(store.get(tid))['changes'][0]['diff']
    store.review(tid, 'revert')
    assert path.read_text() == 'user unsaved baseline\n'


def test_conflict_preflights_all_files(workspace, tmp_path):
    for name in ('a', 'z'):
        (workspace/name).write_text('before')
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='fix', folder_path=str(workspace)), workspace)
    for name in ('a', 'z'):
        (workspace/name).write_text('agent')
    store.finish(tid, 'completed')
    (workspace/'z').write_text('later user edit')
    with pytest.raises(ValueError, match='未撤销任何文件'):
        store.review(tid, 'revert')
    assert (workspace/'a').read_text() == 'agent'
    assert (workspace/'z').read_text() == 'later user edit'


def test_created_and_deleted_files(workspace, tmp_path):
    old = workspace/'old'
    old.write_text('original')
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='fix', folder_path=str(workspace)), workspace)
    old.unlink()
    (workspace/'new').write_text('new')
    store.finish(tid, 'failed')
    store.review(tid, 'revert')
    assert old.read_text() == 'original'
    assert not (workspace/'new').exists()


def test_empty_repository_new_file(workspace, tmp_path):
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='create', folder_path=str(workspace)), workspace)
    (workspace/'new').write_text('new')
    store.finish(tid, 'completed')
    assert len(store.get(tid)['changes']) == 1


def test_symlink_not_followed(workspace, tmp_path):
    outside = tmp_path/'outside'
    outside.write_text('private')
    try:
        (workspace/'link').symlink_to(outside)
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows symlink privilege not enabled')
        raise
    data, skipped = snapshot(workspace)
    assert 'link' not in data and 'link' in skipped


def test_memory_stale_and_edit(workspace, tmp_path):
    path = workspace/'README.md'
    path.write_text('run pytest')
    store = make_store(tmp_path)
    m = store.discover(workspace)[0]
    assert 'pytest' in store.memory_context(workspace, 'test')
    path.write_text('run other')
    assert store.memories(workspace)[0]['stale']
    assert store.memory_context(workspace, 'test') == ''
    store.remember(workspace, 'README.md', 'updated convention', m['id'])
    assert 'updated convention' in store.memory_context(workspace, 'test')
    with pytest.raises(ValueError):
        store.remember(workspace, '../outside', 'bad')


def test_event_is_durable_and_thought_excluded(workspace, tmp_path):
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='run', folder_path=str(workspace)), workspace)
    token = active_task.set((store, tid))
    try:
        _progress_add('test', {'type':'think', 'output':'private reasoning'})
        _progress_add('test', {'tool':'terminal_run', 'ok':True, 'output':'evidence'})
    finally:
        active_task.reset(token)
    store.finish(tid, 'completed')
    restored = make_store(tmp_path)
    events = restored.events(tid)
    assert any(e.get('output') == 'evidence' for e in events)
    assert not any(e.get('type') == 'think' for e in events)
    assert restored.get(tid)['tool_calls'] == 1


def test_recovery_budget(monkeypatch, tmp_path):
    from ccode import web
    from ccode.tools import ToolRegistry, ToolResult
    class Llm:
        calls = 0
        async def complete_text(self, prompt):
            self.calls += 1
            return '{"tool":"terminal_run","reason":"check","command":"bad'+str(self.calls)+'"}'
    llm = Llm()
    async def fail(self, action):
        return ToolResult(ok=False, output='command not found')
    monkeypatch.setattr(web, 'create_llm', lambda **kw: llm)
    monkeypatch.setattr(ToolRegistry, 'execute', fail)
    result = asyncio.run(web.chat(ChatRequest(message='运行命令修复问题')))
    record = web.studio.get(result['task_id'])
    assert len([e for e in web.studio.events(record['id']) if e.get('type') == 'diagnostic']) == 2
    assert record['failures'] == 2
    assert record['status'] == 'failed'


def test_overlapping_tasks_cannot_revert(workspace, tmp_path):
    (workspace/'file').write_text('before')
    store = make_store(tmp_path)
    first = store.start(ChatRequest(message='first', folder_path=str(workspace)), workspace)
    second = store.start(ChatRequest(message='second', folder_path=str(workspace)), workspace)
    (workspace/'file').write_text('ambiguous ownership')
    store.finish(first, 'completed')
    store.finish(second, 'completed')
    with pytest.raises(ValueError, match='归属'):
        store.review(first, 'revert')


def test_evaluation_uses_actual_results(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ccode.studio_api import router
    store = make_store(tmp_path)
    async def fake_chat(request):
        if '17' in request.message:
            return {'response': '323', 'status':'completed'}
        if 'printf' in request.message:
            return {'response':'ccode-eval-ok', 'status':'completed', 'steps':[{'tool':'terminal_run','ok':True,'output':'ccode-eval-ok'}]}
        return {'response':'not valid json', 'status':'completed'}
    app = FastAPI()
    app.include_router(router(store, fake_chat))
    with TestClient(app) as client:
        assert client.post('/api/studio/evaluations', json={'model':'fixture'}).status_code == 200
        for _ in range(100):
            value = client.get('/api/studio/evaluations').json()['evaluations'][0]
            if value['status'] == 'completed':
                break
            time.sleep(0.01)
        assert value['status'] == 'completed'
        assert value['passed'] == 2
        assert value['total'] == 7
        assert value['token_usage'] is None
        assert client.get('/api/studio/tasks/missing').status_code == 404


def test_plain_folder_supports_changes_and_partial_review(tmp_path):
    root = tmp_path / '普通项目'
    root.mkdir()
    for name in ('keep.py', 'undo.py', 'deleted.py'):
        (root / name).write_text('original\n')
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='edit ordinary project', folder_path=str(root)), root)
    (root / 'keep.py').write_text('accepted edit\n')
    (root / 'undo.py').write_text('revert edit\n')
    (root / 'deleted.py').unlink()
    (root / 'new.py').write_text('new file\n')
    store.finish(tid, 'completed')
    assert len(store.get(tid)['changes']) == 4
    accepted = store.review(tid, 'accept', ['keep.py'])
    assert accepted['review'] == 'pending'
    store.review(tid, 'revert', ['undo.py'])
    (root / 'new.py').write_text('later user edit\n')
    with pytest.raises(ValueError, match='未撤销任何文件'):
        store.review(tid, 'revert')
    assert not (root / 'deleted.py').exists()
    assert (root / 'undo.py').read_text() == 'original\n'
    store.review(tid, 'revert', ['deleted.py'])
    assert (root / 'deleted.py').read_text() == 'original\n'
    result = store.review(tid, 'accept', ['new.py'])
    assert result['review'] == 'mixed'
    assert (root / 'keep.py').read_text() == 'accepted edit\n'
    with pytest.raises(ValueError, match='已审阅'):
        store.review(tid, 'revert', ['keep.py'])


def test_plain_folder_snapshot_skips_generated_secrets_and_links(tmp_path):
    root = tmp_path / 'plain'
    root.mkdir()
    (root / '.env').write_text('secret')
    (root / 'node_modules').mkdir()
    (root / 'node_modules' / 'dependency.js').write_text('generated')
    (root / 'source.py').write_text('source')
    (root / 'binary').write_bytes(b'abc\x00def')
    has_link = True
    try:
        (root / 'alias').symlink_to(root / 'source.py')
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            has_link = False
        else:
            raise
    data, skipped = snapshot(root)
    assert set(data) == {'source.py'}
    expected_skipped = {'.env', 'node_modules/', 'binary'} | ({'alias'} if has_link else set())
    assert expected_skipped <= set(skipped)


def test_journal_captures_ignored_file_and_each_write(workspace, tmp_path):
    (workspace / '.gitignore').write_text('ignored.txt\n')
    target = workspace / 'ignored.txt'
    target.write_bytes(b'user baseline')
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='edit ignored file', folder_path=str(workspace)), workspace)
    target.write_bytes(b'first edit')
    store.record_file_write(tid, target, b'user baseline', b'first edit', 0o644)
    target.write_bytes(b'second edit')
    store.record_file_write(tid, target, b'first edit', b'second edit', 0o644)
    target.write_bytes(b'later terminal edit')
    store.finish(tid, 'completed')
    change = store.public(store.get(tid))['changes'][0]
    assert change['path'] == 'ignored.txt' and change['revisions'] == 2
    assert 'later terminal edit' in change['diff']
    assert len([event for event in store.events(tid) if event['type'] == 'file_revision']) == 2
    store.review(tid, 'revert')
    assert target.read_bytes() == b'user baseline'


def test_revert_rejects_changed_parent_even_if_target_missing(workspace, tmp_path):
    folder = workspace / 'nested'
    folder.mkdir()
    (folder / 'file').write_text('original')
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='delete', folder_path=str(workspace)), workspace)
    (folder / 'file').unlink()
    folder.rmdir()
    store.finish(tid, 'completed')
    folder.write_text('later user file')
    with pytest.raises(ValueError, match='父目录'):
        store.review(tid, 'revert')
    assert folder.read_text() == 'later user file'


def test_verification_uses_latest_explicit_evidence(workspace, tmp_path):
    store = make_store(tmp_path)
    tid = store.start(ChatRequest(message='fix tests', folder_path=str(workspace)), workspace)
    store.event(tid, {'type': 'verification', 'status': 'failed', 'checks': [{'command': 'pytest', 'exit_code': 1}]})
    store.event(tid, {'type': 'verification', 'status': 'passed', 'checks': [{'command': 'pytest', 'exit_code': 0}], 'repair_attempts': 1})
    store.finish(tid, 'completed', 'all passed')
    assert store.get(tid)['verification']['status'] == 'passed'
    assert store.get(tid)['verification']['checks'][0]['exit_code'] == 0
    other = store.start(ChatRequest(message='just say passed', use_tools=False, folder_path=str(workspace)), workspace)
    store.finish(other, 'completed', 'All tests passed!')
    assert store.get(other)['verification']['status'] == 'not_verified'


def test_studio_api_scopes_tasks_and_memory_mutations(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ccode.studio_api import router
    roots = {}
    for name in ('a', 'b'):
        roots[name] = tmp_path / name
        roots[name].mkdir()
        (roots[name] / 'README.md').write_text('project ' + name)
    store = make_store(tmp_path)
    task_ids = []
    for name in ('a', 'b'):
        tid = store.start(ChatRequest(message=name, use_tools=False), roots[name])
        store.finish(tid, 'completed')
        task_ids.append(tid)
    calls = []
    def resolve_project(cid, root):
        calls.append((cid, root))
        return str(roots[cid or 'a']) if root is None else root
    async def fake_chat(request):
        return {}
    app = FastAPI()
    app.include_router(router(store, fake_chat, resolve_project=resolve_project))
    with TestClient(app) as client:
        tasks = client.get('/api/studio/tasks?conversation_id=a').json()
        assert [task['id'] for task in tasks['tasks']] == [task_ids[0]]
        assert tasks['root'] == str(roots['a'])
        a = client.post('/api/studio/memories/discover?conversation_id=a').json()['memories'][0]
        assert client.get('/api/studio/memories?conversation_id=b').json()['memories'] == []
        assert client.delete(f"/api/studio/memories/{a['id']}?conversation_id=b").status_code == 404
        assert len(store.memories(roots['a'])) == 1
        assert client.post('/api/studio/memories?conversation_id=b', json={'id': a['id'], 'source': 'README.md', 'content': 'wrong root'}).status_code == 400
        assert client.delete(f"/api/studio/memories/{a['id']}?conversation_id=a").status_code == 200
        assert store.memories(roots['a']) == []
        assert ('b', None) in calls


def test_checkpoint_recovery_tracks_unknown_steps_and_file_drift(workspace, tmp_path):
    path = workspace / 'main.py'
    path.write_text('original\n')
    store = make_store(tmp_path)
    goal = '完整目标' * 100
    tid = store.start(ChatRequest(message=goal, api_key='never-save-me', folder_path=str(workspace)), workspace)
    store.event(tid, {'type': 'tool_start', 'tool': 'terminal_exec', 'call_id': 'done'})
    store.event(tid, {'type': 'tool', 'tool': 'terminal_exec', 'call_id': 'done', 'status': 'completed', 'output': 'ok'})
    store.event(tid, {'type': 'tool_start', 'tool': 'terminal_exec', 'call_id': 'unknown'})
    store = make_store(tmp_path)  # App restart marks running tasks interrupted.
    info = store.recovery(tid)
    assert info['goal'] == goal and info['uncertain_count'] == 1
    assert info['operation_count'] == 2 and not info['changed_files']
    assert 'never-save-me' not in str(store.get(tid))
    assert 'goal' not in store.public(store.get(tid))
    assert store.recovery(tid)['digest'] == info['digest']
    path.write_text('later user edit\n')
    changed = store.recovery(tid)
    assert changed['digest'] != info['digest']
    assert changed['changed_files'][0]['status'] == 'modified'
    child = store.start(ChatRequest(message=goal, resume_task_id=tid, folder_path=str(workspace)), workspace)
    assert store.get(child)['resumed_from'] == tid
    assert store.get(tid)['continued_by'] == child
    with pytest.raises(ValueError, match='后续任务'):
        store.recovery(tid)
    with pytest.raises(ValueError, match='后续任务'):
        store.start(ChatRequest(message=goal, resume_task_id=tid, folder_path=str(workspace)), workspace)
    assert path.read_text() == 'later user edit\n'


def test_recovery_api_rejects_stale_preview_before_start(workspace, tmp_path, monkeypatch):
    from ccode import web
    from fastapi import HTTPException
    store = make_store(tmp_path)
    monkeypatch.setattr(web, 'studio', store)
    path = workspace / 'main.txt'
    path.write_text('original')
    tid = store.start(ChatRequest(message='continue', folder_path=str(workspace)), workspace)
    store.finish(tid, 'cancelled')
    preview = store.recovery(tid)
    path.write_text('edited after preview')
    with pytest.raises(HTTPException) as exc:
        asyncio.run(web.chat(ChatRequest(message='continue', conversation_id='recovery-stale',
                                         resume_task_id=tid, resume_digest=preview['digest'])))
    assert exc.value.status_code == 409
    assert not store.get(tid).get('continued_by')
    assert 'recovery-stale' not in web._chat_tasks
    assert path.read_text() == 'edited after preview'


def test_recovery_chat_uses_current_goal_and_private_checkpoint(workspace, tmp_path, monkeypatch):
    from ccode import web
    store = make_store(tmp_path)
    monkeypatch.setattr(web, 'studio', store)
    tid = store.start(ChatRequest(message='original goal', folder_path=str(workspace)), workspace)
    store.event(tid, {'type': 'tool_start', 'tool': 'terminal_exec', 'call_id': 'unknown', 'summary': 'historical command'})
    store.finish(tid, 'failed')
    preview = store.recovery(tid)
    async def turn(request):
        assert request.message == 'revised goal'
        assert request.folder_path == str(workspace.resolve())
        assert request.use_tools
        assert 'historical command' in request._resume_context
        assert 'Do not replay historical commands' in request._resume_context
        assert 'unknown' in request._resume_context
        return {'response': 'checked current state', 'steps': []}
    monkeypatch.setattr(web, '_chat_turn', turn)
    result = asyncio.run(web.chat(ChatRequest(message='revised goal', conversation_id='recovery-success',
                                             resume_task_id=tid, resume_digest=preview['digest'])))
    assert result['resumed_from'] == tid
    child = store.get(result['task_id'])
    assert child['resumed_from'] == tid and child['status'] == 'completed'
    assert child['goal'] == 'revised goal'
    assert 'recovery-success' not in web._chat_tasks

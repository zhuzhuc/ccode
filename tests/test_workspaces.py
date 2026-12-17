import asyncio
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccode.workspaces import Workspaces


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True).stdout


@pytest.fixture
def repository(tmp_path):
    source = tmp_path / 'repo'
    source.mkdir()
    git(source, 'init', '-q')
    git(source, 'config', 'user.email', 'fixture@example.invalid')
    git(source, 'config', 'user.name', 'Fixture')
    (source / 'main.txt').write_text('original\n')
    (source / 'binary.dat').write_bytes(bytes(range(256)))
    git(source, 'add', '.')
    git(source, 'commit', '-qm', 'seed')
    return source


def test_isolated_worktree_preview_and_apply_preserve_original_until_review(repository, tmp_path):
    manager = Workspaces(tmp_path / 'state.sqlite3', tmp_path / 'worktrees')
    value = manager.create(repository)
    isolated = Path(value['root'])
    (isolated / 'main.txt').write_text('modified\n')
    (isolated / 'new.txt').write_text('new file\n')
    (isolated / 'binary.dat').write_bytes(b'changed\0binary')
    assert (repository / 'main.txt').read_text() == 'original\n'
    before_index = git(isolated, 'diff', '--cached')
    preview = manager.preview(isolated)
    assert 'new.txt' in preview['diff'] and 'main.txt' in preview['diff']
    assert git(isolated, 'diff', '--cached') == before_index  # Temporary index only.
    result = manager.apply(isolated, preview['sha256'])
    assert result['status'] == 'applied'
    assert (repository / 'main.txt').read_text() == 'modified\n'
    assert (repository / 'new.txt').read_text() == 'new file\n'
    assert (repository / 'binary.dat').read_bytes() == b'changed\0binary'
    assert isolated.is_dir()
    with pytest.raises(ValueError, match='已合入'):
        manager.apply(isolated, preview['sha256'])


def test_dirty_source_stale_preview_and_source_changes_are_rejected(repository, tmp_path):
    manager = Workspaces(tmp_path / 'state.sqlite3', tmp_path / 'worktrees')
    (repository / 'main.txt').write_text('user change')
    with pytest.raises(ValueError, match='未提交'):
        manager.create(repository)
    git(repository, 'checkout', '--', 'main.txt')
    isolated = Path(manager.create(repository)['root'])
    (isolated / 'main.txt').write_text('isolated change')
    preview = manager.preview(isolated)
    (isolated / 'main.txt').write_text('later change')
    with pytest.raises(ValueError, match='预览后'):
        manager.apply(isolated, preview['sha256'])
    preview = manager.preview(isolated)
    (repository / 'user.txt').write_text('concurrent change')
    with pytest.raises(ValueError, match='未提交'):
        manager.apply(isolated, preview['sha256'])
    assert (repository / 'main.txt').read_text() == 'original\n'
    assert (repository / 'user.txt').read_text() == 'concurrent change'


def test_chat_runs_in_isolated_root_and_api_applies_only_reviewed_patch(repository, monkeypatch):
    from ccode import web
    cid = 'worktree-api'
    web._select_project(cid, str(repository))
    captured = []
    async def turn(request):
        captured.append(request.folder_path)
        (Path(request.folder_path) / 'main.txt').write_text('task result\n')
        return {'response': 'done', 'status': 'completed'}
    monkeypatch.setattr(web, '_chat_turn', turn)
    with TestClient(web.app) as client:
        created = client.post('/api/project/isolate', json={'conversation_id': cid})
        assert created.status_code == 200, created.text
        root = created.json()['folder_path']
        response = client.post('/api/chat', json={'conversation_id': cid, 'message': '修改项目'})
        assert response.status_code == 200, response.text
        assert captured == [root]
        assert (repository / 'main.txt').read_text() == 'original\n'
        preview = client.get('/api/project/isolation/preview', params={'conversation_id': cid}).json()
        result = client.post('/api/project/isolation/apply', json={'conversation_id': cid, 'expected_sha256': preview['sha256']})
        assert result.status_code == 200, result.text
        assert result.json()['root'] == str(repository)
        assert (repository / 'main.txt').read_text() == 'task result\n'


def test_workspace_operation_blocks_chat_and_waits_for_cancelled_worker(repository, monkeypatch):
    from ccode import web
    from fastapi import HTTPException
    import threading
    async def run():
        cid = 'worktree-busy'
        web._select_project(cid, str(repository))
        started, release = threading.Event(), threading.Event()
        def worker():
            started.set()
            release.wait(5)
        task = asyncio.create_task(web.workspace_operation(cid, [str(repository)], worker))
        while not started.is_set():
            await asyncio.sleep(.001)
        try:
            with pytest.raises(HTTPException) as error:
                await web.chat(web.ChatRequest(conversation_id=cid, message='修改项目'))
            assert error.value.status_code == 409
            task.cancel()
            await asyncio.sleep(.01)
            assert cid in web._workspace_operations
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert cid not in web._workspace_operations
    asyncio.run(run())


def test_large_unicode_patch_pages_and_download_share_immutable_snapshot(repository, tmp_path, monkeypatch):
    import hashlib
    manager = Workspaces(tmp_path / 'state.sqlite3', tmp_path / 'worktrees')
    isolated = Path(manager.create(repository)['root'])
    content = ''.join(f'中文🙂 line {i}\n' for i in range(30000))
    (isolated / 'large.txt').write_text(content)
    first = manager.preview(isolated)
    assert first['limited'] and first['next_offset'] is not None
    raw = manager.preview_bytes(isolated, first['sha256'])
    assert hashlib.sha256(raw).hexdigest() == first['sha256']
    # Following pages read the immutable cached snapshot, without running Git.
    original_patch = manager.patch
    monkeypatch.setattr(manager, 'patch', lambda root: (_ for _ in ()).throw(AssertionError('Unexpected diff regeneration')))
    pages, page = [], first
    while True:
        pages.append(page['diff'])
        if page['next_offset'] is None:
            break
        page = manager.preview_page(isolated, first['sha256'], page['next_offset'])
    assert ''.join(pages) == raw.decode('utf-8')
    monkeypatch.setattr(manager, 'patch', original_patch)
    (isolated / 'large.txt').write_text(content + 'new change\n')
    with pytest.raises(ValueError, match='预览后'):
        manager.apply(isolated, first['sha256'])
    manager.preview(isolated)
    with pytest.raises(ValueError, match='已更新或清理'):
        manager.preview_page(isolated, first['sha256'], 0)


def test_git_environment_cannot_redirect_isolation_to_foreign_index(repository, tmp_path, monkeypatch):
    manager = Workspaces(tmp_path / 'state.sqlite3', tmp_path / 'worktrees')
    poisoned = tmp_path / 'foreign-index'
    monkeypatch.setenv('GIT_DIR', str(tmp_path / 'missing.git'))
    monkeypatch.setenv('GIT_COMMON_DIR', str(tmp_path / 'missing-common.git'))
    monkeypatch.setenv('GIT_INDEX_FILE', str(poisoned))
    monkeypatch.setenv('GIT_OBJECT_DIRECTORY', str(tmp_path / 'missing-objects'))
    isolated = Path(manager.create(repository)['root'])
    (isolated / 'new.txt').write_text('real project edit')
    preview = manager.preview(isolated)
    assert 'new.txt' in preview['diff']
    assert not poisoned.exists()
    assert not manager._git(isolated, 'diff', '--cached')


def test_applied_cleanup_preserves_branch_and_refuses_new_or_ignored_files(repository, tmp_path):
    manager = Workspaces(tmp_path / 'state.sqlite3', tmp_path / 'worktrees')
    value = manager.create(repository)
    root = Path(value['root'])
    (root / 'main.txt').write_text('applied change\n')
    (root / '.gitignore').write_text('local.env\n')
    preview = manager.preview(root)
    manager.apply(root, preview['sha256'])
    (root / 'main.txt').write_text('later change\n')
    with pytest.raises(ValueError, match='合入后发生变化'):
        manager.remove_applied(root)
    (root / 'main.txt').write_text('applied change\n')
    (root / 'local.env').write_text('must preserve')
    with pytest.raises(ValueError, match='忽略的文件'):
        manager.remove_applied(root)
    assert root.exists()
    (root / 'local.env').unlink()
    result = manager.remove_applied(root)
    assert result['status'] == 'removed' and not root.exists()
    assert manager._git(repository, 'rev-parse', '--verify', value['branch']).strip()
    assert (repository / 'main.txt').read_text() == 'applied change\n'
    assert manager.list(repository) == []
    with pytest.raises(ValueError, match='已更新或清理'):
        manager.preview_bytes(root, preview['sha256'])


def test_download_cleanup_and_validation_reset_endpoints(repository, monkeypatch):
    import hashlib
    from ccode import web
    cid = 'worktree-extra-endpoints'
    web._select_project(cid, str(repository))
    with TestClient(web.app) as client:
        created = client.post('/api/project/isolate', json={'conversation_id': cid}).json()
        root = Path(created['root'])
        (root / 'main.txt').write_text('applied API change\n')
        preview = client.get('/api/project/isolation/preview', params={'conversation_id': cid}).json()
        params = {'conversation_id': cid, 'root': str(root), 'sha256': preview['sha256']}
        downloaded = client.get('/api/project/isolation/download', params=params)
        assert downloaded.status_code == 200
        assert hashlib.sha256(downloaded.content).hexdigest() == preview['sha256']
        assert downloaded.headers['content-disposition'].startswith('attachment;')
        client.post('/api/project/isolation/apply', json={'conversation_id': cid, 'expected_sha256': preview['sha256']}).raise_for_status()
        web._select_project('other-selected-worktree', str(root))
        response = client.post('/api/project/isolation/cleanup', json={'conversation_id': cid, 'root': str(root)})
        assert response.status_code == 409
        web._select_project('other-selected-worktree', None)
        client.post('/api/project/isolation/cleanup', json={'conversation_id': cid, 'root': str(root)}).raise_for_status()
        assert not root.exists()
        client.post('/api/studio/validation', json={'conversation_id': cid, 'commands': []}).raise_for_status()
        assert (repository / '.ccode/validation.json').exists()
        result = client.delete('/api/studio/validation', params={'conversation_id': cid, 'root': str(repository)})
        assert result.status_code == 200 and result.json()['status'] == 'automatic'
        assert not (repository / '.ccode/validation.json').exists()


def test_subagent_worktrees_detect_collisions_without_mutating_source(repository, tmp_path):
    from ccode.subagents import SubagentManager
    from ccode.subagents.planning import TaskSpec

    async def runner(r, *_):
        (Path(r.workspace_root) / 'main.txt').write_text(r.spec.key)
        (Path(r.workspace_root) / (r.spec.key + '.txt')).write_text('new')
        return 'Evidence: main.txt'

    async def scenario():
        service = Workspaces(tmp_path / 'state.sqlite3', tmp_path / 'worktrees')
        m = SubagentManager(workspaces=service, runner_cb=runner)
        tasks = [TaskSpec(key=k, role="coder", prompt="edit", acceptance="show changes") for k in ("one", "two")]
        m.submit(tasks, cid='worktree', mode='workspace', root=str(repository),
                 workspace='worktree', request=None)
        rows = [await m.wait_for(item['subagent_id'], timeout=10) for item in m.list_for('worktree')]
        assert sorted(r.status for r in rows) == ['completed', 'failed']
        assert len({r.workspace_root for r in rows}) == 2
        assert any('main.txt' in r.conflicts for r in rows)
        assert all(r.spec.key + '.txt' in r.changed for r in rows)
        assert (repository / 'main.txt').read_text() == 'original\n'
    asyncio.run(scenario())

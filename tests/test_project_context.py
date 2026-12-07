import asyncio
from pathlib import Path
import uuid

from fastapi.testclient import TestClient

from ccode.projects import ProjectStore


def test_project_selection_persists_independently_of_terminal_cwd(tmp_path):
    store = ProjectStore(tmp_path / 'projects.sqlite3')
    store.select('one', str(tmp_path / 'a'), '/original')
    store.select('one', str(tmp_path / 'b'), '/wrong-fallback')
    restored = ProjectStore(store.path)
    assert restored.get('one') == {'root': str(tmp_path / 'b'), 'previous_cwd': '/original'}
    restored.clear('one')
    assert restored.get('one') is None


def test_selecting_project_updates_terminal_and_memory_before_chat(tmp_path):
    from ccode import web
    a, b = tmp_path / '甲项目', tmp_path / '乙项目'
    a.mkdir(); b.mkdir()
    (a / 'README.md').write_text('project A conventions')
    (b / 'README.md').write_text('project B conventions')
    cid = 'project-context-' + uuid.uuid4().hex
    query = {'conversation_id': cid}
    with TestClient(web.app) as client:
        original = client.get('/api/terminal', params={'session_id': cid}).json()['cwd']
        response = client.post('/api/project', json={**query, 'folder_path': str(a)})
        assert response.status_code == 200
        assert client.get('/api/terminal', params={'session_id': cid}).json()['cwd'] == str(a)
        assert client.get('/api/studio/memories', params=query).json()['root'] == str(a)
        assert client.post('/api/studio/memories/discover', params=query, json={}).status_code == 200
        memory = client.get('/api/studio/memories', params=query).json()['memories'][0]
        client.post('/api/project', json={**query, 'folder_path': str(b)}).raise_for_status()
        assert client.get('/api/studio/memories', params=query).json()['memories'] == []
        # A stale dialog must not read/write a different project's data.
        assert client.get('/api/studio/memories', params={**query, 'root': str(a)}).status_code == 409
        deletion = client.delete('/api/studio/memories/' + memory['id'], params=query)
        assert deletion.status_code in (400, 404, 409)
        client.post('/api/project', json={**query, 'folder_path': None}).raise_for_status()
        assert client.get('/api/terminal', params={'session_id': cid}).json()['cwd'] == original


def test_chat_inherits_selected_project_and_keeps_root_after_cd(tmp_path, monkeypatch):
    from ccode import web
    cid = 'inherited-project-' + uuid.uuid4().hex
    sub = tmp_path / 'nested'
    sub.mkdir()
    web._select_project(cid, str(tmp_path))
    web._terminal(cid).cwd = str(sub)
    captured = []
    async def fake_turn(request):
        captured.append(request)
        return {'response': 'done', 'status': 'completed'}
    monkeypatch.setattr(web, '_chat_turn', fake_turn)
    result = asyncio.run(web.chat(web.ChatRequest(message='解释项目', conversation_id=cid)))
    assert captured[0].folder_path == str(tmp_path)
    assert web.studio.get(result['task_id'])['root'] == str(tmp_path)
    assert web.resolve_project(cid) == str(tmp_path)


def test_switch_rejected_during_execution(tmp_path):
    from ccode import web
    from fastapi import HTTPException
    import pytest
    cid = 'busy-project-' + uuid.uuid4().hex
    web._chat_tasks[cid] = object()
    try:
        with pytest.raises(HTTPException) as exc:
            web._select_project(cid, str(tmp_path))
        assert exc.value.status_code == 409
        assert web.project_store.get(cid) is None
    finally:
        web._chat_tasks.pop(cid)

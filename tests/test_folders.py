import asyncio
from pathlib import Path

import pytest
from ccode.folders import read_folder


def test_nested_text_and_explicit_omissions(tmp_path):
    (tmp_path/'sub').mkdir()
    (tmp_path/'sub/code.py').write_text('nested-code-evidence')
    (tmp_path/'README.md').write_text('project notes')
    (tmp_path/'binary').write_bytes(b'\x00binary')
    (tmp_path/'.env').write_text('SECRET=not-in-prompt')
    (tmp_path/'node_modules').mkdir()
    (tmp_path/'node_modules/dep').write_text('do not read')
    data = read_folder(tmp_path)
    assert data['file_count'] == 2
    assert 'nested-code-evidence' in data['output']
    assert 'SECRET=not-in-prompt' not in data['output']
    assert len(data['skipped']) == 3
    assert not data['limited']


def test_pagination_preserves_text(tmp_path):
    text = 'abcdefghij' * 1600
    (tmp_path/'large.txt').write_text(text)
    offset = 0
    pages = []
    while True:
        data = read_folder(tmp_path, offset=offset)
        assert len(data['output']) < 6000
        pages.append(data)
        if data['next_offset'] is None:
            break
        assert data['next_offset'] > offset
        offset = data['next_offset']
    assert len(pages) == 4
    assert pages[-1]['total_chars'] > len(text)


def test_symlink_loop_and_external_file(tmp_path):
    root = tmp_path/'root';root.mkdir()
    try:
        (root/'loop').symlink_to(root)
        (tmp_path/'outside').write_text('private-outside')
        (root/'external').symlink_to(tmp_path/'outside')
    except OSError as exc:
        if getattr(exc, 'winerror', None) == 1314:
            pytest.skip('Windows symlink privilege not enabled')
        raise
    data = read_folder(root)
    assert data['file_count'] == 0
    assert len(data['skipped']) == 2
    assert 'private-outside' not in data['output']


def test_limits_and_invalid_path(tmp_path, monkeypatch):
    import ccode.folders as module
    for i in range(8):
        (tmp_path/str(i)).write_text('text')
    monkeypatch.setattr(module, 'MAX_ENTRIES', 3)
    data = read_folder(tmp_path)
    assert data['limited'] and data['file_count'] == 3
    with pytest.raises(ValueError):
        read_folder(tmp_path/'missing')
    with pytest.raises(ValueError):
        read_folder(tmp_path, offset=100000)


def test_selected_folder_read_before_model_answer(tmp_path, monkeypatch):
    from ccode import web
    (tmp_path/'nested').mkdir()
    (tmp_path/'nested/main.py').write_text('folder-test-evidence')
    class Fake:
        async def complete_text(self, prompt):
            assert 'folder-test-evidence' in prompt
            return '已读取 nested/main.py，其中包含 folder-test-evidence。'
    monkeypatch.setattr(web, 'create_llm', lambda **kwargs: Fake())
    result=asyncio.run(web.chat(web.ChatRequest(message='理解这个项目', folder_path=str(tmp_path))))
    assert result['steps'][-1]['tool'] == 'host_folder_read'
    assert result['steps'][-1]['ok']
    assert 'folder-test-evidence' in result['response']


def test_folder_tool_repeated_pages_are_allowed(tmp_path, monkeypatch):
    from ccode import web
    (tmp_path/'large').write_text('x'*6000)
    class Fake:
        calls=0
        async def complete_text(self, prompt):
            self.calls+=1
            if self.calls==1:
                import json
                return json.dumps({'tool':'host_folder_read', 'reason':'read next page','path':str(tmp_path),'offset':4200})
            return '已读取第二页，文本末尾已确认。'
    monkeypatch.setattr(web, 'create_llm', lambda **kwargs: Fake())
    result=asyncio.run(web.chat(web.ChatRequest(message='读取文件夹', folder_path=str(tmp_path))))
    reads=[s for s in result['steps'] if s.get('tool')=='host_folder_read']
    assert [s['offset'] for s in reads] == [0,4200]


def test_folder_api_relative_cwd(tmp_path):
    from fastapi.testclient import TestClient
    from ccode import web
    (tmp_path/'file').write_text('api-evidence')
    web._terminal('folder-api-test').cwd=str(tmp_path)
    with TestClient(web.app) as client:
        r=client.post('/api/folders/read',json={'path':'.','session_id':'folder-api-test'})
        assert r.status_code == 200
        assert 'api-evidence' in r.json()['output']
        assert client.post('/api/folders/read',json={'path':str(tmp_path/'missing')}).status_code==400


def test_open_folder_uses_previous_real_listing(tmp_path):
    from ccode.folders import requested_folder
    from ccode.chat_support import may_need_tools
    (tmp_path/'C++').mkdir()
    (tmp_path/'C++算法').mkdir()
    history=[{'role':'observation','content':f'Tool result\nCommand: ls -la {tmp_path}\nOutput:\ndrwxr-xr-x  2 user staff 64 Nov 16 12:00 C++\ndrwxr-xr-x  2 user staff 64 Nov 16 12:00 C++算法'}]
    assert may_need_tools('打开C++')
    assert requested_folder('打开C++',history,'/tmp') == str(tmp_path/'C++')
    assert requested_folder('打开C',history,'/tmp') is None

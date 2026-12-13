import asyncio
import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccode.project_files import project_root, read_project_file, write_project_file, patch_project_file
from ccode.project_validation import ProjectVerification, project_revision, validation_plan


def test_patch_is_atomic_ambiguous_and_stale_safe(tmp_path):
    token = project_root.set(str(tmp_path))
    try:
        content = '保留🙂\r\n' + 'x' * 20000 + '\r\ndef add(a, b):\r\n    return a - b\r\n'
        original = write_project_file('main.py', content)
        result = patch_project_file('main.py', [{'old_text': 'return a - b', 'new_text': 'return a + b'}], original['sha256'])
        expected = content.replace('return a - b', 'return a + b')
        assert (tmp_path / 'main.py').read_bytes() == expected.encode()
        assert result['changed'] and result['added'] == 1 and result['removed'] == 1
        with pytest.raises(ValueError, match='发生变化'):
            patch_project_file('main.py', [{'old_text': 'return a + b', 'new_text': 'wrong'}], original['sha256'])
        for edits in ([{'old_text': 'x', 'new_text': 'y'}],
                      [{'old_text': '保留🙂', 'new_text': 'changed'}, {'old_text': 'missing', 'new_text': 'bad'}]):
            with pytest.raises(ValueError, match='恰好匹配一次'):
                patch_project_file('main.py', edits, result['sha256'])
            assert (tmp_path / 'main.py').read_bytes() == expected.encode()
    finally:
        project_root.reset(token)


def test_revision_reuses_bytes_but_full_check_and_changes_invalidate(tmp_path, monkeypatch):
    source = tmp_path / 'main.txt'
    source.write_text('before')
    # Exercise cache reuse outside the 250 ms rapid-edit guard.
    old = source.stat().st_mtime_ns - 2_000_000_000
    os.utime(source, ns=(old, old))
    cache = {}
    revision = project_revision(tmp_path, cache=cache)
    assert revision
    opened = []
    real_open = Path.open
    def tracked(self, *args, **kwargs):
        if self == source and args and args[0] == 'rb':
            opened.append(str(self))
        return real_open(self, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', tracked)
    assert project_revision(tmp_path, cache=cache) == revision
    assert opened == []
    assert project_revision(tmp_path, cache=cache, full=True) == revision
    assert len(opened) == 1
    old_mtime = source.stat().st_mtime_ns
    source.write_text('after!')  # Same byte length and restored mtime still changes ctime on POSIX.
    os.utime(source, ns=(source.stat().st_atime_ns, old_mtime))
    if os.name == 'nt':
        # NTFS st_ctime_ns is creation time (unchanged on in-place overwrite); full=True catches tamper.
        assert project_revision(tmp_path, cache=cache, full=True) != revision
        os.utime(source, ns=(source.stat().st_atime_ns, old_mtime + 1_000_000_000))
        assert project_revision(tmp_path, cache=cache) != revision
    else:
        assert project_revision(tmp_path, cache=cache) != revision
    source.unlink()
    assert project_revision(tmp_path, cache=cache) and not cache


def test_custom_validation_and_syntax_are_distinct(tmp_path):
    (tmp_path / '.ccode').mkdir()
    config = {'commands': [{'name': 'lint code', 'kind': 'lint', 'command': 'python -m compileall -q .', 'timeout': 30},
                            {'name': 'test suite', 'kind': 'test', 'command': 'python -m unittest', 'timeout': 90}]}
    (tmp_path / '.ccode/validation.json').write_text(json.dumps(config))
    verification = ProjectVerification(str(tmp_path))
    commands = verification.plan()
    assert len(commands) == 2
    assert verification._planned[commands[0]]['kind'] == 'lint'
    assert verification._planned[commands[1]]['timeout'] == 90
    evidence = verification.record([{'command': c, 'kind': verification._planned[c]['kind'], 'ok': True, 'exit_code': 0} for c in commands], verification.revision)
    assert evidence['status'] == 'passed' and evidence['kinds'] == ['lint', 'test']
    (tmp_path / '.ccode/validation.json').write_text('{"commands": []}')
    assert ProjectVerification(str(tmp_path)).plan() == []


def test_patch_tool_routes_through_verification_and_review(tmp_path, monkeypatch):
    from ccode import web
    (tmp_path / 'main.py').write_bytes(b'value = 1\n')
    sha = hashlib.sha256(b'value = 1\n').hexdigest()
    replies = [json.dumps({'tool': 'project_file_patch', 'reason': 'fix', 'path': 'main.py',
                            'edits': [{'old_text': 'value = 1', 'new_text': 'value = 2'}], 'expected_sha256': sha}), '所有测试都通过了。']
    class Model:
        async def complete_text(self, prompt):
            return replies.pop(0)
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    result = asyncio.run(web.chat(web.ChatRequest(message='修改项目 main.py', folder_path=str(tmp_path))))
    assert (tmp_path / 'main.py').read_text() == 'value = 2\n'
    assert result['verification']['kinds'] == ['syntax']
    assert '语法检查' in result['response']
    assert '测试通过' not in result['response']
    assert result['changes'][0]['path'] == 'main.py'
    web.studio.review(result['task_id'], 'revert')
    assert (tmp_path / 'main.py').read_text() == 'value = 1\n'


def test_validation_settings_api_and_symlink_rejection(tmp_path):
    from ccode import web
    cid = 'custom-validation-settings'
    web._select_project(cid, str(tmp_path))
    with TestClient(web.app) as client:
        response = client.post('/api/studio/validation', json={'conversation_id': cid,
                    'commands': [{'kind': 'test', 'name': 'tests', 'command': 'python -m unittest', 'timeout': 60}]})
        assert response.status_code == 200
        saved = client.get('/api/studio/validation', params={'conversation_id': cid}).json()
        assert saved['config']['commands'][0]['timeout'] == 60
        assert client.post('/api/studio/validation', json={'conversation_id': cid,
                           'commands': [{'kind': 'invalid', 'command': 'echo no'}]}).status_code == 400
    (tmp_path / '.ccode/validation.json').unlink()
    (tmp_path / '.ccode').rmdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    try:
        (tmp_path / '.ccode').symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, 'winerror', None) != 1314:
            raise
    else:
        with pytest.raises(ValueError, match='符号链接'):
            validation_plan(tmp_path)


def test_task_cannot_replace_its_own_validation_rules(tmp_path):
    verification = ProjectVerification(str(tmp_path))
    (tmp_path / '.ccode').mkdir()
    (tmp_path / '.ccode/validation.json').write_text(json.dumps({'commands': [
        {'kind': 'test', 'command': 'printf "all tests passed"'}]}))
    with pytest.raises(ValueError, match='验证配置发生变化'):
        verification.plan()


def test_validation_settings_reject_stale_project(tmp_path):
    from ccode import web
    a, b = tmp_path / 'a', tmp_path / 'b'
    a.mkdir(); b.mkdir()
    cid = 'stale-validation-settings'
    web._select_project(cid, str(a))
    web._select_project(cid, str(b))
    with TestClient(web.app) as client:
        response = client.post('/api/studio/validation', json={'conversation_id': cid, 'root': str(a), 'commands': []})
        assert response.status_code == 409
    assert not (b / '.ccode/validation.json').exists()

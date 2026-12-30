import asyncio
import hashlib
import json
import os
from pathlib import Path

import pytest
from ccode.project_files import project_root, read_project_file, write_project_file


def test_project_writes_and_conflicts(tmp_path):
    token=project_root.set(str(tmp_path))
    try:
        write_project_file('src/main.py','before')
        original=read_project_file('src/main.py')
        (tmp_path/'src/main.py').write_text('user edit')
        with pytest.raises(ValueError,match='发生变化'):
            write_project_file('src/main.py','agent edit',original['sha256'])
        assert (tmp_path/'src/main.py').read_text()=='user edit'
        latest=read_project_file('src/main.py')
        write_project_file('src/main.py','updated',latest['sha256'])
        assert (tmp_path/'src/main.py').read_text()=='updated'
        with pytest.raises(ValueError):
            write_project_file('../outside','bad')
        try:
            (tmp_path/'link').symlink_to(tmp_path.parent)
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 1314:
                raise
        else:
            with pytest.raises(ValueError):
                write_project_file('link/outside','bad')
    finally:
        project_root.reset(token)


def test_chat_creates_project_in_selected_folder(tmp_path, monkeypatch):
    from ccode import web
    class Model:
        count=0
        async def complete_text(self,prompt):
            self.count+=1
            if self.count==1:
                return json.dumps({'tool':'project_file_write','reason':'implement requested project','path':'src/main.py','content':'print("project-created")\n'})
            return '已创建 src/main.py。'
    model=Model()
    monkeypatch.setattr(web,'create_llm',lambda **kwargs:model)
    result=asyncio.run(web.chat(web.ChatRequest(message='在这个项目里创建 main.py',folder_path=str(tmp_path),conversation_id='project-write-test')))
    assert (tmp_path/'src/main.py').read_text()=='print("project-created")\n'
    assert web._terminal('project-write-test').cwd==str(tmp_path)
    assert web.studio.get(result['task_id'])['root']==str(tmp_path)
    assert project_root.get() is None


def test_edit_recheck_and_review_share_project_root(tmp_path, monkeypatch):
    import subprocess
    from ccode import web
    subprocess.run(['git','init','-q',str(tmp_path)],check=True)
    (tmp_path/'main.py').write_text('original user content')
    original_hash=hashlib.sha256(b'original user content').hexdigest()
    calls=[
        {'tool':'project_file_read','reason':'inspect','path':'main.py'},
        {'tool':'project_file_write','reason':'implement','path':'main.py','content':'changed','expected_sha256':original_hash},
        {'tool':'project_file_read','reason':'verify edit','path':'main.py'},
    ]
    class Model:
        async def complete_text(self,prompt):
            if calls:
                return json.dumps(calls.pop(0))
            return '已写入并重新读取确认修改。'
    monkeypatch.setattr(web,'create_llm',lambda **kw:Model())
    result=asyncio.run(web.chat(web.ChatRequest(message='修改目标文件',folder_path=str(tmp_path))))
    assert len([s for s in result['steps'] if s.get('tool')=='project_file_read'])==2
    task=web.studio.get(result['task_id'])
    assert task['changes'][0]['path']=='main.py'
    web.studio.review(task['id'],'revert')
    assert (tmp_path/'main.py').read_text()=='original user content'


def test_project_write_noop_and_read_pagination(tmp_path):
    from ccode.tools import Action, ToolRegistry
    from ccode.scope import Scope
    token = project_root.set(str(tmp_path))
    async def check():
        tools = ToolRegistry(target='http://127.0.0.1/', scope=Scope.from_file(None, allow_private_networks=True))
        try:
            content = 'abc\n' * 2500
            first = write_project_file('long.txt', content)
            before = (tmp_path / 'long.txt').stat().st_mtime_ns
            assert write_project_file('long.txt', content, first['sha256'])['changed'] is False
            assert (tmp_path / 'long.txt').stat().st_mtime_ns == before
            page = await tools.execute(Action(tool='project_file_read', reason='inspect', path='long.txt'))
            assert page.metadata['next_offset'] == 4200
            assert page.metadata['sha256'] == first['sha256']
            next_page = await tools.execute(Action(tool='project_file_read', reason='continue', path='long.txt', offset=4200))
            assert next_page.metadata['next_offset'] == 8400
            outside = await tools.execute(Action(tool='host_folder_read', reason='inspect', path=str(tmp_path.parent)))
            assert outside.ok is False
        finally:
            await tools.close()
    try:
        asyncio.run(check())
    finally:
        project_root.reset(token)


def _seed_validation_project(tmp_path):
    (tmp_path / 'tests').mkdir()
    (tmp_path / 'tests/test_value.py').write_text(
        'import unittest\nfrom pathlib import Path\n\n'
        'class ValueTest(unittest.TestCase):\n'
        '    def test_value(self):\n'
        '        self.assertEqual(Path("value.txt").read_text(), "good")\n')


def test_automatic_verification_repairs_from_actual_failure(tmp_path, monkeypatch):
    from ccode import web
    _seed_validation_project(tmp_path)
    replies = [
        {'tool': 'project_file_write', 'reason': 'implement', 'path': 'value.txt', 'content': 'bad!'},
        '修改已经完成，测试全部通过。',
        {'tool': 'project_file_write', 'reason': 'fix actual assertion', 'path': 'value.txt', 'content': 'good',
         'expected_sha256': hashlib.sha256(b'bad!').hexdigest()},
        '已按失败断言修复 value.txt。',
    ]
    prompts = []
    class Model:
        async def complete_text(self, prompt):
            prompts.append(prompt)
            reply = replies.pop(0)
            return json.dumps(reply) if isinstance(reply, dict) else reply
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    result = asyncio.run(web.chat(web.ChatRequest(message='实现这个项目', folder_path=str(tmp_path))))
    assert (tmp_path / 'value.txt').read_text() == 'good'
    assert result['verification']['status'] == 'passed'
    assert result['verification']['repair_attempts'] == 1
    checks = [s for s in result['steps'] if s.get('verification')]
    assert [c['exit_code'] for c in checks] == [1, 0]
    assert 'AssertionError' in checks[0]['output']
    assert any('Automatic verification FAILED' in prompt for prompt in prompts)
    assert 'pycache_prefix=' in checks[0]['command']
    assert checks[0]['command'] != checks[1]['command']


def test_verification_failure_is_bounded_and_overrides_model_claim(tmp_path, monkeypatch):
    from ccode import web
    _seed_validation_project(tmp_path)
    replies = []
    old = None
    for content in ('bad1', 'bad2', 'bad3'):
        call = {'tool': 'project_file_write', 'reason': 'implement', 'path': 'value.txt', 'content': content}
        if old:
            call['expected_sha256'] = hashlib.sha256(old.encode()).hexdigest()
        replies.extend([json.dumps(call), '所有测试都通过了。'])
        old = content
    class Model:
        async def complete_text(self, prompt):
            return replies.pop(0) if replies else '所有测试都通过了。'
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    result = asyncio.run(web.chat(web.ChatRequest(message='实现项目', folder_path=str(tmp_path))))
    assert result['verification']['status'] == 'failed'
    assert result['verification']['repair_attempts'] == 2
    assert len([s for s in result['steps'] if s.get('verification')]) == 3
    assert result['status'] == 'failed'
    assert '所有测试都通过了' not in result['response']
    assert '未通过' in result['response']


def test_terminal_changes_trigger_checks_but_printf_is_not_evidence(tmp_path, monkeypatch):
    from ccode import web
    _seed_validation_project(tmp_path)
    cmd = "[IO.File]::WriteAllText('value.txt', 'good')" if os.name == 'nt' else 'printf good > value.txt'
    replies = [json.dumps({'tool': 'terminal_run', 'reason': 'implement', 'command': cmd}),
               '已完成 value.txt 的修改。']
    class Model:
        async def complete_text(self, prompt):
            return replies.pop(0)
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    result = asyncio.run(web.chat(web.ChatRequest(message='实现项目', folder_path=str(tmp_path))))
    assert result['verification']['status'] == 'passed'
    assert len(result['verification']['checks']) == 1
    assert 'unittest discover' in result['verification']['checks'][0]['command']
    assert 'printf' not in result['verification']['checks'][0]['command']
    assert 'WriteAllText' not in result['verification']['checks'][0]['command']


def test_failed_write_and_noop_do_not_trigger_validation(tmp_path, monkeypatch):
    from ccode import web
    _seed_validation_project(tmp_path)
    (tmp_path / 'value.txt').write_text('good')
    for sha in ('0' * 64, hashlib.sha256(b'good').hexdigest()):
        replies = [json.dumps({'tool': 'project_file_write', 'reason': 'write', 'path': 'value.txt',
                               'content': 'good', 'expected_sha256': sha}), '文件内容无需更新。']
        class Model:
            async def complete_text(self, prompt):
                return replies.pop(0)
        monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
        result = asyncio.run(web.chat(web.ChatRequest(message='修改项目文件', folder_path=str(tmp_path))))
        assert result['verification']['status'] == 'not_verified'
        assert not result['verification']['checks']
        assert not any(s.get('verification') for s in result['steps'])


def test_verification_evidence_requires_exit_code_and_latest_revision(tmp_path):
    from ccode.project_validation import ProjectVerification
    (tmp_path / 'value.txt').write_text('old')
    verification = ProjectVerification(str(tmp_path))
    evidence = verification.record([{'command': 'tests', 'ok': True, 'output': 'tests passed'}], verification.revision)
    assert evidence['status'] == 'not_verified'
    evidence = verification.record([{'command': 'tests', 'ok': True, 'exit_code': 0}], verification.revision)
    assert evidence['status'] == 'passed'
    (tmp_path / 'value.txt').write_text('new')
    assert verification.observe()
    assert verification.evidence['status'] == 'not_verified'
    before = verification.revision
    (tmp_path / 'value.txt').write_text('modified during test')
    assert verification.record([{'command': 'tests', 'ok': True, 'exit_code': 0}], before)['status'] == 'not_verified'


def test_named_file_in_folder_bypasses_unrelated_large_files_and_writes_code(tmp_path, monkeypatch):
    from ccode import web
    folder = tmp_path / 'C++算法'
    folder.mkdir()
    (folder / '1.py').write_text('fig, ax = plt.subplots(figsize=(12, 8))\n' * 150)
    (folder / 'test.cpp').write_text('')
    prompts = []
    class Model:
        calls = 0
        async def complete_text(self, prompt):
            self.calls += 1
            prompts.append(prompt)
            if self.calls == 1:
                return '下面是修改后的阶乘代码：\n\n```cpp\n#include <iostream>\nusing namespace std;\nlong long fact(int n){return n<=1?1:n*fact(n-1);}\nint main(){int n;cin>>n;cout<<fact(n)<<endl;return 0;}\n```'
            return '已将 `test.cpp` 修改为计算 n 的阶乘。'
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    result = asyncio.run(web.chat(web.ChatRequest(message='修改C++算法里面的test.cpp 改为计算n的阶乘', folder_path=str(folder))))
    assert 'plt.subplots' not in prompts[0]
    assert 'plt.subplots' not in result['response']
    assert 'fact(int n)' in (folder / 'test.cpp').read_text()
    assert any(s.get('tool') == 'project_file_read' and str(s.get('path', '')).endswith('test.cpp') for s in result['steps'])
    assert any(s.get('tool') == 'project_file_write' and s.get('ok') for s in result['steps'])
    assert result['changes'][0]['name'] == 'test.cpp'
    assert result['changes'][0]['added'] >= 4


def test_streaming_line_range_read_over_1mb_symbol_outline_and_large_mention_card(tmp_path):
    from ccode.tools import Action, ToolRegistry
    from ccode.scope import Scope
    from ccode.chat_agent import _load_mentioned_project_files

    # Create a >1.4 MiB Python file (over legacy 1 MiB LIMIT) with real symbols
    big_py = tmp_path / 'huge_module.py'
    header = (
        'class DataEngine:\n'
        '    def boot(self):\n'
        '        return True\n\n'
        'async def process_batch(items):\n'
        '    return len(items)\n\n'
    )
    filler = ''.join(f'LINE_{i:05d} = "{("x" * 72)}"\n' for i in range(1, 18000))
    tail = '\ndef final_hook():\n    return "END_MARKER"\n'
    big_py.write_text(header + filler + tail, encoding='utf-8')
    assert big_py.stat().st_size > 1_400_000

    # Also test JS and Rust outlines
    (tmp_path / 'ui.js').write_text('export class Panel {\n  render() {}\n}\nexport async function initApp() {}\n', encoding='utf-8')
    (tmp_path / 'lib.rs').write_text('pub struct Engine {}\npub async fn start_engine() {}\n', encoding='utf-8')

    token = project_root.set(str(tmp_path))

    async def check():
        tools = ToolRegistry(target='http://127.0.0.1/', scope=Scope.from_file(None, allow_private_networks=True))
        try:
            # 1. Outline extracts Python AST symbols with exact line spans even on >1.4 MiB file
            out_py = await tools.execute(Action(tool='project_file_outline', reason='inspect map', path='huge_module.py'))
            assert out_py.ok
            assert 'DataEngine' in out_py.output
            assert 'DataEngine.boot' in out_py.output
            assert 'process_batch' in out_py.output
            assert 'final_hook' in out_py.output
            assert out_py.metadata['total_lines'] > 17900

            out_js = await tools.execute(Action(tool='project_file_outline', reason='inspect js', path='ui.js'))
            assert out_js.ok and 'Panel' in out_js.output and 'initApp' in out_js.output
            out_rs = await tools.execute(Action(tool='project_file_outline', reason='inspect rs', path='lib.rs'))
            assert out_rs.ok and 'Engine' in out_rs.output and 'start_engine' in out_rs.output

            # 2. Streaming line-range read jumps directly to the end of the >1.4 MiB file without hitting 1 MiB cap
            total_lines = out_py.metadata['total_lines']
            tail_read = await tools.execute(Action(
                tool='project_file_read', reason='read tail',
                path='huge_module.py', start_line=total_lines - 5, end_line=total_lines,
            ))
            assert tail_read.ok
            assert 'END_MARKER' in tail_read.output
            assert tail_read.metadata['mode'] == 'lines'
            assert tail_read.metadata['has_more'] is False
            assert len(tail_read.metadata['sha256']) == 64

            # 3. Reading >1 MiB file without explicit start_line auto-switches to bounded line streaming
            head_read = await tools.execute(Action(tool='project_file_read', reason='read head', path='huge_module.py'))
            assert head_read.ok
            assert head_read.metadata['mode'] == 'lines'
            assert head_read.metadata['start_line'] == 1
            assert head_read.metadata['has_more'] is True
            assert head_read.metadata['next_start_line'] > 1
        finally:
            await tools.close()

    try:
        asyncio.run(check())
    finally:
        project_root.reset(token)

    # 4. @large-file mention returns a compact lightweight outline index card instead of skipping or dumping 1.4 MiB
    cards = _load_mentioned_project_files(str(tmp_path), '帮我优化 @huge_module.py 的 final_hook')
    assert len(cards) == 1
    rel, body = cards[0]
    assert rel == 'huge_module.py'
    assert len(body) <= 4000
    assert 'Large file index' in body
    assert 'final_hook' in body
    assert 'start_line' in body


def test_file_view_and_raw_image_preview(tmp_path, monkeypatch):
    import struct
    from fastapi.testclient import TestClient
    from ccode import web

    # Minimal valid PNG header with width=320, height=180
    png_bytes = (
        b'\x89PNG\r\n\x1a\n'
        + struct.pack('>I', 13) + b'IHDR'
        + struct.pack('>IIBBBBB', 320, 180, 8, 6, 0, 0, 0)
        + b'\x00\x00\x00\x00'
    )
    img_path = tmp_path / 'preview.png'
    img_path.write_bytes(png_bytes)
    bin_path = tmp_path / 'blob.bin'
    bin_path.write_bytes(b'\x00\x01\x02\x03')

    monkeypatch.setattr(web, 'resolve_project', lambda cid=None: str(tmp_path))
    client = TestClient(web.app)

    r_meta = client.get('/api/file-view', params={'path': str(img_path)})
    assert r_meta.status_code == 200
    meta = r_meta.json()
    assert meta['kind'] == 'image'
    assert meta['mime'] == 'image/png'
    assert meta['width'] == 320 and meta['height'] == 180
    assert meta['size'] == len(png_bytes)

    r_raw = client.get('/api/file-raw', params={'path': str(img_path)})
    assert r_raw.status_code == 200
    assert r_raw.headers['content-type'].startswith('image/png')
    assert r_raw.content == png_bytes

    r_bin = client.get('/api/file-raw', params={'path': str(bin_path)})
    assert r_bin.status_code == 415


def test_file_view_supports_office_pdf_and_binary_inspection(tmp_path, monkeypatch):
    import zipfile
    from fastapi.testclient import TestClient
    from ccode import web

    pdf_path = tmp_path / 'sample.pdf'
    pdf_path.write_bytes(b'%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n')

    docx_path = tmp_path / 'report.docx'
    with zipfile.ZipFile(docx_path, 'w') as zf:
        zf.writestr('[Content_Types].xml', '<Types/>')

    zip_path = tmp_path / 'bundle.zip'
    with zipfile.ZipFile(zip_path, 'w') as zf:
        zf.writestr('docs/readme.txt', 'hello archive')

    bin_path = tmp_path / 'firmware.bin'
    bin_path.write_bytes(b'\x7fELF\x00\x01HelloWorldBinary\x00\xff')

    monkeypatch.setattr(web, 'resolve_project', lambda cid=None: str(tmp_path))
    client = TestClient(web.app)

    r_pdf = client.get('/api/file-view', params={'path': str(pdf_path)})
    assert r_pdf.status_code == 200
    assert r_pdf.json()['kind'] == 'office'
    assert r_pdf.json()['format'] == 'pdf'

    r_pdf_raw = client.get('/api/file-raw', params={'path': str(pdf_path)})
    assert r_pdf_raw.status_code == 200
    assert r_pdf_raw.headers['content-type'].startswith('application/pdf')

    r_docx = client.get('/api/file-view', params={'path': str(docx_path)})
    assert r_docx.status_code == 200
    assert r_docx.json()['kind'] == 'office'
    assert r_docx.json()['format'] == 'docx'

    r_zip = client.get('/api/file-view', params={'path': str(zip_path)})
    assert r_zip.status_code == 200
    zip_meta = r_zip.json()
    assert zip_meta['kind'] == 'binary'
    assert any(e['name'] == 'docs/readme.txt' for e in zip_meta['archive_entries'])

    r_bin = client.get('/api/file-view', params={'path': str(bin_path)})
    assert r_bin.status_code == 200
    bin_meta = r_bin.json()
    assert bin_meta['kind'] == 'binary'
    assert 'ELF' in bin_meta['magic']
    assert '7F 45 4C 46' in bin_meta['hex_preview']
    assert 'HelloWorldBinary' in bin_meta['strings_preview']


def test_editor_revision_conflict_preserves_both_versions(tmp_path, monkeypatch):
    from ccode import web
    from types import SimpleNamespace
    monkeypatch.setattr(web, "resolve_project", lambda _: str(tmp_path))
    monkeypatch.setattr(web, "sandbox", SimpleNamespace(
        is_fail_closed=False, get_mode=lambda _: "workspace",
        backup_before_write=lambda *a, **k: SimpleNamespace(backup_id="revision-test")))
    file = tmp_path / "draft.txt"
    file.write_text("before")
    viewed = web._read_view_file_sync("draft.txt", tmp_path)
    draft = web.FileSaveRequest(path="draft.txt", content="editor", revision=viewed["revision"])
    saved = asyncio.run(web.save_file_endpoint(draft))
    assert saved["revision"] == hashlib.sha256(b"editor").hexdigest()
    file.write_text("external")
    with pytest.raises(web.HTTPException) as exc:
        asyncio.run(web.save_file_endpoint(draft))
    assert exc.value.status_code == 409
    assert file.read_text() == "external" and draft.content == "editor"
    file.unlink()
    with pytest.raises(web.HTTPException) as exc:
        asyncio.run(web.save_file_endpoint(draft))
    assert exc.value.status_code == 409 and not file.exists()

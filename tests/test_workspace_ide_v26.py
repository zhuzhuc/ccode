"""Comprehensive backend & API tests for Issue #23 (v2.6 IDE & Project Workspace)."""
from __future__ import annotations

import hashlib
import subprocess
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True).stdout


def _init_git_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, 'init', '-q')
    _git(path, 'config', 'user.email', 'v26@example.invalid')
    _git(path, 'config', 'user.name', 'V26 Tester')
    return path


# ─── Item 1: Tree pagination & filename search including PDF/images/Office/dotfiles ──

def test_project_tree_pagination_and_truncated_metadata(tmp_path):
    from ccode import web

    proj = tmp_path / 'paginated'
    proj.mkdir()
    for i in range(12):
        (proj / f'file_{i:02d}.txt').write_text(f'line {i}\n', encoding='utf-8')

    cid = 'v26-tree-page'
    web._select_project(cid, str(proj))
    with TestClient(web.app) as client:
        p1 = client.get('/api/project/tree', params={'conversation_id': cid, 'offset': 0, 'limit': 5}).json()
        assert p1['total'] == 12
        assert p1['truncated'] is True
        assert len(p1['entries']) == 5

        p2 = client.get('/api/project/tree', params={'conversation_id': cid, 'offset': 5, 'limit': 5}).json()
        assert p2['total'] == 12
        assert p2['truncated'] is True
        assert len(p2['entries']) == 5

        p3 = client.get('/api/project/tree', params={'conversation_id': cid, 'offset': 10, 'limit': 5}).json()
        assert p3['total'] == 12
        assert p3['truncated'] is False
        assert len(p3['entries']) == 2
        names = [e['name'] for e in (p1['entries'] + p2['entries'] + p3['entries'])]
        assert len(set(names)) == 12


def test_project_files_include_all_finds_media_office_and_dotfiles(tmp_path):
    from ccode import web

    proj = tmp_path / 'allfiles'
    proj.mkdir()
    (proj / '.gitignore').write_text('*.log\n', encoding='utf-8')
    (proj / 'spec.pdf').write_bytes(b'%PDF-1.4\n')
    (proj / 'logo.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    (proj / 'report.docx').write_bytes(b'PK\x03\x04')
    (proj / 'sheet.xlsx').write_bytes(b'PK\x03\x04')
    (proj / 'slides.pptx').write_bytes(b'PK\x03\x04')
    (proj / 'app.py').write_text('print("hi")\n', encoding='utf-8')
    (proj / '.git').mkdir()
    (proj / '.git' / 'HEAD').write_text('ref: refs/heads/main\n', encoding='utf-8')
    (proj / 'node_modules' / 'pkg').mkdir(parents=True)
    (proj / 'node_modules' / 'pkg' / 'index.js').write_text('module.exports = 1;\n', encoding='utf-8')

    cid = 'v26-include-all'
    web._select_project(cid, str(proj))
    with TestClient(web.app) as client:
        # include_all=true returns PDFs, images, Office docs, and dotfiles while excluding .git and node_modules
        res_all = client.get('/api/project/files', params={'conversation_id': cid, 'include_all': 'true', 'limit': 50}).json()
        paths_all = {f['path'] for f in res_all['files']}
        assert {'spec.pdf', 'logo.png', 'report.docx', 'sheet.xlsx', 'slides.pptx', '.gitignore', 'app.py'}.issubset(paths_all)
        assert not any(p.startswith('.git/') or p.startswith('node_modules/') for p in paths_all)

        # include_all=false keeps text-only mention behavior safe
        res_text = client.get('/api/project/files', params={'conversation_id': cid, 'include_all': 'false', 'limit': 50}).json()
        paths_text = {f['path'] for f in res_text['files']}
        assert 'app.py' in paths_text
        assert 'spec.pdf' not in paths_text
        assert 'logo.png' not in paths_text

        # Tree search defaults to include_all=true so PDFs & images are searchable in Explorer
        res_tree_q = client.get('/api/project/tree', params={'conversation_id': cid, 'q': 'spec.pdf'}).json()
        assert any(e['name'] == 'spec.pdf' for e in res_tree_q['entries'])


# ─── Item 2: Multi-tab Editor 409 Conflict Payload ──────────────────────────

def test_file_save_409_conflict_includes_current_content_and_revision(tmp_path):
    from ccode import web

    proj = tmp_path / 'conflict_proj'
    proj.mkdir()
    target = proj / 'notes.txt'
    target.write_bytes(b'v1 initial\n')

    cid = 'v26-conflict'
    web._select_project(cid, str(proj))
    with TestClient(web.app) as client:
        view = client.get('/api/file-view', params={'path': str(target), 'conversation_id': cid}).json()
        rev_v1 = view['revision']

        # External modification on disk
        target.write_bytes(b'v2 external disk edit\n')
        expected_v2_rev = hashlib.sha256(b'v2 external disk edit\n').hexdigest()

        conflict = client.post(
            '/api/file-save',
            json={'path': str(target), 'revision': rev_v1, 'content': 'local draft edit\n', 'conversation_id': cid},
        )
        assert conflict.status_code == 409
        body = conflict.json()
        assert 'detail' in body
        assert body['current_content'] == 'v2 external disk edit\n'
        assert body['current_revision'] == expected_v2_rev
        assert body['deleted'] is False

        # Force overwrite using current_revision succeeds
        forced = client.post(
            '/api/file-save',
            json={'path': str(target), 'revision': body['current_revision'], 'content': 'local draft edit\n', 'conversation_id': cid},
        )
        assert forced.status_code == 200
        assert forced.json()['ok'] is True
        assert target.read_text(encoding='utf-8') == 'local draft edit\n'

        # External deletion returns deleted=True & current_revision=None
        stale_rev = forced.json()['revision']
        target.unlink()
        conflict_del = client.post(
            '/api/file-save',
            json={'path': str(target), 'revision': stale_rev, 'content': 'recreate\n', 'conversation_id': cid},
        )
        assert conflict_del.status_code == 409
        assert conflict_del.json()['deleted'] is True
        assert conflict_del.json()['current_revision'] is None


# ─── Item 3: Project & Cross-Project Full-Text Search ───────────────────────

def test_fulltext_search_single_and_cross_project(tmp_path):
    from ccode import web

    p1 = tmp_path / 'alpha_proj'
    p2 = tmp_path / 'beta_proj'
    p1.mkdir()
    p2.mkdir()
    (p1 / 'service.py').write_text('def CalcTotal(x):\n    return x * 42  # NEEDLE_V26\n', encoding='utf-8')
    (p1 / 'readme.md').write_text('needle_v26 lowercase docs\n', encoding='utf-8')
    (p1 / 'bin.dat').write_bytes(b'\x00\x01NEEDLE_V26\x00')
    (p1 / 'node_modules').mkdir()
    (p1 / 'node_modules' / 'ignored.js').write_text('NEEDLE_V26\n', encoding='utf-8')
    (p2 / 'worker.js').write_text('const token = "NEEDLE_V26_CROSS";\n', encoding='utf-8')

    cid1 = 'v26-search-1'
    cid2 = 'v26-search-2'
    web._select_project(cid1, str(p1))
    web._select_project(cid2, str(p2))

    with TestClient(web.app) as client:
        # Case-insensitive default
        r1 = client.get('/api/project/search', params={'conversation_id': cid1, 'q': 'needle_v26'}).json()
        assert r1['total_matches'] == 2
        assert {f['path'] for f in r1['files']} == {'service.py', 'readme.md'}

        # Case-sensitive + glob
        r2 = client.get(
            '/api/project/search',
            params={'conversation_id': cid1, 'q': 'NEEDLE_V26', 'case_sensitive': 'true', 'glob': '*.py'},
        ).json()
        assert r2['total_matches'] == 1
        hit = r2['matches'][0]
        assert hit['path'] == 'service.py'
        assert hit['line'] == 2
        assert hit['text'][hit['match_start']:hit['match_end']] == 'NEEDLE_V26'

        # Regex search
        r3 = client.get(
            '/api/project/search',
            params={'conversation_id': cid1, 'q': r'Calc\w+\(x\)', 'regex': 'true'},
        ).json()
        assert r3['total_matches'] == 1
        assert r3['matches'][0]['line'] == 1

        # Cross-project search across recent projects
        r_multi = client.get('/api/projects/search', params={'q': 'NEEDLE_V26', 'conversation_id': cid1}).json()
        assert r_multi['total_matches'] >= 3
        roots_found = {Path(p['root']).resolve() for p in r_multi['projects']}
        assert p1.resolve() in roots_found and p2.resolve() in roots_found


# ─── Item 4: PDF Search, Cross-Run Word Replace, Local Office Edits, Backend Excel Filter ──

def test_pdf_search_and_local_pdf_copy(tmp_path):
    pymupdf = pytest.importorskip('pymupdf')
    from ccode import web
    from ccode.office import search_pdf_text

    proj = tmp_path / 'office_pdf'
    proj.mkdir()
    pdf_path = proj / 'manual.pdf'
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 80), 'Chapter One: Quantum Engine overview')
        doc.new_page().insert_text((50, 80), 'Chapter Two: Diagnostics and Metrics')
        doc.new_page().insert_text((50, 80), 'Chapter Three: quantum tuning guide')
        doc.save(pdf_path)

    # Direct search_pdf_text (case-insensitive vs case-sensitive)
    res_ci = search_pdf_text(pdf_path, 'quantum', case_sensitive=False)
    assert res_ci['total_pages'] == 3
    assert res_ci['total_hits'] == 2
    assert [m['page'] for m in res_ci['matches']] == [0, 2]

    res_cs = search_pdf_text(pdf_path, 'Quantum', case_sensitive=True)
    assert res_cs['total_hits'] == 1
    assert [m['page'] for m in res_cs['matches']] == [0]

    cid = 'v26-pdf'
    web._select_project(cid, str(proj))
    with TestClient(web.app) as client:
        # Local PDF search route
        r_search = client.get('/api/office/local-search', params={'conversation_id': cid, 'path': str(pdf_path), 'q': 'Diagnostics'})
        assert r_search.status_code == 200
        assert r_search.json()['matches'][0]['page'] == 1

        # Uploaded PDF search route
        up = client.post('/api/upload', files={'file': ('manual.pdf', pdf_path.read_bytes(), 'application/pdf')})
        assert up.status_code == 200
        fid = up.json()['file_id']
        r_up_search = client.get(f'/api/files/{fid}/pdf-search', params={'q': 'Quantum'})
        assert r_up_search.status_code == 200
        assert r_up_search.json()['total_hits'] == 2

        # Local PDF note copy (copy-by-default preserves original)
        orig_bytes = pdf_path.read_bytes()
        r_copy = client.post(
            '/api/office/local-pdf-copy',
            json={'conversation_id': cid, 'path': str(pdf_path), 'page': 0, 'action': 'note', 'text': 'Review note v26'},
        )
        assert r_copy.status_code == 200, r_copy.text
        copy_path = Path(r_copy.json()['path'])
        assert copy_path.is_file() and copy_path != pdf_path
        assert pdf_path.read_bytes() == orig_bytes
        prev = client.get('/api/office/local-preview', params={'conversation_id': cid, 'path': str(copy_path), 'page': 0}).json()
        assert 'Review note v26' in prev['notes']

        # Out-of-project path blocked with 403
        outside = tmp_path / 'outside.pdf'
        outside.write_bytes(orig_bytes)
        r_denied = client.post(
            '/api/office/local-pdf-copy',
            json={'conversation_id': cid, 'path': str(outside), 'page': 0, 'action': 'rotate', 'text': ''},
        )
        assert r_denied.status_code == 403


def test_word_cross_run_replace_and_local_replace_copy(tmp_path):
    docx = pytest.importorskip('docx')
    from ccode import web
    from ccode.office import replace_document_text

    proj = tmp_path / 'office_word'
    proj.mkdir()
    doc_path = proj / 'proposal.docx'

    doc = docx.Document()
    p = doc.add_paragraph()
    r1 = p.add_run('Hello ')
    r1.bold = True
    r2 = p.add_run('Wor')
    r2.italic = True
    p.add_run('ld and Hello ')
    p.add_run('World!')
    doc.save(doc_path)

    info = SimpleNamespace(filename=doc_path.name, file_path=doc_path, size=doc_path.stat().st_size)
    out_bytes, matches = replace_document_text(info, 'Hello World', 'Hi Ccode')
    assert matches == 2
    edited = docx.Document(BytesIO(out_bytes))
    assert edited.paragraphs[0].text == 'Hi Ccode and Hi Ccode!'
    # First matched run preserves bold formatting
    assert edited.paragraphs[0].runs[0].bold is True

    # Test local replace copy HTTP endpoint
    cid = 'v26-word'
    web._select_project(cid, str(proj))
    with TestClient(web.app) as client:
        orig_bytes = doc_path.read_bytes()
        r = client.post(
            '/api/office/local-replace-copy',
            json={'conversation_id': cid, 'path': str(doc_path), 'original': 'Hello World', 'replacement': 'Greetings'},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body['replacements'] == 2
        copy_path = Path(body['path'])
        assert copy_path.is_file() and copy_path != doc_path
        assert doc_path.read_bytes() == orig_bytes
        assert docx.Document(copy_path).paragraphs[0].text == 'Greetings and Greetings!'


def test_local_excel_filter_cross_page_and_chart_copy(tmp_path):
    openpyxl = pytest.importorskip('openpyxl')
    from ccode import web

    proj = tmp_path / 'office_excel'
    proj.mkdir()
    xlsx_path = proj / 'metrics.xlsx'

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Sales'
    ws.append(['Region', 'Score', 'Note'])
    for i in range(1, 141):
        region = 'APAC' if i > 120 else 'EMEA'
        ws.append([region, i * 10, f'row-{i}'])
    wb.save(xlsx_path)

    cid = 'v26-excel'
    web._select_project(cid, str(proj))
    with TestClient(web.app) as client:
        # Cross-page filter finds rows 121..140 (beyond client 100-row preview!) sorted desc by Score
        r_flt = client.get(
            '/api/office/local-excel-filter',
            params={
                'conversation_id': cid,
                'path': str(xlsx_path),
                'sheet': 'Sales',
                'q': '1350',
                'column': 'Score',
                'condition': 'gt',
                'sort_col': 'Score',
                'sort_dir': 'desc',
            },
        )
        assert r_flt.status_code == 200, r_flt.text
        flt = r_flt.json()
        assert flt['total_rows'] == 140
        assert flt['filtered_rows'] == 5  # 1360, 1370, 1380, 1390, 1400
        assert [int(r[1]) for r in flt['rows']] == [1400, 1390, 1380, 1370, 1360]

        # Chart copy (pie & bar)
        r_chart = client.post(
            '/api/office/local-chart-copy',
            json={
                'conversation_id': cid,
                'path': str(xlsx_path),
                'sheet': 'Sales',
                'kind': 'pie',
                'region': 'A1:B6',
                'title': 'Top 5 Sales',
            },
        )
        assert r_chart.status_code == 200, r_chart.text
        chart_path = Path(r_chart.json()['path'])
        assert chart_path.is_file()
        loaded = openpyxl.load_workbook(chart_path)
        try:
            assert len(loaded['Sales']._charts) == 1
        finally:
            loaded.close()


# ─── Item 5: Git Status, Log, Diff, Hunk-Level Accept/Reject & TaskStudio Hunk Review ──

def test_git_scm_status_log_diff_and_hunk_accept_reject(tmp_path):
    from ccode import web

    repo = _init_git_repo(tmp_path / 'git_hunk_repo')
    lines = [f'line {i:02d}' for i in range(1, 31)]
    target = repo / 'app.py'
    target.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    _git(repo, 'add', 'app.py')
    _git(repo, 'commit', '-qm', 'initial commit')

    # Modify two distant sections -> 2 distinct hunks
    edited = list(lines)
    edited[1] = 'line 02 UPDATED_HUNK_A'
    edited[26] = 'line 27 UPDATED_HUNK_B'
    target.write_text('\n'.join(edited) + '\n', encoding='utf-8')

    cid = 'v26-git'
    web._select_project(cid, str(repo))
    with TestClient(web.app) as client:
        st = client.get('/api/git/status', params={'conversation_id': cid}).json()
        assert st['is_repo'] is True
        assert any(item['path'] == 'app.py' for item in st['unstaged'])

        lg = client.get('/api/git/log', params={'conversation_id': cid}).json()
        assert len(lg['commits']) == 1
        assert lg['commits'][0]['subject'] == 'initial commit'

        diff = client.get('/api/git/diff', params={'conversation_id': cid, 'path': 'app.py'}).json()
        assert len(diff['hunks']) == 2

        # Accept (stage) ONLY hunk 0
        acc = client.post('/api/git/hunk', json={'conversation_id': cid, 'path': 'app.py', 'hunk_index': 0, 'action': 'accept'})
        assert acc.status_code == 200, acc.text
        staged_diff = client.get('/api/git/diff', params={'conversation_id': cid, 'path': 'app.py', 'staged': 'true'}).json()
        unstaged_diff = client.get('/api/git/diff', params={'conversation_id': cid, 'path': 'app.py', 'staged': 'false'}).json()
        assert 'UPDATED_HUNK_A' in staged_diff['diff']
        assert 'UPDATED_HUNK_B' not in staged_diff['diff']
        assert 'UPDATED_HUNK_B' in unstaged_diff['diff']
        assert len(unstaged_diff['hunks']) == 1

        # Reject (discard) remaining unstaged hunk (hunk B)
        rej = client.post('/api/git/hunk', json={'conversation_id': cid, 'path': 'app.py', 'hunk_index': 0, 'action': 'reject'})
        assert rej.status_code == 200, rej.text
        final_text = target.read_text(encoding='utf-8')
        assert 'UPDATED_HUNK_A' in final_text
        assert 'UPDATED_HUNK_B' not in final_text

        # Unstage hunk A
        uns = client.post('/api/git/hunk', json={'conversation_id': cid, 'path': 'app.py', 'hunk_index': 0, 'action': 'unstage'})
        assert uns.status_code == 200, uns.text
        st2 = uns.json()['status']
        assert st2['staged'] == []
        assert any(item['path'] == 'app.py' for item in st2['unstaged'])


def test_task_studio_review_hunk_accept_and_reject(tmp_path):
    from ccode import web
    from ccode.api_models import ChatRequest

    proj = tmp_path / 'studio_hunk_proj'
    proj.mkdir()
    lines = [f'row {i:02d}' for i in range(1, 26)]
    f = proj / 'module.py'
    f.write_text('\n'.join(lines) + '\n', encoding='utf-8')

    tid = web.studio.start(ChatRequest(message='update two blocks', folder_path=str(proj)), proj)
    modified = list(lines)
    modified[2] = 'row 03 AGENT_KEEP'
    modified[22] = 'row 23 AGENT_DROP'
    f.write_text('\n'.join(modified) + '\n', encoding='utf-8')
    web.studio.finish(tid, 'completed')

    with TestClient(web.app) as client:
        # Accept hunk 0 (AGENT_KEEP)
        r1 = client.post(f'/api/studio/tasks/{tid}/review-hunk', json={'path': 'module.py', 'hunk_index': 0, 'action': 'accept'})
        assert r1.status_code == 200, r1.text
        # Now only 1 hunk remains (AGENT_DROP); reject it
        r2 = client.post(f'/api/studio/tasks/{tid}/review-hunk', json={'path': 'module.py', 'hunk_index': 0, 'action': 'reject'})
        assert r2.status_code == 200, r2.text
        body = r2.json()
        assert body['review'] == 'mixed'
        final_content = f.read_text(encoding='utf-8')
        assert 'AGENT_KEEP' in final_content
        assert 'AGENT_DROP' not in final_content


# ─── Item 6: File History Rollback, Recent Projects Restore, Non-Git Task Isolation ──

def test_file_version_history_and_rollback(tmp_path):
    from ccode import web

    proj = tmp_path / 'history_proj'
    proj.mkdir()
    target = proj / 'config.yaml'
    target.write_bytes(b'version: 1\n')

    cid = 'v26-history'
    web._select_project(cid, str(proj))
    with TestClient(web.app) as client:
        v1 = client.get('/api/file-view', params={'path': str(target), 'conversation_id': cid}).json()
        s2 = client.post('/api/file-save', json={'path': str(target), 'revision': v1['revision'], 'content': 'version: 2\n', 'conversation_id': cid}).json()
        assert s2['ok'] is True
        s3 = client.post('/api/file-save', json={'path': str(target), 'revision': s2['revision'], 'content': 'version: 3\n', 'conversation_id': cid}).json()
        assert s3['ok'] is True

        hist = client.get('/api/files/history', params={'conversation_id': cid, 'path': str(target)}).json()
        versions = hist['versions']
        assert len(versions) >= 2
        # Newest-first ordering; find backup corresponding to version: 1
        v1_entry = next(v for v in versions if 'version: 1' in (v.get('diff') or ''))
        rb = client.post(
            '/api/files/rollback',
            json={'conversation_id': cid, 'path': str(target), 'version_id': v1_entry['id']},
        )
        assert rb.status_code == 200, rb.text
        rb_data = rb.json()
        assert rb_data['ok'] is True
        assert rb_data['content'] == 'version: 1\n'
        assert rb_data['revision'] == hashlib.sha256(b'version: 1\n').hexdigest()
        assert rb_data['pre_backup_id']
        assert target.read_text(encoding='utf-8') == 'version: 1\n'


def test_recent_projects_recorded_and_state_restored(tmp_path):
    from ccode import web

    p1 = tmp_path / 'recent_one'
    p2 = tmp_path / 'recent_two'
    p1.mkdir()
    p2.mkdir()

    cid = 'v26-recent'
    web._select_project(cid, str(p1))
    web._select_project(cid, str(p2))

    with TestClient(web.app) as client:
        save_res = client.post(
            '/api/projects/recent/state',
            json={
                'conversation_id': cid,
                'root': str(p2),
                'open_tabs': ['src/main.py', 'README.md'],
                'expanded_dirs': ['src', 'src/utils'],
            },
        )
        assert save_res.status_code == 200, save_res.text

        recent = client.get('/api/projects/recent', params={'limit': 10}).json()['projects']
        by_root = {Path(item['root']).resolve(): item for item in recent}
        assert p1.resolve() in by_root and p2.resolve() in by_root
        assert by_root[p2.resolve()]['open_tabs'] == ['src/main.py', 'README.md']
        assert by_root[p2.resolve()]['expanded_dirs'] == ['src', 'src/utils']


def test_non_git_task_directory_isolation_lifecycle(tmp_path):
    from ccode.workspaces import Workspaces

    plain = tmp_path / 'plain_non_git'
    plain.mkdir()
    (plain / 'keep.txt').write_text('original\n', encoding='utf-8')
    (plain / 'remove_me.txt').write_text('bye\n', encoding='utf-8')

    mgr = Workspaces(tmp_path / 'ws.sqlite3', tmp_path / 'isolated')
    # Auto-detects non-Git directory and creates isolated snapshot copy!
    val = mgr.create(plain)
    assert val['mode'] == 'copy'
    assert val['status'] == 'isolated'
    iso_root = Path(val['root'])
    assert iso_root != plain and iso_root.is_dir()

    # Mutate isolated copy; source remains untouched
    (iso_root / 'keep.txt').write_text('updated in isolation\n', encoding='utf-8')
    (iso_root / 'remove_me.txt').unlink()
    (iso_root / 'added.txt').write_text('brand new\n', encoding='utf-8')
    assert (plain / 'keep.txt').read_text(encoding='utf-8') == 'original\n'
    assert (plain / 'remove_me.txt').exists()
    assert not (plain / 'added.txt').exists()

    # Preview diff
    prev = mgr.preview(iso_root)
    assert 'updated in isolation' in prev['diff']
    assert 'added.txt' in prev['diff']
    assert 'remove_me.txt' in prev['diff']

    # Concurrent edit in source is rejected before mutating anything
    (plain / 'keep.txt').write_text('concurrent user edit\n', encoding='utf-8')
    with pytest.raises(ValueError, match='并发修改'):
        mgr.apply(iso_root, prev['sha256'])
    (plain / 'keep.txt').write_text('original\n', encoding='utf-8')

    # Apply reviewed changes cleanly
    applied = mgr.apply(iso_root, prev['sha256'])
    assert applied['status'] == 'applied'
    assert (plain / 'keep.txt').read_text(encoding='utf-8') == 'updated in isolation\n'
    assert not (plain / 'remove_me.txt').exists()
    assert (plain / 'added.txt').read_text(encoding='utf-8') == 'brand new\n'

    # Cleanup applied isolated copy
    cleaned = mgr.remove_applied(iso_root)
    assert cleaned['status'] == 'removed'
    assert not iso_root.exists()

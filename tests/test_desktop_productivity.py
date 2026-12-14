import io
import json
import pytest
from types import SimpleNamespace
from fastapi import HTTPException
from fastapi.testclient import TestClient

from ccode import office, web
from ccode.conversations import ConversationStore


def info(path):
    return SimpleNamespace(file_path=path, filename=path.name, size=path.stat().st_size)


def test_backup_restore_new_ids_and_private_protocol(tmp_path, monkeypatch):
    store = ConversationStore(tmp_path / 'backup.sqlite')
    monkeypatch.setattr(web, 'conversation_store', store)
    store.save('one', [{'role':'user','content':'对话甲'}, {'role':'assistant','content':'internal'},
                       {'role':'tool','content':'hidden'}, {'role':'assistant','content':'第一份回答'}])
    store.save('two', [{'role':'user','content':'对话乙'}])
    with TestClient(web.app) as client:
        response = client.get('/api/chats/backup')
        assert response.status_code == 200
        assert 'hidden' not in response.text and 'internal' not in response.text
        data = response.json()
        imported = client.post('/api/chats/restore', json=data)
        assert imported.status_code == 200
        mapping = imported.json()['mapping']
        assert set(mapping.values()).isdisjoint({'one','two'})
        assert len(set(mapping.values())) == 2
        assert store.portable_history()[mapping['one']] == data['chats']['one']
        assert store.history('one')['total'] == 2
        assert store.history(mapping['two'])['total'] == 1
        assert store.search(mapping['one'],'第一份')['matches']
        data['chats']['two'][0]['role'] = 'system'
        assert client.post('/api/chats/restore',json=data).status_code == 422
        assert len(store.portable_history()) == 4


def test_chart_copy_and_edit(tmp_path):
    excel = pytest.importorskip('openpyxl')
    path = tmp_path / 'numbers.xlsx'
    workbook = excel.Workbook()
    for row in [['月','数量'],['1月',10],['2月',20]]:
        workbook.active.append(row)
    workbook.save(path)
    original = path.read_bytes()
    for kind in ('line','bar'):
        params = web.ChartChange(sheet='Sheet', title='数量', region='A1:B3',kind=kind)
        copy = office.chart_copy(info(path),params)
        second = tmp_path / 'edited.xlsx'
        second.write_bytes(copy)
        result = office.chart_copy(info(second),web.ChartChange(sheet='Sheet',title='按月统计',index=0))
        sheet = excel.load_workbook(io.BytesIO(result)).active
        assert sheet['B3'].value == 20
        assert sheet._charts[0].title.tx.rich.p[0].r[0].t == '按月统计'
        assert len(sheet._charts) == 1
    with pytest.raises(HTTPException):
        office.chart_copy(info(path),web.ChartChange(sheet='Sheet',title='数量',region='A1:B1234'))
    assert original == path.read_bytes()


def test_document_context_balances_and_labels_sources(tmp_path):
    paths = [tmp_path / f'{i}.csv' for i in range(5)]
    for p in paths:
        p.write_text('标题\n'+'正文'*16000,encoding='utf8')
    docs = json.loads(office.document_context([info(p) for p in paths]))['documents']
    assert [d['filename'] for d in docs] == [p.name for p in paths]
    assert all(4700 <= len(d['document']) <= 4800 for d in docs)
    with pytest.raises(HTTPException):
        office.document_context([info(paths[0])] * 6)


def test_documents_archive_restore_deduplicates_and_verifies(tmp_path, monkeypatch):
    import zipfile
    monkeypatch.setattr(web,'UPLOAD_DIR',tmp_path)
    monkeypatch.setattr(web,'UPLOAD_INDEX_PATH',tmp_path / 'index.db')
    monkeypatch.setattr(web,'files',{})
    monkeypatch.setattr(web,'_FILE_STORE_READY',False)
    with TestClient(web.app) as client:
        content = '城市,数量\n上海,10'.encode()
        response = client.post('/api/upload',files={'file':('表格.csv',content)})
        assert response.status_code == 200
        fid = response.json()['file_id']
        backup = client.get('/api/desktop/documents.zip')
        assert backup.status_code == 200
        def restore(data):
            return client.post('/api/desktop/documents/restore',files={'file':('docs.zip',data)})
        assert restore(backup.content).json() == {'imported':0,'skipped':1}
        assert client.delete('/api/files/'+fid).status_code == 200
        bad = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(backup.content)) as src, zipfile.ZipFile(bad,'w') as dst:
            for name in src.namelist():
                dst.writestr(name,b'wrong' if name.endswith('.csv') else src.read(name))
        assert restore(bad.getvalue()).status_code == 400
        assert not web.files
        assert restore(backup.content).json() == {'imported':1,'skipped':0}
        new_id = next(iter(web.files))
        assert fid != new_id and client.get('/api/files/'+new_id+'/raw').content == content


def test_infer_uploaded_pdf_avoids_disk_search_and_respects_explicit_paths(tmp_path, monkeypatch):
    from datetime import datetime
    pdf_path = tmp_path / 'review.pdf'
    pdf_path.write_bytes(b'%PDF-1.4\n')
    rec = web.FileInfo(
        id='pdf001', filename='review.pdf', size=pdf_path.stat().st_size,
        uploaded_at=datetime.now().isoformat(), file_path=pdf_path, file_type='PDF document',
    )
    monkeypatch.setattr(web, 'files', {'pdf001': rec})
    assert web._infer_uploaded_office_file_id('帮我读取整个pdf告诉我里面讲了什么', 'c1') == 'pdf001'
    assert web._infer_uploaded_office_file_id('帮我找一下桌面上的 pdf 文件', 'c1') is None
    assert web._infer_uploaded_office_file_id('读取 C:\\Users\\me\\a.pdf', 'c1') is None


def test_document_context_supports_expanded_budget_for_full_pdf(tmp_path):
    p = tmp_path / 'big.csv'
    p.write_text('标题\n' + '内容' * 25000, encoding='utf8')
    doc = json.loads(office.document_context([info(p)], max_chars=96000))
    assert len(doc['document']) > 40000


def test_export_save_writes_deduplicated_file_and_returns_exact_path(tmp_path, monkeypatch):
    monkeypatch.setattr(web, '_default_export_dir', lambda: tmp_path)
    with TestClient(web.app) as client:
        r1 = client.post('/api/export/save', json={'filename': 'notes.md', 'content': '# Hello'})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1['filename'] == 'notes.md'
        assert d1['dir'] == str(tmp_path)
        assert (tmp_path / 'notes.md').read_text(encoding='utf-8') == '# Hello'

        r2 = client.post('/api/export/save', json={'filename': 'notes.md', 'content': '# Second'})
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2['filename'] == 'notes (1).md'
        assert (tmp_path / 'notes (1).md').read_text(encoding='utf-8') == '# Second'

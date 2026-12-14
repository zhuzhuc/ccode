from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from ccode.office import preview, extract


def attachment(path):
    return SimpleNamespace(filename=path.name, file_path=path, size=path.stat().st_size)


def test_wide_sheet_does_not_block_other_sheets(tmp_path):
    workbook = pytest.importorskip('openpyxl').Workbook()
    workbook.active.title = '正常'
    workbook.active.append(['第一行'])
    workbook.create_sheet('超宽').cell(1, 513, '末列')
    path = tmp_path / '表格.xlsx'
    workbook.save(path)
    info = attachment(path)
    assert preview(info)['sheets'] == ['正常', '超宽']
    assert '第一行' in extract(info, 0, '正常')
    with pytest.raises(HTTPException) as error:
        preview(info, 0, '超宽')
    assert error.value.status_code == 413


def test_word_paging_preserves_table_order(tmp_path):
    doc = pytest.importorskip('docx').Document()
    for i in range(99):
        doc.add_paragraph(str(i))
    table = doc.add_table(rows=2, cols=1)
    table.cell(0, 0).text = '第一页末尾'
    table.cell(1, 0).text = '第二页开头'
    doc.add_paragraph('结束')
    path = tmp_path / '分页.docx'
    doc.save(path)
    info = attachment(path)
    assert preview(info)['rows'][-1] == ['第一页末尾']
    assert preview(info, 1)['rows'] == [['第二页开头'], ['结束']]
    assert '第一页末尾' not in extract(info, 1)


def test_chat_export_round_trip():
    from io import BytesIO
    from ccode.office import export_chat
    docx = pytest.importorskip('docx')
    pdf = pytest.importorskip('pymupdf')
    source = '# 对话记录\n## 用户\n中文内容 <b>literal</b>\n' + 'one line\n' * 100 + '最后一行'
    doc = docx.Document(BytesIO(export_chat(source, 'docx')))
    assert doc.paragraphs[2].text == '中文内容 <b>literal</b>'
    with pdf.open(stream=export_chat(source, 'pdf'), filetype='pdf') as pages:
        assert len(pages) > 1
        assert '中文内容' in pages[0].get_text()
        assert '最后一行' in pages[-1].get_text()


def test_real_local_ocr_for_image_and_pdf(tmp_path):
    import shutil
    import subprocess
    from ccode.office import ocr_page
    engine = shutil.which('tesseract')
    if not engine or 'eng' not in subprocess.check_output([engine, '--list-langs'], text=True).splitlines():
        pytest.skip('Local Tesseract English OCR not installed')
    pdf = pytest.importorskip('pymupdf')
    with pdf.open() as doc:
        page = doc.new_page(width=550, height=190)
        page.insert_text((35, 83), 'Document Reader', fontsize=40)
        page.insert_text((35, 133), 'Office Preview', fontsize=36)
        page.get_pixmap().save(tmp_path / 'preview.png')
        doc.save(tmp_path / 'preview.pdf')
    for ext in ('png', 'pdf'):
        result = ocr_page(attachment(tmp_path / ('preview.' + ext)), 0)
        assert 'Document' in result['text']
        assert 'eng' in result['languages']


def test_export_endpoint_isolated_by_conversation(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from ccode import web
    from ccode.conversations import ConversationStore
    from io import BytesIO
    docx = pytest.importorskip('docx')
    store = ConversationStore(tmp_path / 'export.sqlite')
    monkeypatch.setattr(web, 'conversation_store', store)
    store.save('one', [{'role':'user','content':'当前对话'}])
    store.save('other', [{'role':'user','content':'其他对话'}])
    with TestClient(web.app) as client:
        response = client.get('/api/chat/one/export/docx')
        assert response.status_code == 200
        text = '\n'.join(p.text for p in docx.Document(BytesIO(response.content)).paragraphs)
        assert '当前对话' in text and '其他对话' not in text
        assert client.get('/api/chat/missing/export/pdf').status_code == 404
        assert client.get('/api/chat/one/export/unknown').status_code == 400


def test_docx_replace_preserves_bold_table_and_original(tmp_path):
    from io import BytesIO
    from ccode.office import replace_document_text
    word = pytest.importorskip('docx')
    doc = word.Document()
    doc.add_paragraph().add_run('原文').bold = True
    doc.add_table(rows=1, cols=1).cell(0, 0).text = '原文'
    path = tmp_path / 'word.docx'
    doc.save(path)
    original = path.read_bytes()
    copy, matches = replace_document_text(attachment(path), '原文', '修改 & <保留>')
    assert path.read_bytes() == original
    edited = word.Document(BytesIO(copy))
    assert matches == 2
    assert edited.paragraphs[0].runs[0].bold
    assert edited.tables[0].cell(0, 0).text == '修改 & <保留>'


def test_pptx_replace_preserves_layout(tmp_path):
    from io import BytesIO
    from ccode.office import replace_document_text
    slides = pytest.importorskip('pptx')
    deck = slides.Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = '原文'
    path = tmp_path / 'slides.pptx'
    deck.save(path)
    original = path.read_bytes()
    copy, matches = replace_document_text(attachment(path), '原文', '新标题')
    assert path.read_bytes() == original
    edited = slides.Presentation(BytesIO(copy))
    assert matches == 1
    assert edited.slides[0].shapes.title.text == '新标题'
    assert edited.slides[0].slide_layout.name == deck.slides[0].slide_layout.name


def test_pdf_extract_only_selected_page(tmp_path):
    from ccode.office import edit_pdf
    pdf = pytest.importorskip('pymupdf')
    path = tmp_path / 'pages.pdf'
    with pdf.open() as doc:
        for title in ('First','Second'):
            doc.new_page().insert_text((60,60),title)
        doc.save(path)
    original = path.read_bytes()
    copy = edit_pdf(attachment(path), 1, 'extract', '')
    with pdf.open(stream=copy, filetype='pdf') as doc:
        assert len(doc) == 1 and 'Second' in doc[0].get_text()
    assert path.read_bytes() == original

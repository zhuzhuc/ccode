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

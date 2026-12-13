"""Local document reader. No Office macros or external links are executed."""
import base64
import csv
import io
import zipfile
from itertools import islice
from pathlib import Path

from fastapi import HTTPException

FORMATS = {'.docx', '.pdf', '.xlsx', '.xls', '.pptx', '.csv', '.tsv'}


def kind(info):
    return Path(info.filename).suffix.lower()


def validate(info):
    ext = kind(info)
    if ext not in FORMATS:
        raise HTTPException(415, '请使用 DOCX、PDF、XLSX、XLS、CSV、TSV 或 PPTX。')
    if info.size > 64 * 1024**2:
        raise HTTPException(413, '请先将文件拆分到 64 MB 以内。')
    if ext in {'.docx', '.xlsx', '.pptx'}:
        with zipfile.ZipFile(info.file_path) as archive:
            if sum(i.file_size for i in archive.infolist()) > 128 * 1024**2:
                raise HTTPException(413, '文档解压后过大，请拆分后重试。')
    return ext


def pdf(info):
    import pymupdf
    doc = pymupdf.open(info.file_path)
    if not doc.is_pdf or doc.needs_pass or not len(doc):
        doc.close()
        raise HTTPException(422, '无法打开 PDF，请检查文件或先解除密码保护。')
    return doc


def word_rows(path):
    from docx import Document
    from docx.table import Table
    for block in Document(path).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                yield [cell.text for cell in row.cells]
        elif block.text.strip():
            yield [block.text]


def slide_rows(slide):
    for shape in slide.shapes:
        if shape.has_table:
            for row in shape.table.rows:
                yield [cell.text for cell in row.cells]
        elif shape.has_text_frame and shape.text.strip():
            yield [shape.text]


def sheet_rows(ws):
    # Listing sheet names must not validate or read unrelated cells.
    if (ws.max_column or 0) > 512:
        raise HTTPException(413, '工作表超过 512 列，请拆分后读取。')
    yield from ws.values


def sections(info, sheet=None):
    ext = kind(info)
    path = info.file_path
    if ext == '.pdf':
        with pdf(info) as doc:
            for page in doc:
                yield f'第 {page.number+1} 页', [[page.get_text(sort=True)]]
    elif ext == '.docx':
        yield '正文', word_rows(path)
    elif ext == '.pptx':
        from pptx import Presentation
        for index, slide in enumerate(Presentation(path).slides):
            yield f'幻灯片 {index+1}', slide_rows(slide)
    elif ext == '.xlsx':
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, keep_links=False)
        try:
            for ws in book.worksheets:
                if ws.sheet_state == 'visible' and (sheet is None or ws.title == sheet):
                    yield ws.title, sheet_rows(ws)
        finally:
            book.close()
    elif ext == '.xls':
        import xlrd
        with xlrd.open_workbook(str(path), on_demand=True) as book:
            for ws in book.sheets():
                if not ws.visibility and (sheet is None or ws.name == sheet):
                    yield ws.name, (ws.row_values(i) for i in range(ws.nrows))
    else:
        raw = Path(path).read_bytes()
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('gb18030')
        yield '数据', csv.reader(io.StringIO(text), delimiter='\t' if ext == '.tsv' else ',')


def cells(row):
    return ['' if cell is None else str(cell) for cell in row]


def preview(info, page=0, sheet=None):
    ext = validate(info)
    if ext == '.pdf':
        with pdf(info) as doc:
            if page >= len(doc):
                raise HTTPException(400, '页码超出范围。')
            p = doc[page]
            scale = min(2, 1600 / max(p.rect.width, p.rect.height))
            image = p.get_pixmap(dpi=max(1, int(72*scale))).tobytes('png')
            return dict(image=base64.b64encode(image).decode(), total=len(doc), more=page+1<len(doc),
                        notes=[a.info["content"] for a in p.annots() if a.info.get("content")],
                        text=p.get_text(sort=True), title=f'第 {page+1} 页')
    names, result = [], None
    for title, rows in sections(info):
        names.append(title)
        if ext == '.pptx':
            if page == len(names)-1:
                result = dict(title=title, rows=list(rows))
        elif (sheet is None and not result) or title == sheet:
            if page > 2000:
                raise HTTPException(400, '超过预览行数上限。')
            chunk = [cells(row) for row in islice(rows, page*100, page*100+101)]
            result = dict(title=title, rows=chunk[:100], more=len(chunk)>100, offset=page*100)
    if result is None:
        raise HTTPException(422, '没有可显示的页面或工作表。')
    if ext == '.pptx':
        result.update(total=len(names), more=page+1<len(names))
    elif ext in ('.xls', '.xlsx'):
        result.update(sheets=names)
    return result


def selected_sections(info, ext, page, sheet):
    if sheet is not None and ext not in {'.xls', '.xlsx'}:
        raise HTTPException(400, '该附件没有工作表。')
    if page is None and sheet is None:
        yield from sections(info)
        return
    if page is None:
        found = False
        for title, rows in sections(info, sheet):
            found = True
            yield title, rows
        if not found:
            raise HTTPException(400, '找不到指定工作表，请重新选择。')
        return
    if ext == '.pdf':
        with pdf(info) as doc:
            if not 0 <= page < len(doc):
                raise HTTPException(400, '页码超出范围。')
            yield f'第 {page+1} 页', [[doc[page].get_text(sort=True)]]
        return
    if ext in {'.xls', '.xlsx'} and not sheet:
        raise HTTPException(400, '请选择工作表。')
    data = preview(info, page, sheet)
    if not data['rows']:
        raise HTTPException(400, '本页没有内容。')
    title = data['title']
    if ext != '.pptx':
        start = data['offset'] + 1
        title += f" · 第 {start}–{start+len(data['rows'])-1} 行"
    yield title, data['rows']


def extract(info, page=None, sheet=None):
    ext = validate(info)
    parts = []
    remaining = 24000
    readable = False
    for title, rows in selected_sections(info, ext, page, sheet):
        parts.append('[' + title + ']')
        remaining -= len(title) + 3
        for row in rows:
            line = '\t'.join(cells(row)).rstrip()
            readable |= bool(line.strip())
            parts.append(line[:max(0, remaining)])
            remaining -= len(line)+1
            if remaining <= 0:
                break
        if remaining <= 0:
            parts.append('（仅提取前 24000 字符，后文未发送）')
            break
    if not readable:
        raise HTTPException(422, '未提取到可读文字。扫描件可预览，需先做 OCR 才能进行文字问答。')
    return '\n'.join(parts)


def edit_pdf(info, page, action, text):
    if validate(info) != '.pdf':
        raise HTTPException(415, '请选择 PDF。')
    with pdf(info) as doc:
        if page >= len(doc):
            raise HTTPException(400, '页码超出范围。')
        p = doc[page]
        if action == 'rotate':
            p.set_rotation((p.rotation + 90) % 360)
        elif action == 'delete' and len(doc)>1:
            doc.delete_page(page)
        elif action == 'highlight' and text.strip():
            hits = p.search_for(text.strip(), quads=True)
            if not hits:
                raise HTTPException(400, '本页未找到该文字。')
            p.add_highlight_annot(hits)
        elif action == 'note' and text.strip():
            p.add_text_annot((24, 24), text.strip())
        else:
            raise HTTPException(400, '请输入文字，或确认文件至少保留一页。')
        return doc.tobytes(deflate=True)

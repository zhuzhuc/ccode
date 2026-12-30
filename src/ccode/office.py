"""Local document reader. No Office macros or external links are executed."""
from __future__ import annotations

import base64
import csv
import io
import re
import zipfile
from itertools import islice
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import HTTPException

FORMATS = {'.docx', '.pdf', '.xlsx', '.xls', '.pptx', '.csv', '.tsv', '.md', '.txt'}


def kind(info):
    return Path(info.filename).suffix.lower()


def validate(info):
    ext = kind(info)
    if ext not in FORMATS:
        raise HTTPException(415, '请使用 DOCX、PDF、XLSX、XLS、CSV、TSV、MD、TXT 或 PPTX。')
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
    elif ext in {'.md', '.txt'}:
        raw = Path(path).read_bytes()
        text = None
        for enc in ('utf-8-sig', 'utf-8', 'gb18030', 'utf-16', 'latin-1'):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = raw.decode('utf-8', errors='replace')
        yield '正文', ([line] for line in text.splitlines())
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


def extract(info, page=None, sheet=None, max_chars=24000):
    ext = validate(info)
    parts = []
    remaining = max(1000, int(max_chars or 24000))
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
            parts.append(f'（仅提取前 {int(max_chars or 24000)} 字符，后文未发送）')
            break
    if not readable:
        raise HTTPException(422, '未提取到可读文字。扫描件可预览，需先做 OCR 才能进行文字问答。')
    return '\n'.join(parts)


def _verify_office_bytes(data: bytes, ext: str) -> bytes:
    """Reopen-verify serialized Office/PDF bytes before returning them."""
    e = ext.lower()
    if e == '.pdf':
        import pymupdf
        with pymupdf.open(stream=data, filetype='pdf') as check:
            if not check.is_pdf or len(check) < 1:
                raise HTTPException(500, '生成的 PDF 校验失败。')
    elif e == '.xlsx':
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=False)
        try:
            if not wb.sheetnames:
                raise HTTPException(500, '生成的 Excel 工作簿为空。')
        finally:
            wb.close()
    elif e == '.docx':
        from docx import Document
        Document(io.BytesIO(data))
    elif e == '.pptx':
        from pptx import Presentation
        Presentation(io.BytesIO(data))
    return data


def split_pdf_copies(info, *, ranges=None, chunk_size=None):
    """Split a PDF into multiple verified PDF byte blobs by page ranges or chunk size."""
    if validate(info) != '.pdf':
        raise HTTPException(415, '请选择 PDF。')
    import pymupdf
    from ccode.office_suite import _parse_page_spec
    with pdf(info) as doc:
        total = len(doc)
        groups = []
        if ranges:
            for r_spec in ranges:
                idxs = _parse_page_spec(str(r_spec), total)
                if not idxs:
                    raise HTTPException(400, f'无效页码范围：{r_spec}')
                groups.append((str(r_spec).strip(), idxs))
        elif chunk_size is not None and int(chunk_size) > 0:
            cs = max(1, int(chunk_size))
            for start_i in range(0, total, cs):
                end_i = min(total, start_i + cs)
                idxs = list(range(start_i, end_i))
                label = f'{start_i + 1}' if len(idxs) == 1 else f'{start_i + 1}-{end_i}'
                groups.append((label, idxs))
        else:
            raise HTTPException(400, '拆分 PDF 需要提供 ranges 或 chunk_size。')
        results = []
        for label, idxs in groups:
            with pymupdf.open() as part:
                for p_idx in idxs:
                    part.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                blob = _verify_office_bytes(part.tobytes(garbage=4, deflate=True), '.pdf')
                results.append((label, blob))
        return results


def edit_pdf(info, page, action, text, *, pages=None, merge_infos=None, color='#64748B', font_size=36.0):
    if validate(info) != '.pdf':
        raise HTTPException(415, '请选择 PDF。')
    import pymupdf
    from ccode.office_suite import _find_cjk_font_file, _hex_to_rgb01, _parse_page_spec

    if action == 'merge':
        extras = list(merge_infos or [])
        if not extras:
            raise HTTPException(400, '合并 PDF 需要至少一个额外的 PDF 文件。')
        with pymupdf.open() as merged:
            with pdf(info) as first:
                merged.insert_pdf(first)
            for other in extras:
                if validate(other) != '.pdf':
                    raise HTTPException(415, f'{other.filename} 不是 PDF。')
                with pdf(other) as part:
                    merged.insert_pdf(part)
            return _verify_office_bytes(merged.tobytes(garbage=4, deflate=True), '.pdf')

    with pdf(info) as doc:
        if action == 'split':
            idxs = _parse_page_spec(pages if pages is not None else str(page + 1), len(doc))
            if not idxs:
                raise HTTPException(400, '拆分页码范围无效。')
            with pymupdf.open() as part:
                for p_idx in idxs:
                    part.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                return _verify_office_bytes(part.tobytes(garbage=4, deflate=True), '.pdf')
        if action == 'watermark':
            wm_text = (text or 'CONFIDENTIAL').strip()
            idxs = _parse_page_spec(pages or 'all', len(doc))
            rgb = _hex_to_rgb01(color, default=(0.55, 0.58, 0.65))
            wm_size = max(12.0, float(font_size or 36.0))
            font_file = _find_cjk_font_file()
            font_kw = {'fontname': 'cjk_wm', 'fontfile': str(font_file)} if font_file else {'fontname': 'china-s'}
            for p_idx in idxs:
                pg = doc[p_idx]
                cx, cy = pg.rect.width / 2.0, pg.rect.height / 2.0
                pg.insert_text(
                    pymupdf.Point(cx - wm_size * max(2, len(wm_text)) * 0.25, cy),
                    wm_text,
                    fontsize=wm_size,
                    color=rgb,
                    fill_opacity=0.22,
                    morph=(pymupdf.Point(cx, cy), pymupdf.Matrix(35)),
                    **font_kw,
                )
            return _verify_office_bytes(doc.tobytes(garbage=4, deflate=True), '.pdf')
        if action == 'compress':
            return _verify_office_bytes(doc.tobytes(garbage=4, deflate=True, clean=True), '.pdf')
        if not 0 <= page < len(doc):
            raise HTTPException(400, '页码超出范围。')
        p = doc[page]
        if action == 'extract':
            with pymupdf.open() as single:
                single.insert_pdf(doc, from_page=page, to_page=page)
                return _verify_office_bytes(single.tobytes(deflate=True), '.pdf')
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
        return _verify_office_bytes(doc.tobytes(deflate=True), '.pdf')


def export_chat(markdown: str, extension: str) -> bytes:
    """Export plain conversation content without resolving Markdown links or embeds."""
    import re

    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', markdown)
    output = io.BytesIO()
    if extension == 'docx':
        from docx import Document
        document = Document()
        for line in text.splitlines():
            if line.startswith('# '):
                document.add_heading(line[2:], 0)
            elif line.startswith('## '):
                document.add_heading(line[3:], 1)
            else:
                document.add_paragraph(line)
        document.save(output)
    elif extension == 'pdf':
        import pymupdf
        from html import escape
        # Only literal text enters the layout engine, including pasted HTML.
        blocks = []
        for line in text.splitlines():
            tag, value = ('h1', line[2:]) if line.startswith('# ') else (
                ('h2', line[3:]) if line.startswith('## ') else ('div', line))
            # Add wrap opportunities for long unbroken URLs and code.
            value = re.sub(r'([!-~]{40})(?=[!-~])', r'\1' + '\u200b', value)
            blocks.append(f'<{tag}>{escape(value) or "&#160;"}</{tag}>')
        story = pymupdf.Story(html='<body lang="zh-CN">' + ''.join(blocks) + '</body>',
                               user_css='body { font-size: 11pt; line-height: 1.5; } h2 { color: #385174; }')
        paper = pymupdf.paper_rect('a4')
        with pymupdf.DocumentWriter(output) as writer:
            story.write(writer, lambda *_: (paper, paper + (45, 48, -45, -48), None))
    else:
        raise HTTPException(400, '不支持的导出格式。')
    return _verify_office_bytes(output.getvalue(), '.' + extension)


def ocr_page(info, page: int):
    """Run an explicitly requested, single-page local OCR pass."""
    import shutil
    import subprocess
    import sys

    if page < 0 or info.size > 64 * 1024**2:
        raise HTTPException(400, '页码或文件大小超出范围。')
    ext = kind(info)
    if ext not in {'.pdf', '.jpg', '.jpeg', '.png', '.bmp', '.webp'}:
        raise HTTPException(415, '请选择 PDF、PNG、JPEG、BMP 或 WebP。')
    exe = shutil.which('tesseract')
    if not exe and sys.platform == 'darwin':
        exe = next((path for path in ('/opt/homebrew/bin/tesseract', '/usr/local/bin/tesseract')
                    if Path(path).is_file()), None)
    if not exe:
        raise HTTPException(503, '本机未找到 Tesseract，请安装并添加到 PATH 后重新启动。')

    def run(args, data=None):
        try:
            result = subprocess.run([exe, *args], input=data, capture_output=True,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=30)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(504, '识别超时，请裁剪图片后重试。') from exc
        if result.returncode:
            raise HTTPException(422, '本机 OCR 失败，请检查图片和语言包。')
        return result.stdout.decode('utf-8', errors='replace')

    available = set(run(['--list-langs']).splitlines())
    languages = [name for name in ('chi_sim', 'chi_tra', 'eng') if name in available]
    if not languages:
        raise HTTPException(503, '请安装 Tesseract 中文或英文语言包。')
    if ext == '.pdf':
        import pymupdf
        with pdf(info) as doc:
            if page >= len(doc):
                raise HTTPException(400, '页码超出范围。')
            source = doc[page]
            scale = min(3, 2800 / max(source.rect.width, source.rect.height))
            data = source.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY).tobytes('png')
    else:
        from PIL import Image, ImageOps
        with Image.open(info.file_path) as img:
            if page or img.width * img.height > 24000000:
                raise HTTPException(400, '请使用单张不超过 2400 万像素的图片。')
            img.thumbnail((2800, 2800))
            buf = io.BytesIO()
            ImageOps.exif_transpose(img).convert('L').save(buf, 'PNG')
            data = buf.getvalue()
    text = run(['stdin', 'stdout', '-l', '+'.join(languages)], data).strip()
    if not text:
        raise HTTPException(422, '未识别到文字，请检查图像清晰度和语言包。')
    return {'text': text, 'languages': languages}


def search_pdf_text(
    path_or_info: str | Path | Any,
    query: str,
    case_sensitive: bool = False,
    max_hits: int = 200,
) -> dict[str, Any]:
    """Search text across all pages of a PDF using PyMuPDF, returning page-by-page hits and bounding rects."""
    if not isinstance(query, str) or not query.strip():
        raise HTTPException(400, '请输入要搜索的关键词。')
    needle = query.strip()
    if hasattr(path_or_info, 'file_path'):
        info = path_or_info
    else:
        p = Path(path_or_info)
        if not p.is_file():
            raise HTTPException(404, '找不到 PDF 文件。')
        info = SimpleNamespace(filename=p.name, file_path=p, size=p.stat().st_size)
    if validate(info) != '.pdf':
        raise HTTPException(415, '仅支持 PDF 全文搜索。')

    bound = max(1, min(500, int(max_hits or 200)))
    flags = 0 if case_sensitive else re.IGNORECASE
    pat = re.compile(re.escape(needle), flags)

    matches: list[dict[str, Any]] = []
    total_hits = 0
    truncated = False

    with pdf(info) as doc:
        total_pages = len(doc)
        for p in doc:
            page_text = p.get_text(sort=True) or ''
            text_matches = list(pat.finditer(page_text))
            raw_rects = p.search_for(needle) if text_matches or not case_sensitive else []
            rects: list[list[float]] = []
            for r in raw_rects:
                if case_sensitive:
                    try:
                        clip_txt = p.get_textbox(r) or ''
                        if needle not in clip_txt:
                            continue
                    except Exception:
                        pass
                rects.append([round(float(r.x0), 2), round(float(r.y0), 2), round(float(r.x1), 2), round(float(r.y1), 2)])

            page_count = len(text_matches) if text_matches else len(rects)
            if page_count <= 0:
                continue

            total_hits += page_count
            if len(matches) >= bound:
                truncated = True
                continue

            if text_matches:
                first_m = text_matches[0]
                s_idx = max(0, first_m.start() - 48)
                e_idx = min(len(page_text), first_m.end() + 72)
                snippet = re.sub(r'\s+', ' ', page_text[s_idx:e_idx]).strip()
            else:
                snippet = needle

            matches.append({
                'page': p.number,
                'page_number': p.number + 1,
                'snippet': snippet,
                'rects': rects[:60],
                'count': page_count,
            })

    return {
        'query': needle,
        'case_sensitive': bool(case_sensitive),
        'total_pages': total_pages,
        'total_hits': total_hits,
        'truncated': truncated or total_hits > sum(m['count'] for m in matches),
        'matches': matches,
    }


def _col_spec_to_index(col_spec: str, header: list[str]) -> int | None:
    spec = str(col_spec or '').strip()
    if not spec:
        return None
    if spec.isdigit():
        idx = int(spec)
        return idx if idx >= 0 else None
    # Match header label case-insensitively first
    low = spec.lower()
    for i, name in enumerate(header):
        if str(name or '').strip().lower() == low:
            return i
    # Excel column letters (A -> 0, B -> 1, ..., AA -> 26)
    if re.fullmatch(r'[A-Za-z]{1,3}', spec):
        idx = 0
        for ch in spec.upper():
            idx = idx * 26 + (ord(ch) - ord('A') + 1)
        return idx - 1
    return None


def _try_number(value: str) -> float | None:
    s = str(value or '').strip()
    if not s:
        return None
    cleaned = s.replace(',', '').rstrip('%').lstrip('$€£¥')
    try:
        return float(cleaned)
    except ValueError:
        return None


def filter_excel_sheet(
    info: Any,
    *,
    sheet: str | None = None,
    query: str = '',
    column: str = '',
    condition: str = 'contains',
    sort_col: str = '',
    sort_dir: str = 'asc',
    page: int = 0,
    page_size: int = 100,
) -> dict[str, Any]:
    """Backend cross-page filtering and sorting across ALL rows of a spreadsheet/CSV/TSV."""
    ext = validate(info)
    if ext not in {'.xlsx', '.xls', '.csv', '.tsv'}:
        raise HTTPException(415, '仅支持 XLSX、XLS、CSV 或 TSV 表格筛选。')

    cond = str(condition or 'contains').strip().lower()
    if cond not in {'contains', 'eq', 'neq', 'gt', 'gte', 'lt', 'lte'}:
        raise HTTPException(400, f'不支持的筛选条件：{condition}')
    sdir = 'desc' if str(sort_dir or 'asc').strip().lower() == 'desc' else 'asc'
    p_idx = max(0, int(page or 0))
    p_size = max(1, min(500, int(page_size or 100)))

    sheet_names: list[str] = []
    chosen_title: str | None = None
    all_rows: list[list[str]] = []

    for title, rows_iter in sections(info):
        sheet_names.append(title)
        if (sheet is None and chosen_title is None) or title == sheet:
            chosen_title = title
            for idx, row in enumerate(rows_iter):
                if idx >= 100000:
                    break
                all_rows.append(cells(row))

    if chosen_title is None:
        raise HTTPException(422, '找不到指定工作表。')

    header: list[str] = all_rows[0] if all_rows else []
    data_rows: list[tuple[int, list[str]]] = [
        (row_num, row) for row_num, row in enumerate(all_rows[1:], start=2)
    ]

    q_raw = str(query or '').strip()
    q_low = q_raw.lower()
    q_num = _try_number(q_raw) if q_raw else None
    col_idx = _col_spec_to_index(column, header) if column else None

    def _cell_matches(val: str) -> bool:
        s = str(val or '')
        if cond == 'contains':
            return q_low in s.lower()
        if cond == 'eq':
            v_num = _try_number(s)
            if q_num is not None and v_num is not None:
                return v_num == q_num
            return s.strip().lower() == q_low
        if cond == 'neq':
            v_num = _try_number(s)
            if q_num is not None and v_num is not None:
                return v_num != q_num
            return s.strip().lower() != q_low
        v_num = _try_number(s)
        if q_num is not None and v_num is not None:
            if cond == 'gt':
                return v_num > q_num
            if cond == 'gte':
                return v_num >= q_num
            if cond == 'lt':
                return v_num < q_num
            if cond == 'lte':
                return v_num <= q_num
        s_low = s.strip().lower()
        if cond == 'gt':
            return s_low > q_low
        if cond == 'gte':
            return s_low >= q_low
        if cond == 'lt':
            return s_low < q_low
        if cond == 'lte':
            return s_low <= q_low
        return False

    if q_raw:
        matched: list[tuple[int, list[str]]] = []
        for row_num, row in data_rows:
            if col_idx is not None:
                val = row[col_idx] if col_idx < len(row) else ''
                if _cell_matches(val):
                    matched.append((row_num, row))
            else:
                if any(_cell_matches(c) for c in row):
                    matched.append((row_num, row))
    else:
        matched = data_rows

    sort_idx = _col_spec_to_index(sort_col, header) if sort_col else None
    if sort_idx is not None:
        reverse = sdir == 'desc'

        def _sort_key(item: tuple[int, list[str]]) -> tuple[int, int, float, str]:
            row = item[1]
            val = row[sort_idx] if sort_idx < len(row) else ''
            stripped = str(val or '').strip()
            if not stripped:
                # Always keep empty cells at the end regardless of direction
                return (1 if not reverse else -1, 1, 0.0, '')
            num = _try_number(stripped)
            if num is not None:
                return (0, 0, num, '')
            return (0, 1, 0.0, stripped.lower())

        matched.sort(key=_sort_key, reverse=reverse)

    total_rows = len(data_rows)
    filtered_rows = len(matched)
    start = p_idx * p_size
    page_slice = matched[start : start + p_size]
    has_more = (start + p_size) < filtered_rows

    # Include header row on page 0 when no filter/sort or always return header separately AND rows
    return {
        'title': chosen_title,
        'sheets': sheet_names if ext in {'.xlsx', '.xls'} else None,
        'header': header,
        'rows': [r for _, r in page_slice],
        'row_numbers': [rn for rn, _ in page_slice],
        'offset': start,
        'page': p_idx,
        'page_size': p_size,
        'total_rows': total_rows,
        'filtered_rows': filtered_rows,
        'more': has_more,
        'query': q_raw,
        'column': column or '',
        'condition': cond,
        'sort_col': sort_col or '',
        'sort_dir': sdir,
    }


def _replace_across_paragraph_runs(
    root: Any,
    namespace: str,
    original: str,
    replacement: str,
    *,
    is_word: bool,
    matches_so_far: int,
) -> tuple[int, bool]:
    """Replace `original` with `replacement` across runs inside each paragraph, preserving first matched run's style."""
    p_tag = '{' + namespace + '}p'
    t_tag = '{' + namespace + '}t'
    space_attr = '{http://www.w3.org/XML/1998/namespace}space'

    matches = matches_so_far
    changed = False
    visited_t: set[int] = set()

    def _collect_direct_paragraph_t(para: Any) -> list[Any]:
        nodes: list[Any] = []
        for elem in para.iter(t_tag):
            # Ensure closest ancestor paragraph is `para` (avoid nested textbox paragraphs twice)
            anc = elem.getparent()
            closest_p = None
            while anc is not None:
                if anc.tag == p_tag:
                    closest_p = anc
                    break
                anc = anc.getparent()
            if closest_p is para:
                nodes.append(elem)
        return nodes

    for para in root.iter(p_tag):
        t_nodes = _collect_direct_paragraph_t(para)
        if not t_nodes:
            continue
        for tn in t_nodes:
            visited_t.add(id(tn))

        texts = [tn.text or '' for tn in t_nodes]
        full = ''.join(texts)
        if original not in full:
            continue

        # Locate all non-overlapping matches in `full`
        spans: list[tuple[int, int]] = []
        pos = 0
        orig_len = len(original)
        while True:
            found = full.find(original, pos)
            if found < 0:
                break
            spans.append((found, found + orig_len))
            pos = found + orig_len

        if not spans:
            continue

        matches += len(spans)
        if matches > 10000 or matches * len(replacement) > 2000000:
            raise HTTPException(413, '替换内容过多，请缩小匹配范围。')

        # Build original character offset table for each run
        offsets: list[tuple[int, int]] = []
        cursor = 0
        for txt in texts:
            offsets.append((cursor, cursor + len(txt)))
            cursor += len(txt)

        # Apply replacements from right to left so earlier offsets remain exact
        for m_start, m_end in reversed(spans):
            first_i = None
            last_i = None
            for idx, (r_start, r_end) in enumerate(offsets):
                if r_end <= m_start:
                    continue
                if r_start >= m_end:
                    break
                if first_i is None:
                    first_i = idx
                last_i = idx
            if first_i is None or last_i is None:
                continue
            r_first_start = offsets[first_i][0]
            r_last_start = offsets[last_i][0]
            prefix = texts[first_i][: max(0, m_start - r_first_start)]
            suffix = texts[last_i][max(0, m_end - r_last_start) :]
            if first_i == last_i:
                texts[first_i] = prefix + replacement + suffix
            else:
                texts[first_i] = prefix + replacement
                for mid in range(first_i + 1, last_i):
                    texts[mid] = ''
                texts[last_i] = suffix

        for tn, new_txt in zip(t_nodes, texts):
            if (tn.text or '') != new_txt:
                tn.text = new_txt
                if is_word and new_txt and new_txt != new_txt.strip():
                    tn.set(space_attr, 'preserve')
                changed = True

    # Fallback for any <t> nodes outside <p>
    for node in root.iter(t_tag):
        if id(node) in visited_t or not node.text or original not in node.text:
            continue
        matches += node.text.count(original)
        if matches > 10000 or matches * len(replacement) > 2000000:
            raise HTTPException(413, '替换内容过多，请缩小匹配范围。')
        node.text = node.text.replace(original, replacement)
        if is_word and node.text != node.text.strip():
            node.set(space_attr, 'preserve')
        changed = True

    return matches, changed


def replace_document_text(info, original: str, replacement: str):
    """Replace literal text within or across formatting runs while preserving first matched run's formatting."""
    from lxml import etree

    ext = validate(info)
    if ext not in {'.docx', '.pptx'} or not original.strip() or original == replacement:
        raise HTTPException(400, '请选择 Word 或 PPTX 并填写不同的查找与替换内容。')
    word = ext == '.docx'
    namespace = ('http://schemas.openxmlformats.org/wordprocessingml/2006/main' if word else
                 'http://schemas.openxmlformats.org/drawingml/2006/main')
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    output = io.BytesIO()
    matches = 0
    with zipfile.ZipFile(info.file_path) as source, zipfile.ZipFile(output, 'w') as target:
        for part in source.infolist():
            data = source.read(part)
            name = part.filename
            is_target = (
                bool(re.fullmatch(r'word/(?:document|header[0-9]+|footer[0-9]+)\.xml', name))
                if word
                else bool(re.fullmatch(r'ppt/slides/slide[0-9]+\.xml', name))
            )
            if is_target:
                root = etree.fromstring(data, parser)
                matches, changed = _replace_across_paragraph_runs(
                    root, namespace, original, replacement, is_word=word, matches_so_far=matches
                )
                if changed:
                    data = etree.tostring(root, encoding='UTF-8', xml_declaration=True)
            target.writestr(part, data)
    if not matches:
        raise HTTPException(400, '未找到完整的文字片段，跨段落文字请分段替换。')
    return _verify_office_bytes(output.getvalue(), ext), matches


def document_context(infos, page=None, sheet=None, max_chars=24000):
    """Share the context budget without allowing a long first file to hide the rest."""
    import json

    if not 1 <= len(infos) <= 5:
        raise HTTPException(400, '每次请选择 1 至 5 个文件。')
    documents = []
    total_budget = max(2000, int(max_chars or 24000))
    budget = total_budget // len(infos)
    for index, info in enumerate(infos):
        try:
            text = extract(info, page if not index else None, sheet if not index else None, max_chars=budget)
        except HTTPException as exc:
            raise HTTPException(exc.status_code, f'{info.filename} · {exc.detail}') from exc
        if len(text) > budget:
            text = text[:budget-6] + '（已截断）'
        documents.append({'filename': info.filename, 'document': text})
    return json.dumps(documents[0] if len(documents) == 1 else {'documents': documents}, ensure_ascii=False)


def chart_copy(info, change):
    from openpyxl import load_workbook
    from openpyxl.chart import AreaChart, BarChart, LineChart, PieChart, Reference, ScatterChart, Series
    from openpyxl.utils import get_column_letter, range_boundaries

    if validate(info) != '.xlsx':
        raise HTTPException(415, '请选择 XLSX 工作簿。')
    book = load_workbook(info.file_path)
    try:
        if change.sheet not in book.sheetnames or book[change.sheet].sheet_state != 'visible':
            raise HTTPException(400, '请重新选择工作表。')
        ws = book[change.sheet]
        if change.index is not None:
            if change.index >= len(ws._charts):
                raise HTTPException(400, '该图表不存在。')
            chart = ws._charts[change.index]
        else:
            left, top, right, bottom = range_boundaries(change.region.upper())
            if not (1 <= left < right <= min(512, ws.max_column) and right-left <= 12
                    and 1 <= top < bottom <= ws.max_row and bottom-top <= 10000):
                raise HTTPException(400, '范围应包含标题行、标签列及 1 至 12 个数值列，最多 10000 行数据。')
            for col in range(left+1, right+1):
                if not any(ws.cell(row, col).data_type in ('n','f') and ws.cell(row, col).value is not None
                           for row in range(top+1, bottom+1)):
                    raise HTTPException(400, f'{get_column_letter(col)} 列没有数值或公式。')
            kind_val = getattr(change, 'kind', 'bar')
            chart_cls = {
                'bar': BarChart,
                'line': LineChart,
                'pie': PieChart,
                'scatter': ScatterChart,
                'area': AreaChart,
            }.get(kind_val, BarChart)
            chart = chart_cls()
            if kind_val == 'scatter':
                xvals = Reference(ws, min_col=left, min_row=top+1, max_row=bottom)
                for col in range(left+1, right+1):
                    yvals = Reference(ws, min_col=col, min_row=top, max_row=bottom)
                    chart.series.append(Series(yvals, xvals, title_from_data=True))
            else:
                max_data_col = (left + 1) if kind_val == 'pie' else right
                chart.add_data(Reference(ws, min_col=left+1, max_col=max_data_col, min_row=top, max_row=bottom),
                               titles_from_data=True)
                chart.set_categories(Reference(ws, min_col=left, min_row=top+1, max_row=bottom))
            ws.add_chart(chart, f'{get_column_letter(right+2)}{top}')
        chart.title = change.title.strip()
        output = io.BytesIO()
        book.save(output)
        return _verify_office_bytes(output.getvalue(), '.xlsx')
    finally:
        book.close()


def pdf_tables(info):
    """Return derived office files without changing or executing source content."""
    from docx import Document
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell

    if validate(info) != ".pdf":
        raise HTTPException(415, "仅支持 PDF 表格。")
    book = Workbook()
    book.remove(book.active)
    summary = Document()
    summary.add_heading("表格摘要", 0)
    summary.add_paragraph("来源文件 " + Path(info.filename).name)
    count = cells_used = 0
    with pdf(info) as doc:
        if len(doc) > 100:
            raise HTTPException(413, "请将 PDF 拆分到 100 页以内。")
        for page in doc:
            for index, table in enumerate(page.find_tables().tables, 1):
                rows = table.extract()
                if not rows or not any(any(row) for row in rows):
                    continue
                count += 1
                cells_used += sum(map(len, rows))
                if cells_used > 100000 or count > 100:
                    raise HTTPException(413, "表格过多，请拆分 PDF。")
                name = f"第{page.number + 1}页-表{index}"
                sheet = book.create_sheet(name)
                for row in rows:
                    values = []
                    for value in row:
                        cell = WriteOnlyCell(sheet, value=str(value or ""))
                        cell.data_type = "s"
                        values.append(cell)
                    sheet.append(values)
                summary.add_heading(name, 1)
                summary.add_paragraph(f"共 {len(rows)} 行，{max(map(len, rows))} 列。首行内容为")
                summary.add_paragraph(" ｜ ".join(str(v or "") for v in rows[0])[:500])
                if len(rows) > 1:
                    summary.add_paragraph("示例行 " + " ｜ ".join(str(v or "") for v in rows[1])[:500])
    if not count:
        raise HTTPException(422, "未检测到结构化表格。扫描件请先使用 OCR。")
    out = []
    for doc, ext in ((book, '.xlsx'), (summary, '.docx')):
        stream = io.BytesIO()
        doc.save(stream)
        out.append(_verify_office_bytes(stream.getvalue(), ext))
    return out

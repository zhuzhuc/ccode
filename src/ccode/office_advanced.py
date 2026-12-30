"""Advanced v2.7 Office Automation Engine.

Provides:
  1. Universal copy-by-default path safety (`safe_copy_output_path`), SHA-256 tracking,
     unified diff builder, and universal reopen verification (`_verify_reopen`).
  2. Batch document summarization & multi-document comparison with explicit provenance
     citations (`batch_summarize_and_compare`) across arbitrary numbers of files.
  3. Excel formula/reference/cycle/row verification + built-in safe Python formula
     evaluator (`validate_and_evaluate_workbook`), structured Excel analytics
     (`analyze_excel`), non-destructive workbook editing (`edit_excel`), and expanded
     chart builders (`bar`, `line`, `pie`, `scatter`, `area`).
  4. Full 6-format completeness:
     - Run-preserving Word/PPTX text replacement (`_replace_text_in_paragraph_preserve_runs`)
     - Batch OCR for multi-page PDFs and multi-file images (`batch_ocr`) with TXT/DOCX/PDF export
     - Page-level PPTX editing (`edit_ppt`)
     - Encoding-aware CSV/Markdown/TXT export (`export_text_document`)
     - Pillow-based image editing & copy export (`edit_image`)
  5. Universal before/after `dry_run` diff preview (`preview_office_diff`).
"""
from __future__ import annotations

import copy
import csv
import datetime
import difflib
import hashlib
import inspect
import io
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable


# ─── Shared Safety, Hashing, Copy-by-Default & Universal Reopen Verification ──

def _sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _resolve_output_no_mkdir(path: str | Path | None, default_ext: str, fallback_stem: str = "document") -> Path:
    from ccode.project_files import project_root

    raw = str(path or "").strip()
    if not raw:
        root = project_root.get()
        if root and Path(root).is_dir():
            base = Path(root)
        elif (Path.home() / "Downloads").is_dir():
            base = Path.home() / "Downloads"
        else:
            base = Path.home()
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        target = base / f"{fallback_stem}_{stamp}{default_ext}"
    else:
        expanded = os.path.expandvars(raw)
        p = Path(expanded).expanduser()
        if not p.is_absolute():
            cwd = Path.cwd()
            if "appdata" in str(cwd).lower() or len(p.parts) == 1:
                root = project_root.get()
                if root and Path(root).is_dir():
                    base = Path(root)
                elif (Path.home() / "Downloads").is_dir():
                    base = Path.home() / "Downloads"
                else:
                    base = Path.home()
                p = base / p
            else:
                p = cwd / p
        target = p
    if default_ext and target.suffix.lower() != default_ext.lower():
        target = target.with_suffix(default_ext)
    return target.resolve()


def safe_copy_output_path(
    source_path: str | Path | None,
    output_path: str | Path | None,
    default_ext: str,
    *,
    overwrite: bool = False,
    suffix_tag: str = "_edited",
    create_parent: bool = True,
) -> Path:
    """Resolve an output path with strict copy-by-default protection.

    When ``overwrite=False`` (the default), this helper NEVER overwrites
    ``source_path`` or any pre-existing file at the target path: it produces a
    non-colliding sibling copy filename such as ``<stem>_edited<ext>``,
    ``<stem>_edited_2<ext>``, etc.
    """
    src = Path(source_path).expanduser().resolve() if source_path else None
    if output_path is not None and str(output_path).strip():
        dst = _resolve_output_no_mkdir(output_path, default_ext)
    elif src is not None:
        ext = default_ext or src.suffix
        dst = src.with_suffix(ext) if ext else src
    else:
        dst = _resolve_output_no_mkdir(None, default_ext)

    if not overwrite:
        must_copy = (src is not None and dst == src) or dst.exists()
        if must_copy:
            ext = dst.suffix or default_ext
            stem = dst.stem
            chosen: Path | None = None
            for n in range(1, 10001):
                tag = suffix_tag if n == 1 else f"{suffix_tag}_{n}"
                cand = dst.with_name(f"{stem}{tag}{ext}")
                if (src is None or cand != src) and not cand.exists():
                    chosen = cand
                    break
            if chosen is None:
                raise FileExistsError("请指定其他导出文件名，自动副本编号已达上限")
            dst = chosen

    if create_parent:
        dst.parent.mkdir(parents=True, exist_ok=True)
    return dst


def _verify_reopen(path: Path | str, *, encoding: str | None = None) -> dict[str, Any]:
    """Universal reopen verifier for every generated or edited Office/text/image artifact."""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"输出文件不存在：{p}")
    ext = p.suffix.lower()

    if ext == ".docx":
        from docx import Document
        doc = Document(str(p))
        return {
            "verified": True,
            "format": ext,
            "paragraphs": len(doc.paragraphs),
            "tables": len(doc.tables),
        }

    if ext == ".xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(str(p), data_only=False)
        try:
            row_counts = {name: int(wb[name].max_row or 0) for name in wb.sheetnames}
            sheets = list(wb.sheetnames)
        finally:
            wb.close()
        if not sheets:
            raise ValueError("Excel 工作簿不包含任何工作表")
        return {
            "verified": True,
            "format": ext,
            "sheets": sheets,
            "row_counts": row_counts,
        }

    if ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(str(p))
        return {
            "verified": True,
            "format": ext,
            "slides": len(prs.slides),
        }

    if ext == ".pdf":
        import pymupdf
        with pymupdf.open(str(p)) as doc:
            if not doc.is_pdf or len(doc) < 1:
                raise ValueError("生成的 PDF 无效或不包含页面")
            pages = len(doc)
        return {
            "verified": True,
            "format": ext,
            "pages": pages,
        }

    if ext in {".csv", ".tsv", ".md", ".txt"}:
        raw = p.read_bytes()
        used_encoding = encoding
        if used_encoding:
            text = raw.decode(used_encoding)
        else:
            text = ""
            for cand in ("utf-8-sig", "utf-8", "gb18030", "utf-16", "latin-1"):
                try:
                    text = raw.decode(cand)
                    used_encoding = cand
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise ValueError(f"无法解码文本文件：{p}")
        return {
            "verified": True,
            "format": ext,
            "encoding": used_encoding,
            "lines": len(text.splitlines()),
            "chars": len(text),
            "has_utf8_bom": raw.startswith(b"\xef\xbb\xbf"),
        }

    if ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}:
        from PIL import Image
        with Image.open(str(p)) as img:
            img.verify()
        with Image.open(str(p)) as img2:
            img2.load()
            return {
                "verified": True,
                "format": ext,
                "image_format": img2.format,
                "width": img2.width,
                "height": img2.height,
                "mode": img2.mode,
            }

    # Generic non-empty check for unknown formats
    if p.stat().st_size == 0:
        raise ValueError(f"输出文件为空：{p}")
    return {"verified": True, "format": ext, "size": p.stat().st_size}


def _publish_verified(
    target: Path,
    save_fn: Callable[[Path], None],
    *,
    encoding: str | None = None,
    extra_verify: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Write atomically via a sibling staging file and reopen-verify before publishing."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / ("staged" + target.suffix)
        save_fn(staged)
        if extra_verify is not None:
            extra_verify(staged)
        reopen = _verify_reopen(staged, encoding=encoding)
        os.replace(staged, target)
    return reopen


def _build_unified_diff(
    before_lines: list[str],
    after_lines: list[str],
    *,
    fromfile: str = "before",
    tofile: str = "after",
    max_lines: int = 200,
) -> str:
    diff_lines = list(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile=fromfile,
            tofile=tofile,
            lineterm="",
        )
    )
    if len(diff_lines) > max_lines:
        diff_lines = diff_lines[:max_lines] + [f"... ({len(diff_lines) - max_lines} more diff lines)"]
    return "\n".join(diff_lines)


# ─── Run-Preserving Text Replacement (Word & PowerPoint) ──────────────────────

def _replace_text_in_paragraph_preserve_runs(paragraph, old: str, new: str) -> int:
    """Replace all occurrences of ``old`` with ``new`` across paragraph runs while preserving run formatting.

    Handles both single-run matches and matches spanning multiple differently formatted runs
    (the replacement text inherits the formatting of the first run in the matched span, and
    surrounding runs keep their original formatting untouched).
    """
    if not old:
        return 0
    runs = list(paragraph.runs)
    if not runs:
        return 0

    count = 0
    search_pos = 0
    while True:
        runs = list(paragraph.runs)
        full_text = "".join(r.text or "" for r in runs)
        idx = full_text.find(old, search_pos)
        if idx < 0:
            break
        end_idx = idx + len(old)

        # Map character positions to (run_idx, offset_in_run)
        char_map: list[tuple[int, int]] = []
        for r_i, run in enumerate(runs):
            txt = run.text or ""
            for c_i in range(len(txt)):
                char_map.append((r_i, c_i))

        if end_idx > len(char_map):
            break

        r_start, off_start = char_map[idx]
        r_end, off_end = char_map[end_idx - 1]

        if r_start == r_end:
            rt = runs[r_start].text or ""
            runs[r_start].text = rt[:off_start] + new + rt[off_end + 1:]
        else:
            start_rt = runs[r_start].text or ""
            end_rt = runs[r_end].text or ""
            runs[r_start].text = start_rt[:off_start] + new
            for mid in range(r_start + 1, r_end):
                runs[mid].text = ""
            runs[r_end].text = end_rt[off_end + 1:]

        count += 1
        search_pos = idx + len(new)
        if len(new) == 0 and search_pos >= len("".join(r.text or "" for r in runs)):
            break
    return count


# ─── 1. Batch Document Summarization & Multi-Document Comparison ──────────────

_STOPWORDS = frozenset({
    "the", "and", "for", "that", "this", "with", "from", "are", "was", "were", "have", "has",
    "had", "not", "but", "all", "can", "will", "its", "into", "our", "your", "their", "about",
    "than", "then", "also", "more", "some", "such", "only", "very", "just", "over", "each",
    "的", "了", "在", "是", "和", "与", "及", "对", "将", "为", "以", "中", "等", "个", "或",
    "进行", "通过", "可以", "需要", "以及", "一个", "我们", "主要", "相关", "其中", "已经",
})

_BATCH_SUPPORTED_EXTS = frozenset({".docx", ".xlsx", ".xls", ".pptx", ".pdf", ".csv", ".tsv", ".md", ".txt"})


def _decode_text_bytes(raw: bytes, preferred_encoding: str | None = None) -> tuple[str, str]:
    candidates: list[str] = []
    if preferred_encoding:
        candidates.append(preferred_encoding)
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16", "latin-1"):
        if enc not in candidates:
            candidates.append(enc)
    for enc in candidates:
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def _extract_provenance_chunks(path: Path, max_chars: int = 8000) -> list[dict[str, Any]]:
    """Extract structured chunks with explicit file + location provenance from any supported format."""
    ext = path.suffix.lower()
    if ext not in _BATCH_SUPPORTED_EXTS:
        raise ValueError(f"批量对比不支持的文件格式：{ext}（{path.name}）")

    chunks: list[dict[str, Any]] = []
    total_chars = 0
    budget = max(500, int(max_chars or 8000))

    def _add(location: str, text: str, heading: str = "", kv_pairs: list[tuple[str, str]] | None = None) -> bool:
        nonlocal total_chars
        cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
        if not cleaned:
            return True
        if total_chars >= budget:
            return False
        remaining = budget - total_chars
        clipped = cleaned[:remaining]
        chunks.append({
            "file": path.name,
            "path": str(path),
            "location": location,
            "quote": clipped[:240],
            "text": clipped,
            "heading": heading.strip(),
            "kv_pairs": list(kv_pairs or []),
        })
        total_chars += len(clipped)
        return total_chars < budget

    if ext == ".docx":
        from docx import Document
        from docx.table import Table
        doc = Document(str(path))
        p_idx = 0
        t_idx = 0
        cur_heading = ""
        for item in doc.iter_inner_content():
            if isinstance(item, Table):
                t_idx += 1
                rows = [[c.text.strip() for c in r.cells] for r in item.rows]
                if not rows:
                    continue
                headers = rows[0]
                is_kv_table = len(headers) == 2
                for r_i, row in enumerate(rows, 1):
                    if not any(row):
                        continue
                    kv: list[tuple[str, str]] = []
                    if is_kv_table and r_i > 1 and row[0] and row[1]:
                        kv.append((row[0], row[1]))
                    elif r_i > 1 and len(headers) >= 2:
                        row_label = row[0]
                        for h_name, val in zip(headers[1:], row[1:]):
                            if h_name and val:
                                k = f"{row_label}·{h_name}" if row_label else h_name
                                kv.append((k, val))
                    line = " | ".join(f"{h}: {v}" for h, v in zip(headers, row) if v) if r_i > 1 else " | ".join(row)
                    if not _add(f"table {t_idx} row {r_i}", line, heading=cur_heading, kv_pairs=kv):
                        break
            else:
                p_idx += 1
                txt = item.text.strip()
                if not txt:
                    continue
                sname = str(getattr(item.style, "name", "") or "")
                is_head = sname.startswith("Heading") or sname.lower() == "title"
                if is_head:
                    cur_heading = txt
                if not _add(f"para {p_idx}", txt, heading=txt if is_head else cur_heading):
                    break

    elif ext == ".xlsx":
        from openpyxl import load_workbook
        audit = validate_and_evaluate_workbook(path)
        eval_by_sheet = audit.get("evaluated_by_sheet") or {}
        wb = load_workbook(str(path), data_only=False)
        try:
            for ws in wb.worksheets:
                if ws.sheet_state != "visible":
                    continue
                sheet_eval = eval_by_sheet.get(ws.title) or {}
                rows_raw: list[tuple[int, list[str]]] = []
                for r_i in range(1, (ws.max_row or 0) + 1):
                    vals: list[str] = []
                    for c_i in range(1, min(ws.max_column or 0, 64) + 1):
                        cell = ws.cell(r_i, c_i)
                        v = cell.value
                        if isinstance(v, str) and v.startswith("=") and cell.coordinate in sheet_eval:
                            ev = sheet_eval[cell.coordinate]
                            v = ev if ev is not None else v
                        vals.append("" if v is None else str(v).strip())
                    if any(vals):
                        rows_raw.append((r_i, vals))
                if not rows_raw:
                    continue
                # Pick header row: first row with >=2 non-empty cells (skip single-cell sheet title)
                header_pos = 0
                if len(rows_raw) > 1 and sum(1 for x in rows_raw[0][1] if x) == 1 and sum(1 for x in rows_raw[1][1] if x) >= 2:
                    header_pos = 1
                headers = rows_raw[header_pos][1]
                for r_idx, (r_num, row) in enumerate(rows_raw):
                    if r_idx == header_pos:
                        if not _add(f"{ws.title}!row {r_num}", " | ".join(x for x in row if x), heading=ws.title):
                            break
                        continue
                    kv: list[tuple[str, str]] = []
                    non_empty = [(h, v) for h, v in zip(headers, row) if v]
                    if len(non_empty) == 2 and r_idx > header_pos and sum(1 for x in headers if x) == 2:
                        kv.append((row[0], row[1]))
                    elif r_idx > header_pos and len(headers) >= 2 and row[0]:
                        for h, v in zip(headers[1:], row[1:]):
                            if h and v:
                                kv.append((f"{row[0]}·{h}", v))
                    line = " | ".join(f"{h}: {v}" if h else v for h, v in zip(headers, row) if v) if r_idx > header_pos else " | ".join(x for x in row if x)
                    if not _add(f"{ws.title}!row {r_num}", line, heading=ws.title, kv_pairs=kv):
                        break
                if total_chars >= budget:
                    break
        finally:
            wb.close()

    elif ext == ".xls":
        import xlrd
        with xlrd.open_workbook(str(path), on_demand=True) as book:
            for ws in book.sheets():
                if ws.visibility:
                    continue
                headers = [str(v).strip() for v in ws.row_values(0)] if ws.nrows > 0 else []
                for r_i in range(ws.nrows):
                    row = [str(v).strip() for v in ws.row_values(r_i)]
                    if not any(row):
                        continue
                    kv: list[tuple[str, str]] = []
                    if r_i > 0 and len(row) >= 2 and row[0]:
                        if len(headers) == 2:
                            kv.append((row[0], row[1]))
                        else:
                            for h, v in zip(headers[1:], row[1:]):
                                if h and v:
                                    kv.append((f"{row[0]}·{h}", v))
                    line = " | ".join(f"{h}: {v}" if h else v for h, v in zip(headers, row) if v) if r_i > 0 else " | ".join(x for x in row if x)
                    if not _add(f"{ws.name}!row {r_i + 1}", line, heading=ws.name, kv_pairs=kv):
                        break
                if total_chars >= budget:
                    break

    elif ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(str(path))
        for s_i, slide in enumerate(prs.slides, 1):
            slide_title = ""
            for shape in slide.shapes:
                if shape.has_table:
                    t_rows = [[c.text.strip() for c in r.cells] for r in shape.table.rows]
                    if t_rows:
                        hdr = t_rows[0]
                        for r_idx, r_vals in enumerate(t_rows):
                            kv: list[tuple[str, str]] = []
                            if r_idx > 0 and len(r_vals) >= 2 and r_vals[0]:
                                if len(hdr) == 2:
                                    kv.append((r_vals[0], r_vals[1]))
                                else:
                                    for h, v in zip(hdr[1:], r_vals[1:]):
                                        if h and v:
                                            kv.append((f"{r_vals[0]}·{h}", v))
                            line = " | ".join(v for v in r_vals if v)
                            if not _add(f"slide {s_i}", line, heading=slide_title, kv_pairs=kv):
                                break
                elif shape.has_text_frame and shape.text.strip():
                    raw_lines = [re.sub(r"^[•\-*]\s*", "", ln.strip()) for ln in shape.text.splitlines() if ln.strip()]
                    if not raw_lines:
                        continue
                    if not slide_title:
                        slide_title = raw_lines[0]
                    for ln in raw_lines:
                        if not _add(f"slide {s_i}", ln, heading=slide_title):
                            break
                if total_chars >= budget:
                    break
            if total_chars < budget and slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                nt = slide.notes_slide.notes_text_frame.text.strip()
                if nt:
                    _add(f"slide {s_i}", f"Notes: {nt}", heading=slide_title)
            if total_chars >= budget:
                break

    elif ext == ".pdf":
        import pymupdf
        with pymupdf.open(str(path)) as doc:
            for p_i, page in enumerate(doc, 1):
                raw_txt = page.get_text(sort=True) or ""
                lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
                if not lines:
                    continue
                para_buf: list[str] = []
                for ln in lines:
                    # Keep standalone Key: Value lines or bullet items as individual chunks for exact provenance & fact comparison
                    is_kv_or_bullet = bool(
                        re.match(r"^[•\-*]\s+", ln)
                        or re.match(r"^[^:：=]{2,32}\s*[:：=]\s*.+$", ln)
                    )
                    if is_kv_or_bullet:
                        if para_buf:
                            if not _add(f"p.{p_i}", " ".join(para_buf)):
                                para_buf = []
                                break
                            para_buf = []
                        if not _add(f"p.{p_i}", re.sub(r"^[•\-*]\s+", "", ln)):
                            break
                        continue
                    para_buf.append(ln)
                    if len(" ".join(para_buf)) >= 220 or ln.endswith((".", "。", "!", "！", "?", "？")):
                        if not _add(f"p.{p_i}", " ".join(para_buf)):
                            para_buf = []
                            break
                        para_buf = []
                if para_buf and total_chars < budget:
                    _add(f"p.{p_i}", " ".join(para_buf))
                if total_chars >= budget:
                    break

    elif ext in {".csv", ".tsv"}:
        text, _ = _decode_text_bytes(path.read_bytes())
        delim = "\t" if ext == ".tsv" else ","
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
        headers = [h.strip() for h in rows[0]] if rows else []
        for r_i, row in enumerate(rows, 1):
            vals = [c.strip() for c in row]
            if not any(vals):
                continue
            kv: list[tuple[str, str]] = []
            if r_i > 1 and len(vals) >= 2 and vals[0]:
                if len(headers) == 2:
                    kv.append((vals[0], vals[1]))
                else:
                    for h, v in zip(headers[1:], vals[1:]):
                        if h and v:
                            kv.append((f"{vals[0]}·{h}", v))
            line = " | ".join(f"{h}: {v}" if h else v for h, v in zip(headers, vals) if v) if r_i > 1 else " | ".join(vals)
            if not _add(f"row {r_i}", line, kv_pairs=kv):
                break

    else:  # .md / .txt
        text, _ = _decode_text_bytes(path.read_bytes())
        lines = text.splitlines()
        cur_heading = ""
        buf: list[str] = []
        buf_start = 1

        def _flush(end_line: int) -> bool:
            nonlocal buf
            if not buf:
                return True
            loc = f"L{buf_start}" if buf_start == end_line else f"L{buf_start}-L{end_line}"
            ok = _add(loc, "\n".join(buf), heading=cur_heading)
            buf = []
            return ok

        for idx, line in enumerate(lines, 1):
            stripped = line.strip()
            m_head = re.match(r"^#{1,6}\s+(.+?)\s*#*$", stripped)
            if m_head:
                if not _flush(idx - 1):
                    break
                cur_heading = m_head.group(1).strip()
                if not _add(f"L{idx}", cur_heading, heading=cur_heading):
                    break
                continue
            if not stripped:
                if not _flush(idx - 1):
                    break
                continue
            # Keep single key-value lines or bullet items as individual provenance chunks
            if re.match(r"^[-*•]\s+", stripped) or re.match(r"^[^:：=]{2,32}\s*[:：=]\s*.+$", stripped):
                if not _flush(idx - 1):
                    break
                if not _add(f"L{idx}", re.sub(r"^[-*•]\s+", "", stripped), heading=cur_heading):
                    break
                continue
            if not buf:
                buf_start = idx
            buf.append(stripped)
            if len(" ".join(buf)) >= 320:
                if not _flush(idx):
                    break
        if buf and total_chars < budget:
            _flush(len(lines))

    return chunks


def _tokenize_terms(text: str) -> list[str]:
    terms: list[str] = []
    # English / alphanumeric words
    for m in re.finditer(r"[A-Za-z][A-Za-z0-9_.-]{2,}", text):
        w = m.group(0).lower()
        if w not in _STOPWORDS:
            terms.append(w)
    # CJK 2-4 char sequences (split into meaningful 2-char windows for overlap matching)
    for m in re.finditer(r"[\u4e00-\u9fff]{2,}", text):
        seg = m.group(0)
        if len(seg) <= 4:
            if seg not in _STOPWORDS:
                terms.append(seg)
        else:
            for i in range(0, len(seg) - 1):
                bg = seg[i:i + 2]
                if bg not in _STOPWORDS:
                    terms.append(bg)
    return terms


def _normalize_key(raw_key: str) -> str:
    k = re.sub(r"^[\-\*•\d.)、\s]+", "", str(raw_key or "")).strip()
    k = re.sub(r"[*_`\"'（）()\[\]【】]", "", k).strip()
    k = re.sub(r"\s+", " ", k).lower()
    return k


def _parse_numeric_value(raw_val: str) -> float | None:
    s = str(raw_val or "").strip()
    if not s:
        return None
    # Strip currency symbols, commas, common unit words
    m = re.match(r"^[¥$€£RMB\s]*(-?\d[\d,]*(?:\.\d+)?)\s*(万|亿|千|k|K|m|M|%)?(?:\s*(?:元|美元|人|天|页|个|次|GB|MB|ms|s))?$", s)
    if not m:
        return None
    num = float(m.group(1).replace(",", ""))
    unit = m.group(2) or ""
    if unit == "万":
        num *= 1e4
    elif unit == "亿":
        num *= 1e8
    elif unit in {"千", "k", "K"}:
        num *= 1e3
    elif unit in {"m", "M"}:
        num *= 1e6
    elif unit == "%":
        num /= 100.0
    return num


def _normalize_value_for_compare(raw_val: str) -> str:
    num = _parse_numeric_value(raw_val)
    if num is not None:
        return f"num:{round(num, 6)}"
    return re.sub(r"\s+", " ", str(raw_val or "").strip()).lower()


_KV_LINE_RE = re.compile(
    r"(?:^|[|;；\n])\s*(?:\*\*)?([A-Za-z\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff_\-·/ ]{0,36})(?:\*\*)?\s*[:：=]\s*([^|;；\n]{1,120})"
)


def _extract_doc_facts(chunks: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return (facts_by_norm_key, topics_by_norm_name) with provenance chunks."""
    facts: dict[str, dict[str, Any]] = {}
    topics: dict[str, dict[str, Any]] = {}

    for ch in chunks:
        heading = ch.get("heading") or ""
        if heading:
            nk = _normalize_key(heading)
            if nk and len(nk) >= 2 and nk not in topics:
                topics[nk] = {"display": heading, "chunk": ch}

        # Explicit KV pairs from tables/spreadsheets
        for raw_k, raw_v in ch.get("kv_pairs") or []:
            nk = _normalize_key(raw_k)
            val = str(raw_v or "").strip()
            if nk and val and len(nk) <= 40 and nk not in facts:
                facts[nk] = {
                    "display_key": raw_k.strip(),
                    "value": val,
                    "norm_value": _normalize_value_for_compare(val),
                    "numeric": _parse_numeric_value(val),
                    "chunk": ch,
                }

        # Inline Key: Value patterns in text
        txt = ch.get("text") or ""
        for m in _KV_LINE_RE.finditer(txt):
            raw_k = m.group(1).strip()
            raw_v = m.group(2).strip().rstrip("。.,;")
            # Skip URLs like http: //
            if raw_k.lower() in {"http", "https", "ftp", "mailto", "file"}:
                continue
            nk = _normalize_key(raw_k)
            if not nk or not raw_v or len(nk) < 2 or len(nk) > 40:
                continue
            if nk not in facts:
                facts[nk] = {
                    "display_key": raw_k,
                    "value": raw_v,
                    "norm_value": _normalize_value_for_compare(raw_v),
                    "numeric": _parse_numeric_value(raw_v),
                    "chunk": ch,
                }

    return facts, topics


def _chunk_source_dict(ch: dict[str, Any]) -> dict[str, Any]:
    return {
        "file": ch["file"],
        "path": ch["path"],
        "location": ch["location"],
        "quote": ch["quote"],
    }


def batch_summarize_and_compare(
    paths: list[str],
    *,
    mode: str = "compare",
    focus: str = "",
    max_chars_per_doc: int = 8000,
) -> dict[str, Any]:
    """Batch-summarize and cross-compare an arbitrary number of documents with explicit provenance citations.

    Supports ``.docx``, ``.xlsx``, ``.xls``, ``.pptx``, ``.pdf``, ``.csv``, ``.tsv``, ``.md``, ``.txt``
    with NO 5-file cap.
    """
    from ccode.office_suite import resolve_input_path

    if not paths or not isinstance(paths, list):
        raise ValueError("请至少提供 1 个文档路径 (paths)")

    resolved_paths: list[Path] = [resolve_input_path(str(p)) for p in paths]
    focus_terms = set(_tokenize_terms(focus)) if focus else set()
    budget = max(500, int(max_chars_per_doc or 8000))

    doc_records: list[dict[str, Any]] = []
    all_doc_facts: list[tuple[str, dict[str, dict[str, Any]]]] = []
    all_doc_topics: list[tuple[str, dict[str, dict[str, Any]]]] = []
    all_doc_terms: list[tuple[str, Counter[str], dict[str, dict[str, Any]]]] = []

    for rpath in resolved_paths:
        chunks = _extract_provenance_chunks(rpath, max_chars=budget)
        facts, topics = _extract_doc_facts(chunks)
        term_counts: Counter[str] = Counter()
        term_first_chunk: dict[str, dict[str, Any]] = {}
        for ch in chunks:
            toks = _tokenize_terms(ch["text"])
            term_counts.update(toks)
            for t in toks:
                if t not in term_first_chunk:
                    term_first_chunk[t] = ch

        # Score chunks for extractive summary
        scored: list[tuple[float, int, dict[str, Any]]] = []
        for idx, ch in enumerate(chunks):
            toks = _tokenize_terms(ch["text"])
            score = sum(min(term_counts[t], 5) for t in set(toks)) / max(1.0, math.sqrt(len(toks) + 1))
            if ch.get("heading") and ch["text"] == ch["heading"]:
                score += 1.5
            if re.search(r"\d+(?:\.\d+)?(?:\s*[%万亿kKmM元$¥])?", ch["text"]):
                score += 2.2
            if ch.get("kv_pairs") or _KV_LINE_RE.search(ch["text"]):
                score += 2.5
            if focus_terms:
                overlap = len(focus_terms.intersection(toks))
                score += overlap * 8.0
            if idx < 3:
                score += 0.8
            scored.append((score, idx, ch))

        scored.sort(key=lambda x: (-x[0], x[1]))
        selected_chunks = [item[2] for item in scored[:6]]
        selected_chunks.sort(key=lambda c: chunks.index(c))

        summary_points: list[dict[str, Any]] = []
        for ch in selected_chunks:
            citation = f"[{ch['file']} · {ch['location']}]"
            snippet = ch["text"][:180].rstrip()
            if len(ch["text"]) > 180:
                snippet += "…"
            summary_points.append({
                "point": f"{snippet} {citation}",
                "citation": citation,
                "location": ch["location"],
                "sources": [_chunk_source_dict(ch)],
            })

        doc_records.append({
            "file": rpath.name,
            "path": str(rpath),
            "format": rpath.suffix.lower(),
            "size": rpath.stat().st_size,
            "size_human": _fmt_size(rpath.stat().st_size),
            "chunks_count": len(chunks),
            "char_count": sum(len(c["text"]) for c in chunks),
            "summary_points": summary_points,
            "key_metrics": {
                info["display_key"]: {
                    "value": info["value"],
                    "location": info["chunk"]["location"],
                    "citation": f"[{rpath.name} · {info['chunk']['location']}]",
                }
                for info in list(facts.values())[:30]
            },
            "topics": [t["display"] for t in topics.values()][:30],
        })
        all_doc_facts.append((rpath.name, facts))
        all_doc_topics.append((rpath.name, topics))
        all_doc_terms.append((rpath.name, term_counts, term_first_chunk))

    file_names = [d["file"] for d in doc_records]
    agreements: list[dict[str, Any]] = []
    differences: list[dict[str, Any]] = []
    missing_in: list[dict[str, Any]] = []

    # Compare structured facts / metrics across documents
    key_index: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for fname, facts in all_doc_facts:
        for nk, finfo in facts.items():
            key_index[nk].append((fname, finfo))

    for nk, entries in key_index.items():
        display_key = entries[0][1]["display_key"]
        present_files = [fn for fn, _ in entries]
        sources = [_chunk_source_dict(fi["chunk"]) for _, fi in entries]
        if len(entries) >= 2:
            norm_vals = {fi["norm_value"] for _, fi in entries}
            if len(norm_vals) == 1:
                agreements.append({
                    "topic": display_key,
                    "kind": "matching_value",
                    "value": entries[0][1]["value"],
                    "files": present_files,
                    "citations": [f"[{s['file']} · {s['location']}]" for s in sources],
                    "sources": sources,
                })
            else:
                values_by_file = {fn: fi["value"] for fn, fi in entries}
                nums = [fi["numeric"] for _, fi in entries if fi["numeric"] is not None]
                diff_item: dict[str, Any] = {
                    "topic": display_key,
                    "kind": "numeric_conflict" if len(nums) >= 2 else "value_conflict",
                    "values": values_by_file,
                    "files": present_files,
                    "citations": [f"[{s['file']} · {s['location']}]" for s in sources],
                    "sources": sources,
                }
                if len(nums) >= 2:
                    diff_item["min_value"] = min(nums)
                    diff_item["max_value"] = max(nums)
                    diff_item["spread"] = round(max(nums) - min(nums), 6)
                differences.append(diff_item)
        if len(file_names) >= 2 and len(present_files) < len(file_names):
            absent = [fn for fn in file_names if fn not in present_files]
            missing_in.append({
                "topic": display_key,
                "kind": "metric",
                "present_in": present_files,
                "missing_in": absent,
                "sources": sources,
            })

    # Compare document headings/topics
    topic_index: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for fname, topics in all_doc_topics:
        for nt, tinfo in topics.items():
            topic_index[nt].append((fname, tinfo))

    seen_agreement_topics = {_normalize_key(a["topic"]) for a in agreements}
    seen_missing_topics = {_normalize_key(m["topic"]) for m in missing_in}

    for nt, entries in topic_index.items():
        display_topic = entries[0][1]["display"]
        present_files = [fn for fn, _ in entries]
        sources = [_chunk_source_dict(ti["chunk"]) for _, ti in entries]
        if len(entries) >= 2 and nt not in seen_agreement_topics:
            agreements.append({
                "topic": display_topic,
                "kind": "shared_section",
                "files": present_files,
                "citations": [f"[{s['file']} · {s['location']}]" for s in sources],
                "sources": sources,
            })
            seen_agreement_topics.add(nt)
        if len(file_names) >= 2 and len(present_files) < len(file_names) and nt not in seen_missing_topics:
            absent = [fn for fn in file_names if fn not in present_files]
            missing_in.append({
                "topic": display_topic,
                "kind": "section",
                "present_in": present_files,
                "missing_in": absent,
                "sources": sources,
            })
            seen_missing_topics.add(nt)

    # Also find high-salience shared terms across documents if agreements list is sparse
    if len(file_names) >= 2:
        term_doc_map: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
        for fname, counts, first_map in all_doc_terms:
            for term, _cnt in counts.most_common(40):
                if len(term) >= 2 and term in first_map:
                    term_doc_map[term].append((fname, first_map[term]))
        shared_terms = sorted(
            ((t, ents) for t, ents in term_doc_map.items() if len(ents) >= 2 and t not in seen_agreement_topics),
            key=lambda kv: (-len(kv[1]), kv[0]),
        )
        for term, ents in shared_terms[:12]:
            sources = [_chunk_source_dict(ch) for _, ch in ents]
            agreements.append({
                "topic": term,
                "kind": "shared_term",
                "files": [fn for fn, _ in ents],
                "citations": [f"[{s['file']} · {s['location']}]" for s in sources],
                "sources": sources,
            })

    # If documents have unique topics/metrics not shared at all, surface unique highlights in differences
    if len(file_names) >= 2:
        for m in missing_in[:10]:
            if len(m["present_in"]) == 1:
                differences.append({
                    "topic": m["topic"],
                    "kind": "unique_section",
                    "values": {m["present_in"][0]: "已覆盖", **{fn: "未提及" for fn in m["missing_in"]}},
                    "files": m["present_in"],
                    "citations": [f"[{s['file']} · {s['location']}]" for s in m["sources"]],
                    "sources": m["sources"],
                })

    # Build clean human-readable Markdown report with citations
    md: list[str] = []
    md.append(f"# 多文档批量摘要与对比报告（共 {len(doc_records)} 份文档）")
    if focus:
        md.append(f"\n> 关注重点：{focus} · 模式：`{mode}`")
    md.append("\n## 一、单文档带出处摘要")
    md.append("\n| 文档 | 格式 | 大小 | 核心要点与出处 |")
    md.append("| --- | --- | --- | --- |")
    for d in doc_records:
        pts = "<br>".join(p["point"].replace("|", "\\|") for p in d["summary_points"][:4]) or "（无可读内容）"
        md.append(f"| {d['file']} | `{d['format']}` | {d['size_human']} | {pts} |")

    md.append("\n## 二、跨文档共识与一致项 (Agreements)")
    if agreements:
        for ag in agreements[:20]:
            cites = " ".join(ag.get("citations") or [])
            val_part = f" = `{ag['value']}`" if ag.get("value") else ""
            md.append(f"- **{ag['topic']}**{val_part}（涉及：{', '.join(ag['files'])}） {cites}")
    else:
        md.append("- 未检测到跨文档一致指标或共享主题。")

    md.append("\n## 三、差异与数值冲突对比 (Differences)")
    if differences:
        header_cols = ["维度 / 指标", *file_names[:8], "出处"]
        md.append("\n| " + " | ".join(header_cols) + " |")
        md.append("| " + " | ".join(["---"] * len(header_cols)) + " |")
        for diff in differences[:25]:
            vals = diff.get("values") or {}
            row_cells = [str(diff["topic"]).replace("|", "\\|")]
            for fn in file_names[:8]:
                row_cells.append(str(vals.get(fn, "—")).replace("|", "\\|"))
            row_cells.append(" ".join(diff.get("citations") or []).replace("|", "\\|"))
            md.append("| " + " | ".join(row_cells) + " |")
    else:
        md.append("- 各文档关键指标未发现冲突。")

    md.append("\n## 四、文档覆盖缺失项 (Missing In)")
    if missing_in:
        md.append("\n| 主题 / 指标 | 已包含文档 | 缺失文档 | 来源 |")
        md.append("| --- | --- | --- | --- |")
        for ms in missing_in[:20]:
            cites = " ".join(f"[{s['file']} · {s['location']}]" for s in ms["sources"])
            topic_esc = str(ms["topic"]).replace("|", "\\|")
            md.append(
                f"| {topic_esc} | {', '.join(ms['present_in'])} | "
                f"{', '.join(ms['missing_in'])} | {cites} |"
            )
    else:
        md.append("- 所有检测主题在全部文档中均有覆盖。")

    return {
        "mode": mode,
        "focus": focus,
        "document_count": len(doc_records),
        "documents": doc_records,
        "agreements": agreements,
        "differences": differences,
        "missing_in": missing_in,
        "markdown_report": "\n".join(md),
    }


# ─── 2. Excel Formula Audit, Safe Python Evaluator, Analysis & Non-Destructive Edit ──

_EXCEL_ERROR_TOKENS = frozenset({"#REF!", "#NAME?", "#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#NULL!"})

_KNOWN_EXCEL_FUNCTIONS = frozenset({
    "SUM", "AVERAGE", "AVG", "MIN", "MAX", "COUNT", "COUNTA", "COUNTBLANK", "PRODUCT",
    "MEDIAN", "MODE", "STDEV", "STDEVP", "STDEV.S", "STDEV.P", "VAR", "VARP", "VAR.S", "VAR.P",
    "IF", "IFERROR", "IFNA", "IFS", "SWITCH", "AND", "OR", "NOT", "XOR",
    "ROUND", "ROUNDUP", "ROUNDDOWN", "MROUND", "CEILING", "FLOOR", "INT", "TRUNC",
    "ABS", "SIGN", "SQRT", "POWER", "MOD", "EXP", "LN", "LOG", "LOG10", "PI", "RAND", "RANDBETWEEN",
    "SUMIF", "SUMIFS", "COUNTIF", "COUNTIFS", "AVERAGEIF", "AVERAGEIFS", "SUMPRODUCT",
    "VLOOKUP", "HLOOKUP", "XLOOKUP", "LOOKUP", "INDEX", "MATCH", "OFFSET", "INDIRECT", "CHOOSE",
    "LEFT", "RIGHT", "MID", "LEN", "FIND", "SEARCH", "REPLACE", "SUBSTITUTE", "TRIM", "CLEAN",
    "UPPER", "LOWER", "PROPER", "CONCAT", "CONCATENATE", "TEXTJOIN", "TEXT", "VALUE", "EXACT",
    "TODAY", "NOW", "DATE", "YEAR", "MONTH", "DAY", "HOUR", "MINUTE", "SECOND", "DATEDIF", "WEEKDAY",
    "ISBLANK", "ISERROR", "ISNA", "ISNUMBER", "ISTEXT", "N", "NA",
    "LARGE", "SMALL", "RANK", "PERCENTILE", "QUARTILE", "NPV", "IRR", "PMT", "PV", "FV", "RATE",
    "SUBTOTAL", "AGGREGATE", "UNIQUE", "SORT", "FILTER", "TRANSPOSE",
})

_MAX_EXCEL_COL = 16384    # XFD
_MAX_EXCEL_ROW = 1048576


def _col_letters_to_num(letters: str) -> int:
    num = 0
    for ch in letters.upper():
        num = num * 26 + (ord(ch) - ord("A") + 1)
    return num


def _parse_cell_coord(coord: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"\$?([A-Za-z]+)\$?(\d+)", coord.strip())
    if not m:
        return None
    col_str, row_str = m.group(1), m.group(2)
    if len(col_str) > 5 or len(row_str) > 9:
        return None
    col = _col_letters_to_num(col_str)
    row = int(row_str)
    return col, row


class _FormulaError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _tokenize_excel_formula(formula: str) -> list[tuple[str, Any]]:
    """Tokenize an Excel formula (without leading '=') into typed tokens."""
    s = formula.strip()
    if s.startswith("="):
        s = s[1:].strip()
    tokens: list[tuple[str, Any]] = []
    i = 0
    n = len(s)

    while i < n:
        ch = s[i]
        if ch.isspace():
            i += 1
            continue

        # String literal "..." with "" escape
        if ch == '"':
            j = i + 1
            chars: list[str] = []
            closed = False
            while j < n:
                if s[j] == '"':
                    if j + 1 < n and s[j + 1] == '"':
                        chars.append('"')
                        j += 2
                        continue
                    closed = True
                    j += 1
                    break
                chars.append(s[j])
                j += 1
            if not closed:
                raise _FormulaError("#SYNTAX!", "公式字符串缺少闭合引号")
            tokens.append(("STRING", "".join(chars)))
            i = j
            continue

        # Excel error token (#REF!, #DIV/0!, #NAME?, #N/A, #VALUE!, #NUM!, #NULL!)
        if ch == "#":
            m_err = re.match(r"#(?:REF!|NAME\?|DIV/0!|VALUE!|N/A|NUM!|NULL!)", s[i:], re.I)
            if m_err:
                tokens.append(("ERROR", m_err.group(0).upper()))
                i += len(m_err.group(0))
                continue
            raise _FormulaError("#SYNTAX!", f"无法识别的错误标记：{s[i:i+10]}")

        # Quoted sheet reference: 'Sheet 1'!A1:B5 or 'Sheet 1'!$A$1
        if ch == "'":
            j = i + 1
            sh_chars: list[str] = []
            closed = False
            while j < n:
                if s[j] == "'":
                    if j + 1 < n and s[j + 1] == "'":
                        sh_chars.append("'")
                        j += 2
                        continue
                    closed = True
                    j += 1
                    break
                sh_chars.append(s[j])
                j += 1
            if not closed or j >= n or s[j] != "!":
                raise _FormulaError("#SYNTAX!", "工作表名称引用语法错误（缺少闭合单引号或 '!'）")
            sheet_name = "".join(sh_chars)
            j += 1  # skip '!'
            m_ref = re.match(r"(\$?[A-Za-z]+\$?\d+(?::\$?[A-Za-z]+\$?\d+)?)", s[j:])
            if not m_ref:
                raise _FormulaError("#REF!", f"跨表引用缺少有效单元格坐标：{sheet_name}!")
            ref_str = m_ref.group(1)
            if ":" in ref_str:
                tokens.append(("RANGE", (sheet_name, ref_str)))
            else:
                tokens.append(("CELL", (sheet_name, ref_str)))
            i = j + len(ref_str)
            continue

        # Multi-char operators
        if s[i:i + 2] in ("<=", ">=", "<>"):
            tokens.append(("OP", s[i:i + 2]))
            i += 2
            continue

        # Single-char operators & punctuation
        if ch in "+-*/^&=<>(),:":
            kind = "LPAREN" if ch == "(" else ("RPAREN" if ch == ")" else ("COMMA" if ch == "," else "OP"))
            tokens.append((kind, ch))
            i += 1
            continue

        # Number (int/float/scientific + optional trailing %)
        m_num = re.match(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?", s[i:])
        if m_num:
            raw_num = m_num.group(0)
            if raw_num.endswith("%"):
                val = float(raw_num[:-1]) / 100.0
            else:
                val = float(raw_num)
            tokens.append(("NUMBER", val))
            i += len(raw_num)
            continue

        # Cross-sheet unquoted ref: SheetName!A1:B2 or SheetName!$A$1
        m_xsh = re.match(
            r"([A-Za-z_\u4e00-\u9fff][A-Za-z0-9_.\u4e00-\u9fff]*)!(\$?[A-Za-z]+\$?\d+(?::\$?[A-Za-z]+\$?\d+)?)",
            s[i:],
        )
        if m_xsh:
            sh_name = m_xsh.group(1)
            ref_str = m_xsh.group(2)
            if ":" in ref_str:
                tokens.append(("RANGE", (sh_name, ref_str)))
            else:
                tokens.append(("CELL", (sh_name, ref_str)))
            i += len(m_xsh.group(0))
            continue

        # Local range ref: $A$1:$B$10
        m_rng = re.match(r"(\$?[A-Za-z]+\$?\d+):(\$?[A-Za-z]+\$?\d+)", s[i:])
        if m_rng:
            tokens.append(("RANGE", (None, f"{m_rng.group(1)}:{m_rng.group(2)}")))
            i += len(m_rng.group(0))
            continue

        # Function name: IDENT(
        m_fn = re.match(r"([A-Za-z_][A-Za-z0-9_.]*)\s*(?=\()", s[i:])
        if m_fn:
            tokens.append(("FUNC", m_fn.group(1).upper()))
            i += len(m_fn.group(1))
            continue

        # Local cell ref: $A$1
        m_cell = re.match(r"(\$?[A-Za-z]+\$?\d+)(?![A-Za-z0-9_(])", s[i:])
        if m_cell:
            tokens.append(("CELL", (None, m_cell.group(1))))
            i += len(m_cell.group(1))
            continue

        # Boolean or bare identifier
        m_id = re.match(r"[A-Za-z_][A-Za-z0-9_.]*", s[i:])
        if m_id:
            ident = m_id.group(0)
            up = ident.upper()
            if up == "TRUE":
                tokens.append(("BOOL", True))
            elif up == "FALSE":
                tokens.append(("BOOL", False))
            else:
                tokens.append(("IDENT", ident))
            i += len(ident)
            continue

        raise _FormulaError("#SYNTAX!", f"公式包含非法字符：'{ch}'")

    return tokens


def _to_number(v: Any) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip()
        if s in _EXCEL_ERROR_TOKENS:
            raise _FormulaError(s, f"引用了错误单元格 ({s})")
        try:
            return float(s)
        except ValueError as exc:
            raise _FormulaError("#VALUE!", f"无法将文本 '{s}' 转为数值") from exc
    raise _FormulaError("#VALUE!", f"不支持的数值类型：{type(v).__name__}")


def _to_bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        up = v.strip().upper()
        if up == "TRUE":
            return True
        if up == "FALSE" or up == "":
            return False
    return bool(v)


def _match_excel_criteria(val: Any, criteria: Any) -> bool:
    if criteria is None:
        return val is None or val == ""
    if isinstance(criteria, (int, float)) and not isinstance(criteria, bool):
        try:
            return abs(float(val) - float(criteria)) < 1e-12
        except (TypeError, ValueError):
            return False
    crit_s = str(criteria).strip()
    m = re.match(r"^(<=|>=|<>|=|<|>)(.*)$", crit_s)
    if m:
        op, rhs_s = m.group(1), m.group(2).strip()
        try:
            rhs_num = float(rhs_s)
            lhs_num = float(val)
            if op == "=":
                return abs(lhs_num - rhs_num) < 1e-12
            if op == "<>":
                return abs(lhs_num - rhs_num) >= 1e-12
            if op == "<":
                return lhs_num < rhs_num
            if op == "<=":
                return lhs_num <= rhs_num
            if op == ">":
                return lhs_num > rhs_num
            if op == ">=":
                return lhs_num >= rhs_num
        except (TypeError, ValueError):
            lhs_s = "" if val is None else str(val).strip().lower()
            rhs_l = rhs_s.lower()
            if op == "=":
                return lhs_s == rhs_l
            if op == "<>":
                return lhs_s != rhs_l
            return False
    # Exact match (case-insensitive for strings, numeric equality for numbers)
    try:
        return abs(float(val) - float(crit_s)) < 1e-12
    except (TypeError, ValueError):
        return ("" if val is None else str(val).strip()).lower() == crit_s.lower()


class _ExcelFormulaEvaluator:
    """Safe recursive-descent Excel formula parser & evaluator (zero eval())."""

    def __init__(
        self,
        tokens: list[tuple[str, Any]],
        current_sheet: str,
        sheet_lookup: dict[str, str],
        cell_getter: Callable[[str, int, int], Any],
        range_getter: Callable[[str, int, int, int, int], list[Any]],
        range_2d_getter: Callable[[str, int, int, int, int], list[list[Any]]],
    ):
        self.tokens = tokens
        self.pos = 0
        self.current_sheet = current_sheet
        self.sheet_lookup = sheet_lookup
        self.cell_getter = cell_getter
        self.range_getter = range_getter
        self.range_2d_getter = range_2d_getter

    def _peek(self) -> tuple[str, Any] | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _consume(self, expected_kind: str | None = None) -> tuple[str, Any]:
        tok = self._peek()
        if tok is None:
            raise _FormulaError("#SYNTAX!", "公式意外结束")
        if expected_kind and tok[0] != expected_kind:
            raise _FormulaError("#SYNTAX!", f"公式语法错误：期望 {expected_kind}，实际 {tok}")
        self.pos += 1
        return tok

    def evaluate(self) -> Any:
        if not self.tokens:
            raise _FormulaError("#SYNTAX!", "公式为空")
        val = self._parse_comparison()
        if self._peek() is not None:
            raise _FormulaError("#SYNTAX!", f"公式包含多余标记：{self._peek()}")
        if isinstance(val, tuple) and len(val) == 2 and val[0] == "__RANGE__":
            raise _FormulaError("#VALUE!", "公式不能直接返回未聚合的单元格区域")
        return val

    def _parse_comparison(self) -> Any:
        left = self._parse_concat()
        while (tok := self._peek()) and tok[0] == "OP" and tok[1] in ("=", "<>", "<", "<=", ">", ">="):
            op = self._consume()[1]
            right = self._parse_concat()
            left = self._apply_compare(op, left, right)
        return left

    def _apply_compare(self, op: str, left: Any, right: Any) -> bool:
        if isinstance(left, str) and left in _EXCEL_ERROR_TOKENS:
            raise _FormulaError(left, f"包含错误值 {left}")
        if isinstance(right, str) and right in _EXCEL_ERROR_TOKENS:
            raise _FormulaError(right, f"包含错误值 {right}")
        # Numeric comparison when both convertible
        if isinstance(left, (int, float)) and isinstance(right, (int, float)):
            a, b = float(left), float(right)
        elif left is None and isinstance(right, (int, float)):
            a, b = 0.0, float(right)
        elif right is None and isinstance(left, (int, float)):
            a, b = float(left), 0.0
        else:
            a = ("" if left is None else str(left)).lower()
            b = ("" if right is None else str(right)).lower()
        if op == "=":
            return a == b
        if op == "<>":
            return a != b
        if op == "<":
            return a < b
        if op == "<=":
            return a <= b
        if op == ">":
            return a > b
        return a >= b

    def _parse_concat(self) -> Any:
        left = self._parse_add_sub()
        while (tok := self._peek()) and tok[0] == "OP" and tok[1] == "&":
            self._consume()
            right = self._parse_add_sub()
            ls = "" if left is None else (str(int(left)) if isinstance(left, float) and left.is_integer() else str(left))
            rs = "" if right is None else (str(int(right)) if isinstance(right, float) and right.is_integer() else str(right))
            left = ls + rs
        return left

    def _parse_add_sub(self) -> Any:
        left = self._parse_mul_div()
        while (tok := self._peek()) and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = self._consume()[1]
            right = self._parse_mul_div()
            a, b = _to_number(left), _to_number(right)
            left = (a + b) if op == "+" else (a - b)
        return left

    def _parse_mul_div(self) -> Any:
        left = self._parse_power()
        while (tok := self._peek()) and tok[0] == "OP" and tok[1] in ("*", "/"):
            op = self._consume()[1]
            right = self._parse_power()
            a, b = _to_number(left), _to_number(right)
            if op == "*":
                left = a * b
            else:
                if abs(b) == 0.0:
                    raise _FormulaError("#DIV/0!", "公式除数为零")
                left = a / b
        return left

    def _parse_power(self) -> Any:
        left = self._parse_unary()
        if (tok := self._peek()) and tok[0] == "OP" and tok[1] == "^":
            self._consume()
            right = self._parse_power()
            a, b = _to_number(left), _to_number(right)
            try:
                return math.pow(a, b)
            except (ValueError, OverflowError) as exc:
                raise _FormulaError("#NUM!", f"幂运算溢出或非法：{a}^{b}") from exc
        return left

    def _parse_unary(self) -> Any:
        tok = self._peek()
        if tok and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = self._consume()[1]
            val = _to_number(self._parse_unary())
            return val if op == "+" else -val
        return self._parse_primary()

    def _resolve_sheet(self, raw_sheet: str | None) -> str:
        if raw_sheet is None:
            return self.current_sheet
        canon = self.sheet_lookup.get(raw_sheet.lower())
        if canon is None:
            raise _FormulaError("#REF!", f"引用的工作表不存在：{raw_sheet}")
        return canon

    def _parse_range_tuple(self, raw_sheet: str | None, ref_str: str) -> tuple[str, int, int, int, int]:
        sh = self._resolve_sheet(raw_sheet)
        a_s, b_s = ref_str.split(":", 1)
        p1 = _parse_cell_coord(a_s)
        p2 = _parse_cell_coord(b_s)
        if not p1 or not p2:
            raise _FormulaError("#REF!", f"无效的单元格区域：{ref_str}")
        c1, r1 = p1
        c2, r2 = p2
        if not (1 <= c1 <= _MAX_EXCEL_COL and 1 <= c2 <= _MAX_EXCEL_COL and 1 <= r1 <= _MAX_EXCEL_ROW and 1 <= r2 <= _MAX_EXCEL_ROW):
            raise _FormulaError("#REF!", f"单元格区域超出 Excel 范围：{ref_str}")
        return sh, min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2)

    def _parse_primary(self) -> Any:
        tok = self._peek()
        if tok is None:
            raise _FormulaError("#SYNTAX!", "公式缺少操作数")

        kind, val = tok
        if kind in ("NUMBER", "STRING", "BOOL"):
            self._consume()
            return val

        if kind == "ERROR":
            self._consume()
            raise _FormulaError(val, f"公式包含错误字面量 {val}")

        if kind == "LPAREN":
            self._consume("LPAREN")
            inner = self._parse_comparison()
            self._consume("RPAREN")
            return inner

        if kind == "CELL":
            self._consume()
            raw_sh, coord = val
            sh = self._resolve_sheet(raw_sh)
            parsed = _parse_cell_coord(coord)
            if not parsed:
                raise _FormulaError("#REF!", f"无效单元格坐标：{coord}")
            col, row = parsed
            if not (1 <= col <= _MAX_EXCEL_COL and 1 <= row <= _MAX_EXCEL_ROW):
                raise _FormulaError("#REF!", f"单元格坐标超出 Excel 范围：{coord}")
            res = self.cell_getter(sh, row, col)
            if isinstance(res, str) and res in _EXCEL_ERROR_TOKENS:
                raise _FormulaError(res, f"引用了错误单元格 {sh}!{coord} ({res})")
            return res

        if kind == "RANGE":
            self._consume()
            raw_sh, ref_str = val
            rng = self._parse_range_tuple(raw_sh, ref_str)
            return ("__RANGE__", rng)

        if kind == "FUNC":
            fn_name = self._consume()[1]
            self._consume("LPAREN")
            args: list[Any] = []
            if (nxt := self._peek()) and nxt[0] != "RPAREN":
                while True:
                    # Lazy evaluation for IF / IFERROR so unselected branch division-by-zero doesn't fail
                    if fn_name == "IF" and len(args) >= 1:
                        args.append(self._parse_arg_or_skip(bool(_to_bool(args[0])) if len(args) == 1 else (not bool(_to_bool(args[0])))))
                    elif fn_name == "IFERROR" and len(args) == 0:
                        try:
                            args.append(("__OK__", self._parse_comparison()))
                        except _FormulaError as fe:
                            args.append(("__ERR__", fe.code))
                    else:
                        args.append(self._parse_comparison())
                    if (nxt2 := self._peek()) and nxt2[0] == "COMMA":
                        self._consume("COMMA")
                        continue
                    break
            self._consume("RPAREN")
            return self._call_function(fn_name, args)

        if kind == "IDENT":
            self._consume()
            raise _FormulaError("#NAME?", f"未识别的名称或函数：{val}")

        raise _FormulaError("#SYNTAX!", f"意外的公式标记：{tok}")

    def _parse_arg_or_skip(self, should_eval: bool) -> Any:
        if should_eval:
            return self._parse_comparison()
        # Parse past the skipped argument cleanly while validating balanced parentheses
        depth = 0
        while (tok := self._peek()) is not None:
            if tok[0] == "LPAREN":
                depth += 1
            elif tok[0] == "RPAREN":
                if depth == 0:
                    break
                depth -= 1
            elif tok[0] == "COMMA" and depth == 0:
                break
            self._consume()
        return None

    def _flatten_values(self, args: list[Any]) -> list[Any]:
        out: list[Any] = []
        for a in args:
            if isinstance(a, tuple) and len(a) == 2 and a[0] == "__RANGE__":
                sh, c1, r1, c2, r2 = a[1]
                for v in self.range_getter(sh, c1, r1, c2, r2):
                    if isinstance(v, str) and v in _EXCEL_ERROR_TOKENS:
                        raise _FormulaError(v, f"区域 {sh} 包含错误值 {v}")
                    out.append(v)
            else:
                out.append(a)
        return out

    def _flatten_numbers(self, args: list[Any]) -> list[float]:
        nums: list[float] = []
        for a in args:
            if isinstance(a, tuple) and len(a) == 2 and a[0] == "__RANGE__":
                sh, c1, r1, c2, r2 = a[1]
                for v in self.range_getter(sh, c1, r1, c2, r2):
                    if isinstance(v, str) and v in _EXCEL_ERROR_TOKENS:
                        raise _FormulaError(v, f"区域包含错误值 {v}")
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        nums.append(float(v))
            elif isinstance(a, (int, float)) and not isinstance(a, bool):
                nums.append(float(a))
            elif isinstance(a, bool):
                nums.append(1.0 if a else 0.0)
            elif isinstance(a, str) and a.strip():
                nums.append(_to_number(a))
        return nums

    def _call_function(self, fn: str, args: list[Any]) -> Any:
        if fn == "SUM":
            if not args:
                raise _FormulaError("#SYNTAX!", "SUM 需要至少 1 个参数")
            return sum(self._flatten_numbers(args))

        if fn in ("AVERAGE", "AVG"):
            nums = self._flatten_numbers(args)
            if not nums:
                raise _FormulaError("#DIV/0!", f"{fn} 区域内没有数值")
            return sum(nums) / len(nums)

        if fn == "MIN":
            nums = self._flatten_numbers(args)
            return min(nums) if nums else 0.0

        if fn == "MAX":
            nums = self._flatten_numbers(args)
            return max(nums) if nums else 0.0

        if fn == "COUNT":
            return float(len(self._flatten_numbers(args)))

        if fn == "COUNTA":
            vals = self._flatten_values(args)
            return float(sum(1 for v in vals if v is not None and v != ""))

        if fn == "COUNTBLANK":
            vals = self._flatten_values(args)
            return float(sum(1 for v in vals if v is None or v == ""))

        if fn == "PRODUCT":
            nums = self._flatten_numbers(args)
            if not nums:
                return 0.0
            prod = 1.0
            for x in nums:
                prod *= x
            return prod

        if fn == "MEDIAN":
            nums = self._flatten_numbers(args)
            if not nums:
                raise _FormulaError("#NUM!", "MEDIAN 没有数值参数")
            return float(statistics.median(nums))

        if fn in ("STDEV", "STDEV.S"):
            nums = self._flatten_numbers(args)
            if len(nums) < 2:
                raise _FormulaError("#DIV/0!", f"{fn} 至少需要 2 个数值")
            return float(statistics.stdev(nums))

        if fn in ("VAR", "VAR.S"):
            nums = self._flatten_numbers(args)
            if len(nums) < 2:
                raise _FormulaError("#DIV/0!", f"{fn} 至少需要 2 个数值")
            return float(statistics.variance(nums))

        if fn == "IF":
            if len(args) < 2 or len(args) > 3:
                raise _FormulaError("#SYNTAX!", "IF 需要 2 或 3 个参数")
            cond = _to_bool(args[0])
            if cond:
                return args[1]
            return args[2] if len(args) == 3 else False

        if fn == "IFERROR":
            if len(args) != 2:
                raise _FormulaError("#SYNTAX!", "IFERROR 需要 2 个参数")
            tag, payload = args[0]
            return payload if tag == "__OK__" else args[1]

        if fn == "AND":
            vals = self._flatten_values(args)
            return all(_to_bool(v) for v in vals if v is not None)

        if fn == "OR":
            vals = self._flatten_values(args)
            return any(_to_bool(v) for v in vals if v is not None)

        if fn == "NOT":
            if len(args) != 1:
                raise _FormulaError("#SYNTAX!", "NOT 需要 1 个参数")
            return not _to_bool(args[0])

        if fn == "ROUND":
            if len(args) != 2:
                raise _FormulaError("#SYNTAX!", "ROUND 需要 2 个参数")
            val = _to_number(args[0])
            digits = int(_to_number(args[1]))
            # Excel half-away-from-zero rounding
            factor = 10.0 ** digits
            if val >= 0:
                return math.floor(val * factor + 0.5 + 1e-12) / factor
            return -math.floor(-val * factor + 0.5 + 1e-12) / factor

        if fn == "ROUNDUP":
            if len(args) != 2:
                raise _FormulaError("#SYNTAX!", "ROUNDUP 需要 2 个参数")
            val, digits = _to_number(args[0]), int(_to_number(args[1]))
            factor = 10.0 ** digits
            return (math.ceil(val * factor) if val >= 0 else -math.ceil(-val * factor)) / factor

        if fn == "ROUNDDOWN":
            if len(args) != 2:
                raise _FormulaError("#SYNTAX!", "ROUNDDOWN 需要 2 个参数")
            val, digits = _to_number(args[0]), int(_to_number(args[1]))
            factor = 10.0 ** digits
            return (math.floor(val * factor) if val >= 0 else -math.floor(-val * factor)) / factor

        if fn == "INT":
            if len(args) != 1:
                raise _FormulaError("#SYNTAX!", "INT 需要 1 个参数")
            return float(math.floor(_to_number(args[0])))

        if fn == "ABS":
            if len(args) != 1:
                raise _FormulaError("#SYNTAX!", "ABS 需要 1 个参数")
            return abs(_to_number(args[0]))

        if fn == "SQRT":
            if len(args) != 1:
                raise _FormulaError("#SYNTAX!", "SQRT 需要 1 个参数")
            val = _to_number(args[0])
            if val < 0:
                raise _FormulaError("#NUM!", "SQRT 参数不能为负数")
            return math.sqrt(val)

        if fn == "POWER":
            if len(args) != 2:
                raise _FormulaError("#SYNTAX!", "POWER 需要 2 个参数")
            return math.pow(_to_number(args[0]), _to_number(args[1]))

        if fn == "MOD":
            if len(args) != 2:
                raise _FormulaError("#SYNTAX!", "MOD 需要 2 个参数")
            a, b = _to_number(args[0]), _to_number(args[1])
            if b == 0:
                raise _FormulaError("#DIV/0!", "MOD 除数不能为零")
            return a % b

        if fn == "COUNTIF":
            if len(args) != 2:
                raise _FormulaError("#SYNTAX!", "COUNTIF 需要 2 个参数")
            vals = self._flatten_values([args[0]])
            return float(sum(1 for v in vals if _match_excel_criteria(v, args[1])))

        if fn in ("SUMIF", "AVERAGEIF"):
            if len(args) not in (2, 3):
                raise _FormulaError("#SYNTAX!", f"{fn} 需要 2 或 3 个参数")
            cond_vals = self._flatten_values([args[0]])
            sum_vals = self._flatten_values([args[2]]) if len(args) == 3 else cond_vals
            matched: list[float] = []
            for cv, sv in zip(cond_vals, sum_vals):
                if _match_excel_criteria(cv, args[1]) and isinstance(sv, (int, float)) and not isinstance(sv, bool):
                    matched.append(float(sv))
            if fn == "SUMIF":
                return sum(matched)
            if not matched:
                raise _FormulaError("#DIV/0!", "AVERAGEIF 无匹配数值")
            return sum(matched) / len(matched)

        if fn in ("CONCAT", "CONCATENATE"):
            vals = self._flatten_values(args)
            return "".join("" if v is None else str(v) for v in vals)

        if fn == "LEN":
            if len(args) != 1:
                raise _FormulaError("#SYNTAX!", "LEN 需要 1 个参数")
            return float(len("" if args[0] is None else str(args[0])))

        if fn == "UPPER":
            return ("" if not args or args[0] is None else str(args[0])).upper()

        if fn == "LOWER":
            return ("" if not args or args[0] is None else str(args[0])).lower()

        if fn == "TRIM":
            return re.sub(r"\s+", " ", ("" if not args or args[0] is None else str(args[0])).strip())

        if fn == "LEFT":
            s = "" if not args or args[0] is None else str(args[0])
            n_ch = int(_to_number(args[1])) if len(args) >= 2 else 1
            return s[:max(0, n_ch)]

        if fn == "RIGHT":
            s = "" if not args or args[0] is None else str(args[0])
            n_ch = int(_to_number(args[1])) if len(args) >= 2 else 1
            return s[-n_ch:] if n_ch > 0 else ""

        if fn == "VLOOKUP":
            if len(args) < 3 or len(args) > 4:
                raise _FormulaError("#SYNTAX!", "VLOOKUP 需要 3 或 4 个参数")
            lookup_val = args[0]
            if not (isinstance(args[1], tuple) and args[1][0] == "__RANGE__"):
                raise _FormulaError("#VALUE!", "VLOOKUP 第二个参数必须是单元格区域")
            sh, c1, r1, c2, r2 = args[1][1]
            col_idx = int(_to_number(args[2]))
            if col_idx < 1 or col_idx > (c2 - c1 + 1):
                raise _FormulaError("#REF!", "VLOOKUP 列索引超出区域范围")
            grid = self.range_2d_getter(sh, c1, r1, c2, r2)
            for row in grid:
                if row and _match_excel_criteria(row[0], lookup_val):
                    return row[col_idx - 1]
            raise _FormulaError("#N/A", f"VLOOKUP 未找到匹配值：{lookup_val}")

        if fn in _KNOWN_EXCEL_FUNCTIONS:
            raise _FormulaError("#UNSUPPORTED", f"函数 {fn} 语法有效，但暂不支持离线求值")
        raise _FormulaError("#NAME?", f"未知的 Excel 函数名：{fn}")


def validate_and_evaluate_workbook(
    path: Path | str,
    *,
    expected_rows: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Validate every sheet, cell, formula, reference, cycle, error token, and row count,
    and evaluate formulas in topological order using the built-in safe Python engine.
    """
    from openpyxl import load_workbook

    p = Path(path)
    soffice = shutil.which("soffice") or shutil.which("libreoffice")

    wb = load_workbook(str(p), data_only=False)
    try:
        sheet_names = list(wb.sheetnames)
        sheet_lookup = {name.lower(): name for name in sheet_names}
        row_counts: dict[str, int] = {}
        raw_values: dict[tuple[str, int, int], Any] = {}
        formula_cells: dict[tuple[str, int, int], tuple[str, str]] = {}  # (sh, r, c) -> (coord, formula)
        formula_by_sheet: dict[str, list[tuple[int, int, str]]] = defaultdict(list)

        syntax_errors: list[dict[str, Any]] = []
        reference_errors: list[dict[str, Any]] = []
        circular_references: list[dict[str, Any]] = []
        error_cells: list[dict[str, Any]] = []
        evaluation_errors: list[dict[str, Any]] = []
        row_count_mismatches: list[dict[str, Any]] = []

        # 1. Scan every sheet and cell
        for ws in wb.worksheets:
            sh = ws.title
            max_r = int(ws.max_row or 0)
            max_c = int(ws.max_column or 0)
            row_counts[sh] = max_r
            for r in range(1, max_r + 1):
                for c in range(1, max_c + 1):
                    cell = ws.cell(r, c)
                    val = cell.value
                    if val is None:
                        continue
                    raw_values[(sh, r, c)] = val
                    if isinstance(val, str):
                        stripped = val.strip()
                        if stripped.upper() in _EXCEL_ERROR_TOKENS:
                            error_cells.append({
                                "sheet": sh,
                                "cell": cell.coordinate,
                                "value": stripped.upper(),
                                "message": f"{sh}!{cell.coordinate} 包含错误标记 {stripped.upper()}",
                            })
                        elif stripped.startswith("="):
                            formula_cells[(sh, r, c)] = (cell.coordinate, stripped)
                            formula_by_sheet[sh].append((r, c, cell.coordinate))
                            # Check embedded error tokens inside formula text
                            for etok in _EXCEL_ERROR_TOKENS:
                                if etok in stripped.upper():
                                    error_cells.append({
                                        "sheet": sh,
                                        "cell": cell.coordinate,
                                        "formula": stripped,
                                        "value": etok,
                                        "message": f"{sh}!{cell.coordinate} 公式包含错误标记 {etok}",
                                    })

        # 2. Row count verification
        for exp_sh, exp_n in (expected_rows or {}).items():
            if exp_sh not in row_counts:
                row_count_mismatches.append({
                    "sheet": exp_sh,
                    "expected": int(exp_n),
                    "actual": None,
                    "message": f"缺少预期工作表：{exp_sh}",
                })
            elif row_counts[exp_sh] != int(exp_n):
                row_count_mismatches.append({
                    "sheet": exp_sh,
                    "expected": int(exp_n),
                    "actual": row_counts[exp_sh],
                    "message": f"工作表 {exp_sh} 行数不符：预期 {exp_n}，实际 {row_counts[exp_sh]}",
                })

        # 3. Tokenize, validate syntax/parentheses/functions/references, and build dependency graph
        parsed_tokens: dict[tuple[str, int, int], list[tuple[str, Any]]] = {}
        deps: dict[tuple[str, int, int], set[tuple[str, int, int]]] = defaultdict(set)

        for key, (coord, formula) in formula_cells.items():
            sh, r, c = key
            cell_ref_label = f"{sh}!{coord}"
            try:
                toks = _tokenize_excel_formula(formula)
            except _FormulaError as fe:
                syntax_errors.append({
                    "sheet": sh,
                    "cell": coord,
                    "formula": formula,
                    "code": fe.code,
                    "message": f"{cell_ref_label}: {fe.message}",
                })
                continue

            # Parenthesis balance check + empty expression check
            depth = 0
            paren_bad = False
            for t_kind, t_val in toks:
                if t_kind == "LPAREN":
                    depth += 1
                elif t_kind == "RPAREN":
                    depth -= 1
                    if depth < 0:
                        paren_bad = True
                        break
            if paren_bad or depth != 0:
                syntax_errors.append({
                    "sheet": sh,
                    "cell": coord,
                    "formula": formula,
                    "code": "#SYNTAX!",
                    "message": f"{cell_ref_label}: 括号不匹配",
                })
                continue

            # Check function names, unknown identifiers, and references
            has_ref_or_syntax_err = False
            for idx_t, (t_kind, t_val) in enumerate(toks):
                if t_kind == "FUNC":
                    if t_val not in _KNOWN_EXCEL_FUNCTIONS:
                        syntax_errors.append({
                            "sheet": sh,
                            "cell": coord,
                            "formula": formula,
                            "code": "#NAME?",
                            "message": f"{cell_ref_label}: 未知函数 {t_val}",
                        })
                        has_ref_or_syntax_err = True
                elif t_kind == "IDENT":
                    syntax_errors.append({
                        "sheet": sh,
                        "cell": coord,
                        "formula": formula,
                        "code": "#NAME?",
                        "message": f"{cell_ref_label}: 无法识别的名称 {t_val}",
                    })
                    has_ref_or_syntax_err = True
                elif t_kind == "CELL":
                    raw_sh, ref_coord = t_val
                    target_sh = sh if raw_sh is None else sheet_lookup.get(raw_sh.lower())
                    if target_sh is None:
                        reference_errors.append({
                            "sheet": sh,
                            "cell": coord,
                            "formula": formula,
                            "reference": f"{raw_sh}!{ref_coord}",
                            "code": "#REF!",
                            "message": f"{cell_ref_label}: 引用了不存在的工作表 '{raw_sh}'",
                        })
                        has_ref_or_syntax_err = True
                        continue
                    parsed_c = _parse_cell_coord(ref_coord)
                    if not parsed_c or not (1 <= parsed_c[0] <= _MAX_EXCEL_COL and 1 <= parsed_c[1] <= _MAX_EXCEL_ROW):
                        reference_errors.append({
                            "sheet": sh,
                            "cell": coord,
                            "formula": formula,
                            "reference": ref_coord,
                            "code": "#REF!",
                            "message": f"{cell_ref_label}: 单元格坐标越界 '{ref_coord}'",
                        })
                        has_ref_or_syntax_err = True
                        continue
                    tc, tr = parsed_c
                    if (target_sh, tr, tc) in formula_cells:
                        deps[key].add((target_sh, tr, tc))
                elif t_kind == "RANGE":
                    raw_sh, ref_str = t_val
                    target_sh = sh if raw_sh is None else sheet_lookup.get(raw_sh.lower())
                    if target_sh is None:
                        reference_errors.append({
                            "sheet": sh,
                            "cell": coord,
                            "formula": formula,
                            "reference": f"{raw_sh}!{ref_str}",
                            "code": "#REF!",
                            "message": f"{cell_ref_label}: 区域引用了不存在的工作表 '{raw_sh}'",
                        })
                        has_ref_or_syntax_err = True
                        continue
                    a_s, b_s = ref_str.split(":", 1)
                    p1, p2 = _parse_cell_coord(a_s), _parse_cell_coord(b_s)
                    if (
                        not p1 or not p2
                        or not (1 <= p1[0] <= _MAX_EXCEL_COL and 1 <= p2[0] <= _MAX_EXCEL_COL)
                        or not (1 <= p1[1] <= _MAX_EXCEL_ROW and 1 <= p2[1] <= _MAX_EXCEL_ROW)
                    ):
                        reference_errors.append({
                            "sheet": sh,
                            "cell": coord,
                            "formula": formula,
                            "reference": ref_str,
                            "code": "#REF!",
                            "message": f"{cell_ref_label}: 区域坐标越界 '{ref_str}'",
                        })
                        has_ref_or_syntax_err = True
                        continue
                    c_lo, c_hi = min(p1[0], p2[0]), max(p1[0], p2[0])
                    r_lo, r_hi = min(p1[1], p2[1]), max(p1[1], p2[1])
                    # Fast bounding-box check against formula cells on target_sh
                    for fr, fc, _fcoord in formula_by_sheet.get(target_sh, ()):
                        if r_lo <= fr <= r_hi and c_lo <= fc <= c_hi:
                            deps[key].add((target_sh, fr, fc))

            # Quick trailing/dangling binary operator check
            if toks and toks[-1][0] == "OP":
                syntax_errors.append({
                    "sheet": sh,
                    "cell": coord,
                    "formula": formula,
                    "code": "#SYNTAX!",
                    "message": f"{cell_ref_label}: 公式以运算符 '{toks[-1][1]}' 结尾",
                })
                has_ref_or_syntax_err = True

            if not has_ref_or_syntax_err:
                parsed_tokens[key] = toks

        # 4. DFS Cycle Detection & Topological Ordering
        WHITE, GRAY, BLACK = 0, 1, 2
        color: dict[tuple[str, int, int], int] = {}
        cyclic_nodes: set[tuple[str, int, int]] = set()
        topo_order: list[tuple[str, int, int]] = []
        seen_cycles: set[tuple[str, ...]] = set()

        def _label(node: tuple[str, int, int]) -> str:
            return f"{node[0]}!{formula_cells[node][0]}"

        def _dfs(node: tuple[str, int, int], stack: list[tuple[str, int, int]]) -> None:
            color[node] = GRAY
            stack.append(node)
            for nb in sorted(deps.get(node, ())):
                if nb not in formula_cells:
                    continue
                st = color.get(nb, WHITE)
                if st == GRAY:
                    # Cycle found
                    c_start = stack.index(nb)
                    cycle_nodes = stack[c_start:] + [nb]
                    for cn in stack[c_start:]:
                        cyclic_nodes.add(cn)
                    cycle_labels = tuple(_label(x) for x in cycle_nodes)
                    if cycle_labels not in seen_cycles:
                        seen_cycles.add(cycle_labels)
                        circular_references.append({
                            "cycle": list(cycle_labels),
                            "message": "检测到循环引用：" + " -> ".join(cycle_labels),
                        })
                elif st == WHITE:
                    _dfs(nb, stack)
            stack.pop()
            color[node] = BLACK
            topo_order.append(node)

        for node in sorted(formula_cells.keys()):
            if color.get(node, WHITE) == WHITE:
                _dfs(node, [])

        # 5. Evaluate non-cyclic formulas in topological order
        computed_grid: dict[tuple[str, int, int], Any] = {}
        for k, v in raw_values.items():
            if k not in formula_cells:
                computed_grid[k] = v

        def _get_cell(sh: str, r: int, c: int) -> Any:
            return computed_grid.get((sh, r, c))

        def _get_range(sh: str, c1: int, r1: int, c2: int, r2: int) -> list[Any]:
            ws = wb[sh]
            eff_r2 = min(r2, max(r1, int(ws.max_row or 0)))
            eff_c2 = min(c2, max(c1, int(ws.max_column or 0)))
            # Keep empty cells within reasonable cap for COUNTA/COUNTBLANK while staying fast
            if (eff_r2 - r1 + 1) * (eff_c2 - c1 + 1) > 100000:
                return [
                    v for (ks, kr, kc), v in computed_grid.items()
                    if ks == sh and r1 <= kr <= r2 and c1 <= kc <= c2
                ]
            vals: list[Any] = []
            for rr in range(r1, eff_r2 + 1):
                for cc in range(c1, eff_c2 + 1):
                    vals.append(computed_grid.get((sh, rr, cc)))
            return vals

        def _get_range_2d(sh: str, c1: int, r1: int, c2: int, r2: int) -> list[list[Any]]:
            ws = wb[sh]
            eff_r2 = min(r2, max(r1, int(ws.max_row or 0)))
            eff_c2 = min(c2, max(c1, int(ws.max_column or 0)))
            grid: list[list[Any]] = []
            for rr in range(r1, eff_r2 + 1):
                grid.append([computed_grid.get((sh, rr, cc)) for cc in range(c1, eff_c2 + 1)])
            return grid

        evaluated_values: dict[str, Any] = {}
        evaluated_by_sheet: dict[str, dict[str, Any]] = {name: {} for name in sheet_names}

        for node in topo_order:
            if node in cyclic_nodes or node not in parsed_tokens:
                continue
            sh, r, c = node
            coord, formula = formula_cells[node]
            evaluator = _ExcelFormulaEvaluator(
                parsed_tokens[node],
                sh,
                sheet_lookup,
                _get_cell,
                _get_range,
                _get_range_2d,
            )
            try:
                val = evaluator.evaluate()
                # Normalize clean integer floats to cleaner display if exact, keep float/int JSON-safe
                if isinstance(val, float) and math.isnan(val):
                    raise _FormulaError("#NUM!", "计算结果为 NaN")
                if isinstance(val, float) and math.isinf(val):
                    raise _FormulaError("#DIV/0!", "计算结果溢出为无穷大")
                if isinstance(val, float) and val.is_integer() and abs(val) < 1e15:
                    clean_val: Any = int(val)
                elif isinstance(val, float):
                    clean_val = round(val, 10)
                else:
                    clean_val = val
                computed_grid[node] = clean_val
                evaluated_values[f"{sh}!{coord}"] = clean_val
                evaluated_by_sheet[sh][coord] = clean_val
            except _FormulaError as fe:
                if fe.code == "#UNSUPPORTED":
                    # Valid Excel syntax for an advanced function; don't mark workbook broken
                    evaluated_values[f"{sh}!{coord}"] = None
                    continue
                computed_grid[node] = fe.code
                evaluated_values[f"{sh}!{coord}"] = fe.code
                evaluated_by_sheet[sh][coord] = fe.code
                if fe.code == "#SYNTAX!":
                    syntax_errors.append({
                        "sheet": sh,
                        "cell": coord,
                        "formula": formula,
                        "code": fe.code,
                        "message": f"{sh}!{coord}: {fe.message}",
                    })
                else:
                    evaluation_errors.append({
                        "sheet": sh,
                        "cell": coord,
                        "formula": formula,
                        "code": fe.code,
                        "message": f"{sh}!{coord}: {fe.message}",
                    })

        all_errors: list[dict[str, Any]] = [
            *syntax_errors,
            *reference_errors,
            *circular_references,
            *error_cells,
            *evaluation_errors,
            *row_count_mismatches,
        ]
        ok = len(all_errors) == 0
        return {
            "ok": ok,
            "valid": ok,
            "recalc_engine": "python-evaluator",
            "libreoffice_available": bool(soffice),
            "sheets": sheet_names,
            "row_counts": row_counts,
            "formula_count": len(formula_cells),
            "evaluated_values": evaluated_values,
            "evaluated_by_sheet": evaluated_by_sheet,
            "syntax_errors": syntax_errors,
            "reference_errors": reference_errors,
            "circular_references": circular_references,
            "error_cells": error_cells,
            "evaluation_errors": evaluation_errors,
            "row_count_mismatches": row_count_mismatches,
            "errors": all_errors,
        }
    finally:
        wb.close()


def _build_openpyxl_chart(
    ws,
    chart_spec: dict[str, Any],
    *,
    header_row_idx: int,
    data_start_row: int,
    data_end_row: int,
    num_headers: int,
    default_title: str = "",
):
    """Build an openpyxl chart supporting bar, line, pie, scatter, and area with axis titles & legend."""
    from openpyxl.chart import AreaChart, BarChart, LineChart, PieChart, Reference, ScatterChart, Series

    raw_type = str(chart_spec.get("type") or chart_spec.get("kind") or "bar").strip().lower()
    chart_cls_map = {
        "bar": BarChart,
        "line": LineChart,
        "pie": PieChart,
        "scatter": ScatterChart,
        "area": AreaChart,
    }
    chart_cls = chart_cls_map.get(raw_type)
    category = chart_spec.get("category", 1)
    values = chart_spec.get("values", [2])
    if (
        not chart_cls
        or not isinstance(values, list)
        or not values
        or len(values) > 32
        or any(type(c) is not int or not 1 <= c <= num_headers for c in [category, *values])
        or category in values
        or len(set(values)) != len(values)
    ):
        raise ValueError("图表类型或数据列无效，列号从 1 开始（支持 bar/line/pie/scatter/area）")

    chart = chart_cls()
    chart.title = str(chart_spec.get("title") or default_title or ws.title)

    if raw_type == "scatter":
        xvalues = Reference(ws, min_col=category, min_row=data_start_row, max_row=data_end_row)
        for col in values:
            yvalues = Reference(ws, min_col=col, min_row=header_row_idx, max_row=data_end_row)
            series = Series(yvalues, xvalues, title_from_data=True)
            chart.series.append(series)
    else:
        for col in values:
            chart.add_data(
                Reference(ws, min_col=col, min_row=header_row_idx, max_row=data_end_row),
                titles_from_data=True,
            )
        chart.set_categories(
            Reference(ws, min_col=category, min_row=data_start_row, max_row=data_end_row)
        )

    # Axis titles (supported on bar, line, scatter, area; pie has no axes)
    if raw_type != "pie":
        if chart_spec.get("x_title") and hasattr(chart, "x_axis"):
            chart.x_axis.title = str(chart_spec["x_title"])
        if chart_spec.get("y_title") and hasattr(chart, "y_axis"):
            chart.y_axis.title = str(chart_spec["y_title"])

    # Legend configuration
    legend_opt = chart_spec.get("legend", True)
    if legend_opt is False:
        chart.legend = None
    elif isinstance(legend_opt, str) and legend_opt.lower() in {"r", "l", "t", "b", "tr"}:
        if chart.legend is not None:
            chart.legend.position = legend_opt.lower()

    return chart


def analyze_excel(
    path: str,
    *,
    sheet: str | None = None,
    expected_rows: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Analyze an Excel (.xlsx) workbook: sheet summaries, column stats, formula audit & computed values."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    from ccode.office_suite import resolve_input_path

    src = resolve_input_path(path)
    audit = validate_and_evaluate_workbook(src, expected_rows=expected_rows)
    eval_by_sheet = audit.get("evaluated_by_sheet") or {}

    wb = load_workbook(str(src), data_only=False)
    try:
        target_sheets = [wb[sheet]] if (sheet and sheet in wb.sheetnames) else list(wb.worksheets)
        if sheet and sheet not in wb.sheetnames:
            raise ValueError(f"找不到工作表：{sheet}")

        sheet_summaries: list[dict[str, Any]] = []
        for ws in target_sheets:
            max_r = int(ws.max_row or 0)
            max_c = int(ws.max_column or 0)
            sh_eval = eval_by_sheet.get(ws.title) or {}

            # Detect header row (skip optional merged single-cell title on row 1)
            header_row = 1
            if max_r >= 2:
                r1_non_empty = sum(1 for c in range(1, max_c + 1) if ws.cell(1, c).value is not None)
                r2_non_empty = sum(1 for c in range(1, max_c + 1) if ws.cell(2, c).value is not None)
                if r1_non_empty == 1 and r2_non_empty >= 2:
                    header_row = 2

            headers = [
                str(ws.cell(header_row, c).value or f"Col{get_column_letter(c)}")
                for c in range(1, max_c + 1)
            ] if max_r >= header_row else []

            col_stats: list[dict[str, Any]] = []
            data_start = header_row + 1 if max_r > header_row else 1
            data_row_count = max(0, max_r - header_row) if max_r >= header_row else 0
            sh_formula_count = 0

            for c in range(1, max_c + 1):
                col_letter = get_column_letter(c)
                hdr = headers[c - 1] if c - 1 < len(headers) else f"Col{col_letter}"
                non_null = 0
                nulls = 0
                nums: list[float] = []
                samples: list[Any] = []
                for r in range(data_start, max_r + 1):
                    cell = ws.cell(r, c)
                    raw_v = cell.value
                    if isinstance(raw_v, str) and raw_v.startswith("="):
                        sh_formula_count += 1
                        val = sh_eval.get(cell.coordinate, raw_v)
                    else:
                        val = raw_v
                    if val is None or val == "":
                        nulls += 1
                    else:
                        non_null += 1
                        if len(samples) < 5:
                            samples.append(val)
                        if isinstance(val, (int, float)) and not isinstance(val, bool):
                            nums.append(float(val))
                stat: dict[str, Any] = {
                    "column": col_letter,
                    "header": hdr,
                    "count": data_row_count,
                    "non_null": non_null,
                    "nulls": nulls,
                    "numeric_count": len(nums),
                    "sum": round(sum(nums), 6) if nums else None,
                    "avg": round(sum(nums) / len(nums), 6) if nums else None,
                    "min": min(nums) if nums else None,
                    "max": max(nums) if nums else None,
                    "sample_values": samples,
                }
                col_stats.append(stat)

            sheet_summaries.append({
                "name": ws.title,
                "max_row": max_r,
                "max_column": max_c,
                "header_row": header_row,
                "headers": headers,
                "data_rows": data_row_count,
                "formula_count": sh_formula_count,
                "charts_count": len(getattr(ws, "_charts", [])),
                "columns": col_stats,
            })

        return {
            "path": str(src),
            "size": src.stat().st_size,
            "size_human": _fmt_size(src.stat().st_size),
            "sheet_count": len(wb.sheetnames),
            "sheet_names": list(wb.sheetnames),
            "sheets": sheet_summaries,
            "formula_audit": audit,
            "evaluated_values": audit["evaluated_values"],
        }
    finally:
        wb.close()


def _snapshot_workbook_lines(wb) -> tuple[dict[str, Any], list[str]]:
    summary: dict[str, Any] = {"sheets": {}}
    lines: list[str] = []
    for ws in wb.worksheets:
        max_r = int(ws.max_row or 0)
        max_c = int(ws.max_column or 0)
        summary["sheets"][ws.title] = {
            "rows": max_r,
            "columns": max_c,
            "charts": len(getattr(ws, "_charts", [])),
        }
        lines.append(f"[{ws.title}] (rows={max_r}, cols={max_c}, charts={len(getattr(ws, '_charts', []))})")
        for r in range(1, min(max_r, 200) + 1):
            vals = ["" if ws.cell(r, c).value is None else str(ws.cell(r, c).value) for c in range(1, min(max_c, 32) + 1)]
            if any(vals):
                lines.append(f"  R{r}: " + " | ".join(vals))
    return summary, lines


def edit_excel(
    path: str,
    *,
    operations: list[dict[str, Any]],
    output_path: str | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
    expected_rows: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Non-destructively edit an existing Excel (.xlsx) workbook without touching unmodified sheets.

    Supported operations:
      - ``set_cells``: update specific cells (``sheet``, ``cells: {"B2": 42}`` or ``cell`` + ``value``)
      - ``append_rows``: append rows to a sheet (``sheet``, ``rows: [[...]]``)
      - ``add_formulas``: write formulas (``sheet``, ``formulas: {"C5": "=SUM(C2:C4)"}``)
      - ``filter_rows``: filter data rows (``sheet``, ``column``, ``equals``/``contains``/``gt``/``lt``/``gte``/``lte``/``not_equals``, ``mode: "keep"|"delete"|"auto_filter"``)
      - ``add_chart``: add chart (``sheet``, ``chart: {type: bar|line|pie|scatter|area, title, x_title, y_title, legend, category, values, position}``)
      - ``add_sheet``: add a new sheet without disturbing existing ones
      - ``rename_sheet``: rename an existing sheet
    """
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    from ccode.office_suite import resolve_input_path

    src = resolve_input_path(path)
    orig_sha = _sha256_file(src)
    dst = safe_copy_output_path(
        src,
        output_path,
        ".xlsx",
        overwrite=overwrite,
        create_parent=not dry_run,
    )

    wb = load_workbook(str(src))
    try:
        before_summary, before_lines = _snapshot_workbook_lines(wb)
        changes: list[dict[str, Any]] = []
        applied = 0

        def _get_ws(sh_name: str | None):
            if not sh_name:
                return wb.active
            if sh_name in wb.sheetnames:
                return wb[sh_name]
            raise ValueError(f"找不到工作表：{sh_name}")

        for op in operations or []:
            if not isinstance(op, dict):
                continue
            kind = str(op.get("op") or op.get("operation") or op.get("type") or "").strip().lower()

            if kind == "set_cells":
                ws = _get_ws(op.get("sheet"))
                cells_map = dict(op.get("cells") or {})
                if op.get("cell") is not None:
                    cells_map[str(op["cell"])] = op.get("value")
                for coord, val in cells_map.items():
                    coord_u = str(coord).strip().upper()
                    old_v = ws[coord_u].value
                    ws[coord_u] = val
                    changes.append({"op": "set_cells", "sheet": ws.title, "cell": coord_u, "before": old_v, "after": val})
                    applied += 1

            elif kind == "append_rows":
                sh_name = op.get("sheet")
                if sh_name and sh_name not in wb.sheetnames and op.get("create_if_missing"):
                    ws = wb.create_sheet(title=str(sh_name)[:31])
                else:
                    ws = _get_ws(sh_name)
                rows_to_add = list(op.get("rows") or [])
                for row in rows_to_add:
                    row_vals = list(row) if isinstance(row, (list, tuple)) else [row]
                    ws.append(row_vals)
                    changes.append({"op": "append_rows", "sheet": ws.title, "row": ws.max_row, "values": row_vals})
                    applied += 1

            elif kind == "add_formulas":
                ws = _get_ws(op.get("sheet"))
                fmap = dict(op.get("formulas") or {})
                if op.get("cell") and op.get("formula"):
                    fmap[str(op["cell"])] = str(op["formula"])
                for coord, expr in fmap.items():
                    coord_u = str(coord).strip().upper()
                    f_str = str(expr).strip()
                    if not f_str.startswith("="):
                        f_str = "=" + f_str
                    old_v = ws[coord_u].value
                    ws[coord_u] = f_str
                    changes.append({"op": "add_formulas", "sheet": ws.title, "cell": coord_u, "before": old_v, "after": f_str})
                    applied += 1

            elif kind == "filter_rows":
                ws = _get_ws(op.get("sheet"))
                header_row = int(op.get("header_row") or 1)
                max_r = int(ws.max_row or 0)
                max_c = int(ws.max_column or 0)
                mode = str(op.get("mode") or "keep").strip().lower()
                if mode == "auto_filter":
                    ref = f"A{header_row}:{get_column_letter(max(1, max_c))}{max(header_row, max_r)}"
                    ws.auto_filter.ref = ref
                    changes.append({"op": "filter_rows", "sheet": ws.title, "mode": "auto_filter", "ref": ref})
                    applied += 1
                    continue

                # Resolve column index (1-based int, column letter, or header name)
                col_spec = op.get("column")
                col_idx: int | None = None
                if isinstance(col_spec, int):
                    col_idx = col_spec
                elif isinstance(col_spec, str):
                    # Match header text first
                    for c_i in range(1, max_c + 1):
                        if str(ws.cell(header_row, c_i).value or "").strip() == col_spec.strip():
                            col_idx = c_i
                            break
                    if col_idx is None and re.fullmatch(r"[A-Za-z]{1,3}", col_spec.strip()):
                        col_idx = _col_letters_to_num(col_spec.strip())
                if not col_idx or not (1 <= col_idx <= max_c):
                    raise ValueError(f"filter_rows 找不到指定列：{col_spec}")

                def _row_matches(val: Any) -> bool:
                    if "equals" in op:
                        return str(val) == str(op["equals"]) or (
                            isinstance(val, (int, float)) and isinstance(op["equals"], (int, float)) and float(val) == float(op["equals"])
                        )
                    if "not_equals" in op:
                        return str(val) != str(op["not_equals"])
                    if "contains" in op:
                        return str(op["contains"]).lower() in ("" if val is None else str(val)).lower()
                    try:
                        num = float(val)
                    except (TypeError, ValueError):
                        return False
                    if "gt" in op:
                        return num > float(op["gt"])
                    if "gte" in op:
                        return num >= float(op["gte"])
                    if "lt" in op:
                        return num < float(op["lt"])
                    if "lte" in op:
                        return num <= float(op["lte"])
                    return True

                rows_to_delete: list[int] = []
                for r_i in range(header_row + 1, max_r + 1):
                    matched = _row_matches(ws.cell(r_i, col_idx).value)
                    should_delete = (not matched) if mode == "keep" else matched
                    if should_delete:
                        rows_to_delete.append(r_i)
                for r_i in reversed(rows_to_delete):
                    ws.delete_rows(r_i, 1)
                changes.append({
                    "op": "filter_rows",
                    "sheet": ws.title,
                    "mode": mode,
                    "column": col_spec,
                    "deleted_rows": len(rows_to_delete),
                    "remaining_rows": ws.max_row,
                })
                applied += 1

            elif kind == "add_chart":
                ws = _get_ws(op.get("sheet"))
                spec = op.get("chart") if isinstance(op.get("chart"), dict) else dict(op)
                max_r = int(ws.max_row or 0)
                max_c = int(ws.max_column or 0)
                header_row = int(spec.get("header_row") or 1)
                if "header_row" not in spec and max_r >= 2:
                    r1_cnt = sum(1 for c in range(1, max_c + 1) if ws.cell(1, c).value is not None)
                    r2_cnt = sum(1 for c in range(1, max_c + 1) if ws.cell(2, c).value is not None)
                    if r1_cnt == 1 and r2_cnt >= 2:
                        header_row = 2
                data_start = int(spec.get("start_row") or (header_row + 1))
                data_end = int(spec.get("end_row") or max_r)
                chart = _build_openpyxl_chart(
                    ws,
                    spec,
                    header_row_idx=header_row,
                    data_start_row=data_start,
                    data_end_row=data_end,
                    num_headers=max_c,
                    default_title=ws.title,
                )
                pos = str(spec.get("position") or f"A{data_end + 2}")
                ws.add_chart(chart, pos)
                changes.append({
                    "op": "add_chart",
                    "sheet": ws.title,
                    "chart_type": str(spec.get("type") or "bar"),
                    "title": str(spec.get("title") or ws.title),
                    "position": pos,
                })
                applied += 1

            elif kind == "add_sheet":
                raw_name = str(op.get("name") or f"Sheet{len(wb.sheetnames) + 1}").strip()
                safe_name = re.sub(r"[:\\/?*\[\]]", "_", raw_name)[:31]
                if safe_name in wb.sheetnames:
                    raise ValueError(f"工作表已存在：{safe_name}")
                ws = wb.create_sheet(title=safe_name)
                if op.get("headers"):
                    ws.append(list(op["headers"]))
                for row in op.get("rows") or []:
                    ws.append(list(row) if isinstance(row, (list, tuple)) else [row])
                changes.append({"op": "add_sheet", "sheet": safe_name, "rows": ws.max_row})
                applied += 1

            elif kind == "rename_sheet":
                ws = _get_ws(op.get("sheet"))
                old_name = ws.title
                new_name = re.sub(r"[:\\/?*\[\]]", "_", str(op.get("new_name") or "").strip())[:31]
                if not new_name:
                    raise ValueError("rename_sheet 需要提供 new_name")
                ws.title = new_name
                changes.append({"op": "rename_sheet", "before": old_name, "after": new_name})
                applied += 1

        after_summary, after_lines = _snapshot_workbook_lines(wb)

        if dry_run:
            return {
                "dry_run": True,
                "format": ".xlsx",
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "applied_operations": applied,
                "before_summary": before_summary,
                "after_summary": after_summary,
                "changes": changes,
                "unified_diff": _build_unified_diff(before_lines, after_lines, fromfile=src.name, tofile=dst.name),
            }

        expected_map = {ws.title: int(ws.max_row or 0) for ws in wb.worksheets}
        if expected_rows:
            expected_map.update(expected_rows)

        audit_holder: dict[str, Any] = {}

        def _extra_check(staged: Path) -> None:
            audit = validate_and_evaluate_workbook(staged, expected_rows=expected_map)
            audit_holder["audit"] = audit
            if audit["row_count_mismatches"]:
                raise ValueError("; ".join(m["message"] for m in audit["row_count_mismatches"]))

        reopen = _publish_verified(dst, lambda s: wb.save(str(s)), extra_verify=_extra_check)
        audit = audit_holder["audit"]
        size = dst.stat().st_size
        return {
            "path": str(dst),
            "source_path": str(src),
            "size": size,
            "size_human": _fmt_size(size),
            "sheets": list(wb.sheetnames),
            "applied_operations": applied,
            "changes": changes,
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
            "verification": audit,
            "formula_audit": audit,
        }
    finally:
        wb.close()


# ─── 3. Batch OCR (Multi-Page PDF & Multi-File Image/PDF + Export) ────────────

_OCR_SUPPORTED_EXTS = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"})


def _find_tesseract_exe() -> str | None:
    exe = shutil.which("tesseract")
    if not exe and sys.platform == "darwin":
        exe = next(
            (p for p in ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract") if Path(p).is_file()),
            None,
        )
    return exe


def _invoke_ocr_fn(ocr_fn: Callable[..., Any], img_bytes: bytes, *, lang: str, page: int, path: Path) -> str:
    sig = inspect.signature(ocr_fn)
    params = list(sig.parameters.values())
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params)
    kwargs: dict[str, Any] = {}
    for k, v in (("lang", lang), ("page", page), ("path", str(path))):
        if has_var_kw or k in sig.parameters:
            kwargs[k] = v
    res = ocr_fn(img_bytes, **kwargs)
    return str(res or "").strip()


def batch_ocr(
    paths: list[str],
    *,
    pages: str | list[int] = "all",
    lang: str = "chi_sim+eng",
    output_format: str = "json",
    output_path: str | None = None,
    overwrite: bool = False,
    ocr_fn: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run batch OCR across multiple images and/or multi-page PDFs with optional TXT/DOCX/PDF export.

    Uses ``ocr_fn`` when injected (for deterministic offline testing), otherwise uses local
    Tesseract when installed, and otherwise explicitly falls back to PyMuPDF embedded text
    for PDFs (marking ``source: "embedded_text"``) or ``source: "unavailable"`` when no text
    can be recovered — NEVER fabricating OCR output.
    """
    from ccode.office_suite import _parse_page_spec, create_pdf, create_word, resolve_input_path

    if not paths or not isinstance(paths, list):
        raise ValueError("请至少提供 1 个待识别文件路径 (paths)")

    resolved_paths = [resolve_input_path(str(p)) for p in paths]
    exe = None if ocr_fn is not None else _find_tesseract_exe()
    installed_langs: set[str] = set()
    active_lang = lang
    if exe:
        try:
            proc = subprocess.run(
                [exe, "--list-langs"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=10,
            )
            if proc.returncode == 0:
                installed_langs = {ln.strip() for ln in proc.stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()}
                req_langs = [x.strip() for x in lang.split("+") if x.strip()]
                usable = [x for x in req_langs if x in installed_langs]
                if not usable:
                    usable = [x for x in ("chi_sim", "chi_tra", "eng") if x in installed_langs]
                if usable:
                    active_lang = "+".join(usable)
                else:
                    exe = None
        except Exception:
            exe = None

    def _run_tesseract(img_bytes: bytes) -> str:
        proc = subprocess.run(
            [exe, "stdin", "stdout", "-l", active_lang],
            input=img_bytes,
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=45,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", errors="replace").strip() or "Tesseract OCR failed")
        return proc.stdout.decode("utf-8", errors="replace").strip()

    items: list[dict[str, Any]] = []
    file_summaries: list[dict[str, Any]] = []
    source_counts: Counter[str] = Counter()

    for rpath in resolved_paths:
        ext = rpath.suffix.lower()
        if ext not in _OCR_SUPPORTED_EXTS:
            raise ValueError(f"批量 OCR 不支持的文件格式：{ext}（{rpath.name}）")

        file_items: list[dict[str, Any]] = []
        if ext == ".pdf":
            import pymupdf
            with pymupdf.open(str(rpath)) as doc:
                total_pages = len(doc)
                indices = _parse_page_spec(pages, total_pages)
                for p_idx in indices:
                    pg = doc[p_idx]
                    page_num = p_idx + 1
                    scale = min(3.0, 2400.0 / max(1.0, pg.rect.width, pg.rect.height))
                    img_bytes = pg.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY).tobytes("png")
                    text = ""
                    source = "unavailable"
                    note = ""
                    if ocr_fn is not None:
                        text = _invoke_ocr_fn(ocr_fn, img_bytes, lang=lang, page=page_num, path=rpath)
                        source = "ocr"
                    elif exe is not None:
                        try:
                            text = _run_tesseract(img_bytes)
                            source = "ocr"
                        except Exception as exc:
                            embedded = (pg.get_text(sort=True) or "").strip()
                            if embedded:
                                text = embedded
                                source = "embedded_text"
                                note = f"Tesseract 执行失败（{exc}），已回退为 PDF 内嵌文本层"
                            else:
                                source = "unavailable"
                                note = f"Tesseract 执行失败（{exc}），且该页无内嵌文本层，未伪造结果"
                    else:
                        embedded = (pg.get_text(sort=True) or "").strip()
                        if embedded:
                            text = embedded
                            source = "embedded_text"
                            note = "本机未安装 Tesseract OCR，已回退提取 PDF 内嵌文本层"
                        else:
                            source = "unavailable"
                            note = "本机未安装 Tesseract OCR 且该页无内嵌文本层，未伪造识别文本"

                    source_counts[source] += 1
                    rec = {
                        "file": rpath.name,
                        "path": str(rpath),
                        "page": page_num,
                        "total_pages": total_pages,
                        "location": f"p.{page_num}",
                        "source": source,
                        "text": text,
                        "chars": len(text),
                        "note": note,
                    }
                    items.append(rec)
                    file_items.append(rec)
        else:
            from PIL import Image, ImageOps
            with Image.open(str(rpath)) as img:
                img.thumbnail((2800, 2800))
                buf = io.BytesIO()
                ImageOps.exif_transpose(img).convert("L").save(buf, "PNG")
                img_bytes = buf.getvalue()
            text = ""
            source = "unavailable"
            note = ""
            if ocr_fn is not None:
                text = _invoke_ocr_fn(ocr_fn, img_bytes, lang=lang, page=1, path=rpath)
                source = "ocr"
            elif exe is not None:
                try:
                    text = _run_tesseract(img_bytes)
                    source = "ocr"
                except Exception as exc:
                    source = "unavailable"
                    note = f"Tesseract 执行失败（{exc}），未伪造识别文本"
            else:
                source = "unavailable"
                note = "本机未安装 Tesseract OCR，无法识别纯图片，未伪造识别文本"
            source_counts[source] += 1
            rec = {
                "file": rpath.name,
                "path": str(rpath),
                "page": 1,
                "total_pages": 1,
                "location": "image",
                "source": source,
                "text": text,
                "chars": len(text),
                "note": note,
            }
            items.append(rec)
            file_items.append(rec)

        file_summaries.append({
            "file": rpath.name,
            "path": str(rpath),
            "pages_processed": len(file_items),
            "total_chars": sum(x["chars"] for x in file_items),
            "sources": sorted({x["source"] for x in file_items}),
        })

    # Combine with explicit file + page provenance headers
    blocks: list[str] = []
    for it in items:
        header = f"=== {it['file']} · 第 {it['page']} 页 [{it['source']}] ==="
        body = it["text"] if it["text"] else f"（{it['note'] or '无识别内容'}）"
        blocks.append(f"{header}\n{body}")
    combined_text = "\n\n".join(blocks)

    out_fmt = str(output_format or "json").strip().lower().lstrip(".")
    if output_path and out_fmt == "json":
        sfx = Path(output_path).suffix.lower().lstrip(".")
        if sfx in {"txt", "docx", "pdf"}:
            out_fmt = sfx

    result: dict[str, Any] = {
        "total_files": len(resolved_paths),
        "total_pages_processed": len(items),
        "lang": active_lang,
        "tesseract_available": bool(exe),
        "sources_summary": dict(source_counts),
        "files": file_summaries,
        "items": items,
        "combined_text": combined_text,
        "output_format": out_fmt,
    }

    if out_fmt in {"txt", "docx", "pdf"}:
        default_ext = f".{out_fmt}"
        base_stem = f"{resolved_paths[0].stem}_ocr"
        default_target = output_path if output_path else str(resolved_paths[0].parent / f"{base_stem}{default_ext}")
        dst = safe_copy_output_path(resolved_paths[0], default_target, default_ext, overwrite=overwrite, suffix_tag="_ocr")
        if out_fmt == "txt":
            reopen = _publish_verified(
                dst,
                lambda s: Path(s).write_bytes(combined_text.encode("utf-8")),
                encoding="utf-8",
            )
        elif out_fmt == "docx":
            md_sections = [
                {
                    "heading": f"{it['file']} · 第 {it['page']} 页（来源：{it['source']}）",
                    "level": 2,
                    "paragraphs": [it["text"] or f"（{it['note'] or '无识别内容'}）"],
                }
                for it in items
            ]
            create_word(str(dst), title="批量 OCR 识别结果", sections=md_sections, overwrite=True)
            reopen = _verify_reopen(dst)
        else:  # searchable pdf
            md_sections = [
                {
                    "heading": f"{it['file']} · 第 {it['page']} 页（来源：{it['source']}）",
                    "level": 2,
                    "paragraphs": [it["text"] or f"（{it['note'] or '无识别内容'}）"],
                }
                for it in items
            ]
            create_pdf(str(dst), title="批量 OCR 可检索文档", sections=md_sections, overwrite=True)
            reopen = _verify_reopen(dst)

        result["output_path"] = str(dst)
        result["path"] = str(dst)
        result["size"] = dst.stat().st_size
        result["size_human"] = _fmt_size(dst.stat().st_size)
        result["original_preserved"] = dst not in resolved_paths
        result["reopen_verified"] = reopen["verified"]

    return result


# ─── 4. PowerPoint (.pptx) Page-Level Editing ─────────────────────────────────

def _snapshot_ppt_lines(prs) -> tuple[dict[str, Any], list[str]]:
    slides_info: list[dict[str, Any]] = []
    lines: list[str] = []
    for idx, slide in enumerate(prs.slides, 1):
        texts: list[str] = []
        table_count = 0
        for shape in slide.shapes:
            if shape.has_table:
                table_count += 1
                for row in shape.table.rows:
                    texts.append(" | ".join(c.text.strip() for c in row.cells))
            elif shape.has_text_frame and shape.text.strip():
                texts.append(shape.text.strip())
        notes = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        title_preview = texts[0].splitlines()[0][:80] if texts else ""
        slides_info.append({
            "slide": idx,
            "title": title_preview,
            "text_blocks": len(texts),
            "tables": table_count,
            "has_notes": bool(notes),
        })
        lines.append(f"=== Slide {idx}: {title_preview} ===")
        for t in texts:
            for ln in t.splitlines():
                lines.append("  " + ln)
        if notes:
            lines.append(f"  [Notes] {notes}")
    return {"slide_count": len(prs.slides), "slides": slides_info}, lines


def _move_slide_in_prs(prs, from_index: int, to_index: int) -> None:
    sldIdLst = prs.slides._sldIdLst
    elems = list(sldIdLst)
    elem = elems[from_index]
    sldIdLst.remove(elem)
    to_index = max(0, min(to_index, len(sldIdLst)))
    sldIdLst.insert(to_index, elem)


def _delete_slide_in_prs(prs, index: int) -> None:
    if len(prs.slides) <= 1:
        raise ValueError("演示文稿至少需保留 1 页幻灯片，无法删除最后一页")
    sldIdLst = prs.slides._sldIdLst
    sldId = sldIdLst[index]
    rId = sldId.rId
    prs.part.drop_rel(rId)
    sldIdLst.remove(sldId)


def _find_title_shape(slide):
    if slide.shapes.title is not None:
        return slide.shapes.title
    candidates = [
        sh for sh in slide.shapes
        if sh.has_text_frame and not sh.has_table and sh.text.strip()
    ]
    if not candidates:
        return None
    # Top-most text box (exclude bottom-right slide number footer)
    candidates.sort(key=lambda s: (s.top, s.left))
    return candidates[0]


def _find_body_shape(slide, title_shape):
    for ph in slide.placeholders:
        if ph != title_shape and ph.has_text_frame:
            return ph
    candidates = [
        sh for sh in slide.shapes
        if sh != title_shape and sh.has_text_frame and not sh.has_table
        and not (sh.top > 6000000 and sh.width < 1500000)  # ignore tiny footer slide number
    ]
    if not candidates:
        return None
    # Largest area text box
    candidates.sort(key=lambda s: -(s.width * s.height))
    return candidates[0]


def _set_shape_text_preserve_style(shape, new_text: str) -> None:
    tf = shape.text_frame
    if not tf.paragraphs:
        tf.text = new_text
        return
    p0 = tf.paragraphs[0]
    if p0.runs:
        p0.runs[0].text = new_text
        for extra_r in p0.runs[1:]:
            extra_r.text = ""
    else:
        p0.text = new_text
    # Remove extra paragraphs cleanly
    for extra_p in list(tf.paragraphs[1:]):
        extra_p._p.getparent().remove(extra_p._p)


def edit_ppt(
    path: str,
    *,
    operations: list[dict[str, Any]],
    output_path: str | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Perform page-level editing on an existing PowerPoint (.pptx) presentation.

    Supported operations:
      - ``add_slide`` (title, bullets, notes, table, index/position)
      - ``delete_slide`` (slide 1-based or index 0-based)
      - ``duplicate_slide`` (slide 1-based or index 0-based, insert_at)
      - ``reorder_slides`` (order: list of 1-based slide numbers)
      - ``update_title`` (slide, title)
      - ``update_bullets`` (slide, bullets)
      - ``replace_text`` (old_text, new_text, optional slide; run-preserving!)
      - ``set_notes`` (slide, notes)
      - ``add_table`` (slide, headers, rows)
    """
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt
    from ccode.office_suite import _default_cjk_font_name, resolve_input_path

    src = resolve_input_path(path)
    orig_sha = _sha256_file(src)
    dst = safe_copy_output_path(
        src,
        output_path,
        ".pptx",
        overwrite=overwrite,
        create_parent=not dry_run,
    )
    font_name = _default_cjk_font_name()
    prs = Presentation(str(src))
    before_summary, before_lines = _snapshot_ppt_lines(prs)
    changes: list[dict[str, Any]] = []
    applied = 0

    def _resolve_slide_idx(op: dict[str, Any]) -> int:
        if op.get("slide") is not None:
            idx = int(op["slide"]) - 1
        elif op.get("slide_index") is not None:
            idx = int(op["slide_index"])
        elif op.get("index") is not None:
            idx = int(op["index"])
        else:
            raise ValueError("缺少幻灯片页码 (slide)")
        if not (0 <= idx < len(prs.slides)):
            raise ValueError(f"幻灯片页码超出范围：{idx + 1}（共 {len(prs.slides)} 页）")
        return idx

    def _add_styled_table(slide, headers: list[str], rows: list[list[str]], *, left_in=0.8, top_in=1.6, width_in=11.5) -> None:
        cols = max(len(headers), max((len(r) for r in rows), default=0))
        n_rows = (1 if headers else 0) + len(rows)
        if cols <= 0 or n_rows <= 0:
            return
        tbl_h = min(5.0, 0.46 * n_rows + 0.2)
        shape = slide.shapes.add_table(n_rows, cols, Inches(left_in), Inches(top_in), Inches(width_in), Inches(tbl_h))
        tbl = shape.table
        off = 0
        if headers:
            for ci, hv in enumerate(headers):
                cell = tbl.cell(0, ci)
                cell.text = str(hv)
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor(37, 99, 235)
                for p in cell.text_frame.paragraphs:
                    p.alignment = PP_ALIGN.CENTER
                    for r in p.runs:
                        r.font.name = font_name
                        r.font.size = Pt(13)
                        r.font.bold = True
                        r.font.color.rgb = RGBColor(255, 255, 255)
            off = 1
        for ri, row in enumerate(rows):
            for ci in range(cols):
                cell = tbl.cell(off + ri, ci)
                cell.text = str(row[ci]) if ci < len(row) else ""
                for p in cell.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.name = font_name
                        r.font.size = Pt(12)
                        r.font.color.rgb = RGBColor(30, 41, 59)

    for op in operations or []:
        if not isinstance(op, dict):
            continue
        kind = str(op.get("op") or op.get("operation") or op.get("type") or "").strip().lower()

        if kind == "add_slide":
            blank_layout = prs.slide_layouts[6] if len(prs.slide_layouts) > 6 else prs.slide_layouts[-1]
            sl = prs.slides.add_slide(blank_layout)
            title_txt = str(op.get("title") or "").strip()
            if title_txt:
                htb = sl.shapes.add_textbox(Inches(0.8), Inches(0.45), Inches(11.5), Inches(0.85))
                htb.text_frame.word_wrap = True
                r = htb.text_frame.paragraphs[0].add_run()
                r.text = title_txt
                r.font.name = font_name
                r.font.size = Pt(26)
                r.font.bold = True
                r.font.color.rgb = RGBColor(30, 41, 59)
            bullets = list(op.get("bullets") or [])
            if bullets:
                box = sl.shapes.add_textbox(Inches(0.85), Inches(1.55), Inches(11.5), Inches(5.0))
                tf = box.text_frame
                tf.word_wrap = True
                for b_i, item in enumerate(bullets):
                    p = tf.paragraphs[0] if b_i == 0 else tf.add_paragraph()
                    p.space_after = Pt(10)
                    r = p.add_run()
                    r.text = f"•  {item}"
                    r.font.name = font_name
                    r.font.size = Pt(16)
                    r.font.color.rgb = RGBColor(30, 41, 59)
            tbl = op.get("table")
            if isinstance(tbl, dict):
                _add_styled_table(
                    sl,
                    [str(x) for x in (tbl.get("headers") or [])],
                    [[str(c) for c in rw] for rw in (tbl.get("rows") or [])],
                    top_in=3.4 if bullets else 1.6,
                )
            if op.get("notes"):
                sl.notes_slide.notes_text_frame.text = str(op["notes"])
            target_pos = None
            if op.get("position") is not None:
                target_pos = max(0, min(int(op["position"]) - 1, len(prs.slides) - 1))
            elif op.get("index") is not None:
                target_pos = max(0, min(int(op["index"]), len(prs.slides) - 1))
            if target_pos is not None and target_pos < len(prs.slides) - 1:
                _move_slide_in_prs(prs, len(prs.slides) - 1, target_pos)
                final_slide_no = target_pos + 1
            else:
                final_slide_no = len(prs.slides)
            changes.append({"op": "add_slide", "slide": final_slide_no, "title": title_txt})
            applied += 1

        elif kind == "delete_slide":
            idx = _resolve_slide_idx(op)
            _delete_slide_in_prs(prs, idx)
            changes.append({"op": "delete_slide", "deleted_slide": idx + 1})
            applied += 1

        elif kind == "duplicate_slide":
            idx = _resolve_slide_idx(op)
            src_sl = prs.slides[idx]
            new_sl = prs.slides.add_slide(src_sl.slide_layout)
            # Clear default placeholder shapes on blank/duplicated slide before copying
            for sh in list(new_sl.shapes):
                sp = sh._element
                sp.getparent().remove(sp)
            # Copy background if explicitly set
            if src_sl.background.fill.type is not None:
                try:
                    bg_el = src_sl._element.cSld.find("{http://schemas.openxmlformats.org/presentationml/2006/main}bg")
                    if bg_el is not None:
                        existing_bg = new_sl._element.cSld.find("{http://schemas.openxmlformats.org/presentationml/2006/main}bg")
                        if existing_bg is not None:
                            new_sl._element.cSld.remove(existing_bg)
                        new_sl._element.cSld.insert(0, copy.deepcopy(bg_el))
                except Exception:
                    pass
            # Copy shapes and clone any embedded relationships
            rel_remap: dict[str, str] = {}
            for rId, rel in src_sl.part.rels.items():
                if "notesSlide" in rel.reltype or "slideLayout" in rel.reltype:
                    continue
                if rel.is_external:
                    new_rId = new_sl.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
                else:
                    new_rId = new_sl.part.relate_to(rel.target_part, rel.reltype)
                rel_remap[rId] = new_rId
            for sh in src_sl.shapes:
                el = copy.deepcopy(sh._element)
                # Remap relationship IDs if present
                for node in el.iter():
                    for attr_k, attr_v in list(node.attrib.items()):
                        if attr_v in rel_remap:
                            node.set(attr_k, rel_remap[attr_v])
                new_sl.shapes._spTree.insert_element_before(el, "p:extLst")
            if src_sl.has_notes_slide and src_sl.notes_slide.notes_text_frame:
                nt = src_sl.notes_slide.notes_text_frame.text
                if nt:
                    new_sl.notes_slide.notes_text_frame.text = nt
            target_pos = (int(op["insert_at"]) - 1) if op.get("insert_at") is not None else (idx + 1)
            target_pos = max(0, min(target_pos, len(prs.slides) - 1))
            if target_pos < len(prs.slides) - 1:
                _move_slide_in_prs(prs, len(prs.slides) - 1, target_pos)
            changes.append({"op": "duplicate_slide", "source_slide": idx + 1, "new_slide": target_pos + 1})
            applied += 1

        elif kind == "reorder_slides":
            order = list(op.get("order") or [])
            n_slides = len(prs.slides)
            if len(order) != n_slides:
                raise ValueError(f"reorder_slides 需要包含全部 {n_slides} 页的完整排序")
            if set(order) == set(range(1, n_slides + 1)):
                zero_order = [int(x) - 1 for x in order]
            elif set(order) == set(range(0, n_slides)):
                zero_order = [int(x) for x in order]
            else:
                raise ValueError(f"reorder_slides 排序无效：{order}")
            sldIdLst = prs.slides._sldIdLst
            elems = list(sldIdLst)
            for el in elems:
                sldIdLst.remove(el)
            for i in zero_order:
                sldIdLst.append(elems[i])
            changes.append({"op": "reorder_slides", "order": [i + 1 for i in zero_order]})
            applied += 1

        elif kind == "update_title":
            idx = _resolve_slide_idx(op)
            sl = prs.slides[idx]
            new_title = str(op.get("title") or op.get("text") or "")
            t_shape = _find_title_shape(sl)
            old_title = t_shape.text.strip() if t_shape is not None else ""
            if t_shape is not None:
                _set_shape_text_preserve_style(t_shape, new_title)
            else:
                htb = sl.shapes.add_textbox(Inches(0.8), Inches(0.45), Inches(11.5), Inches(0.85))
                r = htb.text_frame.paragraphs[0].add_run()
                r.text = new_title
                r.font.name = font_name
                r.font.size = Pt(26)
                r.font.bold = True
            changes.append({"op": "update_title", "slide": idx + 1, "before": old_title, "after": new_title})
            applied += 1

        elif kind == "update_bullets":
            idx = _resolve_slide_idx(op)
            sl = prs.slides[idx]
            bullets = [str(b) for b in (op.get("bullets") or [])]
            t_shape = _find_title_shape(sl)
            body = _find_body_shape(sl, t_shape)
            # Capture existing font attributes if present
            orig_font_name = font_name
            orig_font_size = Pt(16)
            orig_color = RGBColor(30, 41, 59)
            if body is not None:
                for p in body.text_frame.paragraphs:
                    for r in p.runs:
                        if r.font.name:
                            orig_font_name = r.font.name
                        if r.font.size:
                            orig_font_size = r.font.size
                        try:
                            if r.font.color and r.font.color.rgb:
                                orig_color = r.font.color.rgb
                        except Exception:
                            pass
                        break
                    break
                tf = body.text_frame
                for extra_p in list(tf.paragraphs[1:]):
                    extra_p._p.getparent().remove(extra_p._p)
                tf.paragraphs[0].text = ""
            else:
                box = sl.shapes.add_textbox(Inches(0.85), Inches(1.55), Inches(11.5), Inches(5.0))
                tf = box.text_frame
                tf.word_wrap = True
            for b_i, item in enumerate(bullets):
                p = tf.paragraphs[0] if b_i == 0 else tf.add_paragraph()
                p.space_after = Pt(10)
                r = p.add_run()
                r.text = item if item.startswith(("•", "-", "*")) else f"•  {item}"
                r.font.name = orig_font_name
                r.font.size = orig_font_size
                r.font.color.rgb = orig_color
            changes.append({"op": "update_bullets", "slide": idx + 1, "bullets_count": len(bullets)})
            applied += 1

        elif kind == "replace_text":
            old_t = str(op.get("old_text") or op.get("old") or "")
            new_t = str(op.get("new_text") or op.get("new") or "")
            if not old_t:
                continue
            target_indices = [_resolve_slide_idx(op)] if (op.get("slide") is not None or op.get("slide_index") is not None) else list(range(len(prs.slides)))
            hits = 0
            for s_i in target_indices:
                sl = prs.slides[s_i]
                for sh in sl.shapes:
                    if sh.has_text_frame:
                        for p in sh.text_frame.paragraphs:
                            hits += _replace_text_in_paragraph_preserve_runs(p, old_t, new_t)
                    if sh.has_table:
                        for row in sh.table.rows:
                            for cell in row.cells:
                                for p in cell.text_frame.paragraphs:
                                    hits += _replace_text_in_paragraph_preserve_runs(p, old_t, new_t)
            if hits:
                changes.append({"op": "replace_text", "old_text": old_t, "new_text": new_t, "replacements": hits})
                applied += hits

        elif kind == "set_notes":
            idx = _resolve_slide_idx(op)
            sl = prs.slides[idx]
            notes_txt = str(op.get("notes") or op.get("text") or "")
            sl.notes_slide.notes_text_frame.text = notes_txt
            changes.append({"op": "set_notes", "slide": idx + 1, "notes_chars": len(notes_txt)})
            applied += 1

        elif kind == "add_table":
            idx = _resolve_slide_idx(op)
            sl = prs.slides[idx]
            headers = [str(h) for h in (op.get("headers") or [])]
            rows = [[str(c) for c in rw] for rw in (op.get("rows") or [])]
            _add_styled_table(
                sl,
                headers,
                rows,
                left_in=float(op.get("left_in") or 0.8),
                top_in=float(op.get("top_in") or 1.8),
                width_in=float(op.get("width_in") or 11.5),
            )
            changes.append({"op": "add_table", "slide": idx + 1, "rows": len(rows), "cols": max(len(headers), max((len(r) for r in rows), default=0))})
            applied += 1

        else:
            raise ValueError(f"不支持的 PPT 编辑操作：{kind}")

    after_summary, after_lines = _snapshot_ppt_lines(prs)

    if dry_run:
        return {
            "dry_run": True,
            "format": ".pptx",
            "source_path": str(src),
            "planned_output_path": str(dst),
            "original_preserved": not overwrite or dst != src,
            "original_sha256": orig_sha,
            "applied_operations": applied,
            "before_summary": before_summary,
            "after_summary": after_summary,
            "changes": changes,
            "unified_diff": _build_unified_diff(before_lines, after_lines, fromfile=src.name, tofile=dst.name),
        }

    reopen = _publish_verified(dst, lambda s: prs.save(str(s)))
    size = dst.stat().st_size
    return {
        "path": str(dst),
        "source_path": str(src),
        "size": size,
        "size_human": _fmt_size(size),
        "slides": len(prs.slides),
        "applied_operations": applied,
        "changes": changes,
        "original_preserved": dst != src,
        "original_sha256": orig_sha,
        "reopen_verified": reopen["verified"],
    }


# ─── 5. CSV / Markdown / TXT Encoding-Aware Export ────────────────────────────

_ALLOWED_TEXT_ENCODINGS = {
    "utf-8": "utf-8",
    "utf8": "utf-8",
    "utf-8-sig": "utf-8-sig",
    "utf8-sig": "utf-8-sig",
    "utf-8-bom": "utf-8-sig",
    "gb18030": "gb18030",
    "gbk": "gbk",
    "utf-16": "utf-16",
    "utf16": "utf-16",
    "utf-16-le": "utf-16-le",
    "utf-16-be": "utf-16-be",
    "latin-1": "latin-1",
    "latin1": "latin-1",
    "iso-8859-1": "latin-1",
    "ascii": "ascii",
}


def export_text_document(
    path_or_content: str | Path | None = None,
    *,
    path: str | None = None,
    content: str | None = None,
    output_path: str | None = None,
    encoding: str = "utf-8",
    line_ending: str = "lf",
    delimiter: str | None = None,
    source_encoding: str | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Export CSV, TSV, Markdown, or TXT with explicit character encoding, line endings,
    optional delimiter conversion, copy-by-default safety, dry-run diff, and round-trip decode check.
    """
    from ccode.office_suite import resolve_input_path

    norm_enc = _ALLOWED_TEXT_ENCODINGS.get(str(encoding or "utf-8").strip().lower())
    if not norm_enc:
        raise ValueError(
            f"不支持的编码：{encoding}。支持：utf-8, utf-8-sig, gb18030, gbk, utf-16, latin-1"
        )

    le_key = str(line_ending or "lf").strip().lower()
    le_map = {"lf": "\n", "crlf": "\r\n", "cr": "\r"}
    if le_key not in le_map:
        raise ValueError(f"不支持的换行符格式：{line_ending}（支持 lf / crlf / cr）")
    newline_str = le_map[le_key]

    src: Path | None = None
    orig_sha: str | None = None
    detected_src_enc: str | None = None

    if path:
        src = resolve_input_path(path)
    elif content is not None:
        raw_text = str(content)
    elif path_or_content is not None:
        if isinstance(path_or_content, Path):
            src = resolve_input_path(str(path_or_content))
        else:
            cand_s = str(path_or_content)
            # Treat single-line existing path as file input; otherwise raw text content
            if "\n" not in cand_s and "\r" not in cand_s and len(cand_s) < 512:
                try:
                    p_try = Path(os.path.expandvars(cand_s)).expanduser()
                    if p_try.is_file():
                        src = p_try.resolve()
                    else:
                        raw_text = cand_s
                except OSError:
                    raw_text = cand_s
            else:
                raw_text = cand_s
    else:
        raise ValueError("请提供源文件路径 (path) 或文本内容 (content)")

    if src is not None:
        orig_sha = _sha256_file(src)
        raw_text, detected_src_enc = _decode_text_bytes(src.read_bytes(), preferred_encoding=source_encoding)

    # Determine output extension
    if output_path and Path(output_path).suffix:
        default_ext = Path(output_path).suffix.lower()
    elif src is not None and src.suffix:
        default_ext = src.suffix.lower()
    elif delimiter == "\t":
        default_ext = ".tsv"
    elif delimiter is not None:
        default_ext = ".csv"
    else:
        default_ext = ".txt"

    dst = safe_copy_output_path(
        src,
        output_path,
        default_ext,
        overwrite=overwrite,
        suffix_tag="_exported",
        create_parent=not dry_run,
    )

    # Normalize line endings & optionally re-delimit CSV/TSV
    normalized_in = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    before_lines = normalized_in.splitlines()

    if delimiter is not None:
        # Detect source delimiter
        src_delim = "\t" if (src is not None and src.suffix.lower() == ".tsv") else ","
        try:
            sniffed = csv.Sniffer().sniff(normalized_in[:8192], delimiters=",;\t|")
            src_delim = sniffed.delimiter
        except csv.Error:
            pass
        rows = list(csv.reader(io.StringIO(normalized_in), delimiter=src_delim))
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=delimiter, lineterminator=newline_str)
        writer.writerows(rows)
        final_text = buf.getvalue()
    else:
        final_text = normalized_in.replace("\n", newline_str)

    after_lines = final_text.replace("\r\n", "\n").replace("\r", "\n").splitlines()

    try:
        encoded_bytes = final_text.encode(norm_enc)
    except UnicodeEncodeError as exc:
        raise ValueError(f"内容包含目标编码 {norm_enc} 无法表示的字符：{exc}") from exc

    changes: list[dict[str, Any]] = [
        {
            "op": "export_text",
            "source_encoding": detected_src_enc or "memory-str",
            "target_encoding": norm_enc,
            "line_ending": le_key,
            "delimiter": delimiter,
            "lines": len(after_lines),
            "bytes": len(encoded_bytes),
        }
    ]

    if dry_run:
        return {
            "dry_run": True,
            "format": default_ext,
            "source_path": str(src) if src else None,
            "planned_output_path": str(dst),
            "original_preserved": True if (src is None or not overwrite or dst != src) else False,
            "original_sha256": orig_sha,
            "before_summary": {
                "encoding": detected_src_enc or "memory-str",
                "lines": len(before_lines),
                "chars": len(normalized_in),
            },
            "after_summary": {
                "encoding": norm_enc,
                "line_ending": le_key,
                "delimiter": delimiter,
                "lines": len(after_lines),
                "bytes": len(encoded_bytes),
                "has_utf8_bom": encoded_bytes.startswith(b"\xef\xbb\xbf"),
            },
            "changes": changes,
            "unified_diff": _build_unified_diff(
                before_lines,
                after_lines,
                fromfile=src.name if src else "input",
                tofile=dst.name,
            ),
        }

    def _roundtrip_check(staged: Path) -> None:
        raw_back = staged.read_bytes()
        decoded_back = raw_back.decode(norm_enc)
        if decoded_back.replace("\r\n", "\n").replace("\r", "\n") != final_text.replace("\r\n", "\n").replace("\r", "\n"):
            raise ValueError("文本导出回读校验不一致")
        if norm_enc == "utf-8-sig" and not raw_back.startswith(b"\xef\xbb\xbf"):
            raise ValueError("utf-8-sig 导出缺少 BOM 头")

    reopen = _publish_verified(
        dst,
        lambda s: Path(s).write_bytes(encoded_bytes),
        encoding=norm_enc,
        extra_verify=_roundtrip_check,
    )
    size = dst.stat().st_size
    return {
        "path": str(dst),
        "source_path": str(src) if src else None,
        "format": default_ext,
        "encoding": norm_enc,
        "source_encoding": detected_src_enc,
        "line_ending": le_key,
        "delimiter": delimiter,
        "has_utf8_bom": encoded_bytes.startswith(b"\xef\xbb\xbf"),
        "lines": len(after_lines),
        "size": size,
        "size_human": _fmt_size(size),
        "original_preserved": True if (src is None or dst != src) else False,
        "original_sha256": orig_sha,
        "reopen_verified": reopen["verified"],
    }


# ─── 6. Image Editing & Copy Export (Pillow) ──────────────────────────────────

_IMG_FMT_TO_EXT = {
    "PNG": ".png",
    "JPEG": ".jpg",
    "JPG": ".jpg",
    "WEBP": ".webp",
    "BMP": ".bmp",
    "GIF": ".gif",
    "TIFF": ".tiff",
}


def _parse_pil_color(color: Any, mode: str = "RGB"):
    if isinstance(color, (list, tuple)):
        return tuple(int(c) for c in color)
    s = str(color or "#FFFFFF").strip()
    if s.startswith("#"):
        hx = s.lstrip("#")
        if len(hx) == 3:
            hx = "".join(ch * 2 for ch in hx)
        if len(hx) == 6:
            rgb = (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
            return (*rgb, 255) if mode == "RGBA" else rgb
        if len(hx) == 8:
            return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16), int(hx[6:8], 16))
    return s


def edit_image(
    path: str | None = None,
    *,
    operations: list[dict[str, Any]],
    output_path: str | None = None,
    output_format: str | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Create or edit images using Pillow with strict copy-by-default safety, dry-run diff, and reopen verification.

    Supported operations:
      - ``create`` (width, height, color, mode)
      - ``rotate`` (degrees / angle, expand=True, fillcolor)
      - ``resize`` / ``zoom`` (width, height, or scale)
      - ``crop`` (box=[left, top, right, bottom])
      - ``flip`` (direction='horizontal'|'vertical')
      - ``annotate_text`` (text, x, y, color, font_size)
      - ``convert`` (format='PNG'|'JPEG'|'WEBP')
    """
    from PIL import Image, ImageDraw, ImageFont
    from ccode.office_suite import _find_cjk_font_file, resolve_input_path

    src: Path | None = None
    orig_sha: str | None = None
    img: Image.Image | None = None
    before_summary: dict[str, Any] = {}

    if path:
        src = resolve_input_path(path)
        orig_sha = _sha256_file(src)
        with Image.open(str(src)) as opened:
            opened.load()
            before_summary = {
                "width": opened.width,
                "height": opened.height,
                "mode": opened.mode,
                "image_format": opened.format or src.suffix.lstrip(".").upper(),
            }
            img = opened.copy()

    target_fmt = str(output_format or "").strip().upper()
    if target_fmt == "JPG":
        target_fmt = "JPEG"

    changes: list[dict[str, Any]] = []
    applied = 0

    for op in operations or []:
        if not isinstance(op, dict):
            continue
        kind = str(op.get("op") or op.get("operation") or op.get("type") or "").strip().lower()

        if kind == "create":
            w = max(1, int(op.get("width") or 800))
            h = max(1, int(op.get("height") or 600))
            mode = str(op.get("mode") or "RGB").upper()
            color = _parse_pil_color(op.get("color", "#FFFFFF"), mode)
            img = Image.new(mode, (w, h), color)
            if not before_summary:
                before_summary = {"width": 0, "height": 0, "mode": None, "image_format": None}
            changes.append({"op": "create", "width": w, "height": h, "mode": mode, "color": str(op.get("color", "#FFFFFF"))})
            applied += 1
            continue

        if img is None:
            raise ValueError(f"操作 '{kind}' 需要先提供输入图片 (path) 或执行 create 操作")

        if kind == "rotate":
            deg = float(op.get("degrees") if op.get("degrees") is not None else (op.get("angle") or 90))
            expand = bool(op.get("expand", True))
            fill = _parse_pil_color(op["fillcolor"], img.mode) if op.get("fillcolor") is not None else None
            before_dim = (img.width, img.height)
            img = img.rotate(deg, expand=expand, fillcolor=fill)
            changes.append({"op": "rotate", "degrees": deg, "expand": expand, "before": before_dim, "after": (img.width, img.height)})
            applied += 1

        elif kind in ("resize", "zoom"):
            before_dim = (img.width, img.height)
            if op.get("scale") is not None:
                scale = float(op["scale"])
                if scale <= 0 or scale > 20:
                    raise ValueError(f"缩放比例无效：{scale}")
                new_w = max(1, int(round(img.width * scale)))
                new_h = max(1, int(round(img.height * scale)))
            else:
                w_in = op.get("width")
                h_in = op.get("height")
                if w_in and h_in:
                    new_w, new_h = max(1, int(w_in)), max(1, int(h_in))
                elif w_in:
                    new_w = max(1, int(w_in))
                    new_h = max(1, int(round(img.height * (new_w / img.width))))
                elif h_in:
                    new_h = max(1, int(h_in))
                    new_w = max(1, int(round(img.width * (new_h / img.height))))
                else:
                    raise ValueError("resize/zoom 需要提供 scale 或 width/height")
            resample = getattr(Image, "Resampling", Image).LANCZOS
            img = img.resize((new_w, new_h), resample=resample)
            changes.append({"op": kind, "before": before_dim, "after": (img.width, img.height)})
            applied += 1

        elif kind == "crop":
            box = op.get("box")
            if isinstance(box, (list, tuple)) and len(box) == 4:
                left, top, right, bottom = [int(v) for v in box]
            else:
                left = int(op.get("left") or 0)
                top = int(op.get("top") or 0)
                right = int(op.get("right") or img.width)
                bottom = int(op.get("bottom") or img.height)
            left = max(0, min(left, img.width - 1))
            top = max(0, min(top, img.height - 1))
            right = max(left + 1, min(right, img.width))
            bottom = max(top + 1, min(bottom, img.height))
            before_dim = (img.width, img.height)
            img = img.crop((left, top, right, bottom))
            changes.append({"op": "crop", "box": [left, top, right, bottom], "before": before_dim, "after": (img.width, img.height)})
            applied += 1

        elif kind == "flip":
            direction = str(op.get("direction") or "horizontal").strip().lower()
            transpose_enum = getattr(Image, "Transpose", Image)
            if direction in ("horizontal", "h", "left_right"):
                img = img.transpose(transpose_enum.FLIP_LEFT_RIGHT)
            elif direction in ("vertical", "v", "top_bottom"):
                img = img.transpose(transpose_enum.FLIP_TOP_BOTTOM)
            else:
                raise ValueError(f"flip 方向无效：{direction}（支持 horizontal / vertical）")
            changes.append({"op": "flip", "direction": direction})
            applied += 1

        elif kind == "annotate_text":
            txt = str(op.get("text") or "").strip()
            if not txt:
                continue
            x = int(op.get("x") or 16)
            y = int(op.get("y") or 16)
            font_size = max(8, int(op.get("font_size") or 20))
            color = _parse_pil_color(op.get("color", "#0F172A"), img.mode)
            draw = ImageDraw.Draw(img)
            font = None
            cjk_font = _find_cjk_font_file()
            if cjk_font is not None:
                try:
                    font = ImageFont.truetype(str(cjk_font), font_size)
                except Exception:
                    font = None
            if font is None:
                font = ImageFont.load_default()
            draw.text((x, y), txt, fill=color, font=font)
            changes.append({"op": "annotate_text", "text": txt, "x": x, "y": y, "font_size": font_size})
            applied += 1

        elif kind == "convert":
            fmt = str(op.get("format") or "PNG").strip().upper()
            if fmt == "JPG":
                fmt = "JPEG"
            if fmt not in _IMG_FMT_TO_EXT:
                raise ValueError(f"不支持的图片目标格式：{fmt}（支持 PNG/JPEG/WEBP/BMP/GIF/TIFF）")
            target_fmt = fmt
            changes.append({"op": "convert", "format": fmt})
            applied += 1

        else:
            raise ValueError(f"不支持的图片编辑操作：{kind}")

    if img is None:
        raise ValueError("未提供输入图片，且操作列表中没有 create 操作")

    # Resolve final format and extension
    if not target_fmt:
        if output_path and Path(output_path).suffix.lower() in {".jpg", ".jpeg"}:
            target_fmt = "JPEG"
        elif output_path and Path(output_path).suffix.lower() == ".webp":
            target_fmt = "WEBP"
        elif output_path and Path(output_path).suffix.lower() == ".png":
            target_fmt = "PNG"
        elif src is not None:
            sfx_fmt = src.suffix.lstrip(".").upper()
            target_fmt = "JPEG" if sfx_fmt == "JPG" else (sfx_fmt if sfx_fmt in _IMG_FMT_TO_EXT else "PNG")
        else:
            target_fmt = "PNG"

    default_ext = _IMG_FMT_TO_EXT.get(target_fmt, ".png")
    if target_fmt == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    dst = safe_copy_output_path(
        src,
        output_path,
        default_ext,
        overwrite=overwrite,
        create_parent=not dry_run,
    )

    after_summary = {
        "width": img.width,
        "height": img.height,
        "mode": img.mode,
        "image_format": target_fmt,
    }

    if dry_run:
        before_lines = [
            f"format={before_summary.get('image_format')}",
            f"size={before_summary.get('width')}x{before_summary.get('height')}",
            f"mode={before_summary.get('mode')}",
        ]
        after_lines = [
            f"format={after_summary['image_format']}",
            f"size={after_summary['width']}x{after_summary['height']}",
            f"mode={after_summary['mode']}",
        ]
        return {
            "dry_run": True,
            "format": default_ext,
            "source_path": str(src) if src else None,
            "planned_output_path": str(dst),
            "original_preserved": True if (src is None or not overwrite or dst != src) else False,
            "original_sha256": orig_sha,
            "applied_operations": applied,
            "before_summary": before_summary,
            "after_summary": after_summary,
            "changes": changes,
            "unified_diff": _build_unified_diff(
                before_lines,
                after_lines,
                fromfile=src.name if src else "new_image",
                tofile=dst.name,
            ),
        }

    save_kwargs: dict[str, Any] = {}
    if target_fmt == "JPEG":
        save_kwargs["quality"] = 92
    elif target_fmt == "WEBP":
        save_kwargs["quality"] = 90

    reopen = _publish_verified(dst, lambda s: img.save(str(s), format=target_fmt, **save_kwargs))
    size = dst.stat().st_size
    return {
        "path": str(dst),
        "source_path": str(src) if src else None,
        "format": default_ext,
        "image_format": reopen.get("image_format") or target_fmt,
        "width": reopen["width"],
        "height": reopen["height"],
        "mode": reopen["mode"],
        "size": size,
        "size_human": _fmt_size(size),
        "applied_operations": applied,
        "changes": changes,
        "original_preserved": True if (src is None or dst != src) else False,
        "original_sha256": orig_sha,
        "reopen_verified": reopen["verified"],
    }


# ─── 7. Universal Before/After Modification Diff Preview ──────────────────────

def preview_office_diff(
    *,
    path: str | None = None,
    format: str | None = None,
    operation: str | None = None,
    operations: list[dict[str, Any]] | None = None,
    output_path: str | None = None,
    overwrite: bool = False,
    # Optional format-specific args (PDF / text / image)
    input_paths: list[str] | None = None,
    pages: str | list[int] | None = None,
    ranges: list[str] | None = None,
    chunk_size: int | None = None,
    text: str = "",
    new_text: str = "",
    angle: int = 90,
    page: int | None = None,
    metadata: dict[str, str] | None = None,
    content: str | None = None,
    encoding: str = "utf-8",
    line_ending: str = "lf",
    delimiter: str | None = None,
    output_format: str | None = None,
) -> dict[str, Any]:
    """Generate a uniform before/after diff preview across all 6 Office formats WITHOUT writing to disk."""
    from ccode.office_suite import edit_pdf, edit_word

    ext = str(format or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    if not ext and path:
        ext = Path(path).suffix.lower()
    if not ext and output_path:
        ext = Path(output_path).suffix.lower()
    if not ext and operation:
        ext = ".pdf"
    if not ext and content is not None:
        ext = ".txt"

    if ext == ".docx":
        return edit_word(
            path=str(path or ""),
            operations=list(operations or []),
            output_path=output_path,
            overwrite=overwrite,
            dry_run=True,
        )
    if ext == ".xlsx":
        return edit_excel(
            path=str(path or ""),
            operations=list(operations or []),
            output_path=output_path,
            overwrite=overwrite,
            dry_run=True,
        )
    if ext == ".pptx":
        return edit_ppt(
            path=str(path or ""),
            operations=list(operations or []),
            output_path=output_path,
            overwrite=overwrite,
            dry_run=True,
        )
    if ext == ".pdf":
        return edit_pdf(
            path=path,
            operation=str(operation or ""),
            output_path=output_path,
            input_paths=input_paths,
            pages=pages,
            ranges=ranges,
            chunk_size=chunk_size,
            text=text,
            new_text=new_text,
            angle=angle,
            page=page,
            metadata=metadata,
            overwrite=overwrite,
            dry_run=True,
        )
    if ext in {".csv", ".tsv", ".md", ".txt"}:
        return export_text_document(
            path=path,
            content=content,
            output_path=output_path,
            encoding=encoding,
            line_ending=line_ending,
            delimiter=delimiter,
            overwrite=overwrite,
            dry_run=True,
        )
    if ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".image"}:
        return edit_image(
            path=path,
            operations=list(operations or []),
            output_path=output_path,
            output_format=output_format,
            overwrite=overwrite,
            dry_run=True,
        )
    raise ValueError(f"修改预览暂不支持格式：{ext or '(未指定)'}")

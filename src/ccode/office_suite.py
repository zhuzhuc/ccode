"""Built-in Office Suite engine: create, edit, convert, and inspect Word, Excel, PowerPoint, and PDF files.

Uses only the core Office packages already declared in pyproject.toml / win/Resources/requirements.txt:
  - python-docx (.docx creation & editing)
  - openpyxl (.xlsx creation & editing)
  - python-pptx (.pptx creation)
  - pymupdf / fitz (.pdf creation, HTML/Markdown->PDF, .docx->PDF fallback, merge/split/rotate/watermark/redact/replace)
"""
from __future__ import annotations

import datetime
import html as _html
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


# ─── Path & Font Helpers ──────────────────────────────────────────────────────

def _default_output_dir() -> Path:
    from ccode.project_files import project_root
    root = project_root.get()
    if root:
        p = Path(root)
        if p.is_dir():
            return p
    dl = Path.home() / "Downloads"
    if dl.is_dir():
        return dl
    return Path.home()


def resolve_output_path(path: str | None, default_ext: str, fallback_stem: str = "document") -> Path:
    """Resolve an output path, creating parent directories and ensuring the right extension."""
    raw = str(path or "").strip()
    if not raw:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        target = _default_output_dir() / f"{fallback_stem}_{stamp}{default_ext}"
    else:
        expanded = os.path.expandvars(raw)
        p = Path(expanded).expanduser()
        if not p.is_absolute():
            # Bare filenames or relative paths land in project root (if open) or Downloads
            # instead of AppData\Local\CyberFox.
            cwd = Path.cwd()
            if "appdata" in str(cwd).lower() or len(p.parts) == 1:
                p = _default_output_dir() / p
            else:
                p = cwd / p
        target = p
    if default_ext and target.suffix.lower() != default_ext.lower():
        target = target.with_suffix(default_ext)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target.resolve()


def resolve_input_path(path: str) -> Path:
    raw = str(path or "").strip()
    if not raw:
        raise ValueError("缺少输入文件路径 (path)")
    p = Path(os.path.expandvars(raw)).expanduser()
    if not p.is_absolute():
        from ccode.project_files import project_root
        root = project_root.get()
        if root and (Path(root) / p).exists():
            p = Path(root) / p
        elif (Path.home() / "Desktop" / p).exists():
            p = Path.home() / "Desktop" / p
        elif (Path.home() / "Downloads" / p).exists():
            p = Path.home() / "Downloads" / p
        else:
            p = Path.cwd() / p
    resolved = p.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"找不到文件：{resolved}")
    return resolved


def _fmt_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _find_cjk_font_file() -> Path | None:
    """Locate a reliable local TrueType/OpenType CJK font for PDF vector rendering."""
    candidates: list[Path] = []
    if os.name == "nt":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        for name in ("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc", "Deng.ttf", "malgun.ttf"):
            candidates.append(windir / name)
    elif sys.platform == "darwin":
        for p in (
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
            "/System/Library/Fonts/Hiragino Sans GB.ttc",
            "/Library/Fonts/Arial Unicode.ttf",
        ):
            candidates.append(Path(p))
    else:
        for p in (
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            candidates.append(Path(p))
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _default_cjk_font_name() -> str:
    if os.name == "nt":
        return "Microsoft YaHei"
    if sys.platform == "darwin":
        return "PingFang SC"
    return "Noto Sans CJK SC"


def _parse_page_spec(spec: str | list[int] | None, total_pages: int) -> list[int]:
    """Parse 1-based page specs like '1-3,5,8-' into sorted 0-based page indices."""
    if spec is None or spec == "" or str(spec).strip().lower() in {"all", "*"}:
        return list(range(total_pages))
    if isinstance(spec, list):
        out: list[int] = []
        for item in spec:
            idx = int(item) - 1
            if 0 <= idx < total_pages and idx not in out:
                out.append(idx)
        return out
    indices: list[int] = []
    for part in re.split(r"[,，;\s]+", str(spec).strip()):
        if not part:
            continue
        if "-" in part:
            a_str, b_str = part.split("-", 1)
            start = max(1, int(a_str)) if a_str.strip() else 1
            end = min(total_pages, int(b_str)) if b_str.strip() else total_pages
            step = 1 if start <= end else -1
            for p in range(start, end + step, step):
                idx = p - 1
                if 0 <= idx < total_pages and idx not in indices:
                    indices.append(idx)
        else:
            idx = int(part) - 1
            if 0 <= idx < total_pages and idx not in indices:
                indices.append(idx)
    return indices


def _hex_to_rgb01(color: str | None, default: tuple[float, float, float] = (0.15, 0.15, 0.15)) -> tuple[float, float, float]:
    s = str(color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)
    return default


# ─── Markdown Block Parser (shared by Word & PDF generators) ──────────────────

def _parse_markdown_blocks(markdown_text: str) -> list[dict[str, Any]]:
    """Parse Markdown into structured blocks: heading, paragraph, bullet, numbered, quote, code, table, hr."""
    lines = str(markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[dict[str, Any]] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append({"type": "code", "lang": lang, "text": "\n".join(code_lines)})
            continue

        # Horizontal rule
        if re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # Heading
        m_head = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", stripped)
        if m_head:
            blocks.append({"type": "heading", "level": len(m_head.group(1)), "text": m_head.group(2).strip()})
            i += 1
            continue

        # Pipe table (header + separator + rows)
        if "|" in stripped and i + 1 < n and re.match(r"^\|?[\s:|\-]+\|?$", lines[i + 1].strip()) and "-" in lines[i + 1]:
            def _split_row(r: str) -> list[str]:
                inner = r.strip()
                if inner.startswith("|"):
                    inner = inner[1:]
                if inner.endswith("|"):
                    inner = inner[:-1]
                return [c.strip() for c in inner.split("|")]

            headers = _split_row(stripped)
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                row = _split_row(lines[i])
                while len(row) < len(headers):
                    row.append("")
                rows.append(row[:len(headers)])
                i += 1
            blocks.append({"type": "table", "headers": headers, "rows": rows})
            continue

        # Blockquote
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append({"type": "quote", "text": "\n".join(q_lines)})
            continue

        # Unordered list
        if re.match(r"^[-*•]\s+", stripped):
            items: list[str] = []
            while i < n and re.match(r"^\s*[-*•]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*•]\s+", "", lines[i]).strip())
                i += 1
            blocks.append({"type": "bullets", "items": items})
            continue

        # Ordered list
        if re.match(r"^\d+[.)]\s+", stripped):
            items = []
            while i < n and re.match(r"^\s*\d+[.)]\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+[.)]\s+", "", lines[i]).strip())
                i += 1
            blocks.append({"type": "numbered", "items": items})
            continue

        # Normal paragraph (coalesce consecutive plain lines)
        p_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("#", "```", ">"))
                or re.match(r"^[-*•]\s+", nxt)
                or re.match(r"^\d+[.)]\s+", nxt)
                or re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", nxt)
                or ("|" in nxt and i + 1 < n and re.match(r"^\|?[\s:|\-]+\|?$", lines[i + 1].strip()) and "-" in lines[i + 1])
            ):
                break
            p_lines.append(nxt)
            i += 1
        blocks.append({"type": "paragraph", "text": " ".join(p_lines)})

    return blocks


def _sections_to_blocks(sections: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for sec in sections or []:
        if not isinstance(sec, dict):
            continue
        if sec.get("page_break"):
            blocks.append({"type": "page_break"})
        if sec.get("heading"):
            blocks.append({
                "type": "heading",
                "level": max(1, min(6, int(sec.get("level") or 1))),
                "text": str(sec["heading"]),
            })
        if sec.get("content"):
            blocks.extend(_parse_markdown_blocks(str(sec["content"])))
        for p in sec.get("paragraphs") or []:
            if str(p).strip():
                blocks.append({"type": "paragraph", "text": str(p).strip()})
        if sec.get("bullets"):
            blocks.append({"type": "bullets", "items": [str(x) for x in sec["bullets"] if str(x).strip()]})
        if sec.get("numbered"):
            blocks.append({"type": "numbered", "items": [str(x) for x in sec["numbered"] if str(x).strip()]})
        if sec.get("quote"):
            blocks.append({"type": "quote", "text": str(sec["quote"])})
        if sec.get("code"):
            blocks.append({"type": "code", "lang": str(sec.get("code_lang") or ""), "text": str(sec["code"])})
        tbl = sec.get("table")
        if isinstance(tbl, dict) and (tbl.get("headers") or tbl.get("rows")):
            blocks.append({
                "type": "table",
                "headers": [str(h) for h in (tbl.get("headers") or [])],
                "rows": [[str(c) for c in r] for r in (tbl.get("rows") or [])],
            })
    return blocks


# ─── 1. Word (.docx) Creation & Editing ───────────────────────────────────────

def _set_run_font(run, font_name: str, size_pt: float | None = None, bold: bool | None = None,
                  italic: bool | None = None, rgb: tuple[int, int, int] | None = None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    run.font.name = font_name
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        from docx.oxml import OxmlElement
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), font_name)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if rgb is not None:
        run.font.color.rgb = RGBColor(*rgb)


def _add_formatted_runs(paragraph, text: str, font_name: str, size_pt: float = 10.5,
                        rgb: tuple[int, int, int] = (30, 41, 59)) -> None:
    """Add inline **bold**, `code`, and normal runs to a python-docx paragraph."""
    pattern = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            r = paragraph.add_run(text[pos:m.start()])
            _set_run_font(r, font_name, size_pt=size_pt, rgb=rgb)
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**"):
            r = paragraph.add_run(tok[2:-2])
            _set_run_font(r, font_name, size_pt=size_pt, bold=True, rgb=rgb)
        elif tok.startswith("`") and tok.endswith("`"):
            r = paragraph.add_run(tok[1:-1])
            _set_run_font(r, "Consolas" if os.name == "nt" else "Menlo", size_pt=max(9.0, size_pt - 1.0), rgb=(15, 118, 110))
        pos = m.end()
    if pos < len(text):
        r = paragraph.add_run(text[pos:])
        _set_run_font(r, font_name, size_pt=size_pt, rgb=rgb)


def _style_docx_table(table, font_name: str) -> None:
    from docx.oxml import OxmlElement, parse_xml
    from docx.oxml.ns import nsdecls, qn
    from docx.enum.table import WD_TABLE_ALIGNMENT

    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="CBD5E1"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        "</w:tblBorders>"
    )
    tblPr.append(borders)

    for r_idx, row in enumerate(table.rows):
        is_header = r_idx == 0
        fill = "1E3A5F" if is_header else ("F8FAFC" if r_idx % 2 == 0 else "FFFFFF")
        for cell in row.cells:
            tcPr = cell._tc.get_or_add_tcPr()
            shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill}"/>')
            tcPr.append(shd)
            tcMar = OxmlElement("w:tcMar")
            for side, val in (("top", "80"), ("bottom", "80"), ("left", "120"), ("right", "120")):
                node = OxmlElement(f"w:{side}")
                node.set(qn("w:w"), val)
                node.set(qn("w:type"), "dxa")
                tcMar.append(node)
            tcPr.append(tcMar)
            for p in cell.paragraphs:
                p.paragraph_format.space_before = 0
                p.paragraph_format.space_after = 0
                for run in p.runs:
                    _set_run_font(
                        run,
                        font_name,
                        size_pt=9.5,
                        bold=is_header or run.bold,
                        rgb=(255, 255, 255) if is_header else (30, 41, 59),
                    )


from ccode.office_advanced import (
    _build_openpyxl_chart,
    _build_unified_diff,
    _publish_verified,
    _replace_text_in_paragraph_preserve_runs,
    _sha256_file,
    _verify_reopen,
    analyze_excel,
    batch_ocr,
    batch_summarize_and_compare,
    edit_excel,
    edit_image,
    edit_ppt,
    export_text_document,
    preview_office_diff,
    safe_copy_output_path,
    validate_and_evaluate_workbook,
)


def create_word(
    path: str | None = None,
    *,
    title: str = "",
    subtitle: str = "",
    content: str = "",
    sections: list[dict[str, Any]] | None = None,
    header: str = "",
    footer: str = "",
    also_pdf: bool = False,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create a styled Word (.docx) document (and optionally a companion .pdf)."""
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import OxmlElement, parse_xml
        from docx.oxml.ns import nsdecls, qn
        from docx.shared import Cm, Pt, RGBColor
    except ImportError as exc:
        raise RuntimeError("未安装 python-docx，无法生成 Word 文档。") from exc

    font_name = _default_cjk_font_name()
    raw_target = resolve_output_path(path, ".docx", fallback_stem=(re.sub(r"[^\w\u4e00-\u9fff-]+", "_", title)[:40] or "report"))
    target = safe_copy_output_path(None, raw_target, ".docx", overwrite=overwrite)
    doc = Document()

    for sec in doc.sections:
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.top_margin = Cm(2.2)
        sec.bottom_margin = Cm(2.2)
        sec.left_margin = Cm(2.2)
        sec.right_margin = Cm(2.2)
        if header:
            hp = sec.header.paragraphs[0]
            hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            hr = hp.add_run(header)
            _set_run_font(hr, font_name, size_pt=8.5, rgb=(100, 116, 139))
        fp = sec.footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        ft_text = footer or f"{title or target.stem} · 生成于 {datetime.date.today().isoformat()}"
        fr = fp.add_run(ft_text)
        _set_run_font(fr, font_name, size_pt=8.5, rgb=(100, 116, 139))

    normal = doc.styles["Normal"]
    normal.font.name = font_name
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(30, 41, 59)
    normal.paragraph_format.line_spacing = 1.25
    normal.paragraph_format.space_after = Pt(5)

    if title:
        tp = doc.add_paragraph()
        tp.paragraph_format.space_before = Pt(2)
        tp.paragraph_format.space_after = Pt(4)
        tr = tp.add_run(title)
        _set_run_font(tr, font_name, size_pt=20, bold=True, rgb=(15, 23, 42))
        if subtitle:
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(10)
            sr = sp.add_run(subtitle)
            _set_run_font(sr, font_name, size_pt=11, rgb=(100, 116, 139))
        # Accent divider line
        hr_p = doc.add_paragraph()
        hr_p.paragraph_format.space_after = Pt(10)
        pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="12" w:space="1" w:color="1E3A5F"/></w:pBdr>')
        hr_p._p.get_or_add_pPr().append(pBdr)

    blocks: list[dict[str, Any]] = []
    if sections:
        blocks.extend(_sections_to_blocks(sections))
    if content:
        blocks.extend(_parse_markdown_blocks(content))

    heading_sizes = {1: 15.5, 2: 13.0, 3: 11.5, 4: 10.5, 5: 10.5, 6: 10.5}
    heading_colors = {1: (30, 58, 95), 2: (30, 64, 175), 3: (51, 65, 85)}

    for blk in blocks:
        btype = blk.get("type")
        if btype == "page_break":
            doc.add_page_break()
        elif btype == "hr":
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(8)
            pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="6" w:space="1" w:color="CBD5E1"/></w:pBdr>')
            p._p.get_or_add_pPr().append(pBdr)
        elif btype == "heading":
            lvl = max(1, min(6, int(blk.get("level") or 1)))
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(12 if lvl == 1 else 8)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.keep_with_next = True
            r = p.add_run(str(blk.get("text") or ""))
            _set_run_font(r, font_name, size_pt=heading_sizes.get(lvl, 11.0), bold=True, rgb=heading_colors.get(lvl, (30, 41, 59)))
        elif btype == "paragraph":
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(5)
            _add_formatted_runs(p, str(blk.get("text") or ""), font_name)
        elif btype == "bullets":
            for item in blk.get("items") or []:
                p = doc.add_paragraph(style="List Bullet")
                p.paragraph_format.space_after = Pt(3)
                _add_formatted_runs(p, str(item), font_name, size_pt=10.0)
        elif btype == "numbered":
            for item in blk.get("items") or []:
                p = doc.add_paragraph(style="List Number")
                p.paragraph_format.space_after = Pt(3)
                _add_formatted_runs(p, str(item), font_name, size_pt=10.0)
        elif btype == "quote":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            pPr = p._p.get_or_add_pPr()
            pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F1F5F9"/>'))
            pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="18" w:space="8" w:color="3B82F6"/></w:pBdr>'))
            _add_formatted_runs(p, str(blk.get("text") or ""), font_name, size_pt=9.5, rgb=(51, 65, 85))
        elif btype == "code":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.4)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(6)
            pPr = p._p.get_or_add_pPr()
            pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F8FAFC"/>'))
            pPr.append(parse_xml(f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="12" w:space="6" w:color="94A3B8"/></w:pBdr>'))
            r = p.add_run(str(blk.get("text") or ""))
            _set_run_font(r, "Consolas" if os.name == "nt" else "Menlo", size_pt=8.8, rgb=(30, 41, 59))
        elif btype == "table":
            headers = [str(h) for h in (blk.get("headers") or [])]
            rows = [[str(c) for c in row] for row in (blk.get("rows") or [])]
            cols = max(len(headers), max((len(r) for r in rows), default=0))
            if cols <= 0:
                continue
            table = doc.add_table(rows=(1 if headers else 0) + len(rows), cols=cols)
            row_offset = 0
            if headers:
                for c_idx, h_text in enumerate(headers):
                    table.cell(0, c_idx).text = h_text
                row_offset = 1
            for r_idx, row in enumerate(rows):
                for c_idx in range(cols):
                    table.cell(row_offset + r_idx, c_idx).text = row[c_idx] if c_idx < len(row) else ""
            _style_docx_table(table, font_name)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(4)

    reopen = _publish_verified(target, lambda s: doc.save(str(s)))
    size = target.stat().st_size
    result: dict[str, Any] = {
        "path": str(target),
        "size": size,
        "size_human": _fmt_size(size),
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "original_preserved": True,
        "reopen_verified": reopen["verified"],
    }
    if also_pdf:
        pdf_res = create_pdf(str(target.with_suffix(".pdf")), source_docx=str(target), overwrite=overwrite)
        result["pdf_path"] = pdf_res["path"]
        result["pdf_size"] = pdf_res["size"]
        result["pdf_size_human"] = pdf_res["size_human"]
        result["pdf_pages"] = pdf_res.get("pages")
        result["pdf_engine"] = pdf_res.get("engine")
    return result


def _publish_checked(target: Path, save, verify, *, copy_only=False) -> Path:
    """Never expose a half-written document or clobber another automatic copy."""
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / ("output" + target.suffix)
        save(str(staged))
        verify(str(staged))
        if not copy_only:
            os.replace(staged, target)
            return target
        for n in range(1, 10001):
            suffix = "" if n == 1 else f"_{n}"
            candidate = target.with_name(f"{target.stem}_edited{suffix}{target.suffix}")
            try:
                os.link(staged, candidate)
            except FileExistsError:
                continue
            return candidate
        raise FileExistsError("请指定其他导出文件名")


def _snapshot_docx_lines(doc) -> tuple[dict[str, Any], list[str]]:
    lines: list[str] = []
    for i, p in enumerate(doc.paragraphs):
        lines.append(f"P{i}: {p.text}")
    for ti, tbl in enumerate(doc.tables):
        for ri, row in enumerate(tbl.rows):
            lines.append(f"T{ti}R{ri}: " + " | ".join(c.text.strip() for c in row.cells))
    sec0 = doc.sections[0] if doc.sections else None
    header_txt = " ".join(p.text.strip() for p in sec0.header.paragraphs if p.text.strip()) if sec0 else ""
    footer_txt = " ".join(p.text.strip() for p in sec0.footer.paragraphs if p.text.strip()) if sec0 else ""
    if header_txt:
        lines.append(f"[Header] {header_txt}")
    if footer_txt:
        lines.append(f"[Footer] {footer_txt}")
    summary = {
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "header": header_txt,
        "footer": footer_txt,
        "orientation": "landscape" if (sec0 and sec0.page_width > sec0.page_height) else "portrait",
    }
    return summary, lines


def edit_word(
    path: str,
    *,
    operations: list[dict[str, Any]],
    output_path: str | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Modify an existing Word (.docx) document with run-preserving replace, layout/style controls,
    copy-by-default safety, dry-run diff preview, and universal reopen verification.
    """
    try:
        from docx import Document
        from docx.enum.section import WD_ORIENT
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Cm, Pt, RGBColor
    except ImportError as exc:
        raise RuntimeError("未安装 python-docx，无法编辑 Word 文档。") from exc

    src = resolve_input_path(path)
    orig_sha = _sha256_file(src)
    dst = safe_copy_output_path(
        src,
        output_path,
        ".docx",
        overwrite=overwrite,
        create_parent=not dry_run,
    )
    font_name = _default_cjk_font_name()
    doc = Document(str(src))
    before_summary, before_lines = _snapshot_docx_lines(doc)
    changes: list[dict[str, Any]] = []
    applied = 0

    for op in operations or []:
        if not isinstance(op, dict):
            continue
        kind = str(op.get("op") or op.get("operation") or op.get("type") or "").strip().lower()

        if kind == "replace_text":
            old = str(op.get("old_text") or op.get("old") or "")
            new = str(op.get("new_text") or op.get("new") or "")
            if not old:
                continue
            hits = 0
            for p in doc.paragraphs:
                if old in p.text:
                    hits += _replace_text_in_paragraph_preserve_runs(p, old, new)
            for tbl in doc.tables:
                for row in tbl.rows:
                    for cell in row.cells:
                        for p in cell.paragraphs:
                            if old in p.text:
                                hits += _replace_text_in_paragraph_preserve_runs(p, old, new)
            for sec in doc.sections:
                for p in sec.header.paragraphs:
                    if old in p.text:
                        hits += _replace_text_in_paragraph_preserve_runs(p, old, new)
                for p in sec.footer.paragraphs:
                    if old in p.text:
                        hits += _replace_text_in_paragraph_preserve_runs(p, old, new)
            if hits:
                applied += hits
                changes.append({"op": "replace_text", "old_text": old, "new_text": new, "replacements": hits})

        elif kind == "append_heading":
            txt = str(op.get("text") or op.get("heading") or "").strip()
            if txt:
                p = doc.add_paragraph()
                r = p.add_run(txt)
                lvl = max(1, min(6, int(op.get("level") or 1)))
                _set_run_font(r, font_name, size_pt=15.0 if lvl == 1 else 12.5, bold=True, rgb=(30, 58, 95))
                applied += 1
                changes.append({"op": "append_heading", "level": lvl, "text": txt})

        elif kind == "append_paragraph":
            txt = str(op.get("text") or "").strip()
            if txt:
                p = doc.add_paragraph()
                _add_formatted_runs(p, txt, font_name)
                applied += 1
                changes.append({"op": "append_paragraph", "text": txt[:120]})

        elif kind == "append_bullets":
            added = 0
            for item in op.get("items") or []:
                if str(item).strip():
                    p = doc.add_paragraph(style="List Bullet")
                    _add_formatted_runs(p, str(item).strip(), font_name, size_pt=10.0)
                    applied += 1
                    added += 1
            if added:
                changes.append({"op": "append_bullets", "count": added})

        elif kind == "append_table":
            headers = [str(h) for h in (op.get("headers") or [])]
            rows = [[str(c) for c in row] for row in (op.get("rows") or [])]
            cols = max(len(headers), max((len(r) for r in rows), default=0))
            if cols > 0:
                table = doc.add_table(rows=(1 if headers else 0) + len(rows), cols=cols)
                off = 0
                if headers:
                    for ci, h_text in enumerate(headers):
                        table.cell(0, ci).text = h_text
                    off = 1
                for ri, row in enumerate(rows):
                    for ci in range(cols):
                        table.cell(off + ri, ci).text = row[ci] if ci < len(row) else ""
                _style_docx_table(table, font_name)
                applied += 1
                changes.append({"op": "append_table", "rows": len(rows), "cols": cols})

        elif kind == "delete_paragraph":
            needle = str(op.get("match") or op.get("text") or "").strip()
            if needle:
                removed = 0
                for p in list(doc.paragraphs):
                    if needle in p.text:
                        p._element.getparent().remove(p._element)
                        applied += 1
                        removed += 1
                if removed:
                    changes.append({"op": "delete_paragraph", "match": needle, "removed": removed})

        elif kind == "page_setup":
            margins = op.get("margins_cm") if isinstance(op.get("margins_cm"), dict) else {}
            orient = str(op.get("orientation") or "").strip().lower()
            for sec in doc.sections:
                if orient == "landscape":
                    sec.orientation = WD_ORIENT.LANDSCAPE
                    if sec.page_width < sec.page_height:
                        sec.page_width, sec.page_height = sec.page_height, sec.page_width
                elif orient == "portrait":
                    sec.orientation = WD_ORIENT.PORTRAIT
                    if sec.page_width > sec.page_height:
                        sec.page_width, sec.page_height = sec.page_height, sec.page_width
                if margins.get("top") is not None:
                    sec.top_margin = Cm(float(margins["top"]))
                if margins.get("bottom") is not None:
                    sec.bottom_margin = Cm(float(margins["bottom"]))
                if margins.get("left") is not None:
                    sec.left_margin = Cm(float(margins["left"]))
                if margins.get("right") is not None:
                    sec.right_margin = Cm(float(margins["right"]))
            applied += 1
            changes.append({"op": "page_setup", "orientation": orient or None, "margins_cm": margins})

        elif kind == "line_spacing":
            spacing = float(op.get("value") if op.get("value") is not None else (op.get("line_spacing") or 1.25))
            doc.styles["Normal"].paragraph_format.line_spacing = spacing
            for p in doc.paragraphs:
                p.paragraph_format.line_spacing = spacing
            applied += 1
            changes.append({"op": "line_spacing", "value": spacing})

        elif kind == "paragraph_spacing":
            before_pt = op.get("space_before_pt") if op.get("space_before_pt") is not None else op.get("before_pt")
            after_pt = op.get("space_after_pt") if op.get("space_after_pt") is not None else op.get("after_pt")
            for p in doc.paragraphs:
                if before_pt is not None:
                    p.paragraph_format.space_before = Pt(float(before_pt))
                if after_pt is not None:
                    p.paragraph_format.space_after = Pt(float(after_pt))
            applied += 1
            changes.append({"op": "paragraph_spacing", "space_before_pt": before_pt, "space_after_pt": after_pt})

        elif kind == "header_text":
            txt = str(op.get("text") or "")
            align_map = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}
            align = align_map.get(str(op.get("alignment") or "right").lower(), WD_ALIGN_PARAGRAPH.RIGHT)
            for sec in doc.sections:
                sec.header.is_linked_to_previous = False
                hp = sec.header.paragraphs[0] if sec.header.paragraphs else sec.header.add_paragraph()
                hp.text = ""
                hp.alignment = align
                hr = hp.add_run(txt)
                _set_run_font(hr, font_name, size_pt=9.0, rgb=(100, 116, 139))
            applied += 1
            changes.append({"op": "header_text", "text": txt})

        elif kind == "footer_text":
            txt = str(op.get("text") or "")
            align_map = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}
            align = align_map.get(str(op.get("alignment") or "center").lower(), WD_ALIGN_PARAGRAPH.CENTER)
            for sec in doc.sections:
                sec.footer.is_linked_to_previous = False
                fp = sec.footer.paragraphs[0] if sec.footer.paragraphs else sec.footer.add_paragraph()
                fp.text = ""
                fp.alignment = align
                fr = fp.add_run(txt)
                _set_run_font(fr, font_name, size_pt=9.0, rgb=(100, 116, 139))
            applied += 1
            changes.append({"op": "footer_text", "text": txt})

        elif kind == "insert_at":
            idx = max(0, int(op.get("index") or 0))
            elem_kind = str(op.get("kind") or op.get("element") or "paragraph").strip().lower()
            ref_p = doc.paragraphs[idx] if idx < len(doc.paragraphs) else None
            if elem_kind == "heading":
                txt = str(op.get("text") or op.get("heading") or "").strip()
                lvl = max(1, min(6, int(op.get("level") or 2)))
                p = ref_p.insert_paragraph_before() if ref_p is not None else doc.add_paragraph()
                r = p.add_run(txt)
                _set_run_font(r, font_name, size_pt=15.0 if lvl == 1 else 12.5, bold=True, rgb=(30, 58, 95))
                changes.append({"op": "insert_at", "kind": "heading", "index": idx, "text": txt})
                applied += 1
            elif elem_kind == "table":
                headers = [str(h) for h in (op.get("headers") or [])]
                rows = [[str(c) for c in row] for row in (op.get("rows") or [])]
                cols = max(len(headers), max((len(r) for r in rows), default=0))
                if cols > 0:
                    table = doc.add_table(rows=(1 if headers else 0) + len(rows), cols=cols)
                    off = 0
                    if headers:
                        for ci, h_text in enumerate(headers):
                            table.cell(0, ci).text = h_text
                        off = 1
                    for ri, row in enumerate(rows):
                        for ci in range(cols):
                            table.cell(off + ri, ci).text = row[ci] if ci < len(row) else ""
                    _style_docx_table(table, font_name)
                    if ref_p is not None:
                        ref_p._p.addprevious(table._tbl)
                    changes.append({"op": "insert_at", "kind": "table", "index": idx, "rows": len(rows), "cols": cols})
                    applied += 1
            else:
                txt = str(op.get("text") or "").strip()
                p = ref_p.insert_paragraph_before() if ref_p is not None else doc.add_paragraph()
                _add_formatted_runs(p, txt, font_name)
                changes.append({"op": "insert_at", "kind": "paragraph", "index": idx, "text": txt[:120]})
                applied += 1

        elif kind == "insert_image":
            img_raw = str(op.get("image_path") or op.get("path") or "").strip()
            img_p = resolve_input_path(img_raw)
            width_cm = float(op.get("width_cm") or 12.0)
            idx_opt = op.get("index")
            if idx_opt is not None and 0 <= int(idx_opt) < len(doc.paragraphs):
                p = doc.paragraphs[int(idx_opt)].insert_paragraph_before()
            else:
                p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(str(img_p), width=Cm(width_cm))
            applied += 1
            changes.append({"op": "insert_image", "image_path": str(img_p), "width_cm": width_cm})

        elif kind == "style_preset":
            preset = str(op.get("preset") or op.get("style_preset") or "clean_report").strip().lower()
            presets = {
                "clean_report": {"margin_cm": 2.2, "line_spacing": 1.25, "size_pt": 10.5, "space_after_pt": 6.0, "indent_cm": 0.0, "font": font_name},
                "academic": {"margin_cm": 2.54, "line_spacing": 1.5, "size_pt": 12.0, "space_after_pt": 4.0, "indent_cm": 0.75, "font": "SimSun" if os.name == "nt" else font_name},
                "compact": {"margin_cm": 1.5, "line_spacing": 1.08, "size_pt": 9.5, "space_after_pt": 3.0, "indent_cm": 0.0, "font": font_name},
            }
            if preset not in presets:
                raise ValueError(f"不支持的排版预设：{preset}（支持 clean_report / academic / compact）")
            cfg = presets[preset]
            for sec in doc.sections:
                sec.top_margin = Cm(cfg["margin_cm"])
                sec.bottom_margin = Cm(cfg["margin_cm"])
                sec.left_margin = Cm(cfg["margin_cm"])
                sec.right_margin = Cm(cfg["margin_cm"])
            normal = doc.styles["Normal"]
            normal.font.name = cfg["font"]
            normal.font.size = Pt(cfg["size_pt"])
            normal.font.color.rgb = RGBColor(30, 41, 59)
            normal.paragraph_format.line_spacing = cfg["line_spacing"]
            normal.paragraph_format.space_after = Pt(cfg["space_after_pt"])
            for p in doc.paragraphs:
                p.paragraph_format.line_spacing = cfg["line_spacing"]
                p.paragraph_format.space_after = Pt(cfg["space_after_pt"])
                if cfg["indent_cm"] > 0 and p.text.strip():
                    p.paragraph_format.first_line_indent = Cm(cfg["indent_cm"])
            applied += 1
            changes.append({"op": "style_preset", "preset": preset})

    after_summary, after_lines = _snapshot_docx_lines(doc)

    if dry_run:
        return {
            "dry_run": True,
            "format": ".docx",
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

    reopen = _publish_verified(dst, lambda s: doc.save(str(s)))
    size = dst.stat().st_size
    return {
        "path": str(dst),
        "source_path": str(src),
        "size": size,
        "size_human": _fmt_size(size),
        "applied_operations": applied,
        "changes": changes,
        "original_preserved": dst != src,
        "original_sha256": orig_sha,
        "reopen_verified": reopen["verified"],
    }


# ─── 2. Excel (.xlsx) Creation & Editing ──────────────────────────────────────

def _cjk_display_width(text: str) -> int:
    total = 0
    for ch in str(text or ""):
        total += 2 if ord(ch) > 0x2E80 else 1
    return total


def create_excel(
    path: str | None = None,
    *,
    sheets: list[dict[str, Any]] | None = None,
    title: str = "",
    headers: list[str] | None = None,
    rows: list[list[Any]] | None = None,
    append_to_existing: bool = False,
    overwrite: bool = False,
    expected_rows: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Create or update a styled Excel (.xlsx) workbook with auto-widths, headers, borders, charts, and formula verification."""
    try:
        from openpyxl import Workbook, load_workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise RuntimeError("未安装 openpyxl，无法生成 Excel 表格。") from exc

    font_name = _default_cjk_font_name()
    raw_target = resolve_output_path(path, ".xlsx", fallback_stem=(re.sub(r"[^\w\u4e00-\u9fff-]+", "_", title)[:40] or "workbook"))
    if append_to_existing and raw_target.is_file():
        target = raw_target
        wb = load_workbook(str(target))
    else:
        target = safe_copy_output_path(None, raw_target, ".xlsx", overwrite=overwrite)
        wb = Workbook()
        # Remove initial default sheet once we add ours
        if sheets:
            wb.remove(wb.active)

    spec_sheets = list(sheets or [])
    if not spec_sheets:
        spec_sheets = [{
            "name": (title[:28] if title else "Sheet1"),
            "title": title,
            "headers": headers or [],
            "rows": rows or [],
        }]

    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor="1E3A5F")
    zebra_fill = PatternFill("solid", fgColor="F8FAFC")
    title_font = Font(name=font_name, size=14, bold=True, color="0F172A")
    header_font = Font(name=font_name, size=10.5, bold=True, color="FFFFFF")
    body_font = Font(name=font_name, size=10, color="1E293B")

    created_names: list[str] = []
    total_rows = 0

    for idx, sh in enumerate(spec_sheets):
        if not isinstance(sh, dict):
            continue
        raw_name = str(sh.get("name") or f"Sheet{idx + 1}").strip()
        safe_name = re.sub(r"[:\\/?*\[\]]", "_", raw_name)[:31] or f"Sheet{idx + 1}"
        if safe_name in wb.sheetnames:
            del wb[safe_name]
        ws = wb.active if (idx == 0 and not sheets and not append_to_existing) else wb.create_sheet(title=safe_name)
        ws.title = safe_name
        created_names.append(safe_name)

        sh_title = str(sh.get("title") or "").strip()
        sh_headers = list(sh.get("headers") or [])
        sh_rows = list(sh.get("rows") or [])
        num_cols = max(len(sh_headers), max((len(r) for r in sh_rows if isinstance(r, (list, tuple))), default=0), 1)

        cur_row = 1
        if sh_title:
            ws.cell(row=cur_row, column=1, value=sh_title).font = title_font
            if num_cols > 1:
                ws.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=num_cols)
            ws.row_dimensions[cur_row].height = 26
            cur_row += 1

        header_row_idx = None
        if sh_headers:
            header_row_idx = cur_row
            for c_idx, h_val in enumerate(sh_headers, 1):
                cell = ws.cell(row=cur_row, column=c_idx, value=h_val)
                cell.font = header_font
                cell.fill = header_fill
                cell.border = border
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.row_dimensions[cur_row].height = 24
            cur_row += 1

        for r_off, row_vals in enumerate(sh_rows):
            if not isinstance(row_vals, (list, tuple)):
                row_vals = [row_vals]
            is_zebra = (r_off % 2 == 1)
            for c_idx, val in enumerate(row_vals, 1):
                cell = ws.cell(row=cur_row, column=c_idx, value=val)
                cell.font = body_font
                cell.border = border
                if is_zebra:
                    cell.fill = zebra_fill
                cell.alignment = Alignment(
                    horizontal="right" if isinstance(val, (int, float)) else "left",
                    vertical="center",
                    wrap_text=True,
                )
            ws.row_dimensions[cur_row].height = 20
            cur_row += 1
            total_rows += 1

        # Auto-fit column widths (CJK-aware)
        custom_widths = sh.get("column_widths") if isinstance(sh.get("column_widths"), dict) else {}
        for col_idx in range(1, num_cols + 1):
            col_letter = get_column_letter(col_idx)
            if col_letter in custom_widths:
                ws.column_dimensions[col_letter].width = float(custom_widths[col_letter])
                continue
            max_w = 10
            for r_i in range(1 if not sh_title else 2, cur_row):
                v = ws.cell(row=r_i, column=col_idx).value
                if v is not None:
                    lines_v = str(v).splitlines() or [""]
                    max_w = max(max_w, max(_cjk_display_width(ln) for ln in lines_v) + 4)
            ws.column_dimensions[col_letter].width = min(max_w, 56)

        freeze = sh.get("freeze_panes")
        if freeze:
            ws.freeze_panes = str(freeze)
        elif header_row_idx is not None:
            ws.freeze_panes = f"A{header_row_idx + 1}"

        if sh.get("auto_filter", True) and header_row_idx is not None and cur_row > header_row_idx + 1:
            ws.auto_filter.ref = f"A{header_row_idx}:{get_column_letter(num_cols)}{cur_row - 1}"


        chart_spec = sh.get("chart")
        if chart_spec:
            if not isinstance(chart_spec, dict) or not header_row_idx or not sh_rows:
                raise ValueError("图表需要列名和数据行")
            chart = _build_openpyxl_chart(
                ws,
                chart_spec,
                header_row_idx=header_row_idx,
                data_start_row=header_row_idx + 1,
                data_end_row=cur_row - 1,
                num_headers=len(sh_headers),
                default_title=sh_title or safe_name,
            )
            ws.add_chart(chart, str(chart_spec.get("position") or f"A{cur_row + 1}"))

    expected_map = {name: int(wb[name].max_row or 0) for name in created_names}
    if expected_rows:
        expected_map.update(expected_rows)

    audit_holder: dict[str, Any] = {}

    def verify_book(staged_path: Path) -> None:
        audit = validate_and_evaluate_workbook(staged_path, expected_rows=expected_map)
        audit_holder["audit"] = audit
        if audit["row_count_mismatches"]:
            raise ValueError("Excel 导出行数不一致：" + "; ".join(m["message"] for m in audit["row_count_mismatches"]))

    reopen = _publish_verified(target, lambda s: wb.save(str(s)), extra_verify=verify_book)
    audit = audit_holder["audit"]
    size = target.stat().st_size
    return {
        "path": str(target),
        "size": size,
        "size_human": _fmt_size(size),
        "sheets": created_names,
        "total_rows": total_rows,
        "original_preserved": True,
        "reopen_verified": reopen["verified"],
        "verification": audit,
        "formula_audit": audit,
    }


# ─── 3. PowerPoint (.pptx) Creation ───────────────────────────────────────────

_PPT_THEMES = {
    "modern_blue": {"bg": (255, 255, 255), "cover_bg": (15, 23, 42), "accent": (37, 99, 235), "ink": (30, 41, 59), "muted": (100, 116, 139)},
    "slate_dark": {"bg": (17, 24, 39), "cover_bg": (9, 13, 22), "accent": (96, 165, 250), "ink": (241, 245, 249), "muted": (148, 163, 184)},
    "emerald": {"bg": (255, 255, 255), "cover_bg": (6, 78, 59), "accent": (5, 150, 105), "ink": (30, 41, 59), "muted": (100, 116, 139)},
}


def create_ppt(
    path: str | None = None,
    *,
    title: str = "",
    subtitle: str = "",
    slides: list[dict[str, Any]] | None = None,
    theme: str = "modern_blue",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create a widescreen 16:9 PowerPoint (.pptx) presentation with cover, bullets, tables, and notes."""
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.enum.text import PP_ALIGN
        from pptx.util import Inches, Pt
    except ImportError as exc:
        raise RuntimeError("未安装 python-pptx，无法生成 PowerPoint 演示文稿。") from exc

    font_name = _default_cjk_font_name()
    pal = _PPT_THEMES.get(str(theme or "modern_blue").lower(), _PPT_THEMES["modern_blue"])
    raw_target = resolve_output_path(path, ".pptx", fallback_stem=(re.sub(r"[^\w\u4e00-\u9fff-]+", "_", title)[:40] or "presentation"))
    target = safe_copy_output_path(None, raw_target, ".pptx", overwrite=overwrite)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    def _fill_bg(slide, rgb: tuple[int, int, int]) -> None:
        bg = slide.background
        fill = bg.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(*rgb)

    # Cover slide
    if title:
        s0 = prs.slides.add_slide(blank_layout)
        _fill_bg(s0, pal["cover_bg"])
        bar = s0.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.9), Inches(2.2), Inches(1.1), Inches(0.1))
        bar.fill.solid()
        bar.fill.fore_color.rgb = RGBColor(*pal["accent"])
        bar.line.fill.background()

        tb = s0.shapes.add_textbox(Inches(0.9), Inches(2.5), Inches(11.4), Inches(1.8))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        r = p.add_run()
        r.text = title
        r.font.name = font_name
        r.font.size = Pt(38)
        r.font.bold = True
        r.font.color.rgb = RGBColor(255, 255, 255)

        if subtitle:
            sb = s0.shapes.add_textbox(Inches(0.9), Inches(4.4), Inches(11.4), Inches(1.2))
            stf = sb.text_frame
            stf.word_wrap = True
            sp = stf.paragraphs[0]
            sr = sp.add_run()
            sr.text = subtitle
            sr.font.name = font_name
            sr.font.size = Pt(18)
            sr.font.color.rgb = RGBColor(203, 213, 225)

        dt_box = s0.shapes.add_textbox(Inches(0.9), Inches(6.55), Inches(5.0), Inches(0.45))
        dp = dt_box.text_frame.paragraphs[0]
        dr = dp.add_run()
        dr.text = datetime.date.today().isoformat()
        dr.font.name = font_name
        dr.font.size = Pt(12)
        dr.font.color.rgb = RGBColor(148, 163, 184)

    for idx, spec in enumerate(slides or [], 1):
        if not isinstance(spec, dict):
            continue
        sl = prs.slides.add_slide(blank_layout)
        _fill_bg(sl, pal["bg"])

        # Top accent strip & title
        strip = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.08))
        strip.fill.solid()
        strip.fill.fore_color.rgb = RGBColor(*pal["accent"])
        strip.line.fill.background()

        s_title = str(spec.get("title") or f"第 {idx} 页")
        htb = sl.shapes.add_textbox(Inches(0.8), Inches(0.45), Inches(11.6), Inches(0.85))
        htf = htb.text_frame
        htf.word_wrap = True
        hp = htf.paragraphs[0]
        hr = hp.add_run()
        hr.text = s_title
        hr.font.name = font_name
        hr.font.size = Pt(26)
        hr.font.bold = True
        hr.font.color.rgb = RGBColor(*pal["ink"])

        # Subtle divider
        div = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(1.25), Inches(11.7), Inches(0.02))
        div.fill.solid()
        div.fill.fore_color.rgb = RGBColor(203, 213, 225)
        div.line.fill.background()

        content_top = Inches(1.55)
        if spec.get("table") and isinstance(spec["table"], dict):
            t_spec = spec["table"]
            headers = [str(x) for x in (t_spec.get("headers") or [])]
            rows = [[str(c) for c in row] for row in (t_spec.get("rows") or [])]
            cols = max(len(headers), max((len(r) for r in rows), default=0))
            n_rows = (1 if headers else 0) + len(rows)
            if cols > 0 and n_rows > 0:
                tbl_h = min(Inches(5.1), Inches(0.46 * n_rows + 0.2))
                shape = sl.shapes.add_table(n_rows, cols, Inches(0.8), content_top, Inches(11.7), tbl_h)
                tbl = shape.table
                off = 0
                if headers:
                    for ci, hv in enumerate(headers):
                        cell = tbl.cell(0, ci)
                        cell.text = hv
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = RGBColor(*pal["accent"])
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
                        cell.text = row[ci] if ci < len(row) else ""
                        if ri % 2 == 1:
                            cell.fill.solid()
                            cell.fill.fore_color.rgb = RGBColor(248, 250, 252)
                        for p in cell.text_frame.paragraphs:
                            for r in p.runs:
                                r.font.name = font_name
                                r.font.size = Pt(12)
                                r.font.color.rgb = RGBColor(*pal["ink"])
        elif spec.get("left_bullets") or spec.get("right_bullets"):
            for col_i, (col_t, col_b) in enumerate((
                (spec.get("left_title") or "", spec.get("left_bullets") or []),
                (spec.get("right_title") or "", spec.get("right_bullets") or []),
            )):
                left_x = Inches(0.8 + col_i * 6.0)
                box = sl.shapes.add_textbox(left_x, content_top, Inches(5.6), Inches(5.1))
                tf = box.text_frame
                tf.word_wrap = True
                first = True
                if col_t:
                    p = tf.paragraphs[0]
                    first = False
                    p.space_after = Pt(10)
                    r = p.add_run()
                    r.text = str(col_t)
                    r.font.name = font_name
                    r.font.size = Pt(17)
                    r.font.bold = True
                    r.font.color.rgb = RGBColor(*pal["accent"])
                for item in col_b:
                    p = tf.paragraphs[0] if first else tf.add_paragraph()
                    first = False
                    p.space_after = Pt(8)
                    r = p.add_run()
                    r.text = f"•  {item}"
                    r.font.name = font_name
                    r.font.size = Pt(14.5)
                    r.font.color.rgb = RGBColor(*pal["ink"])
        else:
            bullets = list(spec.get("bullets") or [])
            if spec.get("content") and not bullets:
                bullets = [ln.strip().lstrip("-*• ") for ln in str(spec["content"]).splitlines() if ln.strip()]
            box = sl.shapes.add_textbox(Inches(0.85), content_top, Inches(11.6), Inches(5.2))
            tf = box.text_frame
            tf.word_wrap = True
            for b_i, item in enumerate(bullets):
                p = tf.paragraphs[0] if b_i == 0 else tf.add_paragraph()
                p.space_after = Pt(11)
                r = p.add_run()
                r.text = f"•  {item}"
                r.font.name = font_name
                r.font.size = Pt(16.5 if len(bullets) <= 6 else 14)
                r.font.color.rgb = RGBColor(*pal["ink"])

        # Footer slide number
        fbox = sl.shapes.add_textbox(Inches(11.6), Inches(6.95), Inches(1.0), Inches(0.35))
        fp = fbox.text_frame.paragraphs[0]
        fp.alignment = PP_ALIGN.RIGHT
        fr = fp.add_run()
        fr.text = str(len(prs.slides))
        fr.font.name = font_name
        fr.font.size = Pt(10.5)
        fr.font.color.rgb = RGBColor(*pal["muted"])

        if spec.get("notes"):
            sl.notes_slide.notes_text_frame.text = str(spec["notes"])

    reopen = _publish_verified(target, lambda s: prs.save(str(s)))
    size = target.stat().st_size
    return {
        "path": str(target),
        "size": size,
        "size_human": _fmt_size(size),
        "slides": len(prs.slides),
        "original_preserved": True,
        "reopen_verified": reopen["verified"],
    }


# ─── 4. PDF (.pdf) Creation & Conversion ──────────────────────────────────────

def _inline_md_to_html(text: str) -> str:
    esc = _html.escape(str(text or ""))
    esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
    return esc


def _blocks_to_html(blocks: list[dict[str, Any]], *, title: str = "", subtitle: str = "") -> str:
    parts: list[str] = []
    if title:
        parts.append(f'<h1 class="doc-title">{_html.escape(title)}</h1>')
    if subtitle:
        parts.append(f'<p class="doc-sub">{_html.escape(subtitle)}</p>')
    if title:
        parts.append('<hr class="doc-rule"/>')
    for blk in blocks:
        btype = blk.get("type")
        if btype == "page_break":
            parts.append('<div style="page-break-before: always;"></div>')
        elif btype == "hr":
            parts.append("<hr/>")
        elif btype == "heading":
            lvl = max(1, min(6, int(blk.get("level") or 1)))
            parts.append(f"<h{lvl}>{_inline_md_to_html(blk.get('text', ''))}</h{lvl}>")
        elif btype == "paragraph":
            parts.append(f"<p>{_inline_md_to_html(blk.get('text', ''))}</p>")
        elif btype == "bullets":
            lis = "".join(f"<li>{_inline_md_to_html(x)}</li>" for x in (blk.get("items") or []))
            parts.append(f"<ul>{lis}</ul>")
        elif btype == "numbered":
            lis = "".join(f"<li>{_inline_md_to_html(x)}</li>" for x in (blk.get("items") or []))
            parts.append(f"<ol>{lis}</ol>")
        elif btype == "quote":
            parts.append(f"<blockquote>{_inline_md_to_html(blk.get('text', ''))}</blockquote>")
        elif btype == "code":
            parts.append(f"<pre><code>{_html.escape(str(blk.get('text') or ''))}</code></pre>")
        elif btype == "table":
            headers = blk.get("headers") or []
            rows = blk.get("rows") or []
            thead = ""
            if headers:
                ths = "".join(f"<th>{_inline_md_to_html(h)}</th>" for h in headers)
                thead = f"<thead><tr>{ths}</tr></thead>"
            trs = []
            for r in rows:
                tds = "".join(f"<td>{_inline_md_to_html(c)}</td>" for c in r)
                trs.append(f"<tr>{tds}</tr>")
            parts.append(f"<table>{thead}<tbody>{''.join(trs)}</tbody></table>")
    return "\n".join(parts)


def _docx_to_blocks(docx_path: Path) -> tuple[str, list[dict[str, Any]]]:
    """Read headings, paragraphs, and tables from a .docx for pure-Python PDF fallback."""
    from docx import Document
    from docx.table import Table

    doc = Document(str(docx_path))
    blocks: list[dict[str, Any]] = []
    first_title = ""
    for item in doc.iter_inner_content():
        if isinstance(item, Table):
            all_rows = [[cell.text.strip() for cell in row.cells] for row in item.rows]
            if not all_rows:
                continue
            blocks.append({
                "type": "table",
                "headers": all_rows[0],
                "rows": all_rows[1:],
            })
        else:
            txt = item.text.strip()
            if not txt:
                continue
            style_name = str(getattr(item.style, "name", "") or "")
            if style_name.startswith("Heading"):
                m = re.search(r"(\d+)", style_name)
                lvl = int(m.group(1)) if m else 1
                blocks.append({"type": "heading", "level": lvl, "text": txt})
            elif not first_title and style_name.lower() == "title":
                first_title = txt
            elif "List Bullet" in style_name:
                if blocks and blocks[-1].get("type") == "bullets":
                    blocks[-1]["items"].append(txt)
                else:
                    blocks.append({"type": "bullets", "items": [txt]})
            elif "List Number" in style_name:
                if blocks and blocks[-1].get("type") == "numbered":
                    blocks[-1]["items"].append(txt)
                else:
                    blocks.append({"type": "numbered", "items": [txt]})
            else:
                blocks.append({"type": "paragraph", "text": txt})
    return first_title, blocks


def _convert_docx_via_word_com(docx_path: Path, pdf_path: Path) -> bool:
    if os.name != "nt":
        return False
    src_s = str(docx_path).replace("'", "''")
    dst_s = str(pdf_path).replace("'", "''")
    ps = (
        "$ErrorActionPreference='Stop';"
        "$word = New-Object -ComObject Word.Application;"
        "$word.Visible = $false; $word.DisplayAlerts = 0;"
        "try {"
        f"  $doc = $word.Documents.Open('{src_s}', $false, $true);"
        f"  $doc.SaveAs([ref]'{dst_s}', [ref]17);"
        "  $doc.Close($false);"
        "} finally { $word.Quit(); }"
    )
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return proc.returncode == 0 and pdf_path.is_file() and pdf_path.stat().st_size > 100
    except Exception:
        return False


def _convert_docx_via_libreoffice(docx_path: Path, pdf_path: Path) -> bool:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(docx_path)],
                capture_output=True,
                text=True,
                timeout=40,
            )
            generated = Path(tmp) / f"{docx_path.stem}.pdf"
            if proc.returncode == 0 and generated.is_file():
                shutil.copy2(generated, pdf_path)
                return True
    except Exception:
        return False
    return False


def _render_html_to_pdf_pymupdf(html_body: str, target: Path, *, page_size: str = "A4") -> int:
    import pymupdf

    font_file = _find_cjk_font_file()
    font_css = ""
    archive = None
    font_family = "sans-serif"
    if font_file is not None:
        archive = pymupdf.Archive(str(font_file.parent))
        font_family = "CCodeCJK"
        font_css = (
            f'@font-face {{ font-family: "CCodeCJK"; src: url("{font_file.name}"); }}\n'
        )

    css = f"""
    {font_css}
    body {{
        font-family: "{font_family}", sans-serif;
        font-size: 10pt;
        line-height: 1.55;
        color: #1E293B;
        margin: 0;
    }}
    h1.doc-title {{
        font-size: 19pt;
        color: #0F172A;
        margin: 0 0 4pt 0;
    }}
    p.doc-sub {{
        font-size: 10.5pt;
        color: #64748B;
        margin: 0 0 8pt 0;
    }}
    hr.doc-rule {{
        border: none;
        border-top: 2px solid #1E3A5F;
        margin: 4pt 0 12pt 0;
    }}
    h1 {{ font-size: 15pt; color: #1E3A5F; margin: 14pt 0 6pt 0; }}
    h2 {{ font-size: 12.5pt; color: #1E40AF; margin: 12pt 0 5pt 0; }}
    h3 {{ font-size: 11pt; color: #334155; margin: 10pt 0 4pt 0; }}
    p {{ margin: 0 0 6pt 0; }}
    ul, ol {{ margin: 0 0 8pt 16pt; padding: 0; }}
    li {{ margin: 0 0 3pt 0; }}
    blockquote {{
        margin: 6pt 0 8pt 0;
        padding: 6pt 10pt;
        background-color: #F1F5F9;
        border-left: 3px solid #3B82F6;
        color: #334155;
    }}
    pre {{
        background-color: #F8FAFC;
        border: 1px solid #CBD5E1;
        padding: 6pt 8pt;
        font-size: 8.5pt;
        line-height: 1.4;
        white-space: pre-wrap;
        margin: 6pt 0 8pt 0;
    }}
    code {{
        color: #0F766E;
        font-size: 9pt;
    }}
    table {{
        width: 100%;
        border-collapse: collapse;
        margin: 6pt 0 10pt 0;
        font-size: 9pt;
    }}
    th {{
        background-color: #1E3A5F;
        color: #FFFFFF;
        text-align: left;
        padding: 5pt 6pt;
        border: 1px solid #1E3A5F;
    }}
    td {{
        padding: 4.5pt 6pt;
        border: 1px solid #CBD5E1;
        vertical-align: top;
    }}
    tr:nth-child(even) td {{
        background-color: #F8FAFC;
    }}
    hr {{
        border: none;
        border-top: 1px solid #CBD5E1;
        margin: 8pt 0;
    }}
    """

    full_html = f"<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>{html_body}</body></html>"
    story = pymupdf.Story(html=full_html, user_css=css, archive=archive)
    mediabox = pymupdf.paper_rect(page_size or "A4")
    margin = 48.0
    where = mediabox + (margin, margin, -margin, -margin - 14.0)

    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()

    # Stamp clean page numbers at bottom center
    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    try:
        total = len(doc)
        for idx, page in enumerate(doc, 1):
            rect = pymupdf.Rect(margin, mediabox.height - 34, mediabox.width - margin, mediabox.height - 14)
            page.insert_textbox(
                rect,
                f"{idx} / {total}",
                fontsize=8.5,
                color=(0.45, 0.50, 0.58),
                align=pymupdf.TEXT_ALIGN_CENTER,
            )
        doc.save(str(target), garbage=3, deflate=True)
    finally:
        doc.close()
    return total


def create_pdf(
    path: str | None = None,
    *,
    title: str = "",
    subtitle: str = "",
    content: str = "",
    html: str = "",
    sections: list[dict[str, Any]] | None = None,
    source_docx: str = "",
    page_size: str = "A4",
    overwrite: bool = False,
) -> dict[str, Any]:
    """Create a polished PDF from Markdown/sections/HTML, or convert an existing .docx to PDF."""
    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError("未安装 pymupdf，无法生成 PDF。") from exc

    stem = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", title)[:40] or (Path(source_docx).stem if source_docx else "document")
    raw_target = resolve_output_path(path, ".pdf", fallback_stem=stem)
    target = safe_copy_output_path(None, raw_target, ".pdf", overwrite=overwrite)

    if source_docx:
        src = resolve_input_path(source_docx)
        engine = ""
        if _convert_docx_via_word_com(src, target):
            engine = "word-com"
        elif _convert_docx_via_libreoffice(src, target):
            engine = "libreoffice"
        else:
            doc_title, doc_blocks = _docx_to_blocks(src)
            body_html = _blocks_to_html(doc_blocks, title=title or doc_title, subtitle=subtitle)
            _render_html_to_pdf_pymupdf(body_html, target, page_size=page_size)
            engine = "pymupdf-story"
        reopen = _verify_reopen(target)
        pages = reopen["pages"]
        size = target.stat().st_size
        return {
            "path": str(target),
            "size": size,
            "size_human": _fmt_size(size),
            "pages": pages,
            "engine": engine,
            "source_docx": str(src),
            "original_preserved": True,
            "reopen_verified": reopen["verified"],
        }

    if html:
        body_html = html
    else:
        blocks: list[dict[str, Any]] = []
        if sections:
            blocks.extend(_sections_to_blocks(sections))
        if content:
            blocks.extend(_parse_markdown_blocks(content))
        body_html = _blocks_to_html(blocks, title=title, subtitle=subtitle)

    pages = _render_html_to_pdf_pymupdf(body_html, target, page_size=page_size)
    reopen = _verify_reopen(target)
    size = target.stat().st_size
    return {
        "path": str(target),
        "size": size,
        "size_human": _fmt_size(size),
        "pages": pages,
        "engine": "pymupdf-story",
        "original_preserved": True,
        "reopen_verified": reopen["verified"],
    }


# ─── 5. PDF (.pdf) Editing ────────────────────────────────────────────────────

def edit_pdf(
    path: str | None = None,
    *,
    operation: str,
    output_path: str | None = None,
    input_paths: list[str] | None = None,
    pages: str | list[int] | None = None,
    ranges: list[str] | None = None,
    chunk_size: int | None = None,
    text: str = "",
    new_text: str = "",
    angle: int = 90,
    x: float = 72.0,
    y: float = 72.0,
    font_size: float = 12.0,
    color: str = "#1E293B",
    page: int | None = None,
    metadata: dict[str, str] | None = None,
    overwrite: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Edit PDFs with strict copy-by-default, multi-file split (ranges / chunk_size), dry-run preview, and reopen verification."""
    try:
        import pymupdf
    except ImportError as exc:
        raise RuntimeError("未安装 pymupdf，无法编辑 PDF。") from exc

    op = str(operation or "").strip().lower()
    if not op:
        raise ValueError("缺少 PDF 编辑操作类型 (operation)")

    font_file = _find_cjk_font_file()

    def _save_safe(doc, dst_path: Path) -> tuple[Path, dict[str, Any]]:
        pages_expected = len(doc)

        def save(staged: Path) -> None:
            try:
                doc.save(str(staged), garbage=4, deflate=True)
            finally:
                doc.close()

        def verify(staged: Path) -> None:
            with pymupdf.open(str(staged)) as check:
                if len(check) != pages_expected:
                    raise ValueError("PDF 导出页数不一致")

        reopen = _publish_verified(dst_path, save, extra_verify=verify)
        return dst_path, reopen

    if op == "merge":
        sources: list[Path] = []
        if path:
            sources.append(resolve_input_path(path))
        for item in input_paths or []:
            p = resolve_input_path(item)
            if p not in sources:
                sources.append(p)
        if len(sources) < 2:
            raise ValueError("合并 PDF 至少需要 2 个输入文件 (input_paths)")
        orig_sha = _sha256_file(sources[0])
        raw_dst = _resolve_merge_dst = resolve_output_path(output_path, ".pdf", fallback_stem="merged") if not dry_run else safe_copy_output_path(
            sources[0], output_path or str(sources[0].parent / "merged.pdf"), ".pdf", overwrite=overwrite, create_parent=False
        )
        dst = raw_dst if dry_run else safe_copy_output_path(sources[0], raw_dst, ".pdf", overwrite=overwrite)
        per_file_pages: list[dict[str, Any]] = []
        total_pages = 0
        for src_p in sources:
            with pymupdf.open(str(src_p)) as part:
                cnt = len(part)
                per_file_pages.append({"file": src_p.name, "pages": cnt})
                total_pages += cnt
        if dry_run:
            before_lines = [f"{item['file']}: {item['pages']} pages" for item in per_file_pages]
            after_lines = [f"{dst.name}: {total_pages} pages (merged from {len(sources)} files)"]
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": "merge",
                "source_path": str(sources[0]),
                "planned_output_path": str(dst),
                "original_preserved": True,
                "original_sha256": orig_sha,
                "before_summary": {"files": per_file_pages, "total_pages": total_pages},
                "after_summary": {"merged_files": len(sources), "pages": total_pages},
                "changes": [{"op": "merge", "input_files": [str(s) for s in sources], "total_pages": total_pages}],
                "unified_diff": _build_unified_diff(before_lines, after_lines, fromfile="inputs", tofile=dst.name),
            }
        out = pymupdf.open()
        for src_p in sources:
            with pymupdf.open(str(src_p)) as part:
                out.insert_pdf(part)
        dst, reopen = _save_safe(out, dst)
        size = dst.stat().st_size
        return {
            "operation": "merge",
            "path": str(dst),
            "pages": total_pages,
            "merged_files": len(sources),
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": dst not in sources,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    src = resolve_input_path(path or "")
    orig_sha = _sha256_file(src)

    if op == "extract_images":
        out_dir = Path(os.path.expandvars(output_path)).expanduser().resolve() if output_path else (src.parent / f"{src.stem}_images")
        with pymupdf.open(str(src)) as doc:
            target_indices = _parse_page_spec(pages, len(doc))
            if dry_run:
                img_total = sum(len(doc[p_idx].get_images(full=True)) for p_idx in target_indices)
                return {
                    "dry_run": True,
                    "format": ".pdf",
                    "operation": op,
                    "source_path": str(src),
                    "planned_output_path": str(out_dir),
                    "original_preserved": True,
                    "original_sha256": orig_sha,
                    "before_summary": {"pages": len(doc)},
                    "after_summary": {"images_to_extract": img_total, "output_dir": str(out_dir)},
                    "changes": [{"op": "extract_images", "pages": [i + 1 for i in target_indices], "count": img_total}],
                    "unified_diff": _build_unified_diff([f"pages={len(doc)}"], [f"extract {img_total} image(s) -> {out_dir.name}"], fromfile=src.name, tofile=out_dir.name),
                }
            out_dir.mkdir(parents=True, exist_ok=True)
            extracted: list[str] = []
            for p_idx in target_indices:
                for img_i, img in enumerate(doc[p_idx].get_images(full=True), 1):
                    xref = img[0]
                    base = doc.extract_image(xref)
                    ext = base.get("ext") or "png"
                    fname = out_dir / f"page{p_idx + 1}_img{img_i}.{ext}"
                    fname.write_bytes(base["image"])
                    extracted.append(str(fname))
        return {
            "operation": "extract_images",
            "output_dir": str(out_dir),
            "count": len(extracted),
            "files": extracted[:50],
            "original_preserved": True,
            "original_sha256": orig_sha,
        }

    dst = safe_copy_output_path(
        src,
        output_path,
        ".pdf",
        overwrite=overwrite,
        create_parent=not dry_run,
    )
    doc = pymupdf.open(str(src))
    orig_pages = len(doc)

    if op in {"split", "extract_pages"}:
        # Multi-file split when ranges or chunk_size is provided
        if ranges or (chunk_size is not None and int(chunk_size) > 0):
            groups: list[tuple[str, list[int]]] = []
            if ranges:
                for r_spec in ranges:
                    idxs = _parse_page_spec(str(r_spec), orig_pages)
                    if not idxs:
                        doc.close()
                        raise ValueError(f"拆分范围无效：{r_spec}")
                    groups.append((str(r_spec).strip(), idxs))
            else:
                cs = max(1, int(chunk_size or 1))
                for start_i in range(0, orig_pages, cs):
                    end_i = min(orig_pages, start_i + cs)
                    idxs = list(range(start_i, end_i))
                    label = f"{start_i + 1}" if len(idxs) == 1 else f"{start_i + 1}-{end_i}"
                    groups.append((label, idxs))

            if output_path:
                out_p = Path(os.path.expandvars(output_path)).expanduser().resolve()
                if out_p.suffix.lower() == ".pdf":
                    out_dir, base_stem = out_p.parent, out_p.stem
                else:
                    out_dir, base_stem = out_p, src.stem
            else:
                out_dir, base_stem = src.parent, src.stem

            planned: list[dict[str, Any]] = []
            for part_no, (label, idxs) in enumerate(groups, 1):
                safe_label = re.sub(r"[^\w-]+", "_", label)
                cand = safe_copy_output_path(
                    src,
                    out_dir / f"{base_stem}_part{part_no}_p{safe_label}.pdf",
                    ".pdf",
                    overwrite=overwrite,
                    create_parent=not dry_run,
                )
                planned.append({"path": str(cand), "page_range": label, "pages": len(idxs), "indices": idxs})

            if dry_run:
                doc.close()
                before_lines = [f"{src.name}: {orig_pages} pages"]
                after_lines = [f"{Path(it['path']).name}: pages {it['page_range']} ({it['pages']}p)" for it in planned]
                return {
                    "dry_run": True,
                    "format": ".pdf",
                    "operation": op,
                    "source_path": str(src),
                    "planned_output_path": planned[0]["path"],
                    "planned_output_files": [{k: v for k, v in it.items() if k != "indices"} for it in planned],
                    "original_preserved": True,
                    "original_sha256": orig_sha,
                    "before_summary": {"pages": orig_pages},
                    "after_summary": {"split_count": len(planned), "total_pages": sum(it["pages"] for it in planned)},
                    "changes": [{"op": "split", "parts": [{k: v for k, v in it.items() if k != "indices"} for it in planned]}],
                    "unified_diff": _build_unified_diff(before_lines, after_lines, fromfile=src.name, tofile="split_parts"),
                }

            output_files: list[dict[str, Any]] = []
            try:
                for it in planned:
                    part_doc = pymupdf.open()
                    for p_idx in it["indices"]:
                        part_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                    part_path, reopen = _save_safe(part_doc, Path(it["path"]))
                    sz = part_path.stat().st_size
                    output_files.append({
                        "path": str(part_path),
                        "page_range": it["page_range"],
                        "pages": reopen["pages"],
                        "size": sz,
                        "size_human": _fmt_size(sz),
                        "reopen_verified": reopen["verified"],
                    })
            finally:
                doc.close()

            return {
                "operation": op,
                "path": output_files[0]["path"],
                "output_files": output_files,
                "split_count": len(output_files),
                "pages": sum(f["pages"] for f in output_files),
                "size": sum(f["size"] for f in output_files),
                "size_human": _fmt_size(sum(f["size"] for f in output_files)),
                "original_preserved": True,
                "original_sha256": orig_sha,
                "reopen_verified": all(f["reopen_verified"] for f in output_files),
            }

        indices = _parse_page_spec(pages, orig_pages)
        if not indices:
            doc.close()
            raise ValueError(f"页码范围无效：{pages}")
        single_dst = safe_copy_output_path(
            src,
            output_path or (src.parent / f"{src.stem}_pages.pdf"),
            ".pdf",
            overwrite=overwrite,
            create_parent=not dry_run,
        )
        if dry_run:
            doc.close()
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(single_dst),
                "original_preserved": not overwrite or single_dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"pages": orig_pages},
                "after_summary": {"pages": len(indices), "selected_pages": [i + 1 for i in indices]},
                "changes": [{"op": op, "selected_pages": [i + 1 for i in indices]}],
                "unified_diff": _build_unified_diff(
                    [f"pages=1..{orig_pages}"],
                    [f"extracted_pages={[i + 1 for i in indices]}"],
                    fromfile=src.name,
                    tofile=single_dst.name,
                ),
            }
        out = pymupdf.open()
        for p_idx in indices:
            out.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
        doc.close()
        total_pages = len(out)
        single_dst, reopen = _save_safe(out, single_dst)
        size = single_dst.stat().st_size
        return {
            "operation": op,
            "path": str(single_dst),
            "output_files": [{
                "path": str(single_dst),
                "page_range": str(pages or "all"),
                "pages": total_pages,
                "size": size,
                "size_human": _fmt_size(size),
                "reopen_verified": reopen["verified"],
            }],
            "split_count": 1,
            "pages": total_pages,
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": single_dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    if op == "delete_pages":
        to_del = sorted(_parse_page_spec(pages, orig_pages), reverse=True)
        if not to_del or len(to_del) >= orig_pages:
            doc.close()
            raise ValueError("删除页码无效，或不能删除全部页面。")
        if dry_run:
            doc.close()
            del_1b = sorted(i + 1 for i in to_del)
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"pages": orig_pages},
                "after_summary": {"pages": orig_pages - len(to_del), "deleted_pages": del_1b},
                "changes": [{"op": "delete_pages", "deleted_pages": del_1b}],
                "unified_diff": _build_unified_diff([f"pages={orig_pages}"], [f"pages={orig_pages - len(to_del)} (deleted {del_1b})"], fromfile=src.name, tofile=dst.name),
            }
        for p_idx in to_del:
            doc.delete_page(p_idx)
        total_pages = len(doc)
        dst, reopen = _save_safe(doc, dst)
        size = dst.stat().st_size
        return {
            "operation": op,
            "path": str(dst),
            "deleted_count": len(to_del),
            "pages": total_pages,
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    if op == "rotate_pages":
        indices = _parse_page_spec(pages, orig_pages)
        rot = int(angle or 90) % 360
        if dry_run:
            rotations_before = [f"p.{i + 1}: {doc[i].rotation}deg" for i in indices]
            rotations_after = [f"p.{i + 1}: {(doc[i].rotation + rot) % 360}deg" for i in indices]
            doc.close()
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"pages": orig_pages, "rotations": rotations_before},
                "after_summary": {"pages": orig_pages, "rotations": rotations_after},
                "changes": [{"op": "rotate_pages", "pages": [i + 1 for i in indices], "angle": rot}],
                "unified_diff": _build_unified_diff(rotations_before, rotations_after, fromfile=src.name, tofile=dst.name),
            }
        for p_idx in indices:
            pg = doc[p_idx]
            pg.set_rotation((pg.rotation + rot) % 360)
        total_pages = len(doc)
        dst, reopen = _save_safe(doc, dst)
        size = dst.stat().st_size
        return {
            "operation": op,
            "path": str(dst),
            "rotated_pages": len(indices),
            "angle": rot,
            "pages": total_pages,
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    if op == "watermark":
        wm_text = str(text or "CONFIDENTIAL").strip()
        indices = _parse_page_spec(pages, orig_pages)
        if dry_run:
            doc.close()
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"pages": orig_pages, "watermark": None},
                "after_summary": {"pages": orig_pages, "watermark": wm_text, "affected_pages": len(indices)},
                "changes": [{"op": "watermark", "text": wm_text, "pages": [i + 1 for i in indices]}],
                "unified_diff": _build_unified_diff([f"pages={orig_pages}", "watermark=none"], [f"pages={orig_pages}", f"watermark={wm_text} on {len(indices)} page(s)"], fromfile=src.name, tofile=dst.name),
            }
        rgb = _hex_to_rgb01(color, default=(0.55, 0.58, 0.65))
        wm_size = max(12.0, float(font_size or 42.0))
        font_kw: dict[str, Any] = {"fontname": "cjk_wm", "fontfile": str(font_file)} if font_file else {"fontname": "china-s"}
        for p_idx in indices:
            pg = doc[p_idx]
            rect = pg.rect
            cx, cy = rect.width / 2.0, rect.height / 2.0
            mat = pymupdf.Matrix(35)  # 35-degree diagonal watermark
            pg.insert_text(
                pymupdf.Point(cx - wm_size * max(2, len(wm_text)) * 0.25, cy),
                wm_text,
                fontsize=wm_size,
                color=rgb,
                fill_opacity=0.22,
                morph=(pymupdf.Point(cx, cy), mat),
                **font_kw,
            )
        total_pages = len(doc)
        dst, reopen = _save_safe(doc, dst)
        size = dst.stat().st_size
        return {
            "operation": op,
            "path": str(dst),
            "watermark": wm_text,
            "affected_pages": len(indices),
            "pages": total_pages,
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    if op == "add_text":
        ins_text = str(text or "").strip()
        if not ins_text:
            doc.close()
            raise ValueError("add_text 需要提供 text 内容")
        p_idx = max(0, min(orig_pages - 1, (int(page) - 1) if page else 0))
        if dry_run:
            doc.close()
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"pages": orig_pages},
                "after_summary": {"pages": orig_pages, "added_text_page": p_idx + 1, "text": ins_text},
                "changes": [{"op": "add_text", "page": p_idx + 1, "text": ins_text}],
                "unified_diff": _build_unified_diff([f"p.{p_idx + 1}: (original)"], [f"p.{p_idx + 1}: + {ins_text}"], fromfile=src.name, tofile=dst.name),
            }
        rgb = _hex_to_rgb01(color, default=(0.1, 0.1, 0.1))
        font_kw = {"fontname": "cjk_ins", "fontfile": str(font_file)} if font_file else {"fontname": "china-s"}
        pg = doc[p_idx]
        rect = pymupdf.Rect(float(x or 72), float(y or 72), pg.rect.width - 36, pg.rect.height - 36)
        pg.insert_textbox(rect, ins_text, fontsize=float(font_size or 12.0), color=rgb, **font_kw)
        total_pages = len(doc)
        dst, reopen = _save_safe(doc, dst)
        size = dst.stat().st_size
        return {
            "operation": op,
            "path": str(dst),
            "page": p_idx + 1,
            "pages": total_pages,
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    if op in {"replace_text", "redact"}:
        needle = str(text or "").strip()
        if not needle:
            doc.close()
            raise ValueError(f"{op} 需要提供要查找的 text")
        indices = _parse_page_spec(pages, orig_pages)
        if dry_run:
            before_lines: list[str] = []
            after_lines: list[str] = []
            hits = 0
            hit_pages: list[int] = []
            for p_idx in indices:
                pg = doc[p_idx]
                rects = pg.search_for(needle)
                if rects:
                    hits += len(rects)
                    hit_pages.append(p_idx + 1)
                    pg_txt = (pg.get_text(sort=True) or "").splitlines()
                    for ln in pg_txt:
                        if needle in ln:
                            before_lines.append(f"p.{p_idx + 1}: {ln}")
                            rep_val = str(new_text) if op == "replace_text" else "[REDACTED]"
                            after_lines.append(f"p.{p_idx + 1}: {ln.replace(needle, rep_val)}")
            doc.close()
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"pages": orig_pages, "matches": hits},
                "after_summary": {"pages": orig_pages, "matches_replaced": hits, "affected_pages": hit_pages},
                "changes": [{"op": op, "old_text": needle, "new_text": new_text if op == "replace_text" else "", "matches": hits, "pages": hit_pages}],
                "unified_diff": _build_unified_diff(before_lines, after_lines, fromfile=src.name, tofile=dst.name),
            }
        hits = 0
        rgb = _hex_to_rgb01(color, default=(0.1, 0.1, 0.1))
        for p_idx in indices:
            pg = doc[p_idx]
            rects = pg.search_for(needle)
            if not rects:
                continue
            for r in rects:
                hits += 1
                pg.add_redact_annot(r, fill=(1, 1, 1))
            pg.apply_redactions()
            if op == "replace_text" and new_text:
                font_kw = {"fontname": "cjk_rep", "fontfile": str(font_file)} if font_file else {"fontname": "china-s"}
                for r in rects:
                    est_size = max(7.5, min(float(font_size or 10.5), r.height * 0.85))
                    expanded = pymupdf.Rect(r.x0, r.y0 - 1, max(r.x1 + 120, pg.rect.width - 36), r.y1 + 4)
                    pg.insert_textbox(expanded, str(new_text), fontsize=est_size, color=rgb, **font_kw)
        total_pages = len(doc)
        dst, reopen = _save_safe(doc, dst)
        size = dst.stat().st_size
        return {
            "operation": op,
            "path": str(dst),
            "matches": hits,
            "pages": total_pages,
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    if op == "set_metadata":
        meta_before = dict(doc.metadata or {})
        meta_after = dict(meta_before)
        for k, v in (metadata or {}).items():
            if k in {"title", "author", "subject", "keywords", "creator", "producer"}:
                meta_after[k] = str(v)
        if dry_run:
            doc.close()
            b_lines = [f"{k}={meta_before.get(k, '')}" for k in sorted(meta_after)]
            a_lines = [f"{k}={meta_after.get(k, '')}" for k in sorted(meta_after)]
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"metadata": meta_before},
                "after_summary": {"metadata": meta_after},
                "changes": [{"op": "set_metadata", "metadata": metadata or {}}],
                "unified_diff": _build_unified_diff(b_lines, a_lines, fromfile=src.name, tofile=dst.name),
            }
        doc.set_metadata(meta_after)
        total_pages = len(doc)
        dst, reopen = _save_safe(doc, dst)
        size = dst.stat().st_size
        return {
            "operation": op,
            "path": str(dst),
            "metadata": meta_after,
            "pages": total_pages,
            "size": size,
            "size_human": _fmt_size(size),
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    if op == "compress":
        before = src.stat().st_size
        if dry_run:
            doc.close()
            return {
                "dry_run": True,
                "format": ".pdf",
                "operation": op,
                "source_path": str(src),
                "planned_output_path": str(dst),
                "original_preserved": not overwrite or dst != src,
                "original_sha256": orig_sha,
                "before_summary": {"pages": orig_pages, "size": before, "size_human": _fmt_size(before)},
                "after_summary": {"pages": orig_pages, "action": "deflate + garbage=4"},
                "changes": [{"op": "compress", "pages": orig_pages}],
                "unified_diff": _build_unified_diff([f"size={_fmt_size(before)}"], ["compressed copy (garbage=4, deflate=True)"], fromfile=src.name, tofile=dst.name),
            }
        total_pages = len(doc)
        dst, reopen = _save_safe(doc, dst)
        after = dst.stat().st_size
        return {
            "operation": op,
            "path": str(dst),
            "pages": total_pages,
            "before_size": _fmt_size(before),
            "after_size": _fmt_size(after),
            "size": after,
            "size_human": _fmt_size(after),
            "original_preserved": dst != src,
            "original_sha256": orig_sha,
            "reopen_verified": reopen["verified"],
        }

    doc.close()
    raise ValueError(
        f"不支持的 PDF 操作：{op}。支持：merge, split, extract_pages, delete_pages, "
        "rotate_pages, watermark, add_text, replace_text, redact, set_metadata, compress, extract_images"
    )


# ─── 6. Local Office Document Reader / Inspector ──────────────────────────────

def read_office_file(
    path: str,
    *,
    page: int | None = None,
    sheet: str | None = None,
    max_chars: int = 24000,
) -> dict[str, Any]:
    """Inspect and extract text/tables/metadata from any local .pdf, .docx, .xlsx, .xls, .pptx, .csv, .tsv."""
    from types import SimpleNamespace
    from ccode import office as _office

    src = resolve_input_path(path)
    from ccode.context_policy import remember_file
    remember_file(src)
    info = SimpleNamespace(filename=src.name, file_path=src, size=src.stat().st_size)
    ext = _office.validate(info)
    page_idx = (int(page) - 1) if (page is not None and int(page) >= 1) else None
    text = _office.extract(info, page=page_idx, sheet=sheet, max_chars=max(2000, min(int(max_chars or 24000), 96000)))
    meta: dict[str, Any] = {
        "path": str(src),
        "format": ext,
        "size": info.size,
        "size_human": _fmt_size(info.size),
    }
    if ext == ".pdf":
        import pymupdf
        with pymupdf.open(str(src)) as doc:
            meta["pages"] = len(doc)
            meta["metadata"] = {k: v for k, v in (doc.metadata or {}).items() if v}
    elif ext == ".docx":
        from docx import Document
        d = Document(str(src))
        meta["paragraphs"] = len(d.paragraphs)
        meta["tables"] = len(d.tables)
    elif ext == ".xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(str(src), read_only=True, keep_links=False)
        try:
            meta["sheets"] = list(wb.sheetnames)
        finally:
            wb.close()
    elif ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(str(src))
        meta["slides"] = len(prs.slides)
    meta["text"] = text
    return meta


# ─── Office MCP / Agent Tool Catalog & Dispatcher ─────────────────────────────

OFFICE_TOOL_DEFS: list[dict[str, Any]] = [
    {
        "tool": "office_word_create",
        "description": (
            "Create a polished Word (.docx) document with CJK typography, headings, bullet/numbered lists, "
            "styled tables, code blocks, callouts, headers/footers. Set also_pdf=true to simultaneously export "
            "a companion .pdf report in one step."
        ),
        "args": {
            "path": "~/Downloads/report.docx",
            "title": "项目分析报告",
            "subtitle": "技术架构与评估",
            "content": "# 摘要\n\n正文支持 Markdown 标题、列表、表格与代码块。",
            "sections": [],
            "header": "",
            "footer": "",
            "also_pdf": False,
            "overwrite": False,
        },
        "required": ["path"],
    },
    {
        "tool": "office_word_edit",
        "description": (
            "Edit an existing Word (.docx) file with run-preserving replace_text, layout controls "
            "(page_setup, line_spacing, paragraph_spacing, header_text, footer_text, insert_at, insert_image, style_preset), "
            "append_heading/paragraph/bullets/table, and delete_paragraph. Copy-by-default unless overwrite=true; set dry_run=true to preview diff."
        ),
        "args": {
            "path": "~/Downloads/report.docx",
            "output_path": "",
            "operations": [{"op": "replace_text", "old_text": "旧文本", "new_text": "新文本"}],
            "overwrite": False,
            "dry_run": False,
        },
        "required": ["path", "operations"],
    },
    {
        "tool": "office_excel_create",
        "description": (
            "Create or update a styled Excel (.xlsx) workbook with multiple sheets, styled headers, "
            "zebra rows, formulas (=SUM(...)) with automatic syntax/ref/cycle verification & recalculation, "
            "CJK auto-fitted column widths, freeze panes, auto-filters, and charts (bar/line/pie/scatter/area)."
        ),
        "args": {
            "path": "~/Downloads/data.xlsx",
            "title": "数据汇总",
            "headers": ["名称", "数量", "备注"],
            "rows": [],
            "sheets": [],
            "overwrite": False,
            "expected_rows": {},
        },
        "required": ["path"],
    },
    {
        "tool": "office_excel_analyze",
        "description": (
            "Analyze an Excel (.xlsx) workbook: return sheet summaries, per-column numeric/null stats, "
            "full formula syntax/reference/cycle/error audit, row counts, and recalculated formula values."
        ),
        "args": {
            "path": "~/Downloads/data.xlsx",
            "sheet": "",
            "expected_rows": {},
        },
        "required": ["path"],
    },
    {
        "tool": "office_excel_edit",
        "description": (
            "Non-destructively edit an existing Excel (.xlsx) workbook without disturbing untouched sheets: "
            "set_cells, append_rows, add_formulas, filter_rows, add_chart (bar/line/pie/scatter/area), add_sheet, rename_sheet. "
            "Copy-by-default with formula verification; set dry_run=true to preview changes."
        ),
        "args": {
            "path": "~/Downloads/data.xlsx",
            "output_path": "",
            "operations": [{"op": "set_cells", "sheet": "Sheet1", "cells": {"B2": 100}}],
            "overwrite": False,
            "dry_run": False,
            "expected_rows": {},
        },
        "required": ["path", "operations"],
    },
    {
        "tool": "office_ppt_create",
        "description": (
            "Create a 16:9 widescreen PowerPoint (.pptx) presentation with styled cover slide, "
            "bullet slides, table slides, two-column slides, speaker notes, and theme ('modern_blue'|'slate_dark'|'emerald')."
        ),
        "args": {
            "path": "~/Downloads/deck.pptx",
            "title": "项目汇报",
            "subtitle": "核心成果与下一步规划",
            "theme": "modern_blue",
            "slides": [{"title": "概览", "bullets": ["要点一", "要点二"]}],
            "overwrite": False,
        },
        "required": ["path", "slides"],
    },
    {
        "tool": "office_ppt_edit",
        "description": (
            "Edit an existing PowerPoint (.pptx) presentation at slide level: add_slide, delete_slide, "
            "duplicate_slide, reorder_slides, update_title, update_bullets, replace_text (run-preserving), "
            "set_notes, add_table. Copy-by-default; set dry_run=true to preview diff."
        ),
        "args": {
            "path": "~/Downloads/deck.pptx",
            "output_path": "",
            "operations": [{"op": "update_title", "slide": 1, "title": "新标题"}],
            "overwrite": False,
            "dry_run": False,
        },
        "required": ["path", "operations"],
    },
    {
        "tool": "office_pdf_create",
        "description": (
            "Create a polished CJK-capable PDF (.pdf) directly from Markdown/HTML/structured sections, "
            "or convert an existing .docx file to PDF via source_docx (Word COM / LibreOffice / PyMuPDF fallback)."
        ),
        "args": {
            "path": "~/Downloads/report.pdf",
            "title": "报告标题",
            "subtitle": "",
            "content": "# 章节一\n\nMarkdown 正文与表格",
            "html": "",
            "sections": [],
            "source_docx": "",
            "page_size": "A4",
            "overwrite": False,
        },
        "required": ["path"],
    },
    {
        "tool": "office_pdf_edit",
        "description": (
            "Edit PDF files (copy-by-default unless overwrite=true; supports dry_run=true): operation='merge'|'split'|"
            "'extract_pages'|'delete_pages'|'rotate_pages'|'watermark'|'add_text'|'replace_text'|'redact'|'set_metadata'|"
            "'compress'|'extract_images'. For multi-file split, pass ranges=['1-2','3-5'] or chunk_size=N."
        ),
        "args": {
            "path": "~/Downloads/doc.pdf",
            "operation": "watermark",
            "output_path": "",
            "input_paths": [],
            "pages": "all",
            "ranges": [],
            "chunk_size": 0,
            "text": "",
            "new_text": "",
            "angle": 90,
            "page": 1,
            "x": 72,
            "y": 72,
            "font_size": 14,
            "color": "#1E293B",
            "overwrite": False,
            "dry_run": False,
        },
        "required": ["operation"],
    },
    {
        "tool": "office_read",
        "description": (
            "Read and inspect any local Word (.docx), Excel (.xlsx/.xls), PowerPoint (.pptx), PDF (.pdf), "
            "CSV/TSV, Markdown (.md), or TXT file directly by path, returning metadata and extracted text/tables."
        ),
        "args": {
            "path": "~/Downloads/doc.pdf",
            "page": 0,
            "sheet": "",
        },
        "required": ["path"],
    },
    {
        "tool": "office_batch_compare",
        "description": (
            "Batch-summarize and compare an arbitrary number of documents (no 5-file cap) across .docx, .xlsx, .pptx, "
            ".pdf, .csv, .md, and .txt with explicit provenance citations ([file · p.3] / [sheet!row]), agreements, "
            "numeric/content differences, missing coverage, and a Markdown comparison report."
        ),
        "args": {
            "paths": ["~/Downloads/a.docx", "~/Downloads/b.pdf"],
            "mode": "compare",
            "focus": "",
            "max_chars_per_doc": 8000,
        },
        "required": ["paths"],
    },
    {
        "tool": "office_batch_ocr",
        "description": (
            "Run batch OCR across multiple images and/or multi-page PDFs (pages='1-3,5' or 'all'), explicitly reporting "
            "source ('ocr'|'embedded_text'|'unavailable') and optionally exporting results with page provenance to txt/docx/pdf."
        ),
        "args": {
            "paths": ["~/Downloads/scan.pdf"],
            "pages": "all",
            "lang": "chi_sim+eng",
            "output_format": "json",
            "output_path": "",
            "overwrite": False,
        },
        "required": ["paths"],
    },
    {
        "tool": "office_text_export",
        "description": (
            "Export CSV, TSV, Markdown, or TXT with explicit character encoding (utf-8, utf-8-sig, gb18030, gbk, utf-16, latin-1), "
            "line endings (lf/crlf/cr), optional CSV delimiter conversion, copy-by-default safety, dry_run preview, and round-trip verification."
        ),
        "args": {
            "path": "~/Downloads/data.csv",
            "content": "",
            "output_path": "",
            "encoding": "utf-8-sig",
            "line_ending": "lf",
            "delimiter": "",
            "overwrite": False,
            "dry_run": False,
        },
        "required": [],
    },
    {
        "tool": "office_image_edit",
        "description": (
            "Create or edit images (PNG/JPEG/WEBP) via Pillow: create, rotate, resize/zoom, crop, flip, annotate_text, convert. "
            "Copy-by-default with reopen verification; set dry_run=true to preview changes."
        ),
        "args": {
            "path": "",
            "output_path": "",
            "output_format": "",
            "operations": [{"op": "resize", "scale": 0.5}],
            "overwrite": False,
            "dry_run": False,
        },
        "required": ["operations"],
    },
    {
        "tool": "office_preview_diff",
        "description": (
            "Preview before/after changes and unified diff across any Office format (.docx, .xlsx, .pptx, .pdf, .csv/.md/.txt, images) "
            "WITHOUT writing to disk."
        ),
        "args": {
            "path": "~/Downloads/report.docx",
            "format": "",
            "operation": "",
            "operations": [],
            "output_path": "",
        },
        "required": [],
    },
]

OFFICE_TOOL_NAMES: frozenset[str] = frozenset(d["tool"] for d in OFFICE_TOOL_DEFS)


def execute_office_tool(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Dispatch any built-in Office Suite tool synchronously (safe to call via asyncio.to_thread)."""
    from ccode.subagents.control import active

    args = dict(arguments or {})
    agent = active.get()
    if agent is not None:
        return _delegated_office(agent, tool_name, args)
    return _office_dispatch(tool_name, args)


def _delegated_office(agent, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Delegation permits project reads and new, single-file deliverables only."""
    from ccode.project_files import project_root, target_path

    root = project_root.get()
    if not root or not agent.workspace_root or Path(root).resolve() != Path(agent.workspace_root).resolve():
        raise PermissionError("子任务需要已授权的项目目录")
    if name in {"office_read", "office_excel_analyze"}:
        path = target_path(args.get("path"))
        if os.path.expandvars(str(path)) != str(path):
            raise ValueError("输入路径不可包含环境变量")
        args["path"] = str(path)
        return _office_dispatch(name, args)
    if name == "office_batch_compare":
        safe_paths = []
        for raw_p in args.get("paths") or []:
            p = target_path(raw_p)
            if os.path.expandvars(str(p)) != str(p):
                raise ValueError("输入路径不可包含环境变量")
            safe_paths.append(str(p))
        args["paths"] = safe_paths
        return _office_dispatch(name, args)
    extensions = {"office_excel_create": ".xlsx", "office_word_create": ".docx",
                  "office_ppt_create": ".pptx", "office_pdf_create": ".pdf"}
    if (agent.subagent_type != "coder" or name not in extensions or args.get("also_pdf")
            or args.get("append_to_existing") or args.get("source_docx")):
        raise PermissionError("子任务仅支持项目内只读或由编码代理新建单个 Office 文件")
    path = target_path(args.get("path"))
    if path.suffix.lower() != extensions[name] or os.path.expandvars(str(path)) != str(path):
        raise ValueError("请指定明确的 Office 文件名及对应扩展名")
    relative = path.relative_to(Path(root).resolve()).as_posix()
    if agent.spec and agent.spec.writes and relative not in {p.replace("\\", "/") for p in agent.spec.writes}:
        raise PermissionError("输出不在计划声明的写入路径内")
    agent.claim(path)
    if path.exists():
        raise FileExistsError("目标已存在，请核对已有产物或使用新文件名")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Generate privately. Publish with no overwrite, even across simultaneous plans.
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        result = _office_dispatch(name, {**args, "path": str(staged)})
        if not result.get("ok") or not staged.is_file():
            raise RuntimeError("未生成预期的 Office 交付物")
        agent.claim(target_path(str(path)))
        os.link(staged, path)
        agent.changed.add(relative)
        result["metadata"]["path"] = str(path)
        result["output"] = result["output"].replace(str(staged), str(path))
        return result


def _office_dispatch(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "office_word_create":
        res = create_word(
            path=args.get("path"),
            title=str(args.get("title") or ""),
            subtitle=str(args.get("subtitle") or ""),
            content=str(args.get("content") or ""),
            sections=args.get("sections") if isinstance(args.get("sections"), list) else None,
            header=str(args.get("header") or ""),
            footer=str(args.get("footer") or ""),
            also_pdf=bool(args.get("also_pdf")),
            overwrite=bool(args.get("overwrite")),
        )
        lines = [f"已成功生成 Word 文档：{res['path']}（{res['size_human']}，{res['paragraphs']} 段，{res['tables']} 个表格）"]
        if res.get("pdf_path"):
            lines.append(f"已同步生成 PDF 文档：{res['pdf_path']}（{res['pdf_size_human']}，{res.get('pdf_pages', '?')} 页，引擎：{res.get('pdf_engine', '')}）")
        return {"ok": True, "output": "\n".join(lines), "metadata": res}

    if tool_name == "office_word_edit":
        res = edit_word(
            path=str(args.get("path") or ""),
            operations=args.get("operations") if isinstance(args.get("operations"), list) else [],
            output_path=args.get("output_path") or None,
            overwrite=bool(args.get("overwrite")),
            dry_run=bool(args.get("dry_run")),
        )
        if res.get("dry_run"):
            return {
                "ok": True,
                "output": f"[预览模式 · 未写入磁盘] 计划输出：{res['planned_output_path']}（{len(res.get('changes', []))} 项变更）\n{res.get('unified_diff', '')}",
                "metadata": res,
            }
        return {
            "ok": True,
            "output": f"已更新 Word 文档：{res['path']}（{res['size_human']}，共应用 {res['applied_operations']} 项修改）",
            "metadata": res,
        }

    if tool_name == "office_excel_create":
        res = create_excel(
            path=args.get("path"),
            sheets=args.get("sheets") if isinstance(args.get("sheets"), list) else None,
            title=str(args.get("title") or ""),
            headers=args.get("headers") if isinstance(args.get("headers"), list) else None,
            rows=args.get("rows") if isinstance(args.get("rows"), list) else None,
            append_to_existing=bool(args.get("append_to_existing")),
            overwrite=bool(args.get("overwrite")),
            expected_rows=args.get("expected_rows") if isinstance(args.get("expected_rows"), dict) and args.get("expected_rows") else None,
        )
        audit = res.get("verification") or {}
        audit_note = (
            f"公式核验通过（{audit.get('formula_count', 0)} 个公式已重算）"
            if audit.get("ok", True)
            else f"公式核验发现 {len(audit.get('errors', []))} 项告警"
        )
        return {
            "ok": True,
            "output": f"已成功生成 Excel 工作簿：{res['path']}（{res['size_human']}，工作表：{', '.join(res['sheets'])}，共 {res['total_rows']} 行数据；{audit_note}）",
            "metadata": res,
        }

    if tool_name == "office_excel_analyze":
        res = analyze_excel(
            path=str(args.get("path") or ""),
            sheet=str(args.get("sheet") or "") or None,
            expected_rows=args.get("expected_rows") if isinstance(args.get("expected_rows"), dict) and args.get("expected_rows") else None,
        )
        audit = res["formula_audit"]
        err_cnt = len(audit["errors"])
        audit_status = "通过" if audit["ok"] else f"发现 {err_cnt} 项问题"
        lines = [
            f"Excel 分析完成：{res['path']}（{res['size_human']}，{res['sheet_count']} 个工作表，{audit['formula_count']} 个公式）",
            f"公式与引用校验：{audit_status}（引擎：{audit['recalc_engine']}）",
        ]
        for sh in res["sheets"]:
            lines.append(f"- 工作表 `{sh['name']}`：{sh['data_rows']} 行数据，{sh['max_column']} 列，{sh['charts_count']} 个图表")
        return {"ok": True, "output": "\n".join(lines), "metadata": res}

    if tool_name == "office_excel_edit":
        res = edit_excel(
            path=str(args.get("path") or ""),
            operations=args.get("operations") if isinstance(args.get("operations"), list) else [],
            output_path=args.get("output_path") or None,
            overwrite=bool(args.get("overwrite")),
            dry_run=bool(args.get("dry_run")),
            expected_rows=args.get("expected_rows") if isinstance(args.get("expected_rows"), dict) and args.get("expected_rows") else None,
        )
        if res.get("dry_run"):
            return {
                "ok": True,
                "output": f"[预览模式 · 未写入磁盘] 计划输出：{res['planned_output_path']}（{len(res.get('changes', []))} 项变更）\n{res.get('unified_diff', '')}",
                "metadata": res,
            }
        return {
            "ok": True,
            "output": f"已更新 Excel 工作簿：{res['path']}（{res['size_human']}，共应用 {res['applied_operations']} 项修改）",
            "metadata": res,
        }

    if tool_name == "office_ppt_create":
        res = create_ppt(
            path=args.get("path"),
            title=str(args.get("title") or ""),
            subtitle=str(args.get("subtitle") or ""),
            slides=args.get("slides") if isinstance(args.get("slides"), list) else [],
            theme=str(args.get("theme") or "modern_blue"),
            overwrite=bool(args.get("overwrite")),
        )
        return {
            "ok": True,
            "output": f"已成功生成 PowerPoint 演示文稿：{res['path']}（{res['size_human']}，共 {res['slides']} 页）",
            "metadata": res,
        }

    if tool_name == "office_ppt_edit":
        res = edit_ppt(
            path=str(args.get("path") or ""),
            operations=args.get("operations") if isinstance(args.get("operations"), list) else [],
            output_path=args.get("output_path") or None,
            overwrite=bool(args.get("overwrite")),
            dry_run=bool(args.get("dry_run")),
        )
        if res.get("dry_run"):
            return {
                "ok": True,
                "output": f"[预览模式 · 未写入磁盘] 计划输出：{res['planned_output_path']}（{len(res.get('changes', []))} 项变更）\n{res.get('unified_diff', '')}",
                "metadata": res,
            }
        return {
            "ok": True,
            "output": f"已更新 PowerPoint 演示文稿：{res['path']}（{res['size_human']}，共 {res['slides']} 页，应用 {res['applied_operations']} 项修改）",
            "metadata": res,
        }

    if tool_name == "office_pdf_create":
        res = create_pdf(
            path=args.get("path"),
            title=str(args.get("title") or ""),
            subtitle=str(args.get("subtitle") or ""),
            content=str(args.get("content") or ""),
            html=str(args.get("html") or ""),
            sections=args.get("sections") if isinstance(args.get("sections"), list) else None,
            source_docx=str(args.get("source_docx") or ""),
            page_size=str(args.get("page_size") or "A4"),
            overwrite=bool(args.get("overwrite")),
        )
        return {
            "ok": True,
            "output": f"已成功生成 PDF 文档：{res['path']}（{res['size_human']}，共 {res['pages']} 页，引擎：{res['engine']}）",
            "metadata": res,
        }

    if tool_name == "office_pdf_edit":
        cs_val = args.get("chunk_size")
        res = edit_pdf(
            path=args.get("path") or None,
            operation=str(args.get("operation") or ""),
            output_path=args.get("output_path") or None,
            input_paths=args.get("input_paths") if isinstance(args.get("input_paths"), list) else None,
            pages=args.get("pages"),
            ranges=args.get("ranges") if isinstance(args.get("ranges"), list) and args.get("ranges") else None,
            chunk_size=int(cs_val) if cs_val not in (None, "", 0) else None,
            text=str(args.get("text") or ""),
            new_text=str(args.get("new_text") or ""),
            angle=int(args.get("angle") or 90),
            x=float(args.get("x") or 72.0),
            y=float(args.get("y") or 72.0),
            font_size=float(args.get("font_size") or 12.0),
            color=str(args.get("color") or "#1E293B"),
            page=int(args["page"]) if args.get("page") not in (None, "", 0) else None,
            metadata=args.get("metadata") if isinstance(args.get("metadata"), dict) else None,
            overwrite=bool(args.get("overwrite")),
            dry_run=bool(args.get("dry_run")),
        )
        if res.get("dry_run"):
            return {
                "ok": True,
                "output": f"[预览模式 · 未写入磁盘] PDF `{res['operation']}` 计划输出：{res['planned_output_path']}\n{res.get('unified_diff', '')}",
                "metadata": res,
            }
        summary_path = res.get("path") or res.get("output_dir") or ""
        if res.get("split_count", 0) > 1:
            extra = f"（共拆分生成 {res['split_count']} 个文件，合计 {res['pages']} 页）"
        elif res.get("size_human"):
            extra = f"（{res['size_human']}，{res['pages']} 页）"
        else:
            extra = f"（提取 {res.get('count', 0)} 张图片）"
        return {
            "ok": True,
            "output": f"PDF 操作 `{res['operation']}` 已完成：{summary_path}{extra}",
            "metadata": res,
        }

    if tool_name == "office_read":
        page_val = args.get("page")
        res = read_office_file(
            path=str(args.get("path") or ""),
            page=int(page_val) if page_val not in (None, "", 0) else None,
            sheet=str(args.get("sheet") or "") or None,
        )
        head = f"文件：{res['path']}（{res['format']}，{res['size_human']}）"
        if res.get("pages"):
            head += f" · 共 {res['pages']} 页"
        elif res.get("sheets"):
            head += f" · 工作表：{', '.join(res['sheets'])}"
        elif res.get("slides"):
            head += f" · 共 {res['slides']} 页幻灯片"
        return {
            "ok": True,
            "output": f"{head}\n\n{res.get('text') or ''}",
            "metadata": {k: v for k, v in res.items() if k != "text"},
        }

    if tool_name == "office_batch_compare":
        res = batch_summarize_and_compare(
            paths=list(args.get("paths") or []),
            mode=str(args.get("mode") or "compare"),
            focus=str(args.get("focus") or ""),
            max_chars_per_doc=int(args.get("max_chars_per_doc") or 8000),
        )
        return {"ok": True, "output": res["markdown_report"], "metadata": res}

    if tool_name == "office_batch_ocr":
        res = batch_ocr(
            paths=list(args.get("paths") or []),
            pages=args.get("pages") or "all",
            lang=str(args.get("lang") or "chi_sim+eng"),
            output_format=str(args.get("output_format") or "json"),
            output_path=args.get("output_path") or None,
            overwrite=bool(args.get("overwrite")),
        )
        head = f"批量 OCR 完成：共处理 {res['total_files']} 个文件、{res['total_pages_processed']} 页（来源统计：{res['sources_summary']}）"
        if res.get("output_path"):
            head += f"\n已导出至：{res['output_path']}（{res['size_human']}）"
        return {"ok": True, "output": f"{head}\n\n{res['combined_text']}", "metadata": res}

    if tool_name == "office_text_export":
        res = export_text_document(
            path=args.get("path") or None,
            content=args.get("content") if (args.get("content") not in (None, "") or not args.get("path")) else None,
            output_path=args.get("output_path") or None,
            encoding=str(args.get("encoding") or "utf-8"),
            line_ending=str(args.get("line_ending") or "lf"),
            delimiter=str(args["delimiter"]) if args.get("delimiter") not in (None, "") else None,
            overwrite=bool(args.get("overwrite")),
            dry_run=bool(args.get("dry_run")),
        )
        if res.get("dry_run"):
            return {
                "ok": True,
                "output": f"[预览模式 · 未写入磁盘] 计划导出：{res['planned_output_path']}（编码：{res['after_summary']['encoding']}）\n{res.get('unified_diff', '')}",
                "metadata": res,
            }
        return {
            "ok": True,
            "output": f"已导出文本文件：{res['path']}（{res['size_human']}，编码：{res['encoding']}，换行：{res['line_ending']}，已回读校验）",
            "metadata": res,
        }

    if tool_name == "office_image_edit":
        res = edit_image(
            path=args.get("path") or None,
            operations=args.get("operations") if isinstance(args.get("operations"), list) else [],
            output_path=args.get("output_path") or None,
            output_format=args.get("output_format") or None,
            overwrite=bool(args.get("overwrite")),
            dry_run=bool(args.get("dry_run")),
        )
        if res.get("dry_run"):
            return {
                "ok": True,
                "output": f"[预览模式 · 未写入磁盘] 计划输出图片：{res['planned_output_path']}\n{res.get('unified_diff', '')}",
                "metadata": res,
            }
        return {
            "ok": True,
            "output": f"已生成图片副本：{res['path']}（{res['width']}x{res['height']} {res['image_format']}，{res['size_human']}）",
            "metadata": res,
        }

    if tool_name == "office_preview_diff":
        res = preview_office_diff(
            path=args.get("path") or None,
            format=args.get("format") or None,
            operation=args.get("operation") or None,
            operations=args.get("operations") if isinstance(args.get("operations"), list) else None,
            output_path=args.get("output_path") or None,
            overwrite=bool(args.get("overwrite")),
            input_paths=args.get("input_paths") if isinstance(args.get("input_paths"), list) else None,
            pages=args.get("pages"),
            ranges=args.get("ranges") if isinstance(args.get("ranges"), list) else None,
            chunk_size=int(args["chunk_size"]) if args.get("chunk_size") not in (None, "", 0) else None,
            text=str(args.get("text") or ""),
            new_text=str(args.get("new_text") or ""),
            angle=int(args.get("angle") or 90),
            page=int(args["page"]) if args.get("page") not in (None, "", 0) else None,
            metadata=args.get("metadata") if isinstance(args.get("metadata"), dict) else None,
            content=args.get("content"),
            encoding=str(args.get("encoding") or "utf-8"),
            line_ending=str(args.get("line_ending") or "lf"),
            delimiter=str(args["delimiter"]) if args.get("delimiter") not in (None, "") else None,
            output_format=args.get("output_format") or None,
        )
        return {
            "ok": True,
            "output": f"[修改前后预览 · 未写入磁盘] 目标：{res['planned_output_path']}\n{res.get('unified_diff', '')}",
            "metadata": res,
        }

    return {"ok": False, "output": f"未知的办公工具：{tool_name}", "metadata": {}}

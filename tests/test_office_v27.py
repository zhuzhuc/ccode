"""Comprehensive v2.7 Office Automation test suite (Issue #24).

Covers with real generated files:
  1. Batch summarization & multi-document comparison (>5 mixed DOCX/XLSX/PPTX/PDF/CSV/MD/TXT)
     with provenance citations, agreements, numeric/value conflict detection, missing_in, and HTTP API.
  2. Excel analysis, expanded charts (bar/line/pie/scatter/area), formula syntax/ref/cycle/error
     detection, safe Python formula recalculator accuracy, row-count verification, and non-destructive edit_excel.
  3. Full 6-format editing matrix:
     - Word run-preserving multi-run replacement + page_setup/spacing/header/footer/insert_at/insert_image/style_preset
     - PDF multi-file split (ranges & chunk_size) + merge/watermark/compress on both tool & /api/files/{id}/pdf-copy
     - Batch OCR multi-page PDF & multi-file images (injectable ocr_fn + no-Tesseract fallback) + TXT/DOCX/PDF export
     - PPTX add/delete/duplicate/reorder/update_title/update_bullets/run-preserving replace/notes/table
     - CSV/MD/TXT encoding-aware export (utf-8-sig BOM, gb18030, utf-16, CRLF, delimiter) + round-trip verification
     - Image create/rotate/resize/zoom/crop/flip/annotate_text/convert (PNG/JPEG/WEBP) via Pillow
  4. Before/after dry_run diff preview across ALL 6 formats (asserting zero disk writes),
     strict copy-by-default (asserting original SHA-256 unchanged even when output_path == source_path),
     and universal reopen verification (_verify_reopen).
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccode import office, web
from ccode.office_advanced import (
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
from ccode.office_suite import (
    OFFICE_TOOL_NAMES,
    create_excel,
    create_pdf,
    create_ppt,
    create_word,
    edit_pdf,
    edit_word,
    execute_office_tool,
)
from ccode.scope import Scope
from ccode.tools import Action, ToolRegistry

HAS_ALL_DEPS = all(
    bool(importlib.util.find_spec(m))
    for m in ("docx", "openpyxl", "pptx", "pymupdf", "PIL")
)

pytestmark = pytest.mark.skipif(
    not HAS_ALL_DEPS,
    reason="Requires python-docx, openpyxl, python-pptx, pymupdf, and Pillow",
)


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ─── 1. Batch Summarization & Multi-Document Comparison (>5 Mixed Formats) ───

def test_batch_summarize_and_compare_seven_mixed_docs_with_provenance(tmp_path: Path):
    # Create 7 documents (>5 cap!) across DOCX, XLSX, PPTX, PDF, CSV, MD, TXT
    doc_a = tmp_path / "proposal_a.docx"
    create_word(
        str(doc_a),
        title="方案甲",
        content=(
            "# 预算与周期\n\n"
            "总预算: 120000\n\n"
            "交付周期: 60天\n\n"
            "核心架构: 微服务架构\n\n"
            "安全合规: ISO27001\n"
        ),
    )

    doc_b = tmp_path / "proposal_b.xlsx"
    create_excel(
        str(doc_b),
        sheets=[{
            "name": "报价单",
            "headers": ["指标", "数值"],
            "rows": [
                ["总预算", 150000],
                ["交付周期", "60天"],
                ["核心架构", "微服务架构"],
                ["运维团队", "12人"],
            ],
        }],
    )

    doc_c = tmp_path / "proposal_c.pdf"
    create_pdf(
        str(doc_c),
        title="方案丙说明",
        content=(
            "# 预算与交付\n\n"
            "总预算: 135000\n\n"
            "交付周期: 60天\n\n"
            "核心架构: 单体架构\n"
        ),
    )

    doc_d = tmp_path / "proposal_d.pptx"
    create_ppt(
        str(doc_d),
        title="方案丁汇报",
        slides=[{
            "title": "核心指标",
            "bullets": ["总预算: 120000", "交付周期: 60天", "灾备方案: 异地双活"],
        }],
    )

    doc_e = tmp_path / "proposal_e.csv"
    doc_e.write_text("指标,数值\n总预算,120000\n交付周期,60天\n", encoding="utf-8")

    doc_f = tmp_path / "proposal_f.md"
    doc_f.write_text(
        "# 评审纪要\n\n- 总预算: 180000\n- 交付周期: 60天\n- 测试覆盖率: 95%\n",
        encoding="utf-8",
    )

    doc_g = tmp_path / "proposal_g.txt"
    doc_g.write_text(
        "总预算: 120000\n交付周期: 60天\n核心架构: 微服务架构\n",
        encoding="utf-8",
    )

    paths = [str(p) for p in (doc_a, doc_b, doc_c, doc_d, doc_e, doc_f, doc_g)]
    res = batch_summarize_and_compare(paths, mode="compare", focus="总预算")

    assert res["document_count"] == 7
    assert len(res["documents"]) == 7

    # Every document must have summary points with explicit provenance citations
    for doc_item in res["documents"]:
        assert doc_item["summary_points"], f"missing summary points for {doc_item['file']}"
        pt = doc_item["summary_points"][0]
        assert "[" in pt["citation"] and doc_item["file"] in pt["citation"]
        assert pt["sources"] and pt["sources"][0]["file"] == doc_item["file"]
        assert pt["sources"][0]["location"]
        assert pt["sources"][0]["quote"]

    # Check format-specific provenance locations (e.g. PDF p.1, XLSX sheet!row, PPTX slide)
    by_file = {d["file"]: d for d in res["documents"]}
    assert any("p.1" in p["location"] for p in by_file["proposal_c.pdf"]["summary_points"])
    assert any("报价单!row" in p["location"] for p in by_file["proposal_b.xlsx"]["summary_points"])
    assert any("slide" in p["location"] for p in by_file["proposal_d.pptx"]["summary_points"])

    # Agreement on 交付周期 = 60天 across all 7 documents
    agreements_by_topic = {a["topic"]: a for a in res["agreements"]}
    assert "交付周期" in agreements_by_topic
    assert len(agreements_by_topic["交付周期"]["files"]) == 7
    assert agreements_by_topic["交付周期"]["value"] == "60天"

    # Numeric conflict on 总预算 (120000 vs 150000 vs 135000 vs 180000)
    diffs_by_topic = {d["topic"]: d for d in res["differences"]}
    assert "总预算" in diffs_by_topic
    budget_diff = diffs_by_topic["总预算"]
    assert budget_diff["kind"] == "numeric_conflict"
    assert budget_diff["min_value"] == 120000.0
    assert budget_diff["max_value"] == 180000.0
    assert len(budget_diff["sources"]) == 7

    # Missing coverage detected (e.g., 运维团队 only in proposal_b.xlsx)
    missing_topics = {m["topic"]: m for m in res["missing_in"]}
    assert "运维团队" in missing_topics
    assert "proposal_b.xlsx" in missing_topics["运维团队"]["present_in"]
    assert "proposal_a.docx" in missing_topics["运维团队"]["missing_in"]

    # Markdown report contains tables and citations
    md = res["markdown_report"]
    assert "| 文档 | 格式 | 大小 |" in md
    assert "总预算" in md and "proposal_b.xlsx" in md

    # Also test via tool dispatcher AND HTTP POST /api/office/batch-compare
    tool_res = execute_office_tool("office_batch_compare", {"paths": paths, "focus": "总预算"})
    assert tool_res["ok"] is True and tool_res["metadata"]["document_count"] == 7

    with TestClient(web.app) as client:
        resp = client.post("/api/office/batch-compare", json={"paths": paths, "focus": "总预算"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["document_count"] == 7
        assert any(d["topic"] == "总预算" for d in body["differences"])


# ─── 2. Excel Formula Verification, Safe Recalc, Charts & Non-Destructive Edit ──

def test_excel_formula_validation_recalc_and_error_detection(tmp_path: Path):
    from openpyxl import Workbook

    # A. Valid multi-sheet workbook with formulas across sheets
    valid_path = tmp_path / "financials.xlsx"
    wb = Workbook()
    ws_data = wb.active
    ws_data.title = "Sales Data"
    ws_data.append(["Category", "Qty", "Price", "Subtotal"])
    ws_data.append(["Apple", 10, 5, "=B2*C2"])
    ws_data.append(["Banana", 20, 3, "=B3*C3"])
    ws_data.append(["Apple", 5, 6, "=B4*C4"])
    ws_data.append(["Cherry", -4, 2, "=ABS(B5)*C5"])

    ws_sum = wb.create_sheet("Summary")
    ws_sum.append(["Metric", "Formula"])
    ws_sum.append(["Total", "=SUM('Sales Data'!D2:D5)"])
    ws_sum.append(["Average", "=ROUND(AVERAGE('Sales Data'!D2:D5), 2)"])
    ws_sum.append(["Min", "=MIN('Sales Data'!D2:D5)"])
    ws_sum.append(["Max", "=MAX('Sales Data'!D2:D5)"])
    ws_sum.append(["Count", "=COUNT('Sales Data'!D2:D5)"])
    ws_sum.append(["CountA", "=COUNTA('Sales Data'!A2:A5)"])
    ws_sum.append(["AppleSum", '=SUMIF(\'Sales Data\'!A2:A5, "Apple", \'Sales Data\'!D2:D5)'])
    ws_sum.append(["AppleCount", '=COUNTIF(\'Sales Data\'!A2:A5, "Apple")'])
    ws_sum.append(["Product", "=PRODUCT(2, 3, 4)"])
    ws_sum.append(["Median", "=MEDIAN('Sales Data'!D2:D5)"])
    ws_sum.append(["Status", '=IF(B2>100, "PASS", "LOW")'])
    ws_sum.append(["Power", "=2^3 + 1"])
    wb.save(valid_path)

    audit = validate_and_evaluate_workbook(
        valid_path,
        expected_rows={"Sales Data": 5, "Summary": 13},
    )
    assert audit["ok"] is True
    assert audit["errors"] == []
    assert audit["recalc_engine"] == "python-evaluator"
    ev = audit["evaluated_values"]
    assert ev["Sales Data!D2"] == 50
    assert ev["Sales Data!D3"] == 60
    assert ev["Sales Data!D4"] == 30
    assert ev["Sales Data!D5"] == 8
    assert ev["Summary!B2"] == 148
    assert ev["Summary!B3"] == 37
    assert ev["Summary!B4"] == 8
    assert ev["Summary!B5"] == 60
    assert ev["Summary!B6"] == 4
    assert ev["Summary!B7"] == 4
    assert ev["Summary!B8"] == 80
    assert ev["Summary!B9"] == 2
    assert ev["Summary!B10"] == 24
    assert ev["Summary!B11"] == 40
    assert ev["Summary!B12"] == "PASS"
    assert ev["Summary!B13"] == 9

    # Row-count mismatch check
    bad_rows_audit = validate_and_evaluate_workbook(valid_path, expected_rows={"Sales Data": 99})
    assert bad_rows_audit["ok"] is False
    assert len(bad_rows_audit["row_count_mismatches"]) == 1

    # B. Analyze Excel returns numeric stats computed from evaluated formulas too!
    analysis = analyze_excel(str(valid_path))
    sales_info = next(s for s in analysis["sheets"] if s["name"] == "Sales Data")
    subtotal_col = next(c for c in sales_info["columns"] if c["header"] == "Subtotal")
    assert subtotal_col["numeric_count"] == 4
    assert subtotal_col["sum"] == 148.0
    assert subtotal_col["avg"] == 37.0
    assert subtotal_col["min"] == 8.0
    assert subtotal_col["max"] == 60.0

    # C. Broken workbook: syntax error, missing sheet ref, circular ref, error token, div-by-zero
    broken_path = tmp_path / "broken.xlsx"
    wb_bad = Workbook()
    ws = wb_bad.active
    ws.title = "Audit"
    ws["A1"] = "=B1+1"                # cycle A1 <-> B1
    ws["B1"] = "=A1+1"                # cycle
    ws["A2"] = "=SUM(A1:A2"           # unbalanced paren syntax error
    ws["A3"] = "=BOGUSFUNC(1,2)"      # unknown function #NAME?
    ws["A4"] = "=NoSuchSheet!A1"      # non-existent sheet #REF!
    ws["A5"] = "=10/0"                # #DIV/0! evaluation error
    ws["A6"] = "#REF!"                # static error token
    ws["A7"] = "=ZZZZZ9999999"        # out-of-bounds coord
    wb_bad.save(broken_path)

    bad_audit = validate_and_evaluate_workbook(broken_path)
    assert bad_audit["ok"] is False
    assert len(bad_audit["circular_references"]) >= 1
    assert len(bad_audit["syntax_errors"]) >= 2
    assert len(bad_audit["reference_errors"]) >= 2
    assert len(bad_audit["error_cells"]) >= 1
    assert any(e["code"] == "#DIV/0!" for e in bad_audit["evaluation_errors"])


def test_excel_expanded_charts_and_nondestructive_edit(tmp_path: Path):
    from openpyxl import load_workbook

    # Test all 5 chart types in create_excel: bar, line, pie, scatter, area
    for chart_type in ("bar", "line", "pie", "scatter", "area"):
        out = tmp_path / f"chart_{chart_type}.xlsx"
        res = create_excel(
            str(out),
            sheets=[{
                "name": "Metrics",
                "headers": ["X", "SeriesA", "SeriesB"],
                "rows": [
                    [1, 10, 20],
                    [2, 25, 30],
                    [3, 40, "=B4+C3"],
                ],
                "chart": {
                    "type": chart_type,
                    "title": f"{chart_type.upper()} Chart",
                    "x_title": "Step",
                    "y_title": "Value",
                    "legend": "b",
                    "category": 1,
                    "values": [2] if chart_type == "pie" else [2, 3],
                },
            }],
        )
        assert res["reopen_verified"] is True
        assert res["verification"]["ok"] is True
        assert res["verification"]["evaluated_values"]["Metrics!C4"] == 70
        wb = load_workbook(out)
        try:
            assert len(wb["Metrics"]._charts) == 1
        finally:
            wb.close()

    # Non-destructive edit_excel preserves untouched sheets, styling, and original file
    multi = tmp_path / "multi.xlsx"
    create_excel(
        str(multi),
        sheets=[
            {"name": "Data", "headers": ["Item", "Status", "Amount"], "rows": [
                ["A", "keep", 10],
                ["B", "drop", 99],
                ["C", "keep", 30],
            ]},
            {"name": "Untouched", "headers": ["Key", "Val"], "rows": [["KeepMe", 777]]},
        ],
    )
    orig_sha = _sha256(multi)

    ed = edit_excel(
        str(multi),
        operations=[
            {"op": "filter_rows", "sheet": "Data", "column": "Status", "equals": "keep", "mode": "keep"},
            {"op": "append_rows", "sheet": "Data", "rows": [["D", "keep", 60]]},
            {"op": "set_cells", "sheet": "Data", "cells": {"A5": "Total"}},
            {"op": "add_formulas", "sheet": "Data", "formulas": {"C5": "=SUM(C2:C4)"}},
            {"op": "add_chart", "sheet": "Data", "chart": {
                "type": "area", "title": "Amounts", "x_title": "Item", "y_title": "Amount",
                "category": 1, "values": [3], "start_row": 2, "end_row": 4, "position": "E2",
            }},
        ],
    )
    assert _sha256(multi) == orig_sha
    assert ed["original_preserved"] is True
    assert ed["original_sha256"] == orig_sha
    assert ed["reopen_verified"] is True
    assert Path(ed["path"]) != multi
    assert ed["verification"]["ok"] is True
    assert ed["verification"]["evaluated_values"]["Data!C5"] == 100

    # Verify Untouched sheet is 100% preserved
    wb_after = load_workbook(ed["path"])
    try:
        assert "Untouched" in wb_after.sheetnames
        assert wb_after["Untouched"]["A2"].value == "KeepMe"
        assert wb_after["Untouched"]["B2"].value == 777
        assert len(wb_after["Data"]._charts) == 1
    finally:
        wb_after.close()


# ─── 3. Full 6-Format Completeness Tests ──────────────────────────────────────

def test_word_run_preserving_replace_and_layout_operations(tmp_path: Path):
    from docx import Document
    from docx.shared import RGBColor
    from PIL import Image

    # Build a Word doc with styled multi-run paragraph
    src = tmp_path / "styled.docx"
    doc = Document()
    p = doc.add_paragraph()
    r1 = p.add_run("Project ")
    r1.bold = True
    r1.font.color.rgb = RGBColor(0xDC, 0x26, 0x26)
    r2 = p.add_run("Alpha")
    r2.italic = True
    r3 = p.add_run(" Release")
    r3.bold = False
    doc.add_paragraph("Second paragraph body text.")
    doc.save(src)
    orig_sha = _sha256(src)

    # Create a tiny local PNG to insert
    img_path = tmp_path / "logo.png"
    Image.new("RGB", (120, 60), (37, 99, 235)).save(img_path)

    res = edit_word(
        str(src),
        operations=[
            # Replacement spanning across r1 ("Project ") and r2 ("Alpha")!
            {"op": "replace_text", "old_text": "Project Alpha", "new_text": "System Omega"},
            {"op": "page_setup", "orientation": "landscape", "margins_cm": {"top": 1.8, "bottom": 1.8, "left": 2.0, "right": 2.0}},
            {"op": "line_spacing", "value": 1.5},
            {"op": "paragraph_spacing", "space_before_pt": 4, "space_after_pt": 8},
            {"op": "header_text", "text": "Confidential Header"},
            {"op": "footer_text", "text": "Page Footer 2026"},
            {"op": "insert_at", "index": 1, "kind": "heading", "level": 2, "text": "Inserted Middle Heading"},
            {"op": "insert_at", "index": 2, "kind": "table", "headers": ["K", "V"], "rows": [["Mode", "v2.7"]]},
            {"op": "insert_image", "image_path": str(img_path), "width_cm": 5.0},
            {"op": "style_preset", "preset": "academic"},
        ],
    )
    assert _sha256(src) == orig_sha
    assert res["original_preserved"] is True
    assert res["reopen_verified"] is True

    edited = Document(res["path"])
    # Check multi-run replacement preserved run 0's bold + red color AND run 2's text!
    p0 = edited.paragraphs[0]
    assert p0.text == "System Omega Release"
    assert p0.runs[0].bold is True
    assert str(p0.runs[0].font.color.rgb) == "DC2626"
    # Check landscape orientation, header, footer, inserted heading, inserted table, and inline image
    sec0 = edited.sections[0]
    assert sec0.page_width > sec0.page_height
    assert "Confidential Header" in sec0.header.paragraphs[0].text
    assert "Page Footer 2026" in sec0.footer.paragraphs[0].text
    assert edited.paragraphs[1].text == "Inserted Middle Heading"
    assert len(edited.tables) == 1 and edited.tables[0].cell(1, 1).text == "v2.7"
    assert len(edited.inline_shapes) == 1


def test_pdf_multi_file_split_and_file_api_pdf_copy(tmp_path: Path, monkeypatch):
    import pymupdf

    # Generate a 5-page PDF
    src_pdf = tmp_path / "five_pages.pdf"
    with pymupdf.open() as d:
        for i in range(1, 6):
            pg = d.new_page()
            pg.insert_text((72, 72), f"Page Number {i}", fontsize=20)
        d.save(src_pdf)
    orig_sha = _sha256(src_pdf)

    # 1. Split by ranges: ["1-2", "3-5"]
    res_ranges = edit_pdf(str(src_pdf), operation="split", ranges=["1-2", "3-5"])
    assert _sha256(src_pdf) == orig_sha
    assert res_ranges["split_count"] == 2
    assert len(res_ranges["output_files"]) == 2
    assert [f["pages"] for f in res_ranges["output_files"]] == [2, 3]
    assert all(f["reopen_verified"] for f in res_ranges["output_files"])
    with pymupdf.open(res_ranges["output_files"][0]["path"]) as p1:
        assert "Page Number 1" in p1[0].get_text() and "Page Number 2" in p1[1].get_text()

    # 2. Split by chunk_size=2 -> [2, 2, 1]
    res_chunk = edit_pdf(str(src_pdf), operation="split", chunk_size=2)
    assert res_chunk["split_count"] == 3
    assert [f["pages"] for f in res_chunk["output_files"]] == [2, 2, 1]
    assert all(f["reopen_verified"] for f in res_chunk["output_files"])

    # 3. HTTP /api/files/{file_id}/pdf-copy supports split (multi-file), watermark, compress, merge
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(web, "UPLOAD_DIR", uploads_dir)
    monkeypatch.setattr(web, "UPLOAD_INDEX_PATH", uploads_dir / "index.db")
    monkeypatch.setattr(web, "files", {})
    monkeypatch.setattr(web, "_FILE_STORE_READY", False)

    with TestClient(web.app) as client:
        up1 = client.post("/api/upload", files={"file": ("doc1.pdf", src_pdf.read_bytes())})
        assert up1.status_code == 200
        fid1 = up1.json()["file_id"]

        # Multi-split via pdf-copy
        r_sp = client.post(f"/api/files/{fid1}/pdf-copy", json={"action": "split", "ranges": ["1-2", "3-5"]})
        assert r_sp.status_code == 200
        sp_body = r_sp.json()
        assert sp_body["split_count"] == 2 and len(sp_body["copies"]) == 2

        # Watermark via pdf-copy
        r_wm = client.post(f"/api/files/{fid1}/pdf-copy", json={"action": "watermark", "text": "DRAFT"})
        assert r_wm.status_code == 200
        wm_id = r_wm.json()["file_id"]
        assert wm_id != fid1

        # Compress via pdf-copy
        r_cp = client.post(f"/api/files/{fid1}/pdf-copy", json={"action": "compress"})
        assert r_cp.status_code == 200

        # Merge via pdf-copy
        r_mg = client.post(f"/api/files/{fid1}/pdf-copy", json={"action": "merge", "merge_file_ids": [wm_id]})
        assert r_mg.status_code == 200
        mg_id = r_mg.json()["file_id"]
        with pymupdf.open(web.files[mg_id].file_path) as merged_doc:
            assert len(merged_doc) == 10


def test_batch_ocr_multipage_multifile_fallback_and_exports(tmp_path: Path, monkeypatch):
    import pymupdf
    from PIL import Image

    # Create a 3-page PDF with embedded text + a standalone PNG image
    pdf_p = tmp_path / "scan_multi.pdf"
    with pymupdf.open() as d:
        for i in range(1, 4):
            d.new_page().insert_text((60, 80), f"Embedded Line Page {i}", fontsize=16)
        d.save(pdf_p)

    img_p = tmp_path / "receipt.png"
    Image.new("RGB", (200, 80), (255, 255, 255)).save(img_p)

    # 1. Deterministic injected ocr_fn across PDF page range "1,3" + image, exporting to txt, docx, pdf
    def fake_ocr(img_bytes: bytes, *, lang: str, page: int, path: str) -> str:
        assert len(img_bytes) > 50
        return f"OCR[{Path(path).name}:p{page}:{lang}]"

    for fmt in ("txt", "docx", "pdf"):
        out_file = tmp_path / f"ocr_out.{fmt}"
        res = batch_ocr(
            [str(pdf_p), str(img_p)],
            pages="1,3",
            lang="chi_sim+eng",
            output_format=fmt,
            output_path=str(out_file),
            ocr_fn=fake_ocr,
        )
        assert res["total_files"] == 2
        assert res["total_pages_processed"] == 3  # pages 1 & 3 of PDF + 1 image
        assert res["sources_summary"] == {"ocr": 3}
        assert res["reopen_verified"] is True
        assert Path(res["output_path"]).is_file()
        assert "OCR[scan_multi.pdf:p1:chi_sim+eng]" in res["combined_text"]
        assert "OCR[scan_multi.pdf:p3:chi_sim+eng]" in res["combined_text"]
        assert "OCR[receipt.png:p1:chi_sim+eng]" in res["combined_text"]

    # 2. When Tesseract binary is unavailable: graceful embedded_text fallback for PDF, explicit unavailable for image (never fabricated!)
    monkeypatch.setattr("ccode.office_advanced._find_tesseract_exe", lambda: None)
    fb = batch_ocr([str(pdf_p), str(img_p)], pages="1-2")
    pdf_items = [x for x in fb["items"] if x["file"] == "scan_multi.pdf"]
    img_items = [x for x in fb["items"] if x["file"] == "receipt.png"]
    assert all(x["source"] == "embedded_text" and "Embedded Line Page" in x["text"] for x in pdf_items)
    assert img_items[0]["source"] == "unavailable" and img_items[0]["text"] == ""


def test_ppt_page_level_editing_and_run_preserving_replace(tmp_path: Path):
    from pptx import Presentation

    src = tmp_path / "deck.pptx"
    create_ppt(
        str(src),
        title="Cover Title",
        slides=[
            {"title": "Slide One", "bullets": ["Item Alpha", "Item Beta"], "notes": "Note 1"},
            {"title": "Slide Two", "bullets": ["Item Gamma"]},
        ],
    )
    orig_sha = _sha256(src)

    res = edit_ppt(
        str(src),
        operations=[
            {"op": "add_slide", "title": "Added Slide", "bullets": ["New Point"], "notes": "Added note"},
            {"op": "duplicate_slide", "slide": 2},
            {"op": "update_title", "slide": 2, "title": "Updated Slide One"},
            {"op": "update_bullets", "slide": 2, "bullets": ["Refined A", "Refined B"]},
            {"op": "replace_text", "old_text": "Gamma", "new_text": "Delta"},
            {"op": "set_notes", "slide": 2, "notes": "Updated speaker note"},
            {"op": "add_table", "slide": 5, "headers": ["Col1", "Col2"], "rows": [["R1", "100"]]},
            {"op": "delete_slide", "slide": 3},  # delete duplicated slide
            {"op": "reorder_slides", "order": [1, 4, 2, 3]},
        ],
    )
    assert _sha256(src) == orig_sha
    assert res["original_preserved"] is True
    assert res["reopen_verified"] is True
    assert res["slides"] == 4

    prs = Presentation(res["path"])
    assert len(prs.slides) == 4
    # Slide 2 after reorder was slide 4 ("Added Slide") with the added table!
    s2_texts = "\n".join(sh.text for sh in prs.slides[1].shapes if sh.has_text_frame)
    assert "Added Slide" in s2_texts
    assert any(sh.has_table for sh in prs.slides[1].shapes)
    # Slide 3 after reorder was original slide 2 ("Updated Slide One") with updated bullets & notes
    s3_texts = "\n".join(sh.text for sh in prs.slides[2].shapes if sh.has_text_frame)
    assert "Updated Slide One" in s3_texts and "Refined A" in s3_texts
    assert prs.slides[2].notes_slide.notes_text_frame.text == "Updated speaker note"
    # Slide 4 after reorder had Gamma -> Delta
    s4_texts = "\n".join(sh.text for sh in prs.slides[3].shapes if sh.has_text_frame)
    assert "Delta" in s4_texts and "Gamma" not in s4_texts


def test_text_encoding_export_round_trip_and_office_md_txt_support(tmp_path: Path):
    # Verify .md and .txt are in office.FORMATS and readable via office_read
    assert ".md" in office.FORMATS and ".txt" in office.FORMATS
    md_src = tmp_path / "notes.md"
    md_src.write_text("# 项目说明\n\n中文内容与数值 100。\n", encoding="utf-8")
    read_md = execute_office_tool("office_read", {"path": str(md_src)})
    assert read_md["ok"] is True and "项目说明" in read_md["output"]

    # CSV encoding exports: utf-8-sig (with BOM), gb18030, utf-16, CRLF + semicolon delimiter
    csv_src = tmp_path / "sales.csv"
    csv_src.write_text("城市,销售额\n上海,1200\n北京,1500\n", encoding="utf-8")
    orig_sha = _sha256(csv_src)

    r_bom = export_text_document(str(csv_src), encoding="utf-8-sig", line_ending="crlf", delimiter=";")
    assert _sha256(csv_src) == orig_sha
    assert r_bom["original_preserved"] is True
    assert r_bom["reopen_verified"] is True
    assert r_bom["has_utf8_bom"] is True
    bom_bytes = Path(r_bom["path"]).read_bytes()
    assert bom_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" in bom_bytes
    assert "城市;销售额" in bom_bytes.decode("utf-8-sig")

    for enc in ("gb18030", "gbk", "utf-16"):
        out_p = tmp_path / f"sales_{enc}.csv"
        r_enc = export_text_document(str(csv_src), output_path=str(out_p), encoding=enc)
        assert r_enc["reopen_verified"] is True
        assert r_enc["encoding"] == enc
        decoded = Path(r_enc["path"]).read_bytes().decode(enc)
        assert "上海" in decoded and "北京" in decoded


def test_image_create_and_edit_pipeline(tmp_path: Path):
    from PIL import Image

    # 1. Create a new image canvas via Pillow
    base_png = tmp_path / "canvas.png"
    c_res = edit_image(
        None,
        operations=[
            {"op": "create", "width": 300, "height": 200, "color": "#1E3A5F"},
            {"op": "annotate_text", "text": "v2.7", "x": 20, "y": 20, "color": "#FFFFFF", "font_size": 24},
        ],
        output_path=str(base_png),
    )
    assert c_res["reopen_verified"] is True
    assert c_res["width"] == 300 and c_res["height"] == 200
    orig_sha = _sha256(base_png)

    # 2. Rotate, zoom, crop, flip, convert to JPEG & WEBP (copy-by-default!)
    e_res = edit_image(
        str(base_png),
        operations=[
            {"op": "rotate", "degrees": 90, "expand": True},     # 200 x 300
            {"op": "zoom", "scale": 0.5},                         # 100 x 150
            {"op": "crop", "box": [10, 10, 90, 130]},             # 80 x 120
            {"op": "flip", "direction": "horizontal"},
            {"op": "convert", "format": "JPEG"},
        ],
    )
    assert _sha256(base_png) == orig_sha
    assert e_res["original_preserved"] is True
    assert e_res["reopen_verified"] is True
    assert e_res["image_format"] == "JPEG"
    assert e_res["width"] == 80 and e_res["height"] == 120
    with Image.open(e_res["path"]) as chk:
        assert chk.size == (80, 120) and chk.format == "JPEG"

    w_res = edit_image(
        str(base_png),
        operations=[{"op": "resize", "width": 150}, {"op": "convert", "format": "WEBP"}],
    )
    assert w_res["reopen_verified"] is True and w_res["image_format"] == "WEBP"
    assert w_res["width"] == 150 and w_res["height"] == 100


# ─── 4. Dry-Run Preview Across All 6 Formats, Copy-by-Default & Reopen Verification ──

def test_dry_run_preview_zero_disk_writes_and_copy_safety_all_six_formats(tmp_path: Path):
    from PIL import Image

    # Prepare one sample file for each of the 6 formats
    f_docx = tmp_path / "sample.docx"
    create_word(str(f_docx), title="Doc", content="Old Word Text")

    f_xlsx = tmp_path / "sample.xlsx"
    create_excel(str(f_xlsx), headers=["K", "V"], rows=[["A", 10]])

    f_pptx = tmp_path / "sample.pptx"
    create_ppt(str(f_pptx), title="Deck", slides=[{"title": "Old Slide", "bullets": ["B1"]}])

    f_pdf = tmp_path / "sample.pdf"
    create_pdf(str(f_pdf), title="PDF", content="Original PDF Token")

    f_csv = tmp_path / "sample.csv"
    f_csv.write_text("name,val\nalice,1\n", encoding="utf-8")

    f_png = tmp_path / "sample.png"
    Image.new("RGB", (100, 80), (10, 20, 30)).save(f_png)

    before_files = sorted(p.name for p in tmp_path.iterdir())
    before_hashes = {p.name: _sha256(p) for p in tmp_path.iterdir()}

    # Call preview_office_diff (dry_run=True) across ALL 6 formats
    previews = [
        preview_office_diff(path=str(f_docx), operations=[{"op": "replace_text", "old_text": "Old Word", "new_text": "New Word"}]),
        preview_office_diff(path=str(f_xlsx), operations=[{"op": "set_cells", "cells": {"B2": 999}}]),
        preview_office_diff(path=str(f_pptx), operations=[{"op": "update_title", "slide": 2, "title": "New Slide"}]),
        preview_office_diff(path=str(f_pdf), operation="watermark", text="PREVIEW"),
        preview_office_diff(path=str(f_csv), encoding="utf-8-sig", delimiter=";"),
        preview_office_diff(path=str(f_png), operations=[{"op": "resize", "width": 50, "height": 40}]),
    ]

    for pv in previews:
        assert pv["dry_run"] is True
        assert pv["original_preserved"] is True
        assert pv["planned_output_path"]
        assert pv["before_summary"] and pv["after_summary"]
        assert pv["changes"]
        assert isinstance(pv["unified_diff"], str)

    # Assert ZERO disk writes occurred during dry_run across all 6 formats!
    assert sorted(p.name for p in tmp_path.iterdir()) == before_files
    assert {p.name: _sha256(p) for p in tmp_path.iterdir()} == before_hashes

    # Strict copy-by-default: even when output_path == source_path with overwrite=False, original is NEVER modified!
    same_path_res = edit_word(
        str(f_docx),
        output_path=str(f_docx),
        operations=[{"op": "append_paragraph", "text": "Extra"}],
        overwrite=False,
    )
    assert Path(same_path_res["path"]) != f_docx
    assert _sha256(f_docx) == before_hashes["sample.docx"]
    assert same_path_res["original_preserved"] is True

    # safe_copy_output_path auto-increments _edited, _edited_2
    c1 = safe_copy_output_path(f_docx, f_docx, ".docx", overwrite=False)
    assert c1.name.startswith("sample_edited") and c1 != Path(same_path_res["path"])

    # Universal reopen verification rejects corrupted files
    corrupt_docx = tmp_path / "corrupt.docx"
    corrupt_docx.write_bytes(b"not a valid zip or docx")
    with pytest.raises(Exception):
        _verify_reopen(corrupt_docx)

    corrupt_png = tmp_path / "corrupt.png"
    corrupt_png.write_bytes(b"not a valid png")
    with pytest.raises(Exception):
        _verify_reopen(corrupt_png)

    # HTTP /api/office/preview-diff endpoint & ToolRegistry end-to-end check
    with TestClient(web.app) as client:
        r_prev = client.post(
            "/api/office/preview-diff",
            json={"path": str(f_xlsx), "operations": [{"op": "set_cells", "cells": {"B2": 42}}]},
        )
        assert r_prev.status_code == 200
        pv_body = r_prev.json()
        assert pv_body["dry_run"] is True and pv_body["format"] == ".xlsx"
        assert _sha256(f_xlsx) == before_hashes["sample.xlsx"]

    reg = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None, allow_private_networks=True))
    tr = asyncio.run(reg.execute(Action(
        tool="office_excel_analyze",
        reason="verify new tool in ToolRegistry",
        path=str(f_xlsx),
    )))
    assert tr.ok is True and "Excel 分析完成" in tr.output
    for name in (
        "office_batch_compare", "office_excel_analyze", "office_excel_edit",
        "office_batch_ocr", "office_ppt_edit", "office_text_export", "office_image_edit",
    ):
        assert name in OFFICE_TOOL_NAMES

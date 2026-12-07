"""Tests for Word/PDF/Excel/CSV document handling (zero-dependency parsers).

Covers the module directly, the ``analyze_document`` tool through
``ToolRegistry.execute`` (with a temp upload dir), and that the new document
Skills are exposed. Run directly:

    python tests/test_document_analysis.py
"""

from __future__ import annotations

import asyncio
import sys
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ccode import document_analysis as da      # noqa: E402
from ccode.scope import Scope                    # noqa: E402
from ccode.tools import Action, ToolRegistry     # noqa: E402


# --------------------------------------------------------------------------
# Fixtures (minimal but valid office/PDF files, built with stdlib)
# --------------------------------------------------------------------------
def build_docx(path: Path) -> None:
    doc = ('<?xml version="1.0"?><w:document '
           'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
           'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
           '<w:body>'
           '<w:p><w:r><w:t>Hello CCode document.</w:t></w:r></w:p>'
           '<w:p><w:hyperlink r:id="rId1"><w:r><w:t>link</w:t></w:r></w:hyperlink></w:p>'
           '<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>secret hidden text</w:t></w:r></w:p>'
           '<w:p><w:r><w:t>Contact admin@evil.example or visit http://malware.test/x</w:t></w:r></w:p>'
           '</w:body></w:document>')
    core = ('<?xml version="1.0"?><cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Alice</dc:creator>'
            '<dc:title>Quarterly Report</dc:title></cp:coreProperties>')
    rels = ('<?xml version="1.0"?><Relationships '
            'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="http://evil.example/doc" TargetMode="External"/>'
            '</Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("docProps/core.xml", core)
        z.writestr("word/vbaProject.bin", b"MZ fake macro")


def build_xlsx(path: Path) -> None:
    wb = ('<?xml version="1.0"?><workbook '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets>'
          '<sheet name="Public" sheetId="1" r:id="rId1"/>'
          '<sheet name="Hidden" sheetId="2" state="hidden" r:id="rId2"/>'
          '</sheets></workbook>')
    sst = ('<?xml version="1.0"?><sst '
           'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="2" uniqueCount="2">'
           '<si><t>Name</t></si><si><t>Value</t></si></sst>')
    sheet1 = ('<?xml version="1.0"?><worksheet '
              'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
              '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
              '<row r="2"><c r="A2"><v>42</v></c><c r="B2"><f>SUM(A2:A2)</f><v>42</v></c></row>'
              '</sheetData></worksheet>')
    sheet2 = ('<?xml version="1.0"?><worksheet '
              'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
              '<row r="1"><c r="A1"><v>TOPSECRET</v></c></row></sheetData></worksheet>')
    rels = ('<?xml version="1.0"?><Relationships '
            'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/sharedStrings.xml", sst)
        z.writestr("xl/worksheets/sheet1.xml", sheet1)
        z.writestr("xl/worksheets/sheet2.xml", sheet2)
        z.writestr("xl/_rels/workbook.xml.rels", rels)


def build_pdf(path: Path) -> None:
    text = b"BT /F1 12 Tf 72 720 Td (Extracted PDF text hello) Tj ET"
    comp = zlib.compress(text)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /Contents 4 0 R >>",
        b"<< /Length " + str(len(comp)).encode() + b" /Filter /FlateDecode >>\nstream\n" + comp + b"\nendstream",
    ]
    out = b"%PDF-1.4\n"
    for i, body in enumerate(objs, start=1):
        out += str(i).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    info = b"<< /Author (Eve) /Producer (CCode) /Title (Secret Doc) >>"
    out += b"5 0 obj\n" + info + b"\nendobj\n"
    out += b"trailer\n<< /Root 1 0 R /Info 5 0 R >>\n%%EOF"
    path.write_bytes(out)


# --------------------------------------------------------------------------
# Module-level tests
# --------------------------------------------------------------------------
def test_docx(tmp_path: Path) -> None:
    p = tmp_path / "a.docx"
    build_docx(p)
    res = da.analyze_document(p)
    assert res["kind"] == "docx" and res["ok"]
    assert res["macros"] is True
    assert "Hello CCode document." in res["text"]
    assert res["metadata"].get("author") == "Alice"
    assert res["hidden_text_runs"] >= 1
    assert any("evil.example" in u for u in res["hyperlinks"])
    assert "admin@evil.example" in res["iocs"]["emails"]
    assert any("malware.test" in u for u in res["iocs"]["urls"])


def test_xlsx(tmp_path: Path) -> None:
    p = tmp_path / "b.xlsx"
    build_xlsx(p)
    res = da.analyze_document(p)
    assert res["kind"] == "xlsx" and res["ok"]
    assert res["sheet_count"] == 2
    assert "Hidden" in res["hidden_sheets"]
    assert res["formula_count"] >= 1
    assert res["shared_string_count"] == 2
    public = next(s for s in res["sheets"] if s["name"] == "Public")
    assert public["preview"][0][0] == "Name"
    assert public["preview"][1][0] == "42"


def test_pdf(tmp_path: Path) -> None:
    p = tmp_path / "c.pdf"
    build_pdf(p)
    res = da.analyze_document(p)
    assert res["kind"] == "pdf" and res["ok"]
    assert res["metadata"].get("Author") == "Eve"
    assert res["metadata"].get("Title") == "Secret Doc"
    assert res["pages"] == 1
    assert "Extracted PDF text hello" in res["text"]


def test_csv(tmp_path: Path) -> None:
    p = tmp_path / "d.csv"
    p.write_text("name,email,ip\nalice,alice@example.com,10.0.0.1\nbob,bob@corp.test,8.8.8.8\n")
    res = da.analyze_document(p)
    assert res["kind"] == "csv" and res["ok"]
    assert res["rows_total"] == 3
    assert res["columns"] == 3
    assert "10.0.0.1" in res["iocs"]["ips"]
    assert "alice@example.com" in res["iocs"]["emails"]


def test_detect_kind(tmp_path: Path) -> None:
    d = tmp_path / "x.docx"
    build_docx(d)
    assert da.detect_kind(d) == "docx"
    pdf = tmp_path / "x.pdf"
    build_pdf(pdf)
    assert da.detect_kind(pdf) == "pdf"
    noext = tmp_path / "mystery"
    noext.write_bytes(pdf.read_bytes())
    assert da.detect_kind(noext) == "pdf"


def test_extract_iocs() -> None:
    iocs = da.extract_iocs("go to http://a.test/x and email me at bob@corp.io from 1.2.3.4")
    assert "http://a.test/x" in iocs["urls"]
    assert "bob@corp.io" in iocs["emails"]
    assert "1.2.3.4" in iocs["ips"]


def test_format_report_mentions_iocs(tmp_path: Path) -> None:
    p = tmp_path / "d.csv"
    p.write_text("a\nhttp://evil.test/z\n")
    report = da.format_document_report(da.analyze_document(p))
    assert "Indicators of Compromise" in report
    assert "evil.test" in report


# --------------------------------------------------------------------------
# Tool integration (through ToolRegistry, temp upload dir)
# --------------------------------------------------------------------------
def test_tool_analyze_document(tmp_path, monkeypatch) -> None:
    (tmp_path / "cyberfox_uploads").mkdir()
    src = tmp_path / "a.docx"
    build_docx(src)
    file_id = "abc123"
    (tmp_path / "cyberfox_uploads" / f"{file_id}_a.docx").write_bytes(src.read_bytes())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CYBERFOX_DATA_DIR", str(tmp_path))

    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None))
    result = asyncio.run(registry.execute(Action(tool="analyze_document", reason="test", file_id=file_id)))
    assert result.ok
    assert "Word Document" in result.output
    assert "MACROS PRESENT" in result.output
    assert result.metadata.get("macros") is True
    assert any("macros" in v.title.lower() for v in registry.vulnerabilities)
    asyncio.run(registry.close())


def test_tool_requires_file_id(tmp_path, monkeypatch) -> None:
    (tmp_path / "cyberfox_uploads").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CYBERFOX_DATA_DIR", str(tmp_path))
    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None))
    result = asyncio.run(registry.execute(Action(tool="analyze_document", reason="test")))
    assert not result.ok
    assert "file_id" in result.output.lower()
    asyncio.run(registry.close())


def test_descriptions_and_skills() -> None:
    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None))
    tools = {t["tool"] for t in registry.descriptions()}
    assert "analyze_document" in tools
    asyncio.run(registry.close())

    from ccode.playbooks import list_skills
    ids = {s["id"] for s in list_skills()}
    for sid in ("word_forensics", "pdf_forensics", "excel_analysis", "document_ioc_scan"):
        assert sid in ids, sid


if __name__ == "__main__":
    import inspect
    import os
    import tempfile

    class _MP:
        def __init__(self, p): self.p = p
        def chdir(self, p): os.chdir(p)

    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            nparams = len(inspect.signature(fn).parameters)
            with tempfile.TemporaryDirectory() as td:
                if nparams == 1:
                    fn(Path(td))
                else:
                    fn(Path(td), _MP(Path(td)))
            print("ok", name)

import asyncio
import hashlib
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock

import fitz
from docx import Document
from openpyxl import load_workbook

from ccode import office
from ccode.api_models import ChatRequest
from ccode.browser.agent import BROWSER_DECISION, BrowserAgentRun
from test_builtin_browser import _FakeBrowser


def test_pdf_table_copies(tmp_path):
    path = tmp_path / "source.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        for x in (20, 120, 220):
            page.draw_line((x, 20), (x, 100))
        for y in (20, 60, 100):
            page.draw_line((20, y), (220, y))
        for x, y, text in [(30, 45, "Item"), (130, 45, "Value"), (30, 85, "A"), (130, 85, "=1+2")]:
            page.insert_text((x, y), text)
        doc.save(path)
    original = hashlib.sha256(path.read_bytes()).digest()
    book, summary = office.pdf_tables(SimpleNamespace(filename=path.name, file_path=path, size=path.stat().st_size))
    ws = load_workbook(BytesIO(book)).active
    assert ws["B2"].value == "=1+2" and ws["B2"].data_type == "s"
    assert ws.title == "第1页-表1"
    text = " ".join(p.text for p in Document(BytesIO(summary)).paragraphs)
    assert ws.title in text and "Value" in text and path.name in text
    assert hashlib.sha256(path.read_bytes()).digest() == original


def test_browser_comparison_returns_to_original_tab(tmp_path):
    browser = _FakeBrowser(tmp_path)
    browser._tabs = [{"id": "first", "active": True}, {"id": "second", "active": False}]
    browser.activate_tab = AsyncMock()
    browser.snaps = [{"url": "https://example.org/a", "text": "public A"},
                     {"url": "https://example.org/b", "text": "public B"}]
    decisions = [{"action": "switch_tab", "tab_index": 1}, {"action": "done", "summary": "A / B"}]

    async def planner(obs):
        if obs["step"] == 2:
            assert "public A" in str(obs["sources"])
        return BROWSER_DECISION.validate_python(decisions.pop(0))

    req = ChatRequest(message="@browser 跨标签页对比公开资料并整理来源")
    run = BrowserAgentRun(browser, req, lambda *a, **kw: None, planner=planner)
    output = asyncio.run(run.run())
    assert [c.args for c in browser.activate_tab.await_args_list] == [("second",), ("first",)]
    assert "https://example.org/a" in output and "https://example.org/b" in output

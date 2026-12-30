"""Tests for built-in Office Suite (Word / Excel / PPT / PDF), MCP exposure, Skills, and auto-activation."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

from ccode.chat_support import is_office_task, may_need_tools, _tool_schemas
from ccode.mcp import CCodeMcpServer, McpManager, load_mcp_config
from ccode.office_suite import OFFICE_TOOL_DEFS, OFFICE_TOOL_NAMES, execute_office_tool
from ccode.playbooks import all_skills
from ccode.scope import Scope
from ccode.tools import Action, ToolRegistry

HAS_OFFICE_DEPS = all(
    bool(importlib.util.find_spec(mod))
    for mod in ("docx", "openpyxl", "pptx", "pymupdf")
)


def test_office_skills_and_mcp_server_registered():
    skills = all_skills()
    for sid in ("office_suite", "office_pdf_studio", "office_report_builder", "office_spreadsheet_deck"):
        assert sid in skills
        assert skills[sid].category == "office"
        assert skills[sid].prompt

    # Built-in MCP server loads when include_builtins=True and connects in-process with 7 tools
    cfgs = load_mcp_config(include_builtins=True)
    office_cfg = next((c for c in cfgs if c.name == "office-suite"), None)
    assert office_cfg is not None
    assert office_cfg.transport == "builtin"
    mgr = McpManager([office_cfg])
    statuses = asyncio.run(mgr.connect_all())
    assert len(statuses) == 1
    assert statuses[0].connected is True
    assert statuses[0].tool_count == len(OFFICE_TOOL_DEFS)

    # CCodeMcpServer exposes all 7 Office tools cleanly
    srv = CCodeMcpServer()
    names = {t["name"] for t in srv.tool_list()}
    assert OFFICE_TOOL_NAMES.issubset(names)


def test_office_task_detection_and_tool_schemas():
    for prompt in (
        "生成一个关于这个项目的word和pdf报告",
        "帮我把这两个 PDF 合并并加上机密水印",
        "创建一个包含销售汇总和公式的 Excel 表格",
        "做一份 5 页的项目汇报 PPT",
        "把这份报告修改文字并导出 PDF",
    ):
        assert is_office_task(prompt) is True
        assert may_need_tools(prompt) is True

    assert is_office_task("你好") is False

    reg = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None, allow_private_networks=True))
    descs = reg.descriptions()
    schemas = {s["function"]["name"]: s["function"] for s in _tool_schemas(descs)}
    for name in OFFICE_TOOL_NAMES:
        assert name in schemas
    # Excel headers must be an array
    assert schemas["office_excel_create"]["parameters"]["properties"]["headers"]["type"] == "array"
    assert schemas["office_word_create"]["parameters"]["properties"]["also_pdf"]["type"] == "boolean"
    assert schemas["office_pdf_edit"]["parameters"]["properties"]["input_paths"]["type"] == "array"


def test_office_chat_auto_activates_skill_and_raised_tool_budget(tmp_path, monkeypatch):
    from ccode import web
    from ccode.api_models import ChatRequest

    seen_systems = []
    seen_tool_names = []

    class OfficeAgentProbe:
        async def chat_tools(self, messages, tools, **_kw):
            seen_systems.append(messages[0]["content"])
            seen_tool_names.append({t["function"]["name"] for t in tools})
            return {"content": "已准备好使用办公全家桶工具生成报告。", "tool_calls": []}

    monkeypatch.setattr(web, "create_llm", lambda **kw: OfficeAgentProbe())
    res = asyncio.run(web.chat(ChatRequest(
        message="生成一个关于本项目的 word 和 pdf 报告",
        conversation_id="office-auto-skill-test",
        use_tools=True,
        stream=False,
    )))
    assert "报告" in res["response"]
    assert seen_systems and "办公全家桶" in seen_systems[0]
    assert seen_tool_names and OFFICE_TOOL_NAMES.issubset(seen_tool_names[0])


@pytest.mark.skipif(not HAS_OFFICE_DEPS, reason="Office libraries (python-docx/openpyxl/python-pptx/pymupdf) not installed")
def test_office_suite_full_generation_and_pdf_editing_pipeline(tmp_path):
    # 1. Word + companion PDF in a single call
    docx_path = tmp_path / "项目报告.docx"
    w_res = execute_office_tool("office_word_create", {
        "path": str(docx_path),
        "title": "ZCLink 项目技术报告",
        "subtitle": "自动生成 · 实测验证",
        "content": (
            "# 一、项目概览\n\n"
            "这是基于 **Rust** 构建的原生工具。\n\n"
            "| Crate | 行数 | 测试 |\n"
            "| --- | --- | --- |\n"
            "| zclink-airdrop | 1433 | 5 |\n"
            "| zclink-awdl | 1843 | 4 |\n\n"
            "- 支持自动排版\n"
            "- 支持中文字体\n"
        ),
        "also_pdf": True,
    })
    assert w_res["ok"] is True
    assert docx_path.is_file() and docx_path.stat().st_size > 2000
    pdf_path = Path(w_res["metadata"]["pdf_path"])
    assert pdf_path.is_file() and pdf_path.stat().st_size > 1000

    # 2. Edit Word (replace text + append bullet)
    original_word = docx_path.read_bytes()
    w_edit = execute_office_tool("office_word_edit", {
        "path": str(docx_path),
        "operations": [
            {"op": "replace_text", "old_text": "1433", "new_text": "1500"},
            {"op": "append_paragraph", "text": "补充结论：全部校验通过。"},
        ],
    })
    assert w_edit["ok"] is True
    assert w_edit["metadata"]["applied_operations"] >= 2

    assert docx_path.read_bytes() == original_word
    edited_word = Path(w_edit["metadata"]["path"])
    assert edited_word != docx_path

    # 3. Inspect Word via office_read
    read_w = execute_office_tool("office_read", {"path": str(edited_word)})
    assert read_w["ok"] is True
    assert "1500" in read_w["output"] and "补充结论" in read_w["output"]

    # 4. Excel multi-sheet with formulas
    xlsx_path = tmp_path / "统计表.xlsx"
    x_res = execute_office_tool("office_excel_create", {
        "path": str(xlsx_path),
        "sheets": [
            {
                "name": "代码统计",
                "title": "各模块代码规模",
                "headers": ["模块", "行数", "测试数"],
                "rows": [
                    ["zclink-airdrop", 1433, 5],
                    ["zclink-awdl", 1843, 4],
                    ["合计", "=SUM(B3:B4)", "=SUM(C3:C4)"],
                ],
            }
        ],
    })
    assert x_res["ok"] is True
    assert xlsx_path.is_file() and xlsx_path.stat().st_size > 2000

    # 5. PowerPoint presentation
    pptx_path = tmp_path / "项目汇报.pptx"
    p_res = execute_office_tool("office_ppt_create", {
        "path": str(pptx_path),
        "title": "ZCLink 项目汇报",
        "subtitle": "架构与实测数据",
        "slides": [
            {"title": "核心亮点", "bullets": ["原生 AWDL 协议栈", "全中文自动排版"], "notes": "开场说明"},
            {"title": "模块规模", "table": {"headers": ["Crate", "行数"], "rows": [["airdrop", "1433"], ["awdl", "1843"]]}},
        ],
    })
    assert p_res["ok"] is True
    assert pptx_path.is_file() and p_res["metadata"]["slides"] == 3

    # 6. Direct PDF creation + PDF editing (merge, watermark, add_text, rotate, replace_text, split, compress)
    pdf2 = tmp_path / "第二份.pdf"
    c_res = execute_office_tool("office_pdf_create", {
        "path": str(pdf2),
        "title": "附录文档",
        "content": "## 附录说明\n\n原始版本号：DRAFT-001",
    })
    assert c_res["ok"] is True and pdf2.is_file()

    merged = tmp_path / "合并.pdf"
    m_res = execute_office_tool("office_pdf_edit", {
        "operation": "merge",
        "input_paths": [str(pdf_path), str(pdf2)],
        "output_path": str(merged),
    })
    assert m_res["ok"] is True and m_res["metadata"]["pages"] >= 2

    wm_res = execute_office_tool("office_pdf_edit", {
        "path": str(merged),
        "operation": "watermark",
        "text": "内部资料",
    })
    assert wm_res["ok"] is True

    original_pdf = pdf2.read_bytes()
    rep_res = execute_office_tool("office_pdf_edit", {
        "path": str(pdf2),
        "operation": "replace_text",
        "text": "DRAFT-001",
        "new_text": "FINAL-100",
    })
    assert rep_res["ok"] is True and rep_res["metadata"]["matches"] >= 1
    assert pdf2.read_bytes() == original_pdf
    assert Path(rep_res["metadata"]["path"]) != pdf2
    read_pdf = execute_office_tool("office_read", {"path": rep_res["metadata"]["path"]})
    assert read_pdf["ok"] is True and "FINAL-100" in read_pdf["output"]

    # 7. ToolRegistry dispatch end-to-end
    reg = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None, allow_private_networks=True))
    tr = asyncio.run(reg.execute(Action(tool="office_read", reason="inspect pdf", path=str(merged))))
    assert tr.ok is True and "合并.pdf" in tr.output

    # 8. Right-panel /api/office/local-preview endpoint renders both .docx and .pdf
    from fastapi.testclient import TestClient
    from ccode import web

    with TestClient(web.app) as client:
        r_docx = client.get("/api/office/local-preview", params={"path": str(edited_word)})
        assert r_docx.status_code == 200
        d_body = r_docx.json()
        assert d_body["format"] == "docx"
        assert d_body["rows"] and any("补充结论" in " ".join(r) for r in d_body["rows"])

        r_pdf = client.get("/api/office/local-preview", params={"path": str(pdf_path)})
        assert r_pdf.status_code == 200
        p_body = r_pdf.json()
        assert p_body["format"] == "pdf"
        assert p_body["image"] and p_body["total"] >= 1


@pytest.mark.skipif(not HAS_OFFICE_DEPS, reason="Office libraries not installed")
def test_excel_chart_sources_and_formulas(tmp_path):
    from openpyxl import load_workbook
    from ccode.office_suite import create_excel
    output = tmp_path / "chart.xlsx"
    spec = {"name":"Totals", "title":"Orders", "headers":["day", "qty", "double"],
            "rows":[["Mon", 1, "=B3*2"], ["Tue", 2, "=B4*2"]],
            "chart":{"type":"line", "category":1, "values":[2, 3]}}
    create_excel(str(output), sheets=[spec])
    wb = load_workbook(output)
    ws = wb["Totals"]
    assert ws.max_row == 4 and ws["C4"].value == "=B4*2"
    assert ws.auto_filter.ref == "A2:C4"
    assert ws._charts[0].series[1].val.numRef.f.endswith("$C$3:$C$4")
    wb.close()
    original = output.read_bytes()
    with pytest.raises(ValueError):
        create_excel(str(output), sheets=[{**spec, "chart":{"values":[4]}}])
    assert output.read_bytes() == original

"""Dedicated HTTP API router for v2.7 Office Automation endpoints."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ccode.office_advanced import (
    analyze_excel,
    batch_ocr,
    batch_summarize_and_compare,
    edit_excel,
    edit_image,
    edit_ppt,
    export_text_document,
    preview_office_diff,
    validate_and_evaluate_workbook,
)
from ccode.office_suite import edit_pdf, edit_word


class BatchCompareRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)
    file_ids: list[str] = Field(default_factory=list)
    mode: str = Field(default="compare", max_length=32)
    focus: str = Field(default="", max_length=500)
    max_chars_per_doc: int = Field(default=8000, ge=500, le=96000)
    conversation_id: str | None = None


class BatchOcrRequest(BaseModel):
    paths: list[str] = Field(default_factory=list)
    file_ids: list[str] = Field(default_factory=list)
    pages: str | list[int] = "all"
    lang: str = Field(default="chi_sim+eng", max_length=64)
    output_format: str = Field(default="json", max_length=16)
    output_path: str | None = None
    overwrite: bool = False
    conversation_id: str | None = None


class ExcelAnalyzeRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    sheet: str | None = None
    expected_rows: dict[str, int] | None = None
    conversation_id: str | None = None


class ExcelEditRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    operations: list[dict[str, Any]] = Field(min_length=1)
    output_path: str | None = None
    overwrite: bool = False
    dry_run: bool = False
    expected_rows: dict[str, int] | None = None
    conversation_id: str | None = None


class WordEditRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    operations: list[dict[str, Any]] = Field(min_length=1)
    output_path: str | None = None
    overwrite: bool = False
    dry_run: bool = False
    conversation_id: str | None = None


class PptEditRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    operations: list[dict[str, Any]] = Field(min_length=1)
    output_path: str | None = None
    overwrite: bool = False
    dry_run: bool = False
    conversation_id: str | None = None


class PdfEditRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    operation: str = Field(min_length=1, max_length=40)
    output_path: str | None = None
    input_paths: list[str] | None = None
    input_file_ids: list[str] | None = None
    pages: str | list[int] | None = None
    ranges: list[str] | None = None
    chunk_size: int | None = Field(default=None, ge=1)
    text: str = ""
    new_text: str = ""
    angle: int = 90
    x: float = 72.0
    y: float = 72.0
    font_size: float = 12.0
    color: str = "#1E293B"
    page: int | None = None
    metadata: dict[str, str] | None = None
    overwrite: bool = False
    dry_run: bool = False
    conversation_id: str | None = None


class TextExportRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    content: str | None = None
    output_path: str | None = None
    encoding: str = Field(default="utf-8", max_length=32)
    line_ending: str = Field(default="lf", max_length=16)
    delimiter: str | None = None
    source_encoding: str | None = None
    overwrite: bool = False
    dry_run: bool = False
    conversation_id: str | None = None


class ImageEditRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    operations: list[dict[str, Any]] = Field(min_length=1)
    output_path: str | None = None
    output_format: str | None = None
    overwrite: bool = False
    dry_run: bool = False
    conversation_id: str | None = None


class PreviewDiffRequest(BaseModel):
    path: str | None = None
    file_id: str | None = None
    format: str | None = None
    operation: str | None = None
    operations: list[dict[str, Any]] | None = None
    output_path: str | None = None
    overwrite: bool = False
    input_paths: list[str] | None = None
    input_file_ids: list[str] | None = None
    pages: str | list[int] | None = None
    ranges: list[str] | None = None
    chunk_size: int | None = Field(default=None, ge=1)
    text: str = ""
    new_text: str = ""
    angle: int = 90
    page: int | None = None
    metadata: dict[str, str] | None = None
    content: str | None = None
    encoding: str = "utf-8"
    line_ending: str = "lf"
    delimiter: str | None = None
    output_format: str | None = None
    conversation_id: str | None = None


def router(
    *,
    resolve_path: Callable[[str, str | None], Path],
    office_file: Callable[[str], Any],
) -> APIRouter:
    api = APIRouter(prefix="/api/office", tags=["office"])

    def _resolve_one(path: str | None, file_id: str | None, cid: str | None, *, required: bool = True) -> str | None:
        if file_id:
            info = office_file(file_id)
            return str(info.file_path)
        if path and str(path).strip():
            return str(resolve_path(path, cid))
        if required:
            raise HTTPException(400, "缺少文件路径 (path) 或附件编号 (file_id)")
        return None

    def _resolve_many(paths: list[str] | None, file_ids: list[str] | None, cid: str | None) -> list[str]:
        out: list[str] = []
        for fid in file_ids or []:
            info = office_file(fid)
            out.append(str(info.file_path))
        for raw in paths or []:
            if str(raw).strip():
                out.append(str(resolve_path(raw, cid)))
        return out

    def _resolve_out(output_path: str | None, cid: str | None) -> str | None:
        if not output_path or not str(output_path).strip():
            return None
        return str(resolve_path(output_path, cid))

    async def _run(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args, **kwargs)
        except HTTPException:
            raise
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(422, f"办公处理失败：{exc}") from exc

    @api.post("/batch-compare")
    async def api_batch_compare(body: BatchCompareRequest) -> dict[str, Any]:
        resolved = _resolve_many(body.paths, body.file_ids, body.conversation_id)
        if not resolved:
            raise HTTPException(400, "请至少提供 1 个文档路径或附件编号")
        return await _run(
            batch_summarize_and_compare,
            resolved,
            mode=body.mode,
            focus=body.focus,
            max_chars_per_doc=body.max_chars_per_doc,
        )

    @api.post("/batch-ocr")
    async def api_batch_ocr(body: BatchOcrRequest) -> dict[str, Any]:
        resolved = _resolve_many(body.paths, body.file_ids, body.conversation_id)
        if not resolved:
            raise HTTPException(400, "请至少提供 1 个待识别文件路径或附件编号")
        out_p = _resolve_out(body.output_path, body.conversation_id)
        return await _run(
            batch_ocr,
            resolved,
            pages=body.pages,
            lang=body.lang,
            output_format=body.output_format,
            output_path=out_p,
            overwrite=body.overwrite,
        )

    @api.post("/excel-analyze")
    async def api_excel_analyze(body: ExcelAnalyzeRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=True)
        return await _run(
            analyze_excel,
            src,
            sheet=body.sheet or None,
            expected_rows=body.expected_rows,
        )

    @api.post("/excel-validate")
    async def api_excel_validate(body: ExcelAnalyzeRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=True)
        return await _run(
            validate_and_evaluate_workbook,
            src,
            expected_rows=body.expected_rows,
        )

    @api.post("/excel-edit")
    async def api_excel_edit(body: ExcelEditRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=True)
        out_p = _resolve_out(body.output_path, body.conversation_id)
        return await _run(
            edit_excel,
            src,
            operations=body.operations,
            output_path=out_p,
            overwrite=body.overwrite,
            dry_run=body.dry_run,
            expected_rows=body.expected_rows,
        )

    @api.post("/word-edit")
    async def api_word_edit(body: WordEditRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=True)
        out_p = _resolve_out(body.output_path, body.conversation_id)
        # Validate any local image paths inside insert_image operations
        ops: list[dict[str, Any]] = []
        for op in body.operations:
            item = dict(op)
            if str(item.get("op") or item.get("operation") or item.get("type") or "").strip().lower() == "insert_image":
                img_raw = item.get("image_path") or item.get("path")
                if img_raw:
                    item["image_path"] = str(resolve_path(str(img_raw), body.conversation_id))
            ops.append(item)
        return await _run(
            edit_word,
            src,
            operations=ops,
            output_path=out_p,
            overwrite=body.overwrite,
            dry_run=body.dry_run,
        )

    @api.post("/ppt-edit")
    async def api_ppt_edit(body: PptEditRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=True)
        out_p = _resolve_out(body.output_path, body.conversation_id)
        return await _run(
            edit_ppt,
            src,
            operations=body.operations,
            output_path=out_p,
            overwrite=body.overwrite,
            dry_run=body.dry_run,
        )

    @api.post("/pdf-edit")
    async def api_pdf_edit(body: PdfEditRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=False)
        extras = _resolve_many(body.input_paths, body.input_file_ids, body.conversation_id)
        out_p = _resolve_out(body.output_path, body.conversation_id)
        return await _run(
            edit_pdf,
            path=src,
            operation=body.operation,
            output_path=out_p,
            input_paths=extras or None,
            pages=body.pages,
            ranges=body.ranges,
            chunk_size=body.chunk_size,
            text=body.text,
            new_text=body.new_text,
            angle=body.angle,
            x=body.x,
            y=body.y,
            font_size=body.font_size,
            color=body.color,
            page=body.page,
            metadata=body.metadata,
            overwrite=body.overwrite,
            dry_run=body.dry_run,
        )

    @api.post("/text-export")
    async def api_text_export(body: TextExportRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=False)
        if not src and body.content is None:
            raise HTTPException(400, "请提供源文件 (path/file_id) 或文本内容 (content)")
        out_p = _resolve_out(body.output_path, body.conversation_id)
        return await _run(
            export_text_document,
            path=src,
            content=body.content,
            output_path=out_p,
            encoding=body.encoding,
            line_ending=body.line_ending,
            delimiter=body.delimiter,
            source_encoding=body.source_encoding,
            overwrite=body.overwrite,
            dry_run=body.dry_run,
        )

    @api.post("/image-edit")
    async def api_image_edit(body: ImageEditRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=False)
        out_p = _resolve_out(body.output_path, body.conversation_id)
        return await _run(
            edit_image,
            path=src,
            operations=body.operations,
            output_path=out_p,
            output_format=body.output_format,
            overwrite=body.overwrite,
            dry_run=body.dry_run,
        )

    @api.post("/preview-diff")
    async def api_preview_diff(body: PreviewDiffRequest) -> dict[str, Any]:
        src = _resolve_one(body.path, body.file_id, body.conversation_id, required=False)
        extras = _resolve_many(body.input_paths, body.input_file_ids, body.conversation_id)
        out_p = _resolve_out(body.output_path, body.conversation_id)
        ops: list[dict[str, Any]] | None = None
        if body.operations is not None:
            ops = []
            for op in body.operations:
                item = dict(op)
                if str(item.get("op") or item.get("operation") or item.get("type") or "").strip().lower() == "insert_image":
                    img_raw = item.get("image_path") or item.get("path")
                    if img_raw:
                        item["image_path"] = str(resolve_path(str(img_raw), body.conversation_id))
                ops.append(item)
        return await _run(
            preview_office_diff,
            path=src,
            format=body.format,
            operation=body.operation,
            operations=ops,
            output_path=out_p,
            overwrite=body.overwrite,
            input_paths=extras or None,
            pages=body.pages,
            ranges=body.ranges,
            chunk_size=body.chunk_size,
            text=body.text,
            new_text=body.new_text,
            angle=body.angle,
            page=body.page,
            metadata=body.metadata,
            content=body.content,
            encoding=body.encoding,
            line_ending=body.line_ending,
            delimiter=body.delimiter,
            output_format=body.output_format,
        )

    return api

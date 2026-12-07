"""Document parsing for Word / PDF / Excel / CSV uploads — stdlib only.

ccode deliberately ships zero third-party dependencies, so this module
parses the common office formats directly:

  * DOCX / DOCM  -> a ZIP of XML parts (``word/document.xml`` + friends)
  * XLSX / XLSM  -> a ZIP of XML parts (``xl/worksheets/*`` + shared strings)
  * PDF          -> best-effort: zlib-inflate streams, pull text operators,
                    read the Info dictionary, flag risky actions (JS /
                    OpenAction / Launch / embedded files / encryption)
  * CSV / TSV    -> the stdlib ``csv`` module
  * legacy DOC/XLS (OLE compound files) -> detected, flagged, best-effort
                    UTF-16 string sweep only (full binary parsing is out of
                    scope for a zero-dependency build)

Everything is defensive: a malformed or truncated file yields a partial
result with an ``error`` note instead of raising.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ─── Limits (keep memory/time bounded on big uploads) ──────────────────────
_MAX_ZIP_MEMBERS = 4000
_MAX_TEXT_CHARS = 20000          # stored full-text preview cap
_MAX_ROWS = 200                  # spreadsheet rows previewed
_MAX_SHEETS = 50
_MAX_URLS = 200
_MAX_PDF_STREAMS = 4000
_PDF_STREAM_BYTES = 8 * 1024 * 1024


# ─── IOC extraction ────────────────────────────────────────────────────────
_URL_RE = re.compile(r"\bhttps?://[^\s<>\"'\)\]}]+", re.IGNORECASE)
_IP_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_DOMAIN_RE = re.compile(r"\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}\b", re.IGNORECASE)


def extract_iocs(text: str) -> dict[str, list[str]]:
    """Pull URLs / IPs / emails / domains out of free text (deduped, ordered)."""
    def _dedup(pattern: re.Pattern[str], source: str, limit: int = _MAX_URLS) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for m in pattern.finditer(source):
            item = m.group(0).strip().rstrip(".,;:)")
            if item and item not in seen:
                seen.add(item)
                out.append(item)
                if len(out) >= limit:
                    break
        return out

    return {
        "urls": _dedup(_URL_RE, text),
        "ips": _dedup(_IP_RE, text, 100),
        "emails": _dedup(_EMAIL_RE, text, 100),
        "domains": _dedup(_DOMAIN_RE, text, 100),
    }


# ─── Kind detection ────────────────────────────────────────────────────────
def detect_kind(path: Path, filename: str | None = None) -> str:
    """Return a coarse kind: docx|xlsx|pdf|csv|word_legacy|excel_legacy|zip|unknown."""
    name = (filename or path.name).lower()
    ext = path.suffix.lower()
    if ext in (".docx", ".docm", ".dotx"):
        return "docx"
    if ext in (".xlsx", ".xlsm", ".xltx"):
        return "xlsx"
    if ext in (".csv",):
        return "csv"
    if ext in (".tsv",):
        return "csv"
    if ext == ".pdf":
        return "pdf"
    if ext in (".doc", ".xls", ".ppt", ".pps"):
        return "ole_legacy"

    # Fall back to magic bytes for extension-less / mislabelled uploads.
    try:
        with open(path, "rb") as fh:
            header = fh.read(8)
    except OSError:
        return "unknown"
    if header.startswith(b"%PDF"):
        return "pdf"
    if header[:4] == b"PK\x03\x04":
        # Peek inside the zip to tell docx from xlsx from a plain zip.
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
        except (OSError, zipfile.BadZipFile):
            return "zip"
        if any(n.startswith("word/") for n in names):
            return "docx"
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        return "zip"
    if header[:4] == b"\xd0\xcf\x11\xe0":
        return "ole_legacy"
    return "unknown"


def _kind_label(kind: str) -> str:
    return {
        "docx": "Word Document (.docx/.docm)",
        "xlsx": "Excel Spreadsheet (.xlsx/.xlsm)",
        "pdf": "PDF Document",
        "csv": "Delimited Text (.csv/.tsv)",
        "ole_legacy": "Legacy Office (binary OLE)",
        "zip": "ZIP archive",
        "unknown": "Unknown / not an office document",
    }.get(kind, kind)


# ─── XML helpers (namespace-agnostic) ──────────────────────────────────────
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _iter_local(root, name: str):
    for el in root.iter():
        if _local(el.tag) == name:
            yield el


def _child_text(el, name: str) -> str:
    for c in el:
        if _local(c.tag) == name:
            return (c.text or "").strip()
    return ""


# ─── DOCX ──────────────────────────────────────────────────────────────────
def analyze_docx(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": "docx", "ok": True, "macros": False}
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            nameset = set(names)
            # ---- metadata (core + app properties) ----
            meta: dict[str, str] = {}
            if "docProps/core.xml" in nameset:
                try:
                    root = _etree_from(zf.read("docProps/core.xml"))
                    for el in _iter_local(root, "title"):
                        meta["title"] = (el.text or "").strip()
                    for el in _iter_local(root, "creator"):
                        meta["author"] = (el.text or "").strip()
                    for el in _iter_local(root, "lastModifiedBy"):
                        meta["last_modified_by"] = (el.text or "").strip()
                    for el in _iter_local(root, "created"):
                        meta["created"] = (el.text or "").strip()
                    for el in _iter_local(root, "modified"):
                        meta["modified"] = (el.text or "").strip()
                    for el in _iter_local(root, "revision"):
                        meta["revision"] = (el.text or "").strip()
                except Exception:
                    pass
            if "docProps/app.xml" in nameset:
                try:
                    root = _etree_from(zf.read("docProps/app.xml"))
                    for el in _iter_local(root, "Application"):
                        meta["application"] = (el.text or "").strip()
                    for el in _iter_local(root, "Company"):
                        meta["company"] = (el.text or "").strip()
                    for el in _iter_local(root, "Pages"):
                        meta["pages"] = (el.text or "").strip()
                    for el in _iter_local(root, "Words"):
                        meta["words"] = (el.text or "").strip()
                except Exception:
                    pass
            result["metadata"] = meta

            # ---- relationship targets (for hyperlinks) ----
            rel_targets: dict[str, str] = {}
            rels = "word/_rels/document.xml.rels"
            if rels in nameset:
                try:
                    rroot = _etree_from(zf.read(rels))
                    for rel in _iter_local(rroot, "Relationship"):
                        rid = rel.get("Id", "")
                        target = rel.get("Target", "")
                        if rid and target:
                            rel_targets[rid] = target
                except Exception:
                    pass

            # ---- macros ----
            if any(n.endswith("vbaProject.bin") for n in names):
                result["macros"] = True

            # ---- embedded media / objects ----
            result["media"] = [n for n in names if n.startswith("word/media/")][:50]
            result["embedded_objects"] = [n for n in names if n.startswith("word/embeddings/")][:50]

            # ---- main text ----
            paragraphs: list[str] = []
            hyperlinks: list[str] = []
            hidden_runs = 0
            if "word/document.xml" in nameset:
                try:
                    root = _etree_from(zf.read("word/document.xml"))
                    for p in _iter_local(root, "p"):
                        buf: list[str] = []
                        for node in p.iter():
                            ln = _local(node.tag)
                            if ln == "t" and node.text:
                                buf.append(node.text)
                            elif ln == "tab":
                                buf.append("\t")
                            elif ln in ("br", "cr"):
                                buf.append("\n")
                            elif ln == "hyperlink":
                                rid = node.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", "")
                                tgt = rel_targets.get(rid, "")
                                if tgt and tgt not in hyperlinks:
                                    hyperlinks.append(tgt)
                        # detect hidden (vanish) text
                        for r in _iter_local(p, "rPr"):
                            if any(_local(v.tag) == "vanish" for v in r.iter()):
                                hidden_runs += 1
                                break
                        para = "".join(buf).rstrip()
                        if para:
                            paragraphs.append(para)
                except Exception as exc:
                    result["error"] = f"document.xml parse error: {exc}"
            result["hidden_text_runs"] = hidden_runs

            # ---- comments ----
            comments: list[str] = []
            for cname in [n for n in names if n == "word/comments.xml"][:1]:
                try:
                    croot = _etree_from(zf.read(cname))
                    for c in _iter_local(croot, "comment"):
                        txt = "".join((t.text or "") for t in _iter_local(c, "t"))
                        if txt.strip():
                            comments.append(txt.strip())
                except Exception:
                    pass
            result["comments"] = comments[:50]

    except zipfile.BadZipFile:
        return {"kind": "docx", "ok": False, "error": "not a valid ZIP/DOCX container"}
    except OSError as exc:
        return {"kind": "docx", "ok": False, "error": f"cannot read file: {exc}"}

    full_text = "\n".join(paragraphs)
    result["paragraph_count"] = len(paragraphs)
    result["word_count"] = len(full_text.split())
    result["char_count"] = len(full_text)
    result["hyperlinks"] = hyperlinks[:_MAX_URLS]
    result["text"] = full_text[:_MAX_TEXT_CHARS]
    result["iocs"] = extract_iocs(full_text + "\n" + "\n".join(hyperlinks))
    return result


# ─── XLSX ──────────────────────────────────────────────────────────────────
def _col_index(ref: str) -> int:
    m = re.match(r"([A-Z]+)", ref or "")
    if not m:
        return 0
    idx = 0
    for ch in m.group(1):
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def _etree_from(data: bytes):
    import xml.etree.ElementTree as ET
    return ET.fromstring(data)


def analyze_xlsx(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": "xlsx", "ok": True}
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            nameset = set(names)
            if not any(n.startswith("xl/") for n in names):
                return {"kind": "xlsx", "ok": False, "error": "no xl/ parts — not an XLSX"}
            if any(n.endswith("vbaProject.bin") for n in names):
                result["macros"] = True

            # ---- shared strings ----
            shared: list[str] = []
            if "xl/sharedStrings.xml" in nameset:
                try:
                    sroot = _etree_from(zf.read("xl/sharedStrings.xml"))
                    for si in _iter_local(sroot, "si"):
                        shared.append("".join((t.text or "") for t in _iter_local(si, "t")))
                except Exception:
                    pass
            result["shared_string_count"] = len(shared)

            # ---- workbook -> sheet names + visibility ----
            sheet_names: list[str] = []
            sheet_hidden: list[str] = []
            if "xl/workbook.xml" in nameset:
                try:
                    wroot = _etree_from(zf.read("xl/workbook.xml"))
                    for sh in _iter_local(wroot, "sheet"):
                        nm = sh.get("name", "")
                        if nm:
                            sheet_names.append(nm)
                            if sh.get("state") in ("hidden", "veryHidden"):
                                sheet_hidden.append(nm)
                except Exception:
                    pass

            # ---- worksheet rels to map sheet files ----
            rel_map: dict[str, str] = {}
            rels = "xl/_rels/workbook.xml.rels"
            if rels in nameset:
                try:
                    rroot = _etree_from(zf.read(rels))
                    for rel in _iter_local(rroot, "Relationship"):
                        rid = rel.get("Id", "")
                        tgt = rel.get("Target", "")
                        if rid and tgt:
                            rel_map[rid] = tgt.lstrip("/").replace("worksheets/", "xl/worksheets/") \
                                if not tgt.startswith("xl/") else tgt
                except Exception:
                    pass

            sheet_files = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
            # Map display names to files in order where possible.
            display = sheet_names[:len(sheet_files)] if len(sheet_names) == len(sheet_files) else []

            sheets: list[dict[str, Any]] = []
            formula_count = 0
            hidden_rows = 0
            for i, sf in enumerate(sheet_files[:_MAX_SHEETS]):
                name = display[i] if i < len(display) else Path(sf).stem
                rows_preview: list[list[str]] = []
                cells = 0
                rows_total = 0
                try:
                    wsroot = _etree_from(zf.read(sf))
                    row_els = list(_iter_local(wsroot, "row"))
                    rows_total = len(row_els)
                    for row in row_els[:_MAX_ROWS]:
                        if row.get("hidden") == "1":
                            hidden_rows += 1
                        row_vals: list[str] = []
                        for cell in _iter_local(row, "c"):
                            cells += 1
                            t = cell.get("t", "")
                            v = _child_text(cell, "v")
                            if t == "s" and v.isdigit() and int(v) < len(shared):
                                val = shared[int(v)]
                            elif t == "inlineStr":
                                val = "".join((x.text or "") for x in _iter_local(cell, "t"))
                            elif t == "b":
                                val = "TRUE" if v == "1" else "FALSE"
                            else:
                                val = v
                            if _child_text(cell, "f") or any(_local(x.tag) == "f" for x in cell):
                                formula_count += 1
                            col = _col_index(cell.get("r", ""))
                            while len(row_vals) <= col:
                                row_vals.append("")
                            row_vals[col] = val
                        rows_preview.append(row_vals)
                except Exception as exc:
                    result.setdefault("errors", []).append(f"{sf}: {exc}")
                sheets.append({
                    "name": name,
                    "file": sf,
                    "hidden": name in sheet_hidden,
                    "rows_total": rows_total,
                    "cells": cells,
                    "preview": rows_preview[:_MAX_ROWS],
                })

            # ---- comments ----
            comments: list[str] = []
            for cname in [n for n in names if n.startswith("xl/comments") and n.endswith(".xml")][:10]:
                try:
                    croot = _etree_from(zf.read(cname))
                    for c in _iter_local(croot, "comment"):
                        txt = "".join((t.text or "") for t in _iter_local(c, "t"))
                        if txt.strip():
                            comments.append(txt.strip())
                except Exception:
                    pass

            # flatten preview text for IOC scan
            flat = "\n".join(
                " ".join(r) for s in sheets for r in s.get("preview", [])
            ) + "\n" + "\n".join(comments)

            result["sheet_count"] = len(sheets)
            result["sheets"] = sheets
            result["hidden_sheets"] = sheet_hidden
            result["hidden_rows"] = hidden_rows
            result["formula_count"] = formula_count
            result["comments"] = comments[:50]
            result["text"] = flat[:_MAX_TEXT_CHARS]
            result["iocs"] = extract_iocs(flat)
            return result
    except zipfile.BadZipFile:
        return {"kind": "xlsx", "ok": False, "error": "not a valid ZIP/XLSX container"}
    except OSError as exc:
        return {"kind": "xlsx", "ok": False, "error": f"cannot read file: {exc}"}


# ─── PDF ───────────────────────────────────────────────────────────────────
def _pdf_unescape(s: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            mapping = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"}
            if nxt in mapping:
                out.append(mapping[nxt]); i += 2; continue
            if nxt == "\n":
                i += 2; continue
            if nxt.isdigit():
                oct_digits = s[i + 1:i + 4]
                m = re.match(r"[0-7]{1,3}", oct_digits)
                if m:
                    out.append(chr(int(m.group(0), 8)))
                    i += 1 + len(m.group(0)); continue
            out.append(nxt); i += 2; continue
        out.append(ch); i += 1
    return "".join(out)


def _pdf_inflate_all(data: bytes) -> list[bytes]:
    """Return every decodable stream body (raw + flate) found in the PDF."""
    streams: list[bytes] = []
    for m in re.finditer(rb"stream\r?\n", data):
        start = m.end()
        end = data.find(b"endstream", start)
        if end == -1:
            continue
        body = data[start:end].rstrip(b"\r\n")
        if len(body) > _PDF_STREAM_BYTES:
            continue
        got = _inflate(body)
        if got is not None:
            streams.append(got)
        if len(streams) >= _MAX_PDF_STREAMS:
            break
    return streams


def _inflate(body: bytes) -> bytes | None:
    try:
        return zlib.decompress(body)
    except zlib.error:
        pass
    try:
        return zlib.decompressobj(-15).decompress(body)
    except zlib.error:
        return None


_PDF_STRING_RE = re.compile(rb"\((?:\\.|[^\\()])*\)")
_TJ_BLOCK_RE = re.compile(rb"\[(.*?)\]\s*TJ", re.DOTALL)
_SHOW_RE = re.compile(rb"\((?:\\.|[^\\()])*\)\s*(?:Tj|'|\")", re.DOTALL)


def _extract_pdf_text_from_streams(streams: list[bytes]) -> str:
    parts: list[str] = []
    for raw in streams:
        if b"BT" not in raw and b"Tj" not in raw and b"TJ" not in raw:
            continue
        for m in _SHOW_RE.finditer(raw):
            literal = m.group(0)
            sm = _PDF_STRING_RE.search(literal)
            if sm:
                parts.append(_pdf_unescape(sm.group(0)[1:-1].decode("latin-1", "replace")))
        for m in _TJ_BLOCK_RE.finditer(raw):
            block = m.group(1)
            for sm in _PDF_STRING_RE.finditer(block):
                parts.append(_pdf_unescape(sm.group(0)[1:-1].decode("latin-1", "replace")))
        if parts:
            parts.append("\n")
    return "".join(parts)


def analyze_pdf(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": "pdf", "ok": True}
    try:
        data = path.read_bytes()
    except OSError as exc:
        return {"kind": "pdf", "ok": False, "error": f"cannot read file: {exc}"}

    if not data.startswith(b"%PDF"):
        return {"kind": "pdf", "ok": False, "error": "missing %PDF header"}

    # ---- encryption ----
    result["encrypted"] = bool(re.search(rb"/Encrypt\b", data[:data.find(b"%%EOF") if b"%%EOF" in data else len(data)] or data))

    # ---- Info dictionary ----
    meta: dict[str, str] = {}
    for key in (b"Title", b"Author", b"Subject", b"Keywords", b"Creator", b"Producer"):
        m = re.search(rb"/" + key + rb"\s*(\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>)", data)
        if m:
            raw = m.group(1)
            if raw.startswith(b"("):
                meta[key.decode()] = _pdf_unescape(raw[1:-1].decode("latin-1", "replace"))
            else:
                hexs = re.sub(rb"\s", b"", raw[1:-1])
                try:
                    meta[key.decode()] = bytes.fromhex(hexs.decode()).decode("latin-1", "replace")
                except ValueError:
                    meta[key.decode()] = ""
    for key in (b"CreationDate", b"ModDate"):
        m = re.search(rb"/" + key + rb"\s*\(([^)]*)\)", data)
        if m:
            meta[key.decode()] = m.group(1).decode("latin-1", "replace")
    result["metadata"] = meta

    # ---- page count ----
    pages = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", data))
    if not pages:
        mc = re.search(rb"/Type\s*/Pages\s*/Count\s+(\d+)", data)
        pages = int(mc.group(1)) if mc else 0
    result["pages"] = pages

    # ---- risky features ----
    trailer = data[data.find(b"trailer"):] if b"trailer" in data else b""
    blob = data[:2_000_000]
    result["features"] = {
        "javascript": bool(re.search(rb"/JavaScript|/JS\b", blob)),
        "open_action": bool(re.search(rb"/OpenAction", blob)),
        "launch_action": bool(re.search(rb"/Launch", blob)),
        "embedded_files": b"/EmbeddedFile" in blob,
        "rich_media": b"/RichMedia" in blob,
        "acroform": b"/AcroForm" in blob,
        "has_trailer": bool(trailer),
    }

    # ---- text (best-effort) ----
    streams = _pdf_inflate_all(data)
    text = _extract_pdf_text_from_streams(streams)
    result["text_extractable"] = bool(text.strip())
    result["char_count"] = len(text)
    result["text"] = text[:_MAX_TEXT_CHARS]
    result["urls"] = _URL_RE.findall(text)[:_MAX_URLS]
    result["iocs"] = extract_iocs(text)
    return result


# ─── CSV / TSV ─────────────────────────────────────────────────────────────
def analyze_csv(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": "csv", "ok": True}
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
            sample = fh.read(64 * 1024)
            fh.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                delim = dialect.delimiter
            except csv.Error:
                delim = "\t" if path.suffix.lower() == ".tsv" else ","
            result["delimiter"] = repr(delim)
            reader = csv.reader(fh, delimiter=delim)
            rows: list[list[str]] = []
            ncols = 0
            for i, row in enumerate(reader):
                ncols = max(ncols, len(row))
                if i < _MAX_ROWS:
                    rows.append([c[:200] for c in row[:40]])
            result["rows_total"] = i + 1
            result["columns"] = ncols
            result["preview"] = rows
            flat = "\n".join(",".join(r) for r in rows)
            result["text"] = flat[:_MAX_TEXT_CHARS]
            result["iocs"] = extract_iocs(flat)
            return result
    except OSError as exc:
        return {"kind": "csv", "ok": False, "error": f"cannot read file: {exc}"}


# ─── Legacy OLE (DOC/XLS/PPT) ──────────────────────────────────────────────
_UTF16_RE = re.compile(rb"(?:[ -~]\x00){4,}")


def analyze_ole_legacy(path: Path) -> dict[str, Any]:
    """Detect + best-effort string sweep. Full OLE parsing is out of scope."""
    result: dict[str, Any] = {"kind": "ole_legacy", "ok": True,
                              "note": "Legacy binary Office (OLE). Full structure not parsed (zero-dependency build); showing recovered strings only."}
    try:
        with path.open("rb") as fh:
            data = fh.read(4 * 1024 * 1024)
    except OSError as exc:
        return {"kind": "ole_legacy", "ok": False, "error": f"cannot read file: {exc}"}
    strings: list[str] = []
    for m in _UTF16_RE.finditer(data):
        strings.append(m.group(0).decode("utf-16-le", "replace"))
    result["recovered_strings"] = strings[:200]
    blob = "\n".join(strings)
    result["iocs"] = extract_iocs(blob)
    return result


# ─── Unified entry point ───────────────────────────────────────────────────
def analyze_document(path: str | Path, filename: str | None = None) -> dict[str, Any]:
    """Parse an uploaded document and return a structured result dict."""
    p = Path(path)
    kind = detect_kind(p, filename)
    if kind == "docx":
        res = analyze_docx(p)
    elif kind == "xlsx":
        res = analyze_xlsx(p)
    elif kind == "pdf":
        res = analyze_pdf(p)
    elif kind == "csv":
        res = analyze_csv(p)
    elif kind == "ole_legacy":
        res = analyze_ole_legacy(p)
    elif kind == "zip":
        res = {"kind": "zip", "ok": True, "note": "ZIP archive; open it to inspect contents."}
    else:
        res = {"kind": "unknown", "ok": False,
               "note": "Not a recognized Word/PDF/Excel/CSV document."}
    res["kind_label"] = _kind_label(kind)
    res["filename"] = filename or p.name
    return res


def format_document_report(res: dict[str, Any]) -> str:
    """Human-readable multi-line report (mirrors image_analysis.format_analysis)."""
    lines: list[str] = []
    add = lines.append
    add(f"=== Document Analysis: {res.get('filename', '')} ===")
    add(f"Type: {res.get('kind_label', res.get('kind', '?'))}")
    if not res.get("ok", False):
        add(f"[!] {res.get('error', 'parse failed')}")
        if res.get("note"):
            add(res["note"])
        return "\n".join(lines)

    meta = res.get("metadata") or {}
    if meta:
        add("\nMetadata:")
        for k, v in meta.items():
            if v:
                add(f"  {k.replace('_', ' ').title()}: {v}")

    kind = res.get("kind")
    if kind == "docx":
        add(f"\nParagraphs: {res.get('paragraph_count', 0)}   Words: {res.get('word_count', 0)}   Chars: {res.get('char_count', 0)}")
        if res.get("macros"):
            add("[!] MACROS PRESENT (vbaProject.bin) — inspect before opening")
        if res.get("hidden_text_runs"):
            add(f"[!] Hidden text runs detected: {res.get('hidden_text_runs')}")
        if res.get("embedded_objects"):
            add(f"[!] Embedded objects: {len(res['embedded_objects'])} -> " + ", ".join(res["embedded_objects"][:8]))
        if res.get("media"):
            add(f"Embedded media: {len(res['media'])} file(s)")
        if res.get("hyperlinks"):
            add(f"\nHyperlinks ({len(res['hyperlinks'])}):")
            for u in res["hyperlinks"][:20]:
                add(f"  {u}")
        if res.get("comments"):
            add(f"\nComments ({len(res['comments'])}):")
            for c in res["comments"][:10]:
                add(f"  - {c[:120]}")
    elif kind == "xlsx":
        add(f"\nSheets: {res.get('sheet_count', 0)}   Shared strings: {res.get('shared_string_count', 0)}   Formulas: {res.get('formula_count', 0)}")
        if res.get("macros"):
            add("[!] MACROS PRESENT (vbaProject.bin)")
        if res.get("hidden_sheets"):
            add(f"[!] Hidden sheets: {', '.join(res['hidden_sheets'])}")
        if res.get("hidden_rows"):
            add(f"[i] Hidden rows: {res['hidden_rows']}")
        add("\nSheet previews:")
        for s in res.get("sheets", [])[:_MAX_SHEETS]:
            hid = " [HIDDEN]" if s.get("hidden") else ""
            add(f"  ▸ {s.get('name')}{hid}  (~{s.get('rows_total', '?')} rows, {s.get('cells', 0)} cells)")
            for r in s.get("preview", [])[:5]:
                add("      | " + " | ".join(x[:28] for x in r[:8]))
        if res.get("comments"):
            add(f"\nCell comments ({len(res['comments'])}):")
            for c in res["comments"][:10]:
                add(f"  - {c[:120]}")
    elif kind == "pdf":
        add(f"\nPages: {res.get('pages', 0)}   Extracted chars: {res.get('char_count', 0)}   Encrypted: {res.get('encrypted')}")
        feats = res.get("features", {})
        risky = [k for k, v in feats.items() if v and k in
                 ("javascript", "open_action", "launch_action", "embedded_files", "rich_media")]
        if res.get("encrypted"):
            add("[!] PDF is ENCRYPTED — content may be inaccessible")
        if risky:
            add(f"[!] Risky features: {', '.join(risky)}")
        if res.get("urls"):
            add(f"\nURLs in text ({len(res['urls'])}):")
            for u in res["urls"][:15]:
                add(f"  {u}")
    elif kind == "csv":
        add(f"\nRows: {res.get('rows_total', 0)}   Columns: {res.get('columns', 0)}   Delimiter: {res.get('delimiter', '')}")
        add("Preview:")
        for r in res.get("preview", [])[:8]:
            add("  | " + " | ".join(x[:28] for x in r[:8]))
    elif kind == "ole_legacy":
        add(res.get("note", ""))
        rs = res.get("recovered_strings", [])
        if rs:
            add(f"\nRecovered strings ({len(rs)}):")
            for s in rs[:15]:
                add(f"  {s[:120]}")

    iocs = res.get("iocs") or {}
    any_ioc = any(iocs.get(k) for k in ("urls", "ips", "emails", "domains"))
    if any_ioc:
        add("\nIndicators of Compromise:")
        for label, key in (("URLs", "urls"), ("IPs", "ips"), ("Emails", "emails"), ("Domains", "domains")):
            vals = iocs.get(key) or []
            if vals:
                add(f"  {label} ({len(vals)}): " + ", ".join(vals[:12]) + (" ..." if len(vals) > 12 else ""))

    text = res.get("text") or ""
    if text.strip():
        add("\nText preview:")
        preview = text[:1200]
        for ln in preview.splitlines():
            if ln.strip():
                add("  " + ln[:160])
        if len(text) > 1200:
            add(f"  ... ({len(text) - 1200} more chars)")
    return "\n".join(lines)

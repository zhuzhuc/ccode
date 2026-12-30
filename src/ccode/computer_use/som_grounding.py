"""MC-17: Lightweight local Set-of-Mark (SoM) pre-annotation pipeline.

Overlays numbered clickable tags (`[1] [2] [3]...`) onto a window screenshot using
structured UIA/AX/AT-SPI controls, OCR boxes, and optional local RapidOCR/ONNX
detection — allowing cloud/local VLMs to output ultra-short mark IDs instead of
raw pixel coordinates, reducing output tokens and eliminating coordinate drift.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .adapter import (
    OCRBlock,
    ScreenshotRecord,
    UIControl,
    WindowInfo,
    is_sensitive_control,
    is_sensitive_ocr_text,
    screen_to_window_relative,
)

_SOM_COLORS = (
    (0.15, 0.45, 0.96),  # blue
    (0.06, 0.65, 0.45),  # emerald
    (0.92, 0.48, 0.08),  # amber
    (0.84, 0.18, 0.48),  # rose
    (0.49, 0.28, 0.92),  # violet
    (0.04, 0.64, 0.74),  # cyan
)


@dataclass(slots=True)
class SomMark:
    mark_id: int
    label: str
    role: str
    x: float          # pixel x inside window image
    y: float          # pixel y inside window image
    width: float
    height: float
    screen_x: float   # logical screen center x
    screen_y: float   # logical screen center y
    norm_x: int       # 0..1000 normalized center x
    norm_y: int       # 0..1000 normalized center y
    source: str       # control | ocr | rapidocr
    control_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SomResult:
    marks: list[SomMark]
    jpeg_bytes: bytes
    width: int
    height: int
    scale: float
    elapsed_ms: float
    engine: str

    def lookup(self, mark_id: int) -> SomMark | None:
        for m in self.marks:
            if m.mark_id == int(mark_id):
                return m
        return None

    def summary_table(self, *, max_items: int = 40) -> list[dict[str, Any]]:
        return [
            {
                "mark": m.mark_id,
                "role": m.role,
                "label": m.label[:60],
                "control_id": m.control_id,
                "norm": [m.norm_x, m.norm_y],
            }
            for m in self.marks[:max_items]
        ]


def _box_iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax0, ay0, aw, ah = a
    bx0, by0, bw, bh = b
    ax1, ay1 = ax0 + aw, ay0 + ah
    bx1, by1 = bx0 + bw, by0 + bh
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    union = max(1.0, aw * ah + bw * bh - inter)
    return inter / union


def _optional_rapidocr_boxes(image_path: Path) -> list[tuple[str, float, float, float, float]]:
    """Optional fast local RapidOCR detection when `rapidocr_onnxruntime` is installed."""
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-not-found]
    except Exception:
        return []
    try:
        engine = RapidOCR()
        result, _ = engine(str(image_path))
        if not result:
            return []
        boxes: list[tuple[str, float, float, float, float]] = []
        for item in result:
            if not item or len(item) < 2:
                continue
            poly, text = item[0], str(item[1] or "").strip()
            if not text or not poly:
                continue
            xs = [float(p[0]) for p in poly]
            ys = [float(p[1]) for p in poly]
            x0, y0 = min(xs), min(ys)
            w, h = max(1.0, max(xs) - x0), max(1.0, max(ys) - y0)
            boxes.append((text, x0, y0, w, h))
        return boxes
    except Exception:
        return []


def build_som_overlay(
    image_path: Path,
    window: WindowInfo,
    *,
    controls: list[UIControl] | None = None,
    ocr_blocks: list[OCRBlock] | None = None,
    max_marks: int = 48,
    max_dim: int = 1280,
    jpeg_quality: int = 76,
    use_rapidocr: bool = False,
) -> SomResult:
    """Build a Set-of-Mark annotated JPEG and structured mark table for fast VLM grounding."""
    import fitz  # pymupdf

    t0 = time.perf_counter()
    pix = fitz.Pixmap(str(image_path))
    img_w, img_h = max(1, int(pix.width)), max(1, int(pix.height))
    sx = img_w / max(1.0, float(window.width or img_w))
    sy = img_h / max(1.0, float(window.height or img_h))

    raw_candidates: list[dict[str, Any]] = []
    engine = "controls"

    # 1. Structured Accessibility / UIA controls (highest precision, zero neural overhead)
    for ctrl in (controls or []):
        if ctrl.sensitive or not ctrl.visible or not ctrl.enabled:
            continue
        if is_sensitive_control(ctrl.role, ctrl.name):
            continue
        if ctrl.width < 4 or ctrl.height < 4:
            continue
        rx, ry = screen_to_window_relative(ctrl.x, ctrl.y, window)
        bx, by = rx * sx, ry * sy
        bw, bh = ctrl.width * sx, ctrl.height * sy
        if bx + bw < 0 or by + bh < 0 or bx > img_w or by > img_h:
            continue
        cx, cy = ctrl.center()
        raw_candidates.append({
            "label": (ctrl.name or ctrl.role or ctrl.control_id)[:60],
            "role": ctrl.role or "control",
            "box": (max(0.0, bx), max(0.0, by), min(img_w - max(0.0, bx), bw), min(img_h - max(0.0, by), bh)),
            "screen_x": cx,
            "screen_y": cy,
            "source": "control",
            "control_id": ctrl.control_id,
        })

    # 2. OCR text boxes (fills gaps for canvas/Electron/custom-drawn apps)
    for blk in (ocr_blocks or []):
        if blk.sensitive or not blk.text.strip() or is_sensitive_ocr_text(blk.text) or is_sensitive_control("", blk.text):
            continue
        if blk.width < 4 or blk.height < 4:
            continue
        bx = max(0.0, float(blk.x))
        by = max(0.0, float(blk.y))
        bw = min(img_w - bx, float(blk.width))
        bh = min(img_h - by, float(blk.height))
        cx_px, cy_px = bx + bw / 2.0, by + bh / 2.0
        raw_candidates.append({
            "label": blk.text.strip()[:60],
            "role": "text",
            "box": (bx, by, bw, bh),
            "screen_x": round(window.x + cx_px / max(0.1, sx), 2),
            "screen_y": round(window.y + cy_px / max(0.1, sy), 2),
            "source": "ocr",
            "control_id": "",
        })
        if engine == "controls":
            engine = "controls+ocr"

    # 3. Optional RapidOCR ONNX fallback when few structured candidates exist
    if use_rapidocr and len(raw_candidates) < 8:
        for text, bx, by, bw, bh in _optional_rapidocr_boxes(image_path):
            cx_px, cy_px = bx + bw / 2.0, by + bh / 2.0
            raw_candidates.append({
                "label": text[:60],
                "role": "text",
                "box": (bx, by, bw, bh),
                "screen_x": round(window.x + cx_px / max(0.1, sx), 2),
                "screen_y": round(window.y + cy_px / max(0.1, sy), 2),
                "source": "rapidocr",
                "control_id": "",
            })
            engine = "rapidocr"

    # Deduplicate heavily overlapping boxes and cap at `max_marks`
    marks: list[SomMark] = []
    accepted_boxes: list[tuple[float, float, float, float]] = []
    for cand in raw_candidates:
        if len(marks) >= max(1, int(max_marks)):
            break
        box = cand["box"]
        if box[2] < 4 or box[3] < 4:
            continue
        if any(_box_iou(box, prev) > 0.72 for prev in accepted_boxes):
            continue
        accepted_boxes.append(box)
        mid = len(marks) + 1
        cx_px = box[0] + box[2] / 2.0
        cy_px = box[1] + box[3] / 2.0
        norm_x = max(0, min(1000, int(round((cx_px / img_w) * 1000))))
        norm_y = max(0, min(1000, int(round((cy_px / img_h) * 1000))))
        marks.append(
            SomMark(
                mark_id=mid,
                label=cand["label"],
                role=cand["role"],
                x=round(box[0], 1),
                y=round(box[1], 1),
                width=round(box[2], 1),
                height=round(box[3], 1),
                screen_x=float(cand["screen_x"]),
                screen_y=float(cand["screen_y"]),
                norm_x=norm_x,
                norm_y=norm_y,
                source=cand["source"],
                control_id=cand["control_id"],
            )
        )

    # Render numbered Set-of-Mark overlays onto a compact JPEG via PyMuPDF
    scale = min(1.0, float(max_dim) / float(max(img_w, img_h)))
    out_w = max(1, int(round(img_w * scale)))
    out_h = max(1, int(round(img_h * scale)))

    doc = fitz.open()
    try:
        page = doc.new_page(width=out_w, height=out_h)
        page.insert_image(fitz.Rect(0, 0, out_w, out_h), filename=str(image_path))
        for m in marks:
            color = _SOM_COLORS[(m.mark_id - 1) % len(_SOM_COLORS)]
            rx0 = m.x * scale
            ry0 = m.y * scale
            rx1 = min(float(out_w), (m.x + m.width) * scale)
            ry1 = min(float(out_h), (m.y + m.height) * scale)
            page.draw_rect(fitz.Rect(rx0, ry0, max(rx0 + 2, rx1), max(ry0 + 2, ry1)), color=color, width=1.4)
            tag = str(m.mark_id)
            tag_w = max(14.0, len(tag) * 6.5 + 6.0)
            tag_h = 13.0
            tx0 = max(0.0, min(float(out_w) - tag_w, rx0))
            ty0 = max(0.0, ry0 - tag_h) if ry0 >= tag_h else ry0
            tag_rect = fitz.Rect(tx0, ty0, tx0 + tag_w, ty0 + tag_h)
            page.draw_rect(tag_rect, color=color, fill=color)
            page.insert_text(
                fitz.Point(tx0 + 3.0, ty0 + 10.0),
                tag,
                fontsize=9.0,
                color=(1.0, 1.0, 1.0),
            )
        out_pix = page.get_pixmap(dpi=72, colorspace=fitz.csRGB, alpha=False)
        jpeg_bytes = out_pix.tobytes("jpeg", jpg_quality=max(45, min(95, int(jpeg_quality))))
    finally:
        doc.close()

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return SomResult(
        marks=marks,
        jpeg_bytes=jpeg_bytes,
        width=out_w,
        height=out_h,
        scale=round(scale, 4),
        elapsed_ms=elapsed_ms,
        engine=engine,
    )


def extract_ocr_grounding(
    window: WindowInfo,
    frame: ScreenshotRecord,
    ocr_blocks: list[OCRBlock],
    *,
    max_items: int = 48,
) -> list[dict[str, Any]]:
    """CU-13: Convert sanitized local OCR blocks into structured planner targets (zero images sent to model)."""
    img_w = max(1, int(frame.width or 0))
    img_h = max(1, int(frame.height or 0))
    win_w = float(window.width or img_w)
    win_h = float(window.height or img_h)
    sx = img_w / max(1.0, win_w)
    sy = img_h / max(1.0, win_h)

    accepted: list[tuple[float, float, float, float]] = []
    targets: list[dict[str, Any]] = []
    for blk in (ocr_blocks or []):
        if len(targets) >= max(1, int(max_items)):
            break
        text = (blk.text or "").strip()
        if not text or blk.sensitive or is_sensitive_ocr_text(text) or is_sensitive_control("", text):
            continue
        bx = max(0.0, float(blk.x))
        by = max(0.0, float(blk.y))
        bw = min(float(img_w) - bx, max(0.0, float(blk.width)))
        bh = min(float(img_h) - by, max(0.0, float(blk.height)))
        if bw < 4.0 or bh < 4.0:
            continue
        cx_px = bx + bw / 2.0
        cy_px = by + bh / 2.0
        # Never expose or target OCR blocks overlapping privacy-redacted masks
        if any(
            left - 4.0 <= cx_px <= left + mw + 4.0 and top - 4.0 <= cy_px <= top + mh + 4.0
            for left, top, mw, mh in (frame.masks or ())
        ):
            continue
        box = (bx, by, bw, bh)
        if any(_box_iou(box, prev) > 0.72 for prev in accepted):
            continue
        accepted.append(box)
        norm_x = max(1, min(999, int(round((cx_px / img_w) * 1000))))
        norm_y = max(1, min(999, int(round((cy_px / img_h) * 1000))))
        screen_x = round(window.x + cx_px / max(0.1, sx), 2)
        screen_y = round(window.y + cy_px / max(0.1, sy), 2)
        targets.append({
            "id": len(targets) + 1,
            "text": text[:80],
            "x": round(bx, 1),
            "y": round(by, 1),
            "width": round(bw, 1),
            "height": round(bh, 1),
            "norm_x": norm_x,
            "norm_y": norm_y,
            "screen_x": screen_x,
            "screen_y": screen_y,
        })
    return targets


def resolve_som_mark(mark_id: int, marks: list[SomMark]) -> dict[str, Any] | None:
    """Resolve a VLM mark choice (`mark_id`) into executable control or screen coordinates."""
    for m in marks:
        if m.mark_id == int(mark_id):
            return {
                "mark_id": m.mark_id,
                "control_id": m.control_id,
                "label": m.label,
                "screen_x": m.screen_x,
                "screen_y": m.screen_y,
                "norm_x": m.norm_x,
                "norm_y": m.norm_y,
            }
    return None

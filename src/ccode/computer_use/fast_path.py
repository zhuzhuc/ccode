"""Low-latency Computer Use perception helpers:
- Fast aspect-preserving screenshot downscaling + JPEG encoding (PyMuPDF / fitz)
- 64-bit perceptual difference hash (dHash) for frame-diff & hotspot fingerprinting
- Thread-safe bounded LRU+TTL ScreenFingerprintCache
- Lightweight StageTimer for per-step P50/P95 latency telemetry
"""
from __future__ import annotations

import base64
import hashlib
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def encode_window_image_fast(
    image_path: Path,
    *,
    max_dim: int = 1280,
    quality: int = 75,
) -> tuple[str, str, int, int]:
    """Compress a window screenshot for fast VLM transmission while preserving aspect ratio.

    Returns `(mime_type, base64_payload, out_width, out_height)`.
    Normalized 0..1000 coordinates remain identical because aspect ratio is strictly preserved.
    """
    raw_bytes = image_path.read_bytes()
    cap = max(320, int(max_dim or 1280))
    jpg_q = max(45, min(92, int(quality or 75)))
    try:
        import fitz  # pymupdf

        pix = fitz.Pixmap(str(image_path))
        orig_w, orig_h = int(pix.width), int(pix.height)
        if orig_w <= 0 or orig_h <= 0:
            return "image/png", base64.b64encode(raw_bytes).decode("ascii"), orig_w, orig_h
        if pix.alpha:
            pix = fitz.Pixmap(pix, 0)
        if pix.n != 3:
            pix = fitz.Pixmap(fitz.csRGB, pix)

        longest = max(orig_w, orig_h)
        if longest > cap:
            scale = cap / float(longest)
            out_w = max(1, int(round(orig_w * scale)))
            out_h = max(1, int(round(orig_h * scale)))
            doc = fitz.open()
            try:
                page = doc.new_page(width=out_w, height=out_h)
                page.insert_image(fitz.Rect(0, 0, out_w, out_h), pixmap=pix)
                pix = page.get_pixmap(dpi=72, colorspace=fitz.csRGB, alpha=False)
            finally:
                doc.close()
        out_w, out_h = int(pix.width), int(pix.height)
        jpeg_bytes = pix.tobytes(output="jpg", jpg_quality=jpg_q)
        if jpeg_bytes and len(jpeg_bytes) < len(raw_bytes):
            return "image/jpeg", base64.b64encode(jpeg_bytes).decode("ascii"), out_w, out_h
        return "image/png", base64.b64encode(raw_bytes).decode("ascii"), orig_w, orig_h
    except Exception:
        return "image/png", base64.b64encode(raw_bytes).decode("ascii"), 0, 0


def compute_dhash64(image_path: Path) -> int:
    """Compute a 64-bit horizontal difference hash (9x8 grayscale) in <5ms via PyMuPDF."""
    import fitz

    pix = fitz.Pixmap(str(image_path))
    if pix.alpha:
        pix = fitz.Pixmap(pix, 0)
    if pix.n != 1:
        pix = fitz.Pixmap(fitz.csGRAY, pix)

    doc = fitz.open()
    try:
        page = doc.new_page(width=9, height=8)
        page.insert_image(fitz.Rect(0, 0, 9, 8), pixmap=pix)
        tiny = page.get_pixmap(dpi=72, colorspace=fitz.csGRAY, alpha=False)
        samples = tiny.samples
        w, h = int(tiny.width), int(tiny.height)
    finally:
        doc.close()

    if w < 9 or h < 8 or len(samples) < 9 * 8:
        return 0
    bits = 0
    for row in range(8):
        row_off = row * w
        for col in range(8):
            bits = (bits << 1) | (1 if samples[row_off + col] > samples[row_off + col + 1] else 0)
    return bits


def hamming_distance(a: int, b: int) -> int:
    return (int(a) ^ int(b)).bit_count()


def controls_signature(controls: list[dict[str, Any]]) -> str:
    """Build a compact stable digest of visible controls (excluding transient scroll offsets)."""
    parts = [
        f"{c.get('role', '')}|{c.get('name', '')}|{int(bool(c.get('focused')))}|{int(bool(c.get('scrollable')))}"
        for c in (controls or [])[:48]
    ]
    raw = "\n".join(parts).encode("utf-8", errors="ignore")
    return hashlib.sha256(raw).hexdigest()[:16]


@dataclass
class FingerprintEntry:
    app: str
    title_norm: str
    controls_sig: str
    dhash: int
    goal_hash: str
    payload: dict[str, Any]
    created_at: float
    expires_at: float


class ScreenFingerprintCache:
    """Bounded LRU + TTL cache for repeated hotspot UI screens (0ms local hits)."""

    def __init__(self, *, max_entries: int = 128, ttl_s: float = 180.0, max_hamming: int = 4) -> None:
        self.max_entries = max(8, int(max_entries))
        self.ttl_s = max(5.0, float(ttl_s))
        self.max_hamming = max(0, min(16, int(max_hamming)))
        self._lock = threading.Lock()
        self._items: OrderedDict[str, FingerprintEntry] = OrderedDict()
        self._hits = 0
        self._misses = 0

    @staticmethod
    def _goal_hash(goal: str) -> str:
        norm = " ".join((goal or "").strip().lower().split())
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _bucket_key(app: str, title: str, controls_sig: str, goal_hash: str) -> str:
        return f"{(app or '').strip().lower()}|{(title or '').strip().lower()[:80]}|{controls_sig}|{goal_hash}"

    def _prune_locked(self, now: float) -> None:
        expired = [k for k, v in self._items.items() if now > v.expires_at]
        for k in expired:
            self._items.pop(k, None)

    def lookup(
        self,
        *,
        app: str,
        title: str,
        controls_sig: str,
        dhash: int,
        goal: str,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        t = time.monotonic() if now is None else now
        gh = self._goal_hash(goal)
        bucket = self._bucket_key(app, title, controls_sig, gh)
        with self._lock:
            self._prune_locked(t)
            entry = self._items.get(bucket)
            if entry is not None and hamming_distance(entry.dhash, dhash) <= self.max_hamming:
                self._items.move_to_end(bucket)
                self._hits += 1
                return dict(entry.payload)
            self._misses += 1
            return None

    def store(
        self,
        *,
        app: str,
        title: str,
        controls_sig: str,
        dhash: int,
        goal: str,
        payload: dict[str, Any],
        now: float | None = None,
    ) -> None:
        t = time.monotonic() if now is None else now
        gh = self._goal_hash(goal)
        bucket = self._bucket_key(app, title, controls_sig, gh)
        with self._lock:
            self._prune_locked(t)
            self._items[bucket] = FingerprintEntry(
                app=(app or "").strip().lower(),
                title_norm=(title or "").strip().lower()[:80],
                controls_sig=controls_sig,
                dhash=int(dhash),
                goal_hash=gh,
                payload=dict(payload),
                created_at=t,
                expires_at=t + self.ttl_s,
            )
            self._items.move_to_end(bucket)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def invalidate_app(self, app: str) -> int:
        target = (app or "").strip().lower()
        with self._lock:
            keys = [k for k, v in self._items.items() if v.app == target]
            for k in keys:
                self._items.pop(k, None)
            return len(keys)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            return {
                "entries": len(self._items),
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(self._hits / total, 3) if total else 0.0,
            }


@dataclass
class StageTimer:
    """Collects per-stage millisecond timings across a Computer Use step or turn."""

    stages: dict[str, list[float]] = field(default_factory=dict)

    def record(self, stage: str, elapsed_ms: float) -> None:
        self.stages.setdefault(stage, []).append(round(max(0.0, float(elapsed_ms)), 1))

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, values in self.stages.items():
            if not values:
                continue
            ordered = sorted(values)
            p50 = ordered[len(ordered) // 2]
            p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
            out[name] = {
                "count": len(values),
                "last_ms": values[-1],
                "p50_ms": p50,
                "p95_ms": p95,
                "total_ms": round(sum(values), 1),
            }
        return out

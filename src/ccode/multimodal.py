"""True multimodal image, video & audio preparation, Gemini Files API upload, and provider vision rules."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

IMAGE_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
    ".heic", ".heif", ".tif", ".tiff", ".svg", ".avif",
})
VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".flv", ".wmv"})
AUDIO_EXTENSIONS = frozenset({".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus"})

# Models that support multimodal image inputs.
OLLAMA_VISION_RE = re.compile(
    r"(?:llava|vision|qwen2\.?5?-?vl|qwen3-?vl|qwen-?vl|minicpm-v|llama3\.2-vision|llama4|"
    r"gemma3|pixtral|moondream|bakllava|cogvlm|internvl|glm-?4\.?\d*v|kimi-?vl|mistral-small3\.1)",
    re.IGNORECASE,
)
OPENAI_VISION_RE = re.compile(
    r"(?:gpt-4o|gpt-4\.1|gpt-4\.5|gpt-5|gpt-6|gpt-4-turbo|gpt-4-vision|chatgpt-4o|o1\b|o3|o4)",
    re.IGNORECASE,
)
CUSTOM_VISION_HINT_RE = re.compile(
    r"(?:vl\b|-vl|vision|4v|5v|4\.6v|4\.5v|gpt-4o|gpt-4\.1|gpt-5|gemini|claude|pixtral|"
    r"llava|internvl|kimi-?vl|minicpm-v|cogvlm|gemma3|omni|multimodal|step-1v|doubao-1\.5-vision)",
    re.IGNORECASE,
)
GEMINI_MODEL_RE = re.compile(r"gemini", re.IGNORECASE)
CLAUDE_VISION_RE = re.compile(r"claude", re.IGNORECASE)

# Cache uploaded Gemini Files API URIs by (sha256, api_key_hash) -> (uri, mime_type, expires_epoch)
_GEMINI_FILE_CACHE: dict[tuple[str, str], tuple[str, str, float]] = {}
_GEMINI_INLINE_MAX_BYTES = 16 * 1024 * 1024  # 16 MiB raw -> ~21 MiB base64

# Runtime cache of Ollama /api/show vision capabilities: model_name -> bool
_OLLAMA_PROBED_VISION: dict[str, bool] = {}

# Learned & user-overridden vision capability prefs for custom/OpenAI-compat endpoints
# Key: f"{base_url.rstrip('/').lower()}::{model.strip().lower()}" -> {"mode": "auto"|"force_on"|"force_off", "learned": bool|None, "updated_at": float}
_CUSTOM_VISION_PREFS: dict[str, dict[str, Any]] = {}
_CUSTOM_VISION_PREFS_PATH: Path | None = None


def configure_vision_prefs_store(path: Path) -> None:
    """Bind persistent JSON store for learned/manual custom-model vision preferences."""
    global _CUSTOM_VISION_PREFS_PATH
    _CUSTOM_VISION_PREFS_PATH = path
    _CUSTOM_VISION_PREFS.clear()
    try:
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k, v in raw.items():
                    if isinstance(k, str) and isinstance(v, dict):
                        _CUSTOM_VISION_PREFS[k] = v
    except Exception:
        pass


def _save_vision_prefs() -> None:
    if _CUSTOM_VISION_PREFS_PATH is None:
        return
    try:
        _CUSTOM_VISION_PREFS_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _CUSTOM_VISION_PREFS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(_CUSTOM_VISION_PREFS, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_CUSTOM_VISION_PREFS_PATH)
    except Exception:
        pass


def _vision_pref_key(base_url: str, model: str) -> str:
    return f"{(base_url or '').strip().rstrip('/').lower()}::{(model or '').strip().lower()}"


def get_custom_vision_pref(base_url: str, model: str) -> dict[str, Any]:
    key = _vision_pref_key(base_url, model)
    entry = dict(_CUSTOM_VISION_PREFS.get(key) or {})
    mode = str(entry.get("mode") or "auto")
    if mode not in {"auto", "force_on", "force_off"}:
        mode = "auto"
    learned = entry.get("learned") if isinstance(entry.get("learned"), bool) else None
    hinted = bool(CUSTOM_VISION_HINT_RE.search(model or ""))
    if mode == "force_on":
        effective = True
    elif mode == "force_off":
        effective = False
    elif learned is not None:
        effective = learned
    else:
        effective = True  # optimistic by default on custom OpenAI-compat; auto-learns on 400 rejection
    return {
        "key": key,
        "mode": mode,
        "learned": learned,
        "hinted": hinted,
        "effective": effective,
    }


def set_custom_vision_pref(base_url: str, model: str, mode: str) -> dict[str, Any]:
    clean_mode = mode if mode in {"auto", "force_on", "force_off"} else "auto"
    key = _vision_pref_key(base_url, model)
    cur = dict(_CUSTOM_VISION_PREFS.get(key) or {})
    cur["mode"] = clean_mode
    if clean_mode == "force_on":
        cur["learned"] = True
    elif clean_mode == "auto":
        cur.pop("learned", None)
    cur["updated_at"] = time.time()
    _CUSTOM_VISION_PREFS[key] = cur
    _save_vision_prefs()
    return get_custom_vision_pref(base_url, model)


def record_custom_vision_outcome(base_url: str, model: str, supported: bool) -> None:
    key = _vision_pref_key(base_url, model)
    cur = dict(_CUSTOM_VISION_PREFS.get(key) or {})
    if cur.get("mode") in {"force_on", "force_off"}:
        return
    if cur.get("learned") is supported:
        return
    cur["mode"] = cur.get("mode") or "auto"
    cur["learned"] = bool(supported)
    cur["updated_at"] = time.time()
    _CUSTOM_VISION_PREFS[key] = cur
    _save_vision_prefs()


def set_ollama_vision_capability(model: str, supported: bool) -> None:
    clean = (model or "").strip().lower()
    if clean:
        _OLLAMA_PROBED_VISION[clean] = bool(supported)


def get_ollama_vision_capability(model: str) -> bool | None:
    clean = (model or "").strip().lower()
    if not clean:
        return None
    if clean in _OLLAMA_PROBED_VISION:
        return _OLLAMA_PROBED_VISION[clean]
    base = clean.split(":", 1)[0]
    if base in _OLLAMA_PROBED_VISION:
        return _OLLAMA_PROBED_VISION[base]
    return None


@dataclass
class PreparedImage:
    path: Path
    filename: str
    mime_type: str
    width: int
    height: int
    size_bytes: int
    b64: str
    label: str = ""
    source_kind: str = "image"  # image | video_frame | gif_frame | image_tile | pdf_page | tool_screenshot
    detail: str = "auto"  # low | auto | high

    @property
    def data_url(self) -> str:
        return f"data:{self.mime_type};base64,{self.b64}"

    @property
    def est_tokens(self) -> int:
        return estimate_image_tokens(self.width, self.height, self.detail)


@dataclass
class PreparedVideo:
    path: Path
    filename: str
    mime_type: str
    duration_s: float
    width: int
    height: int
    fps: float
    size_bytes: int
    sha256: str = ""
    frames: list[PreparedImage] = field(default_factory=list)
    poster_path: Path | None = None
    ffmpeg_available: bool = False
    scene_detected: bool = False
    transcript: str = ""


@dataclass
class PreparedAudio:
    path: Path
    filename: str
    mime_type: str
    duration_s: float
    size_bytes: int
    sha256: str = ""
    transcript: str = ""


@dataclass
class MediaBundle:
    """Normalized multimodal attachments resolved for a single chat turn."""
    images: list[PreparedImage] = field(default_factory=list)
    videos: list[PreparedVideo] = field(default_factory=list)
    audios: list[PreparedAudio] = field(default_factory=list)
    pdf_paths: list[tuple[Path, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    detail: str = "auto"

    @property
    def has_media(self) -> bool:
        return bool(self.images or self.videos or self.audios or self.pdf_paths)

    def all_visual_images(self) -> list[PreparedImage]:
        """Images plus extracted video keyframes for frame-based multimodal models."""
        out: list[PreparedImage] = list(self.images)
        for vid in self.videos:
            out.extend(vid.frames)
        return out

    def prompt_header(self, *, native_video: bool = False, native_audio: bool = False) -> str:
        parts: list[str] = []
        if self.images:
            desc = ", ".join(
                (f"{im.filename} [{im.label}] ({im.width}x{im.height})" if im.label else f"{im.filename} ({im.width}x{im.height})")
                if im.width else im.filename
                for im in self.images
            )
            detail_tag = {"low": "低清省流", "high": "高清细节", "auto": "自动清晰度"}.get(self.detail, "自动清晰度")
            parts.append(f"[已随本轮消息直接发送 {len(self.images)} 张图片给视觉模型（{detail_tag}）：{desc}]")
        for vid in self.videos:
            dur = format_duration(vid.duration_s)
            res = f"{vid.width}x{vid.height}" if vid.width else "unknown"
            if native_video:
                parts.append(f"[已随本轮消息直接上传原始视频文件给模型原生理解：{vid.filename} · {dur} · {res}]")
            elif vid.frames:
                stamps = ", ".join(f.label for f in vid.frames if f.label)
                method = "场景变化检测 + 时间轴" if vid.scene_detected else "时间轴均匀"
                parts.append(
                    f"[已从用户上传的视频 {vid.filename}（时长 {dur}，分辨率 {res}）按{method}抽取 "
                    f"{len(vid.frames)} 张关键帧图片（时间戳：{stamps}）发送给视觉模型，请结合各帧时间顺序理解并回答。]"
                )
            else:
                parts.append(
                    f"[用户上传了视频 {vid.filename}（时长 {dur}，分辨率 {res}），"
                    "但当前环境未安装 ffmpeg，无法为非原生视频模型抽帧；建议切换 Google Gemini API 或安装 ffmpeg。]"
                )
            if vid.transcript:
                parts.append(f"[视频音轨转写（{vid.filename}）]\n{vid.transcript[:4000]}")
        for aud in self.audios:
            dur = format_duration(aud.duration_s)
            if native_audio:
                parts.append(f"[已随本轮消息直接上传原始音频文件给模型原生理解：{aud.filename} · {dur} · {aud.mime_type}]")
            elif aud.transcript:
                parts.append(f"[音频转写内容（{aud.filename} · {dur}）]\n{aud.transcript[:6000]}")
            else:
                parts.append(
                    f"[用户上传了音频 {aud.filename}（时长 {dur}，{aud.mime_type}），"
                    "当前模型不支持原生音频理解；建议切换 Google Gemini API 以直接听懂音频内容。]"
                )
        if self.notes:
            parts.extend(self.notes)
        return "\n".join(parts)


def is_image_file(filename: str, file_type: str = "") -> bool:
    ext = Path(str(filename or "")).suffix.lower()
    ft = str(file_type or "").lower()
    return ext in IMAGE_EXTENSIONS or "image" in ft or "svg" in ft


def is_video_file(filename: str, file_type: str = "") -> bool:
    ext = Path(str(filename or "")).suffix.lower()
    ft = str(file_type or "").lower()
    return ext in VIDEO_EXTENSIONS or "video" in ft


def is_audio_file(filename: str, file_type: str = "") -> bool:
    ext = Path(str(filename or "")).suffix.lower()
    ft = str(file_type or "").lower()
    return ext in AUDIO_EXTENSIONS or "audio" in ft


def media_kind(filename: str, file_type: str = "") -> str | None:
    if is_image_file(filename, file_type):
        return "image"
    if is_video_file(filename, file_type):
        return "video"
    if is_audio_file(filename, file_type):
        return "audio"
    return None


def mime_for_path(path: Path | str, default: str = "application/octet-stream") -> str:
    ext = Path(str(path)).suffix.lower()
    overrides = {
        ".webp": "image/webp",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".heic": "image/heic",
        ".heif": "image/heif",
        ".svg": "image/svg+xml",
        ".avif": "image/avif",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".mov": "video/quicktime",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".flac": "audio/flac",
        ".aac": "audio/aac",
        ".opus": "audio/opus",
    }
    if ext in overrides:
        return overrides[ext]
    guessed = mimetypes.guess_type(str(path))[0]
    return guessed or default


def format_duration(seconds: float) -> str:
    total = max(0, int(round(float(seconds or 0))))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def estimate_image_tokens(width: int, height: int, detail: str = "auto") -> int:
    """Estimate vision token cost (aligned with OpenAI 512px tile billing / Gemini media budget)."""
    d = (detail or "auto").strip().lower()
    if d == "low":
        return 85
    w = max(1, int(width or 0))
    h = max(1, int(height or 0))
    if w == 1 and h == 1:
        return 255
    # Fit within 2048x2048 then shortest side <= 768 (high) or 1024 cap (auto)
    cap = 2048 if d == "high" else 1600
    if max(w, h) > cap:
        scale = cap / max(w, h)
        w, h = max(1, int(w * scale)), max(1, int(h * scale))
    short = min(w, h)
    if short > 768:
        scale = 768 / short
        w, h = max(1, int(w * scale)), max(1, int(h * scale))
    tiles = math.ceil(w / 512) * math.ceil(h / 512)
    return 85 + 170 * max(1, tiles)


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


def _convert_heic_to_jpeg(path: Path, cache_dir: Path | None = None) -> bytes | None:
    """Decode iPhone/macOS HEIC/HEIF to JPEG via pillow-heif or native macOS sips."""
    try:
        import pillow_heif  # type: ignore
        pillow_heif.register_heif_opener()
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=88, optimize=True)
            return buf.getvalue()
    except Exception:
        pass
    if sys.platform == "darwin" and shutil.which("sips") and path.is_file():
        out_dir = cache_dir or path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(f"{path}:{path.stat().st_size}:{path.stat().st_mtime_ns}".encode()).hexdigest()[:14]
        out_jpg = out_dir / f"heic_{digest}.jpg"
        if out_jpg.is_file() and out_jpg.stat().st_size > 100:
            return out_jpg.read_bytes()
        try:
            proc = subprocess.run(
                ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "88", str(path), "--out", str(out_jpg)],
                capture_output=True, timeout=15, check=False,
            )
            if proc.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 100:
                return out_jpg.read_bytes()
        except Exception:
            pass
    return None


def _rasterize_svg_to_png(path: Path, *, max_dim: int = 1600) -> bytes | None:
    """Rasterize SVG vector files to crisp high-DPI PNG via PyMuPDF (fitz)."""
    if not path.is_file():
        return None
    try:
        import fitz  # PyMuPDF
        raw = path.read_bytes()
        doc = fitz.open(stream=raw, filetype="svg")
        try:
            if len(doc) < 1:
                return None
            page = doc[0]
            rect = page.rect
            scale = 2.0
            longest = max(rect.width, rect.height, 1.0)
            if longest * scale > max_dim:
                scale = max(0.5, max_dim / longest)
            elif longest < 320:
                scale = min(4.0, 640 / longest)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=True)
            return pix.tobytes("png")
        finally:
            doc.close()
    except Exception:
        return None


def ensure_browser_image_bytes(path: Path, cache_dir: Path | None = None) -> tuple[bytes, str] | None:
    """Convert non-browser-native image formats (HEIC/HEIF/TIFF) to JPEG for clean preview."""
    ext = path.suffix.lower()
    if ext in {".heic", ".heif"}:
        converted = _convert_heic_to_jpeg(path, cache_dir=cache_dir)
        if converted:
            return converted, "image/jpeg"
    if ext in {".tif", ".tiff", ".bmp"}:
        try:
            from PIL import Image, ImageOps
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=88, optimize=True)
                return buf.getvalue(), "image/jpeg"
        except Exception:
            pass
    return None


def probe_image_meta(path: Path, *, cache_dir: Path | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "media_kind": "image",
        "mime_type": mime_for_path(path, "image/png"),
        "width": 0,
        "height": 0,
        "est_tokens": 255,
    }
    ext = path.suffix.lower()
    try:
        if ext == ".svg":
            png_bytes = _rasterize_svg_to_png(path, max_dim=1200)
            if png_bytes:
                from PIL import Image
                with Image.open(io.BytesIO(png_bytes)) as im:
                    meta["width"], meta["height"] = int(im.width), int(im.height)
        elif ext in {".heic", ".heif"}:
            jpg_bytes = _convert_heic_to_jpeg(path, cache_dir=cache_dir)
            if jpg_bytes:
                from PIL import Image
                with Image.open(io.BytesIO(jpg_bytes)) as im:
                    meta["width"], meta["height"] = int(im.width), int(im.height)
                meta["compat_preview"] = True
        else:
            from PIL import Image, ImageOps
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                meta["width"], meta["height"] = int(im.width), int(im.height)
                if getattr(im, "is_animated", False) and getattr(im, "n_frames", 1) > 1:
                    meta["animated"] = True
                    meta["frame_count"] = int(getattr(im, "n_frames", 1))
    except Exception:
        pass
    if meta["width"] and meta["height"]:
        meta["est_tokens"] = estimate_image_tokens(meta["width"], meta["height"], "auto")
    return meta


def probe_audio_meta(path: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "media_kind": "audio",
        "mime_type": mime_for_path(path, "audio/mpeg"),
        "duration_s": 0.0,
    }
    probe = ffprobe_path()
    if not probe or not path.is_file():
        return meta
    try:
        proc = subprocess.run(
            [probe, "-v", "error", "-print_format", "json", "-show_format", str(path)],
            capture_output=True, text=True, timeout=10, check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            fmt = (json.loads(proc.stdout) or {}).get("format") or {}
            if fmt.get("duration"):
                meta["duration_s"] = round(float(fmt["duration"]), 2)
    except Exception:
        pass
    return meta


def probe_video_meta(path: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "media_kind": "video",
        "mime_type": mime_for_path(path, "video/mp4"),
        "duration_s": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
    }
    probe = ffprobe_path()
    if not probe or not path.is_file():
        return meta
    try:
        proc = subprocess.run(
            [
                probe, "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(path),
            ],
            capture_output=True, text=True, timeout=12, check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return meta
        info = json.loads(proc.stdout)
        fmt = info.get("format") or {}
        if fmt.get("duration"):
            try:
                meta["duration_s"] = round(float(fmt["duration"]), 2)
            except ValueError:
                pass
        for st in info.get("streams") or []:
            if st.get("codec_type") == "video":
                meta["width"] = int(st.get("width") or 0)
                meta["height"] = int(st.get("height") or 0)
                if not meta["duration_s"] and st.get("duration"):
                    try:
                        meta["duration_s"] = round(float(st["duration"]), 2)
                    except ValueError:
                        pass
                rate = str(st.get("avg_frame_rate") or st.get("r_frame_rate") or "")
                if "/" in rate:
                    num, den = rate.split("/", 1)
                    try:
                        d_val = float(den)
                        if d_val > 0:
                            meta["fps"] = round(float(num) / d_val, 2)
                    except ValueError:
                        pass
                break
    except Exception:
        pass
    return meta


def generate_image_thumb(path: Path, cache_dir: Path, file_id: str, *, max_dim: int = 360) -> Path | None:
    """Generate a lightweight cached JPEG thumbnail so UI galleries never load 10MB raw originals."""
    if not path.is_file():
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_path = cache_dir / f"{file_id}_thumb_{max_dim}.jpg"
    if out_path.is_file() and out_path.stat().st_size > 100:
        return out_path
    ext = path.suffix.lower()
    try:
        from PIL import Image, ImageOps
        raw_bytes: bytes | None = None
        if ext == ".svg":
            raw_bytes = _rasterize_svg_to_png(path, max_dim=max_dim * 2)
        elif ext in {".heic", ".heif"}:
            raw_bytes = _convert_heic_to_jpeg(path, cache_dir=cache_dir)
        else:
            raw_bytes = path.read_bytes()
        if not raw_bytes:
            return None
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im = ImageOps.exif_transpose(im)
            if getattr(im, "is_animated", False):
                im.seek(0)
            im.thumbnail((max_dim, max_dim))
            if im.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                rgba = im.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            im.save(out_path, format="JPEG", quality=82, optimize=True)
        if out_path.is_file() and out_path.stat().st_size > 100:
            return out_path
    except Exception:
        pass
    return None


def generate_video_poster(path: Path, cache_dir: Path, file_id: str) -> Path | None:
    """Extract a crisp JPEG poster frame for video thumbnails (ffmpeg with macOS qlmanage fallback)."""
    if not path.is_file():
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_path = cache_dir / f"{file_id}_poster.jpg"
    if out_path.is_file() and out_path.stat().st_size > 200:
        return out_path
    ff = ffmpeg_path()
    if ff:
        meta = probe_video_meta(path)
        dur = float(meta.get("duration_s") or 0.0)
        seek = min(1.5, dur * 0.1) if dur > 0.4 else 0.0
        try:
            proc = subprocess.run(
                [
                    ff, "-y", "-ss", f"{seek:.2f}", "-i", str(path),
                    "-frames:v", "1", "-vf", "scale='min(720,iw)':-2",
                    "-q:v", "3", str(out_path),
                ],
                capture_output=True, timeout=15, check=False,
            )
            if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 100:
                return out_path
            proc2 = subprocess.run(
                [
                    ff, "-y", "-i", str(path), "-frames:v", "1",
                    "-vf", "scale='min(720,iw)':-2", "-q:v", "3", str(out_path),
                ],
                capture_output=True, timeout=15, check=False,
            )
            if proc2.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 100:
                return out_path
        except Exception:
            pass
    # Zero-ffmpeg macOS native fallback via QuickLook (`qlmanage`)
    if sys.platform == "darwin" and shutil.which("qlmanage"):
        ql_dir = cache_dir / f"ql_{file_id}"
        try:
            ql_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["qlmanage", "-t", "-s", "720", "-o", str(ql_dir), str(path)],
                capture_output=True, timeout=12, check=False,
            )
            pngs = sorted(ql_dir.glob("*.png"))
            if pngs:
                from PIL import Image
                with Image.open(pngs[0]) as im:
                    im.convert("RGB").save(out_path, format="JPEG", quality=84, optimize=True)
                shutil.rmtree(ql_dir, ignore_errors=True)
                if out_path.is_file() and out_path.stat().st_size > 100:
                    return out_path
        except Exception:
            shutil.rmtree(ql_dir, ignore_errors=True)
    return None


def _save_pil_to_prepared(
    im: Any,
    *,
    filename: str,
    mime: str,
    max_dim: int,
    max_bytes: int,
    label: str,
    source_kind: str,
    detail: str,
    cache_dir: Path | None,
) -> PreparedImage:
    from PIL import Image
    work = im.copy()
    if max(work.width, work.height) > max_dim:
        work.thumbnail((max_dim, max_dim))
    width, height = int(work.width), int(work.height)
    buf = io.BytesIO()
    if work.mode in ("RGBA", "LA", "P") and mime == "image/png":
        work.save(buf, format="PNG", optimize=True)
        out_mime, ext = "image/png", ".png"
        if len(buf.getvalue()) > max_bytes:
            buf = io.BytesIO()
            bg = Image.new("RGB", work.size, (255, 255, 255))
            rgba = work.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            bg.save(buf, format="JPEG", quality=86, optimize=True)
            out_mime, ext = "image/jpeg", ".jpg"
    else:
        if work.mode != "RGB":
            work = work.convert("RGB")
        q = 90 if detail == "high" else (78 if detail == "low" else 86)
        work.save(buf, format="JPEG", quality=q, optimize=True)
        out_mime, ext = "image/jpeg", ".jpg"
    encoded_bytes = buf.getvalue()
    out_path = Path(filename)
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(encoded_bytes).hexdigest()[:14]
        norm_file = cache_dir / f"norm_{digest}{ext}"
        if not norm_file.is_file():
            norm_file.write_bytes(encoded_bytes)
        out_path = norm_file
    b64 = base64.b64encode(encoded_bytes).decode("ascii")
    return PreparedImage(
        path=out_path,
        filename=filename,
        mime_type=out_mime,
        width=width,
        height=height,
        size_bytes=len(encoded_bytes),
        b64=b64,
        label=label,
        source_kind=source_kind,
        detail=detail,
    )


def prepare_image(
    path: Path,
    *,
    filename: str = "",
    max_dim: int | None = None,
    max_bytes: int = 4_000_000,
    label: str = "",
    source_kind: str = "image",
    detail: str = "auto",
    cache_dir: Path | None = None,
) -> PreparedImage:
    """Normalize & resize an image (including HEIC/HEIF/SVG/TIFF) for multimodal vision models."""
    fname = filename or path.name
    clean_detail = detail if detail in {"low", "auto", "high"} else "auto"
    eff_dim = max_dim if max_dim is not None else (768 if clean_detail == "low" else (2048 if clean_detail == "high" else 1600))
    ext = path.suffix.lower()
    raw_bytes = path.read_bytes()
    mime = mime_for_path(path, "image/png")
    width, height = 0, 0
    out_path = path
    encoded_bytes = raw_bytes

    if ext == ".svg":
        svg_png = _rasterize_svg_to_png(path, max_dim=eff_dim)
        if svg_png:
            raw_bytes = svg_png
            mime = "image/png"
    elif ext in {".heic", ".heif"}:
        heic_jpg = _convert_heic_to_jpeg(path, cache_dir=cache_dir)
        if heic_jpg:
            raw_bytes = heic_jpg
            mime = "image/jpeg"

    try:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im = ImageOps.exif_transpose(im)
            width, height = int(im.width), int(im.height)
            needs_convert = (
                mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}
                or ext in {".svg", ".heic", ".heif"}
            )
            needs_resize = max(width, height) > eff_dim or len(raw_bytes) > max_bytes
            if needs_convert or needs_resize:
                prep = _save_pil_to_prepared(
                    im,
                    filename=fname,
                    mime=mime,
                    max_dim=eff_dim,
                    max_bytes=max_bytes,
                    label=label,
                    source_kind=source_kind,
                    detail=clean_detail,
                    cache_dir=cache_dir,
                )
                if cache_dir is None:
                    prep.path = path
                return prep
            encoded_bytes = raw_bytes
    except Exception:
        encoded_bytes = raw_bytes

    b64 = base64.b64encode(encoded_bytes).decode("ascii")
    return PreparedImage(
        path=out_path,
        filename=fname,
        mime_type=mime,
        width=width,
        height=height,
        size_bytes=len(encoded_bytes),
        b64=b64,
        label=label,
        source_kind=source_kind,
        detail=clean_detail,
    )


def prepare_image_entries(
    path: Path,
    *,
    filename: str = "",
    detail: str = "auto",
    cache_dir: Path | None = None,
    max_tiles: int = 4,
) -> list[PreparedImage]:
    """Prepare an image into 1 or more visual inputs: handles animated GIF/WebP keyframes & long-screenshot slicing."""
    fname = filename or path.name
    clean_detail = detail if detail in {"low", "auto", "high"} else "auto"
    ext = path.suffix.lower()
    if ext in {".svg", ".heic", ".heif"}:
        return [prepare_image(path, filename=fname, detail=clean_detail, cache_dir=cache_dir)]

    try:
        from PIL import Image, ImageOps
        raw_bytes = path.read_bytes()
        with Image.open(io.BytesIO(raw_bytes)) as im:
            # 1. Animated GIF / Animated WebP -> extract start/middle/end frames
            n_frames = int(getattr(im, "n_frames", 1) or 1)
            if getattr(im, "is_animated", False) and n_frames > 1:
                pick = sorted({0, n_frames // 3, (2 * n_frames) // 3, n_frames - 1})[:4]
                frames: list[PreparedImage] = []
                for idx in pick:
                    im.seek(idx)
                    frame_rgb = im.convert("RGB")
                    frames.append(_save_pil_to_prepared(
                        frame_rgb,
                        filename=fname,
                        mime="image/jpeg",
                        max_dim=1024 if clean_detail != "high" else 1440,
                        max_bytes=2_500_000,
                        label=f"动图第 {idx + 1}/{n_frames} 帧",
                        source_kind="gif_frame",
                        detail=clean_detail,
                        cache_dir=cache_dir,
                    ))
                if frames:
                    return frames

            im = ImageOps.exif_transpose(im)
            w, h = int(im.width), int(im.height)
            # 2. Long vertical screenshot auto-slicing (e.g. full-page web capture / long logs)
            if clean_detail != "low" and w > 0 and h >= 2200 and (h / w) >= 2.5:
                slice_count = min(max_tiles, max(2, math.ceil(h / max(w * 1.4, 1200))))
                overlap = int((h / slice_count) * 0.1)
                step = h / slice_count
                tiles: list[PreparedImage] = []
                for i in range(slice_count):
                    top = max(0, int(round(i * step - (overlap if i > 0 else 0))))
                    bottom = min(h, int(round((i + 1) * step + (overlap if i + 1 < slice_count else 0))))
                    crop = im.crop((0, top, w, bottom))
                    tiles.append(_save_pil_to_prepared(
                        crop,
                        filename=fname,
                        mime=mime_for_path(path, "image/png"),
                        max_dim=1600 if clean_detail == "auto" else 2048,
                        max_bytes=3_000_000,
                        label=f"长图切片 {i + 1}/{slice_count}",
                        source_kind="image_tile",
                        detail=clean_detail,
                        cache_dir=cache_dir,
                    ))
                if tiles:
                    return tiles
    except Exception:
        pass
    return [prepare_image(path, filename=fname, detail=clean_detail, cache_dir=cache_dir)]


def render_pdf_visual_pages(
    path: Path,
    cache_dir: Path,
    *,
    max_pages: int = 4,
    start_page: int = 0,
    dpi: int = 160,
) -> list[tuple[Path, str]]:
    """Render PDF pages to PNG via PyMuPDF (fitz) so visual/scanned PDFs can be sent to any vision model."""
    if not path.is_file():
        return []
    import fitz
    cache_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[tuple[Path, str]] = []
    doc = fitz.open(str(path))
    try:
        total = len(doc)
        first = max(0, min(start_page, max(0, total - 1)))
        last = min(total, first + max(1, min(max_pages, 8)))
        scale = dpi / 72.0
        mat = fitz.Matrix(scale, scale)
        stem = path.stem[:80]
        for idx in range(first, last):
            pix = doc[idx].get_pixmap(matrix=mat, alpha=False)
            out_png = cache_dir / f"pdf_{hashlib.sha256(f'{path}:{idx}:{dpi}'.encode()).hexdigest()[:12]}_p{idx + 1}.png"
            out_png.write_bytes(pix.tobytes("png"))
            rendered.append((out_png, f"{stem}-第{idx + 1}页.png"))
    finally:
        doc.close()
    return rendered


def _detect_video_scene_timestamps(ff: str, path: Path, dur: float, max_frames: int) -> list[float]:
    """Use ffmpeg scene-change detection to pick timestamps where visual content actually transitions."""
    if dur <= 1.2:
        return []
    try:
        proc = subprocess.run(
            [
                ff, "-hide_banner", "-i", str(path),
                "-vf", "select='gt(scene,0.25)',showinfo",
                "-vsync", "vfr", "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=18, check=False,
        )
        found: list[float] = []
        for match in re.finditer(r"pts_time:([0-9]+(?:\.[0-9]+)?)", proc.stderr or ""):
            ts = float(match.group(1))
            if 0.15 <= ts <= max(0.2, dur - 0.15):
                if not found or (ts - found[-1]) >= max(1.0, dur / (max_frames * 2.0)):
                    found.append(round(ts, 2))
            if len(found) >= max_frames:
                break
        return found
    except Exception:
        return []


def extract_video_frames(
    path: Path,
    cache_dir: Path,
    *,
    filename: str = "",
    sha256: str = "",
    max_frames: int = 8,
    max_dim: int = 1024,
    detail: str = "auto",
) -> PreparedVideo:
    """Probe video metadata and extract scene-aware + evenly-spaced timestamped keyframes via ffmpeg."""
    fname = filename or path.name
    meta = probe_video_meta(path)
    dur = float(meta.get("duration_s") or 0.0)
    ff = ffmpeg_path()
    size_bytes = path.stat().st_size if path.is_file() else 0
    file_sig = (sha256 or hashlib.sha256(f"{path}:{size_bytes}".encode()).hexdigest())[:14]
    frame_dir = cache_dir / f"vframes_{file_sig}_{max_frames}"
    poster = generate_video_poster(path, cache_dir, file_sig)

    frames: list[PreparedImage] = []
    scene_detected = False
    if ff and path.is_file():
        frame_dir.mkdir(parents=True, exist_ok=True)
        count = max(1, min(max_frames, int(dur) + 1 if dur > 0 else max_frames))
        if dur > 0:
            scene_ts = _detect_video_scene_timestamps(ff, path, dur, max_frames=max(2, count - 2)) if dur >= 3.0 else []
            if scene_ts:
                scene_detected = True
                # Always anchor start & end, then blend in scene transitions and uniform fill
                candidates = [round(min(0.25, dur * 0.05), 2), *scene_ts, round(max(0.0, dur - 0.25), 2)]
                min_gap = max(0.8, dur / (count * 1.6))
                merged: list[float] = []
                for ts in sorted(candidates):
                    if not merged or (ts - merged[-1]) >= min_gap:
                        merged.append(ts)
                # Fill remaining slots uniformly if scene changes were sparse
                if len(merged) < count:
                    step = dur / count
                    for i in range(count):
                        cand = round(min(max(0.0, i * step + step * 0.2), max(0.0, dur - 0.05)), 2)
                        if all(abs(cand - m) >= min_gap * 0.6 for m in merged):
                            merged.append(cand)
                        if len(merged) >= count:
                            break
                timestamps = sorted(merged)[:count]
            elif count == 1:
                timestamps = [min(0.5, dur * 0.25)]
            else:
                step = dur / count
                timestamps = [round(min(max(0.0, i * step + step * 0.2), max(0.0, dur - 0.05)), 2) for i in range(count)]
        else:
            timestamps = [0.0]

        for idx, ts in enumerate(timestamps, 1):
            out_jpg = frame_dir / f"frame_{idx:02d}_{int(ts * 100):06d}.jpg"
            if not out_jpg.is_file() or out_jpg.stat().st_size < 100:
                try:
                    subprocess.run(
                        [
                            ff, "-y", "-ss", f"{ts:.2f}", "-i", str(path),
                            "-frames:v", "1", "-vf", f"scale='min({max_dim},iw)':-2",
                            "-q:v", "3", str(out_jpg),
                        ],
                        capture_output=True, timeout=15, check=False,
                    )
                except Exception:
                    continue
            if out_jpg.is_file() and out_jpg.stat().st_size >= 100:
                frames.append(
                    prepare_image(
                        out_jpg,
                        filename=f"{fname}@{format_duration(ts)}",
                        max_dim=max_dim,
                        label=format_duration(ts),
                        source_kind="video_frame",
                        detail=detail,
                    )
                )
    elif poster is not None and poster.is_file():
        # No ffmpeg available, but macOS QuickLook extracted a poster frame -> give vision model at least 1 frame!
        frames.append(
            prepare_image(
                poster,
                filename=f"{fname}@poster",
                max_dim=max_dim,
                label="封面帧",
                source_kind="video_frame",
                detail=detail,
            )
        )

    return PreparedVideo(
        path=path,
        filename=fname,
        mime_type=str(meta.get("mime_type") or mime_for_path(path, "video/mp4")),
        duration_s=dur,
        width=int(meta.get("width") or 0),
        height=int(meta.get("height") or 0),
        fps=float(meta.get("fps") or 0.0),
        size_bytes=size_bytes,
        sha256=sha256,
        frames=frames,
        poster_path=poster,
        ffmpeg_available=bool(ff),
        scene_detected=scene_detected,
    )


def supports_vision(provider: str, model: str = "", *, base_url: str = "") -> tuple[bool, str, bool]:
    """Return (available, reason, verified) for native multimodal image understanding."""
    prov = (provider or "ollama").strip().lower()
    mod = (model or "").strip()
    if prov == "gemini":
        return (True, "支持 Google Gemini 原生多模态图像理解（inline_data / Files API）", True)
    if prov == "openai":
        if not mod or OPENAI_VISION_RE.search(mod):
            return (True, f"支持 OpenAI 原生多模态图像理解（image_url · {mod or 'vision'}）", True)
        return (False, f"模型 {mod} 不在已知 OpenAI 视觉模型列表中（建议使用 gpt-4o / gpt-4.1 / gpt-5 / o3）", False)
    if prov == "codex":
        return (True, "支持 Codex 原生 localImage 多模态图像输入", True)
    if prov == "claude":
        return (True, "支持 Claude 原生 Messages API 图像块与 PDF 文档块输入", True)
    if prov == "ollama":
        probed = get_ollama_vision_capability(mod)
        if probed is True:
            return (True, f"Ollama /api/show 已证实 {mod} 支持视觉输入（/api/chat images）", True)
        if probed is False:
            return (False, f"Ollama /api/show 检测到 {mod} 为纯文本模型，切换 qwen2.5-vl / llama3.2-vision / gemma3 / llava 即可原生识图", True)
        if OLLAMA_VISION_RE.search(mod):
            return (True, f"支持本机 Ollama 视觉模型多模态输入（{mod} · /api/chat images）", True)
        return (False, f"当前 Ollama 模型 {mod or '未选择'} 为纯文本模型，切换 qwen2.5-vl / llama3.2-vision / gemma3 / llava 即可原生识图", True)
    if prov == "deepseek":
        return (False, "DeepSeek 官方文本对话接口暂不支持多模态图片输入（自动回退本地 OCR + 元数据提取）", True)
    if prov == "custom":
        pref = get_custom_vision_pref(base_url, mod)
        if not pref["effective"]:
            reason = (
                f"已关闭 {mod or '当前模型'} 的视觉直传（自动使用本机 OCR）"
                if pref["mode"] == "force_off"
                else f"已记住 {mod or '当前模型'} 不支持 image_url（自动使用本机 OCR；可在设置中强制开启）"
            )
            return (False, reason, True)
        if pref["learned"] is True or pref["mode"] == "force_on":
            return (True, f"已确认自定义模型 {mod or 'custom'} 支持视觉直传 (image_url)", True)
        return (True, "已启用 OpenAI 兼容多模态 image_url 传输（不支持时自动记住并回退 OCR）", False)
    if prov == "antigravity":
        return (False, "当前 Antigravity CLI 桥接暂未开放图片载荷（将自动回退本地 OCR；或一键切换 Gemini API / Codex / Claude）", True)
    return (False, "当前模型提供商暂未启用多模态图像输入", True)


def supports_video(provider: str, model: str = "", *, base_url: str = "") -> tuple[bool, str, bool]:
    """Return (available, reason, verified) for video understanding (native or keyframe-based)."""
    prov = (provider or "ollama").strip().lower()
    mod = (model or "").strip()
    if prov == "gemini":
        return (True, "支持 Google Gemini 原生端到端视频 + 音频理解（Files API 最高支持 2GB / 48h 复用）", True)
    img_ok, img_reason, img_ver = supports_vision(prov, mod, base_url=base_url)
    if not img_ok:
        return (False, f"当前模型不支持视觉输入，无法理解视频（{img_reason}）", True)
    if ffmpeg_path():
        return (True, "支持视频关键帧智能抽取（ffmpeg 场景变化检测 + 时间轴抽帧）", img_ver)
    if sys.platform == "darwin" and shutil.which("qlmanage"):
        return (True, "未安装 ffmpeg（已启用 macOS 封面帧降级；安装 ffmpeg 或切 Gemini 可完整理解视频）", False)
    return (False, "未检测到 ffmpeg，无法为非原生视频模型抽帧（安装 ffmpeg 或切换 Google Gemini API 即可支持视频）", True)


async def gemini_prepare_media_part(
    path: Path,
    *,
    mime_type: str,
    api_key: str,
    base_url: str = "https://generativelanguage.googleapis.com",
    sha256: str = "",
    on_progress: Callable[[str, int], None] | None = None,
) -> dict[str, Any]:
    """Build a Gemini API content part: inline_data for <=16 MiB, or chunked Files API resumable upload with progress."""
    import httpx
    from ccode.llm import client_session

    def _emit(stage: str, pct: int) -> None:
        if on_progress:
            try:
                on_progress(stage, pct)
            except Exception:
                pass

    size = path.stat().st_size
    if size <= _GEMINI_INLINE_MAX_BYTES:
        _emit("inline", 100)
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        return {"inline_data": {"mime_type": mime_type, "data": b64}}

    clean_base = base_url.rstrip("/")
    if clean_base.endswith("/v1beta"):
        clean_base = clean_base[:-7]
    digest = sha256 or hashlib.sha256(path.read_bytes()).hexdigest()
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12]
    cache_key = (digest, key_hash)
    cached = _GEMINI_FILE_CACHE.get(cache_key)
    if cached and cached[2] > time.time():
        _emit("cached", 100)
        return {"file_data": {"mime_type": cached[1], "file_uri": cached[0]}}

    _emit("uploading", 0)
    start_url = f"{clean_base}/upload/v1beta/files?key={api_key}"
    chunk_size = 4 * 1024 * 1024  # 4 MiB chunks (multiple of 256 KiB per Google resumable upload spec)
    async with client_session(start_url, timeout=httpx.Timeout(180.0, connect=15.0)) as client:
        init_headers = {
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(size),
            "X-Goog-Upload-Header-Content-Type": mime_type,
            "Content-Type": "application/json",
        }
        init_resp = await client.post(
            start_url,
            headers=init_headers,
            json={"file": {"display_name": path.name}},
        )
        init_resp.raise_for_status()
        upload_url = init_resp.headers.get("x-goog-upload-url") or init_resp.headers.get("X-Goog-Upload-URL")
        if not upload_url:
            raise RuntimeError("Gemini Files API did not return an upload URL")

        up_resp = None
        offset = 0
        with open(path, "rb") as fh:
            while offset < size:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                is_last = (offset + len(chunk)) >= size
                cmd = "upload, finalize" if is_last else "upload"
                up_resp = await client.post(
                    upload_url,
                    headers={
                        "Content-Length": str(len(chunk)),
                        "X-Goog-Upload-Offset": str(offset),
                        "X-Goog-Upload-Command": cmd,
                        "Content-Type": mime_type,
                    },
                    content=chunk,
                )
                up_resp.raise_for_status()
                offset += len(chunk)
                _emit("uploading", min(95, int((offset / max(1, size)) * 95)))

        assert up_resp is not None
        file_obj = (up_resp.json() or {}).get("file") or {}
        file_name = str(file_obj.get("name") or "")
        file_uri = str(file_obj.get("uri") or "")
        state = str(file_obj.get("state") or "ACTIVE").upper()

        deadline = time.monotonic() + 90.0
        while state == "PROCESSING" and file_name and time.monotonic() < deadline:
            _emit("processing", 96)
            await asyncio.sleep(1.5)
            poll = await client.get(f"{clean_base}/v1beta/{file_name}?key={api_key}")
            poll.raise_for_status()
            polled = poll.json() or {}
            state = str(polled.get("state") or "").upper()
            file_uri = str(polled.get("uri") or file_uri)
            if state == "FAILED":
                err_msg = (polled.get("error") or {}).get("message") or "Gemini 文件处理失败"
                raise RuntimeError(f"Gemini Files API processing failed: {err_msg}")

        if not file_uri:
            raise RuntimeError("Gemini Files API returned empty file_uri")
        _emit("active", 100)
        # Gemini stores Files API uploads for 48 hours; cache conservatively for 40 hours.
        _GEMINI_FILE_CACHE[cache_key] = (file_uri, mime_type, time.time() + 40 * 3600)
        return {"file_data": {"mime_type": mime_type, "file_uri": file_uri}}


def get_media_cache_stats(cache_dir: Path) -> dict[str, int]:
    """Return file count and total bytes stored under _media_cache."""
    files_count = 0
    total_bytes = 0
    if cache_dir.is_dir():
        for p in cache_dir.rglob("*"):
            if p.is_file():
                try:
                    total_bytes += p.stat().st_size
                    files_count += 1
                except OSError:
                    pass
    return {"files": files_count, "bytes": total_bytes}


def cleanup_media_cache(
    cache_dir: Path,
    *,
    max_age_hours: float = 72.0,
    max_bytes: int = 256 * 1024 * 1024,
    clear_all: bool = False,
) -> dict[str, int]:
    """Prune stale cached thumbnails/frames/normalized images by TTL or total size cap."""
    removed_files = 0
    freed_bytes = 0
    if not cache_dir.is_dir():
        return {"removed_files": 0, "freed_bytes": 0, "remaining_files": 0, "remaining_bytes": 0}

    now = time.time()
    cutoff = now - max(0.0, float(max_age_hours)) * 3600.0
    entries: list[tuple[float, int, Path]] = []
    for p in cache_dir.rglob("*"):
        if not p.is_file():
            continue
        try:
            st = p.stat()
            entries.append((st.st_mtime, st.st_size, p))
        except OSError:
            continue

    kept: list[tuple[float, int, Path]] = []
    for mtime, sz, p in entries:
        if clear_all or mtime < cutoff:
            try:
                p.unlink(missing_ok=True)
                removed_files += 1
                freed_bytes += sz
            except OSError:
                kept.append((mtime, sz, p))
        else:
            kept.append((mtime, sz, p))

    # Enforce total byte cap by evicting oldest files first
    total = sum(sz for _, sz, _ in kept)
    if not clear_all and total > max_bytes:
        kept.sort(key=lambda item: item[0])
        new_kept: list[tuple[float, int, Path]] = []
        for mtime, sz, p in kept:
            if total > max_bytes:
                try:
                    p.unlink(missing_ok=True)
                    removed_files += 1
                    freed_bytes += sz
                    total -= sz
                    continue
                except OSError:
                    pass
            new_kept.append((mtime, sz, p))
        kept = new_kept

    # Clean up empty subdirectories
    for d in sorted((x for x in cache_dir.rglob("*") if x.is_dir()), reverse=True):
        try:
            if not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass

    return {
        "removed_files": removed_files,
        "freed_bytes": freed_bytes,
        "remaining_files": len(kept),
        "remaining_bytes": sum(sz for _, sz, _ in kept),
    }


def build_fallback_media_context(bundle: MediaBundle) -> str:
    """When the active model cannot accept raw pixels, extract local OCR + media metadata honestly."""
    lines: list[str] = [
        "[多模态说明：当前模型接口不支持直接读取图片/视频/音频像素，以下为 ccode 在本机提取的辅助信息；"
        "如需原生图像/视频/音频理解，请切换至 OpenAI (API Key)、Google Gemini (API Key)、Codex、Claude 或 Ollama 视觉模型。]"
    ]
    for im in bundle.images:
        ocr_text = ""
        try:
            from ccode import office
            res = office.ocr_image_path(im.path) if hasattr(office, "ocr_image_path") else None
            if isinstance(res, str):
                ocr_text = res.strip()
        except Exception:
            pass
        if not ocr_text:
            try:
                from ccode.computer_use.adapter import ocr_image as _cu_ocr
                blocks = _cu_ocr(im.path)
                ocr_text = "\n".join(str(getattr(b, "text", "") or "").strip() for b in (blocks or []) if getattr(b, "text", ""))
            except Exception:
                pass
        lines.append(f"- 图片 `{im.filename}`（{im.width}x{im.height} · {im.mime_type}）")
        if ocr_text:
            lines.append("  本机 OCR 识别文字：\n" + ocr_text[:3000])
        else:
            lines.append("  （本机 OCR 未检测到清晰文本，仅视觉模型可直接理解画面内容）")
    for vid in bundle.videos:
        lines.append(
            f"- 视频 `{vid.filename}`（时长 {format_duration(vid.duration_s)} · {vid.width}x{vid.height} · "
            f"{vid.fps or '?'} fps · {vid.size_bytes:,} bytes）"
        )
    for aud in bundle.audios:
        lines.append(
            f"- 音频 `{aud.filename}`（时长 {format_duration(aud.duration_s)} · {aud.mime_type} · {aud.size_bytes:,} bytes）"
        )
    return "\n".join(lines)

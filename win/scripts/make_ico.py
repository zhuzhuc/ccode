#!/usr/bin/env python3
"""Generate a multi-resolution Windows .ico file from a square PNG source.

Usage: python make_ico.py <input.png> <output.ico>

Uses Pillow when installed, or Windows PowerShell System.Drawing on Windows,
and falls back to embedding the PNG frame directly (supported on Windows Vista+).
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

SIZES = (16, 24, 32, 48, 64, 128, 256)


def _render_png_frames_pillow(src: Path) -> list[tuple[int, bytes]] | None:
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return None
    import io

    frames: list[tuple[int, bytes]] = []
    with Image.open(src) as img:
        rgba = img.convert("RGBA")
        for size in SIZES:
            resized = rgba.resize((size, size), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            resized.save(buf, format="PNG")
            frames.append((size, buf.getvalue()))
    return frames


def _render_png_frames_windows(src: Path) -> list[tuple[int, bytes]] | None:
    if os.name != "nt":
        return None
    with tempfile.TemporaryDirectory(prefix="ccode-ico-") as tmpdir:
        out_dir = Path(tmpdir)
        ps_script = f"""
Add-Type -AssemblyName System.Drawing
$src = [System.Drawing.Image]::FromFile('{str(src).replace("'", "''")}')
try {{
    foreach ($sz in @({",".join(str(s) for s in SIZES)})) {{
        $bmp = New-Object System.Drawing.Bitmap($sz, $sz, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
        $g = [System.Drawing.Graphics]::FromImage($bmp)
        $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
        $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
        $g.CompositingQuality = [System.Drawing.Drawing2D.CompositingQuality]::HighQuality
        $g.DrawImage($src, 0, 0, $sz, $sz)
        $g.Dispose()
        $outPath = Join-Path '{str(out_dir).replace("'", "''")}' ("icon_" + $sz + ".png")
        $bmp.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)
        $bmp.Dispose()
    }}
}} finally {{
    $src.Dispose()
}}
"""
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            return None
        frames: list[tuple[int, bytes]] = []
        for size in SIZES:
            frame_path = out_dir / f"icon_{size}.png"
            if not frame_path.is_file():
                return None
            frames.append((size, frame_path.read_bytes()))
        return frames


def pack_ico(frames: list[tuple[int, bytes]]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(frames))
    directory = bytearray()
    payload = bytearray()
    offset = 6 + 16 * len(frames)
    for size, png in frames:
        dim = 0 if size >= 256 else size
        directory.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset))
        payload.extend(png)
        offset += len(png)
    return header + bytes(directory) + bytes(payload)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    src = Path(sys.argv[1]).resolve()
    dst = Path(sys.argv[2]).resolve()
    if not src.is_file():
        print(f"error: input file not found: {src}", file=sys.stderr)
        return 1
    raw = src.read_bytes()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        print("error: input is not a valid PNG", file=sys.stderr)
        return 1

    frames = _render_png_frames_pillow(src) or _render_png_frames_windows(src)
    if not frames:
        frames = [(256, raw)]

    dst.parent.mkdir(parents=True, exist_ok=True)
    ico = pack_ico(frames)
    dst.write_bytes(ico)
    print(f"wrote {dst} ({len(ico)} bytes, {len(frames)} frames)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

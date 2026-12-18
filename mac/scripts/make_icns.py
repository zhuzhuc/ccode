#!/usr/bin/env python3
"""Pack a 1024x1024 PNG into an .icns app icon.

Usage: python3 make_icns.py <input.png> <output.icns>

The icns container holds PNG-compressed elements; ic10 is the 1024x1024 slot
modern macOS uses (it scales down for smaller sizes itself).
"""
import struct
import sys


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    with open(sys.argv[1], "rb") as handle:
        png = handle.read()
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        print("error: input is not a PNG")
        return 1
    element = b"ic10" + struct.pack(">I", 8 + len(png)) + png
    icns = b"icns" + struct.pack(">I", 8 + len(element)) + element
    with open(sys.argv[2], "wb") as handle:
        handle.write(icns)
    print(f"wrote {sys.argv[2]} ({len(icns)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

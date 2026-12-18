"""Shared binary file type detection, header inspection, and C-speed string extraction."""
from __future__ import annotations

import itertools
import re
import struct
from typing import Any

_ASCII_STRINGS_4 = re.compile(rb"[\x20-\x7e]{4,}")
_PRINTABLE_CACHE: dict[int, re.Pattern[bytes]] = {4: _ASCII_STRINGS_4}

_ISOBMFF_BRANDS: dict[bytes, str] = {
    b"heic": "HEIC image",
    b"heix": "HEIC image",
    b"hevc": "HEIC image",
    b"hevm": "HEIC image",
    b"avci": "AVIF image",
    b"avif": "AVIF image",
    b"mif1": "HEIF image",
    b"mp41": "MP4 video",
    b"mp42": "MP4 video",
    b"isom": "MP4 video",
}


def determine_file_type(content: bytes) -> str:
    """Determine file type from magic bytes."""
    if not content:
        return "empty"
    if content.startswith(b"\x7fELF"):
        return "ELF executable"
    if content.startswith(b"MZ"):
        return "PE executable (Windows)"
    if content.startswith(b"PK\x03\x04"):
        return "ZIP archive"
    if content.startswith(b"\x1f\x8b"):
        return "GZIP compressed"
    if content.startswith(b"BZh"):
        return "BZIP2 compressed"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG image"
    if content.startswith(b"\xff\xd8\xff"):
        return "JPEG image"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "GIF image"
    if content.startswith(b"%PDF"):
        return "PDF document"
    if content.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "Microsoft Office document (OLE2)"
    if len(content) > 12 and content[4:8] == b"ftyp":
        brand = content[8:12]
        return _ISOBMFF_BRANDS.get(brand, f"ISOBMFF ({brand.decode('ascii', 'replace')})")
    if content.startswith((b"#!/bin/bash", b"#!/bin/sh")):
        return "Shell script"
    if content.startswith((b"#!/usr/bin/python", b"#!/usr/bin/env python")):
        return "Python script"
    sample = content[:1024]
    if b"\x00" not in sample:
        try:
            sample.decode("utf-8")
            return "Text file"
        except UnicodeDecodeError:
            pass
    return "Binary file"


def extract_strings(content: bytes, min_length: int = 4, limit: int | None = None) -> list[str]:
    """Extract printable ASCII strings at C regex speed instead of byte-by-byte Python loops."""
    n = max(1, int(min_length))
    pattern = _PRINTABLE_CACHE.get(n)
    if pattern is None:
        pattern = re.compile(rb"[\x20-\x7e]{" + str(n).encode("ascii") + rb",}")
        _PRINTABLE_CACHE[n] = pattern
    matches = (m.group(0).decode("ascii") for m in pattern.finditer(content))
    if limit is not None:
        return list(itertools.islice(matches, limit))
    return list(matches)


def analyze_pe_summary(content: bytes) -> str:
    """Compact PE header string summary used by ToolRegistry._analyze_file."""
    if len(content) < 64:
        return "Invalid PE file"
    pe_offset = int.from_bytes(content[60:64], "little")
    if pe_offset + 6 > len(content) or content[pe_offset:pe_offset + 4] != b"PE\x00\x00":
        return "Invalid PE signature"
    machine = int.from_bytes(content[pe_offset + 4:pe_offset + 6], "little")
    arch = {0x014C: "x86", 0x8664: "x64", 0x01C0: "ARM", 0xAA64: "ARM64"}.get(
        machine, f"Unknown (0x{machine:04x})"
    )
    return f"Architecture: {arch}"


def analyze_file_header(content: bytes) -> dict[str, Any]:
    """Analyze binary file headers for ELF, PE, PNG, and JPEG formats."""
    info: dict[str, Any] = {}
    if content.startswith(b"MZ") and len(content) >= 64:
        try:
            pe_offset = struct.unpack("<I", content[60:64])[0]
            if pe_offset + 24 <= len(content) and content[pe_offset:pe_offset + 4] == b"PE\x00\x00":
                machine = struct.unpack("<H", content[pe_offset + 4:pe_offset + 6])[0]
                arch_map = {0x014C: "x86", 0x8664: "x64", 0x01C0: "ARM", 0xAA64: "ARM64"}
                info["pe_architecture"] = arch_map.get(machine, f"Unknown (0x{machine:04x})")
                info["pe_sections"] = struct.unpack("<H", content[pe_offset + 6:pe_offset + 8])[0]
                info["pe_timestamp"] = struct.unpack("<I", content[pe_offset + 8:pe_offset + 12])[0]
        except struct.error:
            pass
    elif content.startswith(b"\x7fELF") and len(content) >= 20:
        ei_class = content[4]
        ei_data = content[5]
        e_type = struct.unpack("<H" if ei_data == 1 else ">H", content[16:18])[0]
        e_machine = struct.unpack("<H" if ei_data == 1 else ">H", content[18:20])[0]
        info["elf_bits"] = "32-bit" if ei_class == 1 else "64-bit" if ei_class == 2 else "Unknown"
        info["elf_endian"] = "Little endian" if ei_data == 1 else "Big endian" if ei_data == 2 else "Unknown"
        type_map = {1: "Relocatable", 2: "Executable", 3: "Shared object", 4: "Core file"}
        info["elf_type"] = type_map.get(e_type, f"Unknown ({e_type})")
        arch_map = {0x03: "x86", 0x3E: "x86-64", 0x28: "ARM", 0xB7: "AArch64"}
        info["elf_architecture"] = arch_map.get(e_machine, f"Unknown (0x{e_machine:02x})")
    elif content.startswith(b"\x89PNG\r\n\x1a\n") and len(content) >= 24:
        if content[12:16] == b"IHDR":
            width, height = struct.unpack(">II", content[16:24])
            info["png_dimensions"] = f"{width}x{height}"
            info["png_bit_depth"] = content[24] if len(content) > 24 else None
            info["png_color_type"] = content[25] if len(content) > 25 else None
    elif content.startswith(b"\xff\xd8\xff"):
        info["jpeg_format"] = "JFIF" if b"JFIF" in content[:20] else "EXIF" if b"Exif" in content[:20] else "Standard"
    return info

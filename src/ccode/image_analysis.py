from __future__ import annotations

import struct
import re
import hashlib
from dataclasses import dataclass, field
from typing import Any
from pathlib import Path


# ---- EXIF Tag Constants ----
EXIF_IFD_TAGS: dict[int, str] = {
    0x0100: "ImageWidth", 0x0101: "ImageHeight", 0x0102: "BitsPerSample",
    0x0103: "Compression", 0x010F: "Make", 0x0110: "Model",
    0x0112: "Orientation", 0x011A: "XResolution", 0x011B: "YResolution",
    0x0128: "ResolutionUnit", 0x0131: "Software", 0x0132: "DateTime",
    0x013B: "Artist", 0x013E: "WhitePoint", 0x013F: "PrimaryChromaticities",
    0x0213: "YCbCrPositioning", 0x8298: "Copyright",
    0x8769: "ExifIFD", 0x8825: "GPSInfo",
}

GPS_TAGS: dict[int, str] = {
    0x0000: "GPSVersionID", 0x0001: "GPSLatitudeRef", 0x0002: "GPSLatitude",
    0x0003: "GPSLongitudeRef", 0x0004: "GPSLongitude", 0x0005: "GPSAltitudeRef",
    0x0006: "GPSAltitude", 0x0007: "GPSTimeStamp", 0x0012: "GPSMapDatum",
    0x001D: "GPSDateStamp",
}

ORIENTATION: dict[int, str] = {
    1: "Normal", 2: "Mirrored", 3: "Rotated 180",
    4: "Rotated 180 + Mirrored", 5: "Rotated 90 + Mirrored",
    6: "Rotated 90 CW", 7: "Rotated 270 + Mirrored", 8: "Rotated 270 CW",
}


@dataclass
class ImageAnalysis:
    """Complete image analysis result."""

    # Basic info
    format: str = "unknown"
    width: int = 0
    height: int = 0
    file_size: int = 0
    md5: str = ""
    sha256: str = ""

    # EXIF metadata
    camera_make: str = ""
    camera_model: str = ""
    software: str = ""
    datetime: str = ""
    orientation: str = ""
    copyright: str = ""
    comment: str = ""

    # GPS
    gps_lat: float | None = None
    gps_lat_ref: str = ""
    gps_lon: float | None = None
    gps_lon_ref: str = ""
    gps_alt: float | None = None

    # PNG chunks
    png_chunks: list[dict[str, Any]] = field(default_factory=list)

    # Steganography
    lsb_anomaly: bool = False
    lsb_detail: str = ""
    appended_data: bool = False
    appended_size: int = 0
    trailing_data_hex: str = ""

    # Extracted strings
    urls: list[str] = field(default_factory=list)
    suspicious_strings: list[str] = field(default_factory=list)
    embedded_files: list[str] = field(default_factory=list)

    # Color channels
    channel_stats: dict[str, Any] = field(default_factory=dict)


# ---- Main Entry Point ----

def analyze_image(
    file_path: str | Path,
    *,
    md5: str | None = None,
    sha256: str | None = None,
) -> ImageAnalysis:
    """Analyze an image file for metadata, GPS, steganography, and hidden info."""
    path = Path(file_path)
    content = path.read_bytes()
    result = ImageAnalysis(
        file_size=len(content),
        md5=md5 or hashlib.md5(content).hexdigest(),
        sha256=sha256 or hashlib.sha256(content).hexdigest(),
    )

    magic = content[:12]

    if magic[:2] == b"\xff\xd8":
        result.format = "JPEG"
        _parse_jpeg(content, result)
    elif magic[:8] == b"\x89PNG\r\n\x1a\n":
        result.format = "PNG"
        _parse_png(content, result)
    elif magic[:6] in (b"GIF87a", b"GIF89a"):
        result.format = "GIF"
        _parse_gif(content, result)
    elif magic[:4] in (b"II*\x00", b"MM\x00*"):
        result.format = "TIFF"
        _parse_tiff_exif(content, result)
    elif len(content) > 12 and content[4:8] == b"ftyp":
        # ISOBMFF-based formats: HEIC, HEIF, AVIF, etc.
        brand = content[8:12]
        brand_map = {b"heic":"HEIC", b"heix":"HEIC", b"hevc":"HEIC",
                     b"hevm":"HEIC", b"hevi":"HEIC", b"hevs":"HEIC",
                     b"avci":"AVIF", b"avif":"AVIF",
                     b"mif1":"HEIF", b"msf1":"HEIF",
                     b"crx":"CR3 (Canon RAW)",
                     b"jp2":"JPEG 2000"}
        result.format = brand_map.get(brand, "ISOBMFF (" + brand.decode('ascii','replace') + ")")
        _parse_isobmff(content, result)
    else:
        result.format = "binary"

    # Universal analysis
    _extract_urls(content, result)
    _detect_trailing_data(content, result)
    _analyze_lsb(content, result)
    _extract_strings(content, result)

    return result


# ---- JPEG Parsing ----

def _parse_jpeg(data: bytes, result: ImageAnalysis) -> None:
    """Parse JPEG markers and EXIF data."""
    pos = 2
    while pos < len(data) - 2:
        if data[pos] != 0xFF:
            break
        marker = data[pos + 1]
        pos += 2

        if marker in (0xD8, 0xD9):
            continue  # SOI / EOI
        if marker in (0xD0, 0xD1, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7):
            continue  # RST markers

        if pos + 2 > len(data):
            break
        length = struct.unpack(">H", data[pos:pos + 2])[0]
        if length < 2:
            break

        segment = data[pos + 2:pos + length]
        pos += length

        # APP1 = EXIF
        if marker == 0xE1 and segment[:6] == b"Exif\x00\x00":
            _parse_tiff_exif(segment[6:], result)
        # APP0 = JFIF
        elif marker == 0xE0 and segment[:5] == b"JFIF\x00":
            if len(segment) >= 13:
                result.width = struct.unpack(">H", segment[6:8])[0]
                result.height = struct.unpack(">H", segment[8:10])[0]
        # COM = Comment
        elif marker == 0xFE:
            try:
                result.comment = segment.decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
        # SOF markers for dimensions
        elif marker in (0xC0, 0xC1, 0xC2):
            if len(segment) >= 5:
                result.height = struct.unpack(">H", segment[1:3])[0]
                result.width = struct.unpack(">H", segment[3:5])[0]


# ---- TIFF/EXIF Parsing ----

def _parse_tiff_exif(data: bytes, result: ImageAnalysis) -> None:
    """Parse TIFF IFD for EXIF tags."""
    if len(data) < 8:
        return

    byte_order = data[:2]
    if byte_order == b"II":
        endian = "<"  # Little-endian
    elif byte_order == b"MM":
        endian = ">"  # Big-endian
    else:
        return

    tiff_magic = struct.unpack(endian + "H", data[2:4])[0]
    if tiff_magic != 0x002A:
        return

    ifd_offset = struct.unpack(endian + "I", data[4:8])[0]
    if ifd_offset >= len(data):
        return

    exif_data: dict[str, Any] = {}
    gps_data: dict[str, Any] = {}

    _read_ifd(data, ifd_offset, endian, exif_data)

    # Extract known tags
    result.camera_make = exif_data.get("Make", "")
    result.camera_model = exif_data.get("Model", "")
    result.software = exif_data.get("Software", "")
    result.datetime = exif_data.get("DateTime", "")
    result.copyright = exif_data.get("Copyright", "")

    orient = exif_data.get("Orientation")
    if isinstance(orient, int):
        result.orientation = ORIENTATION.get(orient, str(orient))

    if not result.width:
        result.width = exif_data.get("ImageWidth", 0)
    if not result.height:
        result.height = exif_data.get("ImageHeight", 0)

    # Parse GPS IFD
    gps_offset = exif_data.get("GPSInfo")
    if isinstance(gps_offset, int) and gps_offset < len(data):
        _read_ifd(data, gps_offset, endian, gps_data)
        result.gps_lat = _gps_to_decimal(gps_data.get("GPSLatitude"), gps_data.get("GPSLatitudeRef"))
        result.gps_lon = _gps_to_decimal(gps_data.get("GPSLongitude"), gps_data.get("GPSLongitudeRef"))
        result.gps_lat_ref = gps_data.get("GPSLatitudeRef", "")
        result.gps_lon_ref = gps_data.get("GPSLongitudeRef", "")
        alt = gps_data.get("GPSAltitude")
        if isinstance(alt, (int, float)):
            result.gps_alt = float(alt)


def _read_ifd(data: bytes, offset: int, endian: str, result: dict[str, Any]) -> None:
    """Read IFD entries."""
    if offset + 2 > len(data):
        return
    num_entries = struct.unpack(endian + "H", data[offset:offset + 2])[0]
    pos = offset + 2

    for _ in range(min(num_entries, 200)):
        if pos + 12 > len(data):
            break
        tag, dtype, count, value_or_offset = struct.unpack(
            endian + "HHII", data[pos:pos + 12]
        )
        pos += 12

        tag_name = EXIF_IFD_TAGS.get(tag, f"0x{tag:04X}")
        value = _read_ifd_value(data, endian, dtype, count, value_or_offset)

        # Also read GPS tags
        if tag_name.startswith("0x"):
            gps_name = GPS_TAGS.get(tag, "")
            if gps_name:
                tag_name = gps_name

        if value is not None:
            result[tag_name] = value


def _read_ifd_value(data: bytes, endian: str, dtype: int, count: int,
                    value_or_offset: int) -> Any:
    """Read a single IFD value."""
    type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2,
                  9: 4, 10: 8, 11: 4, 12: 8}
    size = type_sizes.get(dtype, 1) * count

    if size <= 4 and dtype != 5:
        raw = struct.pack(endian + "I", value_or_offset)[:size]
    else:
        if value_or_offset + size > len(data):
            return None
        raw = data[value_or_offset:value_or_offset + size]

    if dtype == 1:     # BYTE
        vals = list(raw)
        return vals[0] if len(vals) == 1 else vals
    elif dtype == 2:   # ASCII
        return raw.rstrip(b"\x00").decode("utf-8", errors="replace")
    elif dtype == 3:   # SHORT
        vals = [struct.unpack(endian + "H", raw[i:i+2])[0] for i in range(0, len(raw), 2)]
        return vals[0] if len(vals) == 1 else vals
    elif dtype == 4:   # LONG
        vals = [struct.unpack(endian + "I", raw[i:i+4])[0] for i in range(0, len(raw), 4)]
        return vals[0] if len(vals) == 1 else vals
    elif dtype == 5:   # RATIONAL
        vals = []
        for i in range(0, len(raw), 8):
            num = struct.unpack(endian + "I", raw[i:i+4])[0]
            den = struct.unpack(endian + "I", raw[i+4:i+8])[0]
            vals.append(float(num) / den if den else 0)
        return vals[0] if len(vals) == 1 else vals
    elif dtype == 10:  # SRATIONAL
        vals = []
        for i in range(0, len(raw), 8):
            num = struct.unpack(endian + "i", raw[i:i+4])[0]
            den = struct.unpack(endian + "i", raw[i+4:i+8])[0]
            vals.append(float(num) / den if den else 0)
        return vals[0] if len(vals) == 1 else vals
    return raw


def _gps_to_decimal(values: Any, ref: str) -> float | None:
    """Convert GPS rational triple to decimal degrees."""
    if not isinstance(values, list) or len(values) < 3:
        return None
    try:
        degrees = float(values[0])
        minutes = float(values[1])
        seconds = float(values[2])
    except (ValueError, TypeError):
        return None
    decimal = degrees + minutes / 60.0 + seconds / 3600.0
    if ref in ("S", "W"):
        decimal = -decimal
    return round(decimal, 6)


# ---- PNG Parsing ----

def _parse_png(data: bytes, result: ImageAnalysis) -> None:
    """Parse PNG chunks for dimensions and hidden data."""
    # Skip 8-byte signature
    pos = 8
    text_chunks = []

    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        chunk_type = data[pos + 4:pos + 8].decode("ascii", errors="replace")
        chunk_data = data[pos + 8:pos + 8 + length]
        pos += 12 + length

        if chunk_type == "IHDR" and length >= 13:
            result.width = struct.unpack(">I", chunk_data[0:4])[0]
            result.height = struct.unpack(">I", chunk_data[4:8])[0]
        elif chunk_type in ("tEXt", "iTXt", "zTXt", "text"):
            try:
                text_chunks.append({
                    "type": chunk_type,
                    "data": chunk_data.decode("utf-8", errors="replace")[:200],
                })
            except Exception:
                pass
        elif chunk_type == "IEND":
            break

    result.png_chunks = text_chunks

    # Check for appended data after IEND
    iend_pos = data.rfind(b"IEND")
    if iend_pos > 0:
        trailer = data[iend_pos + 8:]
        if len(trailer) > 4:
            result.appended_data = True
            result.appended_size = len(trailer)
            result.trailing_data_hex = trailer[:64].hex()


# ---- GIF Parsing ----

def _parse_gif(data: bytes, result: ImageAnalysis) -> None:
    """Parse GIF header for dimensions."""
    if len(data) >= 10:
        result.width = struct.unpack("<H", data[6:8])[0]
        result.height = struct.unpack("<H", data[8:10])[0]
    # Check for appended data after trailer (0x3B)
    trailer_pos = data.rfind(b"\x3B")
    if trailer_pos > 0 and trailer_pos < len(data) - 1:
        trailer = data[trailer_pos + 1:]
        if len(trailer) > 4:
            result.appended_data = True
            result.appended_size = len(trailer)
            result.trailing_data_hex = trailer[:64].hex()


# ---- URL Extraction ----

def _parse_isobmff(data: bytes, result: ImageAnalysis) -> None:
    """Parse ISOBMFF (HEIC/HEIF/AVIF) container for dimensions and metadata."""
    pos = 0
    while pos + 8 <= len(data):
        size = struct.unpack(">I", data[pos:pos+4])[0]
        if size < 8 or pos + size > len(data): break
        box_type = data[pos+4:pos+8]
        if box_type == b"meta" and pos + 12 <= len(data):
            # meta box: skip version/flags, look for child boxes
            _parse_isobmff_meta(data, pos + 12, pos + size, result)
        if size == 0: break  # extends to EOF
        pos += size

def _parse_isobmff_meta(data: bytes, start: int, end: int, result: ImageAnalysis) -> None:
    """Parse ISOBMFF meta box for iinf/iloc items and dimensions from iprp."""
    pos = start
    while pos + 8 <= end:
        size = struct.unpack(">I", data[pos:pos+4])[0]
        if size < 8 or pos + size > end: break
        box_type = data[pos+4:pos+8]
        # Look for primary item ID in pitm box
        if box_type == b"pitm" and pos + 14 <= end:
            pass  # item_ID is at offset 2 inside the box (after version+flags)
        # iprp -> ipco -> ispe has dimensions
        if box_type == b"iprp" and pos + 8 < end:
            _parse_isobmff_iprp(data, pos + 8, pos + size, result)
        # iinf box has item info
        if box_type == b"iinf" and pos + 8 < end:
            pass
        pos += size

def _parse_isobmff_iprp(data: bytes, start: int, end: int, result: ImageAnalysis) -> None:
    """Parse iprp container for ispe (image spatial extents)."""
    pos = start
    while pos + 8 <= end:
        size = struct.unpack(">I", data[pos:pos+4])[0]
        if size < 8 or pos + size > end: break
        box_type = data[pos+4:pos+8]
        if box_type == b"ipco" and pos + 8 < end:
            # Search for ispe inside ipco
            ipos = pos + 8; iend = pos + size
            while ipos + 8 <= iend:
                isize = struct.unpack(">I", data[ipos:ipos+4])[0]
                if isize < 8 or ipos + isize > iend: break
                if data[ipos+4:ipos+8] == b"ispe" and ipos + 20 <= iend:
                    w = struct.unpack(">I", data[ipos+12:ipos+16])[0]
                    h = struct.unpack(">I", data[ipos+16:ipos+20])[0]
                    if w and h: result.width = w; result.height = h
                    return
                ipos += isize
        pos += size

URL_PATTERN = re.compile(
    rb'(?:https?://|ftp://|file://|data:)[\x20-\x7e]{4,200}?(?:[\x20-\x7e])'
)


def _extract_urls(data: bytes, result: ImageAnalysis) -> None:
    """Extract URLs embedded in image data."""
    seen: set[str] = set()
    for match in URL_PATTERN.finditer(data):
        url = match.group(0).decode("ascii", errors="replace").rstrip("\x00 ")
        if len(url) > 10 and url not in seen:
            seen.add(url)
            result.urls.append(url)


# ---- Trailing Data Detection ----

def _detect_trailing_data(data: bytes, result: ImageAnalysis) -> None:
    """Detect data appended after end-of-file markers."""
    if result.format == "JPEG":
        eoi = data.rfind(b"\xff\xd9")
        if 0 < eoi < len(data) - 4:
            trailer = data[eoi + 2:]
            result.appended_data = True
            result.appended_size = len(trailer)
            result.trailing_data_hex = trailer[:64].hex()
    elif result.format == "PNG":
        iend = data.rfind(b"IEND")
        if iend > 0 and iend + 12 < len(data):
            trailer = data[iend + 12:]
            if len(trailer) > 4:
                result.appended_data = True
                result.appended_size = len(trailer)
                result.trailing_data_hex = trailer[:64].hex()


# ---- LSB Steganography Detection ----

def _analyze_lsb(data: bytes, result: ImageAnalysis) -> None:
    """Basic LSB steganography analysis."""
    if len(data) < 1000:
        return

    # Sample the LSB distribution across a portion of the file
    sample = data[1000:min(len(data), 50000)]
    # Skip header areas, focus on data region
    if result.format == "PNG":
        idat_start = data.find(b"IDAT")
        if idat_start > 0:
            sample = data[idat_start + 8:idat_start + min(len(data) - idat_start, 30000)]

    lsb_zeros = sum(1 for b in sample if (b & 1) == 0)
    lsb_ones = len(sample) - lsb_zeros
    total = len(sample)
    ratio = lsb_zeros / total if total else 0

    # In natural images, LSB distribution should be roughly 50/50
    # Significant deviation may indicate LSB steganography
    if abs(ratio - 0.5) > 0.15:
        result.lsb_anomaly = True
        result.lsb_detail = (
            f"LSB distribution: {ratio*100:.1f}% zeros, "
            f"{(1-ratio)*100:.1f}% ones "
            f"(sample: {total} bytes). "
            f"Deviation from 50/50: {abs(ratio-0.5)*100:.1f}%"
        )

    # Also try extracting LSB as raw bits to check for patterns
    lsb_bits = [b & 1 for b in sample[:1024]]
    _analyze_lsb_patterns(lsb_bits, result)


def _analyze_lsb_patterns(bits: list[int], result: ImageAnalysis) -> None:
    """Look for patterns in extracted LSB bits."""
    # Check for repeated byte pattern (e.g., all 0x00 or 0xFF)
    bytes_list = []
    for i in range(0, len(bits) - 7, 8):
        byte_val = sum(bits[i + j] << (7 - j) for j in range(8))
        bytes_list.append(byte_val)

    # Check if first bytes look like text
    try:
        text = bytes(bytes_list[:200]).decode("ascii", errors="ignore")
        # Filter non-printable
        printable = "".join(c if 32 <= ord(c) < 127 else "." for c in text)
        if any(c.isalpha() for c in printable[:20]) and len(printable.strip(".")) > 10:
            result.lsb_anomaly = True
            result.lsb_detail += f" | LSB bytes form text: {printable[:80]}"
    except Exception:
        pass

    # Check for all-identical LSB (indicates empty/clean LSB)
    if len(set(bits)) == 1:
        result.lsb_anomaly = False  # uniform LSB = clean


# ---- Full LSB Extraction ----

def extract_lsb_full(file_path: str | Path, max_bytes: int = 65536) -> dict[str, Any]:
    """Extract full LSB payload from an image file and attempt decoding."""
    path = Path(file_path)
    data = path.read_bytes()

    # Determine where to start (skip headers)
    if data[:2] == b"\xff\xd8":
        # JPEG: start after SOS marker if possible, else after 1024 bytes
        sos = data.find(b"\xff\xda")
        if sos > 0 and sos + 4 < len(data):
            header_len = struct.unpack(">H", data[sos+2:sos+4])[0] + sos + 2
        else:
            header_len = 1024
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        # PNG: extract LSB from IDAT chunk data region
        idat_start = data.find(b"IDAT")
        header_len = idat_start + 8 if idat_start > 0 else 1024
    elif len(data) > 12 and data[4:8] == b"ftyp":
        # HEIC/ISOBMFF: skip header
        header_len = 1024
    else:
        header_len = 512

    payload = data[header_len:header_len + max_bytes * 8]
    if len(payload) < 8:
        return {"extracted": False, "reason": "File too small for LSB extraction"}

    # Extract LSB bits and assemble into bytes
    lsb_bytes = bytearray()
    bits_buf = 0; bit_count = 0
    for b in payload:
        bits_buf = (bits_buf << 1) | (b & 1)
        bit_count += 1
        if bit_count == 8:
            lsb_bytes.append(bits_buf)
            bits_buf = 0; bit_count = 0
            if len(lsb_bytes) >= max_bytes: break

    result: dict[str, Any] = {
        "extracted": True,
        "total_bytes": len(lsb_bytes),
        "hex_preview": lsb_bytes[:256].hex(),
    }

    # Try ASCII decode
    try:
        ascii_text = bytes(lsb_bytes).decode("ascii", errors="replace")
        printable = "".join(c if 32 <= ord(c) < 127 or c in "\n\r\t" else "." for c in ascii_text[:2000])
        result["ascii_preview"] = printable[:500]
        result["has_printable"] = any(c.isalpha() for c in printable[:100])
    except Exception:
        result["ascii_preview"] = "(binary data)"
        result["has_printable"] = False

    # Try UTF-8 decode
    try:
        utf8_text = bytes(lsb_bytes).decode("utf-8", errors="replace")
        result["utf8_preview"] = utf8_text[:300]
    except Exception:
        result["utf8_preview"] = ""

    # Check for embedded file signatures in LSB
    sigs = {
        b"PK\x03\x04": "ZIP archive",
        b"\x89PNG": "PNG image",
        b"\xff\xd8\xff": "JPEG image",
        b"GIF8": "GIF image",
        b"%PDF": "PDF document",
        b"\x7fELF": "ELF binary",
        b"MZ": "PE executable",
        b"\x1f\x8b": "gzip compressed",
        b"BZh": "bzip2 compressed",
    }
    found_sigs = []
    for sig, name in sigs.items():
        idx = bytes(lsb_bytes).find(sig)
        if idx >= 0:
            found_sigs.append({"signature": name, "offset": idx, "hex": lsb_bytes[idx:idx+16].hex()})
    if found_sigs:
        result["embedded_files"] = found_sigs[:5]

    # Basic entropy check
    byte_counts = [0] * 256
    for b in lsb_bytes[:4096]: byte_counts[b] += 1
    non_zero = sum(1 for c in byte_counts if c > 0)
    result["unique_bytes"] = non_zero
    result["likely_random"] = non_zero > 200
    result["likely_empty"] = non_zero <= 2

    return result


# ---- String Extraction ----

SUSPICIOUS_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(rb'(?:https?://|ftp://)[\x20-\x7e]{10,100}'), "URL"),
    (re.compile(rb'[A-Za-z0-9+/]{40,}={0,2}'), "Base64"),
    (re.compile(rb'(?:-----BEGIN|PK\x03\x04|\x89PNG|\xff\xd8\xff)'), "Embedded File"),
    (re.compile(rb'(?:password|secret|token|api[_-]?key)[^a-zA-Z]{0,3}[=:][^\x00]{3,50}'), "Credential"),
    (re.compile(rb'(?:flag|ctf)\{[^}]{3,100}\}'), "Flag"),
    (re.compile(rb'\.exe|\.dll|\.zip|\.rar|\.7z|\.tar', re.IGNORECASE), "File Reference"),
]


def _extract_strings(data: bytes, result: ImageAnalysis) -> None:
    """Extract suspicious strings from raw bytes using O(1) set deduplication."""
    scan_data = data if len(data) <= 16 * 1024 * 1024 else (data[:15 * 1024 * 1024] + b"\x00" + data[-1024 * 1024:])
    seen_suspicious: set[str] = set(result.suspicious_strings)
    seen_urls: set[str] = set(result.urls)
    seen_embedded: set[str] = set(result.embedded_files)
    for pattern, label in SUSPICIOUS_PATTERNS:
        count_for_pattern = 0
        for match in pattern.finditer(scan_data):
            text = match.group(0).decode("utf-8", errors="replace").strip()
            if len(text) <= 3:
                continue
            if label == "URL":
                if text not in seen_urls:
                    seen_urls.add(text)
                    result.urls.append(text)
            elif label == "Embedded File":
                entry = f"{label}: {text[:60]}"
                if entry not in seen_embedded:
                    seen_embedded.add(entry)
                    result.embedded_files.append(entry)
            else:
                entry = f"[{label}] {text[:120]}"
                if entry not in seen_suspicious:
                    seen_suspicious.add(entry)
                    result.suspicious_strings.append(entry)
            count_for_pattern += 1
            if count_for_pattern >= 200:
                break


# ---- Formatting ----

def format_analysis(result: ImageAnalysis) -> str:
    """Format ImageAnalysis into a readable report string."""
    output = []

    # Basic info
    output.append(f"=== Image Analysis ===")
    output.append(f"Format:     {result.format}")
    output.append(f"Dimensions: {result.width} x {result.height}")
    output.append(f"File size:  {result.file_size:,} bytes")
    output.append(f"MD5:        {result.md5}")
    output.append(f"SHA256:     {result.sha256[:32]}...")

    # Camera / EXIF
    if result.camera_make or result.camera_model:
        output.append(f"\n--- Camera ---")
        if result.camera_make:
            output.append(f"Make:       {result.camera_make}")
        if result.camera_model:
            output.append(f"Model:      {result.camera_model}")
        if result.software:
            output.append(f"Software:   {result.software}")
        if result.datetime:
            output.append(f"Date/Time:  {result.datetime}")
        if result.orientation:
            output.append(f"Orientation:{result.orientation}")
        if result.copyright:
            output.append(f"Copyright:  {result.copyright}")

    # GPS
    if result.gps_lat is not None and result.gps_lon is not None:
        output.append(f"\n--- GPS Location ---")
        output.append(f"Latitude:   {result.gps_lat} {result.gps_lat_ref}")
        output.append(f"Longitude:  {result.gps_lon} {result.gps_lon_ref}")
        if result.gps_alt is not None:
            output.append(f"Altitude:   {result.gps_alt}m")
        output.append(f"\nGoogle Maps: https://maps.google.com/?q={result.gps_lat},{result.gps_lon}")

    # Comments & PNG chunks
    if result.comment:
        output.append(f"\n--- Comment ---")
        output.append(f"{result.comment}")
    if result.png_chunks:
        output.append(f"\n--- PNG Metadata Chunks ---")
        for chunk in result.png_chunks:
            output.append(f"  [{chunk['type']}] {chunk['data'][:100]}")

    # Steganography
    if result.lsb_anomaly:
        output.append(f"\n--- Steganography Alert ---")
        output.append(f"[!] LSB anomaly detected!")
        output.append(f"    {result.lsb_detail}")
    if result.appended_data:
        output.append(f"\n--- Hidden Data After EOF ---")
        output.append(f"[!] {result.appended_size} bytes of data found after file end marker!")
        output.append(f"    Hex: {result.trailing_data_hex}")

    # URLs
    if result.urls:
        output.append(f"\n--- Embedded URLs ({len(result.urls)}) ---")
        for url in result.urls[:15]:
            output.append(f"  -> {url}")
        if len(result.urls) > 15:
            output.append(f"  ... and {len(result.urls) - 15} more")

    # Suspicious strings
    if result.suspicious_strings:
        output.append(f"\n--- Suspicious Patterns ({len(result.suspicious_strings)}) ---")
        for s in result.suspicious_strings[:20]:
            output.append(f"  {s}")

    # Embedded files
    if result.embedded_files:
        output.append(f"\n--- Embedded File Signatures ---")
        for f in result.embedded_files[:10]:
            output.append(f"  {f}")

    return "\n".join(output)

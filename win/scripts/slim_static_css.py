"""Build-time CSS comment & whitespace trimmer for staged Windows assets.

Only operates on the staged build/ directory (never modifies git source files).
Preserves string literals (including data:image/svg+xml URLs) byte-for-byte.
"""
from __future__ import annotations

import sys
from pathlib import Path


def slim_css(src: str) -> str:
    out: list[str] = []
    i = 0
    n = len(src)
    in_str: str | None = None
    while i < n:
        ch = src[i]
        if in_str:
            out.append(ch)
            if ch == '\\' and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == '/' and i + 1 < n and src[i + 1] == '*':
            end = src.find('*/', i + 2)
            if end < 0:
                break
            i = end + 2
            continue
        out.append(ch)
        i += 1

    # Collapse blank lines and leading/trailing spaces per line without altering calc() spacing
    lines = []
    for raw in ''.join(out).splitlines():
        s = raw.strip()
        if s:
            lines.append(s)
    return '\n'.join(lines) + '\n'


def main() -> int:
    if len(sys.argv) < 2:
        print('Usage: slim_static_css.py <static_dir>', file=sys.stderr)
        return 2
    static_dir = Path(sys.argv[1])
    if not static_dir.is_dir():
        return 0
    before = 0
    after = 0
    count = 0
    for css_file in sorted(static_dir.glob('*.css')):
        text = css_file.read_text(encoding='utf-8')
        slimmed = slim_css(text)
        before += len(text.encode('utf-8'))
        after += len(slimmed.encode('utf-8'))
        css_file.write_text(slimmed, encoding='utf-8')
        count += 1
    saved_pct = ((before - after) / before * 100.0) if before else 0.0
    print(f'Slimmed {count} CSS files: {before/1024:.1f} KB -> {after/1024:.1f} KB (-{saved_pct:.1f}%)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

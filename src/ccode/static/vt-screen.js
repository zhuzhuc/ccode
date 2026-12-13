// ─── Zero-Dependency VT100 / ECMA-48 Virtual Terminal Screen Engine ──────────
// Supports 2D cell grid with East Asian Wide (CJK / Fullwidth / Emoji) 2-col
// cells, combining marks, UTF-16 surrogate pairs across chunks, scrollback,
// cursor addressing (CUP/CUU/CUD/CUF/CUB/CHA), erase in line/display (EL/ED),
// alternate screen buffer (?1049h/?1049l), and 16/256/TrueColor SGR rendering.
(function (root) {
  const ANSI16 = [
    '#334155', '#f87171', '#4ade80', '#facc15',
    '#60a5fa', '#c084fc', '#22d3ee', '#e2e8f0',
    '#64748b', '#fca5a5', '#86efac', '#fde047',
    '#93c5fd', '#d8b4fe', '#67e8f9', '#f8fafc',
  ];

  function xterm256Color(n) {
    const idx = Math.max(0, Math.min(255, n | 0));
    if (idx < 16) return ANSI16[idx];
    if (idx >= 232) {
      const g = 8 + (idx - 232) * 10;
      return `rgb(${g},${g},${g})`;
    }
    const c = idx - 16;
    const steps = [0, 95, 135, 175, 215, 255];
    const r = steps[Math.floor(c / 36)];
    const g = steps[Math.floor((c % 36) / 6)];
    const b = steps[c % 6];
    return `rgb(${r},${g},${b})`;
  }

  /**
   * East Asian Width / terminal cell width for a Unicode code point.
   * Returns 0 for control/combining/variation marks, 2 for CJK/Fullwidth/Emoji,
   * and 1 for standard narrow characters (including box drawing).
   */
  function charDisplayWidth(cp) {
    if (cp < 0x20 || (cp >= 0x7f && cp < 0xa0)) return 0;
    // Zero-width combining marks, joiners, variation selectors
    if (
      (cp >= 0x0300 && cp <= 0x036f) ||
      (cp >= 0x1ab0 && cp <= 0x1aff) ||
      (cp >= 0x1dc0 && cp <= 0x1dff) ||
      (cp >= 0x200b && cp <= 0x200f) ||
      (cp >= 0x20d0 && cp <= 0x20ff) ||
      (cp >= 0xfe00 && cp <= 0xfe0f) ||
      (cp >= 0xfe20 && cp <= 0xfe2f) ||
      cp === 0xfeff ||
      (cp >= 0xe0100 && cp <= 0xe01ef)
    ) {
      return 0;
    }
    // Fast path for ASCII & Latin/Cyrillic/Box-Drawing
    if (cp < 0x1100) return 1;
    // Wide CJK, Hangul, Kana, Fullwidth Forms, and Emoji blocks
    if (
      (cp >= 0x1100 && cp <= 0x115f) ||
      cp === 0x231a || cp === 0x231b ||
      cp === 0x2329 || cp === 0x232a ||
      (cp >= 0x23e9 && cp <= 0x23ec) || cp === 0x23f0 || cp === 0x23f3 ||
      (cp >= 0x25fd && cp <= 0x25fe) ||
      cp === 0x2614 || cp === 0x2615 ||
      (cp >= 0x2648 && cp <= 0x2653) ||
      cp === 0x267f || cp === 0x2693 || cp === 0x26a1 ||
      cp === 0x26aa || cp === 0x26ab || cp === 0x26bd || cp === 0x26be ||
      cp === 0x26c4 || cp === 0x26c5 || cp === 0x26ce || cp === 0x26d4 ||
      cp === 0x26ea || cp === 0x26f2 || cp === 0x26f3 || cp === 0x26f5 ||
      cp === 0x26fa || cp === 0x26fd || cp === 0x2705 ||
      cp === 0x270a || cp === 0x270b || cp === 0x2728 || cp === 0x274c ||
      cp === 0x274e || (cp >= 0x2753 && cp <= 0x2755) || cp === 0x2757 ||
      (cp >= 0x2795 && cp <= 0x2797) || cp === 0x27b0 || cp === 0x27bf ||
      cp === 0x2b1b || cp === 0x2b1c || cp === 0x2b50 || cp === 0x2b55 ||
      (cp >= 0x2e80 && cp <= 0x303e) ||
      (cp >= 0x3041 && cp <= 0x33ff) ||
      (cp >= 0x3400 && cp <= 0x4dbf) ||
      (cp >= 0x4e00 && cp <= 0xa4cf) ||
      (cp >= 0xa960 && cp <= 0xa97c) ||
      (cp >= 0xac00 && cp <= 0xd7a3) ||
      (cp >= 0xf900 && cp <= 0xfaff) ||
      (cp >= 0xfe10 && cp <= 0xfe19) ||
      (cp >= 0xfe30 && cp <= 0xfe6f) ||
      (cp >= 0xff01 && cp <= 0xff60) ||
      (cp >= 0xffe0 && cp <= 0xffe6) ||
      (cp >= 0x1f300 && cp <= 0x1faff) ||
      (cp >= 0x20000 && cp <= 0x2fffd) ||
      (cp >= 0x30000 && cp <= 0x3fffd)
    ) {
      return 2;
    }
    return 1;
  }

  function makeStyleKey(st) {
    return `${st.fg}|${st.bg}|${st.bold ? 1 : 0}${st.dim ? 1 : 0}${st.italic ? 1 : 0}${st.underline ? 1 : 0}${st.inverse ? 1 : 0}`;
  }

  function cloneStyle(st) {
    return { fg: st.fg, bg: st.bg, bold: st.bold, dim: st.dim, italic: st.italic, underline: st.underline, inverse: st.inverse };
  }

  function defaultStyle() {
    return { fg: '', bg: '', bold: false, dim: false, italic: false, underline: false, inverse: false };
  }

  function makeBlankLine(cols) {
    const arr = new Array(cols);
    for (let i = 0; i < cols; i++) arr[i] = null;
    return arr;
  }

  /**
   * Clears cell `c` on `line` while keeping wide-character lead/continuation
   * pairs consistent (no orphaned half-CJK cells).
   */
  function clearCell(line, c) {
    if (c < 0 || c >= line.length) return;
    const cur = line[c];
    if (!cur) return;
    if (cur.w === 0 && c > 0 && line[c - 1] && line[c - 1].w === 2) {
      line[c - 1] = null;
    } else if (cur.w === 2 && c + 1 < line.length && line[c + 1] && line[c + 1].w === 0) {
      line[c + 1] = null;
    }
    line[c] = null;
  }

  function clearRange(line, fromCol, toCol) {
    const start = Math.max(0, fromCol);
    const end = Math.min(line.length, toCol);
    for (let c = start; c < end; c++) clearCell(line, c);
  }

  function repairWideBoundaries(line) {
    for (let c = 0; c < line.length; c++) {
      const cell = line[c];
      if (!cell) continue;
      if (cell.w === 2 && (c + 1 >= line.length || !line[c + 1] || line[c + 1].w !== 0)) {
        line[c] = null;
      } else if (cell.w === 0 && (c === 0 || !line[c - 1] || line[c - 1].w !== 2)) {
        line[c] = null;
      }
    }
  }

  class VtScreen {
    constructor(cols = 100, rows = 24, maxScrollback = 400) {
      this.cols = Math.max(20, cols | 0);
      this.rows = Math.max(6, rows | 0);
      this.maxScrollback = maxScrollback;
      this.grid = [];
      this.scrollback = [];
      this.altGrid = null;
      this.savedPrimary = null;
      this.inAltScreen = false;
      this.row = 0;
      this.col = 0;
      this.savedCursor = { row: 0, col: 0 };
      this.style = defaultStyle();
      this.state = 'normal';
      this.buf = '';
      this.pendingSurrogate = '';
      this.reset();
    }

    reset() {
      this.grid = Array.from({ length: this.rows }, () => makeBlankLine(this.cols));
      this.scrollback = [];
      this.altGrid = null;
      this.savedPrimary = null;
      this.inAltScreen = false;
      this.row = 0;
      this.col = 0;
      this.style = defaultStyle();
      this.state = 'normal';
      this.buf = '';
      this.pendingSurrogate = '';
    }

    resize(cols, rows) {
      const nc = Math.max(20, Math.min(240, cols | 0));
      const nr = Math.max(6, Math.min(80, rows | 0));
      if (nc === this.cols && nr === this.rows) return;
      const next = Array.from({ length: nr }, (_, r) => {
        const line = makeBlankLine(nc);
        const old = this.grid[r];
        if (old) {
          const lim = Math.min(nc, old.length);
          for (let c = 0; c < lim; c++) line[c] = old[c];
          repairWideBoundaries(line);
        }
        return line;
      });
      this.cols = nc;
      this.rows = nr;
      this.grid = next;
      this.row = Math.min(this.row, nr - 1);
      this.col = Math.min(this.col, nc - 1);
    }

    _scrollUp(count = 1) {
      for (let i = 0; i < count; i++) {
        const shifted = this.grid.shift();
        if (!this.inAltScreen && shifted) {
          this.scrollback.push(shifted);
          if (this.scrollback.length > this.maxScrollback) this.scrollback.shift();
        }
        this.grid.push(makeBlankLine(this.cols));
      }
    }

    _scrollDown(count = 1) {
      for (let i = 0; i < count; i++) {
        this.grid.pop();
        this.grid.unshift(makeBlankLine(this.cols));
      }
    }

    _lineFeed() {
      if (this.row >= this.rows - 1) this._scrollUp(1);
      else this.row += 1;
    }

    _putChar(ch, width) {
      if (width === 0) {
        // Attach zero-width combining mark or variation selector to previous cell
        const line = this.grid[this.row];
        let targetCol = this.col - 1;
        if (targetCol >= 0 && targetCol < this.cols) {
          if (line[targetCol] && line[targetCol].w === 0 && targetCol > 0) targetCol -= 1;
          if (line[targetCol] && line[targetCol].ch) {
            line[targetCol].ch += ch;
          }
        }
        return;
      }

      if (width === 2) {
        if (this.col >= this.cols - 1) {
          // Wide char does not fit in the final single column -> clear trailing cell and wrap
          if (this.col === this.cols - 1) clearCell(this.grid[this.row], this.col);
          this.col = 0;
          this._lineFeed();
        }
      } else if (this.col >= this.cols) {
        this.col = 0;
        this._lineFeed();
      }

      const line = this.grid[this.row];
      const st = this.style;
      const hasStyle = st.fg || st.bg || st.bold || st.dim || st.italic || st.underline || st.inverse;
      const cellStyle = hasStyle ? cloneStyle(st) : null;
      const styleKey = hasStyle ? makeStyleKey(st) : '';

      clearCell(line, this.col);
      if (width === 2) {
        clearCell(line, this.col + 1);
        line[this.col] = { ch, w: 2, st: cellStyle, k: styleKey };
        line[this.col + 1] = { ch: '', w: 0, st: cellStyle, k: styleKey };
        this.col += 2;
      } else {
        line[this.col] = { ch, w: 1, st: cellStyle, k: styleKey };
        this.col += 1;
      }
    }

    _enterAltScreen() {
      if (this.inAltScreen) return;
      this.savedPrimary = {
        grid: this.grid,
        row: this.row,
        col: this.col,
        style: cloneStyle(this.style),
      };
      this.inAltScreen = true;
      this.grid = Array.from({ length: this.rows }, () => makeBlankLine(this.cols));
      this.row = 0;
      this.col = 0;
    }

    _exitAltScreen() {
      if (!this.inAltScreen || !this.savedPrimary) return;
      this.grid = this.savedPrimary.grid;
      this.row = Math.min(this.savedPrimary.row, this.rows - 1);
      this.col = Math.min(this.savedPrimary.col, this.cols - 1);
      this.style = this.savedPrimary.style;
      this.savedPrimary = null;
      this.inAltScreen = false;
    }

    _applySgr(params) {
      const codes = params.length ? params : [0];
      for (let i = 0; i < codes.length; i++) {
        const c = codes[i];
        if (c === 0) this.style = defaultStyle();
        else if (c === 1) this.style.bold = true;
        else if (c === 2) this.style.dim = true;
        else if (c === 3) this.style.italic = true;
        else if (c === 4) this.style.underline = true;
        else if (c === 7) this.style.inverse = true;
        else if (c === 22) { this.style.bold = false; this.style.dim = false; }
        else if (c === 23) this.style.italic = false;
        else if (c === 24) this.style.underline = false;
        else if (c === 27) this.style.inverse = false;
        else if (c === 39) this.style.fg = '';
        else if (c === 49) this.style.bg = '';
        else if (c >= 30 && c <= 37) this.style.fg = ANSI16[c - 30];
        else if (c >= 90 && c <= 97) this.style.fg = ANSI16[c - 90 + 8];
        else if (c >= 40 && c <= 47) this.style.bg = ANSI16[c - 40];
        else if (c >= 100 && c <= 107) this.style.bg = ANSI16[c - 100 + 8];
        else if (c === 38 || c === 48) {
          const isFg = c === 38;
          const mode = codes[i + 1];
          if (mode === 5 && codes[i + 2] != null) {
            const color = xterm256Color(codes[i + 2]);
            if (isFg) this.style.fg = color; else this.style.bg = color;
            i += 2;
          } else if (mode === 2 && codes[i + 4] != null) {
            const color = `rgb(${codes[i + 2] & 255},${codes[i + 3] & 255},${codes[i + 4] & 255})`;
            if (isFg) this.style.fg = color; else this.style.bg = color;
            i += 4;
          }
        }
      }
    }

    _execCsi(raw, finalChar) {
      const priv = raw.startsWith('?');
      const body = priv ? raw.slice(1) : raw;
      const params = body === '' ? [] : body.split(';').map((x) => (x === '' ? 0 : parseInt(x, 10) || 0));
      const p1 = params[0] || 0;
      const p2 = params[1] || 0;

      if (priv) {
        if (finalChar === 'h' && (p1 === 1049 || p1 === 1047 || p1 === 47)) this._enterAltScreen();
        else if (finalChar === 'l' && (p1 === 1049 || p1 === 1047 || p1 === 47)) this._exitAltScreen();
        return;
      }

      switch (finalChar) {
        case 'm':
          this._applySgr(params);
          break;
        case 'A':
          this.row = Math.max(0, this.row - Math.max(1, p1));
          break;
        case 'B':
          this.row = Math.min(this.rows - 1, this.row + Math.max(1, p1));
          break;
        case 'C':
          this.col = Math.min(this.cols - 1, this.col + Math.max(1, p1));
          break;
        case 'D':
          this.col = Math.max(0, this.col - Math.max(1, p1));
          break;
        case 'E':
          this.row = Math.min(this.rows - 1, this.row + Math.max(1, p1));
          this.col = 0;
          break;
        case 'F':
          this.row = Math.max(0, this.row - Math.max(1, p1));
          this.col = 0;
          break;
        case 'G':
          this.col = Math.max(0, Math.min(this.cols - 1, Math.max(1, p1) - 1));
          break;
        case 'd':
          this.row = Math.max(0, Math.min(this.rows - 1, Math.max(1, p1) - 1));
          break;
        case 'H':
        case 'f':
          this.row = Math.max(0, Math.min(this.rows - 1, Math.max(1, p1) - 1));
          this.col = Math.max(0, Math.min(this.cols - 1, Math.max(1, p2) - 1));
          break;
        case 'J': {
          if (p1 === 0) {
            clearRange(this.grid[this.row], this.col, this.cols);
            for (let r = this.row + 1; r < this.rows; r++) this.grid[r] = makeBlankLine(this.cols);
          } else if (p1 === 1) {
            for (let r = 0; r < this.row; r++) this.grid[r] = makeBlankLine(this.cols);
            clearRange(this.grid[this.row], 0, Math.min(this.cols, this.col + 1));
          } else if (p1 === 2 || p1 === 3) {
            for (let r = 0; r < this.rows; r++) this.grid[r] = makeBlankLine(this.cols);
            if (p1 === 3) this.scrollback = [];
          }
          break;
        }
        case 'K': {
          const line = this.grid[this.row];
          if (p1 === 0) {
            clearRange(line, this.col, this.cols);
          } else if (p1 === 1) {
            clearRange(line, 0, Math.min(this.cols, this.col + 1));
          } else if (p1 === 2) {
            this.grid[this.row] = makeBlankLine(this.cols);
          }
          break;
        }
        case 'X': {
          const n = Math.max(1, p1);
          clearRange(this.grid[this.row], this.col, this.col + n);
          break;
        }
        case 'P': {
          const n = Math.max(1, p1);
          const line = this.grid[this.row];
          clearRange(line, this.col, this.col + n);
          line.splice(this.col, n);
          while (line.length < this.cols) line.push(null);
          repairWideBoundaries(line);
          break;
        }
        case '@': {
          const n = Math.max(1, p1);
          const line = this.grid[this.row];
          clearCell(line, this.col);
          for (let i = 0; i < n; i++) line.splice(this.col, 0, null);
          line.length = this.cols;
          repairWideBoundaries(line);
          break;
        }
        case 'S':
          this._scrollUp(Math.max(1, p1));
          break;
        case 'T':
          this._scrollDown(Math.max(1, p1));
          break;
        case 's':
          this.savedCursor = { row: this.row, col: this.col };
          break;
        case 'u':
          this.row = Math.min(this.rows - 1, this.savedCursor.row);
          this.col = Math.min(this.cols - 1, this.savedCursor.col);
          break;
      }
    }

    write(data) {
      let s = String(data || '');
      if (this.pendingSurrogate) {
        s = this.pendingSurrogate + s;
        this.pendingSurrogate = '';
      }
      for (let i = 0; i < s.length; i++) {
        let ch = s[i];
        let code = s.charCodeAt(i);

        // Reassemble UTF-16 surrogate pairs (Emoji / CJK Extension B+), including split chunks
        if (code >= 0xd800 && code <= 0xdbff) {
          if (i + 1 >= s.length) {
            this.pendingSurrogate = ch;
            break;
          }
          const low = s.charCodeAt(i + 1);
          if (low >= 0xdc00 && low <= 0xdfff) {
            code = ((code - 0xd800) << 10) + (low - 0xdc00) + 0x10000;
            ch = s.slice(i, i + 2);
            i += 1;
          }
        }

        if (this.state === 'normal') {
          if (ch === '\x1b') {
            this.state = 'esc';
            this.buf = '';
          } else if (ch === '\r') {
            this.col = 0;
          } else if (ch === '\n') {
            this._lineFeed();
          } else if (ch === '\b') {
            this.col = Math.max(0, this.col - 1);
          } else if (ch === '\t') {
            const nextStop = Math.min(this.cols - 1, (Math.floor(this.col / 8) + 1) * 8);
            this.col = nextStop;
          } else if (code >= 32) {
            this._putChar(ch, charDisplayWidth(code));
          }
        } else if (this.state === 'esc') {
          if (ch === '[') {
            this.state = 'csi';
            this.buf = '';
          } else if (ch === ']') {
            this.state = 'osc';
            this.buf = '';
          } else if (ch === '7') {
            this.savedCursor = { row: this.row, col: this.col };
            this.state = 'normal';
          } else if (ch === '8') {
            this.row = Math.min(this.rows - 1, this.savedCursor.row);
            this.col = Math.min(this.cols - 1, this.savedCursor.col);
            this.state = 'normal';
          } else if (ch === 'c') {
            this.reset();
          } else {
            this.state = 'normal';
          }
        } else if (this.state === 'csi') {
          if (code >= 0x40 && code <= 0x7e) {
            this._execCsi(this.buf, ch);
            this.state = 'normal';
            this.buf = '';
          } else if (this.buf.length < 96) {
            this.buf += ch;
          } else {
            this.state = 'normal';
            this.buf = '';
          }
        } else if (this.state === 'osc') {
          if (ch === '\x07') {
            this.state = 'normal';
            this.buf = '';
          } else if (ch === '\x1b') {
            this.state = 'osc_esc';
          }
        } else if (this.state === 'osc_esc') {
          this.state = ch === '\\' ? 'normal' : 'osc';
        }
      }
    }

    getLines() {
      const all = this.inAltScreen ? this.grid : this.scrollback.concat(this.grid);
      const out = all.map((line) => {
        let end = line.length - 1;
        while (end >= 0 && (!line[end] || (line[end].w !== 0 && line[end].ch === ' '))) end--;
        let s = '';
        for (let c = 0; c <= end; c++) {
          const cell = line[c];
          if (cell && cell.w === 0) continue; // wide-char continuation spacer
          s += cell ? cell.ch : ' ';
        }
        return s;
      });
      if (!this.inAltScreen) {
        const minLines = this.scrollback.length + this.row + 1;
        while (out.length > minLines && out[out.length - 1] === '') out.pop();
      }
      return out;
    }

    renderTo(el) {
      if (!el || typeof document === 'undefined') return;
      const batch = document.createDocumentFragment();
      const lines = this.inAltScreen ? this.grid : this.scrollback.concat(this.grid);
      const cursorAbsRow = this.inAltScreen ? this.row : this.scrollback.length + this.row;
      let visibleCount = lines.length;
      if (!this.inAltScreen) {
        const minCount = cursorAbsRow + 1;
        while (visibleCount > minCount) {
          const ln = lines[visibleCount - 1];
          let empty = true;
          for (let c = 0; c < ln.length; c++) {
            if (ln[c] && ln[c].w !== 0 && ln[c].ch !== ' ') { empty = false; break; }
          }
          if (!empty) break;
          visibleCount--;
        }
      }

      const applySpanStyle = (span, st) => {
        if (!st) return;
        if (st.inverse) {
          span.style.color = st.bg || '#13161d';
          span.style.backgroundColor = st.fg || '#eef1f8';
        } else {
          if (st.fg) span.style.color = st.fg;
          if (st.bg) span.style.backgroundColor = st.bg;
        }
        if (st.bold) span.style.fontWeight = '650';
        if (st.dim) span.style.opacity = '0.68';
        if (st.italic) span.style.fontStyle = 'italic';
        if (st.underline) span.style.textDecoration = 'underline';
      };

      const appendRun = (parent, text, st) => {
        if (!text) return;
        if (!st) {
          parent.appendChild(document.createTextNode(text));
          return;
        }
        const span = document.createElement('span');
        applySpanStyle(span, st);
        span.textContent = text;
        parent.appendChild(span);
      };

      // Scrollback rows are immutable once shifted out of the grid. Retain
      // their DOM while rebuilding the mutable grid (including the cursor).
      const historySize = this.inAltScreen ? 0 : this.scrollback.length;
      const previous = this._paintedHistory;
      let retained = 0;
      if (historySize && previous?.element === el && !el.querySelector('mark.vt-match')) {
        const offset = previous.rows.indexOf(lines[0]);
        if (offset >= 0) {
          const count = Math.min(historySize, previous.rows.length - offset);
          while (retained < count && previous.rows[offset + retained] === lines[retained]) retained++;
          for (let i = 0; i < offset && el.firstChild; i++) el.firstChild.remove();
          if (el.childNodes.length < retained) retained = 0;
        }
      }
      if (!retained) el.textContent = '';
      else while (el.childNodes.length > retained) el.lastChild.remove();
      const grid = document.createElement('span');
      for (let r = retained; r < visibleCount; r++) {
        const frag = r < historySize ? document.createElement('span') : grid;
        const line = lines[r];
        const isCursorRow = r === cursorAbsRow;
        let end = line.length - 1;
        while (end >= 0 && !line[end]) end--;
        if (isCursorRow) end = Math.max(end, Math.min(this.cols - 1, this.col));

        let runText = '';
        let runKey = '';
        let runStyle = null;

        for (let c = 0; c <= end; c++) {
          const cell = line[c];
          if (cell && cell.w === 0) {
            // Wide character continuation spacer: already represented visually by cell[c-1]
            if (isCursorRow && c === this.col) {
              if (runText) { appendRun(frag, runText, runStyle); runText = ''; }
              const cur = document.createElement('span');
              cur.className = 'vt-cursor';
              cur.textContent = ' ';
              frag.appendChild(cur);
              runKey = '';
              runStyle = null;
            }
            continue;
          }
          const ch = cell ? cell.ch : ' ';
          const isWide = Boolean(cell && cell.w === 2);
          if (isCursorRow && c === this.col) {
            if (runText) { appendRun(frag, runText, runStyle); runText = ''; }
            const cur = document.createElement('span');
            cur.className = isWide ? 'vt-cursor vt-wide' : 'vt-cursor';
            cur.textContent = ch;
            frag.appendChild(cur);
            runKey = '';
            runStyle = null;
            continue;
          }
          if (isWide) {
            // Lock every East Asian Wide / Emoji glyph to an exact 2ch grid box so
            // mixed Chinese + ASCII + box-drawing TUI tables align pixel-perfectly.
            if (runText) { appendRun(frag, runText, runStyle); runText = ''; }
            const wideSpan = document.createElement('span');
            wideSpan.className = 'vt-wide';
            applySpanStyle(wideSpan, cell.st);
            wideSpan.textContent = ch;
            frag.appendChild(wideSpan);
            runKey = '';
            runStyle = null;
            continue;
          }
          const k = cell ? cell.k : '';
          if (k !== runKey && runText) {
            appendRun(frag, runText, runStyle);
            runText = '';
          }
          runKey = k;
          runStyle = cell ? cell.st : null;
          runText += ch;
        }
        if (runText) appendRun(frag, runText, runStyle);
        if (r < visibleCount - 1) frag.appendChild(document.createTextNode('\n'));
        if (r < historySize) batch.appendChild(frag);
      }
      batch.appendChild(grid);
      el.appendChild(batch);
      this._paintedHistory = historySize ? {element: el, rows: this.scrollback.slice()} : null;
    }
  }

  root.CcodeVtScreen = VtScreen;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { VtScreen, xterm256Color, charDisplayWidth };
  }
})(typeof window !== 'undefined' ? window : globalThis);

import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { VtScreen, charDisplayWidth } = require('../src/ccode/static/vt-screen.js');

test('VtScreen handles in-place progress bar overwrite with CR and EL', () => {
  const vt = new VtScreen(40, 10);
  vt.write('Downloading [===   ] 40%');
  vt.write('\rDownloading [======] 100%\x1b[K\r\nDone!');
  assert.deepEqual(vt.getLines(), ['Downloading [======] 100%', 'Done!']);
});

test('VtScreen handles CUP cursor addressing, ED clear screen, and alternate buffer', () => {
  const vt = new VtScreen(30, 6);
  vt.write('primary line\r\n');
  // Enter alternate screen (like vim / htop)
  vt.write('\x1b[?1049h\x1b[2;5HALT_TEXT');
  assert.equal(vt.inAltScreen, true);
  assert.equal(vt.getLines()[1], '    ALT_TEXT');
  // Exit alternate screen -> primary content restored
  vt.write('\x1b[?1049l');
  assert.equal(vt.inAltScreen, false);
  assert.equal(vt.getLines()[0], 'primary line');
});

test('VtScreen parses 16-color, 256-color, and TrueColor SGR across split chunks', () => {
  const vt = new VtScreen(40, 6);
  vt.write('\x1b[1;38;2;255;128;');
  vt.write('64mRGB\x1b[0m \x1b[38;5;196mC256\x1b[0m');
  assert.equal(vt.getLines()[0], 'RGB C256');
  assert.equal(vt.grid[0][0].st.fg, 'rgb(255,128,64)');
  assert.equal(vt.grid[0][0].st.bold, true);
  assert.equal(vt.grid[0][4].st.fg, 'rgb(255,0,0)');
});

test('VtScreen handles CJK double-width columns and TUI table alignment', () => {
  assert.equal(charDisplayWidth('A'.codePointAt(0)), 1);
  assert.equal(charDisplayWidth('中'.codePointAt(0)), 2);
  assert.equal(charDisplayWidth('🚀'.codePointAt(0)), 2);
  assert.equal(charDisplayWidth(0x0301), 0); // combining acute accent

  const vt = new VtScreen(24, 6);
  // Two CJK chars occupy 4 columns -> CUP to column 7 leaves 2 spaces before '|'
  vt.write('中文\x1b[1;7H|OK\r\n');
  vt.write('ABCD\x1b[2;7H|OK');
  assert.equal(vt.grid[0][0].ch, '中');
  assert.equal(vt.grid[0][0].w, 2);
  assert.equal(vt.grid[0][1].w, 0);
  assert.equal(vt.grid[0][2].ch, '文');
  assert.equal(vt.grid[0][3].w, 0);
  assert.equal(vt.grid[0][6].ch, '|');
  assert.equal(vt.getLines()[0], '中文  |OK');
  assert.equal(vt.getLines()[1], 'ABCD  |OK');
});

test('VtScreen handles wide char line-wrap, partial overwrite, and split-chunk emoji', () => {
  const vt = new VtScreen(20, 6);
  // 19 ASCII chars leave only 1 col on row 0 -> wide CJK wraps to row 1 col 0
  vt.write('a'.repeat(19) + '汉');
  assert.equal(vt.getLines()[0], 'a'.repeat(19));
  assert.equal(vt.getLines()[1], '汉');
  assert.equal(vt.row, 1);
  assert.equal(vt.col, 2);

  // Overwriting the second half (col 1) of a wide char cleans up its lead cell (col 0)
  vt.write('\x1b[2;2HX');
  assert.equal(vt.grid[1][0], null);
  assert.equal(vt.grid[1][1].ch, 'X');
  assert.equal(vt.getLines()[1], ' X');

  // Surrogate pair emoji split across two write() chunks stays intact and 2 columns wide
  const emoji = '🚀';
  vt.write('\r\n');
  vt.write(emoji[0]);
  vt.write(emoji[1]);
  vt.write('OK');
  assert.equal(vt.getLines()[2], '🚀OK');
  assert.equal(vt.grid[2][0].ch, '🚀');
  assert.equal(vt.grid[2][0].w, 2);
  assert.equal(vt.grid[2][1].w, 0);
  assert.equal(vt.grid[2][2].ch, 'O');
});

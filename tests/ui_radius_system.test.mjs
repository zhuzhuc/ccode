import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const appJs = fs.readFileSync(new URL('../src/ccode/static/appearance.js', import.meta.url), 'utf8');
const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
const tokensCss = fs.readFileSync(new URL('../src/ccode/static/tokens.css', import.meta.url), 'utf8');

test('Concentric R-corner system: tokens, Appearance switcher, and persistence work across standard/soft/sharp', () => {
  assert.match(htmlSrc, /id="radiusToggle"/);
  assert.match(htmlSrc, /data-radius="standard"/);
  assert.match(htmlSrc, /data-radius="soft"/);
  assert.match(htmlSrc, /data-radius="sharp"/);
  assert.match(tokensCss, /--r-modal:\s*20px;/);
  assert.match(tokensCss, /--r-shell:\s*16px;/);
  assert.match(tokensCss, /--r-composer:\s*16px;/);
  assert.match(tokensCss, /body\[data-radius="soft"\]/);
  assert.match(tokensCss, /body\[data-radius="sharp"\]/);
  assert.match(tokensCss, /body \.app \.project-start-actions button/);
  assert.match(tokensCss, /body \.app \.project-start-actions \.project-start-icon/);
  assert.match(tokensCss, /html\.mac-client body \.app \.rightbar/);
  assert.match(tokensCss, /html\.mac-client body \.app \.code-viewer/);
  assert.match(tokensCss, /:has\(> \.rightbar\.open\) > \.main/);
  assert.match(tokensCss, /body \.cmdk/);

  const store = new Map();
  const buttons = ['standard', 'soft', 'sharp'].map(r => ({
    dataset: { radius: r },
    attrs: {},
    classes: new Set(),
    classList: {
      toggle(c, on) { on ? this._owner.classes.add(c) : this._owner.classes.delete(c); },
    },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener() {},
  }));
  buttons.forEach(b => { b.classList._owner = b; });

  const body = { dataset: {}, classList: { toggle() {} } };
  const sandbox = {
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    document: {
      documentElement: { classList: { contains: () => true } },
      body,
      querySelectorAll: (sel) => sel === '#radiusToggle [data-radius]' ? buttons : [],
      querySelector: () => null,
      getElementById: () => null,
      addEventListener() {},
    },
    localStorage: {
      getItem: (k) => store.has(k) ? store.get(k) : null,
      setItem: (k, v) => store.set(k, String(v)),
    },
    navigator: { platform: 'MacIntel' },
    Set,
    String,
  };
  sandbox.window = sandbox;
  vm.runInNewContext(appJs, sandbox);

  // Default is Apple concentric standard (no redundant attribute on body)
  assert.equal(body.dataset.radius, undefined);
  assert.equal(store.get('ccode_radius'), 'standard');
  assert.equal(buttons[0].attrs['aria-pressed'], 'true');

  // Switch to soft
  sandbox.ccodeApplyRadius('soft');
  assert.equal(body.dataset.radius, 'soft');
  assert.equal(store.get('ccode_radius'), 'soft');
  assert.equal(buttons[1].attrs['aria-pressed'], 'true');
  assert.equal(buttons[0].attrs['aria-pressed'], 'false');

  // Switch to sharp
  sandbox.ccodeApplyRadius('sharp');
  assert.equal(body.dataset.radius, 'sharp');
  assert.equal(store.get('ccode_radius'), 'sharp');
  assert.equal(buttons[2].attrs['aria-pressed'], 'true');

  // Invalid value falls back safely to standard
  sandbox.ccodeApplyRadius('invalid');
  assert.equal(body.dataset.radius, undefined);
  assert.equal(store.get('ccode_radius'), 'standard');
});

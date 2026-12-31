import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = file => readFileSync(new URL('../src/ccode/static/' + file, import.meta.url), 'utf8');
const personalize = read('personalize.js');
const appearance = read('appearance.js');
const css = read('tokens.css');
const orcaCss = read('orca-ui.css');
const indexHtml = read('index.html');

function contrast(a, b) {
  function luminance(hex) {
    const [r, g, b] = hex.slice(1).match(/../g).map(pair => {
      const c = parseInt(pair, 16) / 255;
      return c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4;
    });
    return .2126 * r + .7152 * g + .0722 * b;
  }
  const values = [luminance(a), luminance(b)].sort((x, y) => x - y);
  return (values[1] + .05) / (values[0] + .05);
}

function loadPreferences(prefs, dark) {
  const values = new Map([['ccode_appearance_v1', JSON.stringify(prefs)]]);
  const vars = {};
  const styleNode = { textContent: '' };
  const body = {
    dataset: {},
    classList: { contains: cls => cls === 'theme-dark' && dark },
    style: { setProperty: (name, value) => { vars[name] = value; } },
  };
  vm.runInNewContext(personalize, {
    document: { body, createElement: () => styleNode, head: { append() {} }, addEventListener() {} },
    window: { ccodeNative: {} },
    localStorage: { getItem: key => values.get(key) },
    MutationObserver: class { observe() {} },
  });
  return { vars, saved: JSON.parse(body.dataset.customStyle), dataset: body.dataset, cssText: styleNode.textContent };
}

test('adaptive workspace palettes restore both modes and keep text legible', () => {
  for (const preset of ['Orca','Orca Mono','Orca Dusk','Classic','Lagoon','Pine','Matcha','Honey','Clay','Rose','Fjord','Slate']) {
    const prefs = { preset, size: 15, motion: true };
    const colors = [false,true].map(dark => {
      const { vars, saved } = loadPreferences(prefs, dark);
      assert.deepEqual(saved, prefs);
      for (const bg of ['--canvas','--chrome','--field']) {
        for (const fg of ['--ink','--secondary','--link']) {
          const ratio = contrast(vars[bg], vars[fg]);
          assert.ok(ratio >= 4.5, `${preset} dark=${dark} ${fg} on ${bg} = ${ratio}`);
        }
      }
      return vars['--canvas'];
    });
    assert.notEqual(colors[0], colors[1]);
  }
});

test('legacy presets, custom colors and rejected imported styles', () => {
  assert.equal(loadPreferences({preset:'GitHub Dark'},true).vars['--canvas'], '#0d1117');
  assert.equal(loadPreferences({preset:'GitHub Dark'},false).vars['--canvas'], '');
  assert.equal(loadPreferences({preset:'Pine',accent:'#235678'},true).vars['--link'], '#235678');
  for (const preset of ['unknown', '__proto__', ['Rose']]) {
    assert.deepEqual(loadPreferences({preset},false).saved, {});
  }
});

test('new syntax themes share viewer selection, storage, and readable sample colors', () => {
  const body = { dataset: {}, classList: { toggle() {} } };
  const saved = new Map();
  const select = {};
  const window = { matchMedia: () => ({ matches: false, addEventListener() {} }) };
  vm.runInNewContext(appearance, {
    window,
    document: { body, querySelectorAll: () => [], addEventListener() {},
      getElementById: id => id === 'cvSbThemeSelect' ? select : null },
    localStorage: { getItem: key => saved.get(key), setItem: (key, value) => saved.set(key,value) },
  });
  assert.equal(new Set(window.CCodeCodeThemes.map(t => t.id)).size, 18);
  for (const id of ['orca-light','orca-dark','linen','mint-paper','glacier','abyss','ember','inkstone']) {
    window.ccodeApplyCodeTheme(id);
    assert.equal(body.dataset.codeTheme, id);
    assert.equal(select.value, id);
    assert.equal(saved.get('ccode.code_theme'), id);
    const block = css.split(`[data-code-theme="${id}"] {`).at(-1).split('}')[0];
    const colors = Object.fromEntries([...block.matchAll(/--syn-(\w+): (#[a-f0-9]{6});/g)].map(([,k,v]) => [k,v]));
    for (const key of ['ink','ln','kw','str','num','fn','type','meta']) {
      assert.ok(contrast(colors.bg, colors[key]) >= 4.5, id + ' ' + key);
    }
  }
  window.ccodeApplyCodeTheme('unknown');
  assert.equal(body.dataset.codeTheme, undefined);
  assert.equal(select.value, 'auto');
});

test('Orca interface style, bundled Geist fonts, and UI/code font preferences persist cleanly', () => {
  assert.match(indexHtml, /orca-ui\.css/);
  assert.match(indexHtml, /id="chromeStyleToggle"/);
  assert.match(indexHtml, /id="applyOrcaPreset"/);
  assert.match(orcaCss, /font-family:\s*'Geist'/);
  assert.match(orcaCss, /font-family:\s*'Geist Mono'/);
  assert.match(orcaCss, /Geist-Variable\.woff2/);
  assert.match(orcaCss, /GeistMono-Latin\.woff2/);

  // Interface style defaults to Orca quiet chrome and switches cleanly to Classic
  const body = { dataset: {}, classList: { toggle() {} } };
  const saved = new Map();
  const window = { matchMedia: () => ({ matches: false, addEventListener() {} }) };
  vm.runInNewContext(appearance, {
    window,
    document: { body, querySelectorAll: () => [], addEventListener() {}, getElementById: () => null },
    localStorage: { getItem: key => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, String(value)) },
  });
  assert.equal(body.dataset.chromeStyle, undefined);
  assert.equal(saved.get('ccode_chrome_style'), 'orca');
  window.ccodeApplyChromeStyle('classic');
  assert.equal(body.dataset.chromeStyle, 'classic');
  assert.equal(saved.get('ccode_chrome_style'), 'classic');
  window.ccodeApplyChromeStyle('invalid');
  assert.equal(body.dataset.chromeStyle, undefined);
  assert.equal(saved.get('ccode_chrome_style'), 'orca');

  // Orca palette family tagging & Geist/code font stack application
  const orcaPrefs = loadPreferences({ preset: 'Orca', font: 'geist', codeFont: 'jetbrains-mono' }, true);
  assert.equal(orcaPrefs.dataset.paletteFamily, 'orca');
  assert.match(orcaPrefs.cssText, /--ccode-font-sans:'Geist'/);
  assert.match(orcaPrefs.cssText, /--ccode-font-mono:'JetBrains Mono'/);
  const monoPrefs = loadPreferences({ preset: 'Orca Mono' }, false);
  assert.equal(monoPrefs.dataset.paletteFamily, 'orca-mono');
  const invalidCodeFont = loadPreferences({ preset: 'Orca', codeFont: 'evil-font' }, false);
  assert.deepEqual(invalidCodeFont.saved, {});
});

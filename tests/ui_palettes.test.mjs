import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const read = file => readFileSync(new URL('../src/ccode/static/' + file, import.meta.url), 'utf8');
const personalize = read('personalize.js');
const appearance = read('appearance.js');
const css = read('tokens.css');
const modernCss = read('modern-ui.css');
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
  for (const preset of ['Light / Dark','Mono','Dusk','Classic','Lagoon','Pine','Matcha','Honey','Clay','Rose','Fjord','Slate']) {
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
  for (const id of ['light','dark','linen','mint-paper','glacier','abyss','ember','inkstone']) {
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

test('Light/Dark presets, bundled Geist fonts, quiet chrome style, and grouped settings persist cleanly', () => {
  assert.match(indexHtml, /modern-ui\.css/);
  assert.match(indexHtml, /id="chromeStyleToggle"/);
  assert.match(indexHtml, /id="applyLightDarkPreset"/);
  assert.match(indexHtml, /class="settings-group-card"/);
  assert.ok(!/orca|虎鲸/i.test(indexHtml), 'UI markup should use Light/Dark naming instead of Orca');
  assert.match(modernCss, /font-family:\s*'Geist'/);
  assert.match(modernCss, /font-family:\s*'Geist Mono'/);
  assert.match(modernCss, /Geist-Variable\.woff2/);
  assert.match(modernCss, /GeistMono-Latin\.woff2/);

  // Fixed Light & Dark presets also pass WCAG AA contrast
  for (const [preset, dark] of [['Light', false], ['Dark', true]]) {
    const { vars } = loadPreferences({ preset }, dark);
    for (const bg of ['--canvas','--chrome','--field']) {
      for (const fg of ['--ink','--secondary','--link']) {
        assert.ok(contrast(vars[bg], vars[fg]) >= 4.5, `${preset} ${fg} on ${bg}`);
      }
    }
  }

  // Interface style defaults to Quiet monochrome chrome and switches cleanly to Classic
  const body = { dataset: {}, classList: { toggle() {} } };
  const saved = new Map();
  const window = { matchMedia: () => ({ matches: false, addEventListener() {} }) };
  vm.runInNewContext(appearance, {
    window,
    document: { body, querySelectorAll: () => [], addEventListener() {}, getElementById: () => null },
    localStorage: { getItem: key => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, String(value)) },
  });
  assert.equal(body.dataset.chromeStyle, undefined);
  assert.equal(saved.get('ccode_chrome_style'), 'quiet');
  window.ccodeApplyChromeStyle('classic');
  assert.equal(body.dataset.chromeStyle, 'classic');
  assert.equal(saved.get('ccode_chrome_style'), 'classic');
  window.ccodeApplyChromeStyle('invalid');
  assert.equal(body.dataset.chromeStyle, undefined);
  assert.equal(saved.get('ccode_chrome_style'), 'quiet');

  // Neutral palette family tagging & Geist/code font stack application
  const ldPrefs = loadPreferences({ preset: 'Light / Dark', font: 'geist', codeFont: 'jetbrains-mono' }, true);
  assert.equal(ldPrefs.dataset.paletteFamily, 'neutral');
  assert.match(ldPrefs.cssText, /--ccode-font-sans:'Geist'/);
  assert.match(ldPrefs.cssText, /--ccode-font-mono:'JetBrains Mono'/);
  const monoPrefs = loadPreferences({ preset: 'Mono' }, false);
  assert.equal(monoPrefs.dataset.paletteFamily, 'mono');
  const invalidCodeFont = loadPreferences({ preset: 'Light / Dark', codeFont: 'evil-font' }, false);
  assert.deepEqual(invalidCodeFont.saved, {});
});

test('redesigned app rail, persistent sidebar history, and categorized settings shell keep invariants', () => {
  const appJs = read('app.js');
  const workspaceJs = read('workspace.js');

  // Far-left rail utility dock & theme switcher
  assert.match(indexHtml, /id="irThemeToggle"/);
  assert.match(indexHtml, /class="ir-divider"/);
  assert.match(modernCss, /#iconRail \.ir-btn:is\(:hover, :focus-visible\) \.rail-label/);

  // Persistent sidebar search bar & collapsible Pinned / Recents sections
  assert.match(indexHtml, /class="ccode-brand-mark"/);
  assert.match(indexHtml, /class="ccode-brand-text">Ccode</);
  assert.ok(!/ccode-wordmark-(?:light|dark)\.png/.test(indexHtml), 'main sidebar wordmark should adapt to theme instead of static PNG');
  assert.match(indexHtml, /<div class="thread-search" id="threadSearchBox">/);
  assert.match(indexHtml, /id="pinnedFoldBtn"/);
  assert.match(indexHtml, /id="recentsFoldBtn"/);
  assert.match(workspaceJs, /function isPersistentSearch\(/);
  assert.match(appJs, /function fmtThreadTime\(/);
  assert.match(appJs, /function projectMonogram\(/);
  assert.match(appJs, /class="thread-corner"/);
  assert.match(appJs, /class="thread-sub"/);

  // Full-height Settings sidebar + breadcrumb header + grouped cards across tabs
  assert.match(indexHtml, /class="settings-sidebar"/);
  assert.match(indexHtml, /id="settingsBackBtn"/);
  assert.match(indexHtml, /class="settings-nav-group"/);
  assert.match(indexHtml, /id="settingsBreadcrumbCurrent"/);
  assert.match(indexHtml, /id="settingsModelAccountsGroup"/);
  const groupCardCount = (indexHtml.match(/class="settings-group-card/g) || []).length;
  assert.ok(groupCardCount >= 10, `expected grouped cards across all settings sections, got ${groupCardCount}`);
  assert.ok(!/orca|虎鲸/i.test(indexHtml), 'UI markup must remain brand-neutral');
  assert.ok(!/orca|虎鲸/i.test(modernCss), 'modern-ui.css must remain brand-neutral');

  // Trajectory filters & Task Studio have no legacy blue inset bars and use quiet monochrome surfaces
  const componentsCss = read('components.css');
  assert.ok(!/#traceView \.tf-btn\[aria-pressed=true\]\s*\{\s*box-shadow:\s*inset 0 -2px/.test(componentsCss), 'trajectory filter pills must not render a blue bottom underline bar');
  assert.ok(!/#taskStudio \.studio-task\[aria-current=true\][^\n]*inset 3px 0 var\(--link\)/.test(componentsCss), 'Task Studio active task row must not render a blue inset bar');
  assert.ok(!/:is\(\.csel-menu,\.model-pop,\.slash-menu,\.mention-menu,\.workspace-dialog\)[\s\S]{0,220}inset 3px 0 var\(--link\)/.test(componentsCss), 'dropdown menus must not render a blue left inset bar');
  assert.match(modernCss, /#traceView \.trace-bar \.tf-btn:is\(\.is-active, \[aria-pressed="true"\]\)/);
  assert.match(modernCss, /#taskStudio \.studio-nav button\[aria-current="page"\]/);

  // Vercel AI Elements, assistant-ui & Prompt Kit primitives + Official GitHub MCP Connector card
  assert.match(modernCss, /@keyframes ccodeAiShimmer/);
  assert.match(modernCss, /#chatScroll \.harness-thinking/);
  assert.match(modernCss, /#chatScroll \.harness-steps/);
  assert.match(modernCss, /\.gh-connector-card/);
  assert.match(modernCss, /\.gh-device-code/);
});

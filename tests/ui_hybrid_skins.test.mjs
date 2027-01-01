import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read = file => readFileSync(new URL('../src/ccode/static/' + file, import.meta.url), 'utf8');
const html = read('index.html');
const scheme = read('scheme7.js');

test('workspace keeps original navigation, all six views and composer controls', () => {
  const ids = [...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
  for (const id of [
    'irHome','irTools','navPlugins','navSkills','navBoard','irBrowser','irThemeToggle','irSettings',
    'threadList','newThreadBtn','threadArchive','wsCodeBtn','wsFindBtn','wsCompactBtn','wsExportBtn',
    'wsShortcutsBtn','terminalDrawer','browserPane','computerPanel','agentBoardView','extensionView',
    'rightbarTabs','chatScroll','chatMessages','chatUnreadPill','homeTools','settingsPanel',
    'attachBtn','composerDeep','composerSkill','composerPlugins','composerMode','composerSandboxBtn',
    'composerPermPill','cpPaletteBtn','accountQuota','composerModel','composerSteerBtn','composerStopBtn',
    'sendBtn','promptSuggestions','composerMain'
  ]) assert.equal(ids.filter(x=>x===id).length,1,id);
  assert.equal(html.match(/data-rb-tab="/g).length,6);
  assert.equal(html.match(/data-settings-section="/g).length,6);
  assert.match(read('office.js'), /dialog.id = 'officeReader'/);
  assert.match(read('studio.js'), /dialog.id = 'taskStudio'/);
  assert.ok(html.indexOf('id="promptSuggestions"') < html.indexOf('id="composerMain"'));
});

function boot(values={}) {
  const attrs = {};
  const body = {dataset:{},setAttribute:(k,v)=>attrs[k]=v};
  const document = {body,addEventListener(){},createElement(tag){return {tag,setAttribute(){},append(...nodes){this.children=nodes;}};}};
  const localStorage = {getItem:k=>values[k] ?? null,setItem:(k,v)=>values[k]=v};
  const window = {ccodeApplyChromeStyle:v=>body.dataset.chromeStyle=v};
  vm.runInNewContext(scheme,{document,window,localStorage,lang:'en',URL});
  return {attrs,window};
}

test('first paint migrates classic, validates preferences and keeps skin and layout independent', () => {
  const saved = {ccode_chrome_style:'classic'};
  assert.equal(boot(saved).attrs['data-ui-skin'],'classic');
  assert.equal(saved.ccode_ui_skin,'classic');
  for(const skin of ['hybrid','elements','editorial','precision','classic']) {
    for(const layout of ['split','sheet','inspector']) {
      const {attrs} = boot({ccode_ui_skin:skin,ccode_settings_layout:layout});
      assert.equal(attrs['data-ui-skin'],skin);
      assert.equal(attrs['data-settings-layout'],layout);
    }
  }
  const {attrs}=boot({ccode_settings_layout:'unknown',ccode_ui_skin:'toString'});
  assert.equal(attrs['data-ui-skin'],'hybrid');
  assert.equal(attrs['data-settings-layout'],'split');
  assert.equal(attrs['data-topbar-tools'],'expanded');
  assert.equal(attrs['data-prompt-suggestions'],'1');
});

test('tool parameters are plain text; absent inputs do not allocate another column', () => {
  const {window}=boot();
  const params = {};
  let paired;
  const box = {querySelector:()=>params,classList:{toggle:(k,value)=>paired=value}};
  params.dataset={};
  const render = step => window.ccodeStepDetails({},step,true,{parentElement:box},{dataset:{},hidden:false});
  render({args:{query:'<img onerror=alert(1)>',secret:'private'},command:'run --token hidden'});
  assert.ok(paired);
  assert.equal(params.innerHTML,undefined);
  assert.match(params.textContent,/<img onerror/);
  assert.doesNotMatch(params.textContent,/private|hidden/);
  render({output:'done'});
  assert.ok(!paired && params.hidden);
});

test('sources are turn-scoped, deduplicated and link to line numbers, not executable URIs', () => {
  const {window}=boot();
  let links, opened;
  window.ccodeOpenFile=(path,opts)=>opened=[path,opts.startLine,opts.endLine];
  const answer={before:bar=>{links=bar.children;}};
  const file={tool:'project_file_read',status:'completed',path:'src/main.js',start_line:3,end_line:8};
  window.ccodeTurnSources(answer,[file,file,{...file,status:'failed',path:'secret'},
    {status:'completed',sources:['javascript:alert(1)','https://example.org','https://example.org/?token=test']}]);
  assert.equal(links.length,2);
  links[0].onclick();
  assert.deepEqual(opened,['src/main.js',3,8]);
  assert.equal(links[1].href,'https://example.org/');
});

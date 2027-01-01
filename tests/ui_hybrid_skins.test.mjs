import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const read = file => readFileSync(new URL('../src/ccode/static/' + file, import.meta.url), 'utf8');
const html = read('index.html');
const dynamic = ['harness','studio','office','longform','history'].map(name => read(name + '.js')).join('\n');

const modules = [
  'wsCodeBtn',
  'conversationProject leaveWorkspace',
  'iconRail irHome irTools navPlugins navSkills navBoard irBrowser irThemeToggle irSettings',
  'sidebar wsName newThreadBtn threadSearchBox pinnedSec recentsSec browseSaved threadArchive workspaceSettings',
  'tbHome tbSidebar moreMenuBtn tbBrowser tbPanel tbTerminal tbSettings wsCodeBtn wsFindBtn wsCompactBtn wsExportBtn wsShortcutsBtn',
  'chatViewTabs traceView traceFeed',
  'terminalDrawer termQuickbar termPtyWrap termPending termInput termRunBtn termCancelBtn',
  'browserPane bpTabs bpUrlForm bpSessionBtn bpModeBtn bpCanvas bpAiCursor',
  'rightbar rightbarTabs artifactPreview toolListRight subagentsPanel computerPanel cuFloatingHud',
  'taskStudio',
  'officeReader officeOpen pdfVisualBtn fileChip composerMediaTray',
  'composerMain composerDeep composerSkill composerPlugins attachBtn composerMode composerSandboxBtn composerPermPill cpPaletteBtn accountQuota composerModel composerSteerBtn composerStopBtn followupQueue slashMenu mentionMenu composerApprovalDock memoryPill promptSuggestions',
  'extensionView agentBoardView',
  'chatRail historyPager'
];
for (const ids of modules) test('retains ' + ids.split(' ')[0] + ' module controls', () => {
  for (const id of ids.split(' ')) {
    assert.ok(html.includes('id="' + id + '"') || new RegExp('\\bid\\s*=\\s*["\\x27]' + id + '["\\x27]').test(dynamic), id);
  }
});
test('all six inspector tabs and six settings sections', () => {
  assert.equal(html.match(/data-rb-tab="/g).length,6);
  assert.equal(html.match(/data-settings-section="/g).length,6);
});

function boot(store = new Map(), classic = false) {
  const dataset = classic ? {chromeStyle:'classic'} : {};
  const elements = {};
  const context = {
    localStorage:{getItem:k => store.get(k),setItem:(k,v) => store.set(k,v)},
    document:{body:{dataset},addEventListener(){},querySelectorAll:()=>[],querySelector:()=>null,
      getElementById:id=>elements[id],createElement:()=>({children:[],append(...items){this.children.push(...items);}})},
    window:{ccodeApplyChromeStyle(value) {dataset.chromeStyle = value;}},
    setComposerValue:v=>{elements.userInput.value=v;}
  };
  vm.runInNewContext(read('scheme7.js'),context);
  return {dataset,scheme:context.window.CCodeScheme,elements};
}
test('legacy classic, new defaults, persisted skins and settings layouts', () => {
  assert.equal(boot(new Map(),true).dataset.uiSkin,'classic');
  const store = new Map();
  const {scheme,dataset} = boot(store);
  assert.equal(dataset.uiSkin,'hybrid');
  assert.equal(dataset.settingsLayout,'split');
  assert.equal(dataset.promptSuggestions,'1');
  for (const [name,values] of Object.entries({uiSkin:['elements','editorial','precision','classic','hybrid'],settingsLayout:['sheet','inspector','split'],promptSuggestions:['0','1'],topbarTools:['minimal','expanded']})) {
    for (const value of values) {
      scheme.select(name,value);
      assert.equal(boot(store).dataset[name],value);
    }
  }
});
test('example appends to the draft without submitting and untrusted source paths stay text', () => {
  const {scheme,elements} = boot();
  elements.userInput = {value:'draft',focus(){}};
  const examples = [];
  scheme.examples({append:b=>examples.push(b)});
  examples[0].onclick();
  assert.match(elements.userInput.value,/^draft\n重构/);
  const path = '<img src=x onerror=alert(1)>';
  let row;
  scheme.sources({parentNode:{},before:r=>{row=r;}},[{status:'completed',tool:'project_file_read',path}]);
  assert.equal(row.children[1].textContent,path);
  assert.equal(row.children[1].innerHTML,undefined);
});

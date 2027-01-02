// Apply saved preferences before the application shell is parsed.
(() => {
  const {body} = document;
  const byId = id => document.getElementById(id);
  const local = pair => pair[typeof lang === 'undefined' || lang === 'zh' ? 0 : 1];
  const options = {
    uiSkin: [['主界面风格','Interface'], {
      hybrid:['旗舰融合','Hybrid'], elements:['工程工作台','Elements'], editorial:['温暖人文','Editorial'],
      precision:['精密键盘流','Precision'], classic:['经典','Classic']
    }],
    settingsLayout: [['设置布局','Settings layout'], {
      split:['双栏分区','Split'], sheet:['居中面板','Sheet'], inspector:['紧凑检查器','Inspector']
    }],
    topbarTools: [['会话工具','Session tools'], {expanded:['始终展开','Expanded'], minimal:['紧凑收纳','Compact']}],
    toolCards: [['工具卡片','Tool cards'], {structured:['结构化','Structured'], compact:['精简','Compact']}],
    taskSound: [['任务完成提示音','Task completion sound'], {'1':['开启','On'], '0':['关闭','Off']}],
    promptSuggestions: [['输入建议','Suggestions'], {'1':['开启','On'], '0':['关闭','Off']}]
  };
  const key = name => 'ccode_' + name.replace(/[A-Z]/g, c => '_' + c.toLowerCase());
  for (const [name, [, choices]] of Object.entries(options)) {
    let saved;
    try { saved = localStorage.getItem(key(name)); } catch {}
    const fallback = (name === 'promptSuggestions' || name === 'taskSound') ? '1' :
      name === 'uiSkin' && body.dataset.chromeStyle === 'classic' ? 'classic' : Object.keys(choices)[0];
    body.dataset[name] = Object.hasOwn(choices, saved) ? saved : fallback;
  }
  function syncChrome() {
    const classic = body.dataset.uiSkin === 'classic';
    if (classic !== (body.dataset.chromeStyle === 'classic')) window.ccodeApplyChromeStyle(classic ? 'classic' : 'quiet');
  }
  syncChrome();

  function select(name, value) {
    if (!Object.hasOwn(options, name) || !Object.hasOwn(options[name][1], value)) return;
    body.dataset[name] = value;
    try { localStorage.setItem(key(name), value); } catch {}
    syncChrome();
    refresh();
  }
  function node(tag, cls, label) {
    const el = document.createElement(tag);
    el.className = cls;
    if (label) el.textContent = label;
    if (tag === 'button') el.type = 'button';
    return el;
  }
  function settings() {
    const host = byId('schemePreferences');
    for (const [name, [, choices]] of Object.entries(options)) {
      const row = node('div', 'scheme-row');
      row.dataset.pref = name;
      const title = node('h5', 'settings-group-title');
      title.id = 'pref-' + name;
      const group = node('div','scheme-choices');
      group.setAttribute('role','group');
      group.setAttribute('aria-labelledby',title.id);
      for (const value of Object.keys(choices)) {
        const button = node('button','scheme-choice');
        button.dataset.choice = value;
        if (name === 'uiSkin' || name === 'settingsLayout') {
          const preview = node('span','scheme-sample');
          preview.setAttribute('aria-hidden','true');
          preview.append(node('i',''),node('i',''),node('i',''));
          button.append(preview);
        }
        button.append(node('span','choice-label'));
        button.onclick = () => select(name,value);
        group.append(button);
      }
      row.append(title,group);
      host.append(row);
    }
  }
  const scenarios = [
    [['排查 GitHub Actions CI','Diagnose GitHub Actions CI'],['查看失败日志，定位回归并准备修复 PR','Trace failed jobs and prepare a fix PR']],
    [['审阅当前分支代码 Diff','Review the branch diff'],['对照变更文件，检查边界条件与单元测试','Inspect changed files, edge cases and tests']],
    [['多文件协同开发与验证','Develop across files'],['在独立 Worktree 中修改代码并运行测试套件','Work in an isolated worktree and run tests']],
    [['生成并核验 Release 发布','Prepare a release'],['对齐跨平台版本，核对 PR 日志与安装包','Check versions, PR notes and installers']]
  ];
  function suggestion(host, label, prompt, detail) {
    const button = node('button',detail ? 'scenario' : 'home-prompt-chip');
    if (detail) button.append(node('strong','',label),node('span','',detail));
    else button.textContent = label;
    button.onclick = () => {
      const input = byId('userInput');
      setComposerValue((input.value.trim() ? input.value + '\n' : '') + prompt);
      input.focus();
    };
    host.append(button);
  }
  function examples(host) {
    for (const pair of [
      ['重构代码并保留原有行为','Refactor without changing behavior'],
      ['用内置浏览器验证页面交互','Test interactions in the built-in browser'],
      ['分析 Office 文档并汇总要点','Summarize an Office document'],
      ['使用 Computer Use 演示桌面操作','Demonstrate a desktop task with Computer Use']
    ]) suggestion(host,local(pair),local(pair) + ' ');
  }
  let githubStatus, pending, folder = '';
  function github(status) {
    githubStatus = status;
    context();
  }
  function context() {
    const status = document.querySelector('.welcome-status');
    const gh = githubStatus;
    const online = gh?.authenticated && gh.mcp_connected;
    if (status) {
      status.dataset.ready = String(Boolean(folder || online));
      status.replaceChildren(node('span','',folder ? local(['已挂载工作区','Workspace']) : local(['未挂载工作区','No workspace mounted'])));
      if (folder) status.append(node('strong','',folder));
      if (gh) {
        const user = gh.authenticated && gh.user?.login ? ' @' + gh.user.login : '';
        const state = online ? local(['已连接','Connected']) + ' (' + Number(gh.mcp_tool_count || 0) + ' tools)' :
          gh.authenticated ? local(['已登录，未连接','Signed in, offline']) : local(['未登录','Signed out']);
        status.append(node('span','', '· GitHub Official MCP' + user + ' ' + state));
      }
    }
    const host = byId('promptSuggestions');
    if (!host) return;
    host.hidden = body.dataset.promptSuggestions !== '1';
    host.replaceChildren();
    if (host.hidden) return;
    const project = window.ccodeFolderPath?.();
    const pairs = [
      online ? ['排查失败 Job 日志','Inspect failed jobs'] : ['梳理任务步骤','Plan the steps'],
      project ? ['审查当前变更','Review changes'] : ['分析上传文件','Analyze attachments'],
      project ? ['运行全量 UI 回归测试','Run UI regression tests'] : ['生成测试清单','Draft a test checklist'],
      online || project ? ['核验 SHA256SUMS.txt','Verify SHA256SUMS.txt'] : ['整理为 Markdown','Format as Markdown']
    ];
    for (const pair of pairs) suggestion(host,local(pair),local(pair) + ' ');
  }
  function welcome(project) {
    folder = project;
    const grid = document.querySelector('.welcome-grid');
    for (const [title,desc] of scenarios) suggestion(grid,local(title),local(title) + ' · ' + local(desc),local(desc));
    context();
    if (!pending) {
      const previous = githubStatus;
      pending = fetch('/api/mcp/github/status').then(r => r.ok ? r.json() : null).then(data => {
        if (githubStatus === previous && typeof data?.authenticated === 'boolean') github(data);
      }).catch(() => {}).finally(() => { pending = null; });
    }
  }
  function refresh() {
    for (const row of document.querySelectorAll('#schemePreferences [data-pref]')) {
      const name = row.dataset.pref;
      const [title,choices] = options[name];
      row.querySelector('h5').textContent = local(title);
      for (const btn of row.querySelectorAll('[data-choice]')) {
        btn.querySelector('.choice-label').textContent = local(choices[btn.dataset.choice]);
        btn.setAttribute('aria-pressed',String(body.dataset[name] === btn.dataset.choice));
      }
    }
    const more = byId('moreSessionTools');
    if (more) {
      more.hidden = body.dataset.topbarTools !== 'minimal';
      more.setAttribute('aria-label',local(['更多会话工具','More session tools']));
      more.setAttribute('aria-expanded','false');
    }
    context();
  }
  function sources(answer, steps, changes) {
    if (!answer?.parentNode || answer.previousElementSibling?.classList.contains('turn-sources')) return;
    const refs = new Map();
    function file(path,startLine,endLine) {
      if (!path || typeof path !== 'string') return;
      const line = Number(startLine) || undefined;
      const label = path + (line ? '#L' + line : '');
      refs.set(label, () => window.ccodeOpenFile?.(path,{startLine:line,endLine:Number(endLine) || line}));
    }
    for (const step of steps) {
      if (step.ok === false || step.status !== 'completed') continue;
      if (/^(project_file_(read|patch|write|outline)|host_file_read|local_read)$/.test(step.tool)) file(step.path,step.start_line,step.end_line);
      if (String(step.tool).startsWith('mcp__')) {
        const pr = String(step.url || '').match(/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/pull\/(\d+)$/);
        refs.set(pr ? 'PR #' + pr[1] : step.tool, null);
      }
    }
    if (Array.isArray(changes)) for (const change of changes) file(change?.path);
    if (!refs.size) return;
    const row = node('div','turn-sources');
    row.append(node('span','',local(['引用 ' + refs.size + ' 个来源','Used ' + refs.size + ' sources'])));
    for (const [label,open] of refs) {
      const chip = node(open ? 'button' : 'span','source-chip',label);
      chip.title = label;
      if (open) chip.onclick = open;
      row.append(chip);
    }
    answer.before(row);
  }
  window.CCodeScheme = {sources,select,refresh,welcome,examples,github,context};
  document.addEventListener('DOMContentLoaded', () => {
    settings();
    refresh();
    const more = byId('moreSessionTools');
    document.addEventListener('click', e => {
      more.setAttribute('aria-expanded',String(more.contains(e.target) && more.getAttribute('aria-expanded') !== 'true'));
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && more.getAttribute('aria-expanded') === 'true') {
        more.setAttribute('aria-expanded','false');
        more.focus();
      }
    });
  });
})();

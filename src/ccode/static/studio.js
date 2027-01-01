/* Task Studio: evidence is rendered as text, never executable HTML. */
(() => {
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  // Failures are reported next to the action that caused them, with a retry.
  function clearInlineError(anchor) {
    if (anchor._inlineError) { anchor._inlineError.remove(); anchor._inlineError = null; }
  }
  function showInlineError(anchor, error, retry) {
    clearInlineError(anchor);
    if (!anchor.isConnected) return;
    const box = el('div', undefined, 'studio-inline-error');
    box.setAttribute('role', 'alert');
    box.append(el('span', '⚠', 'sie-icon'), el('span', error.message || '操作失败，请稍后重试', 'sie-text'));
    const again = el('button', '重试', 'studio-retry'); again.type = 'button';
    again.onclick = () => { box.remove(); anchor._inlineError = null; retry(); };
    box.append(again);
    anchor.after(box);
    anchor._inlineError = box;
  }
  const button = (text, action, cls) => {
    const node = el('button', text, cls);
    node.type = 'button';
    node.onclick = async () => {
      node.disabled = true;
      clearInlineError(node);
      try { await action(); }
      catch (error) {
        if (error.name !== 'AbortError') {
          notice.dataset.kind = 'error'; notice.textContent = error.message;
          showInlineError(node, error, () => node.click());
        }
      }
      finally { node.disabled = false; }
    };
    return node;
  };
  // One vocabulary for every status: same Chinese wording, color tone and icon.
  const STATUS = {
    running: {text: '执行中', tone: 'info', icon: '◐'},
    completed: {text: '执行结束', tone: 'neutral', icon: '■'},
    failed: {text: '失败', tone: 'danger', icon: '✕'},
    cancelled: {text: '已停止', tone: 'muted', icon: '□'},
    interrupted: {text: '已中断', tone: 'warn', icon: '!'},
    pending: {text: '待审阅', tone: 'warn', icon: '●'},
    accepted: {text: '已采用', tone: 'success', icon: '✓'},
    reverted: {text: '已撤销', tone: 'muted', icon: '↺'},
    mixed: {text: '部分采用', tone: 'info', icon: '◑'},
    none: {text: '无变更', tone: 'muted', icon: '–'},
    ok: {text: '成功', tone: 'success', icon: '✓'}, success: {text: '成功', tone: 'success', icon: '✓'},
    done: {text: '完成', tone: 'success', icon: '✓'}, error: {text: '出错', tone: 'danger', icon: '✕'},
    unknown: {text: '结果未知', tone: 'warn', icon: '?'}, timeout: {text: '已超时', tone: 'danger', icon: '⏱'},
    skipped: {text: '已跳过', tone: 'muted', icon: '–'}, approved: {text: '已批准', tone: 'success', icon: '✓'},
    denied: {text: '已拒绝', tone: 'danger', icon: '✕'}, started: {text: '已开始', tone: 'info', icon: '◐'},
    added: {text: '新增', tone: 'success', icon: '+'}, modified: {text: '已修改', tone: 'info', icon: '~'},
    deleted: {text: '已删除', tone: 'danger', icon: '−'}, unavailable: {text: '无法读取', tone: 'muted', icon: '?'},
  };
  const VERIFY = {
    passed: {text: '验证通过', tone: 'success', icon: '✓'},
    failed: {text: '验证未通过', tone: 'danger', icon: '✕'},
    not_verified: {text: '未验证', tone: 'muted', icon: '○'},
  };
  const statusText = value => STATUS[value]?.text || (value ? '其他状态' : '');
  function chip(value, map = STATUS) {
    const info = map[value] || {text: value ? '其他状态' : '未知', tone: 'muted', icon: '·'};
    const node = el('span', undefined, 'studio-chip');
    node.dataset.tone = info.tone;
    node.append(el('span', info.icon, 'sc-icon'), el('span', info.text, 'sc-text'));
    return node;
  }
  function diffStats(change) {
    if (change.added != null || change.removed != null) return {added: change.added || 0, removed: change.removed || 0};
    let added = 0, removed = 0;
    for (const line of String(change.diff || '').split('\n')) {
      if (line.startsWith('+++') || line.startsWith('---')) continue;
      if (line[0] === '+') added++; else if (line[0] === '-') removed++;
    }
    return {added, removed};
  }
  function statsNode({added, removed}) {
    const node = el('span', undefined, 'studio-stats');
    node.append(el('span', '+' + added, 'st-add'), el('span', '−' + removed, 'st-del'));
    return node;
  }
  function copyToClipboard(text) {
    if (typeof copyText === 'function') return copyText(text);
    return navigator.clipboard?.writeText(text);
  }
  function downloadText(text, filename) {
    const url = URL.createObjectURL(new Blob([text], {type: 'text/plain;charset=utf-8'}));
    const link = document.createElement('a'); link.href = url; link.download = filename; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  // Long output: collapsed to a one-line summary, with copy / expand / download.
  function outputBlock(text, label, filename) {
    const value = String(text || '');
    const lines = value.split('\n');
    const first = (lines.find(line => line.trim()) || '').trim();
    const block = el('details', undefined, 'studio-output');
    const summary = el('summary');
    summary.append(el('span', `${label} · ${lines.length} 行`, 'so-label'), el('span', first.slice(0, 96), 'so-preview'));
    const bar = el('div', undefined, 'so-bar');
    const pre = el('pre', value);
    const copy = el('button', '复制', 'so-btn'); copy.type = 'button';
    copy.onclick = async () => { try { await copyToClipboard(value); copy.textContent = '已复制'; } catch { copy.textContent = '复制失败'; } setTimeout(() => { copy.textContent = '复制'; }, 1200); };
    const expand = el('button', '展开全部', 'so-btn'); expand.type = 'button';
    expand.onclick = () => { const on = !block.classList.contains('is-expanded'); block.classList.toggle('is-expanded', on); expand.textContent = on ? '收起' : '展开全部'; };
    const save = el('button', '下载', 'so-btn'); save.type = 'button';
    save.onclick = () => downloadText(value, filename || 'output.txt');
    bar.append(copy, expand, save);
    block.append(summary, bar, pre);
    return block;
  }
  function diffBlock(change, task) {
    const wrap = el('div', undefined, 'studio-line-review');
    const pre = el('pre', undefined, 'studio-diff-pre');
    const canComment = task.status !== 'running' && task.conversation_id === conversationId;
    const hint = el('p', '点击行号选择一行，按住 Shift 点击选择一段。', 'studio-muted');
    const form = el('form', undefined, 'studio-line-form');
    form.hidden = true;
    const selection = el('p');
    const input = el('textarea');
    input.required = true;
    input.maxLength = 4000;
    input.placeholder = '说明希望如何修改';
    input.setAttribute('aria-label', input.placeholder);
    const draft = el('button', '加入当前会话草稿', 'studio-primary');
    draft.type = 'submit';
    form.append(selection, input, draft);
    const lines = [];
    let oldLine = null, newLine = null, anchor = null, range = [];
    const location = (rows, key) => {
      const values = rows.map(row => row[key]).filter(value => value != null);
      return values.length ? (values.length === 1 ? String(values[0]) : `${values[0]}–${values.at(-1)}`) : '—';
    };
    for (const [index, line] of String(change.diff || '').split('\n').entries()) {
      const hunk = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
      const kind = index < 2 && /^(---|\+\+\+)/.test(line) ? 'meta'
        : hunk ? 'hunk' : line[0] === '+' ? 'add' : line[0] === '-' ? 'del' : '';
      const row = el('span', undefined, 'dl' + (kind ? ' dl-' + kind : ''));
      if (hunk) {
        oldLine = Number(hunk[1]);
        newLine = Number(hunk[2]);
      } else if (oldLine !== null && [' ', '+', '-'].includes(line[0])) {
        const old = kind === 'add' ? null : oldLine++;
        const next = kind === 'del' ? null : newLine++;
        const entry = {old, next, line};
        lines.push(entry);
        if (canComment) {
          const number = el('button', `${old ?? '·'}  ${next ?? '·'}`, 'studio-line-number');
          number.type = 'button';
          number.setAttribute('aria-label', `旧版 ${old ?? '无'}，新版 ${next ?? '无'}`);
          number.setAttribute('aria-pressed', 'false');
          entry.number = number;
          number.onclick = event => {
            const index = lines.indexOf(entry);
            if (!event.shiftKey || anchor == null) anchor = index;
            range = lines.slice(Math.min(anchor, index), Math.max(anchor, index) + 1);
            const selected = new Set(range);
            for (const item of lines) item.number?.setAttribute('aria-pressed', String(selected.has(item)));
            selection.textContent = `旧版 ${location(range, 'old')} · 新版 ${location(range, 'next')}`;
            form.hidden = false;
          };
          row.append(number);
        }
      }
      row.append(document.createTextNode(line + '\n'));
      pre.append(row);
    }
    form.onsubmit = async event => {
      event.preventDefault();
      if (!input.value.trim() || !range.length || task.conversation_id !== conversationId) return;
      draft.disabled = true;
      try {
        const current = await api('/context');
        if (task.conversation_id !== conversationId || current.root !== task.root) throw Error('当前会话的工作区已变化，请切回该任务的目录后再添加反馈。');
        const context = range.slice(0, 40).map(row => row.line).join('\n').slice(0, 4000);
        const feedback = `请处理以下审阅反馈。\n任务：${task.id}\n文件：${change.path}\n旧版行：${location(range, 'old')}；新版行：${location(range, 'next')}\n选中代码：\n${context}\n修改意见：${input.value.trim()}`;
        const existing = document.getElementById('userInput').value;
        dialog.close();
        setComposerValue(existing.trim() ? existing + '\n\n' + feedback : feedback);
        document.getElementById('userInput').focus();
      } catch (error) {
        if (error.name !== 'AbortError') showInlineError(draft, error, () => form.requestSubmit());
      } finally { draft.disabled = false; }
    };
    if (canComment) wrap.append(hint);
    wrap.append(pre);
    if (canComment) wrap.append(form);
    return wrap;
  }
  function skeleton(kind) {
    const wrap = el('div', undefined, 'studio-skeleton' + (kind === 'tasks' ? ' is-grid' : ''));
    wrap.setAttribute('aria-busy', 'true'); wrap.setAttribute('aria-label', '正在加载');
    const bar = cls => el('span', undefined, 'sk ' + cls);
    if (kind === 'tasks') {
      const list = el('div', undefined, 'sk-list');
      for (let i = 0; i < 6; i++) { const row = el('div', undefined, 'sk-row'); row.append(bar('sk-line w70'), bar('sk-line w40')); list.append(row); }
      const main = el('div', undefined, 'sk-main');
      main.append(bar('sk-line w30'), bar('sk-title'), bar('sk-line w60'), bar('sk-block'), bar('sk-block short'));
      wrap.append(list, main);
    } else {
      const main = el('div', undefined, 'sk-main');
      main.append(bar('sk-title'), bar('sk-line w60'), bar('sk-block'), bar('sk-block'), bar('sk-block short'));
      wrap.append(main);
    }
    return wrap;
  }
  function errorCard(error, retry) {
    const box = el('section', undefined, 'studio-card studio-error-card');
    box.setAttribute('role', 'alert');
    box.append(el('h3', '加载失败'), el('p', error.message || '请求失败'));
    const again = el('button', '重试', 'studio-primary'); again.type = 'button'; again.onclick = retry;
    box.append(again);
    return box;
  }
  function scope() {
    const query = new URLSearchParams();
    if (typeof conversationId === 'string' && conversationId) query.set('conversation_id', conversationId);
    const root = window.ccodeFolderPath?.();
    if (root) query.set('root', root);
    return query.toString();
  }
  async function api(path, body, method) {
    const view = epoch;
    const query = scope();
    const response = await fetch('/api/studio' + path + (query ? '?' + query : ''), {
      method: method || (body ? 'POST' : 'GET'), headers: {'Content-Type': 'application/json'},
      ...(body ? {body: JSON.stringify(body)} : {})
    }).catch(error => { requireCurrentView(view); throw error; });
    const data = await response.json().catch(error => { requireCurrentView(view); throw error; });
    requireCurrentView(view);
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '请求失败');
    return data;
  }
  const labels = Object.fromEntries(Object.entries(STATUS).map(([key, value]) => [key, value.text]));
  const dialog = el('dialog', undefined, 'studio');
  dialog.id = 'taskStudio'; dialog.setAttribute('aria-labelledby', 'studioTitle');
  const header = el('header', undefined, 'studio-header');
  const brand = el('div');
  const title = el('h1', '任务工作台'); title.id = 'studioTitle';
  brand.className = 'studio-brand';
  brand.append(window.CCodeUI.symbol('tasks'), title);
  const closeWrap = el('div', undefined, 'studio-hdr-right');
  const escHint = el('kbd', 'Esc', 'studio-esc-hint');
  escHint.setAttribute('aria-hidden', 'true');
  const closeButton = button('', () => dialog.close(), 'studio-close');
  closeButton.setAttribute('aria-label', '关闭任务工作台');
  closeButton.innerHTML = window.CCodeUI.icon('close');
  closeWrap.append(escHint, closeButton);
  header.append(brand, closeWrap);
  const nav = el('nav', undefined, 'studio-nav'); nav.setAttribute('aria-label', '工作台视图');
  const notice = el('p', '', 'studio-notice'); notice.setAttribute('role', 'status');
  const content = el('div', undefined, 'studio-content');
  dialog.append(header, nav, notice, content); document.body.append(dialog);
  let taskQuery = '', taskFilter = 'all', taskScope = null, reviewOpen = false, narrowPane = 'detail';
  let tab = 'tasks', selected = null, externalTask = null, timer = null, replayTimer = null, epoch = 0;
  const views = [
    ['tasks', '执行与审阅', 'tasks'], ['memory', '项目记忆', 'layers'],
    ['eval', '评测实验室', 'activity'], ['settings', '项目设置', 'settings'],
  ];
  for (const [id, label, mark] of views) {
    const item = button(label, async () => { tab = id; externalTask = null; epoch++; stopReplay(); await render(); });
    item.dataset.view = id;
    item.insertAdjacentHTML('afterbegin', window.CCodeUI.icon(mark));
    nav.append(item);
  }
  const launch = button(lang === 'en' ? 'Task studio' : '任务工作台', async () => { dialog.showModal(); await render(); }, 'studio-launch');
  launch.dataset.i18n = 'nav_studio';
  launch.id = 'openTaskStudio'; document.querySelector('.agent-actions').prepend(launch);
  let reviewPath = null;
  window.ccodeOpenTaskReview = async (taskId, path = null) => {
    reviewOpen = !!taskId;
    narrowPane = 'detail';
    reviewPath = path;
    tab = 'tasks';
    if (taskId) { selected = externalTask = taskId; taskQuery = ''; taskFilter = 'all'; }
    if (!dialog.open) dialog.showModal();
    try { await render(); }
    catch (error) { if (error.name !== 'AbortError') throw error; }
  };
  function requireCurrentView(view) {
    if (view !== epoch || !dialog.open) {
      const error = Error('View changed'); error.name = 'AbortError'; throw error;
    }
  }
  const stamp = time => new Date(time * 1000).toLocaleString();
  function stopReplay() { clearInterval(replayTimer); replayTimer = null; }
  function card(heading, text) {
    const node = el('section', undefined, 'studio-card');
    node.append(el('h3', heading), el('p', text)); return node;
  }
  async function render() {
    notice.textContent = ''; delete notice.dataset.kind; clearTimeout(timer);
    nav.querySelectorAll('button').forEach(node => node.setAttribute('aria-current', node.dataset.view === tab ? 'page' : 'false'));
    const current = tab;
    if (!(current === 'tasks' && content.querySelector('.studio-grid'))) content.replaceChildren(skeleton(current));
    try {
      if (current === 'tasks') await tasks();
      else if (current === 'memory') await memories();
      else if (current === 'eval') await evaluations();
      else await settings();
    } catch (error) {
      if (error.name === 'AbortError') throw error;
      if (tab !== current) return;
      notice.dataset.kind = 'error'; notice.textContent = error.message;
      content.replaceChildren(errorCard(error, () => render().catch(() => {})));
    }
  }
  async function projectApi(path, cid, body) {
    const view = epoch;
    const response = await fetch('/api/project' + path + '?conversation_id=' + encodeURIComponent(cid),
      body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({...body, conversation_id: cid})} : {}).catch(error => { requireCurrentView(view); throw error; });
    const data = await response.json().catch(error => { requireCurrentView(view); throw error; });
    requireCurrentView(view);
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '工作区请求失败');
    return data;
  }
  async function settings() {
    const cid = ensureConversationId();
    const myEpoch = ++epoch;
    const [logs, validation, workspaceList] = await Promise.all([api('/logs'), api('/validation'), projectApi('/workspaces', cid)]);
    if (myEpoch !== epoch) return;
    content.replaceChildren();
    const wrap = el('div', undefined, 'studio-page'); content.append(wrap);
    const mb = n => (n / 1048576).toFixed(1) + ' MiB';
    const panel = card('工具日志', `${logs.files} 条 · ${mb(logs.bytes)} / ${mb(logs.max_bytes)} · 保留 ${logs.retention_days} 天 · 单条上限 ${mb(logs.per_log_bytes)}`);
    panel.append(button('清理过期及超额日志', async () => { const result = await api('/logs/cleanup', {}); await settings(); notice.dataset.kind = 'success'; notice.textContent = `已清理 ${result.removed} 条日志`; }));
    wrap.append(panel);
    const config = card('项目验证命令', '每条命令会通过现有终端策略执行。类型可选 syntax、test、build、lint、custom；空数组表示不自动验证。');
    config.append(el('small', validation.root));
    const editor = el('textarea'); editor.rows = 16; editor.style.width = '100%';
    editor.setAttribute('aria-label', '项目验证配置 JSON');
    editor.value = JSON.stringify(validation.config || {commands: validation.plan.map(c => ({name: c.name, kind: c.kind,
      command: c.command.replace(/^cd (?:'[^']*'|[^ ]+) && /, ''), timeout: c.timeout}))}, null, 2);
    config.append(editor, button('保存验证配置', async () => {
      const value = JSON.parse(editor.value);
      await api('/validation', {conversation_id: cid, root: validation.root, commands: value.commands});
      notice.dataset.kind = 'success'; notice.textContent = '已保存到当前项目 .ccode/validation.json';
    }));
    config.append(button('恢复自动验证', async () => {
      if (!confirm('删除此项目的自定义验证配置，恢复自动识别测试和构建命令？')) return;
      const response = await fetch('/api/studio/validation?' + new URLSearchParams({conversation_id: cid, root: validation.root}), {method: 'DELETE'});
      const result = await response.json();
      if (!response.ok) throw Error(result.detail || '恢复失败');
      await settings(); notice.dataset.kind = 'success'; notice.textContent = '已恢复自动识别验证命令';
    }));
    wrap.append(config);
    const worktrees = card('隔离工作区', workspaceList.source);
    if (!workspaceList.workspaces.length) worktrees.append(el('p', '当前项目没有隔离工作区。'));
    for (const item of workspaceList.workspaces) {
      const row = el('div'); row.append(el('strong', item.branch), el('p', item.root),
        el('small', item.status === 'applied' ? '已合入原项目' : '尚未合入'));
      if (item.status === 'applied' && item.applied_sha256) row.append(button('清理已合入目录', async () => {
        if (!confirm('清理这个已合入的隔离目录？将检查合入后是否存在新修改或忽略文件，Git 分支会保留。')) return;
        await projectApi('/isolation/cleanup', cid, {root: item.root});
        await settings(); notice.dataset.kind = 'success'; notice.textContent = '已清理隔离目录，Git 分支保留';
      }));
      worktrees.append(row);
    }
    wrap.append(worktrees);
  }
  function verificationPanel(task) {
    const value = typeof task.verification === 'object' && task.verification ? task.verification : {status: 'not_verified', checks: []};
    const panel = el('section', undefined, 'studio-card studio-verify-card');
    panel.dataset.verification = value.status;
    const head = el('div', undefined, 'studio-verify-head');
    head.append(el('h3', '验证状态'), chip(value.status, VERIFY));
    panel.append(head, el('p', value.reason || '请查看实际命令、退出状态和输出。'));
    if (value.repair_attempts) panel.append(el('small', `自动修复轮数：${value.repair_attempts}`));
    const kindMap = {syntax:'语法检查',test:'测试',build:'构建',lint:'代码检查',custom:'自定义检查'};
    for (const check of value.checks || []) {
      const exitLabel = check.exit_code == null ? '退出码未知' : `退出码 ${check.exit_code}`;
      panel.append(outputBlock(check.output || '无输出', `${kindMap[check.kind] || '检查'} · ${check.command} · ${exitLabel}`, `check-${check.kind || 'log'}.txt`));
    }
    return panel;
  }
  function taskInteractionActive() {
    const focused = document.activeElement;
    const selection = window.getSelection();
    const reading = selection && !selection.isCollapsed && content.contains(selection.anchorNode) &&
      selection.anchorNode?.parentElement?.closest('.studio-detail,.studio-review');
    return (dialog.contains(focused) && focused.matches('input,textarea,select')) || !!reading;
  }
  function scheduleTaskRefresh() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (!dialog.open || tab !== 'tasks' || replayTimer) return;
      if (taskInteractionActive()) {
        scheduleTaskRefresh(); return;
      }
      tasks(true).catch(error => { if (error.name !== 'AbortError') notice.textContent = error.message; });
    }, 1500);
  }
  function taskReadingState() {
    const details = new Map();
    content.querySelectorAll('details').forEach(node => {
      const key = node.querySelector('summary')?.textContent || '';
      if (!details.has(key)) details.set(key, []);
      details.get(key).push({open: node.open, scroll: node.querySelector('pre')?.scrollTop || 0});
    });
    return {details, scrolls: [dialog, content, ...content.querySelectorAll('.studio-list,.studio-detail,.studio-review')].map(node => [node.className, node.scrollTop])};
  }
  function restoreTaskReading(state) {
    const counts = new Map();
    content.querySelectorAll('details').forEach(node => {
      const key = node.querySelector('summary')?.textContent || '';
      const index = counts.get(key) || 0; counts.set(key, index + 1);
      const saved = state.details.get(key)?.[index];
      if (saved) { node.open = saved.open; const output = node.querySelector('pre'); if (output) output.scrollTop = saved.scroll; }
    });
    for (const [className, top] of state.scrolls) {
      const node = [dialog, content, ...content.querySelectorAll('.studio-list,.studio-detail,.studio-review')].find(node => node.className === className);
      if (node) node.scrollTop = top;
    }
  }
  async function tasks(preserveReading = false) {
    const myEpoch = ++epoch;
    const data = await api('/tasks');
    if (myEpoch !== epoch) return;
    if (externalTask && !data.tasks.some(task => task.id === externalTask)) {
      const evidence = await api('/tasks/' + externalTask);
      if (myEpoch !== epoch) return;
      data.tasks.unshift(evidence);
    }
    if (data.tasks.length && (!selected || !data.tasks.some(task => task.id === selected))) selected = data.tasks[0].id;
    const task = data.tasks.length ? await api('/tasks/' + selected) : null;
    if (myEpoch !== epoch) return;
    if (preserveReading && taskInteractionActive()) { scheduleTaskRefresh(); return; }
    const readingState = preserveReading ? taskReadingState() : null;
    content.replaceChildren();
    const grid = el('div', undefined, 'studio-grid' + (reviewOpen ? ' is-review-open' : ''));
    grid.dataset.pane = narrowPane;
    const list = el('aside', undefined, 'studio-list');
    list.append(el('h2', externalTask ? '评测证据与项目任务' : '当前项目任务'), el('small', data.root, 'studio-project-root'));
    if (externalTask) list.append(button('返回当前项目', async () => { externalTask = null; selected = null; await tasks(); }));
    const detail = el('main', undefined, 'studio-detail');
    const review = el('aside', undefined, 'studio-review');
    grid.append(list, detail, review); content.append(grid);
    if (!data.tasks.length) {
      const empty = window.CCodeUI.emptyState('tasks', '当前项目还没有任务', '在对话中提交开发任务后，可以在这里查看执行记录和文件变更。');
      empty.append(button('前往对话', () => {
        dialog.close();
        window.CCodeWorkspace.show('chat');
        document.querySelector('#chatViewTabs [data-chat-subview="chat"]')?.click();
        document.getElementById('userInput')?.focus();
      }, 'studio-primary'));
      grid.classList.add('is-empty');
      detail.append(empty);
      return;
    }
    if (!selected || !data.tasks.some(task => task.id === selected)) selected = data.tasks[0].id;
    if (taskScope !== data.root) { taskQuery = ''; taskFilter = 'all'; taskScope = data.root; }
    const controls = el('div', undefined, 'studio-task-controls');
    const search = el('input'); search.type = 'search'; search.placeholder = '搜索标题、模型或任务编号';
    search.setAttribute('aria-label', '搜索任务'); search.value = taskQuery;
    const filter = el('select'); filter.setAttribute('aria-label', '筛选任务状态');
    for (const [value, text] of [['all','全部任务'], ['running','执行中'], ['recoverable','可继续'], ['pending','待审阅变更'], ['failed','失败']]) {
      const option = el('option', text); option.value = value; filter.append(option);
    }
    filter.value = taskFilter;
    const count = el('small'); count.setAttribute('role', 'status'); count.setAttribute('aria-live', 'polite');
    const rows = el('div', undefined, 'studio-task-rows');
    controls.append(search, filter, count); list.append(controls, rows);
    const renderRows = () => {
      taskQuery = search.value; taskFilter = filter.value;
      const query = taskQuery.trim().toLocaleLowerCase();
      const matches = data.tasks.filter(task => {
        const text = [task.title, task.model, task.id].join(' ').toLocaleLowerCase();
        const state = taskFilter === 'all' || taskFilter === task.status ||
          (taskFilter === 'recoverable' && ['interrupted','failed','cancelled'].includes(task.status) && !task.continued_by) ||
          (taskFilter === 'pending' && task.status !== 'running' && task.review === 'pending' && task.changes.length > 0);
        return state && (!query || text.includes(query));
      });
      count.textContent = `${matches.length} / ${data.tasks.length} 条 · 当前项目最近记录（最多 200 条）`;
      rows.replaceChildren();
      if (!matches.length) {
        rows.append(el('p', '没有匹配的任务，可修改搜索条件。', 'studio-muted'), button('清除筛选', () => {
          search.value = ''; filter.value = 'all'; renderRows(); search.focus();
        }));
      }
      for (const task of matches) {
        const row = button('', async () => { selected = task.id; narrowPane = 'detail'; stopReplay(); await tasks(); }, 'studio-task' + (task.id === selected ? ' selected' : ''));
        row.setAttribute('aria-current', task.id === selected ? 'true' : 'false');
        row.append(el('strong', task.title), el('small', `${labels[task.status] || task.status} · ${task.model}`), el('small', stamp(task.started)));
        rows.append(row);
      }
    };
    search.addEventListener('input', renderRows); filter.addEventListener('change', renderRows); renderRows();

    const mobileBar = el('div', undefined, 'studio-mobile-bar');
    mobileBar.append(button('← 任务列表', () => { narrowPane = 'list'; grid.dataset.pane = 'list'; }, 'studio-back-btn'), el('span', task.title, 'studio-mobile-title'));
    detail.append(mobileBar);

    const headRow = el('div', undefined, 'studio-detail-head');
    headRow.append(chip(task.status, STATUS), chip(task.verification?.status || 'not_verified', VERIFY), el('span', task.model, 'studio-model-tag'));
    detail.append(headRow, el('h2', task.title), el('code', task.root, 'studio-project-root'));

    const primaryBar = el('div', undefined, 'studio-actions-primary');
    const recoverable = ['interrupted', 'failed', 'cancelled'].includes(task.status) && !task.continued_by;
    const reviewLabel = task.changes.length ? `审阅变更 (${task.changes.length})` : '审阅变更';
    const toggleReviewBtn = button(reviewOpen ? '收起审阅' : reviewLabel, () => {
      reviewOpen = !reviewOpen;
      grid.classList.toggle('is-review-open', reviewOpen);
      toggleReviewBtn.textContent = reviewOpen ? '收起审阅' : reviewLabel;
    }, task.review === 'pending' && task.changes.length ? 'studio-primary' : '');
    let recoveryCard = null;
    if (recoverable) {
      primaryBar.append(button('继续任务', () => {
        recoveryCard?.scrollIntoView({behavior: 'smooth', block: 'start'});
        recoveryCard?.querySelector('button')?.click();
      }, 'studio-primary'));
    }
    primaryBar.append(toggleReviewBtn);

    const moreWrap = el('details', undefined, 'studio-actions-more');
    moreWrap.append(el('summary', '更多操作'));
    const secondaryBar = el('div', undefined, 'studio-actions-secondary');
    const feed = el('ol', undefined, 'studio-timeline');
    const addEvent = event => {
      const item = el('li');
      const evtHead = el('div', undefined, 'studio-evt-head');
      evtHead.append(el('span', `${event.seq.toString().padStart(2, '0')} · ${new Date(event.timestamp * 1000).toLocaleTimeString()}`, 'studio-eyebrow'));
      if (event.status) evtHead.append(chip(event.status, STATUS));
      if (event.exit_code != null) evtHead.append(el('span', `退出码 ${event.exit_code}`, 'studio-exit-tag'));
      item.append(evtHead, el('strong', event.summary || event.tool || labels[event.status] || event.type));
      if (event.output) {
        item.append(outputBlock(event.output, '查看输出', `step-${event.seq}.txt`));
      }
      feed.append(item);
    };
    const replay = button('▶ 回放事件', () => {
      stopReplay(); feed.replaceChildren(); let index = 0;
      replayTimer = setInterval(() => { if (index >= task.events.length) { stopReplay(); return; } addEvent(task.events[index++]); }, 450);
    });
    const showAll = button('显示全部', () => { stopReplay(); feed.replaceChildren(); task.events.forEach(addEvent); });
    secondaryBar.append(replay, showAll);
    for (const [key, label] of [['resumed_from', '查看原任务'], ['continued_by', '查看后续任务']]) {
      if (task[key]) secondaryBar.append(button(label, () => window.ccodeOpenTaskReview(task[key])));
    }
    moreWrap.append(secondaryBar);
    const actionBar = el('div', undefined, 'studio-action-bar');
    actionBar.append(primaryBar, moreWrap);
    detail.append(actionBar);

    const metrics = el('div', undefined, 'studio-metrics');
    for (const [value, label] of [[task.tool_calls ?? '—', '工具调用'], [task.duration_ms !== undefined ? (task.duration_ms / 1000).toFixed(1) + '秒' : '—', '耗时'], [task.changes.length, '变更文件']]) {
      const metric = el('div'); metric.append(el('strong', String(value)), el('small', label)); metrics.append(metric);
    }
    detail.append(metrics, verificationPanel(task));
    if (recoverable) {
      const recovery = card('从当前状态继续', '先核对原目标、操作记录与文件变化，再创建关联的新任务。');
      recoveryCard = recovery;
      let draft;
      const loadRecovery = async () => {
        notice.textContent = '';
        const existing = recovery.querySelector('textarea');
        if (existing) draft = existing.value;
        const info = await api('/tasks/' + task.id + '/recovery');
        recovery.replaceChildren(el('h3', '恢复检查点'), el('p', info.root));
        if (!info.use_tools) { recovery.append(el('p', '此任务为纯聊天，请在聊天中直接继续。')); return; }
        const goal = el('textarea'); goal.rows = 5; goal.style.width = '100%'; goal.value = draft ?? info.goal;
        goal.setAttribute('aria-label', '继续任务的目标');
        recovery.append(goal, el('p', `已记录 ${info.operation_count} 项操作，其中 ${info.uncertain_count} 项结果未知；${info.changed_count} 个文件与检查点不同。`));
        if (info.legacy_goal) recovery.append(el('p', '旧任务只保留了标题，请补全任务目标。'));
        recovery.append(el('p', `已核对 ${info.file_count} 个文本文件，跳过 ${info.skipped_count} 项。历史命令仅供参考；继续时会重新读取项目，审批需重新取得。`));
        for (const operation of info.operations) {
          recovery.append(outputBlock(operation.summary + '\n' + operation.output, `${operation.tool} · ${statusText(operation.status)}`, `recovery-${operation.tool}.txt`));
        }
        if (info.changed_files.length) recovery.append(el('pre', info.changed_files.map(file => `${statusText(file.status)} · ${file.path}`).join('\n')));
        recovery.append(button('从当前状态继续', async () => {
          if (!goal.value.trim()) throw Error('请填写任务目标');
          const pending = window.ccodeResumeTask({...info, goal: goal.value.trim()});
          dialog.close();
          try { await pending; }
          catch (error) {
            if (!dialog.open) dialog.showModal();
            throw error;
          }
        }, 'studio-primary'), button('刷新检查点', loadRecovery));
      };
      recovery.append(button('查看恢复信息', loadRecovery));
      detail.append(recovery);
    }
    if (task.isolation) detail.append(card('隔离工作区', '原项目：' + task.isolation.source + ' · 分支：' + task.isolation.branch));
    detail.append(feed);
    task.events.forEach(addEvent);
    if (task.response) detail.append(outputBlock(task.response, '最终回复', `response-${task.id}.txt`));
    renderReview(review, task, () => {
      reviewOpen = false;
      grid.classList.remove('is-review-open');
      toggleReviewBtn.textContent = reviewLabel;
    });
    clearTimeout(timer);
    if (readingState) restoreTaskReading(readingState);
    if (task.status === 'running') scheduleTaskRefresh();
  }
  function renderReview(review, task, onClose) {
    const revHead = el('div', undefined, 'studio-review-head');
    revHead.append(el('h2', '变更审阅'), chip(task.review || 'none', STATUS));
    if (onClose) revHead.append(button('收起 ×', onClose, 'studio-review-close'));
    review.append(revHead, el('p', '支持普通文件夹与 Git 项目。逐文件接受或撤销；文件有后续修改时保留修改并提示冲突。', 'studio-muted'));
    if (task.overlap) review.append(el('p', '执行期间有其他任务访问此工作区，自动撤销已禁用，请手动审阅。', 'studio-muted'));
    if (task.skipped?.length) {
      const skipped = el('details');
      skipped.append(el('summary', `${task.skipped.length} 项未纳入快照`), el('p', '依赖目录、扫描上限、大文件、二进制及敏感配置会跳过。', 'studio-muted'), el('pre', task.skipped.join('\n')));
      review.append(skipped);
    }
    if (!task.changes.length) review.append(card('暂无文本变更', '工具执行证据仍可在时间线中查看。'));
    const applyReview = async (action, paths) => {
      if (action === 'revert' && !confirm(paths ? `撤销 ${paths[0]} 的本次变更？后续修改会受到冲突保护。` : '撤销所有待审阅文件的本次变更？任一文件存在后续修改时，不会撤销任何文件。')) return;
      await api('/tasks/' + task.id + '/review', {action, ...(paths ? {paths} : {})});
      await tasks();
    };
    for (const change of task.changes) {
      const state = change.review || task.review;
      const diff = el('details', undefined, 'studio-diff'); diff.open = true;
      const sum = el('summary');
      sum.append(el('span', change.path, 'sd-path'), statsNode(diffStats(change)), chip(state, STATUS));
      diff.append(sum, change.diff ? diffBlock(change, task) : el('p', '文件权限发生变化', 'studio-muted'));
      if (change.revisions) diff.append(el('small', `已记录 ${change.revisions} 次文件写入`, 'studio-muted'));
      if (task.status !== 'running' && state === 'pending') {
        diff.append(button('接受此文件', () => applyReview('accept', [change.path])));
        if (!task.overlap) diff.append(button('撤销此文件', () => applyReview('revert', [change.path]), 'studio-danger'));
      }
      review.append(diff);
      if (reviewPath === change.path) {
        reviewPath = null;
        sum.tabIndex = 0;
        sum.focus({preventScroll: true});
        diff.scrollIntoView({block: 'nearest'});
      }
    }
    if (task.status !== 'running' && task.review === 'pending' && task.changes.length) {
      review.append(button('接受全部待审阅文件', () => applyReview('accept'), 'studio-primary'));
      if (!task.overlap) review.append(button('撤销全部待审阅文件', () => applyReview('revert'), 'studio-danger'));
    }
  }
  async function memories() {
    const myEpoch = ++epoch; const data = await api('/memories');
    if (myEpoch !== epoch) return;
    content.replaceChildren(); const wrap = el('div', undefined, 'studio-page'); content.append(wrap);
    wrap.append(el('h2', '记住约定，也保留依据'), el('p', '仅显示当前项目的记忆，并作为该项目后续任务的参考资料；来源变化后自动标记过期。', 'studio-muted'), el('code', data.root, 'studio-project-root'));
    wrap.append(button('从项目文件提取', async () => { await api('/memories/discover', {}); await memories(); }, 'studio-primary'));
    const form = el('form', undefined, 'studio-memory-form');
    const source = el('input'); source.placeholder = '来源文件，如 README.md'; source.setAttribute('aria-label', '记忆来源文件'); source.required = true;
    const text = el('textarea'); text.placeholder = '项目约定、启动方式或经验'; text.setAttribute('aria-label', '记忆内容'); text.required = true;
    const save = el('button', '保存记忆'); save.type = 'submit'; let mid = null;
    form.append(source, text, save);
    form.onsubmit = async event => {
      event.preventDefault(); save.disabled = true; clearInlineError(save);
      try { await api('/memories', {source: source.value, content: text.value, id: mid}); await memories(); }
      catch (error) {
        if (error.name !== 'AbortError') {
          notice.dataset.kind = 'error'; notice.textContent = error.message;
          showInlineError(save, error, () => form.requestSubmit());
        }
      }
      finally { save.disabled = false; }
    };
    wrap.append(form);
    if (!data.memories.length) wrap.append(card('尚无记忆', '提取 README、AGENTS 或项目配置，或手动添加带来源的约定。'));
    for (const memory of data.memories) {
      const entry = card(memory.source + (memory.stale ? ' · 已过期' : ' · 来源有效'), memory.content);
      entry.append(button('编辑', () => { mid = memory.id; source.value = memory.source; text.value = memory.content; text.focus(); }), button('删除', async () => { await api('/memories/' + memory.id, null, 'DELETE'); await memories(); }));
      wrap.append(entry);
    }
  }
  async function evaluations() {
    const myEpoch = ++epoch; const data = await api('/evaluations');
    if (myEpoch !== epoch) return;
    content.replaceChildren(); const wrap = el('div', undefined, 'studio-page'); content.append(wrap);
    wrap.append(el('h2', '用同一组任务，比较真实表现'), el('p', '基础用例与真实编程任务：修复失败测试、多文件修改、创建小项目及中文路径。编程评测在独立目录中检查实际文件与测试结果。Token 用量取决于提供方是否返回统计。', 'studio-muted'));
    wrap.append(button('使用当前模型运行评测', async () => {
      const model = typeof getModel === 'function' ? getModel() : null;
      if (!model) throw Error('请先在聊天设置中选择模型');
      await api('/evaluations', {model, provider: selectedProvider, ollama_url: getBaseUrl(), api_key: document.getElementById('apiKey').value});
      await evaluations();
    }, 'studio-primary'));
    for (const item of data.cases) wrap.append(card(item.title || item.id, item.prompt));
    for (const run of data.evaluations) {
      const entry = card(`${run.provider} / ${run.model}`, `${labels[run.status] || run.status} · ${run.passed}/${run.total} 通过 · ${run.duration_ms !== undefined ? (run.duration_ms / 1000).toFixed(1) + 's' : '执行中'}`);
      for (const result of run.results) {
        const row = el('p', `${result.passed ? '✓' : '×'} ${result.case} · ${result.duration_ms}ms`);
        if (result.task_id) row.append(button('查看证据', async () => { selected = externalTask = result.task_id; tab = 'tasks'; await render(); }));
        if (result.error) row.append(el('small', result.error));
        if (result.checks?.length) { const output = el('details'); output.append(el('summary', '验收结果'), el('pre', JSON.stringify(result.checks, null, 2))); row.append(output); }
        entry.append(row);
      }
      wrap.append(entry);
    }
    clearTimeout(timer);
    if (data.evaluations.some(run => run.status === 'running')) timer = setTimeout(() => { if (dialog.open && tab === 'eval') evaluations().catch(error => { if (error.name !== 'AbortError') notice.textContent = error.message; }); }, 2000);
  }
  dialog.addEventListener('close', () => { if (dialog.open) return; epoch++; clearTimeout(timer); stopReplay(); });
})();

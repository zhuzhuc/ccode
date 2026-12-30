// ─── Terminal drawer ───────────────────────────────────────────────────────
// Each conversation shares a session with its agent terminal tools: commands issued here
// and by the agent land in the same history, so the user can watch (and take
// over) whatever the agent is doing on the host.
let termInputBusy = false;
let termPollVersion = 0;
let termPollBusy = false;
let termApprovalsBusy = new Set();
function terminalUrl(path = '', query = '') {
  return '/api/terminal' + path + '?session_id=' + encodeURIComponent(ensureConversationId()) + (query ? '&' + query : '');
}
function resetTerminalView() {
  termPollVersion++; termPollBusy = false;
  termLastId = 0; termHist = []; termHistIdx = 0; termDraft = '';
  if ($('termInput')) $('termInput').value = '';
  if ($('termCancelBtn')) $('termCancelBtn').hidden = true;
  for (const id of ['termLog', 'termPending', 'termJobs']) if ($(id)) $(id).innerHTML = '';
  updateTermCwd('');
  if (termOpen) pollTerminal(true);
}
let termOpen = false;
let termLastId = 0;
let termTimer = null;
let termHist = [];
let termHistIdx = 0;
let termDraft = '';
let termReturnFocus = null;
let termPlaceholder = null;
let termPlatform = '';
let termCurrentShell = '';
let termRawCwd = '';

function shortCwd(p) {
  if (!p) return '~';
  const winUser = p.match(/^[A-Za-z]:[\\/]Users[\\/][^\\/]+([\\/].*)?$/i);
  if (winUser) return '~' + (winUser[1] || '');
  const home = '/Users/';
  if (p.startsWith(home)) {
    const parts = p.split('/');
    if (parts.length > 2) return '~' + p.slice(('/' + parts[1] + '/' + parts[2]).length);
  }
  return p;
}

function updateTermCwd(directory, projectRoot) {
  termRawCwd = directory;
  const label = $('termCwd');
  if (!label) return;
  const short = shortCwd(directory);
  if (label.textContent !== short) label.textContent = short;
  label.title = projectRoot && directory ? '项目：' + projectRoot + '\n当前目录：' + directory : directory || '点击复制当前目录';
  label.dataset.directory = directory;
  for (const id of ['termOpenFinderBtn', 'termOpenMacTerminalBtn']) {
    const button = $(id);
    if (button) button.disabled = !directory;
  }
}

function updateTermPromptSign() {
  const prompt = $('termPrompt');
  if (!prompt) return;
  const sign = termPlatform === 'windows' ? (termCurrentShell === 'cmd' ? 'CMD>' : 'PS>')
    : termCurrentShell === 'zsh' ? '%' : '$';
  if (prompt.textContent !== sign) prompt.textContent = sign;
}

function resolveQuickChipCmd(chip) {
  if (!chip) return '';
  if (termPlatform === 'windows') {
    const sh = $('termShell')?.value || termCurrentShell || 'powershell';
    return sh === 'cmd' ? (chip.dataset.qcmdCmd || chip.dataset.qcmd || '') : (chip.dataset.qcmd || '');
  }
  return chip.dataset.qcmdMac || chip.dataset.qcmd || '';
}

function setupTerminalResizer(drawer) {
  const handle = $('termResizer');
  if (!handle || !drawer) return;
  const saved = parseInt(localStorage.getItem('ccode_term_height') || '', 10);
  if (saved >= 160 && saved <= 640) drawer.style.height = saved + 'px';
  handle.addEventListener('mousedown', e => {
    e.preventDefault();
    const startY = e.clientY;
    const startH = drawer.getBoundingClientRect().height;
    drawer.classList.add('is-resizing');
    const onMove = ev => {
      const next = Math.max(160, Math.min(Math.floor(window.innerHeight * 0.72), startH + (startY - ev.clientY)));
      drawer.style.height = next + 'px';
    };
    const onUp = () => {
      drawer.classList.remove('is-resizing');
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      const finalH = Math.round(drawer.getBoundingClientRect().height);
      if (finalH >= 160) localStorage.setItem('ccode_term_height', String(finalH));
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
  });
}

function setupTerminal() {
  const drawer = $('terminalDrawer');
  if (!drawer) return;
  if ($('tbTerminal')) $('tbTerminal').addEventListener('click', () => toggleTerminal());
  if ($('termCloseBtn')) $('termCloseBtn').addEventListener('click', () => toggleTerminal(false));
  if ($('termRunBtn')) $('termRunBtn').addEventListener('click', runTerminalInput);
  if ($('termCancelBtn')) $('termCancelBtn').addEventListener('click', async () => {
    try { await apiJson(terminalUrl('/cancel'), {method: 'POST'}); await pollTerminal(false); }
    catch (e) { toast(e.message, 'err'); }
  });
  const input = $('termInput');
  if (input) {
    input.placeholder = t('term_placeholder');
    input.addEventListener('keydown', e => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === 'Enter') { e.preventDefault(); runTerminalInput(); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); navigateTermHist(-1); return; }
      if (e.key === 'ArrowDown') { e.preventDefault(); navigateTermHist(1); return; }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'c' && input.selectionStart === input.selectionEnd && $('termCancelBtn') && !$('termCancelBtn').hidden) {
        e.preventDefault();
        $('termCancelBtn').click();
        return;
      }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); toggleTerminal(false); }
    });
  }
  if ($('termShell')) {
    $('termShell').addEventListener('change', async e => {
      try {
        const res = await apiJson('/api/terminal/shell', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ shell: e.target.value, session_id: ensureConversationId() })
        });
        termCurrentShell = res.shell || e.target.value;
        updateTermPromptSign();
        toast('已切换控制台 Shell：' + termCurrentShell.toUpperCase(), 'inf');
      } catch (err) { toast(err.message, 'err'); }
    });
  }
  if ($('termOpenExplorerBtn')) {
    $('termOpenExplorerBtn').addEventListener('click', async () => {
      const dir = termRawCwd || '.';
      try {
        await apiJson('/api/windows/open', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target: dir, reveal: true })
        });
      } catch (err) { toast(err.message, 'err'); }
    });
  }
  if ($('termLaunchExtBtn')) {
    $('termLaunchExtBtn').addEventListener('click', async () => {
      try {
        const r = await apiJson('/api/windows/launch-terminal', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: ensureConversationId(), shell: termCurrentShell || undefined })
        });
        toast('已打开外部控制台（' + (r.launcher || 'Terminal') + '）', 'ok');
      } catch (err) { toast(err.message, 'err'); }
    });
  }
  const qbar = $('termQuickbar');
  if (qbar) {
    qbar.addEventListener('click', e => {
      const chip = e.target.closest('.term-qchip');
      if (!chip || !input) return;
      const cmd = resolveQuickChipCmd(chip);
      if (!cmd) return;
      input.value = cmd;
      runTerminalInput();
    });
  }
  setupTerminalResizer(drawer);
  if ($('termPolicy')) {
    $('termPolicy').addEventListener('change', async e => {
      try {
        await apiJson('/api/terminal/policy', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ policy: e.target.value, session_id: ensureConversationId() })
        });
        toast(t('term_policy_changed'), 'inf');
        pollTerminal(false);
        globalThis.ccodeRefreshPermissions?.(typeof conversationId === 'string' ? conversationId : '');
      } catch (err) { toast(err.message, 'err'); await pollTerminal(false); }
    });
  }
  if ($('termClearBtn')) $('termClearBtn').addEventListener('click', () => { if ($('termLog')) $('termLog').innerHTML = ''; });
  if ($('termCwd')) $('termCwd').addEventListener('click', async () => { await copyText(termRawCwd || $('termCwd').textContent); toast(t('copied'), 'ok'); });
  if ($('termToolsBtn')) $('termToolsBtn').addEventListener('click', showTerminalTools);
  const body = $('termBody');
  if (body) {
    body.addEventListener('click', async e => {
      const allow = e.target.closest('[data-approve]');
      const deny = e.target.closest('[data-approve-deny]');
      const stop = e.target.closest('[data-job-stop]');
      if (allow) { await approveTerminal(parseInt(allow.dataset.approve, 10), true); return; }
      if (deny) { await approveTerminal(parseInt(deny.dataset.approveDeny, 10), false); return; }
      if (stop) {
        try { await apiJson(terminalUrl('/jobs/' + encodeURIComponent(stop.dataset.jobStop) + '/stop'), { method: 'POST' }); await pollTerminal(false); }
        catch (err) { toast(err.message, 'err'); }
      }
    });
  }
  ensureTermPolling();
  if ($('termLog') && !$('termLog').children.length) {
    $('termLog').innerHTML = '<div class="term-hint">' + esc(t('term_empty')) + '</div>';
  }
}

let termVisBound = false;
function nextTermPollDelay() {
  if (typeof document !== 'undefined' && document.hidden) return 0;
  const busy = (typeof isChatBusy === 'function' && isChatBusy()) || (typeof activeRunId !== 'undefined' && !!activeRunId);
  return (termOpen || busy) ? 1200 : 5000;
}

function scheduleTermPoll(immediate = false) {
  if (termTimer) { clearTimeout(termTimer); termTimer = null; }
  const delay = immediate ? 0 : nextTermPollDelay();
  if (!immediate && delay === 0) return; // Paused while window/tab is hidden
  termTimer = setTimeout(async () => {
    termTimer = null;
    if (typeof document === 'undefined' || !document.hidden) {
      await pollTerminal(false);
    }
    scheduleTermPoll(false);
  }, delay);
}

function ensureTermPolling() {
  // Adaptive polling: fast (1.2s) when drawer open or agent active, relaxed (5s) when idle,
  // and completely paused while the window is hidden/minimized.
  if (!termVisBound && typeof document !== 'undefined') {
    termVisBound = true;
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) scheduleTermPoll(true);
      else if (termTimer) { clearTimeout(termTimer); termTimer = null; }
    });
  }
  if (!termTimer) scheduleTermPoll(false);
}

function toggleTerminal(force) {
  const drawer = $('terminalDrawer');
  if (!drawer) return;
  const next = typeof force === 'boolean' ? force : drawer.hidden;
  if (next === !drawer.hidden) return;
  const hadFocus = drawer.contains(document.activeElement);
  if (next) termReturnFocus = document.activeElement;
  drawer.hidden = !next;
  termOpen = next;
  requestAnimationFrame(positionChatRail);
  const btn = $('tbTerminal');
  if (btn) {
    btn.classList.toggle('on', next);
    btn.setAttribute('aria-pressed', String(next));
    btn.classList.remove('has-new');
  }
  if (next) {
    ensureConversationId();
    window.ccodeSyncTerminalPane?.(true);
    const input = $('termInput');
    input?.focus({preventScroll: true});
    pollTerminal(true);
  } else {
    window.ccodeSyncTerminalPane?.(false);
    if (hadFocus) {
      const previous = termReturnFocus?.isConnected && termReturnFocus.getClientRects().length ? termReturnFocus : $('userInput');
      previous?.focus({preventScroll: true});
    }
    termReturnFocus = null;
  }
  ensureTermPolling();
}

async function pollTerminal(reset) {
  if (!conversationId || (termPollBusy && !reset)) return;
  const version = ++termPollVersion;
  const cid = conversationId;
  termPollBusy = true;
  try {
    const r = await fetch(terminalUrl('', 'since=' + (reset ? 0 : termLastId)));
    if (!r.ok) return;
    const d = await r.json();
    if (version !== termPollVersion || cid !== conversationId) return;
    // Drawer closed: just track state and flag new activity on the ⌘J button.
    const drawer = $('terminalDrawer');
    if (!drawer || drawer.hidden) {
      if ((d.entries || []).length) {
        const btn = $('tbTerminal');
        if (btn) btn.classList.add('has-new');
      }
      if (d.last_id) termLastId = Math.max(termLastId, d.last_id);
      return;
    }
    const log = $('termLog');
    const body = $('termBody');
    const newEntries = (d.entries || []).filter(e => reset || e.id > termLastId);
    const changed = [];
    for (const e of d.recent || []) {
      if (!log || reset) break;
      const row = log.querySelector('[data-term-id="' + e.id + '"]');
      if (row && row.dataset.status !== e.status) changed.push([row, e]);
    }
    const follow = reset || ((newEntries.length || changed.length) && body &&
      body.scrollHeight - body.scrollTop - body.clientHeight < 48);
    if (reset) {
      termLastId = 0;
      if (log) log.innerHTML = '';
    }
    if (log) {
      if (newEntries.length) log.append(...newEntries.map(renderTermEntry));
      // Rows first seen as "pending" change status later; re-render in place so
      // the panel never shows a stale 待确认 chip.
      for (const [row, entry] of changed) row.replaceWith(renderTermEntry(entry));
      if (newEntries.length) log.querySelector('.term-hint')?.remove();
    }
    if (d.last_id) termLastId = Math.max(termLastId, d.last_id);
    if ($('termCancelBtn')) $('termCancelBtn').hidden = !d.running;
    renderTermJobs(d.jobs || []);
    renderTermPending(d.pending || []);
    updateTermCwd(d.cwd || '', d.project_root);
    if (d.platform) {
      termPlatform = d.platform;
      const isWin = d.platform === 'windows';
      const isMac = d.platform === 'darwin';
      const isDesktop = isWin || isMac;
      const isMacNative = document.documentElement.classList.contains('mac-client');
      if ($('termShellWrap')) $('termShellWrap').hidden = !(isDesktop && Array.isArray(d.shells) && d.shells.length > 0);
      if ($('termQuickbar')) $('termQuickbar').hidden = !isDesktop;
      if ($('termPtyToggle')) $('termPtyToggle').hidden = !(d.pty || isDesktop);
      drawer.querySelectorAll('.term-win-only').forEach(el => {
        el.hidden = isWin ? false : (isMac && !isMacNative ? false : true);
      });
      if (isMac && $('termOpenExplorerBtn')) $('termOpenExplorerBtn').textContent = 'Finder';
      if ($('termShell') && Array.isArray(d.shells) && d.shells.length) {
        const sel = $('termShell');
        Array.from(sel.options).forEach(opt => {
          const allowed = d.shells.includes(opt.value);
          opt.hidden = !allowed;
          opt.disabled = !allowed;
        });
        if (d.shell && d.shells.includes(d.shell)) { sel.value = d.shell; termCurrentShell = d.shell; }
      }
      updateTermPromptSign();
    }
    if ($('termPolicy') && d.policy) $('termPolicy').value = d.policy;
    if (body && follow) body.scrollTop = body.scrollHeight;
    if (reset && !(d.entries || []).length && log) {
      log.innerHTML = '<div class="term-hint">' + esc(t('term_empty')) + '</div>';
    }
  } catch (e) { /* retry on the next poll */ }
  finally { if (version === termPollVersion) termPollBusy = false; }
}

function renderTermEntry(e) {
  const div = document.createElement('div');
  div.className = 'term-entry is-' + (e.status || 'ok');
  div.dataset.termId = String(e.id);
  div.dataset.status = String(e.status || 'ok');
  let badge;
  if (e.status === 'pending') badge = '<span class="term-badge warn">' + esc(t('term_pending')) + '</span>';
  else if (e.status === 'denied') badge = '<span class="term-badge err">' + esc(t('term_denied')) + '</span>';
  else if (e.status === 'cancelled') badge = '<span class="term-badge">' + esc(t('status_cancelled')) + '</span>';
  else if (e.status === 'timeout') badge = '<span class="term-badge warn">' + esc(t('term_timeout')) + '</span>';
  else if (e.status === 'running') badge = '<span class="term-badge">' + esc(t('term_running')) + '</span>';
  else badge = '<span class="term-code' + (e.exit_code === 0 ? '' : ' bad') + '">exit ' + (e.exit_code == null ? '—' : e.exit_code) + '</span>';
  const src = e.source === 'user' ? t('term_badge_user') : e.source === 'agent-approved' ? t('term_badge_approved') : t('term_badge_agent');
  const dur = e.duration_ms ? ' · ' + (e.duration_ms < 1000 ? e.duration_ms + 'ms' : (e.duration_ms / 1000).toFixed(1) + 's') : '';
  const sign = termPlatform === 'windows' ? (termCurrentShell === 'cmd' ? 'CMD>' : 'PS>') : '$';
  div.innerHTML =
    '<div class="term-cmd">' +
      '<span class="term-src ' + esc(e.source || 'agent') + '">' + esc(src) + '</span>' +
      '<span class="term-sign" aria-hidden="true">' + esc(sign) + '</span>' +
      '<code class="term-cmd-text" title="点击复制命令">' + esc(e.command) + '</code>' +
      '<span class="term-time">' + esc(dur) + '</span>' + badge +
      (e.output ? '<button type="button" class="term-copy-out" title="复制输出">复制</button>' : '') +
    '</div>' +
    (e.output ? '<pre class="term-out">' + esc(e.output) + '</pre>' : '');
  const code = div.querySelector('.term-cmd-text');
  if (code) code.addEventListener('click', async () => { await copyText(e.command); toast(t('copied'), 'ok'); });
  const copyOut = div.querySelector('.term-copy-out');
  if (copyOut) copyOut.addEventListener('click', async () => { await copyText(e.output || ''); toast(t('copied'), 'ok'); });
  return div;
}

// Cache against the rendered node so clearing a session also invalidates the cache.
const pendingCardMarkup = new WeakMap();
const trackedTermPendingIds = new Set();
function renderTermPending(list, host = $('termPending')) {
  const curIds = new Set((Array.isArray(list) ? list : []).map(p => String(p.id)));
  for (const id of [...trackedTermPendingIds]) {
    if (!curIds.has(id)) {
      trackedTermPendingIds.delete(id);
      globalThis.ccodeTrackApprovalWait?.end?.('term:' + id, 'terminal');
    }
  }
  for (const id of curIds) {
    if (!trackedTermPendingIds.has(id)) {
      trackedTermPendingIds.add(id);
      globalThis.ccodeTrackApprovalWait?.begin?.('terminal', 'term:' + id);
    }
  }
  if (!host) return;
  if (!list.length) {
    if (host.firstElementChild) host.replaceChildren();
    return;
  }
  const markup = list.map(p =>
    '<div class="term-approve">' +
      '<div class="ta-txt"><strong>' + esc(t('term_pending_title')) + '</strong>' +
      '<code>' + esc(p.command) + '</code>' +
      '<span>' + esc(p.note || '') + '</span></div>' +
      '<div class="ta-btns">' +
        '<button type="button" class="ta-ok" data-approve="' + p.id + '">' + esc(t('term_allow')) + '</button>' +
        '<button type="button" class="ta-no" data-approve-deny="' + p.id + '">' + esc(t('term_deny')) + '</button>' +
      '</div>' +
    '</div>').join('');
  if (pendingCardMarkup.get(host.firstElementChild) === markup) return;
  host.innerHTML = markup;
  pendingCardMarkup.set(host.firstElementChild, markup);
}

function renderTermJobs(jobs) {
  const host = $('termJobs');
  if (!host) return;
  if (!jobs.length) { host.innerHTML = ''; return; }
  host.innerHTML = jobs.map(j =>
    '<span class="term-job" title="' + esc(j.command) + '">' +
      '<i class="' + (j.status === 'running' ? 'live' : 'dead') + '"></i>' +
      esc(j.id) + ' · ' + esc(j.status) + ' · ' + esc(String(j.uptime_s)) + 's' +
      '<button type="button" class="term-job-stop" data-job-stop="' + esc(j.id) + '" title="停止">■</button>' +
    '</span>').join('');
}

async function runTerminalInput() {
  const input = $('termInput');
  if (!input) return;
  const cmd = input.value.trim();
  if (!cmd || termInputBusy) return;
  termInputBusy = true;
  $('termRunBtn').disabled = true;
  const submitted = input.value;
  input.value = '';
  termDraft = '';
  termHistIdx = termHist.length;
  const log = $('termLog');
  if (log) {
    const hint = log.querySelector('.term-hint');
    if (hint) hint.remove();
    if (termPlaceholder) termPlaceholder.remove();
    const runningSign = termPlatform === 'windows' ? (termCurrentShell === 'cmd' ? 'CMD>' : 'PS>') : '$';
    termPlaceholder = document.createElement('div');
    termPlaceholder.className = 'term-entry is-running';
    termPlaceholder.innerHTML = '<div class="term-cmd"><span class="term-src user">' + esc(t('term_badge_user')) + '</span>' +
      '<span class="term-sign">' + esc(runningSign) + '</span><code class="term-cmd-text">' + esc(cmd) + '</code>' +
      '<span class="term-badge">' + esc(t('term_running')) + '</span></div>';
    log.appendChild(termPlaceholder);
    const body = $('termBody');
    if (body) body.scrollTop = body.scrollHeight;
  }
  try {
    const r = await fetch('/api/terminal/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ command: cmd, session_id: ensureConversationId() })
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
    termHist.push(cmd);
    termHistIdx = termHist.length;
    await pollTerminal(false);
    if (d.status === 'pending') toast(lang === 'zh' ? '该命令需要你的确认' : 'This command needs your approval', 'inf');
  } catch (e) {
    if (!input.value) input.value = submitted;
    toast(e.message || t('connection_failed'), 'err');
  } finally {
    termInputBusy = false;
    $('termRunBtn').disabled = false;
    if (termPlaceholder) { termPlaceholder.remove(); termPlaceholder = null; }
    if (termOpen && document.activeElement === $('termRunBtn')) input.focus({preventScroll: true});
  }
}

function navigateTermHist(delta) {
  const input = $('termInput');
  if (!input || !termHist.length) return;
  if (termHistIdx === termHist.length) {
    if (delta > 0) return;
    termDraft = input.value;
  }
  termHistIdx = Math.max(0, Math.min(termHist.length, termHistIdx + delta));
  input.value = termHistIdx === termHist.length ? termDraft : termHist[termHistIdx];
}

async function approveTerminal(id, allow) {
  if (termApprovalsBusy.has(id)) return;
  termApprovalsBusy.add(id);
  const key = String(id);
  if (trackedTermPendingIds.delete(key)) {
    globalThis.ccodeTrackApprovalWait?.end?.('term:' + key, 'terminal');
  }
  try {
    const r = await fetch('/api/terminal/approve', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id, allow, session_id: ensureConversationId() })
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.ok) throw new Error(d.detail || d.result?.output || d.output || 'Command failed');
    if (allow && d.result) toast(lang === 'zh' ? '已批准并执行' : 'Approved and executed', 'ok');
    if (!allow) toast(lang === 'zh' ? '已拒绝' : 'Denied', 'inf');
    pollTerminal(false);
  } catch (e) { toast(e.message, 'err'); }
  finally { termApprovalsBusy.delete(id); await pollTerminal(false); }
}

async function showTerminalTools() {
  const log = $('termLog');
  if (!log) return;
  try {
    const r = await fetch(terminalUrl('/tools'));
    const d = await r.json();
    const div = document.createElement('div');
    div.className = 'term-entry is-tools';
    div.innerHTML = '<div class="term-cmd"><span class="term-src agent">' + esc(t('term_tools_hint')) + '</span></div>' +
      '<pre class="term-out">' + esc(d.output || '') + '</pre>';
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  } catch (e) { toast(t('connection_failed'), 'err'); }
}

// ─── Native Windows ConPTY Interactive Terminal Mode (VT100 Grid + Auto-Resize) ───
let termPtyMode = false;
let termPtyWs = null;
let termPtyVt = null;
let termPtyResizeTimer = null;
let termPtyLastSize = '';
let termPtyRefreshSearch = null;

function ensurePtyVt(cols = 100, rows = 24) {
  if (!termPtyVt && typeof window !== 'undefined' && typeof window.CcodeVtScreen === 'function') {
    termPtyVt = new window.CcodeVtScreen(cols, rows, 400);
  }
  return termPtyVt;
}

let ptyPaintPending = false;
function appendPtyOutput(raw) {
  const screen = $('termPtyScreen');
  if (!screen || !raw) return;
  const vt = ensurePtyVt();
  // Parse every packet immediately so cursor state and copy stay up to date.
  if (vt) vt.write(String(raw));
  else screen.textContent += String(raw);
  if (ptyPaintPending) return;
  ptyPaintPending = true;
  const paint = () => {
    ptyPaintPending = false;
    const follow = screen.scrollHeight - screen.clientHeight - screen.scrollTop < 48;
    termPtyVt?.renderTo(screen);
    termPtyRefreshSearch?.(true);
    if (follow) screen.scrollTop = screen.scrollHeight;
  };
  if (typeof requestAnimationFrame === 'function') requestAnimationFrame(paint);
  else paint();
}

function measurePtyGrid() {
  const screen = $('termPtyScreen');
  const body = $('termBody');
  const w = screen && screen.clientWidth > 120
    ? Math.max(320, screen.clientWidth - 22)
    : (body ? Math.max(320, body.clientWidth - 32) : 820);
  const h = screen && screen.clientHeight > 60
    ? Math.max(90, screen.clientHeight - 16)
    : (body ? Math.max(90, body.clientHeight - 56) : 200);
  const fs = parseFloat((screen && getComputedStyle(screen).fontSize) || '12.5') || 12.5;
  const chW = Math.max(6, fs * 0.6);
  const lineH = Math.max(14, fs * 1.55);
  return {
    cols: Math.max(40, Math.min(240, Math.floor(w / chW))),
    rows: Math.max(6, Math.min(80, Math.floor(h / lineH))),
  };
}

function sendPtyResize() {
  if (!termPtyMode || !termPtyWs || termPtyWs.readyState !== WebSocket.OPEN) return;
  const { cols, rows } = measurePtyGrid();
  const key = `${cols}x${rows}`;
  if (key === termPtyLastSize) return;
  termPtyLastSize = key;
  if (termPtyVt) {
    termPtyVt.resize(cols, rows);
    const screen = $('termPtyScreen');
    if (screen) termPtyVt.renderTo(screen);
  }
  termPtyWs.send(JSON.stringify({ type: 'resize', cols, rows }));
}

function disconnectPty() {
  if (termPtyWs) {
    try { termPtyWs.close(); } catch (_) {}
    termPtyWs = null;
  }
  termPtyLastSize = '';
}

function sendPtyInput(data) {
  if (termPtyWs && termPtyWs.readyState === WebSocket.OPEN) {
    termPtyWs.send(JSON.stringify({ type: 'input', data }));
  }
}

function connectPty() {
  disconnectPty();
  const screen = $('termPtyScreen');
  const { cols, rows } = measurePtyGrid();
  termPtyVt = typeof window !== 'undefined' && typeof window.CcodeVtScreen === 'function'
    ? new window.CcodeVtScreen(cols, rows, 400)
    : null;
  termPtyLastSize = `${cols}x${rows}`;
  const ptyLabel = termPlatform === 'windows' ? 'ConPTY' : 'PTY';
  if (screen) {
    appendPtyOutput(`\x1b[90m正在连接原生交互式 ${ptyLabel} 终端…\x1b[0m\r\n`);
  }
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const sid = typeof ensureConversationId === 'function' ? ensureConversationId() : '';
  const defaultShell = termPlatform === 'windows' ? 'powershell' : 'zsh';
  const sh = $('termShell')?.value || termCurrentShell || defaultShell;
  const url = `${proto}//${location.host}/ws/terminal/pty?session_id=${encodeURIComponent(sid)}&shell=${encodeURIComponent(sh)}&cols=${cols}&rows=${rows}`;
  try {
    const ws = new WebSocket(url);
    termPtyWs = ws;
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'ready') {
          if (termPtyVt) termPtyVt.reset();
          appendPtyOutput(`\x1b[32m[${ptyLabel} 已连接 · ${msg.shell} · PID ${msg.pid} · ${msg.cwd}]\x1b[0m\r\n`);
        } else if (msg.type === 'output') {
          appendPtyOutput(msg.data);
        } else if (msg.type === 'error') {
          appendPtyOutput(`\r\n\x1b[31m[${ptyLabel} 错误] ${msg.message}\x1b[0m\r\n`);
        } else if (msg.type === 'exit') {
          appendPtyOutput(`\r\n\x1b[33m[Shell 已退出，exit=${msg.code ?? 0}]\x1b[0m\r\n`);
        }
      } catch (_) {}
    };
    ws.onclose = () => {
      if (termPtyWs === ws) termPtyWs = null;
    };
  } catch (err) {
    appendPtyOutput(`\r\n\x1b[31m[连接失败] ${err.message}\x1b[0m\r\n`);
  }
}

function setTermPtyMode(enabled) {
  termPtyMode = Boolean(enabled);
  const btn = $('termPtyToggle');
  const drawer = $('terminalDrawer');
  const body = $('termBody');
  const ptyWrap = $('termPtyWrap');
  const log = $('termLog');
  const pending = $('termPending');
  const input = $('termInput');
  if (btn) {
    btn.classList.toggle('is-on', termPtyMode);
    btn.setAttribute('aria-pressed', String(termPtyMode));
  }
  if (drawer) drawer.classList.toggle('is-pty-active', termPtyMode);
  if (body) {
    body.classList.toggle('is-pty-mode', termPtyMode);
    if (termPtyMode) body.scrollTop = 0;
  }
  if (ptyWrap) ptyWrap.hidden = !termPtyMode;
  if (log) log.hidden = termPtyMode;
  if (pending) pending.hidden = termPtyMode;
  if (input) {
    const ptyLabel = termPlatform === 'windows' ? 'ConPTY' : 'PTY';
    input.placeholder = termPtyMode
      ? `${ptyLabel} 交互模式：输入后按 Enter 发送（或点击上方终端区直接按键 / Ctrl+C）`
      : '输入命令，Enter 运行（↑↓ 历史，Ctrl+C 停止）';
  }
  if (termPtyMode) {
    connectPty();
    $('termPtyScreen')?.focus();
  } else {
    disconnectPty();
  }
}

(function bindPtyUi() {
  if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
  document.addEventListener('DOMContentLoaded', () => {
    const ptyBtn = $('termPtyToggle');
    if (ptyBtn) {
      ptyBtn.addEventListener('click', () => setTermPtyMode(!termPtyMode));
    }
    const termBody = $('termBody');
    if (termBody && typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(() => {
        if (!termPtyMode) return;
        if (termPtyResizeTimer) clearTimeout(termPtyResizeTimer);
        termPtyResizeTimer = setTimeout(sendPtyResize, 120);
      }).observe(termBody);
    }
    // Route quick chips directly into interactive PTY when active
    const quickbar = $('termQuickbar');
    if (quickbar) {
      quickbar.addEventListener('click', (e) => {
        if (!termPtyMode) return;
        const chip = e.target.closest('.term-qchip');
        if (!chip) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        const cmd = resolveQuickChipCmd(chip);
        if (cmd) sendPtyInput(cmd + '\r');
      }, true);
    }
    const screen = $('termPtyScreen');
    const searchInput = $('termPtySearch');
    const matchCountEl = $('termPtyMatchCount');
    const matchPrevBtn = $('termPtyMatchPrev');
    const matchNextBtn = $('termPtyMatchNext');
    let ptyMatchIdx = -1;
    let ptyMatchTotal = 0;
    let ptyFontSize = 12.5;
    try {
      const savedFs = parseFloat(localStorage.getItem('ccode.pty.fontSize') || '');
      if (Number.isFinite(savedFs) && savedFs >= 10 && savedFs <= 18) ptyFontSize = savedFs;
    } catch (_) {}

    function applyPtyFontSize(nextSize) {
      ptyFontSize = Math.max(10, Math.min(18, Math.round(nextSize * 2) / 2));
      if (screen) screen.style.fontSize = `${ptyFontSize}px`;
      try { localStorage.setItem('ccode.pty.fontSize', String(ptyFontSize)); } catch (_) {}
      if (termPtyMode) setTimeout(sendPtyResize, 60);
    }
    if (screen) screen.style.fontSize = `${ptyFontSize}px`;

    function unwrapPtyMarks(root) {
      if (!root) return;
      root.querySelectorAll('mark.vt-match').forEach((m) => {
        const txt = document.createTextNode(m.textContent || '');
        m.replaceWith(txt);
      });
      root.normalize();
    }

    function applyPtyHighlight(q, fresh = false) {
      if (!screen) return [];
      if (termPtyVt) {
        if (!fresh) termPtyVt.renderTo(screen);
      } else {
        unwrapPtyMarks(screen);
      }
      if (!q) return [];
      const marks = [];
      const lowQ = q.toLowerCase();
      const qLen = q.length;
      const walker = document.createTreeWalker(screen, NodeFilter.SHOW_TEXT, {
        acceptNode(node) {
          if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_SKIP;
          if (node.parentElement?.classList.contains('vt-cursor')) return NodeFilter.FILTER_REJECT;
          return NodeFilter.FILTER_ACCEPT;
        },
      });
      const textNodes = [];
      let n;
      while ((n = walker.nextNode())) textNodes.push(n);
      for (const node of textNodes) {
        const val = node.nodeValue || '';
        const low = val.toLowerCase();
        let pos = low.indexOf(lowQ);
        if (pos === -1) continue;
        const frag = document.createDocumentFragment();
        let cursor = 0;
        while (pos !== -1) {
          if (pos > cursor) frag.appendChild(document.createTextNode(val.slice(cursor, pos)));
          const mark = document.createElement('mark');
          mark.className = 'vt-match';
          mark.textContent = val.slice(pos, pos + qLen);
          frag.appendChild(mark);
          marks.push(mark);
          cursor = pos + qLen;
          pos = low.indexOf(lowQ, cursor);
        }
        if (cursor < val.length) frag.appendChild(document.createTextNode(val.slice(cursor)));
        node.parentNode?.replaceChild(frag, node);
      }
      return marks;
    }

    function focusPtyMatch(marks, preserveScroll) {
      marks.forEach((m, i) => m.classList.toggle('is-active', i === ptyMatchIdx));
      if (!preserveScroll && marks[ptyMatchIdx]) {
        marks[ptyMatchIdx].scrollIntoView({ block: 'nearest', inline: 'nearest' });
      }
    }

    function updatePtySearch(fromOutput = false) {
      if (!searchInput || !matchCountEl) return;
      const q = (searchInput.value || '').trim();
      if (!q) {
        ptyMatchIdx = -1;
        ptyMatchTotal = 0;
        matchCountEl.textContent = '';
        if (matchPrevBtn) matchPrevBtn.hidden = true;
        if (matchNextBtn) matchNextBtn.hidden = true;
        if (!fromOutput) applyPtyHighlight('');
        return;
      }
      const marks = applyPtyHighlight(q, fromOutput);
      ptyMatchTotal = marks.length;
      if (ptyMatchTotal === 0) {
        ptyMatchIdx = -1;
        matchCountEl.textContent = '无匹配';
        if (matchPrevBtn) matchPrevBtn.hidden = true;
        if (matchNextBtn) matchNextBtn.hidden = true;
        return;
      }
      if (ptyMatchIdx < 0 || ptyMatchIdx >= ptyMatchTotal) {
        ptyMatchIdx = ptyMatchTotal - 1;
      }
      matchCountEl.textContent = `${ptyMatchIdx + 1}/${ptyMatchTotal} 处匹配`;
      if (matchPrevBtn) matchPrevBtn.hidden = ptyMatchTotal <= 1;
      if (matchNextBtn) matchNextBtn.hidden = ptyMatchTotal <= 1;
      focusPtyMatch(marks, fromOutput);
    }

    function stepPtyMatch(delta) {
      if (!screen || ptyMatchTotal <= 0) return;
      const marks = Array.from(screen.querySelectorAll('mark.vt-match'));
      if (!marks.length) return;
      ptyMatchIdx = (ptyMatchIdx + delta + marks.length) % marks.length;
      if (matchCountEl) matchCountEl.textContent = `${ptyMatchIdx + 1}/${marks.length} 处匹配`;
      focusPtyMatch(marks, false);
    }

    termPtyRefreshSearch = (fromOutput) => {
      if (searchInput && searchInput.value.trim()) updatePtySearch(Boolean(fromOutput));
    };

    async function copyPtyText(onlySelection) {
      const sel = window.getSelection?.()?.toString() || '';
      const text = sel || (onlySelection ? '' : (termPtyVt ? termPtyVt.getLines().join('\n') : (screen?.textContent || '')));
      if (!text) return false;
      try {
        await navigator.clipboard.writeText(text);
        if (typeof toast === 'function') toast(sel ? '已复制终端选中文本' : '已复制终端输出', 'ok');
        return true;
      } catch (_) {
        return false;
      }
    }

    if (searchInput) {
      searchInput.addEventListener('input', () => {
        ptyMatchIdx = -1;
        updatePtySearch(false);
      });
      searchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          stepPtyMatch(e.shiftKey ? -1 : 1);
          return;
        }
        if (e.key === 'Escape') {
          searchInput.value = '';
          updatePtySearch(false);
          screen?.focus();
        }
      });
    }
    matchPrevBtn?.addEventListener('click', () => stepPtyMatch(-1));
    matchNextBtn?.addEventListener('click', () => stepPtyMatch(1));
    $('termPtyCopyBtn')?.addEventListener('click', () => copyPtyText(false));
    $('termPtySigintBtn')?.addEventListener('click', () => {
      if (termPtyMode) sendPtyInput('\x03');
      screen?.focus();
    });
    $('termPtyFontDown')?.addEventListener('click', () => applyPtyFontSize(ptyFontSize - 1));
    $('termPtyFontUp')?.addEventListener('click', () => applyPtyFontSize(ptyFontSize + 1));

    if (screen) {
      screen.addEventListener('keydown', (e) => {
        if (!termPtyMode) return;
        const low = e.key.toLowerCase();
        if ((e.ctrlKey || e.metaKey) && !e.shiftKey && low === 'f') {
          e.preventDefault();
          searchInput?.focus();
          searchInput?.select();
          return;
        }
        if ((e.ctrlKey && e.shiftKey && low === 'c') || (e.metaKey && !e.shiftKey && low === 'c')) {
          const sel = window.getSelection?.()?.toString();
          if (sel || e.ctrlKey) {
            e.preventDefault();
            copyPtyText(true);
            return;
          }
        }
        if (e.ctrlKey && !e.shiftKey && low === 'c') {
          const sel = window.getSelection?.()?.toString();
          if (sel) {
            e.preventDefault();
            copyPtyText(true);
            return;
          }
          e.preventDefault();
          sendPtyInput('\x03');
          return;
        }
        if ((e.ctrlKey || e.metaKey) && low === 'v') return;
        if (e.ctrlKey && !e.shiftKey && !e.altKey) {
          const ctrlMap = { l: '\x0c', d: '\x04', z: '\x1a', a: '\x01', e: '\x05', u: '\x15', w: '\x17' };
          if (ctrlMap[low]) {
            e.preventDefault();
            sendPtyInput(ctrlMap[low]);
            return;
          }
        }
        e.preventDefault();
        if (e.key === 'Enter') sendPtyInput('\r');
        else if (e.key === 'Backspace') sendPtyInput('\x7f');
        else if (e.key === 'Tab') sendPtyInput('\t');
        else if (e.key === 'ArrowUp') sendPtyInput('\x1b[A');
        else if (e.key === 'ArrowDown') sendPtyInput('\x1b[B');
        else if (e.key === 'ArrowRight') sendPtyInput('\x1b[C');
        else if (e.key === 'ArrowLeft') sendPtyInput('\x1b[D');
        else if (e.key === 'Home') sendPtyInput('\x1b[H');
        else if (e.key === 'End') sendPtyInput('\x1b[F');
        else if (e.key === 'Delete') sendPtyInput('\x1b[3~');
        else if (e.key === 'PageUp') sendPtyInput('\x1b[5~');
        else if (e.key === 'PageDown') sendPtyInput('\x1b[6~');
        else if (e.key === 'Escape') sendPtyInput('\x1b');
        else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) sendPtyInput(e.key);
      });
      screen.addEventListener('paste', (e) => {
        if (!termPtyMode) return;
        e.preventDefault();
        const txt = (e.clipboardData?.getData('text') || '').replace(/\r?\n/g, '\r');
        if (txt) sendPtyInput(txt);
      });
      // Windows Terminal ergonomics: right-click copies active selection or pastes clipboard
      screen.addEventListener('contextmenu', async (e) => {
        if (!termPtyMode) return;
        e.preventDefault();
        const sel = window.getSelection?.()?.toString();
        if (sel) {
          await copyPtyText(true);
          window.getSelection?.()?.removeAllRanges();
        } else if (navigator.clipboard?.readText) {
          try {
            const clip = (await navigator.clipboard.readText()) || '';
            if (clip) sendPtyInput(clip.replace(/\r?\n/g, '\r'));
          } catch (_) {}
        }
      });
    }
    const termInput = $('termInput');
    if (termInput) {
      termInput.addEventListener('keydown', (e) => {
        if (!termPtyMode) return;
        if (e.key === 'Enter') {
          e.preventDefault();
          e.stopImmediatePropagation();
          sendPtyInput(termInput.value + '\r');
          termInput.value = '';
        } else if (e.ctrlKey && e.key.toLowerCase() === 'c') {
          e.preventDefault();
          e.stopImmediatePropagation();
          sendPtyInput('\x03');
        }
      }, true);
    }
    const runBtn = $('termRunBtn');
    if (runBtn) {
      runBtn.addEventListener('click', (e) => {
        if (!termPtyMode) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        const inp = $('termInput');
        if (inp) {
          sendPtyInput(inp.value + '\r');
          inp.value = '';
        }
      }, true);
    }
    const clearBtn = $('termClearBtn');
    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        if (!termPtyMode) return;
        if (termPtyVt) {
          termPtyVt.reset();
          if (screen) termPtyVt.renderTo(screen);
        } else if (screen) {
          screen.textContent = '';
        }
      });
    }
    const shellSel = $('termShell');
    if (shellSel) {
      shellSel.addEventListener('change', () => {
        if (termPtyMode) setTimeout(connectPty, 120);
      });
    }
    const closeBtn = $('termCloseBtn');
    if (closeBtn) {
      closeBtn.addEventListener('click', () => {
        if (termPtyMode) setTermPtyMode(false);
      });
    }
  }, { once: true });
})();

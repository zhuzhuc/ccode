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
  if ($('termCwd')) $('termCwd').textContent = '~';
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

function shortCwd(p) {
  if (!p) return '~';
  const home = '/Users/';
  if (p.startsWith(home)) {
    const parts = p.split('/');
    if (parts.length > 2) return '~' + p.slice(('/' + parts[1] + '/' + parts[2]).length);
  }
  return p;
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
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); toggleTerminal(false); }
    });
  }
  if ($('termPolicy')) {
    $('termPolicy').addEventListener('change', async e => {
      try {
        await apiJson('/api/terminal/policy', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ policy: e.target.value, session_id: ensureConversationId() })
        });
        toast(t('term_policy_changed'), 'inf');
        pollTerminal(false);
      } catch (err) { toast(err.message, 'err'); await pollTerminal(false); }
    });
  }
  if ($('termClearBtn')) $('termClearBtn').addEventListener('click', () => { if ($('termLog')) $('termLog').innerHTML = ''; });
  if ($('termCwd')) $('termCwd').addEventListener('click', async () => { await copyText($('termCwd').textContent); toast(t('copied'), 'ok'); });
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

function ensureTermPolling() {
  // Poll the shared terminal at all times — the agent may run commands
  // while the drawer is closed, and the ⌘J button should light up for it.
  if (!termTimer) termTimer = setInterval(() => pollTerminal(false), 1200);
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
    const follow = reset || (body && body.scrollHeight - body.scrollTop - body.clientHeight < 48);
    if (reset) {
      termLastId = 0;
      if (log) log.innerHTML = '';
    }
    if (log) {
      (d.entries || []).forEach(e => {
        if (e.id <= termLastId) return;
        log.appendChild(renderTermEntry(e));
      });
      // Rows first seen as "pending" change status later; re-render in place so
      // the panel never shows a stale 待确认 chip.
      (d.recent || []).forEach(e => {
        const row = log.querySelector('[data-term-id="' + e.id + '"]');
        if (row && row.dataset.status !== e.status) row.replaceWith(renderTermEntry(e));
      });
      if (log.querySelector('.term-hint')) log.querySelector('.term-hint').remove();
    }
    if (d.last_id) termLastId = Math.max(termLastId, d.last_id);
    if ($('termCancelBtn')) $('termCancelBtn').hidden = !d.running;
    renderTermJobs(d.jobs || []);
    renderTermPending(d.pending || []);
    if ($('termCwd') && d.cwd) {
      $('termCwd').textContent = shortCwd(d.cwd);
      $('termCwd').title = d.project_root ? '项目：' + d.project_root + '\n当前目录：' + d.cwd : d.cwd;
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
  div.innerHTML =
    '<div class="term-cmd">' +
      '<span class="term-src ' + esc(e.source || 'agent') + '">' + esc(src) + '</span>' +
      '<span class="term-sign" aria-hidden="true">$</span>' +
      '<code class="term-cmd-text" title="点击复制">' + esc(e.command) + '</code>' +
      '<span class="term-time">' + esc(dur) + '</span>' + badge +
    '</div>' +
    (e.output ? '<pre class="term-out">' + esc(e.output) + '</pre>' : '');
  const code = div.querySelector('.term-cmd-text');
  if (code) code.addEventListener('click', async () => { await copyText(e.command); toast(t('copied'), 'ok'); });
  return div;
}

function renderTermPending(list) {
  const host = $('termPending');
  if (!host) return;
  if (!list.length) { host.innerHTML = ''; return; }
  host.innerHTML = list.map(p =>
    '<div class="term-approve">' +
      '<div class="ta-txt"><strong>' + esc(t('term_pending_title')) + '</strong>' +
      '<code>' + esc(p.command) + '</code>' +
      '<span>' + esc(p.note || '') + '</span></div>' +
      '<div class="ta-btns">' +
        '<button type="button" class="ta-ok" data-approve="' + p.id + '">' + esc(t('term_allow')) + '</button>' +
        '<button type="button" class="ta-no" data-approve-deny="' + p.id + '">' + esc(t('term_deny')) + '</button>' +
      '</div>' +
    '</div>').join('');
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
    termPlaceholder = document.createElement('div');
    termPlaceholder.className = 'term-entry is-running';
    termPlaceholder.innerHTML = '<div class="term-cmd"><span class="term-src user">' + esc(t('term_badge_user')) + '</span>' +
      '<span class="term-sign">$</span><code class="term-cmd-text">' + esc(cmd) + '</code>' +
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

/* ccode Subagents Panel (Right Sidebar · Agents Tab)
 * Displays all isolated subagents (research / browser / coder / reviewer)
 * for the current conversation, with live progress, full output inspection,
 * manual spawn, follow-up messaging, and one-click termination.
 */
(function () {
  'use strict';

  const ROLE_META = {
    research: { zh: '调研代理', en: 'Research', cls: 'is-research' },
    browser:  { zh: '浏览器代理', en: 'Browser', cls: 'is-browser' },
    coder:    { zh: '编码代理', en: 'Coder', cls: 'is-coder' },
    reviewer: { zh: '审查代理', en: 'Reviewer', cls: 'is-reviewer' },
  };

  const STATUS_META = {
    paused:    { zh: '已暂停', en: 'Paused', cls: 'is-stopped' },
    pausing:   { zh: '等待安全点', en: 'Pausing', cls: 'is-running' },
    blocked:   { zh: '上游未完成', en: 'Blocked', cls: 'is-failed' },
    queued:    { zh: '排队中', en: 'Queued', cls: 'is-running' },
    running:   { zh: '运行中', en: 'Running', cls: 'is-running' },
    completed: { zh: '已完成', en: 'Completed', cls: 'is-done' },
    failed:    { zh: '失败', en: 'Failed', cls: 'is-failed' },
    cancelled: { zh: '已停止', en: 'Stopped', cls: 'is-stopped' },
  };

  let pollTimer = null;
  let lastItems = [];
  const expandedOutputs = new Map();

  const isZh = () => (typeof lang === 'undefined' || lang === 'zh');

  const escapeHtml = (s) => {
    if (typeof esc === 'function') return esc(s);
    return String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
  };

  const fmtDur = (ms) => {
    const n = Number(ms || 0);
    if (!Number.isFinite(n) || n <= 0) return '0ms';
    if (n < 1000) return `${Math.round(n)}ms`;
    if (n < 60000) return `${(n / 1000).toFixed(1)}s`;
    const m = Math.floor(n / 60000);
    const s = Math.round((n % 60000) / 1000);
    return `${m}m ${s}s`;
  };

  function activeCid() {
    if (typeof conversationId !== 'undefined' && conversationId) return String(conversationId);
    return '';
  }

  function updateBadges(items) {
    const running = items.filter(i => ['running','queued','pausing'].includes(i.status)).length;
    const badge = document.getElementById('rbTabAgentsCount');
    if (badge) {
      badge.textContent = running > 0 ? `${running}/${items.length}` : String(items.length);
      badge.classList?.toggle?.('is-live', running > 0);
    }
    const stat = document.getElementById('saStatusSummary');
    if (stat) {
      if (!items.length) {
        stat.textContent = isZh() ? '待命 · 并发上限 3' : 'Idle · Max 3 parallel';
      } else if (running > 0) {
        stat.textContent = isZh()
          ? `活动 ${running} 个 · 共 ${items.length} 个`
          : `${running} active · ${items.length} total`;
      } else {
        stat.textContent = isZh() ? `共 ${items.length} 个子代理` : `${items.length} subagents`;
      }
    }
  }

  function syncPolling(items) {
    const hasRunning = items.some(i => ['running','queued','pausing'].includes(i.status));
    if (hasRunning && !pollTimer) {
      pollTimer = setInterval(() => { void refreshSubagentsPanel(false); }, 2200);
    } else if (!hasRunning && pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  function renderSubagentsList(items) {
    lastItems = Array.isArray(items) ? items : [];
    updateBadges(lastItems);
    syncPolling(lastItems);

    const list = document.getElementById('subagentsList');
    if (!list) return;
    if (!lastItems.length) {
      list.innerHTML = `<div class="sa-empty">${isZh()
        ? '主 Agent 派发的子代理会实时显示在这里，你也可以在上方直接手动派发调研、浏览器、编码或审查子代理。'
        : 'Subagents spawned by the main agent appear here live. You can also dispatch one directly above.'}</div>`;
      return;
    }

    const zh = isZh();
    list.innerHTML = lastItems.map(item => {
      const sid = escapeHtml(item.subagent_id);
      const roleInfo = ROLE_META[item.subagent_type] || { zh: item.role || item.subagent_type, en: item.role || item.subagent_type, cls: 'is-default' };
      const roleLabel = escapeHtml(item.role || (zh ? roleInfo.zh : roleInfo.en));
      const stInfo = STATUS_META[item.status] || { zh: item.status, en: item.status, cls: '' };
      const stLabel = zh ? stInfo.zh : stInfo.en;
      const isRun = item.status === 'running' || item.status === 'queued';
      const control = (action, label) => `<button class="cu-btn" type="button" data-sa-action="${action}" data-id="${sid}">${label}</button>`;
      const paused = ['paused','pausing'].includes(item.status);
      const usage = item.usage || {};
      const stats = [item.model, usage.tokens != null ? usage.tokens + ' tok' : (zh ? '用量未报告' : 'Usage unavailable'),
        usage.estimated_usd != null ? '≈ $' + Number(usage.estimated_usd).toPrecision(4) : '',
        item.attempts > 1 ? '×' + item.attempts : ''].filter(Boolean).join(' · ');
      const wtBadge = item.workspace_mode === 'worktree' ? `<span class="sa-wt-pill">Worktree</span>` : '';
      const dur = fmtDur(item.duration_ms);
      const cached = expandedOutputs.get(item.subagent_id);
      const outputText = cached?.output || item.error || item.summary || '';
      const steps = Array.isArray(cached?.steps || item.steps) ? (cached?.steps || item.steps) : [];
      const stepsHtml = steps.length
        ? `<div class="sa-steps">${steps.slice(-6).map(s => `<div class="sa-step-row">· ${escapeHtml(s.summary || s.tool || s.phase || '')}</div>`).join('')}</div>`
        : '';

      return `<article class="sa-card ${stInfo.cls}" data-sa-id="${sid}">
        <div class="sa-card-hdr">
          <span class="hs-role-badge ${roleInfo.cls}">${roleLabel}</span>
          ${wtBadge}
          <span class="sa-state-pill ${stInfo.cls}">${escapeHtml(stLabel)} · ${escapeHtml(dur)}</span>
          ${(isRun || paused) ? `<button type="button" class="hs-subagent-stop sa-kill-btn" data-sa-kill="${sid}">${zh ? '停止' : 'Stop'}</button>` : ''}
        </div>
        <div class="sa-controls">
          <span>${escapeHtml(stats)}</span>
          ${isRun ? control('pause', zh ? '暂停' : 'Pause') : paused ? control('resume', zh ? '继续' : 'Resume') :
            item.status === 'failed' ? control('retry', zh ? '重试本项' : 'Retry') : ''}
        </div>
        ${item.task ? `<div class="sa-summary">${escapeHtml(item.task)}${item.depends_on?.length ? ' ← ' + escapeHtml(item.depends_on.join(', ')) : ''} · ${escapeHtml(item.acceptance)}</div>` : ''}
        <div class="sa-prompt" title="${escapeHtml(item.prompt)}">${escapeHtml(item.prompt)}</div>
        ${item.summary && item.summary !== item.prompt ? `<div class="sa-summary">${escapeHtml(item.summary)}</div>` : ''}
        <details class="sa-details" data-sa-details="${sid}"${cached ? ' open' : ''}>
          <summary>${zh ? '步骤与输出' : 'Steps & output'} (${item.step_count || steps.length})</summary>
          ${stepsHtml}
          <pre class="sa-output">${escapeHtml(outputText || (zh ? '（暂无输出）' : '(No output yet)'))}</pre>
        </details>
        <div class="sa-followup" ${item.plan_id ? 'hidden' : ''}>
          <input type="text" class="sa-msg-input" data-sa-input="${sid}" placeholder="${zh ? '给此子代理发送追问或补充指令…' : 'Send follow-up guidance…'}">
          <button type="button" class="cu-btn sa-send-btn" data-sa-send="${sid}">${zh ? '发送' : 'Send'}</button>
        </div>
      </article>`;
    }).join('');
  }

  async function refreshSubagentsPanel(forceDetail = false) {
    const cid = activeCid();
    if (draft && draft.cid !== cid) clearPreview();
    if (!cid) { renderReports([]); renderSubagentsList([]); return; }
    const qs = cid ? ('?conversation_id=' + encodeURIComponent(cid)) : '';
    try {
      const resp = await fetch('/api/subagents' + qs);
      if (!resp.ok) return;
      const data = await resp.json();
      if (cid !== activeCid()) return;
      renderReports(data.plans || []);
      const items = Array.isArray(data.subagents) ? data.subagents : [];
      if (forceDetail) {
        for (const it of items) {
          if (expandedOutputs.has(it.subagent_id)) {
            void loadSubagentDetail(it.subagent_id, false);
          }
        }
      }
      renderSubagentsList(items);
    } catch {
      // ignore transient offline errors
    }
  }

  async function loadSubagentDetail(sid, rerender = true) {
    if (!sid) return;
    try {
      const resp = await fetch('/api/subagents/' + encodeURIComponent(sid));
      if (!resp.ok) return;
      const detail = await resp.json();
      expandedOutputs.set(sid, detail);
      if (rerender) renderSubagentsList(lastItems);
    } catch {
      // ignore
    }
  }

  async function killSubagent(sid) {
    if (!sid) return;
    try {
      await fetch('/api/subagents/' + encodeURIComponent(sid) + '/kill', { method: 'POST' });
      await refreshSubagentsPanel(false);
    } catch {
      // ignore
    }
  }

  async function sendSubagentFollowup(sid, text) {
    const msg = String(text || '').trim();
    if (!sid || !msg) return;
    try {
      const resp = await fetch('/api/subagents/' + encodeURIComponent(sid) + '/message', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: msg, wait: false }),
      });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        if (typeof toast === 'function') toast(err.detail || '发送失败', 'err');
        return;
      }
      if (typeof toast === 'function') toast(isZh() ? '已向子代理发送指令' : 'Message sent to subagent', 'ok');
      await refreshSubagentsPanel(false);
    } catch (e) {
      if (typeof toast === 'function') toast(String(e?.message || e), 'err');
    }
  }

  async function spawnFromPanel() {
    const roleSel = document.getElementById('saSpawnRole');
    const promptEl = document.getElementById('saSpawnPrompt');
    const wtChk = document.getElementById('saSpawnWorktree');
    const btn = document.getElementById('saSpawnBtn');
    if (btn?.disabled) return;
    const prompt = String(promptEl?.value || '').trim();
    if (!prompt) {
      promptEl?.focus?.();
      return;
    }
    const cid = (typeof ensureConversationId === 'function' ? ensureConversationId() : activeCid()) || ('conv-' + Date.now().toString(36));
    const subagent_type = String(roleSel?.value || 'research');
    const auto = subagent_type === 'auto';
    const workspace = ((auto || subagent_type === 'coder') && wtChk?.checked) ? 'worktree' : 'inherit';
    const provider = (typeof selectedProvider !== 'undefined' && selectedProvider) ? selectedProvider : 'ollama';
    const model = typeof getModel === 'function' ? getModel() : '';
    const api_key = ['codex','claude','antigravity'].includes(provider) ? '' : document.getElementById('apiKey')?.value || '';
    const ollama_url = typeof getBaseUrl === 'function' ? getBaseUrl() : '';
    const folder_path = window.ccodeFolderPath?.() || null;
    const sandbox_mode = typeof getSandboxMode === 'function' ? getSandboxMode() : null;
    const candidates = ['ollama','codex','claude','antigravity'].includes(provider)
      ? Array.from(document.getElementById('modelSelect')?.options || []).filter(o => !o.disabled && o.value).map(o => o.value).slice(0,256) : [];
    const budget = {};
    for (const [field, id] of Object.entries({tokens:'saTokens',seconds:'saSeconds',usd:'saUsd',usd_per_million:'saRate'})) {
      const value = document.getElementById(id)?.value;
      if (value) budget[field] = Number(value);
    }
    const scope = {conversation_id:cid, prompt, workspace, provider, model, folder_path, sandbox_mode, candidates, budget};
    const stamp = JSON.stringify([scope, typeof accountSlot === 'function' ? accountSlot(provider) : '']);
    if (btn) btn.disabled = true;
    try {
      const preview = auto && (!draft || draft.stamp !== stamp);
      const path = !auto ? 'spawn' : preview ? 'preview' : 'plans';
      const body = preview ? scope : {...scope, api_key, ollama_url, subagent_type};
      if (auto && !preview) {
        body.tasks = draft.tasks.map((task, i) => {
          const section = document.querySelector(`#saPreview section[data-index="${i}"]`);
          const spec = {...task, budget:{...budget}};
          for (const field of section.querySelectorAll('[data-field]')) {
            const key = field.dataset.field;
            spec[key] = field.value.split(key === 'writes' ? /\n/ : /[,，]/).map(s => s.trim()).filter(Boolean);
          }
          for (const limit of section.querySelectorAll('[data-limit]')) {
            if (limit.value) spec.budget[limit.dataset.limit] = Number(limit.value);
          }
          return spec;
        });
        body.models = draft.models;
      }
      const resp = await fetch('/api/subagents/' + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(typeof profileHeaders === 'function' ? profileHeaders(provider) : {}) },
        body: JSON.stringify(body),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) throw new Error(Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail || '派发失败');
      if (cid !== activeCid() || prompt !== promptEl?.value?.trim()) return;
      if (preview) {
        draft = {stamp, cid, tasks:data.tasks, models:data.models};
        showPreview();
        return;
      }
      clearPreview();
      if (promptEl) promptEl.value = '';
      if (auto && typeof toast === 'function') toast(`已派发 ${data.count} 项任务`, 'ok');
      else if (typeof toast === 'function') toast(isZh() ? `已派发 ${data.role || subagent_type}` : `Spawned ${data.role || subagent_type}`, 'ok');
      await refreshSubagentsPanel(false);
    } catch (e) {
      if (typeof toast === 'function') toast(String(e?.message || e), 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  let draft = null;
  function clearPreview() {
    draft = null;
    const panel = document.getElementById('saPreview');
    if (panel) { panel.hidden = true; panel.innerHTML = ''; }
    const btn = document.getElementById('saSpawnBtn');
    if (btn) btn.textContent = document.getElementById('saSpawnRole')?.value === 'auto' ? '预览计划' : '派发';
  }

  function showPreview() {
    const panel = document.getElementById('saPreview');
    panel.hidden = false;
    panel.innerHTML = draft.tasks.map((t, i) => `<section data-index="${i}">
      <strong>${escapeHtml(t.key)} · ${ROLE_META[t.role].zh}</strong>
      <small>${escapeHtml(draft.models[t.role] || '当前模型')}${t.depends_on.length ? ' ← ' + escapeHtml(t.depends_on.join(', ')) : ''}</small>
      <div>${escapeHtml(t.prompt)}</div><div>验收 · ${escapeHtml(t.acceptance)}</div>
      <details class="sa-options">
        <summary>调整依赖、验收和预算</summary>
        <label>上游编号（逗号分隔）<input data-field="depends_on" value="${escapeHtml(t.depends_on.join(','))}"></label>
        <label>必含关键词（逗号分隔）<input data-field="required"></label>
        ${t.role === 'coder' ? '<label>预期写入路径（每行一个）<textarea data-field="writes" rows="2"></textarea></label>' : ''}
        <div class="sa-limits">
          <label>Token<input data-limit="tokens" type="number" placeholder="沿用"></label>
          <label>秒<input data-limit="seconds" type="number" step="any" placeholder="沿用"></label>
          <label>美元<input data-limit="usd" type="number" step="any" placeholder="沿用"></label>
          <label>美元 / 百万<input data-limit="usd_per_million" type="number" step="any" placeholder="沿用"></label>
        </div>
      </details>
    </section>`).join('');
    document.getElementById('saSpawnBtn').textContent = '确认派发';
  }

  function renderReports(plans) {
    const panel = document.getElementById('saReports');
    if (!panel) return;
    const opened = new Set(Array.from(panel.querySelectorAll('details[open]'), item => item.dataset.plan));
    panel.innerHTML = plans.slice(-5).reverse().map(p => `<details class="sa-plan" data-plan="${escapeHtml(p.plan_id)}"${opened.has(p.plan_id) ? ' open' : ''}>
      <summary>${p.finished ? '协作结果' : '协作进度'} · 完成 ${p.results.length} · 待核对 ${p.outstanding.length}</summary>
      ${p.results.map(t => `<section>${escapeHtml(t.task)} · ${escapeHtml(t.summary)}<br>${escapeHtml(t.files.join('、'))}</section>`).join('')}
      ${p.outstanding.map(t => `<section>${escapeHtml(t.task)} · ${escapeHtml(t.reason)}<br>${escapeHtml(t.acceptance)}</section>`).join('')}
    </details>`).join('');
  }

  async function controlTask(sid, action) {
    try {
      const url = '/api/subagents/' + encodeURIComponent(sid) + '/control?action=' + action + '&conversation_id=' + encodeURIComponent(activeCid());
      const resp = await fetch(url, {method:'POST'});
      if (!resp.ok) throw new Error((await resp.json()).detail || '操作失败');
      expandedOutputs.delete(sid);
    } catch (e) {
      if (typeof toast === 'function') toast(e.message, 'err');
    } finally { await refreshSubagentsPanel(); }
  }

  function bindEvents() {
    const panel = document.getElementById('subagentsPanel');
    if (!panel || panel.dataset.bound === '1') return;
    panel.dataset.bound = '1';

    const roleSel = document.getElementById('saSpawnRole');
    const wtWrap = document.getElementById('saSpawnWorktreeWrap');
    const syncWt = () => {
      if (wtWrap && roleSel) wtWrap.hidden = !['coder', 'auto'].includes(roleSel.value);
      clearPreview();
    };
    roleSel?.addEventListener('change', syncWt);
    syncWt();
    panel.querySelector?.('.sa-spawn-box')?.addEventListener('input', clearPreview);

    document.getElementById('saSpawnBtn')?.addEventListener('click', () => { void spawnFromPanel(); });
    document.getElementById('saRefreshBtn')?.addEventListener('click', () => { void refreshSubagentsPanel(true); });
    document.getElementById('saSpawnPrompt')?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey || !e.shiftKey)) {
        e.preventDefault();
        void spawnFromPanel();
      }
    });

    const list = document.getElementById('subagentsList');
    list?.addEventListener('click', (e) => {
      const ctrl = e.target.closest('[data-sa-action]');
      if (ctrl) {
        ctrl.disabled = true;
        void controlTask(ctrl.dataset.id, ctrl.dataset.saAction);
        return;
      }
      const killBtn = e.target.closest('[data-sa-kill]');
      if (killBtn) {
        killBtn.disabled = true;
        void killSubagent(killBtn.dataset.saKill);
        return;
      }
      const sendBtn = e.target.closest('[data-sa-send]');
      if (sendBtn) {
        const sid = sendBtn.dataset.saSend;
        const inp = list.querySelector(`[data-sa-input="${sid}"]`);
        const val = inp?.value || '';
        if (val.trim()) {
          inp.value = '';
          void sendSubagentFollowup(sid, val);
        }
      }
    });
    list?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && e.target.matches('[data-sa-input]')) {
        e.preventDefault();
        const sid = e.target.dataset.saInput;
        const val = e.target.value || '';
        if (val.trim()) {
          e.target.value = '';
          void sendSubagentFollowup(sid, val);
        }
      }
    });
    list?.addEventListener('toggle', (e) => {
      const det = e.target;
      if (det && det.matches && det.matches('[data-sa-details]')) {
        const sid = det.dataset.saDetails;
        if (det.open) void loadSubagentDetail(sid, true);
        else expandedOutputs.delete(sid);
      }
    }, true);
  }

  window.ccodeRefreshSubagentsPanel = (force = false) => {
    bindEvents();
    return refreshSubagentsPanel(force);
  };
  window.ccodeSubagentProgress = () => {
    bindEvents();
    void refreshSubagentsPanel(false);
  };
  window.ccodeRenderSubagentsList = renderSubagentsList;

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', bindEvents);
    } else {
      bindEvents();
    }
  }
})();

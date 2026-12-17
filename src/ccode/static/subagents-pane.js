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
    const running = items.filter(i => i.status === 'running' || i.status === 'queued').length;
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
          ? `运行中 ${running} 个 · 共 ${items.length} 个`
          : `${running} running · ${items.length} total`;
      } else {
        stat.textContent = isZh() ? `共 ${items.length} 个子代理` : `${items.length} subagents`;
      }
    }
  }

  function syncPolling(items) {
    const hasRunning = items.some(i => i.status === 'running' || i.status === 'queued');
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
          ${isRun ? `<button type="button" class="hs-subagent-stop sa-kill-btn" data-sa-kill="${sid}">${zh ? '停止' : 'Stop'}</button>` : ''}
        </div>
        <div class="sa-prompt" title="${escapeHtml(item.prompt)}">${escapeHtml(item.prompt)}</div>
        ${item.summary && item.summary !== item.prompt ? `<div class="sa-summary">${escapeHtml(item.summary)}</div>` : ''}
        <details class="sa-details" data-sa-details="${sid}"${cached ? ' open' : ''}>
          <summary>${zh ? '步骤与输出' : 'Steps & output'} (${item.step_count || steps.length})</summary>
          ${stepsHtml}
          <pre class="sa-output">${escapeHtml(outputText || (zh ? '（暂无输出）' : '(No output yet)'))}</pre>
        </details>
        <div class="sa-followup">
          <input type="text" class="sa-msg-input" data-sa-input="${sid}" placeholder="${zh ? '给此子代理发送追问或补充指令…' : 'Send follow-up guidance…'}">
          <button type="button" class="cu-btn sa-send-btn" data-sa-send="${sid}">${zh ? '发送' : 'Send'}</button>
        </div>
      </article>`;
    }).join('');
  }

  async function refreshSubagentsPanel(forceDetail = false) {
    const cid = activeCid();
    const qs = cid ? ('?conversation_id=' + encodeURIComponent(cid)) : '';
    try {
      const resp = await fetch('/api/subagents' + qs);
      if (!resp.ok) return;
      const data = await resp.json();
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
    const prompt = String(promptEl?.value || '').trim();
    if (!prompt) {
      promptEl?.focus?.();
      return;
    }
    const cid = (typeof ensureConversationId === 'function' ? ensureConversationId() : activeCid()) || ('conv-' + Date.now().toString(36));
    const subagent_type = String(roleSel?.value || 'research');
    const workspace = (subagent_type === 'coder' && wtChk?.checked) ? 'worktree' : 'inherit';
    const provider = (typeof selectedProvider !== 'undefined' && selectedProvider) ? selectedProvider : 'ollama';
    const model = (typeof selectedModel !== 'undefined' && selectedModel) ? selectedModel : '';
    const api_key = (typeof apiKeys !== 'undefined' && apiKeys?.[provider]) ? apiKeys[provider] : '';
    const ollama_url = (typeof getProviderBaseUrl === 'function') ? (getProviderBaseUrl(provider) || '') : '';
    const folder_path = (typeof selectedProjectFolder !== 'undefined' && selectedProjectFolder) ? selectedProjectFolder : null;
    const sandbox_mode = (typeof getSandboxMode === 'function') ? getSandboxMode() : null;

    if (btn) btn.disabled = true;
    try {
      const resp = await fetch('/api/subagents/spawn', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          conversation_id: cid,
          subagent_type,
          prompt,
          workspace,
          provider,
          model,
          api_key,
          ollama_url,
          folder_path,
          sandbox_mode,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        if (typeof toast === 'function') toast(data.detail || (isZh() ? '启动子代理失败' : 'Failed to spawn subagent'), 'err');
        return;
      }
      if (promptEl) promptEl.value = '';
      if (typeof toast === 'function') toast(isZh() ? `已派发 ${data.role || subagent_type}` : `Spawned ${data.role || subagent_type}`, 'ok');
      await refreshSubagentsPanel(false);
    } catch (e) {
      if (typeof toast === 'function') toast(String(e?.message || e), 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function bindEvents() {
    const panel = document.getElementById('subagentsPanel');
    if (!panel || panel.dataset.bound === '1') return;
    panel.dataset.bound = '1';

    const roleSel = document.getElementById('saSpawnRole');
    const wtWrap = document.getElementById('saSpawnWorktreeWrap');
    const syncWt = () => {
      if (wtWrap && roleSel) wtWrap.hidden = roleSel.value !== 'coder';
    };
    roleSel?.addEventListener('change', syncWt);
    syncWt();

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

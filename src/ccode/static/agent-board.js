/* Live Agent & Multi-Cursor Cluster Board:
   Real-time visibility into every Desktop Cursor Worker, Chat Desktop Run, Subagent,
   their full step-by-step execution timeline, preview frames, stage latencies,
   and Multi-API-Key Pool / Fast-Slow Dual-Channel routing health. */
(function () {
  'use strict';

  const STATUS_META = {
    queued: { zh: '排队中', en: 'Queued', cls: 'is-muted' },
    running: { zh: '执行中', en: 'Running', cls: 'is-running' },
    waiting_approval: { zh: '等待审批', en: 'Awaiting Approval', cls: 'is-warn' },
    paused: { zh: '已暂停', en: 'Paused', cls: 'is-warn' },
    takeover: { zh: '手动接管', en: 'Takeover', cls: 'is-warn' },
    completed: { zh: '已完成', en: 'Completed', cls: 'is-ok' },
    failed: { zh: '未完成', en: 'Failed', cls: 'is-err' },
    stopped: { zh: '已停止', en: 'Stopped', cls: 'is-muted' },
    cancelled: { zh: '已取消', en: 'Cancelled', cls: 'is-muted' },
  };

  const PHASE_LABEL = {
    starting: { zh: '初始化', en: 'Starting' },
    observe: { zh: '观察画面', en: 'Observe' },
    planning: { zh: '模型规划', en: 'Planning' },
    execute: { zh: '执行操作', en: 'Execute' },
    verified: { zh: '核对确认', en: 'Verified' },
    wait: { zh: '等待变化', en: 'Wait' },
    approval: { zh: '等待审批', en: 'Approval' },
    preview: { zh: '窗口预览', en: 'Preview' },
    end: { zh: '结束', en: 'End' },
    stopped: { zh: '已停止', en: 'Stopped' },
    error: { zh: '异常', en: 'Error' },
  };

  const state = {
    active: false,
    filter: 'all', // all | desktop | subagents | active | attention
    selectedId: '',
    drawer: '', // '' | 'spawn' | 'keys'
    snapshot: null,
    windows: [],
    loading: false,
    error: '',
    pollTimer: null,
    reqSeq: 0,
    lastCursorPayload: '',
  };

  function isZh() {
    return typeof lang === 'undefined' || lang === 'zh';
  }
  function t(zh, en) {
    return isZh() ? zh : en;
  }
  function escHtml(s) {
    if (typeof esc === 'function') return esc(s);
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function fmtDuration(ms) {
    const n = Number(ms || 0);
    if (!Number.isFinite(n) || n <= 0) return '0ms';
    if (n < 1000) return `${Math.round(n)}ms`;
    if (n < 60000) return `${(n / 1000).toFixed(1)}s`;
    const m = Math.floor(n / 60000);
    const s = Math.round((n % 60000) / 1000);
    return `${m}m${s}s`;
  }
  function fmtClock(ts) {
    const n = Number(ts || 0);
    if (!n) return '';
    try {
      const d = new Date(n * 1000);
      return d.toTimeString().slice(0, 8);
    } catch {
      return '';
    }
  }
  function notify(msg, kind = 'inf') {
    if (typeof toast === 'function') toast(msg, kind);
  }

  function allAgents(snap) {
    if (!snap) return [];
    const list = [
      ...(Array.isArray(snap.workers) ? snap.workers : []),
      ...(Array.isArray(snap.subagents) ? snap.subagents : []),
    ];
    list.sort((a, b) => Number(b.updated_at || 0) - Number(a.updated_at || 0));
    return list;
  }

  function filteredAgents(snap) {
    const list = allAgents(snap);
    if (state.filter === 'desktop') return list.filter((a) => a.kind !== 'subagent');
    if (state.filter === 'subagents') return list.filter((a) => a.kind === 'subagent');
    if (state.filter === 'active') return list.filter((a) => ['queued', 'running', 'waiting_approval', 'paused', 'takeover'].includes(a.status));
    if (state.filter === 'attention') return list.filter((a) => ['waiting_approval', 'failed', 'takeover', 'paused'].includes(a.status));
    return list;
  }

  function syncNavBadge(snap) {
    if (typeof document === 'undefined') return;
    const badge = document.getElementById('navBoardBadge');
    if (!badge) return;
    const sum = snap?.summary || {};
    const activeCount = Number(sum.active_workers || 0) + Number(sum.active_subagents || 0);
    const pendingCount = Number(sum.pending_approvals || 0);
    badge.hidden = activeCount === 0 && pendingCount === 0;
    badge.classList.toggle('is-warn', pendingCount > 0);
    badge.textContent = pendingCount > 0 ? String(pendingCount) : (activeCount > 0 ? String(activeCount) : '');
  }

  function syncNativeClusterCursors(snap) {
    const native = globalThis.ccodeNative;
    if (!native || typeof native.updateClusterCursors !== 'function') return;
    const stopped = Boolean(snap?.emergency_stopped);
    const raw = (!stopped && Array.isArray(snap?.cursors)) ? snap.cursors : [];
    const list = raw
      .filter((c) => c && c.cursor && typeof c.cursor.x === 'number' && typeof c.cursor.y === 'number')
      .map((c) => ({
        workerId: String(c.worker_id || ''),
        label: String(c.label || c.worker_id || 'Cursor').slice(0, 28),
        color: String(c.color || '#3b82f6'),
        app: String(c.app || ''),
        status: String(c.status || 'running'),
        x: Number(c.cursor.x),
        y: Number(c.cursor.y),
        action: String(c.cursor.action || 'move'),
        seq: Number(c.cursor.seq || 0),
      }));
    const serialized = JSON.stringify(list);
    if (serialized === state.lastCursorPayload) return;
    state.lastCursorPayload = serialized;
    try {
      native.updateClusterCursors(list);
    } catch {}
  }

  function renderStatusBadge(status) {
    const meta = STATUS_META[status] || STATUS_META.running;
    return `<span class="ab-status ${meta.cls}">${escHtml(t(meta.zh, meta.en))}</span>`;
  }

  function renderCard(agent, isSelected) {
    const isDesktop = agent.kind !== 'subagent';
    const route = agent.route || {};
    const routeTag = route.channel
      ? `<span class="ab-chip">${escHtml(route.channel === 'fast' ? t('快通道', 'Fast') : t('慢通道', 'Slow'))}${route.key_label ? ' · ' + escHtml(route.key_label) : ''}${route.latency_ms ? ' · ' + Math.round(route.latency_ms) + 'ms' : ''}</span>`
      : (agent.model ? `<span class="ab-chip">${escHtml(agent.model)}</span>` : '');
    const targetText = isDesktop
      ? (agent.target_app ? `${agent.target_app}${agent.target_title ? ' — ' + agent.target_title.slice(0, 32) : ''}` : t('未绑定窗口', 'No window bound'))
      : `${agent.target_app || 'subagent'}${agent.target_title ? ' · ' + agent.target_title : ''}`;

    let thumbHtml = '';
    if (isDesktop && agent.preview_url) {
      const cur = agent.cursor;
      const pin = cur && typeof cur.rel_x === 'number' && typeof cur.rel_y === 'number'
        ? `<span class="ab-cur-pin" style="left:${Math.max(3, Math.min(97, cur.rel_x * 100)).toFixed(1)}%;top:${Math.max(3, Math.min(97, cur.rel_y * 100)).toFixed(1)}%;--pin-color:${escHtml(agent.color || '#3b82f6')}"></span>`
        : '';
      thumbHtml = `<div class="ab-card-thumb"><img src="${escHtml(agent.preview_url)}?t=${Math.floor((agent.updated_at || 0) * 10)}" alt="">${pin}</div>`;
    }

    const isRunning = ['running', 'waiting_approval', 'queued'].includes(agent.status);
    const isPaused = ['paused', 'takeover'].includes(agent.status);
    const actionsHtml = isDesktop && agent.worker_id
      ? `<div class="ab-card-actions">
          ${isRunning ? `<button type="button" class="ab-mini-btn" data-ab-worker-act="pause" data-worker-id="${escHtml(agent.worker_id)}">${t('暂停', 'Pause')}</button>` : ''}
          ${isPaused ? `<button type="button" class="ab-mini-btn is-primary" data-ab-worker-act="resume" data-worker-id="${escHtml(agent.worker_id)}">${t('恢复', 'Resume')}</button>` : ''}
          ${(isRunning || isPaused) ? `<button type="button" class="ab-mini-btn" data-ab-worker-act="takeover" data-worker-id="${escHtml(agent.worker_id)}">${t('接管', 'Take over')}</button>` : ''}
          ${(isRunning || isPaused) ? `<button type="button" class="ab-mini-btn is-danger" data-ab-worker-act="stop" data-worker-id="${escHtml(agent.worker_id)}">${t('停止', 'Stop')}</button>` : ''}
        </div>`
      : (agent.kind === 'subagent' && ['queued', 'running', 'paused'].includes(agent.status)
        ? `<div class="ab-card-actions">
            ${agent.status === 'paused'
              ? `<button type="button" class="ab-mini-btn is-primary" data-ab-sa-act="resume" data-sa-id="${escHtml(agent.subagent_id)}">${t('恢复', 'Resume')}</button>`
              : `<button type="button" class="ab-mini-btn" data-ab-sa-act="pause" data-sa-id="${escHtml(agent.subagent_id)}">${t('暂停', 'Pause')}</button>`}
            <button type="button" class="ab-mini-btn is-danger" data-ab-sa-act="cancel" data-sa-id="${escHtml(agent.subagent_id)}">${t('停止', 'Stop')}</button>
          </div>`
        : '');

    const pendingCount = (agent.pending_approvals || []).length;
    const pendingTag = pendingCount ? `<span class="ab-chip is-warn">${t(`待审批 ${pendingCount}`, `${pendingCount} pending`)}</span>` : '';

    return `<article class="ab-card${isSelected ? ' is-selected' : ''}" data-ab-select="${escHtml(agent.id)}" style="--ab-accent:${escHtml(agent.color || '#3b82f6')}">
      <div class="ab-card-top">
        <div class="ab-card-id">
          <span class="ab-dot" style="background:${escHtml(agent.color || '#3b82f6')}"></span>
          <strong>${escHtml(agent.label || agent.id)}</strong>
        </div>
        ${renderStatusBadge(agent.status)}
      </div>
      <div class="ab-card-goal">${escHtml(agent.goal || t('无目标描述', 'No goal'))}</div>
      <div class="ab-card-target">${escHtml(targetText)}</div>
      ${thumbHtml}
      <div class="ab-card-now">${escHtml(agent.summary || t('准备中…', 'Preparing…'))}</div>
      <div class="ab-card-meta">
        <span>${t(`${agent.step_count || 0} 步`, `${agent.step_count || 0} steps`)} · ${fmtDuration(agent.duration_ms)}</span>
        <div class="ab-chip-row">${pendingTag}${routeTag}</div>
      </div>
      ${actionsHtml}
    </article>`;
  }

  function renderInspector(agent) {
    if (!agent) {
      return `<div class="ab-inspector-empty">
        <div class="ab-empty-title">${t('选择一个 Agent 或鼠标 Worker 查看完整过程', 'Select an Agent or Cursor Worker to inspect full execution')}</div>
        <p>${t('这里会实时展示目标窗口预览、每一步动作与耗时、快慢通道与 API Key 命中情况，以及待审批/接管控制。', 'Inspect live window previews, step-by-step timelines, fast/slow key routing timings, and approval controls.')}</p>
      </div>`;
    }
    const isDesktop = agent.kind !== 'subagent';
    const route = agent.route || {};
    const stages = agent.stages || {};
    const stageKeys = Object.keys(stages);
    const stageHtml = stageKeys.length
      ? `<div class="ab-stages">${stageKeys.map((k) => {
          const s = stages[k] || {};
          return `<div class="ab-stage-pill"><span>${escHtml(k.replace(/_ms$/, ''))}</span><strong>P50 ${Math.round(s.p50_ms || s.last_ms || 0)}ms</strong></div>`;
        }).join('')}</div>`
      : '';

    const routeHtml = route.channel
      ? `<div class="ab-route-bar">
          <span>${t('路由通道', 'Channel')}: <strong>${escHtml(route.channel === 'fast' ? t('快通道 (Fast)', 'Fast') : t('慢通道 (Slow)', 'Slow'))}</strong></span>
          <span>${t('模型', 'Model')}: <strong>${escHtml(`${route.provider || ''} / ${route.model || ''}`)}</strong></span>
          <span>Key: <strong>${escHtml(route.key_label || route.key_id || 'default')}</strong></span>
          <span>${t('耗时', 'Latency')}: <strong>${Math.round(route.latency_ms || 0)}ms</strong></span>
          ${route.failovers ? `<span class="is-warn">${t(`自动切 Key ${route.failovers} 次`, `${route.failovers} failovers`)}</span>` : ''}
        </div>`
      : '';

    let previewHtml = '';
    if (isDesktop && agent.preview_url) {
      const cur = agent.cursor;
      const pin = cur && typeof cur.rel_x === 'number' && typeof cur.rel_y === 'number'
        ? `<span class="ab-cur-pin is-lg" style="left:${Math.max(2, Math.min(98, cur.rel_x * 100)).toFixed(1)}%;top:${Math.max(2, Math.min(98, cur.rel_y * 100)).toFixed(1)}%;--pin-color:${escHtml(agent.color || '#3b82f6')}"></span>`
        : '';
      previewHtml = `<div class="ab-insp-preview"><img src="${escHtml(agent.preview_url)}?t=${Math.floor((agent.updated_at || 0) * 10)}" alt="">${pin}</div>`;
    }

    const approvals = Array.isArray(agent.pending_approvals) ? agent.pending_approvals : [];
    const approvalHtml = approvals.length
      ? `<div class="ab-insp-sec"><h4>${t('待审批操作', 'Pending Approvals')}</h4>${approvals.map((c) => `
          <div class="ab-ap-card">
            <div><strong>${escHtml(c.action || '')}</strong> · ${escHtml(c.scope || '')}</div>
            <div class="ab-ap-purpose">${escHtml(c.purpose || '')}</div>
            <div class="ab-ap-acts">
              <button type="button" class="ab-mini-btn is-danger" data-ab-approve="deny" data-token="${escHtml(c.token || '')}">${t('拒绝', 'Deny')}</button>
              <button type="button" class="ab-mini-btn is-primary" data-ab-approve="allow_once" data-token="${escHtml(c.token || '')}">${t('允许一次', 'Allow Once')}</button>
            </div>
          </div>`).join('')}</div>`
      : '';

    const steps = Array.isArray(agent.steps) ? agent.steps : [];
    const stepsHtml = steps.length
      ? `<ol class="ab-timeline">${steps.slice().reverse().map((st) => {
          const pm = PHASE_LABEL[st.phase] || { zh: st.phase || '步骤', en: st.phase || 'Step' };
          const stCls = st.status === 'failed' ? 'is-err' : (st.status === 'awaiting_approval' || st.status === 'paused' ? 'is-warn' : 'is-ok');
          return `<li class="ab-tl-item ${stCls}">
            <div class="ab-tl-head">
              <span class="ab-tl-seq">#${Number(st.seq || 0)}</span>
              <strong class="ab-tl-phase">${escHtml(t(pm.zh, pm.en))}</strong>
              <span class="ab-tl-time">${escHtml(fmtClock(st.ts))}${st.duration_ms ? ' · ' + fmtDuration(st.duration_ms) : ''}</span>
            </div>
            <div class="ab-tl-body">${escHtml(st.summary || '')}</div>
            ${st.detail ? `<div class="ab-tl-detail">${escHtml(st.detail)}</div>` : ''}
          </li>`;
        }).join('')}</ol>`
      : `<div class="ab-empty-sub">${t('暂无步骤记录', 'No step events recorded yet')}</div>`;

    const filesHtml = Array.isArray(agent.files) && agent.files.length
      ? `<div class="ab-insp-sec"><h4>${t('涉及文件', 'Changed Files')}</h4><div class="ab-file-chips">${agent.files.map((f) => `<code>${escHtml(f)}</code>`).join('')}</div></div>`
      : '';

    const outputHtml = (agent.error || agent.reply)
      ? `<div class="ab-insp-sec"><h4>${agent.error ? t('错误 / 阻断原因', 'Error / Halt Reason') : t('最终输出', 'Output')}</h4><pre class="ab-output${agent.error ? ' is-err' : ''}">${escHtml((agent.error || agent.reply).slice(0, 4000))}</pre></div>`
      : '';

    return `<div class="ab-inspector-body">
      <div class="ab-insp-hdr">
        <div>
          <div class="ab-insp-title">
            <span class="ab-dot" style="background:${escHtml(agent.color || '#3b82f6')}"></span>
            <h3>${escHtml(agent.label || agent.id)}</h3>
            ${renderStatusBadge(agent.status)}
          </div>
          <div class="ab-insp-goal">${escHtml(agent.goal || '')}</div>
        </div>
        <div class="ab-insp-meta">${fmtDuration(agent.duration_ms)} · ${t(`${steps.length} 条记录`, `${steps.length} events`)}</div>
      </div>
      ${routeHtml}
      ${stageHtml}
      ${previewHtml}
      ${approvalHtml}
      ${filesHtml}
      ${outputHtml}
      <div class="ab-insp-sec">
        <h4>${t('完整执行过程（最新在上）', 'Full Execution Timeline (Newest First)')}</h4>
        ${stepsHtml}
      </div>
    </div>`;
  }

  function renderSpawnDrawer(snap) {
    const winOpts = (state.windows || []).slice(0, 40).map((w) => {
      const label = `${w.app || 'App'}${w.title ? ' — ' + String(w.title).slice(0, 40) : ''} (#${w.hwnd})`;
      return `<option value="${escHtml(w.hwnd)}">${escHtml(label)}</option>`;
    }).join('');
    const nodes = Array.isArray(snap?.remote_nodes) ? snap.remote_nodes : [];
    const nodeOpts = nodes.map((n) => `<option value="${escHtml(n.node_id)}">${escHtml(`${n.name} (${n.platform})${n.healthy ? '' : ' · 未探活'}`)}</option>`).join('');
    const curProv = (typeof selectedProvider === 'string' && selectedProvider) ? selectedProvider : 'openai';
    const curModel = (typeof selectedModel === 'string' && selectedModel) ? selectedModel : 'gpt-4o';
    return `<section class="ab-drawer" id="boardSpawnDrawer">
      <div class="ab-drawer-hdr">
        <strong>${t('启动并行桌面鼠标 Worker / 一句话多窗口拆解', 'Spawn Parallel Cursor Worker / Multi-Window Cluster Dispatch')}</strong>
        <button type="button" class="ab-mini-btn" data-ab-drawer="">${t('收起', 'Close')}</button>
      </div>
      <form class="ab-form" id="abClusterPromptForm">
        <h4>${t('一句话自动拆解多窗口并行执行（MC-12）', 'Natural-Language Multi-Window Parallel Dispatch (MC-12)')}</h4>
        <div class="ab-form-row">
          <label><span>${t('并行指令', 'Multi-Window Prompt')}</span><input type="text" name="prompt" required placeholder="${t('例如：同时在 Chrome 中查季度报表，在 TextEdit 中写摘要', 'e.g. In parallel, search Q4 in Chrome and write notes in TextEdit')}"></label>
          <input type="hidden" name="provider" value="${escHtml(curProv)}">
          <input type="hidden" name="model" value="${escHtml(curModel)}">
        </div>
        <div class="ab-form-foot">
          <button type="submit" class="ab-btn is-primary">${t('自动拆解并并行启动', 'Decompose & Launch Cluster')}</button>
        </div>
      </form>
      <form class="ab-form" id="abSpawnForm">
        <h4>${t('单路精细指定窗口 / 远程容器节点', 'Single Parallel Worker (Local Window or Remote Node)')}</h4>
        <div class="ab-form-row">
          <label><span>${t('选择目标窗口（每个 Worker 绑定独立窗口并行跑）', 'Target Window (each worker locks its own window)')}</span>
            <select name="hwnd"><option value="0">${t('按下方应用名自动打开 / 定位…', 'Auto-launch or match by app name below…')}</option>${winOpts}</select>
          </label>
          <label><span>${t('执行节点（本机 / 远程 Docker·VM）', 'Execution Node (Local / Remote)')}</span>
            <select name="node_id"><option value="">${t('本机桌面（默认）', 'Local Desktop (Default)')}</option>${nodeOpts}</select>
          </label>
        </div>
        <div class="ab-form-row">
          <label><span>${t('或输入应用名（可选）', 'Or App Name (optional)')}</span><input type="text" name="app" placeholder="Chrome / Notepad / TextEdit / Excel"></label>
          <label><span>${t('光标名称（可选）', 'Cursor Label')}</span><input type="text" name="label" placeholder="Cursor #1 · 查资料"></label>
        </div>
        <label><span>${t('执行目标', 'Task Goal')}</span><input type="text" name="goal" required placeholder="${t('例如：打开搜索框输入季度报表并查看结果', 'e.g. Open search box, type Q4 report, and summarize results')}"></label>
        <div class="ab-form-row">
          <label><span>Provider</span><input type="text" name="provider" value="${escHtml(curProv)}"></label>
          <label><span>Model</span><input type="text" name="model" value="${escHtml(curModel)}"></label>
          <label class="ab-check"><input type="checkbox" name="computer_images"><span>${t('允许发送目标窗口脱敏截图', 'Allow redacted window screenshots')}</span></label>
        </div>
        <div class="ab-form-foot">
          <button type="submit" class="ab-btn is-primary">${t('立即启动并行 Worker', 'Launch Parallel Worker')}</button>
        </div>
      </form>
    </section>`;
  }

  function renderRemoteNodesDrawer(snap) {
    const nodes = Array.isArray(snap?.remote_nodes) ? snap.remote_nodes : [];
    const rowsHtml = nodes.length
      ? nodes.map((n) => `<div class="ab-key-row">
          <div class="ab-key-main">
            <span class="ab-status ${n.healthy ? 'is-ok' : 'is-warn'}">${n.healthy ? t('在线', 'Online') : t('未验证', 'Unchecked')}</span>
            <strong>${escHtml(n.name || n.node_id)}</strong>
            <code>${escHtml(n.platform || 'docker-xvfb')}</code>
            <code>${escHtml(n.base_url || '')}</code>
            ${n.token_masked ? `<span class="ab-chip">${escHtml(n.token_masked)}</span>` : ''}
          </div>
          <div class="ab-key-stats">
            ${n.last_rtt_ms ? `<span>RTT ${Math.round(n.last_rtt_ms)}ms</span>` : ''}
            ${n.last_error ? `<span class="is-warn">${escHtml(String(n.last_error).slice(0, 40))}</span>` : ''}
            <button type="button" class="ab-mini-btn" data-ab-node-probe="${escHtml(n.node_id)}">${t('探活', 'Probe')}</button>
            <button type="button" class="ab-mini-btn is-danger" data-ab-node-del="${escHtml(n.node_id)}">${t('删除', 'Delete')}</button>
          </div>
        </div>`).join('')
      : `<div class="ab-empty-sub">${t('尚未注册远程桌面节点。在 Docker+Xvfb、Windows Sandbox 或 macOS VM 中运行 scripts/ccode_remote_node.py 并添加到此处，即可实现 10+ 路真并行零焦点冲突。', 'No remote nodes registered yet. Run scripts/ccode_remote_node.py inside Docker+Xvfb / VM / Windows Sandbox and register it here for 10+ conflict-free parallel desktops.')}</div>`;

    return `<section class="ab-drawer" id="boardRemoteNodesDrawer">
      <div class="ab-drawer-hdr">
        <strong>${t('远程真并行桌面节点（Docker+Xvfb / VM / Sandbox · MC-18）', 'Remote Parallel Desktop Nodes (Docker+Xvfb / VM / Sandbox · MC-18)')}</strong>
        <button type="button" class="ab-mini-btn" data-ab-drawer="">${t('收起', 'Close')}</button>
      </div>
      <div class="ab-key-list">${rowsHtml}</div>
      <form class="ab-form" id="abAddNodeForm">
        <h4>${t('注册远程桌面节点', 'Register Remote Desktop Node')}</h4>
        <div class="ab-form-row">
          <label><span>${t('节点名称', 'Node Name')}</span><input type="text" name="name" required placeholder="Docker-Xvfb-01"></label>
          <label><span>${t('平台类型', 'Platform')}</span>
            <select name="platform">
              <option value="docker-xvfb">docker-xvfb</option>
              <option value="windows-sandbox">windows-sandbox</option>
              <option value="macos-vm">macos-vm</option>
              <option value="linux-x11">linux-x11</option>
            </select>
          </label>
        </div>
        <div class="ab-form-row">
          <label><span>${t('节点 URL', 'Node Base URL')}</span><input type="url" name="base_url" required placeholder="http://127.0.0.1:9333"></label>
          <label><span>${t('Bearer Token（可选）', 'Bearer Token (optional)')}</span><input type="password" name="token" placeholder="node-secret"></label>
        </div>
        <div class="ab-form-foot"><button type="submit" class="ab-btn is-primary">${t('注册远程节点', 'Register Node')}</button></div>
      </form>
    </section>`;
  }

  function renderKeyPoolDrawer(snap) {
    const kp = snap?.key_pool || { config: {}, keys: [], summary: {} };
    const cfg = kp.config || {};
    const keys = Array.isArray(kp.keys) ? kp.keys : [];
    const rowsHtml = keys.length
      ? keys.map((k) => `<div class="ab-key-row">
          <div class="ab-key-main">
            <span class="ab-status ${k.healthy ? 'is-ok' : 'is-warn'}">${k.healthy ? t('健康', 'Healthy') : t(`冷却 ${k.cooldown_remaining_s}s`, `Cooldown ${k.cooldown_remaining_s}s`)}</span>
            <strong>${escHtml(k.label)}</strong>
            <code>${escHtml(k.provider)}</code>
            <span class="ab-chip">${escHtml(k.role)}</span>
            <code>${escHtml(k.masked || '—')}</code>
          </div>
          <div class="ab-key-stats">
            <span>${t('并发', 'In-flight')} ${k.in_flight}</span>
            <span>${t('延迟', 'EWMA')} ${Math.round(k.ewma_latency_ms || 0)}ms</span>
            <span>429: ${k.rate_limits || 0}</span>
            <span>RPM ${Math.round((k.rpm_available_ratio || 0) * 100)}%</span>
            ${!k.healthy ? `<button type="button" class="ab-mini-btn" data-ab-key-reset="${escHtml(k.key_id)}">${t('解除冷却', 'Reset')}</button>` : ''}
            <button type="button" class="ab-mini-btn is-danger" data-ab-key-del="${escHtml(k.key_id)}">${t('删除', 'Delete')}</button>
          </div>
        </div>`).join('')
      : `<div class="ab-empty-sub">${t('尚未添加多 Key 槽位（当前自动回退到设置页单 Key）。添加 2+ 把 Key 即可开启并发防 429 自动熔断切换。', 'No pooled keys yet (falling back to single saved key). Add 2+ keys for concurrent failover.')}</div>`;

    return `<section class="ab-drawer" id="boardKeyPoolDrawer">
      <div class="ab-drawer-hdr">
        <strong>${t('多 API Key 池 & 快慢双模路由配置', 'Multi-API-Key Pool & Fast/Slow Dual-Channel Routing')}</strong>
        <button type="button" class="ab-mini-btn" data-ab-drawer="">${t('收起', 'Close')}</button>
      </div>
      <div class="ab-key-list">${rowsHtml}</div>
      <form class="ab-form" id="abAddKeyForm">
        <h4>${t('新增 API Key 槽位（本地加密保存）', 'Add API Key Slot (Encrypted Locally)')}</h4>
        <div class="ab-form-row">
          <label><span>Provider</span>
            <select name="provider">
              <option value="openai">openai</option>
              <option value="gemini">gemini</option>
              <option value="deepseek">deepseek</option>
              <option value="groq">groq</option>
              <option value="custom">custom</option>
              <option value="ollama">ollama</option>
            </select>
          </label>
          <label><span>${t('通道角色', 'Role')}</span>
            <select name="role">
              <option value="fast">${t('快通道 (视觉定位/执行)', 'Fast (Grounding/Act)')}</option>
              <option value="slow">${t('慢通道 (规划/纠错)', 'Slow (Plan/Recovery)')}</option>
              <option value="both">${t('通用 (Both)', 'Both')}</option>
            </select>
          </label>
          <label><span>${t('备注名', 'Label')}</span><input type="text" name="label" placeholder="Fast-A1"></label>
        </div>
        <div class="ab-form-row">
          <label><span>API Key</span><input type="password" name="api_key" placeholder="sk-... / AIza..."></label>
          <label><span>${t('专属模型（可选）', 'Model Override')}</span><input type="text" name="model" placeholder="gemini-2.5-flash / gpt-4o-mini"></label>
          <label><span>RPM</span><input type="number" name="rpm_limit" value="60" min="1" max="5000"></label>
        </div>
        <div class="ab-form-foot"><button type="submit" class="ab-btn is-primary">${t('添加 Key 到池中', 'Add Key to Pool')}</button></div>
      </form>
      <form class="ab-form" id="abDualConfigForm">
        <h4>${t('快慢双模与低延迟参数', 'Fast/Slow Dual-Channel & Low-Latency Tuning')}</h4>
        <div class="ab-form-row">
          <label class="ab-check"><input type="checkbox" name="enabled" ${cfg.enabled ? 'checked' : ''}><span>${t('启用快慢双模与多 Key 路由', 'Enable Dual-Channel & Key Pool Routing')}</span></label>
          <label class="ab-check"><input type="checkbox" name="enable_action_chunking" ${cfg.enable_action_chunking !== false ? 'checked' : ''}><span>${t('启用 Action Chunking 批量动作', 'Enable Action Chunking')}</span></label>
          <label class="ab-check"><input type="checkbox" name="enable_som" ${cfg.enable_som ? 'checked' : ''}><span>${t('启用本地 SoM 预标框', 'Enable Local SoM Grounding')}</span></label>
          <label><span>${t('最大并行鼠标数', 'Max Parallel Workers')}</span><input type="number" name="max_parallel_workers" value="${Number(cfg.max_parallel_workers || 3)}" min="1" max="12"></label>
        </div>
        <div class="ab-form-row">
          <label><span>${t('快通道 Provider', 'Fast Provider')}</span><input type="text" name="fast_provider" value="${escHtml(cfg.fast_provider || '')}" placeholder="gemini / openai / custom"></label>
          <label><span>${t('快通道 Model', 'Fast Model')}</span><input type="text" name="fast_model" value="${escHtml(cfg.fast_model || '')}" placeholder="gemini-2.5-flash / gpt-4o-mini"></label>
          <label><span>${t('慢通道 Provider', 'Slow Provider')}</span><input type="text" name="slow_provider" value="${escHtml(cfg.slow_provider || '')}" placeholder="openai / gemini"></label>
          <label><span>${t('慢通道 Model', 'Slow Model')}</span><input type="text" name="slow_model" value="${escHtml(cfg.slow_model || '')}" placeholder="gpt-4o / gemini-2.5-pro"></label>
        </div>
        <div class="ab-form-foot"><button type="submit" class="ab-btn">${t('保存路由配置', 'Save Routing Config')}</button></div>
      </form>
    </section>`;
  }

  function render(preserveDrawer = false) {
    if (typeof document === 'undefined') return;
    const root = document.getElementById('agentBoardView');
    if (!root) return;
    const snap = state.snapshot || { summary: {}, workers: [], subagents: [], key_pool: { summary: {}, keys: [], config: {} } };
    const sum = snap.summary || {};
    const agents = filteredAgents(snap);
    const all = allAgents(snap);

    const selected = agents.find((a) => a.id === state.selectedId) || agents[0] || null;
    if (selected) state.selectedId = selected.id;

    const filterDefs = [
      ['all', `${t('全部', 'All')} (${all.length})`],
      ['desktop', `${t('桌面鼠标集群', 'Desktop Cursors')} (${(snap.workers || []).length})`],
      ['subagents', `${t('子代理', 'Subagents')} (${(snap.subagents || []).length})`],
      ['active', t('进行中', 'Active')],
      ['attention', t('待审批 / 异常', 'Attention')],
    ];

    const remoteNodes = Array.isArray(snap.remote_nodes) ? snap.remote_nodes : [];
    const drawerHtml = state.drawer === 'spawn'
      ? renderSpawnDrawer(snap)
      : (state.drawer === 'keys'
        ? renderKeyPoolDrawer(snap)
        : (state.drawer === 'nodes' ? renderRemoteNodesDrawer(snap) : ''));

    const html = `<div class="ab-shell">
      <header class="ab-header">
        <div class="ab-hdr-left">
          <span class="ui-symbol">${window.CCodeUI.icon('board')}</span>
          <div><h2>${t('Agent 与多鼠标集群看板', 'Agent & Multi-Cursor Cluster Board')}</h2>
          <p>${t('查看并行任务、执行轨迹和待审批操作。', 'Track parallel tasks, inspect individual steps and review pending approvals.')}</p></div>
        </div>
        <div class="ab-hdr-actions">
          <button type="button" class="ab-btn is-primary" data-ab-drawer="spawn">${window.CCodeUI.icon('plus')}${t('新建并行鼠标', 'New Cursor Worker')}</button>
          <button type="button" class="ab-btn" data-ab-drawer="keys">${t('密钥与路由', 'Key Pool & Routing')} (${Number(sum.healthy_keys || 0)}/${Number(sum.total_keys || 0)})</button>
          <button type="button" class="ab-btn" data-ab-drawer="nodes">${t('远程节点', 'Remote Nodes')} (${remoteNodes.length})</button>
          <button type="button" class="ab-btn" data-ab-refresh="1">${window.CCodeUI.icon('refresh')}${t('刷新', 'Refresh')}</button>
          <button type="button" class="ab-btn is-danger" data-ab-estop="${snap.emergency_stopped ? 'reset' : 'stop'}">${snap.emergency_stopped ? t('解除急停', 'Reset E-Stop') : t('全局急停', 'E-Stop All')}</button>
        </div>
      </header>

      <div class="ab-kpi-row">
        <div class="ab-kpi"><span>${window.CCodeUI.icon('cursor')}${t('活跃鼠标', 'Active Cursors')}</span><strong>${Number(sum.active_workers || 0)} <small>/ ${Number(sum.total_workers || 0)}</small></strong></div>
        <div class="ab-kpi"><span>${window.CCodeUI.icon('branch')}${t('活跃子代理', 'Active Subagents')}</span><strong>${Number(sum.active_subagents || 0)} <small>/ ${Number(sum.total_subagents || 0)}</small></strong></div>
        <div class="ab-kpi${Number(sum.pending_approvals || 0) > 0 ? ' is-warn' : ''}"><span>${window.CCodeUI.icon('clock')}${t('待审批', 'Pending Approvals')}</span><strong>${Number(sum.pending_approvals || 0)}</strong></div>
        <div class="ab-kpi${Number(sum.cooling_keys || 0) > 0 ? ' is-warn' : ''}"><span>${window.CCodeUI.icon('key')}${t('API Key 池', 'API Key Pool')}</span><strong>${Number(sum.healthy_keys || 0)} ${t('健康', 'OK')} <small>· ${Number(sum.cooling_keys || 0)} ${t('冷却', 'cool')} · ${Number(sum.failovers || 0)} ${t('切换', 'sw')}</small></strong></div>
      </div>

      ${drawerHtml}
      ${state.error ? `<div class="ab-error">${escHtml(state.error)}</div>` : ''}

      <div class="ab-filters" role="group" aria-label="${t('筛选任务', 'Filter tasks')}">
        ${filterDefs.map(([k, lbl]) => `<button type="button" class="ab-filter${state.filter === k ? ' is-active' : ''}" data-ab-filter="${k}" aria-pressed="${state.filter === k}">${escHtml(lbl)}</button>`).join('')}
      </div>

      <div class="ab-split">
        <div class="ab-grid">
          ${agents.length
            ? agents.map((a) => renderCard(a, selected && a.id === selected.id)).join('')
            : `<div class="ab-grid-empty ui-empty">
                <span class="ui-symbol">${window.CCodeUI.icon(all.length ? 'search' : 'branch')}</span>
                <strong>${all.length ? t('没有匹配的任务', 'No matching tasks') : t('暂无运行中的任务', 'No active tasks')}</strong>
                <p>${all.length
                  ? t('切换到「全部」查看其他任务。', 'Select All to see other tasks.')
                  : t('新建并行鼠标，或在对话中启动子代理。任务的进度和审批请求会显示在这里。', 'Create a cursor worker or start a subagent in chat. Progress and approval requests will appear here.')}</p>
                ${all.length ? `<button class="ab-btn" data-ab-filter="all">${t('查看全部任务', 'View all tasks')}</button>` : ''}
              </div>`}
        </div>
        ${selected ? `<aside class="ab-inspector" id="abInspector">${renderInspector(selected)}</aside>` : ''}
      </div>
    </div>`;
    // Leave the actual open form mounted: polling must not reset focus, IME or drafts.
    const drawer = preserveDrawer && state.drawer && root.querySelector?.('.ab-drawer');
    if (drawer) {
      const template = document.createElement('template');
      template.innerHTML = html;
      const next = template.content.querySelector('.ab-drawer');
      if (next && next.id === drawer.id) {
        while (drawer.previousSibling) drawer.previousSibling.remove();
        while (drawer.nextSibling) drawer.nextSibling.remove();
        const nodes = [...next.parentElement.childNodes];
        const at = nodes.indexOf(next);
        drawer.before(...nodes.slice(0, at));
        drawer.after(...nodes.slice(at + 1));
        return;
      }
    }
    root.innerHTML = html;
  }

  async function readJson(url) {
    const response = await fetch(url, {signal: globalThis.AbortSignal?.timeout?.(8000)});
    if (!response.ok) throw new Error('HTTP ' + response.status);
    return response.json();
  }

  async function refresh(loadWindows = false, background = false) {
    stopPoll();
    const seq = ++state.reqSeq;
    state.loading = true;
    try {
      const [snap, winRes] = await Promise.all([
        readJson('/api/agent-board'),
        loadWindows && state.drawer === 'spawn'
          ? readJson('/api/computer/windows').catch(() => ({ windows: [] }))
          : null,
      ]);
      if (seq !== state.reqSeq) return snap;
      state.snapshot = snap;
      state.error = '';
      if (winRes && Array.isArray(winRes.windows)) state.windows = winRes.windows;
      syncNavBadge(snap);
      syncNativeClusterCursors(snap);
      if (state.active) render(background);
      return snap;
    } catch (err) {
      if (seq === state.reqSeq) {
        state.error = err?.message || t('无法获取看板状态', 'Failed to load board status');
        if (state.active) render(background);
      }
      return null;
    } finally {
      if (seq === state.reqSeq) {
        state.loading = false;
        schedulePoll();
      }
    }
  }

  function isBoardHidden() {
    if (typeof document !== 'undefined' && document.hidden) return true;
    return Boolean(globalThis.CCodeIdleManager?.isHidden?.());
  }

  function stopPoll() {
    if (state.pollTimer && typeof clearTimeout === 'function') clearTimeout(state.pollTimer);
    state.pollTimer = null;
  }

  function schedulePoll() {
    stopPoll();
    if (typeof setTimeout !== 'function') return;
    if (isBoardHidden()) return;
    const sum = state.snapshot?.summary || {};
    const activeWorkers = Number(sum.active_workers || 0);
    const busy = activeWorkers + Number(sum.active_subagents || 0) + Number(sum.pending_approvals || 0) > 0;
    if (!state.active && !activeWorkers) return;
    const delay = state.error ? 3500 : !state.active ? 800 : activeWorkers ? 650 : busy ? 1200 : 3500;
    state.pollTimer = setTimeout(() => void refresh(false, true), delay);
  }

  function handleBoardVisibilityChange() {
    if (isBoardHidden()) {
      stopPoll();
      return;
    }
    const activeWorkers = Number(state.snapshot?.summary?.active_workers || 0);
    if (state.active || activeWorkers > 0) {
      void refresh(false, true);
    }
  }

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('visibilitychange', handleBoardVisibilityChange);
  }

  function setActive(active) {
    state.active = Boolean(active);
    if (state.active) {
      render();
      void refresh(true);
    } else {
      schedulePoll();
    }
  }

  async function postJson(url, body, method = 'POST') {
    const r = await fetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.ok === false) throw new Error(d.detail || d.error || (r.ok
      ? t('操作未确认，请检查状态', 'Action not confirmed. Check status.') : 'HTTP ' + r.status));
    return d;
  }

  function bindEvents() {
    if (typeof document === 'undefined') return;
    const root = document.getElementById('agentBoardView');
    if (!root || root.dataset.abBound) return;
    root.dataset.abBound = '1';

    root.addEventListener('click', async (ev) => {
      const btn = ev.target.closest?.('button');
      if (btn) {
        try {
          if (btn.dataset.abFilter) {
            state.filter = btn.dataset.abFilter;
            render();
            return;
          }
          if (btn.dataset.abDrawer !== undefined) {
            state.drawer = state.drawer === btn.dataset.abDrawer ? '' : btn.dataset.abDrawer;
            if (state.drawer === 'spawn') await refresh(true);
            else render();
            return;
          }
          if (btn.dataset.abRefresh) {
            await refresh(true);
            return;
          }
          if (btn.dataset.abEstop) {
            if (btn.dataset.abEstop === 'reset') {
              const result = await globalThis.ccodeComputerResetStop();
              if (result) notify(t('已解除全局急停', 'Emergency stop cleared'), 'ok');
            } else {
              await globalThis.ccodeComputerEmergencyStop('看板触发全局急停');
            }
            await refresh(false);
            return;
          }
          if (btn.dataset.abWorkerAct && btn.dataset.workerId) {
            ev.stopPropagation();
            await postJson(`/api/computer/workers/${encodeURIComponent(btn.dataset.workerId)}/control`, {
              action: btn.dataset.abWorkerAct,
            });
            await refresh(false);
            return;
          }
          if (btn.dataset.abSaAct && btn.dataset.saId) {
            ev.stopPropagation();
            await postJson(`/api/subagents/${encodeURIComponent(btn.dataset.saId)}/control`, {
              action: btn.dataset.abSaAct,
            });
            await refresh(false);
            return;
          }
          if (btn.dataset.abApprove && btn.dataset.token) {
            await postJson('/api/computer/approval', {
              token: btn.dataset.token,
              decision: btn.dataset.abApprove,
            });
            await refresh(false);
            return;
          }
          if (btn.dataset.abKeyReset) {
            await postJson(`/api/computer/key-pool/keys/${encodeURIComponent(btn.dataset.abKeyReset)}/reset`, {});
            notify(t('已重置 Key 冷却状态', 'Key cooldown cleared'), 'ok');
            await refresh(false);
            return;
          }
          if (btn.dataset.abKeyDel) {
            await postJson(`/api/computer/key-pool/keys/${encodeURIComponent(btn.dataset.abKeyDel)}`, undefined, 'DELETE');
            notify(t('已移除 API Key', 'API Key removed'), 'ok');
            await refresh(false);
            return;
          }
          if (btn.dataset.abNodeProbe) {
            const res = await postJson(`/api/computer/remote-nodes/${encodeURIComponent(btn.dataset.abNodeProbe)}/probe`, {});
            notify(res?.ok ? t('远程节点在线，探活成功', 'Remote node online') : t('远程节点暂不可达', 'Remote node unreachable'), res?.ok ? 'ok' : 'err');
            await refresh(false);
            return;
          }
          if (btn.dataset.abNodeDel) {
            await postJson(`/api/computer/remote-nodes/${encodeURIComponent(btn.dataset.abNodeDel)}`, undefined, 'DELETE');
            notify(t('已移除远程桌面节点', 'Remote node removed'), 'ok');
            await refresh(false);
            return;
          }
        } catch (err) {
          notify(err?.message || t('操作失败', 'Action failed'), 'err');
        }
        return;
      }

      const card = ev.target.closest?.('[data-ab-select]');
      if (card) {
        state.selectedId = card.dataset.abSelect;
        render();
      }
    });

    root.addEventListener('submit', async (ev) => {
      const form = ev.target;
      if (!form || !form.id) return;
      ev.preventDefault();
      try {
        if (form.id === 'abClusterPromptForm') {
          const fd = new FormData(form);
          const res = await postJson('/api/computer/cluster/dispatch', {
            conversation_id: typeof conversationId === 'string' && conversationId || 'default',
            prompt: String(fd.get('prompt') || '').trim(),
            provider: String(fd.get('provider') || 'openai').trim(),
            model: String(fd.get('model') || 'gpt-4o').trim(),
            wait: false,
          });
          state.drawer = '';
          if (res?.workers?.[0]?.id) state.selectedId = res.workers[0].id;
          notify(t(`已并行启动 ${Number(res?.spawned || 0)} 路鼠标 Worker`, `Launched ${Number(res?.spawned || 0)} parallel workers`), 'ok');
          await refresh(false);
        } else if (form.id === 'abSpawnForm') {
          const fd = new FormData(form);
          const payload = {
            hwnd: Number(fd.get('hwnd') || 0),
            node_id: String(fd.get('node_id') || '').trim(),
            app: String(fd.get('app') || '').trim(),
            label: String(fd.get('label') || '').trim(),
            goal: String(fd.get('goal') || '').trim(),
            provider: String(fd.get('provider') || 'openai').trim(),
            model: String(fd.get('model') || 'gpt-4o').trim(),
            computer_images: fd.get('computer_images') === 'on',
          };
          payload.conversation_id = typeof conversationId === 'string' && conversationId || 'default';
          const res = await postJson('/api/computer/workers/spawn', payload);
          state.drawer = '';
          if (res?.worker?.id) state.selectedId = res.worker.id;
          notify(t(`已启动 ${res?.worker?.label || '并行鼠标 Worker'}`, 'Parallel worker started'), 'ok');
          await refresh(false);
        } else if (form.id === 'abAddNodeForm') {
          const fd = new FormData(form);
          await postJson('/api/computer/remote-nodes', {
            name: String(fd.get('name') || '').trim(),
            platform: String(fd.get('platform') || 'docker-xvfb').trim(),
            base_url: String(fd.get('base_url') || '').trim(),
            token: String(fd.get('token') || '').trim(),
          });
          notify(t('远程桌面节点已注册', 'Remote node registered'), 'ok');
          await refresh(false);
        } else if (form.id === 'abAddKeyForm') {
          const fd = new FormData(form);
          await postJson('/api/computer/key-pool/keys', {
            provider: String(fd.get('provider') || 'openai'),
            role: String(fd.get('role') || 'fast'),
            label: String(fd.get('label') || ''),
            api_key: String(fd.get('api_key') || ''),
            model: String(fd.get('model') || ''),
            rpm_limit: Number(fd.get('rpm_limit') || 60),
          });
          notify(t('API Key 已加密加入路由池', 'API key added to pool'), 'ok');
          await refresh(false);
        } else if (form.id === 'abDualConfigForm') {
          const fd = new FormData(form);
          await postJson('/api/computer/key-pool/config', {
            enabled: fd.get('enabled') === 'on',
            enable_action_chunking: fd.get('enable_action_chunking') === 'on',
            enable_som: fd.get('enable_som') === 'on',
            max_parallel_workers: Number(fd.get('max_parallel_workers') || 3),
            fast_provider: String(fd.get('fast_provider') || '').trim(),
            fast_model: String(fd.get('fast_model') || '').trim(),
            slow_provider: String(fd.get('slow_provider') || '').trim(),
            slow_model: String(fd.get('slow_model') || '').trim(),
          });
          notify(t('快慢双模与并发配置已保存', 'Routing configuration saved'), 'ok');
          await refresh(false);
        }
      } catch (err) {
        notify(err?.message || t('提交失败', 'Submit failed'), 'err');
      }
    });
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('DOMContentLoaded', bindEvents);
  }

  globalThis.ccodeAgentBoard = {
    setActive,
    refresh,
    renderSnapshot(snap) {
      state.snapshot = snap;
      syncNavBadge(snap);
      syncNativeClusterCursors(snap);
      render();
    },
    setFilter(f) {
      state.filter = f;
      render();
    },
    select(id) {
      state.selectedId = id;
      render();
    },
    openDrawer(name) {
      state.drawer = name || '';
      render();
    },
    getState() {
      return { ...state };
    },
  };
})();

/* One assistant turn, one activity timeline, one answer. */
let turnStartTs = null;
let harnessTurn = null;
const HS_OUTPUT_MAX_CHARS = 8000;
function workspaceFolderIcon(open = false) {
  const face = open
    ? '<rect x="4" y="7" width="15" height="9" rx="1.5" fill="#eef5ff"/><path fill="var(--folder-face)" d="M2 18l2.4-7A2.2 2.2 0 0 1 6.5 9.5H21a1.6 1.6 0 0 1 1.55 2.05L20.6 18a3 3 0 0 1-2.9 2.1H4.4A2.4 2.4 0 0 1 2 18Z"/>'
    : '<path fill="var(--folder-face)" d="M2 10a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v7.5a2.5 2.5 0 0 1-2.5 2.5h-15A2.5 2.5 0 0 1 2 17.5Z"/>';
  return '<svg class="workspace-folder cvt-dir-ico' + (open ? ' is-open' : '') + '" viewBox="0 0 24 24" width="18" height="18" stroke="none" aria-hidden="true">' +
    '<path fill="var(--folder-back)" d="M2 6a2.5 2.5 0 0 1 2.5-2.5h4.2a3 3 0 0 1 2.1.9L12.5 6H19a3 3 0 0 1 3 3v2l-4 9H4.5A2.5 2.5 0 0 1 2 17.5Z"/>' + face + '</svg>';
}

const harnessIcons = {
  book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M2 4h6a4 4 0 0 1 4 4v13a3 3 0 0 0-3-3H2z"/><path d="M22 4h-6a4 4 0 0 0-4 4v13a3 3 0 0 1 3-3h7z"/></svg>',
  file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>',
  folder: workspaceFolderIcon(),
  folderOpen: workspaceFolderIcon(true),
  tool: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="m5 7 5 5-5 5m9 0h5"/></svg>',
  edit: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  system: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m9 12 2 2 4-4"/></svg>',
  globe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>',
  browser: '<svg class="hs-svg is-browser" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="M3 9h18"/><circle cx="6.5" cy="6.5" r="0.7" fill="currentColor" stroke="none"/><circle cx="9.2" cy="6.5" r="0.7" fill="currentColor" stroke="none"/></svg>',
  desktop: '<svg class="hs-svg is-desktop" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/><path d="m11 8 4.5 2.4-2 .6-.8 2L11 8z" fill="currentColor" stroke="none"/></svg>',
  subagent: '<svg class="hs-svg is-subagent" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="8" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M6 8.5v7M8.5 6H12a4 4 0 0 1 4 4v0"/></svg>',
  bgTerminal: '<svg class="hs-svg is-bgterm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2.5"/><path d="m7 10 3 2.5-3 2.5M12.5 15h4"/></svg>',
  attachment: '<svg class="hs-svg is-attach" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>',
  plugin: '<svg class="hs-svg is-mcp" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 4.5a2 2 0 1 1 4 0V7h1.5a1 1 0 0 1 1 1v4h-2a2 2 0 1 0 0 4h2v4a1 1 0 0 1-1 1h-4v-2a2 2 0 1 0-4 0v2H8a1 1 0 0 1-1-1v-4H5a2 2 0 1 1 0-4h2V8a1 1 0 0 1 1-1h4V4.5"/></svg>',
  officeWord: '<span class="hs-doc-ico is-word" aria-hidden="true">W</span>',
  officeExcel: '<span class="hs-doc-ico is-excel" aria-hidden="true">X</span>',
  officePpt: '<span class="hs-doc-ico is-ppt" aria-hidden="true">P</span>',
  officePdf: '<span class="hs-doc-ico is-pdf" aria-hidden="true">PDF</span>',
  officeDoc: '<span class="hs-doc-ico is-doc" aria-hidden="true">DOC</span>',
  sliders: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M2 14h4M10 8h4M18 16h4"/></svg>',
  plan: '<svg class="hp-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/></svg>',
  chevron: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m8 5 7 7-7 7"/></svg>',
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/></svg>'
};
function stepIconFor(step) {
  const tool = String(step?.tool || '');
  const meta = extractStepMeta(step);
  const target = shortTargetName(meta.path || step?.path || step?.summary || '');
  if (['host_file_read', 'project_file_read', 'project_file_outline', 'project_file_write', 'project_file_patch', 'analyze_file', 'analyze_document', 'analyze_image'].includes(tool)) {
    return target ? changeFileIcon(target) : (['project_file_write', 'project_file_patch'].includes(tool) ? harnessIcons.edit : harnessIcons.file);
  }
  if (['host_folder_read', 'host_file_list'].includes(tool)) return harnessIcons.folder;
  if (['project_file_search', 'search_string', 'list_strings'].includes(tool)) return harnessIcons.search;
  if (step?.verification) return harnessIcons.check;
  if (tool === 'builtin_browser' || tool.startsWith('browser_') || step?.type === 'browser') return harnessIcons.browser;
  if (tool === 'computer_use' || tool === 'computer_use_task' || step?.type === 'computer') return harnessIcons.desktop;
  if (tool === 'invoke_subagent' || tool.startsWith('subagent_') || tool === 'kill_subagent' || tool === 'send_subagent_message' || step?.type === 'subagent') return harnessIcons.subagent;
  if (tool.startsWith('office_word')) return harnessIcons.officeWord;
  if (tool.startsWith('office_excel')) return harnessIcons.officeExcel;
  if (tool.startsWith('office_ppt')) return harnessIcons.officePpt;
  if (tool.startsWith('office_pdf')) return harnessIcons.officePdf;
  if (tool.startsWith('office_')) return harnessIcons.officeDoc;
  if (tool === 'read_attachment' || step?.type === 'attachment') return harnessIcons.attachment;
  if (tool.startsWith('mcp__')) return harnessIcons.plugin;
  if (tool === 'local_read') return step.command === 'get_system_overview' ? harnessIcons.system : harnessIcons.tool;
  if (['terminal_start', 'terminal_logs', 'terminal_stop', 'terminal_list'].includes(tool)) return harnessIcons.bgTerminal;
  if (tool === 'terminal_run' || tool.startsWith('terminal_')) return harnessIcons.tool;
  if (['host_info', 'mac_system_info', 'win_system_info'].includes(tool) || tool.startsWith('win_') || tool.startsWith('mac_')) return harnessIcons.system;
  if (['http_request', 'fingerprint', 'waf_detect', 'discover_params', 'crawl_js', 'subdomain_guess', 'port_scan', 'headers_analyze', 'cookie_analyze', 'cors_test', 'csrf_check', 'secrets_scan'].includes(tool)) return harnessIcons.globe;
  return harnessIcons.sliders;
}
function planBadgesFor(step, index) {
  const text = String(step?.summary || step?.reason || '');
  if (/check|verify|test|audit|验证|检查|测试|审计/i.test(text)) return harnessIcons.check;
  if (/optim|fix|write|edit|优化|修改|修复|写入/i.test(text)) return harnessIcons.edit;
  if (/read|analyz|inspect|读取|分析|查看|配置|硬件|系统/i.test(text)) return harnessIcons.system;
  return harnessIcons.plan;
}
function shortTargetName(raw) {
  if (globalThis.CCodeUtils?.shortTargetName) return globalThis.CCodeUtils.shortTargetName(raw);
  const clean = String(raw || '').trim().replace(/[\\/]+$/, '');
  if (!clean) return '';
  const parts = clean.split(/[\\/]/);
  return parts.length > 2 ? parts.slice(-1)[0] : clean;
}
function shortDirPath(raw) {
  if (globalThis.CCodeUtils?.shortDirPath) return globalThis.CCodeUtils.shortDirPath(raw);
  const clean = String(raw || '').trim().replace(/[\\/]+$/, '');
  if (!clean) return '';
  const winHomeMatch = clean.match(/^[A-Za-z]:[\\/]Users[\\/][^\\/]+([\\/].*)?$/i);
  if (winHomeMatch) return '~' + (winHomeMatch[1] || '');
  const homeMatch = clean.match(/^\/Users\/[^/]+(\/.*)?$/);
  if (homeMatch) return '~' + (homeMatch[1] || '');
  const tmpMatch = clean.match(/^\/(?:private\/)?var\/folders\/[^/]+\/[^/]+\/T\/([^/]+)(.*)$/);
  if (tmpMatch) return tmpMatch[1] + (tmpMatch[2] || '');
  return clean;
}
function formatStepTitle(merged, running, pending) {
  const curLang = typeof lang === 'undefined' ? 'zh' : lang;
  const tool = String(merged?.tool || '');
  const target = shortTargetName(merged?.path || merged?.summary || '');
  const reason = String(merged?.reason || merged?.summary || tool).trim();
  if (['host_file_read', 'project_file_read'].includes(tool)) {
    const file = target || reason;
    return running ? `Reading ${file}` : (curLang === 'zh' ? `Reading ${file} · ${reason}` : `Read ${file}`);
  }
  if (['host_folder_read', 'host_file_list'].includes(tool)) {
    const folder = target || reason;
    if (merged.command === 'list_user_folder') {
      return curLang === 'zh' ? (running ? '正在列出 ' : '已列出 ') + folder : (running ? 'Listing ' : 'Listed ') + folder;
    }
    return running ? `Reading ${folder}` : `Read files, ran commands · ${folder}`;
  }
  if (tool === 'project_file_write') {
    const file = target || reason;
    return running ? (curLang === 'zh' ? `正在修改 ${file}` : `Updating ${file}`) : (curLang === 'zh' ? `已修改 ${file} · ${reason}` : `Updated ${file}`);
  }
  if (tool === 'terminal_run') {
    if (merged?.verification) return (curLang === 'zh' ? '自动验证 · ' : 'Verify · ') + (merged.summary || reason);
    return (running ? (curLang === 'zh' ? '正在运行命令 · ' : 'Running command · ') : 'Read files, ran commands · ') + reason;
  }
  const operation = curLang === 'zh' ? '使用工具' : 'Use tool';
  return operation + ' · ' + reason;
}
function formatStageLabel(text) {
  const clean = String(text || '').trim();
  if (!clean) return '';
  if (/started working|已开始|正在/i.test(clean)) return clean;
  if (/^[A-Za-z0-9 _.,/-]+$/.test(clean)) return clean.replace(/\.$/, '') + ' started working';
  return clean;
}
function extractStepMeta(merged) {
  let added = merged?.added, removed = merged?.removed, startLine = merged?.start_line, endLine = merged?.end_line, path = merged?.path;
  const out = String(merged?.output || '');
  if ((added == null || !path) && out.includes('{')) {
    const jsonMatch = out.match(/\{[^\n]*\}/);
    if (jsonMatch) {
      try {
        const parsed = JSON.parse(jsonMatch[0]);
        added ??= parsed.added;
        removed ??= parsed.removed;
        startLine ??= parsed.start_line;
        endLine ??= parsed.end_line;
        path ||= parsed.path;
      } catch {}
    }
  }
  if (!startLine && out && ['host_file_read', 'project_file_read'].includes(merged?.tool)) {
    startLine = (merged?.offset ? Math.floor(merged.offset / 45) : 0) + 1;
    endLine = startLine + Math.max(1, out.split('\n').length - 1);
  }
  return {added, removed, startLine, endLine, path: path || merged?.summary || ''};
}
function escapeStepHtml(s) {
  if (globalThis.CCodeUtils?.esc) return globalThis.CCodeUtils.esc(s);
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function subagentState(status, zh) {
  const names = {queued:['排队中','Queued'], pausing:['等待安全点','Pausing'],
    paused:['已暂停','Paused'], blocked:['上游未完成','Blocked'], failed:['未通过','Failed'],
    cancelled:['已停止','Stopped'], running:['运行中','Running'], completed:['已完成','Completed']};
  return names[status]?.[zh ? 0 : 1] || '';
}

function formatStepRichHtml(merged, running, pending) {
  const curLang = typeof lang === 'undefined' ? 'zh' : lang;
  const tool = String(merged?.tool || '');
  const meta = extractStepMeta(merged);
  const file = shortTargetName(meta.path || merged?.summary || '');
  if (tool === 'local_read') {
    const cmd = merged.command && !['get_system_overview','open_target'].includes(merged.command) ? merged.command : '';
    return '<span class="hs-verb">' + escapeStepHtml(merged.summary) + '</span>' +
      (cmd ? '<span class="local-command">' + escapeStepHtml(cmd) + '</span>' : '');
  }
  if (['project_file_write', 'project_file_patch'].includes(tool) && file) {
    const verb = running ? 'Editing' : 'Edited';
    const stats = (!running && (meta.added != null || meta.removed != null))
      ? ` <span class="hc-add">+${meta.added ?? 0}</span> <span class="hc-del">-${meta.removed ?? 0}</span>`
      : '';
    return `<span class="hs-verb">${verb}</span> <button type="button" class="hs-file-pill" data-open-path="${escapeStepHtml(meta.path || file)}"><span class="hs-file-name">${escapeStepHtml(file)}</span></button>${stats}`;
  }
  if (tool === 'project_file_outline' && file) {
    const verb = running ? 'Outlining' : 'Outlined';
    const symMatch = String(merged?.output || '').match(/(\d+)\s+symbols/);
    const symBadge = (!running && symMatch) ? ` <span class="hs-line-range">${symMatch[1]} symbols</span>` : '';
    return `<span class="hs-verb">${verb}</span> <button type="button" class="hs-file-pill" data-open-path="${escapeStepHtml(meta.path || file)}"><span class="hs-file-name">${escapeStepHtml(file)}</span>${symBadge}</button>`;
  }
  if (['host_file_read', 'project_file_read'].includes(tool) && file) {
    const verb = curLang === 'zh' ? (running ? '正在读取' : '已读取') : running ? 'Reading' : 'Read';
    const range = (!running && meta.startLine && meta.endLine)
      ? ` <span class="hs-line-range">#L${meta.startLine}-${meta.endLine}</span>`
      : '';
    return `<span class="hs-verb">${verb}</span> <button type="button" class="hs-file-pill" data-open-path="${escapeStepHtml(meta.path || file)}" data-start-line="${meta.startLine || 1}" data-end-line="${meta.endLine || ''}">${''}<span class="hs-file-name">${escapeStepHtml(file)}</span>${range}</button>`;
  }
  if (['host_info', 'mac_system_info', 'win_system_info'].includes(tool)) {
    const verb = running ? (curLang === 'zh' ? '正在读取' : 'Reading') : (curLang === 'zh' ? '已读取' : 'Read');
    const detail = String(merged?.reason || (curLang === 'zh' ? '本机系统与硬件配置' : 'System & hardware specs')).trim();
    return `<span class="hs-verb">${verb}</span> <span class="hs-file-name">${escapeStepHtml(detail)}</span>`;
  }
  if (['win_process_list', 'mac_process_list'].includes(tool)) {
    const verb = running ? (curLang === 'zh' ? '正在查看' : 'Inspecting') : (curLang === 'zh' ? '已查看' : 'Inspected');
    return `<span class="hs-verb">${verb}</span> <span class="hs-file-name">${curLang === 'zh' ? '本机运行进程' : 'Running processes'}</span>`;
  }
  if (['win_network_services', 'mac_network_services'].includes(tool)) {
    const verb = running ? (curLang === 'zh' ? '正在排查' : 'Scanning') : (curLang === 'zh' ? '已排查' : 'Inspected');
    return `<span class="hs-verb">${verb}</span> <span class="hs-file-name">${curLang === 'zh' ? '监听端口与网络服务' : 'Listening ports & services'}</span>`;
  }
  if (['win_window_list', 'mac_window_list', 'win_window_control', 'mac_window_control'].includes(tool)) {
    const verb = running ? (curLang === 'zh' ? '正在操作' : 'Managing') : (curLang === 'zh' ? '已完成' : 'Managed');
    return `<span class="hs-verb">${verb}</span> <span class="hs-file-name">${escapeStepHtml(String(merged?.reason || (curLang === 'zh' ? '桌面窗口' : 'Desktop windows')))}</span>`;
  }
  if (['win_screenshot', 'mac_screenshot'].includes(tool)) {
    const verb = running ? (curLang === 'zh' ? '正在截屏' : 'Capturing') : (curLang === 'zh' ? '已截屏' : 'Captured');
    return `<span class="hs-verb">${verb}</span> <span class="hs-file-name">${curLang === 'zh' ? '当前桌面画面' : 'Desktop screen'}</span>`;
  }
  if (['project_file_search', 'search_string'].includes(tool)) {
    const verb = curLang === 'zh' ? (running ? '正在搜索' : '已搜索') : running ? 'Searching' : 'Searched';
    const q = String(merged?.summary || merged?.reason || '').trim();
    return `<span class="hs-verb">${verb}</span> <code class="hs-cmd-pill">${escapeStepHtml(q)}</code>`;
  }
  if (['host_folder_read', 'host_file_list'].includes(tool) && file) {
    const verb = merged.command === 'list_user_folder' ? (curLang === 'zh' ? (running ? '正在列出' : '已列出') : (running ? 'Listing' : 'Listed')) : (curLang === 'zh' ? (running ? '正在读取' : '已读取') : (running ? 'Reading' : 'Read'));
    return `<span class="hs-verb">${verb}</span> <span class="hs-folder-pill"><span class="hs-file-name">${escapeStepHtml(file)}</span></span>`;
  }
  if (tool === 'terminal_run') {
    const cmd = String(merged?.summary || merged?.reason || 'command').trim();
    const verb = merged?.verification
      ? (curLang === 'zh' ? '自动验证' : 'Verify')
      : running
        ? (curLang === 'zh' ? '正在执行' : 'Running')
        : (curLang === 'zh' ? '执行命令' : 'Ran');
    return `<span class="hs-verb">${verb}</span> <code class="hs-cmd-pill">${escapeStepHtml(cmd)}</code>`;
  }
  if (['terminal_start', 'terminal_logs', 'terminal_stop', 'terminal_list'].includes(tool)) {
    const labels = {
      terminal_start: curLang === 'zh' ? (running ? '正在启动后台任务' : '已启动后台任务') : (running ? 'Starting background task' : 'Started background task'),
      terminal_logs: curLang === 'zh' ? (running ? '正在读取后台日志' : '已读取后台日志') : (running ? 'Reading task logs' : 'Read task logs'),
      terminal_stop: curLang === 'zh' ? (running ? '正在停止后台任务' : '已停止后台任务') : (running ? 'Stopping task' : 'Stopped task'),
      terminal_list: curLang === 'zh' ? (running ? '正在查看后台任务' : '已查看后台任务') : (running ? 'Listing tasks' : 'Listed tasks'),
    };
    const detail = String(merged?.summary || merged?.reason || '').trim();
    const pill = detail && detail !== tool ? ` <code class="hs-cmd-pill">${escapeStepHtml(detail)}</code>` : '';
    return `<span class="hs-verb">${labels[tool]}</span>${pill}`;
  }
  if (tool === 'builtin_browser' || tool.startsWith('browser_') || merged?.type === 'browser') {
    const rawUrl = String(merged?.url || '').trim();
    let host = '';
    if (rawUrl) {
      try {
        if (typeof URL === 'function' && /^https?:\/\//i.test(rawUrl)) host = new URL(rawUrl).host;
      } catch {}
      if (!host) host = rawUrl.match(/^https?:\/\/([^/?#]+)/i)?.[1] || '';
    }
    const hostPill = host ? ` <button type="button" class="hs-domain-pill" data-open-browser-url="${escapeStepHtml(rawUrl)}">${escapeStepHtml(host)}</button>` : '';
    const detail = String(merged?.summary || merged?.reason || '').trim();
    const phaseVerb = {
      open: curLang === 'zh' ? '内建浏览器' : 'Browser',
      navigate: curLang === 'zh' ? (running ? '正在打开网页' : '已打开网页') : (running ? 'Navigating' : 'Navigated'),
      observe: curLang === 'zh' ? (running ? '正在观察网页' : '已观察网页') : (running ? 'Inspecting page' : 'Inspected page'),
      planning: curLang === 'zh' ? '网页规划' : 'Planning web step',
      execute: curLang === 'zh' ? (running ? '正在操作网页' : '已操作网页') : (running ? 'Operating page' : 'Operated page'),
      login: curLang === 'zh' ? '等待网页登录' : 'Awaiting sign-in',
      approval: curLang === 'zh' ? '等待确认网页操作' : 'Awaiting web approval',
      end: curLang === 'zh' ? '浏览器任务' : 'Browser task',
    }[String(merged?.phase || '')] || {
      browser_open: curLang === 'zh' ? (running ? '正在打开网页' : '已打开网页') : 'Browser open',
      browser_snapshot: curLang === 'zh' ? (running ? '正在读取网页结构' : '已读取网页结构') : 'Browser snapshot',
      browser_click: curLang === 'zh' ? (running ? '正在点击网页元素' : '已点击网页元素') : 'Browser click',
      browser_type: curLang === 'zh' ? (running ? '正在网页输入' : '已网页输入') : 'Browser type',
      browser_scroll: curLang === 'zh' ? (running ? '正在滚动网页' : '已滚动网页') : 'Browser scroll',
      browser_screenshot: curLang === 'zh' ? (running ? '正在截取网页' : '已截取网页') : 'Browser screenshot',
      browser_delegate: curLang === 'zh' ? (running ? '委派浏览器子任务' : '完成浏览器子任务') : 'Browser task',
    }[tool] || (curLang === 'zh' ? '内建浏览器' : 'Browser');
    return `<span class="hs-verb">${phaseVerb}</span>${hostPill}${detail ? ` <span class="hs-file-name">${escapeStepHtml(detail)}</span>` : ''}`;
  }
  if (tool === 'computer_use' || tool === 'computer_use_task' || merged?.type === 'computer') {
    const appName = String(merged?.app || '').trim();
    const appPill = appName ? ` <span class="hs-app-pill">${escapeStepHtml(appName)}</span>` : '';
    const detail = String(merged?.summary || merged?.reason || '').trim();
    const verb = merged?.phase === 'approval'
      ? (curLang === 'zh' ? '桌面审批' : 'Desktop approval')
      : (curLang === 'zh' ? (running ? '正在操控桌面' : '桌面操控') : (running ? 'Operating desktop' : 'Desktop'));
    return `<span class="hs-verb">${verb}</span>${appPill}${detail ? ` <span class="hs-file-name">${escapeStepHtml(detail)}</span>` : ''}`;
  }
  if (tool === 'invoke_subagent' || tool.startsWith('subagent_') || tool === 'kill_subagent' || tool === 'send_subagent_message' || merged?.type === 'subagent') {
    const roleRaw = String(merged?.subagent_type || merged?.role_type || merged?.role || 'agent').toLowerCase();
    const roleMap = {
      research: { zh: '调研代理', en: 'Research', cls: 'is-research' },
      browser: { zh: '浏览器代理', en: 'Browser', cls: 'is-browser' },
      coder: { zh: '编码代理', en: 'Coder', cls: 'is-coder' },
      reviewer: { zh: '审查代理', en: 'Reviewer', cls: 'is-reviewer' },
    };
    const rm = roleMap[roleRaw] || { zh: '子代理', en: 'Subagent', cls: 'is-default' };
    const roleLabel = merged?.role && !roleMap[roleRaw] ? String(merged.role) : (curLang === 'zh' ? rm.zh : rm.en);
    const verb = tool === 'kill_subagent'
      ? (curLang === 'zh' ? '终止子代理' : 'Stopped subagent')
      : tool === 'send_subagent_message'
        ? (curLang === 'zh' ? '向子代理发送指令' : 'Messaged subagent')
        : tool === 'subagent_status'
          ? (curLang === 'zh' ? '查询子代理状态' : 'Checked subagents')
          : subagentState(merged.status, curLang === 'zh') || (curLang === 'zh' ? '子代理' : 'Subagent');
    const detail = String(merged?.summary || merged?.reason || '').trim();
    const badge = `<span class="hs-role-badge ${rm.cls}">${escapeStepHtml(roleLabel)}</span>`;
    return `<span class="hs-verb">${verb}</span> ${badge}${detail ? ` <span class="hs-file-name">${escapeStepHtml(detail)}</span>` : ''}`;
  }
  if (tool.startsWith('office_')) {
    const officeVerbs = {
      office_word_create: curLang === 'zh' ? (running ? '正在生成 Word' : '已生成 Word') : 'Word document',
      office_word_edit: curLang === 'zh' ? (running ? '正在编辑 Word' : '已编辑 Word') : 'Edit Word',
      office_excel_create: curLang === 'zh' ? (running ? '正在生成 Excel' : '已生成 Excel') : 'Excel workbook',
      office_ppt_create: curLang === 'zh' ? (running ? '正在制作 PPT' : '已制作 PPT') : 'PowerPoint',
      office_pdf_create: curLang === 'zh' ? (running ? '正在生成 PDF' : '已生成 PDF') : 'PDF document',
      office_pdf_edit: curLang === 'zh' ? (running ? '正在编辑 PDF' : '已编辑 PDF') : 'Edit PDF',
      office_read: curLang === 'zh' ? (running ? '正在解析文档' : '已解析文档') : 'Read Office doc',
    };
    const verb = officeVerbs[tool] || (curLang === 'zh' ? '办公文档处理' : 'Office tool');
    const detail = String(merged?.summary || merged?.reason || '').trim();
    return `<span class="hs-verb">${verb}</span>${detail ? ` <span class="hs-file-name">${escapeStepHtml(detail)}</span>` : ''}`;
  }
  if (tool === 'read_attachment' || merged?.type === 'attachment') {
    const detail = String(merged?.summary || merged?.reason || '').replace(/^已直接读取上传附件\s*·\s*/, '').trim();
    const verb = curLang === 'zh' ? (running ? '正在读取附件' : '已读取附件') : (running ? 'Reading attachment' : 'Read attachment');
    return `<span class="hs-verb">${verb}</span>${detail ? ` <span class="hs-file-name">${escapeStepHtml(detail)}</span>` : ''}`;
  }
  if (tool.startsWith('mcp__')) {
    const parts = tool.slice(5).split('__').filter(Boolean);
    const srv = parts[0] || 'MCP';
    const fn = parts.slice(1).join('.') || tool;
    const verb = running ? (curLang === 'zh' ? '正在调用插件' : 'Calling plugin') : (curLang === 'zh' ? '插件' : 'Plugin');
    const detail = String(merged?.reason || merged?.summary || '').trim();
    const extra = detail && detail !== tool ? ` <span class="hs-file-name">${escapeStepHtml(detail)}</span>` : '';
    return `<span class="hs-verb">${verb}</span> <span class="hs-mcp-pill">${escapeStepHtml(srv)}</span> <code class="hs-cmd-pill">${escapeStepHtml(fn)}</code>${extra}`;
  }
  if (tool) {
    const verb = running
      ? (curLang === 'zh' ? '正在调用' : 'Calling')
      : pending
        ? (curLang === 'zh' ? '等待批准' : 'Pending')
        : (curLang === 'zh' ? '调用' : 'Called');
    const detail = String(merged?.reason || merged?.summary || '').trim();
    const extra = detail && detail !== tool ? ` <span class="hs-file-name">${escapeStepHtml(detail)}</span>` : '';
    return `<span class="hs-verb">${verb}</span> <code class="hs-cmd-pill">${escapeStepHtml(tool)}</code>${extra}`;
  }
  return escapeStepHtml(formatStepTitle(merged, running, pending));
}
class HarnessTurn {
  constructor({restored = false, target = '', mode = 'agent'} = {}) {
    this.cid = conversationId;
    this.mode = mode || 'agent';
    this.started = Date.now(); this.steps = new Map(); this.rows = new Map(); this.events = [];
    this.finished = restored; this.text = ''; this.committed = false; this.lastPlan = ''; this.planCount = 0;
    this._raf = 0; this._trailingTimer = 0;
    this._userToggledActivity = false;
    this._liveStatus = '';
    this._reasoningEl = null;
    this._reasoningChunks = [];
    this._thinkingStartTs = 0;
    this._thinkingElapsedMs = 0;
    this._thinkingDone = restored;
    this.root = document.createElement('article');
    this.root.className = restored ? 'harness-turn' : 'harness-turn is-streaming';
    this.root.dataset.mode = this.mode;
    this.root.setAttribute('aria-label', lang === 'zh' ? '助手回复' : 'Assistant response');
    const pendingText = this.mode === 'plan'
      ? (lang === 'zh' ? '正在分析并规划方案…' : 'Planning…')
      : (lang === 'zh' ? '正在思考…' : 'Thinking…');
    this.root.innerHTML = '<div class="harness-pending" role="status"><span class="harness-orbit"></span><span class="hp-shimmer">' + pendingText + '</span></div>' +
      '<details class="harness-activity" hidden open><summary><span class="ha-orbit"></span><span class="ha-label"></span><span class="ha-meta"></span><span class="ha-duration"></span>' + harnessIcons.chevron + '</summary><ol class="harness-steps"></ol><div class="harness-live-foot" hidden></div></details>' +
      '<div class="harness-answer text" hidden></div>';
    this.pending = this.root.querySelector('.harness-pending');
    this.activity = this.root.querySelector('.harness-activity');
    this.liveFoot = this.root.querySelector('.harness-live-foot');
    this.answerEl = this.root.querySelector('.harness-answer');
    this.activity.querySelector('summary')?.addEventListener('click', () => { this._userToggledActivity = true; });
    const welcome = $('chatMessages').querySelector('.empty-thread');
    if (welcome) welcome.remove();
    $('chatMessages').appendChild(this.root);
    if (restored) this.pending.hidden = true;
    else this.timer = setInterval(() => {
      if (typeof document === 'undefined' || !document.hidden) this.updateHeading();
    }, 1000);
    this.updateHeading();
  }
  _formatThinkingMeta(charCount) {
    const zh = typeof lang === 'undefined' || lang === 'zh';
    const ms = this._thinkingDone
      ? (this._thinkingElapsedMs || 0)
      : (this._thinkingStartTs ? Date.now() - this._thinkingStartTs : 0);
    const bits = [];
    if (ms >= 1000) bits.push(formatTurnDuration(ms));
    if (charCount > 0) bits.push(zh ? `${charCount.toLocaleString()} 字` : `${charCount.toLocaleString()} chars`);
    return bits.join(' · ');
  }
  settleThinking() {
    if (!this._reasoningEl || this._thinkingDone) return;
    this._thinkingDone = true;
    if (!this._thinkingElapsedMs && this._thinkingStartTs) {
      this._thinkingElapsedMs = Date.now() - this._thinkingStartTs;
    }
    this._reasoningEl.classList.remove('is-thinking');
    const titleEl = this._reasoningEl.querySelector('.ht-title');
    if (titleEl) titleEl.textContent = this._activityLabel || 'Thinking';
    const prevEl = this._reasoningEl.querySelector('.ht-preview');
    if (prevEl) { prevEl.textContent = ''; prevEl.hidden = true; }
    const metaEl = this._reasoningEl.querySelector('.ht-meta');
    if (metaEl) {
      const combined = this._reasoningChunks.join('\n\n');
      metaEl.textContent = this._formatThinkingMeta(combined.length);
    }
  }
  showReasoning(text, { id = '', replace = false, durationMs = 0 } = {}) {
    const clean = String(text || '').trim();
    if (!clean) return;
    if (!this.finished) {
      this._thinkingDone = false;
      if (!this._thinkingStartTs) this._thinkingStartTs = Date.now();
    }
    if (durationMs > 0) this._thinkingElapsedMs = Math.max(this._thinkingElapsedMs || 0, durationMs);
    if (!this._reasoningSlots) this._reasoningSlots = new Map();
    const slotKey = id ? String(id) : (replace && this._lastReasoningKey ? this._lastReasoningKey : ('r-' + this._reasoningSlots.size));
    this._lastReasoningKey = slotKey;
    this._reasoningSlots.set(slotKey, clean);
    this._reasoningChunks = [...this._reasoningSlots.values()];
    if (!this._reasoningEl) {
      this._reasoningEl = document.createElement('details');
      this._reasoningEl.className = 'harness-thinking';
      this._reasoningEl.innerHTML = '<summary><span class="ht-dot" aria-hidden="true"></span><span class="ht-title"></span><span class="ht-preview" hidden></span><span class="ht-meta"></span>' + harnessIcons.chevron + '</summary><div class="ht-body"></div>';
      const anchor = (this.activity && typeof this.activity.before === 'function') ? this.activity : this.answerEl;
      anchor?.before?.(this._reasoningEl);
    }
    const isLive = !this.finished && !this._thinkingDone;
    this._reasoningEl.classList.toggle('is-thinking', isLive);
    const combined = this._reasoningChunks.join('\n\n');
    const titleEl = this._reasoningEl.querySelector('.ht-title');
    const prevEl = this._reasoningEl.querySelector('.ht-preview');
    const metaEl = this._reasoningEl.querySelector('.ht-meta');
    const bodyEl = this._reasoningEl.querySelector('.ht-body');
    if (titleEl) titleEl.textContent = (this._activityLabel || 'Thinking') + (isLive ? '…' : '');
    if (prevEl) {
      if (isLive) {
        const lastLine = combined.slice(combined.lastIndexOf('\n') + 1);
        const snippet = lastLine.trim().replace(/\s+/g, ' ').slice(0, 64);
        if (prevEl.textContent !== snippet) prevEl.textContent = snippet;
        prevEl.hidden = !snippet;
      } else {
        prevEl.textContent = '';
        prevEl.hidden = true;
      }
    }
    if (metaEl) metaEl.textContent = this._formatThinkingMeta(combined.length);
    if (bodyEl) {
      const stick = this._reasoningEl.open && (bodyEl.scrollHeight - bodyEl.scrollTop - bodyEl.clientHeight < 48);
      const currentText = bodyEl.firstChild;
      if (currentText?.appendData && combined.startsWith(currentText.data)) {
        if (combined.length > currentText.length) currentText.appendData(combined.slice(currentText.length));
      } else {
        bodyEl.textContent = combined;
      }
      if (stick) bodyEl.scrollTop = bodyEl.scrollHeight;
    }
    this.pending.hidden = true;
    this.updateHeading();
    if (!this.finished) scrollDown();
  }
  _localizeLiveStatus(raw) {
    const clean = String(raw || '').trim();
    if (!clean) return '';
    const zh = typeof lang === 'undefined' || lang === 'zh';
    if (zh) return clean;
    if (/Antigravity\s*已启动/.test(clean)) return 'Antigravity connected, processing…';
    if (/已读取结果，正在等待模型分析/.test(clean)) return 'Result loaded, analyzing…';
    if (/正在等待/.test(clean)) return 'Waiting for model response…';
    return clean;
  }
  setLiveStatus(text) {
    if (this.finished || this.text) return;
    const clean = this._localizeLiveStatus(text);
    if (!clean) return;
    this._liveStatus = clean;
    if (!this.steps.size) {
      const shimmer = this.pending?.querySelector?.('.hp-shimmer');
      if (shimmer) shimmer.textContent = clean;
      if (this.pending) this.pending.hidden = false;
    } else if (this.liveFoot) {
      this.liveFoot.innerHTML = '<span class="hlf-dot" aria-hidden="true"></span><span class="hlf-text"></span>';
      const tx = this.liveFoot.querySelector('.hlf-text');
      if (tx) tx.textContent = clean;
      this.liveFoot.hidden = false;
    }
    this.updateHeading();
  }
  step(step) {
    if (!step || ['note', 'finish'].includes(step.tool)) return;
    if (step.type === 'verification') {
      this.showVerification(step);
      return;
    }
    if (step.type === 'changes') {
      this.showChanges(step.changes, step.task_id);
      return;
    }
    if (step.type === 'reasoning') {
      const text = step.output || step.content || step.summary || '';
      if (step.id === 'activity') {
        // Transient lifecycle heartbeat (e.g. "Antigravity connected"): render inline in pending/liveFoot
        // instead of creating a duplicate collapsed "Activity" block below harness-activity.
        this.setLiveStatus(text);
        return;
      }
      if (String(step.id || '').startsWith('summary-') || String(step.id || '').startsWith('agy-thought')) {
        const zh = typeof lang === 'undefined' || lang === 'zh';
        this._activityLabel = String(step.id || '').startsWith('summary-')
          ? (zh ? '思考摘要' : 'Thinking summary')
          : (zh ? '思考过程' : 'Thinking');
      }
      this.showReasoning(text, { id: step.id || '', replace: Boolean(step.replace), durationMs: Number(step.duration_ms || 0) || 0 });
      if (step.id) {
        const idx = this.events.findIndex(e => e.type === 'reasoning' && e.id === step.id);
        if (idx >= 0) this.events[idx] = {...step};
        else this.events.push({...step});
      } else {
        this.events.push({...step});
      }
      return;
    }
    if (step.type === 'steer') {
      const text = String(step.output || step.message || step.summary || '').trim();
      if (!text) return;
      const item = document.createElement('li');
      item.className = 'harness-steer';
      item.innerHTML = '<span class="hst-badge">⚡ ' + (lang === 'zh' ? '中途引导' : 'Steered') + '</span><span class="hst-text"></span>';
      item.querySelector('.hst-text').textContent = text;
      this.root.querySelector('.harness-steps').append(item);
      this.events.push({...step});
      this.pending.hidden = true;
      this.activity.hidden = false;
      this.updateHeading();
      if (!this.finished) scrollDown();
      return;
    }
    if (step.type === 'context') {
      const zh = typeof lang === 'undefined' || lang === 'zh';
      const hasRange = step.start != null && step.end != null;
      const rangeText = hasRange
        ? (zh ? `第 ${step.start}–${step.end} 条` : `Messages ${step.start}–${step.end}`)
        : '';
      const releaseNum = Number(step.estimated_release_chars || 0);
      const releaseText = releaseNum > 0
        ? (zh ? `预计释放 ${releaseNum.toLocaleString()} 字符` : `Est. release ${releaseNum.toLocaleString()} chars`)
        : '';
      const keepText = Number(step.keep || 0) > 0
        ? (zh ? `保留最近 ${Number(step.keep)} 条` : `Keep ${Number(step.keep)} recent`)
        : '';
      const fallbackText = [rangeText, keepText, releaseText, step.originals_preserved ? (zh ? '原文保留' : 'Originals preserved') : ''].filter(Boolean).join(' · ');
      const text = String(step.summary || fallbackText || '').trim();
      if (!text) return;
      const item = document.createElement('li');
      item.className = 'harness-context-notice';
      item.dataset.contextNotice = '1';
      if (step.start != null) item.dataset.start = String(step.start);
      if (step.end != null) item.dataset.end = String(step.end);
      if (releaseNum > 0) item.dataset.releaseChars = String(releaseNum);
      const metaText = [rangeText, releaseText].filter(Boolean).join(' · ');
      item.innerHTML =
        '<span class="hcn-badge">' + (zh ? '上下文压缩' : 'Context') + '</span>' +
        '<span class="hcn-text"></span>' +
        (metaText ? '<span class="hcn-meta"></span>' : '');
      const textEl = item.querySelector('.hcn-text');
      if (textEl) textEl.textContent = text;
      const metaEl = item.querySelector('.hcn-meta');
      if (metaEl) metaEl.textContent = metaText;
      this.root.querySelector('.harness-steps')?.append(item);
      this.events.push({...step});
      this.pending.hidden = true;
      this.activity.hidden = false;
      this.updateHeading();
      if (!this.finished) scrollDown();
      return;
    }
    if (step.type === 'think') {
      this.lastPlan = step.summary || step.reason || '';
      const proseText = step.prose || step.text || '';
      if (!this.lastPlan && !proseText) return;
      const item=document.createElement('li');item.className='harness-plan';
      if (proseText && proseText !== this.lastPlan) {
        const proseEl=document.createElement('p');proseEl.className='hp-prose';proseEl.textContent=proseText;
        item.append(proseEl);
      }
      if (this.lastPlan) {
        const details=document.createElement('details'), summary=document.createElement('summary');
        const icon=document.createElement('span');icon.className='hp-icon';icon.innerHTML=planBadgesFor(step, this.planCount++);
        const label=document.createElement('span');label.className='hp-label';label.textContent='Thinking';
        const text=document.createElement('span');text.className='hp-text';text.textContent=formatStageLabel(this.lastPlan);
        summary.append(icon,label,text);details.append(summary);
        if (step.output && step.output !== this.lastPlan) {
          const full=document.createElement('p');full.textContent=step.output;
          details.append(full);
        }
        item.append(details);
      }
      this.root.querySelector('.harness-steps').append(item);
      this._pendingPlanRow = { el: item, text: String(this.lastPlan || '').trim(), hasProse: Boolean(proseText && proseText !== this.lastPlan) };
      this.events.push({...step});this.pending.hidden=true;this.activity.hidden=false;
      this.updateHeading();
      if(!this.finished)scrollDown();
      return;
    }
    const key = step.call_id || ('result-' + this.steps.size);
    const previous = this.steps.get(key);
    const startedAt = previous?._startedAt || (step.status === 'running' || step.type === 'tool_start' ? Date.now() : 0);
    const merged = {...previous, ...step, _startedAt: startedAt, reason: step.reason || previous?.reason || this.lastPlan};
    if (step.type !== 'tool_start') {
      merged.status = step.status || (step.ok ? 'completed' : 'failed');
      if (merged.duration_ms == null && startedAt && !['running', 'pending', 'paused', 'pausing', 'queued'].includes(merged.status)) {
        merged.duration_ms = Math.max(1, Date.now() - startedAt);
      }
    }
    if (this._pendingPlanRow && !this._pendingPlanRow.hasProse) {
      const pTxt = this._pendingPlanRow.text;
      const rTxt = String(merged.reason || '').trim();
      const sTxt = String(merged.summary || '').trim();
      if (pTxt && (pTxt === rTxt || pTxt === sTxt || rTxt.includes(pTxt) || pTxt.includes(rTxt))) {
        this._pendingPlanRow.el?.remove();
      }
      this._pendingPlanRow = null;
    }
    this.steps.set(key, merged);
    this.pending.hidden = true; this.activity.hidden = false;
    let item = this.rows.get(key);
    if (!item) {
      item = document.createElement('li');
      item.className = 'harness-step';
      item.innerHTML = '<details><summary><span class="hs-icon">' + stepIconFor(merged) + '</span><span class="hs-title"></span><span class="hs-status"></span>' + harnessIcons.chevron + '</summary><div class="hs-approval" hidden></div><div class="hs-detail"><p class="hs-reason"></p><div class="hs-output"><div class="hs-out-actions"><button type="button" class="hs-out-btn hs-inspect" title="' + (lang === 'zh' ? '放大查看输出' : 'Expand output') + '" aria-label="放大查看输出"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg></button><button type="button" class="hs-out-btn hs-copy" title="' + (lang === 'zh' ? '复制输出' : 'Copy output') + '" aria-label="复制输出">' + harnessIcons.copy + '</button></div><pre></pre></div></div></details>';
      if (globalThis.document?.body?.dataset?.uiSkin === 'elements') item.querySelector('details').open = true;
      item.querySelector('.hs-copy')?.addEventListener('click', () => copyText(this.steps.get(key)?.output || ''));
      item.querySelector('.hs-inspect')?.addEventListener('click', () => {
        const cur = this.steps.get(key);
        if (cur && typeof openOutputViewer === 'function') {
          openOutputViewer(cur.summary || cur.tool || 'output', cur.output || cur.command || '');
        }
      });
      item.querySelector('summary').addEventListener('click', ev => {
        const killBtn = ev.target.closest('[data-kill-subagent]');
        if (killBtn) {
          ev.preventDefault();
          ev.stopPropagation();
          const sid = killBtn.dataset.killSubagent;
          if (sid && !killBtn.disabled) {
            killBtn.disabled = true;
            killBtn.textContent = (typeof lang === 'undefined' || lang === 'zh') ? '停止中…' : 'Stopping…';
            fetch('/api/subagents/' + encodeURIComponent(sid) + '/kill', { method: 'POST' }).catch(() => {});
          }
          return;
        }
        const bpBtn = ev.target.closest('[data-open-browser-url]');
        if (bpBtn && typeof window.ccodeOpenBrowser === 'function') {
          ev.preventDefault();
          ev.stopPropagation();
          window.ccodeOpenBrowser(bpBtn.dataset.openBrowserUrl || undefined);
          return;
        }
        const pill = ev.target.closest('[data-open-path]');
        if (pill && typeof window.ccodeOpenFile === 'function') {
          ev.preventDefault();
          ev.stopPropagation();
          window.ccodeOpenFile(pill.dataset.openPath, {
            startLine: Number(pill.dataset.startLine || 0) || null,
            endLine: Number(pill.dataset.endLine || 0) || null
          });
        }
      });
      this.root.querySelector('.harness-steps').appendChild(item);
      this.rows.set(key, item);
      this.events.push({call_id:key});
    }
    const running = merged.status === 'running', pending = merged.status === 'pending';
    const isFileStep = ['project_file_write', 'project_file_read', 'host_file_read'].includes(merged.tool);
    item.dataset.status = merged.status;
    if (merged.status === 'failed') {
      const detail = item.querySelector('details');
      if (detail) detail.open = true;
    }
    item.classList.toggle('is-file-step', isFileStep);
    item.querySelector('.hs-icon').innerHTML = stepIconFor(merged);
    item.querySelector('.hs-title').innerHTML = formatStepRichHtml(merged, running, pending);
    item.querySelector('.hs-title').title = merged.summary || merged.tool;
    let command=item.querySelector('.hs-command');
    if(!command){command=document.createElement('div');command.className='hs-command';item.querySelector('.hs-output').prepend(command);}
    const nonShellTools = new Set([
      'project_file_read', 'project_file_search', 'project_file_write', 'project_file_patch', 'project_file_outline',
      'host_file_read', 'host_file_list', 'host_folder_read', 'local_read', 'web_search', 'search_web', 'search_string',
      'host_info', 'mac_system_info', 'win_system_info', 'mac_window_list', 'win_window_list',
      'mac_window_control', 'win_window_control', 'mac_screenshot', 'win_screenshot',
      'mac_network_services', 'win_network_services',
      'builtin_browser', 'browser_open', 'browser_snapshot', 'browser_click', 'browser_type', 'browser_scroll', 'browser_screenshot', 'browser_delegate',
      'computer_use', 'computer_use_task',
      'invoke_subagent', 'subagent_status', 'send_subagent_message', 'kill_subagent',
      'read_attachment',
      'office_word_create', 'office_word_edit', 'office_excel_create', 'office_ppt_create', 'office_pdf_create', 'office_pdf_edit', 'office_read',
    ]);
    const isShellStep = merged.tool === 'terminal_run' || merged.tool === 'terminal_start' || (!nonShellTools.has(merged.tool) && !String(merged.tool || '').startsWith('mcp__') && Boolean(merged.command));
    command.classList?.toggle?.('is-meta', !isShellStep);
    if (isShellStep) {
      command.textContent = '$ ' + (merged.command || merged.summary || merged.tool);
    } else {
      const metaLabel = String(merged.path || merged.url || merged.summary || merged.command || merged.tool || '').trim();
      const dur = !running && !pending && merged.duration_ms != null ? ` · ${merged.duration_ms} ms` : '';
      command.textContent = metaLabel + dur;
    }
    const fmtStepDur = (ms) => {
      const n = Number(ms);
      if (!Number.isFinite(n) || n <= 0) return '';
      return n < 1000 ? `${Math.round(n)}ms` : `${(n / 1000).toFixed(1)}s`;
    };
    const statusLabel = running
      ? (merged.phase === 'login' ? (lang === 'zh' ? '等待登录' : 'Sign-in') : (lang === 'zh' ? '运行中' : 'Running'))
      : pending
        ? (lang === 'zh' ? '等待批准' : 'Needs approval')
        : merged.status === 'cancelled'
          ? (lang === 'zh' ? '已停止' : 'Stopped')
          : merged.status === 'denied'
            ? (lang === 'zh' ? '已拒绝' : 'Denied')
            : merged.ok
              ? (lang === 'zh' ? '完成' : 'Done')
              : (lang === 'zh' ? '失败' : 'Failed');
    const stepDurTag = (!running && !pending && merged.duration_ms != null && merged.duration_ms >= 100) ? ` · ${fmtStepDur(merged.duration_ms)}` : '';
    const statusEl = item.querySelector('.hs-status');
    if (merged.duration_ms > 0) statusEl.style?.setProperty?.('--elapsed', Math.min(100, merged.duration_ms / 100) + '%');
    const agentLabel = merged.subagent_id && merged.status !== 'completed' && subagentState(merged.status, lang === 'zh');
    statusEl.textContent = (agentLabel || statusLabel) + stepDurTag;
    const exit=merged.exit_code ?? String(merged.output || '').match(/\[exit (-?\d+)\s*[·\]]/)?.[1];
    if(!running && !pending && exit!=null && Number(exit)!==0) statusEl.textContent=(lang==='zh'?'退出码 ':'Exit ')+exit;
    const isLiveSubagent = running && Boolean(merged.subagent_id) && (merged.type === 'subagent' || merged.tool === 'invoke_subagent');
    if (isLiveSubagent) {
      const stopBtn = document.createElement('button');
      stopBtn.type = 'button';
      stopBtn.className = 'hs-subagent-stop';
      stopBtn.dataset.killSubagent = String(merged.subagent_id);
      stopBtn.textContent = (typeof lang === 'undefined' || lang === 'zh') ? '停止' : 'Stop';
      stopBtn.title = (typeof lang === 'undefined' || lang === 'zh') ? '立即终止此子代理' : 'Stop this subagent';
      statusEl.appendChild(stopBtn);
    }
    const reasonEl = item.querySelector('.hs-reason');
    const showReason = merged.reason && merged.reason !== merged.summary && merged.reason !== merged.tool && merged.reason !== this.lastPlan;
    reasonEl.textContent = showReason ? merged.reason : '';
    reasonEl.hidden = !showReason;
    const outBox = item.querySelector('.hs-output');
    outBox.hidden = pending;
    if (merged.tool === 'local_read') {
      outBox.hidden = true;
      reasonEl.hidden = false;
      reasonEl.textContent = [merged.reason, merged.command, merged.duration_ms != null ? merged.duration_ms + ' ms' : ''].filter(Boolean).join(' · ');
    }
    const history = merged.subagent_id && Array.isArray(merged.timeline) ? merged.timeline.map(e =>
      [subagentState(e.status, lang === 'zh'), fmtStepDur(e.active_ms), e.attempt ? '#' + e.attempt : '',
        e.tokens != null ? e.tokens + ' tok' : ''].filter(Boolean).join(' · ')).join('\n') : '';
    const rawOut = [history, merged.output].filter(Boolean).join('\n\n');
    const truncated = rawOut.length > HS_OUTPUT_MAX_CHARS;
    const shownOut = truncated
      ? rawOut.slice(0, HS_OUTPUT_MAX_CHARS) + (lang === 'zh' ? `\n… [已截断至 ${HS_OUTPUT_MAX_CHARS} 字符，完整输出共 ${rawOut.length} 字符]` : `\n… [Truncated to ${HS_OUTPUT_MAX_CHARS} of ${rawOut.length} chars]`)
      : rawOut;
    const preEl = outBox.querySelector('pre');
    const preText = shownOut || (running ? (lang === 'zh' ? '命令正在执行…' : 'Command is running…') : '');
    preEl.textContent = preText;
    preEl.hidden = !preText;
    // Keep the command and output nodes in place for inspectors and copy controls.
    outBox.classList?.toggle?.('has-result', Boolean(rawOut && command.textContent));
    if (preEl.dataset) preEl.dataset.resultLabel = lang === 'zh' ? '输出 · RESULT' : 'RESULT';
    if (command.dataset) command.dataset.paramsLabel = lang === 'zh' ? '参数 · PARAMETERS' : 'PARAMETERS';
    if (this.planCount && this.root.querySelector('.harness-plan')) {
      const completed = [...this.steps.values()].filter(s => s.status === 'completed' && s.ok !== false).length;
      const plan = this.root.querySelector('.harness-plan');
      plan.dataset.progress = completed + ' / ' + this.steps.size + (lang === 'zh' ? ' 个工具已完成' : ' tools completed');
    }
    let fullBtn = outBox.querySelector('.hs-open-full');
    if (truncated && typeof openOutputViewer === 'function') {
      if (!fullBtn) {
        fullBtn = document.createElement('button');
        fullBtn.type = 'button';
        fullBtn.className = 'hs-open-full';
        fullBtn.textContent = lang === 'zh' ? '查看完整输出' : 'View full output';
        fullBtn.addEventListener('click', () => {
          const cur = this.steps.get(key);
          if (cur) openOutputViewer(cur.summary || cur.tool || 'output', cur.output || '');
        });
        outBox.appendChild(fullBtn);
      }
      fullBtn.hidden = false;
    } else if (fullBtn) {
      fullBtn.hidden = true;
    }
    const approvals = item.querySelector('.hs-approval');
    const isResolvedApproval = Boolean(approvals.classList?.contains?.('is-resolved'));
    approvals.hidden = isResolvedApproval ? false : (!pending || this.finished || !merged.approval_id);
    if (approvals.hidden && approvals._cleanupKey) { approvals._cleanupKey(); approvals._cleanupKey = null; }
    if (!approvals.hidden && !isResolvedApproval) item.querySelector('details').open = true;
    if (!approvals.hidden && !isResolvedApproval && !approvals.children.length) {
      const zhLoc = typeof lang === 'undefined' || lang === 'zh';
      const cmdPreview = String(merged.command || merged.summary || '').trim();
      const reasonPreview = String(merged.reason || '').trim();

      const safeCmdPrefix = (cmd) => {
        const s = String(cmd || '').trim();
        if (!s || /[;|&`\n]|\$\(/.test(s)) return '';
        const parts = s.split(/\s+/);
        if (!parts.length) return '';
        const first = parts[0].toLowerCase();
        if (['sudo', 'su', 'eval', 'exec', 'iex', 'invoke-expression'].includes(first)) return '';
        const twoWord = new Set([
          'git', 'brew', 'apt', 'apt-get', 'yum', 'dnf', 'pacman', 'winget',
          'choco', 'scoop', 'pip', 'pip3', 'npm', 'yarn', 'pnpm', 'docker',
          'kubectl', 'terraform', 'launchctl', 'systemctl', 'service', 'defaults',
          'reg', 'sc', 'netsh',
        ]);
        if (twoWord.has(first) && parts.length >= 2 && !parts[1].startsWith('-')) return first + ' ' + parts[1].toLowerCase();
        return first;
      };
      const prefixKey = safeCmdPrefix(cmdPreview);

      let deciding = false;
      let dockHandle = null;
      const termApprovalTok = 'term:' + String(merged.approval_id);
      globalThis.ccodeTrackApprovalWait?.begin?.('terminal', termApprovalTok);
      const endTermApprovalTrack = () => {
        globalThis.ccodeTrackApprovalWait?.end?.(termApprovalTok, 'terminal');
      };
      const renderApprovalReceipt = (allow) => {
        endTermApprovalTrack();
        approvals.classList.remove('is-dock-waiting');
        if (allow) {
          // Keep chat stream clean like Codex — step Activity & composer permission pill track execution/grants.
          approvals.classList.remove('is-resolved', 'is-allowed', 'is-denied');
          approvals.innerHTML = '';
          approvals.hidden = true;
          return;
        }
        approvals.classList.add('is-resolved', 'is-denied');
        approvals.innerHTML = '';
        const rec = document.createElement('div');
        rec.className = 'hsa-receipt';
        const mk = document.createElement('span');
        mk.className = 'hsa-receipt-mark';
        mk.textContent = '✕';
        const tx = document.createElement('span');
        tx.className = 'cc-receipt-text';
        tx.textContent = zhLoc ? '已拒绝执行该命令' : 'Command denied';
        rec.append(mk, tx);
        approvals.appendChild(rec);
      };

      const submitDecision = async (allow, remember = false) => {
        if (deciding || approvals.hidden) return;
        deciding = true;
        endTermApprovalTrack();
        if (btnGroup) btnGroup.querySelectorAll('button').forEach(b => { b.disabled = true; });
        if (typeof document !== 'undefined') document.removeEventListener?.('keydown', onApprovalKey, true);
        try {
          const result = await apiJson('/api/terminal/approve', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({id: merged.approval_id, allow, remember: Boolean(allow && remember && prefixKey), session_id: this.cid}),
          });
          if (!result.ok && !result.result && allow) throw Error(result.output || 'Approval failed');
          const remPrefix = result.remembered_prefix || (allow && remember ? prefixKey : '');
          renderApprovalReceipt(allow, remPrefix);
          if (allow && remember) globalThis.ccodeRefreshPermissions?.(this.cid);
        } catch (error) {
          deciding = false;
          if (btnGroup) btnGroup.querySelectorAll('button').forEach(b => { b.disabled = false; });
          if (typeof document !== 'undefined' && !dockHandle) document.addEventListener?.('keydown', onApprovalKey, true);
          toast(error.message, 'err');
        }
      };

      const onApprovalKey = (e) => {
        if (deciding || approvals.hidden || this.finished) {
          if (typeof document !== 'undefined') document.removeEventListener?.('keydown', onApprovalKey, true);
          return;
        }
        const tag = String(e.target?.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || e.target?.isContentEditable) return;
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); submitDecision(false, false); }
        else if (e.key === 'Enter' && e.shiftKey && prefixKey && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); e.stopPropagation(); submitDecision(true, true); }
        else if (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); e.stopPropagation(); submitDecision(true, false); }
      };

      let btnGroup = null;
      const showDock = typeof globalThis !== 'undefined' ? globalThis.ccodeShowApprovalDock : null;
      if (typeof showDock === 'function') {
        const termIconSvg = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>';
        dockHandle = showDock({
          eyebrow: zhLoc ? '权限请求' : 'Permissions',
          eyebrowIcon: termIconSvg,
          badge: zhLoc ? '终端执行' : 'Terminal',
          ariaLabel: zhLoc ? '确认执行终端命令' : 'Approve terminal command',
          headlineParts: zhLoc
            ? [{ text: '是否允许在终端执行以下命令？' }]
            : [{ text: 'Allow running this command in terminal?' }],
          command: cmdPreview || '',
          commandLabel: zhLoc ? 'PowerShell / 终端命令' : 'Shell command',
          subtitle: (reasonPreview && reasonPreview !== cmdPreview)
            ? reasonPreview
            : (zhLoc ? '该命令属于安全模式受控操作，确认后将在当前终端执行。' : 'Controlled command under Safe mode; runs in this terminal once approved.'),
          allowOnceLabel: zhLoc ? '允许一次' : 'Allow once',
          rememberLabel: prefixKey ? (zhLoc ? `本会话允许 ${prefixKey}` : `Allow ${prefixKey} in chat`) : '',
          rememberSub: zhLoc ? `当前对话内自动放行 ${prefixKey} 类单条命令，随时可撤销` : `Auto-allow "${prefixKey}" commands in this session`,
          extraOption: {
            label: zhLoc ? '本会话切换为信任模式' : 'Switch terminal to Trust mode',
            sub: zhLoc ? '自动放行常规命令（仍严格拦截高危毁灭命令）' : 'Auto-run standard commands (denylist stays active)',
            value: 'trust_terminal',
          },
          onDecide: async (allow, remember, reason, decisionScope) => {
            if (reason === 'abort') return;
            if (allow && decisionScope === 'trust_terminal') {
              try {
                await apiJson('/api/terminal/policy', {
                  method: 'POST', headers: {'Content-Type': 'application/json'},
                  body: JSON.stringify({session_id: this.cid, policy: 'trust'}),
                });
                const sel = typeof document !== 'undefined' ? document.getElementById('termPolicy') : null;
                if (sel) sel.value = 'trust';
                globalThis.ccodeRefreshPermissions?.(this.cid);
              } catch {}
            }
            void submitDecision(allow, remember && decisionScope !== 'trust_terminal');
          },
        });
      }

      if (dockHandle) {
        approvals.classList.add('is-dock-waiting');
        approvals.innerHTML = '<div class="hsa-receipt"><span class="hsa-wait-dot"></span><span>' +
          (zhLoc ? '等待下方权限确认…' : 'Waiting for approval below…') + '</span></div>';
        approvals._cleanupKey = () => { dockHandle?.close?.(); dockHandle = null; };
      } else {
        const header = document.createElement('div');
        header.className = 'hsa-head';
        header.innerHTML =
          '<span class="hsa-ico" aria-hidden="true"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg></span>' +
          '<span class="hsa-title">' + (zhLoc ? '需要确认执行命令' : 'Command approval required') + '</span>' +
          '<span class="hsa-badge">' + (zhLoc ? '安全确认' : 'Safe mode') + '</span>';
        approvals.appendChild(header);

        if (cmdPreview) {
          const codeBox = document.createElement('code');
          codeBox.className = 'hsa-cmd';
          codeBox.textContent = '$ ' + cmdPreview;
          approvals.appendChild(codeBox);
        }
        if (reasonPreview && reasonPreview !== cmdPreview) {
          const reasonEl = document.createElement('p');
          reasonEl.className = 'hsa-reason';
          reasonEl.textContent = reasonPreview;
          approvals.appendChild(reasonEl);
        }

        const foot = document.createElement('div');
        foot.className = 'hsa-foot';
        const hint = document.createElement('span');
        hint.className = 'hsa-hint';
        hint.textContent = prefixKey
          ? (zhLoc ? '按 Enter 允许一次 · ⇧Enter 本会话允许同类 · Esc 拒绝' : 'Enter once · ⇧Enter session · Esc deny')
          : (zhLoc ? '按 Enter 允许执行 · Esc 拒绝' : 'Enter to allow · Esc to deny');
        btnGroup = document.createElement('div');
        btnGroup.className = 'hsa-actions';

        const denyButton = document.createElement('button');
        denyButton.type = 'button';
        denyButton.className = 'hs-deny';
        denyButton.title = zhLoc ? '拒绝 (Esc)' : 'Deny (Esc)';
        denyButton.textContent = zhLoc ? '拒绝' : 'Deny';
        denyButton.addEventListener('click', () => submitDecision(false, false));
        btnGroup.appendChild(denyButton);

        if (prefixKey) {
          const remButton = document.createElement('button');
          remButton.type = 'button';
          remButton.className = 'hs-remember';
          remButton.title = zhLoc ? `本会话内自动允许 ${prefixKey} 类命令 (⇧↵)` : `Auto-allow "${prefixKey}" in this session (⇧↵)`;
          remButton.textContent = zhLoc ? `本会话允许 ${prefixKey}` : `Allow ${prefixKey}`;
          remButton.addEventListener('click', () => submitDecision(true, true));
          btnGroup.appendChild(remButton);
        }

        const allowButton = document.createElement('button');
        allowButton.type = 'button';
        allowButton.className = 'hs-allow';
        allowButton.title = zhLoc ? '允许一次 (Enter)' : 'Allow once (Enter)';
        allowButton.innerHTML = (zhLoc ? '允许' : 'Allow') + ' <span class="cc-enter-glyph" aria-hidden="true">↵</span>';
        allowButton.addEventListener('click', () => submitDecision(true, false));
        btnGroup.appendChild(allowButton);
        foot.append(hint, btnGroup);
        approvals.appendChild(foot);
        approvals._cleanupKey = () => {
          if (typeof document !== 'undefined') document.removeEventListener?.('keydown', onApprovalKey, true);
        };
        if (typeof document !== 'undefined') document.addEventListener?.('keydown', onApprovalKey, true);
      }
    }
    this.updateHeading();
    if (typeof window !== 'undefined') window.ccodeRefreshTrace?.();
    if (!this.finished) scrollDown();
  }
  resetStream() {
    if (this._raf && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this._raf);
      this._raf = 0;
    }
    if (this._trailingTimer) {
      clearTimeout(this._trailingTimer);
      this._trailingTimer = 0;
    }
    this.text = '';
    this.lastRenderAt = 0;
    this.stableText = '';
    this.stableNode = null;
    this._liveTail = null;
    this._liveCodePre = null;
    this._liveCodeNode = null;
    this.answerEl.textContent = '';
    this.answerEl.classList.remove('is-streaming');
    this.root.classList.remove('is-streaming');
    if (!this.finished && !this.steps.size && !this.events.length) {
      this.pending.hidden = false;
      this.answerEl.hidden = true;
    }
    this.updateHeading();
  }
  renderAnswerText() {
    const text = this.text;
    // Legacy thinking transcripts can reinterpret the entire message at the end.
    if (/\*\*(?:思考过程|thinking)/i.test(text)) {
      this.stableText = '';
      this.stableNode = null;
      this._liveCodePre = null;
      this._liveCodeNode = null;
      this.answerEl.innerHTML = fmtMsg(text);
      return;
    }
    if (this.stableText == null || !text.startsWith(this.stableText)) {
      this.stableText = '';
      this.stableNode = null;
      this._liveCodePre = null;
      this._liveCodeNode = null;
    }
    const tail = text.slice(this.stableText.length);
    // Keep an unfinished plain paragraph in place. Markdown syntax, structural
    // changes and the final pass always go through the full renderer.
    const paragraph = this.answerEl.lastChild;
    if (!this.finished && paragraph?.tagName === 'P' &&
        paragraph.previousSibling === this.stableNode && paragraph.childNodes.length === 1 &&
        paragraph.firstChild.nodeType === 3 && paragraph.firstChild.length >= 8) {
      const node = paragraph.firstChild;
      const delta = tail.slice(node.length);
      if (delta && /^[\p{L}\p{N} ，。！？、；：（）“”‘’…]+$/u.test(delta) &&
          tail.startsWith(node.data) && !/[\n\r@:/\\]/.test(node.data)) {
        node.appendData(delta);
        return;
      }
    }
    // A live fence grows only through delta(). Recheck the unfinished line
    // for a closing fence split between chunks before appending plain text.
    if (!this.finished && this._liveCodeNode && this._liveCodePre?.parentNode === this.answerEl &&
        tail.startsWith(this._liveTail) && this._liveCodeNode.firstChild?.appendData) {
      const previous = this._liveTail.length;
      const changed = tail.slice(this._liveTail.lastIndexOf('\n') + 1);
      if (!changed.includes('```')) {
        const added = tail.slice(previous);
        this._liveCodeNode.firstChild.appendData(added);
        this._liveTail = tail;
        const extra = added.split('\n').length - 1;
        if (extra) {
          this._liveLines += extra;
          this._liveCodeStatus.textContent = typeof lang === 'undefined' || lang === 'zh'
            ? `正在生成 · ${this._liveLines} 行` : `Generating · ${this._liveLines} lines`;
        }
        return;
      }
    }
    let boundary = 0;
    let fenced = false;
    let openFenceStart = -1;
    let openFenceLang = '';
    // Only seal blocks after a complete blank line. Multiline TeX stays in
    // the editable tail so the Markdown renderer can resolve its delimiters.
    let start = 0;
    let end;
    while ((end = tail.indexOf('\n', start)) !== -1) {
      const line = tail.slice(start, end);
      if (!fenced && /\$\$|\\[[(]/.test(line)) break;
      if (fenced ? /^\s*```\s*$/.test(line) : /^\s*```[^`]*$/.test(line)) {
        fenced = !fenced;
        if (fenced) {
          openFenceStart = start;
          openFenceLang = line.replace(/^\s*```/, '').trim();
        } else {
          openFenceStart = -1;
        }
      }
      start = end + 1;
      if (!fenced && !line.trim()) boundary = start;
    }
    // Check the trailing line (no final '\n') so a closing ``` at EOF exits fenced state.
    if (start < tail.length) {
      const lastLine = tail.slice(start);
      if (fenced && /^\s*```\s*$/.test(lastLine)) {
        fenced = false;
        openFenceStart = -1;
      }
    }
    if (boundary) {
      while (this.answerEl.lastChild && this.answerEl.lastChild !== this.stableNode) {
        this.answerEl.lastChild.remove();
      }
      this._liveCodePre = null;
      this._liveCodeNode = null;
      const completed = tail.slice(0, boundary);
      this.answerEl.insertAdjacentHTML('beforeend', fmtMsg(completed));
      this.stableText += completed;
      this.stableNode = this.answerEl.lastChild;
      const rest = tail.slice(boundary);
      if (rest) this.answerEl.insertAdjacentHTML('beforeend', fmtMsg(rest));
      return;
    }
    // Fast path for a long unclosed fenced code block while streaming: reuse the
    // live <code> node via textContent instead of rebuilding the entire HTML block.
    // Once the turn finishes, always fall through to full Markdown rendering (highlighting, buttons, SVG preview).
    if (
      !this.finished && fenced && openFenceStart === 0 && tail.length > 1200 &&
      typeof document !== 'undefined' && typeof this.answerEl.appendChild === 'function'
    ) {
      const firstNl = tail.indexOf('\n');
      const codeBody = firstNl >= 0 ? tail.slice(firstNl + 1) : '';
      this._liveTail = tail;
      const liveLines = this._liveLines = codeBody ? codeBody.split('\n').length : 0;
      const zh = typeof lang === 'undefined' || lang === 'zh';
      if (this._liveCodeNode && this._liveCodePre && this._liveCodePre.parentNode === this.answerEl) {
        this._liveCodeNode.textContent = codeBody;
        if (this._liveCodeStatus) this._liveCodeStatus.textContent = zh ? `正在生成 · ${liveLines} 行` : `Generating · ${liveLines} lines`;
        return;
      }
      while (this.answerEl.lastChild && this.answerEl.lastChild !== this.stableNode) {
        this.answerEl.lastChild.remove();
      }
      const wrap = document.createElement('div');
      wrap.className = 'md-code is-streaming-code';
      const head = document.createElement('div');
      head.className = 'md-code-head';
      const langSpan = document.createElement('span');
      langSpan.className = 'md-code-lang';
      langSpan.textContent = openFenceLang || 'code';
      const pill = document.createElement('span');
      pill.className = 'md-code-streaming-pill';
      const dot = document.createElement('span');
      dot.className = 'mcs-dot';
      const txt = document.createElement('span');
      txt.className = 'mcs-txt';
      txt.textContent = zh ? `正在生成 · ${liveLines} 行` : `Generating · ${liveLines} lines`;
      pill.append(dot, txt);
      head.append(langSpan, pill);
      const pre = document.createElement('pre');
      const code = document.createElement('code');
      code.textContent = codeBody;
      pre.appendChild(code);
      wrap.append(head, pre);
      this.answerEl.appendChild(wrap);
      this._liveCodePre = wrap;
      this._liveCodeNode = code;
      this._liveCodeStatus = txt;
      return;
    }
    while (this.answerEl.lastChild && this.answerEl.lastChild !== this.stableNode) {
      this.answerEl.lastChild.remove();
    }
    this._liveTail = null;
    this._liveCodePre = null;
    this._liveCodeNode = null;
    if (tail) this.answerEl.insertAdjacentHTML('beforeend', fmtMsg(tail));
  }
  _flushStreamRender() {
    const now = Date.now();
    const len = this.text.length;
    const pending = len - (this.stableText?.length || 0);
    const interval = this._liveCodeNode && pending > 4000 ? 32 : pending > 40000 ? 160 : pending > 16000 ? 110 : pending > 4000 ? 64 : 0;
    const remaining = interval - (now - (this.lastRenderAt || 0));
    if (remaining > 0) {
      if (!this._trailingTimer) {
        this._trailingTimer = setTimeout(() => {
          this._trailingTimer = 0;
          if (!this.finished) this._flushStreamRender();
        }, remaining);
      }
      return;
    }
    const follow = chatNearBottom();
    this.renderAnswerText();
    this.lastRenderAt = now;
    scrollDown(false, follow);
  }
  delta(text) {
    if (!text || this.finished) return;
    if (this._reasoningEl && !this._thinkingDone && String(text).trim()) this.settleThinking();
    const wasEmpty = !this.text;
    this.text += text;
    if (wasEmpty) {
      this._liveStatus = '';
      if (this.liveFoot) this.liveFoot.hidden = true;
      this.pending.hidden = true;
      this.answerEl.hidden = false;
      this.answerEl.classList.add('is-streaming');
      this.root.classList.add('is-streaming');
    }
    if (wasEmpty && this.steps.size) {
      const vals = [...this.steps.values()];
      const stillActive = vals.some(s => s.status === 'running' || s.status === 'pending' || s.status === 'failed');
      if (!stillActive && globalThis.document?.body?.dataset?.uiSkin !== 'elements') this.activity.open = false;
      this.updateHeading();
    }
    if (this._trailingTimer) return;
    if (typeof requestAnimationFrame === 'undefined') {
      this._flushStreamRender();
      return;
    }
    if (!this._raf) {
      this._raf = requestAnimationFrame(() => {
        this._raf = 0;
        if (this.finished) return;
        this._flushStreamRender();
      });
    }
  }
  updateHeading() {
    if ((!this.steps.size && !this.events.length) || !this.activity?.querySelector) return;
    const zh = typeof lang === 'undefined' || lang === 'zh';
    const values = [...this.steps.values()];
    const pending = values.some(s => s.status === 'pending');
    const failed = values.filter(s => s.status === 'failed').length;
    const runningStep = [...values].reverse().find(s => s.status === 'running') || null;
    const activeFile = runningStep ? shortTargetName(runningStep.path || runningStep.summary || '') : '';
    const label = this.activity.querySelector('.ha-label');
    const metaEl = this.activity.querySelector('.ha-meta');

    let reads = 0, edits = 0, cmds = 0, browserOps = 0, desktopOps = 0, subagents = 0, docs = 0;
    for (const s of values) {
      const tool = String(s.tool || '');
      if (['host_file_read', 'project_file_read', 'project_file_outline', 'project_file_search', 'host_folder_read', 'host_file_list', 'host_info', 'mac_system_info', 'win_system_info', 'read_attachment'].includes(tool)) reads++;
      else if (['project_file_write', 'project_file_patch'].includes(tool)) edits++;
      else if (tool === 'terminal_run' || tool.startsWith('terminal_')) cmds++;
      else if (tool === 'builtin_browser' || tool.startsWith('browser_') || s.type === 'browser') browserOps++;
      else if (tool === 'computer_use' || tool === 'computer_use_task' || s.type === 'computer') desktopOps++;
      else if (tool === 'invoke_subagent' || tool.startsWith('subagent_') || s.type === 'subagent') subagents++;
      else if (tool.startsWith('office_')) docs++;
    }

    let activityShimmer = false;
    if (!this.finished) {
      if (pending) {
        label.textContent = zh ? '等待你的批准' : 'Waiting for approval';
        activityShimmer = true;
      } else if (runningStep && (runningStep.tool === 'builtin_browser' || String(runningStep.tool || '').startsWith('browser_') || runningStep.type === 'browser')) {
        label.textContent = runningStep.phase === 'login'
          ? (zh ? '等待网页登录' : 'Waiting for browser sign-in')
          : (zh ? '正在操作内建浏览器' : 'Operating browser');
        activityShimmer = true;
      } else if (runningStep && (runningStep.tool === 'computer_use' || runningStep.tool === 'computer_use_task' || runningStep.type === 'computer')) {
        label.textContent = zh ? '正在操控桌面' : 'Operating desktop';
        activityShimmer = true;
      } else if (runningStep && (runningStep.tool === 'invoke_subagent' || runningStep.type === 'subagent')) {
        const rName = String(runningStep.role || runningStep.subagent_type || '').trim();
        label.textContent = zh ? `子代理运行中${rName ? ' · ' + rName : ''}` : `Subagent running${rName ? ' · ' + rName : ''}`;
        activityShimmer = true;
      } else if (runningStep && String(runningStep.tool || '').startsWith('office_')) {
        label.textContent = zh ? '正在处理办公文档' : 'Processing Office document';
        activityShimmer = true;
      } else if (runningStep && String(runningStep.tool || '').startsWith('mcp__')) {
        label.textContent = zh ? '正在调用插件' : 'Calling plugin';
        activityShimmer = true;
      } else if (runningStep && ['project_file_write', 'project_file_patch'].includes(runningStep.tool) && activeFile) {
        label.textContent = zh ? `正在编辑 ${activeFile}` : `Editing ${activeFile}`;
        activityShimmer = true;
      } else if (runningStep && runningStep.tool === 'project_file_outline' && activeFile) {
        label.textContent = zh ? `正在提取 ${activeFile} 大纲` : `Outlining ${activeFile}`;
        activityShimmer = true;
      } else if (runningStep && ['project_file_read', 'host_file_read'].includes(runningStep.tool) && activeFile) {
        label.textContent = zh ? `正在分析 ${activeFile}` : `Analyzing ${activeFile}`;
        activityShimmer = true;
      } else if (runningStep && ['host_info', 'mac_system_info', 'win_system_info'].includes(runningStep.tool)) {
        label.textContent = zh ? '正在读取本机配置' : 'Reading system info';
        activityShimmer = true;
      } else if (runningStep && (runningStep.tool === 'terminal_run' || runningStep.tool === 'terminal_start')) {
        const shortCmd = String(runningStep.summary || '').trim();
        label.textContent = zh ? `正在执行 ${shortCmd || '命令'}` : `Running ${shortCmd || 'command'}`;
        activityShimmer = true;
      } else if (this.text) {
        label.textContent = zh ? '执行完成' : 'Worked for';
      } else if (this._reasoningEl) {
        label.textContent = zh ? '已执行' : 'Activity';
      } else if (this.mode === 'plan') {
        label.textContent = zh ? '正在规划方案' : 'Planning';
        activityShimmer = true;
      } else if (values.length) {
        label.textContent = zh ? '正在整理结果' : 'Working…';
        activityShimmer = true;
      } else {
        label.textContent = zh ? '正在思考…' : 'Thinking…';
        activityShimmer = true;
      }
      label.classList.toggle('is-shimmer', activityShimmer);
    } else {
      label.classList.remove('is-shimmer');
      const allComputer = values.length > 0 && values.every(s => s.tool === 'computer_use' || s.tool === 'computer_use_task' || s.type === 'computer');
      if (values.some(s => ['denied', 'cancelled'].includes(s.status))) {
        label.textContent = allComputer ? (zh ? '桌面任务已停止' : 'Desktop task stopped') : (zh ? '已停止或拒绝' : 'Stopped or denied');
      } else if (failed) {
        label.textContent = allComputer ? (zh ? '桌面任务未完成' : 'Desktop task incomplete') : (zh ? `${failed} 项失败` : `${failed} failed`);
      } else if (this.mode === 'plan') {
        label.textContent = zh ? '方案规划完成' : 'Plan ready';
      } else {
        label.textContent = zh ? '执行完成' : 'Worked for';
      }
    }

    if (this.finished && this.mode !== 'plan' && !failed && values.length && values.every(s => s.status === 'completed')) {
      const categories = new Set();
      for (const s of values) {
        const t = String(s.tool || '');
        if (s.command === 'list_user_folder') categories.add(zh ? '已查看文件夹' : 'Listed folder');
        else if (t === 'local_read') categories.add(s.command === 'open_target' ? (zh ? '已打开应用' : 'Opened app') : (zh ? '已查询本机信息' : 'Read device info'));
        else if (t === 'builtin_browser' || t.startsWith('browser_') || s.type === 'browser') categories.add(zh ? '已操作内建浏览器' : 'Used browser');
        else if (t === 'computer_use' || t === 'computer_use_task' || s.type === 'computer') categories.add(zh ? '已操控桌面' : 'Operated desktop');
        else if (t === 'invoke_subagent' || t.startsWith('subagent_') || s.type === 'subagent') categories.add(zh ? '已委派子代理' : 'Ran subagents');
        else if (t.startsWith('office_')) categories.add(zh ? '已处理办公文档' : 'Processed Office docs');
        else if (t.startsWith('mcp__')) categories.add(zh ? '已调用插件' : 'Used plugins');
        else if (/web_search|search_web/.test(t)) categories.add(zh ? '已搜索网页' : 'Searched the web');
        else if (/search/.test(t)) categories.add(zh ? '已搜索文件' : 'Searched files');
        else if (/file_read|file_outline|folder_read|file_list|read_attachment/.test(t)) categories.add(zh ? '已读取文件' : 'Read files');
        else if (/file_write|file_patch/.test(t)) categories.add(zh ? '已编辑文件' : 'Edited files');
        else if (t === 'terminal_run' || t.startsWith('terminal_')) categories.add(zh ? '已运行命令' : 'Ran commands');
      }
      if (categories.size) label.textContent = [...categories].join(zh ? '、' : ', ');
    }
    if (metaEl) {
      const bits = [];
      if (reads) bits.push(zh ? `读取 ${reads}` : `${reads} read`);
      if (edits) bits.push(zh ? `编辑 ${edits}` : `${edits} edit`);
      if (cmds) bits.push(zh ? `命令 ${cmds}` : `${cmds} cmd`);
      if (browserOps) bits.push(zh ? `浏览器 ${browserOps}` : `${browserOps} browser`);
      if (desktopOps) bits.push(zh ? `桌面 ${desktopOps}` : `${desktopOps} desktop`);
      if (subagents) bits.push(zh ? `子代理 ${subagents}` : `${subagents} agent`);
      if (docs) bits.push(zh ? `文档 ${docs}` : `${docs} doc`);
      if (!bits.length && values.length) bits.push(zh ? `${values.length} 步` : `${values.length} steps`);
      metaEl.textContent = bits.join(' · ');
      metaEl.hidden = !bits.length;
    }

    this.activity.querySelector('.ha-duration').textContent = formatTurnDuration(this.elapsed ?? Date.now() - this.started);
    this.activity.classList.toggle('is-running', !this.finished && activityShimmer);
    if (this._reasoningEl && !this._thinkingDone && !this.finished) {
      const metaEl = this._reasoningEl.querySelector('.ht-meta');
      if (metaEl) metaEl.textContent = this._formatThinkingMeta(this._reasoningChunks.join('\n\n').length);
    }
    if (this.liveFoot) {
      const showLiveFoot = Boolean(this._liveStatus && !this.finished && !this.text && this.steps.size > 0 && !pending && !runningStep);
      this.liveFoot.hidden = !showLiveFoot;
    }
  }
  finish(status, { skipFlush = false } = {}) {
    status ||= this.activity.dataset.state || 'completed';
    if (this._raf && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(this._raf);
      this._raf = 0;
    }
    if (this._trailingTimer) {
      clearTimeout(this._trailingTimer);
      this._trailingTimer = 0;
    }
    if (this.timer) clearInterval(this.timer);
    this.finished = true; this.elapsed ??= Date.now() - this.started;
    this._liveStatus = '';
    this.pending.hidden = true;
    if (this.liveFoot) this.liveFoot.hidden = true;
    if (this._reasoningEl) {
      this.settleThinking();
    }
    if (!skipFlush && this.text && !this.answerEl.querySelector('.msg-tools')) {
      this.renderAnswerText();
    }
    for (const [key, step] of this.steps) {
      if (step.status === 'running' || (step.status === 'pending' && ['cancelled','failed'].includes(status))) {
        const done = status === 'completed' && (step.tool === 'computer_use' || step.type === 'computer');
        this.step({...step, call_id:key, type:undefined, status:done ? 'completed' : status === 'failed' ? 'failed' : 'cancelled', ok:done});
      }
    }
    const values = [...this.steps.values()];
    const allComputer = values.length > 0 && values.every(s => s.tool === 'computer_use' || s.tool === 'computer_use_task' || s.type === 'computer');
    globalThis.CCodeScheme?.sources(this.answerEl, values, this.changes);
    const hasStepProblem = values.some(s => ['failed', 'denied', 'cancelled', 'pending'].includes(s.status));
    // Antigravity + Claude + Codex ergonomics: keep healthy traces (and desktop turns whose
    // single explanation is rendered directly in the reply bubble) cleanly collapsed by default.
    if (!this._userToggledActivity) {
      this.activity.open = (allComputer && Boolean(this.text)) ? false : hasStepProblem || globalThis.document?.body?.dataset?.uiSkin === 'elements';
    }
    this.activity.dataset.state = status;
    this.updateHeading();
    this.answerEl.classList.remove('is-streaming');
    this.root.classList.remove('is-streaming');
  }
  snapshot() {
    if (!this.steps.size && !this.verification && !this.changes?.length && !this.taskId && !this.events?.length && (this.mode || 'agent') === 'agent') return null;
    return {
      mode: this.mode,
      steps: this.events.map(e => (e.type === 'think' || e.type === 'reasoning' || e.type === 'steer') ? e : this.steps.get(e.call_id)).filter(Boolean).slice(-80).map(s => ({...s, output: String(s.output || '').slice(0, 6000)})),
      verification: this.verification,
      telemetry: this.telemetry,
      changes: this.changes,
      task_id: this.taskId,
      completed_at: this.completedAt,
      duration_ms: this.elapsed ?? Date.now() - this.started,
      thinking_ms: this._thinkingElapsedMs || 0,
      status: this.activity.dataset.state || 'completed'
    };
  }
  showVerification(value) {
    if (!value || !['passed','failed','not_verified'].includes(value.status)) return;
    const checks = value.checks || [];
    // Never clutter casual chat or unedited turns with an empty "自动验证：未验证" box.
    if (value.status === 'not_verified' && !checks.length) return;
    this.verification = value;
    if (!this.verificationEl) {
      this.verificationEl = document.createElement('details');
      this.verificationEl.className = 'harness-verification';
    }
    const result = this.changesEl || this.answerEl;
    if (this.verificationEl.parentNode !== result) result.append(this.verificationEl);
    const labels = lang === 'zh' ? {passed:'已通过',failed:'未通过',not_verified:'未验证'} : {passed:'Passed',failed:'Failed',not_verified:'Not verified'};
    const summary = document.createElement('summary');
    const passed = checks.filter(check => check.ok === true && check.exit_code === 0).length;
    const failed = checks.filter(check => check.ok === false || (check.exit_code != null && check.exit_code !== 0)).length;
    const tally = checks.length ? (lang === 'zh' ? ` · ${passed} 项通过 · ${failed} 项失败` : ` · ${passed} passed · ${failed} failed`) : '';
    summary.textContent = (lang === 'zh' ? '自动验证：' : 'Verification: ') + labels[value.status] + tally;
    const reason = document.createElement('p'); reason.textContent = value.reason || '';
    this.verificationEl.dataset.status = value.status;
    this.verificationEl.replaceChildren(summary, reason);
    for (const check of checks) {
      const output = document.createElement('pre');
      output.textContent = `${check.command || ''}\nexit ${check.exit_code ?? '—'}\n${check.output || ''}`;
      this.verificationEl.append(output);
    }
  }
  setChanges(changes, taskId) {
    this.showChanges(changes, taskId);
  }
  static filterRealChanges(changes) {
    if (!Array.isArray(changes)) return [];
    return changes.filter(c => {
      if (!c || !c.path) return false;
      const p = String(c.path).toLowerCase().replace(/\\/g, '/');
      if (/(?:^|\/)(?:browser_profile|appdata\/local\/cyberfox|application support\/cyberfox)(?:\/|$)|(?:^|\/)transportsecurity$/.test(p)) return false;
      if (/(?:^|\/)(?:cyberfox_runs|cyberfox_uploads)\//.test(p)) return false;
      if (/\.(?:sqlite|sqlite3|sqlite3-wal|sqlite3-shm|db-wal|db-shm)$/.test(p)) return false;
      const added = Number(c.added || 0);
      const removed = Number(c.removed || 0);
      const hasDiff = Boolean(c.diff && String(c.diff).trim());
      if (added === 0 && removed === 0 && !hasDiff && (!c.status || c.status === 'modified')) return false;
      return true;
    });
  }
  showChanges(changes, taskId) {
    const real = HarnessTurn.filterRealChanges(changes);
    if (!real.length) {
      if (this.changesEl) { this.changesEl.remove(); this.changesEl = null; }
      return;
    }
    this.changes = real;
    if (taskId) this.taskId = taskId;
    if (this.changesEl) this.changesEl.remove();
    this.changesEl = renderChangesCard(real, this.taskId);
    const tools = this.answerEl.querySelector('.msg-tools');
    if (tools) tools.before(this.changesEl);
    else this.answerEl.appendChild(this.changesEl);
  }
  renderNextActions(finalChanges, verification, computerRecovery = null) {
    this.root.querySelector('.harness-next-bar')?.remove();
    if (typeof document === 'undefined') return;
    const zh = typeof lang === 'undefined' || lang === 'zh';
    if (this.mode === 'plan' && !['cancelled', 'failed'].includes(this.activity?.dataset?.state)) {
      const bar = document.createElement('div');
      bar.className = 'harness-next-bar is-plan-cta';
      bar.innerHTML =
        '<div class="hnb-info"><span class="hnb-badge">Plan</span><span>' + (zh ? '规划已就绪 · 本轮未修改任何文件' : 'Plan ready · No files modified yet') + '</span></div>' +
        '<div class="hnb-actions">' +
          '<button type="button" class="hnb-btn is-primary" data-hnb="approve-plan">' + (zh ? '批准并执行' : 'Approve & Execute') + '</button>' +
          '<button type="button" class="hnb-btn" data-hnb="revise-plan">' + (zh ? '调整计划' : 'Revise plan') + '</button>' +
        '</div>';
      bar.querySelector('[data-hnb="approve-plan"]')?.addEventListener('click', () => window.ccodeApprovePlan?.());
      bar.querySelector('[data-hnb="revise-plan"]')?.addEventListener('click', () => {
        const inp = $('userInput');
        if (inp) {
          inp.placeholder = zh ? '输入对上述计划的调整意见…' : 'Describe adjustments to the plan…';
          inp.focus();
        }
      });
      this.root.appendChild(bar);
      return;
    }
    const realChanges = HarnessTurn.filterRealChanges(finalChanges);
    const chips = [];
    if (computerRecovery?.kind === 'switch_vision_model') {
      chips.push({
        id: 'switch-vision-model',
        label: zh ? '切换视觉模型' : 'Switch vision model',
        primary: true,
        run: () => {
          const btn = document.getElementById('composerModel');
          if (btn) btn.click();
          else if (typeof openSettings === 'function') openSettings('providerSelect');
        },
      });
      chips.push({
        id: 'computer-takeover',
        label: zh ? '手动接管' : 'Take over manually',
        primary: false,
        run: () => void window.ccodeComputerTakeover?.(),
      });
    } else if (computerRecovery?.kind === 'enable_screenshot_share') {
      chips.push({
        id: 'open-computer-panel',
        label: zh ? '打开 Computer 面板' : 'Open Computer panel',
        primary: true,
        run: () => window.ccodeShowComputer?.(),
      });
      chips.push({
        id: 'computer-takeover',
        label: zh ? '手动接管' : 'Take over manually',
        primary: false,
        run: () => void window.ccodeComputerTakeover?.(),
      });
    }
    if (verification?.status === 'failed') {
      chips.push({
        label: zh ? '修复失败项' : 'Fix verification errors',
        primary: true,
        run: () => submitMessage(zh ? '请根据以上未通过的验证报错修复问题，并重新运行验证。' : 'Fix the failing verification checks above and re-verify.'),
      });
    }
    if (realChanges.length && !verification?.checks?.length) {
      chips.push({
        label: zh ? '运行测试验证' : 'Run tests & verify',
        primary: false,
        run: () => submitMessage(zh ? '请运行相关测试并验证以上改动是否全部通过。' : 'Run relevant tests to verify the changes above.'),
      });
    }
    if (realChanges.length) {
      chips.push({
        label: zh ? '展开 Diff' : 'Toggle diffs',
        primary: false,
        run: () => {
          const diffs = this.changesEl?.querySelectorAll('.hc-diff');
          if (diffs?.length) {
            const anyHidden = [...diffs].some(d => d.hidden);
            diffs.forEach(d => { d.hidden = !anyHidden; });
            if (anyHidden) this.changesEl?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
          } else if (this.taskId && window.ccodeOpenTaskReview) {
            window.ccodeOpenTaskReview(this.taskId);
          }
        },
      });
    }
    if (!chips.length && typeof window !== 'undefined' && window.CcodeArtifacts?.collect && this.text) {
      const turnArts = window.CcodeArtifacts.collect([{ type: 'agent', text: this.text }]).filter(a => !a.isFile && (a.kind === 'svg' || a.kind === 'html'));
      const firstArt = turnArts[0];
      if (firstArt) {
        chips.push({
          label: zh ? `在右侧栏查看 ${firstArt.name}` : `Preview ${firstArt.name}`,
          primary: false,
          run: () => window.CcodeArtifacts?.openCodeInSidebar?.({ lang: firstArt.kind, code: firstArt.text, name: firstArt.name }),
        });
      }
    }
    if (!chips.length) return;
    const bar = document.createElement('div');
    bar.className = 'harness-next-bar is-chips';
    for (const chip of chips) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'hnb-btn' + (chip.primary ? ' is-primary' : '');
      if (chip.id && btn.dataset) btn.dataset.hnb = chip.id;
      btn.textContent = chip.label;
      btn.addEventListener('click', chip.run);
      bar.appendChild(btn);
    }
    this.root.appendChild(bar);
  }
  answer(text, {mode = null, status = 'completed', persist = true, directory = null, verification = null, changes = null, taskId = null, telemetry = null, completedAt = null, historySeq = null, userSeq = null, computerRecovery = null} = {}) {
    const follow = !window.__ccodeBulkRender && chatNearBottom();
    if (mode) { this.mode = mode; this.root.dataset.mode = mode; }
    this.text = String(text || '');
    this.completedAt = completedAt || this.completedAt || Date.now();
    this.taskId = taskId || this.taskId;
    this.telemetry = telemetry;
    this.finish(status, { skipFlush: true });
    this.answerEl.hidden = false;
    if (directory) this.answerEl.replaceChildren();
    else this.renderAnswerText();
    if(directory) this.answerEl.appendChild(renderDirectory(directory));
    else bindListedNames(this.answerEl, [...this.steps.values()]);
    addMessageTools(this.answerEl, 'agent', this.text, this.completedAt);
    const tools = this.answerEl.querySelector('.msg-tools');
    if (tools) {
      const metaBits = [];
      const zh = typeof lang === 'undefined' || lang === 'zh';
      if (this.mode === 'plan') metaBits.push(zh ? '规划模式' : 'Plan');
      else if (this.mode === 'ask') metaBits.push(zh ? '问答模式' : 'Ask');
      if ((this.elapsed || 0) >= 1000) metaBits.push(formatTurnDuration(this.elapsed));
      const tel = this.telemetry || {};
      const fmtCompactMs = (ms) => {
        const n = Math.max(0, Math.round(Number(ms)));
        return n >= 1000 ? (n / 1000).toFixed(1) + 's' : n + 'ms';
      };
      const ackMs = Number.isFinite(tel.send_to_ack_ms) ? tel.send_to_ack_ms
        : (Number.isFinite(tel.preparation_ms) ? tel.preparation_ms : (Number.isFinite(tel.prep_ms) ? tel.prep_ms : null));
      const ttftMs = Number.isFinite(tel.net_first_token_ms) ? tel.net_first_token_ms
        : (Number.isFinite(tel.first_text_ms) ? tel.first_text_ms : (Number.isFinite(tel.first_token_ms) ? tel.first_token_ms : null));
      const waitMs = Number(tel.approval_wait_ms || tel.read_approval_ms || 0);
      if (ackMs != null) metaBits.push((zh ? '确认 ' : 'Ack ') + fmtCompactMs(ackMs));
      if (ttftMs != null) metaBits.push((zh ? '首字 ' : 'TTFT ') + fmtCompactMs(ttftMs));
      if (waitMs > 0) metaBits.push((zh ? '审批等待 ' : 'Approval ') + fmtCompactMs(waitMs));
      const outTok = Number(tel.output_tokens || tel.out_tokens || tel.completion_tokens || 0);
      const tps = Number(tel.reported_tok_per_sec || tel.tok_per_sec || tel.tok_per_s || tel.tokens_per_second || 0);
      const isEstimated = tel.tokens_estimated === true || tel.usage_source === 'estimated';
      const isProvider = tel.usage_source === 'provider' || (tel.tokens_estimated === false && outTok > 0);
      if (outTok > 0) metaBits.push((outTok >= 1000 ? (outTok / 1000).toFixed(1) + 'k' : outTok) + ' tok');
      if (tps > 0) metaBits.push(Math.round(tps) + ' tok/s');
      if (isEstimated) metaBits.push(zh ? '估算' : 'Est.');
      else if (isProvider) metaBits.push(zh ? '服务商上报' : 'Provider');
      if (metaBits.length) {
        const pill = document.createElement('span');
        pill.className = 'turn-meta-pill';
        if (isEstimated) pill.dataset.usageSource = 'estimated';
        else if (isProvider) pill.dataset.usageSource = 'provider';
        pill.textContent = metaBits.join(' · ');
        const tipParts = [];
        if (ackMs != null) tipParts.push((zh ? '发送至确认 ' : 'Send→Ack ') + fmtCompactMs(ackMs));
        if (Number.isFinite(tel.after_accept_ms)) tipParts.push((zh ? '确认至首字 ' : 'Ack→First ') + fmtCompactMs(tel.after_accept_ms));
        if (ttftMs != null) tipParts.push((zh ? '首字耗时 ' : 'TTFT ') + fmtCompactMs(ttftMs));
        if (waitMs > 0) tipParts.push((zh ? '审批等待 ' : 'Approval wait ') + fmtCompactMs(waitMs));
        if (isEstimated) tipParts.push(zh ? '服务商未返回 Token 用量，当前为字符估算值' : 'Provider did not report tokens; showing character estimate');
        else if (isProvider) tipParts.push(zh ? '服务商接口真实上报用量' : 'Provider-reported token usage');
        if (tipParts.length) pill.title = tipParts.join(' · ');
        tools.prepend(pill);
      }
    }
    if ((this.steps.size || this._reasoningEl) && tools) {
      const traceBtn = document.createElement('button');
      traceBtn.type = 'button';
      traceBtn.className = 'msg-tool';
      traceBtn.title = lang === 'zh' ? '查看执行轨迹 (Trajectory)' : 'View Trajectory';
      traceBtn.setAttribute('aria-label', traceBtn.title);
      traceBtn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="6" x2="10" y2="6"/><line x1="14" y1="6" x2="20" y2="6"/><line x1="4" y1="12" x2="16" y2="12"/><line x1="4" y1="18" x2="12" y2="18"/><circle cx="12" cy="6" r="1.5"/><circle cx="18" cy="12" r="1.5"/><circle cx="14" cy="18" r="1.5"/></svg>';
      traceBtn.addEventListener('click', () => window.ccodeSetChatSubView?.('trace'));
      tools.appendChild(traceBtn);
    }
    const regen = document.createElement('button');
    regen.type = 'button'; regen.className = 'msg-tool'; regen.title = t('regenerate'); regen.setAttribute('aria-label', t('regenerate'));
    regen.innerHTML = regenIcon(); regen.addEventListener('click', regenerateLast);
    tools?.appendChild(regen);
    const finalChanges = changes?.length ? changes : this.changes;
    if (finalChanges?.length || this.taskId) this.showChanges(finalChanges || [], this.taskId);
    const finalVer = verification || this.verification;
    if (finalVer) this.showVerification(finalVer);
    if (this.verificationEl && !this.changesEl && tools) tools.before(this.verificationEl);
    this.renderNextActions(finalChanges, finalVer, computerRecovery);
    if (persist && !this.committed) {
      chatHistory.push({type:'agent', text:this.text, activity:this.snapshot(), directory, seq:historySeq});
      const user = [...chatHistory].reverse().find(m => m.type === 'user');
      if (user && userSeq && !user.seq) user.seq = userSeq;
      saveChatHistory(); this.committed = true;
      if (typeof window !== 'undefined' && !window.__ccodeBulkRender) {
        try { window.CcodeArtifacts?.onTurnCompleted?.(this.text, finalChanges); } catch {}
        try { window.ccodeRefreshTrace?.(); } catch {}
      }
    }
    if (typeof window !== 'undefined' && window.__ccodeBulkRender) return;
    if (typeof scheduleUIUpdate === 'function') scheduleUIUpdate({ rail: true });
    else renderChatRail();
    scrollDown(false, follow);
  }
  error(message) {
    this.finish('failed');
    const zh = typeof lang === 'undefined' || lang === 'zh';
    const raw = String(message || '');
    const cleanMsg = raw.replace(/^(?:对话错误|Chat error)\s*[:：]\s*/i, '').trim() || raw;
    const isModelOrConnErr = /404|401|403|ollama|model|api key|模型|接口|连接|connect|not found|timeout/i.test(cleanMsg);

    const card = document.createElement('div');
    card.className = 'harness-error';
    card.setAttribute('role', 'alert');

    const head = document.createElement('div');
    head.className = 'he-head';
    head.innerHTML =
      '<span class="he-ico" aria-hidden="true"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg></span>' +
      '<span class="he-title">' + escapeStepHtml(zh ? (isModelOrConnErr ? '模型请求失败' : '请求未完成') : 'Request failed') + '</span>';

    const body = document.createElement('div');
    body.className = 'he-body';
    body.textContent = cleanMsg;

    const actions = document.createElement('div');
    actions.className = 'he-actions';
    if (typeof regenerateLast === 'function') {
      const retryBtn = document.createElement('button');
      retryBtn.type = 'button';
      retryBtn.className = 'he-btn is-primary';
      retryBtn.textContent = zh ? '重试' : 'Retry';
      retryBtn.addEventListener('click', () => regenerateLast());
      actions.appendChild(retryBtn);
    }
    const privacyPane = /文件与文件夹|Files?\s*(?:and|&)\s*Folders?|无法访问\s*(?:Desktop|Documents|Downloads|桌面|文稿|下载)/i.test(cleanMsg)
      ? 'files'
      : /辅助功能|Accessibility/i.test(cleanMsg)
        ? 'accessibility'
        : /屏幕录制|Screen\s*Recording/i.test(cleanMsg)
          ? 'screen_recording'
          : (/隐私与安全性|系统权限/i.test(cleanMsg) ? 'files' : '');
    if (privacyPane && typeof document !== 'undefined' && document.documentElement?.classList?.contains?.('mac-client')) {
      const permBtn = document.createElement('button');
      permBtn.type = 'button';
      permBtn.className = 'he-btn';
      permBtn.textContent = zh ? '前往系统设置授权 →' : 'Open System Settings →';
      permBtn.addEventListener('click', async () => {
        try {
          await fetch('/api/windows/open-privacy', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({pane: privacyPane}),
          });
        } catch {}
      });
      actions.appendChild(permBtn);
    }
    if (isModelOrConnErr) {
      const setBtn = document.createElement('button');
      setBtn.type = 'button';
      setBtn.className = 'he-btn';
      setBtn.textContent = zh ? '检查模型设置' : 'Model settings';
      setBtn.addEventListener('click', () => {
        document.getElementById('tbSettings')?.click();
        document.querySelector('[data-settings-section="model"]')?.click();
      });
      actions.appendChild(setBtn);
    }

    card.append(head, body);
    if (actions.childElementCount) card.appendChild(actions);
    this.root.appendChild(card);
    chatHistory.push({type:'system', text:raw}); saveChatHistory();
  }
}
// Only fixed shapes and palette values enter SVG markup, never filename text.
const fileIcons = (() => {
  const icons = new Map();
  function add(extensions, type, art) {
    const svg = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="none" aria-hidden="true">' + art + '</svg>';
    for (const ext of extensions.split(' ')) icons.set(ext, {type, svg});
  }
  const path = (color, d) => '<path fill="' + color + '" d="' + d + '"/>';
  const stroke = (color, d, width = 1.4) => '<path stroke="' + color + '" stroke-width="' + width + '" stroke-linecap="round" stroke-linejoin="round" d="' + d + '"/>';
  const dot = (x, y, r, color = 'white') => '<circle cx="' + x + '" cy="' + y + '" r="' + r + '" fill="' + color + '"/>';
  const page = (color, detail = '') => path(color, 'M2 3a2 2 0 0 1 2-2h5l5 5v7a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z') +
    '<path fill="white" opacity=".55" d="M9 1v3.5A1.5 1.5 0 0 0 10.5 6H14Z"/>' + detail;
  const panel = color => '<rect x="1" y="2" width="14" height="12" rx="2.5" fill="' + color + '"/>';
  const cube = (top, left, right) => path(top,'M8 1 15 5 8 9 1 5Z') +
    path(left,'M1 5 8 9v6L1 11Z') + path(right,'M15 5 8 9v6l7-4Z');
  const layers = (top, bottom) => path(bottom,'M1 9.5 8 6l7 3.5L8 14Z') + path(top,'M1 6 8 2l7 4-7 4Z');
  const lines = stroke('white','M5 8.5h6M5 11.5h4',1.25);
  add('', 'cfg', page('#94a3b8'));
  add('txt log rst rtf doc docx odt pages', 'doc', page('#528dea',lines));
  add('md markdown mdx', 'md', page('#8976de',lines));
  add('pdf', 'pdf', page('#e46069',stroke('white','M4.6 11.8Q8 10 7.4 6.4Q8 10.4 11.4 11L5 10',1.1)));
  add('py pyi pyw', 'py', '<g transform="scale(.667)"><path fill="#2563eb" d="M11.9 2C7.8 2 8.1 3.8 8.1 3.8v2.1h3.9v.7H6.5S4 6.3 4 10.3s2.2 3.8 2.2 3.8h1.3v-1.9s-.1-2.2 2.2-2.2h3.8s2.1 0 2.1-2V4.5S16 2 11.9 2Zm-2.1 1.5a.8.8 0 1 1 0 1.6.8.8 0 0 1 0-1.6Z"/><path fill="#16a34a" d="M12.1 22c4.1 0 3.8-1.8 3.8-1.8v-2.1H12v-.7h5.5s2.5.3 2.5-3.7-2.2-3.8-2.2-3.8h-1.3v1.9s.1 2.2-2.2 2.2h-3.8s-2.1 0-2.1 2v3.5S8 22 12.1 22Zm2.1-1.5a.8.8 0 1 1 0-1.6.8.8 0 0 1 0 1.6Z"/></g>');
  add('js mjs cjs', 'js', cube('#ffda72','#e8a831','#bd7a22'));
  add('ts mts cts', 'ts', cube('#8acaff','#508fe9','#3462bf'));
  const orbit = '<ellipse cx="8" cy="8" rx="7" ry="3" stroke="currentColor" stroke-width="1.2"/>';
  const atom = color => '<g color="' + color + '">' + orbit + '<g transform="rotate(60 8 8)">' + orbit +
    '</g><g transform="rotate(120 8 8)">' + orbit + '</g>' + dot(8,8,1.5,color) + '</g>';
  add('jsx','js',atom('#20b5c7'));
  add('tsx','ts',atom('#659af3'));
  add('vue','sh',layers('#57d3a9','#268b78'));
  add('svelte','html',layers('#ff9770','#e45834'));
  add('c cc cpp cxx h hpp hh hxx cs', 'cpp', cube('#b3bafa','#8989df','#6357be'));
  add('kt kts', 'kt', layers('#c590ff','#8259db'));
  add('swift', 'swift', path('#f77748','M1 3q4 5 9 6L5 2l7 5-1-5q6 6 3 12l-3-2Q5 15 1 9l6 1Z'));
  add('go','go',stroke('#34b6cf','M1 5h8q4 0 3-3M3 8h10q3 0 1 3M1 11h7q3 0 1 3',1.8));
  add('java class jar', 'java', stroke('#e5804e','M6 4Q5 3 7 1M9 4l1-2M2 14h10') +
    stroke('#609be4','M11 7h3v2q0 2-3 2') + path('#609be4','M2 6h10v3a5 4 0 0 1-10 0Z'));
  add('rs','rs',stroke('#da8455','M8 1v14M1 8h14M3 3l10 10M13 3 3 13',2.4) +
    dot(8,8,5.8,'#da8455') + dot(8,8,2.4,'#ffeadd'));
  add('css scss sass less styl', 'css',path('#9674df','M2 1h12v5a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z') +
    path('#7650c0','M2 6h12v1a2 2 0 0 1-2 2h-2v4a2 2 0 0 1-4 0V9H4a2 2 0 0 1-2-2Z') + stroke('#e1d7fe','M5 1v3M8 1v2',1));
  add('html htm xml fxml plist xhtml', 'html',panel('#ea8051') + stroke('white','M3 6h10M6 6v6',1.2) + dot(3.8,4,0.8));
  add('json jsonc json5 jsonl ipynb', 'json', stroke('#d8a13b','M8 4v4M3 11V8h10v3',1.6) +
    dot(8,3,2.3,'#e6aa36') + dot(3,12,2.4,'#f4bd4e') + dot(13,12,2.4,'#f4bd4e'));
  add('toml yaml yml ini cfg conf properties env editorconfig npmrc', 'cfg',
    stroke('#8498b7','M2 4h12M2 8h12M2 12h12') + dot(5,4,2,'#6895de') + dot(11,8,2,'#6895de') + dot(7,12,2,'#6895de'));
  add('lock', 'lock',stroke('#c18b3b','M5 8V5a3 3 0 0 1 6 0v3',2) + path('#e6ab4b','M3 7h10v6q0 2-2 2H5q-2 0-2-2Z') + dot(8,11,1.2));
  add('gitignore gitattributes gitmodules', 'git',stroke('#e5734f','M4 3v10M4 10Q12 10 12 4',1.8) +
    dot(4,3,2.2,'#ec805d') + dot(4,13,2.2,'#ec805d') + dot(12,4,2.2,'#ec805d'));
  add('sh bash zsh command ps1 bat cmd fish', 'sh',panel('#399e86') + stroke('#e5fff8','M4 6h8M4 9h4',1.5) + dot(11,10,1.2));
  add('make cmake gradle', 'sh',path('#8295b4','M2 2a4 4 0 0 0 5 5l6 7 2-2-7-6a4 4 0 0 0-5-5l3 3-2 1Z') + stroke('#7692c3','M2 14 13 3',2.5));
  add('dockerfile','ts',path('#359ee3','M1 8h11l3-2q-1 8-8 8-5 0-6-6Z') + path('#63bdf5','M2 4h3v3H2zM6 4h3v3H6zM6 0h3v3H6zM10 4h3v3h-3z'));
  add('sql sqlite sqlite3 db db3', 'sql',path('#478fdf','M2 4h12v8c0 4-12 4-12 0Z') +
    '<ellipse cx="8" cy="4" rx="6" ry="3" fill="#87c7ff"/>' + stroke('#cae5ff','M3 9q5 3 10 0',1.2));
  add('png jpg jpeg gif webp ico bmp avif heic tif tiff psd', 'img',panel('#40af94') + dot(5,5.5,1.5,'#fff6b8') +
    path('#d7fff1','M2.5 12 6 8l2 2 3-4 3 6Z'));
  add('svg ai eps fig', 'img',stroke('#d684c2','M2 13Q2 3 13 3M2 3h11',1.6) + dot(2,3,1.8,'#ba65b0') +
    dot(13,3,2.2,'#ba65b0') + dot(2.5,13,2.2,'#ba65b0'));
  add('csv xls xlsx ods tsv numbers', 'sheet',panel('#36a676') + stroke('#ddfff0','M2 6h12M2 10h12M6 6v7M10 6v7',1));
  add('ppt pptx odp key', 'slides',panel('#e47850') + dot(8,8,4) + path('#e47850','M8 3v5h5Z'));
  add('mp4 webm mov mkv avi m4v gifv', 'video',path('#9a72df','M3 3h6q2 0 2 2v6q0 2-2 2H3q-2 0-2-2V5q0-2 2-2ZM12 6l3-2v8l-3-2Z'));
  add('wav mp3 aac ogg flac m4a opus', 'audio',stroke('#d269a5','M2 7v2M5 4v8M8 1.8v12.4M11 5v6M14 7v2',1.9));
  add('zip gz tar rar 7z bz2 xz tgz', 'archive',page('#c99654',stroke('#fff1d2','M6 2h1M5 4h1M6 6h1M5 8h1',1.5) + dot(6,11.5,1.7)));
  return icons;
})();

function changeFileIcon(filename, inline = false) {
  const name = String(filename || '').split(/[\\/]/).pop().toLowerCase();
  let ext = name.includes('.') ? name.split('.').pop() : '';
  if (name === 'dockerfile' || name.startsWith('dockerfile.')) ext = 'dockerfile';
  if (name === 'makefile' || name === 'cmakelists.txt') ext = 'make';
  if (name.startsWith('.env.')) ext = 'env';
  const {type, svg} = fileIcons.get(ext) || fileIcons.get('');
  return '<span class="' + (inline ? 'md-file-badge' : 'hc-icon') + ' ext-' + type + '" aria-hidden="true">' + svg + '</span>';
}
function countDiffLines(change) {
  if (typeof change.added === 'number' && typeof change.removed === 'number') {
    return {added: change.added, removed: change.removed};
  }
  const lines = String(change.diff || '').split('\n');
  let added = 0, removed = 0;
  for (const line of lines) {
    if (line.startsWith('+') && !line.startsWith('+++')) added++;
    else if (line.startsWith('-') && !line.startsWith('---')) removed++;
  }
  return {added, removed};
}
function renderColoredDiffHtml(rawDiff) {
  return String(rawDiff || '').split('\n').map(line => {
    let cls = 'hc-dl';
    if (/^(?:diff --git|index [0-9a-f]|--- |\+\+\+ )/.test(line)) cls += ' is-hdr';
    else if (line.startsWith('@@')) cls += ' is-hunk';
    else if (line.startsWith('+')) cls += ' is-add';
    else if (line.startsWith('-')) cls += ' is-del';
    return '<span class="' + cls + '">' + escapeStepHtml(line) + '</span>';
  }).join('\n');
}

function renderDiffStatBar(added, removed) {
  const a = Math.max(0, Number(added || 0));
  const r = Math.max(0, Number(removed || 0));
  const total = a + r;
  if (!total) return '';
  let addN = a ? Math.max(1, Math.round((a / total) * 5)) : 0;
  let delN = r ? Math.max(1, Math.round((r / total) * 5)) : 0;
  if (a && r && addN + delN > 5) {
    if (addN >= delN) addN = 5 - delN;
    else delN = 5 - addN;
  }
  const neuN = Math.max(0, 5 - addN - delN);
  return '<span class="hc-stat-bar" aria-hidden="true">' +
    '<i class="is-add"></i>'.repeat(addN) +
    '<i class="is-del"></i>'.repeat(delN) +
    '<i class="is-neu"></i>'.repeat(neuN) +
    '</span>';
}

function renderChangesCard(changes, taskId) {
  const card = document.createElement('section');
  card.className = 'harness-changes';
  let totalAdded = 0, totalRemoved = 0;
  const enriched = changes.map(c => {
    const counts = countDiffLines(c);
    totalAdded += counts.added;
    totalRemoved += counts.removed;
    const rawPath = String(c.path || '');
    const name = c.name || rawPath.split(/[\\/]/).pop() || rawPath;
    const lastSep = Math.max(rawPath.lastIndexOf('/'), rawPath.lastIndexOf('\\'));
    const dir = c.dir || (lastSep >= 0 ? rawPath.slice(0, lastSep) : '.');
    return {...c, name, dir, added: counts.added, removed: counts.removed};
  });
  const head = document.createElement('div');
  head.className = 'hc-header';
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'hc-toggle';
  toggle.setAttribute('aria-expanded', 'true');
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const countLabel = zh ? `${enriched.length} 个文件有变更` : `${enriched.length} file${enriched.length === 1 ? '' : 's'} changed`;
  toggle.innerHTML = `<span class="hc-title">${countLabel}</span><span class="hc-add">+${totalAdded}</span><span class="hc-del">-${totalRemoved}</span>${renderDiffStatBar(totalAdded, totalRemoved)}<span class="hc-caret">⌄</span>`;
  const headActions = document.createElement('div');
  headActions.className = 'hc-head-actions';
  const combinedPatch = enriched.map(c => c.diff).filter(Boolean).join('\n\n');
  if (combinedPatch) {
    const copyPatchBtn = document.createElement('button');
    copyPatchBtn.type = 'button';
    copyPatchBtn.className = 'hc-review-btn hc-copy-patch';
    copyPatchBtn.textContent = zh ? '复制补丁' : 'Copy patch';
    copyPatchBtn.addEventListener('click', async () => {
      if (typeof copyText === 'function') await copyText(combinedPatch);
      const prev = copyPatchBtn.textContent;
      copyPatchBtn.textContent = zh ? '已复制' : 'Copied';
      setTimeout(() => { copyPatchBtn.textContent = prev; }, 1100);
    });
    headActions.appendChild(copyPatchBtn);
  }
  const reviewBtn = document.createElement('button');
  reviewBtn.type = 'button';
  reviewBtn.className = 'hc-review-btn';
  reviewBtn.innerHTML = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="9" y1="13" x2="15" y2="13"/><line x1="9" y1="17" x2="13" y2="17"/></svg><span>Review</span>';
  reviewBtn.querySelector('span').textContent = taskId ? (zh ? '打开审阅' : 'Open review') : (zh ? '展开 Diff' : 'Toggle diff');
  reviewBtn.addEventListener('click', () => {
    if (typeof window.ccodeOpenTaskReview === 'function' && taskId) {
      window.ccodeOpenTaskReview(taskId);
    } else {
      const diffs = [...card.querySelectorAll('.hc-diff')];
      const anyHidden = diffs.some(d => d.hidden);
      diffs.forEach(pre => { pre.hidden = !anyHidden; });
    }
  });
  headActions.appendChild(reviewBtn);
  head.append(toggle, headActions);
  const list = document.createElement('ul');
  list.className = 'hc-list';
  for (const item of enriched) {
    const li = document.createElement('li');
    li.className = 'hc-item';
    const row = document.createElement('div');
    row.className = 'hc-row';
    const mainBtn = document.createElement('button');
    mainBtn.type = 'button';
    mainBtn.className = 'hc-row-main';
    mainBtn.innerHTML = changeFileIcon(item.name);
    const nameEl = document.createElement('strong');
    nameEl.className = 'hc-file-name';
    nameEl.textContent = item.name;
    const dirEl = document.createElement('span');
    dirEl.className = 'hc-file-dir';
    dirEl.textContent = shortDirPath(item.dir);
    dirEl.title = item.dir;
    mainBtn.append(nameEl, dirEl);
    mainBtn.addEventListener('click', () => {
      if (taskId && window.ccodeOpenTaskReview) {
        window.ccodeOpenTaskReview(taskId, item.path);
      } else if (item.diff) {
        const d = li.querySelector('.hc-diff');
        if (d) d.hidden = !d.hidden;
      } else if (typeof window.ccodeOpenFile === 'function' && item.path) {
        window.ccodeOpenFile(item.path, { diff: item.diff || '' });
      }
    });
    const statsEl = document.createElement('span');
    statsEl.className = 'hc-file-stats';
    statsEl.innerHTML = `<span class="hc-add">+${item.added}</span><span class="hc-del">-${item.removed}</span>${renderDiffStatBar(item.added, item.removed)}`;
    row.append(mainBtn, statsEl);
    if (item.diff) {
      const diffToggle = document.createElement('button');
      diffToggle.type = 'button';
      diffToggle.className = 'hc-diff-toggle';
      diffToggle.textContent = 'Diff';
      diffToggle.title = zh ? '展开/收起内联 Diff' : 'Toggle inline diff';
      diffToggle.addEventListener('click', ev => {
        ev.stopPropagation();
        const d = li.querySelector('.hc-diff');
        if (d) {
          d.hidden = !d.hidden;
          diffToggle.classList.toggle('is-open', !d.hidden);
        }
      });
      row.appendChild(diffToggle);
    }
    li.append(row);
    if (item.diff) {
      const diffEl = document.createElement('pre');
      diffEl.className = 'hc-diff';
      diffEl.hidden = true;
      diffEl.innerHTML = renderColoredDiffHtml(item.diff);
      li.append(diffEl);
    }
    list.append(li);
  }
  toggle.addEventListener('click', () => {
    const collapsed = card.classList.toggle('is-collapsed');
    list.hidden = collapsed;
    toggle.setAttribute('aria-expanded', String(!collapsed));
  });
  card.append(head, list);
  return card;
}
function beginTurn() {
  turnStartTs = Date.now();
  harnessTurn = null;
  if (typeof window !== 'undefined') window.ccodeWakeTerminalPolling?.();
}
function startHarness(options) { return harnessTurn ||= new HarnessTurn(options); }
function liveStepAdd(step) { startHarness().step(step); }
function finishLiveProcess() { harnessTurn?.finish(); }
function renderChatSteps(steps) { for (const step of steps || []) liveStepAdd(step); }
function endTurn(force) {
  if (!force && activeRunId) return;
  harnessTurn?.finish(); harnessTurn = null; turnStartTs = null;
}
function bindListedNames(answer, steps) {
  if (!answer?.querySelectorAll || !window.ccodeRevealChatEntry) return;
  const roots = new Set(['Desktop','Documents','Downloads']);
  const lists = steps.filter(s => s.tool === 'host_file_list' && s.command === 'list_user_folder' &&
    roots.has(s.summary) && (s.ok || s.status === 'completed'));
  const turn = answer.closest?.('.harness-turn');
  if (turn && lists.length) turn._listedFolders = lists;
  if (turn && !lists.length) {
    // Limit follow-up references to earlier, rendered turns in this conversation.
    let previous = turn.previousElementSibling;
    for (let i = 0; previous && i < 20; i++, previous = previous.previousElementSibling) {
      if (previous._listedFolders?.length) {
        lists.push(...previous._listedFolders);
        break;
      }
    }
  }
  if (!lists.length) return;
  for (const code of answer.querySelectorAll('code')) {
    if (code.closest('pre,button,a,[data-open-path]')) continue;
    const name = code.textContent;
    if (!name || name.startsWith('.') || /[\\/\r\n]/.test(name)) continue;
    // Older turns stored the approved folder but no names. Verify on click.
    const sources = [...new Set(lists.filter(s => Array.isArray(s.listed_names)
      ? s.listed_names.includes(name) : !!code.closest('li')).map(s => s.summary))];
    if (sources.length !== 1) continue;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'chat-entry-link';
    button.title = (lang === 'zh' ? '在右侧文件树中打开 ' : 'Show in explorer ') + sources[0] + '/' + name;
    button.onclick = e => {
      e.stopPropagation();
      window.ccodeRevealChatEntry(sources[0],name);
    };
    code.replaceWith(button);
    button.append(code);
  }
}

function renderSavedHarness(text, activity, directory) {
  activity ||= {};
  directory ||= directoryFromActivity(activity);
  const view = new HarnessTurn({restored:true, mode:activity.mode || 'agent'});
  view.elapsed = activity.duration_ms || 0;
  view._thinkingElapsedMs = activity.thinking_ms || 0;
  for (const step of activity.steps || []) view.step(step);
  view.answer(text, {mode:activity.mode || 'agent', persist:false, status:activity.status, directory, verification:activity.verification, changes:activity.changes, taskId:activity.task_id, telemetry:activity.telemetry, completedAt:activity.completed_at});
}
function formatTurnDuration(ms) {
  const seconds = Math.max(1, Math.round(ms / 1000));
  return seconds < 60 ? seconds + 's' : Math.floor(seconds / 60) + 'm ' + seconds % 60 + 's';
}

function renderDirectory(data) {
  const root=document.createElement('section');root.className='directory-result';
  const header=document.createElement('div');header.className='directory-header';
  const title=document.createElement('h3');title.textContent=data.title||'目录内容';
  const counts=document.createElement('p');counts.textContent=lang==='zh'?`${data.total} 项 · ${data.folders.length} 个文件夹 · ${data.files.length} 个文件`:`${data.total} items · ${data.folders.length} folders · ${data.files.length} files`;
  header.append(title,counts);
  const search=document.createElement('input');search.className='directory-search';search.type='search';search.placeholder=lang==='zh'?'筛选文件名…':'Filter by name…';search.setAttribute('aria-label',search.placeholder);
  const grid=document.createElement('div');grid.className='directory-grid';
  const sections=[];
  for(const kind of ['folders','files']){
    const section=document.createElement('section');section.className='directory-section';
    const heading=document.createElement('h4');heading.textContent=(kind==='folders'?(lang==='zh'?'文件夹':'Folders'):(lang==='zh'?'文件':'Files'))+' · '+data[kind].length;
    const list=document.createElement('ul');list.className='directory-list';
    for(const entry of data[kind]){
      const name=typeof entry==='string'?entry:entry.name;
      const row=document.createElement('li');row.dataset.name=name.toLocaleLowerCase();
      const icon=document.createElement('span');icon.className='directory-icon';
      icon.innerHTML=kind==='folders'?'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M3 7V5h6l2 2h10v13H3Z"/></svg>':'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M5 3h9l5 5v13H5Zm9 0v6h5"/></svg>';
      const label=document.createElement('span');label.className='directory-name';label.textContent=name;label.title=name;
      row.append(icon,label);
      if(kind==='files'){const size=document.createElement('span');size.className='directory-size';size.textContent=fmtSize(entry.size);row.append(size);}
      list.append(row);
    }
    section.append(heading,list);grid.append(section);sections.push(list);
  }
  search.addEventListener('input',()=>{const query=search.value.trim().toLocaleLowerCase();for(const list of sections)for(const row of list.children)row.hidden=!row.dataset.name.includes(query);});
  const source=document.createElement('div');source.className='directory-source';source.textContent=data.command;
  root.append(header,search,grid,source);return root;
}

function directoryFromActivity(activity) {
  const step=[...(activity.steps||[])].reverse().find(s=>s.tool==='terminal_run'&&/^ls(?:\s|$)/.test(s.summary||''));
  if(!step)return null;
  const folders=[],files=[];
  for(const line of String(step.output||'').split('\n')){
    const match=line.trim().match(/^([dlbcps-][rwxStTs-]{9})[@+]?\s+\d+\s+\S+\s+\S+\s+([\d,]+)\s+[A-Z][a-z]{2}\s+\d+\s+[\d:]+\s+(.+)$/);
    if(!match||['.','..'].includes(match[3]))continue;
    if(match[1].startsWith('d'))folders.push(match[3]);else files.push({name:match[3],size:Number(match[2].replaceAll(',',''))});
  }
  if(!folders.length&&!files.length)return null;
  return {title:(step.summary||'').includes('Desktop')?'桌面文件':'目录内容',command:step.summary,folders,files,total:folders.length+files.length};
}

function highlightCodeLine(line, ext) {
  const raw = String(line ?? '');
  if (!raw) return ' ';
  const langExt = String(ext || '').toLowerCase();

  const scan = (text, re, renderMatch) => {
    let out = '';
    let last = 0;
    for (const m of text.matchAll(re)) {
      const idx = m.index ?? 0;
      if (idx > last) out += escapeStepHtml(text.slice(last, idx));
      out += renderMatch(m);
      last = idx + m[0].length;
    }
    if (last < text.length) out += escapeStepHtml(text.slice(last));
    return out || ' ';
  };

  // Markdown (.md / .markdown / .mdx)
  if (['md', 'markdown', 'mdx'].includes(langExt)) {
    if (/^\s*#{1,6}\s+/.test(raw)) {
      return '<span class="tok-heading">' + escapeStepHtml(raw) + '</span>';
    }
    if (/^\s*```/.test(raw)) {
      return '<span class="tok-meta">' + escapeStepHtml(raw) + '</span>';
    }
    if (/^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$/.test(raw) || /^\s*(?:[-*_]){3,}\s*$/.test(raw)) {
      return '<span class="tok-punct">' + escapeStepHtml(raw) + '</span>';
    }
    const mdRe = /(`[^`]+`)|(\*\*[^*]+\*\*|__[^_]+__)|(\[[^\]]+\]\([^)]+\))|(^\s*(?:>\s*|[-*+]\s+|\d+\.\s+))|(\|)/g;
    return scan(raw, mdRe, (m) => {
      const tok = escapeStepHtml(m[0]);
      if (m[1]) return '<span class="tok-code">' + tok + '</span>';
      if (m[2]) return '<span class="tok-bold">' + tok + '</span>';
      if (m[3]) return '<span class="tok-link">' + tok + '</span>';
      if (m[4]) return '<span class="tok-kw">' + tok + '</span>';
      if (m[5]) return '<span class="tok-punct">' + tok + '</span>';
      return tok;
    });
  }

  // XML / HTML / FXML / SVG / Vue / Svelte / Plist
  if (['html', 'htm', 'xml', 'fxml', 'svg', 'vue', 'svelte', 'plist'].includes(langExt)) {
    const xmlRe = /(<!--[\s\S]*?-->)|(<\?[\s\S]*?\?>|<!DOCTYPE[^>]*>)|(<\/?[\w:.-]+)|(\/?>)|([\w:.-]+)(\s*=\s*)("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')/gi;
    return scan(raw, xmlRe, (m) => {
      if (m[1]) return '<span class="tok-comment">' + escapeStepHtml(m[1]) + '</span>';
      if (m[2]) return '<span class="tok-meta">' + escapeStepHtml(m[2]) + '</span>';
      if (m[3]) return '<span class="tok-tag">' + escapeStepHtml(m[3]) + '</span>';
      if (m[4]) return '<span class="tok-punct">' + escapeStepHtml(m[4]) + '</span>';
      if (m[5]) {
        return '<span class="tok-attr">' + escapeStepHtml(m[5]) + '</span>' +
          '<span class="tok-punct">' + escapeStepHtml(m[6]) + '</span>' +
          '<span class="tok-str">' + escapeStepHtml(m[7]) + '</span>';
      }
      return escapeStepHtml(m[0]);
    });
  }

  // JSON / JSONC
  if (['json', 'jsonc'].includes(langExt)) {
    const jsonRe = /(\/\/.*$|\/\*[\s\S]*?\*\/)|("(?:\\.|[^"\\])*")(?=\s*:)|("(?:\\.|[^"\\])*")|\b(true|false|null)\b|(-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)/g;
    return scan(raw, jsonRe, (m) => {
      const tok = escapeStepHtml(m[0]);
      if (m[1]) return '<span class="tok-comment">' + tok + '</span>';
      if (m[2]) return '<span class="tok-attr">' + tok + '</span>';
      if (m[3]) return '<span class="tok-str">' + tok + '</span>';
      if (m[4]) return '<span class="tok-kw">' + tok + '</span>';
      if (m[5]) return '<span class="tok-num">' + tok + '</span>';
      return tok;
    });
  }

  // YAML / TOML / Properties / INI / Env
  if (['yml', 'yaml', 'toml', 'ini', 'cfg', 'conf', 'properties', 'env'].includes(langExt)) {
    if (/^\s*[#;]/.test(raw)) return '<span class="tok-comment">' + escapeStepHtml(raw) + '</span>';
    if (/^\s*\[[^\]]+\]\s*$/.test(raw)) return '<span class="tok-sel">' + escapeStepHtml(raw) + '</span>';
    const kvRe = /(^\s*(?:-\s+)?[\w.-]+)(\s*[:=])|(#.*$)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|\b(true|false|null|yes|no|on|off)\b|\b(\d+(?:\.\d+)?)\b/gi;
    return scan(raw, kvRe, (m) => {
      if (m[1]) return '<span class="tok-attr">' + escapeStepHtml(m[1]) + '</span><span class="tok-punct">' + escapeStepHtml(m[2]) + '</span>';
      const tok = escapeStepHtml(m[0]);
      if (m[3]) return '<span class="tok-comment">' + tok + '</span>';
      if (m[4]) return '<span class="tok-str">' + tok + '</span>';
      if (m[5]) return '<span class="tok-kw">' + tok + '</span>';
      if (m[6]) return '<span class="tok-num">' + tok + '</span>';
      return tok;
    });
  }

  // CSS / SCSS / Less
  if (['css', 'scss', 'less'].includes(langExt)) {
    const cssRe = /(\/\*[\s\S]*?\*\/|\/\/.*$)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(@[\w-]+)|(--[\w-]+|#[0-9a-fA-F]{3,8}\b|\b\d+(?:\.\d+)?(?:px|rem|em|vh|vw|s|ms|%)\b)|([a-z-]+)(?=\s*:)|(^[\s.#][\w-]+)/g;
    return scan(raw, cssRe, (m) => {
      const tok = escapeStepHtml(m[0]);
      if (m[1]) return '<span class="tok-comment">' + tok + '</span>';
      if (m[2]) return '<span class="tok-str">' + tok + '</span>';
      if (m[3]) return '<span class="tok-meta">' + tok + '</span>';
      if (m[4]) return '<span class="tok-val">' + tok + '</span>';
      if (m[5]) return '<span class="tok-prop">' + tok + '</span>';
      if (m[6]) return '<span class="tok-sel">' + tok + '</span>';
      return tok;
    });
  }

  // Shell / Command / PowerShell / Batch
  if (['sh', 'bash', 'zsh', 'command', 'ps1', 'bat', 'cmd'].includes(langExt)) {
    if (/^#!/.test(raw)) return '<span class="tok-meta">' + escapeStepHtml(raw) + '</span>';
    const shRe = /(#.*$)|("(?:\\.|[^"\\])*"|'[^']*')|(\$\{[^}]+\}|\$[A-Za-z_][\w:]*)|(\s--?[\w-]+)|\b(if|then|else|elif|fi|for|in|do|done|while|until|case|esac|function|local|export|unset|return|exit|set|echo|printf|cd|pwd|source|sudo|env|exec)\b/g;
    return scan(raw, shRe, (m) => {
      const tok = escapeStepHtml(m[0]);
      if (m[1]) return '<span class="tok-comment">' + tok + '</span>';
      if (m[2]) return '<span class="tok-str">' + tok + '</span>';
      if (m[3]) return '<span class="tok-attr">' + tok + '</span>';
      if (m[4]) return '<span class="tok-num">' + tok + '</span>';
      if (m[5]) return '<span class="tok-kw">' + tok + '</span>';
      return tok;
    });
  }

  // SQL
  if (langExt === 'sql') {
    const sqlRe = /(--.*$|\/\*[\s\S]*?\*\/)|('(?:''|[^'])*')|\b(SELECT|FROM|WHERE|INSERT|INTO|VALUES|UPDATE|SET|DELETE|CREATE|ALTER|DROP|TABLE|INDEX|VIEW|JOIN|LEFT|RIGHT|INNER|OUTER|ON|AS|AND|OR|NOT|NULL|IS|IN|LIKE|ORDER|BY|GROUP|HAVING|LIMIT|OFFSET|PRIMARY|KEY|FOREIGN|REFERENCES|UNIQUE|DEFAULT|CONSTRAINT|DISTINCT|CASE|WHEN|THEN|ELSE|END|BEGIN|COMMIT|ROLLBACK|IF|EXISTS)\b|\b(\d+(?:\.\d+)?)\b/gi;
    return scan(raw, sqlRe, (m) => {
      const tok = escapeStepHtml(m[0]);
      if (m[1]) return '<span class="tok-comment">' + tok + '</span>';
      if (m[2]) return '<span class="tok-str">' + tok + '</span>';
      if (m[3]) return '<span class="tok-kw">' + tok + '</span>';
      if (m[4]) return '<span class="tok-num">' + tok + '</span>';
      return tok;
    });
  }

  // Gitignore
  if (langExt === 'gitignore') {
    if (/^\s*#/.test(raw)) return '<span class="tok-comment">' + escapeStepHtml(raw) + '</span>';
    if (/^\s*!/.test(raw)) return '<span class="tok-kw">' + escapeStepHtml(raw) + '</span>';
    if (/\/\s*$/.test(raw)) return '<span class="tok-tag">' + escapeStepHtml(raw) + '</span>';
    return escapeStepHtml(raw);
  }

  // C-like / Java / JS / TS / Go / Rust / Swift / Kotlin / C# / PHP / Dart
  const cLike = ['c', 'cc', 'cpp', 'cxx', 'h', 'hpp', 'js', 'jsx', 'mjs', 'cjs', 'ts', 'tsx', 'java', 'kt', 'kts', 'scala', 'go', 'rs', 'swift', 'cs', 'php', 'dart'].includes(langExt);
  if (cLike) {
    if (/^\s*#\s*(?:include|define|ifdef|ifndef|endif|pragma|if|else|elif)\b/.test(raw)) {
      const m = raw.match(/^(\s*#\s*\w+)([\s\S]*)$/);
      return '<span class="tok-meta">' + escapeStepHtml(m[1]) + '</span><span class="tok-str">' + escapeStepHtml(m[2]) + '</span>';
    }
    const cRe = /(\/\/.*$|\/\*[\s\S]*?\*\/)|(@[A-Za-z_]\w*)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|\b(package|import|from|export|default|function|fn|func|const|let|var|val|mut|return|if|else|for|while|do|switch|case|match|break|continue|async|await|class|interface|struct|enum|record|trait|impl|protocol|extends|implements|typedef|using|namespace|template|typename|public|private|protected|internal|pub|virtual|override|final|abstract|sealed|static|inline|extern|try|catch|finally|throw|throws|new|delete|sizeof|defer|go|chan|guard|true|false|null|nullptr|nil|undefined|this|super|self|Self|int|long|short|byte|char|float|double|boolean|bool|void|auto|unsigned|signed|size_t|string|number|any|unknown|never|i32|i64|u32|u64|usize|f32|f64)\b|\b([A-Z][A-Za-z0-9_]*)\b|\b([a-z_]\w*)(?=\s*\()|\b(\d+(?:_\d+)*(?:\.\d+)?(?:[uUlLfF]+)?|0x[0-9a-fA-F_]+)\b/g;
    return scan(raw, cRe, (m) => {
      const tok = escapeStepHtml(m[0]);
      if (m[1]) return '<span class="tok-comment">' + tok + '</span>';
      if (m[2]) return '<span class="tok-meta">' + tok + '</span>';
      if (m[3]) return '<span class="tok-str">' + tok + '</span>';
      if (m[4]) return '<span class="tok-kw">' + tok + '</span>';
      if (m[5]) return '<span class="tok-type">' + tok + '</span>';
      if (m[6]) return '<span class="tok-fn">' + tok + '</span>';
      if (m[7]) return '<span class="tok-num">' + tok + '</span>';
      return tok;
    });
  }

  // Python / Ruby
  if (['py', 'pyi', 'rb'].includes(langExt)) {
    const pyRe = /(#.*$)|(^\s*@[\w.]+)|([fFrRbBuU]{0,2}"(?:\\.|[^"\\])*"|[fFrRbBuU]{0,2}'(?:\\.|[^'\\])*')|\b(def|class|return|if|elif|else|for|while|break|continue|import|from|as|try|except|finally|raise|with|lambda|yield|pass|in|is|not|and|or|True|False|None|async|await|self|cls|assert|del|global|nonlocal|match|case|end|module|require)\b|\b([A-Z][A-Za-z0-9_]*)\b|\b([a-z_]\w*)(?=\s*\()|\b(\d+(?:_\d+)*(?:\.\d+)?)\b/g;
    return scan(raw, pyRe, (m) => {
      const tok = escapeStepHtml(m[0]);
      if (m[1]) return '<span class="tok-comment">' + tok + '</span>';
      if (m[2]) return '<span class="tok-meta">' + tok + '</span>';
      if (m[3]) return '<span class="tok-str">' + tok + '</span>';
      if (m[4]) return '<span class="tok-kw">' + tok + '</span>';
      if (m[5]) return '<span class="tok-type">' + tok + '</span>';
      if (m[6]) return '<span class="tok-fn">' + tok + '</span>';
      if (m[7]) return '<span class="tok-num">' + tok + '</span>';
      return tok;
    });
  }

  return escapeStepHtml(raw);
}

(function setupHarnessTraceAndTelemetry() {
  if (typeof document === 'undefined' || !document.addEventListener) return;
  let activeView = 'chat';
  let traceShowDuration = true;
  const traceCats = { turns: true, calls: true, subcalls: false };
  let traceQuery = '';
  let selectedTraceId = null;
  let inspectorTab = 'summary';
  let telemetryScheduled = false;

  const INTERNAL_NON_TOOLS = new Set(['think', 'reasoning', 'steer', 'note', 'finish']);

  const TRACE_ICONS = {
    clock: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/></svg>',
    turns: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="2"/><line x1="4" y1="10" x2="20" y2="10"/><line x1="9" y1="10" x2="9" y2="20"/></svg>',
    calls: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="2"/><polyline points="9 10 12 12.5 9 15"/><line x1="13.5" y1="15" x2="16.5" y2="15"/></svg>',
    subcalls: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="2"/><line x1="8" y1="9" x2="16" y2="9"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>',
    search: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
    toolCompact: '<svg width="12.5" height="12.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>',
    assistantCompact: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3 2.4 6.2L21 12l-6.6 2.8L12 21l-2.4-6.2L3 12l6.6-2.8L12 3Z"/></svg>',
    inputCompact: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg>',
    thinkCompact: '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/></svg>',
  };

  function fmtTok(n) {
    const v = Number(n || 0);
    if (v >= 1000000) return (v / 1000000).toFixed(1) + 'M';
    if (v >= 1000) return (v / 1000).toFixed(v >= 10000 ? 0 : 1) + 'K';
    return String(v);
  }

  function fmtTraceDur(ms) {
    const v = Number(ms || 0);
    if (!Number.isFinite(v) || v <= 0) return '';
    if (v < 1000) return `${Math.round(v)}ms`;
    if (v < 60000) return `${(v / 1000).toFixed(v < 10000 ? 2 : 1)}s`;
    const m = Math.floor(v / 60000);
    const s = Math.round((v % 60000) / 1000);
    return `${m}m${s ? s + 's' : ''}`;
  }

  function fmtTimestamp(ts) {
    if (!ts) return '—';
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return '—';
    const pad = n => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  let restoredUsage, usageRequest, usageScope;
  const _ALL_USAGE_PROVIDERS = ['codex','antigravity','claude','ollama','openai','deepseek','gemini','groq','custom'];
  function accountUsageKey() {
    if (!conversationId || typeof selectedProvider === 'undefined' || !_ALL_USAGE_PROVIDERS.includes(selectedProvider)) return null;
    const slot = typeof accountSlot === 'function' ? accountSlot(selectedProvider) : '1';
    const base = ['ollama','custom'].includes(selectedProvider) && typeof getBaseUrl === 'function' ? (getBaseUrl() || '') : '';
    return JSON.stringify([conversationId, selectedProvider, getModel() || '', slot, base]);
  }
  window.ccodeRestoreUsage = async (onlyIfChanged = false) => {
    const key = accountUsageKey();
    if (onlyIfChanged && key === usageScope) return;
    usageScope = key;
    usageRequest?.abort();
    restoredUsage = null;
    renderTelemetry();
    if (!key) return;
    const request = usageRequest = new AbortController();
    const params = new URLSearchParams({provider:selectedProvider, model:getModel() || ''});
    if (['ollama','custom'].includes(selectedProvider) && typeof getBaseUrl === 'function') {
      const base = getBaseUrl() || '';
      if (base) params.set('ollama_url', base);
    }
    try {
      const hdrs = typeof profileHeaders === 'function' ? profileHeaders(selectedProvider) : {};
      const usage = await apiJson('/api/chat/' + encodeURIComponent(conversationId) + '/history-usage?' + params,
        {signal:request.signal, headers:hdrs});
      if (request.signal.aborted || accountUsageKey() !== key) return;
      restoredUsage = {key,usage};
      renderTelemetry();
    } catch { /* Never fall back to another profile's saved telemetry. */ }
  };
  function renderTelemetry(data, draftOnly = false) {
    const ring = document.getElementById('composerInlineRing');
    const history = typeof chatHistory !== 'undefined' && Array.isArray(chatHistory) ? chatHistory : [];
    let metrics = data || history.findLast(message => message.activity?.telemetry)?.activity.telemetry;
    const account = typeof selectedProvider !== 'undefined' && ['codex','antigravity','claude'].includes(selectedProvider);
    if (account) {
      // A saved turn belongs to its original account, not necessarily the active one.
      metrics = restoredUsage && restoredUsage.key === accountUsageKey()
        ? {...metrics,...restoredUsage.usage} : undefined;
    } else if (restoredUsage && restoredUsage.key === accountUsageKey()) {
      metrics = {...metrics,...restoredUsage.usage};
    }
    const compatible = !metrics || account === (metrics.context_scope === 'history') || !account;
    if (!compatible) metrics = undefined;
    const speed = metrics?.reported_tok_per_sec ?? metrics?.tok_per_sec ?? metrics?.tok_per_s;
    const cache = metrics?.reported_cache_hit_rate ?? metrics?.cache_hit_rate;
    const draft = document.getElementById('userInput')?.value || '';
    const budget = metrics?.context_budget || (account ? 24000 : 0);
    const baseline = metrics?.context_chars ?? (history.length ? undefined : 0);
    const context = budget && baseline != null
      ? Math.min(100, Math.ceil((baseline + Array.from(draft).length) * 100 / budget))
      : metrics?.context_pct ?? (history.length ? undefined : 0);
    const nearLimit = context >= 90 || metrics?.context_messages >= Math.ceil((metrics?.context_message_limit || 16) * 0.9) || metrics?.context_compacted;
    const zh = lang === 'zh';
    const isEst = metrics?.tokens_estimated === true || metrics?.usage_source === 'estimated';
    const isProv = metrics?.usage_source === 'provider' || (metrics?.tokens_estimated === false);
    const speedText = Number.isFinite(Number(speed)) && Number(speed) > 0 ? Math.round(Number(speed)).toLocaleString(lang) : '—';
    const cacheText = cache != null && Number.isFinite(Number(cache)) ? `${cache}%` : '—';
    const contextText = Number.isFinite(Number(context)) ? `≈${context}%` : '—';
    if (ring) {
      ring.setAttribute('data-usage',contextText);
      if (isEst) ring.setAttribute('data-usage-source', 'estimated');
      else if (isProv) ring.setAttribute('data-usage-source', 'provider');
      else ring.setAttribute('data-usage-source', '');
      ring.querySelector('.cir-speed').textContent = `${speedText} tok/s` + (isEst ? (zh ? ' · 估算' : ' · Est.') : '');
      ring.querySelector('.cir-cache').textContent = `${zh ? '缓存' : 'Cache'} ${cacheText}`;
      ring.querySelector('.cir-context').textContent = `${zh ? '上下文' : 'Context'} ${contextText}`;
      ring.title = zh
        ? `上一轮平均生成速率 ${speedText} tok/s · 缓存命中 ${cacheText} · 估算上下文占用 ${contextText}。— 表示暂无数据。`
        : `Last turn average ${speedText} tok/s · Cache hit ${cacheText} · Estimated context use ${contextText}. — means unavailable.`;
      if (isEst) ring.title += zh ? ' [用量：估算]' : ' [Usage: Est.]';
      else if (isProv) ring.title += zh ? ' [用量：服务商上报]' : ' [Usage: Provider]';
      if (metrics?.context_tokens) ring.title += ' · ' + Number(metrics.context_tokens).toLocaleString() + ' tokens · ' + metrics.context_source;
      else if (metrics?.context_scope === 'history') ring.title += zh ? ' 依据最近 16 条、最多 24,000 字符的会话历史估算。' : ' History estimate: up to 16 messages and 24,000 characters.';
      if (budget) ring.title += zh ? ' 含当前草稿，按字符估算。' : ' Character estimate including draft.';
      if (nearLimit) {
        ring.title += zh ? ' 长对话将自动压缩，原文保留。' : ' Long chats are condensed automatically. Originals stay available.';
        ring.querySelector('.cir-context').textContent += metrics?.context_compacted ? (zh ? ' · 已压缩' : ' · Condensed') : (zh ? ' · 接近上限' : ' · Near limit');
      }
      ring.setAttribute('aria-label', ring.title);
      ring.querySelector('.cir-arc').setAttribute('stroke-dasharray', `${((context || 0) / 100 * 31.4).toFixed(1)} 31.4`);
    }
    if (draftOnly) return;
    const strip = document.getElementById('composerStatsStrip');
    if (strip) {
      let turns = 0, steps = 0, totalTok = 0;
      for (const m of history) {
        if (!m) continue;
        if (m.type === 'agent') {
          turns++;
          const st = Array.isArray(m.activity?.steps) ? m.activity.steps : [];
          steps += st.filter(s => s && s.tool && !INTERNAL_NON_TOOLS.has(s.tool) && !['think', 'reasoning', 'steer', 'context'].includes(s.type)).length;
          const tel = m.activity?.telemetry;
          if (tel) {
            totalTok += Number(tel.total_tokens || (Number(tel.input_tokens || 0) + Number(tel.output_tokens || 0)) || 0);
          }
        }
      }
      if (!turns) {
        strip.hidden = true;
      } else {
        strip.hidden = false;
        const turnPart = zh ? `${turns} 轮 ${steps} 步` : `${turns} turns ${steps} steps`;
        const speedPart = speedText !== '—' ? ` · ${speedText} tok/s` : '';
        const tokPart = totalTok > 0 ? `${fmtTok(totalTok)} tok` : '';
        const cachePart = cacheText !== '—' ? (zh ? `缓存命中 ${cacheText}` : `Cache hit ${cacheText}`) : '';
        const mid = [tokPart, cachePart].filter(Boolean).join(' · ');
        const pct = Number.isFinite(Number(context)) ? Number(context) : 0;
        const ctxPart = Number.isFinite(Number(context))
          ? `<span class="cfs-item"><svg viewBox="0 0 14 14" width="12" height="12" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-opacity=".24" stroke-width="1.8"/><circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-dasharray="${(pct / 100 * 31.4).toFixed(1)} 31.4" transform="rotate(-90 7 7)"/></svg><span>${pct}%</span></span>`
          : '';
        strip.innerHTML =
          `<span class="cfs-item">${TRACE_ICONS.clock}<span>${escapeStepHtml(turnPart + speedPart)}</span></span>` +
          (mid ? `<span class="cfs-item">${TRACE_ICONS.subcalls}<span>${escapeStepHtml(mid)}</span></span>` : '') +
          ctxPart;
      }
    }
  }

  function formatToolArgsPreview(step) {
    const rawCmd = String(step.command || '').trim();
    const rawPath = String(step.path || '').trim();
    const rawSummary = String(step.summary || '').trim();
    if (step.tool === 'terminal_run' && (rawCmd || rawSummary)) {
      return `{"command": ${JSON.stringify((rawCmd || rawSummary).slice(0, 120))}}`;
    }
    if (rawPath) {
      const payload = { path: rawPath };
      if (step.start_line) payload.start_line = step.start_line;
      if (step.end_line) payload.end_line = step.end_line;
      return JSON.stringify(payload);
    }
    if (rawCmd) return rawCmd;
    if (rawSummary && rawSummary !== step.tool) return rawSummary;
    return String(step.reason || '').trim();
  }

  function appendActivitySteps(events, seqRef, steps, turnIndex, thinkingBag) {
    let stepNum = 0;
    for (const s of steps) {
      if (!s) continue;
      const isThought = s.type === 'reasoning' || s.type === 'think' || s.type === 'steer' || INTERNAL_NON_TOOLS.has(String(s.tool || ''));
      if (isThought) {
        const body = String(s.output || s.content || s.summary || s.reason || s.message || '').trim();
        if (!body) continue;
        if (s.type !== 'steer' && thinkingBag) thinkingBag.push(body);
        stepNum++;
        const oneLine = body.replace(/\s+/g, ' ');
        events.push({
          id: ++seqRef.n,
          turnIndex,
          stepIndex: stepNum,
          track: 'model',
          category: 'subcalls',
          badge: s.type === 'steer' ? 'STEER' : 'THINKING',
          badgeKind: 'subcall',
          title: oneLine.slice(0, 180),
          detail: body,
          durationMs: Number(s.duration_ms || 0) || null,
          weight: Math.max(1, Math.min(5, Math.ceil(body.length / 500))),
          ok: true,
          raw: s,
        });
        continue;
      }
      if (!s.tool) continue;
      stepNum++;
      const tool = String(s.tool);
      const isMacHost = (typeof document !== 'undefined' && document.documentElement?.classList?.contains('mac-client'))
        || (typeof navigator !== 'undefined' && /mac/i.test(navigator.platform || navigator.userAgent || ''));
      const displayTool = tool === 'terminal_run' ? (isMacHost ? 'zsh' : 'pwsh') : tool;
      const argsPreview = formatToolArgsPreview(s);
      const out = String(s.output || '').trim();
      const previewLine = out.replace(/\r/g, '').split('\n').map(l => l.trim()).filter(Boolean).slice(0, 2).join(' ');
      const fullDetail = [
        argsPreview ? `$ ${tool} ${argsPreview}` : `$ ${tool}`,
        out || (s.reason ? `(${s.reason})` : ''),
      ].filter(Boolean).join('\n\n');
      events.push({
        id: ++seqRef.n,
        turnIndex,
        stepIndex: stepNum,
        track: 'tool',
        category: 'calls',
        badge: 'TOOL',
        badgeKind: 'tool',
        tool: displayTool,
        rawTool: tool,
        path: String(s.path || ''),
        cmd: argsPreview,
        preview: previewLine,
        output: out,
        detail: fullDetail,
        durationMs: Number(s.duration_ms || 0) || null,
        weight: Math.max(1, Math.min(8, Number(s.duration_ms || 0) ? Math.ceil(Number(s.duration_ms) / 800) : Math.ceil((out.length + 120) / 600))),
        ok: s.status !== 'failed' && s.status !== 'denied' && s.status !== 'cancelled' && s.ok !== false,
        status: s.status || (s.ok === false ? 'failed' : 'completed'),
        raw: s,
      });
    }
    return stepNum;
  }

  function buildTraceEvents() {
    const list = (typeof chatHistory !== 'undefined' && Array.isArray(chatHistory)) ? chatHistory : [];
    const events = [];
    const seqRef = { n: 0 };
    let turnNum = 0;
    for (const msg of list) {
      if (!msg) continue;
      if (msg.type === 'user') {
        turnNum++;
        const txt = String(msg.text || '').trim();
        events.push({
          id: ++seqRef.n,
          turnIndex: turnNum,
          stepIndex: 0,
          track: 'input',
          category: 'turns',
          badge: 'INPUT',
          badgeKind: 'input',
          title: txt.replace(/\s+/g, ' ').slice(0, 180),
          detail: txt,
          durationMs: null,
          weight: Math.max(1, Math.min(4, Math.ceil(txt.length / 180))),
          ok: true,
          status: 'completed',
          raw: { role: 'user', text: txt },
        });
      } else if (msg.type === 'agent') {
        if (!turnNum) turnNum = 1;
        const steps = Array.isArray(msg.activity?.steps) ? msg.activity.steps : [];
        const thinkingBag = [];
        const usedSteps = appendActivitySteps(events, seqRef, steps, turnNum, thinkingBag);
        const reply = String(msg.text || '').trim();
        const dur = Number(msg.activity?.duration_ms || 0) || null;
        const tel = msg.activity?.telemetry || null;
        events.push({
          id: ++seqRef.n,
          turnIndex: turnNum,
          stepIndex: usedSteps + 1,
          track: 'model',
          category: 'turns',
          badge: 'ASSISTANT',
          badgeKind: 'model',
          title: reply ? reply.replace(/\s+/g, ' ').slice(0, 180) : (lang === 'zh' ? '（仅工具调用）' : '(tool calls only)'),
          detail: reply || (lang === 'zh' ? '（无文本输出）' : '(no text output)'),
          thinkingText: thinkingBag.join('\n\n'),
          thinkingMs: Number(msg.activity?.thinking_ms || 0) || null,
          completedAt: msg.activity?.completed_at || null,
          telemetry: tel,
          durationMs: dur,
          weight: Math.max(1, Math.min(8, dur ? Math.ceil(dur / 2500) : Math.ceil((reply.length + 100) / 500))),
          ok: msg.activity?.status !== 'failed',
          status: msg.activity?.status || 'completed',
          raw: { role: 'assistant', text: reply, activity: msg.activity || null },
        });
      }
    }
    if (typeof harnessTurn !== 'undefined' && harnessTurn && !harnessTurn.committed && !harnessTurn.finished) {
      const liveTurn = Math.max(1, turnNum);
      const snap = harnessTurn.snapshot?.();
      const liveThinking = [];
      const used = snap?.steps?.length ? appendActivitySteps(events, seqRef, snap.steps, liveTurn, liveThinking) : 0;
      if (harnessTurn.text) {
        const live = String(harnessTurn.text).trim();
        events.push({
          id: ++seqRef.n,
          turnIndex: liveTurn,
          stepIndex: used + 1,
          track: 'model',
          category: 'turns',
          badge: 'ASSISTANT',
          badgeKind: 'model',
          title: live.replace(/\s+/g, ' ').slice(0, 180),
          detail: live,
          thinkingText: liveThinking.join('\n\n'),
          durationMs: Date.now() - (harnessTurn.started || Date.now()),
          weight: 2,
          ok: true,
          status: 'streaming',
          raw: { role: 'assistant', streaming: true, text: live },
        });
      }
    }
    return events;
  }

  function compactIconFor(ev) {
    if (ev.track === 'tool') return `<span class="tr-cico is-tool" aria-hidden="true">${TRACE_ICONS.toolCompact}</span>`;
    if (ev.track === 'input') return `<span class="tr-cico is-input" aria-hidden="true">${TRACE_ICONS.inputCompact}</span>`;
    if (ev.badgeKind === 'subcall') return `<span class="tr-cico is-subcall" aria-hidden="true">${TRACE_ICONS.thinkCompact}</span>`;
    return `<span class="tr-cico is-model" aria-hidden="true">${TRACE_ICONS.assistantCompact}</span>`;
  }

  function renderTraceInspector(host, ev) {
    const ws = host.querySelector('#traceWorkspace');
    const panel = host.querySelector('#traceInspector');
    if (!panel || !ws) return;
    if (!ev) {
      panel.hidden = true;
      ws.classList.remove('has-inspector');
      return;
    }
    panel.hidden = false;
    ws.classList.add('has-inspector');
    const zh = lang === 'zh';
    const statusLabel = ev.status === 'failed'
      ? (zh ? 'Failed' : 'Failed')
      : ev.status === 'streaming'
        ? (zh ? 'Streaming' : 'Streaming')
        : ev.status === 'cancelled'
          ? (zh ? 'Cancelled' : 'Cancelled')
          : 'Completed';
    const stepMeta = ev.stepIndex > 0
      ? `Turn ${ev.turnIndex} · Step ${ev.stepIndex}`
      : `Turn ${ev.turnIndex}`;
    const tel = ev.telemetry || {};
    const outTok = Number(tel.output_tokens || tel.out_tokens || tel.completion_tokens || 0);
    const totalTok = Number(tel.total_tokens || (Number(tel.input_tokens || 0) + outTok) || 0);
    const tps = Number(tel.reported_tok_per_sec || tel.tok_per_sec || tel.tok_per_s || 0);
    const sizeBytes = String(ev.detail || '').length;
    const sizeStr = sizeBytes >= 1024 ? `${(sizeBytes / 1024).toFixed(1)} KB` : `${sizeBytes} B`;

    const buildBody = () => {
      if (inspectorTab === 'raw') {
        const rawText = typeof ev.raw === 'object' ? JSON.stringify(ev.raw, null, 2) : String(ev.detail || '');
        return `<div class="ti-raw-bar"><button type="button" class="ti-copy-btn" data-ti-copy="raw">${zh ? '复制 Raw' : 'Copy raw'}</button></div><pre class="ti-pre">${escapeStepHtml(rawText)}</pre>`;
      }
      if (inspectorTab === 'preview') {
        const thinkHtml = ev.thinkingText
          ? `<details class="ti-think" open><summary>Thinking</summary><div class="ti-think-body">${escapeStepHtml(ev.thinkingText)}</div></details>`
          : '';
        const actions = `<div class="ti-raw-bar"><button type="button" class="ti-copy-btn" data-ti-copy="detail">${zh ? '复制内容' : 'Copy'}</button>${ev.path ? `<button type="button" class="ti-copy-btn" data-ti-open-file="${escapeStepHtml(ev.path)}">${zh ? '打开文件' : 'Open file'}</button>` : ''}</div>`;
        if (ev.track === 'model' && ev.badgeKind === 'model' && typeof fmtMsg === 'function') {
          return actions + thinkHtml + `<div class="ti-md">${fmtMsg(ev.detail || '')}</div>`;
        }
        return actions + thinkHtml + `<pre class="ti-pre">${escapeStepHtml(ev.detail || '')}</pre>`;
      }
      // Default: Summary tab (DeepSeek Harness parity)
      const usageTag = (tel.tokens_estimated === true || tel.usage_source === 'estimated')
        ? (zh ? ' (估算)' : ' (Est.)')
        : (tel.usage_source === 'provider' ? (zh ? ' (服务商上报)' : ' (Provider)') : '');
      const rows = [
        ['Source', ev.track === 'tool' ? (ev.rawTool || ev.tool || 'tool') : `Turn #${ev.turnIndex}`],
        ['Status', `<span class="ti-status ${ev.ok === false ? 'is-err' : 'is-ok'}">${escapeStepHtml(statusLabel)}</span>`],
        [totalTok > 0 ? 'Tokens' : 'Size', totalTok > 0 ? `${totalTok.toLocaleString()} tok${outTok ? ` (out ${outTok.toLocaleString()})` : ''}${usageTag}` : sizeStr],
      ];
      if (ev.path) {
        rows.push(['File', `<button type="button" class="ti-link" data-ti-open-file="${escapeStepHtml(ev.path)}">${escapeStepHtml(ev.path)}</button>`]);
      }
      const kvHtml = `<div class="ti-kv">${rows.map(([k, v]) => `<div class="ti-kv-row"><span class="ti-k">${escapeStepHtml(k)}</span><span class="ti-v">${k === 'Status' || k === 'File' ? v : escapeStepHtml(v)}</span></div>`).join('')}</div>`;
      const thinkBlock = ev.thinkingText
        ? `<details class="ti-think"><summary>Thinking</summary><div class="ti-think-body">${escapeStepHtml(ev.thinkingText.slice(0, 3000))}</div></details>`
        : '';
      const previewSnippet = ev.track === 'model' && ev.badgeKind === 'model' && typeof fmtMsg === 'function'
        ? `<div class="ti-md is-snippet">${fmtMsg(String(ev.detail || '').slice(0, 1200))}</div>`
        : `<pre class="ti-pre is-snippet">${escapeStepHtml(String(ev.detail || '').slice(0, 1200))}</pre>`;
      const timingRows = [];
      if (ev.completedAt) timingRows.push(['Finished', fmtTimestamp(ev.completedAt)]);
      if (ev.durationMs) timingRows.push(['Total duration', fmtTraceDur(ev.durationMs)]);
      if (Number.isFinite(tel.active_ms)) timingRows.push([lang === 'zh' ? '净活跃耗时（扣除审批）' : 'Active time (excl. approvals)', fmtTraceDur(tel.active_ms)]);
      const sendAck = Number.isFinite(tel.send_to_ack_ms) ? tel.send_to_ack_ms
        : (Number.isFinite(tel.preparation_ms) ? tel.preparation_ms : (Number.isFinite(tel.prep_ms) ? tel.prep_ms : null));
      const ackFirst = Number.isFinite(tel.ack_to_first_token_ms) ? tel.ack_to_first_token_ms
        : (Number.isFinite(tel.after_accept_ms) ? tel.after_accept_ms : null);
      if (sendAck != null) {
        timingRows.push([lang === 'zh' ? '发送至服务确认' : 'Send to server ack', sendAck + ' ms']);
      }
      if (ackFirst != null) {
        timingRows.push([lang === 'zh' ? '服务确认至首字' : 'Server ack to first token', ackFirst + ' ms']);
      }
      if (Number.isFinite(tel.first_text_ms)) timingRows.push([lang === 'zh' ? '首字耗时' : 'First text', tel.first_text_ms + ' ms']);
      else if (Number.isFinite(tel.first_token_ms)) timingRows.push([lang === 'zh' ? '首字耗时' : 'First token', tel.first_token_ms + ' ms']);
      if (Number.isFinite(tel.net_first_token_ms)) timingRows.push([lang === 'zh' ? '净首字耗时（扣除审批）' : 'Net first token', tel.net_first_token_ms + ' ms']);
      if (Number.isFinite(tel.net_generation_ms)) timingRows.push([lang === 'zh' ? '净生成耗时' : 'Net generation', tel.net_generation_ms + ' ms']);
      const totalWait = Number(tel.approval_wait_ms || 0);
      if (totalWait > 0) {
        timingRows.push([lang === 'zh' ? '用户审批等待（总计去重）' : 'Approval wait (deduped total)', fmtTraceDur(totalWait)]);
      }
      const kindLabels = lang === 'zh'
        ? { read: '其中：本机读取审批等待', terminal: '其中：终端命令审批等待', computer_use: '其中：桌面操控审批等待', computer: '其中：桌面操控审批等待', browser: '其中：内建浏览器审批等待', sandbox: '其中：沙箱网络审批等待' }
        : { read: 'Local read approval wait', terminal: 'Terminal approval wait', computer_use: 'Computer Use approval wait', computer: 'Computer Use approval wait', browser: 'Browser approval wait', sandbox: 'Sandbox network approval wait' };
      const byKind = tel.approval_waits_by_kind && typeof tel.approval_waits_by_kind === 'object' ? tel.approval_waits_by_kind : null;
      if (byKind && Object.keys(byKind).length) {
        for (const [k, msVal] of Object.entries(byKind)) {
          if (Number(msVal) > 0) timingRows.push([kindLabels[k] || k, Math.round(Number(msVal)) + ' ms']);
        }
      } else if (Number.isFinite(tel.read_approval_ms) && tel.read_approval_ms > 0) {
        timingRows.push([kindLabels.read, tel.read_approval_ms + ' ms']);
      }
      if (ev.thinkingMs) timingRows.push(['Thinking', fmtTraceDur(ev.thinkingMs)]);
      if (tps > 0) timingRows.push(['Throughput', `${tps.toFixed(1)} tok/s`]);
      const timingHtml = timingRows.length
        ? `<div class="ti-sec-title">Request Timing</div><div class="ti-kv is-timing">${timingRows.map(([k, v]) => `<div class="ti-kv-row"><span class="ti-k">${escapeStepHtml(k)}</span><span class="ti-v is-mono">${escapeStepHtml(v)}</span></div>`).join('')}</div>`
        : '';
      return kvHtml +
        `<div class="ti-preview-card">` +
          `<button type="button" class="ti-sec-link" data-ti-goto="preview">Preview <span>›</span></button>` +
          thinkBlock + previewSnippet +
        `</div>` +
        timingHtml;
    };

    try {
      const savedTiW = localStorage.getItem('ccode.ti.width');
      if (savedTiW) panel.style.setProperty('--ti-w', savedTiW);
    } catch {}

    panel.innerHTML =
      `<div class="ti-resizer-x" id="tiResizerX" title="拖动调整检查器宽度" aria-hidden="true"></div>` +
      `<div class="ti-head">` +
        `<span class="tr-badge is-${ev.badgeKind || ev.track}">${escapeStepHtml(ev.badge)}</span>` +
        `<span class="ti-step-meta">${escapeStepHtml(stepMeta)}</span>` +
        `<button type="button" class="ti-close" id="tiCloseBtn" aria-label="关闭检查器" title="关闭 (Esc)">×</button>` +
      `</div>` +
      `<div class="ti-tabs" role="tablist">` +
        `<button type="button" class="ti-tab${inspectorTab === 'summary' ? ' is-active' : ''}" data-ti-tab="summary">Summary</button>` +
        `<button type="button" class="ti-tab${inspectorTab === 'preview' ? ' is-active' : ''}" data-ti-tab="preview">Preview</button>` +
        `<button type="button" class="ti-tab${inspectorTab === 'raw' ? ' is-active' : ''}" data-ti-tab="raw">Raw</button>` +
      `</div>` +
      `<div class="ti-body">${buildBody()}</div>`;

    const tiResizer = panel.querySelector('#tiResizerX');
    if (tiResizer) {
      tiResizer.addEventListener('pointerdown', evDown => {
        evDown.preventDefault();
        const startX = evDown.clientX;
        const startW = panel.getBoundingClientRect().width;
        const wsW = ws.getBoundingClientRect().width || 900;
        panel.classList.add('is-resizing');
        document.body.style.cursor = 'col-resize';
        const onMove = me => {
          const nextW = Math.max(260, Math.min(Math.round(wsW * 0.58), Math.round(startW + (startX - me.clientX))));
          panel.style.setProperty('--ti-w', nextW + 'px');
        };
        const onUp = () => {
          panel.classList.remove('is-resizing');
          document.body.style.cursor = '';
          window.removeEventListener('pointermove', onMove);
          window.removeEventListener('pointerup', onUp);
          try { localStorage.setItem('ccode.ti.width', panel.style.getPropertyValue('--ti-w')); } catch {}
        };
        window.addEventListener('pointermove', onMove);
        window.addEventListener('pointerup', onUp);
      });
    }

    panel.querySelector('#tiCloseBtn')?.addEventListener('click', () => {
      selectedTraceId = null;
      renderTraceView();
    });
    panel.querySelectorAll('[data-ti-tab]').forEach(btn => {
      btn.addEventListener('click', () => {
        inspectorTab = btn.dataset.tiTab || 'summary';
        renderTraceInspector(host, ev);
      });
    });
    panel.querySelector('[data-ti-goto="preview"]')?.addEventListener('click', () => {
      inspectorTab = 'preview';
      renderTraceInspector(host, ev);
    });
    panel.querySelectorAll('[data-ti-copy]').forEach(btn => {
      btn.addEventListener('click', () => {
        const txt = btn.dataset.tiCopy === 'raw'
          ? (typeof ev.raw === 'object' ? JSON.stringify(ev.raw, null, 2) : String(ev.detail || ''))
          : String(ev.detail || '');
        if (typeof copyText === 'function') copyText(txt);
        const orig = btn.textContent;
        btn.textContent = zh ? '已复制' : 'Copied';
        setTimeout(() => { btn.textContent = orig; }, 1000);
      });
    });
    panel.querySelectorAll('[data-ti-open-file]').forEach(btn => {
      btn.addEventListener('click', () => window.ccodeOpenFile?.(btn.dataset.tiOpenFile));
    });
  }

  function renderTraceView() {
    const host = document.getElementById('traceView');
    if (!host || host.hidden || activeView !== 'trace') return;
    const all = buildTraceEvents();
    const q = traceQuery.trim().toLowerCase();
    const visible = all.filter(ev => {
      if (!traceCats[ev.category]) return false;
      if (!q) return true;
      return `${ev.badge || ''} ${ev.tool || ''} ${ev.cmd || ''} ${ev.title || ''} ${ev.preview || ''} ${ev.detail || ''}`.toLowerCase().includes(q);
    });
    const lanePool = all.filter(ev => traceCats[ev.category]);
    const selectedEv = visible.find(e => e.id === selectedTraceId) || null;
    if (selectedTraceId && !selectedEv) selectedTraceId = null;

    const laneEl = host.querySelector('#traceLanes');
    const feedEl = host.querySelector('#traceFeed');
    const wsEl = host.querySelector('#traceWorkspace');
    const hasInspector = Boolean(selectedEv);
    if (wsEl) wsEl.classList.toggle('has-inspector', hasInspector);

    if (laneEl) {
      const maxSlots = 52;
      const truncated = lanePool.length > maxSlots;
      const slots = lanePool.slice(-maxSlots);
      const trackHtml = (name, key) =>
        `<div class="tl-row"><span class="tl-lbl">${name}</span><div class="tl-cells">` +
        (truncated ? `<span class="tl-ellipsis" title="${lanePool.length - maxSlots} earlier events">…</span>` : '') +
        slots.map((ev, idx) => {
          const grow = traceShowDuration ? Math.max(1, ev.weight || 1) : 1;
          const styleAttr = ` style="flex-grow:${grow}"`;
          const turnBreak = idx > 0 && slots[idx - 1].turnIndex !== ev.turnIndex ? ' is-turn-start' : '';
          if (ev.track === key) {
            const durLabel = traceShowDuration && ev.durationMs ? ` (${fmtTraceDur(ev.durationMs)})` : '';
            const tip = `${ev.badge}${ev.tool ? ' ' + ev.tool : ''}${durLabel}: ${(ev.cmd || ev.title || '').slice(0, 72)}`;
            const selCls = ev.id === selectedTraceId ? ' is-selected' : '';
            return `<button type="button" class="tl-bar is-${key}${selCls}${turnBreak}" data-trace-id="${ev.id}"${styleAttr} title="${escapeStepHtml(tip)}"></button>`;
          }
          return `<span class="tl-gap${turnBreak}"${styleAttr}></span>`;
        }).join('') +
        `</div></div>`;
      laneEl.innerHTML =
        trackHtml('Input', 'input') +
        trackHtml('Model', 'model') +
        trackHtml('Tools', 'tool');
      laneEl.querySelectorAll('[data-trace-id]').forEach(btn => {
        btn.addEventListener('click', () => {
          const id = Number(btn.dataset.traceId);
          selectedTraceId = id;
          renderTraceView();
          const row = feedEl?.querySelector(`[data-trace-row="${id}"]`);
          if (row) row.scrollIntoView({ block: 'center', behavior: 'smooth' });
        });
      });
    }
    if (feedEl) {
      if (!visible.length) {
        const zh = lang === 'zh';
        const empty = all.length
          ? window.CCodeUI.emptyState('search', zh ? '没有匹配的事件' : 'No matching events',
            zh ? '尝试其他关键词，或调整上方的事件筛选。' : 'Try a different search or change the event filters.')
          : window.CCodeUI.emptyState('activity', zh ? '暂无执行轨迹' : 'No events yet',
            zh ? '发送消息后，模型回复和工具调用会按时间排列在这里。' : 'Send a message to see model responses and tool calls in order.');
        empty.classList.add('trace-empty');
        feedEl.replaceChildren(empty);
        renderTraceInspector(host, null);
        return;
      }
      const frag = document.createDocumentFragment();
      for (const ev of visible) {
        const row = document.createElement('button');
        row.type = 'button';
        row.className = 'trace-row is-' + ev.track + (ev.badgeKind ? ' is-kind-' + ev.badgeKind : '') + (ev.id === selectedTraceId ? ' is-selected' : '');
        row.dataset.traceRow = String(ev.id);
        const durText = traceShowDuration && ev.durationMs ? fmtTraceDur(ev.durationMs) : '';
        const durHtml = durText ? `<span class="tr-dur">${escapeStepHtml(durText)}</span>` : '';
        const lead = hasInspector
          ? compactIconFor(ev)
          : `<span class="tr-dot ${ev.ok === false ? 'is-err' : ''}"></span><span class="tr-badge is-${ev.badgeKind || ev.track}">${escapeStepHtml(ev.badge)}</span>`;
        if (ev.track === 'tool') {
          row.innerHTML =
            lead +
            `<span class="tr-tool">${escapeStepHtml(ev.tool)}</span>` +
            `<span class="tr-args">${escapeStepHtml(String(ev.cmd || '').slice(0, 110))}</span>` +
            (ev.preview ? `<span class="tr-arrow">→</span><span class="tr-out">${escapeStepHtml(ev.preview.slice(0, 160))}</span>` : '') +
            durHtml;
        } else {
          row.innerHTML =
            lead +
            `<span class="tr-text">${escapeStepHtml(ev.title || '')}</span>` +
            durHtml;
        }
        row.addEventListener('click', () => {
          selectedTraceId = selectedTraceId === ev.id ? null : ev.id;
          // Avoid cramping on medium windows when both rightbar and inspector compete
          if (selectedTraceId && window.innerWidth < 1480 && document.body.classList.contains('panel-open') && typeof closeRightbar === 'function') {
            closeRightbar();
          }
          renderTraceView();
        });
        frag.appendChild(row);
      }
      feedEl.replaceChildren(frag);
    }
    renderTraceInspector(host, selectedEv);
  }

  function setChatSubView(next) {
    activeView = next === 'trace' ? 'trace' : 'chat';
    document.body.dataset.chatSubview = activeView;
    const chatScroll = document.getElementById('chatScroll');
    const traceView = document.getElementById('traceView');
    const tabs = document.getElementById('chatViewTabs');
    if (tabs) {
      tabs.querySelectorAll('[data-chat-subview]').forEach(btn => {
        const on = btn.dataset.chatSubview === activeView;
        btn.tabIndex = on ? 0 : -1;
        btn.classList.toggle('is-active', on);
        btn.setAttribute('aria-selected', String(on));
      });
    }
    if (document.body.dataset.workspaceView === 'chat' || !document.body.dataset.workspaceView) {
      if (chatScroll) chatScroll.hidden = activeView !== 'chat';
      if (traceView) traceView.hidden = activeView !== 'trace';
    }
    if (activeView === 'trace') renderTraceView();
  }

  function scheduleTelemetryRefresh() {
    if (telemetryScheduled || (typeof window !== 'undefined' && window.__ccodeBulkRender)) return;
    telemetryScheduled = true;
    queueMicrotask(() => {
      telemetryScheduled = false;
      if (typeof window !== 'undefined' && window.__ccodeBulkRender) return;
      renderTelemetry();
      if (activeView === 'trace') renderTraceView();
    });
  }

  function mountHarnessChrome() {
    const main = document.querySelector('.main');
    const subbar = document.getElementById('workspaceSubbar');
    const chatScroll = document.getElementById('chatScroll');
    if (main && chatScroll && !document.getElementById('chatViewTabs')) {
      const tabs = document.createElement('div');
      tabs.id = 'chatViewTabs';
      tabs.className = 'chat-view-tabs';
      tabs.setAttribute('role', 'tablist');
      tabs.setAttribute('aria-label', lang === 'zh' ? '会话视图切换' : 'Conversation view');
      tabs.innerHTML =
        `<button type="button" class="cvt-tab is-active" role="tab" aria-selected="true" data-chat-subview="chat" title="${lang === 'zh' ? '对话视图' : 'Chat view'}"><span data-i18n="view_chat">${lang === 'zh' ? '对话' : 'Chat'}</span></button>` +
        `<button type="button" class="cvt-tab" role="tab" aria-selected="false" data-chat-subview="trace" title="${lang === 'zh' ? '执行轨迹时间线' : 'Execution trajectory'}"><span data-i18n="view_trace">${lang === 'zh' ? '执行轨迹' : 'Trajectory'}</span></button>`;
      tabs.querySelectorAll('[data-chat-subview]').forEach(btn => {
        btn.addEventListener('click', () => setChatSubView(btn.dataset.chatSubview));
      });
      if (typeof setupViewTabs === 'function') setupViewTabs(tabs);
      if (subbar) subbar.prepend(tabs);
      else main.insertBefore(tabs, chatScroll);

      const trace = document.createElement('section');
      trace.id = 'traceView';
      trace.className = 'trace-view';
      trace.setAttribute('aria-label', 'Trajectory');
      trace.hidden = true;
      trace.innerHTML =
        `<div class="trace-bar">` +
          `<div class="trace-filters">` +
            `<button type="button" class="tf-btn is-active" data-tf-opt="duration" aria-pressed="true" title="${lang === 'zh' ? '按耗时比例显示时间线与时长' : 'Toggle duration display'}">${TRACE_ICONS.clock}<span data-i18n="trace_duration">${lang === 'zh' ? '耗时' : 'Duration'}</span></button>` +
            `<button type="button" class="tf-btn is-active" data-tf-cat="turns" aria-pressed="true" title="${lang === 'zh' ? '显示/隐藏用户输入与助手回复' : 'Toggle Input & Assistant turns'}">${TRACE_ICONS.turns}<span data-i18n="trace_turns">${lang === 'zh' ? '对话' : 'Turns'}</span></button>` +
            `<button type="button" class="tf-btn is-active" data-tf-cat="calls" aria-pressed="true" title="${lang === 'zh' ? '显示/隐藏工具调用' : 'Toggle tool calls'}">${TRACE_ICONS.calls}<span data-i18n="trace_calls">${lang === 'zh' ? '工具' : 'Calls'}</span></button>` +
            `<button type="button" class="tf-btn" data-tf-cat="subcalls" aria-pressed="false" title="${lang === 'zh' ? '展开/隐藏独立 Thinking 子步骤（点击任意回复即可在右侧查看 Thinking）' : 'Toggle standalone Thinking subcalls'}">${TRACE_ICONS.subcalls}<span data-i18n="trace_subcalls">${lang === 'zh' ? '子步骤' : 'Subcalls'}</span></button>` +
          `</div>` +
          `<label class="trace-search-wrap">${TRACE_ICONS.search}<input type="search" id="traceSearch" class="trace-search" placeholder="${lang === 'zh' ? '搜索轨迹' : 'Search'}" aria-label="${lang === 'zh' ? '搜索轨迹' : 'Search trajectory'}" /></label>` +
        `</div>` +
        `<div class="trace-lanes" id="traceLanes"></div>` +
        `<div class="trace-workspace" id="traceWorkspace">` +
          `<div class="trace-feed" id="traceFeed"></div>` +
          `<aside class="trace-inspector" id="traceInspector" aria-label="Step inspector" hidden></aside>` +
        `</div>`;
      trace.querySelector('[data-tf-opt="duration"]')?.addEventListener('click', ev => {
        traceShowDuration = !traceShowDuration;
        const btn = ev.currentTarget;
        btn.classList.toggle('is-active', traceShowDuration);
        btn.setAttribute('aria-pressed', String(traceShowDuration));
        renderTraceView();
      });
      trace.querySelectorAll('[data-tf-cat]').forEach(btn => {
        btn.addEventListener('click', () => {
          const key = btn.dataset.tfCat;
          if (!(key in traceCats)) return;
          traceCats[key] = !traceCats[key];
          btn.classList.toggle('is-active', traceCats[key]);
          btn.setAttribute('aria-pressed', String(traceCats[key]));
          renderTraceView();
        });
      });
      trace.querySelector('#traceSearch').addEventListener('input', ev => {
        traceQuery = ev.target.value;
        renderTraceView();
      });
      document.addEventListener('keydown', ev => {
        if (activeView !== 'trace' || trace.hidden) return;
        const tag = ev.target?.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || ev.target?.isContentEditable) return;
        if (ev.key === 'Escape' && selectedTraceId != null) {
          ev.preventDefault();
          selectedTraceId = null;
          renderTraceView();
          return;
        }
        if (ev.key !== 'ArrowDown' && ev.key !== 'ArrowUp') return;
        const rows = [...trace.querySelectorAll('#traceFeed [data-trace-row]')];
        if (!rows.length) return;
        ev.preventDefault();
        const ids = rows.map(r => Number(r.dataset.traceRow));
        const curIdx = selectedTraceId == null ? -1 : ids.indexOf(selectedTraceId);
        const nextIdx = ev.key === 'ArrowDown'
          ? (curIdx < 0 ? 0 : Math.min(ids.length - 1, curIdx + 1))
          : (curIdx <= 0 ? 0 : curIdx - 1);
        selectedTraceId = ids[nextIdx];
        renderTraceView();
        trace.querySelector(`#traceFeed [data-trace-row="${selectedTraceId}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      });
      chatScroll.after(trace);
      document.body.dataset.chatSubview = activeView;
    }

    const modelBtn = document.getElementById('composerModel');
    if (modelBtn && !document.getElementById('composerInlineRing')) {
      const ringBtn = document.createElement('div');
      ringBtn.id = 'composerInlineRing';
      ringBtn.className = 'composer-inline-ring';
      ringBtn.setAttribute('aria-label', lang === 'zh' ? '上下文与缓存命中状态' : 'Context & cache hit status');
      ringBtn.innerHTML = '<span class="cir-speed"></span><span class="cir-cache"></span><svg viewBox="0 0 14 14" width="13" height="13" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-opacity=".22" stroke-width="1.8"/><circle class="cir-arc" cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-dasharray="0 31.4" transform="rotate(-90 7 7)"/></svg><span class="cir-context"></span>';
      document.getElementById('cpPaletteBtn').before(ringBtn);
      let frame;
      document.getElementById('userInput')?.addEventListener('input', () => {
        if (!frame) frame = requestAnimationFrame(() => {
          frame = null;
          renderTelemetry(null, true);
        });
      });
    }
    const inputArea = document.getElementById('inputArea');
    if (inputArea && !document.getElementById('composerStatsStrip')) {
      const strip = document.createElement('div');
      strip.id = 'composerStatsStrip';
      strip.className = 'composer-stats-strip';
      strip.hidden = true;
      inputArea.appendChild(strip);
    }
    renderTelemetry();

    const chatMsgs = document.getElementById('chatMessages');
    if (chatMsgs && !chatMsgs.__traceObserved) {
      chatMsgs.__traceObserved = true;
      new MutationObserver(scheduleTelemetryRefresh).observe(chatMsgs, { childList: true });
    }

    // Sidebar Usage & Quota Widget (bottom-left above Settings)
    const wsFooter = document.getElementById('workspaceSettings');
    if (wsFooter && !document.getElementById('usageWidget')) {
      let expanded = false;
      let usageData = null;
      const widget = document.createElement('section');
      widget.id = 'usageWidget';
      widget.className = 'usage-widget';
      widget.setAttribute('aria-label', lang === 'zh' ? '用量统计' : 'Usage monitor');
      wsFooter.before(widget);

      const renderWidget = () => {
        widget.hidden = typeof selectedProvider !== 'undefined' && ['codex','antigravity','claude'].includes(selectedProvider);
        window.renderAccountQuota?.();
        if (widget.hidden) return;
        const d = usageData || {
          today: { turns: 0, input_tokens: 0, output_tokens: 0, cached_tokens: 0, total_tokens: 0, cache_hit_rate: 0 },
          month: { turns: 0, input_tokens: 0, output_tokens: 0, cached_tokens: 0, total_tokens: 0, cache_hit_rate: 0 },
          window_5h: { total_tokens: 0 },
          hourly: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
          providers: [],
        };
        const quotaMax = 500000;
        const winPct = Math.min(100, Math.round(((d.window_5h?.total_tokens || 0) / quotaMax) * 100));
        const warnCls = winPct >= 85 ? ' is-warn' : '';
        const hourly = Array.isArray(d.hourly) && d.hourly.length ? d.hourly : [0];
        const peak = Math.max(1, ...hourly);
        const bars = hourly.map((v, i) => {
          const h = Math.max(2, Math.round((v / peak) * 26));
          return `<rect x="${i * 14 + 2}" y="${28 - h}" width="9" height="${h}" rx="2" fill="currentColor" opacity="${v ? 0.85 : 0.18}"></rect>`;
        }).join('');
        const provHtml = (d.providers || []).length
          ? d.providers.map(p => `<div class="uw-prov"><span>${escapeStepHtml(p.provider)}</span><span>${fmtTok(p.total_tokens)} tok · ${p.cache_hit_rate}%</span></div>`).join('')
          : `<div class="uw-prov is-empty">${lang === 'zh' ? '暂无本月调用记录' : 'No monthly calls yet'}</div>`;
        widget.classList.toggle('is-expanded', expanded);
        widget.innerHTML =
          `<button type="button" class="uw-summary" id="uwToggleBtn" aria-expanded="${expanded}">` +
            `<div class="uw-row">` +
              `<span class="uw-label">${lang === 'zh' ? '今日' : 'Today'} <strong>${fmtTok(d.today.total_tokens)}</strong> tok</span>` +
              `<span class="uw-hit">${lang === 'zh' ? '命中' : 'Hit'} ${d.today.cache_hit_rate}%</span>` +
            `</div>` +
            `<div class="uw-bar${warnCls}" title="${lang === 'zh' ? '5 小时滑动窗口配额占用' : '5h sliding window quota'}"><span style="width:${Math.max(winPct, d.today.total_tokens ? 4 : 0)}%"></span></div>` +
            `<div class="uw-row uw-sub">` +
              `<span>${lang === 'zh' ? '本月' : 'Month'} ${fmtTok(d.month.total_tokens)} · ${d.month.turns}${lang === 'zh' ? '轮' : 't'}</span>` +
              `<span class="uw-caret">${expanded ? '▴' : '▾'}</span>` +
            `</div>` +
          `</button>` +
          `<div class="uw-hover" role="tooltip">` +
            `<div class="uw-h-title">${lang === 'zh' ? '今日明细' : 'Today breakdown'}</div>` +
            `<div class="uw-h-grid">` +
              `<span>${lang === 'zh' ? '输入' : 'In'}</span><strong>${fmtTok(d.today.input_tokens)}</strong>` +
              `<span>${lang === 'zh' ? '输出' : 'Out'}</span><strong>${fmtTok(d.today.output_tokens)}</strong>` +
              `<span>${lang === 'zh' ? '缓存' : 'Cache'}</span><strong>${fmtTok(d.today.cached_tokens)}</strong>` +
              `<span>${lang === 'zh' ? '轮次' : 'Turns'}</span><strong>${d.today.turns}</strong>` +
            `</div>` +
          `</div>` +
          `<div class="uw-panel"${expanded ? '' : ' hidden'}>` +
            `<div class="uw-p-head"><span>${lang === 'zh' ? '本月概览 · 近 12 小时趋势' : 'Monthly · 12h trend'}</span><button type="button" class="uw-refresh" id="uwRefreshBtn" title="${lang === 'zh' ? '刷新用量' : 'Refresh usage'}">↻</button></div>` +
            `<svg class="uw-chart" viewBox="0 0 ${hourly.length * 14} 30" preserveAspectRatio="none">${bars}</svg>` +
            `<div class="uw-p-stats">` +
              `<div><small>${lang === 'zh' ? '输入' : 'Input'}</small><strong>${fmtTok(d.month.input_tokens)}</strong></div>` +
              `<div><small>${lang === 'zh' ? '输出' : 'Output'}</small><strong>${fmtTok(d.month.output_tokens)}</strong></div>` +
              `<div><small>${lang === 'zh' ? '命中率' : 'Hit rate'}</small><strong>${d.month.cache_hit_rate}%</strong></div>` +
            `</div>` +
            `<div class="uw-provs">${provHtml}</div>` +
          `</div>`;
        if (expanded && d.models?.length) {
          const zh = lang === 'zh';
          const panel = widget.querySelector('.uw-panel');
          const model = document.createElement('select');
          model.style.width = '100%';
          model.setAttribute('aria-label', zh ? '本月模型' : 'Model this month');
          d.models.forEach((m,i) => model.add(new Option(m.provider + ' · ' + m.model, i)));
          const hint = document.createElement('div');
          hint.textContent = zh ? '每百万 token 单价（输入 / 缓存 / 输出）' : 'Rate per million (input / cache / output)';
          const result = document.createElement('output');
          result.style.display = 'block';
          const fields = document.createElement('div');
          fields.style.cssText = 'display:flex;gap:3px';
          panel.append(model, hint, fields);
          const prices = (zh ? ['输入','缓存','输出'] : ['Input','Cache','Output']).map(label => {
            const input = document.createElement('input');
            input.type = 'number';
            input.step = 'any';
            input.min = '0';
            input.style.cssText = 'width:32%;box-sizing:border-box';
            input.placeholder = label;
            input.setAttribute('aria-label', label);
            fields.append(input);
            return input;
          });
          panel.append(result);
          model.onchange = () => {
            const m = d.models[model.selectedIndex];
            const key = 'ccode.prices.' + JSON.stringify([m.provider,m.model]);
            const stored = (localStorage.getItem(key) || '').split('|');
            const cached = Math.min(m.cached_tokens,m.input_tokens);
            const tokens = [m.input_tokens - cached,cached,m.output_tokens];
            const calculate = () => {
              const rates = prices.map(input => input.valueAsNumber);
              const valid = rates.every((rate,i) => !tokens[i] || (Number.isFinite(rate) && rate >= 0));
              const cost = tokens.reduce((sum,n,i) => sum + (n ? n * rates[i] : 0),0) / 1e6;
              result.textContent = (zh ? '本月估算 ' : 'Month est. ') + (valid ? cost.toFixed(4) : '—') +
                (m.avg_duration_ms ? (zh ? ' · 平均耗时 ' : ' · Avg ') + (m.avg_duration_ms/1000).toFixed(1) + 's' : '');
            };
            prices.forEach((input,i) => {
              input.value = stored[i] || '';
              input.oninput = () => {
                localStorage.setItem(key,prices.map(p => p.value).join('|'));
                calculate();
              };
            });
            calculate();
          };
          model.onchange();
        }
        widget.querySelector('#uwToggleBtn')?.addEventListener('click', () => {
          expanded = !expanded;
          renderWidget();
        });
        widget.querySelector('#uwRefreshBtn')?.addEventListener('click', ev => {
          ev.stopPropagation();
          refreshUsage();
        });
      };

      const refreshUsage = async () => {
        try {
          const r = await fetch('/api/usage');
          if (!r.ok) return;
          usageData = await r.json();
          renderWidget();
        } catch {}
      };
      window.ccodeRenderUsage = renderWidget;
      window.ccodeRefreshUsage = () => selectedProvider === 'codex'
        ? refreshCodexLimits()
        : selectedProvider === 'antigravity'
          ? refreshAgyUsage()
          : selectedProvider === 'claude'
            ? refreshClaudeUsage?.()
            : refreshUsage();
      renderWidget();
      refreshUsage();
    }
  }

  window.ccodeShowSteerReceipt = msg => {
    const clean = String(msg || '').trim();
    if (!clean || typeof harnessTurn === 'undefined' || !harnessTurn || harnessTurn.finished) return;
    const host = harnessTurn.root;
    if (!host) return;
    const existing = host.querySelectorAll('.steer-receipt');
    for (const node of existing) {
      if (node.dataset.steerText === clean) return;
    }
    const row = document.createElement('div');
    row.className = 'steer-receipt';
    row.dataset.steerText = clean;
    row.setAttribute('role', 'status');
    const zhLoc = typeof lang === 'undefined' || lang === 'zh';
    row.innerHTML =
      '<span class="sr-badge">' + (zhLoc ? '已补充引导' : 'Steered') + '</span>' +
      '<span class="sr-text"></span>';
    row.querySelector('.sr-text').textContent = clean;
    if (harnessTurn.answerEl && harnessTurn.answerEl.parentNode === host) {
      host.insertBefore(row, harnessTurn.answerEl);
    } else {
      host.appendChild(row);
    }
    if (typeof scrollDown === 'function') scrollDown();
  };

  window.ccodeUpdateTelemetry = data => {
    if (data?.context_scope === 'history' && data.context_provider &&
        (data.context_provider !== selectedProvider || data.context_model !== getModel() ||
         data.context_profile !== accountSlot(selectedProvider))) return;
    usageRequest?.abort();
    restoredUsage = data?.context_scope === 'history' ? {key:accountUsageKey(),usage:data} : null;
    renderTelemetry(data);
    if (activeView === 'trace') renderTraceView();
  };
  window.ccodeSetChatSubView = setChatSubView;
  window.ccodeBuildTraceEvents = buildTraceEvents;
  window.ccodeRenderTraceView = renderTraceView;
  window.ccodeRefreshTrace = () => {
    if (activeView === 'trace') scheduleTelemetryRefresh();
  };

  if (document.readyState !== 'complete') document.addEventListener('DOMContentLoaded', mountHarnessChrome);
  else mountHarnessChrome();
})();

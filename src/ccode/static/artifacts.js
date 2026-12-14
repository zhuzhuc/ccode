// Artifacts are derived from this conversation's saved answers, never other chats.
(function () {
  let selected = null, thread = null, adhocItem = null;
  let previewMode = 'preview';
  let svgBg = 'grid';
  let svgZoom = 100;

  const extensions = {
    svg: 'svg', python: 'py', py: 'py', javascript: 'js', js: 'js', typescript: 'ts', ts: 'ts',
    jsx: 'jsx', tsx: 'tsx', vue: 'vue', svelte: 'svelte', bash: 'sh', shell: 'sh', sh: 'sh',
    powershell: 'ps1', ps1: 'ps1', pwsh: 'ps1', bat: 'bat', cmd: 'cmd',
    markdown: 'md', md: 'md', html: 'html', htm: 'html', css: 'css', scss: 'scss', less: 'less',
    json: 'json', csv: 'csv', sql: 'sql', vim: 'vim', ini: 'ini', text: 'txt', txt: 'txt',
    cpp: 'cpp', 'c++': 'cpp', c: 'c', h: 'h', hpp: 'hpp', go: 'go', rust: 'rs', rs: 'rs',
    java: 'java', kotlin: 'kt', swift: 'swift', ruby: 'rb', php: 'php',
    yaml: 'yaml', yml: 'yml', toml: 'toml', xml: 'xml', mermaid: 'mmd', diff: 'diff', patch: 'patch',
  };

  const MIME_BY_KIND = {
    svg: 'image/svg+xml;charset=utf-8',
    html: 'text/html;charset=utf-8',
    htm: 'text/html;charset=utf-8',
    markdown: 'text/markdown;charset=utf-8',
    md: 'text/markdown;charset=utf-8',
    json: 'application/json;charset=utf-8',
    css: 'text/css;charset=utf-8',
    csv: 'text/csv;charset=utf-8',
  };

  function safeSvgUri(rawSvg) {
    if (globalThis.CCodeMarkdown?.safeSvgDataUri) return globalThis.CCodeMarkdown.safeSvgDataUri(rawSvg);
    const trimmed = String(rawSvg || '').trim();
    if (!/^<svg\b[\s\S]*<\/svg>\s*$/i.test(trimmed) || trimmed.length > 60000) return '';
    let clean = trimmed
      .replace(/<script\b[\s\S]*?<\/script>/gi, '')
      .replace(/<foreignObject\b[\s\S]*?<\/foreignObject>/gi, '')
      .replace(/\son[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '')
      .replace(/javascript\s*:/gi, '');
    if (!/\bxmlns\s*=/i.test(clean)) clean = clean.replace(/^<svg\b/i, '<svg xmlns="http://www.w3.org/2000/svg"');
    try { return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(clean); } catch { return ''; }
  }

  function isSvgContent(kind, body) {
    const k = String(kind || '').toLowerCase();
    const trimmed = String(body || '').trim();
    return (k === 'svg' || k === 'xml' || k === 'html' || k === 'htm') && /^<svg\b[\s\S]*<\/svg>\s*$/i.test(trimmed);
  }

  function isPreviewableKind(kind, body) {
    const k = String(kind || '').toLowerCase();
    return k === 'svg' || isSvgContent(k, body) || k === 'html' || k === 'htm' || k === 'markdown' || k === 'md';
  }

  function isInternalToolJson(language, body) {
    const trimmed = String(body || '').trim();
    if (!trimmed.startsWith('{')) return false;
    if (language && language !== 'json' && language !== 'text') return false;
    try {
      const obj = JSON.parse(trimmed);
      if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
      if (typeof obj.name === 'string' && obj.arguments && typeof obj.arguments === 'object') return true;
      if (typeof obj.tool === 'string' && ('reason' in obj || 'command' in obj || 'path' in obj)) return true;
    } catch {}
    return false;
  }

  function inferArtifactName(messageText, matchIndex, blockNum, kind, ext, body) {
    const source = String(messageText || '').match(/^`([^`\n]+)` 的内容：/);
    if (source && blockNum === 0) return source[1].split(/[\\/]/).pop();
    const firstLine = String(body || '').split('\n')[0] || '';
    const commentHint = firstLine.match(/^\s*(?:\/\/|#|<!--|\/\*)\s*(?:file(?:name)?\s*[:=]\s*)?([\w./-]+\.[a-z0-9]{1,8})(?:\s|$|\*\/|-->)/i);
    if (commentHint) {
      const candidate = commentHint[1].split('/').pop();
      if (candidate && !/^www\./i.test(candidate)) return candidate;
    }
    if (kind === 'svg') return `graphic-${matchIndex + 1}-${blockNum + 1}.svg`;
    if (kind === 'html' || kind === 'htm') return `preview-${matchIndex + 1}-${blockNum + 1}.html`;
    return `代码 ${matchIndex + 1}-${blockNum + 1}.${ext}`;
  }

  function collect(messages) {
    const result = [];
    const seenPaths = new Set();
    const list = Array.isArray(messages) ? messages : [];
    list.forEach((message, index) => {
      if (!message || message.type !== 'agent' || message.activity?.status === 'cancelled') return;
      for (const change of message.activity?.changes || []) {
        const p = String(change?.path || '');
        if (!p || seenPaths.has(p)) continue;
        seenPaths.add(p);
        const name = change.name || p.split(/[\\/]/).pop() || p;
        const ext = name.includes('.') ? name.split('.').pop().toLowerCase() : 'file';
        result.push({
          id: 'file:' + p, name, path: p, dir: change.dir || '',
          added: change.added, removed: change.removed, diff: change.diff || '',
          kind: ext, isFile: true,
        });
      }
      if (!message.text) return;
      const normalized = String(message.text).replace(/\r\n?/g, '\n');
      const fenceRe = /^(`{3,})([\w+-]*)[^\n]*\n([\s\S]*?)^\1\s*$/gm;
      const fencedRanges = [];
      let n = 0;
      for (const match of normalized.matchAll(fenceRe)) {
        const start = match.index ?? 0;
        fencedRanges.push([start, start + match[0].length]);
        const rawLang = (match[2] || '').toLowerCase();
        const body = match[3];
        if (isInternalToolJson(rawLang, body)) { n++; continue; }
        const kind = isSvgContent(rawLang, body) ? 'svg' : (rawLang || 'text');
        const ext = extensions[kind] || 'txt';
        const name = inferArtifactName(normalized, index, n, kind, ext, body);
        result.push({ id: index + ':' + n, name, text: body, kind });
        n++;
      }
      // Also capture bare <svg ...>...</svg> blocks that were not wrapped in fences.
      const bareSvgRe = /<svg\b[\s\S]*?<\/svg>/gi;
      let bareIdx = 0;
      for (const m of normalized.matchAll(bareSvgRe)) {
        const pos = m.index ?? 0;
        const insideFence = fencedRanges.some(([s, e]) => pos >= s && pos < e);
        if (insideFence) continue;
        const svgBody = m[0].trim();
        result.push({
          id: `${index}:svg:${bareIdx}`,
          name: `graphic-${index + 1}-${bareIdx + 1}.svg`,
          text: svgBody,
          kind: 'svg',
        });
        bareIdx++;
      }
      if (normalized.length >= 200 && !message.directory) {
        result.push({ id: index + ':md', name: `回复 ${index + 1}.md`, text: message.text, kind: 'markdown' });
      }
    });
    return result;
  }

  function formatMeta(item) {
    const txt = String(item.text || item.diff || '');
    const lines = txt ? txt.split('\n').length : 0;
    const bytes = txt.length;
    const sizeStr = bytes >= 1024 ? `${(bytes / 1024).toFixed(1)} KB` : `${bytes} B`;
    const isZh = typeof lang === 'undefined' || lang === 'zh';
    if (item.isFile) {
      return `+${item.added ?? 0} -${item.removed ?? 0}`;
    }
    return isZh ? `${lines} 行 · ${sizeStr}` : `${lines} lines · ${sizeStr}`;
  }

  function renderCodeInto(container, text, kind) {
    const md = globalThis.CCodeMarkdown;
    if (md?.render && typeof document !== 'undefined') {
      const tmp = document.createElement('div');
      tmp.innerHTML = md.render('```' + (kind || 'text') + '\n' + String(text || '') + '\n```');
      const pre = tmp.querySelector('pre');
      if (pre) {
        pre.className = 'ap-code-pre has-linenos';
        container.replaceChildren(pre);
        return;
      }
    }
    const pre = document.createElement('pre');
    pre.className = 'ap-code-pre';
    pre.textContent = String(text || '');
    container.replaceChildren(pre);
  }

  function renderDiffInto(container, diffText) {
    const pre = document.createElement('pre');
    pre.className = 'ap-diff-pre';
    const lines = String(diffText || '').split('\n');
    const frag = document.createDocumentFragment();
    for (const ln of lines) {
      const span = document.createElement('span');
      const cls = ln.startsWith('+++') || ln.startsWith('---') || ln.startsWith('diff ') ? 'is-hdr'
        : ln.startsWith('@@') ? 'is-hunk'
        : ln.startsWith('+') ? 'is-add'
        : ln.startsWith('-') ? 'is-del'
        : '';
      span.className = 'hc-dl' + (cls ? ' ' + cls : '');
      span.textContent = ln + '\n';
      frag.appendChild(span);
    }
    pre.appendChild(frag);
    container.replaceChildren(pre);
  }

  async function triggerDownload(item) {
    const content = String(item.text || item.diff || '');
    const mime = MIME_BY_KIND[String(item.kind || '').toLowerCase()] || 'text/plain;charset=utf-8';
    const filename = item.name || 'artifact.txt';
    const isZh = typeof lang === 'undefined' || lang === 'zh';
    if (typeof window.ccodeExportFile === 'function') {
      await window.ccodeExportFile({
        filename,
        content,
        mime,
        label: isZh ? `已导出产物 ${filename}` : `Exported artifact ${filename}`,
      });
      return;
    }
    const url = URL.createObjectURL(new Blob([content], { type: mime }));
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    window.ccodeNotifyExportSaved?.({ filename });
  }

  function setArtifactSectionPreviewing(on) {
    const sec = document.querySelector('#rightbar .rb-sec[data-sec="artifacts"]');
    if (sec) sec.classList.toggle('is-previewing', !!on);
  }

  function renderPreviewBody(stage, item) {
    const isZh = typeof lang === 'undefined' || lang === 'zh';
    stage.replaceChildren();
    const kind = String(item.kind || '').toLowerCase();
    if (item.isFile) {
      if (item.diff) {
        renderDiffInto(stage, item.diff);
      } else {
        const note = document.createElement('div');
        note.className = 'ap-empty-note';
        note.textContent = isZh ? '点击上方「编辑」可在分屏代码编辑器中查看完整文件。' : 'Click Edit above to inspect the full file in the split Code Viewer.';
        stage.appendChild(note);
      }
      return;
    }
    if (previewMode === 'code' || !isPreviewableKind(kind, item.text)) {
      renderCodeInto(stage, item.text, kind);
      return;
    }
    if (kind === 'svg' || isSvgContent(kind, item.text)) {
      const uri = safeSvgUri(item.text);
      if (!uri) {
        renderCodeInto(stage, item.text, 'svg');
        return;
      }
      const wrap = document.createElement('div');
      wrap.className = `ap-svg-stage is-bg-${svgBg}`;
      const bar = document.createElement('div');
      bar.className = 'ap-svg-controls';
      const bgGroup = document.createElement('div');
      bgGroup.className = 'ap-seg';
      for (const [key, label] of [['light', isZh ? '浅底' : 'Light'], ['grid', isZh ? '网格' : 'Grid'], ['dark', isZh ? '深底' : 'Dark']]) {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'ap-seg-btn' + (svgBg === key ? ' is-on' : '');
        b.textContent = label;
        b.addEventListener('click', () => { svgBg = key; renderPreviewBody(stage, item); });
        bgGroup.appendChild(b);
      }
      const zoomGroup = document.createElement('div');
      zoomGroup.className = 'ap-zoom';
      const zOut = document.createElement('button'); zOut.type = 'button'; zOut.textContent = '−'; zOut.title = isZh ? '缩小' : 'Zoom out';
      const zVal = document.createElement('button'); zVal.type = 'button'; zVal.className = 'ap-zoom-val'; zVal.textContent = `${svgZoom}%`; zVal.title = isZh ? '重置为 100%' : 'Reset zoom';
      const zIn = document.createElement('button'); zIn.type = 'button'; zIn.textContent = '+'; zIn.title = isZh ? '放大' : 'Zoom in';
      zOut.addEventListener('click', () => { svgZoom = Math.max(40, svgZoom - 20); renderPreviewBody(stage, item); });
      zVal.addEventListener('click', () => { svgZoom = 100; renderPreviewBody(stage, item); });
      zIn.addEventListener('click', () => { svgZoom = Math.min(260, svgZoom + 20); renderPreviewBody(stage, item); });
      zoomGroup.append(zOut, zVal, zIn);
      bar.append(bgGroup, zoomGroup);

      const canvas = document.createElement('div');
      canvas.className = 'ap-svg-canvas';
      const img = document.createElement('img');
      img.className = 'ap-svg-img';
      img.src = uri;
      img.alt = item.name || 'SVG preview';
      if (svgZoom !== 100) img.style.width = `${svgZoom}%`;
      canvas.appendChild(img);
      wrap.append(bar, canvas);
      stage.appendChild(wrap);
      return;
    }
    if (kind === 'html' || kind === 'htm') {
      const iframe = document.createElement('iframe');
      iframe.className = 'ap-html-frame';
      iframe.setAttribute('sandbox', '');
      iframe.setAttribute('referrerpolicy', 'no-referrer');
      iframe.setAttribute('title', item.name || 'HTML preview');
      iframe.srcdoc = String(item.text || '');
      stage.appendChild(iframe);
      return;
    }
    const mdWrap = document.createElement('div');
    mdWrap.className = 'artifact-preview-content ap-md-body';
    mdWrap.innerHTML = typeof fmtMsg === 'function' ? fmtMsg(item.text) : (globalThis.CCodeMarkdown?.render?.(item.text) || '');
    stage.appendChild(mdWrap);
  }

  function preview(item, opts = {}) {
    if (!item) return;
    selected = item.id;
    const isZh = typeof lang === 'undefined' || lang === 'zh';
    const canPreview = !item.isFile && isPreviewableKind(item.kind, item.text);
    previewMode = opts.mode || (canPreview ? 'preview' : 'code');
    const host = $('artifactPreview');
    if (!host) return;
    host.hidden = false;
    host.replaceChildren();
    setArtifactSectionPreviewing(true);

    const head = document.createElement('div');
    head.className = 'artifact-preview-head ap-codex-head';

    const left = document.createElement('div');
    left.className = 'ap-head-left';
    const backBtn = document.createElement('button');
    backBtn.type = 'button';
    backBtn.className = 'ap-icon-btn';
    backBtn.title = isZh ? '返回产物列表' : 'Back to list';
    backBtn.setAttribute('aria-label', backBtn.title);
    backBtn.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"/></svg>';
    backBtn.addEventListener('click', () => {
      selected = null;
      adhocItem = null;
      host.hidden = true;
      setArtifactSectionPreviewing(false);
    });

    const badge = document.createElement('span');
    badge.className = 'ap-file-badge';
    if (typeof changeFileIcon === 'function') badge.innerHTML = changeFileIcon(item.name || ('file.' + (item.kind || 'txt')));
    else badge.textContent = (item.kind || 'file').toUpperCase().slice(0, 4);

    const titleWrap = document.createElement('div');
    titleWrap.className = 'ap-title-wrap';
    const title = document.createElement('span');
    title.className = 'ap-title';
    title.textContent = item.name;
    title.title = item.path || item.name;
    const meta = document.createElement('span');
    meta.className = 'ap-meta';
    meta.textContent = formatMeta(item);
    titleWrap.append(title, meta);
    left.append(backBtn, badge, titleWrap);

    const right = document.createElement('div');
    right.className = 'ap-head-right';

    const stage = document.createElement('div');
    stage.className = 'ap-stage';

    if (canPreview) {
      const seg = document.createElement('div');
      seg.className = 'ap-seg';
      const btnPrev = document.createElement('button');
      btnPrev.type = 'button';
      btnPrev.className = 'ap-seg-btn' + (previewMode === 'preview' ? ' is-on' : '');
      btnPrev.textContent = isZh ? '预览' : 'Preview';
      const btnCode = document.createElement('button');
      btnCode.type = 'button';
      btnCode.className = 'ap-seg-btn' + (previewMode === 'code' ? ' is-on' : '');
      btnCode.textContent = isZh ? '代码' : 'Code';
      const switchMode = next => {
        previewMode = next;
        btnPrev.classList.toggle('is-on', previewMode === 'preview');
        btnCode.classList.toggle('is-on', previewMode === 'code');
        renderPreviewBody(stage, item);
      };
      btnPrev.addEventListener('click', () => switchMode('preview'));
      btnCode.addEventListener('click', () => switchMode('code'));
      seg.append(btnPrev, btnCode);
      right.appendChild(seg);
    }

    if (item.isFile && item.path && typeof window.ccodeOpenFile === 'function') {
      const editBtn = document.createElement('button');
      editBtn.type = 'button';
      editBtn.className = 'ap-act-btn';
      editBtn.textContent = isZh ? '编辑' : 'Edit';
      editBtn.title = isZh ? '在分屏代码编辑器中打开' : 'Open in split Code Viewer';
      editBtn.addEventListener('click', () => window.ccodeOpenFile(item.path));
      right.appendChild(editBtn);
    }

    if (item.text || item.diff) {
      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'ap-icon-btn';
      copyBtn.title = isZh ? '复制内容' : 'Copy';
      copyBtn.setAttribute('aria-label', copyBtn.title);
      copyBtn.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
      copyBtn.addEventListener('click', async () => {
        if (typeof copyText === 'function') await copyText(item.text || item.diff || '');
        copyBtn.classList.add('is-ok');
        setTimeout(() => copyBtn.classList.remove('is-ok'), 1100);
        if (typeof toast === 'function') toast(isZh ? '已复制到剪贴板' : 'Copied', 'ok');
      });
      right.appendChild(copyBtn);

      if (!item.isFile) {
        const downloadBtn = document.createElement('button');
        downloadBtn.type = 'button';
        downloadBtn.className = 'ap-icon-btn';
        downloadBtn.title = isZh ? '下载文件' : 'Download';
        downloadBtn.setAttribute('aria-label', downloadBtn.title);
        downloadBtn.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>';
        downloadBtn.addEventListener('click', () => triggerDownload(item));
        right.appendChild(downloadBtn);
      }
    }

    head.append(left, right);
    host.append(head, stage);
    renderPreviewBody(stage, item);
  }

  function render() {
    const list = $('artifactList');
    if (!list) return;
    if (thread !== conversationId) {
      thread = conversationId;
      selected = null;
      adhocItem = null;
      if ($('artifactPreview')) $('artifactPreview').hidden = true;
      setArtifactSectionPreviewing(false);
    }
    const items = collect(typeof chatHistory !== 'undefined' ? chatHistory : []);
    list.replaceChildren();
    for (const item of items) {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'artifact-row' + (selected === item.id ? ' is-selected' : '');
      row.title = item.path || item.name;
      const icon = document.createElement('span');
      if (typeof changeFileIcon === 'function') {
        icon.className = 'artifact-file-badge';
        icon.innerHTML = changeFileIcon(item.name);
      } else {
        icon.className = 'artifact-file-icon';
        icon.textContent = item.kind === 'markdown' ? 'MD' : '</>';
      }
      const name = document.createElement('span');
      name.className = 'artifact-name';
      name.textContent = item.name;
      row.append(icon, name);
      if (item.isFile && (item.added != null || item.removed != null)) {
        const stats = document.createElement('span');
        stats.className = 'artifact-stats';
        stats.innerHTML = `<span class="hc-add">+${item.added ?? 0}</span> <span class="hc-del">-${item.removed ?? 0}</span>`;
        row.append(stats);
      } else {
        const hint = document.createElement('span');
        hint.className = 'artifact-kind';
        hint.textContent = item.kind;
        row.append(hint);
      }
      row.addEventListener('click', () => {
        if (item.isFile && !item.diff && typeof window.ccodeOpenFile === 'function') {
          window.ccodeOpenFile(item.path);
          return;
        }
        adhocItem = null;
        preview(item);
        list.querySelectorAll('.artifact-row').forEach(r => r.classList.toggle('is-selected', r === row));
      });
      list.appendChild(row);
    }
    if ($('artifactCount')) $('artifactCount').textContent = String(items.length);
    if ($('rbTabArtifactsCount')) $('rbTabArtifactsCount').textContent = String(items.length);
    if ($('artifactEmpty')) $('artifactEmpty').hidden = !!items.length || !!adhocItem;
    if (selected && !selected.startsWith('source:') && !selected.startsWith('adhoc:')) {
      const item = items.find(i => i.id === selected);
      if (!item) {
        selected = null;
        if ($('artifactPreview')) $('artifactPreview').hidden = true;
        setArtifactSectionPreviewing(false);
      }
    }
    renderOutputs();
  }

  const INTERNAL_STEP_TOOLS = new Set(['think', 'reasoning', 'steer', 'note', 'finish']);

  function renderOutputs() {
    const runLog = $('runLog');
    if (!runLog) return;
    runLog.querySelectorAll('[data-harness-output="1"]').forEach(el => el.remove());
    const steps = [];
    for (const msg of (typeof chatHistory !== 'undefined' && Array.isArray(chatHistory) ? chatHistory : [])) {
      if (msg?.type !== 'agent' || !Array.isArray(msg.activity?.steps)) continue;
      for (const s of msg.activity.steps) {
        if (!s || !s.tool || INTERNAL_STEP_TOOLS.has(String(s.tool)) || ['think', 'reasoning', 'steer'].includes(s.type)) continue;
        if (!s.output && !s.summary && !s.command) continue;
        steps.push(s);
      }
    }
    const recent = steps.slice(-24).reverse();
    for (const s of recent) {
      const row = document.createElement('div');
      row.className = 'run-log-item';
      row.setAttribute('data-harness-output', '1');
      const ok = s.status !== 'failed' && s.ok !== false;
      const title = s.summary || s.command || s.tool || 'output';
      const detail = s.output || s.command || '';
      row.innerHTML = `<span class="rl-dot ${ok ? 'ok' : 'err'}"></span><span class="rl-tool">${esc(s.tool || 'tool')}</span><span class="rl-text">${esc(String(title).slice(0, 80))}</span>`;
      if (detail && typeof openOutputViewer === 'function') {
        row.style.cursor = 'pointer';
        row.addEventListener('click', () => openOutputViewer(title, detail));
      }
      runLog.appendChild(row);
    }
    if (typeof updateRightbarCounts === 'function') updateRightbarCounts();
  }

  function openCodeInSidebar({ lang: codeLang = 'text', code = '', name = '' } = {}) {
    const raw = String(code || '');
    if (!raw.trim()) return false;
    const normLang = String(codeLang || 'text').toLowerCase();
    const kind = isSvgContent(normLang, raw) ? 'svg' : (normLang || 'text');
    const items = collect(typeof chatHistory !== 'undefined' ? chatHistory : []);
    const matched = items.find(i => !i.isFile && String(i.text || '').trim() === raw.trim());
    const ext = extensions[kind] || 'txt';
    const item = matched || {
      id: 'adhoc:' + Date.now(),
      name: name || (kind === 'svg' ? 'generated.svg' : kind === 'html' ? 'preview.html' : `snippet.${ext}`),
      text: raw,
      kind,
    };
    adhocItem = matched ? null : item;
    selected = item.id;
    if (typeof activateRightbarTab === 'function') activateRightbarTab('artifacts');
    if (typeof openRightbar === 'function') openRightbar();
    preview(item);
    return true;
  }

  function onTurnCompleted(replyText, changes) {
    render();
    const items = collect(typeof chatHistory !== 'undefined' ? chatHistory : []);
    if (!items.length) return;
    const latestVisual = [...items].reverse().find(i => !i.isFile && (i.kind === 'svg' || i.kind === 'html'));
    const hasVisualInTurn = latestVisual && String(replyText || '').includes(String(latestVisual.text || '').trim().slice(0, 60));
    const wide = typeof window !== 'undefined' && window.innerWidth > 1100;
    const cvOpen = typeof document !== 'undefined' && document.body.classList.contains('code-viewer-open');
    if (hasVisualInTurn && wide && !cvOpen) {
      selected = latestVisual.id;
      if (typeof activateRightbarTab === 'function') activateRightbarTab('artifacts');
      if (typeof openRightbar === 'function') openRightbar();
      preview(latestVisual);
    }
  }

  function previewSource(file) {
    selected = 'source:' + file.file_id;
    const host = $('artifactPreview');
    if (!host) return;
    host.hidden = false;
    host.replaceChildren();
    setArtifactSectionPreviewing(true);
    const head = document.createElement('div');
    head.className = 'artifact-preview-head';
    const title = document.createElement('span');
    title.textContent = file.filename;
    const link = document.createElement('a');
    link.textContent = lang === 'zh' ? '导出下载' : 'Export';
    link.href = '/api/files/' + encodeURIComponent(file.file_id) + '/raw';
    link.download = file.filename;
    link.addEventListener('click', async ev => {
      if (typeof window.ccodeExportFile !== 'function') return;
      ev.preventDefault();
      try {
        const r = await fetch(link.href);
        if (!r.ok) throw Error('HTTP ' + r.status);
        await window.ccodeExportFile({ filename: file.filename, blob: await r.blob() });
      } catch (err) {
        toast((lang === 'zh' ? '导出失败：' : 'Export failed: ') + (err?.message || ''), 'err');
      }
    });
    const close = document.createElement('button');
    close.type = 'button';
    close.textContent = '×';
    close.setAttribute('aria-label', '关闭预览');
    close.addEventListener('click', () => { selected = null; host.hidden = true; setArtifactSectionPreviewing(false); });
    head.append(title, link, close);
    host.append(head);
    if (fileKind(file) === 'image') {
      const image = document.createElement('img');
      image.className = 'artifact-source-image';
      image.alt = file.filename;
      image.src = link.href;
      host.append(image);
    } else {
      const text = document.createElement('p');
      text.className = 'artifact-preview-content';
      text.textContent = lang === 'zh' ? '来源文件已选中，可下载查看或在对话中继续分析。' : 'Source selected. Download it or ask a question about it.';
      host.append(text);
    }
  }

  window.CcodeArtifacts = { collect, render, preview, previewSource, openCodeInSidebar, onTurnCompleted };
  function setup() {
    $('artifactPanelClose')?.addEventListener('click', closeRightbar);
    render();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', setup);
  else setup();
})();

/* Split-screen Code Viewer, inline diff review, and Composer Model/Mode picker. */
(function setupCodeViewer() {
  if (typeof document === 'undefined' || !document.addEventListener) return;
  const escHtml = globalThis.CCodeUtils?.esc || (typeof escapeStepHtml === 'function' ? escapeStepHtml : (s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))));
  const copyIconSvg = (typeof harnessIcons !== 'undefined' && harnessIcons.copy) || '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/></svg>';
  const CV_CHUNK_SIZE = 80;
  const REVIEW_CACHE_TTL_MS = 4000;

  const openTabs = [];
  let activeTabPath = null;
  let wrapLines = false;
  let diffMode = false;
  let splitDiff = false;
  let editMode = false;
  let fileBrowserOpen = false;
  let inspectOpen = false;
  let searchOpen = false;
  let searchMatches = [];
  let searchIndex = -1;
  let pendingReviewCache = null;
  let reviewListCache = { key: '', at: 0, tasks: null, inflight: null };

  function invalidateReviewCache() {
    reviewListCache = { key: '', at: 0, tasks: null, inflight: null };
  }

  function confirmDiscard(tab) {
    if (!tab?.dirty) return true;
    return confirm(lang === 'zh' ? `${tab.name} 有未保存的修改，确定放弃吗？` : `${tab.name} has unsaved changes. Discard them?`);
  }

  function restoreRightbarBody() {
    const rb = document.getElementById('rightbar');
    const drawer = document.getElementById('cvInspectDrawer');
    const body = drawer?.querySelector('.rb-body');
    if (rb && body) rb.appendChild(body);
  }

  function setInspectOpen(next) {
    const pane = document.getElementById('codeViewerPane');
    const drawer = pane?.querySelector('#cvInspectDrawer');
    const btn = pane?.querySelector('#cvInspectBtn');
    const rb = document.getElementById('rightbar');
    inspectOpen = !!next;
    if (btn) btn.classList.toggle('is-on', inspectOpen);
    if (!pane || !drawer) return;
    pane.classList.toggle('is-inspect', inspectOpen);
    drawer.hidden = !inspectOpen;
    if (inspectOpen) {
      window.CcodeArtifacts?.render();
      const body = rb?.querySelector('.rb-body');
      if (body) drawer.appendChild(body);
    } else {
      restoreRightbarBody();
    }
  }

  function findSavedDiff(filePath) {
    if (!filePath || typeof chatHistory === 'undefined' || !Array.isArray(chatHistory)) return '';
    for (let i = chatHistory.length - 1; i >= 0; i--) {
      const changes = chatHistory[i]?.activity?.changes || [];
      const match = changes.find(c => c.path === filePath || c.name === filePath || (c.path && filePath.endsWith('/' + c.name)));
      if (match?.diff) return match.diff;
    }
    return '';
  }

  function runCommandForFile(tab) {
    if (!tab?.path) return '';
    const ext = String(tab.name || '').split('.').pop().toLowerCase();
    const quoted = '"' + String(tab.path).replace(/"/g, '\\"') + '"';
    if (['cpp', 'cc', 'cxx'].includes(ext)) return `g++ -std=c++17 ${quoted} -o /tmp/ccode_run && /tmp/ccode_run`;
    if (ext === 'c') return `cc ${quoted} -o /tmp/ccode_run && /tmp/ccode_run`;
    if (ext === 'py') return `python3 ${quoted}`;
    if (['js', 'mjs'].includes(ext)) return `node ${quoted}`;
    if (ext === 'sh') return `bash ${quoted}`;
    return '';
  }

  function ensurePane() {
    let pane = document.getElementById('codeViewerPane');
    if (pane) return pane;
    const host = document.querySelector('.app-body') || document.querySelector('.app');
    if (!host) return null;
    pane = document.createElement('aside');
    pane.id = 'codeViewerPane';
    pane.className = 'code-viewer no-wrap';
    pane.setAttribute('aria-label', 'Code viewer');
    pane.hidden = true;
    const savedWidth = (() => { try { return localStorage.getItem('ccode.cv.width'); } catch { return ''; } })();
    if (savedWidth) pane.style.setProperty('--cv-w', savedWidth);
    pane.innerHTML =
      '<div class="cv-resizer-x" id="cvResizerX" title="拖动调整宽度"></div>' +
      '<div class="cv-tabbar">' +
        '<div class="cv-tabs" id="cvTabs" role="tablist"></div>' +
        '<div class="cv-win-actions">' +
          '<button type="button" class="cv-btn" id="cvFilesBtn" title="浏览项目文件" aria-label="浏览项目文件"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg></button>' +
          '<button type="button" class="cv-btn" id="cvInspectBtn" title="产物与来源" aria-label="产物与来源"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/></svg></button>' +
          '<button type="button" class="cv-btn" id="cvSearchBtn" title="查找 / 跳转行 (⌘F)" aria-label="查找"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="20" y1="20" x2="16.65" y2="16.65"/></svg></button>' +
          '<button type="button" class="cv-btn" id="cvTermToggleBtn" title="切换终端 (⌘J)" aria-label="切换终端"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg></button>' +
          '<button type="button" class="cv-btn" id="cvExpandBtn" title="切换宽屏视图" aria-label="切换宽屏视图"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg></button>' +
          '<button type="button" class="cv-btn" id="cvCloseBtn" title="关闭代码视图" aria-label="关闭代码视图">×</button>' +
        '</div>' +
      '</div>' +
      '<div class="cv-file-drawer" id="cvFileDrawer" hidden></div>' +
      '<div class="cv-inspect-drawer" id="cvInspectDrawer" hidden></div>' +
      '<div class="cv-search-bar" id="cvSearchBar" hidden>' +
        '<input type="text" class="cv-search-input" id="cvSearchInput" placeholder="查找文本，或输入 :行号 跳转…" aria-label="查找或跳转行" />' +
        '<span class="cv-search-count" id="cvSearchCount">0/0</span>' +
        '<button type="button" class="cv-btn" id="cvSearchPrev" title="上一个">↑</button>' +
        '<button type="button" class="cv-btn" id="cvSearchNext" title="下一个">↓</button>' +
        '<button type="button" class="cv-btn" id="cvSearchClose" title="关闭查找">×</button>' +
      '</div>' +
      '<div class="cv-subbar">' +
        '<div class="cv-breadcrumbs" id="cvBreadcrumbs"></div>' +
        '<div class="cv-toolbar">' +
          '<button type="button" class="cv-pill-btn" id="cvRunBtn" hidden title="在终端运行" aria-label="在终端运行">▶ 运行</button>' +
          '<button type="button" class="cv-pill-btn" id="cvDiffBtn" hidden title="查看变更 Diff" aria-label="查看变更 Diff">Diff</button>' +
          '<button type="button" class="cv-pill-btn" id="cvSplitDiffBtn" hidden title="切换分栏 Diff" aria-label="切换分栏 Diff">分栏</button>' +
          '<button type="button" class="cv-pill-btn is-accept" id="cvAcceptBtn" hidden title="接受此文件变更" aria-label="接受此文件变更">采用</button>' +
          '<button type="button" class="cv-pill-btn is-revert" id="cvRevertBtn" hidden title="撤销此文件变更" aria-label="撤销此文件变更">撤销</button>' +
          '<button type="button" class="cv-pill-btn" id="cvEditBtn" title="编辑文件" aria-label="编辑文件">编辑</button>' +
          '<button type="button" class="cv-pill-btn is-save" id="cvSaveBtn" hidden title="保存 (⌘S)" aria-label="保存">保存</button>' +
          '<button type="button" class="cv-btn" id="cvCopyBtn" title="复制文件内容" aria-label="复制文件内容">' + copyIconSvg + '</button>' +
          '<button type="button" class="cv-btn" id="cvReloadBtn" title="刷新文件" aria-label="刷新文件"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg></button>' +
          '<button type="button" class="cv-btn" id="cvWrapBtn" title="自动换行" aria-label="自动换行"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><line x1="3" y1="6" x2="21" y2="6"/><path d="M3 12h15a3 3 0 1 1 0 6h-4"/><polyline points="16 16 14 18 16 20"/><line x1="3" y1="18" x2="10" y2="18"/></svg></button>' +
        '</div>' +
      '</div>' +
      '<div class="cv-code-scroll" id="cvCodeScroll"><div class="cv-lines" id="cvLines"></div><textarea class="cv-editor" id="cvEditor" spellcheck="false" hidden></textarea></div>';
    host.appendChild(pane);

    // Single delegated click listener for line selection and quote-to-composer.
    const linesHost = pane.querySelector('#cvLines');
    linesHost.addEventListener('click', ev => {
      const row = ev.target.closest('.cv-line');
      if (!row || !linesHost.contains(row)) return;
      const prev = linesHost.querySelector('.cv-line.is-selected');
      if (prev && prev !== row) prev.classList.remove('is-selected');
      row.classList.add('is-selected');
      if (ev.target.closest('.cv-ln-add')) {
        const ln = Number(row.dataset.line || 0);
        const current = openTabs.find(t => t.path === activeTabPath);
        if (current && ln > 0 && typeof quoteToComposer === 'function') {
          const lineText = current._lines ? (current._lines[ln - 1] ?? '') : (row.querySelector('.cv-code')?.textContent || '');
          quoteToComposer(`${current.name}#L${ln}: ${lineText}`);
        }
      }
    });

    async function loadFileBrowser() {
      const drawer = pane.querySelector('#cvFileDrawer');
      if (!drawer) return;
      drawer.innerHTML = '<div class="cv-fd-empty">' + (lang === 'zh' ? '正在读取项目文件…' : 'Loading workspace files…') + '</div>';
      try {
        const folderPath = window.ccodeFolderPath?.() || '.';
        const r = await fetch('/api/folders/read', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({path: folderPath, session_id: typeof conversationId === 'string' && conversationId ? conversationId : 'default', offset: 0})
        });
        const data = await r.json();
        const files = (data.entries || []).filter(e => e.kind === 'file').slice(0, 80);
        if (!files.length) {
          drawer.innerHTML = '<div class="cv-fd-empty">' + (lang === 'zh' ? '当前目录暂无文本文件' : 'No text files found') + '</div>';
          return;
        }
        const frag = document.createDocumentFragment();
        for (const entry of files) {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'cv-fd-item';
          const name = entry.path.split('/').pop() || entry.path;
          const full = (data.path ? data.path.replace(/\/$/, '') + '/' : '') + entry.path;
          btn.innerHTML = changeFileIcon(name) + '<span class="cv-fd-name">' + escHtml(entry.path) + '</span>';
          btn.addEventListener('click', () => {
            fileBrowserOpen = false;
            drawer.hidden = true;
            pane.querySelector('#cvFilesBtn')?.classList.remove('is-on');
            openFile(full);
          });
          frag.appendChild(btn);
        }
        drawer.replaceChildren(frag);
      } catch {
        drawer.innerHTML = '<div class="cv-fd-empty">' + (lang === 'zh' ? '无法读取目录' : 'Failed to load folder') + '</div>';
      }
    }

    async function saveActiveEditor() {
      const current = openTabs.find(t => t.path === activeTabPath);
      const editor = pane.querySelector('#cvEditor');
      if (!current || !editor) return;
      const nextContent = editor.value;
      try {
        const r = await fetch('/api/file-save', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({path: current.path, content: nextContent, conversation_id: typeof conversationId === 'string' ? conversationId : null})
        });
        if (!r.ok) throw new Error(await r.text());
        current.content = nextContent;
        current._lines = null;
        current.dirty = false;
        delete current.draftContent;
        editMode = false;
        renderActiveTab();
        if (typeof toast === 'function') toast(lang === 'zh' ? '已保存 ' + current.name : 'Saved ' + current.name, 'ok');
      } catch (err) {
        if (typeof toast === 'function') toast((lang === 'zh' ? '保存失败: ' : 'Save failed: ') + (err?.message || ''), 'err');
      }
    }

    function applySearch(query) {
      const linesEl = pane.querySelector('#cvLines');
      const countEl = pane.querySelector('#cvSearchCount');
      if (!linesEl) return;
      linesEl.querySelectorAll('.cv-line.is-search-match, .cv-line.is-search-current').forEach(el => {
        el.classList.remove('is-search-match', 'is-search-current');
      });
      searchMatches = [];
      searchIndex = -1;
      const q = String(query || '').trim();
      if (q.startsWith(':')) {
        const ln = parseInt(q.slice(1), 10);
        if (ln > 0) {
          const row = linesEl.querySelector(`.cv-line[data-line="${ln}"]`);
          if (row) {
            row.classList.add('is-search-current');
            row.scrollIntoView({block: 'center', behavior: 'smooth'});
            if (countEl) countEl.textContent = 'L' + ln;
            return;
          }
        }
        if (countEl) countEl.textContent = '0/0';
        return;
      }
      if (!q) {
        if (countEl) countEl.textContent = '0/0';
        return;
      }
      const needle = q.toLowerCase();
      linesEl.querySelectorAll('.cv-line').forEach(row => {
        const txt = row.querySelector('.cv-code')?.textContent || '';
        if (txt.toLowerCase().includes(needle)) {
          row.classList.add('is-search-match');
          searchMatches.push(row);
        }
      });
      if (searchMatches.length) {
        searchIndex = 0;
        searchMatches[0].classList.add('is-search-current');
        searchMatches[0].scrollIntoView({block: 'center', behavior: 'smooth'});
      }
      if (countEl) countEl.textContent = searchMatches.length ? `${searchIndex + 1}/${searchMatches.length}` : '0/0';
    }

    function stepSearch(delta) {
      const countEl = pane.querySelector('#cvSearchCount');
      if (!searchMatches.length) return;
      searchMatches[searchIndex]?.classList.remove('is-search-current');
      searchIndex = (searchIndex + delta + searchMatches.length) % searchMatches.length;
      const row = searchMatches[searchIndex];
      row.classList.add('is-search-current');
      row.scrollIntoView({block: 'center', behavior: 'smooth'});
      if (countEl) countEl.textContent = `${searchIndex + 1}/${searchMatches.length}`;
    }

    function toggleSearchBar(force) {
      const bar = pane.querySelector('#cvSearchBar');
      const inp = pane.querySelector('#cvSearchInput');
      const btn = pane.querySelector('#cvSearchBtn');
      searchOpen = typeof force === 'boolean' ? force : !searchOpen;
      if (bar) bar.hidden = !searchOpen;
      if (btn) btn.classList.toggle('is-on', searchOpen);
      if (searchOpen && inp) {
        setInspectOpen(false);
        requestAnimationFrame(() => { inp.focus(); inp.select(); });
      } else {
        applySearch('');
      }
    }

    async function applyInlineReview(action) {
      if (!pendingReviewCache?.taskId || !pendingReviewCache?.relPath) return;
      if (action === 'revert' && !confirm(lang === 'zh' ? `撤销 ${pendingReviewCache.relPath} 的本次变更？` : `Revert changes to ${pendingReviewCache.relPath}?`)) return;
      try {
        const q = new URLSearchParams();
        if (typeof conversationId === 'string' && conversationId) q.set('conversation_id', conversationId);
        const root = window.ccodeFolderPath?.();
        if (root) q.set('root', root);
        const r = await fetch(`/api/studio/tasks/${encodeURIComponent(pendingReviewCache.taskId)}/review?` + q.toString(), {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action, paths: [pendingReviewCache.relPath]})
        });
        if (!r.ok) throw new Error(await r.text());
        pendingReviewCache = null;
        invalidateReviewCache();
        pane.querySelector('#cvAcceptBtn').hidden = true;
        pane.querySelector('#cvRevertBtn').hidden = true;
        if (action === 'revert' && activeTabPath) await openFile(activeTabPath, {forceReload: true});
        if (typeof toast === 'function') toast(action === 'accept' ? (lang === 'zh' ? '已接受文件变更' : 'Accepted changes') : (lang === 'zh' ? '已撤销文件变更' : 'Reverted changes'), 'ok');
      } catch (err) {
        if (typeof toast === 'function') toast((lang === 'zh' ? '审阅操作失败: ' : 'Review failed: ') + (err?.message || ''), 'err');
      }
    }

    pane.querySelector('#cvFilesBtn').addEventListener('click', ev => {
      fileBrowserOpen = !fileBrowserOpen;
      ev.currentTarget.classList.toggle('is-on', fileBrowserOpen);
      const drawer = pane.querySelector('#cvFileDrawer');
      drawer.hidden = !fileBrowserOpen;
      if (fileBrowserOpen) loadFileBrowser();
    });
    pane.querySelector('#cvInspectBtn').addEventListener('click', () => setInspectOpen(!inspectOpen));
    pane.querySelector('#cvSearchBtn').addEventListener('click', () => toggleSearchBar());
    pane.querySelector('#cvSearchInput').addEventListener('input', ev => applySearch(ev.target.value));
    pane.querySelector('#cvSearchInput').addEventListener('keydown', ev => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        if (ev.target.value.trim().startsWith(':')) applySearch(ev.target.value);
        else stepSearch(ev.shiftKey ? -1 : 1);
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        toggleSearchBar(false);
      }
    });
    pane.querySelector('#cvSearchPrev').addEventListener('click', () => stepSearch(-1));
    pane.querySelector('#cvSearchNext').addEventListener('click', () => stepSearch(1));
    pane.querySelector('#cvSearchClose').addEventListener('click', () => toggleSearchBar(false));
    pane.querySelector('#cvEditBtn').addEventListener('click', () => {
      editMode = !editMode;
      diffMode = false;
      setInspectOpen(false);
      renderActiveTab();
    });
    pane.querySelector('#cvSaveBtn').addEventListener('click', saveActiveEditor);
    pane.querySelector('#cvAcceptBtn').addEventListener('click', () => applyInlineReview('accept'));
    pane.querySelector('#cvRevertBtn').addEventListener('click', () => applyInlineReview('revert'));
    pane.querySelector('#cvEditor').addEventListener('input', ev => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!current) return;
      current.draftContent = ev.target.value;
      const dirty = ev.target.value !== String(current.content || '');
      if (dirty !== !!current.dirty) {
        current.dirty = dirty;
        const activeTabEl = pane.querySelector('.cv-tab.is-active .cv-tab-dirty');
        if (activeTabEl) activeTabEl.hidden = !dirty;
      }
    });
    pane.querySelector('#cvEditor').addEventListener('keydown', ev => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 's') {
        ev.preventDefault();
        saveActiveEditor();
      }
    });
    const resizerX = pane.querySelector('#cvResizerX');
    resizerX.addEventListener('mousedown', ev => {
      ev.preventDefault();
      const bodyRect = host.getBoundingClientRect();
      const onMove = moveEv => {
        const w = Math.max(320, Math.min(bodyRect.width * 0.72, bodyRect.right - moveEv.clientX));
        const pct = ((w / bodyRect.width) * 100).toFixed(1) + '%';
        pane.classList.remove('is-wide');
        pane.style.setProperty('--cv-w', pct);
        try { localStorage.setItem('ccode.cv.width', pct); } catch {}
      };
      const onUp = () => {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
      };
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    });
    pane.querySelector('#cvTermToggleBtn').addEventListener('click', () => {
      if (typeof toggleTerminal === 'function') toggleTerminal();
    });
    pane.querySelector('#cvRunBtn').addEventListener('click', () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      const cmd = runCommandForFile(current);
      if (!cmd) return;
      if (typeof toggleTerminal === 'function') toggleTerminal(true);
      const termInput = document.getElementById('termInput');
      const termRun = document.getElementById('termRunBtn');
      if (termInput && termRun) {
        termInput.value = cmd;
        termRun.click();
      }
    });
    pane.querySelector('#cvDiffBtn').addEventListener('click', () => {
      diffMode = !diffMode;
      renderActiveTab();
    });
    pane.querySelector('#cvSplitDiffBtn').addEventListener('click', () => {
      splitDiff = !splitDiff;
      renderActiveTab();
    });
    pane.querySelector('#cvCloseBtn').addEventListener('click', closeViewer);
    pane.querySelector('#cvExpandBtn').addEventListener('click', () => {
      pane.style.removeProperty('--cv-w');
      pane.classList.toggle('is-wide');
    });
    pane.querySelector('#cvCopyBtn').addEventListener('click', () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (current && typeof copyText === 'function') {
        copyText(current.content || '');
        if (typeof toast === 'function') toast(lang === 'zh' ? '已复制文件内容' : 'Copied file contents', 'ok');
      }
    });
    pane.querySelector('#cvReloadBtn').addEventListener('click', () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!confirmDiscard(current)) return;
      if (current) { current.dirty = false; delete current.draftContent; }
      if (activeTabPath) openFile(activeTabPath, {forceReload: true});
    });
    pane.querySelector('#cvWrapBtn').addEventListener('click', ev => {
      wrapLines = !wrapLines;
      ev.currentTarget.classList.toggle('is-on', wrapLines);
      pane.classList.toggle('no-wrap', !wrapLines);
    });
    return pane;
  }

  function syncTerminalPlacement() {
    const pane = document.getElementById('codeViewerPane');
    const termDrawer = document.getElementById('terminalDrawer');
    const inputArea = document.getElementById('inputArea');
    if (!termDrawer) return;
    if (pane && !pane.hidden) {
      if (termDrawer.parentElement !== pane) {
        pane.appendChild(termDrawer);
        const savedH = (() => { try { return localStorage.getItem('ccode.term.height'); } catch { return ''; } })();
        if (savedH) termDrawer.style.height = savedH;
        if (!termDrawer.querySelector('.cv-resizer-y')) {
          const resizerY = document.createElement('div');
          resizerY.className = 'cv-resizer-y';
          resizerY.title = '拖动调整终端高度';
          resizerY.addEventListener('mousedown', ev => {
            ev.preventDefault();
            const paneRect = pane.getBoundingClientRect();
            const onMove = moveEv => {
              const h = Math.max(110, Math.min(paneRect.height * 0.68, paneRect.bottom - moveEv.clientY));
              const px = Math.round(h) + 'px';
              termDrawer.style.height = px;
              try { localStorage.setItem('ccode.term.height', px); } catch {}
            };
            const onUp = () => {
              document.removeEventListener('mousemove', onMove);
              document.removeEventListener('mouseup', onUp);
            };
            document.addEventListener('mousemove', onMove);
            document.addEventListener('mouseup', onUp);
          });
          termDrawer.prepend(resizerY);
        }
      }
      const hasCode = !!(activeTabPath && openTabs.some(t => t.path === activeTabPath));
      pane.classList.toggle('is-terminal-only', !hasCode && !termDrawer.hidden);
    } else if (inputArea && termDrawer.parentElement !== inputArea.parentElement) {
      inputArea.after(termDrawer);
    }
  }

  function renderTerminalOnlyHeader(pane) {
    const tabsEl = pane.querySelector('#cvTabs');
    if (!tabsEl) return;
    tabsEl.innerHTML =
      '<div class="cv-tab is-active" role="tab">' +
        '<span class="hc-icon ext-cfg" aria-hidden="true">&gt;_</span>' +
        '<span class="cv-tab-name">' + (lang === 'zh' ? '终端' : 'Terminal') + '</span>' +
      '</div>';
  }

  function syncTerminalPane(isOpen) {
    const pane = ensurePane();
    if (!pane) return;
    const hasCode = !!(activeTabPath && openTabs.some(t => t.path === activeTabPath));
    if (isOpen) {
      if (typeof closeRightbar === 'function') closeRightbar();
      pane.hidden = false;
      document.body.classList.add('code-viewer-open');
      if (!hasCode) renderTerminalOnlyHeader(pane);
      syncTerminalPlacement();
    } else {
      syncTerminalPlacement();
      if (!hasCode) closeViewer();
    }
  }

  function toggleWorkspacePane() {
    const pane = ensurePane();
    if (!pane) return;
    if (!pane.hidden) {
      if (typeof toggleTerminal === 'function' && typeof termOpen !== 'undefined' && termOpen) {
        toggleTerminal(false);
      }
      closeViewer();
      return;
    }
    if (openTabs.length) {
      activeTabPath ||= openTabs.at(-1).path;
      renderActiveTab();
    } else if (typeof toggleTerminal === 'function') {
      toggleTerminal(true);
    } else {
      pane.hidden = false;
      document.body.classList.add('code-viewer-open');
      renderTerminalOnlyHeader(pane);
    }
  }

  function closeViewer() {
    setInspectOpen(false);
    const pane = document.getElementById('codeViewerPane');
    if (pane) {
      pane.hidden = true;
      pane.classList.remove('is-terminal-only');
    }
    document.body.classList.remove('code-viewer-open');
    const termDrawer = document.getElementById('terminalDrawer');
    if (termDrawer && !termDrawer.hidden && typeof toggleTerminal === 'function') {
      toggleTerminal(false);
    }
    syncTerminalPlacement();
  }

  function renderSplitDiff(linesEl, diffText) {
    const raw = String(diffText || '').split('\n');
    const pairs = [];
    let dels = [];
    let adds = [];
    const flush = () => {
      const n = Math.max(dels.length, adds.length);
      for (let i = 0; i < n; i++) {
        pairs.push({left: dels[i] ?? null, right: adds[i] ?? null, kind: 'change'});
      }
      dels = [];
      adds = [];
    };
    for (const line of raw) {
      if (line.startsWith('---') || line.startsWith('+++')) continue;
      if (line.startsWith('@@')) {
        flush();
        pairs.push({hunk: line});
      } else if (line.startsWith('-')) {
        dels.push(line.slice(1));
      } else if (line.startsWith('+')) {
        adds.push(line.slice(1));
      } else {
        flush();
        const ctx = line.startsWith(' ') ? line.slice(1) : line;
        pairs.push({left: ctx, right: ctx, kind: 'ctx'});
      }
    }
    flush();
    const wrap = document.createElement('div');
    wrap.className = 'cv-diff-split';
    let lnum = 0, rnum = 0;
    let html = '';
    for (const p of pairs) {
      if (p.hunk) {
        html += '<div class="cv-diff-split-hunk">' + escHtml(p.hunk) + '</div>';
        continue;
      }
      const leftCls = p.kind === 'change' && p.left !== null ? ' is-diff-del' : '';
      const rightCls = p.kind === 'change' && p.right !== null ? ' is-diff-add' : '';
      const lnL = p.left !== null ? ++lnum : '';
      const lnR = p.right !== null ? ++rnum : '';
      html +=
        `<div class="cv-diff-split-row">` +
        `<div class="cv-diff-cell${leftCls}"><span class="cv-ln">${lnL}</span><span class="cv-code">${p.left === null ? '' : (escHtml(p.left) || ' ')}</span></div>` +
        `<div class="cv-diff-cell${rightCls}"><span class="cv-ln">${lnR}</span><span class="cv-code">${p.right === null ? '' : (escHtml(p.right) || ' ')}</span></div>` +
        `</div>`;
    }
    wrap.innerHTML = html;
    linesEl.replaceChildren(wrap);
  }

  async function fetchReviewTasksCached() {
    const q = new URLSearchParams();
    if (typeof conversationId === 'string' && conversationId) q.set('conversation_id', conversationId);
    const root = window.ccodeFolderPath?.();
    if (root) q.set('root', root);
    const key = q.toString();
    const now = Date.now();
    if (reviewListCache.tasks && reviewListCache.key === key && now - reviewListCache.at < REVIEW_CACHE_TTL_MS) {
      return reviewListCache.tasks;
    }
    if (reviewListCache.inflight && reviewListCache.key === key) {
      return reviewListCache.inflight;
    }
    const req = (async () => {
      const r = await fetch('/api/studio/tasks' + (key ? '?' + key : ''));
      if (!r.ok) return [];
      const data = await r.json();
      const list = Array.isArray(data.tasks) ? data.tasks : [];
      reviewListCache = { key, at: Date.now(), tasks: list, inflight: null };
      return list;
    })();
    reviewListCache = { key, at: now, tasks: reviewListCache.tasks, inflight: req };
    try { return await req; }
    catch { reviewListCache.inflight = null; return []; }
  }

  async function refreshPendingReview(pane, current) {
    const acceptBtn = pane.querySelector('#cvAcceptBtn');
    const revertBtn = pane.querySelector('#cvRevertBtn');
    if (!acceptBtn || !revertBtn) return;
    acceptBtn.hidden = true;
    revertBtn.hidden = true;
    pendingReviewCache = null;
    if (!current?.path) return;
    try {
      const tasks = await fetchReviewTasksCached();
      const activePath = String(current.path);
      for (const task of tasks) {
        if (task.status === 'running' || !Array.isArray(task.changes)) continue;
        const match = task.changes.find(c => {
          const state = c.review || task.review;
          if (state !== 'pending') return false;
          return activePath === c.path || activePath.endsWith('/' + c.path);
        });
        if (match && activeTabPath === current.path) {
          pendingReviewCache = {taskId: task.id, relPath: match.path};
          acceptBtn.hidden = false;
          revertBtn.hidden = !!task.overlap;
          return;
        }
      }
    } catch {}
  }

  function renderActiveTab(options = {}) {
    const pane = ensurePane();
    if (!pane) return;
    const current = openTabs.find(t => t.path === activeTabPath);
    if (!current) { closeViewer(); return; }
    if (typeof closeRightbar === 'function') closeRightbar();
    setInspectOpen(false);
    pane.hidden = false;
    document.body.classList.add('code-viewer-open');
    syncTerminalPlacement();

    const tabsEl = pane.querySelector('#cvTabs');
    const tabFrag = document.createDocumentFragment();
    for (const tab of openTabs) {
      const btn = document.createElement('div');
      btn.className = 'cv-tab' + (tab.path === activeTabPath ? ' is-active' : '');
      btn.setAttribute('role', 'tab');
      btn.innerHTML = changeFileIcon(tab.name) + '<span class="cv-tab-name">' + escHtml(tab.name) + '</span><span class="cv-tab-dirty"' + (tab.dirty ? '' : ' hidden') + '>•</span>';
      const close = document.createElement('button');
      close.type = 'button';
      close.className = 'cv-tab-close';
      close.textContent = '×';
      close.addEventListener('click', ev => {
        ev.stopPropagation();
        if (!confirmDiscard(tab)) return;
        const idx = openTabs.findIndex(t => t.path === tab.path);
        if (idx >= 0) openTabs.splice(idx, 1);
        if (activeTabPath === tab.path) activeTabPath = openTabs.at(-1)?.path || null;
        renderActiveTab();
      });
      btn.appendChild(close);
      btn.addEventListener('click', () => {
        if (tab.path === activeTabPath) return;
        const cur = openTabs.find(t => t.path === activeTabPath);
        if (editMode && cur?.dirty && !confirmDiscard(cur)) return;
        if (cur?.dirty) { cur.dirty = false; delete cur.draftContent; }
        editMode = false;
        activeTabPath = tab.path;
        renderActiveTab();
      });
      tabFrag.appendChild(btn);
    }
    tabsEl.replaceChildren(tabFrag);

    const crumbsEl = pane.querySelector('#cvBreadcrumbs');
    const cleanCrumbPath = shortDirPath(current.path || '');
    const parts = cleanCrumbPath ? cleanCrumbPath.split('/').filter(Boolean).slice(-4) : (current.breadcrumbs?.length ? current.breadcrumbs : current.path.split('/').filter(Boolean).slice(-4));
    crumbsEl.innerHTML = parts.map((part, i) => {
      if (i === parts.length - 1) {
        return '<span class="cv-crumb is-file">' + changeFileIcon(part) + '<span>' + escHtml(part) + '</span></span>';
      }
      return '<span class="cv-crumb">' + escHtml(part) + '</span><span class="cv-crumb-sep">›</span>';
    }).join('');

    const ext = String(current.name || '').split('.').pop().toLowerCase();
    const diffText = current.diff || findSavedDiff(current.path);
    const diffBtn = pane.querySelector('#cvDiffBtn');
    const splitBtn = pane.querySelector('#cvSplitDiffBtn');
    const runBtn = pane.querySelector('#cvRunBtn');
    const editBtn = pane.querySelector('#cvEditBtn');
    const saveBtn = pane.querySelector('#cvSaveBtn');
    const editorEl = pane.querySelector('#cvEditor');
    const linesEl = pane.querySelector('#cvLines');
    if (diffBtn) {
      diffBtn.hidden = !diffText;
      diffBtn.classList.toggle('is-on', !!diffText && diffMode);
    }
    if (splitBtn) {
      splitBtn.hidden = !(diffText && diffMode);
      splitBtn.classList.toggle('is-on', splitDiff);
    }
    if (runBtn) {
      runBtn.hidden = !runCommandForFile(current);
    }
    if (editBtn) {
      editBtn.classList.toggle('is-on', editMode);
      editBtn.textContent = editMode ? (lang === 'zh' ? '预览' : 'View') : (lang === 'zh' ? '编辑' : 'Edit');
    }
    if (saveBtn) saveBtn.hidden = !editMode;
    refreshPendingReview(pane, current);
    if (editorEl && linesEl) {
      editorEl.hidden = !editMode;
      linesEl.hidden = editMode;
      if (editMode) {
        editorEl.value = String(current.draftContent ?? current.content ?? '');
        requestAnimationFrame(() => editorEl.focus());
        return;
      }
    }

    if (diffText && diffMode) {
      if (splitDiff) {
        renderSplitDiff(linesEl, diffText);
        return;
      }
      const diffLines = String(diffText).split('\n');
      const diffFrag = document.createDocumentFragment();
      for (let start = 0; start < diffLines.length; start += CV_CHUNK_SIZE) {
        const chunk = document.createElement('div');
        chunk.className = 'cv-chunk';
        let chunkHtml = '';
        const end = Math.min(diffLines.length, start + CV_CHUNK_SIZE);
        for (let idx = start; idx < end; idx++) {
          const lineText = diffLines[idx];
          const kind = lineText.startsWith('+') && !lineText.startsWith('+++') ? ' is-diff-add'
            : lineText.startsWith('-') && !lineText.startsWith('---') ? ' is-diff-del'
            : lineText.startsWith('@@') ? ' is-diff-hunk' : '';
          chunkHtml += '<div class="cv-line' + kind + '"><span class="cv-ln">' + (idx + 1) + '</span><span class="cv-code">' + (escHtml(lineText) || ' ') + '</span></div>';
        }
        chunk.innerHTML = chunkHtml;
        diffFrag.appendChild(chunk);
      }
      linesEl.replaceChildren(diffFrag);
      return;
    }

    const rawLines = current._lines || (current._lines = String(current.content || '').split('\n'));
    const startLine = options.startLine ?? current.startLine ?? null;
    const endLine = options.endLine ?? current.endLine ?? startLine;
    const frag = document.createDocumentFragment();
    for (let start = 0; start < rawLines.length; start += CV_CHUNK_SIZE) {
      const chunk = document.createElement('div');
      chunk.className = 'cv-chunk';
      let chunkHtml = '';
      const end = Math.min(rawLines.length, start + CV_CHUNK_SIZE);
      for (let idx = start; idx < end; idx++) {
        const ln = idx + 1;
        const lineText = rawLines[idx];
        const inRange = startLine && ln >= startLine && ln <= (endLine || startLine);
        chunkHtml +=
          '<div class="cv-line' + (inRange ? ' is-highlighted' : '') + '" data-line="' + ln + '">' +
            '<span class="cv-ln">' + ln + '</span>' +
            '<button type="button" class="cv-ln-add" title="引用第 ' + ln + ' 行" aria-label="引用第 ' + ln + ' 行">+</button>' +
            '<span class="cv-code">' + (highlightCodeLine(lineText, ext) || ' ') + '</span>' +
          '</div>';
      }
      chunk.innerHTML = chunkHtml;
      frag.appendChild(chunk);
    }
    linesEl.replaceChildren(frag);

    if (startLine) {
      requestAnimationFrame(() => {
        const targetRow = linesEl.querySelector(`.cv-line[data-line="${startLine}"]`);
        targetRow?.scrollIntoView({block: 'center', behavior: 'smooth'});
      });
    }
  }

  async function openFile(rawPath, options = {}) {
    if (!rawPath) return;
    if (options.diff !== undefined) diffMode = false;
    const existing = openTabs.find(t => t.path === rawPath || t.name === rawPath);
    if (existing && !options.forceReload) {
      activeTabPath = existing.path;
      if (options.diff) existing.diff = options.diff;
      if (options.startLine) { existing.startLine = options.startLine; existing.endLine = options.endLine; }
      if (!options.silent || !document.getElementById('codeViewerPane')?.hidden) renderActiveTab(options);
      return;
    }
    try {
      const q = new URLSearchParams({path: rawPath});
      if (typeof conversationId === 'string' && conversationId) q.set('conversation_id', conversationId);
      const r = await fetch('/api/file-view?' + q.toString());
      if (!r.ok) return;
      const data = await r.json();
      const idx = openTabs.findIndex(t => t.path === data.path);
      const entry = {...data, _lines: null, diff: options.diff || '', startLine: options.startLine || null, endLine: options.endLine || null};
      if (idx >= 0) openTabs[idx] = entry;
      else openTabs.push(entry);
      activeTabPath = data.path;
      renderActiveTab(options);
    } catch {}
  }

  if (typeof window !== 'undefined') {
    window.ccodeOpenFile = openFile;
    window.ccodeCloseCodeViewer = closeViewer;
    window.ccodeSyncTerminalPane = syncTerminalPane;
    window.ccodeToggleWorkspacePane = toggleWorkspacePane;
    window.ccodeInvalidateReviewCache = invalidateReviewCache;
    window.ccodeOpenInspectPane = () => {
      const pane = ensurePane();
      if (!pane) return;
      pane.hidden = false;
      document.body.classList.add('code-viewer-open');
      setInspectOpen(true);
    };
  }
  document.addEventListener('keydown', ev => {
    if ((ev.metaKey || ev.ctrlKey) && !ev.shiftKey && !ev.altKey && ev.key.toLowerCase() === 'f') {
      const pane = document.getElementById('codeViewerPane');
      if (pane && !pane.hidden && !pane.classList.contains('is-terminal-only')) {
        ev.preventDefault();
        pane.querySelector('#cvSearchBtn')?.click();
      }
    }
  });
  document.addEventListener('click', ev => {
    const codeChip = ev.target.closest?.('code.md-file-code');
    if (codeChip) {
      const text = codeChip.cloneNode(true);
      text.querySelector('.md-file-badge')?.remove();
      const file = text.textContent.trim();
      if (file) openFile(file);
    }
  });
})();

(function setupComposerModelAndModeUI() {
  if (typeof document === 'undefined' || !document.addEventListener) return;
  const escHtml = globalThis.CCodeUtils?.esc || (typeof escapeStepHtml === 'function' ? escapeStepHtml : (s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))));
  const PRESET_MODELS = {
    ollama: ['qwen2.5:14b', 'qwen2.5-coder:14b', 'deepseek-r1:14b', 'llama3.1:8b', 'gemma3:12b'],
    openai: ['gpt-4o', 'gpt-4o-mini', 'o3-mini', 'gpt-4.1', 'gpt-4.1-mini'],
    deepseek: ['deepseek-chat', 'deepseek-reasoner'],
    groq: ['llama-3.3-70b-versatile', 'llama-3.1-8b-instant', 'qwen-qwq-32b'],
    custom: ['Gemini 4 Argon', 'claude-3-7-sonnet', 'gpt-4o', 'deepseek-chat', 'qwen2.5-coder-32b']
  };
  const PROVIDERS = [
    {id: 'ollama', label: 'Ollama'},
    {id: 'openai', label: 'OpenAI'},
    {id: 'deepseek', label: 'DeepSeek'},
    {id: 'groq', label: 'Groq'},
    {id: 'custom', label: 'Custom'}
  ];
  window.ccodeModelTier = localStorage.getItem('ccode.model_tier') || 'Medium';

  function ensureModelPop() {
    let pop = document.getElementById('modelPop');
    if (pop) return pop;
    const wrap = document.querySelector('.input-wrap');
    if (!wrap) return null;
    pop = document.createElement('div');
    pop.id = 'modelPop';
    pop.className = 'model-pop';
    pop.hidden = true;
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', 'Model selector');
    wrap.appendChild(pop);
    return pop;
  }

  function collectModelsForProvider(prov) {
    const items = [];
    const seen = new Set();
    const add = (name, running = false) => {
      const clean = String(name || '').trim();
      if (!clean || seen.has(clean)) return;
      seen.add(clean);
      items.push({name: clean, running});
    };
    if (prov === 'ollama') {
      const sel = document.getElementById('modelSelect');
      if (sel) {
        for (const opt of sel.options) {
          if (!opt.value) continue;
          add(opt.value, /\(running\)/i.test(opt.textContent || ''));
        }
      }
    }
    const current = typeof getModel === 'function' ? getModel() : '';
    if (prov === selectedProvider && current) add(current, false);
    for (const preset of PRESET_MODELS[prov] || []) add(preset, false);
    return items;
  }

  function selectProviderAndModel(prov, modelName) {
    const provSel = document.getElementById('providerSelect');
    if (prov && prov !== selectedProvider && provSel) {
      provSel.value = prov;
      provSel.dispatchEvent(new Event('change', {bubbles: true}));
    }
    if (modelName) {
      selectedModel = modelName;
      if (selectedProvider === 'ollama') {
        const sel = document.getElementById('modelSelect');
        if (sel) {
          if (![...sel.options].some(o => o.value === modelName)) {
            const opt = document.createElement('option');
            opt.value = modelName;
            opt.textContent = modelName;
            sel.appendChild(opt);
          }
          sel.value = modelName;
        }
      } else {
        const custom = document.getElementById('modelCustom');
        if (custom) custom.value = modelName;
      }
      if (typeof saveSettings === 'function') saveSettings();
      if (typeof updateModelBadge === 'function') updateModelBadge();
    }
  }

  function renderModelPop() {
    const pop = ensureModelPop();
    if (!pop) return;
    const currentModel = (typeof getModel === 'function' ? getModel() : '') || '';
    const models = collectModelsForProvider(selectedProvider);
    const tier = window.ccodeModelTier || 'Medium';
    pop.innerHTML =
      '<div class="mp-head">' +
        '<div class="mp-providers" role="tablist">' +
          PROVIDERS.map(p => `<button type="button" class="mp-prov${p.id === selectedProvider ? ' is-active' : ''}" data-mp-prov="${p.id}">${p.label}</button>`).join('') +
        '</div>' +
      '</div>' +
      '<div class="mp-custom-row">' +
        '<input type="text" class="mp-input" id="mpCustomInput" value="' + escHtml(currentModel) + '" placeholder="' + (lang === 'zh' ? '输入或选择模型名称…' : 'Type or pick a model…') + '" autocomplete="off" spellcheck="false">' +
        '<button type="button" class="mp-apply" id="mpApplyBtn">' + (lang === 'zh' ? '选用' : 'Use') + '</button>' +
      '</div>' +
      '<div class="mp-list" role="listbox">' +
        models.map(m => {
          const on = m.name === currentModel;
          return `<button type="button" class="mp-item${on ? ' is-selected' : ''}" data-mp-model="${escHtml(m.name)}">` +
            `<span class="mp-item-dot${m.running ? ' is-running' : ''}"></span>` +
            `<span class="mp-item-name">${escHtml(m.name)}</span>` +
            `<span class="mp-item-tier">${escHtml(tier)}</span>` +
            (on ? '<span class="mp-item-check">✓</span>' : '') +
          `</button>`;
        }).join('') +
      '</div>' +
      '<div class="mp-tier-bar">' +
        '<span class="mp-tier-label">' + (lang === 'zh' ? '推理强度' : 'Effort') + '</span>' +
        '<div class="mp-tiers">' +
          ['Low', 'Medium', 'High'].map(tName => `<button type="button" class="mp-tier-btn${tier === tName ? ' is-active' : ''}" data-mp-tier="${tName}">${tName}</button>`).join('') +
        '</div>' +
      '</div>' +
      '<div class="mp-foot">' +
        '<button type="button" class="mp-settings-link" id="mpOpenSettings">' +
          (lang === 'zh' ? '⚙ 模型接口与 API Key 设置 →' : '⚙ API Key & Provider Settings →') +
        '</button>' +
      '</div>';

    pop.querySelectorAll('[data-mp-prov]').forEach(btn => {
      btn.addEventListener('click', ev => {
        ev.stopPropagation();
        selectProviderAndModel(btn.dataset.mpProv, null);
        setTimeout(renderModelPop, 60);
      });
    });
    pop.querySelectorAll('[data-mp-model]').forEach(btn => {
      btn.addEventListener('click', ev => {
        ev.stopPropagation();
        selectProviderAndModel(selectedProvider, btn.dataset.mpModel);
        pop.hidden = true;
      });
    });
    pop.querySelectorAll('[data-mp-tier]').forEach(btn => {
      btn.addEventListener('click', ev => {
        ev.stopPropagation();
        const nextTier = btn.dataset.mpTier;
        window.ccodeModelTier = nextTier;
        try { localStorage.setItem('ccode.model_tier', nextTier); } catch {}
        if (typeof deepThink !== 'undefined') {
          deepThink = nextTier === 'High';
          try { localStorage.setItem('ccode.deepthink', deepThink ? '1' : '0'); } catch {}
          if (typeof applyDeepThink === 'function') applyDeepThink();
        }
        if (typeof updateModelBadge === 'function') updateModelBadge();
        renderModelPop();
      });
    });
    const applyCustom = () => {
      const val = pop.querySelector('#mpCustomInput')?.value.trim();
      if (val) {
        selectProviderAndModel(selectedProvider, val);
        pop.hidden = true;
      }
    };
    pop.querySelector('#mpApplyBtn')?.addEventListener('click', applyCustom);
    pop.querySelector('#mpCustomInput')?.addEventListener('keydown', ev => {
      if (ev.key === 'Enter') { ev.preventDefault(); applyCustom(); }
      if (ev.key === 'Escape') { ev.stopPropagation(); pop.hidden = true; }
    });
    pop.querySelector('#mpOpenSettings')?.addEventListener('click', () => {
      pop.hidden = true;
      if (typeof openSettings === 'function') openSettings(selectedProvider === 'ollama' ? 'modelSelect' : 'modelCustom');
    });
  }

  window.ccodeToggleModelPop = function(ev) {
    ev?.stopPropagation();
    const pop = ensureModelPop();
    if (!pop) return;
    if (!pop.hidden) { pop.hidden = true; return; }
    if (typeof hideTargetPop === 'function') hideTargetPop();
    if (typeof hideSlashMenu === 'function') hideSlashMenu();
    renderModelPop();
    pop.hidden = false;
  };

  function setupFooterLayout() {
    const foot = document.querySelector('.composer-foot');
    const attach = document.getElementById('attachBtn');
    const modelBtn = document.getElementById('composerModel');
    const sendBtn = document.getElementById('sendBtn');
    if (!foot || !attach || !modelBtn || !sendBtn) return;
    foot.prepend(attach, modelBtn);
    if (!document.getElementById('composerModePill')) {
      const modeBtn = document.createElement('button');
      modeBtn.type = 'button';
      modeBtn.id = 'composerModePill';
      modeBtn.className = 'cp-mode-pill';
      const syncModeLabel = () => {
        const termSel = document.getElementById('termPolicy');
        const isTurbo = termSel ? termSel.value === 'trust' : false;
        modeBtn.innerHTML =
          '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>' +
          '<span>' + (isTurbo ? 'Turbo' : 'Safe') + '</span>' +
          '<span class="cm-caret">⌄</span>';
        modeBtn.classList.toggle('is-turbo', isTurbo);
        modeBtn.title = isTurbo
          ? (lang === 'zh' ? 'Turbo 模式（自动执行终端命令，点击切换为需确认）' : 'Turbo mode (auto-run commands; click for Safe mode)')
          : (lang === 'zh' ? 'Safe 模式（敏感命令需确认，点击切换为 Turbo）' : 'Safe mode (confirm sensitive commands; click for Turbo)');
      };
      modeBtn.addEventListener('click', () => {
        const termSel = document.getElementById('termPolicy');
        if (!termSel) return;
        termSel.value = termSel.value === 'trust' ? 'safe' : 'trust';
        termSel.dispatchEvent(new Event('change', {bubbles: true}));
        syncModeLabel();
      });
      document.getElementById('termPolicy')?.addEventListener('change', syncModeLabel);
      syncModeLabel();
      sendBtn.before(modeBtn);
    }
    const termDrawer = document.getElementById('terminalDrawer');
    const inputArea = document.getElementById('inputArea');
    if (termDrawer && inputArea) {
      inputArea.after(termDrawer);
    }
    const topActions = document.querySelector('.topbar .agent-actions');
    const tbTerm = document.getElementById('tbTerminal');
    const tbSet = document.getElementById('tbSettings');
    if (topActions && tbTerm && tbSet) {
      if (!document.getElementById('tbWorkspacePane')) {
        const wsBtn = document.createElement('button');
        wsBtn.type = 'button';
        wsBtn.id = 'tbWorkspacePane';
        wsBtn.className = 'tb-btn';
        wsBtn.title = lang === 'zh' ? '代码与终端面板' : 'Code & Terminal Panel';
        wsBtn.setAttribute('aria-label', wsBtn.title);
        wsBtn.innerHTML = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2.5"/><line x1="12" y1="4" x2="12" y2="20"/></svg>';
        wsBtn.addEventListener('click', () => window.ccodeToggleWorkspacePane?.());
        const moreWrap = topActions.querySelector('.more-wrap');
        if (moreWrap) moreWrap.before(wsBtn, tbTerm, tbSet);
        else topActions.append(wsBtn, tbTerm, tbSet);
      }
    }
    const folderBtn = document.getElementById('attachFolderBtn');
    const folderBadge = document.querySelector('.folder-badge');
    const spacer = foot.querySelector('.cp-spacer');
    if (folderBtn) {
      if (!folderBtn.querySelector('svg')) {
        folderBtn.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg><span>' + (lang === 'zh' ? '文件夹' : 'Folder') + '</span>';
      }
      if (spacer) spacer.before(folderBtn);
    }
    if (folderBadge && spacer) spacer.before(folderBadge);
    const wsNav = document.querySelector('.workspace-nav');
    if (wsNav && !document.getElementById('navTools')) {
      const toolsNavBtn = document.createElement('button');
      toolsNavBtn.type = 'button';
      toolsNavBtn.className = 'wn-item';
      toolsNavBtn.id = 'navTools';
      toolsNavBtn.innerHTML =
        '<span class="wn-icon"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg></span>' +
        '<span data-i18n="tools">' + (lang === 'zh' ? '工具' : 'Tools') + '</span>';
      toolsNavBtn.addEventListener('click', () => {
        if (typeof openDrawer === 'function') openDrawer();
      });
      wsNav.appendChild(toolsNavBtn);
    }
    if (typeof updateModelBadge === 'function') updateModelBadge();
  }

  document.addEventListener('mousedown', ev => {
    const pop = document.getElementById('modelPop');
    if (!pop || pop.hidden) return;
    if (ev.target.closest('#modelPop') || ev.target.closest('#composerModel')) return;
    pop.hidden = true;
  });

  if (document.readyState !== 'complete') document.addEventListener('DOMContentLoaded', setupFooterLayout);
  else setupFooterLayout();
})();

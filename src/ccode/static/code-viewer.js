/* Split-screen Code Viewer, inline diff review, and Composer Model/Mode picker. */
(function setupCodeViewer() {
  if (typeof document === 'undefined' || !document.addEventListener) return;
  const escHtml = globalThis.CCodeUtils?.esc || (typeof escapeStepHtml === 'function' ? escapeStepHtml : (s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))));
  const copyIconSvg = (typeof harnessIcons !== 'undefined' && harnessIcons.copy) || '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/></svg>';
  const CV_CHUNK_SIZE = 80;
  const REVIEW_CACHE_TTL_MS = 4000;

  const openTabs = [];
  const DRAFT_STORAGE_KEY = 'ccode.editorDrafts.v1';
  const DRAFT_MAX_CHARS = 1500000;
  // Drafts persist safely per (conversationId, projectRoot) scope in localStorage with quota fallback.
  const draftGroups = new Map();
  const savedOpenTabPaths = new Map();
  const scopeKey = () => JSON.stringify([typeof conversationId === 'string' ? conversationId : '',
    window.ccodeFolderPath?.() || '']);
  const serializeDraftTab = tab => ({
    path: String(tab.path || ''),
    name: String(tab.name || String(tab.path || '').split(/[\\/]/).pop() || ''),
    kind: tab.kind || 'text',
    content: String(tab.content ?? ''),
    draftContent: String(tab.draftContent ?? tab.content ?? ''),
    revision: tab.revision ?? null,
    dirty: true,
    updatedAt: Number(tab.updatedAt || Date.now()),
  });
  function readPersistedDraftStore() {
    if (typeof localStorage === 'undefined') return {};
    try {
      const raw = localStorage.getItem(DRAFT_STORAGE_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
    } catch { return {}; }
  }
  function writePersistedDraftStore(store) {
    if (typeof localStorage === 'undefined') return false;
    const keysByAge = () => Object.keys(store).sort((a, b) => Number(store[a]?.updatedAt || 0) - Number(store[b]?.updatedAt || 0));
    try {
      let json = JSON.stringify(store);
      while (json.length > DRAFT_MAX_CHARS) {
        const oldest = keysByAge()[0];
        if (!oldest) break;
        delete store[oldest];
        json = JSON.stringify(store);
      }
      localStorage.setItem(DRAFT_STORAGE_KEY, json);
      return true;
    } catch {
      try {
        for (const k of keysByAge()) {
          delete store[k];
          try {
            localStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(store));
            return true;
          } catch {}
        }
      } catch {}
      return false;
    }
  }
  function persistScopeDrafts(scope, tabsList, activePath) {
    if (!scope || typeof localStorage === 'undefined') return;
    const store = readPersistedDraftStore();
    const dirtyDrafts = (tabsList || []).filter(t => t && (t.dirty || t.saving) && !t.virtual && t.path).map(serializeDraftTab);
    const openPaths = (tabsList || []).filter(t => t && !t.virtual && t.path).map(t => String(t.path)).slice(0, 24);
    if (!dirtyDrafts.length && !openPaths.length) {
      delete store[scope];
    } else {
      store[scope] = {
        drafts: dirtyDrafts,
        openTabPaths: openPaths,
        activeTabPath: activePath || null,
        updatedAt: Date.now(),
      };
    }
    writePersistedDraftStore(store);
  }
  function hydratePersistedDrafts() {
    const store = readPersistedDraftStore();
    for (const [k, rec] of Object.entries(store)) {
      if (!rec || typeof rec !== 'object') continue;
      const drafts = Array.isArray(rec.drafts) ? rec.drafts.filter(d => d && d.path && d.dirty) : [];
      if (drafts.length) {
        draftGroups.set(k, { pending: drafts.map(d => ({ ...d, _lines: null })), activeTabPath: rec.activeTabPath || drafts[0].path });
      }
      if (Array.isArray(rec.openTabPaths) && rec.openTabPaths.length) {
        savedOpenTabPaths.set(k, { openTabPaths: rec.openTabPaths.slice(0, 24), activeTabPath: rec.activeTabPath || null });
      }
    }
  }
  hydratePersistedDrafts();
  function hasAnyDirtyDraft() {
    if (openTabs.some(t => t && t.dirty)) return true;
    for (const grp of draftGroups.values()) {
      if (grp?.pending?.some(t => t && t.dirty)) return true;
    }
    return false;
  }
  let tabScope = null;
  let openSequence = 0;
  function switchTabScope() {
    const next = scopeKey();
    if (tabScope === null) {
      tabScope = next;
      const initial = draftGroups.get(next);
      if (initial?.pending?.length && !openTabs.length) {
        draftGroups.delete(next);
        openTabs.splice(0, openTabs.length, ...initial.pending);
        activeTabPath = openTabs.find(tab => tab.path === initial.activeTabPath)?.path || openTabs.at(-1)?.path || null;
        editMode = !!activeTabPath;
      }
      return;
    }
    if (tabScope === next) return;
    ++openSequence;
    const pending = openTabs.filter(tab => tab.dirty || tab.saving);
    if (pending.length) draftGroups.set(tabScope, {pending, activeTabPath});
    else draftGroups.delete(tabScope);
    persistScopeDrafts(tabScope, openTabs, activeTabPath);
    const saved = draftGroups.get(next);
    draftGroups.delete(next);
    tabScope = next;
    openTabs.splice(0, openTabs.length, ...(saved?.pending || []));
    activeTabPath = openTabs.find(tab => tab.path === saved?.activeTabPath)?.path || openTabs.at(-1)?.path || null;
    editMode = !!activeTabPath;
    diffMode = false;
    const pane = document.getElementById('codeViewerPane');
    if (pane && !pane.hidden) {
      if (activeTabPath) renderActiveTab();
      else closeViewer();
    }
  }
  let activeTabPath = null;
  let wrapLines = false;
  let diffMode = false;
  let splitDiff = false;
  let editMode = false;
  let mdSplitPreview = false;
  let sidebarMode = 'files'; // files | search | git
  let historyOpen = false;
  let gitDiffActive = false;
  let fileBrowserOpen = (() => {
    try {
      const saved = localStorage.getItem('ccode.cv.tree_open');
      if (saved === '0') return false;
      if (saved === '1') return true;
    } catch {}
    return typeof window === 'undefined' ? true : window.innerWidth >= 1060;
  })();
  let inspectOpen = false;
  let searchOpen = false;
  let searchMatches = [];
  let searchIndex = -1;
  let pendingReviewCache = null;
  let reviewListCache = { key: '', at: 0, tasks: null, inflight: null };
  const TREE_CACHE_MAX = 64;
  const TREE_VIRTUAL_THRESHOLD = 150;
  const CHUNK_VIRTUAL_THRESHOLD = 12;
  const treeCache = new Map();
  const treeMeta = new Map();
  let treeVirtualList = null;
  let treeFlatRows = [];
  let codeChunkVirtualList = null;
  let clearEditorHlCacheFn = null;

  function treeCacheGet(key) {
    if (!treeCache.has(key)) return undefined;
    const val = treeCache.get(key);
    treeCache.delete(key);
    treeCache.set(key, val);
    return val;
  }

  function treeCacheSet(key, entries) {
    if (treeCache.has(key)) treeCache.delete(key);
    treeCache.set(key, entries);
    while (treeCache.size > TREE_CACHE_MAX) {
      let victim = null;
      for (const k of treeCache.keys()) {
        if (k !== '') { victim = k; break; }
      }
      if (victim === null) break;
      treeCache.delete(victim);
    }
  }

  function destroyTreeVirtualList() {
    if (treeVirtualList) {
      treeVirtualList.destroy();
      treeVirtualList = null;
    }
    treeFlatRows = [];
  }

  function destroyCodeChunkVirtualList() {
    if (codeChunkVirtualList) {
      codeChunkVirtualList.destroy();
      codeChunkVirtualList = null;
    }
  }

  function evictIdleCaches() {
    let evictedTabs = 0;
    for (const tab of openTabs) {
      // NEVER evict dirty drafts or tabs currently being saved!
      if (tab.path !== activeTabPath && !tab.dirty && !tab.saving && tab._lines) {
        tab._lines = null;
        evictedTabs++;
      }
    }
    let evictedTreeDirs = 0;
    for (const key of [...treeCache.keys()]) {
      if (key !== '' && !expandedDirs.has(key)) {
        treeCache.delete(key);
        evictedTreeDirs++;
      }
    }
    if (!editMode && typeof clearEditorHlCacheFn === 'function') {
      clearEditorHlCacheFn();
    }
    const trimmedTree = treeVirtualList?.trimOffscreen?.() || 0;
    const trimmedChunks = codeChunkVirtualList?.trimOffscreen?.() || 0;
    return { evictedTabs, evictedTreeDirs, trimmedTree, trimmedChunks };
  }

  globalThis.CCodeIdleManager?.registerCache?.('code-viewer', evictIdleCaches);
  globalThis.CCodeCodeViewerCache = {
    treeCacheMax: TREE_CACHE_MAX,
    treeVirtualThreshold: TREE_VIRTUAL_THRESHOLD,
    chunkVirtualThreshold: CHUNK_VIRTUAL_THRESHOLD,
    evictIdleCaches,
    getTreeCacheSize: () => treeCache.size,
    getChunkVirtualStats: () => codeChunkVirtualList?.getStats?.() || null,
    getTreeVirtualStats: () => treeVirtualList?.getStats?.() || null,
  };
  const expandedDirs = new Set();
  let treeRoot = '';
  let treeRootName = '';
  let treeFilterQuery = '';
  let treeFilterResults = null;
  let treeFilterTimer = 0;
  let treeFilterSeq = 0;
  let treeScrolledDown = false;
  let draftPersistTimer = 0;
  let projectStateTimer = 0;
  let mdSplitTimer = 0;
  let gitScmCtrl = null;
  const restoredProjects = new Set();

  function persistCurrentScopeNow() {
    const sc = tabScope || scopeKey();
    if (sc) persistScopeDrafts(sc, openTabs, activeTabPath);
  }
  function schedulePersistDrafts() {
    clearTimeout(draftPersistTimer);
    draftPersistTimer = setTimeout(persistCurrentScopeNow, 180);
  }
  function schedulePersistProjectState() {
    const root = treeRoot || window.ccodeFolderPath?.() || '';
    if (!root || treeLocation) return;
    clearTimeout(projectStateTimer);
    projectStateTimer = setTimeout(() => {
      const cid = typeof conversationId === 'string' && conversationId ? conversationId : 'default';
      const tabsToSave = openTabs.filter(t => t && !t.virtual && t.path).map(t => normalizeTreeRelPath(t.path, root) || t.path).slice(0, 24);
      const dirsToSave = [...expandedDirs].slice(0, 120);
      fetch('/api/projects/recent/state', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation_id: cid, root, open_tabs: tabsToSave, expanded_dirs: dirsToSave }),
      }).catch(() => {});
    }, 450);
  }

  if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
    window.addEventListener('beforeunload', ev => {
      persistCurrentScopeNow();
      if (hasAnyDirtyDraft()) {
        ev.preventDefault();
        ev.returnValue = '';
      }
    });
  }

  let treeLocation = '', treeVersion = 0, treeConversation;
  function changeTreeSource(location) {
    treeVersion++;
    treeConversation = conversationId;
    treeLocation = location;
    treeRoot = treeRootName = treeFilterQuery = '';
    treeFilterResults = null;
    clearTimeout(treeFilterTimer);
    treeFilterSeq++;
    expandedDirs.clear();
    treeCache.clear();
    destroyTreeVirtualList();
    treeMeta.clear();
    treeScrolledDown = false;
    const search = document.getElementById('cvtSearchInput');
    if (search) search.value = '';
    document.getElementById('cvtTree')?.replaceChildren();
    const back = document.getElementById('cvtBackProject');
    if (back) back.hidden = !location;
    const backRoot = document.getElementById('cvtBackRootBtn');
    if (backRoot) backRoot.hidden = true;
  }

  window.ccodeResetChatTree = () => {
    switchTabScope();
    if (treeConversation === conversationId) return;
    if (treeLocation) closeViewer();
    changeTreeSource('');
  };

  window.ccodeProjectChanged = () => {
    switchTabScope();
    if (treeLocation) return;
    changeTreeSource('');
    const pane = document.getElementById('codeViewerPane');
    if (pane && !pane.hidden) {
      if (fileBrowserOpen) pane._loadFileBrowser?.();
      if (sidebarMode === 'git') gitScmCtrl?.refresh();
    }
    restoreProjectWorkspaceState();
  };

  window.ccodeRevealChatEntry = async (location, name) => {
    const pane = ensurePane();
    if (!pane) return;
    changeTreeSource(location);
    const version = treeVersion;
    try {
      const entries = await pane._fetchTreeDir('');
      if (version !== treeVersion) return;
      const item = entries.find(e => e.name === name);
      if (!item) throw Error(lang === 'zh' ? '未找到该条目，请重新查看目录。' : 'Entry not found. Refresh the directory.');
      if (item.kind === 'dir') {
        await pane._fetchTreeDir(item.path);
        if (version !== treeVersion) return;
        expandedDirs.add(item.path);
      }
      if (typeof closeRightbar === 'function') closeRightbar();
      if (window.innerWidth <= 1100) document.querySelector('.app')?.classList.add('sidebar-hidden');
      fileBrowserOpen = true;
      pane.hidden = false;
      pane.classList.add('has-tree');
      pane.querySelector('#cvFileDrawer').hidden = false;
      pane.querySelector('#cvFilesBtn').classList.add('is-on');
      document.body.classList.add('code-viewer-open');
      if (!openTabs.length) {
        renderTerminalOnlyHeader(pane);
        pane.querySelector('#cvLines').textContent = lang === 'zh' ? '单击文件预览内容' : 'Select a file to preview';
      }
      pane._renderTreeView();
      const node = [...pane.querySelectorAll('[data-tree-path]')].find(el => el.dataset.treePath === item.path);
      node?.classList.add('is-active');
      node?.scrollIntoView({block:'nearest'});
      if (item.kind === 'file') await openFile(item.full_path, {treeVersion:version});
    } catch (error) {
      if (version === treeVersion) {
        toast(error.message, 'err');
        changeTreeSource('');
        if (!pane.hidden) pane._loadFileBrowser();
      }
    }
  };

  function normalizeTreeRelPath(fullOrRel, rootPath) {
    const norm = s => String(s || '').replace(/\\/g, '/').replace(/\/+$/, '');
    const p = norm(fullOrRel);
    const r = norm(rootPath);
    if (!p) return '';
    if (r) {
      const pLow = p.toLowerCase();
      const rLow = r.toLowerCase();
      if (pLow === rLow) return '';
      if (pLow.startsWith(rLow + '/')) return p.slice(r.length + 1);
    }
    return p.replace(/^\/+/, '');
  }

  function ancestorDirsOf(relPath) {
    const parts = String(relPath || '').replace(/\\/g, '/').split('/').filter(Boolean);
    const out = [];
    for (let i = 0; i < parts.length - 1; i++) {
      out.push(parts.slice(0, i + 1).join('/'));
    }
    return out;
  }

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
    const isWin = typeof navigator !== 'undefined' && /win/i.test(navigator.platform || navigator.userAgent || '');
    if (['cpp', 'cc', 'cxx'].includes(ext)) {
      return isWin
        ? `g++ -std=c++17 ${quoted} -o "$env:TEMP\\ccode_run.exe"; if ($LASTEXITCODE -eq 0) { & "$env:TEMP\\ccode_run.exe" }`
        : `g++ -std=c++17 ${quoted} -o /tmp/ccode_run && /tmp/ccode_run`;
    }
    if (ext === 'c') {
      return isWin
        ? `cc ${quoted} -o "$env:TEMP\\ccode_run.exe"; if ($LASTEXITCODE -eq 0) { & "$env:TEMP\\ccode_run.exe" }`
        : `cc ${quoted} -o /tmp/ccode_run && /tmp/ccode_run`;
    }
    if (ext === 'py') return isWin ? `python ${quoted}` : `python3 ${quoted}`;
    if (['js', 'mjs'].includes(ext)) return `node ${quoted}`;
    if (ext === 'ps1') return `powershell -ExecutionPolicy Bypass -File ${quoted}`;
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
    const savedTreeW = (() => { try { return localStorage.getItem('ccode.cv.tree_w'); } catch { return ''; } })();
    if (savedTreeW) pane.style.setProperty('--cv-tree-w', savedTreeW);
    const isWinMod = typeof navigator !== 'undefined' && /win/i.test(navigator.platform || navigator.userAgent || '');
    const modKey = isWinMod ? 'Ctrl+' : '⌘';
    const zh = typeof lang === 'undefined' || lang === 'zh';
    pane.innerHTML =
      '<div class="cv-resizer-x" id="cvResizerX" title="拖动调整宽度"></div>' +
      '<div class="cv-workbench">' +
        '<aside class="cv-tree-pane" id="cvFileDrawer" aria-label="' + (zh ? '项目文件树' : 'Project file explorer') + '"' + (fileBrowserOpen ? '' : ' hidden') + '>' +
          '<div class="cvt-mode-tabs" role="tablist" aria-label="' + (zh ? '工作区视图' : 'Workspace views') + '">' +
            '<button type="button" class="cvt-mode-tab is-on" id="cvtTabFiles" role="tab" aria-selected="true" data-cvt-mode="files">' + (zh ? '文件' : 'Files') + '</button>' +
            '<button type="button" class="cvt-mode-tab" id="cvtTabSearch" role="tab" aria-selected="false" data-cvt-mode="search">' + (zh ? '全文搜索' : 'Search') + '</button>' +
            '<button type="button" class="cvt-mode-tab" id="cvtTabGit" role="tab" aria-selected="false" data-cvt-mode="git">Git</button>' +
          '</div>' +
          '<div class="cvt-panel" id="cvtFilesPanel">' +
            '<div class="cvt-head">' +
              '<button type="button" class="cvt-root-btn" id="cvtRootBtn" title="' + (zh ? '返回项目根目录' : 'Return to project root') + '">' +
                '<span class="cvt-root-ico" aria-hidden="true"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg></span>' +
                '<span class="cvt-root-name" id="cvtRootName">' + (zh ? '项目文件' : 'EXPLORER') + '</span>' +
              '</button>' +
              '<div class="cvt-actions">' +
                '<button type="button" class="cvt-act" id="cvtRevealBtn" title="' + (zh ? '定位当前打开的文件' : 'Reveal active file') + '" aria-label="定位当前文件"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><line x1="12" y1="2" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="22"/><line x1="2" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="22" y2="12"/></svg></button>' +
                '<button type="button" class="cvt-act" id="cvtCollapseBtn" title="' + (zh ? '全部折叠' : 'Collapse all folders') + '" aria-label="全部折叠"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="8" y1="12" x2="16" y2="12"/></svg></button>' +
                '<button type="button" class="cvt-act" id="cvtRefreshBtn" title="' + (zh ? '刷新文件树' : 'Refresh tree') + '" aria-label="刷新文件树"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg></button>' +
              '</div>' +
            '</div>' +
            '<button type="button" class="cvt-back-root" id="cvtBackRootBtn" hidden>' + (zh ? '↖ 返回项目根目录' : '↖ Return to Project Root') + '</button>' +
            '<div class="cvt-search-wrap">' +
              '<svg class="cvt-search-ico" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>' +
              '<input type="search" class="cvt-search" id="cvtSearchInput" placeholder="' + (zh ? '筛选文件名…' : 'Filter filenames…') + '" autocomplete="off" spellcheck="false" aria-label="筛选项目文件" />' +
            '</div>' +
            '<div class="cvt-tree" id="cvtTree" role="tree"></div>' +
          '</div>' +
          '<div class="cvt-panel cvt-fullsearch" id="cvtFullSearchPanel" hidden>' +
            '<div class="cvt-ft-form">' +
              '<div class="cvt-ft-row">' +
                '<input type="search" class="cvt-search" id="cvtFtQuery" placeholder="' + (zh ? '全文搜索代码与文档…' : 'Search across files…') + '" autocomplete="off" spellcheck="false" aria-label="全文搜索" />' +
                '<button type="button" class="cvt-ft-flag" id="cvtFtCase" title="' + (zh ? '区分大小写' : 'Match case') + '" aria-pressed="false">Aa</button>' +
                '<button type="button" class="cvt-ft-flag" id="cvtFtRegex" title="' + (zh ? '正则表达式' : 'Use regex') + '" aria-pressed="false">.*</button>' +
              '</div>' +
              '<div class="cvt-ft-row">' +
                '<input type="text" class="cvt-ft-glob" id="cvtFtGlob" placeholder="' + (zh ? '文件筛选如 *.py, *.js' : 'Files glob e.g. *.py, *.js') + '" autocomplete="off" spellcheck="false" aria-label="Glob 过滤" />' +
                '<button type="button" class="cvt-ft-go" id="cvtFtGo">' + (zh ? '搜索' : 'Go') + '</button>' +
              '</div>' +
              '<label class="cvt-ft-scope"><input type="checkbox" id="cvtFtAllProjects" /><span>' + (zh ? '跨项目搜索（全部最近项目）' : 'All recent projects') + '</span></label>' +
            '</div>' +
            '<div class="cvt-ft-status" id="cvtFtStatus"></div>' +
            '<div class="cvt-ft-results" id="cvtFtResults"></div>' +
          '</div>' +
          '<div class="cvt-panel cvt-git-panel" id="cvtGitPanel" hidden></div>' +
          '<div class="cvt-resizer-x" id="cvtResizerX" title="拖动调整文件树宽度"></div>' +
        '</aside>' +
        '<div class="cv-editor-col">' +
          '<div class="cv-tabbar">' +
            '<div class="cv-tabs" id="cvTabs" role="tablist"></div>' +
            '<div class="cv-win-actions">' +
              '<button type="button" class="cv-btn' + (fileBrowserOpen ? ' is-on' : '') + '" id="cvFilesBtn" title="' + (zh ? '显示 / 隐藏文件树' : 'Toggle file tree') + '" aria-label="切换文件树"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg></button>' +
              '<button type="button" class="cv-btn" id="cvInspectBtn" title="产物与来源" aria-label="产物与来源"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="15" y1="3" x2="15" y2="21"/></svg></button>' +
              '<button type="button" class="cv-btn" id="cvSearchBtn" title="查找 / 跳转行 (' + modKey + 'F)" aria-label="查找"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="20" y1="20" x2="16.65" y2="16.65"/></svg></button>' +
              '<button type="button" class="cv-btn" id="cvTermToggleBtn" title="切换终端 (' + modKey + 'J)" aria-label="切换终端"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg></button>' +
              '<button type="button" class="cv-btn" id="cvExpandBtn" title="切换宽屏视图" aria-label="切换宽屏视图"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg></button>' +
              '<button type="button" class="cv-btn" id="cvCloseBtn" title="关闭代码视图" aria-label="关闭代码视图">×</button>' +
            '</div>' +
          '</div>' +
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
              '<button type="button" class="cv-pill-btn" id="cvMentionBtn" title="引用当前文件或选中行到对话（Shift+点击行号可选多行）" aria-label="引用到对话">@ 引用</button>' +
              '<button type="button" class="cv-pill-btn" id="cvRunBtn" hidden title="在终端运行" aria-label="在终端运行">▶ 运行</button>' +
              '<button type="button" class="cv-pill-btn" id="cvDiffBtn" hidden title="查看变更 Diff" aria-label="查看变更 Diff">Diff</button>' +
              '<button type="button" class="cv-pill-btn" id="cvSplitDiffBtn" hidden title="切换分栏 Diff" aria-label="切换分栏 Diff">分栏</button>' +
              '<button type="button" class="cv-pill-btn is-accept" id="cvAcceptBtn" hidden title="接受此文件变更" aria-label="接受此文件变更">采用</button>' +
              '<button type="button" class="cv-pill-btn is-revert" id="cvRevertBtn" hidden title="撤销此文件变更" aria-label="撤销此文件变更">撤销</button>' +
              '<div class="cv-md-seg" id="cvMdModeGroup" role="group" aria-label="' + (zh ? 'Markdown 视图模式' : 'Markdown view mode') + '" hidden>' +
                '<button type="button" class="cv-md-seg-btn" id="cvMdPreviewBtn" title="' + (zh ? '渲染预览 Markdown 文档' : 'Rendered Markdown preview') + '">' + (zh ? '预览' : 'Preview') + '</button>' +
                '<button type="button" class="cv-md-seg-btn" id="cvMdSourceBtn" title="' + (zh ? '查看 Markdown 源码与行号' : 'Raw Markdown source') + '">' + (zh ? '源码' : 'Source') + '</button>' +
              '</div>' +
              '<button type="button" class="cv-pill-btn" id="cvMdSplitBtn" hidden title="' + (zh ? '分栏实时预览 Markdown' : 'Live split Markdown preview') + '">' + (zh ? '分栏预览' : 'Split Preview') + '</button>' +
              '<button type="button" class="cv-pill-btn" id="cvHistoryBtn" hidden title="' + (zh ? '查看文件历史版本与一键回滚' : 'File version history & rollback') + '">' + (zh ? '历史版本' : 'History') + '</button>' +
              '<button type="button" class="cv-pill-btn" id="cvEditBtn" title="' + (zh ? '编辑文件 (或双击代码行)' : 'Edit file (or double-click code)') + '" aria-label="编辑文件">' + (zh ? '编辑' : 'Edit') + '</button>' +
              '<button type="button" class="cv-pill-btn is-save" id="cvSaveBtn" hidden title="' + (zh ? '保存' : 'Save') + ' (' + modKey + 'S)" aria-label="保存">' + (zh ? '保存' : 'Save') + '</button>' +
              '<button type="button" class="cv-pill-btn is-discard" id="cvDiscardBtn" hidden title="' + (zh ? '放弃未保存的修改' : 'Discard unsaved changes') + '" aria-label="放弃修改">' + (zh ? '放弃' : 'Discard') + '</button>' +
              '<button type="button" class="cv-btn" id="cvCopyBtn" title="复制文件内容" aria-label="复制文件内容">' + copyIconSvg + '</button>' +
              '<button type="button" class="cv-btn" id="cvReloadBtn" title="刷新文件" aria-label="刷新文件"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg></button>' +
              '<button type="button" class="cv-btn" id="cvWrapBtn" title="自动换行" aria-label="自动换行"><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8"><line x1="3" y1="6" x2="21" y2="6"/><path d="M3 12h15a3 3 0 1 1 0 6h-4"/><polyline points="16 16 14 18 16 20"/><line x1="3" y1="18" x2="10" y2="18"/></svg></button>' +
            '</div>' +
          '</div>' +
          '<div class="cv-conflict-bar" id="cvConflictBar" role="alert" hidden></div>' +
          '<div class="cv-history-drawer" id="cvHistoryDrawer" hidden></div>' +
          '<div class="cv-code-scroll" id="cvCodeScroll">' +
            '<div class="cv-lines" id="cvLines"></div>' +
            '<div class="cv-edit-stage" id="cvEditStage" hidden>' +
              '<div class="cv-edit-pane" id="cvEditPane">' +
                '<div class="cv-edit-gutter" id="cvEditGutter" aria-hidden="true"></div>' +
                '<div class="cv-edit-wrap" id="cvEditWrap">' +
                  '<pre class="cv-edit-hl" id="cvEditHl" aria-hidden="true"><code id="cvEditHlCode"></code></pre>' +
                  '<textarea class="cv-editor" id="cvEditor" spellcheck="false" autocomplete="off" autocorrect="off" autocapitalize="off" wrap="off"></textarea>' +
                '</div>' +
              '</div>' +
              '<div class="cv-edit-preview" id="cvEditPreview" hidden></div>' +
            '</div>' +
          '</div>' +
          '<div class="cv-statusbar" id="cvStatusBar">' +
            '<span class="cv-sb-lang" id="cvSbLang">—</span>' +
            '<span class="cv-sb-lines" id="cvSbLines">0</span>' +
            '<button type="button" class="cv-sb-pos" id="cvSbPos" title="跳转到指定行">' + (lang === 'zh' ? '行 1' : 'Ln 1') + '</button>' +
            '<span class="cv-sb-state" id="cvSbState" hidden></span>' +
            '<select class="cv-sb-theme" id="cvSbThemeSelect" title="' + (zh ? '切换代码高亮主题' : 'Code syntax theme') + '" aria-label="' + (zh ? '代码配色主题' : 'Code theme') + '"></select>' +
          '</div>' +
        '</div>' +
      '</div>';
    pane.classList.toggle('has-tree', fileBrowserOpen);
    host.appendChild(pane);
    const sbThemeSel = pane.querySelector('#cvSbThemeSelect');
    if (sbThemeSel && Array.isArray(window.CCodeCodeThemes)) {
      const curCodeTheme = document.body.dataset.codeTheme || 'auto';
      for (const th of window.CCodeCodeThemes) {
        const opt = document.createElement('option');
        opt.value = th.id;
        opt.textContent = zh ? th.name : th.nameEn;
        sbThemeSel.appendChild(opt);
      }
      sbThemeSel.value = curCodeTheme;
      sbThemeSel.addEventListener('change', () => window.ccodeApplyCodeTheme?.(sbThemeSel.value));
    }

    function formatLineCitation(relPath, startLine = 0, endLine = 0) {
      const clean = String(relPath || '').trim();
      if (!clean) return '';
      const a = Number(startLine) || 0;
      const b = Number(endLine) || 0;
      if (a > 0 && b > 0 && a !== b) {
        const lo = Math.min(a, b);
        const hi = Math.max(a, b);
        return `@${clean}#L${lo}-L${hi}`;
      }
      if (a > 0) return `@${clean}#L${a}`;
      return `@${clean}`;
    }

    let selAnchorLine = 0;
    let selStartLine = 0;
    let selEndLine = 0;

    function updateMentionBtnLabel() {
      const btn = pane.querySelector('#cvMentionBtn');
      if (!btn) return;
      const zhLoc = typeof lang === 'undefined' || lang === 'zh';
      if (selStartLine > 0 && selEndLine > 0 && selStartLine !== selEndLine) {
        btn.textContent = `@ L${selStartLine}-L${selEndLine}`;
      } else if (selStartLine > 0) {
        btn.textContent = `@ L${selStartLine}`;
      } else {
        btn.textContent = zhLoc ? '@ 引用' : '@ Cite';
      }
      const posEl = pane.querySelector('#cvSbPos');
      if (posEl) {
        if (selStartLine > 0 && selEndLine > 0 && selStartLine !== selEndLine) {
          const cnt = selEndLine - selStartLine + 1;
          posEl.textContent = zhLoc ? `L${selStartLine}–L${selEndLine}（已选 ${cnt} 行）` : `Ln ${selStartLine}-${selEndLine} (${cnt} selected)`;
        } else if (selStartLine > 0) {
          posEl.textContent = zhLoc ? `行 ${selStartLine}` : `Ln ${selStartLine}`;
        } else {
          posEl.textContent = zhLoc ? '跳转行…' : 'Go to line…';
        }
      }
    }

    pane.querySelector('#cvSbPos')?.addEventListener('click', () => {
      const bar = pane.querySelector('#cvSearchBar');
      const inp = pane.querySelector('#cvSearchInput');
      if (bar && inp) {
        bar.hidden = false;
        inp.value = ':';
        inp.focus();
        inp.setSelectionRange(1, 1);
      }
    });

    function applyLineSelection(start, end) {
      selStartLine = start > 0 ? Math.min(start, end || start) : 0;
      selEndLine = start > 0 ? Math.max(start, end || start) : 0;
      linesHost.querySelectorAll('.cv-line.is-selected').forEach(el => el.classList.remove('is-selected'));
      if (selStartLine > 0) {
        linesHost.querySelectorAll('.cv-line[data-line]').forEach(el => {
          const ln = Number(el.dataset.line || 0);
          if (ln >= selStartLine && ln <= selEndLine) el.classList.add('is-selected');
        });
      }
      updateMentionBtnLabel();
    }

    // Single delegated click listener for single/Shift+range line selection and quote-to-composer.
    const linesHost = pane.querySelector('#cvLines');
    linesHost.addEventListener('click', ev => {
      const row = ev.target.closest('.cv-line');
      if (!row || !linesHost.contains(row)) return;
      const ln = Number(row.dataset.line || 0);
      if (ln > 0) {
        if (ev.shiftKey && selAnchorLine > 0) {
          applyLineSelection(selAnchorLine, ln);
        } else {
          selAnchorLine = ln;
          applyLineSelection(ln, ln);
        }
      }
      if (ev.target.closest('.cv-ln-add')) {
        const current = openTabs.find(t => t.path === activeTabPath);
        if (current && ln > 0 && typeof quoteToComposer === 'function') {
          const lineText = current._lines ? (current._lines[ln - 1] ?? '') : (row.querySelector('.cv-code')?.textContent || '');
          quoteToComposer(`${current.name}#L${ln}: ${lineText}`);
        }
      }
    });

    linesHost.addEventListener('dblclick', ev => {
      if (diffMode || ev.target.closest('.cv-ln-add')) return;
      const row = ev.target.closest('.cv-line');
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!row || !current || current.kind !== 'text' || current.truncated || current.virtual) return;
      const ln = Number(row.dataset.line || selStartLine || 1);
      editMode = true;
      diffMode = false;
      setInspectOpen(false);
      renderActiveTab({ focusLine: ln });
    });

    pane.querySelector('#cvMentionBtn')?.addEventListener('click', () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!current) return;
      const root = window.ccodeFolderPath?.() || '';
      const rel = normalizeTreeRelPath(current.path, root) || current.name;
      const cite = formatLineCitation(rel, selStartLine, selEndLine);
      if (!cite) return;
      const inp = document.getElementById('userInput');
      if (!inp) return;
      const cur = inp.value || '';
      const sep = cur && !/\s$/.test(cur) ? ' ' : '';
      inp.value = cur + sep + cite + ' ';
      inp.focus();
      if (typeof autosizeComposer === 'function') autosizeComposer();
      if (typeof updateComposerStatus === 'function') updateComposerStatus();
      if (typeof toast === 'function') toast((lang === 'zh' ? '已引用 ' : 'Cited ') + cite, 'ok');
    });

    const CHEV_SVG = '<svg class="cvt-chev" viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 4 10 8 6 12"/></svg>';
    const DIR_CLOSED_SVG = '<svg class="cvt-dir-ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg>';
    const DIR_OPEN_SVG = '<svg class="cvt-dir-ico is-open" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7V5h6l2 2h9v3H5l-2 9V7Z"/><path d="M5 10h16l-2 9H3l2-9Z"/></svg>';
    const TREE_EDIT_SVG = '<svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z"/></svg>';
    const IMAGE_EXTS = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'ico', 'avif']);
    const NON_EDITABLE_EXTS = new Set([
      ...IMAGE_EXTS,
      'pdf', 'docx', 'doc', 'xlsx', 'xls', 'pptx', 'ppt',
      'mp3', 'wav', 'ogg', 'm4a', 'flac', 'mp4', 'webm', 'mov',
      'zip', '7z', 'rar', 'gz', 'tgz', 'tar', 'bz2', 'xz',
      'jar', 'whl', 'apk', 'vsix', 'nupkg', 'ipa', 'epub',
      'exe', 'dll', 'sys', 'so', 'dylib', 'bin', 'dat', 'o', 'obj', 'lib', 'a',
      'wasm', 'pyc', 'pyo', 'class', 'pdb', 'sqlite', 'sqlite3', 'db',
      'cat', 'cer', 'der', 'pfx', 'p12', 'ttf', 'otf', 'woff', 'woff2',
    ]);
    const isImageName = name => NON_EDITABLE_EXTS.has(String(name || '').split('.').pop().toLowerCase());
    const isTreePathDirty = relPath => {
      const target = String(relPath || '').toLowerCase();
      if (!target) return false;
      return openTabs.some(t => t.dirty && normalizeTreeRelPath(t.path, treeRoot).toLowerCase() === target);
    };

    function insertMentionFromTree(relPath) {
      const inp = document.getElementById('userInput');
      if (!inp || !relPath) return;
      const token = '@' + relPath + ' ';
      const cur = inp.value || '';
      const sep = cur && !/\s$/.test(cur) ? ' ' : '';
      inp.value = cur + sep + token;
      inp.focus();
      if (typeof autosizeComposer === 'function') autosizeComposer();
      if (typeof updateComposerStatus === 'function') updateComposerStatus();
      if (typeof toast === 'function') toast((lang === 'zh' ? '已引用 @' : 'Mentioned @') + relPath, 'ok');
    }

    function updateReturnRootVisibility() {
      const btn = pane.querySelector('#cvtBackRootBtn');
      if (!btn) return;
      const shouldShow = !!treeLocation || expandedDirs.size > 0 || !!treeFilterQuery || treeScrolledDown;
      btn.hidden = !shouldShow;
    }

    function returnToProjectRoot() {
      const hadExternal = !!treeLocation;
      if (hadExternal) {
        changeTreeSource('');
      }
      expandedDirs.clear();
      treeFilterQuery = '';
      treeFilterResults = null;
      treeScrolledDown = false;
      const si = pane.querySelector('#cvtSearchInput');
      if (si) si.value = '';
      const hostTree = pane.querySelector('#cvtTree');
      if (hostTree) hostTree.scrollTop = 0;
      if (hadExternal || !treeCache.has('')) {
        loadFileBrowser({ force: hadExternal });
      } else {
        renderTreeView();
      }
      updateReturnRootVisibility();
      schedulePersistProjectState();
    }

    async function fetchTreeDir(subpath = '', { force = false, offset = 0, limit = 300, append = false } = {}) {
      const version = treeVersion;
      const key = String(subpath || '');
      if (!force && !append && offset === 0 && treeCache.has(key)) return treeCacheGet(key);
      const cid = typeof conversationId === 'string' && conversationId ? conversationId : 'default';
      const q = new URLSearchParams({ conversation_id: cid, offset: String(offset), limit: String(limit) });
      if (treeLocation) q.set('location', treeLocation);
      if (key) q.set('subpath', key);
      const r = await fetch('/api/project/tree?' + q.toString());
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const data = await r.json();
      if (version !== treeVersion) throw Error('Stale tree');
      if (data.root && data.root !== treeRoot) {
        treeRoot = data.root;
        treeRootName = data.root_name || data.root.split(/[\\/]/).filter(Boolean).at(-1) || data.root;
        const rn = pane.querySelector('#cvtRootName');
        if (rn) { rn.textContent = treeRootName; rn.title = treeRoot; }
      }
      const entries = Array.isArray(data.entries) ? data.entries : [];
      const merged = append && treeCache.has(key) ? [...treeCacheGet(key), ...entries] : entries;
      treeCacheSet(key, merged);
      treeMeta.set(key, {
        total: Number(data.total ?? merged.length),
        offset: Number(data.offset ?? offset),
        limit: Number(data.limit ?? limit),
        truncated: Boolean(data.truncated),
      });
      return merged;
    }

    function renderTreeView() {
      const hostTree = pane.querySelector('#cvtTree');
      if (!hostTree) return;
      const activeRel = normalizeTreeRelPath(activeTabPath, treeRoot);
      const zhLoc = typeof lang === 'undefined' || lang === 'zh';
      updateReturnRootVisibility();

      const buildFilterRow = (item) => {
        const dirty = isTreePathDirty(item.path);
        const row = document.createElement('div');
        row.className = 'cvt-node is-file is-filter-hit' + (activeRel && item.path.toLowerCase() === activeRel.toLowerCase() ? ' is-active' : '') + (dirty ? ' is-dirty' : '');
        row.setAttribute('role', 'treeitem');
        row.dataset.treePath = item.path;
        row.style.setProperty('--depth', '0');
        row.innerHTML =
          '<button type="button" class="cvt-row-btn" title="' + escHtml(item.path) + '">' +
            changeFileIcon(item.name) +
            '<span class="cvt-label-wrap"><span class="cvt-name">' + escHtml(item.name) + '</span>' +
            (item.dir && item.dir !== '.' ? '<span class="cvt-sub">' + escHtml(item.dir) + '</span>' : '') + '</span>' +
            (dirty ? '<span class="cvt-dirty-dot" title="' + (zhLoc ? '有未保存的修改' : 'Unsaved changes') + '"></span>' : '') +
          '</button>' +
          (isImageName(item.name) ? '' : '<button type="button" class="cvt-edit-btn" title="' + (zhLoc ? '编辑此文件' : 'Edit file') + '" aria-label="' + (zhLoc ? '编辑文件' : 'Edit file') + '">' + TREE_EDIT_SVG + '</button>') +
          '<button type="button" class="cvt-mention-btn" title="' + (zhLoc ? '插入 @ 引用到对话' : 'Mention @ in chat') + '">@</button>';
        row.querySelector('.cvt-row-btn').addEventListener('click', () => openFile(item.full_path || item.path));
        row.querySelector('.cvt-edit-btn')?.addEventListener('click', ev => { ev.stopPropagation(); openFile(item.full_path || item.path, { edit: true }); });
        row.querySelector('.cvt-mention-btn').addEventListener('click', ev => { ev.stopPropagation(); insertMentionFromTree(item.path); });
        return row;
      };

      const buildTreeEntryRow = (spec) => {
        if (spec.isLoadMore) {
          const moreBtn = document.createElement('button');
          moreBtn.type = 'button';
          moreBtn.className = 'cvt-load-more';
          moreBtn.style.setProperty('--depth', String(spec.depth));
          moreBtn.textContent = zhLoc
            ? `加载更多 (${spec.loaded} / ${spec.total})…`
            : `Load more (${spec.loaded} / ${spec.total})…`;
          moreBtn.addEventListener('click', async () => {
            moreBtn.disabled = true;
            try {
              await fetchTreeDir(spec.dirKey, { offset: spec.loaded, limit: spec.limit || 300, append: true });
              renderTreeView();
            } catch { moreBtn.disabled = false; }
          });
          return moreBtn;
        }
        const { entry, depth, isDir, isOpen, isActive } = spec;
        const row = document.createElement('div');
        row.className = 'cvt-node ' + (isDir ? 'is-dir' : 'is-file') + (isOpen ? ' is-open' : '') + (isActive ? ' is-active' : '');
        row.setAttribute('role', 'treeitem');
        if (isDir) row.setAttribute('aria-expanded', String(isOpen));
        row.dataset.treePath = entry.path;
        row.style.setProperty('--depth', String(depth));
        if (isDir) {
          row.innerHTML =
            '<button type="button" class="cvt-row-btn" title="' + escHtml(entry.path) + '">' +
              (entry.has_children === false ? '<span class="cvt-chev-spacer"></span>' : CHEV_SVG) +
              (isOpen ? DIR_OPEN_SVG : DIR_CLOSED_SVG) +
              '<span class="cvt-name">' + escHtml(entry.name) + '</span>' +
            '</button>';
          row.querySelector('.cvt-row-btn').addEventListener('click', async () => {
            if (expandedDirs.has(entry.path)) {
              expandedDirs.delete(entry.path);
              renderTreeView();
              schedulePersistProjectState();
              return;
            }
            expandedDirs.add(entry.path);
            if (!treeCache.has(entry.path)) {
              row.classList.add('is-loading');
              try { await fetchTreeDir(entry.path); } catch {}
              row.classList.remove('is-loading');
            }
            renderTreeView();
            schedulePersistProjectState();
          });
          return row;
        }
        const dirty = isTreePathDirty(entry.path);
        if (dirty) row.classList.add('is-dirty');
        row.innerHTML =
          '<button type="button" class="cvt-row-btn" title="' + escHtml(entry.path) + '">' +
            '<span class="cvt-chev-spacer"></span>' +
            changeFileIcon(entry.name) +
            '<span class="cvt-name">' + escHtml(entry.name) + '</span>' +
            (dirty ? '<span class="cvt-dirty-dot" title="' + (zhLoc ? '有未保存的修改' : 'Unsaved changes') + '"></span>' : '') +
          '</button>' +
          (isImageName(entry.name) ? '' : '<button type="button" class="cvt-edit-btn" title="' + (zhLoc ? '编辑此文件' : 'Edit file') + '" aria-label="' + (zhLoc ? '编辑文件' : 'Edit file') + '">' + TREE_EDIT_SVG + '</button>') +
          '<button type="button" class="cvt-mention-btn" title="' + (zhLoc ? '插入 @ 引用到对话' : 'Mention @ in chat') + '">@</button>';
        row.querySelector('.cvt-row-btn').addEventListener('click', () => openFile(entry.full_path || entry.path, {treeVersion}));
        row.querySelector('.cvt-edit-btn')?.addEventListener('click', ev => { ev.stopPropagation(); openFile(entry.full_path || entry.path, {treeVersion, edit: true}); });
        row.querySelector('.cvt-mention-btn').addEventListener('click', ev => { ev.stopPropagation(); insertMentionFromTree(entry.path); });
        return row;
      };

      if (treeFilterQuery) {
        const list = Array.isArray(treeFilterResults) ? treeFilterResults : [];
        if (!list.length) {
          destroyTreeVirtualList();
          hostTree.innerHTML = '<div class="cvt-empty">' + (zhLoc ? '未找到匹配文件' : 'No matching files') + '</div>';
          return;
        }
        if (list.length > TREE_VIRTUAL_THRESHOLD && globalThis.CCodeVirtualList) {
          destroyTreeVirtualList();
          treeFlatRows = list.map(item => ({ path: item.path, item }));
          treeVirtualList = globalThis.CCodeVirtualList.create({
            container: hostTree,
            scrollContainer: hostTree,
            items: list,
            estimateHeight: 28,
            overscan: 12,
            threshold: TREE_VIRTUAL_THRESHOLD,
            keyOf: (item) => 'f:' + item.path,
            renderItem: buildFilterRow,
          });
          return;
        }
        destroyTreeVirtualList();
        const frag = document.createDocumentFragment();
        for (const item of list) frag.appendChild(buildFilterRow(item));
        hostTree.replaceChildren(frag);
        return;
      }

      const rootEntries = treeCacheGet('');
      if (!rootEntries) {
        destroyTreeVirtualList();
        hostTree.innerHTML = '<div class="cvt-empty">' + (zhLoc ? '正在加载文件树…' : 'Loading workspace tree…') + '</div>';
        return;
      }
      if (!rootEntries.length) {
        destroyTreeVirtualList();
        hostTree.innerHTML = '<div class="cvt-empty">' + (zhLoc ? '当前目录为空' : 'Directory is empty') + '</div>';
        return;
      }

      const flat = [];
      const collectLevel = (entries, depth, dirKey) => {
        for (const entry of entries) {
          const isDir = entry.kind === 'dir';
          const isOpen = isDir && expandedDirs.has(entry.path);
          const isActive = !isDir && activeRel && entry.path.toLowerCase() === activeRel.toLowerCase();
          flat.push({ entry, depth, isDir, isOpen, isActive, path: entry.path });
          if (isOpen) {
            const children = treeCacheGet(entry.path);
            if (Array.isArray(children) && children.length) {
              collectLevel(children, depth + 1, entry.path);
            }
          }
        }
        const meta = treeMeta.get(dirKey);
        const curList = treeCache.get(dirKey) || [];
        if (meta?.truncated && curList.length < meta.total) {
          flat.push({ isLoadMore: true, dirKey, depth, loaded: curList.length, total: meta.total, limit: meta.limit || 300, path: 'more:' + dirKey });
        }
      };
      collectLevel(rootEntries, 0, '');

      if (flat.length > TREE_VIRTUAL_THRESHOLD && globalThis.CCodeVirtualList) {
        destroyTreeVirtualList();
        treeFlatRows = flat;
        treeVirtualList = globalThis.CCodeVirtualList.create({
          container: hostTree,
          scrollContainer: hostTree,
          items: flat,
          estimateHeight: 26,
          overscan: 12,
          threshold: TREE_VIRTUAL_THRESHOLD,
          keyOf: (spec) => spec.isLoadMore ? ('m:' + spec.dirKey + ':' + spec.loaded) : ((spec.isDir ? 'd:' : 'e:') + spec.path + ':' + (spec.isOpen ? '1' : '0') + ':' + (spec.isActive ? '1' : '0')),
          renderItem: buildTreeEntryRow,
        });
        return;
      }

      destroyTreeVirtualList();
      const frag = document.createDocumentFragment();
      for (const spec of flat) frag.appendChild(buildTreeEntryRow(spec));
      hostTree.replaceChildren(frag);
    }

    async function loadFileBrowser({ force = false } = {}) {
      try {
        if (force) { treeCache.clear(); treeMeta.clear(); }
        await fetchTreeDir('', { force });
        // Re-fetch any currently expanded folders when force-refreshing
        if (force && expandedDirs.size) {
          for (const dir of [...expandedDirs]) {
            try { await fetchTreeDir(dir, { force: true }); } catch { expandedDirs.delete(dir); }
          }
        }
        renderTreeView();
      } catch {
        const hostTree = pane.querySelector('#cvtTree');
        if (hostTree) hostTree.innerHTML = '<div class="cvt-empty">' + (lang === 'zh' ? '无法读取项目目录' : 'Failed to load workspace') + '</div>';
      }
    }

    async function revealActiveInTree({ scroll = true } = {}) {
      if (!activeTabPath) return;
      if (treeLocation && !activeTabPath.startsWith(treeRoot + (treeRoot.includes('\\') ? '\\' : '/'))) return;
      if (!treeCache.has('')) {
        try { await fetchTreeDir(''); } catch { return; }
      }
      const rel = normalizeTreeRelPath(activeTabPath, treeRoot);
      if (!rel) return;
      for (const dir of ancestorDirsOf(rel)) {
        expandedDirs.add(dir);
        if (!treeCache.has(dir)) {
          try { await fetchTreeDir(dir); } catch { break; }
        }
      }
      renderTreeView();
      if (scroll) {
        if (treeVirtualList && treeFlatRows.length) {
          const hitIdx = treeFlatRows.findIndex(r => String(r.path || '').toLowerCase() === rel.toLowerCase());
          if (hitIdx >= 0) treeVirtualList.scrollToIndex(hitIdx, 'center');
        }
        const activeNode = [...pane.querySelectorAll('#cvtTree .cvt-node.is-file')]
          .find(n => (n.dataset.treePath || '').toLowerCase() === rel.toLowerCase());
        activeNode?.scrollIntoView({ block: 'nearest' });
      }
    }

    pane._fetchTreeDir = fetchTreeDir;
    const back = document.createElement('button');
    back.id = 'cvtBackProject';
    back.type = 'button';
    back.hidden = true;
    back.textContent = zh ? '← 返回项目' : '← Project';
    back.onclick = returnToProjectRoot;
    pane.querySelector('.cvt-head').after(back);
    pane._loadFileBrowser = loadFileBrowser;
    pane._revealActiveInTree = revealActiveInTree;
    pane._renderTreeView = renderTreeView;
    pane._returnToProjectRoot = returnToProjectRoot;

    // Sidebar mode switcher: Files | Full-Text Search | Git
    function setSidebarMode(nextMode) {
      sidebarMode = ['files', 'search', 'git'].includes(nextMode) ? nextMode : 'files';
      pane.querySelectorAll('.cvt-mode-tab').forEach(btn => {
        const on = btn.dataset.cvtMode === sidebarMode;
        btn.classList.toggle('is-on', on);
        btn.setAttribute('aria-selected', String(on));
      });
      const filesP = pane.querySelector('#cvtFilesPanel');
      const searchP = pane.querySelector('#cvtFullSearchPanel');
      const gitP = pane.querySelector('#cvtGitPanel');
      if (filesP) filesP.hidden = sidebarMode !== 'files';
      if (searchP) searchP.hidden = sidebarMode !== 'search';
      if (gitP) gitP.hidden = sidebarMode !== 'git';
      if (sidebarMode === 'search') {
        requestAnimationFrame(() => pane.querySelector('#cvtFtQuery')?.focus());
      } else if (sidebarMode === 'git') {
        if (!gitScmCtrl && gitP && globalThis.CcodeGitScm?.createPanel) {
          gitScmCtrl = globalThis.CcodeGitScm.createPanel(gitP, {
            getConversationId: () => (typeof conversationId === 'string' && conversationId ? conversationId : 'default'),
            showDiff: (diffData, opts) => {
              gitDiffActive = true;
              editMode = false;
              historyOpen = false;
              const hd = pane.querySelector('#cvHistoryDrawer');
              if (hd) hd.hidden = true;
              const cb = pane.querySelector('#cvConflictBar');
              if (cb) cb.hidden = true;
              const es = pane.querySelector('#cvEditStage');
              if (es) es.hidden = true;
              const ll = pane.querySelector('#cvLines');
              if (ll) {
                ll.hidden = false;
                globalThis.CcodeGitScm.renderHunkDiff(ll, diffData, opts);
              }
            },
            openFile: relPath => { gitDiffActive = false; openFile(relPath); },
          });
        }
        gitScmCtrl?.refresh();
      } else {
        gitDiffActive = false;
        if (!treeCache.has('')) loadFileBrowser();
      }
    }
    pane._setSidebarMode = setSidebarMode;
    pane.querySelectorAll('.cvt-mode-tab').forEach(btn => {
      btn.addEventListener('click', () => setSidebarMode(btn.dataset.cvtMode));
    });

    // Full-Text Search controller (Active Project + All Recent Projects)
    let ftRegex = false;
    let ftCase = false;
    let ftSeq = 0;
    const ftQueryEl = pane.querySelector('#cvtFtQuery');
    const ftGlobEl = pane.querySelector('#cvtFtGlob');
    const ftAllEl = pane.querySelector('#cvtFtAllProjects');
    const ftRegexBtn = pane.querySelector('#cvtFtRegex');
    const ftCaseBtn = pane.querySelector('#cvtFtCase');
    const ftStatusEl = pane.querySelector('#cvtFtStatus');
    const ftResultsEl = pane.querySelector('#cvtFtResults');

    async function runFullTextSearch() {
      const q = String(ftQueryEl?.value || '').trim();
      const zhLoc = typeof lang === 'undefined' || lang === 'zh';
      if (!q) {
        if (ftStatusEl) ftStatusEl.textContent = '';
        if (ftResultsEl) ftResultsEl.replaceChildren();
        return;
      }
      const seq = ++ftSeq;
      const allProjects = Boolean(ftAllEl?.checked);
      const cid = typeof conversationId === 'string' && conversationId ? conversationId : 'default';
      const params = new URLSearchParams({
        q,
        conversation_id: cid,
        regex: String(ftRegex),
        case_sensitive: String(ftCase),
        glob: String(ftGlobEl?.value || '').trim(),
        max_results: '200',
      });
      if (ftStatusEl) ftStatusEl.textContent = zhLoc ? '正在全文搜索…' : 'Searching…';
      try {
        const endpoint = allProjects ? '/api/projects/search?' : '/api/project/search?';
        const res = await fetch(endpoint + params.toString());
        const data = await res.json().catch(() => ({}));
        if (seq !== ftSeq) return;
        if (!res.ok) throw new Error(data.detail || ('HTTP ' + res.status));
        const total = Number(data.total_matches || 0);
        const trunc = data.truncated ? (zhLoc ? '（已截断）' : ' (truncated)') : '';
        if (ftStatusEl) {
          ftStatusEl.textContent = allProjects
            ? (zhLoc ? `${data.projects_searched || 0} 个项目 · ${total} 处匹配${trunc}` : `${data.projects_searched || 0} projects · ${total} hits${trunc}`)
            : (zhLoc ? `${data.files_scanned || 0} 个文件 · ${total} 处匹配${trunc}` : `${data.files_scanned || 0} files · ${total} hits${trunc}`);
        }
        const frag = document.createDocumentFragment();
        const renderFileGroup = (fileObj, projLabel) => {
          const grp = document.createElement('div');
          grp.className = 'cvt-ft-group';
          const hdr = document.createElement('div');
          hdr.className = 'cvt-ft-file';
          hdr.title = fileObj.full_path || fileObj.path;
          hdr.innerHTML =
            (projLabel ? `<span class="cvt-ft-proj">${escHtml(projLabel)}</span>` : '') +
            `<span class="cvt-ft-path">${escHtml(fileObj.path)}</span>` +
            `<span class="cvt-ft-cnt">${fileObj.count || (fileObj.matches?.length || 0)}</span>`;
          grp.appendChild(hdr);
          for (const hit of (fileObj.matches || [])) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'cvt-ft-hit';
            const txt = String(hit.text || '');
            const ms = Math.max(0, Number(hit.match_start || 0));
            const me = Math.max(ms, Math.min(txt.length, Number(hit.match_end || ms)));
            const snippetHtml = escHtml(txt.slice(0, ms)) + '<mark>' + escHtml(txt.slice(ms, me)) + '</mark>' + escHtml(txt.slice(me));
            btn.innerHTML = `<span class="cvt-ft-ln">${hit.line}</span><span class="cvt-ft-txt">${snippetHtml}</span>`;
            btn.addEventListener('click', () => {
              gitDiffActive = false;
              openFile(hit.full_path || hit.path, { startLine: hit.line });
            });
            grp.appendChild(btn);
          }
          frag.appendChild(grp);
        };
        if (allProjects && Array.isArray(data.projects)) {
          for (const proj of data.projects) {
            for (const f of (proj.files || [])) renderFileGroup(f, proj.root_name || proj.root);
          }
        } else if (Array.isArray(data.files)) {
          for (const f of data.files) renderFileGroup(f, '');
        }
        if (!frag.childNodes.length) {
          ftResultsEl.innerHTML = `<div class="cvt-empty">${zhLoc ? '未找到匹配内容' : 'No matches found'}</div>`;
        } else {
          ftResultsEl.replaceChildren(frag);
        }
      } catch (err) {
        if (seq !== ftSeq) return;
        if (ftStatusEl) ftStatusEl.textContent = err?.message || 'Search failed';
        if (ftResultsEl) ftResultsEl.replaceChildren();
      }
    }
    ftCaseBtn?.addEventListener('click', () => {
      ftCase = !ftCase;
      ftCaseBtn.classList.toggle('is-on', ftCase);
      ftCaseBtn.setAttribute('aria-pressed', String(ftCase));
      if (ftQueryEl?.value.trim()) runFullTextSearch();
    });
    ftRegexBtn?.addEventListener('click', () => {
      ftRegex = !ftRegex;
      ftRegexBtn.classList.toggle('is-on', ftRegex);
      ftRegexBtn.setAttribute('aria-pressed', String(ftRegex));
      if (ftQueryEl?.value.trim()) runFullTextSearch();
    });
    ftAllEl?.addEventListener('change', () => { if (ftQueryEl?.value.trim()) runFullTextSearch(); });
    pane.querySelector('#cvtFtGo')?.addEventListener('click', runFullTextSearch);
    ftQueryEl?.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); runFullTextSearch(); } });
    ftGlobEl?.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); runFullTextSearch(); } });

    pane.querySelector('#cvtRootBtn')?.addEventListener('click', returnToProjectRoot);
    pane.querySelector('#cvtBackRootBtn')?.addEventListener('click', returnToProjectRoot);
    pane.querySelector('#cvtTree')?.addEventListener('scroll', ev => {
      const nextScrolled = ev.target.scrollTop > 40;
      if (nextScrolled !== treeScrolledDown) {
        treeScrolledDown = nextScrolled;
        updateReturnRootVisibility();
      }
    }, { passive: true });

    // Resizer for the File Tree width
    const treeResizer = pane.querySelector('#cvtResizerX');
    treeResizer?.addEventListener('mousedown', ev => {
      ev.preventDefault();
      const drawer = pane.querySelector('#cvFileDrawer');
      if (!drawer) return;
      const startX = ev.clientX;
      const startW = drawer.getBoundingClientRect().width;
      const onMove = moveEv => {
        const nextW = Math.max(165, Math.min(360, Math.round(startW + (moveEv.clientX - startX))));
        const px = nextW + 'px';
        pane.style.setProperty('--cv-tree-w', px);
        try { localStorage.setItem('ccode.cv.tree_w', px); } catch {}
      };
      const onUp = () => {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
      };
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    });

    pane.querySelector('#cvtCollapseBtn')?.addEventListener('click', () => {
      expandedDirs.clear();
      renderTreeView();
      schedulePersistProjectState();
    });
    pane.querySelector('#cvtRefreshBtn')?.addEventListener('click', () => loadFileBrowser({ force: true }));
    pane.querySelector('#cvtRevealBtn')?.addEventListener('click', () => {
      treeFilterQuery = '';
      treeFilterResults = null;
      const si = pane.querySelector('#cvtSearchInput');
      if (si) si.value = '';
      revealActiveInTree({ scroll: true });
    });
    pane.querySelector('#cvtSearchInput')?.addEventListener('input', ev => {
      const q = String(ev.target.value || '').trim();
      treeFilterQuery = q;
      clearTimeout(treeFilterTimer);
      if (!q) {
        treeFilterResults = null;
        renderTreeView();
        return;
      }
      if (treeLocation) {
        treeFilterResults = [...treeCache.values()].flat().filter(e => e.kind === 'file' && e.name.toLowerCase().includes(q.toLowerCase()));
        renderTreeView();
        return;
      }
      const seq = ++treeFilterSeq;
      treeFilterTimer = setTimeout(async () => {
        try {
          const cid = typeof conversationId === 'string' && conversationId ? conversationId : 'default';
          const r = await fetch('/api/project/tree?conversation_id=' + encodeURIComponent(cid) + '&q=' + encodeURIComponent(q) + '&include_all=true');
          if (!r.ok || seq !== treeFilterSeq) return;
          const data = await r.json();
          if (seq !== treeFilterSeq) return;
          treeFilterResults = Array.isArray(data.entries) ? data.entries : [];
          renderTreeView();
        } catch {}
      }, 85);
    });

    let editorLineCount = 0;
    let editorActiveLine = 1;
    let editorSearchMatches = [];
    let editorSearchIndex = -1;

    function detectIndentUnit(text, fileName) {
      const sample = String(text || '').split('\n').slice(0, 60);
      let tabs = 0, sp2 = 0, sp4 = 0;
      for (const line of sample) {
        if (/^\t+/.test(line)) tabs++;
        else if (/^ {4}\S/.test(line)) sp4++;
        else if (/^ {2}\S/.test(line)) sp2++;
      }
      if (tabs > sp2 && tabs > sp4) return '\t';
      if (sp4 > sp2) return '    ';
      if (sp2 > 0) return '  ';
      const ext = String(fileName || '').split('.').pop().toLowerCase();
      return ['py', 'pyi', 'java', 'cs', 'rs', 'php', 'c', 'cpp', 'h', 'hpp'].includes(ext) ? '    ' : '  ';
    }

    function insertTextWithUndo(editor, text, start, end) {
      editor.focus();
      editor.setSelectionRange(start, end);
      let ok = false;
      try { ok = document.execCommand('insertText', false, text); } catch {}
      if (!ok) {
        editor.setRangeText(text, start, end, 'end');
        editor.dispatchEvent(new Event('input', { bubbles: true }));
      }
    }

    function renderEditorGutter(text, activeLine = 1) {
      const gutter = pane.querySelector('#cvEditGutter');
      if (!gutter) return;
      const lines = String(text || '').split('\n').length;
      if (lines !== editorLineCount) {
        editorLineCount = lines;
        const frag = document.createDocumentFragment();
        for (let i = 1; i <= lines; i++) {
          const span = document.createElement('span');
          span.className = 'cv-eg-ln' + (i === activeLine ? ' is-active' : '');
          span.textContent = String(i);
          frag.appendChild(span);
        }
        gutter.replaceChildren(frag);
        editorActiveLine = activeLine;
        return;
      }
      if (activeLine !== editorActiveLine) {
        gutter.children[editorActiveLine - 1]?.classList.remove('is-active');
        gutter.children[activeLine - 1]?.classList.add('is-active');
        editorActiveLine = activeLine;
      }
    }

    let editorHlText = null;
    let editorHlExt = '';
    clearEditorHlCacheFn = () => {
      editorHlText = null;
      editorHlExt = '';
      const hlCode = pane.querySelector('#cvEditHlCode');
      if (hlCode && !editMode) hlCode.textContent = '';
    };
    function renderEditorHighlight(text, fileName) {
      const hlCode = pane.querySelector('#cvEditHlCode');
      const hlPre = pane.querySelector('#cvEditHl');
      const editor = pane.querySelector('#cvEditor');
      if (!hlCode || !hlPre) return;
      const rawName = String(fileName || '');
      const ext = rawName.includes('.') ? rawName.split('.').pop().toLowerCase() : rawName.toLowerCase();
      const raw = String(text ?? '');
      if (raw !== editorHlText || ext !== editorHlExt) {
        editorHlText = raw;
        editorHlExt = ext;
        if (raw.length > 350000 || typeof highlightCodeLine !== 'function') {
          hlCode.textContent = raw + (raw.endsWith('\n') || !raw ? ' ' : '');
        } else {
          const lines = raw.split('\n');
          const html = lines.map(line => (line ? highlightCodeLine(line, ext) : '')).join('\n')
            + (raw.endsWith('\n') || !raw ? ' ' : '');
          hlCode.innerHTML = html;
        }
      }
      if (editor) {
        if (wrapLines) {
          const sbw = Math.max(0, editor.offsetWidth - editor.clientWidth);
          hlPre.style.paddingRight = (16 + sbw) + 'px';
        } else {
          hlPre.style.paddingRight = '';
        }
        hlPre.scrollTop = editor.scrollTop;
        hlPre.scrollLeft = editor.scrollLeft;
      }
    }

    function syncEditorMeta(current, { savedNotice = false } = {}) {
      const editor = pane.querySelector('#cvEditor');
      const sbPos = pane.querySelector('#cvSbPos');
      const sbLines = pane.querySelector('#cvSbLines');
      const sbState = pane.querySelector('#cvSbState');
      const saveBtn = pane.querySelector('#cvSaveBtn');
      const discardBtn = pane.querySelector('#cvDiscardBtn');
      const zhLoc = typeof lang === 'undefined' || lang === 'zh';
      if (!editor || !current) return;
      const val = editor.value;
      const pos = Math.max(0, editor.selectionStart || 0);
      const before = val.slice(0, pos);
      const lastNl = before.lastIndexOf('\n');
      const ln = before.split('\n').length;
      const col = pos - lastNl;
      const total = val.split('\n').length;
      renderEditorGutter(val, ln);
      renderEditorHighlight(val, current.name);
      if (sbLines) sbLines.textContent = zhLoc ? `${total} 行` : `${total} lines`;
      if (sbPos) sbPos.textContent = zhLoc ? `行 ${ln}, 列 ${col}` : `Ln ${ln}, Col ${col}`;
      if (sbState) {
        sbState.hidden = false;
        sbState.classList.toggle('is-dirty', !!current.dirty);
        sbState.classList.toggle('is-saved', !current.dirty && savedNotice);
        sbState.textContent = current.dirty
          ? (zhLoc ? '未保存' : 'Modified')
          : savedNotice
            ? (zhLoc ? '已保存' : 'Saved')
            : (zhLoc ? '编辑中' : 'Editing');
      }
      if (saveBtn) {
        saveBtn.hidden = false;
        saveBtn.disabled = !!current.saving;
        saveBtn.classList.toggle('is-dirty', !!current.dirty);
        saveBtn.textContent = current.saving
          ? (zhLoc ? '保存中…' : 'Saving…')
          : (zhLoc ? '保存' : 'Save');
      }
      if (discardBtn) discardBtn.hidden = !current.dirty;
    }

    function focusEditorLine(lineNum) {
      const editor = pane.querySelector('#cvEditor');
      const gutter = pane.querySelector('#cvEditGutter');
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!editor || !current) return;
      const lines = editor.value.split('\n');
      const targetLn = Math.max(1, Math.min(lines.length, Number(lineNum) || 1));
      let offset = 0;
      for (let i = 0; i < targetLn - 1; i++) offset += lines[i].length + 1;
      editor.focus();
      editor.setSelectionRange(offset, offset);
      const lineH = parseFloat(getComputedStyle(editor).lineHeight) || 20.6;
      const top = Math.max(0, Math.round((targetLn - 5) * lineH));
      editor.scrollTop = top;
      if (gutter) gutter.scrollTop = editor.scrollTop;
      const hlPre = pane.querySelector('#cvEditHl');
      if (hlPre) {
        hlPre.scrollTop = editor.scrollTop;
        hlPre.scrollLeft = editor.scrollLeft;
      }
      syncEditorMeta(current);
    }

    function buildSimpleLineDiffHtml(diskText, localText) {
      const a = String(diskText ?? '').split('\n');
      const b = String(localText ?? '').split('\n');
      const maxLen = Math.min(200, Math.max(a.length, b.length));
      let html = '';
      for (let i = 0; i < maxLen; i++) {
        const la = a[i];
        const lb = b[i];
        if (la === lb) {
          if (i < 4 || (i > 0 && a[i - 1] !== b[i - 1]) || (i + 1 < maxLen && a[i + 1] !== b[i + 1])) {
            html += `<div class="cv-cdiff-ln is-ctx">  ${escHtml(la ?? '')}</div>`;
          }
        } else {
          if (la !== undefined) html += `<div class="cv-cdiff-ln is-del">- ${escHtml(la)}</div>`;
          if (lb !== undefined) html += `<div class="cv-cdiff-ln is-add">+ ${escHtml(lb)}</div>`;
        }
      }
      return html || '<div class="cv-cdiff-ln is-ctx">(内容不同)</div>';
    }

    function makeDraftCopyPath(origPath) {
      const str = String(origPath || '');
      const sepIdx = Math.max(str.lastIndexOf('/'), str.lastIndexOf('\\'));
      const dir = sepIdx >= 0 ? str.slice(0, sepIdx + 1) : '';
      const base = sepIdx >= 0 ? str.slice(sepIdx + 1) : str;
      const dotIdx = base.lastIndexOf('.');
      if (dotIdx > 0) {
        return dir + base.slice(0, dotIdx) + '_draft_copy' + base.slice(dotIdx);
      }
      return dir + base + '_draft_copy';
    }

    function renderConflictBar(current) {
      const bar = pane.querySelector('#cvConflictBar');
      if (!bar) return;
      const conflict = current?._conflict;
      if (!conflict) {
        bar.hidden = true;
        bar.replaceChildren();
        return;
      }
      const zhLoc = typeof lang === 'undefined' || lang === 'zh';
      bar.hidden = false;
      bar.innerHTML =
        `<div class="cv-conflict-head">` +
          `<div class="cv-conflict-title">⚠ ${escHtml(conflict.detail || (zhLoc ? '检测到保存冲突（409）：磁盘文件已被外部修改。' : 'Save conflict (409): file changed on disk.'))}</div>` +
          `<div class="cv-conflict-actions">` +
            `<button type="button" class="cv-pill-btn" id="cvConflictReloadBtn">${zhLoc ? '重新加载磁盘版本' : 'Reload from disk'}</button>` +
            `<button type="button" class="cv-pill-btn is-save" id="cvConflictForceBtn">${zhLoc ? '强制覆盖保存' : 'Force overwrite'}</button>` +
            `<button type="button" class="cv-pill-btn" id="cvConflictCopyBtn">${zhLoc ? '另存为副本' : 'Save as copy'}</button>` +
          `</div>` +
        `</div>` +
        `<details class="cv-conflict-diff" open>` +
          `<summary>${zhLoc ? '差异对比（- 磁盘最新版本 / + 本地草稿）' : 'Diff (- Disk latest / + Local draft)'}</summary>` +
          `<div class="cv-conflict-diff-body">${buildSimpleLineDiffHtml(conflict.currentContent, conflict.draftContent)}</div>` +
        `</details>`;

      bar.querySelector('#cvConflictReloadBtn')?.addEventListener('click', async () => {
        delete current._conflict;
        delete current.draftContent;
        current.dirty = false;
        persistCurrentScopeNow();
        renderConflictBar(current);
        await openFile(current.path, { forceReload: true });
        if (typeof toast === 'function') toast(zhLoc ? '已重新加载磁盘最新版本' : 'Reloaded from disk', 'inf');
      });

      bar.querySelector('#cvConflictForceBtn')?.addEventListener('click', async () => {
        const latestRev = conflict.deleted ? null : (conflict.currentRevision || null);
        delete current._conflict;
        current.revision = latestRev;
        renderConflictBar(current);
        await saveActiveEditor({ overrideRevision: latestRev });
      });

      bar.querySelector('#cvConflictCopyBtn')?.addEventListener('click', async () => {
        const copyPath = makeDraftCopyPath(current.path);
        const contentToSave = current.draftContent ?? pane.querySelector('#cvEditor')?.value ?? '';
        try {
          const res = await fetch('/api/file-save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              path: copyPath,
              revision: null,
              content: contentToSave,
              conversation_id: typeof conversationId === 'string' ? conversationId : null,
            }),
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok || !data.ok) throw new Error(data.detail || ('HTTP ' + res.status));
          delete current._conflict;
          renderConflictBar(current);
          pane._loadFileBrowser?.({ force: true });
          if (typeof toast === 'function') toast((zhLoc ? '已另存草稿副本：' : 'Saved draft copy: ') + copyPath.split(/[\\/]/).pop(), 'ok');
          await openFile(data.path || copyPath);
        } catch (err) {
          if (typeof toast === 'function') toast((zhLoc ? '另存副本失败：' : 'Save copy failed: ') + (err?.message || ''), 'err');
        }
      });
    }

    function updateMdSplitPreview(current) {
      const stage = pane.querySelector('#cvEditStage');
      const prevEl = pane.querySelector('#cvEditPreview');
      const editor = pane.querySelector('#cvEditor');
      if (!stage || !prevEl) return;
      const rawName = String(current?.name || '');
      const extLow = rawName.includes('.') ? rawName.split('.').pop().toLowerCase() : '';
      const isMd = extLow === 'md' || extLow === 'markdown' || extLow === 'mdx';
      const show = Boolean(editMode && mdSplitPreview && isMd && current);
      stage.classList.toggle('is-md-split', show);
      prevEl.hidden = !show;
      if (!show) return;
      const text = editor ? editor.value : String(current.draftContent ?? current.content ?? '');
      const html = globalThis.CCodeMarkdown?.render
        ? globalThis.CCodeMarkdown.render(text, { headingIds: true })
        : '<pre>' + escHtml(text) + '</pre>';
      prevEl.innerHTML = '<div class="cv-md-body">' + html + '</div>';
    }

    function scheduleMdSplitPreview(current) {
      clearTimeout(mdSplitTimer);
      mdSplitTimer = setTimeout(() => updateMdSplitPreview(current), 110);
    }

    async function loadFileHistory(current) {
      const drawer = pane.querySelector('#cvHistoryDrawer');
      if (!drawer || !current?.path || current.virtual) return;
      const zhLoc = typeof lang === 'undefined' || lang === 'zh';
      drawer.innerHTML = `<div class="cv-hist-head"><strong>${zhLoc ? '历史版本与回滚' : 'Version History & Rollback'}</strong><button type="button" class="cv-btn" data-hist-close>×</button></div><div class="cv-hist-body"><div class="cvt-empty">${zhLoc ? '正在加载历史快照…' : 'Loading snapshots…'}</div></div>`;
      drawer.querySelector('[data-hist-close]')?.addEventListener('click', () => {
        historyOpen = false;
        drawer.hidden = true;
        pane.querySelector('#cvHistoryBtn')?.classList.remove('is-on');
      });
      try {
        const q = new URLSearchParams({ path: current.path, limit: '30' });
        if (typeof conversationId === 'string' && conversationId) q.set('conversation_id', conversationId);
        const res = await fetch('/api/files/history?' + q.toString());
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || ('HTTP ' + res.status));
        const versions = Array.isArray(data.versions) ? data.versions : [];
        const body = drawer.querySelector('.cv-hist-body');
        if (!body) return;
        if (!versions.length) {
          body.innerHTML = `<div class="cvt-empty">${zhLoc ? '暂无历史备份版本（保存文件或执行任务修改后将自动记录快照）' : 'No snapshots yet'}</div>`;
          return;
        }
        const frag = document.createDocumentFragment();
        for (const ver of versions) {
          const card = document.createElement('div');
          card.className = 'cv-hist-item';
          const tsStr = ver.timestamp ? new Date(ver.timestamp * 1000).toLocaleString() : '—';
          const srcTag = ver.source === 'task_studio' ? 'Task' : 'Backup';
          const diffHtml = ver.diff
            ? '<pre class="cv-hist-diff">' + ver.diff.split('\n').slice(0, 80).map(ln => {
                const cls = ln.startsWith('+') && !ln.startsWith('+++') ? 'is-add'
                  : ln.startsWith('-') && !ln.startsWith('---') ? 'is-del'
                  : ln.startsWith('@@') ? 'is-hunk' : '';
                return `<span class="cv-hist-dline ${cls}">${escHtml(ln)}</span>`;
              }).join('\n') + '</pre>'
            : `<div class="cv-hist-same">${zhLoc ? '与当前内容一致' : 'Identical to current file'}</div>`;
          card.innerHTML =
            `<div class="cv-hist-row">` +
              `<div class="cv-hist-meta"><span class="cv-hist-badge">${escHtml(srcTag)}</span><span class="cv-hist-lbl">${escHtml(ver.label || '')}</span><span class="cv-hist-ts">${escHtml(tsStr)}</span></div>` +
              `<button type="button" class="cv-pill-btn is-revert" data-rb-id="${escHtml(ver.id)}">${zhLoc ? '回滚到此版本' : 'Rollback'}</button>` +
            `</div>` +
            `<details class="cv-hist-details"><summary>${zhLoc ? '查看与当前文件的差异' : 'View diff vs current'}</summary>${diffHtml}</details>`;
          card.querySelector('[data-rb-id]')?.addEventListener('click', async ev => {
            const btn = ev.currentTarget;
            if (!confirm(zhLoc ? `确定将 ${current.name} 回滚到此版本？（系统会自动备份当前内容）` : `Rollback ${current.name} to this version?`)) return;
            btn.disabled = true;
            try {
              const r = await fetch('/api/files/rollback', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  conversation_id: typeof conversationId === 'string' ? conversationId : null,
                  path: current.path,
                  version_id: ver.id,
                  backup_id: ver.backup_id || null,
                  task_id: ver.task_id || null,
                  seq: ver.seq || null,
                }),
              });
              const out = await r.json().catch(() => ({}));
              if (!r.ok || !out.ok) throw new Error(out.detail || ('HTTP ' + r.status));
              delete current.draftContent;
              delete current._conflict;
              current.dirty = false;
              current.content = out.content ?? '';
              current.revision = out.revision ?? current.revision;
              current._lines = null;
              persistCurrentScopeNow();
              renderConflictBar(current);
              renderActiveTab();
              loadFileHistory(current);
              if (typeof toast === 'function') toast(zhLoc ? '已回滚至所选历史版本' : 'Rolled back file version', 'ok');
            } catch (err) {
              if (typeof toast === 'function') toast((zhLoc ? '回滚失败：' : 'Rollback failed: ') + (err?.message || ''), 'err');
            } finally {
              btn.disabled = false;
            }
          });
          frag.appendChild(card);
        }
        body.replaceChildren(frag);
      } catch (err) {
        const body = drawer.querySelector('.cv-hist-body');
        if (body) body.innerHTML = `<div class="cvt-empty">${escHtml(err?.message || 'Failed')}</div>`;
      }
    }

    function discardActiveEdits() {
      const current = openTabs.find(t => t.path === activeTabPath);
      const editor = pane.querySelector('#cvEditor');
      if (!current || !current.dirty) return;
      if (!confirmDiscard(current)) return;
      delete current.draftContent;
      delete current._conflict;
      current.dirty = false;
      persistCurrentScopeNow();
      renderConflictBar(current);
      if (editor) editor.value = String(current.content || '');
      const activeTabEl = pane.querySelector('.cv-tab.is-active .cv-tab-dirty');
      if (activeTabEl) activeTabEl.hidden = true;
      pane._renderTreeView?.();
      syncEditorMeta(current);
      updateMdSplitPreview(current);
      if (typeof toast === 'function') toast(lang === 'zh' ? '已放弃未保存的修改' : 'Discarded unsaved changes', 'inf');
    }

    async function saveActiveEditor(opts = {}) {
      const current = openTabs.find(t => t.path === activeTabPath);
      const editor = pane.querySelector('#cvEditor');
      if (!current || !editor || current.saving || current.truncated || current.virtual) return;
      if (scopeKey() !== tabScope) { switchTabScope(); return; }
      current.saving = true;
      syncEditorMeta(current);
      const nextContent = editor.value;
      const submitRev = 'overrideRevision' in opts ? opts.overrideRevision : current.revision;
      try {
        const r = await fetch('/api/file-save', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({path: current.path, revision: submitRev, content: nextContent, conversation_id: typeof conversationId === 'string' ? conversationId : null})
        });
        if (r.status === 409) {
          let payload = {};
          try { payload = await r.json(); } catch {}
          current._conflict = {
            detail: payload?.detail || '文件已在其他位置修改或删除，草稿已保留，请比对后再保存。',
            currentContent: payload?.current_content ?? '',
            currentRevision: payload?.current_revision ?? null,
            deleted: Boolean(payload?.deleted),
            draftContent: nextContent,
          };
          renderConflictBar(current);
          if (typeof toast === 'function') toast(current._conflict.detail, 'err');
          return;
        }
        if (!r.ok) {
          let detail = '';
          try {
            const j = await r.json();
            detail = j?.detail || '';
          } catch {
            detail = await r.text().catch(() => '');
          }
          throw new Error(detail || ('HTTP ' + r.status));
        }
        const saved = await r.json();
        if (!saved.ok || !saved.revision) throw new Error('保存结果未确认');
        delete current._conflict;
        renderConflictBar(current);
        current.revision = saved.revision;
        current.content = nextContent;
        current._lines = null;
        current.dirty = current.draftContent != null && current.draftContent !== nextContent;
        if (!current.dirty) delete current.draftContent;
        persistCurrentScopeNow();
        if (!openTabs.includes(current)) return;
        const activeTabEl = current.path === activeTabPath && pane.querySelector('.cv-tab.is-active .cv-tab-dirty');
        if (activeTabEl) activeTabEl.hidden = !current.dirty;
        pane._renderTreeView?.();
        if (current.path === activeTabPath && !pane.hidden) {
          if (editMode) syncEditorMeta(current, { savedNotice: !current.dirty });
          else renderActiveTab();
        }
        if (historyOpen) loadFileHistory(current);
        if (typeof toast === 'function') toast(lang === 'zh' ? '已保存 ' + current.name : 'Saved ' + current.name, 'ok');
      } catch (err) {
        if (typeof toast === 'function') toast((lang === 'zh' ? '保存失败: ' : 'Save failed: ') + (err?.message || ''), 'err');
      } finally {
        current.saving = false;
        if (openTabs.includes(current) && current.path === activeTabPath && editMode) syncEditorMeta(current, { savedNotice: !current.dirty });
      }
    }

    pane._saveActiveEditor = saveActiveEditor;
    pane._isEditMode = () => editMode;
    pane._focusEditorLine = focusEditorLine;
    pane._syncEditorMeta = syncEditorMeta;
    pane._renderConflictBar = renderConflictBar;
    pane._updateMdSplitPreview = updateMdSplitPreview;
    pane._loadFileHistory = loadFileHistory;

    function highlightEditorMatch(match, focusEditor = false) {
      const editor = pane.querySelector('#cvEditor');
      const gutter = pane.querySelector('#cvEditGutter');
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!editor || !match) return;
      const lineNum = editor.value.slice(0, match.start).split('\n').length;
      const lineH = parseFloat(getComputedStyle(editor).lineHeight) || 20.6;
      editor.scrollTop = Math.max(0, Math.round((lineNum - 5) * lineH));
      if (gutter) gutter.scrollTop = editor.scrollTop;
      const hlPre = pane.querySelector('#cvEditHl');
      if (hlPre) {
        hlPre.scrollTop = editor.scrollTop;
        hlPre.scrollLeft = editor.scrollLeft;
      }
      if (focusEditor) {
        editor.focus();
        editor.setSelectionRange(match.start, match.end);
        syncEditorMeta(current);
      } else {
        renderEditorGutter(editor.value, lineNum);
      }
    }

    function applySearch(query) {
      const linesEl = pane.querySelector('#cvLines');
      const countEl = pane.querySelector('#cvSearchCount');
      const editor = pane.querySelector('#cvEditor');
      if (editMode && editor) {
        editorSearchMatches = [];
        editorSearchIndex = -1;
        const q = String(query || '').trim();
        if (q.startsWith(':')) {
          const ln = parseInt(q.slice(1), 10);
          if (ln > 0) {
            focusEditorLine(ln);
            if (countEl) countEl.textContent = 'L' + ln;
            return;
          }
          if (countEl) countEl.textContent = '0/0';
          return;
        }
        if (!q) {
          if (countEl) countEl.textContent = '0/0';
          return;
        }
        const hay = editor.value.toLowerCase();
        const needle = q.toLowerCase();
        let idx = 0;
        while ((idx = hay.indexOf(needle, idx)) !== -1) {
          editorSearchMatches.push({ start: idx, end: idx + needle.length });
          idx += Math.max(1, needle.length);
          if (editorSearchMatches.length >= 2000) break;
        }
        if (editorSearchMatches.length) {
          editorSearchIndex = 0;
          highlightEditorMatch(editorSearchMatches[0], false);
        }
        if (countEl) countEl.textContent = editorSearchMatches.length ? `${editorSearchIndex + 1}/${editorSearchMatches.length}` : '0/0';
        return;
      }
      if (!linesEl) return;
      linesEl.querySelectorAll('.cv-line.is-search-match, .cv-line.is-search-current, .cv-md-body .is-search-match, .cv-md-body .is-search-current').forEach(el => {
        el.classList.remove('is-search-match', 'is-search-current');
      });
      searchMatches = [];
      searchIndex = -1;
      const q = String(query || '').trim();
      const mdBody = linesEl.querySelector('.cv-md-body');
      if (q.startsWith(':')) {
        const ln = parseInt(q.slice(1), 10);
        if (ln > 0) {
          if (mdBody) {
            const cur = openTabs.find(t => t.path === activeTabPath);
            if (cur) {
              cur._mdMode = 'source';
              renderActiveTab({ startLine: ln });
              if (countEl) countEl.textContent = 'L' + ln;
              return;
            }
          }
          if (codeChunkVirtualList) {
            const targetChunk = Math.floor((ln - 1) / CV_CHUNK_SIZE);
            codeChunkVirtualList.scrollToIndex(targetChunk, 'center');
          }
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
      if (mdBody) {
        mdBody.querySelectorAll('h1,h2,h3,h4,h5,h6,p,li,blockquote,pre,tr,.md-callout').forEach(block => {
          const txt = block.textContent || '';
          if (txt.toLowerCase().includes(needle)) {
            block.classList.add('is-search-match');
            searchMatches.push(block);
          }
        });
      } else {
        linesEl.querySelectorAll('.cv-line').forEach(row => {
          const txt = row.querySelector('.cv-code')?.textContent || '';
          if (txt.toLowerCase().includes(needle)) {
            row.classList.add('is-search-match');
            searchMatches.push(row);
          }
        });
      }
      if (searchMatches.length) {
        searchIndex = 0;
        searchMatches[0].classList.add('is-search-current');
        searchMatches[0].scrollIntoView({block: 'center', behavior: 'smooth'});
      }
      if (countEl) countEl.textContent = searchMatches.length ? `${searchIndex + 1}/${searchMatches.length}` : '0/0';
    }

    function stepSearch(delta) {
      const countEl = pane.querySelector('#cvSearchCount');
      if (editMode) {
        if (!editorSearchMatches.length) return;
        editorSearchIndex = (editorSearchIndex + delta + editorSearchMatches.length) % editorSearchMatches.length;
        highlightEditorMatch(editorSearchMatches[editorSearchIndex], true);
        if (countEl) countEl.textContent = `${editorSearchIndex + 1}/${editorSearchMatches.length}`;
        return;
      }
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
      try { localStorage.setItem('ccode.cv.tree_open', fileBrowserOpen ? '1' : '0'); } catch {}
      ev.currentTarget.classList.toggle('is-on', fileBrowserOpen);
      const drawer = pane.querySelector('#cvFileDrawer');
      drawer.hidden = !fileBrowserOpen;
      pane.classList.toggle('has-tree', fileBrowserOpen);
      if (fileBrowserOpen) {
        if (!treeCache.has('')) loadFileBrowser();
        else if (activeTabPath) revealActiveInTree({ scroll: false });
      }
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
    pane.querySelector('#cvMdPreviewBtn')?.addEventListener('click', () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!current) return;
      current._mdMode = 'preview';
      editMode = false;
      diffMode = false;
      setInspectOpen(false);
      renderActiveTab();
    });
    pane.querySelector('#cvMdSourceBtn')?.addEventListener('click', () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!current) return;
      current._mdMode = 'source';
      editMode = false;
      diffMode = false;
      setInspectOpen(false);
      renderActiveTab();
    });
    pane.querySelector('#cvMdSplitBtn')?.addEventListener('click', () => {
      mdSplitPreview = !mdSplitPreview;
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!editMode && current) editMode = true;
      diffMode = false;
      setInspectOpen(false);
      renderActiveTab();
    });
    pane.querySelector('#cvHistoryBtn')?.addEventListener('click', () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      const drawer = pane.querySelector('#cvHistoryDrawer');
      const btn = pane.querySelector('#cvHistoryBtn');
      if (!current || current.virtual || !drawer) return;
      historyOpen = !historyOpen;
      drawer.hidden = !historyOpen;
      btn?.classList.toggle('is-on', historyOpen);
      if (historyOpen) loadFileHistory(current);
    });
    pane.querySelector('#cvEditBtn').addEventListener('click', () => {
      editMode = !editMode;
      diffMode = false;
      setInspectOpen(false);
      renderActiveTab(editMode && selStartLine > 0 ? { focusLine: selStartLine } : {});
    });
    pane.querySelector('#cvSaveBtn').addEventListener('click', () => saveActiveEditor());
    pane.querySelector('#cvDiscardBtn').addEventListener('click', discardActiveEdits);
    pane.querySelector('#cvAcceptBtn').addEventListener('click', () => applyInlineReview('accept'));
    pane.querySelector('#cvRevertBtn').addEventListener('click', () => applyInlineReview('revert'));
    const editorElRef = pane.querySelector('#cvEditor');
    const gutterElRef = pane.querySelector('#cvEditGutter');
    const hlElRef = pane.querySelector('#cvEditHl');
    editorElRef.addEventListener('scroll', () => {
      if (gutterElRef) gutterElRef.scrollTop = editorElRef.scrollTop;
      if (hlElRef) {
        hlElRef.scrollTop = editorElRef.scrollTop;
        hlElRef.scrollLeft = editorElRef.scrollLeft;
      }
    }, { passive: true });
    editorElRef.addEventListener('input', ev => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (!current) return;
      current.draftContent = ev.target.value;
      current.updatedAt = Date.now();
      const dirty = ev.target.value !== String(current.content || '');
      if (dirty !== !!current.dirty) {
        current.dirty = dirty;
        if (!openTabs.includes(current)) return;
        const activeTabEl = current.path === activeTabPath && pane.querySelector('.cv-tab.is-active .cv-tab-dirty');
        if (activeTabEl) activeTabEl.hidden = !dirty;
        pane._renderTreeView?.();
      }
      syncEditorMeta(current);
      schedulePersistDrafts();
      if (mdSplitPreview) scheduleMdSplitPreview(current);
    });
    const updateCursorFromEditor = () => {
      const current = openTabs.find(t => t.path === activeTabPath);
      if (current && editMode) syncEditorMeta(current);
    };
    editorElRef.addEventListener('click', updateCursorFromEditor);
    editorElRef.addEventListener('keyup', updateCursorFromEditor);
    editorElRef.addEventListener('keydown', ev => {
      if (ev.isComposing || ev.keyCode === 229) return;
      if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 's') {
        ev.preventDefault();
        saveActiveEditor();
        return;
      }
      if (ev.key === 'Escape') {
        ev.preventDefault();
        if (searchOpen) {
          toggleSearchBar(false);
          editorElRef.focus();
        } else {
          editMode = false;
          renderActiveTab();
        }
        return;
      }
      if (ev.key === 'Tab') {
        ev.preventDefault();
        const current = openTabs.find(t => t.path === activeTabPath);
        const unit = detectIndentUnit(editorElRef.value, current?.name);
        const start = editorElRef.selectionStart;
        const end = editorElRef.selectionEnd;
        const val = editorElRef.value;
        if (!ev.shiftKey && start === end) {
          insertTextWithUndo(editorElRef, unit, start, end);
          return;
        }
        const lineStart = val.lastIndexOf('\n', start - 1) + 1;
        const block = val.slice(lineStart, end);
        const lines = block.split('\n');
        let nextBlock;
        let firstDelta = 0;
        let totalDelta = 0;
        if (ev.shiftKey) {
          nextBlock = lines.map((line, i) => {
            let cut = 0;
            if (line.startsWith(unit)) cut = unit.length;
            else if (line.startsWith('\t')) cut = 1;
            else {
              const m = line.match(/^ +/);
              if (m) cut = Math.min(m[0].length, unit.length);
            }
            if (i === 0) firstDelta = -cut;
            totalDelta -= cut;
            return line.slice(cut);
          }).join('\n');
        } else {
          nextBlock = lines.map((line, i) => {
            if (i === 0) firstDelta = unit.length;
            totalDelta += unit.length;
            return unit + line;
          }).join('\n');
        }
        insertTextWithUndo(editorElRef, nextBlock, lineStart, end);
        editorElRef.setSelectionRange(Math.max(lineStart, start + firstDelta), Math.max(lineStart, end + totalDelta));
        updateCursorFromEditor();
        return;
      }
      if (ev.key === 'Enter' && !ev.ctrlKey && !ev.metaKey && !ev.altKey) {
        const start = editorElRef.selectionStart;
        const end = editorElRef.selectionEnd;
        const val = editorElRef.value;
        const lineStart = val.lastIndexOf('\n', start - 1) + 1;
        const currentLine = val.slice(lineStart, start);
        const indentMatch = currentLine.match(/^[ \t]*/);
        let indent = indentMatch ? indentMatch[0] : '';
        const trimmed = currentLine.trimEnd();
        if (/[{[:(]$/.test(trimmed)) {
          const current = openTabs.find(t => t.path === activeTabPath);
          indent += detectIndentUnit(val, current?.name);
        }
        if (indent) {
          ev.preventDefault();
          insertTextWithUndo(editorElRef, '\n' + indent, start, end);
          updateCursorFromEditor();
        }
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
        copyText(editMode ? (pane.querySelector('#cvEditor')?.value ?? current.content ?? '') : (current.draftContent ?? current.content ?? ''));
        if (typeof toast === 'function') toast(lang === 'zh' ? '已复制文件内容' : 'Copied file contents', 'ok');
      }
    });
    pane.querySelector('#cvReloadBtn').addEventListener('click', () => {
      if (activeTabPath) openFile(activeTabPath, {forceReload: true});
    });
    pane.querySelector('#cvWrapBtn').addEventListener('click', ev => {
      wrapLines = !wrapLines;
      ev.currentTarget.classList.toggle('is-on', wrapLines);
      pane.classList.toggle('no-wrap', !wrapLines);
      const ed = pane.querySelector('#cvEditor');
      const st = pane.querySelector('#cvEditStage');
      if (ed) ed.wrap = wrapLines ? 'soft' : 'off';
      if (st) st.classList.toggle('is-wrap', wrapLines);
      if (editMode && ed) {
        const current = openTabs.find(t => t.path === activeTabPath);
        if (current) renderEditorHighlight(ed.value, current.name);
      }
    });
    return pane;
  }

  function syncTerminalPlacement() {
    // Keep the bottom ConPTY terminal drawer cleanly docked in .main so opening
    // split-screen code review never relocates or interrupts active PTY sessions.
  }

  function renderTerminalOnlyHeader(pane) {
    const tabsEl = pane.querySelector('#cvTabs');
    if (!tabsEl) return;
    tabsEl.innerHTML =
      '<div class="cv-tab is-active" role="tab">' +
        '<span class="hc-icon ext-cfg" aria-hidden="true">{}</span>' +
        '<span class="cv-tab-name">' + (lang === 'zh' ? '项目文件' : 'Workspace files') + '</span>' +
      '</div>';
  }

  function syncTerminalPane() {
    // Terminal remains independent in .main; no-op by design.
  }

  function toggleWorkspacePane() {
    const pane = ensurePane();
    if (!pane) return;
    if (!pane.hidden) {
      closeViewer();
      return;
    }
    if (openTabs.length) {
      activeTabPath ||= openTabs.at(-1).path;
      renderActiveTab();
      if (fileBrowserOpen) pane._loadFileBrowser?.();
    } else {
      if (typeof closeRightbar === 'function') closeRightbar();
      if (window.innerWidth <= 1100) document.querySelector('.app')?.classList.add('sidebar-hidden');
      pane.hidden = false;
      document.body.classList.add('code-viewer-open');
      renderTerminalOnlyHeader(pane);
      fileBrowserOpen = true;
      const drawer = pane.querySelector('#cvFileDrawer');
      if (drawer) drawer.hidden = false;
      pane.classList.add('has-tree');
      pane.querySelector('#cvFilesBtn')?.classList.add('is-on');
      const linesEl = pane.querySelector('#cvLines');
      if (linesEl) {
        linesEl.innerHTML = '<div class="cv-empty-editor">' +
          '<strong>' + (lang === 'zh' ? '打开项目文件' : 'Open a project file') + '</strong>' +
          '<span>' + (lang === 'zh' ? '从文件树中选择文件，或按文件名搜索。' : 'Choose a file in the tree or search by name.') + '</span>' +
          '<button type="button" class="cv-pill-btn">' + (lang === 'zh' ? '搜索文件' : 'Find files') +
          '<kbd>' + (window.CCodeShortcuts?.quickOpen || 'Ctrl+P') + '</kbd></button></div>';
        linesEl.querySelector('.cv-empty-editor').prepend(window.CCodeUI.symbol('code'));
        linesEl.querySelector('.cv-empty-editor button').onclick = () => window.ccodeOpenFileQuickOpen();
      }
      pane._loadFileBrowser?.();
      restoreProjectWorkspaceState();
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
    if (fileBrowserOpen) {
      pane.classList.add('has-tree');
      const drawer = pane.querySelector('#cvFileDrawer');
      if (drawer) drawer.hidden = false;
      pane.querySelector('#cvFilesBtn')?.classList.add('is-on');
      pane._revealActiveInTree?.({ scroll: true });
    }

    const tabsEl = pane.querySelector('#cvTabs');
    const tabFrag = document.createDocumentFragment();
    const ordered = [...openTabs].sort((a,b) => Number(!!b.pinned) - Number(!!a.pinned));
    for (const tab of ordered) {
      const btn = document.createElement('div');
      btn.className = 'cv-tab' + (tab.path === activeTabPath ? ' is-active' : '');
      btn.setAttribute('role', 'tab');
      btn.innerHTML = changeFileIcon(tab.name) + '<span class="cv-tab-name">' + escHtml(tab.name) + '</span><span class="cv-tab-dirty"' + (tab.dirty ? '' : ' hidden') + '>•</span>';
      const pin = document.createElement('button');
      pin.type = 'button';
      pin.className = 'cv-tab-pin' + (tab.pinned ? ' is-pinned' : '');
      pin.textContent = tab.pinned ? '★' : '☆';
      pin.title = lang === 'zh' ? (tab.pinned ? '取消固定标签页' : '固定标签页') : (tab.pinned ? 'Unpin tab' : 'Pin tab');
      pin.setAttribute('aria-label', pin.title);
      pin.setAttribute('aria-pressed', String(!!tab.pinned));
      pin.onclick = ev => {
        ev.stopPropagation();
        tab.pinned = !tab.pinned;
        renderActiveTab();
      };
      btn.appendChild(pin);
      btn.setAttribute('aria-selected',String(tab === current));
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
        persistCurrentScopeNow();
        schedulePersistProjectState();
        renderActiveTab();
      });
      close.hidden = !!tab.pinned;
      close.setAttribute('aria-label',lang === 'zh' ? '关闭标签页' : 'Close tab');
      btn.appendChild(close);
      btn.addEventListener('click', () => {
        if (tab.path === activeTabPath) return;
        editMode = !!tab.dirty;
        activeTabPath = tab.path;
        renderActiveTab();
      });
      tabFrag.appendChild(btn);
    }
    tabsEl.replaceChildren(tabFrag);

    const crumbsEl = pane.querySelector('#cvBreadcrumbs');
    const cleanCrumbPath = shortDirPath(current.path || '');
    const parts = cleanCrumbPath ? cleanCrumbPath.split(/[\\/]/).filter(Boolean).slice(-4) : (current.breadcrumbs?.length ? current.breadcrumbs : current.path.split(/[\\/]/).filter(Boolean).slice(-4));
    crumbsEl.innerHTML = parts.map((part, i) => {
      if (i === parts.length - 1) {
        return '<span class="cv-crumb is-file">' + changeFileIcon(part) + '<span>' + escHtml(part) + '</span></span>';
      }
      return '<span class="cv-crumb">' + escHtml(part) + '</span><span class="cv-crumb-sep">›</span>';
    }).join('');

    const rawName = String(current.name || '');
    const ext = rawName.includes('.') ? rawName.split('.').pop().toLowerCase() : rawName.toLowerCase();
    const LANG_NAMES = {
      py: 'Python', pyi: 'Python', js: 'JavaScript', mjs: 'JavaScript', cjs: 'JavaScript',
      ts: 'TypeScript', tsx: 'TSX', jsx: 'JSX', vue: 'Vue', svelte: 'Svelte',
      rs: 'Rust', swift: 'Swift', css: 'CSS', scss: 'SCSS', less: 'Less',
      html: 'HTML', htm: 'HTML', xml: 'XML', fxml: 'FXML', svg: 'SVG', plist: 'Plist',
      json: 'JSON', jsonc: 'JSONC', md: 'Markdown', markdown: 'Markdown', mdx: 'MDX',
      sh: 'Shell', bash: 'Bash', zsh: 'Zsh', command: 'Shell', ps1: 'PowerShell', bat: 'Batch', cmd: 'Batch',
      yml: 'YAML', yaml: 'YAML', toml: 'TOML', ini: 'INI', cfg: 'Config', conf: 'Config',
      properties: 'Properties', env: 'Env', gitignore: 'Git Ignore',
      sql: 'SQL', go: 'Go', java: 'Java', kt: 'Kotlin', kts: 'Kotlin', scala: 'Scala',
      c: 'C', cpp: 'C++', cc: 'C++', cxx: 'C++', h: 'Header', hpp: 'Header',
      cs: 'C#', php: 'PHP', rb: 'Ruby', dart: 'Dart', txt: 'Plain Text', log: 'Log',
      png: 'PNG Image', jpg: 'JPEG Image', jpeg: 'JPEG Image', gif: 'GIF Image',
      webp: 'WebP Image', bmp: 'BMP Image', ico: 'ICO Image', avif: 'AVIF Image',
      pdf: 'PDF Document', docx: 'Word Document', doc: 'Word Document',
      xlsx: 'Excel Workbook', xls: 'Excel Workbook', pptx: 'PowerPoint', ppt: 'PowerPoint',
      mp3: 'MP3 Audio', wav: 'WAV Audio', ogg: 'OGG Audio', m4a: 'M4A Audio', flac: 'FLAC Audio',
      mp4: 'MP4 Video', webm: 'WebM Video', mov: 'QuickTime Video',
      zip: 'ZIP Archive', gz: 'GZIP Archive', tar: 'TAR Archive', '7z': '7-Zip Archive', rar: 'RAR Archive',
      exe: 'Executable', dll: 'Dynamic Library', bin: 'Binary', wasm: 'WebAssembly',
      sqlite: 'SQLite DB', sqlite3: 'SQLite DB', db: 'Database',
    };
    const isImage = current.kind === 'image';
    const isOffice = current.kind === 'office';
    const isMedia = current.kind === 'media';
    const isBinary = current.kind === 'binary';
    const isNonText = isImage || isOffice || isMedia || isBinary;
    const isMarkdownFile = !isNonText && (ext === 'md' || ext === 'markdown' || ext === 'mdx');
    const isEditableText = !isNonText && !current.truncated && !current.virtual;
    const zhLoc = typeof lang === 'undefined' || lang === 'zh';
    const formatImgBytes = (bytes) => {
      const n = Number(bytes || 0);
      if (!n) return '0 B';
      if (n < 1024) return `${n} B`;
      if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
      return `${(n / (1024 * 1024)).toFixed(2)} MB`;
    };
    const openExternalPath = async (filePath) => {
      try {
        const res = await fetch('/api/local-file/open', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: filePath }),
        });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || ('HTTP ' + res.status));
        }
      } catch (err) {
        if (typeof toast === 'function') toast((zhLoc ? '打开失败：' : 'Open failed: ') + (err?.message || ''), 'err');
      }
    };
    const revealExternalPath = async (filePath) => {
      try {
        const res = await fetch('/api/export/reveal', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: filePath }),
        });
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.detail || ('HTTP ' + res.status));
        }
      } catch (err) {
        if (typeof toast === 'function') toast((zhLoc ? '定位失败：' : 'Reveal failed: ') + (err?.message || ''), 'err');
      }
    };
    const totalLines = String(current.content || '').split('\n').length;
    const sbLang = pane.querySelector('#cvSbLang');
    const sbLines = pane.querySelector('#cvSbLines');
    const sbPos = pane.querySelector('#cvSbPos');
    if (sbLang) sbLang.textContent = LANG_NAMES[ext] || (isBinary ? (zhLoc ? '二进制' : 'Binary') : (ext ? ext.toUpperCase() : 'Text'));
    const diffText = isNonText ? '' : (current.diff || findSavedDiff(current.path));
    const diffBtn = pane.querySelector('#cvDiffBtn');
    const splitBtn = pane.querySelector('#cvSplitDiffBtn');
    const runBtn = pane.querySelector('#cvRunBtn');
    const mdModeGroup = pane.querySelector('#cvMdModeGroup');
    const mdPreviewBtn = pane.querySelector('#cvMdPreviewBtn');
    const mdSourceBtn = pane.querySelector('#cvMdSourceBtn');
    const mdSplitBtn = pane.querySelector('#cvMdSplitBtn');
    const historyBtn = pane.querySelector('#cvHistoryBtn');
    const historyDrawer = pane.querySelector('#cvHistoryDrawer');
    const editBtn = pane.querySelector('#cvEditBtn');
    const saveBtn = pane.querySelector('#cvSaveBtn');
    const discardBtn = pane.querySelector('#cvDiscardBtn');
    const copyBtn = pane.querySelector('#cvCopyBtn');
    const wrapBtn = pane.querySelector('#cvWrapBtn');
    const searchBtn = pane.querySelector('#cvSearchBtn');
    const searchBar = pane.querySelector('#cvSearchBar');
    const editStage = pane.querySelector('#cvEditStage');
    const editorEl = pane.querySelector('#cvEditor');
    const linesEl = pane.querySelector('#cvLines');
    const scrollEl = pane.querySelector('#cvCodeScroll');
    const sbState = pane.querySelector('#cvSbState');
    gitDiffActive = false;
    pane._renderConflictBar?.(current);
    if (isMarkdownFile && !current._mdMode) current._mdMode = 'preview';
    const mdPreviewActive = isMarkdownFile && !editMode && !(diffText && diffMode) && current._mdMode !== 'source';
    pane.classList.toggle('is-image-view', isNonText);
    pane.classList.toggle('is-md-preview', mdPreviewActive);
    if (scrollEl) {
      scrollEl.classList.toggle('is-image-scroll', isNonText);
      scrollEl.classList.toggle('is-md-scroll', mdPreviewActive);
      scrollEl.classList.toggle('is-editing', isEditableText && editMode);
    }
    if (mdModeGroup) {
      mdModeGroup.hidden = !isMarkdownFile;
    }
    if (mdPreviewBtn) {
      mdPreviewBtn.classList.toggle('is-active', mdPreviewActive);
      mdPreviewBtn.setAttribute('aria-pressed', String(mdPreviewActive));
    }
    if (mdSourceBtn) {
      const mdSourceActive = isMarkdownFile && !editMode && !(diffText && diffMode) && !mdPreviewActive;
      mdSourceBtn.classList.toggle('is-active', mdSourceActive);
      mdSourceBtn.setAttribute('aria-pressed', String(mdSourceActive));
    }
    if (mdSplitBtn) {
      mdSplitBtn.hidden = !(isMarkdownFile && isEditableText && editMode);
      mdSplitBtn.classList.toggle('is-on', mdSplitPreview && editMode);
    }
    if (historyBtn) {
      const canHistory = !current.virtual && !isNonText;
      historyBtn.hidden = !canHistory;
      if (!canHistory) {
        historyOpen = false;
        if (historyDrawer) historyDrawer.hidden = true;
      }
      historyBtn.classList.toggle('is-on', historyOpen && canHistory);
      if (historyOpen && canHistory) pane._loadFileHistory?.(current);
    }
    if (diffBtn) {
      diffBtn.hidden = isNonText || !diffText;
      diffBtn.classList.toggle('is-on', !isNonText && !!diffText && diffMode);
    }
    if (splitBtn) {
      splitBtn.hidden = isNonText || !(diffText && diffMode);
      splitBtn.classList.toggle('is-on', splitDiff);
    }
    if (runBtn) {
      runBtn.hidden = isNonText || !runCommandForFile(current);
    }
    if (editBtn) {
      editBtn.hidden = !isEditableText;
      editBtn.classList.toggle('is-on', isEditableText && editMode);
      editBtn.textContent = editMode ? (zhLoc ? '完成' : 'Done') : (zhLoc ? '编辑' : 'Edit');
    }
    if (saveBtn) {
      saveBtn.hidden = !isEditableText || (!editMode && !current.dirty);
      saveBtn.classList.toggle('is-dirty', !!current.dirty);
    }
    if (discardBtn) discardBtn.hidden = !isEditableText || !current.dirty;
    if (copyBtn) copyBtn.hidden = isNonText;
    if (wrapBtn) wrapBtn.hidden = isNonText || mdPreviewActive;
    if (searchBtn) searchBtn.hidden = isNonText;
    const sbThemeSel = pane.querySelector('#cvSbThemeSelect');
    if (sbThemeSel) sbThemeSel.hidden = isNonText;
    if (isNonText && searchBar) searchBar.hidden = true;
    if (!isEditableText) editMode = false;
    if (sbState) {
      if (isNonText || (!editMode && !current.dirty && !current.truncated)) {
        sbState.hidden = true;
      } else if (current.truncated) {
        sbState.hidden = false;
        sbState.classList.remove('is-dirty', 'is-saved');
        sbState.textContent = zhLoc ? '只读 · 已截断' : 'Read-only · Truncated';
      } else {
        sbState.hidden = false;
        sbState.classList.toggle('is-dirty', !!current.dirty);
        sbState.classList.remove('is-saved');
        sbState.textContent = current.dirty ? (zhLoc ? '未保存' : 'Modified') : (zhLoc ? '编辑中' : 'Editing');
      }
    }
    refreshPendingReview(pane, current);
    destroyCodeChunkVirtualList();
    if (isImage) {
      if (editStage) editStage.hidden = true;
      if (linesEl) linesEl.hidden = false;
      const updateImgMeta = (w, h) => {
        const parts = [];
        if (w && h) parts.push(`${w} × ${h}`);
        const sz = formatImgBytes(current.size);
        if (sz) parts.push(sz);
        const text = parts.join(' · ') || (zhLoc ? '图片' : 'Image');
        if (sbLines) sbLines.textContent = text;
        const badge = linesEl?.querySelector('.cv-img-meta');
        if (badge) badge.textContent = text;
      };
      updateImgMeta(current.width, current.height);
      const qRaw = new URLSearchParams({ path: current.path, _t: String(current._loadedAt || Date.now()) });
      if (typeof conversationId === 'string' && conversationId) qRaw.set('conversation_id', conversationId);
      const rawUrl = '/api/file-raw?' + qRaw.toString();
      let imgBg = current._imgBg || 'checker';
      let imgZoom = current._imgZoom || 0; // 0 = fit-to-pane
      let imgRotation = current._imgRotation || 0;

      const wrap = document.createElement('div');
      wrap.className = 'cv-img-view';
      wrap.dataset.bg = imgBg;
      wrap.innerHTML =
        '<div class="cv-img-bar">' +
          '<div class="cv-img-seg" role="group" aria-label="' + (zhLoc ? '背景底色' : 'Backdrop') + '">' +
            '<button type="button" class="cv-img-seg-btn' + (imgBg === 'checker' ? ' is-on' : '') + '" data-bg="checker">' + (zhLoc ? '网格' : 'Grid') + '</button>' +
            '<button type="button" class="cv-img-seg-btn' + (imgBg === 'light' ? ' is-on' : '') + '" data-bg="light">' + (zhLoc ? '浅底' : 'Light') + '</button>' +
            '<button type="button" class="cv-img-seg-btn' + (imgBg === 'dark' ? ' is-on' : '') + '" data-bg="dark">' + (zhLoc ? '深底' : 'Dark') + '</button>' +
          '</div>' +
          '<span class="cv-img-meta"></span>' +
          '<div class="cv-img-zoom">' +
            '<button type="button" class="cv-img-zbtn" data-zoom="out" title="' + (zhLoc ? '缩小' : 'Zoom out') + '">−</button>' +
            '<span class="cv-img-zval"></span>' +
            '<button type="button" class="cv-img-zbtn" data-zoom="in" title="' + (zhLoc ? '放大' : 'Zoom in') + '">+</button>' +
            '<button type="button" class="cv-img-zbtn is-pill" data-zoom="actual" title="' + (zhLoc ? '原始尺寸 100%' : 'Actual size') + '">1:1</button>' +
            '<button type="button" class="cv-img-zbtn is-pill" data-zoom="fit" title="' + (zhLoc ? '适应窗口' : 'Fit to view') + '">' + (zhLoc ? '适应' : 'Fit') + '</button>' +
            '<span class="cv-img-sep" aria-hidden="true"></span>' +
            '<button type="button" class="cv-img-zbtn" data-rotate="left" title="' + (zhLoc ? '逆时针旋转 90°' : 'Rotate left (-90°)') + '">↺</button>' +
            '<button type="button" class="cv-img-zbtn is-pill cv-img-rval" data-rotate="reset" title="' + (zhLoc ? '重置旋转 0°' : 'Reset rotation (0°)') + '">' + imgRotation + '°</button>' +
            '<button type="button" class="cv-img-zbtn" data-rotate="right" title="' + (zhLoc ? '顺时针旋转 90°' : 'Rotate right (+90°)') + '">↻</button>' +
          '</div>' +
        '</div>' +
        '<div class="cv-img-stage">' +
          '<img class="cv-img-el" alt="' + escHtml(current.name) + '" draggable="false" />' +
          '<div class="cv-img-err" hidden>' + (zhLoc ? '无法加载此图片预览' : 'Unable to load image preview') + '</div>' +
        '</div>';

      const imgEl = wrap.querySelector('.cv-img-el');
      const errEl = wrap.querySelector('.cv-img-err');
      const stageEl = wrap.querySelector('.cv-img-stage');
      const zValEl = wrap.querySelector('.cv-img-zval');
      const rValEl = wrap.querySelector('.cv-img-rval');

      const applyRotation = (nextDeg) => {
        imgRotation = ((Number(nextDeg) || 0) % 360 + 360) % 360;
        current._imgRotation = imgRotation;
        imgEl.style.transform = imgRotation ? `rotate(${imgRotation}deg)` : '';
        if (rValEl) rValEl.textContent = `${imgRotation}°`;
      };

      const applyZoom = (nextZoom) => {
        imgZoom = nextZoom === 0 ? 0 : Math.max(25, Math.min(400, Math.round(nextZoom)));
        current._imgZoom = imgZoom;
        const label = imgZoom === 0 ? (zhLoc ? '适应' : 'Fit') : `${imgZoom}%`;
        if (zValEl) zValEl.textContent = label;
        if (sbPos) sbPos.textContent = imgRotation ? `${label} · ${imgRotation}°` : label;
        wrap.classList.toggle('is-fit', imgZoom === 0);
        if (imgZoom === 0) {
          imgEl.style.width = '';
          imgEl.style.maxWidth = '100%';
          imgEl.style.maxHeight = '100%';
        } else {
          const natW = imgEl.naturalWidth || current.width || 0;
          imgEl.style.maxWidth = 'none';
          imgEl.style.maxHeight = 'none';
          imgEl.style.width = natW ? `${Math.round(natW * imgZoom / 100)}px` : `${imgZoom}%`;
        }
      };

      wrap.querySelectorAll('.cv-img-seg-btn').forEach(btn => {
        btn.addEventListener('click', () => {
          imgBg = btn.dataset.bg || 'checker';
          current._imgBg = imgBg;
          wrap.dataset.bg = imgBg;
          wrap.querySelectorAll('.cv-img-seg-btn').forEach(b => b.classList.toggle('is-on', b === btn));
        });
      });
      wrap.querySelectorAll('.cv-img-zbtn[data-zoom]').forEach(btn => {
        btn.addEventListener('click', () => {
          const act = btn.dataset.zoom;
          if (act === 'fit') applyZoom(0);
          else if (act === 'actual') applyZoom(100);
          else if (act === 'in') applyZoom((imgZoom || 100) + 25);
          else if (act === 'out') applyZoom((imgZoom || 100) - 25);
        });
      });
      wrap.querySelectorAll('.cv-img-zbtn[data-rotate]').forEach(btn => {
        btn.addEventListener('click', () => {
          const act = btn.dataset.rotate;
          if (act === 'left') applyRotation(imgRotation - 90);
          else if (act === 'right') applyRotation(imgRotation + 90);
          else applyRotation(0);
          applyZoom(imgZoom);
        });
      });
      imgEl.addEventListener('dblclick', () => applyZoom(imgZoom === 0 ? 100 : 0));
      stageEl.addEventListener('wheel', ev => {
        if (!ev.ctrlKey && !ev.metaKey) return;
        ev.preventDefault();
        applyZoom((imgZoom || 100) + (ev.deltaY < 0 ? 20 : -20));
      }, { passive: false });
      imgEl.addEventListener('load', () => {
        errEl.hidden = true;
        imgEl.hidden = false;
        if (imgEl.naturalWidth && imgEl.naturalHeight) {
          current.width = imgEl.naturalWidth;
          current.height = imgEl.naturalHeight;
          updateImgMeta(current.width, current.height);
        }
        applyRotation(imgRotation);
        applyZoom(imgZoom);
      });
      imgEl.addEventListener('error', () => {
        imgEl.hidden = true;
        errEl.hidden = false;
      });
      imgEl.src = rawUrl;
      linesEl.replaceChildren(wrap);
      updateImgMeta(current.width, current.height);
      applyRotation(imgRotation);
      applyZoom(imgZoom);
      return;
    }

    if (isOffice) {
      if (editStage) editStage.hidden = true;
      if (linesEl) linesEl.hidden = false;
      const fmt = String(current.format || ext || '').toLowerCase();
      const isPdf = fmt === 'pdf';
      const isSheet = ['xlsx', 'xls', 'csv', 'tsv'].includes(fmt);
      const isXlsx = fmt === 'xlsx';
      const isDocReplaceable = fmt === 'docx' || fmt === 'pptx';
      const sizeStr = formatImgBytes(current.size);
      if (sbLines) sbLines.textContent = `${fmt.toUpperCase()} · ${sizeStr}`;
      if (sbPos) sbPos.textContent = zhLoc ? '第 1 页' : 'Page 1';

      const pdfSearchBarHtml = isPdf
        ? '<div class="cv-office-subbar cv-pdf-search">' +
            '<input type="search" class="cv-office-inp" data-pdf-q placeholder="' + (zhLoc ? 'PDF 全文搜索…' : 'Search PDF text…') + '" aria-label="PDF 全文搜索" />' +
            '<button type="button" class="cv-doc-btn" data-pdf-find>' + (zhLoc ? '搜索' : 'Find') + '</button>' +
            '<span class="cv-office-stat" data-pdf-hits></span>' +
            '<button type="button" class="cv-doc-btn" data-pdf-prev disabled title="' + (zhLoc ? '上一处匹配' : 'Prev match') + '">↑</button>' +
            '<button type="button" class="cv-doc-btn" data-pdf-next disabled title="' + (zhLoc ? '下一处匹配' : 'Next match') + '">↓</button>' +
            '<span class="cv-img-sep" aria-hidden="true"></span>' +
            '<select class="cv-office-sel" data-pdf-act aria-label="PDF 批注操作">' +
              '<option value="highlight">' + (zhLoc ? '高亮本页文字' : 'Highlight') + '</option>' +
              '<option value="note">' + (zhLoc ? '添加批注' : 'Add Note') + '</option>' +
              '<option value="rotate">' + (zhLoc ? '旋转 90°' : 'Rotate 90°') + '</option>' +
              '<option value="extract">' + (zhLoc ? '提取本页' : 'Extract Page') + '</option>' +
              '<option value="delete">' + (zhLoc ? '删除本页' : 'Delete Page') + '</option>' +
            '</select>' +
            '<input type="text" class="cv-office-inp" data-pdf-text placeholder="' + (zhLoc ? '高亮文字或批注内容…' : 'Highlight or note text…') + '" />' +
            '<button type="button" class="cv-doc-btn is-primary" data-pdf-save>' + (zhLoc ? '另存副本' : 'Save Copy') + '</button>' +
          '</div>'
        : '';

      const wordReplaceBarHtml = isDocReplaceable
        ? '<div class="cv-office-subbar cv-doc-replace-bar">' +
            '<input type="text" class="cv-office-inp" data-rep-orig placeholder="' + (zhLoc ? '查找原文…' : 'Find text…') + '" aria-label="查找原文" />' +
            '<input type="text" class="cv-office-inp" data-rep-new placeholder="' + (zhLoc ? '替换为…' : 'Replace with…') + '" aria-label="替换为" />' +
            '<button type="button" class="cv-doc-btn is-primary" data-rep-run>' + (zhLoc ? '替换并另存副本' : 'Replace & Save Copy') + '</button>' +
          '</div>'
        : '';

      const sheetToolsBarHtml = isSheet
        ? '<div class="cv-office-subbar cv-sheet-filter-bar">' +
            '<input type="search" class="cv-office-inp" data-xf-q placeholder="' + (zhLoc ? '全表筛选值…' : 'Filter all rows…') + '" aria-label="筛选内容" />' +
            '<input type="text" class="cv-office-inp is-sm" data-xf-col placeholder="' + (zhLoc ? '列(A/列名)' : 'Col (A/Name)') + '" aria-label="列" />' +
            '<select class="cv-office-sel" data-xf-cond aria-label="筛选条件">' +
              '<option value="contains">' + (zhLoc ? '包含' : 'Contains') + '</option>' +
              '<option value="eq">' + (zhLoc ? '等于' : 'Equals') + '</option>' +
              '<option value="gt">' + (zhLoc ? '大于' : '>') + '</option>' +
              '<option value="lt">' + (zhLoc ? '小于' : '<') + '</option>' +
            '</select>' +
            '<select class="cv-office-sel" data-xf-sort aria-label="排序">' +
              '<option value="">' + (zhLoc ? '不排序' : 'No sort') + '</option>' +
              '<option value="asc">' + (zhLoc ? '升序 ↑' : 'Asc ↑') + '</option>' +
              '<option value="desc">' + (zhLoc ? '降序 ↓' : 'Desc ↓') + '</option>' +
            '</select>' +
            '<button type="button" class="cv-doc-btn is-primary" data-xf-apply>' + (zhLoc ? '全表筛选' : 'Filter') + '</button>' +
            '<button type="button" class="cv-doc-btn" data-xf-reset>' + (zhLoc ? '重置' : 'Reset') + '</button>' +
            '<span class="cv-office-stat" data-xf-stat></span>' +
          '</div>' +
          (isXlsx
            ? '<div class="cv-office-subbar cv-sheet-chart-bar">' +
                '<select class="cv-office-sel" data-xc-kind aria-label="图表类型">' +
                  '<option value="bar">' + (zhLoc ? '柱状图' : 'Bar') + '</option>' +
                  '<option value="line">' + (zhLoc ? '折线图' : 'Line') + '</option>' +
                  '<option value="pie">' + (zhLoc ? '饼图' : 'Pie') + '</option>' +
                '</select>' +
                '<input type="text" class="cv-office-inp is-sm" data-xc-region placeholder="A1:B10" value="A1:B10" aria-label="数据范围" />' +
                '<input type="text" class="cv-office-inp" data-xc-title placeholder="' + (zhLoc ? '图表标题…' : 'Chart title…') + '" aria-label="图表标题" />' +
                '<button type="button" class="cv-doc-btn is-primary" data-xc-run>' + (zhLoc ? '生成图表副本' : 'Create Chart Copy') + '</button>' +
              '</div>'
            : '')
        : '';

      const wrap = document.createElement('div');
      wrap.className = 'cv-doc-view';
      wrap.innerHTML =
        '<div class="cv-doc-bar">' +
          '<div class="cv-doc-left">' +
            '<span class="cv-doc-badge is-' + escHtml(fmt) + '">' + escHtml(fmt.toUpperCase()) + '</span>' +
            '<span class="cv-doc-meta">' + escHtml(sizeStr) + '</span>' +
            '<select class="cv-doc-sheet" hidden aria-label="' + (zhLoc ? '工作表' : 'Sheet') + '"></select>' +
            '<div class="cv-doc-pager" hidden>' +
              '<button type="button" class="cv-doc-btn" data-act="prev" title="' + (zhLoc ? '上一页' : 'Previous') + '">‹</button>' +
              '<span class="cv-doc-page-info">1 / 1</span>' +
              '<button type="button" class="cv-doc-btn" data-act="next" title="' + (zhLoc ? '下一页' : 'Next') + '">›</button>' +
            '</div>' +
            (isPdf
              ? '<div class="cv-doc-seg" role="group">' +
                  '<button type="button" class="cv-doc-seg-btn is-on" data-pdfmode="page">' + (zhLoc ? '原页渲染' : 'Page') + '</button>' +
                  '<button type="button" class="cv-doc-seg-btn" data-pdfmode="embed">' + (zhLoc ? '内置 PDF' : 'Native') + '</button>' +
                  '<button type="button" class="cv-doc-seg-btn" data-pdfmode="text">' + (zhLoc ? '提取文字' : 'Text') + '</button>' +
                '</div>'
              : '') +
          '</div>' +
          '<div class="cv-doc-actions">' +
            '<button type="button" class="cv-doc-btn" data-act="open">' + (zhLoc ? '系统打开' : 'Open') + '</button>' +
            '<button type="button" class="cv-doc-btn" data-act="reveal">' + (zhLoc ? '定位文件' : 'Reveal') + '</button>' +
          '</div>' +
        '</div>' +
        pdfSearchBarHtml +
        wordReplaceBarHtml +
        sheetToolsBarHtml +
        '<div class="cv-doc-body"><div class="cv-doc-loading">' + (zhLoc ? '正在渲染文档预览…' : 'Rendering document preview…') + '</div></div>';

      const metaEl = wrap.querySelector('.cv-doc-meta');
      const sheetSel = wrap.querySelector('.cv-doc-sheet');
      const pager = wrap.querySelector('.cv-doc-pager');
      const prevBtn = wrap.querySelector('[data-act="prev"]');
      const nextBtn = wrap.querySelector('[data-act="next"]');
      const pageInfo = wrap.querySelector('.cv-doc-page-info');
      const bodyEl = wrap.querySelector('.cv-doc-body');
      const modeBtns = [...wrap.querySelectorAll('.cv-doc-seg-btn')];

      wrap.querySelector('[data-act="open"]')?.addEventListener('click', () => openExternalPath(current.path));
      wrap.querySelector('[data-act="reveal"]')?.addEventListener('click', () => revealExternalPath(current.path));

      let curPage = current._docPage || 0;
      let curSheet = current._docSheet || '';
      let pdfMode = current._pdfMode || 'page';
      let lastData = null;
      let reqSeq = 0;
      let sheetFilterMode = false;

      const syncPdfModeBtns = () => {
        modeBtns.forEach(b => b.classList.toggle('is-on', b.dataset.pdfmode === pdfMode));
      };
      syncPdfModeBtns();

      const renderDocData = (data) => {
        bodyEl.replaceChildren();
        if (isPdf && pdfMode === 'embed') {
          const qRaw = new URLSearchParams({ path: current.path, _t: String(current._loadedAt || Date.now()) });
          if (typeof conversationId === 'string' && conversationId) qRaw.set('conversation_id', conversationId);
          const iframe = document.createElement('iframe');
          iframe.className = 'cv-pdf-iframe';
          iframe.src = '/api/file-raw?' + qRaw.toString();
          iframe.title = current.name;
          bodyEl.appendChild(iframe);
          return;
        }
        if (data?.image) {
          if (isPdf && pdfMode === 'text') {
            const pre = document.createElement('pre');
            pre.className = 'cv-doc-text';
            pre.textContent = String(data.text || '').trim() || (zhLoc ? '（该页无可提取文字，可能是扫描图片页）' : '(No selectable text on this page)');
            bodyEl.appendChild(pre);
          } else {
            const imgWrap = document.createElement('div');
            imgWrap.className = 'cv-pdf-stage';
            const img = document.createElement('img');
            img.className = 'cv-pdf-img';
            img.src = 'data:image/png;base64,' + data.image;
            img.alt = data.title || current.name;
            imgWrap.appendChild(img);
            bodyEl.appendChild(imgWrap);
          }
          if (Array.isArray(data.notes) && data.notes.length) {
            const notesBox = document.createElement('div');
            notesBox.className = 'cv-pdf-notes';
            notesBox.innerHTML =
              `<div class="cv-pdf-notes-title">${zhLoc ? `本页批注 (${data.notes.length})` : `Page Annotations (${data.notes.length})`}</div>` +
              data.notes.map(n => `<div class="cv-pdf-note-item">• ${escHtml(n)}</div>`).join('');
            bodyEl.appendChild(notesBox);
          }
          return;
        }
        if (Array.isArray(data?.rows)) {
          if (isSheet) {
            const displayRows = (data.header && data.header.length && sheetFilterMode) ? [data.header, ...data.rows] : data.rows;
            const tblWrap = document.createElement('div');
            tblWrap.className = 'cv-sheet-wrap';
            const tbl = document.createElement('table');
            tbl.className = 'cv-sheet-table';
            const width = displayRows.reduce((mx, r) => Math.max(mx, Array.isArray(r) ? r.length : 1), 0);
            const thead = document.createElement('thead');
            const htr = document.createElement('tr');
            const th0 = document.createElement('th');
            th0.textContent = '#';
            htr.appendChild(th0);
            for (let c = 1; c <= width; c++) {
              let col = '';
              for (let n = c; n > 0; n = Math.floor((n - 1) / 26)) col = String.fromCharCode(65 + (n - 1) % 26) + col;
              const th = document.createElement('th');
              th.textContent = col;
              htr.appendChild(th);
            }
            thead.appendChild(htr);
            tbl.appendChild(thead);
            const tbody = document.createElement('tbody');
            displayRows.forEach((row, ri) => {
              const tr = document.createElement('tr');
              const tdIdx = document.createElement('td');
              tdIdx.className = 'cv-sheet-rn';
              if (sheetFilterMode && data.header && data.header.length) {
                tdIdx.textContent = ri === 0 ? '1' : String(data.row_numbers?.[ri - 1] ?? ((data.offset || 0) + ri + 1));
              } else {
                tdIdx.textContent = String((data.offset || 0) + ri + 1);
              }
              tr.appendChild(tdIdx);
              const cells = Array.isArray(row) ? row : [row];
              for (let c = 0; c < width; c++) {
                const td = document.createElement('td');
                td.textContent = cells[c] == null ? '' : String(cells[c]);
                tr.appendChild(td);
              }
              tbody.appendChild(tr);
            });
            tbl.appendChild(tbody);
            tblWrap.appendChild(tbl);
            bodyEl.appendChild(tblWrap);
          } else {
            const pageCard = document.createElement('div');
            pageCard.className = 'cv-doc-paper';
            let tblBuf = [];
            const flushTbl = () => {
              if (!tblBuf.length) return;
              const tw = document.createElement('div');
              tw.className = 'cv-sheet-wrap';
              const tbl = document.createElement('table');
              tbl.className = 'cv-doc-table';
              tblBuf.forEach((r, ri) => {
                const tr = document.createElement('tr');
                r.forEach(c => {
                  const cell = document.createElement(ri === 0 ? 'th' : 'td');
                  cell.textContent = c == null ? '' : String(c);
                  tr.appendChild(cell);
                });
                tbl.appendChild(tr);
              });
              tw.appendChild(tbl);
              pageCard.appendChild(tw);
              tblBuf = [];
            };
            for (const row of data.rows) {
              const cells = Array.isArray(row) ? row : [row];
              if (cells.length > 1) {
                tblBuf.push(cells);
              } else {
                flushTbl();
                const txt = String(cells[0] ?? '').trim();
                if (!txt) continue;
                const p = document.createElement('p');
                p.className = 'cv-doc-p';
                p.textContent = txt;
                pageCard.appendChild(p);
              }
            }
            flushTbl();
            if (!pageCard.children.length) {
              pageCard.innerHTML = '<div class="cv-doc-empty">' + (zhLoc ? '该页暂无文本内容' : 'No text on this page') + '</div>';
            }
            bodyEl.appendChild(pageCard);
          }
          return;
        }
        if (data?.text) {
          const pre = document.createElement('pre');
          pre.className = 'cv-doc-text';
          pre.textContent = data.text;
          bodyEl.appendChild(pre);
          return;
        }
        bodyEl.innerHTML = '<div class="cv-doc-empty">' + (zhLoc ? '无可显示内容，请点击右上角「系统打开」查看原文件。' : 'Nothing to display. Click Open to view externally.') + '</div>';
      };

      const loadOfficePage = async (p, sh) => {
        const seq = ++reqSeq;
        sheetFilterMode = false;
        curPage = Math.max(0, p || 0);
        curSheet = sh || '';
        current._docPage = curPage;
        current._docSheet = curSheet;
        if (isPdf && pdfMode === 'embed') {
          pager.hidden = true;
          renderDocData(lastData);
          return;
        }
        bodyEl.innerHTML = '<div class="cv-doc-loading">' + (zhLoc ? '正在渲染文档预览…' : 'Rendering document preview…') + '</div>';
        const q = new URLSearchParams({ path: current.path, page: String(curPage) });
        if (curSheet) q.set('sheet', curSheet);
        if (typeof conversationId === 'string' && conversationId) q.set('conversation_id', conversationId);
        try {
          const res = await fetch('/api/office/local-preview?' + q.toString());
          if (seq !== reqSeq) return;
          if (!res.ok) {
            const d = await res.json().catch(() => ({}));
            throw new Error(d.detail || ('HTTP ' + res.status));
          }
          const data = await res.json();
          if (seq !== reqSeq) return;
          lastData = data;
          const extra = data.total
            ? (zhLoc ? ` · ${data.total} 页` : ` · ${data.total} pages`)
            : (Array.isArray(data.sheets) ? (zhLoc ? ` · ${data.sheets.length} 个工作表` : ` · ${data.sheets.length} sheets`) : '');
          if (metaEl) metaEl.textContent = `${sizeStr}${extra}`;
          if (sbLines) sbLines.textContent = `${fmt.toUpperCase()} · ${sizeStr}${extra}`;
          if (sbPos) sbPos.textContent = data.total ? `${curPage + 1} / ${data.total}` : (data.title || (zhLoc ? `第 ${curPage + 1} 页` : `Page ${curPage + 1}`));
          if (Array.isArray(data.sheets) && data.sheets.length) {
            sheetSel.hidden = false;
            if (!sheetSel.options.length) {
              for (const sname of data.sheets) {
                const opt = document.createElement('option');
                opt.value = sname;
                opt.textContent = sname;
                sheetSel.appendChild(opt);
              }
            }
            sheetSel.value = data.title || curSheet || data.sheets[0];
          } else {
            sheetSel.hidden = true;
          }
          prevBtn.disabled = curPage <= 0;
          nextBtn.disabled = !data.more;
          pageInfo.textContent = data.total ? `${curPage + 1} / ${data.total}` : `${curPage + 1}`;
          pager.hidden = !data.more && curPage === 0 && !data.total;
          renderDocData(data);
        } catch (err) {
          if (seq !== reqSeq) return;
          if (isPdf) {
            pdfMode = 'embed';
            current._pdfMode = 'embed';
            syncPdfModeBtns();
            pager.hidden = true;
            renderDocData(null);
            return;
          }
          bodyEl.replaceChildren();
          const errBox = document.createElement('div');
          errBox.className = 'cv-doc-err';
          errBox.innerHTML =
            '<div class="cv-doc-err-title">' + (zhLoc ? '无法直接渲染此文档' : 'Unable to preview document') + '</div>' +
            '<div class="cv-doc-err-sub">' + escHtml(err?.message || '') + '</div>';
          bodyEl.appendChild(errBox);
        }
      };

      // Local PDF search & copy-edit handlers
      if (isPdf) {
        let pdfHits = [];
        let pdfHitIdx = -1;
        const qInp = wrap.querySelector('[data-pdf-q]');
        const findBtn = wrap.querySelector('[data-pdf-find]');
        const hitsEl = wrap.querySelector('[data-pdf-hits]');
        const prevHitBtn = wrap.querySelector('[data-pdf-prev]');
        const nextHitBtn = wrap.querySelector('[data-pdf-next]');
        const actSel = wrap.querySelector('[data-pdf-act]');
        const actText = wrap.querySelector('[data-pdf-text]');
        const saveCopyBtn = wrap.querySelector('[data-pdf-save]');

        const syncPdfActInp = () => {
          if (!actSel || !actText) return;
          actText.hidden = !['highlight', 'note'].includes(actSel.value);
          actText.placeholder = actSel.value === 'note' ? (zhLoc ? '输入批注内容…' : 'Note content…') : (zhLoc ? '本页要高亮的原文…' : 'Text to highlight…');
        };
        actSel?.addEventListener('change', syncPdfActInp);
        syncPdfActInp();

        const runLocalPdfSearch = async () => {
          const kw = String(qInp?.value || '').trim();
          if (!kw) { pdfHits = []; pdfHitIdx = -1; if (hitsEl) hitsEl.textContent = ''; return; }
          const qp = new URLSearchParams({ path: current.path, q: kw });
          if (typeof conversationId === 'string' && conversationId) qp.set('conversation_id', conversationId);
          try {
            const res = await fetch('/api/office/local-search?' + qp.toString());
            const d = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(d.detail || ('HTTP ' + res.status));
            pdfHits = Array.isArray(d.matches) ? d.matches : [];
            pdfHitIdx = pdfHits.length ? 0 : -1;
            if (prevHitBtn) prevHitBtn.disabled = pdfHits.length <= 1;
            if (nextHitBtn) nextHitBtn.disabled = pdfHits.length <= 1;
            if (hitsEl) hitsEl.textContent = pdfHits.length ? `${pdfHitIdx + 1}/${pdfHits.length} (${d.total_hits || pdfHits.length})` : '0/0';
            if (pdfHits.length) {
              if (pdfMode === 'embed') { pdfMode = 'page'; current._pdfMode = 'page'; syncPdfModeBtns(); }
              loadOfficePage(pdfHits[0].page, curSheet);
            } else if (typeof toast === 'function') {
              toast(zhLoc ? 'PDF 全文未找到匹配项' : 'No matches in PDF', 'inf');
            }
          } catch (err) {
            if (typeof toast === 'function') toast(err?.message || 'PDF search failed', 'err');
          }
        };
        const stepLocalPdfHit = delta => {
          if (!pdfHits.length) return;
          pdfHitIdx = (pdfHitIdx + delta + pdfHits.length) % pdfHits.length;
          if (hitsEl) hitsEl.textContent = `${pdfHitIdx + 1}/${pdfHits.length}`;
          loadOfficePage(pdfHits[pdfHitIdx].page, curSheet);
        };
        findBtn?.addEventListener('click', runLocalPdfSearch);
        qInp?.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); runLocalPdfSearch(); } });
        prevHitBtn?.addEventListener('click', () => stepLocalPdfHit(-1));
        nextHitBtn?.addEventListener('click', () => stepLocalPdfHit(1));

        saveCopyBtn?.addEventListener('click', async () => {
          const action = actSel?.value || 'note';
          const text = String(actText?.value || '');
          if (['highlight', 'note'].includes(action) && !text.trim()) { actText?.focus(); return; }
          saveCopyBtn.disabled = true;
          try {
            const res = await fetch('/api/office/local-pdf-copy', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                conversation_id: typeof conversationId === 'string' ? conversationId : null,
                path: current.path,
                page: curPage,
                action,
                text,
              }),
            });
            const d = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(d.detail || ('HTTP ' + res.status));
            pane._loadFileBrowser?.({ force: true });
            if (typeof toast === 'function') toast((zhLoc ? '已生成 PDF 副本：' : 'Saved PDF copy: ') + d.filename, 'ok');
            if (d.path) openFile(d.path);
          } catch (err) {
            if (typeof toast === 'function') toast(err?.message || 'PDF edit failed', 'err');
          } finally {
            saveCopyBtn.disabled = false;
          }
        });
      }

      // Local Word/PPTX replace-and-save-copy handler
      if (isDocReplaceable) {
        const origInp = wrap.querySelector('[data-rep-orig]');
        const newInp = wrap.querySelector('[data-rep-new]');
        const runBtnRep = wrap.querySelector('[data-rep-run]');
        runBtnRep?.addEventListener('click', async () => {
          const original = String(origInp?.value || '');
          const replacement = String(newInp?.value ?? '');
          if (!original.trim()) { origInp?.focus(); return; }
          runBtnRep.disabled = true;
          try {
            const res = await fetch('/api/office/local-replace-copy', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                conversation_id: typeof conversationId === 'string' ? conversationId : null,
                path: current.path,
                original,
                replacement,
              }),
            });
            const d = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(d.detail || ('HTTP ' + res.status));
            pane._loadFileBrowser?.({ force: true });
            if (typeof toast === 'function') {
              toast(zhLoc ? `已替换 ${d.replacements} 处并另存副本：${d.filename}` : `Replaced ${d.replacements} hits -> ${d.filename}`, 'ok');
            }
            if (d.path) openFile(d.path);
          } catch (err) {
            if (typeof toast === 'function') toast(err?.message || 'Replace failed', 'err');
          } finally {
            runBtnRep.disabled = false;
          }
        });
      }

      // Local Excel/CSV backend cross-page filter & chart-copy handlers
      const loadFilteredSheetPage = async (targetPage = 0) => {
        const seq = ++reqSeq;
        const qVal = String(wrap.querySelector('[data-xf-q]')?.value || '').trim();
        const colVal = String(wrap.querySelector('[data-xf-col]')?.value || '').trim();
        const condVal = String(wrap.querySelector('[data-xf-cond]')?.value || 'contains');
        const sortDirVal = String(wrap.querySelector('[data-xf-sort]')?.value || '');
        const statEl = wrap.querySelector('[data-xf-stat]');
        const qp = new URLSearchParams({
          path: current.path,
          page: String(Math.max(0, targetPage)),
          page_size: '100',
          q: qVal,
          column: colVal,
          condition: condVal,
          sort_col: sortDirVal ? (colVal || 'A') : '',
          sort_dir: sortDirVal || 'asc',
        });
        const activeSheet = sheetSel && !sheetSel.hidden ? sheetSel.value : curSheet;
        if (activeSheet) qp.set('sheet', activeSheet);
        if (typeof conversationId === 'string' && conversationId) qp.set('conversation_id', conversationId);
        try {
          const res = await fetch('/api/office/local-excel-filter?' + qp.toString());
          const d = await res.json().catch(() => ({}));
          if (seq !== reqSeq) return;
          if (!res.ok) throw new Error(d.detail || ('HTTP ' + res.status));
          sheetFilterMode = true;
          curPage = d.page || 0;
          lastData = d;
          if (statEl) statEl.textContent = zhLoc ? `匹配 ${d.filtered_rows} / ${d.total_rows} 行` : `${d.filtered_rows} / ${d.total_rows} rows`;
          prevBtn.disabled = curPage <= 0;
          nextBtn.disabled = !d.more;
          pageInfo.textContent = `${curPage + 1}`;
          pager.hidden = !d.more && curPage === 0;
          renderDocData(d);
        } catch (err) {
          if (typeof toast === 'function') toast(err?.message || 'Filter failed', 'err');
        }
      };

      if (isSheet) {
        wrap.querySelector('[data-xf-apply]')?.addEventListener('click', () => loadFilteredSheetPage(0));
        wrap.querySelector('[data-xf-q]')?.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); loadFilteredSheetPage(0); } });
        wrap.querySelector('[data-xf-reset]')?.addEventListener('click', () => {
          const qi = wrap.querySelector('[data-xf-q]'); if (qi) qi.value = '';
          const ci = wrap.querySelector('[data-xf-col]'); if (ci) ci.value = '';
          const si = wrap.querySelector('[data-xf-sort]'); if (si) si.value = '';
          const st = wrap.querySelector('[data-xf-stat]'); if (st) st.textContent = '';
          loadOfficePage(0, sheetSel && !sheetSel.hidden ? sheetSel.value : curSheet);
        });
      }

      if (isXlsx) {
        const chartBtn = wrap.querySelector('[data-xc-run]');
        chartBtn?.addEventListener('click', async () => {
          const kind = wrap.querySelector('[data-xc-kind]')?.value || 'bar';
          const region = String(wrap.querySelector('[data-xc-region]')?.value || '').trim();
          const title = String(wrap.querySelector('[data-xc-title]')?.value || '').trim();
          const sheetName = (sheetSel && !sheetSel.hidden && sheetSel.value) || lastData?.title || curSheet || 'Sheet1';
          if (!title || !/^[a-z]+[1-9]\d*:[a-z]+[1-9]\d*$/i.test(region)) {
            if (typeof toast === 'function') toast(zhLoc ? '请填写图表标题和有效范围（如 A1:B10）' : 'Enter a chart title and range (e.g. A1:B10)', 'err');
            return;
          }
          chartBtn.disabled = true;
          try {
            const res = await fetch('/api/office/local-chart-copy', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                conversation_id: typeof conversationId === 'string' ? conversationId : null,
                path: current.path,
                sheet: sheetName,
                kind,
                region,
                title,
              }),
            });
            const d = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(d.detail || ('HTTP ' + res.status));
            pane._loadFileBrowser?.({ force: true });
            if (typeof toast === 'function') toast((zhLoc ? '已生成图表副本：' : 'Saved chart copy: ') + d.filename, 'ok');
            if (d.path) openFile(d.path);
          } catch (err) {
            if (typeof toast === 'function') toast(err?.message || 'Chart copy failed', 'err');
          } finally {
            chartBtn.disabled = false;
          }
        });
      }

      modeBtns.forEach(btn => {
        btn.addEventListener('click', () => {
          const nextMode = btn.dataset.pdfmode || 'page';
          if (nextMode === pdfMode) return;
          pdfMode = nextMode;
          current._pdfMode = pdfMode;
          syncPdfModeBtns();
          if (pdfMode === 'embed') {
            pager.hidden = true;
            renderDocData(lastData);
          } else if (lastData) {
            pager.hidden = !lastData.more && curPage === 0 && !lastData.total;
            renderDocData(lastData);
          } else {
            loadOfficePage(curPage, curSheet);
          }
        });
      });
      prevBtn?.addEventListener('click', () => sheetFilterMode ? loadFilteredSheetPage(curPage - 1) : loadOfficePage(curPage - 1, curSheet));
      nextBtn?.addEventListener('click', () => sheetFilterMode ? loadFilteredSheetPage(curPage + 1) : loadOfficePage(curPage + 1, curSheet));
      sheetSel?.addEventListener('change', () => loadOfficePage(0, sheetSel.value));

      linesEl.replaceChildren(wrap);
      loadOfficePage(curPage, curSheet);
      return;
    }

    if (isMedia) {
      if (editStage) editStage.hidden = true;
      if (linesEl) linesEl.hidden = false;
      const sizeStr = formatImgBytes(current.size);
      if (sbLines) sbLines.textContent = `${(current.media_type === 'audio' ? (zhLoc ? '音频' : 'Audio') : (zhLoc ? '视频' : 'Video'))} · ${sizeStr}`;
      if (sbPos) sbPos.textContent = current.mime || '';
      const qRaw = new URLSearchParams({ path: current.path, _t: String(current._loadedAt || Date.now()) });
      if (typeof conversationId === 'string' && conversationId) qRaw.set('conversation_id', conversationId);
      const rawUrl = '/api/file-raw?' + qRaw.toString();

      const wrap = document.createElement('div');
      wrap.className = 'cv-doc-view';
      wrap.innerHTML =
        '<div class="cv-doc-bar">' +
          '<div class="cv-doc-left">' +
            '<span class="cv-doc-badge is-media">' + escHtml((ext || current.media_type || 'MEDIA').toUpperCase()) + '</span>' +
            '<span class="cv-doc-meta">' + escHtml(sizeStr) + '</span>' +
          '</div>' +
          '<div class="cv-doc-actions">' +
            '<button type="button" class="cv-doc-btn" data-act="open">' + (zhLoc ? '系统打开' : 'Open') + '</button>' +
            '<button type="button" class="cv-doc-btn" data-act="reveal">' + (zhLoc ? '定位文件' : 'Reveal') + '</button>' +
          '</div>' +
        '</div>' +
        '<div class="cv-media-stage"></div>';
      wrap.querySelector('[data-act="open"]')?.addEventListener('click', () => openExternalPath(current.path));
      wrap.querySelector('[data-act="reveal"]')?.addEventListener('click', () => revealExternalPath(current.path));
      const stage = wrap.querySelector('.cv-media-stage');
      const player = document.createElement(current.media_type === 'audio' ? 'audio' : 'video');
      player.className = current.media_type === 'audio' ? 'cv-audio-el' : 'cv-video-el';
      player.controls = true;
      player.src = rawUrl;
      stage.appendChild(player);
      linesEl.replaceChildren(wrap);
      return;
    }

    if (isBinary) {
      if (editStage) editStage.hidden = true;
      if (linesEl) linesEl.hidden = false;
      const sizeStr = formatImgBytes(current.size);
      const magic = current.magic || (zhLoc ? '二进制文件' : 'Binary file');
      const archiveEntries = Array.isArray(current.archive_entries) ? current.archive_entries : [];
      const sqliteTables = Array.isArray(current.sqlite_tables) ? current.sqlite_tables : [];
      const stringsList = Array.isArray(current.strings_preview) ? current.strings_preview : [];
      if (sbLines) sbLines.textContent = `${magic} · ${sizeStr}`;
      if (sbPos) sbPos.textContent = current.hex_bytes ? (zhLoc ? `前 ${current.hex_bytes} B` : `First ${current.hex_bytes} B`) : '';

      const tabs = [];
      if (archiveEntries.length) tabs.push({ id: 'archive', label: (zhLoc ? '压缩包内容' : 'Archive') + ` (${current.archive_total || archiveEntries.length})` });
      if (sqliteTables.length) tabs.push({ id: 'sqlite', label: (zhLoc ? '数据表' : 'Tables') + ` (${sqliteTables.length})` });
      tabs.push({ id: 'hex', label: zhLoc ? '十六进制预览' : 'Hex Dump' });
      tabs.push({ id: 'strings', label: (zhLoc ? '可读字符串' : 'Strings') + (stringsList.length ? ` (${stringsList.length})` : '') });
      let activeBinTab = current._binTab && tabs.some(t => t.id === current._binTab) ? current._binTab : tabs[0].id;

      const wrap = document.createElement('div');
      wrap.className = 'cv-bin-view';
      wrap.innerHTML =
        '<div class="cv-bin-hero">' +
          '<div class="cv-bin-info">' +
            '<div class="cv-bin-title-row">' +
              '<span class="cv-doc-badge is-bin">' + escHtml((ext || 'BIN').toUpperCase()) + '</span>' +
              '<strong class="cv-bin-magic">' + escHtml(magic) + '</strong>' +
              '<span class="cv-doc-meta">' + escHtml(sizeStr) + '</span>' +
            '</div>' +
            '<div class="cv-bin-sub">' +
              '<span>MIME: <code>' + escHtml(current.mime || 'application/octet-stream') + '</code></span>' +
              (current.sha256 ? '<span>SHA-256: <code title="' + escHtml(current.sha256) + '">' + escHtml(current.sha256.slice(0, 16)) + '…</code></span>' : '') +
            '</div>' +
          '</div>' +
          '<div class="cv-doc-actions">' +
            '<button type="button" class="cv-doc-btn is-primary" data-act="open">' + (zhLoc ? '用系统应用打开' : 'Open externally') + '</button>' +
            '<button type="button" class="cv-doc-btn" data-act="reveal">' + (zhLoc ? '定位文件' : 'Reveal') + '</button>' +
          '</div>' +
        '</div>' +
        '<div class="cv-bin-tabs" role="tablist">' +
          tabs.map(t => '<button type="button" class="cv-bin-tab' + (t.id === activeBinTab ? ' is-on' : '') + '" data-bintab="' + t.id + '">' + escHtml(t.label) + '</button>').join('') +
        '</div>' +
        '<div class="cv-bin-stage"></div>';

      wrap.querySelector('[data-act="open"]')?.addEventListener('click', () => openExternalPath(current.path));
      wrap.querySelector('[data-act="reveal"]')?.addEventListener('click', () => revealExternalPath(current.path));

      const stage = wrap.querySelector('.cv-bin-stage');
      const renderBinTab = () => {
        stage.replaceChildren();
        wrap.querySelectorAll('.cv-bin-tab').forEach(b => b.classList.toggle('is-on', b.dataset.bintab === activeBinTab));
        if (activeBinTab === 'archive') {
          const tblWrap = document.createElement('div');
          tblWrap.className = 'cv-sheet-wrap';
          const tbl = document.createElement('table');
          tbl.className = 'cv-doc-table cv-bin-table';
          tbl.innerHTML = '<thead><tr><th>' + (zhLoc ? '条目路径' : 'Entry') + '</th><th>' + (zhLoc ? '原始大小' : 'Size') + '</th><th>' + (zhLoc ? '压缩后' : 'Compressed') + '</th></tr></thead>';
          const tbody = document.createElement('tbody');
          for (const item of archiveEntries) {
            const tr = document.createElement('tr');
            tr.innerHTML = '<td>' + escHtml(item.name) + '</td><td>' + (item.is_dir ? '—' : escHtml(formatImgBytes(item.size))) + '</td><td>' + (item.is_dir ? '—' : escHtml(formatImgBytes(item.compressed))) + '</td>';
            tbody.appendChild(tr);
          }
          tbl.appendChild(tbody);
          tblWrap.appendChild(tbl);
          stage.appendChild(tblWrap);
        } else if (activeBinTab === 'sqlite') {
          const tblWrap = document.createElement('div');
          tblWrap.className = 'cv-sheet-wrap';
          const tbl = document.createElement('table');
          tbl.className = 'cv-doc-table cv-bin-table';
          tbl.innerHTML = '<thead><tr><th>' + (zhLoc ? '对象名称' : 'Name') + '</th><th>' + (zhLoc ? '类型' : 'Type') + '</th></tr></thead>';
          const tbody = document.createElement('tbody');
          for (const item of sqliteTables) {
            const tr = document.createElement('tr');
            tr.innerHTML = '<td><code>' + escHtml(item.name) + '</code></td><td>' + escHtml(item.type) + '</td>';
            tbody.appendChild(tr);
          }
          tbl.appendChild(tbody);
          tblWrap.appendChild(tbl);
          stage.appendChild(tblWrap);
        } else if (activeBinTab === 'strings') {
          if (!stringsList.length) {
            stage.innerHTML = '<div class="cv-doc-empty">' + (zhLoc ? '文件头部未检测到可读 ASCII 字符串。' : 'No printable ASCII strings found in file header.') + '</div>';
          } else {
            const filterInput = document.createElement('input');
            filterInput.type = 'search';
            filterInput.className = 'cv-bin-filter';
            filterInput.placeholder = zhLoc ? '筛选字符串…' : 'Filter strings…';
            const pre = document.createElement('pre');
            pre.className = 'cv-bin-hex';
            const syncStrings = () => {
              const q = filterInput.value.trim().toLowerCase();
              const filtered = q ? stringsList.filter(s => s.toLowerCase().includes(q)) : stringsList;
              pre.textContent = filtered.length ? filtered.join('\n') : (zhLoc ? '无匹配字符串' : 'No matching strings');
            };
            filterInput.addEventListener('input', syncStrings);
            syncStrings();
            stage.append(filterInput, pre);
          }
        } else {
          const note = document.createElement('div');
          note.className = 'cv-bin-note';
          note.textContent = current.size > (current.hex_bytes || 0)
            ? (zhLoc ? `显示文件前 ${current.hex_bytes} 字节的十六进制与 ASCII 对照（总计 ${sizeStr}）` : `Showing first ${current.hex_bytes} bytes of ${sizeStr}`)
            : (zhLoc ? `完整十六进制与 ASCII 对照（${sizeStr}）` : `Full hex & ASCII dump (${sizeStr})`);
          const pre = document.createElement('pre');
          pre.className = 'cv-bin-hex';
          pre.textContent = current.hex_preview || (zhLoc ? '（空文件）' : '(Empty file)');
          stage.append(note, pre);
        }
      };

      wrap.querySelectorAll('.cv-bin-tab').forEach(btn => {
        btn.addEventListener('click', () => {
          activeBinTab = btn.dataset.bintab || 'hex';
          current._binTab = activeBinTab;
          renderBinTab();
        });
      });

      renderBinTab();
      linesEl.replaceChildren(wrap);
      return;
    }
    if (sbLines) sbLines.textContent = zhLoc ? `${totalLines} 行` : `${totalLines} lines`;
    if (sbPos) sbPos.textContent = zhLoc ? '行 1' : 'Ln 1';
    if (editStage && editorEl && linesEl) {
      editStage.hidden = !editMode;
      linesEl.hidden = editMode;
      if (editMode) {
        editorEl.value = String(current.draftContent ?? current.content ?? '');
        editorEl.wrap = wrapLines ? 'soft' : 'off';
        editStage.classList.toggle('is-wrap', wrapLines);
        pane._syncEditorMeta?.(current);
        pane._updateMdSplitPreview?.(current);
        requestAnimationFrame(() => {
          if (options.focusLine) pane._focusEditorLine?.(options.focusLine);
          else editorEl.focus();
        });
        return;
      }
    }

    if (diffText && diffMode) {
      if (splitDiff) {
        renderSplitDiff(linesEl, diffText);
        return;
      }
      if (pendingReviewCache?.taskId && globalThis.CcodeGitScm?.renderHunkDiff) {
        const revTaskId = pendingReviewCache.taskId;
        const revRelPath = pendingReviewCache.relPath;
        globalThis.CcodeGitScm.renderHunkDiff(linesEl, diffText, {
          mode: 'unstaged',
          onHunkAction: async (_p, hunkIndex, action, btnEl) => {
            if (btnEl) btnEl.disabled = true;
            try {
              const res = await fetch(`/api/studio/tasks/${encodeURIComponent(revTaskId)}/review-hunk`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path: revRelPath, hunk_index: hunkIndex, action }),
              });
              const d = await res.json().catch(() => ({}));
              if (!res.ok) throw new Error(d.detail || ('HTTP ' + res.status));
              invalidateReviewCache();
              const updatedChange = (d.changes || []).find(c => c.path === revRelPath);
              current.diff = updatedChange?.diff || '';
              if (action === 'reject' || action === 'revert') {
                await openFile(current.path, { forceReload: true, diff: current.diff });
                diffMode = Boolean(current.diff);
                renderActiveTab();
              } else {
                if (!current.diff) diffMode = false;
                renderActiveTab();
              }
              if (typeof toast === 'function') toast(action === 'accept' ? (zhLoc ? '已接受该变更块' : 'Accepted hunk') : (zhLoc ? '已撤销该变更块' : 'Rejected hunk'), 'ok');
            } catch (err) {
              if (typeof toast === 'function') toast((zhLoc ? '分块审阅失败：' : 'Hunk review failed: ') + (err?.message || ''), 'err');
            } finally {
              if (btnEl) btnEl.disabled = false;
            }
          },
        });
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

    if (mdPreviewActive) {
      const mdRaw = String(current.draftContent ?? current.content ?? '');
      const mdLines = mdRaw.split('\n').length;
      const mdChars = mdRaw.replace(/\s+/g, '').length;
      if (sbLines) sbLines.textContent = zhLoc ? `${mdLines} 行 · ${mdChars.toLocaleString()} 字` : `${mdLines} lines · ${mdChars.toLocaleString()} chars`;
      if (sbPos) sbPos.textContent = zhLoc ? '预览模式' : 'Preview';

      const resolveSiblingPath = (baseFilePath, relUrl) => {
        const cleanUrl = String(relUrl || '').trim().split('#')[0].split('?')[0];
        if (!cleanUrl || current.virtual) return '';
        let decoded = cleanUrl;
        try { decoded = decodeURIComponent(cleanUrl); } catch {}
        if (/^([a-zA-Z]:[\\/]|\/)/.test(decoded)) return decoded;
        const rawBase = String(baseFilePath || '').replace(/\\/g, '/');
        const slashIdx = rawBase.lastIndexOf('/');
        const baseDir = slashIdx >= 0 ? rawBase.slice(0, slashIdx) : '';
        const isAbs = baseDir.startsWith('/') || /^[a-zA-Z]:/.test(baseDir);
        const prefix = baseDir.startsWith('/') ? '/' : '';
        const parts = (baseDir ? baseDir.split('/') : []).concat(decoded.split('/'));
        const stack = [];
        for (const seg of parts) {
          if (!seg || seg === '.') continue;
          if (seg === '..') {
            if (stack.length && !(stack.length === 1 && /^[a-zA-Z]:$/.test(stack[0]))) stack.pop();
          } else {
            stack.push(seg);
          }
        }
        return (isAbs && prefix ? prefix : '') + stack.join('/');
      };

      // Parse optional YAML frontmatter (---\n...\n---) into a sleek metadata strip
      let bodyText = mdRaw.replace(/\r\n?/g, '\n');
      const fmEntries = [];
      const fmMatch = bodyText.match(/^---\n([\s\S]*?)\n---(?:\n|$)/);
      if (fmMatch) {
        const fmLines = fmMatch[1].split('\n');
        let validFm = true;
        for (const fl of fmLines) {
          const trimmed = fl.trim();
          if (!trimmed || trimmed.startsWith('#')) continue;
          const kv = trimmed.match(/^([A-Za-z0-9_-]{1,32})\s*:\s*(.*)$/);
          if (kv) fmEntries.push([kv[1], kv[2].replace(/^['"]|['"]$/g, '').trim()]);
          else if (!/^\s+[-*]/.test(fl)) { validFm = false; break; }
        }
        if (validFm && fmEntries.length) {
          bodyText = bodyText.slice(fmMatch[0].length);
        } else {
          fmEntries.length = 0;
        }
      }

      // Safely normalize common GitHub README HTML layout tags outside fenced code blocks
      // (still rendered exclusively through CCodeMarkdown's strict HTML escaper — zero raw HTML injection).
      const isDarkUi = typeof document !== 'undefined' && document.body.classList.contains('theme-dark');
      const normalizeReadmeHtmlOutsideFences = (src) => {
        const parts = src.split(/(^```[^\n]*\n[\s\S]*?^```\s*$)/gm);
        return parts.map((seg, idx) => {
          if (idx % 2 === 1) return seg;
          let s = seg;
          // <picture> with dark/light <source> + fallback <img> -> Markdown image
          s = s.replace(/<picture\b[^>]*>([\s\S]*?)<\/picture>/gi, (_, inner) => {
            const scheme = isDarkUi ? 'dark' : 'light';
            const sourceRe = new RegExp(`<source[^>]*prefers-color-scheme:\\s*${scheme}[^>]*srcset=["']([^"']+)["'][^>]*>`, 'i');
            const sourceRe2 = new RegExp(`<source[^>]*srcset=["']([^"']+)["'][^>]*prefers-color-scheme:\\s*${scheme}[^>]*>`, 'i');
            const imgSrc = (inner.match(sourceRe) || inner.match(sourceRe2) || inner.match(/<img[^>]*src=["']([^"']+)["']/i) || [])[1] || '';
            const alt = (inner.match(/<img[^>]*alt=["']([^"']*)["']/i) || [])[1] || '';
            return imgSrc ? `\n![${alt}](${imgSrc})\n` : '';
          });
          // Standalone <img src="..." alt="..."> -> Markdown image
          s = s.replace(/<img\b([^>]*)\/?>/gi, (_, attrs) => {
            const imgSrc = (attrs.match(/\bsrc=["']([^"']+)["']/i) || [])[1] || '';
            const alt = (attrs.match(/\balt=["']([^"']*)["']/i) || [])[1] || '';
            return imgSrc ? `![${alt}](${imgSrc})` : '';
          });
          // <br> tags -> clean line break
          s = s.replace(/<br\s*\/?>/gi, '  \n');
          // Alignment wrapper tags (<div align="center">, </p>, etc.)
          s = s.replace(/<\/?(?:div|p|center|section|header|footer|span|sub|sup)\b[^>]*>/gi, '\n');
          return s;
        }).join('');
      };
      bodyText = normalizeReadmeHtmlOutsideFences(bodyText);

      const mdOpts = {
        headingIds: true,
        resolveImage: (url) => {
          const u = String(url || '').trim();
          if (!u) return null;
          if (/^https?:\/\//i.test(u)) return u;
          if (/^\/api\//i.test(u)) return u;
          const resolved = resolveSiblingPath(current.path, u);
          if (!resolved) return null;
          const qImg = new URLSearchParams({ path: resolved });
          if (typeof conversationId === 'string' && conversationId) qImg.set('conversation_id', conversationId);
          return '/api/file-raw?' + qImg.toString();
        },
        resolveLink: (url) => {
          const u = String(url || '').trim();
          if (!u) return null;
          if (u.startsWith('#')) {
            const rawAnchor = u.slice(1);
            let decodedAnchor = rawAnchor;
            try { decodedAnchor = decodeURIComponent(rawAnchor); } catch {}
            const slug = globalThis.CCodeMarkdown?.slugifyHeading?.(decodedAnchor) || decodedAnchor;
            return { anchor: slug };
          }
          if (/^(https?:\/\/|mailto:)/i.test(u)) return { href: u };
          const resolved = resolveSiblingPath(current.path, u);
          return resolved ? { local: resolved } : null;
        },
      };

      const docWrap = document.createElement('article');
      docWrap.className = 'cv-md-doc';

      if (current.truncated) {
        const banner = document.createElement('div');
        banner.className = 'cv-trunc-banner';
        banner.textContent = zhLoc
          ? `文件较大（${formatImgBytes(current.size)}），当前仅预览前 256 KB 内容。`
          : `Large file (${formatImgBytes(current.size)}) — previewing first 256 KB.`;
        docWrap.appendChild(banner);
      }

      if (fmEntries.length) {
        const fmCard = document.createElement('div');
        fmCard.className = 'cv-md-frontmatter';
        fmCard.innerHTML = fmEntries.slice(0, 12).map(([k, v]) =>
          '<span class="cv-md-fm-chip"><strong>' + escHtml(k) + '</strong><span>' + escHtml(v || '—') + '</span></span>'
        ).join('');
        docWrap.appendChild(fmCard);
      }

      const bodyEl = document.createElement('div');
      bodyEl.className = 'cv-md-body';
      if (bodyText.trim()) {
        bodyEl.innerHTML = globalThis.CCodeMarkdown?.render
          ? globalThis.CCodeMarkdown.render(bodyText, mdOpts)
          : '<pre>' + escHtml(bodyText) + '</pre>';
      } else {
        bodyEl.innerHTML = '<div class="cv-doc-empty">' + (zhLoc ? '（空 Markdown 文档）' : '(Empty Markdown document)') + '</div>';
      }

      // Build collapsible Table of Contents when document has >= 3 headings
      const headings = Array.from(bodyEl.querySelectorAll('h1[data-md-heading],h2[data-md-heading],h3[data-md-heading]'));
      if (headings.length >= 3) {
        const toc = document.createElement('details');
        toc.className = 'cv-md-toc';
        const sum = document.createElement('summary');
        sum.textContent = (zhLoc ? '目录大纲' : 'Table of Contents') + ` (${headings.length})`;
        const list = document.createElement('nav');
        list.className = 'cv-md-toc-list';
        for (const h of headings.slice(0, 60)) {
          const lvl = Number(h.tagName.slice(1)) || 1;
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'cv-md-toc-item is-h' + lvl;
          btn.textContent = h.textContent.trim();
          btn.addEventListener('click', () => {
            h.scrollIntoView({ behavior: 'smooth', block: 'start' });
          });
          list.appendChild(btn);
        }
        toc.append(sum, list);
        docWrap.appendChild(toc);
      }

      // Handle interactive anchors, local relative file links, and click-to-zoom images
      bodyEl.addEventListener('click', ev => {
        const anchor = ev.target.closest?.('a[data-md-anchor]');
        if (anchor) {
          ev.preventDefault();
          const slug = anchor.dataset.mdAnchor || '';
          const target = Array.from(bodyEl.querySelectorAll('[data-md-heading]')).find(
            el => (el.dataset.mdHeading || '') === slug
          );
          target?.scrollIntoView({ behavior: 'smooth', block: 'start' });
          return;
        }
        const localLink = ev.target.closest?.('a[data-md-local-link]');
        if (localLink) {
          ev.preventDefault();
          const targetPath = localLink.dataset.mdLocalLink;
          if (targetPath) openFile(targetPath);
          return;
        }
        const img = ev.target.closest?.('img.cv-md-img');
        if (img && img.src && typeof window.ccodeOpenImageLightbox === 'function') {
          window.ccodeOpenImageLightbox(img.src, img.alt || current.name);
        }
      });

      docWrap.appendChild(bodyEl);
      linesEl.replaceChildren(docWrap);
      return;
    }

    const rawLines = current._lines || (current._lines = String(current.content || '').split('\n'));
    const startLine = options.startLine ?? current.startLine ?? null;
    const endLine = options.endLine ?? current.endLine ?? startLine;
    const totalChunks = Math.ceil(rawLines.length / CV_CHUNK_SIZE);
    const buildCodeChunk = (chunkIdx) => {
      const start = chunkIdx * CV_CHUNK_SIZE;
      const end = Math.min(rawLines.length, start + CV_CHUNK_SIZE);
      const chunk = document.createElement('div');
      chunk.className = 'cv-chunk';
      chunk.dataset.chunkIndex = String(chunkIdx);
      let chunkHtml = '';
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
      return chunk;
    };

    if (totalChunks > CHUNK_VIRTUAL_THRESHOLD && globalThis.CCodeVirtualList) {
      linesEl.replaceChildren();
      if (current.truncated) {
        const banner = document.createElement('div');
        banner.className = 'cv-trunc-banner';
        banner.textContent = zhLoc
          ? `文件较大（${formatImgBytes(current.size)}），当前仅只读预览前 256 KB 内容。`
          : `Large file (${formatImgBytes(current.size)}) — showing first 256 KB read-only.`;
        linesEl.appendChild(banner);
      }
      const vlHost = document.createElement('div');
      vlHost.className = 'cv-chunks-virtual';
      linesEl.appendChild(vlHost);
      const chunkIndices = Array.from({ length: totalChunks }, (_, i) => i);
      codeChunkVirtualList = globalThis.CCodeVirtualList.create({
        container: vlHost,
        scrollContainer: scrollEl || linesEl,
        items: chunkIndices,
        estimateHeight: (_, idx) => {
          const count = Math.min(CV_CHUNK_SIZE, rawLines.length - idx * CV_CHUNK_SIZE);
          return Math.max(24, count * 21);
        },
        overscan: 2,
        threshold: CHUNK_VIRTUAL_THRESHOLD,
        keyOf: (idx) => current.path + ':c:' + idx,
        renderItem: buildCodeChunk,
      });
      if (startLine) {
        codeChunkVirtualList.scrollToIndex(Math.floor((startLine - 1) / CV_CHUNK_SIZE), 'center');
        requestAnimationFrame(() => {
          const targetRow = linesEl.querySelector(`.cv-line[data-line="${startLine}"]`);
          targetRow?.scrollIntoView({block: 'center', behavior: 'smooth'});
        });
      }
      return;
    }

    const frag = document.createDocumentFragment();
    if (current.truncated) {
      const banner = document.createElement('div');
      banner.className = 'cv-trunc-banner';
      banner.textContent = zhLoc
        ? `文件较大（${formatImgBytes(current.size)}），当前仅只读预览前 256 KB 内容。`
        : `Large file (${formatImgBytes(current.size)}) — showing first 256 KB read-only.`;
      frag.appendChild(banner);
    }
    for (let cIdx = 0; cIdx < totalChunks; cIdx++) {
      frag.appendChild(buildCodeChunk(cIdx));
    }
    linesEl.replaceChildren(frag);

    if (startLine) {
      requestAnimationFrame(() => {
        const targetRow = linesEl.querySelector(`.cv-line[data-line="${startLine}"]`);
        targetRow?.scrollIntoView({block: 'center', behavior: 'smooth'});
      });
    }
  }

  const RECENT_FILES_KEY = 'ccode.recent_files';
  function readRecentFiles() {
    try {
      const arr = JSON.parse(localStorage.getItem(RECENT_FILES_KEY) || '[]');
      return Array.isArray(arr) ? arr.filter(x => typeof x === 'string' && x).slice(0, 8) : [];
    } catch { return []; }
  }
  function rememberRecentFile(path) {
    const root = window.ccodeFolderPath?.() || '';
    const rel = normalizeTreeRelPath(path, root) || String(path || '').trim();
    if (!rel) return;
    const next = [rel, ...readRecentFiles().filter(x => x !== rel)].slice(0, 8);
    try { localStorage.setItem(RECENT_FILES_KEY, JSON.stringify(next)); } catch {}
  }

  async function openFile(rawPath, options = {}) {
    if (!rawPath) return;
    if (window.innerWidth <= 1100 && !options.silent) {
      document.querySelector('.app')?.classList.add('sidebar-hidden');
    }
    if (options.diff !== undefined) diffMode = false;
    switchTabScope();
    const sequence = ++openSequence;
    const existing = openTabs.find(t => t.path === rawPath);
    if (existing && !options.forceReload) {
      activeTabPath = existing.path;
      rememberRecentFile(existing.path);
      if (options.edit === true && existing.kind === 'text' && !existing.truncated) {
        editMode = true;
        diffMode = false;
      } else if (options.edit === false) {
        editMode = false;
      } else {
        editMode = existing.kind === 'text' && !existing.truncated && !!existing.dirty;
      }
      if (options.diff) existing.diff = options.diff;
      if (options.startLine) {
        existing.startLine = options.startLine;
        existing.endLine = options.endLine;
        existing._mdMode = 'source';
      } else if (options.mdMode) {
        existing._mdMode = options.mdMode;
      }
      if (!options.silent || !document.getElementById('codeViewerPane')?.hidden) renderActiveTab(options);
      return;
    }
    try {
      const q = new URLSearchParams({path: rawPath});
      if (typeof conversationId === 'string' && conversationId) q.set('conversation_id', conversationId);
      const r = await fetch('/api/file-view?' + q.toString());
      if (!r.ok) {
        const error = await r.json().catch(() => ({}));
        if (!options.silent) toast(error.detail || '无法预览文件', 'err');
        return;
      }
      const data = await r.json();
      if (sequence !== openSequence || tabScope !== scopeKey()) return;
      if (options.treeVersion != null && options.treeVersion !== treeVersion) return;
      const idx = openTabs.findIndex(t => t.path === data.path);
      const extLow = String(data.name || '').includes('.') ? String(data.name).split('.').pop().toLowerCase() : '';
      const defaultMdMode = (extLow === 'md' || extLow === 'markdown' || extLow === 'mdx')
        ? (options.startLine ? 'source' : (options.mdMode || 'preview'))
        : undefined;
      const entry = {
        ...data,
        _lines: null,
        _loadedAt: Date.now(),
        _mdMode: defaultMdMode,
        diff: options.diff || '',
        startLine: options.startLine || null,
        endLine: options.endLine || null,
      };
      if (idx >= 0 && openTabs[idx].saving) return;
      if (idx >= 0 && openTabs[idx].dirty && !options.forceReload) {
        activeTabPath = data.path;
        editMode = true;
        renderActiveTab(options);
        return;
      }
      if (idx >= 0 && openTabs[idx].dirty && !confirmDiscard(openTabs[idx])) return;
      if (idx >= 0) openTabs[idx] = {...entry, pinned: openTabs[idx].pinned, _mdMode: options.startLine ? 'source' : (openTabs[idx]._mdMode || defaultMdMode)};
      else openTabs.push(entry);
      activeTabPath = data.path;
      editMode = options.edit === true && entry.kind === 'text' && !entry.truncated;
      rememberRecentFile(data.path);
      persistCurrentScopeNow();
      schedulePersistProjectState();
      renderActiveTab(options);
    } catch {}
  }

  async function restoreProjectWorkspaceState() {
    const root = window.ccodeFolderPath?.() || treeRoot || '';
    if (!root || treeLocation) return;
    const sc = scopeKey();
    if (restoredProjects.has(sc)) return;
    restoredProjects.add(sc);
    try {
      const res = await fetch('/api/projects/recent?limit=25');
      if (!res.ok) return;
      const data = await res.json();
      const normRoot = root.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase();
      const proj = (data.projects || []).find(p => String(p.root || '').replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase() === normRoot);
      if (!proj) return;
      if (Array.isArray(proj.expanded_dirs)) {
        for (const d of proj.expanded_dirs) {
          if (d && typeof d === 'string') expandedDirs.add(d);
        }
      }
      const savedLocal = savedOpenTabPaths.get(sc);
      const tabPaths = (savedLocal?.openTabPaths?.length ? savedLocal.openTabPaths : proj.open_tabs) || [];
      if (tabPaths.length && !openTabs.length) {
        for (const tp of tabPaths.slice(0, 8)) {
          if (scopeKey() !== sc) return;
          await openFile(tp, { silent: true });
        }
      }
    } catch {}
  }

  async function openMarkdownAttachment(fileInfo) {
    if (!fileInfo?.file_id) return;
    try {
      const r = await fetch('/api/files/' + encodeURIComponent(fileInfo.file_id) + '/raw');
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const text = await r.text();
      const vPath = 'attachment://' + fileInfo.file_id + '/' + (fileInfo.filename || 'document.md');
      const idx = openTabs.findIndex(t => t.path === vPath);
      const entry = {
        path: vPath,
        name: fileInfo.filename || 'document.md',
        kind: 'text',
        virtual: true,
        truncated: false,
        size: fileInfo.size || text.length,
        content: text,
        breadcrumbs: [lang === 'zh' ? '上传附件' : 'Attachment', fileInfo.filename || 'document.md'],
        _lines: null,
        _loadedAt: Date.now(),
        _mdMode: 'preview',
      };
      if (idx >= 0) openTabs[idx] = { ...entry, pinned: openTabs[idx].pinned };
      else openTabs.push(entry);
      activeTabPath = vPath;
      editMode = false;
      diffMode = false;
      renderActiveTab();
    } catch (err) {
      if (typeof toast === 'function') toast((lang === 'zh' ? '无法预览 Markdown 附件：' : 'Failed to preview Markdown: ') + (err?.message || ''), 'err');
    }
  }

  if (typeof window !== 'undefined') {
    window.ccodeOpenFile = openFile;
    window.ccodeOpenMarkdownAttachment = openMarkdownAttachment;
    window.ccodeCloseCodeViewer = closeViewer;
    window.ccodeSyncTerminalPane = syncTerminalPane;
    window.ccodeToggleWorkspacePane = toggleWorkspacePane;
    window.ccodeInvalidateReviewCache = invalidateReviewCache;
    window.ccodeRunCommandForFile = runCommandForFile;
    window.ccodeNormalizeTreeRelPath = normalizeTreeRelPath;
    window.ccodeAncestorDirsOf = ancestorDirsOf;
    window.ccodeRestoreWorkspaceState = restoreProjectWorkspaceState;
    window.ccodeHasDirtyEditorDrafts = hasAnyDirtyDraft;
    window.ccodeOpenInspectPane = () => {
      const pane = ensurePane();
      if (!pane) return;
      pane.hidden = false;
      document.body.classList.add('code-viewer-open');
      setInspectOpen(true);
    };
  }
  document.addEventListener('keydown', ev => {
    const pane = document.getElementById('codeViewerPane');
    if (!pane || pane.hidden || pane.classList.contains('is-terminal-only') || pane.classList.contains('is-image-view')) return;
    if ((ev.metaKey || ev.ctrlKey) && !ev.shiftKey && !ev.altKey) {
      const k = ev.key.toLowerCase();
      if (k === 'f') {
        ev.preventDefault();
        pane.querySelector('#cvSearchBtn')?.click();
      } else if (k === 's' && pane._isEditMode?.()) {
        ev.preventDefault();
        pane._saveActiveEditor?.();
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
  const liveProviderModels = new Map();
  const liveFetchInFlight = new Map();
  let unconfirmedCustomUrl = false;
  window.ccodeConfirmModelUrl = confirmed => { unconfirmedCustomUrl = !confirmed; };
  window.ccodeCancelCloudModels = (prov = selectedProvider) => {
    const job = liveFetchInFlight.get(prov);
    liveFetchInFlight.delete(prov);
    job?.controller.abort();
    window.ccodeSyncCloudModelPicker?.(prov, {loading: false});
  };
  const ollamaHealth = {checked:false, loading:false, ok:false, count:0, ts:0};
  window.ccodeOllamaStatus = (state, count=0) => {
    Object.assign(ollamaHealth, {checked:state!=='loading', loading:state==='loading',
      ok:state==='ready', count, ts:Date.now()});
    const pop = document.getElementById('modelPop');
    if (pop && !pop.hidden && selectedProvider === 'ollama') renderModelPop();
  };
  const PROVIDERS = [
    {id: 'ollama', label: 'Ollama'},
    {id: 'gemini', label: 'Gemini API'},
    {id: 'antigravity', label: 'Antigravity'},
    {id: 'codex', label: 'Codex'},
    {id: 'claude', label: 'Claude'},
    {id: 'deepseek', label: 'DeepSeek'},
    {id: 'custom', label: 'Custom'}
  ];
  window.ccodeModelTier = localStorage.getItem('ccode.model_tier') || 'Medium';

  function baseUrlForProvider(prov) {
    if (prov === 'ollama') return (document.getElementById('ollamaUrl')?.value || 'http://127.0.0.1:11434').trim();
    if (prov === 'custom') return (document.getElementById('customBaseUrl')?.value || '').trim();
    return '';
  }

  async function fetchLiveProviderModels(prov, { force = false } = {}) {
    if (!prov) return;
    if (['codex','antigravity','claude'].includes(prov)) {
      if (force && selectedProvider === prov) await loadModels();
      return;
    }
    if (prov === 'ollama') {
      if (prov === selectedProvider && (force || (!ollamaHealth.loading && Date.now()-ollamaHealth.ts >= 15000))) await loadModels();
      return;
    }
    if (prov !== selectedProvider) return;
    const apiKey = document.getElementById('apiKey')?.value?.trim() || '';
    const baseUrl = baseUrlForProvider(prov);
    if (prov === 'custom' && unconfirmedCustomUrl && typeof hasProviderKey === 'function' && hasProviderKey(prov)) {
      window.ccodeSyncCloudModelPicker?.(prov, {loading:false, warning:'接口地址已更改，请确认 API Key 与新地址匹配后点击「获取模型」'});
      return;
    }
    const cacheKey = `${prov}|${baseUrl}|${apiKey ? apiKey.slice(-6) : ''}`;
    const cached = liveProviderModels.get(prov);
    if (!force && cached && cached.key === cacheKey && (Date.now() - cached.ts) < 60000) {
      window.ccodeSyncCloudModelPicker?.(prov, cached);
      return;
    }
    if (liveFetchInFlight.get(prov)?.key === cacheKey && !force) return;
    liveFetchInFlight.get(prov)?.controller.abort();
    const controller = new AbortController();
    const job = {key:cacheKey, controller};
    const timer = setTimeout(() => controller.abort(), 10000);
    const diagnostic = msg => prov === 'custom' && /401|403/.test(msg)
      ? msg + ' · 若刚切换了接口厂商预设，请确认上方 API Key 与当前接口地址匹配' : msg;
    liveFetchInFlight.set(prov, job);
    liveProviderModels.delete(prov);
    window.ccodeSyncCloudModelPicker?.(prov, {loading: true, models: [], live: false, warning: ''});
    const current = () => liveFetchInFlight.get(prov) === job && selectedProvider === prov &&
      baseUrlForProvider(prov) === baseUrl && (document.getElementById('apiKey')?.value?.trim() || '') === apiKey;
    try {
      const resp = await fetch('/api/models', {
        signal: controller.signal, method: 'POST',
        headers: {'Content-Type': 'application/json', ...(typeof profileHeaders === 'function' ? profileHeaders(prov) : {})},
        body: JSON.stringify({ provider: prov, ollama_url: baseUrl, api_key: apiKey }),
      });
      if (!resp.ok) throw Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (!current()) return;
      const names = (data.models || []).map(m => String(m?.name || '').trim()).filter(Boolean);
      const entry = {
        key: cacheKey,
        ts: Date.now(),
        models: names,
        live: Boolean(data.live),
        warning: diagnostic(String(data.warning || '')),
      };
      liveProviderModels.set(prov, entry);
      window.ccodeSyncCloudModelPicker?.(prov, entry);
      if (entry.live) window.ccodeRefreshRuntimeCapabilities?.();
      const pop = document.getElementById('modelPop');
      if (pop && !pop.hidden && selectedProvider === prov) renderModelPop();
    } catch (err) {
      if (!current()) return;
      const entry = {key:cacheKey, ts:Date.now(), models:[], live:false, warning: controller.signal.aborted ? '拉取模型列表超时，请检查网络/代理设置或直接手动输入模型名' : diagnostic(String(err?.message || ''))};
      liveProviderModels.set(prov, entry);
      window.ccodeSyncCloudModelPicker?.(prov, entry);
      const pop = document.getElementById('modelPop');
      if (pop && !pop.hidden && selectedProvider === prov) renderModelPop();
    } finally {
      clearTimeout(timer);
      if (liveFetchInFlight.get(prov) === job) {
        const stale = !current();
        liveFetchInFlight.delete(prov);
        if (stale && selectedProvider === prov) window.ccodeSyncCloudModelPicker?.(prov, {loading:false});
      }
    }
  }
  window.ccodeRefreshCloudModels = (prov, force = true) => fetchLiveProviderModels(prov || selectedProvider, { force });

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
    const add = (name, running = false, installed = null) => {
      const clean = String(name || '').trim();
      if (!clean || seen.has(clean)) return;
      seen.add(clean);
      items.push({name: clean, running, installed});
    };
    if (['codex','antigravity','claude'].includes(prov)) {
      for (const opt of document.getElementById('modelSelect').options) if (opt.value) add(opt.value);
      return items;
    }
    if (prov === 'ollama') {
      const sel = document.getElementById('modelSelect');
      if (sel) {
        for (const opt of sel.options) {
          if (!opt.value) continue;
          add(opt.value, /\(running\)/i.test(opt.textContent || ''), true);
        }
      }
    } else {
      const remote = liveProviderModels.get(prov)?.models || [];
      for (const name of remote) add(name, true, true);
    }
    return items;
  }

  function selectProviderAndModel(prov, modelName) {
    const provSel = document.getElementById('providerSelect');
    const provChanged = Boolean(prov && prov !== selectedProvider && provSel);
    if (provChanged) {
      if (modelName) window._ccodeSuppressSwitchNotice = true;
      try {
        provSel.value = prov;
        provSel.dispatchEvent(new Event('change', {bubbles: true}));
      } finally {
        if (modelName) window._ccodeSuppressSwitchNotice = false;
      }
    }
    if (modelName) {
      selectedModel = modelName;
      if (['ollama','codex','antigravity','claude'].includes(selectedProvider)) {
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
      window.ccodePrewarmProvider?.(selectedProvider, modelName);
      window.ccodeNotifyModelSwitch?.({ kind: 'model', provider: selectedProvider, model: modelName });
    }
  }

  function renderModelPop() {
    const pop = ensureModelPop();
    if (!pop) return;
    const currentModel = (typeof getModel === 'function' ? getModel() : '') || '';
    const models = collectModelsForProvider(selectedProvider);
    const tier = selectedProvider === 'codex' ? codexEffort(currentModel)
      : selectedProvider === 'claude' && typeof claudeEffort === 'function' ? claudeEffort(currentModel)
      : window.ccodeModelTier || 'Medium';
    const zhPop = lang === 'zh';
    let statusHtml = '';
    if (selectedProvider === 'ollama') {
      if (!ollamaHealth.checked) {
        statusHtml = `<div class="mp-status-bar is-checking"><span class="mp-status-dot"></span><span>${zhPop ? '正在检测本地 Ollama 服务…' : 'Checking local Ollama…'}</span></div>`;
      } else if (ollamaHealth.ok) {
        statusHtml = `<div class="mp-status-bar is-ok"><span class="mp-status-dot"></span><span>${zhPop ? `Ollama 本地已连接 · ${ollamaHealth.count} 个已安装模型` : `Ollama connected · ${ollamaHealth.count} installed`}</span></div>`;
      } else {
        statusHtml = `<div class="mp-status-bar is-warn"><span class="mp-status-dot"></span><span>${zhPop ? 'Ollama 本地未连接（请先启动 ollama serve）' : 'Ollama unreachable (start ollama serve)'}</span></div>`;
      }
    } else {
      const cached = liveProviderModels.get(selectedProvider);
      if (cached && !cached.live) {
        statusHtml = '<div class="mp-status-bar is-warn">' + escHtml(cached.warning || (zhPop ? '模型同步失败，请刷新或手动输入模型 ID' : 'Sync failed. Refresh or enter a model ID.')) + '</div>';
      } else if (cached?.live) {
        statusHtml = `<div class="mp-status-bar is-ok"><span class="mp-status-dot"></span><span>${escHtml(cached.models.length ? (zhPop ? `已实时同步 · ${cached.models.length} 个可用模型` : `Live synced · ${cached.models.length} models`) : (cached.warning || (zhPop ? '接口返回空列表，可手动输入模型 ID' : 'Empty model list; enter a model ID manually')))}</span></div>`;
      }
    }
    pop.innerHTML =
      '<div class="mp-head">' +
        '<div class="mp-providers" role="tablist">' +
          PROVIDERS.map(p => `<button type="button" class="mp-prov${p.id === selectedProvider ? ' is-active' : ''}" data-mp-prov="${p.id}">${p.label}</button>`).join('') +
        '</div>' +
      '</div>' +
      statusHtml +
      (['codex','antigravity','claude','ollama'].includes(selectedProvider) ? '' : '<div class="mp-custom-row">' +
        '<input type="text" class="mp-input" id="mpCustomInput" value="' + escHtml(currentModel) + '" placeholder="' + (lang === 'zh' ? '输入或选择模型名称…' : 'Type or pick a model…') + '" autocomplete="off" spellcheck="false">' +
        '<button type="button" class="mp-apply" id="mpApplyBtn">' + (lang === 'zh' ? '选用' : 'Use') + '</button>' +
      '</div>') +
      '<div class="mp-list" role="listbox">' +
        models.map(m => {
          const on = m.name === currentModel;
          const stateBadge = selectedProvider === 'ollama' && m.installed !== null
            ? (m.installed
              ? `<span class="mp-item-state is-installed">${zhPop ? '已安装' : 'Installed'}</span>`
              : `<span class="mp-item-state is-pull">${zhPop ? '需拉取' : 'Pull'}</span>`)
            : '';
          return `<button type="button" class="mp-item${on ? ' is-selected' : ''}" data-mp-model="${escHtml(m.name)}">` +
            `<span class="mp-item-dot${m.running ? ' is-running' : ''}"></span>` +
            `<span class="mp-item-name">${escHtml(selectedProvider === 'codex' ? codexModelLabel(m.name) : selectedProvider === 'antigravity' ? agyLabel(m.name) : selectedProvider === 'claude' && typeof claudeModelLabel === 'function' ? claudeModelLabel(m.name) : m.name)}</span>` +
            stateBadge +
            `<span class="mp-item-tier">${escHtml(selectedProvider === 'codex' ? codexEffortLabel(codexEffort(m.name)) : selectedProvider === 'claude' && typeof claudeEffort === 'function' ? claudeEffortLabel(claudeEffort(m.name)) : tier)}</span>` +
            (on ? '<span class="mp-item-check">✓</span>' : '') +
          `</button>`;
        }).join('') +
      '</div>' +
      '<div class="mp-tier-bar">' +
        '<span class="mp-tier-label">' + (lang === 'zh' ? '推理强度' : 'Effort') + '</span>' +
        '<div class="mp-tiers">' +
          (selectedProvider === 'codex' ? codexEfforts(currentModel) : selectedProvider === 'claude' && typeof claudeEfforts === 'function' ? claudeEfforts(currentModel) : ['Low', 'Medium', 'High']).map(tName => {
            const tips = lang === 'zh'
              ? { Low: '极速直出（关闭长思考链，响应最快）', Medium: '均衡推理（使用模型默认思考链）', High: '深度思考（开启完整思考与依据摘要）' }
              : { Low: 'Fast direct reply (disables long thinking)', Medium: 'Balanced reasoning (model default)', High: 'Deep reasoning with evidence summary' };
            const btnLbl = selectedProvider === 'codex' ? codexEffortLabel(tName) : selectedProvider === 'claude' && typeof claudeEffortLabel === 'function' ? claudeEffortLabel(tName) : tName;
            return `<button type="button" class="mp-tier-btn${tier === tName ? ' is-active' : ''}" data-mp-tier="${tName}" title="${escHtml(tips[tName] || '')}">${btnLbl}</button>`;
          }).join('') +
        '</div>' +
      '</div>' +
      '<div class="mp-foot">' +
        '<button type="button" class="mp-settings-link" id="mpOpenSettings">' +
          (lang === 'zh' ? '⚙ 模型接口与 API Key 设置 →' : '⚙ API Key & Provider Settings →') +
        '</button>' +
        '<button type="button" class="mp-refresh-btn" id="mpRefreshModels" title="' + (lang === 'zh' ? '从当前接口实时拉取可用模型列表' : 'Fetch live models from API') + '">↻</button>' +
      '</div>';

    if (selectedProvider === 'antigravity') {
      pop.querySelectorAll('.mp-custom-row,.mp-tier-bar,.mp-item-tier').forEach(el => el.remove());
      if (!models.length) pop.querySelector('.mp-list').textContent = $('agyStatus').textContent;
    }
    if (selectedProvider === 'codex') {
      pop.querySelector('.mp-custom-row')?.remove();
      pop.querySelector('.mp-tiers')?.classList.add('cx-efforts');
      if (!codexEfforts(currentModel).length) pop.querySelector('.mp-tier-bar')?.remove();
      if (!models.length) {
        pop.querySelector('.mp-tier-bar')?.remove();
        pop.querySelector('.mp-list').textContent = $('codexStatus').textContent;
      }
      pop.querySelector('#mpOpenSettings').textContent = zhPop ? 'Codex 账号与额度 →' : 'Codex account & limits →';
    }
    if (selectedProvider === 'claude') {
      pop.querySelector('.mp-custom-row')?.remove();
      pop.querySelector('.mp-tiers')?.classList.add('cx-efforts');
      if (typeof claudeEfforts === 'function' && !claudeEfforts(currentModel).length) pop.querySelector('.mp-tier-bar')?.remove();
      if (!models.length) {
        pop.querySelector('.mp-tier-bar')?.remove();
        pop.querySelector('.mp-list').textContent = $('claudeStatus')?.textContent || '';
      }
      pop.querySelector('#mpOpenSettings').textContent = zhPop ? 'Claude 账号与额度 →' : 'Claude account & limits →';
    }
    pop.querySelectorAll('[data-mp-prov]').forEach(btn => {
      btn.addEventListener('click', ev => {
        ev.stopPropagation();
        selectProviderAndModel(btn.dataset.mpProv, null);
        fetchLiveProviderModels(btn.dataset.mpProv);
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
        if (selectedProvider === 'codex') {
          localStorage.setItem('ccode.codex.effort', nextTier);
          updateModelBadge();
          renderModelPop();
          window.ccodeNotifyModelSwitch?.({ kind: 'tier', provider: selectedProvider, model: getModel?.(), tier: codexEffortLabel(nextTier) });
          return;
        }
        if (selectedProvider === 'claude') {
          localStorage.setItem('ccode.claude.effort', nextTier);
          updateModelBadge();
          renderModelPop();
          window.ccodeNotifyModelSwitch?.({ kind: 'tier', provider: selectedProvider, model: getModel?.(), tier: typeof claudeEffortLabel === 'function' ? claudeEffortLabel(nextTier) : nextTier });
          return;
        }
        window.ccodeModelTier = nextTier;
        try { localStorage.setItem('ccode.model_tier', nextTier); } catch {}
        if (typeof deepThink !== 'undefined') {
          deepThink = nextTier === 'High';
          try { localStorage.setItem('ccode.deepthink', deepThink ? '1' : '0'); } catch {}
          if (typeof applyDeepThink === 'function') applyDeepThink();
        }
        if (typeof updateModelBadge === 'function') updateModelBadge();
        renderModelPop();
        window.ccodeNotifyModelSwitch?.({ kind: 'tier', provider: selectedProvider, model: getModel?.(), tier: nextTier });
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
      if (typeof openSettings === 'function') openSettings(['ollama','codex','antigravity','claude'].includes(selectedProvider) ? 'modelSelect' : 'modelCustom');
    });
    pop.querySelector('#mpRefreshModels')?.addEventListener('click', async ev => {
      ev.stopPropagation();
      const btn = ev.currentTarget;
      btn.disabled = true;
      try {
        await fetchLiveProviderModels(selectedProvider, { force: true });
        renderModelPop();
      } finally {
        btn.disabled = false;
      }
    });
  }

  window.ccodeSyncCodexPicker = () => {
    const pop = document.getElementById('modelPop');
    if (pop && !pop.hidden && ['codex','antigravity','claude'].includes(selectedProvider)) renderModelPop();
  };
  window.ccodeToggleModelPop = function(ev) {
    ev?.stopPropagation();
    const pop = ensureModelPop();
    if (!pop) return;
    if (!pop.hidden) { pop.hidden = true; return; }
    if (typeof hideTargetPop === 'function') hideTargetPop();
    if (typeof hideSlashMenu === 'function') hideSlashMenu();
    renderModelPop();
    pop.hidden = false;
    fetchLiveProviderModels(selectedProvider);
  };

  function setupFooterLayout() {
    // Preserve our unified Fluent composer & topbar layout; only hydrate the model badge.
    if (typeof updateModelBadge === 'function') updateModelBadge();
  }

  document.addEventListener('mousedown', ev => {
    const pop = document.getElementById('modelPop');
    if (!pop || pop.hidden) return;
    if (ev.target.closest('#modelPop') || ev.target.closest('#composerModel')) return;
    pop.hidden = true;
  });

  // ─── Project File Quick-Open Fuzzy Finder (Cmd/Ctrl+P) & Goto-Line (Cmd/Ctrl+G) ───
  let fqoOverlay = null;
  let fqoItems = [];
  let fqoIndex = 0;
  let fqoSeq = 0;
  let fqoTimer = 0;

  function ensureQuickOpen() {
    if (fqoOverlay) return fqoOverlay;
    const ov = document.createElement('div');
    ov.id = 'fileQuickOpen';
    ov.className = 'fqo-overlay';
    ov.hidden = true;
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-modal', 'true');
    const zhLoc = typeof lang === 'undefined' || lang === 'zh';
    ov.innerHTML =
      '<div class="fqo-dialog">' +
        '<div class="fqo-head">' +
          '<span aria-hidden="true">⌕</span>' +
          '<input type="text" class="fqo-input" id="fqoInput" autocomplete="off" spellcheck="false" placeholder="' + (zhLoc ? '输入文件名快速打开或引用项目文件…' : 'Type a filename to open or cite…') + '">' +
        '</div>' +
        '<div class="fqo-list" id="fqoList" role="listbox"></div>' +
        '<div class="fqo-foot">' +
          '<span><kbd>↑</kbd><kbd>↓</kbd> ' + (zhLoc ? '选择' : 'Move') + '</span>' +
          '<span><kbd>Enter</kbd> ' + (zhLoc ? '在代码查看器打开' : 'Open file') + '</span>' +
          '<span><kbd>Shift+Enter</kbd> ' + (zhLoc ? '插入 @ 引用到对话' : 'Cite @ in chat') + '</span>' +
          '<span><kbd>Esc</kbd> ' + (zhLoc ? '关闭' : 'Close') + '</span>' +
        '</div>' +
      '</div>';
    ov.addEventListener('click', ev => { if (ev.target === ov) closeQuickOpen(); });
    const input = ov.querySelector('#fqoInput');
    const list = ov.querySelector('#fqoList');
    const selectRow = idx => {
      if (!fqoItems.length) return;
      fqoIndex = (idx + fqoItems.length) % fqoItems.length;
      list.querySelectorAll('.fqo-item').forEach((el, i) => {
        const on = i === fqoIndex;
        el.classList.toggle('on', on);
        el.setAttribute('aria-selected', String(on));
        if (on) el.scrollIntoView({ block: 'nearest' });
      });
    };
    const triggerItem = (item, citeOnly) => {
      if (!item) return;
      const rel = typeof item === 'string' ? item : String(item.path || item.name || '');
      if (!rel) return;
      closeQuickOpen();
      if (citeOnly) {
        const inp = document.getElementById('userInput');
        if (inp) {
          const cur = inp.value || '';
          const sep = cur && !/\s$/.test(cur) ? ' ' : '';
          inp.value = cur + sep + '@' + rel + ' ';
          inp.focus();
          if (typeof autosizeComposer === 'function') autosizeComposer();
          if (typeof updateComposerStatus === 'function') updateComposerStatus();
          if (typeof toast === 'function') toast((lang === 'zh' ? '已引用 @' : 'Cited @') + rel, 'ok');
        }
      } else if (typeof window.ccodeOpenFile === 'function') {
        window.ccodeOpenFile(rel);
      }
    };
    const renderList = () => {
      const zhNow = typeof lang === 'undefined' || lang === 'zh';
      if (!fqoItems.length) {
        list.innerHTML = '<div class="fqo-empty">' + (window.ccodeFolderPath?.()
          ? (zhNow ? '没有匹配的项目文件' : 'No matching project files')
          : (zhNow ? '请先挂载一个项目文件夹' : 'Open a project folder first')) + '</div>';
        return;
      }
      list.innerHTML = fqoItems.map((item, i) => {
        const p = typeof item === 'string' ? item : String(item.path || '');
        const isRecent = typeof item === 'object' && item?.recent;
        const parts = p.split('/');
        const base = parts.pop() || p;
        const dir = parts.join('/');
        const recentPill = isRecent ? `<span class="fqo-recent">${zhNow ? '最近' : 'Recent'}</span>` : '';
        return `<button type="button" class="fqo-item${i === fqoIndex ? ' on' : ''}" role="option" aria-selected="${i === fqoIndex}" data-fqo-idx="${i}">` +
          `<span class="fqo-name">${escHtml(base)}</span>` +
          `<span class="fqo-dir">${escHtml(dir)}</span>` +
          recentPill +
        `</button>`;
      }).join('');
      list.querySelectorAll('.fqo-item').forEach(btn => {
        btn.addEventListener('click', ev => triggerItem(fqoItems[Number(btn.dataset.fqoIdx)], ev.shiftKey));
      });
    };
    const queryFiles = q => {
      clearTimeout(fqoTimer);
      const seq = ++fqoSeq;
      fqoTimer = setTimeout(async () => {
        try {
          const cid = typeof conversationId === 'string' && conversationId ? conversationId : 'default';
          const r = await fetch('/api/project/files?conversation_id=' + encodeURIComponent(cid) + '&q=' + encodeURIComponent(q) + '&limit=28&include_all=true');
          if (!r.ok || seq !== fqoSeq) return;
          const data = await r.json();
          if (seq !== fqoSeq) return;
          const remote = Array.isArray(data.files) ? data.files : [];
          if (!q) {
            const seen = new Set();
            const merged = [];
            for (const rp of readRecentFiles()) {
              if (!seen.has(rp)) { seen.add(rp); merged.push({ path: rp, recent: true }); }
            }
            for (const f of remote) {
              const fp = typeof f === 'string' ? f : String(f.path || '');
              if (fp && !seen.has(fp)) { seen.add(fp); merged.push(f); }
            }
            fqoItems = merged;
          } else {
            fqoItems = remote;
          }
          fqoIndex = 0;
          renderList();
        } catch {
          fqoItems = [];
          renderList();
        }
      }, q ? 65 : 0);
    };
    input.addEventListener('input', () => queryFiles(input.value.trim()));
    input.addEventListener('keydown', ev => {
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); closeQuickOpen(); }
      else if (ev.key === 'ArrowDown') { ev.preventDefault(); selectRow(fqoIndex + 1); }
      else if (ev.key === 'ArrowUp') { ev.preventDefault(); selectRow(fqoIndex - 1); }
      else if (ev.key === 'Enter') { ev.preventDefault(); triggerItem(fqoItems[fqoIndex], ev.shiftKey); }
    });
    ov._queryFiles = queryFiles;
    document.body.appendChild(ov);
    fqoOverlay = ov;
    return ov;
  }

  function closeQuickOpen() {
    if (fqoOverlay) fqoOverlay.hidden = true;
  }

  window.ccodeOpenFileQuickOpen = function(initialQuery = '') {
    const ov = ensureQuickOpen();
    const inp = ov.querySelector('#fqoInput');
    ov.hidden = false;
    if (inp) {
      inp.value = String(initialQuery || '');
      inp.focus();
      ov._queryFiles(inp.value.trim());
    }
  };

  document.addEventListener('keydown', ev => {
    const mod = ev.metaKey || ev.ctrlKey;
    if (!mod || ev.altKey) return;
    const k = String(ev.key || '').toLowerCase();
    if (k === 'p' && !ev.shiftKey) {
      ev.preventDefault();
      window.ccodeOpenFileQuickOpen('');
      return;
    }
    if (k === 'g' && !ev.shiftKey && document.body.classList.contains('code-viewer-open')) {
      ev.preventDefault();
      const bar = document.getElementById('cvSearchBar');
      const inp = document.getElementById('cvSearchInput');
      if (bar && inp) {
        bar.hidden = false;
        inp.value = ':';
        inp.focus();
        inp.setSelectionRange(1, 1);
      }
    }
  });

  if (document.readyState !== 'complete') document.addEventListener('DOMContentLoaded', setupFooterLayout);
  else setupFooterLayout();
})();

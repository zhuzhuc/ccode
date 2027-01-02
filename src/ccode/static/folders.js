/* FolderAttachment owns preview, project selection and conversation-scoped cache. */
(() => {
  const node = (tag, text) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const button = (text, action) => {
    const element = node('button', text);
    element.type = 'button';
    element.addEventListener('click', action);
    return element;
  };
  const conversation = () => typeof conversationId === 'string' ? conversationId : null;
  const key = cid => 'ccode_folder_' + (cid || 'new');
  const cached = cid => {
    try { return localStorage.getItem(key(cid)) || null; } catch { return null; }
  };
  const cache = (cid, path) => {
    try {
      if (path) localStorage.setItem(key(cid), path);
      else localStorage.removeItem(key(cid));
    } catch {}
  };
  const revisions = new Map();
  const bump = cid => revisions.set(cid, (revisions.get(cid) || 0) + 1).get(cid);
  const mutations = new Map();
  const reads = new Map();
  function currentProject(cid) {
    const revision = revisions.get(cid) || 0;
    const existing = reads.get(cid);
    if (existing?.revision === revision) return existing.promise;
    const promise = projectRequest(cid).finally(() => {
      if (reads.get(cid)?.promise === promise) reads.delete(cid);
    });
    reads.set(cid, {revision, promise});
    return promise;
  }
  async function projectRequest(cid, path) {
    const options = path === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({conversation_id: cid, folder_path: path})
    };
    const response = await fetch('/api/project' + (path === undefined ? '?conversation_id=' + encodeURIComponent(cid) : ''), options);
    const data = await response.json();
    if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : '无法切换项目工作区');
    return data;
  }

  // Serialise per-conversation writes so a delayed cache migration cannot undo a selection.
  function commitProject(cid, path, revision) {
    const previous = mutations.get(cid) || Promise.resolve();
    const pending = previous.catch(() => {}).then(() => {
      if ((revisions.get(cid) || 0) !== revision) return null;
      return projectRequest(cid, path);
    });
    mutations.set(cid, pending);
    pending.finally(() => {
      if (mutations.get(cid) === pending) mutations.delete(cid);
    }).catch(() => {});
    return pending;
  }

  async function isolateProject(cid) {
    const response = await fetch('/api/project/isolate', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({conversation_id: cid})});
    const data = await response.json();
    if (!response.ok) throw Error(data.detail || '创建失败');
    return data;
  }

  const contextBadge = document.getElementById('conversationProject');
  const leave = document.getElementById('leaveWorkspace');
  const english = () => typeof lang !== 'undefined' && lang === 'en';
  let contextEpoch = 0;
  let contextConversation;
  let contextPath;
  async function refreshContext(cid = conversation()) {
    const epoch = ++contextEpoch;
    const fallback = cached(cid);
    if (!contextBadge) return;
    if (contextConversation !== cid || contextPath !== fallback) {
      contextConversation = cid;
      contextPath = fallback;
      contextBadge.hidden = !fallback;
      contextBadge.textContent = fallback || '';
      contextBadge.title = fallback || '';
    }
    if (!fallback) return;
    try {
      const data = await currentProject(cid || 'new');
      if (epoch !== contextEpoch || cid !== conversation()) return;
      const project = data.isolation?.source || data.root;
      const name = project.split(/[\\/]/).filter(Boolean).at(-1) || project;
      contextBadge.textContent = [name, data.branch].filter(Boolean).join(' · ');
      contextBadge.title = data.root;
      contextBadge.hidden = false;
    } catch { /* The selected path remains visible while offline. */ }
  }

  const newTask = node('dialog');
  newTask.className = 'folder-dialog new-task-dialog';
  newTask.setAttribute('aria-labelledby', 'newTaskTitle');
  const newTitle = node('h2', '新建任务');
  newTitle.id = 'newTaskTitle';
  const newPath = node('input');
  newPath.id = 'newTaskPath';
  const pathLabel = node('label', '项目目录');
  pathLabel.htmlFor = newPath.id;
  const newStatus = node('p');
  newStatus.setAttribute('role', 'status');
  let creatingTask = false;
  let newTaskEpoch = 0;
  const createTask = async isolated => {
    if (creatingTask || isChatBusy()) return;
    if (!newPath.value.trim()) { newPath.focus(); return; }
    const original = conversation();
    const cid = 'c' + crypto.randomUUID().replaceAll('-', '');
    creatingTask = true;
    setTaskControlsDisabled(true);
    cancelTask.disabled = true;
    newStatus.textContent = isolated ? '正在创建隔离工作区…' : '正在选择项目目录…';
    try {
      let selected = await projectRequest(cid, newPath.value.trim());
      if (isolated) selected = await isolateProject(cid);
      if (conversation() !== original || blockThreadChange()) throw Error('当前会话发生变化，未切换到新任务。');
      clearChatHistory();
      conversationId = cid;
      window.ccodeRememberProject(selected.folder_path, cid);
      saveChatHistory();
      newTask.close();
      closeSidebar();
      document.getElementById('userInput')?.focus();
    } catch (error) {
      newStatus.textContent = error.message;
    } finally {
      creatingTask = false;
      setTaskControlsDisabled(false);
      cancelTask.disabled = false;
    }
  };
  const directTask = button('使用当前目录', () => createTask(false));
  const isolatedTask = button('创建隔离工作区', () => createTask(true));
  const cancelTask = button('取消', () => newTask.close());
  function setTaskControlsDisabled(disabled) {
    newPath.disabled = directTask.disabled = isolatedTask.disabled = disabled;
  }
  const taskActions = node('div'); taskActions.className = 'folder-actions';
  taskActions.append(directTask, isolatedTask, cancelTask);
  newTask.append(newTitle, pathLabel, newPath, taskActions, newStatus);
  newTask.addEventListener('cancel', event => { if (creatingTask) event.preventDefault(); });
  window.ccodeOpenNewTask = async () => {
    if (newTask.open || blockThreadChange()) return;
    const epoch = ++newTaskEpoch;
    const cid = conversation();
    newPath.value = cached(cid) || '';
    newStatus.textContent = '正在读取当前目录…';
    setTaskControlsDisabled(true);
    newTask.showModal();
    try {
      const data = await projectRequest(cid || 'new');
      if (!newTask.open || epoch !== newTaskEpoch) return;
      newPath.value = data.root;
      newStatus.textContent = 'Git 仓库将创建隔离 worktree；非 Git 目录将自动创建隔离快照副本。';
    } catch (error) {
      if (newTask.open && epoch === newTaskEpoch) newStatus.textContent = error.message;
    } finally {
      if (newTask.open && epoch === newTaskEpoch) {
        setTaskControlsDisabled(false);
        directTask.focus();
      }
    }
  };

  const dialog = node('dialog');
  dialog.className = 'folder-dialog';
  dialog.setAttribute('aria-label', '读取文件夹');
  const path = node('input');
  const isWin = Boolean(document.documentElement?.classList?.contains('win-client')) || (typeof navigator !== 'undefined' && /Win/i.test(navigator.platform || ''));
  path.placeholder = isWin ? '本地文件夹路径，例如 C:\\Users\\你的用户名\\Desktop\\项目' : '本地文件夹路径，例如 ~/Desktop/项目';
  path.setAttribute('aria-label', '文件夹路径');
  const status = node('p');
  status.setAttribute('role', 'status');
  const tree = node('pre'); tree.className = 'folder-tree';
  const preview = node('pre'); preview.className = 'folder-preview';
  let current = null;
  let loading = false;
  let readGeneration = 0;
  let observedConversation;

  const launch = button('文件夹', () => {
    if (isChatBusy()) { toast(busyMessage(), 'inf'); return; }
    if (window.ccodeNative?.chooseFolder) {
      window.ccodeNative.chooseFolder();
    } else if (window.webkit?.messageHandlers?.chooseFolder) {
      window.webkit.messageHandlers.chooseFolder.postMessage('choose');
    } else {
      show(cached(conversation()) || '');
      loadRecentProjects();
      path.focus();
    }
  });
  launch.id = 'attachFolderBtn'; launch.className = 'composer-ext';
  launch.title = '选择整个文件夹（包含子目录）';
  launch.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg><span>文件夹</span>';
  (document.getElementById('composerMode') || document.getElementById('composerModel')).after(launch);
  const badge = button('', () => { show(cached(conversation()) || ''); loadRecentProjects(); });
  badge.className = 'folder-badge'; badge.hidden = true;
  launch.after(badge);

  function invalidatePreview() {
    current = null;
    mergePreview = null;
    if (typeof isolationDiff !== 'undefined') { isolationDiff.hidden = true; applyMerge.hidden = true; mergeNext.hidden = true; downloadPatch.hidden = true; }
    attach.disabled = true;
    next.hidden = true;
    readGeneration++;
  }
  const recentBox = node('div');
  recentBox.className = 'folder-recent';
  recentBox.hidden = true;
  async function loadRecentProjects() {
    try {
      const resp = await fetch('/api/projects/recent?limit=10');
      if (!resp || !resp.ok) return;
      const data = await resp.json();
      const list = Array.isArray(data?.projects) ? data.projects.filter(p => p && p.exists !== false) : [];
      if (!list.length) { recentBox.hidden = true; return; }
      recentBox.hidden = false;
      if (typeof recentBox.replaceChildren === 'function') recentBox.replaceChildren();
      else recentBox.children = [];
      const title = node('div', english() ? 'Recent projects' : '最近打开的项目');
      title.className = 'folder-recent-title';
      recentBox.append(title);
      const wrap = node('div');
      wrap.className = 'folder-recent-list';
      for (const proj of list) {
        const label = (proj.name || proj.root) + (Array.isArray(proj.open_tabs) && proj.open_tabs.length ? ` (${proj.open_tabs.length})` : '');
        const itemBtn = button(label, async () => {
          try { await selectProject(proj.root); }
          catch (err) { status.textContent = err.message; }
        });
        itemBtn.className = 'folder-recent-item';
        itemBtn.title = proj.root;
        wrap.append(itemBtn);
      }
      recentBox.append(wrap);
    } catch {}
  }

  function show(value) {
    if (path.value !== value || current?.cid !== conversation()) invalidatePreview();
    path.value = value;
    if (!dialog.open) dialog.showModal();
  }
  async function read(offset = 0) {
    if (loading) return;
    const cid = ensureConversationId();
    refresh(); // Observe a newly created id before this preview starts.
    const generation = ++readGeneration;
    loading = true;
    attach.disabled = true;
    status.textContent = '正在递归读取…';
    try {
      const response = await fetch('/api/folders/read', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({path: path.value, session_id: cid, offset})
      });
      const data = await response.json();
      if (generation !== readGeneration || cid !== conversation()) return;
      if (!response.ok) throw Error(data.detail || '读取失败');
      current = {...data, cid};
      path.value = data.path;
      tree.textContent = data.entries.map(entry => (entry.kind === 'directory' ? '▸ ' : '  ') + entry.path + (entry.kind === 'file' && entry.size ? '  ≈' + Math.ceil(entry.size / 3).toLocaleString() + ' tokens' : '')).join('\n');
      tree.setAttribute('data-heading', english() ? 'Project files' : '项目文件');
      preview.setAttribute('data-heading', english() ? 'Content preview' : '内容预览');
      preview.textContent = data.output;
      status.textContent = `${data.file_count} 个文本文件 · ${data.skipped.length} 项跳过${data.limited ? ' · 达到扫描上限，请选择更小的子目录' : ''}`;
      next.hidden = data.next_offset === null;
      attach.disabled = false;
    } catch (error) {
      if (generation === readGeneration && cid === conversation()) {
        current = null; attach.disabled = true; next.hidden = true;
        status.textContent = error.message;
      }
    } finally {
      loading = false;
    }
  }
  async function selectProject(selectedPath) {
    const cid = ensureConversationId();
    const revision = bump(cid);
    const data = await commitProject(cid, selectedPath, revision);
    if (!data || revisions.get(cid) !== revision) return;
    cache(cid, selectedPath === null ? null : (data.folder_path || data.root || selectedPath));
    refreshBadge();
    if (cid === conversation()) {
      if (dialog.open) dialog.close();
      window.ccodeProjectChanged?.();
      if (!selectedPath) {
        invalidatePreview();
        path.value = tree.textContent = preview.textContent = status.textContent = '';
        if (typeof updateTermCwd === 'function') updateTermCwd(data.root, null);
        toast(english() ? 'Left workspace. Conversation retained.' : '已退出工作区，对话已保留', 'ok');
      }
      if (selectedPath) toast('已选择项目；后续读取、编写文件和运行命令将在此工作区进行', 'ok');
    }
  }
  const next = button('读取下一页', () => read(current?.next_offset || 0)); next.hidden = true;
  const attach = button('设为项目工作区', async () => {
    if (!current || current.cid !== conversation()) return;
    attach.disabled = true;
    try { await selectProject(current.path); }
    catch (error) { status.textContent = error.message; }
    finally { attach.disabled = !current || current.cid !== conversation(); }
  });
  attach.className = 'folder-attach';
  attach.disabled = true;
  async function leaveWorkspace() {
    if (remove.disabled || !cached(conversation())) return;
    if (isChatBusy()) { toast(busyMessage(), 'inf'); return; }
    const cid = conversation();
    remove.disabled = true;
    if (leave) leave.disabled = true;
    try { await selectProject(null); }
    catch (error) {
      if (cid !== conversation()) return;
      if (dialog.open) status.textContent = error.message;
      else toast(error.message, 'err');
    } finally {
      remove.disabled = false;
      if (leave) leave.disabled = false;
    }
  }
  const remove = button('退出工作区', leaveWorkspace);
  leave?.addEventListener('click', leaveWorkspace);
  const header = node('div'); header.className = 'folder-header';
  header.append(node('h2', '读取整个文件夹'), button('关闭', () => dialog.close()));
  let mergePreview = null;
  const isolationStatus = node('p'); isolationStatus.className = 'isolation-status'; isolationStatus.setAttribute('role', 'status');
  const isolationDiff = node('pre'); isolationDiff.className = 'folder-preview'; isolationDiff.hidden = true;
  const applyMerge = button('将已预览变更合入原项目', async () => {
    if (!mergePreview || mergePreview.cid !== conversation() || mergePreview.next_offset !== null) return;
    const reviewed = mergePreview;
    if (!confirm('将隔离工作区的全部预览变更合入原项目？原项目有新修改时会拒绝合入。')) return;
    applyMerge.disabled = true;
    try {
      const response = await fetch('/api/project/isolation/apply', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({conversation_id: reviewed.cid, root: reviewed.root, expected_sha256: reviewed.sha256})});
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || '合入失败');
      cache(reviewed.cid, data.folder_path); bump(reviewed.cid); refreshBadge();
      if (reviewed.cid !== conversation()) return;
      mergePreview = null; isolationDiff.hidden = true; applyMerge.hidden = true; mergeNext.hidden = true; downloadPatch.hidden = true;
      isolationStatus.textContent = '已合入并切回原项目；隔离目录保留供检查。';
    } catch (error) { isolationStatus.textContent = error.message; }
    finally { applyMerge.disabled = false; }
  });
  applyMerge.hidden = true;
  const isolate = button('创建隔离工作区', async () => {
    const cid = ensureConversationId();
    if (isChatBusy()) return;
    isolate.disabled = true;
    try {
      if (current?.cid === cid && current.path !== cached(cid)) {
        const revision = bump(cid);
        const selected = await commitProject(cid, current.path, revision);
        if (!selected) return;
        cache(cid, selected.folder_path);
      }
      const data = await isolateProject(cid);
      cache(cid, data.folder_path); bump(cid); refreshBadge();
      if (conversation() === cid) {
        path.value = data.folder_path; invalidatePreview();
        isolationStatus.textContent = '已切换到隔离工作区；原项目：' + data.isolation.source;
      }
    } catch (error) { isolationStatus.textContent = error.message; }
    finally { isolate.disabled = false; }
  });
  const downloadPatch = node('a', '下载完整补丁');
  downloadPatch.hidden = true; downloadPatch.download = 'ccode-workspace.patch';
  const mergeNext = button('查看下一页变更', async () => {
    const reviewed = mergePreview;
    if (!reviewed || reviewed.cid !== conversation() || reviewed.next_offset === null) return;
    mergeNext.disabled = true;
    try {
      const query = new URLSearchParams({conversation_id: reviewed.cid, root: reviewed.root,
        sha256: reviewed.sha256, offset: reviewed.next_offset});
      const response = await fetch('/api/project/isolation/preview?' + query);
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || '分页读取失败');
      if (reviewed.cid !== conversation() || mergePreview !== reviewed) return;
      showMergePage(data, reviewed.cid);
    } catch (error) { isolationStatus.textContent = error.message; }
    finally { mergeNext.disabled = false; }
  });
  mergeNext.hidden = true;
  function showMergePage(data, cid) {
    mergePreview = {...data, cid};
    isolationDiff.textContent = data.diff || '没有变更'; isolationDiff.scrollTop = 0; isolationDiff.hidden = false;
    applyMerge.hidden = !data.bytes;
    applyMerge.disabled = data.next_offset !== null;
    mergeNext.hidden = data.next_offset === null;
    downloadPatch.hidden = !data.bytes;
    downloadPatch.href = '/api/project/isolation/download?' + new URLSearchParams({conversation_id: cid, root: data.root, sha256: data.sha256});
    const read = data.next_offset ?? data.bytes;
    isolationStatus.textContent = `已展示至 ${read} / ${data.bytes} 字节 · 合入目标：${data.source}` +
      (data.next_offset !== null ? ' · 请继续审阅下一页' : ' · 已展示全部分页');
  }
  const previewMerge = button('预览隔离工作区变更', async () => {
    const cid = conversation(); if (!cid || isChatBusy()) return;
    previewMerge.disabled = true;
    const revision = revisions.get(cid) || 0;
    try {
      const response = await fetch('/api/project/isolation/preview?conversation_id=' + encodeURIComponent(cid));
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || '预览失败');
      if (cid !== conversation() || revision !== (revisions.get(cid) || 0)) return;
      showMergePage(data, cid);
    } catch (error) { isolationStatus.textContent = error.message; }
    finally { previewMerge.disabled = false; }
  });
  const actions = node('div'); actions.className = 'folder-actions';
  actions.append(button('读取目录', () => read()), next, attach, remove, isolate, previewMerge, applyMerge, mergeNext, downloadPatch);
  path.addEventListener('input', invalidatePreview);
  path.addEventListener('keydown', event => {
    if (event.key === 'Enter') { event.preventDefault(); read(); }
  });
  dialog.append(header, node('p', '递归读取文本文件。依赖目录、二进制、大文件和敏感配置会列为跳过项；较长内容分多页读取。'), path, actions, recentBox, status, isolationStatus, tree, preview, isolationDiff);
  document.body.append(dialog, newTask);

  function refreshBadge() {
    const value = cached(conversation());
    badge.hidden = !value;
    remove.hidden = !value;
    if (leave) {
      leave.hidden = !value;
      leave.textContent = remove.textContent = english() ? 'Leave workspace' : '退出工作区';
      leave.title = english() ? 'Detach this folder without deleting files' : '解除当前对话的目录绑定，保留文件和对话';
    }
    if (value) {
      const folderName = value.split(/[\\/]/).filter(Boolean).pop() || value;
      badge.innerHTML =
        '<svg class="folder-badge-ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg>' +
        '<span class="folder-badge-name">' + folderName.replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])) + '</span>' +
        '<svg class="folder-badge-caret" width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>';
    } else {
      badge.textContent = '';
    }
    badge.title = value ? (english() ? `Workspace: ${value} (click to switch or detach)` : `当前工作区：${value}（点击切换或退出）`) : '';
    const greeting = document.querySelector('#chatMessages .project-start');
    if (typeof drawGreeting === 'function' && greeting && greeting.dataset.project !== (value || '')) drawGreeting();
    if (contextConversation !== conversation() || contextPath !== value) {
      refreshContext();
      if (!greeting) window.CCodeScheme?.context();
    }
  }
  async function restoreProject(cid) {
    const revision = revisions.get(cid) || 0;
    try {
      const data = await currentProject(cid);
      if ((revisions.get(cid) || 0) !== revision) return;
      // root is the effective terminal cwd; only folder_path denotes a selection.
      const root = data.folder_path;
      if (root) cache(cid, root);
      else if (cached(cid)) {
        // Migrate old browser-only selection once when entering that conversation.
        const migrated = await commitProject(cid, cached(cid), revision);
        if (!migrated || (revisions.get(cid) || 0) !== revision) return;
        cache(cid, migrated.folder_path || migrated.root);
      }
      if (cid === conversation()) refreshBadge();
    } catch (error) {
      if (cid === conversation() && dialog.open) status.textContent = error.message;
    }
  }
  function refresh() {
    const cid = conversation();
    if (cid !== observedConversation) {
      observedConversation = cid;
      invalidatePreview();
      if (cid) restoreProject(cid);
    }
    refreshBadge();
  }
  window.ccodeFolderPath = () => cached(conversation());
  window.ccodeSyncProject = () => {
    if (conversation() !== observedConversation) refresh();
  };
  window.ccodeRememberProject = (selectedPath, cid) => { bump(cid); cache(cid, selectedPath); refreshBadge(); };
  window.ccodeAttachFolder = async value => {
    if (isChatBusy()) { toast(busyMessage(), 'inf'); return; }
    show(value);
    await read();
  };
  // Legacy conversation switching has no stable event; sync only when visible and id changes.
  setInterval(() => {
    if (typeof document !== 'undefined' && document.hidden) return;
    if (conversation() !== observedConversation) refresh();
  }, 1200);
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) refresh();
    });
  }
  refresh();
})();

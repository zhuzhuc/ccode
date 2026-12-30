/* Git SCM sidebar panel & interactive Hunk-Level Diff Review (Git + TaskStudio). */
(function setupGitScm() {
  const escHtml = s =>
    globalThis.CCodeUtils?.esc
      ? globalThis.CCodeUtils.esc(s)
      : String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const isZh = () => typeof lang === 'undefined' || lang === 'zh';

  function parseDiffHunks(diffText) {
    const raw = String(diffText || '');
    if (!raw.trim()) return [];
    const lines = raw.split(/\r?\n/);
    const files = [];
    let curFile = null;
    let curHunk = null;
    const ensureFile = (p = '') => {
      if (!curFile) curFile = { path: p, hunks: [] };
      return curFile;
    };
    for (const line of lines) {
      if (line.startsWith('diff --git ')) {
        if (curHunk && curFile) curFile.hunks.push(curHunk);
        curHunk = null;
        const m = line.match(/^diff --git a\/(.+) b\/(.+)$/);
        curFile = { path: m ? (m[2] || m[1]) : '', hunks: [] };
        files.push(curFile);
        continue;
      }
      if (!curHunk && line.startsWith('+++ ')) {
        const f = ensureFile();
        if (!files.includes(f)) files.push(f);
        const p = line.slice(4).split('\t')[0].trim().replace(/^b\//, '');
        if (p && p !== '/dev/null') f.path = p;
        continue;
      }
      const hm = line.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/);
      if (hm) {
        const f = ensureFile();
        if (!files.includes(f)) files.push(f);
        if (curHunk) f.hunks.push(curHunk);
        const idx = f.hunks.length;
        curHunk = {
          id: `${f.path}#hunk-${idx}`,
          index: idx,
          path: f.path,
          header: line,
          old_start: Number(hm[1]),
          old_lines: hm[2] !== undefined ? Number(hm[2]) : 1,
          new_start: Number(hm[3]),
          new_lines: hm[4] !== undefined ? Number(hm[4]) : 1,
          lines: [],
        };
        continue;
      }
      if (curHunk && (line.startsWith('+') || line.startsWith('-') || line.startsWith(' ') || line.startsWith('\\'))) {
        curHunk.lines.push(line);
      }
    }
    if (curHunk && curFile) curFile.hunks.push(curHunk);
    return files;
  }

  function formatShortDate(iso) {
    if (!iso) return '';
    try {
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso).slice(0, 10);
      const pad = n => String(n).padStart(2, '0');
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    } catch {
      return String(iso).slice(0, 16);
    }
  }

  function renderHunkDiff(hostEl, diffPayload, opts = {}) {
    if (!hostEl) return;
    const zh = isZh();
    const files = Array.isArray(diffPayload?.files) && diffPayload.files.length
      ? diffPayload.files
      : parseDiffHunks(typeof diffPayload === 'string' ? diffPayload : (diffPayload?.diff || ''));
    const mode = opts.mode || (diffPayload?.commit ? 'readonly' : (diffPayload?.staged ? 'staged' : 'unstaged'));
    const onHunkAction = typeof opts.onHunkAction === 'function' ? opts.onHunkAction : null;
    const onOpenFile = typeof opts.onOpenFile === 'function' ? opts.onOpenFile : null;

    const wrap = document.createElement('div');
    wrap.className = 'cv-hunk-view';

    if (opts.title) {
      const banner = document.createElement('div');
      banner.className = 'cv-hunk-banner';
      banner.innerHTML =
        `<span class="cv-hunk-banner-title">${escHtml(opts.title)}</span>` +
        (opts.subtitle ? `<span class="cv-hunk-banner-sub">${escHtml(opts.subtitle)}</span>` : '');
      wrap.appendChild(banner);
    }

    if (!files.length || !files.some(f => Array.isArray(f.hunks) && f.hunks.length)) {
      const empty = document.createElement('div');
      empty.className = 'cv-doc-empty';
      empty.textContent = zh ? '没有可显示的文本变更块。' : 'No text diff hunks to display.';
      wrap.appendChild(empty);
      hostEl.replaceChildren(wrap);
      return;
    }

    for (const file of files) {
      const fSec = document.createElement('section');
      fSec.className = 'cv-hunk-file';
      fSec.dataset.diffPath = file.path || '';

      const fHead = document.createElement('div');
      fHead.className = 'cv-hunk-file-head';
      fHead.innerHTML = `<span class="cv-hunk-file-path">${escHtml(file.path || '(diff)')}</span>`;
      if (onOpenFile && file.path) {
        const openBtn = document.createElement('button');
        openBtn.type = 'button';
        openBtn.className = 'cv-hunk-btn';
        openBtn.textContent = zh ? '打开文件' : 'Open file';
        openBtn.addEventListener('click', () => onOpenFile(file.path));
        fHead.appendChild(openBtn);
      }
      fSec.appendChild(fHead);

      if (file.binary) {
        const bin = document.createElement('div');
        bin.className = 'cv-hunk-empty';
        bin.textContent = zh ? '二进制文件变更' : 'Binary file changed';
        fSec.appendChild(bin);
        wrap.appendChild(fSec);
        continue;
      }

      for (const hunk of (file.hunks || [])) {
        const hCard = document.createElement('div');
        hCard.className = 'cv-hunk-card';
        hCard.dataset.hunkIndex = String(hunk.index);
        hCard.dataset.hunkPath = hunk.path || file.path || '';

        const hHead = document.createElement('div');
        hHead.className = 'cv-hunk-head';
        const hTitle = document.createElement('code');
        hTitle.className = 'cv-hunk-hdr-text';
        hTitle.textContent = hunk.header || `@@ #${hunk.index + 1} @@`;
        hHead.appendChild(hTitle);

        if (onHunkAction && mode !== 'readonly') {
          const actions = document.createElement('div');
          actions.className = 'cv-hunk-actions';
          if (mode === 'staged') {
            const unstageBtn = document.createElement('button');
            unstageBtn.type = 'button';
            unstageBtn.className = 'cv-hunk-btn is-reject';
            unstageBtn.dataset.hunkAction = 'unstage';
            unstageBtn.textContent = zh ? '取消暂存此块' : 'Unstage Hunk';
            unstageBtn.addEventListener('click', () => onHunkAction(hunk.path || file.path, hunk.index, 'unstage', unstageBtn));
            actions.appendChild(unstageBtn);
          } else {
            const acceptBtn = document.createElement('button');
            acceptBtn.type = 'button';
            acceptBtn.className = 'cv-hunk-btn is-accept';
            acceptBtn.dataset.hunkAction = 'accept';
            acceptBtn.textContent = zh ? '接受此块' : 'Accept Hunk';
            acceptBtn.addEventListener('click', () => onHunkAction(hunk.path || file.path, hunk.index, 'accept', acceptBtn));

            const rejectBtn = document.createElement('button');
            rejectBtn.type = 'button';
            rejectBtn.className = 'cv-hunk-btn is-reject';
            rejectBtn.dataset.hunkAction = 'reject';
            rejectBtn.textContent = zh ? '拒绝此块' : 'Reject Hunk';
            rejectBtn.addEventListener('click', () => onHunkAction(hunk.path || file.path, hunk.index, 'reject', rejectBtn));

            actions.append(acceptBtn, rejectBtn);
          }
          hHead.appendChild(actions);
        }
        hCard.appendChild(hHead);

        const body = document.createElement('div');
        body.className = 'cv-hunk-lines';
        let oldLn = Number(hunk.old_start || 1);
        let newLn = Number(hunk.new_start || 1);
        let html = '';
        for (const rawLine of (hunk.lines || [])) {
          let cls = 'is-ctx';
          let oStr = '';
          let nStr = '';
          if (rawLine.startsWith('+')) {
            cls = 'is-diff-add';
            nStr = String(newLn++);
          } else if (rawLine.startsWith('-')) {
            cls = 'is-diff-del';
            oStr = String(oldLn++);
          } else if (rawLine.startsWith('\\')) {
            cls = 'is-diff-meta';
          } else {
            oStr = String(oldLn++);
            nStr = String(newLn++);
          }
          html +=
            `<div class="cv-hunk-line ${cls}">` +
              `<span class="cv-hunk-ln">${oStr}</span>` +
              `<span class="cv-hunk-ln">${nStr}</span>` +
              `<span class="cv-hunk-code">${escHtml(rawLine) || ' '}</span>` +
            `</div>`;
        }
        body.innerHTML = html;
        hCard.appendChild(body);
        fSec.appendChild(hCard);
      }
      wrap.appendChild(fSec);
    }

    hostEl.replaceChildren(wrap);
  }

  function createPanel(container, opts = {}) {
    const getCid = () => (typeof opts.getConversationId === 'function' ? opts.getConversationId() : (typeof conversationId === 'string' ? conversationId : 'default')) || 'default';
    const showDiff = typeof opts.showDiff === 'function' ? opts.showDiff : null;
    const openFile = typeof opts.openFile === 'function' ? opts.openFile : null;

    let subTab = 'changes'; // changes | history
    let statusData = null;
    let logData = null;
    let activeDiffSpec = null; // { path, staged, commit }
    let loading = false;

    const render = () => {
      const zh = isZh();
      if (!container) return;
      if (loading && !statusData) {
        container.innerHTML = `<div class="cvt-empty">${zh ? '正在读取 Git 状态…' : 'Loading Git status…'}</div>`;
        return;
      }
      if (statusData && statusData.is_repo === false) {
        container.innerHTML =
          `<div class="git-empty-card">` +
            `<div class="git-empty-title">${zh ? '当前项目未初始化 Git 仓库' : 'Not a Git repository'}</div>` +
            `<div class="git-empty-sub">${zh ? '普通目录仍支持任务隔离快照、历史版本回滚与全文搜索。' : 'Snapshot isolation, file history rollback, and full-text search remain available.'}</div>` +
          `</div>`;
        return;
      }

      const branch = statusData?.branch || 'HEAD';
      const ahead = Number(statusData?.ahead || 0);
      const behind = Number(statusData?.behind || 0);
      const staged = Array.isArray(statusData?.staged) ? statusData.staged : [];
      const unstaged = Array.isArray(statusData?.unstaged) ? statusData.unstaged : [];
      const untracked = Array.isArray(statusData?.untracked) ? statusData.untracked : [];
      const totalChanges = staged.length + unstaged.length + untracked.length;

      container.innerHTML =
        `<div class="git-head">` +
          `<div class="git-branch-wrap">` +
            `<span class="git-branch-badge" title="${escHtml(branch)}">⎇ ${escHtml(branch)}</span>` +
            (ahead ? `<span class="git-sync-pill">↑${ahead}</span>` : '') +
            (behind ? `<span class="git-sync-pill">↓${behind}</span>` : '') +
          `</div>` +
          `<button type="button" class="cvt-act" data-git-refresh title="${zh ? '刷新 Git 状态' : 'Refresh Git'}">↻</button>` +
        `</div>` +
        `<div class="git-subtabs" role="tablist">` +
          `<button type="button" class="git-subtab${subTab === 'changes' ? ' is-on' : ''}" data-git-tab="changes">${zh ? '变更' : 'Changes'} (${totalChanges})</button>` +
          `<button type="button" class="git-subtab${subTab === 'history' ? ' is-on' : ''}" data-git-tab="history">${zh ? '提交历史' : 'History'}</button>` +
        `</div>` +
        `<div class="git-body"></div>`;

      container.querySelector('[data-git-refresh]')?.addEventListener('click', () => refresh());
      container.querySelectorAll('[data-git-tab]').forEach(btn => {
        btn.addEventListener('click', () => {
          subTab = btn.dataset.gitTab || 'changes';
          if (subTab === 'history' && !logData) loadLog();
          else render();
        });
      });

      const body = container.querySelector('.git-body');
      if (!body) return;

      if (subTab === 'history') {
        const commits = Array.isArray(logData?.commits) ? logData.commits : [];
        if (!commits.length) {
          body.innerHTML = `<div class="cvt-empty">${zh ? '暂无提交记录' : 'No commits yet'}</div>`;
          return;
        }
        const frag = document.createDocumentFragment();
        for (const c of commits) {
          const item = document.createElement('button');
          item.type = 'button';
          item.className = 'git-commit-row' + (activeDiffSpec?.commit === c.hash ? ' is-active' : '');
          item.innerHTML =
            `<div class="git-commit-top"><code class="git-hash">${escHtml(c.short_hash)}</code><span class="git-commit-date">${escHtml(formatShortDate(c.date))}</span></div>` +
            `<div class="git-commit-subj">${escHtml(c.subject)}</div>` +
            `<div class="git-commit-meta">${escHtml(c.author)} · ${c.files_changed} ${zh ? '个文件' : 'files'} (+${c.insertions}/-${c.deletions})</div>`;
          item.addEventListener('click', () => openDiff({ commit: c.hash, title: `${c.short_hash} · ${c.subject}`, subtitle: `${c.author} · ${formatShortDate(c.date)}` }));
          frag.appendChild(item);
        }
        body.replaceChildren(frag);
        return;
      }

      if (!totalChanges) {
        body.innerHTML = `<div class="cvt-empty">${zh ? '工作区干净，暂无未提交变更' : 'Working tree clean'}</div>`;
        return;
      }

      const renderSection = (title, items, kind) => {
        if (!items.length) return;
        const sec = document.createElement('div');
        sec.className = 'git-sec';
        sec.innerHTML = `<div class="git-sec-title">${escHtml(title)} <span>${items.length}</span></div>`;
        for (const item of items) {
          const row = document.createElement('div');
          const isAct = activeDiffSpec && !activeDiffSpec.commit && activeDiffSpec.path === item.path && !!activeDiffSpec.staged === (kind === 'staged');
          row.className = 'git-file-row' + (isAct ? ' is-active' : '');
          const name = item.path.split('/').pop() || item.path;
          const dir = item.path.includes('/') ? item.path.slice(0, item.path.lastIndexOf('/')) : '';
          row.innerHTML =
            `<button type="button" class="git-file-main" title="${escHtml(item.path)}">` +
              `<span class="git-st-badge is-${kind}">${escHtml(item.status === '??' ? 'U' : item.status)}</span>` +
              `<span class="git-file-label"><span class="git-file-name">${escHtml(name)}</span>` +
              (dir ? `<span class="git-file-dir">${escHtml(dir)}</span>` : '') + `</span>` +
            `</button>` +
            `<div class="git-file-acts">` +
              (kind === 'staged'
                ? `<button type="button" class="git-mini-btn" data-act="unstage" title="${zh ? '取消暂存' : 'Unstage'}">−</button>`
                : `<button type="button" class="git-mini-btn" data-act="stage" title="${zh ? '暂存全部变更' : 'Stage file'}">+</button>` +
                  `<button type="button" class="git-mini-btn is-danger" data-act="discard" title="${zh ? '放弃修改' : 'Discard changes'}">↺</button>`) +
            `</div>`;
          row.querySelector('.git-file-main')?.addEventListener('click', () => {
            openDiff({ path: item.path, staged: kind === 'staged', title: item.path, subtitle: kind === 'staged' ? (zh ? '已暂存 Diff（支持按块取消暂存）' : 'Staged diff') : (zh ? '工作区 Diff（支持逐块接受/拒绝）' : 'Working tree diff') });
          });
          row.querySelector('[data-act="stage"]')?.addEventListener('click', ev => { ev.stopPropagation(); runFileOp('stage', [item.path]); });
          row.querySelector('[data-act="unstage"]')?.addEventListener('click', ev => { ev.stopPropagation(); runFileOp('unstage', [item.path]); });
          row.querySelector('[data-act="discard"]')?.addEventListener('click', ev => {
            ev.stopPropagation();
            if (!confirm(zh ? `确定放弃 ${item.path} 的本地修改吗？（系统会自动创建回滚备份）` : `Discard local changes to ${item.path}?`)) return;
            runFileOp('discard', [item.path]);
          });
          sec.appendChild(row);
        }
        body.appendChild(sec);
      };

      renderSection(zh ? '已暂存变更' : 'Staged Changes', staged, 'staged');
      renderSection(zh ? '工作区变更' : 'Changes', unstaged, 'unstaged');
      renderSection(zh ? '未跟踪文件' : 'Untracked', untracked, 'untracked');
    };

    async function runFileOp(op, paths) {
      try {
        const res = await fetch('/api/git/' + op, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ conversation_id: getCid(), paths }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || ('HTTP ' + res.status));
        statusData = data.status || statusData;
        render();
        if (activeDiffSpec && !activeDiffSpec.commit && paths.includes(activeDiffSpec.path)) {
          await openDiff(activeDiffSpec);
        }
      } catch (err) {
        if (typeof toast === 'function') toast((isZh() ? 'Git 操作失败：' : 'Git error: ') + (err?.message || ''), 'err');
      }
    }

    async function handleHunkAction(relPath, hunkIndex, action, btnEl) {
      if (btnEl) btnEl.disabled = true;
      try {
        const res = await fetch('/api/git/hunk', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            conversation_id: getCid(),
            path: relPath,
            hunk_index: hunkIndex,
            action,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || ('HTTP ' + res.status));
        statusData = data.status || statusData;
        render();
        if (showDiff && data.diff) {
          showDiff(data.diff, {
            title: activeDiffSpec?.title || relPath,
            subtitle: activeDiffSpec?.subtitle || '',
            mode: activeDiffSpec?.staged ? 'staged' : 'unstaged',
            onHunkAction: handleHunkAction,
            onOpenFile: openFile,
          });
        }
        if (typeof toast === 'function') {
          const zh = isZh();
          const msg = action === 'accept' || action === 'stage'
            ? (zh ? '已接受（暂存）该变更块' : 'Accepted (staged) hunk')
            : action === 'unstage'
              ? (zh ? '已取消暂存该变更块' : 'Unstaged hunk')
              : (zh ? '已拒绝并还原该变更块' : 'Rejected hunk');
          toast(msg, 'ok');
        }
      } catch (err) {
        if (typeof toast === 'function') toast((isZh() ? '分块操作失败：' : 'Hunk error: ') + (err?.message || ''), 'err');
      } finally {
        if (btnEl) btnEl.disabled = false;
      }
    }

    async function openDiff(spec) {
      activeDiffSpec = spec;
      render();
      const q = new URLSearchParams({ conversation_id: getCid() });
      if (spec.path) q.set('path', spec.path);
      if (spec.staged) q.set('staged', 'true');
      if (spec.commit) q.set('commit', spec.commit);
      try {
        const res = await fetch('/api/git/diff?' + q.toString());
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || ('HTTP ' + res.status));
        if (showDiff) {
          showDiff(data, {
            title: spec.title || spec.path || spec.commit || 'Diff',
            subtitle: spec.subtitle || '',
            mode: spec.commit ? 'readonly' : (spec.staged ? 'staged' : 'unstaged'),
            onHunkAction: spec.commit ? null : handleHunkAction,
            onOpenFile: openFile,
          });
        }
      } catch (err) {
        if (typeof toast === 'function') toast((isZh() ? '无法加载 Diff：' : 'Diff error: ') + (err?.message || ''), 'err');
      }
    }

    async function loadLog() {
      try {
        const q = new URLSearchParams({ conversation_id: getCid(), limit: '30' });
        const res = await fetch('/api/git/log?' + q.toString());
        if (res.ok) logData = await res.json();
      } catch {}
      render();
    }

    async function refresh() {
      loading = true;
      render();
      try {
        const q = new URLSearchParams({ conversation_id: getCid() });
        const res = await fetch('/api/git/status?' + q.toString());
        if (res.ok) statusData = await res.json();
        if (subTab === 'history') await loadLog();
      } catch {
        statusData = { is_repo: false };
      } finally {
        loading = false;
        render();
      }
    }

    return { refresh, openDiff, render };
  }

  globalThis.CcodeGitScm = {
    parseDiffHunks,
    renderHunkDiff,
    createPanel,
  };
})();

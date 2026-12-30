"""Workspace v2.6 IDE endpoints: full-text search, local Office edit/search/filter, Git SCM, file history/rollback, and recent projects."""
from __future__ import annotations

import asyncio
import base64
import difflib
import hashlib
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ccode import git_scm, office
from ccode.configuration import replace_file_atomic
from ccode.project_files import fulltext_search_project, fulltext_search_projects


class LocalPdfCopyRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=128)
    path: str = Field(min_length=1, max_length=4096)
    page: int = Field(ge=0)
    action: Literal['highlight', 'note', 'rotate', 'extract', 'delete']
    text: str = Field(default='', max_length=1500)


class LocalReplaceCopyRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=128)
    path: str = Field(min_length=1, max_length=4096)
    original: str = Field(min_length=1, max_length=1000)
    replacement: str = Field(max_length=1500)


class LocalChartCopyRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=128)
    path: str = Field(min_length=1, max_length=4096)
    sheet: str = Field(min_length=1, max_length=255)
    title: str = Field(min_length=1, max_length=120)
    region: str = Field(default='A1:B2', pattern=r'^[a-zA-Z]{1,3}[1-9][0-9]{0,6}:[a-zA-Z]{1,3}[1-9][0-9]{0,6}$')
    kind: Literal['bar', 'line', 'pie'] = 'bar'
    index: int | None = Field(default=None, ge=0)


class GitPathsRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=128)
    paths: list[str] = Field(min_length=1, max_length=500)


class GitHunkRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=128)
    path: str = Field(min_length=1, max_length=1024)
    hunk_index: int = Field(ge=0)
    action: Literal['accept', 'stage', 'unstage', 'reject', 'discard']


class FileRollbackRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=128)
    path: str = Field(min_length=1, max_length=4096)
    version_id: str | None = Field(default=None, max_length=256)
    backup_id: str | None = Field(default=None, max_length=128)
    task_id: str | None = Field(default=None, max_length=128)
    seq: int | None = Field(default=None, ge=1)
    side: Literal['before', 'after'] = 'before'


class RecentProjectStateRequest(BaseModel):
    conversation_id: str | None = Field(default=None, max_length=128)
    root: str | None = Field(default=None, max_length=4096)
    open_tabs: list[str] | None = Field(default=None, max_length=40)
    expanded_dirs: list[str] | None = Field(default=None, max_length=200)


def _unique_copy_path(target: Path, suffix_tag: str, ext: str | None = None) -> Path:
    final_ext = ext if ext is not None else target.suffix
    stem = target.stem[:140]
    cand = target.parent / f'{stem}{suffix_tag}{final_ext}'
    counter = 2
    while cand.exists():
        cand = target.parent / f'{stem}{suffix_tag}-{counter}{final_ext}'
        counter += 1
        if counter > 1000:
            raise HTTPException(409, '副本文件过多，请先清理旧副本。')
    return cand


def _atomic_write_bytes(dst: Path, data: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.ccode-copy-', dir=dst.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        replace_file_atomic(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _paths_equal(a: Path, b: Path) -> bool:
    sa = str(a.expanduser().resolve(strict=False))
    sb = str(b.expanduser().resolve(strict=False))
    return sa.lower() == sb.lower() if os.name == 'nt' else sa == sb


def router(
    *,
    resolve_project,
    project_store,
    sandbox,
    studio,
    office_file,
    resolve_local_artifact_path=None,
) -> APIRouter:
    api = APIRouter()

    def _check_write_allowed(cid: str) -> None:
        if sandbox.is_fail_closed:
            raise HTTPException(403, '沙箱隔离未就绪，禁止写入文件（仅保留纯聊天）。')
        if cid and sandbox.get_mode(cid) in {'chat_only', 'read_only'}:
            raise HTTPException(403, f'当前沙箱模式（{sandbox.get_mode(cid)}）禁止写入文件。')

    def _resolve_project_file(raw_path: str, conversation_id: str | None, *, strict_project: bool = True) -> tuple[Path, Path]:
        raw = str(raw_path or '').strip()
        if not raw or '\0' in raw:
            raise HTTPException(400, '无效的文件路径')
        root = Path(resolve_project(conversation_id or 'default')).resolve()
        expanded = Path(os.path.expanduser(raw))
        target = expanded.resolve() if expanded.is_absolute() else (root / expanded).resolve()
        if target.is_symlink():
            raise HTTPException(403, '不允许通过符号链接访问文件')
        if strict_project:
            if not target.is_relative_to(root):
                raise HTTPException(403, '目标文件必须位于当前项目工作区内')
        else:
            if not target.is_relative_to(root) and not target.is_relative_to(Path.home().resolve()):
                if resolve_local_artifact_path is not None:
                    target = resolve_local_artifact_path(raw, conversation_id)
                else:
                    raise HTTPException(403, '路径超出允许范围')
        return root, target

    # ─── 1. Full-Text Search (Active Project & Multi-Project) ────────────────

    @api.get('/api/project/search')
    async def project_fulltext_search(
        q: str,
        conversation_id: str = '',
        regex: bool = False,
        case_sensitive: bool = False,
        glob: str = '',
        max_results: int = 200,
    ) -> dict[str, Any]:
        root = resolve_project(conversation_id or 'default')
        try:
            return await asyncio.to_thread(
                fulltext_search_project,
                root,
                q,
                regex=regex,
                case_sensitive=case_sensitive,
                glob=glob,
                max_results=max_results,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.get('/api/projects/search')
    async def multi_project_fulltext_search(
        q: str,
        conversation_id: str = '',
        regex: bool = False,
        case_sensitive: bool = False,
        glob: str = '',
        max_results: int = 200,
    ) -> dict[str, Any]:
        def _run() -> dict[str, Any]:
            roots: list[str] = []
            if conversation_id:
                try:
                    roots.append(resolve_project(conversation_id))
                except HTTPException:
                    pass
            for item in project_store.list_recent(limit=30):
                if item.get('exists') and item.get('root'):
                    roots.append(item['root'])
            if not roots:
                try:
                    roots.append(resolve_project('default'))
                except HTTPException:
                    pass
            return fulltext_search_projects(
                roots,
                q,
                regex=regex,
                case_sensitive=case_sensitive,
                glob=glob,
                max_results=max_results,
            )

        try:
            return await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    # ─── 2. PDF Search & Office Local/Uploaded Edit + Excel Filter ───────────

    @api.get('/api/files/{file_id}/pdf-search')
    async def uploaded_pdf_search(
        file_id: str,
        q: str,
        case_sensitive: bool = False,
        max_hits: int = 200,
    ) -> dict[str, Any]:
        info = office_file(file_id)
        return await asyncio.to_thread(
            office.search_pdf_text, info, q, case_sensitive=case_sensitive, max_hits=max_hits
        )

    @api.get('/api/files/{file_id}/excel-filter')
    async def uploaded_excel_filter(
        file_id: str,
        sheet: str | None = None,
        q: str = '',
        column: str = '',
        condition: str = 'contains',
        sort_col: str = '',
        sort_dir: str = 'asc',
        page: int = 0,
        page_size: int = 100,
    ) -> dict[str, Any]:
        info = office_file(file_id)
        return await asyncio.to_thread(
            office.filter_excel_sheet,
            info,
            sheet=sheet or None,
            query=q,
            column=column,
            condition=condition,
            sort_col=sort_col,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )

    @api.get('/api/office/local-search')
    async def local_pdf_search(
        path: str,
        q: str,
        conversation_id: str | None = None,
        case_sensitive: bool = False,
        max_hits: int = 200,
    ) -> dict[str, Any]:
        _, target = await asyncio.to_thread(_resolve_project_file, path, conversation_id, strict_project=False)
        if not target.is_file():
            raise HTTPException(404, f'找不到文件：{target}')
        info = SimpleNamespace(filename=target.name, file_path=target, size=target.stat().st_size)
        result = await asyncio.to_thread(
            office.search_pdf_text, info, q, case_sensitive=case_sensitive, max_hits=max_hits
        )
        return {**result, 'path': str(target), 'filename': target.name}

    @api.get('/api/office/local-excel-filter')
    async def local_excel_filter(
        path: str,
        conversation_id: str | None = None,
        sheet: str | None = None,
        q: str = '',
        column: str = '',
        condition: str = 'contains',
        sort_col: str = '',
        sort_dir: str = 'asc',
        page: int = 0,
        page_size: int = 100,
    ) -> dict[str, Any]:
        _, target = await asyncio.to_thread(_resolve_project_file, path, conversation_id, strict_project=False)
        if not target.is_file():
            raise HTTPException(404, f'找不到文件：{target}')
        info = SimpleNamespace(filename=target.name, file_path=target, size=target.stat().st_size)
        result = await asyncio.to_thread(
            office.filter_excel_sheet,
            info,
            sheet=sheet or None,
            query=q,
            column=column,
            condition=condition,
            sort_col=sort_col,
            sort_dir=sort_dir,
            page=page,
            page_size=page_size,
        )
        return {**result, 'path': str(target), 'filename': target.name}

    @api.post('/api/office/local-pdf-copy')
    async def local_pdf_copy(body: LocalPdfCopyRequest) -> dict[str, Any]:
        cid = body.conversation_id or ''
        _check_write_allowed(cid)
        root, target = await asyncio.to_thread(_resolve_project_file, body.path, body.conversation_id, strict_project=True)
        if not target.is_file():
            raise HTTPException(404, f'找不到文件：{target}')
        info = SimpleNamespace(filename=target.name, file_path=target, size=target.stat().st_size)
        data = await asyncio.to_thread(office.edit_pdf, info, body.page, body.action, body.text)
        suffix_tag = f'-第{body.page + 1}页' if body.action == 'extract' else '-修改版'
        out_path = _unique_copy_path(target, suffix_tag, '.pdf')
        await asyncio.to_thread(_atomic_write_bytes, out_path, data)
        rel = out_path.resolve().relative_to(root).as_posix()
        return {
            'ok': True,
            'path': str(out_path),
            'rel_path': rel,
            'filename': out_path.name,
            'size': len(data),
            'action': body.action,
            'page': body.page,
        }

    @api.post('/api/office/local-replace-copy')
    async def local_replace_copy(body: LocalReplaceCopyRequest) -> dict[str, Any]:
        cid = body.conversation_id or ''
        _check_write_allowed(cid)
        root, target = await asyncio.to_thread(_resolve_project_file, body.path, body.conversation_id, strict_project=True)
        if not target.is_file():
            raise HTTPException(404, f'找不到文件：{target}')
        info = SimpleNamespace(filename=target.name, file_path=target, size=target.stat().st_size)
        data, matches = await asyncio.to_thread(office.replace_document_text, info, body.original, body.replacement)
        out_path = _unique_copy_path(target, '-修改版', office.kind(info))
        await asyncio.to_thread(_atomic_write_bytes, out_path, data)
        rel = out_path.resolve().relative_to(root).as_posix()
        return {
            'ok': True,
            'path': str(out_path),
            'rel_path': rel,
            'filename': out_path.name,
            'size': len(data),
            'replacements': matches,
        }

    @api.post('/api/office/local-chart-copy')
    async def local_chart_copy(body: LocalChartCopyRequest) -> dict[str, Any]:
        cid = body.conversation_id or ''
        _check_write_allowed(cid)
        root, target = await asyncio.to_thread(_resolve_project_file, body.path, body.conversation_id, strict_project=True)
        if not target.is_file():
            raise HTTPException(404, f'找不到文件：{target}')
        info = SimpleNamespace(filename=target.name, file_path=target, size=target.stat().st_size)
        data = await asyncio.to_thread(office.chart_copy, info, body)
        out_path = _unique_copy_path(target, '-图表', '.xlsx')
        await asyncio.to_thread(_atomic_write_bytes, out_path, data)
        rel = out_path.resolve().relative_to(root).as_posix()
        return {
            'ok': True,
            'path': str(out_path),
            'rel_path': rel,
            'filename': out_path.name,
            'size': len(data),
            'sheet': body.sheet,
            'kind': body.kind,
        }

    # ─── 3. Git SCM & Hunk-Level Review ──────────────────────────────────────

    @api.get('/api/git/status')
    async def git_status_endpoint(conversation_id: str = '') -> dict[str, Any]:
        root = resolve_project(conversation_id or 'default')
        try:
            return await asyncio.to_thread(git_scm.git_status, root)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.get('/api/git/log')
    async def git_log_endpoint(conversation_id: str = '', limit: int = 30, path: str = '') -> dict[str, Any]:
        root = resolve_project(conversation_id or 'default')
        try:
            return await asyncio.to_thread(git_scm.git_log, root, limit=limit, path=path or None)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.get('/api/git/diff')
    async def git_diff_endpoint(
        conversation_id: str = '',
        path: str = '',
        staged: bool = False,
        commit: str = '',
    ) -> dict[str, Any]:
        root = resolve_project(conversation_id or 'default')
        try:
            return await asyncio.to_thread(
                git_scm.git_diff, root, path=path or None, staged=staged, commit=commit or None
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.post('/api/git/stage')
    async def git_stage_endpoint(body: GitPathsRequest) -> dict[str, Any]:
        _check_write_allowed(body.conversation_id or '')
        root = resolve_project(body.conversation_id or 'default')
        try:
            return await asyncio.to_thread(git_scm.git_stage, root, body.paths)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.post('/api/git/unstage')
    async def git_unstage_endpoint(body: GitPathsRequest) -> dict[str, Any]:
        _check_write_allowed(body.conversation_id or '')
        root = resolve_project(body.conversation_id or 'default')
        try:
            return await asyncio.to_thread(git_scm.git_unstage, root, body.paths)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.post('/api/git/discard')
    async def git_discard_endpoint(body: GitPathsRequest) -> dict[str, Any]:
        cid = body.conversation_id or ''
        _check_write_allowed(cid)
        root = Path(resolve_project(cid or 'default')).resolve()

        def _run() -> dict[str, Any]:
            for rel in body.paths:
                try:
                    clean_rel = git_scm._validate_rel_path(root, rel)
                    fp = root / clean_rel
                    if fp.is_file() and not fp.is_symlink():
                        sandbox.backups.snapshot_before_modify(fp, conversation_id=cid, task_id='git-discard')
                except Exception:
                    pass
            return git_scm.git_discard(root, body.paths)

        try:
            return await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.post('/api/git/hunk')
    async def git_hunk_endpoint(body: GitHunkRequest) -> dict[str, Any]:
        cid = body.conversation_id or ''
        _check_write_allowed(cid)
        root = Path(resolve_project(cid or 'default')).resolve()

        def _run() -> dict[str, Any]:
            if body.action in {'reject', 'discard'}:
                try:
                    clean_rel = git_scm._validate_rel_path(root, body.path)
                    fp = root / clean_rel
                    if fp.is_file() and not fp.is_symlink():
                        sandbox.backups.snapshot_before_modify(fp, conversation_id=cid, task_id='git-hunk-reject')
                except Exception:
                    pass
            return git_scm.git_apply_hunk(root, body.path, body.hunk_index, body.action)

        try:
            return await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    # ─── 4. Per-File Version History & Rollback ──────────────────────────────

    @api.get('/api/files/history')
    async def file_version_history(
        path: str,
        conversation_id: str | None = None,
        limit: int = 40,
    ) -> dict[str, Any]:
        def _load() -> dict[str, Any]:
            root, target = _resolve_project_file(path, conversation_id, strict_project=False)
            rel_path = (
                target.relative_to(root).as_posix()
                if target.is_relative_to(root)
                else target.name
            )
            current_text = ''
            current_rev = None
            if target.is_file() and target.stat().st_size <= 1024 * 1024:
                raw = target.read_bytes()
                current_rev = hashlib.sha256(raw).hexdigest()
                if b'\x00' not in raw[:4096]:
                    current_text = raw.decode('utf-8', errors='replace')

            versions: list[dict[str, Any]] = []

            # 1) Sandbox FileBackupManager backups
            for bak in sandbox.backups.list_backups_for_path(target, limit=limit):
                bid = bak['backup_id']
                diff_txt = sandbox.backups.diff_backup_against_current(bid)
                versions.append({
                    'id': f'bak:{bid}',
                    'source': 'backup',
                    'backup_id': bid,
                    'task_id': bak.get('task_id') or '',
                    'label': '保存前备份' if bak.get('task_id') == 'file-save' else (
                        '回滚前自动备份' if bak.get('task_id') == 'pre-rollback' else (
                            '丢弃前备份' if str(bak.get('task_id') or '').startswith('git-') else '修改前快照'
                        )
                    ),
                    'timestamp': float(bak.get('created_at') or 0),
                    'size_bytes': int(bak.get('size_bytes') or 0),
                    'sha256': bak.get('sha256_before') or '',
                    'existed': bool(bak.get('existed')),
                    'restored_at': bak.get('restored_at'),
                    'diff': diff_txt,
                })

            # 2) TaskStudio revisions for files inside active project root
            if target.is_relative_to(root) and studio is not None:
                for rev in studio.list_file_revisions(root, rel_path, limit=limit):
                    before_st = rev.get('before')
                    snap_text = ''
                    existed = before_st is not None
                    sha = before_st.get('hash', '') if before_st else ''
                    size_b = 0
                    if before_st and before_st.get('data'):
                        raw_b = base64.b64decode(before_st['data'])
                        size_b = len(raw_b)
                        snap_text = raw_b.decode('utf-8', errors='replace')
                    diff_txt = ''.join(
                        difflib.unified_diff(
                            current_text.splitlines(True),
                            snap_text.splitlines(True),
                            fromfile=f'current/{target.name}',
                            tofile=f'task-{rev["task_id"][:8]}/{target.name}',
                        )
                    )
                    versions.append({
                        'id': f'rev:{rev["task_id"]}:{rev["seq"]}',
                        'source': 'task_studio',
                        'task_id': rev['task_id'],
                        'seq': rev['seq'],
                        'label': f'任务修改前 · {(rev.get("task_title") or rev["task_id"][:8])[:48]}',
                        'timestamp': float(rev.get('timestamp') or 0),
                        'size_bytes': size_b,
                        'sha256': sha,
                        'existed': existed,
                        'diff': diff_txt,
                    })

            versions.sort(key=lambda item: float(item.get('timestamp') or 0), reverse=True)
            return {
                'path': str(target),
                'rel_path': rel_path,
                'current_revision': current_rev,
                'versions': versions[: max(1, min(100, int(limit or 40)))],
            }

        return await asyncio.to_thread(_load)

    @api.post('/api/files/rollback')
    async def file_version_rollback(body: FileRollbackRequest) -> dict[str, Any]:
        cid = body.conversation_id or ''
        _check_write_allowed(cid)

        def _do_rollback() -> dict[str, Any]:
            root, target = _resolve_project_file(body.path, body.conversation_id, strict_project=False)
            vid = str(body.version_id or '').strip()
            backup_id = body.backup_id
            task_id = body.task_id
            seq = body.seq

            if not backup_id and vid.startswith('bak:'):
                backup_id = vid[4:]
            elif not task_id and vid.startswith('rev:'):
                parts = vid.split(':')
                if len(parts) >= 3 and parts[2].isdigit():
                    task_id = parts[1]
                    seq = int(parts[2])

            pre_backup_id = None
            if backup_id:
                rec = sandbox.backups.get(backup_id)
                if rec is None:
                    raise HTTPException(404, f'找不到备份版本：{backup_id}')
                if not _paths_equal(Path(rec.original_path), target):
                    raise HTTPException(403, '备份记录与目标文件路径不匹配')
                res = sandbox.backups.restore(
                    backup_id,
                    create_pre_restore_backup=True,
                )
                pre_backup_id = res.get('pre_backup_id')
            elif task_id and seq is not None:
                rev = studio.get_file_revision(task_id, seq)
                if rev is None:
                    raise HTTPException(404, '找不到任务修订版本')
                rev_target = (Path(rev['root']).resolve() / rev['path']).resolve()
                if not _paths_equal(rev_target, target):
                    raise HTTPException(403, '任务修订与目标文件路径不匹配')
                try:
                    pre = sandbox.backups.snapshot_before_modify(
                        target, conversation_id=cid, task_id='pre-rollback'
                    )
                    pre_backup_id = pre.backup_id
                except Exception:
                    pass
                chosen = rev.get(body.side)
                if chosen is None:
                    if target.is_file():
                        target.unlink()
                else:
                    data = base64.b64decode(chosen['data'])
                    _atomic_write_bytes(target, data)
            else:
                raise HTTPException(400, '请指定要回滚的 version_id、backup_id 或 task_id+seq')

            content = ''
            new_rev = None
            deleted = not target.exists()
            if target.is_file():
                raw = target.read_bytes()
                new_rev = hashlib.sha256(raw).hexdigest()
                if b'\x00' not in raw[:4096]:
                    content = raw.decode('utf-8', errors='replace')
            return {
                'ok': True,
                'path': str(target),
                'content': content,
                'revision': new_rev,
                'deleted': deleted,
                'pre_backup_id': pre_backup_id,
            }

        try:
            return await asyncio.to_thread(_do_rollback)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ─── 5. Recent Projects & Per-Project UI State ───────────────────────────

    @api.get('/api/projects/recent')
    async def list_recent_projects(limit: int = 20) -> dict[str, Any]:
        items = await asyncio.to_thread(project_store.list_recent, limit)
        return {'projects': items}

    @api.post('/api/projects/recent/state')
    async def save_recent_project_state(body: RecentProjectStateRequest) -> dict[str, Any]:
        def _save() -> dict[str, Any]:
            if body.root and body.root.strip():
                rp = Path(body.root).expanduser().resolve()
                if not rp.is_dir():
                    raise HTTPException(400, '项目目录不存在')
                root = str(rp)
            else:
                root = resolve_project(body.conversation_id or 'default')
            return project_store.save_recent_state(
                root,
                open_tabs=body.open_tabs,
                expanded_dirs=body.expanded_dirs,
            )

        state = await asyncio.to_thread(_save)
        return {'ok': True, 'project': state}

    return api

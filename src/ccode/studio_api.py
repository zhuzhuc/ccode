"""Project-scoped HTTP endpoints for the task workbench."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ccode.evaluations import install_evaluations


class Review(BaseModel):
    action: Literal['accept', 'revert']
    paths: list[str] | None = Field(default=None, min_length=1, max_length=10000)


class ReviewHunk(BaseModel):
    path: str = Field(min_length=1, max_length=1024)
    hunk_index: int = Field(ge=0)
    action: Literal['accept', 'reject', 'revert']


class MemoryInput(BaseModel):
    source: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=1, max_length=4000)
    id: str | None = None


def router(studio, chat, resolve_project=None):
    api = APIRouter(prefix='/api/studio')

    def project(conversation_id=None, root=None):
        try:
            value = resolve_project(conversation_id, root) if resolve_project else root or Path.cwd()
            path = Path(value).expanduser().resolve()
            if not path.is_dir():
                raise ValueError('项目文件夹不存在')
            return str(path)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc))

    @api.get('/context')
    async def context(conversation_id: str | None = None, root: str | None = None):
        selected = await asyncio.to_thread(project, conversation_id, root)
        return {'root': selected, 'conversation_id': conversation_id}

    @api.get('/tasks')
    async def tasks(conversation_id: str | None = None, root: str | None = None):
        def _load():
            selected = project(conversation_id, root)
            return {'tasks': [studio.public(t) for t in studio.list(selected)], 'root': selected}
        return await asyncio.to_thread(_load)

    @api.get('/tasks/{tid}')
    async def task(tid: str):
        def _load():
            meta = studio.get_meta(tid) if hasattr(studio, 'get_meta') else studio.get(tid)
            return studio.public(meta) | {'events': studio.events(tid)}
        try:
            return await asyncio.to_thread(_load)
        except KeyError:
            raise HTTPException(404, 'Task not found')

    @api.post('/tasks/{tid}/review')
    async def review(tid: str, body: Review):
        try:
            return await asyncio.to_thread(studio.review, tid, body.action, body.paths)
        except KeyError:
            raise HTTPException(404, 'Task not found')
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc))

    @api.post('/tasks/{tid}/review-hunk')
    async def review_hunk(tid: str, body: ReviewHunk):
        try:
            return await asyncio.to_thread(studio.review_hunk, tid, body.path, body.hunk_index, body.action)
        except KeyError:
            raise HTTPException(404, 'Task not found')
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc))

    @api.get('/memories')
    async def memories(conversation_id: str | None = None, root: str | None = None):
        def _load():
            selected = project(conversation_id, root)
            return {'memories': studio.memories(selected), 'root': selected}
        return await asyncio.to_thread(_load)

    @api.post('/memories/discover')
    async def discover(conversation_id: str | None = None, root: str | None = None):
        def _run():
            selected = project(conversation_id, root)
            return {'memories': studio.discover(selected), 'root': selected}
        return await asyncio.to_thread(_run)

    @api.post('/memories')
    async def remember(body: MemoryInput, conversation_id: str | None = None, root: str | None = None):
        def _run():
            return studio.remember(project(conversation_id, root), body.source, body.content, body.id)
        try:
            return await asyncio.to_thread(_run)
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc))

    @api.delete('/memories/{mid}')
    async def forget(mid: str, conversation_id: str | None = None, root: str | None = None):
        def _run():
            studio.forget(project(conversation_id, root), mid)
        try:
            await asyncio.to_thread(_run)
        except ValueError as exc:
            raise HTTPException(404, str(exc))
        return {'status': 'deleted'}

    api.studio_jobs = install_evaluations(api, studio, chat)
    return api

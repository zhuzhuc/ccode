"""Task-local checkpoints. Ordinary chat and direct file operations have no owner."""
from contextvars import ContextVar
from typing import Any

active: ContextVar[Any] = ContextVar("ccode_subagent_control", default=None)


async def checkpoint(usage=None, *, before_action=False):
    rec = active.get()
    if rec is not None:
        await rec.checkpoint(usage, before_action=before_action)

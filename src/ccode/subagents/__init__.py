"""Unified Subagent Orchestration System for ccode (Antigravity & Codex parity)."""
from .manager import (
    MAX_CONCURRENT_SUBAGENTS,
    SUBAGENT_SPECS,
    SubagentManager,
    SubagentRecord,
)

__all__ = [
    "MAX_CONCURRENT_SUBAGENTS",
    "SUBAGENT_SPECS",
    "SubagentManager",
    "SubagentRecord",
]

"""Typed request contracts shared by HTTP routes and chat execution."""
from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field, PrivateAttr

class StartRunRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    target: str = Field(min_length=1)
    model: str = "gemma3:1b"
    provider: str = "ollama"
    ollama_url: str = "http://127.0.0.1:11434"
    api_key: str = ""
    scope_file: str | None = None
    max_steps: int = Field(default=20, ge=1, le=100)
    file_id: str | None = None
    playbook_id: str = ""
    plugin_names: list[str] | None = Field(default=None, max_length=100)
    proxy_url: str = ""
    rate_limit_ms: int = 0
    allow_private_networks: bool = True


class ChatRequest(BaseModel):
    context_share: Literal["private", "text"] = "private"
    _memory_extra: str = PrivateAttr(default="")
    clear_replies: bool = False

    @property
    def reply_note(self) -> str:
        if not self.clear_replies:
            return ""
        return ("\n\nStyle preference for this reply only, when compatible with the requested format: "
                "lead with the answer, keep simple answers brief, and distinguish verified results from estimates.")

    office_files: list[str] = Field(default_factory=list, max_length=4)
    office_page: int | None = Field(default=None, ge=0, le=20000)
    office_sheet: str | None = Field(default=None, max_length=255)
    _office_text: str = PrivateAttr(default="")
    media_ids: list[str] = Field(default_factory=list, max_length=8)
    media_detail: Literal["auto", "low", "high"] = "auto"
    _media_bundle: object | None = PrivateAttr(default=None)
    _media_note: str = PrivateAttr(default="")
    approved_app: str | None = Field(default=None, max_length=24)
    resume_task_id: str | None = Field(default=None, max_length=128)
    resume_digest: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    _resume_context: str = PrivateAttr(default='')
    folder_path: str | None = Field(default=None, max_length=4096)
    stream: bool = False
    file_id: str | None = None
    message: str = Field(min_length=1, max_length=48000)
    model: str = "gemma3:1b"
    provider: str = "ollama"
    ollama_url: str = "http://127.0.0.1:11434"
    api_key: str = ""
    conversation_id: str | None = Field(default=None, max_length=128)
    deep_think: bool = False
    reasoning_effort: Literal["low", "medium", "high"] = "medium"
    codex_effort: str | None = Field(default=None, max_length=24)
    max_output_tokens: int | None = Field(default=None, ge=0, le=131072)
    use_tools: bool = True
    computer_images: bool = False
    browser_open: bool = False
    mode: Literal["agent", "plan", "ask"] = "agent"
    sandbox_mode: Literal["chat_only", "read_only", "workspace", "office", "computer_use", "isolated"] | None = None
    plugin_names: list[str] | None = Field(default=None, max_length=100)
    target: str | None = None


class QuickScanRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    target: str = Field(min_length=1)
    model: str = "gemma3:1b"
    provider: str = "ollama"
    ollama_url: str = "http://127.0.0.1:11434"
    api_key: str = ""
    plugin_names: list[str] | None = Field(default=None, max_length=100)
    tool: str = "fingerprint"
    command: str | None = None
    timeout: int | None = None
    file_id: str | None = None
    allow_private_networks: bool = True


class TerminalRunRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    command: str = Field(min_length=1, max_length=4000)
    timeout: int = 120


class TerminalApproveRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    id: int
    allow: bool = False
    remember: bool = False


class TerminalPolicyRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    policy: Literal["off", "safe", "trust"]


class TerminalShellRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    shell: Literal["powershell", "pwsh", "cmd", "zsh", "bash", "sh"]

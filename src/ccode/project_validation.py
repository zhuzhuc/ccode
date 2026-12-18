"""Evidence-backed, bounded verification for edits to a selected project.

Plans come from recognised project configuration, never from model prose.
Execution remains in the normal terminal/approval path in chat_agent.
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import sys
import tempfile
import time
import uuid
from pathlib import Path

EXCLUDED = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache',
            '.mypy_cache', '.ruff_cache', '.next', 'build', 'dist', 'target', 'coverage'}
MAX_REPAIRS = 2
_RACY_MTIME_WINDOW_NS = 250_000_000  # Avoid Windows/POSIX coarse mtime tick collisions on same-size rapid edits.


def project_revision(root: Path, *, cache: dict | None = None, full: bool = False) -> str | None:
    """Reuse unchanged content hashes between tools; force bytes for final checks."""
    digest = hashlib.sha256()
    count = total = 0
    errors, seen = [], set()
    now_ns = time.time_ns()
    try:
        for parent, dirs, files in os.walk(root, followlinks=False, onerror=errors.append):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDED and not (Path(parent) / d).is_symlink())
            for name in sorted(files):
                if name in {'.DS_Store', '.coverage'} or name.endswith(('.pyc', '.pyo')):
                    continue
                path = Path(parent) / name
                if path.is_symlink() or not path.is_file():
                    continue
                count += 1
                stat = path.stat()
                total += stat.st_size
                if count > 5000 or total > 32 * 1024 * 1024:
                    return None
                relative = path.relative_to(root).as_posix()
                identity = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_mode)
                previous = cache.get(relative) if cache is not None else None
                racy = abs(now_ns - stat.st_mtime_ns) < _RACY_MTIME_WINDOW_NS
                if not full and not racy and previous and previous[0] == identity:
                    content_hash = previous[1]
                else:
                    hasher = hashlib.sha256()
                    with path.open('rb') as handle:
                        for chunk in iter(lambda: handle.read(65536), b''):
                            hasher.update(chunk)
                    latest = path.stat()
                    if (latest.st_dev, latest.st_ino, latest.st_size, latest.st_mtime_ns, latest.st_ctime_ns, latest.st_mode) != identity:
                        return None
                    content_hash = hasher.digest()
                seen.add(relative)
                if cache is not None:
                    cache[relative] = (identity, content_hash)
                digest.update(relative.encode('utf-8') + b'\0')
                digest.update(str(stat.st_mode & 0o777).encode() + b'\0' + content_hash)
        if cache is not None:
            for key in set(cache) - seen:
                del cache[key]
        return None if errors else digest.hexdigest()
    except OSError:
        return None


VALIDATION_KINDS = {'syntax', 'test', 'build', 'lint', 'custom'}


def validate_config(value):
    if not isinstance(value, dict) or set(value) - {'commands'}:
        raise ValueError('验证配置只接受 commands 数组')
    commands = value.get('commands')
    if not isinstance(commands, list) or len(commands) > 8:
        raise ValueError('commands 必须包含最多 8 条验证命令')
    for entry in commands:
        if not isinstance(entry, dict) or set(entry) - {'name', 'kind', 'command', 'timeout'}:
            raise ValueError('命令只接受 name、kind、command、timeout')
        if not isinstance(entry.get('command'), str) or not entry['command'].strip() or len(entry['command']) > 4000:
            raise ValueError('command 必须为非空命令且不超过 4000 字符')
        if entry.get('kind') not in VALIDATION_KINDS:
            raise ValueError('kind 必须是 syntax、test、build、lint 或 custom')
        if not isinstance(entry.get('name', ''), str) or len(entry.get('name', '')) > 120:
            raise ValueError('name 必须为不超过 120 字符的字符串')
        timeout = entry.get('timeout', 120)
        if type(timeout) is not int or not 1 <= timeout <= 900:
            raise ValueError('timeout 必须在 1–900 秒之间')
    return value


def validation_config_path(root):
    path = Path(root) / '.ccode' / 'validation.json'
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError('验证配置不能通过符号链接读取或写入')
    return path


def load_validation_config(root):
    path = validation_config_path(root)
    if not path.is_file():
        return None
    if path.stat().st_size > 65536:
        raise ValueError('验证配置超过 64 KiB')
    return validate_config(json.loads(path.read_text(encoding='utf-8')))


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _wrap_in_dir(root: Path, command: str) -> str:
    if os.name == "nt":
        return f"Set-Location -LiteralPath {_ps_quote(str(root))}; if ($?) {{ {command} }}"
    return f"cd {shlex.quote(str(root))} && {command}"


def _quote_arg(value: str) -> str:
    return _ps_quote(value) if os.name == "nt" else shlex.quote(value)


def _quote_exe(value: str) -> str:
    return f"& {_ps_quote(value)}" if os.name == "nt" else shlex.quote(value)


def validation_plan(root):
    config = load_validation_config(root)
    if config is not None:
        return [{**entry, 'command': _wrap_in_dir(Path(root), entry['command']),
                 'timeout': entry.get('timeout', 120)} for entry in config['commands']]
    result = []
    for command in validation_commands(root):
        kind = 'build' if 'npm run build' in command else 'test'
        result.append({'command': command, 'name': kind, 'kind': kind, 'timeout': 120})
    return result


def validation_commands(root: Path) -> list[str]:
    """Select at most two existing test/build entry points, without installing."""
    commands = []
    package = root / 'package.json'
    if package.is_file() and package.stat().st_size < 1024 * 1024:
        try:
            scripts = json.loads(package.read_text(encoding='utf-8')).get('scripts', {})
            for name in ('test', 'build'):
                if isinstance(scripts.get(name), str) and scripts[name].strip():
                    # CI disables common watch defaults. Keep script arguments
                    # untouched: not all test runners accept --run/--watch=false.
                    if os.name == "nt":
                        commands.append(f"$env:CI='1'; npm run {name}")
                    else:
                        commands.append('CI=1 npm run ' + name)
        except (ValueError, OSError, AttributeError):
            pass
    if not commands:
        test_dir = next((name for name in ('tests', 'test') if (root / name).is_dir()), '.')
        test_files = list((root / test_dir).glob('test_*.py'))[:200]
        if test_files or (root / 'pytest.ini').is_file():
            win_interp = root / '.venv/Scripts/python.exe'
            posix_interp = root / '.venv/bin/python'
            interpreter = win_interp if win_interp.is_file() else posix_interp
            python = str(interpreter) if interpreter.is_file() else sys.executable
            # A fresh, unwritten cache prefix prevents same-second/same-size
            # repairs from loading stale .pyc files. -B alone still reads them.
            cache = str(Path(tempfile.gettempdir()) / ('ccode-verify-' + uuid.uuid4().hex))
            prefix = _quote_exe(python) + ' -B -X pycache_prefix=' + _quote_arg(cache)
            try:
                unittest_style = bool(test_files) and all('unittest' in path.read_text(encoding='utf-8') for path in test_files if path.stat().st_size < 1024 * 1024)
            except (OSError, UnicodeError):
                unittest_style = False
            if unittest_style:
                commands.append(prefix + ' -m unittest discover -s ' + _quote_arg(test_dir) + ' -p ' + _quote_arg('test_*.py'))
            else:
                commands.append(prefix + ' -m pytest -q')
        elif (root / 'Cargo.toml').is_file():
            commands.append('cargo test --offline')
        elif (root / 'go.mod').is_file():
            commands.append("$env:GOPROXY='off'; go test ./..." if os.name == "nt" else 'GOPROXY=off go test ./...')
    return [_wrap_in_dir(root, command) for command in commands[:2]]


def config_identity(root):
    try:
        path = validation_config_path(root)
        if not path.exists():
            return None
        if path.stat().st_size > 65536:
            return 'oversized'
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, ValueError):
        return 'unreadable'


class ProjectVerification:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self._initial_config = config_identity(self.root)
        self._revision_cache = {}
        self.revision = project_revision(self.root, cache=self._revision_cache)
        self.dirty = False
        self.changed = False
        self.edited_files: list[Path] = []
        self.failed_rounds = 0
        self.evidence = {'status': 'not_verified', 'checks': [], 'repair_attempts': 0,
                         'reason': '本轮尚未产生需要验证的项目修改。'}

    def track_file(self, file_path: str | Path | None) -> None:
        if not file_path:
            return
        try:
            resolved = Path(file_path).resolve()
        except OSError:
            return
        if resolved.is_file() and resolved not in self.edited_files:
            self.edited_files.append(resolved)

    def observe(self, *, changed: bool = False) -> bool:
        revision = project_revision(self.root, cache=self._revision_cache)
        different = changed or revision is None or revision != self.revision
        self.revision = revision
        if different:
            self.changed = self.dirty = True
            self.evidence = {**self.evidence, 'status': 'not_verified',
                             'reason': '项目发生修改，等待重新验证。'}
        return different

    def plan(self) -> list[str]:
        if config_identity(self.root) != self._initial_config:
            raise ValueError('本轮验证配置发生变化；请审阅配置后在新任务中重新验证')
        entries = validation_plan(self.root)
        self._planned = {entry['command']: entry for entry in entries}
        cmds = [entry['command'] for entry in entries]
        if cmds or load_validation_config(self.root) is not None or not self.edited_files:
            return cmds
        checks: list[str] = []
        for path in self.edited_files[:8]:
            ext = path.suffix.lower()
            q = _quote_arg(str(path))
            if ext in {'.cpp', '.cc', '.cxx'}:
                checks.append(f'g++ -fsyntax-only -std=c++17 {q}')
            elif ext == '.c':
                checks.append(f'cc -fsyntax-only {q}')
            elif ext == '.py':
                checks.append(f'{_quote_exe(sys.executable)} -B -m py_compile {q}')
            elif ext in {'.js', '.mjs'}:
                checks.append(f'node --check {q}')
        commands = [_wrap_in_dir(self.root, c) for c in checks]
        self._planned = {c: {'kind': 'syntax', 'name': 'syntax', 'timeout': 120} for c in commands}
        return commands

    def record(self, checks: list[dict], before: str | None) -> dict:
        self.dirty = False
        after = project_revision(self.root, cache=self._revision_cache, full=True)
        self.revision = after
        attempted = any(type(c.get('exit_code')) is int for c in checks)
        failures = [c for c in checks if type(c.get('exit_code')) is int and c['exit_code'] != 0]
        passed = bool(checks) and all(c.get('ok') is True and type(c.get('exit_code')) is int and c['exit_code'] == 0 for c in checks)
        if failures:
            status, reason = 'failed', '自动验证命令未通过。'
        elif not checks:
            status, reason = 'not_verified', '未发现受支持的测试或构建配置；文件写入不代表测试通过。'
        elif before is None or after is None or before != after:
            status, reason = 'not_verified', '验证期间项目内容变化或扫描范围不完整，结果不能代表最新修改。'
        elif passed and any('Ran 0 tests' in c.get('output', '') for c in checks):
            status, reason = 'not_verified', '测试命令未发现测试用例，不能标记为验证通过。'
        elif passed:
            status, reason = 'passed', '列出的验证命令均实际执行并以退出码 0 结束。'
        else:
            status, reason = 'not_verified', '验证未完成（未执行、被拒绝、超时或缺少退出码）。'
        repairs = min(self.failed_rounds, MAX_REPAIRS)
        if status == 'failed':
            self.failed_rounds += 1
        kinds = sorted({c.get('kind', 'custom') for c in checks})
        self.evidence = {'status': status, 'kinds': kinds, 'checks': checks, 'repair_attempts': repairs,
                         'reason': reason, 'revision': after, 'attempted': attempted}
        return self.evidence

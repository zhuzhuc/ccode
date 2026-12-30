"""Chat tool schemas, progress and answer formatting helpers."""
from __future__ import annotations
import asyncio
import json
import re
import time
from pathlib import Path

_PROP_TYPES = {
    "reason": "string", "path": "string", "method": "string", "command": "string",
    "file_id": "string", "job_id": "string", "signal": "string", "message": "string",
    "url": "string", "target": "string", "param_name": "string", "test_payload": "string",
    "query": "string", "search_query": "string", "log_id": "string", "expected_sha256": "string",
    "content": "string",
    "params": "object", "headers": "object", "data": "object", "json_data": "object", "metadata": "object",
    "timeout": "integer", "offset": "integer", "start_line": "integer", "end_line": "integer",
    "angle": "integer", "page": "integer",
    "font_size": "number", "x": "number", "y": "number",
    "approved": "boolean", "also_pdf": "boolean", "append_to_existing": "boolean",
    "edits": "array", "wordlist": "array", "ports": "array",
    "sections": "array", "sheets": "array", "slides": "array", "rows": "array",
    "operations": "array", "input_paths": "array", "paths": "array", "ranges": "array",
    "subtitle": "string", "header": "string", "footer": "string", "output_path": "string",
    "source_docx": "string", "operation": "string", "pages": "string", "text": "string",
    "new_text": "string", "color": "string", "sheet": "string", "theme": "string",
    "html": "string", "page_size": "string",
    "mode": "string", "focus": "string", "lang": "string", "output_format": "string",
    "encoding": "string", "line_ending": "string", "delimiter": "string", "format": "string",
    "max_chars_per_doc": "integer", "chunk_size": "integer",
    "expected_rows": "object", "overwrite": "boolean", "dry_run": "boolean",
    "subagent_type": "string", "subagent_id": "string", "role": "string",
    "prompt": "string", "workspace": "string", "wait": "boolean",
    "ref": "integer", "selector": "string", "clear": "boolean", "submit": "boolean",
    "direction": "string", "amount": "integer", "label": "string", "daemon": "boolean",
}

# Paths copied from an LLM's training data instead of the actual machine:
# "/Users/your_username/Desktop", "<path>", "path/to/dir", "用户名" …
_PLACEHOLDER_RE = re.compile(
    r"your[_-]?username|your[_-]?name|<[^>]*>|\bpath/to\b|用户名|示例|example\.(com|org)",
    re.I)

# Chinese/English words the user uses when they want a directory's contents,
# mapped to the real directory. Drives the deterministic listing fallback.
_DIR_WORDS = {
    "桌面": "~/Desktop", "desktop": "~/Desktop",
    "下载": "~/Downloads", "downloads": "~/Downloads",
    "文档": "~/Documents", "documents": "~/Documents",
    "主目录": "~", "home": "~",
}


def is_conversation_only(message: str) -> bool:
    text = message.strip().lower().strip("！!。.?？ ")
    return bool(re.fullmatch(
        r"(?:hello|hi|hey|你好|您好|嗨|哈喽|早上好|晚上好|谢谢|感谢|thanks|thank you|"
        r"你是谁|你能做什么|who are you)(?:[ ,，]+(?:ccode|cyberfox|there|呀|啊))?", text))


def requested_home_file(message: str) -> str | None:
    aliases = {"vimrc": ".vimrc", "zshrc": ".zshrc", "zhsrc": ".zshrc",
               "bashrc": ".bashrc", "bash_profile": ".bash_profile", "zprofile": ".zprofile",
               "gitconfig": ".gitconfig", "tmux.conf": ".tmux.conf"}
    for alias, filename in aliases.items():
        if re.search(r"(?<![a-z0-9_])\.?" + re.escape(alias) + r"(?![a-z0-9_])", message, re.I):
            return str(Path.home() / filename)
    return None


_OFFICE_TASK_RE = re.compile(
    r"word|docx|excel|xlsx|\bxls\b|\bpptx?\b|powerpoint|pdf|幻灯片|演示文稿|工作簿|电子表格|"
    r"水印|合并\s*pdf|拆分\s*pdf|修改\s*pdf|编辑\s*pdf|转\s*pdf|导出\s*pdf|"
    r"(?:生成|写一份|写个|制作|创建|导出|整理|汇总).{0,20}(?:报告|文档|表格|合同|简历|方案|总结|汇报|清单|报表)|"
    r"(?:generate|create|make|export|edit|merge|split|watermark|convert).{0,24}(?:word|docx|excel|xlsx|ppt|pptx|pdf|report|spreadsheet|slides?|deck)",
    re.I,
)


def is_office_task(message: str) -> bool:
    """True when the user is asking to create, edit, convert, or inspect Office/PDF documents."""
    return bool(_OFFICE_TASK_RE.search(message or ""))


def may_need_tools(message: str, has_file: bool = False) -> bool:
    if is_conversation_only(message):
        return False
    if has_file or is_office_task(message) or requested_home_file(message) or re.search(r"vimdc", message, re.I):
        return True
    return bool(re.search(
        r"帮我|替我|给我(?:查|找|看|建|写|改|删|装|开|关|测|跑|拉|推|清|打|发|做)|"
        r"把.{1,24}(?:改|修|删|移|放|写|关|开|停|重启|打包|压缩|清|换|置顶|提交|推送)|"
        r"执行|(?<!可)运行|命令|终端|控制台|文件|文件夹|目录|桌面|下载|文档|本机|打开|浏览|查看|看看|检查|分析|"
        r"创建|新建|建一个|建立|删除|删掉|移除|清理|清空|整理|修改|编辑|替换|重命名|复制|拷贝|移动|压缩|解压|打包|"
        r"编译|构建|部署|安装|卸载|升级|更新|重启|关掉|杀掉|停掉|停止|置顶|排查|调试|诊断|验证|查一下|找一下|搜一下|测一下|统计|监控|同步|推送|提交|拉取|克隆|"
        r"电脑|机器|主机|设备|硬件|配置|参数|规格|型号|显卡|显存|处理器|主板|硬盘|版本|占用|"
        r"窗口|进程|截屏|截图|剪贴板|通知|系统|内存|磁盘|关闭|最小化|最大化|切换|启动|结束|杀死|点击|按键|快捷键|服务|网络|"
        r"扫描|审计|测试|抓包|端口|目标|漏洞|项目|仓库|读取|写入|修复|列出|列举|跑|解码|解密|提取|重放|探测|本地|联网|搜索|"
        r"https?://|(?:^|\s)[~/][\w.]|\b(?:run|execute|terminal|shell|powershell|cmd|bash|files?|folder|directory|"
        r"create|make|mkdir|delete|remove|rm|rename|copy|move|mv|edit|modify|update|patch|replace|install|uninstall|upgrade|"
        r"restart|stop|close|shutdown|clean|zip|unzip|compress|build|compile|deploy|sync|push|pull|commit|clone|"
        r"debug|troubleshoot|diagnose|check|verify|find|search|grep|ping|curl|wget|git|npm|pip|uv|cargo|python|node|docker|ollama|"
        r"cpu|gpu|ram|vram|disk|storage|hardware|specs?|version|ports?|"
        r"desktop|open|launch|window|process(?:es)?|kill|focus|minimize|maximize|screenshot|clipboard|notify|hotkey|"
        r"list|inspect|analy[sz]e|scan|audit|test|target|repository|repo|"
        r"command|read|write|fix|capture|ctf|flag|solve|exploit|recon|attack|discover|decrypt|extract)\b", message, re.I))


def clean_reply(text: str) -> str:
    """Protocol directives are not user-visible answers or executed tasks."""
    text = re.sub(r"<think>[\s\S]*?(?:</think>|$)", "", text, flags=re.I).strip()
    text = _strip_dsml_markup(text)
    call = _extract_tool_call(text)
    if call and call.get("tool") in {"note", "finish"}:
        return str(call.get("message") or call.get("reason") or "").strip()
    return text


_runtime_stream_sink = None


def set_runtime_stream_sink(sink) -> None:
    """Attach an optional runtime StreamManager so deltas/steps also publish sequenced runtime events."""
    global _runtime_stream_sink
    _runtime_stream_sink = sink
    try:
        from ccode.runtime.events import set_active_stream_manager
        set_active_stream_manager(sink)
    except Exception:
        pass


def _progress_delta(cid: str, text: str | dict[str, Any]) -> None:
    entry = _chat_progress.setdefault(cid, {"steps": [], "ts": time.time()})
    entry.setdefault("deltas", []).append(text)
    sink = _runtime_stream_sink
    if sink is not None and cid and sink.active_state(cid) is not None:
        try:
            if isinstance(text, dict):
                if "codexPhase" in text:
                    sink.mark_phase(cid, str(text["codexPhase"]))
                elif "phase" in text:
                    sink.mark_phase(cid, str(text["phase"]))
                elif text.get("ack"):
                    sink.mark_phase(cid, "waiting")
                elif "text" in text and not text.get("reset"):
                    sink.emit_delta(cid, str(text["text"]))
            elif isinstance(text, str) and text:
                sink.emit_delta(cid, text)
        except Exception:
            pass
    _notify_progress(cid)


def _progress_reset(cid: str) -> None:
    if not cid:
        return
    entry = _chat_progress.setdefault(cid, {"steps": [], "ts": time.time()})
    entry.setdefault("deltas", []).append({"reset": True})
    _notify_progress(cid)


def _is_dodge(answer: str) -> bool:
    """True when the reply greets/deflects instead of answering.

    The classic weak-model failure after a tool call: the data is sitting in
    the transcript but the model closes with "你好！请问你需要我做什么？" —
    a fresh-start greeting that ignores both the question and the results.
    """
    text = (answer or "").strip()
    if not text or len(text) > 160:
        return False
    return bool(re.search(
        r"你好[！!。]?|请问你需要|需要我(做|帮)什么|请告诉我你需要|"
        r"我能(帮|为)你(做|做点)什么|请提供|怎么(才|可)以帮|hello[!。]? *$",
        text, re.I))


def _is_advice_deflection(answer: str, user_message: str, steps: list[dict]) -> bool:
    """True when an agent with tools refuses to act and instead tells the user to run commands manually."""
    if steps:
        return False
    reply = (answer or "").strip()
    msg = (user_message or "").strip()
    if not reply or not msg:
        return False
    # Never interfere when the user explicitly asked for an explanation, guide, or no execution.
    if re.search(
        r"不要|不用|先别|仅(?:解释|说明)|只(?:解释|说明)|原理|概念|教程|给(?:我)?(?:个)?建议|有什么建议|"
        r"\b(?:explain|how\s+to|tutorial|guide|suggest|recommend|don't|do\s+not|without\s+running)\b",
        msg, re.I,
    ):
        return False
    if re.search(r"怎么|如何", msg) and not re.search(r"帮我|替我|给我|请(?:你)?(?:帮|执行|运行|查|修|改|排查|解决|建|删|开|关)", msg):
        return False
    # Pattern 1: false incapability ("I cannot directly access your computer / files / terminal...")
    if re.search(
        r"(?:我无法|我不能|没办法|无法直接|没有权限)(?:直接)?(?:访问|查看|读取|操作|执行|运行|修改|控制|获取|检查|删除|创建)(?:您|你)?的?"
        r"(?:电脑|本机|系统|文件|文件夹|本地|终端|窗口|进程|硬件|配置|环境|设备)|"
        r"\b(?:i\s+cannot|i\s+can't|unable\s+to|do\s+not\s+have\s+access\s+to|don't\s+have\s+access\s+to)"
        r"\s+(?:directly\s+)?(?:access|read|view|inspect|run|execute|modify|control|delete|create)"
        r"\s+(?:your\s+)?(?:computer|machine|system|local|files?|folders?|terminal|hardware|pc)\b",
        reply, re.I,
    ):
        return True
    # Pattern 2: DIY shell / manual-steps deflection instead of executing the task
    if re.search(
        r"(?:您?可以|请|建议您?)(?:运行|执行|输入)以下命令|"
        r"(?:请|您?可以|建议您?)(?:打开|在).{0,16}(?:命令提示符|终端|PowerShell|CMD|控制台|任务管理器|资源管理器).{0,20}(?:输入|运行|执行|查看|点击)|"
        r"(?:要|想要|如需|为了)(?:查看|获取|检查|完成|创建|新建|删除|关闭|修改|排查|解决|打开|重启).{0,24}(?:您?可以|请|建议).{0,12}(?:运行|执行|输入|使用|打开)|"
        r"(?:您?可以|请)按以下步骤(?:操作|执行|手动)|"
        r"\b(?:you\s+can|please)\s+(?:run|execute|type|open)\s+(?:the\s+following\s+)?(?:command|commands|terminal|cmd|powershell|command\s+prompt)\b",
        reply, re.I,
    ):
        return True
    return False


def _reasoning_text(text: str) -> str:
    """The prose a model writes around its JSON tool call — its 'thinking'.

    Weak models usually emit bare JSON (no reasoning) or code blocks before a
    tool call; strip fenced code blocks, XML think tags, and JSON tool payloads.
    """
    t = (text or "").strip()
    if not t:
        return ""
    t = re.sub(r"</?think>", " ", t, flags=re.I)
    t = re.sub(r"```[\s\S]*?(?:```|$)", " ", t)
    t = re.sub(r'\{\s*"tool"\s*:[\s\S]*$', " ", t)
    t = t.strip()
    if t.startswith("{"):
        try:
            json.loads(t)
            return ""
        except (json.JSONDecodeError, ValueError):
            if '"tool"' in t:
                return ""
    t = re.sub(r"\s+", " ", t).strip("` \t\r\n")
    return t[:400]


# Live progress for the harness UI: the frontend polls /api/chat/progress
# while /api/chat is in flight so 思考/运行命令 rows stream in as they happen
# instead of appearing once the whole turn finished.
_chat_progress: dict[str, dict] = {}
_chat_progress_events: dict[str, asyncio.Event] = {}
_CHAT_PROGRESS_TTL = 600.0


def _progress_waiter(cid: str) -> asyncio.Event:
    ev = _chat_progress_events.get(cid)
    if ev is None:
        ev = asyncio.Event()
        _chat_progress_events[cid] = ev
    return ev


def _notify_progress(cid: str) -> None:
    ev = _chat_progress_events.get(cid)
    if ev is not None:
        ev.set()


def _progress_add(cid: str, step: dict) -> None:
    from ccode.task_studio import active_task
    current = active_task.get()
    if current:
        current[0].event(current[1], step)
    entry = _chat_progress.get(cid)
    if entry is None:
        now = time.time()
        for key, value in list(_chat_progress.items()):
            if now - value.get("ts", 0.0) > _CHAT_PROGRESS_TTL:
                _chat_progress.pop(key, None)
                _chat_progress_events.pop(key, None)
        entry = _chat_progress.setdefault(cid, {"steps": [], "ts": now})
    entry["steps"].append(step)
    entry["ts"] = time.time()
    sink = _runtime_stream_sink
    if sink is not None and cid:
        try:
            if step.get("type") == "context" and hasattr(sink, "emit_context"):
                sink.emit_context(cid, step)
            elif sink.active_state(cid) is not None:
                if step.get("type") in {"think", "reasoning"}:
                    sink.emit_reasoning(
                        cid,
                        str(step.get("output") or step.get("summary") or ""),
                        key=str(step.get("id") or "thought"),
                    )
                else:
                    sink.emit_step(cid, step)
        except Exception:
            pass
    _notify_progress(cid)


def _progress_done(cid: str) -> None:
    entry = _chat_progress.get(cid)
    if entry is not None:
        entry["done"] = True
        entry["ts"] = time.time()
    _notify_progress(cid)


def _is_think(step: dict) -> bool:
    return step.get("type") in {"think", "reasoning", "steer"}


def _tool_schemas(descriptions: list[dict[str, object]]) -> list[dict[str, object]]:
    """Turn the tool catalogue into deterministic Ollama/OpenAI-style function schemas (Prompt Cache friendly)."""
    schemas: list[dict[str, object]] = []
    ordered_descs = sorted(
        (d for d in (descriptions or []) if isinstance(d, dict)),
        key=lambda d: str(d.get("tool") or ""),
    )
    for desc in ordered_descs:
        name = str(desc.get("tool") or "")
        if not name or name in {"finish", "note"}:
            continue
        props: dict[str, object] = {"reason": {"type": "string"}}
        example = desc.get("args") if isinstance(desc.get("args"), dict) else {}
        for key, value in sorted(example.items(), key=lambda kv: kv[0]):
            kind = "array" if isinstance(value, list) else _PROP_TYPES.get(key)
            if kind is None:
                if isinstance(value, bool):
                    kind = "boolean"
                elif isinstance(value, int):
                    kind = "integer"
                elif isinstance(value, float):
                    kind = "number"
                elif isinstance(value, list):
                    kind = "array"
                elif isinstance(value, dict):
                    kind = "object"
                else:
                    kind = "string"
            prop_schema: dict[str, object] = {"type": kind}
            if key == 'edits':
                prop_schema['items'] = {
                    'type': 'object',
                    'properties': {'old_text': {'type': 'string'}, 'new_text': {'type': 'string'}},
                    'required': ['old_text', 'new_text'],
                }
            elif key in {'sections', 'sheets', 'slides', 'operations'}:
                prop_schema['items'] = {'type': 'object'}
            elif key == 'rows':
                prop_schema['items'] = {'type': 'array', 'items': {'type': 'string'}}
            elif kind == "array":
                item_type = "integer" if value and isinstance(value[0], int) else ("object" if value and isinstance(value[0], dict) else "string")
                prop_schema['items'] = {"type": item_type}
            props[key] = prop_schema
        schemas.append({"type": "function", "function": {
            "name": name,
            "description": str(desc.get("description") or "")[:600],
            "parameters": {"type": "object", "properties": props,
                           "required": ["reason"]}}})
    return schemas


_LS_LINE = re.compile(
    r"^([dlbcps-][rwxStTs-]{9})[@+]?\s+\d+\s+\S+\s+\S+\s+([\d,]+)\s+"
    r"((?:[A-Z][a-z]{2}|\d{1,2}月?)\s+\d{1,2}\s+(?:[\d:]{4,5}|\d{4})|\d{4}-\d{2}-\d{2}\s+[\d:]+)\s+(.+)$")

_PS_LS_DIR_LINE = re.compile(
    r"^([dl][a-z-]{4,5})\s+\S+\s+\d{1,2}:\d{2}(?:\s*[AP]M)?\s+(.+)$")

_PS_LS_FILE_LINE = re.compile(
    r"^(-[a-z-]{4,5})\s+\S+\s+\d{1,2}:\d{2}(?:\s*[AP]M)?\s+(\d+)\s+(.+)$")


def _parse_ls(steps: list[dict[str, object]]):
    """(command, folders, files) for the last `ls` step, or None."""
    last = next((s for s in reversed(steps)
                 if s.get("tool") == "terminal_run" and s.get("output")), None)
    if not last:
        return None
    command = str(last.get("summary") or "")
    if not re.match(r"^(?:LC_ALL=\S+\s+)?(?:ls|dir|Get-ChildItem)\b", command.lstrip(), re.I):
        return None
    folders: list[str] = []
    files: list[tuple[str, int]] = []
    for line in str(last["output"]).splitlines():
        stripped = line.strip()
        match = _LS_LINE.match(stripped)
        if match:
            mode, size, _when, name = match.groups()
            name = name.strip()
            if name in (".", ".."):
                continue
            if mode.startswith("d"):
                folders.append(name)
            else:
                files.append((name, int(size.replace(",", "") or 0)))
            continue
        ps_dir = _PS_LS_DIR_LINE.match(stripped)
        if ps_dir:
            name = ps_dir.group(2).strip()
            if name and name not in (".", ".."):
                folders.append(name)
            continue
        ps_file = _PS_LS_FILE_LINE.match(stripped)
        if ps_file:
            size, name = ps_file.group(2), ps_file.group(3).strip()
            if name and name not in (".", ".."):
                files.append((name, int(size or 0)))
    if not folders and not files:
        return None
    return command, folders, files


def directory_result(steps: list[dict[str, object]]) -> dict | None:
    parsed = _parse_ls(steps)
    if not parsed:
        return None
    command, folders, files = parsed
    return {"command": command, "title": "桌面文件" if "Desktop" in command else "目录内容",
            "folders": folders, "files": [{"name": name, "size": size} for name, size in files],
            "total": len(folders) + len(files)}


def _format_ls_answer(steps: list[dict[str, object]], chinese: bool) -> str:
    """Render a `ls` result as a clean file list.

    Deterministic synthesis for the most common OS request ("列出某目录的文件"):
    small local models either dump raw JSON or answer something unrelated, while
    the data is right there in the tool output — parse it instead of hoping.
    """
    parsed = _parse_ls(steps)
    if not parsed:
        return ""
    command, folders, files = parsed
    total = len(folders) + len(files)
    if chinese:
        head = (f"`{command}` 的结果：共 {total} 项（{len(folders)} 个文件夹，"
                f"{len(files)} 个文件）")
    else:
        head = (f"`{command}` — {total} entries "
                f"({len(folders)} folders, {len(files)} files)")
    lines = [head, ""]
    for name in folders:
        lines.append(f"- 📁 {name}/")
    for name, size in files:
        if size >= 1024 * 1024:
            label = f"{size / 1024 / 1024:.1f} MB"
        elif size >= 1024:
            label = f"{size / 1024:.0f} KB"
        else:
            label = f"{size} B"
        lines.append(f"- 📄 {name} ({label})")
    return "\n".join(lines)


def _ls_covered(answer: str, steps: list[dict[str, object]],
                 strict: bool = False) -> bool:
    """True when the model's reply actually enumerates the listed entries.

    strict=True (the user asked to list everything) requires the bulk of the
    entries to appear — a reply that names 4 of 58 files is not a list.
    """
    parsed = _parse_ls(steps)
    if not parsed:
        return True
    _command, folders, files = parsed
    names = folders + [name for name, _size in files]
    if not names:
        return True
    text = answer or ""
    hits = sum(1 for name in names if name in text)
    if strict:
        return hits >= max(3, int(len(names) * 0.6))
    return hits >= min(3, len(names))


def is_schema_or_tutorial_dump(text: str) -> bool:
    """True when the model dumped tool-schema templates or told the user to run `ls`."""
    t = (text or "").strip()
    if not t:
        return False
    if re.search(r'"arguments"\s*:\s*\{[^}]*:\s*"(?:string|integer|boolean|object|array)"', t):
        return True
    if re.search(r'以下是列出的函数调用|以下是可用的(?:工具|函数)(?:调用)?', t):
        return True
    if re.search(r'(?:你可以使用以下命令|可以运行以下命令|you can (?:use|run)(?: the)? command).*?ls\s+~', t, re.S | re.I):
        return True
    return False


def _answer_unusable(answer: str, steps: list[dict[str, object]]) -> bool:
    """True when the reply cannot be shown to a human (raw JSON / empty / dodging)."""
    text = (answer or "").strip()
    if not text:
        return True
    if is_schema_or_tutorial_dump(text):
        return True
    if steps and _is_dodge(text):
        return True                  # greeting instead of an answer
    stripped = text.strip("`").strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            json.loads(stripped)
            return True                      # raw data dump, not an answer
        except (json.JSONDecodeError, ValueError):
            pass
    if re.search(r'"files"\s*:', text) or re.search(r'"arguments"\s*:', text):
        return True                          # half-formatted JSON blob
    return _needs_data_rewrite(text, steps)


def _tool_synthesised_answer(steps: list[dict[str, object]], chinese: bool) -> str:
    """Best deterministic answer we can build from the tool output itself."""
    return _format_ls_answer(steps, chinese) or _raw_output_answer(steps, chinese)


_TOOL_META_LINE_RE = re.compile(
    r"(?m)^\s*(?:\[exit\s+-?\d+[^\]]*\]|\[Archived output:[^\]]*\])\s*$"
)


def _strip_tool_output_meta(raw: str) -> str:
    """Remove terminal harness echo/footer boilerplate so checks inspect real output."""
    lines = _TOOL_META_LINE_RE.sub("", raw or "").splitlines()
    if lines and lines[0].startswith("$ "):
        lines = lines[1:]
    return "\n".join(lines).strip()


def _needs_data_rewrite(answer: str, steps: list[dict[str, object]]) -> bool:
    """True when a tool returned real data but the answer just says "done".

    Small local models love closing with "已列出" after a successful `ls`. The
    user never sees tool output, so that answer carries no information — we ask
    once for a self-contained rewrite instead of shipping it.
    """
    text = (answer or "").strip()
    if not text:
        return True
    outputs = [_strip_tool_output_meta(str(s.get("output") or "")) for s in steps
               if s.get("tool") not in {"finish", "host_folder_read", "project_file_read", "project_file_write"} and not _is_think(s)]
    if not outputs:
        return False
    blob = "\n".join(o for o in outputs if o)
    if len(blob) < 300:
        return False                      # nothing substantial to repeat
    if len(text) >= 600 or text.count("\n") >= 12:
        return False                      # already a substantial answer
    # Coverage check: a real answer echoes distinctive tokens from the output
    # (file names, hosts, numbers). An answer that shares none of them is either
    # dodging ("请提供路径") or talking about something else entirely.
    tokens = [t for t in re.split(r"[\s/\\|:,;'\"()\[\]{}·]+", blob) if len(t) >= 4]
    uniq = list(dict.fromkeys(tokens))[:300]
    hits = sum(1 for t in uniq if t in text)
    if len(text) < 40:
        return True                      # too short to carry any finding
    return len(uniq) >= 8 and hits == 0


def _raw_output_answer(steps: list[dict[str, object]], chinese: bool) -> str:
    """Last-resort answer: hand the user the tool output verbatim.

    Used only when the model refuses to include the data it just received. Raw
    output is honest and verifiable — far better than a fabricated or empty
    summary — and it is exactly what the user asked to see.
    """
    last = next((s for s in reversed(steps)
                 if s.get("tool") != "finish" and s.get("output")), None)
    if not last:
        return ""
    body = _strip_tool_output_meta(str(last["output"])) or str(last["output"]).strip()
    if len(body) > 4000:
        body = body[:4000] + ("\n…（已截断，" if chinese else "\n…(truncated, ") + \
            ("完整输出可在右侧产出面板查看）" if chinese else "see the outputs panel)")
    cmd = str(last.get("summary") or "").strip()
    head = (f"`{cmd}` 的执行结果：" if chinese else f"Result of `{cmd}`:")
    return f"{head}\n\n```\n{body}\n```"


_PLACEHOLDER_BULLET_RE = re.compile(
    r"^(?:文件|文档|目录|文件夹|项目|示例|测试|file|folder|dir|item|doc|example|sample|test)[\s_-]*\d+(?:\.[a-z0-9]+)?$",
    re.I,
)


def _looks_ungrounded(answer: str, steps: list[dict[str, object]]) -> bool:
    """True when the reply invents placeholder list items after a data-less tool call.

    Only checks turns that actually invoked non-think tools and either called a
    status-only tool (`terminal_list`) without listing real data, or emitted
    obvious fabricated placeholder names ("文件1 / 文件2 / file1"). Never rejects
    normal prose explanations, plans, or checklists.
    """
    real_steps = [s for s in steps if s.get("tool") != "think" and not _is_think(s)]
    if not real_steps:
        return False
    text = answer or ""
    bullets = [line.strip().lstrip("-*•0123456789. ").strip()
               for line in text.splitlines()
               if line.strip().startswith(("-", "*", "•"))]
    bullets = [b for b in bullets if len(b) >= 2]
    if len(bullets) < 3:
        return False
    blob = "\n".join(str(s.get("output") or "") for s in real_steps)
    used_only_status = all(s.get("tool") == "terminal_list" for s in real_steps)
    placeholder_hits = sum(1 for b in bullets if _PLACEHOLDER_BULLET_RE.match(b))
    if not used_only_status and placeholder_hits < 2:
        return False
    if len(blob) < 120:
        return True                     # no data at all to ground on
    hits = sum(1 for b in bullets if b and b in blob)
    return hits == 0


_FAKE_PRIOR_TAG_RE = re.compile(r"(?im)(?:^|\n)\s*\[Prior tool output[^\]]*\]")
_FAKE_TOOL_RESULT_RE = re.compile(
    r"(?im)(?:^|\n|\s)Tool result(?:\s+for\s+[a-zA-Z0-9_]+)?\s*(?:\(\s*ok\s*=\s*(?:True|False)\b|[:：]\s*(?:Tool result|Command:|Output:))"
)
_FAKE_EXIT_META_RE = re.compile(r"(?i)\[exit\s+-?\d+\s*·\s*\d+\s*ms\s*·\s*cwd\s+[^\]]+\]")
_FAKE_ARCHIVED_OUT_RE = re.compile(r"(?i)\[Archived output:\s*tool_output_read\([^\]]*\]")
_FAKE_SPEAKER_LINE_RE = re.compile(r"(?m)(?:^|\n)\s*(?:CCode|ccode)\s*[:：]\s*(?=\n|$)")


def _looks_like_fabricated_tool_transcript(text: str) -> bool:
    """True when a model writes fake harness tool-output transcripts in plain text instead of calling tools."""
    s = str(text or "")
    if not s.strip():
        return False
    if _FAKE_PRIOR_TAG_RE.search(s):
        return True
    if _FAKE_TOOL_RESULT_RE.search(s):
        return True
    if _FAKE_ARCHIVED_OUT_RE.search(s):
        return True
    if _FAKE_EXIT_META_RE.search(s) and (
        "Command:" in s or "Output:" in s or _FAKE_SPEAKER_LINE_RE.search(s) or re.search(r"(?i)\btool result\b", s)
    ):
        return True
    if _FAKE_SPEAKER_LINE_RE.search(s) and (
        re.search(r"(?im)^\s*(?:Command|Output)\s*:", s) or _FAKE_EXIT_META_RE.search(s)
    ):
        return True
    return False


def _sanitize_historical_text(text: str) -> str:
    """Strip internal harness transcript markers from historical messages before re-sending to the LLM."""
    s = str(text or "").strip()
    if not s:
        return ""
    s = _strip_dsml_markup(s)
    s = _FAKE_PRIOR_TAG_RE.sub("\n", s)
    s = re.sub(
        r"(?im)(?:^|\s)Tool result(?:\s+for\s+[a-zA-Z0-9_]+)?\s*(?:\([^)\n]*\)|[:：])?[ \t]*\n?",
        "\n",
        s,
    )
    s = re.sub(r"(?im)^[ \t]*Command:[ \t]*[^\n]*\n?", "", s)
    s = re.sub(r"(?im)^[ \t]*Output:[ \t]*\n?", "", s)
    s = _FAKE_ARCHIVED_OUT_RE.sub("", s)
    s = _FAKE_EXIT_META_RE.sub("", s)
    s = _FAKE_SPEAKER_LINE_RE.sub("\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _strip_fabricated_tool_transcript(text: str) -> str:
    """Best-effort last-resort removal of fabricated tool transcript prefix if retries are exhausted."""
    s = str(text or "").strip()
    if not _looks_like_fabricated_tool_transcript(s):
        return s
    # If the model appended a real summary after the last fake CCode:/[exit ...] block, keep that tail.
    matches = list(re.finditer(r"(?m)(?:(?:^|\n)\s*(?:CCode|ccode)\s*[:：]\s*|\[exit\s+-?\d+\s*·\s*\d+\s*ms[^\]]*\]\s*(?:\[Archived output:[^\]]*\]\s*)?(?:(?:CCode|ccode)\s*[:：]\s*)?)", s))
    if matches:
        tail = s[matches[-1].end():].strip()
        if tail and not _looks_like_fabricated_tool_transcript(tail):
            return tail
    cleaned = _sanitize_historical_text(s)
    return cleaned or s


# Normalize only protocol tags; never feed arbitrary model text to an XML parser.
_DSML_TAG = re.compile(
    r"<\s*(/?)\s*(?:(?:[|｜]\s*)+dsml\s*(?:[|｜]\s*)+)?"
    r"(function_calls|calls|invoke|parameter|tool_call)(?=\s|>|$)", re.I)
_DSML_START = re.compile(r"<\s*/?\s*(?:[|｜]|(?:function_calls|calls|invoke|parameter|tool_call)\b)", re.I)
_DSML_OPEN = re.compile(r"<(calls|function_calls|tool_call)>", re.I)
_INVOKE = re.compile(r"""<invoke\s+name\s*=\s*["']([\w.-]+)["']\s*>(.*?)</invoke>""", re.S)
_PARAM = re.compile(r"""<parameter\s+name\s*=\s*["']([\w.-]+)["'](?:\s+string\s*=\s*["'](true|false)["'])?\s*>(.*?)</parameter>""", re.S)


def _protocol_offset(text: str, *, streaming=False) -> int:
    match = _DSML_START.search(text)
    if match:
        return match.start()
    pos = text.rfind("<")
    if pos >= 0:
        tail = text[pos + 1:].lstrip().lstrip("/").lstrip().lower()
        if (tail or streaming) and any(t.startswith(tail) for t in
                ("function_calls", "calls", "invoke", "parameter", "tool_call")):
            return pos
    return len(text)


def _normalize_protocol(text):
    return _DSML_TAG.sub(lambda m: "<" + m[1] + m[2].lower(), text).replace("<tool_call >", "<tool_call>")


def _strip_dsml_markup(text: str) -> str:
    if "<" not in text:
        return text
    s = _normalize_protocol(text)
    s = re.sub(r"<(function_calls|calls|tool_call|invoke|parameter)\b[^>]*>.*?</\1\s*>", "", s, flags=re.S)
    return s[:_protocol_offset(s)].strip()


def _extract_dsml_tool_calls(text: str) -> list[dict[str, object]]:
    from html import unescape
    if "<" not in text or len(text) > 1_000_000:
        return []
    s = _normalize_protocol(text)
    start = _protocol_offset(s)
    if start == len(s) or "`" in s[:start] or "<think" in s[:start].lower():
        return []
    # Consume the complete envelope. Never act on partial, quoted or malformed batches.
    rest = s[start:].strip()
    calls = []
    while rest:
        wrapper = _DSML_OPEN.match(rest)
        if wrapper:
            body, end, rest = rest[wrapper.end():].partition(f"</{wrapper[1]}>")
            if not end:
                return []
            rest = rest.strip()
            body = body.strip()
            if wrapper[1] == "tool_call" and body.startswith("{"):
                try:
                    obj = json.loads(body)
                except ValueError:
                    return []
                data = _extract_json_call(body) if isinstance(obj, dict) else None
                if not data or not isinstance(data.get("tool"), str) or {"approved", "call_id"} & data.keys():
                    return []
                data.setdefault("reason", "调用 " + data["tool"])
                calls.append(data)
                continue
        else:
            body, rest = rest, ""
        if not body:
            return []
        while body:
            invoke = _INVOKE.match(body)
            if not invoke:
                return []
            call = {"tool": invoke[1]}
            args = invoke[2].strip()
            while args:
                m = _PARAM.match(args)
                if not m or m[1] in call or m[1] in {"approved", "call_id"}:
                    return []
                value = unescape(m[3])
                if m[2] == "false":
                    try:
                        value = json.loads(value)
                    except ValueError:
                        return []
                call[m[1]] = value
                args = args[m.end():].strip()
            call.setdefault("reason", "调用 " + invoke[1])
            calls.append(call)
            body = body[invoke.end():].strip()
    return calls


def _extract_tool_calls(text: str) -> list[dict[str, object]]:
    if _DSML_START.search(text or ""):
        return _extract_dsml_tool_calls(text)
    call = _extract_json_call(text)
    return [call] if call else []


def _extract_tool_call(text: str) -> dict[str, object] | None:
    calls = _extract_tool_calls(text)
    return calls[0] if calls else None


def normalize_tool_message(message, tools, field="content"):
    """Text fallback may use only functions explicitly offered for this turn."""
    import uuid
    text = message.get(field) or ""
    if not isinstance(text, str) or not _DSML_START.search(text):
        return
    message[field] = _strip_dsml_markup(text)
    if message.get("tool_calls") or not tools:
        return
    names = {t.get("function", {}).get("name") for t in tools}
    calls = _extract_dsml_tool_calls(text)
    if calls and all(c["tool"] in names for c in calls):
        message["tool_calls"] = [
            {"type": "function", "id": "call_" + uuid.uuid4().hex,
             "function": {"name": c["tool"], "arguments": json.dumps(
                 {k: v for k, v in c.items() if k != "tool"}, ensure_ascii=False)}}
            for c in calls
        ]


def _extract_json_call(text: str) -> dict[str, object] | None:
    """Pull a JSON tool call out of a model reply (fenced block or bare object).

    Accepts both shapes models produce:
      {"tool": "terminal_run", "reason": "...", "command": "ls"}
      {"name": "terminal_run", "arguments": {"reason": "...", "command": "ls"}}
    """
    stripped = (text or "").strip()
    if not stripped or "{" not in stripped:
        return None
    candidates: list[dict[str, object] | str] = []
    for fence in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.S):
        candidates.append(fence)
    if stripped.startswith("{") and stripped.endswith("}"):
        candidates.append(stripped)
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(stripped):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(stripped, idx)
            if isinstance(obj, dict):
                candidates.append(obj)
        except (json.JSONDecodeError, ValueError):
            continue
    for candidate in candidates:
        if isinstance(candidate, dict):
            data = candidate
        else:
            try:
                data = json.loads(candidate)
            except (json.JSONDecodeError, ValueError):
                continue
        if not isinstance(data, dict):
            continue
        if "tool" in data:
            return data
        # Ollama/OpenAI style written as text: {"name": ..., "arguments": {...}}
        if isinstance(data.get("name"), str) and isinstance(data.get("arguments"), dict):
            args = data["arguments"]
            if args and all(isinstance(v, str) and v in {"string", "integer", "boolean", "object", "array", "number"} for v in args.values()):
                continue
            return {"tool": data["name"], **args}
    return None

# Supplemental user instructions awaiting the next safe model boundary.
_chat_steering: dict[str, list[str]] = {}

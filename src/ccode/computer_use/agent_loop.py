"""Bounded automation with one authorized foreground window at a time."""
from __future__ import annotations

import asyncio
import re
import secrets
import tempfile
import threading
import time
from contextlib import nullcontext
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from .feedback import Receipt, geometry
from .adapter import (
    is_sensitive_control,
    is_sensitive_ocr_text,
    is_text_editor_spec,
    match_catalog_app_prefix,
    resolve_app_spec,
    window_matches_app,
)
from .safety import classify_action_risk, normalize_hotkey_keys

if TYPE_CHECKING:
    from .visual import VisualTarget

_DESKTOP = threading.Lock()
MAX_ACTIONS = 8
IMAGE_PROVIDERS = {"ollama", "custom", "openai", "codex", "gemini", "claude"}
PLANNER_PROVIDERS = IMAGE_PROVIDERS | {"deepseek", "groq"}
_DIGIT_COUNT = re.compile(
    r"\b(?:return|answer|report|output)\s+only\s+(?:(?:the|its)\s+)?"
    r"(two|three|four|five|six|seven|eight|nine|ten|[2-9]|1[0-2])[- ]digits?\b"
    r"|[仅只](?:返回|输出|回答)\s*([二三四五六七八九十]|[2-9]|1[0-2])\s*位数字", re.I)


def expected_digits(goal: str) -> int | None:
    match = _DIGIT_COUNT.search(goal)
    if not match:
        return None
    token = (match[1] or match[2]).lower()
    if token.isdigit():
        return int(token)
    words = "two three four five six seven eight nine ten".split() if match[1] else "二三四五六七八九十"
    return words.index(token) + 2


_SHOT = re.compile(r"^(?:(?:请|帮我|给我|对|为|一下|当前|这个|已授权|目标|窗口|屏幕|桌面|应用|进行|拍个|来个|截个图|截张图|截个屏|截图|截屏|截一张图|截一张|预览|我看看|给我看看|给我看|看看|看下|[，。！\s])+|(?:please )?(?:take |capture )?(?:a )?screenshot(?: of (?:the )?(?:current )?(?:window|screen))?[.!]?)$", re.I)
_DESKTOP_PREFIX = re.compile(r"^@(?:computer\b|电脑操控)\s*[:：]?\s*", re.I)
_LAUNCH_APP = re.compile(
    r"(?:^|[\s，,。；;])(?:请|帮我|给我|先)?(?:打开|启动|(?P<run>运行)|拉起|(?:open|launch)(?=\s))\s*(?:一下)?\s*"
    r"(?P<app>[A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff ._+-]{0,36})",
    re.I,
)
_LAUNCH_MODIFIER = re.compile(
    r"^(?:(?:"
    r"(?:系统|电脑|本机|Windows|Win(?:dows)?\s*1[01]|macOS|Mac|苹果)(?:自带|内置|默认|里|上)?的|"
    r"(?:系统|电脑|本机|Windows|Win(?:dows)?\s*1[01]|macOS|Mac|苹果)(?:自带|内置|默认|里|上)|"
    r"本机|"
    r"(?:自带|内置|默认|桌面上?)的|"
    r"(?:the\s+)?(?:system|built-?in|default|native)\s+"
    r")\s*)+",
    re.I,
)
_LAUNCH_TAIL_BOUNDARY = re.compile(
    r"^(?:$|[\s，,。；;：:！!？?、]|"
    r"(?:并|并且|然后|接着|继续|再|后|帮我|给我|来|去|在|把|用|截个图|截张图|截个屏|截图|截屏|截一张图|"
    r"我看看|给我看|看看|看下|看一下|查|查看|查询|搜一下|搜索|播放|暂停|下一首|上一首|切歌|选择|选中|"
    r"输入(?!法)|键入|点击|点一下|双击|右键|填写|写(?!字板)|写作|创作|撰写|起草|生成|新建|记录|记下|编辑|粘贴|画|算|计算|"
    r"关闭|最小化|最大化|返回|确认|取消|打开菜单|保存|存为|存成|登录|登陆))",
    re.I,
)
_LAUNCH_NON_APPS = re.compile(
    r"^(?:文件|文件夹|目录|项目|代码|网页|链接|地址|路径|设置面板|控制台|侧边栏|右侧栏|这个|那个|当前|窗口|屏幕|一下|一个|某|"
    r"服务|后端|前端|服务器|开发服务器|本地服务|后台|进程|终端|子代理|代理|内建浏览器|内置浏览器|"
    r"file|folder|dir|project|code|url|link|server|service|backend|frontend|dev\s+server|daemon|subagent)$"
    r"|\.(?:py|js|ts|tsx|jsx|json|md|txt|html|css|docx?|xlsx?|pptx?|pdf|png|jpe?g|zip|yml|yaml|toml|rs|go|java|c|cpp|h|sh|ps1)$",
    re.I,
)
_OBSERVE_ANALYSIS = re.compile(r"分析|描述|读取|识别|总结|检查|看看.{0,6}什么|看下.{0,6}什么|显示什么|内容是什么|describe|read|analyze|inspect", re.I)
_QUESTION = re.compile(
    r"怎么|如何|为什么|原理|实现|写代码|示例|不要|不用|别(?:再|操作|点击|输入|截图|截屏|滚动|打开|启动|播放|暂停|搜索|选择|关闭)|禁止|解释|教程|代码中|"
    r"(?:编写|开发|优化|修复|重构|设计|写个|写一个).*(?:代码|功能|组件|脚本|界面|按钮|事件|截图|滚动)|"
    r"\b(?:how (?:to|do|can)|do not|don't|never|explain|implement|example|write (?:a |the )?(?:script|code))\b", re.I)
_ACT = re.compile(r"点击|单击|点开|点一下|双击|右键|按下|快捷键|热键|滚动(?!条)|向[上下]滚|输入(?!框|法|参数|输出)|填写|键入|\b(?:click|double[- ]?click|scroll|type\s|fill|hotkey|shortcut)\b", re.I)
_LOOK = re.compile(r"截图|截屏|截个图|截张图|截个屏|截一张图|(?:查看|看看|看下|看一下|描述|读取|识别|分析|检查).{0,14}(?:窗口|屏幕|界面|桌面)|(?:屏幕|窗口|界面).{0,10}(?:什么|显示|内容)|screenshot|(?:look at|inspect|describe|read|see).{0,20}(?:window|screen|interface)", re.I)
_HANDOFF = re.compile(r"登录|登陆|注册|发送|发布|确认订单|购买|支付|付款|转账|\b(?:log\s*in|sign\s*in|send|post|publish|buy)\b", re.I)
_SWITCH = re.compile(r"切换到|切换至|切到|转到|再到|再去|然后在|再在|跨应用|\bswitch to\b|\bthen (?:in|go to)\b", re.I)
_COMPOSE_FOLLOWUP = re.compile(
    r"^(?:[\s，,。；;]|请|帮我|给我|然后|接着|继续|并且|并|再|后|先|来|去|在(?:里面|其中|里)?|"
    r"(?:and|then|to|please)\b)*"
    r"(?:写作|撰写|创作|起草|生成|记录|记下|写(?!字板)|"
    r"(?:write|compose|draft|create)\b)",
    re.I,
)
_LITERAL_INPUT_VERB = re.compile(r"输入(?!框|法|参数|输出)|键入|填写|复制公开文本|\b(?:type|fill)\s", re.I)


def _extract_launch_match(message: str) -> tuple[str, int]:
    """Return (app_name, end_index_in_prefix_stripped_text) for an explicit launch instruction."""
    text = _DESKTOP_PREFIX.sub("", (message or "").strip())
    m = _LAUNCH_APP.search(text)
    if not m:
        return "", 0
    span_start = m.start("app")
    cand = m.group("app")
    lead_ws = len(cand) - len(cand.lstrip())
    cand = cand.lstrip()
    offset = span_start + lead_ws

    # Strip natural leading qualifiers such as "系统的" / "系统自带的" / "the system ".
    mod = _LAUNCH_MODIFIER.match(cand)
    if mod:
        cand = cand[mod.end():]
        offset += mod.end()

    # Prefer longest known catalog app prefix when followed by a clean boundary or action verb.
    raw = ""
    catalog_hit = match_catalog_app_prefix(cand)
    if catalog_hit is not None:
        matched, _ = catalog_hit
        rest = cand[len(matched):]
        if _LAUNCH_TAIL_BOUNDARY.match(rest):
            raw = matched.strip()

    if not raw:
        raw = cand.strip()
        # Trim trailing action verbs glued without space (e.g. "谷歌浏览器截个图", "Typora写一篇博客", "chrome and screenshot")
        raw = re.split(
            r"(?<=.)(?:并|然后|接着|再|后|帮我|给我|截个图|截张图|截个屏|截图|截屏|截一张图|我看看|给我看|看看|看下|\s+and\s+|\s+then\s+)",
            raw,
            maxsplit=1,
            flags=re.I,
        )[0].strip()
        raw = re.split(
            r"(?<=.)(?:搜一下|搜索|播放|暂停|下一首|上一首|切歌|选择|选中|输入(?!法)|键入|点击|点一下|双击|右键|填写|"
            r"写作|撰写|创作|起草|生成|记录|记下|粘贴|写一[篇段个封份首条句行字]|写个|写点|写些|写下|"
            r"写(?:文章|小说|故事|作文|诗|日记|笔记|报告|总结|邮件|草稿|内容|文案|方案|大纲|剧本|信)|"
            r"\s+(?:type|click|fill|write|compose|draft)\b)",
            raw,
            maxsplit=1,
            flags=re.I,
        )[0].strip()
        raw = re.split(r"(?<=[A-Za-z0-9])写(?!字板)", raw, maxsplit=1)[0].strip()

    app_end = offset + len(raw)
    # Don't turn a path or URL prefix into an app. Check the target only:
    # a later typing instruction may itself contain a path.
    if re.match(r":?[\\/]", text[app_end:]):
        return "", 0
    # "运行" is also used for shell commands and project tasks.
    if m.group("run") and resolve_app_spec(raw).get("uncatalogued"):
        return "", 0
    if not raw or raw == "菜单" or _LAUNCH_NON_APPS.search(raw):
        return "", 0
    return raw, app_end


def extract_launch_app(message: str) -> str:
    """Extract an explicitly requested application name from '打开 Chrome 截个图' / 'open notepad'."""
    return _extract_launch_match(message)[0]


_FOLLOWUP = re.compile(
    r"^(?:[\s，,。；;]|请|帮我|给我|然后|接着|继续|并且|并|再|后|先)*"
    r"(?:选择|选中|搜一下|搜索(?!框)|播放(?!列表|器)|暂停|下一首|上一首|切歌|关闭|最小化|最大化|返回|确认|取消|打开菜单)")


def is_editor_compose_goal(
    message: str,
    *,
    launch_app: str = "",
    launch_end: int = 0,
    authorized_app: str = "",
) -> bool:
    """Return True when the user asks to compose/draft free-form text in a plain-text editor."""
    text = _DESKTOP_PREFIX.sub("", (message or "").strip())
    if not text or _QUESTION.search(text) or _HANDOFF.search(text) or SECRET.search(text) or _SWITCH.search(text):
        return False
    if not launch_app and launch_end == 0:
        launch_app, launch_end = _extract_launch_match(text)
    if launch_app:
        if not is_text_editor_spec(resolve_app_spec(launch_app)):
            return False
        trailing = text[launch_end:]
    elif authorized_app:
        spec = resolve_app_spec(authorized_app.strip().removesuffix(".exe"))
        if not is_text_editor_spec(spec):
            return False
        trailing = text
    else:
        return False
    if not trailing.strip() or _LITERAL_INPUT_VERB.search(trailing):
        return False
    return bool(_COMPOSE_FOLLOWUP.match(trailing))


def _action_requested(text: str, app: str, *, followup: bool, launch_end: int | None = None) -> bool:
    if _ACT.search(text):
        return True
    trailing = text
    if app:
        if launch_end is None:
            _, launch_end = _extract_launch_match(text)
        trailing = text[launch_end:]
    if app and _COMPOSE_FOLLOWUP.match(trailing):
        return True
    return bool((app or followup) and _FOLLOWUP.match(trailing))


def intent(request, *, has_authorized_window=False, authorized_app: str = "") -> str:
    if (request.mode != "agent" or not request.use_tools or request.file_id or request.office_files
            or request.resume_task_id or request.approved_app):
        return ""
    text = request.message.strip()
    explicit = _DESKTOP_PREFIX.match(text)
    if explicit:
        text = text[explicit.end():].strip()
    if explicit and request.sandbox_mode == "computer_use" and RECOVER.fullmatch(text):
        return "recover"
    if not explicit and re.search(r"\b(?:sdk|api|openai|openpyxl|traceback|exception|debug|npm|pytest)\b|报错|堆栈|源代码|单元测试|修复.{0,6}bug|(?:打开|open\s+)\s*(?:[a-z]:|[./\\~]|\w+[/\\])", text, re.I):
        return ""
    if not text or _QUESTION.search(text):
        return ""
    locked = request.sandbox_mode == "computer_use" and has_authorized_window
    launch_app, launch_end = _extract_launch_match(text)
    editor_compose = is_editor_compose_goal(
        text,
        launch_app=launch_app,
        launch_end=launch_end,
        authorized_app=authorized_app if locked else "",
    )
    action = _action_requested(text, launch_app, followup=bool(explicit or locked), launch_end=launch_end) or editor_compose
    if locked and (_HANDOFF.search(text) or action):
        return "act"
    switching = _SWITCH.search(text) and (explicit or _ACT.search(text) or _LOOK.search(text)
                or re.search(r"窗口|应用|记事本|浏览器|\b(?:app|window|TextEdit|Notepad)\b", text, re.I))
    if not explicit and not (launch_app or switching or _ACT.search(text) or _LOOK.search(text)):
        return ""
    clear_desktop = bool(
        explicit or launch_app or switching or _LOOK.search(text)
        or re.search(r"窗口|屏幕|界面|按钮|button|window", text, re.I)
    )
    if request.sandbox_mode != "computer_use":
        if not clear_desktop:
            return ""
        # Codex-style auto-selection: workspace & office automatically engage Computer Use
        # for clear desktop commands; restricted sandboxes (read_only, chat_only, isolated) still require explicit switch.
        if request.sandbox_mode not in {None, "workspace", "office"}:
            return "enable"
        if editor_compose and not explicit and not switching:
            return "draft_file"
    if explicit and text.casefold() in {"测试图像通道", "test vision"}:
        return "vision_probe"
    if _SHOT.fullmatch(text) and _LOOK.search(text):
        return "preview"
    if launch_app and not action and not switching and not _OBSERVE_ANALYSIS.search(text):
        return "preview"
    return "act" if action or switching else "observe"


_IN_APP = re.compile(
    r"(?:在|给|对|向|用)\s*(?P<app>[A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff ._+-]{0,24}?)\s*(?:里|中|内|上|窗口)"
    r"|\b(?:in|inside)\s+(?P<en_app>[A-Za-z][A-Za-z0-9 ._+-]{1,24})\b",
    re.I,
)


def explicit_target_app(message: str, win) -> str:
    """Return matched app label when the user's instruction explicitly names this window's app."""
    launch = extract_launch_app(message)
    if launch:
        spec = resolve_app_spec(launch)
        if window_matches_app(win, spec):
            return spec["label"]
    text = _DESKTOP_PREFIX.sub("", (message or "").strip())
    win_names = {
        (getattr(win, "app", "") or "").strip().casefold(),
        Path((getattr(win, "app", "") or "").strip()).stem.casefold(),
    } - {""}
    for match in _IN_APP.finditer(text):
        cand = _LAUNCH_MODIFIER.sub("", (match.group("app") or match.group("en_app") or "").strip()).strip()
        if not cand or _LAUNCH_NON_APPS.search(cand):
            continue
        spec = resolve_app_spec(cand)
        if window_matches_app(win, spec) or cand.casefold() in win_names:
            return spec["label"]
    return ""


def supports_desktop_images(req) -> bool:
    """Single source of truth for whether the active provider/model channel accepts desktop screenshots."""
    prov = (getattr(req, "provider", "") or "").strip().lower()
    if prov not in IMAGE_PROVIDERS:
        return False
    if prov == "custom":
        from ccode.multimodal import get_custom_vision_pref
        pref = get_custom_vision_pref(getattr(req, "ollama_url", "") or "", getattr(req, "model", "") or "")
        if pref.get("mode") == "force_off" or pref.get("learned") is False:
            return False
    return True


def planner_problem(req, kind: str) -> str:
    if kind == "preview":
        return ""
    if not req.model.strip() or not req.provider.strip():
        return "请先在输入框右下角选择模型，再发送桌面指令。也可以只请求本地截图。"
    if req.provider not in PLANNER_PROVIDERS:
        name = req.provider if re.fullmatch(r"[a-zA-Z0-9_-]{1,32}", req.provider) else "当前"
        return f"{name} 通道未接入桌面规划。请切换至 Codex、Claude、Gemini、Ollama 或 OpenAI 兼容模型，或仅请求本地截图。"
    if ((req.computer_images and kind != "draft_file") or kind == "vision_probe") and not supports_desktop_images(req):
        return f"{req.provider} 通道未启用图片输入，请切换至支持图片的模型，或关闭截图分享后仅使用控件模式。"
    return ""


_EXPLICIT_DRAFT_NAME_RE = re.compile(
    r"(?:保存为|存为|存成|保存成|命名为|文件名(?:为|叫)?|save\s+as|named?)\s*[「《\"'`]?\s*"
    r"([A-Za-z0-9\u4e00-\u9fff._-]{1,64}(?:\.(?:txt|md))?)\s*[」》\"'`]?",
    re.I,
)
_DRAFT_TOPIC_RE = re.compile(
    r"(?:写作|撰写|创作|起草|生成|记录|记下|写(?!字板)|write|compose|draft)\s*"
    r"(?:一[篇段个封份首条句行]?|个|点|些|关于|a\s+|an\s+|the\s+)?"
    r"([^\n，,。；;！!？?]{2,24})",
    re.I,
)


def _draft_filename_from_goal(goal: str) -> str:
    """Derive a safe local .txt/.md filename from an editor composition prompt."""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    explicit = _EXPLICIT_DRAFT_NAME_RE.search(goal or "")
    if explicit:
        raw = explicit.group(1).strip().strip(".")
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", raw).strip("._")
        if safe and ".." not in safe:
            if not re.search(r"\.(?:txt|md)$", safe, re.I):
                safe = f"{safe}.txt"
            return safe[:80]
    topic_match = _DRAFT_TOPIC_RE.search(goal or "")
    stem = ""
    if topic_match:
        candidate = re.split(r"(?:并|然后|保存|存为|存成|打开|到|在|\s+and\s+|\s+save\b)", topic_match.group(1), maxsplit=1, flags=re.I)[0]
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", candidate.strip()).strip("._")[:24]
    return f"{stem}_{stamp}.txt" if stem else f"draft_{stamp}.txt"


def _save_editor_draft_file(draft: str, *, goal: str, folder_path: str | None) -> Path:
    """Write UTF-8 draft content safely into the active workspace or Ccode drafts directory without overwriting."""
    if folder_path and Path(folder_path).is_dir():
        dest_dir = Path(folder_path).resolve()
    else:
        from ccode.configuration import data_dir
        dest_dir = (data_dir(".") / "drafts").resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = _draft_filename_from_goal(goal)
    base_stem = Path(name).stem or "draft"
    suffix = Path(name).suffix.lower() if Path(name).suffix.lower() in {".txt", ".md"} else ".txt"
    candidate = (dest_dir / f"{base_stem}{suffix}").resolve()
    if candidate.parent != dest_dir:
        candidate = (dest_dir / f"draft_{time.strftime('%Y%m%d_%H%M%S')}.txt").resolve()
    counter = 1
    while candidate.exists():
        candidate = (dest_dir / f"{base_stem}_{counter}{suffix}").resolve()
        counter += 1
    candidate.write_text(draft.rstrip() + "\n", encoding="utf-8")
    return candidate


@dataclass(slots=True)
class _TaskGrant:
    """Single-task, single-window implicit authorization derived from an explicit user instruction."""
    scope: str
    identity: str
    generation: int
    app: str
    allow_images: bool = False


RECOVER = re.compile(r"(继续任务|重新查看结果) ([0-9a-f]{24})")
SECRET = re.compile(r"密码|口令|验证码|密钥|令牌|password|passcode|secret|bearer\s|api[_ -]?key|sk-[\w-]{10,}", re.I)


def private_message(text):
    return bool(SECRET.search(text) or is_sensitive_ocr_text(text))


@dataclass(repr=False)
class Checkpoint:
    key: str
    owner: str
    goal: str
    kind: str
    identity: str
    title: str
    completed: list
    performed: set
    receipt: Receipt | VisualTarget | None
    pending_action: dict | None
    expires: float

    def public(self):
        if time.monotonic() >= self.expires:
            return None
        return {"id": self.key, "verified": len(self.completed),
                "recheck": self.receipt is not None, "pending": bool(self.pending_action)}


class Halt(Exception):
    """User-facing reason to finish without trying another tool."""


class _ImageShareDenied(Halt):
    """Internal signal when user declines screenshot sharing so loop can fall back to local OCR."""


def public_controls(controls):
    counts = Counter(c.control_id for c in controls)
    return [c for c in controls if c.visible and c.enabled and not c.sensitive
            and c.control_id and counts[c.control_id] == 1
            and not is_sensitive_control(c.role, c.name)
            and not is_sensitive_ocr_text(c.name)][:100]


def signature(c):
    return (c.control_id, c.role, c.name, c.x, c.y, c.width, c.height,
            c.enabled, c.visible, c.focused, c.sensitive, c.value, c.scroll_y, c.native_handle)


def ordered_button_ids(goal, controls, completed):
    """Resolve an explicit list of unique button labels against this observation."""
    match = re.search(r"(?:依次点击|按顺序点击|click in order)\s*[:：]?\s*([^。；;，,]+)", goal, re.I)
    if not match:
        return None
    labels = re.split(r"[\s、→]+", match[1].strip().casefold())
    if not 2 <= len(labels) <= MAX_ACTIONS or len(set(labels)) != len(labels):
        return None
    if any(step["action"] != "click" for step in completed):
        return None
    if [step["target"].strip().casefold() for step in completed] != labels[:len(completed)]:
        return None
    ids = []
    for label in labels[len(completed):]:
        matches = [i for i, c in enumerate(controls, 1)
                   if c.role.lower().endswith("button") and c.name.strip().casefold() == label]
        if len(matches) != 1:
            return None
        ids.append(matches[0])
    return ids


class DesktopRun:
    def __init__(self, controller, request, report, planner=None, *, parallel_worker: bool = False,
                 worker_id: str = "", parent_cid: str = "", draft_generator=None):
        self.ctrl, self.req, self.report = controller, request, report
        self.cid = request.conversation_id
        self.parallel_worker = bool(parallel_worker)
        self.parent_cid = parent_cid if parallel_worker else ""
        self.parent_generation = controller._session(self.parent_cid).generation if self.parent_cid else None
        self.background_only = False
        self.worker_id = worker_id or self.cid
        self.session = controller._session(self.cid)
        self._planner = planner
        self._draft_generator = draft_generator
        self.generation = self.session.generation
        self.cancelled = threading.Event()
        self.pending = None
        self.completed = []
        self.performed = set()
        self.receipt = self.pending_action = None
        self.grants = set()
        self.public_text = None
        self.resuming = False
        self.kind = ""
        self.title = ""
        from ccode.context_policy import target_id
        self.owner = target_id(request)
        self.stage = "窗口授权"
        self.dynamic_media = None
        self.model_called = False
        self.status = "failed"
        self._task_grant: _TaskGrant | None = None
        self.recovery: dict[str, str] | None = None

    @property
    def planner(self):
        if self._planner is None:
            from .planner import DesktopPlanner
            self._planner = DesktopPlanner(self.req, worker_id=self.worker_id)
        return self._planner

    @planner.setter
    def planner(self, value) -> None:
        self._planner = value

    def _revoke_task_grant(self) -> None:
        self._task_grant = None

    def _task_grant_valid(self, win=None, *, needs_image: bool = False) -> bool:
        grant = self._task_grant
        if grant is None:
            return False
        s = self.session
        if (self.cancelled.is_set() or self.ctrl._emergency_stopped_global
                or s.generation != grant.generation or s.state != "running"
                or not s.authorized_hwnd
                or f"{s.authorized_app}#{s.authorized_hwnd}" != grant.scope
                or s.identity_fingerprint != grant.identity):
            self._revoke_task_grant()
            return False
        if win is not None and (win.identity_fingerprint() != grant.identity
                                or f"{win.app}#{win.hwnd}" != grant.scope):
            self._revoke_task_grant()
            return False
        if needs_image and not grant.allow_images:
            return False
        return True

    def _mint_task_token(self, win, action, scope, purpose, destination, target="", marker=None, *, needs_image: bool | None = None) -> str:
        self.check()
        req_image = bool(marker) if needs_image is None else bool(needs_image)
        if not self._task_grant_valid(win, needs_image=req_image):
            raise Halt("窗口授权已变更或终止，请重新发起任务。")
        if classify_action_risk(action, target, purpose)["risk_level"] != "standard" or _HANDOFF.search(target):
            raise Halt("目标涉及敏感或高影响操作，已交还用户。")
        card = self.ctrl.approvals.create_task_token(
            conversation_id=self.cid,
            action=action,
            scope=scope,
            purpose=purpose,
            data_destination=destination,
            target=target,
            visual_target=marker,
        )
        audit = getattr(self.ctrl, "_audit", None)
        if callable(audit):
            audit(
                self.cid,
                event_type="approval",
                action=f"task_grant:{action}",
                decision="allowed_task",
                target=target or scope,
                reason=purpose,
            )
        self.pending = card
        return card.token

    def check(self, *, authorizing=False, probe=False):
        s = self.session
        sandbox = self.ctrl.sandbox
        modes = {"workspace", "office", "computer_use"} if probe else {"computer_use"}
        if self.parent_cid and self.ctrl._session(self.parent_cid).generation != self.parent_generation:
            self._revoke_task_grant()
            raise Halt("原对话的桌面授权已变化，已停止并行任务。")
        if sandbox and (sandbox.is_fail_closed or sandbox.get_mode(self.parent_cid or self.cid) not in modes):
            self._revoke_task_grant()
            raise Halt("请先在当前对话选择 Computer Use 模式。")
        if self.cancelled.is_set() or self.ctrl._emergency_stopped_global:
            self._revoke_task_grant()
            raise Halt("桌面任务已停止。")
        if s.generation != self.generation or (not authorizing and not probe and s.state != "running"):
            self._revoke_task_grant()
            raise Halt(s.pause_reason or "窗口授权或任务状态已改变，请重新发起任务。")

    def window(self, focused=False):
        self.check()
        win, err = self.ctrl._verify_authorized_window(self.session, require_focused=focused, allow_refocus=False)
        self.check()
        if not win or err:
            raise Halt(err or "请重新授权窗口。")
        if focused and (not win.active or win.minimized):
            raise Halt("目标窗口已失焦，未发送输入。")
        return win

    async def authorize(self):
        self.check(authorizing=True)
        s = self.session
        launch_name = extract_launch_app(self.req.message)
        launch_fn = getattr(self.ctrl.adapter, "launch_app", None)
        if launch_name and callable(launch_fn):
            spec = resolve_app_spec(launch_name)
            label = spec["label"]
            self.report("launch", f"正在自动打开并定位 {label}…")
            win = await asyncio.to_thread(launch_fn, launch_name)
            self.check(authorizing=True)
            if win is None:
                raise Halt(f"未能自动启动或找到「{label}」窗口，请确认本机已安装该应用，或在右侧 Computer 面板手动选择窗口。")
            identity, title = win.identity_fingerprint(), win.title

            class LaunchPending(Exception):
                pass

            def validate_launch(current):
                nonlocal title
                self.check(authorizing=True)
                if current.identity_fingerprint() != identity:
                    raise Halt("启动后目标窗口已更换，请重新选择窗口。")
                # Restoring windows can briefly report empty bounds. Wait for
                # the same window before checking ownership and granting access.
                if current.width <= 0 or current.height <= 0:
                    raise LaunchPending
                if not window_matches_app(current, spec):
                    raise Halt(f"无法确认目标窗口属于「{label}」，请重新选择窗口。")
                if not current.active or current.minimized:
                    raise LaunchPending
                if current.title != title:
                    if not spec.get("dynamic_title"):
                        raise Halt("启动后窗口标题已改变，请检查并重新选择窗口。")
                    # A media player's caption can update during startup. Require
                    # another foreground sample of the same process, handle and title.
                    title = current.title
                    raise LaunchPending

            retries = 10
            for attempt in range(retries + 1):
                self.check(authorizing=True)
                try:
                    await asyncio.to_thread(
                        self.ctrl.authorize_window, self.cid, hwnd=win.hwnd,
                        before_authorize=validate_launch, capture_initial_preview=False,
                        purpose=f"用户指令自动打开并授权 {label}",
                    )
                    break
                except KeyError:
                    raise Halt("启动后找不到原窗口，请检查窗口是否已关闭或切换。") from None
                except LaunchPending:
                    if attempt == retries:
                        raise Halt(f"「{label}」窗口未稳定在前台，请切回该窗口后重试。") from None
                    await asyncio.sleep(.12)
            self.generation = s.generation
            self._auto_launched_label = label
            if spec.get("dynamic_title"):
                self.dynamic_media = identity
            # A local pointer doesn't require a screenshot or image sharing.
            self.ctrl._record_cursor(s, win, win.x + win.width / 2, win.y + win.height / 2,
                                     action="preview", label=win.app)
            self.report("authorize", f"已打开并锁定窗口 · {win.app}（{title or label}）")
            self.check()
            return await asyncio.to_thread(self.window)
        if not s.authorized_hwnd:
            self.report("authorize", "请在 Computer 面板选择并授权一个窗口。")
            if not self.req.stream:
                raise Halt("请先授权目标窗口，再发送任务。")
            deadline = time.monotonic() + 90
            while not s.authorized_hwnd:
                self.check(authorizing=True)
                if time.monotonic() >= deadline:
                    raise Halt("窗口授权已超时。")
                await asyncio.sleep(.2)
            if s.state != "running":
                raise Halt("授权已变更，请重试。")
            self.generation = s.generation
        self.check()
        return await asyncio.to_thread(self.window)

    async def approve(self, action, scope, purpose, destination, target="", marker=None, *, allow_deny_fallback: bool = False):
        self.check()
        if not self.req.stream:
            raise Halt("请在交互式聊天中审批本次操作。")
        card = self.ctrl.approvals.create_card(conversation_id=self.cid, action=action,
            scope=scope, purpose=purpose, data_destination=destination, target=target, automatic=True,
            visual_target=marker)
        self.pending = card
        grant = (self.generation, self.session.identity_fingerprint, self.title, action, scope, destination)
        card.window_title = self.title
        if card.allow_task_scope and grant in self.grants:
            self.ctrl.resolve_approval(card.token, "allow_once")
        else:
            self.report("approval", "请核对本次操作与数据去向。")
        wait_tok = None
        if card.status == "pending":
            from ccode.runtime.events import begin_active_approval, end_active_approval
            wait_tok = begin_active_approval(self.cid, kind="computer_use", token=f"cu:{card.token}", label=purpose[:120])
        try:
            while card.status == "pending":
                self.check()
                if card.is_expired():
                    card.status = "timed_out"
                    break
                await asyncio.sleep(.15)
        finally:
            if wait_tok is not None:
                from ccode.runtime.events import end_active_approval
                end_active_approval(self.cid, token=wait_tok, kind="computer_use")
        self.check()
        if card.status != "allowed_once":
            if allow_deny_fallback and card.status == "denied":
                raise _ImageShareDenied("用户拒绝共享截图")
            if card.status in {"denied", "cancelled"}:
                self.status = "cancelled"
            raise Halt("审批超时，已停止。" if card.status == "timed_out" else "操作未获允许，已停止。")
        if card.task_granted:
            self.grants.add(grant)
        return card.token

    async def _refocus_after_approval(self):
        """Gently refocus the authorized target window once after user clicks approval inside ccode."""
        pre_win = await asyncio.to_thread(self.window)
        if not pre_win.active or pre_win.minimized:
            self.report("focus", f"正在切回授权窗口 · {pre_win.app}…")
            await asyncio.to_thread(self.ctrl.adapter.focus_window, pre_win.hwnd)
            await asyncio.sleep(0.12)

    async def foreground(self):
        if self.background_only:
            win = await asyncio.to_thread(self.window)
            if win.minimized:
                raise Halt("后台目标窗口已最小化，未发送输入。")
            return win
        deadline = time.monotonic() + 30
        while True:
            win = await asyncio.to_thread(self.window)
            if win.active and not win.minimized:
                return win
            if time.monotonic() >= deadline:
                raise Halt("未能确认目标窗口在前台，未发送输入。")
            self.report("focus", "请在 30 秒内切回授权窗口，保持它在前台。")
            await asyncio.sleep(.5)

    def capture(self):
        win = self.window()
        started = time.monotonic()
        preview = self.ctrl.capture_preview(self.cid, hwnd=win.hwnd)
        self.session.metrics.setdefault("first_frame_ms", round((time.monotonic() - started) * 1000))
        self.window()
        rec = self.ctrl.screenshots.get(preview["shot_id"])
        if not rec or rec.hwnd != win.hwnd or rec.conversation_id != self.cid:
            raise Halt("截图已失效。")
        if rec.path.stat().st_size > 8 * 1024 * 1024:
            raise Halt("截图超过 8 MB，请缩小窗口。")
        return rec

    async def switch(self, decision, source):
        # Single-task grants are bound strictly to one app/window and never carry over across apps.
        self._revoke_task_grant()
        name = decision.app.strip().casefold()
        if (not name or name not in self.req.message.casefold() or not _SWITCH.search(self.req.message)
                or _HANDOFF.search(name) or is_sensitive_control("", name)):
            raise Halt("目标应用必须由用户明确指定。")
        spec = resolve_app_spec(name)
        others = [w for w in await asyncio.to_thread(self.ctrl.adapter.list_windows)
                  if w.hwnd != source.hwnd]
        candidates = [w for w in others if window_matches_app(w, spec)]
        named = [w for w in candidates if w.title and w.title.casefold() in self.req.message.casefold()]
        if named:
            candidates = named
        # A named document in the same application can be a switch target.
        # This path still requires a separate approval of its exact window.
        if not candidates and spec.get("uncatalogued"):
            candidates = [w for w in others if w.app == source.app and w.title.casefold() == name]
        self.check()
        if len(candidates) == 1:
            dest, = candidates
            identity, title = dest.identity_fingerprint(), dest.title
            scope = f"{dest.app}#{dest.hwnd}"
            purpose = f"从 {source.app} 切换并授权「{title}」。新窗口的数据共享将单独询问。"
            await self.approve("switch_window", scope, purpose, "仅切换本机窗口", dest.app)
            self.pending.status = "cancelled"
            self.pending = None

            def validate(window):
                self.check()
                if window.identity_fingerprint() != identity or window.title != title:
                    raise Halt("下一窗口的身份或标题已改变。")

            await asyncio.to_thread(self.ctrl.authorize_window, self.cid, hwnd=dest.hwnd,
                                    capture_initial_preview=False, before_authorize=validate, purpose=purpose)
        else:
            self.report("authorize", f"请在面板选择并授权下一窗口「{decision.app}」，确认后将切换前台。")
            deadline = time.monotonic() + 90
            while self.session.generation == self.generation:
                self.check()
                if time.monotonic() >= deadline:
                    raise Halt("等待下一窗口授权超时。")
                await asyncio.sleep(.2)
        if (self.session.generation != self.generation + 1 or self.session.authorized_hwnd == source.hwnd
                or not self.session.authorized_hwnd or self.session.state != "running"):
            raise Halt("未取得新的窗口授权，已停止。")
        self.generation = self.session.generation
        self.check()
        if candidates and not any(w.identity_fingerprint() == self.session.identity_fingerprint
                                  and w.title == self.session.authorized_title for w in candidates):
            raise Halt("所选文档与目标不符，请重新选择。")
        self.report("switch", f"正在切换到 {self.session.authorized_app}")
        switched = await asyncio.to_thread(self.ctrl.execute_action, self.cid, action="switch_app", before_input=self.check)
        if not switched.get("verified"):
            self.report("focus", "系统未自动切换，请在 30 秒内切回新授权的窗口。")
        win = await self.foreground()
        self.completed.append({"action": "switch_window", "target": decision.app, "app": win.app})
        self.report("verified", f"已确认新的前台窗口 · {win.app}")
        return win

    async def read_public_excerpt(self, controls, win):
        # The user names a public static field. Its value stays local and is
        # inserted only through a separately approved, empty draft field.
        self.public_text = None
        match = re.search(r"复制公开文本[「“](.{1,80})[」”]", self.req.message)
        if not match:
            return
        fields = [c for c in controls if c.name == match[1] and re.search("statictext|text$|label", c.role, re.I)
                  and not re.search("edit|field|input|document", c.role, re.I)]
        if len(fields) != 1:
            raise Halt("未定位到唯一的公开文本区域。")
        field = fields[0]
        text = field.value or ""
        if (not text or len(text) > 500 or private_message(text)
                or re.search(r"[\x00-\x09\x0b-\x1f\x7f]", text)):
            raise Halt("公开文本为空、过长或可能含敏感信息，请手动接管。")
        await self.approve("read_excerpt", f"{win.app}#{win.hwnd}", f"读取「{field.name}」的 {len(text)} 字公开文本",
                           "仅本机暂存至本次写入，不共享字段值")
        self.pending.status = "cancelled"
        self.pending = None
        current = await asyncio.to_thread(self.window)
        fresh = public_controls(await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd))
        self.check()
        if (geometry(current) != geometry(win) or current.title != win.title
                or not any(c.control_id == field.control_id and c.name == field.name and c.value == text for c in fresh)):
            raise Halt("原文已变化，未读取。")
        self.public_text = text

    async def share(self, win, dest, remaining, *, include_images: bool | None = None, reason_prefix: str = "", allow_deny_fallback: bool = False):
        scope = f"{win.app}#{win.hwnd}"
        use_images = self.req.computer_images if include_images is None else bool(include_images)
        if use_images:
            sharing = "该目标窗口的隐私遮挡后截图（仅限此窗口，不含其他窗口或整个桌面）"
        else:
            sharing = "可见控件或脱敏 OCR 文本与状态（不含截图）"
        await self.approve(
            "observe",
            scope,
            f"{reason_prefix}仅本次任务，向模型发送任务描述和{sharing}，最多 {remaining} 次。",
            dest,
            allow_deny_fallback=allow_deny_fallback,
        )
        self.pending.status = "cancelled"
        self.pending = None
        return scope

    def save_checkpoint(self):
        s = self.session
        if (self.kind not in {"act", "observe"} or not s.authorized_hwnd or not getattr(self, "identity", "")
                or s.state in {"idle", "emergency_stopped", "paused_window_closed", "paused_identity_change"}
                or (self.generation != s.generation and s.state not in {"paused", "paused_user_takeover"})
                or s.owner != self.owner or private_message(self.req.message)
                or s.identity_fingerprint != getattr(self, "identity", None)):
            return
        s.checkpoint = Checkpoint(secrets.token_hex(12), self.owner, self.req.message, self.kind,
                                  s.identity_fingerprint, self.title, list(self.completed), set(self.performed),
                                  self.receipt, self.pending_action, time.monotonic() + 600)

    async def recover(self):
        s = self.session
        self.check(authorizing=True)
        match = RECOVER.fullmatch(_DESKTOP_PREFIX.sub("", self.req.message.strip()))
        cp = s.checkpoint
        if (not match or not cp or not cp.public() or cp.key != match[2] or cp.owner != self.owner
                or cp.identity != s.identity_fingerprint):
            raise Halt("断点已失效或账号、模型、窗口已变化，请重新选择目标。")
        win = next((w for w in await asyncio.to_thread(self.ctrl.adapter.list_windows)
                    if w.identity_fingerprint() == cp.identity), None)
        self.check(authorizing=True)
        if (s.checkpoint is not cp or not cp.public() or s.state in {"paused_window_closed", "paused_identity_change"}
                or not win or win.title != cp.title or win.minimized):
            raise Halt("目标窗口或标题已改变，请确认后重新授权。")
        if match[1] == "重新查看结果":
            if not cp.receipt:
                raise Halt("没有可核对的动作。")
            from .visual import VisualTarget, difference, geometry as visual_geometry
            self.report("observe", "仅重新查看结果，不发送输入")
            if isinstance(cp.receipt, VisualTarget):
                marker = cp.receipt
                before = self.ctrl.screenshots.get(marker.shot.shot_id)
                if before is None or visual_geometry(win) != marker.window:
                    raise Halt("原画面已失效，请手动核对。")
                preview = await asyncio.to_thread(self.ctrl.capture_preview, self.cid, hwnd=win.hwnd, recheck=cp)
                self.check(authorizing=True)
                after = self.ctrl.screenshots.get(preview["shot_id"])
                if not after:
                    raise Halt("预览已失效，请手动核对。")
                marker.check_frame(after)
                total, local = await asyncio.to_thread(difference, before, after, marker)
                status = "verified" if local >= 8 or total >= 80 else "unchanged"
            else:
                status, _ = await asyncio.to_thread(cp.receipt.wait, self.ctrl.adapter,
                    lambda: s.checkpoint is cp and self.generation == s.generation and not self.cancelled.is_set())
            self.check(authorizing=True)
            if cp is not s.checkpoint or not cp.public():
                raise Halt("核对请求已失效。")
            if status != "verified":
                raise Halt("仍无法确认结果，可切回原窗口后重新查看或手动接管。未重复操作。")
            cp.completed.append(cp.pending_action)
            cp.receipt = cp.pending_action = None
            self.completed = list(cp.completed)
            return "已核对结果，未重复操作。可继续任务。"
        if cp.pending_action:
            raise Halt("上一步结果待确认，请先重新查看结果或手动接管。")
        self.completed, self.performed = list(cp.completed), set(cp.performed)
        self.resuming, self.kind = True, cp.kind
        self.req = self.req.model_copy(update={"message": cp.goal})
        self.identity, self.title = cp.identity, cp.title
        self.ctrl.resume(self.cid)
        s.checkpoint = None
        return await self.loop(cp.kind)

    async def run(self, kind):
        from .worker_pool import get_window_locks
        queued = time.monotonic()
        win_locks = get_window_locks()
        if not win_locks.acquire_cid(self.cid):
            return "已有桌面任务正在执行，请稍后重试。"
        desktop_locked = False
        if not self.parallel_worker:
            if not _DESKTOP.acquire(blocking=False):
                win_locks.release(self.cid)
                return "已有桌面任务正在执行，请稍后重试。"
            desktop_locked = True
        elif self.session.authorized_hwnd and not win_locks.bind_hwnd(self.cid, self.session.authorized_hwnd):
            win_locks.release(self.cid)
            return "目标窗口正由另一并行 Worker 控制中，请稍后重试。"
        self.session.task_active = True
        try:
            s = self.session
            if s.owner and s.owner != self.owner:
                self.ctrl.stop(self.cid, reason="模型或账号已更换")
                raise Halt(planner_problem(self.req, kind) or "模型或账号已更换，请重新授权窗口。")
            s.metrics = {"queue_ms": round((time.monotonic() - queued) * 1000)}
            if kind != "recover":
                s.checkpoint = None
                self.kind = kind
            s.owner = self.owner
            reply = await asyncio.wait_for(self.recover() if kind == "recover" else self.loop(kind), timeout=300)
            self.status = "completed"
            return reply
        except Halt as exc:
            if (self.pending_action or self.session.state.startswith("paused") or "手动接管" in str(exc)):
                self.save_checkpoint()
            if self.generation != self.session.generation:
                self.status = "cancelled"
            return str(exc)
        except asyncio.TimeoutError:
            self.save_checkpoint()
            return "桌面任务超时，已停止。请检查当前界面。"
        except Exception as exc:
            if self.pending_action:
                self.save_checkpoint()
                return "操作结果待确认，请重新查看结果。未重复执行。"
            from ccode.llm import LlmTruncatedError
            if isinstance(exc, LlmTruncatedError):
                return "桌面模型输出达到长度限制，未执行不完整的操作。请切换到指令型视觉模型后重试。"
            # Provider errors can contain screenshots, control names or request payloads.
            if getattr(exc, "status_code", None) in {401, 403}:
                return "当前模型未登录或没有调用权限，请检查账号和模型授权后重试。"
            if getattr(exc, "status_code", None) == 429:
                return "模型请求受到速率或额度限制，桌面任务已停止。请检查额度后重新发起。"
            if getattr(exc, "status_code", None) == 415:
                self.recovery = {
                    "kind": "switch_vision_model",
                    "provider": self.req.provider,
                    "model": self.req.model,
                    "app": self.session.authorized_app,
                }
                return "当前模型通道不接受图像，请切换至支持图片的模型，或手动接管完成操作。"
            if kind == "vision_probe":
                return "图像测试未通过，请检查模型登录、服务连接及图片输入支持。未读取桌面。"
            if self.stage == "模型规划" and isinstance(exc, ValueError):
                return "模型未返回有效的桌面动作。请检查模型的结构化输出支持，未执行该计划。"
            code = getattr(exc, "status_code", None)
            category = f"HTTP {code}" if isinstance(code, int) else type(exc).__name__
            return f"桌面任务在「{self.stage}」阶段失败（{category}）。未重放桌面操作。"
        finally:
            self._revoke_task_grant()
            self.public_text = None
            self.session.task_active = False
            self.cancelled.set()
            if self.pending and self.pending.status in {"pending", "allowed_once"}:
                self.pending.status = "cancelled"
            if desktop_locked:
                _DESKTOP.release()
            win_locks.release(self.cid)

    async def _generate_draft(self, goal: str, *, app_label: str, probe: bool = False) -> str:
        self.check(probe=probe)
        self.model_called = True
        gen = self._draft_generator or getattr(self.planner, "generate_draft", None)
        if not callable(gen):
            raise Halt("当前桌面规划器不支持文本草稿生成。")
        started = time.monotonic()
        task = asyncio.create_task(gen(goal, app_label=app_label))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=.2)
                self.check(probe=probe)
            raw = task.result()
        finally:
            self.session.metrics["model_ms"] = self.session.metrics.get("model_ms", 0) + round((time.monotonic() - started) * 1000)
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        from .planner import sanitize_draft_text
        draft = sanitize_draft_text(raw)
        if not draft:
            raise Halt("模型未生成可写入的正文内容，请调整描述后重试。")
        if private_message(draft):
            raise Halt("生成内容包含疑似敏感信息，已停止自动写入。")
        return draft

    async def _compose_into_editor(self, win, goal: str, dest: str, scope: str) -> str:
        """Path 2: Controlled live drafting directly into an authorized plain-text editor window."""
        from .planner import Click
        from .worker_pool import get_cursor_lease

        spec = resolve_app_spec((win.app or "").strip().removesuffix(".exe"))
        app_label = spec["label"]
        self.stage = "窗口观察"
        self.check()
        win = await self.foreground()
        self.layout = repr(await asyncio.to_thread(self.ctrl.adapter.list_displays))
        raw_controls = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
        if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_controls):
            raise Halt("敏感字段拥有焦点，请手动接管。")
        controls = public_controls(raw_controls)

        def _pick_editable(ctrls):
            editable = [
                (i, c) for i, c in enumerate(ctrls, 1)
                if re.search(r"edit|textfield|textarea|document", c.role, re.I)
            ]
            if not editable:
                return None, None
            focused_pair = next(((i, c) for i, c in editable if c.focused), None)
            if focused_pair is not None:
                return focused_pair
            return max(editable, key=lambda pair: pair[1].width * pair[1].height)

        idx, control = _pick_editable(controls)
        if control is None:
            raise Halt(
                f"未在「{win.app}」窗口中检测到可编辑文本区域，请先新建空白文档或手动点击编辑区后重试，"
                "或切换至「工作区」模式自动生成 .txt 文件并用记事本打开。"
            )
        if not control.focused:
            await self.act(Click(action="click", target=idx), controls, win, scope, None)
            win = await self.foreground()
            raw_controls = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
            if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_controls):
                raise Halt("敏感字段拥有焦点，请手动接管。")
            controls = public_controls(raw_controls)
            idx, control = _pick_editable(controls)
            if control is None or not control.focused:
                raise Halt(f"未能将输入焦点定位到「{win.app}」编辑区，请手动点击编辑区后重试。")

        if len(control.value or "") >= 120:
            raise Halt(
                f"当前「{app_label}」编辑区已有较长内容，为避免覆盖或混入原文，请先新建空白标签页（Ctrl+N）后重试，"
                "或切换至「工作区」模式自动保存为新 .txt 文件并用记事本打开。"
            )

        self.stage = "模型规划"
        self.report("planning", f"正在由 {dest} 创作正文草稿…")
        draft = await self._generate_draft(goal, app_label=app_label)
        self.stage = "执行前校验"
        self.check()

        # Re-read the foreground window and control after LLM generation to guard against any drift.
        win = await self.foreground()
        raw_after = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
        if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_after):
            raise Halt("敏感字段拥有焦点，请手动接管。")
        controls_after = public_controls(raw_after)
        _, control = _pick_editable(controls_after)
        if control is None or not control.focused:
            raise Halt("创作期间目标编辑区失去焦点，未发送输入。")
        if "\n" in draft and not (control.multiline or re.search(r"textarea|document", control.role, re.I)):
            raise Halt("未确认多行草稿区，不发送回车。")

        target = control.name or control.role
        expected = signature(control)
        params = {"control_id": control.control_id, "text": draft}
        purpose = f"向「{app_label}」编辑区写入已生成的 {len(draft)} 字正文草稿"
        key = sha256(repr((self.identity, "type_text", target, draft, ())).encode()).digest()
        if key in self.performed:
            raise Halt("已确认过该步骤，不会重复操作。")

        if self._task_grant_valid(win, needs_image=False):
            token = self._mint_task_token(
                win, "type_text", scope, purpose, "仅操作本机授权窗口", target, needs_image=False
            )
        else:
            token = await self.approve("type_text", scope, purpose, "仅操作本机授权窗口", target)
            await self._refocus_after_approval()
        win = await self.foreground()
        self.layout = repr(await asyncio.to_thread(self.ctrl.adapter.list_displays))

        def guard_action():
            self.check()
            if self._task_grant is not None and not self._task_grant_valid(win, needs_image=False):
                raise Halt("目标窗口身份已变化，本次授权已终止。")

        def validate(ctrl):
            guard_action()
            if ctrl is not None:
                if signature(ctrl) != expected or not ctrl.enabled or ctrl.sensitive or not ctrl.visible:
                    raise Halt("控件或焦点已变化，未发送输入。")
                x, y = ctrl.center()
                if not (win.x <= x < win.x + win.width and win.y <= y < win.y + win.height):
                    raise Halt("控件不在窗口内。")
            else:
                x, y = win.x + win.width / 2, win.y + win.height / 2
            if repr(self.ctrl.adapter.list_displays()) != self.layout:
                raise Halt("屏幕或缩放已变化，请重新观察。")
            now = self.window(True)
            if (now.title, now.x, now.y, now.width, now.height) != (win.title, win.x, win.y, win.width, win.height):
                raise Halt("窗口标题或位置已变化，未发送输入。")
            hit_test = getattr(self.ctrl.adapter, "point_in_window", None)
            if hit_test and not hit_test(win.hwnd, x, y):
                raise Halt("目标区域被遮挡或已失焦，未发送输入。")
            guard_action()

        self.report("execute", f"第 {len(self.completed)+1} 步 · 向 {app_label} 写入 {len(draft)} 字草稿")
        guard_action()
        loop = asyncio.get_running_loop()
        self.stage = "桌面操作与验证"

        def dispatched(receipt):
            self.check()
            self.receipt = receipt
            self.performed.add(key)
            self.pending_action = {"action": "type_text", "target": target[:100]}

        verify_start = time.monotonic()
        lease = get_cursor_lease()

        def _do_type():
            with lease.hold(self.worker_id):
                return self.ctrl.execute_action(
                    self.cid,
                    action="type_text",
                    params=params,
                    purpose=purpose,
                    approval_token=token,
                    before_input=validate,
                    on_dispatch=dispatched,
                    cancel_event=self.cancelled,
                    on_wait=lambda msg: loop.call_soon_threadsafe(self.report, "wait", msg),
                )

        result = await asyncio.to_thread(_do_type)
        self.session.metrics["verification_ms"] = (
            self.session.metrics.get("verification_ms", 0) + round((time.monotonic() - verify_start) * 1000)
        )
        if self.pending and self.pending.status == "allowed_once":
            self.pending.status = "cancelled"
        self.check()
        if not result.get("verified"):
            raise Halt(result.get("reason") or "未验证到正文写入结果，请检查记事本窗口。不会重复写入。")
        self.receipt = self.pending_action = None
        self.performed.add(key)
        self.completed.append({"action": "type_text", "target": target[:100], "chars": len(draft)})
        # Sync updated dirty title (e.g. "*无标题 - 记事本") after verified write.
        refreshed = await asyncio.to_thread(self.window)
        self.session.authorized_title = self.title = refreshed.title
        self.report("verified", f"已向 {app_label} 写入 {len(draft)} 字并验证内容更新")
        preview = draft if len(draft) <= 420 else draft[:420].rstrip() + "\n……"
        return (
            f"已打开 **{app_label}** 并将创作的正文写入窗口（共 {len(draft)} 字，已验证编辑区更新）：\n\n"
            f"{preview}"
        )

    async def _draft_to_editor_file(self) -> str:
        """Path 1: Generate plain-text prose, save UTF-8 .txt in workspace/drafts, and open in Notepad/TextEdit."""
        self.check(probe=True)
        req = self.req
        goal = _DESKTOP_PREFIX.sub("", req.message.strip())
        launch_name = extract_launch_app(goal) or "Notepad"
        spec = resolve_app_spec(launch_name)
        app_label = spec["label"]
        dest = f"{req.provider} / {req.model}"
        if req.provider in {"custom", "ollama"}:
            dest += " · " + (urlsplit(req.ollama_url).hostname or "默认端点")
        self.stage = "模型规划"
        self.report("planning", f"正在由 {dest} 创作正文并准备用 {app_label} 打开…")
        draft = await self._generate_draft(goal, app_label=app_label, probe=True)
        self.stage = "保存草稿文件"
        self.check(probe=True)
        saved = await asyncio.to_thread(_save_editor_draft_file, draft, goal=goal, folder_path=req.folder_path)
        self.report("draft_file", f"已保存草稿文件 · {saved.name}（{len(draft)} 字）")
        self.stage = "打开编辑器"
        self.report("launch", f"正在使用 {app_label} 打开 {saved.name}…")
        open_fn = getattr(self.ctrl.adapter, "open_file_in_app", None)
        opened = await asyncio.to_thread(open_fn, launch_name, saved) if callable(open_fn) else False
        self.check(probe=True)
        self.completed.append({
            "action": "draft_file",
            "target": str(saved),
            "app": app_label,
            "chars": len(draft),
            "opened": bool(opened),
        })
        preview = draft if len(draft) <= 420 else draft[:420].rstrip() + "\n……"
        if opened:
            self.report("verified", f"已保存并用 {app_label} 打开 {saved.name}")
            return (
                f"已为你创作正文（共 {len(draft)} 字），保存至 `{saved}` 并已用 **{app_label}** 打开：\n\n"
                f"{preview}"
            )
        return (
            f"已为你创作正文（共 {len(draft)} 字）并保存至 `{saved}`，"
            f"但未能自动拉起 **{app_label}**，你可以直接双击或用记事本打开该文件：\n\n"
            f"{preview}"
        )

    async def plan(self, observation, image, *, probe=False):
        self.check(probe=probe)
        self.model_called = True
        started = time.monotonic()
        task = asyncio.create_task(self.planner(observation, image))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=.2)
                self.check(probe=probe)
            return task.result()
        finally:
            self.session.metrics["model_ms"] = self.session.metrics.get("model_ms", 0) + round((time.monotonic() - started) * 1000)
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def probe_vision(self):
        """Send just a synthetic challenge through the same planner as real screenshots."""
        self.check(probe=True)
        import fitz
        code = str(100000 + secrets.randbelow(900000))
        dest = f"{self.req.provider} / {self.req.model}"
        self.report("planning", f"正在向 {dest} 发送随机数字测试图，不读取桌面。")
        with tempfile.TemporaryDirectory(prefix="ccode-vision-") as folder:
            path = Path(folder) / "test.png"
            with fitz.open() as doc:
                page = doc.new_page(width=640, height=400)
                page.insert_text((32, 63), "IMAGE TEST", fontsize=28)
                page.insert_text((110, 233), code, fontsize=100)
                page.get_pixmap().save(str(path))
            result = await self.plan({
                "mode": "observe", "controls": [], "visual_click": False, "switch_window": False,
                "vision_probe": True,
                "goal": "Read the number below IMAGE TEST. Return only its six digits as summary.",
            }, path, probe=True)
        self.check(probe=True)
        from .planner import Finish
        if not isinstance(result, Finish) or result.action != "done" or result.summary.strip() != code:
            raise Halt(f"{dest} 未正确读出测试图，暂不能确认图像能力。未读取桌面。")
        return f"{dest} 已正确读出随机六位数字。仅验证本次图片传输和识别，未读取桌面或授权截图分享。"

    async def loop(self, kind):
        req = self.req
        if _HANDOFF.search(req.message) or SECRET.search(req.message):
            app = self.session.authorized_app or "目标应用"
            raise Halt(f"涉及登录、发送或支付等敏感操作，请手动接管，在「{app}」中完成后再继续。")
        problem = planner_problem(req, kind)
        if problem:
            raise Halt(problem)
        if kind == "vision_probe":
            return await self.probe_vision()
        if kind != "preview" and (classify_action_risk("task", purpose=req.message)["risk_level"] != "standard"
                                  or is_sensitive_ocr_text(req.message)):
            raise Halt("任务涉及敏感或高影响操作，请手动接管。")
        if kind == "draft_file":
            return await self._draft_to_editor_file()
        from .worker_pool import get_window_locks
        started = time.monotonic()
        win = await asyncio.to_thread(self.window) if self.resuming else await self.authorize()
        if not get_window_locks().bind_hwnd(self.cid, win.hwnd):
            raise Halt("目标窗口正由另一并行 Worker 控制中，请等待完成或选择其他窗口。")
        self.session.metrics["window_ms"] = round((time.monotonic() - started) * 1000)
        self.title, self.identity = win.title, win.identity_fingerprint()
        if kind == "preview":
            rec = await asyncio.to_thread(self.capture)
            self.report("preview", f"已截取窗口 · {win.app}（{rec.width}×{rec.height}）")
            launched_lbl = getattr(self, "_auto_launched_label", "")
            shot_url = f"/api/computer/screenshots/{rec.shot_id}"
            title_part = f"（{win.title}）" if win.title else ""
            if launched_lbl:
                return (
                    f"已为你自动打开 **{launched_lbl}**{title_part}并截取当前窗口"
                    f"（{rec.width}×{rec.height}，本地截图未发送给模型）：\n\n"
                    f"![{launched_lbl} 窗口截图]({shot_url})"
                )
            return (
                f"已截取授权窗口 **{win.app}**{title_part}（{rec.width}×{rec.height}，图片未发送给模型）：\n\n"
                f"![{win.app} 窗口截图]({shot_url})"
            )
        dest = f"{req.provider} / {req.model}"
        if req.provider in {"custom", "ollama"}:
            dest += " · " + (urlsplit(req.ollama_url).hostname or "默认端点")
        scope = f"{win.app}#{win.hwnd}"
        explicit_app = getattr(self, "_auto_launched_label", "") or explicit_target_app(req.message, win)
        if req.mode == "agent" and explicit_app and not self.resuming:
            self._task_grant = _TaskGrant(
                scope=scope,
                identity=win.identity_fingerprint(),
                generation=self.generation,
                app=win.app,
                allow_images=bool(req.computer_images and supports_desktop_images(req)),
            )
        shared_controls_win: str | None = win.identity_fingerprint() if self._task_grant_valid(win) else None
        shared_images_win: str | None = win.identity_fingerprint() if self._task_grant_valid(win, needs_image=True) else None
        native_button = getattr(self.ctrl.adapter, "background_button", None)
        if (kind == "act" and self.parallel_worker and native_button and self._task_grant_valid(win)
                and not req.computer_images and not win.minimized
                and re.search(r"点击|单击|\bclick\b", req.message, re.I)):
            candidates = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
            self.background_only = any(native_button(win, c) for c in public_controls(candidates))
        if kind == "act" and not self.background_only and (self.resuming or self._task_grant_valid(win)):
            await self._refocus_after_approval()
        can_switch = kind == "act" and not self.background_only and bool(_SWITCH.search(req.message))
        goal = _DESKTOP_PREFIX.sub("", req.message.strip())
        launch_app_goal, launch_end_goal = _extract_launch_match(goal)
        if (
            kind == "act"
            and not self.background_only
            and not can_switch
            and is_editor_compose_goal(
                goal,
                launch_app=launch_app_goal,
                launch_end=launch_end_goal,
                authorized_app=win.app,
            )
            and is_text_editor_spec(resolve_app_spec((win.app or "").strip().removesuffix(".exe")))
        ):
            return await self._compose_into_editor(win, goal, dest, scope)
        can_act = kind == "act" and _action_requested(goal, launch_app_goal, followup=True, launch_end=launch_end_goal)
        previous = None
        waits = 0
        digits = expected_digits(req.message)
        reread = False
        from .fast_path import StageTimer
        from .planner import ActionBatch, Click, ClickPoint, Finish, Hotkey, Scroll, SwitchWindow, VisualClick, Wait
        from .som_grounding import extract_ocr_grounding
        timer = StageTimer()
        from ccode.key_pool import get_key_pool_router
        pool_cfg = get_key_pool_router().get_config()
        allow_batch = bool(not self.background_only and pool_cfg.enabled and pool_cfg.enable_action_chunking)
        def _sync_stage_metrics() -> None:
            summary = timer.summary()
            self.session.metrics["stages"] = summary
            for stage_key in ("window_ms", "controls_ms", "capture_ms", "plan_ms", "exec_ms"):
                if stage_key in summary:
                    self.session.metrics[stage_key] = int(round(summary[stage_key]["total_ms"]))

        async def _try_local_ocr(cur_win):
            t_cap_local = time.monotonic()
            rec = await asyncio.to_thread(self.capture)
            timer.record("capture_ms", (time.monotonic() - t_cap_local) * 1000.0)
            raw_ocr = await asyncio.to_thread(self.ctrl.adapter.ocr_image, rec.path)
            targets = extract_ocr_grounding(cur_win, rec, raw_ocr)
            return rec, targets
        refreshes = 0

        async def refresh_media(before, after):
            nonlocal refreshes
            # Never reuse controls, pixels or decisions across a track change.
            if (not self.dynamic_media or after.identity_fingerprint() != self.dynamic_media
                    or geometry(before) != geometry(after) or not self._task_grant_valid(after)
                    or self.pending_action or refreshes >= 2):
                return False
            refreshes += 1
            self.report("wait", f"播放器标题已更新，重新观察同一窗口（{refreshes}/2）")
            await asyncio.sleep(.2)
            stable = await asyncio.to_thread(self.window, True)
            if geometry(stable) != geometry(after):
                return False
            self.session.authorized_title = self.title = stable.title
            return True

        for index in range(MAX_ACTIONS + 1):
            self.stage = "窗口观察"
            self.check()
            self.report("observe", f"第 {index+1} 次观察 · {win.app}")
            t_win = time.monotonic()
            win = await self.foreground() if kind == "act" else await asyncio.to_thread(self.window)
            timer.record("window_ms", (time.monotonic() - t_win) * 1000.0)
            scope = f"{win.app}#{win.hwnd}"
            win_id = win.identity_fingerprint()
            layout = await asyncio.to_thread(self.ctrl.adapter.list_displays)
            self.layout = repr(layout)
            self.stage = "读取窗口控件"
            t_ctrl = time.monotonic()
            raw_controls = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
            timer.record("controls_ms", (time.monotonic() - t_ctrl) * 1000.0)
            if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_controls):
                raise Halt("敏感字段拥有焦点，请手动接管。")
            controls = public_controls(raw_controls)
            if self.background_only:
                controls = [c for c in controls if native_button(win, c)]
                if not controls:
                    raise Halt("后台按钮已不可用，未发送输入。")
            ocr_targets: list[dict] = []
            local_ocr_frame = None
            want_images = bool(req.computer_images) or (shared_images_win == win_id)
            need_visual_fallback = not controls and not want_images and (not can_switch or isinstance(previous, SwitchWindow))
            if need_visual_fallback:
                if not supports_desktop_images(req):
                    # CU-13: Automatically attempt sanitized local OCR fallback before failing on non-vision models
                    rec, ocr_targets = await _try_local_ocr(win)
                    if ocr_targets:
                        local_ocr_frame = rec
                        if shared_controls_win != win_id:
                            if self._task_grant_valid(win):
                                shared_controls_win = win_id
                            else:
                                scope = await self.share(
                                    win,
                                    dest,
                                    MAX_ACTIONS + 1 - index,
                                    include_images=False,
                                    reason_prefix=f"当前窗口「{win.app}」无可读控件，已改用本机脱敏 OCR 文本与坐标（不发送截图）。",
                                )
                                if kind == "act":
                                    await self._refocus_after_approval()
                                win = await self.foreground() if kind == "act" else await asyncio.to_thread(self.window)
                                win_id = win.identity_fingerprint()
                                shared_controls_win = win_id
                    else:
                        self.recovery = {
                            "kind": "switch_vision_model",
                            "provider": req.provider,
                            "model": req.model,
                            "app": win.app,
                        }
                        raise Halt(
                            f"当前窗口「{win.app}」没有可读取的控件，且本机 OCR 未识别到可用文本（悬浮窗画面仅为本地预览，未发送给模型）。"
                            f"当前通道 {req.provider} / {req.model} 不支持图片输入，无法使用视觉定位。"
                            "请切换至支持图片的模型后重试，或手动接管完成操作。"
                        )
                elif not req.stream:
                    rec, ocr_targets = await _try_local_ocr(win)
                    if ocr_targets and (shared_controls_win == win_id or self._task_grant_valid(win)):
                        local_ocr_frame = rec
                        shared_controls_win = win_id
                    else:
                        self.recovery = {
                            "kind": "enable_screenshot_share",
                            "provider": req.provider,
                            "model": req.model,
                            "app": win.app,
                        }
                        raise Halt(
                            f"当前窗口「{win.app}」没有可读取的控件（本地预览未发送给模型）。"
                            "请在交互式对话中确认额外向模型发送该目标窗口的脱敏截图，或手动接管完成操作。"
                        )
                else:
                    try:
                        scope = await self.share(
                            win,
                            dest,
                            MAX_ACTIONS + 1 - index,
                            include_images=True,
                            reason_prefix=f"当前窗口「{win.app}」没有可读取的控件。",
                            allow_deny_fallback=True,
                        )
                        if kind == "act":
                            await self._refocus_after_approval()
                        win = await self.foreground() if kind == "act" else await asyncio.to_thread(self.window)
                        win_id = win.identity_fingerprint()
                        shared_controls_win = win_id
                        shared_images_win = win_id
                        if self._task_grant_valid(win):
                            self._task_grant.allow_images = True
                        want_images = True
                        raw_controls = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
                        if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_controls):
                            raise Halt("敏感字段拥有焦点，请手动接管。")
                        controls = public_controls(raw_controls)
                    except _ImageShareDenied:
                        # CU-13: User declined screenshot sharing -> seamlessly fall back to local sanitized OCR (no image sent!)
                        rec, ocr_targets = await _try_local_ocr(win)
                        if ocr_targets:
                            local_ocr_frame = rec
                            if shared_controls_win != win_id:
                                if self._task_grant_valid(win):
                                    shared_controls_win = win_id
                                else:
                                    scope = await self.share(
                                        win,
                                        dest,
                                        MAX_ACTIONS + 1 - index,
                                        include_images=False,
                                        reason_prefix="未共享截图，已自动切换为本机脱敏 OCR 文本与坐标（不含截图）。",
                                    )
                                    if kind == "act":
                                        await self._refocus_after_approval()
                                    win = await self.foreground() if kind == "act" else await asyncio.to_thread(self.window)
                                    win_id = win.identity_fingerprint()
                                    shared_controls_win = win_id
                        else:
                            self.recovery = {
                                "kind": "takeover",
                                "provider": req.provider,
                                "model": req.model,
                                "app": win.app,
                            }
                            raise Halt(
                                f"已拒绝向模型共享「{win.app}」截图，且本机 OCR 未识别到可用文本或目标，请手动接管完成操作。"
                            )
            else:
                already_shared = (shared_images_win == win_id) if want_images else (shared_controls_win == win_id)
                if not already_shared:
                    if self._task_grant_valid(win, needs_image=want_images):
                        shared_controls_win = win_id
                        if want_images:
                            shared_images_win = win_id
                    else:
                        scope = await self.share(win, dest, MAX_ACTIONS + 1 - index, include_images=want_images)
                        if kind == "act":
                            await self._refocus_after_approval()
                        win = await self.foreground() if kind == "act" else await asyncio.to_thread(self.window)
                        win_id = win.identity_fingerprint()
                        shared_controls_win = win_id
                        if want_images:
                            shared_images_win = win_id
                        raw_controls = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
                        if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_controls):
                            raise Halt("敏感字段拥有焦点，请手动接管。")
                        controls = public_controls(raw_controls)
            self.stage = "窗口截图与校验"
            t_cap = time.monotonic()
            frame = await asyncio.to_thread(self.capture) if want_images else None
            if frame is not None:
                timer.record("capture_ms", (time.monotonic() - t_cap) * 1000.0)
                frame.shared_with_model = True
            image = frame.path if frame else None
            current = await asyncio.to_thread(self.window, kind == "act" and not self.background_only)
            if current.title != win.title or geometry(current) != geometry(win):
                if index < MAX_ACTIONS and await refresh_media(win, current):
                    continue
                raise Halt("观察期间窗口内容已切换，请检查后重新发起任务。")
            title_in_goal = win.title if win.title and win.title.casefold() in req.message.casefold() else ""
            observation = {"goal": req.message, "mode": "observe" if reread else kind, "verified_actions": list(self.completed),
                           "public_transfer": self.public_text is not None,
                           "current_app": win.app, "requested_window": title_in_goal,
                           "can_act": can_act and index < MAX_ACTIONS,
                           "switch_window": can_switch and not isinstance(previous, SwitchWindow) and index < MAX_ACTIONS,
                           "visual_click": can_act and bool(frame) and index < MAX_ACTIONS,
                           "controls": [{"id": i, "role": c.role[:60], "name": c.name[:100],
                                         "focused": c.focused, "scrollable": c.scrollable,
                                         "scroll_y": c.scroll_y} for i, c in enumerate(controls, 1)
                                # Keep original indexes and hit-test guards; a title bar button
                                # or static label is not a numbered target on a visual canvas.
                                if not c.control_id.startswith("ax-chrome-")
                                and not (frame and c.role == "AXStaticText")]}
            if ocr_targets:
                observation["ocr_blocks"] = [
                    {
                        "id": b["id"],
                        "text": b["text"],
                        "x": b["x"],
                        "y": b["y"],
                        "width": b["width"],
                        "height": b["height"],
                        "norm_x": b["norm_x"],
                        "norm_y": b["norm_y"],
                    }
                    for b in ocr_targets
                ]
                observation["recognition_mode"] = "ocr"
            ordered = None
            if can_act and not reread and not can_switch and not frame and index < MAX_ACTIONS:
                ordered = ordered_button_ids(goal, controls, self.completed)
                if ordered:
                    observation["next_button_id"] = ordered[0]
                elif ordered == []:
                    observation.update(can_act=False, result_format="All requested clicks verified. Read the displayed result.")
            if ordered is None and allow_batch and can_act and not reread and index < MAX_ACTIONS - 1:
                observation["allow_batch"] = True
                observation["max_batch_steps"] = min(pool_cfg.max_chunk_actions, MAX_ACTIONS - index)
            if digits and self.completed and not reread:
                observation["result_format"] = (
                    f"If all requested steps are verified and the final result is visible, "
                    f"return done with exactly {digits} digits as summary. Do not wait on static text.")
            if reread:
                observation.update(can_act=False, visual_click=False, switch_window=False,
                    verification=f"Read again from left to right, counting repeated digits. Return exactly {digits} digits.")
            self.check()
            self.report("planning", f"正在分析第 {index+1} 次观察 · {dest}")
            t_plan = time.monotonic()
            self.stage = "模型规划"
            decision = await self.plan(observation, image)
            self.stage = "执行前校验"
            timer.record("plan_ms", (time.monotonic() - t_plan) * 1000.0)
            _sync_stage_metrics()
            route_info = getattr(self.plan, "last_route", None)
            if isinstance(route_info, dict) and route_info:
                self.session.metrics["last_route"] = dict(route_info)
            self.check()
            current = await asyncio.to_thread(self.window, kind == "act" and not self.background_only)
            if current.title != win.title or geometry(current) != geometry(win):
                if index < MAX_ACTIONS and await refresh_media(win, current):
                    continue
                raise Halt("模型分析期间窗口已切换，已丢弃旧计划。")
            if ordered is not None and not isinstance(decision, (Finish, Wait)):
                if not ordered or not isinstance(decision, Click) or decision.target != ordered[0]:
                    raise Halt("计划与指定按钮顺序不符，未发送输入。")
            if isinstance(decision, Finish):
                if decision.action == "handoff":
                    raise Halt("请手动接管。" + decision.summary)
                if ordered:
                    raise Halt("指定的按钮顺序尚未完成，已停止。")
                if kind == "act" and not self.completed:
                    raise Halt("尚未执行任何桌面操作，无法确认任务完成。")
                if digits and not re.fullmatch(rf"[0-9]{{{digits}}}", decision.summary.strip()):
                    if reread or index >= MAX_ACTIONS:
                        raise Halt(f"无法确认 {digits} 位数字，请手动核对窗口。")
                    reread = True
                    self.report("observe", f"返回内容不符合 {digits} 位数字要求，重新读取一次，不重复操作。")
                    continue
                return decision.summary
            if reread:
                raise Halt("复核只允许读取窗口，未执行新的操作。")
            if isinstance(decision, Wait):
                if waits >= 2 or index >= MAX_ACTIONS:
                    raise Halt("窗口仍在加载，已达到等待上限，未重复输入。")
                waits += 1
                self.report("wait", f"等待 {decision.seconds} 秒后重新观察 · {win.app}")
                for _ in range(decision.seconds * 5):
                    await asyncio.sleep(.2)
                    self.check()
                continue
            if kind != "act" or index >= MAX_ACTIONS:
                raise Halt("已达到本次任务的操作范围或步数上限，未继续操作。")
            if isinstance(decision, SwitchWindow):
                if not can_switch or isinstance(previous, SwitchWindow):
                    raise Halt("未获跨窗口操作指令或连续切换目标不明确。")
                await self.read_public_excerpt(controls, win)
                win = await self.switch(decision, win)
                shared_controls_win = None
                shared_images_win = None
                self.title, self.identity = win.title, win.identity_fingerprint()
                previous = decision
                continue
            if not can_act:
                raise Halt("仅允许切换窗口和观察。")
            if isinstance(decision, ActionBatch):
                remaining = max(1, MAX_ACTIONS - len(self.completed))
                batch_controls = controls
                batch_win = win
                for step_i, sub in enumerate(decision.steps[:remaining]):
                    self.check()
                    if isinstance(sub, Wait):
                        for _ in range(sub.seconds * 5):
                            await asyncio.sleep(.2)
                            self.check()
                        continue
                    if step_i > 0:
                        if isinstance(sub, (VisualClick, ClickPoint)):
                            break  # Never click stale coordinates without a fresh observation
                        cur_win = await asyncio.to_thread(self.window, True)
                        if cur_win.title != batch_win.title or geometry(cur_win) != geometry(batch_win):
                            break
                        raw_sub = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, cur_win.hwnd)
                        if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_sub):
                            raise Halt("敏感字段拥有焦点，请手动接管。")
                        batch_controls = public_controls(raw_sub)
                        batch_win = cur_win
                    t_act = time.monotonic()
                    await self.act(
                        sub,
                        batch_controls,
                        batch_win,
                        scope,
                        frame if step_i == 0 else None,
                        ocr_targets=ocr_targets if step_i == 0 else None,
                        local_ocr_frame=local_ocr_frame if step_i == 0 else None,
                    )
                    timer.record("exec_ms", (time.monotonic() - t_act) * 1000.0)
                    previous = sub
                _sync_stage_metrics()
                continue
            same_point = (isinstance(decision, (VisualClick, ClickPoint)) and isinstance(previous, (VisualClick, ClickPoint))
                          and abs(decision.x - previous.x) <= 8 and abs(decision.y - previous.y) <= 8)
            if same_point or (decision == previous and not isinstance(decision, Scroll)):
                raise Halt("检测到重复操作，已停止以避免重复输入。")
            previous = decision
            t_act = time.monotonic()
            playback = await self.act(
                decision,
                controls,
                win,
                scope,
                frame,
                ocr_targets=ocr_targets,
                local_ocr_frame=local_ocr_frame,
            )
            timer.record("exec_ms", (time.monotonic() - t_act) * 1000.0)
            _sync_stage_metrics()
            if self.background_only and re.search(r"[只仅]点击(?:一次|1次)", req.message):
                return f"已验证后台点击「{self.completed[-1]['target']}」。"
            if playback and re.search(r"[只仅]点击(?:一次|1次)", req.message):
                # The verified receipt already witnessed the same button toggling.
                # A second plan could undo the user's explicit single click.
                return f"已点击一次「{self.completed[-1]['target']}」，按钮已切换为「{playback[-1]}」。"

    async def act(self, decision, controls, win, scope, frame, *, ocr_targets=None, local_ocr_frame=None):
        from .planner import Click, ClickPoint, Hotkey, Scroll, TypeText, VisualClick
        from .visual import locate
        from .worker_pool import get_cursor_lease
        action = decision.action
        if self.background_only and (not isinstance(decision, Click) or not self._task_grant_valid(win)):
            raise Halt("后台任务只支持授权窗口内的原生按钮单击。")
        expected = None
        visual = None
        visual_needs_shared_image = False
        ocr_list = list(ocr_targets or [])
        params: dict = {}
        if isinstance(decision, VisualClick):
            if frame is None:
                raise Halt("视觉点击需要先授权本次截图分享。")
            try:
                visual = locate(win, frame, decision)
            except ValueError as exc:
                raise Halt(str(exc)) from exc
            visual_needs_shared_image = True
            target = decision.label.strip()
            if not target or is_sensitive_control("", target) or is_sensitive_ocr_text(target):
                raise Halt("目标不明确或涉及敏感信息。")
            for c in controls:
                if c.x <= visual.screen_x < c.x+c.width and c.y <= visual.screen_y < c.y+c.height:
                    if classify_action_risk(action, c.name)["risk_level"] != "standard" or _HANDOFF.search(c.name):
                        raise Halt("落点涉及高风险控件，请手动接管。")
                    if re.search(r"button|link|checkbox|menuitem", c.role, re.I):
                        raise Halt("此位置已有可识别的控件，未执行坐标点击。")
            purpose = f"核对图中标记后点击「{target}」· 横向 {decision.x/10:g}% 纵向 {decision.y/10:g}%"
        elif isinstance(decision, ClickPoint):
            effective_frame = frame or local_ocr_frame
            if effective_frame is None:
                raise Halt("坐标点击需要先获取窗口画面。")
            vx, vy = decision.x, decision.y
            target = decision.label.strip()
            if decision.ocr_id is not None and 1 <= decision.ocr_id <= len(ocr_list):
                blk = ocr_list[decision.ocr_id - 1]
                vx, vy = int(blk["norm_x"]), int(blk["norm_y"])
                target = target or str(blk["text"]).strip()
            if not target or is_sensitive_control("", target) or is_sensitive_ocr_text(target):
                raise Halt("目标不明确或涉及敏感信息。")
            try:
                visual = locate(win, effective_frame, VisualClick(action="visual_click", x=vx, y=vy, label=target))
            except ValueError as exc:
                raise Halt(str(exc)) from exc
            visual_needs_shared_image = frame is not None
            purpose = f"点击 OCR 定位目标「{target}」· 横向 {vx/10:g}% 纵向 {vy/10:g}%"
        elif isinstance(decision, Hotkey):
            keys = normalize_hotkey_keys(decision.keys)
            if not keys:
                raise Halt("快捷键不能为空。")
            combo = "+".join(keys)
            target = combo
            params = {"keys": keys}
            purpose = f"发送快捷键 {combo}"
        elif isinstance(decision, Scroll):
            params = {"delta_y": -3 if decision.direction == "down" else 3}
            regions = [c for i, c in enumerate(controls, 1) if c.scrollable and decision.target in (None, i)]
            if len(regions) != 1:
                raise Halt("请指定可滚动的唯一列表区域。")
            expected = signature(regions[0])
            params["control_id"] = regions[0].control_id
            purpose = "向下滚动" if decision.direction == "down" else "向上滚动"
            target = win.app
        elif isinstance(decision, Click) and not controls and ocr_list:
            if decision.target > len(ocr_list):
                raise Halt("OCR 目标已失效。")
            effective_frame = frame or local_ocr_frame
            if effective_frame is None:
                raise Halt("OCR 点击需要先获取本地窗口画面。")
            blk = ocr_list[decision.target - 1]
            target = str(blk["text"]).strip()
            if not target or is_sensitive_control("", target) or is_sensitive_ocr_text(target):
                raise Halt("目标不明确或涉及敏感信息。")
            vx, vy = int(blk["norm_x"]), int(blk["norm_y"])
            try:
                visual = locate(win, effective_frame, VisualClick(action="visual_click", x=vx, y=vy, label=target))
            except ValueError as exc:
                raise Halt(str(exc)) from exc
            action = "click_point"
            visual_needs_shared_image = frame is not None
            purpose = f"点击 OCR 文本「{target}」· 横向 {vx/10:g}% 纵向 {vy/10:g}%"
        elif isinstance(decision, TypeText) and not controls and ocr_list:
            if decision.target > len(ocr_list):
                raise Halt("OCR 目标已失效。")
            blk = ocr_list[decision.target - 1]
            target = str(blk["text"]).strip()
            if not target or is_sensitive_control("", target) or is_sensitive_ocr_text(target):
                raise Halt("目标不明确或涉及敏感信息。")
            transfer = decision.text == "{{public_text}}" and self.public_text is not None
            if not transfer and (decision.text not in self.req.message or private_message(decision.text)):
                raise Halt("只允许输入用户在本次指令中明确提供的非敏感原文。")
            text = self.public_text if transfer else decision.text
            action = "type_point"
            params = {"x": float(blk["screen_x"]), "y": float(blk["screen_y"]), "text": text, "target": target}
            purpose = f"在 OCR 区域「{target}」输入用户指定的 {len(text)} 个字符"
        else:
            if decision.target > len(controls):
                raise Halt("目标控件已失效。")
            control = controls[decision.target - 1]
            expected = signature(control)
            target = control.name or control.role
            params = {"control_id": control.control_id}
            purpose = f"点击 {control.role}「{target}」"
            if isinstance(decision, TypeText):
                if not control.focused or not re.search(r"edit|textfield|textarea|input|document|combobox", control.role, re.I):
                    raise Halt("未确认可编辑字段拥有焦点。")
                transfer = decision.text == "{{public_text}}" and self.public_text is not None
                if transfer and control.value:
                    raise Halt("目标草稿非空，未覆盖原文。")
                if not transfer and (decision.text not in self.req.message or private_message(decision.text)):
                    raise Halt("只允许输入用户在本次指令中明确提供的非敏感原文。")
                text = self.public_text if transfer else decision.text
                if "\n" in text and not (control.multiline or re.search(r"textarea|document", control.role, re.I)):
                    raise Halt("未确认多行草稿区，不发送回车。")
                params["text"] = text
                purpose = f"在「{target}」输入用户指定的 {len(text)} 个字符"
        if classify_action_risk(action, target, purpose)["risk_level"] != "standard" or _HANDOFF.search(target):
            raise Halt("目标涉及敏感或高影响操作，已交还用户。")
        key = sha256(repr((self.identity, action, target, getattr(decision, "text", ""), tuple(params.get("keys") or ()))).encode()).digest()
        if action != "scroll" and key in self.performed:
            raise Halt("已确认过该步骤，不会重复操作。")
        if self._task_grant_valid(win, needs_image=visual_needs_shared_image):
            token = self._mint_task_token(
                win, action, scope, purpose, "仅操作本机授权窗口", target,
                visual.marker() if visual else None,
                needs_image=visual_needs_shared_image,
            )
        else:
            token = await self.approve(action, scope, purpose, "仅操作本机授权窗口", target,
                                       visual.marker() if visual else None)
            await self._refocus_after_approval()
        await self.foreground()

        def guard_action():
            self.check()
            if visual and repr(self.ctrl.adapter.list_displays()) != self.layout:
                raise Halt("屏幕或缩放已变化，请重新观察。")
            if self._task_grant is not None and not self._task_grant_valid(win, needs_image=visual_needs_shared_image):
                raise Halt("目标窗口身份已变化，本次授权已终止。")

        def validate(ctrl):
            guard_action()
            x, y = win.x + win.width / 2, win.y + win.height / 2
            if ctrl is not None:
                if signature(ctrl) != expected or not ctrl.enabled or ctrl.sensitive or not ctrl.visible:
                    raise Halt("控件或焦点已变化，未发送输入。")
                x, y = ctrl.center()
                if not (win.x <= x < win.x + win.width and win.y <= y < win.y + win.height):
                    raise Halt("控件不在窗口内。")
            if repr(self.ctrl.adapter.list_displays()) != self.layout:
                raise Halt("屏幕或缩放已变化，请重新观察。")
            now = self.window(not self.background_only)
            if self.background_only and (now.minimized or not self.ctrl.adapter.background_button(now, ctrl)):
                raise Halt("后台按钮或所属窗口已变化，未发送输入。")
            if (now.title, now.x, now.y, now.width, now.height) != (win.title, win.x, win.y, win.width, win.height):
                raise Halt("窗口标题或位置已变化，未发送输入。")
            hit_test = getattr(self.ctrl.adapter, "point_in_window", None)
            if not self.background_only and hit_test and not hit_test(win.hwnd, x, y):
                raise Halt("目标区域被遮挡或已失焦，未发送输入。")
            guard_action()

        label = {
            "click": "点击控件",
            "click_point": "点击 OCR 目标",
            "visual_click": "点击画面",
            "type_text": "输入文本",
            "type_point": "OCR 区域输入",
            "scroll": "滚动页面",
            "hotkey": "发送快捷键",
        }[action]
        self.report("execute", f"第 {len(self.completed)+1} 步 · {label}")
        guard_action()

        loop = asyncio.get_running_loop()
        self.stage = "桌面操作与验证"

        def dispatched(receipt):
            self.check()
            self.receipt = receipt
            self.performed.add(key)
            self.pending_action = {"action": action, "target": target[:100]}
            if action in {"click", "visual_click", "click_point"}:
                loop.call_soon_threadsafe(self.report, "execute", f"正在{label}，等待窗口反馈")

        verify_start = time.monotonic()
        lease = get_cursor_lease()
        if visual:
            def _do_visual():
                with lease.hold(self.worker_id):
                    return self.ctrl.visual_click(
                        self.cid, target=visual, purpose=purpose, token=token,
                        guard=guard_action, on_dispatch=dispatched,
                    )
            result = await asyncio.to_thread(_do_visual)
        else:
            def _do_action():
                with (nullcontext() if self.background_only else lease.hold(self.worker_id)):
                    return self.ctrl.execute_action(
                        self.cid, action=action, params=params, purpose=purpose,
                        background_only=self.background_only,
                        approval_token=token, before_input=validate, on_dispatch=dispatched,
                        cancel_event=self.cancelled,
                        on_wait=lambda msg: loop.call_soon_threadsafe(self.report, "wait", msg),
                    )
            result = await asyncio.to_thread(_do_action)
        self.session.metrics["verification_ms"] = self.session.metrics.get("verification_ms", 0) + round((time.monotonic() - verify_start) * 1000)
        if self.pending and self.pending.status == "allowed_once":
            self.pending.status = "cancelled"
        self.check()
        if not result.get("verified"):
            raise Halt(result.get("reason") or "未验证到操作结果，请检查窗口。不会重复执行。")
        playback = getattr(self.receipt, "playback", ())
        self.receipt = self.pending_action = None
        if action in {"type_text", "type_point"}:
            self.public_text = None
        self.performed.add(key)
        self.completed.append({"action": action, "target": target[:100]})
        self.report("verified", f"第 {len(self.completed)} 步已验证 · {label}")
        return playback


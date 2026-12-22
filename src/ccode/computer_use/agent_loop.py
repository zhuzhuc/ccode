"""Bounded automation with one authorized foreground window at a time."""
from __future__ import annotations

import asyncio
import re
import secrets
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .adapter import is_sensitive_control, is_sensitive_ocr_text, resolve_app_spec, window_matches_app
from .planner import DesktopPlanner, Finish, Scroll, SwitchWindow, TypeText, VisualClick, Wait
from .safety import classify_action_risk
from .visual import locate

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
    r"(?P<app>[A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff ._+-]{0,28})",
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
_ACT = re.compile(r"点击|单击|点开|点一下|双击|右键|按下|滚动(?!条)|向[上下]滚|输入(?!框|法|参数|输出)|填写|键入|\b(?:click|double[- ]?click|scroll|type\s|fill)\b", re.I)
_LOOK = re.compile(r"截图|截屏|截个图|截张图|截个屏|截一张图|(?:查看|看看|看下|看一下|描述|读取|识别|分析|检查).{0,14}(?:窗口|屏幕|界面|桌面)|(?:屏幕|窗口|界面).{0,10}(?:什么|显示|内容)|screenshot|(?:look at|inspect|describe|read|see).{0,20}(?:window|screen|interface)", re.I)
_HANDOFF = re.compile(r"登录|登陆|注册|发送|发布|确认订单|购买|支付|付款|转账|\b(?:log\s*in|sign\s*in|send|post|publish|buy)\b", re.I)
_SWITCH = re.compile(r"切换到|切换至|切到|转到|再到|再去|然后在|再在|跨应用|\bswitch to\b|\bthen (?:in|go to)\b", re.I)


def extract_launch_app(message: str) -> str:
    """Extract an explicitly requested application name from '打开 Chrome 截个图' / 'open notepad'."""
    text = _DESKTOP_PREFIX.sub("", (message or "").strip())
    m = _LAUNCH_APP.search(text)
    if not m:
        return ""
    raw = m.group("app").strip()
    # Trim trailing action verbs glued without space (e.g. "谷歌浏览器截个图", "记事本看看", "chrome and screenshot")
    raw = re.split(r"(?:并|然后|再|后|帮我|给我|截个图|截张图|截个屏|截图|截屏|截一张图|我看看|给我看|看看|看下|\s+and\s+|\s+then\s+)", raw, maxsplit=1, flags=re.I)[0].strip()
    raw = re.split(r"搜一下|搜索|播放|暂停|下一首|上一首|切歌|选择|选中|输入(?!法)|键入|点击|点一下|双击|右键|填写|\s+(?:type|click|fill)\b", raw, maxsplit=1, flags=re.I)[0].strip()
    # Don't turn a path or URL prefix into an app. Check the target only:
    # a later typing instruction may itself contain a path.
    if re.match(r":?[\\/]", text[m.start("app") + len(raw):]):
        return ""
    # "运行" is also used for shell commands and project tasks.
    if m.group("run") and resolve_app_spec(raw).get("uncatalogued"):
        return ""
    if not raw or raw == "菜单" or _LAUNCH_NON_APPS.search(raw):
        return ""
    return raw


_FOLLOWUP = re.compile(
    r"^(?:[\s，,。；;]|请|帮我|给我|然后|接着|继续|并且|并|再|后|先)*"
    r"(?:选择|选中|搜一下|搜索(?!框)|播放(?!列表|器)|暂停|下一首|上一首|切歌|关闭|最小化|最大化|返回|确认|取消|打开菜单)")


def _action_requested(text: str, app: str, *, followup: bool) -> bool:
    if _ACT.search(text):
        return True
    if app:
        match = _LAUNCH_APP.search(text)
        text = text[match.start("app") + len(app):]
    return bool((app or followup) and _FOLLOWUP.match(text))


def intent(request, *, has_authorized_window=False) -> str:
    if (request.mode != "agent" or not request.use_tools or request.file_id or request.office_files
            or request.resume_task_id or request.approved_app):
        return ""
    text = request.message.strip()
    explicit = _DESKTOP_PREFIX.match(text)
    if explicit:
        text = text[explicit.end():].strip()
    if not text or _QUESTION.search(text):
        return ""
    locked = request.sandbox_mode == "computer_use" and has_authorized_window
    launch_app = extract_launch_app(text)
    action = _action_requested(text, launch_app, followup=bool(explicit or locked))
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
        cand = (match.group("app") or match.group("en_app") or "").strip()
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
    if (req.computer_images or kind == "vision_probe") and not supports_desktop_images(req):
        return f"{req.provider} 通道未启用图片输入，请切换至支持图片的模型，或关闭截图分享后仅使用控件模式。"
    return ""


@dataclass(slots=True)
class _TaskGrant:
    """Single-task, single-window implicit authorization derived from an explicit user instruction."""
    scope: str
    identity: str
    generation: int
    app: str
    allow_images: bool = False


class Halt(Exception):
    """User-facing reason to finish without trying another tool."""


def public_controls(controls):
    counts = Counter(c.control_id for c in controls)
    return [c for c in controls if c.visible and c.enabled and not c.sensitive
            and c.control_id and counts[c.control_id] == 1
            and not is_sensitive_control(c.role, c.name)
            and not is_sensitive_ocr_text(c.name)][:100]


def signature(c):
    return (c.control_id, c.role, c.name, c.x, c.y, c.width, c.height,
            c.enabled, c.visible, c.focused, c.sensitive)


class DesktopRun:
    def __init__(self, controller, request, report, planner=None):
        self.ctrl, self.req, self.report = controller, request, report
        self.cid = request.conversation_id
        self.session = controller._session(self.cid)
        self.planner = planner or DesktopPlanner(request)
        self.generation = self.session.generation
        self.cancelled = threading.Event()
        self.pending = None
        self.completed = []
        self.model_called = False
        self.status = "failed"
        self._task_grant: _TaskGrant | None = None
        self.recovery: dict[str, str] | None = None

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

    def _mint_task_token(self, win, action, scope, purpose, destination, target="", marker=None) -> str:
        self.check()
        if not self._task_grant_valid(win, needs_image=bool(marker)):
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
        if sandbox and (sandbox.is_fail_closed or sandbox.get_mode(self.cid) not in modes):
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

    async def approve(self, action, scope, purpose, destination, target="", marker=None):
        self.check()
        if not self.req.stream:
            raise Halt("请在交互式聊天中审批本次操作。")
        card = self.ctrl.approvals.create_card(conversation_id=self.cid, action=action,
            scope=scope, purpose=purpose, data_destination=destination, target=target, automatic=True,
            visual_target=marker)
        self.pending = card
        self.report("approval", "请在 Computer 面板核对本次操作与数据去向。")
        while card.status == "pending":
            self.check()
            if card.is_expired():
                card.status = "timed_out"
                break
            await asyncio.sleep(.15)
        self.check()
        if card.status != "allowed_once":
            if card.status in {"denied", "cancelled"}:
                self.status = "cancelled"
            raise Halt("审批超时，已停止。" if card.status == "timed_out" else "操作未获允许，已停止。")
        return card.token

    async def _refocus_after_approval(self):
        """Gently refocus the authorized target window once after user clicks approval inside ccode."""
        pre_win = await asyncio.to_thread(self.window)
        if not pre_win.active or pre_win.minimized:
            self.report("focus", f"正在切回授权窗口 · {pre_win.app}…")
            await asyncio.to_thread(self.ctrl.adapter.focus_window, pre_win.hwnd)
            await asyncio.sleep(0.12)

    async def foreground(self):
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
        preview = self.ctrl.capture_preview(self.cid, hwnd=win.hwnd)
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
        self.report("switch", f"正在切换到 {self.session.authorized_app}")
        switched = await asyncio.to_thread(self.ctrl.execute_action, self.cid, action="switch_app", before_input=self.check)
        if not switched.get("verified"):
            self.report("focus", "系统未自动切换，请在 30 秒内切回新授权的窗口。")
        win = await self.foreground()
        self.completed.append({"action": "switch_window", "target": decision.app, "app": win.app})
        self.report("verified", f"已确认新的前台窗口 · {win.app}")
        return win

    async def share(self, win, dest, remaining, *, include_images: bool | None = None, reason_prefix: str = ""):
        scope = f"{win.app}#{win.hwnd}"
        use_images = self.req.computer_images if include_images is None else bool(include_images)
        if use_images:
            sharing = "该目标窗口的隐私遮挡后截图（仅限此窗口，不含其他窗口或整个桌面）"
        else:
            sharing = "可见控件名称与状态（不含截图）"
        await self.approve("observe", scope, f"{reason_prefix}仅本次任务，向模型发送任务描述和{sharing}，最多 {remaining} 次。", dest)
        self.pending.status = "cancelled"
        self.pending = None
        return scope

    async def run(self, kind):
        if not _DESKTOP.acquire(blocking=False):
            return "已有桌面任务正在执行，请稍后重试。"
        self.session.task_active = True
        try:
            reply = await asyncio.wait_for(self.loop(kind), timeout=300)
            self.status = "completed"
            return reply
        except Halt as exc:
            if self.generation != self.session.generation:
                self.status = "cancelled"
            return str(exc)
        except asyncio.TimeoutError:
            return "桌面任务超时，已停止。请检查当前界面。"
        except Exception as exc:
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
            return "无法完成窗口观察或模型规划。请检查系统权限、模型图像支持与返回格式，未重放桌面操作。"
        finally:
            self._revoke_task_grant()
            self.session.task_active = False
            self.cancelled.set()
            if self.pending and self.pending.status in {"pending", "allowed_once"}:
                self.pending.status = "cancelled"
            _DESKTOP.release()

    async def plan(self, observation, image, *, probe=False):
        self.check(probe=probe)
        self.model_called = True
        task = asyncio.create_task(self.planner(observation, image))
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=.2)
                self.check(probe=probe)
            return task.result()
        finally:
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
                "goal": "Read the number below IMAGE TEST. Return only its six digits as summary.",
            }, path, probe=True)
        self.check(probe=True)
        if not isinstance(result, Finish) or result.action != "done" or result.summary.strip() != code:
            raise Halt(f"{dest} 未正确读出测试图，暂不能确认图像能力。未读取桌面。")
        return f"{dest} 已正确读出随机六位数字。仅验证本次图片传输和识别，未读取桌面或授权截图分享。"

    async def loop(self, kind):
        req = self.req
        if _HANDOFF.search(req.message):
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
        win = await self.authorize()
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
        if req.mode == "agent" and explicit_app:
            self._task_grant = _TaskGrant(
                scope=scope,
                identity=win.identity_fingerprint(),
                generation=self.generation,
                app=win.app,
                allow_images=bool(req.computer_images and supports_desktop_images(req)),
            )
        shared_controls_win: str | None = win.identity_fingerprint() if self._task_grant_valid(win) else None
        shared_images_win: str | None = win.identity_fingerprint() if self._task_grant_valid(win, needs_image=True) else None
        if kind == "act" and self._task_grant_valid(win):
            await self._refocus_after_approval()
        can_switch = kind == "act" and bool(_SWITCH.search(req.message))
        goal = _DESKTOP_PREFIX.sub("", req.message.strip())
        can_act = kind == "act" and _action_requested(goal, extract_launch_app(goal), followup=True)
        previous = None
        waits = 0
        digits = expected_digits(req.message)
        reread = False
        for index in range(MAX_ACTIONS + 1):
            self.check()
            self.report("observe", f"第 {index+1} 次观察 · {win.app}")
            win = await self.foreground() if kind == "act" else await asyncio.to_thread(self.window)
            scope = f"{win.app}#{win.hwnd}"
            win_id = win.identity_fingerprint()
            raw_controls = await asyncio.to_thread(self.ctrl.adapter.inspect_controls, win.hwnd)
            if any(c.focused and (c.sensitive or is_sensitive_control(c.role, c.name)) for c in raw_controls):
                raise Halt("敏感字段拥有焦点，请手动接管。")
            controls = public_controls(raw_controls)
            want_images = bool(req.computer_images) or (shared_images_win == win_id)
            need_visual_fallback = not controls and not want_images and (not can_switch or isinstance(previous, SwitchWindow))
            if need_visual_fallback:
                if not supports_desktop_images(req):
                    self.recovery = {
                        "kind": "switch_vision_model",
                        "provider": req.provider,
                        "model": req.model,
                        "app": win.app,
                    }
                    raise Halt(
                        f"当前窗口「{win.app}」没有可读取的控件（悬浮窗画面仅为本地预览，未发送给模型）。"
                        f"当前通道 {req.provider} / {req.model} 不支持图片输入，无法使用视觉定位。"
                        "请切换至支持图片的模型后重试，或手动接管完成操作。"
                    )
                if not req.stream:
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
                scope = await self.share(
                    win,
                    dest,
                    MAX_ACTIONS + 1 - index,
                    include_images=True,
                    reason_prefix=f"当前窗口「{win.app}」没有可读取的控件。",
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
            frame = await asyncio.to_thread(self.capture) if want_images else None
            image = frame.path if frame else None
            current = await asyncio.to_thread(self.window, kind == "act")
            if current.title != win.title:
                raise Halt("观察期间窗口内容已切换，请检查后重新发起任务。")
            title_in_goal = win.title if win.title and win.title.casefold() in req.message.casefold() else ""
            observation = {"goal": req.message, "mode": "observe" if reread else kind, "verified_actions": list(self.completed),
                           "current_app": win.app, "requested_window": title_in_goal,
                           "can_act": can_act and index < MAX_ACTIONS,
                           "switch_window": can_switch and not isinstance(previous, SwitchWindow) and index < MAX_ACTIONS,
                           "visual_click": can_act and bool(frame) and index < MAX_ACTIONS,
                           "controls": [{"id": i, "role": c.role[:60], "name": c.name[:100],
                                         "focused": c.focused, "scrollable": c.scrollable,
                                         "scroll_y": c.scroll_y} for i, c in enumerate(controls, 1)]}
            if reread:
                observation.update(can_act=False, visual_click=False, switch_window=False,
                    verification=f"Read again from left to right, counting repeated digits. Return exactly {digits} digits.")
            self.check()
            self.report("planning", f"正在分析第 {index+1} 次观察 · {dest}")
            decision = await self.plan(observation, image)
            self.check()
            current = await asyncio.to_thread(self.window, kind == "act")
            if current.title != win.title:
                raise Halt("模型分析期间窗口已切换，已丢弃旧计划。")
            if isinstance(decision, Finish):
                if decision.action == "handoff":
                    raise Halt("请手动接管。" + decision.summary)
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
                win = await self.switch(decision, win)
                shared_controls_win = None
                shared_images_win = None
                previous = decision
                continue
            if not can_act:
                raise Halt("仅允许切换窗口和观察。")
            same_point = (isinstance(decision, VisualClick) and isinstance(previous, VisualClick)
                          and abs(decision.x - previous.x) <= 8 and abs(decision.y - previous.y) <= 8)
            if same_point or (decision == previous and not isinstance(decision, Scroll)):
                raise Halt("检测到重复操作，已停止以避免重复输入。")
            previous = decision
            await self.act(decision, controls, win, scope, frame)
            await asyncio.sleep(.25)

    async def act(self, decision, controls, win, scope, frame):
        action = decision.action
        expected = None
        visual = None
        if isinstance(decision, VisualClick):
            if frame is None:
                raise Halt("视觉点击需要先授权本次截图分享。")
            try:
                visual = locate(win, frame, decision)
            except ValueError as exc:
                raise Halt(str(exc)) from exc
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
        elif isinstance(decision, Scroll):
            params = {"delta_y": -3 if decision.direction == "down" else 3}
            purpose = "向下滚动" if decision.direction == "down" else "向上滚动"
            target = win.app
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
                if decision.text not in self.req.message or is_sensitive_ocr_text(decision.text):
                    raise Halt("只允许输入用户在本次指令中明确提供的非敏感原文。")
                params["text"] = decision.text
                purpose = f"在「{target}」输入：{decision.text}"
        if classify_action_risk(action, target, purpose)["risk_level"] != "standard" or _HANDOFF.search(target):
            raise Halt("目标涉及敏感或高影响操作，已交还用户。")
        if self._task_grant_valid(win, needs_image=bool(visual)):
            token = self._mint_task_token(
                win, action, scope, purpose, "仅操作本机授权窗口", target,
                visual.marker() if visual else None,
            )
        else:
            token = await self.approve(action, scope, purpose, "仅操作本机授权窗口", target,
                                       visual.marker() if visual else None)
            await self._refocus_after_approval()
        await self.foreground()

        def guard_action():
            self.check()
            if self._task_grant is not None and not self._task_grant_valid(win, needs_image=bool(visual)):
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
            now = self.window(True)
            if (now.title, now.x, now.y, now.width, now.height) != (win.title, win.x, win.y, win.width, win.height):
                raise Halt("窗口标题或位置已变化，未发送输入。")
            hit_test = getattr(self.ctrl.adapter, "point_in_window", None)
            if hit_test and not hit_test(win.hwnd, x, y):
                raise Halt("目标区域被遮挡或已失焦，未发送输入。")
            guard_action()

        label = {"click": "点击控件", "visual_click": "点击画面", "type_text": "输入文本", "scroll": "滚动页面"}[action]
        self.report("execute", f"第 {len(self.completed)+1} 步 · {label}")
        guard_action()
        if visual:
            result = await asyncio.to_thread(self.ctrl.visual_click, self.cid, target=visual,
                                             purpose=purpose, token=token, guard=guard_action)
        else:
            loop = asyncio.get_running_loop()
            result = await asyncio.to_thread(self.ctrl.execute_action, self.cid, action=action,
                params=params, purpose=purpose, approval_token=token, before_input=validate,
                cancel_event=self.cancelled, on_wait=lambda msg: loop.call_soon_threadsafe(self.report, "wait", msg))
        if self.pending and self.pending.status == "allowed_once":
            self.pending.status = "cancelled"
        self.check()
        if not result.get("verified"):
            raise Halt(result.get("reason") or "未验证到操作结果，请检查窗口。不会重复执行。")
        self.completed.append({"action": action, "target": target[:100]})
        self.report("verified", f"第 {len(self.completed)} 步已验证 · {label}")


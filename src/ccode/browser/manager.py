"""Persistent built-in Chromium browser manager driven by CDP (macOS & Windows)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.parse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .cdp import CdpError, CdpSession

_STEALTH_SCRIPT = r"""
(() => {
  try {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined, configurable: true });
  } catch {}
})();
"""

_SNAPSHOT_JS = r"""
((maxElements, maxText) => {
  const isVisible = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') <= 0.02) {
      return false;
    }
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    if (r.bottom < -120 || r.top > window.innerHeight + 240 || r.right < -80 || r.left > window.innerWidth + 80) {
      return false;
    }
    return true;
  };

  // Keep the original nodes in a CDP isolated world. Page scripts cannot forge refs.
  const refs = new Map();
  const focus = document.activeElement;
  globalThis.ccodeFocusUnchanged = () => document.activeElement === focus &&
    (focus === document.body || [...refs.values()].some(entry =>
      entry.el === focus && entry.signature === identity(focus)));
  const identity = el => JSON.stringify([el.tagName, el.type, el.role, el.href, el.id, el.name,
    el.getAttribute('aria-label'), el.title, el.placeholder, el.form?.action, el.formAction,
    el.isContentEditable ? '' : el.innerText, el.labels?.[0]?.innerText, el.autocomplete,
    ['button', 'submit', 'reset'].includes(el.type) ? el.value : '']);
  globalThis.ccodeTarget = ref => {
    const saved = refs.get(ref);
    if (!saved) return null;
    const { el, signature } = saved;
    if (!el.isConnected || el.matches(':disabled,[aria-disabled="true"]') ||
        !isVisible(el) || identity(el) !== signature) return null;
    return el;
  };

  const selector = [
    'a[href]',
    'button',
    'input:not([type="hidden"])',
    'textarea',
    'select',
    '[role="button"]',
    '[role="link"]',
    '[role="textbox"]',
    '[role="searchbox"]',
    '[role="combobox"]',
    '[role="tab"]',
    '[role="menuitem"]',
    '[role="checkbox"]',
    '[role="switch"]',
    '[contenteditable="true"]',
    '[contenteditable=""]'
  ].join(',');

  const nodes = Array.from(document.querySelectorAll(selector));
  const elements = [];
  let hasPassword = false;
  let ref = 0;

  for (const el of nodes) {
    if (!isVisible(el)) continue;
    const tag = (el.tagName || '').toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'input' && type === 'password') hasPassword = true;
    const r = el.getBoundingClientRect();
    const role = (el.getAttribute('role') || '').toLowerCase();
    const aria = (el.getAttribute('aria-label') || el.getAttribute('title') || '').trim();
    const placeholder = (el.getAttribute('placeholder') || '').trim();
    let label = aria;
    if (!label && el.id) {
      try {
        const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (lbl) label = (lbl.innerText || lbl.textContent || '').trim();
      } catch {}
    }
    if (!label && ['button', 'submit', 'reset'].includes(type)) label = el.value;
    if (!label) label = (el.isContentEditable || tag === 'textarea' ? placeholder :
      (el.innerText || el.textContent || placeholder || '')).trim();
    label = label.replace(/\s+/g, ' ').slice(0, 96);
    if (!label && !placeholder && tag === 'a') {
      const img = el.querySelector('img[alt]');
      if (img) label = (img.getAttribute('alt') || '').trim().slice(0, 80);
    }
    if (!label && !placeholder && !['input', 'textarea', 'select'].includes(tag)) continue;

    ref += 1;
    const isSecret = type === 'password' || type === 'file' ||
      /password|passwd|otp|verification|one-time-code|cc-number|cc-csc|验证码|密码/i.test(
        [el.name, el.id, aria, placeholder, label, el.autocomplete].join(' '));
    if (!isSecret) refs.set(ref, { el, signature: identity(el) });

    const item = {
      ref,
      tag,
      role: role || tag,
      name: label || placeholder || `${tag}#${ref}`,
      rect: { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) },
    };
    if (type) item.type = type;
    if (placeholder && placeholder !== item.name) item.placeholder = placeholder.slice(0, 80);
    if (el === document.activeElement) item.focused = true;
    if (el.type === 'submit' && el.form) item.submits = true;
    if (tag === 'a' && el.href) item.href = String(el.href).slice(0, 180);
    if (type === 'checkbox' || type === 'radio') item.checked = !!el.checked;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') item.disabled = true;
    if (isSecret) item.sensitive = true;

    elements.push(item);
    if (elements.length >= maxElements) break;
  }

  const rawText = (document.body?.innerText || '').replace(/\n{3,}/g, '\n\n').trim();
  const title = document.title || '';
  const url = location.href || '';
  const loginHintRe = /\b(sign\s*in|log\s*in|authenticate|two-factor|2fa|passkey|sso|oauth)\b|登录|扫码登录|账号密码|二次验证|短信验证码/i;
  const captchaRe = /\b(captcha|recaptcha|hcaptcha|turnstile|verify you are human|are you a robot)\b|人机验证|滑动验证|安全验证|拖动滑块/i;
  const captchaFrame = Array.from(document.querySelectorAll('iframe')).some(f =>
    /recaptcha|hcaptcha|challenges\.cloudflare|captcha/i.test(`${f.src || ''} ${f.title || ''}`)
  );

  return {
    url,
    title,
    scroll_y: Math.round(window.scrollY || 0),
    scroll_height: Math.round(document.documentElement?.scrollHeight || document.body?.scrollHeight || 0),
    viewport_width: window.innerWidth || 0,
    viewport_height: window.innerHeight || 0,
    elements,
    text: rawText.slice(0, maxText),
    has_password_field: hasPassword,
    looks_like_login_page: hasPassword || (loginHintRe.test(`${title} ${url}`) && elements.length <= 45),
    looks_like_captcha: captchaFrame || captchaRe.test(rawText.slice(0, 1800)),
  };
})
"""


def find_chromium_binary() -> str | None:
    """Locate an installed Chromium-based browser (Chrome, Edge, Brave, Chromium) across macOS/Windows/Linux."""
    env_override = (os.environ.get("CCODE_BROWSER_PATH") or os.environ.get("CHROME_PATH") or "").strip()
    if env_override and Path(env_override).is_file():
        return env_override

    candidates: list[str] = []
    if sys.platform == "darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Arc.app/Contents/MacOS/Arc",
            "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
        ]
    elif os.name == "nt":
        prog = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        for base in (prog, prog86, local):
            if not base:
                continue
            candidates.extend([
                os.path.join(base, r"Google\Chrome\Application\chrome.exe"),
                os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                os.path.join(base, r"BraveSoftware\Brave-Browser\Application\brave.exe"),
                os.path.join(base, r"Chromium\Application\chrome.exe"),
            ])
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
            hit = shutil.which(name)
            if hit:
                candidates.append(hit)

    for path in candidates:
        if path and Path(path).is_file():
            return path
    return None


def normalize_browser_url(raw: str) -> str:
    """Turn a user-entered address or query into a clean navigable URL."""
    text = (raw or "").strip()
    if not text:
        return "about:blank"
    lower = text.lower()
    if lower in {"about:blank", "chrome://newtab"}:
        return "about:blank"
    if lower.startswith(("http://", "https://")):
        return text
    if lower.startswith(("javascript:", "file:", "data:")):
        raise ValueError("不支持打开该协议地址，请使用 http:// 或 https://")
    # Localhost / IP / domain-like input
    if " " not in text and (
        lower.startswith(("localhost", "127.0.0.1", "[::1]"))
        or ("." in text and not text.startswith("."))
    ):
        scheme = "http://" if lower.startswith(("localhost", "127.0.0.1", "[::1]")) else "https://"
        return scheme + text
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(text)


_SPECIAL_KEYS: dict[str, tuple[str, int, str]] = {
    "Enter": ("Enter", 13, "\r"),
    "Return": ("Enter", 13, "\r"),
    "Tab": ("Tab", 9, ""),
    "Backspace": ("Backspace", 8, ""),
    "Escape": ("Escape", 27, ""),
    "Delete": ("Delete", 46, ""),
    "ArrowUp": ("ArrowUp", 38, ""),
    "ArrowDown": ("ArrowDown", 40, ""),
    "ArrowLeft": ("ArrowLeft", 37, ""),
    "ArrowRight": ("ArrowRight", 39, ""),
    "Home": ("Home", 36, ""),
    "End": ("End", 35, ""),
    "PageUp": ("PageUp", 33, ""),
    "PageDown": ("PageDown", 34, ""),
    " ": ("Space", 32, " "),
}


@dataclass
class PendingBrowserApproval:
    token: str
    action: str
    target: str
    reason: str
    event: asyncio.Event
    decision: str = "pending"


class BuiltinBrowserManager:
    """Manages ccode's built-in Chromium instance, persistent login profile, screencast, and CDP actions."""

    def __init__(self, base_dir: Path, *, binary_path: str | None = None) -> None:
        self.base_dir = Path(base_dir)
        self.profile_dir = self.base_dir / "browser_profile"
        self.shots_dir = self.base_dir / "browser_shots"
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        self._explicit_binary = binary_path

        self._proc: subprocess.Popen[bytes] | None = None
        self._port: int = 0
        self._mode: str = "embedded"  # "embedded" (headless streaming) or "window" (visible pop-out Chrome/Edge)
        self._cdp: CdpSession | None = None
        self._active_target_id: str = ""
        self._snapshot_context: int | None = None
        self._viewport_w: int = 1280
        self._viewport_h: int = 820
        self._dpr: float = 1.0
        self._screencast_active: bool = False
        self._last_frame_b64: str = ""
        self._last_frame_ts: float = 0.0
        self._url: str = "about:blank"
        self._title: str = "新标签页"
        self._loading: bool = False
        self._tabs: list[dict[str, Any]] = []
        self._logged_in_hosts: list[dict[str, Any]] = []

        self._viewers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._lifecycle_lock = asyncio.Lock()
        self._cursor_seq: int = 0
        self._last_cursor: dict[str, Any] | None = None

        # AI agent coordination state
        self.ai_active: bool = False
        self.agent_busy = False
        self.page_revision = 0
        self._planned_revision: int | None = None
        self.ai_paused: bool = False
        self.ai_status: str = "idle"  # idle | running | awaiting_login | awaiting_approval | paused
        self.ai_message: str = ""
        self.human_takeover: bool = False
        self._resume_event: asyncio.Event | None = None
        self._abort_requested: bool = False
        self._pending_approval: PendingBrowserApproval | None = None
        self._shot_index: dict[str, Path] = {}

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._cdp is not None and self._cdp.connected

    def binary(self) -> str | None:
        return self._explicit_binary or find_chromium_binary()

    def status_dict(self) -> dict[str, Any]:
        bin_path = self.binary()
        ap = self._pending_approval
        return {
            "available": bool(bin_path),
            "binary": Path(bin_path).name if bin_path else "",
            "running": self.running,
            "mode": self._mode,
            "url": self._url,
            "title": self._title,
            "loading": self._loading,
            "viewport": {"width": self._viewport_w, "height": self._viewport_h, "dpr": self._dpr},
            "tabs": list(self._tabs),
            "active_target_id": self._active_target_id,
            "logged_in_hosts": list(self._logged_in_hosts),
            "profile_dir": str(self.profile_dir),
            "ai_active": self.ai_active,
            "ai_paused": self.ai_paused,
            "ai_status": self.ai_status,
            "ai_message": self.ai_message,
            "human_takeover": self.human_takeover,
            "cursor": dict(self._last_cursor) if self._last_cursor else None,
            "pending_approval": {
                "token": ap.token,
                "action": ap.action,
                "target": ap.target,
                "reason": ap.reason,
            } if ap and ap.decision == "pending" else None,
        }

    def _broadcast(self, payload: dict[str, Any]) -> None:
        dead: list[asyncio.Queue[dict[str, Any]]] = []
        for q in list(self._viewers):
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(payload)
            except Exception:
                dead.append(q)
        for q in dead:
            self._viewers.discard(q)

    def broadcast_state(self) -> None:
        self._broadcast({"type": "state", **self.status_dict()})

    def _emit_cursor(self, x: float, y: float, action: str, label: str = "") -> None:
        self._cursor_seq += 1
        rel_x = max(0.01, min(0.99, x / max(1, self._viewport_w)))
        rel_y = max(0.01, min(0.99, y / max(1, self._viewport_h)))
        self._last_cursor = {
            "x": round(x, 1),
            "y": round(y, 1),
            "rel_x": round(rel_x, 4),
            "rel_y": round(rel_y, 4),
            "action": action,
            "label": (label or "")[:40],
            "seq": self._cursor_seq,
        }
        self._broadcast({"type": "cursor", **self._last_cursor})

    async def attach_viewer(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._viewers.add(queue)
        queue.put_nowait({"type": "state", **self.status_dict()})
        if self._last_frame_b64:
            queue.put_nowait({
                "type": "frame",
                "target_id": self._active_target_id,
                "data": self._last_frame_b64,
                "width": self._viewport_w,
                "height": self._viewport_h,
            })
        if self.running and not self._screencast_active:
            await self._start_screencast()

    async def detach_viewer(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._viewers.discard(queue)
        if not self._viewers and self._screencast_active and self._cdp and self._cdp.connected:
            try:
                await self._cdp.send("Page.stopScreencast", timeout=3.0)
            except Exception:
                pass
            self._screencast_active = False

    async def start(
        self,
        *,
        mode: str = "embedded",
        url: str | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> dict[str, Any]:
        target_mode = "window" if mode == "window" else "embedded"
        if width and width >= 320:
            self._viewport_w = min(2200, int(width))
        if height and height >= 240:
            self._viewport_h = min(1600, int(height))

        async with self._lifecycle_lock:
            if self.running and self._mode == target_mode:
                if url:
                    await self.navigate(url)
                await self._refresh_tabs()
                await self._refresh_cookies_summary()
                self.broadcast_state()
                return self.status_dict()

            resume_url = url or (self._url if self._url and self._url != "about:blank" else None)
            if self.running and self._mode != target_mode:
                await self._stop_unlocked()

            binary = self.binary()
            if not binary:
                raise RuntimeError("未检测到 Chrome / Edge / Brave 浏览器，请先安装 Chrome 或 Edge 后重试。")

            self._mode = target_mode
            self._port = 0
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            # Let Chromium own the profile locks and atomically bind a free port.
            # Never attach to a port from the preceding browser session.
            (self.profile_dir / "DevToolsActivePort").unlink(missing_ok=True)

            args = [
                binary,
                "--remote-debugging-port=0",
                "--remote-debugging-address=127.0.0.1",
                f"--user-data-dir={self.profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-networking",
                "--disable-sync",
                "--disable-infobars",
                "--disable-blink-features=AutomationControlled",
                "--lang=zh-CN",
                f"--window-size={self._viewport_w},{self._viewport_h}",
            ]
            if target_mode == "embedded":
                args.extend(["--headless=new", "--hide-scrollbars"])
            if sys.platform.startswith("linux"):
                args.append("--disable-dev-shm-usage")
            initial_url = normalize_browser_url(resume_url) if resume_url else "about:blank"
            args.append("about:blank")

            creationflags = 0
            if os.name == "nt":
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if target_mode == "embedded" else 0
            self._proc = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )

            try:
                targets = await self._wait_for_cdp_targets(timeout=30.0)
                page_target = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                if page_target is None:
                    raise RuntimeError("内建浏览器启动超时，未能连接到调试端口。")
                await self._attach_target(page_target["id"], page_target["webSocketDebuggerUrl"])
            except (Exception, asyncio.CancelledError):
                await self._stop_unlocked()
                raise
            if initial_url != "about:blank":
                await self.navigate(initial_url)
            await self._refresh_tabs()
            await self._refresh_cookies_summary()
            self.broadcast_state()
            return self.status_dict()

    async def _wait_for_cdp_targets(self, timeout: float = 14.0) -> list[dict[str, Any]]:
        deadline = time.monotonic() + timeout
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            while time.monotonic() < deadline:
                if self._proc is not None and self._proc.poll() is not None:
                    raise RuntimeError(f"浏览器进程提前退出（exit={self._proc.returncode}）")
                try:
                    if not self._port:
                        lines = (self.profile_dir / "DevToolsActivePort").read_text(encoding="ascii").splitlines()
                        if len(lines) < 2 or not (0 < int(lines[0]) < 65536):
                            raise ValueError("Incomplete DevToolsActivePort")
                        self._port = int(lines[0])
                    resp = await client.get(f"http://127.0.0.1:{self._port}/json/list")
                    if resp.status_code == 200:
                        data = resp.json()
                        if isinstance(data, list) and any(t.get("type") == "page" for t in data):
                            return data
                except Exception:
                    pass
                await asyncio.sleep(0.18)
        return []

    async def _attach_target(self, target_id: str, ws_url: str) -> None:
        if self._cdp is not None:
            try:
                if self._screencast_active:
                    await self._cdp.send("Page.stopScreencast", timeout=2.0)
            except Exception:
                pass
            await self._cdp.close()
        self._screencast_active = False

        cdp = CdpSession(ws_url)
        await cdp.connect(timeout=10.0)
        self._cdp = cdp
        self._active_target_id = target_id
        self._last_frame_b64 = ""
        self._snapshot_context = None
        self.page_revision += 1

        cdp.on("Page.screencastFrame", lambda params: self._on_screencast_frame(cdp, params))
        cdp.on("Page.frameNavigated", self._on_frame_navigated)
        cdp.on("Page.navigatedWithinDocument", self._on_navigated_within_doc)
        cdp.on("Page.loadEventFired", self._on_load_event)
        cdp.on("Page.frameStartedLoading", self._on_started_loading)
        cdp.on("Page.frameStoppedLoading", self._on_stopped_loading)

        await cdp.send("Page.enable")
        await cdp.send("Runtime.enable")
        await cdp.send("Network.enable")
        try:
            await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": _STEALTH_SCRIPT})
        except Exception:
            pass
        if self._mode == "embedded":
            await self._apply_viewport()
        await self._sync_url_title()
        if self._viewers:
            self.broadcast_state()
            await self._start_screencast()
            await self._push_single_frame()

    async def _apply_viewport(self) -> None:
        if not self._cdp or not self._cdp.connected or self._mode != "embedded":
            return
        try:
            await self._cdp.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": self._viewport_w,
                    "height": self._viewport_h,
                    "deviceScaleFactor": min(2.0, max(1.0, self._dpr)),
                    "mobile": False,
                },
            )
        except Exception:
            pass

    async def _start_screencast(self) -> None:
        if not self._cdp or not self._cdp.connected:
            return
        try:
            await self._cdp.send(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": 82,
                    "maxWidth": int(self._viewport_w * min(2.0, max(1.0, self._dpr))),
                    "maxHeight": int(self._viewport_h * min(2.0, max(1.0, self._dpr))),
                    "everyNthFrame": 1,
                },
            )
            self._screencast_active = True
        except Exception:
            self._screencast_active = False

    async def _push_single_frame(self) -> None:
        if not self._cdp or not self._cdp.connected or not self._viewers:
            return
        try:
            cdp = self._cdp
            res = await cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 82}, timeout=6.0)
            data = res.get("data") or ""
            if data and self._cdp is cdp:
                self._last_frame_b64 = data
                self._last_frame_ts = time.time()
                self._broadcast({
                    "type": "frame",
                    "target_id": self._active_target_id,
                    "data": data,
                    "width": self._viewport_w,
                    "height": self._viewport_h,
                })
        except Exception:
            pass

    async def _on_screencast_frame(self, cdp: CdpSession, params: dict[str, Any]) -> None:
        sid = params.get("sessionId")
        data = params.get("data") or ""
        if cdp.connected and sid is not None:
            try:
                await cdp.send("Page.screencastFrameAck", {"sessionId": sid}, timeout=3.0)
            except Exception:
                pass
        if data and self._cdp is cdp:
            self._last_frame_b64 = data
            self._last_frame_ts = time.time()
            self._broadcast({
                "type": "frame",
                "target_id": self._active_target_id,
                "data": data,
                "width": self._viewport_w,
                "height": self._viewport_h,
            })

    async def _on_frame_navigated(self, params: dict[str, Any]) -> None:
        frame = params.get("frame") or {}
        if not frame.get("parentId"):
            self.page_revision += 1
            url = frame.get("url")
            if url:
                self._url = str(url)
            await self._sync_url_title()
            await self._refresh_tabs()
            await self._refresh_cookies_summary()
            self.broadcast_state()

    async def _on_navigated_within_doc(self, params: dict[str, Any]) -> None:
        self.page_revision += 1
        url = params.get("url")
        if url:
            self._url = str(url)
            await self._sync_url_title()
            self.broadcast_state()

    async def _on_started_loading(self, _params: dict[str, Any]) -> None:
        self._loading = True
        self.broadcast_state()

    async def _on_stopped_loading(self, _params: dict[str, Any]) -> None:
        self._loading = False
        await self._sync_url_title()
        await self._refresh_tabs()
        await self._refresh_cookies_summary()
        self.broadcast_state()
        await self._push_single_frame()

    async def _on_load_event(self, _params: dict[str, Any]) -> None:
        self._loading = False
        await self._sync_url_title()
        await self._refresh_cookies_summary()
        self.broadcast_state()
        await self._push_single_frame()

    async def _sync_url_title(self) -> None:
        if not self._cdp or not self._cdp.connected:
            return
        try:
            res = await self._cdp.send(
                "Runtime.evaluate",
                {"expression": "({url: location.href, title: document.title})", "returnByValue": True},
                timeout=3.0,
            )
            val = (res.get("result") or {}).get("value")
            if isinstance(val, dict):
                if val.get("url"):
                    self._url = str(val["url"])
                self._title = str(val.get("title") or self._url or "新标签页")
        except Exception:
            pass

    async def _refresh_tabs(self) -> list[dict[str, Any]]:
        if not self._port or not self._proc or self._proc.poll() is not None:
            self._tabs = []
            return []
        try:
            async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
                resp = await client.get(f"http://127.0.0.1:{self._port}/json/list")
                if resp.status_code == 200:
                    raw = resp.json()
                    pages = [
                        {
                            "id": str(t.get("id") or ""),
                            "title": str(t.get("title") or t.get("url") or "新标签页")[:80],
                            "url": str(t.get("url") or "about:blank"),
                            "ws_url": str(t.get("webSocketDebuggerUrl") or ""),
                            "active": str(t.get("id") or "") == self._active_target_id,
                        }
                        for t in raw
                        if isinstance(t, dict) and t.get("type") == "page"
                    ]
                    self._tabs = [
                        {k: v for k, v in p.items() if k != "ws_url"}
                        for p in pages
                    ]
                    return pages
        except Exception:
            pass
        return []

    async def _refresh_cookies_summary(self) -> list[dict[str, Any]]:
        if not self._cdp or not self._cdp.connected:
            return []
        try:
            res = await self._cdp.send("Network.getAllCookies", timeout=3.0)
            cookies = res.get("cookies") or []
            counts: dict[str, int] = {}
            for c in cookies:
                if not isinstance(c, dict):
                    continue
                domain = str(c.get("domain") or "").lstrip(".").lower()
                if not domain:
                    continue
                counts[domain] = counts.get(domain, 0) + 1
            summary = [
                {"host": host, "cookies": cnt}
                for host, cnt in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:40]
            ]
            self._logged_in_hosts = summary
            return summary
        except Exception:
            return self._logged_in_hosts

    async def _stop_unlocked(self) -> None:
        self._screencast_active = False
        if self._cdp is not None:
            # Give Chromium time to flush the persistent profile before the process fallback.
            if self._cdp.connected and self._proc and self._proc.poll() is None:
                try:
                    await self._cdp.send("Browser.close", timeout=2.0)
                except CdpError:
                    pass  # The socket can close before the command response.
                try:
                    await asyncio.to_thread(self._proc.wait, 4.0)
                except subprocess.TimeoutExpired:
                    pass
            try:
                await self._cdp.close()
            except Exception:
                pass
            self._cdp = None
        if self._proc is not None:
            proc = self._proc
            self._proc = None
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        await asyncio.to_thread(proc.wait, 2.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        await asyncio.to_thread(proc.wait, 2.0)
            except Exception:
                pass
        self._port = 0
        self._active_target_id = ""
        self._last_frame_b64 = ""
        self._snapshot_context = None
        self._tabs = []
        self._loading = False
        self._last_cursor = None

    async def stop(self) -> dict[str, Any]:
        self.abort_agent()
        async with self._lifecycle_lock:
            await self._stop_unlocked()
            self._last_frame_b64 = ""
            self.broadcast_state()
            return self.status_dict()

    async def switch_mode(self, mode: str) -> dict[str, Any]:
        target_mode = "window" if mode == "window" else "embedded"
        return await self.start(mode=target_mode, url=self._url if self._url != "about:blank" else None)

    async def ensure_running(self) -> None:
        if not self.running:
            await self.start(mode=self._mode)

    async def resize(self, width: int, height: int, dpr: float = 1.0) -> None:
        w = max(320, min(2200, int(width)))
        h = max(240, min(1600, int(height)))
        scale = min(2.0, max(1.0, float(dpr or 1.0)))
        if w == self._viewport_w and h == self._viewport_h and abs(scale - self._dpr) < 0.05:
            return
        self._viewport_w = w
        self._viewport_h = h
        self._dpr = scale
        if self.running and self._mode == "embedded":
            await self._apply_viewport()
            if self._screencast_active:
                try:
                    await self._cdp.send("Page.stopScreencast", timeout=2.0)
                except Exception:
                    pass
                await self._start_screencast()
            await self._push_single_frame()

    async def navigate(self, url: str) -> dict[str, Any]:
        await self.ensure_running()
        normalized = normalize_browser_url(url)
        self._loading = True
        self._url = normalized
        self.broadcast_state()
        result = await self._cdp.send("Page.navigate", {"url": normalized}, timeout=20.0)
        if result.get("errorText") or result.get("isDownload"):
            self._loading = False
            await self._sync_url_title()
            self.broadcast_state()
            raise ValueError("网页未能打开，请检查地址、网络或下载提示。")
        await asyncio.sleep(0.35)
        await self._sync_url_title()
        await self._refresh_tabs()
        await self._refresh_cookies_summary()
        self.broadcast_state()
        await self._push_single_frame()
        return {"url": self._url, "title": self._title}

    async def back(self) -> dict[str, Any]:
        await self.ensure_running()
        hist = await self._cdp.send("Page.getNavigationHistory")
        idx = int(hist.get("currentIndex") or 0)
        entries = hist.get("entries") or []
        if idx > 0 and idx - 1 < len(entries):
            await self._cdp.send("Page.navigateToHistoryEntry", {"entryId": entries[idx - 1]["id"]})
            await asyncio.sleep(0.3)
            await self._sync_url_title()
            self.broadcast_state()
            await self._push_single_frame()
        return {"url": self._url, "title": self._title}

    async def forward(self) -> dict[str, Any]:
        await self.ensure_running()
        hist = await self._cdp.send("Page.getNavigationHistory")
        idx = int(hist.get("currentIndex") or 0)
        entries = hist.get("entries") or []
        if idx + 1 < len(entries):
            await self._cdp.send("Page.navigateToHistoryEntry", {"entryId": entries[idx + 1]["id"]})
            await asyncio.sleep(0.3)
            await self._sync_url_title()
            self.broadcast_state()
            await self._push_single_frame()
        return {"url": self._url, "title": self._title}

    async def reload(self) -> dict[str, Any]:
        await self.ensure_running()
        await self._cdp.send("Page.reload", {"ignoreCache": False})
        await asyncio.sleep(0.35)
        await self._sync_url_title()
        self.broadcast_state()
        await self._push_single_frame()
        return {"url": self._url, "title": self._title}

    async def new_tab(self, url: str = "about:blank") -> dict[str, Any]:
        await self.ensure_running()
        normalized = normalize_browser_url(url)
        async with httpx.AsyncClient(timeout=4.0, trust_env=False) as client:
            resp = await client.put(f"http://127.0.0.1:{self._port}/json/new?{urllib.parse.quote(normalized, safe=':/?&=%')}")
            if resp.status_code != 200:
                resp = await client.get(f"http://127.0.0.1:{self._port}/json/new?{urllib.parse.quote(normalized, safe=':/?&=%')}")
            data = resp.json()
        tid = str(data.get("id") or "")
        ws_url = str(data.get("webSocketDebuggerUrl") or "")
        if tid and ws_url:
            await self._attach_target(tid, ws_url)
        await self._refresh_tabs()
        self.broadcast_state()
        return self.status_dict()

    async def activate_tab(self, target_id: str) -> dict[str, Any]:
        await self.ensure_running()
        pages = await self._refresh_tabs()
        hit = next((p for p in pages if p["id"] == target_id and p.get("ws_url")), None)
        if hit is None:
            raise ValueError("未找到指定标签页")
        try:
            async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
                await client.get(f"http://127.0.0.1:{self._port}/json/activate/{target_id}")
        except Exception:
            pass
        await self._attach_target(hit["id"], hit["ws_url"])
        await self._refresh_tabs()
        self.broadcast_state()
        return self.status_dict()

    async def close_tab(self, target_id: str) -> dict[str, Any]:
        await self.ensure_running()
        pages = await self._refresh_tabs()
        if len(pages) <= 1:
            await self.navigate("about:blank")
            return self.status_dict()
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
            await client.get(f"http://127.0.0.1:{self._port}/json/close/{target_id}")
        await asyncio.sleep(0.15)
        remaining = await self._refresh_tabs()
        if target_id == self._active_target_id and remaining:
            first = next((p for p in remaining if p.get("ws_url")), None)
            if first:
                await self._attach_target(first["id"], first["ws_url"])
        await self._refresh_tabs()
        self.broadcast_state()
        return self.status_dict()

    async def clear_session(self) -> dict[str, Any]:
        await self.ensure_running()
        await self._cdp.send("Network.clearBrowserCookies")
        try:
            await self._cdp.send("Network.clearBrowserCache")
        except Exception:
            pass
        self._logged_in_hosts = []
        self.broadcast_state()
        return self.status_dict()

    # ── Human Interactive Input Forwarding ──

    async def dispatch_mouse(
        self,
        event_type: str,
        x: float,
        y: float,
        *,
        button: str = "left",
        click_count: int = 1,
        modifiers: int = 0,
        delta_x: float = 0.0,
        delta_y: float = 0.0,
        from_human: bool = True,
    ) -> None:
        if not self.running:
            return
        if from_human and event_type in {"mousePressed", "mouseWheel"}:
            self.takeover()
        elif not from_human and event_type != "mouseReleased":
            self._check_input()
        params: dict[str, Any] = {
            "type": event_type,
            "x": float(x),
            "y": float(y),
            "modifiers": int(modifiers),
        }
        if event_type in {"mousePressed", "mouseReleased"}:
            params["button"] = button
            params["clickCount"] = int(click_count)
        elif event_type == "mouseWheel":
            params["deltaX"] = float(delta_x)
            params["deltaY"] = float(delta_y)
        await self._cdp.send("Input.dispatchMouseEvent", params, timeout=5.0)

    async def dispatch_key(
        self,
        event_type: str,
        key: str,
        *,
        code: str = "",
        text: str = "",
        modifiers: int = 0,
        windows_vk: int = 0,
        from_human: bool = True,
    ) -> None:
        if not self.running:
            return
        if from_human and event_type in {"keyDown", "rawKeyDown"}:
            self.takeover()
        elif not from_human and event_type != "keyUp":
            self._check_input()
        spec = _SPECIAL_KEYS.get(key)
        resolved_code = code or (spec[0] if spec else "")
        resolved_vk = windows_vk or (spec[1] if spec else (ord(key.upper()) if len(key) == 1 and key.isascii() else 0))
        resolved_text = text if text else (spec[2] if spec else (key if len(key) == 1 and not (modifiers & (2 | 4)) else ""))
        params: dict[str, Any] = {
            "type": event_type,
            "key": key,
            "modifiers": int(modifiers),
        }
        if resolved_code:
            params["code"] = resolved_code
        if resolved_vk:
            params["windowsVirtualKeyCode"] = int(resolved_vk)
            params["nativeVirtualKeyCode"] = int(resolved_vk)
        if resolved_text and event_type in {"keyDown", "char"}:
            params["text"] = resolved_text
            params["unmodifiedText"] = resolved_text
        await self._cdp.send("Input.dispatchKeyEvent", params, timeout=5.0)

    async def insert_text(self, text: str, *, from_human: bool = True) -> None:
        if not self.running or not text:
            return
        if from_human:
            self.takeover()
        else:
            self._check_input()
        await self._cdp.send("Input.insertText", {"text": text}, timeout=5.0)

    # ── AI Observation & Control Primitives ──

    async def snapshot(self, *, max_elements: int = 80, max_text: int = 4500) -> dict[str, Any]:
        await self.ensure_running()
        cdp = self._cdp
        tree = await cdp.send("Page.getFrameTree")
        world = await cdp.send("Page.createIsolatedWorld", {
            "frameId": tree["frameTree"]["frame"]["id"], "worldName": "ccode-observer",
        })
        self._snapshot_context = world["executionContextId"]
        res = await cdp.send(
            "Runtime.evaluate",
            {
                "contextId": self._snapshot_context,
                "expression": f"({_SNAPSHOT_JS})({int(max_elements)}, {int(max_text)})",
                "returnByValue": True,
                "awaitPromise": True,
            },
            timeout=10.0,
        )
        val = (res.get("result") or {}).get("value")
        if cdp is not self._cdp or not isinstance(val, dict):
            raise ValueError("无法确认当前页面，请等待加载后重试。")
        self._url = str(val.get("url") or self._url)
        self._title = str(val.get("title") or self._title)
        return val

    async def _resolve_element_center(self, *, ref: int | None = None, selector: str | None = None) -> dict[str, Any]:
        if ref is not None:
            target = f"globalThis.ccodeTarget?.({int(ref)})"
        elif selector:
            target = f"document.querySelector({json.dumps(selector)})"
        else:
            raise ValueError("需要指定元素 ref 或 selector")
        js = f"""(() => {{
          const el = {target};
          if (!el) return null;
          el.scrollIntoView({{ block: 'center', inline: 'center', behavior: 'instant' }});
          const r = el.getBoundingClientRect();
          const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
          if (!hit || !el.contains(hit)) return null;
          const tag = (el.tagName || '').toLowerCase();
          const type = (el.getAttribute('type') || '').toLowerCase();
          const label = (el.getAttribute('aria-label') || el.innerText || el.textContent || el.placeholder || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
          return {{
            x: r.left + r.width / 2,
            y: r.top + r.height / 2,
            w: r.width,
            h: r.height,
            tag,
            type,
            label,
            sensitive: type === 'password'
          }};
        }})()"""
        params = {"expression": js, "returnByValue": True}
        if ref is not None:
            if self._snapshot_context is None:
                raise ValueError("页面已切换，请重新观察。")
            params["contextId"] = self._snapshot_context
        res = await self._cdp.send("Runtime.evaluate", params, timeout=6.0)
        val = (res.get("result") or {}).get("value")
        if not isinstance(val, dict):
            raise ValueError("目标已变化、被遮挡或不可用，请重新观察页面。")
        return val

    async def click(
        self,
        *,
        ref: int | None = None,
        selector: str | None = None,
        x: float | None = None,
        y: float | None = None,
        label: str = "",
        click_count: int = 1,
    ) -> dict[str, Any]:
        await self.ensure_running()
        before_url = self._url
        target_label = label
        if ref is not None or selector:
            info = await self._resolve_element_center(ref=ref, selector=selector)
            cx, cy = float(info["x"]), float(info["y"])
            target_label = label or str(info.get("label") or info.get("tag") or "")
        elif x is not None and y is not None:
            cx, cy = float(x), float(y)
        else:
            raise ValueError("点击需要提供 ref、selector 或坐标 (x, y)")

        self._emit_cursor(cx, cy, "click", target_label)
        await self.dispatch_mouse("mouseMoved", cx, cy, from_human=False)
        await asyncio.sleep(0.06)
        if ref is not None:
            current = await self._resolve_element_center(ref=ref)
            if (current["x"], current["y"]) != (cx, cy):
                raise PermissionError("目标移动，已取消点击。")
        await self.dispatch_mouse("mousePressed", cx, cy, button="left", click_count=click_count, from_human=False)
        await asyncio.sleep(0.04)
        await self.dispatch_mouse("mouseReleased", cx, cy, button="left", click_count=click_count, from_human=False)
        await asyncio.sleep(0.45)
        await self._sync_url_title()
        await self._refresh_tabs()
        await self._refresh_cookies_summary()
        self.broadcast_state()
        await self._push_single_frame()
        return {
            "ok": True,
            "label": target_label,
            "before_url": before_url,
            "url": self._url,
            "title": self._title,
            "navigated": self._url != before_url,
        }

    async def _check_editable_focus(self, ref: int | None) -> None:
        if ref is None:
            return
        js = f"""(() => {{
          const el = globalThis.ccodeTarget?.({int(ref)});
          return !!el && el === document.activeElement && !el.readOnly &&
            (el.isContentEditable || el.matches('textarea,input:not([type]),input[type=text],input[type=search],input[type=email],input[type=url],input[type=tel],input[type=number]'));
        }})()"""
        res = await self._cdp.send("Runtime.evaluate", {
            "expression": js, "contextId": self._snapshot_context, "returnByValue": True,
        })
        if (res.get("result") or {}).get("value") is not True:
            raise PermissionError("输入焦点或字段已变化，已停止后续输入。")

    async def type_text(
        self,
        text: str,
        *,
        ref: int | None = None,
        selector: str | None = None,
        clear: bool = False,
        submit: bool = False,
        label: str = "",
    ) -> dict[str, Any]:
        await self.ensure_running()
        if ref is not None or selector:
            info = await self._resolve_element_center(ref=ref, selector=selector)
            if info.get("sensitive"):
                raise PermissionError("检测到密码输入框，请由用户亲自在内建浏览器中输入密码。")
            cx, cy = float(info["x"]), float(info["y"])
            self._emit_cursor(cx, cy, "type_text", label or str(info.get("label") or "输入"))
            await self.dispatch_mouse("mouseMoved", cx, cy, from_human=False)
            await self.dispatch_mouse("mousePressed", cx, cy, button="left", click_count=1, from_human=False)
            await self.dispatch_mouse("mouseReleased", cx, cy, button="left", click_count=1, from_human=False)
            await asyncio.sleep(0.06)
        if clear:
            await self._check_editable_focus(ref)
            mod = 4 if sys.platform == "darwin" else 2  # Meta on macOS, Ctrl on Win/Linux
            await self.dispatch_key("rawKeyDown", "a", code="KeyA", modifiers=mod, windows_vk=65, from_human=False)
            await self.dispatch_key("keyUp", "a", code="KeyA", modifiers=mod, windows_vk=65, from_human=False)
            await self.dispatch_key("rawKeyDown", "Backspace", from_human=False)
            await self.dispatch_key("keyUp", "Backspace", from_human=False)
            await asyncio.sleep(0.04)
        await self._check_editable_focus(ref)
        await self.insert_text(text, from_human=False)
        if submit:
            await asyncio.sleep(0.06)
            await self.press_key("Enter", editable_ref=ref)
        await asyncio.sleep(0.25)
        await self._sync_url_title()
        self.broadcast_state()
        await self._push_single_frame()
        return {"ok": True, "url": self._url, "title": self._title, "submitted": submit}

    async def press_key(self, key: str, *, editable_ref: int | None = None) -> dict[str, Any]:
        await self.ensure_running()
        if editable_ref is not None:
            await self._check_editable_focus(editable_ref)
        elif self.agent_busy:
            res = await self._cdp.send("Runtime.evaluate", {
                "expression": "globalThis.ccodeFocusUnchanged?.()",
                "contextId": self._snapshot_context, "returnByValue": True,
            })
            if (res.get("result") or {}).get("value") is not True:
                raise PermissionError("按键目标已变化或不可用，未发送按键。")
        await self.dispatch_key("keyDown", key, from_human=False)
        await self.dispatch_key("keyUp", key, from_human=False)
        await asyncio.sleep(0.2)
        await self._sync_url_title()
        self.broadcast_state()
        await self._push_single_frame()
        return {"ok": True, "key": key, "url": self._url, "title": self._title}

    async def scroll(self, direction: str = "down", amount: int = 520) -> dict[str, Any]:
        await self.ensure_running()
        dy = abs(int(amount)) if direction != "up" else -abs(int(amount))
        cx, cy = self._viewport_w / 2.0, self._viewport_h / 2.0
        self._emit_cursor(cx, cy, "scroll", "向下滚动" if dy > 0 else "向上滚动")
        await self.dispatch_mouse("mouseWheel", cx, cy, delta_y=dy, from_human=False)
        await asyncio.sleep(0.3)
        await self._push_single_frame()
        return {"ok": True, "direction": direction, "amount": abs(dy)}

    async def select_option(self, ref: int, value: str) -> dict[str, Any]:
        await self.ensure_running()
        self._check_input()
        js = f"""(() => {{
          const el = globalThis.ccodeTarget?.({int(ref)});
          if (!el || el.tagName.toLowerCase() !== 'select') return false;
          for (const opt of Array.from(el.options)) {{
            if (opt.value === {json.dumps(value)} || opt.textContent.trim() === {json.dumps(value)}) {{
              el.value = opt.value;
              el.dispatchEvent(new Event('input', {{ bubbles: true }}));
              el.dispatchEvent(new Event('change', {{ bubbles: true }}));
              return true;
            }}
          }}
          return false;
        }})()"""
        res = await self._cdp.send("Runtime.evaluate", {"expression": js, "contextId": self._snapshot_context, "returnByValue": True}, timeout=5.0)
        ok = bool((res.get("result") or {}).get("value"))
        await asyncio.sleep(0.2)
        await self._push_single_frame()
        return {"ok": ok, "ref": ref, "value": value}

    async def capture_screenshot(self) -> dict[str, Any]:
        await self.ensure_running()
        res = await self._cdp.send("Page.captureScreenshot", {"format": "png"}, timeout=10.0)
        b64 = res.get("data") or ""
        if not b64:
            raise CdpError("未能获取页面截图")
        raw = base64.b64decode(b64)
        shot_id = hashlib.sha256(f"{time.time_ns()}-{uuid.uuid4().hex}".encode()).hexdigest()[:14]
        out = self.shots_dir / f"{shot_id}.png"
        out.write_bytes(raw)
        self._shot_index[shot_id] = out
        # Prune older shots beyond 30
        if len(self._shot_index) > 30:
            oldest = list(self._shot_index.keys())[:-30]
            for k in oldest:
                p = self._shot_index.pop(k, None)
                if p and p.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
        return {
            "shot_id": shot_id,
            "url": f"/api/browser/screenshots/{shot_id}",
            "path": out,
            "page_url": self._url,
            "title": self._title,
            "width": self._viewport_w,
            "height": self._viewport_h,
        }

    def get_screenshot_path(self, shot_id: str) -> Path | None:
        if not shot_id or len(shot_id) != 14 or any(c not in "0123456789abcdef" for c in shot_id):
            return None
        p = self._shot_index.get(shot_id) or (self.shots_dir / f"{shot_id}.png")
        return p if p.is_file() else None

    # ── AI Run Lifecycle & Human-in-the-Loop Login / Approval Gates ──

    def takeover(self) -> None:
        if self.ai_active:
            self.human_takeover = True
            self.pause_agent("用户已接管浏览器，点击「继续 AI」后将重新读取页面。")

    def _check_input(self) -> None:
        if self.agent_busy and (self.ai_paused or self._abort_requested
                                or self._planned_revision != self.page_revision):
            raise PermissionError("浏览器控制权或页面已改变，已停止后续输入。")

    def begin_agent(self, message: str = "AI 正在操控内建浏览器…") -> None:
        self.agent_busy = True
        self.ai_active = True
        self.ai_paused = False
        self.human_takeover = False
        self._abort_requested = False
        self._pending_approval = None
        self.ai_status = "running"
        self.ai_message = message
        self.broadcast_state()

    def end_agent(self) -> None:
        self.agent_busy = False
        self._planned_revision = None
        self.ai_active = False
        self.ai_paused = False
        self.human_takeover = False
        self._abort_requested = False
        self._pending_approval = None
        self._resume_event = None
        self.ai_status = "idle"
        self.ai_message = ""
        self.broadcast_state()

    def pause_agent(self, reason: str = "已暂停 AI 操作，你可以自由操作网页") -> None:
        if not self.ai_active:
            return
        self.page_revision += 1
        if self._pending_approval:
            self.resolve_approval(self._pending_approval.token, "deny")
        if self.ai_status == "awaiting_login":
            return
        self.ai_paused = True
        self.ai_status = "paused"
        self.ai_message = reason
        self.broadcast_state()

    def resume_agent(self) -> None:
        if self._pending_approval:
            return
        self.ai_paused = False
        self.human_takeover = False
        if self.ai_active:
            self.ai_status = "running"
            self.ai_message = "已恢复 AI 网页操作…"
        if self._resume_event is not None:
            self._resume_event.set()
        self.broadcast_state()

    def abort_agent(self) -> None:
        self.page_revision += 1
        self._abort_requested = True
        if self._resume_event is not None:
            self._resume_event.set()
        if self._pending_approval is not None:
            self._pending_approval.decision = "deny"
            self._pending_approval.event.set()
        self.ai_active = False
        self.ai_paused = False
        self.ai_status = "idle"
        self.ai_message = ""
        self.broadcast_state()

    async def wait_for_user_resume(self, *, status: str = "awaiting_login", message: str, timeout: float = 300.0) -> bool:
        if self._abort_requested:
            return False
        self.ai_paused = True
        self.ai_status = status
        self.ai_message = message
        ev = asyncio.Event()
        self._resume_event = ev
        self.broadcast_state()
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            return False
        finally:
            self._resume_event = None
        return not self._abort_requested

    async def request_approval(self, action: str, target: str, reason: str, timeout: float = 120.0) -> bool:
        tok = uuid.uuid4().hex[:12]
        ev = asyncio.Event()
        ap = PendingBrowserApproval(token=tok, action=action, target=target, reason=reason, event=ev)
        self._pending_approval = ap
        self.ai_paused = True
        self.ai_status = "awaiting_approval"
        self.ai_message = f"高风险网页操作确认：{reason}"
        self.broadcast_state()
        try:
            await asyncio.wait_for(ev.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            ap.decision = "timed_out"
            return False
        finally:
            if self._pending_approval is ap:
                self._pending_approval = None
            if self.ai_active and not self._abort_requested:
                self.ai_paused = False
                self.ai_status = "running"
                self.broadcast_state()
        return ap.decision == "allow" and not self._abort_requested

    def resolve_approval(self, token: str, decision: str) -> bool:
        ap = self._pending_approval
        if ap is None or ap.token != token or ap.decision != "pending":
            return False
        ap.decision = "allow" if decision == "allow" else "deny"
        ap.event.set()
        return True

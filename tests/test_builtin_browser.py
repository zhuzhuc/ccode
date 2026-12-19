"""Tests for ccode's Built-in Interactive Browser (manager, intent routing, login/approval gates, and real CDP login persistence)."""
from __future__ import annotations

import asyncio
import http.server
import threading

import pytest

from ccode.api_models import ChatRequest
from ccode.browser.agent import (
    BROWSER_DECISION,
    BrowserAgentRun,
    _extract_json_object,
    browser_intent,
    extract_initial_url,
)
from ccode.browser.manager import BuiltinBrowserManager, find_chromium_binary, normalize_browser_url


def test_url_normalization_and_safety():
    assert normalize_browser_url("github.com") == "https://github.com"
    assert normalize_browser_url("localhost:3000/app") == "http://localhost:3000/app"
    assert normalize_browser_url("127.0.0.1:8080") == "http://127.0.0.1:8080"
    assert normalize_browser_url("https://example.com/path") == "https://example.com/path"
    assert normalize_browser_url("python asyncio").startswith("https://www.google.com/search?q=")
    for blocked in ("javascript:alert(1)", "file:///etc/passwd", "data:text/html,hi"):
        with pytest.raises(ValueError):
            normalize_browser_url(blocked)


def test_browser_intent_routing():
    req = lambda msg, **kw: ChatRequest(message=msg, sandbox_mode=kw.pop("sandbox_mode", "workspace"), **kw)

    assert browser_intent(req("@browser 打开 github.com")) == "run"
    assert browser_intent(req("/browser 查看当前网页")) == "run"
    assert browser_intent(req("用内建浏览器打开 https://github.com/notifications")) == "run"
    assert browser_intent(req("打开网页 https://example.com")) == "run"
    assert extract_initial_url("打开 https://github.com/issues 看看") == "https://github.com/issues"
    assert extract_initial_url("打开 localhost:3000") == "http://localhost:3000"

    # Follow-ups when built-in browser pane is open
    assert browser_intent(req("帮我点击登录后的设置按钮"), browser_open=True) == "run"
    assert browser_intent(req("总结一下当前网页的内容"), browser_open=True) == "run"
    assert browser_intent(req("帮我修改 src/main.py 的样式"), browser_open=True) == ""
    assert browser_intent(req("优化内建浏览器的登录状态"), browser_open=True) == ""
    assert browser_intent(req("@computer 截图"), browser_open=True) == ""

    # Never hijack security scans, refusals, or ask/plan mode
    assert browser_intent(req("用 sqlmap 扫描 http://127.0.0.1:8080")) == ""
    assert browser_intent(req("不要打开浏览器")) == ""
    assert browser_intent(req("打开 README.md")) == ""
    assert browser_intent(req("@browser 打开 github.com", mode="ask")) == ""

    # Restricted sandbox modes prompt clearly
    assert browser_intent(req("@browser 打开 github.com", sandbox_mode="read_only")) == "enable"
    assert browser_intent(req("@browser 打开 github.com", sandbox_mode="chat_only")) == "enable"


def test_browser_decision_json_extraction():
    dec = BROWSER_DECISION.validate_json(_extract_json_object('```json\n{"action":"click","ref":4,"label":"Sign in"}\n```'))
    assert dec.action == "click" and dec.ref == 4

    prose = '分析完毕：\n{"action":"pause_for_login","reason":"请扫码登录"}\n'
    dec2 = BROWSER_DECISION.validate_json(_extract_json_object(prose))
    assert dec2.action == "pause_for_login"

    with pytest.raises(ValueError, match="Ambiguous"):
        _extract_json_object('{"action":"back"} {"action":"done","summary":"x"}')


class _FakeBrowser(BuiltinBrowserManager):
    def __init__(self, tmp_path):
        super().__init__(tmp_path, binary_path="/fake/chrome")
        self.snaps = []
        self.actions = []

    @property
    def running(self) -> bool:
        return True

    async def ensure_running(self) -> None:
        return

    async def navigate(self, url: str) -> dict:
        self._url = normalize_browser_url(url)
        self._title = "Fake Page"
        self.actions.append(("navigate", self._url))
        return {"url": self._url, "title": self._title}

    async def snapshot(self, **kw) -> dict:
        if self.snaps:
            return self.snaps.pop(0)
        return {
            "url": self._url,
            "title": self._title,
            "scroll_y": 0,
            "scroll_height": 1000,
            "viewport_height": 800,
            "elements": [{"ref": 1, "tag": "button", "role": "button", "name": "删除账号"}],
            "text": "Welcome logged-in dashboard",
            "has_password_field": False,
            "looks_like_login_page": False,
            "looks_like_captcha": False,
        }

    async def click(self, *, ref=None, selector=None, x=None, y=None, label="", click_count=1) -> dict:
        self.actions.append(("click", ref, label))
        return {"ok": True, "label": label, "before_url": self._url, "url": self._url, "title": self._title, "navigated": False}

    async def type_text(self, text: str, *, ref=None, selector=None, clear=False, submit=False, label="") -> dict:
        self.actions.append(("type_text", ref, text, submit))
        return {"ok": True, "url": self._url, "title": self._title, "submitted": submit}


def test_agent_login_pause_resume_and_high_risk_approval(tmp_path):
    async def scenario():
        browser = _FakeBrowser(tmp_path)
        browser.snaps = [
            {
                "url": "https://app.example.com/login",
                "title": "Sign In",
                "elements": [{"ref": 1, "tag": "input", "type": "password", "name": "Password"}],
                "text": "Please sign in",
                "has_password_field": True,
                "looks_like_login_page": True,
                "looks_like_captcha": False,
            },
            {
                "url": "https://app.example.com/dashboard",
                "title": "Dashboard",
                "elements": [{"ref": 1, "tag": "button", "name": "删除旧项目"}],
                "text": "Logged in as Alice",
                "has_password_field": False,
                "looks_like_login_page": False,
                "looks_like_captcha": False,
            },
        ]
        decisions = [
            {"action": "pause_for_login", "reason": "请先登录应用"},
            {"action": "click", "ref": 1, "label": "删除旧项目"},
            {"action": "done", "summary": "已在登录后完成操作"},
        ]

        async def planner(_obs):
            return BROWSER_DECISION.validate_python(decisions.pop(0))

        phases = []

        def report(phase, summary, **kw):
            phases.append(phase)
            if phase == "login":
                asyncio.get_running_loop().call_later(0.02, browser.resume_agent)
            elif phase == "approval":
                def _allow():
                    if browser._pending_approval:
                        browser.resolve_approval(browser._pending_approval.token, "allow")
                asyncio.get_running_loop().call_later(0.02, _allow)

        req = ChatRequest(message="@browser 帮我清理旧项目", sandbox_mode="workspace")
        run = BrowserAgentRun(browser, req, report, planner=planner)
        reply = await run.run()
        assert run.status == "completed"
        assert "已在登录后完成操作" in reply
        assert "login" in phases and "approval" in phases
        assert ("click", 1, "删除旧项目") in browser.actions

    asyncio.run(scenario())


def test_takeover_cancels_stalled_plan_and_reobserves(tmp_path):
    async def scenario():
        browser = _FakeBrowser(tmp_path)
        browser._logged_in_hosts = [{"host": "private.example.org"}]
        started = asyncio.Event()
        cancelled = asyncio.Event()
        seen = []

        async def planner(obs):
            seen.append(obs)
            if len(seen) == 1:
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            return BROWSER_DECISION.validate_python({"action": "done", "summary": "fresh"})

        req = ChatRequest(message="@browser 查看当前网页")
        run = BrowserAgentRun(browser, req, lambda *a, **k: None, planner=planner)
        task = asyncio.create_task(run.run())
        await asyncio.wait_for(started.wait(), 2)
        other = BrowserAgentRun(browser, req, lambda *a, **k: None, planner=planner)
        assert "已有任务" in await other.run()
        browser.takeover()
        browser._title = "New page"
        browser.resume_agent()
        assert await asyncio.wait_for(task, 2) == "fresh"
        assert cancelled.is_set() and len(seen) == 2 and seen[1]["title"] == "New page"
        assert "private.example.org" not in str(seen) and not browser.actions
        assert not browser.agent_busy

    asyncio.run(scenario())


@pytest.mark.parametrize("decision", [
    {"action": "press_key", "key": "Enter"},
    {"action": "type_text", "ref": 1, "text": "a", "submit": True},
    {"action": "click", "ref": 1, "label": "普通按钮"},
])
def test_approval_invalid_after_navigation(tmp_path, decision):
    async def scenario():
        browser = _FakeBrowser(tmp_path)
        async def planner(obs):
            return BROWSER_DECISION.validate_python(decision)

        def approve():
            ap = browser._pending_approval
            browser.page_revision += 1
            browser.resolve_approval(ap.token, "allow")

        def report(phase, *args, **kwargs):
            if phase == "approval":
                asyncio.get_running_loop().call_soon(approve)

        run = BrowserAgentRun(browser, ChatRequest(message="@browser 处理当前页"), report, planner)
        assert "审批期间" in await asyncio.wait_for(run.run(), 2)
        assert not browser.actions and run.status == "cancelled"

    asyncio.run(scenario())


@pytest.mark.skipif(not find_chromium_binary(), reason="Chromium/Chrome/Edge not installed")
def test_real_cdp_builtin_browser_login_session_persistence(tmp_path):
    """End-to-end test against a real local HTML login site verifying DOM control + persistent login cookies."""
    html_login = """<!doctype html><html><head><title>Ccode Login Demo</title></head><body>
      <h1>Login Portal</h1>
      <input id="user" type="text" placeholder="Username">
      <input type="password" value="private-password">
      <input autocomplete="one-time-code" value="private-code">
      <button id="stale">Old name</button>
      <input id="redirect" onfocus="document.getElementById('user').focus()">
      <button id="go" onclick="document.cookie='ccode_demo_user='+encodeURIComponent(document.getElementById('user').value)+'; path=/; max-age=3600'; location.href='/dashboard';">Sign In</button>
    </body></html>"""
    html_dash = """<!doctype html><html><head><title>Logged Dashboard</title></head><body>
      <h1 id="welcome">Checking...</h1>
      <button id="btn" onclick="document.getElementById('welcome').textContent='Clicked OK';">Run Action</button>
      <script>
        const m = document.cookie.match(/ccode_demo_user=([^;]+)/);
        document.getElementById('welcome').textContent = m ? ('Hello ' + decodeURIComponent(m[1])) : 'Not Logged In';
      </script>
    </body></html>"""

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = html_dash if self.path.startswith("/dashboard") else html_login
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def log_message(self, *args):
            pass

    # Chromium preconnects. An idle speculative socket must not block the actual GET.
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = httpd.server_address[1]
    srv = threading.Thread(target=httpd.serve_forever, daemon=True)
    srv.start()

    async def scenario():
        mgr1 = BuiltinBrowserManager(base_dir=tmp_path)
        try:
            await mgr1.start(mode="embedded", url=f"http://127.0.0.1:{port}/login")
            snap1 = await mgr1.snapshot()
            assert "Login Portal" in snap1["text"]
            assert "private-password" not in str(snap1) and "private-code" not in str(snap1)
            stale = next(e for e in snap1["elements"] if e["name"] == "Old name")
            await mgr1._cdp.send("Runtime.evaluate", {"expression": "document.getElementById('stale').innerText='Changed'"})
            with pytest.raises(ValueError, match="目标已变化"):
                await mgr1.click(ref=stale["ref"])
            redirect = [e for e in snap1["elements"] if e["tag"] == "input"][-1]
            with pytest.raises(PermissionError, match="焦点"):
                await mgr1.type_text("Wrong field", ref=redirect["ref"])
            user_el = next(e for e in snap1["elements"] if e["tag"] == "input")
            btn_el = next(e for e in snap1["elements"] if e["name"] == "Sign In")
            mgr1.begin_agent()
            mgr1._planned_revision = mgr1.page_revision
            await mgr1.type_text("Alice", ref=user_el["ref"], submit=True)
            mgr1.end_agent()
            await mgr1.click(ref=btn_el["ref"])
            snap2 = await mgr1.snapshot()
            assert "Hello Alice" in snap2["text"]
            shot = await mgr1.capture_screenshot()
            assert shot["path"].is_file() and shot["path"].stat().st_size > 1000
        finally:
            await mgr1.stop()

        # Restart a brand-new manager on the SAME persistent profile_dir: login cookie MUST persist!
        mgr2 = BuiltinBrowserManager(base_dir=tmp_path)
        try:
            await mgr2.start(mode="embedded", url=f"http://127.0.0.1:{port}/dashboard")
            snap3 = await mgr2.snapshot()
            assert "Hello Alice" in snap3["text"]
            action_btn = next(e for e in snap3["elements"] if e["tag"] == "button")
            await mgr2.click(ref=action_btn["ref"])
            snap4 = await mgr2.snapshot()
            assert "Clicked OK" in snap4["text"]
            original = mgr2._active_target_id
            await mgr2.new_tab()
            assert mgr2._active_target_id != original
            with pytest.raises(ValueError, match="页面已切换"):
                await mgr2.click(ref=action_btn["ref"])
            await mgr2.activate_tab(original)
            assert "Clicked OK" in (await mgr2.snapshot())["text"]
        finally:
            await mgr2.stop()

    try:
        asyncio.run(scenario())
    finally:
        httpd.shutdown()
        httpd.server_close()

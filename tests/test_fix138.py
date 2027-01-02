"""Desktop / compatibility protocol regressions. Offline: no real account or OS input."""
import asyncio
import json
from pathlib import Path
import re

import httpx
import pytest
import ccode
from ccode import chat_support as support, configuration, llm, web
from ccode.api_models import ChatRequest
from ccode.computer_use.agent_loop import extract_launch_app, intent
from ccode.computer_use.adapter import resolve_app_spec
from ccode.task_studio import TaskStudio, excluded_name


def batch(marker=" | | DSML | | "):
    return "".join([
        f'<{marker}calls>',
        *(f'<{marker}invoke name="project_file_read"><{marker}parameter name="path" string="true">{i}.txt'
          f'</{marker}parameter><{marker}parameter name="offset" string="false">{i}</{marker}parameter>'
          f'</{marker}invoke>' for i in [1, 2]),
        f'</{marker}calls>'])


@pytest.mark.parametrize("marker", [" | | DSML | | ", "｜DSML｜", "|dsml|", ""])
def test_protocol(marker):
    text = "请稍等" + batch(marker).replace("calls>", "function_calls>")
    calls = support._extract_tool_calls(text)
    assert [c["offset"] for c in calls] == [1, 2]
    assert all(c["reason"] for c in calls)
    assert support._extract_tool_call(text) == calls[0]
    assert support.clean_reply(text) == support._sanitize_historical_text(text) == "请稍等"
    assert not support._extract_tool_calls(text[:-2])
    assert support.clean_reply(text[:-2]) == "请稍等"
    assert support.clean_reply("<svg>ok</svg>") == "<svg>ok</svg>"
    assert support._extract_tool_call('<tool_call>{"name":"note","arguments":{"message":"ok"}}</tool_call>')["message"] == "ok"
    assert not support._extract_tool_calls('```xml\n' + text + '\n```')


@pytest.mark.parametrize("chunk_size", [1, 3])
def test_provider_stream(monkeypatch, chunk_size):
    text = "检查中" + batch()
    def response(req):
        def event(delta):
            return "data: " + json.dumps({"choices":[{"delta":{"content":delta}}]}) + "\n\n"
        data = "".join(event(text[i:i+chunk_size]) for i in range(0,len(text),chunk_size))
        return httpx.Response(200, text=data+"data: [DONE]\n\n", headers={"content-type":"text/event-stream"})
    monkeypatch.setattr(llm,"make_client",lambda *a,**kw:httpx.AsyncClient(transport=httpx.MockTransport(response)))
    client = llm.OpenAICompatProvider(base_url="https://example.invalid/v1",model="test",api_key="fixture",provider_id="custom")
    async def stream(tools):
        return [v async for v in client.stream_chat_tools([{"role":"user","content":"read"}],tools)]
    for schema in ([], [{"type":"function","function":{"name":"project_file_read"}}]):
        chunks = asyncio.run(stream(schema))
        assert "".join(c.get("delta","") for c in chunks) == "检查中"
        assert len(chunks[-1]["tool_calls"]) == (2 if schema else 0)


def test_no_implicit_snapshot(tmp_path, monkeypatch):
    root = tmp_path / "CyberFox"
    root.mkdir()
    monkeypatch.setenv("CCODE_DATA_DIR", str(root))
    store = TaskStudio(root / "test.sqlite3")
    for folder in (None, str(root)):
        tid = store.start(ChatRequest(message="read", folder_path=folder),root)
        assert not store.get_meta(tid)["snapshot_enabled"]
        path = root / "browser_profile/Default/Network/TransportSecurity"
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text("test")
        store.finish(tid, "completed")
        assert store.get(tid)["changes"] == []
    assert excluded_name(r"browser_profile\Default\Network\TransportSecurity")
    assert not excluded_name("src/main.py")


@pytest.mark.parametrize("name", ["QQ音乐","QQ浏览器","网易云音乐","B站","WPS表格","Chrome","Edge浏览器","企业微信"])
def test_mixed_launch(name):
    assert extract_launch_app("打开"+name+"截个图") == name
    assert not resolve_app_spec(name).get("uncatalogued")
    assert resolve_app_spec("QQ音乐")["label"] == "QQ Music"
    assert resolve_app_spec("QQ")["label"] == "QQ"


def test_locked():
    req = ChatRequest(message="登录zkzk", sandbox_mode="computer_use")
    assert intent(req, has_authorized_window=True) == "act"
    assert not intent(req)
    assert not intent(req.model_copy(update={"mode":"ask"}),has_authorized_window=True)


def test_step_settlement(monkeypatch):
    events = []
    async def run(self,kind):
        self.report("launch","启动")
        self.report("authorize","授权")
        self.status = "completed"
        return "ok"
    monkeypatch.setattr(web.DesktopRun, "run", run)
    monkeypatch.setattr(web, "_progress_add", lambda cid,step:events.append(step))
    req = ChatRequest(message="截图",sandbox_mode="computer_use",conversation_id="settlement-test",stream=True)
    monkeypatch.setitem(web.conversations,req.conversation_id,[])
    result = asyncio.run(web._desktop_turn(req,"preview"))
    assert [s["status"] for s in events] == ["running","completed","running","completed","completed"]
    assert events[0]["call_id"] == events[1]["call_id"] != events[2]["call_id"]
    assert events[1]["duration_ms"] >= 0
    assert all(s["ok"] for s in result["steps"])


def test_failed_desktop_step_is_closed_once(monkeypatch):
    events = []
    async def run(self, kind):
        self.report("launch", "正在启动")
        return "窗口未稳定在前台"
    monkeypatch.setattr(web.DesktopRun, "run", run)
    monkeypatch.setattr(web, "_progress_add", lambda cid, step: events.append(step))
    req = ChatRequest(message="打开qq音乐", sandbox_mode="computer_use", conversation_id="launch-test", stream=True)
    monkeypatch.setitem(web.conversations, req.conversation_id, [])
    result = asyncio.run(web._desktop_turn(req, "preview"))
    assert [s["status"] for s in events] == ["running", "failed"]
    assert events[0]["call_id"] == events[1]["call_id"]
    assert result["steps"] == [events[-1]]
    assert events[-1]["phase"] == "end" and events[-1]["summary"] == "桌面任务未完成"
    assert result["response"] == "窗口未稳定在前台" and events[-1]["summary"] != result["response"]
    assert not events[-1]["task_active"] and events[-1]["duration_ms"] >= 0


def test_capabilities(monkeypatch):
    monkeypatch.setattr(configuration, "list_saved_credentials",lambda:{p:{"saved":True} for p in ("custom","deepseek","gemini")})
    for prov in ("custom","deepseek","gemini"):
        assert web._detect_provider_auth_state(prov)
    url = "https://api.openai.com/v1"
    async def scenario():
        async def models():
            return [{"name":"gpt-4o"}]
        from types import SimpleNamespace
        monkeypatch.setattr(web,"create_llm",lambda **kw:SimpleNamespace(list_models=models))
        await web.list_models(provider="custom",ollama_url=url)
        report = await web.runtime_capabilities(provider="custom",model="gpt-4o",base_url=url)
        assert report["health"]["status"] == "healthy"
        for name in ("streaming_chat","file_read","office_analysis","image_understanding","multi_agent"):
            assert report["capabilities"][name]["available"]
        other = await web.runtime_capabilities(provider="custom",model="gpt-4o",base_url="https://other.invalid",mode="ask")
        assert other["health"]["status"] == "unknown"
        assert not other["capabilities"]["multi_agent"]["available"]
    asyncio.run(scenario())


def test_version():
    config = (Path(__file__).parents[1] / "pyproject.toml").read_text()
    assert re.search(r'^version = "([^"]+)"',config,re.M)[1] == ccode.__version__ == "2.0.1"


def test_desktop_handoff_has_no_model_or_input():
    from types import SimpleNamespace
    from ccode.computer_use.agent_loop import DesktopRun, Halt
    session = SimpleNamespace(authorized_app="QQ", generation=1, authorized_hwnd=5)
    ctrl = SimpleNamespace(_session=lambda cid:session)
    run = DesktopRun(ctrl,ChatRequest(message="登录zkzk",sandbox_mode="computer_use"),lambda *_:None)
    with pytest.raises(Halt,match="手动接管.*QQ"):
        asyncio.run(run.loop("act"))
    assert not run.model_called


def test_batch_dispatch(monkeypatch):
    from ccode.tools import ToolRegistry, ToolResult
    calls = []

    async def execute(self,action):
        calls.append(action.command)
        return ToolResult(ok=True, output="ok")

    class Client:
        async def chat_tools(self, messages, schemas):
            raise AssertionError("stream expected")

        async def stream_chat_tools(self, messages, schemas):
            if calls:
                yield {"delta":"完成"}
                return
            raw = batch().replace("project_file_read","terminal_run").replace('name="path"','name="command"')
            for ch in "请稍等"+raw:
                yield {"delta":ch}

    monkeypatch.setattr(ToolRegistry,"execute",execute)
    monkeypatch.setattr(web,"create_llm",lambda **kwargs:Client())
    req = ChatRequest(message="帮我跑个命令", model="test", stream=True, conversation_id="dsml-offline")
    result = asyncio.run(web.chat(req))
    assert calls == ["1.txt","2.txt"]
    assert "DSML" not in str(web.conversations[req.conversation_id])
    assert "DSML" not in str(result)


def test_default_terminal_home(tmp_path,monkeypatch):
    from ccode.terminal import _default_terminal_dir
    monkeypatch.setenv("CCODE_DATA_DIR",str(tmp_path))
    monkeypatch.chdir(tmp_path)
    assert _default_terminal_dir() == Path.home()


@pytest.mark.parametrize(("current", "tag", "expected"), [
    ("2.0.0", "v2.0.1", True),
    ("0.1.3.19", "v2.0.0", True),
    ("0.1.3.8", "v0.1.3.8", False),
    ("0.1.3.8", "v0.1.3.7", False),
    ("0.1.3.8", "0.1.3.10", True),
    ("0.1.3.8", "v0.1.4", True),
    ("0.1.3.8", "v0.1.3", False),
    ("0.1.3", "v0.1.3.0", False),
    ("0.1.3", "v0.1.3.1", True),
    ("0.1.3.8", "v0.1", None),
    ("0.1.3.8", "0.1.3.8.9", None),
    ("0.1.3.8", "v0.1.3.9-rc1", None),
    ("0.1.3.8", "v0.1.3.999999999", None),
    ("0.1.3.8", None, None),
])
def test_desktop_release_tags(monkeypatch, current, tag, expected):
    def respond(req):
        assert str(req.url) == "https://api.github.com/repos/zhuzhuc/ccode/releases/latest"
        return httpx.Response(200, json={"tag_name": tag})

    monkeypatch.setattr(ccode, "__version__", current)
    client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(web.httpx, "AsyncClient", lambda **kw: client)
    if expected is None:
        with pytest.raises(web.HTTPException) as exc:
            asyncio.run(web.desktop_release())
        assert exc.value.status_code == 502
    else:
        assert asyncio.run(web.desktop_release()) == {
            "current": current, "latest": tag.removeprefix("v"), "newer": expected
        }


def test_native_release_metadata():
    import plistlib

    root = Path(__file__).resolve().parents[1]
    version = ccode.__version__
    marketing, build = version, "21"
    project = (root / "mac/CCode.xcodeproj/project.pbxproj").read_text()
    info = plistlib.loads((root / "mac/CCode/Info.plist").read_bytes())
    for name, value in (("MARKETING_VERSION", marketing), ("CURRENT_PROJECT_VERSION", build)):
        assert set(re.findall(rf"\b{name} = ([^;]+);", project)) == {value}
    assert info["CFBundleShortVersionString"] == "$(MARKETING_VERSION)"
    assert info["CFBundleVersion"] == "$(CURRENT_PROJECT_VERSION)"
    assert info["CCodeReleaseVersion"] == "$(MARKETING_VERSION)"
    resource = (root / "win/Resources/ccode.rc").read_text()
    for name in ("FileVersion", "ProductVersion"):
        assert re.search(rf'^\s*{name.upper()}\s+([0-9,]+)', resource, re.M)[1] == version.replace(".", ",") + ",0"
        assert re.search(rf'VALUE "{name}",\s+"([^"]+)"', resource)[1] == version
    assert f"ccode Windows 客户端 {version}" in (root / "win/src/main.rs").read_text(encoding="utf-8")

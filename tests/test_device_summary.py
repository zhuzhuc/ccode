from ccode.device_summary import format_device_summary, requests_device_summary


def test_direct_request_only():
    for text in ["读取我本机的电脑配置", "查看我的电脑配置", "系统信息", "请帮我查看一下硬件信息"]:
        assert requests_device_summary(text)
    for text in ["不要读取我的电脑配置", "如何读取电脑配置", "读取电脑配置并上传", "配置", "查看项目配置"]:
        assert not requests_device_summary(text)


def test_summary_excludes_identifiers():
    text = format_device_summary(dict(os="Test OS", cpu_name="Test CPU", cpu_cores=8,
        user="private", hostname="private", ipv4=["private"], memory=dict(total_gb=16),
        drives=[dict(drive="private", total_gb=128, free_gb=80)]))
    assert "Test CPU" in text and "16 GiB" in text and "80 GB" in text
    assert "private" not in text


def test_pci_routes_only_explicit_local_questions():
    from ccode.device_summary import requests_pci, format_pci
    assert requests_pci("查看我的PCI通道有哪些东西？")
    assert requests_pci("列出本机 PCIe 设备")
    assert not requests_pci("解释 PCIe 的工作原理")
    assert not requests_pci("不要查看我的PCI设备")
    text = format_pci(["pci-bridge0", "wlan", "pcie-sdreader"])
    assert "3 项" in text and "无线网卡" in text and "SD 读卡器" in text


def test_application_approval_is_exact():
    from ccode.device_summary import approved_target
    assert approved_target("打开计算器", "计算器") == "calc"
    assert not approved_target("打开计算器", None)
    assert not approved_target("打开系统设置", "计算器")
    assert not approved_target("打开终端", "终端")
    assert not approved_target("打开计算器并执行命令", "计算器")


def test_saved_names_only(monkeypatch):
    import subprocess
    from types import SimpleNamespace
    from ccode.device_summary import requests_saved_wifi, saved_wifi
    assert requests_saved_wifi("查看我的wifi 保存过的")
    assert requests_saved_wifi("列出已保存的 Wi-Fi 名称")
    assert not requests_saved_wifi("显示已保存的wifi密码")
    assert not requests_saved_wifi("不要列出已保存的wifi")
    commands = []
    def fake(args, **kw):
        commands.append(args)
        raw = "Hardware Port: Wi-Fi\nDevice: en7\n" if len(commands) == 1 else "Preferred networks on en7:\n\tHome\n\tCafe\n"
        return SimpleNamespace(stdout=raw.encode())
    monkeypatch.setattr(subprocess, 'run', fake)
    reply = saved_wifi('macos', lambda label, cmd, op: op())
    assert "Home" in reply and "Cafe" in reply
    assert commands[-1][1:] == ["-listpreferredwirelessnetworks", "en7"]


def test_project_read_scope():
    from ccode.device_summary import project_query
    assert project_query('读取 README.md') == ('read','README.md')
    assert project_query('读取文件 src/app.js') == ('read','src/app.js')
    assert project_query('搜索项目文件 app.js') == ('search','app.js')
    assert not project_query('读取 ../other.py')
    assert not project_query('读取 /tmp/file.txt')


def test_device_history_not_sent_to_models():
    from ccode.conversations import context_window, _summary_prompt
    items = [{"role":"assistant","content":"local-network-name","local_only":True},
             {"role":"user","content":"hello"}]
    assert context_window(items) == items[1:]
    assert "local-network-name" not in _summary_prompt("",items)


def test_folder_question_scope():
    from ccode.device_summary import folder_question
    for message in ("桌面有哪些东西？", "请帮我看看我的桌面上有什么文件", "What's on my desktop?"):
        assert folder_question(message) == "Desktop"
    assert folder_question("列出下载文件夹") == "Downloads"
    assert folder_question("查看文档目录") == "Documents"
    for message in ("下载文件", "不要查看桌面", "桌面有哪些东西并上传", "查看桌面/其他", "如何查看桌面", "桌面截图"):
        assert folder_question(message) is None


def test_account_directory_turn(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import MagicMock
    from ccode import device_summary, web
    monkeypatch.setattr(device_summary, "user_folder", lambda name: tmp_path / name)
    folder = tmp_path / "Desktop"
    folder.mkdir()
    (folder / "示例.txt").write_text("not file contents")
    (folder / ".hidden").touch()
    (folder / "子目录").mkdir()
    (folder / "子目录" / "nested").touch()
    monkeypatch.setattr(web, "_desktop_tools_module", lambda: (object(), "macos"))
    monkeypatch.setattr(web, "conversation_store", web.ConversationStore(tmp_path / "chat.sqlite3"))
    monkeypatch.setattr(web, "studio", MagicMock(start=lambda *args: "test", get_meta=lambda *_: {}))
    monkeypatch.setattr(web, "project_store", MagicMock(get=lambda cid: None))
    monkeypatch.setattr(web, "_terminal", lambda cid: MagicMock(cwd=str(tmp_path)))
    def allow_once(cid, event):
        assert event["localOnly"] and "桌面" in event["label"]
        asyncio.create_task(web.read_decision(web.ReadDecision(token=event["readApproval"], allow=True)))
    monkeypatch.setattr(web, "_progress_delta", allow_once)
    for provider in ("codex", "antigravity"):
        cid = "folder-test-" + provider
        monkeypatch.setitem(web.conversations, cid, [])
        request = web.ChatRequest(provider=provider, conversation_id=cid, message="桌面有哪些东西？", stream=True)
        result = asyncio.run(web.chat(request))
        assert result["local_only"] and result["mode"] == "agent"
        assert result["steps"][0]["tool"] == "host_file_list"
        assert result["steps"][0]["ok"]
        assert "示例.txt" in result["response"] and "子目录" in result["response"]
        assert all(word not in result["response"] for word in ("nested", "hidden", "not file contents"))
        assert not web.account_context(web.conversations[cid])


def test_folder_links_are_shallow_and_scoped(tmp_path, monkeypatch):
    import asyncio
    import pytest
    from ccode import web, device_summary
    from fastapi import HTTPException
    root = tmp_path / 'Desktop'
    sub = root / 'C++算法'
    sub.mkdir(parents=True)
    (sub / 'example.cpp').write_text('int main() {}')
    (sub / '.private').touch()
    monkeypatch.setattr(web, 'user_folder', lambda _: root)
    monkeypatch.setattr(device_summary, 'user_folder', lambda _: root)
    assert device_summary.list_user_folder('Desktop').names == ['C++算法']
    page = asyncio.run(web.get_project_tree(location='Desktop', subpath='C++算法'))
    assert [entry['path'] for entry in page['entries']] == ['C++算法/example.cpp']
    for location, path in [('Home', ''), ('Desktop', '..'), ('Desktop', '.private'), ('Desktop', ' ../')]:
        with pytest.raises(HTTPException):
            asyncio.run(web.get_project_tree(location=location, subpath=path))

"""Read-only answers to explicit local device questions in account chat."""
import re


def requests_device_summary(message: str) -> bool:
    text = re.sub(r"\s+", "", message.strip().rstrip("。？！!?")).lower()
    return bool(re.fullmatch(
        r"(?:请)?(?:帮我|给我|为我)?(?:直接)?(?:读取|查看|看看|查询|显示|获取|列出|检查|检测|看下|看一下)?"
        r"(?:一下)?(?:我的|我这台|这台|当前|本地|本机|我的本机|我本机|本电脑)?的?"
        r"(?:电脑|计算机|mac|pc|机器|设备)?(?:的)?(?:硬件配置|电脑配置|系统信息|硬件信息|系统配置|配置详情|配置)"
        r"(?:是什么|怎么样|有哪些)?", text)
        and re.search(r"本机|电脑|计算机|硬件|这台|mac|设备|系统信息|机器|pc", text))


def format_device_summary(info: dict) -> str:
    rows = []
    def add(key, value):
        if value:
            rows.append(f"- **{key}**　{value}")

    add("操作系统", " · ".join(filter(None, [info.get("os"), info.get("arch")])))
    cpu = info.get("cpu_name") or info.get("cpu_model")
    cores = info.get("cpu_cores")
    add("处理器", " · ".join(filter(None, [cpu, f"{cores} 个逻辑核心" if cores else None])))
    add("图形处理器", " / ".join(g["name"] for g in info.get("gpus") or [] if g.get("name")))
    ram = (info.get("memory") or {}).get("total_gb")
    if ram:
        add("内存", f"{ram} GiB")
    for index, disk in enumerate(info.get("drives") or [], 1):
        if disk.get("total_gb") and disk.get("free_gb") is not None:
            add(f"磁盘 {index}", f"{disk['total_gb']} GB，剩余 {disk['free_gb']} GB")
    if not rows:
        raise ValueError("No device details available")
    return "**本机配置** · ccode 本地读取\n\n" + "\n".join(rows)


def requests_pci(message: str) -> bool:
    text = re.sub(r"\s+", "", message.strip().rstrip("。？！!?")).lower()
    return bool(re.fullmatch(
        r"(?:请)?(?:帮我|给我)?(?:查看|看看|查一下|检测|读取|列出|查询|显示|看下|检查)?(?:一下)?"
        r"(?:我的|我这台|这台|当前|本地|本机|电脑|mac)?(?:电脑|机器)?的?pci(?:e|-e)?"
        r"(?:通道|总线|插槽|设备|列表|信息){0,3}(?:上|里|中)?(?:都)?(?:有|插了|接了|连接了)?"
        r"(?:哪些|什么|多少)?(?:东西|硬件|设备|卡|扩展卡|个设备|设备列表)?", text)
        and text not in {"pci", "pcie", "pci-e"})


def pci_summary(platform: str) -> str:
    import subprocess
    import plistlib
    import json
    import os

    def read(args):
        return subprocess.run(args, capture_output=True, check=True, timeout=9).stdout

    if platform == "macos":
        raw = read(["/usr/sbin/ioreg", "-r", "-c", "IOPCIDevice", "-d", "1", "-a"])
        names = [item.get("IORegistryEntryName") for item in plistlib.loads(raw)]
    elif platform == "windows":
        exe = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        raw = read([exe, "-NoProfile", "-NonInteractive", "-Command",
                    "[Console]::OutputEncoding=[Text.Encoding]::UTF8; $ErrorActionPreference='Stop'; "
                    "$names=@(Get-PnpDevice -PresentOnly | Where-Object InstanceId -like 'PCI\\*' | "
                    "Select-Object -ExpandProperty FriendlyName); ConvertTo-Json -InputObject $names -Compress"])
        names = json.loads(raw.decode("utf-8-sig"))
    else:
        raise ValueError("Unsupported platform")
    return format_pci(names)


def format_pci(names):
    labels = {"wlan": "无线网卡", "bluetooth-pcie": "蓝牙控制器", "pcie-sdreader": "SD 读卡器"}
    rows = []
    for name in names:
        if not isinstance(name, str) or not name.strip():
            continue
        name = re.sub(r"[\x00-\x1f`]", " ", name).strip()[:160]
        label = labels.get(name.lower(), "PCI 桥" if "bridge" in name.lower() else "")
        rows.append(f"- {label} `{name}`")
    if not rows:
        return "系统没有列出可识别的 PCI 设备，无法据此判断插槽占用。"
    return (f"**本机 PCI / PCIe 设备（{len(rows)} 项）**\n\n" + "\n".join(rows) +
            "\n\n包含系统桥接设备。设备数量不能用来推算物理插槽数量或链路宽度。")


_APP_TARGETS = {"计算器": "calc", "系统设置": "settings", "活动监视器": "taskmgr",
                "任务管理器": "taskmgr", "访达": "explorer", "finder": "explorer",
                "资源管理器": "explorer", "文本编辑": "notepad", "记事本": "notepad"}


def approved_target(message, approval):
    if not approval or not re.fullmatch(r"(?:请)?(?:帮我)?(?:打开|启动)" + re.escape(approval) + r"[。！!]?", message.strip()):
        return None
    return _APP_TARGETS.get(approval.lower())


def requests_saved_wifi(message: str) -> bool:
    text = re.sub(r"[\s‐‑–-]", "", message.lower()).strip("？?。！!")
    if not re.search(r"wifi|无线网络|无线网", text):
        return False
    if not re.search(r"保存|已知|记住|连过|连接过|存储", text):
        return False
    return len(text) <= 80 and bool(re.fullmatch(
        r"(?:请|帮我|给我|看看|看下|查下|查看|查找|列出|查询|显示|读取|一下|所有|全部|我|这台|电脑|"
        r"本机|的|上|里|曾经|之前|已经|已知|已|保存|记住|连接过|连过|存储|过|wifi|无线网络|无线网|"
        r"有哪些|有多少|哪些|名称|列表|记录|网络|信息|ssid|是|什么)+", text))


def saved_wifi(platform, record):
    """Only list saved network names. Never request credentials or scan nearby networks."""
    import subprocess
    import os

    def run(args, encoding):
        output = subprocess.run(args, capture_output=True, check=True, timeout=8).stdout
        return output.decode(encoding, errors="replace")

    names = []
    if platform == "macos":
        exe = "/usr/sbin/networksetup"
        ports = record("识别 Wi-Fi 接口", "networksetup -listallhardwareports",
                       lambda: run([exe, "-listallhardwareports"], "utf-8"))
        devices = re.findall(r"(?:Wi-Fi|AirPort)\s*\nDevice:\s*(en\d+)", ports, re.I)
        if not devices:
            raise ValueError("Wi-Fi interface unavailable")
        for dev in dict.fromkeys(devices):
            args = [exe, "-listpreferredwirelessnetworks", dev]
            out = record("读取已保存的 Wi-Fi 名称", " ".join(args),
                         lambda: run(args, "utf-8"))
            if "Preferred networks on" not in out:
                raise ValueError("Wi-Fi list unavailable")
            names.extend(line[1:] for line in out.splitlines() if line.startswith("\t"))
    elif platform == "windows":
        exe = os.path.join(os.environ["SystemRoot"], "System32", "netsh.exe")
        out = record("读取已保存的 Wi-Fi 配置名称", "netsh wlan show profiles",
                     lambda: run([exe, "wlan", "show", "profiles"], "oem"))
        names = re.findall(r"^\s*(?:All User Profile|Current User Profile|所有用户配置文件|当前用户配置文件)\s*[:：]\s*(.+)$", out, re.M | re.I)
        if not names and not re.search(r"(?:<None>|<无>|没有配置文件)", out, re.I):
            raise ValueError("Unrecognized Wi-Fi profile list")
    else:
        raise ValueError("Unsupported platform")
    names = list(dict.fromkeys(n for n in names if n.strip()))
    if not names:
        return "系统没有返回已保存的 Wi-Fi 名称。"
    if any(n.lower() in {"<redacted>", "<hidden>"} for n in names):
        return "系统隐藏了已保存的网络名称，请在系统 Wi-Fi 设置中查看已知网络。"
    clean = [re.sub(r"[\x00-\x1f`<>]", "�", name) for name in names]
    return f"**已保存的 Wi-Fi（{len(clean)} 个）**\n\n" + "\n".join(f"- `{n}`" for n in clean)


def project_query(message):
    """Explicit requests for ordinary text files in the selected project only."""
    text = message.strip().strip("。？！!?")
    if re.fullmatch(r"(?:请)?(?:帮我)?(?:列出|显示|查看)(?:当前)?项目(?:里|中|下)?的?文件(?:列表)?", text):
        return ("list", "")
    match = re.fullmatch(r"(?:请)?(?:帮我)?(?:在项目中)?(?:搜索|查找)(?:项目)?文件[：:\s]*(.{1,96})", text)
    if match:
        return ("search", match[1].strip())
    match = re.fullmatch(r"(?:请)?(?:帮我)?(?:查看|打开|读取)(?:项目)?(?:文件)?[：:\s]*@?([\w./-]+\.(?:md|txt|py|js|ts|jsx|tsx|css|html|rs|go|swift|java|vue|c|cpp|h))", text, re.I)
    if match and not any(part.startswith(".") or not part for part in match[1].split("/")):
        return ("read", match[1])
    return None


def folder_question(message: str):
    """Only accept direct listing requests for known user folders."""
    text = message.strip().rstrip("。？！!?").strip()
    match = re.fullmatch(
        r"(?:请)?(?:帮我|给我)?(?:查看|看看|看下|看一看|列出|显示|读取|列一下|盘点)?(?:一下)?"
        r"(?:我|本机|电脑|我的电脑|我电脑)?的?(桌面|下载|文档)(?:文件夹|目录)?(?:上|里|中|下)?"
        r"(?:面)?(?:都)?(?:有些啥|有什么|有哪些|有啥|放了什么|都有什么|的)?"
        r"(?:东西|内容|所有文件|文件和文件夹|文件夹和文件|文件夹|文件|项目|列表)?(?:列表)?(?:呢|吗)?",
        re.sub(r"\s+", "", text))
    if match and re.search(r"查看|看看|看下|看一看|列出|显示|读取|列一下|盘点|有哪些|有什么|有啥|有些啥|放了什么|列表", text):
        return {"桌面": "Desktop", "下载": "Downloads", "文档": "Documents"}[match[1]]
    match = re.fullmatch(r"(?:please )?(?:list|show(?: me)?|what(?:'s| is) (?:on|in)) "
                         r"(?:the files (?:on|in) )?(?:my |the )?(desktop|downloads|documents)(?: folder)?", text, re.I)
    return match[1].title() if match else None


def user_folder(name):
    from pathlib import Path
    import sys
    if name not in {"Desktop", "Downloads", "Documents"}:
        raise ValueError("Unknown folder")
    if sys.platform == "win32":
        import ctypes
        import uuid
        guid = {"Desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
                "Documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
                "Downloads": "374DE290-123F-4565-9164-39C4925E467B"}[name]
        key = ctypes.create_string_buffer(uuid.UUID(guid).bytes_le)
        path = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(key, 0, None, ctypes.byref(path)):
            raise OSError("Known folder unavailable")
        try:
            return Path(path.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(path)
    return Path.home() / name


class FolderListing(str):
    """Keep actual entry names separate from the Markdown sent to the chat."""
    def __new__(cls, text, names=()):
        value = super().__new__(cls, text)
        value.names = names
        return value


def list_user_folder(name):
    import os
    label = {"Desktop": "桌面", "Downloads": "下载", "Documents": "文档"}[name]
    with os.scandir(user_folder(name)) as entries:
        items = sorted(((not e.is_dir(follow_symlinks=False), e.name) for e in entries
                        if not e.name.startswith(".") and e.name.lower() != "desktop.ini"),
                       key=lambda item: (item[0], item[1].casefold()))
    if not items:
        return f"{label}文件夹里没有可见项目。"
    folders = sum(not is_file for is_file, _ in items)
    lines = [f"**{label}** · {folders} 个文件夹，{len(items)-folders} 个文件"]
    last = None
    for is_file, filename in items[:100]:
        if last != is_file:
            lines.append("\n**文件**\n" if is_file else "\n**文件夹**\n")
            last = is_file
        lines.append("- `" + re.sub(r"[\x00-\x1f`<>]", "�", filename) + "`")
    if len(items) > 100:
        lines.append("\n仅显示前 100 项。")
    return FolderListing("\n".join(lines), [filename for _, filename in items[:100]])

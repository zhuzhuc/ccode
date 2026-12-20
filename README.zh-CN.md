<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/branding/ccode-logo-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/branding/ccode-logo-light.png">
  <img src="assets/branding/ccode-logo-light.png" alt="Ccode" height="54">
</picture>

<br><br>

**跨平台本地优先的 AI 编程与项目工作区桌面助手**

原生 macOS（`SwiftUI + WKWebView`） · 原生 Windows（`Rust + Edge WebView2`） · 本地 FastAPI Agent 运行时

[English](README.md) · **简体中文**

<br>

[![Beta Release](https://img.shields.io/github/v/release/zhuzhuc/ccode?include_prereleases&label=Beta%20Release&color=4f8fff)](https://github.com/zhuzhuc/ccode/releases)
[![macOS](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-111827?logo=apple)](https://github.com/zhuzhuc/ccode/releases)
[![Windows](https://img.shields.io/badge/Windows-10%2F11%20x64-0078d4?logo=windows)](https://github.com/zhuzhuc/ccode/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e)](LICENSE)

</div>

---

## 界面预览

### 深色工作区 · 分屏代码查看器（Tokyo Night）

![Ccode 深色工作区与分屏代码查看器](docs/screenshots/workspace-dark.png)

### 浅色工作区 · 分屏代码查看器（GitHub Light）

![Ccode 浅色工作区与分屏代码查看器](docs/screenshots/workspace-light.png)

### 账号额度与 365 天 Token 统计仪表盘

> 支持累计 Token、单日峰值、最长任务、连续活跃天数、缓存命中率、365 天使用热力图（`日视图 / 周视图 / 累计`），以及 **Antigravity / Codex / Claude** 多账号实时额度进度条与刷新倒计时。

![Ccode 账号额度与 Token 统计仪表盘](docs/screenshots/settings-usage-dark.png)

### 外观设置 · 10 套精选开源代码配色主题

> 统一「跟随系统 / 浅色 / 深色」主题与「标准 / 紧凑」界面密度，内置 10 套开源 IDE 代码配色，支持设置页实时预览与代码查看器状态栏一键热切。

![Ccode 外观设置与 10 套开源代码配色主题](docs/screenshots/settings-appearance.png)

### 原生图片预览与分屏文件浏览器

> 支持项目文件树实时筛选、`@文件名` 行号级引用、内联实时语法高亮编辑，以及项目图片（网格 / 浅底 / 深底切换与缩放）、Office 文档、PDF 与网页链接的原生预览。

![Ccode 原生图片预览与文件浏览器](docs/screenshots/image-preview.png)

---

## 核心特性

- **零 Electron 双端原生同步桌面客户端**
  - **macOS**：采用原生 SwiftUI + WKWebView（`.dmg` 约 3.7 MB），支持原生文件夹选择、拖拽、钥匙串按槽位隔离、平台统一快捷键与深浅零白屏启动动画。
  - **Windows**：采用原生 Rust（`tao` + `wry`）+ 内嵌 `WebView2Loader.dll`，并自动打包精简独立 Python 3.12 运行时（安装包约 32 MB，开箱即用），支持原生主题同步与窗口关闭按钮行为配置。
- **多模型引擎与多账号槽位隔离**
  - 支持 **Claude（Anthropic）**（OAuth 2.0 PKCE 一键登录、导入本机 Claude Code CLI 凭证、`claude setup-token` / API Key、扩展思考链实时流式展示）、**Codex（ChatGPT）**、**Antigravity**（每个账号使用独立的登录文件）、**Ollama（本地模型 15 分钟保活）**、**DeepSeek** 及自定义 OpenAI-Compatible 接口。
  - 每个账号型提供商均支持 **3 个独立账号槽位（`#1 / #2 / #3`）** 及本机代理自动同步（Clash / v2rayN / 系统代理）。
- **极速首字响应（TTFT 优化）与跨模型上下文延续**
  - 应用启动后台预热、会话亲和热池、账号状态 TTL 缓存，显著降低首字等待时间；同一对话内随时切换模型可自动保留完整对话与项目文件读取上下文。
- **分屏代码编辑器、10 套开源配色与内置 Office 全家桶**
  - 内置 **10 套开源代码配色**：`跟随外观`、`GitHub Light`、`GitHub Dark`、`Tokyo Night`、`One Dark Pro`、`Catppuccin Latte`、`Catppuccin Mocha`、`Nord`、`Dracula`、`Solarized Light`，同时作用于文件树代码查看器与对话代码块。
  - 内置 **`office-suite` 办公套件 MCP & Skills**，支持 Word（`.docx`）、Excel（`.xlsx`/`.xls`）、PowerPoint（`.pptx`）与 PDF 读写生成，右侧面板支持 Office / PDF / 网页链接 / 二进制文件与图片预览。
- **账号额度与 Token 用量统计**
  - 本地 SQLite 持久化记录输入 / 输出 / 缓存命中 Token 与耗时，在 **设置 → 额度与用量** 中提供 KPI 概览卡、365 天热力图、周柱状图、累计曲线与多账号额度监控。
- **Codex 风格底部权限审批坞与任务工作台**
  - 文件读取与终端命令统一收口至输入框上方轻量审批坞（`允许一次 / 本会话允许 / 拒绝`，支持 `Enter`/`Esc` 快捷键与已授权项一键撤销）。
  - **任务工作台**提供执行时间线回放、工作区文件 Diff 审阅与一键回滚、Git Worktree 隔离工作区、项目记忆管理与「退出工作区」操作。

---

## 下载与安装（Beta Release）

前往 [**GitHub Releases**](https://github.com/zhuzhuc/ccode/releases) 下载对应平台的最新 Beta 安装包：

| 平台 | 推荐安装包 | 便携压缩包 | 环境要求 |
| --- | --- | --- | --- |
| **macOS (Apple Silicon)** | `ccode-*-macos-arm64.dmg` | `ccode-*-macos-arm64.zip` | macOS 14+，本机需有 Python 3.10+（首次启动自动创建独立虚拟环境） |
| **Windows (x64)** | `ccode-*-windows-x64-setup.exe` | `ccode-*-windows-x64.zip` | Windows 10/11 x64（已内置精简 Python 3.12 与 WebView2 加载器，开箱即用） |

### macOS 首次打开提示

Beta 版应用使用 Ad-hoc 签名。将 `ccode.app` 拖入 `/Applications` 后，若系统 Gatekeeper 提示“无法验证开发者”或“应用已损坏”，请在终端执行一次：

```bash
xattr -dr com.apple.quarantine /Applications/ccode.app
```

### Windows 安装说明

- **安装程序（`-setup.exe`）**：直接运行向导完成每用户安装（无需管理员权限，升级时自动清理旧文件）。
- **便携压缩包（`.zip`）**：解压后可直接双击 `ccode.exe` 运行，或用 PowerShell 运行包内 `Install-ccode.ps1` 创建开始菜单与桌面快捷方式。

---

## 从源码运行与本地构建

### 1. 运行 Web UI / CLI

推荐使用 [uv](https://docs.astral.sh/uv/)（依赖已通过 `uv.lock` 锁定）：

```bash
uv sync --locked
uv run ccode-ui
```

启动后访问 `http://127.0.0.1:8765`。也可使用标准 `venv`：

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
ccode-ui
```

### 2. 本地构建 macOS 原生客户端

需要 macOS 14+ 与 Xcode：

```bash
bash scripts/build_macos.sh
# 产物位置：build/macos/ccode.app
```

### 3. 本地构建 Windows 原生客户端

需要 Windows 10/11 x64、Rust（`cargo`）与 Python 3.10+：

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r win\Resources\requirements.txt
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Configuration Release -BundlePython -Zip -Installer
# 产物位置：build\windows\ccode\、build\windows\ccode-windows-x64.zip、build\windows\ccode-Setup-x64.exe
```

### 4. 运行测试

```bash
uv run --locked pytest -q
node --test tests/ui_*.test.mjs
```

---

## 项目结构

```text
ccode/
├── src/ccode/                # FastAPI 后端、Agent 调度、多模型适配与 SQLite 存储
│   ├── web.py                # 本地 HTTP/SSE 服务与文件/图片/额度 API
│   ├── claude_provider.py    # Claude OAuth 2.0 PKCE、CLI 导入与 Messages 流式直连
│   ├── antigravity.py        # Antigravity 热池、独立账号登录与额度解析
│   ├── codex_provider.py     # Codex CLI 协议适配与账号缓存
│   ├── llm.py                # Ollama / DeepSeek / OpenAI-Compatible 客户端
│   ├── office_suite.py       # 内置 Office 全家桶 MCP & Skills（Word/Excel/PPT/PDF）
│   ├── configuration.py      # 多账号代理同步与运行时配置
│   ├── usage_tracker.py      # Token 用量账本与 365 天活跃热力图
│   ├── task_studio.py        # 任务工作台、工作区快照与 Diff 回放
│   ├── conversations.py      # SQLite 增量会话存储与上下文记忆
│   └── static/               # 双端共享深浅界面、设计令牌与代码/图片/Office 查看器
├── mac/                      # macOS 原生 SwiftUI + WKWebView 工程 (CCode.xcodeproj)
├── win/                      # Windows 原生 Rust + Edge WebView2 工程与安装脚本
├── assets/branding/          # 官方 Ccode 深浅双色 Logo 与多尺寸应用图标
├── docs/screenshots/         # README 展示截图（均为脱敏演示数据）
├── scripts/                  # macOS / Windows 构建与回归验证脚本
└── tests/                    # Python 单元测试（378+）与 Node UI 测试（104+）
```

---

## 隐私与安全说明

- **本地优先**：对话历史、任务快照、Token 统计与工具日志默认仅保存在本机数据目录（macOS：`~/Library/Application Support/CyberFox`；Windows：`%LOCALAPPDATA%\ccode`；可通过 `CCODE_DATA_DIR` 自定义），不上传第三方服务器。
- **授权使用声明**：内置终端、本地检查与 Web/CTF 安全检测工具仅限用于您本人拥有或已获得明确书面授权的目标环境。终端 `safe` 模式与 Git Worktree 隔离属于辅助审批与工作流保护机制，并非操作系统级安全沙箱。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。

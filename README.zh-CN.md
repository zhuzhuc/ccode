<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/branding/ccode-logo-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/branding/ccode-logo-light.png">
  <img src="assets/branding/ccode-logo-light.png" alt="Ccode" height="54">
</picture>

<br><br>

**在本地工作区读代码、审阅变更、运行测试的 AI 编程助手**

原生 macOS（`SwiftUI + WKWebView`） · 原生 Windows（`Rust + Edge WebView2`） · 本地 FastAPI Agent 运行时

[English](README.md) · **简体中文**

<br>

[![Release](https://img.shields.io/github/v/release/zhuzhuc/ccode?label=Release&color=4f8fff)](https://github.com/zhuzhuc/ccode/releases/latest)
[![macOS](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-111827?logo=apple)](https://github.com/zhuzhuc/ccode/releases/latest)
[![Windows](https://img.shields.io/badge/Windows-10%2F11%20x64-0078d4?logo=windows)](https://github.com/zhuzhuc/ccode/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e)](LICENSE)


**[下载最新正式版](https://github.com/zhuzhuc/ccode/releases/latest)** · [快速上手](#快速上手) · [从源码运行](#从源码运行与本地构建)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/welcome-zh-dark.png">
  <img src="docs/screenshots/welcome-zh-light.png" alt="Ccode 新对话欢迎屏，显示示例工作区、四张任务卡和输入建议" width="100%">
</picture>

## 下载与安装

[查看 v0.1.3.19 发布说明](https://github.com/zhuzhuc/ccode/releases/tag/v0.1.3.19) · [下载 SHA-256 校验清单](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/SHA256SUMS.txt)

| 平台 | 安装包 | 压缩包 | 运行要求 |
| --- | --- | --- | --- |
| Windows x64 | [安装程序](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-windows-x64-setup.exe) | [便携版 ZIP](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-windows-x64.zip) | Windows 10 或 11，已捆绑 Python 3.12 |
| macOS Apple Silicon | [磁盘映像 DMG](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-macos-arm64.dmg) | [应用 ZIP](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-macos-arm64.zip) | macOS 14 及以上，需安装 Python 3.10 或更高版本 |

Windows 用户可直接运行安装程序，也可以解压便携版并打开 `ccode.exe`。macOS 版本使用 Ad-hoc 签名，将 `ccode.app` 拖入「应用程序」后，首次启动会创建独立的 Python 虚拟环境。

## 快速上手

1. 在「设置 → 模型」中登录支持的服务、配置 API 密钥，或选择本机运行的 Ollama 模型。
2. 新建对话，展开「查看更多示例指令」，点击「打开项目」并选择项目目录。
3. 点击「审阅当前分支代码 Diff」。卡片会将提示词填入输入框，发送前可以补充范围，例如「只检查登录流程，列出缺少的测试，先不要修改文件」。
4. 展开工具详情查看参数与结果。点击来源中的本地文件，在右侧分屏核对代码。需要访问 GitHub 时，可在「插件」中连接 GitHub 官方 MCP。

## 外观与布局

在「设置 → 外观与语言」中切换 **旗舰融合、工程工作台、温暖人文、精密键盘流、经典** 五种风格。设置面板可选双栏分区、居中面板或紧凑检查器。还可以单独调整会话工具、工具卡片和输入建议。

![外观设置中的五种界面风格和三种设置布局](docs/screenshots/appearance-zh.png)

工作区提供 **28 套配色**。代码查看器和对话代码块共用 **17 套代码主题**，也可选择「跟随外观」。

<details>
<summary>查看更多界面截图</summary>

### 深色工作区 · 分屏代码查看器（Tokyo Night）

![Ccode 深色工作区与分屏代码查看器](docs/screenshots/workspace-dark.png)

### 浅色工作区 · 分屏代码查看器（GitHub Light）

![Ccode 浅色工作区与分屏代码查看器](docs/screenshots/workspace-light.png)

### 账号额度与 365 天 Token 统计仪表盘

> 支持累计 Token、单日峰值、最长任务、连续活跃天数、缓存命中率、365 天使用热力图（`日视图 / 周视图 / 累计`），以及 **Antigravity / Codex / Claude** 多账号实时额度进度条与刷新倒计时。

![Ccode 账号额度与 Token 统计仪表盘](docs/screenshots/settings-usage-dark.png)

[浅色工作区](docs/screenshots/ui-workspace.png) · [深色插件管理页](docs/screenshots/ui-plugins.png) · [查看代码主题预览](docs/screenshots/settings-code-themes.png)

### 原生图片预览与分屏文件浏览器

> 支持项目文件树实时筛选、`@文件名` 行号级引用、内联实时语法高亮编辑，以及项目图片（网格 / 浅底 / 深底切换与缩放）、Office 文档、PDF 与网页链接的原生预览。

![Ccode 原生图片预览与文件浏览器](docs/screenshots/image-preview.png)

</details>

## 核心特性

- **零 Electron 双端原生同步桌面客户端**
  - **macOS**：采用原生 SwiftUI + WKWebView，支持原生文件夹选择、拖拽、钥匙串按槽位隔离、平台统一快捷键与深浅零白屏启动动画。
  - **Windows**：采用原生 Rust（`tao` + `wry`）+ 内嵌 `WebView2Loader.dll`，并自动打包精简独立 Python 3.12 运行时，支持原生主题同步与窗口关闭按钮行为配置。
- **多模型引擎与多账号槽位隔离**
  - 支持 **Claude（Anthropic）**（OAuth 2.0 PKCE 一键登录、导入本机 Claude Code CLI 凭证、`claude setup-token` / API Key、扩展思考链实时流式展示）、**Codex（ChatGPT）**、**Antigravity**（每个账号使用独立的登录文件）、**Ollama（本地模型 15 分钟保活）**、**DeepSeek** 及自定义 OpenAI-Compatible 接口。
  - 每个账号型提供商均支持 **3 个独立账号槽位（`#1 / #2 / #3`）** 及本机代理自动同步（Clash / v2rayN / 系统代理）。
- **极速首字响应（TTFT 优化）与跨模型上下文延续**
  - 应用启动后台预热、会话亲和热池、账号状态 TTL 缓存，显著降低首字等待时间；同一对话内随时切换模型可自动保留完整对话与项目文件读取上下文。
- **分屏代码编辑器、代码配色与内置 Office 全家桶**
  - 内置 **`office-suite` 办公套件 MCP & Skills**，支持 Word（`.docx`）、Excel（`.xlsx`/`.xls`）、PowerPoint（`.pptx`）与 PDF 读写生成，右侧面板支持 Office / PDF / 网页链接 / 二进制文件与图片预览。
- **账号额度与 Token 用量统计**
  - 本地 SQLite 持久化记录输入 / 输出 / 缓存命中 Token 与耗时，在 **设置 → 额度与用量** 中提供 KPI 概览卡、365 天热力图、周柱状图、累计曲线与多账号额度监控。
- **Codex 风格底部权限审批坞与任务工作台**
  - 文件读取与终端命令统一收口至输入框上方轻量审批坞（`允许一次 / 本会话允许 / 拒绝`，支持 `Enter`/`Esc` 快捷键与已授权项一键撤销）。
  - **任务工作台**提供执行时间线回放、工作区文件 Diff 审阅与一键回滚、Git Worktree 隔离工作区、项目记忆管理与「退出工作区」操作。
- **GitHub 与桌面操作**
  - 连接 GitHub 官方 MCP 后，可在授权范围内查询 Issue、审阅 PR、排查 Actions 失败日志。
  - 使用内置浏览器查看网页，或在右侧 Computer Use 面板检查桌面操作权限、预览与急停控件。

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
└── tests/                    # Python 与 Node.js 回归测试
```

---

## 隐私与安全说明

- **本地优先**：对话历史、任务快照、Token 统计与工具日志默认仅保存在本机数据目录（macOS：`~/Library/Application Support/CyberFox`；Windows：`%LOCALAPPDATA%\ccode`；可通过 `CCODE_DATA_DIR` 自定义）。使用远程模型或外部工具时，请求中包含的提示词、文件内容或截图可能会发送给对应服务。
- **授权使用声明**：内置终端、本地检查与 Web/CTF 安全检测工具仅限用于您本人拥有或已获得明确书面授权的目标环境。终端 `safe` 模式与 Git Worktree 隔离属于辅助审批与工作流保护机制，并非操作系统级安全沙箱。

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。

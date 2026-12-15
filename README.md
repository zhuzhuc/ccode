<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/branding/ccode-logo-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/branding/ccode-logo-light.png">
  <img src="assets/branding/ccode-logo-light.png" alt="Ccode" height="52">
</picture>

<br><br>

**跨平台本地 AI 编程与项目工作区桌面助手**

原生 macOS (SwiftUI) · 原生 Windows (Rust + Edge WebView2) · 本地 FastAPI Agent 运行时

[![Release](https://img.shields.io/github/v/release/zhuzhuc/ccode?include_prereleases&label=Beta%20Release&color=3b82f6)](https://github.com/zhuzhuc/ccode/releases)
[![macOS](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-111827?logo=apple)](https://github.com/zhuzhuc/ccode/releases)
[![Windows](https://img.shields.io/badge/Windows-10%2F11%20x64-0078d4?logo=windows)](https://github.com/zhuzhuc/ccode/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)

</div>

---

## 界面预览

### 深色工作区 · 分屏代码查看器（Tokyo Night）

![ccode 深色工作区与代码查看器](docs/screenshots/workspace-dark.png)

### 浅色工作区 · 分屏代码查看器（GitHub Light）

![ccode 浅色工作区与代码查看器](docs/screenshots/workspace-light.png)

### 账号额度与 Token 统计仪表盘

> 支持累计 Token、单日峰值、最长任务、连续活跃天数、缓存命中率、365 天使用热力图（日视图 / 周视图 / 累计曲线）以及 Antigravity / Codex 多账号实时额度与重置倒计时。

![ccode 账号额度与 Token 统计](docs/screenshots/settings-usage-dark.png)

### 外观设置 · 10 套精选开源代码配色主题

> 统一「跟随系统 / 浅色 / 深色」主题与「标准 / 紧凑」密度，内置 10 套开源代码配色主题并支持设置页实时预览与代码查看器状态栏一键切换。

![ccode 外观设置与开源代码配色主题](docs/screenshots/settings-appearance.png)

---

## 核心特性

- **macOS & Windows 双端同步原生客户端**
  - macOS 使用原生 SwiftUI + WKWebView（支持原生文件夹选择、拖拽、快捷键与系统外观同步）；Windows 使用原生 Rust + 内嵌 Edge WebView2 加载器并内置精简 Python 运行时，双端共用同一套 UI 令牌与交互体验。
- **多模型引擎与极速首字响应（TTFT 优化）**
  - 支持 **Antigravity**、**Codex (ChatGPT)**、**Ollama（本地）**、**OpenAI**、**DeepSeek** 及自定义 OpenAI-Compatible 接口。
  - 启动后台自动预热 Antigravity / Codex 会话池与账号缓存，Ollama 启用模型长连接保活，同一对话中跨模型切换自动保留完整上下文与文件读取记录。
- **分屏代码与原生图片查看器**
  - 内置 10 套开源代码配色：**跟随外观、GitHub Light、GitHub Dark、Tokyo Night、One Dark Pro、Catppuccin Latte、Catppuccin Mocha、Nord、Dracula、Solarized Light**，同时作用于文件树代码查看器与对话代码块。
  - 支持文件树实时筛选、`⌘P / Ctrl+P` 模糊快速打开、`@文件名` 行号级引用，以及 PNG / JPG / WebP / GIF / SVG 等项目图片的原生预览、缩放与底色切换（网格 / 浅底 / 深底）。
- **账号额度与 Token 用量统计**
  - 本地持久化记录每轮对话的输入 / 输出 / 缓存命中 Token 与耗时，在 **设置 → 额度与用量** 中提供 KPI 指标、365 天热力图、周统计柱状图、累计曲线与多账号额度监控。
- **透明权限审批与任务工作台**
  - 采用底部轻量权限审批坞（单次允许 / 本会话允许 / 拒绝），支持已授权项管理与撤销。
  - **任务工作台**提供执行时间线回放、工作区文件 Diff 审阅与一键回滚、Git Worktree 隔离工作区、项目记忆管理与会话分支。
- **本地扩展与持久化记忆**
  - 全部对话、任务记录与工具日志保存在本地 SQLite 中；支持 MCP 服务器配置、自定义 Skills、独立终端抽屉以及安全实验 / CTF 授权扫描工作流。

---

## 下载与安装（Beta Release）

前往 [**GitHub Releases**](https://github.com/zhuzhuc/ccode/releases) 下载对应平台的最新 Beta 安装包：

| 平台 | 推荐安装包 | 便携压缩包 | 环境要求 |
| --- | --- | --- | --- |
| **macOS (Apple Silicon)** | `ccode-*-macos-arm64.dmg` | `ccode-*-macos-arm64.zip` | macOS 14+，本机需有 Python 3.10+（首次启动自动初始化独立虚拟环境） |
| **Windows (x64)** | `ccode-*-windows-x64-setup.exe` | `ccode-*-windows-x64.zip` | Windows 10/11 x64（已内置精简 Python 3.12 与 WebView2 加载器，开箱即用） |

### macOS 首次打开说明

Beta 版应用采用 Ad-hoc 签名。将 `ccode.app` 拖入 `/Applications` 后，若系统 Gatekeeper 提示“无法验证开发者”或“应用已损坏”，请在终端执行一次：

```bash
xattr -dr com.apple.quarantine /Applications/ccode.app
```

### Windows 安装说明

- **安装程序**：直接运行 `ccode-*-windows-x64-setup.exe`，按向导完成每用户安装（无需管理员权限）。
- **便携压缩包**：解压 `ccode-*-windows-x64.zip` 后可直接双击 `ccode.exe` 运行，或右键使用 PowerShell 运行包内的 `Install-ccode.ps1` 创建开始菜单与桌面快捷方式。

---

## 从源码运行与构建

### 1. 运行 Web UI / CLI

推荐使用 [uv](https://docs.astral.sh/uv/)（仓库已通过 `uv.lock` 锁定依赖）：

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

需要 Windows 10/11 x64、Rust (`cargo`) 与 Python 3.10+：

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
├── src/ccode/                # FastAPI 后端、Agent 调度、模型适配与本地存储
│   ├── web.py                # Web 服务、SSE 流式对话与文件/额度 API
│   ├── antigravity.py        # Antigravity 会话预热池与额度解析
│   ├── codex_provider.py     # Codex CLI 协议适配与账号缓存
│   ├── llm.py                # Ollama / OpenAI / DeepSeek 统一客户端
│   ├── usage_tracker.py      # Token 统计与 365 天活动热力图账本
│   ├── task_studio.py        # 任务工作台、变更快照与回放
│   ├── conversations.py      # SQLite 增量会话存储与上下文记忆
│   └── static/               # 双端共享的前端界面、主题令牌与代码查看器
├── mac/                      # macOS 原生 SwiftUI + WKWebView 工程 (CCode.xcodeproj)
├── win/                      # Windows 原生 Rust + Edge WebView2 工程与安装脚本
├── scripts/                  # macOS / Windows 构建与回归验证脚本
├── docs/screenshots/         # README 展示截图
└── tests/                    # Python 单元测试与 Node UI 渲染/交互测试
```

---

## 数据与安全说明

- **本地优先**：对话历史、任务快照、Token 统计与工具日志默认仅保存在本机数据目录（macOS：`~/Library/Application Support/CyberFox`；Windows：`%LOCALAPPDATA%\ccode`；可通过 `CCODE_DATA_DIR` 自定义），不上传第三方遥测服务器。
- **授权使用声明**：内置的 Web 安全检测、扫描与终端工具仅限用于您本人拥有或已获得明确书面授权的目标与本地实验环境。终端 `safe` 模式与工作区隔离为辅助审批机制，并非操作系统级安全沙箱。

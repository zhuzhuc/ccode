<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/branding/ccode-logo-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/branding/ccode-logo-light.png">
  <img src="assets/branding/ccode-logo-light.png" alt="Ccode" height="54">
</picture>

<br><br>

**An AI coding assistant for your local workspace**

Native macOS (`SwiftUI + WKWebView`) · Native Windows (`Rust + Edge WebView2`) · Local FastAPI Agent Runtime

**English** · [简体中文](README.zh-CN.md)

<br>

[![Release](https://img.shields.io/github/v/release/zhuzhuc/ccode?label=Release&color=4f8fff)](https://github.com/zhuzhuc/ccode/releases/latest)
[![macOS](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-111827?logo=apple)](https://github.com/zhuzhuc/ccode/releases/latest)
[![Windows](https://img.shields.io/badge/Windows-10%2F11%20x64-0078d4?logo=windows)](https://github.com/zhuzhuc/ccode/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e)](LICENSE)


**[Download the latest release](https://github.com/zhuzhuc/ccode/releases/latest)** · [Quick start](#quick-start) · [Run from source](#run-from-source--local-development)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/welcome-en-dark.png">
  <img src="docs/screenshots/welcome-en-light.png" alt="Ccode welcome screen with a demo workspace, four task cards and prompt suggestions" width="100%">
</picture>

## Download and install

[Release notes for v0.1.3.19](https://github.com/zhuzhuc/ccode/releases/tag/v0.1.3.19) · [SHA-256 checksums](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/SHA256SUMS.txt)

| Platform | Installer | Archive | Requirements |
| --- | --- | --- | --- |
| Windows x64 | [Setup EXE](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-windows-x64-setup.exe) | [Portable ZIP](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-windows-x64.zip) | Windows 10 or 11, Python 3.12 included |
| macOS Apple Silicon | [Disk image](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-macos-arm64.dmg) | [App ZIP](https://github.com/zhuzhuc/ccode/releases/download/v0.1.3.19/ccode-v0.1.3.19-macos-arm64.zip) | macOS 14+ and Python 3.10+ |

On Windows, run the installer or extract the portable ZIP and open `ccode.exe`. On macOS, drag the ad-hoc signed `ccode.app` into Applications. The app creates a dedicated Python environment at first launch.

## Quick start

1. Open **Settings → Model**. Sign in to a supported provider, enter an API key, or select a local Ollama model.
2. Start a new chat, expand **More examples**, and choose **Open project** to select a folder.
3. Select **Review the branch diff**. The card fills the composer so you can narrow the request before sending. Try “Review the login flow only. Identify missing tests and leave the files unchanged.”
4. Expand a tool call to compare its inputs and results. Click a local file in the sources row to inspect it beside the conversation. For GitHub tasks, connect the official GitHub MCP server in **Plugins**.

## Appearance and layout

Choose **Hybrid**, **Elements**, **Editorial**, **Precision**, or **Classic** in the appearance settings. Switch the settings panel between Split, Sheet, and Inspector layouts. Adjust session tools, tool cards, and prompt suggestions independently.

![Appearance settings with five interface styles and three panel layouts](docs/screenshots/appearance-en.png)

Choose from **28 workspace palettes**. The code viewer and chat share **17 syntax themes** plus **Auto**.

<details>
<summary>More workspace screenshots</summary>

### Dark Workspace · Split-Pane Code Viewer (Tokyo Night)

![Ccode Dark Workspace and Split-Pane Code Viewer](docs/screenshots/workspace-dark.png)

### Light Workspace · Split-Pane Code Viewer (GitHub Light)

![Ccode Light Workspace and Split-Pane Code Viewer](docs/screenshots/workspace-light.png)

### Account Quota & 365-Day Token Usage Dashboard

> Track lifetime tokens, daily peak, longest task, active streak, cache hit rate, 365-day usage heatmap (`Daily / Weekly / Cumulative`), and live multi-account quota cards with reset timestamps & countdowns across **Antigravity**, **Codex**, and **Claude**.

![Ccode Account Quota and 365-Day Token Usage Dashboard](docs/screenshots/settings-usage-dark.png)

[Light workspace](docs/screenshots/ui-workspace.png) · [Dark plugin manager](docs/screenshots/ui-plugins.png) · [Preview the syntax themes](docs/screenshots/settings-code-themes.png)

### Native Image, Office & File Explorer Preview

> Browse project files with live filtering, line-range `@file` citations, inline syntax-highlighted editing, and native preview for images (checkerboard / light / dark canvas & zoom), Office documents, PDFs, and web links.

![Ccode Native Image Preview and File Explorer](docs/screenshots/image-preview.png)

</details>

## Key Features

- **Native macOS & Windows Desktop Clients (Zero Electron)**
  - **macOS**: Built with SwiftUI + WKWebView, featuring native folder selection, drag-and-drop, macOS Keychain isolation, unified shortcuts, and a zero-white-flash boot animation synced to your theme.
  - **Windows**: Built with Rust (`tao` + `wry`) + embedded `WebView2Loader.dll` and an automatically trimmed standalone Python 3.12 runtime that runs out of the box—complete with native theme sync and configurable close-button behavior.
- **Multi-Model & Multi-Account Orchestration**
  - Supports **Claude (Anthropic)** (OAuth 2.0 PKCE login, Claude Code CLI credential import, `claude setup-token` / API key, extended thinking), **Codex (ChatGPT)**, **Antigravity** (separate file-based sign-in for each account slot), **Ollama** (local models with `15m` keep-alive), **DeepSeek**, and **Custom OpenAI-Compatible** endpoints.
  - Up to **3 isolated account slots (`#1 / #2 / #3`)** per provider with automatic local proxy sync (Clash / v2rayN / system proxy).
- **Fast Time-To-First-Token (TTFT) & Cross-Model Continuity**
  - Background boot prewarming, conversation-affinity warm session pools, TTL account/auth caching, and seamless conversation + file-read context preservation when switching models mid-thread.
- **Split-Pane Code Editor, Syntax Themes & Built-in Office Suite**
  - Built-in **`office-suite` MCP & Skills** for reading and generating Word (`.docx`), Excel (`.xlsx`/`.xls`), PowerPoint (`.pptx`), and PDF files, paired with right-panel previews for Office docs, PDFs, web links, binaries, and images.
- **Account Quota & Token Analytics**
  - Local SQLite token ledger powering KPI summary cards, 365-day contribution heatmaps, weekly bar charts, cumulative trend curves, and live multi-account quota progress bars with reset countdowns.
- **Codex-Style Permission Dock & Task Workbench**
  - Clean bottom permission approval dock (`Allow once / Allow for session / Deny`, `Enter`/`Esc` shortcuts, and revocable session grants) for file reads and terminal commands.
  - **Task Workbench** with timestamped execution timeline replay, workspace file diff review & one-click revert, Git worktree isolation, project memory management, and Leave Workspace support.
- **GitHub and desktop tools**
  - Connect the official GitHub MCP server to inspect issues, review pull requests, and investigate failed Actions jobs within your granted permissions.
  - Browse pages in the built-in browser or open the Computer Use panel to check desktop permissions, preview activity, and stop a task.

---

## Run from Source & Local Development

### 1. Run Web UI / CLI

Using [uv](https://docs.astral.sh/uv/) (recommended, locked via `uv.lock`):

```bash
uv sync --locked
uv run ccode-ui
```

Open `http://127.0.0.1:8765` in your browser. Or with standard `venv`:

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
ccode-ui
```

### 2. Build Native macOS App

Requires macOS 14+ and Xcode:

```bash
bash scripts/build_macos.sh
# Output: build/macos/ccode.app
```

### 3. Build Native Windows App

Requires Windows 10/11 x64, Rust (`cargo`), and Python 3.10+:

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r win\Resources\requirements.txt
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1 -Configuration Release -BundlePython -Zip -Installer
# Output: build\windows\ccode\, build\windows\ccode-windows-x64.zip, build\windows\ccode-Setup-x64.exe
```

### 4. Run Tests

```bash
uv run --locked pytest -q
node --test tests/ui_*.test.mjs
```

---

## Project Structure

```text
ccode/
├── src/ccode/                # FastAPI backend, agent loop, providers & SQLite storage
│   ├── web.py                # Local HTTP/SSE server, file/image/quota APIs
│   ├── claude_provider.py    # Claude OAuth 2.0 PKCE, CLI import & Messages streaming
│   ├── antigravity.py        # Antigravity warm pool, per-slot sign-in & quota parser
│   ├── codex_provider.py     # Codex CLI protocol adapter & account TTL cache
│   ├── llm.py                # Ollama / DeepSeek / OpenAI-compatible client
│   ├── office_suite.py       # Built-in Office Suite MCP & Skills (Word/Excel/PPT/PDF)
│   ├── configuration.py      # Multi-account proxy sync & runtime settings
│   ├── usage_tracker.py      # Token usage ledger & 365-day activity heatmap
│   ├── task_studio.py        # Task workbench, workspace snapshots & diff replay
│   ├── conversations.py      # Incremental SQLite chat storage & bounded memory
│   └── static/               # Shared Light/Dark UI, tokens, code/image/Office viewers
├── mac/                      # Native macOS SwiftUI + WKWebView project (CCode.xcodeproj)
├── win/                      # Native Windows Rust + Edge WebView2 client & installers
├── assets/branding/          # Official Ccode Light & Dark brand logos and app icons
├── docs/screenshots/         # README showcase screenshots (synthetic demo data only)
├── scripts/                  # macOS/Windows build & regression scripts
└── tests/                    # Python and Node.js regression tests
```

---

## Privacy & Responsible Use

- **Local-First Storage**: Conversations, task snapshots, token ledgers, and archived tool logs are stored locally (macOS: `~/Library/Application Support/CyberFox`; Windows: `%LOCALAPPDATA%\ccode`; override via `CCODE_DATA_DIR`). Remote providers and tools may receive prompts, file contents, or screenshots included in a request.
- **Authorized Use Only**: Built-in terminal, local inspection, and authorized web/CTF testing tools are intended strictly for environments you own or have explicit written permission to test. Terminal `safe` mode and Git worktree isolation are approval/workflow guards, not OS-level sandboxes.

---

## License

Released under the [MIT License](LICENSE).

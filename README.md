<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/branding/ccode-logo-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="assets/branding/ccode-logo-light.png">
  <img src="assets/branding/ccode-logo-light.png" alt="Ccode" height="54">
</picture>

<br><br>

**Local-First Cross-Platform AI Coding & Workspace Desktop Assistant**

Native macOS (`SwiftUI + WKWebView`) · Native Windows (`Rust + Edge WebView2`) · Local FastAPI Agent Runtime

**English** · [简体中文](README.zh-CN.md)

<br>

[![Beta Release](https://img.shields.io/github/v/release/zhuzhuc/ccode?include_prereleases&label=Beta%20Release&color=4f8fff)](https://github.com/zhuzhuc/ccode/releases)
[![macOS](https://img.shields.io/badge/macOS-14%2B%20Apple%20Silicon-111827?logo=apple)](https://github.com/zhuzhuc/ccode/releases)
[![Windows](https://img.shields.io/badge/Windows-10%2F11%20x64-0078d4?logo=windows)](https://github.com/zhuzhuc/ccode/releases)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e)](LICENSE)

</div>

---

## Visual Preview

### Dark Workspace · Split-Pane Code Viewer (Tokyo Night)

![Ccode Dark Workspace and Split-Pane Code Viewer](docs/screenshots/workspace-dark.png)

### Light Workspace · Split-Pane Code Viewer (GitHub Light)

![Ccode Light Workspace and Split-Pane Code Viewer](docs/screenshots/workspace-light.png)

### Account Quota & 365-Day Token Usage Dashboard

> Track lifetime tokens, daily peak, longest task, active streak, cache hit rate, 365-day usage heatmap (`Daily / Weekly / Cumulative`), and live multi-account quota cards with reset timestamps & countdowns across **Antigravity**, **Codex**, and **Claude**.

![Ccode Account Quota and 365-Day Token Usage Dashboard](docs/screenshots/settings-usage-dark.png)

### Appearance and theme previews

> Open **Settings → Appearance** to choose a workspace palette. Eight palettes adapt to light and dark mode. Expand **Fixed light and dark palettes** for the 14 original presets.

![Lagoon workspace palette in dark mode](docs/screenshots/settings-appearance.png)

[Light workspace](docs/screenshots/ui-workspace.png) · [Dark plugin manager](docs/screenshots/ui-plugins.png) · [Preview the syntax themes](docs/screenshots/settings-code-themes.png)

### Native Image, Office & File Explorer Preview

> Browse project files with live filtering, line-range `@file` citations, inline syntax-highlighted editing, and native preview for images (checkerboard / light / dark canvas & zoom), Office documents, PDFs, and web links.

![Ccode Native Image Preview and File Explorer](docs/screenshots/image-preview.png)

---

## Key Features

- **Native macOS & Windows Desktop Clients (Zero Electron)**
  - **macOS**: Built with SwiftUI + WKWebView (~3.7 MB DMG), featuring native folder selection, drag-and-drop, macOS Keychain isolation, unified shortcuts, and a zero-white-flash boot animation synced to your theme.
  - **Windows**: Built with Rust (`tao` + `wry`) + embedded `WebView2Loader.dll` and an automatically trimmed standalone Python 3.12 runtime (~32 MB Setup EXE) that runs out of the box—complete with native theme sync and configurable close-button behavior.
- **Multi-Model & Multi-Account Orchestration**
  - Supports **Claude (Anthropic)** (OAuth 2.0 PKCE login, Claude Code CLI credential import, `claude setup-token` / API key, extended thinking), **Codex (ChatGPT)**, **Antigravity** (separate file-based sign-in for each account slot), **Ollama** (local models with `15m` keep-alive), **DeepSeek**, and **Custom OpenAI-Compatible** endpoints.
  - Up to **3 isolated account slots (`#1 / #2 / #3`)** per provider with automatic local proxy sync (Clash / v2rayN / system proxy).
- **Fast Time-To-First-Token (TTFT) & Cross-Model Continuity**
  - Background boot prewarming, conversation-affinity warm session pools, TTL account/auth caching, and seamless conversation + file-read context preservation when switching models mid-thread.
- **Split-Pane Code Editor, Syntax Themes & Built-in Office Suite**
  - The code viewer and chat blocks share **15 syntax themes** plus **Auto**. Preview them in Settings or switch from the viewer status bar without changing your workspace palette.
  - Built-in **`office-suite` MCP & Skills** for reading and generating Word (`.docx`), Excel (`.xlsx`/`.xls`), PowerPoint (`.pptx`), and PDF files, paired with right-panel previews for Office docs, PDFs, web links, binaries, and images.
- **Account Quota & Token Analytics**
  - Local SQLite token ledger powering KPI summary cards, 365-day contribution heatmaps, weekly bar charts, cumulative trend curves, and live multi-account quota progress bars with reset countdowns.
- **Codex-Style Permission Dock & Task Workbench**
  - Clean bottom permission approval dock (`Allow once / Allow for session / Deny`, `Enter`/`Esc` shortcuts, and revocable session grants) for file reads and terminal commands.
  - **Task Workbench** with timestamped execution timeline replay, workspace file diff review & one-click revert, Git worktree isolation, project memory management, and Leave Workspace support.

---

## Download Beta Release

Download the latest macOS or Windows Beta package from [**GitHub Releases**](https://github.com/zhuzhuc/ccode/releases):

| Platform | Recommended Installer | Portable Archive | Requirements |
| --- | --- | --- | --- |
| **macOS (Apple Silicon)** | `ccode-*-macos-arm64.dmg` | `ccode-*-macos-arm64.zip` | macOS 14+ & Python 3.10+ (auto-creates a dedicated venv on first launch) |
| **Windows (x64)** | `ccode-*-windows-x64-setup.exe` | `ccode-*-windows-x64.zip` | Windows 10/11 x64 (bundles standalone Python 3.12 & WebView2 loader—zero setup) |

### macOS First-Launch Note

Beta builds use ad-hoc signing. After dragging `ccode.app` into `/Applications`, if macOS Gatekeeper warns about an unverified developer, run once in Terminal:

```bash
xattr -dr com.apple.quarantine /Applications/ccode.app
```

### Windows Installation

- **Installer (`-setup.exe`)**: Run the Inno Setup wizard for a per-user installation (no admin privileges required; supports clean upgrades).
- **Portable ZIP**: Extract `ccode-*-windows-x64.zip` and launch `ccode.exe` directly, or run `Install-ccode.ps1` inside the folder to create Start Menu and Desktop shortcuts.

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
└── tests/                    # Python pytest suite (378+) & Node UI tests (104+)
```

---

## Privacy & Responsible Use

- **Local-First Storage**: Conversations, task snapshots, token ledgers, and archived tool logs stay strictly on your machine (macOS: `~/Library/Application Support/CyberFox`; Windows: `%LOCALAPPDATA%\ccode`; override via `CCODE_DATA_DIR`).
- **Authorized Use Only**: Built-in terminal, local inspection, and authorized web/CTF testing tools are intended strictly for environments you own or have explicit written permission to test. Terminal `safe` mode and Git worktree isolation are approval/workflow guards, not OS-level sandboxes.

---

## License

Released under the [MIT License](LICENSE).

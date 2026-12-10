# ccode

ccode is a local CTF/lab assistant. It is designed for targets you own or intentionally run for practice, such as local Docker CTF services or authorized security research environments.

⚠️ **IMPORTANT: Only use ccode on systems you own or have explicit written permission to test!**

## What It Does

- Runs an autonomous step loop against one authorized target.
- Stores observations and actions in SQLite.
- Calls a local Ollama-compatible model for structured next actions.
- Preserves HTTP state through cookies and headers.
- Detects common CTF flag patterns in tool output.
- Validates HTTP(S) URL syntax. Host allowlists are not enforced.

## Enhanced CTF Features

- **Directory Bruteforce**: Built-in wordlist for common CTF paths (flag.txt, admin, api, etc.)
- **SQL Injection Testing**: Basic SQLi vulnerability detection
- **XSS Testing**: Cross-site scripting vulnerability checks
- **Parameter Fuzzing**: Discover hidden parameters
- **Enhanced HTTP Methods**: Support for GET, POST, PUT, DELETE, PATCH, OPTIONS, HEAD
- **Header Control**: Custom HTTP headers for requests
- **Enhanced Flag Detection**: Multiple flag format patterns (CTF{}, flag{}, MD5/SHA hashes, etc.)

## What It Does Not Do

- It does not establish or verify authorization for a target.
- It does not run exploit frameworks automatically.
- It does not scan networks by default.
- It does not provide stealth, persistence, credential theft, or post-exploitation behavior.

## Quick Start

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
ollama pull qwen2.5:14b
ccode --target http://127.0.0.1:8080 --model qwen2.5:14b
```

## Web UI

Start the local interface:

```bash
ccode-ui
```

Then open:

```text
http://127.0.0.1:8765
```

The UI lets you set the target URL, Ollama model, max steps, and model provider. Runs are stored under `cyberfox_runs/`, with one SQLite database per run.

The model selector reads from the local Ollama API at `/api/tags` and `/api/ps`. Models currently loaded by Ollama are marked as running and sorted first. Change the Ollama URL field and click `Refresh Models` if Ollama is listening somewhere other than `http://127.0.0.1:11434`.

## Scan Skills

A skill is an ordered tool sequence plus driving metadata. Five built-in skills ship with ccode (Quick Recon, Full Web Audit, API Audit, SRC Deep Scan, CTF Quick); pick one in the web UI settings panel, or leave `AI 驱动` to let the model choose tools itself.

Custom skills load from the first readable `skills.json`:

- `./skills.json` (next to the server)
- `~/.cyberfox/skills.json`
- or the path in the `CYBERFOX_SKILLS` environment variable

```json
{
  "skills": [
    {
      "id": "login_audit",
      "name": "Login Audit",
      "description": "Weak credentials, token leaks, and login-flow checks.",
      "icon": "🔑",
      "category": "audit",
      "tags": ["login"],
      "estimated_minutes": 6,
      "prompt": "Focus on the login flow only.",
      "max_steps": 15,
      "steps": [
        { "tool": "fingerprint", "reason": "Identify stack" },
        { "tool": "discover_params", "reason": "Find login params" },
        { "tool": "weak_password_test", "reason": "Weak credential audit" },
        { "tool": "note", "message": "Login audit done." }
      ]
    }
  ]
}
```

`category` is one of `recon | audit | attack | external | ctf`. Entries missing a `name` or `steps` are ignored, and a user skill with the same `id` as a built-in one replaces it.

## Target handling and terminal sessions

The current target mode is **unrestricted by host**. `Scope.assert_url_allowed`
checks the HTTP(S) scheme and hostname only. The legacy `--scope` and
`--no-private-networks` options are accepted for compatibility but do not restrict
requests. The target settings panel shows this behavior. Use only targets you own
or are authorized to test.

Terminal `safe` mode is a command-pattern approval aid, **not an OS sandbox**.
Commands run with the backend user's permissions. Each conversation has its own
working directory, history, approval queue and background jobs. The UI terminal
and agent share that conversation's session. Approvals cannot be granted by a
model tool argument. Deleting a conversation stops its background jobs; server
shutdown stops all managed jobs. Shell `export` variables do not persist between
commands; the working directory does.

Chats are stored in `cyberfox_runs/_conversations.sqlite3`. New chat preserves the
previous chat; deleting a chat removes its backend memory. Server restart keeps
chat memory and terminal cwd/policy, but live commands and pending approvals are
not resumed. The browser caches the visible transcript. Model prompts use a
bounded recent context; complete history remains stored. Old browser-only chats
from before this version cannot reconstruct missing server memory.

Use **开始扫描 / 扫描目标 / scan target**, `/scan`, or the scan button to start a
scan. Questions and explanations stay in chat without tool execution. File
analysis routes by file type; LSB extraction requires an explicit LSB request and
an image. During a task, the composer Send button becomes Stop and cancels chat or scanning; changing chats
is deferred until the task finishes to prevent results appearing in another chat.

## Reproducible development and verification

`uv.lock` locks runtime and test dependencies for supported Python versions.
`.python-version` selects Python 3.11 for reproducible development builds.

```bash
uv sync --locked
uv run --locked pytest -q
node --test tests/ui_intent.test.mjs
node scripts/ui_regression.mjs
```

The UI regression starts isolated local servers and a disposable headless Chrome
profile. It uses a deterministic local model fixture, needs no API key, and never
uses your saved MCP config or deletes your run history. It checks user clicks,
chat persistence, cancellation, terminal isolation and mobile layout. Set
`CHROME_PATH` if Chrome is installed outside the default macOS location.

Set `CYBERFOX_DATA_DIR` to keep runs/uploads outside the checkout. `mcp.json`,
uploads, local databases, screenshots and editor state are ignored by Git.
`mac/Resources/requirements.txt` is exported from the lock for the bundled backend:

```bash
uv export --locked --no-dev --no-emit-project -o mac/Resources/requirements.txt
bash scripts/build_macos.sh
```

The macOS build uses the Xcode project in `mac/` and bundles backend source
and the exported requirements; it still needs a compatible Python interpreter. API keys remain in memory for the browser session.

### Windows Client

Build the native Windows desktop client (`win/`, Edge WebView2 + bundled Python backend):

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_windows.ps1
```

Pass `-Zip` to also create a portable archive at `build/windows/ccode-windows-x64.zip`.
The build outputs `build/windows/ccode/ccode.exe` along with the bundled backend under `build/windows/ccode/server/` and requires Microsoft Edge WebView2 Runtime (preinstalled on Windows 10/11) and Python 3.10+.

## Architecture

```text
CLI
 |
 v
Orchestrator ---- SQLite Memory
 |
 v
Local LLM Client ---- Ollama API
 |
 v
Tool Registry ---- URL Validation ---- HTTP Client
 |
 v
Report / Flag Detection
```

The orchestrator loops through:

1. Build prompt from target, observations, and available tools.
2. Request a strict JSON action from the local model.
3. Validate the action schema.
4. Validate URL syntax and execute the selected tool.
5. Persist the result.
6. Stop on flag discovery, explicit finish, or max step count.

## Files

- `src/ccode/cli.py`: command-line entry point.
- `src/ccode/web.py`: local web UI and run API.
- `src/ccode/static/`: browser interface assets.
- `src/ccode/orchestrator.py`: autonomous loop.
- `src/ccode/llm.py`: Ollama-compatible model client.
- `src/ccode/tools.py`: tool registry.
- `src/ccode/scope.py`: URL syntax validation (legacy scope facade).
- `src/ccode/memory.py`: SQLite state storage.

- `src/ccode/conversations.py`: durable chat storage and bounded model context.
- `src/ccode/chat_support.py`: tool schemas, progress and answer formatting.
- `src/ccode/terminal.py`, `terminal_tools.py`: session lifecycle and tool adapters.
- `src/ccode/static/chat.js`, `terminal.js`, `intent.js`, `files.js`: chat control, terminal UI and explicit intent routing.
- `src/ccode/chat_agent.py`, `api_models.py`: chat execution and typed API request contracts.

## Conversation interaction

Chat uses `/api/chat/stream` (SSE) for public answer text and real tool lifecycle
events. Greetings bypass the tool catalogue; `note` and `finish` are protocol
controls, not executed tasks. A reply owns one activity timeline: tool start and
result share a call ID, completed operations collapse above the answer, and raw
output opens on demand. Approval buttons appear inline; approval resumes the same
turn, and denial returns an actual non-execution result. Saved chats retain the
activity transcript. There are no duplicate working, elapsed-time or task-done
cards. `harness.js` and `harness.css` own this interaction and presentation.

The macOS build script now builds the same Xcode client as `mac/ccode.xcodeproj`
and bundles all current backend and static files into `build/macos/ccode.app`.
`/api/version`, the native bundle manifest, and static asset URLs share a content
fingerprint. The native client remembers its local port to keep its existing
browser storage and only adopts a server with the same fingerprint.

You can type and send follow-up questions while a reply or scan runs. They appear
above the composer and are sent in order when the current task ends; each queued
question can be removed before it is sent. The Stop control is separate when the
composer contains another question. Replies render Markdown blocks, and directory
results have separate folder/file sections with filename filtering.

## ccode rename

The product, macOS bundle, app icon, UI and assistant identity are now ccode.
Run `ccode-ui` or open `build/macos/ccode.app`. The existing Python module name,
legacy CLI aliases, bundle identifier and data directory remain compatible so
saved chats, settings and uploads survive this rename. Branding artwork and
image-generation prompts are in `assets/branding/`.

## Task workbench (2026-11)

Open **任务工作台** in the top bar. Every chat turn is recorded locally in
`cyberfox_runs/_studio.sqlite3` (the existing data directory name is retained so
upgrades keep chat history).

- **Execution timeline and replay**: timestamped tool starts, outputs, exit states,
  diagnostic events and final responses survive page reloads. Replay displays
  recorded events; it does not execute commands again.
- **Change review**: text snapshots compare the workspace at the start and end of
  a task, including pre-existing uncommitted content. Accept records review;
  revert restores the starting content only if every affected file still matches
  the recorded ending content. Concurrent tasks disable automatic revert.
- **Source-backed project memory**: discover README/AGENTS/project manifests,
  edit or delete memories, and invalidate them when their source hash changes.
  Up to four current memories (6,000 characters total) enter the model context.
- **Failure recovery**: errors receive a category and recovery guidance. The model
  can change its approach within a budget of two failures; repeated identical
  actions remain blocked. The budget ending marks the task failed.
- **Evaluation lab**: run three fixed cases using the selected model and compare
  pass counts, latency and task evidence across runs. These are basic regression
  checks, not a comprehensive coding benchmark. Provider token usage is currently
  unavailable and is shown as such, never estimated as an actual measurement.

### Rename compatibility

The Python package is now `ccode`, and the native project is
`mac/CCode.xcodeproj` with scheme `CCode`, producing `ccode.app`.
Use `python -m ccode.web`, `ccode-ui`, `ccode`, or `ccode-mcp` after installing
with `python -m pip install -e .`. Existing `cyberfox-*` console entry points,
`CYBERFOX_*` environment settings, browser storage keys and on-disk data folders
remain supported. `CCODE_*` environment variables take precedence.

### Snapshot scope and limitations

Review covers UTF-8 text files discoverable by Git in the terminal's starting
working directory: at most 512 KiB per file and 16 MiB total. Binary files,
symlinks, ignored files and common credential files are excluded and reported.
A task that changes directories or edits files outside that root is not fully
covered. Avoid concurrent edits in the same workspace during execution: snapshots
observe changes, rather than attributing them to a particular process. Revert
checks all paths and hashes first, but a filesystem error during writes can still
require manual recovery. This is not an isolated-worktree execution system.

Task records contain command output and file differences. Keep the local data
folder private. Project memory discovery is explicit, and obsolete memories are
excluded from prompts until refreshed. Running tasks/evaluations are marked
interrupted after server restart; they are not silently resumed.

See [the interview walkthrough](docs/interview-demo.md) for a reproducible demo.

## Folder attachments

Use **文件夹** beside the composer attachment button. The macOS app opens a native
folder picker and also accepts a folder dragged from Finder. The browser version
accepts a path on the machine running the backend. Preview the recursive file
list, then select **附加到当前聊天**. The next message reads the selected folder
before answering. Folder selection is stored separately for each conversation.

`host_folder_read(path, offset=0)` reads UTF-8 text in nested directories and
returns continuation offsets. Passing a directory to `host_file_read` delegates
to this reader. Pages are capped at 4,200 content characters so tool results are
not silently cut off by the model context adapter. The scan caps at 3,000 entries,
256 KiB per file and 2 MiB total text. Dependencies, generated directories,
symlinks, binary files and common secret files are explicitly reported as skipped.
Large projects should be explored by subdirectory or specific file; the Agent
must not claim omitted files/pages have been read.

### Working in a selected project

Choose **设为项目工作区** after previewing a folder. The next chat turn uses that
folder as its terminal working directory and change-review root. The Agent can
create nested files with `project_file_write` and inspect existing files with
`project_file_read`. Replacing an existing file requires its current SHA-256,
so a stale edit is rejected instead of overwriting newer content. These file
tools reject paths outside the selected root and symlink traversal. Terminal
commands retain the existing command approval policy; the selected project is
not an OS-level sandbox. Project tasks allow up to 20 tool calls per turn.

The macOS toolbar and Extensions menu include **任务工作台**. Clicking a conversation
rail mark opens its preview card and jumps to that turn; Escape dismisses it.

### Conversation memory and archived output

Long conversations retain separate budgets for user requirements, changes and
choices, unfinished work, and verification evidence. Source-labelled excerpts
remain alongside model summaries, including when the summarizer fails or omits a
requirement. New overflow between summary batches remains visible without an
extra model call. Memory is bounded and lossy; current user instructions and
actual tool evidence take precedence over summaries.

Foreground terminal commands stream their complete output into conversation-scoped
UTF-8 archives under `cyberfox_runs/tool_outputs/`. Long tool and MCP results are
also archived before the chat adapter shortens them. The model receives a bounded
head/tail preview and a `log_id`; `tool_output_read(log_id, offset=0)` returns up
to 4,200 characters and a `next_offset` for continuation. Offsets count Unicode
characters. Archives survive backend restarts and stay on disk with local task
data. Existing background-job logs remain bounded ring buffers, and output already
shortened internally by another tool cannot be reconstructed by the archive.

### Generation budgets and regression checks

Generation limits are separate for answers, tool calls (including full-file
writes), and conversation summaries. Configure them before starting the backend:

| Purpose | Setting | Default |
| --- | --- | --- |
| Answer | `CCODE_TEXT_MAX_TOKENS` | 4096 |
| Tool / JSON action | `CCODE_TOOL_MAX_TOKENS` | 8192 |
| Memory summary | `CCODE_SUMMARY_MAX_TOKENS` | 1024 |

Values must be integers from 256 to 32768; the model/server may impose a lower
limit. Legacy `CYBERFOX_*` equivalents remain accepted, with `CCODE_*` taking
precedence. OpenAI requests use `max_completion_tokens`; other compatibility
providers retain `max_tokens`, and Ollama uses `num_predict`.

A provider-reported length cutoff rejects the generation before tool arguments
are used. A stream ending without a completion marker is reported as incomplete.
Partial text may already have appeared while streaming; it is not recorded as a
successful final response. There is no automatic replay of a cut-off generation.
See the [official Chat Completions reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)
for completion limits and finish reasons.

`.github/workflows/regression.yml` runs locked Python tests on 3.10/3.11/3.12,
Node UI unit tests, and an isolated macOS Chrome regression on pushes and pull
requests. It also supports manual dispatch. No model service or API key is needed;
failed browser runs upload diagnostic artifacts. Saving this workflow locally
does not trigger a remote GitHub Actions run.

### Exact edits, project checks and isolated workspaces

`project_file_patch(path, expected_sha256, edits)` edits existing UTF-8 files
without regenerating the complete file. Each item has `old_text` and `new_text`;
old text must match exactly once. Replacements apply in order, then commit as one
atomic write. Missing/ambiguous matches or a stale hash leave the file unchanged.
Patches share the existing change review, file permissions and verification path.

Project observations reuse content hashes when inode, size, mtime, ctime and mode
are unchanged. Directory enumeration still detects new/deleted files. Validation
performs full content hashing before and after execution; cached observations
never substitute for final verification. Scans are bounded at 5,000 files and
32 MiB, and incomplete coverage cannot produce a verified result.

Open **任务工作台 → 项目设置** to edit validation commands and inspect log usage.
Project validation lives in `.ccode/validation.json`, for example:

```json
{"commands": [
  {"name": "Unit tests", "kind": "test", "command": "python -m unittest discover -s tests", "timeout": 120},
  {"name": "Build", "kind": "build", "command": "npm run build", "timeout": 120}
]}
```

Up to eight commands run through the existing terminal approval policy. Kinds are
`syntax`, `test`, `build`, `lint`, or `custom`; timeout is 1–900 seconds. An explicit
empty list disables automatic checks. Without configuration, existing project
entry points are discovered. Syntax-only checks are labelled separately from
tests and builds in replies and task history.

In the **文件夹** dialog, **创建隔离工作区** creates a `codex/task-*` Git branch and
worktree and selects it for subsequent chat, terminal, snapshots and verification.
The source must be a clean Git repository root with an existing commit; ordinary
folders continue using direct execution. Ignored dependencies/environments are
not copied. This is an independent working directory, not an OS sandbox.

Use **预览隔离工作区变更**, then **将已预览变更合入原项目** to apply the entire reviewed
Git patch, including new files, deletions and binaries. The source must remain
clean at the original commit, and the preview hash must still match. No source
commit is created. Applying switches the conversation back to the source; the
worktree and branch remain available for inspection. Each isolated workspace
supports one application. Large previews use 100,000-byte pages from an immutable snapshot, with a full
patch download. The UI enables application after the last page is displayed;
patches over 32 MiB are rejected. Concurrent in-app workspace
operations are blocked while creation/application runs.

### Archived output limits

Logs default to 14 days retention, 256 MiB total payload, and 16 MiB per command.
Set `CCODE_LOG_RETENTION_DAYS`, `CCODE_LOG_TOTAL_BYTES`, or `CCODE_LOG_MAX_BYTES`
before starting the backend (positive integers; legacy `CYBERFOX_LOG_*` settings
are accepted). Expired and oldest completed logs are cleaned automatically, or
with **项目设置 → 清理过期及超额日志**. Active logs are protected while commands run,
so concurrent commands may temporarily exceed the total completed-log quota.
Output reaching the per-log cap is explicitly labelled incomplete.

Unicode character offsets retain their existing meaning. A persisted index
lets later pages seek close to the requested offset after one initial index scan.
Deleting a conversation also deletes its output archives. Expired logs return an
explicit unavailable result rather than rerunning the original command.

Validation rules are captured at the beginning of a turn. If a task changes
`.ccode/validation.json`, its new rules require review and a new turn before
automatic verification can use them.

### Isolation review and cleanup

Large isolation patches can be reviewed page by page in the folder dialog or
downloaded as `ccode-workspace.patch`. Pages and the download share the same
SHA-256 snapshot; paging does not regenerate a diff. Refreshing the preview
replaces that workspace's previous snapshot. Applying always rebuilds the live
diff and rejects any change since preview. Preview creation also reserves the
workspace so in-app tasks cannot start during generation. Git subprocesses strip
inherited `GIT_*` settings, preserving only the explicitly created temporary
index, and spool output before enforcing the 32 MiB read limit.

**任务工作台 → 项目设置 → 隔离工作区** lists the current project's worktrees.
**清理已合入目录** is available for newly applied worktrees with a recorded patch
hash. Cleanup verifies that the worktree still matches the applied patch, refuses
ignored files or any conversation still selecting the directory, then removes the
worktree while keeping its Git branch. A worktree with later edits is retained.
Older applied worktrees without a recorded apply hash require manual Git cleanup.
Cleanup also discards the cached preview. Avoid external edits during cleanup;
these application guards are not filesystem-wide locks.

**恢复自动验证** removes `.ccode/validation.json` for the currently selected
project and restores test/build discovery. It checks the selected root and rejects the reset while tasks or workspace
operations are running.

### Native launch behavior

The macOS startup scene now hands off only after page structure, saved theme and
account presentation have initialized. Each navigation owns a separate readiness
token and a 30-second watchdog. Missing documents, initialization errors and web
process termination show a retryable page error. Retrying a page reloads its local
URL without restarting the backend. Healthy page reloads retain the current workspace.
Late callbacks from earlier attempts cannot dismiss a newer error screen.

The native window shows a short status message on the saved theme background until
the workspace is ready. Native readiness and real WebKit checks need no backend,
credentials or saved conversation data:

```bash
mkdir -p build
xcrun swiftc -parse-as-library mac/CCode/LaunchState.swift mac/CCode/WebView.swift mac/CCode/StartupView.swift mac/CCode/ServerProcess.swift scripts/native_startup_regression.swift -o build/native-startup-regression
build/native-startup-regression
```

The macOS CI job runs these checks after browser regression. Production artwork
can also be rendered with `scripts/render_startup.swift`, which exports light and
dark loading states and retryable failure screens.

### Incremental conversations and older-message paging

Chat storage keeps messages as ordered SQLite rows in the existing
`_conversations.sqlite3` file. Legacy JSON conversations migrate transactionally
on first access; message fields and memory summaries are preserved. A malformed
legacy record remains untouched. Ordinary turns append only new rows, with
optimistic count/revision checks against concurrent writers. Prompt history is a
lazy range view, so reading the recent model window does not deserialize the
whole conversation. Complete raw history remains on disk.

Use **加载更早消息** above the conversation to read earlier messages, 40 at a time.
The older-history view retains at most 200 displayed entries. **返回最新消息**
restores the recent window; sending a message also returns there first. Browsing
older pages does not replace the browser's recent cache. Older cache formats use
an exact message anchor; long anchors travel in a JSON body. If the cache was
shortened and cannot be matched, **读取已保存消息** opens a server-backed view
while preserving the cache for return.

New replies retain their tool/verification/review metadata for later history
pages. Legacy server-only messages may have only text when older UI metadata was
never saved. Internal tool protocol messages stay out of the visible transcript.
History entries have stable sequence cursors, including for repeated identical
user messages. Branching copies the complete server prefix with SQL, regardless
of which history page is displayed. A failed copy stops branch creation instead
of showing an apparent branch with missing model context.

Browser-only messages that were never stored by the backend cannot be recreated
from server history; their existing browser cache remains available. Paging uses
`GET /api/chat/{id}/history`, and legacy anchor resolution uses
`POST /api/chat/{id}/history/anchor`.

任务工作台支持继续中断、失败或已停止的项目任务：先查看完整目标、操作记录、未知结果和当前文件差异，再创建关联的新任务。继续时使用当前模型配置，先读取项目现状，不自动重放历史命令，也不沿用旧审批。预览后文件或任务状态变化会要求重新核对；同一任务只能创建一个后续任务。快照仅覆盖限定大小的文本文件，外部服务、后台进程、大文件及被排除内容仍需重新检查。旧版任务可手动补全目标。

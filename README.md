# CyberFox

CyberFox is a local, scoped CTF/lab agent framework. It is designed for targets you own or intentionally run for practice, such as local Docker CTF services or authorized security research environments.

⚠️ **IMPORTANT: Only use CyberFox on systems you own or have explicit written permission to test!**

## What It Does

- Runs an autonomous step loop against one authorized target.
- Stores observations and actions in SQLite.
- Calls a local Ollama-compatible model for structured next actions.
- Preserves HTTP state through cookies and headers.
- Detects common CTF flag patterns in tool output.
- Enforces target scope before any network request.

## Enhanced CTF Features

- **Directory Bruteforce**: Built-in wordlist for common CTF paths (flag.txt, admin, api, etc.)
- **SQL Injection Testing**: Basic SQLi vulnerability detection
- **XSS Testing**: Cross-site scripting vulnerability checks
- **Parameter Fuzzing**: Discover hidden parameters
- **Enhanced HTTP Methods**: Support for GET, POST, PUT, DELETE, PATCH, OPTIONS, HEAD
- **Header Control**: Custom HTTP headers for requests
- **Enhanced Flag Detection**: Multiple flag format patterns (CTF{}, flag{}, MD5/SHA hashes, etc.)

## What It Does Not Do

- It does not attack arbitrary public targets.
- It does not run exploit frameworks automatically.
- It does not scan networks by default.
- It does not provide stealth, persistence, credential theft, or post-exploitation behavior.

## Quick Start

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
ollama pull qwen2.5:14b
cyberfox --target http://127.0.0.1:8080 --model qwen2.5:14b
```

## Web UI

Start the local interface:

```bash
cyberfox-ui
```

Then open:

```text
http://127.0.0.1:8765
```

The UI lets you set the target URL, Ollama model, max steps, and optional scope file. Runs are stored under `cyberfox_runs/`, with one SQLite database per run.

The model selector reads from the local Ollama API at `/api/tags` and `/api/ps`. Models currently loaded by Ollama are marked as running and sorted first. Change the Ollama URL field and click `Refresh Models` if Ollama is listening somewhere other than `http://127.0.0.1:11434`.

## Explicit Scope

Localhost and RFC1918 private addresses are allowed by default. For any other hostname, create a scope file:

```text
example.test
ctf.internal
```

Then run:

```bash
cyberfox --target http://example.test --scope scope.txt
```

Only add targets where you have explicit authorization.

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
Tool Registry ---- Scope Guard ---- HTTP Client
 |
 v
Report / Flag Detection
```

The orchestrator loops through:

1. Build prompt from target, observations, and available tools.
2. Request a strict JSON action from the local model.
3. Validate the action schema.
4. Enforce scope and execute the selected tool.
5. Persist the result.
6. Stop on flag discovery, explicit finish, or max step count.

## Files

- `src/cyberfox/cli.py`: command-line entry point.
- `src/cyberfox/web.py`: local web UI and run API.
- `src/cyberfox/static/`: browser interface assets.
- `src/cyberfox/orchestrator.py`: autonomous loop.
- `src/cyberfox/llm.py`: Ollama-compatible model client.
- `src/cyberfox/tools.py`: scoped tool registry.
- `src/cyberfox/scope.py`: target authorization checks.
- `src/cyberfox/memory.py`: SQLite state storage.

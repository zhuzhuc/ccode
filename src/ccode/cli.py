from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

from ccode.memory import Memory
from ccode.orchestrator import Orchestrator

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
SEVERITY_COLOR = {"critical": "\033[31m", "high": "\033[33m", "medium": "\033[36m",
                  "low": "\033[32m", "info": "\033[90m"}
RESET = "\033[0m"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a local CTF/lab agent (host allowlists are not enforced).")
    parser.add_argument("--target", required=True, help="Authorized HTTP(S) target URL.")
    parser.add_argument("--model", default="", help="Model name (defaults to the provider default).")
    parser.add_argument("--provider", default="ollama",
                        choices=["ollama", "openai", "groq", "deepseek", "custom"],
                        help="LLM provider.")
    parser.add_argument("--api-key", default="", help="API key for the selected provider.")
    parser.add_argument("--ollama-url", default="", help="Base URL override (Ollama / custom).")
    parser.add_argument("--playbook", default="", help="Run a deterministic playbook instead of the LLM loop.")
    parser.add_argument("--scope", help="Legacy host list; retained for compatibility, not enforced.")
    parser.add_argument("--memory", default="ccode.sqlite3", help="SQLite memory path.")
    parser.add_argument("--max-steps", type=int, default=20)
    parser.add_argument("--proxy", default="", help="HTTP proxy URL for all requests.")
    parser.add_argument("--out", default="", help="Write a Markdown report to this path.")
    parser.add_argument("--json-out", default="", help="Write a JSON report to this path.")
    parser.add_argument("--quiet", action="store_true", help="Only print the final summary.")
    parser.add_argument("--no-color", action="store_true", help="Disable ANSI colours.")
    parser.add_argument(
        "--no-private-networks",
        action="store_true",
        help="Legacy compatibility option; does not restrict private targets.",
    )
    return parser


def colorize(text: str, severity: str, enabled: bool) -> str:
    if not enabled:
        return text
    return f"{SEVERITY_COLOR.get(severity, '')}{text}{RESET}"


def first_line(text: str, limit: int = 160) -> str:
    line = str(text or "").strip().splitlines()
    if not line:
        return ""
    head = line[0].strip()
    return head[:limit] + ("..." if len(head) > limit else "")


async def stream_events(memory_path: str, quiet: bool, color: bool) -> int:
    """Print events as the agent writes them. Returns the last seen event id."""
    last_id = 0
    while True:
        try:
            memory = Memory(memory_path)
            try:
                events = memory.events_since(last_id, limit=200)
            finally:
                memory.close()
        except Exception:
            await asyncio.sleep(0.5)
            continue
        for event in events:
            last_id = max(last_id, event.id)
            if quiet:
                continue
            if event.kind == "action":
                tool = event.payload.get("tool", "?")
                reason = first_line(event.payload.get("reason", ""), 110)
                print(f"  [{event.step:>3}] {colorize(tool, 'medium', color):<24} {reason}", flush=True)
            elif event.kind == "result":
                ok = "ok " if event.payload.get("ok", True) else "ERR"
                print(f"  [{event.step:>3}] {'→':<2} {ok} {first_line(event.payload.get('output', ''), 140)}", flush=True)
            elif event.kind == "error":
                print(f"  [{event.step:>3}] {colorize('error', 'critical', color)} "
                      f"{first_line(event.payload.get('message', ''), 140)}", flush=True)
            elif event.kind == "vulnerabilities":
                vulns = event.payload.get("vulns", [])
                print(f"  [{event.step:>3}] {colorize(f'+{len(vulns)} vulnerabilities', 'high', color)}", flush=True)
        await asyncio.sleep(0.4)


def collect_vulns(memory_path: str) -> list[dict]:
    memory = Memory(memory_path)
    try:
        events = memory.events_since(0, limit=5000)
    finally:
        memory.close()
    merged: dict[str, dict] = {}
    for event in events:
        if event.kind != "vulnerabilities":
            continue
        for vuln in event.payload.get("vulns", []):
            key = str(vuln.get("id") or f"{vuln.get('title')}{vuln.get('endpoint')}")
            merged[key] = vuln
    return sorted(merged.values(),
                  key=lambda v: SEVERITY_ORDER.get(str(v.get("severity", "info")).lower(), 5))


def render_markdown(vulns: list[dict], target: str, status: str) -> str:
    lines = [
        "# ccode Report",
        "",
        f"- Target: `{target}`",
        f"- Status: {status}",
        f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- Vulnerabilities: {len(vulns)}",
        "",
    ]
    for index, vuln in enumerate(vulns, 1):
        severity = str(vuln.get("severity", "info")).upper()
        lines.append(f"## {index}. [{severity}] {vuln.get('title', 'Untitled')}")
        lines.append("")
        lines.append(f"- Endpoint: `{vuln.get('endpoint', '')}`")
        if vuln.get("evidence"):
            lines.append(f"- Evidence: {vuln.get('evidence')}")
        if vuln.get("recommendation"):
            lines.append(f"- Fix: {vuln.get('recommendation')}")
        lines.append("")
    return "\n".join(lines)


async def run_async(args: argparse.Namespace) -> int:
    color = not args.no_color and sys.stdout.isatty()
    orchestrator = Orchestrator(
        target=args.target,
        model=args.model,
        memory_path=args.memory,
        scope_file=args.scope,
        max_steps=args.max_steps,
        ollama_url=args.ollama_url,
        provider=args.provider,
        api_key=args.api_key,
        playbook_id=args.playbook,
        proxy_url=args.proxy,
        rate_limit_ms=0,
        allow_private_networks=not args.no_private_networks,
    )
    print(f"ccode · target={args.target} · provider={args.provider} · steps={args.max_steps}", flush=True)

    task = asyncio.create_task(orchestrator.run())
    watcher = asyncio.create_task(stream_events(args.memory, args.quiet, color))
    try:
        result = await task
    except asyncio.CancelledError:
        result = None
    finally:
        watcher.cancel()
        try:
            await watcher
        except asyncio.CancelledError:
            pass

    vulns = collect_vulns(args.memory) if Path(args.memory).exists() else []
    counts: dict[str, int] = {}
    for vuln in vulns:
        severity = str(vuln.get("severity", "info")).lower()
        counts[severity] = counts.get(severity, 0) + 1

    print("\n" + "=" * 60)
    if result is None:
        print("Scan cancelled.")
        status = "cancelled"
    else:
        print(result.message)
        status = "completed" if result.completed else "failed"

    if vulns:
        summary = "  ".join(
            f"{colorize(severity, severity, color)}={counts[severity]}"
            for severity in sorted(counts, key=lambda s: SEVERITY_ORDER.get(s, 5))
        )
        print(f"Vulnerabilities ({len(vulns)}): {summary}")
        for vuln in vulns[:10]:
            severity = str(vuln.get("severity", "info")).lower()
            print(f"  [{colorize(severity.upper(), severity, color):<8}] {vuln.get('title', 'Untitled')}"
                  f"  {vuln.get('endpoint', '')}")
        if len(vulns) > 10:
            print(f"  ... and {len(vulns) - 10} more")
    else:
        print("No vulnerabilities recorded.")
    print("=" * 60)

    if args.out:
        Path(args.out).write_text(render_markdown(vulns, args.target, status), encoding="utf-8")
        print(f"Markdown report -> {args.out}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(
            {"target": args.target, "status": status, "vulnerabilities": vulns},
            indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"JSON report -> {args.json_out}")

    if result is None:
        return 130
    return 0 if result.completed else 1


def main() -> None:
    args = build_parser().parse_args()
    try:
        raise SystemExit(asyncio.run(run_async(args)))
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        raise SystemExit(130)


if __name__ == "__main__":
    main()

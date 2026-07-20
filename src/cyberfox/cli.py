from __future__ import annotations

import argparse
import asyncio

from cyberfox.orchestrator import Orchestrator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a scoped local CTF/lab agent.")
    parser.add_argument("--target", required=True, help="Authorized HTTP(S) target URL.")
    parser.add_argument("--model", default="gemma3:1b", help="Ollama model name.")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--scope", help="Optional newline-delimited authorized host list.")
    parser.add_argument("--memory", default="cyberfox.sqlite3", help="SQLite memory path.")
    parser.add_argument("--max-steps", type=int, default=20)
    return parser


async def run_async(args: argparse.Namespace) -> int:
    orchestrator = Orchestrator(
        target=args.target,
        model=args.model,
        memory_path=args.memory,
        scope_file=args.scope,
        max_steps=args.max_steps,
        ollama_url=args.ollama_url,
    )
    result = await orchestrator.run()
    print(result.message)
    return 0 if result.completed else 1


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_async(args)))


if __name__ == "__main__":
    main()


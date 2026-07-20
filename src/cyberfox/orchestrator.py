from __future__ import annotations

import asyncio
from dataclasses import dataclass

from pydantic import ValidationError

from cyberfox.llm import OllamaClient
from cyberfox.memory import Memory
from cyberfox.scope import Scope
from cyberfox.tools import Action, ToolRegistry


SYSTEM_PROMPT = """You are CyberFox, an intelligent CTF (Capture The Flag) assistant for authorized security research.
You operate ONLY on the explicitly authorized target. Analyze responses carefully and choose the next logical action.

Return ONLY a single JSON object with no additional text or explanations:
{
  "tool": "tool_name",
  "reason": "why you chose this action",
  "path": "/optional-path",
  "method": "GET|POST|PUT|DELETE|PATCH|OPTIONS|HEAD",
  "data": {"key": "value"},
  "headers": {"Header": "value"},
  "params": {"param": "value"},
  "message": "note or final message"
}

Available Tools:
1. http_request: Make HTTP requests with full control over method, headers, and data
2. directory_bruteforce: Discover hidden directories and files
3. sql_injection_test: Test for SQL injection vulnerabilities
4. xss_test: Test for XSS vulnerabilities
5. parameter_fuzz: Find hidden parameters
6. note: Record important observations
7. finish: Complete the task

Workflow Strategy:
1. FIRST: Use directory_bruteforce to discover interesting paths
2. THEN: Explore found paths with http_request
3. IF parameters found: Test with sql_injection_test or xss_test
4. ALWAYS: Record observations with note
5. WHEN flag found: finish immediately

Rules:
- ONLY target the authorized scope
- Stop immediately when a flag is found
- Think step by step, record your reasoning
- No brute force attacks beyond reasonable wordlists
- Record all findings with note tool
"""


@dataclass
class RunResult:
    completed: bool
    message: str


class Orchestrator:
    def __init__(
        self,
        target: str,
        model: str,
        memory_path: str,
        scope_file: str | None,
        max_steps: int,
        ollama_url: str,
    ) -> None:
        self.target = target
        self.scope = Scope.from_file(scope_file)
        self.scope.assert_url_allowed(target)
        self.memory = Memory(memory_path)
        self.llm = OllamaClient(model=model, base_url=ollama_url)
        self.tools = ToolRegistry(target=target, scope=self.scope)
        self.max_steps = max_steps

    async def run(self) -> RunResult:
        try:
            for step in range(1, self.max_steps + 1):
                prompt = self._build_prompt(step)
                action = None
                # Retry up to 3 times for invalid model responses
                for retry in range(3):
                    try:
                        raw_action = await self.llm.complete_json(prompt)
                        action = Action.model_validate(raw_action)
                        break
                    except (ValidationError, Exception) as error:
                        if retry == 2:  # Last retry
                            self.memory.add(step, "error", {"message": str(error)})
                            return RunResult(False, f"stopped on invalid model action: {error}")
                        await asyncio.sleep(0.5)
                        continue

                self.memory.add(step, "action", action.model_dump())
                result = await self.tools.execute(action)
                self.memory.add(
                    step,
                    "result",
                    {"ok": result.ok, "output": result.output, "metadata": result.metadata},
                )

                if "flag" in result.metadata:
                    return RunResult(True, f"flag found: {result.metadata['flag']}")
                if action.tool == "finish":
                    return RunResult(True, result.output)
                await asyncio.sleep(0)
            return RunResult(False, f"max steps reached: {self.max_steps}")
        finally:
            self.memory.close()
            await self.tools.close()

    def _build_prompt(self, step: int) -> str:
        events = [
            {"step": event.step, "kind": event.kind, "payload": event.payload}
            for event in self.memory.recent()
        ]
        return (
            f"{SYSTEM_PROMPT}\n"
            f"Target: {self.target}\n"
            f"Step: {step} of {self.max_steps}\n"
            f"Tools: {self.tools.descriptions()}\n"
            f"Recent events: {events}\n"
            "Choose the next single action."
        )


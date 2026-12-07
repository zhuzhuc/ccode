from __future__ import annotations

import asyncio
import httpx
import json
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from ccode.llm import create_llm, make_client
from ccode.memory import Memory
from ccode.scope import Scope
from ccode.tools import Action, ToolRegistry
from ccode.playbooks import get_playbook


def _err_text(e: BaseException) -> str:
    """A never-empty, informative error string. httpx connection errors often
    have an empty `str()` and carry the real cause in `__cause__`, which is why
    the log showed bare "ConnectError: " with nothing after it."""
    detail = str(e).strip() or str(getattr(e, "__cause__", "") or "").strip() or repr(e).strip()
    if not detail or detail == type(e).__name__:
        return type(e).__name__
    return f"{type(e).__name__}: {detail}"


_CONN_ERROR_NAMES = {
    "ConnectError", "ConnectTimeout", "ReadTimeout", "ReadError",
    "NetworkError", "ProxyError", "RemoteProtocolError", "TimeoutException",
}


def _is_conn_error(e: BaseException) -> bool:
    return type(e).__name__ in _CONN_ERROR_NAMES



SYSTEM_PROMPT = """You are ccode, an autonomous penetration testing and SRC vulnerability scanner agent. You operate ONLY on the explicitly authorized target.

Your goal is to methodically discover vulnerabilities, extract sensitive information, and generate a comprehensive security report.

Return ONLY a single JSON object with no additional text or explanations:
{
  "tool": "tool_name",
  "reason": "why you chose this action",
  "path": "/optional-path",
  "method": "GET|POST|PUT|DELETE|PATCH|OPTIONS|HEAD",
  "data": {"key": "value"},
  "headers": {"Header": "value"},
  "params": {"param": "value"},
  "param_name": "target_parameter",
  "message": "note or final message",
  "command": "shell command (terminal_run / terminal_start)",
  "timeout": 120,
  "job_id": "background job id (terminal_logs / terminal_stop)"
}

RECOMMENDED SCAN STRATEGY:
0. You have a real terminal on the machine running ccode: terminal_run executes
   a shell command and remembers the working directory (cd persists), terminal_start
   launches a long-running job (e.g. a local server/listener), terminal_logs reads its
   output, terminal_stop kills it. Call terminal_tools once to see which CLI binaries
   exist (nmap, sqlmap, nuclei, ffuf, python3, jq…). The terminal only touches this
   local host — never the remote target unless the user asked for host-side work.
1. fingerprint + waf_detect - Understand the target
2. headers_analyze + cookie_analyze - Security posture
2b. discover_params on each endpoint - Find all input vectors
2c. If serious parameters found: run_sqlmap, run_nuclei for deep verification
3. directory_bruteforce - Map the application
4. crawl_js + parameter_fuzz - Find endpoints and parameters
5. For each endpoint found: sql_injection_test, xss_test, ssti_test
6. For forms/APIs: nosql_injection_test, xxe_test, csrf_check
7. cors_test + ssrf_test - Infrastructure testing
8. secrets_scan on all responses
9. generate_report - Produce final vulnerability report

RULES:
- If WAF detected (403 responses), try WAF bypass encodings automatically
- Use differential analysis: compare normal vs injected responses
- ONLY target the authorized scope
- Record ALL findings with note tool
- Assign severity to vulnerabilities (critical/high/medium/low/info)
- Stop when a flag is found or after comprehensive scan
- Generate report when scan is complete
"""


@dataclass
class RunResult:
    completed: bool
    message: str
    kind: str | None = None            # e.g. "invalid_action"
    suggested_model: str | None = None


class Orchestrator:
    def __init__(
        self,
        target: str,
        model: str,
        memory_path: str,
        scope_file: str | None,
        max_steps: int,
        ollama_url: str,
        provider: str = "ollama",
        api_key: str = "",
        playbook_id: str = "",
        proxy_url: str = "",
        rate_limit_ms: int = 0,
        allow_private_networks: bool = True,
        mcp: Any = None,
        terminal_session_id: str | None = None,
    ) -> None:
        self.target = target
        self.scope = Scope.from_file(scope_file, allow_private_networks=allow_private_networks)
        self.scope.assert_url_allowed(target)
        self.memory = Memory(memory_path)
        self.llm = create_llm(
            provider=provider,
            model=model,
            base_url=ollama_url,
            api_key=api_key,
        )
        self.tools = ToolRegistry(target=target, scope=self.scope,
                                  proxy_url=proxy_url, rate_limit_ms=rate_limit_ms,
                                  mcp=mcp, terminal_session_id=terminal_session_id)
        self.ollama_url = ollama_url
        self.provider = provider
        self.model = model
        self.max_steps = max_steps
        self.playbook = get_playbook(playbook_id) if playbook_id else None
        self._cached_tool_desc: str | None = None

    async def _suggest_model(self) -> str | None:
        """When the model keeps emitting invalid actions, recommend a stronger
        alternative that is already installed locally. Prefer models known to be
        good at structured / JSON tool-calling; skip abliterated variants which
        tend to drop the required `tool` field."""
        if (self.provider or "ollama").lower() != "ollama":
            return None
        try:
            async with make_client(self.ollama_url, timeout=8) as client:
                resp = await client.get(f"{self.ollama_url.rstrip('/')}/api/tags")
                resp.raise_for_status()
                names = [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
        except Exception:
            names = []
        current = (self.model or "").lower()
        preferred = [
            "qwen2.5:14b", "qwen2.5:7b", "qwen2.5-coder:14b", "qwen2.5-coder:7b",
            "qwen2.5:32b", "llama3.1:8b", "llama3:8b", "mistral:7b", "gemma2:9b",
        ]
        for cand in preferred:
            if cand in names and cand != current:
                return cand
        # Fall back to any non-abliterated installed model that isn't the current one.
        for n in names:
            if n.lower() != current and "abliter" not in n.lower():
                return n
        return None

    async def run(self) -> RunResult:
        try:
            # Playbook mode: run deterministic steps
            if self.playbook:
                return await self._run_playbook()
            # LLM mode: ask model for each step
            consecutive_conn_errors = 0
            for step in range(1, self.max_steps + 1):
                prompt = self._build_prompt(step)
                action = None
                for retry in range(3):
                    try:
                        raw_action = await self.llm.complete_json(prompt)
                        action = Action.model_validate(raw_action)
                        break
                    except (ValidationError, ValueError) as error:
                        # Model replied but the payload isn't a valid action
                        # (bad JSON, missing `tool`, wrong types). Retry; after 3
                        # failures treat it as a model-capability problem and offer
                        # a friendly switch-model prompt instead of dying with a
                        # raw traceback.
                        if retry == 2:
                            self.memory.add(step, "error", {"message": str(error)})
                            suggested = await self._suggest_model()
                            msg = (
                                "Model returned an invalid action 3 times in a row. "
                                "ccode needs the model to reply with valid JSON that "
                                f"includes a 'tool' field; the current model ({self.model}) "
                                "appears unable to produce the structured tool calls required. "
                                "Switch to a stronger / non-abliterated model and retry."
                            )
                            return RunResult(
                                False, msg,
                                kind="invalid_action",
                                suggested_model=suggested,
                            )
                        await asyncio.sleep(0.5)
                        continue
                    except Exception as error:
                        # Non-validation failure talking to the model (e.g. Ollama
                        # is down, network/timeout, malformed upstream response).
                        # This is NOT an invalid-action case, so don't mis-prompt a
                        # model swap — report it plainly.
                        if retry == 2:
                            conn = (
                                _is_conn_error(error)
                                or "Timeout" in type(error).__name__
                                or "HTTP" in type(error).__name__
                            )
                            if conn:
                                return RunResult(False, f"model service unreachable: {_err_text(error)}")
                            self.memory.add(step, "error", {"message": str(error)})
                            return RunResult(False, f"model error: {_err_text(error)}")
                        await asyncio.sleep(0.5)
                        continue

                self.memory.add(step, "action", action.model_dump())
                try:
                    result = await self.tools.execute(action)
                except Exception as tool_error:
                    # One bad tool call must not kill the entire scan: log it
                    # as a failed step result so the run can keep going.
                    self.memory.add(step, "error",
                                    {"tool": action.tool, "message": _err_text(tool_error)})
                    self.memory.add(step, "result",
                                    {"ok": False, "output": f"Tool execution failed: {_err_text(tool_error)}",
                                     "metadata": {}})
                    # If the target keeps refusing connections, stop instead of
                    # burning steps re-trying the same unreachable host.
                    if _is_conn_error(tool_error):
                        consecutive_conn_errors += 1
                        if consecutive_conn_errors >= 3:
                            return RunResult(False, f"target unreachable: {_err_text(tool_error)}")
                    else:
                        consecutive_conn_errors = 0
                    await asyncio.sleep(0)
                    continue
                self.memory.add(
                    step,
                    "result",
                    {"ok": result.ok, "output": result.output, "metadata": result.metadata},
                )
                # A step that actually ran (even if it returned ok=False with a
                # non-connection error) breaks a run of connection failures.
                consecutive_conn_errors = 0

                if "flag" in result.metadata:
                    self._record_vulns(step)
                    return RunResult(True, f"flag found: {result.metadata['flag']}")
                if action.tool == "finish":
                    return RunResult(True, result.output)
                if action.tool == "generate_report":
                    self._record_vulns(step)
                await asyncio.sleep(0)
            # Auto-generate report at max steps
            if self.tools.vulnerabilities:
                # Without this the report view renders an empty table even though
                # the run message claims N findings — `collect_report()` only sees
                # vulnerabilities that were persisted as a "vulnerabilities" event.
                self._record_vulns(self.max_steps + 1)
                report_result = await self.tools._generate_report(None)
                self.memory.add(self.max_steps + 1, "report", {"report": report_result.output})
                return RunResult(True, f"scan complete. {len(self.tools.vulnerabilities)} vulnerabilities found.")
            return RunResult(False, f"max steps reached: {self.max_steps}")
        finally:
            self.memory.close()
            await self.tools.close()

    async def _run_playbook(self) -> RunResult:
        """Execute a scan skill deterministically."""
        pb = self.playbook
        note = f"Starting skill: {pb.name}"
        if getattr(pb, "prompt", ""):
            note += f" — {pb.prompt}"
        self.memory.add(0, "action", {"tool": "note", "message": note})
        for i, pstep in enumerate(pb.steps, 1):
            if i > self.max_steps:
                break
            try:
                # Build action from playbook step
                action_data: dict[str, Any] = {
                    "tool": pstep.tool,
                    "reason": pstep.reason or f"Playbook step {i}/{len(pb.steps)}",
                    "path": pstep.path,
                }
                if pstep.method != "GET":
                    action_data["method"] = pstep.method
                if pstep.param_name:
                    action_data["param_name"] = pstep.param_name
                if pstep.tool == "note" and not action_data.get("message"):
                    # Check if PlaybookStep has message attribute
                    msg = getattr(pstep, "message", None)
                    if msg:
                        action_data["message"] = msg
                action = Action.model_validate(action_data)
            except Exception as e:
                self.memory.add(i, "error", {"message": f"Invalid playbook step: {e}"})
                continue

            self.memory.add(i, "action", action.model_dump())
            try:
                result = await self.tools.execute(action)
            except Exception as e:
                # Network timeouts, connection errors, or bugs in a single tool
                # must NOT abort the whole scan. Record the failure, mark the
                # step as a failed result, and let the playbook continue.
                self.memory.add(i, "error", {"tool": action.tool, "message": _err_text(e)})
                self.memory.add(i, "result",
                                {"ok": False, "output": f"Tool execution failed: {_err_text(e)}", "metadata": {}})
                continue
            self.memory.add(i, "result", {"ok": result.ok, "output": result.output, "metadata": result.metadata})

            if "flag" in result.metadata:
                self._record_vulns(i)
                return RunResult(True, f"flag found: {result.metadata['flag']}")

        # Auto-report at end
        if self.tools.vulnerabilities:
            self._record_vulns(len(pb.steps) + 1)
            report = await self.tools._generate_report(None)  # type: ignore[arg-type]
            self.memory.add(len(pb.steps) + 1, "report", {"report": report.output})
            return RunResult(True, f"Playbook '{pb.name}' complete. {len(self.tools.vulnerabilities)} vulnerabilities found.")
        return RunResult(True, f"Playbook '{pb.name}' complete. No vulnerabilities found.")

    def _record_vulns(self, step: int) -> None:
        if self.tools.vulnerabilities:
            vuln_data = [
                {
                    "id": v.id,
                    "title": v.title,
                    "severity": v.severity,
                    "endpoint": v.endpoint,
                    "evidence": v.evidence[:200],
                    "recommendation": v.recommendation[:200],
                }
                for v in self.tools.vulnerabilities
            ]
            self.memory.add(step, "vulnerabilities", {"vulns": vuln_data})

    _SCAN_EXCLUDED_TOOLS = {
        "project_file_search", "project_file_read", "project_file_patch",
        "project_file_write", "host_folder_read", "tool_output_read",
    }

    def _build_prompt(self, step: int) -> str:
        raw_events = self.memory.recent(limit=12)
        cutoff = max(0, len(raw_events) - 4)
        events = []
        for idx, event in enumerate(raw_events):
            payload = event.payload
            if idx < cutoff and isinstance(payload, dict) and isinstance(payload.get("output"), str) and len(payload["output"]) > 600:
                payload = {**payload, "output": payload["output"][:500] + " ...[truncated]"}
            elif isinstance(payload, dict) and isinstance(payload.get("output"), str) and len(payload["output"]) > 2400:
                payload = {**payload, "output": payload["output"][:2200] + " ...[truncated]"}
            events.append({"step": event.step, "kind": event.kind, "payload": payload})

        vuln_summary = ""
        if self.tools.vulnerabilities:
            sev_count: dict[str, int] = {}
            for v in self.tools.vulnerabilities:
                sev_count[v.severity] = sev_count.get(v.severity, 0) + 1
            vuln_summary = f"\nVulnerabilities found so far: {sev_count} (Total: {len(self.tools.vulnerabilities)})\n"

        # Static prefix first (SYSTEM_PROMPT + Target + Available tools) so Ollama/cloud KV caches stay warm across steps.
        return (
            f"{SYSTEM_PROMPT}\n"
            f"Target: {self.target}\n"
            f"Available tools:\n{self._format_tool_descriptions()}\n\n"
            f"Step: {step} of {self.max_steps}\n"
            f"Recent events:\n{json.dumps(events, ensure_ascii=False)}\n"
            f"{vuln_summary}"
            "Choose the next single action."
        )

    def _format_tool_descriptions(self) -> str:
        if self._cached_tool_desc is not None:
            return self._cached_tool_desc
        lines = []
        index = 0
        for tool in self.tools.descriptions():
            name = tool.get("tool", "unknown")
            if name in self._SCAN_EXCLUDED_TOOLS:
                continue
            index += 1
            description = tool.get("description", "")
            args = json.dumps(tool.get("args", {}), ensure_ascii=False, sort_keys=True)
            lines.append(f"{index}. {name}: {description} Args: {args}")
        self._cached_tool_desc = "\n".join(lines)
        return self._cached_tool_desc

"""Terminal adapters used by the tool registry."""
from __future__ import annotations

class TerminalTools:
    # ---- Terminal (persistent shell session) ----

    @property
    def terminal(self):
        """Conversation terminal session, shared with its web terminal panel."""
        from ccode.terminal import get_terminal
        return get_terminal(self.terminal_session_id)

    async def _terminal_run(self, action: Action) -> ToolResult:
        from ccode.tools import ToolResult
        command = (action.command or "").strip()
        if not command:
            return ToolResult(ok=False, output="No command supplied. Set the 'command' argument.")
        timeout = max(5, min(int(action.timeout or 120), 900))
        res = await self.terminal.run(command, timeout=timeout, source="agent")
        meta = {"status": res.get("status"), "cwd": res.get("cwd"),
                "exit_code": res.get("exit_code"), "duration_ms": res.get("duration_ms"),
                "log_id": res.get("log_id"), "archive_limited": res.get("archive_limited", False)}
        if res.get("approval_id"):
            meta["approval_id"] = res["approval_id"]
        header = f"$ {command}\n"
        if res.get("status") == "ok" or res.get("status") == "error":
            tail = f"\n[exit {res.get('exit_code')} · {res.get('duration_ms')}ms · cwd {res.get('cwd')}]"
        else:
            tail = ""
        return ToolResult(ok=bool(res.get("ok")), output=header + str(res.get("output", "")) + tail,
                          metadata=meta)

    async def _terminal_start(self, action: Action) -> ToolResult:
        from ccode.tools import ToolResult
        command = (action.command or "").strip()
        if not command:
            return ToolResult(ok=False, output="No command supplied. Set the 'command' argument.")
        res = await self.terminal.start_job(command, source="agent")
        out = str(res.get("output", ""))
        meta = {k: v for k, v in res.items() if k != "output"}
        if getattr(action, "daemon", False):
            meta["daemon"] = True
            if res.get("ok") and "daemon" not in out.lower():
                out += "\n[daemon=true: background process stays alive while you run other tools such as browser_open or tests; read logs with terminal_logs or stop with terminal_stop.]"
        return ToolResult(ok=bool(res.get("ok")), output=out, metadata=meta)

    def _terminal_logs(self, action: Action) -> ToolResult:
        from ccode.tools import ToolResult
        job_id = (action.job_id or action.message or "").strip()
        if not job_id:
            return ToolResult(ok=False, output="No job_id supplied.")
        tail = max(10, min(int(action.timeout or 120), 400))
        res = self.terminal.job_logs(job_id, tail=tail)
        return ToolResult(ok=bool(res.get("ok")), output=str(res.get("output", "")),
                          metadata=res.get("job", {}))

    async def _terminal_stop(self, action: Action) -> ToolResult:
        from ccode.tools import ToolResult
        job_id = (action.job_id or action.message or "").strip()
        if not job_id:
            return ToolResult(ok=False, output="No job_id supplied.")
        res = await self.terminal.stop_job(job_id, action.signal or "TERM")
        return ToolResult(ok=bool(res.get("ok")), output=str(res.get("output", "")),
                          metadata=res.get("job", {}))

    def _terminal_list(self, action: Action) -> ToolResult:
        from ccode.tools import ToolResult
        state = self.terminal.state()
        lines = [f"cwd    : {state['cwd']}", f"policy : {state['policy']}", ""]
        if state["pending"]:
            lines.append("pending approvals:")
            for p in state["pending"]:
                lines.append(f"  #{p['id']} {p['command']}  ({p['note']})")
            lines.append("")
        if state["jobs"]:
            lines.append("background jobs:")
            for j in state["jobs"]:
                lines.append(f"  {j['id']} [{j['status']}] pid {j['pid']} · {j['uptime_s']}s · {j['command']}")
            lines.append("")
        lines.append("recent commands:")
        for e in self.terminal.history[-12:]:
            lines.append(f"  #{e.id} [{e.status}] exit={e.exit_code} · {e.command[:100]}")
        if len(lines) <= 3:
            lines.append("  (none yet)")
        return ToolResult(ok=True, output="\n".join(lines),
                          metadata={"policy": state["policy"], "cwd": state["cwd"]})

    def _terminal_tools(self, action: Action) -> ToolResult:
        from ccode.tools import ToolResult
        res = self.terminal.inventory()
        return ToolResult(ok=True, output=str(res.get("output", "")), metadata=res.get("metadata", {}))

    async def _host_control(self, action: Action) -> ToolResult:
        from ccode.tools import ToolResult
        return await self._terminal_run(action)

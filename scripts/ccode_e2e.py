#!/usr/bin/env python3
"""CCode end-to-end regression against local target + local Ollama.

Prereqs (started by the caller):
  lab/target.py            -> http://127.0.0.1:8080
  python -m ccode.web   -> http://127.0.0.1:8765
  ollama serve             -> http://127.0.0.1:11434
"""

import asyncio
import json
import sys
import time

import httpx

BASE = "http://127.0.0.1:8765"
TARGET = "http://127.0.0.1:8080"

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("[PASS] " if ok else "[FAIL] ") + name + ((" :: " + detail) if detail else ""), flush=True)


async def main() -> int:
    async with httpx.AsyncClient(timeout=30.0) as client:
        # 1. static + metadata endpoints
        r = await client.get(BASE + "/")
        check("GET / (index)", r.status_code == 200 and "<!doctype html>" in r.text.lower(),
              f"http={r.status_code} bytes={len(r.text)}")

        for path, key in (("/api/models", "models"), ("/api/providers", None),
                          ("/api/playbooks", None), ("/api/files", None)):
            try:
                r = await client.get(BASE + path)
                body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                ok = r.status_code == 200 and (key is None or isinstance(body.get(key), list))
                check(f"GET {path}", ok, f"http={r.status_code} {json.dumps(body, ensure_ascii=False)[:160]}")
            except Exception as exc:  # noqa: BLE001
                check(f"GET {path}", False, repr(exc))

        # pick whatever model ollama actually has
        models = (await client.get(BASE + "/api/models")).json().get("models", [])
        model = (models[0].get("name") if isinstance(models[0], dict) else models[0]) if models else "qwen2.5:7b"
        print(f"  -> using model: {model}", flush=True)

        # 2. quick scan (single tool, no LLM)
        for tool, expect in (("fingerprint", lambda b: b["ok"] and b["metadata"].get("server")),
                             ("headers_analyze", lambda b: b["ok"] and "MISSING" in b["output"])):
            try:
                r = await client.post(BASE + "/api/scan", json={"target": TARGET, "tool": tool})
                body = r.json()
                ok = r.status_code == 200 and expect(body)
                check(f"POST /api/scan ({tool})", ok,
                      f"http={r.status_code} vulns={len(body.get('vulns', []))} meta={json.dumps(body.get('metadata', {}), ensure_ascii=False)[:160]}")
            except Exception as exc:  # noqa: BLE001
                check(f"POST /api/scan ({tool})", False, repr(exc))

        # 3. full agent run: SSE stream + poll fallback + terminal state
        payload = {
            "target": TARGET,
            "model": model,
            "provider": "ollama",
            "ollama_url": "http://127.0.0.1:11434",
            "max_steps": 6,
            "allow_private_networks": True,
        }
        r = await client.post(BASE + "/api/runs", json=payload)
        created = r.json()
        run_id = created.get("id", "")
        check("POST /api/runs", r.status_code == 200 and bool(run_id), f"http={r.status_code} id={run_id}")

        sse_events: list[dict] = []
        done_payload: dict = {}
        stream_error = ""

        async def consume_stream() -> None:
            nonlocal done_payload, stream_error
            try:
                async with client.stream("GET", f"{BASE}/api/runs/{run_id}/stream", timeout=None) as resp:
                    kind = None
                    data_lines: list[str] = []
                    async for line in resp.aiter_lines():
                        if line.startswith("event: "):
                            kind = line[7:]
                        elif line.startswith("data: "):
                            data_lines.append(line[6:])
                        elif line == "" and kind:
                            raw = "\n".join(data_lines)
                            data_lines = []
                            try:
                                parsed = json.loads(raw)
                            except json.JSONDecodeError:
                                parsed = {"raw": raw}
                            if kind == "done":
                                done_payload = parsed
                                return
                            sse_events.append({"kind": kind, "data": parsed})
                            kind = None
            except Exception as exc:  # noqa: BLE001
                stream_error = repr(exc)

        stream_task = asyncio.create_task(consume_stream())

        deadline = time.time() + 420
        polled: dict = {}
        while time.time() < deadline:
            polled = (await client.get(f"{BASE}/api/runs/{run_id}")).json()
            if polled.get("status") != "running":
                break
            await asyncio.sleep(1.0)

        try:
            await asyncio.wait_for(stream_task, timeout=20)
        except asyncio.TimeoutError:
            stream_task.cancel()

        status = polled.get("status")
        check("run reaches terminal status", status in ("completed", "failed", "cancelled"),
              f"status={status} msg={polled.get('message', '')[:160]} kind={polled.get('kind')} suggested={polled.get('suggested_model')}")
        check("run produced events", len(polled.get("events", [])) > 0,
              f"events={len(polled.get('events', []))} kinds={sorted({e.get('kind') for e in polled.get('events', [])})}")
        check("SSE stream delivered events", len(sse_events) > 0 and not stream_error,
              f"sse_events={len(sse_events)} kinds={sorted({e['kind'] for e in sse_events})} err={stream_error}")
        check("SSE done payload matches run state",
              bool(done_payload) and done_payload.get("status") in ("completed", "failed", "cancelled"),
              json.dumps(done_payload, ensure_ascii=False)[:220])
        check("kind/suggested_model surfaced on run state",
              (polled.get("kind") is None and status in ("completed", "failed"))
              or isinstance(polled.get("kind"), str),
              f"kind={polled.get('kind')} suggested_model={polled.get('suggested_model')}")

        # 4. report + exports
        rep = (await client.get(f"{BASE}/api/runs/{run_id}/report")).json()
        matched = rep.get("total", 0) == len(rep.get("vulns", [])) and (
            rep.get("total", 0) > 0 or polled.get("status") != "completed"
            or "No vulnerabilities" in polled.get("message", ""))
        check("GET /api/runs/{id}/report", isinstance(rep.get("vulns"), list) and "report" in rep and matched,
              f"total={rep.get('total')} severity={json.dumps(rep.get('severity_count', {}), ensure_ascii=False)} run_msg={polled.get('message', '')[:80]}")

        for path, ctype in ((f"/api/runs/{run_id}/export/json", "application/json"),
                            (f"/api/runs/{run_id}/export/md", None)):
            r = await client.get(BASE + path)
            ok = r.status_code == 200 and len(r.content) > 0
            check(f"GET {path}", ok, f"http={r.status_code} bytes={len(r.content)} ctype={r.headers.get('content-type')}")

        # 5. history list contains the run
        listed = (await client.get(BASE + "/api/runs")).json().get("runs", [])
        check("GET /api/runs lists run", any(item.get("id") == run_id for item in listed),
              f"count={len(listed)}")

        # 6. cancel path
        r = await client.post(BASE + "/api/runs", json={**payload, "max_steps": 30})
        cancel_id = r.json().get("id", "")
        await asyncio.sleep(1.5)
        r = await client.post(f"{BASE}/api/runs/{cancel_id}/cancel")
        await asyncio.sleep(1.5)
        state = (await client.get(f"{BASE}/api/runs/{cancel_id}")).json()
        check("POST /api/runs/{id}/cancel", state.get("status") in ("cancelled", "completed", "failed"),
              f"http={r.status_code} status={state.get('status')} msg={state.get('message', '')[:120]}")

        # 7. bad model -> run must fail gracefully (no crash), never hang
        try:
            r = await client.post(BASE + "/api/runs", json={**payload, "model": "definitely-not-installed:0b", "max_steps": 2})
            bad_id = r.json().get("id", "")
            bad_deadline = time.time() + 120
            bad: dict = {}
            while time.time() < bad_deadline:
                bad = (await client.get(f"{BASE}/api/runs/{bad_id}")).json()
                if bad.get("status") != "running":
                    break
                await asyncio.sleep(1.0)
            ok = bad.get("status") in ("failed", "completed") and bool(bad.get("message"))
            check("unknown model -> graceful failure", ok,
                  f"status={bad.get('status')} msg={bad.get('message', '')[:200]}")
        except Exception as exc:  # noqa: BLE001
            check("unknown model -> graceful failure", False, repr(exc))

        # 8. delete single run + clear all
        r = await client.delete(f"{BASE}/api/runs/{run_id}")
        check("DELETE /api/runs/{id}", r.status_code == 200, f"http={r.status_code}")
        for fixture_id in (cancel_id, bad_id if "bad_id" in locals() else ""):
            if fixture_id:
                await client.delete(f"{BASE}/api/runs/{fixture_id}")

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print("\n" + "=" * 60)
    print(f"SUMMARY: {passed}/{total} passed")
    for name, ok, detail in results:
        if not ok:
            print(f"  FAIL {name} :: {detail}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

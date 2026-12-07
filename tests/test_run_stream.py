"""Smoke test for the SSE run stream and incremental event reads."""

from __future__ import annotations

import importlib
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402

web = importlib.import_module("ccode.web")
memory_module = importlib.import_module("ccode.memory")

RUN_ID = "streamtest01"


def _prepare_run() -> Path:
    memory_path = web.RUN_DIR / f"{RUN_ID}.sqlite3"
    web.RUN_DIR.mkdir(exist_ok=True)
    if memory_path.exists():
        memory_path.unlink()
    web.runs[RUN_ID] = web.RunState(
        id=RUN_ID, memory_path=memory_path, status="running",
        target="http://127.0.0.1/", created_at="2026-01-01T00:00:00",
    )
    return memory_path


def _feed(memory_path: Path) -> None:
    time.sleep(0.6)
    memory = memory_module.Memory(str(memory_path))
    memory.add(1, "action", {"tool": "fingerprint", "reason": "identify stack"})
    memory.close()
    time.sleep(0.6)
    memory = memory_module.Memory(str(memory_path))
    memory.add(1, "result", {"tool": "fingerprint", "output": "nginx"})
    memory.close()
    time.sleep(0.6)
    web.runs[RUN_ID].status = "completed"
    web.runs[RUN_ID].message = "done"


def test_stream_pushes_events_then_closes() -> None:
    TestClient = pytest.importorskip("fastapi.testclient").TestClient
    memory_path = _prepare_run()
    threading.Thread(target=_feed, args=(memory_path,), daemon=True).start()

    lines: list[str] = []
    saw_done = False
    with TestClient(web.app) as client:
        with client.stream("GET", f"/api/runs/{RUN_ID}/stream") as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            for line in response.iter_lines():
                if not line or line.startswith(":"):
                    continue
                lines.append(line)
                if "event: done" in line:
                    saw_done = True
                    continue
                if saw_done or len(lines) > 40:
                    break

    text = "\n".join(lines)
    assert "event: action" in text
    assert "fingerprint" in text
    assert "event: result" in text
    assert "event: done" in text
    assert '"status": "completed"' in text


def test_events_can_be_read_incrementally() -> None:
    memory_path = _prepare_run()
    memory = memory_module.Memory(str(memory_path))
    memory.add(1, "action", {"tool": "xss_test", "reason": "probe"})
    memory.add(2, "result", {"tool": "xss_test", "output": "clean"})
    memory.close()

    assert len(web.read_events(memory_path)) == 2
    assert len(web.read_events(memory_path, since_id=1)) == 1
    assert web.read_events(memory_path, since_id=2) == []

"""Run with PYTHONPATH=src. Measures local task latency, never OS input.

Cold samples start a new interpreter. Warm ones reuse the loop and interpreter.
Both use deterministic, isolated fixture windows, not the installed GUI.
"""
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import time

START = time.perf_counter()


def run_batch(count):
    import asyncio
    import tempfile

    from ccode.computer_use import ComputerUseController
    from ccode.computer_use.agent_loop import DesktopRun
    from cu_light_fixture import CID, FakeDesktopAdapter, request

    async def bench():
        results = []
        with tempfile.TemporaryDirectory() as path:
            adapter = FakeDesktopAdapter()
            adapter.windows[0].app = "Google Chrome" if sys.platform == "darwin" else "chrome.exe"
            adapter.launch_app = lambda _: adapter.windows[0]
            ctrl = ComputerUseController(base_dir=Path(path), adapter=adapter)
            for i in range(count):
                stamps = []
                started = time.perf_counter() if i else START
                task = DesktopRun(ctrl, request("打开 Chrome 截图"), lambda *_: stamps.append(time.perf_counter()))
                await task.run("preview")
                assert task.status == "completed" and not adapter.click_calls
                results.append({"first_status": (stamps[0] - started) * 1000,
                                "preview": (time.perf_counter() - started) * 1000})
                ctrl.stop(CID)
        return results

    return asyncio.run(bench())


def run_benchmark(samples: int = 30) -> dict:
    cold = [json.loads(subprocess.check_output([sys.executable, __file__, "--child"])) for _ in range(samples)]
    warm = run_batch(samples + 1)[1:]
    summary: dict = {}
    for label, rows in (("cold", cold), ("warm", warm)):
        summary[label] = {}
        for metric in rows[0]:
            values = sorted(row[metric] for row in rows)
            summary[label][metric] = {
                "n": len(rows),
                "median_ms": round(statistics.median(values), 2),
                "p95_ms": round(values[math.ceil(.95 * len(values)) - 1], 2),
            }
    return summary


if __name__ == "__main__":
    if "--child" in sys.argv:
        print(json.dumps(run_batch(1)[0]))
    else:
        summary = run_benchmark(30)
        if "--json" in sys.argv:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            for label in ("cold", "warm"):
                for metric, stats in summary[label].items():
                    print(label, metric, "n", stats["n"], "median_ms", stats["median_ms"],
                          "p95_ms", stats["p95_ms"])

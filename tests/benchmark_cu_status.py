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
    from test_computer_agent_loop import CID, request
    from test_computer_use_v013 import FakeDesktopAdapter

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


if __name__ == "__main__":
    if "--child" in sys.argv:
        print(json.dumps(run_batch(1)[0]))
    else:
        cold = [json.loads(subprocess.check_output([sys.executable, __file__, "--child"])) for _ in range(30)]
        warm = run_batch(31)[1:]
        for label, rows in (("cold", cold), ("warm", warm)):
            for metric in rows[0]:
                values = sorted(row[metric] for row in rows)
                print(label, metric, "n", len(rows), "median_ms", round(statistics.median(values), 2),
                      "p95_ms", round(values[math.ceil(.95 * len(values)) - 1], 2))

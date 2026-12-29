#!/usr/bin/env python3
"""MC-18: Standalone ccode Remote Desktop Node Worker (Docker+Xvfb / Windows Sandbox / macOS VM).

Run inside each isolated desktop container or VM:
    python scripts/ccode_remote_node.py --host 0.0.0.0 --port 9333 --token <secret>

Then register the node URL + token via ccode's `/api/computer/remote-nodes` API to run
10+ truly isolated parallel cursor workers with zero OS focus contention.
"""
from __future__ import annotations

import argparse
import base64
import hmac
import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException

from ccode.computer_use.adapter import SystemDesktopAdapter, UIControl, WindowInfo


def create_remote_node_app(*, adapter: Any | None = None, token: str = "") -> FastAPI:
    desktop = adapter or SystemDesktopAdapter()
    expected_token = (token or os.environ.get("CCODE_REMOTE_NODE_TOKEN") or "").strip()
    app = FastAPI(title="ccode Remote Desktop Node", version="1.0.0")
    capture_dir = Path(tempfile.mkdtemp(prefix="ccode-remote-cap-"))

    def _require_auth(authorization: str = Header(default="")) -> None:
        if not expected_token:
            return
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied, expected_token):
            raise HTTPException(401, "Invalid node bearer token")

    @app.get("/v1/health", dependencies=[Depends(_require_auth)])
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "capabilities": desktop.platform_capabilities(),
            "permissions": desktop.system_permissions(),
        }

    @app.get("/v1/displays", dependencies=[Depends(_require_auth)])
    def displays() -> dict[str, Any]:
        return {"displays": [d.to_dict() for d in desktop.list_displays()]}

    @app.get("/v1/windows", dependencies=[Depends(_require_auth)])
    def windows(q: str = "") -> dict[str, Any]:
        return {"windows": [w.to_dict() for w in desktop.list_windows(q)]}

    @app.post("/v1/focus", dependencies=[Depends(_require_auth)])
    def focus(body: dict[str, Any]) -> dict[str, Any]:
        return {"ok": bool(desktop.focus_window(int(body.get("hwnd") or 0)))}

    @app.post("/v1/capture", dependencies=[Depends(_require_auth)])
    def capture(body: dict[str, Any]) -> dict[str, Any]:
        hwnd = int(body.get("hwnd") or 0)
        try:
            path = desktop.capture_window(hwnd, capture_dir)
            raw = path.read_bytes()
            path.unlink(missing_ok=True)
            return {"ok": True, "png_base64": base64.b64encode(raw).decode("ascii")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @app.get("/v1/controls", dependencies=[Depends(_require_auth)])
    def controls(hwnd: int = 0) -> dict[str, Any]:
        return {"controls": [c.to_dict() for c in desktop.inspect_controls(int(hwnd))]}

    @app.post("/v1/point-in-window", dependencies=[Depends(_require_auth)])
    def point_in_window(body: dict[str, Any]) -> dict[str, Any]:
        hwnd = int(body.get("hwnd") or 0)
        x = float(body.get("x") or 0)
        y = float(body.get("y") or 0)
        fn = getattr(desktop, "point_in_window", None)
        if fn is not None:
            return {"ok": bool(fn(hwnd, x, y))}
        win = next((w for w in desktop.list_windows() if w.hwnd == hwnd), None)
        if win is None or win.minimized or not win.active:
            return {"ok": False}
        return {"ok": bool(win.x <= x <= win.x + win.width and win.y <= y <= win.y + win.height)}

    @app.post("/v1/action", dependencies=[Depends(_require_auth)])
    def action(body: dict[str, Any]) -> dict[str, Any]:
        kind = str(body.get("kind") or "")
        if kind == "click":
            ok = desktop.click(
                float(body.get("x") or 0),
                float(body.get("y") or 0),
                button=str(body.get("button") or "left"),
                double=bool(body.get("double")),
            )
            return {"ok": bool(ok)}
        if kind == "type_text":
            return {"ok": bool(desktop.type_text(str(body.get("text") or "")))}
        if kind == "scroll":
            return {"ok": bool(desktop.scroll(float(body.get("x") or 0), float(body.get("y") or 0), int(body.get("delta_y") or 0)))}
        if kind == "drag_drop":
            return {
                "ok": bool(
                    desktop.drag_drop(
                        float(body.get("src_x") or 0),
                        float(body.get("src_y") or 0),
                        float(body.get("dst_x") or 0),
                        float(body.get("dst_y") or 0),
                    )
                )
            }
        if kind == "invoke_control":
            fn = getattr(desktop, "invoke_control", None)
            if fn is None:
                return {"ok": False}
            win = WindowInfo(hwnd=int(body.get("hwnd") or 0), pid=int(body.get("pid") or 0), app="", title="")
            ctrl = UIControl(
                control_id=str(body.get("control_id") or ""),
                role=str(body.get("role") or ""),
                name="",
                x=float(body.get("x") or 0),
                y=float(body.get("y") or 0),
                native_handle=int(body.get("native_handle") or 0),
            )
            return {"ok": bool(fn(win, ctrl))}
        if kind == "scroll_control":
            fn = getattr(desktop, "scroll_control", None)
            if fn is None:
                return {"ok": False}
            win = WindowInfo(hwnd=int(body.get("hwnd") or 0), pid=0, app="", title="")
            ctrl = UIControl(control_id="", role="", name="", x=float(body.get("x") or 0), y=float(body.get("y") or 0))
            return {"ok": bool(fn(win, ctrl, int(body.get("delta_y") or 0)))}
        raise HTTPException(400, f"Unknown action kind: {kind}")

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="ccode Remote Desktop Node Worker")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9333)
    parser.add_argument("--token", default="")
    args = parser.parse_args()

    import uvicorn

    app = create_remote_node_app(token=args.token)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()

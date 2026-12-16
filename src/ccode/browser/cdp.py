"""Lightweight async Chrome DevTools Protocol (CDP) WebSocket client."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import websockets


class CdpError(RuntimeError):
    """Raised when a CDP command returns a protocol error or disconnects."""


EventHandler = Callable[[dict[str, Any]], Awaitable[None] | None]


class CdpSession:
    """Multiplexed JSON-RPC session over a Chromium CDP WebSocket endpoint."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self._ws: Any = None
        self._reader_task: asyncio.Task[None] | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._listeners: dict[str, list[EventHandler]] = {}
        self._closed = False

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._closed

    async def connect(self, timeout: float = 10.0) -> None:
        self._closed = False
        self._ws = await asyncio.wait_for(
            websockets.connect(
                self.ws_url,
                max_size=32 * 1024 * 1024,
                ping_interval=20,
                ping_timeout=20,
                proxy=None,
            ),
            timeout=timeout,
        )
        self._reader_task = asyncio.create_task(self._read_loop())

    def on(self, method: str, handler: EventHandler) -> None:
        self._listeners.setdefault(method, []).append(handler)

    def off(self, method: str, handler: EventHandler) -> None:
        handlers = self._listeners.get(method)
        if not handlers:
            return
        try:
            handlers.remove(handler)
        except ValueError:
            pass

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        if not self.connected:
            raise CdpError("Browser CDP session is not connected")
        self._next_id += 1
        req_id = self._next_id
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut
        payload: dict[str, Any] = {"id": req_id, "method": method}
        if params:
            payload["params"] = params
        try:
            await self._ws.send(json.dumps(payload, ensure_ascii=False))
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(req_id, None)
            raise CdpError(f"CDP timeout calling {method}") from exc
        except Exception as exc:
            self._pending.pop(req_id, None)
            if isinstance(exc, CdpError):
                raise
            raise CdpError(f"CDP send error calling {method}: {exc}") from exc

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                if not isinstance(raw, (str, bytes)):
                    continue
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if "id" in msg:
                    req_id = int(msg["id"])
                    fut = self._pending.pop(req_id, None)
                    if fut is not None and not fut.done():
                        if "error" in msg:
                            err = msg["error"]
                            detail = err.get("message", str(err)) if isinstance(err, dict) else str(err)
                            fut.set_exception(CdpError(detail))
                        else:
                            fut.set_result(msg.get("result") or {})
                elif "method" in msg:
                    method = str(msg["method"])
                    params = msg.get("params") or {}
                    for handler in list(self._listeners.get(method, ())):
                        try:
                            res = handler(params)
                            if asyncio.iscoroutine(res):
                                asyncio.create_task(res)
                        except Exception:
                            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        finally:
            self._closed = True
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(CdpError("Browser CDP connection closed"))
            self._pending.clear()

    async def close(self) -> None:
        self._closed = True
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except BaseException:
                pass
            self._reader_task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(CdpError("Browser CDP session closed"))
        self._pending.clear()

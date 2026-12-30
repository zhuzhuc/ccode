"""Per-request desktop profile. Existing installations retain the default directory."""
from __future__ import annotations

from contextvars import ContextVar

profile = ContextVar("desktop_profile", default="1")


def directory(name):
    slot = profile.get()
    return name if slot == "1" else f"{name}-{slot}"


class ProfileMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        value = dict(scope.get("headers", [])).get(b"x-ccode-profile", b"1")
        if value not in {b"1", b"2", b"3"}:
            from starlette.responses import JSONResponse
            return await JSONResponse({"detail":"无效的账号位置"}, status_code=400)(scope, receive, send)
        token = profile.set(value.decode("ascii"))
        try:
            await self.app(scope, receive, send)
        finally:
            profile.reset(token)

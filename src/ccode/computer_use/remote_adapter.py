"""MC-18: RemoteDesktopAdapter & RemoteNodeRegistry for true-parallel VM / Docker+Xvfb / Sandbox clusters.

Allows ccode's ComputerWorkerPool to drive isolated desktop environments over a clean,
authenticated HTTP/JSON protocol (`/v1/*`), eliminating single-OS focus conflicts when
running 10+ concurrent workers or self-drawn / full-screen apps.
"""
from __future__ import annotations

import base64
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .adapter import AppInfo, DisplayInfo, OCRBlock, UIControl, WindowInfo


def _validate_node_url(raw_url: str) -> str:
    url = (raw_url or "").strip().rstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("远程节点地址必须为合法的 http:// 或 https:// URL。")
    return url


def _mask_token(tok: str) -> str:
    clean = (tok or "").strip()
    if not clean:
        return ""
    if len(clean) <= 6:
        return "••••"
    return f"{clean[:2]}••••{clean[-4:]}"


class RemoteDesktopAdapter:
    """DesktopAdapter client talking to an isolated `ccode_remote_node.py` worker over HTTP/JSON."""

    def __init__(
        self,
        *,
        node_id: str,
        base_url: str,
        token: str = "",
        timeout: float = 8.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.node_id = node_id
        self.base_url = _validate_node_url(base_url)
        self._token = (token or "").strip()
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        self._client = httpx.Client(
            base_url=self.base_url,
            headers=headers,
            timeout=max(1.0, float(timeout)),
            transport=transport,
        )

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = self._client.get(path, params=params)
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def _post(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = self._client.post(path, json=payload or {})
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def health(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        data = self._get("/v1/health")
        data["rtt_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        return data

    def platform_capabilities(self) -> dict[str, Any]:
        try:
            data = self._get("/v1/health")
            caps = dict(data.get("capabilities") or {})
            caps["remote_node_id"] = self.node_id
            caps["remote_url"] = self.base_url
            return caps
        except Exception as exc:
            return {"platform": "remote", "remote_node_id": self.node_id, "error": str(exc)}

    def system_permissions(self) -> dict[str, Any]:
        try:
            data = self._get("/v1/health")
            perms = dict(data.get("permissions") or {})
            perms.setdefault("platform", "remote")
            perms.setdefault("all_granted", bool(data.get("ok")))
            perms["remote_node_id"] = self.node_id
            return perms
        except Exception as exc:
            return {"platform": "remote", "all_granted": False, "error": str(exc)}

    def list_displays(self) -> list[DisplayInfo]:
        try:
            rows = self._get("/v1/displays").get("displays") or []
            if rows:
                return [DisplayInfo(**r) for r in rows]
        except Exception:
            pass
        return [DisplayInfo("remote-0", "Remote Display", 0.0, 0.0, 1280.0, 800.0, 1.0, True)]

    def list_apps(self) -> list[AppInfo]:
        seen: dict[int, AppInfo] = {}
        for w in self.list_windows():
            if w.pid not in seen:
                seen[w.pid] = AppInfo(name=w.app, pid=w.pid, active=w.active)
        return list(seen.values())

    def list_windows(self, query: str = "") -> list[WindowInfo]:
        try:
            rows = self._get("/v1/windows", params={"q": query} if query else None).get("windows") or []
            return [WindowInfo(**r) for r in rows]
        except Exception:
            return []

    def focus_window(self, hwnd: int) -> bool:
        try:
            return bool(self._post("/v1/focus", {"hwnd": int(hwnd)}).get("ok"))
        except Exception:
            return False

    def capture_window(self, hwnd: int, dest_dir: Path) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        res = self._post("/v1/capture", {"hwnd": int(hwnd)})
        b64 = str(res.get("png_base64") or "")
        if not res.get("ok") or not b64:
            raise RuntimeError(str(res.get("error") or "远程桌面节点截图失败。"))
        raw = base64.b64decode(b64)
        out = (dest_dir / f"remote_{self.node_id}_{uuid.uuid4().hex[:8]}.png").resolve()
        out.write_bytes(raw)
        return out

    def inspect_controls(self, hwnd: int) -> list[UIControl]:
        try:
            rows = self._get("/v1/controls", params={"hwnd": int(hwnd)}).get("controls") or []
            return [UIControl(**r) for r in rows]
        except Exception:
            return []

    def point_in_window(self, hwnd: int, x: float, y: float) -> bool:
        try:
            return bool(self._post("/v1/point-in-window", {"hwnd": int(hwnd), "x": float(x), "y": float(y)}).get("ok"))
        except Exception:
            return False

    def ocr_image(self, image_path: Path) -> list[OCRBlock]:
        return []

    def invoke_control(self, win: WindowInfo, ctrl: UIControl) -> bool:
        if ctrl.sensitive or not ctrl.enabled or not ctrl.visible:
            return False
        try:
            return bool(
                self._post(
                    "/v1/action",
                    {
                        "kind": "invoke_control",
                        "hwnd": win.hwnd,
                        "pid": win.pid,
                        "control_id": ctrl.control_id,
                        "x": ctrl.center()[0],
                        "y": ctrl.center()[1],
                        "role": ctrl.role,
                        "native_handle": ctrl.native_handle,
                    },
                ).get("ok")
            )
        except Exception:
            return False

    def scroll_control(self, win: WindowInfo, ctrl: UIControl | None, delta_y: int) -> bool:
        cx, cy = ctrl.center() if ctrl is not None else (win.x + win.width / 2.0, win.y + win.height / 2.0)
        try:
            return bool(
                self._post(
                    "/v1/action",
                    {"kind": "scroll_control", "hwnd": win.hwnd, "x": cx, "y": cy, "delta_y": int(delta_y)},
                ).get("ok")
            )
        except Exception:
            return False

    def click(self, x: float, y: float, *, button: str = "left", double: bool = False) -> bool:
        try:
            return bool(
                self._post(
                    "/v1/action",
                    {"kind": "click", "x": float(x), "y": float(y), "button": button, "double": bool(double)},
                ).get("ok")
            )
        except Exception:
            return False

    def type_text(self, text: str) -> bool:
        try:
            return bool(self._post("/v1/action", {"kind": "type_text", "text": str(text)}).get("ok"))
        except Exception:
            return False

    def scroll(self, x: float, y: float, delta_y: int) -> bool:
        try:
            return bool(
                self._post("/v1/action", {"kind": "scroll", "x": float(x), "y": float(y), "delta_y": int(delta_y)}).get("ok")
            )
        except Exception:
            return False

    def drag_drop(self, src_x: float, src_y: float, dst_x: float, dst_y: float) -> bool:
        try:
            return bool(
                self._post(
                    "/v1/action",
                    {
                        "kind": "drag_drop",
                        "src_x": float(src_x),
                        "src_y": float(src_y),
                        "dst_x": float(dst_x),
                        "dst_y": float(dst_y),
                    },
                ).get("ok")
            )
        except Exception:
            return False


@dataclass
class RemoteNodeEntry:
    node_id: str
    name: str
    base_url: str
    platform: str = "docker-xvfb"
    token: str = ""
    created_at: float = field(default_factory=time.time)
    healthy: bool = False
    last_rtt_ms: float = 0.0
    last_error: str = ""
    capabilities: dict[str, Any] = field(default_factory=dict)

    def public_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "name": self.name,
            "base_url": self.base_url,
            "platform": self.platform,
            "token_masked": _mask_token(self.token),
            "created_at": self.created_at,
            "healthy": self.healthy,
            "last_rtt_ms": self.last_rtt_ms,
            "last_error": self.last_error,
            "capabilities": dict(self.capabilities),
        }


class RemoteNodeRegistry:
    """Thread-safe registry for isolated remote desktop nodes (Docker+Xvfb / VM / Windows Sandbox)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._nodes: dict[str, RemoteNodeEntry] = {}
        self._transports: dict[str, httpx.BaseTransport] = {}

    def register(
        self,
        *,
        name: str,
        base_url: str,
        token: str = "",
        platform: str = "docker-xvfb",
        node_id: str = "",
        transport: httpx.BaseTransport | None = None,
    ) -> dict[str, Any]:
        url = _validate_node_url(base_url)
        nid = (node_id or "").strip() or f"node-{uuid.uuid4().hex[:8]}"
        entry = RemoteNodeEntry(
            node_id=nid,
            name=(name or nid).strip()[:48],
            base_url=url,
            platform=(platform or "docker-xvfb").strip()[:32],
            token=(token or "").strip(),
        )
        with self._lock:
            self._nodes[nid] = entry
            if transport is not None:
                self._transports[nid] = transport
            else:
                self._transports.pop(nid, None)
        return entry.public_dict()

    def remove(self, node_id: str) -> bool:
        with self._lock:
            self._transports.pop(node_id, None)
            return self._nodes.pop(node_id, None) is not None

    def list_nodes(self) -> list[dict[str, Any]]:
        with self._lock:
            return [e.public_dict() for e in self._nodes.values()]

    def adapter_for(self, node_id: str) -> RemoteDesktopAdapter:
        with self._lock:
            entry = self._nodes.get(node_id)
            transport = self._transports.get(node_id)
        if entry is None:
            raise KeyError(f"未找到远程桌面节点：{node_id}")
        return RemoteDesktopAdapter(
            node_id=entry.node_id,
            base_url=entry.base_url,
            token=entry.token,
            transport=transport,
        )

    def probe(self, node_id: str) -> dict[str, Any]:
        adapter = self.adapter_for(node_id)
        try:
            data = adapter.health()
            with self._lock:
                entry = self._nodes[node_id]
                entry.healthy = bool(data.get("ok"))
                entry.last_rtt_ms = float(data.get("rtt_ms") or 0.0)
                entry.last_error = ""
                entry.capabilities = dict(data.get("capabilities") or {})
                return entry.public_dict()
        except Exception as exc:
            with self._lock:
                entry = self._nodes[node_id]
                entry.healthy = False
                entry.last_error = str(exc)[:240]
                return entry.public_dict()
        finally:
            adapter.close()


_GLOBAL_NODE_REGISTRY: RemoteNodeRegistry | None = None
_REGISTRY_LOCK = threading.Lock()


def get_remote_node_registry() -> RemoteNodeRegistry:
    global _GLOBAL_NODE_REGISTRY
    with _REGISTRY_LOCK:
        if _GLOBAL_NODE_REGISTRY is None:
            _GLOBAL_NODE_REGISTRY = RemoteNodeRegistry()
        return _GLOBAL_NODE_REGISTRY

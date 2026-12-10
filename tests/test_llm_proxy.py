"""Loopback traffic must never be routed through a system proxy.

A desktop proxy client (Clash/Surge/…) exports HTTP(S)_PROXY for the whole
login session. httpx honours it by default, so `127.0.0.1:11434` left the
machine and came back as "502 Bad Gateway" — Ollama and the local lab looked
unreachable while both were perfectly healthy.
"""
from __future__ import annotations

import asyncio
import os

from ccode.llm import is_loopback_url, make_client
from ccode.tools import ToolRegistry
from ccode.scope import Scope


def test_is_loopback_url_detects_local_hosts():
    assert is_loopback_url("http://127.0.0.1:11434")
    assert is_loopback_url("http://127.0.0.1:8080/api")
    assert is_loopback_url("http://127.5.6.7:9000")
    assert is_loopback_url("http://localhost:11434")
    assert is_loopback_url("http://[::1]:11434")
    assert is_loopback_url("http://0.0.0.0:8000")


def test_is_loopback_url_rejects_remote_and_lookalikes():
    assert not is_loopback_url("https://api.openai.com/v1")
    assert not is_loopback_url("http://127.0.0.1.evil.example.com/")
    assert not is_loopback_url("http://192.168.1.50:8080")
    assert not is_loopback_url("")
    assert not is_loopback_url(None)


def test_make_client_disables_env_proxy_for_loopback():
    async def check():
        async with make_client("http://127.0.0.1:11434") as client:
            assert client.trust_env is False
        async with make_client("https://api.openai.com/v1") as client:
            assert client.trust_env is True
    asyncio.run(check())


def test_scanner_client_bypasses_proxy_for_local_target(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:7897")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7897")

    async def check():
        local = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None))
        try:
            assert local.client.trust_env is False
        finally:
            await local.client.aclose()
        remote = ToolRegistry(target="http://192.168.1.50:8080", scope=Scope.from_file(None))
        try:
            assert remote.client.trust_env is True
        finally:
            await remote.client.aclose()
    asyncio.run(check())


def test_explicit_proxy_wins_over_loopback_bypass():
    """A user-configured Burp/ZAP proxy must still be honoured."""
    async def check():
        reg = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None),
                           proxy_url="http://127.0.0.1:8081")
        try:
            assert reg.client.trust_env is True  # explicit proxy argument is used
        finally:
            await reg.client.aclose()
    asyncio.run(check())


def test_server_startup_adds_loopback_to_no_proxy(monkeypatch):
    import importlib
    import ccode.web as webmod

    monkeypatch.setenv("NO_PROXY", "example.com")
    if os.name != "nt":
        monkeypatch.delenv("no_proxy", raising=False)
    importlib.reload(webmod)
    parts = [p.strip() for p in os.environ["NO_PROXY"].split(",")]
    assert "example.com" in parts
    assert "127.0.0.1" in parts and "localhost" in parts and "::1" in parts

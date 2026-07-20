from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


class ScopeError(ValueError):
    pass


@dataclass(frozen=True)
class Scope:
    allowed_hosts: frozenset[str]

    @classmethod
    def from_file(cls, path: str | None) -> "Scope":
        hosts: set[str] = {"localhost", "127.0.0.1", "::1"}
        if path:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                entry = line.strip()
                if entry and not entry.startswith("#"):
                    hosts.add(entry.lower())
        return cls(frozenset(hosts))

    def assert_url_allowed(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise ScopeError(f"unsupported URL scheme: {parsed.scheme}")
        if not parsed.hostname:
            raise ScopeError("URL must include a hostname")
        if not self.is_host_allowed(parsed.hostname):
            raise ScopeError(f"target is outside authorized scope: {parsed.hostname}")

    def is_host_allowed(self, host: str) -> bool:
        normalized = host.lower().rstrip(".")
        if normalized in self.allowed_hosts:
            return True
        try:
            address = ipaddress.ip_address(normalized)
            return address.is_loopback or address.is_private
        except ValueError:
            pass
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(normalized, None)}
        except socket.gaierror:
            return False
        for value in addresses:
            try:
                address = ipaddress.ip_address(value)
            except ValueError:
                continue
            if address.is_loopback or address.is_private:
                return True
        return False


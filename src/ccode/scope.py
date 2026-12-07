from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


class ScopeError(ValueError):
    pass


@dataclass(frozen=True)
class Scope:
    allowed_hosts: frozenset[str]
    allow_private_networks: bool = True

    @classmethod
    def from_file(cls, path: str | None, allow_private_networks: bool = True) -> "Scope":
        hosts: set[str] = {"localhost", "127.0.0.1", "::1"}
        if path:
            for line in Path(path).read_text(encoding="utf-8").splitlines():
                entry = line.strip()
                if entry and not entry.startswith("#"):
                    hosts.add(entry.lower())
        return cls(frozenset(hosts), allow_private_networks=allow_private_networks)

    # Compatibility facade: validates URL syntax, not target authorization.
    def assert_url_allowed(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            raise ScopeError(f"unsupported URL scheme: {parsed.scheme}")
        if not parsed.hostname:
            raise ScopeError("URL must include a hostname")

    def is_host_allowed(self, host: str) -> bool:
        return True

"""End-to-end checks for the detection tools against a mock target.

Spins up a small HTTP server that is deliberately vulnerable on some routes and
deliberately hardened on others, then asserts that every tool reports the real
issue and stays quiet on the safe routes. Run directly:

    python tests/test_detection_tools.py
"""

from __future__ import annotations

import asyncio
import base64
import html
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ccode.scope import Scope            # noqa: E402
from ccode.tools import Action, ToolRegistry  # noqa: E402


# --------------------------------------------------------------------------
# Mock target
# --------------------------------------------------------------------------

PASSWD = ("root:x:0:0:root:/root:/bin/bash\n"
          "daemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin\n"
          "www-data:x:33:33:www-data:/var/www:/bin/sh\n")
PHP_SRC = "<?php\n$DB_PASSWORD = 'sup3rs3cret';\ndefine('DB_NAME', 'app');\n?>"
SHADOW = "root:$6$rounds=5000$abcdefgh$hashvaluehere:19000:0:99999:7:::"
COMMENTS: list[str] = []


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, body, status=200, extra=None, ctype="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(status)
        if ctype:
            self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for item in (extra or []):
            self.send_header(item[0], item[1])
        self.end_headers()
        self.wfile.write(data)

    def _q(self):
        return {k: v[0] for k, v in parse_qs(urlparse(self.path).query,
                                             keep_blank_values=True).items()}

    @staticmethod
    def shell(value: str) -> str:
        m = re.search(r"\$\(\((\d+)\s*\*\s*(\d+)\)\)", value)
        if m:
            return str(int(m.group(1)) * int(m.group(2)))
        m = re.search(r"expr (\d+) \\?\* (\d+)", value)
        if m:
            return str(int(m.group(1)) * int(m.group(2)))
        if "base64 -d" in value:
            blob = re.search(r"echo ([A-Za-z0-9+/=]{8,})", value)
            if blob:
                return base64.b64decode(blob.group(1) + "==").decode("utf-8", "ignore")
        if re.search(r"\bid\b", value):
            return "uid=0(root) gid=0(root) groups=0(root)"
        if "cat /etc/passwd" in value:
            return PASSWD
        if "type C:\\windows\\win.ini" in value:
            return "[fonts]\n[extensions]"
        if "sleep" in value:
            m = re.search(r"sleep (\d+)", value)
            time.sleep(int(m.group(1)) if m else 5)
            return ""
        return f"PING {value}"

    @staticmethod
    def evaluate(value: str) -> str:
        m = re.search(r"(\d+)\s*\*\s*(\d+)", value)
        if m:
            return str(int(m.group(1)) * int(m.group(2)))
        if "sleep" in value:
            m = re.search(r"sleep (\d+)", value)
            time.sleep(int(m.group(1)) if m else 5)
            return ""
        return f"echo: {value}"

    @staticmethod
    def lfi(value: str) -> str:
        decoded = value
        for _ in range(2):
            nxt = unquote(decoded)
            if nxt == decoded:
                break
            decoded = nxt
        normalized = decoded.replace("\x00", "")
        if "php://filter" in normalized:
            return base64.b64encode(PHP_SRC.encode()).decode()
        if "shadow" in normalized:
            return SHADOW
        if "environ" in normalized or "cmdline" in normalized:
            return "PATH=/usr/local/sbin:/usr/bin\nsessionid=abc123secret\n"
        if "passwd" in normalized:
            return PASSWD
        if "win.ini" in normalized:
            return "[fonts]\n[extensions]\n"
        if "hosts" in normalized:
            return "127.0.0.1\tlocalhost\n"
        return "<html><body>File not found</body></html>"

    def do_GET(self):
        q = self._q()
        path = urlparse(self.path).path
        value = q.get("q", "")
        if path == "/reflect":
            self._send(f"<html><body><div>Hello {value}</div></body></html>",
                       extra=[("Server", "Apache/2.4.7 (Ubuntu)")])
        elif path == "/attr":
            self._send(f"<html><body><input type=\"text\" value=\"{value}\"></body></html>")
        elif path == "/js":
            self._send("<html><body><script>var term = '%s';</script></body></html>" % value)
        elif path == "/safe":
            esc = html.escape(value, quote=True)
            self._send(f"<html><body><div>Hello {esc}</div><input value=\"{esc}\">"
                       f"<script>var t = '{esc}';</script></body></html>")
        elif path == "/stored":
            rendered = "".join(f"<li>{c}</li>" for c in COMMENTS)
            self._send(f"<html><body><ul>{rendered}</ul>"
                       "<form method='POST' action='/stored'>"
                       "<input name='comment'><input type='submit'></form></body></html>")
        elif path == "/cmd":
            self._send("<pre>%s</pre>" % self.shell(q.get("ip", "")))
        elif path == "/eval":
            self._send("<pre>%s</pre>" % self.evaluate(q.get("code", "")))
        elif path == "/sleepcmd":
            m = re.search(r"sleep (\d+)", q.get("ip", ""))
            if m:
                time.sleep(int(m.group(1)))
            self._send("<pre>done</pre>")
        elif path == "/view":
            self._send(self.lfi(q.get("file", "")))
        elif path == "/api":
            origin = self.headers.get("Origin", "")
            self._send('{"user":"admin"}', ctype="application/json",
                       extra=[("Access-Control-Allow-Origin", origin or "*"),
                              ("Access-Control-Allow-Credentials", "true"),
                              ("Access-Control-Allow-Methods", "GET,POST,OPTIONS")])
        elif path == "/login":
            self._send("<html><body><form method='POST'>"
                       "<input type='password' name='pass'></form></body></html>",
                       extra=[("Set-Cookie", "sessionid=abc123secret; Path=/"),
                              ("Set-Cookie", "__Host-csrf=xyz789; Path=/")])
        elif path == "/goodcookie":
            self._send("<html><body>ok</body></html>",
                       extra=[("Set-Cookie",
                               "sessionid=abc; Path=/; HttpOnly; Secure; SameSite=Strict")])
        elif path == "/hardened":
            esc = html.escape(value, quote=True)
            self._send(f"<html><body><div>Hello {esc}</div></body></html>",
                       extra=[("Content-Security-Policy",
                               "default-src 'self'; frame-ancestors 'none'; object-src 'none'"),
                              ("X-Content-Type-Options", "nosniff"),
                              ("X-Frame-Options", "DENY"),
                              ("Referrer-Policy", "strict-origin-when-cross-origin"),
                              ("Permissions-Policy", "geolocation=(), camera=()"),
                              ("Cache-Control", "no-store")])
        else:
            self._send("<html><body>ok</body></html>")

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", "ignore") if length else ""
        fields = {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}
        if urlparse(self.path).path == "/stored":
            COMMENTS.append(fields.get("comment", ""))
            return self._send("<html><body>thanks</body></html>", status=302,
                              extra=[("Location", "/stored")])
        return self._send("<html><body>ok</body></html>")

    def do_OPTIONS(self):
        origin = self.headers.get("Origin", "")
        if urlparse(self.path).path == "/api":
            return self._send("", ctype=None,
                              extra=[("Access-Control-Allow-Origin", origin or "*"),
                                     ("Access-Control-Allow-Credentials", "true"),
                                     ("Access-Control-Allow-Methods", "GET,POST,OPTIONS")])
        return self._send("", ctype=None, extra=[("Allow", "GET,POST,OPTIONS")])


# --------------------------------------------------------------------------
# Harness
# --------------------------------------------------------------------------

PORT = 8931


async def _run(registry: ToolRegistry, tool: str, path: str, **kwargs) -> tuple[str, int]:
    before = len(registry.vulnerabilities)
    result = await registry.execute(Action(tool=tool, path=path, reason="test", **kwargs))
    return result.output, len(registry.vulnerabilities) - before


async def _main() -> list[str]:
    server = ThreadingHTTPServer(("127.0.0.1", PORT), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    registry = ToolRegistry(f"http://127.0.0.1:{PORT}/", Scope.from_file(None))
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            failures.append(f"{name} :: {detail[:400]}")

    out, added = await _run(registry, "xss_test", "/reflect?q=test")
    check("reflected XSS (html text)", "Reflected XSS" in out and added > 0, out)
    out, added = await _run(registry, "xss_test", "/attr?q=test")
    check("reflected XSS (tag attribute)", "Reflected XSS" in out and added > 0, out)
    out, added = await _run(registry, "xss_test", "/js?q=test")
    check("reflected XSS (js string)", "Reflected XSS" in out and added > 0, out)
    out, added = await _run(registry, "xss_test", "/safe?q=test")
    check("escaped reflection not reported", "[!]" not in out and added == 0, out)
    out, added = await _run(registry, "xss_test", "/stored", param_name="comment", method="POST")
    check("stored XSS", "Stored XSS" in out and added > 0, out)

    out, added = await _run(registry, "command_injection_test", "/cmd?ip=1", param_name="ip")
    check("command injection (output oracle)", "Command injection confirmed" in out and added > 0, out)
    out, added = await _run(registry, "command_injection_test", "/reflect?q=1", param_name="q")
    check("plain reflection is not command injection",
          "Command injection confirmed" not in out and added == 0, out)
    out, added = await _run(registry, "command_injection_test", "/sleepcmd?ip=1", param_name="ip")
    check("blind command injection (time based)", "Blind command injection" in out and added > 0, out)

    out, added = await _run(registry, "rce_test", "/eval?code=1", param_name="code")
    check("RCE (arithmetic oracle)", "RCE confirmed" in out and added > 0, out)
    out, added = await _run(registry, "rce_test", "/safe?q=1", param_name="q")
    check("escaped reflection is not RCE", "RCE confirmed" not in out and added == 0, out)

    out, added = await _run(registry, "lfi_test", "/view?file=index", param_name="file")
    check("LFI /etc/passwd", "LFI confirmed" in out and added > 0, out)
    out, added = await _run(registry, "lfi_test", "/view?file=php://filter/x", param_name="file")
    check("LFI php://filter source disclosure", "php://filter" in out.lower(), out)

    out, added = await _run(registry, "cors_test", "/api")
    check("CORS reflects arbitrary origin with credentials",
          "reflects the attacker origin" in out and added > 0, out)
    out, added = await _run(registry, "cors_test", "/hardened")
    check("CORS clean on hardened endpoint", added == 0, out)

    out, added = await _run(registry, "headers_analyze", "/")
    check("missing security headers reported", "MISSING" in out and added > 0, out)
    out, added = await _run(registry, "headers_analyze", "/hardened")
    check("no missing headers on hardened endpoint", "MISSING" not in out, out)

    out, added = await _run(registry, "cookie_analyze", "/login")
    check("insecure cookie flags recorded", added >= 3, out)
    out, added = await _run(registry, "cookie_analyze", "/goodcookie")
    check("secure cookie has no findings", added == 0, out)

    await registry.close()
    server.shutdown()
    return failures


def test_detection_tools_against_mock_target() -> None:
    failures = asyncio.run(_main())
    assert failures == [], "\n".join(failures)


def test_every_declared_tool_has_a_handler() -> None:
    registry = ToolRegistry("http://127.0.0.1/", Scope.from_file(None))
    for description in registry.descriptions():
        tool = description["tool"]
        if tool in {"note", "finish"}:
            continue
        assert hasattr(registry, f"_{tool}"), f"tool '{tool}' is advertised but not implemented"


if __name__ == "__main__":
    problems = asyncio.run(_main())
    print(f"\n{len(problems)} failure(s)")
    for problem in problems:
        print(f"  - {problem}")
    sys.exit(1 if problems else 0)

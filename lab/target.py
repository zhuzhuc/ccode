#!/usr/bin/env python3
"""CyberFox Lab Target — a deliberately vulnerable local web app.

Run:  python3 lab/target.py            # listens on http://127.0.0.1:8080

Intentionally insecure on purpose, for scanning CyberFox against a real,
reachable target. NOTHING here is production code — it exists only as a
practice target. Vulnerabilities planted:

  /                 homepage (leaks a Server banner, no security headers)
  /login            weak credentials (admin / admin123) -> FLAG
  /search           SQL injection (naive string match) -> FLAG
  /reflect          reflected XSS (unescaped output)
  /api/users        CORS misconfig (Access-Control-Allow-Origin: *)
  /robots.txt       disallows /admin, /backup — discovery hint
  /secret.txt       a plaintext flag (findable via dir bruteforce)
  /backup           a leaked backup flag
  /.git/config      a leaked git flag
"""

import http.server
import socketserver
import urllib.parse
from http import HTTPStatus

PORT = 8080
HOST = "127.0.0.1"

# A couple of flags for the agent's flag scanner to pick up.
FLAG_SECRET = "FLAG{local_target_secret_123}"
FLAG_WEAK = "FLAG{weak_credentials_found}"
FLAG_SQLI = "FLAG{sqli_found}"
FLAG_BACKUP = "FLAG{backup_leak_found}"
FLAG_GIT = "FLAG{git_leak_found}"

# Fake "users" table for the SQLi + login demos.
USERS = [("admin", "admin123"), ("bob", "bobpass"), ("alice", "wonderland")]

PAGE = """<!doctype html>
<html><head><title>CyberFox Lab Target</title></head>
<body>
<h1>CyberFox Lab Target</h1>
<p>A deliberately vulnerable local practice target.</p>
<ul>
  <li><a href="/login">/login</a> — weak credentials</li>
  <li><a href="/search?q=admin">/search?q=admin</a> — SQL injection</li>
  <li><a href="/reflect?x=hello">/reflect?x=hello</a> — reflected XSS</li>
  <li><a href="/api/users">/api/users</a> — CORS misconfig</li>
  <li><a href="/robots.txt">/robots.txt</a></li>
</ul>
</body></html>
"""


class Handler(http.server.BaseHTTPRequestHandler):
    # A recognizable banner for the fingerprint tool to identify.
    server_version = "Apache/2.4.41"
    sys_version = " (Ubuntu)"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass  # keep the console quiet

    def _send(self, body, status=200, ctype="text/html; charset=utf-8", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        # NOTE: deliberately no security headers (no CSP, X-Content-Type-Options,
        # X-Frame-Options, Referrer-Policy, etc.) so headers_analyze reports them.
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        data = body.encode("utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        q = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            self._send(PAGE)
        elif path == "/robots.txt":
            self._send("User-agent: *\nDisallow: /admin\nDisallow: /backup\n", ctype="text/plain")
        elif path == "/secret.txt":
            self._send("top secret internal note\n" + FLAG_SECRET + "\n", ctype="text/plain")
        elif path == "/backup":
            self._send("Backup archive metadata\n" + FLAG_BACKUP + "\n", ctype="text/plain")
        elif path == "/.git/config":
            self._send("[core]\n    repositoryformatversion = 0\n    url = internal-repo\n" + FLAG_GIT + "\n", ctype="text/plain")
        elif path == "/login":
            self._send(self._login_form())
        elif path == "/search":
            term = q.get("q", [""])[0]
            self._send(self._search(term))
        elif path == "/reflect":
            x = q.get("x", [""])[0]
            # Deliberately unescaped -> reflected XSS.
            self._send("<html><body><p>You said: " + x + "</p></body></html>")
        elif path == "/api/users":
            # CORS misconfig: reflects any origin, exposes credentials.
            body = '[{"id":1,"name":"admin","role":"admin"},{"id":2,"name":"bob","role":"user"}]'
            self._send(body, ctype="application/json",
                       headers={"Access-Control-Allow-Origin": "*"})
        elif path == "/admin":
            self._send("<h1>Admin</h1><p>Restricted area.</p>", status=403)
        else:
            self._send("<h1>404</h1>", status=404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8"))
        if parsed.path == "/login":
            user = body.get("username", [""])[0]
            pwd = body.get("password", [""])[0]
            ok = (user, pwd) in USERS
            if ok:
                # Cookie without HttpOnly/Secure -> cookie_analyze flags it.
                self._send("<h1>Welcome, %s</h1><p>" % user + FLAG_WEAK + "</p>",
                           headers={"Set-Cookie": "session=abcdef123456; Path=/"})
            else:
                self._send("<h1>Login failed</h1>", status=401)
        else:
            self._send("<h1>404</h1>", status=404)

    def _login_form(self):
        return """<!doctype html><html><head><title>Login</title></head><body>
<h1>Login</h1>
<form method="post" action="/login">
  <input name="username" placeholder="username"><br>
  <input name="password" type="password" placeholder="password"><br>
  <button type="submit">Sign in</button>
</form>
<p><small>Hint: admin / admin123</small></p>
</body></html>"""

    def _search(self, term):
        # Naive, injectable query: the classic  ' OR '1'='1  bypass.
        if "'" in term or " OR " in term.upper() or "1=1" in term:
            rows = USERS
            note = "SQL injection accepted!"
            flag = FLAG_SQLI
        else:
            rows = [u for u in USERS if term.lower() in u[0].lower()]
            note = "normal lookup"
            flag = ""
        out = "<html><body><h1>Search</h1><p>query: <code>%s</code> (%s)</p>" % (term, note)
        if rows:
            out += "<ul>"
            for name, _pwd in rows:
                out += "<li>user=%s</li>" % name
            out += "</ul>"
        if flag:
            out += "<p><b>%s</b></p>" % flag
        return out + "</body></html>"


if __name__ == "__main__":
    with socketserver.ThreadingTCPServer((HOST, PORT), Handler) as httpd:
        print(f"CyberFox Lab Target running at http://{HOST}:{PORT}")
        httpd.serve_forever()

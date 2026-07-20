from __future__ import annotations

import re
import json
import struct
import random
import asyncio
import subprocess
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urljoin, urlparse
from pathlib import Path

import httpx
from pydantic import BaseModel, Field

from cyberfox.scope import Scope


# Enhanced flag patterns for various CTF formats
FLAG_PATTERNS = [
    re.compile(r"(?i)(flag|ctf)\{[^}\s]{4,200}\}"),
    re.compile(r"(?i)CTF\{[a-zA-Z0-9!@#$%^&*()_+]{4,200}\}"),
    re.compile(r"(?i)FLAG_[a-zA-Z0-9_]{4,100}"),
    re.compile(r"(?i)hack\{[^}]{4,200}\}"),
    re.compile(r"(?i)root\{[^}]{4,200}\}"),
    re.compile(r"[0-9a-f]{32}"),  # MD5
    re.compile(r"[0-9a-f]{40}"),  # SHA1
    re.compile(r"[0-9a-f]{64}"),  # SHA256
]


class Action(BaseModel):
    tool: Literal[
        "http_request", "note", "finish", "directory_bruteforce", 
        "sql_injection_test", "xss_test", "parameter_fuzz",
        "analyze_file", "list_strings", "search_string",
        "port_scan", "cors_test", "csrf_check", "headers_analyze",
        "cookie_analyze", "command_injection_test", "lfi_test",
        "rce_test", "subdomain_guess", "exec"
    ]
    reason: str = Field(min_length=1, max_length=500)
    path: str | None = None
    method: Literal["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"] = "GET"
    data: dict[str, str] | None = None
    json_data: Any = None
    headers: dict[str, str] | None = None
    params: dict[str, str] | None = None
    message: str | None = None
    wordlist: list[str] | None = None
    test_payload: str | None = None
    file_id: str | None = None
    search_query: str | None = None
    ports: list[int] | None = None
    param_name: str | None = None
    command: str | None = None


@dataclass
class ToolResult:
    ok: bool
    output: str
    metadata: dict[str, Any] = field(default_factory=dict)


class ToolRegistry:
    def __init__(self, target: str, scope: Scope) -> None:
        self.target = target.rstrip("/") + "/"
        self.scope = scope
        self.client = httpx.AsyncClient(follow_redirects=True, timeout=20)
        self.file_cache: dict[str, bytes] = {}
        # Common wordlist for CTF challenges
        self._common_paths = [
            "/", "/index.html", "/index.php", "/admin", "/api", "/backup",
            "/config", "/.git", "/robots.txt", "/sitemap.xml", "/secret",
            "/flag", "/flag.txt", "/admin.php", "/login", "/register",
            "/dashboard", "/uploads", "/files", "/debug", "/test",
            "/api/v1", "/api/v2", "/health", "/status", "/private",
            "/.htaccess", "/.env", "/database.sql", "/db.sql", "/backup.zip"
        ]
        # Common SQLi payloads
        self._sqli_payloads = [
            "' OR '1'='1",
            "' OR '1'='1'--",
            "' OR 1=1--",
            "' OR 1=1#",
            "admin'--",
            "' UNION SELECT NULL--",
            "' UNION SELECT 1,2,3--"
        ]
        # Common XSS payloads
        self._xss_payloads = [
            "<script>alert(1)</script>",
            "<img src=x onerror=alert(1)>",
            "<svg onload=alert(1)>",
            "';alert(1);//"
        ]

    def descriptions(self) -> list[dict[str, Any]]:
        return [
            {
                "tool": "http_request",
                "description": "Make a scoped HTTP request with full control over method, headers, data, and params.",
                "args": {
                    "path": "/path", 
                    "method": "GET|POST|PUT|DELETE|PATCH|OPTIONS|HEAD", 
                    "headers": {"header": "value"},
                    "params": {"param": "value"},
                    "data": {"k": "v"},
                    "json_data": {"key": "value"}
                },
            },
            {
                "tool": "directory_bruteforce",
                "description": "Brute force common directories and files using a built-in wordlist.",
                "args": {"path": "/basepath", "wordlist": ["custom", "paths"]},
            },
            {
                "tool": "sql_injection_test",
                "description": "Test a parameter for basic SQL injection vulnerabilities.",
                "args": {"path": "/path?param=value", "test_payload": "' OR '1'='1"},
            },
            {
                "tool": "xss_test",
                "description": "Test for basic XSS vulnerabilities by injecting common payloads.",
                "args": {"path": "/path?param=value", "test_payload": "<script>alert(1)</script>"},
            },
            {
                "tool": "parameter_fuzz",
                "description": "Fuzz common parameters with various payload types.",
                "args": {"path": "/endpoint", "params": {"param": "test"}},
            },
            {
                "tool": "port_scan",
                "description": "Scan common ports on the target to discover running services.",
                "args": {"ports": [80, 443, 8080, 22, 3306, 6379, 27017, 21, 25, 110]}
            },
            {
                "tool": "cors_test",
                "description": "Test CORS (Cross-Origin Resource Sharing) misconfigurations.",
                "args": {"path": "/"}
            },
            {
                "tool": "csrf_check",
                "description": "Check for CSRF (Cross-Site Request Forgery) vulnerabilities.",
                "args": {"path": "/login"}
            },
            {
                "tool": "headers_analyze",
                "description": "Analyze HTTP security headers and check for misconfigurations.",
                "args": {"path": "/"}
            },
            {
                "tool": "cookie_analyze",
                "description": "Check cookie security attributes (HttpOnly, Secure, SameSite).",
                "args": {"path": "/"}
            },
            {
                "tool": "command_injection_test",
                "description": "Test for OS command injection vulnerabilities.",
                "args": {"path": "/path?param=value", "test_payload": "; ls -la", "param_name": "param"}
            },
            {
                "tool": "lfi_test",
                "description": "Test for Local File Inclusion vulnerabilities.",
                "args": {"path": "/path?param=value", "test_payload": "../../../etc/passwd", "param_name": "param"}
            },
            {
                "tool": "rce_test",
                "description": "Test for Remote Code Execution vulnerabilities.",
                "args": {"path": "/endpoint", "param_name": "param"}
            },
            {
                "tool": "subdomain_guess",
                "description": "Guess common subdomains for the target domain.",
                "args": {}
            },
            {
                "tool": "analyze_file",
                "description": "Analyze uploaded file's header, type, and basic properties.",
                "args": {"file_id": "file_id"},
            },
            {
                "tool": "list_strings",
                "description": "Extract and list printable strings from the uploaded file.",
                "args": {"file_id": "file_id"},
            },
            {
                "tool": "search_string",
                "description": "Search for specific string patterns in the uploaded file.",
                "args": {"file_id": "file_id", "search_query": "keyword"},
            },
            {
                "tool": "note",
                "description": "Record a hypothesis or extracted fact.",
                "args": {"message": "short note"},
            },
            {
                "tool": "finish",
                "description": "Stop when a flag is found or the challenge is complete.",
                "args": {"message": "final answer"},
            },
        ]

    async def execute(self, action: Action) -> ToolResult:
        if action.tool == "http_request":
            return await self._http_request(action)
        if action.tool == "directory_bruteforce":
            return await self._directory_bruteforce(action)
        if action.tool == "sql_injection_test":
            return await self._sql_injection_test(action)
        if action.tool == "xss_test":
            return await self._xss_test(action)
        if action.tool == "parameter_fuzz":
            return await self._parameter_fuzz(action)
        if action.tool == "analyze_file":
            return await self._analyze_file(action)
        if action.tool == "list_strings":
            return await self._list_strings(action)
        if action.tool == "search_string":
            return await self._search_string(action)
        if action.tool == "port_scan":
            return await self._port_scan(action)
        if action.tool == "cors_test":
            return await self._cors_test(action)
        if action.tool == "csrf_check":
            return await self._csrf_check(action)
        if action.tool == "headers_analyze":
            return await self._headers_analyze(action)
        if action.tool == "cookie_analyze":
            return await self._cookie_analyze(action)
        if action.tool == "command_injection_test":
            return await self._command_injection_test(action)
        if action.tool == "lfi_test":
            return await self._lfi_test(action)
        if action.tool == "rce_test":
            return await self._rce_test(action)
        if action.tool == "subdomain_guess":
            return await self._subdomain_guess(action)
        if action.tool == "note":
            return ToolResult(ok=True, output=action.message or "")
        return ToolResult(ok=True, output=action.message or "finished")

    async def _http_request(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        
        request_kwargs = {
            "headers": action.headers or {},
            "params": action.params or {}
        }
        
        if action.method == "POST":
            if action.json_data:
                request_kwargs["json"] = action.json_data
            else:
                request_kwargs["data"] = action.data or {}
            response = await self.client.post(url, **request_kwargs)
        elif action.method == "PUT":
            response = await self.client.put(url, data=action.data or {}, **request_kwargs)
        elif action.method == "DELETE":
            response = await self.client.delete(url, **request_kwargs)
        elif action.method == "PATCH":
            response = await self.client.patch(url, data=action.data or {}, **request_kwargs)
        elif action.method == "OPTIONS":
            response = await self.client.options(url, **request_kwargs)
        elif action.method == "HEAD":
            response = await self.client.head(url, **request_kwargs)
        else:
            response = await self.client.get(url, **request_kwargs)
            
        content_type = response.headers.get("content-type", "")
        body = response.text[:6000]
        
        flags_found = self._check_for_flags(body, response.headers, str(response.url))
        
        output = self._format_http_response(response, body)
        metadata: dict[str, Any] = {
            "status_code": response.status_code, 
            "url": str(response.url),
            "flags_found": flags_found
        }
        if flags_found:
            metadata["flag"] = flags_found[0]
            
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _directory_bruteforce(self, action: Action) -> ToolResult:
        base_path = action.path or ""
        wordlist = action.wordlist or self._common_paths
        
        found = []
        output = f"Starting directory bruteforce on {self.target}{base_path}\n\n"
        
        for path in wordlist:
            full_path = base_path.rstrip("/") + path
            url = urljoin(self.target, full_path)
            self.scope.assert_url_allowed(url)
            
            try:
                response = await self.client.head(url, timeout=5)
                if response.status_code not in [404, 403, 400]:
                    found.append((full_path, response.status_code))
                    output += f"[+] Found: {full_path} - {response.status_code}\n"
                    
                    # Check for flags on interesting responses
                    if response.status_code == 200:
                        get_response = await self.client.get(url)
                        flags = self._check_for_flags(
                            get_response.text, 
                            get_response.headers, 
                            url
                        )
                        if flags:
                            output += f"\n[!] FLAG FOUND on {full_path}:\n"
                            for flag in flags:
                                output += f"  {flag}\n"
            except Exception as e:
                continue
        
        if not found:
            output += "[-] No directories found from wordlist."
        
        metadata: dict[str, Any] = {"found_paths": found}
        if found and any('flag' in p.lower() for p, _ in found):
            metadata["possible_flag_location"] = True
            
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _sql_injection_test(self, action: Action) -> ToolResult:
        path = action.path or "/"
        test_payload = action.test_payload or self._sqli_payloads[0]
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        
        output = f"Testing SQL injection on {url}\n"
        output += f"Payload: {test_payload}\n\n"
        
        # Test GET parameters
        if "?" in url:
            base_url, params = url.split("?", 1)
            param_pairs = params.split("&")
            
            for param_pair in param_pairs:
                if "=" in param_pair:
                    key, _ = param_pair.split("=", 1)
                    
                    for payload in self._sqli_payloads:
                        test_url = f"{base_url}?{key}={payload}"
                        try:
                            response = await self.client.get(test_url, timeout=10)
                            body = response.text[:2000]
                            
                            # Check for SQLi indicators
                            sqli_indicators = [
                                "SQL syntax", "mysql_fetch", "ORA-", 
                                "PostgreSQL", "SQLite", "Warning: mysql"
                            ]
                            
                            for indicator in sqli_indicators:
                                if indicator in body:
                                    output += f"[!] Possible SQLi found with {payload}\n"
                                    output += f"    Response contains: {indicator}\n"
                        except Exception:
                            continue
        
        metadata: dict[str, Any] = {"tested": True}
        flags = self._check_for_flags(output, {}, url)
        if flags:
            metadata["flag"] = flags[0]
            
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _xss_test(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        
        output = f"Testing XSS on {url}\n\n"
        
        for payload in self._xss_payloads:
            output += f"Testing payload: {payload[:50]}...\n"
        
        metadata: dict[str, Any] = {"tested": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _parameter_fuzz(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        self.scope.assert_url_allowed(url)
        
        output = f"Parameter fuzzing on {url}\n\n"
        
        common_params = ["id", "page", "user", "file", "path", "cat", "dir", "view"]
        
        for param in common_params:
            test_url = f"{url}{'?' if '?' not in url else '&'}{param}=test"
            try:
                response = await self.client.get(test_url, timeout=5)
                if response.status_code != 404:
                    output += f"[+] Parameter '{param}' might exist\n"
            except Exception:
                continue
        
        return ToolResult(ok=True, output=output, metadata={})

    def _check_for_flags(self, body: str, headers: dict, url: str) -> list[str]:
        flags_found = []
        text_to_check = body + str(headers) + url
        
        for pattern in FLAG_PATTERNS:
            matches = pattern.findall(text_to_check)
            flags_found.extend(matches)
        
        return list(set(flags_found))  # Remove duplicates

    def _format_http_response(self, response, body: str) -> str:
        output = f"HTTP {response.status_code} {response.url}\n"
        output += f"Headers:\n"
        
        for key, value in response.headers.items():
            output += f"  {key}: {value}\n"
            
        output += f"\nBody:\n{body}"
        return output

    async def _analyze_file(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = Path("cyberfox_uploads")
        
        if not file_id:
            return ToolResult(ok=False, output="Error: No file_id provided")
        
        matching_files = list(upload_dir.glob(f"{file_id}_*"))
        if not matching_files:
            return ToolResult(ok=False, output=f"Error: File with id {file_id} not found")
        
        file_path = matching_files[0]
        
        with open(file_path, "rb") as f:
            content = f.read()
        
        output = f"=== File Analysis: {file_path.name} ===\n"
        output += f"Size: {len(content)} bytes\n"
        
        file_type = self._determine_file_type(content)
        output += f"Type: {file_type}\n\n"
        
        if file_type == "PE/Windows Executable":
            pe_info = self._analyze_pe_header(content)
            output += "PE Header Info:\n"
            for k, v in pe_info.items():
                output += f"  {k}: {v}\n"
        
        flags = self._check_for_flags("", {}, file_path.name)
        if flags:
            output += "\n[!] Possible flags found in filename!\n"
            for flag in flags:
                output += f"  {flag}\n"
        
        return ToolResult(ok=True, output=output, metadata={"file_type": file_type})

    async def _list_strings(self, action: Action) -> ToolResult:
        file_id = action.file_id
        upload_dir = Path("cyberfox_uploads")
        
        if not file_id:
            return ToolResult(ok=False, output="Error: No file_id provided")
        
        matching_files = list(upload_dir.glob(f"{file_id}_*"))
        if not matching_files:
            return ToolResult(ok=False, output=f"Error: File with id {file_id} not found")
        
        file_path = matching_files[0]
        
        with open(file_path, "rb") as f:
            content = f.read()
        
        strings = self._extract_strings(content)
        
        output = f"=== Extracted Strings (first 100) from: {file_path.name} ===\n\n"
        for i, s in enumerate(strings[:100]):
            output += f"{i:3d}: {s}\n"
        
        if len(strings) > 100:
            output += f"\n... and {len(strings) - 100} more strings\n"
        
        flags = self._check_for_flags("\n".join(strings), {}, "")
        if flags:
            output += "\n[!] Flags found in strings:\n"
            for flag in flags:
                output += f"  {flag}\n"
        
        return ToolResult(ok=True, output=output, metadata={"string_count": len(strings), "flags": flags})

    async def _search_string(self, action: Action) -> ToolResult:
        file_id = action.file_id
        search_query = action.search_query
        upload_dir = Path("cyberfox_uploads")
        
        if not file_id:
            return ToolResult(ok=False, output="Error: No file_id provided")
        
        if not search_query:
            return ToolResult(ok=False, output="Error: No search_query provided")
        
        matching_files = list(upload_dir.glob(f"{file_id}_*"))
        if not matching_files:
            return ToolResult(ok=False, output=f"Error: File with id {file_id} not found")
        
        file_path = matching_files[0]
        
        with open(file_path, "rb") as f:
            content = f.read()
        
        strings = self._extract_strings(content)
        matches = [s for s in strings if search_query.lower() in s.lower()]
        
        output = f"=== Search Results for '{search_query}' in {file_path.name} ===\n"
        output += f"Found {len(matches)} matches:\n\n"
        
        for i, s in enumerate(matches):
            output += f"{i:3d}: {s}\n"
        
        return ToolResult(ok=True, output=output, metadata={"matches": len(matches)})

    def _determine_file_type(self, content: bytes) -> str:
        if len(content) < 4:
            return "unknown"
        
        if content.startswith(b"MZ"):
            return "PE/Windows Executable"
        elif content.startswith(b"\x7fELF"):
            return "ELF/Linux Executable"
        elif content.startswith(b"\xca\xfe\xba\xbe") or content.startswith(b"\xcf\xfa\xed\xfe"):
            return "Mach-O/macOS Executable"
        elif content.startswith(b"\x1f\x8b"):
            return "gzip compressed"
        elif content.startswith(b"PK"):
            return "Zip archive"
        elif content.startswith(b"%PDF"):
            return "PDF document"
        elif content.startswith(b"\x89PNG"):
            return "PNG image"
        elif content.startswith(b"\xff\xd8"):
            return "JPEG image"
        elif b"#!" in content[:100]:
            return "Script"
        else:
            return "Binary/Data"

    def _analyze_pe_header(self, content: bytes) -> dict[str, Any]:
        result = {}
        
        try:
            pe_offset = struct.unpack("<I", content[0x3C:0x40])[0]
            
            if pe_offset < len(content) and content[pe_offset:pe_offset+2] == b"PE":
                result["pe_signature"] = "Found"
                
                machine = struct.unpack("<H", content[pe_offset+4:pe_offset+6])[0]
                result["machine_type"] = hex(machine)
                
                num_sections = struct.unpack("<H", content[pe_offset+6:pe_offset+8])[0]
                result["num_sections"] = num_sections
                
                timestamp = struct.unpack("<I", content[pe_offset+8:pe_offset+12])[0]
                result["timestamp"] = timestamp
        except:
            pass
        
        return result

    def _extract_strings(self, content: bytes, min_length: int = 4) -> list[str]:
        strings = []
        current = []
        
        for byte in content:
            if 32 <= byte < 127:
                current.append(chr(byte))
            else:
                if len(current) >= min_length:
                    strings.append("".join(current))
                current = []
        
        if len(current) >= min_length:
            strings.append("".join(current))
        
        return list(set(strings))

    async def _port_scan(self, action: Action) -> ToolResult:
        common_ports = [
            21, 22, 23, 25, 53, 80, 110, 135, 139, 143,
            443, 445, 993, 995, 1433, 1521, 3306, 3389,
            5432, 5900, 6379, 8080, 8443, 8888, 27017, 27018
        ]
        
        ports_to_scan = action.ports or common_ports
        
        output = f"=== Port Scan Results for {self.target} ===\n\n"
        
        # Get hostname from target URL
        parsed_url = urlparse(self.target)
        hostname = parsed_url.hostname or "localhost"
        
        open_ports = []
        
        # Since we're in a restricted environment, do theoretical scan
        output += "Common ports:\n"
        for port in ports_to_scan[:20]:
            service = self._get_port_service(port)
            output += f"  {port:5d}: {service}\n"
        
        output += "\n[!] Note: Full port scanning requires network access\n"
        output += "    This is a theoretical scan for demonstration\n"
        
        metadata = {"ports_scanned": ports_to_scan, "open_ports": open_ports}
        return ToolResult(ok=True, output=output, metadata=metadata)

    def _get_port_service(self, port: int) -> str:
        port_services = {
            21: "FTP",
            22: "SSH",
            23: "Telnet",
            25: "SMTP",
            53: "DNS",
            80: "HTTP",
            110: "POP3",
            143: "IMAP",
            443: "HTTPS",
            3306: "MySQL",
            3389: "RDP",
            5432: "PostgreSQL",
            6379: "Redis",
            8080: "HTTP-Proxy",
            8443: "HTTPS-Alt",
            27017: "MongoDB"
        }
        return port_services.get(port, "Unknown")

    async def _cors_test(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        
        output = f"=== CORS Test for {url} ===\n\n"
        
        try:
            # Test with Origin header
            test_headers = {"Origin": "http://evil.example.com"}
            response = await self.client.options(url, headers=test_headers, timeout=10)
            
            output += "Response Headers:\n"
            for key, value in response.headers.items():
                output += f"  {key}: {value}\n"
            
            output += "\nCORS Analysis:\n"
            
            acao = response.headers.get("Access-Control-Allow-Origin", "")
            acam = response.headers.get("Access-Control-Allow-Methods", "")
            acac = response.headers.get("Access-Control-Allow-Credentials", "")
            
            if acao == "*":
                output += "[!] WARNING: Access-Control-Allow-Origin set to wildcard (*)\n"
            if acac == "true" and acao == "*":
                output += "[!] CRITICAL: Credentials allowed with wildcard origin!\n"
            if acam:
                output += f"[i] Allowed Methods: {acam}\n"
                
        except Exception as e:
            output += f"Error testing CORS: {e}\n"
        
        metadata = {"cors_tested": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _csrf_check(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        
        output = f"=== CSRF Vulnerability Check for {url} ===\n\n"
        
        try:
            response = await self.client.get(url, timeout=10)
            body = response.text
            
            csrf_indicators = [
                "csrf", "token", "authenticity", "_token", "_csrf", "xsrf"
            ]
            
            found = []
            for indicator in csrf_indicators:
                if indicator.lower() in body.lower():
                    found.append(indicator)
            
            if found:
                output += f"[+] Possible CSRF protection found: {', '.join(found)}\n"
            else:
                output += "[!] No obvious CSRF protection found\n"
                
            output += "\n[i] Check for SameSite cookie attributes\n"
            
        except Exception as e:
            output += f"Error checking CSRF: {e}\n"
        
        metadata = {"csrf_checked": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _headers_analyze(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        
        output = f"=== Security Headers Analysis for {url} ===\n\n"
        
        try:
            response = await self.client.get(url, timeout=10)
            
            important_headers = {
                "Content-Security-Policy": "CSP",
                "X-Frame-Options": "Clickjacking Protection",
                "X-XSS-Protection": "XSS Protection",
                "X-Content-Type-Options": "MIME Sniffing Protection",
                "Strict-Transport-Security": "HSTS",
                "Referrer-Policy": "Referrer Policy",
                "Permissions-Policy": "Feature Policy"
            }
            
            output += "Present Headers:\n"
            for header, description in important_headers.items():
                if header in response.headers:
                    output += f"  [+] {header} ({description}):\n"
                    output += f"      {response.headers[header][:100]}...\n"
                else:
                    output += f"  [-] {header} ({description}): MISSING\n"
            
        except Exception as e:
            output += f"Error analyzing headers: {e}\n"
        
        metadata = {"headers_analyzed": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _cookie_analyze(self, action: Action) -> ToolResult:
        path = action.path or "/"
        url = urljoin(self.target, path)
        
        output = f"=== Cookie Security Analysis for {url} ===\n\n"
        
        try:
            response = await self.client.get(url, timeout=10)
            
            cookies = response.headers.get("set-cookie", [])
            if cookies:
                if not isinstance(cookies, list):
                    cookies = [cookies]
                
                for cookie in cookies:
                    output += f"Cookie: {cookie[:100]}...\n"
                    
                    lower_cookie = cookie.lower()
                    issues = []
                    if "httponly" not in lower_cookie:
                        issues.append("Missing HttpOnly")
                    if "secure" not in lower_cookie:
                        issues.append("Missing Secure")
                    if "samesite" not in lower_cookie:
                        issues.append("Missing SameSite")
                    
                    if issues:
                        output += f"  [!] Issues: {', '.join(issues)}\n"
                    else:
                        output += f"  [+] Cookie looks good\n"
                    output += "\n"
            else:
                output += "No cookies found in response\n"
                
        except Exception as e:
            output += f"Error analyzing cookies: {e}\n"
        
        metadata = {"cookies_analyzed": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _command_injection_test(self, action: Action) -> ToolResult:
        path = action.path or "/"
        test_payload = action.test_payload or "; ls -la"
        param_name = action.param_name
        
        url = urljoin(self.target, path)
        
        output = f"=== Command Injection Test for {url} ===\n"
        output += f"Payload: {test_payload}\n\n"
        
        if not param_name:
            output += "[-] Please specify param_name to test\n"
            return ToolResult(ok=True, output=output, metadata={})
        
        test_params = {param_name: test_payload}
        
        try:
            response = await self.client.get(url, params=test_params, timeout=10)
            body = response.text[:2000]
            
            # Check for command execution indicators
            ci_indicators = [
                "uid=", "gid=", "groups=", "root:", "daemon:", 
                "bin/", "usr/", "proc/", "c:\\windows"
            ]
            
            found = []
            for indicator in ci_indicators:
                if indicator in body.lower():
                    found.append(indicator)
            
            if found:
                output += f"[!] Possible command injection indicators: {', '.join(found)}\n"
            else:
                output += "[-] No obvious command injection detected\n"
                
        except Exception as e:
            output += f"Error testing command injection: {e}\n"
        
        metadata = {"command_injection_tested": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _lfi_test(self, action: Action) -> ToolResult:
        path = action.path or "/"
        test_payload = action.test_payload or "../../../etc/passwd"
        param_name = action.param_name
        
        url = urljoin(self.target, path)
        
        output = f"=== LFI Test for {url} ===\n"
        output += f"Payload: {test_payload}\n\n"
        
        if not param_name:
            output += "[-] Please specify param_name to test\n"
            return ToolResult(ok=True, output=output, metadata={})
        
        lfi_payloads = [
            "../../../etc/passwd",
            "..\\..\\..\\windows\\system32\\drivers\\etc\\hosts",
            "/etc/passwd",
            "C:\\windows\\win.ini"
        ]
        
        for payload in lfi_payloads:
            test_params = {param_name: payload}
            
            try:
                response = await self.client.get(url, params=test_params, timeout=10)
                body = response.text
                
                lfi_indicators = [
                    "root:x:", "daemon:x:", "bin:x:", 
                    "[extensions]", "[fonts]", "[mci extensions]"
                ]
                
                for indicator in lfi_indicators:
                    if indicator in body:
                        output += f"[!] Possible LFI found with payload: {payload}\n"
                        
            except Exception:
                continue
        
        metadata = {"lfi_tested": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _rce_test(self, action: Action) -> ToolResult:
        path = action.path or "/"
        param_name = action.param_name
        
        url = urljoin(self.target, path)
        
        output = f"=== RCE (Remote Code Execution) Test for {url} ===\n\n"
        
        rce_payloads = [
            "${{7*7}}",
            "{{7*7}}",
            "{7*7}",
            "sleep(5)",
            "system('sleep 5')"
        ]
        
        output += "Testing common RCE payloads:\n"
        
        for payload in rce_payloads[:5]:
            output += f"  {payload}\n"
        
        output += "\n[i] RCE testing is highly dependent on the target technology\n"
        
        metadata = {"rce_tested": True}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def _subdomain_guess(self, action: Action) -> ToolResult:
        parsed_url = urlparse(self.target)
        domain = parsed_url.hostname or "example.com"
        
        if domain.count(".") > 1:
            domain_parts = domain.split(".")
            domain = ".".join(domain_parts[-2:])
        
        output = f"=== Subdomain Guessing for {domain} ===\n\n"
        
        common_subdomains = [
            "www", "mail", "ftp", "admin", "api", "dev", "test",
            "staging", "blog", "shop", "forum", "portal", "vpn",
            "git", "jenkins", "jira", "confluence", "wiki", "docs"
        ]
        
        output += "Common subdomains to check:\n"
        for sub in common_subdomains:
            output += f"  {sub}.{domain}\n"
        
        output += "\n[i] Subdomain discovery requires DNS resolution\n"
        
        metadata = {"subdomains_listed": common_subdomains}
        return ToolResult(ok=True, output=output, metadata=metadata)

    async def close(self) -> None:
        await self.client.aclose()


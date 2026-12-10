from __future__ import annotations

import asyncio
import json
import re
import shutil
import shlex
import tempfile
import os
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


async def _run_process(command: list[str], timeout: float) -> tuple[bytes, bytes]:
    """Own the entire process group until completion, timeout or cancellation."""
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        kwargs["creationflags"] = flags
    else:
        kwargs["start_new_session"] = True
    proc = await asyncio.create_subprocess_exec(
        *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        **kwargs,
    )
    output = asyncio.create_task(proc.communicate())
    try:
        return await asyncio.wait_for(asyncio.shield(output), timeout=timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                    timeout=5,
                    check=False,
                )
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        await output
        raise


# ---- Tool Availability ----

def _which(cmd: str) -> str | None:
    """Find executable path, returns None if not found."""
    return shutil.which(cmd)


def available_tools() -> dict[str, bool]:
    """Check which external tools are installed."""
    tools = {
        "sqlmap": _which("sqlmap") is not None,
        "nuclei": _which("nuclei") is not None,
        "ffuf": _which("ffuf") is not None,
        "subfinder": _which("subfinder") is not None,
        "httpx": _which("httpx") is not None,
        "dirb": _which("dirb") is not None,
    }
    return tools


# ---- SQLMap Integration ----

@dataclass
class SQLMapResult:
    vulnerable: bool
    payload: str = ""
    technique: str = ""
    parameter: str = ""
    dbms: str = ""
    raw_output: str = ""
    errors: list[str] = field(default_factory=list)


async def run_sqlmap(
    url: str,
    method: str = "GET",
    data: str = "",
    cookie: str = "",
    timeout: int = 120,
    level: int = 2,
    risk: int = 1,
) -> SQLMapResult:
    """Run sqlmap against a target URL asynchronously."""
    if not _which("sqlmap"):
        result = SQLMapResult(vulnerable=False)
        result.errors.append("sqlmap not installed. Install: pip install sqlmap")
        return result

    try:
        with tempfile.TemporaryDirectory(prefix="cyberfox_sqlmap_") as output_dir:
            cmd = [
                "sqlmap",
                "-u", url,
                "--batch",
                "--smart",
                f"--level={level}",
                f"--risk={risk}",
                "--technique=BEUSTQ",
                "--threads=4",
                "--random-agent",
                f"--output-dir={output_dir}",
            ]
            if method.upper() == "POST":
                cmd.extend(["--data", data])
            if cookie:
                cmd.extend(["--cookie", cookie])

            stdout, stderr = await _run_process(cmd, timeout=timeout)
            output = stdout.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        result = SQLMapResult(vulnerable=False)
        result.errors.append(f"sqlmap timed out after {timeout}s")
        return result
    except Exception as e:
        result = SQLMapResult(vulnerable=False)
        result.errors.append(str(e))
        return result

    return _parse_sqlmap_output(output)


def _parse_sqlmap_output(output: str) -> SQLMapResult:
    result = SQLMapResult(vulnerable=False, raw_output=output[-3000:])

    # Check if vulnerable
    if "vulnerable" in output.lower() or "identified the following injection" in output.lower():
        result.vulnerable = True

    # Extract parameter
    param_match = re.search(r"Parameter:\s*(\S+)", output)
    if param_match:
        result.parameter = param_match.group(1)

    # Extract technique
    tech_match = re.search(r"Type:\s*(\S+)", output)
    if tech_match:
        result.technique = tech_match.group(1)

    # Extract payload
    payload_match = re.search(r"Payload:\s*(.+)", output)
    if payload_match:
        result.payload = payload_match.group(1).strip()

    # Extract DBMS
    dbms_match = re.search(r"back-end DBMS:\s*(\S+)", output, re.IGNORECASE)
    if dbms_match:
        result.dbms = dbms_match.group(1)

    return result


# ---- Nuclei Integration ----

@dataclass
class NucleiFinding:
    name: str
    severity: str
    endpoint: str
    description: str = ""
    matched: str = ""


@dataclass
class NucleiResult:
    findings: list[NucleiFinding] = field(default_factory=list)
    template_count: int = 0
    match_count: int = 0
    errors: list[str] = field(default_factory=list)


async def run_nuclei(
    target: str,
    templates: str | None = None,
    severity: str = "critical,high,medium",
    timeout: int = 180,
) -> NucleiResult:
    """Run Nuclei templates against a target."""
    if not _which("nuclei"):
        result = NucleiResult()
        result.errors.append("nuclei not installed. Install: go install -v github.com/projectdiscovery/nuclei/v3/cmd/nuclei@latest")
        return result

    cmd = [
        "nuclei",
        "-u", target,
        "-severity", severity,
        "-silent",
        "-no-mhe",
        "-jsonl",
        "-stats",
        "-stats-interval", "999",
        "-timeout", str(timeout),
    ]
    if templates:
        cmd.extend(["-t", templates])

    try:
        stdout, stderr = await _run_process(cmd, timeout=timeout + 30)
        output = stdout.decode("utf-8", errors="replace")
        err = stderr.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        result = NucleiResult()
        result.errors.append(f"nuclei timed out after {timeout}s")
        return result
    except Exception as e:
        result = NucleiResult()
        result.errors.append(str(e))
        return result

    return _parse_nuclei_output(output, err)


def _parse_nuclei_output(output: str, stderr: str) -> NucleiResult:
    result = NucleiResult()
    # Nuclei outputs JSON lines when -jsonl is used
    for line in output.strip().split("\n"):
        try:
            data = json.loads(line)
            finding = NucleiFinding(
                name=data.get("info", {}).get("name", "Unknown"),
                severity=data.get("info", {}).get("severity", "info"),
                endpoint=data.get("matched-at", data.get("host", "")),
                description=data.get("info", {}).get("description", ""),
                matched=data.get("matched-at", ""),
            )
            result.findings.append(finding)
        except (json.JSONDecodeError, KeyError):
            pass
    result.match_count = len(result.findings)
    # Extract template count from stderr stats
    tc = re.search(r"templates:\s*(\d+)", stderr)
    if tc:
        result.template_count = int(tc.group(1))
    return result


# ---- FFUF Integration ----

@dataclass
class FfufMatch:
    path: str
    status: int
    size: int


@dataclass
class FfufResult:
    matches: list[FfufMatch] = field(default_factory=list)
    word_count: int = 0
    errors: list[str] = field(default_factory=list)


async def run_ffuf(
    url: str,
    wordlist: str | None = None,
    extensions: str = "php,html,txt,bak,zip,sql,json,xml",
    timeout: int = 60,
) -> FfufResult:
    """Run ffuf directory bruteforce against a target."""
    if not _which("ffuf"):
        result = FfufResult()
        result.errors.append("ffuf not installed. Install: go install github.com/ffuf/ffuf/v2@latest")
        return result

    temp_wordlist = None
    if wordlist is None:
        common = [
            "admin", "api", "backup", "config", "login", "register",
            "dashboard", "uploads", "files", "debug", "test", "dev",
            "wp-admin", "wp-content", "wp-includes", "administrator",
            "phpmyadmin", "phpinfo", "info", "status", "health",
            "console", "actuator", "swagger", "graphql", "docs",
            ".git", ".env", ".svn", ".hg", ".DS_Store",
            "robots.txt", "sitemap.xml", "crossdomain.xml",
            "readme", "changelog", "license",
        ]
        temp_wordlist = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="cyberfox_ffuf_words_",
            suffix=".txt",
            delete=False,
        )
        try:
            temp_wordlist.write("\n".join(common))
            temp_wordlist.flush()
            wordlist = temp_wordlist.name
        finally:
            temp_wordlist.close()

    # FFUF uses FUZZ keyword in URL
    ffuf_url = url.rstrip("/") + "/FUZZ"

    cmd = [
        "ffuf",
        "-u", ffuf_url,
        "-w", wordlist,
        "-e", extensions,
        "-mc", "200,204,301,302,307,401,403,405,500",
        "-of", "json",
        "-t", "20",
    ]

    try:
        stdout, _ = await _run_process(cmd, timeout=timeout)
        output = stdout.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        result = FfufResult()
        result.errors.append(f"ffuf timed out after {timeout}s")
        return result
    except Exception as e:
        result = FfufResult()
        result.errors.append(str(e))
        return result
    finally:
        if temp_wordlist is not None:
            Path(temp_wordlist.name).unlink(missing_ok=True)

    return _parse_ffuf_output(output)


def _parse_ffuf_output(output: str) -> FfufResult:
    result = FfufResult()
    try:
        data = json.loads(output)
        for r in data.get("results", []):
            result.matches.append(FfufMatch(
                path=r.get("input", {}).get("FUZZ", ""),
                status=r.get("status", 0),
                size=r.get("length", 0),
            ))
        result.word_count = len(data.get("results", []))
    except (json.JSONDecodeError, KeyError):
        pass
    return result


# ---- Subfinder Integration ----

@dataclass
class SubfinderResult:
    subdomains: list[str] = field(default_factory=list)
    count: int = 0
    errors: list[str] = field(default_factory=list)


async def run_subfinder(domain: str, timeout: int = 60) -> SubfinderResult:
    """Run subfinder for passive subdomain discovery."""
    if not _which("subfinder"):
        result = SubfinderResult()
        result.errors.append("subfinder not installed. Install: go install -v github.com/projectdiscovery/subfinder/v2/cmd/subfinder@latest")
        return result

    cmd = [
        "subfinder",
        "-d", domain,
        "-silent",
        "-timeout", str(timeout),
    ]

    try:
        stdout, stderr = await _run_process(cmd, timeout=timeout + 15)
        output = stdout.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        result = SubfinderResult()
        result.errors.append("subfinder timed out")
        return result
    except Exception as e:
        result = SubfinderResult()
        result.errors.append(str(e))
        return result

    subs = [s.strip() for s in output.split("\n") if s.strip() and not s.startswith("#")]
    return SubfinderResult(subdomains=subs, count=len(subs))


# ---- HTTPX Integration (ProjectDiscovery) ----

@dataclass
class HttpxResult:
    urls: list[dict[str, Any]] = field(default_factory=list)
    count: int = 0
    errors: list[str] = field(default_factory=list)


async def run_httpx_probe(
    targets: list[str],
    timeout: int = 30,
) -> HttpxResult:
    """Probe URLs with httpx (ProjectDiscovery) to get status, title, tech."""
    if not _which("httpx"):
        result = HttpxResult()
        result.errors.append("httpx not installed. Install: go install -v github.com/projectdiscovery/httpx/cmd/httpx@latest")
        return result

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="cyberfox_httpx_targets_",
            suffix=".txt",
            delete=False,
        ) as tmp:
            tmp.write("\n".join(targets))
            tmp.flush()
            tmp_path = tmp.name

        cmd = [
            "httpx",
            "-l", tmp_path,
            "-json",
            "-title",
            "-tech-detect",
            "-status-code",
            "-content-length",
            "-websocket",
            "-silent",
            "-timeout", str(timeout),
        ]

        stdout, _ = await _run_process(cmd, timeout=timeout + 15)
        output = stdout.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        result = HttpxResult()
        result.errors.append("httpx timed out")
        return result
    except Exception as e:
        result = HttpxResult()
        result.errors.append(str(e))
        return result
    finally:
        if tmp_path:
            Path(tmp_path).unlink(missing_ok=True)

    result = HttpxResult()
    for line in output.strip().split("\n"):
        try:
            data = json.loads(line)
            result.urls.append({
                "url": data.get("url", ""),
                "status": data.get("status_code", 0),
                "title": data.get("title", ""),
                "tech": data.get("tech", []),
                "length": data.get("content_length", 0),
            })
        except (json.JSONDecodeError, KeyError):
            pass
    result.count = len(result.urls)
    return result

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ccode.configuration import writable_config_path, write_json_atomic


# ---- Model ----

@dataclass
class PlaybookStep:
    tool: str
    path: str = "/"
    method: str = "GET"
    param_name: str = ""
    reason: str = ""
    optional: bool = False
    message: str = ""


@dataclass
class Playbook:
    """A scan skill: an ordered tool sequence plus driving metadata.

    Kept the historical name for compatibility; ``Skill`` is the user-facing
    alias used by the UI and docs.
    """
    name: str
    description: str
    icon: str
    steps: list[PlaybookStep]
    max_steps: int = 30
    # ---- Skill metadata (all optional; old dicts/JSON keep working) ----
    category: str = ""               # recon | audit | attack | external | ctf
    tags: list[str] = field(default_factory=list)
    estimated_minutes: int = 0       # rough wall-clock estimate for the UI
    prompt: str = ""                 # extra instruction shown when the skill runs
    source: str = "builtin"          # builtin | user

    def step_count(self) -> int:
        return len(self.steps)


Skill = Playbook


# ---- Built-in Skills ----

PLAYBOOKS: dict[str, Playbook] = {
    # ── Quick Reconnaissance ──
    "quick_recon": Playbook(
        name="Quick Recon",
        description="Fast surface scan: fingerprint, WAF, headers, directories. 2-3 minutes.",
        icon="🔍",
        max_steps=10,
        category="recon",
        tags=["fast", "surface"],
        estimated_minutes=3,
        prompt="Move fast: identify the stack, map the surface, and report anything obvious.",
        steps=[
            PlaybookStep("fingerprint", "/", reason="Identify tech stack"),
            PlaybookStep("waf_detect", "/", reason="Check for WAF"),
            PlaybookStep("headers_analyze", "/", reason="Security header audit"),
            PlaybookStep("cookie_analyze", "/", reason="Cookie security check"),
            PlaybookStep("cors_test", "/", reason="CORS misconfig check"),
            PlaybookStep("directory_bruteforce", "/", reason="Discover hidden paths"),
            PlaybookStep("secrets_scan", "/", reason="Scan for leaked secrets"),
            PlaybookStep("crawl_js", "/", reason="JS endpoint extraction"),
            PlaybookStep("note", message="Quick recon complete. Review findings above.", reason="Summary"),
        ],
    ),

    # ── Full Web Application Audit ──
    "full_audit": Playbook(
        name="Full Web Audit",
        description="Comprehensive web application test: recon, parameter discovery, full injection testing.",
        icon="🛡️",
        max_steps=40,
        category="audit",
        tags=["thorough", "injection"],
        estimated_minutes=15,
        prompt="Be systematic: recon first, then every injection class on discovered parameters, then verify.",
        steps=[
            # Phase 1: Recon
            PlaybookStep("fingerprint", "/", reason="Phase 1: Recon"),
            PlaybookStep("waf_detect", "/"),
            PlaybookStep("headers_analyze", "/"),
            PlaybookStep("cookie_analyze", "/"),
            PlaybookStep("cors_test", "/"),
            PlaybookStep("csrf_check", "/"),
            PlaybookStep("directory_bruteforce", "/"),
            PlaybookStep("crawl_js", "/"),
            PlaybookStep("discover_params", "/", reason="Find all input vectors"),
            PlaybookStep("subdomain_guess", "/", optional=True),
            PlaybookStep("port_scan", "/", optional=True),
            # Phase 2: Parameter Testing
            PlaybookStep("parameter_fuzz", "/", reason="Phase 2: Parameter fuzzing"),
            PlaybookStep("sql_injection_test", "/", reason="SQLi on discovered params"),
            PlaybookStep("weak_password_test", "/", reason="Weak credential audit", optional=True),
            PlaybookStep("xss_test", "/", reason="XSS test"),
            PlaybookStep("ssti_test", "/", param_name="input", reason="SSTI test"),
            PlaybookStep("command_injection_test", "/", param_name="ip", reason="Command injection"),
            PlaybookStep("lfi_test", "/", param_name="file", reason="LFI test"),
            PlaybookStep("xxe_test", "/", method="POST", reason="XXE test"),
            PlaybookStep("ssrf_test", "/", param_name="url", reason="SSRF test"),
            PlaybookStep("nosql_injection_test", "/", method="POST", reason="NoSQL injection test"),
            PlaybookStep("rce_test", "/", reason="RCE pattern test"),
            # Phase 3: Deep Verification
            PlaybookStep("run_sqlmap", "/", reason="Phase 3: sqlmap verification", optional=True),
            PlaybookStep("run_nuclei", "/", reason="Nuclei template scan", optional=True),
            PlaybookStep("run_external_dirscan", "/", reason="ffuf directory scan", optional=True),
            # Phase 4: Report
            PlaybookStep("secrets_scan", "/", reason="Final secrets scan"),
            PlaybookStep("generate_report", "/", reason="Phase 4: Generate report"),
        ],
    ),

    # ── API Security Audit ──
    "api_audit": Playbook(
        name="API Audit",
        description="REST/GraphQL API focused: endpoint discovery, JWT analysis, NoSQL injection, SSRF.",
        icon="🔌",
        max_steps=25,
        category="audit",
        tags=["api", "jwt"],
        estimated_minutes=10,
        prompt="Treat the app as an API surface: extract endpoints from JS, then attack parameters.",
        steps=[
            PlaybookStep("fingerprint", "/", reason="Identify API framework"),
            PlaybookStep("crawl_js", "/", reason="Extract API endpoints from JS"),
            PlaybookStep("discover_params", "/", reason="Find API parameters"),
            PlaybookStep("headers_analyze", "/"),
            PlaybookStep("cookie_analyze", "/"),
            PlaybookStep("cors_test", "/"),
            PlaybookStep("csrf_check", "/"),
            PlaybookStep("nosql_injection_test", "/", method="POST", reason="NoSQL injection on API"),
            PlaybookStep("ssrf_test", "/", param_name="url", reason="SSRF via API params"),
            PlaybookStep("ssti_test", "/", param_name="input", reason="SSTI in API responses"),
            PlaybookStep("xxe_test", "/", method="POST", reason="XXE on XML endpoints"),
            PlaybookStep("secrets_scan", "/", reason="JWT/API key leaks"),
            PlaybookStep("run_external_dirscan", "/", reason="ffuf API path discovery", optional=True),
            PlaybookStep("generate_report", "/"),
        ],
    ),

    # ── SRC Deep Scan ──
    "src_deep": Playbook(
        name="SRC Deep Scan",
        description="Maximum coverage for SRC vulnerability bounty hunting. Longer, thorough, report-ready.",
        icon="💰",
        max_steps=50,
        category="attack",
        tags=["bounty", "deep"],
        estimated_minutes=30,
        prompt="Maximize coverage for bounty work: every injection class, external verification, full report.",
        steps=[
            PlaybookStep("fingerprint", "/", reason="Full recon: technology stack"),
            PlaybookStep("waf_detect", "/"),
            PlaybookStep("headers_analyze", "/"),
            PlaybookStep("cookie_analyze", "/"),
            PlaybookStep("cors_test", "/"),
            PlaybookStep("csrf_check", "/"),
            PlaybookStep("directory_bruteforce", "/"),
            PlaybookStep("crawl_js", "/"),
            PlaybookStep("discover_params", "/"),
            PlaybookStep("subdomain_guess", "/"),
            PlaybookStep("port_scan", "/"),
            PlaybookStep("parameter_fuzz", "/"),
            # Run all injection tests
            PlaybookStep("sql_injection_test", "/", reason="All injection vectors"),
            PlaybookStep("weak_password_test", "/", reason="Weak credential audit", optional=True),
            PlaybookStep("xss_test", "/"),
            PlaybookStep("ssti_test", "/", param_name="input"),
            PlaybookStep("xxe_test", "/", method="POST"),
            PlaybookStep("ssrf_test", "/", param_name="url"),
            PlaybookStep("nosql_injection_test", "/", method="POST"),
            PlaybookStep("command_injection_test", "/", param_name="ip"),
            PlaybookStep("lfi_test", "/", param_name="file"),
            PlaybookStep("rce_test", "/"),
            # External deep verification
            PlaybookStep("run_sqlmap", "/"),
            PlaybookStep("run_nuclei", "/"),
            PlaybookStep("run_external_dirscan", "/"),
            # Final
            PlaybookStep("secrets_scan", "/"),
            PlaybookStep("generate_report", "/", reason="Generate full SRC report"),
        ],
    ),

    # ── CTF Quick Mode ──
    "ctf_quick": Playbook(
        name="CTF Quick",
        description="Fast CTF challenge mode: flag detection focus, minimal reconnaissance.",
        icon="🏁",
        max_steps=15,
        category="ctf",
        tags=["ctf", "flag"],
        estimated_minutes=5,
        prompt="CTF mode: hunt for flags and hidden paths first, keep noise low.",
        steps=[
            PlaybookStep("http_request", "/", reason="Initial request to understand the challenge"),
            PlaybookStep("directory_bruteforce", "/", reason="Brute force common CTF paths"),
            PlaybookStep("crawl_js", "/", reason="Extract hidden endpoints from JS"),
            PlaybookStep("secrets_scan", "/", reason="Look for flags in source"),
            PlaybookStep("http_request", "/robots.txt"),
            PlaybookStep("http_request", "/.git/config", optional=True),
            PlaybookStep("http_request", "/.env", optional=True),
            PlaybookStep("http_request", "/flag.txt", optional=True),
            PlaybookStep("http_request", "/admin"),
            PlaybookStep("weak_password_test", "/", reason="Weak login check", optional=True),
            PlaybookStep("parameter_fuzz", "/"),
            PlaybookStep("sql_injection_test", "/", optional=True),
            PlaybookStep("note", message="CTF scan complete.", reason="Summary"),
        ],
    ),

    # ── Document analysis (uploaded Word / PDF / Excel / CSV) ──
    # These operate on an uploaded file (the agent supplies its file_id from
    # the conversation context). Zero third-party parsers — see document_analysis.
    "word_forensics": Playbook(
        name="Word Document Forensics",
        description="Analyze an uploaded Word file: macros, hidden text, embedded objects, hyperlinks, metadata, IOCs.",
        icon="📝",
        max_steps=6,
        category="forensics",
        tags=["document", "word", "office"],
        estimated_minutes=1,
        prompt="Analyze the uploaded Word document. Flag macros, hidden text, embedded objects and any URLs/IPs/emails as IOCs.",
        steps=[
            PlaybookStep("analyze_document", reason="Parse the uploaded Word file"),
            PlaybookStep("note", message="Word forensics complete: review macros, hidden text, embedded objects and IOCs above.", reason="Summary"),
        ],
    ),
    "pdf_forensics": Playbook(
        name="PDF Document Forensics",
        description="Analyze an uploaded PDF: metadata, embedded JavaScript/OpenAction/Launch, embedded files, URIs, extractable text.",
        icon="📕",
        max_steps=6,
        category="forensics",
        tags=["document", "pdf"],
        estimated_minutes=1,
        prompt="Analyze the uploaded PDF. Flag JavaScript, OpenAction, Launch actions, embedded files and encryption; extract text and URIs.",
        steps=[
            PlaybookStep("analyze_document", reason="Parse the uploaded PDF"),
            PlaybookStep("note", message="PDF forensics complete: review metadata, risky actions and extracted text above.", reason="Summary"),
        ],
    ),
    "excel_analysis": Playbook(
        name="Excel Data Analysis",
        description="Analyze an uploaded spreadsheet: sheets, hidden sheets/rows, formulas, cell comments, data preview, IOCs.",
        icon="📊",
        max_steps=6,
        category="analysis",
        tags=["document", "excel", "data"],
        estimated_minutes=1,
        prompt="Analyze the uploaded spreadsheet. Reveal hidden sheets/rows, count formulas, preview data, and extract IOCs/PII.",
        steps=[
            PlaybookStep("analyze_document", reason="Parse the uploaded spreadsheet"),
            PlaybookStep("note", message="Excel analysis complete: review sheets, hidden content, formulas and data preview above.", reason="Summary"),
        ],
    ),
    "document_ioc_scan": Playbook(
        name="Document IOC Scanner",
        description="Scan any uploaded document (Word/PDF/Excel/CSV) for indicators of compromise: URLs, IPs, emails, domains.",
        icon="🔗",
        max_steps=6,
        category="analysis",
        tags=["document", "ioc", "threat"],
        estimated_minutes=1,
        prompt="Scan the uploaded document for IOCs (URLs, IPs, emails, domains) and report them clearly.",
        steps=[
            PlaybookStep("analyze_document", reason="Parse the uploaded document and extract IOCs"),
            PlaybookStep("note", message="IOC scan complete: review extracted URLs/IPs/emails/domains above.", reason="Summary"),
        ],
    ),
}


# ---- User-defined skills ----
# Drop a skills.json next to the server (cwd) or in ~/.cyberfox/ to add custom
# skills without touching code. CYBERFOX_SKILLS overrides both paths.

def _skill_from_dict(sid: str, data: dict[str, Any]) -> Playbook | None:
    """Build a skill from a user-supplied dict. Returns None when invalid."""
    if not isinstance(data, dict):
        return None
    name = str(data.get("name") or "").strip()
    raw_steps = data.get("steps")
    if not name or not isinstance(raw_steps, list) or not raw_steps:
        return None
    steps: list[PlaybookStep] = []
    for raw in raw_steps:
        if not isinstance(raw, dict):
            return None
        tool = str(raw.get("tool") or "").strip()
        if not tool:
            return None
        steps.append(PlaybookStep(
            tool=tool,
            path=str(raw.get("path") or "/"),
            method=str(raw.get("method") or "GET").upper(),
            param_name=str(raw.get("param_name") or ""),
            reason=str(raw.get("reason") or ""),
            optional=bool(raw.get("optional", False)),
            message=str(raw.get("message") or ""),
        ))
    tags = data.get("tags") or []
    try:
        max_steps = int(data.get("max_steps") or 30)
        estimated_minutes = int(data.get("estimated_minutes") or 0)
    except (TypeError, ValueError, OverflowError):
        return None
    if not 1 <= max_steps <= 100 or not 0 <= estimated_minutes <= 1440:
        return None
    return Playbook(
        name=name,
        description=str(data.get("description") or ""),
        icon=str(data.get("icon") or "🧩"),
        steps=steps,
        max_steps=max_steps,
        category=str(data.get("category") or ""),
        tags=[str(t) for t in tags] if isinstance(tags, list) else [],
        estimated_minutes=estimated_minutes,
        prompt=str(data.get("prompt") or ""),
        source="user",
    )


def _user_skill_paths() -> list[Path]:
    from ccode.configuration import env
    override = env("SKILLS")
    if override:
        return [Path(override).expanduser()]
    home = Path.home()
    return [
        Path.cwd() / "skills.json",
        home / ".ccode" / "skills.json",
        home / ".cyberfox" / "skills.json",
    ]


def load_user_skills() -> dict[str, Playbook]:
    """Load and validate user skills from the first readable skills.json."""
    for path in _user_skill_paths():
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        entries = data.get("skills") if isinstance(data, dict) else data
        if not isinstance(entries, list):
            continue
        out: dict[str, Playbook] = {}
        for i, entry in enumerate(entries):
            sid = str((entry or {}).get("id") or f"user_{i}") if isinstance(entry, dict) else f"user_{i}"
            skill = _skill_from_dict(sid, entry if isinstance(entry, dict) else {})
            if skill is not None:
                out[sid] = skill
        return out
    return {}


def all_skills() -> dict[str, Playbook]:
    """Built-in skills overlaid by user-defined ones (user wins on id clash)."""
    merged = dict(PLAYBOOKS)
    merged.update(load_user_skills())
    return merged


# ---- Lookup / listing ----

def get_playbook(playbook_id: str) -> Playbook:
    """Get a skill by ID. Falls back to quick_recon."""
    return all_skills().get(playbook_id, PLAYBOOKS["quick_recon"])


def _skill_meta(pid: str, pb: Playbook) -> dict[str, Any]:
    return {
        "id": pid,
        "name": pb.name,
        "description": pb.description,
        "icon": pb.icon,
        "step_count": pb.step_count(),
        "max_steps": pb.max_steps,
        "category": pb.category,
        "tags": pb.tags,
        "estimated_minutes": pb.estimated_minutes,
        "prompt": pb.prompt,
        "source": pb.source,
    }


def list_playbooks() -> list[dict[str, Any]]:
    """List all available skills (built-in + user) with metadata."""
    return [_skill_meta(pid, pb) for pid, pb in all_skills().items()]


# Skill is the new name; playbook listing stays as the compatibility alias.
list_skills = list_playbooks


def skill_document(skill_id: str) -> dict[str, Any]:
    skill = all_skills().get(skill_id)
    if skill is None:
        raise KeyError(skill_id)
    return {"id": skill_id, **asdict(skill)}


def import_skills(entries: list[dict[str, Any]]) -> list[str]:
    """Validate the whole import before writing; built-ins are read-only."""
    if not entries or len(entries) > 100:
        raise ValueError("Import 1–100 skills at a time")
    existing = load_user_skills()
    imported: list[str] = []
    for entry in entries:
        sid = entry.get("id", "")
        if not isinstance(sid, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", sid):
            raise ValueError("Skill id must be 1–64 letters, digits, underscores or hyphens")
        if sid in PLAYBOOKS:
            raise ValueError(f"Built-in skill '{sid}' is read-only; use a new id")
        if sid in imported:
            raise ValueError(f"Duplicate skill id: {sid}")
        if not isinstance(entry.get("name"), str) or len(entry["name"]) > 80:
            raise ValueError(f"{sid}: name is required (up to 80 characters)")
        if len(json.dumps(entry, ensure_ascii=False)) > 64 * 1024:
            raise ValueError(f"{sid}: skill is too large (64 KB maximum)")
        steps = entry.get("steps")
        if not isinstance(steps, list) or not 1 <= len(steps) <= 100:
            raise ValueError(f"{sid}: provide 1–100 steps")
        for step in steps:
            if not isinstance(step, dict) or not isinstance(step.get("tool"), str) or not re.fullmatch(r"[a-zA-Z0-9_]+", step["tool"]):
                raise ValueError(f"{sid}: each step needs a valid tool name")
        for field_name, low, high in (("max_steps", 1, 100), ("estimated_minutes", 0, 1440)):
            value = entry.get(field_name, 30 if field_name == "max_steps" else 0)
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"{sid}: {field_name} must be an integer from {low} to {high}")
        skill = _skill_from_dict(sid, entry)
        if skill is None:
            raise ValueError(f"{sid}: invalid skill definition")
        existing[sid] = skill
        imported.append(sid)
    write_json_atomic(writable_config_path(_user_skill_paths()), {
        "skills": [{"id": sid, **asdict(skill)} for sid, skill in existing.items()]
    })
    return imported


def delete_user_skill(skill_id: str) -> None:
    if skill_id in PLAYBOOKS:
        raise ValueError("Built-in skills cannot be deleted")
    existing = load_user_skills()
    if skill_id not in existing:
        raise KeyError(skill_id)
    del existing[skill_id]
    write_json_atomic(writable_config_path(_user_skill_paths()), {
        "skills": [{"id": sid, **asdict(skill)} for sid, skill in existing.items()]
    })

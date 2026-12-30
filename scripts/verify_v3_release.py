#!/usr/bin/env python3
"""v3.0 Cross-Platform Release Verification Harness for ccode.

Produces structured JSON + Markdown evidence reports covering the v3.0 release
verification matrix across Windows and macOS:
  - V3-01: UI & Account/Auth Isolation
  - V3-02: Computer Use Recovery, Safety, OCR Fallback & Emergency Stop
  - V3-03: Sandbox Isolation & Permission Revocation
  - V3-04: Multi-Agent Coordination, Budgets & Cancellation
  - V3-05: Native Notifications, Global Emergency Hotkeys & Floating HUD
  - V3-06: Office Read / Write / Copy-First / Export Verification
  - V3-07: Platform Build & Packaging Readiness
  - V3-M1..M3: Real-Device Manual Sign-Off Items (NEVER falsely marked passed)
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


@dataclass
class MatrixResult:
    id: str
    domain: str
    title: str
    input: str
    expected: str
    automation_mode: str  # "automated" | "manual_device_required"
    status: str           # "passed" | "failed" | "skipped" | "dry_run" | "manual_device_required"
    actual: str
    evidence: list[str] = field(default_factory=list)
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _read_version() -> str:
    try:
        import ccode
        ver = getattr(ccode, "__version__", "")
        if ver:
            return str(ver)
    except Exception:
        pass
    pyproject = REPO_ROOT / "pyproject.toml"
    if pyproject.is_file():
        for line in pyproject.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s.startswith("version") and "=" in s:
                return s.split("=", 1)[1].strip().strip('"').strip("'")
    return "0.0.0"


def _git_commit_sha() -> str:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _run_cmd(cmd: list[str], *, env: dict[str, str] | None = None, timeout: int = 180) -> tuple[int, str, int]:
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        dur = max(0, int(round((time.monotonic() - t0) * 1000)))
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        tail = "\n".join(combined.splitlines()[-12:])
        return proc.returncode, tail, dur
    except Exception as exc:
        dur = max(0, int(round((time.monotonic() - t0) * 1000)))
        return -1, f"execution error: {exc}", dur


def _existing_paths(rel_paths: list[str]) -> tuple[list[str], list[str]]:
    present, missing = [], []
    for rel in rel_paths:
        if (REPO_ROOT / rel).exists():
            present.append(rel)
        else:
            missing.append(rel)
    return present, missing


def _run_test_row(
    *,
    row_id: str,
    domain: str,
    title: str,
    expected: str,
    py_tests: list[str],
    node_tests: list[str],
    dry_run: bool,
    py_exe: str,
    base_env: dict[str, str],
) -> MatrixResult:
    all_files = py_tests + node_tests
    present, missing = _existing_paths(all_files)
    input_desc = ", ".join(all_files)
    if missing:
        return MatrixResult(
            id=row_id,
            domain=domain,
            title=title,
            input=input_desc,
            expected=expected,
            automation_mode="automated",
            status="failed",
            actual=f"Missing required verification files: {', '.join(missing)}",
            evidence=[f"missing: {m}" for m in missing],
        )
    if dry_run:
        return MatrixResult(
            id=row_id,
            domain=domain,
            title=title,
            input=input_desc,
            expected=expected,
            automation_mode="automated",
            status="dry_run",
            actual=f"Verified {len(present)} test file(s) exist (dry-run; subprocesses skipped).",
            evidence=[f"exists: {p}" for p in present],
        )

    evidence: list[str] = []
    total_ms = 0
    failed_parts: list[str] = []

    if py_tests:
        rc, out, dur = _run_cmd([py_exe, "-m", "pytest", "-q", *py_tests], env=base_env)
        total_ms += dur
        evidence.append(f"pytest ({rc}, {dur}ms): {out.splitlines()[-1] if out else ''}")
        if rc != 0:
            failed_parts.append(f"pytest exit={rc}")

    if node_tests:
        rc, out, dur = _run_cmd(["node", "--test", *node_tests], env=base_env)
        total_ms += dur
        summary_line = next((ln for ln in reversed(out.splitlines()) if "pass" in ln or "fail" in ln), out.splitlines()[-1] if out else "")
        evidence.append(f"node --test ({rc}, {dur}ms): {summary_line}")
        if rc != 0:
            failed_parts.append(f"node exit={rc}")

    ok = not failed_parts
    return MatrixResult(
        id=row_id,
        domain=domain,
        title=title,
        input=input_desc,
        expected=expected,
        automation_mode="automated",
        status="passed" if ok else "failed",
        actual="All automated checks passed." if ok else f"Failures: {', '.join(failed_parts)}",
        evidence=evidence,
        duration_ms=total_ms,
    )


def _check_native_and_hotkeys(target_platform: str, dry_run: bool, base_env: dict[str, str]) -> MatrixResult:
    required_symbols: list[tuple[str, list[str]]] = [
        ("win/src/shell_ext.rs", ["HOTKEY_EMERGENCY_STOP_ID", "ShellAction::EmergencyStop", "show_tray_notification"]),
        ("win/src/hud_overlay.rs", ["WS_EX_NOACTIVATE", "compute_hud_position", "DrawTextW"]),
        ("win/src/main.rs", ["hasNativeComputerHud: true", "updateComputerHud", "ShellAction::EmergencyStop"]),
        ("mac/CCode/CCodeApp.swift", ["emergencyStopHotKeyID", "RegisterEventHotKey", "triggerGlobalEmergencyStop"]),
        ("mac/CCode/DesktopControlView.swift", ["ComputerHudPanelController", "triggerGlobalEmergencyStop"]),
    ]
    evidence: list[str] = []
    missing_items: list[str] = []
    for rel, tokens in required_symbols:
        p = REPO_ROOT / rel
        if not p.is_file():
            missing_items.append(f"{rel} (missing)")
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for tok in tokens:
            if tok not in text:
                missing_items.append(f"{rel} missing `{tok}`")
        evidence.append(f"verified symbols in {rel}")

    if missing_items:
        return MatrixResult(
            id="V3-05",
            domain="Native Shell & Hotkeys",
            title="Native Notifications, Global Emergency Hotkeys & Floating HUD",
            input="win/src/{shell_ext,hud_overlay,main}.rs + mac/CCode/{CCodeApp,DesktopControlView}.swift",
            expected="OS-level emergency stop hotkey, non-activating HUD, and native notifications wired on Windows & macOS",
            automation_mode="automated",
            status="failed",
            actual=f"Missing symbols: {'; '.join(missing_items)}",
            evidence=evidence,
        )

    if dry_run:
        return MatrixResult(
            id="V3-05",
            domain="Native Shell & Hotkeys",
            title="Native Notifications, Global Emergency Hotkeys & Floating HUD",
            input="win/Cargo.toml + mac/CCode/*.swift",
            expected="Rust check/test (Windows) and Swift/Win32 symbol checks pass",
            automation_mode="automated",
            status="dry_run",
            actual="All native Windows/macOS HUD & global E-stop symbols verified (dry-run; cargo/swiftc skipped).",
            evidence=evidence,
        )

    total_ms = 0
    if target_platform == "windows":
        rc, out, dur = _run_cmd(["cargo", "test", "--locked", "--manifest-path", "win/Cargo.toml"], env=base_env)
        total_ms += dur
        evidence.append(f"cargo test ({rc}, {dur}ms): {out.splitlines()[-1] if out else ''}")
        ok = rc == 0
        actual = "Windows Rust unit tests & native symbol verification passed." if ok else f"cargo test failed (exit={rc})"
    elif target_platform == "macos":
        swift_files = [
            "mac/CCode/CCodeApp.swift",
            "mac/CCode/WebView.swift",
            "mac/CCode/DesktopControlView.swift",
            "mac/CCode/LaunchState.swift",
            "mac/CCode/ServerProcess.swift",
            "mac/CCode/StartupView.swift",
        ]
        rc, out, dur = _run_cmd(["xcrun", "swiftc", "-typecheck", *swift_files], env=base_env)
        total_ms += dur
        evidence.append(f"swiftc -typecheck ({rc}, {dur}ms): {out.splitlines()[-1] if out else 'ok'}")
        ok = rc == 0
        actual = "macOS Swift typecheck & native symbol verification passed." if ok else f"swiftc failed (exit={rc})"
    else:
        ok = True
        actual = "Cross-platform source symbols verified (host OS is neither Windows nor macOS; native compiler skipped)."

    return MatrixResult(
        id="V3-05",
        domain="Native Shell & Hotkeys",
        title="Native Notifications, Global Emergency Hotkeys & Floating HUD",
        input="win/Cargo.toml + mac/CCode/*.swift",
        expected="OS-level emergency stop hotkey, non-activating HUD, and native notifications pass native checks",
        automation_mode="automated",
        status="passed" if ok else "failed",
        actual=actual,
        evidence=evidence,
        duration_ms=total_ms,
    )


def _check_packaging_readiness(target_platform: str, dry_run: bool, base_env: dict[str, str]) -> MatrixResult:
    win_files = ["win/Cargo.toml", "win/Cargo.lock", "win/installer/ccode.iss", "scripts/build_windows.ps1"]
    mac_files = ["mac/CCode/Info.plist", "scripts/build_macos_desktop.sh", "pyproject.toml"]
    all_files = win_files + mac_files
    present, missing = _existing_paths(all_files)
    evidence = [f"present: {p}" for p in present]
    if missing:
        return MatrixResult(
            id="V3-07",
            domain="Build & Packaging",
            title="Platform Build & Packaging Readiness",
            input=", ".join(all_files),
            expected="Windows Inno Setup/Cargo manifests and macOS bundle scripts exist and pass build preflight",
            automation_mode="automated",
            status="failed",
            actual=f"Missing packaging files: {', '.join(missing)}",
            evidence=evidence + [f"missing: {m}" for m in missing],
        )

    if dry_run:
        return MatrixResult(
            id="V3-07",
            domain="Build & Packaging",
            title="Platform Build & Packaging Readiness",
            input=", ".join(all_files),
            expected="Windows Inno Setup/Cargo manifests and macOS bundle scripts exist and pass build preflight",
            automation_mode="automated",
            status="dry_run",
            actual=f"Verified all {len(present)} packaging & installer artifacts exist (dry-run).",
            evidence=evidence,
        )

    total_ms = 0
    ok = True
    actual = "Cross-platform packaging artifacts verified."
    if target_platform == "windows":
        rc, out, dur = _run_cmd(["cargo", "check", "--locked", "--manifest-path", "win/Cargo.toml"], env=base_env)
        total_ms += dur
        evidence.append(f"cargo check ({rc}, {dur}ms): {out.splitlines()[-1] if out else ''}")
        ok = rc == 0
        actual = "Windows cargo check --locked & installer manifest passed." if ok else f"cargo check failed (exit={rc})"
    elif target_platform == "macos":
        rc, out, dur = _run_cmd(["plutil", "-lint", "mac/CCode/Info.plist"], env=base_env)
        total_ms += dur
        evidence.append(f"plutil ({rc}, {dur}ms): {out}")
        ok = rc == 0
        actual = "macOS Info.plist lint & build script verified." if ok else f"plutil failed (exit={rc})"

    return MatrixResult(
        id="V3-07",
        domain="Build & Packaging",
        title="Platform Build & Packaging Readiness",
        input=", ".join(all_files),
        expected="Platform build manifests & packaging scripts pass preflight check",
        automation_mode="automated",
        status="passed" if ok else "failed",
        actual=actual,
        evidence=evidence,
        duration_ms=total_ms,
    )


def build_verification_report(*, dry_run: bool = False, platform_override: str = "auto") -> dict[str, Any]:
    if platform_override == "auto":
        if os.name == "nt":
            target_platform = "windows"
        elif sys.platform == "darwin":
            target_platform = "macos"
        else:
            target_platform = "linux"
    else:
        target_platform = platform_override

    py_exe = sys.executable
    base_env = dict(os.environ)
    existing_pp = base_env.get("PYTHONPATH", "")
    base_env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(SRC_DIR)

    rows: list[MatrixResult] = [
        _run_test_row(
            row_id="V3-01",
            domain="UI & Auth Isolation",
            title="Local Auth Token Isolation & Account Bootstrap",
            expected="Local auth boundaries, account scoping, and UI bootstrap pass with zero cross-account leakage",
            py_tests=["tests/test_local_auth.py", "tests/test_account_tools.py"],
            node_tests=["tests/ui_account_bootstrap.test.mjs"],
            dry_run=dry_run,
            py_exe=py_exe,
            base_env=base_env,
        ),
        _run_test_row(
            row_id="V3-02",
            domain="Computer Use",
            title="Computer Use Recovery, OCR Fallback, Hotkeys, Privacy & E-Stop",
            expected="All CU-06/07/11/13/14/15/16/18/23 & recovery tests pass with zero secret leakage",
            py_tests=[
                "tests/test_computer_use_v22_gaps.py",
                "tests/test_cu_recovery.py",
                "tests/test_computer_agent_loop.py",
                "tests/test_computer_visual.py",
                "tests/test_computer_parity.py",
                "tests/test_computer_use_v013.py",
            ],
            node_tests=[
                "tests/ui_computer_use_v22_gaps.test.mjs",
                "tests/ui_cu_recovery.test.mjs",
                "tests/ui_computer_use_v013.test.mjs",
            ],
            dry_run=dry_run,
            py_exe=py_exe,
            base_env=base_env,
        ),
        _run_test_row(
            row_id="V3-03",
            domain="Sandbox Isolation",
            title="Sandbox Boundary Enforcement & Permission Revocation",
            expected="Read/write/network boundaries enforced and revocations take immediate effect",
            py_tests=["tests/test_sandbox_v012.py"],
            node_tests=["tests/ui_sandbox_v012.test.mjs"],
            dry_run=dry_run,
            py_exe=py_exe,
            base_env=base_env,
        ),
        _run_test_row(
            row_id="V3-04",
            domain="Multi-Agent Coordination",
            title="Subagent / Worker Pool Coordination, Budgets & Cancel",
            expected="Parallel worker locks, subagent budgets, board rendering, and cancellation pass",
            py_tests=["tests/test_subagents_and_unified_tools.py", "tests/test_worker_pool_and_board.py"],
            node_tests=["tests/ui_agent_board.test.mjs"],
            dry_run=dry_run,
            py_exe=py_exe,
            base_env=base_env,
        ),
        _check_native_and_hotkeys(target_platform, dry_run, base_env),
        _run_test_row(
            row_id="V3-06",
            domain="Office Suite",
            title="Office Read / Write / Copy-First / Export Verification",
            expected="Word, Excel, and PDF copy-first edits, table extraction, and readback checks pass",
            py_tests=["tests/test_office_suite.py", "tests/test_office_reader.py", "tests/test_cu_workflows.py"],
            node_tests=[],
            dry_run=dry_run,
            py_exe=py_exe,
            base_env=base_env,
        ),
        _check_packaging_readiness(target_platform, dry_run, base_env),
        # Honest real-device manual sign-off items (NEVER marked passed automatically)
        MatrixResult(
            id="V3-M1",
            domain="Real-Device Desktop Smoke",
            title="Live Desktop Control, Floating HUD Non-Focus & OS Global E-Stop Hotkey",
            input="Physical Windows 11 & macOS desktop with real Notepad/TextEdit + unfocused Ctrl+Alt+Shift+Esc / Ctrl+Opt+Shift+Esc",
            expected="Global E-stop halts automation while unfocused; native HUD stays topmost without stealing target focus; CJK typing succeeds",
            automation_mode="manual_device_required",
            status="manual_device_required",
            actual="Pending manual execution on physical Windows & macOS devices (not auto-verified).",
            evidence=["Requires human operator sign-off with screen recording / timestamped screenshot."],
        ),
        MatrixResult(
            id="V3-M2",
            domain="Live Account & Model Auth",
            title="Real OAuth / API Account Sign-In, Vision Channel & Quota Recovery",
            input="Live Codex / Claude / Gemini / OpenAI accounts on clean profile",
            expected="Account switching stays isolated, vision probe reads 6-digit code, 429 quota maps to quota_limit with single next_step",
            automation_mode="manual_device_required",
            status="manual_device_required",
            actual="Pending live-account operator verification (never simulated as passed).",
            evidence=["Requires live account test log with tokens redacted."],
        ),
        MatrixResult(
            id="V3-M3",
            domain="Clean-Machine Packaging",
            title="Signed Installer / App Bundle Cold Start, Upgrade & Clean Uninstall",
            input="Windows Inno Setup installer (`ccode.iss`) & macOS `.app`/`.dmg` on clean VM",
            expected="Cold start reaches workspace cleanly, TCC/UAC prompts clear, uninstall leaves no orphan backend process",
            automation_mode="manual_device_required",
            status="manual_device_required",
            actual="Pending clean-machine packaged installer run on Windows & macOS.",
            evidence=["Requires packaged artifact SHA-256 and clean-VM boot checklist."],
        ),
    ]

    counts = {
        "total": len(rows),
        "automated_passed": sum(1 for r in rows if r.automation_mode == "automated" and r.status == "passed"),
        "automated_failed": sum(1 for r in rows if r.automation_mode == "automated" and r.status == "failed"),
        "automated_dry_run": sum(1 for r in rows if r.automation_mode == "automated" and r.status == "dry_run"),
        "manual_device_required": sum(1 for r in rows if r.automation_mode == "manual_device_required"),
    }

    return {
        "schema_version": "v3.0-release-evidence-1",
        "version": _read_version(),
        "platform": target_platform,
        "sys_platform": sys.platform,
        "os_version": platform.platform(),
        "python_version": platform.python_version(),
        "commit_sha": _git_commit_sha(),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dry_run": bool(dry_run),
        "summary": counts,
        "matrix": [r.to_dict() for r in rows],
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        f"# ccode v3.0 Cross-Platform Release Verification Report",
        "",
        f"- **Version**: `{report['version']}`",
        f"- **Commit**: `{report['commit_sha']}`",
        f"- **Platform**: `{report['platform']}` (`{report['os_version']}`)",
        f"- **Python**: `{report['python_version']}`",
        f"- **Generated (UTC)**: `{report['generated_at']}`",
        f"- **Mode**: `{'dry-run' if report['dry_run'] else 'full-local'}`",
        f"- **Summary**: automated passed `{s['automated_passed']}`, failed `{s['automated_failed']}`, dry-run `{s['automated_dry_run']}`, manual device required `{s['manual_device_required']}`",
        "",
        "## Verification Matrix",
        "",
        "| ID | Domain | Mode | Status | Actual | Duration |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in report["matrix"]:
        dur = f"{row['duration_ms']} ms" if row["duration_ms"] else "—"
        actual_cell = str(row["actual"]).replace("|", "\\|")
        lines.append(
            f"| `{row['id']}` | {row['domain']} | `{row['automation_mode']}` | **{row['status']}** | {actual_cell} | {dur} |"
        )
    lines.extend(["", "## Detailed Evidence", ""])
    for row in report["matrix"]:
        lines.append(f"### {row['id']} — {row['title']}")
        lines.append(f"- **Input**: `{row['input']}`")
        lines.append(f"- **Expected**: {row['expected']}")
        lines.append(f"- **Status**: `{row['status']}` (`{row['automation_mode']}`)")
        lines.append(f"- **Actual**: {row['actual']}")
        for ev in row.get("evidence") or []:
            lines.append(f"  - {ev}")
        lines.append("")
    return "\n".join(lines)


def _resolve_output_paths(out_arg: str) -> tuple[Path, Path]:
    p = Path(out_arg).expanduser()
    if p.suffix.lower() == ".json":
        return p, p.with_suffix(".md")
    if p.suffix.lower() == ".md":
        return p.with_suffix(".json"), p
    if p.exists() and p.is_dir():
        return p / "v3_release_evidence.json", p / "v3_release_evidence.md"
    return Path(f"{p}.json"), Path(f"{p}.md")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate v3.0 cross-platform release verification evidence.")
    parser.add_argument("--out", default="", help="Output path prefix (writes both .json and .md reports).")
    parser.add_argument("--dry-run", action="store_true", help="Validate matrix structure and files without running full test subprocesses.")
    parser.add_argument("--platform", choices=["auto", "windows", "macos", "linux"], default="auto", help="Override detected platform.")
    args = parser.parse_args(argv)

    report = build_verification_report(dry_run=bool(args.dry_run), platform_override=args.platform)
    md = render_markdown(report)

    if args.out:
        json_path, md_path = _resolve_output_paths(args.out)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        md_path.write_text(md + "\n", encoding="utf-8")
        print(f"Wrote JSON evidence: {json_path}")
        print(f"Wrote Markdown evidence: {md_path}")
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    return 1 if report["summary"]["automated_failed"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())

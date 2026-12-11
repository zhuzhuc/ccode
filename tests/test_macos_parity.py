"""Cross-platform regression tests verifying macOS backend, Keychain vault, and UI parity."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

ROOT = Path(__file__).resolve().parents[1]


def test_macos_hardware_overview_formats_cpu_and_gpu() -> None:
    from ccode import macos_tools

    assert macos_tools._parse_vram_gb("16 GB") == 16.0
    assert macos_tools._parse_vram_gb("1536 MB") == 1.5
    assert macos_tools._parse_vram_gb("") is None

    text = macos_tools.format_system_overview(
        {
            "os": "macOS 15.3",
            "arch": "arm64",
            "hostname": "MacBook-Pro.local",
            "uptime_seconds": 7200,
            "cpu_name": "Apple M3 Max",
            "cpu_cores": 16,
            "cpu_percent": 12.5,
            "gpus": [{"name": "Apple M3 Max (40-core)", "vram_gb": 36.0}],
            "memory": {"used_gb": 14.2, "total_gb": 36.0, "percent": 39.4},
            "network": {"rx_kbps": 120, "tx_kbps": 45},
            "ipv4": ["192.168.1.8"],
            "drives": [{"drive": "Macintosh HD (/)", "free_gb": 420.0, "total_gb": 1000.0, "percent": 58.0}],
        }
    )
    assert "Apple M3 Max" in text
    assert "显卡：Apple M3 Max (40-core) (36.0 GB)" in text
    assert "14.2 / 36.0 GiB" in text


def test_macos_keychain_credential_vault_roundtrip(tmp_path: Path, monkeypatch) -> None:
    from ccode import configuration

    keychain_mem: dict[str, str] = {}
    vault_file = tmp_path / "provider_keys.json"

    def fake_run(cmd, **kwargs):
        action = cmd[1]
        acct = cmd[cmd.index("-a") + 1]
        if action == "add-generic-password":
            secret = cmd[cmd.index("-w") + 1]
            keychain_mem[acct] = secret
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if action == "find-generic-password":
            if acct in keychain_mem:
                return SimpleNamespace(returncode=0, stdout=keychain_mem[acct] + "\n", stderr="")
            return SimpleNamespace(returncode=44, stdout="", stderr="not found")
        if action == "delete-generic-password":
            keychain_mem.pop(acct, None)
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    monkeypatch.setattr(configuration, "credentials_path", lambda: vault_file)
    monkeypatch.setattr(configuration, "_dpapi_protect", lambda _: None)
    monkeypatch.setattr(configuration, "_use_mac_keychain", lambda: True)
    monkeypatch.setattr(configuration.subprocess, "run", fake_run)

    status = configuration.set_saved_api_key("deepseek", "sk-mac-secret-5678")
    assert status["deepseek"]["saved"] is True
    assert status["deepseek"]["encrypted"] is True
    assert status["deepseek"]["masked"] == "sk-••••5678"

    # Plaintext key must never be written to provider_keys.json when Keychain succeeds.
    raw_disk = json.loads(vault_file.read_text(encoding="utf-8"))
    assert raw_disk["deepseek"]["enc"] == "keychain"
    assert raw_disk["deepseek"]["v"] == ""
    assert "sk-mac-secret-5678" not in vault_file.read_text(encoding="utf-8")
    assert configuration.get_saved_api_key("deepseek") == "sk-mac-secret-5678"

    # Clearing removes from Keychain too.
    cleared = configuration.set_saved_api_key("deepseek", "")
    assert cleared["deepseek"]["saved"] is False
    assert "deepseek" not in keychain_mem


def test_macos_native_shell_and_css_sync() -> None:
    swift = (ROOT / "mac" / "CCode" / "CCodeApp.swift").read_text(encoding="utf-8")
    assert "toggleTrajectory" in swift
    assert "togglePanel" in swift
    assert "toggleTerminal" in swift
    assert "openShortcuts" in swift

    css = (ROOT / "src" / "ccode" / "static" / "win-ui.css").read_text(encoding="utf-8")
    assert "html.mac-client body .app .rightbar.open" in css
    assert "html.mac-client body .app .icon-rail" in css

    harness_js = (ROOT / "src" / "ccode" / "static" / "harness.js").read_text(encoding="utf-8")
    assert "isMacHost ? 'zsh' : 'pwsh'" in harness_js

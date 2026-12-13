"""Keep desktop Office readers available in both native shells and packaged Python."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def test_office_runtime_parity():
    def source(path):
        return (ROOT / path).read_text(encoding="utf-8")

    windows = source("win/src/server.rs")
    mac = source("mac/CCode/ServerProcess.swift")
    package = source("scripts/build_windows.ps1")
    requirements = source("win/Resources/requirements.txt")
    win_probe = windows.split("const REQUIRED_MODULES:", 1)[1].split("];", 1)[0]
    mac_probe = mac.split("let requiredModules =", 1)[1].split("]", 1)[0]
    bundled_probe = package.split('-I -B -c "import ', 1)[1].split('"', 1)[0]
    for module, distribution in {
        "docx": "python-docx", "pptx": "python-pptx", "pymupdf": "pymupdf",
        "openpyxl": "openpyxl", "xlrd": "xlrd",
    }.items():
        assert re.search(rf"^{re.escape(distribution)}\b", requirements, re.M)
        assert f'"{module}"' in mac_probe
        assert f'"{module}"' in win_probe
        assert module in {name.strip() for name in bundled_probe.split(",")}
    stamp = re.search(r'stamp.trim\(\) == "([^"]+)"', windows).group(1)
    assert package.index('-I -B -c "import ') < package.index(f'"{stamp}`n"')

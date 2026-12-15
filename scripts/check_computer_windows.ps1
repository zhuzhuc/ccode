<#
.SYNOPSIS
  Run Windows Computer Use Stage 1 & Stage 2 native acceptance checks.
.DESCRIPTION
  Runs unit suites plus real Win32 preview/redaction, real Notepad capture/input/readback/takeover,
  and real dual-canvas visual click + cross-window switching tests, outputting build/computer-windows.xml.
  Optionally set $env:CCODE_VISION_MODEL (and $env:CCODE_VISION_PROVIDER) to also run live model checks.
#>
$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$PythonBin = if ($env:CCODE_TEST_PYTHON) { $env:CCODE_TEST_PYTHON } else { Join-Path $RepoRoot '.venv\Scripts\python.exe' }
if (-not (Test-Path $PythonBin)) {
    throw "Python virtualenv not found at $PythonBin. Run uv sync --locked or create .venv first."
}

New-Item -ItemType Directory -Force -Path (Join-Path $RepoRoot 'build') | Out-Null

$env:CCODE_TEST_WINDOW = '1'
$env:CCODE_TEST_NOTEPAD = '1'
$env:CCODE_NATIVE_VISUAL = '1'

$testFiles = @(
    'tests/test_computer_window_windows.py',
    'tests/test_computer_notepad_windows.py',
    'tests/test_computer_native_flow.py',
    'tests/test_computer_agent_loop.py',
    'tests/test_computer_visual.py',
    'tests/test_computer_use_v013.py'
)
if ($env:CCODE_VISION_MODEL) {
    $testFiles += 'tests/test_computer_vision_live.py'
}

& $PythonBin -m pytest -q -s --tb=short --junitxml=build/computer-windows.xml @testFiles
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

node --test tests/ui_computer_use_v013.test.mjs
exit $LASTEXITCODE

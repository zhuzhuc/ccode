#!/bin/bash
# Run from a signed-in, disposable graphical macOS test session.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ "$(uname -s)" != Darwin ]]; then
  echo "This check needs an interactive Mac." >&2
  exit 2
fi
python_bin="${CCODE_TEST_PYTHON:-.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  echo "Set up the project with uv sync --locked first." >&2
  exit 2
fi
"$python_bin" -c 'import tkinter, pytest, ccode'
mkdir -p build
export CCODE_NATIVE_VISUAL=1
export CCODE_TEST_TEXTEDIT=1
"$python_bin" -m pytest -q -s --tb=short --junitxml=build/computer-macos.xml \
  tests/test_computer_textedit_macos.py tests/test_computer_native_flow.py \
  tests/test_computer_visual.py tests/test_macos_parity.py

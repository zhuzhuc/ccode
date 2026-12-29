#!/bin/bash
# Bundle the Python backend into the app so CCode.app is self-contained.
#
# Xcode build phase: copies src/ccode → Resources/server/ccode and the
# requirements file → Resources/server/requirements.txt.
set -euo pipefail

SRC_DIR="${SRCROOT}/../src/ccode"
REQ_SRC="${SRCROOT}/Resources/requirements.txt"
DST_DIR="${TARGET_BUILD_DIR}/${UNLOCALIZED_RESOURCES_FOLDER_PATH}/server"

if [[ ! -d "${SRC_DIR}" ]]; then
    echo "error: backend source not found at ${SRC_DIR}" >&2
    exit 1
fi

mkdir -p "${DST_DIR}"
# Remove only the obsolete generated package inside Xcode's output directory.
if [[ -d "${DST_DIR}/cyberfox" ]]; then
    rm -rf "${DST_DIR}/cyberfox"
fi
# Remove stale bytecode from incremental Xcode outputs before signing.
rsync -a --delete --delete-excluded --exclude '__pycache__' --exclude '*.pyc' \
    "${SRC_DIR}/" "${DST_DIR}/ccode/"

if [[ -f "${REQ_SRC}" ]]; then
    cp "${REQ_SRC}" "${DST_DIR}/requirements.txt"
fi

echo "CCode backend bundled: $(find "${DST_DIR}" -name '*.py' | wc -l | tr -d ' ') python files"

CF_PYTHON="${CCODE_PYTHON:-${CYBERFOX_PYTHON:-$SRCROOT/../.venv/bin/python}}"
if [[ ! -x "$CF_PYTHON" ]]; then CF_PYTHON="$(command -v python3)"; fi
PYTHONPATH="$DST_DIR" "$CF_PYTHON" -B -c 'from ccode.build_info import BUILD_ID; print(BUILD_ID)' > "$DST_DIR/build-id.txt"

#!/usr/bin/env bash
# One native client for both local builds and Xcode; bundle the current backend.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/build/macos/ccode.app"
mkdir -p "$ROOT/build"
xcodebuild -project "$ROOT/mac/CCode.xcodeproj" -scheme CCode \
  -configuration "${CONFIGURATION:-Release}" -derivedDataPath "$ROOT/build/xcode" \
  CODE_SIGN_STYLE=Manual CODE_SIGN_IDENTITY=- CODE_SIGNING_ALLOWED=YES build > "$ROOT/build/macos-build.log" 2>&1 || {
  tail -70 "$ROOT/build/macos-build.log"
  exit 1
}
mkdir -p "$APP"
rsync -a --delete "$ROOT/build/xcode/Build/Products/${CONFIGURATION:-Release}/ccode.app/" "$APP/"
plutil -lint "$APP/Contents/Info.plist"
executable=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP/Contents/Info.plist")
if [[ ! -f "$APP/Contents/MacOS/$executable" || ! -x "$APP/Contents/MacOS/$executable" ]]; then
  echo "Missing executable in $APP: $executable" >&2
  exit 1
fi
# Supply the target architecture's official executable for a standalone build.
if [[ -n "${CCODE_AGY_BINARY:-}" ]]; then
  tools="$APP/Contents/Resources/server/bin"
  mkdir -p "$tools"
  install -m 755 "$CCODE_AGY_BINARY" "$tools/agy"
  "$tools/agy" --version
fi
if [[ -n "${CCODE_CODEX_BINARY:-}" ]]; then
  tools="$APP/Contents/Resources/server/bin"
  mkdir -p "$tools"
  install -m 755 "$CCODE_CODEX_BINARY" "$tools/codex"
  "$tools/codex" --version
fi
# Prefer a stable signing identity so macOS TCC remembers folder/accessibility
# grants across rebuilds instead of re-prompting on every ad-hoc cdhash change.
SIGN_IDENTITY="${CCODE_SIGN_IDENTITY:-}"
if [[ -z "$SIGN_IDENTITY" ]]; then
  SIGN_IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | sed -n 's/^[[:space:]]*[0-9]*)[[:space:]]*[0-9A-F]*[[:space:]]*"\([^"]*ccode[^"]*\)".*/\1/Ip' | head -n 1 || true)"
fi
if [[ -z "$SIGN_IDENTITY" ]]; then
  SIGN_IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | sed -n 's/^[[:space:]]*[0-9]*)[[:space:]]*[0-9A-F]*[[:space:]]*"\(\(Developer ID Application\|Apple Development\)[^"]*\)".*/\1/p' | head -n 1 || true)"
fi
SIGN_IDENTITY="${SIGN_IDENTITY:--}"
# Xcode can skip signing when only the bundled web resources changed.
codesign --force --sign "$SIGN_IDENTITY" --preserve-metadata=identifier,entitlements,flags "$APP"
codesign --verify --deep --strict "$APP"
echo "Built $APP (${CONFIGURATION:-Release}, sign=$SIGN_IDENTITY)"

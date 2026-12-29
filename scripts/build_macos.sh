#!/usr/bin/env bash
# One native client for both local builds and Xcode; bundle the current backend.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUTPUT="$ROOT/build/macos/ccode.app"
# Resolve signing before touching the previous beta. An ad-hoc build has a
# different designated requirement when its code changes, even with the same ID.
SIGN_IDENTITY="${CCODE_SIGN_IDENTITY:-}"
if [[ -z "$SIGN_IDENTITY" ]]; then
  SIGN_IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null |
    awk -F '"' '
      /[0-9]+\)/ && $2 ~ /^Developer ID Application:/ && !dist {dist=$2}
      /[0-9]+\)/ && $2 ~ /^Apple Development:/ && !dev {dev=$2}
      /[0-9]+\)/ && tolower($2) ~ /ccode/ && !local_id {local_id=$2}
      END {print local_id ? local_id : (dist ? dist : dev)}
    ' || true)"
fi
SIGN_IDENTITY="${SIGN_IDENTITY:--}"
if [[ "$SIGN_IDENTITY" == "-" ]]; then
  if [[ "${CCODE_REQUIRE_STABLE_SIGNING:-0}" == 1 ]]; then
    echo "Stable signing required: select a certificate with CCODE_SIGN_IDENTITY; refusing ad-hoc build." >&2
    exit 2
  fi
  echo "Warning: ad-hoc beta. macOS may request Screen Recording again after an update." >&2
fi
previous_requirement=""
if [[ -d "$OUTPUT" ]]; then
  existing="$(codesign -d -r- -vv "$OUTPUT" 2>&1 || true)"
  if [[ "$existing" != *"Signature=adhoc"* ]]; then
    previous_requirement="$(printf '%s\n' "$existing" | sed -n 's/^designated => //p')"
    if [[ "$SIGN_IDENTITY" == "-" || -z "$previous_requirement" ]]; then
      echo "Refusing to overwrite a signed or unverified beta. Check CCODE_SIGN_IDENTITY." >&2
      exit 2
    fi
  fi
fi
mkdir -p "$ROOT/build"
xcodebuild -project "$ROOT/mac/CCode.xcodeproj" -scheme CCode \
  -configuration "${CONFIGURATION:-Release}" -derivedDataPath "$ROOT/build/xcode" \
  CODE_SIGN_STYLE=Manual CODE_SIGN_IDENTITY=- CODE_SIGNING_ALLOWED=YES build > "$ROOT/build/macos-build.log" 2>&1 || {
  tail -70 "$ROOT/build/macos-build.log"
  exit 1
}
# Sign and verify in a staging directory; a failed signature must not replace the last beta.
STAGE="$(mktemp -d "$ROOT/build/ccode-sign.XXXXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/ccode.app"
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
# Xcode can skip signing when only the bundled web resources changed.
codesign --force --sign "$SIGN_IDENTITY" --preserve-metadata=identifier,entitlements,flags "$APP"
codesign --verify --deep --strict "$APP"
if [[ -n "$previous_requirement" ]]; then
  codesign --verify -R="$previous_requirement" "$APP" || {
    echo "New beta does not satisfy the previous signing requirement. Keeping the old beta." >&2
    exit 2
  }
fi
mkdir -p "$OUTPUT"
rsync -a --delete "$APP/" "$OUTPUT/"
codesign --verify --deep --strict "$OUTPUT"
echo "Built $OUTPUT (${CONFIGURATION:-Release}, sign=$SIGN_IDENTITY)"

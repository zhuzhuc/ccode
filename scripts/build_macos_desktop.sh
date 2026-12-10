#!/usr/bin/env bash
# Build the standalone Mac desktop controls.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
output="$root/build/macos/ccode-desktop.app"
mkdir -p "$root/build/macos"
staging="$(mktemp -d "$root/build/macos/.ccode-desktop.XXXXXX")"
trap 'rm -rf -- "$staging"' EXIT
app="$staging/ccode-desktop.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$root/mac/Desktop/Info.plist" "$app/Contents/Info.plist"
cp "$root/mac/Resources/AppIcon.icns" "$app/Contents/Resources/AppIcon.icns"

xcrun swiftc -O -parse-as-library -target "$(uname -m)-apple-macosx14.0" \
  -module-cache-path "$root/build/mac-parity-module-cache" \
  "$root/mac/CCode/DesktopControlView.swift" "$root/mac/Desktop/CCodeDesktopApp.swift" \
  -o "$app/Contents/MacOS/ccode-desktop"
plutil -lint "$app/Contents/Info.plist"
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"

mkdir -p "$output"
rsync -a --delete "$app/" "$output/"
codesign --verify --deep --strict "$output"
echo "Built $output"

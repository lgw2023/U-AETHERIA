#!/bin/sh
set -eu
umask 077
here=$(cd "$(dirname "$0")" && pwd)
output=${1:?new output directory outside the repository}
identity=${2:--}
mkdir -m 700 "$output"
app="$output/AetheriaSyntheticWindowProbe.app"
mkdir -p "$app/Contents/MacOS"
xcrun --sdk macosx clang -target "$(uname -m)-apple-macos15.7" \
  -isysroot "$(xcrun --sdk macosx --show-sdk-path)" -Werror=unguarded-availability -fobjc-arc -O2 \
  -framework AppKit -framework CoreGraphics -framework ScreenCaptureKit \
  "$here/window_probe.m" -o "$app/Contents/MacOS/WindowProbe"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>org.uaetheria.spike.synthetic-window</string>
<key>CFBundleName</key><string>U-AETHERIA M2.3 Synthetic Fixture</string>
<key>CFBundleExecutable</key><string>WindowProbe</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>15.7</string>
</dict></plist>
PLIST
codesign --force --sign "$identity" "$app"
codesign --verify --strict "$app"

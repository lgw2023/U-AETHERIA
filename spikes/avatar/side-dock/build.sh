#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/side-dock.XXXXXXXX")
app="$out/AetheriaSideDock.app"
mkdir -p "$app/Contents/MacOS"
cp Info.plist "$app/Contents/"
flags=(-std=c++17 -fobjc-arc -Wall -Wextra -Werror -O2 -framework AppKit
       -framework QuartzCore -framework ImageIO -framework CoreGraphics -framework Accelerate)
xcrun clang++ "${flags[@]}" Perch*.mm main.mm -o "$app/Contents/MacOS/AetheriaSideDock"
codesign --force --sign - "$app" >&2
if [[ ${1:-} == --preview ]]; then
    shift
    xcrun clang++ "${flags[@]}" Perch*.mm Preview.mm -o "$out/PerchPreview"
    "$out/PerchPreview" "$out/preview.png" "$@"
    printf 'Preview: %s\n' "$out/preview.png" >&2
elif [[ ${1:-} == --test ]]; then
    xcrun clang++ "${flags[@]}" Perch*.mm Tests.mm -o "$out/PerchTests"
    "$out/PerchTests" >&2
fi
printf '%s\n' "$app"

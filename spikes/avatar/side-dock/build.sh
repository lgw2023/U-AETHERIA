#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/org.uaetheria.side-dock.XXXXXXXX")
app="$out/AetheriaSideDock.app"
mkdir -p "$app/Contents/MacOS"
cp Info.plist "$app/Contents/"
flags=(-std=c++17 -fobjc-arc -Wall -Wextra -Werror -O2 -framework AppKit -framework Carbon
       -framework QuartzCore -framework ImageIO -framework CoreGraphics -framework Accelerate)
xcrun clang++ "${flags[@]}" Perch*.mm Dock*.mm main.mm -o "$app/Contents/MacOS/AetheriaSideDock"
codesign --force --sign - "$app" >&2
if [[ ${1:-} == --preview ]]; then
    shift
    xcrun clang++ "${flags[@]}" Perch*.mm Dock*.mm Preview.mm -o "$out/PerchPreview"
    "$out/PerchPreview" "$out/preview.png" "$@"
    printf 'Preview: %s\n' "$out/preview.png" >&2
elif [[ ${1:-} == --test ]]; then
    xcrun clang++ "${flags[@]}" Perch*.mm Dock*.mm Tests.mm -o "$out/PerchTests"
    [[ $(plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist") == org.uaetheria.side-dock ]]
    # Scan binary payloads too. Split the retired name so the check scans itself.
    status=0
    LC_ALL=C grep -Rail 'ultra''hardcore' . "$out" >&2 || status=$?
    [[ $status == 1 ]] || { echo 'Namespace audit failed' >&2; exit 1; }
    "$out/PerchTests" >&2
fi
printf '%s\n' "$app"

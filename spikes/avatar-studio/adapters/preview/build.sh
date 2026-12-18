#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=$1
package=$2
mkdir "$out"
mkdir -p "$out/Contents/MacOS" "$out/Contents/Resources"
cp "$here/Info.plist" "$out/Contents/"
cp "$package" "$out/Contents/Resources/default.avatar"
cp "$here/live.js" "$here/verify.js" "$out/Contents/Resources/"
"${PYTHON:-python3}" "$here/player.py" "$out/Contents/Resources/player.html"
xcrun clang -fobjc-arc -Wall -Werror -framework Cocoa -framework WebKit "$here/Preview.m" "$here/PetWindow.m" -o "$out/Contents/MacOS/AvatarPreview"
codesign --force --sign - "$out"
codesign --verify --strict "$out"

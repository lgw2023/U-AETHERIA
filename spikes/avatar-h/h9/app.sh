#!/bin/bash
# Local only. The app contains signed art. Never publish the bundle.
set -euo pipefail
umask 077
[[ $# == 14 ]] || exit 2
build=$1
app=$2
shift 2
[[ "$app" = /*.app && ! -e "$app" ]] || exit 2
mkdir -p "$app/Contents/"{MacOS,Resources/{bundle,pin}}
cp "$build/H7C" "$app/Contents/MacOS/"
cp "$build"/{H6,H7,Turn,Body,Seat,Bridge}.metal "$app/Contents/Resources/"
assets=${H7C_BRIDGES:-"$build/bridges"}
cp "$assets"/V0{1,2,3,4,6,7}.{mov,json} "$assets"/{stool,V05}.bin "$app/Contents/Resources/"
cp "$assets"/V{08,09,10,11,12,13,14,15,16,17,18,19,20}.{mov,json} "$assets/H9.bin" "$app/Contents/Resources/"
exe="$app/Contents/MacOS/H7C"
lib=$(otool -L "$exe" | awk '/libpng16.*dylib/ {print $1}')
[[ -f "$lib" ]] || exit 2
mkdir "$app/Contents/Frameworks"
local_lib="$app/Contents/Frameworks/libpng16.dylib"
cp "$lib" "$local_lib"
cp "$(pkg-config --variable=prefix libpng)/LICENSE" "$app/Contents/Resources/libpng-license.txt"
install_name_tool -id @executable_path/../Frameworks/libpng16.dylib "$local_lib"
install_name_tool -change "$lib" @executable_path/../Frameworks/libpng16.dylib "$exe"
codesign --force -s - "$local_lib"
for n in {0..5}; do
    cp "$1" "$app/Contents/Resources/bundle/$n"
    cp "$1.sig" "$app/Contents/Resources/bundle/$n.sig"
    cp "$2" "$app/Contents/Resources/pin/$n"
    shift 2
done
python3 - "$app" <<'PY'
from pathlib import Path
import sys,plistlib
meta = dict(CFBundleIdentifier="org.uaetheria.preview.theatre",
            CFBundleName="栖光全形态剧场", CFBundleDisplayName="栖光全形态剧场",
            CFBundlePackageType="APPL", CFBundleExecutable="H7C",
            CFBundleVersion="1", NSHighResolutionCapable=True,
            NSPrincipalClass="NSApplication")
(Path(sys.argv[1])/"Contents/Info.plist").write_bytes(plistlib.dumps(meta))
PY
codesign --sign - --force "$app"
codesign --verify --deep --strict "$app"

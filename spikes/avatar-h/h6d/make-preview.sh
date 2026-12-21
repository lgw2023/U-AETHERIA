#!/bin/bash
# Local-only Finder harness. Private signed snapshots and public pins only. Do not distribute.
set -euo pipefail
umask 077
[[ $# == 10 ]] || { echo 'expected BUILD APP and eight absolute package/pin paths' >&2; exit 2; }
build=$1
app=$2
shift 2
[[ "$app" = /*.app && ! -e "$app" ]] || exit 2
mkdir -p "$app/Contents/"{MacOS,Resources}
cp "$build/H6D" "$app/Contents/MacOS/"
cp "$build/Turn.metal" "$build/H6.metal" "$build/H7.metal" "$app/Contents/Resources/"
python3 - "$app" "$@" <<'PY'
from pathlib import Path
import shutil
import plistlib
import sys

dest = Path(sys.argv[1]) / "Contents"
items = [Path(p) for p in sys.argv[2:]]
if not all(p.is_absolute() and p.is_file() for p in items):
    raise SystemExit("missing local input")
# A Finder launch should not request access to unrelated volume paths.
# Bind the eight paths only after choosing the final private app location.
copies = []
for i, item in enumerate(items):
    target = dest / "Resources" / ("pin" if i % 2 else "bundle") / str(i // 2)
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(item, target)
    if not i % 2:
        shutil.copyfile(str(item) + ".sig", str(target) + ".sig")
    copies.append(str(target))
meta = dict(CFBundleIdentifier="org.uaetheria.preview.h6d",
            CFBundleName="栖光微转头", CFBundleDisplayName="栖光微转头",
            CFBundlePackageType="APPL", CFBundleExecutable="H6D",
            CFBundleVersion="1", NSHighResolutionCapable=True,
            NSPrincipalClass="NSApplication")
(dest / "Info.plist").write_bytes(plistlib.dumps(meta))
(dest / "Resources/Paths.plist").write_bytes(plistlib.dumps(copies))
PY
codesign --sign - --force "$app"
codesign --verify --strict "$app"

#!/bin/sh
set -eu
umask 077
here=$(cd "$(dirname "$0")" && pwd)
output=${1:?new output directory outside the repository}
identity=${2:?Apple Development signing identity}
runtime=${3:-capture}
test "$identity" != '-'
case "$runtime" in capture|identity-only) ;; *) exit 2;; esac
mkdir -m 700 "$output"
host="$output/AetheriaPickerHost.app"
helper="$host/Contents/XPCServices/Capture.xpc"
fixture="$output/AetheriaBlueGreen.app"
decoy="$output/AetheriaRed.app"
host_id=org.uaetheria.spike.picker-host

bundle() {
  python3 - "$1" "$2" "$3" "$4" <<'PY'
import plistlib
import sys
from pathlib import Path
bundle, identifier, executable, kind = sys.argv[1:]
contents = Path(bundle) / "Contents"
(contents / "MacOS").mkdir(parents=True, exist_ok=True)
record = dict(CFBundleIdentifier=identifier, CFBundleExecutable=executable, CFBundleName=executable,
              CFBundlePackageType=kind, CFBundleVersion="1", CFBundleShortVersionString="0.1",
              LSMinimumSystemVersion="15.7")
if kind == "XPC!":
    record["XPCService"] = {"ServiceType": "Application", "RunLoopType": "NSRunLoop",
                            "JoinExistingSession": True}
(contents / "Info.plist").write_bytes(plistlib.dumps(record))
PY
}
compile() {
  xcrun --sdk macosx clang -target "$(uname -m)-apple-macos15.7" -fobjc-arc -O2 -Wall -Wextra -Werror \
    -framework AppKit -framework ScreenCaptureKit -framework Security "$@"
}
sign() {
  codesign --force --sign "$identity" --entitlements "$output/sandbox.plist" "$1"
}
requirement() { codesign -d -r- "$1" 2>&1 | sed -n 's/^designated => //p'; }
team() { codesign -dv "$1" 2>&1 | sed -n 's/^TeamIdentifier=//p'; }
quote_c() { printf '%s' "$1" | sed 's/[\\"]/\\&/g'; }

cat > "$output/sandbox.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>com.apple.security.app-sandbox</key><true/>
</dict></plist>
PLIST
bundle "$host" "$host_id" PickerHost APPL
bundle "$helper" "$host_id.capture" CaptureHelper 'XPC!'
bundle "$fixture" org.uaetheria.spike.picker-blue-green BlueGreen APPL
bundle "$decoy" org.uaetheria.spike.picker-red Red APPL
for app in "$fixture" "$decoy"; do
  executable=$(basename "$app" .app | sed 's/^Aetheria//')
  compile "$here/fixture.m" -o "$app/Contents/MacOS/$executable"
  sign "$app"
done
# Seed each bundle to obtain its full designated requirement from codesign.
cp "$fixture/Contents/MacOS/BlueGreen" "$helper/Contents/MacOS/CaptureHelper"
cp "$fixture/Contents/MacOS/BlueGreen" "$host/Contents/MacOS/PickerHost"
sign "$helper"
sign "$host"
host_req=$(requirement "$host")
helper_req=$(requirement "$helper")
fixture_req=$(requirement "$fixture")
team_id=$(team "$host")
test -n "$team_id" && test "$team_id" != 'not set'
test "$team_id" = "$(team "$helper")" && test "$team_id" = "$(team "$fixture")" && test "$team_id" = "$(team "$decoy")"
for target in "$host" "$helper" "$fixture" "$decoy"; do
  codesign -dvvv "$target" 2>&1 | grep -q '^Authority=Apple Development:'
done
test -n "$host_req" && test -n "$helper_req" && test -n "$fixture_req"
set -- "-DSPIKE_HOST_REQUIREMENT=\"$(quote_c "$host_req")\"" \
       "-DSPIKE_HELPER_REQUIREMENT=\"$(quote_c "$helper_req")\"" \
       "-DSPIKE_FIXTURE_REQUIREMENT=\"$(quote_c "$fixture_req")\""
if [ "$runtime" = identity-only ]; then set -- "$@" -DSPIKE_IDENTITY_ONLY; fi
compile "$@" "$here/main.m" "$here/picker.m" -o "$host/Contents/MacOS/PickerHost"
compile "$@" -DSPIKE_HELPER "$here/main.m" "$here/picker.m" -o "$helper/Contents/MacOS/CaptureHelper"
sign "$helper"
sign "$host"
test "$host_req" = "$(requirement "$host")" && test "$helper_req" = "$(requirement "$helper")"
codesign --verify --deep --strict "$host"
codesign --verify --strict "$fixture"
codesign --verify --strict "$decoy"

# This same-team alternative client can find its embedded service but does not match its Host requirement.
if [ "$runtime" = identity-only ]; then
  rejected="$output/AetheriaWrongHost.app"
  ditto "$host" "$rejected"
  /usr/libexec/PlistBuddy -c "Set CFBundleIdentifier $host_id.wrong" "$rejected/Contents/Info.plist"
  sign "$rejected"
  codesign --verify --deep --strict "$rejected"
fi

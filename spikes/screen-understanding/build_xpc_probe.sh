#!/bin/sh
set -eu
umask 077
here=$(cd "$(dirname "$0")" && pwd)
output=${1:?new output directory outside the repository}
identity=${2:--}
mkdir -m 700 "$output"
app="$output/AetheriaSyntheticTransportProbe.app"
xpc="$app/Contents/XPCServices/Transport.xpc"
mkdir -p "$app/Contents/MacOS" "$xpc/Contents/MacOS"
compile() {
  xcrun --sdk macosx clang -target "$(uname -m)-apple-macos15.7" -fobjc-arc -O2 \
    -Werror=unguarded-availability -framework Foundation "$@" "$here/xpc_probe.m"
}
plist() {
  python3 - "$1" "$2" "$3" "$4" <<'PY'
import plistlib
import sys
from pathlib import Path
path, identifier, executable, kind = sys.argv[1:]
record = dict(CFBundleIdentifier=identifier, CFBundleExecutable=executable,
              CFBundlePackageType=kind, CFBundleVersion="1", LSMinimumSystemVersion="15.7")
if kind == "XPC!":
    record["XPCService"] = {"ServiceType": "Application", "RunLoopType": "dispatch_main"}
Path(path).write_bytes(plistlib.dumps(record))
PY
}
host_id=org.uaetheria.spike.synthetic-transport
compile -o "$app/Contents/MacOS/TransportProbe"
compile -DFIXTURE_XPC_SERVICE -o "$xpc/Contents/MacOS/TransportService"
plist "$app/Contents/Info.plist" "$host_id" TransportProbe APPL
plist "$xpc/Contents/Info.plist" "$host_id.service" TransportService 'XPC!'
if [ "$identity" != '-' ]; then
  # Derive signature requirements from the certificate selected by the caller.
  codesign --force --sign "$identity" "$xpc"
  codesign --force --sign "$identity" "$app"
  requirement() {
    codesign -d -r- "$1" 2>&1 | sed -n 's/^designated => //p'
  }
  host_req=$(requirement "$app")
  service_req=$(requirement "$xpc")
  test -n "$host_req" && test -n "$service_req"
  quote_c() { printf '%s' "$1" | sed 's/[\\"]/\\&/g'; }
  set -- "-DSPIKE_HOST_REQUIREMENT=\"$(quote_c "$host_req")\"" \
    "-DSPIKE_SERVICE_REQUIREMENT=\"$(quote_c "$service_req")\""
  compile "$@" -o "$app/Contents/MacOS/TransportProbe"
  compile "$@" -DFIXTURE_XPC_SERVICE -o "$xpc/Contents/MacOS/TransportService"
fi
codesign --force --sign "$identity" "$xpc"
codesign --force --sign "$identity" "$app"
codesign --verify --deep --strict "$app"

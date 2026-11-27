#!/bin/sh
# Standalone opt-in native sample; uses the unchanged desktop player and portrait view.
set -eu
out=${1:?new or empty build directory outside the repository}
here=$(CDPATH= cd "$(dirname "$0")" && pwd)
if [ "$(uname -s)" != Darwin ]; then
  echo 'The native Qiguang sample requires macOS and the Xcode command-line tools.' >&2
  exit 2
fi
command -v xcrun >/dev/null 2>&1 || { echo 'xcrun is required.' >&2; exit 2; }
python3 - "$out" "$here/../../.." <<'PY'
import pathlib
import sys
output, repo = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]).resolve()
if not output.is_absolute():
    raise SystemExit('Build directory must be absolute')
output = output.resolve()
if output == repo or repo in output.parents:
    raise SystemExit('Build output must stay outside the repository')
if output.exists() and (not output.is_dir() or any(output.iterdir())):
    raise SystemExit('Build directory must be new or empty; existing output is never overwritten')
output.mkdir(mode=0o700, parents=True, exist_ok=True)
PY
xcrun --sdk macosx clang++ -fobjc-arc -std=c++17 -O2 -Wall -Wextra \
  -Wno-unused-parameter -mmacosx-version-min=15.0 -DPET_INSTRUMENTATION \
  -framework AppKit -framework Foundation -framework MetalKit -framework QuartzCore -framework ImageIO \
  "$here/PortraitView.mm" "$here/WorkshopPlayer.mm" "$here/QiguangNativeSample.mm" \
  -o "$out/qiguang-native-sample"

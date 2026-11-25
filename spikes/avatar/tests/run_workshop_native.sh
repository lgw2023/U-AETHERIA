#!/bin/sh
# Build the actual AppKit player with generated pixels only; output stays outside Git.
set -eu
out=${1:?output directory outside the repository}
here=$(CDPATH= cd "$(dirname "$0")" && pwd)
mkdir -p "$out"
xcrun --sdk macosx clang++ -fobjc-arc -std=c++17 -O2 -Wall -Wextra \
  -Wno-unused-parameter -mmacosx-version-min=15.0 -DPET_INSTRUMENTATION \
  -framework AppKit -framework Foundation -framework MetalKit -framework QuartzCore \
  "$here/../pet/WorkshopPlayer.mm" "$here/WorkshopPlayerFixture.mm" \
  -o "$out/workshop-player-tests"
"$out/workshop-player-tests" "$out/workshop-native.json"

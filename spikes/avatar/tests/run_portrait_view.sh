#!/bin/sh
# Native view geometry, alpha and explicit offscreen rendering density.
set -eu
out=${1:?new output directory outside the repository}
here=$(CDPATH= cd "$(dirname "$0")" && pwd)
build=$(mktemp -d "${TMPDIR:-/tmp}/aeth-portrait-build.XXXXXX")
trap 'rm -rf "$build"' EXIT HUP INT TERM
xcrun --sdk macosx clang++ -fobjc-arc -std=c++17 -O2 -Wall -Wextra \
  -Wno-unused-parameter -mmacosx-version-min=15.0 -DPET_INSTRUMENTATION \
  -framework AppKit -framework Foundation -framework MetalKit -framework QuartzCore \
  "$here/../pet/PortraitView.mm" "$here/../pet/WorkshopPlayer.mm" "$here/PortraitViewFixture.mm" \
  -o "$build/portrait-view-tests"
"$build/portrait-view-tests" "$out"

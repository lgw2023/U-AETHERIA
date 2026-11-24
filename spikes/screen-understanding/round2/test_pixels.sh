#!/bin/sh
# Native in-memory regression. No screen recording permission or signing identity needed.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -f "$work/test-pixels"; rmdir "$work"' EXIT
xcrun --sdk macosx clang -target "$(uname -m)-apple-macos15.7" -fobjc-arc -O2 -Wall -Wextra -Werror \
  -framework Foundation -framework CoreGraphics "$here/pixels.m" "$here/test_pixels.m" -o "$work/test-pixels"
"$work/test-pixels"

#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p "$1"
xcrun clang++ -std=c++20 -O3 -fobjc-arc -Wall -Werror -framework Cocoa -framework Metal -framework QuartzCore Window.mm -o "$1/MetalPreview"
cp Audit.metal "$1/"
xcrun clang++ -std=c++20 -O3 -fobjc-arc -Wall -Werror -framework Foundation Track.mm -o "$1/Track"

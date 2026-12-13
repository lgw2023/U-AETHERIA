#!/bin/bash
set -eu
# Compile only the UI primitive. Do not link PetController, Host, launcher or stores.
cd "$(dirname "$0")"
repo=${AETHERIA_SOURCE:-/Volumes/SSD1/U-AETHERIA}
rev=9012342ac85a62c9d6b0c02e0e21a0ec35036fd0
mkdir -p "$1"
git -C "$repo" show "$rev:spikes/avatar/pet/Geometry.hpp" > "$1/Geometry.hpp"
git -C "$repo" show "$rev:spikes/avatar/pet/PetWindow.mm" |
  sed -n '/^@interface PetPanel : NSPanel/,/^@interface PetController :/ { /^@interface PetController :/!p; }' > "$1/PetPanel.inc"
xcrun clang++ -std=c++17 -fobjc-arc -O2 -Wall -Wextra -I "$1" -framework AppKit -framework WebKit \
  -framework CoreMedia -framework CoreVideo -framework ScreenCaptureKit -framework CoreGraphics -framework QuartzCore -framework Metal Candidate.mm -o "$1/R24"

#!/bin/bash
set -eu
cd "$(dirname "$0")"
xcrun clang++ -std=c++17 -O2 -fobjc-arc -Wall -framework AppKit -framework Metal -framework ScreenCaptureKit -framework QuartzCore -framework CoreMedia -framework CoreVideo DisplayLink.mm -o "$1"

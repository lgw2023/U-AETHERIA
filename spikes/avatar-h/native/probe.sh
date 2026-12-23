#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:?optional host build directory}
file=${2:?absolute signed H package path}
flags=()
if [[ ${AETHERIA_BUILD_H_SCENES:-0} == 1 ]]; then
    flags=(-DAETHERIA_H_SCENES -framework VideoToolbox -framework CoreVideo -framework IOSurface)
fi
png=$(pkg-config --variable=prefix libpng)
swiftlib=$(dirname "$(xcrun -f swiftc)")/../lib/swift/macosx
xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -I"$out" \
    -framework Cocoa -framework Metal -framework QuartzCore -framework Security -framework ImageIO \
    -framework AVFoundation -framework CoreAudio -framework Intents \
    ${flags[@]+"${flags[@]}"} Probe.mm "$out/HNative.o" -L"$swiftlib" -L/usr/lib/swift \
    -L"$png/lib" -lpng16 -o "$out/HProbe"
AETHERIA_ENABLE_H_STAGE=1 AETHERIA_H_AVATAR="$file" "$out/HProbe"

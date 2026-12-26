#!/bin/bash
# Optional development host only. No signing keys or artwork are copied.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p "${1:?external output directory}"
out=$(cd "$1" && pwd -P)
case "$out/" in "$(git rev-parse --show-toplevel)/"*) echo "use private output outside checkout" >&2; exit 2;; esac
pin=${2:?independent trusted X9.63 public key}
shift 2
test -f "$pin" && test ! -L "$pin" && test "$(wc -c < "$pin")" -eq 65
printf 'import Foundation\nlet buildPin = Data(base64Encoded:"%s")!\n' "$(base64 < "$pin" | tr -d '\n')" > "$out/Pin.swift"
cp Stage.metal "$out/"
shaders=(Stage.metal)
scene_sources=()
if [[ ${AETHERIA_BUILD_H_SCENES:-0} == 1 ]]; then
    python3 -B native/hold_pin.py >> "$out/Pin.swift"
    source native/scene-sources.sh
    shaders+=(H6.metal Turn.metal Body.metal Seat.metal Bridge.metal)
fi
python3 -B ../avatar/native/metallib.py "$out" "${shaders[@]}" >> "$out/Pin.swift"
png=$(pkg-config --variable=prefix libpng)
xcrun swiftc -swift-version 5 -parse-as-library -O -whole-module-optimization -warnings-as-errors \
    -D NATIVE_LIBRARIES -D SIGNED_STAGE -module-name HNative -emit-object -emit-module-path "$out/HNative.swiftmodule" -emit-objc-header-path "$out/HNative.h" \
    -import-objc-header Pixels.h -Xcc "-I$png/include" Motion.swift Life.swift Renderer.swift \
    Pixels.swift Stage.swift StageRenderer.swift Rig.swift native/NativeSignals.swift native/NativeStage.swift ${scene_sources[@]+"${scene_sources[@]}"} "$out/Pin.swift" \
    -o "$out/HNative.o"
swiftlib=$(dirname "$(xcrun -f swiftc)")/../lib/swift/macosx
bash ../avatar/native/build.sh "$out" -DAETHERIA_OPTIONAL_SKIN -I"$out" -I"$PWD/native" \
    "$out/HNative.o" -L"$swiftlib" -L/usr/lib/swift "$png/lib/libpng16.a" -lz "$@"

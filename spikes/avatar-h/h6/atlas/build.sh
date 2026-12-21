#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:?absolute private build directory required}
[[ "$out" == /* ]] || exit 2
mkdir -p "$out"
png=$(pkg-config --variable=prefix libpng)
xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors \
    -import-objc-header ../../Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
    ../../{Pixels,Stage,Rig,Motion,Renderer}.swift ../{Expressions,Lid,StageH6,Painted}.swift ./*.swift -o "$out/H6Atlas"
cat ../../Stage.metal ../Face.metal > "$out/H6.metal"

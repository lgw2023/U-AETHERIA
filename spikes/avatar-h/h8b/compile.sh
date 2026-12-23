#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$1
patch -s "$out/Review.swift" < Review.patch
patch -s -o "$out/Hybrid.swift" ../h7c/hybrid/Hybrid.swift < Hybrid.patch
patch -s -o "$out/Record.swift" ../h7c/hybrid/Record.swift < Record.patch
cp ../h7c/main.swift "$out/main.swift"
if [[ -n ${THEATRE:-} ]]; then bash "$THEATRE" "$out"; fi
png=$(pkg-config --variable=prefix libpng)
xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors \
  -import-objc-header ../Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
  ../{Pixels,Stage,Rig,Motion,Renderer}.swift ../h6/{Expressions,Lid}.swift \
  "$out"/{StageH6,Painted,Review,Load,Atlas,Hybrid,Record,main}.swift ../h7/{Scene,Acting,Reader,Audit}.swift \
  ../h6d/{Bundle,Head}.swift ../h7c/{Seat,Movement,Proof}.swift ../h7c/hybrid/{Anchors,Stream}.swift \
  Journey.swift "${@:2}" -o "$out/H7C"

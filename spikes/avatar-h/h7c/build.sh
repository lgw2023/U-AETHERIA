#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
out=${1:?absolute private output}
[[ "$out" = /* && ! -e "$out" ]] || exit 2
bash ../h8a/build.sh "$out"
patch -s "$out/Review.swift" < Review.patch
patch -s "$out/Review.swift" <hybrid/Playback.patch
patch -s -o "$out/Atlas.swift" ../h8a/Atlas.swift < Atlas.patch
patch -s "$out/Atlas.swift" <hybrid/Overlay.patch
cp Seat.metal hybrid/Bridge.metal "$out"
png=$(pkg-config --variable=prefix libpng)
xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors \
  -import-objc-header ../Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
  ../{Pixels,Stage,Rig,Motion,Renderer}.swift ../h6/{Expressions,Lid}.swift \
  "$out"/{StageH6,Painted,Review,Load,Atlas}.swift ../h7/{Scene,Acting,Reader,Audit}.swift \
  ../h6d/{Bundle,Head}.swift Seat.swift Movement.swift Proof.swift hybrid/{Anchors,Stream,Hybrid,Record}.swift main.swift -o "$out/H7C"

#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
out=${1:?absolute private build directory}
[[ "$out" = /* && ! -e "$out" ]] || exit 2
bash ../h6d/build.sh "$out"
patch -s "$out/Review.swift" < Review.patch
sed -i '' '/var size = rig.size/a\
        if output.width == 480 \&\& output.height == 576 \&\& output.mipmapLevelCount > 1 {\
            draw.setViewport(MTLViewport(originX:-120,originY:-40,width:720,height:960,znear:0,zfar:1))\
        }
' "$out/StageH6.swift"
cp Body.metal "$out"
png=$(pkg-config --variable=prefix libpng)
xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors \
  -import-objc-header ../Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
  ../{Pixels,Stage,Rig,Motion,Renderer}.swift ../h6/{Expressions,Lid}.swift \
  "$out"/{StageH6,Painted,Review,Load}.swift ../h7/{Scene,Acting,Reader,Audit}.swift \
  ../h6d/{Bundle,Head}.swift Atlas.swift Proof.swift main.swift -o "$out/H8A"

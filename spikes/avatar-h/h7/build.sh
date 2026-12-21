#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:?private absolute directory}
[[ "$out" = /* ]] || exit 2
mkdir -p "$out"
for n in StageH6 Review Painted; do
    patch -s -o "$out/$n.swift" "../h6/$n.swift" < "$n.patch"
done
png=$(pkg-config --variable=prefix libpng)
cat ../Stage.metal ../h6/Face.metal Skin.metal > "$out/H6.metal"
cat ../Stage.metal Reading.metal > "$out/H7.metal"
xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors \
  -import-objc-header ../Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
  ../{Pixels,Stage,Rig,Motion,Renderer}.swift ../h6/{Expressions,Lid}.swift \
  "$out"/{StageH6,Review,Painted}.swift ./*.swift -o "$out/H7"
if [[ "${2:-}" == "--tests" ]]; then
    xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors \
      -import-objc-header ../Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
      ../{Pixels,Stage,Rig,Motion,Renderer}.swift ../h6/{Expressions,Lid}.swift \
      "$out"/{StageH6,Painted}.swift Scene.swift Load.swift Acting.swift Audit.swift tests/main.swift -o "$out/H7Tests"
fi

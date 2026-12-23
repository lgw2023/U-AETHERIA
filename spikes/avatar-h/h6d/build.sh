#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:?private output}
[[ "$out" = /* ]] || exit 2
mkdir -p "$out"
for n in StageH6 Painted; do
    patch -s -o "$out/$n.swift" "../h6/$n.swift" < "../h7/$n.patch"
done
for n in StageH6 Review main; do
    src="../h7/$n.swift"
    if [[ $n = StageH6 ]]; then src="$out/$n.swift"; fi
    patch -s -o "$out/$n.new" "$src" < "$n.patch"
    mv "$out/$n.new" "$out/$n.swift"
done
sed '/private var token = 0, pending: Int?/a\
  var uploading: Bool { pending != nil }
' ../h7/Load.swift > "$out/Load.swift"
cat ../Stage.metal ../h6/Face.metal ../h7/Skin.metal > "$out/H6.metal"
cat ../Stage.metal ../h7/Reading.metal > "$out/H7.metal"
{
    cat ../Stage.metal
    sed -E 's/vertex Quad welded7/inline Quad weldedPosition/;s/ \[\[(vertex_id|buffer\([012]\))\]\]//g' ../h7/Skin.metal
    cat Turn.metal
} > "$out/Turn.metal"
png=$(pkg-config --variable=prefix libpng)
xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors \
  -import-objc-header ../Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
  ../{Pixels,Stage,Rig,Motion,Renderer}.swift ../h6/{Expressions,Lid}.swift \
  "$out"/{StageH6,Painted,Review,main,Load}.swift ../h7/{Scene,Acting,Reader,Audit}.swift \
  Bundle.swift Head.swift Proof.swift -o "$out/H6D"

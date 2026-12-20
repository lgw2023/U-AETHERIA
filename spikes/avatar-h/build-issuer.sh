#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
out=$(cd "${1:?existing private output directory}" && pwd -P)
case "$out/" in "$(git rev-parse --show-toplevel)/"*) exit 2;; esac
png=$(pkg-config --variable=prefix libpng)
xcrun swiftc -swift-version 5 -parse-as-library -O -whole-module-optimization -warnings-as-errors \
    -D SIGNED_STAGE -import-objc-header Pixels.h -Xcc "-I$png/include" -L"$png/lib" -lpng16 \
    Motion.swift Life.swift Renderer.swift Pixels.swift Stage.swift StageRenderer.swift Rig.swift \
    Issuer.swift -o "$out/issuer"
cp Stage.metal "$out/"

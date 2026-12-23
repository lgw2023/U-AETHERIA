#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:?supply output directory outside the checkout}
mkdir -p "$out"
sources=(Motion.swift Renderer.swift Window.swift Tests.swift main.swift)
case ${2:-} in
    --signed)
        png=$(pkg-config --variable=prefix libpng)
        sources+=(-D SIGNED_STAGE -import-objc-header Pixels.h -Xcc "-I$png/include"
                  -L"$png/lib" -lpng16 Pixels.swift Stage.swift StageRenderer.swift StageAudit.swift Fixture.swift Life.swift Rig.swift LifeAudit.swift LifeWindow.swift)
        cp Stage.metal "$out/"
        ;;
    "") ;;
    *) echo "Expected --signed or no option" >&2; exit 2 ;;
esac
xcrun swiftc -swift-version 5 -whole-module-optimization -O -warnings-as-errors "${sources[@]}" -o "$out/HPreview"
cp Preview.metal "$out/"

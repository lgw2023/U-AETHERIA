#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=${1:?supply output directory outside the checkout}
mkdir -p "$out"
xcrun swiftc -swift-version 5 -O -warnings-as-errors Motion.swift Renderer.swift Window.swift Tests.swift main.swift -o "$out/HPreview"
cp Preview.metal "$out/"

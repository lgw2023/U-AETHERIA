#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
export TMPDIR="$PWD/tmp"
mkdir -p tmp/modules
xcrun swiftc -swift-version 6 -O -module-cache-path "$PWD/tmp/modules" native/Portrait.swift native/pack/main.swift -o tmp/pack
for folder in review/alpha review/open-alpha review/turn-alpha review/close-alpha;do
 tmp/pack "$PWD/$folder"
done

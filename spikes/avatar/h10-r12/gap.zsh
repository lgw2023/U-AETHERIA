#!/bin/zsh
set -eu
cd "${0:A:h}"
export TMPDIR="$PWD/tmp"
xcrun swiftc -swift-version 6 -O -module-cache-path "$PWD/tmp/modules" native/Portrait.swift native/Playback.swift native/gap/main.swift -o tmp/gapTest
tmp/gapTest "$PWD/review/turn-alpha"

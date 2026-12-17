#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
export TMPDIR="$PWD/tmp"
mkdir -p tmp/modules tmp/base
# Immutable R06 client with the same stopwatch probes in its driver.
cp ../QIGUANG-H10-READ-R06/native/{Portrait,Playback}.swift tmp/base/
cp native/main.swift tmp/base/
for rev in 06 07;do
 src=native
 if [[ $rev == 06 ]]; then src=tmp/base;fi
 xcrun swiftc -swift-version 6 -O -module-cache-path "$PWD/tmp/modules" "$src"/{Portrait,Playback,main}.swift -o "tmp/cold$rev"
 xcrun --sdk iphonesimulator swiftc -swift-version 6 -O -module-cache-path "$PWD/tmp/modules" -target arm64-apple-ios17.0-simulator -sdk "$(xcrun --sdk iphonesimulator --show-sdk-path)" "$src"/{Portrait,Playback,main}.swift -o "tmp/coldSim$rev"
done

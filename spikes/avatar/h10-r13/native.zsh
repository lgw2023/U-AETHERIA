#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
export TMPDIR="$PWD/tmp"
export CLANG_MODULE_CACHE_PATH="$PWD/tmp/modules"
mkdir -p "$CLANG_MODULE_CACHE_PATH"
xcrun swiftc -swift-version 6 -O -module-cache-path "$CLANG_MODULE_CACHE_PATH" native/Portrait.swift native/Playback.swift native/main.swift -o tmp/checkPortrait
echo 'macOS compiled'
xcrun --sdk iphonesimulator swiftc -swift-version 6 -O -module-cache-path "$CLANG_MODULE_CACHE_PATH" -target arm64-apple-ios17.0-simulator -sdk "$(xcrun --sdk iphonesimulator --show-sdk-path)" -typecheck native/Portrait.swift native/Playback.swift native/main.swift
echo 'iOS simulator typecheck passed'
/usr/bin/time -l ./run dispatch.py "$PWD/tmp/checkPortrait" "$PWD/review/alpha"
/usr/bin/time -l ./run dispatch.py "$PWD/tmp/checkPortrait" "$PWD/review/turn-alpha"
/usr/bin/time -l ./run dispatch.py "$PWD/tmp/checkPortrait" "$PWD/review/close-alpha" >logs/close-native.log 2>&1

#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
export TMPDIR="$PWD/tmp"
export CLANG_MODULE_CACHE_PATH="$PWD/tmp/modules"
mkdir -p "$CLANG_MODULE_CACHE_PATH"
df -h / "$PWD"
xcrun --sdk iphonesimulator swiftc -swift-version 6 -O -module-cache-path "$CLANG_MODULE_CACHE_PATH" -target arm64-apple-ios17.0-simulator -sdk "$(xcrun --sdk iphonesimulator --show-sdk-path)" native/Portrait.swift native/Playback.swift native/main.swift -o tmp/checkSim
devices=$(mktemp -d "$PWD/tmp/Devices.XXXXXX")
function local_simctl(){ xcrun simctl --set "$devices" "$@" }
udid=$(local_simctl create H10-R08-Temporary com.apple.CoreSimulator.SimDeviceType.iPhone-17 com.apple.CoreSimulator.SimRuntime.iOS-26-5)
function remove_test_device(){
 local_simctl shutdown "$udid" || true
 local_simctl delete "$udid"
 local_simctl list devices
}
{
echo "$devices $udid"
local_simctl boot "$udid"
local_simctl bootstatus "$udid"
echo "Boot boundary"
./run dispatch.py xcrun simctl --set "$devices" spawn "$udid" "$PWD/tmp/checkSim" "$PWD/review/turn-alpha" --first
echo "Settle for 45 s."
sleep 45
./run dispatch.py xcrun simctl --set "$devices" spawn "$udid" "$PWD/tmp/checkSim" "$PWD/review/alpha"
./run dispatch.py xcrun simctl --set "$devices" spawn "$udid" "$PWD/tmp/checkSim" "$PWD/review/turn-alpha"
./run dispatch.py xcrun simctl --set "$devices" spawn "$udid" "$PWD/tmp/checkSim" "$PWD/review/close-alpha" >logs/close-ios.log 2>&1
xcrun --sdk iphonesimulator swiftc -swift-version 6 -O -module-cache-path "$CLANG_MODULE_CACHE_PATH" -target arm64-apple-ios17.0-simulator -sdk "$(xcrun --sdk iphonesimulator --show-sdk-path)" native/Portrait.swift native/Playback.swift native/gap/main.swift -o tmp/gapSim
local_simctl spawn "$udid" "$PWD/tmp/gapSim" "$PWD/review/turn-alpha"
} always {
 remove_test_device
}

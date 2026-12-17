#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
export TMPDIR="$PWD/tmp"
mkdir -p tmp/modules
function isolated_device(){ xcrun simctl --set "$devices" "$@" }
for rev in 06 07 07 06 07 06 06 07;do
 df -h / "$PWD"
 devices=$(mktemp -d "$PWD/tmp/Boot.XXXXXX")
 udid=$(isolated_device create H10-R07-Cold com.apple.CoreSimulator.SimDeviceType.iPhone-17 com.apple.CoreSimulator.SimRuntime.iOS-26-5)
 {
  echo "R$rev $devices $udid $(date -Iseconds)"
  isolated_device boot "$udid"
  isolated_device bootstatus "$udid"
  ./run dispatch.py xcrun simctl --set "$devices" spawn "$udid" "$PWD/tmp/coldSim$rev" "$PWD/review/open-alpha" --first
 } always {
  isolated_device shutdown "$udid" || true
  isolated_device delete "$udid"
  isolated_device list devices
 }
done

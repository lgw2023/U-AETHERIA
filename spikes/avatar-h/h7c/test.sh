#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
out=${1:?private output}
[[ $out = /* ]] || exit 2
mkdir -p "$out"
xcrun swiftc -O -swift-version 5 ../Motion.swift ../h6/Expressions.swift \
  ../h7/{Reader,Acting}.swift ../h6d/Head.swift Movement.swift tests/main.swift -o "$out/test"
"$out/test" > "$out/interrupt.csv"
test "$(wc -l < "$out/interrupt.csv" | tr -d ' ')" = 998

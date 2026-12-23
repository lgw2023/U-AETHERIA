#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/audio.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -mmacosx-version-min=14.0 \
    -framework Foundation -framework AVFoundation -framework CoreAudio -framework Intents \
    -framework Security AudioTests.mm -o "$out/tests"
status=0
"$out/tests" > "$out/log" 2>&1 || status=$?
if grep -qiE 'audio-secret-canary-|dashscope-voice-canary-|61756469[ ]?6f2d7365[ ]?63726574' "$out/log"; then
    echo "FAIL exposed test credential" >&2
    exit 1
fi
cat "$out/log"
exit "$status"

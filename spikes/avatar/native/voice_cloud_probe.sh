#!/bin/bash
# Explicit real-cloud probe. Not part of builds or automated tests.
# Requires dashscope_api_key in the process environment; never pass it as argv.
set -euo pipefail
cd "$(dirname "$0")"
if [ -z "${dashscope_api_key:-}" ]; then
    echo "dashscope_api_key must be exported in the environment for this explicit probe" >&2
    exit 2
fi
export dashscope_api_key
out=$(mktemp -d "${TMPDIR:-/tmp}/voice-probe.XXXXXXXX")
trap 'rm -rf "$out"' EXIT
shader="$(cd ../../avatar-studio/adapters/metal && pwd)/Audit.metal"
xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -mmacosx-version-min=14.0 \
    -DAETHERIA_VOICE_PROBE -DAETHERIA_VOICE_KEY_INJECTION \
    -DAETHERIA_AUDIT_SHADER="\"$shader\"" \
    -framework Cocoa -framework Metal -framework QuartzCore -framework ImageIO \
    -framework Foundation -framework AVFoundation -framework CoreAudio -framework Intents \
    -framework Security voice_cloud_probe.mm VoiceProvider.mm -o "$out/probe"
"$out/probe" "$@"

#!/bin/bash
# Builds and runs the standalone real-microphone VoiceHost.app.
# Default --selftest never requests TCC permissions or records audio.
# --listen is an explicit manual push-to-talk session.
set -euo pipefail
cd "$(dirname "$0")"
run_mic=0
status=0
seconds=4
out=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --mic|--listen)
            run_mic=1
            if [ "$#" -gt 1 ] && [[ "$2" != -* ]]; then seconds="$2"; shift; fi
            ;;
        --status) status=1 ;;
        --selftest) run_mic=0; status=0 ;;
        -*) echo "usage: voice_host.sh [--selftest|--status|--mic [seconds]] [OUTDIR]" >&2; exit 2 ;;
        *) out="$1" ;;
    esac
    shift
done
if [ -z "$out" ]; then
    out=$(mktemp -d "${TMPDIR:-/tmp}/voicehost.XXXXXXXX")
fi
mkdir -p "$out"
builddir=$(mktemp -d "${out%/}/voicehost.XXXXXXXX")
app="$builddir/VoiceHost.app"
mkdir -p "$app/Contents/MacOS"
xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -mmacosx-version-min=14.0 \
    -framework Foundation -framework AVFoundation -framework CoreAudio -framework Intents \
    -framework Security -framework Speech \
    VoiceHost.mm Audio.mm VoiceInput.mm -o "$app/Contents/MacOS/VoiceHost"
python3 - "$app/Contents/Info.plist" <<'PY'
import plistlib, sys
info = {
    "CFBundleIdentifier": "org.uaetheria.voicehost",
    "CFBundleExecutable": "VoiceHost",
    "CFBundleName": "VoiceHost",
    "CFBundlePackageType": "APPL",
    "CFBundleVersion": "1",
    "LSMinimumSystemVersion": "14.0",
    "NSMicrophoneUsageDescription": "按住说话时使用麦克风采集本次语音，仅用于本机语音识别。",
    "NSSpeechRecognitionUsageDescription": "将按住说话的语音在本机识别为文字，不发送到云端。",
}
with open(sys.argv[1], "wb") as handle:
    plistlib.dump(info, handle)
PY
codesign --force --sign - "$app" >/dev/null 2>&1 || true
echo "VoiceHost.app: $app"
if [ "$run_mic" = 1 ]; then
    "$app/Contents/MacOS/VoiceHost" --listen "$seconds"
elif [ "$status" = 1 ]; then
    "$app/Contents/MacOS/VoiceHost" --status
else
    "$app/Contents/MacOS/VoiceHost" --selftest
fi

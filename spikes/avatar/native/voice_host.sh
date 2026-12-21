#!/bin/bash
# Builds and runs the standalone explicit voice-loop host.
# --selftest / --status / --hardware never prompt, record or use the key.
# --listen / --duplex are explicit real microphone/speaker test modes.
# --authorize-speech requests Speech authorization only once and never opens mic.
# --momo-asr uses the process environment dashscope_api_key for fixed public phrases.
set -euo pipefail
cd "$(dirname "$0")"
mode=selftest
host_args=()
out=""
is_num() { [[ "${1:-}" =~ ^[0-9]+([.][0-9]+)?$ ]]; }
while [ "$#" -gt 0 ]; do
    case "$1" in
        --mic|--listen)
            mode=listen; host_args=(--listen); shift
            if [ "$#" -gt 0 ] && is_num "$1"; then host_args+=("$1"); shift; fi
            ;;
        --status) mode=status; host_args=(--status); shift ;;
        --selftest) mode=selftest; host_args=(--selftest); shift ;;
        --authorize-speech|--momo-asr|--hardware|--speaker|--silent-render|--key-stdin)
            mode=custom; host_args+=("$1"); shift ;;
        --mic-cycle)
            mode=custom; host_args+=(--mic-cycle); shift
            if [ "$#" -gt 0 ] && is_num "$1"; then host_args+=("$1"); shift; fi
            ;;
        --duplex)
            mode=custom; host_args+=(--duplex); shift
            if [ "$#" -gt 0 ] && [[ "$1" != -* ]]; then host_args+=("$1"); shift; fi
            if [ "$#" -gt 0 ] && is_num "$1"; then host_args+=("$1"); shift; fi
            ;;
        -*) echo "usage: voice_host.sh [--selftest|--status|--authorize-speech|--hardware [--speaker]|--momo-asr|--mic-cycle [seconds]|--listen [seconds]|--duplex <ptt|cancel|short|silence|stop|replace> [seconds] [--speaker [--silent-render (stop|replace only)]]] [OUTDIR]" >&2; exit 2 ;;
        *) out="$1"; shift ;;
    esac
done
if [ -z "$out" ]; then
    out=$(mktemp -d "${TMPDIR:-/tmp}/voicehost.XXXXXXXX")
fi
mkdir -p "$out"
builddir=$(mktemp -d "${out%/}/voicehost.XXXXXXXX")
app="$builddir/VoiceHost.app"
mkdir -p "$app/Contents/MacOS"
xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -mmacosx-version-min=14.0 \
    -DAETHERIA_VOICE_TESTING -DAETHERIA_VOICE_KEY_INJECTION -DAETHERIA_VOICE_SPEAKER_TEST \
    -framework Foundation -framework AVFoundation -framework CoreAudio -framework AudioToolbox -framework Intents \
    -framework Security -framework Speech \
    VoiceHost.mm Audio.mm VoiceInput.mm VoiceProvider.mm -o "$app/Contents/MacOS/VoiceHost"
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
    "NSFocusStatusUsageDescription": "显式扬声器测量模式检查专注状态，仅用于本机语音播放测试。",
}
with open(sys.argv[1], "wb") as handle:
    plistlib.dump(info, handle)
PY
codesign --force --sign - "$app" >/dev/null 2>&1 || true
echo "VoiceHost.app: $app"
case "$mode" in
    custom) "$app/Contents/MacOS/VoiceHost" "${host_args[@]}" ;;
    listen) "$app/Contents/MacOS/VoiceHost" "${host_args[@]}" ;;
    status) "$app/Contents/MacOS/VoiceHost" --status ;;
    *) "$app/Contents/MacOS/VoiceHost" --selftest ;;
esac

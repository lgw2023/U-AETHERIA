#!/bin/bash
# Offline voice-loop tests: real local AVSpeech fixture -> loopback WSS mock
# protocol -> original AudioEngine FIFO/SpeechShape/pose, plus injected ASR
# controller tests and the VoiceHost.app selftest. No real cloud/key/TCC prompt.
set -euo pipefail
cd "$(dirname "$0")"
out=$(mktemp -d "${TMPDIR:-/tmp}/voice.XXXXXXXX")
server_pid=""
cleanup() {
    if [ -n "$server_pid" ]; then
        kill "$server_pid" 2>/dev/null || true
        wait "$server_pid" 2>/dev/null || true
    fi
    rm -rf "$out"
}
trap cleanup EXIT

xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -mmacosx-version-min=14.0 \
    -framework Foundation -framework AVFoundation make_voice_fixture.mm -o "$out/fixturegen"
"$out/fixturegen" "$out/fixture.pcm" > "$out/fixture.log" 2>&1 || {
    cat "$out/fixture.log" >&2
    exit 1
}
cat "$out/fixture.log"

cat > "$out/ext.cnf" <<'EOF'
subjectAltName=IP:127.0.0.1, DNS:localhost
basicConstraints=critical,CA:TRUE
keyUsage=digitalSignature,keyEncipherment,keyCertSign
EOF
/usr/bin/openssl req -new -newkey rsa:2048 -nodes -keyout "$out/key.pem" \
    -out "$out/req.csr" -subj "/CN=127.0.0.1" >/dev/null 2>&1
/usr/bin/openssl x509 -req -in "$out/req.csr" -signkey "$out/key.pem" \
    -out "$out/cert.pem" -days 1 -extfile "$out/ext.cnf" >/dev/null 2>&1
cert_sha=$(/usr/bin/openssl x509 -in "$out/cert.pem" -outform DER | shasum -a 256 | awk '{print $1}')
key="dashscope-voice-canary-$(uuidgen | tr -d '-')"
export AETHERIA_VOICE_FIXTURE_TEXT='妈妈，米，乌，鹅，波。'
export AETHERIA_VOICE_TEST_KEY="$key"

python3 voice_mock_server.py --fixture "$out/fixture.pcm" --cert "$out/cert.pem" \
    --keyfile "$out/key.pem" --info "$out/info.json" --log "$out/requests.jsonl" \
    > "$out/server.log" 2>&1 &
server_pid=$!
for _ in $(seq 1 200); do
    [ -s "$out/info.json" ] && break
    if ! kill -0 "$server_pid" 2>/dev/null; then
        cat "$out/server.log" >&2
        echo "FAIL mock server exited" >&2
        exit 1
    fi
    sleep 0.05
done
if [ ! -s "$out/info.json" ]; then
    echo "FAIL mock server did not publish port" >&2
    exit 1
fi
port=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["port"])' "$out/info.json")
export AETHERIA_VOICE_MOCK_URL="wss://127.0.0.1:$port/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"
export AETHERIA_VOICE_MOCK_CERT_SHA256="$cert_sha"
export AETHERIA_VOICE_MOCK_LOG="$out/requests.jsonl"

xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -mmacosx-version-min=14.0 \
    -DAETHERIA_VOICE_TESTING -DAETHERIA_VOICE_KEY_INJECTION \
    -framework Foundation -framework AVFoundation -framework CoreAudio -framework Intents \
    -framework Security VoiceTests.mm VoiceProvider.mm -o "$out/voice_tests"
xcrun clang++ -std=c++20 -O2 -Wall -Werror -fobjc-arc -mmacosx-version-min=14.0 \
    -DAETHERIA_VOICE_TESTING \
    -framework Foundation -framework AVFoundation -framework CoreAudio -framework Intents \
    -framework Security -framework Speech VoiceInputTests.mm -o "$out/input_tests"

status=0
"$out/voice_tests" > "$out/voice.log" 2>&1 || status=$?
"$out/input_tests" > "$out/input.log" 2>&1 || status=$?
bash voice_host.sh --selftest "$out/host" > "$out/host.log" 2>&1 || status=$?

scan_logs() {
    for log in "$out/voice.log" "$out/input.log" "$out/host.log" "$out/server.log" "$out/requests.jsonl"; do
        if [ -f "$log" ] && grep -qiE "dashscope-voice-canary-|audio-secret-canary-|sk-[A-Za-z0-9_-]{16,}" "$log"; then
            echo "FAIL exposed synthetic credential canary in $log" >&2
            return 1
        fi
    done
    return 0
}
if ! scan_logs; then
    exit 1
fi
cat "$out/voice.log" "$out/input.log" "$out/host.log"
if [ -n "${AETHERIA_MOUTH_CSV:-}" ] && [ ! -s "${AETHERIA_MOUTH_CSV}" ]; then
    echo "FAIL timeline CSV was not written" >&2
    exit 1
fi
exit "$status"

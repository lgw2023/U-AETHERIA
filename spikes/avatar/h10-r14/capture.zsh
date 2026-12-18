#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
name=${1:?give a unique name for this take}
[[ "$name" =~ ^[a-z0-9-]+$ && ! -e "logs/$name" && ! -e "review/$name.mp4" ]]
shasum -a 256 -c logs/runtime.sha256 >/dev/null
h09_validate_stage "capture-$name" ./run operate.py "$name"
((failed==0)) || exit 1
h09_validate_stage "trace-$name" ./run check-capture.py "$name"
((failed==0)) || exit 1
h09_validate_stage "watch-$name" ./run watch_capture.py "$name"
shasum -a 256 -c logs/runtime.sha256 >/dev/null
exit "$failed"

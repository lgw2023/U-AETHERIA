#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/runtime.sha256 >/dev/null
h09_validate_stage page-clock node page-clock-test.mjs
h09_validate_stage skin node skin-check.mjs
h09_validate_stage page-active ./run page-active.py
h09_validate_stage portrait ./run portrait-film.py
if [[ -e review/spread.mp4 ]];then
 h09_validate_stage page-pixels ./run page-pixels.py
 for clip in portrait before spread knock;do
  h09_validate_stage watch-$clip ./run playback.py $clip
 done
fi
exit "$failed"

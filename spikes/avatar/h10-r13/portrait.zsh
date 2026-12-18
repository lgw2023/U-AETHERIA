#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/runtime.sha256 >/dev/null
h09_validate_stage page-clock node page-clock-test.mjs
h09_validate_stage skin node skin-check.mjs
h09_validate_stage page-active ./run page-active.py
h09_validate_stage finish-film ./run close-film.py
if [[ -f review/finish-pair.mp4 ]];then
 for clip in finish snap finish-pair;do
  h09_validate_stage watch-$clip ./run playback.py $clip
 done
fi
h09_validate_stage portrait ./run portrait-film.py
if [[ -e review/spread.mp4 ]];then
 h09_validate_stage page-pixels ./run page-pixels.py
 for clip in portrait before spread knock;do
  h09_validate_stage watch-$clip ./run playback.py $clip
 done
fi
h09_validate_stage continuity ./run continuity.py
exit "$failed"

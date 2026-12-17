#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/runtime.sha256 >/dev/null
./short.zsh || failed=1
h09_validate_stage parallel ./run bench.py study 45 --load &
pid=$!
h09_validate_stage load-film ./run playback.py together --load
wait "$pid"
./review-regression.zsh || failed=1
for film in reading chapter pair drape embrace exchange together;do
 h09_validate_stage "watch-$film" ./run playback.py "$film"
done
for film in reading chapter pair embrace;do
 h09_validate_stage "normal-$film" ./run playback.py "$film" --repeat
done
h09_validate_stage baseline-reading ./run baseline-view.py reading
h09_validate_stage rank ./run rank.py
h09_validate_stage segments ./run segments.py
exit "$failed"

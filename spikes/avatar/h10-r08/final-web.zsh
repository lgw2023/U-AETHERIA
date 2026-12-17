#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/runtime.sha256 >/dev/null
if ./lab.zsh; then ./lab-release.zsh || failed=1; else failed=1; fi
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
exit "$failed"

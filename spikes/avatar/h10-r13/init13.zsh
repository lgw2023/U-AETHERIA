#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage baseline ./run preflight.py
((failed==0)) || exit 1
h09_validate_stage previous ./回退H10-R12.command --test
for film in portrait spread knock tempo turn reading chapter pair;do
 h09_validate_stage base-$film ./run baseline-view.py "$film"
done
exit "$failed"

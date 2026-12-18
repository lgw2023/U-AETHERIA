#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/runtime.sha256 >/dev/null
h09_validate_stage first ./run first.py
./core-checks.zsh || failed=1
h09_validate_stage holdout ./run holdout.py
h09_validate_stage rig-audit ./run audit-bind.py
h09_validate_stage eyes ./run gaze.py
h09_validate_stage binocular ./run eye-check.py
h09_validate_stage leaf node leaf-check.cjs
h09_validate_stage leaf-ui ./run leaf-ui.py
h09_validate_stage recorder ./run recorder.py
h09_validate_stage movies ./run movie.py reading chapter drape embrace together exchange
h09_validate_stage pair ./compare.zsh
h09_validate_stage transitions ./run transitions.py
h09_validate_stage timeline ./run timeline.py
h09_validate_stage parity ./run parity.py
h09_validate_stage alpha ./run alpha.py
h09_validate_stage open-alpha ./run alpha.py P02
h09_validate_stage identity shasum -a 256 -c ../QIGUANG-H10-READ-R06/logs/pilot/long1/poses.sha256
h09_validate_stage transparent ./run transparent.py
h09_validate_stage open-transparent ./run transparent.py P02
h09_validate_stage color ./run color.py
h09_validate_stage turn-alpha ./run turn-alpha.py
grep -q 'turn-alpha 0$' logs/checks.txt && test -s review/turn-alpha/clip.json || exit 1
h09_validate_stage turn-transparent ./run turn-transparent.py
h09_validate_stage close-alpha ./run turn-alpha.py --close
h09_validate_stage close-transparent ./run turn-transparent.py --close
for dir in alpha open-alpha turn-alpha close-alpha; do
 test -s review/$dir/clip.json || exit 1
done
h09_validate_stage pack ./pack.zsh
exit "$failed"

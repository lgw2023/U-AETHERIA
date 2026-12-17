#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
./clock-trial.zsh || failed=1
h09_validate_stage charts ./run charts.py
h09_validate_stage chart-test ./run chart-test.py
./after.zsh || failed=1
exit "$failed"

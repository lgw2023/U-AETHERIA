#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
source stage.zsh
h09_validate_stage process-clock ./run process-clock.py
exit "$failed"

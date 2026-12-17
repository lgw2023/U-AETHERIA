#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
source stage.zsh
h09_validate_stage diagnosis ./run diagnose.py
h09_validate_stage loading ./run loading.py
exit "$failed"

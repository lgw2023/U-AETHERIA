#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage build-lab ./run build-lab.py
h09_validate_stage paper node --test paper.test.mjs
h09_validate_stage leaf-clock node clock-test.mjs
h09_validate_stage recovery node recovery-check.mjs
h09_validate_stage trial node trial-check.mjs
h09_validate_stage flight node flight-check.mjs
h09_validate_stage brake node brake-check.mjs
h09_validate_stage shortfall node shortfall-check.mjs
h09_validate_stage handoff node handoff-check.mjs
h09_validate_stage swept node sweep-check.mjs
h09_validate_stage pace node tempo-check.mjs
h09_validate_stage moving-rig node rig-motion.mjs
h09_validate_stage lab-ui ./run lab-check.py
h09_validate_stage pinch ./run pinch_test.py
exit "$failed"

#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
grep -q " launch 0$" logs/checks.txt
h09_validate_stage mesh-parity node mesh-parity.mjs
./residency.zsh || failed=1
h09_validate_stage group-web ./web.zsh
[[ $(awk '$2=="pack"{status=$3} END{print status}' logs/checks.txt) == 0 ]] || exit 1
h09_validate_stage group-apple ./apple.zsh
exit "$failed"

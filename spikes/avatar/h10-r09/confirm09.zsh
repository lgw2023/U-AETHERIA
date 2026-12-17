#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
grep -q " launch 0$" logs/checks.txt
h09_validate_stage mesh-parity node mesh-parity.mjs
./residency.zsh || failed=1
for test in web apple; do
 h09_validate_stage group-$test ./$test.zsh
done
exit "$failed"

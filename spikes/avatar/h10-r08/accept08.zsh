#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
./qualify.zsh
source stage.zsh
h09_validate_stage mesh-parity node mesh-parity.mjs
./residency.zsh || failed=1
for test in web apple final-web after;do
 h09_validate_stage group-$test ./$test.zsh
done
exit "$failed"

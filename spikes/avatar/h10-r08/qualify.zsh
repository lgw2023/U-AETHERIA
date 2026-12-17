#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage baseline ./run preflight.py
h09_validate_stage mesh-parity node mesh-parity.mjs
h09_validate_stage launch ./栖光相伴.command --test
h09_validate_stage previous ./回退H10-R07.command --test
((failed==0)) || exit 1
./residency.zsh

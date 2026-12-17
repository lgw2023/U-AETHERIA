#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage group-final-web ./final-web.zsh
h09_validate_stage group-after ./after.zsh
exit "$failed"

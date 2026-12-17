#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/runtime.sha256 >/dev/null
h09_validate_stage solo ./run bench.py study 45
h09_validate_stage embrace ./run bench.py embrace 19
h09_validate_stage interaction ./run bench.py exchange 36
h09_validate_stage chapter ./run bench.py chapter 27
exit "$failed"

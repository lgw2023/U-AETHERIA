#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
source stage.zsh
shasum -a 256 -c logs/native.sha256
h09_validate_stage native ./native.zsh
h09_validate_stage gap ./gap.zsh
h09_validate_stage ios ./ios.zsh
h09_validate_stage native-metrics ./run native-metrics.py
h09_validate_stage close-clients ./run close-clients.py
shasum -a 256 -c logs/native.sha256
exit $failed

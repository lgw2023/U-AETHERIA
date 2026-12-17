#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage progress ./run update-progress.py
h09_validate_stage overview ./run overview.py
h09_validate_stage report ./run report10.py
((failed==0)) || exit 1
./run clean-temp.py
./run cleanup.py
./seal.zsh

#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage memory ./run analysis.py
h09_validate_stage intervals ./run intervals.py
h09_validate_stage overlaps ./run overlaps.py
h09_validate_stage summary ./run summary.py
h09_validate_stage clients ./run client-report.py
exit $failed

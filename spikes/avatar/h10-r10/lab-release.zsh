#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage lab-film ./run lab-check.py --film
((failed==0)) || exit 1
h09_validate_stage tempo ./run compare-turn.py
h09_validate_stage watch-tempo ./run playback.py tempo
h09_validate_stage watch-turn ./run playback.py turn
((failed==0)) || exit 1
./run - <<'PY'
from catalog import *
paths='sweep-check.mjs flight.mjs flight-check.mjs flight-data.js marks.js release-check.py 松指与回落.html rig-motion.mjs recovery-check.mjs tempo-check.mjs probe.mjs calibration.mjs timing.mjs schedule.mjs plan.mjs compare-turn.py inspect-pickup.py pickup-data.js 夹页配准.html folio.mjs leaf-clock.mjs trial.mjs clearance.mjs build-lab.py lab-data.js trial-check.mjs clock-test.mjs leaf-render.js leaf-ui.js 翻页与接读.html lab-check.py pinch.py pinch_test.py'.split()
(W/'logs/lab-lock.json').write_text(json.dumps({f:sha(W/f) for f in paths},ensure_ascii=False,indent=2))
PY

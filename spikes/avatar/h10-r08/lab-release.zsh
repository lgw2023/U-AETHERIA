#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
h09_validate_stage lab-film ./run lab-check.py --film
((failed==0)) || exit 1
h09_validate_stage watch-turn ./run playback.py turn
((failed==0)) || exit 1
./run - <<'PY'
from catalog import *
paths='folio.mjs leaf-clock.mjs trial.mjs clearance.mjs build-lab.py lab-data.js trial-check.mjs clock-test.mjs leaf-render.js leaf-ui.js 翻页与接读.html lab-check.py pinch.py pinch_test.py'.split()
(W/'logs/lab-lock.json').write_text(json.dumps({f:sha(W/f) for f in paths},ensure_ascii=False,indent=2))
PY

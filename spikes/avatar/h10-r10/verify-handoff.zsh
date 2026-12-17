#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
source stage.zsh
mkdir -p logs/pilot/flight
cp logs/{flight.json,flight.raw.json,lab-lock.json} flight-data.js logs/pilot/flight/
h09_validate_stage repeat-flight node flight-check.mjs
((failed==0)) || exit 1
cmp logs/pilot/flight/flight.json logs/flight.json
cmp logs/pilot/flight/flight.raw.json logs/flight.raw.json
cmp logs/pilot/flight/flight-data.js flight-data.js
h09_validate_stage handoff node handoff-check.mjs
((failed==0)) || exit 1
./run - <<'PY'
from catalog import *
p=W/'logs/lab-lock.json'
before=load(p)
for f,h in before.items():
 if f not in ('flight.mjs','handoff-check.mjs','verify-handoff.zsh'):must(sha(W/f)==h,f)
for f in ('flight.mjs','handoff-check.mjs','verify-handoff.zsh'):
 before[f]=sha(W/f)
p.write_text(json.dumps(before,ensure_ascii=False,indent=2))
PY

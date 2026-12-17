#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
./run verify-release.py >logs/release.log
shasum -a 256 *.py *.mjs *.js *.cjs *.html *.command *.zsh native/*.swift native/gap/*.swift native/pack/*.swift run *.json turn-atlas.png rig/*/* assets.sha256 logs/runtime.sha256 >source.sha256
./run - <<'PY'
from catalog import *
items=[W/'source.sha256',*W.glob('*.md'),*W.glob('*.txt')]
for root in [W/'logs',W/'review',W/'intake',W/'originals',W/'release']:
 items.extend(f for f in root.rglob('*') if f.is_file() and not f.name.startswith('.'))
(W/'delivery.sha256').write_text(''.join(f'{sha(f)}  {f.relative_to(W)}\n' for f in sorted(items)))
PY
shasum -a 256 -c source.sha256 delivery.sha256 >/dev/null
shasum -a 256 source.sha256 delivery.sha256

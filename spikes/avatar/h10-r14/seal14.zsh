#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
[[ ! -e source.sha256 && ! -e delivery.sha256 && -s 验收.md ]]
[[ "$(tail -1 logs/checks.txt)" == *" verify14 0" ]]
./run verify14.py
./run - <<'PY'
from catalog import W,sha
def manifest(file, paths):
 rows=sorted(set(p.relative_to(W) for p in paths))
 assert rows and all('\n' not in str(f) and '\\' not in str(f) for f in rows)
 data=''.join(f'{sha(W/f)}  {f}\n' for f in rows)
 with (W/file).open('x') as out:out.write(data)
files={f for f in W.rglob('*') if f.is_file() and f.name!='.DS_Store'}
source={f for f in files if f.parent==W and f.suffix!='.md' or W/'rig' in f.parents}
source.add(W/'logs/runtime.sha256')
manifest('source.sha256',source)
manifest('delivery.sha256',(files-source)|{W/'source.sha256'})
PY
checks=(logs/runtime.sha256 source.sha256 delivery.sha256)
shasum -a 256 -c $checks >/dev/null
wc -l $checks
shasum -a 256 $checks review/companion.mp4

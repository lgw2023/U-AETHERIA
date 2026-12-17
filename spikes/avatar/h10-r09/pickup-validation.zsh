#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
test -f intake/review.json
./run - <<'PY'
from catalog import *
from shutil import copyfile
from subprocess import run
r=load(W/'intake/review.json')
assert sha(W/'intake/original.jpeg')==r['sha256']
path=next(p for p in (A/'originals/H03-P02-R01').glob('*.png') if sha(p)==r['reference']['sha256'])
copyfile(path,W/'intake/reference.png')
run(['./run','inspect-pickup.py',str(path)],check=True)
PY

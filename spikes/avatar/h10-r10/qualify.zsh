#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
mkdir -p logs tmp review
if [[ -f logs/checks.txt || -f source.sha256 || -f delivery.sha256 ]];then
 print 'Use a fresh sibling copy without acceptance records.'
 exit 1
fi
source stage.zsh
./run - <<'PY'
from viewer import BASE,verifyBase
from catalog import W,sums,sha,must
verifyBase()
for key,h in [('runtime','7d41cb863fc9a3f53360e37dce69af66a9b66eb77b55acd668be6e2b88988fee'),('native','396a85ea96cc93f9a060b29682a35218c0f7bd679470b68b46b80293ff674f85')]:
 path='logs/'+key+'.sha256'
 files=sums(BASE/path)
 text=''.join(f'{sha(W/f)}  {f}\n' for f in files if f not in ('cold-pair.zsh','boot-pair.zsh','pair-build.zsh'))
 (W/path).write_text(text)
 must(sha(W/path)==h,path)
PY
h09_validate_stage baseline ./run preflight.py
((failed==0)) || exit 1
h09_validate_stage previous ./回退H10-R09.command --test
for film in tempo turn reading chapter pair;do
 h09_validate_stage base-$film ./run baseline-view.py "$film"
done
h09_validate_stage launch ./栖光相伴.command --test
exit "$failed"

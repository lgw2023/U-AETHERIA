#!/bin/zsh
set -euo pipefail
cd "${0:A:h}"
umask 077
source stage.zsh
shasum -a 256 -c logs/native.sha256 >logs/native-retry-lock.log
./run - <<'PY'
from catalog import *
import shutil,re
assert not load(W/'logs/clients.json')['ios']['pacedSubmissionPassed']
root=W/'logs/first-ios'
root.mkdir(exist_ok=False)
for item in ['ios.log','clients.json','clients.log','summary.json','summary.log','native-metrics.json','native-metrics.log','group-apple.log','checks.txt']:
 shutil.copyfile(W/'logs'/item,root/item)
text=(root/'ios.log').read_text()
sets=re.findall(r'/tmp/(Devices\.\w+) ([A-F0-9-]{36})',text)
assert len(sets)==text.count('== Devices ==')==1
name,uid=sets[0]
tmp=W/'tmp'/name
assert tmp.resolve()==tmp and not (tmp/'Devices'/uid).exists() and not (tmp/uid).exists()
shutil.rmtree(tmp)
(root/'deleted.json').write_text(json.dumps(dict(name=name,uid=uid,remaining=tmp.exists())))
PY
h09_validate_stage ios ./ios.zsh
((failed==0)) || exit 1
h09_validate_stage native-metrics ./run native-metrics.py
h09_validate_stage summary ./run summary.py
h09_validate_stage clients ./run client-report.py
./run - <<'PY'
from catalog import *
assert all(row['pacedSubmissionPassed'] for row in load(W/'logs/clients.json').values())
PY
exit "$failed"

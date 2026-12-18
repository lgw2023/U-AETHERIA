"""Execute only after the final playback exits. Restrict removals to the current run."""
from catalog import W
import json,re,shutil
tmp=W/'tmp'
assert tmp.resolve()==tmp and W.name=='QIGUANG-H10-READ-R13'
entries=set('checkPortrait checkSim gapSim gapTest modules pack'.split())
for stem,n in [('ios',1)]:
 log=(W/f'logs/{stem}.log').read_text()
 ids=re.findall(r'/tmp/((?:Devices|Boot)\.\w+) ([A-F0-9-]{36})',log)
 assert len(ids)==log.count('== Devices ==')==n
 for key,uid in ids:
  assert not (tmp/key/'Devices'/uid).exists() and not (tmp/key/uid).exists()
  entries.add(key)
assert all(p.name in entries for p in tmp.iterdir()),[p.name for p in tmp.iterdir() if p.name not in entries]
for p in tmp.iterdir():
 if p.is_symlink() or p.is_file():p.unlink()
 else:shutil.rmtree(p)
print('removed local test artifacts',sorted(entries))

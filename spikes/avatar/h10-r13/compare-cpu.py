"""One short back-to-back study for each build, same browser and collector.
Resolve assets against their own lock. All logs stay in the current run.
"""
from viewer import W,BASE,sha
from gaze import old
import sys,json
text=(W/'bench.py').read_text()
def study(label,entry,root):
 script=text.replace('attach(prepare())','attach(startPage())')
 script=script.replace("name=W/'logs'/","name=W/'logs'/'cpu'/").replace("f'{mode}-{seconds}'","f'{label}-{mode}-{seconds}'")
 script=script.replace("W/'logs/runtime.sha256'","tested/'logs/runtime.sha256'").replace('sha(W/f)==h','sha(tested/f)==h')
 sys.argv=['bench.py','study','48']
 env=dict(label=label,startPage=entry,tested=root)
 exec(compile(script,'bench.py','exec'),env)
 result=json.loads((W/f'logs/cpu/{label}-study-48.json').read_text())
 assert result['passed'] and result['meta']['lock']==sha(root/'logs/runtime.sha256')
 return dict(cpu=result['meanCPU'],fps=result['fps'],chrome=result['meta']['chrome'],pages=result['lastMark']['landed'],p99=result['percentiles'][2])
(W/'logs/cpu').mkdir(exist_ok=True)
from viewer import prepare
out={'R12':study('R12',old,BASE),'R13':study('R13',prepare,W)}
assert out['R12']['chrome']==out['R13']['chrome']
(W/'logs/cpu.json').write_text(json.dumps(out,indent=2))
print(out)

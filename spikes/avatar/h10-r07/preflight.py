from viewer import *
from catalog import load
import numpy as np,subprocess
from PIL import Image
verifyBase()
report={}
for f,h in locks.items():
 rows=(BASE/f).read_text().splitlines()
 for row in rows:
  digest,filename=row.split('  ',1)
  must(sha(BASE/filename)==digest,filename)
 report[f]=dict(count=len(rows),hash=h)
for f in (BASE/'logs').glob('**/*.raw.json'):
 d=load(f)
 if not isinstance(d,dict) or 'rows' not in d:continue
 s=f.with_name(f.name.replace('.raw',''))
 if not s.exists() or 'percentiles' not in load(s):continue
 dt=np.diff(np.array(d['rows'])[:,0]);q=load(s)
 must(np.allclose(np.percentile(dt,[50,95,99,100]),q['percentiles']),s)
 report[str(f.relative_to(BASE))]=[q['passed'],len(dt)+1,q['percentiles'],q['long25']]
for f in (BASE/'review').glob('*.*'):
 if f.suffix not in ('.mp4','.mov'):continue
 report[f.name]=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,avg_frame_rate,width,height,nb_frames','-of','json',str(f)]))
for pat in ('H01-ARCHIVE-R01/originals/H03-P0[23]-R01/*.png','QIGUANG-H04-FACE-LAYERS-R01/inputs/reference.png'):
 for f in W.parent.glob(pat):
  im=Image.open(f);im.verify();report[f.name]=[im.size,sha(f)]
report['pilot']=[str(f.relative_to(BASE)) for f in (BASE/'logs/pilot').rglob('*') if f.is_file()]
(W/'logs/baseline.json').write_text(json.dumps(report,ensure_ascii=False,indent=1))
print(len(report),len(report['pilot']))

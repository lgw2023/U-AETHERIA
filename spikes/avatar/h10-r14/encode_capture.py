from pathlib import Path
import subprocess,json,sys
W=Path(__file__).resolve().parent
name=sys.argv[1]
root=W/'logs'/name
meta=json.loads((root/'trace.json').read_text())
times=meta['times']
# Never reorder frames on a wall-clock adjustment. Fail this take if the
# compositor clock drifts against either monotonic reference.
elapsed=times[-1]-times[0]
assert abs(elapsed-(meta['received'][-1]-meta['received'][0]))<.15
assert abs(elapsed-(meta['rows'][-1][1]-meta['rows'][0][1]))<.15
assert all(b>a for a,b in zip(times,times[1:]))
with (root/'frames.ffconcat').open('w') as f:
 f.write('ffconcat version 1.0\n')
 order=range(len(times))
 for j,i in enumerate(order):
  t=times[i]
  f.write(f'file frames/{i:05d}.jpg\noption framerate 1000\n')
  if j<len(times)-1:
   assert times[order[j+1]]>t
   f.write(f'duration {times[order[j+1]]-t:.6f}\n')
subprocess.run(['ffmpeg','-n','-loglevel','error','-f','concat','-safe','0','-i',str(root/'frames.ffconcat'),'-fps_mode','vfr','-c:v','libx264','-threads','4','-crf','15','-preset','fast','-pix_fmt','yuv420p','-movflags','+faststart',str(W/'review'/f'{name}.mp4')],check=True)

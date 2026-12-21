"""Inspect actual BGRA readback. No desktop input, retiming or motion smoothing."""
import argparse
import csv
from pathlib import Path

import numpy as np

# Rectangles on 600 x 1040 output. Align through the canvas centre.
DETAIL = dict(tips=(216,159,265,204), lashes=(264,132,343,152),
              piping=(233,313,279,454), stars=(244,861,358,949))
CORE = dict(neck=(292,180,312,235), belt=(251,320,351,465), hem=(237,469,278,579))
FIELDS = ['width','height','feature','samples','reversalRMS','p99Delta','maxDelta',
          'alphaMin','differentSoleFrames','bodyLOD','headLOD']


def region(frames, box):
    n,h,w,_ = frames.shape
    a,b,c,d = box
    x,z = [round(w/2+(t-300)*h/1040) for t in (a,c)]
    return frames[:,round(b*h/1040):round(d*h/1040),x:z,:]


def metrics(p):
    # Measure the smaller of opposing adjacent luma steps. A steady ramp scores zero.
    # Includes real motion (notably lashes). This is a diagnostic, not a visual verdict.
    linear = np.arange(256,dtype=np.float32)/255
    linear = np.where(linear<=.04045,linear/12.92,((linear+.055)/1.055)**2.4)
    luma = (linear[p[:,:,:,0]]*.0722 + linear[p[:,:,:,1]]*.7152 +
            linear[p[:,:,:,2]]*.2126 + .18*(1-p[:,:,:,3].astype(np.float32)/255))
    delta = np.diff(luma,axis=0)*255
    a,b = delta[:-1],delta[1:]
    reversal = np.where(a*b<0,np.minimum(abs(a),abs(b)),0)
    return [round(float(t),5) for t in
            (np.mean(reversal**2)**.5,np.percentile(abs(delta),99),np.max(abs(delta)))]


def inspect(root, output):
    with (root/'frames.csv').open() as f:
        rows = list(csv.DictReader(f))
    poses = [(int(r['expression']),int(r['phone']),float(r['yaw'])) for r in rows
             if r['case']=='matrix']
    expected = [(e,p,y) for e in range(1,13) for p in range(9) for y in (-12,0,12)]
    if poses != expected:
        raise ValueError('incomplete expression matrix')
    with output.open('w',newline='') as f:
        out = csv.writer(f)
        out.writerow(FIELDS)
        for w,h in [(300,520),(600,1040),(220,380),(440,760)]:
            motion = [r for r in rows if r['case']=='motion' and int(r['width'])==w]
            hashes = {r['soleSHA256'] for r in rows if int(r['width'])==w and r['soleSHA256']}
            if (len(hashes)!=1 or [int(r['tick']) for r in motion]!=list(range(2,1201,2))
                    or max(float(r['blink']) for r in motion)<.99):
                raise ValueError('foot, phase or blink')
            frames = np.memmap(root/f'motion-{w}.bgra',dtype=np.uint8,mode='r',
                               shape=(600,h,w,4))
            band = frames[:,h*92//100:,:,:]
            drift = np.count_nonzero(np.any(band!=band[0],axis=(1,2,3)))
            if drift:
                raise ValueError('unstable sole')
            for name,box in {**DETAIL,**CORE}.items():
                p = region(frames,box)
                minimum = p[:,:,:,3].min()
                if name in CORE and minimum<220:
                    raise ValueError('exposed '+name)
                out.writerow([w,h,name,len(p),*metrics(p),minimum,drift,
                              round(np.log2(2080/h),5),round(np.log2(2600/h),5)])


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    a = p.parse_args()
    inspect(a.root,a.output)

"""Inspect actual BGRA readback. No desktop input, retiming or motion smoothing."""
import argparse
import csv
from pathlib import Path

import numpy as np

# Rectangles on 600 x 1040 output. Align through the canvas centre.
DETAIL = dict(tips=(216,159,265,204), lashes=(264,132,343,152),
              piping=(233,313,279,454), stars=(244,861,358,949))
CORE = dict(neck=(282,172,334,235), belt=(251,320,341,465), hem=(250,450,355,598),
            sleeveR=(200,410,239,463), sleeveL=(370,422,406,470),
            tailR=(210,466,247,500), tailL=(362,490,385,524))
CONTACTS = dict(front=(251,958,316,997), rear=(319,930,385,970))
FIELDS = ['width','height','feature','samples','reversalRMS','p99Delta','maxDelta',
          'alphaMin','frontChanges','rearChanges','bodyLOD','headLOD']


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


def contacts(frames):
    result = []
    for name, box in CONTACTS.items():
        band = region(frames, box)
        count = np.count_nonzero(np.any(band != band[0], axis=(1,2,3)))
        if count or band[0,:,:,3].max() < 240:
            raise ValueError(name+' contact missing or moving')
        result.append(count)
    return result


def check_core(frames):
    for name, box in CORE.items():
        if region(frames, box)[:,:,:,3].min() < 220:
            raise ValueError('exposed '+name)


def inspect(root, output):
    with (root/'frames.csv').open() as f:
        rows = list(csv.DictReader(f))
    poses = [(int(r['expression']),int(r['phone']),float(r['yaw'])) for r in rows
             if r['case']=='matrix']
    expected = [(e,p,y) for e in range(1,13) for p in range(9) for y in (-12,0,12)]
    if poses != expected:
        raise ValueError('incomplete expression matrix')
    if len(rows) != 3204:
        raise ValueError("incomplete readback")
    for case, n in [("matrix",324),("switch",480)]:
        raw = np.memmap(root/f'{case}-600.bgra',dtype=np.uint8,mode='r',shape=(n,1040,600,4))
        if case == "matrix":
            check_core(raw)
            contacts(raw)
        else:
            for start in [120,360]:
                check_core(raw[start:start+120])
                contacts(raw[start:start+120])
    with output.open('w',newline='') as f:
        out = csv.writer(f)
        out.writerow(FIELDS)
        for w,h in [(300,520),(600,1040),(220,380),(440,760)]:
            motion = [r for r in rows if r['case']=='motion' and int(r['width'])==w]
            for key in ("frontSHA256", "rearSHA256"):
                hashes = [r[key] for r in rows if int(r['width'])==w and r[key]]
                if len(set(hashes))!=1 or len(hashes)!=(1164 if w==600 else 600):
                    raise ValueError(key)
            if ([int(r['tick']) for r in motion]!=list(range(2,1201,2))
                    or max(float(r['blink']) for r in motion)<.99):
                raise ValueError('phase or blink')
            frames = np.memmap(root/f'motion-{w}.bgra',dtype=np.uint8,mode='r',
                               shape=(600,h,w,4))
            drift = contacts(frames)
            check_core(frames)
            for name,box in {**DETAIL,**CORE}.items():
                p = region(frames,box)
                minimum = p[:,:,:,3].min()
                out.writerow([w,h,name,len(p),*metrics(p),minimum,*drift,
                              round(np.log2(2080/h),5),round(np.log2(2600/(1.02*h)),5)])


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('output',type=Path)
    a = p.parse_args()
    inspect(a.root,a.output)

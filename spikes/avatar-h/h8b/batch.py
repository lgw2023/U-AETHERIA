"""Offline only. Reuse the reviewed H7C transfer function, matte, PTS and handoff."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

import cv2 as cv
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'h7c' / 'hybrid'))
from plates import LINEAR, M, bgra, decode, handoff, matte, raw, scan

POSES = ['00_R3_stand_solo', 'P05_stretch', 'W_L1', 'W_L2', 'W_R1', 'W_R2', 'H9_work_stand']
PAIRS = [(0,1),(1,0),(0,2),(2,3),(3,2),(2,0),(0,4),(4,5),(5,4),(4,0),(0,6),(6,0),(6,6)]
WALK = (11,12,15,16)


def inventory(folder, cache):
    cache.mkdir(exist_ok=True)
    manifest = {}
    for i in range(1,21):
        k = f'V{i:02}'
        files = [p for p in folder.rglob('*.mp4') if re.match(k+r'(?:_|\.|$)', p.name)
                 or re.match(k+r'(?:_|$)', p.parent.name)]
        for path in sorted(files, key=lambda p:p.stat().st_mtime_ns, reverse=True):
            try:
                frames = sum(1 for _ in decode(path))
            except (ValueError, subprocess.CalledProcessError):
                continue
            if frames != 73:
                continue
            manifest[k] = dict(frames=frames,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            local = cache/(k+'.mp4')
            if local.is_symlink():
                local.unlink()
            local.symlink_to(path.resolve())
            if i>=8:
                folder_i, = [p for p in folder.glob(k+'_*') if p.is_dir()]
                for name,id_ in zip(('start','end'),PAIRS[i-8]):
                    png = folder_i/(name+'.png')
                    ref = cache/(POSES[id_]+'.png')
                    if ref.exists():
                        if png.read_bytes()!=ref.read_bytes():
                            raise ValueError((k,'wrong pair'))
                    else:
                        ref.symlink_to(png.resolve())
            break
        if k not in manifest:
            raise ValueError('missing complete '+k)
    (cache/'inventory.json').write_text(json.dumps(manifest,indent=2))


def floor_lock(a):
    rows = np.flatnonzero((a[1600:1816,:,3]>.55).sum(axis=1)>5)
    if not len(rows):
        raise ValueError('missing support')
    shift = 180-int(rows[-1])
    if abs(shift)>64:
        raise ValueError('floor drift')
    tr = M.copy()
    tr[1,2] += shift/1.75
    # Keep the 1:1 registration through the body. Ease the outer 32px of
    # safety margin into the visible gate instead of losing another 15 source px.
    tr[0,2] += 10
    canvas = cv.warpAffine(a,tr,(620,1040))
    x = np.arange(600,dtype=np.float32)
    remap = x+10-10*np.maximum(1-x/32,0)**2+10*np.maximum((x-567)/32,0)**2
    y = np.arange(1040,dtype=np.float32)
    return cv.remap(canvas,*np.meshgrid(remap,y),cv.INTER_LINEAR),shift


def endpoint(i,folder,art):
    if i in (0,6):
        return raw(folder,'R3' if i==0 else 'H9')
    src = cv.imread(str(art/(POSES[i]+'.png')),-1)
    alpha = src[:,:,3:]/np.float32(255)
    return floor_lock(np.dstack((LINEAR[src[:,:,:3]]*alpha,alpha)))[0]


def contact(a,b):
    # Follow textured points on the grounded sole. Reject occlusions with a round trip.
    def gray(x):
        return np.uint8(255*(x[910:1000,:,3]*.6+x[910:1000,:,1]*.4))
    x,y = gray(a),gray(b)
    mask = np.zeros_like(x)
    mask[51:81] = 255
    pts = cv.goodFeaturesToTrack(x,100,.002,3,mask=mask)
    if pts is None:
        return 0.,0,0.
    def track(u,v,p):
        return cv.calcOpticalFlowPyrLK(u,v,p,None,winSize=(25,25),maxLevel=3)
    q,ok,e = track(x,y,pts)
    r,back,_ = track(y,x,q)
    valid = (ok*back>0)&(e<25)&(np.linalg.norm(pts-r,axis=2)<1.5)&(q[:,:,1]>48)
    dx = (q-pts)[:,:,0][valid]
    if len(dx)==0:
        return 0.,0,0.
    median = np.median(dx)
    support = dx[np.abs(dx-median)<4]
    if not len(support):
        return 0.,0,0.
    return float(np.median(support)),len(support),float(np.std(support))


def convert(args,i):
    out,root = args.out,args.cache
    k = f'{i:02}'
    pair = PAIRS[i-8]
    try:
        report = scan(root,k,[POSES[j] for j in pair])
    except ValueError as exc:
        # Keep an anomalous take reviewable, never silently accept a wrong endpoint.
        if i!=17 or not isinstance(exc.args[0],tuple) or exc.args[0][1]!='check pairing':
            raise
        from plates import bounds, sample
        samples = [sample(x) for _,x in decode(root/'V17.mp4')]
        lo,hi = bounds([(cv.absdiff(a,b).max(2)>20).mean() for a,b in zip(samples,samples[1:])])
        report = dict(source=k,first=lo,last=hi,frames=hi-lo+1,pts=[lo/24,hi/24],
                      sourceFrames=len(samples),endpointMAE=exc.args[0][2],warning='cape mismatch')
    print(report,flush=True)
    anchors = [endpoint(j,out,args.art) for j in pair]
    lo,hi = report['first'], report['last']
    shifts,track = [],[]
    previous = None
    temp = out/f'V{k}.tmp.mov'
    temp.unlink(missing_ok=True)
    w,h = (600,1040) if args.width==600 else (540,960)
    spill = clipped = 0
    touches = []
    with subprocess.Popen([str(args.pack),str(temp),str(w),str(h)],stdin=subprocess.PIPE) as writer:
        for n,(_,pic) in enumerate(decode(root/f'V{k}.mp4')):
            if n<lo or n>hi:
                continue
            keyed = matte(pic)
            if (keyed[:,[0,-1],3]>.55).any():
                touches.append(n)
            a,shift = floor_lock(keyed)
            shifts.append(shift)
            d = min(n-lo,hi-n)
            x = handoff(a,anchors[int(n-lo>hi-n)],d)
            if d<=2 or n==(lo+hi)//2:
                cv.imwrite(str(out/f'qa/{k}-{n}.png'),bgra(x))
            if i in WALK:
                track.append(contact(previous,x) if previous is not None else (0.,0,0.))
            previous = x
            clipped += int((x[:,[0,-1],3]>.5).any() or (x[0,:,3]>.5).any())
            spill += int((x[:,:,1]>np.maximum(x[:,:,0],x[:,:,2])+.03).sum())
            if w==540:
                x = cv.warpAffine(x,np.float32([[.875,0,7.5],[0,.875,25]]),(w,h))
            writer.stdin.write(bgra(x).tobytes())
        writer.stdin.close()
        if writer.wait():
            raise ValueError('encoder')
    temp.replace(out/f'V{k}.mov')
    report.update(width=w,height=h,soleCorrection=[min(shifts),max(shifts)],spill=spill,clipped=clipped,sourceBorder=touches)
    if track:
        np.savetxt(out/f'V{k}.csv',track,delimiter=',',fmt='%.4f',header='dx,support,sd',comments='')
        report['x'] = np.round(np.cumsum([-dx/2 if count>=4 else 0 for dx,count,_ in track]),4).tolist()
        report['speed'] = round(report['x'][-1]*24/len(track),3)
    (out/f'V{k}.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    for name in ('cache','out','art','pack'):
        parser.add_argument(name,type=Path)
    parser.add_argument('--inventory',type=Path)
    parser.add_argument('--width',type=int,choices=[540,600],default=600)
    parser.add_argument('ids',type=int,nargs='*',choices=range(8,21))
    args = parser.parse_args()
    cv.setNumThreads(2)
    if args.inventory:
        inventory(args.inventory,args.cache)
    (args.out/'qa').mkdir(parents=True,exist_ok=True)
    for i in args.ids:
        convert(args,i)

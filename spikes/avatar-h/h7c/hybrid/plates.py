"""Offline H7C only. Input is a locked 24 Hz, 1080x1920 batch and Metal anchor readbacks."""
import argparse
import json
from pathlib import Path
import subprocess as sp

import cv2 as cv
import numpy as np

EDGES = {'01':('R3','S1'),'01a':('R3','S4'),'01b':('S4','S1'),
         '02':('S1','R3'),'03':('S1','S2'),'04':('S2','S1'),
         '06':('S1','S3'),'07':('S3','S1')}
M = np.float32([[1/1.75,0,300-540/1.75],[0,1/1.75,-50/1.75]])
K = np.arange(256,dtype='float32')/255
LINEAR = np.where(K<.04045,K/12.92,((K+.055)/1.055)**2.4)


# Source coordinates, exclusive ends. Measured on all nine locked 1080 x 1920 clips.
CORNERS = (np.s_[:112,:208], np.s_[1816:,704:])


def clean_plate(bgr):
    if bgr.shape != (1920,1080,3) or bgr.dtype != np.uint8:
        raise ValueError('unexpected plate geometry')
    for roi in CORNERS:
        bgr[roi] = (64,177,0)
    return bgr


def decode(path):
    timestamps = json.loads(sp.check_output(['ffprobe','-v','error','-select_streams','v:0',
        '-show_frames','-show_entries','frame=best_effort_timestamp_time,width,height',
        '-of','json',str(path)]))['frames']
    pts = np.array([float(f['best_effort_timestamp_time']) for f in timestamps])
    if not 14<=len(pts)<=240 or not np.allclose(np.diff(pts),1/24,atol=.00001) or any(
            (f['width'],f['height'])!=(1080,1920) for f in timestamps):
        raise ValueError('unsupported source timing or canvas')
    with sp.Popen(['ffmpeg','-v','error','-threads','2','-i',str(path),'-map','0:v:0',
            '-vf','scale=in_color_matrix=bt709','-fps_mode','passthrough','-pix_fmt','bgr24',
            '-f','rawvideo','-'],stdout=sp.PIPE) as proc:
        for t in pts:
            buf = bytearray(1920*1080*3)
            if proc.stdout.readinto(buf) != len(buf):
                raise ValueError('truncated frame')
            # Run before motion detection, registration, keying and the V05 crop.
            yield t,clean_plate(np.frombuffer(buf,np.uint8).reshape(1920,1080,3))
        if proc.stdout.read(1) or proc.wait():
            raise ValueError('decoder count')


def bounds(motion):
    active = np.flatnonzero(np.array(motion)>.002)
    if not len(active):
        raise ValueError('static clip')
    return int(active[0]),int(active[-1]+1)


def sample(bgr):
    return cv.resize(bgr,(270,480),interpolation=cv.INTER_AREA)[21:450,10:260]


def scan(root,key,poses):
    pts,steps = [],[]
    ref = [sample(cv.imread(str(next(root.glob(p+'.png'))))) for p in poses]
    first = last = None
    for t,bgr in decode(root/('V'+key+'.mp4')):
        pts.append(t)
        current = sample(bgr)
        if first is None:
            first = current
        else:
            steps.append(float((cv.absdiff(last,current).max(axis=2)>20).mean()))
        last = current
    error = [round(cv.absdiff(x,y).mean(),3) for x,y in zip((first,last),ref)]
    if max(error)>12:
        raise ValueError((key,'check pairing',error))
    start,end = bounds(steps)
    if end-start < 5:
        raise ValueError('short action')
    return dict(source=key,first=start,last=end,frames=end-start+1,pts=[pts[start],pts[end]],
                sourceFrames=len(pts),endpointMAE=error,holds=sum(v<.001 for v in steps[start:end]))


def raw(folder,name):
    a = np.fromfile(folder/(name+'.bgra'),np.uint8).reshape(1040,600,4)
    out = LINEAR[a]
    out[:,:,3] = a[:,:,3]/255
    return out


def over(a,b):
    return a+b*(1-a[:,:,3:])


def bgra(x):
    # Metal stores linear premul via an sRGB target. Writer wants premultiplied transfer values.
    a = np.clip(x[:,:,3:],0,1)
    rgb = (x[:,:,:3]/np.maximum(a,.0001)).clip(0,1)
    rgb = np.where(rgb<.0031308,rgb*12.92,1.055*rgb**(1/2.4)-.055)
    return np.rint(np.dstack((rgb*a,a))*255).astype('uint8')


def matte(bgr):
    # No ground shadows. Infer coverage from local screen excess and constrain it to the silhouette.
    b,g,r = cv.split(bgr)
    excess = g.astype('float32')-cv.max(r,b)
    key = float(np.median(excess[100:1700:8,4:48]))
    if not 80<key<175:
        raise ValueError('invalid green plate')
    a = np.clip((key-6-excess)/(key-9),0,1)
    core = (a>.86).astype('uint8')
    k,l,s,_ = cv.connectedComponentsWithStats(core)
    label = 1+s[1:,4].argmax()
    if s[label,4]<a.size*.07:
        raise ValueError('missing figure')
    near = cv.dilate((l==label).astype('uint8'),np.ones((13,13),np.uint8))
    a *= near
    # Recover a foreground estimate in linear light. Protect violet hair, ivory and gold.
    rgb = LINEAR[bgr]
    green = np.median(rgb[100:1700:8,4:48],axis=(0,1))
    edge = (a>0)&(a<1)
    cov = a[edge,None]
    rgb[edge] = np.clip((rgb[edge]-(1-cov)*green)/np.maximum(cov,.15),0,1)
    rgb[:,:,1] = np.minimum(rgb[:,:,1],np.maximum(rgb[:,:,0],rgb[:,:,2]))
    # Chroma subsampling leaves cyan on an otherwise opaque hair boundary.
    rim = cv.erode(a,np.ones((7,7),np.uint8))<.98
    rb = (rgb[:,:,0]+rgb[:,:,2])*.5
    rgb[:,:,1][rim] = np.minimum(rgb[:,:,1][rim],rb[rim])
    rgb *= a[:,:,None]
    result = np.dstack((rgb,a))
    if a.shape == (1920,1080):
        for roi in CORNERS:
            result[roi] = 0
    return result


def project(frame):
    # Correct only camera/sole drift, never stabilize away weight transfer or lift a free foot.
    y = np.flatnonzero((frame[1660:1820,360:870,3]>.55).sum(axis=1)>4)
    if not len(y):
        raise ValueError('missing boot')
    shift = 1780-int(y[-1]+1660)
    if abs(shift)>50:
        raise ValueError(('floor',shift))
    tr = M.copy()
    tr[1,2] += shift/1.75
    return cv.warpAffine(frame,tr,(600,1040),flags=cv.INTER_LINEAR),shift


def fix_stool(a,stool,sit):
    # The seated pair shares an identical lower plate below the lap. Feather on cloth, not the rim.
    if sit is not None:
        f = np.linspace(0,1,26,dtype='float32')[:,None,None]
        a[643:669] += (sit[643:669]-a[643:669])*f
        a[669:] = sit[669:]
        return
    roi = np.s_[654:966,151:386]
    x,y = a[roi],stool[roi]
    b,g,r,alpha = cv.split(x)
    # Warm wood excludes pink skin and dark blue boots. Keep fine contours at occlusions.
    wood = (r>b*1.65)&(g>b*1.17)&(r>g*1.08)&(alpha>.01)
    foot = cv.dilate((y[:,:,3]>.1).astype('uint8'),np.ones((19,19),np.uint8))
    wood &= foot>0
    mask = cv.morphologyEx(wood.astype('uint8'),cv.MORPH_CLOSE,np.ones((3,3),np.uint8))
    mask = cv.morphologyEx(mask,cv.MORPH_OPEN,np.ones((5,5),np.uint8))
    mask = cv.dilate(mask,np.ones((3,3),np.uint8))
    mask = cv.GaussianBlur(mask.astype('float32'),(3,3),.6)
    x *= 1-mask[:,:,None]
    x[:] = over(x,y)


def align(src,dst):
    # Warp the video toward the true Metal outline before the half-weight handoff.
    def gray(a):
        return (np.clip(a[:,:,3]*.35+a[:,:,1]*.65,0,1)*255).astype('uint8')
    flow = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_MEDIUM).calc(gray(dst),gray(src),None)
    y,x = np.indices(src.shape[:2],dtype='float32')
    f = np.clip(flow,-70,70)
    return cv.remap(src,x+f[:,:,0],y+f[:,:,1],cv.INTER_LINEAR)


def handoff(x,anchor,d):
    if d==0:
        return anchor
    if d==1:
        return .5*(anchor+align(x,anchor))
    return x


def process(args):
    out,root = args.out,args.source
    cv.setNumThreads(3)
    out.mkdir(parents=True,exist_ok=True)
    plates = {k:raw(out,k) for k in ('R3','S1','S2','S3','stool')}
    plates['R3'] = over(plates['R3'],plates['stool'])
    png = {'R3':'01_R3_with_stool','S1':'03_S1_seated','S2':'04_S2_reading',
           'S3':'05_S3_chinrest','S4':'02_S4_midsit'}
    plates['S4'] = project(matte(cv.imread(str(root/(png['S4']+'.png')))))[0]
    data = np.fromfile(out/'stool.bgra',np.uint8).reshape(1040,600,4)
    data[656:976,160:368].tofile(out/'stool.bin')
    for key,(start,end) in EDGES.items():
        if args.only and key not in args.only:
            continue
        report = scan(root,key,[png[start],png[end]])
        print(report,flush=True)
        i,j = report['first'],report['last']
        shifts = []
        path = out/('V'+key+'.mov')
        temp = path.with_suffix('.tmp.mov')
        temp.unlink(missing_ok=True)
        w,h = (600,1040) if args.width==600 else (540,960)
        with sp.Popen([str(args.pack),str(temp),str(w),str(h)],stdin=sp.PIPE) as proc:
            for n,(_,pic) in enumerate(decode(root/('V'+key+'.mp4'))):
                if n<i or n>j:
                    continue
                a,shift = project(matte(pic))
                shifts.append(shift)
                fix_stool(a,plates['stool'],None if key.startswith(('01','02')) else plates['S1'])
                d = min(n-i,j-n)
                near = plates[start if n-i<=j-n else end]
                x = handoff(a,near,d)
                if d<=2 or n in range((i+j)//2-1,(i+j)//2+2):
                    cv.imwrite(str(out/f'qa/{key}-{n}.png'),bgra(x))
                if w!=600:
                    x = cv.warpAffine(x,np.float32([[.875,0,7.5],[0,.875,25]]),(w,h))
                proc.stdin.write(bgra(x).tobytes())
            proc.stdin.close()
            if proc.wait():
                raise ValueError('writer')
        temp.replace(path)
        report.update(width=w,height=h,soleCorrection=[min(shifts),max(shifts)])
        (out/f'V{key}.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':
    p = argparse.ArgumentParser()
    for name in ('source','out','pack'):
        p.add_argument(name,type=Path)
    p.add_argument('--only',nargs='+')
    p.add_argument('--width',type=int,choices=(540,600),default=600)
    process(p.parse_args())

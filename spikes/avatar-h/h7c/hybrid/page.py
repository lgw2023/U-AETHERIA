"""Camera-space V05 residuals. Only two adjacent page records are GPU resident."""
from pathlib import Path
import json
import sys

import cv2 as cv
import numpy as np

from plates import M, decode, scan, raw, bgra, matte

SAMPLES = [0,6,9,12,18,24,30,33,36,39,42,51,63,72]
BOX = np.s_[336:592,128:368]


def pack(frames,mask):
    gray = [cv.cvtColor(frame,cv.COLOR_BGR2GRAY) for frame in frames]
    flow = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_MEDIUM)
    for i,image in enumerate(frames):
        maps = []
        for j in (max(0,i-1), min(len(gray)-1,i+1)):
            v = flow.calc(gray[i],gray[j],None)
            maps.append(np.clip(np.rint(v*2)+128,1,255).astype('uint8'))
        data = np.dstack([image,*maps])
        # Reserved zero flow tells the shader to preserve the live pixel even
        # when an adjacent moving texel shares the same 16 x 16 tile.
        data[mask==0,4:] = 0
        table = np.zeros((16,15),'<u2')
        tiles = []
        for y in range(16):
            for x in range(15):
                a = data[y*16:y*16+16,x*16:x*16+16]
                if mask[y*16:y*16+16,x*16:x*16+16].any():
                    tiles.append(a.tobytes())
                    table[y,x] = len(tiles)
        yield table.tobytes()+bytes(512-table.nbytes)+b''.join(tiles)


# Coordinates relative to BOX, viewed on screen. Left = actor's right.
# Loose anatomical limits reject unrelated animation and camera jitter.
LIMIT = [(3,127),(45,94),(103,61),(140,27),(190,11),(224,17),
         (233,53),(218,68),(154,69),(154,120),(137,130),
         (167,146),(164,192),(105,247),(44,253),(7,190)]
COVER = np.s_[76:121,121:152]
EXPOSED = (12,18,24,30,33,36,39,42,51)


def residual(frames):
    # All adjacent pairs contribute, including short movements between keys.
    peak = np.zeros((256,240),np.uint8)
    for a,b in zip(frames,frames[1:]):
        np.maximum(peak,cv.absdiff(a,b).max(axis=2),out=peak)
    limit = np.zeros_like(peak)
    cv.fillPoly(limit,[np.array(LIMIT,np.int32)],255)
    moving = cv.medianBlur((peak>48).astype('uint8')*255,3) & limit
    moving = cv.morphologyEx(moving,cv.MORPH_CLOSE,np.ones((9,9),np.uint8))
    count,labels,stats,_ = cv.connectedComponentsWithStats(moving)
    keep = np.flatnonzero(stats[1:,cv.CC_STAT_AREA]>=80)+1
    if count<2 or not len(keep):
        raise ValueError('no hand motion')
    core = np.isin(labels,keep).astype('uint8')*255
    # Fill interiors of the moving hand, sleeve and paper, including vacated pixels.
    contours,_ = cv.findContours(core,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
    cv.drawContours(core,contours,-1,255,cv.FILLED)
    core = cv.dilate(core,np.ones((9,9),np.uint8))
    return cv.GaussianBlur(core & limit,(9,9),1.6) & limit


def restore_cover(frames):
    # The left panel becomes visible under the lifting fingers. Use only
    # unobstructed registered exposures, never sample the opposite cover.
    samples = [frames[i][COVER] for i in EXPOSED]
    plate = np.median(samples,axis=0).astype('float32')
    if np.median(plate[:,:,3])<.99 or np.median(plate[:,:,2])>.25:
        raise ValueError('cover obscured')
    weight = np.zeros(plate.shape[:2],np.float32)
    weight[3:-3,3:-3] = 1
    weight = cv.GaussianBlur(weight,(7,7),1.2)[:,:,None]
    for image in samples:
        image += weight*(plate-image)


def compile_page(src,out):
    report = scan(src,'05',['04_S2_reading']*2)
    base = raw(out,'S2')[BOX]
    aligned, keys = [], {}
    for i,(_,bgr) in enumerate(decode(src/'V05.mp4')):
        img = cv.warpAffine(bgr,M,(600,1040))
        if i == 0:
            patch = img[409:453,286:319].copy()
        _,score,_,(x,y) = cv.minMaxLoc(cv.matchTemplate(img[403:459,280:325],patch,cv.TM_CCOEFF_NORMED))
        if score<.55:
            raise ValueError(('spine',i,score))
        region = np.s_[330+y:586+y,122+x:362+x]
        aligned.append(img[region].copy())
        if i in SAMPLES:
            keys[i] = matte(img)[region].copy()
    if len(aligned)!=73 or len(keys)!=14:
        raise ValueError('unexpected V05 take')
    mask = residual(aligned)
    if np.count_nonzero(mask[COVER])<600 or not mask[28:62,160:213].any():
        raise ValueError('check hand and page motion')
    restore_cover(keys)
    f = mask[:,:,None].astype('float32')/255
    frames = [bgra(base if i in (0,72) else keys[i]*f+base*(1-f)) for i in SAMPLES]
    cv.imwrite(str(out/'V05-mask.png'),mask)
    report.update(adjacentPairs=len(aligned)-1,activePixels=int(np.count_nonzero(mask)),
                  leftCover=[249,412,280,457],exposed=list(EXPOSED))
    chunks = list(pack(frames,mask))
    if len(set(map(len,chunks)))!=1:
        raise ValueError('tile stride')
    (out/'V05.bin').write_bytes(b''.join(chunks))
    report.update(keys=SAMPLES,bytesPerFrame=len(chunks[0]),tiles=(len(chunks[0])-512)//2048)
    (out/'V05.json').write_text(json.dumps(report,indent=2))
    print(report)


if __name__=='__main__':
    compile_page(*map(Path,sys.argv[1:]))

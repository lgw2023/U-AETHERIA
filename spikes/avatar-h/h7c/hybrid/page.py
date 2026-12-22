"""Camera-space V05 residuals. Only two adjacent page records are GPU resident."""
from pathlib import Path
import json
import sys

import cv2 as cv
import numpy as np

from plates import M, decode, scan, raw, bgra

SAMPLES = [0,6,9,12,18,24,30,33,36,39,42,51,63,72]
BOX = np.s_[336:544,160:368]


def pack(frames,mask):
    gray = [cv.cvtColor(frame,cv.COLOR_BGR2GRAY) for frame in frames]
    flow = cv.DISOpticalFlow_create(cv.DISOPTICAL_FLOW_PRESET_MEDIUM)
    for i,image in enumerate(frames):
        maps = []
        for j in (max(0,i-1), min(len(gray)-1,i+1)):
            v = flow.calc(gray[i],gray[j],None)
            maps.append(np.clip(np.rint(v*2)+128,0,255).astype('uint8'))
        data = np.dstack([image,mask,*maps])
        table = np.zeros((13,13),'<u2')
        tiles = []
        for y in range(13):
            for x in range(13):
                a = data[y*16:y*16+16,x*16:x*16+16]
                if a[:,:,3].any():
                    tiles.append(a.tobytes())
                    table[y,x] = len(tiles)
        yield table.tobytes()+bytes(512-table.nbytes)+b''.join(tiles)


def compile_page(src,out):
    report = scan(src,'05',['04_S2_reading']*2)
    base = bgra(raw(out,'S2'))
    frames = []
    for i,(_,bgr) in enumerate(decode(src/'V05.mp4')):
        if i not in SAMPLES:
            continue
        img = cv.warpAffine(bgr,M,(600,1040))
        # Track the rigid front cover independently of fingertip occlusion.
        if not frames:
            patch = img[409:453,286:319].copy()
        _,score,_,(x,y) = cv.minMaxLoc(cv.matchTemplate(img[403:459,280:325],patch,cv.TM_CCOEFF_NORMED))
        if score<.55:
            raise ValueError(('spine',i,score))
        img = cv.warpAffine(img,np.float32([[1,0,6-x],[0,1,6-y]]),(600,1040))
        frames.append(img[BOX])
    if len(frames)!=14:
        raise ValueError('incomplete page')
    # Includes the exposed cover under the original fingers. Leave the supporting hand,
    # wrist, gold star, spine and lower part of the opposite cover on Metal.
    polygon = [(183,456),(214,427),(220,381),(258,355),(327,350),(353,389),
               (328,409),(303,412),(298,468),(271,476),(269,514),(211,538),(178,489)]
    mask = np.zeros(base.shape[:2],np.uint8)
    cv.fillPoly(mask,[np.array(polygon,np.int32)],255)
    mask = cv.GaussianBlur(mask,(15,15),3)
    mask[cv.erode(base[:,:,3],np.ones((7,7),np.uint8))<245]=0
    mask = mask[BOX].copy()
    for i,image in enumerate(frames):
        # A retreating sleeve may reveal the screen. Never copy that into the persistent sleeve.
        b,g,r = cv.split(image)
        outside = g.astype('float32')>np.maximum(r,b)+3
        image[outside] = base[BOX][:,:,:3][outside]
        if i in (0,13):
            image[:] = base[BOX][:,:,:3]
    chunks = list(pack(frames,mask))
    if len(set(map(len,chunks)))!=1:
        raise ValueError('tile stride')
    (out/'V05.bin').write_bytes(b''.join(chunks))
    report.update(keys=SAMPLES,bytesPerFrame=len(chunks[0]),tiles=(len(chunks[0])-512)//2048)
    (out/'V05.json').write_text(json.dumps(report,indent=2))
    print(report)


if __name__=='__main__':
    compile_page(*map(Path,sys.argv[1:]))

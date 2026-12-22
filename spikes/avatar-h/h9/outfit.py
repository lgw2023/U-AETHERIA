"""Compile the approved transparent costume into a private sparse mip chain."""
from pathlib import Path
import sys
import cv2 as cv
import numpy as np


def compile_atlas(source):
    if source.shape != (1920,1080,4) or source.dtype!=np.uint8:
        raise ValueError('requires RGBA plate')
    rgba = source[:,:,[2,1,0,3]].astype(np.float32)/255
    c = rgba[:,:,:3]
    c[:] = np.where(c<.04045,c/12.92,((c+.055)/1.055)**2.4)*rgba[:,:,3:]
    tr = np.float32([[1/.875,0,400-540/.875],[0,1/.875,-50/.875]])
    image = cv.warpAffine(rgba,tr,(800,2080),flags=cv.INTER_LINEAR)
    # Remove the plate face and hair. Extend the throat under the live jaw.
    image[:398] = 0
    image[398:410,395:456] = image[410:411,395:456]
    y,x = np.ogrid[:2080,:800]
    image[(y<427)&(np.abs(x-426)>38+np.maximum(0,y-404)*.85)] = 0
    image[(y>=427)&(y<440)&(np.abs(x-426)>57+(y-427)*2)] = 0
    image = image[384:2048,96:704]
    if image[:10,:,3].any() or image[:,[0,-1],3].any() or image[-1,:,3].any():
        raise ValueError('crop')
    table,tiles = [],[]
    for level in range(11):
        h,w = image.shape[:2]
        encoded = image.copy()
        encoded[:,:,:3] = np.sqrt(np.clip(encoded[:,:,:3],0,1))
        encoded = np.pad(np.uint8(np.rint(encoded*255)),((0,-h%16),(0,-w%16),(0,0)))
        for j in range(0,h,16):
            for i in range(0,w,16):
                block = encoded[j:j+16,i:i+16]
                if block[:,:,3].any():
                    tiles.append(block.tobytes())
                    table.append(len(tiles))
                else:
                    table.append(0)
        image = cv.resize(image,(max(1,w//2),max(1,h//2)),interpolation=cv.INTER_AREA)
    if not 0<len(tiles)<=3000:
        raise ValueError('tile budget')
    return np.array(table,dtype='<u2').tobytes()+b''.join(tiles)


if __name__=='__main__':
    Path(sys.argv[2]).write_bytes(compile_atlas(cv.imread(sys.argv[1],-1)))

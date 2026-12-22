"""Compile the approved H7C anchors. Coordinates below are in a 600 x 1560 gauge."""
import argparse
import hashlib
import json
import base64
from pathlib import Path

import astc_encoder as astc
import cv2 as cv
import numpy as np

PINS = dict(zip(["S1", "S2", "S3", "S4", "Stool"], """
7f3d2a5281e9cce68331d2086a252982a97a704729b52c9a9740039816f994a3
24f86edc97bea72a736fc695db537544b84fe03ca82e315fddc83d652d96db13
07b5f7c2700ab37cf9e676bbd93b777cc3a6dc466d1024e6c6a294650b9e31de
3249671ad7439cf473595bad14fc561677a4c2d3e1ecf8fac171dc3a205b771f
7aef0b84b69ef1be5e55cb782beaee36370920b8611eb0f37dbd2994e1726fb7
""".split()))
Y, X = np.ogrid[:2080,:1100]
x, y = (X-150)*.75, Y*.75


def polygon(*points):
    m = np.zeros((2080,1100), np.uint8)
    cv.fillPoly(m, [np.rint(np.array(points)/.75+[150,0]).astype('int32')], 1)
    return m > 0


def read(root, name):
    data = (root/(name+'.png')).read_bytes()
    if hashlib.sha256(data).hexdigest() != PINS[name]:
        raise ValueError("unapproved anchor " + name)
    raw = cv.imdecode(np.frombuffer(data,np.uint8), -1)
    if raw.shape != (4160,2200,4) or raw.dtype != np.uint8:
        raise ValueError("format")
    rgba = cv.cvtColor(raw, cv.COLOR_BGRA2RGBA).astype('float32')/255
    rgb = rgba[:,:,:3]
    rgb[:] = np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)*rgba[:,:,3:]
    img = cv.resize(rgba, (1100,2080), interpolation=cv.INTER_AREA)
    img[img[:,:,3] < .014] = 0
    if name != 'Stool':
        r,g,b,a = cv.split(img)
        # Exclude skin, metal, book, highlights and the warm leg strap.
        waist = dict(S1=778,S2=778,S3=855,S4=602)[name]
        ink = (y>waist) & (b>r) & (b>g) & (b<.48) & (a>.05)
        strength = np.clip((r-g+.012)*9,0,1)*ink
        img[:,:,0] -= strength*np.maximum(0,r-.82*g)*.87
        img[:,:,1] += strength*np.maximum(0,b-g)*.12
    return img


def piece(name, image, mask, dx=0, back=None):
    mask = mask & (image[:,:,3]>0)
    ij = np.where(mask)
    i,j = [max(0,k.min()-8) for k in ij]
    sl = np.s_[i:ij[0].max()+9,j:ij[1].max()+9]
    layer = image[sl].copy()
    keep = mask[sl].copy()
    if back is not None:
        dist, idx = cv.distanceTransformWithLabels((~keep).astype('uint8'), cv.DIST_L2,5,
                                                  labelType=cv.DIST_LABEL_PIXEL)
        pad = (dist<7) & back[sl]
        layer[pad] = layer[keep][idx[pad]-1]
        keep |= pad
    layer[~keep] = 0
    return name, int(j-150+dx), int(i), layer


def parts(root):
    stool = read(root,'Stool')
    top = y<np.interp(x,[174,210,280,342,391,433],[1051,1057,1062,1062,1058,1050])
    front = ((abs(x-(230-.167*(y-1060)))<16) | (abs(x-(344+.078*(y-1060)))<15)
             | polygon((209,1153),(237,1160),(290,1165),(355,1163),(388,1148),
                       (392,1198),(210,1199)) & (y<1185))
    yield piece('rear',stool,~top & ~front,-68,top|front)
    yield piece('seat',stool,top,-68)
    yield piece('front',stool,front & ~top,-68,top)
    del stool
    # S2 owns both grounded legs and the seated tails throughout S1, S2 and S3.
    s = read(root,'S2')
    left = polygon((0,830),(142,830),(171,874),(151,915),(130,959),(142,995),
                   (115,1008),(114,1049),(136,1061),(121,1190),(104,1310),(0,1310))
    right = polygon((380,1010),(439,1015),(457,1025),(443,1124),(460,1227),
                    (428,1274),(390,1274),(377,1152))
    tails = (left & (y>855)) | (right & (x>np.interp(y,[1010,1040,1100,1180],[405,398,386,382]))
                     & (x<np.interp(y,[1010,1040,1100,1140,1180],[438,447,444,442,450])))
    yield piece('tail',s,tails)
    # Follow the contour, not a color key. The shadow on the thigh is warm too.
    legs = polygon((98,839),(547,839),(563,1489),(299,1493),(299,1270),(313,1263),
                   (305,1190),(300,1150),(300,1120),(303,1095),(307,1076),(318,1042),
                   (319,1033),(315,1027),(302,1024),(256,1019),(219,1015),
                   (202,1012),(182,1007),(154,1001),(142,991),(130,960)) & ~tails
    legs &= ~((y>1012)&(y<1220)&(x>np.interp(y,[1012,1035,1080,1140],[404,399,389,380]))
              & (x<np.interp(y,[1012,1035,1080,1140,1180],[437,457,448,445,451])))
    yield piece('legs',s,legs & (y>=842),back=(y<842)&~tails)
    # Front fingers are separate from the book. Extend cover only beneath them.
    tips = polygon((402,627),(414,639),(419,664),(399,703),(373,697),(368,688),
                   (348,680),(348,651),(377,643),(374,630))
    tips &= (s[:,:,0]>s[:,:,2]*1.07) & (s[:,:,0]>.24)
    sleeve = polygon((80,691),(122,679),(180,659),(214,609),(219,575),(425,570),
                     (414,649),(455,734),(448,888),(386,881),(348,791),(352,707),
                     (308,713),(215,696),(213,788),(176,880),(83,875))
    yield piece('reading',s,sleeve & ~tips,back=tips)
    yield piece('pinch',s,tips)
    yield piece('bodice',s,(y>=493)&(y<849)&~sleeve,back=sleeve)
    s = read(root,'S1')
    hands = polygon((112,764),(415,756),(509,872),(504,952),(460,945),(412,911),
                    (382,877),(320,904),(352,952),(322,950),(270,921),(238,908),(145,914))
    yield piece('lap',s,(y>=492)&((y<850)|hands))
    s = read(root,'S3')
    palm = polygon((389,717),(391,657),(397,654),(408,646),(428,637),(439,622),
                   (445,601),(458,584),(463,590),(465,627),(452,648),(420,671),
                   (424,699),(461,742),(473,902),(390,914),(369,824),(376,711))
    arm = polygon((165,805),(361,809),(359,907),(375,916),(420,927),(454,961),(449,1002),
                  (425,1001),(388,968),(371,962),(335,952),(202,919),(163,889))
    chest = ((y>=655)|((x<331)&(y>=589))) & ((y<884)|arm)
    yield piece('lean',s,chest & ~palm,back=palm)
    # Round the cuff at the elbow and discard the knee patch from S3.
    elbow = np.interp(x,[369,379,390,397,406,416,427,438,451,467],
                      [830,863,887,897,902,904,902,892,873,844])
    yield piece('palm',s,palm & (y<=elbow))
    s = read(root,'S4')
    trails = polygon((-98,550),(149,559),(167,639),(106,757),(51,967),(20,979),
                     (22,1053),(38,1062),(24,1152),(-90,1152))
    far = polygon((366,799),(381,840),(401,910),(426,980),(446,942),(438,833))
    far |= polygon((325,954),(353,994),(364,1023),(358,1080),(349,1120),
                   (335,1157),(308,1167))
    trails |= far & ((y<968)|(x>328))
    trails &= ~((y>980)&(x>23)&(x<280))
    yield piece('liftTail',s,trails)
    inner = np.interp(y,[740,780,820,900,950,980,1018,1040,1080,1110,1130,
                         1170,1200,1250,1280,1300],
                        [96,110,130,180,210,232,245,241,221,219,217,216,
                         217,220,219,195])
    lift = (y>=326) & ~trails & ((y<750)|(x>=inner))
    # Separate the shins below the knee to keep both feet rigid during unloading.
    far_leg = lift & (x>np.interp(y,[951,1000,1110,1190,1290],[319,328,315,310,334])) & (y>=952)
    yield piece('lift',s,lift & ~far_leg,back=far_leg)
    yield piece('rearShin',s,far_leg)


def compile_tiles(root):
    tiles,addresses,rects,names = [],[],[],[]
    seen = {}
    for name,ox,oy,im in parts(root):
        h,w = im.shape[:2]
        rects.append([ox,oy,w,h])
        names.append(name)
        start = len(tiles)
        for level in range(11):
            encoded = im.copy()
            encoded[:,:,:3] = np.sqrt(np.maximum(encoded[:,:,:3],0))
            block = np.pad(np.rint(encoded*255).clip(0,255).astype('uint8'),
                           ((0,-h%16),(0,-w%16),(0,0)))
            for tile in block.reshape(-1,16,(w+15)//16,16,4).transpose(0,2,1,3,4).reshape(-1,16,16,4):
                if not tile[:,:,3].any():
                    addresses.append(0)
                    continue
                key = tile.tobytes()
                if key not in seen:
                    tiles.append(tile)
                    seen[key] = len(tiles)
                addresses.append(seen[key])
            if w == h == 1:
                break
            w,h = max(1,w//2),max(1,h//2)
            im = cv.resize(im,(w,h),interpolation=cv.INTER_AREA)
        else:
            raise ValueError("incomplete mip chain")
        print(name, rects[-1],len(tiles)-start,flush=True)
    if len(tiles)>16384 or len(addresses)>30000:
        raise ValueError("sparse budget")
    print(len(tiles),len(addresses),flush=True)
    bank = np.zeros((((len(tiles)+63)//64)*64,16,16,4),np.uint8)
    bank[:len(tiles)] = tiles
    packed = bank.reshape(-1,64,16,16,4).transpose(0,2,1,3,4).reshape(-1,1024,4)
    config = astc.ASTCConfig(astc.ASTCProfile.LDR,4,4,quality=60)
    ctx = astc.ASTCContext(config,4)
    raw = astc.ASTCImage(astc.ASTCType.U8,1024,len(packed),data=packed.tobytes())
    compressed = ctx.compress(raw,astc.ASTCSwizzle())
    return dict(names=names,rects=rects,tiles=len(tiles),
                table=base64.b64encode(np.array(addresses,'<u2')).decode(),
                colors=base64.b64encode(compressed).decode())


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('anchors',type=Path)
    p.add_argument('out',type=Path)
    args = p.parse_args()
    result = compile_tiles(args.anchors)
    with args.out.open('x') as out:
        json.dump(result,out,separators=(',',':'))

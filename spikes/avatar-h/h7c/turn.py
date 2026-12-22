"""Append only the H7C.1 hand, cover repair and leaf to the pinned build 5 bank."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

import cv2 as cv
import numpy as np

from slice import encode, piece, polygon, read, x, y

BASE = "cd40adc1162bc4bb02cae971b48dc8714fe64744ce983d1330c849bbaac6d9b8"
TURN = "55014b4c3228d626619cd90961bb69ecb6a66f45b2ef7aacda761cef01541967"


def pinned(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("unexpected H7C source revision")
    return data


def additions(anchors, art):
    data = pinned(art, TURN)
    raw = cv.imdecode(np.frombuffer(data, np.uint8), -1)
    if raw.shape != (1246, 1263, 4) or raw.dtype != np.uint8:
        raise ValueError("turn plate format")
    sheet = cv.cvtColor(raw, cv.COLOR_BGRA2RGBA).astype('float32') / 255
    # Ignore specks outside the four connected illustrations before filtering.
    _, labels, stats, _ = cv.connectedComponentsWithStats((sheet[:, :, 3] > .08).astype('uint8'))
    sheet[stats[labels, cv.CC_STAT_AREA] < 30000] = 0
    rgb = sheet[:, :, :3]
    rgb[:] = np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)*sheet[:, :, 3:]

    s = read(anchors, 'S2')
    zone = polygon((343,618),(391,618),(416,626),(425,676),(409,701),
                   (402,715),(362,715),(343,689))
    # Cut the complete hand through the wrist, including the shaded finger creases.
    hand = polygon((375,633),(410,631),(418,656),(418,673),(403,694),
                   (401,712),(369,712),(368,693),(375,686),(353,678),
                   (348,662),(355,652),(398,647),(397,645),(375,646))
    skin = (s[:,:,0] > .19) & (s[:,:,0] > s[:,:,2]*1.07)
    hand &= cv.morphologyEx((skin & hand).astype('uint8'), cv.MORPH_CLOSE,
                            np.ones((6,5),np.uint8)).astype(bool)
    hand |= polygon((397,637),(409,638),(414,663),(399,689),
                    (399,705),(373,705),(380,681),(366,672),(395,662))
    grip = s.copy()
    grip *= np.clip((711-y)/12, 0, 1)[:,:,None]
    yield piece('support', grip, hand)
    # Register the gold inset and right edge under the lifted hand. The old
    # star and page stack stay visible from S2, outside the repair mask.
    src = np.float32([[116,694],[537,666],[538,1158],[116,1164]])
    dst = np.float32([[327,609],[413,584],[395,683],[317,709]])/.75+[150,0]
    transform = cv.getPerspectiveTransform(src, dst.astype('float32'))
    cover = cv.warpPerspective(sheet, transform, (1100,2080))
    clear = cv.dilate(hand.astype('uint8'),np.ones((6,6),np.uint8)).astype(bool)
    clean = s.copy()
    clean[clear & (y<690)] = 0
    # Extend the wrist into the cuff behind the lower book edge.
    for row in range(906,938):
        clean[row,645:683] = s[941,645:683]
    mask = clear & (x>345) & (y>630) & (y<701)
    clean[mask] = cover[mask]+clean[mask]*(1-cover[mask,3:])
    yield piece('cover', clean, zone)
    for name, left in [('pinch',100),('release',726)]:
        # Both fingertips register at (12,20) in the 96 x 135 gauge.
        crop = sheet[54:594,left:left+384].copy()
        crop *= np.clip((536-np.arange(540))/22,0,1)[:,None,None]
        yield "turn"+name.title(), 0, 0, cv.resize(crop,(128,180),interpolation=cv.INTER_AREA)
    yield 'leaf', 0, 0, cv.resize(sheet[646:1174,681:1181],(160,160),interpolation=cv.INTER_AREA)


def extend(base, layers):
    delta = encode(layers)
    count = base['tiles']
    old = base64.b64decode(base['colors'])
    new = base64.b64decode(delta['colors'])
    # Each ASTC tile row contains 64 tiles of 4 x 4 compressed blocks.
    # Interleave at block granularity to reuse the last partially filled row.
    def blocks(data):
        return np.frombuffer(data,'uint8').reshape(-1,4,64,64).transpose(0,2,1,3).reshape(-1,4,64)
    total = count + delta['tiles']
    bank = np.zeros(((total+63)//64*64,4,64),np.uint8)
    bank[:count] = blocks(old)[:count]
    bank[count:total] = blocks(new)[:delta['tiles']]
    colors = bank.reshape(-1,64,4,64).transpose(0,2,1,3).tobytes()
    ids = np.frombuffer(base64.b64decode(delta['table']),'<u2').copy()
    ids[ids>0] += count
    table = base64.b64decode(base['table']) + ids.tobytes()
    if total > 16384 or len(table)>60000:
        raise ValueError("incremental atlas budget")
    return dict(names=base['names']+delta['names'],rects=base['rects']+delta['rects'],
                tiles=total,table=base64.b64encode(table).decode(),
                colors=base64.b64encode(colors).decode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for key in ('base','anchors','art','output'):
        parser.add_argument(key,type=Path)
    args = parser.parse_args()
    result = extend(json.loads(pinned(args.base, BASE)), additions(args.anchors,args.art))
    with args.output.open('x') as out:
        json.dump(result,out,separators=(',',':'))

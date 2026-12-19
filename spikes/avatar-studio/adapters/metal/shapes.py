"""Two independent synthetic pose-v1 packages for testing native canvas and pointer routing."""
import base64
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
import zlib


def solid(w, h, rgba):
    def chunk(key, data):
        return struct.pack('>I', len(data)) + key + data + struct.pack('>I', zlib.crc32(key + data))
    header = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    raw = (b'\0' + bytes(rgba) * w) * h
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')
    return 'data:image/png;base64,' + base64.b64encode(png).decode()


def shape(w, h):
    x, y = w//2, h//2
    textures, parts, layers = {}, [], []
    def layer(key, box, color, moving=False):
        left, top, right, bottom = box
        vertices = [[a, b] for b in (top, bottom) for a in (left, right)]
        textures[key] = solid(right-left, bottom-top, color)
        geo = dict(vertices=vertices, grid=[2,2], triangles=[[0,1,2],[1,3,2]])
        parts.append(dict(id=key, bounds=box, geometry=geo))
        layers.append(dict(id=key, vertices=vertices, opacity=1, rotating=True, moving=moving,
                           under=not moving, exclusive=not moving, cover=not moving))
    layer('body', [w//8,h//8,w-w//8,h-h//8], [80,160,180,255])
    for sign in [-1,1]:
        u = x+sign*18
        layer(str(sign), [u-4,y-20,u+4,y-12], [30,40,55,255], True)
    reference = []
    for a,b in [(0,0),(.54,.55),(.18,-.44),(1,1)]:
        c,s = math.cos(math.radians(a)),math.sin(math.radians(a))
        points = []
        for part in layers:
            for u,v in part['vertices']:
                dx,dy = u-x+(b*2 if part['moving'] else 0),v-y
                points.append([x+c*dx-s*dy,y+s*dx+c*dy])
        reference.append(dict(h=a,g=b,vertices=points))
    recipe = dict(canvas=dict(size=[w,h]),parameters=dict(tilt={},look={}))
    digest = lambda data: hashlib.sha256(json.dumps(data).encode()).hexdigest()
    base, revision = digest(textures), digest(recipe)
    ids = dict(manifest=base,recipeHash=revision)
    profile = dict(**ids,covers=[dict(at=[x,y],radius=3)],seams=[],soles=[])
    native = dict(profile=profile,rect=[x-26,y-24,52,18],pivot=[x,y],angle=1,shift=2,
                  slope=1,layers=layers,reference=reference)
    bindings = dict(head=dict(parameter='tilt',direction=1,limits=[-1,1],checked=[0,1]),
                    gaze=dict(parameter='look',direction=1,limits=[-1,1],checked=[-1,1]))
    model = dict(**ids,recipe=recipe,geometry=dict(parts=parts),textures=textures,bindings=bindings)
    variant = dict(base=base,revision=revision,name='synthetic',textures=textures)
    data = dict(adapter='pose-v1',base=base,revision=revision,variant=variant,rig=dict(model=model,native=native))
    body = json.dumps(data).encode()
    return b'AVATAR-STUDIO/1\n'+hashlib.sha256(body).hexdigest().encode()+b'\n'+body


if __name__ == '__main__':
    for w,h in [(448,160),(152,368)]:
        with (Path(sys.argv[1])/f'{w}x{h}.avatar').open('xb') as f:
            f.write(shape(w,h))

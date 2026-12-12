"""Independent barycentric oracle vs native and bounded WebGL2 triangles."""

import json
from pathlib import Path
import sys

import numpy as np
from playwright.sync_api import sync_playwright


def cases():
    for w, h, n in [(33, 25, 1), (27, 55, 2), (69, 37, 5)]:
        for delta in (
            0,
            -1e-5,
            1e-5,
            -0.0017011370758,
            0.0017011370758,
            -0.002,
            0.002,
            -1 / 256,
            1 / 256,
            -1 / 16,
            1 / 16,
        ):
            for back in (False, True):
                for layer in range(n):
                    a = 2 + layer
                    mesh = []
                    for top, bottom in [(4, h // 2), (h // 2, h - 4)]:
                        l, r = [a, top + delta], [w - a, top + delta]
                        b, c = [a, bottom + delta], [w - a, bottom + delta]
                        mesh.extend([[l, r, c], [l, c, b]])
                    if back:
                        mesh = [t[::-1] for t in mesh]
                    yield dict(
                        w=w,
                        h=h,
                        layer=layer,
                        layers=n,
                        offset=delta,
                        reverse=back,
                        mesh=mesh,
                    )


def oracle(case):
    y, x = np.mgrid[: case["h"], : case["w"]]
    expected = np.zeros_like(x)
    for i, (a, b, c) in enumerate(np.array(case["mesh"]), 1):
        xy = np.stack((x, y), axis=-1) - a
        uv = xy @ np.linalg.inv(np.array([b - a, c - a]))
        inside = (uv.min(2) >= -1e-8) & (uv.sum(2) <= 1 + 1e-8)
        expected[inside & (expected == 0)] = i
    return expected.ravel()


# Additive blending counts invocations independently of semantic ownership.
DRAW = """cases=>{
const canvas=document.createElement('canvas'),g=canvas.getContext('webgl2',{antialias:false,premultipliedAlpha:false});
const prog=g.createProgram();
for(const [type,text] of [
[g.VERTEX_SHADER,`#version 300 es
uniform vec2 xy[6],size;
void main(){gl_Position=vec4((xy[gl_VertexID]+.5)*2./size-1.,0.,1.);}`],
[g.FRAGMENT_SHADER,`#version 300 es
precision highp float;
uniform highp sampler2D runs;
uniform int base;
uniform float id;
out vec4 color;
void main(){
 if(base>-1000){
  int span=int(texelFetch(runs,ivec2(base+int(gl_FragCoord.y),0),0).r);
  int x=int(gl_FragCoord.x);
  if(x<span%2048||x>=span/2048) discard;
 }
 color=vec4(id,1,0,255)/255.;
}`]]){
 const sh=g.createShader(type);g.shaderSource(sh,text);g.compileShader(sh);
 if(!g.getShaderParameter(sh,g.COMPILE_STATUS))throw Error(g.getShaderInfoLog(sh));
 g.attachShader(prog,sh);
}
g.linkProgram(prog);g.useProgram(prog);
const loc=k=>g.getUniformLocation(prog,k);
g.bindTexture(g.TEXTURE_2D,g.createTexture());
g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MIN_FILTER,g.NEAREST);
g.texParameteri(g.TEXTURE_2D,g.TEXTURE_MAG_FILTER,g.NEAREST);
g.enable(g.BLEND);g.blendFunc(g.ONE,g.ONE);g.disable(g.DITHER);
const ext=g.getExtension('WEBGL_debug_renderer_info');
return {bits:g.getParameter(g.SUBPIXEL_BITS),renderer:g.getParameter(ext.UNMASKED_RENDERER_WEBGL),draws:cases.map(({w,h,mesh})=>{
 canvas.width=w;canvas.height=h;g.viewport(0,0,w,h);
 const pool={w,h,stage:[w,h],batch:0,marks:new Uint32Array(w*h),spans:new Float32Array(512)};
 const runs=new Bands(pool),data=new Float32Array(44*mesh.length);
 mesh.forEach((tri,i)=>runs.append(...tri,data,i*44));
 g.texImage2D(g.TEXTURE_2D,0,g.R32F,512,1,0,g.RED,g.FLOAT,pool.spans);
 g.uniform2f(loc('size'),w,h);
 return [false,true].map(exact=>{
  g.clear(g.COLOR_BUFFER_BIT);
  mesh.forEach((tri,i)=>{
   const j=44*i;
   const [l,t,r,b]=Array.from(data.slice(j+28,j+32),(v,k)=>v*(k%2?h:w)-.5);
   g.uniform2fv(loc('xy[0]'),exact?[l,t,r,t,r,b,l,t,r,b,l,b]:tri.flat());
   g.uniform1f(loc('id'),i+1);
   g.uniform1i(loc('base'),exact?data[j+26]:-1000);
   g.drawArrays(g.TRIANGLES,0,exact?6:3);
  });
  const buf=new Uint8Array(w*h*4);
  g.readPixels(0,0,w,h,g.RGBA,g.UNSIGNED_BYTE,buf);
  if(g.getError())throw Error('read failed');
  return [Array.from(buf.filter((_,i)=>i%4===0)),buf.filter((x,i)=>i%4===1&&x>1).length];
 });
})};
}"""


def run(out):
    examples = list(cases())
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=["--use-angle=metal"],
        )
        page = browser.new_page()
        src = (
            Path(__file__)
            .with_name("r21.mjs")
            .read_text()
            .replace("export class", "class")
        )
        result = page.evaluate(
            "examples=>{" + src + "\nreturn (" + DRAW + ")(examples)}", examples
        )
        browser.close()
    rows = []
    for case, draw in zip(examples, result.pop("draws"), strict=True):
        ref = oracle(case)
        case.pop("mesh")
        for name, (pixels, duplicate) in zip(["native", "bounded"], draw, strict=True):
            a = np.array(pixels)
            case[name] = dict(
                error=int((a != ref).sum()),
                miss=int(((ref != 0) & (a == 0)).sum()),
                extra=int(((ref == 0) & (a != 0)).sum()),
                duplicate=duplicate,
            )
        rows.append(case)
    out.write_text(json.dumps(dict(**result, rows=rows), indent=2))
    print(result, len(rows), sum(r["native"]["error"] for r in rows))
    assert not any(any(r["bounded"].values()) for r in rows)


if __name__ == "__main__":
    run(Path(sys.argv[1]))

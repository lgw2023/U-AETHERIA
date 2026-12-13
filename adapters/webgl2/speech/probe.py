"""Hardware-only local probe. Serve a closed file map, never an asset directory."""
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse
import json
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parent


def files():
    paths = ['geometry.mjs', 'pass.mjs', 'speech.frag', 'diamond.mjs', '../local/area.frag']
    return {'/': ('text/html', b'<canvas></canvas>'),
            **{'/'+p.replace('../', ''): ('text/javascript', (ROOT/p).read_bytes()) for p in paths}}


@contextmanager
def device(extra=None, post=None):
    assets = files()
    assets.update(extra or {})

    def route(req):
        url = urlparse(req.request.url)
        if url.netloc == 'localhost':
            if url.path in assets:
                mime, body = assets[url.path]
                return req.fulfill(content_type=mime, body=body)
            if req.request.method == 'POST' and post:
                post(url.path, req.request.post_data_buffer)
                return req.fulfill(status=204)
        req.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
                                     args=['--use-angle=metal', '--disable-background-networking'])
        try:
            page = browser.new_page()
            page.route('**/*', route)
            page.goto('http://localhost/')
            info = page.evaluate("""async()=>{
                const {SpeechPass,shaders}=await import('/pass.mjs');
                const canvas=document.querySelector('canvas');
                const gl=canvas.getContext('webgl2',{antialias:false,depth:false,premultipliedAlpha:false});
                const renderer=gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
                const shader=await shaders();
                Object.assign(window,{gl,canvas,build:s=>new SpeechPass(canvas,s,shader)});
                return {renderer,version:gl.getParameter(gl.VERSION)};
            }""")
            assert 'Metal' in info['renderer'] and 'SwiftShader' not in info['renderer']
            yield page, dict(info, browser=browser.version)
        finally:
            browser.close()


def intersect(poly, x, y):
    # Independent Sutherland-Hodgman clipping of the four diamond edges.
    for axis, center in enumerate([x, y]):
        for sign in (-1, 1):
            out = []
            for a, b in zip(poly, poly[1:]+poly[:1]):
                f, g = (sign*(p[axis]-center)-.5 for p in (a, b))
                if f <= 0:
                    out.append(a)
                if (f > 0) != (g > 0):
                    out.append([u+(v-u)*f/(f-g) for u, v in zip(a, b)])
            poly = out
    return abs(sum(a[0]*b[1]-b[0]*a[1] for a, b in zip(poly, poly[1:]+poly[:1])))/2


def verify():
    with device() as (page, info):
        result = page.evaluate("""async()=>{
            const {diamond}=await import('/diamond.mjs');
            const cases=[];
            const same=(a,b)=>a.every((x,i)=>x===b[i]);
            for(const options of [{},{left:0},{right:0},{mirror:true},{sx:2},{sy:2},{sx:2,sy:2}]) {
                const s=diamond(options), pass=build(s), seen=new Map(), frames=[];
                for(const t of [0,1/65536,.125,.5,.75,1,.75,.5,.125,0]) {
                    pass.draw(t);
                    const hd=pass.read(),work=pass.read(-1),a=pass.read(1),b=pass.read(2);
                    if(!same(hd,work) || (seen.has(t) && !same(hd,seen.get(t))) ||
                       (t===0 && !same(hd,s.base)) || (t===1 && !same(hd,s.speech))) throw Error('RGBA '+t);
                    seen.set(t,hd);
                    const cover=[];
                    let residual=0;
                    for(let i=0;i<a.length;i+=4) {
                        cover.push(a[i+2]);
                        let total=0;
                        for(let k=0;k<4;k++) total+=a[i+k]+b[i+k];
                        residual=Math.max(residual,Math.abs(total-1));
                    }
                    frames.push({t,cover,residual});
                }
                cases.push({options,frames});
                pass.dispose();
            }
            const s=diamond();
            s.oral[78]=0;
            const p=build(s);
            p.draw(0);
            const before=[p.read(),p.read(-1)];
            const errors=[];
            for(const t of [1,NaN,-1,1.01,Infinity]) {
                try {p.draw(t,17);} catch(e){errors.push(e.missing??e.message);}
                if(!same(p.read(),before[0])||!same(p.read(-1),before[1])) throw Error('partial write');
            }
            p.dispose();
            return {cases,errors};
        }""")
    assert len(result['errors']) == 5 and result['errors'][0][0]['area'] == 1
    for case in result['cases']:
        cfg = case['options']
        sx, sy = cfg.get('sx', 1), cfg.get('sy', 1)
        for frame in case['frames']:
            t = frame['t']
            l, r = 3.25-t*cfg.get('left', 1), 8.25+t*cfg.get('right', 1)
            m = (l+r)/2
            poly = [[((11-x if cfg.get('mirror') else x)+.5)*sx-.5, (y+.5)*sy-.5]
                    for x, y in [(l, 6.25), (m, 6.25-2*t), (r, 6.25), (m, 6.25+1.5*t)]]
            cover = frame.pop('cover')
            frame['peak'] = max(abs(v-intersect(poly, i % (12*sx), i//(12*sx))) for i, v in enumerate(cover))
            frame['area'] = sum(cover)
            assert frame['peak'] < 1e-6 and frame['residual'] < 1e-4, frame
            assert abs(sum(cover)-1.75*t*(r-l)*sx*sy) < 1e-5
    return {**info, **result}


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2))

"""Run only the local WebGL2 module. No assets or frames leave the process group."""
import json
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
from playwright.sync_api import sync_playwright


def run(out, work, tiles, poses, frames=0, kind='eye'):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = Path(__file__).parent
    height, width = work.shape[:2]
    spec = dict(width=width, height=height, tiles=[], poses=poses, kind=kind)
    blob = bytearray(work.tobytes())
    for t in tiles:
        meta = t.copy()
        for key, dtype in [('planes', 'u1'), ('trace', '<f4'), ('columns', '<f4')]:
            blob.extend(np.asarray(meta.pop(key), dtype).tobytes())
        spec['tiles'].append(meta)
    files = {'/': ('text/html', b'<canvas></canvas><script type=module src="audit.mjs"></script>'),
             '/binding.bin': ('application/octet-stream', bytes(blob)),
             '/binding.json': ('application/json', json.dumps(spec).encode())}
    for name in ['audit.mjs', 'composite.mjs', 'native.frag', 'area.frag', 'mouth.frag']:
        files['/'+name] = ('text/javascript', (path/name).read_bytes())
    count = 0

    def intercept(route):
        nonlocal count
        req = route.request
        url = urlparse(req.url)
        if url.netloc == 'localhost' and url.path in files:
            mime, data = files[url.path]
            route.fulfill(content_type=mime, body=data)
        elif url.netloc == 'localhost' and url.path == '/frame/'+str(count) and req.method == 'POST':
            (out/f'{count}.bin').write_bytes(req.post_data_buffer)
            count += 1
            route.fulfill(status=204)
        else:
            route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
            args=['--use-angle=metal', '--disable-background-networking', '--enable-precise-memory-info'])
        page = browser.new_page()
        page.route('**/*', intercept)
        page.on('pageerror', lambda exc: print(exc, flush=True))
        page.goto('http://localhost/')
        page.wait_for_function('typeof verify === "function"', timeout=8000)
        info = page.evaluate('verify()')
        assert count == len(poses) and 'Metal' in info['device']
        info.update(browser=browser.version, samples=count)
        if frames:
            cdp = browser.new_browser_cdp_session()
            def times():
                return {str(p['id']): [p['type'], p['cpuTime']]
                        for p in cdp.send('SystemInfo.getProcessInfo')['processInfo']}
            def rss(pids):
                rows = subprocess.check_output(
                    ['ps', '-o', 'pid=,rss=', '-p', ','.join(pids)], text=True)
                return {p: int(k)*1024 for p, k in (r.split() for r in rows.splitlines())}
            info['rssStart'] = rss(times())
            info.update(start=datetime.now().astimezone().isoformat(), before=times())
            info['timings'] = page.evaluate('n=>bench(n)', frames)
            info.update(end=datetime.now().astimezone().isoformat(), after=times())
            info['rssEnd'] = rss(times())
        info['retired'] = page.evaluate('release()')
        info['contextLossRejected'] = page.evaluate('loss()')
        page.close()
        browser.close()
    (out/'runtime.json').write_text(json.dumps(info, indent=2))
    return info


def read_frame(out, i, work, tiles, kind='eye'):
    with (Path(out)/f'{i}.bin').open('rb') as f:
        canvas = np.fromfile(f, 'u1', work.size).reshape(work.shape)[::-1]
        native = []
        for t in tiles:
            shape = (t['h'], t['w'], 4)
            native.append(tuple(np.fromfile(f, dtype, np.prod(shape)).reshape(shape)
                                for dtype in (('u1', '<f4', '<f4') if kind == 'mouth' else ('u1', '<f4'))))
        assert not f.read(1)
    return canvas, native

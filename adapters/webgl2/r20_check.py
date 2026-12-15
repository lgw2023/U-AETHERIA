"""Private, loopback-only paired witness. The browser never sees reference pixels."""

import json
import subprocess
import sys
from fractions import Fraction
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import perf_counter, sleep

import numpy as np
from PIL import Image
from playwright.sync_api import sync_playwright

from adapters.loco.r14_witness import STAGE, save_json, topology
from adapters.loco.r16_witness import plan_for
from adapters.loco.r17_trace import arguments
from adapters.loco.r19_witness import builder
from adapters.loco.turn_parts import unpremultiply
from adapters.loco.turn_witness import ticks
from studio.server import Workshop

from .r20 import Model, encode, s

HERE = Path(__file__).parent
FOCUS = [
    20,
    21,
    22.5,
    29.88,
    34,
    41.17,
    47,
    52,
    52.5,
    56.9,
    60,
    66.25,
    67.5,
    70,
    72.75,
    78.5,
    78.75,
    84.5,
    85,
    87.329183,
    90,
    45,
    0,
]


def inputs(root):
    for path in sorted(root.glob("*/frames.json")):
        group = path.parent.name
        if group not in ("neutral", "tenths"):
            plan = plan_for(
                group[6:] + "-4step-R" if group.startswith("extra") else group
            )
            times = {
                float(t): t
                for t in ticks(plan.duration, 60) | ticks(plan.duration, None)
            }
        for row in json.loads(path.read_text()):
            q = row["yaw"]
            origin = s.ORIGIN
            kw = {}
            count = 0
            if "time" in row:
                time = row["time"]
                t = (
                    Fraction(int(row["file"][:4]), 240)
                    if group.startswith("extra")
                    else times.get(time, Fraction(str(time)))
                )
                pose = plan.sample(t)
                assert abs(q - pose.yaw) < 1e-10
                origin = np.array(STAGE.project(pose.root_world))
                kw = dict(feet=pose.feet, root_depth=pose.root_world[0])
                for foot in pose.feet:
                    ref = row["feet"][foot.side]
                    assert ref["world"] == list(foot.world) and ref["yaw"] == foot.yaw
                    assert ref["support"] == (foot.contact == "support")
                    if ref["support"]:
                        assert (
                            foot.world == foot.anchor_world
                            and foot.yaw == foot.contact_yaw
                        )
                        count += 1
            yield group, row["file"], q, origin, kw, count
    for q in FOCUS:
        yield "focus", str(q) + ".png", q, s.ORIGIN, {}, 0


def bounds(layer, shift, canvas=(564, 728)):
    v = []
    if layer["base"]:
        v.append(layer["base"]["xy"])
    for p in layer["passes"]:
        v.append(np.reshape(p["box"], (2, 2)) + shift)
    points = np.vstack(v)
    w, h = canvas
    if canvas != (564, 728):
        points = (points + .5) * [w / 564, h / 728] - .5
    x, y = np.maximum(0, np.floor(points.min(0)).astype(int) - 2)
    r, b = np.minimum([w, h], np.ceil(points.max(0)).astype(int) + 3)
    return [int(x), int(h - b), int(r - x), int(b - y)]


def packets(model, cases, canvas=(564, 728)):
    for group, file, q, origin, kw, count in cases:
        frame = model.pose(q, origin, **kw)
        for layer in frame["layers"]:
            layer["rect"] = bounds(layer, frame["shift"], canvas)
            if layer["id"].startswith("boot.") and "feet" in kw:
                foot = next(f for f in kw["feet"] if f.side == layer["id"][-1])
                assert foot.yaw == layer["angle"]
        yield frame


def hardware(model, cases, out, module="r20", diagnostic=True, consume=None, canvas=(564, 728)):
    order = sorted(range(len(cases)), key=lambda i: cases[i][0] != "focus")
    frames = iter(packets(model, (cases[i] for i in order), canvas))
    spec = encode(model.spec)
    (out / "contract.json").write_bytes(spec)

    class Local(Workshop):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if not self.local():
                return self.send_error(403)
            name = self.path[1:]
            if not name:
                return self.send_data(
                    f'<canvas width="{canvas[0]}" height="{canvas[1]}"></canvas>'.encode(), "text/html"
                )
            if name == "surface":
                return self.send_data(spec)
            if name in (module + ".frag", module + ".mjs"):
                return self.send_data((HERE / name).read_bytes(), "text/javascript")
            if name.startswith("texture/") and name[8:] in model.blobs:
                return self.send_data(model.blobs[name[8:]], "application/octet-stream")
            if name == "next":
                return self.send_data(encode(next(frames)))
            self.send_error(404)

        def do_POST(self):
            if (
                not self.local()
                or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or self.path != "/pixels"
            ):
                return self.send_error(403)
            length = int(self.headers["Content-Length"])
            assert length <= 64 * 1024**2
            data = self.rfile.read(length)
            assert len(data) == length
            self.server.latest = data
            self.send_data(b"{}")

    with (
        ThreadingHTTPServer(("127.0.0.1", 0), partial(Local, catalog={})) as server,
        sync_playwright() as pw,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=["--use-angle=metal", "--disable-background-networking"],
        )
        page = browser.new_page()
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        info = page.evaluate(
            """async ([module,diag])=>{const {Studio}=await import('/'+module+'.mjs');
          window.studio=new Studio(document.querySelector('canvas'),diag);
          return studio.load()}""",
            [module, diagnostic],
        )
        assert not any(
            x in info["renderer"].lower()
            for x in ["software", "swiftshader", "llvmpipe"]
        )
        info["version"] = browser.version
        save_json(out / "device.json", info)
        print(info, flush=True)
        # Avoid retaining multi-gigabyte POST bodies in Chromium's
        # debugging network log. Only the diagnostic endpoint receives
        # pixels. Playback never uses this transfer.
        for i in order:
            case = cases[i]
            rec = page.evaluate(
                """async diag=>{
                const f=await(await fetch('/next')).json(),chunks=[],layers={};
                let read=0;
                studio.draw(f,0,studio.sequence+1,false,(id,g)=>{
                    let {rect}=f.layers.find(l=>l.id===id),t=performance.now();
                    layers[id]=rect;
                    for(let j=0;j<(diag?4:1);j++)chunks.push(g.read(true,j,rect));
                    read+=performance.now()-t;
                });
                const t=performance.now();chunks.push(studio.read());read+=performance.now()-t;
                let retries=0;
                for(let retry=0;;retry++){
                    try{
                        let body;
                        if(!retry)body=new Blob(chunks);
                        else{
                            retries++;
                            const data=new Float32Array(chunks.reduce((n,a)=>n+a.length,0));
                            let cursor=0;
                            for(const a of chunks){data.set(a,cursor);cursor+=a.length;}
                            body=data.buffer;
                        }
                        const r=await fetch('/pixels',{method:'POST',body});
                        if(!r.ok)throw Error('readback '+r.status);
                        await r.text();break;
                    }catch(e){if(retry===3)throw e;await new Promise(r=>setTimeout(r,200));}
                }
                return {layers,read,diag,retries,cpu:f.cpu};
            }""",
                diagnostic and case[0] == "focus",
            )
            stem = out / str(i)
            if consume:
                consume(i, stem, server.latest, rec)
            else:
                stem.with_suffix(".bin").write_bytes(server.latest)
                stem.with_suffix(".meta").write_bytes(encode(rec))
            if i % 50 == 0:
                print(i, flush=True)
        release = page.evaluate("studio.dispose()")
        save_json(out / "release.json", release)
        assert not any(release.values())
        browser.close()
        server.shutdown()


def delta(a, b):
    assert np.isfinite(a).all() and np.isfinite(b).all()
    d = np.max(np.abs(a - b), axis=2)
    y, x = np.unravel_index(d.argmax(), d.shape)
    ay, ax = np.nonzero((a[..., 3] >= 127.5) != (b[..., 3] >= 127.5))
    return dict(
        peak=float(d[y, x]),
        xy=[int(x), int(y)],
        gt1=int((d > 1).sum()),
        gt4=int((d > 4).sum()),
        alpha=float(np.max(np.abs(a[..., 3] - b[..., 3]))),
        a128=len(ax),
        points=[
            [int(i), int(j), float(a[j, i, 3]), float(b[j, i, 3])]
            for j, i in zip(ay, ax)
        ],
    )


def pair(rig, case, stem, root, data=None, witness=None, canvas=(564, 728)):
    width_px, height_px = canvas
    group, file, q, origin, kw, count = case
    meta = json.loads(stem.with_suffix(".meta").read_bytes())
    raw = (
        np.frombuffer(data, "<f4")
        if data is not None
        else np.memmap(stem.with_suffix(".bin"), mode="r", dtype="<f4")
    )
    offset = 0

    def read(x, y, w, h, n):
        nonlocal offset
        length = n * w * h * 4
        a = raw[offset : offset + length].reshape(n, h, w, 4)[:, ::-1]
        offset += length
        return a

    fields = {}
    gpu = {}
    for name, rect in meta["layers"].items():
        x, y, w, h = rect
        arr = read(x, y, w, h, 4 if meta["diag"] else 1)
        gpu[name] = np.zeros((height_px, width_px, 4), "f")
        gpu[name][height_px - y - h : height_px - y, x : x + w] = arr[0]
        if meta["diag"]:
            assert np.isfinite(arr).all()
            fields[name] = dict(
                rect=rect,
                uvPeak=float(np.abs(arr[1]).max()),
                depthRange=[float(arr[2, ..., :2].min()), float(arr[2, ..., :2].max())],
                sampledCoverage=arr[2, ..., 2:].sum((0, 1), dtype=float).tolist(),
                localContribution=arr[3, ..., :2].sum((0, 1), dtype=float).tolist(),
                weight=arr[3, ..., 2:].sum((0, 1), dtype=float).tolist(),
            )
    final = read(0, 0, width_px, height_px, 1)[0]
    assert offset == raw.size
    draws, _ = rig.pose_parts(q, origin, 620, **kw)
    cpu = np.zeros_like(final)
    layers = {}
    transmission = np.ones((2, height_px, width_px), "f")
    refs = {}
    begin = perf_counter()
    for name, angle, vertices, amount in draws:
        im = np.zeros_like(cpu)
        rig.renderer.tracks[name].sample_into(im, angle, vertices, amount)
        s.over(cpu, im)
        if name not in gpu:
            assert not im.any()
            continue
        refs[name] = im
    cpu_ms = (perf_counter() - begin) * 1000
    for name in reversed(refs):
        x0, bottom, width, height = meta["layers"][name]
        y0 = height_px - bottom - height
        region = np.s_[y0 : y0 + height, x0 : x0 + width]
        a, b = refs[name][region], gpu[name][region]
        assert np.count_nonzero(a[..., 3]) == np.count_nonzero(refs[name][..., 3])
        diff = delta(a, b)
        diff["xy"] = [diff["xy"][0] + x0, diff["xy"][1] + y0]
        for point in diff["points"]:
            point[0] += x0
            point[1] += y0
        alphas = np.stack([a[..., 3], b[..., 3]])
        visible = transmission[:, region[0], region[1]] * alphas
        diff.update(
            raw=alphas.sum((1, 2), dtype=float).tolist(),
            visible=visible.sum((1, 2), dtype=float).tolist(),
            contribution=float(np.abs(visible[0] - visible[1]).max()),
        )
        transmission[:, region[0], region[1]] *= 1 - alphas / 255
        layers[name] = diff
    a, b = unpremultiply(cpu), unpremultiply(final)
    if witness:
        witness(cpu,final,a,b)
    if group != "focus":
        path = root / group / ("rgba" if "step" in group else "") / file
        prior = np.asarray(Image.open(path))
        drift = np.abs(a.astype(int) - prior)
        meta["drift"] = [
            int(drift.max()),
            int(np.any(drift, axis=2).sum()),
            int(((a[..., 3] >= 128) != (prior[..., 3] >= 128)).sum()),
        ]
        meta["gpuPrior"] = [
            int(np.any(prior != b, axis=2).sum()),
            int(((b[..., 3] >= 128) != (prior[..., 3] >= 128)).sum()),
        ]
        if meta["drift"][1]:
            # Separate layer copies introduce an additional float32 conversion
            # before over. Verify the historical, direct-into-stage path too.
            direct, _ = rig.draw(q, origin, 620, **kw)
            meta["directDrift"] = int(np.any(direct != prior, axis=2).sum())
            Image.fromarray(a).save(stem.with_suffix(".cpu.png"))
    else:
        Image.fromarray(a).save(stem.with_suffix(".cpu.png"))
        np.save(stem.with_suffix(".cpu.npy"), cpu)
    Image.fromarray(b).save(stem.with_suffix(".gpu.png"), compress_level=1)
    diff = delta(cpu, final)
    x, y = diff["xy"]
    diff["atPeak"] = {
        n: float(np.abs(refs[n][y, x] - gpu[n][y, x]).max()) for n in refs
    }
    diff["atA128"] = [
        {
            n: float(gpu[n][j, i, 3] - refs[n][j, i, 3])
            for n in refs
            if gpu[n][j, i, 3] != refs[n][j, i, 3]
        }
        for i, j, *_ in diff["points"]
    ]
    diff["bytePixels"] = int(np.any(a != b, axis=2).sum())
    if q == 67.5:
        diff["crown"] = int(
            np.any(a[52:154, 190:350] != b[52:154, 190:350], axis=2).sum()
        )
    one = topology(a[..., 3], 8)
    two = topology(b[..., 3], 8)
    return dict(
        group=group,
        file=file,
        yaw=q,
        support=count,
        read=meta["read"],
        historical=meta.get("drift"),
        direct=meta.get("directDrift", 0),
        gpuPrior=meta.get("gpuPrior"),
        cpu=cpu_ms,
        pose=meta["cpu"],
        layers=layers,
        fields=fields,
        final=diff,
        components=[t["islands"][1:] for t in (one, two)],
        holes=[t["holes"] for t in (one, two)]
        if one != two or q == 48.75 or file in ("0089.png", "0057.png")
        else None,
    )


def run():
    mode, root = sys.argv[-2:]
    del sys.argv[-2:]
    root = Path(root)

    def build(*a, **kw):
        r, ch, _, __, reg = builder(*a, **kw)
        return [Model(r, ch, reg) if mode == "gpu" else r]

    model, args = arguments(build)
    out = args.out
    (out / "commit.txt").write_bytes(
        subprocess.check_output(["git", "rev-parse", "HEAD"])
    )
    cases = list(inputs(root))
    assert len(cases) == 1619 + len(FOCUS) and sum(c[-1] for c in cases) == 1715
    if mode == "gpu":
        hardware(model, cases, out)
    else:
        shard, total = map(int, mode.split("/"))
        for i in range(shard, len(cases), total):
            stem = out.parent / "gpu" / str(i)
            for _ in range(2400):
                if (out.parent / "gpu.exit").exists() and not stem.with_suffix(
                    ".meta"
                ).exists():
                    raise RuntimeError("GPU producer ended early")
                if stem.with_suffix(".meta").exists():
                    break
                sleep(0.25)
            result = pair(model, cases[i], stem, root)
            (out / f"{i}.json").write_bytes(encode(result))
            if (i - shard) % (50 * total) == 0:
                print(i, result["final"]["peak"], flush=True)


if __name__ == "__main__":
    run()

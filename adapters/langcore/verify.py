# SPDX-License-Identifier: AGPL-3.0-only
"""Re-run fixed upstream lab acceptance, then measure filter path variants in sequence."""
import argparse
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import sys
import time

import numpy as np
from PIL import Image
import psutil
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
POSITIONS = {
    "blink-left": {"ParamEyeLOpen": 0},
    "blink-right": {"ParamEyeROpen": 0},
    "gaze": {"ParamEyeBallX": 0.65, "ParamEyeBallY": -0.3},
    "head": {"ParamAngleX": 8, "ParamAngleY": -4, "ParamAngleZ": 3},
    "breath": {"ParamBreath": 1},
    "physics": {"ParamHairSide2": 0.8, "ParamHairFront": 0.4},
    "combined": {"ParamAngleX": 8, "ParamEyeLOpen": 0.35, "ParamEyeBallX": 0.45, "ParamBreath": 0.8},
}


def browser(pw, *, port):
    address = f"http://127.0.0.1:{port}/"
    browser = pw.chromium.launch(
        executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        args=["--disable-background-networking", "--no-first-run", "--no-default-browser-check",
              "--use-angle=metal"])
    context = browser.new_context(viewport={"width": 1150, "height": 1500}, service_workers="block")
    blocked = []
    def route(request):
        if request.request.url.startswith((address, "data:", "blob:")):
            request.continue_()
        else:
            blocked.append(request.request.url)
            request.abort()
    context.route("**/*", route)
    page = context.new_page()
    page.goto(address + "spike.html")
    page.wait_for_function("!!window.spike")
    return browser, context, page, blocked


def decode(data):
    return Image.open(BytesIO(base64.b64decode(data.split(",")[1]))).convert("RGBA")


def save(root, name, value):
    (root / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def quality(port, output, common, reference):
    result = {}
    with sync_playwright() as pw:
        b, _, page, blocked = browser(pw, port=port)
        adapter = page.evaluate("spike.load('C03')")
        page.evaluate("spike.size(1086,1448)")
        frame = common.frame(page, [{}, 0, "bind"])
        frame.save(output / "gpu-bind.png")
        result["gpu_bind"] = common.metrics(frame, reference)
        assert result["gpu_bind"]["alpha"] == result["gpu_bind"]["silhouetteA1"] == result["gpu_bind"]["silhouetteA128"] == 0
        assert result["gpu_bind"]["(231, 228, 223)"]["max"] <= 1
        assert result["gpu_bind"]["(27, 30, 38)"]["max"] <= 1
        result["model"] = adapter
        page.evaluate("spike.size(372,496);spike.reset()")
        neutral = common.frame(page)
        result["poses"] = {}
        for name, position in POSITIONS.items():
            image = common.frame(page, [position])
            result["poses"][name] = common.metrics(image, neutral)["different"]
        assert all(result["poses"].values()), result["poses"]
        page.evaluate("spike.reset()")
        result["physics_step_samples"] = page.evaluate(
            "Array.from({length:16},(_,i)=>spike.draw({ParamAngleX:i/2},1/30).hair)")
        assert any(abs(x) > 0.001 for x in result["physics_step_samples"])
        page.evaluate("spike.reset()")
        assert common.digest(common.frame(page)) == common.digest(neutral)
        result["release"] = page.evaluate("spike.dispose()")
        assert not blocked and result["release"]["parts"] == 0
        b.close()
    save(output, "c03-gpu.json", result)
    return result


def calibrate(port, output, common, reference_png):
    data = "data:image/png;base64," + base64.b64encode(reference_png).decode()
    report = {}
    with sync_playwright() as pw:
        b, _, page, blocked = browser(pw, port=port)
        page.evaluate("spike.load('C03')")
        page.add_script_tag(path=HERE / "filter-probe.js")
        for w, h in [(186, 248), (372, 496)]:
            entry = report[str(w)] = {}
            captures = {}
            for mode in ("dual", "reuse", "single"):
                page.evaluate("a=>filterProbe.setup(...a)", [mode, w, h])
                page.evaluate("spike.reset()")
                neutral = decode(page.evaluate("filterProbe.frame({},0,true,true)"))
                if mode == "dual":
                    art = decode(page.evaluate("data=>filterProbe.reference(data)", data))
                poses = {}
                for name, params in POSITIONS.items():
                    poses[name] = decode(page.evaluate("p=>filterProbe.frame(p,0,false,true)", params))
                captures[mode] = neutral, poses
                neutral.save(output / f"scaled-{w}-{mode}.png")
                entry[mode] = {"neutral_against_original": common.metrics(neutral, art),
                               "counts": page.evaluate("filterProbe.counts()")}
            for mode in ("reuse", "single"):
                neutral, poses = captures[mode]
                previous, previous_poses = captures["dual"]
                entry[mode]["neutral_against_dual"] = common.metrics(neutral, previous)
                entry[mode]["poses_against_dual"] = {
                    name: common.metrics(image, previous_poses[name]) for name, image in poses.items()}
            expected = entry["dual"]["neutral_against_original"]
            assert expected["(231, 228, 223)"]["max"] == expected["(27, 30, 38)"]["max"] == 0, expected
            assert entry["reuse"]["neutral_against_dual"]["different"] == 0
            assert all(diff["different"] == 0 for diff in entry["reuse"]["poses_against_dual"].values())
        page.evaluate("filterProbe.stop();spike.dispose()")
        assert not blocked
        b.close()
    save(output, "scaled-quality.json", report)
    return report


def measurement(process, seconds, activity=None, frames=60):
    def readings():
        result = {}
        for p in [process] + process.children(recursive=True):
            try:
                times = p.cpu_times()
                result[p.pid] = (times.user + times.system, p.memory_info().rss)
            except psutil.Error:
                pass
        return result
    before = readings()
    start = time.perf_counter()
    submit_times = []
    stamps = []
    if activity:
        for index in range(frames):
            time.sleep(max(0, start + index / 30 - time.perf_counter()))
            stamps.append(time.perf_counter())
            submit_times.append(activity(index))
    time.sleep(max(0, start + seconds - time.perf_counter()))
    elapsed = time.perf_counter() - start
    after = readings()
    summary = dict(seconds=elapsed,
                   started_at_unix=time.time()-elapsed,
                   process_cpu_percent=100 * sum(after[k][0] - before[k][0]
                                                for k in after.keys() & before.keys()) / elapsed,
                   summed_rss_mib=sum(row[1] for row in after.values()) / 2**20,
                   gpu_time_collected=False)
    if activity:
        summary.update(frames=frames, submission_hz=(frames-1)/(stamps[-1]-stamps[0]),
                       submit_p50_ms=float(np.percentile(submit_times, 50)),
                       submit_p95_ms=float(np.percentile(submit_times, 95)))
    return summary


def performance(port, output, bench):
    results = {"platform": platform.platform(), "workers": {}, "lifecycle": [], "sequence": [],
               "units": "CPU percent of one core, summed browser process RSS in MiB"}
    with sync_playwright() as pw:
        for mode in ("dual", "reuse", "single"):
            for repeat in range(3):
                b, _, page, blocked = browser(pw, port=port)
                process = next(p for p in psutil.Process().children(recursive=True) if p.name() == "Google Chrome")
                empty = measurement(process, 1.25)
                page.evaluate("spike.load('C03')")
                loaded = measurement(process, 1.25)
                page.add_script_tag(path=HERE / "filter-probe.js")
                page.evaluate("a=>filterProbe.setup(...a)", [mode, 372, 496])
                for i in range(6):
                    page.evaluate("p=>filterProbe.frame(p,1/30,false,false)", bench.targets(i, "combined"))
                def frame(i):
                    return page.evaluate("p=>filterProbe.frame(p,1/30,false,false)", bench.targets(i, "combined"))
                running = measurement(process, 2, frame)
                stopped = measurement(process, 1.25)
                row = dict(empty=empty, loaded_still=loaded, active=running, stopped=stopped,
                           counts=page.evaluate("filterProbe.counts()"))
                row["increments"] = {
                    "load_vs_empty_cpu_pp": loaded["process_cpu_percent"] - empty["process_cpu_percent"],
                    "load_vs_empty_rss_mib": loaded["summed_rss_mib"] - empty["summed_rss_mib"],
                    "active_vs_loaded_cpu_pp": running["process_cpu_percent"] - loaded["process_cpu_percent"],
                    "stopped_vs_loaded_cpu_pp": stopped["process_cpu_percent"] - loaded["process_cpu_percent"],
                }
                results["workers"].setdefault(mode, []).append(row)
                results["sequence"].append((mode, repeat))
                assert not blocked
                page.evaluate("filterProbe.stop();spike.dispose()")
                b.close()
                save(output, "performance.json", results)
        b, _, pg, blocked = browser(pw, port=port)
        proc = next(p for p in psutil.Process().children(recursive=True) if p.name() == "Google Chrome")
        results["lifecycle_empty"] = measurement(proc, 1)
        pg.evaluate("""() => {
          const proto = WebGL2RenderingContext.prototype;
          window.allocations = {};
          for (const suffix of ['Texture','Buffer','VertexArray','Program']) {
            const live = new Set();
            allocations[suffix] = live;
            for (const op of ['create','delete']) {
              const method = proto[op + suffix];
              proto[op + suffix] = function(...args) {
                const result = method.apply(this,args);
                if (op === 'create' && result) live.add(result);
                else if (op === 'delete') live.delete(args[0]);
                return result;
              };
            }
          }
        }""")
        pg.evaluate("spike.dispose()")
        for index in range(24):
            pg.evaluate("spike.create();spike.load('C03')")
            pg.evaluate("spike.draw();spike.pixels();spike.dispose()")
            ctr = pg.evaluate("Object.fromEntries(Object.entries(allocations).map(([k,v])=>[k,v.size]))")
            assert all(value == 0 for value in ctr.values())
            results["lifecycle"].append(dict(cycle=index + 1, live_gl=ctr, **measurement(proc, .12)))
        results["lifecycle_after_idle"] = measurement(proc, 3)
        assert not blocked
        b.close()
    save(output, "performance.json", results)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("spike", type=Path)
    parser.add_argument("--port", type=int, default=18961)
    parser.add_argument("--out", type=Path, default=Path("evidence/langcore"))
    parser.add_argument("--neutral", type=Path, default=Path("private/c03/packages/current/neutral.png"))
    parser.add_argument("--quality-only", action="store_true")
    parser.add_argument("--performance-only", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(args.spike / "tests"))
    import common
    import bench
    import adapter
    import loco
    def isolated(pw):
        return browser(pw, port=args.port)
    def record(name, value):
        return save(args.out, name, value)
    for module in (common, bench, adapter, loco):
        module.browser = isolated
        module.save = record
        module.E = args.out
    if not args.performance_only:
        quality(args.port, args.out, common, Image.open(args.neutral))
        adapter.run()
        loco.run()
        calibrate(args.port, args.out, common, args.neutral.read_bytes())
    if not args.quality_only:
        performance(args.port, args.out, bench)


if __name__ == "__main__":
    main()

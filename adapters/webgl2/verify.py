"""Verify the independent adapter in Chrome and measure asynchronous and readback runs."""
import argparse
import base64
from collections import defaultdict
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import platform
import statistics
import subprocess

import numpy as np
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from studio.compiler import compile_recipe
from studio.io import digest, read_json
from studio.pose import draw, physics_pose, pose_frame


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


BROWSER_VERIFY = """async ({key, checks, names}) => {
  const {PoseEvaluator, Timeline, reviewTracks} = await import('/pose-runtime.mjs');
  const {RealtimePlayer} = await import('/realtime-player.mjs');
  const {WebGLPoseRenderer} = await import('/webgl-adapter.mjs');
  const base = '/package/' + key + '/';
  const [recipe, geo, manifest, report] = await Promise.all(
    ['recipe.json','geometry.json','manifest.json','report.json'].map(name => fetch(base + name).then(r => r.json())));
  const canvas = document.createElement('canvas');
  document.body.append(canvas);
  const adapter = new WebGLPoseRenderer(canvas);
  const textures = part => ({url:base+part.texture, key:manifest.files[part.texture].sha256});
  await adapter.load(recipe.canvas.size, geo.parts, textures);
  const evaluator = new PoseEvaluator(recipe, geo);
  const info = adapter.gl.getExtension('WEBGL_debug_renderer_info');
  const renderer = adapter.gl.getParameter(info?.UNMASKED_RENDERER_WEBGL ?? adapter.gl.RENDERER);
  const encode = pixels => {
    let data = '';
    for (let i = 0; i < pixels.length; i += 8192) data += String.fromCharCode(...pixels.subarray(i, i + 8192));
    return btoa(data);
  };
  const recorded = [];
  for (const {name, time, values} of checks) {
    const pose = evaluator.evaluate(values, time, {meshTargets:true});
    const repeat = evaluator.evaluate(values, time, {meshTargets:true});
    if (JSON.stringify(pose) !== JSON.stringify(repeat)) throw Error('Nondeterministic repeated pose');
    recorded.push({name, pose, pixels: encode(adapter.draw(pose, {synchronize:true}))});
  }
  const neutral = evaluator.evaluate();
  adapter.draw(neutral);
  const beforeStatic = {...adapter.report};
  for (let i = 0; i < 12; i++) adapter.draw(evaluator.evaluate({}, i));
  const afterStatic = {...adapter.report};
  const boundedSamples = {};
  for (const invalid of [NaN, Infinity, true]) {
    try { evaluator.evaluate({[names[0]]:invalid}); }
    catch (error) { boundedSamples[String(invalid)] = error.message; }
  }
  const recipeFold = structuredClone(recipe);
  const target = geo.parts[0].id;
  recipeFold.parameters.fold = {range:[0,1], effects:[{target, channel:'scale_x', gain:-2}]};
  for (const value of [.5, 1]) {
    try { new PoseEvaluator(recipeFold, geo).evaluate({fold:value}); }
    catch (error) { boundedSamples['fold-'+value] = error.message; }
  }
  let state = {};
  let now = performance.now();
  let lastFrame;
  const errors = [];
  const player = new RealtimePlayer(adapter, time => evaluator.evaluate(state, time), {now:() => now});
  player.onError = error => errors.push(error.message);
  player.onFrame = (_, frame) => lastFrame = frame;
  player.start({now});
  player.setSuspended(true);
  const idle = {ticks:player.ticks, draws:adapter.report.draws};
  state = {[names[0]]:recipe.parameters[names[0]].range[1]};
  now += 250;
  await new Promise(resolve => setTimeout(resolve, 150));
  const hidden = {ticks:player.ticks, draws:adapter.report.draws};
  player.setSuspended(false);
  const resumed = {time:lastFrame.time, currentPose:JSON.stringify(lastFrame) ===
    JSON.stringify(evaluator.evaluate(state,.25)), draws:adapter.report.draws};
  player.dispose();
  const originalDraws = adapter.report.draws;
  let complete;
  const asyncPlayer = new RealtimePlayer(adapter, () => new Promise(resolve => { complete = resolve; }));
  asyncPlayer.onError = error => errors.push(error.message);
  asyncPlayer.start();
  const stale = complete;
  asyncPlayer.stop();
  asyncPlayer.start();
  stale(neutral);
  await Promise.resolve();
  const rejectedAcrossGeneration = adapter.report.draws === originalDraws;
  await new Promise(requestAnimationFrame);
  const current = complete;
  await new Promise(requestAnimationFrame);
  const boundedAcrossTicks = current !== stale && complete === current;
  current(neutral);
  await Promise.resolve();
  const drewCurrent = adapter.report.draws === originalDraws + 1;
  await new Promise(requestAnimationFrame);
  const beforeStop = adapter.report.draws;
  asyncPlayer.stop();
  complete(neutral);
  await Promise.resolve();
  const rejectedAfterStop = adapter.report.draws === beforeStop;
  asyncPlayer.dispose();
  const timeline = new Timeline(evaluator, reviewTracks(recipe, report));
  const live = new RealtimePlayer(adapter, time => timeline.sample(time));
  const liveFrames = new Set();
  live.onFrame = (_, frame) => liveFrames.add(JSON.stringify(frame.parts));
  live.onError = error => errors.push(error.message);
  const liveStart = {...adapter.report};
  live.start();
  await new Promise(resolve => setTimeout(resolve, 400));
  live.dispose();
  const liveResult = {ticks:live.ticks, poses:liveFrames.size,
    draws:adapter.report.draws-liveStart.draws, readbacks:adapter.report.readbacks-liveStart.readbacks};
  const owned = adapter.ownership();
  const objects = Array.from(adapter.resources);
  adapter.dispose();
  const released = adapter.ownership();
  const stillAlive = objects.filter(([resource, kind]) => adapter.gl['is' + kind](resource)).map(([, kind]) => kind);
  canvas.remove();
  const budgetTest = new WebGLPoseRenderer(document.createElement('canvas'), {maxTextureBytes:1});
  let budgetRejected = false;
  try { await budgetTest.load(recipe.canvas.size, geo.parts, textures); }
  catch (error) { budgetRejected = error.message === 'Texture budget exceeded'; }
  return {recorded,renderer,beforeStatic,afterStatic,boundedSamples,idle,hidden,resumed,
    rejectedAcrossGeneration,boundedAcrossTicks,drewCurrent,rejectedAfterStop,liveResult,owned,released,stillAlive,budgetRejected,
    budgetReleased:budgetTest.ownership(),errors};
}"""


BENCH_SETUP = """async ({key}) => {
  const {PoseEvaluator, Timeline, reviewTracks} = await import('/pose-runtime.mjs');
  const {WebGLPoseRenderer} = await import('/webgl-adapter.mjs');
  const {RealtimePlayer} = await import('/realtime-player.mjs');
  const base = '/package/' + key + '/';
  const [recipe, geo, manifest, report] = await Promise.all(
    ['recipe.json','geometry.json','manifest.json','report.json'].map(name => fetch(base + name).then(r => r.json())));
  const canvas = document.createElement('canvas');
  document.body.append(canvas);
  const adapter = new WebGLPoseRenderer(canvas);
  await adapter.load(recipe.canvas.size, geo.parts, part => ({url:base+part.texture,key:manifest.files[part.texture].sha256}));
  const evaluator = new PoseEvaluator(recipe, geo);
  const timeline = new Timeline(evaluator, reviewTracks(recipe, report));
  const player = new RealtimePlayer(adapter, t => timeline.sample(t % 2.6));
  const timings = [];
  let nextTiming = 0;
  player.onFrame = ms => { timings[nextTiming] = ms; nextTiming = (nextTiming + 1) % 2048; };
  const snapshot = () => ({...adapter.report, ticks:player.ticks});
  adapter.draw(evaluator.evaluate());
  globalThis.r02 = {
    start: (sync, invisible) => { timings.length = nextTiming = 0; player.setSuspended(invisible);
                                  player.start({synchronize:sync}); return snapshot(); },
    tick: () => snapshot(),
    finish: () => { player.stop(); return {stats:snapshot(),timings}; },
    close: () => { player.dispose(); adapter.dispose(); canvas.remove(); return adapter.ownership(); }
  };
}"""


def package(label):
    path = ROOT / "fixtures" / label
    recipe = read_json((path / "recipe.json").read_bytes())
    files = compile_recipe(recipe, path)
    geo = read_json(files["geometry.json"])
    parts = geo["parts"]
    textures = {p["id"]: Image.open(BytesIO(files[p["texture"]])) for p in parts}
    checks = [{"name": "neutral", "values": {}, "time": 0}]
    for key, action in recipe["actions"].items():
        directions = [action["probe"]]
        if action["kind"] in ("gaze", "breath"):
            directions.append({name: recipe["parameters"][name]["range"][int(value < 0)]
                               for name, value in action["probe"].items()})
        for direction, probe in enumerate(directions):
            for fraction in (.25, .5, .75, 1):
                values = {name: value * fraction for name, value in probe.items()}
                if action["kind"] == "physics":
                    values = physics_pose(recipe, values)
                checks.append({"name": f"{key}/{direction}/{fraction}", "values": values, "time": fraction})
    return digest(files["manifest.json"])[:24], recipe, geo, textures, checks, read_json(files["report.json"])


def compare(result, recipe, geo, textures, checks, report, output):
    size = recipe["canvas"]["size"]
    metrics = {}
    frames = {}
    for observed, check in zip(result.pop("recorded"), checks, strict=True):
        name, values, time = (check[key] for key in ("name", "values", "time"))
        assert observed["name"] == name
        frame = pose_frame(recipe, geo["joint_order"], geo["parts"], values, time=time, mesh_targets=True)
        assert frame["canvas"] == observed["pose"]["canvas"] and frame["time"] == observed["pose"]["time"]
        worst = 0
        for expected, got in zip(frame["parts"], observed["pose"]["parts"], strict=True):
            assert expected["id"] == got["id"]
            for field in ("opacity", "matrix", "vertices"):
                worst = max(worst, float(np.max(np.abs(np.asarray(expected[field]) - got[field]))))
        assert worst < 1e-8, (name, worst)
        cpu = np.asarray(draw(recipe, geo["joint_order"], geo["parts"], textures, values)[0], dtype=np.int16)
        cpu[:, :, :3] = (cpu[:, :, :3].astype(np.int32) * cpu[:, :, 3:4] + 127) // 255
        gpu = np.frombuffer(base64.b64decode(observed["pixels"]), dtype=np.uint8).reshape(size[1], size[0], 4)[::-1]
        frames[name] = gpu
        difference = np.abs(cpu - gpu)
        silhouette = (cpu[:, :, 3] >= 128) != (gpu[:, :, 3] >= 128)
        fg = max(1, int(np.count_nonzero(cpu[:, :, 3] >= 128)))
        changed = int(np.count_nonzero(np.any(gpu != frames["neutral"], axis=2)))
        metric = dict(pose_target_max_error=worst, rgba_max_error=int(difference.max()),
                      channels_over_one=int(np.count_nonzero(difference > 1)),
                      alpha128_silhouette_different=int(silhouette.sum()),
                      cpu_foreground=fg, changed_pixels_from_neutral=changed)
        if name == "neutral":
            assert difference.max() <= 1 and not silhouette.any(), metric
        else:
            assert silhouette.sum() / fg <= .025, (name, metric)
            assert np.count_nonzero(difference > 16) / (fg * 4) <= .035, (name, metric)
            if name.endswith("/1"):
                assert changed > 0, (name, metric)
                Image.fromarray(gpu).save(output / (name.replace("/", "-") + "-premult.png"))
        metrics[name] = metric
    for name, action in recipe["actions"].items():
        side = action.get("side")
        if side is None:
            continue
        opposite = "right" if side == "left" else "left"
        index = next(p for p in geo["parts"] if p["semantic"] == "iris" and p["side"] == opposite)
        x, y, right, bottom = index["bounds"]
        assert np.array_equal(frames[name + "/0/1"][y:bottom, x:right], frames["neutral"][y:bottom, x:right])
    assert result["beforeStatic"]["draws"] == result["afterStatic"]["draws"]
    assert result["beforeStatic"]["presents"] == result["afterStatic"]["presents"]
    assert result["afterStatic"]["cacheHits"] == result["beforeStatic"]["cacheHits"] + 12
    assert result["idle"] == result["hidden"]
    assert result["resumed"]["currentPose"]
    assert len(result["boundedSamples"]) == 5
    for key in ("rejectedAcrossGeneration", "boundedAcrossTicks", "drewCurrent", "rejectedAfterStop", "budgetRejected"):
        assert result[key], (key, result[key])
    assert not any(result["released"].values()) and not any(result["budgetReleased"].values())
    assert not result["stillAlive"], result["stillAlive"]
    assert not result["errors"], result["errors"]
    assert result["liveResult"]["draws"] >= 8 and result["liveResult"]["poses"] >= 8
    assert result["liveResult"]["readbacks"] == 0
    result["frames"] = metrics
    result["capability_evidence"] = report["capability_evidence"]
    for kind, verdict in result["capability_evidence"].items():
        if verdict["continuous_motion_passed"]:
            verdict["renderer_passed"] = "WebGL2 / fixture"
            verdict["platform_passed"] = platform.platform()
    return result


def process_sample(cdp):
    processes = cdp.send("SystemInfo.getProcessInfo")["processInfo"]
    ids = ",".join(str(item["id"]) for item in processes)
    table = subprocess.run(["ps", "-o", "pid=,rss=", "-p", ids], check=True, text=True, capture_output=True)
    rss = {int(pid): int(kib) for pid, kib in (line.split() for line in table.stdout.splitlines())}
    return [{**process, "rss_kib": rss.get(process["id"])} for process in processes]


def trend(samples):
    by_role = defaultdict(list)
    for elapsed, records in samples:
        groups = defaultdict(list)
        for item in records:
            groups[item["type"]].append(item)
        for role, items in groups.items():
            by_role[role].append(dict(seconds=elapsed, pids=[p["id"] for p in items],
                                      cpu_seconds=sum(p["cpuTime"] for p in items),
                                      rss_mib=sum((p["rss_kib"] or 0) for p in items) / 1024))
    summary = {}
    for role, series in by_role.items():
        intervals = []
        for enter, exit in zip(series, series[1:]):
            if set(enter["pids"]) == set(exit["pids"]):
                intervals.append(100 * (exit["cpu_seconds"] - enter["cpu_seconds"]) /
                                 (exit["seconds"] - enter["seconds"]))
        summary[role] = dict(cpu_core_percent_median=statistics.median(intervals) if intervals else None,
                             rss_first=series[0]["rss_mib"], rss_last=series[-1]["rss_mib"],
                             rss_peak=max(p["rss_mib"] for p in series), series=series)
    return summary


def measure(page, cdp, key, seconds, output, soak):
    from time import monotonic

    page.evaluate(BENCH_SETUP, {"key": key})
    modes = [("asynchronous", False, False), ("synchronous", True, False), ("hidden", False, True)]
    if soak:
        modes = [("asynchronous-soak", False, False)]
    results = {}
    sample_file = output.with_name("process-samples.jsonl")
    sample_file.write_text("")
    for name, sync, hidden in modes:
        started = datetime.now(timezone.utc).isoformat()
        before = page.evaluate("args=>r02.start(...args)", [sync, hidden])
        start = monotonic()
        samples = [(0, process_sample(cdp))]
        interval = 15 if soak else .5
        while (elapsed := monotonic() - start) < seconds:
            page.wait_for_timeout(max(1, int(1000 * min(interval, seconds - elapsed))))
            samples.append((monotonic() - start, process_sample(cdp)))
            if soak:
                with sample_file.open("a") as stream:
                    stream.write(json.dumps({"elapsed": samples[-1][0], "processes": samples[-1][1]})+"\n")
        final = page.evaluate("r02.finish()")
        elapsed = monotonic() - start
        timings = final["timings"]
        counts = {field: final["stats"][field] - before[field] for field in ("draws", "presents", "readbacks", "ticks", "cacheHits")}
        if hidden:
            assert not any(counts.values()), counts
        else:
            assert counts["draws"] > elapsed * 10 and counts["presents"] == counts["draws"], counts
            # A synchronous cache hit still reads the current framebuffer.
            submitted = counts["draws"] + counts["cacheHits"]
            assert counts["readbacks"] == (submitted if sync else 0), counts
        results[name] = dict(started_utc=started, ended_utc=datetime.now(timezone.utc).isoformat(),
                             elapsed_seconds=elapsed, counts=counts, frames_per_second=counts["draws"] / elapsed,
                             submit_p50_ms=float(np.percentile(timings, 50)) if timings else None,
                             submit_p95_ms=float(np.percentile(timings, 95)) if timings else None,
                             process_roles=trend(samples))
        output.write_text(json.dumps(results, indent=2) + "\n")
    released = page.evaluate("r02.close()")
    assert not any(released.values()), released
    results["released"] = released
    output.write_text(json.dumps(results, indent=2) + "\n")


def run(args):
    args.output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chrome,
                                             args=["--disable-background-networking", "--use-angle=metal"])
        cdp = browser.new_browser_cdp_session()
        page = browser.new_page()
        page.route("**/*", lambda route: route.continue_() if
                   route.request.url.startswith(args.base + "/") else route.abort())
        page.goto(args.base + "/studio.css")
        if not args.soak:
            for name in ("wide", "tall"):
                key, recipe, geo, textures, checks, report = package(name)
                result = page.evaluate(BROWSER_VERIFY, {"key": key, "checks": checks, "names": list(recipe["parameters"])})
                evidence = args.output / name
                evidence.mkdir(exist_ok=True)
                result = compare(result, recipe, geo, textures, checks, report, evidence)
                (evidence / "verify.json").write_text(json.dumps(result, indent=2) + "\n")
            page.goto(args.base + "/realtime")
            page.locator("#model").select_option(label="wide-fixture.broad-chibi")
            expect(page.locator("#result")).to_have_text("216 × 96 px")
            page.locator("#play").click()
            page.wait_for_timeout(250)
            page.screenshot(path=args.output / "wide-live.png")
            page.locator("#stop").click()
            page.locator("#model").select_option(label="tall-fixture.elongated")
            expect(page.locator("#result")).to_have_text("132 × 316 px")
            page.locator("#play").click()
            page.wait_for_timeout(250)
            page.screenshot(path=args.output / "tall-live.png")
            page.set_viewport_size({"width": 390, "height": 780})
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            page.screenshot(path=args.output / "tall-mobile.png")
            page.goto(args.base + "/studio.css")
        key, *_ = package("tall")
        measure(page, cdp, key, args.seconds, args.output / "performance.json", args.soak)
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="http://127.0.0.1:18962")
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/webgl2")
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--soak", action="store_true")
    run(parser.parse_args())

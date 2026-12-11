"""Serve and validate independently registered WebGL2 walks against the offline reference."""
import argparse
from base64 import b64encode, b64decode
from contextlib import contextmanager
from fractions import Fraction as F
from functools import partial
from hashlib import sha256
import json
from collections import Counter
from http.server import HTTPServer
from pathlib import Path
import subprocess
from threading import Thread
from time import monotonic
from urllib.parse import urlsplit

import numpy as np
from jsonschema import Draft202012Validator
from PIL import Image
from playwright.sync_api import expect

from r04_leg_chain import (COUNT, DEFAULT_CHROME, MODES, SIDES, Cycle, Stage, StaggeredPlan,
                           WitnessWorkshop, load_profile, package_parts, package_registered, packet, quality, save, sync_playwright)
from r04_assets import ASSET_IDS, g02_strength, g03_strength
from s04_mask_recipe import build_s04_recipe, registration
from s05_mask_recipe import build_mask_recipe

HERE = Path(__file__).resolve().parent
BASE = "/package/legs/"


def package(rig, candidate, materials, output):
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    left = rig.spec["facing"] == "left"
    limit = 16 if candidate.stride_px == 16 else candidate.stride_px // 2
    if left:
        parts, bindings, curves = registration(rig, materials)
        chart = package_registered(rig, output, parts, bindings)
        chart["curves"] = curves
        recipe, alpha = build_s04_recipe(rig, parts, bindings, curves, limit)
        band = rig.native.R_NAMES[25]
    else:
        chart = package_parts(rig, materials, output)
        del chart["clipSize"]
        recipe, alpha = build_mask_recipe(rig, limit)
        band = rig.native.R_BAND
    for part in chart["parts"]:
        if part["id"] == band:
            part["role"] = "anatomical-right-leg-band"
    chart.update(profile=candidate.profile_id, tiers=list(candidate.steady_periods), motionLimit=limit,
                 upper=dict(forward=rig.spec.get("projection_sign", 1), stride=candidate.stride_px,
                            lift=max(candidate.lifts), near=rig.spec["facing"]))
    save(output / "chart.json", chart)
    schema = HERE.parents[1] / "schema/mask-recipe-v1.json"
    Draft202012Validator(json.loads(schema.read_bytes())).validate(recipe)
    save(output / "mask-recipe.json", dict(recipe=recipe,
                                         alpha={name: b64encode(data).decode() for name, data in alpha.items()}))
    return chart


def identity(part, values, **kwargs):
    x, y = part.xy
    w, h = part.image.size
    return dict(box=list(map(int, (x, y, x + w, y + h))), sha256=sha256(values).hexdigest(), **kwargs)


def reference(rig, engine, plan, candidate, output):
    output.mkdir(mode=0o700)
    rows, cases = [], []
    left = candidate.facing == "left"
    lining = ASSET_IDS["s04"]
    region = rig.check.BOX if left else rig.verify.LOWER
    rate = candidate.speed("low")
    for mode in MODES:
        plan.cycle = Cycle(1, mode, F(0), F(0), candidate.stride_px if mode == "steady" else candidate.transition_stride_px, rate, rate)
        for index in range(COUNT):
            phase = F(index, COUNT - 1)
            plan.active_s = plan.cycle.time_at_phase(phase)
            plan.now = F(len(rows), 60)
            walk = plan.snapshot()
            motion = packet(walk, 1, plan.scale)
            chains = {foot.side: foot.chain_px for foot in walk.feet}
            pose = rig.pose(chains)
            result = engine.evaluate(walk)
            parts = rig.scene.stack(pose)
            expected = {p.name: identity(p, p.mask.tobytes()) for p in parts if p.mask is not None}
            if left:
                increment = next(part for part in parts if part.name == lining)
                strength = g02_strength(pose.L, pose.R, rig.lining_reveal)
                coverage = int(np.rint(255 * strength))
                expected[lining] = identity(increment, bytes([coverage]) * (increment.image.width * increment.image.height))
            elif parts[0].visible:
                increment = parts[0]
                x, y = increment.xy
                w, h = increment.image.size
                support = (rig.scene.expected[y:y+h, x:x+w, 3] >= 128).astype(np.uint8) * 255
                strength = g03_strength(chains["L"], chains["R"], rig.native.smooth)
                # Native skips remapping G03 only when fully hidden.
                expected[ASSET_IDS["s05"]] = identity(increment, support.tobytes(), opacity=strength)
            cases.append(dict(mode=mode, phase=str(phase), motion=chains, expected=expected))
            rows.append(dict(mode=mode, phase=str(phase), motion=motion, native_root=walk.root_world,
                             soles={foot.side: list(actual.rigid_source_xy_px)
                                    for foot, actual in zip(walk.feet, result.feet, strict=True)}))
            native = Image.frombytes("RGBA", result.size, result.rgba8)
            native.crop(region).save(output / f"native-{len(rows)-1:03}.png")
    save(output / "offline-mask-hashes.json", cases)
    return rows


class PlanSession:
    def __init__(self, spec, candidate, clock=None):
        self.plan = StaggeredPlan(spec, candidate, Stage((0, 0), 1241))
        self.generation = 0
        start = monotonic()
        self.clock = clock or (lambda: F(str(monotonic() - start)))

    def sample(self, action=None):
        now = self.clock()
        if action is not None:
            if action in ("low", "high"):
                changed = self.plan.speed(action, now)
            elif action in ("play", "pause", "resume", "stop"):
                changed = getattr(self.plan, action)(now)
            else:
                raise ValueError("Unknown LOCO action")
            self.generation += int(changed)
        self.plan.advance(now)
        return packet(self.plan.snapshot(), self.generation, self.plan.scale)


class LiveWorkshop(WitnessWorkshop):
    def __init__(self, *args, session, **kwargs):
        self.session = session
        super().__init__(*args, **kwargs)

    def do_GET(self):
        path = urlsplit(self.path).path
        if self.local() and path == "/motion":
            self.send_data(json.dumps(self.session.sample()).encode())
        elif self.local() and path == BASE + "r05-live.mjs":
            self.send_data((HERE / "r05-live.mjs").read_bytes(), "text/javascript")
        elif self.local() and path in ("/live", "/live-page.mjs", "/live.css"):
            name, mime = {
                "/live": ("r05-live.html", "text/html"),
                "/live-page.mjs": ("r05-live-page.mjs", "text/javascript"),
                "/live.css": ("r05-live.css", "text/css"),
            }[path]
            self.send_data((HERE / name).read_bytes(), mime + "; charset=utf-8")
        else:
            super().do_GET()

    def do_POST(self):
        if not self.local() or not self.path.startswith("/motion/"):
            self.send_data(b'{}', status=403)
            return
        try:
            self.send_data(json.dumps(self.session.sample(self.path.removeprefix("/motion/"))).encode())
        except ValueError:
            self.send_data(b'{}', status=400)


@contextmanager
def server_for(package_dir, session, port=0):
    files = {p.name: p.read_bytes() for p in package_dir.iterdir() if p.suffix in (".json", ".png")}
    handler = partial(LiveWorkshop, session=session, catalog={"legs": {"name": session.plan.reach.profile_id, "files": files}})
    with HTTPServer(("127.0.0.1", port), handler) as server:
        yield server


def control_rows(spec, candidate):
    t = F(0)
    session = PlanSession(spec, candidate, lambda: t)
    rows, labels = [], {}

    def sample(name, now, action=None):
        nonlocal t
        t = now
        labels[name] = len(rows)
        rows.append(session.sample(action))
        return rows[-1]

    zero = F(0)
    low = candidate.steady_periods["low"]
    high = candidate.steady_periods.get("high")
    sample("idle", zero)
    sample("play", zero, "play")
    sample("arbitrary", low * F(73, 251))
    paused = sample("pause", low * F(4, 7), "pause")
    hold = sample("hold", low * F(4, 7) + F(3, 7))
    resumed = sample("resume", low * F(4, 7) + F(3, 7), "resume")
    assert paused["feet"] == hold["feet"] == resumed["feet"]
    assert paused["rootOffset"] == hold["rootOffset"] == resumed["rootOffset"]
    resumed_at = F(3, 7)
    if high is None:
        sample("steady", low * F(7, 8) + resumed_at)
        sample("stop", low * F(8, 7) + resumed_at, "stop")
        sample("brake", low * F(7, 4) + resumed_at)
        final = sample("final", low * 2 + resumed_at)
    else:
        sample("speed", low * F(7, 8) + resumed_at, "high")
        blend_start = resumed_at + 3 * low / 2
        blend_end = blend_start + 2 / (1 / low + 1 / high)
        sample("blend", (blend_start + blend_end) / 2)
        sample("fast", blend_end + high * F(2, 7))
        assert abs(session.plan.snapshot().measured_plan_velocity_px_s - float(candidate.speed("high"))) < 1e-10
        sample("stop", blend_end + high * F(3, 7), "stop")
        sample("brake", blend_end + high * F(5, 4))
        final = sample("final", blend_end + 2 * high)
    assert final["movement"][2] == "Idle" and final["rootOffset"][0] * session.plan.sign > 0
    assert all(foot["contact"] == "support" and foot["local"] == (0, 0) for foot in final["feet"])
    return dict(rows=rows, labels=labels)


def browser_check(chrome, server, parameters):
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=chrome,
                args=["--disable-background-networking", "--use-angle=metal"])
            page = browser.new_page()
            base = f"http://127.0.0.1:{server.server_port}"
            page.goto(base + "/catalog")
            report = page.evaluate((HERE / "r05-witness.mjs").read_text(), parameters)
            page.goto(base + "/live")
            state = page.locator("#status-motion")
            expect(state).to_have_attribute("data-state", "Idle")
            page.locator("#play").click()
            expect(state).to_have_attribute("data-state", "Starting")
            page.locator("#pause").click()
            expect(state).to_have_attribute("data-state", "Paused")
            held = page.locator("#root").inner_text()
            page.wait_for_timeout(125)
            assert held == page.locator("#root").inner_text()
            history = ["play", "pause"]
            if "high" in parameters["tiers"]:
                page.locator("#speed").select_option("high")
                history.append("high")
                expect(state).to_have_attribute("data-generation", str(len(history)))
            page.locator("#pause").click()
            history.append("resume")
            expect(state).to_have_attribute("data-generation", str(len(history)))
            page.locator("#stop").click()
            history.append("stop")
            expect(state).to_have_attribute("data-state", "Idle")
            expect(state).to_have_attribute("data-generation", str(len(history)))
            report["ui"] = dict(history=history, final_generation=len(history), root=page.locator("#root").inner_text())
            browser.close()
            return report
    finally:
        server.shutdown()
        worker.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--view", choices=("s04", "s05"), default="s05")
    parser.add_argument("--gait", choices=("d16", "d36", "d48"), default="d16")
    parser.add_argument("--candidate", action="store_true", help="Permit prerelease native profiles")
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    candidate, rig, engine, _ = load_profile(args.view, args.materials, args.gait, allow_candidate=args.candidate)
    package_dir = args.output / "package"
    chart = package(rig, candidate, args.materials, package_dir)
    session = PlanSession(rig.spec, candidate)
    if args.serve:
        with server_for(package_dir, session, args.port) as server:
            print(f"http://127.0.0.1:{server.server_port}/live", flush=True)
            server.serve_forever()
        return
    offline = args.output / "offline"
    rows = reference(rig, engine, StaggeredPlan(rig.spec, candidate, Stage((0, 0), 1241)), candidate, offline)
    parity = subprocess.run(["node", str(HERE / "r05-mask-check.mjs"), str(package_dir / "mask-recipe.json"),
                             str(offline / "offline-mask-hashes.json")], capture_output=True, text=True)
    (args.output / "mask-parity.json").write_text(parity.stdout)
    if parity.returncode not in (0, 1) or parity.stderr:
        raise RuntimeError(f"Mask comparison could not complete: {parity.stderr}")
    mask_report = json.loads(parity.stdout)
    failures = Counter(entry["id"] for entry in mask_report["failures"])
    if (args.view == "s05" and failures) or failures[ASSET_IDS["s04"]]:
        raise RuntimeError(f"Required mask comparison failed: {args.output}/mask-parity.json")
    contacts = {SIDES[side]: rig.contact[side]["source_xy_px"] for side in SIDES}
    with server_for(package_dir, session) as server:
        region = rig.check.BOX if args.view == "s04" else rig.verify.LOWER
        report = browser_check(args.chrome, server, dict(rows=rows, region=region, contacts=contacts,
                                                        tiers=chart["tiers"], scale=session.plan.scale,
                                                        protection=region if args.view == "s04" else [0, 1026, 1086, 1448],
                                                        controls=control_rows(rig.spec, candidate)))
    report["mask_reference"] = dict(compared=mask_report["masks"], differing_by_layer=dict(failures))
    costs = report.pop("costs")
    save(args.output / "frame-costs.json", costs)
    keys = ("poseMs", "maskMs", "maskAndPatchMs", "syncDrawMs", "uploadBytes")
    report["costs"] = {key: dict(p50=float(np.percentile([row[key] for row in costs[1:]], 50)),
                                p95=float(np.percentile([row[key] for row in costs[1:]], 95)),
                                max=max(row[key] for row in costs[1:])) for key in keys}
    report["cold_frame"] = costs[0]
    for name, data in report.pop("samples").items():
        (args.output / f"{name}.png").write_bytes(b64decode(data))
    quality(report, rig, chart, rows, offline, args.output)
    assert report["neutral"]["gpu_reference_premult_max"] == 0
    assert report["dynamic_peak_a128_difference"] <= 5


if __name__ == "__main__":
    main()

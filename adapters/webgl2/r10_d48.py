"""Compare S05 registered D36/D48 on the same native planner and WebGL2 renderer."""
import argparse
from base64 import b64decode, b64encode
from fractions import Fraction as F
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
from shutil import copyfile

from PIL import Image

from r05_live import DEFAULT_CHROME, PlanSession, control_rows, load_profile, save
from r07_near_arm import measure, stage_rows, summarize
from r08_s05_upper import UpperWorkshop
from r09_full_body import PROFILE_PATH
from s05_mask_recipe import build_mask_recipe

WINDOW = (400, 877, 760, 1360)
FPS = 30
STEADY_CYCLES = 3


def registered_package(source, output, profile, rig):
    profile_record = json.loads(PROFILE_PATH.read_bytes())["views"]["right"]
    for name, key in (("chart.json", "chartSha256"), ("mask-recipe.json", "maskRecipeSha256")):
        if sha256((source / name).read_bytes()).hexdigest() != profile_record[key]:
            raise ValueError(f"R09 S05 package identity mismatch: {name}")
    chart = json.loads((source / "chart.json").read_bytes())
    for part in chart["parts"]:
        texture = source / part["texture"]
        if sha256(texture.read_bytes()).hexdigest() != part["padded_png_sha256"]:
            raise ValueError(f"R09 S05 texture identity mismatch: {part['id']}")
    if profile.stride_px == 36:
        return source, chart

    output.mkdir(mode=0o700)
    for part in chart["parts"]:
        texture = source / part["texture"]
        copyfile(texture, output / texture.name)
    limit = profile.stride_px // 2
    chart.update(profile=profile.profile_id, motionLimit=limit, upper={**chart["upper"], "stride": profile.stride_px})
    assert chart["upper"] == dict(forward=1, stride=48, lift=9, near="right")
    recipe, alpha = build_mask_recipe(rig, limit)
    save(output / "chart.json", chart)
    save(output / "mask-recipe.json", dict(recipe=recipe,
         alpha={name: b64encode(data).decode() for name, data in alpha.items()}))
    return output, chart


def timeline(spec, profile):
    now = F(0)
    session = PlanSession(spec, profile, lambda: now)
    samples = [session.sample("play")]
    period = profile.steady_periods["low"]
    stop = period * (F(1, 2) + STEADY_CYCLES)
    # Sample off the boundary so the final committed steady cycle is unambiguous.
    stop -= F(1, 1000)
    stopped = False
    for index in range(1, 1 + int(5 * FPS)):
        time = F(index, FPS)
        if not stopped and time >= stop:
            now = stop
            session.sample("stop")
            stopped = True
        now = time
        samples.append(session.sample())
    assert samples[-1]["movement"][2] == "Idle"
    return samples


def encode_comparison(output, videos):
    for width, height in ((186, 248), (372, 496)):
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", f"{2*width}x{2*height}", "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264",
                   "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                   str(output / f"S05-D36-D48-{width}x{height}-light-dark.mp4")]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for pair in zip(*videos, strict=True):
                panel = Image.new("RGB", (2*width, 2*height))
                for column, frame in enumerate(pair):
                    for row, matte in enumerate(("light", "dark")):
                        with Image.open(BytesIO(b64decode(frame[f"{width}x{height}-{matte}"]))) as image:
                            panel.paste(image, (column*width, row*height))
                encoder.stdin.write(panel.tobytes())
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("D36/D48 comparison encode failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("materials", "registration", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    parser.add_argument("--samples", type=int, default=257)
    args = parser.parse_args()
    if args.samples < 5 or (args.samples - 1) % 4:
        parser.error("--samples must include neutral and quarter phase")
    args.output.mkdir(mode=0o700)
    videos, traces, comparisons = [], [], []
    for gait in ("d36", "d48"):
        output = args.output / gait
        output.mkdir(mode=0o700)
        profile, rig, _, _ = load_profile("s05", args.materials, gait, allow_candidate=True)
        package, chart = registered_package(args.registration / "package", output / "package", profile, rig)
        rows = stage_rows(rig.spec, profile, args.samples)
        sequence = control_rows(rig.spec, profile)
        controls = {key: sequence["rows"][idx] for key, idx in sequence["labels"].items()}
        contacts = {side: rig.contact[key]["source_xy_px"] for key, side in (("R", "right"), ("L", "left"))}
        video_rows = timeline(rig.spec, profile)
        report = measure(args.chrome, package, PlanSession(rig.spec, profile), rows, controls, contacts,
                         registered_upper=True, workshop=UpperWorkshop, box=WINDOW, video_rows=video_rows)
        save(output / "video-timeline.json", video_rows)
        videos.append(report.pop("video"))
        traces.append([row["rawArm"] for row in report["rows"] if row["track"] not in ("neutral", "sweep")])
        max_local_x = max(row["maxLocalX"] for row in report["rows"])
        engineering = summarize(report, chart, rig.scene.expected, output, box=WINDOW)
        report = json.loads((output / "report.json").read_text())
        coverage = report["coverage"]["bothA128"] == 0 and all(
            row["maxLocalHoles4"] == row["maxLocalHoles8"] == 0 for row in report["stages"].values())
        period = profile.steady_periods["low"]
        comparisons.append(dict(profile=profile.profile_id, gpuSamples=len(rows), upper=chart["upper"],
                                stridePx=profile.stride_px, periodSeconds=float(period),
                                rootTravelPx=[profile.stride_px // 4, profile.stride_px, profile.stride_px // 4],
                                stepsPerSecond=float(2 / period), maxLocalX=max_local_x,
                                display186PxPerSecond=float(profile.speed("low") * F(186, 1086)),
                                engineeringPass=engineering, sourceCoveragePass=coverage))
    encode_comparison(args.output, videos)
    arm_delta = max(abs(a - b) for a, b in zip(*traces, strict=True))
    passed = arm_delta < 1e-12 and all(row["engineeringPass"] and row["sourceCoveragePass"] for row in comparisons)
    save(args.output / "comparison.json", dict(passed=passed, profiles=comparisons, armControlMaxDelta=arm_delta,
         video=dict(columns=["D36", "D48"], rows=["light", "dark"], fps=FPS, steadyCycles=STEADY_CYCLES)))
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())

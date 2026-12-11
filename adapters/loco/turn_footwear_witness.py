# Public history archive. Ellipses replace local character registration data.
"""Render C03 footwear from independently sourced turn registrations."""
import argparse
from collections import deque
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from loco2.plan import Stage
from .turn import TurnPlan, TurnProfile
from .turn_parts import PartTrack, PartView
from .turn_witness import PROFILE, ticks


CHARTS = [PROFILE.with_name(f"c03-r13-{side}-boot.json") for side in ("left", "right")]
G01_SHA256 = "274d904130ea47c481f60b038ad5fc976049ae7b01fa4ac52c63aa1166b42a21"
FAR_LAYERS = ("L-G03-Far-Boot-Body", "L-G03-Far-Boot-Join", "L-Far-Boot-Body-Fragment",
              "L-G03-Far-Boot-Cuff", "L-Far-Boot-Cuff-Fragment")
G01_MASK = ...
SIZE = (290, 190)
ENDPOINTS = {
    "S05": ("R-Near-Boot-Body", "R-Near-Boot-Cuff"),
}


def boot_source(art, side_id, front, side, middle, far_package):
    canvas = Image.new("RGBA", (1086, 1448))
    if art == "G01":
        if sha256(middle.read_bytes()).hexdigest() != G01_SHA256:
            raise ValueError("Unexpected intermediate art bytes")
        raw = Image.open(middle)
        if raw.mode != "RGBA" or raw.size != canvas.size:
            raise ValueError("Unexpected intermediate art format")
        mask = Image.new("L", raw.size)
        ImageDraw.Draw(mask).polygon(G01_MASK[side_id], fill=255)
        raw.putalpha(Image.fromarray(np.minimum(np.array(mask), np.array(raw.getchannel("A")))))
        return raw
    if art == "E02":
        entries = {v["id"]: (v["texture"], v["bounds"][:2]) for v in
                   json.loads((front / "geometry.json").read_bytes())["parts"]}
        root = front
        layers = (f"Boot{side_id}", f"BootLip{side_id}")
    elif side_id == "L":
        root = far_package
        chart_bytes = (root / "chart.json").read_bytes()
        baseline = json.loads(PROFILE.with_name("r09-full-body-d36.json").read_bytes())
        if sha256(chart_bytes).hexdigest() != baseline["views"]["right"]["chartSha256"]:
            raise ValueError("Unexpected S05 far boot registration")
        entries = {}
        for part in json.loads(chart_bytes)["parts"]:
            if part["id"] in FAR_LAYERS:
                if sha256((root / part["texture"]).read_bytes()).hexdigest() != part["padded_png_sha256"]:
                    raise ValueError(f"Unexpected boot texture {part['id']}")
                entries[part["id"]] = (part["texture"], part["bounds"][:2])
        layers = FAR_LAYERS
    else:
        entries = {v["layer_name"]: (v["rgba_png"], v["origin_xy"]) for v in
                   json.loads((side / "owners.json").read_bytes())["original_layers_back_to_front"]}
        root = side
        layers = ENDPOINTS[art]
    for layer in layers:
        file, xy = entries[layer]
        canvas.alpha_composite(Image.open(root / file), tuple(xy))
    return canvas


def build(chart_path, front, side, middle, far_package):
    chart = json.loads(chart_path.read_bytes())
    views, evidence = [], {}
    for entry in chart["views"]:
        art = entry["artId"]
        raw = boot_source(art, chart["anatomicalSide"], front, side, middle, far_package)
        vertices = np.asarray(entry["vertices"], dtype=float).reshape(-1, 2)
        x0, y0 = np.floor(vertices.min(axis=0)).astype(int)-2
        x1, y1 = np.ceil(vertices.max(axis=0)).astype(int)+3
        bx0, by0, bx1, by1 = raw.getchannel("A").getbbox()
        assert x0 <= bx0 and y0 <= by0 and x1 >= bx1 and y1 >= by1
        pixels = np.asarray(raw.crop((x0, y0, x1, y1)))
        evidence[art] = dict(materialSha256=sha256(raw.tobytes()).hexdigest(), contact=entry["contactPx"],
                             visibility=entry["role"], isolatedA128=int(np.count_nonzero(pixels[..., 3] >= 128)))
        views.append(PartView(entry["yawDeg"], pixels, (x0, y0), tuple(entry["contactPx"]),
                              entry["heightPx"], vertices))
    triangles = [(k, k+1, k+6) if upper else (k, k+6, k+5)
                 for row in range(4) for col in range(4) for k in (5*row+col,) for upper in (True, False)]
    return PartTrack(chart["partId"], chart["anatomicalSide"], views, triangles), evidence


def components(mask):
    available = set(map(tuple, np.argwhere(mask)))
    sizes = []
    while available:
        queue = deque([available.pop()])
        count = 0
        while queue:
            y, x = queue.popleft()
            count += 1
            for point in ((y-1, x), (y+1, x), (y, x-1), (y, x+1)):
                if point in available:
                    available.remove(point)
                    queue.append(point)
        sizes.append(count)
    return sorted(sizes, reverse=True)


def samples(tracks, profile, start, end, rate, output=None):
    stage = Stage((155, 158), 1240)
    plan = TurnPlan(profile, start, end, (0, 0, 0), stage)
    times = sorted(ticks(plan.duration, rate))
    rows = []
    if output is not None:
        frame_dir = output / f"{start}-{end}"
        frame_dir.mkdir(mode=0o700)
    for index, time in enumerate(times):
        pose = plan.sample(time)
        rasters, feet = {}, {foot.side: foot for foot in pose.feet}
        for track in tracks:
            foot = feet[track.side]
            rasters[track.side] = track.raster(foot.yaw, foot.stage_xy, stage.body_height_px, SIZE)
        solid = {side: raster[..., 3] >= 128 for side, raster in rasters.items()}
        footprint = {}
        near_r = rasters["R"][..., 3].astype(float)/255
        for side, mask in solid.items():
            foot = feet[side]
            y, x = np.where(mask)
            ground_row = foot.stage_xy[1]
            visible = mask if side == "R" else (rasters[side][..., 3]*(1-near_r) >= 128)
            visible_y = np.where(visible)[0]
            comps = components(mask)
            footprint[side] = dict(footYaw=foot.yaw, contact=foot.contact, groundY=foot.world[1],
                                   rowErrorPx=float(y.max()-ground_row), contactRow=ground_row,
                                   solidBottom=int(y.max()), occupiedPixels=len(y), minX=int(x.min()),
                                   maxX=int(x.max()), coverageAtBottom=int(mask[y.max()].sum()),
                                   visibleBottom=int(visible_y.max()) if len(visible_y) else None,
                                   hiddenSolidPixels=int(np.count_nonzero(mask & ~visible)),
                                   islandSizes=comps)
        # Registered S05 order is L before R. When toes overlap, depth targets
        # are checked against that order, including the interval's swing feet.
        overlap = int(np.count_nonzero(solid["L"] & solid["R"]))
        order_matches_depth = not overlap or feet["R"].world[0] >= feet["L"].world[0]
        if output is not None:
            raw = Image.alpha_composite(Image.fromarray(rasters["L"]), Image.fromarray(rasters["R"]))
            frame = Image.new("RGB", (2*SIZE[0], SIZE[1]+34))
            for col, (color, ink) in enumerate((("#f3f4f8", "#313744"), ("#242833", "#e5e6f0"))):
                panel = Image.new("RGBA", (SIZE[0], frame.height), color)
                draw = ImageDraw.Draw(panel)
                draw.text((10, 4), f"{start} to {end} | footwear only", fill=ink)
                draw.text((10, 200), f"{float(time):.03f} s   body yaw {pose.yaw:.1f}°", fill=ink)
                draw.line((8, 159, SIZE[0]-9, 159), fill="#888b90", width=1)
                panel.alpha_composite(raw)
                frame.paste(panel.convert("RGB"), (col*SIZE[0], 0))
            frame.save(frame_dir / f"{index:03}.png")
        rows.append(dict(time=float(time), yaw=pose.yaw, feet=footprint, overlapPixels=overlap,
                         orderMatchesDepth=order_matches_depth))
    if output is not None:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-framerate", "60",
                        "-i", str(frame_dir / "%03d.png"), "-pix_fmt", "yuv420p", "-c:v", "libx264",
                        "-movflags", "+faststart", str(output / f"footwear-{start}-{end}-60Hz.mp4")], check=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("front", "side", "middle", "far_package", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700)
    profile = TurnProfile.read(json.loads(PROFILE.read_bytes()))
    entries = [build(chart, args.front, args.side, args.middle, args.far_package) for chart in CHARTS]
    tracks = [track for track, _ in entries]
    rows = {}
    for rate in (30, 60, None):
        for start, end in (("front", "right"), ("right", "front")):
            output = args.output if rate == 60 else None
            rows[f"{start}-{end}-{rate or 'irregular'}"] = samples(tracks, profile, start, end, rate, output)
    for track in tracks:
        for view in track.views:
            width, height = 1086, 1448
            initial = np.zeros((height, width, 4), dtype=np.uint8)
            x, y = view.source_origin
            h, w = view.pixels.shape[:2]
            initial[y:y+h, x:x+w] = view.pixels
            actual = track.raster(view.yaw, view.contact_xy, view.body_height, (width, height))
            assert np.array_equal(initial[..., 3], actual[..., 3]), (track.id, view.yaw)
            assert np.array_equal(initial[initial[..., 3] > 0], actual[initial[..., 3] > 0])
    frames = [row for group in rows.values() for row in group]
    report = dict(parts={track.id: evidence for track, evidence in entries}, rows=rows,
                  exactMaterialEndpoints=True, frames=len(frames),
                  scheduleFrames={key: len(value) for key, value in rows.items()},
                  overlapFrames=sum(row["overlapPixels"] > 0 for row in frames),
                  depthOrderMismatches=sum(not row["orderMatchesDepth"] for row in frames),
                  feet={side: dict(
                      maxAbsoluteRowErrorPx=max(abs(row["feet"][side]["rowErrorPx"]) for row in frames),
                      maxSupportRowErrorPx=max(abs(row["feet"][side]["rowErrorPx"])
                                               for row in frames if row["feet"][side]["contact"] == "support"),
                      multiIslandFrames=sum(len(row["feet"][side]["islandSizes"]) != 1 for row in frames))
                        for side in ("L", "R")})
    (args.output / "footwear.json").write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps({k: v for k, v in report.items() if k not in ("parts", "rows")}, indent=2))


if __name__ == "__main__":
    main()

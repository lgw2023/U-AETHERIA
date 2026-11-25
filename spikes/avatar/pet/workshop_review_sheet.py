"""Compose private light/dark contact sheets from the portrait view's actual trace."""

import argparse
import io
import json
from pathlib import Path

from PIL import Image, ImageCms, ImageDraw

from workshop_acceptance import EXPRESSIONS


def ordered_rows(trace):
    events = trace["events"]
    assert not trace["dropped"]
    idle = next(e for e in events if e["image_key"] == "portrait")
    rows = [("Idle", [idle])]
    for label, pose in zip(("Front", "Back", "Right", "Left", "Eat", "Work", "Wait"),
                           ("向下行走", "向上行走", "向右行走", "向左行走", "休闲", "工作", "等待确认")):
        frames = [e for e in events if e["selection"] == pose and e["event"] == "frame"]
        assert frames
        if pose in ("休闲", "工作"):
            frames.append(next(e for e in events if e["playback_id"] == frames[0]["playback_id"]
                               and e["event"] == "complete"))
        rows.append((label, frames))
    rows.append(("Expressions 1-8", [next(e for e in events if e["selection"] == name) for name in EXPRESSIONS]))
    return rows


def compose(directory, rows, out, backing_scale):
    srgb = ImageCms.createProfile("sRGB")
    for scale in (1, 2):
        w, h = 186 * scale, 248 * scale
        for name, color in (("light", "#f1f0ee"), ("dark", "#292d35")):
            # Each pose is retained at its measured pixel size. Split longer sequences across lines.
            lines = [(label, events[i:i+8]) for label, events in rows for i in range(0, len(events), 8)]
            width = max(len(events) for _, events in lines) * w
            sheet = Image.new("RGB", (width, len(lines) * (h + 22)), color)
            draw = ImageDraw.Draw(sheet)
            for index, (label, events) in enumerate(lines):
                y = index * (h + 22)
                draw.text((3, y + 3), label, fill="#17202b" if name == "light" else "#f3f3f3")
                for col, event in enumerate(events):
                    path = directory / event["capture"]
                    if scale != backing_scale:
                        path = path.with_stem(f"{path.stem}-offscreen-{scale}x")
                    with Image.open(path) as im:
                        assert im.size == (w, h)
                        if "icc_profile" in im.info:
                            profile = ImageCms.ImageCmsProfile(io.BytesIO(im.info["icc_profile"]))
                            rgba = ImageCms.profileToProfile(im, profile, srgb, outputMode="RGBA")
                        else:
                            rgba = im.convert("RGBA")
                        sheet.paste(rgba, (col*w, y+22), rgba)
            sheet.save(out / f"{name}-{scale}x.png", icc_profile=ImageCms.ImageCmsProfile(srgb).tobytes())


def main(opts):
    opts.output.mkdir(mode=0o700)
    if opts.follow:
        records = [json.loads(line) for line in opts.follow.read_text().splitlines()]
        events = {}
        sequence = []
        for r in records:
            if r["kind"] in ("workshop_trace", "workshop_shutdown"):
                assert not r["snapshot"]["dropped"]
                events.update((e["seq"], e) for e in r["snapshot"]["events"])
            if r["kind"] == "workshop_visual" and r["stages"][-1] in ("visual_committed", "interrupted", "completed"):
                sequence.append((r["operation"], r["state"], r["stages"][-1], r["generation"],
                                 r["command_id"], r["trace_seq"]))
        # Include manual replacements and intermediate clip frames in assignment order.
        linked = {n: [s[:5] for s in sequence if s[-1] == n] for n in events}
        mapping = [{**e, "receipts": linked[n]} for n, e in sorted(events.items())]
        (opts.output / "sequence.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2))
        if not mapping or any(not e.get("capture") for e in mapping):
            raise ValueError("incomplete native view capture")
        rows = [("Bound session / assignment sequence (see sequence.json)", mapping)]
        backing = next(r["scale"] for r in records if r["kind"] == "window")
    else:
        poses = json.loads((opts.images / "poses.json").read_text())
        rows, backing = ordered_rows(poses["trace"]), poses["window"]["scale"]
    compose(opts.images, rows, opts.output, backing)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--images", required=True, type=Path)
    cli.add_argument("--follow", type=Path, help="One visual residency session JSONL, instead of manual poses.json")
    cli.add_argument("--output", required=True, type=Path)
    main(cli.parse_args())

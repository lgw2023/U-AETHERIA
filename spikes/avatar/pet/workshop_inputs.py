"""Verified DeepSeek inputs and explicit generated fixtures for private acceptance tools."""

from hashlib import sha256
from pathlib import Path
import os
import struct
import zlib

from portraits import read_portrait
from workshop import CLIPS, CLIP_TIMING_OVERRIDES, IDLE, read_workshop


EXPRESSIONS = ("自然微笑", "平静", "惊讶", "害羞", "鼓腮", "闭眼轻笑", "认真", "委屈")
REPOSITORY = Path(__file__).resolve().parents[3]


def prepare_output(path):
    """Reserve a fresh private output directory outside the source checkout."""
    output = Path(path).expanduser().resolve()
    if output == REPOSITORY or output.is_relative_to(REPOSITORY):
        raise ValueError("acceptance output must be outside the repository")
    os.umask(0o077)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    return output


def _png(width, height, seed, *, board=False):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    palette = ((68, 128, 170), (198, 123, 72), (112, 149, 81), (160, 98, 143),
               (91, 102, 175), (164, 142, 58), (67, 148, 137), (168, 91, 91))
    rows = []
    for y in range(height):
        row = bytearray(b"\0")
        for x in range(width):
            if board:
                color = palette[min(7, x * 8 // width)]
                pixel = (*color, 255)
            elif width // 5 <= x < 4 * width // 5 and height // 10 <= y < 9 * height // 10:
                color = ((43 + 37 * seed) % 216 + 20,
                         (77 + 67 * seed) % 216 + 20,
                         (113 + 97 * seed) % 216 + 20)
                pixel = (*color, 150 if x < width // 3 else 255)
            else:
                pixel = (0, 0, 0, 0)
            row.extend(pixel)
        rows.append(row)
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def _synthetic_inputs():
    stems = list(dict.fromkeys(step for _, steps, _ in CLIPS for step in steps))
    frames, media = {}, {}
    for index, stem in enumerate(stems):
        side = 229 if stem.endswith(("_工作", "_等待确认")) else 256
        # Vary the corner-free interior too, so every source frame has its own identity.
        data = _png(side, side, index)
        route = "workshop/frame-" + sha256(data).hexdigest()
        frames[stem] = route
        media[route] = (data, "image/png")
    media["portrait"] = media[frames[IDLE]]
    media["workshop/expressions"] = (_png(4000, 665, 0, board=True), "image/png")
    clips = [{"name": name, "frames": [frames[stem] for stem in steps],
              "ms": CLIP_TIMING_OVERRIDES.get(("DeepSeek", name), durations),
              "mirror": name == "向左行走"} for name, steps, durations in CLIPS]
    return {"expressions": list(EXPRESSIONS), "clips": clips,
            "expression_crop": [16, 82, 468, 552],
            "frame_drop_fraction": {frames["背面_并腿过渡"]: 20 / 256}}, media


def load_inputs(pack=None, *, synthetic=False):
    """Use either the pinned complete original pack or explicitly synthetic pixels."""
    if synthetic == (pack is not None):
        raise ValueError("choose exactly one of --pack or --synthetic")
    if synthetic:
        options, media = _synthetic_inputs()
    else:
        portrait = read_portrait("DeepSeek", root=Path(pack))
        options, media = read_workshop("DeepSeek", root=Path(pack))
        if portrait is None:
            raise ValueError("verified DeepSeek idle portrait is missing")
        media = {**media, "portrait": portrait}
    if tuple(options.get("expressions", ())) != EXPRESSIONS or "workshop/expressions" not in media:
        raise ValueError("the verified eight-expression DeepSeek board is required")
    clips = options.get("clips", [])
    if [clip.get("name") for clip in clips] != [name for name, _, _ in CLIPS]:
        raise ValueError("all seven DeepSeek clips are required for acceptance")
    for clip, (name, steps, durations) in zip(clips, CLIPS, strict=True):
        expected = CLIP_TIMING_OVERRIDES.get(("DeepSeek", name), durations)
        if len(clip.get("frames", [])) != len(steps) or tuple(clip.get("ms", ())) != tuple(expected):
            raise ValueError(f"incomplete or unexpected clip: {name}")
        if bool(clip.get("mirror", False)) != (name == "向左行走"):
            raise ValueError(f"unexpected mirror setting: {name}")
        if any(route not in media for route in clip["frames"]):
            raise ValueError(f"missing verified frames: {name}")
    return options, media


def asset_provenance(media):
    """Record identities without exposing local source paths or embedding image bytes."""
    return [{"route": route, "sha256": sha256(data).hexdigest(), "size_bytes": len(data), "mime": mime}
            for route, (data, mime) in sorted(media.items())]


def review_scenes(options):
    scenes = [{"id": "idle", "kind": "idle", "name": "全身待机"}]
    scenes.extend({"id": f"expression-{index}", "kind": "expression", "name": name,
                   "expression_index": index} for index, name in enumerate(options["expressions"]))
    for clip_index, clip in enumerate(options["clips"]):
        for frame_index, (route, duration) in enumerate(zip(clip["frames"], clip["ms"], strict=True)):
            scenes.append({"id": f"clip-{clip_index}-frame-{frame_index}", "kind": "frame",
                           "name": f"{clip['name']} · {frame_index + 1}/{len(clip['frames'])}",
                           "clip": clip["name"], "frame_index": frame_index, "route": route,
                           "duration_ms": duration, "mirror": bool(clip.get("mirror", False))})
    return scenes

"""Deterministic, self-contained playback packages (no executable content)."""
import re

from .action_stage import ActionStage
from .compiler import compile_recipe
from .io import digest, json_bytes, read_json

MAGIC = b"AVATAR-STUDIO/1\n"
MAX_BYTES = 96 * 1024 * 1024
DEFAULT_INPUT = {"touch": ["front", "left"], "wave": ["front"],
                 "hitAlpha": 128, "resumeWalk": True}


def validate(data):
    if data.get("adapter") != "c03-stage-v1" or data.get("fps") != 30:
        raise ValueError("Unsupported playback profile")
    for field in ("base", "revision"):
        if not re.fullmatch(r"[0-9a-f]{64}", data[field]) or data["variant"][field] != data[field]:
            raise ValueError("Playback identity mismatch")
    config = data["interaction"]
    for key in ["touch", "wave"]:
        if not isinstance(config[key], list) or not set(config[key]) <= set(DEFAULT_INPUT[key]):
            raise ValueError("Unbound view")
    if (type(config["hitAlpha"]) is not int or not 1 <= config["hitAlpha"] <= 255
            or type(config["resumeWalk"]) is not bool):
        raise ValueError("Bad interaction parameters")
    rig = data["rig"]
    if not all(rig[k] for k in ("model", "profile", "link", "bank", "right", "tracks", "left", "charts")):
        raise ValueError("Incomplete action package")
    if not all(len(rig["bank"][k]) == 43 for k in ("in", "out")):
        raise ValueError("Incomplete turn")
    if not data["variant"]["textures"] or not data["variant"]["textures"].keys() <= rig["model"]["textures"].keys():
        raise ValueError("Unbound texture")
    return data


def encode(data):
    body = json_bytes(validate(data))
    result = MAGIC + digest(body).encode() + b"\n" + body
    if len(result) > MAX_BYTES:
        raise ValueError("Package exceeds 96 MiB")
    return result


def decode(blob):
    if len(blob) > MAX_BYTES or not blob.startswith(MAGIC):
        raise ValueError("Invalid package header")
    checksum, _, body = blob[len(MAGIC):].partition(b"\n")
    if checksum != digest(body).encode():
        raise ValueError("Invalid package checksum")
    return validate(read_json(body))


def export(stage, folder, revision, interaction=None):
    variant = stage.variant(folder, revision)
    return encode(dict(adapter="c03-stage-v1", fps=30, base=stage.base, revision=revision,
                       interaction=DEFAULT_INPUT if interaction is None else interaction,
                       rig=stage.rig, variant=variant))


def build(args):
    files = compile_recipe(read_json(args.recipe.read_bytes()), args.recipe.parent)
    stage = ActionStage(args.stage, {digest(files["manifest.json"])[:24]: {"files": files}})
    interaction = read_json(args.interaction.read_bytes()) if args.interaction else None
    blob = export(stage, args.versions, args.revision, interaction)
    with args.out.open("xb") as stream:
        stream.write(blob)
    return dict(sha256=digest(blob), bytes=len(blob), revision=args.revision)

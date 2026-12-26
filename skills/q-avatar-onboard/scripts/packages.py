"""Build unsigned payloads in memory, verify the renderer, then sign locally."""

import io
import json
import struct
import subprocess
import sys

from art import SIZE, plate_keys
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from ensure_workbench import KEYS, METAL, require, run
from float_pack import digest
from PIL import Image


def rig():
    walk = []
    for frames, dx in [
        ([5, 6, 5, 7], -12),
        ([2, 3, 2, 4], 0),
        ([5, 6, 5, 7], 12),
        ([None, 0, None, 1, None], 0),
    ]:
        walk.extend([f"stroll/{i}" if i is not None else "full/E02", 175, dx > 0, dx] for i in frames)
    clips = {"stroll": walk}
    for name, times in (("primary", [300, 335, 420, 640]), ("secondary", [470, 305, 735, 600, 1120])):
        clips[name] = [
            [name + "/" + ("rest" if i == 4 else str(i)), ms, False, 0] for i, ms in enumerate(times)
        ]
    return dict(
        tracks=clips,
        faces=[f"full/E{i:02}" for i in (2, 1, 3, 4, 5, 6, 7, 8)],
        states=dict(
            idle=[0, 0, 0, 1],
            engaged=[1, -6, -1, 1.2],
            settled=[0, 4, 0.65, 0.65],
            fading=[7, 7, -1.5, 0.4],
            listening=[6, -3, 0.8, 0.65],
            thinking=[4, -2, 2.6, 0.7],
            speaking=[0, -3, -0.65, 1.1],
            tapHead=[3, -4, 1.8, 1],
            tapFace=[2, -3, -2, 1],
            greet=[5, -3, 1.4, 1],
        ),
        period=4.6,
        lid=5,
        vowel=2,
        pivot=[175, 550],
        tip=[104, 482],
        patches=[[176, 222, 88, 68], [282, 222, 89, 68], [248, 280, 50, 36]],
        zones=[
            [0.19, 0.074, 0.62, 0.253],
            [0.31, 0.327, 0.38, 0.113],
            [0.31, 0.44, 0.38, 0.16],
            [0.19, 0.62, 0.155, 0.11],
        ],
    )


def pack(job, portrait):
    model = rig()
    paths = {key: job / (key + ".png") for key in plate_keys(job)}
    if (job / "geometry-lock.json").exists():
        marks = json.loads((job / "geometry-lock.json").read_text())["points"]
        patches = []
        for side in ("left_eye", "right_eye"):
            x, y = marks[side]
            patches.append([round(x / 2) - 35, round(y / 2) - 28, 70, 54])
        model["patches"] = patches + [[253, 288, 40, 18]]
    if (job / "motion.json").is_file():
        clips = json.loads((job / "motion.json").read_text())
        model["tracks"] = clips
    if portrait:
        model["portrait"] = "portrait/eyes-lips-v1"
        model["eyeAtlases"] = {key: "portrait/" + key for key in model["faces"][1:]}
        for key in model["faces"]:
            paths[model["eyeAtlases"].get(key, model["portrait"])] = job / (
                key.split("/")[1] + "-atlas.png"
            )
    data = bytearray([0])
    images = {}
    for key, path in sorted(paths.items()):
        im = Image.open(path)
        plate = not key.startswith("portrait/")
        require(im.mode == "RGBA" and im.size == (SIZE if plate else (1152, 1152)), path)
        stream = io.BytesIO()
        if plate:
            x, y, w, h = im.getbbox()
            require(min(x, y, SIZE[0] - w, SIZE[1] - h) >= 2, path)
            im = im.resize((543, 724), Image.Resampling.LANCZOS)
        im.save(stream, "PNG")
        png = stream.getvalue()
        images[key] = [len(data), len(png), digest(png), *im.size]
        data.extend(png)
    manifest = json.dumps(
        dict(adapter="float-v1", version=1, rig=model, images=images), sort_keys=True, separators=(",", ":")
    ).encode()
    blob = struct.pack("<8sQ64s", b"FLOATMT1", len(manifest), digest(manifest).encode()) + manifest + data
    require(len(blob) <= 96 << 20, "package budget")
    return blob


def pair(path):
    sig = path.with_suffix(".avatar.sig").read_bytes()
    data = path.read_bytes()
    require(0 < len(sig) <= 128 and data.startswith(b"FLOATMT1") and len(data) <= 96 << 20, path)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), (KEYS / "Avatar.p256").read_bytes())
    pub.verify(sig, data, ec.ECDSA(hashes.SHA256()))
    return bytes([len(sig)]) + sig + data


def packages(job, slug):
    return [job / f"{slug}-q-{k}.avatar" for k in ("fp1", "portrait")]


def compile_and_sign(job, slug):
    from geometry import audit_front, verify_package, render_check

    audit_front(job)
    binary = job / "FloatTests"
    run(
        "xcrun",
        "clang++",
        "-std=c++20",
        "-O3",
        "-fobjc-arc",
        "-framework",
        "Cocoa",
        "-framework",
        "Metal",
        "-framework",
        "QuartzCore",
        METAL / "FloatTests.mm",
        "-o",
        binary,
    )
    paths = packages(job, slug)
    for portrait, path in enumerate(paths):
        dest = job / ("portrait" if portrait else "fp1")
        dest.mkdir(exist_ok=True)
        blob = pack(job, portrait)
        verify_package(job, blob)
        path.write_bytes(blob)
        with (dest / "matrix.log").open("w") as log:
            run(binary, path, METAL / "Audit.metal", dest, stdout=log, stderr=subprocess.STDOUT)
        render_check(job, (dest / "neutral.bgra").read_bytes(), "metal-" + dest.name)
    log = run(
        sys.executable, METAL / "portrait_routes_check.py", binary, paths[1], stdout=subprocess.PIPE
    ).stdout
    tracks = (
        json.loads((job / "motion.json").read_text()) if (job / "motion.json").exists() else rig()["tracks"]
    )
    routes = 8 * (8 + sum(map(len, tracks.values())))
    require(f"PASS {routes} ".encode() in log, "route matrix")
    (job / "routes.log").write_bytes(log)
    key = serialization.load_pem_private_key((KEYS / "local.pem").read_bytes(), password=None)
    for path in paths:
        sig = key.sign(path.read_bytes(), ec.ECDSA(hashes.SHA256()))
        path.with_suffix(".avatar.sig").write_bytes(sig)
        pair(path)

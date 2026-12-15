"""Hash the actual frozen inputs, excluding machine-specific paths and QA files."""

from hashlib import sha256
import hashlib
import json
import os
from pathlib import Path

from adapters.webgl2 import r27, r28_mouth

ROOT = Path(__file__).parent
ENTRY = "C03/front/R09-D36"
CAPABILITIES = ["R21-WebGL2", "R24-Metal", "R25-Idle", "R27-Think+Smile", "R28-Mouth2D"]
SLOTS = (
    "front",
    "right",
    "middle",
    "package",
    "head",
    "art",
    "materials",
    "left",
    "registration",
    "wave",
    "motions",
    "face",
)


def manifest(inputs):
    if len(inputs) != 9:
        raise ValueError("expected frozen R30 inputs")
    roots = [
        *inputs,
        os.environ["WAVE_PSD"],
        os.environ["MOTION_ROOT"],
        os.environ["FACE"],
    ]
    files = {}
    for slot, base in zip(SLOTS, roots, strict=True):
        root = Path(base).resolve(strict=True)
        if root.is_file():
            names = ["."]
        elif slot == "face":
            names = sorted({**r27.SOURCES, **r28_mouth.ART})
        else:
            names = sorted(
                str(p.relative_to(root))
                for p in root.rglob("*")
                if p.is_file()
                and not any(x.startswith(".") for x in p.relative_to(root).parts)
            )
        if not names:
            raise ValueError("empty asset slot " + slot)
        for name in names:
            path = root if name == "." else root / name
            with path.open("rb") as stream:
                files[slot + "/" + name] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    return dict(
        entry=ENTRY,
        capabilities=CAPABILITIES,
        version="31.1",
        composition="QIGUANG-C03-R09-FULL-BODY-D36",
        files=files,
    )


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def verify(inputs):
    from aetheria_m0.outfits import C03

    actual = canonical(manifest(inputs))
    if (
        actual != (ROOT / "c03.json").read_bytes()
        or sha256(actual).hexdigest() != C03["digest"]
    ):
        raise ValueError("unregistered C03 input")
    return C03.copy()

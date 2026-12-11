"""Reproduce the S04 sole from all six frozen LOCO-R02-B boot textures."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from loco2.assets import ROOT, digest
from loco2.s04 import FrozenS04

from r11_sole import ARCHIVE, ARCHIVE_SHA256, measure_sole

PROFILE = Path(__file__).parent / "profiles/s04-r12-sole-v1.json"
MANIFEST = ROOT / "data/frozen-s04.json"
BOOT = {
    "L": {"L-Near-Boot-Body", "L-Near-Boot-Cuff"},
    "R": {"C-G01-R-Boot-Body", "C-G01-R-Boot-Cuff",
          "R-Far-Boot-Body-Fragment", "R-Far-Boot-Cuff-Fragment"},
}
EXPECTED = {"L": (13516, [[441, 485]]), "R": (14339, [[449, 504]])}


def build(output):
    if digest(ROOT / ARCHIVE) != ARCHIVE_SHA256:
        raise ValueError("LOCO-R02-B source archive identity mismatch")
    rig = FrozenS04()
    manifest = json.loads(MANIFEST.read_bytes())
    sides = {}
    with ZipFile(ROOT / ARCHIVE) as archive:
        for label, side in (("left", "L"), ("right", "R")):
            sources, layers = [], []
            for part in rig.neutral_stack:
                if part.name not in BOOT[side]:
                    continue
                layers.append(rig.native.Part(part.name, part.image, part.xy, True))
                key = f"output/parts/{part.name}.png"
                path = f"frozen-s04/{key}"
                checksum = manifest[key]["sha256"]
                if sha256(archive.read(path)).hexdigest() != checksum:
                    raise ValueError(f"Frozen archive texture mismatch: {path}")
                sources.append(dict(id=part.name, path=path, sha256=checksum, sourceOrigin=part.xy))
            record = measure_sole(rig.lower(layers)[..., 3], [rig.check.X0, rig.check.Y0],
                                  baseline=rig.contact[side], sources=sources, side=side, output=output,
                                  heel_sign=1)
            if (record["pixels"], record["neutral"]["spansXHalfOpen"]) != EXPECTED[side] or (
                    record["neutral"]["y"] != 1322 or len(sources) != (2 if side == "L" else 4)):
                raise ValueError(f"Unexpected frozen contact silhouette: {label} {record["pixels"]} {record["neutral"]} {len(sources)}")
            record["heelSign"] = 1
            sides[label] = record
    return dict(version=1, view="s04", sourceArchive=dict(filename=ARCHIVE, sha256=ARCHIVE_SHA256),
                frozenManifestSha256=digest(MANIFEST), threshold=128,
                composition="Frozen S04 raw boot material, full donor reveal in frozen stack order",
                coordinates=dict(source="integer pixel centers, x right, y down", gpuCenterOffset=[.5, .5],
                                 movementAnchor=rig.spec["movement_anchor_source_px"],
                                 pixelsPerCharacterHeight=rig.spec["source_px_per_character_height"],
                                 projectionSign=rig.spec["projection_sign"],
                                 world="X lateral, Y up, Z forward. Both soles have world ground Y=0."),
                sides=sides)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--write-profile", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = json.dumps(build(args.output), separators=(",", ":"), ensure_ascii=False) + "\n"
    if args.write_profile:
        PROFILE.write_text(data)
    if PROFILE.read_text() != data:
        raise ValueError("Measured contour differs from the versioned S04 profile")
    (args.output / PROFILE.name).write_text(data)


if __name__ == "__main__":
    main()

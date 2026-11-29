"""Immutable single-file local installation of the accepted fourteen-phase work motion."""

from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import re
import tempfile

from aetheria_m0.outfits import package
from assets import member
from pet import qiguang_joined_work_sample as joined
from pet.qiguang_sample import _regular_bytes, png_info, require

FORMAT = "qiguang-pet-motion/1"
DIGEST = "e4836cea21b8e75b67fc2c5e14467eab98cee4c1aeaf893f0b360db005b59f0f"
LIMIT = 24 * 1024 * 1024


def identity(manifest):
    provenance = manifest["provenance"]
    sources = {r["id"]: r["matches"][0]["filename"] for r in provenance["input_verification"]["results"]}
    phases = []
    for step in manifest["sequence"]["segments"]:
        route = step["route"]
        asset = manifest["assets"][route]
        phases.append(
            dict(
                route=route,
                filename=sources[provenance["semantic_routes"][route]],
                bytes=asset["bytes"],
                sha256=asset["sha256"],
                ms=step["duration_ms"],
            )
        )
    return dict(
        format=FORMAT,
        package_id="qiguang-work-close-putdown",
        version="1",
        dependency=package("work"),
        capability="explicit-once",
        fallback="work/W01",
        indexes=provenance["source_indexes"],
        phases=phases,
    )


def digest(spec):
    return sha256(
        json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


class WorkMotion:
    def __init__(self, static):
        self.static = static
        self.path = static.root.parent / "motion-packages" / (DIGEST + ".plist")

    def validate(self, record):
        spec = record["spec"]
        require(
            digest(spec) == record["digest"] == DIGEST and spec["dependency"] == package("work"),
            "unsupported motion package or dependency",
        )
        require(re.fullmatch("[a-f0-9]{40}", record["sample_commit"]), "invalid sample build")
        images = record["images"]
        require(len(images) == len(spec["phases"]) == 14, "incomplete motion package")
        for phase, image in zip(spec["phases"], images, strict=True):
            require(
                isinstance(image, bytes)
                and len(image) == phase["bytes"]
                and sha256(image).hexdigest() == phase["sha256"],
                "motion PNG identity mismatch",
            )
        require(images[-1] == self.static.read("work"), "installed W01 dependency unavailable")

    def read(self):
        data = _regular_bytes(self.path, limit=LIMIT)
        try:
            self.validate(plistlib.loads(data))
        except (plistlib.InvalidFileException, KeyError, TypeError, IndexError, OverflowError) as exc:
            raise ValueError("invalid installed motion package") from exc
        return data

    def install(self, path):
        manifest = joined.verify_sample(path)
        require(manifest["input_kind"] == "original", "select a verified original joined sample")
        spec = identity(manifest)
        require(digest(spec) == DIGEST, "unrecognized motion recipe")
        images = []
        for phase in spec["phases"]:
            with member(path.parent, manifest["assets"][phase["route"]]["path"]) as stream:
                data = stream.read()
            require(png_info(data) == (1086, 1448), "motion PNG dimensions mismatch")
            images.append(data)
        record = dict(
            spec=spec,
            digest=DIGEST,
            images=images,
            sample_commit=manifest["source_commit"],
            intake=manifest["provenance"]["input_verification"],
        )
        self.validate(record)
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as staged:
            try:
                plistlib.dump(record, staged, fmt=plistlib.FMT_BINARY)
                staged.flush()
                os.fsync(staged.fileno())
                os.replace(staged.name, self.path)
            finally:
                Path(staged.name).unlink(missing_ok=True)
        return {k: v for k, v in record.items() if k != "images"}

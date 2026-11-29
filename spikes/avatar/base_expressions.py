"""Byte-preserving optional pack for the resident pet's eight full-body expressions."""
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import tempfile

from aetheria_m0.outfits import package
from assets import member
from pet import qiguang_sample as sample
from work_motion import digest

PACK = "qiguang-base-full-expressions"
LIMIT = 9 << 20
IDS = tuple(f"E{i:02d}" for i in range(1, 9))
DIGEST = "7bdffd56b083bb098cc860837b97a8006d5b61bc3cbf98d74ce1d0b5671f0001"


def recipe():
    raw = sample.INDEX.read_bytes()
    catalog = {item["id"]: item for item in json.loads(raw)["assets"]}
    rows = []
    for code in IDS:
        source = catalog["expression." + code]
        rows.append(dict(id=code, route="full/" + code, name=source["label_cn"].removesuffix("（第二稿）"),
                         source_id=source["id"], filename=source["filename"], bytes=source["bytes"],
                         sha256=source["sha256"]))
    return dict(format="qiguang-pet-expressions/1", package_id=PACK, version="1",
                dependency=package("base"), width=1086, height=1448, pixel_format="RGBA8",
                review_index_sha256=sha256(raw).hexdigest(), entries=rows)


class ExpressionPackage:
    def __init__(self, static):
        self.static = static
        self.path = static.root.parent / "expression-packages" / (DIGEST + ".plist")
        self.spec = recipe()
        sample.require(digest(self.spec) == DIGEST, "unsupported expression recipe")

    def validate(self, record):
        sample.require(isinstance(record, dict) and record.keys() == {"spec", "digest", "images"}
                       and record["spec"] == self.spec and record["digest"] == DIGEST,
                       "invalid expression recipe or dependency")
        images = record["images"]
        sample.require(isinstance(images, dict) and images.keys() == set(IDS), "incomplete expression pack")
        for entry in self.spec["entries"]:
            image = images[entry["id"]]
            sample.require(isinstance(image, bytes) and len(image) == entry["bytes"]
                           and sha256(image).hexdigest() == entry["sha256"], "expression PNG identity mismatch")
        sample.require(images["E02"] == self.static.read("base"), "installed E02 differs")

    def image(self, code):
        sample.require(code in IDS, "unknown expression")
        data = sample._regular_bytes(self.path, limit=LIMIT)
        try:
            record = plistlib.loads(data)
        except (plistlib.InvalidFileException, OverflowError, TypeError, IndexError) as exc:
            raise ValueError("invalid expression package") from exc
        self.validate(record)
        return record["images"][code]

    def install(self, path):
        manifest = sample.verify_sample(path)
        sample.require(manifest["input_kind"] == "original", "select a verified original C03 sample")
        images = {}
        for entry in self.spec["entries"]:
            route = entry["route"]
            asset = manifest["assets"][route]
            sample.require(manifest["provenance"]["semantic_routes"][route] == entry["source_id"]
                           and asset["sha256"] == entry["sha256"], "unexpected expression source")
            with member(path.parent, asset["path"]) as stream:
                images[entry["id"]] = stream.read(entry["bytes"] + 1)
        record = dict(spec=self.spec, digest=DIGEST, images=images)
        self.validate(record)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as staged:
            try:
                plistlib.dump(record, staged, fmt=plistlib.FMT_BINARY)
                sample.require(staged.tell() <= LIMIT, "expression package exceeds limit")
                staged.flush()
                os.fsync(staged.fileno())
                os.replace(staged.name, self.path)
            finally:
                Path(staged.name).unlink(missing_ok=True)
        return self.spec

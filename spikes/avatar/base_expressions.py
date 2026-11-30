"""Byte-preserving optional pack for the resident pet's eight full-body expressions."""
from hashlib import sha256
from pathlib import Path
import plistlib
from static_outfits import needs_repair, replace_file

from aetheria_m0.outfits import package
from assets import member
from pet import qiguang_sample as sample
from work_motion import digest

PACK = "qiguang-base-full-expressions"
LIMIT = 9 << 20
# The shipped v1 descriptor also works when the private sample and production index are offline.
SOURCES = (
    ("E01", "自然微笑", 1_094_343, "0642d700cfec4f20051bf3ef2044a9b25014dca7fa069e947c8e8ac8fc628e3a"),
    ("E02", "平静", 1_081_243, "e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63"),
    ("E03", "惊讶", 1_103_557, "be0a55a5ea251fdadcd49e454c690d5a6232a2818e1d328b7d9c1947dbd23633"),
    ("E04", "害羞", 1_098_402, "b3a3b7934bfcdc9208ccb51209327af0009afb8263efebec4556618a62c7c0a9"),
    ("E05", "鼓腮", 1_099_609, "847e7cdfc97822b753c3c2e84c41c797574576995a09b801a32ff628b7e360ca"),
    ("E06", "闭眼轻笑", 1_081_388, "71b3416bed735c042917bdab9bb709f00975031634fa40bd1a0fc79a52590972"),
    ("E07", "认真", 1_110_042, "a95f205ef8415ee9625cd0896d4b0f0d0a3af654ab6e479ff502b7c1eacc2c34"),
    ("E08", "委屈", 1_105_844, "03891e5e4a7e9feb6ddac4384943432d9fd000ea9314a07fe62181e2e4b2ae7e"),
)
IDS = tuple(row[0] for row in SOURCES)
DIGEST = "7bdffd56b083bb098cc860837b97a8006d5b61bc3cbf98d74ce1d0b5671f0001"
REVIEW_INDEX = "cc8e0500d1b19dd2b06ee4e360ee38ce46bc5f58ecc7f6ebb80eb59780428abf"


def recipe():
    rows = [dict(id=code, route="full/" + code, name=name, source_id="expression." + code,
                 filename=f"qiguang-c03-r01-{code.lower()}-raw.png", bytes=size, sha256=identity)
            for code, name, size, identity in SOURCES]
    return dict(format="qiguang-pet-expressions/1", package_id=PACK, version="1",
                dependency=package("base"), width=1086, height=1448, pixel_format="RGBA8",
                review_index_sha256=REVIEW_INDEX, entries=rows)


class ExpressionPackage:
    def __init__(self, static):
        self.static = static
        self.path = static.root.parent / "expression-packages" / (DIGEST + ".plist")
        self.spec = recipe()
        sample.require(digest(self.spec) == DIGEST, "unsupported expression recipe")

    def validate(self, record, neutral=None):
        sample.require(isinstance(record, dict) and record.keys() == {"spec", "digest", "images"}
                       and record["spec"] == self.spec and record["digest"] == DIGEST,
                       "invalid expression recipe or dependency")
        images = record["images"]
        sample.require(isinstance(images, dict) and images.keys() == set(IDS), "incomplete expression pack")
        for entry in self.spec["entries"]:
            image = images[entry["id"]]
            sample.require(isinstance(image, bytes) and len(image) == entry["bytes"]
                           and sha256(image).hexdigest() == entry["sha256"], "expression PNG identity mismatch")
        sample.require(images["E02"] == (self.static.read("base") if neutral is None else neutral), "installed E02 differs")

    def image(self, code):
        sample.require(code in IDS, "unknown expression")
        data = sample._regular_bytes(self.path, limit=LIMIT)
        try:
            record = plistlib.loads(data)
        except (plistlib.InvalidFileException, OverflowError, TypeError, IndexError) as exc:
            raise ValueError("invalid expression package") from exc
        self.validate(record)
        return record["images"][code]

    def prepare(self, path, manifest, neutral):
        sample.require(manifest["input_kind"] == "original", "select a verified original C03 sample")
        sample.require(manifest["provenance"]["review_index"]["sha256"] == REVIEW_INDEX, "unexpected C03 index")
        images = {}
        for entry in self.spec["entries"]:
            route = entry["route"]
            asset = manifest["assets"][route]
            sample.require(manifest["provenance"]["semantic_routes"][route] == entry["source_id"]
                           and asset["sha256"] == entry["sha256"], "unexpected expression source")
            with member(path.parent, asset["path"]) as stream:
                images[entry["id"]] = stream.read(entry["bytes"] + 1)
        record = dict(spec=self.spec, digest=DIGEST, images=images)
        self.validate(record, neutral)
        data = plistlib.dumps(record, fmt=plistlib.FMT_BINARY)
        sample.require(len(data) <= LIMIT, "expression package exceeds limit")
        return data, self.spec

    def install(self, path, *, authorize=None):
        manifest = sample.verify_sample(path)
        neutral = self.static.read("base")
        data, result = self.prepare(path, manifest, neutral)
        with self.static.install_lock("base"):
            if authorize:
                authorize()
            if self.static.read("base") != neutral:
                raise ValueError("static dependency changed")
            if needs_repair(lambda: self.image("E02")):
                replace_file(self.path, data)
                self.image("E02")
            return result

"""Byte-preserving optional pack for the resident pet's full-body expressions."""
from hashlib import sha256
import plistlib
from static_outfits import needs_repair, replace_file

from aetheria_m0.outfits import package
from assets import member
from pet import qiguang_sample as sample
from pet import qiguang_full_work_sample as full_work
from work_motion import digest
from resource_diagnostics import stamp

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


WORK_SOURCES = (
    ("W01", "平静", "qiguang-work-outfit-c03-e02-w01-raw.png", 1029511, package("work")["digest"]),
    ("E01", "自然微笑", "qiguang-work-c03-r01-e01-raw.png", 1043641, "fa64c4011773ed884a3adc3367ed2358fed0f3739950ac1b3a5f971794c6cbeb"),
    ("E07", "认真", "qiguang-work-c03-r01-e07-raw.png", 1030676, "b48e5653db24ed79084bfd1e844c44a8f2a4a73be88458b857c50c87b762fc85"),
)
WORK_LIMIT = 4 << 20
WORK_DIGEST = "9f37b5d80e3c71327705b12c424e7a3be4c1941bfc8e5253d0023ae36496f8e5"


def work_recipe():
    entries = [dict(id=code, route="work/" + code, name=name, source_id="work." + code,
                    filename=filename, bytes=size, sha256=identity)
               for code, name, filename, size, identity in WORK_SOURCES]
    return dict(format="qiguang-pet-expressions/1", package_id="qiguang-work-full-expressions", version="1",
                dependency=package("work"), width=1086, height=1448, pixel_format="RGBA8",
                review_index_sha256=full_work.INDEX_DIGEST, entries=entries)


class ExpressionPackage:
    def __init__(self, static, outfit="base"):
        sample.require(outfit in ("base", "work"), "unknown outfit")
        self.outfit = outfit
        self.identity = DIGEST if outfit == "base" else WORK_DIGEST
        self._smile = None
        self.limit = LIMIT if outfit == "base" else WORK_LIMIT
        self.neutral = package(outfit)["entry_route"].split("/")[1]
        self.static = static
        self.path = static.root.parent / "expression-packages" / (self.identity + ".plist")
        self.spec = recipe() if outfit == "base" else work_recipe()
        self.ids = {r["id"] for r in self.spec["entries"]}
        sample.require(digest(self.spec) == self.identity, "unsupported expression recipe")

    def validate(self, record, neutral=None):
        if neutral is None:
            neutral = self.static.read(self.outfit)
        self.validate_content(record, neutral)

    def validate_content(self, record, neutral):
        sample.require(isinstance(record, dict) and record.keys() == {"spec", "digest", "images"}
                       and record["spec"] == self.spec and record["digest"] == self.identity,
                       "invalid expression recipe or dependency")
        images = record["images"]
        sample.require(isinstance(images, dict) and images.keys() == self.ids, "incomplete expression pack")
        for entry in self.spec["entries"]:
            image = images[entry["id"]]
            sample.require(isinstance(image, bytes) and len(image) == entry["bytes"]
                           and sha256(image).hexdigest() == entry["sha256"], f"表情原图 {entry['id']} 摘要或长度不符")
        if neutral is not None:
            sample.require(images[self.neutral] == neutral, "installed neutral image differs")

    def _source_stamp(self):
        root = self.static.root.parent
        directory = self.static.directory(package(self.outfit))
        return tuple(stamp(root, path.relative_to(root)) for path in
                     (self.path, directory / "install.json", directory / "portrait.png"))

    def image(self, code):
        sample.require(code in self.ids, "unknown expression")
        before = self._source_stamp() if code == "E01" else None
        cached = self._smile
        if cached and cached[0] == before:
            return cached[1]
        data = sample._regular_bytes(self.path, limit=self.limit)
        try:
            record = plistlib.loads(data)
        except (plistlib.InvalidFileException, OverflowError, TypeError, IndexError) as exc:
            raise ValueError("invalid expression package") from exc
        self.validate(record)
        image = record["images"][code]
        if before is not None:
            sample.require(before == self._source_stamp(), "expression source changed during read")
            self._smile = (before, image)
        return image

    def prepare(self, path, manifest, neutral):
        images = {}
        for entry in self.spec["entries"]:
            route = entry["route"]
            if self.outfit == "work":
                asset = manifest["expressions"][route]
            else:
                sample.require(manifest["input_kind"] == "original"
                               and manifest["provenance"]["review_index"]["sha256"] == REVIEW_INDEX
                               and manifest["provenance"]["semantic_routes"][route] == entry["source_id"]
                               and manifest["assets"][route]["sha256"] == entry["sha256"], "unexpected C03 source")
                asset = manifest["assets"][route]["path"]
            with member(path.parent, asset) as stream:
                images[entry["id"]] = stream.read(entry["bytes"] + 1)
        record = dict(spec=self.spec, digest=self.identity, images=images)
        self.validate(record, neutral)
        data = plistlib.dumps(record, fmt=plistlib.FMT_BINARY)
        sample.require(len(data) <= self.limit, "expression package exceeds limit")
        return data, self.spec

    def install(self, path, *, authorize=None):
        manifest = (sample.verify_sample(path) if self.outfit == "base" else full_work.verify_sample(path)[0])
        neutral = self.static.read(self.outfit)
        data, result = self.prepare(path, manifest, neutral)
        with self.static.install_lock(self.outfit):
            if authorize:
                authorize()
            if self.static.read(self.outfit) != neutral:
                raise ValueError("static dependency changed")
            if needs_repair(lambda: self.image(self.neutral)):
                replace_file(self.path, data)
                self.image(self.neutral)
            return result

"""Immutable private packages for the two explicitly supported PetWindow actions."""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import plistlib
import re
from static_outfits import needs_repair, replace_file

from aetheria_m0.outfits import package
from assets import member
from pet import qiguang_sample as base, qiguang_joined_work_sample as joined
from pet.qiguang_sample import _regular_bytes, require

FORMAT = "qiguang-pet-motion/1"


@dataclass(frozen=True)
class Motion:
    outfit: str
    id: str
    title: str
    digest: str
    phases: int
    images: int
    limit: int

    def descriptor(self):
        return dict(id=self.id, title=self.title, digest=self.digest, phases=self.phases,
                    images=self.images, dependency=package(self.outfit))


WORK = Motion("work", "qiguang-work-close-putdown", "合书至空手",
              "e4836cea21b8e75b67fc2c5e14467eab98cee4c1aeaf893f0b360db005b59f0f", 14, 14, 24 << 20)
BASE = Motion("base", "qiguang-base-book-cycle", "取书、阅读、放书",
              "5655734b836c4de36fc23352c75a4a538dbc0106384a1b799deb87e8c4bbe64a", 32, 27, 30 << 20)
MOTIONS = {motion.outfit: motion for motion in (BASE, WORK)}


def identity(manifest, motion):
    provenance = manifest["provenance"]
    sources = {r["id"]: r["matches"][0]["filename"] for r in provenance["input_verification"]["results"]}
    if motion == BASE:
        # Accepted aliases (especially E02/P00) still describe the same drawing.
        # Keep the actual selected names in intake and the registered name in the recipe.
        catalog, _ = base._load_review_index()
        sources = {item["id"]: item["filename"] for item in catalog["assets"]}
        index = provenance["review_index"]
        indexes = {index["path"]: index["sha256"]}
        sequence = manifest["cycle"]
    else:
        indexes = provenance["source_indexes"]
        sequence = manifest["sequence"]
    phases = []
    for step in sequence["segments"]:
        route = step["route"]
        asset = manifest["assets"][route]
        phase = dict(route=route, filename=sources[provenance["semantic_routes"][route]],
                     bytes=asset["bytes"], sha256=asset["sha256"], ms=step["duration_ms"])
        if motion == BASE:
            phase["source_id"] = provenance["semantic_routes"][route]
        phases.append(phase)
    dependency = package(motion.outfit)
    spec = dict(format=FORMAT, package_id=motion.id, version="1", dependency=dependency,
                capability="explicit-once", fallback=dependency["entry_route"], indexes=indexes, phases=phases)
    if motion == BASE:
        spec["timing_source"] = provenance["timing_source"]
    return spec


def digest(spec):
    return sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def image_sources(spec):
    # The plist image array uses first occurrence order. Legacy work has no repeated sources.
    sources = {}
    for phase in spec["phases"]:
        sources.setdefault(phase["sha256"], phase)
    return list(sources.values())


class MotionPackage:
    def __init__(self, static, motion):
        self.static, self.motion = static, motion
        self.path = static.root.parent / "motion-packages" / (motion.digest + ".plist")
        self.verified_revision = None

    def revision(self):
        directory = self.static.directory(package(self.motion.outfit))
        stamps = []
        for path in (self.path, directory / "install.json", directory / "portrait.png"):
            st = path.lstat()
            stamps.append((st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
        return digest(stamps)

    def validate(self, record, neutral=None):
        if neutral is None:
            neutral = self.static.read(self.motion.outfit)
        self.validate_content(record, neutral)

    def validate_content(self, record, neutral):
        spec = record["spec"]
        motion = self.motion
        require(digest(spec) == record["digest"] == motion.digest and spec["dependency"] == package(motion.outfit),
                "unsupported motion package or dependency")
        require(re.fullmatch("[a-f0-9]{40}", record["sample_commit"]), "invalid sample build")
        images = record["images"]
        sources = image_sources(spec)
        require(isinstance(images, list) and len(images) == len(sources) == motion.images
                and len(spec["phases"]) == motion.phases, "incomplete motion package")
        for phase, image in zip(sources, images, strict=True):
            require(isinstance(image, bytes) and len(image) == phase["bytes"]
                    and sha256(image).hexdigest() == phase["sha256"], f"动作原图 {phase['route']} 摘要或长度不符")
            if neutral is not None and phase["sha256"] == spec["dependency"]["digest"]:
                require(image == neutral, "installed neutral dependency differs")

    def read(self):
        revision = self.revision()
        data = _regular_bytes(self.path, limit=self.motion.limit)
        try:
            self.validate(plistlib.loads(data))
        except (plistlib.InvalidFileException, KeyError, TypeError, IndexError, OverflowError) as exc:
            raise ValueError("invalid installed motion package") from exc
        require(revision == self.revision(), "motion resources changed during preparation")
        self.verified_revision = revision
        return data

    def prepare(self, path, manifest, neutral):
        motion = self.motion
        require(manifest["input_kind"] == "original", "select a verified original sample")
        spec = identity(manifest, motion)
        require(digest(spec) == motion.digest, "unrecognized motion recipe")
        images = []
        for source in image_sources(spec):
            with member(path.parent, manifest["assets"][source["route"]]["path"]) as stream:
                images.append(stream.read(source["bytes"] + 1))
        record = dict(spec=spec, digest=motion.digest, images=images, sample_commit=manifest["source_commit"],
                      intake=manifest["provenance"]["input_verification"])
        self.validate(record, neutral)
        data = plistlib.dumps(record, fmt=plistlib.FMT_BINARY)
        require(len(data) <= motion.limit, "motion package exceeds its size limit")
        return data, {k: v for k, v in record.items() if k != "images"}

    def install(self, path, *, authorize=None):
        manifest = (base if self.motion == BASE else joined).verify_sample(path)
        neutral = self.static.read(self.motion.outfit)
        data, result = self.prepare(path, manifest, neutral)
        with self.static.install_lock(self.motion.outfit):
            if authorize:
                authorize()
            if self.static.read(self.motion.outfit) != neutral:
                raise ValueError("static dependency changed")
            if needs_repair(self.read):
                replace_file(self.path, data)
                self.read()
            return result

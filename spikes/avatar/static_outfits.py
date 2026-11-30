"""Private, byte-preserving install of the two accepted static PNG packages."""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from aetheria_m0.outfits import package
from assets import member
from pet import qiguang_sample as base, qiguang_joined_work_sample as work

FORMAT = "qiguang-static-png/1"


class StaticPackages:
    def __init__(self, root):
        self.root = Path(root)

    def directory(self, spec):
        return self.root / spec["package_id"] / spec["package_version"] / spec["digest"]

    def checked(self, data, spec):
        base.require(sha256(data).hexdigest() == spec["digest"], "installed PNG digest mismatch")
        base.require(base.png_info(data) == (1086, 1448), "installed PNG dimensions mismatch")
        return data

    def record(self, spec):
        with member(self.directory(spec), "install.json") as stream:
            record = json.load(stream)
        base.require(isinstance(record, dict) and record.get("format") == FORMAT
                     and record.get("package") == spec and record.get("entry") == "portrait.png",
                     "unsupported installed static package")
        return record

    def read(self, outfit):
        spec = package(outfit)
        record = self.record(spec)
        with member(self.directory(spec), record["entry"]) as stream:
            return self.checked(stream.read(), spec)

    def install(self, outfit, sample):
        base.require(outfit in ("base", "work"), "unsupported static outfit")
        spec = package(outfit)
        manifest = (base if outfit == "base" else work).verify_sample(sample)
        base.require(manifest["input_kind"] == "original", "select the verified original sample")
        provenance = manifest["provenance"]
        route = spec["entry_route"]
        with member(sample.parent, manifest["assets"][route]["path"]) as stream:
            data = self.checked(stream.read(), spec)
        indexes = provenance.get("source_indexes")
        if indexes is None:
            index = provenance["review_index"]
            indexes = {index["path"]: index["sha256"]}
        source = next(item for item in provenance["input_verification"]["results"]
                      if item["id"] == provenance["semantic_routes"][route])
        record = dict(format=FORMAT, package=spec, entry="portrait.png", bytes=len(data),
                      source_indexes=indexes, source_commit=manifest["source_commit"], intake=source)
        directory = self.directory(spec)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Serialize repair with other importers. Readers see complete files of the same identity.
        with (directory / ".install.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                existing = self.record(spec)
            except (ValueError, OSError):
                existing = None
            files = [("portrait.png", data)]
            if existing:
                record = existing
            else:
                files.append(("install.json", json.dumps(record).encode()))
            for name, contents in files:
                with tempfile.NamedTemporaryFile(dir=directory, delete=False) as staged:
                    try:
                        staged.write(contents)
                        staged.flush()
                        os.fsync(staged.fileno())
                        os.replace(staged.name, directory / name)
                    finally:
                        Path(staged.name).unlink(missing_ok=True)
        return record

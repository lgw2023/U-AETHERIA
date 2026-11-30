"""Private, byte-preserving install of the two accepted static PNG packages."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from aetheria_m0.outfits import package
from assets import member
from pet import qiguang_sample as base, qiguang_joined_work_sample as work

def replace_file(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".install-", delete=False) as staged:
        try:
            staged.write(contents)
            staged.flush()
            os.fsync(staged.fileno())
            os.replace(staged.name, path)
        finally:
            Path(staged.name).unlink(missing_ok=True)


def needs_repair(read):
    try:
        read()
        return False
    except (ValueError, OSError):
        return True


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
        return self.validate_record(record, spec)

    def validate_record(self, record, spec):
        base.require(isinstance(record, dict) and record.get("format") == FORMAT
                     and record.get("package") == spec and record.get("entry") == "portrait.png",
                     "unsupported installed static package")
        return record

    def read(self, outfit):
        spec = package(outfit)
        record = self.record(spec)
        with member(self.directory(spec), record["entry"]) as stream:
            return self.checked(stream.read(), spec)

    @contextmanager
    def install_lock(self, outfit, cancel=None, *, checkpoint=None):
        directory = self.directory(package(outfit))
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (directory / ".install.lock").open("a") as lock:
            if cancel is None:
                fcntl.flock(lock, fcntl.LOCK_EX)
            else:
                while not cancel.is_set():
                    if checkpoint:
                        checkpoint()
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        cancel.wait(.05)
                if cancel.is_set():
                    raise InterruptedError("取消安装")
            yield

    def prepare(self, outfit, sample, manifest):
        spec = package(outfit)
        base.require(manifest["input_kind"] == "original", "select the verified original sample")
        provenance = manifest["provenance"]
        route = spec["entry_route"]
        with member(sample.parent, manifest["assets"][route]["path"]) as stream:
            size = manifest["assets"][route]["bytes"]
            data = self.checked(stream.read(size + 1), spec)
            base.require(len(data) == size, "static PNG length mismatch")
        indexes = provenance.get("source_indexes")
        if indexes is None:
            index = provenance["review_index"]
            indexes = {index["path"]: index["sha256"]}
        source = next(item for item in provenance["input_verification"]["results"]
                      if item["id"] == provenance["semantic_routes"][route])
        record = dict(format=FORMAT, package=spec, entry="portrait.png", bytes=len(data),
                      source_indexes=indexes, source_commit=manifest["source_commit"], intake=source)
        return data, record

    def publish(self, outfit, prepared):
        data, record = prepared
        spec = package(outfit)
        directory = self.directory(spec)

        def read_png():
            with member(directory, "portrait.png") as stream:
                self.checked(stream.read(), spec)

        if needs_repair(read_png):
            replace_file(directory / "portrait.png", data)
        if needs_repair(lambda: self.record(spec)):
            replace_file(directory / "install.json", json.dumps(record).encode())

    def install(self, outfit, sample, *, authorize=None):
        base.require(outfit in ("base", "work"), "unsupported static outfit")
        manifest = (base if outfit == "base" else work).verify_sample(sample)
        prepared = self.prepare(outfit, sample, manifest)
        with self.install_lock(outfit):
            if authorize:
                authorize()
            self.publish(outfit, prepared)
            self.read(outfit)
            return self.record(package(outfit))

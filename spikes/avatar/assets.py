"""Private Spike B cache. A renderer lease owns presentation bindings, never character data."""

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import tempfile
import unicodedata
from urllib.parse import urlsplit


class Invalid(ValueError):
    pass


def key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9._-]{0,95}", value):
        raise Invalid("invalid identity")
    return value


def relative(name):
    if (
        not isinstance(name, str)
        or len(name) > 512
        or not name
        or "\\" in name
        or any(p in ("", ".", "..") for p in name.split("/"))
        or any(c in name for c in "%?#:\x00")
        or urlsplit(name).scheme
    ):
        raise Invalid("unsafe asset path")
    if PurePosixPath(name).suffix.lower() not in (".moc3", ".json", ".png", ".jpg", ".jpeg"):
        raise Invalid("unsupported media")
    return name


@contextmanager
def member(root, name):
    # Walk directory descriptors with O_NOFOLLOW. No check/open symlink race.
    flags = os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(root, flags | os.O_DIRECTORY)
    try:
        parts = relative(name).split("/")
        for part in parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 96 * 1024**2:
                raise Invalid("unsupported file")
            yield stream
    finally:
        os.close(fd)


def model_refs(model):
    if model.get("Version") != 3:
        raise Invalid("model format")
    refs = model["FileReferences"]
    paths = [refs["Moc"], *refs["Textures"]]
    for name in ("Physics", "DisplayInfo", "Pose", "UserData"):
        if name in refs:
            paths.append(refs[name])
    for group in [refs.get("Expressions", []), *refs.get("Motions", {}).values()]:
        for item in group:
            if "Sound" in item:
                raise Invalid("audio outside Spike B")
            paths.append(item["File"])
    if refs.keys() - {
        "Moc",
        "Textures",
        "Physics",
        "Pose",
        "UserData",
        "DisplayInfo",
        "Expressions",
        "Motions",
    }:
        raise Invalid("unrecognized dependency")
    return {relative(p) for p in paths}


def describe(root, package, version, entry, paths, publisher, license, rights, targets, capabilities):
    files = {}
    for name in sorted(set(paths)):
        with member(root, name) as stream:
            files[name] = {
                "size": os.fstat(stream.fileno()).st_size,
                "sha256": sha256(stream.read()).hexdigest(),
            }
    return {
        "schema": 1,
        "package_id": key(package),
        "package_version": key(version),
        "publisher": publisher,
        "entrypoints": {"model": relative(entry)},
        "files": files,
        "size": sum(f["size"] for f in files.values()),
        "dependencies": [],
        "runtime_compatibility": "spike-b-1",
        "platform_compatibility": targets,
        "capabilities": capabilities,
        "license": license,
        "rights_evidence": rights,
        "distribution_targets": targets,
        "content_rating": "development-review",
    }


class Catalog:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.root / "presentation.sqlite"
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS packages(p TEXT,v TEXT,digest TEXT,enabled INTEGER,
                    PRIMARY KEY(p,v));
                CREATE TABLE IF NOT EXISTS bindings(character TEXT PRIMARY KEY,p TEXT,v TEXT,
                    FOREIGN KEY(p,v) REFERENCES packages(p,v));
                CREATE TABLE IF NOT EXISTS loading(singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    epoch TEXT,generation INTEGER,character TEXT,p TEXT,v TEXT);
            """)

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def install(self, source, manifest):
        fields = {
            "schema",
            "package_id",
            "package_version",
            "publisher",
            "entrypoints",
            "files",
            "size",
            "dependencies",
            "runtime_compatibility",
            "platform_compatibility",
            "capabilities",
            "license",
            "rights_evidence",
            "distribution_targets",
            "content_rating",
        }
        if set(manifest) != fields or set(manifest["entrypoints"]) != {"model"}:
            raise Invalid("unknown package schema")
        for field in ("distribution_targets", "platform_compatibility"):
            values = manifest[field]
            if (
                not isinstance(values, list)
                or not values
                or len(set(values)) != len(values)
                or set(values) - {"macos-local", "ios-simulator-local", "test"}
            ):
                raise Invalid("unsupported target")
        p, v = key(manifest["package_id"]), key(manifest["package_version"])
        files = manifest["files"]
        entry = relative(manifest["entrypoints"]["model"])
        normalized = {unicodedata.normalize("NFC", relative(name)).casefold() for name in files}
        if len(normalized) != len(files) or "manifest.json" in normalized:
            raise Invalid("ambiguous or reserved file")
        for spec in files.values():
            if (
                set(spec) != {"size", "sha256"}
                or type(spec.get("size")) is not int
                or not 0 <= spec["size"] <= 96 * 1024**2
                or not re.fullmatch("[a-f0-9]{64}", spec["sha256"])
            ):
                raise Invalid("invalid file metadata")
        if (
            manifest["schema"] != 1
            or manifest["dependencies"] != []
            or entry not in files
            or not all(
                isinstance(manifest.get(k), str) and manifest[k].strip()
                for k in ("license", "rights_evidence", "publisher", "content_rating")
            )
            or not manifest.get("distribution_targets")
            or not manifest.get("platform_compatibility")
            or manifest.get("runtime_compatibility") != "spike-b-1"
            or not isinstance(manifest.get("capabilities"), dict)
            or not 0 < len(files) <= 2048
            or not 0 < manifest["size"] <= 384 * 1024**2
            or sum(f["size"] for f in files.values()) != manifest["size"]
        ):
            raise Invalid("manifest incomplete or incompatible")
        blob = json.dumps(manifest, sort_keys=True, ensure_ascii=True).encode()
        digest = sha256(blob).hexdigest()
        stage = Path(tempfile.mkdtemp(dir=self.root))
        try:
            for name, spec in files.items():
                if name == "manifest.json":
                    raise Invalid("reserved name")
                with member(source, name) as stream:
                    data = stream.read(spec["size"] + 1)
                    if len(data) != spec["size"] or sha256(data).hexdigest() != spec["sha256"]:
                        raise Invalid("file mismatch")
                    output = stage / name
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(data)
            if entry.endswith(".model3.json"):
                target = PurePosixPath(entry).parent
                needed = {str(target / name) for name in model_refs(json.loads((stage / entry).read_bytes()))}
                if needed - files.keys():
                    raise Invalid("missing model dependencies")
            (stage / "manifest.json").write_bytes(blob)
            with self.transaction() as db:
                row = db.execute("SELECT digest FROM packages WHERE p=? AND v=?", (p, v)).fetchone()
                if row and row[0] != digest:
                    raise Invalid("immutable package version")
                if not (self.root / digest).exists():
                    stage.rename(self.root / digest)
                db.execute("INSERT OR IGNORE INTO packages VALUES(?,?,?,1)", (p, v, digest))
            return self.root / digest
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    def lease(self, epoch, *, continuous=False):
        with self.transaction() as db:
            previous = db.execute("SELECT generation FROM loading WHERE singleton=1").fetchone()
            generation = previous[0] + 1 if continuous and previous else 0
            db.execute("INSERT OR REPLACE INTO loading VALUES(1,?,?,NULL,NULL,NULL)", (epoch, generation))

    def enabled(self, p, v):
        with self.transaction() as db:
            return bool(
                db.execute("SELECT enabled FROM packages WHERE p=? AND v=? AND enabled", (p, v)).fetchone()
            )

    def begin(self, epoch, generation, character, p, v):
        if type(generation) is not int or not 0 < generation < 2**53:
            raise Invalid("invalid presentation generation")
        with self.transaction() as db:
            if not db.execute("SELECT 1 FROM packages WHERE p=? AND v=? AND enabled", (p, v)).fetchone():
                raise Invalid("unavailable package")
            return bool(
                db.execute(
                    """UPDATE loading SET generation=?,character=?,p=?,v=?
                WHERE singleton=1 AND epoch=? AND generation<?""",
                    (generation, key(character), p, v, epoch, generation),
                ).rowcount
            )

    def invalidate(self, epoch, generation):
        if type(generation) is not int or not 0 < generation < 2**53:
            raise Invalid("invalid presentation generation")
        with self.transaction() as db:
            return bool(
                db.execute(
                    """UPDATE loading SET generation=?,character=NULL,p=NULL,v=NULL
                                     WHERE epoch=? AND generation<?""",
                    (generation, epoch, generation),
                ).rowcount
            )

    def retire_window(self, epoch, observed):
        """Fence pending Web callbacks before AppKit hides the surface or reports a timeout."""
        if type(observed) is not int or not 0 <= observed < 2**53 - 1:
            raise Invalid("invalid window generation")
        with self.transaction() as db:
            row = db.execute(
                """UPDATE loading SET generation=MAX(generation,?)+1,character=NULL,p=NULL,v=NULL
                   WHERE epoch=? RETURNING generation""", (observed, epoch)
            ).fetchone()
            if not row:
                raise Invalid("retired renderer")
            return row[0]

    def eligible(self, epoch, generation):
        with self.transaction() as db:
            return bool(
                db.execute(
                    """SELECT 1 FROM loading JOIN packages USING(p,v)
                WHERE epoch=? AND generation=? AND enabled""",
                    (epoch, generation),
                ).fetchone()
            )

    def generation(self, epoch):
        with self.transaction() as db:
            row = db.execute("SELECT generation FROM loading WHERE epoch=?", (epoch,)).fetchone()
            return row[0] if row else 0

    def frame(self, epoch, generation):
        with self.transaction() as db:
            return bool(
                db.execute(
                    """INSERT OR REPLACE INTO bindings
                SELECT l.character,l.p,l.v FROM loading l JOIN packages USING(p,v)
                WHERE l.epoch=? AND l.generation=? AND enabled""",
                    (epoch, generation),
                ).rowcount
            )

    def active(self, character):
        with self.transaction() as db:
            return db.execute("SELECT p,v FROM bindings WHERE character=?", (character,)).fetchone()

    def disable(self, p, v):
        with self.transaction() as db:
            db.execute("UPDATE packages SET enabled=0 WHERE p=? AND v=?", (p, v))
            db.execute("DELETE FROM bindings WHERE p=? AND v=?", (p, v))
            db.execute("UPDATE loading SET p=NULL,v=NULL WHERE p=? AND v=?", (p, v))

    def uninstall(self, p, v):
        with self.transaction() as db:
            row = db.execute("SELECT digest FROM packages WHERE p=? AND v=?", (p, v)).fetchone()
            if not row:
                return
            if db.execute("SELECT 1 FROM loading WHERE p=? AND v=?", (p, v)).fetchone():
                raise Invalid("package in use")
            db.execute("DELETE FROM packages WHERE p=? AND v=?", (p, v))
        # Recheck under the installer lock: a simultaneous reinstall may own this directory again.
        with self.transaction() as db:
            if db.execute("SELECT 1 FROM packages WHERE digest=?", row).fetchone():
                return
            blob = self.root / row[0]
            if blob.exists():
                with tempfile.TemporaryDirectory(dir=self.root) as trash:
                    blob.rename(Path(trash) / "retired")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Manage an isolated Spike B package cache")
    parser.add_argument("--state", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("active").add_argument("character")
    for name in ("disable", "uninstall"):
        p = commands.add_parser(name)
        p.add_argument("package")
        p.add_argument("version")
    args = parser.parse_args()
    catalog = Catalog(args.state)
    if args.command == "active":
        print(json.dumps(catalog.active(args.character)))
    elif args.command == "disable":
        catalog.disable(args.package, args.version)
    else:
        catalog.uninstall(args.package, args.version)

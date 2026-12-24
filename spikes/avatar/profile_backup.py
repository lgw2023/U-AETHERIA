"""Offline inspection, online snapshot and exclusive restore of a Core profile."""
import argparse
from contextlib import closing, contextmanager
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import plistlib
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import time

from aetheria_m0.identity import Rejected
from aetheria_m0.memory_restore import verify as verify_memory_restore
from aetheria_m0.store import Store, VERSION

DATABASE = "core.sqlite"
MARKER = DATABASE + ".forget"
ARCHIVE = "u-aetheria.profile-backup-archive-v1"
PREFERENCES = {
    "Desktop/appearance.plist": {"zoomStep", "opacityPercent", "positionLocked", "hasSavedPlacement",
                                 "displayID", "anchorX", "anchorY"},
    "Desktop/sound.plist": {"muted", "read", "feedback", "volume", "rate"},
}


class Failure(Exception):
    """Only fixed error codes cross the process boundary."""


def require(condition, code):
    if not condition:
        raise Failure(code)


def directory(path):
    path = path.absolute()
    require(path.resolve(strict=True) == path and path.is_dir(), "unsafe_directory")
    return path


def private(info):
    require(info.st_uid == os.getuid() and not info.st_mode & 0o077, "unsafe_permissions")


@contextmanager
def reader(path, *, sensitive=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unsafe_file")
        if sensitive:
            private(info)
        yield stream


CREDENTIAL = re.compile(
    rb"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}"
    rb"|-----BEGIN (?:EC |RSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"
)


def reject_credentials(data):
    require(not CREDENTIAL.search(data), "credential_detected")


def digest(path):
    with reader(path) as stream:
        h = hashlib.sha256()
        tail = b""
        while block := stream.read(1 << 20):
            h.update(block)
            if path.name == DATABASE:
                # Refuse an export containing recognizable credentials,
                # including in free pages. Never redact or mutate a record.
                data = tail + block
                reject_credentials(data)
                tail = data[-64:]
        return h.hexdigest()


def publish(stage, target):
    # A normal rename can silently replace a racing empty directory.
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(stage), os.fsencode(target)
    if sys.platform == "darwin":
        result = libc.renamex_np(src, dst, 4)  # RENAME_EXCL
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, src, -100, dst, 1)  # RENAME_NOREPLACE
    else:
        raise Failure("exclusive_rename_unavailable")
    require(result == 0, "publish_failed")


@contextmanager
def workspace(source, target=None):
    parent = None
    if target is not None:
        parent = directory(target.parent)
        target = parent / target.name
        require(not os.path.lexists(target), "target_exists")
        require(not any(p.samefile(source) for p in (parent, *parent.parents)), "nested_target")
    with tempfile.TemporaryDirectory(dir=parent) as temp:
        stage = Path(temp) / "profile"
        stage.mkdir(mode=0o700)
        yield stage
        if target is not None:
            publish(stage, target)


def stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "unsafe_file")
    private(info)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def copy_generation(source, target, info):
    """Clone atomically on APFS, or bound the read to the observed length."""
    with reader(source, sensitive=True) as src:
        current = os.fstat(src.fileno())
        if info[:2] != (current.st_dev, current.st_ino):
            return False
        if sys.platform == "darwin":
            # fclonefileat pins the validated descriptor, never a second
            # lookup of the source path. Other filesystems may lack clones.
            libc = ctypes.CDLL(None)
            if libc.fclonefileat(src.fileno(), -2, os.fsencode(target), 0) == 0:
                return True
        with target.open("xb") as dst:
            remaining = info[2]
            while remaining:
                block = src.read(min(remaining, 1 << 20))
                if not block:
                    return False
                dst.write(block)
                remaining -= len(block)
    return True


def mirror_wal(state, mirror, database):
    # A read-only SQLite connection can still write WAL read marks. Take
    # the main file first, then the WAL. A checkpoint invalidates the main
    # file stamp. Appends in the same WAL cycle need not stop the copy.
    wal = DATABASE + "-wal"
    if not copy_generation(state/DATABASE, mirror/DATABASE, database):
        return False
    before = stamp(state/wal)
    if before:
        with reader(state/wal, sensitive=True) as stream:
            header = stream.read(32)
        if not copy_generation(state/wal, mirror/wal, before):
            return False
        after = stamp(state/wal)
        if not after or after[:2] != before[:2] or after[2] < before[2]:
            return False
        if before != after:
            with reader(state/wal, sensitive=True) as stream:
                if len(header) != 32 or header != stream.read(32):
                    return False
    elif stamp(state/wal):
        return False
    return database == stamp(state/DATABASE)


def online_copy(source, target, deadline):
    def progress(status, remaining, total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() >= deadline:
            raise Failure("snapshot_busy")

    uri = source.as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=.25)) as db, closing(sqlite3.connect(target)) as copy:
        db.execute("PRAGMA query_only=ON")
        db.backup(copy, pages=256, progress=progress, sleep=.02)


def snapshot(state, stage):
    # The normal rollback-journal database can be backed up directly.
    # For WAL, SQLite rebuilds its own private index and ignores incomplete
    # frames and transactions without a commit record. No live SHM mapping.
    live = state / DATABASE
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        database = stamp(live)
        require(database and database[2] >= 100, "invalid_database")
        marker = stamp(state/MARKER)
        stamp(state/(DATABASE+"-shm"))
        stamp(state/(DATABASE+"-journal"))
        with reader(live, sensitive=True) as stream:
            header = stream.read(100)
        require(header.startswith(b"SQLite format 3\0"), "invalid_database")
        wal = stamp(state/(DATABASE+"-wal")) or header[18:20] == b"\x02\x02"
        with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:
            mirror = Path(tmp)
            try:
                if wal and not mirror_wal(state, mirror, database):
                    continue
                if marker:
                    require(marker[2] == 32, "memory_restore_failed")
                    if not copy_generation(state/MARKER, mirror/MARKER, marker):
                        continue
            except FileNotFoundError:
                continue
            online_copy(mirror/DATABASE if wal else live, stage/DATABASE, deadline)
            if marker == stamp(state/MARKER):
                if marker:
                    (mirror/MARKER).rename(stage/MARKER)
                return
        (stage/DATABASE).unlink()
    raise Failure("snapshot_busy")


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def inventory(db):
    tables = {}
    for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
        count = 0
        h = hashlib.sha256()
        # Full scan in storage order, including BLOBs, FTS shadow tables and
        # WITHOUT ROWID tables. No row content is serialized into the manifest.
        for row in db.execute(f"SELECT * FROM {quoted(name)} NOT INDEXED"):
            count += 1
            encoded = repr(tuple(row)).encode()
            reject_credentials(encoded)
            h.update(encoded + b"\n")
        tables[name] = {"rows": count, "sha256": h.hexdigest()}
    return tables


def inspect(stage, report, *, normalize=False, tables=False):
    path = stage / DATABASE
    checks = report["checks"]
    current = "integrity"
    try:
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            version = report["schema_version"] = db.execute("PRAGMA user_version").fetchone()[0]
            current = "schema"
            require(version == VERSION, "unsupported_schema_version")
            checks[current] = "ok"
            current = "integrity"
            mode = "PRAGMA journal_mode" + ("=DELETE" if normalize else "")
            require(db.execute(mode).fetchone()[0] == "delete", "journal_mode")
            report.update(pages=db.execute("PRAGMA page_count").fetchone()[0], bytes=path.stat().st_size)
            # Recent SQLite versions include virtual tables here. Still run
            # the FTS command to distinguish index damage from page damage.
            intact = db.execute("PRAGMA integrity_check").fetchmany(2) == [("ok",)]
            checks[current] = "ok" if intact else "failed"
            current = "foreign_keys"
            require(db.execute("PRAGMA foreign_key_check").fetchone() is None, "foreign_keys_failed")
            checks[current] = "ok"
            current = "fts5"
            db.execute("BEGIN")
            for name, sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type='table'"):
                if re.match(r"CREATE\s+VIRTUAL\s+TABLE\b", sql, re.I) and re.search(r'\bUSING\s+fts5\s*\(', sql, re.I):
                    fts = quoted(name)
                    db.execute(f"INSERT INTO {fts}({fts}) VALUES('integrity-check')")
            db.rollback()
            checks[current] = "ok"
            current = "integrity"
            require(intact, "integrity_failed")
            current = "memory_restore"
            if (stage/MARKER).exists():
                require((stage/MARKER).stat().st_size == 32, "memory_restore_failed")
            else:
                require(db.execute("SELECT 1 FROM memory_tombstones LIMIT 1").fetchone() is None,
                        "memory_restore_failed")
            verify_memory_restore(db)
            checks[current] = "ok"
            current = "store"
            result = inventory(db) if tables else None
        # Store has no URI flag. Enforce read-only at the filesystem boundary
        # even with the bundled SQLite build where USE_URI is disabled.
        path.chmod(0o400)
        try:
            with closing(Store(path)) as store:
                store.db.execute("PRAGMA query_only=ON")
                for key, source in (("characters", "characters"), ("conversations", "conversations"),
                                    ("active_memories", "memory_versions WHERE status='active'")):
                    report[key] = store.db.execute("SELECT count(*) FROM " + source).fetchone()[0]
        finally:
            path.chmod(0o600)
        checks[current] = "ok"
        return result
    except (Failure, sqlite3.Error, Rejected) as exc:
        checks[current] = "failed"
        if isinstance(exc, Failure):
            raise
        raise Failure(current + "_failed") from None


def preferences(name, data):
    require(len(data) <= 65536, "invalid_preferences")
    values = plistlib.loads(data)
    require(isinstance(values, dict), "invalid_preferences")
    return {k: v for k, v in values.items() if k in PREFERENCES[name]
            and type(v) in (bool, int, float) and math.isfinite(v)}


def save_preferences(state, stage):
    desktop = state / "Desktop"
    if not desktop.is_dir() or desktop.is_symlink():
        return
    for name in PREFERENCES:
        path = state / name
        if not path.is_file() or path.is_symlink():
            continue
        with reader(path) as stream:
            clean = preferences(name, stream.read(65537))
        (stage / "Desktop").mkdir(mode=0o700, exist_ok=True)
        (stage / name).write_bytes(plistlib.dumps(clean))


def create(state, stage, report, backup):
    private(state.stat())
    snapshot(state, stage)
    tables = inspect(stage, report, normalize=True, tables=backup)
    if backup:
        save_preferences(state, stage)
        names = [DATABASE, MARKER, *PREFERENCES]
        files = {name: digest(stage/name) for name in names if (stage/name).exists()}
        manifest = dict(format=ARCHIVE, schema_version=VERSION, files=files, tables=tables)
        (stage/"manifest.json").write_text(json.dumps(manifest, sort_keys=True))
        with workspace(stage) as sandbox:
            restore(stage, sandbox, report)


def read_manifest(archive):
    # Do not accept paths from a manifest until every name has passed
    # the same fixed allowlist used by the writer.
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "invalid_archive")
        return result

    with reader(archive/"manifest.json") as stream:
        data = stream.read((1 << 20) + 1)
        require(len(data) <= 1 << 20, "invalid_archive")
        manifest = json.loads(data, object_pairs_hook=unique)
    require(set(manifest) == {"format", "schema_version", "files", "tables"}, "invalid_archive")
    require(manifest["format"] == ARCHIVE, "invalid_archive")
    require(manifest["schema_version"] == VERSION, "unsupported_schema_version")
    files = manifest["files"]
    require(isinstance(files, dict) and DATABASE in files and set(files) <= {DATABASE, MARKER, *PREFERENCES}, "invalid_inventory")
    for checksum in files.values():
        require(isinstance(checksum, str) and re.fullmatch("[a-f0-9]{64}", checksum), "invalid_inventory")
    tables = manifest["tables"]
    require(isinstance(tables, dict) and tables, "invalid_inventory")
    for entry in tables.values():
        require(isinstance(entry, dict) and set(entry) == {"rows", "sha256"}
                and type(entry["rows"]) is int and entry["rows"] >= 0
                and isinstance(entry["sha256"], str) and re.fullmatch("[a-f0-9]{64}", entry["sha256"]),
                "invalid_inventory")
    expected = {Path(name).parts[0] for name in files} | {"manifest.json"}
    require(set(os.listdir(archive)) == expected, "invalid_inventory")
    if "Desktop" in expected:
        desktop = directory(archive/"Desktop")
        allowed = {Path(name).name for name in set(files) & PREFERENCES.keys()}
        require(set(os.listdir(desktop)) == allowed, "invalid_inventory")
    return manifest


def restore(archive, stage, report):
    manifest = read_manifest(archive)
    files = manifest["files"]
    for name, checksum in files.items():
        path = stage / name
        path.parent.mkdir(mode=0o700, exist_ok=True)
        with reader(archive/name) as src, path.open("xb") as dst:
            if name != DATABASE:
                limit = 32 if name == MARKER else 65536
                payload = src.read(limit + 1)
                require(len(payload) <= limit, "invalid_archive")
                dst.write(payload)
            else:
                shutil.copyfileobj(src, dst)
        path.chmod(0o600)
        require(digest(path) == checksum, "checksum_mismatch")
        if name in PREFERENCES:
            with reader(path) as stream:
                data = stream.read(65537)
            require(plistlib.dumps(preferences(name, data)) == data, "invalid_preferences")
    require(inspect(stage, report, tables=True) == manifest["tables"], "table_mismatch")
    require(digest(stage/DATABASE) == files[DATABASE], "checksum_mismatch")


def run(args):
    checks = dict.fromkeys(("schema", "integrity", "foreign_keys", "fts5", "memory_restore", "store"), "skipped")
    report = dict(format="u-aetheria.db-health-report-v1", healthy=False, schema_version=None,
                  checks=checks, error=None)
    try:
        source = directory(args.state if hasattr(args, "state") else args.archive)
        target = getattr(args, "output", None) or getattr(args, "target", None)
        with workspace(source, target) as stage:
            if args.command in ("verify", "restore"):
                restore(source, stage, report)
            else:
                create(source, stage, report, args.command == "backup")
        report["healthy"] = True
    except Failure as exc:
        report["error"] = str(exc)
    except sqlite3.Error as exc:
        report["error"] = ("snapshot_busy" if getattr(exc, "sqlite_errorcode", None) in
                           (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) else "invalid_database")
    except OSError:
        report["error"] = "file_access_failed"
    except (ValueError, KeyError, TypeError, plistlib.InvalidFileException, RecursionError):
        report["error"] = "invalid_archive"
    except Exception:
        # Never propagate database, plist or filesystem diagnostics to UI.
        report["error"] = "inspection_failed"
    return report


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command, options in (("health", ["state"]), ("backup", ["state", "output"]),
                             ("verify", ["archive"]), ("restore", ["archive", "target"])):
        sub = commands.add_parser(command)
        for key in options:
            sub.add_argument("--" + key, type=Path, required=True)
    report = run(parser.parse_args())
    print(json.dumps(report, sort_keys=True))
    return 0 if report["healthy"] else 1


if __name__ == "__main__":
    sys.exit(main())

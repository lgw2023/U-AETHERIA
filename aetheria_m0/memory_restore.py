"""Guard replacement of the live SQLite file with a pre-forget snapshot."""

from hashlib import sha256
import os
from pathlib import Path
import tempfile

from .identity import Rejected


def marker(db):
    path = db.execute("PRAGMA database_list").fetchone()[2]
    return Path(path + ".forget") if path else None


def fingerprint(db):
    rows = db.execute("SELECT seq,memory_id,review_id FROM memory_tombstones ORDER BY seq")
    h = sha256()
    for row in rows:
        h.update(repr(tuple(row)).encode())
    return h.digest()


def verify(db):
    path = marker(db)
    if path and path.exists() and path.read_bytes() != fingerprint(db):
        raise Rejected("stale_memory_backup")


def protect(db):
    # Persist before the writer commits. A crash between the two writes
    # deliberately fails closed on reopen; never reset the marker on restore.
    path = marker(db)
    if not path:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(fingerprint(db))
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)

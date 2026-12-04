"""Single-owner recovery spike. Only the sealed local coordinator calls the mutation methods."""

import fcntl
import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing
from uuid import UUID, uuid4

from authority import Authority, DENIED, Quarantined

AUTH_TABLES = (
    "pairing",
    "session",
    "challenge",
    "installation_binding",
    "approval",
    "outcome",
)


def atomic(path, data):
    temp = path.with_name(str(uuid4()))
    with temp.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_business(path):
    if path.stat().st_size > 65536:
        raise Quarantined("backup too large")
    with path.open("rb") as file:
        data = file.read(65537)
    if len(data) > 65536:
        raise Quarantined("backup too large")
    rows = json.loads(data)
    if (
        type(rows) is not list
        or not all(
            type(row) is dict
            and set(row) == {"id", "title"}
            and all(type(v) is str and 0 < len(v) <= 256 for v in row.values())
            for row in rows
        )
        or len({row["id"] for row in rows}) != len(rows)
    ):
        raise Quarantined("unexpected business schema")
    return data


class Recovery:
    def __init__(self, home, attest, item=None):
        self.item = item
        self.home = home
        self.attest = attest
        self.control = home / "control.json"

    def record(self, phase, generation=None, pin=None):
        atomic(
            self.control,
            json.dumps(dict(phase=phase, generation=generation, pin=pin)).encode(),
        )

    def state(self):
        try:
            value = json.loads(self.control.read_bytes())
            if set(value) != {"phase", "generation", "pin"}:
                raise ValueError("control")
            return value
        except (OSError, ValueError, AssertionError) as exc:
            raise Quarantined("missing or corrupt control") from exc

    def ready(self):
        try:
            state = self.state()
            if state["phase"] not in ("READY_PAIRED", "READY_UNPAIRED"):
                raise Quarantined("operator recovery required")
            folder = self.home / str(UUID(state["generation"]))
            if folder.is_symlink() or any(
                not (folder / name).is_file() or (folder / name).is_symlink()
                for name in ("auth", "witness", "business.json")
            ):
                raise Quarantined("incomplete generation")
            if digest(self.attest()) != state["pin"]:
                raise Quarantined("root unavailable")
            read_business(folder / "business.json")
            with closing(
                sqlite3.connect(f"{(folder / 'auth').as_uri()}?mode=ro", uri=True)
            ) as db:
                db.execute(
                    "ATTACH DATABASE ? AS guard",
                    (f"{(folder / 'witness').as_uri()}?mode=ro",),
                )
                Authority.verify_epoch(db)
                if (
                    self.item
                    and self.item.access("read")
                    != db.execute("SELECT stamp FROM epoch WHERE id=1").fetchone()[0]
                ):
                    raise Quarantined("independent epoch mismatch")
                if (
                    state["phase"] == "READY_UNPAIRED"
                    and db.execute(
                        "SELECT 1 FROM pairing WHERE state='active' LIMIT 1"
                    ).fetchone()
                ):
                    raise Quarantined("pairing control mismatch")
                if db.execute("SELECT host FROM current_host").fetchall() != [
                    (self.item.host if self.item else state["pin"],)
                ]:
                    raise Quarantined("generation owner mismatch")
            return folder
        except (OSError, ValueError, sqlite3.Error, TypeError) as exc:
            raise Quarantined("invalid live state") from exc

    def open_service(self, authority_type, issuer=None, reserved_pairing=None):
        """Called before enabling issuance, listener or registration in this single-owner Spike."""
        if self.item is None:
            raise Quarantined("trusted installation required")
        folder = self.ready()
        return authority_type(
            folder / "auth",
            self.item.host,
            issuer,
            witness=folder / "witness",
            item=self.item,
            reserved_pairing=reserved_pairing,
        )

    def restore(
        self,
        backup,
        trusted_digest,
        previous,
        stop,
        confirm,
        rotate,
        checkpoint=lambda phase: None,
    ):
        with (self.home / "maintenance.lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self._restore(
                backup, trusted_digest, previous, stop, confirm, rotate, checkpoint
            )

    def _restore(
        self, backup, trusted_digest, previous, stop, confirm, rotate, checkpoint
    ):
        if (
            previous.parent != self.home
            or previous.is_symlink()
            or str(UUID(previous.name)) != previous.name
        ):
            raise Quarantined("invalid retirement target")
        # Caller serializes local maintenance and owns every listener, signer grant and registration.
        # Persist closed first so process termination during shutdown cannot reopen old admission.
        self.record("QUARANTINE")
        stop()
        checkpoint("stopped")
        if not confirm():
            raise Quarantined("local confirmation denied")
        data = read_business(backup)
        if digest(data) != trusted_digest:
            raise Quarantined("unrecognized backup")
        generation = str(uuid4())
        folder = self.home / generation
        folder.mkdir(mode=0o700)
        atomic(folder / "business.json", data)
        checkpoint("staged")
        if previous.exists():
            # Archive the entire retired generation. Only audit tooling opens it, read-only.
            archive = self.home / "retired"
            archive.mkdir(mode=0o700, exist_ok=True)
            target = archive / previous.name
            previous.rename(target)
            for path in target.iterdir():
                if path.is_file():
                    path.chmod(stat.S_IRUSR)
            target.chmod(stat.S_IRUSR | stat.S_IXUSR)
        checkpoint("isolated")
        old = digest(self.attest())
        new = digest(rotate())
        if new == old or digest(self.attest()) != new:
            raise Quarantined("root rollover failed")
        checkpoint("rotated")
        if self.item:
            from c3.anchored import AnchoredAuthority

            auth = AnchoredAuthority(
                folder / "auth",
                self.item.host,
                None,
                witness=folder / "witness",
                item=self.item,
                replace=True,
            )
        else:
            auth = Authority(folder / "auth", new, None, witness=folder / "witness")
        with auth.tx() as db:
            if any(
                db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                for name in AUTH_TABLES
            ):
                raise Quarantined("fresh ledger required")
        checkpoint("before-switch")
        self.record("READY_UNPAIRED", generation, new)
        return self.ready()


class Admission:
    """Cold entry point. Only a successfully opened Authority can own an endpoint."""

    def __init__(self, recovery, authority_type, issuer=None, reserved_pairing=None):
        self.authority = None
        self.reason = None
        try:
            self.authority = recovery.open_service(
                authority_type, issuer, reserved_pairing
            )
        except Quarantined as exc:
            self.reason = str(exc)

    def require(self):
        if self.authority is None:
            raise Quarantined(self.reason)
        return self.authority

    def rpc(self, route, body, certificate):
        if self.authority is None:
            return DENIED
        return self.authority.rpc(route, body, certificate)

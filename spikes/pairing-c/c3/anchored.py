"""Experimental Authority for a database+witness backup that excludes a separately held epoch.

The trusted supervisor supplies the host ID, executable and keychain outside restored inputs.
No auto-enrolment or repair on ordinary startup. A mismatch requires explicit trust replacement.
"""

import subprocess
from uuid import UUID

from authority import Authority, DENIED, Quarantined, uid


class EpochItem:
    def __init__(self, binary, keychain, host):
        self.binary = binary
        self.keychain = keychain
        self.host = str(UUID(host))

    def access(self, operation, *value):
        try:
            result = subprocess.run(
                [self.binary, operation, self.keychain, self.host, *value],
                capture_output=True,
                text=True,
                timeout=3,
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise Quarantined("installation epoch unavailable") from exc
        return result.stdout


class AnchoredAuthority(Authority):
    def __init__(
        self,
        path,
        host,
        issuer,
        *,
        witness,
        item,
        enroll=False,
        replace=False,
        reserved_pairing=None,
    ):
        if item.host != host:
            raise Quarantined("installation identity mismatch")
        self.item = item
        # Enrolment is a separate local provisioning action on an exclusively owned, empty directory.
        if enroll or replace:
            if path.exists() or witness.exists():
                raise Quarantined("enrolment requires empty storage")
            self.initial_epoch = uid()
            item.access("replace" if replace else "create", self.initial_epoch)
        else:
            if not path.is_file() or not witness.is_file():
                raise Quarantined("missing installation state")
            self.initial_epoch = None
        super().__init__(
            path, host, issuer, witness=witness, reserved_pairing=reserved_pairing
        )
        self.initial_epoch = None

    def verify_epoch(self, db):
        super().verify_epoch(db)
        stamp = db.execute("SELECT stamp FROM main.epoch WHERE id=1").fetchone()[0]
        if self.item.access("read") != stamp:
            raise Quarantined("installation epoch mismatch")

    def advance_epoch(self, db):
        if self.initial_epoch is None:
            self.verify_epoch(db)
        elif self.item.access("read") != self.initial_epoch:
            raise Quarantined("provisioning epoch changed")
        super().advance_epoch(db)
        stamp = db.execute("SELECT stamp FROM main.epoch WHERE id=1").fetchone()[0]
        # BEGIN IMMEDIATE already serializes writers. Advance before the SQLite commit.
        # A crash in the gap seals admission on restart and can cost availability.
        self.item.access("replace", stamp)


class ColdAdmission:
    """A cold process accepts no credential requests until all startup checks succeed."""

    def __init__(self, path, host, witness, item):
        self.authority = None
        self.reason = None
        try:
            self.authority = AnchoredAuthority(
                path, host, None, witness=witness, item=item
            )
        except Quarantined as exc:
            self.reason = str(exc)

    def rpc(self, route, body, certificate):
        if self.authority is None:
            return DENIED
        return self.authority.rpc(route, body, certificate)

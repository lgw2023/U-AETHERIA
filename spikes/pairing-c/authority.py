"""One synthetic owner. Private local methods and an explicit peer RPC allowlist."""

import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from hashlib import sha256
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from pki import PEM, public_id, verified_request


def uid():
    return str(uuid4())


def digest(value):
    return sha256(value.encode()).hexdigest()


def secret():
    return secrets.token_urlsafe(32)


DENIED = {"result": "unavailable"}
CAP = "pairing.status"


class Authority:
    def __init__(self, path, host, issuer, clock=time.time):
        self.path, self.host, self.issuer, self.clock = path, host, issuer, clock
        with self.tx() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS challenge(
                    id TEXT PRIMARY KEY, host TEXT, cap TEXT, verifier TEXT, until REAL,
                    state TEXT, attempts INTEGER DEFAULT 0, request TEXT, payload TEXT,
                    installation TEXT, fingerprint TEXT, certificate TEXT, label TEXT,
                    platform TEXT, version TEXT, requested REAL);
                CREATE TABLE IF NOT EXISTS pairing(
                    id TEXT PRIMARY KEY, challenge TEXT UNIQUE REFERENCES challenge(id),
                    owner TEXT, device TEXT, state TEXT);
                CREATE TABLE IF NOT EXISTS session(
                    id TEXT PRIMARY KEY, pairing TEXT REFERENCES pairing(id), access TEXT UNIQUE,
                    refresh TEXT UNIQUE, access_end REAL, family_end REAL, state TEXT,
                    operation TEXT, UNIQUE(pairing, operation));
                CREATE TABLE IF NOT EXISTS observed_time(id INTEGER PRIMARY KEY, latest REAL);
                INSERT OR IGNORE INTO observed_time VALUES(1,0);
                CREATE TABLE IF NOT EXISTS throttle(slot INTEGER PRIMARY KEY, count INTEGER);
            """)
            # Reboot/reopen closes incomplete ceremonies. A new host invalidates old relations.
            db.execute(
                "UPDATE challenge SET state='expired' WHERE state IN ('issued','pending')"
            )
            db.execute(
                """UPDATE pairing SET state='revoked' WHERE challenge IN
                          (SELECT id FROM challenge WHERE host<>?)""",
                (host,),
            )

    @contextmanager
    def tx(self):
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def observed_time(self, db):
        # A deadline that the authority has already observed cannot revive on clock rollback.
        return db.execute(
            "UPDATE observed_time SET latest=MAX(latest,?) WHERE id=1 RETURNING latest",
            (self.clock(),),
        ).fetchone()[0]

    def issue(self):
        challenge, nonce = uid(), secret()
        with self.tx() as db:
            db.execute(
                """INSERT INTO challenge(id,host,cap,verifier,until,state)
                          VALUES(?,?,?,?,?,'issued')""",
                (challenge, self.host, CAP, digest(nonce), self.observed_time(db) + 90),
            )
        return dict(id=challenge, host=self.host, cap=CAP, nonce=nonce)

    def review(self, challenge):
        with self.tx() as db:
            row = db.execute(
                """SELECT label,platform,version,installation,fingerprint,requested,cap
                                FROM challenge WHERE id=? AND host=? AND state='pending' AND until>?""",
                (challenge, self.host, self.observed_time(db)),
            ).fetchone()
            return dict(row) if row else None

    def decide(self, challenge, approve):
        with self.tx() as db:
            row = db.execute(
                "SELECT * FROM challenge WHERE id=? AND host=?", (challenge, self.host)
            ).fetchone()
            if not row or row["state"] != "pending":
                return DENIED
            if row["until"] <= self.observed_time(db):
                db.execute(
                    "UPDATE challenge SET state='expired' WHERE id=?", (challenge,)
                )
                return DENIED
            state = "approved" if approve else "rejected"
            db.execute("UPDATE challenge SET state=? WHERE id=?", (state, challenge))
            if approve:
                db.execute(
                    "INSERT INTO pairing VALUES(?,?,?,?,'active')",
                    (uid(), challenge, "fixture-owner", uid()),
                )
            return {"result": state}

    def revoke(self, challenge):
        with self.tx() as db:
            db.execute(
                """UPDATE pairing SET state='revoked' WHERE challenge IN
                          (SELECT id FROM challenge WHERE id=? AND host=?)""",
                (challenge, self.host),
            )
            db.execute("""UPDATE session SET state='revoked' WHERE pairing IN
                          (SELECT id FROM pairing WHERE state='revoked')""")

    def redeem(self, db, body, now):
        slot = int(now // 10)
        db.execute("DELETE FROM throttle WHERE slot<>?", (slot,))
        db.execute(
            """INSERT INTO throttle VALUES(?,1) ON CONFLICT(slot)
                      DO UPDATE SET count=count+1""",
            (slot,),
        )
        if db.execute("SELECT count FROM throttle").fetchone()[0] > 12:
            return DENIED
        required = {
            "id",
            "host",
            "cap",
            "nonce",
            "request",
            "csr",
            "label",
            "platform",
            "version",
        }
        if set(body) != required or self.issuer is None:
            return DENIED
        row = db.execute(
            "SELECT * FROM challenge WHERE id=? AND host=?", (body["id"], self.host)
        ).fetchone()
        if not row or row["until"] <= now:
            if row:
                db.execute(
                    "UPDATE challenge SET state='expired' WHERE id=? AND state IN ('issued','pending')",
                    (row["id"],),
                )
            return DENIED
        payload = digest(json.dumps(body, sort_keys=True, separators=(",", ":")))
        if row["state"] == "pending" and payload == row["payload"]:
            return {"result": "pending", "certificate": row["certificate"]}
        if row["state"] != "issued" or row["attempts"] >= 5:
            return DENIED
        db.execute("UPDATE challenge SET attempts=attempts+1 WHERE id=?", (row["id"],))
        if (
            body["host"] != self.host
            or body["cap"] != row["cap"]
            or not secrets.compare_digest(digest(body["nonce"]), row["verifier"])
        ):
            return DENIED
        try:
            installation, public = verified_request(body["csr"], body["nonce"])
        except (ValueError, IndexError, UnsupportedAlgorithm, x509.AttributeNotFound):
            return DENIED
        if (
            any(
                not 1 <= len(body[k]) <= 48
                or not body[k].isascii()
                or not body[k].isprintable()
                for k in ("label", "version", "request")
            )
            or body["platform"] != "iOS"
        ):
            return DENIED
        cert = (
            self.issuer.issue(installation, public, client=True)
            .public_bytes(PEM)
            .decode()
        )
        db.execute(
            """UPDATE challenge SET state='pending',request=?,payload=?,installation=?,
                      fingerprint=?,certificate=?,label=?,platform=?,version=?,requested=? WHERE id=?""",
            (
                body["request"],
                payload,
                installation,
                public_id(public),
                cert,
                body["label"],
                body["platform"],
                body["version"],
                now,
                row["id"],
            ),
        )
        return {"result": "pending", "certificate": cert}

    def rpc(self, route, body, peer_certificate):
        # Peer is obtained exclusively from the verified TLS connection. Bind the specific
        # enrollment certificate, including its serial, to avoid cross-pairing key reuse.
        with self.tx() as db:
            now = self.observed_time(db)
            if route == "redeem":
                return self.redeem(db, body, now)
            if not peer_certificate or route not in (
                "status",
                "bootstrap",
                "refresh",
                "check",
                "receipt",
            ):
                return DENIED
            row = db.execute(
                """SELECT c.*, p.id AS pid,p.state AS paired FROM challenge c
                                LEFT JOIN pairing p ON p.challenge=c.id WHERE c.certificate=? AND c.host=?""",
                (peer_certificate, self.host),
            ).fetchone()
            if not row:
                return DENIED
            if row["state"] == "pending" and row["until"] > now and route == "status":
                return {"result": "pending"}
            if row["paired"] != "active":
                return DENIED
            if route == "status":
                return {"result": "approved"}
            pid = row["pid"]
            if route == "check":
                session = db.execute(
                    """SELECT 1 FROM session WHERE pairing=? AND access=? AND
                                        state='active' AND access_end>?""",
                    (pid, digest(body["access"]), now),
                ).fetchone()
                return {"result": CAP} if session else DENIED
            operation = body["operation"]
            if not 1 <= len(operation) <= 64:
                return DENIED
            previous = db.execute(
                "SELECT * FROM session WHERE pairing=? AND operation=?",
                (pid, operation),
            ).fetchone()
            if route == "receipt":
                return {"result": "committed"} if previous else DENIED
            if previous:
                return DENIED  # Unknown result is reconciled via receipt, never re-deliver a secret.
            end = now + 600
            if route == "refresh":
                old = db.execute(
                    "SELECT * FROM session WHERE pairing=? AND refresh=?",
                    (pid, digest(body["refresh"])),
                ).fetchone()
                if not old or old["family_end"] <= now:
                    return DENIED
                if old["state"] != "active":
                    db.execute("UPDATE pairing SET state='revoked' WHERE id=?", (pid,))
                    db.execute(
                        "UPDATE session SET state='revoked' WHERE pairing=?", (pid,)
                    )
                    return DENIED
                db.execute(
                    "UPDATE session SET state='rotated' WHERE id=?", (old["id"],)
                )
                end = old["family_end"]
            elif db.execute("SELECT 1 FROM session WHERE pairing=?", (pid,)).fetchone():
                return DENIED
            access, refresh = secret(), secret()
            db.execute(
                "INSERT INTO session VALUES(?,?,?,?,?,?,'active',?)",
                (
                    uid(),
                    pid,
                    digest(access),
                    digest(refresh),
                    min(now + 30, end),
                    end,
                    operation,
                ),
            )
            return {"result": "issued", "access": access, "refresh": refresh}

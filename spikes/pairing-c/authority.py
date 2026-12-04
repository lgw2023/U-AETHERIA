"""One synthetic owner. Private local methods and an explicit peer RPC allowlist."""

import json
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from pki import PEM, public_id, verified_request, verified_installation


def uid():
    return str(uuid4())


def digest(value):
    return sha256(value.encode()).hexdigest()


def secret():
    return secrets.token_urlsafe(32)


DENIED = {"result": "unavailable"}
CAP = "pairing.status"


def payload_digest(body):
    # Wire payloads have ASCII field names and string values. Hash the full request.
    return digest(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    )


def receipt_for(kind, body):
    return {
        "operation": body["operation"],
        "kind": kind,
        "digest": payload_digest(body),
    }


class Quarantined(RuntimeError):
    pass


class Authority:
    def __init__(
        self,
        path,
        host,
        issuer,
        clock=time.time,
        *,
        witness=None,
        reserved_pairing=None,
    ):
        self.path, self.host, self.issuer, self.clock = path, host, issuer, clock
        self.reserved_pairing = reserved_pairing
        self.witness = witness or Path(path).with_suffix(".witness")
        # Test default is a sibling. Restoration copies only the ordinary database.
        # Rollback-journal ATTACH gives one atomic commit for both on a local filesystem.
        with self.connection() as db:
            tables = db.execute(
                "SELECT name FROM main.sqlite_master WHERE type='table'"
            ).fetchall()
            known = db.execute(
                "SELECT name FROM guard.sqlite_master WHERE name='epoch'"
            ).fetchone()
            if bool(tables) != bool(known):
                raise Quarantined(
                    "missing installation witness or legacy/unavailable database"
                )
            if tables:
                self.verify_epoch(db)
            else:
                stamp = uid()
                for schema in ("main", "guard"):
                    db.execute(
                        f"CREATE TABLE {schema}.epoch(id INTEGER PRIMARY KEY CHECK(id=1), stamp TEXT NOT NULL)"
                    )
                    db.execute(f"INSERT INTO {schema}.epoch VALUES(1,?)", (stamp,))
            schema_sql = """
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
                CREATE TABLE IF NOT EXISTS outcome(
                    owner TEXT NOT NULL, pairing TEXT NOT NULL REFERENCES pairing(id),
                    operation TEXT NOT NULL, kind TEXT NOT NULL, payload_digest TEXT NOT NULL,
                    result TEXT NOT NULL, PRIMARY KEY(owner,pairing,operation));
                CREATE TABLE IF NOT EXISTS installation_binding(
                    host TEXT, installation TEXT, fingerprint TEXT, marker TEXT,
                    PRIMARY KEY(host,installation));
                CREATE TABLE IF NOT EXISTS current_host(id INTEGER PRIMARY KEY CHECK(id=1), host TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS approval(
                    challenge TEXT PRIMARY KEY, host TEXT, principal TEXT, decided REAL, result TEXT);
            """
            for statement in schema_sql.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("INSERT OR REPLACE INTO current_host VALUES(1,?)", (host,))
            # Reboot/reopen closes incomplete ceremonies. A new host invalidates old relations.
            db.execute(
                "UPDATE challenge SET state='expired' WHERE state IN ('issued','pending')"
            )
            db.execute(
                """UPDATE pairing SET state='revoked' WHERE challenge IN
                          (SELECT id FROM challenge WHERE host<>?)""",
                (host,),
            )

            db.execute("""UPDATE session SET state='revoked' WHERE pairing IN
                          (SELECT id FROM pairing WHERE state='revoked')""")
            self.advance_epoch(db)

    @staticmethod
    def verify_epoch(db):
        try:
            matches = db.execute("""SELECT 1 FROM main.epoch m JOIN guard.epoch g
                                    ON m.id=g.id AND m.stamp=g.stamp WHERE m.id=1""").fetchone()
        except sqlite3.OperationalError as exc:
            raise Quarantined("missing recovery witness") from exc
        if not matches:
            raise Quarantined("restore requires new trust establishment")

    @staticmethod
    def advance_epoch(db):
        stamp = uid()
        for schema in ("main", "guard"):
            db.execute(f"UPDATE {schema}.epoch SET stamp=? WHERE id=1", (stamp,))

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("ATTACH DATABASE ? AS guard", (str(self.witness),))
            for schema in ("main", "guard"):
                if (
                    db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0]
                    != "delete"
                ):
                    raise Quarantined("requires rollback journals")
                db.execute(f"PRAGMA {schema}.synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db

    @contextmanager
    def tx(self):
        with self.connection() as db:
            self.verify_epoch(db)
            if (
                db.execute("SELECT host FROM current_host WHERE id=1").fetchone()[0]
                != self.host
            ):
                raise Quarantined("retired Host")
            before = db.total_changes
            yield db
            if db.total_changes != before:
                self.advance_epoch(db)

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
        # First-round unit fixture. The Mac entry point derives its principal from a private pipe.
        return self.local_decision(
            challenge, "approved" if approve else "rejected", "unit-fixture"
        )

    def local_decision(self, challenge, state, principal):
        if state not in ("approved", "rejected", "cancelled"):
            return DENIED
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
                db.execute(
                    "INSERT INTO approval VALUES(?,?,?,?,?)",
                    (
                        challenge,
                        self.host,
                        principal,
                        self.observed_time(db),
                        "expired",
                    ),
                )
                return DENIED
            db.execute(
                "INSERT INTO approval VALUES(?,?,?,?,?)",
                (challenge, self.host, principal, self.observed_time(db), state),
            )
            db.execute("UPDATE challenge SET state=? WHERE id=?", (state, challenge))
            if state == "approved":
                db.execute(
                    "INSERT INTO pairing VALUES(?,?,?,?,'active')",
                    (self.reserved_pairing or uid(), challenge, "fixture-owner", uid()),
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

    def device_certificate(self, installation, public, challenge, payload):
        return self.issuer.issue(installation, public, client=True)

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
        native = set(body) == (required - {"csr"}) | {
            "statement",
            "signature",
            "public",
        }
        if (not native and set(body) != required) or self.issuer is None:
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
            if native:
                installation, public, marker = verified_installation(body)
            else:
                installation, public = verified_request(body["csr"], body["nonce"])
                marker = "legacy-csr"
        except (
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            IndexError,
            UnsupportedAlgorithm,
            x509.AttributeNotFound,
        ):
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
        fingerprint = public_id(public)
        prior = db.execute(
            "SELECT fingerprint,marker FROM installation_binding WHERE host=? AND installation=?",
            (self.host, installation),
        ).fetchone()
        if prior and tuple(prior) != (fingerprint, marker):
            return DENIED
        db.execute(
            "INSERT OR IGNORE INTO installation_binding VALUES(?,?,?,?)",
            (self.host, installation, fingerprint, marker),
        )
        cert = (
            self.device_certificate(installation, public, row["id"], payload)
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
        try:
            return self._rpc(route, body, peer_certificate)
        except (Quarantined, sqlite3.DatabaseError):
            return DENIED

    def _rpc(self, route, body, peer_certificate):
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
                """SELECT c.*, p.id AS pid,p.state AS paired,p.owner AS owner FROM challenge c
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
                if set(body) != {"operation", "kind", "digest"}:
                    return DENIED
                outcome = db.execute(
                    """SELECT result FROM outcome WHERE owner=? AND pairing=? AND operation=?
                       AND kind=? AND payload_digest=?""",
                    (row["owner"], pid, operation, body["kind"], body["digest"]),
                ).fetchone()
                return {"result": outcome["result"]} if outcome else DENIED
            expected = {"operation", "refresh"} if route == "refresh" else {"operation"}
            if set(body) != expected:
                return DENIED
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
            db.execute(
                "INSERT INTO outcome VALUES(?,?,?,?,?,?)",
                (
                    row["owner"],
                    pid,
                    operation,
                    route,
                    payload_digest(body),
                    "committed",
                ),
            )
            return {"result": "issued", "access": access, "refresh": refresh}

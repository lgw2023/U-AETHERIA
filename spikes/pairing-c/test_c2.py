"""Post-fix invariants on synthetic records; no production state or network."""

import os
import shutil
import sqlite3
import unittest
from pathlib import Path

from authority import Authority, DENIED, Quarantined, receipt_for, uid
from pki import Issuer, enrollment, new_key
import test_spike


class C2(unittest.TestCase):
    def setUp(self):
        self.f = test_spike.Spike()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def test_receipt_binds_type_payload_key_and_durable_result(self):
        f = self.f
        initial = f.active()
        body = {"operation": uid(), "refresh": initial["refresh"]}
        match = receipt_for("refresh", body)
        self.assertEqual(f.wire("receipt", match), DENIED)
        self.assertEqual(f.wire("refresh", body)["result"], "issued")
        for wrong in (
            {"operation": body["operation"]},
            receipt_for("refresh", dict(body, refresh="different")),
            dict(match, kind="bootstrap"),
            dict(match, operation=uid()),
        ):
            self.assertEqual(f.wire("receipt", wrong), DENIED)
        for _ in range(2):
            self.assertEqual(f.wire("receipt", match), {"result": "committed"})
        with f.auth.tx() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM session").fetchone()[0], 2
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM outcome").fetchone()[0], 2
            )
        f.qr, f.key = f.auth.issue(), new_key()
        f.body.update(f.qr, request=uid(), csr=enrollment(f.key, uid(), f.qr["nonce"]))
        f.active()
        self.assertEqual(f.wire("receipt", match), DENIED)

    def test_receipt_owner_is_taken_from_authority(self):
        f = self.f
        f.pending()
        f.auth.decide(f.qr["id"], True)
        body = {"operation": uid()}
        result = f.wire("bootstrap", body)
        self.assertEqual(result["result"], "issued")
        with f.auth.tx() as db:
            db.execute("UPDATE pairing SET owner='fixture-successor'")
        self.assertEqual(f.wire("receipt", receipt_for("bootstrap", body)), DENIED)

    def test_signed_installation_cannot_mix_keys_or_challenges(self):
        import base64
        import json
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from pki import DER, public_id

        f = self.f
        marker = uid()

        def request(qr, key):
            spki = key.public_key().public_bytes(
                DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            statement = dict(
                protocol="uaetheria-install-c2",
                installation=f.install,
                marker=marker,
                fingerprint=public_id(key.public_key()),
                host=qr["host"],
                challenge=qr["id"],
                cap=qr["cap"],
                nonce=qr["nonce"],
            )
            raw = json.dumps(statement).encode()

            def b64(data):
                return base64.b64encode(data).decode()

            return dict(
                **qr,
                platform="iOS",
                label="Fixture",
                version="C2",
                request=uid(),
                public=b64(spki),
                statement=b64(raw),
                signature=b64(key.sign(raw, ec.ECDSA(hashes.SHA256()))),
            )

        original = request(f.qr, f.key)
        self.assertEqual(f.wire("redeem", original)["result"], "pending")
        qr = f.auth.issue()
        new = request(qr, new_key())
        self.assertEqual(f.wire("redeem", original | qr), DENIED)
        self.assertEqual(
            f.wire("redeem", new | {"signature": original["signature"]}), DENIED
        )
        self.assertEqual(f.wire("redeem", new), DENIED)
        self.assertEqual(f.wire("redeem", request(qr, f.key))["result"], "pending")

    def test_aborted_commit_has_no_receipt(self):
        f = self.f
        f.pending()
        f.auth.decide(f.qr["id"], True)
        body = {"operation": uid()}
        with f.auth.tx() as db:
            db.execute("""CREATE TRIGGER fail_outcome BEFORE INSERT ON outcome BEGIN
                          SELECT RAISE(ABORT,'fixture interrupted'); END""")
        self.assertEqual(f.wire("bootstrap", body), DENIED)
        self.assertEqual(f.wire("receipt", receipt_for("bootstrap", body)), DENIED)
        with f.auth.tx() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM session").fetchone()[0], 0
            )

    def test_host_replacement_retires_all_sessions(self):
        f = self.f
        first = f.active()
        second = f.wire("refresh", {"refresh": first["refresh"], "operation": uid()})
        new = Authority(f.store, uid(), Issuer())
        peer = f.identity[0].read_text()
        for tokens in (first, second):
            self.assertEqual(
                new.rpc("check", {"access": tokens["access"]}, peer), DENIED
            )
            self.assertEqual(
                new.rpc(
                    "refresh", {"refresh": tokens["refresh"], "operation": uid()}, peer
                ),
                DENIED,
            )
        with new.tx() as db:
            self.assertEqual(
                dict(db.execute("SELECT state,count(*) FROM session GROUP BY state")),
                {"revoked": 2},
            )
            self.assertEqual(
                dict(db.execute("SELECT state,count(*) FROM pairing GROUP BY state")),
                {"revoked": 1},
            )
        with self.assertRaises(Quarantined):
            f.auth.issue()

    def test_database_only_restore_is_quarantined(self):
        f = self.f
        folder = Path(os.getenv("C2_SQLITE_EVIDENCE", f.folder / "restore"))
        folder.mkdir(mode=0o700)
        # Keep the witness outside the directory that the backup/restore operator copies.
        ordinary = folder / "ordinary"
        private = folder / "installation"
        ordinary.mkdir()
        private.mkdir()
        f.store = ordinary / "active.sqlite"
        guard = private / "witness.sqlite"
        f.auth = Authority(f.store, f.host, f.phone_ca, witness=guard)
        f.qr = f.auth.issue()
        f.body.update(f.qr, csr=enrollment(f.key, f.install, f.qr["nonce"]))
        f.endpoint = f.listener()
        old = f.active()
        fresh = f.wire("refresh", {"refresh": old["refresh"], "operation": uid()})
        self.assertEqual(
            f.wire("check", {"access": fresh["access"]}), {"result": "pairing.status"}
        )
        backup = folder / "before-revocation.sqlite"
        shutil.copyfile(
            f.store, backup
        )  # Quiescent fixture, DELETE journal, all handles closed.
        f.auth.revoke(f.qr["id"])
        shutil.copyfile(f.store, folder / "revoked.sqlite")
        shutil.copyfile(backup, f.store)
        with self.assertRaises(Quarantined):
            Authority(f.store, f.host, f.phone_ca, witness=guard)
        for pair in (old, fresh):
            self.assertEqual(f.wire("check", {"access": pair["access"]}), DENIED)
            self.assertEqual(
                f.wire("refresh", {"operation": uid(), "refresh": pair["refresh"]}),
                DENIED,
            )
        with self.assertRaises(Quarantined):
            Authority(f.store, uid(), Issuer(), witness=private / "missing")
        with sqlite3.connect(f.store) as db:
            self.assertEqual(
                db.execute("SELECT state FROM pairing").fetchone()[0], "active"
            )
        print(
            "Restored active SQLite image; independent witness rejected reopen and both credential generations."
        )

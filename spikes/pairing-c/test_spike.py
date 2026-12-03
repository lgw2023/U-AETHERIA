"""Run with python -m unittest -v. All wire calls use TLS; local decisions use Authority."""

import errno
import multiprocessing
import struct
import socket
import ssl
import statistics
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock
from device import reconnect

from cryptography.hazmat.primitives import serialization
from authority import Authority, DENIED, CAP, uid, receipt_for
from gateway import Listener, call, listening
from pki import Issuer, PEM, enrollment, new_key, public_id


def race(*operations):
    barrier = Barrier(len(operations))

    def start(op):
        barrier.wait(timeout=3)
        return op()

    with ThreadPoolExecutor(len(operations)) as pool:
        return list(pool.map(start, operations))


def restart_listener(pipe, store, host, certificate, private_key, client_root):
    # This process serves already-enrolled peers only.
    authority = Authority(store, host, None)
    with listening(
        Listener(authority, certificate, private_key, client_root)
    ) as endpoint:
        pipe.send(endpoint)
        pipe.recv()
    pipe.close()


class Spike(unittest.TestCase):
    def _formatMessage(self, msg, standardMsg):
        # unittest otherwise includes complete unexpected responses and SQLite bytes.
        return msg or "fixture assertion failed (payload omitted)"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.host, self.install = uid(), uid()
        self.dns = self.host + ".local"
        self.ca, self.phone_ca = Issuer(), Issuer()
        self.now = time.time()
        self.store = self.folder / "fixture.sqlite"
        self.auth = Authority(self.store, self.host, self.phone_ca, lambda: self.now)
        self.root = self.file("anchor", self.ca.cert.public_bytes(PEM))
        self.client_root = self.file(
            "client-anchor", self.phone_ca.cert.public_bytes(PEM)
        )
        self.endpoint = self.listener()
        self.key = new_key()
        self.qr = self.auth.issue()
        self.body = dict(
            **self.qr,
            request=uid(),
            csr=enrollment(self.key, self.install, self.qr["nonce"]),
            label="Fixture phone",
            platform="iOS",
            version="spike.1",
        )
        self.identity = None

    def file(self, name, data):
        path = self.folder / name
        path.write_bytes(data)
        path.chmod(0o600)
        return path

    def keyfile(self, key):
        return self.file(
            uid(),
            key.private_bytes(
                PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            ),
        )

    def listener(self, ca=None, dns=None, address="127.0.0.1", **cert_options):
        key = new_key()
        leaf = (ca or self.ca).issue(
            "Fixture host", key.public_key(), dns=dns or self.dns, **cert_options
        )
        server = Listener(
            self.auth,
            self.file(uid(), leaf.public_bytes(PEM)),
            self.keyfile(key),
            self.client_root,
            address,
        )
        return self.enterContext(listening(server))

    def wire(self, route, body=None):
        return call(
            self.endpoint, self.dns, self.root, route, body or {}, self.identity
        )

    def pending(self):
        result = self.wire("redeem", self.body)
        self.assertEqual(result["result"], "pending")
        self.identity = (
            self.file(uid(), result["certificate"].encode()),
            self.keyfile(self.key),
        )
        return result

    def active(self):
        self.pending()
        self.assertEqual(self.auth.decide(self.qr["id"], True), {"result": "approved"})
        result = self.wire("bootstrap", {"operation": uid()})
        self.assertEqual(result["result"], "issued")
        return result

    def test_01_unpaired_directory(self):
        for route in (
            "characters",
            "devices",
            "owner",
            "bootstrap",
            "status",
            "approve",
            "rpc",
        ):
            self.assertEqual(self.wire(route), DENIED)
        self.pending()
        self.assertEqual(self.wire("characters"), DENIED)
        self.assertEqual(self.wire("bootstrap", {"operation": uid()}), DENIED)
        with self.auth.tx() as db:
            for table in ("pairing", "session"):
                self.assertEqual(
                    db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0
                )

    def test_02_expired(self):
        self.now += 90
        self.assertEqual(self.wire("redeem", self.body), DENIED)
        # Reopen with the clock wound back; an expired ceremony cannot revive.
        self.now -= 90
        self.assertEqual(self.wire("redeem", self.body), DENIED)

    def test_03_repeated_redeem(self):
        result = self.pending()
        self.assertEqual(self.wire("redeem", self.body), result)
        self.assertEqual(self.wire("redeem", dict(self.body, request=uid())), DENIED)
        self.assertEqual(self.wire("redeem", dict(self.body, label="changed")), DENIED)

    def test_04_wrong_host(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            call(self.endpoint, "other.local", self.root, "status", {})
        self.assertEqual(self.wire("redeem", dict(self.body, host=uid())), DENIED)

    def test_05_untrusted_discovery(self):
        advertised = self.listener(ca=Issuer())
        with self.assertRaises(ssl.SSLCertVerificationError):
            call(advertised, self.dns, self.root, "redeem", self.body)

    def test_06_wrong_device_key(self):
        self.active()
        cert = self.identity[0]
        self.identity = cert, self.keyfile(new_key())
        with self.assertRaises(ssl.SSLError):
            self.wire("status")
        self.identity = None
        self.assertEqual(self.wire("status", {"installation": self.install}), DENIED)

    def test_07_copied_qr(self):
        other = new_key()
        stolen = dict(self.body, csr=enrollment(other, uid(), self.qr["nonce"]))
        self.assertEqual(self.wire("redeem", stolen)["result"], "pending")
        review = self.auth.review(self.qr["id"])
        self.assertEqual(review["fingerprint"], public_id(other.public_key()))
        self.assertNotEqual(review["fingerprint"], public_id(self.key.public_key()))
        self.assertEqual(
            set(review),
            set(
                "label platform version installation fingerprint requested cap".split()
            ),
        )
        self.assertEqual(self.auth.decide(self.qr["id"], False), {"result": "rejected"})
        self.assertEqual(self.auth.decide(self.qr["id"], True), DENIED)
        with self.auth.tx() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM pairing").fetchone()[0], 0
            )

    def test_08_guess_budget(self):
        for _ in range(5):
            self.assertEqual(self.wire("redeem", dict(self.body, nonce=uid())), DENIED)
        self.assertEqual(self.wire("redeem", self.body), DENIED)
        for _ in range(7):
            self.assertEqual(self.wire("redeem", dict(self.body, id=uid())), DENIED)
        qr = self.auth.issue()
        valid = (
            self.body | qr | {"csr": enrollment(self.key, self.install, qr["nonce"])}
        )
        self.assertEqual(self.wire("redeem", valid), DENIED)
        self.now += 10
        self.assertEqual(self.wire("redeem", valid)["result"], "pending")

    def test_09_concurrent_redeem(self):
        # Independent DB connections contend on the same durable transition.
        def redeem():
            return self.auth.rpc("redeem", dict(self.body, request=uid()), None)[
                "result"
            ]

        self.assertCountEqual(race(redeem, redeem), ["pending", "unavailable"])

    def test_10_approve_deny(self):
        self.pending()
        result = race(
            lambda: self.auth.decide(self.qr["id"], True),
            lambda: self.auth.decide(self.qr["id"], False),
        )
        self.assertEqual(result.count(DENIED), 1)
        with self.auth.tx() as db:
            state = db.execute("SELECT state FROM challenge").fetchone()[0]
            self.assertEqual(
                db.execute("SELECT count(*) FROM pairing").fetchone()[0],
                int(state == "approved"),
            )
            self.assertIn({"result": state}, result)
            self.assertIn(state, ("approved", "rejected"))

    def test_11_revoke_refresh(self):
        old = self.active()
        peer = self.identity[0].read_text()
        minted, _ = race(
            lambda: self.auth.rpc(
                "refresh", {"refresh": old["refresh"], "operation": uid()}, peer
            ),
            lambda: self.auth.revoke(self.qr["id"]),
        )
        for item in (old, minted):
            if "access" in item:
                self.assertEqual(self.wire("check", {"access": item["access"]}), DENIED)
                self.assertEqual(
                    self.wire(
                        "refresh", {"refresh": item["refresh"], "operation": uid()}
                    ),
                    DENIED,
                )

    def test_12_rotated_refresh(self):
        old = self.active()
        rotate = {"refresh": old["refresh"], "operation": uid()}
        new = self.wire("refresh", rotate)
        self.assertEqual(new["result"], "issued")
        self.assertEqual(
            self.wire("receipt", receipt_for("refresh", rotate)),
            {"result": "committed"},
        )
        self.assertEqual(self.wire("refresh", dict(rotate, operation=uid())), DENIED)
        self.assertEqual(self.wire("check", {"access": new["access"]}), DENIED)

    def test_13_old_access(self):
        old = self.active()
        fresh = self.wire("refresh", {"refresh": old["refresh"], "operation": uid()})
        self.assertEqual(self.wire("check", {"access": old["access"]}), DENIED)
        self.assertEqual(
            self.wire("check", {"access": fresh["access"]}), {"result": CAP}
        )
        self.now += 30
        self.assertEqual(self.wire("check", {"access": fresh["access"]}), DENIED)
        self.now += 600
        self.assertEqual(
            self.wire("refresh", {"refresh": fresh["refresh"], "operation": uid()}),
            DENIED,
        )

    def test_14_new_installation(self):
        old = self.active()
        old_identity = self.identity
        self.identity = None
        self.assertEqual(self.wire("check", {"access": old["access"]}), DENIED)
        self.auth.revoke(self.qr["id"])
        self.key, self.install, self.qr = new_key(), uid(), self.auth.issue()
        self.body.update(
            self.qr,
            csr=enrollment(self.key, self.install, self.qr["nonce"]),
            request=uid(),
        )
        new = self.active()
        self.assertNotEqual(new["access"], old["access"])
        self.identity = old_identity
        self.assertEqual(self.wire("check", {"access": new["access"]}), DENIED)

    def test_15_host_reinstall(self):
        old = self.active()
        self.auth = Authority(self.store, uid(), Issuer())
        peer = self.identity[0].read_text()
        self.assertEqual(
            self.auth.rpc("check", {"access": old["access"]}, peer), DENIED
        )
        with self.auth.tx() as db:
            self.assertEqual(
                db.execute("SELECT state FROM pairing").fetchone()[0], "revoked"
            )

    def test_16_certificate_rotation(self):
        self.active()
        self.endpoint = self.listener()
        self.assertEqual(self.wire("status"), {"result": "approved"})
        for options in (
            {"ca": Issuer()},
            {"expired": True},
            {"client": True},
            {"dns": "elsewhere.local"},
        ):
            self.endpoint = self.listener(**options)
            with self.assertRaises(ssl.SSLCertVerificationError):
                self.wire("status")

    def test_17_missing_key(self):
        old = self.active()
        self.identity[1].unlink()
        vault = Mock()

        def load():
            self.identity[1].stat()
            return self.identity, old["access"]

        vault.load.side_effect = load
        self.assertEqual(
            reconnect(self.endpoint, self.dns, self.root, vault), "pair-again"
        )
        vault.clear.assert_not_called()

    def test_18_denied_keystore(self):
        self.active()
        vault = Mock()
        vault.load.side_effect = PermissionError("fixture key store locked")
        self.assertEqual(reconnect(self.endpoint, self.dns, self.root, vault), "unlock")
        vault.clear.assert_not_called()

    def test_19_offline_revoke(self):
        old = self.active()
        self.auth.revoke(self.qr["id"])
        self.assertEqual(self.wire("check", {"access": old["access"]}), DENIED)
        self.assertEqual(
            self.wire("refresh", {"refresh": old["refresh"], "operation": uid()}),
            DENIED,
        )

    def test_20_reconnect(self):
        old = self.active()
        self.auth.revoke(self.qr["id"])
        self.auth = Authority(self.store, self.host, self.phone_ca, lambda: self.now)
        self.endpoint = self.listener()
        vault = Mock()
        vault.load.return_value = self.identity, old["access"]
        self.assertEqual(
            reconnect(self.endpoint, self.dns, self.root, vault), "pair-again"
        )
        vault.clear.assert_called_once_with()
        self.assertEqual(self.wire("status"), DENIED)
        self.assertEqual(self.wire("bootstrap", {"operation": uid()}), DENIED)

    def test_21_network_recovery(self):
        self.active()
        with socket.socket() as other, self.assertRaises(OSError) as exc:
            other.bind(self.endpoint)
        self.assertEqual(exc.exception.errno, errno.EADDRINUSE)
        old = self.endpoint
        with listening(
            Listener(
                self.auth,
                self.file(
                    "rotated",
                    self.ca.issue(
                        "fixture", self.key.public_key(), dns=self.dns
                    ).public_bytes(PEM),
                ),
                self.keyfile(self.key),
                self.client_root,
                "::1",
            )
        ) as alternate:
            self.assertEqual(
                call(alternate, self.dns, self.root, "status", {}, self.identity),
                {"result": "approved"},
            )
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(alternate[:2], timeout=1)
        print("loopback", old, alternate, "occupied / alternate address / closed")

    def test_22_bound_payload_and_cleanup(self):
        old = self.active()
        for value in [
            self.qr["nonce"],
            old["access"],
            old["refresh"],
            "BEGIN PRIVATE KEY",
        ]:
            self.assertNotIn(value.encode(), self.store.read_bytes())
        self.assertEqual(self.wire("redeem", dict(self.body, cap="memory")), DENIED)
        self.assertEqual(self.wire("check", {"access": old["access"]}), {"result": CAP})
        samples = []
        for _ in range(30):
            start = time.perf_counter()
            self.assertEqual(
                self.wire("check", {"access": old["access"]}), {"result": CAP}
            )
            samples.append(round((time.perf_counter() - start) * 1000, 3))
        print(
            "fresh TLS + status ms n=30 median",
            statistics.median(samples),
            "p95",
            sorted(samples)[28],
            "raw",
            samples,
        )

    def test_23_role_purpose_nonce_and_wrong_peer(self):
        old = self.active()
        self.qr = self.auth.issue()
        other_key = new_key()
        self.body.update(
            self.qr, csr=enrollment(other_key, uid(), uid()), request=uid()
        )
        self.assertEqual(self.wire("redeem", self.body), DENIED)
        self.body.update(csr=enrollment(other_key, uid(), self.qr["nonce"]))
        self.assertEqual(self.wire("redeem", dict(self.body, cap="memory")), DENIED)
        self.key = other_key
        self.active()
        self.assertEqual(self.wire("check", {"access": old["access"]}), DENIED)
        self.assertEqual(
            self.wire("refresh", {"refresh": old["refresh"], "operation": uid()}),
            DENIED,
        )
        for route in ("characters", "memory", "rpc", "grant", "approve", "issue"):
            self.assertEqual(self.wire(route), DENIED)

    def test_24_paused_approval_and_restart(self):
        self.pending()
        self.now += 120
        self.assertIsNone(self.auth.review(self.qr["id"]))
        self.assertEqual(self.auth.decide(self.qr["id"], True), DENIED)
        self.assertEqual(self.wire("bootstrap", {"operation": uid()}), DENIED)
        self.qr = self.auth.issue()
        self.body.update(
            self.qr, csr=enrollment(self.key, self.install, self.qr["nonce"])
        )
        self.active()
        key = new_key()
        leaf = self.ca.issue("restarted", key.public_key(), dns=self.dns)
        pem = self.file(uid(), leaf.public_bytes(PEM))
        private = self.keyfile(key)
        ctx = multiprocessing.get_context("spawn")
        for expected in ("approved", "unavailable"):
            parent, child = ctx.Pipe()
            process = ctx.Process(
                target=restart_listener,
                args=(child, self.store, self.host, pem, private, self.client_root),
            )
            process.start()
            child.close()
            try:
                self.assertTrue(parent.poll(5))
                port = parent.recv()
                self.assertEqual(
                    call(port, self.dns, self.root, "status", {}, self.identity)[
                        "result"
                    ],
                    expected,
                )
            finally:
                parent.send("stop")
                parent.close()
                process.join(5)
                if process.is_alive():
                    process.terminate()
                    process.join()
            self.assertEqual(process.exitcode, 0)
            with self.assertRaises(ConnectionRefusedError):
                socket.create_connection(port, timeout=1)
            self.auth.revoke(self.qr["id"])

    def test_25_oversize_and_unknown(self):
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tls.load_verify_locations(cafile=str(self.root))
        with (
            socket.create_connection(self.endpoint, timeout=2) as raw,
            tls.wrap_socket(raw, server_hostname=self.dns) as stream,
        ):
            from gateway import read_frame, LIMIT

            stream.sendall(struct.pack("!I", LIMIT + 1))
            self.assertEqual(read_frame(stream), DENIED)
        self.pending()
        self.auth.decide(self.qr["id"], True)
        key = {"operation": uid()}
        self.assertEqual(self.wire("bootstrap", key)["result"], "issued")
        self.assertEqual(self.wire("receipt", receipt_for("bootstrap", key)), {"result": "committed"})
        self.assertEqual(self.wire("bootstrap", key), DENIED)
        self.assertEqual(self.wire("bootstrap", {"operation": uid()}), DENIED)
        with self.auth.tx() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM session").fetchone()[0], 1
            )

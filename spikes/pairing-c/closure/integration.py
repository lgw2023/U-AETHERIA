"""One issuer, real TLS transport and AppKit automation, isolated business-only recovery."""

import asyncio
import shutil
import sqlite3
import subprocess
import tempfile
from contextlib import ExitStack, closing
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from authority import Authority, DENIED, Quarantined, uid
from gateway import Listener, call, listening
from mac_approval import signed_review
from aetheria_m0.__main__ import request
from types import SimpleNamespace
from pki import PEM, enrollment, public_id
from vfs import vfs
from privacy_fixture import Registration
from recovery import Recovery, digest, read_business, AUTH_TABLES


def integrate(
    out,
    root,
    client,
    server,
    keys,
    admin,
    issue,
    team,
    pairing,
    next_pairing,
    supervised_state,
    fresh_issue,
):
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as live:
        tmp = Path(tmp)

        def pem(name, data):
            path = tmp / name
            path.write_bytes(data)
            path.chmod(0o600)
            return path

        def keyfile(name, k):
            return pem(
                name,
                k.private_bytes(
                    PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
                ),
            )

        root_path = pem("root", root.public_bytes(PEM))
        server_cert = x509.load_der_x509_certificate(server)
        dns = server_cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value.get_values_for_type(x509.DNSName)[0]
        peer = x509.load_der_x509_certificate(client)
        identity = pem("client", peer.public_bytes(PEM)), keyfile("client-key", keys[0])

        class SealedIssuer:
            def issue(self, _, pub, *, client):
                assert client and public_id(pub) == public_id(keys[0].public_key())
                return x509.load_der_x509_certificate(issue())

        home = out / "recovery"
        home.mkdir(mode=0o700)
        old = home / uid()
        old.mkdir()
        previous = public_id(root.public_key())
        authority = Authority(
            old / "auth",
            previous,
            SealedIssuer(),
            witness=old / "witness",
            reserved_pairing=pairing,
        )
        server_key = keyfile("server-key", keys[1])
        endpoint = live.enter_context(
            listening(
                Listener(
                    authority,
                    pem("server", server_cert.public_bytes(PEM)),
                    server_key,
                    root_path,
                )
            )
        )

        def wire(route, body):
            return call(endpoint, dns, root_path, route, body, identity)

        challenge = authority.issue()
        body = dict(
            **challenge,
            request=uid(),
            csr=enrollment(keys[0], uid(), challenge["nonce"]),
            label="Closure",
            platform="iOS",
            version="fixture",
        )
        assert wire("redeem", body)["result"] == "pending"
        assert wire("bootstrap", {"operation": uid()}) == DENIED

        async def approve():
            starting = await request(supervised_state, "status")

            def generation(row):
                return (row["host_pid"], row["core_pid"], row["core_restarts"])

            expected = generation(starting)

            async def current():
                try:
                    return (
                        generation(await request(supervised_state, "status"))
                        == expected
                    )
                except (OSError, KeyError, TimeoutError):
                    return False

            host = SimpleNamespace(
                proc=SimpleNamespace(pid=expected[1], returncode=None),
                stopping=asyncio.Event(),
            )
            result = await signed_review(
                host,
                authority,
                challenge["id"],
                out / "approval",
                team,
                fixture_action="approved",
                generation_live=current,
            )
            assert result == {"result": "approved"}

        asyncio.run(approve())
        first = wire("bootstrap", {"operation": uid()})
        second = wire("refresh", {"operation": uid(), "refresh": first["refresh"]})
        assert wire("check", {"access": second["access"]}) == {
            "result": "pairing.status"
        }
        with authority.tx() as db:
            assert db.execute("SELECT id FROM pairing").fetchone()[0] == pairing
            print(
                "sqlite",
                sqlite3.sqlite_version,
                "vfs",
                vfs(old / "auth"),
                [
                    (key, db.execute("PRAGMA " + key).fetchone()[0])
                    for key in ("journal_mode", "synchronous", "fullfsync")
                ],
            )
        admin("revoke")
        authority.revoke(challenge["id"])

        def denied(check):
            for tokens in (first, second):
                assert check("check", {"access": tokens["access"]}) == DENIED
                assert (
                    check("refresh", {"refresh": tokens["refresh"], "operation": uid()})
                    == DENIED
                )

        denied(wire)
        print(
            "one SE issuer: pending denied, signed AppKit fixture approved, mTLS bootstrap/rotate/revoke verified"
        )
        backup = out / "backup"
        backup.mkdir()
        business = b'[{"id":"scene-1","title":"Closure fixture"}]'
        (old / "business.json").write_bytes(business)
        shutil.copyfile(old / "business.json", backup / "business.json")
        listing = sorted(p.name for p in backup.iterdir())
        assert listing == ["business.json"]
        print("actual fixture backup manifest", listing, digest(business))
        attestor = lambda: admin("attest")
        recovery = Recovery(home, attestor)
        recovery.record("QUARANTINE")

        registration = Registration(0xFFFFFFFF, "IOS13-Recovery-" + uid(), endpoint[1])
        live.callback(registration.close)

        def stop():
            if registration.ref is not None:
                admin("quarantine")
            live.close()
            assert registration.ref is None

        next_roots = []

        def rotate():
            cert = x509.load_der_x509_certificate(admin("rotate"))
            next_roots.append(cert)
            return cert.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )

        # The crash worker exits by signal in a genuinely separate process. Only this fixture owns the state.
        # Never fork the Python process that ran threaded TLS or AppKit supervision on macOS.
        import sys

        for point in ("stopped", "staged", "isolated", "rotated", "before-switch"):
            trial = home / ("crash-" + point)
            trial.mkdir()
            dummy = trial / uid()
            dummy.mkdir()
            (dummy / "business.json").write_bytes(business)
            stop()
            proc = subprocess.run(
                [
                    sys.executable,
                    Path(__file__).with_name("recovery_worker.py"),
                    trial,
                    dummy,
                    backup / "business.json",
                    digest(business),
                    point,
                    out / "attest-caller",
                    out / "rotate-caller",
                ]
            )
            assert proc.returncode == -9
            try:
                Recovery(trial, attestor).ready()
            except Quarantined:
                pass
            else:
                raise AssertionError(point)
        for ok, hash_value in [(False, digest(business)), (True, "untrusted")]:
            try:
                recovery.restore(
                    backup / "business.json", hash_value, old, stop, lambda: ok, rotate
                )
            except Quarantined:
                pass
            else:
                raise AssertionError("untrusted restore")

        def local_confirm():
            helper = out / "recover-approval"
            req = f'anchor apple generic and identifier "org.uaetheria.spike-c2.recovery.fixture" and certificate leaf[subject.OU] = "{team}"'
            subprocess.run(
                ["codesign", "--verify", "--strict", "-R", "=" + req, helper],
                check=True,
            )
            with subprocess.Popen(
                [helper], stdin=subprocess.PIPE, stdout=subprocess.PIPE
            ) as child:
                try:
                    subprocess.run(
                        [out / "approval", "--verify-running", str(child.pid), req],
                        check=True,
                    )
                    answer = child.communicate(digest(business).encode(), timeout=10)[0]
                    return child.returncode == 0 and answer.decode().strip() == digest(
                        business
                    )
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()

        folder = recovery.restore(
            backup / "business.json", digest(business), old, stop, local_confirm, rotate
        )
        assert read_business(folder / "business.json") == business
        newpin = recovery.state()["pin"]
        assert newpin != previous
        new = Authority(folder / "auth", newpin, None, witness=folder / "witness")
        denied(lambda r, b: new.rpc(r, b, peer.public_bytes(PEM).decode()))
        with new.tx() as db:
            assert all(
                db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0
                for t in AUTH_TABLES
            )
        with closing(
            sqlite3.connect(
                f"file:{home / 'retired' / old.name / 'auth'}?mode=ro", uri=True
            )
        ) as db:
            assert db.execute("SELECT count(*) FROM approval").fetchone()[0] == 1

        def closed(r):
            try:
                r.ready()
            except Quarantined:
                return
            raise AssertionError("unexpected admission")

        closed(Recovery(home, lambda: b"unknown"))
        witness = folder / "witness"
        witness.rename(folder / "held")
        closed(recovery)
        assert not witness.exists()
        witness.write_bytes(b"corrupt")
        closed(recovery)
        witness.unlink()
        (folder / "held").rename(witness)
        assert recovery.ready() == folder
        admin("pair-fresh")
        new_client = x509.load_der_x509_certificate(fresh_issue("issue-client"))
        new_host = x509.load_der_x509_certificate(fresh_issue("issue-host"))
        new_root = pem("next-root", next_roots[-1].public_bytes(PEM))
        new_dns = new_host.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value.get_values_for_type(x509.DNSName)[0]

        class FreshIssuer:
            def issue(self, _, pub, *, client):
                assert client and public_id(pub) == public_id(keys[0].public_key())
                return new_client

        authority = Authority(
            folder / "auth",
            newpin,
            FreshIssuer(),
            witness=folder / "witness",
            reserved_pairing=next_pairing,
        )
        endpoint = live.enter_context(
            listening(
                Listener(
                    authority,
                    pem("next-server", new_host.public_bytes(PEM)),
                    server_key,
                    new_root,
                )
            )
        )
        import ssl

        for name, pin, ident in [
            (dns, root_path, identity),
            (new_dns, new_root, identity),
        ]:
            try:
                call(endpoint, name, pin, "status", {}, ident)
            except ssl.SSLError:
                pass
            else:
                raise AssertionError("old pin or certificate accepted")
        assert root_path.read_bytes() == root.public_bytes(PEM)
        identity = (pem("next-client", new_client.public_bytes(PEM)), identity[1])
        dns, root_path = new_dns, new_root
        challenge = authority.issue()
        body.update(
            challenge, request=uid(), csr=enrollment(keys[0], uid(), challenge["nonce"])
        )
        assert wire("redeem", body)["result"] == "pending"
        assert wire("bootstrap", {"operation": uid()}) == DENIED
        asyncio.run(approve())
        recovery.record("READY_PAIRED", folder.name, newpin)
        new_session = wire("bootstrap", {"operation": uid()})
        assert wire("check", {"access": new_session["access"]}) == {
            "result": "pairing.status"
        }
        denied(wire)
        with authority.tx() as db:
            expiry = db.execute(
                "SELECT access_end FROM session WHERE state='active'"
            ).fetchone()[0]
        authority.clock = lambda: expiry + 1
        assert wire("check", {"access": new_session["access"]}) == DENIED
        with authority.tx() as db:
            assert db.execute("SELECT state FROM session").fetchone()[0] == "active"
        print(
            "expired access denied; stored Session.state still active until explicit revoke"
        )
        authority.revoke(challenge["id"])
        print(
            "new root TLS rejected old pin and certificate; explicit new pairing obtained Session; both retired generations denied"
        )
        print(
            "five process-kill points closed; missing/wrong root and missing/corrupt witness closed; retired audit readable; old credentials denied"
        )

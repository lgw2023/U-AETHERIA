"""Exercise a signed HostRoot executable across processes. No system trust changes."""

import os
import secrets
import ssl
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from asn1crypto import algos, keys, x509 as asn
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from authority import Authority, DENIED
from pki import enrollment, Issuer
from gateway import Listener, call, listening
from pki import DER, PEM, new_key, public_id


def certificate(signer, root, subject, dns=None):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    issuer = asn.Name.build({"common_name": "C2 " + public_id(root)[:24]})
    alg = algos.SignedDigestAlgorithm({"algorithm": "sha256_ecdsa"})
    is_root = dns is None
    extensions = [
        {
            "extn_id": "basic_constraints",
            "critical": True,
            "extn_value": asn.BasicConstraints({"ca": is_root}),
        },
        {
            "extn_id": "key_usage",
            "critical": True,
            "extn_value": asn.KeyUsage(
                {"key_cert_sign", "crl_sign"} if is_root else {"digital_signature"}
            ),
        },
    ]
    if dns:
        extensions.extend(
            [
                {
                    "extn_id": "subject_alt_name",
                    "extn_value": asn.GeneralNames([asn.GeneralName("dns_name", dns)]),
                },
                {
                    "extn_id": "extended_key_usage",
                    "extn_value": asn.ExtKeyUsageSyntax(["server_auth"]),
                },
            ]
        )
    tbs = asn.TbsCertificate(
        {
            "version": "v3",
            "serial_number": x509.random_serial_number(),
            "signature": alg,
            "issuer": issuer,
            "subject": issuer if is_root else asn.Name.build({"common_name": dns}),
            "validity": {
                "not_before": asn.Time({"utc_time": now - timedelta(minutes=1)}),
                "not_after": asn.Time(
                    {"utc_time": now + timedelta(days=2 if is_root else 1)}
                ),
            },
            "subject_public_key_info": keys.PublicKeyInfo.load(
                subject.public_bytes(
                    DER, serialization.PublicFormat.SubjectPublicKeyInfo
                )
            ),
            "extensions": asn.Extensions(extensions),
        }
    )
    der = asn.Certificate(
        {
            "tbs_certificate": tbs,
            "signature_algorithm": alg,
            "signature_value": signer("sign", tbs.dump()),
        }
    ).dump()
    return x509.load_der_x509_certificate(der)


def exercise(binary, evidence):
    if not os.getenv("C2_TEST_KEYCHAIN"):
        raise ValueError("dedicated synthetic Keychain required")
    ident = str(uuid4())

    def invoke(action, data=b"", ok=True):
        result = subprocess.run(
            [binary, action, ident], input=data, capture_output=True, timeout=10
        )
        if ok:
            result.check_returncode()
        else:
            assert result.returncode and not result.stdout
            print(action, result.stderr.decode().strip())
        return result.stdout

    # Only the explicit bootstrap path may create a key. Open/sign never repair.
    point = invoke("create")
    try:
        root = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
        invoke("create", ok=False)
        assert invoke("public") == point
        print("reopened SPKI", public_id(root), invoke("export-check").decode().strip())
        invoke("denied", ok=False)
        ledger = evidence / ("root-binding-" + ident + ".sqlite")
        issuer = Issuer()
        host = Authority(ledger, public_id(root), issuer)
        qr = host.issue()
        device = new_key()
        enrolled = host.rpc(
            "redeem",
            dict(
                **qr,
                csr=enrollment(device, str(uuid4()), qr["nonce"]),
                request=str(uuid4()),
                label="Fixture",
                version="c2",
                platform="iOS",
            ),
            None,
        )
        peer = enrolled["certificate"]
        assert host.decide(qr["id"], True)["result"] == "approved"
        session = host.rpc("bootstrap", {"operation": str(uuid4())}, peer)
        root_again = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), invoke("public")
        )
        reopened = Authority(ledger, public_id(root_again), issuer)
        assert (
            reopened.rpc("check", {"access": session["access"]}, peer)["result"]
            == "pairing.status"
        )
        anchor = certificate(invoke, root, root)
        anchor.verify_directly_issued_by(anchor)
        anchor_file = evidence / "host-root.pem"
        anchor_file.write_bytes(anchor.public_bytes(PEM))
        dns = ident + ".local"

        class Status:
            def rpc(self, *unused):
                return {"result": "fixture"}

        for index in range(2):
            assert invoke("public") == point
            key = new_key()
            leaf = certificate(invoke, root, key.public_key(), dns)
            leaf.verify_directly_issued_by(anchor)
            cert = evidence / f"host-leaf-{index}.pem"
            cert.write_bytes(leaf.public_bytes(PEM))
            with tempfile.TemporaryDirectory() as temp:
                private = Path(temp) / "leaf.key"
                private.write_bytes(
                    key.private_bytes(
                        PEM,
                        serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption(),
                    )
                )
                with listening(
                    Listener(Status(), cert, private, anchor_file)
                ) as endpoint:
                    assert call(endpoint, dns, anchor_file, "status", {}) == {
                        "result": "fixture"
                    }
                    try:
                        call(endpoint, "wrong.local", anchor_file, "status", {})
                    except ssl.SSLCertVerificationError:
                        pass
                    else:
                        raise AssertionError("name accepted")
            print("verified TLS leaf", index, leaf.serial_number)
    finally:
        invoke("delete")
    invoke("public", ok=False)
    invoke("sign", b"missing", ok=False)
    new_point = invoke("create")
    try:
        assert new_point != point
        new_root = ec.EllipticCurvePublicKey.from_encoded_point(
            ec.SECP256R1(), new_point
        )
        new_host = Authority(ledger, public_id(new_root), issuer)
        assert new_host.rpc("check", {"access": session["access"]}, peer) == DENIED
        assert (
            new_host.rpc(
                "refresh",
                {"operation": str(uuid4()), "refresh": session["refresh"]},
                peer,
            )
            == DENIED
        )
    finally:
        invoke("delete")
    invoke("public", ok=False)
    print("explicit new bootstrap changed public key; cleanup confirmed")


def locked_keychain(binary):
    # Lock only a new disposable Keychain. Retain no password or wrapped key.
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "c2.keychain-db"
        password = secrets.token_hex(24)
        run_id = str(uuid4())

        def security(*args):
            subprocess.run(
                ["security", *args], capture_output=True, check=True, timeout=10
            )

        def key(action):
            return subprocess.run(
                [binary, action, run_id],
                input=b"synthetic certificate input",
                capture_output=True,
                env={**os.environ, "C2_TEST_KEYCHAIN": str(path)},
                timeout=8,
            )

        security("create-keychain", "-p", password, path)
        try:
            first = key("create")
            first.check_returncode()
            assert key("public").stdout == first.stdout
            security("lock-keychain", path)
            denied = key("sign")
            assert (
                denied.returncode and not denied.stdout and b"-25293" in denied.stderr
            )
            security("unlock-keychain", "-p", password, path)
            assert key("public").stdout == first.stdout
            key("delete").check_returncode()
            print("isolated locked Keychain: sign -25293, same public key after unlock")
        finally:
            security("delete-keychain", path)


if __name__ == "__main__":
    raise SystemExit(
        "Historical C2 driver retired. Use closure/check_signer.py with an explicit synthetic C2_TEST_KEYCHAIN."
    )

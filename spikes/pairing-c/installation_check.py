"""The fixture owns the simulated QR/UI and DER encoder. iOS owns the key, wire requests and secrets."""

import base64
import json
import plistlib
import select
import subprocess
import sys
import tempfile
from pathlib import Path

from asn1crypto import csr, keys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from apple_checks import BUNDLE, compile_for
from authority import uid
from pki import DER, public_id
from test_spike import Spike


def encode(data):
    return base64.b64encode(data).decode()


def state_counts(authority, stage):
    with authority.tx() as db:
        states = {}
        for table in ("challenge", "pairing", "session"):
            rows = db.execute(f"SELECT state,count(*) FROM {table} GROUP BY state")
            states[table] = dict(rows.fetchall())
        print(stage, json.dumps(states, sort_keys=True))


def run(sim):
    fixture = Spike()
    try:
        fixture.setUp()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            ent = folder / "simulator.plist"
            group = "SPIKELOCAL." + BUNDLE
            ent.write_bytes(
                plistlib.dumps(
                    {"application-identifier": group, "keychain-access-groups": [group]}
                )
            )
            binary = folder / "install-probe"
            compile_for(
                "iphonesimulator",
                "arm64-apple-ios17.0-simulator",
                "Installation.swift",
                binary,
                "-Xlinker",
                "-sectcreate",
                "-Xlinker",
                "__TEXT",
                "-Xlinker",
                "__entitlements",
                "-Xlinker",
                ent,
            )
            compile_for(
                "iphoneos",
                "arm64-apple-ios17.0",
                "Installation.swift",
                folder / "device",
            )
            with subprocess.Popen(
                ["xcrun", "simctl", "spawn", sim, binary],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                bufsize=1,
            ) as device:

                def send(fields):
                    device.stdin.write(json.dumps(fields) + "\n")
                    device.stdin.flush()

                def read():
                    if not select.select([device.stdout], [], [], 10)[0]:
                        raise TimeoutError("device stage")
                    line = device.stdout.readline()
                    if not line:
                        raise RuntimeError("device stopped")
                    return json.loads(line)

                try:
                    send(
                        dict(
                            run=uid(),
                            dns=fixture.dns,
                            port=str(fixture.endpoint[1]),
                            anchor=encode(fixture.ca.cert.public_bytes(DER)),
                        )
                    )
                    public = ec.EllipticCurvePublicKey.from_encoded_point(
                        ec.SECP256R1(), base64.b64decode(read()["public"])
                    )
                    spki = public.public_bytes(
                        DER, serialization.PublicFormat.SubjectPublicKeyInfo
                    )
                    request = csr.CertificationRequest.load(
                        base64.b64decode(
                            "".join(fixture.body["csr"].splitlines()[1:-1])
                        )
                    )
                    request["certification_request_info"]["subject_pk_info"] = (
                        keys.PublicKeyInfo.load(spki)
                    )
                    send(
                        {
                            "csrInfo": encode(
                                request["certification_request_info"].dump()
                            )
                        }
                    )
                    request["signature"] = base64.b64decode(read()["signature"])
                    pem = (
                        "-----BEGIN CERTIFICATE REQUEST-----\n"
                        + encode(request.dump())
                        + "\n-----END CERTIFICATE REQUEST-----\n"
                    )
                    send(dict(fixture.body, csr=pem))
                    assert read() == {"state": "pending-no-session"}
                    state_counts(fixture.auth, "pending")
                    review = fixture.auth.review(fixture.qr["id"])
                    assert (
                        review["fingerprint"] == public_id(public)
                        and review["installation"] == fixture.install
                    )
                    assert fixture.auth.decide(fixture.qr["id"], True) == {
                        "result": "approved"
                    }
                    send({"action": "continue"})
                    assert read() == {"state": "issued-stored-rotated"}
                    state_counts(fixture.auth, "rotated")
                    fixture.auth.revoke(fixture.qr["id"])
                    state_counts(fixture.auth, "revoked")
                    send({"action": "reconnect"})
                    assert read() == {"state": "revoked-clean"}
                    assert device.wait(timeout=5) == 0
                    print(
                        "iOS simulator → Mac TLS: CSR, mTLS pending, local approval, session Keychain rotation, revoke, 3 items removed"
                    )
                finally:
                    device.stdin.close()
                    if device.poll() is None:
                        device.terminate()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    run(sys.argv[1])

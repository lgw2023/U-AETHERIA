"""iOS constructs and signs its installation binding and sends it over TLS."""

import asyncio
import base64
import json
import plistlib
import select
import subprocess
import sys
import tempfile
from pathlib import Path


from apple_checks import BUNDLE, compile_for
from authority import uid
from pki import DER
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


async def approve(authority, challenge, helper, team):
    from mac_approval import managed_host, signed_review

    async with managed_host() as host:
        result = await signed_review(
            host, authority, challenge, helper, team, fixture_action="approved"
        )
        assert result == {"result": "approved"}
        with authority.tx() as db:
            print(
                "AppKit approval",
                dict(
                    db.execute(
                        "SELECT * FROM approval WHERE challenge=?", (challenge,)
                    ).fetchone()
                ),
            )


def run(sim, helper, team):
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
                    send({k: v for k, v in fixture.body.items() if k != "csr"})
                    local = read()
                    assert read() == {"state": "pending-no-session"}
                    state_counts(fixture.auth, "pending")
                    review = fixture.auth.review(fixture.qr["id"])
                    assert (
                        review["fingerprint"] == local["fingerprint"]
                        and review["installation"] == local["installation"]
                    )
                    asyncio.run(approve(fixture.auth, fixture.qr["id"], helper, team))
                    send({"action": "continue"})
                    assert read() == {"state": "issued-stored-rotated"}
                    state_counts(fixture.auth, "rotated")
                    fixture.auth.revoke(fixture.qr["id"])
                    state_counts(fixture.auth, "revoked")
                    send({"action": "reconnect"})
                    assert read() == {"state": "revoked-clean"}
                    assert device.wait(timeout=5) == 0
                    print(
                        "iOS simulator → Mac TLS: native installation proof, mTLS pending, local approval, session Keychain rotation, revoke, 3 items removed"
                    )
                finally:
                    device.stdin.close()
                    if device.poll() is None:
                        device.terminate()
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    run(sys.argv[1], Path(sys.argv[2]), sys.argv[3])

"""Run from pairing-c with PYTHONPATH=. Take snapshots only while every Authority process is stopped."""

import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4

from anchored import AnchoredAuthority, ColdAdmission, EpochItem
from authority import CAP, DENIED, Quarantined, uid
from pki import Issuer, enrollment, new_key


def worker(out, action):
    config = json.loads((out / "fixture.json").read_text())
    host = config["host"]
    live = out / "live"
    item = EpochItem(out / "anchor-item", out / "c3-anchor.keychain-db", host)
    observed = {}
    if action == "crash":
        access = item.access

        def terminate_after_replace(op, *args):
            value = access(op, *args)
            if op == "replace":
                os._exit(86)
            return value

        item.access = terminate_after_replace

    if action == "deny":
        gate = ColdAdmission(live / "auth", host, live / "witness", item)
        assert gate.authority is None
        _, cert, first, last = json.loads((out / "private-session.json").read_text())
        for pair in (first, last):
            assert gate.rpc("check", {"access": pair["access"]}, cert) == DENIED
            assert (
                gate.rpc(
                    "refresh", {"operation": uid(), "refresh": pair["refresh"]}, cert
                )
                == DENIED
            )
        print(
            json.dumps(
                dict(
                    startup="quarantined",
                    reason=gate.reason,
                    credentialChecksDenied=4,
                    authorityOpened=False,
                    pid=os.getpid(),
                )
            )
        )
        return
    auth = AnchoredAuthority(
        live / "auth",
        host,
        Issuer() if action == "prepare" else None,
        witness=live / "witness",
        item=item,
        enroll=action == "prepare",
    )
    if action == "prepare":
        challenge = auth.issue()
        body = dict(
            **challenge,
            request=uid(),
            csr=enrollment(new_key(), uid(), challenge["nonce"]),
            label="C3",
            platform="iOS",
            version="1",
        )
        pending = auth.rpc("redeem", body, None)
        assert pending["result"] == "pending"
        # Trusted local fixture decision; real UI and transport are tested separately.
        assert auth.decide(challenge["id"], True)["result"] == "approved"
        cert = pending["certificate"]
        first = auth.rpc("bootstrap", {"operation": uid()}, cert)
        last = auth.rpc(
            "refresh", {"operation": uid(), "refresh": first["refresh"]}, cert
        )
        assert auth.rpc("check", {"access": last["access"]}, cert) == {"result": CAP}
        (out / "private-session.json").write_text(
            json.dumps([challenge["id"], cert, first, last])
        )
        observed["active_before_snapshot"] = True
    elif action == "revoke":
        ceremony, cert, first, last = json.loads(
            (out / "private-session.json").read_text()
        )
        auth.revoke(ceremony)
        for tokens in (first, last):
            assert auth.rpc("check", {"access": tokens["access"]}, cert) == DENIED
            assert (
                auth.rpc(
                    "refresh", {"operation": uid(), "refresh": tokens["refresh"]}, cert
                )
                == DENIED
            )
        observed["denied_after_revoke"] = 4
    elif action != "open":
        raise AssertionError("unexpected admission")
    print(json.dumps(dict(observed, pid=os.getpid())))


def check(out):
    os.umask(0o077)
    out.mkdir(mode=0o700)
    (out / "live").mkdir()
    (out / "snapshot").mkdir()
    host = str(uuid4())
    (out / "fixture.json").write_text(json.dumps({"host": host}))
    item = EpochItem(out / "anchor-item", out / "c3-anchor.keychain-db", host)
    subprocess.run(
        [
            "clang",
            "-O2",
            "-Wno-deprecated-declarations",
            "-framework",
            "Security",
            "-framework",
            "CoreFoundation",
            Path(__file__).with_name("anchor_item.c"),
            "-o",
            item.binary,
        ],
        check=True,
    )
    subprocess.run(["codesign", "--sign", "-", "--force", item.binary], check=True)
    receipts = []

    def run(action, expected=0):
        res = subprocess.run(
            [sys.executable, __file__, out, action],
            capture_output=True,
            text=True,
            timeout=45,
        )
        if res.returncode != expected:
            raise RuntimeError(f"{action}: {res.returncode}\n{res.stderr}")
        data = json.loads(res.stdout) if res.stdout else {}
        receipts.append(dict(action=action, exit=res.returncode, **data))
        return data

    def stamp():
        return hashlib.sha256(item.access("read").encode()).hexdigest()

    def hashes(where):
        return {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(where.iterdir())
        }

    chain = item.keychain
    paths_before = subprocess.check_output(["security", "list-keychains", "-d", "user"])
    subprocess.run(
        ["security", "create-keychain", "-p", secrets.token_hex(24), chain], check=True
    )
    try:
        run("prepare")
        live, backup = out / "live", out / "snapshot"
        assert set(hashes(live)) == {"auth", "witness"}
        for name in ("auth", "witness"):
            shutil.copyfile(live / name, backup / name)
        snapshot = hashes(backup)
        assert hashes(live) == snapshot
        active_epoch = stamp()
        # The crash is injected only in the separate atomicity check, never in the restore/open runs.
        run("revoke")
        revoked_epoch = stamp()
        assert revoked_epoch != active_epoch
        for name in ("auth", "witness"):
            shutil.copyfile(live / name, out / ("revoked-" + name))
        shutil.copyfile(backup / "auth", live / "auth")
        assert "restore" in run("deny")["reason"]
        shutil.copyfile(backup / "witness", live / "witness")
        assert snapshot == hashes(live)
        with sqlite3.connect(f"{(live / 'auth').as_uri()}?mode=ro", uri=True) as db:
            assert db.execute("SELECT state FROM pairing").fetchall() == [("active",)]
            assert db.execute(
                "SELECT count(*) FROM session WHERE state='active'"
            ).fetchone() == (1,)
        before_start = stamp()
        assert before_start == revoked_epoch
        assert run("deny")["reason"] == "installation epoch mismatch"
        assert stamp() == before_start and hashes(live) == snapshot
        for name in ("auth", "witness"):
            shutil.copyfile(out / ("revoked-" + name), live / name)
        run("open")
        before_crash = stamp()
        run("crash", 86)
        assert (
            stamp() != before_crash
            and run("deny")["reason"] == "installation epoch mismatch"
        )
        assert len({r["pid"] for r in receipts if "pid" in r}) == sum(
            "pid" in r for r in receipts
        )
        print(
            json.dumps(
                dict(
                    snapshot=snapshot,
                    beforeRevocation=active_epoch,
                    afterRevocation=revoked_epoch,
                    afterRestoringBoth=before_start,
                    childProcesses=receipts,
                ),
                indent=2,
            )
        )
    finally:
        subprocess.run(["security", "delete-keychain", chain], check=True)
        (out / "private-session.json").unlink(missing_ok=True)
        assert not chain.exists()
        assert (
            subprocess.check_output(["security", "list-keychains", "-d", "user"])
            == paths_before
        )


if __name__ == "__main__":
    target = Path(sys.argv[1]).resolve()
    if len(sys.argv) == 3:
        worker(target, sys.argv[2])
    else:
        check(target)

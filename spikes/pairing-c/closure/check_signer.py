"""Build fixed-request native callers for one synthetic installation on this Mac."""

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

SOURCE = Path(__file__).resolve().parent
ADMIN = "org.uaetheria.spike-c2.management"
HOST = "org.uaetheria.spike-c2.supervisor"
TEAM = "962554J6D3"


def cmd(*args, **kw):
    return subprocess.run(args, check=True, **kw)


def test(out, identity, interlocked=False):
    with tempfile.TemporaryDirectory(prefix="ios13-owner-", dir="/tmp") as name:
        exercise(out, identity, interlocked, Path(name))


def exercise(out, identity, interlocked, private):
    keychain = Path(os.environ["C2_TEST_KEYCHAIN"])
    assert keychain == out / "synthetic.keychain-db" and not keychain.exists()
    out.mkdir(mode=0o700)
    run, pair, request = [str(uuid4()) for _ in range(3)]
    keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(2)]

    def spki(key):
        return base64.b64encode(
            key.public_key().public_bytes(
                serialization.Encoding.DER,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        ).decode()

    client, server = map(spki, keys)
    config = dict(
        keychain=str(keychain),
        ledger=str(out / "ledger.sqlite"),
        generation=run,
        pairing=pair,
        spki=client,
        hostSPKI=server,
        nextPairing=str(uuid4()),
        nextGeneration=str(uuid4()),
        raceKey=str(uuid4()),
        supervisor=str(private / "supervisor.sock"),
    )
    (out / "Config.swift").write_text(
        "enum ClosureConfig {\n"
        + "\n".join(f"static let {k} = {json.dumps(v)}" for k, v in config.items())
        + "\n}"
    )
    cmd(
        "go",
        "build",
        "-buildmode=c-archive",
        "-o",
        out / "template.a",
        SOURCE / "template.go",
    )
    cmd("clang", "-c", "-fobjc-arc", SOURCE / "peer.m", "-o", out / "peer.o")
    signer = out / "signer"
    cmd(
        "swiftc",
        *(["-D", "CLOSURE_TEST_INTERLOCK"] if interlocked else []),
        "-import-objc-header",
        SOURCE / "peer.h",
        SOURCE.parent / "apple/HostRoot.swift",
        SOURCE / "signer.swift",
        out / "Config.swift",
        out / "peer.o",
        out / "template.a",
        "-framework",
        "Security",
        "-lsqlite3",
        "-lbsm",
        "-o",
        signer,
    )

    def sign(binary, ident, cert=identity):
        cmd(
            "codesign",
            "-f",
            "-s",
            cert,
            "--options",
            "runtime",
            "--timestamp=none",
            "-i",
            ident,
            binary,
        )

    sign(signer, "org.uaetheria.spike-c2.signer")
    runtime = private / "runtime"
    runtime.mkdir()
    tree = subprocess.check_output(
        [
            "git",
            "-C",
            SOURCE.parents[2],
            "ls-tree",
            "-r",
            "--name-only",
            "c2094f8",
            "aetheria_m0",
        ]
    )
    files = {}
    for name in tree.decode().splitlines():
        if Path(name).suffix not in (".py", ".sql", ".mjs"):
            continue
        content = subprocess.check_output(["git", "show", "c2094f8:" + name])
        dest = runtime / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
        files[name] = hashlib.sha256(content).hexdigest()
    python = Path(sys.executable).resolve()
    settings = dict(
        runtime=str(runtime),
        socket=config["supervisor"],
        state=str(private / "state"),
        python=str(python),
        pythonSHA=hashlib.sha256(python.read_bytes()).hexdigest(),
    )
    manifest = ",\n".join(json.dumps(k) + ":" + json.dumps(v) for k, v in files.items())
    (out / "HostConfig.swift").write_text(
        "enum HostConfig {\n"
        + "\n".join(f"static let {k} = {json.dumps(v)}" for k, v in settings.items())
        + "\nstatic let files=["
        + manifest
        + "]\n}"
    )
    guardian = out / "host-supervisor"
    cmd(
        "swiftc",
        "-import-objc-header",
        SOURCE / "peer.h",
        SOURCE / "HostSupervisor.swift",
        out / "HostConfig.swift",
        out / "peer.o",
        "-framework",
        "Security",
        "-lbsm",
        "-o",
        guardian,
    )
    sign(guardian, "org.uaetheria.spike-c2.host-supervisor")
    seq = 0

    def call(
        label,
        role,
        message,
        ok=True,
        cert=identity,
        orphan=False,
        empty=False,
        build_only=False,
        drop=False,
    ):
        nonlocal seq
        seq += 1
        header = dict(
            SIGNER=str(signer), REQUEST=message, ORPHAN=int(orphan), DROP=int(drop)
        )
        (out / "case.h").write_text(
            "\n".join(f"#define {k} {json.dumps(v)}" for k, v in header.items())
        )
        binary = out / f"caller-{seq}"
        cmd(
            "clang",
            "-I",
            out,
            SOURCE / "caller.c",
            out / "peer.o",
            "-framework",
            "Foundation",
            "-framework",
            "Security",
            "-lbsm",
            "-o",
            binary,
        )
        sign(binary, role, cert)
        if build_only:
            return binary
        env = os.environ.copy()
        if empty:
            env.pop("C2_TEST_KEYCHAIN", None)
        result = subprocess.run([binary], env=env, capture_output=True, timeout=8)
        assert bool(result.stdout) == ok and (
            orphan or (result.returncode == 0) == ok
        ), (label, result.stderr)
        print(label, "accepted" if ok else "denied", flush=True)
        return result.stdout

    unit_challenge = str(uuid4())
    unit_digest = hashlib.sha256(b"verified fixture proof").hexdigest()

    def leaf(
        operation,
        key,
        ref=request,
        generation=run,
        pairing=pair,
        challenge=unit_challenge,
        payload=unit_digest,
    ):
        if operation == "issue-host":
            challenge, payload = "host-bootstrap", "-"
        return "\n".join(
            [operation, ref, generation, pairing, key, "2", challenge, payload]
        )

    def grant(generation, pairing, challenge, payload):
        return "\n".join(
            ["bind-verified", generation, pairing, challenge, payload, client]
        )

    def issue_verified(generation, pairing, challenge, payload):
        call(
            "store validated challenge",
            ADMIN,
            grant(generation, pairing, challenge, payload),
        )
        return call(
            "issue validated device",
            HOST,
            leaf(
                "issue-client",
                client,
                challenge,
                generation,
                pairing,
                challenge,
                payload,
            ),
        )

    def start_owner():
        owner = subprocess.Popen([guardian], stdin=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while not (private / "state/host.sock").is_socket():
                if owner.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("supervised Host did not start")
                time.sleep(0.03)
            return owner
        except BaseException:
            owner.stdin.close()
            owner.wait(timeout=12)
            raise

    owner = None
    passwd = secrets.token_hex(24)
    original = subprocess.check_output(["security", "list-keychains", "-d", "user"])
    cmd("security", "create-keychain", "-p", passwd, keychain)
    try:
        owner = start_owner()
        root = x509.load_der_x509_certificate(call("bootstrap", ADMIN, "bootstrap"))
        root.verify_directly_issued_by(root)
        point = os.environ.get("IOS13_RECOVERY_CHECKPOINT")
        if point:
            assert point in (
                "stopped",
                "staged",
                "isolated",
                "rotated",
                "before-switch",
                "switched",
            )
            srv = call("live host", HOST, leaf("issue-host", server, request))
        else:
            call("outer decrypt ACL", ADMIN, "outer-acl")
            call("same hardware wrapped restore", ADMIN, "restore-check")
            if interlocked and os.environ.get("IOS13_LIMIT_FIXTURE") == "1":
                quota_cases(config, call, leaf, grant, client, unit_digest, run, pair)
                call("retire", ADMIN, "retire")
                return
            msg = leaf("issue-client", client)
            call("device before proof grant", HOST, msg, False)
            call(
                "Host cannot grant",
                HOST,
                grant(run, pair, unit_challenge, unit_digest),
                False,
            )
            call(
                "validated fixture proof",
                ADMIN,
                grant(run, pair, unit_challenge, unit_digest),
            )
            for label, overrides in [
                ("wrong generation", {"generation": str(uuid4())}),
                ("wrong pairing", {"pairing": str(uuid4())}),
                ("wrong challenge", {"challenge": str(uuid4())}),
                ("wrong proof digest", {"payload": "0" * 64}),
                ("digest out of bounds", {"payload": "0" * 65}),
            ]:
                call(label, HOST, leaf("issue-client", client, **overrides), False)
            call("arbitrary unstructured TBS", HOST, "unstructured-test-bytes", False)
            call("oversized field", HOST, "x" * 8193, False)
            der = call("active client", HOST, msg)
            assert der == call("response loss retry", HOST, msg)
            call("requestKey conflict", HOST, leaf("issue-host", server), False)
            srv = call("issue host", HOST, leaf("issue-host", server, str(uuid4())))
            last_host = leaf("issue-host", server, str(uuid4()))
            allowed = call("host budget second serial", HOST, last_host)
            call(
                "host budget exceeded",
                HOST,
                leaf("issue-host", server, str(uuid4())),
                False,
            )
            assert call("budget full exact retry", HOST, last_host) == allowed
            for data, use, key in [
                (der, x509.ExtendedKeyUsageOID.CLIENT_AUTH, client),
                (srv, x509.ExtendedKeyUsageOID.SERVER_AUTH, server),
            ]:
                c = x509.load_der_x509_certificate(data)
                c.verify_directly_issued_by(root)
                assert c.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                ) == base64.b64decode(key)
                ex = c.extensions
                assert not ex.get_extension_for_class(x509.BasicConstraints).value.ca
                ku = ex.get_extension_for_class(x509.KeyUsage).value
                assert ku.digital_signature and not ku.key_cert_sign and not ku.crl_sign
                assert list(
                    ex.get_extension_for_class(x509.ExtendedKeyUsage).value
                ) == [use]
                oids = {
                    x509.ExtensionOID.BASIC_CONSTRAINTS,
                    x509.ExtensionOID.KEY_USAGE,
                    x509.ExtensionOID.EXTENDED_KEY_USAGE,
                }
                if use == x509.ExtendedKeyUsageOID.SERVER_AUTH:
                    oids.add(x509.ExtensionOID.SUBJECT_ALTERNATIVE_NAME)
                    fp = hashlib.sha256(
                        root.public_key().public_bytes(
                            serialization.Encoding.DER,
                            serialization.PublicFormat.SubjectPublicKeyInfo,
                        )
                    ).hexdigest()
                    assert list(
                        ex.get_extension_for_class(x509.SubjectAlternativeName).value
                    ) == [x509.DNSName("c2-" + fp[:24] + ".local")]
                assert {ext.oid for ext in ex} == oids and (
                    c.not_valid_after_utc - c.not_valid_before_utc
                ).total_seconds() == 3660
            for field in (
                "CA=true",
                "keyCertSign",
                "cRLSign",
                "anyEKU",
                "SAN",
                "unknownOID",
                "duplicateExtension",
                "validity",
                "pid",
                "principal",
                "path",
                "issuer",
                "TBS",
            ):
                call(field, HOST, msg + "\n" + field, False)
            call("role separation", HOST, "retire", False)
            call("wrong SPKI", HOST, leaf("issue-host", client), False)
            call("wrong identifier", HOST + ".other", msg, False)
            call("ad hoc", HOST, msg, False, cert="-")
            call("exit before request", HOST, msg, False, orphan=True)
            call("absent keychain", HOST, msg, False, empty=True)
            assert subprocess.run(
                [signer], stdin=subprocess.DEVNULL, capture_output=True, timeout=4
            ).returncode
            req = f'=anchor apple generic and identifier "{HOST}" and certificate leaf[subject.OU] = "XXXXXXXXXX"'
            assert subprocess.run(
                ["codesign", "--verify", "-R", req, out / "caller-5"],
                capture_output=True,
            ).returncode
            dropped = str(uuid4())
            lose = call(
                "dropped response",
                HOST,
                leaf("issue-client", client, dropped),
                build_only=True,
                drop=True,
            )
            assert subprocess.check_output([lose]) == b""
            recovered = call(
                "retrieve committed lost response",
                HOST,
                leaf("issue-client", client, dropped),
            )
            with sqlite3.connect(config["ledger"]) as db:
                assert db.execute(
                    "SELECT cert FROM issued WHERE key=?", (dropped,)
                ).fetchone() == (base64.b64encode(recovered).decode(),)
            if interlocked:
                race = call(
                    "in-transaction issuer",
                    HOST,
                    leaf("issue-client", client, config["raceKey"]),
                    build_only=True,
                )
                revoke = call(
                    "in-transaction revoker", ADMIN, "revoke", build_only=True
                )
                with subprocess.Popen([race], stdout=subprocess.PIPE) as pending:
                    end = time.monotonic() + 3
                    while not (out / "signed-in-transaction").exists():
                        if time.monotonic() >= end:
                            raise TimeoutError("hardware signing checkpoint")
                        time.sleep(0.005)
                    with subprocess.Popen([revoke], stdout=subprocess.PIPE) as revoking:
                        time.sleep(0.1)
                        assert revoking.poll() is None
                        (out / "release").touch()
                        assert (
                            pending.communicate(timeout=3)[0]
                            and pending.returncode == 0
                        )
                        assert (
                            revoking.communicate(timeout=3)[0] == b"ok"
                            and revoking.returncode == 0
                        )
                call(
                    "revoke overlapping sign: retry denied",
                    HOST,
                    leaf("issue-client", client, config["raceKey"]),
                    False,
                )
                with sqlite3.connect(config["ledger"]) as db:
                    db.execute("UPDATE policy SET state='active'")
            # Signer transaction must roll back even after hardware produced the signature.
            with sqlite3.connect(config["ledger"]) as db:
                db.execute(
                    "CREATE TRIGGER abort_issue BEFORE INSERT ON issued BEGIN SELECT RAISE(ABORT,'fixture'); END"
                )
            fresh = str(uuid4())
            call("transaction abort", HOST, leaf("issue-client", client, fresh), False)
            with sqlite3.connect(config["ledger"]) as db:
                assert not db.execute(
                    "SELECT 1 FROM issued WHERE key=?", (fresh,)
                ).fetchone()
                db.execute("DROP TRIGGER abort_issue")
            with sqlite3.connect(config["ledger"]) as db:
                rows = db.execute("SELECT * FROM audit").fetchall()
                assert 0 < len(rows) <= 256 and all(len(str(row)) < 512 for row in rows)
                assert any(
                    r[3:6] == (HOST, "denied", "issue-transaction") for r in rows
                )
                assert any(r[3] == "unverified" and r[4] == "denied" for r in rows)
                assert not any(
                    v in repr(rows)
                    for v in (client, server, unit_digest, unit_challenge, passwd)
                )
                db.execute(
                    "CREATE TRIGGER audit_fault BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'fixture'); END"
                )
            attempted = str(uuid4())
            call(
                "audit storage fault",
                HOST,
                leaf("issue-client", client, attempted),
                False,
            )
            with sqlite3.connect(config["ledger"]) as db:
                assert not db.execute(
                    "SELECT 1 FROM issued WHERE key=?", (attempted,)
                ).fetchall()
                db.execute("DROP TRIGGER audit_fault")
            for state in ("expire", "quarantine", "revoke"):
                # Reset only this synthetic policy so each gate is independently exercised.
                with sqlite3.connect(config["ledger"]) as db:
                    db.execute("UPDATE policy SET state='active',until=unixepoch()+90")
                call(state, ADMIN, state)
                call(state + " retry", HOST, msg, False)
            with sqlite3.connect(config["ledger"]) as db:
                db.execute("UPDATE policy SET state='active',until=unixepoch()+90")
            replacement = str(uuid4())
            call(
                "replace proof grant", ADMIN, grant(run, pair, replacement, unit_digest)
            )
            call("replaced grant cached request", HOST, msg, False)
            call(
                "cannot reactivate old challenge",
                ADMIN,
                grant(run, pair, unit_challenge, unit_digest),
                False,
            )
        # Prepare sealed management-only callers before recovery crash workers run.
        call("attest", ADMIN, "attest")
        os.link(out / f"caller-{seq}", out / "attest-caller")
        # Compile a rollover caller without executing it until the trusted maintenance phase.
        (out / "case.h").write_text(
            f'#define SIGNER {json.dumps(str(signer))}\n#define REQUEST "rotate"\n#define ORPHAN 0\n#define DROP 0'
        )
        cmd(
            "clang",
            "-I",
            out,
            SOURCE / "caller.c",
            out / "peer.o",
            "-framework",
            "Foundation",
            "-framework",
            "Security",
            "-lbsm",
            "-o",
            out / "rotate-caller",
        )
        sign(out / "rotate-caller", ADMIN)
        cmd(
            "swiftc",
            "-D",
            "C2_FIXTURE_CONTROLS",
            SOURCE.parent / "apple/Approval.swift",
            "-o",
            out / "approval",
        )
        sign(out / "approval", "org.uaetheria.spike-c2.approval.fixture")
        with sqlite3.connect(config["ledger"]) as db:
            db.execute("UPDATE policy SET state='active',until=unixepoch()+300")
        cmd(
            "swiftc",
            "-D",
            "C2_FIXTURE_CONTROLS",
            SOURCE / "RecoveryApproval.swift",
            "-o",
            out / "recover-approval",
        )
        sign(out / "recover-approval", "org.uaetheria.spike-c2.recovery.fixture")
        from integration import integrate

        if point:
            from functools import partial
            from interruption import interrupt

            integrate = partial(interrupt, point=point)
        integrate(
            out,
            root,
            srv,
            keys,
            lambda action: call(action, ADMIN, action),
            lambda challenge, payload: issue_verified(run, pair, challenge, payload),
            TEAM,
            pair,
            config["nextPairing"],
            private / "state",
            lambda op, challenge=None, payload=None: (
                issue_verified(
                    config["nextGeneration"], config["nextPairing"], challenge, payload
                )
                if op == "issue-client"
                else call(
                    "new generation host",
                    HOST,
                    leaf(
                        op,
                        server,
                        str(uuid4()),
                        config["nextGeneration"],
                        config["nextPairing"],
                    ),
                )
            ),
        )
        if point:
            old_host = leaf("issue-host", server, request)
            call("interrupted signer retrieval", HOST, old_host, False)
            call(
                "interrupted signer issuance",
                HOST,
                leaf("issue-host", server, str(uuid4())),
                False,
            )
            call("retire", ADMIN, "retire")
            return
        call("retired generation and grant", HOST, msg, False)
        generation, pairing = config["nextGeneration"], config["nextPairing"]
        cached = leaf("issue-host", server, str(uuid4()), generation, pairing)
        cert = call("live host new", HOST, cached)
        assert cert == call("live host retry", HOST, cached)
        ch = str(uuid4())
        call("liveness proof", ADMIN, grant(generation, pairing, ch, unit_digest))

        def count():
            with sqlite3.connect(config["ledger"]) as db:
                return db.execute("SELECT count(*) FROM issued").fetchone()[0]

        before = count()

        def offline(label):
            fresh = leaf(
                "issue-client",
                client,
                str(uuid4()),
                generation,
                pairing,
                ch,
                unit_digest,
            )
            call(label + " new", HOST, fresh, False)
            call(label + " cached", HOST, cached, False)
            assert count() == before

        cmd(
            python,
            "-S",
            "-E",
            "-B",
            "-m",
            "aetheria_m0",
            "--state",
            private / "state",
            "stop",
            cwd=runtime,
            stdout=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 5
        while (private / "state/host.sock").exists():
            if time.monotonic() > deadline:
                raise TimeoutError("Host shutdown")
            time.sleep(0.025)
        offline("dead Host")
        owner.stdin.close()
        owner.wait(timeout=12)
        offline("dead supervisor")
        owner = start_owner()
        offline("replacement supervisor")
        call("retire", ADMIN, "retire")
        call("retired wrapper missing", ADMIN, "restore-check", False)
    finally:
        if owner is not None and owner.poll() is None:
            owner.stdin.close()
            owner.wait(timeout=12)
        cmd("security", "delete-keychain", keychain)
        assert (
            subprocess.check_output(["security", "list-keychains", "-d", "user"])
            == original
        )
    print("exact keychain removed and search list verified")


def quota_cases(config, call, leaf, grant, client, payload, generation, pairing):
    challenge = str(uuid4())
    call("quota proof", ADMIN, grant(generation, pairing, challenge, payload))

    def message():
        return leaf(
            "issue-client",
            client,
            str(uuid4()),
            generation,
            pairing,
            challenge,
            payload,
        )

    for _ in range(5):
        call("device within window", HOST, message())
    requests = [message(), message()]
    binaries = [call("boundary", HOST, m, build_only=True) for m in requests]
    workers = [subprocess.Popen([b], stdout=subprocess.PIPE) for b in binaries]
    replies = [p.communicate(timeout=8)[0] for p in workers]
    assert sorted(p.returncode == 0 for p in workers) == [False, True]
    index = next(i for i, reply in enumerate(replies) if reply)
    assert call("sixth serial exact retry", HOST, requests[index]) == replies[index]
    call("seventh serial", HOST, message(), False)
    # Only this explicitly interlocked fixture ages its own rows.
    with sqlite3.connect(config["ledger"]) as db:
        db.execute("UPDATE issued SET issued_at=issued_at-65")
    for _ in range(6):
        last = message()
        reply = call("through twelfth serial", HOST, last)
    with sqlite3.connect(config["ledger"]) as db:
        assert db.execute("SELECT count(*) FROM issued").fetchone() == (12,)
        db.execute("UPDATE issued SET issued_at=issued_at-65")
    call("thirteenth serial", HOST, message(), False)
    assert call("cumulative exact retry", HOST, last) == reply
    new = str(uuid4())
    call("changed payload grant", ADMIN, grant(generation, pairing, new, "a" * 64))
    call(
        "same key different validated payload",
        HOST,
        leaf(
            "issue-client",
            client,
            last.split("\n")[1],
            generation,
            pairing,
            new,
            "a" * 64,
        ),
        False,
    )

    for count in range(1, 13):
        if count > 1 and count % 2 == 1:
            with sqlite3.connect(config["ledger"]) as db:
                db.execute(
                    "UPDATE issued SET issued_at=issued_at-65 WHERE operation='issue-host'"
                )
        host_request = leaf(
            "issue-host", config["hostSPKI"], str(uuid4()), generation, pairing
        )
        host_cert = call("host cumulative " + str(count), HOST, host_request)
    with sqlite3.connect(config["ledger"]) as db:
        db.execute(
            "UPDATE issued SET issued_at=issued_at-65 WHERE operation='issue-host'"
        )
    call(
        "host thirteenth serial",
        HOST,
        leaf("issue-host", config["hostSPKI"], str(uuid4()), generation, pairing),
        False,
    )
    assert call("host twelfth cached", HOST, host_request) == host_cert


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("identity")
    parser.add_argument("--interlocked", action="store_true")
    args = parser.parse_args()
    test(args.output.resolve(), args.identity, args.interlocked)

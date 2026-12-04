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


def test(out, identity, phone=None):
    with tempfile.TemporaryDirectory(prefix="c2-supervised-", dir="/tmp") as tmp:
        exercise(out, identity, Path(tmp), phone)


def exercise(out, identity, private, phone):
    if not os.environ.get("C2_TEST_KEYCHAIN"):
        raise SystemExit(
            "set C2_TEST_KEYCHAIN to the new synthetic.keychain-db in the new run directory"
        )
    keychain = Path(os.environ["C2_TEST_KEYCHAIN"])
    if keychain != out / "synthetic.keychain-db" or keychain.exists():
        raise ValueError("expected a new dedicated synthetic Keychain")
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
    if phone:
        key = serialization.load_der_public_key(
            base64.b64decode(phone["spki"], validate=True)
        )
        if (
            not isinstance(key, ec.EllipticCurvePublicKey)
            or not isinstance(key.curve, ec.SECP256R1)
            or hashlib.sha256(base64.b64decode(phone["spki"])).hexdigest()
            != phone["fp"]
        ):
            raise ValueError("phone SPKI mismatch")
        client = phone["spki"]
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
        "-D",
        "CLOSURE_TEST_INTERLOCK",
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

    def leaf(operation, key, ref=request):
        return "\n".join([operation, ref, run, pair, key, "1"])

    passwd = secrets.token_hex(24)
    original = subprocess.check_output(["security", "list-keychains", "-d", "user"])
    cmd("security", "create-keychain", "-p", passwd, keychain)
    try:
        owner = subprocess.Popen([guardian], stdin=subprocess.PIPE)

        def stop_owner():
            owner.stdin.close()
            owner.wait(timeout=12)

        end = time.monotonic() + 10
        while not (private / "state/host.sock").exists():
            if owner.poll() is not None or time.monotonic() >= end:
                raise RuntimeError("supervised Host did not start")
            time.sleep(0.03)
        root = x509.load_der_x509_certificate(call("bootstrap", ADMIN, "bootstrap"))
        root.verify_directly_issued_by(root)
        if phone:
            from attended import ceremony

            host = x509.load_der_x509_certificate(
                call("host leaf", HOST, leaf("issue-host", server, str(uuid4())))
            )
            try:
                ceremony(
                    out,
                    phone,
                    root,
                    host,
                    keys[1],
                    lambda: call("phone leaf", HOST, leaf("issue-client", client)),
                    lambda op: call(op, ADMIN, op),
                    pair,
                    private / "state",
                )
            finally:
                call("retire", ADMIN, "retire")
            return
        call("outer decrypt ACL", ADMIN, "outer-acl")
        call("same hardware wrapped restore", ADMIN, "restore-check")
        msg = leaf("issue-client", client)
        der = call("active client", HOST, msg)
        assert der == call("response loss retry", HOST, msg)
        call("requestKey conflict", HOST, leaf("issue-host", server), False)
        srv = call("issue host", HOST, leaf("issue-host", server, str(uuid4())))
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
            assert list(ex.get_extension_for_class(x509.ExtendedKeyUsage).value) == [
                use
            ]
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
            ["codesign", "--verify", "-R", req, out / "caller-5"], capture_output=True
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
        race = call(
            "in-transaction issuer",
            HOST,
            leaf("issue-client", client, config["raceKey"]),
            build_only=True,
        )
        revoke = call("in-transaction revoker", ADMIN, "revoke", build_only=True)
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
                assert pending.communicate(timeout=3)[0] and pending.returncode == 0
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
        for state in ("expire", "quarantine", "revoke"):
            # Reset only this synthetic policy so each gate is independently exercised.
            with sqlite3.connect(config["ledger"]) as db:
                db.execute("UPDATE policy SET state='active',until=unixepoch()+90")
            call(state, ADMIN, state)
            call(state + " retry", HOST, msg, False)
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
        cmd(
            "swiftc",
            "-D",
            "C2_FIXTURE_CONTROLS",
            SOURCE / "RecoveryApproval.swift",
            "-o",
            out / "recover-approval",
        )
        sign(out / "recover-approval", "org.uaetheria.spike-c2.recovery.fixture")
        with sqlite3.connect(config["ledger"]) as db:
            db.execute("UPDATE policy SET state='active',until=unixepoch()+300")
        from integration import integrate

        integrate(
            out,
            root,
            der,
            srv,
            keys,
            lambda action: call(action, ADMIN, action),
            lambda: call("redeem sealed client", HOST, msg),
            TEAM,
            pair,
            config["nextPairing"],
            private / "state",
            lambda op: call(
                "new generation " + op,
                HOST,
                "\n".join(
                    [
                        op,
                        str(uuid4()),
                        config["nextGeneration"],
                        config["nextPairing"],
                        server if op == "issue-host" else client,
                        "1",
                    ]
                ),
            ),
        )
        # Stop the exact Python Host under the still-live signed supervisor. Its signer grant must close.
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
        end = time.monotonic() + 5
        while (private / "state/host.sock").exists():
            if time.monotonic() >= end:
                raise TimeoutError("Host shutdown")
            time.sleep(0.025)
        call(
            "actual Host exit",
            HOST,
            "\n".join(
                [
                    "issue-client",
                    str(uuid4()),
                    config["nextGeneration"],
                    config["nextPairing"],
                    client,
                    "1",
                ]
            ),
            False,
        )
        call("retire", ADMIN, "retire")
        call("retired wrapper missing", ADMIN, "restore-check", False)
    finally:
        if owner.poll() is None:
            stop_owner()
        cmd("security", "delete-keychain", keychain)
        assert (
            subprocess.check_output(["security", "list-keychains", "-d", "user"])
            == original
        )
    print("exact keychain removed and search list verified")


if __name__ == "__main__":
    test(
        Path(sys.argv[1]).resolve(),
        sys.argv[2],
        json.loads(Path(sys.argv[3]).read_bytes()) if len(sys.argv) > 3 else None,
    )

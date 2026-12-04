"""Run the service as a disposable process; signed callers stay under the owning supervisor."""

import json
import multiprocessing
import os
import signal
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from integration import integrate


def service(
    channel, out, public, server, private, team, pairing, next_pairing, state, point
):
    def request(op, *args):
        channel.send((op, args))
        return channel.recv()

    keys = [serialization.load_der_private_key(k, None) for k in private]
    integrate(
        out,
        x509.load_der_x509_certificate(public),
        server,
        keys,
        lambda *a: request("admin", *a),
        lambda *a: request("issue", *a),
        team,
        pairing,
        next_pairing,
        state,
        lambda *a: request("fresh", *a),
        point,
    )
    raise AssertionError("checkpoint not reached")


def interrupt(
    out,
    root,
    server,
    keys,
    admin,
    issue,
    team,
    pairing,
    next_pairing,
    state,
    fresh,
    point,
):
    handlers = dict(admin=admin, issue=issue, fresh=fresh)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    private = [
        k.private_bytes(
            serialization.Encoding.DER,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        for k in keys
    ]
    proc = ctx.Process(
        target=service,
        args=(
            child,
            out,
            root.public_bytes(serialization.Encoding.DER),
            server,
            private,
            team,
            pairing,
            next_pairing,
            state,
            point,
        ),
    )
    # Keep even the killed worker's temporary material within the owned, disposable directory.
    with tempfile.TemporaryDirectory(dir=out) as work:
        prev = os.environ.get("TMPDIR")
        os.environ["TMPDIR"] = work
        try:
            proc.start()
        finally:
            if prev is None:
                del os.environ["TMPDIR"]
            else:
                os.environ["TMPDIR"] = prev
        child.close()
        try:
            while parent.poll(40):
                try:
                    action, args = parent.recv()
                except EOFError:
                    break
                parent.send(handlers[action](*args))
            proc.join(3)
            assert proc.exitcode == -signal.SIGKILL, proc.exitcode
            proof = out / "cold-private.json"
            evidence = json.loads(proof.read_bytes())
            assert evidence["point"] == point and evidence["worker"] == proc.pid
            with socket.socket() as sock:
                assert sock.connect_ex(tuple(evidence["endpoint"])) != 0
            subprocess.run(
                [
                    sys.executable,
                    Path(__file__).with_name("cold_probe.py"),
                    out,
                    evidence["host"],
                    point,
                ],
                input=json.dumps(evidence["credentials"]),
                text=True,
                check=True,
                timeout=15,
            )
            print(
                point,
                "real active service exited; listener closed, registration released",
                flush=True,
            )
        finally:
            if proc.is_alive():
                proc.kill()
            proc.join()
            parent.close()
            (out / "cold-private.json").unlink(missing_ok=True)
            chain = out / "c3-anchor.keychain-db"
            if chain.exists():
                subprocess.run(["security", "delete-keychain", chain], check=True)

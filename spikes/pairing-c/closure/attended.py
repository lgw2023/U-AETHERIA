"""One private-interface device ceremony with a fixed hardware peer, manual Mac approval and no business routes."""

import asyncio
import base64
import hashlib
import json
import socketserver
import ssl
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from authority import Authority, DENIED
from pki import PEM, DER, public_id
from gateway import Handler, listening
from mac_approval import signed_review
from aetheria_m0.__main__ import request
from privacy_fixture import Registration, local_endpoint, project
from device_build import build, BUNDLE


def ceremony(
    out, settings, root, host_cert, server_key, sign_client, admin, pairing, supervised
):
    family, addr, index = local_endpoint(settings["interface"])
    expected = settings["fp"]
    registration_name = str(uuid4())
    end = time.monotonic() + 600
    pending, checked = threading.Event(), threading.Event()

    class Issuer:
        def issue(self, installation, key, *, client):
            if not client or public_id(key) != expected:
                raise ValueError("wrong installation")
            return x509.load_der_x509_certificate(sign_client())

    a = Authority(
        out / "phone-auth.sqlite",
        public_id(root.public_key()),
        Issuer(),
        reserved_pairing=pairing,
    )
    challenge = a.issue()

    class Probe:
        def rpc(self, route, body, peer):
            if time.monotonic() >= end:
                return DENIED
            if route == "challenge" and not body and not peer:
                return challenge
            if route not in ("redeem", "bootstrap", "status", "refresh", "check"):
                return DENIED
            reply = a.rpc(route, body, peer)
            if peer and route == "bootstrap" and reply == DENIED:
                pending.set()
            if peer and route == "check" and reply == {"result": "pairing.status"}:
                checked.set()
            return reply

    with tempfile.TemporaryDirectory() as tmp, ExitStack() as lease:
        tmp = Path(tmp)
        (tmp / "leaf").write_bytes(host_cert.public_bytes(PEM))
        (tmp / "private").write_bytes(
            server_key.private_bytes(
                PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_3
        tls.num_tickets = 0
        tls.verify_mode = ssl.CERT_OPTIONAL
        tls.load_cert_chain(tmp / "leaf", tmp / "private")
        tls.load_verify_locations(cadata=root.public_bytes(PEM).decode())

        class Server(socketserver.TCPServer):
            address_family = family

        server = Server(addr, Handler)
        server.authority, server.tls = Probe(), tls
        endpoint = lease.enter_context(listening(server))
        reg = Registration(index, "IOS13-" + registration_name, endpoint[1])
        lease.callback(reg.close)
        dns = host_cert.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value.get_values_for_type(x509.DNSName)[0]
        inputs = dict(
            run=registration_name,
            expires=time.time() + max(0, end - time.monotonic()),
            anchor=base64.b64encode(root.public_bytes(DER)).decode(),
            candidates=[dict(name="valid", port=endpoint[1], dns=dns, expected=True)],
        )
        path = project(out / "project", inputs)
        app = build(out / "device", settings["device"], path)
        device = settings["device"]

        def dev(*args):
            subprocess.run(
                ["xcrun", "devicectl", "device", *args], check=True, timeout=30
            )

        dev("install", "app", "-d", device, app)
        dev(
            "process",
            "launch",
            "--terminate-existing",
            "-d",
            device,
            "--",
            BUNDLE,
            "-fixture",
            "integrated",
        )
        print("waiting for authenticated pending denial", flush=True)
        if not pending.wait(25):
            raise TimeoutError("pending device")

        async def approve():
            row = await request(supervised, "status")

            def generation(r):
                return (r["host_pid"], r["core_pid"], r["core_restarts"])

            before = generation(row)
            host = SimpleNamespace(
                proc=SimpleNamespace(pid=before[1], returncode=None),
                stopping=asyncio.Event(),
            )
            print("manual approval on Mac", expected, flush=True)

            async def current():
                return generation(await request(supervised, "status")) == before

            verdict = await signed_review(
                host,
                a,
                challenge["id"],
                settings["approval"],
                "962554J6D3",
                generation_live=current,
            )
            if verdict != {"result": "approved"}:
                raise ValueError("manual approval not received")

        asyncio.run(approve())
        if not checked.wait(15):
            raise TimeoutError("mTLS rotation")
        admin("revoke")
        a.revoke(challenge["id"])
        for name in ("session-complete", "session-clean"):
            dest = out / (name + ".json")
            for _ in range(15):
                r = subprocess.run(
                    [
                        "xcrun",
                        "devicectl",
                        "device",
                        "copy",
                        "from",
                        "-d",
                        device,
                        "--domain-type",
                        "appDataContainer",
                        "--domain-identifier",
                        BUNDLE,
                        "--source",
                        "Documents/" + name + ".json",
                        "--destination",
                        dest,
                    ],
                    capture_output=True,
                    timeout=10,
                )
                if (
                    r.returncode == 0
                    and json.loads(dest.read_bytes()).get("run") == registration_name
                ):
                    break
                time.sleep(0.3)
            else:
                raise TimeoutError(name)
        clean = json.loads((out / "session-clean.json").read_bytes())
        proof = json.loads((out / "session-complete.json").read_bytes())
        assert (
            clean["readCode"] == -25300
            and clean["deleteCode"] == 0
            and proof["spkiSHA256"] == expected
            and all(proof[k] for k in ("pendingDenied", "rotated", "revoked"))
        )
        print(
            "device and signed manual approval: one SE root",
            hashlib.sha256(root.public_bytes(DER)).hexdigest(),
            "device SPKI",
            expected,
            "run",
            registration_name,
            flush=True,
        )

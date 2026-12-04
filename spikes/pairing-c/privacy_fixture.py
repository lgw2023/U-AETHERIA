"""One attended iPhone privacy window. TLS and device possession proof, one interface, no domain routes."""

import ctypes
import select
import argparse
import base64
import hashlib
import ipaddress
import json
import plistlib
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
from pathlib import Path

from apple_checks import SOURCE
from authority import secret, uid
from gateway import read_frame, write_frame
from pki import public_id, verified_installation
from pki import DER, PEM, Issuer, new_key
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization


def project(folder, inputs):
    # Synchronized folder contains only the probe Swift sources and public test inputs.
    src = folder / "Phone"
    src.mkdir(parents=True)
    for file in (
        "Probe.swift",
        "Phone.swift",
        "BoundInstallation.swift",
        "Transport.swift",
        "PhoneSession.swift",
    ):
        shutil.copy(SOURCE / file, src / file)
    (src / "inputs.json").write_text(json.dumps(inputs))
    directory = folder / "Privacy.xcodeproj"
    directory.mkdir()
    objects = {}

    def obj(kind, **fields):
        identifier = f"{len(objects) + 1:024X}"
        objects[identifier] = dict(isa=kind, **fields)
        return identifier

    def configs(settings):
        entries = [
            obj("XCBuildConfiguration", name=n, buildSettings=settings)
            for n in ("Debug", "Release")
        ]
        return obj(
            "XCConfigurationList",
            buildConfigurations=entries,
            defaultConfigurationName="Debug",
            defaultConfigurationIsVisible="0",
        )

    sources = obj(
        "PBXFileSystemSynchronizedRootGroup", path="Phone", sourceTree="<group>"
    )
    product = obj(
        "PBXFileReference",
        explicitFileType="wrapper.application",
        path="Privacy.app",
        sourceTree="BUILT_PRODUCTS_DIR",
    )
    products = obj(
        "PBXGroup", children=[product], name="Products", sourceTree="<group>"
    )
    group = obj("PBXGroup", children=[sources, products], sourceTree="<group>")
    phases = [
        obj(
            k,
            files=[],
            buildActionMask="2147483647",
            runOnlyForDeploymentPostprocessing="0",
        )
        for k in (
            "PBXSourcesBuildPhase",
            "PBXFrameworksBuildPhase",
            "PBXResourcesBuildPhase",
        )
    ]
    settings = dict(
        PRODUCT_BUNDLE_IDENTIFIER="org.uaetheria.spike-c.privacy",
        PRODUCT_NAME="Privacy",
        INFOPLIST_FILE="Info.plist",
        CODE_SIGN_STYLE="Automatic",
        SWIFT_VERSION="5.0",
        IPHONEOS_DEPLOYMENT_TARGET="17.0",
        TARGETED_DEVICE_FAMILY="1",
        SDKROOT="iphoneos",
    )
    target = obj(
        "PBXNativeTarget",
        name="Privacy",
        productName="Privacy",
        productReference=product,
        productType="com.apple.product-type.application",
        buildConfigurationList=configs(settings),
        buildPhases=phases,
        buildRules=[],
        dependencies=[],
        fileSystemSynchronizedGroups=[sources],
    )
    root = obj(
        "PBXProject",
        buildConfigurationList=configs({}),
        compatibilityVersion="Xcode 15.0",
        developmentRegion="en",
        knownRegions=["en", "Base"],
        mainGroup=group,
        projectDirPath="",
        projectRoot="",
        targets=[target],
        productRefGroup=products,
    )
    (directory / "project.pbxproj").write_bytes(
        plistlib.dumps(
            dict(
                archiveVersion="1",
                objectVersion="77",
                classes={},
                objects=objects,
                rootObject=root,
            )
        )
    )
    info = dict(
        CFBundleExecutable="$(EXECUTABLE_NAME)",
        CFBundleIdentifier="$(PRODUCT_BUNDLE_IDENTIFIER)",
        CFBundleName="Pairing Privacy Probe",
        CFBundlePackageType="APPL",
        CFBundleShortVersionString="1",
        CFBundleVersion="1",
        UILaunchScreen={},
        NSLocalNetworkUsageDescription="查找同一局域网中用于测试的 Mac。",
        NSBonjourServices=["_uae-spike._tcp"],
    )
    (folder / "Info.plist").write_bytes(plistlib.dumps(info))
    return directory


class PrivacyProof:
    """One foreground probe; challenges are short-lived and consumed once."""

    def __init__(self, host):
        self.host = host
        self.pending = None

    def respond(self, request):
        if request == {"route": "challenge", "body": {}}:
            challenge = dict(
                host=self.host, id=uid(), nonce=secret(), cap="privacy.probe"
            )
            self.pending = (time.monotonic() + 60, challenge)
            return challenge
        pending, self.pending = self.pending, None
        if request["route"] != "prove" or not pending or time.monotonic() >= pending[0]:
            return {"result": "denied"}
        proof = request["body"]
        if not isinstance(proof, dict) or set(proof) != {
            "signature",
            "public",
            "statement",
        }:
            return {"result": "denied"}
        _, key, _ = verified_installation({**proof, **pending[1]})
        return {"result": "verified", "fingerprint": public_id(key)}


class Registration:
    def __init__(self, index, name, port):
        self.api = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        self.ref = ctypes.c_void_p()
        # The service exists only while this process owns the DNSServiceRef. Even a hard exit closes its fd.
        status = self.api.DNSServiceRegister(
            ctypes.byref(self.ref),
            ctypes.c_uint32(0),
            ctypes.c_uint32(index),
            name.encode(),
            b"_uae-spike._tcp",
            b"local.",
            None,
            ctypes.c_uint16(socket.htons(port)),
            0,
            None,
            None,
            None,
        )
        if status:
            raise OSError(status, "DNSServiceRegister")
        self.fd = self.api.DNSServiceRefSockFD(self.ref)

    def check(self):
        if self.fd < 0 or (
            select.select([self.fd], [], [], 0)[0]
            and self.api.DNSServiceProcessResult(self.ref)
        ):
            raise RuntimeError("Bonjour registration stopped")

    def close(self):
        self.api.DNSServiceRefDeallocate(self.ref)
        self.ref = None


def run(interface, folder, seconds, *, helper=None, simulated_decision=None, context=None, prepared=None):
    if simulated_decision and (interface != "lo0" or not helper):
        raise ValueError("automated decisions require a Simulator loopback fixture")
    if helper and context is None:
        import asyncio
        from mac_approval import managed_host

        async def supervised():
            async with managed_host() as host:
                await asyncio.to_thread(run, interface, folder, seconds, helper=helper,
                                        simulated_decision=simulated_decision,
                                        context=(asyncio.get_running_loop(), host), prepared=prepared)
        return asyncio.run(supervised())
    if helper:
        from c3.phone_host import PhoneHost
    if folder.exists() or not 1 <= seconds <= 600:
        raise ValueError("supply a new output directory and a 1–600 second window")
    if interface == "lo0":
        address = "127.0.0.1"
        scope = ["-lo"]
    else:
        if not re.fullmatch(r"en[0-9]+", interface):
            raise ValueError("select the local Wi-Fi/Ethernet interface")
        address = subprocess.check_output(
            ["ipconfig", "getifaddr", interface], text=True
        ).strip()
        local = ipaddress.ip_address(address)
        if not any(
            local in ipaddress.ip_network(net)
            for net in (
                "10.0.0.0/8",
                "172.16.0.0/12",
                "192.168.0.0/16",
                "169.254.0.0/16",
            )
        ):
            raise ValueError("select an interface with a private IPv4 address")
        scope = ["-i", interface]
    ca, ident, expires = prepared or (Issuer(), uid(), time.time() + seconds)
    if expires <= time.time():
        raise ValueError("test window ended before startup")
    key = new_key()
    dns = ident + ".local"
    with tempfile.TemporaryDirectory() as temp, socket.socket() as listener:
        leaf, private = Path(temp) / "leaf", Path(temp) / "key"
        leaf.write_bytes(
            ca.issue("fixture", key.public_key(), dns=dns).public_bytes(PEM)
        )
        private.write_bytes(
            key.private_bytes(
                PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_3
        tls.load_cert_chain(leaf, private)
        if helper:
            tls.load_verify_locations(cadata=ca.cert.public_bytes(PEM).decode())
            tls.verify_mode = ssl.CERT_OPTIONAL
        listener.bind((address, 0))
        listener.listen(4)
        listener.settimeout(0.25)
        _, port = listener.getsockname()
        public = dict(
            expires=expires,
            run=ident,
            anchor=base64.b64encode(ca.cert.public_bytes(DER)).decode(),
            candidates=[dict(name="valid", port=port, dns=dns, expected=True)],
        )
        if helper:
            public["session"] = True
        path = project(folder, public)
        print(
            "Foreground privacy fixture",
            path,
            "interface",
            interface,
            "port",
            port,
            flush=True,
        )
        audit_path = folder / "host-receipts.jsonl"

        def audit(event, **fields):
            # All callers provide only fixed metadata. Never serialize a wire request.
            entry = dict(
                event=event,
                run=ident,
                expectedDNS=dns,
                anchorSHA256=hashlib.sha256(ca.cert.public_bytes(DER)).hexdigest(),
                time=time.time(),
                **fields,
            )
            with audit_path.open("a", encoding="utf-8") as log:
                log.write(json.dumps(entry, sort_keys=True) + "\n")

        audit("open", interface=interface)
        proof = PrivacyProof(ident)
        session = PhoneHost(folder, ident, ca, helper, audit, context, simulated_decision) if helper else None
        if session:
            session.counts("initial")
        registration = subprocess.Popen(
            [
                "dns-sd",
                *scope,
                "-R",
                "IOS13-" + ident,
                "_uae-spike._tcp",
                "local",
                str(port),
            ],
            stdout=subprocess.DEVNULL,
        )
        try:
            end = time.monotonic() + min(seconds, expires-time.time())
            while time.monotonic() < end and not (context and context[1].stopping.is_set()):
                if registration.poll() is not None:
                    raise RuntimeError("Bonjour registration stopped")
                try:
                    sock, _ = listener.accept()
                except TimeoutError:
                    continue
                with sock:
                    sock.settimeout(1)
                    try:
                        with tls.wrap_socket(sock, server_side=True) as stream:
                            request = read_frame(stream)
                            try:
                                if time.monotonic() >= end:
                                    raise TimeoutError()
                                peer = stream.getpeercert(binary_form=True)
                                result = (session.respond(request, ssl.DER_cert_to_PEM_cert(peer) if peer else None)
                                          if session else proof.respond(request))
                                if result.get("result") == "verified":
                                    audit(
                                        "host-independent-verify",
                                        spkiSHA256=result["fingerprint"],
                                    )
                                elif result.get("result") == "denied":
                                    audit("denied", code="challenge_or_shape")
                            except (
                                ValueError,
                                KeyError,
                                TypeError,
                                AttributeError,
                                UnsupportedAlgorithm,
                                RecursionError,
                            ):
                                audit("denied", code="invalid_proof")
                                result = {"result": "denied"}
                            write_frame(stream, result)
                    except (OSError, EOFError, ValueError, RecursionError) as exc:
                        audit(
                            "transport-error",
                            code=getattr(exc, "errno", None),
                            category=type(exc).__name__,
                        )
        except KeyboardInterrupt:
            pass
        finally:
            if registration.poll() is None:
                registration.terminate()
            registration.wait(timeout=3)
            if session:
                session.close()
    audit(
        "cleanup",
        registrationExited=registration.poll() is not None,
        listenerClosed=listener.fileno() == -1,
        temporaryKeysRemoved=not Path(temp).exists(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("interface")
    parser.add_argument("new_output_directory", type=Path)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--approval-helper", type=Path)
    parser.add_argument("--simulated-decision", choices=["approved", "rejected", "cancelled"])
    args = parser.parse_args()
    run(args.interface, args.new_output_directory, args.seconds, helper=args.approval_helper,
        simulated_decision=args.simulated_decision)

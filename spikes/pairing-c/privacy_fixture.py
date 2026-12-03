"""One attended iPhone privacy window. TLS and device possession proof, one interface, no domain routes."""

import argparse
import base64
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
    # Synchronized folder contains only these two Swift sources and public test inputs.
    src = folder / "Phone"
    src.mkdir(parents=True)
    for file in (
        "Probe.swift",
        "Phone.swift",
        "BoundInstallation.swift",
        "Transport.swift",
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


def run(interface, folder, seconds):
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
    ca, key, ident = Issuer(), new_key(), uid()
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
        listener.bind((address, 0))
        listener.listen(4)
        listener.settimeout(0.25)
        _, port = listener.getsockname()
        public = dict(
            run=ident,
            anchor=base64.b64encode(ca.cert.public_bytes(DER)).decode(),
            candidates=[dict(name="valid", port=port, dns=dns, expected=True)],
        )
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
        proof = PrivacyProof(ident)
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
            end = time.monotonic() + seconds
            while time.monotonic() < end:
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
                                result = proof.respond(request)
                            except (
                                ValueError,
                                KeyError,
                                TypeError,
                                AttributeError,
                                UnsupportedAlgorithm,
                                RecursionError,
                            ):
                                result = {"result": "denied"}
                            write_frame(stream, result)
                    except (OSError, EOFError, ValueError, RecursionError):
                        pass
        except KeyboardInterrupt:
            pass
        finally:
            if registration.poll() is None:
                registration.terminate()
            registration.wait(timeout=3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("interface")
    parser.add_argument("new_output_directory", type=Path)
    parser.add_argument("--seconds", type=int, default=600)
    args = parser.parse_args()
    run(args.interface, args.new_output_directory, args.seconds)

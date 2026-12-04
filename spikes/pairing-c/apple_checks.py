"""Exercise Apple frameworks on macOS and a caller-owned disposable iOS simulator."""

import argparse
import base64
import json
import plistlib
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from gateway import Listener, listening
from pki import DER, PEM, Issuer, new_key

SOURCE = Path(__file__).resolve().parent / "apple"
BUNDLE = "org.uaetheria.spike-c.fixture"


def run(*args):
    return subprocess.check_output(
        [str(s) for s in args], text=True, timeout=120
    ).strip()


def compile_for(sdk, target, name, out, *linker):
    run(
        "xcrun",
        "--sdk",
        sdk,
        "swiftc",
        "-sdk",
        run("xcrun", "--sdk", sdk, "--show-sdk-path"),
        "-target",
        target,
        SOURCE / "Probe.swift",
        SOURCE / "BoundInstallation.swift",
        SOURCE / "Transport.swift",
        SOURCE / name,
        *([SOURCE / "AttendedSession.swift"] if name == "Phone.swift" else []),
        "-o",
        out,
        *linker,
    )


def validate(report, candidates):
    assert report["softwareExportAndSign"] and report["newKeyDiffers"], report
    assert report["tokenSave"] == report["tokenRotate"] == report["tokenDelete"] == 0, (
        report
    )
    assert report["tokenReadRotated"] and report["tokenAfterDelete"] == -25300, report
    outcomes = {case["case"]: case["result"] for case in report["tls"]}
    for c in candidates:
        result = outcomes[c["name"]]
        if c["expected"]:
            assert result == "ready", (c["name"], result)
        else:
            assert result.startswith("rejected SecTrust "), (c["name"], result)


def exercise(output, sim):
    output.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
        folder = Path(temp)
        app = folder / "Phone.app"
        app.mkdir()
        mac = folder / "mac"
        compile_for("macosx", "arm64-apple-macos15.7", "Mac.swift", mac)
        entitlements = folder / "simulator-entitlements.plist"
        group = "SPIKELOCAL." + BUNDLE
        entitlements.write_bytes(
            plistlib.dumps(
                {"application-identifier": group, "keychain-access-groups": [group]}
            )
        )
        compile_for(
            "iphonesimulator",
            "arm64-apple-ios17.0-simulator",
            "Phone.swift",
            app / "Probe",
            "-Xlinker",
            "-sectcreate",
            "-Xlinker",
            "__TEXT",
            "-Xlinker",
            "__entitlements",
            "-Xlinker",
            entitlements,
        )
        compile_for(
            "iphoneos", "arm64-apple-ios17.0", "Phone.swift", folder / "device-build"
        )
        ca, unknown = Issuer(), Issuer()
        root = folder / "root.pem"
        root.write_bytes(ca.cert.public_bytes(PEM))
        dns = str(uuid4()) + ".local"
        candidates = []
        for case, issuer, options, expected in [
            ("valid", ca, {}, True),
            ("system-default", ca, {}, False),
            ("renewed-leaf", ca, {}, True),
            ("unknown-root", unknown, {}, False),
            ("wrong-name", ca, {"dns": "other.local"}, False),
            ("expired", ca, {"expired": True}, False),
            ("wrong-eku", ca, {"client": True}, False),
        ]:
            key = new_key()
            cert = issuer.issue("fixture", key.public_key(), **({"dns": dns} | options))
            keypath, certpath = folder / (case + ".key"), folder / (case + ".crt")
            keypath.write_bytes(
                key.private_bytes(
                    PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
                )
            )
            certpath.write_bytes(cert.public_bytes(PEM))
            _, port = stack.enter_context(
                listening(Listener(None, certpath, keypath, root))
            )
            candidates.append(dict(name=case, port=port, dns=dns, expected=expected))
        inputs = json.dumps(
            dict(
                run=str(uuid4()),
                anchor=base64.b64encode(ca.cert.public_bytes(DER)).decode(),
                candidates=candidates,
            )
        )
        (folder / "inputs.json").write_text(inputs)
        (app / "inputs.json").write_text(inputs)
        info = dict(
            CFBundleIdentifier=BUNDLE,
            CFBundleExecutable="Probe",
            CFBundleName="Pairing Spike",
            CFBundleVersion="1",
            CFBundleShortVersionString="1",
            CFBundlePackageType="APPL",
            MinimumOSVersion="17.0",
            UIDeviceFamily=[1],
            LSRequiresIPhoneOS=True,
            UILaunchScreen={},
            NSLocalNetworkUsageDescription="查找同一网络中的验证用 Mac。",
            NSBonjourServices=["_uae-spike._tcp"],
        )
        (app / "Info.plist").write_bytes(plistlib.dumps(info))
        run("codesign", "--force", "--sign", "-", app)
        reports = {}

        def record(name, data):
            reports[name] = data
            (output / (name + ".json")).write_text(
                json.dumps(data, indent=2, sort_keys=True) + "\n"
            )

        try:
            record("mac", json.loads(run(mac, folder, "seed")))
        finally:
            record("mac-clean", json.loads(run(mac, folder, "clean")))
        for mode in ["seed", "reinstall", "clean"]:
            if mode != "clean":
                run("xcrun", "simctl", "install", sim, app)
            try:
                run("xcrun", "simctl", "launch", sim, BUNDLE, "-fixture", mode)
                container = Path(
                    run("xcrun", "simctl", "get_app_container", sim, BUNDLE, "data")
                )
                artifact = container / "Documents" / (mode + ".json")
                until = time.monotonic() + 60
                while not artifact.exists() and time.monotonic() < until:
                    time.sleep(0.15)
                record("ios-" + mode, json.loads(artifact.read_text()))
            finally:
                subprocess.run(
                    ["xcrun", "simctl", "terminate", sim, BUNDLE], capture_output=True
                )
                if mode != "reinstall":
                    run("xcrun", "simctl", "uninstall", sim, BUNDLE)
        for name in ["mac", "ios-seed", "ios-reinstall"]:
            validate(reports[name], candidates)
        for name in ["mac-clean", "ios-clean"]:
            assert reports[name]["finalRead"] == [-25300] * 3
        assert reports["ios-reinstall"]["markerPresent"] is False
        for name in ["ios-seed", "ios-reinstall"]:
            assert reports[name]["unentitledGroupAdd"] == -34018, reports[name]
        print("Apple TLS, software key, token rotation and exact-item cleanup OK")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("evidence", type=Path)
    p.add_argument("disposable_simulator_udid")
    args = p.parse_args()
    exercise(args.evidence, args.disposable_simulator_udid)

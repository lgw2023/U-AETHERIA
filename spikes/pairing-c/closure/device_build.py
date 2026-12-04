"""Build only the dedicated phone probe. Validate the actual profile and signed entitlements before install."""

import datetime
import hashlib
import json
import plistlib
import subprocess
import sys
from pathlib import Path

from privacy_fixture import project

TEAM = "962554J6D3"
BUNDLE = "org.uaetheria.spike-c.privacy"


def build(out, device, source):
    out.mkdir(mode=0o700)
    if source is None:
        source = project(out / "offline-project", {})
    device_json = out / "device.json"
    subprocess.run(
        [
            "xcrun",
            "devicectl",
            "device",
            "info",
            "details",
            "--device",
            device,
            "--json-output",
            device_json,
        ],
        check=True,
    )
    record = json.loads(device_json.read_bytes())["result"]
    udid = record["hardwareProperties"]["udid"]
    assert record["deviceProperties"]["developerModeStatus"] == "enabled"
    with (out / "xcode.log").open("w") as log:
        subprocess.run(
            [
                "xcodebuild",
                "-project",
                source,
                "-scheme",
                "Privacy",
                "-configuration",
                "Debug",
                "-destination",
                "id=" + udid,
                "-derivedDataPath",
                out / "dd",
                "SYMROOT=" + str(out / "products"),
                "OBJROOT=" + str(out / "objects"),
                "DEVELOPMENT_TEAM=" + TEAM,
                "-allowProvisioningUpdates",
                "build",
            ],
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    app = out / "products/Debug-iphoneos/Privacy.app"
    subprocess.run(
        [
            "codesign",
            "--verify",
            "--strict",
            "-R",
            f'=anchor apple generic and identifier "{BUNDLE}" and certificate leaf[subject.OU] = "{TEAM}"',
            app,
        ],
        check=True,
    )
    p = plistlib.loads(
        subprocess.check_output(
            ["security", "cms", "-D", "-i", app / "embedded.mobileprovision"]
        )
    )
    a = plistlib.loads(
        subprocess.check_output(
            ["codesign", "-d", "--entitlements", ":-", app], stderr=subprocess.DEVNULL
        )
    )
    subprocess.run(
        ["codesign", "-d", "--extract-certificates=" + str(out / "cert"), app],
        check=True,
    )
    cert = (out / "cert0").read_bytes()
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    if not (
        p["CreationDate"] <= now < p["ExpirationDate"]
        and cert in p["DeveloperCertificates"]
        and udid.lower() in {d.lower() for d in p["ProvisionedDevices"]}
        and p["TeamIdentifier"] == [TEAM]
        and a["application-identifier"]
        == p["Entitlements"]["application-identifier"]
        == TEAM + "." + BUNDLE
        and a["com.apple.developer.team-identifier"] == TEAM
    ):
        raise ValueError("device profile/signature mismatch")
    (out / "validated.json").write_text(
        json.dumps(
            dict(
                team=TEAM,
                app=BUNDLE,
                expiresUTC=p["ExpirationDate"].isoformat(),
                deviceIncluded=True,
                leafSHA256=hashlib.sha256(cert).hexdigest(),
                entitlements=a,
                executableSHA256=hashlib.sha256(
                    (app / "Privacy").read_bytes()
                ).hexdigest(),
            ),
            indent=2,
        )
    )
    return app


if __name__ == "__main__":
    print(
        build(
            Path(sys.argv[1]).resolve(),
            sys.argv[2],
            Path(sys.argv[3]).resolve() if len(sys.argv) > 3 else None,
        )
    )

"""Run in a disposable Simulator. Inspect only this fixture's app container."""

import argparse
import json
import plistlib
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

from apple_checks import BUNDLE, compile_for, run


def exercise(sim, output):
    output.mkdir()
    app = output / "Probe.app"
    app.mkdir()
    group = "SPIKELOCAL." + BUNDLE
    ent = output / "fixture.plist"
    ent.write_bytes(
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
        ent,
    )
    directory = output / "project"
    cmd = [
        sys.executable,
        Path(__file__).with_name("privacy_fixture.py"),
        "lo0",
        directory,
        "--seconds",
        "120",
    ]
    fixture = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)

    def simctl(*args):
        return run("xcrun", "simctl", *args)

    def stage(mode):
        container = Path(simctl("get_app_container", sim, BUNDLE, "data"))
        result = container / "Documents" / (mode + ".json")
        result.unlink(missing_ok=True)
        simctl("launch", sim, BUNDLE, "-fixture", mode)
        try:
            for _ in range(150):
                if result.exists():
                    return json.loads(result.read_bytes())
                time.sleep(0.1)
            raise TimeoutError(mode)
        finally:
            simctl("terminate", sim, BUNDLE)

    try:
        assert fixture.stdout.readline().startswith("Foreground privacy fixture")
        info = plistlib.loads((directory / "Info.plist").read_bytes())
        info.update(
            CFBundleExecutable="Probe",
            CFBundleIdentifier=BUNDLE,
            MinimumOSVersion="17.0",
            UIDeviceFamily=[1],
            LSRequiresIPhoneOS=True,
        )
        (app / "Info.plist").write_bytes(plistlib.dumps(info))
        shutil.copyfile(directory / "Phone/inputs.json", app / "inputs.json")
        run("codesign", "--force", "--sign", "-", app)
        simctl("install", sim, app)
        first = stage("binding-wire")
        assert first["fp"] == first["verified"] and not first["orphan"]
        repeat = stage("binding-open")
        for field in ("id", "fp", "marker"):
            assert first[field] == repeat[field]
        container = Path(simctl("get_app_container", sim, BUNDLE, "data"))
        marker = container / "Library/Application Support/c2-marker"
        original = marker.read_bytes()
        wrong = json.loads(original)
        wrong["fingerprint"] = "0" * 64
        marker.write_text(json.dumps(wrong))
        assert stage("binding-open") == {"quarantine": True}
        assert json.loads(marker.read_bytes()) == wrong
        marker.write_bytes(original)
        assert stage("binding-open") == repeat
        simctl("uninstall", sim, BUNDLE)
        simctl("install", sim, app)
        new = stage("binding-wire")
        assert new["fp"] == new["verified"] and new["orphan"]
        assert all(first[k] != new[k] for k in ("fp", "id", "marker"))
        assert stage("binding-locked") == {"locked": True}
        assert stage("binding-open")["id"] == new["id"]
        assert stage("binding-clean") == {"clean": True}
        (output / "bindings.json").write_text(
            json.dumps([first, repeat, new], indent=2)
        )
        print(
            "App restart preserved ID/marker/SPKI; mismatch quarantined; reinstall retired orphan; TLS proof and cleanup verified."
        )
    finally:
        subprocess.run(
            ["xcrun", "simctl", "uninstall", sim, BUNDLE], capture_output=True
        )
        if fixture.poll() is None:
            fixture.send_signal(signal.SIGINT)
        fixture.wait(timeout=5)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("sim")
    p.add_argument("output", type=Path)
    args = p.parse_args()
    exercise(args.sim, args.output)

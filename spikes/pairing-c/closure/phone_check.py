"""Fresh loopback run and dedicated Simulator, with delayed delivery after a real TLS challenge."""

import json
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path
from apple_checks import BUNDLE, compile_for, run


def check(sim, out):
    out.mkdir()
    app = out / "Closure.app"
    app.mkdir()
    group = "SPIKELOCAL." + BUNDLE
    ent = out / "entitlements.plist"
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
    fixture = out / "fixture"
    host = subprocess.Popen(
        [
            sys.executable,
            Path(__file__).resolve().parents[1] / "privacy_fixture.py",
            "lo0",
            fixture,
            "--seconds",
            "60",
        ],
        stdout=subprocess.PIPE,
        text=True,
    )

    def simctl(*args):
        return run("xcrun", "simctl", *args)

    try:
        assert host.stdout.readline().startswith("Foreground")
        info = plistlib.loads((fixture / "Info.plist").read_bytes())
        info.update(
            CFBundleExecutable="Probe",
            CFBundleIdentifier=BUNDLE,
            MinimumOSVersion="17.0",
            UIDeviceFamily=[1],
            LSRequiresIPhoneOS=True,
        )
        (app / "Info.plist").write_bytes(plistlib.dumps(info))
        shutil.copyfile(fixture / "Phone/inputs.json", app / "inputs.json")
        run("codesign", "--force", "--sign", "-", app)
        simctl("install", sim, app)
        docs = Path(simctl("get_app_container", sim, BUNDLE, "data")) / "Documents"

        def stage(mode):
            (docs / (mode + ".json")).unlink(missing_ok=True)
            simctl("launch", sim, BUNDLE, "-fixture", mode)
            try:
                end = time.monotonic() + 15
                while time.monotonic() < end:
                    result = docs / (mode + ".json")
                    if result.exists():
                        return json.loads(result.read_bytes())
                    time.sleep(0.05)
                raise TimeoutError(mode)
            finally:
                simctl("terminate", sim, BUNDLE)

        marker = stage("marker-contract")
        assert marker.get("saveReadback") and marker.get("reopenQuarantined") and marker.get("missing"), marker
        offline = stage("offline")
        assert (
            offline.get("verified")
            and offline["reopened"]
            and offline["exportError"]
            and offline["missing"]
        ), offline
        assert (
            stage("delayed")["missing"]
            and (docs / "late-cancelled.json").exists()
            and not (docs / "unexpected-retry.json").exists()
        )
        wire = stage("binding-wire")
        assert wire["fp"] == wire["verified"]
        assert stage("binding-clean") == {"clean": True}
        (out / "result.json").write_text(
            json.dumps(
                dict(
                    offline=offline,
                    delayedMissing=True,
                    cancelled=True,
                    wireSPKI=wire["fp"],
                    clean=True,
                )
            )
        )
    finally:
        import signal

        host.send_signal(signal.SIGINT)
        host.wait(timeout=5)
        subprocess.run(
            ["xcrun", "simctl", "uninstall", sim, BUNDLE], capture_output=True
        )
    rows = list(
        map(json.loads, (fixture / "host-receipts.jsonl").read_text().splitlines())
    )
    verified = [r for r in rows if r["event"] == "host-independent-verify"]
    assert len(verified) == 1 and verified[0]["spkiSHA256"] == wire["fp"]
    assert (
        rows[-1]["temporaryKeysRemoved"]
        and rows[-1]["registrationExited"]
        and rows[-1]["listenerClosed"]
    )
    print(
        "Simulator only: offline, delayed reply/retry/cancel/cleanup, TLS device proof, matching Host receipt and fixture cleanup"
    )


if __name__ == "__main__":
    check(sys.argv[1], Path(sys.argv[2]))

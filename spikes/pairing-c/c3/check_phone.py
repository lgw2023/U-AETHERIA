"""Exercise the attended client on one dedicated Simulator, including signed local decisions."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import sys
import time

from apple_checks import BUNDLE, compile_for, run


def check(sim, out, helper):
    os.umask(0o077)
    out.mkdir()
    app = out / "Phone.app"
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
    pair = Path(__file__).resolve().parents[1]
    for decision in ("cancelled", "rejected", "approved"):
        folder = out / decision
        host = subprocess.Popen(
            [
                sys.executable,
                "-u",
                pair / "privacy_fixture.py",
                "lo0",
                folder,
                "--seconds",
                "120",
                "--approval-helper",
                helper,
                "--simulated-decision",
                decision,
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert host.stdout.readline().startswith("Foreground")
            inputs = json.loads((folder / "Phone/inputs.json").read_text())
            info = plistlib.loads((folder / "Info.plist").read_bytes())
            info.update(
                CFBundleExecutable="Probe",
                CFBundleIdentifier=BUNDLE,
                MinimumOSVersion="17.0",
                UIDeviceFamily=[1],
                LSRequiresIPhoneOS=True,
            )
            (app / "Info.plist").write_bytes(plistlib.dumps(info))
            shutil.copyfile(folder / "Phone/inputs.json", app / "inputs.json")
            run("codesign", "--force", "--sign", "-", app)
            run("xcrun", "simctl", "install", sim, app)
            docs = (
                Path(run("xcrun", "simctl", "get_app_container", sim, BUNDLE, "data"))
                / "Documents"
            )
            (docs / "binding-wire.json").unlink(missing_ok=True)
            run("xcrun", "simctl", "launch", sim, BUNDLE, "-fixture", "binding-wire")
            try:
                deadline = time.monotonic() + 45
                while not (docs / "binding-wire.json").exists():
                    if time.monotonic() > deadline:
                        raise TimeoutError(decision)
                    time.sleep(0.1)
                client = [json.loads(x.read_bytes()) for x in docs.glob("*.json")]
                events = {
                    r.get("event"): r for r in client if r.get("run") == inputs["run"]
                }
                for event in (
                    "pending-no-session",
                    "session-clean",
                    "revoked-four-denials" if decision == "approved" else "no-approval",
                ):
                    assert event in events, (decision, event, sorted(events))
                (folder / "client-events.json").write_text(
                    json.dumps(list(events.values()))
                )
            finally:
                run("xcrun", "simctl", "terminate", sim, BUNDLE)
        finally:
            host.send_signal(signal.SIGINT)
            assert host.wait(timeout=15) == 0
        rows = {
            r["event"]: r
            for r in map(
                json.loads, (folder / "host-receipts.jsonl").read_text().splitlines()
            )
        }
        verified = rows["host-independent-verify"]
        event = events["session-clean"]
        assert all(
            verified[k] == event[k] for k in ("spkiSHA256", "installationSHA256", "markerSHA256")
        )
        assert rows["local-" + decision]["session"] == 0
        assert (
            rows["before-local-approval"]["pairing"]
            == rows["before-local-approval"]["session"]
            == 0
        )
        if decision == "approved":
            assert rows["bootstrap"]["session"] == rows["refresh"]["session"] == 1
        else:
            assert rows["local-" + decision]["pairing"] == 0 and "bootstrap" not in rows
        assert (
            rows["authority-closed"]["pairing"]
            == rows["authority-closed"]["session"]
            == 0
        )
        assert all(
            rows["cleanup"][k]
            for k in ("registrationExited", "listenerClosed", "temporaryKeysRemoved")
        )
        print(decision, "client/Host/SQLite reconciled", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("sim")
    parser.add_argument("out", type=Path)
    parser.add_argument("signed_fixture_helper", type=Path)
    args = parser.parse_args()
    try:
        check(args.sim, args.out.resolve(), args.signed_fixture_helper.resolve())
    finally:
        subprocess.run(
            ["xcrun", "simctl", "uninstall", args.sim, BUNDLE], capture_output=True
        )

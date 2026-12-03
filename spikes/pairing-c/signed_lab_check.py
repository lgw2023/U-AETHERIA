"""Launch a developer-signed lab app with public synthetic inputs and a disposable mock Host."""

import argparse
import json
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def check(identity, team, evidence):
    evidence.mkdir()
    with tempfile.TemporaryDirectory(dir="/private/tmp", prefix="ios13-lab-") as temp:
        folder = Path(temp)
        checkout = folder / "src"
        shutil.copytree(
            HERE,
            checkout / "spikes/pairing-c",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        shutil.copytree(
            HERE.parents[1] / "aetheria_m0",
            checkout / "aetheria_m0",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        # The test app needs no access to the user's other volumes or Python environment.
        python = folder / "venv/bin/python"
        subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", python.parents[1]],
            check=True,
        )
        (site,) = python.parents[1].glob("lib/python*/site-packages")
        source = Path(sys.prefix) / site.relative_to(python.parents[1])
        for pkg in ("cryptography", "asn1crypto", "_cffi_backend*.so", "cffi"):
            for path in source.glob(pkg):
                if path.is_dir():
                    shutil.copytree(
                        path,
                        site / path.name,
                        ignore=shutil.ignore_patterns("__pycache__"),
                    )
                else:
                    shutil.copyfile(path, site / path.name)
        bundle = folder / "HostLab.app"
        contents = bundle / "Contents"
        for name in ("MacOS", "Resources", "Helpers"):
            (contents / name).mkdir(parents=True)
        helper = contents / "Helpers/approval"
        output = folder / "host.log"
        (contents / "Resources/lab.json").write_text(
            json.dumps(
                dict(
                    python=str(python),
                    checkout=str(checkout),
                    team=team,
                    output=str(output),
                )
            )
        )
        (contents / "Info.plist").write_bytes(
            plistlib.dumps(
                dict(
                    CFBundleExecutable="HostLab",
                    CFBundleIdentifier="org.uaetheria.spike-c2.hostlab",
                    CFBundlePackageType="APPL",
                    CFBundleName="C2 Host Lab",
                    CFBundleVersion="1",
                    LSUIElement=True,
                )
            )
        )

        def run(*args):
            subprocess.run(args, check=True, timeout=60)

        run(
            "swiftc",
            "-D",
            "C2_FIXTURE_CONTROLS",
            HERE / "apple/Approval.swift",
            "-o",
            helper,
        )
        run(
            "codesign",
            "-f",
            "-i",
            "org.uaetheria.spike-c2.approval.fixture",
            "--options",
            "runtime",
            "--timestamp=none",
            "-s",
            identity,
            helper,
        )
        run("swiftc", HERE / "apple/HostLab.swift", "-o", contents / "MacOS/HostLab")
        run(
            "codesign",
            "-f",
            "--options",
            "runtime",
            "--timestamp=none",
            "-s",
            identity,
            bundle,
        )
        run("codesign", "--verify", "--deep", "--strict", bundle)
        shutil.copytree(bundle, evidence / bundle.name)
        try:
            run("open", "-n", "-g", "-W", bundle)
        finally:
            if output.exists():
                shutil.copyfile(output, evidence / "host.log")
        assert "Host socket removed" in output.read_text()
        print(
            "Signed LaunchServices Host, Core, and approval helper attribution confirmed."
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("identity")
    parser.add_argument("team")
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    check(args.identity, args.team, args.evidence)

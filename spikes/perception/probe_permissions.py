"""Compare AX and Quartz visibility for our synthetic window using LaunchServices."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile

from macos_trial import HERE, build_fixture, publish, receive, terminal


async def probe(output):
    with tempfile.TemporaryDirectory(prefix="l1-permissions-") as tmp:
        root = Path(tmp)
        fixture = await asyncio.create_subprocess_exec(
            build_fixture(root, 0),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        try:
            async with asyncio.timeout(12):
                while True:
                    frame = await receive(fixture.stdout)
                    if frame.get("event") == "ready":
                        break
            window = frame["window"]
            app = root / "PermissionProbe.app"
            contents = app / "Contents"
            binary = contents / "MacOS" / "Probe"
            binary.parent.mkdir(parents=True)
            (contents / "Info.plist").write_bytes(
                plistlib.dumps(
                    {
                        "CFBundleIdentifier": "org.uaetheria.l1-permission-probe",
                        "CFBundlePackageType": "APPL",
                        "CFBundleExecutable": "Probe",
                        "LSUIElement": True,
                    }
                )
            )
            subprocess.run(
                [
                    "clang",
                    "-fobjc-arc",
                    "-Werror",
                    "-framework",
                    "AppKit",
                    "-framework",
                    "ApplicationServices",
                    HERE / "PermissionProbe.m",
                    "-o",
                    binary,
                ],
                check=True,
            )
            subprocess.run(
                ["codesign", "--force", "--sign", "-", app],
                check=True,
                capture_output=True,
            )
            path = root / "result.json"
            subprocess.run(
                [
                    "open",
                    "-n",
                    "-W",
                    "-a",
                    app,
                    "--args",
                    str(fixture.pid),
                    str(window),
                    path,
                ],
                check=True,
                timeout=20,
            )
            result = json.loads(path.read_text())
            if not (
                result["single_fixture_window"]
                and result["quartz_has_bounds"]
                and result["quartz_has_number"]
            ):
                raise RuntimeError("no metadata for the synthetic window")
            publish(output, result)
        finally:
            await terminal(fixture)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    os.umask(0o077)
    asyncio.run(probe(p.parse_args().output))

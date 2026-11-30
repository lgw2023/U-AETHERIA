"""Run IOS-02 Chromium checks with the existing, locked art-preview dependency."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    package = root / "spikes/avatar/art-preview"
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        print("Node.js and npm are required for the renderer browser checks.")
        return 2
    expected = json.loads((package / "package.json").read_text())["devDependencies"]["playwright"]
    installed = package / "node_modules/playwright/package.json"
    try:
        version = json.loads(installed.read_text())["version"]
    except (OSError, KeyError, ValueError):
        version = None
    if version != expected:
        result = subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                                cwd=package, check=False)
        if result.returncode:
            print("Renderer browser cases were not run: dependency setup failed.")
            return result.returncode
    cli = package / "node_modules/playwright/cli.js"
    result = subprocess.run([node, str(cli), "install", "chromium"], cwd=root, check=False)
    if result.returncode:
        print("Renderer browser cases were not run: Chromium setup failed.")
        return result.returncode
    args.output.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ, IOS_RENDERER_BROWSER_OUTPUT=str(args.output.resolve()))
    return subprocess.run([node, "--test", "clients/ios/renderer/tests/browser.test.cjs"],
                          cwd=root, env=environment, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())

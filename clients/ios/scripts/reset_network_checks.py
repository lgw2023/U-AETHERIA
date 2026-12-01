#!/usr/bin/env python3
"""Run the real IOS-09 Swift URLSession probe against a dedicated synthetic Core."""
import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys

from core_network_checks import run_owned_process
from core_test_support import IOS_ROOT
from core_bridge import BridgeError
from reset_test_support import reset_fixture, require, save, verify_reset


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--swift-build-system", choices=("native", "swiftbuild", "xcode"))
    parser.add_argument("--swift-scratch-path", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    root = IOS_ROOT.parents[1]
    if output == root or root in output.parents:
        parser.error("Evidence must be outside the checkout")
    output.mkdir(parents=True, exist_ok=True)
    runtime = output / "runtime"
    report = {"status": "failed", "runner_exit_code": 1}
    try:
        with reset_fixture(runtime, native=False) as (bridge, fixture):
            config = base64.b64encode(json.dumps(bridge.launch_configuration()).encode()).decode("ascii")
            env = {**os.environ, "AETHERIA_CORE_RESET_CONFIG_BASE64": config,
                   "AETHERIA_CORE_RESET_FIXTURE": json.dumps(fixture)}
            command = ["swift", "run", "--package-path", str(IOS_ROOT / "Packages/AetheriaPreview"),
                       "--scratch-path", str(args.swift_scratch_path or output / "swift-build")]
            if args.swift_build_system:
                command.extend(["--build-system", args.swift_build_system])
            command.append("CoreContextResetProbe")
            report["command"] = command
            log = output / "swift-reset-network.log"
            with log.open("w") as stream:
                process = run_owned_process(command, cwd=root, env=env, stdout=stream, timeout=240)
            report["swift_exit_code"] = process.returncode
            require(process.returncode == 0, "CoreContextResetProbe failed")
            prefix = "IOS09_RESET_PROBE_RESULT "
            values = [line.removeprefix(prefix) for line in log.read_text().splitlines() if line.startswith(prefix)]
            require(len(values) == 1, "Expected one Swift probe result")
            record = json.loads(values[0])
            save(output / "probe-result.json", record)
        report.update(verify_reset(runtime, record, native=False), runner_exit_code=0)
    except (BridgeError, RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as error:
        report["reason"] = str(error)
    finally:
        save(output / "summary.json", report)
    print(json.dumps({k: report[k] for k in ("status", "runner_exit_code")}))
    return report["runner_exit_code"]


if __name__ == "__main__":
    sys.exit(main())

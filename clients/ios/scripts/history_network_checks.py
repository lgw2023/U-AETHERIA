#!/usr/bin/env python3
"""Exercise real Swift history paging against an independent Host/Core/SQLite."""

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from core_network_checks import run_owned_process
from core_test_support import CoreBridge, IOS_ROOT
from core_bridge import BridgeError
from history_test_support import seed_history, verify_history_probe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--swift-build-system", choices=("native", "swiftbuild", "xcode"))
    args = parser.parse_args()
    output = args.output.expanduser().resolve()
    root = IOS_ROOT.parents[1]
    if output == root or root in output.parents:
        parser.error("Evidence must be outside the checkout")
    output.mkdir(parents=True, exist_ok=True)
    report = {"scope": "actual Swift history URLSession to independent Host/Core/SQLite",
              "status": "running", "exit_code": None}
    result_code = 1
    bridge = None
    try:
        swift = shutil.which("swift")
        if not swift:
            report.update(status="blocked", reason="Swift toolchain unavailable")
            result_code = 2
        else:
            bridge = CoreBridge(output_directory=output / "authority")
            with bridge:
                seeds = seed_history(bridge)
                (output / "seeds.json").write_text(json.dumps(seeds, indent=2) + "\n")
                environment = os.environ.copy()
                payload = json.dumps(bridge.launch_configuration(), ensure_ascii=True).encode("ascii")
                environment["AETHERIA_CORE_HISTORY_CONFIG_BASE64"] = base64.b64encode(payload).decode("ascii")
                command = [swift, "run", "--package-path", str(IOS_ROOT / "Packages" / "AetheriaPreview"),
                           "--scratch-path", str(output / "swift-build"),
                           "--cache-path", str(output / "swift-cache"),
                           "--config-path", str(output / "swift-config"),
                           "--security-path", str(output / "swift-security")]
                if args.swift_build_system:
                    command.extend(["--build-system", args.swift_build_system])
                command.append("CoreHistoryProbe")
                report["command"] = command
                log = output / "swift-history-network.log"
                with log.open("w") as stream:
                    process = run_owned_process(command, cwd=root, env=environment, stdout=stream, timeout=180)
                report["exit_code"] = process.returncode
                if process.returncode:
                    raise RuntimeError("Swift CoreHistoryProbe failed; see swift-history-network.log")
                markers = [line.removeprefix("IOS05_HISTORY_PROBE_RESULT ") for line in log.read_text().splitlines()
                           if line.startswith("IOS05_HISTORY_PROBE_RESULT ")]
                if len(markers) != 1:
                    raise RuntimeError("Missing unique Swift history probe result")
                result = json.loads(markers[0])
            audit = bridge.audit()
            joined = verify_history_probe(result, audit, seeds)
            report.update(status="passed", sqlite_matches_swift=True, cleanup_verified=True,
                          seed_operations=len(seeds), operation_count=audit["operation_count"],
                          history_rows=len(audit["history"]), pages=joined,
                          negative_requests=result["negative_requests"])
            result_code = 0
    except BridgeError as error:
        report.update(status="blocked" if error.code.startswith("unix_socket_unavailable_") else "failed",
                      reason=error.code)
        result_code = 2 if report["status"] == "blocked" else 1
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as error:
        report.update(status="failed", reason=str(error))
    finally:
        report.update(runner_exit_code=result_code, audit="authority/audit.json" if bridge else None)
        (output / "summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "runner_exit_code")}, ensure_ascii=False))
    if report.get("reason"):
        print(report["reason"])
    return result_code


if __name__ == "__main__":
    sys.exit(main())

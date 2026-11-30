#!/usr/bin/env python3
"""Run the actual Swift network client against independent M0 Host/Core profiles."""

import argparse
import base64
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

from core_test_support import CoreBridge, IOS_ROOT, verify_core_audit, verify_probe_records
from core_bridge import BridgeError


def _wait_owned_group_exit(process, timeout):
    deadline = time.monotonic() + timeout
    while True:
        process.poll()  # Reap the direct child while its descendants finish.
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            process.wait()
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def _stop_owned_group(process):
    # start_new_session makes this PGID exclusive to this invocation. Never
    # search for or signal other Swift processes or the independent Core hosts.
    for termination_signal in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, termination_signal)
        except ProcessLookupError:
            process.wait()
            return
        if _wait_owned_group_exit(process, 3):
            return
    raise RuntimeError("Owned Swift probe process group did not finish cleanup")


def run_owned_process(command, *, cwd, env, stdout, timeout):
    """Run a probe and retire its whole owned group on every exit path."""
    if os.name != "posix":
        raise RuntimeError("Core network probe requires POSIX process groups")
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=stdout,
                               stderr=subprocess.STDOUT, start_new_session=True)
    try:
        return subprocess.CompletedProcess(command, process.wait(timeout=timeout))
    finally:
        _stop_owned_group(process)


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
    report = {"scope": "actual Swift URLSession to independent Host/Core/SQLite",
              "status": "running", "scenarios": [], "exit_code": None}
    instances = []
    result_code = 1
    try:
        swift = shutil.which("swift")
        if not swift:
            report.update(status="blocked", reason="Swift toolchain unavailable")
            result_code = 2
        else:
            with ExitStack() as stack:
                environment = os.environ.copy()
                for name, dropped in (("normal", False), ("dropped-response", True)):
                    bridge = CoreBridge(output_directory=output / name, drop_submit_response=dropped)
                    instances.append((name, bridge, dropped))
                    stack.enter_context(bridge)
                    key = "AETHERIA_CORE_DROP_CONFIG_BASE64" if dropped else "AETHERIA_CORE_CONFIG_BASE64"
                    payload = json.dumps(bridge.launch_configuration(), ensure_ascii=True).encode("ascii")
                    environment[key] = base64.b64encode(payload).decode("ascii")
                command = [swift, "run", "--package-path", str(IOS_ROOT / "Packages" / "AetheriaPreview"),
                           "--scratch-path", str(output / "swift-build"),
                           "--cache-path", str(output / "swift-cache"),
                           "--config-path", str(output / "swift-config"),
                           "--security-path", str(output / "swift-security")]
                if args.swift_build_system:
                    command.extend(["--build-system", args.swift_build_system])
                command.append("CoreSessionProbe")
                report["command"] = command
                log = output / "swift-core-network.log"
                with log.open("w") as stream:
                    process = run_owned_process(command, cwd=root, env=environment,
                                                stdout=stream, timeout=180)
                report["exit_code"] = process.returncode
                if process.returncode:
                    raise RuntimeError("Swift CoreSessionProbe failed; see swift-core-network.log")
                markers = [line.removeprefix("IOS04_CORE_PROBE_RESULT ")
                           for line in log.read_text().splitlines() if line.startswith("IOS04_CORE_PROBE_RESULT ")]
                if len(markers) != 1:
                    raise RuntimeError("Missing unique Swift probe result")
                result = json.loads(markers[0])
                if result.get("status") != "passed":
                    raise RuntimeError("Swift probe did not pass")
                report["scenarios"] = result["scenarios"]
            audits = [bridge.audit() for _, bridge, _ in instances]
            for (_, _, dropped), audit in zip(instances, audits):
                verify_core_audit(audit, expected_submissions=1 if dropped else 3, dropped=dropped)
            verify_probe_records(report["scenarios"], audits)
            report.update(status="passed", sqlite_matches_swift=True, cleanup_verified=True)
            result_code = 0
    except BridgeError as error:
        report.update(status="blocked" if error.code.startswith("unix_socket_unavailable_") else "failed",
                      reason=error.code)
        result_code = 2 if report["status"] == "blocked" else 1
    except (RuntimeError, ValueError, KeyError, OSError, subprocess.TimeoutExpired) as error:
        report.update(status="failed", reason=str(error))
    finally:
        report["bridge_audits"] = [f"{name}/audit.json" for name, _, _ in instances]
        report["runner_exit_code"] = result_code
        (output / "summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "runner_exit_code")}, ensure_ascii=False))
    if report.get("reason"):
        print(report["reason"])
    return result_code


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Run the Swift directory/selection probe against two owned Host/Core profiles."""

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from core_network_checks import run_owned_process
from core_test_support import IOS_ROOT
from core_bridge import BridgeError
from conversation_test_support import conversation_bridges, verify_conversation_probe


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
    report = {"scope": "actual Swift directory/selection URLSession to two independent Host/Core/SQLite authorities",
              "status": "running", "exit_code": None}
    result_code = 1
    try:
        swift = shutil.which("swift")
        if not swift:
            report.update(status="blocked", reason="Swift toolchain unavailable")
            result_code = 2
        else:
            runtime = output / "conversation-runtime"
            with conversation_bridges(runtime) as values:
                environment = os.environ.copy()
                for key, value in values.items():
                    environment[key + "_BASE64"] = base64.b64encode(value.encode("ascii")).decode("ascii")
                command = [swift, "run", "--package-path", str(IOS_ROOT / "Packages" / "AetheriaPreview"),
                           "--scratch-path", str(output / "swift-build"), "--cache-path", str(output / "swift-cache"),
                           "--config-path", str(output / "swift-config"), "--security-path", str(output / "swift-security")]
                if args.swift_build_system:
                    command.extend(["--build-system", args.swift_build_system])
                command.append("CoreConversationsProbe")
                report["command"] = command
                log = output / "swift-conversations-network.log"
                with log.open("w") as stream:
                    process = run_owned_process(command, cwd=root, env=environment, stdout=stream, timeout=240)
                report["exit_code"] = process.returncode
                if process.returncode:
                    raise RuntimeError("CoreConversationsProbe failed; see swift-conversations-network.log")
                markers = [line.removeprefix("IOS07_CONVERSATIONS_PROBE_RESULT ") for line in log.read_text().splitlines()
                           if line.startswith("IOS07_CONVERSATIONS_PROBE_RESULT ")]
                if len(markers) != 1:
                    raise RuntimeError("Missing unique actual Swift conversation probe result")
                result = json.loads(markers[0])
                (output / "probe-result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
            joined = verify_conversation_probe(result, runtime)
            report.update(status="passed", authorities=joined, sqlite_matches_swift=True,
                          cleanup_verified=True, negative_requests=result["normal"]["negative_requests"],
                          audit="conversation-runtime/summary.json")
            result_code = 0
    except BridgeError as error:
        blocked = error.code.startswith("unix_socket_unavailable_")
        report.update(status="blocked" if blocked else "failed", reason=error.code)
        result_code = 2 if blocked else 1
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as error:
        report.update(status="failed", reason=str(error))
    finally:
        report["runner_exit_code"] = result_code
        (output / "summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "runner_exit_code")}, ensure_ascii=False))
    if report.get("reason"):
        print(report["reason"])
    return result_code


if __name__ == "__main__":
    sys.exit(main())

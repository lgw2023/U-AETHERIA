#!/usr/bin/env python3
"""Real Swift management transport against an independent owned Host/Core."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from core_network_checks import run_owned_process
from core_test_support import IOS_ROOT, CoreBridge
from core_bridge import BridgeError
from management_invariants import ZERO_COUNTERS, valid_management_profile


def verify(result, audit):
    if result.get("dropped") is not True or result.get("conflict") is not True:
        raise RuntimeError("Missing observed lost response/version conflict")
    if (audit.get("management_response_dropped") is not True
            or audit.get("management_writes_match_ledger") is not True
            or audit.get("management_writes_truncated") is not False
            or audit.get("management_unreconciled_committed_keys") != []
            or audit.get("management_distinct_observed_keys") != 5
            or not valid_management_profile(audit, schema_key="schema_version")
            or audit.get("operation_count") != 0 or audit.get("admissions") != []
            or audit.get("requests_truncated") is not False
            or not audit.get("cleanup") or not all(audit["cleanup"].values())):
        raise RuntimeError("Management bridge ledger, admissions or cleanup mismatch")
    writes, records = audit["management_writes"], result["records"]
    # One accepted-but-dropped create plus seven observed Swift responses.
    if len(writes) != 8 or len(records) != 7 or writes[0]["receipt"] != writes[1]["receipt"]:
        raise RuntimeError("Management response count or original create replay mismatch")
    if len(audit["management_receipts"]) != 5:
        raise RuntimeError("Unexpected number of durable management receipt keys")
    for observed, record in zip(writes[1:], records):
        current = dict(record["current"])
        title = current.pop("title")
        title_hash = hashlib.sha256(title.encode("utf-8")).hexdigest() if title is not None else None
        if (observed["request_key"] != record["request_key"]
                or observed["route"] != "/ios08/" + record["action"]
                or observed["receipt"] != record["receipt"]
                or observed["current"] != current or observed["title_sha256"] != title_hash):
            raise RuntimeError("Swift management response differs from HTTP/SQLite audit")
    return {"sqlite_matches_swift": True, "operations": audit["operation_count"],
            "distinct_receipts": len(audit["management_receipts"]), "validated_replies": len(writes),
            "observed_replies": len(records), "schema": audit["schema_version"],
            **{key: audit[key] for key in ZERO_COUNTERS}}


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
    report = {"status": "running", "runner_exit_code": 1}
    code = 1
    try:
        swift = shutil.which("swift")
        if not swift:
            report.update(status="blocked", reason="Swift toolchain unavailable")
            code = 2
        else:
            with CoreBridge(output_directory=output / "management-runtime", multi_conversation=True,
                            conversation_management=True, drop_management_response=True) as bridge:
                env = os.environ.copy()
                env["AETHERIA_CORE_MANAGEMENT_CONFIG_BASE64"] = base64.b64encode(
                    json.dumps(bridge.launch_configuration(), ensure_ascii=True).encode("ascii")).decode("ascii")
                command = [swift, "run", "--package-path", str(IOS_ROOT / "Packages/AetheriaPreview"),
                           "--scratch-path", str(output / "swift-build"), "--cache-path", str(output / "swift-cache"),
                           "--config-path", str(output / "swift-config"), "--security-path", str(output / "swift-security")]
                if args.swift_build_system:
                    command.extend(["--build-system", args.swift_build_system])
                command.append("CoreManagementProbe")
                report["command"] = command
                log = output / "swift-management-network.log"
                with log.open("w") as stream:
                    process = run_owned_process(command, cwd=root, env=env, stdout=stream, timeout=240)
                report["swift_exit_code"] = process.returncode
                if process.returncode:
                    raise RuntimeError("CoreManagementProbe failed")
                markers = [line.removeprefix("IOS08_MANAGEMENT_PROBE_RESULT ") for line in log.read_text().splitlines()
                           if line.startswith("IOS08_MANAGEMENT_PROBE_RESULT ")]
                if len(markers) != 1:
                    raise RuntimeError("Missing unique Swift management probe result")
                result = json.loads(markers[0])
                (output / "probe-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            report.update(verify(result, bridge.audit()), status="passed")
            code = 0
    except BridgeError as error:
        blocked = error.code.startswith("unix_socket_unavailable_")
        report.update(status="blocked" if blocked else "failed", reason=error.code)
        code = 2 if blocked else 1
    except (RuntimeError, ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as error:
        report.update(status="failed", reason=str(error))
    finally:
        report["runner_exit_code"] = code
        (output / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "runner_exit_code")}))
    return code


if __name__ == "__main__":
    sys.exit(main())

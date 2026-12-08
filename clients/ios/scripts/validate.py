#!/usr/bin/env python3
"""Run iOS client, renderer and Simulator checks with evidence outside the checkout."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile

from renderer_test_support import renderer_test_run, synthetic_bridges
from core_test_support import core_bridges
from history_test_support import history_bridge
from search_test_support import search_bridge
from conversation_test_support import conversation_bridges
from management_test_support import management_bridge, verify_native as verify_management_native
from reset_test_support import reset_native_bridge, verify_native as verify_reset_native
from role_test_support import role_native_bridge, verify_native as verify_role_native
from persona_test_support import verify_ordinary_profiles, persona_native_bridge, verify_native as verify_persona_native
from memory_test_support import memory_native_bridge, verify_native as verify_memory_native
from native_receipts import verify_existing
from workspace_test_support import verify_workspace, workspace_native_bridge


IOS_ROOT = Path(__file__).resolve().parents[1]
STAGES = ("dialogue-contracts", "core-bridge", "renderer-python", "renderer-node", "renderer-browser",
          "swift-package", "core-network", "history-network", "search-network", "conversation-network", "management-network", "reset-network", "role-network", "memory-network", "persona-network",
          "simulator-build", "simulator-ui-tests")


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def capture(command, cwd, timeout=30):
    result = subprocess.run(command, cwd=cwd, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"{shlex.join(command)}: exit {result.returncode}\n{result.stdout}")
    return result.stdout.strip()


def checkout(root):
    return {
        "head": capture(["git", "rev-parse", "HEAD"], root),
        "tree": capture(["git", "rev-parse", "HEAD^{tree}"], root),
        "dirty": bool(capture(["git", "status", "--porcelain", "--untracked-files=normal"], root)),
    }


def select_simulator(devices, runtimes, requested=None):
    """Choose a usable iPhone, preferring an already booted one on iOS 17+."""
    versions = {}
    for runtime in runtimes.get("runtimes", []):
        if not runtime.get("isAvailable") or ".iOS-" not in runtime.get("identifier", ""):
            continue
        try:
            version = tuple(int(part) for part in runtime["version"].split("."))
        except (KeyError, ValueError):
            continue
        if version >= (17,):
            versions[runtime["identifier"]] = version

    candidates = []
    for runtime_id, group in devices.get("devices", {}).items():
        if runtime_id not in versions:
            continue
        for device in group:
            device_type = device.get("deviceTypeIdentifier")
            is_iphone = ".iPhone-" in device_type if device_type else "iPhone" in device.get("name", "")
            if not device.get("isAvailable") or not is_iphone:
                continue
            candidates.append({
                "id": device["udid"],
                "name": device["name"],
                "runtime": runtime_id,
                "version": ".".join(map(str, versions[runtime_id])),
                "initial_state": device.get("state", "unknown"),
            })
    if requested:
        matches = [device for device in candidates if device["id"].lower() == requested.lower()]
        if not matches:
            raise RuntimeError("Requested Simulator is not an available iPhone with an iOS 17+ runtime.")
        return matches[0]
    if not candidates:
        raise RuntimeError("No available iPhone Simulator with an iOS 17+ runtime; install one in Xcode.")
    return sorted(candidates, key=lambda device: (
        device["initial_state"] == "Booted",
        tuple(int(part) for part in device["version"].split(".")),
        device["name"], device["id"],
    ), reverse=True)[0]


def run_stage(name, command, root, output, timeout):
    log_path = output / f"{name}.log"
    result = {"status": "running", "exit_code": None, "log": log_path.name,
              "started_at": utc_now(), "command": command}
    print(f"Running {name}: {shlex.join(command)}", flush=True)
    with log_path.open("w", encoding="utf-8") as stream:
        stream.write(shlex.join(command) + "\n\n")
        stream.flush()
        try:
            process = subprocess.run(command, cwd=root, stdout=stream, stderr=subprocess.STDOUT,
                                     timeout=timeout, check=False)
            result["exit_code"] = process.returncode
            result["status"] = "passed" if process.returncode == 0 else "failed"
            if name in ("core-network", "history-network", "search-network", "conversation-network", "management-network") and process.returncode == 2:
                result["status"] = "blocked"
                result["reason"] = f"Core network prerequisites unavailable; see {name}/summary.json."
        except subprocess.TimeoutExpired:
            result["status"] = "failed"
            result["reason"] = f"Timed out after {timeout} seconds."
        except OSError as error:
            result["status"] = "blocked"
            result["reason"] = str(error)
    result["finished_at"] = utc_now()
    print(f"{name}: {result['status']} (exit {result['exit_code']})", flush=True)
    return result


def blocked(reason):
    return {"status": "blocked", "exit_code": None, "reason": reason}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulator-id", default=os.environ.get("IOS_SIMULATOR_ID"),
                        help="Existing iPhone Simulator UDID (or IOS_SIMULATOR_ID).")
    parser.add_argument("--output-parent", type=Path, default=Path(tempfile.gettempdir()),
                        help="Evidence parent directory outside this Git checkout.")
    parser.add_argument("--timeout", type=int,
                        help="Override every stage timeout (defaults: 1200 seconds, 3000 for the full UI suite).")
    parser.add_argument("--swift-build-system", choices=("native", "swiftbuild", "xcode"),
                        help="Optional SwiftPM build engine supported by the installed toolchain.")
    args = parser.parse_args()
    if args.timeout is not None and args.timeout < 1:
        parser.error("--timeout must be positive")

    stage_timeout = args.timeout or 1200
    ui_timeout = args.timeout or 3000

    try:
        root = Path(capture(["git", "rev-parse", "--show-toplevel"], IOS_ROOT)).resolve()
        start = checkout(root)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        parser.error(f"A Git checkout with a committed HEAD is required: {error}")
    parent = args.output_parent.expanduser().resolve()
    if parent == root or root in parent.parents:
        parser.error("choose --output-parent outside the Git checkout")
    parent.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="u-aetheria-ios-", dir=parent))
    print(f"iOS client evidence: {output}", flush=True)
    report = {
        "scope": "IOS-01/02/03 preview, IOS-04 through IOS-14 independent Host/Core, and IOS-15 portrait unit tests",
        "started_at": utc_now(),
        "checkout": start,
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "toolchains": {},
        "simulator": None,
        "results": {name: blocked("Not started.") for name in STAGES},
        "manual_checks": {
            "dynamic_type": "not_run", "voiceover": "not_run",
            "light_and_dark": "not_run", "rotation_and_keyboard": "not_run",
            "system_reduce_motion": "not_run", "verified_portrait": "not_run",
            "hiyori_simulator": "not_run", "device_renderer": "not_in_scope",
            "dialogue_stream_cancel_reconcile": "not_run",
            "draft_focus_during_stream": "not_run",
            "scene_resume_without_resubmit": "not_run",
            "core_operation_matches_sqlite": "not_run",
            "core_draft_focus_and_accessibility": "not_run",
            "history_native_receipts_match_sqlite": "not_run",
            "history_paging_draft_focus_and_accessibility": "not_run",
            "search_native_receipts_match_own_sqlite": "not_run",
            "search_original_return_position_focus_and_accessibility": "not_run",
            "conversation_native_receipts_match_own_sqlite": "not_run",
            "conversation_selection_drafts_focus_and_accessibility": "not_run",
            "context_reset_layout_keyboard_and_accessibility": "not_run",
        },
    }

    report["results"]["dialogue-contracts"] = run_stage("dialogue-contracts", [
        sys.executable, "-B", "-m", "unittest", "discover", "-s",
        str(IOS_ROOT / "dialogue" / "tests"), "-v",
    ], root, output, stage_timeout)
    report["results"]["core-bridge"] = run_stage("core-bridge", [
        sys.executable, "-B", "-m", "unittest", "discover", "-s",
        str(IOS_ROOT / "core_bridge" / "tests"), "-v",
    ], root, output, stage_timeout)
    report["results"]["renderer-python"] = run_stage("renderer-python", [
        sys.executable, "-B", "-m", "unittest", "discover", "-s",
        str(IOS_ROOT / "scripts" / "tests"), "-v",
    ], root, output, stage_timeout)
    node = shutil.which("node")
    if node:
        try:
            report["toolchains"]["node"] = capture([node, "--version"], root)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            report["toolchains"]["node_error"] = str(error)
        report["results"]["renderer-node"] = run_stage("renderer-node", [
            node, "--test", str(IOS_ROOT / "renderer" / "tests" / "host.test.cjs"),
        ], root, output, stage_timeout)
        report["results"]["renderer-browser"] = run_stage("renderer-browser", [
            sys.executable, "-B", str(IOS_ROOT / "scripts" / "renderer_browser_checks.py"),
            "--output", str(output / "renderer-browser"),
        ], root, output, stage_timeout)
    else:
        for name in ("renderer-node", "renderer-browser"):
            report["results"][name] = blocked("Node.js unavailable on this host.")

    swift = shutil.which("swift")
    if swift:
        try:
            report["toolchains"]["swift"] = capture([swift, "--version"], root)
            package_command = [
                swift, "test", "--package-path", str(IOS_ROOT / "Packages" / "AetheriaPreview"),
                "--scratch-path", str(output / "swift-build"),
                "--cache-path", str(output / "swift-cache"),
                "--config-path", str(output / "swift-config"),
                "--security-path", str(output / "swift-security"),
            ]
            if args.swift_build_system:
                package_command.extend(["--build-system", args.swift_build_system])
            report["results"]["swift-package"] = run_stage(
                "swift-package", package_command, root, output, stage_timeout)
            network_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "core_network_checks.py"),
                               "--output", str(output / "core-network")]
            if args.swift_build_system:
                network_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["core-network"] = run_stage(
                "core-network", network_command, root, output, stage_timeout)
            history_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "history_network_checks.py"),
                               "--output", str(output / "history-network")]
            if args.swift_build_system:
                history_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["history-network"] = run_stage(
                "history-network", history_command, root, output, stage_timeout)
            search_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "search_network_checks.py"),
                              "--output", str(output / "search-network")]
            if args.swift_build_system:
                search_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["search-network"] = run_stage(
                "search-network", search_command, root, output, stage_timeout)
            conversation_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "conversation_network_checks.py"),
                                    "--output", str(output / "conversation-network")]
            if args.swift_build_system:
                conversation_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["conversation-network"] = run_stage(
                "conversation-network", conversation_command, root, output, stage_timeout)
            management_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "management_network_checks.py"),
                                  "--output", str(output / "management-network")]
            if args.swift_build_system:
                management_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["management-network"] = run_stage(
                "management-network", management_command, root, output, stage_timeout)
            reset_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "reset_network_checks.py"),
                             "--output", str(output / "reset-network")]
            if args.swift_build_system:
                reset_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["reset-network"] = run_stage(
                "reset-network", reset_command, root, output, stage_timeout)
            role_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "role_network_checks.py"),
                             "--output", str(output / "role-network")]
            if args.swift_build_system:
                role_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["role-network"] = run_stage(
                "role-network", role_command, root, output, stage_timeout)
            memory_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "memory_network_checks.py"),
                             "--output", str(output / "memory-network")]
            if args.swift_build_system:
                memory_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["memory-network"] = run_stage(
                "memory-network", memory_command, root, output, stage_timeout)
            persona_command = [sys.executable, "-B", str(IOS_ROOT / "scripts" / "persona_network_checks.py"),
                             "--output", str(output / "persona-network")]
            if args.swift_build_system:
                persona_command.extend(["--swift-build-system", args.swift_build_system])
            report["results"]["persona-network"] = run_stage(
                "persona-network", persona_command, root, output, stage_timeout)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            report["results"]["swift-package"] = blocked(str(error))
            report["results"]["core-network"] = blocked(str(error))
            report["results"]["history-network"] = blocked(str(error))
            report["results"]["search-network"] = blocked(str(error))
            report["results"]["conversation-network"] = blocked(str(error))
            report["results"]["management-network"] = blocked(str(error))
            report["results"]["reset-network"] = blocked(str(error))
            report["results"]["role-network"] = blocked(str(error))
            report["results"]["memory-network"] = blocked(str(error))
            report["results"]["persona-network"] = blocked(str(error))
    else:
        report["results"]["swift-package"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["core-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["history-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["search-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["conversation-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["management-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["reset-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["role-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["memory-network"] = blocked("Swift toolchain unavailable on this host.")
        report["results"]["persona-network"] = blocked("Swift toolchain unavailable on this host.")

    xcodebuild = shutil.which("xcodebuild")
    xcrun = shutil.which("xcrun")
    if platform.system() != "Darwin" or not xcodebuild or not xcrun:
        reason = "Simulator checks require macOS, Xcode and an installed iPhone Simulator runtime."
        report["results"]["simulator-build"] = blocked(reason)
        report["results"]["simulator-ui-tests"] = blocked(reason)
    else:
        try:
            report["toolchains"]["xcode"] = capture([xcodebuild, "-version"], root)
            devices = json.loads(capture([xcrun, "simctl", "list", "devices", "available", "--json"], root))
            runtimes = json.loads(capture([xcrun, "simctl", "list", "runtimes", "--json"], root))
            simulator = select_simulator(devices, runtimes, args.simulator_id)
            report["simulator"] = simulator
            derived_data = output / "DerivedData"
            # Keep both stages in the same evidence directory even if Xcode uses custom build locations.
            common = [
                xcodebuild, "-project", str(IOS_ROOT / "AetheriaPreview.xcodeproj"),
                "-scheme", "AetheriaPreview", "-configuration", "Debug",
                "-destination", f"platform=iOS Simulator,id={simulator['id']}",
                "-destination-timeout", "60", "-derivedDataPath", str(derived_data),
                f"OBJROOT={derived_data / 'Build' / 'Intermediates.noindex'}",
                f"SYMROOT={derived_data / 'Build' / 'Products'}",
                "CODE_SIGNING_ALLOWED=NO",
            ]
            report["results"]["simulator-build"] = run_stage(
                "simulator-build", common + ["build-for-testing"], root, output, stage_timeout)
            if report["results"]["simulator-build"]["status"] == "passed":
                # Xcode's generated test-run file supplies every built-product
                # path. Inject short-lived fixture configuration only into its
                # runner; URLs/tokens never enter summary/log command values.
                report["renderer_runtime"] = {
                    "source": "synthetic", "faults": ["none", "load-failed"],
                    "transport": "simulator-ipv4-loopback",
                }
                report["core_runtime"] = {
                    "source": "independent-m0-host-core", "adapter": "mock",
                    "faults": ["none", "drop-first-submit-response"],
                    "audit": "core-runtime/summary.json",
                }
                report["history_runtime"] = {
                    "source": "independent-m0-host-core", "adapter": "mock",
                    "seed_operations": 23, "explicit_ui_operations": 2,
                    "audit": "history-runtime/summary.json",
                    "native_receipts": "require UI XCResult attachment export and reconciliation",
                }
                report["search_runtime"] = {
                    "source": "independent-m0-host-core", "adapter": "mock",
                    "seed_operations": 70, "explicit_ui_operations": 2,
                    "audit": "search-runtime/summary.json", "oracle": "search-runtime/search-oracle.json",
                    "native_receipts": "require UI XCResult attachment export and reconciliation",
                }
                report["conversation_runtime"] = {
                    "source": "independent-m0-host-core", "adapter": "mock",
                    "faults": ["none", "drop-first-ui-submit-response"],
                    "active_conversations_per_bridge": 18,
                    "seed_operations_per_bridge": 2, "explicit_ui_operations": [2, 1],
                    "audit": "conversation-runtime/summary.json",
                    "native_receipts": "require UI XCResult attachment export and reconciliation",
                }
                with ExitStack() as stack:
                    values = stack.enter_context(synthetic_bridges())
                    core_values = stack.enter_context(core_bridges(output / "core-runtime"))
                    history_values = stack.enter_context(history_bridge(output / "history-runtime"))
                    search_values = stack.enter_context(search_bridge(output / "search-runtime"))
                    conversation_values = stack.enter_context(conversation_bridges(output / "conversation-runtime"))
                    management_values = stack.enter_context(management_bridge(output / "management-runtime"))
                    reset_values = stack.enter_context(reset_native_bridge(output / "reset-runtime"))
                    role_values = stack.enter_context(role_native_bridge(output / "role-runtime"))
                    memory_values = stack.enter_context(memory_native_bridge(output / "memory-runtime"))
                    persona_values = stack.enter_context(persona_native_bridge(output / "persona-runtime"))
                    workspace_values = stack.enter_context(workspace_native_bridge(output / "integrated-workspace"))
                    test_run = stack.enter_context(renderer_test_run(
                        derived_data / "Build" / "Products", {
                            **values, **core_values, **history_values, **search_values, **conversation_values,
                            **management_values, **reset_values, **role_values, **memory_values, **persona_values,
                            **workspace_values}))
                    report["results"]["simulator-ui-tests"] = run_stage("simulator-ui-tests", [
                        xcodebuild, "-xctestrun", str(test_run),
                        "-destination", f"platform=iOS Simulator,id={simulator['id']}",
                        "-destination-timeout", "60", "-parallel-testing-enabled", "NO",
                        "-only-testing:AetheriaPreviewUITests/PreviewSmokeTests",
                        "-resultBundlePath", str(output / "ui-tests.xcresult"),
                        "test-without-building",
                    ], root, output, ui_timeout)
                if report["results"]["simulator-ui-tests"]["status"] == "passed":
                    attachments = output / "ui-attachments"
                    capture([xcrun, "xcresulttool", "export", "attachments", "--path", str(output / "ui-tests.xcresult"),
                             "--output-path", str(attachments)], root, timeout=180)
                    verify_management_native(output / "management-runtime", attachments, output / "management-runtime")
                    ui_summary = json.loads(capture([xcrun, "xcresulttool", "get", "test-results", "summary",
                        "--path", str(output / "ui-tests.xcresult")], root, timeout=60))
                    if ui_summary["skippedTests"] or ui_summary["failedTests"] or ui_summary["passedTests"] < 31:
                        raise ValueError("Formal native suite omitted a required test or failed")
                    (output / "xcresult-summary.json").write_text(json.dumps(ui_summary, indent=2) + "\n")
                    probe_path = output / "reset-network" / "probe-result.json"
                    independent = json.loads(probe_path.read_text()) if probe_path.is_file() else None
                    verify_reset_native(output / "reset-runtime", attachments, independent)
                    role_probe = output / "role-network" / "probe-result.json"
                    verify_role_native(output / "role-runtime", attachments,
                                       json.loads(role_probe.read_text()) if role_probe.is_file() else None)
                    report["role_runtime"] = {"joined": "role-runtime/joined.json"}
                    memory_probe = output / "memory-network" / "probe-result.json"
                    verify_memory_native(output / "memory-runtime", attachments,
                                       json.loads(memory_probe.read_text()) if memory_probe.is_file() else None)
                    report["memory_runtime"] = {"joined": "memory-runtime/joined.json"}
                    persona_probe = output / "persona-network" / "probe-result.json"
                    verify_persona_native(output / "persona-runtime", attachments,
                                       json.loads(persona_probe.read_text()) if persona_probe.is_file() else None)
                    report["persona_runtime"] = {"joined": "persona-runtime/joined.json"}
                    profiles = verify_ordinary_profiles(output)
                    workspace = verify_workspace(output / "integrated-workspace", attachments)
                    if workspace["bridge_id"] in {profile["bridge_id"] for profile in profiles.values()}:
                        raise ValueError("Integrated workspace must use its own Core fixture")
                    report["workspace_runtime"] = {"joined": "integrated-workspace/joined.json"}
                    existing = verify_existing(output, attachments)
                    (output / "existing-native-joined.json").write_text(
                        json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                    report["reset_runtime"] = {"joined": "reset-runtime/reset-joined.json"}
                    report["existing_native_receipts"] = "existing-native-joined.json"
                    report["management_runtime"] = {"joined": "management-runtime/management-joined.json"}
                report["renderer_runtime"].update({
                    "bridges_closed": True,
                    "runtime_test_file_removed": True,
                })
                report["core_runtime"].update({"evidence_verified": True, "cleanup_verified": True})
                report["history_runtime"].update({"evidence_verified": True, "cleanup_verified": True})
                report["search_runtime"].update({"evidence_verified": True, "cleanup_verified": True})
                report["conversation_runtime"].update({"evidence_verified": True, "cleanup_verified": True})
            else:
                report["results"]["simulator-ui-tests"] = blocked("Simulator build did not pass.")
        except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, StopIteration) as error:
            reason = str(error)
            # Retain an already completed build result if fixture/UI setup fails.
            for name in ("simulator-build", "simulator-ui-tests"):
                if report["results"][name].get("reason") == "Not started.":
                    report["results"][name] = blocked(reason)
            if "renderer_runtime" in report:
                report["renderer_runtime"]["error"] = reason
                if "core_runtime" in report:
                    report["core_runtime"]["error"] = reason
                if "history_runtime" in report:
                    report["history_runtime"]["error"] = reason
                if "search_runtime" in report:
                    report["search_runtime"]["error"] = reason
                if "conversation_runtime" in report:
                    report["conversation_runtime"]["error"] = reason
                ui_result = report["results"]["simulator-ui-tests"]
                if ui_result["status"] == "passed":
                    # The xcodebuild invocation completed, but its surrounding
                    # fixture lifetime did not. Keep its command/exit code while
                    # failing the complete stage instead of reporting a clean run.
                    ui_result["status"] = "failed"
                    ui_result["reason"] = f"Client fixture evidence or cleanup failed: {reason}"
                    ui_result["cleanup_error"] = reason
                elif ui_result.get("command"):
                    # Preserve an already failed/blocked invocation and its reason.
                    ui_result["cleanup_error"] = reason

    try:
        end = checkout(root)
        report["final_checkout"] = end
        report["clean_commit"] = start == end and not start["dirty"]
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        report["final_checkout"] = {"error": str(error)}
        report["clean_commit"] = False
    report["finished_at"] = utc_now()
    (output / "summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, result in report["results"].items():
        print(f"{name}: {result['status']}, exit={result['exit_code']}, {result.get('reason', '')}")
    print(f"clean_commit: {report['clean_commit']}; summary: {output / 'summary.json'}")
    if any(result["status"] == "blocked" for result in report["results"].values()):
        return 2
    return int(not report["clean_commit"] or any(result["status"] != "passed" for result in report["results"].values()))


if __name__ == "__main__":
    sys.exit(main())

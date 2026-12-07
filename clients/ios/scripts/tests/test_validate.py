"""Exercise the complete validation entry point with synthetic tool outcomes."""

from contextlib import contextmanager, ExitStack, nullcontext, redirect_stdout
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import validate


class ValidationStageLifetimeTests(unittest.TestCase):
    def run_validation(self, *, bridge_cleanup_error=False, run_cleanup_error=False,
                       run_setup_error=False, core_cleanup_error=False, history_cleanup_error=False,
                       search_cleanup_error=False, conversation_cleanup_error=False, management_join_error=False,
                       ui_status="passed", build_status="passed", reset_join_error=False, memory_join_error=False):
        repository = Path(__file__).resolve().parents[4]
        events = []
        invocations = {}
        runtime_id = "com.apple.CoreSimulator.SimRuntime.iOS-26-5"

        def capture(command, *_args, **_kwargs):
            if command == ["git", "rev-parse", "--show-toplevel"]:
                return str(repository)
            if "test-results" in command:
                return json.dumps({"skippedTests": 0, "failedTests": 0, "passedTests": 31})
            if "devices" in command:
                return json.dumps({"devices": {runtime_id: [{
                    "udid": "synthetic-simulator", "name": "iPhone fixture",
                    "state": "Booted", "isAvailable": True,
                    "deviceTypeIdentifier": "com.apple.CoreSimulator.SimDeviceType.iPhone-fixture",
                }]}})
            if "runtimes" in command:
                return json.dumps({"runtimes": [{
                    "identifier": runtime_id, "version": "26.5", "isAvailable": True,
                }]})
            return "synthetic tool version"

        def run_stage(name, command, *_args):
            status = ui_status if name == "simulator-ui-tests" else (
                build_status if name == "simulator-build" else "passed"
            )
            result = {"status": status, "exit_code": 0 if status == "passed" else 65,
                      "command": list(command), "log": name + ".log"}
            if status != "passed":
                result["reason"] = "synthetic invocation failure"
            invocations[name] = copy.deepcopy(result)
            return result

        @contextmanager
        def bridges():
            events.append("bridges-entered")
            try:
                yield {"AETHERIA_RENDERER_URL": "synthetic-success-url",
                       "AETHERIA_RENDERER_FAILURE_URL": "synthetic-failure-url"}
            finally:
                events.append("bridges-closed")
                if bridge_cleanup_error:
                    raise OSError("synthetic bridge cleanup failure")

        @contextmanager
        def cores(_output):
            events.append("cores-entered")
            try:
                yield {"AETHERIA_CORE_CONFIG": "synthetic-core-config",
                       "AETHERIA_CORE_DROP_CONFIG": "synthetic-drop-config"}
            finally:
                events.append("cores-closed")
                if core_cleanup_error:
                    raise RuntimeError("synthetic Core ledger evidence failure")

        @contextmanager
        def history(_output):
            events.append("history-entered")
            try:
                yield {"AETHERIA_CORE_HISTORY_CONFIG": "synthetic-history-config"}
            finally:
                events.append("history-closed")
                if history_cleanup_error:
                    raise RuntimeError("synthetic history ledger evidence failure")

        @contextmanager
        def search(_output):
            events.append("search-entered")
            try:
                yield {"AETHERIA_CORE_SEARCH_CONFIG": "synthetic-search-config"}
            finally:
                events.append("search-closed")
                if search_cleanup_error:
                    raise RuntimeError("synthetic search ledger evidence failure")

        @contextmanager
        def conversations(_output):
            events.append("conversations-entered")
            try:
                yield {"AETHERIA_CORE_CONVERSATIONS_CONFIG": "synthetic-conversations-config",
                       "AETHERIA_CORE_CONVERSATIONS_DROP_CONFIG": "synthetic-conversations-drop-config",
                       "AETHERIA_CORE_CONVERSATIONS_FIXTURE": "synthetic-conversations-fixture",
                       "AETHERIA_CORE_CONVERSATIONS_DROP_FIXTURE": "synthetic-conversations-drop-fixture"}
            finally:
                events.append("conversations-closed")
                if conversation_cleanup_error:
                    raise RuntimeError("synthetic conversations ledger evidence failure")

        @contextmanager
        def management(_output):
            events.append("management-entered")
            try:
                yield {"AETHERIA_CORE_MANAGEMENT_CONFIG": "synthetic-management-config",
                       "AETHERIA_CORE_MANAGEMENT_FIXTURE": "synthetic-management-fixture"}
            finally:
                events.append("management-closed")

        def verify_management(runtime, exported, output):
            self.assertEqual(runtime, output)
            self.assertEqual(runtime.parent, exported.parent)
            if management_join_error:
                raise ValueError("synthetic management attachment mismatch")

        @contextmanager
        def reset(_output):
            yield {"AETHERIA_CORE_RESET_CONFIG": "synthetic-reset-config",
                   "AETHERIA_CORE_RESET_FIXTURE": "synthetic-reset-fixture"}

        def verify_reset(runtime, exported, independent):
            self.assertEqual(runtime.parent, exported.parent)
            self.assertIsNone(independent)
            if reset_join_error:
                raise ValueError("synthetic reset attachment mismatch")

        @contextmanager
        def memory(_output):
            yield {"AETHERIA_CORE_MEMORY_CONFIG": "synthetic-memory-config",
                   "AETHERIA_CORE_MEMORY_FIXTURE": "synthetic-memory-fixture"}

        def verify_memory(runtime, exported, independent):
            self.assertEqual(runtime.parent, exported.parent)
            if memory_join_error:
                raise ValueError("synthetic memory attachment mismatch")

        @contextmanager
        def test_run(products, _values):
            self.assertIn("AETHERIA_CORE_MEMORY_FIXTURE", _values)
            self.assertIn("AETHERIA_CORE_MEMORY_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_DROP_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_HISTORY_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_SEARCH_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_CONVERSATIONS_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_CONVERSATIONS_DROP_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_CONVERSATIONS_FIXTURE", _values)
            self.assertIn("AETHERIA_CORE_CONVERSATIONS_DROP_FIXTURE", _values)
            self.assertIn("AETHERIA_CORE_MANAGEMENT_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_MANAGEMENT_FIXTURE", _values)
            self.assertIn("AETHERIA_CORE_RESET_CONFIG", _values)
            self.assertIn("AETHERIA_CORE_RESET_FIXTURE", _values)
            events.append("test-run-setup")
            if run_setup_error:
                raise ValueError("synthetic test-run setup failure")
            try:
                yield Path(products) / "ios02-runtime-synthetic.xctestrun"
            finally:
                events.append("test-run-removed")
                if run_cleanup_error:
                    raise OSError("synthetic test-run cleanup failure")

        with tempfile.TemporaryDirectory(prefix="ios-validation-tests-") as directory:
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(sys, "argv", [
                    "validate.py", "--output-parent", directory,
                    "--simulator-id", "synthetic-simulator",
                ]))
                stack.enter_context(mock.patch.object(validate, "capture", side_effect=capture))
                stack.enter_context(mock.patch.object(validate, "checkout", return_value={
                    "head": "a" * 40, "dirty": False,
                }))
                stack.enter_context(mock.patch.object(validate.shutil, "which", side_effect=(
                    lambda name: "/synthetic-tools/" + name
                )))
                stack.enter_context(mock.patch.object(validate.platform, "system", return_value="Darwin"))
                stack.enter_context(mock.patch.object(validate, "run_stage", side_effect=run_stage))
                stack.enter_context(mock.patch.object(validate, "synthetic_bridges", bridges))
                stack.enter_context(mock.patch.object(validate, "core_bridges", cores))
                stack.enter_context(mock.patch.object(validate, "history_bridge", history))
                stack.enter_context(mock.patch.object(validate, "search_bridge", search))
                stack.enter_context(mock.patch.object(validate, "conversation_bridges", conversations))
                stack.enter_context(mock.patch.object(validate, "management_bridge", management))
                stack.enter_context(mock.patch.object(validate, "verify_management_native", verify_management))
                stack.enter_context(mock.patch.object(validate, "reset_native_bridge", reset))
                stack.enter_context(mock.patch.object(validate, "verify_reset_native", verify_reset))
                stack.enter_context(mock.patch.object(validate, "role_native_bridge", reset))
                stack.enter_context(mock.patch.object(validate, "verify_role_native", return_value={}))
                stack.enter_context(mock.patch.object(validate, "persona_native_bridge", memory))
                stack.enter_context(mock.patch.object(validate, "verify_persona_native", return_value={}))
                stack.enter_context(mock.patch.object(validate, "verify_ordinary_profiles", return_value={}))
                stack.enter_context(mock.patch.object(validate, "workspace_native_bridge", return_value=nullcontext({})))
                stack.enter_context(mock.patch.object(validate, "verify_workspace", return_value={"bridge_id": "workspace"}))
                stack.enter_context(mock.patch.object(validate, "memory_native_bridge", memory))
                stack.enter_context(mock.patch.object(validate, "verify_memory_native", verify_memory))
                stack.enter_context(mock.patch.object(validate, "verify_existing", return_value={}))
                stack.enter_context(mock.patch.object(validate, "renderer_test_run", test_run))
                stack.enter_context(redirect_stdout(io.StringIO()))
                exit_code = validate.main()
            summaries = list(Path(directory).glob("u-aetheria-ios-*/summary.json"))
            self.assertEqual(len(summaries), 1)
            report = json.loads(summaries[0].read_text())
        return exit_code, report, invocations, events

    def assert_cleanup_failure(self, keyword, **arguments):
        exit_code, report, invocations, events = self.run_validation(**arguments)
        self.assertEqual(exit_code, 1)
        self.assertTrue(report["clean_commit"])
        self.assertEqual(report["results"]["simulator-build"], invocations["simulator-build"])
        actual = report["results"]["simulator-ui-tests"]
        self.assertEqual(actual["status"], "failed")
        self.assertEqual(actual["exit_code"], 0)
        self.assertEqual(actual["command"], invocations["simulator-ui-tests"]["command"])
        self.assertIn(keyword, actual["reason"])
        self.assertIn(keyword, actual["cleanup_error"])
        self.assertIn(keyword, report["renderer_runtime"]["error"])
        self.assertNotEqual(report["renderer_runtime"].get("bridges_closed"), True)
        self.assertEqual(events[-1], "bridges-closed")

    def test_ui_success_followed_by_bridge_cleanup_error_fails_complete_stage(self):
        self.assert_cleanup_failure("bridge cleanup failure", bridge_cleanup_error=True)

    def test_ui_success_followed_by_runtime_file_cleanup_error_fails_complete_stage(self):
        self.assert_cleanup_failure("test-run cleanup failure", run_cleanup_error=True)

    def test_ui_success_with_invalid_core_ledger_evidence_fails_complete_stage(self):
        self.assert_cleanup_failure("Core ledger evidence failure", core_cleanup_error=True)

    def test_ui_success_with_invalid_history_ledger_evidence_fails_complete_stage(self):
        self.assert_cleanup_failure("history ledger evidence failure", history_cleanup_error=True)

    def test_ui_success_with_invalid_search_ledger_evidence_fails_complete_stage(self):
        self.assert_cleanup_failure("search ledger evidence failure", search_cleanup_error=True)

    def test_ui_success_with_invalid_conversation_ledger_evidence_fails_complete_stage(self):
        self.assert_cleanup_failure("conversations ledger evidence failure", conversation_cleanup_error=True)

    def test_management_attachment_mismatch_fails_complete_stage(self):
        self.assert_cleanup_failure("management attachment mismatch", management_join_error=True)

    def test_reset_attachment_mismatch_fails_complete_stage(self):
        self.assert_cleanup_failure("reset attachment mismatch", reset_join_error=True)

    def test_memory_attachment_mismatch_fails_complete_stage(self):
        self.assert_cleanup_failure("memory attachment mismatch", memory_join_error=True)

    def test_normal_ui_and_cleanup_pass_every_required_stage(self):
        exit_code, report, invocations, events = self.run_validation()
        self.assertEqual(exit_code, 0)
        self.assertEqual(set(invocations), set(validate.STAGES))
        self.assertEqual(report["results"], invocations)
        self.assertTrue(report["renderer_runtime"]["bridges_closed"])
        self.assertTrue(report["renderer_runtime"]["runtime_test_file_removed"])
        self.assertTrue(report["core_runtime"]["evidence_verified"])
        self.assertTrue(report["history_runtime"]["evidence_verified"])
        self.assertTrue(report["search_runtime"]["evidence_verified"])
        self.assertTrue(report["conversation_runtime"]["evidence_verified"])
        self.assertEqual(list(invocations).index("memory-network"), list(invocations).index("role-network") + 1)
        self.assertIn("history-network", invocations)
        self.assertIn("search-network", invocations)
        self.assertEqual(list(invocations).index("search-network"), list(invocations).index("history-network") + 1)
        self.assertEqual(list(invocations).index("conversation-network"), list(invocations).index("search-network") + 1)
        self.assertEqual(list(invocations).index("reset-network"), list(invocations).index("management-network") + 1)
        self.assertNotIn("error", report["renderer_runtime"])
        self.assertEqual(events, ["bridges-entered", "cores-entered", "history-entered", "search-entered",
                                  "conversations-entered", "management-entered", "test-run-setup", "test-run-removed", "management-closed",
                                  "conversations-closed", "search-closed", "history-closed",
                                  "cores-closed", "bridges-closed"])

    def test_ui_setup_failure_preserves_successful_build_and_blocks_unrun_ui(self):
        exit_code, report, invocations, events = self.run_validation(run_setup_error=True)
        self.assertEqual(exit_code, 2)
        self.assertEqual(report["results"]["simulator-build"], invocations["simulator-build"])
        self.assertNotIn("simulator-ui-tests", invocations)
        ui = report["results"]["simulator-ui-tests"]
        self.assertEqual(ui["status"], "blocked")
        self.assertIsNone(ui["exit_code"])
        self.assertIn("test-run setup failure", ui["reason"])
        self.assertNotIn("cleanup_error", ui)
        self.assertIn("test-run setup failure", report["renderer_runtime"]["error"])
        self.assertEqual(events[-1], "bridges-closed")

    def test_cleanup_error_retains_an_already_failed_ui_invocation(self):
        exit_code, report, invocations, _events = self.run_validation(
            ui_status="failed", bridge_cleanup_error=True,
        )
        self.assertEqual(exit_code, 1)
        ui = report["results"]["simulator-ui-tests"]
        original = invocations["simulator-ui-tests"]
        for key, value in original.items():
            self.assertEqual(ui[key], value)
        self.assertEqual(ui["exit_code"], 65)
        self.assertIn("bridge cleanup failure", ui["cleanup_error"])
        self.assertEqual(report["results"]["simulator-build"], invocations["simulator-build"])

    def test_failed_build_is_not_replaced_and_does_not_start_ui_fixtures(self):
        exit_code, report, invocations, events = self.run_validation(build_status="failed")
        self.assertEqual(exit_code, 2)
        self.assertEqual(report["results"]["simulator-build"], invocations["simulator-build"])
        self.assertEqual(report["results"]["simulator-build"]["exit_code"], 65)
        self.assertEqual(report["results"]["simulator-ui-tests"]["status"], "blocked")
        self.assertNotIn("simulator-ui-tests", invocations)
        self.assertNotIn("renderer_runtime", report)
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()

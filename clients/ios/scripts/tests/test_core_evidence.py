"""Acceptance must reject UI-only success, repeated POSTs and mismatched ledgers."""

import copy
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_test_support import verify_core_audit, verify_probe_records
from core_network_checks import run_owned_process


def evidence():
    records, audits = [], []
    for dropped in (False, True):
        scenarios = ["lost-submit-response"] if dropped else ["normal", "cancel", "recovery"]
        audit = {"host_started": True, "core_ready": True, "operation_ids_unique": True,
                 "all_operations_in_scope": True, "admitted_requests_match_ledger": True,
                 "successful_posts_match_ledger": True, "history_matches_operations": True,
                 "requests_truncated": False,
                 "operation_count": len(scenarios), "admissions": [], "submissions_per_operation": {},
                 "submit_response_dropped": dropped, "operations": [], "history": [],
                 "core_generations": ["generation-fixture"],
                 "cleanup": {key: True for key in ("http_closed", "host_stopped", "core_processes_stopped", "private_state_removed")}}
        for scenario in scenarios:
            operation = "operation-" + scenario
            completed = scenario in ("normal", "lost-submit-response")
            text, response = scenario, "mock reply" if completed else None
            digest = lambda value: hashlib.sha256(value.encode()).hexdigest() if value is not None else None
            records.append({"scenario": scenario, "operation": operation, "turn_id": "turn-" + scenario,
                            "core_generation": "generation-fixture", "submission_count": 1,
                            "submitted_text": text, "response": response})
            audit["operations"].append({"id": operation, "turn_id": "turn-" + scenario,
                                        "input_sha256": digest(text), "response_sha256": digest(response),
                                        "turn_state": "completed" if completed else "cancelled"})
            audit["admissions"].append({"operation": operation})
            audit["submissions_per_operation"][operation] = 1
            audit["history"].append({"operation": operation, "kind": "user", "content_sha256": digest(text)})
            if completed:
                audit["history"].append({"operation": operation, "kind": "assistant", "content_sha256": digest(response)})
        audits.append(audit)
    return records, audits


class CoreEvidenceTests(unittest.TestCase):
    def test_timeout_reaps_owned_parent_and_child_without_stopping_other_process(self):
        parent_program = r'''
import json, os, signal, subprocess, sys, time
from pathlib import Path
root = Path(sys.argv[1])
child = subprocess.Popen([sys.executable, "-c",
    "from pathlib import Path; import os, sys, time; "
    "Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)",
    str(root / "child-ready")])
def finish(signum, frame):
    child.wait(timeout=2)  # The runner must signal the child, not only this parent.
    raise SystemExit(0)
signal.signal(signal.SIGTERM, finish)
while not (root / "child-ready").exists():
    time.sleep(0.01)
(root / "pids.json").write_text(json.dumps([os.getpid(), child.pid]))
while True:
    time.sleep(0.1)
'''
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                     start_new_session=True)
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "pids.json"
            try:
                with (Path(directory) / "process.log").open("w") as stream:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        run_owned_process([sys.executable, "-c", parent_program, directory],
                                          cwd=directory, env=os.environ.copy(),
                                          stdout=stream, timeout=1)
                self.assertTrue(pid_file.exists(), "Both real processes must start before timeout")
                parent_pid, child_pid = json.loads(pid_file.read_text())
                for pid in (parent_pid, child_pid):
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)
                self.assertIsNone(unrelated.poll())
            finally:
                if pid_file.exists():
                    parent_pid, _ = json.loads(pid_file.read_text())
                    try:
                        os.killpg(parent_pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                unrelated.terminate()
                unrelated.wait(timeout=3)

    def test_matching_swift_and_independent_ledger_records_pass(self):
        records, audits = evidence()
        for audit, count, dropped in zip(audits, (3, 1), (False, True)):
            verify_core_audit(audit, expected_submissions=count, dropped=dropped)
        verify_probe_records(records, audits)

    def test_idempotent_ledger_does_not_hide_a_second_submit(self):
        _, audits = evidence()
        audit = audits[0]
        audit["admissions"].append(copy.deepcopy(audit["admissions"][0]))
        audit["submissions_per_operation"]["operation-normal"] = 2
        with self.assertRaisesRegex(RuntimeError, "missing or repeated"):
            verify_core_audit(audit, expected_submissions=3)

    def test_no_actual_core_or_bad_cleanup_cannot_pass(self):
        for field in ("core_ready", "host_started", "private_state_removed", "http_closed"):
            with self.subTest(field=field):
                _, audits = evidence()
                target = audits[0] if field in audits[0] else audits[0]["cleanup"]
                target[field] = False
                with self.assertRaises(RuntimeError):
                    verify_core_audit(audits[0], expected_submissions=3)

    def test_ui_text_and_generation_must_match_actual_authority(self):
        for field in ("response", "submitted_text", "core_generation", "turn_id"):
            with self.subTest(field=field):
                records, audits = evidence()
                records[0][field] = "different"
                with self.assertRaises(RuntimeError):
                    verify_probe_records(records, audits)

    def test_missing_or_duplicate_history_message_is_rejected(self):
        for duplicate in (False, True):
            records, audits = evidence()
            if duplicate:
                audits[0]["history"].append(copy.deepcopy(audits[0]["history"][0]))
            else:
                audits[0]["history"].pop(0)
            with self.assertRaisesRegex(RuntimeError, "exactly one"):
                verify_probe_records(records, audits)

    def test_claimed_lost_response_requires_actual_fault_record(self):
        _, audits = evidence()
        audits[1]["submit_response_dropped"] = False
        with self.assertRaisesRegex(RuntimeError, "response-loss"):
            verify_core_audit(audits[1], expected_submissions=1, dropped=True)

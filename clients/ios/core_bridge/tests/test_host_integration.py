"""Real loopback HTTP -> private Unix socket -> Host/Core -> SQLite acceptance.

Every test starts actual processes in a new synthetic profile. A platform unable
to bind the private Unix socket fails explicitly; no fake or skip replaces it.
"""

import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import tempfile
import time
import unittest
import uuid

from clients.ios.core_bridge import CoreBridge


class HostIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios04-host-test-")
        self.addCleanup(self.directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.directory.name))
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        self.session = self.request("/ios04/session")[1]
        self.common = {k: self.session[k] for k in ("bridge_id", "core_generation", "character_id", "conversation_id")}
        self.operation = uuid.uuid4().hex

    def request(self, path, body=None, *, config=None):
        config = config or self.config
        connection = http.client.HTTPConnection("127.0.0.1", int(config["base_url"].rsplit(":", 1)[1]), timeout=8)
        data = json.dumps(body).encode() if body is not None else None
        try:
            connection.request("POST" if body is not None else "GET", path, data,
                               {"Authorization": "Bearer " + config["token"], "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def submit(self, text="hello", operation=None):
        return self.request("/ios04/submit", {**self.common, "operation": operation or self.operation, "text": text})

    def snapshot(self, operation=None):
        return self.request("/ios04/snapshot", {**self.common, "operation": operation or self.operation})

    def poll(self, function, predicate):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            result = function()
            if predicate(result):
                return result
            time.sleep(0.03)
        self.fail("Real Core did not reach the required state")

    def test_real_core_completion_is_persisted_and_matches_request(self):
        status, first = self.submit("IOS-04 real Core synthetic request")
        self.assertEqual(status, 200)
        status, final = self.poll(self.snapshot, lambda r: r[0] == 200 and r[1]["operation"]["turn_state"] == "completed")
        self.assertEqual(final["operation"]["id"], self.operation)
        self.assertEqual(final["operation"]["turn_id"], first["operation"]["turn_id"])
        self.assertEqual(final["operation"]["response"], "mock reply")
        self.assertIsNone(final["prefix"])
        audit = self.bridge.audit()
        self.assertTrue(audit["host_started"] and audit["core_ready"])
        self.assertEqual(audit["operation_count"], 1)
        self.assertTrue(audit["operation_ids_unique"] and audit["all_operations_in_scope"]
                        and audit["admitted_requests_match_ledger"] and audit["successful_posts_match_ledger"]
                        and audit["history_matches_operations"])
        self.assertEqual(audit["messages_per_operation"], {self.operation: {"user": 1, "assistant": 1}})
        self.assertEqual(audit["submissions_per_operation"], {self.operation: 1})
        self.assertEqual([h["kind"] for h in audit["history"] if h["kind"] in ("user", "assistant")],
                         ["user", "assistant"])
        self.assertEqual(audit["operations"][0]["response_sha256"], hashlib.sha256(b"mock reply").hexdigest())
        encoded = json.dumps(audit)
        self.assertNotIn(self.config["token"], encoded)
        self.assertNotIn("IOS-04 real Core synthetic request", encoded)

    def test_real_core_duplicate_identity_does_not_create_second_operation(self):
        self.assertEqual(self.submit()[0], 200)
        self.assertEqual(self.submit()[0], 200)
        self.assertEqual(self.submit("changed payload")[0], 409)
        self.poll(self.snapshot, lambda r: r[1]["operation"]["turn_state"] == "completed")
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 1)
        self.assertEqual(audit["submissions_per_operation"], {self.operation: 2})
        self.assertEqual(len([h for h in audit["history"] if h["kind"] == "user"]), 1)

    def test_real_core_prefix_and_cancel_receipt_have_no_fake_operation(self):
        self.assertEqual(self.submit("hold")[0], 200)
        _, running = self.poll(self.snapshot, lambda r: r[0] == 200 and r[1]["prefix"] is not None)
        self.assertEqual(running["prefix"], {"text": "mock", "cursor": 4})
        self.assertIsNone(running["operation"]["response"])
        status, cancelled = self.request("/ios04/cancel", {**self.common, "operation": self.operation})
        self.assertEqual(status, 200)
        self.assertIs(cancelled["accepted"], True)
        self.assertEqual(cancelled["operation"]["id"], self.operation)
        self.assertNotIn("cancellation_id", cancelled)
        _, final = self.poll(self.snapshot, lambda r: r[1]["operation"]["turn_state"] == "cancelled")
        self.assertIsNone(final["prefix"])
        self.assertIsNone(final["operation"]["response"])
        _, late = self.request("/ios04/cancel", {**self.common, "operation": self.operation})
        self.assertIs(late["accepted"], False)

    def test_real_core_lost_submit_reply_recovers_only_by_original_query(self):
        self.bridge._drop_submit_response = True
        with self.assertRaises(http.client.RemoteDisconnected):
            self.submit()
        _, final = self.poll(self.snapshot, lambda r: r[0] == 200 and r[1]["operation"]["turn_state"] == "completed")
        self.assertEqual(final["operation"]["id"], self.operation)
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 1)
        self.assertEqual(audit["submissions_per_operation"], {self.operation: 1})
        self.assertTrue(audit["submit_response_dropped"])

    def test_real_core_http_outage_preserves_original_operation(self):
        self.submit("hold")
        _, before = self.poll(self.snapshot, lambda r: r[1]["prefix"] is not None)
        self.bridge.pause_http()
        with self.assertRaises(OSError):
            self.snapshot()
        self.bridge.resume_http()
        _, after = self.snapshot()
        self.assertEqual(after["operation"]["id"], self.operation)
        self.assertEqual(after["operation"]["turn_id"], before["operation"]["turn_id"])
        self.assertEqual(after["core_generation"], before["core_generation"])
        self.assertEqual(self.bridge.audit()["submissions_per_operation"], {self.operation: 1})

    def test_real_core_restart_rejects_old_generation_and_retains_operation(self):
        self.submit("hold")
        self.poll(self.snapshot, lambda r: r[1]["prefix"] is not None)
        previous = self.session["core_generation"]
        pid = self.bridge._status()["core_pid"]
        os.kill(pid, signal.SIGKILL)
        _, new = self.poll(lambda: self.request("/ios04/session"),
                           lambda r: r[0] == 200 and r[1]["core_generation"] != previous)
        self.assertEqual(self.snapshot()[0], 409)
        self.common["core_generation"] = new["core_generation"]
        status, result = self.snapshot()
        self.assertEqual(status, 200)
        self.assertEqual(result["operation"]["id"], self.operation)
        self.assertEqual(result["operation"]["turn_state"], "unknown")
        self.assertEqual(self.bridge.audit()["submissions_per_operation"], {self.operation: 1})

    def test_real_core_wrong_scope_never_reaches_ledger(self):
        for field in ("bridge_id", "character_id", "conversation_id"):
            status, _ = self.request("/ios04/submit", {**self.common, field: "wrong",
                                                      "operation": self.operation, "text": "hello"})
            self.assertEqual(status, 403)
        self.assertEqual(self.bridge.audit()["operation_count"], 0)
        self.assertEqual(self.snapshot()[0], 404)

    def test_real_core_close_removes_only_owned_runtime_and_keeps_redacted_evidence(self):
        self.submit()
        self.poll(self.snapshot, lambda r: r[1]["operation"]["turn_state"] == "completed")
        self.bridge.close()
        audit = self.bridge.audit()
        self.assertTrue(all(audit["cleanup"].values()))
        self.assertEqual(audit["operation_count"], 1)
        path = Path(self.directory.name) / "audit.json"
        self.assertEqual(json.loads(path.read_text()), audit)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(OSError):
            self.request("/ios04/session")


if __name__ == "__main__":
    unittest.main()

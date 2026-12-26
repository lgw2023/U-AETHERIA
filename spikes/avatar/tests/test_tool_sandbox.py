"""Unit and subprocess isolation tests for spikes.avatar.tool_sandbox."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from tool_sandbox.process_executor import _kill_group

from tool_sandbox import (
    BoundedReceiptStore,
    HostAuthorization,
    ManifestError,
    ManifestPluginBinding,
    ManifestToolBinding,
    StrictJSONError,
    ToolSandboxError,
    ToolSandboxRuntime,
    decode_strict_json,
    load_pinned_manifest,
)

_GUARD_PATH = Path(__file__).resolve().parents[3] / "scripts" / "checks" / "process_tree_guard.py"
_GUARD_SPEC = importlib.util.spec_from_file_location("process_tree_guard", _GUARD_PATH)
assert _GUARD_SPEC is not None and _GUARD_SPEC.loader is not None
_guard = importlib.util.module_from_spec(_GUARD_SPEC)
_GUARD_SPEC.loader.exec_module(_guard)


_SYNTHETIC_PLUGIN_CODE = '''
import os
import signal
import subprocess
import sys
import time

def echo_sum(args):
    return {
        "total": args["a"] + args["b"],
        "label": args.get("label", "ok"),
        "leaked_keys": sorted(k for k in os.environ if "AETHERIA" in k or "SECRET" in k or k in ("HOME", "PATH")),
        "cwd_empty_on_start": os.listdir(".") == [],
    }

def slow_with_grandchild(args):
    child = subprocess.Popen(
        [sys.executable, "-B", "-S", "-E", "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"]
    )
    marker = args["pid_file"]
    with open(marker, "w", encoding="ascii") as fh:
        fh.write(str(child.pid))
    time.sleep(args["sleep_s"])
    return {"done": True}

def huge_output(args):
    return {"blob": "x" * int(args["size"])}

def bad_float(args):
    return {"nan": float("nan")}
'''


def _sample_manifest() -> dict:
    return {
        "manifest_version": 1,
        "runtime_api_version": 1,
        "plugin_id": "calc-plugin",
        "version": "1.0.0",
        "tools": [
            {
                "tool_id": "echo-sum",
                "permissions": ["math.compute"],
                "timeout_s": 3.0,
                "parameters": {
                    "type": "object",
                    "fields": {
                        "a": {"type": "integer", "min_value": -1000, "max_value": 1000},
                        "b": {"type": "integer", "min_value": -1000, "max_value": 1000},
                        "label": {"type": "string", "required": False, "max_length": 32},
                    },
                },
            },
            {
                "tool_id": "slow-job",
                "permissions": ["job.run"],
                "timeout_s": 0.25,
                "parameters": {
                    "type": "object",
                    "fields": {
                        "sleep_s": {"type": "number", "min_value": 0.01, "max_value": 10.0},
                        "pid_file": {"type": "string", "max_length": 256},
                    },
                },
            },
            {
                "tool_id": "huge-out",
                "permissions": ["math.compute"],
                "timeout_s": 2.0,
                "parameters": {
                    "type": "object",
                    "fields": {
                        "size": {"type": "integer", "min_value": 1, "max_value": 200000},
                    },
                },
            },
            {
                "tool_id": "bad-float",
                "permissions": ["math.compute"],
                "timeout_s": 2.0,
                "parameters": {"type": "object", "fields": {}},
            },
        ],
    }


def _sample_binding() -> ManifestPluginBinding:
    return ManifestPluginBinding(
        plugin_id="calc-plugin",
        version="1.0.0",
        tools={
            "echo-sum": ManifestToolBinding(
                tool_id="echo-sum",
                permissions=frozenset({"math.compute"}),
                module_name="synthetic_tool_mod",
                handler_name="echo_sum",
            ),
            "slow-job": ManifestToolBinding(
                tool_id="slow-job",
                permissions=frozenset({"job.run"}),
                module_name="synthetic_tool_mod",
                handler_name="slow_with_grandchild",
            ),
            "huge-out": ManifestToolBinding(
                tool_id="huge-out",
                permissions=frozenset({"math.compute"}),
                module_name="synthetic_tool_mod",
                handler_name="huge_output",
            ),
            "bad-float": ManifestToolBinding(
                tool_id="bad-float",
                permissions=frozenset({"math.compute"}),
                module_name="synthetic_tool_mod",
                handler_name="bad_float",
            ),
        },
    )


def _wait_pid_dead(pid: int, timeout_s: float = 0.8) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if _guard.probe_pid_identity(pid) is None:
            return True
        time.sleep(0.02)
    return _guard.probe_pid_identity(pid) is None


class ToolSandboxTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ua-tsbx-")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        os.chmod(self.root, 0o700)
        self.plugin_dir = self.root / "plugins"
        self.plugin_dir.mkdir(mode=0o700)
        (self.plugin_dir / "synthetic_tool_mod.py").write_text(_SYNTHETIC_PLUGIN_CODE, encoding="utf-8")
        self.store = BoundedReceiptStore(self.root / "tools" / "receipts.sqlite", max_pages=32, max_entries=16)
        self.runtime = ToolSandboxRuntime(
            allowed_roots=[self.plugin_dir],
            receipt_store=self.store,
            max_concurrent=2,
            max_wire_bytes=16_384,
        )
        self.runtime.register_manifest(_sample_manifest(), _sample_binding())

    def test_strict_json_rejects_duplicate_keys_non_finite_and_deep_nesting(self) -> None:
        with self.assertRaises(StrictJSONError) as dup:
            decode_strict_json('{"a": 1, "a": 2}')
        self.assertEqual(dup.exception.code, "DUPLICATE_KEY")

        with self.assertRaises(StrictJSONError) as nan_err:
            decode_strict_json('{"a": NaN}')
        self.assertEqual(nan_err.exception.code, "NON_FINITE_NUMBER")

        deep = "[" * 500 + "]" * 500
        with self.assertRaises(StrictJSONError) as deep_err:
            decode_strict_json(deep, max_depth=16)
        self.assertEqual(deep_err.exception.code, "MESSAGE_TOO_DEEP")

    def test_manifest_rejects_permission_or_identity_mismatch_against_host_pin(self) -> None:
        tampered = _sample_manifest()
        tampered["tools"][0]["permissions"] = ["math.compute", "fs.write"]
        with self.assertRaises(ManifestError) as err:
            load_pinned_manifest(tampered, _sample_binding())
        self.assertEqual(err.exception.code, "BINDING_MISMATCH")

    def test_clean_env_zero_secret_inheritance_and_idempotent_replay(self) -> None:
        old_secret = os.environ.get("AETHERIA_DIALOGUE_KEY")
        os.environ["AETHERIA_DIALOGUE_KEY"] = "synthetic-test-only-not-a-key"
        try:
            auth = HostAuthorization(
                owner_id="owner_1",
                character_id="char_qiguang",
                granted_permissions=frozenset({"math.compute"}),
                lease_expires_at_ms=int(time.time() * 1000) + 60_000,
            )
            req = {
                "operation": "op_101",
                "tool_call_id": "call_1",
                "tool_id": "echo-sum",
                "arguments": {"a": 17, "b": 25, "label": "sum"},
            }
            first = self.runtime.invoke(req, authorization=auth)
            self.assertEqual(first.status, "succeeded")
            self.assertFalse(first.replayed)
            self.assertEqual(first.result["total"], 42)
            self.assertEqual(first.result["leaked_keys"], [])
            self.assertTrue(first.result["cwd_empty_on_start"])
            self.assertEqual(self.runtime.active_child_pids(), ())

            second = self.runtime.invoke(req, authorization=auth)
            self.assertTrue(second.replayed)
            self.assertEqual(second.result, first.result)

            conflicting = dict(req, arguments={"a": 18, "b": 25, "label": "sum"})
            with self.assertRaises(ToolSandboxError) as conflict:
                self.runtime.invoke(conflicting, authorization=auth)
            self.assertEqual(conflict.exception.code, "IDEMPOTENCY_CONFLICT")
        finally:
            if old_secret is None:
                os.environ.pop("AETHERIA_DIALOGUE_KEY", None)
            else:
                os.environ["AETHERIA_DIALOGUE_KEY"] = old_secret

    def test_out_of_band_permission_and_expired_lease_fail_closed_before_execution(self) -> None:
        denied_auth = HostAuthorization(
            owner_id="owner_1",
            character_id="char_qiguang",
            granted_permissions=frozenset(),
        )
        req = {
            "operation": "op_denied",
            "tool_call_id": "call_denied",
            "tool_id": "echo-sum",
            "arguments": {"a": 1, "b": 2},
        }
        with self.assertRaises(ToolSandboxError) as denied:
            self.runtime.invoke(req, authorization=denied_auth)
        self.assertEqual(denied.exception.code, "PERMISSION_DENIED")

        expired_auth = HostAuthorization(
            owner_id="owner_1",
            character_id="char_qiguang",
            granted_permissions=frozenset({"math.compute"}),
            lease_expires_at_ms=1000,
        )
        with self.assertRaises(ToolSandboxError) as expired:
            self.runtime.invoke(req, authorization=expired_auth, now_ms=1000)
        self.assertEqual(expired.exception.code, "LEASE_EXPIRED")

        with self.assertRaises(ToolSandboxError) as bool_int:
            self.runtime.invoke(
                {
                    "operation": "op_bool",
                    "tool_call_id": "call_bool",
                    "tool_id": "echo-sum",
                    "arguments": {"a": True, "b": 2},
                },
                authorization=HostAuthorization(
                    owner_id="owner_1",
                    character_id="char_qiguang",
                    granted_permissions=frozenset({"math.compute"}),
                ),
            )
        self.assertEqual(bool_int.exception.code, "INVALID_ARGUMENTS")

    @patch("sys.platform", "darwin")
    @patch("time.sleep")
    @patch("os.killpg")
    def test_darwin_group_eperm_requires_confirmed_disappearance(self, killpg, sleep) -> None:
        killpg.side_effect = [PermissionError, PermissionError, ProcessLookupError]
        _kill_group(123)
        self.assertEqual([call.args for call in killpg.call_args_list[1:]], [(123, 0), (123, 0)])
        for outcome in (PermissionError, [PermissionError, None]):
            killpg.side_effect = outcome
            with self.assertRaises(PermissionError):
                _kill_group(123)

    def test_timeout_and_cancellation_reap_entire_process_group_including_sigterm_ignoring_grandchild(self) -> None:
        auth = HostAuthorization(
            owner_id="owner_1",
            character_id="char_qiguang",
            granted_permissions=frozenset({"job.run"}),
        )
        marker_timeout = self.root / "grandchild_timeout.pid"
        receipt = self.runtime.invoke(
            {
                "operation": "op_timeout",
                "tool_call_id": "call_timeout",
                "tool_id": "slow-job",
                "arguments": {"sleep_s": 5.0, "pid_file": str(marker_timeout)},
            },
            authorization=auth,
        )
        self.assertEqual(receipt.status, "timed_out")
        self.assertEqual(receipt.error_code, "TIMEOUT")
        self.assertEqual(self.runtime.active_child_pids(), ())
        self.assertTrue(marker_timeout.exists())
        gpid = int(marker_timeout.read_text(encoding="ascii").strip())
        self.assertTrue(_wait_pid_dead(gpid))

        marker_cancel = self.root / "grandchild_cancel.pid"
        cancel_ev = threading.Event()
        threading.Timer(0.10, cancel_ev.set).start()
        cancelled = self.runtime.invoke(
            {
                "operation": "op_cancel",
                "tool_call_id": "call_cancel",
                "tool_id": "slow-job",
                "arguments": {"sleep_s": 5.0, "pid_file": str(marker_cancel)},
            },
            authorization=auth,
            cancel_event=cancel_ev,
        )
        self.assertEqual(cancelled.status, "cancelled")
        self.assertEqual(self.runtime.active_child_pids(), ())
        if marker_cancel.exists():
            gpid2 = int(marker_cancel.read_text(encoding="ascii").strip())
            self.assertTrue(_wait_pid_dead(gpid2))

    def test_oversized_or_non_finite_output_and_crash_reconciliation(self) -> None:
        auth = HostAuthorization(
            owner_id="owner_1",
            character_id="char_qiguang",
            granted_permissions=frozenset({"math.compute"}),
        )
        too_big = self.runtime.invoke(
            {
                "operation": "op_big",
                "tool_call_id": "call_big",
                "tool_id": "huge-out",
                "arguments": {"size": 40_000},
            },
            authorization=auth,
        )
        self.assertEqual(too_big.status, "failed")
        self.assertEqual(too_big.error_code, "RESPONSE_TOO_LARGE")

        bad_nan = self.runtime.invoke(
            {
                "operation": "op_nan",
                "tool_call_id": "call_nan",
                "tool_id": "bad-float",
                "arguments": {},
            },
            authorization=auth,
        )
        self.assertEqual(bad_nan.status, "failed")
        self.assertEqual(bad_nan.error_code, "INVALID_HANDLER_RESULT")

        key, replay = self.store.claim_or_replay(
            owner_id="owner_1",
            character_id="char_qiguang",
            operation="op_crashed",
            tool_call_id="call_crashed",
            tool_id="echo-sum",
            args_sha256="a" * 64,
        )
        self.assertIsNone(replay)
        self.assertTrue(key)
        self.assertEqual(self.store.reconcile_interrupted(), 1)
        with self.assertRaises(ToolSandboxError) as unknown:
            self.runtime.invoke(
                {
                    "operation": "op_crashed",
                    "tool_call_id": "call_crashed",
                    "tool_id": "echo-sum",
                    "arguments": {"a": 1, "b": 1},
                },
                authorization=auth,
            )
        self.assertIn(unknown.exception.code, ("OUTCOME_UNKNOWN", "IDEMPOTENCY_CONFLICT"))

    def test_page_quota_bounds_receipt_database_size(self) -> None:
        tiny_db = self.root / "tools" / "tiny.sqlite"
        tiny_store = BoundedReceiptStore(tiny_db, max_pages=10, max_entries=6)
        tiny_runtime = ToolSandboxRuntime(
            allowed_roots=[self.plugin_dir],
            receipt_store=tiny_store,
            max_concurrent=1,
            max_wire_bytes=16_384,
        )
        tiny_runtime.register_manifest(_sample_manifest(), _sample_binding())
        auth = HostAuthorization(
            owner_id="owner_1",
            character_id="char_qiguang",
            granted_permissions=frozenset({"math.compute"}),
        )
        for idx in range(18):
            res = tiny_runtime.invoke(
                {
                    "operation": f"op_{idx}",
                    "tool_call_id": f"call_{idx}",
                    "tool_id": "echo-sum",
                    "arguments": {"a": idx, "b": 1},
                },
                authorization=auth,
            )
            self.assertEqual(res.status, "succeeded")
        self.assertLessEqual(tiny_db.stat().st_size, 10 * 4096)


if __name__ == "__main__":
    unittest.main()

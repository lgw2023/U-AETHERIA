from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import AUTH, make_spec, start_plugin  # noqa: E402
from tools_runtime import (  # noqa: E402
    Authorization,
    ParamSpec,
    ToolInterfaceAdapter,
    ToolRuntime,
)

ENVELOPE_KEYS = {
    "version",
    "operation",
    "message_id",
    "ok",
    "request_id",
    "result",
    "error",
}
MARKER = "SYNTHETIC_SECRET_MARKER"


def _invoke_message(message_id: str = "m-invoke") -> dict[str, Any]:
    return {
        "version": 1,
        "operation": "invoke",
        "message_id": message_id,
        "request_id": "req-1",
        "tool_id": "demo.echo",
        "arguments": {"text": "hello"},
    }


class InterfaceParsingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.runtime = ToolRuntime()
        start_plugin(
            self.runtime,
            make_spec(
                tool_id="demo.echo",
                handler=lambda args, ctx: self.calls.append(args) or {"ok": True},
                parameters={"text": ParamSpec("string")},
            ),
        )
        self.adapter = ToolInterfaceAdapter(
            self.runtime, max_message_bytes=512, max_depth=5
        )

    def _decode(self, raw: str) -> dict[str, Any]:
        self.assertIsInstance(raw, str)
        raw.encode("utf-8")
        parsed = json.loads(raw)
        self.assertEqual(set(parsed), ENVELOPE_KEYS)
        self.assertEqual(parsed["version"], 1)
        self.assertIsInstance(parsed["ok"], bool)
        if parsed["error"] is not None:
            self.assertFalse(parsed["ok"])
            self.assertEqual(set(parsed["error"]), {"code", "message"})
            self.assertIsInstance(parsed["error"]["message"], str)
        return parsed

    def _assert_error(
        self,
        name: str,
        message: Any,
        expected_code: str,
        *,
        authorization: Any = AUTH,
        **kwargs: Any,
    ) -> dict[str, Any]:
        with self.subTest(case=name):
            raw = self.adapter.handle(message, authorization, **kwargs)
            self.assertNotIn(MARKER, raw)
            response = self._decode(raw)
            self.assertEqual(response["error"]["code"], expected_code)
            self.assertIsNone(response["result"])
            self.assertIn("message", response["error"])
            self.assertNotIn("Traceback", raw)
            self.assertEqual(self.calls, [])
            return response

    def test_strict_parsing_and_protocol_rejections_have_zero_calls(self) -> None:
        valid = _invoke_message()
        nested: Any = "x"
        for _ in range(7):
            nested = [nested]
        deep_message = dict(valid)
        deep_message["arguments"] = {"text": nested}

        huge_text = dict(valid)
        huge_text["arguments"] = {"text": MARKER * 30}

        cases: list[tuple[str, Any, str]] = [
            ("message_type_int", 123, "INVALID_MESSAGE_TYPE"),
            ("message_type_none", None, "INVALID_MESSAGE_TYPE"),
            ("invalid_utf8_bytes", b"\xff\xfe{}", "INVALID_ENCODING"),
            (
                "lone_surrogate_str",
                '{"version":1,"operation":"list_tools",'
                '"message_id":"m-1","x":"'
                + chr(0xD800)
                + '"}',
                "INVALID_ENCODING",
            ),
            ("oversized_message", json.dumps(huge_text), "MESSAGE_TOO_LARGE"),
            ("too_deep_message", json.dumps(deep_message), "MESSAGE_TOO_DEEP"),
            (
                "malformed_json",
                '{"version":1,"secret":"' + MARKER,
                "MALFORMED_JSON",
            ),
            ("top_level_array", "[]", "INVALID_MESSAGE"),
            (
                "duplicate_nested_key",
                '{"version":1,"operation":"invoke","message_id":"m-dup",'
                '"request_id":"r-dup","tool_id":"demo.echo",'
                '"arguments":{"text":"a","text":"'
                + MARKER
                + '"}}',
                "DUPLICATE_KEY",
            ),
            (
                "non_finite_nan",
                '{"version":1,"operation":"invoke","message_id":"m-nan",'
                '"request_id":"r-nan","tool_id":"demo.echo",'
                '"arguments":{"text":NaN}}',
                "NON_FINITE_NUMBER",
            ),
            (
                "non_finite_infinity",
                '{"version":1,"operation":"invoke","message_id":"m-inf",'
                '"request_id":"r-inf","tool_id":"demo.echo",'
                '"arguments":{"text":Infinity}}',
                "NON_FINITE_NUMBER",
            ),
            (
                "non_finite_overflow",
                '{"version":1,"operation":"invoke","message_id":"m-over",'
                '"request_id":"r-over","tool_id":"demo.echo",'
                '"arguments":{"text":1e999}}',
                "NON_FINITE_NUMBER",
            ),
            (
                "missing_version",
                {key: value for key, value in valid.items() if key != "version"},
                "INVALID_MESSAGE",
            ),
            ("version_string", {**valid, "version": "1"}, "INVALID_MESSAGE"),
            ("version_float", {**valid, "version": 1.0}, "INVALID_MESSAGE"),
            ("version_bool", {**valid, "version": True}, "INVALID_MESSAGE"),
            ("unsupported_version", {**valid, "version": 2}, "UNSUPPORTED_VERSION"),
            (
                "missing_operation",
                {
                    key: value
                    for key, value in valid.items()
                    if key != "operation"
                },
                "INVALID_MESSAGE",
            ),
            (
                "operation_wrong_type",
                {**valid, "operation": 1},
                "INVALID_MESSAGE",
            ),
            (
                "unsupported_operation",
                {**valid, "operation": MARKER},
                "UNSUPPORTED_OPERATION",
            ),
            (
                "missing_message_id",
                {
                    key: value
                    for key, value in valid.items()
                    if key != "message_id"
                },
                "INVALID_MESSAGE",
            ),
            ("bad_message_id", {**valid, "message_id": MARKER + " x"}, "INVALID_MESSAGE"),
            ("message_id_wrong_type", {**valid, "message_id": 5}, "INVALID_MESSAGE"),
            ("unknown_field", {**valid, "extra": MARKER}, "UNKNOWN_FIELD"),
            (
                "forged_authorization",
                {
                    **valid,
                    "authorization": {"permissions": ["demo.run"]},
                },
                "UNKNOWN_FIELD",
            ),
            (
                "list_tools_extra_field",
                {
                    "version": 1,
                    "operation": "list_tools",
                    "message_id": "m-list",
                    "request_id": "req-1",
                },
                "UNKNOWN_FIELD",
            ),
            (
                "query_extra_arguments",
                {
                    "version": 1,
                    "operation": "query_receipt",
                    "message_id": "m-query",
                    "request_id": "req-1",
                    "tool_id": "demo.echo",
                    "arguments": {},
                },
                "UNKNOWN_FIELD",
            ),
            (
                "request_id_wrong_type",
                {**valid, "request_id": 123},
                "INVALID_MESSAGE",
            ),
            (
                "tool_id_wrong_type",
                {**valid, "tool_id": []},
                "INVALID_MESSAGE",
            ),
            (
                "arguments_array",
                {**valid, "arguments": []},
                "INVALID_MESSAGE",
            ),
            (
                "arguments_string",
                {**valid, "arguments": "text"},
                "INVALID_MESSAGE",
            ),
            (
                "missing_arguments",
                {key: value for key, value in valid.items() if key != "arguments"},
                "INVALID_MESSAGE",
            ),
            (
                "missing_request_id",
                {key: value for key, value in valid.items() if key != "request_id"},
                "INVALID_MESSAGE",
            ),
            (
                "missing_tool_id",
                {key: value for key, value in valid.items() if key != "tool_id"},
                "INVALID_MESSAGE",
            ),
        ]
        for name, payload, expected_code in cases:
            message = payload if isinstance(payload, (str, bytes, int, type(None))) else json.dumps(payload)
            response = self._assert_error(name, message, expected_code)
            if name in {"malformed_json", "top_level_array", "invalid_utf8_bytes"}:
                self.assertIsNone(response["message_id"])
                self.assertIsNone(response["operation"])
            if name == "unsupported_operation":
                self.assertIsNone(response["operation"])
            if name == "bad_message_id":
                self.assertIsNone(response["message_id"])

        for name, auth in [
            ("auth_none", None),
            ("auth_string", "demo.run"),
            ("auth_mapping", {"permissions": ["demo.run"]}),
        ]:
            self._assert_error(
                name,
                json.dumps({"version": 1, "operation": "list_tools", "message_id": "m-auth"}),
                "INVALID_HOST_AUTHORIZATION",
                authorization=auth,
            )

        self._assert_error(
            "host_cancel_token_type",
            json.dumps(valid),
            "INVALID_HOST_CONTROL",
            cancel_token="token",
        )
        for name, timeout in [
            ("timeout_zero", 0),
            ("timeout_negative", -1),
            ("timeout_bool", True),
            ("timeout_string", "1"),
            ("timeout_inf", math.inf),
            ("timeout_huge_int", 10**1000),
        ]:
            self._assert_error(
                name,
                json.dumps(valid),
                "INVALID_HOST_CONTROL",
                timeout_s=timeout,
            )

        valid_response = self._decode(
            self.adapter.handle(json.dumps(valid), AUTH)
        )
        self.assertTrue(valid_response["ok"])
        self.assertEqual(valid_response["result"]["status"], "ok")
        self.assertEqual(self.calls, [{"text": "hello"}])

    def test_valid_bytes_and_str_inputs_work_and_errors_do_not_echo_inputs(self) -> None:
        request = {
            "version": 1,
            "operation": "list_tools",
            "message_id": "m-bytes",
        }
        as_str = self._decode(
            self.adapter.handle(json.dumps(request), Authorization.of("demo.run"))
        )
        as_bytes = self._decode(
            self.adapter.handle(
                json.dumps(request).encode("utf-8"),
                Authorization.of("demo.run"),
            )
        )
        self.assertTrue(as_str["ok"])
        self.assertTrue(as_bytes["ok"])
        self.assertEqual(as_str["result"], as_bytes["result"])

        secret_message = {
            "version": 1,
            "operation": "invoke",
            "message_id": "m-reflect",
            "request_id": "req-reflect",
            "tool_id": "demo.echo",
            "arguments": {"text": MARKER},
            "extra": MARKER,
        }
        raw = self.adapter.handle(
            json.dumps(secret_message), Authorization.of("demo.run")
        )
        self.assertNotIn(MARKER, raw)
        response = self._decode(raw)
        self.assertEqual(response["error"]["code"], "UNKNOWN_FIELD")
        self.assertEqual(self.calls, [])

    def test_str_char_precheck_and_exact_utf8_byte_limit(self) -> None:
        class NoEncodeStr(str):
            def encode(self, *args: Any, **kwargs: Any) -> bytes:
                raise AssertionError("large string must be rejected before encode")

        oversized = NoEncodeStr("x" * 600)
        response = self._decode(self.adapter.handle(oversized, AUTH))
        self.assertFalse(response["ok"])
        self.assertEqual(response["error"]["code"], "MESSAGE_TOO_LARGE")
        self.assertEqual(self.calls, [])

        multi_byte = json.dumps(
            {
                "version": 1,
                "operation": "invoke",
                "message_id": "m-utf8",
                "request_id": "req-utf8",
                "tool_id": "demo.echo",
                "arguments": {"text": "é" * 260},
            },
            ensure_ascii=False,
        )
        self.assertLessEqual(len(multi_byte), 512)
        self.assertGreater(len(multi_byte.encode("utf-8")), 512)
        byte_response = self._decode(self.adapter.handle(multi_byte, AUTH))
        self.assertFalse(byte_response["ok"])
        self.assertEqual(byte_response["error"]["code"], "MESSAGE_TOO_LARGE")
        self.assertEqual(self.calls, [])

        valid_unicode = json.dumps(
            {
                "version": 1,
                "operation": "invoke",
                "message_id": "m-utf8-ok",
                "request_id": "req-utf8-ok",
                "tool_id": "demo.echo",
                "arguments": {"text": "你好 café"},
            },
            ensure_ascii=False,
        )
        self.assertLessEqual(len(valid_unicode.encode("utf-8")), 512)
        ok_response = self._decode(
            self.adapter.handle(valid_unicode, AUTH)
        )
        self.assertTrue(ok_response["ok"])
        self.assertEqual(ok_response["result"]["status"], "ok")
        self.assertEqual(self.calls, [{"text": "你好 café"}])


if __name__ == "__main__":
    unittest.main()

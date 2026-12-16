from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    Authorization,
    ParamSpec,
    PluginSpec,
    ToolInterfaceAdapter,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)


class InterfaceCatalogTests(unittest.TestCase):
    def test_catalog_contains_full_snapshot_and_is_isolated(self) -> None:
        nested_fields = {
            "note": ParamSpec(
                "string",
                required=False,
                choices=("ok", "fine"),
                min_length=1,
                max_length=8,
            )
        }
        parameters = {
            "name": ParamSpec("string", min_length=2, max_length=12),
            "count": ParamSpec(
                "integer", required=False, min_value=1, max_value=5
            ),
            "mode": ParamSpec("string", choices=("fast", "safe")),
            "ratio": ParamSpec("number", min_value=0.0, max_value=1.0),
            "flag": ParamSpec("boolean", required=False),
            "tags": ParamSpec(
                "array",
                required=False,
                min_length=1,
                max_length=3,
                items=ParamSpec("string", min_length=1),
            ),
            "meta": ParamSpec(
                "object", required=False, fields=nested_fields
            ),
        }
        declared_permissions = ["demo.run", "demo.write"]
        calls: list[dict[str, Any]] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, bool]:
            calls.append(arguments)
            return {"ok": True}

        spec = PluginSpec(
            plugin_id="demo",
            tools=(
                ToolSpec(
                    tool_id="demo.tool",
                    description="Nested catalog tool.",
                    parameters=parameters,
                    permissions=declared_permissions,  # type: ignore[arg-type]
                    handler=handler,
                    default_timeout_s=2.5,
                ),
            ),
        )
        runtime = ToolRuntime()
        start_plugin(runtime, spec)
        auth = Authorization.of("demo.run", "demo.write", "extra.grant")
        catalog = runtime.list_tools(auth)
        self.assertEqual(len(catalog), 1)
        entry = catalog[0]
        self.assertEqual(entry["tool_id"], "demo.tool")
        self.assertEqual(entry["description"], "Nested catalog tool.")
        self.assertEqual(entry["plugin_id"], "demo")
        self.assertEqual(entry["permissions"], ["demo.run", "demo.write"])
        self.assertEqual(entry["default_timeout_s"], 2.5)
        schema = entry["parameters"]
        self.assertEqual(
            (schema["type"], schema["unknown_fields"]), ("object", "reject")
        )
        self.assertEqual(
            list(schema["fields"]),
            ["count", "flag", "meta", "mode", "name", "ratio", "tags"],
        )
        names = schema["fields"]["name"]
        self.assertEqual(
            (
                names["type"],
                names["required"],
                names["min_length"],
                names["max_length"],
            ),
            ("string", True, 2, 12),
        )
        mode = schema["fields"]["mode"]
        self.assertEqual((mode["type"], mode["choices"]), ("string", ["fast", "safe"]))
        count = schema["fields"]["count"]
        self.assertEqual(
            (count["required"], count["min_value"], count["max_value"]),
            (False, 1, 5),
        )
        ratio = schema["fields"]["ratio"]
        self.assertEqual(
            (ratio["min_value"], ratio["max_value"]), (0.0, 1.0)
        )
        tags = schema["fields"]["tags"]
        self.assertEqual(
            (
                tags["type"],
                tags["min_length"],
                tags["max_length"],
                tags["items"]["type"],
            ),
            ("array", 1, 3, "string"),
        )
        meta = schema["fields"]["meta"]
        self.assertEqual(meta["unknown_fields"], "reject")
        self.assertEqual(
            meta["fields"]["note"]["choices"], ["ok", "fine"]
        )
        self.assertIsNone(names["unknown_fields"])
        allowed_types = (dict, list, str, int, float, bool, type(None))

        def assert_plain_json(value: Any) -> None:
            self.assertIn(type(value), allowed_types)
            if isinstance(value, dict):
                for key, child in value.items():
                    self.assertIsInstance(key, str)
                    assert_plain_json(child)
            elif isinstance(value, list):
                for child in value:
                    assert_plain_json(child)

        assert_plain_json(catalog)
        self.assertNotIn("handler", json.dumps(catalog, sort_keys=True))

        expected_entry = json.loads(json.dumps(entry, sort_keys=True))
        parameters.clear()
        nested_fields.clear()
        declared_permissions.clear()
        self.assertEqual(
            json.loads(json.dumps(runtime.list_tools(auth), sort_keys=True)),
            [expected_entry],
        )

        returned = runtime.list_tools(auth)
        returned[0]["description"] = "mutated"
        returned[0]["permissions"].append("evil.permission")
        returned[0]["parameters"]["unknown_fields"] = "allow"
        returned[0]["parameters"]["fields"]["name"]["max_length"] = 999
        returned[0]["parameters"]["fields"]["mode"]["choices"].append("other")
        returned[0]["parameters"]["fields"]["meta"]["fields"].clear()
        del returned[0]["parameters"]["fields"]["count"]
        self.assertEqual(
            json.loads(json.dumps(runtime.list_tools(auth), sort_keys=True)),
            [expected_entry],
        )

        valid_args = {
            "name": "ab",
            "mode": "fast",
            "ratio": 0.5,
            "tags": ["x"],
            "meta": {"note": "ok"},
        }
        ok = runtime.invoke(
            ToolRequest("req-cat-valid", "demo.tool", valid_args), auth
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(len(calls), 1)
        invalid_cases = [
            {},
            {**valid_args, "name": "abcdefghijklm"},
            {**valid_args, "mode": "other"},
            {**valid_args, "ratio": 1.5},
            {**valid_args, "count": 6},
            {**valid_args, "tags": [""]},
            {**valid_args, "meta": {"note": "bad"}},
            {**valid_args, "meta": {"note": "ok", "extra": 1}},
        ]
        for index, arguments in enumerate(invalid_cases):
            with self.subTest(invalid_case=index):
                receipt = runtime.invoke(
                    ToolRequest(f"req-cat-invalid-{index}", "demo.tool", arguments),
                    auth,
                )
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("invalid", "INVALID_ARGUMENTS"),
                )
                self.assertEqual(len(calls), 1)

        self.assertEqual(
            runtime.list_tools(Authorization.of("demo.run")), []
        )
        self.assertEqual(runtime.list_tools(Authorization()), [])

    def test_catalog_filters_permissions_lifecycle_and_limits(self) -> None:
        runtime = ToolRuntime()
        zeta = PluginSpec(
            "zeta",
            (
                ToolSpec(
                    "zeta.echo",
                    "Zeta echo.",
                    {},
                    frozenset({"zeta.run"}),
                    lambda args, context: {"zeta": True},
                ),
            ),
        )
        alpha = PluginSpec(
            "alpha",
            (
                ToolSpec(
                    "alpha.zeta",
                    "Alpha zeta.",
                    {},
                    frozenset({"alpha.run"}),
                    lambda args, context: {"tool": "zeta"},
                ),
                ToolSpec(
                    "alpha.alpha",
                    "Alpha alpha.",
                    {},
                    frozenset({"alpha.run"}),
                    lambda args, context: {"tool": "alpha"},
                ),
            ),
        )
        hidden = PluginSpec(
            "hidden",
            (
                ToolSpec(
                    "hidden.tool",
                    "Hidden tool.",
                    {},
                    frozenset({"hidden.run"}),
                    lambda args, context: {"hidden": True},
                ),
            ),
        )
        for spec in (zeta, alpha, hidden):
            self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        all_auth = Authorization.of("zeta.run", "alpha.run", "hidden.run")

        self.assertEqual(runtime.list_tools(all_auth), [])
        self.assertEqual(runtime.start_plugin("zeta").code, "STARTED")
        self.assertEqual(runtime.start_plugin("alpha").code, "STARTED")
        ids = [entry["tool_id"] for entry in runtime.list_tools(all_auth)]
        self.assertEqual(ids, ["alpha.alpha", "alpha.zeta", "zeta.echo"])
        self.assertNotIn(
            "hidden.tool", json.dumps(runtime.list_tools(all_auth))
        )
        alpha_ids = [
            entry["tool_id"]
            for entry in runtime.list_tools(Authorization.of("alpha.run"))
        ]
        self.assertEqual(alpha_ids, ["alpha.alpha", "alpha.zeta"])
        zeta_ids = [
            entry["tool_id"]
            for entry in runtime.list_tools(Authorization.of("zeta.run"))
        ]
        self.assertEqual(zeta_ids, ["zeta.echo"])
        self.assertEqual(runtime.list_tools(Authorization()), [])
        self.assertEqual(runtime.list_tools(None), [])  # type: ignore[arg-type]

        self.assertEqual(runtime.disable_plugin("alpha").code, "DISABLED")
        self.assertEqual(
            [entry["tool_id"] for entry in runtime.list_tools(all_auth)],
            ["zeta.echo"],
        )
        self.assertEqual(runtime.start_plugin("alpha").code, "STARTED")
        self.assertEqual(
            [entry["tool_id"] for entry in runtime.list_tools(all_auth)],
            ["alpha.alpha", "alpha.zeta", "zeta.echo"],
        )
        self.assertEqual(runtime.uninstall_plugin("zeta").code, "UNINSTALLED")
        self.assertEqual(
            [entry["tool_id"] for entry in runtime.list_tools(all_auth)],
            ["alpha.alpha", "alpha.zeta"],
        )
        self.assertEqual(
            _tool_ids(runtime.list_tools(Authorization.of("alpha.run"))),
            ["alpha.alpha", "alpha.zeta"],
        )
        self.assertEqual(
            _tool_ids(runtime.list_tools(Authorization.of("zeta.run"))), []
        )

        simple_runtime = ToolRuntime()
        start_plugin(simple_runtime, make_spec(parameters={}))
        self.assertEqual(len(simple_runtime.list_tools(AUTH)), 1)
        self.assertEqual(len(simple_runtime.list_tools(Authorization())), 0)

    def test_bad_catalog_metadata_rejected_atomically_without_hiding_good_tools(self) -> None:
        runtime = ToolRuntime()
        good_calls: list[int] = []
        start_plugin(
            runtime,
            make_spec(
                "good",
                "good.tool",
                permission="good.run",
                parameters={},
                handler=lambda args, ctx: good_calls.append(1) or {"ok": True},
            ),
        )
        unicode_calls: list[str] = []
        unicode_spec = PluginSpec(
            "unicode",
            (
                ToolSpec(
                    "unicode.tool",
                    "中文说明 🙂",
                    {"choice": ParamSpec("string", choices=("你好", "café"))},
                    frozenset({"unicode.run"}),
                    lambda args, ctx: unicode_calls.append(args["choice"])
                    or {"choice": args["choice"]},
                ),
            ),
        )
        self.assertEqual(
            runtime.register_plugin(unicode_spec).code, "PLUGIN_REGISTERED"
        )
        self.assertEqual(runtime.start_plugin("unicode").code, "STARTED")
        auth = Authorization.of("good.run", "unicode.run", "bad.run")
        adapter = ToolInterfaceAdapter(runtime)
        bad = chr(0xD800)
        huge_int = 10 ** (sys.get_int_max_str_digits() + 100)
        bad_specs = [
            (
                "bad-desc",
                "bad.desc",
                PluginSpec(
                    "bad-desc",
                    (
                        ToolSpec(
                            "bad.desc",
                            "bad " + bad,
                            {},
                            frozenset({"bad.run"}),
                            lambda args, ctx: None,
                        ),
                    ),
                ),
            ),
            (
                "bad-choice",
                "bad.choice",
                PluginSpec(
                    "bad-choice",
                    (
                        ToolSpec(
                            "bad.choice",
                            "Bad nested choice.",
                            {
                                "meta": ParamSpec(
                                    "object",
                                    fields={
                                        "pick": ParamSpec(
                                            "string", choices=("ok", bad)
                                        )
                                    },
                                )
                            },
                            frozenset({"bad.run"}),
                            lambda args, ctx: None,
                        ),
                    ),
                ),
            ),
            (
                "bad-bound",
                "bad.bound",
                PluginSpec(
                    "bad-bound",
                    (
                        ToolSpec(
                            "bad.bound",
                            "Bad nested integer bound.",
                            {
                                "tags": ParamSpec(
                                    "array",
                                    items=ParamSpec(
                                        "object",
                                        fields={
                                            "n": ParamSpec(
                                                "integer", max_value=huge_int
                                            )
                                        },
                                    ),
                                )
                            },
                            frozenset({"bad.run"}),
                            lambda args, ctx: None,
                        ),
                    ),
                ),
            ),
            (
                "bad-int-choice",
                "bad.int.choice",
                PluginSpec(
                    "bad-int-choice",
                    (
                        ToolSpec(
                            "bad.int.choice",
                            "Bad integer choice.",
                            {
                                "n": ParamSpec(
                                    "integer", choices=(huge_int,)
                                )
                            },
                            frozenset({"bad.run"}),
                            lambda args, ctx: None,
                        ),
                    ),
                ),
            ),
        ]
        for plugin_id, tool_id, spec in bad_specs:
            with self.subTest(bad_plugin=plugin_id):
                receipt = runtime.register_plugin(spec)
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("error", "INVALID_DECLARATION"),
                )
                self.assertEqual(
                    runtime.start_plugin(plugin_id).code, "PLUGIN_NOT_FOUND"
                )
                tool_ids = [
                    entry["tool_id"] for entry in runtime.list_tools(auth)
                ]
                self.assertNotIn(tool_id, tool_ids)
                raw = adapter.handle(
                    json.dumps(
                        {
                            "version": 1,
                            "operation": "list_tools",
                            "message_id": f"m-list-{plugin_id}",
                        }
                    ),
                    auth,
                )
                response = json.loads(raw)
                self.assertTrue(response["ok"])
                self.assertIsNone(response["error"])
                listed_ids = [
                    entry["tool_id"] for entry in response["result"]
                ]
                self.assertEqual(
                    listed_ids, ["good.tool", "unicode.tool"]
                )

        partial_bad = PluginSpec(
            "partial-bad",
            (
                ToolSpec(
                    "partial.good",
                    "First tool is valid.",
                    {},
                    frozenset({"bad.run"}),
                    lambda args, ctx: None,
                ),
                ToolSpec(
                    "partial.bad",
                    "Second tool has bad choices.",
                    {
                        "meta": ParamSpec(
                            "object",
                            fields={
                                "pick": ParamSpec(
                                    "string", choices=(bad,)
                                )
                            },
                        )
                    },
                    frozenset({"bad.run"}),
                    lambda args, ctx: None,
                ),
            ),
        )
        self.assertEqual(
            runtime.register_plugin(partial_bad).code,
            "INVALID_DECLARATION",
        )
        self.assertEqual(
            runtime.start_plugin("partial-bad").code, "PLUGIN_NOT_FOUND"
        )
        self.assertNotIn(
            "partial.good",
            [entry["tool_id"] for entry in runtime.list_tools(auth)],
        )

        reusable = make_spec(
            "bad-desc",
            "bad.desc",
            permission="bad.run",
            parameters={},
            handler=lambda args, ctx: {"reused": True},
        )
        self.assertEqual(
            runtime.register_plugin(reusable).code, "PLUGIN_REGISTERED"
        )
        self.assertEqual(runtime.start_plugin("bad-desc").code, "STARTED")
        reused_partial = make_spec(
            "partial-bad",
            "partial.good",
            permission="bad.run",
            parameters={},
            handler=lambda args, ctx: {"reused": True},
        )
        self.assertEqual(
            runtime.register_plugin(reused_partial).code, "PLUGIN_REGISTERED"
        )

        good_response = json.loads(
            adapter.handle(
                json.dumps(
                    {
                        "version": 1,
                        "operation": "invoke",
                        "message_id": "m-good",
                        "request_id": "req-good",
                        "tool_id": "good.tool",
                        "arguments": {},
                    }
                ),
                auth,
            )
        )
        self.assertTrue(good_response["ok"])
        self.assertEqual(good_response["result"]["status"], "ok")
        self.assertEqual(good_calls, [1])
        unicode_response = json.loads(
            adapter.handle(
                json.dumps(
                    {
                        "version": 1,
                        "operation": "invoke",
                        "message_id": "m-unicode",
                        "request_id": "req-unicode",
                        "tool_id": "unicode.tool",
                        "arguments": {"choice": "你好"},
                    },
                    ensure_ascii=False,
                ),
                auth,
            )
        )
        self.assertTrue(unicode_response["ok"])
        self.assertEqual(unicode_response["result"]["status"], "ok")
        self.assertEqual(
            unicode_response["result"]["result"], {"choice": "你好"}
        )
        self.assertEqual(unicode_calls, ["你好"])
        unicode_entry = [
            entry
            for entry in runtime.list_tools(auth)
            if entry["tool_id"] == "unicode.tool"
        ][0]
        self.assertEqual(unicode_entry["description"], "中文说明 🙂")
        self.assertEqual(
            unicode_entry["parameters"]["fields"]["choice"]["choices"],
            ["你好", "café"],
        )


def _tool_ids(entries: list[dict[str, Any]]) -> list[str]:
    return [entry["tool_id"] for entry in entries]


if __name__ == "__main__":
    unittest.main()

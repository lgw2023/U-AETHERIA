from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import make_spec  # noqa: E402
from tools_runtime import (  # noqa: E402
    Authorization,
    ManifestHookBinding,
    ManifestLoader,
    ManifestPluginBinding,
    ManifestToolBinding,
    ToolRequest,
    ToolRuntime,
)

PLUGIN_ID = "synthetic.manifest"
PLUGIN_VERSION = "1.0.0"
TOOL_ID = "synthetic.echo"
PERMISSION = "synthetic.run"
BINDING_KEY = "echo"


def _valid_manifest() -> dict[str, Any]:
    return {
        "manifest_version": 1,
        "plugin": {"id": PLUGIN_ID, "version": PLUGIN_VERSION},
        "compatibility": {
            "runtime_api_min": 1,
            "runtime_api_max": 1,
        },
        "tools": [
            {
                "id": TOOL_ID,
                "description": "Echo synthetic text in memory.",
                "binding": BINDING_KEY,
                "permissions": [PERMISSION],
                "parameters": {
                    "type": "object",
                    "unknown_fields": "reject",
                    "fields": {
                        "text": {
                            "type": "string",
                            "required": True,
                            "min_length": 1,
                            "max_length": 20,
                        }
                    },
                },
                "default_timeout_s": 1.0,
            }
        ],
        "hooks": {
            "on_start": "start-hook",
            "on_disable": "disable-hook",
            "on_uninstall": "uninstall-hook",
        },
    }


def _binding(
    *,
    plugin_id: str = PLUGIN_ID,
    plugin_version: str = PLUGIN_VERSION,
    tool_id: str = TOOL_ID,
    permissions: frozenset[str] = frozenset({PERMISSION}),
    handler: Any = None,
    hooks: dict[str, Any] | None = None,
) -> ManifestPluginBinding:
    if handler is None:
        handler = lambda arguments, context: {
            "text": arguments["text"]
        }
    if hooks is None:
        hooks = {
            "start-hook": ManifestHookBinding("on_start", lambda: None),
            "disable-hook": ManifestHookBinding("on_disable", lambda: None),
            "uninstall-hook": ManifestHookBinding(
                "on_uninstall", lambda: None
            ),
        }
    return ManifestPluginBinding(
        plugin_id=plugin_id,
        plugin_version=plugin_version,
        tools={
            BINDING_KEY: ManifestToolBinding(
                tool_id=tool_id,
                permissions=permissions,
                handler=handler,
            )
        },
        hooks=hooks,
    )


class ManifestTests(unittest.TestCase):
    def test_manifest_load_start_catalog_invoke_and_existing_lifecycle(self) -> None:
        hook_log: list[str] = []
        calls: list[str] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            calls.append(arguments["text"])
            return {"text": arguments["text"], "count": len(calls)}

        hooks = {
            "start-hook": ManifestHookBinding(
                "on_start",
                lambda: hook_log.append("start")
            ),
            "disable-hook": ManifestHookBinding(
                "on_disable",
                lambda: hook_log.append("disable")
            ),
            "uninstall-hook": ManifestHookBinding(
                "on_uninstall",
                lambda: hook_log.append("uninstall")
            ),
        }
        manifest = _valid_manifest()
        manifest["tools"][0]["description"] = "合成 echo 工具 🙂"
        binding = _binding(handler=handler, hooks=hooks)
        runtime = ToolRuntime()
        loader = ManifestLoader(runtime)
        auth = Authorization.of(PERMISSION)
        self.assertEqual(runtime.list_tools(auth), [])

        receipt = loader.load_manifest(
            json.dumps(manifest, ensure_ascii=False).encode("utf-8"),
            binding,
        )
        self.assertEqual(
            (receipt.status, receipt.code, receipt.state),
            ("ok", "MANIFEST_LOADED", "registered"),
        )
        self.assertEqual(receipt.plugin_id, PLUGIN_ID)
        self.assertEqual(receipt.plugin_version, PLUGIN_VERSION)
        self.assertEqual(receipt.tools, (TOOL_ID,))
        self.assertEqual(runtime.list_tools(auth), [])
        before_start = runtime.invoke(
            ToolRequest("req-before", TOOL_ID, {"text": "nope"}), auth
        )
        self.assertEqual(before_start.code, "TOOL_UNAVAILABLE")
        self.assertEqual(hook_log, [])
        self.assertEqual(calls, [])

        started = runtime.start_plugin(PLUGIN_ID)
        self.assertEqual(started.code, "STARTED")
        self.assertEqual(hook_log, ["start"])
        catalog = runtime.list_tools(auth)
        self.assertEqual(len(catalog), 1)
        entry = catalog[0]
        self.assertEqual(entry["tool_id"], TOOL_ID)
        self.assertEqual(entry["plugin_id"], PLUGIN_ID)
        self.assertEqual(entry["description"], "合成 echo 工具 🙂")
        self.assertEqual(entry["permissions"], [PERMISSION])
        self.assertEqual(entry["default_timeout_s"], 1.0)
        self.assertEqual(
            entry["parameters"]["fields"]["text"]["max_length"], 20
        )
        invoked = runtime.invoke(
            ToolRequest("req-echo", TOOL_ID, {"text": "hello"}), auth
        )
        self.assertEqual((invoked.status, invoked.code), ("ok", "OK"))
        self.assertEqual(invoked.result, {"text": "hello", "count": 1})

        disabled = runtime.disable_plugin(PLUGIN_ID)
        self.assertEqual(disabled.code, "DISABLED")
        self.assertEqual(hook_log, ["start", "disable"])
        self.assertEqual(runtime.list_tools(auth), [])
        self.assertEqual(runtime.start_plugin(PLUGIN_ID).code, "STARTED")
        uninstalled = runtime.uninstall_plugin(PLUGIN_ID)
        self.assertEqual(uninstalled.code, "UNINSTALLED")
        self.assertEqual(
            hook_log, ["start", "disable", "start", "disable", "uninstall"]
        )
        self.assertEqual(runtime.list_tools(auth), [])

    def test_manifest_strict_json_schema_rejections_are_atomic(self) -> None:
        calls: list[str] = []
        handler = lambda arguments, context: calls.append("called") or {}
        runtime = ToolRuntime()
        loader = ManifestLoader(
            runtime, max_manifest_bytes=4096, max_depth=8
        )
        binding = _binding(handler=handler)
        base = _valid_manifest()
        base_json = json.dumps(base, ensure_ascii=False)

        def mutated(change: Any) -> str:
            data = copy.deepcopy(base)
            change(data)
            return json.dumps(data, ensure_ascii=False)

        deep = copy.deepcopy(base)
        descriptor: dict[str, Any] = {
            "type": "array",
            "items": {
                "type": "array",
                "items": {
                    "type": "array",
                    "items": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
            },
        }
        deep["tools"][0]["parameters"]["fields"] = {"x": descriptor}
        duplicate_json = base_json.replace(
            '"manifest_version": 1',
            '"manifest_version": 1, "manifest_version": 1',
            1,
        )
        nested_duplicate_json = base_json.replace(
            '"fields": {',
            '"fields": {"text": {"type": "string"}, ',
            1,
        )
        escaped_surrogate_json = base_json.replace(
            '"Echo synthetic text in memory."',
            '"bad \\ud800"',
            1,
        )
        nonfinite_json = base_json.replace(
            '"default_timeout_s": 1.0', '"default_timeout_s": NaN', 1
        )
        padded = copy.deepcopy(base)
        padded["pad"] = "x" * 5000

        cases: list[tuple[str, Any, str]] = [
            ("invalid_utf8", b"\xff\xfe", "INVALID_MANIFEST"),
            ("lone_surrogate", "{" + chr(0xD7FF) + chr(0xD800), "INVALID_MANIFEST"),
            ("malformed", "{", "INVALID_MANIFEST"),
            ("duplicate_keys", duplicate_json, "INVALID_MANIFEST"),
            (
                "nested_duplicate_keys",
                nested_duplicate_json,
                "INVALID_MANIFEST",
            ),
            (
                "escaped_lone_surrogate",
                escaped_surrogate_json,
                "INVALID_MANIFEST",
            ),
            ("non_finite", nonfinite_json, "INVALID_MANIFEST"),
            (
                "oversized",
                json.dumps(padded, ensure_ascii=False),
                "INVALID_MANIFEST",
            ),
            (
                "too_deep",
                json.dumps(deep, ensure_ascii=False),
                "INVALID_MANIFEST",
            ),
            ("top_level_array", "[]", "INVALID_MANIFEST"),
            (
                "missing_version",
                mutated(lambda d: d.pop("manifest_version")),
                "INVALID_MANIFEST",
            ),
            (
                "version_string",
                mutated(lambda d: d.update(manifest_version="1")),
                "INVALID_MANIFEST",
            ),
            (
                "version_bool",
                mutated(lambda d: d.update(manifest_version=True)),
                "INVALID_MANIFEST",
            ),
            (
                "version_float",
                mutated(lambda d: d.update(manifest_version=1.0)),
                "INVALID_MANIFEST",
            ),
            (
                "unsupported_version",
                mutated(lambda d: d.update(manifest_version=2)),
                "UNSUPPORTED_MANIFEST_VERSION",
            ),
            (
                "unknown_top_field",
                mutated(lambda d: d.update(module="os")),
                "INVALID_MANIFEST",
            ),
            (
                "missing_plugin",
                mutated(lambda d: d.pop("plugin")),
                "INVALID_MANIFEST",
            ),
            (
                "unknown_plugin_field",
                mutated(lambda d: d["plugin"].update(path="/tmp/x")),
                "INVALID_MANIFEST",
            ),
            (
                "bad_plugin_id",
                mutated(lambda d: d["plugin"].update(id="1bad")),
                "INVALID_MANIFEST",
            ),
            (
                "bad_plugin_version",
                mutated(lambda d: d["plugin"].update(version="v1.0.0")),
                "INVALID_MANIFEST",
            ),
            (
                "bad_plugin_version_leading_zero",
                mutated(lambda d: d["plugin"].update(version="01.0.0")),
                "INVALID_MANIFEST",
            ),
            (
                "missing_compatibility",
                mutated(lambda d: d.pop("compatibility")),
                "INVALID_MANIFEST",
            ),
            (
                "unknown_compatibility_field",
                mutated(
                    lambda d: d["compatibility"].update(extra=1)
                ),
                "INVALID_MANIFEST",
            ),
            (
                "bad_compatibility_type",
                mutated(
                    lambda d: d["compatibility"].update(
                        runtime_api_min="1"
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "bad_compatibility_order",
                mutated(
                    lambda d: d["compatibility"].update(
                        runtime_api_min=2, runtime_api_max=1
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "bad_compatibility_zero",
                mutated(
                    lambda d: d["compatibility"].update(
                        runtime_api_min=0
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "incompatible_runtime",
                mutated(
                    lambda d: d["compatibility"].update(
                        runtime_api_min=2, runtime_api_max=3
                    )
                ),
                "INCOMPATIBLE_RUNTIME",
            ),
            (
                "missing_tools",
                mutated(lambda d: d.pop("tools")),
                "INVALID_MANIFEST",
            ),
            (
                "empty_tools",
                mutated(lambda d: d.update(tools=[])),
                "INVALID_MANIFEST",
            ),
            (
                "tools_not_array",
                mutated(lambda d: d.update(tools={})),
                "INVALID_MANIFEST",
            ),
            (
                "duplicate_tool_id",
                mutated(lambda d: d["tools"].append(copy.deepcopy(d["tools"][0]))),
                "INVALID_MANIFEST",
            ),
            (
                "duplicate_tool_binding_key",
                mutated(
                    lambda d: d["tools"].append(
                        {
                            **copy.deepcopy(d["tools"][0]),
                            "id": "synthetic.other.tool",
                        }
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "tool_unknown_field",
                mutated(lambda d: d["tools"][0].update(command="rm")),
                "INVALID_MANIFEST",
            ),
            (
                "tool_handler_injection",
                mutated(lambda d: d["tools"][0].update(handler="os.system")),
                "INVALID_MANIFEST",
            ),
            (
                "tool_bad_id",
                mutated(lambda d: d["tools"][0].update(id="9bad")),
                "INVALID_MANIFEST",
            ),
            (
                "tool_bad_binding",
                mutated(lambda d: d["tools"][0].update(binding={"module": "os"})),
                "INVALID_MANIFEST",
            ),
            (
                "tool_empty_description",
                mutated(lambda d: d["tools"][0].update(description="  ")),
                "INVALID_MANIFEST",
            ),
            (
                "tool_bad_permission",
                mutated(lambda d: d["tools"][0].update(permissions=["bad perm"])),
                "INVALID_MANIFEST",
            ),
            (
                "tool_duplicate_permission",
                mutated(
                    lambda d: d["tools"][0].update(
                        permissions=[PERMISSION, PERMISSION]
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "tool_permissions_not_array",
                mutated(lambda d: d["tools"][0].update(permissions=PERMISSION)),
                "INVALID_MANIFEST",
            ),
            (
                "tool_bad_timeout_zero",
                mutated(lambda d: d["tools"][0].update(default_timeout_s=0)),
                "INVALID_MANIFEST",
            ),
            (
                "tool_bad_timeout_bool",
                mutated(lambda d: d["tools"][0].update(default_timeout_s=True)),
                "INVALID_MANIFEST",
            ),
            (
                "tool_bad_timeout_string",
                mutated(lambda d: d["tools"][0].update(default_timeout_s="1")),
                "INVALID_MANIFEST",
            ),
            (
                "parameters_not_object",
                mutated(lambda d: d["tools"][0].update(parameters=[])),
                "INVALID_MANIFEST",
            ),
            (
                "parameters_unknown_field",
                mutated(
                    lambda d: d["tools"][0]["parameters"].update(extra=1)
                ),
                "INVALID_MANIFEST",
            ),
            (
                "parameters_unknown_allowed",
                mutated(
                    lambda d: d["tools"][0]["parameters"].update(
                        unknown_fields="allow"
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "parameters_fields_not_object",
                mutated(
                    lambda d: d["tools"][0]["parameters"].update(fields=[])
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_unknown_field",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"]["text"].update(
                        extra=1
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_bad_type",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"]["text"].update(
                        type="decimal"
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_bad_required",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"]["text"].update(
                        required="yes"
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_bad_choices",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"]["text"].update(
                        choices={"a": 1}
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_bad_bounds",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"].update(
                        n={
                            "type": "integer",
                            "min_value": 5,
                            "max_value": 1,
                        }
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_array_missing_items",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"].update(
                        arr={"type": "array"}
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_object_missing_fields",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"].update(
                        obj={"type": "object"}
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "descriptor_nested_unknown_allowed",
                mutated(
                    lambda d: d["tools"][0]["parameters"]["fields"].update(
                        obj={
                            "type": "object",
                            "unknown_fields": "allow",
                            "fields": {},
                        }
                    )
                ),
                "INVALID_MANIFEST",
            ),
            (
                "hooks_not_object",
                mutated(lambda d: d.update(hooks=[])),
                "INVALID_MANIFEST",
            ),
            (
                "hooks_unknown_name",
                mutated(lambda d: d["hooks"].update(on_boot="start-hook")),
                "INVALID_MANIFEST",
            ),
            (
                "hooks_bad_binding",
                mutated(lambda d: d["hooks"].update(on_start="bad key")),
                "INVALID_MANIFEST",
            ),
        ]
        for name, manifest, expected_code in cases:
            with self.subTest(case=name):
                receipt = loader.load_manifest(manifest, binding)
                self.assertEqual(receipt.status, "error")
                self.assertEqual(receipt.code, expected_code)
                self.assertEqual(
                    runtime.start_plugin(PLUGIN_ID).code, "PLUGIN_NOT_FOUND"
                )
                self.assertEqual(runtime.list_tools(Authorization.of(PERMISSION)), [])
                self.assertEqual(calls, [])

        loaded = loader.load_manifest(base_json, binding)
        self.assertEqual(
            (loaded.status, loaded.code), ("ok", "MANIFEST_LOADED")
        )
        self.assertEqual(runtime.start_plugin(PLUGIN_ID).code, "STARTED")
        invoked = runtime.invoke(
            ToolRequest("req-ok", TOOL_ID, {"text": "ok"}),
            Authorization.of(PERMISSION),
        )
        self.assertEqual(invoked.code, "OK")
        self.assertEqual(calls, ["called"])

    def test_manifest_binding_mismatch_injection_and_runtime_conflicts_are_atomic(self) -> None:
        runtime = ToolRuntime()
        loader = ManifestLoader(runtime)
        calls: list[str] = []
        handler = lambda arguments, context: calls.append("called") or {}
        good_binding = _binding(handler=handler)
        good_manifest = _valid_manifest()
        good_json = json.dumps(good_manifest, ensure_ascii=False)

        bad_bindings: list[tuple[str, Any]] = [
            ("none", None),
            ("mapping", {}),
            (
                "bad_plugin_id",
                ManifestPluginBinding(
                    "1bad",
                    PLUGIN_VERSION,
                    good_binding.tools,
                    good_binding.hooks,
                ),
            ),
            (
                "bad_plugin_version",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    "1.0",
                    good_binding.tools,
                    good_binding.hooks,
                ),
            ),
            (
                "raw_callable_tool",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    {BINDING_KEY: handler},  # type: ignore[dict-item]
                    good_binding.hooks,
                ),
            ),
            (
                "bad_tool_binding_id",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    {
                        BINDING_KEY: ManifestToolBinding(
                            "1bad", frozenset({PERMISSION}), handler
                        )
                    },
                    good_binding.hooks,
                ),
            ),
            (
                "bad_tool_binding_permissions",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    {
                        BINDING_KEY: ManifestToolBinding(
                            TOOL_ID, ["bad perm"], handler  # type: ignore[arg-type]
                        )
                    },
                    good_binding.hooks,
                ),
            ),
            (
                "bad_tool_binding_handler",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    {
                        BINDING_KEY: ManifestToolBinding(
                            TOOL_ID,
                            frozenset({PERMISSION}),
                            None,  # type: ignore[arg-type]
                        )
                    },
                    good_binding.hooks,
                ),
            ),
            (
                "raw_callable_hook",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    good_binding.tools,
                    {"start-hook": lambda: None},  # type: ignore[dict-item]
                ),
            ),
            (
                "bad_hook_binding_key",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    good_binding.tools,
                    {
                        "bad key": ManifestHookBinding(
                            "on_start", lambda: None
                        )
                    },
                ),
            ),
            (
                "bad_hook_stage",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    good_binding.tools,
                    {
                        "start-hook": ManifestHookBinding(
                            "on_boot", lambda: None
                        )
                    },
                ),
            ),
            (
                "duplicate_hook_stage",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    good_binding.tools,
                    {
                        "start-hook": ManifestHookBinding(
                            "on_start", lambda: None
                        ),
                        "other-start": ManifestHookBinding(
                            "on_start", lambda: None
                        ),
                    },
                ),
            ),
            (
                "duplicate_tool_id_binding",
                ManifestPluginBinding(
                    PLUGIN_ID,
                    PLUGIN_VERSION,
                    {
                        "first": ManifestToolBinding(
                            TOOL_ID,
                            frozenset({PERMISSION}),
                            handler,
                        ),
                        "second": ManifestToolBinding(
                            TOOL_ID,
                            frozenset({PERMISSION}),
                            handler,
                        ),
                    },
                    good_binding.hooks,
                ),
            ),
        ]
        for name, binding in bad_bindings:
            with self.subTest(bad_binding=name):
                receipt = loader.load_manifest(good_json, binding)
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("error", "INVALID_BINDING"),
                )
                self.assertEqual(
                    runtime.start_plugin(PLUGIN_ID).code, "PLUGIN_NOT_FOUND"
                )
                self.assertEqual(calls, [])

        mismatch_manifests: list[tuple[str, dict[str, Any], ManifestPluginBinding]] = []
        m = copy.deepcopy(good_manifest)
        m["plugin"]["id"] = "synthetic.other"
        mismatch_manifests.append(("plugin_id", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["plugin"]["version"] = "1.0.1"
        mismatch_manifests.append(("plugin_version", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["tools"][0]["id"] = "synthetic.other.tool"
        mismatch_manifests.append(("tool_id", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["tools"][0]["permissions"] = [PERMISSION, "synthetic.extra"]
        mismatch_manifests.append(("permission_widen", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["tools"][0]["permissions"] = []
        mismatch_manifests.append(("permission_narrow", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["tools"][0]["binding"] = "missing-binding"
        mismatch_manifests.append(("missing_binding", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["tools"][0]["binding"] = "start-hook"
        mismatch_manifests.append(("tool_uses_hook_binding", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["hooks"]["on_start"] = "missing-hook"
        mismatch_manifests.append(("missing_hook_binding", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["hooks"]["on_start"] = BINDING_KEY
        mismatch_manifests.append(("hook_uses_tool_binding", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["hooks"]["on_start"] = "uninstall-hook"
        m["hooks"]["on_uninstall"] = "start-hook"
        mismatch_manifests.append(("hook_stage_swap", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["hooks"]["on_disable"] = "start-hook"
        mismatch_manifests.append(("hook_binding_reuse", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["hooks"].pop("on_uninstall")
        mismatch_manifests.append(("hook_omitted", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m.pop("hooks")
        mismatch_manifests.append(("hooks_omitted_all", m, good_binding))
        m = copy.deepcopy(good_manifest)
        m["tools"][0]["binding"] = "echo"
        missing_tool_binding = ManifestPluginBinding(
            PLUGIN_ID,
            PLUGIN_VERSION,
            {},
            good_binding.hooks,
        )
        mismatch_manifests.append(
            ("binding_lacks_tool", m, missing_tool_binding)
        )
        wrong_tool_binding = _binding(
            handler=handler,
            tool_id="synthetic.other.tool",
        )
        mismatch_manifests.append(("binding_tool_identity", m, wrong_tool_binding))
        wrong_permissions = _binding(
            handler=handler,
            permissions=frozenset({PERMISSION, "synthetic.extra"}),
        )
        mismatch_manifests.append(
            ("binding_permission_extra", m, wrong_permissions)
        )
        for name, manifest, binding in mismatch_manifests:
            with self.subTest(mismatch=name):
                receipt = loader.load_manifest(
                    json.dumps(manifest, ensure_ascii=False), binding
                )
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("error", "BINDING_MISMATCH"),
                )
                self.assertEqual(
                    runtime.start_plugin(PLUGIN_ID).code, "PLUGIN_NOT_FOUND"
                )
                self.assertEqual(
                    runtime.list_tools(Authorization.of(PERMISSION)), []
                )
                self.assertEqual(calls, [])

        loaded = loader.load_manifest(good_json, good_binding)
        self.assertEqual(loaded.code, "MANIFEST_LOADED")
        duplicate_load = loader.load_manifest(good_json, good_binding)
        self.assertEqual(
            (duplicate_load.status, duplicate_load.code),
            ("error", "PLUGIN_ALREADY_REGISTERED"),
        )
        self.assertEqual(calls, [])

        # Tool ID collision is atomic: no first tool or plugin remains registered.
        collision_runtime = ToolRuntime()
        collision_loader = ManifestLoader(collision_runtime)
        existing = make_spec(
            "existing",
            "taken.tool",
            permission="existing.run",
            parameters={},
        )
        self.assertEqual(
            collision_runtime.register_plugin(existing).code,
            "PLUGIN_REGISTERED",
        )
        collision_manifest = {
            "manifest_version": 1,
            "plugin": {
                "id": "atomic.plugin",
                "version": "1.0.0",
            },
            "compatibility": {
                "runtime_api_min": 1,
                "runtime_api_max": 1,
            },
            "tools": [
                {
                    "id": "atomic.first",
                    "description": "First atomic tool.",
                    "binding": "first",
                    "permissions": ["atomic.run"],
                    "parameters": {
                        "type": "object",
                        "unknown_fields": "reject",
                        "fields": {},
                    },
                },
                {
                    "id": "taken.tool",
                    "description": "Colliding atomic tool.",
                    "binding": "taken",
                    "permissions": ["atomic.run"],
                    "parameters": {
                        "type": "object",
                        "unknown_fields": "reject",
                        "fields": {},
                    },
                },
            ],
        }
        collision_binding = ManifestPluginBinding(
            "atomic.plugin",
            "1.0.0",
            {
                "first": ManifestToolBinding(
                    "atomic.first",
                    frozenset({"atomic.run"}),
                    lambda arguments, context: {},
                ),
                "taken": ManifestToolBinding(
                    "taken.tool",
                    frozenset({"atomic.run"}),
                    lambda arguments, context: {},
                ),
            },
        )
        collision_receipt = collision_loader.load_manifest(
            json.dumps(collision_manifest), collision_binding
        )
        self.assertEqual(
            (collision_receipt.status, collision_receipt.code),
            ("error", "TOOL_ALREADY_REGISTERED"),
        )
        self.assertEqual(
            collision_runtime.start_plugin("atomic.plugin").code,
            "PLUGIN_NOT_FOUND",
        )
        self.assertEqual(
            collision_runtime.list_tools(Authorization.of("atomic.run")), []
        )
        retry_manifest = copy.deepcopy(collision_manifest)
        retry_manifest["tools"] = [retry_manifest["tools"][0]]
        retry_manifest["tools"][0]["binding"] = "first"
        retry_binding = ManifestPluginBinding(
            "atomic.plugin",
            "1.0.0",
            {
                "first": ManifestToolBinding(
                    "atomic.first",
                    frozenset({"atomic.run"}),
                    lambda arguments, context: {},
                )
            },
        )
        retried = collision_loader.load_manifest(
            json.dumps(retry_manifest), retry_binding
        )
        self.assertEqual(
            (retried.status, retried.code),
            ("ok", "MANIFEST_LOADED"),
        )
        self.assertEqual(retried.tools, ("atomic.first",))

    def test_manifest_hook_stage_contract_and_no_hook_plugin(self) -> None:
        runtime = ToolRuntime()
        loader = ManifestLoader(runtime)
        events: list[str] = []
        auth = Authorization.of(PERMISSION)

        def hooks() -> dict[str, Any]:
            return {
                "start": ManifestHookBinding(
                    "on_start", lambda: events.append("start")
                ),
                "disable": ManifestHookBinding(
                    "on_disable", lambda: events.append("disable")
                ),
                "uninstall": ManifestHookBinding(
                    "on_uninstall", lambda: events.append("uninstall")
                ),
            }

        handler = lambda arguments, context: {"text": arguments["text"]}
        binding = ManifestPluginBinding(
            PLUGIN_ID,
            PLUGIN_VERSION,
            {
                BINDING_KEY: ManifestToolBinding(
                    TOOL_ID, frozenset({PERMISSION}), handler
                )
            },
            hooks(),
        )
        manifest = _valid_manifest()
        manifest["hooks"] = {
            "on_start": "start",
            "on_disable": "disable",
            "on_uninstall": "uninstall",
        }
        swapped = copy.deepcopy(manifest)
        swapped["hooks"]["on_start"] = "uninstall"
        swapped["hooks"]["on_uninstall"] = "start"
        reused = copy.deepcopy(manifest)
        reused["hooks"]["on_disable"] = "start"
        omitted = copy.deepcopy(manifest)
        omitted["hooks"].pop("on_uninstall")
        omitted_all = copy.deepcopy(manifest)
        omitted_all.pop("hooks")
        for name, bad_manifest in (
            ("swap", swapped),
            ("reuse", reused),
            ("omit", omitted),
            ("omit_all", omitted_all),
        ):
            with self.subTest(hook_case=name):
                receipt = loader.load_manifest(
                    json.dumps(bad_manifest), binding
                )
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("error", "BINDING_MISMATCH"),
                )
                self.assertEqual(events, [])
                self.assertEqual(
                    runtime.start_plugin(PLUGIN_ID).code, "PLUGIN_NOT_FOUND"
                )
                self.assertEqual(runtime.list_tools(auth), [])

        duplicate_stage_binding = ManifestPluginBinding(
            PLUGIN_ID,
            PLUGIN_VERSION,
            binding.tools,
            {
                "start": ManifestHookBinding(
                    "on_start", lambda: events.append("wrong")
                ),
                "extra": ManifestHookBinding(
                    "on_start", lambda: events.append("wrong")
                ),
            },
        )
        duplicate_receipt = loader.load_manifest(
            json.dumps(manifest), duplicate_stage_binding
        )
        self.assertEqual(
            (duplicate_receipt.status, duplicate_receipt.code),
            ("error", "INVALID_BINDING"),
        )
        self.assertEqual(events, [])
        self.assertEqual(
            runtime.start_plugin(PLUGIN_ID).code, "PLUGIN_NOT_FOUND"
        )

        loaded = loader.load_manifest(json.dumps(manifest), binding)
        self.assertEqual(
            (loaded.status, loaded.code), ("ok", "MANIFEST_LOADED")
        )
        self.assertEqual(runtime.start_plugin(PLUGIN_ID).code, "STARTED")
        self.assertEqual(events, ["start"])
        self.assertEqual(runtime.disable_plugin(PLUGIN_ID).code, "DISABLED")
        self.assertEqual(events, ["start", "disable"])
        self.assertEqual(runtime.start_plugin(PLUGIN_ID).code, "STARTED")
        self.assertEqual(
            runtime.uninstall_plugin(PLUGIN_ID).code, "UNINSTALLED"
        )
        self.assertEqual(
            events, ["start", "disable", "start", "disable", "uninstall"]
        )

        # Hookless plugins keep working, and manifest-declared metadata such
        # as description/parameters/timeout is applied without host hooks.
        nohook_runtime = ToolRuntime()
        nohook_loader = ManifestLoader(nohook_runtime)
        nohook_binding = ManifestPluginBinding(
            "synthetic.nohook",
            "1.0.0",
            {
                "echo": ManifestToolBinding(
                    "synthetic.nohook.echo",
                    frozenset({"synthetic.nohook.run"}),
                    handler,
                )
            },
            {},
        )
        nohook_manifest = {
            "manifest_version": 1,
            "plugin": {
                "id": "synthetic.nohook",
                "version": "1.0.0",
            },
            "compatibility": {
                "runtime_api_min": 1,
                "runtime_api_max": 1,
            },
            "tools": [
                {
                    "id": "synthetic.nohook.echo",
                    "description": "Declared by manifest.",
                    "binding": "echo",
                    "permissions": ["synthetic.nohook.run"],
                    "parameters": {
                        "type": "object",
                        "unknown_fields": "reject",
                        "fields": {
                            "text": {
                                "type": "string",
                                "required": True,
                                "min_length": 2,
                                "max_length": 4,
                            }
                        },
                    },
                    "default_timeout_s": 1.5,
                }
            ],
        }
        with_hooks = copy.deepcopy(nohook_manifest)
        with_hooks["hooks"] = {"on_start": "missing"}
        rejected_hooks = nohook_loader.load_manifest(
            json.dumps(with_hooks), nohook_binding
        )
        self.assertEqual(
            (rejected_hooks.status, rejected_hooks.code),
            ("error", "BINDING_MISMATCH"),
        )
        self.assertEqual(
            nohook_runtime.start_plugin("synthetic.nohook").code,
            "PLUGIN_NOT_FOUND",
        )
        loaded_nohook = nohook_loader.load_manifest(
            json.dumps(nohook_manifest), nohook_binding
        )
        self.assertEqual(loaded_nohook.code, "MANIFEST_LOADED")
        self.assertEqual(
            nohook_runtime.start_plugin("synthetic.nohook").code, "STARTED"
        )
        nohook_auth = Authorization.of("synthetic.nohook.run")
        entry = nohook_runtime.list_tools(nohook_auth)[0]
        self.assertEqual(entry["description"], "Declared by manifest.")
        self.assertEqual(entry["default_timeout_s"], 1.5)
        self.assertEqual(
            entry["parameters"]["fields"]["text"]["min_length"], 2
        )
        self.assertEqual(
            entry["parameters"]["fields"]["text"]["max_length"], 4
        )
        ok = nohook_runtime.invoke(
            ToolRequest(
                "req-nohook-ok",
                "synthetic.nohook.echo",
                {"text": "ok"},
            ),
            nohook_auth,
        )
        self.assertEqual(ok.code, "OK")
        bad = nohook_runtime.invoke(
            ToolRequest(
                "req-nohook-bad",
                "synthetic.nohook.echo",
                {"text": "x"},
            ),
            nohook_auth,
        )
        self.assertEqual(bad.code, "INVALID_ARGUMENTS")
        self.assertEqual(
            nohook_runtime.disable_plugin("synthetic.nohook").code,
            "DISABLED",
        )
        self.assertEqual(
            nohook_runtime.uninstall_plugin("synthetic.nohook").code,
            "UNINSTALLED",
        )


if __name__ == "__main__":
    unittest.main()

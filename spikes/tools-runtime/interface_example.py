"""Small in-process JSON interface demo using only synthetic memory state."""

from __future__ import annotations

import json
from typing import Any

from tools_runtime import (
    Authorization,
    ParamSpec,
    PluginSpec,
    ToolInterfaceAdapter,
    ToolRuntime,
    ToolSpec,
)


def _message(
    operation: str, message_id: str, **fields: Any
) -> str:
    return json.dumps(
        {
            "version": 1,
            "operation": operation,
            "message_id": message_id,
            **fields,
        },
        ensure_ascii=False,
    )


def _emit(label: str, raw: str) -> dict[str, Any]:
    parsed = json.loads(raw)
    print(
        f"{label}: "
        + json.dumps(parsed, ensure_ascii=False, sort_keys=True)
    )
    return parsed


def main() -> int:
    handler_calls = 0

    def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
        nonlocal handler_calls
        handler_calls += 1
        return {
            "text": arguments["text"],
            "handler_calls": handler_calls,
        }

    runtime = ToolRuntime()
    spec = PluginSpec(
        plugin_id="demo",
        tools=(
            ToolSpec(
                tool_id="demo.echo",
                description="Echo synthetic text in memory.",
                parameters={
                    "text": ParamSpec("string", min_length=1, max_length=20)
                },
                permissions=frozenset({"demo.run"}),
                handler=handler,
                default_timeout_s=1.0,
            ),
        ),
    )
    runtime.register_plugin(spec)
    runtime.start_plugin("demo")
    adapter = ToolInterfaceAdapter(runtime)
    auth = Authorization.of("demo.run")

    listed = _emit(
        "catalog",
        adapter.handle(_message("list_tools", "m-catalog"), auth),
    )
    invoke = {
        "request_id": "req-example-1",
        "tool_id": "demo.echo",
        "arguments": {"text": "hello"},
    }
    first = _emit(
        "invoke",
        adapter.handle(
            _message("invoke", "m-invoke-1", **invoke), auth
        ),
    )
    duplicate = _emit(
        "invoke duplicate",
        adapter.handle(
            _message("invoke", "m-invoke-2", **invoke), auth
        ),
    )
    queried = _emit(
        "query",
        adapter.handle(
            _message(
                "query_receipt",
                "m-query",
                request_id="req-example-1",
                tool_id="demo.echo",
            ),
            auth,
        ),
    )
    forged = _emit(
        "forged authorization field",
        adapter.handle(
            _message(
                "invoke",
                "m-forged",
                request_id="req-forged",
                tool_id="demo.echo",
                arguments={"text": "should not run"},
                authorization={"permissions": ["demo.run"]},
            ),
            Authorization(),
        ),
    )

    revoked_auth = Authorization()
    revoked_catalog = _emit(
        "catalog after revoke",
        adapter.handle(
            _message("list_tools", "m-catalog-revoked"), revoked_auth
        ),
    )
    revoked_invoke = _emit(
        "invoke after revoke",
        adapter.handle(
            _message("invoke", "m-revoked", **invoke), revoked_auth
        ),
    )
    revoked_query = _emit(
        "query after revoke",
        adapter.handle(
            _message(
                "query_receipt",
                "m-query-revoked",
                request_id="req-example-1",
                tool_id="demo.echo",
            ),
            revoked_auth,
        ),
    )

    runtime.disable_plugin("demo")
    disabled_catalog = _emit(
        "catalog while disabled",
        adapter.handle(
            _message("list_tools", "m-catalog-disabled"), auth
        ),
    )
    disabled_invoke = _emit(
        "invoke while disabled",
        adapter.handle(
            _message(
                "invoke",
                "m-disabled",
                request_id="req-example-2",
                tool_id="demo.echo",
                arguments={"text": "disabled"},
            ),
            auth,
        ),
    )
    disabled_query = _emit(
        "query while disabled",
        adapter.handle(
            _message(
                "query_receipt",
                "m-query-disabled",
                request_id="req-example-1",
                tool_id="demo.echo",
            ),
            auth,
        ),
    )

    checks = [
        listed["ok"] and len(listed["result"]) == 1,
        first["result"]["status"] == "ok",
        duplicate["result"] == first["result"],
        queried["result"]["state"] == "terminal",
        not forged["ok"]
        and forged["error"]["code"] == "UNKNOWN_FIELD",
        revoked_catalog["result"] == [],
        revoked_invoke["result"]["code"] == "PERMISSION_DENIED",
        revoked_query["result"]["code"] == "PERMISSION_DENIED",
        disabled_catalog["result"] == [],
        disabled_invoke["result"]["code"] == "TOOL_UNAVAILABLE",
        disabled_query["result"]["state"] == "tool_unavailable",
        handler_calls == 1,
    ]
    print("handler_calls:", handler_calls)
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())

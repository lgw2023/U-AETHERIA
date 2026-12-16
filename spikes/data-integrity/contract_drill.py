#!/usr/bin/env python3
"""D14 面向 A 系列 Core 的数据工程接口、能力边界与可执行合同验证。

参考仓库契约（docs/api/engineering-contract-standard.md、data-contracts.md、errors.md、
docs/database/ownership-and-transaction-contract.md）定义的测试专用窄接口：
只读能力声明、作用域聚合摘要、迁移预检与始终拒绝的激活请求；使用合成适配器在
工具自建 .runtime/life-* 工作区上执行合同验证。无外部路径、无 Host/Core 调用、
无真实数据、无联网、无真实激活；请求/错误不回显原始输入、敏感内容或路径。
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sqlite3
import sys
import time
import unittest
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import migration_drill as md  # noqa: E402

REPORT_FORMAT = "u-aetheria.core-contract-drill-report-v1"
REPORT_VERSION = 1
RESPONSE_FORMAT = "u-aetheria.core-contract-response-v1"
RESPONSE_VERSION = 1
CONTRACT_NAME = "u-aetheria.a-series-core-data-engineering"
CONTRACT_VERSION = 1
OPERATIONS = (
    "capabilities.describe",
    "data.scope_summary",
    "migration.preflight",
    "activation.request",
)
KNOWN_PERMISSIONS = (
    "data.contract.describe",
    "data.inspect",
    "data.migration.preflight",
    "data.activation",
)
READ_CAPABILITIES = (
    "data.contract.describe",
    "data.inspect",
    "data.migration.preflight",
)
OP_REQUIRED_PERMISSION = {
    "capabilities.describe": "data.contract.describe",
    "data.scope_summary": "data.inspect",
    "migration.preflight": "data.migration.preflight",
    "activation.request": "data.activation",
}
OP_ALLOWED_REQUEST_KEYS = {
    "capabilities.describe": frozenset({"contract_version", "operation"}),
    "data.scope_summary": frozenset(
        {"contract_version", "operation", "scope", "fields", "expected_version"}
    ),
    "migration.preflight": frozenset(
        {"contract_version", "operation", "scope", "fields", "params"}
    ),
    "activation.request": frozenset({"contract_version", "operation", "scope"}),
}
OP_REQUIRED_REQUEST_KEYS = {
    "capabilities.describe": frozenset({"contract_version", "operation"}),
    "data.scope_summary": frozenset(
        {"contract_version", "operation", "scope", "fields"}
    ),
    "migration.preflight": frozenset(
        {"contract_version", "operation", "scope", "fields", "params"}
    ),
    "activation.request": frozenset({"contract_version", "operation", "scope"}),
}
SUMMARY_FIELDS = (
    "active_count",
    "deleted_count",
    "total_count",
    "scope_state_version",
)
PREFLIGHT_FIELDS = (
    "eligible",
    "from_version",
    "to_version",
    "target_version",
    "applied_steps",
    "manifest_sha256",
)
OP_FIELD_WHITELIST = {
    "data.scope_summary": SUMMARY_FIELDS,
    "migration.preflight": PREFLIGHT_FIELDS,
}
CONTEXT_KEYS = frozenset(
    {
        "principal_id",
        "owner_id",
        "character_ids",
        "permissions",
        "permission_version",
        "session_mode",
        "authority_verified",
    }
)
SAFE_ID_RE = re.compile(r"^[a-z][a-z0-9-]{2,31}$")
CAPABILITY_BOUNDARIES = {
    "read_only": True,
    "synthetic_adapter_only": True,
    "write_operations": False,
    "activation_supported": False,
    "external_paths_allowed": False,
    "schema_migration_execution": False,
    "backup_restore_execution": False,
    "host_core_invocation": False,
    "network_required": False,
}
ERROR_MAPPINGS: dict[str, dict[str, Any]] = {
    "schema_validation_failed": {
        "api_code": "schema_validation_failed",
        "http_status": 400,
        "retryable": False,
        "message_key": "contract.schema_validation_failed",
        "no_activation": False,
    },
    "field_not_allowed": {
        "api_code": "invalid_request",
        "http_status": 400,
        "retryable": False,
        "message_key": "contract.field_not_allowed",
        "no_activation": False,
    },
    "unsupported_contract_version": {
        "api_code": "invalid_request",
        "http_status": 400,
        "retryable": False,
        "message_key": "contract.unsupported_contract_version",
        "no_activation": False,
    },
    "unsupported_operation": {
        "api_code": "unsupported_capability",
        "http_status": 422,
        "retryable": False,
        "message_key": "contract.unsupported_operation",
        "no_activation": False,
    },
    "unsupported_schema_version": {
        "api_code": "unsupported_capability",
        "http_status": 422,
        "retryable": False,
        "message_key": "contract.unsupported_schema_version",
        "no_activation": False,
    },
    "permission_denied": {
        "api_code": "permission_denied",
        "http_status": 403,
        "retryable": False,
        "message_key": "contract.permission_denied",
        "no_activation": False,
    },
    "not_found": {
        "api_code": "not_found",
        "http_status": 404,
        "retryable": False,
        "message_key": "contract.not_found",
        "no_activation": False,
    },
    "version_conflict": {
        "api_code": "version_conflict",
        "http_status": 409,
        "retryable": False,
        "message_key": "contract.version_conflict",
        "no_activation": False,
    },
    "offline_activation_forbidden": {
        "api_code": "policy_rejected",
        "http_status": 422,
        "retryable": False,
        "message_key": "contract.offline_activation_forbidden",
        "no_activation": True,
    },
    "unsupported_without_authority": {
        "api_code": "unsupported_capability",
        "http_status": 422,
        "retryable": False,
        "message_key": "contract.unsupported_without_authority",
        "no_activation": True,
    },
    "dependency_unavailable": {
        "api_code": "dependency_unavailable",
        "http_status": 503,
        "retryable": True,
        "message_key": "contract.dependency_unavailable",
        "no_activation": False,
    },
}
SCENARIO_NAMES = (
    "contract_surface_and_versions",
    "scope_fields_permissions",
    "activation_and_error_mapping",
    "sanitization_and_source_protection",
)


class ContractDrillError(Exception):
    """D14 合成适配器/合同演练内部配置错误。"""


def _error_response(
    request_id: str, operation_label: str, contract_code: str
) -> dict[str, Any]:
    mapping = ERROR_MAPPINGS.get(contract_code)
    if mapping is None:
        raise ContractDrillError("unknown contract error code")
    error = {"contract_code": contract_code}
    error.update(mapping)
    return {
        "format": RESPONSE_FORMAT,
        "format_version": RESPONSE_VERSION,
        "contract_version": CONTRACT_VERSION,
        "request_id": request_id,
        "operation": operation_label,
        "ok": False,
        "result": None,
        "error": error,
    }


def _success_response(
    request_id: str, operation: str, result: dict[str, Any]
) -> dict[str, Any]:
    return {
        "format": RESPONSE_FORMAT,
        "format_version": RESPONSE_VERSION,
        "contract_version": CONTRACT_VERSION,
        "request_id": request_id,
        "operation": operation,
        "ok": True,
        "result": result,
        "error": None,
    }


def _safe_operation_label(value: Any) -> str:
    if isinstance(value, str) and value in OPERATIONS:
        return value
    return "invalid"


def _capability_manifest() -> dict[str, Any]:
    return {
        "contract_name": CONTRACT_NAME,
        "contract_version": CONTRACT_VERSION,
        "supported_operations": list(OPERATIONS),
        "capabilities": list(READ_CAPABILITIES),
        "read_only": True,
        "activation_supported": False,
        "activation_performed": False,
        "offline_activation_allowed": False,
        "boundaries": dict(CAPABILITY_BOUNDARIES),
        "field_whitelist": {
            "data.scope_summary": list(SUMMARY_FIELDS),
            "migration.preflight": list(PREFLIGHT_FIELDS),
        },
        "error_codes": sorted(ERROR_MAPPINGS),
    }


class SyntheticCoreAdapter:
    """测试专用合成适配器：只读作用域摘要 + 迁移预检，不接入真实 Core。"""

    def __init__(
        self,
        ws: lc.Workspace,
        *,
        catalog: md.MigrationCatalog | None = None,
        owns_workspace: bool = False,
    ):
        self.ws = ws
        self.owns_workspace = owns_workspace
        self.catalog = catalog or md.load_migration_catalog()
        source = cd.guard_workspace_file(
            ws.root, ws.source_path, "synthetic contract source", ContractDrillError
        )
        self.source_sha256_before = cd.sha256_file(source)
        try:
            conn = cd.connect_readonly(source, timeout=0.25)
        except sqlite3.Error as exc:
            raise ContractDrillError("cannot open synthetic contract source") from exc
        self._conn: sqlite3.Connection | None = conn
        self._request_counter = 0
        self.activation_count = 0
        self.closed = False

    @classmethod
    def create(
        cls, *, item_count_per_scope: int = 12, deleted_every: int = 7
    ) -> "SyntheticCoreAdapter":
        ws = lc.Workspace.create()
        try:
            mt.create_synthetic_source(
                ws,
                item_count_per_scope=item_count_per_scope,
                deleted_every=deleted_every,
                with_fts=False,
            )
            return cls(ws, owns_workspace=True)
        except BaseException:
            ws.cleanup()
            raise

    def _next_request_id(self) -> str:
        self._request_counter += 1
        return f"req-d14-{self._request_counter:04d}"

    def _source_unchanged(self) -> bool:
        try:
            return cd.sha256_file(self.ws.source_path) == self.source_sha256_before
        except OSError:
            return False

    def cleanup_info(self) -> dict[str, Any]:
        return {
            "workspace_removed": not os.path.lexists(self.ws.root),
            "cleanup_scope": "current_workspace_only",
        }

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        if self.owns_workspace and self.ws is not None:
            if os.path.lexists(self.ws.root):
                self.ws.cleanup()
        self.closed = True

    @staticmethod
    def _validate_context(context: Any) -> str | None:
        if not isinstance(context, dict):
            return "schema_validation_failed"
        if set(context) != CONTEXT_KEYS:
            return "field_not_allowed"
        for key in ("principal_id", "owner_id"):
            value = context[key]
            if not isinstance(value, str) or not SAFE_ID_RE.fullmatch(value):
                return "schema_validation_failed"
        chars = context["character_ids"]
        if (
            not isinstance(chars, list)
            or not chars
            or len(chars) > 16
            or any(
                not isinstance(item, str) or not SAFE_ID_RE.fullmatch(item)
                for item in chars
            )
            or len(set(chars)) != len(chars)
        ):
            return "schema_validation_failed"
        permissions = context["permissions"]
        if (
            not isinstance(permissions, list)
            or len(permissions) > 16
            or any(
                not isinstance(item, str) or item not in KNOWN_PERMISSIONS
                for item in permissions
            )
            or len(set(permissions)) != len(permissions)
        ):
            return "schema_validation_failed"
        version = context["permission_version"]
        if not cd.is_int(version) or version < 1 or version > 2**63 - 1:
            return "schema_validation_failed"
        if context["session_mode"] not in ("offline", "online"):
            return "schema_validation_failed"
        if not isinstance(context["authority_verified"], bool):
            return "schema_validation_failed"
        return None

    @staticmethod
    def _validate_scope(scope: Any) -> str | None:
        if not isinstance(scope, dict):
            return "schema_validation_failed"
        if set(scope) != {"owner_id", "character_id"}:
            return "field_not_allowed"
        for key in ("owner_id", "character_id"):
            value = scope[key]
            if not isinstance(value, str) or not SAFE_ID_RE.fullmatch(value):
                return "schema_validation_failed"
        return None

    @staticmethod
    def _validate_fields(
        fields: Any, allowed: tuple[str, ...]
    ) -> str | None:
        if (
            not isinstance(fields, list)
            or not fields
            or len(fields) > len(allowed) + 4
            or any(not isinstance(item, str) for item in fields)
            or len(set(fields)) != len(fields)
        ):
            return "schema_validation_failed"
        if any(item not in allowed for item in fields):
            return "field_not_allowed"
        return None

    def invoke(self, context: Any, request: Any) -> dict[str, Any]:
        request_id = self._next_request_id()
        op_label = (
            _safe_operation_label(request.get("operation"))
            if isinstance(request, dict)
            else "invalid"
        )
        if not isinstance(request, dict):
            return _error_response(request_id, "invalid", "schema_validation_failed")
        if "contract_version" not in request or "operation" not in request:
            return _error_response(request_id, op_label, "schema_validation_failed")
        contract_version = request["contract_version"]
        if not cd.is_int(contract_version):
            return _error_response(request_id, op_label, "schema_validation_failed")
        operation = request["operation"]
        if not isinstance(operation, str):
            return _error_response(request_id, op_label, "schema_validation_failed")
        if contract_version != CONTRACT_VERSION:
            return _error_response(
                request_id, op_label, "unsupported_contract_version"
            )
        if operation not in OPERATIONS:
            return _error_response(request_id, "invalid", "unsupported_operation")
        context_error = self._validate_context(context)
        if context_error is not None:
            return _error_response(request_id, operation, context_error)
        allowed_keys = OP_ALLOWED_REQUEST_KEYS[operation]
        if any(not isinstance(key, str) for key in request) or not set(
            request
        ).issubset(allowed_keys):
            return _error_response(request_id, operation, "field_not_allowed")
        if not OP_REQUIRED_REQUEST_KEYS[operation].issubset(request):
            return _error_response(request_id, operation, "schema_validation_failed")
        if OP_REQUIRED_PERMISSION[operation] not in context["permissions"]:
            return _error_response(request_id, operation, "permission_denied")
        if operation == "capabilities.describe":
            return _success_response(
                request_id, operation, _capability_manifest()
            )
        scope_error = self._validate_scope(request.get("scope"))
        if scope_error is not None:
            return _error_response(request_id, operation, scope_error)
        scope = request["scope"]
        if scope["owner_id"] != context["owner_id"]:
            return _error_response(request_id, operation, "not_found")
        if scope["character_id"] not in context["character_ids"]:
            return _error_response(request_id, operation, "permission_denied")
        if operation == "activation.request":
            if (
                context["session_mode"] != "online"
                or context["authority_verified"] is not True
            ):
                return _error_response(
                    request_id, operation, "offline_activation_forbidden"
                )
            return _error_response(
                request_id, operation, "unsupported_without_authority"
            )
        if operation == "data.scope_summary":
            fields_error = self._validate_fields(request["fields"], SUMMARY_FIELDS)
            if fields_error is not None:
                return _error_response(request_id, operation, fields_error)
            expected_version = request.get("expected_version")
            if "expected_version" in request and (
                not cd.is_int(expected_version) or expected_version < 0
            ):
                return _error_response(
                    request_id, operation, "schema_validation_failed"
                )
            if self._conn is None:
                return _error_response(
                    request_id, operation, "dependency_unavailable"
                )
            try:
                rows = self._conn.execute(
                    "SELECT state, COUNT(*), COALESCE(SUM(version), 0) "
                    "FROM items WHERE owner_id=? AND character_id=? GROUP BY state",
                    (scope["owner_id"], scope["character_id"]),
                ).fetchall()
            except sqlite3.Error:
                return _error_response(
                    request_id, operation, "dependency_unavailable"
                )
            by_state = {str(row[0]): (int(row[1]), int(row[2])) for row in rows}
            active_count = by_state.get("active", (0, 0))[0]
            deleted_count = by_state.get("deleted", (0, 0))[0]
            total_count = active_count + deleted_count
            if total_count <= 0:
                return _error_response(request_id, operation, "not_found")
            scope_state_version = sum(int(row[2]) for row in rows)
            if (
                "expected_version" in request
                and expected_version != scope_state_version
            ):
                return _error_response(request_id, operation, "version_conflict")
            values = {
                "active_count": active_count,
                "deleted_count": deleted_count,
                "total_count": total_count,
                "scope_state_version": scope_state_version,
            }
            data = {field: values[field] for field in request["fields"]}
            return _success_response(request_id, operation, {"data": data})
        if operation == "migration.preflight":
            fields_error = self._validate_fields(request["fields"], PREFLIGHT_FIELDS)
            if fields_error is not None:
                return _error_response(request_id, operation, fields_error)
            params = request["params"]
            if not isinstance(params, dict):
                return _error_response(
                    request_id, operation, "schema_validation_failed"
                )
            if set(params) != {"from_version", "to_version"}:
                if any(not isinstance(key, str) for key in params) or not set(
                    params
                ).issubset({"from_version", "to_version"}):
                    return _error_response(request_id, operation, "field_not_allowed")
                return _error_response(
                    request_id, operation, "schema_validation_failed"
                )
            from_version = params["from_version"]
            to_version = params["to_version"]
            if not cd.is_int(from_version) or not cd.is_int(to_version):
                return _error_response(
                    request_id, operation, "schema_validation_failed"
                )
            if (
                from_version not in self.catalog.supported_source_versions
                or to_version != self.catalog.target_version
                or from_version > to_version
            ):
                return _error_response(
                    request_id, operation, "unsupported_schema_version"
                )
            applied = [
                step.number
                for step in self.catalog.steps
                if from_version < step.number <= to_version
            ]
            values = {
                "eligible": True,
                "from_version": from_version,
                "to_version": to_version,
                "target_version": self.catalog.target_version,
                "applied_steps": applied,
                "manifest_sha256": self.catalog.manifest_digest,
            }
            data = {field: values[field] for field in request["fields"]}
            return _success_response(request_id, operation, {"data": data})
        return _error_response(request_id, operation, "unsupported_operation")

    def handle_json(self, context_text: str, request_text: str) -> dict[str, Any]:
        try:
            if not isinstance(context_text, str) or not isinstance(request_text, str):
                raise ValueError("invalid JSON input")
            context = cd.strict_json_loads(context_text)
            request = cd.strict_json_loads(request_text)
        except (ValueError, TypeError, RecursionError):
            return _error_response(
                self._next_request_id(), "invalid", "schema_validation_failed"
            )
        return self.invoke(context, request)


def _base_context() -> dict[str, Any]:
    return {
        "principal_id": "principal-d14",
        "owner_id": "owner-alpha",
        "character_ids": ["char-alpha"],
        "permissions": list(READ_CAPABILITIES),
        "permission_version": 1,
        "session_mode": "offline",
        "authority_verified": False,
    }


def _summary_request(
    *,
    fields: list[str] | None = None,
    expected_version: int | None = None,
    scope: dict[str, str] | None = None,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "operation": "data.scope_summary",
        "scope": scope or {"owner_id": "owner-alpha", "character_id": "char-alpha"},
        "fields": list(SUMMARY_FIELDS) if fields is None else fields,
    }
    if expected_version is not None:
        request["expected_version"] = expected_version
    return request


def _preflight_request(
    from_version: int = 23,
    to_version: int = 25,
    *,
    fields: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "contract_version": CONTRACT_VERSION,
        "operation": "migration.preflight",
        "scope": {"owner_id": "owner-alpha", "character_id": "char-alpha"},
        "fields": list(PREFLIGHT_FIELDS) if fields is None else fields,
        "params": {"from_version": from_version, "to_version": to_version},
    }


def _activation_request() -> dict[str, Any]:
    return {
        "contract_version": CONTRACT_VERSION,
        "operation": "activation.request",
        "scope": {"owner_id": "owner-alpha", "character_id": "char-alpha"},
    }


def _is_error(response: dict[str, Any], code: str) -> bool:
    mapping = ERROR_MAPPINGS.get(code)
    if mapping is None:
        return False
    if response.get("ok") is not False or not isinstance(response.get("error"), dict):
        return False
    error = response["error"]
    if error.get("contract_code") != code:
        return False
    return all(error.get(key) == value for key, value in mapping.items()) and set(
        error
    ) == {"contract_code", *mapping}


def _scenario_contract_surface(adapter: SyntheticCoreAdapter) -> dict[str, Any]:
    ctx = _base_context()
    describe = adapter.invoke(
        ctx, {"contract_version": CONTRACT_VERSION, "operation": "capabilities.describe"}
    )
    manifest = describe.get("result") if describe.get("ok") else {}
    checks = {
        "describe_ok": bool(describe.get("ok")),
        "describe_manifest_matches": bool(
            isinstance(manifest, dict)
            and manifest.get("contract_name") == CONTRACT_NAME
            and manifest.get("contract_version") == CONTRACT_VERSION
            and tuple(manifest.get("supported_operations", ())) == OPERATIONS
            and manifest.get("read_only") is True
            and manifest.get("activation_supported") is False
            and manifest.get("offline_activation_allowed") is False
            and manifest.get("boundaries") == CAPABILITY_BOUNDARIES
        ),
        "version_bool_rejected": _is_error(
            adapter.invoke(
                ctx,
                {"contract_version": True, "operation": "capabilities.describe"},
            ),
            "schema_validation_failed",
        ),
        "version_float_rejected": _is_error(
            adapter.invoke(
                ctx,
                {"contract_version": 1.0, "operation": "capabilities.describe"},
            ),
            "schema_validation_failed",
        ),
        "version_string_rejected": _is_error(
            adapter.invoke(
                ctx,
                {"contract_version": "1", "operation": "capabilities.describe"},
            ),
            "schema_validation_failed",
        ),
        "unsupported_version_rejected": _is_error(
            adapter.invoke(
                ctx,
                {"contract_version": 2, "operation": "capabilities.describe"},
            ),
            "unsupported_contract_version",
        ),
        "unknown_operation_rejected": _is_error(
            adapter.invoke(
                ctx,
                {"contract_version": CONTRACT_VERSION, "operation": "data.write"},
            ),
            "unsupported_operation",
        ),
        "malformed_request_type_rejected": _is_error(
            adapter.invoke(ctx, ["not-an-object"]),
            "schema_validation_failed",
        ),
        "strict_json_duplicate_rejected": _is_error(
            adapter.handle_json(
                json.dumps(ctx),
                '{"contract_version":1,"operation":"capabilities.describe",'
                '"operation":"capabilities.describe"}',
            ),
            "schema_validation_failed",
        ),
        "strict_json_nan_rejected": _is_error(
            adapter.handle_json(
                json.dumps(ctx),
                '{"contract_version":1,"operation":"capabilities.describe",'
                '"x":NaN}',
            ),
            "schema_validation_failed",
        ),
    }
    return {"passed": all(checks.values()), "checks": checks}


def _scenario_scope_fields(adapter: SyntheticCoreAdapter) -> dict[str, Any]:
    ctx = _base_context()
    full = adapter.invoke(ctx, _summary_request())
    data = full.get("result", {}).get("data") if full.get("ok") else None
    checks: dict[str, bool] = {
        "summary_ok": bool(full.get("ok")) and isinstance(data, dict),
        "summary_counts_consistent": bool(
            isinstance(data, dict)
            and data.get("active_count", 0) > 0
            and data.get("deleted_count", 0) > 0
            and data.get("total_count")
            == data.get("active_count", 0) + data.get("deleted_count", 0)
            and data.get("scope_state_version", 0) > 0
        ),
        "summary_field_whitelist_applied": bool(
            isinstance(data, dict) and set(data) == set(SUMMARY_FIELDS)
        ),
    }
    subset = adapter.invoke(ctx, _summary_request(fields=["active_count"]))
    checks["subset_field_filter"] = bool(
        subset.get("ok")
        and isinstance(subset.get("result"), dict)
        and tuple(subset["result"].get("data", {}).keys()) == ("active_count",)
    )
    version = data["scope_state_version"] if isinstance(data, dict) else -1
    checks["expected_version_match"] = bool(
        adapter.invoke(ctx, _summary_request(expected_version=version)).get("ok")
    )
    checks["expected_version_conflict"] = _is_error(
        adapter.invoke(ctx, _summary_request(expected_version=version + 1)),
        "version_conflict",
    )
    checks["expected_version_bool_rejected"] = _is_error(
        adapter.invoke(ctx, _summary_request(expected_version=True)),
        "schema_validation_failed",
    )
    checks["unknown_field_rejected"] = _is_error(
        adapter.invoke(ctx, _summary_request(fields=["active_count", "content"])),
        "field_not_allowed",
    )
    checks["path_field_rejected"] = _is_error(
        adapter.invoke(ctx, _summary_request(fields=["path"])),
        "field_not_allowed",
    )
    checks["duplicate_field_rejected"] = _is_error(
        adapter.invoke(ctx, _summary_request(fields=["active_count", "active_count"])),
        "schema_validation_failed",
    )
    cross_owner_ctx = _base_context()
    cross_owner_ctx["owner_id"] = "owner-beta"
    checks["cross_owner_not_found"] = _is_error(
        adapter.invoke(cross_owner_ctx, _summary_request()),
        "not_found",
    )
    checks["cross_character_permission_denied"] = _is_error(
        adapter.invoke(
            ctx,
            _summary_request(
                scope={"owner_id": "owner-alpha", "character_id": "char-beta"}
            ),
        ),
        "permission_denied",
    )
    missing_perm_ctx = _base_context()
    missing_perm_ctx["permissions"] = ["data.contract.describe"]
    checks["missing_permission_denied"] = _is_error(
        adapter.invoke(missing_perm_ctx, _summary_request()),
        "permission_denied",
    )
    bad_ctx = _base_context()
    bad_ctx["permission_version"] = True
    checks["bool_permission_version_rejected"] = _is_error(
        adapter.invoke(bad_ctx, _summary_request()),
        "schema_validation_failed",
    )
    unknown_perm_ctx = _base_context()
    unknown_perm_ctx["permissions"] = ["data.inspect", "data.superuser"]
    checks["unknown_permission_rejected"] = _is_error(
        adapter.invoke(unknown_perm_ctx, _summary_request()),
        "schema_validation_failed",
    )
    preflight = adapter.invoke(ctx, _preflight_request(23, 25))
    pf_data = preflight.get("result", {}).get("data") if preflight.get("ok") else None
    checks["preflight_v23_ok"] = bool(
        isinstance(pf_data, dict)
        and pf_data.get("eligible") is True
        and pf_data.get("from_version") == 23
        and pf_data.get("to_version") == 25
        and pf_data.get("target_version") == 25
        and pf_data.get("applied_steps") == [24, 25]
        and isinstance(pf_data.get("manifest_sha256"), str)
        and len(pf_data["manifest_sha256"]) == 64
    )
    pf25 = adapter.invoke(ctx, _preflight_request(25, 25))
    checks["preflight_v25_idempotent"] = bool(
        pf25.get("ok")
        and pf25.get("result", {}).get("data", {}).get("applied_steps") == []
    )
    checks["preflight_future_rejected"] = _is_error(
        adapter.invoke(ctx, _preflight_request(24, 26)),
        "unsupported_schema_version",
    )
    checks["preflight_old_rejected"] = _is_error(
        adapter.invoke(ctx, _preflight_request(22, 25)),
        "unsupported_schema_version",
    )
    checks["preflight_order_rejected"] = _is_error(
        adapter.invoke(ctx, _preflight_request(25, 24)),
        "unsupported_schema_version",
    )
    bad_pf = _preflight_request(23, 25, fields=["eligible", "path"])
    checks["preflight_path_field_rejected"] = _is_error(
        adapter.invoke(ctx, bad_pf), "field_not_allowed"
    )
    bad_params = _preflight_request(23, 25)
    bad_params["params"]["sql"] = "DROP TABLE items"
    checks["preflight_extra_param_rejected"] = _is_error(
        adapter.invoke(ctx, bad_params), "field_not_allowed"
    )
    return {"passed": all(checks.values()), "checks": checks}


def _scenario_activation_mapping(adapter: SyntheticCoreAdapter) -> dict[str, Any]:
    checks: dict[str, bool] = {}
    offline_ctx = _base_context()
    offline_ctx["permissions"] = list(KNOWN_PERMISSIONS)
    checks["offline_activation_rejected"] = _is_error(
        adapter.invoke(offline_ctx, _activation_request()),
        "offline_activation_forbidden",
    )
    online_ctx = _base_context()
    online_ctx["permissions"] = list(KNOWN_PERMISSIONS)
    online_ctx["session_mode"] = "online"
    online_ctx["authority_verified"] = True
    checks["online_without_authority_rejected"] = _is_error(
        adapter.invoke(online_ctx, _activation_request()),
        "unsupported_without_authority",
    )
    no_perm_ctx = _base_context()
    checks["activation_missing_permission_denied"] = _is_error(
        adapter.invoke(no_perm_ctx, _activation_request()),
        "permission_denied",
    )
    extra = _activation_request()
    extra["force"] = True
    checks["activation_extra_field_rejected"] = _is_error(
        adapter.invoke(online_ctx, extra), "field_not_allowed"
    )
    extra_scope = _activation_request()
    extra_scope["scope"]["offline"] = True
    checks["activation_scope_extra_rejected"] = _is_error(
        adapter.invoke(online_ctx, extra_scope), "field_not_allowed"
    )
    checks["no_activation_performed"] = adapter.activation_count == 0
    checks["mapping_table_consistent"] = all(
        isinstance(mapping, dict)
        and set(mapping)
        == {"api_code", "http_status", "retryable", "message_key", "no_activation"}
        and isinstance(mapping["api_code"], str)
        and cd.is_int(mapping["http_status"])
        and 400 <= mapping["http_status"] <= 599
        and isinstance(mapping["retryable"], bool)
        and isinstance(mapping["message_key"], str)
        and isinstance(mapping["no_activation"], bool)
        for mapping in ERROR_MAPPINGS.values()
    )
    error_matches = True
    ctx = _base_context()
    for code in ERROR_MAPPINGS:
        response = _error_response("req-check", "invalid", code)
        if not _is_error(response, code):
            error_matches = False
    checks["error_mapping_roundtrip"] = error_matches
    return {"passed": all(checks.values()), "checks": checks}


def _scenario_sanitization(adapter: SyntheticCoreAdapter) -> dict[str, Any]:
    secret = "SECRET-D14-CONTENT-DO-NOT-ECHO"
    path_sentinel = "/Volumes/SSD1/private-not-allowed/secret.sqlite3"
    ctx = _base_context()
    req = _summary_request()
    req["path"] = path_sentinel
    req["secret"] = secret
    req["sql"] = "SELECT payload FROM items"
    req["command"] = "cat /etc/passwd"
    responses = [
        adapter.invoke(ctx, req),
        adapter.invoke(_base_context(), {"contract_version": CONTRACT_VERSION, "operation": "bad-operation-" + secret}),
        adapter.invoke(
            ctx,
            _summary_request(
                fields=[secret],
                scope={"owner_id": path_sentinel, "character_id": "char-alpha"},
            ),
        ),
        adapter.invoke(
            {**_base_context(), "permissions": [secret]},
            _summary_request(),
        ),
        adapter.handle_json(json.dumps(ctx), '{"contract_version":1,"secret":"' + secret + '",}'),
    ]
    dumped = json.dumps(responses, ensure_ascii=False, sort_keys=True)
    checks = {
        "all_rejected": all(r.get("ok") is False for r in responses),
        "no_secret_echo": secret not in dumped,
        "no_path_echo": path_sentinel not in dumped and "/Volumes" not in dumped,
        "no_sql_or_command_echo": "SELECT payload" not in dumped
        and "cat /etc/passwd" not in dumped,
        "contract_version_constant": all(
            r.get("contract_version") == CONTRACT_VERSION for r in responses
        ),
        "source_unchanged": adapter._source_unchanged(),
        "no_activation": adapter.activation_count == 0,
        "manifest_unchanged": bool(
            adapter.invoke(
                _base_context(),
                {
                    "contract_version": CONTRACT_VERSION,
                    "operation": "capabilities.describe",
                },
            ).get("result")
            == _capability_manifest()
        ),
    }
    return {"passed": all(checks.values()), "checks": checks}


def _failure_report(exc: BaseException) -> dict[str, Any]:
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": "failed",
        "scenarios": {
            name: {"passed": False, "error_type": type(exc).__name__}
            for name in SCENARIO_NAMES
        },
        "contract_name": CONTRACT_NAME,
        "contract_version": CONTRACT_VERSION,
        "error_type": type(exc).__name__,
        "limits": ["failed_run_is_not_a_contract_pass"],
    }


def run_contract_drill() -> dict[str, Any]:
    started = time.perf_counter()
    adapter = SyntheticCoreAdapter.create()
    scenarios: dict[str, Any] = {}
    try:
        for name, func in (
            ("contract_surface_and_versions", _scenario_contract_surface),
            ("scope_fields_permissions", _scenario_scope_fields),
            ("activation_and_error_mapping", _scenario_activation_mapping),
            ("sanitization_and_source_protection", _scenario_sanitization),
        ):
            try:
                scenarios[name] = func(adapter)
            except Exception as exc:  # noqa: BLE001 - sanitized scenario failure
                scenarios[name] = {
                    "passed": False,
                    "error_type": type(exc).__name__,
                }
        source_unchanged = adapter._source_unchanged()
    finally:
        adapter.close()
    cleanup = adapter.cleanup_info()
    status = "ok" if all(
        scenarios.get(name, {}).get("passed") is True for name in SCENARIO_NAMES
    ) and source_unchanged and cleanup["workspace_removed"] else "failed"
    report: dict[str, Any] = {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": status,
        "scenarios": scenarios,
        "contract_name": CONTRACT_NAME,
        "contract_version": CONTRACT_VERSION,
        "supported_operations": list(OPERATIONS),
        "read_only": True,
        "activation_supported": False,
        "activation_performed": False,
        "source_protected": source_unchanged,
        "source_sha256": adapter.source_sha256_before,
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": [
            "synthetic_adapter_not_real_core_runtime",
            "read_only_contract_no_write_or_activation_execution",
            "cross_python_required_for_validation_runs",
        ],
    }
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_contract_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


class CliUsageError(Exception):
    """CLI 参数错误（不输出/不回显原始参数）。"""


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D14 A 系列 Core 数据工程接口可执行合同验证：只读合成适配器、"
            "严格版本/操作/作用域/字段/权限校验、稳定错误映射与拒绝离线激活；"
            "不接受外部路径/命令参数。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 Core 数据工程合同 JSON 演练")
    test_parser = subparsers.add_parser("test", allow_abbrev=False, help="运行 D14 专项单元测试")
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except CliUsageError as exc:
        report = _failure_report(exc)
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    if args.command == "test":
        if getattr(args, "json", False):
            return cd.run_unittest_cli(
                HERE,
                "test_contract_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_contract_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())

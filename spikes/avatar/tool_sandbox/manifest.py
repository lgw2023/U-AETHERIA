"""Declarative tool manifests with mandatory host-pinned handler bindings."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
import re
from typing import Any

from .json_strict import DEFAULT_MAX_BYTES, StrictJSONError, decode_strict_json

MANIFEST_VERSION = 1
RUNTIME_API_VERSION = 1
MAX_TOOL_TIMEOUT_S = 10.0

_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_PERM_RE = re.compile(r"^[a-z][a-z0-9_.:-]{0,63}$")
_SEMVER_RE = re.compile(r"^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$")
_PARAM_TYPES = frozenset({"string", "integer", "number", "boolean", "array", "object"})
_DESCRIPTOR_KEYS = frozenset(
    {
        "type",
        "required",
        "choices",
        "min_value",
        "max_value",
        "min_length",
        "max_length",
        "items",
        "fields",
        "unknown_fields",
    }
)


class ManifestError(ValueError):
    """Raised when a manifest or tool argument fails validation or host pinning."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def valid_identifier(value: Any) -> bool:
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def valid_permission(value: Any) -> bool:
    return isinstance(value, str) and _PERM_RE.fullmatch(value) is not None


def valid_module_name(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 256:
        return False
    parts = value.split(".")
    return all(part.isascii() and part.isidentifier() and not part.startswith("__") for part in parts)


def valid_handler_name(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= 128
        and value.isascii()
        and value.isidentifier()
        and not value.startswith("__")
    )


def _is_number(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))


def _is_int(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int)


@dataclass(frozen=True)
class ParamSchema:
    kind: str
    required: bool = True
    choices: tuple[Any, ...] | None = None
    min_value: int | float | None = None
    max_value: int | float | None = None
    min_length: int | None = None
    max_length: int | None = None
    items: ParamSchema | None = None
    fields: tuple[tuple[str, ParamSchema], ...] = ()
    unknown_fields: bool = False

    def validate(self, value: Any, path: str = "$") -> Any:
        if self.kind == "string":
            if not isinstance(value, str):
                raise ManifestError("INVALID_ARGUMENTS", f"{path} must be a string.")
            if self.min_length is not None and len(value) < self.min_length:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} shorter than min_length.")
            if self.max_length is not None and len(value) > self.max_length:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} exceeds max_length.")
            out: Any = value
        elif self.kind == "integer":
            if not _is_int(value):
                raise ManifestError("INVALID_ARGUMENTS", f"{path} must be an integer.")
            if self.min_value is not None and value < self.min_value:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} below min_value.")
            if self.max_value is not None and value > self.max_value:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} above max_value.")
            out = int(value)
        elif self.kind == "number":
            if not _is_number(value):
                raise ManifestError("INVALID_ARGUMENTS", f"{path} must be a finite number.")
            if self.min_value is not None and value < self.min_value:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} below min_value.")
            if self.max_value is not None and value > self.max_value:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} above max_value.")
            out = value
        elif self.kind == "boolean":
            if not isinstance(value, bool):
                raise ManifestError("INVALID_ARGUMENTS", f"{path} must be a boolean.")
            out = value
        elif self.kind == "array":
            if not isinstance(value, list):
                raise ManifestError("INVALID_ARGUMENTS", f"{path} must be an array.")
            if self.min_length is not None and len(value) < self.min_length:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} has fewer items than min_length.")
            if self.max_length is not None and len(value) > self.max_length:
                raise ManifestError("INVALID_ARGUMENTS", f"{path} exceeds max_length.")
            assert self.items is not None
            out = [self.items.validate(item, f"{path}[{idx}]") for idx, item in enumerate(value)]
        elif self.kind == "object":
            if not isinstance(value, dict):
                raise ManifestError("INVALID_ARGUMENTS", f"{path} must be an object.")
            field_map = dict(self.fields)
            if not self.unknown_fields:
                extra = set(value) - set(field_map)
                if extra:
                    raise ManifestError("INVALID_ARGUMENTS", f"{path} contains unknown fields.")
            validated: dict[str, Any] = {}
            for name, spec in self.fields:
                if name not in value:
                    if spec.required:
                        raise ManifestError("INVALID_ARGUMENTS", f"{path}.{name} is required.")
                    continue
                validated[name] = spec.validate(value[name], f"{path}.{name}")
            if self.unknown_fields:
                for key, item in value.items():
                    if key not in validated:
                        validated[key] = item
            out = validated
        else:
            raise ManifestError("INVALID_MANIFEST", f"Unsupported parameter kind: {self.kind}")

        if self.choices is not None and not any(type(c) is type(out) and c == out for c in self.choices):
            raise ManifestError("INVALID_ARGUMENTS", f"{path} is not in allowed choices.")
        return out


def compile_parameter_schema(descriptor: Mapping[str, Any], *, depth: int = 0) -> ParamSchema:
    if depth > 8 or not isinstance(descriptor, Mapping):
        raise ManifestError("INVALID_MANIFEST", "Invalid parameter schema descriptor.")
    if not set(descriptor).issubset(_DESCRIPTOR_KEYS):
        raise ManifestError("INVALID_MANIFEST", "Unsupported keys in parameter descriptor.")
    kind = descriptor.get("type")
    if not isinstance(kind, str) or kind not in _PARAM_TYPES:
        raise ManifestError("INVALID_MANIFEST", "Invalid parameter type.")
    required = descriptor.get("required", True)
    if not isinstance(required, bool):
        raise ManifestError("INVALID_MANIFEST", "required must be a boolean.")

    min_length = descriptor.get("min_length")
    max_length = descriptor.get("max_length")
    if min_length is not None and (not _is_int(min_length) or min_length < 0):
        raise ManifestError("INVALID_MANIFEST", "Invalid min_length.")
    if max_length is not None and (not _is_int(max_length) or max_length < 0):
        raise ManifestError("INVALID_MANIFEST", "Invalid max_length.")
    if min_length is not None and max_length is not None and min_length > max_length:
        raise ManifestError("INVALID_MANIFEST", "min_length exceeds max_length.")

    min_value = descriptor.get("min_value")
    max_value = descriptor.get("max_value")
    if min_value is not None and not _is_number(min_value):
        raise ManifestError("INVALID_MANIFEST", "Invalid min_value.")
    if max_value is not None and not _is_number(max_value):
        raise ManifestError("INVALID_MANIFEST", "Invalid max_value.")
    if min_value is not None and max_value is not None and min_value > max_value:
        raise ManifestError("INVALID_MANIFEST", "min_value exceeds max_value.")

    items_schema: ParamSchema | None = None
    if kind == "array":
        if "items" not in descriptor:
            raise ManifestError("INVALID_MANIFEST", "Array schema requires items.")
        items_schema = compile_parameter_schema(descriptor["items"], depth=depth + 1)
    elif "items" in descriptor:
        raise ManifestError("INVALID_MANIFEST", "Only array schema permits items.")

    compiled_fields: list[tuple[str, ParamSchema]] = []
    unknown_fields = False
    if kind == "object":
        raw_fields = descriptor.get("fields", {})
        if not isinstance(raw_fields, Mapping):
            raise ManifestError("INVALID_MANIFEST", "Object fields must be a mapping.")
        for field_name in sorted(raw_fields):
            if not isinstance(field_name, str) or not field_name or len(field_name) > 64:
                raise ManifestError("INVALID_MANIFEST", "Invalid object field name.")
            compiled_fields.append((field_name, compile_parameter_schema(raw_fields[field_name], depth=depth + 1)))
        raw_unknown = descriptor.get("unknown_fields", False)
        if not isinstance(raw_unknown, bool):
            raise ManifestError("INVALID_MANIFEST", "unknown_fields must be boolean.")
        unknown_fields = raw_unknown
    elif "fields" in descriptor or "unknown_fields" in descriptor:
        raise ManifestError("INVALID_MANIFEST", "Only object schema permits fields.")

    choices: tuple[Any, ...] | None = None
    if "choices" in descriptor:
        raw_choices = descriptor["choices"]
        if not isinstance(raw_choices, list) or not raw_choices or len(raw_choices) > 64:
            raise ManifestError("INVALID_MANIFEST", "choices must be a non-empty list.")
        choices = tuple(raw_choices)

    return ParamSchema(
        kind=kind,
        required=required,
        choices=choices,
        min_value=min_value,
        max_value=max_value,
        min_length=min_length,
        max_length=max_length,
        items=items_schema,
        fields=tuple(compiled_fields),
        unknown_fields=unknown_fields,
    )


@dataclass(frozen=True)
class ManifestToolBinding:
    """Host-pinned identity, permissions, and subprocess target for one tool."""

    tool_id: str
    permissions: frozenset[str]
    module_name: str
    handler_name: str

    def __post_init__(self) -> None:
        if not valid_identifier(self.tool_id):
            raise ManifestError("INVALID_BINDING", "Invalid tool_id in host binding.")
        if not isinstance(self.permissions, frozenset) or not all(valid_permission(p) for p in self.permissions):
            raise ManifestError("INVALID_BINDING", "Invalid permissions in host binding.")
        if not valid_module_name(self.module_name) or not valid_handler_name(self.handler_name):
            raise ManifestError("INVALID_BINDING", "Invalid module or handler in host binding.")


@dataclass(frozen=True)
class ManifestPluginBinding:
    """Host allowlist pinning plugin identity, version, and all permitted tools."""

    plugin_id: str
    version: str
    tools: Mapping[str, ManifestToolBinding]

    def __post_init__(self) -> None:
        if not valid_identifier(self.plugin_id) or not isinstance(self.version, str) or not _SEMVER_RE.fullmatch(self.version):
            raise ManifestError("INVALID_BINDING", "Invalid plugin_id or version in host binding.")
        if not isinstance(self.tools, Mapping) or not self.tools:
            raise ManifestError("INVALID_BINDING", "Host binding must declare at least one tool.")
        for key, tool in self.tools.items():
            if not isinstance(tool, ManifestToolBinding) or key != tool.tool_id:
                raise ManifestError("INVALID_BINDING", "Mismatched tool binding key.")


@dataclass(frozen=True)
class RegisteredTool:
    plugin_id: str
    plugin_version: str
    tool_id: str
    permissions: frozenset[str]
    timeout_s: float
    parameters: ParamSchema
    module_name: str
    handler_name: str


def load_pinned_manifest(
    manifest_source: bytes | str | Mapping[str, Any],
    binding: ManifestPluginBinding,
) -> tuple[RegisteredTool, ...]:
    """Validate a declarative manifest strictly against a Host-pinned binding."""
    if not isinstance(binding, ManifestPluginBinding):
        raise ManifestError("INVALID_BINDING", "Expected ManifestPluginBinding.")
    if isinstance(manifest_source, (bytes, str)):
        try:
            raw = decode_strict_json(manifest_source, max_bytes=DEFAULT_MAX_BYTES)
        except StrictJSONError as exc:
            raise ManifestError("INVALID_MANIFEST", exc.code) from exc
    elif isinstance(manifest_source, Mapping):
        raw = dict(manifest_source)
    else:
        raise ManifestError("INVALID_MANIFEST", "Manifest source must be JSON or mapping.")

    expected_top = {"manifest_version", "runtime_api_version", "plugin_id", "version", "tools"}
    if not isinstance(raw, dict) or set(raw) != expected_top:
        raise ManifestError("INVALID_MANIFEST", "Manifest top-level keys mismatch.")
    if not _is_int(raw["manifest_version"]) or raw["manifest_version"] != MANIFEST_VERSION:
        raise ManifestError("UNSUPPORTED_MANIFEST_VERSION", "Unsupported manifest_version.")
    if not _is_int(raw["runtime_api_version"]) or raw["runtime_api_version"] != RUNTIME_API_VERSION:
        raise ManifestError("INCOMPATIBLE_RUNTIME", "Unsupported runtime_api_version.")

    plugin_id = raw["plugin_id"]
    version = raw["version"]
    if not valid_identifier(plugin_id) or not isinstance(version, str) or not _SEMVER_RE.fullmatch(version):
        raise ManifestError("INVALID_MANIFEST", "Invalid plugin_id or semantic version.")
    if plugin_id != binding.plugin_id or version != binding.version:
        raise ManifestError("BINDING_MISMATCH", "Plugin identity or version does not match host pin.")

    tools_raw = raw["tools"]
    if not isinstance(tools_raw, list) or not tools_raw:
        raise ManifestError("INVALID_MANIFEST", "tools must be a non-empty list.")

    seen_ids: set[str] = set()
    registered: list[RegisteredTool] = []
    for entry in tools_raw:
        if not isinstance(entry, dict) or set(entry) != {"tool_id", "permissions", "timeout_s", "parameters"}:
            raise ManifestError("INVALID_MANIFEST", "Tool entry keys mismatch.")
        tool_id = entry["tool_id"]
        if not valid_identifier(tool_id) or tool_id in seen_ids:
            raise ManifestError("INVALID_MANIFEST", "Invalid or duplicate tool_id.")
        seen_ids.add(tool_id)

        perms_raw = entry["permissions"]
        if not isinstance(perms_raw, list) or len(set(perms_raw)) != len(perms_raw) or not all(
            valid_permission(p) for p in perms_raw
        ):
            raise ManifestError("INVALID_MANIFEST", "Invalid permissions list.")
        declared_perms = frozenset(perms_raw)

        timeout_s = entry["timeout_s"]
        if not _is_number(timeout_s) or not (0.05 <= float(timeout_s) <= MAX_TOOL_TIMEOUT_S):
            raise ManifestError("INVALID_MANIFEST", "timeout_s must be in [0.05, 10.0].")

        params_raw = entry["parameters"]
        if not isinstance(params_raw, Mapping) or params_raw.get("type") != "object":
            raise ManifestError("INVALID_MANIFEST", "Top-level tool parameters must be an object schema.")
        param_schema = compile_parameter_schema(params_raw)

        pinned = binding.tools.get(tool_id)
        if pinned is None or pinned.permissions != declared_perms:
            raise ManifestError("BINDING_MISMATCH", f"Tool {tool_id} does not match host pin.")

        registered.append(
            RegisteredTool(
                plugin_id=plugin_id,
                plugin_version=version,
                tool_id=tool_id,
                permissions=declared_perms,
                timeout_s=float(timeout_s),
                parameters=param_schema,
                module_name=pinned.module_name,
                handler_name=pinned.handler_name,
            )
        )

    if seen_ids != set(binding.tools):
        raise ManifestError("BINDING_MISMATCH", "Manifest omits host-required pinned tools.")
    return tuple(registered)

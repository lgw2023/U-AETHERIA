"""Declarative versioned JSON manifests with host-pinned bindings."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .json_strict import StrictJSONError, decode_strict_json
from .models import (
    LifecycleHook,
    PluginSpec,
    ToolHandler,
    ToolSpec,
    normalize_permissions,
    valid_identifier,
)
from .runtime import ToolRuntime, _strict_json_encodable, _valid_timeout
from .schema import ParamSpec, compile_parameter_schema

MANIFEST_VERSION = 1
RUNTIME_API_VERSION = 1

_VERSION_RE = re.compile(
    r"^(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})$"
)
_PARAM_KINDS = frozenset(
    {"string", "integer", "number", "boolean", "array", "object"}
)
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
_HOOK_NAMES = ("on_start", "on_disable", "on_uninstall")

_CODES: dict[str, tuple[str, str]] = {
    "MANIFEST_LOADED": (
        "ok",
        "Manifest loaded and plugin registered.",
    ),
    "INVALID_MANIFEST": ("error", "Manifest is invalid."),
    "UNSUPPORTED_MANIFEST_VERSION": (
        "error",
        "Manifest version is not supported.",
    ),
    "INCOMPATIBLE_RUNTIME": (
        "error",
        "Manifest is not compatible with this runtime API version.",
    ),
    "INVALID_BINDING": ("error", "Host manifest binding is invalid."),
    "BINDING_MISMATCH": (
        "error",
        "Manifest does not match the trusted host binding.",
    ),
}


@dataclass(frozen=True)
class ManifestToolBinding:
    """Host-pinned identity, permissions and handler for one manifest tool."""

    tool_id: str
    permissions: frozenset[str]
    handler: ToolHandler


@dataclass(frozen=True)
class ManifestHookBinding:
    """Host-pinned lifecycle stage and hook implementation."""

    stage: str
    hook: LifecycleHook


@dataclass(frozen=True)
class ManifestPluginBinding:
    """Explicit host whitelist for one plugin identity/version."""

    plugin_id: str
    plugin_version: str
    tools: Mapping[str, ManifestToolBinding]
    hooks: Mapping[str, ManifestHookBinding] = field(default_factory=dict)


@dataclass(frozen=True)
class ManifestReceipt:
    plugin_id: str | None
    plugin_version: str | None
    status: str
    code: str
    message: str
    state: str | None = None
    tools: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "plugin_id": self.plugin_id,
            "plugin_version": self.plugin_version,
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "state": self.state,
            "tools": list(self.tools),
        }


class _ManifestError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class _ManifestTool:
    tool_id: str
    description: str
    binding: str
    permissions: frozenset[str]
    parameters: dict[str, ParamSpec]
    default_timeout_s: float


@dataclass(frozen=True)
class _ParsedManifest:
    plugin_id: str
    plugin_version: str
    tools: tuple[_ManifestTool, ...]
    hook_bindings: dict[str, str]


@dataclass(frozen=True)
class _ValidatedToolBinding:
    tool_id: str
    permissions: frozenset[str]
    handler: ToolHandler


@dataclass(frozen=True)
class _ValidatedPluginBinding:
    plugin_id: str
    plugin_version: str
    tools: dict[str, _ValidatedToolBinding]
    hooks: dict[str, _ValidatedHookBinding]


@dataclass(frozen=True)
class _ValidatedHookBinding:
    stage: str
    hook: LifecycleHook


def _invalid() -> None:
    raise _ManifestError("INVALID_MANIFEST")


def _valid_version(value: Any) -> bool:
    return isinstance(value, str) and bool(_VERSION_RE.fullmatch(value))


def _require_object(
    raw: Any,
    *,
    required: set[str],
    optional: set[str] = frozenset(),
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        _invalid()
    allowed = required | set(optional)
    for key in raw:
        if not isinstance(key, str) or key not in allowed:
            _invalid()
    if not required.issubset(raw):
        _invalid()
    return raw


def _parse_descriptor(raw: Any) -> ParamSpec:
    if not isinstance(raw, dict):
        _invalid()
    if any(key not in _DESCRIPTOR_KEYS for key in raw):
        _invalid()
    if "type" not in raw:
        _invalid()
    kind = raw["type"]
    if not isinstance(kind, str) or kind not in _PARAM_KINDS:
        _invalid()
    required = raw.get("required", True)
    if type(required) is not bool:
        _invalid()
    choices: tuple[Any, ...] | None = None
    if "choices" in raw:
        raw_choices = raw["choices"]
        if raw_choices is None:
            choices = None
        elif isinstance(raw_choices, list):
            choices = tuple(raw_choices)
        else:
            _invalid()
    items: ParamSpec | None = None
    fields: dict[str, ParamSpec] | None = None
    if kind == "array":
        if "items" not in raw or not isinstance(raw["items"], dict):
            _invalid()
        items = _parse_descriptor(raw["items"])
    elif raw.get("items") is not None:
        _invalid()
    if kind == "object":
        if "fields" not in raw or not isinstance(raw["fields"], dict):
            _invalid()
        parsed_fields: dict[str, ParamSpec] = {}
        for name, child in raw["fields"].items():
            parsed_fields[name] = _parse_descriptor(child)
        fields = parsed_fields
        unknown_fields = raw.get("unknown_fields", "reject")
        if unknown_fields != "reject":
            _invalid()
    else:
        if raw.get("fields") is not None:
            _invalid()
        if raw.get("unknown_fields") is not None:
            _invalid()
    return ParamSpec(
        kind=kind,
        required=required,
        choices=choices,
        min_value=raw.get("min_value"),
        max_value=raw.get("max_value"),
        min_length=raw.get("min_length"),
        max_length=raw.get("max_length"),
        items=items,
        fields=fields,
    )


def _parse_parameters(raw: Any) -> dict[str, ParamSpec]:
    params = _require_object(
        raw,
        required={"type", "unknown_fields", "fields"},
    )
    if params["type"] != "object" or params["unknown_fields"] != "reject":
        _invalid()
    raw_fields = params["fields"]
    if not isinstance(raw_fields, dict):
        _invalid()
    parsed: dict[str, ParamSpec] = {}
    for name, descriptor in raw_fields.items():
        parsed[name] = _parse_descriptor(descriptor)
    compiled = compile_parameter_schema(parsed)
    if compiled is None:
        _invalid()
    return compiled


def _parse_manifest(manifest: Any, *, max_bytes: int, max_depth: int) -> _ParsedManifest:
    try:
        raw = decode_strict_json(
            manifest, max_bytes=max_bytes, max_depth=max_depth
        )
    except StrictJSONError:
        _invalid()
    if not isinstance(raw, dict) or not _strict_json_encodable(raw):
        _invalid()
    top = _require_object(
        raw,
        required={"manifest_version", "plugin", "compatibility", "tools"},
        optional={"hooks"},
    )
    manifest_version = top["manifest_version"]
    if isinstance(manifest_version, bool) or not isinstance(
        manifest_version, int
    ):
        _invalid()
    if manifest_version != MANIFEST_VERSION:
        raise _ManifestError("UNSUPPORTED_MANIFEST_VERSION")

    plugin = _require_object(
        top["plugin"], required={"id", "version"}
    )
    plugin_id = plugin["id"]
    plugin_version = plugin["version"]
    if not valid_identifier(plugin_id) or not _valid_version(plugin_version):
        _invalid()

    compatibility = _require_object(
        top["compatibility"],
        required={"runtime_api_min", "runtime_api_max"},
    )
    api_min = compatibility["runtime_api_min"]
    api_max = compatibility["runtime_api_max"]
    if (
        isinstance(api_min, bool)
        or not isinstance(api_min, int)
        or isinstance(api_max, bool)
        or not isinstance(api_max, int)
        or api_min < 1
        or api_max < 1
        or api_min > api_max
    ):
        _invalid()
    if not api_min <= RUNTIME_API_VERSION <= api_max:
        raise _ManifestError("INCOMPATIBLE_RUNTIME")

    raw_tools = top["tools"]
    if not isinstance(raw_tools, list) or not raw_tools:
        _invalid()
    seen_tool_ids: set[str] = set()
    seen_binding_keys: set[str] = set()
    parsed_tools: list[_ManifestTool] = []
    for raw_tool in raw_tools:
        tool = _require_object(
            raw_tool,
            required={
                "id",
                "description",
                "binding",
                "permissions",
                "parameters",
            },
            optional={"default_timeout_s"},
        )
        tool_id = tool["id"]
        if not valid_identifier(tool_id) or tool_id in seen_tool_ids:
            _invalid()
        seen_tool_ids.add(tool_id)
        description = tool["description"]
        if (
            not isinstance(description, str)
            or not description.strip()
        ):
            _invalid()
        binding_key = tool["binding"]
        if (
            not valid_identifier(binding_key)
            or binding_key in seen_binding_keys
        ):
            _invalid()
        seen_binding_keys.add(binding_key)
        raw_permissions = tool["permissions"]
        if (
            not isinstance(raw_permissions, list)
            or any(
                not isinstance(item, str)
                or not valid_identifier(item)
                for item in raw_permissions
            )
            or len(set(raw_permissions)) != len(raw_permissions)
        ):
            _invalid()
        permissions = normalize_permissions(raw_permissions)
        if permissions is None:
            _invalid()
        parameters = _parse_parameters(tool["parameters"])
        if "default_timeout_s" in tool:
            timeout = tool["default_timeout_s"]
            if not _valid_timeout(timeout):
                _invalid()
            timeout_float = float(timeout)
        else:
            timeout_float = 5.0
        parsed_tools.append(
            _ManifestTool(
                tool_id=tool_id,
                description=description,
                binding=binding_key,
                permissions=permissions,
                parameters=parameters,
                default_timeout_s=timeout_float,
            )
        )

    hook_bindings: dict[str, str] = {}
    if "hooks" in top:
        raw_hooks = top["hooks"]
        if not isinstance(raw_hooks, dict):
            _invalid()
        for name, binding_key in raw_hooks.items():
            if name not in _HOOK_NAMES or not valid_identifier(binding_key):
                _invalid()
            hook_bindings[name] = binding_key

    return _ParsedManifest(
        plugin_id=plugin_id,
        plugin_version=plugin_version,
        tools=tuple(parsed_tools),
        hook_bindings=hook_bindings,
    )


def _validate_binding(bindings: Any) -> _ValidatedPluginBinding:
    if not isinstance(bindings, ManifestPluginBinding):
        raise _ManifestError("INVALID_BINDING")
    if not valid_identifier(bindings.plugin_id) or not _valid_version(
        bindings.plugin_version
    ):
        raise _ManifestError("INVALID_BINDING")
    if not isinstance(bindings.tools, Mapping) or not isinstance(
        bindings.hooks, Mapping
    ):
        raise _ManifestError("INVALID_BINDING")
    tools: dict[str, _ValidatedToolBinding] = {}
    seen_tool_ids: set[str] = set()
    try:
        tool_items = list(bindings.tools.items())
        hook_items = list(bindings.hooks.items())
    except Exception:
        raise _ManifestError("INVALID_BINDING") from None
    for key, binding in tool_items:
        if (
            not isinstance(key, str)
            or not valid_identifier(key)
            or key in tools
            or not isinstance(binding, ManifestToolBinding)
            or not valid_identifier(binding.tool_id)
        ):
            raise _ManifestError("INVALID_BINDING")
        permissions = normalize_permissions(binding.permissions)
        if (
            permissions is None
            or not callable(binding.handler)
            or binding.tool_id in seen_tool_ids
        ):
            raise _ManifestError("INVALID_BINDING")
        seen_tool_ids.add(binding.tool_id)
        tools[key] = _ValidatedToolBinding(
            tool_id=binding.tool_id,
            permissions=permissions,
            handler=binding.handler,
        )
    hooks: dict[str, _ValidatedHookBinding] = {}
    seen_stages: set[str] = set()
    for key, binding in hook_items:
        if (
            not isinstance(key, str)
            or not valid_identifier(key)
            or key in hooks
            or not isinstance(binding, ManifestHookBinding)
            or not isinstance(binding.stage, str)
            or binding.stage not in _HOOK_NAMES
            or not callable(binding.hook)
            or binding.stage in seen_stages
        ):
            raise _ManifestError("INVALID_BINDING")
        seen_stages.add(binding.stage)
        hooks[key] = _ValidatedHookBinding(
            stage=binding.stage, hook=binding.hook
        )
    return _ValidatedPluginBinding(
        plugin_id=bindings.plugin_id,
        plugin_version=bindings.plugin_version,
        tools=tools,
        hooks=hooks,
    )


def _receipt(
    code: str,
    *,
    plugin_id: str | None = None,
    plugin_version: str | None = None,
    state: str | None = None,
    tools: tuple[str, ...] = (),
) -> ManifestReceipt:
    status, message = _CODES[code]
    return ManifestReceipt(
        plugin_id=plugin_id,
        plugin_version=plugin_version,
        status=status,
        code=code,
        message=message,
        state=state,
        tools=tools,
    )


class ManifestLoader:
    """Host-only loader for declarative manifests and host-pinned bindings.

    The manifest is untrusted declarative JSON. It can only reference binding
    keys from the explicitly supplied ManifestPluginBinding whitelist; it
    cannot import modules, name paths, run commands, or change trusted plugin
    identity, tool IDs, permissions, handlers or hook stages. Manifest-declared
    descriptions, parameter constraints and default timeouts take effect
    directly, so the host must load manifests from an integrity-controlled
    trusted source; this loader validates schema and bindings only.
    """

    def __init__(
        self,
        runtime: ToolRuntime,
        *,
        max_manifest_bytes: int = 65536,
        max_depth: int = 32,
    ) -> None:
        if not isinstance(runtime, ToolRuntime):
            raise TypeError("runtime must be a ToolRuntime")
        if (
            isinstance(max_manifest_bytes, bool)
            or not isinstance(max_manifest_bytes, int)
            or max_manifest_bytes < 1
        ):
            raise ValueError("max_manifest_bytes must be a positive integer")
        if (
            isinstance(max_depth, bool)
            or not isinstance(max_depth, int)
            or max_depth < 1
        ):
            raise ValueError("max_depth must be a positive integer")
        self._runtime = runtime
        self._max_manifest_bytes = max_manifest_bytes
        self._max_depth = max_depth

    def load_manifest(
        self, manifest: Any, bindings: Any
    ) -> ManifestReceipt:
        try:
            binding = _validate_binding(bindings)
        except _ManifestError as exc:
            plugin_id = None
            plugin_version = None
            if isinstance(bindings, ManifestPluginBinding):
                if valid_identifier(bindings.plugin_id):
                    plugin_id = bindings.plugin_id
                if _valid_version(bindings.plugin_version):
                    plugin_version = bindings.plugin_version
            return _receipt(
                exc.code,
                plugin_id=plugin_id,
                plugin_version=plugin_version,
            )
        try:
            parsed = _parse_manifest(
                manifest,
                max_bytes=self._max_manifest_bytes,
                max_depth=self._max_depth,
            )
        except _ManifestError as exc:
            return _receipt(exc.code)
        if (
            parsed.plugin_id != binding.plugin_id
            or parsed.plugin_version != binding.plugin_version
        ):
            return _receipt(
                "BINDING_MISMATCH",
                plugin_id=parsed.plugin_id,
                plugin_version=parsed.plugin_version,
            )
        resolved_tools: list[ToolSpec] = []
        for tool in parsed.tools:
            tool_binding = binding.tools.get(tool.binding)
            if (
                tool_binding is None
                or tool_binding.tool_id != tool.tool_id
                or tool_binding.permissions != tool.permissions
            ):
                return _receipt(
                    "BINDING_MISMATCH",
                    plugin_id=parsed.plugin_id,
                    plugin_version=parsed.plugin_version,
                )
            resolved_tools.append(
                ToolSpec(
                    tool_id=tool_binding.tool_id,
                    description=tool.description,
                    parameters=tool.parameters,
                    permissions=tool_binding.permissions,
                    handler=tool_binding.handler,
                    default_timeout_s=tool.default_timeout_s,
                )
            )
        required_stages = {
            hook_binding.stage for hook_binding in binding.hooks.values()
        }
        resolved_hooks: dict[str, LifecycleHook | None] = {
            name: None for name in _HOOK_NAMES
        }
        used_hook_binding_keys: set[str] = set()
        for hook_name in _HOOK_NAMES:
            binding_key = parsed.hook_bindings.get(hook_name)
            if binding_key is None:
                if hook_name in required_stages:
                    return _receipt(
                        "BINDING_MISMATCH",
                        plugin_id=parsed.plugin_id,
                        plugin_version=parsed.plugin_version,
                    )
                continue
            if binding_key in used_hook_binding_keys:
                return _receipt(
                    "BINDING_MISMATCH",
                    plugin_id=parsed.plugin_id,
                    plugin_version=parsed.plugin_version,
                )
            used_hook_binding_keys.add(binding_key)
            hook_binding = binding.hooks.get(binding_key)
            if hook_binding is None or hook_binding.stage != hook_name:
                return _receipt(
                    "BINDING_MISMATCH",
                    plugin_id=parsed.plugin_id,
                    plugin_version=parsed.plugin_version,
                )
            resolved_hooks[hook_name] = hook_binding.hook
        plugin_spec = PluginSpec(
            plugin_id=binding.plugin_id,
            tools=tuple(resolved_tools),
            on_start=resolved_hooks["on_start"],
            on_disable=resolved_hooks["on_disable"],
            on_uninstall=resolved_hooks["on_uninstall"],
        )
        lifecycle = self._runtime.register_plugin(plugin_spec)
        if lifecycle.status == "ok" and lifecycle.code == "PLUGIN_REGISTERED":
            return _receipt(
                "MANIFEST_LOADED",
                plugin_id=binding.plugin_id,
                plugin_version=binding.plugin_version,
                state=lifecycle.state,
                tools=lifecycle.tools,
            )
        return ManifestReceipt(
            plugin_id=binding.plugin_id,
            plugin_version=binding.plugin_version,
            status=lifecycle.status,
            code=lifecycle.code,
            message=lifecycle.message,
            state=lifecycle.state,
            tools=lifecycle.tools,
        )

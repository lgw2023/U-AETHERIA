"""Strict, declarative parameter constraints for tool arguments."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

_KINDS = frozenset({"string", "integer", "number", "boolean", "array", "object"})
_FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


@dataclass(frozen=True)
class ParamSpec:
    """One JSON-like parameter constraint.

    Unknown object fields are always rejected. ``required=False`` allows a
    field to be omitted; defaults are deliberately not invented by the runtime.
    """

    kind: str
    required: bool = True
    choices: tuple[Any, ...] | None = None
    min_value: int | float | None = None
    max_value: int | float | None = None
    min_length: int | None = None
    max_length: int | None = None
    items: "ParamSpec | None" = None
    fields: Mapping[str, "ParamSpec"] | None = None


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _valid_scalar(kind: str, value: Any) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "boolean":
        return type(value) is bool
    if kind == "integer":
        return _is_int(value)
    if kind == "number":
        return _is_finite_number(value)
    return False


def _compile_param(raw: Any) -> ParamSpec | None:
    if not isinstance(raw, ParamSpec):
        return None
    if raw.kind not in _KINDS or type(raw.required) is not bool:
        return None

    choices: tuple[Any, ...] | None = None
    if raw.choices is not None:
        if raw.kind not in ("string", "integer", "number", "boolean"):
            return None
        if not isinstance(raw.choices, (tuple, list)) or not raw.choices:
            return None
        if not all(_valid_scalar(raw.kind, item) for item in raw.choices):
            return None
        choices = tuple(raw.choices)

    if raw.kind == "integer":
        if raw.min_value is not None and not _is_int(raw.min_value):
            return None
        if raw.max_value is not None and not _is_int(raw.max_value):
            return None
    elif raw.kind == "number":
        if raw.min_value is not None and not _is_finite_number(raw.min_value):
            return None
        if raw.max_value is not None and not _is_finite_number(raw.max_value):
            return None
    elif raw.min_value is not None or raw.max_value is not None:
        return None
    if (
        raw.min_value is not None
        and raw.max_value is not None
        and raw.min_value > raw.max_value
    ):
        return None

    if raw.kind in ("string", "array"):
        if raw.min_length is not None and (
            not _is_int(raw.min_length) or raw.min_length < 0
        ):
            return None
        if raw.max_length is not None and (
            not _is_int(raw.max_length) or raw.max_length < 0
        ):
            return None
        if (
            raw.min_length is not None
            and raw.max_length is not None
            and raw.min_length > raw.max_length
        ):
            return None
    elif raw.min_length is not None or raw.max_length is not None:
        return None

    if raw.kind == "array":
        if raw.items is None:
            return None
        compiled_items = _compile_param(raw.items)
        if compiled_items is None:
            return None
    else:
        if raw.items is not None:
            return None
        compiled_items = None

    if raw.kind == "object":
        if not isinstance(raw.fields, Mapping):
            return None
        compiled_fields: dict[str, ParamSpec] = {}
        for name, child in raw.fields.items():
            if not isinstance(name, str) or not _FIELD_NAME_RE.fullmatch(name):
                return None
            compiled_child = _compile_param(child)
            if compiled_child is None:
                return None
            compiled_fields[name] = compiled_child
    else:
        if raw.fields is not None:
            return None
        compiled_fields = None

    return ParamSpec(
        kind=raw.kind,
        required=raw.required,
        choices=choices,
        min_value=raw.min_value,
        max_value=raw.max_value,
        min_length=raw.min_length,
        max_length=raw.max_length,
        items=compiled_items,
        fields=compiled_fields,
    )


def compile_parameter_schema(schema: Any) -> dict[str, ParamSpec] | None:
    """Validate and snapshot a top-level object schema."""

    if not isinstance(schema, Mapping):
        return None
    compiled: dict[str, ParamSpec] = {}
    for name, spec in schema.items():
        if not isinstance(name, str) or not _FIELD_NAME_RE.fullmatch(name):
            return None
        child = _compile_param(spec)
        if child is None:
            return None
        compiled[name] = child
    return compiled


def _validate_value(spec: ParamSpec, value: Any) -> tuple[bool, Any]:
    kind = spec.kind
    if kind == "string":
        if not isinstance(value, str):
            return False, None
        normalized: Any = str(value)
        try:
            normalized.encode("utf-8")
        except UnicodeEncodeError:
            return False, None
        if spec.min_length is not None and len(normalized) < spec.min_length:
            return False, None
        if spec.max_length is not None and len(normalized) > spec.max_length:
            return False, None
    elif kind == "boolean":
        if type(value) is not bool:
            return False, None
        normalized = value
    elif kind == "integer":
        if not _is_int(value):
            return False, None
        normalized = int(value)
        if spec.min_value is not None and normalized < spec.min_value:
            return False, None
        if spec.max_value is not None and normalized > spec.max_value:
            return False, None
    elif kind == "number":
        if not _is_finite_number(value):
            return False, None
        normalized = int(value) if isinstance(value, int) else float(value)
        if spec.min_value is not None and normalized < spec.min_value:
            return False, None
        if spec.max_value is not None and normalized > spec.max_value:
            return False, None
    elif kind == "array":
        if not isinstance(value, list):
            return False, None
        if spec.min_length is not None and len(value) < spec.min_length:
            return False, None
        if spec.max_length is not None and len(value) > spec.max_length:
            return False, None
        if spec.items is None:
            return False, None
        items: list[Any] = []
        for item in value:
            ok, normalized_item = _validate_value(spec.items, item)
            if not ok:
                return False, None
            items.append(normalized_item)
        normalized = items
    elif kind == "object":
        if spec.fields is None:
            return False, None
        normalized = _validate_object(spec.fields, value)
        if normalized is None:
            return False, None
    else:
        return False, None

    if spec.choices is not None and normalized not in spec.choices:
        return False, None
    return True, normalized


def _validate_object(
    schema: Mapping[str, ParamSpec], value: Any
) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    for key in value:
        if not isinstance(key, str) or key not in schema:
            return None
    normalized: dict[str, Any] = {}
    for name, spec in schema.items():
        if name in value:
            ok, child = _validate_value(spec, value[name])
            if not ok:
                return None
            normalized[name] = child
        elif spec.required:
            return None
    return normalized


def validate_arguments(
    schema: Mapping[str, ParamSpec], arguments: Any
) -> dict[str, Any] | None:
    """Return a normalized private copy, or None when any constraint fails."""

    return _validate_object(schema, arguments)


def canonical_arguments(arguments: Mapping[str, Any]) -> str:
    """Canonical JSON used only for request-id fingerprint comparison."""

    return json.dumps(
        arguments,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _snapshot_json(value: Any, active_ids: set[int]) -> Any:
    if value is None or type(value) is bool:
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("result contains a non-finite number")
        return float(value)
    if isinstance(value, str):
        return str(value)
    if isinstance(value, list):
        marker = id(value)
        if marker in active_ids:
            raise ValueError("result contains a cycle")
        active_ids.add(marker)
        try:
            return [_snapshot_json(item, active_ids) for item in value]
        finally:
            active_ids.remove(marker)
    if isinstance(value, dict):
        marker = id(value)
        if marker in active_ids:
            raise ValueError("result contains a cycle")
        active_ids.add(marker)
        try:
            copied: dict[str, Any] = {}
            for key, child in value.items():
                if not isinstance(key, str):
                    raise ValueError("result keys must be strings")
                copied[str(key)] = _snapshot_json(child, active_ids)
            return copied
        finally:
            active_ids.remove(marker)
    raise ValueError("unsupported result type")


def snapshot_json_result(value: Any) -> Any:
    """Validate success-result JSON data and return an isolated copy."""

    return _snapshot_json(value, set())


def clone_json_result(value: Any) -> Any:
    """Clone already validated JSON data without sharing mutable containers."""

    if isinstance(value, list):
        return [clone_json_result(item) for item in value]
    if isinstance(value, dict):
        return {key: clone_json_result(child) for key, child in value.items()}
    return value

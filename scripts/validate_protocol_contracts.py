#!/usr/bin/env python3
"""Validate event/command registries against their JSON Schema definitions.

Examples are synthesized from each schema's declared constraints. This checks
structural consistency; domain owners must still review semantic correctness.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
PROTO = ROOT / "docs" / "protocols"
FORMAT = FormatChecker()


def load(name: str) -> dict[str, Any]:
    return json.loads((PROTO / name).read_text(encoding="utf-8"))


def sample(schema: dict[str, Any]) -> Any:
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]

    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), kind[0])

    if kind == "object":
        props = schema.get("properties", {})
        result = {key: sample(props[key]) for key in schema.get("required", [])}
        minimum = schema.get("minProperties", 0)
        for key in props:
            if len(result) >= minimum:
                break
            if key not in result:
                result[key] = sample(props[key])
        return result

    if kind == "array":
        count = schema.get("minItems", 0)
        item_schema = schema.get("items", {})
        values = [sample(item_schema) for _ in range(count)]
        if schema.get("uniqueItems"):
            values = list(dict.fromkeys(values))
            while len(values) < count:
                values.append(sample(item_schema))
        return values

    if kind == "string":
        fmt = schema.get("format")
        if fmt == "date-time":
            return "2026-01-01T00:00:00Z"
        pattern = schema.get("pattern", "")
        if "a-f0-9" in pattern and "64" in pattern:
            value = "a" * 64
        elif "1" in pattern and "\\." in pattern:
            value = "1.0"
        else:
            value = "x" * max(1, schema.get("minLength", 0))
        min_len = schema.get("minLength", 0)
        if len(value) < min_len:
            value += "x" * (min_len - len(value))
        max_len = schema.get("maxLength")
        if max_len is not None:
            value = value[:max_len]
        return value

    if kind == "integer":
        return schema.get("minimum", 0)
    if kind == "number":
        return schema.get("minimum", 0.0)
    if kind == "boolean":
        return True
    if kind == "null":
        return None

    # An unconstrained schema is intentionally represented by an object.
    return {}


def validator(schema: dict[str, Any]) -> Draft202012Validator:
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FORMAT)


def validate_definitions(
    label: str,
    schema_doc: dict[str, Any],
    registry_doc: dict[str, Any],
    entries_key: str,
    type_key: str,
) -> int:
    definitions = schema_doc.get("$defs", {})
    seen: set[str] = set()
    count = 0
    for entry in registry_doc[entries_key]:
        name = entry[type_key]
        if name in seen:
            raise SystemExit(f"duplicate {type_key}: {name}")
        seen.add(name)
        ref = entry.get("payload_schema_ref")
        if not ref or "#/$defs/" not in ref:
            raise SystemExit(f"{label} missing payload schema ref: {name}")
        definition = ref.split("#/$defs/", 1)[1]
        if definition not in definitions:
            raise SystemExit(f"{label} unknown payload schema ref: {name}: {ref}")
        if not entry.get("producer") or not entry.get("consumers" if label == "event" else "permissions"):
            raise SystemExit(f"{label} registry entry incomplete: {name}")

        root_schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "$defs": definitions,
            "$ref": f"#/$defs/{definition}",
        }
        v = validator(root_schema)
        example = sample(definitions[definition])
        errors = sorted(v.iter_errors(example), key=lambda error: list(error.path))
        if errors:
            raise SystemExit(f"{label} example invalid for {name}: {errors[0].message}")

        # Every current definition declares required fields. Empty objects must
        # therefore fail; this catches accidentally weakened payload contracts.
        if definitions[definition].get("required") and v.is_valid({}):
            raise SystemExit(f"{label} schema unexpectedly accepts empty payload: {name}")
        count += 1
    return count


def main() -> None:
    event_envelope = load("event-envelope.schema.json")
    command_envelope = load("command-envelope.schema.json")
    event_payloads = load("event-payloads.schema.json")
    command_payloads = load("command-payloads.schema.json")
    event_registry = load("event-registry.json")
    command_registry = load("command-registry.json")

    event_validator = validator(event_envelope)
    command_validator = validator(command_envelope)

    event_count = validate_definitions(
        "event", event_payloads, event_registry, "events", "event_type"
    )
    command_count = validate_definitions(
        "command", command_payloads, command_registry, "commands", "command_type"
    )

    for event in event_registry["events"]:
        definition = event["payload_schema_ref"].split("#/$defs/", 1)[1]
        payload = sample(event_payloads["$defs"][definition])
        envelope = {
            "schema_version": "1.0",
            "event_id": "evt-contract-fixture",
            "event_type": event["event_type"],
            "source": {"principal_id": "fixture", "instance_id": "fixture-host"},
            "occurred_at": "2026-01-01T00:00:00Z",
            "received_at": "2026-01-01T00:00:01Z",
            "payload": payload,
            "payload_hash": "a" * 64,
            "owner_id": "owner-fixture",
        }
        if "character" in event.get("scope", ""):
            envelope["character_id"] = "character-fixture"
        errors = list(event_validator.iter_errors(envelope))
        if errors:
            raise SystemExit(f"event envelope invalid for {event['event_type']}: {errors[0].message}")

    for command in command_registry["commands"]:
        definition = command["payload_schema_ref"].split("#/$defs/", 1)[1]
        payload = sample(command_payloads["$defs"][definition])
        envelope = {
            "schema_version": "1.0",
            "request_id": "req-contract-fixture",
            "command_type": command["command_type"],
            "source": {"principal_id": "fixture", "instance_id": "fixture-host"},
            "requested_at": "2026-01-01T00:00:00Z",
            "payload": payload,
            "owner_id": "owner-fixture",
        }
        errors = list(command_validator.iter_errors(envelope))
        if errors:
            raise SystemExit(f"command envelope invalid for {command['command_type']}: {errors[0].message}")

    print(
        f"Protocol contract validation passed: "
        f"{event_count} event payloads, {command_count} command payloads, "
        f"{len(event_registry['events'])} event envelopes, "
        f"{len(command_registry['commands'])} command envelopes."
    )


if __name__ == "__main__":
    main()

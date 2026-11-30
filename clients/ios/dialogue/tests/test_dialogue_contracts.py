"""IOS-03 shared fixtures checked against the repository's current contracts.

REST and event schemas are loaded from their canonical sources. The stream
examples have no frozen public schema: the separate candidate check uses the
documented required fields and explicitly local sequence/type policies only.
"""

import json
from pathlib import Path
import unittest

try:
    import yaml
    from jsonschema import Draft202012Validator, FormatChecker
except ImportError as error:
    raise RuntimeError(
        "Install clients/ios/scripts/requirements-checks.txt in the project Python environment."
    ) from error


ROOT = Path(__file__).resolve().parents[4]
FIXTURE = ROOT / "clients/ios/Packages/AetheriaPreview/Tests/AetheriaPreviewTests/Fixtures/dialogue-contracts.json"
FORMAT = FormatChecker()


def local_reference(document, reference):
    """Resolve only repository-local JSON pointers; never retrieve remote refs."""
    if not reference.startswith("#/"):
        raise ValueError("Only a local schema reference is supported in this check.")
    value = document
    for part in reference[2:].split("/"):
        value = value[part.replace("~1", "/").replace("~0", "~")]
    return value


def resolve(document, value):
    if isinstance(value, dict):
        if "$ref" in value:
            if set(value) != {"$ref"}:
                raise ValueError("Schema reference siblings require an explicit compatibility review.")
            return resolve(document, local_reference(document, value["$ref"]))
        return {key: resolve(document, item) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(document, item) for item in value]
    return value


def operation(document, operation_id):
    matches = [value for path in document["paths"].values()
               for value in path.values()
               if isinstance(value, dict) and value.get("operationId") == operation_id]
    if len(matches) != 1:
        raise ValueError(f"Expected one canonical operation: {operation_id}")
    return matches[0]


def schema_validator(document, schema):
    expanded = resolve(document, schema)
    Draft202012Validator.check_schema(expanded)
    return Draft202012Validator(expanded, format_checker=FORMAT)


class DialogueContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.openapi = yaml.safe_load((ROOT / "docs/api/openapi.yaml").read_text(encoding="utf-8"))
        cls.events = json.loads((ROOT / "docs/protocols/event-payloads.schema.json").read_text(encoding="utf-8"))
        cls.registry = json.loads((ROOT / "docs/protocols/event-registry.json").read_text(encoding="utf-8"))
        cls.websocket = (ROOT / "docs/api/websocket.md").read_text(encoding="utf-8")
        submit = operation(cls.openapi, "submitDialogueTurn")
        cancel = operation(cls.openapi, "cancelDialogueTurn")
        turn = operation(cls.openapi, "getDialogueTurn")
        cls.schemas = {
            "submit": submit["requestBody"]["content"]["application/json"]["schema"],
            "accepted": submit["responses"]["202"]["content"]["application/json"]["schema"],
            "cancel": cancel["requestBody"]["content"]["application/json"]["schema"],
            "operation": cancel["responses"]["202"]["content"]["application/json"]["schema"],
            "turn": turn["responses"]["200"]["content"]["application/json"]["schema"],
            "message": {"$ref": "#/components/schemas/Message"},
        }
        cls.validators = {name: schema_validator(cls.openapi, schema) for name, schema in cls.schemas.items()}

    def test_shared_fixture_inventory_is_explicit_and_unique(self):
        self.assertEqual(self.fixtures["format_version"], 1)
        self.assertIn("local Mock policies", self.fixtures["scope"])
        names = [case["name"] for group in ("rest", "request_headers", "stream_candidates", "committed_event_payloads")
                 for case in self.fixtures[group]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(self.validators), {case["shape"] for case in self.fixtures["rest"]})
        for shape in self.validators:
            with self.subTest(shape=shape):
                self.assertEqual({True, False}, {case["valid"] for case in self.fixtures["rest"] if case["shape"] == shape})

    def test_shared_rest_payloads_against_current_openapi(self):
        for case in self.fixtures["rest"]:
            with self.subTest(case=case["name"]):
                errors = list(self.validators[case["shape"]].iter_errors(case["payload"]))
                self.assertEqual(not errors, case["valid"], [error.message for error in errors])

    def test_request_headers_use_canonical_header_parameters(self):
        for case in self.fixtures["request_headers"]:
            endpoint = operation(self.openapi, case["operation_id"])
            parameters = [resolve(self.openapi, item) for item in endpoint["parameters"]]
            headers = [item for item in parameters if item["in"] == "header"]
            schema = {"type": "object",
                      "required": [item["name"] for item in headers if item.get("required")],
                      "properties": {item["name"]: item["schema"] for item in headers}}
            with self.subTest(case=case["name"]):
                self.assertIn("X-Request-ID", schema["required"])
                self.assertIn("Idempotency-Key", schema["required"])
                self.assertEqual(schema_validator(self.openapi, schema).is_valid(case["headers"]), case["valid"])
        self.assertNotIn("request_id", self.schemas["cancel"]["properties"])
        self.assertFalse(self.schemas["cancel"]["additionalProperties"])

    def test_unicode_length_boundaries_come_from_current_schema(self):
        for shape, field in (("submit", "text"), ("cancel", "reason")):
            maximum = self.schemas[shape]["properties"][field]["maxLength"]
            source = next(case["payload"] for case in self.fixtures["rest"] if case["shape"] == shape and case["valid"])
            valid = {**source, field: "界" * maximum}
            invalid = {**valid, field: valid[field] + "界"}
            with self.subTest(shape=shape):
                self.assertTrue(self.validators[shape].is_valid(valid))
                self.assertFalse(self.validators[shape].is_valid(invalid))
        # JSON Schema counts Unicode code points, independently of the UI's
        # 4,000 extended-grapheme draft limit.
        maximum = self.schemas["cancel"]["properties"]["reason"]["maxLength"]
        value = {"expected_generation": 1, "reason": "e\u0301" * (maximum // 2)}
        self.assertTrue(self.validators["cancel"].is_valid(value))
        self.assertFalse(self.validators["cancel"].is_valid({**value, "reason": value["reason"] + "e"}))

    def test_acceptance_operation_and_unknown_turn_are_distinct(self):
        self.assertEqual(set(self.schemas["accepted"]["properties"]["status"]["enum"]), {"accepted", "queued"})
        operation_schema = resolve(self.openapi, self.schemas["operation"])
        self.assertIn("unknown", operation_schema["properties"]["status"]["enum"])
        self.assertNotIn("enum", self.schemas["turn"]["properties"]["status"])
        self.assertTrue(self.validators["turn"].is_valid({"turn_id": "mock-turn-1", "status": "future-host-state"}))

    def test_committed_event_carries_a_reference_not_message_text(self):
        entry = next(event for event in self.registry["events"] if event["event_type"] == "dialogue.message.committed")
        source, pointer = entry["payload_schema_ref"].split("#", 1)
        self.assertEqual(source, "./event-payloads.schema.json")
        schema = local_reference(self.events, "#" + pointer)
        validator = schema_validator(self.events, schema)
        self.assertNotIn("content", schema["properties"])
        self.assertIn("content_ref", schema["properties"])
        for case in self.fixtures["committed_event_payloads"]:
            with self.subTest(case=case["name"]):
                self.assertEqual(validator.is_valid(case["payload"]), case["valid"])
        self.assertNotIn("dialogue.turn.completed", {event["event_type"] for event in self.registry["events"]})

    def test_stream_candidates_match_documented_fields_and_local_sequence_policy(self):
        self.assertIn("Proposed", self.websocket)
        self.assertIn("OD-023", self.websocket)
        for case in self.fixtures["stream_candidates"]:
            row = next(line for line in self.websocket.splitlines() if line.startswith("| " + case["kind"] + " |"))
            required = [name.strip() for name in row.split("|")[2].split(",")]
            value = case["payload"]
            sequence_key = "sequence" if case["kind"] == "message.delta" else "final_sequence"
            sequence = value.get(sequence_key)
            # This is a local DTO profile, not a new public WS schema.
            minimum = 1 if case["kind"] == "message.delta" else 0
            valid = (all(name in value for name in required)
                     and all(isinstance(value.get(name), str) for name in required if name != sequence_key)
                     and type(sequence) is int and sequence >= minimum)
            with self.subTest(case=case["name"]):
                self.assertEqual(valid, case["valid"])


if __name__ == "__main__":
    unittest.main()

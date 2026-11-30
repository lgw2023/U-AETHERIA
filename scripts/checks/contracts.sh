#!/bin/sh
set -eu

npx --yes @redocly/cli@2.83.0 lint docs/api/openapi.yaml
python3 -B - <<'PY'
import json
from pathlib import Path

for path in Path("docs/protocols").glob("*.json"):
    schema = json.loads(path.read_text(encoding="utf-8"))
    if path.name == "event-envelope.schema.json" and "payload_hash" not in schema["required"]:
        raise ValueError("event envelope must require payload_hash")
PY
python3 -B scripts/validate_protocol_contracts.py
python3 -B scripts/validate_sqlite_contracts.py
python3 -B -m unittest discover -s spikes/reference-core -p 'test_*.py' -v
python3 -B -m unittest discover -s spikes/dsh-runtime -v
python3 -B -m unittest discover -s m0/tests -v
python3 -B -m unittest discover -s spikes/perception -v
node --experimental-sqlite --test m0/tests/test_reconciliation.mjs m0/tests/test_live_transport.mjs

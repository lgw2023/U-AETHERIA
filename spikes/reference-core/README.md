# Reference Core Invariants Spike

**Status: Experimental reference model, not production code.**

This Python/SQLite prototype turns selected U-AETHERIA domain invariants into executable tests. It is intentionally independent of the eventual macOS Host/Core implementation (the production stack remains undecided) and DSH runtime.

## Run

```bash
python -m unittest discover -s spikes/reference-core -p 'test_*.py' -v
```

## Covered invariants

- Owner/Character/Actor ownership is checked before memory writes.
- Memory corrections create new versions; forgetting creates a tombstone and removes it from context projections.
- Automatic personality candidates cannot modify user-only or locked fields; stale candidates cannot overwrite newer versions.
- Relationship events are idempotent by source event and dimension.
- Relationship values never grant consent or system permissions.
- Consent revocation immediately blocks subsequent use.
- Permission version changes reject late observations.
- Goal candidates do not execute tools or create real-world side effects without explicit acceptance and a separate authorized command path.

## Non-goals

- No production schema, migrations, API server, vector database, LLM, DSH or Live2D renderer.
- No performance claims.
- No age verification implementation.
- No production persistence/backup guarantees.

A passing test demonstrates only that this reference model enforces the tested invariant. It does not validate the future application implementation.

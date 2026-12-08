"""Read migrated Core ledgers independently of the bridge's audit inventory."""

from contextlib import closing
from hashlib import file_digest
import json
import sqlite3

from aetheria_m0.store import VERSION

# Explicit SQL against the authority. Never import bridge table or column lists:
# removing an observation from the bridge must fail the evidence join.
LEDGERS = """
    SELECT * FROM perception_grants;
    SELECT * FROM perception_requests;
    SELECT * FROM live_admissions;
    SELECT * FROM proactive_attempts;
    SELECT * FROM proactive_grants;
    SELECT * FROM proactive_idle_use;
    SELECT * FROM proactive_events;
    SELECT * FROM proactive_receipts;
    SELECT * FROM proactive_social;
    SELECT * FROM social_use;
    SELECT * FROM social_operations;
    SELECT * FROM extraction_grants;
    SELECT * FROM extraction_attempts;
    SELECT * FROM assisted_results;
    SELECT * FROM assisted_versions;
    SELECT * FROM assisted_recall;
    SELECT * FROM role_observations;
    SELECT * FROM reflection_grants;
    SELECT * FROM reflection_attempts;
    SELECT * FROM reflection_evidence_review;
    SELECT * FROM reflection_text_grants;
    SELECT * FROM cognition_scopes;
    SELECT * FROM continuous_grants;
    SELECT * FROM cognition_opportunities;
    SELECT * FROM continuous_attempts;
    SELECT * FROM continuous_results;
    SELECT * FROM growth_dismissals;
    SELECT * FROM growth_reviews;
    SELECT * FROM local_discovery_spans;
    SELECT * FROM local_discovery_metrics;
    SELECT * FROM proactive_followups;
    SELECT * FROM local_auto_followup_plans;
    SELECT * FROM local_auto_followup_items;
"""
SETTINGS = """
    SELECT owner_id, character_id, version, enabled, frequency, quiet_start, quiet_end,
           paused_until, next_due, content_mode, grant_id, adaptive_pacing
      FROM proactive_settings ORDER BY owner_id, character_id
"""
A26_COUNTS = {
    "role_observations": 4,
    "reflection_evidence_review": 4,
    "reflection_grants": 1,
    "reflection_attempts": 1,
}


def file_sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read_purpose(path, *, digest=None):
    if digest is not None and file_sha256(path) != digest:
        raise ValueError(f"SQLite snapshot digest mismatch: {path.name}")
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            schema = db.execute("PRAGMA user_version").fetchone()[0]
            if schema != VERSION or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError(f"Invalid purpose snapshot schema or references: {path.name}")
            rows = {}
            for statement in LEDGERS.strip().rstrip(";").split(";"):
                table = statement.split()[-1]
                rows[table] = sorted(json.dumps(dict(row), sort_keys=True) for row in db.execute(statement))
            settings = [dict(row) for row in db.execute(SETTINGS)]
    except sqlite3.DatabaseError as error:
        raise ValueError(f"SQLite purpose oracle failed for {path.name}: {error}") from error
    return {"schema": schema, "rows": rows, "settings": settings}


def counts(point):
    return {table: len(rows) for table, rows in point["rows"].items()}


def require_profile(point, *, a26=False, settings=()):
    allowed = A26_COUNTS if a26 else {}
    for table, count in counts(point).items():
        if count != allowed.get(table, 0):
            raise ValueError(f"Unexpected purpose rows in {table}: {count}")
    if point["settings"] != list(settings):
        raise ValueError("Unexpected proactive settings or schedule values")


def require_unchanged(point, baseline):
    for table, rows in point["rows"].items():
        if rows != baseline["rows"][table]:
            raise ValueError(f"Purpose ledger changed: {table}")
    if point["settings"] != baseline["settings"]:
        raise ValueError("Proactive settings or schedule changed")


def verify_audit(directory, audit):
    digest = audit["purpose_sqlite_sha256"]
    if not isinstance(digest, str) or len(digest) != 64:
        raise ValueError("Missing final purpose snapshot digest")
    point = read_purpose(directory / "purpose-final.sqlite", digest=digest)
    if (point["schema"] != audit["store_schema"]
            or json.dumps(counts(point), sort_keys=True) != json.dumps(audit["purpose_rows"], sort_keys=True)
            or json.dumps(point["settings"], sort_keys=True) != json.dumps(audit["proactive_settings"], sort_keys=True)):
        raise ValueError(f"Bridge audit differs from SQLite purpose ledger: {directory.name}")
    return point

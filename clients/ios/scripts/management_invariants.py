"""Strict profile invariants shared by IOS-08 network and native evidence checks."""

from aetheria_m0.store import VERSION as CORE_SCHEMA_VERSION

ZERO_COUNTERS = ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_uses")


def valid_management_profile(record, *, schema_key):
    # Require the exact schema supported by the tested checkout, not an old
    # literal or a permissive minimum. Values must come from SQLite audits.
    version = record.get(schema_key)
    return (type(version) is int and version == CORE_SCHEMA_VERSION
            and all(type(record.get(key)) is int and record[key] == 0 for key in ZERO_COUNTERS))

"""Fixed vocabulary only. Core stderr is appended to the local host log."""
import json
import sys
from time import time

CODES = frozenset(("timeout", "format", "stale_id", "boundary", "invalidated", "window",
                   "transport", "storage", "scene_unanchored", "evidence", "empty", "cancelled"))


def emit(**fields):
    try:
        print("growth_v2", json.dumps(dict(ts=int(time()), **fields), separators=(",", ":")),
              file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


def batch(mode, sent, parsed, valid, persisted, reasons, *, cohort="unknown", consolidated=False):
    lane = {"reflect": "reflection", "chapters": "chapters", "brake": "brake"}[mode]
    counts = {}
    if mode == "chapters":
        substantive = sent and (valid or cohort == "substantive")
        skip = sent and not substantive and cohort == "skip"
        normal = skip and parsed and consolidated and not persisted and reasons <= {"empty", "boundary"}
        counts = dict(substantive=int(substantive), substantive_saved=int(substantive and persisted),
                      skip_expected=int(skip), skipped=int(normal), unclassified=int(sent and not substantive and not skip))
    emit(lane=lane, **counts, sent=int(sent), parsed=int(sent and parsed), evidence_valid=int(sent and valid),
         persisted=int(sent and persisted), reasons=sorted(CODES.intersection(reasons)))


def event(reason):
    if reason in {"plan_create", "plan_move", "plan_cancel", "plan_restore", "plan_rebuild",
                  "plan_abstain", "older_plan", "plan_withdraw"}:
        emit(lane="plan", reason=reason, count=1)
    elif reason in {"scene_timeout", "query_timeout", "identity_ambiguous", "reported_only"}:
        emit(lane="recall", reason=reason, count=1)

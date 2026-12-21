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


def batch(mode, sent, parsed, valid, persisted, reasons):
    lane = {"reflect": "reflection", "chapters": "chapters", "brake": "brake"}[mode]
    emit(lane=lane, sent=int(sent), parsed=int(sent and parsed), evidence_valid=int(sent and valid),
         persisted=int(sent and persisted), reasons=sorted(CODES.intersection(reasons)))

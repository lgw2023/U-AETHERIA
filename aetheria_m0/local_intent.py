"""Boundaries for local retrieval and a separately authorized background intent.

No model, credential, implicit second send or linguistic matching lives here.
"""
from dataclasses import dataclass
from math import isfinite
from typing import Protocol

from .schema_v2 import Decision


@dataclass(frozen=True)
class Candidate:
    memory_id: str
    version: int
    content: str


class LocalRanker(Protocol):
    def __call__(self, query: str, admitted: tuple[Candidate, ...]) -> list[tuple[str, int, float]]: ...


def rank_admitted(query, admitted, ranker: LocalRanker):
    """M2 supplies a permission-filtered snapshot. Scores never grant access."""
    if not admitted or not query:
        return ()
    allowed = {(c.memory_id, c.version) for c in admitted}
    if len(allowed) != len(admitted):
        raise ValueError("duplicate_candidate")
    scores = []
    for mid, version, score in ranker(query, tuple(admitted)):
        if (type(mid) is not str or type(version) is not int or (mid, version) not in allowed
                or type(score) is not float or not isfinite(score)):
            raise ValueError("invalid_rank")
        allowed.remove((mid, version))
        scores.append((mid, version, score))
    return tuple(sorted(scores, key=lambda item: -item[2]))


def object_query(text, selected):
    """A caller may explicitly select literal objects. Never guess them."""
    if (type(selected) is tuple and 1 <= len(selected) <= 4
            and all(type(s) is str and 2 <= len(s) <= 24 and s.strip() and s in text for s in selected)
            and len(set(selected)) == len(selected)):
        return Decision(recall=selected, lookup="object")
    return Decision()


@dataclass(frozen=True)
class IntentTicket:
    scope: tuple
    operation: str
    stamp: tuple
    settings_version: int
    route_revision: str
    epoch: str


class IntentPort(Protocol):
    """Trusted driver owns its independent grant and debits at before_send.

    Only instruction and current text may be sent. Ticket stays local.
    """
    def authorized(self, ticket: IntentTicket) -> bool: ...
    async def infer(self, instruction: str, text: str, before_send) -> str: ...

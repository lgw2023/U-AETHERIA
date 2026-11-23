"""Read-only local semantic intent. Media and cognitive content stay inside their owning domains."""

from hashlib import sha256
import time

from .history import snapshot_live
from .identity import LEGACY
from .store import Rejected


def intent(store, scope, row, generation, outfit, recipient, streaming, core_epoch):
    if scope == LEGACY or type(generation) is not int or not 0 < generation < 2**53:
        raise Rejected("invalid_request")
    if not store.conversations.active(scope):
        raise Rejected("scope_inactive")
    snapshot = store.context_for_turn(row["id"])
    if snapshot and not snapshot_live(store, *snapshot, recipient=recipient):
        raise Rejected("context_invalidated")
    source = store.db.execute(
        """
        SELECT source_event_id FROM experience_sources WHERE owner_id=? AND character_id=?
        AND conversation_id=? AND turn_id=? ORDER BY history_seq DESC LIMIT 1
        """,
        (*scope, row["turn_id"]),
    ).fetchone()
    if not source:
        raise Rejected("no_committed_source")
    state = {
        "queued": "attentive",
        "dispatching": "thinking",
        "running": "speaking" if streaming else "thinking",
        "cancelling": "attentive",
        "completed": "idle",
        "cancelled": "idle",
    }.get(row["turn_state"], "unavailable")
    identity = "\n".join([core_epoch, row["turn_id"], source[0], state, outfit, str(generation)])
    return {
        "command_id": sha256(identity.encode()).hexdigest(),
        "character_id": scope.character_id,
        "core_epoch": core_epoch,
        "turn_id": row["turn_id"],
        "source_event_id": source[0],
        "presentation_generation": generation,
        "semantic_state": state,
        "expression_intent": None,
        "motion_intent": None,
        "outfit_id": outfit,
        "priority": "dialogue",
        "interrupt_policy": "replace",
        "expires_at": int(time.time() * 1000) + 2000,
        "channel": "portrait",
        "required_capabilities": ["portrait"],
        "playback_id": None,
    }

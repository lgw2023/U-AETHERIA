"""Read-only local semantic intent. Media and cognitive content stay inside their owning domains."""

from dataclasses import dataclass, field
from hashlib import sha256
import time

from .history import turn_snapshot_live
from .identity import LEGACY, Scope, now_ms
from .outfits import PACKAGES, PROFILE, package
from .store import Rejected


def intent(store, scope, row, generation, outfit, recipient, streaming, core_epoch, *, quiet=False):
    if scope == LEGACY or type(generation) is not int or not 0 < generation < 2**53:
        raise Rejected("invalid_request")
    if not store.conversations.active(scope):
        raise Rejected("scope_inactive")
    if store.context_reset(row["id"]):
        raise Rejected("context_invalidated")
    snapshot = store.context_for_turn(row["id"])
    if snapshot and not turn_snapshot_live(
        store, *snapshot, recipient=recipient, in_flight=row["turn_state"] != "completed"
    ):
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
    if quiet and row["turn_state"] in ("dispatching", "running", "completed"):
        # Keep the listener pose through a quiet acknowledgment. No speech or
        # work animation, and no dialogue content crosses the portrait boundary.
        state = "attentive"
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


# Private M0 read model for the resident native surface. Core restart discards deliveries.
WORKSHOP_METHODS = frozenset({"workshop_state", "workshop_validate", "workshop_receipt", "workshop_retire"})
COMMITTED = ["accepted", "started", "visual_committed", "completed"]
VISUAL = COMMITTED[:-1]
INTERRUPTED = [*VISUAL, "interrupted"]
RECEIPTS = (COMMITTED[:1], COMMITTED[:2], VISUAL, COMMITTED, INTERRUPTED,
            ["accepted", "failed"], ["accepted", "started", "failed"], [*VISUAL, "failed"])


@dataclass
class Delivery:
    selection: str
    keys: dict
    expires_at: int
    versions: tuple
    # At most four distinct prefixes of one legal chain; replay preserves the original timestamp.
    confirmations: dict = field(default_factory=dict)

    def receive(self, scope, generation, latest_operation, request):
        if now_ms() >= self.expires_at or any(request.get(k) != v for k, v in self.keys.items()):
            raise Rejected("stale_presentation")
        stages = request.get("stages")
        if stages not in RECEIPTS:
            raise Rejected("invalid_request")
        chain = tuple(stages)
        if chain in self.confirmations:
            return self.confirmations[chain]
        prior = next(reversed(self.confirmations), ())
        if stages == INTERRUPTED:
            if prior != tuple(VISUAL):
                raise Rejected("stale_presentation")
        elif self.keys["operation"] != latest_operation:
            raise Rejected("stale_presentation")
        if chain[:len(prior)] != prior:
            raise Rejected("id_conflict")
        ack = dict(**self.keys, **scope._asdict(), generation=generation, stages=stages, received_at_ms=now_ms())
        self.confirmations[chain] = ack
        return ack


@dataclass
class Surface:
    generation: int
    scope: Scope
    current: Delivery | None = None
    previous: Delivery | None = None
    outfit_scope: dict | None = None
    retired: bool = False
    issued: int = 0

    def issue(self, selection, item, operation, versions):
        if not self.current or self.current.selection != selection:
            self.issued += 1
            # Returning to the same pose after replacement is a separate execution.
            command = sha256(f"{selection}/{self.issued}".encode()).hexdigest()
            keys = dict(command_id=command, core_epoch=item["core_epoch"], turn_id=item["turn_id"],
                        operation=operation)
            self.previous = self.current
            self.current = Delivery(selection, keys, item["expires_at"], versions)
        self.current.expires_at = item["expires_at"]
        return self.current.keys

    def receive(self, core, latest_operation, versions, request):
        for delivery in (self.current, self.previous):
            if delivery and delivery.keys["command_id"] == request.get("command_id"):
                break
        else:
            raise Rejected("stale_presentation")
        operation = delivery.keys["operation"]
        if delivery.versions != versions or delivery.keys["core_epoch"] != core.generation:
            raise Rejected("stale_presentation")
        snapshot = core.store.context_for_turn(operation)
        recipient = getattr(core, "effective_recipient", core.recipient)
        state = core.store.get(operation)["turn_state"]
        if snapshot and not turn_snapshot_live(
            core.store, *snapshot, recipient=recipient, in_flight=state != "completed"
        ):
            raise Rejected("context_invalidated")
        return delivery.receive(self.scope, self.generation, latest_operation, request)


class WorkshopPresentations:
    def __init__(self):
        self.surfaces = {}

    def command(self, core, scope, request):
        surface = request.get("surface_id")
        generation = request.get("generation")
        method = request["method"]
        if (not isinstance(surface, str) or len(surface) != 64 or not surface.isascii()
                or not surface.isalnum() or type(generation) is not int or not 0 < generation < 2**53
                or scope == LEGACY):
            raise Rejected("invalid_request")
        outfit_scope = request.get("outfit_scope")
        if outfit_scope is not None and method != "workshop_retire":
            if not isinstance(outfit_scope, dict) or outfit_scope.get("character_id") != scope.character_id:
                raise Rejected("stale_binding")
            inspected = core.outfits.command(dict(method="outfit_inspect", character_id=scope.character_id,
                profile_id=PROFILE, lease=outfit_scope.get("renderer_lease"), core_epoch=core.generation))
            active = inspected["active"]
            outfit = active["ticket"]["outfit_id"] if active else None
            if (outfit not in PACKAGES or active != outfit_scope.get("active") or inspected["pending"]
                    or any(active["ticket"].get(k) != v for k, v in package(outfit).items())):
                raise Rejected("stale_binding")
        slot = self.surfaces.get(surface)
        if not slot or generation > slot.generation:
            if method in ("workshop_receipt", "workshop_validate"):
                raise Rejected("stale_presentation")
            if not slot and len(self.surfaces) >= 128:
                raise Rejected("queue_full")
            slot = self.surfaces[surface] = Surface(generation, scope, outfit_scope=outfit_scope)
        if generation != slot.generation or scope != slot.scope:
            raise Rejected("stale_presentation")
        if method == "workshop_retire":
            slot.retired = True
            slot.current = slot.previous = None
            return {"retired": True}
        if slot.retired or slot.outfit_scope != outfit_scope:
            raise Rejected("stale_presentation")
        if not core.store.conversations.active(scope):
            raise Rejected("scope_inactive")

        # A late assistant/tool result from an older turn cannot move the binding backwards.
        latest = core.store.db.execute("""
            SELECT e.operation, d.version, c.permission_version, d.context_generation FROM experience_sources e
            JOIN conversation_history h ON h.seq=e.history_seq
            JOIN conversations d ON d.id=e.conversation_id
            JOIN characters c ON c.id=e.character_id
            WHERE e.owner_id=? AND e.character_id=? AND e.conversation_id=? AND h.kind='user'
                AND h.seq > d.context_boundary
            ORDER BY e.history_seq DESC LIMIT 1
        """, scope).fetchone()
        if not latest:
            if method in ("workshop_receipt", "workshop_validate"):
                raise Rejected("stale_presentation")
            return {"semantic_state": "idle"}
        op, conversation_version, permission_version, context_generation = latest
        versions = (conversation_version, permission_version, context_generation)
        if method == "workshop_receipt":
            return slot.receive(core, op, versions, request)
        recipient = getattr(core, "effective_recipient", core.recipient)
        item = intent(core.store, scope, core.store.get(op), generation, active["ticket"]["package_id"] if outfit_scope else "DeepSeek", recipient,
                      any(d["id"] == op for d in core.deltas), core.generation, quiet=core.proactive.quiet_pose(scope, op))
        identity = f"{surface}/{conversation_version}/{permission_version}/{item['command_id']}"
        if method == "workshop_validate":
            delivery = slot.current
            if (not delivery or delivery.selection != identity or delivery.expires_at <= now_ms()
                    or any(request.get(k) != v for k, v in delivery.keys.items())):
                raise Rejected("stale_presentation")
            return {"valid": True}
        keys = slot.issue(identity, item, op, versions)
        return {**keys, **scope._asdict(), "generation": generation,
                "semantic_state": item["semantic_state"], "expires_at": item["expires_at"]}

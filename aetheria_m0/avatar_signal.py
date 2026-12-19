"""Opt-in in-process source for an isolated Studio preview. No new IPC method."""
from hashlib import sha256
import json
from uuid import uuid4

from .identity import Rejected, now_ms
from .proactive import STAGES


class AvatarProjection:
    """One immutable conversation binding per preview. Core owns all presentation decisions."""

    def __init__(self, core, scope, generation, *, companion_surface=None):
        if type(generation) is not int or not 0 < generation < 2**53:
            raise ValueError("invalid generation")
        self.core, self.scope = core, scope
        self.epoch = core.generation
        self.generation = generation
        self.companion_surface = companion_surface
        self.surface = sha256(uuid4().bytes).hexdigest()
        self.sequence = 0
        self.retired = False

    @property
    def binding(self):
        return dict(core_epoch=self.epoch, presentation_generation=self.generation)

    async def _command(self, method, **keys):
        if self.retired or self.epoch != self.core.generation:
            raise Rejected("stale_presentation")
        return await self.core.command(dict(method=method, character_id=self.scope.character_id,
                                            conversation_id=self.scope.conversation_id, surface_id=self.surface,
                                            generation=self.generation, **keys))

    async def retire(self):
        if not self.retired:
            try:
                await self._command("workshop_retire")
            finally:
                self.retired = True

    def claimed_invitation(self):
        return None  # Ordinary previews never project a claim.

    async def snapshot(self):
        item = await self._command("workshop_state")
        phase = {"attentive": "listening", "thinking": "listening",
                 "speaking": "speaking", "idle": "idle"}.get(item.get("semantic_state"))
        if not phase or "command_id" not in item:
            # A new conversation has no workshop command. Only its validated
            # delivery may supply the short-lived idle command identity.
            if item == {"semantic_state": "idle"} and (event := self.claimed_invitation()):
                self.sequence += 1
                return dict(**self.binding, command_id=sha256(event["event_id"].encode()).hexdigest(),
                            expires_at=min(event["expires_at"], now_ms()+1500), sequence=self.sequence,
                            phase="idle", style=None, invite=dict(event_id=event["event_id"]))
            return None
        if (item["core_epoch"] != self.epoch or item["generation"] != self.generation
                or any(item[k] != v for k, v in self.scope._asdict().items())):
            raise Rejected("stale_presentation")
        expires = item["expires_at"]
        style = invite = None
        unit = self.core.store.cognitive.local_emotion_style(self.scope)
        if unit and now_ms() < unit.reference["valid_until"]:
            tone = unit.value["CURRENT_EMOTION_STYLE"]
            pair = tone["state"], tone["intensity"]
            if pair in (("engaged", "moderate"), ("settled", "moderate"), ("fading", "low")):
                style = dict(state=pair[0], intensity=pair[1])
                expires = min(expires, unit.reference["valid_until"])

        # A display claim alone is insufficient. Read only the live surface's
        # committed event. Never settle or acknowledge on behalf of the pet.
        policy = self.core.proactive
        presence = policy.presence
        if (phase == "idle" and self.companion_surface and presence and presence.available
                and presence.surface == self.companion_surface and presence.scope == self.scope
                and policy.monotonic() < presence.lease_until):
            settings = policy.settings(self.scope)
            event = policy.open_event()
            if (event and event["status"] == "displayed" and event["displayed_at"]
                    and event["surface_id"] == presence.surface
                    and event["settings_version"] == settings["version"]
                    and tuple(event[k] for k in ("permission_version", "conversation_version",
                                                  "context_generation")) == presence.stamp
                    and not policy.gate(presence, settings, policy.clock(), policy.monotonic())
                    and tuple(event[k] for k in self.scope._fields) == self.scope
                    and event["expires_at"] > now_ms() and json.loads(event["stages"]) == STAGES):
                invite = dict(event_id=event["event_id"])
                expires = min(expires, event["expires_at"])

        keys = {k: item[k] for k in ("core_epoch", "command_id", "turn_id", "operation")}
        valid = await self._command("workshop_validate", **keys)
        if valid != {"valid": True} or expires <= now_ms() or self.retired:
            raise Rejected("stale_presentation")
        if phase == "idle" and (event := self.claimed_invitation()):
            invite = dict(event_id=event["event_id"])
            expires = min(expires, event["expires_at"])
        self.sequence += 1
        return dict(**self.binding, command_id=item["command_id"], expires_at=expires,
                    sequence=self.sequence, phase=phase, style=style, invite=invite)

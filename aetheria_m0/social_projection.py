"""Explicit local integration seam for the existing DSH Context builder."""
from typing import Protocol

from .identity import Rejected
from .memory import digest


class SocialProjectionAdapter(Protocol):
    def build(self, scope) -> tuple[dict, dict]: ...
    def live(self, scope, context: dict, *, dispatch: bool = False) -> bool: ...


class LocalSocialProjection:
    def __init__(self, relationship, emotion):
        self.relationship, self.emotion = relationship, emotion

    def build(self, scope):
        # The runtime's direct participant is the Owner. External and other
        # conversation scopes can only be selected through the local read API.
        owner = self.relationship.evidence.memory.owner_actor()
        rel = self.relationship.project(scope.character_id, owner)
        emotion = self.emotion.project(scope.character_id)
        payload, refs = {}, {}
        if rel["state"]:
            payload["relationship"] = {"version":rel["version"], "subject_actor_id":owner, "scope_id":rel["scope_id"],
                                       "state":{dimension: row["state"] for dimension, row in rel["state"].items()}}
            refs["relationship"] = [row["candidate_id"] for row in rel["state"].values()]
        if emotion["state"] != "unknown":
            payload["emotion"] = {key: emotion[key] for key in (
                "version", "subject_actor_id", "scope_id", "state", "precision", "valid_until",
            )}
            refs["emotion"] = emotion["candidate_id"]
        return payload, {"social_hash":digest(payload), "social_refs":refs}

    def live(self, scope, context, *, dispatch=False):
        if "social_hash" not in context:
            return True
        try:
            if dispatch:
                return self.build(scope)[1]["social_hash"] == context["social_hash"]
            refs = context["social_refs"]
            if not refs:
                return True
            key, permission = self.emotion.access(scope.character_id)
            if key[:2] != scope[:2] or permission != context["scope"]["permission_version"]:
                return False
            for candidate in refs.get("relationship", ()):
                row = self.relationship.candidate(scope[:2], candidate)
                if (self.relationship.was_corrected(row)
                        or self.relationship.evidence_invalidations(row, permission, self.relationship.clock())):
                    return False
            if "emotion" in refs:
                row = self.emotion.candidate(scope[:2], refs["emotion"])
                if self.emotion.invalidations(row, permission, self.emotion.clock()):
                    return False
        except Rejected:
            return False
        # Natural temporal decay changes the next context, not past authorization.
        return True

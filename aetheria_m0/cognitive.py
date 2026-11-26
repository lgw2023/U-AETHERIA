"""Read-only, explicitly enabled composition for the synthetic DSH route."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import re
from typing import Protocol

from . import history
from .adapters import DSH_MODEL, DSH_PROVIDER
from .identity import Rejected, Scope, now_ms
from .memory import VISIBILITY

VERSION = 1
BLOCKS = ("identity_profile", "conversation", "memory", "persona", "relationship", "emotion")
TERM_PATTERN = re.compile(r"[a-z][a-z0-9-]{1,23}|[\u3400-\u9fff]+")
COMMON_TERMS = frozenset("我们 你们 他们 今天 现在 什么 怎么 如何 可以 一起 一下 这个 那个 有关 关于 我想 想问 的吗 了吗 喜欢".split())


@dataclass(frozen=True)
class ProviderRecipient:
    provider: str
    model: str
    port: int

    @classmethod
    def loopback(cls, port):
        return cls(DSH_PROVIDER, DSH_MODEL, port)

    def allowed(self):
        return ((self.provider, self.model) == (DSH_PROVIDER, DSH_MODEL)
                and type(self.port) is int and 1 <= self.port <= 65535)


@dataclass(frozen=True)
class ContextBudgetProfile:
    name: str = "m14-preview-baseline"
    version: int = 1
    maximum: int = history.TOKEN_BUDGET
    max_turns: int = history.MAX_TURNS
    order: tuple[str, ...] = BLOCKS

    def __post_init__(self):
        if (not 0 < self.maximum <= history.TOKEN_BUDGET or not 0 <= self.max_turns <= history.MAX_TURNS
                or len(self.order) != len(BLOCKS) or set(self.order) != set(BLOCKS)):
            raise ValueError("invalid_cognitive_budget_profile")


@dataclass(frozen=True)
class CognitiveContextRequest:
    scope: Scope
    user_input: str
    recipient: ProviderRecipient
    budget: ContextBudgetProfile = ContextBudgetProfile()


@dataclass(frozen=True)
class ContextBlock:
    name: str
    units: tuple
    available: int
    empty_reason: str = "no_eligible_source"


@dataclass(frozen=True)
class ContextUnit:
    value: object
    reference: dict


@dataclass(frozen=True)
class CognitiveContextSnapshot:
    document: dict
    manifest: dict
    metadata: dict


@dataclass(frozen=True)
class ContextIssue:
    block: str
    reason: str
    source: dict
    hard: bool = True


@dataclass(frozen=True)
class ContextInvalidationResult:
    issues: tuple[ContextIssue, ...]

    def allows(self, *, dispatch=False):
        return not any(issue.hard or dispatch for issue in self.issues)


class MemoryQueryAdapter(Protocol):
    def terms(self, text: str) -> tuple[str, ...]: ...


class LocalKeywordQuery:
    version = "zh-bigram-en-word-v1"

    def terms(self, text):
        terms = {}
        for term in TERM_PATTERN.findall(text[:160].lower()):
            words = [term] if term.isascii() else (term[i:i+2] for i in range(len(term)-1))
            for word in words:
                if word not in COMMON_TERMS:
                    terms[word] = None
        return tuple(terms)[:16]


def refs(rows):
    return [{"evidence_id": item["evidence_id"], "source_event_id": item["source_event_id"]}
            for item in rows]


def block(name, units, *, available=None, reason="no_eligible_source"):
    units = tuple(units)
    return ContextBlock(name, units, len(units) if available is None else available, reason)


class CognitiveContextOrchestrator:
    def __init__(self, store, *, query=None, clock=now_ms):
        self.store = store
        self.query = query if query is not None else LocalKeywordQuery()
        self.clock = clock

    def permission(self, scope, recipient):
        if not recipient.allowed():
            raise Rejected("provider_recipient_unapproved")
        identity = self.store.conversations.identity_projection(scope)
        if not self.store.conversations.active(scope):
            raise Rejected("archived")
        owner = self.store.identity.owner()
        if owner["owner_id"] != scope.owner_id:
            raise Rejected("context_scope_changed")
        policy = {
            "owner_id": scope.owner_id, "character_id": scope.character_id,
            "conversation_id": scope.conversation_id, "actor_id": identity["actor_id"],
            "scope_id": scope.conversation_id, "subject_actor_id": owner["actor_id"],
            "permission_version": identity["permission_version"], "provider_recipient": asdict(recipient),
            "authorized_purposes": ["conversation", "local_cognitive_preview"],
            "tool_authorization": "explicit_operation_approval",
            "consent": "no_additional_grant", "policy_version": 1,
        }
        return identity, policy

    def history_block(self, scope, recipient, max_turns):
        total, cutoff, candidates = history.scoped_history(self.store, scope)
        units = []
        corrected = 0
        for row in candidates[:max_turns]:
            operation = row["operation"]
            if self.store.memory_projection.superseded_turn(scope, operation):
                corrected += 1
                continue
            snapshot = self.store.context_for_turn(operation)
            include_reply = not snapshot or history.snapshot_live(self.store, *snapshot, recipient=recipient)
            turn = history.project(self.store, row, include_reply=include_reply)
            sources = history.experience_refs(self.store, row, include_reply=include_reply)
            turn["experience_refs"] = sources
            units.append(ContextUnit(turn, {"turn_id": row["turn_id"], "history_seq": row["seq"],
                                            "assistant_included": any(entry["role"]=="assistant" for entry in turn["entries"]),
                                            "experience_refs": sources}))
        return block("conversation", units, available=total, reason="no_eligible_turn"), cutoff, corrected

    def memory_block(self, request, policy, timestamp):
        # Adapters choose terms only. Subject, scope and purpose come from Policy.
        terms = tuple(term for term in self.query.terms(request.user_input)[:16]
                      if isinstance(term, str) and 1 < len(term) <= 24 and term.strip() == term)
        scope, permission, subject = request.scope, policy["permission_version"], policy["subject_actor_id"]
        memories = self.store.memory_projection.relevant(scope, permission, subject, terms, timestamp)
        units = []
        for row in memories:
            evidence = self.store.memory.evidence(scope[:2], memory=row["id"], version=row["version"], limit=9)
            reference = {"memory_id": row["id"], "version": row["version"], "subject_actor_id": subject,
                         "evidence": refs(evidence[:8]), "more_evidence": len(evidence)>8,
                         "valid_until": row["valid_until"]}
            units.append(ContextUnit({"memory_id": row["id"], "version": row["version"],
                                      "type": row["memory_type"], "content": row["content"]}, reference))
        return block("memory", units, reason="no_reliable_query" if not terms else "no_relevant_approved_item")

    def persona_block(self, scope, permission):
        persona = self.store.persona.projection(scope, permission)
        values = self.store.persona.values(scope[:2], permission, persona["version"])
        return block("persona", (
            ContextUnit(value, {"field_id": field, "version": persona["version"], "origin_version": values[field][1],
                                "evidence": refs(self.store.persona.version_refs(scope[:2], permission, {values[field][1]}))})
            for field, value in persona["fields"].items()
        )), persona["version"]

    def social_blocks(self, scope, subject):
        relationship = self.store.relationship.project(scope.character_id, subject)
        emotion = self.store.emotion.project(scope.character_id)
        rel_block = block("relationship", (
            ContextUnit(row["state"], {"dimension": dim, "candidate_id": row["candidate_id"], "version": row["version"],
                                      "subject_actor_id": subject, "scope_id": VISIBILITY,
                                      "valid_until": row["valid_until"], "evidence": refs(row["evidence_refs"])})
            for dim, row in relationship["state"].items()
        ))
        affect = ()
        if emotion["validity"] == "current" and emotion["state"] != "unknown":
            value = {key: emotion[key] for key in ("state", "precision", "version", "scope_id", "subject_actor_id",
                                                   "valid_until")}
            affect = (ContextUnit(value, {"candidate_id": emotion["candidate_id"], "version": emotion["version"],
                                          "policy": emotion["policy"], "subject_actor_id": emotion["subject_actor_id"],
                                          "precision": emotion["precision"],
                                          "valid_until": emotion["valid_until"], "evidence": refs(emotion["evidence_refs"])}),)
        return rel_block, block("emotion", affect, reason="emotion_"+emotion["validity"]), relationship["version"], emotion["version"]

    def build(self, request):
        timestamp = self.clock()
        scope, budget = request.scope, request.budget
        identity, policy = self.permission(scope, request.recipient)
        persona, persona_version = self.persona_block(scope, policy["permission_version"])
        relation, emotion, rel_version, emo_version = self.social_blocks(scope, policy["subject_actor_id"])
        conversation, cutoff, corrected = self.history_block(scope, request.recipient, budget.max_turns)
        optional = {
            item.name: item for item in (
                block("identity_profile", (ContextUnit(identity["description"], {"version": identity["profile_version"]}),)
                      if identity["description"] else ()),
                conversation, self.memory_block(request, policy, timestamp), persona, relation, emotion,
            )
        }
        selected = {name: [] for name in BLOCKS}
        header = {key: val for key, val in identity.items() if key != "description"}

        def render():
            turns = [unit.value for unit in reversed(selected["conversation"])]
            doc = {"version": history.VERSION, "policy": policy, "identity": dict(header), "turns": turns}
            if selected["identity_profile"]:
                doc["identity"]["description"] = selected["identity_profile"][0].value
            if selected["memory"]:
                doc["memory"] = [unit.value for unit in selected["memory"]]
            if selected["persona"]:
                doc["persona"] = {"version": persona_version, "fields": {
                    unit.reference["field_id"]: unit.value for unit in selected["persona"]
                }}
            social = {}
            if selected["relationship"]:
                social["relationship"] = {"version": rel_version, "subject_actor_id": policy["subject_actor_id"],
                                          "scope_id": VISIBILITY, "state": {
                    unit.reference["dimension"]: unit.value for unit in selected["relationship"]
                }}
            if selected["emotion"]:
                social["emotion"] = selected["emotion"][0].value
            if social:
                doc["social"] = social
            return doc

        def size(document):
            return len(history.encode(document)) + history.FRAME_OVERHEAD

        document = render()
        if size(document) > budget.maximum:
            raise Rejected("context_budget_exceeded")
        diagnostics = {}
        included = {
            "identity": [{"character_id": scope.character_id, "version": identity["profile_version"]}],
            "policy": [{"version": policy["policy_version"], "permission_version": policy["permission_version"]}],
        }
        for name in ("identity", "policy"):
            diagnostics[name] = {"estimated_size": len(history.encode(document[name])), "included": 1, "trimmed": 0,
                                 "included_reason": "required", "excluded_reasons": {}}
        omitted = []
        for name in budget.order:
            section = optional[name]
            initial = size(document)
            budget_trimmed = 0
            for unit in section.units:
                selected[name].append(unit)
                proposed = render()
                if size(proposed) <= budget.maximum:
                    document = proposed
                else:
                    selected[name].pop()
                    budget_trimmed += 1
                    if name == "conversation":
                        budget_trimmed = len(section.units) - len(selected[name])
                        break
            counts = {}
            if budget_trimmed:
                counts["byte_budget"] = budget_trimmed
            if name == "conversation":
                if corrected:
                    counts["memory_correction"] = corrected
                boundary = section.available - len(section.units) - corrected
                if boundary:
                    counts["turn_limit"] = boundary
            count = len(selected[name])
            if count:
                ordered = reversed(selected[name]) if name == "conversation" else selected[name]
                included[name] = [unit.reference for unit in ordered]
            else:
                omitted.append(name)
                if not counts:
                    counts[section.empty_reason] = 1
            diagnostics[name] = {"estimated_size": size(document)-initial, "included": count,
                                 "trimmed": section.available-count, "included_reason": "eligible" if count else None,
                                 "excluded_reasons": counts}

        expires = [ref["valid_until"] for group in included.values() for ref in group
                   if ref.get("valid_until") is not None]
        budget_record = asdict(budget) | {"estimator": history.ESTIMATOR_VERSION, "tokenizer": None,
                                         "frame_reserve": history.FRAME_OVERHEAD}
        semantic = {"document": document, "references": included, "budget": budget_record, "orchestrator": VERSION}
        context_hash = sha256(history.encode(semantic)).hexdigest()
        manifest = {
            **policy,
            "context_id": context_hash, "context_hash": context_hash, "orchestrator_version": VERSION,
            "generated_at": timestamp, "expires_at": min(expires, default=None),
            "identity_version": identity["profile_version"], "conversation_version": identity["conversation_version"],
            "persona_version": persona_version, "relationship_version": rel_version, "emotion_version": emo_version,
            "memory_versions": [{"memory_id": ref["memory_id"], "version": ref["version"]} for ref in included.get("memory", ())],
            "included_blocks": list(included), "included_refs": included, "omitted_blocks": omitted,
            "excluded_reasons": {name: row["excluded_reasons"] for name, row in diagnostics.items() if row["excluded_reasons"]},
            "budget_profile": budget_record, "estimated_size": size(document), "blocks": diagnostics,
            "history_as_of_seq": cutoff, "query_version": getattr(self.query, "version", "custom"),
            "memory_review_revision": self.store.memory_projection.revision(scope[:2]),
        }
        metadata = {"hash": context_hash, "cognitive_manifest": manifest,
                    "scope": {key: val for key, val in header.items() if key not in {"display_name", "language"}},
                    "token_budget": budget.maximum, "estimated_tokens": size(document),
                    "included_turns": len(document["turns"]), "omitted_turns": conversation.available-len(document["turns"])}
        return CognitiveContextSnapshot(document, manifest, metadata)

    def turn_memory(self, scope, operation, recipient):
        """Read the bridge-accepted session bound to this turn, without building another projection."""
        snapshot = self.store.context_for_turn(operation)
        if snapshot is None:
            return {"bound": False, "turn_mode": None, "items": []}
        if snapshot[0] != scope:
            raise Rejected("not_found")
        manifest = snapshot[1].get("cognitive_manifest")
        if manifest is None:
            return {"bound": True, "turn_mode": "ordinary", "items": []}

        checked = self.check(scope, manifest, recipient, include_history=False)
        blocked = any(i.block in ("policy", "identity", "conversation") and i.hard for i in checked.issues)
        allowed_purposes = manifest.get("authorized_purposes", ())
        blocked = blocked or not {"conversation", "local_cognitive_preview"}.issubset(allowed_purposes)
        refs = manifest["included_refs"].get("memory", ())
        items = []
        for ref in refs:
            memory, version = ref["memory_id"], ref["version"]
            entry = {"memory_id": memory, "version": version, "status": "unavailable"}
            items.append(entry)
            if blocked or ref["subject_actor_id"] != manifest["subject_actor_id"]:
                continue
            reasons = {i.reason for i in checked.issues if i.block == "memory" and i.source == ref}
            if reasons:
                if "memory_forgotten" in reasons:
                    entry["status"] = "forgotten"
                elif reasons <= {"memory_corrected", "memory_superseded"}:
                    entry["status"] = "updated"
                continue
            try:
                item = self.store.memory_projection.approved(scope[:2], manifest["permission_version"],
                                                             ref["subject_actor_id"], memory, version)
            except Rejected:
                # Expiration can cross the boundary between validation and reading.
                continue
            evidence = self.store.memory.evidence(scope[:2], memory=memory, version=version, limit=9)
            sources = []
            for source in evidence[:8]:
                source_scope = scope._replace(conversation_id=source["conversation_id"])
                number = self.store.conversations.get(source_scope)["number"]
                sources.append({"conversation": number, "message": source["history_seq"]})
            entry.update(status="current", content=item["content"], type=item["memory_type"],
                         sources=sources, more_sources=len(evidence)>8)
        return {"bound": True, "turn_mode": "cognitive_preview", "items": items,
                "excluded_reasons": manifest["excluded_reasons"].get("memory", {})}

    def check(self, scope, manifest, recipient=None, *, dispatch=False, include_history=True):
        """Return typed causes. A refresh affects dispatch, while revocation affects output."""
        if manifest.get("orchestrator_version") != VERSION:
            return ContextInvalidationResult((ContextIssue("policy", "orchestrator_version_unsupported", {}),))
        binding = {key: value for key, value in zip(Scope._fields, scope)}
        if (any(manifest.get(key) != value for key, value in binding.items())
                or manifest["scope_id"] != scope.conversation_id):
            return ContextInvalidationResult((ContextIssue("policy", "scope_changed", binding),))
        try:
            conversation = self.store.conversations.get(scope)
            identity = self.store.conversations.identity_projection(scope)
        except Rejected:
            return ContextInvalidationResult((ContextIssue("policy", "scope_unavailable", binding),))
        issues = []
        revision = identity["permission_version"]
        if conversation["character_state"] != "active":
            issues.append(ContextIssue("identity", "character_archived", binding))
        if conversation["state"] != "active" or conversation["version"] != manifest["conversation_version"]:
            issues.append(ContextIssue("conversation", "conversation_lifecycle_changed", binding))
        if revision != manifest["permission_version"]:
            issues.append(ContextIssue("policy", "permission_version_changed", {"permission_version": revision}))
        if (identity["actor_id"] != manifest["actor_id"]
                or self.store.identity.owner()["actor_id"] != manifest["subject_actor_id"]):
            issues.append(ContextIssue("policy", "actor_or_subject_changed", binding))
        if recipient is not None and asdict(recipient) != manifest["provider_recipient"]:
            issues.append(ContextIssue("policy", "provider_recipient_changed", manifest["provider_recipient"]))
        if issues:
            return ContextInvalidationResult(tuple(issues))

        selected, now = manifest["included_refs"], self.clock()
        for ref in selected.get("memory", ()):
            issues.extend(ContextIssue("memory", f"memory_{reason}", ref) for reason in
                          self.store.memory_projection.invalidations(scope[:2], revision, ref["subject_actor_id"],
                                                                    ref["memory_id"], ref["version"], now))
        fields = selected.get("persona", ())
        if fields:
            allowed = self.store.persona.values(scope[:2], revision, manifest["persona_version"])
            issues.extend(ContextIssue("persona", "persona_evidence_invalidated", ref) for ref in fields
                          if ref["field_id"] not in allowed or allowed[ref["field_id"]][1] != ref["origin_version"])
        for ref in selected.get("relationship", ()):
            candidate = self.store.relationship.candidate(scope[:2], ref["candidate_id"])
            if (candidate["subject_actor_id"], candidate["scope_id"], candidate["dimension"]) != (
                manifest["subject_actor_id"], VISIBILITY, ref["dimension"]
            ):
                issues.append(ContextIssue("relationship", "relationship_scope_changed", ref))
            if self.store.relationship.was_corrected(candidate):
                issues.append(ContextIssue("relationship", "relationship_corrected", ref))
            issues.extend(ContextIssue("relationship", f"relationship_{reason}", ref) for reason in
                          self.store.relationship.evidence_invalidations(candidate, revision, now))
        for ref in selected.get("emotion", ()):
            candidate = self.store.emotion.candidate(scope[:2], ref["candidate_id"])
            if ref["policy"] not in self.store.emotion.policies:
                issues.append(ContextIssue("emotion", "emotion_policy_unavailable", ref))
            issues.extend(ContextIssue("emotion", f"emotion_{reason}", ref) for reason in
                          self.store.emotion.invalidations(candidate, revision, now))
            if now >= ref["valid_until"]:
                issues.append(ContextIssue("emotion", "emotion_expired", ref, hard=False))

        if include_history:
            for ref in selected.get("conversation", ()):
                row = self.store.db.execute("""
                    SELECT operation FROM conversation_turns
                    WHERE (owner_id,character_id,conversation_id,id)=(?,?,?,?)
                """, (*scope, ref["turn_id"])).fetchone()
                if not row:
                    issues.append(ContextIssue("conversation", "conversation_source_unavailable", ref))
                    continue
                operation = row[0]
                if self.store.memory_projection.superseded_turn(scope, operation):
                    issues.append(ContextIssue("conversation", "conversation_source_corrected", ref))
                if self.store.db.execute("""
                    SELECT 1 FROM memory_suppressed_turns
                    WHERE (owner_id,character_id,operation)=(?,?,?)
                """, (*scope[:2], operation)).fetchone():
                    issues.append(ContextIssue("conversation", "conversation_source_forgotten", ref))
                # Verify any earlier assistant reply actually included. Source
                # messages remain in SQLite even when excluded from projection.
                if ref["assistant_included"]:
                    prior = self.store.context_for_turn(operation)
                    if prior:
                        original = prior[1].get("cognitive_manifest")
                        live = (self.check(prior[0], original, recipient, include_history=False).allows()
                                if original else history.snapshot_live(self.store, *prior, recipient=recipient))
                        if not live:
                            issues.append(ContextIssue("conversation", "conversation_reply_invalidated", ref))

        if dispatch:
            if self.store.memory_projection.revision(scope[:2]) != manifest["memory_review_revision"]:
                issues.append(ContextIssue("memory", "memory_review_revision_changed", {}, hard=False))
            if identity["profile_version"] != manifest["identity_version"]:
                issues.append(ContextIssue("identity", "identity_version_changed", binding, hard=False))
            if self.store.persona.current(scope[:2]) != manifest["persona_version"]:
                issues.append(ContextIssue("persona", "persona_version_changed", {"version": manifest["persona_version"]}, hard=False))
            relationship = self.store.relationship.project(scope.character_id, manifest["subject_actor_id"])
            if relationship["version"] != manifest["relationship_version"]:
                issues.append(ContextIssue("relationship", "relationship_version_changed",
                                           {"version": manifest["relationship_version"]}, hard=False))
            emotion = self.store.emotion.project(scope.character_id)
            expected = tuple((ref["candidate_id"], ref["precision"]) for ref in selected.get("emotion", ()))
            actual = (emotion.get("candidate_id"), emotion["precision"])
            if emotion["version"] != manifest["emotion_version"] or expected and expected != (actual,):
                issues.append(ContextIssue("emotion", "emotion_projection_changed", {"version": emotion["version"]}, hard=False))
        return ContextInvalidationResult(tuple(issues))

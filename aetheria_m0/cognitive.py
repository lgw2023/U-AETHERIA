"""Read-only, explicitly enabled composition for synthetic preview and approved live Memory."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import os
import re
from typing import Protocol
from urllib.parse import urlsplit

from . import history, progress_dialogue, progress_event, shared_scene, visit
from .adapters import DSH_MODEL, DSH_PROVIDER
from .identity import Rejected, Scope, now_ms
from .live import MEMORY_CATEGORY, PERSONA_CATEGORY, STYLE_CATEGORY, route_memory_enabled, route_persona_enabled, style_grant
from .memory import VISIBILITY, digest
from .social_signals import emotion_style
from .schema_v2 import NATURAL_CHAT
from .wording_review import disputed
from .memory_relevance import LocalKeywordQuery, RecallQuery, StructuredQuery, current_only

VERSION = 1
PREVIEW_STRATEGY = "cognitive_preview_v1"
LIVE_MEMORY_STRATEGY = "live_memory_v1"
BLOCKS = ("identity_profile", "conversation", "memory", "persona", "relationship", "emotion")
LIVE_PERSONA_STRATEGY = "live_persona_v1"
LIVE_STRATEGIES = (LIVE_MEMORY_STRATEGY, LIVE_PERSONA_STRATEGY)
LIVE_MEMORY_BLOCKS = ("identity_profile", "memory", "conversation")


@dataclass(frozen=True)
class ProviderRecipient:
    provider: str
    model: str
    port: int
    mode: str = "loopback"
    endpoint: str = ""
    grant: str = ""

    @classmethod
    def loopback(cls, port):
        return cls(DSH_PROVIDER, DSH_MODEL, port, "loopback", "", "")

    @classmethod
    def from_live(cls, live):
        if not live or not live.enabled:
            return cls("", "", 0, "disabled", "", "")
        public = live.public
        port = urlsplit(public["endpoint"]).port or 0
        return cls(public["provider"], public["model"], port, public["mode"], public["endpoint"], live.grant)

    def allowed(self, *, live_memory=False):
        if live_memory:
            return (self.provider == DSH_PROVIDER
                    and bool(re.fullmatch(r"[\w.-]{1,100}", self.model, re.ASCII))
                    and self.mode in ("live", "local_fixture")
                    and bool(self.endpoint)
                    and bool(re.fullmatch(r"[0-9a-f]{64}", self.grant)))
        return ((self.provider, self.model) == (DSH_PROVIDER, DSH_MODEL)
                and self.mode == "loopback" and not self.endpoint and not self.grant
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
class LiveMemoryBudgetProfile:
    name: str = "a9-live-memory-baseline"
    version: int = 1
    maximum: int = history.TOKEN_BUDGET
    max_turns: int = history.MAX_TURNS
    order: tuple[str, ...] = LIVE_MEMORY_BLOCKS

    def __post_init__(self):
        if (not 0 < self.maximum <= history.TOKEN_BUDGET or not 0 <= self.max_turns <= history.MAX_TURNS
                or len(self.order) != len(LIVE_MEMORY_BLOCKS) or set(self.order) != set(LIVE_MEMORY_BLOCKS)):
            raise ValueError("invalid_live_memory_budget_profile")


@dataclass(frozen=True)
class CognitiveContextRequest:
    scope: Scope
    user_input: str
    recipient: ProviderRecipient
    budget: ContextBudgetProfile = ContextBudgetProfile()


@dataclass(frozen=True)
class LiveMemoryContextRequest:
    scope: Scope
    user_input: str
    recipient: ProviderRecipient
    route: dict
    budget: LiveMemoryBudgetProfile = LiveMemoryBudgetProfile()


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
    # Scheduling metadata only. Neither the outbound text nor the new
    # history receipt should copy identifiers from a previous memory block.
    narrative_roots: frozenset[str] = frozenset()
    generated_at: int | None = None
    occasion_refs: tuple = ()


@dataclass(frozen=True)
class CognitiveContextSnapshot:
    document: dict
    manifest: dict
    metadata: dict
    # Never part of the outbound document, saved metadata or history hash.
    local_style: ContextUnit | None = None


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

    def memory_query(self, text):
        if isinstance(self.query, LocalKeywordQuery):
            return self.query.plan(text)
        return RecallQuery.literal(self.query.terms(text))

    def memory_block(self, request, policy, timestamp):
        # Adapters choose terms only. Subject, scope and purpose come from Policy.
        terms = self.memory_query(request.user_input)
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
        if current_only(request.user_input):
            optional = {name: block(name, (), reason="current_input_only") for name in BLOCKS}
            conversation = optional["conversation"]
            cutoff = corrected = 0
            persona_version = self.store.persona.current(scope[:2])
            rel_version = emo_version = None
        else:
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
            **self.store.conversations.context_stamp(scope),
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
        metadata = {"context_generation": manifest["context_generation"], "hash": context_hash, "cognitive_manifest": manifest,
                    "scope": {key: val for key, val in header.items() if key not in {"display_name", "language"}},
                    "token_budget": budget.maximum, "estimated_tokens": size(document),
                    "included_turns": len(document["turns"]), "omitted_turns": conversation.available-len(document["turns"])}
        return CognitiveContextSnapshot(document, manifest, metadata)

    def live_permission(self, scope, recipient, route):
        if (not recipient.allowed(live_memory=True) or not (route_memory_enabled(route) or route_persona_enabled(route))
                or any(route.get(k) != getattr(recipient, k) for k in ("provider", "model", "mode", "endpoint", "grant"))):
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
            "route_grant": recipient.grant,
            "authorized_purposes": ["conversation", *(c for c in route["data_categories"]
                                                     if c in (MEMORY_CATEGORY, PERSONA_CATEGORY))],
            "tool_authorization": "none",
            "consent": "explicit_route_grant", "policy_version": 1,
        }
        return identity, policy

    def live_conversation_block(self, scope, recipient, route_snapshot, max_turns):
        total, cutoff, candidates = history.scoped_history(self.store, scope)
        units = []
        skipped = {"non_completed": 0, "grant_mismatch": 0, "memory_correction": 0}
        reply_stripped = 0
        for row in candidates:
            operation = row["operation"]
            if row["state"] not in ("completed", "failed"):
                skipped["non_completed"] += 1
                continue
            if self.store.live_route(operation) != route_snapshot:
                skipped["grant_mismatch"] += 1
                continue
            if self.store.memory_projection.superseded_turn(scope, operation):
                skipped["memory_correction"] += 1
                continue
            if len(units) >= max_turns:
                continue
            # A failed turn contributes only its admitted input, never the
            # aborted reply's memory links, tools or scheduling metadata.
            failed = row["state"] == "failed"
            snapshot = None if failed else self.store.context_for_turn(operation)
            include_reply = not failed and (not snapshot or history.snapshot_live(self.store, *snapshot, recipient=recipient))
            if not failed and not include_reply:
                reply_stripped += 1
            projected = history.project(self.store, row, include_reply=include_reply)
            entries = [e for e in projected["entries"] if e["role"] in ("user", "assistant")]
            sources = history.experience_refs(self.store, row, include_reply=include_reply, user_only=failed)
            manifest = snapshot[1].get("cognitive_manifest", {}) if snapshot else {}
            prior = manifest.get("included_refs", {}).get("memory", ())
            # A disambiguation exchange must not bring back the competing
            # answers that were omitted on the ambiguous turn itself.
            excluded = manifest.get("excluded_reasons", {}).get("conversation", {})
            boundary = excluded.get("unclear_reference") or excluded.get("independent_occasion")
            units.append(ContextUnit(
                {"entries": entries},
                {"turn_id": row["turn_id"], "history_seq": row["seq"],
                 "assistant_included": any(e["role"] == "assistant" for e in entries),
                 "experience_refs": sources},
                frozenset(r["progress_root"] for r in prior if r.get("progress_field") == "narrative"
                          and r.get("progress_root")), manifest.get("generated_at"),
                tuple(prior) if include_reply and all(r.get("progress_field") == "occasion" for r in prior) else (),
            ))
            if boundary:
                break
        return block("conversation", units, available=total, reason="no_eligible_turn"), cutoff, skipped, reply_stripped

    def recall_binding(self, scope):
        callback = getattr(self, "assisted_binding", None)
        if callback:
            try:
                return callback(scope, recall=True, ready=False)[0]
            except Rejected:
                pass
        return None

    def prior_occasion(self, scope, original, timestamp):
        """Follow a single, already revalidated history link, never the last matching topic."""
        seen = original["included_refs"].get("conversation", ())
        if (not original["excluded_reasons"].get("memory", {}).get("occasion_context")
                or len(seen) != 1 or not seen[0]["assistant_included"]):
            return ()
        row = self.store.db.execute("""
            SELECT operation FROM conversation_turns
            WHERE (owner_id,character_id,conversation_id,id)=(?,?,?,?)
        """, (*scope, seen[0]["turn_id"])).fetchone()
        previous = self.store.context_for_turn(row["operation"]) if row else None
        if (not previous or previous[0] != scope
                or not history.context_generation_live(self.store, scope, previous[1])):
            return ()
        manifest = previous[1].get("cognitive_manifest")
        if not manifest or not 0 <= timestamp - manifest["generated_at"] <= progress_dialogue.FOCUS_MS:
            return ()
        return manifest["included_refs"].get("memory", ())

    def followup_query(self, request, conversation, terms, timestamp):
        text = request.user_input.strip()
        if not conversation or not conversation.units or not isinstance(self.query, LocalKeywordQuery):
            return terms
        resume = progress_dialogue.RESUME.fullmatch(text)
        if not (resume or progress_dialogue.REPORT_QUESTION.fullmatch(text)
                or progress_dialogue.ACTIVITY.fullmatch(text) or progress_dialogue.CLARIFY.fullmatch(text)
                or progress_event.ITEM_DETAIL.fullmatch(text) or progress_dialogue.WHEN.fullmatch(text)
                or progress_dialogue.SWITCH.fullmatch(text)
                or shared_scene.CLARIFY.fullmatch(text) or shared_scene.FOLLOW.fullmatch(text)
                or shared_scene.FEELING.fullmatch(text) or terms.progress):
            return terms
        unit = conversation.units[0]
        scope = request.scope
        row = self.store.db.execute("""
            SELECT q.operation,h.seq FROM conversation_turns q JOIN conversation_history h USING(operation)
            JOIN turns t USING(operation)
            WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND h.kind='user'
            ORDER BY h.seq DESC LIMIT 1
        """, tuple(scope)).fetchone()
        if not row or row["seq"] != unit.reference["history_seq"]:
            return terms
        prior = self.store.context_for_turn(row["operation"])
        if not prior or prior[0] != scope:
            return terms
        original = prior[1].get("cognitive_manifest", {})
        if (not original or not 0 <= timestamp - original["generated_at"] <= progress_dialogue.FOCUS_MS
                or not history.context_generation_live(self.store, scope, prior[1])):
            return terms
        if not unit.reference["assistant_included"]:
            # Losing the focus must not silently redirect a follow-up to the
            # last surviving unrelated item of the same kind.
            if terms.progress and any(r.get("progress_root") for r in original["included_refs"].get("memory", ())):
                return RecallQuery((), (), ())
            return terms
        previous = unit.value["entries"][0]
        if previous["role"] != "user" or current_only(previous["text"]):
            return terms
        refs = original["included_refs"].get("memory", ())
        if terms.progress and terms.progress.phase in ("kept_detail", "kept_follow") and not refs:
            found = progress_dialogue.found_followup(previous["text"], terms.progress)
            if found:
                return RecallQuery((), (), (), progress=found)
        if terms.progress and terms.progress.phase == "kept_detail":
            return terms
        plan = self.memory_query(previous["text"])
        if (not refs and terms.progress and terms.progress.field == "occasion"
                and not terms.progress.cue):
            refs = self.prior_occasion(scope, original, timestamp)
            # An opening question may itself name an edition. It authorizes
            # neither a library search nor reuse of the assistant's answer.
            if (not refs and terms.progress.phase in ("purpose", "absence", "feeling")
                    and plan.progress and plan.progress.field == "occasion"
                    and plan.progress.season and progress_event.specific_event(plan.progress.cue)
                    and original["excluded_reasons"].get("memory", {}).get("no_relevant_approved_item")
                    and not original["included_refs"].get("conversation")
                    and not original["blocks"]["conversation"]["trimmed"]):
                return RecallQuery((), (), (), progress=progress_event.Query("occasion", phase="question_only"))
        if (terms.progress and terms.progress.field == "occasion" and not terms.progress.cue
                and (progress_event.RETURN.match(text) or progress_event.RESUME_PAIR.match(text)
                     or terms.progress.phase in ("purpose", "absence"))
                and not refs and len(conversation.units) > 1
                and progress_dialogue.interlude(previous["text"])):
            # Every intervening turn must have actually carried the
            # anchor. Do not search past another topic, a gap or a reset.
            seen = original["included_refs"].get("conversation", ())
            for older in conversation.units[1:]:
                if (not seen or seen[-1]["turn_id"] != older.reference["turn_id"]
                        or not seen[-1]["assistant_included"] or not older.reference["assistant_included"]
                        or older.generated_at is None
                        or not 0 <= timestamp - older.generated_at <= progress_dialogue.FOCUS_MS):
                    break
                if older.occasion_refs:
                    refs = older.occasion_refs
                    break
                entry = older.value["entries"][0]
                if entry["role"] != "user" or not progress_dialogue.interlude(entry["text"]):
                    break
                # Require the same suffix of actually admitted turns at
                # each hop. Never jump across a withheld or trimmed anchor.
                prior = self.store.db.execute("""
                    SELECT operation FROM conversation_turns
                    WHERE (owner_id,character_id,conversation_id,id)=(?,?,?,?)
                """, (*scope, older.reference["turn_id"])).fetchone()
                snapshot = self.store.context_for_turn(prior["operation"]) if prior else None
                if (not snapshot or snapshot[0] != scope or not
                        history.context_generation_live(self.store, scope, snapshot[1])):
                    break
                included = snapshot[1].get("cognitive_manifest", {}).get("included_refs", {})
                chain = included.get("conversation", ())
                seen = seen[:-1]
                if (included.get("memory") or not seen or len(chain) < len(seen)
                        or chain[-len(seen):] != seen):
                    break
        if resume and not refs and progress_event.valid_cue(resume[1]):
            # The user may ask whether we understood before supplying the cue.
            # Only follow a question back to the utterance it actually saw.
            origin = previous["text"]
            if progress_dialogue.REFERENCE_QUESTION.fullmatch(origin) and len(conversation.units) > 1:
                older = conversation.units[1]
                seen = original["included_refs"].get("conversation", ())
                if (older.generated_at is not None
                        and 0 <= timestamp - older.generated_at <= progress_dialogue.FOCUS_MS
                        and seen and seen[-1]["turn_id"] == older.reference["turn_id"]
                        and older.reference["assistant_included"]):
                    origin = older.value["entries"][0]["text"]
            if progress_dialogue.OMITTED_CHOICE.fullmatch(origin):
                query = progress_event.Query("narrative", phase="resume_choice", cue=resume[1])
                return RecallQuery((), (), (), progress=query)
        if len(refs) == 1 and refs[0].get("progress_field") == "narrative" and refs[0].get("progress_root"):
            root = refs[0]["progress_root"]
            if progress_dialogue.REPORT_QUESTION.fullmatch(text):
                query = progress_event.Query("narrative", phase="report", root=root, anchor=refs[0]["memory_id"])
                return RecallQuery((), (), (), progress=query)
            if (progress_dialogue.ACTIVITY.fullmatch(text) and plan.progress
                    and plan.progress.phase == "share_choice" and "想去" in previous["text"]):
                query = progress_event.Query("narrative", phase="activity", root=root)
                return RecallQuery((), (), (), progress=query)
        # A bare episode cue may also parse as a title. Leave title recall
        # intact unless it failed and the owner now identifies an occurrence.
        if plan.event and not refs and shared_scene.CLARIFY.fullmatch(text):
            plan = LocalKeywordQuery().plan(previous["text"], clarified_scene=True)
        query = progress_dialogue.contextual(text, terms.progress, plan.progress, refs)
        return RecallQuery((), (), (), progress=query) if query else terms

    def live_memory_block(self, request, policy, timestamp, conversation=None, *, plan=None, terms=None):
        if terms is None:
            if plan is None:
                plan = self.memory_query(request.user_input)
            terms = self.followup_query(request, conversation, plan, timestamp)
        if terms.progress and terms.progress.phase == "question_only":
            return block("memory", (), reason="occasion_question_only")
        if (terms.progress and terms.progress.field == "occasion" and not terms.progress.cue
                and not terms.progress.focus and conversation and conversation.units):
            # An unanswered question can also change the subject. With
            # history, never resolve an ellipsis by library uniqueness.
            return block("memory", (), reason="unspecified_occasion")
        scope, permission, subject = request.scope, policy["permission_version"], policy["subject_actor_id"]
        binding = self.recall_binding(scope)
        recipient = digest(asdict(request.recipient))
        dependencies = []
        memories = self.store.memory_projection.relevant(scope, permission, subject, terms, timestamp,
                                                        recipient=recipient, recall_binding=binding,
                                                        dependencies=dependencies)
        if not memories and terms.progress and terms.progress.field == "scene" and terms.progress.root:
            return block("memory", (), reason="missing_scene")
        # Keep one authorized conversation turn to identify the event when
        # only the requested detail is unknown. Never do this for a switch.
        if (not memories and terms.progress and terms.progress.focus and plan.progress
                and plan.progress.phase in ("purpose", "absence", "feeling")
                and not plan.progress.cue and not plan.progress.season
                and conversation and conversation.units and conversation.units[0].occasion_refs
                and all(r.get("named_occasion") for r in conversation.units[0].occasion_refs)):
            return block("memory", (), reason="occasion_context")
        units = []
        for row in memories:
            evidence = self.store.memory.evidence(scope[:2], memory=row["id"], version=row["version"], limit=9)
            reference = {
                "memory_id": row["id"], "version": row["version"], "type": row["memory_type"],
                "content_sha256": sha256(row["content"].encode("utf-8")).hexdigest(),
                "subject_actor_id": subject, "evidence": refs(evidence[:8]),
                "more_evidence": len(evidence) > 8, "valid_until": row["valid_until"],
            }
            if row["topic"].startswith(progress_event.TOPIC + "."):
                reference["progress"] = True
            for source in dependencies or [row]:
                if not self.store.memory.assisted_version(source["id"], source["version"]):
                    if dependencies:
                        return block("memory", ())
                    continue
                consent = self.store.db.execute("""SELECT receipt FROM eligible_assisted_recall WHERE memory_id=? AND version=?
                    AND enabled=1 AND binding_hash=? AND recipient=?""",
                    (source["id"], source["version"], binding, recipient)).fetchone()
                if not consent:
                    return block("memory", ())
                if source["id"] == row["id"]:
                    reference["recall_receipt"] = consent[0]
                else:
                    reference.setdefault("progress_sources", []).append({
                        "memory_id": source["id"], "version": source["version"], "recall_receipt": consent[0],
                    })
            if terms.progress and terms.progress.field == "occasion":
                reference["progress_field"] = "occasion"
                event = progress_event.OCCASION_PREFIX.match(row["content"])
                if event and progress_event.specific_event(event["event"]):
                    reference["named_occasion"] = True
                # After a clarification the next turn sees only "that spring".
                # Keep the resolved question type local to the audited receipt.
                if plan.progress and plan.progress.phase == "edition":
                    reference["occasion_phase"] = terms.progress.phase
                    reference["occasion_anchor"] = terms.progress.anchor
            elif dependencies:
                reference["progress_root"] = row["id"] if terms.progress.field == "scene" else dependencies[0]["id"]
                reference["progress_field"] = terms.progress.field
            # Local dependencies stay in the manifest, outside the approved quotes.
            units.append(ContextUnit({"type": row["memory_type"], "content": row["content"]}, reference))
        return block("memory", units, reason="no_reliable_query" if not terms else "no_relevant_approved_item")

    def local_emotion_style(self, scope):
        if os.getenv("AETHERIA_EMOTION_PROJECTION") != "1":
            return None
        if scope.owner_id != self.store.identity.owner_id or not self.store.conversations.active(scope):
            return None
        permission = self.store.identity.get(scope.character_id)["permission_version"]
        use = self.store.social_companion.settings(scope[:2], permission)["expression"]
        if not use["enabled"]:
            return None
        row = self.store.emotion.project(scope.character_id, read_only=True)
        if row["validity"] != "current" or row["permission_version"] != permission:
            return None
        style = emotion_style(row["state"], row["precision"])
        if not style:
            return None
        ref = {k: row[k] for k in ("candidate_id", "version", "permission_version", "valid_until",
                                   "subject_actor_id", "scope_id", "precision", "policy")}
        ref.update(evidence=refs(row["evidence_refs"]), style_sha256=digest({k: style[k] for k in ("state", "intensity")}))
        return ContextUnit({"CURRENT_EMOTION_STYLE": style}, dict(ref, use_version=use["version"]))

    def build_live_memory(self, request: LiveMemoryContextRequest, *, schema_query=None, prepared=None):
        """Compose the independently authorized live blocks and same-grant conversation."""
        timestamp = self.clock()
        scope, budget = request.scope, request.budget
        identity, policy = self.live_permission(scope, request.recipient, request.route)
        restricted = current_only(request.user_input)
        if restricted:
            conversation = block("conversation", (), reason="current_input_only")
            cutoff, skipped, reply_stripped = 0, {}, 0
        else:
            conversation, cutoff, skipped, reply_stripped = self.live_conversation_block(
                scope, request.recipient, request.route, budget.max_turns,
            )
        # A filtered exchange is not permission to reinterpret an older
        # reply as the last one. Only compare metadata, never read the gap.
        if (schema_query is None and conversation.units and disputed(request.user_input)
                and conversation.units[0].reference["history_seq"] != history.last_user_seq(self.store, scope)):
            conversation = block("conversation", (), available=conversation.available, reason="no_eligible_turn")
        persona_on = route_persona_enabled(request.route)
        strategy = LIVE_PERSONA_STRATEGY if persona_on else LIVE_MEMORY_STRATEGY
        optional = {
            "identity_profile": block("identity_profile", (
                ContextUnit(identity["description"], {"version": identity["profile_version"]}),
            ) if identity["description"] and not restricted else ()),
            "conversation": conversation,
        }
        local_visit = None
        structured = None
        if route_memory_enabled(request.route) and schema_query is not None:
            structured = StructuredQuery(schema_query, restricted=restricted)
            natural = request.route.get("reply_schema") == NATURAL_CHAT
            if natural or restricted:
                reason = "current_input_only" if restricted else "no_relevant_approved_item"
                optional["memory"] = block("memory", (), reason=reason)
            else:
                optional["memory"] = self.live_memory_block(request, policy, timestamp, terms=structured)
            if prepared is not None and not restricted:
                import sqlite3
                try:
                    projected = prepared.project(self.store, request, schema_query, timestamp)
                except (Rejected, sqlite3.Error, ValueError, KeyError):
                    projected = []
                if not natural and projected and optional["memory"].units:
                    optional["memory"] = block("memory", (), reason="unclear_reference")
                elif projected:
                    optional["memory"] = block("memory", [ContextUnit(*pair) for pair in projected])
        elif route_memory_enabled(request.route):
            plan = self.memory_query(request.user_input) if not restricted else None
            oral = plan and progress_dialogue.adjacent_account(plan.progress, conversation.units, timestamp)
            local_visit = visit.recent(self.store.db, scope, plan.progress, conversation.units, timestamp) if plan else None
            if restricted or oral or local_visit is not None:
                reason = "current_input_only" if restricted else "recent_owner_account"
                optional["memory"] = block("memory", (), reason=reason)
            else:
                optional["memory"] = self.live_memory_block(request, policy, timestamp, conversation, plan=plan)
            # History is newest first. Do not let a prior arrangement supply
            # the activity name for this one, or skip across it to older turns.
            roots = {u.reference["progress_root"] for u in optional["memory"].units
                     if u.reference.get("progress_field") == "narrative"}
            item_detail = (progress_event.ITEM_DETAIL.fullmatch(request.user_input.strip())
                           and any(u.reference.get("progress_field") == "occasion" for u in optional["memory"].units))
            sharing = plan and plan.progress and plan.progress.phase == "kept_detail"
            scene_switch = shared_scene.FOLLOW.fullmatch(request.user_input.strip()) and (
                optional["memory"].empty_reason == "missing_scene"
                or any(u.reference.get("progress_field") == "scene" for u in optional["memory"].units))
            visit_question = plan and plan.progress and plan.progress.field == "visit" and plan.progress.phase != "share"
            if visit_question or scene_switch or local_visit is not None:
                # The preceding occasion is an audited dependency, not an
                # answer about this period, even when this period is missing.
                limit, reason = 0, "independent_occasion"
            elif item_detail or (plan and plan.progress and plan.progress.field == "occasion" and not sharing):
                # Never let a previous answer fill a missing fact on an
                # occasion switch, even when the lookup returned nothing.
                # A short clarification needs the user's actual question.
                # A switch with a prior quote must not resend that answer.
                clarification = item_detail or (plan.progress.phase == "edition" and optional["memory"].units
                                 and not optional["memory"].units[0].reference.get("progress_sources"))
                same_event = optional["memory"].empty_reason == "occasion_context"
                question_only = optional["memory"].empty_reason == "occasion_question_only"
                limit = 1 if oral or clarification or same_event or question_only else 0
                reason = "independent_occasion" if len(conversation.units) > limit else None
            else:
                limit, reason = progress_dialogue.history_limit(request.user_input, conversation.units, roots, timestamp)
            # Unmatched details remain ordinary conversation. A match needs
            # only the owner's words, never the assistant's previous guess.
            if (local_visit or optional["memory"].empty_reason == "occasion_question_only"
                    or (sharing and optional["memory"].units)):
                owner_turns = local_visit or conversation.units[:1]
                count = len(owner_turns)
                if (local_visit or sharing) and len(conversation.units) > count:
                    # Leave the sighting reachable for the next owner-only
                    # question after a named continuation.
                    reason = "visit_aside" if local_visit and plan.progress.phase == "resume" else "independent_occasion"
                    skipped[reason] = len(conversation.units) - count
                users = []
                for prior in owner_turns:
                    source = self.store.db.execute("""
                        SELECT source_event_id FROM experience_sources
                        WHERE history_seq=? AND owner_id=? AND character_id=? AND conversation_id=?
                    """, (prior.reference["history_seq"], *scope)).fetchone()
                    users.append(ContextUnit({"entries": prior.value["entries"][:1]}, {
                        **prior.reference, "assistant_included": False,
                        "experience_refs": [source[0]] if source else [],
                    }))
                optional["conversation"] = block("conversation", users, available=conversation.available)
            elif reason:
                skipped[reason] = len(conversation.units) - limit
                optional["conversation"] = block("conversation", conversation.units[:limit],
                                                 available=conversation.available)
        order = budget.order
        persona_version = None
        if persona_on:
            persona_version = self.store.persona.current(scope[:2])
            excluded_fields = {}
            fields = {} if restricted else self.store.persona.live_fields(
                scope, policy["permission_version"], persona_version, excluded=excluded_fields, recipient=request.recipient,
            )
            optional["persona"] = block("persona", (
                ContextUnit(payload, {**ref, "content_sha256": sha256(history.encode(payload)).hexdigest()})
                for payload, ref in fields.values()
            ), reason="no_eligible_field")
            order = tuple(name for name in ("identity_profile", "persona", "memory", "conversation") if name in optional)
        # Last priority. A trimmed style leaves the old budget and hash untouched.
        style = None if restricted else self.local_emotion_style(scope)
        public = {k: v for k, v in request.route.items() if k != "grant"}
        if (style and schema_query is not None and style_grant(public, request.recipient.grant)
                and timestamp < style.reference["valid_until"]):
            tone = style.value["CURRENT_EMOTION_STYLE"]
            minimal = {k: tone[k] for k in ("state", "intensity")}
            optional["emotion"] = block("emotion", (ContextUnit({"CURRENT_EMOTION_STYLE": minimal}, style.reference),))
            order = (*order, "emotion")
        selected = {name: [] for name in order}
        base_identity = {"display_name": identity["display_name"], "description": "", "language": identity["language"]}

        def render():
            ident = dict(base_identity)
            if selected["identity_profile"]:
                ident["description"] = selected["identity_profile"][0].value
            doc = {
                "version": history.VERSION,
                "identity": ident,
                "turns": [unit.value for unit in reversed(selected["conversation"])],
            }
            for name in ("persona", "memory"):
                if selected.get(name):
                    doc[name] = [unit.value for unit in selected[name]]
            if selected.get("emotion"):
                doc.update(selected["emotion"][0].value)
            return doc

        def size(document):
            return len(history.encode(document)) + history.FRAME_OVERHEAD

        document = render()
        if size(document) > budget.maximum:
            raise Rejected("context_budget_exceeded")
        diagnostics = {}
        included = {
            "identity": [{"character_id": scope.character_id, "version": identity["profile_version"]}],
            "policy": [{"version": policy["policy_version"], "permission_version": policy["permission_version"],
                        "route_grant": policy["route_grant"]}],
        }
        diagnostics["identity"] = {"estimated_size": len(history.encode(document["identity"])), "included": 1,
                                   "trimmed": 0, "included_reason": "required", "excluded_reasons": {}}
        diagnostics["policy"] = {"estimated_size": 0, "included": 1, "trimmed": 0,
                                 "included_reason": "local_gate", "excluded_reasons": {}}
        omitted = []
        for name in order:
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
            if budget_trimmed and (
                    (name == "memory" and any(u.reference.get("progress") for u in section.units))
                    or (name == "conversation" and local_visit)):
                # Do not send a partial account when a required turn did not fit.
                selected[name].clear()
                document = render()
                budget_trimmed = len(section.units)
            counts = {}
            if budget_trimmed:
                counts["byte_budget"] = budget_trimmed
            if name == "conversation":
                for reason_key, reason_count in skipped.items():
                    if reason_count:
                        counts[reason_key] = reason_count
                boundary = section.available - len(section.units) - sum(skipped.values())
                if boundary > 0:
                    counts["turn_limit"] = boundary
                if reply_stripped:
                    counts["assistant_reply_invalidated"] = reply_stripped
            count = len(selected[name])
            if count:
                ordered = list(reversed(selected[name])) if name == "conversation" else list(selected[name])
                included[name] = (
                    [{"slot": idx, **unit.reference} for idx, unit in enumerate(ordered)]
                    if name in ("persona", "memory", "conversation") else [unit.reference for unit in ordered]
                )
            else:
                omitted.append(name)
                if not counts:
                    counts[section.empty_reason] = 1
            diagnostics[name] = {"estimated_size": size(document) - initial, "included": count,
                                 "trimmed": section.available - count, "included_reason": "eligible" if count else None,
                                 "excluded_reasons": counts}

        expires = [ref["valid_until"] for group in included.values() for ref in group
                   if ref.get("valid_until") is not None]
        budget_record = asdict(budget) | {"estimator": history.ESTIMATOR_VERSION, "tokenizer": None,
                                         "frame_reserve": history.FRAME_OVERHEAD}
        if "emotion" in included:
            policy["authorized_purposes"].append(STYLE_CATEGORY)
            budget_record.update(order=order)
        elif "emotion" in optional:
            order = order[:-1]
        if persona_on:
            budget_record.update(name="a12-live-persona-baseline", order=order)
        semantic = {"strategy": strategy, "document": document, "references": included,
                    "policy": policy, "budget": budget_record, "orchestrator": VERSION}
        if persona_on:
            semantic["persona_version"] = persona_version
        context_hash = sha256(history.encode(semantic)).hexdigest()
        outbound_mapping = {
            "identity": "identity.{display_name,description,language}",
            "memory": [
                {"outbound_path": f"memory[{ref['slot']}]", "memory_id": ref["memory_id"],
                 "version": ref["version"], "content_sha256": ref["content_sha256"]}
                for ref in included.get("memory", ())
            ],
            "conversation": [
                {"outbound_path": f"turns[{ref['slot']}]", "turn_id": ref["turn_id"],
                 "history_seq": ref["history_seq"], "assistant_included": ref["assistant_included"]}
                for ref in included.get("conversation", ())
            ],
        }
        if persona_on:
            outbound_mapping["persona"] = [
                {"outbound_path": f"persona[{ref['slot']}]", "field_id": ref["field_id"],
                 "content_sha256": ref["content_sha256"]} for ref in included.get("persona", ())
            ]
        manifest = {
            **policy,
            **self.store.conversations.context_stamp(scope),
            "composition_strategy": strategy,
            "context_id": context_hash, "context_hash": context_hash, "orchestrator_version": VERSION,
            "generated_at": timestamp, "expires_at": min(expires, default=None),
            "identity_version": identity["profile_version"], "conversation_version": identity["conversation_version"],
            "memory_versions": [{"memory_id": ref["memory_id"], "version": ref["version"]}
                                for ref in included.get("memory", ())],
            "included_blocks": list(included), "included_refs": included, "omitted_blocks": omitted,
            "outbound_mapping": outbound_mapping,
            "excluded_reasons": {name: row["excluded_reasons"] for name, row in diagnostics.items()
                                 if row["excluded_reasons"]},
            "budget_profile": budget_record, "estimated_size": size(document), "blocks": diagnostics,
            "history_as_of_seq": cutoff, "query_version": getattr(self.query, "version", "custom"),
            "memory_review_revision": self.store.memory_projection.revision(scope[:2]),
        }
        if structured is not None:
            if natural and prepared is not None:
                structured.scored = prepared.index.count
                structured.matched = len(prepared.ranking.hybrid)
            manifest["query_version"] = structured.version
            manifest["recall_counts"] = dict(phrases=len(structured.phrases), topic=bool(structured.topic),
                                              scored=structured.scored,
                                              matched=structured.matched, ranked=len(optional["memory"].units),
                                              admitted=len(manifest["memory_versions"]))
        if persona_on:
            manifest["persona_version"] = persona_version
            manifest["excluded_persona_fields"] = excluded_fields
            manifest["trimmed_persona_fields"] = [unit.reference["field_id"] for unit in optional["persona"].units
                                                 if unit not in selected["persona"]]
        scope_meta = {key: val for key, val in identity.items() if key not in {"display_name", "description", "language"}}
        metadata = {"context_generation": manifest["context_generation"], "hash": context_hash, "cognitive_manifest": manifest, "scope": scope_meta,
                    "token_budget": budget.maximum, "estimated_tokens": size(document),
                    "included_turns": len(document["turns"]),
                    "omitted_turns": conversation.available - len(document["turns"])}
        if "emotion" in included:
            manifest["emotion_version"] = style.reference["version"]
            manifest["style_route"] = public
            outbound_mapping["emotion"] = {"outbound_path": "CURRENT_EMOTION_STYLE",
                                            "content_sha256": style.reference["style_sha256"]}
        return CognitiveContextSnapshot(document, manifest, metadata, style)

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

        strategy = manifest.get("composition_strategy", PREVIEW_STRATEGY)
        live_mode = strategy in LIVE_STRATEGIES
        checked = self.check(scope, manifest, recipient, include_history=False)
        blocked = any(i.block in ("policy", "identity", "conversation") and i.hard for i in checked.issues)
        allowed_purposes = manifest.get("authorized_purposes", ())
        required = {"conversation", "approved_character_memory"} if live_mode else {"conversation", "local_cognitive_preview"}
        blocked = blocked or not required.issubset(allowed_purposes)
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
        return {"bound": True, "turn_mode": "live_memory" if live_mode else "cognitive_preview", "items": items,
                "excluded_reasons": manifest["excluded_reasons"].get("memory", {})}

    def turn_persona(self, scope, operation, recipient):
        snapshot = self.store.context_for_turn(operation)
        if snapshot and snapshot[0] != scope:
            raise Rejected("not_found")
        manifest = snapshot[1].get("cognitive_manifest", {}) if snapshot else {}
        result = {"bound": bool(snapshot), "items": []}
        if manifest.get("composition_strategy") != LIVE_PERSONA_STRATEGY:
            return result
        issues = self.check(scope, manifest, recipient, include_history=False).issues
        blocked = any(i.hard and i.block in ("policy", "identity", "conversation") for i in issues)
        version = manifest["persona_version"]
        result.update(version=version, excluded=manifest["excluded_reasons"].get("persona", {}),
                      trimmed=manifest["trimmed_persona_fields"], ineligible=manifest.get("excluded_persona_fields", {}))
        expires = []
        refs = manifest["included_refs"].get("persona", ())
        fields = {} if blocked else self.store.persona.live_fields(
            scope, manifest["permission_version"], version, fields={r["field_id"] for r in refs}, recipient=recipient)
        for ref in refs:
            field = ref["field_id"]
            item = {"field": field, "status": "unavailable" if blocked else "invalid"}
            if field in fields and not any(i.block == "persona" and i.source == ref for i in issues):
                item.update(fields[field][0], origin=ref["origin"], status="current")
                if ref["evidence"]:
                    item["sources"] = [dict(row) for row in self.store.db.execute("""
                        SELECT c.rowid AS conversation,x.history_seq AS message
                        FROM experience_sources x JOIN conversations c ON c.id=x.conversation_id
                        WHERE (x.owner_id,x.character_id)=(?,?)
                          AND x.source_event_id IN (SELECT value FROM json_each(?))
                        ORDER BY c.rowid,x.history_seq
                    """, (*scope[:2], history.encode([r["source_event_id"] for r in ref["evidence"]]).decode()))]
                if ref["valid_until"] is not None:
                    expires.append(ref["valid_until"])
            result["items"].append(item)
        result["expires_at"] = min(expires, default=None)
        return result

    def check(self, scope, manifest, recipient=None, *, dispatch=False, include_history=True):
        """Return typed causes. A refresh affects dispatch, while revocation affects output."""
        try:
            return self._check(scope, manifest, recipient, dispatch, include_history)
        except (Rejected, KeyError, TypeError, ValueError, AttributeError, OverflowError):
            return ContextInvalidationResult((ContextIssue("policy", "invalid_context_reference", {}),))

    def _check(self, scope, manifest, recipient, dispatch, include_history):
        if manifest.get("orchestrator_version") != VERSION:
            return ContextInvalidationResult((ContextIssue("policy", "orchestrator_version_unsupported", {}),))
        strategy = manifest.get("composition_strategy", PREVIEW_STRATEGY)
        if strategy not in (PREVIEW_STRATEGY, *LIVE_STRATEGIES):
            return ContextInvalidationResult((ContextIssue("policy", "composition_strategy_unsupported", {}),))
        live_mode = strategy in LIVE_STRATEGIES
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
        saved_recipient = manifest.get("provider_recipient", {})
        if live_mode and (not saved_recipient.get("grant") or manifest.get("route_grant") != saved_recipient.get("grant")
                          or not saved_recipient.get("endpoint")):
            issues.append(ContextIssue("policy", "provider_recipient_unapproved", saved_recipient))
        if recipient is not None and asdict(recipient) != saved_recipient:
            issues.append(ContextIssue("policy", "provider_recipient_changed", saved_recipient))
        if live_mode:
            purposes = manifest["authorized_purposes"]
            selected = manifest["included_refs"]
            if ("conversation" not in purposes or
                    (strategy == LIVE_MEMORY_STRATEGY and (MEMORY_CATEGORY not in purposes or selected.get("persona"))) or
                    (strategy == LIVE_PERSONA_STRATEGY and PERSONA_CATEGORY not in purposes) or
                    (selected.get("memory") and MEMORY_CATEGORY not in purposes)):
                issues.append(ContextIssue("policy", "category_unapproved", {}))
            # Neither legacy route authorizes social evidence. Reject even a
            # current candidate, without opening the corresponding ledger.
            blocks, mapping = manifest["included_blocks"], manifest["outbound_mapping"]
            if selected.get("relationship") or "relationship" in blocks or mapping.get("relationship"):
                issues.append(ContextIssue("relationship", "relationship_use_revoked", {}))
            if (selected.get("emotion") or "emotion" in blocks or mapping.get("emotion")
                    or STYLE_CATEGORY in purposes or "style_route" in manifest):
                if (issues or STYLE_CATEGORY not in purposes or "emotion" not in blocks
                        or not style_grant(manifest.get("style_route", {}), manifest["route_grant"])):
                    issues.append(ContextIssue("emotion", "emotion_use_revoked", {}))
                else:
                    current = self.local_emotion_style(scope)
                    if (not current or selected.get("emotion") != [current.reference]
                            or self.clock() >= current.reference["valid_until"]
                            or manifest.get("emotion_version") != current.reference["version"]
                            or mapping.get("emotion") != {"outbound_path": "CURRENT_EMOTION_STYLE",
                                                         "content_sha256": current.reference["style_sha256"]}):
                        issues.append(ContextIssue("emotion", "emotion_projection_invalidated", {}))
        if issues:
            return ContextInvalidationResult(tuple(issues))

        selected, now = manifest["included_refs"], self.clock()
        for ref in selected.get("memory", ()):
            if live_mode and ref["subject_actor_id"] != manifest["subject_actor_id"]:
                issues.append(ContextIssue("memory", "memory_subject_changed", ref))
                continue
            if live_mode and self.store.memory.typed:
                from .typed_memory import version_kind
                if "fact_proof" in ref or version_kind(self.store.memory, scope[:2], ref["memory_id"], ref["version"]):
                    from .hybrid_recall import GateAccess, fact_current, witness_current
                    access = GateAccess(scope, revision, ref["subject_actor_id"],
                                        (digest(saved_recipient), self.recall_binding(scope)))
                    kind, verify = ("fact", fact_current) if "fact_proof" in ref else ("summary", witness_current)
                    if ref["type"] != kind or not verify(self.store, access, ref, now):
                        issues.append(ContextIssue("memory", "memory_use_revoked", ref))
                    continue
            if (ref.get("progress") and self.store.memory_projection.revision(scope[:2])
                    != manifest["memory_review_revision"]):
                issues.append(ContextIssue("memory", "progress_changed", ref))
            for source in ref.get("progress_sources", ()):
                valid = self.store.db.execute("""SELECT 1 FROM eligible_assisted_recall WHERE memory_id=? AND version=?
                    AND receipt=? AND binding_hash=? AND recipient=? AND permission_version=?""",
                    (source["memory_id"], source["version"], source["recall_receipt"], self.recall_binding(scope),
                     digest(saved_recipient), revision)).fetchone()
                if (not live_mode or not valid or self.store.memory_projection.invalidations(
                        scope[:2], revision, ref["subject_actor_id"], source["memory_id"], source["version"], now)):
                    issues.append(ContextIssue("memory", "progress_source_invalidated", ref))
                    break
            reasons = self.store.memory_projection.invalidations(scope[:2], revision, ref["subject_actor_id"],
                                                                  ref["memory_id"], ref["version"], now)
            if reasons:
                issues.extend(ContextIssue("memory", f"memory_{reason}", ref) for reason in reasons)
            elif "recall_receipt" in ref or self.store.memory.assisted_version(ref["memory_id"], ref["version"]):
                valid = self.store.db.execute("""SELECT 1 FROM eligible_assisted_recall WHERE memory_id=? AND version=?
                    AND receipt=? AND binding_hash=? AND recipient=? AND permission_version=?""",
                    (ref["memory_id"],ref["version"],ref.get("recall_receipt"),self.recall_binding(scope),
                     digest(saved_recipient),revision)).fetchone()
                if not live_mode or not valid:
                    issues.append(ContextIssue("memory", "memory_use_revoked", ref))
        if strategy == LIVE_PERSONA_STRATEGY:
            fields = self.store.persona.live_fields(scope, revision, manifest["persona_version"],
                                                   fields={ref["field_id"] for ref in selected.get("persona", ())}, recipient=recipient)
            for ref in selected.get("persona", ()):
                current = fields.get(ref["field_id"])
                if (not current or any(ref.get(k) != v for k, v in current[1].items())
                        or sha256(history.encode(current[0])).hexdigest() != ref["content_sha256"]):
                    issues.append(ContextIssue("persona", "persona_evidence_invalidated", ref))
        if not live_mode:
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
            # An included reply can itself quote older replies. Walk the A12 dependency graph once
            # per turn/role, including chains older than the current sixteen projected exchanges.
            pending = list(selected.get("conversation", ()))
            seen = set()
            while pending:
                ref = pending.pop()
                key = (ref["turn_id"], ref["assistant_included"])
                if key in seen:
                    continue
                seen.add(key)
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
                        elif live_mode and original:
                            pending.extend(original["included_refs"].get("conversation", ()))

        if dispatch:
            queries_memory = strategy != LIVE_PERSONA_STRATEGY or MEMORY_CATEGORY in manifest["authorized_purposes"]
            if queries_memory and self.store.memory_projection.revision(scope[:2]) != manifest["memory_review_revision"]:
                issues.append(ContextIssue("memory", "memory_review_revision_changed", {}, hard=False))
            if identity["profile_version"] != manifest["identity_version"]:
                issues.append(ContextIssue("identity", "identity_version_changed", binding, hard=False))
            if strategy != LIVE_MEMORY_STRATEGY:
                if self.store.persona.current(scope[:2]) != manifest["persona_version"]:
                    issues.append(ContextIssue("persona", "persona_version_changed", {"version": manifest["persona_version"]}, hard=False))
            if not live_mode or "relationship_version" in manifest:
                relationship = self.store.relationship.project(scope.character_id, manifest["subject_actor_id"])
                if relationship["version"] != manifest["relationship_version"]:
                    issues.append(ContextIssue("relationship", "relationship_version_changed",
                                               {"version": manifest["relationship_version"]}, hard=False))
            if not live_mode or "emotion_version" in manifest:
                emotion = self.store.emotion.project(scope.character_id, read_only=live_mode)
                expected = tuple((ref["candidate_id"], ref["precision"]) for ref in selected.get("emotion", ()))
                actual = (emotion.get("candidate_id"), emotion["precision"])
                if emotion["version"] != manifest["emotion_version"] or expected and expected != (actual,):
                    issues.append(ContextIssue("emotion", "emotion_projection_changed", {"version": emotion["version"]}, hard=False))
        return ContextInvalidationResult(tuple(issues))

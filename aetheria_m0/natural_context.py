"""Natural chat composition and shared, protocol-neutral budget/manifest writer."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import sqlite3

from . import history
from .identity import Rejected
from .live import STYLE_CATEGORY, route_memory_enabled, route_persona_enabled, style_grant
from .turn_privacy import current_only, sensitive_turn


@dataclass
class RecallStats:
    version: str
    phrases: tuple
    topic: str | None
    scored: int = 0
    matched: int = 0


def save_mode(store, scope, now):
    """Describe the scoped setting only. Extraction runs after the chat commits."""
    from .daily_memory import POLICY
    row = store.db.execute("""
        SELECT g.binding FROM cognition_scopes s
        JOIN continuous_grants g ON g.scope_id=s.id AND g.enabled=1
        JOIN characters c ON c.id=s.character_id AND c.permission_version=s.permission_version
        JOIN conversations v ON v.id=s.conversation_id AND v.context_generation=s.context_generation
            AND v.version=s.conversation_version
        WHERE (s.owner_id,s.character_id,s.conversation_id)=(?,?,?) AND s.mode='local'
          AND g.starts_at<=? AND (g.expires_at=0 OR g.expires_at>?)
    """, (*scope, now, now)).fetchone()
    if not row:
        return None
    binding = json.loads(row[0])
    if binding.get("dev_unlimited") and not getattr(store.memory, "dev_continuous", False):
        return None
    if (binding.get("daily_policy") == POLICY or
            any(category["auto"] for category in binding.get("policy", {}).values())):
        return "conditional"
    return "review"


def incidental_people(query, decision, projected):
    """Background only. Preserve questions, unnamed feature lookups and explicit inventories."""
    from .natural_recall import pairs
    if getattr(decision, "recall", ()) or getattr(decision, "recall_topic", None) or set(query) & {"?", "？"}:
        return False
    tokens = pairs(query)
    return not any(ref["section"] == "people" and tokens & pairs(unit["content"])
                   for unit, ref in projected)


def natural_context(self, request, schema_query, prepared):
    from .cognitive import ContextUnit, block, LIVE_MEMORY_STRATEGY, LIVE_PERSONA_STRATEGY
    timestamp = self.clock()
    scope, budget = request.scope, request.budget
    identity, policy = self.live_permission(scope, request.recipient, request.route)
    from . import projection_gate
    blocked = projection_gate.denied(self.store.db, scope)
    sensitive = sensitive_turn(request.user_input)
    restricted = current_only(request.user_input) or sensitive
    if restricted:
        conversation = block("conversation", (), reason="current_input_only")
        cutoff, skipped, reply_stripped = 0, {}, 0
    else:
        conversation, cutoff, skipped, reply_stripped = self.live_conversation_block(
            scope, request.recipient, request.route, budget.max_turns,
        )
        # A reply may echo the input. Drop the complete exchange, including
        # its citations, only from this projection. Never edit stored history.
        from .turn_privacy import isolation
        kept = [unit for unit in conversation.units
                if blocked.isdisjoint(unit.reference["experience_refs"])
                and not any(isolation(item["text"], assistant=item["role"] == "assistant")
                           for item in unit.value["entries"])]
        if len(kept) != len(conversation.units):
            skipped["sensitive"] = len(conversation.units) - len(kept)
            conversation = block("conversation", kept, available=conversation.available)
    persona_on = route_persona_enabled(request.route)
    strategy = LIVE_PERSONA_STRATEGY if persona_on else LIVE_MEMORY_STRATEGY
    optional = {
        "identity_profile": block("identity_profile", (
            ContextUnit(identity["description"], {"version": identity["profile_version"]}),
        ) if identity["description"] and not restricted else ()),
        "conversation": conversation,
    }
    structured = None
    off_scene = set(blocked)
    incidental = False
    clarify = False
    conflicts = prepared.index.conflicts if prepared else ()
    if route_memory_enabled(request.route):
        projected = []
        if schema_query is not None:
            structured = RecallStats(getattr(schema_query, "version", "intent_decision_v1"),
                                     () if restricted else schema_query.recall,
                                     None if restricted else schema_query.recall_topic)
            if (prepared is not None and not restricted
                    and not (prepared.ranking.opening_only and conversation.units)):
                try:
                    projected = prepared.project(self.store, request, schema_query, timestamp)
                    if conflicts and prepared.query == request.user_input and prepared.decision == schema_query:
                        from .hybrid_recall import authority
                        if prepared.index.current(authority(self.store, request), timestamp):
                            clarify = needs_identity(prepared.index, request.user_input)
                except (Rejected, sqlite3.Error, ValueError, KeyError):
                    pass
                structured.scored = prepared.index.count
                structured.matched = len(prepared.ranking.hybrid)
        if blocked:
            projected = [pair for pair in projected if projection_gate.memory(blocked, pair[1])]
        incidental = incidental_people(request.user_input, schema_query, projected)
        if incidental:
            off_scene.update(e["source_event_id"] for _, ref in projected if ref["section"] == "people"
                             for e in ref["evidence"])
            projected = [pair for pair in projected if pair[1]["section"] != "people"]
        # Choose by retrieval priority first. Keep the small-ledger prefix stable
        # on the wire without changing rank diagnostics or signed item mappings.
        if len(projected) > 5 and budget.maximum == 24_576:
            sections = ("preference", "plan", "people", "other")
            projected.sort(key=lambda pair: (sections.index(pair[1]["section"]), pair[1]["memory_id"]))
        reason = "current_input_only" if restricted else "no_relevant_approved_item"
        optional["memory"] = block("memory", [ContextUnit(*pair) for pair in projected], reason=reason)
    if not restricted and route_memory_enabled(request.route) and schema_query is not None:
        if not conversation.units:
            from .care import opening
            candidate = opening(self.store, request, schema_query, timestamp)
            if candidate:
                optional["care"] = block("care", (ContextUnit(*candidate),))
        from .evolution_projection import project
        guidance = project(self.store, request, timestamp, not conversation.units, off_scene=off_scene,
                           scores=getattr(prepared, "episode_scores", None), conflicts=conflicts, incidental=incidental, decision=schema_query)
        if off_scene:
            optional["memory"] = block("memory", (
                unit for unit in optional["memory"].units
                if unit.reference["section"] != "preference" or not any(
                    ref["source_event_id"] in off_scene for ref in unit.reference["evidence"])))
        if guidance:
            optional["companionship"] = block("companionship", (ContextUnit(*guidance),))
    from .living_state import QUIET, intent
    quiet = (not restricted and bool(request.user_input)
             and intent(schema_query, getattr(prepared, "episode_scores", None), request.user_input) in QUIET)
    if quiet:
        # Remove the enclosing units before both budget selection and signing.
        # An assistant turn may itself quote a joke or an old shared token.
        optional.pop("care", None)
        optional["conversation"] = conversation = block("conversation", (), available=conversation.available)
        if "memory" in optional:
            optional["memory"] = block("memory", ())
    if not quiet and not restricted and route_memory_enabled(request.route) and getattr(prepared, "episodes", ()):
        from .continuity import valid_at_snapshot
        from .hybrid_recall import authority
        if (prepared.query == request.user_input and prepared.decision == schema_query
                and prepared.index.current(authority(self.store, request), timestamp)):
            notes, covered = [], set()
            for item, refs in prepared.episodes:
                # Only the first turn needs unsolicited recaps. A targeted
                # excerpt remains available when the user picks up a thread.
                if conversation.units and item["kind"] == "episode":
                    continue
                kept = [(part, ref) for part, ref in zip(item["excerpts"], refs, strict=True)
                        if ref["source"] not in off_scene and not any(name in str(part) for name in conflicts)
                        and valid_at_snapshot(self.store, scope, policy["permission_version"], [ref], timestamp, blocked)]
                if not kept:
                    continue
                item = dict(item, excerpts=[part for part, _ in kept])
                refs = [ref for _, ref in kept]
                if item["kind"] == "episode" and "companionship" in optional and not isinstance(item["excerpts"][0], list):
                    continue
                if (item["kind"] == "excerpt" and refs[0]["source"] in covered
                        and (all(len(e["text"]) <= 96 for e in item["excerpts"][0])
                             if isinstance(item["excerpts"][0], list) else len(item["excerpts"][0]) <= 96)):
                    continue
                notes.append(ContextUnit(item, {"sources": refs}))
                covered.update(r["source"] for r in refs)
            if notes:
                optional["episodes"] = block("episodes", notes)
    return compose(self, request, timestamp, identity, policy, restricted, conversation, cutoff, skipped,
                   reply_stripped, persona_on, strategy, optional, structured, schema_query, isolated=sensitive,
                   clarify=clarify and not quiet)


def needs_identity(index, text):
    from .person_anchors import select
    from . import growth_metrics
    mentioned = {n for n in index.names if n in text}
    if (index.conflicts & mentioned) - select(index, text, mentioned).keys():
        growth_metrics.event("identity_ambiguous")
        return True
    return False


def compose(self, request, timestamp, identity, policy, restricted, conversation, cutoff, skipped,
        reply_stripped, persona_on, strategy, optional, structured, schema_query, *, isolated=False, clarify=False):
    from .cognitive import ContextUnit, block, CognitiveContextSnapshot, VERSION
    scope, budget = request.scope, request.budget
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
    if "care" in optional:
        order = ("care", *order)
    if "companionship" in optional:
        order = tuple(n for k in order for n in (("companionship", k) if k == "memory" else (k,)))
    if "episodes" in optional:
        order = tuple(n for k in order for n in (("episodes", k) if k == "conversation" else (k,)))
    # Last priority. A trimmed style leaves the old budget and hash untouched.
    from .evolution_ledger import active
    style = None if restricted or "companionship" in optional or (
        schema_query is not None and active(self.store.db, scope[:2])) else self.local_emotion_style(scope)
    public = {k: v for k, v in request.route.items() if k != "grant"}
    if (style and schema_query is not None and style_grant(public, request.recipient.grant)
            and timestamp < style.reference["valid_until"]):
        tone = style.value["CURRENT_EMOTION_STYLE"]
        minimal = {k: tone[k] for k in ("state", "intensity")}
        optional["emotion"] = block("emotion", (ContextUnit({"CURRENT_EMOTION_STYLE": minimal}, style.reference),))
        order = (*order, "emotion")
    selected = {name: [] for name in order}
    base_identity = {"display_name": identity["display_name"], "description": "", "language": identity["language"]}

    from .plan_calendar import local_clock
    local_date = local_clock(timestamp)

    mode = (save_mode(self.store, scope, timestamp)
            if not restricted and schema_query is not None and route_memory_enabled(request.route) else None)

    def render():
        ident = dict(base_identity)
        if selected["identity_profile"]:
            ident["description"] = selected["identity_profile"][0].value
        doc = {
            "version": history.VERSION,
            "identity": ident,
            "turns": [unit.value for unit in reversed(selected["conversation"])],
        }
        if request.route.get("reply_schema") == "natural_chat_v1":
            doc["local_date"] = local_date
            if clarify:
                doc["clarify_identity"] = True
            if isolated:
                doc["no_retention"] = True
            elif mode:
                doc["save_mode"] = mode
        for name in ("persona", "memory", "episodes"):
            if selected.get(name):
                doc[name] = [unit.value for unit in selected[name]]
        if selected.get("care"):
            doc["care"] = selected["care"][0].value
        if selected.get("companionship"):
            doc["companionship"] = selected["companionship"][0].value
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
    # Carry original dependencies forward when same-session replies quote an older episode.
    sources = {r["source"]: r for u in selected.get("episodes", ()) for r in u.reference["sources"]}
    care_refs = {r["event"]: r for r in included.get("care", ())}
    growth = {r["proof"]: r for r in included.get("companionship", ())}
    for unit in selected["conversation"]:
        if unit.reference["assistant_included"]:
            row = self.store.db.execute("SELECT operation FROM conversation_turns WHERE id=?",
                                        (unit.reference["turn_id"],)).fetchone()
            prior = self.store.context_for_turn(row[0]) if row else None
            if prior:
                for r in prior[1].get("cognitive_manifest", {}).get("care_sources", ()):
                    care_refs[r["event"]] = r
                for r in prior[1].get("cognitive_manifest", {}).get("growth_sources", ()):
                    growth[r["proof"]] = r
                for r in prior[1].get("cognitive_manifest", {}).get("episode_sources", ()):
                    sources[r["source"]] = r
    if care_refs:
        manifest["care_sources"] = list(care_refs.values())
    if growth:
        manifest["growth_sources"] = list(growth.values())
    if sources:
        manifest["episode_sources"] = list(sources.values())
    if structured is not None:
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

"""Minimal natural-chat guidance. A separate purpose receipt protects both direct and quoted use."""
import json
from time import perf_counter_ns
from . import recall_timing, growth_metrics, projection_gate, organic, living_state

from . import care, experience_window, reply_status, chapters, continuity, evolution_ledger as ledger
from .evolution_contract import SURFACE, safe
from .memory import digest


def matches(entry, query, scores):
    if not query:
        return False
    scene = entry["pair"]["scene"].removesuffix("时").strip()
    if len(scene) >= 2 and scene in query:
        return True
    return (scores or {}).get(("scene", entry["id"], entry["version"]), 0.) >= .55


@recall_timing.measured("scene_match")
def scene_vectors(encoder, entries, cache, text, query=None):
    """Use only the activity domain, never the style or the requested behavior."""
    if query is None:
        query = encoder.embed(text, True)
    scores = {}
    for key, domain in entries:
        if key not in cache:
            cache[key] = encoder.embed(domain)
        scores[key] = float(query @ cache[key])
    return scores


def scene_hint(scene, value):
    return f"{scene.removesuffix('时')}时，{value}"


def live(store, scope, receipt, now):
    if not projection_gate.permits(projection_gate.denied(store.db, scope), receipt["sources"]):
        return False
    auth = ledger.active(store.db, scope[:2])
    if "experience" in receipt and (receipt["experience"] != care.read(
            store.db, scope, "experience").get("revision", 0) or now >= receipt["until"]):
        return False
    if receipt.get("chapterApproval") and (not auth or not chapters.consent(store.db, scope, auth[2])
            or receipt["chapterApproval"] != chapters.approval(auth[2])):
        return False
    if any(not store.db.execute("""SELECT 1 FROM evolution_candidates WHERE id=? AND version=?
            AND status='accepted'""", (cid, version)).fetchone() for cid, version in receipt.get("traits", [])):
        return False
    return bool(auth and list(auth) == receipt["authority"] and auth[0] == scope[2]
                and not store.persona.paused(scope[:2])
                and store.persona.current(scope[:2]) == receipt["version"]
                and ledger.eligible(store.db, scope[:2], auth, receipt["sources"], now))


# Short-lived evidence can guide delivery without promoting an unconfirmed
# personality trait. Do not put an old joke or a private reaction on the wire.
APPROACH = {
    "wit": "顺着眼前的细节，把它当个有自己小心思的角色，轻轻接一笔就收住。",
    "empathy": "倾诉受挫时先接住难受，留点空隙。别急着做技术复盘，经过照对方说的来。",
}


def resonance(persona, scope, auth, cache, axis, now, withdrawn):
    pointer = cache.resonance.get(axis)
    if not pointer or not 0 <= now - pointer[0] < 30 * organic.DAY:
        return
    db = persona.db
    if (not chapters.consent(db, scope, auth[2]) or ledger.locked(persona, scope, organic.field(axis))
            or organic.current(persona, scope, axis) is not None):
        return
    row = db.execute("""SELECT id,version,reason FROM evolution_candidates WHERE rowid=?
        AND (owner_id,character_id,permission_version,extractor,status)=(?,?,?,?,'accepted')""",
        (pointer[1], *scope, auth[1], ledger.OBSERVATION)).fetchone()
    if not row:
        return
    data = json.loads(row["reason"])
    cue = data.get("resonance")
    if not cue or cue["axis"] != axis or cue["kind"] != "uptake":
        return
    refs = cue["refs"]
    if (data["binding"] != auth[2] or data["profile"] != auth[3] or len(refs) != 2
            or refs[1]["source"] != data["source"] or not all(r.get("reply_hash") for r in refs)
            or not projection_gate.permits(withdrawn, refs) or not ledger.eligible(db, scope, auth, refs, now)):
        return
    return [row["id"], row["version"]], refs, pointer[0] + 30 * organic.DAY


def project(store, request, now, opening, *, off_scene=None, scores=None, conflicts=(), incidental=False, decision=None):
    excluded = set() if off_scene is None else off_scene
    start = perf_counter_ns()
    try:
        return _project(store, request, now, opening, excluded, scores, conflicts, incidental, decision)
    finally:
        growth_metrics.emit(lane="projection", us=(perf_counter_ns()-start)//1000, off_scene=len(excluded))


def _project(store, request, now, opening, off_scene, scores, conflicts, incidental, decision):
    db, persona = store.db, store.persona
    scope = request.scope[:2]
    withdrawn = projection_gate.denied(db, scope)
    off_scene.update(withdrawn)
    auth = ledger.active(db, scope)
    if (not auth or auth[0] != request.scope[2] or persona.paused(scope)
            or continuity.grant(store, request) != (auth[1], auth[2])):
        return
    version = persona.current(scope)
    choices, refs, summaries = [], {}, {}
    limits, tokens, rules = {}, {}, {}
    pending = db.execute("""SELECT 1 FROM memory_inbox n JOIN continuous_grants g ON g.id=n.grant_id
                            WHERE g.binding_hash=? AND n.state IN ('pending','running') LIMIT 1""", (auth[2],)).fetchone()

    # Keep only in this projection. Never put originals in a receipt or in
    # the independent proactive channel.
    originals = {}

    def include(data):
        if not projection_gate.permits(withdrawn, data["refs"]):
            return False
        missing = [r for r in data["refs"] if r["source"] not in refs]
        if data["binding"] != auth[2] or data["profile"] != auth[3]:
            return False
        if missing:
            live = ledger.live_originals(db, scope, auth, missing, now)
            if len(live) != len(missing):
                return False
            originals.update(live)
        refs.update((r["source"], r) for r in missing)
        return True

    on_scene = set()
    from . import emotion, relationship
    deep = False
    traits = []
    query = request.user_input or ""
    need = living_state.intent(decision, scores, query)
    items = list(ledger.entries.items(persona, scope, auth[1], version))
    blocked = {(e["field_id"], e["pair"]["scene"], e["target"]) for e in items if e["state"] != "active"}
    domains = {e["pair"]["scene"] for e in items if e["pair"]["scene"] in query}
    targets = {}
    for e in items:
        targets.setdefault((e["field_id"], e["pair"]["scene"]), set()).add(e["target"])
    for entry in items:
        field = entry["field_id"]
        item = entry["pair"]
        match = matches(entry, query, scores)
        candidate = persona.candidate(scope, entry["candidate_id"])
        meta = json.loads(candidate["reason"])
        if not projection_gate.permits(withdrawn, meta["refs"]):
            continue
        if entry["state"] != "active" or field in SURFACE and (field, item["scene"], entry["target"]) in blocked:
            continue
        axis = meta.get("axis")
        if axis:
            if not query or not living_state.relevant(axis, need) or not chapters.consent(db, scope, auth[2]):
                continue
            if not entry["manual"] and (organic.strength(meta, now) < .25 or any(
                    s["topic"] in query for s in meta["exceptions"])):
                continue
            if axis not in (*organic.SELF, "code", "limit", living_state.AXIS.get(need)) and not match:
                continue
        elif field in SURFACE or field in ledger.entries.DAILY:
            if not match or domains and item["scene"] not in domains:
                continue
            siblings = targets[field, item["scene"]]
            if len(siblings) > 1 and (not entry["target"] or entry["target"] not in query):
                continue
            if pending and field in SURFACE:
                continue
        if any(k in str(item) for k in conflicts):
            continue
        if not query and entry["manual"]:
            continue
        if conflicts:
            support = ledger.live_originals(db, scope, auth, meta["refs"], now)
            if any(k in text for text in support.values() for k in conflicts):
                continue
        score = (scores or {}).get(("scene", entry["id"], entry["version"]), 0.)
        if axis in organic.SELF and not entry["manual"]:
            score = living_state.affinity(meta["samples"], scores, score)
            if score is None:
                continue
        if include(meta):
            traits.append([candidate["id"], candidate["version"]])
            deep |= bool(meta.get("chapter") or axis)
            if axis in ("limit", "code"):
                (limits if axis == "limit" else tokens)[meta["target"]] = item["value"]
                if axis == "limit" and not entry["manual"] and meta["samples"][0].get("rule"):
                    rules[item["value"]] = meta["samples"][0]["rule"]
            else:
                kind = axis or ("light" if item["value"] == SURFACE["expression_style"]["light"] else
                                "listen" if item["value"] == SURFACE["interaction_preference"]["listen"] else field)
                hint = scene_hint(item["scene"], item["value"])
                if axis in organic.SELF and not entry["manual"]:
                    examples = [s["act"] + "，" + s["why"] for s in organic.representatives(meta["samples"])]
                    hint = item["value"].rstrip("。") + "。过往取舍：" + "；".join(examples)
                exact = item["scene"] in query and (axis not in organic.SELF or entry["manual"])
                choices.append((kind, hint, exact, score))
            on_scene.update(meta["support"])
    topics = {}
    archive = chapters.project(db, scope, query, include, originals, off_scene, scores, conflicts,
                               topics, withdrawn=withdrawn, incidental=incidental) if query else []
    off_scene.difference_update(on_scene)
    off_scene.update(withdrawn)
    cache = experience_window.window(store, scope, auth, now, withdrawn)
    candidates = experience_window.selected(db, cache, auth[0], opening)
    available = ledger.live_originals(db, scope, auth, [r for d in candidates for r in d["refs"]], now)
    observations, grouped = [], {}
    for data in candidates:
        if not all(r["source"] in available for r in data["refs"]):
            # Do not reuse counters when a selected source fails the final check.
            store._experience = None
            return
        if incidental and data["source"] in off_scene and data["source"] not in topics:
            continue
        observations.append(data)
        conversation = data["conversation"]
        if (not opening or conversation == auth[0] or data["source"] in withdrawn
                or any(k in data["summary"] for k in conflicts)):
            continue
        if any(r["source"] in off_scene for r in data["refs"]):
            # Keep a grounded subject or dated event, never a disallowed choice.
            topic = topics.get(data["source"])
            # Multi-point chapters can lack a dated point. Only extend a
            # witnessed subject with the same owner's checked open event.
            signal = data.get("signals") or {}
            quote = signal.get("quote")
            if (topic and signal.get("event") == "open" and quote and topic in quote
                    and safe(quote, 48) and quote in available[data["source"]]):
                topic = quote
            if not topic or topic not in available[data["source"]] or any(k in topic for k in conflicts):
                continue
            status = "栖光已回应。" if data.get("addressed") else ""
            data = dict(data, summary=f"聊到「{topic}」。" + status)
        grouped.setdefault(conversation, []).append(data)
    for conversation, notes in list(grouped.items())[:4]:
        chosen = reply_status.combine(notes)
        if chosen:
            summaries[conversation] = dict(day=notes[0]["day"], summary=" ".join(d["summary"] for d in chosen))
            refs.update((r["source"], r) for d in chosen for r in d["refs"])
    social = relationship.profile(observations, now)
    cache.totals(social)
    social["rules"].update(rules)
    social["boundaries"] = dict.fromkeys(limits.get(k, k) for k in (*limits, *social["boundaries"]))
    if query:
        for code in dict.fromkeys(tokens.get(k, k) for k in (*tokens, *social["codes"])):
            if not any(k in code for k in conflicts):
                choices.append(("code", "共同暗号「"+code+"」", code in query, 0.))
    affect = list(emotion.guidance(observations, now, opening))
    moment, _ = emotion.layers(observations, now)
    if need == "ordinary" and moment and moment["valence"] < -.25 and moment["confidence"] >= .4:
        need = "subdued"
    axis = living_state.AXIS.get(need)
    until = cache.until
    if axis and not conflicts and (axis != "wit" or social["humor"] >= 0):
        evidence = resonance(persona, scope, auth, cache, axis, now, withdrawn)
        if evidence:
            candidate, pair, expires = evidence
            choices.append((axis, APPROACH[axis], False, 0.))
            traits.append(candidate)
            refs.update((r["source"], r) for r in pair)
            until = min(until, expires)
            deep = True
    state = living_state.combine(need, social, affect, choices, query)
    if query and need in living_state.QUIET:
        archive, summaries = [], {}
    if not query and not observations:
        state = {}
    if state and not (refs or observations):
        state = {}
    if state or summaries or archive:
        payload = dict(state=state, recent=[dict(day=d["day"], summary=d["summary"]) for d in summaries.values()])
        if archive:
            payload["archive"] = archive
        if state:
            refs.update((r["source"], r) for d in observations for r in d["refs"])
        receipt = dict(authority=list(auth), traits=traits, version=version, sources=list(refs.values()),
                       proof=digest([payload, list(refs)]))
        if state:
            receipt.update(experience=cache.stamp[-1], until=until)
        if archive or deep:
            receipt["chapterApproval"] = chapters.approval(auth[2])
        return payload, receipt

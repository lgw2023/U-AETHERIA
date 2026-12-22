"""Owner-history backed Persona candidates; dynamic observations never enter Persona versions."""
import json
from datetime import date

from .continuity import SQL, ordinary, allowed_pair
from .evolution_contract import SCHEMA, SURFACE, MODEL, signals
from . import persona_entries as entries, projection_gate
from .identity import Rejected, new_id, now_ms
from .memory import VISIBILITY, digest

OBSERVATION = "experience_v1"
SCOPE = "(owner_id,character_id)=(?,?)"


def active(db, scope):
    return db.execute("""
        SELECT s.conversation_id,s.permission_version,g.binding_hash,p.version
        FROM cognition_scopes s JOIN continuous_grants g ON g.scope_id=s.id
        JOIN character_profiles p ON p.character_id=s.character_id
        JOIN conversations c ON (c.id,c.version,c.context_generation)=(s.conversation_id,s.conversation_version,s.context_generation)
        WHERE (s.owner_id,s.character_id)=(?,?) AND s.mode='local' AND g.enabled=1
          AND json_extract(g.binding,'$.evolution')=? AND c.state='active' AND c.context_generation=1
    """, (*scope, SCHEMA)).fetchone()


def eligible(db, scope, authority, refs, now):
    return bool(refs and len(live_sources(db, scope, authority, refs, now)) == len(refs))


def live_sources(db, scope, authority, refs, now):
    return set(live_originals(db, scope, authority, refs, now))


def live_originals(db, scope, authority, refs, now):
    if not authority or not refs:
        return {}
    conversation, permission, binding, _ = authority
    expected = {r["source"]: r["hash"] for r in refs}
    replies = {r["source"]: r["reply_hash"] for r in refs if "reply_hash" in r}
    from .continuity import checksum
    rows = db.execute(SQL + " AND original.binding_hash=g.binding_hash AND x.source_event_id IN (SELECT value FROM json_each(?))",
                      (*scope, conversation, permission, binding, now, now, json.dumps(list(expected))))
    return {row["source_event_id"]: row["content"] for row in rows
            if row["source_hash"] == expected[row["source_event_id"]] and ordinary(row["content"], row["source_hash"])
            and (not row["dialogue"] or allowed_pair(row))
            and (row["source_event_id"] not in replies or row["dialogue"] and
                 checksum(row["reply"]) == replies[row["source_event_id"]])}


def valid(persona, scope, candidate):
    if candidate["status"] in ("invalid", "rejected", "stale"):
        return False
    data = json.loads(candidate["reason"])
    auth = active(persona.db, scope)
    if data.get("chapter") or data.get("axis"):
        from . import chapters
        if not auth or not chapters.consent(persona.db, scope, auth[2]):
            return False
    return bool(auth and tuple(auth)[1:] == (candidate["permission_version"], data["binding"], data["profile"])
                and eligible(persona.db, scope, auth, data["refs"], getattr(persona, "clock", now_ms)()))


def evidence(db, candidate):
    data = json.loads(candidate["reason"])
    support = set(data["support"])
    return [dict(r, evidence_id=r["source_event_id"], model_cited=r["source_event_id"] in support)
            for r in db.execute("""
                SELECT source_event_id,conversation_id,turn_id,actor_id,occurred_at,received_at
                FROM experience_sources WHERE source_event_id IN (SELECT value FROM json_each(?))
                ORDER BY history_seq
            """, (json.dumps([r["source"] for r in data["refs"]]),))]


def explanation(row):
    if row["extractor"] != SCHEMA:
        return row["reason"]
    meta = json.loads(row["reason"])
    if meta.get("suspended"):
        return "已暂停投影。建议淡出这项习惯，或按当前边界编辑后再采用。"
    return f'反例核查 · {meta["check"]}。失效条件 · {meta["until"]}'


def origin(persona, scope, version):
    cid = persona.version(scope, version)["candidate_id"]
    if cid:
        return persona.candidate(scope, cid)


def insert(persona, scope, permission, field, value, data, signature, when, status, *, extractor=None):
    db, cid = persona.db, new_id()
    db.execute("""
        INSERT INTO evolution_candidates(id,owner_id,character_id,subject_actor_id,base_persona_version,
          permission_version,visibility_scope,confidence,extractor,model,rules_version,reason,signature,created_at,status)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (cid, *scope, persona.memory_projection.retrieval.memory.subject(scope, "character"), persona.current(scope), permission,
          VISIBILITY, 1, extractor or (OBSERVATION if field == "energy" else SCHEMA), MODEL, SCHEMA, json.dumps(data),
          signature, when, status))
    db.execute("INSERT INTO evolution_candidate_changes VALUES (?,?,?,?,?,NULL)", (*scope, cid, field, value))
    return cid


def locked(persona, scope, key):
    return any(f["locked"] for f in persona.fields(scope) if f["id"] == key)


def learned(persona, scope, permission):
    # Send only automatic descriptors. Never include local edits in the model input.
    from .projection_gate import denied, permits
    blocked = denied(persona.db, scope)
    return [item for item in entries.items(persona, scope, permission)
            if item["state"] == "active" and not item["manual"] and not item["locked"]
            and not locked(persona, scope, item["field_id"])
            and permits(blocked, json.loads(persona.candidate(scope, item["candidate_id"])["reason"])["refs"])]


def brake(persona, scope, permission, stops, source):
    """The worker resolves ephemeral slot numbers against its reviewed snapshot."""
    # A single owner event may be processed by brake, reflection and chapters.
    # After withdrawal, slot 1 can point to an entirely different entry.
    # Keep all targets of the first decision atomic and reject later remappings.
    if persona.db.execute("""SELECT 1 FROM persona_entries e JOIN evolution_candidates c ON c.id=e.candidate_id
            WHERE (e.owner_id,e.character_id)=(?,?) AND e.state='withdrawn' AND e.locked=1
            AND c.permission_version=? AND json_extract(c.reason,'$.contrasts[0].source')=? LIMIT 1""",
            (*scope, permission, source.source)).fetchone():
        return False
    available = learned(persona, scope, permission)
    applied = False
    for key, entire in stops:
        hit = next((x for x in available if x["id"] == key), None)
        if not hit:
            continue
        applied = True
        field = hit["field_id"]
        current = persona.current(scope)
        rows = entries.revisions(persona, scope, current)
        version = persona.write_version(scope, current, persona.values(scope, permission, current),
                                        "rollback", restored=current)
        for item in available:
            if item["id"] != key and not (entire and item["field_id"] == field):
                continue
            row = rows[item["id"]]
            entries.append(persona, scope, row, version, state="withdrawn", locked=1)
            candidate = persona.candidate(scope, row["candidate_id"])
            meta = json.loads(candidate["reason"])
            projection_gate.withdraw(persona.db, scope, source, meta["support"], now=getattr(persona, "clock", now_ms)(),
                                     tokens=[meta["target"]] if meta.get("axis") == "code" else ())
            meta.update(contrasts=[source.ref()], suspended=True)
            persona.db.execute("UPDATE evolution_candidates SET reason=?,version=version+1 WHERE id=?",
                               (json.dumps(meta), row["candidate_id"]))
        if entire:
            change = dict(action="lock", field_id=field, locked=True, expected_persona_version=version)
            persona._control_locked(scope, permission, new_id(), change, digest(change))
    return applied


def same_scene(left, right, left_domain="", right_domain=""):
    """Match explicit aliases supplied by the activity domain, never by the requested behavior."""
    left, right = (s.removesuffix("时").strip().casefold() for s in (left, right))
    if left == right:
        return True
    if min(len(left), len(right)) < 2:
        return False
    return (left in right_domain.casefold() or right in left_domain.casefold()
            or bool(left_domain and left_domain == right_domain)
            or any(len(name) > 2 and name[-2:] in domain and name[-2:] in own
                   for name, domain, own in ((left, right_domain, left_domain), (right, left_domain, right_domain))))


def propose(persona, scope, permission, lines, focus, data, proposal, now):
    key, scene, value = (proposal[k] for k in ("field", "scene", "value"))
    db = persona.db
    version = persona.current(scope)
    fields = persona.values(scope, permission, version)
    domain = proposal.get("domain", scene)
    if key in fields:
        previous = json.loads(fields[key][0])
        if (key not in SURFACE and key not in entries.DAILY or not isinstance(previous, dict)
                or same_scene(previous.get("scene", ""), scene, "", domain)
                or previous.get("value") in (scene, value, proposal.get("title", scene))
                or any(len(term) >= 2 and term in previous.get("value", "") for term in (scene, value))):
            return
    if (locked(persona, scope, key) or persona.paused(scope)
            or proposal["contrary"] or not proposal["check"].strip()):
        return
    support = [lines[i-1] for i in sorted(set(proposal["support"]))]
    sessions = {r.conversation for r in support}
    if not set(support).intersection(focus) or len(sessions) < 2:
        return
    title, target = proposal.get("title", scene), proposal.get("target", "")
    entry = entries.identity(scope, key, scene, target, title)
    for item in entries.items(persona, scope, permission, version):
        if item["field_id"] != key:
            continue
        overlap = same_scene(item["pair"]["scene"], scene, item["domain"], domain)
        if (item["id"] == entry or overlap and
                (item["manual"] or item["locked"] or not item["target"] or not target or item["target"] == target)):
            return
    if db.execute("""
        SELECT 1 FROM evolution_candidates c JOIN evolution_candidate_changes d ON d.candidate_id=c.id
        WHERE (c.owner_id,c.character_id,d.field_id)=(?,?,?) AND c.status IN ('rejected','pending')
          AND CASE WHEN json_valid(c.reason) THEN coalesce(json_extract(c.reason,'$.entry')=?,1) ELSE 1 END
    """, (*scope, key, entry)).fetchone():
        return
    automatic = key in SURFACE
    if automatic:
        value = "略微" + SURFACE[key][value]
    else:
        days = {date.fromisoformat(r.day) for r in support}
        if len(days) < 3 or (max(days)-min(days)).days < 14 or len(sessions) < 3:
            return
        if not data.get("chapter"):
            # Historical review records predate the chapter contract.
            if not data.get("binding") or not proposal["anchor"]:
                return
        automatic = key in entries.DAILY and bool(data.get("chapter")) and proposal.get("verified") is True
    meta = dict(data, refs=[r.ref() for r in support], support=[r.source for r in support],
                check="已核对，无相反证据", until="来源失效或出现相反选择", entry=entry,
                title=title, target=target, domain=proposal.get("domain", scene), contrasts=[])
    signature = digest([SCHEMA, entry, sorted(meta["support"])])
    if db.execute("SELECT 1 FROM evolution_candidates WHERE signature=?", (signature,)).fetchone():
        return
    suggestion = entries.pair(dict(scene=scene, value=value))
    cid = insert(persona, scope, permission, key, suggestion, meta, signature, now, "pending")
    if automatic:
        entries.accept(persona, scope, version, fields, persona.candidate(scope, cid), True)
        db.execute("UPDATE evolution_candidates SET status='accepted',version=version+1 WHERE id=?", (cid,))
    return cid


def apply(persona, scope, permission, lines, focus, result, now):
    if persona.paused(scope):
        raise Rejected("automatic_unavailable")
    if result.get("resolved"):
        if not brake(persona, scope, permission, result["resolved"], focus[0]):
            result["duplicate_stop"] = True
    if "summary" not in result:
        return
    from .batch_memory import day
    latest = focus[0]
    data = dict(binding=latest.binding, profile=persona.identity.get(scope[1])["version"],
                refs=[latest.ref()], day=day(now))
    at = persona.db.execute("SELECT received_at FROM experience_sources WHERE source_event_id=?",
                            (latest.source,)).fetchone()[0]
    from .reply_status import summary
    excerpt = result["summary"]
    if excerpt not in latest.text or len(excerpt) > 48:
        # A non-verbatim paraphrase cannot become a fact. Prefer a grounded
        # event quote over cutting off the important part of a long message.
        signal = result.get("signals")
        excerpt = signal.get("quote", "") if isinstance(signal, dict) else ""
        if not isinstance(excerpt, str):
            excerpt = ""
    observation = dict(data, at=at, conversation=latest.conversation, source=latest.source, day=latest.day,
                       summary=summary(latest.text, result["mood"], excerpt=excerpt),
                       salience=min(48, len(latest.text)), mood=result["mood"], positive=result["positive"])
    if result.get("signals"):
        try:
            observation["signals"] = signals(result["signals"], latest.text)
        except (TypeError, KeyError, ValueError):
            pass  # An invalid optional signal never becomes a relationship fact.
    boundary = observation.get("signals", {}).get("boundary")
    if boundary and not result.get("resolved"):
        witnesses = projection_gate.prior_witnesses(boundary, latest, lines)
        if witnesses:
            projection_gate.withdraw(persona.db, scope, latest, witnesses)
            return
    if not result.get("resolved") and not boundary:
        for key in ("choice", "resonance", "interaction"):
            if result.get(key):
                observation[key] = result[key]
    insert(persona, scope, permission, "energy", "{}", observation,
           digest([OBSERVATION, latest.source]), now, "accepted")
    if not result.get("resolved") and not result["corrections"] and result.get("proposal"):
        return propose(persona, scope, permission, lines, focus, data, result["proposal"], now)


def observations(db, scope):
    rows = db.execute(f"""SELECT id,created_at,reason FROM evolution_candidates
        WHERE {SCOPE} AND extractor=? AND status='accepted' ORDER BY created_at DESC,rowid DESC""",
        (*scope, OBSERVATION))
    for cid, when, reason in rows:
        yield cid, when, json.loads(reason)


def retire_invalid(db, now):
    """Discard summaries and reasons on authority loss. Keep immutable version IDs for audit."""
    from .chapters import SCHEMA as CHAPTERS
    scopes = db.execute("""
        SELECT DISTINCT owner_id,character_id FROM evolution_candidates
        WHERE extractor IN (?,?,?,?) AND reason<>'{}'
    """, (SCHEMA, OBSERVATION, CHAPTERS, "chapters_v1")).fetchall()
    for pair in scopes:
        scope = tuple(pair)
        auth = active(db, scope)
        if not auth and db.execute(f"SELECT 1 FROM cognition_scopes WHERE {SCOPE} AND mode='paused'", scope).fetchone():
            continue
        rows = db.execute(f"""SELECT id,permission_version,reason,extractor FROM evolution_candidates
            WHERE {SCOPE} AND extractor IN (?,?,?,?) AND reason<>'{{}}'""",
            (*scope, SCHEMA, OBSERVATION, CHAPTERS, "chapters_v1")).fetchall()
        expired = []
        lost = False
        for cid, permission, raw, extractor in rows:
            data = json.loads(raw)
            if not auth or tuple(auth)[1:] != (permission, data["binding"], data["profile"]):
                lost |= extractor == OBSERVATION
                expired.append((cid,))
                continue
            refs = data["refs"]
            live = live_sources(db, scope, auth, refs, now)
            if extractor in (CHAPTERS, "chapters_v1"):
                from .chapters import prune
                fixed = prune(data, live)
                if not fixed["groups"] and refs:
                    expired.append((cid,))
                    continue
            elif extractor == OBSERVATION and data["source"] in live:
                fixed = dict(data, refs=[r for r in refs if r["source"] == data["source"]])
                for key in ("choice", "resonance", "interaction"):
                    interaction = data.get(key)
                    if interaction and not eligible(db, scope, auth, interaction["refs"], now):
                        fixed.pop(key, None)
                if len(refs) > 1 and not data.get("responded_checked"):
                    # M5 allowed free summaries of multiple inputs.
                    fixed["summary"] = "已交流。"
            elif extractor == SCHEMA:
                if not set(data["support"]) <= live or data.get("level", 1) > 1 and len(live) != len(refs):
                    expired.append((cid,))
                    continue
                fixed = dict(data)
                if len(refs) > len(data["support"]) and data.get("level", 1) == 1:
                    fixed.update(refs=[r for r in refs if r["source"] in data["support"]],
                                 check="核查记录已精简", until="来源失效或出现相反选择")
                if data.get("contrasts"):
                    contrary = live_sources(db, scope, auth, data["contrasts"], now)
                    fixed["contrasts"] = [r for r in data["contrasts"] if r["source"] in contrary]
            else:
                lost |= extractor == OBSERVATION
                expired.append((cid,))
                continue
            if fixed != data:
                db.execute("UPDATE evolution_candidates SET reason=?,version=version+1 WHERE id=?",
                           (json.dumps(fixed), cid))
        db.executemany("""UPDATE evolution_candidates SET status='invalid',reason='{}',version=version+1
                          WHERE id=?""", expired)

        if lost:
            # Same transaction as retirement, including withdrawals outside recall triggers.
            from . import care
            source = db.execute("SELECT id FROM conversations WHERE (owner_id,character_id)=(?,?) LIMIT 1",
                                scope).fetchone()
            if source:
                care.write(db, (*scope, source[0]), "experience", revision=new_id())

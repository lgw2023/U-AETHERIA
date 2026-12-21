"""Owner-history backed Persona candidates; dynamic observations never enter Persona versions."""
import json
from datetime import date

from .continuity import SQL, ordinary
from .evolution_contract import MOODS, SCHEMA, SURFACE, MODEL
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
    rows = db.execute(SQL + " AND original.binding_hash=g.binding_hash AND x.source_event_id IN (SELECT value FROM json_each(?))",
                      (*scope, conversation, permission, binding, now, now, json.dumps(list(expected))))
    return {row["source_event_id"]: row["content"] for row in rows
            if row["source_hash"] == expected[row["source_event_id"]] and ordinary(row["content"], row["source_hash"])}


def valid(persona, scope, candidate):
    if candidate["status"] in ("invalid", "rejected", "stale"):
        return False
    data = json.loads(candidate["reason"])
    auth = active(persona.db, scope)
    if data.get("chapter"):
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


def brake(persona, scope, permission, fields):
    """A direct correction rolls back just the automatic field and locks it, atomically."""
    for key in fields:
        version = persona.current(scope)
        values = persona.values(scope, permission, version)
        item = values.get(key)
        if not item or locked(persona, scope, key):
            continue
        row = origin(persona, scope, item[1])
        if not row or row["extractor"] != SCHEMA:
            continue
        del values[key]
        persona.db.execute(f"""UPDATE evolution_candidates SET status='invalid',version=version+1
            WHERE {SCOPE} AND extractor=? AND id IN
            (SELECT candidate_id FROM evolution_candidate_changes WHERE field_id=?) AND status='accepted'""",
            (*scope, SCHEMA, key))
        version = persona.write_version(scope, version, values, "rollback", restored=item[1]-1)
        change = dict(action="lock", field_id=key, locked=True, expected_persona_version=version)
        persona._control_locked(scope, permission, new_id(), change, digest(change))


def locked(persona, scope, key):
    return any(f["locked"] for f in persona.fields(scope) if f["id"] == key)


def propose(persona, scope, permission, lines, focus, data, proposal, now):
    from .persona import value_json
    key = proposal["field"]
    db = persona.db
    if locked(persona, scope, key) or db.execute("""
        SELECT 1 FROM evolution_candidates c JOIN evolution_candidate_changes d ON d.candidate_id=c.id
        WHERE (c.owner_id,c.character_id,d.field_id)=(?,?,?) AND c.status IN ('rejected','pending')
    """, (*scope, key)).fetchone():
        return
    support = [lines[i-1] for i in set(proposal["support"])]
    if not set(support).intersection(focus) or len({r.conversation for r in support}) < 2:
        return
    version = persona.current(scope)
    values = persona.values(scope, permission, version)
    old = values.get(key)
    prior = origin(persona, scope, old[1]) if old else None
    if old and (not prior or prior["extractor"] != SCHEMA or key not in SURFACE):
        return
    # The scan is transient. Free-form checks can mention uncited context.
    data = dict(data, refs=[r.ref() for r in support])
    meta = dict(data, support=[r.source for r in support], check="本轮未报告相反证据", until="来源失效或出现相反选择",
                anchor=proposal["anchor"], direction=proposal["value"])
    scene, value = proposal["scene"], proposal["value"]
    if key in SURFACE:
        if db.execute("""
            SELECT 1 FROM evolution_candidates c JOIN evolution_candidate_changes d ON c.id=d.candidate_id
            WHERE (c.owner_id,c.character_id,d.field_id,c.extractor)=(?,?,?,?)
              AND json_extract(c.reason,'$.day')=?
        """, (*scope, key, SCHEMA, data["day"])).fetchone():
            return
        level = 1
        if prior:
            previous = json.loads(prior["reason"])
            if (previous["direction"] != value or previous["level"] >= 2
                    or json.loads(old[0])["scene"] != scene
                    or not any(r.source not in previous["support"] for r in support if r in focus)):
                return
            level += previous["level"]
            meta["refs"] = list({r["source"]: r for r in previous["refs"] + data["refs"]}.values())
            meta["support"] = list(dict.fromkeys(previous["support"] + meta["support"]))
        meta.update(level=level)
        value = ("略微" if level == 1 else "通常") + SURFACE[key][value]
    else:
        days = {date.fromisoformat(r.day) for r in support}
        profile = persona.identity.get(scope[1])
        if (len(days) < 3 or (max(days)-min(days)).days < 7 or len({r.conversation for r in support}) < 3
                or proposal["anchor"] not in profile["description"]):
            return
    signature = digest([SCHEMA, key, sorted(meta["support"])])
    if db.execute("SELECT 1 FROM evolution_candidates WHERE signature=?", (signature,)).fetchone():
        return
    suggestion = value_json(dict(scene=scene, value=value))
    cid = insert(persona, scope, permission, key, suggestion, meta, signature, now, "pending")
    if key in SURFACE:
        persona.write_version(scope, version, dict(values, **{key: (suggestion, version+1)}), "auto", candidate=cid)
        db.execute("UPDATE evolution_candidates SET status='accepted',version=version+1 WHERE id=?", (cid,))
    return cid


def apply(persona, scope, permission, lines, focus, result, now):
    if persona.paused(scope):
        raise Rejected("automatic_unavailable")
    if result["corrections"]:
        brake(persona, scope, permission, result["corrections"])
    if "summary" not in result:
        return
    from .batch_memory import day
    latest = focus[0]
    data = dict(binding=latest.binding, profile=persona.identity.get(scope[1])["version"],
                refs=[latest.ref()], day=day(now))
    at = persona.db.execute("SELECT received_at FROM experience_sources WHERE source_event_id=?",
                            (latest.source,)).fetchone()[0]
    from .reply_status import summary
    observation = dict(data, at=at, conversation=latest.conversation, source=latest.source, day=latest.day,
                       summary=summary(latest.text, result["mood"]), mood=result["mood"], positive=result["positive"])
    insert(persona, scope, permission, "energy", "{}", observation,
           digest([OBSERVATION, latest.source]), now, "accepted")
    if not result["corrections"] and result.get("proposal"):
        return propose(persona, scope, permission, lines, focus, data, result["proposal"], now)


def observations(db, scope):
    rows = db.execute(f"""SELECT id,created_at,reason FROM evolution_candidates
        WHERE {SCOPE} AND extractor=? AND status='accepted' ORDER BY created_at DESC,rowid DESC""",
        (*scope, OBSERVATION))
    for cid, when, reason in rows:
        yield cid, when, json.loads(reason)


def affect(mood, age):
    if mood == "neutral" or age < 0 or age >= 7_200_000:
        return ""
    weight = 2 ** (-age / 1_800_000)
    return ("稍带" if weight <= .5 else "自然流露") + MOODS[mood]


def warmth(days):
    return ("称呼自然熟悉。开心时可借共同经历接梗，低落时先陪伴不逗趣。尊重边界，不盲从" if days >= 7 else
            "可以略熟络，尊重称呼习惯" if days >= 3 else "")


def retire_invalid(db, now):
    """Discard summaries and reasons on authority loss. Keep immutable version IDs for audit."""
    from .chapters import SCHEMA as CHAPTERS
    scopes = db.execute("""
        SELECT DISTINCT owner_id,character_id FROM evolution_candidates
        WHERE extractor IN (?,?,?) AND reason<>'{}'
    """, (SCHEMA, OBSERVATION, CHAPTERS)).fetchall()
    for pair in scopes:
        scope = tuple(pair)
        auth = active(db, scope)
        if not auth and db.execute(f"SELECT 1 FROM cognition_scopes WHERE {SCOPE} AND mode='paused'", scope).fetchone():
            continue
        rows = db.execute(f"""SELECT id,permission_version,reason,extractor FROM evolution_candidates
            WHERE {SCOPE} AND extractor IN (?,?,?) AND reason<>'{{}}'""",
            (*scope, SCHEMA, OBSERVATION, CHAPTERS)).fetchall()
        expired = []
        for cid, permission, raw, extractor in rows:
            data = json.loads(raw)
            if not auth or tuple(auth)[1:] != (permission, data["binding"], data["profile"]):
                expired.append((cid,))
                continue
            refs = data["refs"]
            live = live_sources(db, scope, auth, refs, now)
            if extractor == CHAPTERS:
                from .chapters import prune
                fixed = prune(data, live)
                if not fixed["groups"] and refs:
                    expired.append((cid,))
                    continue
            elif extractor == OBSERVATION and data["source"] in live:
                fixed = dict(data, refs=[r for r in refs if r["source"] == data["source"]])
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
                expired.append((cid,))
                continue
            if fixed != data:
                db.execute("UPDATE evolution_candidates SET reason=?,version=version+1 WHERE id=?",
                           (json.dumps(fixed), cid))
        db.executemany("""UPDATE evolution_candidates SET status='invalid',reason='{}',version=version+1
                          WHERE id=?""", expired)

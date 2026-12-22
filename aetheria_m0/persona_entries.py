"""Sparse entry revisions on the immutable Persona timeline. Evidence remains authoritative."""
import json

from .identity import Rejected
from .memory import digest

SCOPE = "(owner_id,character_id)=(?,?)"
DAILY = ("interest", "habit")


def pair(raw):
    from .evolution_contract import safe
    if (type(raw) is not dict or raw.keys() != {"scene", "value"}
            or any(type(raw[k]) is not str or not raw[k].strip() or not safe(raw[k], n)
                   for k, n in (("scene", 32), ("value", 320)))):
        raise Rejected("invalid_request")
    return json.dumps({k: v.strip() for k, v in raw.items()}, ensure_ascii=False, sort_keys=True)


def revisions(persona, scope, version):
    rows = persona.db.execute(f"""
        SELECT *, row_number() OVER (PARTITION BY entry_id ORDER BY version DESC) AS n
        FROM persona_entries WHERE {SCOPE} AND version<=? ORDER BY version DESC
    """, (*scope, version))
    return {r["entry_id"]: dict(r) for r in rows if r["n"] == 1}


def items(persona, scope, permission, version=None):
    version = version or persona.current(scope)
    for row in revisions(persona, scope, version).values():
        cid = row["candidate_id"]
        candidate = persona.candidate(scope, cid)
        if candidate["status"] != "accepted" or not persona.evidence_valid(scope, permission, cid):
            continue
        meta = json.loads(candidate["reason"])
        value = json.loads(row["value"])
        extra = {}
        if meta.get("axis"):
            from .organic import strength
            from .identity import now_ms
            confidence = strength(meta, getattr(persona, "clock", now_ms)())
            extra = dict(axis=meta["axis"], origin=meta["origin"], confidence=confidence,
                         excluded=[s["topic"] for s in meta["exceptions"]])
        yield dict(**extra, id=row["entry_id"], field_id=row["field_id"], candidate_id=cid, version=row["version"],
                   title=meta.get("title", value["scene"]), target=meta.get("target", ""),
                   domain=meta.get("domain", value["scene"]) if not row["manual"] else value["scene"],
                   locked=bool(row["locked"]), manual=bool(row["manual"]), pair=value,
                   state="withdrawn" if meta.get("suspended") else row["state"],
                   support=len(meta.get("samples", meta["refs"])), contrary=len(meta.get("contrasts", [])))


def append(persona, scope, row, version, **changes):
    r = dict(row, **changes)
    persona.db.execute("INSERT INTO persona_entries VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (*scope, r["entry_id"], version, r["candidate_id"], r["field_id"],
                        r["state"], r["locked"], r["manual"], r["value"]))
    persona.db.execute("INSERT OR IGNORE INTO persona_change_history VALUES (?,?,?,?)",
                       (*scope, version, r["field_id"]))


def accept(persona, scope, current, fields, candidate, automatic):
    meta = json.loads(candidate["reason"])
    version = persona.write_version(scope, current, fields, "auto" if automatic else "accept",
                                    candidate=candidate["id"])
    append(persona, scope, dict(entry_id=meta.get("entry", candidate["id"]), candidate_id=candidate["id"],
                               field_id=candidate["field_id"], state="active", locked=0,
                               manual=not automatic, value=candidate["edited_value"] or candidate["suggested_value"]),
           version)
    return version


def control(persona, scope, permission, change, current, fields):
    action = change["action"]
    extra = {"edit": {"value"}, "rollback": set(), "lock": {"locked"}}
    if (action not in extra or change.keys() != {"entry_id", "action", "expected_persona_version"} | extra[action]
            or type(change["entry_id"]) is not str):
        raise Rejected("invalid_request")
    key = change["entry_id"]
    row = revisions(persona, scope, current).get(key)
    if not row or not persona.evidence_valid(scope, permission, row["candidate_id"]):
        raise Rejected("evidence_unavailable")
    field = persona.writable(scope, row["field_id"])
    if field["locked"] or row["locked"] and action != "lock":
        raise Rejected("field_locked")
    changes, restored = {}, None
    if action == "rollback" and json.loads(persona.candidate(scope, row["candidate_id"])["reason"]).get("axis"):
        # Keep a durable refusal even if forgetting one constituent later
        # erases the revision metadata that backed the original gate.
        from . import care, evolution_ledger, organic
        meta = json.loads(persona.candidate(scope, row["candidate_id"])["reason"])
        if meta["axis"] in organic.SELF:
            auth = evolution_ledger.active(persona.db, scope)
            if not auth:
                raise Rejected("evidence_unavailable")
            sources = sorted(meta["support"])
            care.write(persona.db, (*scope, auth[0]), "withdraw/" + digest(sources), blocked_sources=sources)
        # Explicit retirement must not expose a prior automatic revision.
        restored = row["version"] - 1
        changes.update(state="withdrawn", locked=1)
    elif action == "lock":
        if type(change["locked"]) is not bool:
            raise Rejected("invalid_request")
        changes.update(locked=change["locked"])
    elif action == "edit":
        changes.update(value=pair(change["value"]), manual=1, state="active")
        persona.db.execute("""UPDATE evolution_candidates SET reason=json_remove(reason,'$.suspended'),
                              version=version+1 WHERE id=?""", (row["candidate_id"],))
    else:
        # Undo the last content change, skipping lock-only revisions.
        previous = persona.db.execute(f"""SELECT * FROM persona_entries WHERE {SCOPE}
            AND entry_id=? AND version<? AND (state,value,candidate_id)<>(?,?,?)
            ORDER BY version DESC LIMIT 1""",
            (*scope, key, row["version"], row["state"], row["value"], row["candidate_id"])).fetchone()
        if previous and persona.evidence_valid(scope, permission, previous["candidate_id"]):
            restored, row = previous["version"], dict(previous)
            changes.update(locked=0, manual=1)
        else:
            restored = row["version"] - 1
            changes.update(state="withdrawn", locked=1)
    version = persona.write_version(scope, current, fields, "rollback" if restored else "edit", restored=restored)
    append(persona, scope, row, version, **changes)
    return dict(version=version, entry_id=key, field_id=field["id"])


def restore(persona, scope, permission, current, target, version):
    old = revisions(persona, scope, target)
    locked = {r["id"] for r in persona.fields(scope) if r["locked"]}
    for key, row in revisions(persona, scope, current).items():
        if not persona.evidence_valid(scope, permission, row["candidate_id"]):
            continue
        prior = old.get(key)
        if prior == row:
            continue
        if row["locked"] or row["field_id"] in locked:
            raise Rejected("field_locked")
        if prior and persona.evidence_valid(scope, permission, prior["candidate_id"]):
            append(persona, scope, prior, version)
        else:
            append(persona, scope, row, version, state="withdrawn")


def identity(scope, field, scene, target, title):
    from .evolution_contract import SURFACE
    return digest([*scope, field, scene.removesuffix("时").strip(), target, "" if field in SURFACE else title])

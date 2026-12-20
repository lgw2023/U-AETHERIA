"""Fail-closed identity resolution over previously reviewed, individually shared facts."""
from . import batch_match, typed_memory
from .identity import Rejected
from .memory_policy import clean
from .reference_scope import ambiguous


def named(data):
    roles = [v for v in data.values() if isinstance(v, dict) and "external_id" in v]
    if len(roles) != 1:
        return
    role, = roles
    name = role["mention"]
    if not name or name not in data["quote"] or name not in data["content"]:
        return
    if data["kind"] == "relation":
        if not batch_match.relation_key(data):
            return
    elif (data["kind"] != "event" or data["actor"] != role or data["phase"] != "in_progress"
          or data.get("modality") != "asserted"):
        return
    if data.get("alias") and not all(data["alias"] in data[k] for k in ("quote", "content")):
        return
    return role


def history(driver, scope, permission, binding, data, rows):
    """Only share prior summaries with a matching receipt. Never send raw old messages or IDs."""
    role = named(data)
    if not role:
        return
    name = role["mention"]
    people = batch_match.identities(rows)
    person = batch_match.resolve_person(dict(data, actor=role), people, people)
    if (ambiguous(data["quote"], name, people) or
            (name in people or data.get("alias")) and not person):
        return
    prior = []
    for key, _, old, _ in rows:
        if not key:
            if any(isinstance(v, dict) and v.get("mention") in (name, data.get("alias"))
                   for v in old.values() if isinstance(v, dict) and "mention" in v):
                return
            continue
        if not person or person not in old.get("_people", {}).values():
            continue
        if len(prior) >= 24 or not clean(old["content"]) or not clean(old["quote"]):
            return
        if not driver.db.execute("""
            SELECT 1 FROM eligible_assisted_recall r JOIN memory_version_policy p USING(memory_id,version)
            WHERE (r.memory_id,r.version,r.permission_version,r.recipient,r.binding_hash)=(?,?,?,?,?)
            AND p.denied=0 AND p.chat_receipt=r.receipt AND p.category='people'
        """, (*key, permission, binding["chat_recipient"], binding["chat_binding"])).fetchone():
            return
        try:
            typed_memory.closure(driver.memory, scope, permission, *key, at=driver.clock(),
                                 receipt=(binding["chat_recipient"], binding["chat_binding"]))
        except Rejected:
            return
        prior.append((key, old["content"]))
    return tuple(prior)


def prepare(driver, scope, permission, binding, claims, proposals):
    if not any("identity" in c for c in claims):
        return {}
    ledger = batch_match.ledger(driver.memory, scope, permission, driver.clock())
    by_pos = {p[0]: p[2] for p in proposals}
    anchors = {}
    for claim in claims[:]:
        if "identity" not in claim:
            continue
        pos = claim["id"]
        rows = history(driver, scope, permission, binding, by_pos[pos], ledger)
        if rows is None:
            claims.remove(claim)
            continue
        claim["identity"] = [content for _, content in rows]
        anchors[pos] = rows
    return anchors


def bind(memory, scope, permission, command, now):
    data = command["typed"]["payload"]
    role = named(data)
    if not role:
        raise Rejected("subject_unresolved")
    name = role["mention"]
    rows = batch_match.ledger(memory, scope, permission, now)
    people = batch_match.identities(rows)
    person = batch_match.resolve_person(dict(data, actor=role), people, people)
    if person:
        for key, _, old, _ in rows:
            if key and (name, person) in typed_memory.labels(old, old.get("_people", {})):
                command["typed"]["parents"] = [dict(id=key[0], version=key[1], role="identity")]
                break
        else:
            raise Rejected("subject_unresolved")
    elif name in people or data.get("alias") or ambiguous(data["quote"], name, people):
        raise Rejected("subject_unresolved")
    command["typed"]["people"] = {role["external_id"]: person or "new"}

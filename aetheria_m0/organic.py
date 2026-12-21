"""Paired, grounded style evidence on the existing experience and Persona timeline."""
from datetime import date
import json

from . import evolution_ledger as ledger, persona_entries as entries, projection_gate
from .evidence_verifier import exact, record, require
from .evolution_contract import ACTIVITIES, SENSES, safe
from .memory import digest

SELF = {"taste", "stance"}
LABELS = dict(taste="独立审美", stance="自我边界", pace="对话节奏", wit="幽默张力",
              empathy="共情方式", rapport="长期默契", limit="明确界限", code="共同暗号")
DAY = 86_400_000


def adjacent(db, lines, target, cut):
    # Check adjacency against unfiltered chronology. Do not bridge hidden turns.
    if not target.reply or target.seq <= cut:
        return
    seq = db.execute("""SELECT max(seq) FROM conversation_history JOIN conversation_turns USING(operation) WHERE conversation_id=?
                        AND kind='user' AND seq<?""", (target.conversation, target.seq)).fetchone()[0]
    return next((r for r in lines if r.seq == seq and r.conversation == target.conversation
                 and r.reply and r.seq > cut), None)


def observe(cue, prior, latest):
    if not prior or not cue or not latest.reply:
        return
    try:
        exact(cue, "axis", "topic", "act", "why", "feedback", "kind")
        axis = cue["axis"]
        require(axis in LABELS and axis not in ("limit", "code"))
        own = axis in SELF
        require(cue["kind"] in (("choice",) if own else ("uptake", "friction")))
        for key, original, limit in (("topic", prior.text, 12), ("act", prior.reply, 60),
                                     ("why", prior.reply, 60), ("feedback", latest.text, 48)):
            if key == ("feedback" if own else "why"):
                require(cue[key] == "")
            else:
                phrase = cue[key]
                require(safe(phrase, limit) and len(phrase.strip()) >= 2 and phrase in original)
        require(cue["act"] not in prior.text and (not own or
                (cue["why"] not in prior.text and cue["why"] != cue["act"])))
        return dict(cue, day=prior.day, session=prior.conversation, refs=[prior.ref(), latest.ref()])
    except (KeyError, TypeError, ValueError):
        return


def trace(raw, kind, turn, latest):
    """Transport shape has already been checked. Never retry evidence."""
    data = record(raw, kind + "_v1")
    cue = data["trace"]
    if cue is None:
        return
    require(turn.reply and cue.pop("turn") == turn.seq)
    if kind == "resonance":
        observed = observe(dict(cue, why=""), turn, latest)
        require(observed and observed["axis"] not in SELF)
        return observed
    require(cue.get("activity") in ACTIVITIES and cue.get("sense") in SENSES)
    require(cue["axis"] in SELF and cue["act"] != cue["why"])
    for key, limit in (("topic", 12), ("act", 32), ("why", 48)):
        require(safe(cue[key], limit) and len(cue[key].strip()) >= 2)
    return dict(cue, kind="choice", feedback="", day=turn.day, session=turn.conversation,
                refs=[turn.ref()])


def unique(old, new):
    from .natural_recall import pairs
    if old["axis"] in SELF and len(new["refs"]) == 1:
        return (old.get("activity") in ACTIVITIES and new.get("activity") in ACTIVITIES
                and old["activity"] != new["activity"] and old["session"] != new["session"]
                and old["refs"][0]["source"] != new["refs"][0]["source"]
                and old["topic"] not in new["topic"] and new["topic"] not in old["topic"]
                and (old["act"], old["why"]) != (new["act"], new["why"]))
    if (old["session"] == new["session"] or old["day"] == new["day"] or
            old["topic"] in new["topic"] or new["topic"] in old["topic"]):
        return False
    for key in ("act", "why" if old["axis"] in SELF else "feedback"):
        a, b = pairs(old[key]), pairs(new[key])
        if old[key] == new[key] or len(a & b) / max(1, len(a | b)) >= .65:
            return False
    return True


def distinct(samples):
    domains, sessions = set(), set()
    for sample in samples:
        activity = sample.get("activity")
        if activity in domains or sample["session"] in sessions:
            continue
        domains.add(activity)
        sessions.add(sample["session"])
        yield sample


def representatives(samples):
    """Prefer one per sense, preserving early witnesses on ties."""
    senses, first, extra = set(), [], []
    for sample in distinct(samples):
        sense = sample.get("sense")
        (extra if sense in senses else first).append(sample)
        senses.add(sense)
    return (first + extra)[:3]


def identity(scope, axis, target=""):
    return digest(["organic_v1", *scope, axis, target])


def current(persona, scope, axis, target=""):
    key = identity(scope, axis, target)
    row = entries.revisions(persona, scope, persona.current(scope)).get(key)
    if row:
        c = persona.candidate(scope, row["candidate_id"])
        if (c["status"] != "accepted" or row["locked"] or row["manual"] or row["state"] != "active"):
            return False
        return json.loads(c["reason"])


def match(persona, scope, cue, now):
    """One possible comparison, never a sequence of searches through older claims."""
    if not cue:
        return
    axis = cue["axis"]
    db = persona.db
    if ledger.locked(persona, scope, field(axis)):
        return
    previous = current(persona, scope, axis)
    if previous is False:
        return
    conflict = cue["kind"] == "friction"
    if not previous and conflict:
        return
    auth = ledger.active(db, scope)
    blocked = projection_gate.denied(db, scope)

    def usable(refs):
        return projection_gate.permits(blocked, refs) and ledger.eligible(db, scope, auth, refs, now)

    if not auth or not usable(cue["refs"]):
        return
    if previous:
        if not usable(previous["refs"]) or previous["profile"] != auth[3]:
            return
        past = previous["samples"]
        if not conflict and not all(unique(r, cue) for r in past):
            return
        old = past[0] if axis in SELF else past[-1]
    else:
        old = next((s for _, at, d in ledger.observations(db, scope)
                    if 0 <= now-at < 90*DAY and d["binding"] == auth[2] and d["profile"] == auth[3]
                    and (s := d.get("choice" if axis in SELF else "resonance") or d.get("interaction")) and s["axis"] == axis and s["kind"] != "friction"
                    and unique(s, cue) and usable(s["refs"])), None)
        if not old:
            return
    # Re-read only the approved exchange. Reviewer sees the user's actual
    # response too, so politeness or a prompted answer cannot earn credit.
    refs = (previous or old)["refs"] + cue["refs"]
    texts = ledger.live_originals(db, scope, auth, refs, now)

    def sample(s):
        ref = s["refs"][0]
        from .continuity import SQL, checksum
        row = db.execute(SQL + " AND x.source_event_id=?", (*scope, *auth[:3], now, now, ref["source"])).fetchone()
        require(row and row["dialogue"] and checksum(row["reply"]) == ref.get("reply_hash"))
        entry = dict(user=texts[ref["source"]], assistant=row["reply"],
                     **{k: s[k] for k in ("topic", "act", "why", "feedback", "kind")})
        if s["axis"] not in SELF:
            entry["next_user"] = texts[s["refs"][1]["source"]]
        return entry

    data = dict(axis=axis, before=sample(old), after=sample(cue))
    if previous and axis in SELF:
        row = entries.revisions(persona, scope, persona.current(scope))[previous["entry"]]
        data.update(principle=json.loads(row["value"])["value"], topics=[s["topic"] for s in past])
    return data, refs, previous, old


def verdict(raw):
    data = record(raw, "organic_v1")
    exact(data, "schema", "verdict", "scene", "direction")
    if data["verdict"] == "support":
        require(safe(data["scene"], 16) and safe(data["direction"], 40))
    else:
        require(data["verdict"] in ("counter", "unrelated") and not data["scene"] and not data["direction"])
    return data


def field(axis):
    # Learned situational styles never overwrite review-only core identity fields.
    return "expression_style" if axis in SELF or axis == "pace" else "interaction_preference"


def strength(data, now):
    if data["axis"] in ("limit", "code"):
        return 1.
    age = max(0, now-data["confirmed"]) / DAY
    n = len(list(distinct(data["samples"]))) if data["axis"] in SELF else len(data["samples"])
    return round(n / (n+1+2*len(data["exceptions"])) * .5 ** (age / 60), 3)


def publish(persona, scope, permission, axis, value, scene, samples, exceptions, now, confirmed, target=""):
    db = persona.db
    auth = ledger.active(db, scope)
    refs = list({r["source"]: r for s in samples+exceptions for r in s["refs"]}.values())
    if (not auth or persona.paused(scope) or auth[1] != permission or ledger.locked(persona, scope, field(axis))
            or current(persona, scope, axis, target) is False
            or not projection_gate.permits(projection_gate.denied(db, scope), refs)
            or not ledger.eligible(db, scope, auth, refs, now)):
        return
    key = identity(scope, axis, target)
    signature = digest([key, refs])
    if db.execute("SELECT 1 FROM evolution_candidates WHERE signature=?", (signature,)).fetchone():
        return
    days = {date.fromisoformat(s["day"]) for s in samples}
    meta = dict(binding=auth[2], profile=auth[3], entry=key, title=LABELS[axis], axis=axis,
                origin="self" if axis in SELF else "owner" if axis == "limit" else "shared",
                target=target, domain=scene, refs=refs, support=[r["source"] for r in refs],
                samples=samples, exceptions=exceptions, days=len(days), span=(max(days)-min(days)).days,
                confirmed=confirmed, contrasts=[s["refs"][-1] for s in exceptions],
                check="逐对核实来源与反馈", until="来源失效、明确纠偏或长期缺证", level=2)
    version = persona.current(scope)
    pair = entries.pair(dict(scene=scene, value=value))
    cid = ledger.insert(persona, scope, permission, field(axis), pair, meta, signature, now, "pending")
    entries.accept(persona, scope, version, persona.values(scope, permission, version),
                   persona.candidate(scope, cid), True)
    db.execute("UPDATE evolution_candidates SET status='accepted',version=version+1 WHERE id=?", (cid,))
    return cid


def settle(persona, scope, permission, cue, job, decision, now):
    if not job or not decision or decision["verdict"] == "unrelated":
        return
    _, _, previous, old = job
    axis = cue["axis"]
    if previous != current(persona, scope, axis):
        return
    samples = previous["samples"] if previous else [old]
    exceptions = previous["exceptions"] if previous else []
    if previous and (decision["verdict"] == "counter" or axis in SELF):
        # Support adds a witness to the established cross-domain principle.
        # A pairwise verdict has no authority to redefine it.
        row = entries.revisions(persona, scope, persona.current(scope))[previous["entry"]]
        pair = json.loads(row["value"])
    else:
        pair = dict(value=decision.get("direction"), scene=decision.get("scene"))
    if decision["verdict"] == "counter":
        if not previous or any(r["topic"] == cue["topic"] for r in exceptions):
            return
        return publish(persona, scope, permission, axis, pair["value"], pair["scene"], samples,
                       exceptions+[cue], now, previous["confirmed"])
    if cue["kind"] != "friction" and len(samples) < 12:
        return publish(persona, scope, permission, axis, pair["value"], pair["scene"],
                       samples+[cue], exceptions, now, now)


def explicit(persona, scope, permission, result, line, now):
    """Owner-set limits and explicit shared tokens are controls, never votes."""
    from .evolution_contract import signals
    try:
        signal = signals(result["signals"], line.text)
    except (TypeError, KeyError, ValueError):
        return
    for k, axis in (("boundary", "limit"), ("code", "code")):
        text = signal[k]
        if text and current(persona, scope, axis, text) is None:
            publish(persona, scope, permission, axis, text, LABELS[axis],
                    [dict(day=line.day, refs=[line.ref()])], [], now, now, text)

"""Minimal natural-chat guidance. A separate purpose receipt protects both direct and quoted use."""
import json

from . import chapters, continuity, evolution_ledger as ledger
from .evolution_contract import SURFACE
from .memory import digest


def scene_hint(scene, value):
    return f"{scene.removesuffix('时')}时，{value}"


def live(store, scope, receipt, now):
    auth = ledger.active(store.db, scope[:2])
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


def project(store, request, now, opening, *, off_scene=None, scores=None, conflicts=()):
    db, persona = store.db, store.persona
    scope = request.scope[:2]
    auth = ledger.active(db, scope)
    if (not auth or auth[0] != request.scope[2] or persona.paused(scope)
            or continuity.grant(store, request) != (auth[1], auth[2])):
        return
    version = persona.current(scope)
    hints, refs, summaries = [], {}, {}
    pending = db.execute("""SELECT 1 FROM memory_inbox n JOIN continuous_grants g ON g.id=n.grant_id
                            WHERE g.binding_hash=? AND n.state IN ('pending','running') LIMIT 1""", (auth[2],)).fetchone()

    # Keep only in this projection. Never put originals in a receipt or in
    # the independent proactive channel.
    originals = {}

    def include(data):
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

    deep = False
    traits = []
    for field, (raw, origin) in persona.values(scope, auth[1], version).items():
        candidate = ledger.origin(persona, scope, origin)
        if not candidate or candidate["extractor"] != ledger.SCHEMA or (pending and field in SURFACE):
            continue
        meta = json.loads(candidate["reason"])
        if meta.get("chapter") and not chapters.consent(db, scope, auth[2]):
            continue
        if meta.get("suspended"):
            continue
        item = json.loads(raw)
        if field in SURFACE or field in ("habit", "interest"):
            # A shared style word or a similar activity is insufficient. Omit
            # the trait and its receipt entirely without the reviewed scene.
            scene = item["scene"].removesuffix("时").strip()
            if len(scene) < 2 or scene not in (request.user_input or ""):
                continue
        if not any(k in str(item) for k in conflicts) and include(meta):
            traits.append([candidate["id"], candidate["version"]])
            deep |= bool(meta.get("chapter"))
            hints.append(scene_hint(item["scene"], item["value"]))
    # Never export the archive to the separate proactive purpose.
    if off_scene is None:
        off_scene = set()
    archive = chapters.project(db, scope, request.user_input, include, originals, off_scene, scores, conflicts) if request.user_input else []
    days, mood_seen = set(), False
    for _, _, data in ledger.observations(db, scope):
        conversation = data["conversation"]
        summary = (conversation != auth[0] and len(summaries) < (4 if opening else 2) and conversation not in summaries
                   and not any(k in data["summary"] for k in conflicts)
                   and not any(r["source"] in off_scene for r in data["refs"]))
        warm = data["positive"] and len(days) < 7 and data["day"] not in days
        if mood_seen and not summary and not warm:
            continue
        if not include(data):
            continue
        if summary:
            summaries[conversation] = data
        if warm:
            days.add(data["day"])
        if not mood_seen:
            mood_seen = True
            if tone := ledger.affect(data["mood"], now-data["at"]):
                hints.append(tone)
        if len(days) == 7 and len(summaries) == (4 if opening else 2):
            break
    if tone := ledger.warmth(len(days)):
        hints.append(tone)
    if hints or summaries or archive:
        payload = dict(tone=hints, recent=[dict(day=d["day"], summary=d["summary"]) for d in summaries.values()])
        if archive:
            payload["archive"] = archive
        receipt = dict(authority=list(auth), traits=traits, version=version, sources=list(refs.values()),
                       proof=digest([payload, list(refs)]))
        if archive or deep:
            receipt["chapterApproval"] = chapters.approval(auth[2])
        return payload, receipt

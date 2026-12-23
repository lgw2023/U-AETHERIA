"""Shared revocations in addition to each channel's own positive grant."""
from . import recall_timing
from pathlib import Path

SQL = Path(__file__).with_suffix(".sql").read_text()


@recall_timing.measured("invalidation")
def denied(db, scope):
    return frozenset(row[0] for row in db.execute(SQL, scope[:2]))


def permits(blocked, refs):
    return all(ref["source"] not in blocked for ref in refs)


def memory(blocked, ref):
    return all(e["source_event_id"] not in blocked
               for linked in (ref, *ref.get("progress_sources", ()))
               for e in linked.get("evidence", ()))


def live(blocked, manifest):
    included = manifest.get("included_refs", {})
    return (all(blocked.isdisjoint(r.get("experience_refs", ())) for r in included.get("conversation", ()))
            and all(memory(blocked, r) for r in included.get("memory", ()))
            and permits(blocked, manifest.get("episode_sources", ()))
            and permits(blocked, manifest.get("care_sources", ()))
            and all(permits(blocked, r["sources"]) for r in manifest.get("growth_sources", ())))


def withdraw(db, scope, correction, witnesses, *, tokens=(), now=None):
    """Only opaque source ids. A veto must outlive erasure of candidate metadata."""
    from . import care
    from .memory import digest
    from . import evolution_ledger as ledger
    roots = set(witnesses)
    sources = lineage(db, scope, roots)
    # Only previously authorized, ordinary exchanges. Materialize derived
    # refusals as IDs so every downstream lane sees the same exclusion.
    auth = ledger.active(db, scope[:2])
    ordinary = set()
    if auth and tokens and now is not None:
        from .continuity import SQL, ordinary as allowed, allowed_pair
        rows = db.execute(SQL + " AND original.binding_hash=g.binding_hash",
                          (*scope[:2], *auth[:3], now, now))
        for row in rows:
            if (not row["source_hash"] or not allowed(row["content"], row["source_hash"])
                    or row["dialogue"] and not allowed_pair(row)):
                continue
            event = row["source_event_id"]
            if any(t and (t in row["content"] or row["dialogue"] and t in row["reply"]) for t in tokens):
                sources.add(event)
            # The extractor can classify the same practice as a second
            # candidate. Both echoes and primaries remain directly denied.
            if event in sources and event != correction.source:
                ordinary.add(event)
    sources = sorted({correction.source, *sources})
    care.write(db, (*scope[:2], correction.conversation), "withdraw/" + digest(sources),
               blocked_sources=sources, background_only=sorted(ordinary))


def repeated(text, correction, lines):
    """Find verbatim snippets in two distinct, earlier sessions. These are
    provisional review targets only. No local match can authorize a veto.
    """
    prior = [r for r in lines if r.seq < correction.seq]
    if not text or text not in correction.text or len({r.conversation for r in prior}) < 2:
        return
    groups = {}
    for i in range(len(text)-3):
        token = text[i:i+4]
        if not token.isalnum():
            continue
        hits = [r for r in prior if token in r.text]
        if len({r.conversation for r in hits}) < 2:
            continue
        while i + len(token) < len(text) and len(token) < 32:
            extended = text[i:i+len(token)+1]
            if not extended.isalnum() or not all(extended in r.text for r in hits):
                break
            token = extended
        key = frozenset(r.source for r in hits)
        if len(token) > len(groups.get(key, "")):
            groups[key] = token
    for sources, token in groups.items():
        yield token, sources


def prior_witnesses(boundary, correction, lines):
    return {source for _, refs in repeated(boundary, correction, lines) for source in refs}


def active_targets(db, scope, permission, lines, correction, now):
    """Only current, authorized primary evidence can create a one-window slot."""
    by_source = {r.source: r for r in lines if r.seq < correction.seq}
    if not by_source:
        return
    rows = db.execute("""
        SELECT DISTINCT l.memory_id,l.version,e.source_event_id,b.stance
        FROM memory_source_links l JOIN memory_evidence e ON e.id=l.evidence_id
        JOIN memory_batch_items b ON b.evidence_id=e.id AND b.decision<>'duplicate'
        JOIN memory_candidates c ON c.id=b.candidate_id AND c.memory_id=l.memory_id
        JOIN memory_versions v ON (v.memory_id,v.version)=(l.memory_id,l.version)
        JOIN memory_version_policy p ON (p.memory_id,p.version)=(v.memory_id,v.version)
        WHERE (l.owner_id,l.character_id,v.permission_version)=(?,?,?)
          AND c.status='accepted' AND v.status='active' AND v.sensitivity='ordinary'
          AND NOT p.denied AND b.stance IN ('habit','like','dislike')
          AND v.valid_from<=? AND (v.valid_until IS NULL OR v.valid_until>?)
          AND NOT EXISTS (SELECT 1 FROM memory_invalidations i
                          WHERE i.memory_id=l.memory_id AND i.version=l.version)
        """, (*scope[:2], permission, now, now))
    for mid, version, source, stance in rows:
        line = by_source.get(source)
        if not line:
            continue
        from difflib import SequenceMatcher
        match = SequenceMatcher(None, line.text, correction.text, autojunk=False).find_longest_match()
        token = line.text[match.a:match.a+match.size].strip()
        if 3 <= len(token) <= 48:
            yield token, source, mid, version, stance


def lineage(db, scope, sources):
    """Trace duplicates by version or sibling candidate, even if not recallable."""
    import json
    return set(sources).union(row[0] for row in db.execute("""
        WITH roots AS (
            SELECT l.memory_id,l.version,b.candidate_id
            FROM memory_evidence e JOIN memory_source_links l ON l.evidence_id=e.id
            JOIN memory_batch_items b ON b.evidence_id=e.id
            JOIN memory_candidates c ON c.id=b.candidate_id AND c.memory_id=l.memory_id
            WHERE (e.owner_id,e.character_id)=(?,?)
              AND e.source_event_id IN (SELECT value FROM json_each(?))
        )
        SELECT e.source_event_id FROM roots r JOIN memory_batch_items d
          ON d.decision='duplicate' AND ((d.memory_id,d.version)=(r.memory_id,r.version)
                                       OR d.candidate_id=r.candidate_id)
        JOIN memory_evidence e ON e.id=d.evidence_id
        WHERE (e.owner_id,e.character_id)=(?,?)
        """, (*scope[:2], json.dumps(list(sources)), *scope[:2])))


def ordinary_background(store, scope, manifest, blocked, now):
    """A correction receipt never overrides hard erasure or a locked source."""
    import json
    from . import evolution_ledger as ledger
    db = store.db
    rows = db.execute("""SELECT result FROM proactive_receipts
        WHERE owner_id=? AND character_id=? AND request_key LIKE 'm4/'||?||'/withdraw/%'""",
        (*scope[:2], scope[1]))
    soft = {s for row in rows for s in json.loads(row[0]).get("background_only", ())}
    soft.intersection_update(blocked)
    if not soft:
        return frozenset()
    # Original loss (including policy, suppressed memory and sensitive data)
    # dominates the correction, even when the original has both markers.
    auth = ledger.active(db, scope[:2])
    if not auth or auth[0] != scope[2]:
        return frozenset()
    refs = {r["source"]: r for g in manifest.get("growth_sources", ()) for r in g["sources"]
            if r["source"] in soft}
    for ref in manifest.get("episode_sources", ()):
        if ref["source"] in soft:
            prior = refs.get(ref["source"])
            if prior and (prior["hash"] != ref["hash"] or prior["binding"] != ref["binding"]
                          or prior.get("reply_hash", ref.get("reply_hash")) != ref.get("reply_hash")):
                return frozenset()
            refs[ref["source"]] = ref
    return ledger.live_sources(db, scope[:2], auth, list(refs.values()), now)

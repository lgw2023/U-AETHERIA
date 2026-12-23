"""Ephemeral natural chat retrieval. SQL and final admission stay on the Core loop."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
import sqlite3
import time
from threading import Event

from . import recall_timing
from . import natural_recall, typed_memory
from .identity import Rejected, valid_id
from .live import route_memory_enabled
from .schema_v2 import NATURAL_CHAT
from .local_intent import Candidate, rank_admitted
from .memory import VISIBILITY, digest
from .memory_embedding import DIM, MODEL, VOCAB_SHA256, Encoder
from .memory_relevance import current_only, MAX_ELIGIBLE, VM_BUDGET
from .turn_privacy import private, sensitive_turn

DEADLINE = 0.135  # Leave scheduling headroom below the 150ms foreground ceiling.
PAGE = min(32, MAX_ELIGIBLE)
END = 2**63


@contextmanager
def bounded(db, until=None):
    steps = 0

    def interrupt():
        nonlocal steps
        steps += 1000
        return steps >= VM_BUDGET or (until is not None and time.monotonic() >= until)

    db.set_progress_handler(interrupt, 1000)
    try:
        yield
    finally:
        db.set_progress_handler(None, 0)


def epoch(db):
    row = db.execute("SELECT epoch FROM memory_recall_epoch WHERE singleton=1").fetchone()
    if not row or type(row[0]) is not int or row[0] < 0:
        raise Rejected("invalid_recall_epoch")
    return row[0]


@recall_timing.measured("authority")
def authority(store, request):
    scope = request.scope
    if (
        not store.memory.typed
        or not route_memory_enabled(request.route)
        or request.route.get("reply_schema") != NATURAL_CHAT
        or request.route.get("role_schema") != "semantic_roles_v1"
        or current_only(request.user_input)
        or sensitive_turn(request.user_input)
    ):
        raise Rejected("not_applicable")
    _, policy = store.cognitive.live_permission(scope, request.recipient, request.route)
    binding = store.cognitive.recall_binding(scope)
    if not binding:
        raise Rejected("no_binding")
    chat = store.conversations.get(scope)
    return Access(
        scope,
        policy["permission_version"],
        policy["subject_actor_id"],
        (digest(asdict(request.recipient)), binding),
        chat["version"],
        chat["context_generation"],
        store.db.execute("PRAGMA data_version").fetchone()[0],
        epoch(store.db),
        id(store),
        digest(request.route),
    )


@dataclass(frozen=True)
class GateAccess:
    scope: tuple
    permission: int
    actor: str
    receipt: tuple


@dataclass(frozen=True)
class Access(GateAccess):
    version: int
    generation: int
    external: int
    epoch: int
    ledger: int
    route: str


PAGE_KEYS = """
SELECT i.id,v.version,i.topic FROM memory_items i INDEXED BY recall_page
JOIN memory_versions v INDEXED BY recall_active ON v.memory_id=i.id
WHERE (i.owner_id,i.character_id)=(?,?) AND i.id>? AND i.topic GLOB 'm2.*'
 AND (v.owner_id,v.character_id)=(i.owner_id,i.character_id) AND v.status='active'
ORDER BY i.id LIMIT ?
"""

NATURAL_PAGE_KEYS = """
SELECT i.id,v.version,i.topic,{category} FROM memory_items i
JOIN memory_versions v INDEXED BY recall_active ON v.memory_id=i.id
{policy}
WHERE (i.owner_id,i.character_id)=(?,?) AND i.id>?
 AND (i.topic GLOB 'm2.*' OR (i.memory_type='fact' AND i.topic NOT GLOB 'observation.*'))
 AND (v.owner_id,v.character_id)=(i.owner_id,i.character_id) AND v.status='active'
ORDER BY i.id LIMIT ?
"""

# Manual facts retain the existing route grant. Assisted versions additionally
# need the exact active receipt. Do not touch content before the gate passes.
# SQLite 3.51.0 can reject a row-value comparison on the nullable view
# in this LEFT JOIN. Keep all three receipt predicates in ON.
FACT_GATE = """
SELECT w.memory_id,w.version,i.topic,v.valid_from,v.valid_until,ar.receipt
FROM wanted w JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
JOIN memory_items i ON (i.owner_id,i.character_id,i.id)=(w.owner_id,w.character_id,w.memory_id)
LEFT JOIN assisted_versions av USING(owner_id,character_id,memory_id,version)
LEFT JOIN eligible_assisted_recall ar ON (ar.memory_id,ar.version)=(av.memory_id,av.version)
 AND ar.recipient=? AND ar.binding_hash=? AND ar.permission_version=?
WHERE i.visibility_scope=? AND i.subject_actor_id=? AND i.memory_type='fact'
 AND i.topic NOT GLOB 'm2.*' AND i.topic NOT GLOB 'observation.*'
 AND v.status='active' AND v.sensitivity='ordinary' AND v.permission_version=?
 AND (av.memory_id IS NULL OR ar.receipt IS NOT NULL)
 AND NOT EXISTS (SELECT 1 FROM memory_invalidations z WHERE (z.memory_id,z.version)=(w.memory_id,w.version))
 AND NOT EXISTS (SELECT 1 FROM memory_tombstones t JOIN memory_items f ON f.id=t.memory_id
                 WHERE (f.owner_id,f.character_id,f.subject_actor_id,f.topic)=
                       (i.owner_id,i.character_id,i.subject_actor_id,i.topic))
 AND EXISTS (SELECT 1 FROM memory_source_links l WHERE (l.memory_id,l.version)=(w.memory_id,w.version))
 AND NOT EXISTS (
    SELECT 1 FROM memory_source_links l JOIN memory_evidence e ON e.id=l.evidence_id
    JOIN experience_sources x USING(owner_id,character_id,source_event_id)
    JOIN conversations c ON c.id=x.conversation_id JOIN conversation_turns q USING(operation)
    JOIN turns t USING(operation)
    WHERE (l.memory_id,l.version)=(w.memory_id,w.version)
    AND ((e.permission_version,x.actor_id)<>(v.permission_version,i.subject_actor_id)
         OR c.state<>'active' OR q.withdrawn_at IS NOT NULL OR t.state<>'completed'
         OR q.context_generation<>c.context_generation
         OR EXISTS (SELECT 1 FROM memory_suppressed_turns z WHERE z.operation=x.operation)))
"""


def facts(db, access, keys, now, boundaries):
    args = (*access.receipt, access.permission, VISIBILITY, access.actor, access.permission)
    allowed = {}
    for mid, version, topic, start, end, receipt in batch(db, access, keys, FACT_GATE, args):
        if start > now:
            boundaries.append(start)
        elif end is None or end > now:
            if end is not None:
                boundaries.append(end)
            allowed[mid, version] = topic, end, receipt
    if not allowed:
        return
    for mid, version, body in batch(db, access, allowed, """
        SELECT w.memory_id,w.version,v.content FROM wanted w
        JOIN memory_versions v USING(owner_id,character_id,memory_id,version) ORDER BY w.memory_id
    """):
        topic, end, receipt = allowed[mid, version]
        item = Candidate(mid, version, body)
        proof = digest([mid, version, topic, body, end, receipt])
        yield Entry(item, bytes.fromhex(proof), (), None, natural_recall.Fields(topic=topic)), end, receipt


def project_fact(store, access, entry, now):
    key = entry.item.memory_id, entry.item.version
    current = next(facts(store.db, access, [key], now, []), None)
    if not current or current[0] != entry:
        raise Rejected("stale_fact")
    evidence = store.memory.evidence(access.scope[:2], memory=key[0], version=key[1], limit=9)
    if not evidence:
        raise Rejected("missing_evidence")
    ref = dict(memory_id=key[0], version=key[1], type="fact", subject_actor_id=access.actor,
               fact_proof=entry.proof.hex(),
               content_sha256=sha256(entry.item.content.encode()).hexdigest(), valid_until=current[1],
               evidence=[dict(evidence_id=r["evidence_id"], source_event_id=r["source_event_id"])
                         for r in evidence[:8]], more_evidence=len(evidence) > 8)
    if current[2] is not None:
        ref["recall_receipt"] = current[2]
    return dict(type="fact", content=entry.item.content), ref


# Read only keys, receipts and time bounds here. No summary, qualifier or
# source text can be requested until every dependency passes this gate.
GATE = """
SELECT w.memory_id,w.version,ar.receipt,v.valid_from,v.valid_until,
 CASE WHEN d.time_quote_ref='plan_day' THEN NULL ELSE d.valid_at END,d.invalid_at,
 {bounds},x.operation,{source_hash},x.source_event_id,e.id,b.parent_memory_id,b.parent_version
FROM wanted w JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
JOIN memory_items i ON (i.owner_id,i.character_id,i.id)=(w.owner_id,w.character_id,w.memory_id)
JOIN {table} d USING(owner_id,character_id,memory_id,version)
JOIN assisted_versions av USING(owner_id,character_id,memory_id,version)
JOIN assisted_recall ar USING(memory_id,version)
JOIN memory_source_links l USING(owner_id,character_id,memory_id,version)
JOIN memory_evidence e ON (e.owner_id,e.character_id,e.id)=(l.owner_id,l.character_id,l.evidence_id)
JOIN experience_sources x USING(owner_id,character_id,source_event_id)
JOIN conversations c ON c.id=x.conversation_id JOIN conversation_turns q USING(operation)
JOIN turns t USING(operation)
{provenance}
LEFT JOIN memory_dependencies b ON (b.owner_id,b.character_id,b.memory_id,b.version)=
                                   (w.owner_id,w.character_id,w.memory_id,w.version)
WHERE i.visibility_scope=? AND i.subject_actor_id=? AND i.memory_type='summary' AND i.topic GLOB ?
 AND v.status='active' AND v.sensitivity='ordinary' AND v.permission_version=?
 AND (ar.recipient,ar.binding_hash,ar.permission_version,ar.enabled)=(?,?,?,1)
 AND d.modality IN ('asserted','planned','corrected') AND d.source_evidence_id=e.id
 AND NOT EXISTS (SELECT 1 FROM memory_tombstones t WHERE t.memory_id=w.memory_id)
 AND NOT EXISTS (SELECT 1 FROM memory_invalidations z WHERE (z.memory_id,z.version)=(w.memory_id,w.version))
 AND NOT EXISTS (SELECT 1 FROM memory_source_links z WHERE (z.memory_id,z.version)=(w.memory_id,w.version)
                 AND z.evidence_id<>e.id)
 AND (e.permission_version,x.actor_id)=(?,?)
 AND c.state='active' AND q.withdrawn_at IS NULL AND t.state='completed'
 AND q.context_generation=c.context_generation
 AND {valid_source}
 AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns s
                 WHERE (s.owner_id,s.character_id,s.operation)=(x.owner_id,x.character_id,x.operation))
"""

BODY = """
SELECT w.memory_id,w.version,h.content,o.input,v.content,d.qualifiers
FROM wanted w JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
JOIN {table} d USING(owner_id,character_id,memory_id,version)
JOIN memory_evidence e ON e.id=d.source_evidence_id
JOIN experience_sources x USING(owner_id,character_id,source_event_id)
JOIN conversation_history h ON h.seq=x.history_seq JOIN operations o ON o.id=x.operation
WHERE h.kind='user'
"""


def batch(db, access, keys, sql, extra=()):
    if not 0 < len(keys) <= PAGE:
        raise Rejected("invalid_page")
    values = ",".join(["(?,?,?,?)"] * len(keys))
    args = [value for key in keys for value in (*access.scope[:2], *key)]
    return db.execute(
        f"WITH wanted(owner_id,character_id,memory_id,version) AS (VALUES {values}) " + sql,
        (*args, *extra),
    )


@recall_timing.measured("sqlite")
def gate(db, access, keys, kind, now, boundaries):
    p, table = access.permission, typed_memory.TABLE[kind]
    bounds = "d.due_until,d.state" if kind == "open_loop" else "NULL,NULL"
    args = (VISIBILITY, access.actor, f"m2.{kind}.*", p, *access.receipt, p, p, access.actor)
    nodes = {}
    joins, valid, source_hash = typed_memory.provenance(True)
    for row in batch(db, access, keys, GATE.format(table=table, bounds=bounds, provenance=joins,
                                                  valid_source=valid, source_hash=source_hash), args):
        key = row[0], row[1]
        if row[8] not in (None, "open", "deferred"):
            continue
        start = max(row[3], row[5] or 0)
        end = min(v for v in (row[4], row[6], row[7], END) if v is not None)
        if start > now:
            boundaries.append(start)
        if start <= now < end:
            node = nodes.setdefault(key, (row[2], end, table, tuple(row[9:13]), []))
            if row[13] is not None:
                node[-1].append((row[13], row[14]))
    return nodes


def graph(db, access, key, now, boundaries, cache):
    nodes, heights = {}, {}

    def walk(k, depth, path):
        if depth > 8 or k in path or (k not in nodes and len(nodes) >= 32):
            raise Rejected("invalid_graph")
        if k in heights:
            if depth + heights[k] - 1 > 8:
                raise Rejected("invalid_graph")
            return heights[k]
        if not valid_id(k[0]) or type(k[1]) is not int:
            raise Rejected("invalid_version")
        if k not in cache:
            item = db.execute(
                "SELECT topic FROM memory_items WHERE (owner_id,character_id,id)=(?,?,?) AND topic GLOB 'm2.*'",
                (*access.scope[:2], k[0]),
            ).fetchone()
            if item:
                cache.update(gate(db, access, [k], item[0].split(".")[1], now, boundaries))
        if not cache.get(k):
            raise Rejected("unavailable")
        nodes[k] = cache[k]
        heights[k] = 1 + max((walk(parent, depth + 1, path | {k}) for parent in nodes[k][-1]), default=0)
        return heights[k]

    walk(key, 1, set())
    return nodes


def fact_current(store, access, ref, now):
    key = ref["memory_id"], ref["version"]
    current = next(facts(store.db, access, [key], now, []), None)
    return bool(current and current[0].proof.hex() == ref["fact_proof"]
                and sha256(current[0].item.content.encode()).hexdigest() == ref["content_sha256"]
                and current[1:] == (ref["valid_until"], ref.get("recall_receipt")))


def witness_current(store, access, ref, now):
    """Check the complete metadata graph before reading any quoted text."""
    key = ref["memory_id"], ref["version"]
    sources = [ref, *ref["progress_sources"]]
    frozen = {(r["memory_id"], r["version"]): r["recall_receipt"] for r in sources}
    if not all(access.receipt) or len(frozen) != len(sources):
        return False
    try:
        nodes = graph(store.db, access, key, now, [], {})
        if frozen != {k: node[0] for k, node in nodes.items()}:
            return False
        end = min(node[1] for node in nodes.values())
        if ref["valid_until"] != (None if end == END else end):
            return False
        details = typed_memory.closure(store.memory, access.scope[:2], access.permission, *key, at=now)
        return (frozen.keys() == details.keys()
                and sha256(details[key]["payload"]["content"].encode()).hexdigest() == ref["content_sha256"])
    except Rejected:
        return False


@recall_timing.measured("sqlite")
def bodies(db, access, nodes):
    groups, results = {}, {}
    for k, node in nodes.items():
        groups.setdefault(node[2], []).append(k)
    for table, keys in groups.items():
        for start in range(0, len(keys), PAGE):
            for row in batch(db, access, keys[start:start + PAGE], BODY.format(table=table)):
                key = row[0], row[1]
                src = nodes[key][3]
                if private(row[3]) or sha256(row[2].encode()).hexdigest() != src[1]:
                    continue
                stored = json.loads(row[5])
                data = stored["payload"]
                if stored.get("span") != dict(evidence_id=src[3], start=0, end=len(row[2]), sha256=src[1]):
                    continue
                if data["content"] == row[4] and data["quote"] == row[2]:
                    results[key] = dict(data, _people=stored["people"])
                    if "plan_day" in stored:
                        results[key]["plan_day"] = stored["plan_day"]
    return results


def chat_memory(data, now):
    """Send reviewed status and the plan day without local IDs or raw timestamps."""
    result = dict(type="summary", content=data["content"])
    if data["kind"] == "event":
        actor = data["actor"]
        phase = data["phase"]
        start = data.get("valid_at")
        if day := data.get("plan_day"):
            word = data["time_quote"]
            offset = (date.fromisoformat(day) - date.fromtimestamp(now / 1000)).days
            relative = {-1: "昨天", 0: "今天", 1: "明天", 2: "后天"}.get(offset)
            from .plan_calendar import label_day, weekday_label
            week = weekday_label(date.fromisoformat(day))
            label = f"{relative}（{day} {week}）" if relative else f"{day}（{week}）"
            result["content"] = label_day(data["content"], word, label)
        # Unresolved relative times have no reliable anchor. Never advance phase.
        follow_up = (phase not in ("completed", "cancelled") and start is not None
                     and start <= now and data.get("precision") != "relative")
        result["event"] = dict(actor="external" if isinstance(actor, dict) else actor,
                               phase=phase, follow_up=follow_up)
    return result


@recall_timing.measured("evidence")
def verified(key, nodes, payloads, boundaries):
    if not nodes.keys() <= payloads.keys():
        raise Rejected("invalid_source")
    data = payloads[key]
    candidate = Candidate(*key, data["content"])
    labels = tuple(sorted({label for label, _ in typed_memory.labels(data, data["_people"])}))
    anchor = data.get("object") or data.get("commitment") or data.get("relation")
    if anchor and (anchor not in candidate.content or anchor == candidate.content):
        anchor = None
    expiry = min(n[1] for n in nodes.values())
    boundaries.append(expiry)
    proof = digest(
        [key, candidate.content, expiry, sorted((k, n[0]) for k, n in nodes.items()), MODEL, VOCAB_SHA256]
    )
    return candidate, proof, labels, anchor, nodes, expiry


def admit(db, access, key, now, boundaries):
    nodes = graph(db, access, key, now, boundaries, {})
    return verified(key, nodes, bodies(db, access, nodes), boundaries)


def admit_page(db, access, keys, now, boundaries, *, fields=None, categories=None):
    groups, cache, graphs, approved = {}, {}, {}, {}
    for mid, version, topic in keys:
        groups.setdefault(topic.split(".")[1], []).append((mid, version))
        cache[mid, version] = None
    for kind, group in groups.items():
        cache.update(gate(db, access, group, kind, now, boundaries))
    for mid, version, _ in keys:
        key = mid, version
        try:
            graphs[key] = graph(db, access, key, now, boundaries, cache)
            approved.update(graphs[key])
        except Rejected:
            continue
    payloads = bodies(db, access, approved)
    for key, nodes in graphs.items():
        try:
            row = verified(key, nodes, payloads, boundaries)
            if fields is not None:
                fields[key] = natural_recall.Fields.typed(payloads[key], (categories or {}).get(key) or "")
            yield row
        except Rejected:
            continue


@dataclass(frozen=True, slots=True)
class Entry:
    item: Candidate
    proof: bytes
    names: tuple
    anchor: str | None
    fields: natural_recall.Fields = natural_recall.Fields()
    kind: str = ""


@dataclass(frozen=True)
class Index:
    access: Access
    since: int
    until: int
    pages: tuple
    count: int
    conflicts: frozenset
    incomplete_identity: bool
    names: frozenset = frozenset()
    keywords: tuple = ()

    def current(self, access, now):
        return self.access == access and self.since <= now < self.until


@dataclass(frozen=True)
class Ranking:
    vector: tuple
    literal: tuple
    structure: tuple
    hybrid: tuple
    selected: tuple
    working: tuple = ()
    opening_only: bool = False


def complete_scores(query, candidates, scorer):
    ranked = rank_admitted(query, candidates, scorer)
    if len(ranked) != len(candidates) or {(mid, v) for mid, v, _ in ranked} != {
        (r.memory_id, r.version) for r in candidates
    }:
        raise ValueError("incomplete_scores")
    return ranked


@recall_timing.measured("rank")
def natural_rank(index, text, objects, encoder, now, deadline, query=None):
    vector, literal, inventory, ranked, today = natural_recall.rank(
        index, text, objects, encoder, now, deadline, complete_scores, query)
    seen, distinct = set(), []
    for entry in ranked:
        fields = entry.fields
        if fields.people and fields.phase == "confirmed":
            key = fields.people, fields.actor, fields.terms, entry.item.content
            if key in seen:
                continue
            seen.add(key)
        distinct.append(entry)
    ordered = tuple(distinct)
    working = tuple(e for e in ordered if e.fields.working(today))
    return Ranking(vector, literal, inventory, ordered, ordered, working)


class Worker:
    """Publish a ready, read-only encoder shared by two bounded CPU lanes."""

    def __init__(self, root, precision):
        self.root, self.precision = root, precision
        self._encoder = None

    @property
    def encoder(self):
        return self._encoder

    @encoder.setter
    @recall_timing.measured("static_domains")
    def encoder(self, value):
        # Also prepare externally supplied local encoders. Never cache a
        # personal activity or user text outside the episode generation.
        from .living_state import DOMAINS
        if isinstance(value, Encoder) and not hasattr(value, "domains"):
            value.domains = {("need", k): value.embed(v) for k, v in DOMAINS.items()}
        self._encoder = value

    def warm(self):
        if self.encoder is None:
            encoder = Encoder(self.root)
            encoder.inventory = natural_recall.inventory_vectors(encoder)
            self.encoder = encoder

    def encode(self, rows, cancelled):
        self.warm()
        import numpy as np

        out = np.empty((len(rows), DIM), dtype=self.precision)
        for i, r in enumerate(rows):
            if cancelled.is_set():
                raise Rejected("cancelled")
            out[i] = self.encoder.embed(r.content)
        out.flags.writeable = False
        return out


class Recall:
    def __init__(self, root, *, precision="float16"):
        from .continuity import Episodes
        self.episodes = Episodes()
        self.worker = Worker(root, precision)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="memory-onnx")
        # A whole index page can take longer than the scene deadline.
        self.foreground = ThreadPoolExecutor(max_workers=1, thread_name_prefix="memory-query")
        self.index = self.building = self.pending = None
        self.cancelled = Event()
        self.warming = None

    def preheat(self):
        if self.worker.root and self.warming is None:
            self.warming = self.pool.submit(recall_timing.queued(self.worker.warm))

    def unavailable(self):
        return self.warming is not None and self.warming.done() and self.warming.exception() is not None

    def invalidate(self):
        self.cancelled.set()
        if self.building:
            self.building.cancel()
        self.index = self.building = self.pending = None

    def close(self):
        self.invalidate()
        self.episodes.close()
        self.foreground.shutdown(wait=False, cancel_futures=True)
        self.pool.shutdown(wait=False, cancel_futures=True)

    async def build(self, store, access, *, literal_deadline=None):
        recall_timing.rebuilding()
        db, now = store.db, store.cognitive.clock()
        cursor, count = "", 0
        pages, buffer, conflicts = [], [], set()
        identities, keywords = {}, []
        policy = store.memory.category_policy
        page_sql = NATURAL_PAGE_KEYS.format(
            category="p.category" if policy else "NULL",
            policy="LEFT JOIN memory_version_policy p USING(memory_id,version)" if policy else "",
        )
        until = END
        excluded = False
        while True:
            if not self.fresh(store, access, now, until):
                raise Rejected("stale_generation")
            if literal_deadline is not None and time.monotonic() >= literal_deadline:
                raise TimeoutError
            with bounded(db, literal_deadline):
                keys = db.execute(page_sql, (*access.scope[:2], cursor, PAGE)).fetchall()
                if keys:
                    cursor = keys[-1][0]
                boundaries = []
                fields = {}
                plain = [(mid, v) for mid, v, topic, _ in keys if not topic.startswith("m2.")]
                if plain:
                    buffer.extend(row[0] for row in facts(db, access, plain, now, boundaries))
                typed = [row[:3] for row in keys if row[2].startswith("m2.")]
                categories = {(m, v): c for m, v, _, c in keys}
                accepted = list(admit_page(db, access, typed, now, boundaries, fields=fields, categories=categories))
                excluded |= len(accepted) != len(typed)
                until = min([until, *boundaries])
                kinds = {(mid, v): topic.split(".")[1] for mid, v, topic in typed}
                for item, proof, names, anchor, _, _ in accepted:
                    meta = fields[item.memory_id, item.version]
                    for name, pid in meta.people:
                        if identities.setdefault(name, pid) != pid:
                            conflicts.add(name)
                    buffer.append(Entry(item, bytes.fromhex(proof), names, anchor, meta, kinds[item.memory_id, item.version]))
            if not self.fresh(store, access, now, until):
                raise Rejected("stale_generation")
            if buffer and (len(buffer) >= MAX_ELIGIBLE or len(keys) < PAGE):
                batch, buffer = tuple(buffer[:MAX_ELIGIBLE]), buffer[MAX_ELIGIBLE:]
                mat = None
                if literal_deadline is None:
                    if self.warming is not None:
                        await asyncio.shield(asyncio.wrap_future(self.warming))
                    mat = await asyncio.get_running_loop().run_in_executor(
                        self.pool, self.worker.encode, tuple(e.item for e in batch), self.cancelled
                    )
                if not self.fresh(store, access, now, until):
                    raise Rejected("stale_generation")
                if mat is not None:
                    keywords.append(tuple(frozenset(natural_recall.pairs(e.item.content)) for e in batch))
                pages.append((count, batch, mat))
                count += len(batch)
                if count > 120000:
                    raise Rejected("index_capacity")
            if len(keys) < PAGE and not buffer:
                break
            await asyncio.sleep(0)
        if self.fresh(store, access, now, until):
            index = Index(access, now, until, tuple(pages), count, frozenset(conflicts), excluded,
                          frozenset(identities), tuple(keywords))
            if literal_deadline is not None:
                return index  # Never publish a vectorless snapshot as a warm index.
            if self.pending == access:
                self.index = index

    def invalidate_if_changed(self, store):
        if self.pending and not self.unchanged(store, self.pending):
            self.invalidate()

    @staticmethod
    def unchanged(store, access):
        try:
            return (
                id(store) == access.ledger
                and epoch(store.db) == access.epoch
                and store.db.execute("PRAGMA data_version").fetchone()[0] == access.external
            )
        except (Rejected, sqlite3.Error):
            return False

    @classmethod
    def fresh(cls, store, access, since, until):
        return since <= store.cognitive.clock() < until and cls.unchanged(store, access)

    def ensure(self, store, access):
        if (
            self.pending != access
            or self.index
            and not self.index.current(access, store.cognitive.clock())
            or not self.index
            and self.building
            and self.building.done()
        ):
            self.invalidate()
            self.cancelled = Event()
            self.pending = access
            self.building = asyncio.create_task(self.build(store, access))
            self.building.add_done_callback(lambda t: None if t.cancelled() else t.exception())

    def activate(self, store, request):
        if not self.worker.root or self.unavailable():
            return
        try:
            self.ensure(store, authority(store, request))
            self.episodes.refresh(self, store, request)
        except (Rejected, sqlite3.Error):
            self.invalidate()

    async def natural(self, store, request, access, decision, deadline):
        index = self.index
        if not index or not index.current(access, store.cognitive.clock()):
            index = None
            if self.worker.root and not decision.recall and not self.unavailable():
                # A ready encoder can index a small ledger within the same
                # budget. Never join native startup or a full rebuild.
                if self.worker.encoder is not None:
                    self.ensure(store, access)
                    await asyncio.wait((self.building,), timeout=min(0.055, max(0, deadline - time.monotonic())))
                    index = self.index
            if index is None:
                try:
                    index = await self.build(store, access, literal_deadline=deadline)
                finally:
                    # Avoid interleaving duplicate SQL page reads with a cold lexical build.
                    if self.worker.root and not decision.recall and not self.unavailable():
                        self.ensure(store, access)
        if not index or not index.current(access, store.cognitive.clock()):
            return None
        episodes, scores, query = ((), {}, None) if decision.recall else await self.episodes.lookup(self, store, request)
        scores.update(await self.episodes.scenes(self, store, request, query))
        if not index.count:
            if episodes or scores:
                return Prepared(index, Ranking((), (), (), (), ()), request.user_input, decision, deadline, episodes, scores)
            return None
        args = (index, request.user_input, decision.recall)
        now = store.cognitive.clock()
        ranking = None
        if index is self.index and self.worker.encoder is not None and not decision.recall:
            cutoff = deadline - 0.025
            work = asyncio.get_running_loop().run_in_executor(
                self.foreground, recall_timing.queued(natural_rank), *args, self.worker.encoder,
                now, cutoff, query)
            try:
                ranking = await asyncio.wait_for(work, max(0, cutoff - time.monotonic()))
                recall_timing.resumed()
            except (TimeoutError, RuntimeError, OSError, ImportError, ValueError):
                pass
        if ranking is None:
            ranking = natural_rank(*args, None, now, deadline)
        if time.monotonic() < deadline and index.current(authority(store, request), store.cognitive.clock()):
            return Prepared(index, ranking, request.user_input, decision, deadline, episodes, scores)

    async def prepare(self, store, request, decision):
        deadline = time.monotonic() + DEADLINE
        try:
            access = authority(store, request)
            return await self.natural(store, request, access, decision, deadline)
        except (TimeoutError, Rejected, ValueError, sqlite3.Error, RuntimeError, KeyError, OverflowError, OSError):
            return None


@dataclass(frozen=True)
class Prepared:
    index: Index
    ranking: Ranking
    query: str
    decision: object
    deadline: float
    episodes: tuple = ()
    episode_scores: dict | None = None

    @recall_timing.measured("project")
    def project(self, store, request, decision, now):
        if self.query != request.user_input or self.decision != decision or time.monotonic() >= self.deadline:
            return []
        access = authority(store, request)
        if not self.index.current(access, now):
            return []
        results = []
        with bounded(store.db, self.deadline):
            remaining = natural_recall.MEMORY_TOKENS
            # Share only this synchronous projection's gate reads. The complete
            # graph, proofs and final closure remain mandatory for every result.
            cache = {}
            for pos, e in enumerate(self.ranking.selected):
                if remaining < 10:
                    break
                if pos % PAGE == 0:
                    groups = {}
                    for entry in self.ranking.selected[pos:pos+PAGE]:
                        if entry.kind:
                            key = entry.item.memory_id, entry.item.version
                            groups.setdefault(entry.kind, []).append(key)
                            cache[key] = None
                    for kind, keys in groups.items():
                        cache.update(gate(store.db, access, keys, kind, now, []))
                    # Fetch this page's independent roots in one query per table.
                    # Dependent bodies still require the entire graph to pass first.
                    roots = {k: cache[k] for keys in groups.values() for k in keys
                             if cache[k] and not cache[k][-1]}
                    page_data = bodies(store.db, access, roots)
                try:
                    unit, ref = (project_fact(store, access, e, now) if e.fields.topic
                                 else project_typed(store, access, e, now, cache, page_data))
                except Rejected:
                    continue
                cost = natural_recall.estimate(unit)
                if cost > remaining:
                    continue
                remaining -= cost
                if e in self.ranking.working:
                    ref["working"] = True
                fields = e.fields
                ref["section"] = ("people" if fields.people else "plan" if fields.plan else "preference"
                                  if fields.category == "preference" or fields.topic.startswith("preference.")
                                  else "other")
                results.append((unit, ref))
        return results if time.monotonic() < self.deadline else []


def project_typed(store, access, e, now, cache=None, page_data=None):
    key = e.item.memory_id, e.item.version
    nodes = graph(store.db, access, key, now, [], {} if cache is None else cache)
    payloads = page_data if page_data is not None and len(nodes) == 1 else bodies(store.db, access, nodes)
    item, proof, _, _, nodes, end = verified(key, nodes, payloads, [])
    if bytes.fromhex(proof) != e.proof or item != e.item:
        raise Rejected("stale_node")
    group = {k: n[0] for k, n in nodes.items()}
    data = payloads[key]
    if (len(nodes) == 1 and not data.keys() & {"valid_at", "invalid_at", "due_until"}
            and nodes[key][2] == "memory_events" and data["kind"] == "event"
            and data["modality"] in ("asserted", "planned", "corrected")):
        # A standalone, untimed event has no ancestor or payload time checks.
        # gate + bodies already re-read version, source, hash, span and content.
        # Re-read the live receipt too, without expanding that same graph twice.
        if not store.memory.batch and store.db.execute(
                "SELECT 1 FROM memory_inbox WHERE source_event_id=?", (nodes[key][3][2],)).fetchone():
            raise Rejected("unavailable")
        if not store.db.execute("""SELECT 1 FROM eligible_assisted_recall
                WHERE (memory_id,version,recipient,binding_hash,permission_version,receipt)=(?,?,?,?,?,?)""",
                (*key, *access.receipt, access.permission, group[key])).fetchone():
            raise Rejected("stale_node")
    elif group != typed_memory.closure(
        store.memory, access.scope[:2], access.permission, *key, at=now, receipt=access.receipt
    ):
        raise Rejected("stale_node")
    evidence = nodes[key][3]
    reference = dict(
        memory_id=key[0],
        version=key[1],
        type="summary",
        subject_actor_id=access.actor,
        content_sha256=sha256(item.content.encode()).hexdigest(),
        evidence=[dict(evidence_id=evidence[3], source_event_id=evidence[2])],
        more_evidence=False,
        valid_until=None if end == END else end,
        recall_receipt=group[key],
        progress_sources=[
            dict(memory_id=k[0], version=k[1], recall_receipt=receipt)
            for k, receipt in group.items()
            if k != key
        ],
    )
    unit = chat_memory(payloads[key], now)
    return unit, reference

"""Volatile, extractive episode notes. Only the user's own authorized words are evidence."""
import asyncio
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from .memory import digest
from .natural_recall import pairs
from .turn_privacy import current_only, sensitive_turn

SQL = Path(__file__).with_suffix(".sql").read_text()
RECENT = 4


def grant(store, request):
    row = store.db.execute("""
        SELECT g.binding_hash,g.binding,s.permission_version FROM cognition_scopes s
        JOIN continuous_grants g ON g.scope_id=s.id AND g.enabled=1
        WHERE (s.owner_id,s.character_id,s.conversation_id)=(?,?,?) AND s.mode='local'
          AND json_extract(g.binding,'$.continuity')='owner_history_v1'
    """, request.scope).fetchone()
    if row:
        bound = json.loads(row[1])
        if (row[0] == digest(bound) and bound.get("chat_recipient") == digest(asdict(request.recipient))
                and bound.get("chat_binding") == store.cognitive.recall_binding(request.scope)
                and bound.get("follow_character") is True):
            return row[2], row[0]


def ordinary(text, expected):
    return (sha256(text.encode()).hexdigest() == expected and not current_only(text)
            and not sensitive_turn(text))


def valid(store, scope, version, refs, now):
    for ref in refs:
        row = store.db.execute(SQL + " AND c.id<>dst.id AND x.source_event_id=?",
                               (*scope, version, ref["binding"], now, now, ref["source"])).fetchone()
        if not row or row["source_hash"] != ref["hash"] or not ordinary(row["content"], ref["hash"]):
            return False
    return True


def live(store, scope, manifest):
    refs = manifest.get("episode_sources", ())
    try:
        if manifest.get("care_sources"):
            from .care import live as live_care
            if not all(live_care(store, scope, ref, store.cognitive.clock()) for ref in manifest["care_sources"]):
                return False
        if manifest.get("growth_sources"):
            from .evolution_projection import live as live_growth
            if not all(live_growth(store, scope, ref, store.cognitive.clock()) for ref in manifest["growth_sources"]):
                return False
        return valid(store, scope, manifest["permission_version"], refs, store.cognitive.clock())
    except (KeyError, ValueError, sqlite3.Error):
        return False


@dataclass(frozen=True)
class Line:
    source: str
    conversation: str
    seq: int
    day: str
    text: str
    checksum: str
    binding: str

    def ref(self):
        return {"source": self.source, "hash": self.checksum, "binding": self.binding}


def sources(store, request, permission, *, include_current=False, after=None, selected=()):
    now = store.cognitive.clock()
    sql = SQL + (" AND original.binding_hash=g.binding_hash" if include_current else " AND c.id<>dst.id")
    args = (*request.scope, *permission, now, now)
    if after is not None:
        sql += " AND (x.history_seq>? OR x.source_event_id IN (SELECT value FROM json_each(?)))"
        args += (after, json.dumps(list(selected)))
    for row in store.db.execute(sql + " ORDER BY x.history_seq DESC", args):
        if (ordinary(row["content"], row["source_hash"])
                and store.live_route(row["operation"]) == request.route):
            yield Line(row["source_event_id"], row["conversation_id"], row["history_seq"],
                       date.fromtimestamp(row["received_at"]/1000).isoformat(),
                       row["content"], row["source_hash"], row["binding_hash"])


def notes(lines, vectors, prompts):
    """Extract opening topic and salient mood / unfinished thread without inventing an affect."""
    groups = {}
    for line in lines:
        groups.setdefault(line.conversation, []).append(line)
    summaries = []
    for group in list(groups.values())[:RECENT]:
        chosen = [group[-1], group[0]]
        if prompts and len(group) > 2:
            for cue in prompts:
                ranked = [(float(vectors[line.source] @ cue), line.seq, line)
                          for line in group if line.source in vectors]
                if ranked:
                    chosen.append(max(ranked)[2])
        summaries.append(tuple(sorted(set(chosen), key=lambda x: x.seq)))
    return summaries


def select(lines, summaries, text, vectors, query):
    result = []
    for group in summaries:
        result.append((dict(kind="episode", day=group[-1].day,
                            excerpts=[r.text[:96] for r in group]), [r.ref() for r in group]))
    terms = pairs(text)
    literal = sorted(((len(terms & pairs(r.text)), r.seq, r) for r in lines), reverse=True)
    lexical = [r for score, _, r in literal if score][:12]
    semantic = []
    if query is not None:
        semantic = sorted((r for r in lines if r.source in vectors),
                          key=lambda r: float(vectors[r.source] @ query), reverse=True)[:12]
    scores = {}
    for lane in (lexical, semantic):
        for i, line in enumerate(lane):
            scores[line] = scores.get(line, 0) + 1 / (5 + i)
    for line in sorted(scores, key=scores.get, reverse=True)[:3]:
        # Choose a literal window from a single original, never join disjoint spans.
        start = max(0, min((line.text.index(t) for t in terms & pairs(line.text)), default=0) - 60)
        result.append((dict(kind="excerpt", day=line.day, excerpts=[line.text[start:start+280]]), [line.ref()]))
    return result


class Episodes:
    """Per-engine background build. No persistent text, embeddings or detached model requests."""
    def __init__(self):
        self.task = self.stamp = None
        self.vectors, self.summaries = {}, []
        self.cache = None

    def close(self):
        if self.task:
            self.task.cancel()
        self.__init__()

    def schedule(self, engine, store, request, permission, lines):
        stamp = (request.scope[:2], permission, tuple((r.source, r.checksum) for r in lines))
        if stamp == self.stamp:
            return
        if self.task:
            self.task.cancel()
        prior = self.vectors if self.stamp and self.stamp[:2] == stamp[:2] else {}
        self.stamp = stamp
        self.vectors = {r.source: prior[r.source] for r in lines if r.source in prior}
        self.summaries = notes(lines, {}, ())

        async def build():
            loop = asyncio.get_running_loop()
            if engine.warming is not None:
                await asyncio.shield(asyncio.wrap_future(engine.warming))
            encoder = engine.worker.encoder
            if not encoder:
                return
            prompts = []
            for label in ("这次交流的心情和感受", "还没有谈完的事情和之后要做的选择"):
                prompts.append(await loop.run_in_executor(engine.pool, encoder.embed, label, True))
            for line in lines[:2048]:
                if line.source not in self.vectors:
                    vector = await loop.run_in_executor(engine.pool, encoder.embed, line.text)
                    if self.stamp != stamp:
                        return
                    self.vectors[line.source] = vector
                if len(self.vectors) % 32 == 0:
                    self.summaries = notes(lines, self.vectors, prompts)
                    await asyncio.sleep(0)
            self.summaries = notes(lines, self.vectors, prompts)

        if lines and engine.worker.root:
            self.task = asyncio.create_task(build())
            self.task.add_done_callback(lambda t: None if t.cancelled() else t.exception())

    def idle(self, core, scope):
        """Quiet-batch completion or a window switch. Run only after the transaction."""
        from .cognitive import LiveMemoryContextRequest
        if core.retiring or not core.live or not core.hybrid_recall or core.hybrid_recall.episodes is not self:
            return
        request = LiveMemoryContextRequest(scope, "", core.recipient, core.live.snapshot())
        try:
            permission = grant(core.store, request)
            if permission:
                lines = tuple(sources(core.store, request, permission, include_current=True))
                self.cache = None
                self.schedule(core.hybrid_recall, core.store, request, permission, lines)
        except (sqlite3.Error, ValueError, KeyError):
            self.close()

    def refresh(self, engine, store, request):
        permission = grant(store, request)
        if not permission:
            self.close()
            return ()
        from .hybrid_recall import epoch
        # Within one authorization generation existing lines are immutable. Every
        # emitted reference is independently rechecked, including at the HTTP edge.
        key = (request.scope, permission, epoch(store.db), store.db.execute("PRAGMA data_version").fetchone()[0],
               store.db.execute("SELECT max(rowid) FROM memory_inbox").fetchone()[0], digest(request.route))
        if self.cache and self.cache[0] == key:
            return self.cache[1]
        lines = tuple(sources(store, request, permission))
        self.cache = (key, lines)
        self.schedule(engine, store, request, permission, lines)
        return lines

    async def lookup(self, engine, store, request):
        lines = self.refresh(engine, store, request)
        if not lines:
            return ()
        query = None
        if self.vectors and engine.worker.encoder is not None:
            future = asyncio.get_running_loop().run_in_executor(
                engine.pool, engine.worker.encoder.embed, request.user_input, True)
            try:
                query = await asyncio.wait_for(future, .025)
            except (TimeoutError, ValueError, RuntimeError, OSError):
                pass
        if not self.cache or self.cache[1] is not lines:
            return ()
        return tuple(select(lines, self.summaries, request.user_input, self.vectors, query))

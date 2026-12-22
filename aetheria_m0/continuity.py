"""Volatile, role-tagged dialogue. Only the user's own authorized words are evidence."""
import asyncio
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from . import projection_gate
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


def checksum(text):
    return sha256(text.encode()).hexdigest()


def allowed_pair(row):
    from .turn_privacy import exchange
    owner, reply = row["content"], row["reply"]
    return bool(owner and owner.strip() and reply and reply.strip() and not exchange(owner, reply))


def dependencies(store, scope, operation, now, legacy):
    """Follow quotations without reactivating the old window or its grants."""
    prior = store.context_for_turn(operation)
    if not prior:
        return None
    origin, metadata = prior
    manifest = metadata.get("cognitive_manifest")
    if not manifest:
        from .history import turn_snapshot_live
        if not legacy and not metadata.get("experience_refs") and turn_snapshot_live(store, origin, metadata):
            return ()
        return None
    blocked = projection_gate.denied(store.db, scope)
    soft = projection_gate.ordinary_background(store, scope, manifest, blocked, now) if blocked else set()
    if (not projection_gate.live(blocked - soft, manifest)
            or not store.cognitive.check(origin, manifest).allows()
            or not store.db.execute("SELECT 1 FROM conversations WHERE id=? AND context_generation=?",
                                    (origin[2], manifest.get("context_generation"))).fetchone()):
        return None
    from .care import live as care_live
    from .evolution_projection import live as growth_live
    for ref in manifest.get("care_sources", ()):
        if not care_live(store, scope, ref, now):
            return None
    for ref in manifest.get("growth_sources", ()):
        moved = dict(ref, authority=[scope[2], *ref["authority"][1:]])
        if soft and any(r["source"] in soft for r in ref["sources"]):
            # Historical excerpts do not execute old style choices. Still
            # reauthorize every original, including every retired source.
            from . import evolution_ledger as ledger, chapters
            auth = ledger.active(store.db, scope[:2])
            if (not auth or list(auth) != moved["authority"] or store.persona.paused(scope[:2])
                    or not ledger.eligible(store.db, scope[:2], auth, ref["sources"], now)
                    or ref.get("chapterApproval") and (not chapters.consent(store.db, scope, auth[2])
                        or ref["chapterApproval"] != chapters.approval(auth[2]))):
                return None
        elif not growth_live(store, scope, moved, now):
            return None
    # A background excerpt is also recorded on the episode lane. Do
    # not re-enqueue the same reauthorized source as a direct quotation.
    return tuple(r for r in manifest.get("episode_sources", ()) if r["source"] not in soft)


def valid(store, scope, version, refs, now):
    blocked = projection_gate.denied(store.db, scope) if refs else ()
    return valid_at_snapshot(store, scope, version, refs, now, blocked)


def valid_at_snapshot(store, scope, version, refs, now, blocked):
    """Reuse one immutable exclusion set during synchronous assembly only."""
    pending = [(r, True) for r in refs]
    seen = set()
    while pending:
        ref, direct = pending.pop()
        if ref["source"] in blocked:
            return False
        key = (ref["source"], ref["binding"], ref["hash"], ref.get("reply_hash"), direct)
        if key in seen:
            continue
        seen.add(key)
        row = store.db.execute(SQL + " AND x.source_event_id=?",
                               (*scope, version, ref["binding"], now, now, ref["source"])).fetchone()
        if (not row or direct and row["conversation_id"] == scope[2]
                or (row["source_hash"] or checksum(row["content"])) != ref["hash"]
                or not ordinary(row["content"], ref["hash"])):
            return False
        if "reply_hash" in ref:
            if not row["dialogue"] or not allowed_pair(row) or checksum(row["reply"]) != ref["reply_hash"]:
                return False
            quoted = dependencies(store, scope, row["operation"], now, not row["source_hash"])
            if quoted is None:
                return False
            pending.extend((r, False) for r in quoted)
        elif not row["source_hash"]:
            return False
    return True


def live(store, scope, manifest):
    refs = manifest.get("episode_sources", ())
    try:
        if not projection_gate.live(projection_gate.denied(store.db, scope), manifest):
            return False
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
    reply: str = ""

    def ref(self):
        ref = {"source": self.source, "hash": self.checksum, "binding": self.binding}
        if self.reply:
            ref["reply_hash"] = checksum(self.reply)
        return ref

    def excerpt(self, limit, terms=()):
        def clip(text):
            hits = terms and terms & pairs(text)
            start = max(0, min((text.index(t) for t in hits), default=0) - 60)
            return text[start:start+limit]
        if not self.reply:
            return clip(self.text)
        return [{"role": "user", "text": clip(self.text)}, {"role": "assistant", "text": clip(self.reply)}]


def sources(store, request, permission, *, include_current=False, after=None, selected=(), paired=False):
    now = store.cognitive.clock()
    sql = SQL + (" AND original.binding_hash=g.binding_hash" if include_current else " AND c.id<>dst.id")
    args = (*request.scope, *permission, now, now)
    if after is not None:
        sql += " AND (x.history_seq>? OR x.source_event_id IN (SELECT value FROM json_each(?)))"
        args += (after, json.dumps(list(selected)))
    blocked = projection_gate.denied(store.db, request.scope)
    for row in store.db.execute(sql + " ORDER BY x.history_seq DESC", args):
        if row["source_event_id"] in blocked or row["dialogue"] and not allowed_pair(row):
            continue
        if not row["source_hash"] and dependencies(store, request.scope, row["operation"], now, True) is None:
            continue
        if (ordinary(row["content"], row["source_hash"] or checksum(row["content"]))
                and store.live_route(row["operation"]) == request.route):
            yield Line(row["source_event_id"], row["conversation_id"], row["history_seq"],
                       date.fromtimestamp(row["received_at"]/1000).isoformat(),
                       row["content"], row["source_hash"] or checksum(row["content"]), row["binding_hash"],
                       row["reply"] if row["dialogue"] and (not include_current or paired) else "")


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


def select(lines, summaries, text, vectors, query, similarities=None, postings=None):
    result = []
    for group in summaries:
        result.append((dict(kind="episode", day=group[-1].day,
                            excerpts=[r.excerpt(96) for r in group]), [r.ref() for r in group]))
    terms = pairs(text)
    if postings is None:
        literal = sorted(((len(terms & (pairs(r.text) | pairs(r.reply))), r.seq, r) for r in lines), reverse=True)
    else:
        hits = Counter(i for term in terms for i in postings.get(term, ()))
        literal = sorted(((n, lines[i].seq, lines[i]) for i, n in hits.items()), reverse=True)
    lexical = [r for score, _, r in literal if score][:12]
    semantic = []
    if query is not None:
        semantic = sorted((r for r in lines if r.source in vectors),
                          key=lambda r: similarities[r.source] if similarities is not None else float(vectors[r.source] @ query), reverse=True)[:12]
    scores = {}
    for lane in (lexical, semantic):
        for i, line in enumerate(lane):
            scores[line] = scores.get(line, 0) + 1 / (5 + i)
    for line in sorted(scores, key=scores.get, reverse=True)[:3]:
        result.append((dict(kind="excerpt", day=line.day, excerpts=[line.excerpt(280, terms)]), [line.ref()]))
    return result


class Episodes:
    """Per-engine background build. No persistent text, embeddings or detached model requests."""
    def __init__(self):
        self.task = self.stamp = None
        self.vectors, self.summaries, self.domains = {}, [], {}
        self.cache = self.postings = self.matrix = None

    def close(self):
        if self.task:
            self.task.cancel()
        self.__init__()

    def schedule(self, engine, store, request, permission, lines):
        stamp = (request.scope[:2], permission, tuple((r.source, r.checksum, checksum(r.reply)) for r in lines))
        if stamp == self.stamp:
            return
        if self.task:
            self.task.cancel()
        prior = self.vectors if self.stamp and self.stamp[:2] == stamp[:2] else {}
        unchanged = set(self.stamp[2]) if prior else set()
        self.stamp = stamp
        self.postings = self.matrix = None
        if sum(len(r.text)+len(r.reply) for r in lines) <= 250_000:
            self.postings = {}
            for i, r in enumerate(lines):
                for term in pairs(r.text) | pairs(r.reply):
                    self.postings.setdefault(term, []).append(i)
        self.vectors = {key[0]: prior[key[0]] for key in stamp[2] if key in unchanged and key[0] in prior}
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
            # Index the newest exchanges first even when a caller supplies chronological rows.
            for line in sorted(lines, key=lambda r: r.seq, reverse=True):
                if line.source not in self.vectors:
                    vector = await loop.run_in_executor(engine.pool, encoder.embed, line.text + "\n" + line.reply)
                    if self.stamp != stamp:
                        return
                    self.vectors[line.source] = vector
                else:
                    continue
                if len(self.vectors) in (4, 16, 64) or len(self.vectors) % 256 == 0:
                    self.summaries = notes(lines, self.vectors, prompts)
                    await asyncio.sleep(0)
            self.summaries = notes(lines, self.vectors, prompts)
            if self.vectors and len(self.vectors) <= 4096:
                import numpy as np
                self.matrix = np.stack(list(self.vectors.values()))
                self.vectors = dict(zip(self.vectors, self.matrix, strict=True))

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
                self.refresh(core.hybrid_recall, core.store, request)
                from . import experience_window, evolution_ledger
                auth = evolution_ledger.active(core.store.db, scope[:2])
                if auth and auth[0] == scope[2] and permission == (auth[1], auth[2]):
                    experience_window.window(core.store, scope[:2], auth, core.store.cognitive.clock())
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
               store.db.execute("SELECT max(rowid) FROM memory_inbox").fetchone()[0], digest(request.route),
               store.db.execute("SELECT result FROM proactive_receipts WHERE owner_id=? AND request_key=?",
                                (request.scope[0], "m4/" + request.scope[1] + "/dialogue")).fetchone())
        if self.cache and self.cache[0] == key:
            return self.cache[1]
        lines = tuple(sources(store, request, permission))
        self.cache = (key, lines)
        self.schedule(engine, store, request, permission, lines)
        return lines

    async def scenes(self, engine, store, request, query=None):
        from .persona_entries import items
        from .evolution_projection import scene_vectors
        encoder = engine.worker.encoder
        permission = grant(store, request)
        scope = request.scope[:2]
        if not permission or not encoder or not request.user_input or store.persona.paused(scope):
            return {}
        entries = [(("scene", item["id"], item["version"]), item["domain"])
                   for item in items(store.persona, scope, permission[0]) if item["state"] == "active"]
        from . import recall_timing, growth_metrics
        from .living_state import DOMAINS
        self.domains = {key: self.domains[key] for key, _ in entries if key in self.domains}
        entries.extend((("need", name), domain) for name, domain in DOMAINS.items())
        self.domains.update(getattr(encoder, "domains", {}))
        try:
            task = asyncio.get_running_loop().run_in_executor(
                engine.foreground, recall_timing.queued(scene_vectors), encoder, entries,
                self.domains, request.user_input, query)
            result = await asyncio.wait_for(task, .035)
            recall_timing.resumed()
            return result
        except TimeoutError:
            growth_metrics.event("scene_timeout")
            return {}
        except (ValueError, RuntimeError, OSError):
            return {}

    async def lookup(self, engine, store, request):
        lines = self.refresh(engine, store, request)
        if not lines:
            return (), {}, None
        query = None
        if self.vectors and engine.worker.encoder is not None:
            future = asyncio.get_running_loop().run_in_executor(
                engine.foreground, engine.worker.encoder.embed, request.user_input, True)
            try:
                query = await asyncio.wait_for(future, .025)
            except TimeoutError:
                from . import growth_metrics
                growth_metrics.event("query_timeout")
            except (ValueError, RuntimeError, OSError):
                pass
        if not self.cache or self.cache[1] is not lines:
            return (), {}, None
        if query is not None and self.matrix is not None:
            # Avoid dispatching a second BLAS thread team on the event loop.
            import numpy as np
            scores = dict(zip(self.vectors, np.einsum("ij,j->i", self.matrix, query).tolist(), strict=True))
        else:
            scores = {k: float(v @ query) for k, v in self.vectors.items()} if query is not None else {}
        return tuple(select(lines, self.summaries, request.user_input, self.vectors, query, scores, self.postings)), scores, query

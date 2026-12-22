"""One foreground-preemptible Messages job under the existing batch budget."""
import asyncio
import json
import sqlite3

from . import organic, projection_gate, format_retry, growth_metrics, chapters, continuity, evolution_ledger as ledger
from .batch_memory import day
from .cognitive import LiveMemoryContextRequest
from .evolution_contract import REFLECTION, MODEL, SCHEMA, SURFACE, corrections, parse, signals
from .hybrid_recall import epoch
from .identity import Rejected
from .memory import digest
from .natural_recall import pairs
from .wire import ProtocolError


def select(lines, conversation, mode):
    focus = tuple(r for r in lines if r.conversation == conversation)[:8]
    if not focus or mode == "brake":
        return focus[:1], focus[:1]
    # Reserve slots for older, possibly contradictory messages and recent independent sessions.
    terms = pairs(" ".join(r.text for r in focus))
    others = [r for r in lines if r.conversation != conversation]
    # An unrelated session cannot establish a repeated activity. A single
    # source is still enough for an observation or refusal, never a proposal.
    if not any(pairs(r.text) & terms for r in others):
        return focus, focus
    related = sorted(others, key=lambda r: len(pairs(r.text) & terms), reverse=True)[:8]
    sessions = {}
    for line in others:
        sessions.setdefault(line.conversation, line)
    recent = list(sessions.values())[:8]
    return tuple(dict.fromkeys((*focus, *related, *recent))), focus


def needs_brake(text, learned):
    # Fast path only. Ordinary reflection still checks every learned slot,
    # including global boundaries and refusals with no shared words.
    terms = pairs(text)
    return any(item["scene"] in text or terms.intersection(pairs(item["value"]))
               for item in learned)


def stamp(db, scope):
    return (epoch(db), db.execute("PRAGMA data_version").fetchone()[0], *db.execute("""
        SELECT (SELECT max(version) FROM persona_versions WHERE character_id=?),
               (SELECT max(seq) FROM persona_reviews WHERE character_id=?),
               (SELECT max(rowid) FROM memory_inbox)
    """, (scope[1], scope[1])).fetchone())


class Worker:
    def __init__(self, driver):
        self.driver = driver
        self.task = self.snapshot = self.key = None

    def retire(self):
        """A cancelled task may not have entered run() yet. Close that admission too."""
        if self.snapshot and self.task.done():
            self.snapshot = None
            with self.driver.db:
                self.driver.batches.end(self.key, "invalidated")

    def cancel(self):
        if self.task and not self.task.done():
            self.task.cancel()

    def check(self):
        d = self.driver
        scope, grant_id, binding, before, refs = self.snapshot
        setting = d.current(scope)
        current = d.grant(setting)
        now = d.clock()
        sent = d.db.execute(
            "SELECT 1 FROM memory_batches WHERE attempt_id=? AND sent_at IS NOT NULL", (self.key,)
        ).fetchone()
        current_stamp = stamp(d.db, scope)
        changed = current_stamp[2:4] != before[2:4] if sent else current_stamp != before
        if not chapters.consent(d.db, scope, digest(binding)):
            raise Rejected("authorization_changed")
        if (not current or current["id"] != grant_id or setting["mode"] != "local"
                or (not sent and (d.core.active or d.core.store.queued())) or not d.batches.available(scope, now)
                or d.core.store.persona.paused(scope[:2]) or changed
                or current["binding_hash"] != digest(binding) or d.api_binding(ready=False)[1] != binding
                or not projection_gate.permits(projection_gate.denied(d.db, scope), refs)
                or not ledger.eligible(d.db, scope[:2], ledger.active(d.db, scope[:2]), refs, now)):
            raise Rejected("invalidated")

    def follow(self, previous, target, grant):
        """Only the atomic same-grant switch may move an already sent read."""
        if not self.snapshot or self.snapshot[0] != previous:
            return
        scope, _, binding, before, refs = self.snapshot
        if (scope[:2] == target[:2] and binding.get("follow_character") is True
                and grant["binding_hash"] == digest(binding) and self.driver.db.execute(
                    "SELECT 1 FROM memory_batches WHERE attempt_id=? AND sent_at IS NOT NULL AND state='running'",
                    (self.key,)).fetchone()):
            self.snapshot = (target, grant["id"], binding, before, refs)

    def invalidate(self):
        if self.snapshot and self.task and not self.task.done():
            try:
                self.check()
            except (Rejected, sqlite3.Error, KeyError, ValueError):
                self.cancel()

    def after_turn(self):
        """Start the correction check off the foreground path, without waiting for batch silence."""
        d = self.driver
        if (d.core.retiring or d.core.active or d.core.store.queued() or d.db.in_transaction
                or (d.batches.task and not d.batches.task.done())):
            return
        try:
            setting = d.current()
            grant = d.grant(setting)
            now = d.clock()
            if (grant and setting["mode"] == "local" and json.loads(grant["binding"]).get("evolution") == SCHEMA
                    and d.batches.available(d.scope_of(setting), now)):
                with d.db:
                    d.db.execute("BEGIN IMMEDIATE")
                    self.schedule(setting, grant, now, brake_only=True)
        except (Rejected, sqlite3.Error, KeyError, ValueError):
            self.cancel()

    def schedule(self, setting, grant, now, *, brake_only=False):
        d, db = self.driver, self.driver.db
        scope = d.scope_of(setting)
        persona = d.core.store.persona
        binding = json.loads(grant["binding"])
        if (binding.get("evolution") != SCHEMA or persona.paused(scope[:2])
                or not chapters.consent(db, scope, grant["binding_hash"])
                or d.batches.summary(grant)["used"] >= binding["batch_limit"]):
            return
        # Immediate corrections stay newest first. Reflect a local day in
        # spoken order so a closing pleasantry cannot jump ahead of its topic.
        rows = db.execute("""
            SELECT n.source_event_id,n.quiet_since,x.conversation_id,n.state FROM memory_inbox n
            JOIN continuous_grants g ON g.id=n.grant_id JOIN experience_sources x USING(source_event_id)
            WHERE g.binding_hash=? AND n.state IN ('done','pending','dialogue') ORDER BY
            (n.state='pending') DESC, CASE WHEN n.state='pending' THEN x.history_seq END DESC,
            date(n.quiet_since/1000,'unixepoch','localtime') DESC, x.history_seq ASC
        """, (grant["binding_hash"],)).fetchall()
        available = None
        attempted = dict(db.execute("""SELECT attempt_id,sent_at FROM memory_batches
            WHERE binding_hash=? AND attempt_id GLOB 'grow_*'""", (grant["binding_hash"],)))
        for event, quiet, conversation, state in rows:
            mode = "brake" if state == "pending" else "reflect"
            if mode == "reflect" and (brake_only or now < quiet + 45_000):
                continue
            key = "grow_" + digest([mode, event])[:32]
            if key in attempted and attempted[key] is None:
                key += "_unsent"
            if key in attempted:
                continue
            learned = ledger.learned(persona, scope[:2], setting["permission_version"])
            self.slots = [item["id"] for item in learned]
            self.learned_refs = [ref for item in learned
                                 for ref in json.loads(persona.candidate(scope[:2], item["candidate_id"])["reason"])["refs"]]
            learned = [dict(slot=i, field=item["field_id"], target="" if item.get("axis") in organic.SELF
                            else item["target"], **item["pair"])
                       for i, item in enumerate(learned, 1)]
            request = LiveMemoryContextRequest(scope, "", d.core.recipient, d.core.live.snapshot())
            permission = continuity.grant(d.core.store, request)
            if not permission or permission[1] != grant["binding_hash"]:
                return
            if available is None:
                available = tuple(continuity.sources(d.core.store, request, permission, include_current=True, paired=True))
            target = next((r for r in available if r.source == event), None)
            if not target:
                continue
            self.provisional = {}
            for token, source, mid, version, stance in projection_gate.active_targets(
                    db, scope, permission[0], available, target, now):
                if len(self.provisional) >= 8:
                    break
                slot = len(learned) + 1
                self.provisional[slot] = token, {source}
                self.learned_refs.append(next(r.ref() for r in available if r.source == source))
                learned.append(dict(slot=slot, field=stance, target=token, scene=token, value=token))
            if mode == "brake" and not needs_brake(target.text, learned):
                continue
            lines, focus = select(tuple(
                r for r in available if r.conversation != conversation or r == target), conversation, mode)
            if not focus or focus[0].source != event:
                continue
            # Repeated practices can be withdrawn before trait promotion.
            # Reuse this reflection and its exact evidence, never send an
            # extra request or turn a provisional slot into a persona entry.
            if mode == "reflect":
                for token, sources in projection_gate.repeated(target.text, target, lines):
                    if len(self.provisional) >= 3 or any(token in r["value"] for r in learned):
                        continue
                    slot = len(learned) + 1
                    self.provisional[slot] = token, sources
                    learned.append(dict(slot=slot, field="habit", target="", scene=token, value=token))
            aliases = {}
            records = [dict(id=i, session=aliases.setdefault(r.conversation, len(aliases)+1),
                            day=r.day, owner=r.text) for i, r in enumerate(lines, 1)]
            # Keep the focus as a complete source. A bare numeric pointer was
            # sometimes read as an empty message, or as an index into user facts.
            payload = dict(mode=mode, learned=learned, completed=records[1:], focus=records[:1])
            self.previous = None
            if mode == "reflect":
                cut = chapters.consent(db, scope, grant["binding_hash"])["after"]
                self.previous = organic.adjacent(db, available, target, cut)
                if self.previous and self.previous not in lines:
                    lines = (*lines, self.previous)
            return self.start(key, scope, grant, binding, payload, lines, focus, permission, now)
        if not brake_only:
            self.consolidate(scope, grant, binding, now)

    def consolidate(self, scope, grant, binding, now):
        d, db = self.driver, self.driver.db
        approved = chapters.consent(db, scope, grant["binding_hash"])
        if not approved:
            return
        prior = chapters.latest(db, scope[:2])
        previous = json.loads(prior["reason"]) if prior and prior["status"] == "accepted" else {}
        cursor = max(previous.get("cursor", 0), approved["after"])
        if db.execute("""SELECT 1 FROM memory_inbox n JOIN continuous_grants g ON g.id=n.grant_id
                          WHERE g.binding_hash=? AND n.state IN ('pending','running')""",
                      (grant["binding_hash"],)).fetchone():
            return
        request = LiveMemoryContextRequest(scope, "", d.core.recipient, d.core.live.snapshot())
        permission = continuity.grant(d.core.store, request)
        if not permission or permission[1] != grant["binding_hash"]:
            return
        profile = d.core.store.persona.identity.get(scope[1])
        # Do not scan the archive every five seconds when the evidence has not changed.
        fingerprint = (scope, permission, stamp(db, scope), day(now), profile["version"],
                       tuple(prior[:3]) if prior else None, approved["after"])
        if getattr(self, "scanned", None) == fingerprint:
            return
        self.scanned = fingerprint
        reviews = dict(chapters.reviewing(d.core.store.persona, scope[:2], permission[0]))
        witnesses = {source for ids in reviews.values() for source in ids}
        # Retain the first and latest originals per lane for cross-week evidence.
        context = set(witnesses)
        for group in previous.get("groups", []):
            points = group["points"]
            context.update(p["source"] for p in points[:2] + points[-3:])
        originals = continuity.sources(d.core.store, request, permission, include_current=True,
                                       after=cursor, selected=context)
        lines = chapters.inputs(originals, approved["after"], now, cursor=cursor, witnesses=witnesses)
        if not lines or (not previous and len(lines) < 2):
            return
        refs = [r.ref() for r in lines]
        key = "chapter_" + digest([approved, profile["version"], refs, prior["id"] if prior else None, day(now)])[:32]
        if db.execute("SELECT 1 FROM memory_batches WHERE attempt_id=?", (key,)).fetchone():
            return
        self.review_ids = list(reviews)
        self.cursor = cursor
        self.prior = chapters.prior_layers(previous, lines)
        payload = chapters.payload(lines, profile["description"], cursor, reviews.values())
        self.memory_slots = {}
        for index, line in enumerate(lines, 1):
            if line.seq <= cursor:
                continue
            for token, source, _, _, stance in projection_gate.active_targets(
                    db, scope, permission[0], lines, line, now):
                reviewing = payload.setdefault("reviewing", [])
                slot = len(reviewing) + 1
                support = [n for n, r in enumerate(lines, 1) if r.source == source]
                reviewing.append(dict(slot=slot, support=support, target=token, field=stance))
                self.memory_slots[slot] = index, source, token
        self.start(key, scope, grant, binding, payload, lines, (), permission, now)

    def start(self, key, scope, grant, binding, payload, lines, focus, permission, now):
        d, db = self.driver, self.driver.db
        db.execute("INSERT INTO memory_batches VALUES (?,?,?,?,?,?,NULL,'running')",
                   (key, grant["id"], grant["binding_hash"], MODEL, day(now), now))
        self.snapshot = (scope, grant["id"], binding, stamp(db, scope), [r.ref() for r in lines])
        if focus:
            seen = {r.source for r in lines}
            for ref in self.learned_refs:
                if ref["source"] not in seen:
                    self.snapshot[4].append(ref)
                    seen.add(ref["source"])
        self.key = key
        self.task = d.batches.task = asyncio.create_task(self.run(key, payload, lines, focus, permission))
        self.task.add_done_callback(lambda task: self.retire() if task is self.task else None)

    async def duplicate(self, proposal, scope, permission):
        """Use the same warm local activity matcher for alternate surface labels."""
        d = self.driver
        engine = d.core.hybrid_recall
        if not engine or not engine.worker.encoder:
            return False
        domains = [(item["id"], item["domain"]) for item in ledger.entries.items(
            d.core.store.persona, scope[:2], permission)
            if item["field_id"] == proposal["field"] and (not item["target"] or not proposal.get("target")
                or item["target"] == proposal["target"] or item["manual"] or item["locked"])]
        if not domains:
            return False
        from .evolution_projection import scene_vectors
        try:
            scores = await asyncio.get_running_loop().run_in_executor(
                engine.pool, scene_vectors, engine.worker.encoder, domains, {}, proposal["scene"])
            return any(score >= .55 for score in scores.values())
        except (ValueError, RuntimeError, OSError):
            return True  # preserve the existing entries on encoder failure

    async def collect(self, key, binding, kind, turn, latest):
        d = self.driver
        payload = dict(turn=turn.seq, owner=turn.text, assistant=turn.reply)
        if kind == "resonance":
            payload.update(reaction=latest.text)
        instruction = chapters.CHOICE if kind == "choice" else chapters.RESONANCE

        def guard():
            self.check()
            if d.batches.summary(d.grant(d.current()))["used"] >= binding["batch_limit"]:
                raise Rejected("budget")

        try:
            async with asyncio.timeout(60):
                raw = await format_retry.messages(d, f"review_{kind}_{key}", binding, instruction,
                                                  json.dumps(payload, ensure_ascii=False), guard, kind)
            cue = organic.trace(raw, kind, turn, latest)
            growth_metrics.emit(lane=kind, phase="trace", valid=int(bool(cue)), reasons=[] if cue else ["empty"])
            return cue
        except (ValueError, KeyError, TypeError):
            growth_metrics.emit(lane=kind, phase="trace", valid=0, reasons=["evidence"])
        except (Rejected, TimeoutError, OSError, ProtocolError):
            growth_metrics.emit(lane=kind, phase="trace", valid=0, reasons=["transport"])

    async def assess(self, key, binding, cue):
        d = self.driver
        scope = self.snapshot[0][:2]
        grant = d.grant(d.current())
        job = await organic.match(d.core.store.persona, scope, cue, d.clock(), d.core.hybrid_recall)
        if not job or not grant or d.batches.summary(grant)["used"] >= binding["batch_limit"]:
            return None, None
        data, refs, _, _ = job
        known = {r["source"] for r in self.snapshot[4]}
        self.snapshot[4].extend(r for r in refs if r["source"] not in known)
        # The existing review receipt charges a single additional batch.
        def guard():
            self.check()
            if (not ledger.eligible(d.db, scope, ledger.active(d.db, scope), refs, d.clock()) or
                    d.batches.summary(d.grant(d.current()))["used"] >= binding["batch_limit"]):
                raise Rejected("invalidated")
        try:
            async with asyncio.timeout(60):
                purpose = "taste" if cue["axis"] in organic.SELF else "social"
                candidates = job[3] if "candidates" in data else None
                raw = await format_retry.messages(d, f"review_{purpose}_{key}", binding, chapters.DECIDE,
                                                  json.dumps(data, ensure_ascii=False), guard, "organic", candidates=candidates)
            return job, organic.verdict(raw, candidates)
        except (Rejected, TimeoutError, OSError, ProtocolError, ValueError, KeyError, TypeError):
            growth_metrics.emit(lane="organic", phase="abstain", persisted=0)
            return None, None

    async def run(self, key, payload, lines, focus, permission):
        d = self.driver
        scope, _, binding, _, _ = self.snapshot
        state = "invalidated"
        parsed = valid = saved = False
        cohort = "unknown"
        issues = set()
        try:
            self.check()
            chapter = payload["mode"] == "chapters"
            approval = chapters.consent(d.db, scope, permission[1])
            if not approval:
                raise Rejected("authorization_changed")
            outbound = dict(binding, chapter_approval=approval["approval"])
            async with asyncio.timeout(150 if chapter else 90):
                raw = await format_retry.messages(
                    d, key, outbound, chapters.INSTRUCTION if chapter else REFLECTION,
                    json.dumps(payload, ensure_ascii=False), self.check,
                    "reflection" if payload["mode"] == "reflect" else payload["mode"])
            if chapter:
                cohort = chapters.batch_kind(chapters.response(raw), payload["originals"])
                parsed = True
                result = chapters.parse(raw, lines, self.prior, issues=issues, cursor=self.cursor,
                                        notes_only=payload.get("notes_only", False))
                fresh = {r.source for r, entry in zip(lines, payload["originals"]) if entry["fresh"]}
                valid = any(p["source"] in fresh for group in result[0] for p in group["points"])
                if not valid:
                    issues.add("empty")
            else:
                result = parse(raw, payload["mode"], 1+len(payload["completed"]), issues=issues)
                parsed = True
                if result.get("proposal") and await self.duplicate(result["proposal"], scope, permission[0]):
                    result["proposal"] = None
                reviews = []
                if isinstance(result.get("signals"), dict) and result["signals"].get("boundary"):
                    try:
                        result["signals"] = signals(result["signals"], focus[0].text)
                    except (TypeError, ValueError, KeyError):
                        result["signals"] = None
                if (payload["mode"] == "reflect" and not result.get("stops") and not result["corrections"]
                        and not (isinstance(result.get("signals"), dict) and result["signals"].get("boundary"))):
                    for kind, turn in (("choice", focus[0]), ("resonance", self.previous)):
                        if not turn or not turn.reply or turn.seq <= approval["after"]:
                            continue
                        cue = await self.collect(key, outbound, kind, turn, focus[0])
                        if cue:
                            result[kind] = cue
                            job, decision = await self.assess(key, outbound, cue)
                            if decision:
                                reviews.append((cue, job, decision))
            with d.db:
                d.db.execute("BEGIN IMMEDIATE")
                self.check()
                if not d.db.execute("""SELECT 1 FROM memory_batches WHERE attempt_id=? AND state='running'
                                        AND sent_at IS NOT NULL""", (key,)).fetchone():
                    return
                if chapter:
                    try:
                        events = list(chapters.signals(raw, payload, lines))
                        active = []
                        for (i, slot, kind), signal in zip(events, chapters.response(raw)["signals"], strict=True):
                            if slot in self.memory_slots:
                                index, source, token = self.memory_slots[slot]
                                if i != index or kind != "boundary" or token not in signal["quote"]:
                                    raise ValueError("unbound memory")
                                active.append((lines[i-1], source, token))
                        for line, source, token in active:
                            projection_gate.withdraw(d.db, scope, line, {source}, tokens=[token], now=d.clock())
                            issues.add("boundary")
                        events = [event for event in events if event[1] not in self.memory_slots]
                    except (TypeError, ValueError, KeyError):
                        # An unknown slot cannot change a trait, nor discard
                        # separately verified original quotes and their cursor.
                        issues.add("stale_id")
                        events = []
                        result = (result[0], None)
                    if any(kind == "boundary" for _, _, kind in events):
                        issues.add("boundary")
                    chapters.soften(d.core.store.persona, scope[:2], self.review_ids, lines, events, d.clock())
                    saved = chapters.save(d.core.store.persona, scope[:2], permission[0], lines, result, d.clock(), key)
                    d.batches.end(key, "consolidated")
                    return
                if (result.get("proposal") and result["proposal"]["field"] not in SURFACE
                        and chapters.consent(d.db, scope, permission[1])):
                    result["proposal"] = None
                try:
                    stops = result.get("stops", [])
                    resolved = list(corrections(stops, payload["learned"], focus[0].text))
                    provisional, tokens = set(), []
                    for (i, _), stop in zip(resolved, stops, strict=True):
                        if i in self.provisional:
                            token, sources = self.provisional[i]
                            if token not in stop["quote"]:
                                raise ValueError("unbound correction")
                            provisional.update(sources)
                            tokens.append(token)
                    result["resolved"] = [(self.slots[i-1], entire) for i, entire in resolved if i <= len(self.slots)]
                    if provisional:
                        projection_gate.withdraw(d.db, scope, focus[0], provisional, tokens=tokens, now=d.clock())
                        issues.add("boundary")
                        result.pop("summary", None)
                        valid = True
                except (ValueError, TypeError, KeyError):
                    issues.add("stale_id")
                    result["proposal"] = None  # no mutation from a fabricated or ambiguous slot
                valid = valid or "summary" in result or bool(result.get("resolved"))
                if result.get("resolved"):
                    issues.add("boundary")
                ledger.apply(d.core.store.persona, scope[:2], permission[0], lines, focus, result, d.clock())
                if (payload["mode"] == "reflect" and not stops and not result["corrections"]
                        and "summary" in result and focus[0].source not in projection_gate.denied(d.db, scope)):
                    persona = d.core.store.persona
                    organic.explicit(persona, scope[:2], permission[0], result, focus[0], d.clock())
                    for cue, job, decision in reviews:
                        cid = organic.settle(persona, scope[:2], permission[0], cue, job, decision, d.clock())
                        growth_metrics.emit(lane="organic", phase="decision", persisted=int(bool(cid)),
                                            verdict=decision["verdict"])
                if result.get("duplicate_stop"):
                    issues.add("stale_id")
                    valid = "summary" in result
                saved = valid
                d.batches.end(key, "reflected")
        except Rejected as exc:
            if exc.args in (("invalid_output",), ("response_size_limit",)):
                state = "failed"
                issues.add("format")
            else:
                issues.add("invalidated")
        except asyncio.CancelledError:
            issues.add("cancelled")
            raise
        except (TimeoutError, OSError, ProtocolError, sqlite3.Error, TypeError, ValueError, KeyError, RecursionError) as exc:
            state = "failed"
            if isinstance(exc, TimeoutError):
                issues.add("timeout")
            elif isinstance(exc, sqlite3.Error):
                issues.add("storage")
            elif isinstance(exc, (OSError, ProtocolError)):
                issues.add("transport")
            else:
                issues.add("evidence" if parsed else "format")
        finally:
            self.snapshot = None
            with d.db:
                d.batches.end(key, state)
            sent, final = d.db.execute("SELECT sent_at,state FROM memory_batches WHERE attempt_id=?", (key,)).fetchone()
            if final == "invalidated":
                current = d.current()
                issues.add("window" if not current or d.scope_of(current) != scope else "invalidated")
            growth_metrics.batch(payload["mode"], sent is not None, parsed, valid,
                                 saved and final in ("consolidated", "reflected"), issues,
                                 cohort=cohort, consolidated=final == "consolidated")

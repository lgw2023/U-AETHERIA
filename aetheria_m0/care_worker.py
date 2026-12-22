"""Serialize reviewed care work on the existing single background batch lane."""
import asyncio
import json
import logging
import time
import sqlite3

from . import format_retry, care, care_contract as contract, continuity, evolution_ledger, evolution_projection, reply_status
from .batch_memory import day
from .cognitive import LiveMemoryContextRequest
from .identity import Rejected, new_id
from .memory import digest
from .typed_memory import check
from .wire import ProtocolError


def calendar_key(plan, through):
    return "care_" + digest([contract.PURPOSES[contract.CALENDAR], [plan["proof"], through]])[:36]


def next_attempt(db, base):
    # Exactly one fresh admission. A revoked/changed/cancelled job is terminal.
    row = db.execute("SELECT state FROM memory_batches WHERE attempt_id=?", (base,)).fetchone()
    if not row or row[0] == "running":
        return base
    if row[0] == "care_fence":
        retry = base + "_retry"
        if not db.execute("SELECT 1 FROM memory_batches WHERE attempt_id=? AND state<>'running'",
                          (retry,)).fetchone():
            return retry


class CareWorker:
    def __init__(self, core):
        self.core = core
        self.policy = core.proactive
        self.driver = core.continuous
        self.db = core.store.db
        self.task = self.job = None
        self.waiting_display = None

    def mark(self, stage, outcome="ok"):
        now = time.monotonic()
        if getattr(self, "checked_at", None) is not None:
            logging.getLogger(__name__).info("care purpose=%s stage=send_check result=ok elapsed_ms=%.2f",
                contract.PURPOSES[self.job[4]], (self.checked_at-self.stage_start)*1000)
            self.stage_start, self.checked_at = self.checked_at, None
        logging.getLogger(__name__).info("care purpose=%s stage=%s result=%s elapsed_ms=%.2f",
            contract.PURPOSES[self.job[4]], stage, outcome, (now-self.stage_start)*1000)
        self.stage_start = now

    def timed_guard(self, guard):
        def connected():
            self.mark("connect")
            guard()
            # Never emit telemetry between the final deadline check and writer.write().
            self.checked_at = time.monotonic()
        return connected

    def shown(self, event, outcome):
        if self.waiting_display and self.waiting_display[0] == event["event_id"]:
            elapsed = (time.monotonic() - self.waiting_display[1])*1000
            logging.getLogger(__name__).info("care stage=display result=%s elapsed_ms=%.2f", outcome, elapsed)
            self.waiting_display = None

    def request(self, scope):
        return LiveMemoryContextRequest(scope, "", self.core.recipient, self.core.live.snapshot())

    def calendar(self, scope, now):
        cutoff = care.latest(self.db, scope)
        for plan in care.plans(self.core.store, scope, now):
            # A terminal failure belongs to one plan and one history boundary.
            # Skip it without resending it or starving other independent plans.
            attempt = next_attempt(self.db, calendar_key(plan, cutoff))
            if not attempt:
                continue
            offered = care.read(self.db, scope, "offer/" + care.identity(plan))
            if offered and not offered.get("later"):
                continue
            prior = care.decision(self.db, scope, plan)
            if prior and (prior["state"] != "open" or prior["through"] >= cutoff):
                continue
            if care.read(self.db, scope, "stop/" + plan["mid"]):
                continue
            # Keep initial review and imminent changes. For a distant open
            # plan wait until the day before, or a full review page. A stale
            # cutoff never authorizes an invitation.
            base = prior.get("through", plan["seq"])
            request = self.request(scope)
            permission = continuity.grant(self.core.store, request)
            if not permission:
                return
            # Unavailable or ambiguous later input stops the old plan, never confirms it.
            # Corrections reuse the historical source. Superseded nodes
            # of that same sealed plan cannot block the fresh proof forever.
            rows = self.db.execute("""SELECT h.seq FROM conversation_history h
                JOIN conversation_turns q USING(operation) JOIN turns t USING(operation)
                WHERE (q.owner_id,q.character_id)=(?,?) AND h.kind='user' AND t.state='completed'
                  AND t.session IS NOT 'local-control' AND h.seq>?
                  AND NOT EXISTS (
                    SELECT 1 FROM memory_events e JOIN memory_evidence l ON l.id=e.source_evidence_id
                    JOIN experience_sources x USING(source_event_id)
                    WHERE e.memory_id=? AND e.version<? AND x.history_seq=h.seq
                      AND NOT EXISTS (SELECT 1 FROM memory_source_links other
                        WHERE other.evidence_id=l.id AND other.memory_id<>e.memory_id))
                ORDER BY h.seq LIMIT 9""",
                (*scope[:2], base, plan["mid"], plan["version"])).fetchall()
            if prior and len(rows) < 8 and now < plan["midnight"] - 25 * 3600000:
                continue
            lines = {}
            if rows and len(rows) <= 8:
                for line in continuity.sources(self.core.store, request, permission, include_current=True):
                    if line.seq <= base:
                        break
                    lines[line.seq] = line.text
            if any(r[0] not in lines for r in rows):
                continue
            return dict(plan=plan, through=cutoff, attempt=attempt, later=[lines[r[0]] for r in rows])

    def mention(self, scope, now):
        # Resolve only the exact operation whose opening included this proof.
        for plan in care.plans(self.core.store, scope, now):
            token = care.identity(plan)
            pending = care.read(self.db, scope, "check/" + token)
            if not pending:
                continue
            event = pending["event"]
            proof = care.read(self.db, scope, "event/" + event)
            if (proof.get("signature") != plan["proof"] or proof["receipt"] != plan["receipt"]
                    or proof["grant"] != digest(care.active(self.db, scope, now))
                    or care.read(self.db, scope, "stop/" + plan["mid"])):
                continue
            attempt = next_attempt(self.db, "care_" + digest(["mention", event])[:36])
            if not attempt:
                continue
            item = care.materialize(self.db, scope, plan, proof["cutoff"])
            request = self.request(scope)
            permission = continuity.grant(self.core.store, request)
            if not item or not permission:
                continue
            for line in continuity.sources(self.core.store, request, permission, include_current=True):
                if line.seq <= proof["cutoff"]:
                    break
                op = self.db.execute("SELECT operation FROM experience_sources WHERE source_event_id=?",
                                     (line.source,)).fetchone()[0]
                if "chat-" + digest(op) != event:
                    continue
                reply = reply_status.reference(self.core.store, line.source, self.core.recipient)
                if reply:
                    return dict(attempt=attempt, proof=proof, event=event,
                                payload=dict(topic=item["topic"], day=item["day"], owner=line.text, assistant=reply))
                break

    def status(self, scope, now, since):
        if self.core.store.persona.paused(scope[:2]):
            return
        authority = evolution_ledger.active(self.db, scope[:2])
        paired = care.read(self.db, scope, "dialogue")
        cross = (authority and paired.get("purpose") == "paired_history_v2"
                 and paired.get("binding") == authority[2] and paired.get("permission") == authority[1])
        from .projection_gate import denied, permits
        blocked = denied(self.db, scope)
        for cid, at, data in evolution_ledger.observations(self.db, scope[:2]):
            if at < since:
                break
            if ((data["conversation"] != scope[2] and not cross) or data.get("responded_checked")
                    or not permits(blocked, data["refs"]) or data["at"] < since
                    or not evolution_ledger.eligible(self.db, scope[:2], authority, data["refs"], now)):
                continue
            if self.db.execute("SELECT 1 FROM memory_batches WHERE attempt_id=? AND state<>'running'",
                               ("care_" + digest([contract.PURPOSES[contract.STATUS], cid])[:36],)).fetchone():
                continue
            source = data["source"]
            owner = self.db.execute("""SELECT h.content FROM experience_sources x
                JOIN conversation_history h ON h.seq=x.history_seq WHERE x.source_event_id=?""",
                (source,)).fetchone()[0]
            signal = data.get("signals")
            if signal and signal.get("event") == "none" and not signal.get("cooperate") and data["mood"] == "neutral":
                # A neutral aside has no open event to settle. Explicit
                # questions still need a check against the actual answer.
                if not set(owner).intersection("?？"):
                    continue
            reply = reply_status.reference(self.core.store, source, self.core.recipient)
            if reply:
                return dict(cid=cid, data=data, owner=owner, assistant=reply)

    def bubble(self, scope, now):
        p = self.policy.presence
        if (not p or p.scope != scope or not p.care_ready or not p.cognition_idle
                or self.policy.gate(p, self.policy.settings(scope), now, self.policy.monotonic())):
            return
        choice = care.choose(self.policy, scope, now)
        if choice:
            payload, proof = choice
            prompt = evolution_projection.project(self.core.store, self.request(scope), now, True)
            return dict(proof=proof, payload=payload, surface=p.surface, since=p.since,
                        guidance=prompt[0] if prompt else {}, dependence=prompt[1] if prompt else None)

    def schedule(self, scope, grant, now):
        approval = care.active(self.db, scope, now)
        d = self.driver
        if (not approval or not self.core.natural_chat or self.core.intent_pending
                or d.batches.summary(grant)["used"] >= json.loads(grant["binding"])["batch_limit"]):
            return False
        for purpose, compute in ((contract.MENTION, lambda: self.mention(scope, now)),
                                 (contract.CALENDAR, lambda: self.calendar(scope, now)),
                                 (contract.BUBBLE, lambda: self.bubble(scope, now)),
                                 (contract.STATUS, lambda: self.status(scope, now, approval["since"]))):
            try:
                data = compute()
            except (Rejected, TypeError, KeyError, ValueError):
                continue
            if not data:
                continue
            if purpose == contract.STATUS:
                identity = data["cid"]
            elif purpose == contract.BUBBLE:
                identity = [data["proof"], care.read(self.db, scope, "offer/" + data["proof"]["token"])]
            key = (data["attempt"] if purpose in (contract.CALENDAR, contract.MENTION)
                   else "care_" + digest([contract.PURPOSES[purpose], identity])[:36])
            if self.db.execute("SELECT 1 FROM memory_batches WHERE attempt_id=?", (key,)).fetchone():
                continue
            self.db.execute("INSERT INTO memory_batches VALUES(?,?,?,?,?,?,NULL,'running')",
                            (key, grant["id"], grant["binding_hash"], care.MODEL, day(now), now))
            self.job = (key, scope, grant["id"], approval, purpose, data)
            self.task = d.batches.task = asyncio.create_task(self.run())
            self.task.add_done_callback(self.retire)
            return True
        return False

    def retire(self, task):
        if task is self.task and self.job:
            with self.db:
                self.driver.batches.end(self.job[0], "invalidated")
            self.job = None

    def current(self):
        key, scope, grant_id, approval, purpose, data = self.job
        d = self.driver
        now = d.clock()
        grant = d.grant(d.current(scope))
        check(grant and grant["id"] == grant_id and not self.policy.busy()
              and d.batches.available(scope, now) and care.active(self.db, scope, now) == approval
              and d.api_binding(ready=False)[1] == json.loads(grant["binding"]))
        if purpose == contract.STATUS:
            current = self.status(scope, now, approval["since"])
        elif purpose == contract.MENTION:
            current = self.mention(scope, now)
        elif purpose == contract.CALENDAR:
            current = self.calendar(scope, now)
        else:
            current = self.bubble(scope, now)
        check(current == data)
        return json.loads(grant["binding"])

    def invalidate(self):
        if self.job and not self.task.done():
            try:
                self.current()
            except (Rejected, ValueError, TypeError, KeyError, sqlite3.Error):
                self.task.cancel()

    async def audit(self, binding, message, payload):
        # A second independent decision receives no history or style. Charge another batch.
        key, scope, grant_id, approval, purpose, data = self.job
        d = self.driver
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self.current()
            grant = d.grant(d.current(scope))
            check(d.batches.summary(grant)["used"] < binding["batch_limit"])
            check(self.db.execute("SELECT 1 FROM memory_batches WHERE attempt_id=? AND sent_at IS NOT NULL",
                                  (key,)).fetchone())
            d.batches.end(key, "draft")
            key += "_audit"
            now = d.clock()
            self.db.execute("INSERT INTO memory_batches VALUES(?,?,?,?,?,?,NULL,'running')",
                            (key, grant_id, grant["binding_hash"], care.MODEL, day(now), now))
            self.job = key, scope, grant_id, approval, purpose, data
        instruction = contract.AUDIT
        async with asyncio.timeout(40):
            raw = await format_retry.messages(
                d, key, dict(binding, care_purpose=contract.PURPOSES[instruction]), instruction,
                json.dumps(dict(payload, draft=message), ensure_ascii=False), self.current,
                contract.PURPOSES[instruction], wrap=self.timed_guard)
        result = contract.audit_result(raw)
        self.mark("audit", result)
        return result == "pass"

    async def run(self):
        key, scope, _, _, purpose, data = self.job
        d = self.driver
        state = "invalidated"
        self.checked_at = None
        started = self.stage_start = time.monotonic()
        stage = "admission"
        retryable = purpose in (contract.CALENDAR, contract.MENTION)
        try:
            binding = self.current()
            binding.update(care_authorization=contract.controls(), care_purpose=contract.PURPOSES[purpose])
            if purpose == contract.MENTION:
                payload = data["payload"]
            elif purpose == contract.STATUS:
                payload = dict(owner=data["owner"], assistant=data["assistant"])
            elif purpose == contract.CALENDAR:
                payload = {k: data["plan"][k] for k in ("original", "plan", "day", "spoken_date", "event_date")}
                payload["later"] = data["later"]
            else:
                payload = dict(data["payload"], **data["guidance"])
                payload["required_verbatim"] = contract.required_verbatim(data["payload"])
            self.mark("admission")
            stage = "transport"
            async with asyncio.timeout(60):
                raw = await format_retry.messages(d, key, binding, purpose, json.dumps(payload, ensure_ascii=False),
                                                  self.current, contract.PURPOSES[purpose], wrap=self.timed_guard)
            self.mark("response")
            stage = "recheck"
            if purpose == contract.BUBBLE:
                from .proactive_generation import check_invitation, result_text
                stage = "draft"
                message, outcome = check_invitation(result_text(raw), payload)
                self.mark("draft", outcome)
                stage = "recheck"
                if message:
                    stage = "audit"
                    if not await self.audit(binding, message, data["payload"]):
                        message = None
                    stage = "recheck"
                key = self.job[0]
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                self.current()
                check(self.db.execute("""SELECT 1 FROM memory_batches WHERE attempt_id=?
                    AND sent_at IS NOT NULL AND state='running'""", (key,)).fetchone())
                if retryable:
                    stage = "format"
                    result = (contract.review(raw, data["plan"]) if purpose == contract.CALENDAR
                              else contract.mentioned(raw, data["payload"]))
                self.mark("recheck")
                stage = "publish"
                if purpose == contract.MENTION:
                    if result:
                        care.reserve(self.policy, scope, d.clock(), data["proof"], data["event"])
                    care.write(self.db, scope, "check/" + data["proof"]["token"])
                elif purpose == contract.CALENDAR:
                    care.write(self.db, scope, "plan/" + data["plan"]["proof"], through=data["through"], **result)
                elif purpose == contract.STATUS:
                    observation = data["data"]
                    signal = observation.get("signals") or {}
                    event = signal.get("quote", "") if signal.get("event") == "open" else ""
                    summary = reply_status.summary(data["owner"], observation["mood"], raw, excerpt=event)
                    self.db.execute("""UPDATE evolution_candidates SET reason=? WHERE id=? AND status='accepted'""",
                        (json.dumps(dict(observation, summary=summary, responded_checked=True,
                                              addressed=json.loads(raw)["addressed"])), data["cid"]))
                else:
                    if message:
                        self.deliver(scope, data, message, d.clock())
                d.batches.end(key, "care_done")
            self.mark("publish")
            state = "care_done"
        except Rejected as exc:
            if retryable and stage == "transport":
                if exc.args == ("invalid_output",):
                    state = "care_format"
                elif exc.args == ("invalidated",) and time.monotonic() - started >= 2:
                    sent = self.db.execute("SELECT sent_at FROM memory_batches WHERE attempt_id=?", (key,)).fetchone()
                    if sent and sent[0] is None:
                        try:
                            self.current()
                        except Rejected:
                            pass
                        else:
                            state = "care_fence"
        except contract.Unsupported:
            state = "care_unsupported"
        except (TimeoutError, ConnectionError, asyncio.IncompleteReadError):
            state = "care_transient" if retryable and stage == "transport" else "failed"
        except (OSError, ProtocolError, sqlite3.Error, TypeError, ValueError, KeyError, RecursionError):
            state = "care_format" if stage == "format" else "failed"
        finally:
            key = self.job[0]
            if state != "care_done":
                logging.getLogger(__name__).warning("care purpose=%s stage=%s state=%s retry=%d elapsed_ms=%d",
                    contract.PURPOSES[purpose], stage, state, key.endswith("_retry"), (time.monotonic()-started)*1000)
            self.job = None
            with self.db:
                d.batches.end(key, state)

    def deliver(self, scope, data, message, now):
        p, event = self.policy.presence, new_id()
        proof = data["proof"]
        self.waiting_display = event, time.monotonic()
        care.reserve(self.policy, scope, now, proof, event)
        self.db.execute("""INSERT INTO proactive_events(event_id,owner_id,character_id,conversation_id,
            permission_version,conversation_version,context_generation,settings_version,surface_id,
            policy_version,reason,message,due_at,created_at,expires_at,status,content_mode)
            VALUES (?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,'pending','model')""",
            (event, *scope, *p.stamp, proof["settings"], p.surface, care.REASON, message, now, now, now+90000))
        if data["dependence"]:
            care.write(self.db, scope, "style/" + event, proof=data["dependence"]["proof"])

    def valid(self, event, now):
        p = self.policy.presence
        if not p or (event["status"] != "displayed" and not (p.care_ready and p.cognition_idle)):
            return False
        choice = care.choose(self.policy, p.scope, now, reserved=event["event_id"])
        if not choice or choice[1] != care.read(self.db, p.scope, "event/" + event["event_id"]):
            return False
        old = care.read(self.db, p.scope, "style/" + event["event_id"])
        if old:
            prompt = evolution_projection.project(self.core.store, self.request(p.scope), now, True)
            if not prompt or prompt[1]["proof"] != old["proof"]:
                return False
        return True

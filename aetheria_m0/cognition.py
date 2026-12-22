"""Local, transaction-owned discovery at the completed turn boundary."""

from . import assisted_claim, full_message_claim, role_observation
from .assisted_memory import hash_text
from .memory_relevance import current_only
from .schema_pipeline import MEMORY_SCHEMA
from .memory_extraction_v3 import SCHEMA as V3
from .schema_v2 import ENABLED
from .owner_fact_patterns import FACTS
from .identity import Rejected, now_ms

RULES = "whole-owner-zh-3"
DAY = 86_400_000

def classify(text):
    if not isinstance(text, str) or not 1 <= len(text) <= 180 or len(text.encode(errors="surrogatepass")) > 720:
        return None
    for topic, pattern in FACTS.items():
        if pattern.fullmatch(text) and assisted_claim.editable(topic, text):
            try:
                assisted_claim.selection(text, 0, len(text))
            except Rejected:
                return None
            return "owner_fact", topic
    topics = role_observation.report_topics(text)
    return ("observation", topics[0]) if topics else None


def discover(store, operation, clock=now_ms):
    db = store.db
    row = db.execute("""
        SELECT s.id,s.character_id,x.source_event_id,x.history_seq,x.received_at,x.occurred_at,h.content,s.opened_at
        FROM conversation_turns q JOIN cognition_scopes s ON s.conversation_id=q.conversation_id
        JOIN conversation_history h ON h.operation=q.operation AND h.entry_key='user'
        JOIN experience_sources x ON x.history_seq=h.seq AND x.actor_id=s.actor_id
        WHERE q.operation=? AND q.withdrawn_at IS NULL AND s.mode='local' AND h.seq>s.after_seq
        AND q.context_generation=s.context_generation AND h.kind='user'
        AND NOT EXISTS(SELECT 1 FROM memory_suppressed_turns b WHERE b.operation=q.operation)
        """, (operation,)).fetchone()
    if not row:
        return
    now = clock()
    if store.memory.batch:
        # Even a private or otherwise ineligible turn resets conversation silence.
        db.execute("UPDATE memory_inbox SET quiet_since=? WHERE scope_id=? AND state='pending'", (now,row["id"]))
    if store.memory.batch:
        from .turn_privacy import exchange, sensitive_turn
        reply = "\n".join(r[0] for r in db.execute(
            "SELECT content FROM conversation_history WHERE operation=? AND kind='assistant' ORDER BY seq", (operation,)))
        # Owner restrictions may still need a local-only receipt below.
        if exchange(row["content"], reply, observe=True, discovery_at=row["occurred_at"]) == "assistant":
            return
    if current_only(row["content"]):
        return
    grant = db.execute("""SELECT id,json_extract(binding,'$.purpose') AS purpose,
                       json_extract(binding,'$.discovery_rules') AS rules FROM continuous_grants
                       WHERE scope_id=? AND enabled=1 AND (starts_at<=? OR
                       (expires_at=0 AND json_extract(binding,'$.discovery_rules')='memory_batch_v1')) AND after_seq<?
                       AND (expires_at>? OR (expires_at=0 AND ((? AND json_extract(binding,'$.dev_unlimited')=1)
                           OR json_extract(binding,'$.discovery_rules')='memory_batch_v1')))""",
                       (row["id"], now, row["history_seq"], now, getattr(store.memory,"dev_continuous",False))).fetchone()
    # discover runs in the completion transaction. The inbox primary key and
    # batch_scope trigger fence replay and pre-consent history, even across sleep.
    durable = bool(store.memory.batch and grant and grant["rules"] == "memory_batch_v1")
    if not durable and (now < max(row["opened_at"], row["received_at"]) or now-row["received_at"] >= DAY):
        return
    rules = RULES
    structured = getattr(store.memory, "schema_pipeline", False)
    if structured:
        if grant and grant["rules"] == "memory_batch_v1" and store.memory.batch:
            if db.execute("SELECT 1 FROM memory_inbox WHERE source_event_id=?", (row["source_event_id"],)).fetchone():
                return
            if grant["purpose"] == full_message_claim.PURPOSE and full_message_claim.structured_source(row["content"]):
                db.execute("""INSERT INTO memory_inbox VALUES (?,?,?,?,?,?,?,'pending',NULL,NULL)
                              ON CONFLICT(source_event_id) DO NOTHING""",
                           (row["source_event_id"], row["id"], grant["id"], hash_text(row["content"]),
                            now, now, 0))
            elif (grant["purpose"] == full_message_claim.PURPOSE
                    and full_message_claim.eligible_source(row["content"], dialogue=True)
                    and not sensitive_turn(row["content"]) and db.execute("""
                        SELECT 1 FROM continuous_grants g JOIN cognition_scopes s ON s.id=g.scope_id
                        JOIN proactive_receipts r USING(owner_id,character_id)
                        WHERE g.id=? AND r.request_key='m4/'||s.character_id||'/dialogue'
                          AND json_extract(r.result,'$.purpose')='paired_history_v2'
                          AND json_extract(r.result,'$.binding')=g.binding_hash
                          AND json_extract(r.result,'$.permission')=s.permission_version
                    """, (grant["id"],)).fetchone()):
                # Reviewed dialogue/observation only. Never queue these for
                # fact extraction, auto-save or a new restricted memory card.
                db.execute("""INSERT INTO memory_inbox VALUES (?,?,?,?,?,?,0,'dialogue',NULL,NULL)""",
                           (row["source_event_id"], row["id"], grant["id"], hash_text(row["content"]), now, now))
            elif (store.memory.category_policy and db.execute(
                    "SELECT json_type(binding,'$.policy')='object' FROM continuous_grants WHERE id=?",
                    (grant["id"],)).fetchone()[0] and (full_message_claim.SENSITIVE.search(row["content"])
                    or full_message_claim.PRIVATE_OR_ACTION.search(row["content"]))):
                from .memory_policy import restricted
                restricted(store, row)
            return
        protocol = V3 if ENABLED else MEMORY_SCHEMA
        if (not grant or grant["purpose"] != full_message_claim.PURPOSE or grant["rules"] != protocol
                or not full_message_claim.structured_source(row["content"])):
            return
        match, rules = ("full_message", ""), protocol
    else:
        match = classify(row["content"])
    if (not structured and grant and grant["purpose"] in (full_message_claim.PURPOSE, full_message_claim.LEGACY_PURPOSE)
            and (not match or match[0] != "observation")):
        if not full_message_claim.discovery_input(row["content"]):
            return
        match = ("full_message", "")
        rules = (full_message_claim.LEGACY_RULES if grant["purpose"] == full_message_claim.LEGACY_PURPOSE
                 else full_message_claim.RULES)
    if not match:
        return
    db.execute("UPDATE cognition_opportunities SET status='expired' WHERE status='pending' AND expires_at<=?", (now,))
    counts = db.execute("SELECT count(*),count(*) FILTER(WHERE character_id=?) FROM cognition_opportunities WHERE status='pending'",
                        (row["character_id"],)).fetchone()
    db.execute("""INSERT INTO cognition_opportunities VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(source_event_id) DO NOTHING""",
               (row["source_event_id"], row["id"], row["character_id"], *match, rules,
                hash_text(row["content"]), now, row["received_at"]+DAY, "queue_full" if counts[0]>=32 or counts[1]>=16 else "pending",
                grant[0] if grant and match[0] in ("owner_fact", "full_message") else None))

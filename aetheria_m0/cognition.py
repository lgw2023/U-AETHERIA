"""Local, transaction-owned discovery at the completed turn boundary."""

from . import assisted_claim, full_message_claim, role_observation
from .assisted_memory import hash_text
from .memory_relevance import current_only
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
    if text.startswith(("我注意到你", "我观察到你", "刚才你", "这次你", "你刚才", "你刚听完", "你这次")):
        for topic in role_observation.TOPICS:
            try:
                role_observation.selection(text, 0, len(text), topic)
            except Rejected:
                continue
            return "observation", topic
    return None


def discover(store, operation, clock=now_ms):
    db = store.db
    row = db.execute("""
        SELECT s.id,s.character_id,x.source_event_id,x.history_seq,x.received_at,h.content,s.opened_at
        FROM conversation_turns q JOIN cognition_scopes s ON s.conversation_id=q.conversation_id
        JOIN conversation_history h ON h.operation=q.operation AND h.entry_key='user'
        JOIN experience_sources x ON x.history_seq=h.seq AND x.actor_id=s.actor_id
        WHERE q.operation=? AND q.withdrawn_at IS NULL AND s.mode='local' AND h.seq>s.after_seq
        AND q.context_generation=s.context_generation AND h.kind='user'
        AND NOT EXISTS(SELECT 1 FROM memory_suppressed_turns b WHERE b.operation=q.operation)
        """, (operation,)).fetchone()
    if not row or current_only(row["content"]):
        return
    now = clock()
    if now < max(row["opened_at"],row["received_at"]) or now-row["received_at"]>=DAY:
        return
    grant = db.execute("""SELECT id,json_extract(binding,'$.purpose') AS purpose FROM continuous_grants
                       WHERE scope_id=? AND enabled=1 AND starts_at<=? AND expires_at>? AND after_seq<?""",
                       (row["id"], now, now, row["history_seq"])).fetchone()
    rules = RULES
    if grant and grant["purpose"] in (full_message_claim.PURPOSE, full_message_claim.LEGACY_PURPOSE):
        if not full_message_claim.discovery_input(row["content"]):
            return
        match = ("full_message", "")
        rules = (full_message_claim.LEGACY_RULES if grant["purpose"] == full_message_claim.LEGACY_PURPOSE
                 else full_message_claim.RULES)
    else:
        match = classify(row["content"])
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

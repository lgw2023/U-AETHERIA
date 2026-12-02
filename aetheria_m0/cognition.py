"""Local, transaction-owned discovery at the completed turn boundary."""
import re

from . import assisted_claim, role_observation
from .assisted_memory import hash_text
from .identity import Rejected, now_ms

RULES = "whole-owner-zh-1"
DAY = 86_400_000

# A closed grammar over complete messages. A25's selection and registered
# topic checks still apply, including its stricter exclusions.
WHEN = r"(?:(?:工作日里?|周末|每天|每晚|早上|睡前)[，,]?)?"
DRINK = r"(?:不加糖的|无糖|冰滴|冰|热|淡|浓|桂花|茉莉|柚子|薄荷|海盐)?(?:咖啡|拿铁|美式|红茶|绿茶|花茶|茶|豆浆|果汁|牛奶|可可)"
PATTERNS = {
    "preference.drink": WHEN + r"我(?:最近|现在|平时|早上|睡前)?(?:(?:更喜欢|喜欢|更爱|爱|偏爱|习惯|倾向于)(?:喝|饮用)?|喝|饮用)" + DRINK,
    "preference.food": WHEN + r"我(?:最近|平时)?(?:更喜欢|喜欢|爱|习惯)吃(?:清淡的|微辣的)?(?:意面|面条|米饭|蔬菜|早餐)|我吃意面时喜欢清淡口味",
    "interest.reading": WHEN + r"我(?:最近|平时|睡前)?(?:喜欢|爱|习惯)(?:阅读|读|看)(?:航海|推理|科幻|历史)?(?:小说|散文|诗集|漫画)",
    "preference.communication": r"(?:回复太长时[，,]我倾向于先看摘要|我(?:更喜欢|喜欢)(?:简短|详细|分点)的(?:回答|回复|解释))",
    "schedule.workday": r"我的工作日是周[一二三四五六日](?:到周[一二三四五六日])?",
    "schedule.routine": r"我(?:每天|每晚|每早|每周[一二三四五六日]|周末|睡前)(?:有整理书桌的习惯|整理书桌|读书|散步)",
}
FACTS = {topic: re.compile("(?:" + pattern + ")[。！!]?", re.UNICODE) for topic, pattern in PATTERNS.items()}


def classify(text):
    if not isinstance(text, str) or not 1 <= len(text) <= 180 or len(text.encode()) > 720:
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
    if not row or not (match := classify(row["content"])):
        return
    now = clock()
    if now < max(row["opened_at"],row["received_at"]) or now-row["received_at"]>=DAY:
        return
    db.execute("UPDATE cognition_opportunities SET status='expired' WHERE status='pending' AND expires_at<=?", (now,))
    counts = db.execute("SELECT count(*),count(*) FILTER(WHERE character_id=?) FROM cognition_opportunities WHERE status='pending'",
                        (row["character_id"],)).fetchone()
    grant = db.execute("""SELECT id FROM continuous_grants WHERE scope_id=? AND enabled=1
                       AND starts_at<=? AND expires_at>? AND after_seq<?""",
                       (row["id"], now, now, row["history_seq"])).fetchone()
    db.execute("""INSERT INTO cognition_opportunities VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(source_event_id) DO NOTHING""",
               (row["source_event_id"], row["id"], row["character_id"], *match, RULES,
                hash_text(row["content"]), now, row["received_at"]+DAY, "queue_full" if counts[0]>=32 or counts[1]>=16 else "pending",
                grant[0] if grant and match[0]=="owner_fact" else None))

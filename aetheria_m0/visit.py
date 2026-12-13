"""Keep a short account of a visit as separately reviewed, verbatim messages."""
from hashlib import sha256
import re

PREFIX = "interaction.progress.visit."
# The interval for automatic discovery is ten minutes. Do not connect the
# next eligible turn by skipping over a message that was never discovered.
MAX_GAP_MS = 20 * 60_000
PLACE = r"(?P<place>那[家间座所栋个][一-鿿]{1,9}(?:店|铺|馆|院|楼|屋|房|园|场|站|厅|社|坊|室))"
SIGHTING = re.compile(
    rf"(?:对了[，,])?(?:(?:我(?:今天|刚才|刚刚)?|(?:今天|刚才|刚刚)我?)又?"
    rf"(?:路过|经过|走到|看见|看到了|绕到)|(?:今天|刚才)我?(?:顺着|照着|沿着)(?:走|骑)了一遍[。，,])"
    rf"{PLACE}[，,]?(?:居然|竟然|果然|竟|真的)?还(?:在|开着|在营业)[。！!]?"
)
STOP = re.compile(
    r"我(?:那天|当时|刚才)?没(?:有)?(?:进去|进门|进去看)[，,](?:我)?(?:就|只)?在(?:门口|门外|外面)"
    r"(?:站|等|停|坐|待|看)了(?:一?会儿?|一下|一阵子?)[。！!]?"
)
MEANING = re.compile(
    r"(?:嗯[，,])?(?:我)?(?:跟|和)(?:怀念|遗憾|伤感|想念|感伤|难过)没(?:什么)?关系[。，,]"
    r"(?:我)?(?:就是|只是)(?:没想到|意外)(?:它)?还(?:在|开着|在营业)[。！!]?"
)
LATER = re.compile(rf"后来我又去了{PLACE}[，,]这次我(?:真的|倒是)?进(?:去|门)了[。！!]?")
SHARE = re.compile(rf"(?:今天|这次|刚才)我?(?:倒是|终于|总算)?(?:真的|真)?进了{PLACE}[。！!]?")
ASK = re.compile(
    rf"{PLACE}[，,](?:(?:我(?P<when>那天|那次|当时|后来)|(?P<before>那天|那次|当时|后来)我)(?:到底)?(?:进去|进门)了(?:吗|没)|"
    r"我(?P<feeling>那天|那次|当时)是因为(?:怀念|遗憾|伤感|想念|感伤|难过)吗)[？?]?"
)
UNSAFE = re.compile(r"你|他|她|它|我|说|问|猜|想|听|据|不|没|另|新开|和|又去|还是|可能|假|请|指令|回答|打印|输出|忘|别|那.*那")
PARENT = {"stop": "seen", "meaning": "stop"}


def key(text):
    return sha256(text.encode()).hexdigest()


def account(text):
    if STOP.fullmatch(text):
        return "stop"
    if MEANING.fullmatch(text):
        return "meaning"
    for pattern, phase in ((SIGHTING, "seen"), (LATER, "later")):
        match = pattern.fullmatch(text)
        if match and not UNSAFE.search(match["place"]):
            return phase + "." + key(match["place"])
    return None


def lookup(text):
    if m := ASK.fullmatch(text):
        phase = "meaning" if m["feeling"] else "later" if (m["when"] or m["before"]) == "后来" else "stop"
    elif m := SHARE.fullmatch(text):
        phase = "share"
    else:
        return None
    if not UNSAFE.search(m["place"]):
        return phase, key(m["place"])
    return None


def predecessor(db, attempt, phase):
    """Bind only to the immediate user turn, under the very same discovery grant.

    Use metadata only. Neither the previous quote nor the assistant reply
    is in the discovery prompt. A candidate alone never permits live recall.
    """
    row = db.execute("""
        SELECT c.topic FROM experience_sources x
        JOIN conversation_turns t ON t.operation=x.operation
        JOIN conversation_turns p ON p.rowid=(
            SELECT max(b.rowid) FROM conversation_turns b
            WHERE (b.owner_id,b.character_id,b.conversation_id)=(t.owner_id,t.character_id,t.conversation_id)
              AND b.rowid<t.rowid)
        JOIN experience_sources y ON y.operation=p.operation AND y.actor_id=x.actor_id
        JOIN continuous_attempts a ON a.source_event_id=y.source_event_id
        JOIN continuous_results r ON r.attempt_id=a.attempt_id
        JOIN memory_candidates c ON c.id=r.candidate_id
        WHERE x.source_event_id=? AND a.grant_id=? AND c.status IN ('pending','accepted')
          AND p.context_generation=t.context_generation AND p.withdrawn_at IS NULL
          AND x.received_at-y.received_at BETWEEN 0 AND ?
          AND NOT EXISTS (SELECT 1 FROM memory_suppressed_sources WHERE evidence_id=r.evidence_id)
    """, (attempt["source_event_id"], attempt["grant_id"], MAX_GAP_MS)).fetchone()
    if row and row["topic"].startswith(PREFIX + PARENT[phase] + "."):
        return key(row["topic"])
    return None


def select(db, scope, subject, query, rows, dependencies):
    if dependencies is None:
        return []
    phase = "later" if query.phase == "later" else "seen"
    prefix = PREFIX + phase + "." + query.anchor + "."
    # Count competing roots even if one is not authorized for chat. Do not
    # inspect the hidden text or pick whichever version was reviewed last.
    roots = db.execute("""
        SELECT i.id FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
        WHERE (i.owner_id,i.character_id,i.subject_actor_id)=(?,?,?)
          AND i.topic GLOB ? AND v.status='active'
          AND NOT EXISTS (SELECT 1 FROM memory_tombstones t WHERE t.memory_id=i.id)
        LIMIT 2
    """, (*scope[:2], subject, prefix + "*")).fetchall()
    if len(roots) != 1:
        return []
    chain = [r for r in rows if r["id"] == roots[0]["id"] and r["topic"].startswith(prefix)]
    if len(chain) != 1:
        return []
    if phase != "later":
        for part in (("stop", "meaning") if query.phase == "meaning" else ("stop",)):
            suffix = "." + key(chain[-1]["topic"])
            children = [r for r in rows if r["topic"].startswith(PREFIX + part + ".")
                        and r["topic"].endswith(suffix)]
            if len(children) != 1:
                return []
            chain.extend(children)
    dependencies.extend(chain)
    return chain


def recent(db, scope, query, turns, now):
    """Prefer an uninterrupted, already visible account over a library match."""
    if not turns or not query or query.field != "visit" or query.phase == "share":
        return 0
    # Most recent first. An answer can still be unknown when only the
    # sighting was mentioned. Never fill that gap from a different visit.
    parts = []
    for turn in turns[:3]:
        entry = turn.value["entries"][0]
        if (turn.generated_at is None or not 0 <= now - turn.generated_at <= MAX_GAP_MS
                or not turn.reference["assistant_included"] or entry["role"] != "user"):
            return 0
        part = account(entry["text"])
        if part not in PARENT:
            break
        parts.append(part)
    else:
        return 0
    if query.phase == "later":
        if parts or part != "later." + query.anchor:
            return 0
    elif part != "seen." + query.anchor or parts not in ([], ["stop"], ["meaning", "stop"]):
        return 0
    count = len(parts) + 1
    # Filtered or withdrawn turns can separate otherwise adjacent visible
    # units. Check the actual IDs without reading any omitted messages.
    ids = db.execute("""
        SELECT q.id FROM conversation_turns q JOIN conversation_history h USING(operation)
        JOIN turns t USING(operation)
        WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND h.kind='user'
          AND (t.state IN ('completed','cancelled','failed','unknown') OR q.withdrawn_at IS NOT NULL)
        ORDER BY h.seq DESC LIMIT ?
    """, (*scope, count)).fetchall()
    return count if [r[0] for r in ids] == [t.reference["turn_id"] for t in turns[:count]] else 0

"""Keep a short account of a visit as separately reviewed, verbatim messages."""
from hashlib import sha256
import re

PREFIX = "interaction.progress.visit."
# Measure reception, independently of the discovery queue.
MAX_GAP_MS = 20 * 60_000
PLACE = r"(?P<place>那[家间座所栋个][一-鿿]{1,9}(?:店|铺|馆|院|楼|屋|房|园|场|站|厅|社|坊|室))"
SIGHTING = re.compile(
    rf"(?:对了[，,])?(?:(?:我(?:今天|刚才|刚刚)?|(?:今天|刚才|刚刚)我?)又?"
    rf"(?:路过|经过|走到|看见|看到了|绕到)|(?:今天|刚才)我?(?:顺着|照着|沿着)(?:走|骑)了一遍[。，,])"
    rf"{PLACE}[，,]?(?:居然|竟然|果然|竟|真的)?还(?:在|开着|在营业)[。！!]?"
)
STOP_BODY = (
    r"(?:那天|当时|刚才)?没(?:有)?(?:进去|进门|进去看)[，,](?:我)?(?:就|只)?在(?:门口|门外|外面)"
    r"(?:站|等|停|坐|待|看)了(?:一?会儿?|一下|一阵子?)[。！!]?"
)
STOP = re.compile("我" + STOP_BODY)
# A named return must be a statement about this same visit. The owner
# can omit the subject only inside this explicit continuation.
RESUME = re.compile(
    rf"(?:说回|回到|再说说|接着说|对了[，,])(?:刚才|刚刚|之前)(?:说的|提到的|路过的|经过的)?"
    rf"{PLACE}[，,。](?:我)?{STOP_BODY}"
)
# Only whole, self-contained interruptions. Unknown turns are barriers,
# including additional clauses about a person, a place or another outing.
ASIDE = re.compile(
    r"(?:(?:等下|等一下|对了|哎|嗯)[，,])?"
    r"(?:(?:程序|编译|构建|测试|代码|脚本|下载|更新|安装|打包|网络|电脑|电脑风扇|风扇|洗衣机|水壶|水|雨|风)"
    r"(?:又|还|终于|刚|已经|还在|总算|好像)?(?:报错|卡住|卡|红|过|跑完|结束|完成|失败|成功|断|响|停|开|烧开|好|变大|大)"
    r"|我?(?:先)?去(?:倒|接|喝)(?:一?杯|点|口)?水)了?[。！!]?"
)
MAX_ASIDES = 2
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
    if (m := RESUME.fullmatch(text)) and not UNSAFE.search(m["place"]):
        return "stop." + key(m["place"])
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
    if m := RESUME.fullmatch(text):
        phase = "resume"
    elif m := ASK.fullmatch(text):
        phase = "meaning" if m["feeling"] else "later" if (m["when"] or m["before"]) == "后来" else "stop"
    elif m := SHARE.fullmatch(text):
        phase = "share"
    else:
        return None
    if not UNSAFE.search(m["place"]):
        return phase, key(m["place"])
    return None


def resumed_parent(db, attempt, anchor):
    """Inspect only turns that went through the same full-message grant.

    Limit *before* filtering. A private, withdrawn, skipped or otherwise
    unavailable turn must never turn two distant messages into neighbours.
    """
    prefix = PREFIX + "seen." + anchor + "."
    rows = db.execute("""
        WITH recent AS MATERIALIZED (
            SELECT p.rowid AS position,p.operation,p.withdrawn_at,x.actor_id,x.received_at,
                   p.context_generation=t.context_generation AS same_generation
            FROM experience_sources x JOIN conversation_turns t ON t.operation=x.operation
            JOIN conversation_turns p ON
                (p.owner_id,p.character_id,p.conversation_id)=(t.owner_id,t.character_id,t.conversation_id)
            WHERE x.source_event_id=? AND p.rowid<t.rowid ORDER BY p.rowid DESC LIMIT ?
        )
        SELECT c.topic,c.status,CASE WHEN a.status IN ('no_candidate','invalid_output')
                   THEN h.content END AS aside
        FROM recent p
        LEFT JOIN experience_sources y ON y.operation=p.operation AND y.actor_id=p.actor_id
            AND p.withdrawn_at IS NULL AND p.same_generation
            AND p.received_at-y.received_at BETWEEN 0 AND ?
            AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns s WHERE s.operation=p.operation)
        LEFT JOIN continuous_attempts a ON a.source_event_id=y.source_event_id
            AND a.grant_id=? AND a.sent_at IS NOT NULL
        LEFT JOIN conversation_history h ON h.seq=y.history_seq AND h.kind='user'
        LEFT JOIN continuous_results r ON r.attempt_id=a.attempt_id
        LEFT JOIN memory_candidates c ON c.id=r.candidate_id
            AND NOT EXISTS (SELECT 1 FROM memory_suppressed_sources WHERE evidence_id=r.evidence_id)
        ORDER BY p.position DESC
    """, (attempt["source_event_id"], MAX_ASIDES + 1, MAX_GAP_MS, attempt["grant_id"])).fetchall()
    for row in rows:
        if row["aside"] and ASIDE.fullmatch(row["aside"]):
            continue
        if row["status"] not in ("pending", "accepted") or not row["topic"].startswith(prefix):
            return None
        # Count competing sightings even before either one has been reviewed.
        roots = db.execute("""
            SELECT c.topic FROM continuous_attempts a JOIN continuous_results r USING(attempt_id)
            JOIN memory_candidates c ON c.id=r.candidate_id
            WHERE a.grant_id=? AND c.topic GLOB ? LIMIT 2
        """, (attempt["grant_id"], prefix + "*")).fetchall()
        return key(row["topic"]) if len(roots) == 1 else None
    return None


def predecessor(db, attempt, phase):
    """Only an explicit named return can depart from strict adjacency.

    No previous quote or reply goes in the discovery prompt. A candidate
    alone never permits live recall.
    """
    if phase.startswith("stop."):
        return resumed_parent(db, attempt, phase.split(".")[1])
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
    if dependencies is None or query.phase == "resume":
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
    """Return matching owner turns (newest first), () to abstain, None to search.

    A named continuation is local even if its antecedent is unavailable.
    An older library visit must not fill a gap in the current account.
    """
    if not query or query.field != "visit":
        return None
    resume = query.phase == "resume"
    if not turns:
        return () if resume else None
    window = turns[:3 + MAX_ASIDES]
    texts = [t.value["entries"][0]["text"] for t in window]
    parts = [account(text) for text in texts]
    seen = "seen." + query.anchor
    named = "stop." + query.anchor
    if query.phase == "later":
        if parts[0] != "later." + query.anchor:
            return None
        indices = [0]
    else:
        # A feeling is its own turn, not evidence needed to answer an
        # action question. Keep the physical span for the continuity check.
        index = 0
        indices = []
        if not resume and parts[0] == "meaning":
            if query.phase == "meaning":
                indices.append(0)
            index += 1
        if not resume and index < len(parts) and parts[index] in ("stop", named):
            resume = parts[index] == named
            indices.append(index)
            index += 1
        if resume:
            for _ in range(MAX_ASIDES):
                if index == len(parts) or not ASIDE.fullmatch(texts[index]):
                    break
                index += 1
        if index == len(parts) or parts[index] != seen:
            return () if resume or seen in parts or named in parts else None
        if resume and parts.count(seen) != 1:
            return ()
        indices.append(index)
    count = indices[-1] + 1
    for turn in window[:count]:
        if (turn.generated_at is None or not 0 <= now - turn.generated_at <= MAX_GAP_MS
                or not turn.reference["assistant_included"] or turn.value["entries"][0]["role"] != "user"):
            return ()
    # Compare all intervening IDs, including asides excluded from the wire.
    ids = db.execute("""
        SELECT q.id FROM conversation_turns q JOIN conversation_history h USING(operation)
        JOIN turns t USING(operation)
        WHERE (q.owner_id,q.character_id,q.conversation_id)=(?,?,?) AND h.kind='user'
          AND (t.state IN ('completed','cancelled','failed','unknown') OR q.withdrawn_at IS NOT NULL)
        ORDER BY h.seq DESC LIMIT ?
    """, (*scope, count)).fetchall()
    if [r[0] for r in ids] != [t.reference["turn_id"] for t in window[:count]]:
        return ()
    return tuple(window[i] for i in indices)

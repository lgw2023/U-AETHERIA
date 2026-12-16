"""Resolve short follow-ups using approved sources and a live, adjacent turn.

No dialogue state is copied into a store. A previous context receipt identifies
the starting point, and the ordinary memory gate runs again for each question.
"""
from dataclasses import replace
import re

from . import progress_event as progress, shared_scene

FOCUS_MS = 10 * 60_000
# A pronoun can narrow the current history, never open a memory search.
REPORTED_SPEECH = re.compile(
    r"^(?:对了[，,]?)?(?:刚才那件事[，,。…]*)?[他她](?:都|既然)?(?:这么|这样|那么)(?:一)?说"
)
OMITTED_CHOICE = re.compile(
    REPORTED_SPEECH.pattern + r"了?[，,]我(?:才|就)(?:决定)?(?:留下了?|留在家里?|待在家里?|没出门|不去了?)"
    r"(?:[。，,](?:不过|其实|可)?我(?:还是|还)?(?:挺|很|有点)?想去(?:看看)?的?)?[。！!]?"
)
# Skip an interruption only on an explicit return and with a live history chain.
PAUSE = re.compile(
    r"(?:(?:等(?:我)?一?下|等会儿?|稍等)[，,])?我(?:先)?去"
    r"(?:[倒接喝泡][一杯点口]{0,3}[茶水]|把[茶水]倒掉|洗个?手|开个?门|接个?电话)"
    r"(?:[，,](?:凉透了|马上回来|一会儿?回来))?[。！!]?"
)


def interlude(text):
    """Only a present, self-contained interruption on an explicit return.

    The predicate can have a local consequence. No competing participant,
    occasion, displacement or question may attach to the old subject.
    This conveys no authority to look up a memory.
    """
    if PAUSE.fullmatch(text):
        return True
    if not text.endswith(('。', '！', '!')) or len(text) > 48:
        return False
    body = text[:-1].removeprefix('我').removeprefix('刚刚').removeprefix('刚')
    if body == text[:-1].removeprefix('我'):
        return False
    clauses = body.split('，')
    if not all(c.isalpha() for c in clauses) or len(clauses) > 3:
        return False
    if (any(x in body for x in ('去', '来', '想', '说', '问', '那', '另', '场', '次', '会',
                                '约', '人', '他', '她', '你', '之前', '记得', '刚才', '没', '不'))
            or any(pattern.search(text) for pattern in (
                progress.UNSAFE, progress.THIRD, progress.CHANGE, progress.INTENT))
            or progress.lookup(text) or progress.parse(text)):
        return False
    # A completed immediate activity followed by an optional changed
    # state and a first-person obligation, not an open-ended narrative.
    action = clauses[0]
    if not (1 <= action.find('完') <= 3 or 1 <= action.find('好') <= 3):
        return False
    return (len(clauses) == 1 or
            (clauses[1].endswith('了') and (len(clauses) == 2 or clauses[2].startswith('我得'))))


REFERENCE_QUESTION = re.compile(r"(?:你觉得|你知道)?我(?:说的|指的)是?谁(?:呀|吧|吗)?[？?]?")
RESUME = re.compile(rf"(?:还是说|说回|就是|我指的是){progress.REFERENCE}事?[。！!]?")
REPORT_QUESTION = re.compile(r"[他她](?:当时|那时)?(?:怎么(?:跟我)?说的|(?:跟我)?说了什么)(?:来着)?[？?]?")
ACTIVITY = re.compile(r"(?:你?还?记得)?我(?:当时|那时)?想去(?:哪儿|哪里|哪一?场)(?:看看?)?吗?[？?]?")
CLARIFY = re.compile(
    rf"(?:就是|就|是|我(?:指|说|问)的是){progress.REFERENCE}(?:事|演示)?[。！!]?"
)
SWITCH = re.compile(rf"那?(?:{progress.REFERENCE}|{progress.ALTERNATE})呢[？?]?")
WHEN = re.compile(r"那?(前天|昨天|昨晚|今天|现在|目前)(?:收工时|下班时)?呢[？?]?")
# A bare 'later' plus a different task or object is not evidence of continuity.
CONTINUATION = re.compile(
    rf"^(?:后来|接着|之后|刚才|今天)?我?又(?:[一-鿿]{{1,3}}(?:完|好|了)|完成)了?{progress.NUMBER}"
    rf"(?:[{progress.UNITS}]|遍)[，,。]"
)


# Neither a rediscovery nor an attributed detail alone is a memory request.
# Require the last owner's words, never an item supplied by an assistant.
FOUND = re.compile(
    rf"(?:我?(?:今天|刚才|刚刚)|(?:今天|刚才|刚刚)?我)?又(?:翻到|找到|翻出|找出|用上|看见)了?那"
    rf"(?P<item>{progress.MEASURE}[一-鿿]{{2,12}}?)了?[。！!]?"
)


REUSED = re.compile(
    rf"(?:[一-鿿]{{1,4}}(?:上|里|边|下)的?)?那(?P<item>{progress.MEASURE}[一-鿿]{{2,12}})又用上了[。！!]?"
)


def found_followup(previous, query):
    found = FOUND.fullmatch(previous.strip())
    if not found and progress.valid_cue(previous):
        found = REUSED.fullmatch(previous.strip())
    if not found:
        return None
    item = found["item"]
    if not progress.valid_cue(item) or re.search(r"东西|玩意|物件|我|它|那|又|和|还有|以及", item):
        return None
    if query.phase == "kept_detail":
        return replace(query, cue=item)
    return progress.Query("occasion", phase="kept", cue=item)


def contextual(text, query, prior_query, prior_refs):
    """Return a more specific query or None. Only the user's words can disambiguate."""
    if (not prior_refs and prior_query and prior_query.field == "scene"
            and prior_query.phase == "unspecified" and (clarify := shared_scene.CLARIFY.fullmatch(text))):
        phase = shared_scene.period(clarify["when"])
        if phase != "unspecified":
            return replace(prior_query, phase=phase)
    cue = CLARIFY.fullmatch(text)
    if (cue and not prior_refs and prior_query and prior_query.field == "narrative"
            and not prior_query.phase.startswith("share_")):
        if progress.valid_cue(cue[1]):
            return replace(prior_query, cue=cue[1])
    if (prior_query and prior_query.phase == "kept" and not prior_refs
            and (detail := progress.ITEM_DETAIL.fullmatch(text)) and progress.valid_cue(detail[1])
            and detail[1].endswith(prior_query.cue[1:])):
        return replace(prior_query, cue=detail[2] + detail[1])
    if query and query.field == "occasion":
        if query.phase == "kept_follow":
            if (not prior_query or prior_query.phase != "kept" or len(prior_refs) != 1
                    or prior_refs[0].get("progress_field") != "occasion"
                    or prior_refs[0].get("progress_sources")):
                return None
            ref = prior_refs[0]
            return replace(query, cue=prior_query.cue, focus=((ref["memory_id"], ref["version"]),))
        if query.phase == "edition":
            if not prior_query or prior_query.field != "occasion" or prior_query.phase in ("doubt", "kept", "kept_follow"):
                return None
            if not prior_refs:
                if prior_query.cue and not prior_query.season:
                    return replace(prior_query, season=query.season)
                return None
            if prior_query.phase == "edition":
                # A prior clarification or switch has no question of its own.
                # Use only agreeing, live local receipts. The same focus and
                # authorization checks below also apply to repeated switches.
                questions = {(r.get("occasion_phase"), r.get("occasion_anchor")) for r in prior_refs}
                if len(questions) != 1:
                    return None
                phase, anchor = questions.pop()
                if phase not in (*progress.PAIRS, "purpose", "absence", "feeling") or anchor is None:
                    return None
                prior_query = replace(prior_query, phase=phase, anchor=anchor)
            query = replace(prior_query, cue="", season=query.season)
        if query.cue or not prior_refs or any(r.get("progress_field") != "occasion" for r in prior_refs):
            return query
        focus = dict.fromkeys((src["memory_id"], src["version"]) for ref in prior_refs
                              for src in (ref, *ref.get("progress_sources", ())))
        return replace(query, focus=tuple(focus))
    # A pair of approved quotes can have one focus. Never pick the first
    # when the previous turn had evidence from multiple roots.
    if len(prior_refs) > 1 and len({r.get("progress_root") for r in prior_refs}) == 1:
        prior_refs = prior_refs[:1]
    if cue and not prior_refs and prior_query and prior_query.field == "balance":
        phrase = cue[1]
        if progress.valid_cue(phrase):
            return replace(prior_query, cue=phrase)
    if query and query.phase == "other":
        if len(prior_refs) == 1 and prior_refs[0].get("progress_root"):
            return replace(query, root=prior_refs[0]["progress_root"])
        return None
    if query and query.cue and not (query.field == "narrative" and SWITCH.fullmatch(text)):
        return query
    if len(prior_refs) != 1 or not prior_refs[0].get("progress"):
        return None
    ref = prior_refs[0]
    root = ref.get("progress_root")
    if not root:
        return None
    if ref.get("progress_field") == "scene":
        if shared_scene.FEELING.fullmatch(text):
            return progress.Query("scene", root=root, phase="same")
        if follow := shared_scene.FOLLOW.fullmatch(text):
            phase = shared_scene.period(follow["when"])
            if phase != "unspecified":
                return progress.Query("scene", root=root, phase=phase)
        return None
    # A new explicit task replaces the focus. Do not silently carry over
    # another task's date, unit or source id.
    if ref.get("progress_field") == "balance" and (switch := SWITCH.fullmatch(text)):
        phrase = switch[1] or switch[2]
        if progress.valid_cue(phrase):
            return progress.Query("balance", cue=phrase)
    when = WHEN.fullmatch(text)
    if when and ref.get("progress_field") == "balance":
        query = progress.Query("balance", day=progress.DAYS.get(when[1]))
    if query and query.field == "narrative":
        return query if query.cue else replace(query, root=root)
    if query and query.field in ("balance", "decision", "speaker"):
        return replace(query, root=root)
    return None


def matches(cue, entry, text):
    report = progress.REPORT.search(text)
    if report:
        who = report[0][1:3]
        if cue in (who, who + entry.action, who + entry.action.removeprefix("去"), entry.action):
            return True
        text = text[:report.start()]
    return (cue in text and not progress.COUNT.search(cue)
            and not re.search(r"最后|收工|剩|还有|只改|已经|今天|昨天|后来|另外", cue))


def resolve(db, scope, subject, query, rows, now, dependencies):
    """Resolve within an evidence chain. Hidden records can block but never supply an answer."""
    entries = {}
    for row in rows:
        if not row["topic"].startswith(progress.TOPIC + "."):
            continue
        entry = progress.parse(row["content"])
        if (entry and row["topic"].startswith(entry.prefix) and entry.kind in ("balance", "update", "done", "linked")
                and (not query.unit or query.unit == entry.unit)):
            entries[row["id"]] = (entry, row)
    roots = [(entry, row) for entry, row in entries.values() if entry.kind == "balance" and
             (row["id"] == query.root if query.root else matches(query.cue, entry, row["content"]))]
    if len(roots) != 1:
        return []
    entry, first = roots[0]
    # Do not inspect the content of an ungranted update. A missing version,
    # ambiguous ordering or intervening user turn must not silently revive a balance.
    balances = [(e, r) for e, r in entries.values() if e.kind == "balance" and e.unit == entry.unit]
    chain = []
    previous = None
    adjacent = True
    sources = db.execute("""
            SELECT i.id,v.version,v.received_at,x.conversation_id,q.context_generation,x.history_seq
            FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
            JOIN memory_source_links l ON (l.memory_id,l.version)=(i.id,v.version)
            JOIN memory_evidence e ON e.id=l.evidence_id
            JOIN experience_sources x ON x.source_event_id=e.source_event_id
            JOIN conversation_turns q ON q.operation=x.operation
            WHERE (i.owner_id,i.character_id,i.subject_actor_id)=(?,?,?) AND v.status='active'
            AND i.topic GLOB ? AND i.topic NOT GLOB 'interaction.progress.plan.*'
            AND (v.received_at>=? OR i.topic GLOB 'interaction.progress.balance.*')
            ORDER BY v.received_at LIMIT 65
            """, (*scope[:2], subject, f"{progress.TOPIC}.*.{entry.unit}.*", first["received_at"])).fetchall()
    if len(sources) > 64:
        return []
    for source in sources:
        pair = entries.get(source["id"])
        if not pair or pair[1]["version"] != source["version"]:
            return []
        kind, row = pair
        if source["received_at"] < first["received_at"]:
            continue
        if previous is None:
            if row["id"] != first["id"]:
                return []
        elif previous["received_at"] >= source["received_at"]:
            return []
        elif kind.kind == "balance":
            # Later unqualified turns belong to that other thread. An explicit
            # reference can return to this one, even in a different room.
            adjacent = False
            continue
        elif kind.cue:
            targets = [r["id"] for e, r in balances if matches(kind.cue, e, r["content"])]
            if len(targets) != 1:
                return []
            if targets[0] != first["id"]:
                adjacent = False
                continue
            adjacent = True
        elif not adjacent:
            continue
        elif (previous["conversation_id"] != source["conversation_id"]
              or previous["context_generation"] != source["context_generation"]
              or previous["history_seq"] >= source["history_seq"]
              or (kind.kind != "done" and not CONTINUATION.match(row["content"]))
              or db.execute("""
                  SELECT 1 FROM conversation_history h JOIN conversation_turns q USING(operation)
                  WHERE q.conversation_id=? AND h.kind='user' AND h.seq>? AND h.seq<? LIMIT 1
                  """, (source["conversation_id"], previous["history_seq"], source["history_seq"])).fetchone()):
            return []
        chain.append(row)
        previous = source
    result = progress.select(query, chain, now)
    if result:
        dependencies.extend(chain[:chain.index(result[0])+1])
    return result


def adjacent_account(query, turns, now):
    """Only the immediately preceding user statement can stand on its own."""
    if not turns or not query or query.field != "occasion" or query.phase in progress.PAIRS:
        return False
    turn = turns[0]
    if (turn.generated_at is None or not 0 <= now - turn.generated_at <= FOCUS_MS
            or not turn.reference["assistant_included"] or turn.occasion_refs or turn.narrative_roots):
        return False
    first = turn.value["entries"][0]
    if first["role"] != "user":
        return False
    entry = progress.parse(first["text"])
    if not entry or entry.kind != "occasion":
        return False
    if query.phase == "kept_follow":
        account = progress.KEPT.fullmatch(first["text"])
        return bool(account and not account["detail"])
    phase = "purpose" if query.phase == "doubt" else query.phase
    return (entry.unit == progress.occasion_key(phase, query.cue, query.season) if query.cue
            else entry.unit.startswith(phase + "."))


def history_limit(text, turns, roots, now):
    """Newest first. A reply can mention a speaker but cannot establish one."""
    original_length = len(turns)
    if REPORTED_SPEECH.match(text.strip()) or REPORT_QUESTION.fullmatch(text.strip()):
        topics = set()
        for index, turn in enumerate(turns):
            if turn.generated_at is None or not 0 <= now - turn.generated_at <= FOCUS_MS:
                if not topics:
                    return 0, "unclear_reference"
                turns = turns[:index]
                break
            if turn.narrative_roots:
                topics.update(turn.narrative_roots)
            else:
                # A separate speech report in ordinary chat can compete
                # with a recalled arrangement even without a memory receipt.
                user = turn.value["entries"][0]["text"]
                topics.update(re.findall(r"([小老阿][一-鿿])(?:刚才?|也|又|刚刚)?(?:说|告诉我|跟我确认)", user))
            if len(topics) > 1:
                return 0, "unclear_reference"
    for index, turn in enumerate(turns):
        if not roots:
            roots = turn.narrative_roots
        elif turn.narrative_roots - roots:
            return index, "different_arrangement"
    return len(turns), "stale_reference" if len(turns) < original_length else None

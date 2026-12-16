"""Separate an arrangement, a stance and an outcome without rewriting the quote."""
from dataclasses import dataclass
from hashlib import sha256
import re

PREFIX = "interaction.progress.narrative."
PERSON = r"[小老阿][一-鿿]"
EVENT = r"[一-鿿]{2,12}?"
ALT = rf"另一[场次件个]{EVENT}"
STANCE = (r"还没(?:有)?(?:决定|想好)(?:去不去|要不要去)?|还在犹豫|还没答应去?"
          r"|(?:有点)?不想去了?|不太想去了?|有点想去了?|(?:原本)?(?:打算|计划|准备)去|决定(?:不)?去了?|答应(?:了)?去(?:帮忙)?")
REQUEST = re.compile(
    rf"(?P<event>{EVENT})(?:已经|终于)?定(?:下来|好)?了[，,。]是?(?P<actor>{PERSON})"
    r"(?:找|请|托)我去?(?:帮忙|搭把手|帮个忙)的?[，,。]我答应了"
)
START = re.compile(
    rf"(?P<event>{EVENT})(?:又)?(?:延期|推迟|改期|延后)了[。，,]"
    rf"(?P<actor>{PERSON})说[他她](?P<action>去?问[一-鿿]{{1,8}})[，,]我(?P<stance>{STANCE})"
)
OTHER = re.compile(rf"(?P<event>{ALT})(?:倒是|已经|终于)?定(?:下|好)?了[，,。]我(?P<stance>{STANCE})")
LINK = rf"(?P<actor>{PERSON})(?:的)?那[场次件个][，,]"
UPDATE = re.compile(
    LINK + r"(?:(?P<object>[一-鿿]{1,8}?)(?:终于|已经|总算)?(?:订|定|租|借|约|买)(?:好|到|上)了[。，,])?"
    rf"(?:可|但|不过|后来|最后)?我(?:现在|后来)?(?P<stance>{STANCE})"
)
END = re.compile(
    LINK + r"(?:到)?最后(?:还是)?[他她]们自己去了[。，,]我(?:留|待)?在家里?"
    r"(?:把[一-鿿]{1,22}?(?:完|好)了)?"
)
ACTION = re.compile(LINK + r"(?:后来|最后)我(?:又?改(?:了)?主意了?[，,])?(?:还是|也)?(?P<act>去了|没去)")
PARTIES = rf"(?P<actor>{PERSON})(?:刚才?|已经)?(?:跟我确认过?了?|亲自告诉我|亲口跟我说)[，,](?P<substitute>{PERSON})"
HANDOVER = r"(?:已经|已)?(?:接手|接班|接替我|完成交接|交接好)了"
RELEASE = r"[，,](?:让|说)?我(?:已经)?(?:不用|不必|无需)再?(?:赶)?(?:过去|去|去帮忙)了"
TRANSITIONS = {
    "choice": rf"听(?P<actor>{PERSON})(?:这么|这样)说[，,]我才决定(?:留|待)在家里?"
              r"(?:[。，,](?:其实)?我(?:还是)?(?:挺|很|有点)?想去(?:看看)?的?)?",
    "home": r"(?:后来|最后)我没去[，,。]我?(?:留|待)?在家里?把[一-鿿]{1,22}?(?:完|好)了",
    "offer": LINK + rf"(?P<substitute>{PERSON})说[他她]?(?:愿意|可以|能)(?:替我|顶我的班)[，,]"
             r"(?:可|但|不过)?我还没(?:有)?(?:跟(?P=actor)说|告诉(?P=actor))",
    "arrival": rf"(?P<substitute>{PERSON})(?:已经|已)?到(?:了现场|现场了)[。，,]"
               r"我(?:还是|还)?(?:没弄清楚|不知道|不清楚)(?:[他她]们)?(?:交接|接手)了没有",
    "released": PARTIES + HANDOVER + RELEASE,
    "handover": PARTIES + HANDOVER,
    "unconfirmed": rf"(?:刚才我说错了[，,])?(?P<actor>{PERSON})只说(?P<substitute>{PERSON})到(?:现场)?了[，,]"
                   r"没说(?:已经)?(?:接手|交接)了?",
    "reopened": rf"后来(?P<substitute>{PERSON})(?:临时有事)?走了[，,](?P<actor>{PERSON})又来问我能不能(?:过去|去)",
}
# Chat-only continuations. Recognizing a cue here does not make the new
# utterance eligible for discovery or permanently link it to an old event.
SHARED_CHOICE = re.compile(
    rf"(?:听(?P<heard>{PERSON})(?:这么|这样)说|(?P<speaker>{PERSON})(?:这么|这样)一说|听完(?P<name>{PERSON})的话)"
    r"[，,]我(?:才|就)决定(?:(?:留|待)在家里?|不去了?)"
    r"(?:[。，,](?:不过|其实|可)?我(?:还是|还)?(?:挺|很|有点)?想去(?:看看)?的?)?"
    r"(?:[。，,]你?先?听我说(?:就好|说)?)?[。！!]?"
)


def continuation(text):
    if choice := SHARED_CHOICE.fullmatch(text):
        return "share_choice", choice["heard"] or choice["speaker"] or choice["name"]
    if arrival := re.fullmatch(TRANSITIONS["arrival"], text.rstrip("。！!")):
        return "share_arrival", arrival["substitute"]


FRAME = re.compile(r"听|说过|转告|以为|建议|举例|猜|想象|或许|可能|假|如果|要是|朋友|同事|应该|似乎|据|也许|竟然说|告诉|比如|试想")
CUE = re.compile(rf"那?(?:({PERSON})(?:的)?那[场次件个]|({ALT})(?=[，,]|后来|最后|怎么样|我|$))[，,]?(.*)")
RESOURCE = re.compile(r"那?([一-鿿]{1,8}?)(?:后来)?(?:怎么样了?|有消息了?|谁(?:订|定|租|借|约|买)的|是?谁订到的)")
QUESTIONS = {
    "advice": r"我(?:现在|临时)?(?:还)?(?:要不要|该不该|要|得|该)(?:临时)?(?:赶过去|去|过去)",
    "initial": r"(?:那时|当时|一开始)我(?:答应|同意|决定)了(?:去)?(?:没|没有)?",
    "promise": r"我(?:当时|现在|已经)?(?:答应|同意)(?:了)?(?:去)?了?(?:没|没有)?",
    "stance": r"(?:所以)?我(?:当时|现在|已经)?(?:决定|确定)(?:了)?(?:不?去)?了?(?:没|没有)?",
    "intent": r"我(?:那时|之前|当时|原来)(?:还)?想不?去",
    "action": r"我(?:后来|最后|到底|那天)?(?:到底)?(?:去了(?:没|没有)?|去没去|有没有去|没去)",
    "day": r"(?:我那天|那天我)(?:在家)?(?:做|干|忙)了什么",
    "latest": r"(?:后来|最后)?(?:怎么样了?|结果如何|怎么了|发生了什么)",
}


@dataclass(frozen=True)
class Account:
    event: str = ""
    actor: str = ""
    action: str = ""
    resource: str = ""
    stance: str = ""
    outcome: str = ""
    stage: str = ""
    substitute: str = ""

    @property
    def key(self):
        # Root corrections may fix attribution. Never silently retarget a linked update.
        if not self.event:
            return digest("actor:" + self.actor)
        # A standalone arrangement is never an anchor for an actor's updates.
        return digest(("event:" if self.actor else "standalone:") + self.event)


def digest(value):
    return sha256(value.encode()).hexdigest()


def is_choice(text):
    return bool(re.fullmatch(TRANSITIONS["choice"], text.rstrip("。！!")))


def parse(text):
    for stage, pattern in TRANSITIONS.items():
        if m := re.fullmatch(pattern, text.rstrip("。！!")):
            fields = m.groupdict()
            if stage == "home":
                if not re.search("没|不|想|打算|计划|说|应该|将|希望|听|觉得|可能|猜", text.split("把", 1)[1]):
                    return Account(stage=stage, outcome="home")
                return None
            if not fields.get("actor") or fields["actor"] != fields.get("substitute"):
                return Account(stage=stage, **fields)
            return None
    if FRAME.search(text):
        return None
    text = text.rstrip("。！!")
    if m := REQUEST.fullmatch(text):
        if not re.search("我|说|他|她|不|没|提议|要求|让|希望|打算|例|虚构|或|猜|能|似乎", m["event"]):
            return Account(event=m["event"], actor=m["actor"], stance="答应了", stage="promise")
        return None
    if m := START.fullmatch(text) or OTHER.fullmatch(text):
        if re.search("我|说|他|她|不|没|提议|要求|让|希望|打算", m["event"]):
            return None
        fields = m.groupdict()
        return Account(event=m["event"], actor=fields.get("actor", ""),
                       action=fields.get("action", ""), stance=m["stance"])
    if m := UPDATE.fullmatch(text):
        if m["object"] and re.search("我|说|他|她|不|没|还|打算|要|能|会|将|想", m["object"]):
            return None
        return Account(actor=m["actor"], resource=m["object"] or "", stance=m["stance"])
    if m := END.fullmatch(text):
        if not re.search("没|不|想|打算|计划|说|应该|将|希望", text):
            return Account(actor=m["actor"], outcome="home")
    if m := ACTION.fullmatch(text):
        return Account(actor=m["actor"], outcome=m["act"])


def question(text, original):
    """Return (aspect, cue, object). The caller has already applied whole-turn exclusions."""
    if short := re.fullmatch(r"那([一-鿿]{1,6})呢[？?]?", original):
        if not re.search(r"那|另|今天|昨天|前天|现在|目前|当时|后来|最后|我|你", short[1]):
            return "short", "", short[1]
    cue = ""
    if m := CUE.fullmatch(text):
        cue, text = m[1] or m[2], m[3]
        if not text and re.search(r"呢[？?]?$", original):
            return "latest", cue, ""
    if re.fullmatch(r"那?另一[场次件个]", text):
        return "other", text.removeprefix("那"), ""
    if re.search(r"[？?]|吗|呢", original):
        if re.fullmatch(r"(?:当时|之前|那时)是?谁(?:说|让)我不用(?:再)?(?:赶过去|过去|去)了?", text):
            return "past_release", cue, ""
        if re.fullmatch(r"我(?:后来)?(?:为什么|怎么)改了?主意|我改主意的原因是?什么", text):
            return "reason", cue, ""
        if re.fullmatch(r"我(?:是)?(?:原来|本来|一开始)就不想去", text):
            return "intent", cue, ""
        if text in ("那最后", "那后来"):
            return "ending", cue, ""
        if re.fullmatch(r"谁(?:找|请|托)我(?:去|帮忙|去帮忙)的?(?:[？?，,]我答应过?)?", text):
            return "requester", cue, ""
        if re.fullmatch(r"谁(?:说|确认)(?:已经)?(?:交接|接手)了|(?:已经)?交接了没有", text):
            return "handover", cue, ""
        if re.fullmatch(r"(?:我)?之前答应过[，,]为什么现在可以不(?:赶|去)(?:过去)?了", text):
            return "change", cue, ""
        if re.fullmatch(r"(?:那|现在)?我?(?:可以|能)(?:放心)?不去了?|我现在还需要去帮忙", text):
            return "obligation", cue, ""
        if not cue and re.fullmatch(r"那?我(?:现在)?还(?:得|需要|要)(?:赶)?过去", text):
            return "obligation", "", ""
    for name, pattern in QUESTIONS.items():
        if not cue and name in ("advice", "latest"):
            continue
        if name in ("stance", "promise", "action", "advice") and not re.search(r"[？?]|吗|呢|去没去|有没有|要不要|该不该|了没$", original):
            continue
        if re.fullmatch(pattern, text):
            return name, cue, ""
    if (m := RESOURCE.fullmatch(text)) and not text.startswith("那"):
        return "resource", cue, m[1]


def choose(query, pairs):
    """A change of mind preserves earlier intentions. Conflicting outcomes need clarification."""
    phase = query.phase
    if query.field == "speaker" or phase == "initial":
        return 0
    candidates = []
    for i, (entry, _) in enumerate(pairs):
        if phase in ("resource", "short"):
            if entry.resource == query.anchor or (entry.action and entry.action.endswith(query.anchor)):
                candidates.append(i)
        elif phase == "intent":
            if re.search("想去|犹豫|打算|计划|准备", entry.stance):
                candidates.append(i)
        elif phase == "promise" or query.field == "decision":
            if "答应" in entry.stance:
                candidates.append(i)
        elif phase == "stance":
            if entry.stance:
                candidates.append(i)
        elif phase == "day":
            if entry.outcome == "home":
                candidates.append(i)
        elif phase in ("action", "latest", "other", "advice"):
            candidates.append(i)
    if not candidates and (phase == "promise" or query.field == "decision"):
        # Without an explicit commitment, only the stated uncertainty is evidence.
        candidates = [i for i, (a, _) in enumerate(pairs) if a.stance]
    if not candidates:
        return None
    outcomes = [e for e, _ in pairs if e.outcome]
    if len(outcomes) > 1:
        return None
    return candidates[-1]


def resolve(db, scope, subject, query, rows, now, dependencies):
    """Only read authorized text. Hidden metadata can veto a match, never supply one."""
    active = db.execute("""
        SELECT i.id, i.topic, v.version FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
        WHERE (i.owner_id,i.character_id,i.subject_actor_id)=(?,?,?)
        AND v.status='active' AND i.topic GLOB 'interaction.progress.narrative.*' LIMIT 65
        """, (*scope[:2], subject)).fetchall()
    if not active:
        return None
    if len(active) > 64 or dependencies is None:
        return []
    visible = {}
    for row in rows:
        if row["topic"].startswith(PREFIX) and row["received_at"] <= now:
            entry = parse(row["content"])
            if entry and row["topic"].startswith(PREFIX + entry.key + "."):
                visible[row["id"], row["version"]] = entry, row
    roots = [(a, r) for a, r in visible.values() if a.event]
    hidden = [r["topic"] for r in active if (r["id"], r["version"]) not in visible]
    if query.phase == "short" and not query.root:
        return []
    if query.phase == "other":
        previous = next((a for a, r in roots if r["id"] == query.root), None)
        if not previous or not previous.actor:
            return []
        roots = [(a, r) for a, r in roots if a.event == query.cue + previous.event]
    elif query.root:
        roots = [(a, r) for a, r in roots if r["id"] == query.root]
    elif query.phase == "share_arrival":
        offers = [a for a, _ in visible.values() if a.stage == "offer" and a.substitute == query.cue]
        if len(offers) != 1:
            return []
        roots = [(a, r) for a, r in roots if a.actor == offers[0].actor]
    elif query.phase == "resume_choice":
        roots = [(a, r) for a, r in roots if a.stage == "promise" and query.cue in
                 (a.actor, a.event, re.sub(r"^另一[场次件个]", "", a.event))]
    elif query.phase == "share_choice":
        roots = [(a, r) for a, r in roots if a.actor == query.cue]
    elif query.cue:
        roots = [(a, r) for a, r in roots if query.cue in (a.event, a.actor)]
    elif query.field == "speaker":
        roots = [(a, r) for a, r in roots if a.action and
                 a.action.removeprefix("去") == query.anchor.removeprefix("去")]
    elif query.phase == "resource":
        actors = {a.actor for a, _ in visible.values() if a.resource == query.anchor}
        roots = [(a, r) for a, r in roots if a.actor in actors or a.action.endswith(query.anchor)]
    if len(roots) != 1:
        return [] if roots or hidden or query.field == "narrative" else None
    first, source = roots[0]
    if query.field == "speaker" and first.action.removeprefix("去") != query.anchor.removeprefix("去"):
        return []
    if first.actor:
        # A hidden origin may have the same speaker. An intervening update may
        # have settled the question. Neither can be skipped to revive old facts.
        other_keys = tuple(PREFIX + digest("standalone:另一" + unit + first.event) + "." for unit in "场次件个")
        if (any(not topic.startswith(other_keys) for topic in hidden)
                or sum(1 for a, _ in visible.values() if a.event and a.actor == first.actor) != 1):
            return []
    elif any(topic.startswith(PREFIX + first.key + ".") for topic in hidden):
        return []
    if first.stage:
        picked = duty_records(query, first, source, list(visible.values()), dependencies)
        if picked and query.phase == "other":
            dependencies.append(next(r for _, r in visible.values() if r["id"] == query.root))
        return picked
    updates = sorted(((a, r) for a, r in visible.values() if not a.event and not a.stage and a.actor == first.actor),
                     key=lambda pair: pair[1]["received_at"])
    chain = [(first, source), *updates]
    if any(x[1]["received_at"] >= y[1]["received_at"] for x, y in zip(chain, updates)):
        return []
    index = choose(query, chain)
    if index is None:
        return []
    dependencies.extend(r for _, r in chain[:index+1])
    if query.phase == "other":
        dependencies.append(next(r for _, r in visible.values() if r["id"] == query.root))
    return [chain[index][1]]


# Allow transitions with a clear direction. In particular, a stale
# arrival report must not silently supersede a confirmed release.
PREDECESSORS = {
    "offer": {"promise"},
    "arrival": {"offer"},
    "unconfirmed": {"promise", "offer", "arrival"},
    "handover": {"promise", "offer", "arrival", "unconfirmed"},
    "released": {"promise", "offer", "arrival", "unconfirmed", "handover"},
    "reopened": {"offer", "arrival", "handover", "released"},
    "choice": {"unconfirmed", "handover", "released", "reopened"},
    "home": {"released", "choice"},
}


def duty_records(query, first, source, entries, dependencies):
    """Resolve each update through its speaker or a unique prior substitute offer."""
    chain = [(first, source)]
    offers = {}
    for a, row in sorted(entries, key=lambda pair: pair[1]["received_at"]):
        if a.event:
            continue
        if a.stage == "offer":
            offers.setdefault(a.substitute, set()).add(a.actor)
        if a.stage == "home":
            # An unnamed ending is useful only after a matching decision or
            # release, and never disambiguates competing activities.
            if sum(bool(item.event) for item, _ in entries) != 1:
                return []
        elif a.stage == "arrival":
            owners = offers.get(a.substitute, set())
            if first.actor not in owners:
                continue
            if len(owners) != 1:
                return []
        elif a.actor != first.actor:
            continue
        previous, prior_row = chain[-1]
        if previous.stage not in PREDECESSORS.get(a.stage, ()) or row["received_at"] <= prior_row["received_at"]:
            return []
        if previous.substitute and a.substitute and previous.substitute != a.substitute:
            return []
        chain.append((a, row))

    if query.phase == "report":
        # Never substitute another message from the same arrangement.
        for index, (entry, row) in enumerate(chain):
            if row["id"] == query.anchor and entry.stage in ("released", "handover", "unconfirmed"):
                dependencies.extend(r for _, r in chain[:index+1])
                return [row]
        return []
    if query.phase == "activity":
        # The prior decision identified this arrangement via a release.
        # Check that chain again, but send just the named origin.
        if not query.root or chain[-1][0].stage != "released":
            return []
        dependencies.extend(r for _, r in chain)
        return [source]
    indexes = duty_selection(query, [a.stage for a, _ in chain])
    if not indexes:
        return []
    dependencies.extend(r for _, r in chain[:max(indexes)+1])
    return [chain[i][1] for i in indexes]


def duty_selection(query, stages):
    """Select complete quotes in source order. A request to return is not a new promise."""
    phase = query.phase
    end = len(stages) - 1
    if phase == "share_arrival":
        return [end] if stages[end] == "offer" else []
    if phase in ("share_choice", "resume_choice"):
        # Do not skip a later request, decision or outcome to find an older release.
        return [end] if stages[end] == "released" else []
    if phase == "past_release":
        return [stages.index("released")] if stages.count("released") == 1 else []
    if phase in ("initial", "requester"):
        return [0]
    if phase in ("latest", "ending", "action", "other"):
        return [end]
    if phase == "day":
        return [end] if stages[end] == "home" else []
    if stages[end] == "home":
        end -= 1
    if phase == "reason":
        return [end-1, end] if stages[end] == "choice" else []
    if phase in ("intent", "stance"):
        return [end] if stages[end] == "choice" else []
    if stages[end] == "choice":
        end -= 1
    advice = phase in ("obligation", "change", "advice")
    promise = phase == "promise" or query.field == "decision"
    if stages[end] == "reopened" and (advice or promise):
        # The release still explains why the original obligation ended.
        return [end-1, end] if stages[end-1] == "released" else [end]
    if promise:
        return [0]
    if phase == "handover":
        return [end]
    if advice:
        if not end or (phase != "change" and stages[end] == "released"):
            return [end]
        return [0, end]
    return []

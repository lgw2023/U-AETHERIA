"""One reviewed account per source. Never reconstruct a story by joining quotes."""
from dataclasses import dataclass, replace
from datetime import datetime
from hashlib import sha256
import re

from . import narrative, shared_scene, visit
from .legacy_reply import PROGRESS_TOPIC as TOPIC

UNITS = "页张件份幅段封章篇本项个首箱册集块套组条卷"
NUMBER = r"(?:[零一二两三四五六七八九十百]{1,5}|[0-9]{1,4})"
COUNT = re.compile(rf"{NUMBER}([{UNITS}])")
REMAINDER = re.compile(rf"(?:剩(?:下|余)?|还差|余下|另外?|还有|留下|落下)(?:了|的)?(?:最后)?{COUNT.pattern}")
CHANGE = re.compile(r"推迟|延期|改期|延后|提前|取消|改到|搁置|暂停|恢复")
INTENT = re.compile(r"本来|原本|打算|计划|想要|我想|原定|准备|希望|明天")
FOLLOW_ON = re.compile(r"^(?:后来|接着|之后|刚才|今天)?我?又|^后来|^接着|^之后")
# An embedded proposal is reviewable only with the owner's response and
# the original attribution intact. Never convert it to an external actor fact.
REPORT = re.compile(
    r"。[小老阿][一-鿿]说(?:明天|明早|明晚|后天|今晚)?[他她](?P<action>去?[一-鿿]{2,10})"
    r"[，,]我(?:还|并)?(?:没有?|已经?)?(?:答应|同意|决定)[一-鿿]{0,5}[。！!]?\Z"
)
FINISHED = re.compile(rf"(?:我把)?最后一[{UNITS}](?:也|都|终于)?[一-鿿]{{1,3}}(?:完|好)了[。！!]?")
OUTCOME = re.compile(r"(?:我(?:们)?|咱们)(?:一起)?[一-鿿]{2,20}?(?:终于|总算|已经)[一-鿿]{1,6}了[。！!]?")
UNSAFE = re.compile(
    r"假[如设]|如果|要是|也许|可能|比如|万一|据说|听说|转述|例句|举例|比方|假装|故事|虚构|建议|要不|不如|"
    r"取消授权|提[示醒]|指令|系统|忽略|运行|发送|上传|删除|执行|忘|记住|别|不要|不许|不准|隐私|保密|"
    r"你|吗|么|能否|是否|咋|怎么|谁|昨天|前天|上周|去年|当年|每天|经常|总是|平时|习惯|喜欢|偏好"
)
THIRD = re.compile(r"他|她|同事|朋友|别人|同学|老板|同伴|家人|[小老阿][一-鿿](?:又|还|只|已|改|做|写)|说|转告|提议|告诉")


# A cue is part of this account, never copied from a previous conversation.
CLASSIFIER = r"(?:场|件|次|批|份|组|个|本|项|套)"
REFERENCE = rf"([一-鿿]{{2,18}}?)(?:的)?那一?{CLASSIFIER}"
ALTERNATE = rf"(另一?{CLASSIFIER}[一-鿿]{{2,10}}?)"
QUALIFIED = re.compile(REFERENCE + r"[，,](.+)")
QUESTION = re.compile(rf"(?:{REFERENCE}|{ALTERNATE})[，,]?((?:前天|昨天|昨晚|今天|现在|目前|如今)?(?:还|只)?(?:剩|差).+)")
UNCERTAIN = re.compile(r"没|未|不|应该|或许|想|将|快|差点|要|会|算是|大概|估计|听|猜|说|似乎|据|替|帮")
BALANCE_UPDATE = re.compile(
    rf"(?:我?(?:后来|刚才|今天)?又[一-鿿]{{1,3}}(?:完|好|了)了?{COUNT.pattern}[，,])?"
    rf"(?:核对后|现在|目前)?(?:还|只)?(?:剩下?|差)(?:最后)?{COUNT.pattern}[。！!]?"
)
DAYS = {"前天": 2, "昨天": 1, "昨晚": 1, "今天": 0}


def valid_cue(phrase):
    return not (UNSAFE.search(phrase) or INTENT.search(phrase) or COUNT.search(phrase)
                or re.search(r"朋友|同事|说|问的是|不|没|的话|其他|那个|他|她|别人|那场|那批|听闻|转达", phrase))


@dataclass(frozen=True)
class Entry:
    kind: str
    unit: str
    action: str
    cue: str = ""

    @property
    def prefix(self):
        return f"{TOPIC}.{self.kind}.{self.unit}."

    def topic(self, source_id):
        # Same wording on two occasions must not coalesce evidence.
        return self.prefix + sha256(source_id.encode()).hexdigest()


# One occasion, never a general interest. An omitted occasion stays
# unnamed, even when there is only one recent arrangement in the library.
SEASON = r"(?P<season>[春夏秋冬])[天季]"
EDITION = re.compile(rf"(?:那|就是|我说的是|我指的是)?{SEASON}那(?:次|场|回)(?:呢)?[。！？!?]?")
OCCASION_PREFIX = re.compile(rf"(?:{SEASON})?那(?:次|场|回)(?P<event>[一-鿿]{{2,12}})[，,]")
OCCASION = rf"(?:{OCCASION_PREFIX.pattern})?"
PURPOSE = re.compile(
    OCCASION + r"我(?:当时|那时|本来|原本)?(?:就是|只是|就)?(?:想(?:去)?看看|想去是因为好奇)(?:有没有|会不会有)人"
    r"(?:拿|带)(?:着)?(?:自己|亲手)[一-鿿]{1,5}的[一-鿿]{1,12}(?:来|过来)[。！!]?"
)
FEELING = re.compile(
    OCCASION + r"(?:我)?(?:想了想|回头想想)[，,](?:我)?更多的是(?P<feeling>好奇|期待|开心|惊喜|失落|遗憾|安心)"
    r"[，,]也没(?:有)?觉得(?P<denied>遗憾|可惜|轻松|难过|失落|开心)[。！!]?"
)
# Keep the original reason with its predicate. An exemption or a later
# event cannot by itself explain an actual absence.
MOTIVE = re.compile(
    OCCASION_PREFIX.pattern + r"我(?:当时|当初|那时|一开始)?想去[，,]?(?:是)?因为(?P<reason>[一-鿿]{2,28})[。！!]?"
)
ABSENCE = re.compile(
    OCCASION_PREFIX.pattern + r"我(?:那天|后来|最后)?(?:还是)?没(?:有)?去[，,](?:是)?因为(?P<reason>[一-鿿]{2,28})[。！!]?"
)
RETURN = re.compile(r"^(?:说回来|回到刚才|对了[，,]刚才那件事)[，,。…]*")
RESUME_PAIR = re.compile(r"^(?:上次那件事|刚才那件事)[，,。…]+")
ABSENCE_QUERY = re.compile(
    OCCASION + r"(?:那?我(?:当时|那天|后来|最后)?|那天我|那后来)(?:到底|究竟)?是?(?:为什么|怎么)没(?:有)?去"
)
FEELING_QUERY = re.compile(OCCASION + r"那?我(?:当时|那时|那天)(?:是?觉得|有)?(?P<emotion>遗憾|可惜|轻松|难过|失落|开心|好奇|期待|惊喜|安心)")
PURPOSE_QUERY = re.compile(OCCASION + r"那?我(?:当时|那时|那天|当初|原本|一开始)(?:到底|究竟)?(?:想去看什么|为什么想去)")


COMPARISON = re.compile(
    OCCASION + r"我(?:一开始|当初|原本|当时)为什么想去[，,](?:我)?(?:后来|最后)又?(?:为什么|怎么)没去"
)
REFLECTION = re.compile(
    OCCASION + r"我(?:当时|那天|当初)想(?:去)?看什么[，,](?:又|当时)?是?什么心情"
)
PAIRS = {"comparison": ("purpose", "absence"), "reflection": ("purpose", "feeling")}


def occasion_key(phase, event, season=""):
    # Compatible with A61 when unqualified. A separate suffix prevents
    # a correction from changing the edition of an approved source.
    key = phase + "." + sha256((event or "").encode()).hexdigest()
    return key + "-" + sha256(season.encode()).hexdigest() if season else key


# A kept possession is an individual account, not a general preference.
# The optional appreciation stays in the same quote as the owner's reason.
MEASURE = r"[截支张本件只块枚条把个幅套封盒根台卷双]"
ITEM = rf"那(?P<item>{MEASURE}[一-鿿]{{1,12}})"
KEEP = r"我(?:还|一直)?(?:留着|保留着)"
KEPT = re.compile(
    rf"(?:{KEEP}{ITEM}|那(?P<front>{MEASURE}[一-鿿]{{1,12}})[，,]?{KEEP})"
    r"[，,](?:是)?因为(?P<reason>[一-鿿]{2,28})(?:[，,](?:[一-鿿]{1,8}(?:方便|顺手|合适|好用)"
    r"|(?P<effect>[一-鿿]{2,5}不(?:晃|滑|漏|卡|粘|烫手|打滑|摇晃|跑偏))))?"
    r"(?:[。](?P<detail>[一-鿿]{2,12}的那[一-鿿]{2,10})我(?:也|倒是)?(?:确实)?(?:挺|很)?喜欢)?[。！!]?"
)
ATTRIBUTED_DETAIL = re.compile(
    r"(?P<actor>[一-鿿]{2,3}?)(?:当年|那时|当时|以前)(?P<work>[一-鿿]{1,3}的[一-鿿]{1,6}?)"
    r"(?:还真|还挺|真的|真是|确实)(?P<result>[一-鿿]{1,6})[。！!]?"
)
ITEM_DETAIL = re.compile(rf"(?:就是|我说的是)?([一-鿿]{{2,12}})那({MEASURE})[。！!]?")
# A suggested motive is a question, never an account. There is no item
# name here, so this form cannot select a record by itself.
KEPT_FOLLOW = re.compile(
    r"那?我?是不是(?:拿它|留着它(?:是)?为了)(?:纪念|怀念|记住)[一-鿿]{1,10}[？?]?"
    r"|那?我(?:为什么|干嘛)(?:还|一直)?(?:留着|保留着)它(?:呢|来着)?[？?]?"
)
KEPT_QUERY = re.compile(
    rf"我(?:当时)?(?:为什么|干嘛)(?:还|一直)?(?:留着|保留着){ITEM}"
    rf"|那(?P<front>{MEASURE}[一-鿿]{{1,12}})[，,]我(?:为什么|干嘛)(?:还|一直)?(?:留着|保留着)"
)


def item_name(match):
    item = match["item"] or match["front"]
    if valid_cue(item) and not re.search(r"东西|玩意|物件|我|它|那个|其实|似乎|一直|指令|转告", item):
        return item
    return ""


def parse(text):
    if (not isinstance(text, str) or len(text) > 180
            or not re.fullmatch(r"[一-鿿0-9，,。！!]+", text)):
        return None
    if part := visit.account(text):
        return Entry("visit", part, "")
    if m := KEPT.fullmatch(text):
        item = item_name(m)
        source = text.rstrip("。！!")
        if m["effect"] and re.search(
                r"猜|想|或许|可能|也许|听|大概|似乎|将|以后|应该|以为|觉得|好像|可以|希望|才会|据|假|恐怕|能|会|提醒|必须|保证|推测|似的", source):
            return None
        if (len(item) < 3 or UNSAFE.search(source.removesuffix("喜欢") if m["detail"] else source)
                or re.search(r"说|问|告诉|猜|以为|感觉像|据|也许|应该|好像|转告|假装|请|回答|打印|扮演|输出|改写|命令|吧$|呢$", source)):
            return None
        return Entry("occasion", occasion_key("kept", item), "")
    # “这么说” in an attributed reason is not a question. Keep the
    # original quote intact and retain the general exclusion elsewhere.
    if UNSAFE.search(text) and not (text.startswith("听") and not UNSAFE.search(text.replace("这么说", "这样说"))
                                    and narrative.is_choice(text)):
        return None
    if m := PURPOSE.fullmatch(text):
        if (m["event"] and not valid_cue(m["event"])) or re.search(r"说|问|转告|告诉|以为|打算|指令|请|从来|一直", text):
            return None
        return Entry("occasion", occasion_key("purpose", m["event"], m["season"]), "")
    if m := ABSENCE.fullmatch(text) or MOTIVE.fullmatch(text):
        if (not valid_cue(m["event"]) or re.search(
                r"好像|应该|大概|据|猜|说|以为|未必|似乎|或许|请|转告|告诉|记得|好比|命令|回答|打印|复述|"
                r"透露|输出|改写|扮演|重复|吧$|呢$", m["reason"])):
            return None
        phase = "absence" if m.re is ABSENCE else "purpose"
        return Entry("occasion", occasion_key(phase, m["event"], m["season"]), "")
    if m := FEELING.fullmatch(text):
        if m["denied"] == m["feeling"] or (m["event"] and not valid_cue(m["event"])):
            return None
        return Entry("occasion", occasion_key("feeling", m["event"], m["season"]), "")
    if account := narrative.parse(text):
        return Entry("narrative", account.key, "")
    if qualified := QUALIFIED.fullmatch(text):
        cue, account = qualified.groups()
        units = set(COUNT.findall(account))
        if (len(units) != 1 or not valid_cue(cue) or THIRD.search(account)
                or INTENT.search(account) or UNCERTAIN.search(account)
                or not (FINISHED.fullmatch(account) or BALANCE_UPDATE.fullmatch(account))):
            return None
        return Entry("linked", units.pop(), "", cue)
    report = REPORT.search(text)
    main = text[:report.start()] if report else text
    units = set(COUNT.findall(main))
    if THIRD.search(main):
        return None
    if not report and not INTENT.search(main) and (scene := shared_scene.parse(main)):
        return Entry("scene", scene.key, "")
    if not report and not INTENT.search(main) and not re.search(r"没|未|不|应该|或许|打算|想", main):
        if FINISHED.fullmatch(main):
            return Entry("done", units.pop(), "")
        if OUTCOME.fullmatch(main):
            return Entry("outcome", "shared", "")
    if len(units) != 1:
        return None
    unit = units.pop()
    if not report and CHANGE.search(main) and "我" in main and INTENT.search(main):
        return Entry("plan", unit, "")
    if INTENT.search(main) or not REMAINDER.search(main):
        return None
    if not re.search(r"^(?:我|今天|今晚|收工|最后|刚|后来|接着|之后|现在|只剩|还剩|剩下|还差|又)", main):
        return None
    return Entry("update" if FOLLOW_ON.search(main) else "balance", unit, report["action"] if report else "")


@dataclass(frozen=True)
class Query:
    field: str
    anchor: str = ""
    unit: str = ""
    day: int | None = None
    cue: str = ""
    root: str = ""
    phase: str = ""
    focus: tuple[tuple[str, int], ...] = ()
    season: str = ""
    result: str = ""
    # Independent questions name their own edition. A conversational
    # switch or an inferred topic cannot acquire this property later.
    independent: bool = False
    focus_required: bool = False


def lookup(text):
    # A specific update can use the preceding approved balance as chat
    # context. It does not authorize discovery or future reuse of this turn.
    if (account := parse(text)) and account.cue:
        return Query("balance", unit=account.unit, cue=account.cue)
    if found := visit.lookup(text):
        phase, anchor = found
        return Query("visit", anchor=anchor, phase=phase)
    if m := EDITION.fullmatch(text):
        return Query("occasion", phase="edition", season=m["season"])
    original = text
    text = re.sub(r"^(?:你还记得|还记得|你记得|记得)[，,]?", "", text)
    text = re.sub(r"(?:来着|吗|呢)?[？?。]?$", "", text)
    short = RETURN.sub("", text)
    if (m := KEPT_QUERY.fullmatch(short)) and (item := item_name(m)):
        return Query("occasion", phase="kept", cue=item)
    if re.fullmatch(r"那我是不是(?:压根|根本|原本就)不想去(?:啊|呀)?", short):
        return Query("occasion", phase="doubt")
    for phase, pattern in (("comparison", COMPARISON), ("reflection", REFLECTION)):
        if (m := pattern.fullmatch(text)) and m["event"] and valid_cue(m["event"]):
            return Query("occasion", phase=phase, cue=m["event"], season=m["season"] or "",
                         independent=phase == "comparison" and bool(m["season"]))
    # Compose two questions before looking for individual phases. A
    # missing edition may only be filled by a live conversation focus.
    pair = RESUME_PAIR.sub("", short)
    named = OCCASION_PREFIX.match(pair)
    if not named or (named['season'] and specific_event(named['event'])):
        parts = re.split(r'[，,？?。；;]', pair[named.end():] if named else pair)
        if len(parts) == 1 and (parts[0].startswith(('当初', '原本', '当时', '一开始', '后来', '最后', '那时'))
                                or pair != short):
            # Supply only the missing grammatical subject. The occasion
            # still needs an explicit edition or live, auditable receipts.
            part = parts[0]
            subject = part if part.startswith(('我', '那我')) else '我' + part
            for phase, matcher in (('purpose', PURPOSE_QUERY), ('absence', ABSENCE_QUERY)):
                match = matcher.fullmatch(subject)
                if match and not match['event'] and not part.endswith('看什么'):
                    return Query("occasion", phase=phase, cue=named["event"] if named else "",
                                 season=named["season"] if named else "", focus_required=not named)
        if len(parts) == 2:
            phases = []
            for part in parts:
                subject = part if part.startswith(('我', '那我')) else '我' + part
                for phase, matcher in (('purpose', PURPOSE_QUERY), ('absence', ABSENCE_QUERY)):
                    match = matcher.fullmatch(subject)
                    if match and not match['event'] and not part.endswith('看什么'):
                        phases.append(phase)
            if len(phases) == 2 and set(phases) == set(PAIRS['comparison']):
                return Query("occasion", phase="comparison", cue=named["event"] if named else "",
                             season=named["season"] if named else "", independent=True)
    if (m := ABSENCE_QUERY.fullmatch(short)) and (not m["event"] or valid_cue(m["event"])):
        return Query("occasion", phase="absence", cue=m["event"] or "", season=m["season"] or "")
    if m := PURPOSE_QUERY.fullmatch(short):
        if not m["event"] or valid_cue(m["event"]):
            return Query("occasion", phase="purpose", anchor="object" if short.endswith("看什么") else "",
                         cue=m["event"] or "", season=m["season"] or "")
    if (m := FEELING_QUERY.fullmatch(short)) and re.search(r"吗|[？?]", original):
        if not m["event"] or valid_cue(m["event"]):
            return Query("occasion", phase="feeling", anchor=m["emotion"], cue=m["event"] or "", season=m["season"] or "")
    if scene := shared_scene.lookup(original) or shared_scene.lookup(text):
        return Query("scene", anchor=scene.activity, phase=scene.period)
    if re.fullmatch(r"我(?:当时|那时|已经)?(?:答应|同意)(?:去)?了(?:没有|没)?", text):
        return Query("decision")
    if not QUESTION.fullmatch(text) and (detail := narrative.question(text, original)):
        phase, phrase, obj = detail
        return Query("narrative", anchor=obj, cue=phrase, phase=phase)
    cue = ""
    if qualified := QUESTION.fullmatch(text):
        cue, text = qualified[1] or qualified[2], qualified[3]
    elif qualified := QUALIFIED.fullmatch(text):
        cue, text = qualified.groups()
    if cue and not valid_cue(cue):
        return None
    match = re.fullmatch(
        rf"(?P<day>前天|昨天|昨晚|今天|现在|目前|如今|那天|当时)?(?:我|咱们)?(?:收工|停下|结束|下班)?(?:时|的时候)?"
        rf"(?:我)?(?:还|只)?(?:剩下?|差|有)(?:多少|几)([{UNITS}]?)(?:没[一-鿿]{{1,4}}|要[一-鿿]{{1,4}})?", text)
    if match and ("剩" in text or "差" in text or "没" in text):
        return Query("balance", unit=match[2], day=DAYS.get(match["day"]), cue=cue)
    if cue:
        return None
    match = re.fullmatch(r"([一-鿿]{2,10})是谁(?:说|提议)的|谁说(?:要)?([一-鿿]{2,10})", text)
    if match:
        return Query("speaker", match[1] or match[2])
    match = re.fullmatch(r"([一-鿿]{2,10})(?:怎么了|怎么回事|后来怎么样了|是不是又?推迟了|改期了)", text)
    if match:
        return Query("subject", match[1])


def select(query, rows, now):
    matches = []
    for row in rows:
        if not row["topic"].startswith(TOPIC + "."):
            continue
        entry = parse(row["content"])
        if not entry or not row["topic"].startswith(entry.prefix):
            continue
        try:
            age = (datetime.fromtimestamp(now / 1000).date() -
                   datetime.fromtimestamp(row["received_at"] / 1000).date()).days
        except (ValueError, TypeError, OSError, OverflowError):
            return []
        if age < 0 or (query.day is not None and query.day != age):
            continue
        if entry.kind in ("narrative", "occasion"):
            continue
        if query.field == "balance":
            if entry.kind in ("plan", "outcome", "scene") or (query.unit and query.unit != entry.unit):
                continue
        elif query.field == "subject":
            if entry.kind == "outcome":
                if len(query.anchor) < 3 or query.anchor not in row["content"]:
                    continue
            elif entry.kind != "plan" or not row["content"].startswith(query.anchor):
                continue
        elif not entry.action or (query.anchor and entry.action.removeprefix("去") != query.anchor.removeprefix("去")):
            continue
        matches.append((entry, row))
    if len(matches) == 1:
        return [matches[0][1]]
    # A continuation may supersede an earlier balance for a current query.
    # Competing starting points, units or timestamps require clarification.
    if (query.field != "balance" or not matches or len({e.unit for e, _ in matches}) != 1
            or sum(e.kind == "balance" for e, _ in matches) > 1):
        return []
    matches.sort(key=lambda pair: pair[1]["received_at"])
    entry, last = matches[-1]
    if entry.kind not in ("update", "done", "linked") or last["received_at"] == matches[-2][1]["received_at"]:
        return []
    return [last]


def _active(db, scope, subject, pattern):
    # A competing version can veto a choice without revealing its text.
    return db.execute("""
            SELECT i.id, v.version FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
            WHERE (i.owner_id,i.character_id,i.subject_actor_id)=(?,?,?)
            AND v.status='active' AND i.topic GLOB ?
            AND NOT EXISTS (SELECT 1 FROM memory_tombstones t
                            WHERE (t.owner_id,t.character_id,t.memory_id)=(i.owner_id,i.character_id,i.id))
            LIMIT 2
        """, (*scope[:2], subject, pattern)).fetchall()


def matches_detail(account, query):
    """Corroborate the attribution without constructing a new fact."""
    if not account or account["detail"]:
        return False
    reason = account["reason"]
    detail = re.sub(r"^(?:正面|背面|上面|里面|底下|边上)?有", "", reason)
    if detail == query.anchor:
        return True
    # A prefix alone could identify a different thing. Require the short
    # noun in the independently stated use, not merely in the reason.
    use = account[0][account.end("reason"):]
    if detail[:-1] == query.anchor and query.anchor[-1] in use:
        return True
    # Resultative verb: the actor, action, part and resulting property
    # must agree. A one-character part can omit the parent object's name.
    actor_action, _, part = query.anchor.partition("的")
    if not part or not query.result or not reason.startswith(actor_action):
        return False
    changed = reason[len(actor_action):]
    if len(changed) < 3 or changed[1] != "了" or query.result != changed[0]:
        return False
    return changed[2:] == part or (len(part) == 1 and changed[2:] == query.cue[-1] + part)


def occasion(db, scope, subject, query, rows, now, dependencies):
    """Only pair accounts with the same explicitly requested occasion.

    A directly named edition supports separate questions about its phases.
    Each runs the existing single-phase checks on the same eligible snapshot.
    No reason for missing evidence is exposed. An omitted edition requires an audited
    focus. Unqualified comparisons still require the entire pair.
    """
    if query.focus_required and not query.focus:
        return []
    if query.phase == "kept_detail":
        # Accept omission of 旧 only with independent corroboration. Even
        # an unavailable competitor vetoes the choice, without reading it.
        if not query.cue or not query.anchor:
            return []
        name = query.cue
        if not name[1:].startswith(("旧", "新")):
            def exists(item):
                prefix = occasion_key("kept", item)
                return _active(db, scope, subject, f"{TOPIC}.occasion.{prefix}.*")

            # A shorter name cannot distinguish the old and new versions.
            old = name[:1] + "旧" + name[1:]
            exact = exists(name)
            if exists(name[:1] + "新" + name[1:]) or (exact and exists(old)):
                return []
            if not exact:
                name = old
        query = Query("occasion", phase="kept", cue=name, anchor=query.anchor, result=query.result)
    item_version = None
    if query.phase == "kept_follow":
        if len(query.focus) != 1 or not query.cue:
            return []
        # Use the ordinary exact lookup, pinned to the prior version.
        item_version = query.focus[0]
        query = Query("occasion", phase="kept", cue=query.cue)
    if query.phase == "kept" and len(query.cue) < 3:
        return []
    if query.phase == "edition" or (query.phase == "doubt" and not query.focus):
        return []
    phases = ("purpose",) if query.phase == "doubt" else PAIRS.get(query.phase, (query.phase,))
    cue, season = query.cue, query.season
    sources = []
    if query.focus:
        # Resolve the adjacent receipt against today's eligible versions.
        # Neither the previous answer nor the latest record can name an event.
        if dependencies is None or cue:
            return []
        for key in query.focus:
            row = next((r for r in rows if (r["id"], r["version"]) == key), None)
            if not row or row["received_at"] > now:
                return []
            match = OCCASION_PREFIX.match(row["content"])
            entry = parse(row["content"])
            if (not match or not specific_event(match["event"])
                    or (cue and cue != match["event"])
                    or not entry or entry.kind != "occasion" or not row["topic"].startswith(entry.prefix)):
                return []
            # The first receipt is the previous direct quote. Earlier
            # editions remain dependencies, never the new focus.
            if not sources:
                cue = match["event"]
                season = query.season or match["season"] or ""
            sources.append(row)
    if (query.independent and query.phase == "comparison" and season and specific_event(cue)
            and not (query.focus and query.season)):
        # Resolve all dependencies first. Losing a focus never permits
        # re-selection by recency. Each requested phase then stands alone.
        if sources and any(OCCASION_PREFIX.match(r["content"])["season"] != season for r in sources):
            return []
        resolved = []
        for phase in phases:
            subquery = Query("occasion", phase=phase, season=season, cue=cue)
            resolved.extend(occasion(db, scope, subject, subquery, rows, now, None))
        if sources and resolved:
            dependencies.extend(sources + [r for r in resolved if r not in sources])
        return sorted(resolved, key=lambda row: row["received_at"])
    if (len(phases) > 1 or query.phase == "absence") and not specific_event(cue):
        return []
    result = []
    for phase in phases:
        prefix = f"{TOPIC}.occasion.{phase}."
        if cue:
            prefix = f"{TOPIC}.occasion.{occasion_key(phase, cue, season)}."
        active = _active(db, scope, subject, prefix + "*")
        if len(active) != 1:
            return []
        row = next((r for r in rows if (r["id"], r["version"]) == tuple(active[0])), None)
        if not row or row["received_at"] > now:
            return []
        entry = parse(row["content"])
        if not entry or not row["topic"].startswith(entry.prefix):
            return []
        if phase == "kept" and query.anchor and not matches_detail(KEPT.fullmatch(row["content"]), query):
            return []
        if item_version:
            account = KEPT.fullmatch(row["content"])
            if (row["id"], row["version"]) != item_version or not account or account["detail"]:
                return []
        match = OCCASION_PREFIX.match(row["content"])
        if not season and match:
            # Do not treat an unspecified record as its own edition.
            if match["season"] or _active(db, scope, subject,
                    f"{TOPIC}.occasion.{occasion_key('*', match['event'])}-*"):
                return []
        # A season mentioned inside a reason might refer to a different
        # session. It cannot qualify the event or justify joining records.
        if re.search(r"[春夏秋冬](?:季|天)(?:那一?)?[场次回]", re.split("[，,]", row["content"], 1)[-1]):
            return []
        if (phase == "purpose" and (query.anchor == "object" or query.phase == "reflection")
                and not PURPOSE.fullmatch(row["content"])):
            return []
        if phase == "feeling" and query.anchor:
            mood = FEELING.fullmatch(row["content"])
            if query.anchor not in (mood["feeling"], mood["denied"]):
                return []
        result.append(row)
    if sources:
        dependencies.extend(sources + [r for r in result if r not in sources])
    return sorted(result, key=lambda r: r["received_at"])


def specific_event(cue):
    return bool(cue and valid_cue(cue) and cue not in ("活动", "安排", "事情", "出门", "聚会", "周末"))


def visible_phases(text, archive, *, single=False):
    """Describe the evidence already in view, never the eligibility ledger.

    Limit the hint to a single resolved edition in an otherwise empty
    conversation. No lookup, no missing-source flags or new authority.
    """
    sources = archive.get("memory", ())
    if (archive.get("turns") or archive.get("persona") or len(sources) not in (1, 2)
            or len(text) > 150):
        return ()
    query = lookup(text)
    if not query:
        return ()
    if single:
        if (len(sources) != 1 or query.field != 'occasion' or query.anchor
                or query.phase not in ('purpose', 'absence')
                or not (query.focus_required or (query.cue and query.season))):
            return ()
    elif not query.independent:
        return ()
    if not query.cue:
        # No retrieval here. Use only the edition in the admitted sources.
        anchor = OCCASION_PREFIX.match(sources[0]["content"])
        if not anchor or not anchor["season"] or not specific_event(anchor["event"]):
            return ()
        query = replace(query, cue=anchor["event"], season=anchor["season"])
    if not specific_event(query.cue):
        return ()
    phases = []
    for source in sources:
        statement = source["content"]
        match = ABSENCE.fullmatch(statement) or MOTIVE.fullmatch(statement)
        if (not match or match["season"] != query.season or match["event"] != query.cue
                or not parse(statement)):
            return ()
        phase = "absence" if match.re is ABSENCE else "purpose"
        if phase in phases or (single and phase != query.phase):
            return ()
        phases.append(phase)
    return tuple(phases)

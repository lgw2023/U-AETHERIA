"""One reviewed account per source. Never reconstruct a story by joining quotes."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import re

from . import narrative, shared_scene

TOPIC = "interaction.progress"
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


def parse(text):
    if (not isinstance(text, str) or len(text) > 180 or UNSAFE.search(text)
            or not re.fullmatch(r"[一-鿿0-9，,。！!]+", text)):
        return None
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


def lookup(text):
    # A specific update can use the preceding approved balance as chat
    # context. It does not authorize discovery or future reuse of this turn.
    if (account := parse(text)) and account.cue:
        return Query("balance", unit=account.unit, cue=account.cue)
    original = text
    text = re.sub(r"^(?:你还记得|还记得|你记得|记得)[，,]?", "", text)
    text = re.sub(r"(?:来着|吗|呢)?[？?。]?$", "", text)
    if short := re.fullmatch(r"那([一-鿿]{1,6})呢[？?]?", original):
        if not re.search(r"那|另|今天|昨天|前天|现在|目前|当时|后来|最后|我|你", short[1]):
            return Query("narrative", anchor=short[1], phase="resource")
    if not QUESTION.fullmatch(text) and not text.startswith(("那首", "那本")) and (detail := narrative.question(text)):
        phase, phrase, obj = detail
        if phase != "stance" or phrase or not re.fullmatch(r"我(?:当时|那时|已经)?(?:答应|同意)(?:去)?了(?:没有|没)?", text):
            return Query("narrative", anchor=obj, cue=phrase, phase=phase)
    if scene := shared_scene.lookup(original) or shared_scene.lookup(text):
        return Query("scene", anchor=scene.activity, phase=scene.period)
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
    if re.fullmatch(r"我(?:当时|那时|已经)?(?:答应|同意)(?:去)?了(?:没有|没)?", text):
        return Query("decision")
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
        if entry.kind == "narrative":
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

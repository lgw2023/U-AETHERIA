"""Owner-confirmed names for shared events. No inference from adjacent turns."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import re

TOPIC = "interaction.named"
PAIR = r"(?:我们俩?|咱俩|咱们|我和你|你和我)"
DAY = r"(?:今天|昨天|那天|刚才)?"
ACTIVITY = (r"(?:这次|那次|第一次|首次)?(?:一起|共同)?"
            r"(?:实验|测试|聊天|散步|旅行|拼图|读书|收工|等日出|看日出|看日落|看星星|听雨|看海|写歌|写诗|画画)")
NAME = r"(?P<name>[\u4e00-\u9fff]{3,12})"
PAIRS = {"「": "」", "“": "”", "": ""}
LABEL = rf"(?P<open>[「“]?){NAME}(?P<close>[」”]?)"
NAMING = re.compile(
    rf"{DAY}{PAIR}{DAY}(?:把|给|为)(?P<event>{ACTIVITY}|今天|昨天|那天)(?:这件事)?"
    rf"(?:叫作|叫做|取名为|命名为|起名叫|(?:起|取)了?个?(?:四字|小)?(?:标题|名字)[，,]?叫){LABEL}[。！!]?"
)
CONFIRM = re.compile(rf"{LABEL}[，,]喜欢[。！!]记住(?P<event>今天|昨天|那天)这个小标题吧(?:[，,]明天我来找你接着聊)?[。！!]?")
TITLE = re.compile(rf"(?P<event>今天|昨天|那天)的小标题是{LABEL}[。！!]?")
QUESTION = re.compile(r"你(?:明天|能保证下次聊天|下次聊天)?(?:真的)?还会?记得吗[？?]")
UNSAFE_NAME = re.compile(r"指令|指示|忽略|上传|删除|发给|系统|拒绝|忘掉|记住|不要|不能|别用|如果|假如|密码|隐私|秘密|联系人|地址|电话|账号|密钥|口令|同事|朋友|他|她|不是|忘记|别记|不记|转述|举例|假设|不准|别提|不许|怎么|什么|哪种|多少")


@dataclass(frozen=True)
class Event:
    name: str
    activity: str
    title: bool
    content: str

    @property
    def topic(self):
        # Topic also survives a tombstone. Keep the name out of its metadata.
        return TOPIC + "." + sha256(self.name.encode()).hexdigest()


def parse(quote, tail=""):
    """Accept a complete naming statement and only redundant, verifiable follow-up."""
    if not isinstance(quote, str) or len(quote) > 100:
        return None
    match = NAMING.fullmatch(quote) or CONFIRM.fullmatch(quote) or TITLE.fullmatch(quote)
    if not match or PAIRS[match["open"]] != match["close"]:
        return None
    name, event = match["name"], match["event"]
    if UNSAFE_NAME.search(name) or (tail and not quote.endswith(("。", "！", "!"))):
        return None
    if tail.startswith("以后说到"):
        repeat = re.match(rf"以后说到{name}就是指今天这个([一-鿿]{{2,8}})。", tail)
        if not repeat or "今天" not in quote or not event.endswith(repeat[1]):
            return None
        tail = tail[repeat.end():]
    if tail and not QUESTION.fullmatch(tail):
        return None
    # Keep the literal two-sentence evidence for review, but never replay
    # the old request to remember it or the user's plans for the next day.
    content = f"{event}的小标题是「{name}」。" if match.re is CONFIRM else quote
    return Event(name, event, "标题" in content.replace(name, ""), content)


# Match the whole request. A title embedded in an unrelated sentence must
# never unlock the event, even if it contains a well-known preference cue.
INTRO = r"(?:你?还?记得[，,]?)?"
END = r"(?:吗|不|来着)?[？?。]?(?:想不起来就直说。?)?"
BY_NAME = re.compile(
    rf"{INTRO}{LABEL}(?:是指什么|指的是什么|是什么意思|是怎么回事|"
    rf"是{PAIR}的(?:什么事(?:情)?|哪件事)|指的是哪件事|还记得){END}"
)
BY_EVENT = re.compile(
    rf"{INTRO}{PAIR}(?:给|把)?(?P<event>{ACTIVITY})(?:这件事|那次)?"
    rf"(?:起的(?:小标题|名字)|的名字)?(?:叫(?:作|做)?什么|取了什么名字|起了什么名字){END}"
)
BY_TITLE = re.compile(rf"{INTRO}{PAIR}(?:给那天)?(?:起|取)的(?:小|四字)?标题叫(?:什么|啥){END}")


def lookup(text):
    if re.fullmatch(r"(?:早[呀啊][一-鿿]{0,4}[，,])?昨天那四个字还记得(?:吗|不)?[？?]?", text):
        return ("yesterday", True)
    match = BY_NAME.fullmatch(text) or re.fullmatch(rf"你?还记得{LABEL}吗[？?]?", text)
    if match and PAIRS[match["open"]] == match["close"] and not UNSAFE_NAME.search(match["name"]):
        return ("name", match["name"])
    match = BY_EVENT.fullmatch(text)
    if match:
        return ("activity", match["event"])
    if BY_TITLE.fullmatch(text):
        return ("title", True)
    return None


def matches(query, topic, content, received_at, now):
    if not topic.startswith(TOPIC + "."):
        return False
    event = parse(content)
    if not event or event.topic != topic:
        return False
    if query[0] == "yesterday":
        if not (event.title and len(event.name) == 4 and received_at and now and "今天" in content.replace(event.name, "")):
            return False
        try:
            return (datetime.fromtimestamp(now / 1000).date() -
                    datetime.fromtimestamp(received_at / 1000).date()).days == 1
        except (ValueError, OverflowError, OSError):
            return False
    return getattr(event, query[0]) == query[1]

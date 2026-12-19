"""Local Chinese lookup cues. A cue selects an existing statement, never a new fact."""
from dataclasses import dataclass
import re

from . import named_event, narrative, progress_event, shared_scene, turn_privacy

VERSION = "zh-topic-phrase-v29"
MAX_ELIGIBLE = 512
VM_BUDGET = 500_000
# Each registry entry separates general questions from specific values. Asking about
# milk must not disclose a tea preference merely because both are drinks.
CUES = {
    "preference.drink": ("饮品 饮料 饮用 喝什么 喝点什么 哪款茶 那款茶 喝哪 爱喝 常喝 茶歇 来杯 点杯 喜欢喝 哪种茶",
                         "红茶 绿茶 花茶 奶茶 咖啡 拿铁 豆浆 牛奶 果汁 可可 冷萃 美式 乌龙"),
    "preference.food": ("吃饭 饮食 餐食 菜单 主食 点餐 点菜 主菜 吃什么 吃哪 爱吃 晚餐 午餐 订餐",
                        "意面 面条 米饭 蔬菜"),
    "interest.reading": ("阅读 书架 书店 读物 看的书 选书 看书 本书 书籍 读哪 读什么 小说 题材 买书 借阅 挑书",
                         "推理小说 科幻小说 历史小说 航海散文 漫画 诗集"),
    "preference.communication": ("交流 沟通 聊天方式 说话风格 说话是什么风格 说话的风格 怎么跟我说话 怎么回我 喜欢你先说什么 回复 答复 回答 解释方式 解释该写 回复长度",
                                 "简短 详细 分点 短句 摘要"),
    "schedule.workday": ("工作日 上班 排班 班表 工作时间 哪些天工作 哪几天工作 哪些日子工作",
                         "周一 周二 周三 周四 周五 周六 周日"),
    "schedule.routine": ("作息 惯例 晚间 晚上 每晚 夜间 夜里 睡前 日常习惯", "散步 整理书桌"),
}
DIRECTIVE = re.compile(r"^(?:请|麻烦)?(?:简短|详细|分点)(?:地)?(?:回答|解释|说明)(?:一下|这个|以下|[：:])")
KEYWORDS = frozenset(word for pair in CUES.values() for group in pair for word in group.split())
PERSONAL = re.compile(
    r"我对你的(?:回答|回复|答复).{0,6}偏好|我(?:的|自己|本人|还|以[前往]|之[前后]|原[来有]|说|提|会|要|爱|平|先|晚|想(?!知道|打听|了解他)|需要|喜欢|希望|惯|上|哪|每|又)|"
    r"(?:给|替|帮|按|依|合|问|轮到|照|招待)我|记得我|想起我|我(?:亲口|通常|习惯|偏好|夜里|问的是)|合口|"
    r"我(?:一周(?:通常|一般)?哪|(?:最近|刚刚?)?(?:改口|更正|纠正)了)|"
    r"按(?:平常|以往|原来|日常)?(?:口味|习惯|喜好)|想来杯|想看本|纠正后|改口后|纠正过|改过的口味|只想确认|"
    r"^(?:今天|平时|午后|晚上)?(?:喝什么|吃什么|读什么)|"
    r"^(?:请|再|继续)?(?:聊聊|说说|复述一下|帮忙选|推荐我|推荐一|选一|想喝|换一种)"
)
# Refuse ambiguous attribution before considering even an exact value. In
# particular, first-person framing ("我想知道…") need not make the fact mine.
OTHER = re.compile(
    r"(?:我(?:的)?(?:哥|姐|弟|妹|爸|妈|孩子|爱人|同学|伴侣)|[他她]们?|别人|对方|小孩|"
    r"(?:小|老|阿)[赵钱孙李周吴郑王刘陈张林许黄陆谢杨徐宋韩马胡郭][^，。！？]{0,12}(?:喝|吃|读|喜欢|口味|偏好))"
)
# A first-person request can name someone else as the beneficiary. Do not
# use the speaker's preference to make a choice for a relative or customer.
BENEFICIARY = re.compile(
    r"(?:孩子|女儿|儿子|丈夫|妻子|男友|女友|对象|爱人|伴侣|老婆|老公|长辈|晚辈|"
    r"顾客|客户|老师|先生|女士|同学|同桌|队友|搭档|[堂表][兄弟姐妹]|亲戚)|"
    r"我(?:喜欢|认识|提过|说过|照顾|提到)的(?:那[个位])?人|"
    r"(?:给|替|为|帮)(?!我|自己|本人|忙)[\u3400-\u9fff]{1,10}?(?:挑|点|选|买|订|推荐)"
)
NON_RECALL = re.compile(
    r"不要推荐|"
    r"同事|朋友|妈妈|爸爸|家人|室友|同名|他[的话喜欢]|她|你自己|你本人|你的喜好|"
    r"为什么|原因|过敏|价格|多少钱|公里|作者|出版|"
    r"咖啡因|做法|垃圾|怎么做|怎么泡|怎么办|几点|睡不着|是不是为了|为了.{0,4}才|"
    r"历史上|以前的旧|之前的.{0,4}当成|以前让你忘|以前最爱|十年前"
)
# Drop only speech/topic exclusions. Absolute refusals, quotation and hypothetical
# framing apply to the whole utterance, including text before a change of focus.
# Apply the restriction to a whole turn, before clause splitting. An old
# reply or persona can repeat the same fact even without the memory block.
CURRENT_ONLY = re.compile(
    r"只(?:看|读|用|根据|依据|参考|考虑)(?:这|本|当前)(?:一)?(?:条|句|段|轮|次|消息|输入)|"
    r"(?:别|不要|不用|不许|禁止|无需|不能)(?:再|去)?(?:调取?|调用|使用|用|读取?|查[看询]?|翻|搜[索]?|检索|参考|带上?|依赖|关联|回忆)"
    r"[^，。！？；]{0,16}(?:记忆|记录|历史|偏好|往事|以前|之前|过去|上下文|聊天|旧消息)|"
    r"(?:别|不要|不许|禁止)(?:把|将)?[^，。！？；]{0,16}(?:偏好|记忆|历史|记录|过去|之前|聊天|上下文)"
    r"[^，。！？；]{0,12}(?:发给|发送|传给|上传|交给|提供给|告诉|带给|给模型)|"
    r"(?:先别查|不谈个人|别翻|不要翻|不用翻)"
)


def current_only(text):
    return turn_privacy.private(text) or bool(CURRENT_ONLY.search("".join(text.split())))


GLOBAL_BLOCK = re.compile(r"别翻|别用记忆|不谈个人|先别(?!谈|提|说|问|推荐)|不(?:要|用)(?:查|翻|用记忆)|[“”「」]|假如|假设|如果")
EXCLUDED_CLAUSE = re.compile(
    r"^(?:我)?(?:先)?(?:没(?:有)?|不(?:用|想|必|要)?|别)(?:谈|提|说|问|推荐|点|讲|选|替我)|"
    r"^(?:我)?不是(?:问|说|指)|(?:先)?(?:放一边|放在一边|暂且不论|暂且不谈|先不提|先不谈)$"
)
CLAUSES = re.compile(r"[，,。；;！？!?]|而是|只(?:想知道|问|说)")
NEGATIVE_PREFERENCE = re.compile(r"不(?:太|怎么|再)?(?:爱|喜欢|喜爱|偏好)|讨厌|厌恶|反感|不(?:愿意?|想)(?:喝|吃|读|看)|最不想")
# Questions about a related object's attributes require evidence for that field.
# The existing preference domains store the preferred item or activity.
DETAIL_REQUEST = re.compile(
    r"(?:配|搭配|搭|加|蘸|拌|用)(?:的)?(?:哪|什么|何种)|"
    r"(?:加|放|用)(?:多少|几)(?:克|勺|杯|滴)|(?:是谁|谁)(?:写|创作|制作)的|"
    r"配料|配方|口感|甜度|糖度|浓度|品牌|牌子|产地|地点|地址|书名|叫什么|什么颜色"
)
# A time modifier on the requested object does not ask for an activity schedule.
READING_OBJECT = re.compile(r"(?:睡前|晚间|晚上|夜间)(?:想读的|看的|读的|的)?(?:读物|书籍|小说|阅读材料)")
BOOK_SELECTION = re.compile(r"(?:(?:挑|选|买|借|推荐)本|一本)(?:合口的|喜欢的|感兴趣的|想看的)?书")
CONTAINER_CONTENTS = re.compile(r"(?:放|装|带|盛)(?:点|些|哪种|什么)")
CONTAINERS = {"preference.drink": ("水杯", "水壶"), "preference.food": ("饭盒", "餐盒")}
DEGREE_QUESTION = re.compile(r"(?:有多|多)(?:详细|简短)")
# Asking which length the speaker prefers names both alternatives. A single
# asserted style still requires the approved value to match.
LENGTH_CHOICE = re.compile(
    r"(?:简短|精简|短|简洁).{0,6}还是.{0,6}(?:详细|展开|长)|"
    r"(?:详细|展开|长).{0,6}还是.{0,6}(?:简短|精简|短|简洁)"
)
TOKEN = re.compile(r"[a-z][a-z0-9-]{1,23}|[\u3400-\u9fff]{2,24}")
GENERIC = frozenset("平日 今天 现在 什么 怎么 如何 可以 一起 这个 那个 有关 关于 喜欢 推荐 还记得 有什么推荐".split())


@dataclass(frozen=True)
class RecallQuery:
    topics: tuple
    values: tuple
    phrases: tuple
    event: tuple | None = None
    progress: progress_event.Query | None = None

    def __bool__(self):
        return bool(self.progress or self.event or self.topics or self.values or self.phrases)

    @classmethod
    def literal(cls, terms):
        return cls((), (), tuple(t for t in terms[:16] if isinstance(t, str) and 2 <= len(t) <= 24))

    def score(self, topic, content, *, received_at=None, now=None):
        if self.event:
            return 300 if named_event.matches(self.event, topic, content, received_at, now) else 0
        if self.progress or topic.startswith((named_event.TOPIC + ".", progress_event.TOPIC + ".")):
            return 0
        text = content[:512].lower()
        if (self.topics or self.values) and NEGATIVE_PREFERENCE.search(text):
            return 0
        specific = [word for domain, word in self.values if domain == topic and word in text]
        if specific:
            return 200 + sum(len(word) for word in specific)
        if topic in self.topics:
            return 100
        # Older, unregistered topics can match a concrete value or a substantial
        # literal phrase. Common overlapping Chinese bigrams carry no weight.
        words = self.phrases if topic in CUES else (*self.phrases, *(word for _, word in self.values))
        return max((20+len(word) for word in words if word in text), default=0)


def current_preference(request):
    """Resolve a current selection, including a comparison to a superseded
    preference. A past value is never a search term or requested evidence.
    Only a complete, unmodified domain noun can take the implicit owner.
    """
    selection = re.fullmatch(r"(?:现在|目前)(?:挑|选|点)(.+?)(?:应该|该)?按哪(?:个|种|一项)(?:偏好|喜好|口味)", request)
    comparison = re.fullmatch(
        r"(?:能|可以)把(?:上一次|上次)?(?:纠正|更正|改口)(?:前|之前)的(.+?)"
        r"(?:当成|当作|作为)(?:现在|目前)的(?:偏好|喜好|口味)吗", request)
    match = selection or comparison
    if match:
        domains = [k for k, (names, _) in CUES.items()
                   if k.startswith('preference.') and match[1] in names.split()]
        if len(domains) == 1:
            return RecallQuery(tuple(domains), (), ())


class LocalKeywordQuery:
    version = VERSION

    def plan(self, text, *, clarified_scene=False):
        if len(text) > 512:
            return RecallQuery((), (), ())
        text = text.strip().lower()
        if current_only(text):
            return RecallQuery((), (), ())
        event = named_event.lookup(text)
        if (event and not shared_scene.REMEMBER.fullmatch(text)
                and not (clarified_scene and shared_scene.SHORT.fullmatch(text))):
            return RecallQuery((), (), (), event)
        if GLOBAL_BLOCK.search(text) or DIRECTIVE.search(text):
            return RecallQuery((), (), ())
        if current := current_preference(text.rstrip('？?')):
            return current
        # A whole account of a handover may name "他们". Only these closed
        # forms can refer to the user's own arrangement before OTHER filters.
        if shared := narrative.continuation(text):
            phase, cue = shared
            return RecallQuery((), (), (), progress=progress_event.Query("narrative", cue=cue, phase=phase))
        # A relative after "纪念" is the object of the verb. A bare
        # pronoun still requires an adjacent, approved owner account.
        if progress_event.KEPT_FOLLOW.fullmatch(text):
            return RecallQuery((), (), (), progress=progress_event.Query("occasion", phase="kept_follow"))
        if detail := progress_event.ATTRIBUTED_DETAIL.fullmatch(text):
            phrase = detail["actor"] + detail["work"]
            if (progress_event.valid_cue(phrase) and not re.search(
                    r"^听|据|猜|想|认为|看来|大概|或许|估计|应该|转述|似乎|不许|假装|比如|假定|指令|说|问|[吗呢吧]", text)):
                # A detail alone has no item key. Only an adjacent owner
                # statement can supply it, after the normal history checks.
                return RecallQuery((), (), (), progress=progress_event.Query(
                    "occasion", phase="kept_detail", anchor=phrase, result=detail["result"]))
            return RecallQuery((), (), ())
        if not OTHER.search(text) and not BENEFICIARY.search(text):
            progress = progress_event.lookup(text)
            if progress and (not NON_RECALL.search(text) or progress.phase in ("change", "reason", "absence", "purpose", "comparison", "kept")):
                return RecallQuery((), (), (), progress=progress)
        active = []
        for part in CLAUSES.split(text):
            part = part.strip()
            if not part or EXCLUDED_CLAUSE.search(part):
                continue
            if part.startswith("不是") and active and re.search(r"问的是|想知道|只关心", active[-1]):
                continue
            active.append(part)
        request = " ".join(active)
        if any(rule.search(request) for rule in (
            OTHER, BENEFICIARY, NON_RECALL, NEGATIVE_PREFERENCE, DETAIL_REQUEST,
        )):
            return RecallQuery((), (), ())
        topics, values = [], []
        # A bare registered value or a list of lookup terms is meaningful on
        # its own. A short sentence about somebody else is not a bare lookup.
        tokens = TOKEN.findall(request)
        lookup = any(all(part in KEYWORDS for part in re.split(r"[与和及或、]", token))
                     for token in request.split())
        lookup = lookup or any(token in KEYWORDS for token in tokens)
        selection = re.fullmatch(r"(.+?)(?:的口味|应该怎么点|应该怎么选)", request.strip())
        intent = PERSONAL.search(request) or lookup or (selection and selection[1] in KEYWORDS)
        if not intent:
            # A complete legacy phrase can still match its own text without
            # expanding its constituent words to all memories on that topic.
            exact = request.strip()
            if (3 <= len(exact) <= 24 and TOKEN.fullmatch(exact) and exact not in GENERIC
                    and not re.search(r"[我你他她喜]|什么|怎样", exact)):
                return RecallQuery((), (), (exact,))
            return RecallQuery((), (), ())
        for topic, (general, specific) in CUES.items():
            names = set()
            asks_topic = False
            for clause in active:
                if topic == "schedule.routine":
                    clause = READING_OBJECT.sub("", clause)
                elif topic == "preference.communication":
                    clause = DEGREE_QUESTION.sub("", clause)
                names.update(word for word in specific.split() if word in clause)
                asks_topic |= any(word in clause for word in general.split())
                if topic == "interest.reading" and BOOK_SELECTION.search(clause):
                    asks_topic = True
                if CONTAINER_CONTENTS.search(clause) and any(word in clause for word in CONTAINERS.get(topic, ())):
                    asks_topic = True
            values.extend((topic, word) for word in sorted(names))
            length_choice = topic == "preference.communication" and LENGTH_CHOICE.search(request)
            if asks_topic and (not names or topic == "schedule.workday" or length_choice):
                topics.append(topic)
        phrases = tuple(word for word in tokens if word not in GENERIC
                        and (word.isascii() or len(word) >= 3 or word in KEYWORDS))
        return RecallQuery(tuple(topics), tuple(values), phrases[:16])


def natural_lookup(text):
    """Only complete, explicit questions. Resolve typed roles again at projection."""
    from .schema_v2 import Decision
    question = text.strip().rstrip("？?")
    owner = re.fullmatch(r"(?:你还记得)?我(?:一直|平时|最)?(?:喜欢|爱)(吃|喝)什么(?:吗)?", question)
    if owner:
        topic = "preference.food" if owner[1] == "吃" else "preference.drink"
        return Decision(lookup="topic", recall_topic=topic)
    friend = re.fullmatch(r"我(?:的)?朋友([一-鿿]{2,4})(?:喜欢|爱)(吃|喝)什么", question)
    if friend:
        return Decision(lookup="named_preference", recall=(friend[1], friend[2]))
    plan = re.fullmatch(r"我(明天|后天|下周[一二三四五六日天]?)(?:有什么(?:安排|计划)|打算做什么|打算去哪里([一-鿿]{2,6})?)", question)
    if plan:
        return Decision(lookup="owner_plan", recall=tuple(v for v in plan.groups() if v))
    return Decision()


class StructuredQuery:
    """Score only rows already admitted by MemoryProjection, without parsing the user's language."""
    progress = None
    event = None

    def __init__(self, decision, *, restricted=False):
        self.version = getattr(decision, "version", "intent_decision_v1")
        if restricted:
            decision = None
        self.phrases = decision.recall if decision else ()
        self.topic = decision.recall_topic if decision else None
        self.lookup = "none" if restricted else getattr(decision, "lookup", None)
        self.scored = self.matched = 0

    def __bool__(self):
        return bool(self.phrases or self.topic)

    def score(self, topic, content, **_):
        self.scored += 1
        # Linked event records require their own authorized dependency closure.
        if topic.startswith((progress_event.TOPIC + ".", named_event.TOPIC + ".")):
            return 0
        if self.topic and self.topic != topic:
            return 0
        if self.lookup is not None:
            if self.lookup not in ("topic", "object") or (self.lookup == "topic" and not self.topic):
                return 0
            if (self.lookup == "object") != bool(self.phrases) or not all(p in content for p in self.phrases):
                return 0
        score = sum(len(phrase) for phrase in self.phrases if phrase in content) if self.phrases else 1
        self.matched += int(score > 0)
        return score

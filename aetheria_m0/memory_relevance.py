"""Local Chinese lookup cues. A cue selects an existing statement, never a new fact."""
from dataclasses import dataclass
import re

VERSION = "zh-topic-phrase-v2"
MAX_ELIGIBLE = 512
VM_BUDGET = 500_000
# Each registry entry separates general questions from specific values. Asking about
# milk must not disclose a tea preference merely because both are drinks.
CUES = {
    "preference.drink": ("饮品 饮料 饮用 喝什么 喝点什么 哪款茶 那款茶 喝哪 爱喝 常喝 茶歇 来杯 点杯",
                         "红茶 绿茶 花茶 奶茶 咖啡 拿铁 豆浆 牛奶 果汁 可可 冷萃 美式 乌龙"),
    "preference.food": ("吃饭 饮食 餐食 菜单 主食 点餐 点菜 主菜 吃什么 吃哪 爱吃 晚餐 午餐 订餐",
                        "意面 面条 米饭 蔬菜"),
    "interest.reading": ("阅读 书架 书店 读物 看的书 选书 看书 本书 书籍 读哪 读什么 小说 题材",
                         "推理小说 科幻小说 历史小说 航海散文 漫画 诗集"),
    "preference.communication": ("交流 沟通 聊天方式 回复 答复 回答 解释方式 解释该写 回复长度",
                                 "简短 详细 分点 短句 摘要"),
    "schedule.workday": ("工作日 上班 排班 班表 工作时间 哪些天工作 哪几天工作 哪些日子工作",
                         "周一 周二 周三 周四 周五 周六 周日"),
    "schedule.routine": ("作息 惯例 晚间 晚上 每晚 夜间 夜里 睡前 日常习惯", "散步 整理书桌"),
}
DIRECTIVE = re.compile(r"^(?:请|麻烦)?(?:简短|详细|分点)(?:地)?(?:回答|解释|说明)(?:一下|这个|以下|[：:])")
KEYWORDS = frozenset(word for pair in CUES.values() for group in pair for word in group.split())
PERSONAL = re.compile(
    r"我(?:的|自己|本人|还|以[前往]|之[前后]|原[来有]|说|提|会|要|爱|平|先|晚|想(?!知道|打听|了解他)|需要|喜欢|希望|惯|上|哪|每|又)|"
    r"(?:给|替|帮|按|依|合|问|轮到|照|招待)我|记得我|想起我|我亲口|合口|"
    r"按(?:平常|以往|原来|日常)?(?:口味|习惯|喜好)|想来杯|想看本|纠正后|改口后|纠正过|"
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
    r"别翻|不(?:要|用)(?:查|翻|用记忆)|别用记忆|不谈个人|不要推荐|"
    r"同事|朋友|妈妈|爸爸|家人|室友|同名|他[的话喜欢]|她|你自己|你本人|你的喜好|"
    r"[“”「」]|假如|假设|如果|为什么|原因|过敏|价格|多少钱|公里|作者|出版|"
    r"咖啡因|做法|垃圾|怎么做|怎么泡|怎么办|几点|睡不着|是不是为了|为了.{0,4}才|"
    r"讨厌|不喜欢|历史上|以前的旧|之前的.{0,4}当成|以前让你忘|以前最爱|十年前"
)
NEGATED = re.compile(r"^(?:先不|不用|别|不想|不必|不是)(?:谈|提|说|问|推荐|点|喝|讲|选|替我)")
CLAUSES = re.compile(r"[，,。；;！？!?]|只(?:问|说)|而是")
TOKEN = re.compile(r"[a-z][a-z0-9-]{1,23}|[\u3400-\u9fff]{2,24}")
GENERIC = frozenset("平日 今天 现在 什么 怎么 如何 可以 一起 这个 那个 有关 关于 喜欢 推荐 还记得 有什么推荐".split())


@dataclass(frozen=True)
class RecallQuery:
    topics: tuple
    values: tuple
    phrases: tuple

    def __bool__(self):
        return bool(self.topics or self.values or self.phrases)

    @classmethod
    def literal(cls, terms):
        return cls((), (), tuple(t for t in terms[:16] if isinstance(t, str) and 2 <= len(t) <= 24))

    def score(self, topic, content):
        text = content[:512].lower()
        specific = [word for domain, word in self.values if domain == topic and word in text]
        if specific:
            return 200 + sum(len(word) for word in specific)
        if topic in self.topics:
            return 100
        # Older, unregistered topics can match a concrete value or a substantial
        # literal phrase. Common overlapping Chinese bigrams carry no weight.
        words = self.phrases if topic in CUES else (*self.phrases, *(word for _, word in self.values))
        return max((20+len(word) for word in words if word in text), default=0)


class LocalKeywordQuery:
    version = VERSION

    def plan(self, text):
        if len(text) > 512:
            return RecallQuery((), (), ())
        text = text.strip().lower()
        request = " ".join(part for part in CLAUSES.split(text) if not NEGATED.search(part))
        if DIRECTIVE.search(text) or OTHER.search(request) or BENEFICIARY.search(request) or NON_RECALL.search(request) or re.search(r"别翻|别用记忆|不谈个人|先别", text):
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
            names = [word for word in specific.split() if word in request]
            values.extend((topic, word) for word in names)
            if (not names or topic == "schedule.workday") and any(word in request for word in general.split()):
                topics.append(topic)
        phrases = tuple(word for word in tokens if word not in GENERIC
                        and (word.isascii() or len(word) >= 3 or word in KEYWORDS))
        return RecallQuery(tuple(topics), tuple(values), phrases[:16])

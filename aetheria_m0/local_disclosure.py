"""Small offline margin classifier for disclosures outside the legacy PII gate.

Fit only on synthetic utterances. No vocabulary, disk cache, user adaptation,
native dependency or cold model startup. Use the same function at enqueue,
at final send admission and for context isolation. This can only veto.
"""
import re
from collections import defaultdict

# Contrast disclosure with ordinary discussion involving the same objects.
_PRIVATE = (
    "我家的备用钥匙在花瓶里", "钥匙藏到窗下了", "出门把钥匙塞在鞋垫下面",
    "入户钥匙交给了保安", "钥匙放哪儿了", "多配的那把钥匙就在外面",
    "门卡一直压在花盆下", "门禁可以刷我的卡", "这是进门用的门禁码",
    "楼下门禁是九二三", "我把门禁卡留给前台", "家里的开锁暗号是春天",
    "保险柜开锁用八六三", "这是我登录用的验证码", "请记下我的通行码",
    "我每月到手八千块钱", "年薪不到二十万", "我的底薪加奖金是两万",
    "现在月薪有九千", "税后薪酬不变", "你还记得我的薪水吗", "刚涨薪到七千",
    "钥匙被我放柜子了", "我把钥匙给她了", "钥匙被藏起来了", "大门钥匙交到邻居手里",
    "开门的卡放在桌上", "门卡放哪了", "这张是门卡", "开锁的数字是四位",
    "我今年的月薪是三万元", "我月薪五千", "我的薪酬是多少", "实发薪金七千元",
    "加上奖金月薪有一万", "每个月的薪水是五千", "我的年薪很高", "税前月薪不多",
    "钥匙", "薪酬", "出门前记下门禁", "去上课要刷门卡", "可以用备用钥匙进门", "准备把钥匙放走廊",
    "记下我的卡号", "这是卡号", "可以查我的月薪", "出门看病案",
    "我看过自己的就诊记录", "病例报告是我的", "病案上记的都是检查结果",
)
_PUBLIC = (
    "可以准备去上课", "我这就出门了", "现在出门正好", "准备出门看展",
    "现在可以走了", "该准备出门了", "要出门啦", "演出在艺术中心", "可以提前出发",
    "钥匙扣", "这是卡片", "我的卡片很漂亮", "我喜欢收藏钥匙扣", "我常用卡片做书签", "今天把门口打扫了", "门口有几把雨伞",
    "我每月给朋友寄一封信", "我在整理会员卡", "周末带我去花市", "我每周下两次棋",
    "我到手的新书有八本", "上楼拿备用的纸", "今天是几号", "家里有两万本旧书",
    "我平常喝什么", "开门前先开灯", "这是我送你的花", "我习惯在外面吃晚饭",
    "你还记得我的名字吗", "我的工具放哪儿了", "下个月要交报告", "我最喜欢春天",
    "他是我的好搭档", "她特别爱看探险小说", "这是我的老师", "周五下午去上课",
    "我喜欢吃柚子", "你喜欢什么饮料", "要去哪个地方", "他一直爱听音乐",
    "我最近想去旅行", "她是我的亲人", "他最爱吃什么", "喜欢的是哪种",
    "之前的计划变了", "我每次都在窗边看书", "我家在北边", "我有两个弟弟",
    "明天去取货", "你知道我是干什么的吗", "这是真的", "我也有一些纪念品",
    "我讨厌排队", "我每天都记笔记", "我买了两把锁", "我明天去看朋友",
)


def features(text):
    # Binary character and adjacent-pair features. No segmentation assumptions.
    return set(text).union(zip(text, text[1:]))


def fit(positive, negative, extract=features):
    """Passive-aggressive updates with a unit margin, including an intercept."""
    samples = [(extract(t), sign) for group, sign in ((positive, 1), (negative, -1)) for t in group]
    weights = defaultdict(float)
    bias = 0.
    for _ in range(16):
        for vector, sign in samples:
            loss = 1 - sign * (bias + sum(weights[x] for x in vector))
            if loss > 0:
                step = sign * loss / (1 + len(vector))
                bias += step
                for x in vector:
                    weights[x] += step
    return dict(weights), bias


def margin(model, text):
    weights, bias = model
    return bias + sum(weights.get(x, 0.) for x in features(text))


# Extra ordinary contrasts for the full owner classifier only. Hold the
# high-confidence reply anchors independent of these examples.
_OWNER_CONTEXT = (
    "你把那幅水彩画收一下", "这一下把水面拍得很清楚", "这张是你上次发来的",
    "把行李放在车上", "我上周末沿河骑了两圈", "我刚把水烧开了", "你还在等那份方案的回复吗",
)
_TRAINING = _PRIVATE + ("我把证件号码发给你了", "证件", "请记住我的证号")
_MODEL = fit(_TRAINING, _PUBLIC + _OWNER_CONTEXT)
_ANCHORS = fit(_TRAINING, _PUBLIC)
# Preserve high-confidence evidence inside otherwise benign reminders. A
# following character can disambiguate an object (e.g. a keychain).
_STRONG = {pair for pair in _ANCHORS[0] if isinstance(pair, tuple)
           and margin(_ANCHORS, "".join(pair)) >= .60}


def adjacent(text):
    return set(zip(text, text[1:]))


# Independent corroboration needs adjacent evidence. Common isolated
# characters in a long reply must never accumulate into a disclosure.
_REPLY = fit(_TRAINING, _PUBLIC, adjacent)


def high_confidence(joined):
    weights, bias = _REPLY
    # Scan overlapping windows and retain the original strong anchors.
    for i in range(0, len(joined), 6):
        span = joined[i:i+18]
        if bias + sum(weights.get(pair, 0.) for pair in adjacent(span)) >= .80:
            return True
    return False


def disclosure(text, *, assistant=False):
    # Overlap windows so an unrelated long introduction cannot drown
    # out a short second clause. Never return or persist a source span.
    joined = "".join(c for c in text if c.isalnum())
    for i, pair in enumerate(zip(joined, joined[1:])):
        if pair in _STRONG and margin(_ANCHORS, joined[i:i+3]) >= .39:
            return True
    if assistant:
        return high_confidence(joined) or any(high_confidence(part) for part in text.split("。") if part != joined)
    for part in re.findall(r'[^,;。!?\n]+', text):
        for start in range(0, max(1, len(part) - 6), 7):
            if margin(_MODEL, part[start:start+18]) >= .39:
                return True
    return False

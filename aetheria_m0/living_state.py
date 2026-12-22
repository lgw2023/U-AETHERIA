"""Resolve competing speech choices locally, without changing factual recall."""
from .organic import SELF

# Semantic domains in the existing local encoder. No text-pattern dispatch.
BASE = {"rest": "暂停聊天，安静休息，疲惫想缓一缓", "hurt": "伤心受挫，失落倾诉，想被理解",
           "play": "幽默游戏，轻松玩笑，一起逗趣", "choose": "个人审美，两个方案中更喜欢哪个，选择风格的理由",
           "ordinary": "日常闲聊，具体事实与日程询问"}


QUIET = {"rest", "company"}
DOMAINS = {**BASE,
           "sit": "先坐一会儿，缓缓情绪，希望有人在身边",
           "listen": "我很受挫，只需要听我说说，不用给建议",
           "solve": "陪我一起找原因，帮我解决故障，出个主意",
           "photo": "拍摄照片，几张图里哪一张更合适，听听你的眼光",
           "habit": "我做事的习惯，平时具体怎么操作，我想撤回这种做法",
           "personify": "要给家里的宠物安排一份拟人的工作，取一个好笑的职称",
           "layout": "版式设计，照片构图，图文的摆放和留白，怎样排版才好看",
           "sound": "挑一段声音给自己听，你会保留现场录音还是喜欢处理后的音效",
           "taste": "两种东西选一种留给自己，你喜欢哪一种，为什么",
           "style": "对物件的个人喜好，颜色，质感，香味与风格，你会挑哪件",
           "banter": "幽默段子，接着玩笑说个有趣的俏皮话，怎么接话",
           "fact": "回忆过去，我以前的东西是什么样子，叫什么名字",
           "prior": "我上一次选的是哪一个，回想我过去做的决定",
           "issue": "遇到故障效果不对，帮我分析问题怎么处理",
           "plans": "人生决定，如何选择工作方向和职业规划",
           "mood": "我今天很难过，明明很失落却还要假装没事",
           "past": "你还记得我们上次说过的那句话吗，回忆当时的事"}


def intent(decision, scores, query):
    if getattr(decision, "action", "none") != "none":
        return "rest"
    if (getattr(decision, "lookup", "none") != "none" or getattr(decision, "recall", ())
            or getattr(decision, "recall_topic", None)):
        return "lookup"
    if not query:
        return "rest"
    values = {k: (scores or {}).get(("need", k), 0.) for k in DOMAINS}
    # Contrast emotional support with active help and recollection. These
    # auxiliary scores must not change the margin of the original pause gate.
    company = max(values["sit"], values["listen"])
    competing = max(values[k] for k in ("solve", "past", "choose", "ordinary"))
    if company >= .51 and company - competing >= .025 and company > values["rest"] - .025:
        return "company"
    best = max(BASE, key=values.get)
    if best == "rest":
        # Ambiguous proximity to ordinary chat or distress must not
        # erase a factual lookup. Short pauses need a clear margin.
        margin = values["rest"] - max(values[k] for k in BASE if k != "rest")
        if margin >= .06 and values["rest"] >= .39:
            return "rest"
    # Match the current activity, never merely the presence of a trait or
    # a related historical scene. Abstain when there is no semantic evidence.
    recall = max(values["past"], values["fact"], values["prior"])
    mood = max(values["hurt"], values["mood"])
    play = max(values[k] for k in ("play", "personify", "banter"))
    if recall >= .42 and recall > max(mood, values["choose"], play):
        return "ordinary"
    if mood >= .50 and mood > values["choose"] and values["listen"] > values["play"]:
        return "hurt"
    if max(values["plans"], values["solve"], values["habit"], values["issue"]) >= .50:
        return "ordinary"
    design = max(values[k] for k in ("choose", "layout", "sound", "taste"))
    if values["choose"] >= .38:
        design = max(design, values["photo"])
    if (design >= .47 and design > max(recall, values["habit"] + .04) and
            max(values["style"], values["layout"], values["sound"], values["choose"]) >= .40):
        return "choose"
    if (play >= .42 and play > max(design, mood, values["ordinary"], recall, values["sit"], values["photo"])
            and values["rest"] < .48):
        return "play"
    if best == "hurt" and values["hurt"] >= .42:
        return "hurt"
    return "ordinary"


AXIS = {"play": "wit", "hurt": "empathy"}


def relevant(axis, need):
    if axis in SELF:
        return need == "choose"
    return axis not in AXIS.values() or AXIS.get(need) == axis


def conflicts(axis, text, query, rules):
    """Only an applicable veto can remove a candidate, never its siblings."""
    kind = ("choice" if axis in SELF else "wit" if axis == "light" else
            "empathy" if axis == "listen" else axis)
    for rule in rules:
        topic = rule["topic"]
        if topic and topic not in query and topic not in text:
            continue
        if rule["axis"] in ("topic", kind) or rule["axis"] == "wit" and kind == "code":
            return True
    return False


def combine(need, social, affect, choices, query):
    """One priority decision. A distance cue cannot reopen a closed topic."""
    limits = list(social["boundaries"])
    quiet = need in ("hurt", "subdued")
    restrained = quiet or social["humor"] < 0
    scoped = social.get("rules", {})
    rules = [scoped[key] for key in limits if key in scoped]
    result = {}
    if limits:
        result["boundary"] = "；".join(limits[:8])
    if need == "lookup":
        return result
    if need in QUIET:
        result["rhythm"] = "安静留白" if need == "rest" else "安静陪伴"
        return result
    if quiet:
        result["rhythm"] = "放慢，先陪对方消化感受"
    elif affect:
        result["rhythm"] = affect[0]
    if social["days"] >= 3:
        result["distance"] = f'相识互动{social["days"]}天，自然放松'
    if social["humor"] < 0 and not quiet:
        result["rhythm"] = "收住玩笑"
    ranked = []
    for axis, text, exact, score in choices:
        if conflicts(axis, text, query, rules):
            continue
        if axis in ("core_trait", "values", "self_definition", "boundaries"):
            if not quiet:
                result.setdefault("principle", text)
            continue
        if (quiet and axis not in ("empathy", "listen") or restrained and axis in ("wit", "light", "code")
                or not relevant(axis, need)):
            continue
        if axis == "code" and need != "play" and not exact:
            continue
        specific = axis in SELF or axis in ("wit", "empathy")
        ranked.append((int(specific), int(exact), score, axis, text))
    if ranked:
        _, _, _, axis, text = max(ranked)
        if axis in SELF:
            result.pop("distance", None)
            if not restrained:
                result.pop("rhythm", None)
            result["choice"] = text
        else:
            result["approach"] = text
    return result

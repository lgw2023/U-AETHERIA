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
    if max(values["past"], values["solve"]) >= max(.51, values["rest"]):
        return "ordinary"
    best = max(BASE, key=values.get)
    if best == "rest":
        # Ambiguous proximity to ordinary chat or distress must not
        # erase a factual lookup. Short pauses need a clear margin.
        margin = values["rest"] - max(values[k] for k in BASE if k != "rest")
        if margin >= .06 and values["rest"] >= .39:
            return "rest"
        return "ordinary"
    threshold = .35 if best == "choose" else .42
    return best if values[best] >= threshold else "ordinary"


def combine(need, social, affect, choices, query):
    """One priority decision. A distance cue cannot reopen a closed topic."""
    limits = list(social["boundaries"])
    quiet = need == "hurt"
    restrained = limits or quiet or social["humor"] < 0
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
        result["distance"] = f'相识互动{social["days"]}天，松弛些，有不同看法也可以温和直说'
    if limits:
        return result
    if social["humor"] < 0 and not quiet:
        result["rhythm"] = "收住玩笑"
    ranked = []
    for axis, text, exact, score in choices:
        if axis in ("core_trait", "values", "self_definition", "boundaries"):
            if not quiet:
                result.setdefault("principle", text)
            continue
        if (quiet and axis not in ("empathy", "listen") or restrained and axis in ("wit", "light", "code")
                or axis == "wit" and need != "play"):
            continue
        if axis == "code" and need != "play" and not exact:
            continue
        if axis in SELF and not (exact or need in ("ordinary", "choose") or score >= .55):
            continue
        ranked.append((int(axis in SELF and need == "choose"), int(exact), score, axis, text))
    if ranked:
        _, _, _, axis, text = max(ranked)
        if axis in SELF:
            if "distance" in result:
                result["distance"] = "熟人间坦诚聊自己的品味，不必为客气改口"
            if not restrained:
                result.pop("rhythm", None)
            result["choice"] = text
        else:
            result["approach"] = text
    elif not restrained and need == "play" and social["humor"] > 0:
        result["approach"] = "接得住就顺势打趣，留给对方收尾"
    return result

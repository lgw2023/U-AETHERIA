"""Resolve competing speech choices locally, without changing factual recall."""
from .organic import SELF

# Semantic domains in the existing local encoder. No text-pattern dispatch.
DOMAINS = {"rest": "暂停聊天，安静休息，疲惫想缓一缓", "hurt": "伤心受挫，失落倾诉，想被理解",
           "play": "幽默游戏，轻松玩笑，一起逗趣", "choose": "个人审美，两个方案中更喜欢哪个，选择风格的理由",
           "ordinary": "日常闲聊，具体事实与日程询问"}


def intent(decision, scores, query):
    if getattr(decision, "action", "none") != "none":
        return "rest"
    if (getattr(decision, "lookup", "none") != "none" or getattr(decision, "recall", ())
            or getattr(decision, "recall_topic", None)):
        return "lookup"
    if not query:
        return "rest"
    values = {k: (scores or {}).get(("need", k), 0.) for k in DOMAINS}
    best = max(values, key=values.get)
    if best == "rest":
        # Ambiguous proximity to ordinary chat or distress must not
        # erase a factual lookup. Short pauses need a clear margin.
        margin = values["rest"] - max(v for k, v in values.items() if k != "rest")
        if margin >= .06 and values["rest"] >= .39:
            return "rest"
        return "ordinary"
    threshold = .35 if best == "choose" else .42
    return best if values[best] >= threshold else "ordinary"


def combine(need, social, affect, choices, query):
    """One priority decision. A distance cue cannot reopen a closed topic."""
    limits = list(social["boundaries"])
    quiet = need in ("rest", "hurt")
    restrained = limits or quiet or social["humor"] < 0
    result = {}
    if limits:
        result["boundary"] = "；".join(limits[:8])
    if need == "lookup":
        return result
    if quiet:
        result["rhythm"] = "安静留白" if need == "rest" else "放慢，先陪对方消化感受"
    elif affect:
        result["rhythm"] = affect[0]
    if social["days"] >= 3:
        result["distance"] = f'相识互动{social["days"]}天，熟悉但尊重分寸'
    if need == "rest" or limits:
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
        ranked.append((int(exact), int(axis in SELF and need == "choose"), score, axis, text))
    if ranked:
        _, _, _, axis, text = max(ranked)
        result["choice" if axis in SELF else "approach"] = text
    elif not restrained and need == "play" and social["humor"] > 0:
        result["approach"] = "接得住就顺势打趣，留给对方收尾"
    return result

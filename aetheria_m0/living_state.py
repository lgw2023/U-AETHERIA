"""Resolve competing speech choices locally, without changing factual recall."""
from .organic import SELF
from .evolution_contract import ACTIVITIES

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


# Static prototypes share the warm query vector and the existing scene budget.
SENSORY = {
    "visual": "视觉，画面构图与色彩，照片、插画、海报、排版、空间布局",
    "audio": "听觉，听音乐、声音与音色，现场录音、配乐和背景音效",
    "touch": "触觉，手指抚摸材质的手感，手工纸张、布料和纹理",
    "smell": "嗅觉，闻到的味道，香水、香气、气味",
    "flavor": "味觉，食物和饮料的口味，酸甜苦辣",
    "motion": "身体动作、运动、舞蹈、节奏与平衡",
    "concept": "抽象观念、价值与判断标准",
}
DOMAINS.update(media_task="把照片或录音文件发给别人，转存下载，调整音量",
               media_info="录音棚的地址和营业时间，音乐著作或照片的来源",
               media_chat="最近听了录音，拍了照片，随口分享日常经历")
DOMAINS.update(("sense/" + key, text) for key, text in SENSORY.items())
DOMAINS.update(("activity/" + key, text) for key, text in ACTIVITIES.items())


def affinity(samples, scores, scene):
    """Require domain evidence even after the best matching sibling disappears."""
    def score(key):
        return (scores or {}).get(("need", key), 0.)
    senses = {s["sense"] for s in samples if s.get("sense") in SENSORY}
    if not senses:
        return scene  # Legacy entries have no classified observations.
    sensory = max(score("sense/" + k) for k in senses)
    strongest = max(score("sense/" + k) for k in SENSORY)
    activity = max(score("activity/" + s["activity"]) for s in samples)
    if max(sensory, activity) < .37 or sensory < strongest - .045:
        return None
    return .65 * sensory + .25 * activity + .10 * scene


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
    logistics = max(values[k] for k in ("media_task", "media_info", "media_chat"))
    if (design >= .47 and design > max(recall, values["habit"] + .04, logistics + .02) and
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
        ranked.sort(key=lambda item: item[:3], reverse=True)
        _, exact, score, axis, text = ranked[0]
        if (axis in SELF and len(ranked) > 1 and ranked[1][3] in SELF
                and exact == ranked[1][1] and score - ranked[1][2] < .015):
            return result
        if axis in SELF:
            result.pop("distance", None)
            if not restrained:
                result.pop("rhythm", None)
            result["choice"] = text
        else:
            result["approach"] = text
    return result

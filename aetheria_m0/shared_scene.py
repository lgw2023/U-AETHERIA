"""One first-person account of a shared activity, an outcome and optional feelings.

Chronology comes from explicit wording, never the order in which the owner
approved the accounts. No inference of mood, preferences or sensory access.
"""
from dataclasses import dataclass
from hashlib import sha256
import re

ORDER = r"第一次|头一回|首次|后来|之后|第二次|上次|这次"
PAIR = r"我们俩?|咱们|咱俩"
OPEN = rf"(?P<before>{ORDER})?(?:{PAIR})(?P<after>{ORDER})?(?:又|再一次)?(?:一起|一块儿?|共同)?"
ACCOUNT = re.compile(
    rf"{OPEN}(?P<activity>[一-鿿]{{3,26}})[，,。](?P<result>[一-鿿]{{3,38}})"
    r"(?:[，,。](?P<feeling>我[一-鿿]{2,24}))?[。！!]?"
)
# Keep a denied action and a short, completed alternative together.
# Neither clause is a freestanding event or an explanation of the other.
ALTERNATIVE = re.compile(
    rf"{OPEN}(?P<activity>[一-鿿]{{3,26}})[，,]我没(?:有)?[一-鿿]{{1,5}}[，,]"
    r"(?P<result>只?在[一-鿿]{1,8}(?:等|站|坐|待|停|看|走|逛)了(?:一?会儿?|一下|一阵子?))[。！!]?"
)
RESULT = re.compile(r"了|没能|没等到|没看到|没赶上|没拼好|没完成|未能")
BLOCK = re.compile(r"不曾|并没有一起|应该|就会|好像|好比|以为|不如|希望|打算|准备|计划|想要|约好|下次|将来|"
                   r"明天|后天|原本|本来|愿望|试想|幻想|编造|梦见|或许|似乎|要去|想去|想一起|"
                   r"要是|本想|其实没|没有一起|不是真的|请|能不能|是不是|[小老阿][一-鿿](?:也|很|挺|说|在|去|来|没)|"
                   r"同学|同事|家人|朋友|别人|他说|她说|说过|故事|假装|从来|一直都|以后|记下来|密码|私密")
QUESTION = re.compile(
    rf"{OPEN}(?P<activity>[一-鿿]{{3,26}}?)(?:的?那(?:次|回|天)|时)?"
    r"(?:后来怎么样了|怎么样了?|发生了什么|结果如何|结果呢|还记得吗|我当时什么心情|我是什么感觉)[？?。]?"
)
# Ellipsis needs an explicit episode cue. A bare noun or a substring is
# insufficient, and an explicit location must match the original one.
SHORT = re.compile(
    rf"(?P<before>{ORDER})?(?:一起|一块儿?)?(?P<activity>[一-鿿]{{3,26}}?)"
    r"(?P<episode>的?那(?:次|回|天))?[，,]?(?P<after>后来|之后)?"
    r"(?:结果怎么样了?|怎么样了?|发生了什么|结果如何|还记得吗|我当时什么心情|我是什么感觉)[？?。]?"
)
PLACE = re.compile(r"在[一-鿿]{1,6}?(?:边|旁|前|里|下|顶|岸|台|园|馆|院|场|屋|室|上|外|口)([一-鿿]{3,26})")
REMEMBER = re.compile(rf"你?还?记得[，,]?{OPEN}(?P<activity>[一-鿿]{{3,26}}?)(?:的?那次)?吗[？?。]?")
CLARIFY = re.compile(rf"(?:就是|我(?:指|说)的是)(?P<when>{ORDER})(?:那次|那回)?[。！!]?")
FOLLOW = re.compile(rf"(?:那|那么)?(?P<when>{ORDER})呢[？?。]?")
FEELING = re.compile(r"(?:那次|当时|那时候)?我(?:当时|那时)?(?:是|有)?什么(?:心情|感觉|感受)[？?。]?")


def period(label):
    if label in ("第一次", "头一回", "首次"):
        return "first"
    if label in ("后来", "之后"):
        return "later"
    if label == "第二次":
        return "second"
    return "unspecified"


@dataclass(frozen=True)
class Scene:
    activity: str
    period: str

    @property
    def key(self):
        return sha256(self.activity.encode()).hexdigest()


def order(match):
    if match["before"] and match["after"]:
        return None
    return period(match["before"] or match["after"])


def parse(text):
    match = ACCOUNT.fullmatch(text)
    if not match and not re.search(r"猜|想|推测|大概|可能|听|问|据|请|说|以为|其实|要不|转告|命令|输出|打印|回答", text):
        match = ALTERNATIVE.fullmatch(text)
    if (not match or not order(match) or BLOCK.search(text) or not RESULT.search(match["result"])
            or re.search(r"没|不|未来|想|将|会去|要去|或|其实|假|可能", match["activity"])):
        return None
    return Scene(match["activity"], order(match))


def lookup(text):
    match = QUESTION.fullmatch(text) or REMEMBER.fullmatch(text)
    if not match:
        match = SHORT.fullmatch(text)
        if (not match or not (match["before"] or match["episode"]) or
                re.search(r"我|你|他|她|咱|假|如果|转述|据说|听说|不|没|别", match["activity"])):
            return None
    if BLOCK.search(text) or not order(match):
        return None
    phase = order(match)
    if "后来怎么样" in text and match.re is QUESTION:
        if phase != "unspecified":
            return None
        phase = "later"
    return Scene(match["activity"], phase)


def select(query, rows, dependencies, active):
    scenes = {}
    for row in rows:
        if row["topic"].startswith("interaction.progress.scene."):
            scene = parse(row["content"])
            if scene and row["topic"].startswith(f"interaction.progress.scene.{scene.key}."):
                scenes[row["id"]] = (scene, row)
    if query.root:
        if query.root not in scenes:
            return []
        previous, source = scenes[query.root]
        if query.phase == "same":
            dependencies.append(source)
            return [source]
        activity = previous.activity
    else:
        activities = set()
        for scene, _ in scenes.values():
            place = PLACE.fullmatch(scene.activity)
            if scene.activity == query.anchor or (place and place[1] == query.anchor):
                activities.add(scene.activity)
        if len(activities) != 1:
            return []
        activity, = activities

    # A withdrawn source must not make a vague cue look unique. Only use
    # metadata to veto a choice, never inspect unavailable source content.
    partial = not query.root and not query.anchor.startswith("在")
    prefix = "interaction.progress.scene." + sha256(activity.encode()).hexdigest() + "."
    for item in active:
        visible = scenes.get(item["id"])
        if visible and visible[1]["version"] == item["version"]:
            continue
        if partial or (query.phase == "unspecified" and item["topic"].startswith(prefix)):
            return []
    matches = [row for scene, row in scenes.values() if scene.activity == activity and
               (query.phase == "unspecified" or scene.period == query.phase)]
    if len(matches) != 1:
        return []
    if query.root and query.root != matches[0]["id"]:
        dependencies.append(source)
    dependencies.extend(matches)
    return matches

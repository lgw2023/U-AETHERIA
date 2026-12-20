"""Local subject contrasts. These never create or resolve a person ID."""
from .local_disclosure import fit, margin
from .memory_relevance import CLAUSES

# Train on anonymized grammatical contexts. A veto applies even when only
# one of two namesakes has made it through human review.
_COLLISION = fit((
    "两个X我分不清", "我认不出是哪位", "我不知道是两人中的哪一个", "到底是哪个X",
    "X同名的有好几个", "我还认识另一个也叫X的", "不是同一个人", "X和X重名",
    "同名的X喜欢哪种", "叫X的人有两位", "两个人中的哪一个", "两人中哪位",
    "他们俩同名", "两位X喜欢什么", "我也不清楚指哪位", "这两个重名的人",
    "同名的人说的", "那两个都叫X", "有两个人叫这个名字", "不确定指的是谁",
), (
    "我和X分别喜欢哪一个", "我跟X谁讨厌", "X最喜欢的是哪一种", "X喜欢什么",
    "我和X是什么关系", "我跟X是两个人", "X是什么人", "她叫什么名字",
    "两个苹果给X", "我要送他们两个礼物", "X喝的是什么", "我不知道X喜欢什么茶",
    "X喜欢哪位作家", "我有一个朋友叫X", "记得X吗", "X我不认识吗",
))
_JOINT = fit((
    "我和X各自", "X和我分别", "我跟X相比", "X跟我谁", "我与X两人", "X与本人",
    "X和本人", "本人和X", "我比X", "X比我", "我俩谁更", "我跟X谁", "我和X谁",
), (
    "我朋友X", "X是我朋友", "我想知道X", "我同事X", "我的X", "我给X买", "我替X",
    "我认识的X", "你记得我提过的X么", "我的同学X", "帮我问X", "X是我的什么人",
))
_ROUTINE = fit((
    "我每次给X", "我总是替X", "我平常给X", "我平时给X", "我通常会帮X",
    "我固定什么时候给X", "我一般为X", "我习惯给X", "我每月都给X", "本人经常给X",
), (
    "我给X选什么", "我想给X挑", "我想知道X", "我认识的X", "我的X", "我家X",
    "我帮X问", "我替X买", "我为X挑", "给X", "我应该给X", "我X", "我打算给X",
))


def ambiguous(text, name, names=()):
    """Scope a contrast to its named clause or a single antecedent."""
    others = {n for n in names if n != name and n in text}
    current = False
    for part in CLAUSES.split(text):
        if not part:
            continue
        if any(n in part for n in others):
            current = False
            if part.count(name) < 2:
                continue
        if name in part:
            current = True
        if current and len(part) >= 3 and margin(_COLLISION, part.replace(name, "X")) > .65:
            return True
    return False


def shared_subject(part, names):
    for name in names:
        part = part.replace(name, "X")
    return margin(_JOINT, part) > .12


def personal_action(part, beneficiary):
    return margin(_ROUTINE, part[:beneficiary.start()] + "X") > .12

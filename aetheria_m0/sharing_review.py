"""Conservative local review for short personal updates, using only admitted text."""
from dataclasses import dataclass
import re


_FEELING = re.compile(
    r'舍不得|不舍|怀念|想念|留恋|惦记|在意|挂念|放不下|难过|伤感|失落|空落落|遗憾|后悔|'
    r'高兴|开心|激动|兴奋|满足|欣慰|踏实|轻松|释然|放心|松了?(?:一口|口)气|如释重负|'
    r'感慨|感动|紧张|担心|无奈|焦虑|不安|委屈|害怕|犹豫|鼓起勇气|下定决心|累|疲惫|心酸')
_PERSONAL = re.compile(
    r'这次|这回|上次|上回|那次|那回|当时|后来|又去|再去|路过|经过|第一次|终于|总算|'
    r'我(?:留|收|取|放|买|带|也|又|还|就|把|只|没|在|去|刚|今天|当时|有点|觉得|因为)|以前|当年|从前|旧[一-鿿]')
_SKIP = re.compile(
    r'[?？]|[吗呢][。！!]?\s*$|怎么办|怎么做|你觉得|你说说|帮我|给我|建议我|分析|写一|翻译|'
    r'换你|假如|假设|要是|如果|比如|请你|记得|还记|记住|忘掉|提醒|暂停|推荐|解释一下')
_PAST = re.compile(r'上(?:一)?[次回]|那时候|以前|原来|当初|从前|一直|第一次|之前')
_CAUSE = re.compile(r'因为|为了|之所以|难怪|才让你|是想|是要|是怕|图的|出于|好让|舍不得才|所以你')
# Concrete manner, perception, or an extra completed step. Match the
# asserted action locally, not an arbitrary noun elsewhere in the archive.
_DETAIL = re.compile(
    r'(?:推|拉|敲|拧|打开|关|跨|踏|迈|走|伸|摸|拿|掏|举|放|坐|拍|翻|收|拆|摆|搬|整理|收拾)'
    r'(?:开|上|下|住|起|进|出|过|回|好|完|到|着|了|一|门|手|脚|头|身)|'
    r'(?:看|瞥|望|瞧|打量|盯|听|闻|尝|感受|观察|注意)(?:见|到|过|了|着|清|遍|向|进|出|一)|'
    r'改(?:了|过)?主意|归了?位|老样子|一如既往|跟以前一样')
_SELF = re.compile(r'我(?:自己|也|倒|还|听|挺|有点|有些|很|好|真|觉得|喜欢|会|想|更|对|不)')
_NEG = re.compile(r'没(?:有)?|并非|不是|从未|不曾|不会|不太|不怎么|并不')
_UNRELIABLE = re.compile(r'[？?]|[吗呢]$|如果|假如|猜|可能|也许|没说|说不准|听说|据说|[他她它你]|说[过的：“]|[“”「」"]')
_SEPARATOR = re.compile(r'[，,。；;！!\n]')
_END = re.compile(r'[^。！？!?；;\n]+[。！？!?；;\n]*')
_OPEN = re.compile(r'(?:什么|怎么|怎样|哪|如何|有没有|有没|吗)[^，,。]{0,12}[？?]$')
_REPAIR = re.compile(r'说错|更正|其实是|记错|搞错|不对[，,。]')


def _parts(line):
    for clause in _SEPARATOR.split(line):
        if clause and not _UNRELIABLE.search(clause):
            yield clause.replace('我', '').strip()


def _supported(match, clause, evidence):
    word = match[0]
    negative = bool(_NEG.search(clause[:match.start()]))
    for source in evidence:
        if word in source:
            return negative == bool(_NEG.search(source[:source.index(word)]))
    return False


@dataclass(frozen=True)
class SharingReview:
    evidence: tuple[str, ...]

    def _unsafe(self, sentence):
        for part in re.split(r'[，,：:]|但是|不过', sentence):
            clause = part.strip()
            if not clause:
                continue
            # The companion may have her own reaction. First-person framing
            # does not excuse attributing a new fact to the owner.
            if _SELF.match(clause) and ('你' not in clause or clause.startswith(('我喜欢你说的', '我听你说'))):
                continue
            claim = clause.rstrip('。！？!?吧呀啊了呢').replace('你', '')
            if not claim:
                continue
            if _PAST.search(claim) or _CAUSE.search(claim):
                if not any(claim in source for source in self.evidence):
                    return True
            for m in _FEELING.finditer(claim):
                if not _supported(m, claim, self.evidence):
                    return True
            # Ask whether something happened, but not how an unreported
            # action felt. A question mark alone never certifies a premise.
            if _OPEN.search(clause) and re.search(r'有没有|吗[？?]$', clause) and not re.search(
                    r'还是|又|终于|肯定|一定|果然|是不是|的时候|之后|那一刻', clause):
                continue
            for m in _DETAIL.finditer(clause):
                if not _supported(m, clause, self.evidence):
                    return True
        return False

    def apply(self, draft):
        # Keep intact sentences, including genuine follow-up questions.
        # Never paraphrase the user's words into a new personal claim.
        sentences = _END.findall(draft)
        kept = [s for s in sentences if not self._unsafe(s)]
        if len(kept) == len(sentences):
            return draft
        return ''.join(kept).strip() or '嗯。'


def sharing_review(text, archive):
    if (not text or len(text) > 150 or _SKIP.search(text)
            or not (_PERSONAL.search(text) or _FEELING.search(text))
            or not re.search(r'了|过|着|刚|只|以前|当时|因为|这[次回]|有点|挺|很', text)):
        return None
    # Latest explicit correction supersedes earlier candidate support.
    lines = [text]
    lines.extend(entry['text'] for turn in reversed(archive.get('turns', ()))
                 for entry in turn['entries'] if entry['role'] == 'user')
    lines.extend(item['content'] for item in archive.get('memory', ()))
    evidence = []
    for line in lines:
        evidence.extend(reversed(list(_parts(line))))
        if _REPAIR.search(line):
            break
    return SharingReview(tuple(evidence))

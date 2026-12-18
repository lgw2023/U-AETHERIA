"""Project speech units against the current exchange, never the wire layout.

A delivery can depend on the *text* of an exchange without depending on the
truth of the interpretation that the speaker attaches to it. Only an act
with its own subject, complete predicate and independent source can survive
the loss of that interpretation. Never edit inside the predicate.
"""
from dataclasses import dataclass

from .expression import discourse
from .meaning import _FRAME, _TITLE, _remove_one, present_feeling
from .speech import _QUOTES, outside_quotes


@dataclass(frozen=True)
class Exchange:
    current: str
    previous: str

    def contains(self, words):
        """A whole quoted object or clause, never an arbitrary substring.

        Mention permits discussing the words; a speaker, the event or its
        truth would require separate evidence. Keep modal operators intact.
        """
        if not (2 <= len(words) <= 48 and self.current.count(words) == 1):
            return False
        if not outside_quotes(self.current) or outside_quotes(words) != words:
            return False
        if any(ord(c) < 32 or c in '{}[]`' for c in words):
            return False
        if any(m[m.lastindex] == words for m in _TITLE.finditer(self.current)):
            return True
        for sentence in discourse(self.current):
            body = sentence.rstrip('。！!')
            if words in (body, sentence):
                return True
        return False

    def mentions(self, words):
        # We can ground an act of reading a fragment, never reuse the
        # fragment as testimony. The visible reaction omits the fragment.
        if not (2 <= len(words) <= 48 and self.current.count(words) == 1
                and outside_quotes(words) == words and outside_quotes(self.current)):
            return False
        for sentence in discourse(self.current):
            if words not in sentence:
                continue
            prefix, _, suffix = sentence.partition(words)
            if _FRAME.search(prefix + suffix):
                return False
            if self.contains(words):
                return True
            # Excerpt boundaries can discard discourse time and aspect,
            # never a different speaker, negation, condition or modal.
            for clause in _clauses(sentence.rstrip('。！!')):
                start, found, end = clause.partition(words)
                if found and start in ('', '我', '我也', '终于', '今天', '今天我', '现在', '刚刚') and end in ('', '了'):
                    return True
        return False

    def echoes(self):
        """An overt reference across speakers. Not evidence of a real event."""
        return any(len(item := match[match.lastindex]) >= 2
                   and self.previous.count(item) == self.current.count(item) == 1
                   for match in _TITLE.finditer(self.current))


@dataclass(frozen=True)
class Unit:
    text: str
    requires: tuple[str, ...]
    object_text: str = ''
    residual: str = ''

    def supported(self, exchange, review):
        evidence = {'current'} if exchange.current else set()
        if 'echo' in self.requires and exchange.echoes():
            evidence.add('echo')
        if self.object_text and exchange.contains(self.object_text):
            evidence.add('literal')
        if self.object_text and 'stimulus' in self.requires and exchange.mentions(self.object_text):
            evidence.add('stimulus')
        if self.residual and review(self.residual):
            evidence.add('interpretation')
        return all(edge in evidence for edge in self.requires)


def choice_unit(text, previous):
    """A standalone ballot has a closed predicate and a visible option."""
    matches = list(_TITLE.finditer(text))
    if len(matches) != 1 or not text.startswith('我') or not text.endswith('。'):
        return None
    name, = matches
    if name.end() != len(text) - 1:
        return None
    verb = _remove_one(text[1:name.start()], ('更', '还是', '想', '会', '愿意'))
    if verb not in ('选', '投', '喜欢', '偏爱', '选择', '支持'):
        return None
    item = name[name.lastindex]
    if item.isalpha() and any(m[m.lastindex] == item for m in _TITLE.finditer(previous)):
        return text
    return None


# Derive a predicate after binding the subject and the optional semantic
# roles. None of the roles can license a free complement. In particular
# an affect on someone's behalf says nothing about that person's state.
_INNER = '震颤动紧沉松揪缩痛酸暖凉热软亮轻晃跳顿停空'


@dataclass(frozen=True)
class Experience:
    inner: bool
    beneficiary: str
    predicate: str

    @classmethod
    def resolve(cls, body):
        if not body.startswith('我'):
            return None
        rest = _remove_one(body[1:], ('现在', '此刻'))
        rest = _remove_one(rest, ('听着', '读着', '听了', '读了', '听完', '读完'))
        inner = rest.startswith('心里')
        rest = rest.removeprefix('心里')
        rest = _remove_one(rest, ('也', '还', '倒', '先'))
        rest = _remove_one(rest, ('稍微', '轻轻', '悄悄', '忽然', '一下子', '跟着'))
        degree = ('有些', '有点', '很', '挺', '真')
        rest = _remove_one(rest, degree)
        other = rest.startswith('替你')
        if other:
            rest = _remove_one(rest[2:], degree)
        return cls(inner, '你' if other else '', rest)

    def sensation(self, clause):
        # A graded inner state can have a bare sensation root. Require
        # the degree operator on that root, not on an omitted complement.
        return self.inner and (self.closed() or (
            not self.beneficiary and len(self.predicate) == 1 and self.predicate in _INNER
            and clause[:-1].endswith(('有点', '有些', '很', '挺', '真'))))

    def closed(self):
        state = self.predicate
        if not state or set(state).intersection('我你他她'):
            return False
        # Validate the remaining head with the original affect grammar.
        # Benefactives cannot introduce e.g. an act of making a decision.
        if self.beneficiary:
            if state in ('高兴', '开心', '难过', '难受', '心酸', '担心', '松了口气', '松了一口气'):
                return True
        elif present_feeling('我' + state + '。'):
            return True
        # Degree complements on a single sensation root and inchoatives
        # with an explicit internal locus. No external object or agent.
        if len(state) == 3 and state.endswith('得慌'):
            return state[0] in _INNER + '累疼急慌闷堵憋愁烦'
        if not self.inner or self.beneficiary:
            return False
        if len(state) == 2 and state.startswith('发'):
            return state[1] in _INNER + '闷疼慌'
        root = state[1:] if len(state) == 2 and state.startswith('一') else state.removesuffix('了一下')
        return len(root) == 1 and root != state and root in _INNER


def _experience(text):
    if present_feeling(text):
        return True
    if not text.endswith(('。', '！', '!')):
        return False
    state = Experience.resolve(text[:-1])
    return state is not None and state.closed()


def _mention(body):
    """Resolve the object slot before inspecting verbs inside the quotation."""
    matches = list(_TITLE.finditer(body))
    if len(matches) != 1:
        return None
    title, = matches
    left, right = body[:title.start()], body[title.end():]
    target = title[title.lastindex]
    # A stimulus inside the clause is still an argument of a
    # present experience. Check the quote separately and leave the
    # original sentence intact. No third-party source or observation.
    if left.startswith('我') and right:
        source = _remove_one(left[1:], ('读到', '听到', '听', '读'))
        if source != left[1:] and source in ('', '你说', '你写', '你讲'):
            if _experience('我' + right + '。'):
                return target
    if left.startswith('我') and right in ('', '这句', '这句话', '这几个字'):
        predicate = _remove_one(left[1:], ('此刻', '现在', '倒是', '还是', '也'))
        predicate = _remove_one(predicate, ('最', '更', '有点', '挺', '很', '特别'))
        if predicate.removesuffix('的是') in ('在意', '喜欢', '看重', '好奇', '惦记', '心疼', '偏爱'):
            return target
    # A quoted topic and an explicitly subjective response.
    if left in ('', '读到', '我读到') and right.startswith('，') and _experience(right[1:] + '。'):
        return target
    return None


def _clauses(text):
    """Separate outer adjuncts only. A boundary inside a title, reported
    speech or a direct quotation belongs to the embedded speaker.
    """
    stack = []
    start = 0
    for i, ch in enumerate(text):
        if stack and ch == stack[-1]:
            stack.pop()
        elif ch in _QUOTES:
            stack.append(_QUOTES[ch])
        elif not stack and (ch in '，,' or text.startswith('——', i)):
            yield text[start:i]
            start = i + (1 if ch in '，,' else 2)
    yield text[start:]


def reading_object(lead):
    return _remove_one(lead, ('听到', '读到', '看到', '听', '读'))


def _dependency(lead, effect):
    """What needs to be true before this predicate belongs to the reply?"""
    if not lead:
        return Unit(effect, ('current',))
    verb = reading_object(lead)
    if verb != lead:
        complement = _remove_one(verb, ('你说', '你讲', '你写'))
        obj = _remove_one(complement, ('起', '到', '了'))
        if complement != verb and obj in ('这个', '这些', '这件事', '这句话', '这几句'):
            return Unit(effect, ('current',))
        # A suppressed citation is insufficient to restart after a gap.
        # It proves the response is to the user's words, not that anyone
        # else said those words or that the proposition is true.
        quote = _TITLE.fullmatch(obj)
        if quote:
            return Unit(effect, ('current', 'stimulus'), quote[quote.lastindex])
        return None
    # A cross-turn reference needs a demonstrative text subject. A
    # person as the subject would introduce another speaker.
    topic = _remove_one(lead, ('原来', '看来', '其实'))
    if (effect.startswith(('我读着', '我听着')) and topic.isalpha()
            and topic.startswith(('这', '那')) and any(word in topic for word in ('句', '字', '词', '话'))
            and not set(topic).intersection('他她我没不')):
        return Unit(effect, ('current', 'echo'))
    return None


def reaction_unit(voice):
    """Find a closed experience anywhere in an outer clause chain.

    The only acceptable parent is the current exchange or a textual
    adjunct it supports. A list of unattached claims cannot become a
    premise. Conditions and rescissions still bind across all fields.
    """
    if not voice.endswith(('。', '！', '!')):
        return None
    target = _mention(voice[:-1])
    if target:
        return Unit(voice, ('current', 'literal'), target)
    parts = list(_clauses(voice[:-1]))
    if not all(parts):
        return None
    for i, part in enumerate(parts):
        if not _experience(part + voice[-1]):
            continue
        if i + 1 < len(parts) and '好奇' in part:
            return None  # a missing complement changes the question
        if i > 1 or any(rest.startswith(('不', '没', '但', '却', '可', '而', '要', '只是'))
                        for rest in parts[i+1:]):
            return None
        return _dependency(parts[0] if i else '', part + voice[-1])
    return None


def _interpretation(text):
    """A *mention* is one argument of an interpretation.

    Keep the exact quote in the output. Submit the enclosing proposition
    alone to ordinary review with the argument reduced to its type. Only a
    single figurative complement can take that slot; a witness claim or an
    assertion of what the user meant needs a different kind of evidence.
    """
    title = _TITLE.match(text)
    if not title or not text.endswith(('。', '！', '!')):
        return None
    head, boundary, predicate = text[title.end():-1].partition('，')
    reading = _remove_one(head, ('这句话', '这段话', '这句', '这话'))
    if not boundary or reading not in ('读着', '听着', '读起来', '听起来'):
        return None
    comparison = _remove_one(predicate, ('倒像', '有点像', '就像', '像', '仿佛'))
    if (predicate == comparison or not comparison.isalpha() or len(comparison) > 48
            or set(comparison).intersection('他她我说问')
            or any(v in comparison for v in ('亲眼', '肯定', '已经', '一定', '其实', '确实'))):
        return None
    return Unit(text, ('literal', 'interpretation'), title[title.lastindex],
                '这段话' + reading + boundary + predicate + text[-1])


def independent_units(voice, tail, exchange, review):
    """Prove each candidate against the same immutable exchange.

    A field boundary by itself proves nothing. After a gap the only
    permissible new root is a reference to the actual incoming words.
    A verified sentence cannot authorize an adjacent unsupported claim.
    """
    result = []
    gap = False
    for field in (voice, tail):
        lines = list(discourse(field))
        if ''.join(lines) != field:
            return (), True
        for line in lines:
            unit = reaction_unit(line) or _interpretation(line)
            if not unit:
                gap = True
                continue
            if not unit.supported(exchange, review):
                return (), 'literal' in unit.requires
            if not gap or 'literal' in unit.requires:
                result.append(unit)
            gap |= unit.text != line
    return tuple(result), False

"""Project speech units against the current exchange, never the wire layout.

A delivery can depend on the *text* of an exchange without depending on the
truth of the interpretation that the speaker attaches to it. Only an act
with its own subject, complete predicate and independent source can survive
the loss of that interpretation. Never edit inside the predicate.
"""
from dataclasses import dataclass

from .expression import discourse
from .meaning import _TITLE, _remove_one, present_feeling
from .speech import outside_quotes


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
            if words == body:
                return True
            if words in body.split('，') and words.isalpha() and body.startswith(words):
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

    def supported(self, exchange):
        evidence = {'current'} if exchange.current else set()
        if 'echo' in self.requires and exchange.echoes():
            evidence.add('echo')
        if self.object_text and exchange.contains(self.object_text):
            evidence.add('literal')
        return all(edge in evidence for edge in self.requires)


def _experience(text):
    if present_feeling(text):
        return True
    # Inner change, not transitive perception. Require the mental locus,
    # a single intransitive event and no free complement or other actor.
    if not text.startswith('我') or not text.endswith(('。', '！', '!')):
        return False
    body = _remove_one(text[1:-1], ('现在', '此刻'))
    body = _remove_one(body, ('听着', '读着', '听了', '读了'))
    if not body.startswith('心里'):
        return False
    state = _remove_one(body[2:], ('也', '还', '倒'))
    state = _remove_one(state, ('稍微', '轻轻', '悄悄', '忽然', '一下子', '跟着'))
    root = state[1:] if len(state) == 2 and state.startswith('一') else state.removesuffix('了一下')
    return len(root) == 1 and root != state and root in '震颤动紧沉松揪缩痛酸暖凉热软亮轻晃跳顿停空'


def _mention(body):
    """Resolve the object slot before inspecting verbs inside the quotation."""
    matches = list(_TITLE.finditer(body))
    if len(matches) != 1:
        return None
    title, = matches
    left, right = body[:title.start()], body[title.end():]
    target = title[title.lastindex]
    if left.startswith('我') and right in ('', '这句', '这句话', '这几个字'):
        predicate = _remove_one(left[1:], ('此刻', '现在', '倒是', '还是', '也'))
        predicate = _remove_one(predicate, ('最', '更', '有点', '挺', '很', '特别'))
        if predicate.removesuffix('的是') in ('在意', '喜欢', '看重', '好奇', '惦记', '心疼', '偏爱'):
            return target
    # A quoted topic and an explicitly subjective response.
    if not left and right.startswith('，') and _experience(right[1:] + '。'):
        return target
    return None


def reaction_unit(voice):
    """Keep offsets intact, dropping at most one non-governing adjunct."""
    if not voice.endswith(('。', '！', '!')) or list(discourse(voice)) != [voice]:
        return None
    target = _mention(voice[:-1])
    if target:
        return Unit(voice, ('current', 'literal'), target)
    parts = voice[:-1].split('，')
    if len(parts) > 3 or not all(parts):
        return None
    for i, part in enumerate(parts):
        if not _experience(part + voice[-1]):
            continue
        edges = ['current']
        if i:
            # A free interpretation is not evidence. An explicit response
            # to *reading* can bind directly to the words echoed by the user.
            if (i != 1 or not part.startswith(('我读着', '我听着'))
                    or not parts[0].isalpha()):
                continue
            edges.append('echo')
        if i + 1 != len(parts):
            continue
        return Unit(part + voice[-1], tuple(edges))
    return None

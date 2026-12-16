"""Derive support from admitted text. No worker label can mint evidence."""
from dataclasses import dataclass
from difflib import SequenceMatcher

from .expression import LOCATION_ENDINGS, discourse, resolve_determiner
from .meaning import _TITLE
from .response_units import _clauses, Exchange, Experience
from .speech import outside_quotes


@dataclass(frozen=True)
class Link:
    source: str
    position: int
    words: str
    role: str


@dataclass(frozen=True)
class Evidence:
    current: str
    reply: str

    def premise(self, clause):
        """Shift one speaker only. Match the whole proposition including
        its tense, negation, and any modal or reported argument.
        """
        if not clause.startswith('你') or set(clause[1:]).intersection('我你他她'):
            return None
        words = '我' + clause[1:]
        if self.current.count(words) != 1:
            return None
        for sentence in discourse(self.current):
            if sentence.rstrip('。！!') == words and outside_quotes(words) == words:
                return Link('current', self.current.index(words), words, 'user')
        return None

    def assessment(self, line):
        if not line.endswith(('。', '！', '!')):
            return None
        *premises, reaction = _clauses(line[:-1])
        experience = Experience.resolve(reaction)
        if not premises or not experience or not experience.closed():
            return None
        if not all(p.startswith('你') for p in premises):
            return None
        return tuple(self.premise(p) for p in premises)

    def mention(self, words):
        """A name can be discussed, but never imply who asserted a fact."""
        for role, source in (('current', self.current), ('assistant', self.reply)):
            named = [m for m in _TITLE.finditer(source) if m[m.lastindex] == words]
            if len(named) == 1 and outside_quotes(source):
                return Link(role, named[0].start()+1, words, 'mention')
            if source.count(words) == 1 and Exchange(source, '').contains(words):
                return Link(role, source.index(words), words, 'mention')
        return None

    def attention(self, topic, unsafe):
        """Locate anchors for an attitude, never for a factual assertion.

        Only unambiguous runs in the same sentence, in the same order.
        Check uniqueness in both views, so repeated names cannot change
        referents. Reject a qualification anywhere in the governing
        sentence, not just inside the matched words.
        """
        if (not topic.isalpha() or unsafe(topic) or set(topic).intersection('我你他她')
                or len(topic) > 64):
            return ()
        candidates = []
        for sentence in discourse(self.current):
            if (unsafe(sentence) or outside_quotes(sentence) != sentence
                    or set(sentence).intersection('你他她')):
                continue
            matches = SequenceMatcher(None, topic, sentence, autojunk=False)
            blocks = [m for m in matches.get_matching_blocks() if m.size >= 2]
            if len(blocks) < 2:
                continue
            links = []
            for m in blocks:
                words = topic[m.a:m.a+m.size]
                if self.current.count(words) != 1 or topic.count(words) != 1:
                    break
                links.append(Link('current', self.current.index(words), words, 'topic'))
            else:
                # Evidence of attention requires the object head and
                # coverage of every content span, not just overall overlap.
                if blocks[-1].a + blocks[-1].size != len(topic):
                    continue
                ends = [0] + [m.a+m.size for m in blocks]
                # Every unmatched slot needs an independent analysis.
                # Reuse the same deixis and location roles as creation.
                if not all(self._binding(topic[start:m.a], sentence, m.b,
                                         sentence[m.b:m.b+m.size], start)
                           for start, m in zip(ends, blocks)):
                    continue
                candidates.append(tuple(links))
        return candidates[0] if len(candidates) == 1 else ()

    def objects(self, line, quoted):
        """Resolve sibling objects independently. Test the predicate with
        each sibling in isolation, preserving its original speaker.
        """
        spans = tuple(quoted.finditer(line))
        if len(spans) < 2 or spans[0].start() == 0:
            return None
        left, right = line[:spans[0].start()], line[spans[-1].end():]
        return tuple((self.mention(m[m.lastindex]), left + m[0] + right)
                     for m in spans)

    @staticmethod
    def _binding(gap, source, pos, words, start):
        if not gap:
            return True
        if not start:
            return gap == '在' and source[pos+len(words):].startswith(LOCATION_ENDINGS)
        if gap in LOCATION_ENDINGS:
            return gap in source[:pos]
        obj = source[pos-1:pos+len(words)]
        return (gap.startswith('的') and '的' in source[:pos]
                and resolve_determiner(obj, gap[1:] + words) == obj)

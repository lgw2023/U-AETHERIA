"""Derive support from admitted text. No worker label can mint evidence."""
from dataclasses import dataclass

from .expression import discourse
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
            if source.count(words) == 1 and Exchange(source, '').contains(words):
                return Link(role, source.index(words), words, 'mention')
        return None

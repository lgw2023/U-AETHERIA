"""An untrusted, non-spoken source pointer for an authored speech act.

Proof by substitution: an exact, complete incoming sentence can fill one
quoted argument. The remaining utterance has to stand on its own, even
with every previous source and the text of that argument taken away.
Never substitute in delivered speech or use the pointer as testimony.
"""
from dataclasses import dataclass
from itertools import accumulate

from .expression import discourse
from .response_units import Exchange, _clauses
from .speech import outside_quotes


@dataclass(frozen=True)
class Basis:
    source: str
    voice: str
    continuation: str

    @classmethod
    def bind(cls, current, source, voice, continuation):
        if not source or not current or len(current) > 150 or current.count(source) != 1:
            return None
        # Match a contiguous group of whole sentences. Never cut
        # through a negation, quote or clause to create evidence.
        parts = tuple(discourse(current))
        edges = set(accumulate(map(len, parts), initial=0))
        start = current.index(source)
        if (not outside_quotes(current) or ''.join(parts) != current
                or start not in edges or start + len(source) not in edges):
            return None
        if not voice or len(voice + continuation) > 300:
            return None
        for part in (voice, continuation):
            if part and (not outside_quotes(part) or not part.endswith(('。', '！', '!', '？', '?'))
                         or set(part).intersection('{}[]`') or not part.isprintable()):
                return None
        return cls(source, voice, continuation)

    @property
    def speech(self):
        return self.voice + self.continuation

    def locate(self, core):
        # A proposed independent act is a *pointer* to a spoken span,
        # not a separate (easier) answer to substitute on failure.
        parts = tuple(discourse(self.speech))
        if (not core or self.speech.count(core) != 1 or core not in parts
                or ''.join(parts) != self.speech):
            return None
        return self.speech.partition(core)

    def projections(self, line, quoted):
        """Whole act first. An outer dash may introduce a new clause.
        Do not cut inside an argument, or a question and its object.
        """
        if line.endswith(('；', ';')):
            line = line[:-1] + '。'
        yield line, self.frame(line, quoted), ''
        if not line.endswith(('。', '！', '!')):
            return
        for end in range(len(line) - 2, 0, -1):
            if not line.startswith('——', end):
                continue
            first, rest = line[:end], line[end+2:]
            if not outside_quotes(first) or not outside_quotes(rest):
                continue
            short = first + '。'
            frame = self.frame(short, quoted)
            if frame and '我' in frame and set(rest).intersection('你他她'):
                yield short, frame, rest

    def frame(self, line, quoted):
        """Mask exactly one cited topic, never a different person's speech.

        Keep the whole predicate (including any punctuation, person or
        modality) visible to ordinary review. A bare echo has no predicate.
        """
        matches = list(quoted.finditer(line))
        if len(matches) != 1:
            return None
        citation, = matches
        literal = citation[citation.lastindex]
        parts = (self.source, *discourse(self.source))
        if not any(literal in (part, part.rstrip('。！!')) for part in parts):
            if not (Exchange(self.source, '').mentions(literal)
                    and any(literal in _clauses(part.rstrip('。！!')) for part in parts)):
                return None
        before, after = line[:citation.start()], line[citation.end():]
        if outside_quotes(line) != before + '…' + after:
            return None
        if not before:
            # Topical argument. A separator is outside the predicate.
            return after.lstrip('，,— ')
        return before + '…' + after

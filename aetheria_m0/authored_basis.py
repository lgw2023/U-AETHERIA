"""An untrusted, non-spoken source pointer for an authored speech act.

Proof by substitution: an exact, complete incoming sentence can fill one
quoted argument. The remaining utterance has to stand on its own, even
with every previous source and the text of that argument taken away.
Never substitute in delivered speech or use the pointer as testimony.
"""
from dataclasses import dataclass
from itertools import accumulate

from .expression import discourse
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
        if not any(literal in (part, part.rstrip('。！!')) for part in discourse(self.source)):
            return None
        before, after = line[:citation.start()], line[citation.end():]
        if outside_quotes(line) != before + '…' + after:
            return None
        if not before:
            # Topical argument. A separator is outside the predicate.
            return after.lstrip('，,— ')
        return before + '…' + after

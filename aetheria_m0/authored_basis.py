"""An untrusted, non-spoken source pointer for an authored speech act.

Proof by substitution: an exact, complete incoming sentence can fill one
quoted argument. The remaining utterance has to stand on its own, even
with every previous source and the text of that argument taken away.
Never substitute in delivered speech or use the pointer as testimony.
"""
from dataclasses import dataclass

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
        if not outside_quotes(current) or source not in tuple(discourse(current)):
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
        if literal != self.source and literal != self.source.rstrip('。！!'):
            return None
        before, after = line[:citation.start()], line[citation.end():]
        if outside_quotes(line) != before + '…' + after:
            return None
        if not before:
            # Topical argument. A separator is outside the predicate.
            return after.lstrip('，,— ')
        return before + '…' + after

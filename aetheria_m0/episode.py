"""Request-local role bindings. Do not infer events from a worker's annotations.

An occurrence is a reading of a *whole* source with a location, not a bag
of words. Unknown complements stay attached to the argument in their original
order. A subject, result, time or argument cannot be imported from a sibling.
"""
from dataclasses import dataclass

from . import progress_event as event
from .lexical import words
from .meaning import _FRAME, _OBSERVATION
from .speech import outside_quotes
from .response_units import _clauses, reading_object


def references(line):
    from .expression import discourse
    for sentence in discourse(outside_quotes(line)):
        for clause in _clauses(sentence.rstrip('。！？!?；;')):
            if set(clause).intersection('他她'):
                for token, _ in words(clause):
                    if token in ('他', '她'):
                        yield token


def _predicate(tokens):
    """Keep a resultative cluster intact across object movement.

    Only use this as an equality key. Do not infer a result from the first
    verb, or treat the complement as a new event with an elided actor.
    """
    end = len(tokens)
    while end and tokens[end-1][1] == b'Verb':
        end -= 1
    return ''.join(word for word, _ in tokens[end:]), tokens[:end]


@dataclass(frozen=True)
class Occurrence:
    actor: str
    when: str
    action: str
    patient: str
    quantities: tuple[str, ...]

    @classmethod
    def completed(cls, text):
        # Two projections of a transitive result. Only move the patient
        # as a whole; in particular never move a dative into subject position.
        if not text.startswith('我') or not text.isalpha() or len(text) > 120:
            return
        when = next((d for d in event.DAYS if text[1:].startswith(d)), '')
        predicate = text[1+len(when):]
        if (event.UNCERTAIN.search(predicate) or event.INTENT.search(predicate)
                or event.CHANGE.search(predicate) or event.THIRD.search(predicate)
                or _FRAME.search(predicate) or set(predicate).intersection('你我他她')):
            return
        if predicate.startswith('把'):
            if not predicate.endswith('了'):
                return
            parts = words(text)
            if len(parts) < 5 or parts[-2][1] != b'Verb' or parts[-1][0] != '了':
                return
            action, subject = _predicate(parts[:-1])
            patient = predicate[1:-len(action)-1]
            # The end of the noun phrase must be identifiable. Do not
            # attach a serial verb, degree or scope operator to the patient.
            if not subject or subject[-1][1] != b'Noun':
                return
        else:
            action, aspect, patient = predicate.partition('了')
            if not aspect or '了' in patient:
                return
            tokens = words(text)
            boundary = next((i for i, (word, _) in enumerate(tokens) if word == aspect), None)
            if boundary is None or _predicate(tokens[:boundary])[0] != action:
                return
        if len(action) < 2 or not patient:
            return
        return cls('user', when, action, patient,
                   tuple(m[0] for m in event.COUNT.finditer(patient)))

    def entails(self, other):
        return (other.actor == self.actor and other.action == self.action
                and (not other.when or other.when == self.when)
                and other.patient == self.patient and other.quantities == self.quantities)


@dataclass(frozen=True)
class Roles:
    """Only evidence from the admitted speaker can license a new referent."""
    occurrences: tuple
    participants: frozenset
    current: str
    corrected: bool

    @classmethod
    def derive(cls, sources):
        facts = []
        participants = set()
        for source in sources:
            if source.origin != 'current':
                continue
            participants.update(references(source.text))
            if source.limits:
                continue
            for statement in sorted(source.readings):
                occurrence = Occurrence.completed(statement)
                if occurrence:
                    facts.append((source, occurrence))
                    break
        return cls(tuple(facts), frozenset(participants),
                   ''.join(s.text for s in sources if s.origin == 'current'),
                   any('更正' in s.limits for s in sources if s.origin == 'current'))

    def match(self, shifted):
        if self.corrected or not self.occurrences:
            return
        target = Occurrence.completed(shifted)
        if not target:
            return
        matches = [link for link, fact in self.occurrences if fact.entails(target)]
        if len(matches) == 1 and self.current.count(target.action) == 1:
            return matches[0]

    def stimulus(self, clause):
        """Resolve a dropped patient only inside an affect's stimulus.
        An ambiguous event cannot license the same apparent result.
        """
        if self.corrected or not self.occurrences:
            return
        frame, actor, event_text = clause.partition('你')
        if not actor or not frame or not event_text.endswith('了'):
            return
        # A perception of text is available here; physical observation is not.
        # Reuse the same listening operators as the experience parser.
        if not frame.removeprefix('我') or reading_object(frame.removeprefix('我')):
            return
        head = _OBSERVATION.match(event_text)
        if head and (head[0], b'Adverb') in words(clause):
            event_text = event_text[head.end():]
        matches = [link for link, fact in self.occurrences
                   if event_text == fact.action + '了']
        if len(matches) == 1 and self.current.count(event_text[:-1]) == 1:
            return matches[0]

    def unbound(self, line):
        return set(references(line)) - self.participants


@dataclass(frozen=True)
class Transfer:
    """A completed handoff with an explicit goal.

    A pre-verbal dative is ambiguous (beneficiary vs goal). Project
    toward that reading only. Never reverse it to infer the recipient.
    """
    actor: str
    when: str
    action: str
    patient: str
    recipient: str

    @classmethod
    def derive(cls, text):
        if '把' not in text or '给了' not in text or not text.isalpha():
            return
        head, _, rest = text.partition('把')
        when = next((day for day in event.DAYS if day in head), '')
        actor = head.replace(when, '') if when else head
        if actor not in ('我', '他', '她'):
            return
        if head not in (actor + when, when + actor):
            return
        left, _, recipient = rest.partition('给了')
        if not left or not recipient or event.UNCERTAIN.search(rest) or '了' in left:
            return
        tokens = words(text)
        if not tokens or tokens[-1] != (recipient, b'Noun'):
            return
        # Require a unique full parse, with no space for a second
        # predicate, a scope modifier, or an extra argument.
        middle = tokens[2 + bool(when):-3]
        if len(middle) < 3 or middle[-1][1] != b'Verb' or middle[-2][1] != b'Noun':
            return
        action = middle[-1][0]
        quantity = ''.join(w for w,_ in middle[:-2])
        patient = quantity + middle[-2][0]
        if (not quantity or not quantity[:-1].isnumeric() or patient + action != left
                or not quantity[-1].isalpha() or text.count(action) != 1):
            return
        return cls(actor, when, action, patient, recipient)

    def fronted(self):
        return self.actor + self.when + '给' + self.recipient + self.action + '了' + self.patient

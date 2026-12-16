"""Local scope of a measured action in an already admitted utterance.

These are constraints, not new recall sources. Keep the entire original
argument string for comparisons. Token positions only help focus attention.
"""
from dataclasses import dataclass

from .expression import discourse
from .lexical import words
from .progress_event import COUNT, DAYS
from .response_units import _clauses, Experience
from .speech import outside_quotes
from .utterance import Projection


def admitted(text, archive):
    yield 'current', -1, text
    turns = archive.get('turns', ())
    for i in reversed(range(max(0, len(turns)-4), len(turns))):
        for row in turns[i]['entries']:
            if row['role'] == 'user':
                yield 'user', i, row['text']
    for i, row in enumerate(archive.get('memory', ())):
        yield 'memory', i, row['content']


def spans(text):
    pos = 0
    for sentence in discourse(text):
        start = text.index(sentence, pos)
        pos = start + len(sentence)
        if outside_quotes(sentence) != sentence:
            continue
        offset = 0
        for clause in _clauses(sentence.rstrip('。！？!?；;')):
            offset = sentence.index(clause, offset)
            yield start + offset, clause, sentence
            offset += len(clause)


def markers(clause):
    from .sharing_review import _DURATION
    for match in _DURATION.finditer(clause):
        yield 'duration', match
    patient = clause.find('把')
    if patient >= 0:
        for count in COUNT.finditer(clause, patient+1):
            if '给' in clause[count.end():]:
                yield 'transfer', count


@dataclass(frozen=True)
class Link:
    origin: str
    index: int
    start: int
    sentence: str
    clause: str
    kind: str
    measure: str
    offset: int
    asserted: bool = True

    def coordinates(self):
        # A duration can be embedded inside a displaced object. Find the
        # governing verb to its left, not the last verb of the sentence.
        tokens = words(self.clause)
        actions = []
        position = 0
        for term, tag in tokens:
            if tag == b'Verb':
                actions.append((position, position+len(term)))
            position += len(term)
        head = next(((a,b) for a,b in reversed(actions) if b <= self.offset), None)
        if self.kind == 'transfer':
            end = self.clause.index('给', self.offset)+1
            head = (min((a for a,b in actions if self.offset < a < end), default=end-1), end)
        if not head:
            # The system tokenizer may supply boundaries without ANY
            # lexical classes. A measured phrase can still be localized
            # between the explicit subject and perfective boundary.
            left = self.clause[:self.offset]
            if (self.kind != 'duration' or not left.startswith('我')
                    or not left.endswith('了') or len(left) <= 2):
                return
            head = (1, len(left)-1)
        return [self.kind, self.origin, self.index, self.start,
                self.start+head[0], self.start+head[1],
                self.start+self.offset, self.start+self.offset+len(self.measure)]

    def supports(self, clause):
        # No suffix matching under a new governor. Preserve aspect, owner,
        # patient, recipient and all operators; move only a leading day.
        def key(s):
            for day in DAYS:
                if s.startswith(day+'我'):
                    return '我'+day+s[len(day)+1:]
            return s
        if not self.asserted or self.sentence.endswith(('？', '?')) or '你' in self.clause:
            return False
        if '我' in clause:
            return False
        return key(clause.replace('你', '我')) == key(self.clause)


def links(text, archive):
    from .sharing_review import _DURATION
    from .fact_review import _MODAL, _REPAIR
    from .progress_event import INTENT

    def repairs_duration(fragment):
        repair = _REPAIR.search(outside_quotes(fragment))
        return bool(repair and _DURATION.search(outside_quotes(fragment)[repair.end():]))

    latest = len(archive.get('turns', ())) - 1
    for origin, index, message in admitted(text, archive):
        if not (_DURATION.search(message) or ('把' in message and '给' in message)):
            continue
        for start, clause, sentence in spans(message):
            for kind, measure in markers(clause):
                asserted = True
                if kind == 'duration':
                    # Only bind a measured predicate with its own following
                    # complement. Deictic intervals ("that minute") and bare
                    # lengths have no trustworthy argument boundary here.
                    before, after = clause[:measure.start()], clause[measure.end():]
                    planned = INTENT.search(before)
                    if ('我' not in before or not (before.endswith('了') or planned)
                            or not after.removeprefix('的')):
                        continue
                    # A corrected interval no longer warrants a completed
                    # claim. Never infer which event the replacement covers.
                    asserted = not (planned or _MODAL.search(before)
                                    or repairs_duration(message[start+len(clause):])
                                    or (origin == 'user' and index == latest
                                        and repairs_duration(text)))
                yield Link(origin, index, start, sentence, clause, kind, measure[0],
                           measure.start(), asserted)


def entrusted(link):
    if link.kind != 'transfer':
        return
    head, _, tail = link.clause.partition('把')
    author, delegated, agent = head.partition('托')
    if not author or not delegated or agent != '我' or not tail.startswith(link.measure):
        return
    patient, _, recipient = tail[len(link.measure):].partition('给')
    if not patient or not recipient:
        return
    return author, patient, recipient


def possession(clause, bindings):
    # The grammatical object of a delegated transfer need not have
    # changed hands. A distinct positive statement can support custody.
    for binding in bindings:
        task = entrusted(binding)
        if not task or not task[1] in clause:
            continue
        if ('你手里' in clause and not clause.endswith(('吗', '呢'))
                and clause.replace('你', '我') not in binding.sentence):
            return True
    return False


def conflict(clause, bindings):
    if possession(clause, bindings):
        return True
    for kind, match in markers(clause):
        related = [b for b in bindings if b.kind == kind and
                   (kind == 'transfer' or b.measure == match[0])]
        if kind == 'duration' and not related:
            # Changing just the duration must break a copied assertion
            # even if no other event in the message uses that duration.
            for b in bindings:
                if b.kind != kind:
                    continue
                restored = clause[:match.start()] + b.measure + clause[match.end():]
                if b.supports(restored) or b.supports('你' + restored):
                    return True
        if not related or any(b.supports(clause) for b in related):
            continue
        if kind == 'duration' and all(not b.asserted for b in related) and '了' in clause[:match.start()]:
            return True
        # A bare interval is not itself a new assignment. Check both
        # orders and stacked verbs (e.g. another participant joining).
        if kind == 'transfer':
            return True
        before = clause[:match.start()]
        # Test for an actual reassignment. A different surface form
        # alone (such as an omitted object) is not a conflict.
        for link in related:
            point = link.coordinates()
            if not point:
                continue
            verb = link.clause[point[4]-link.start:point[5]-link.start]
            # Compare participants outside the measured predicate.
            # An attached speaker is not the agent of the embedded
            # clause. A new noun before the governing verb may be.
            from .wording_review import _OWNER_REPORT
            frame = before.removesuffix(verb+'了')
            if _OWNER_REPORT.fullmatch(frame):
                continue
            if not frame and clause in link.clause and link.clause.startswith(('我'+verb, verb)):
                continue
            if frame == '你' and link.clause.startswith('我') and before.endswith(verb+'了'):
                # The recipient may be left implicit. The same action,
                # agent and complete measured object must still match.
                terms = words(link.clause)
                adjunct = terms[1:3]
                if ''.join(t for t, _ in terms[:3]) != link.clause[:point[4]-link.start]:
                    adjunct = ()
                if (len(adjunct) == 2 and adjunct[0][1] == b'Preposition'
                        and adjunct[1][1] == b'Noun'
                        and clause[1:] == link.clause[point[4]-link.start:]):
                    continue
            if before and frame in ('', '你') and link.clause.startswith('我'+verb+'了'):
                if clause[match.end():] in ('', link.clause[link.offset+len(link.measure):]):
                    continue
                return True
            # With a fronted interval, inspect the entire governed
            # phrase, including following actors and stacked predicates.
            after = clause[match.end():]
            # An interval in a nominal predicate still relates the
            # subject to the owner. Keep that edge even without aspect.
            # Evaluate the full complement, not just the verb to the left.
            participants = set(before).intersection('他她它')
            subject, copula, owner = before.rpartition('是')
            if (after and subject and copula and owner == '你'
                    and participants.difference(link.clause) and verb not in before):
                return True
            if after.startswith('里'):
                following = words(after[1:])
                predicates = [w for w, tag in following if tag == b'Verb']
                if (any(w in ('你','他','她','它') for w,_ in following) or verb in predicates) and any(
                        w not in link.clause for w in predicates):
                    return True
            if not before:
                continue
            tokens = words(before)
            nouns = [w for w,t in tokens if t == b'Noun']
            if (not frame and before.endswith(verb+'了') and verb+'了' in link.clause
                    and '我' in link.clause and link.clause.startswith('我')
                    and link.clause.split(verb+'了', 1)[0] != '我'):
                from .progress_event import UNCERTAIN
                if UNCERTAIN.search(link.clause.split(verb+'了', 1)[0]):
                    return True
            if (before.endswith('你') and '了' in before
                    or frame in ('你', '他', '她')
                    or before.endswith('了') and before.startswith('你') and not nouns
                    or not any(tag == b'Preposition' for _, tag in tokens)
                    and any(n not in link.clause for n in nouns)
                    and any(tag == b'Verb' for _, tag in tokens)):
                return True
    return False


def constrain(projection, bindings):
    from .sharing_review import SharingReview, _QUALIFIER
    text = projection.text
    for _, clause, sentence in spans(text):
        if not conflict(clause, bindings):
            continue
        # Do not turn a disclaimer or a challenge into an assertion.
        from .wording_review import _UNCERTAIN
        if _UNCERTAIN.search(sentence):
            continue
        first = next(discourse(text), '')
        state = Experience.resolve(first[:-1])
        if (first != sentence and first.endswith('。') and state and state.closed()
                and not SharingReview._reversal(text) and not _QUALIFIER.search(text)):
            return Projection(first, projection.spoken)
        return Projection('我不确定。', projection.spoken)
    return projection

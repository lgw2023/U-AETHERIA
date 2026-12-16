"""Ephemeral provenance of one admitted request, independent of any draft."""
from dataclasses import dataclass

from . import progress_event as event
from .episode import Roles
from .expression import discourse
from .lexical import words
from .meaning import _FRAME, reference, present_feeling
from .response_units import _clauses, Experience, reaction_unit, Exchange
from .speech import outside_quotes


@dataclass(frozen=True)
class Source:
    origin: str
    turn: int
    offset: int
    text: str
    limits: tuple
    readings: frozenset


def readings(text):
    """Direction is source -> expression, never the converse. Keep all
    arguments in order. A time adjunct can move across the subject, but
    cannot disappear. Only omit grammatical aspect after a resultative.
    """
    if not text.isalpha() or text.count('我') != 1 or set(text).intersection('你他她'):
        return frozenset()
    day = next((d for d in event.DAYS if text.startswith((d+'我', '我'+d))), '')
    if day:
        text = '我' + day + text[len(day)+1:]
    if not text.startswith('我'):
        return frozenset()
    forms = {text}
    if '了' in text and not event.UNCERTAIN.search(text):
        tokens = words(text)
        for i, token in enumerate(tokens):
            if (token == ('了', b'Particle') and i and i+1 < len(tokens)
                    and tokens[i-1][1] == b'Verb' and tokens[i-1][0].endswith('到')):
                forms.add(''.join(s for j, (s, _) in enumerate(tokens) if i != j))
    return frozenset(forms)


@dataclass(frozen=True)
class TurnSources:
    revision: str
    sources: tuple[Source, ...]
    roles: Roles

    @classmethod
    def build(cls, text, archive, *, negative, conditional, question, repair):
        sources = []
        def collect(kind, index, message):
            offset = 0
            for sentence in discourse(message):
                start = message.index(sentence, offset)
                offset = start + len(sentence)
                body = sentence.rstrip('。！!')
                traits = tuple(label for label, op in (
                    ('疑问', question), ('条件', conditional), ('否定', negative),
                    ('意向', event.INTENT), ('涉及他人', event.THIRD),
                    ('变化', event.CHANGE), ('更正', repair)) if op.search(sentence))
                if outside_quotes(sentence) != sentence:
                    traits += ('引用',)
                # Full utterances only. A quoted, hypothetical or reported
                # span is evidence of words, not an asserted owner event.
                variants = frozenset()
                if (kind in ('current', 'user') and not _FRAME.search(sentence)
                        and not {'疑问','条件','引用','更正'}.intersection(traits)
                        and (kind == 'current' or not any(k in body for k in event.DAYS))):
                    variants = readings(body)
                sources.append(Source(kind, index, start, sentence, traits, variants))
        collect('current', -1, text)
        if not repair.search(text):
            turns = archive.get('turns', ())
            entries = turns[-1]['entries'] if turns else ()
            if ([r['role'] for r in entries] == ['user', 'assistant']
                    and not repair.search(entries[0]['text'])):
                for item in entries:
                    collect(item['role'], len(turns)-1, item['text'])
        for i, item in enumerate(archive.get('memory', ())):
            collect('memory', i, item['content'])
        return cls(reference(archive, text), tuple(sources), Roles.derive(sources))

    def hints(self):
        # No quotes, source identifiers or free-form instructions cross
        # this boundary. Marker positions refer to whole current sentences.
        def roles(source):
            for link, item in self.roles.occurrences:
                if link == source:
                    return ['本人完成', *(['数量'] if item.quantities else [])]
            return []
        return [list(s.limits) + roles(s) for s in self.sources if s.origin == 'current'][:8]

    def bind(self, premise):
        if premise.count('你') != 1 or '我' in premise:
            return None
        shifted = premise.replace('你', '我')
        # Never delete aspect from the draft to manufacture completion.
        if any(shifted.startswith(day+'我') for day in event.DAYS):
            shifted = '我' + shifted.replace('我', '')
        matches = [s for s in self.sources if shifted in s.readings]
        if matches:
            return matches[0] if len(matches) == 1 else None
        return self.roles.match(shifted)

    def dependencies(self, line):
        if not line.endswith(('。','！','!')) or outside_quotes(line) != line:
            return None
        *premises, state = _clauses(line[:-1])
        reaction = Experience.resolve(state)
        if not premises or not reaction or not reaction.closed():
            return None
        links = []
        for premise in premises:
            if '你' in premise and premise.startswith(('你', *event.DAYS)):
                links.append(self.bind(premise))
            elif stimulus := self.roles.stimulus(premise):
                links.append(stimulus)
            else:
                return None
        links = tuple(links)
        # The previous turn may support one part of a present conjunction,
        # never license an old fact presented alone as today's news.
        if not all(links) or not any(link.origin == 'current' for link in links):
            return ()
        return links

    def conversation_only(self, text):
        from .wording_review import _OWNER_REPORT
        # A listener in a speech complement has to be the interlocutor
        # and the object of the main predicate must be in the message.
        if text.count('你') != 1:
            return False
        head, *rest = _clauses(text[:-1])
        if not rest:
            return False
        frame, _, speaker = rest[-1].partition('你')
        if not _OWNER_REPORT.fullmatch('你' + speaker) or not frame:
            return False
        # Resolve each preceding topic against a distinct, ordered
        # mention in the admitted message. Do not combine separate turns.
        cursor = 0
        for clause in (head, *rest[:-1]):
            matches = [term for term, _ in words(clause) if len(term) > 1
                       and self.roles.current.count(term) == 1]
            if not matches:
                return False
            for term in matches:
                offset = self.roles.current.find(term, cursor)
                if offset < 0:
                    return False
                cursor = offset + len(term)
        return len(rest) > 1

    def heard(self, line):
        """Bind an experiential adjunct to a mention, not to its truth.

        Every coordinated reaction needs its own closed predicate. A
        quotation licenses attention to a span, never an observation of
        the event. A predicate outside that scope is not a second feeling.
        """
        if not line.endswith(('。', '！', '!')):
            return False
        parts = list(_clauses(line[:-1]))
        if len(parts) < 2 or not all(parts):
            return False
        lead, *states = parts
        unit = reaction_unit(lead + '，' + states[0] + line[-1])
        if not unit or 'stimulus' not in unit.requires:
            return False
        # Binding is unique within the original, unabridged utterance.
        word = unit.object_text
        if not word or self.roles.current.count(word) != 1:
            return False
        links = [s for s in self.sources if s.origin == 'current' and word in s.text]
        if len(links) != 1 or {'引用', '否定', '条件', '疑问', '更正'}.intersection(links[0].limits) or _FRAME.search(links[0].text):
            return False
        source = links[0]
        def _suffixes(part):
            tokens = words(part)
            for i in range(len(tokens)):
                yield ''.join(value for value, _ in tokens[i:])

        if (not Exchange(source.text, '').mentions(word)
                and not any(part.endswith(word) and word in _suffixes(part)
                            and not event.THIRD.search(part)
                            and not event.UNCERTAIN.search(part)
                            for part in _clauses(source.text.rstrip('。！!')))):
            return False
        for i, state in enumerate(states):
            # A coordination can inherit a subject, not a free
            # complement. Preserve the conjunct itself in the delivery.
            if i and not state.startswith('我'):
                join = event.FOLLOW_ON.match(state)
                if not join or len(join[0]) != 1:
                    return False
                state = '我' + state[join.end():]
            exp = Experience.resolve(state)
            if not exp or not exp.closed():
                return False
        return True

    def independent(self, text):
        """After rejecting a dependency, require positive evidence for
        the survivor. The ability to parse a prefix is not proof of it."""
        for line in discourse(text):
            if present_feeling(line) or self.dependencies(line):
                continue
            if self.bind(line.rstrip('。！!')):
                continue
            return False
        return True

    def reaction(self, line):
        """Look for a self-contained affect, never a leading fragment.
        Two distinct noun links can ground attention across speakers,
        not the relation imagined between them. Emit only the affect.
        """
        if outside_quotes(line) != line or not line.endswith(('。', '！', '!')):
            return ''
        *topics, effect = _clauses(line[:-1])
        state = Experience.resolve(effect)
        if not state or not state.inner or not state.closed():
            return ''
        if not topics:
            return line
        if any(set(topic).intersection('我你他她') or _FRAME.search(topic) for topic in topics):
            return ''
        origins = set()
        for topic in topics:
            for term, tag in words(topic):
                if tag != b'Noun' or len(term) < 2:
                    continue
                matches = [s for s in self.sources if term in s.text]
                if len(matches) == 1 and matches[0].text.count(term) == 1:
                    origins.add(matches[0].origin)
        if origins == {'current', 'assistant'}:
            return effect + line[-1]
        return ''

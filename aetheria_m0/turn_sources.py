"""Ephemeral provenance of one admitted request, independent of any draft."""
from dataclasses import dataclass

from . import progress_event as event
from .episode import Roles, Transfer
from .relation_review import sayings, Handoff, Relative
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


def _boundaries(tokens):
    offset = 0
    for term, _ in tokens:
        yield offset
        offset += len(term)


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
    citations: tuple = ()
    transfers: tuple = ()
    relatives: tuple = ()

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
                    if kind == 'current' and not traits and (event_link := Transfer.derive(body)):
                        variants = variants | {event_link.fronted()}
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
        return cls(reference(archive, text), tuple(sources), Roles.derive(sources), tuple(sayings(text)),
                   tuple(Handoff.derive(sources)), tuple(Relative.derive(sources)))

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
                bound = self.bind(premise)
                if not bound and not self.roles.corrected and len(premises) == 1:
                    matches = [item for item in self.relatives if item.bind(premise)]
                    if len(matches) == 1 and matches[0].bind(premise) == 'full':
                        bound = matches[0].origin
                links.append(bound)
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

    def heard(self, line):
        """Bind an experiential adjunct to a mention, not to its truth.

        Every coordinated reaction needs its own closed predicate. A
        quotation licenses attention to a span, never an observation of
        the event. A predicate outside that scope is not a second feeling.
        """
        if not line.endswith(('。', '！', '!')):
            return False
        parts = list(_clauses(line[:-1]))
        if not parts or not all(parts):
            return False
        states = parts[1:]
        unit = reaction_unit(line)
        if not unit or not unit.object_text:
            return False
        literal = unit.text == line and 'literal' in unit.requires
        if not literal and ('stimulus' not in unit.requires or not states
                            or unit.text != states[0] + line[-1]):
            return False
        # Binding is unique within the original, unabridged utterance.
        word = unit.object_text
        if not word or self.roles.current.count(word) != 1:
            return False
        links = [s for s in self.sources if s.origin == 'current' and word in s.text]
        if len(links) != 1:
            return False
        source = links[0]
        if ({'引用', '否定', '条件', '疑问', '更正'}.intersection(source.limits)
                or _FRAME.search(source.text)):
            return False
        if not Exchange(source.text, '').contains(word):
            # A fragment may be the object of attention, never a shortened
            # proposition. Don't discard an actor, an adjunct, an
            # unfinished contrast or an aspect marker from an event.
            part = list(_clauses(source.text.rstrip('。！!')))[-1]
            if (not part.endswith(word) or event.THIRD.search(part)
                    or event.UNCERTAIN.search(part) or set(word).intersection('你我他她')
                    or event.INTENT.search(part) or not word.isalpha()):
                return False
            tokens = words(part)
            if not tokens or len(part) - len(word) not in _boundaries(tokens):
                return False
        if literal:
            return True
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

    def focus(self, line):
        """Prove the stimulus of a closed reaction before losing an adjunct.

        The text of an indirect report may locate a reaction. It cannot
        be repeated as a direct quote. For a displaced object the entire
        patient and result must remain together in the proof.
        """
        from .response_units import reading_object
        from .wording_review import _REPORT
        if not line.endswith(('。', '！', '!')) or self.roles.corrected:
            return
        parts = list(_clauses(line[:-1]))
        if not all(parts) or len(parts) < 2:
            return
        lead, state, *rest = parts
        effect = Experience.resolve(state)
        if not (effect and effect.sensation(state)):
            return
        # Don't detach another member of an affect coordination.
        if any(Experience.resolve(part) or Experience.resolve('我'+part).closed() for part in rest):
            return
        unit = reaction_unit(line)
        literal = unit and 'stimulus' in unit.requires
        obj = unit.object_text if literal else reading_object(lead)
        if not obj or obj == lead or not obj.isalpha() or self.roles.current.count(obj) != 1:
            return
        links = [s for s in self.sources if s.origin == 'current' and obj in s.text]
        if len(links) != 1:
            return
        source, = links
        if {'引用', '条件', '更正', '疑问'}.intersection(source.limits):
            return
        before, _, after = source.text.rstrip('。！!').partition(obj)
        if after or not before or event.UNCERTAIN.search(before.removesuffix('说')) or _FRAME.search(before) or event.INTENT.search(before):
            return
        *context, governor = _clauses(before)
        # The immediately governing clause must be consumed in full.
        # A matching suffix under someone else's belief, instruction or
        # question does not supply the event. Omit the attributed words.
        if literal:
            report = _REPORT.search(governor)
            if (not report or report.end() != len(governor)
                    or event.UNSAFE.search(before) or event.INTENT.search(before)):
                return
            tokens = words(governor)
            if not tokens or len(tokens) < 3 or tokens[-2:] != (('我', b'Pronoun'), (report[0][1:], b'Verb')):
                return
            prefix = list(tokens[:-2])
            if prefix and prefix[0][0] in ('他', '她'):
                prefix.pop(0)
            if len(prefix) == 1 and prefix[0][1] == b'Preposition' and '我' == report[0][0]:
                return unit.text
        elif (governor == '我把' and obj.endswith('了') and not set(obj).intersection('我你他她')
              and not event.UNCERTAIN.search(obj) and outside_quotes(lead) == lead
              and len(parts) > 2 and not any(_FRAME.search(c) for c in context)):
            # Preserve the feeling only. A displaced agent is not an
            # independent warrant for an agentless event assertion.
            return state + '。'

    def attributed(self, line):
        """A reported complement does not belong to the listener.

        Identify the entire governor before trusting even a previously
        accepted quotation. An indirect report can ground a reaction to
        the telling, never a quotation ascribed to the owner.
        """
        from .wording_review import _OWNER_REPORT, _QUOTED
        from .response_units import reading_object
        unit = reaction_unit(line)
        if not unit or 'stimulus' not in unit.requires or not unit.object_text:
            return
        match = _QUOTED.search(line)
        if not match or not _OWNER_REPORT.fullmatch(reading_object(line[:match.start()])):
            return
        obj = unit.object_text
        if self.roles.current.count(obj) != 1:
            return
        source = next((s for s in self.sources if s.origin == 'current' and obj in s.text), None)
        if not source or Exchange(source.text, '').contains(obj):
            return
        before, _, after = source.text.rstrip('。！!').partition(obj)
        if not before or after:
            return
        if not set(before).intersection('我你他她') and not any(
                label in source.limits for label in ('否定', '疑问', '条件', '更正')):
            # A fragment of the user's own first-person disclosure is
            # not an embedded speech report.
            if not _OWNER_REPORT.fullmatch('你'+before) and not _FRAME.search(before):
                return
        # Explicit speaker, preposition, listener and speech predicate.
        # Reject extra governors, including embedding under belief.
        if ',' in before or '，' in before:
            return self.focus(line) or ''
        tokens = words(before)
        if (len(tokens) == 4 and tokens[0][0] in ('她', '他')
                and tokens[1][1] == b'Preposition' and tokens[2][0] == '我'
                and _OWNER_REPORT.fullmatch('你' + tokens[3][0])
                and not event.UNCERTAIN.search(before[:-len(tokens[3][0])])):
            return unit.text
        return ''

    def explained(self, line):
        """Account for a reason attached to the speaker's own experience.

        A reason can depend on a full owner proposition or another
        independently closed experience. It cannot introduce a motive for
        the owner. Require every argument and leave the connective intact.
        """
        if not line.endswith('。') or outside_quotes(line) != line or self.roles.corrected:
            return
        state, marker, reason = line[:-1].partition('因为')
        if not marker or not reason:
            return
        first = Experience.resolve(state.removesuffix('，').removesuffix('是'))
        if not first or not first.closed():
            return
        for clause in _clauses(reason):
            inner = Experience.resolve(clause)
            if inner and inner.closed() and not inner.beneficiary:
                continue
            source = self.bind(clause)
            if not source or source.origin != 'current' or source.limits:
                return
        return line

    def reader(self, line):
        """Only retain a full response to reading the current message.
        A shared span locates a topic, never authenticates the paraphrase.
        """
        if not line.endswith('。') or outside_quotes(line) != line or self.roles.corrected:
            return
        parts = list(_clauses(line[:-1]))
        if len(parts) != 2:
            return
        topic, state = parts
        if topic.startswith('我') and not state.startswith('我'):
            # The subject of a textual adjunct can govern the following
            # experience. Keep both clauses and require an empty referent
            # slot except for deixis to the message itself.
            tokens = words(topic)
            if (len(tokens) == 4 and tokens[0][0] == '我'
                    and tokens[1][0] in ('听', '读') and tokens[2][0] == '着'
                    and tokens[3][1] == b'Pronoun' and tokens[3][0].startswith('这')
                    and state.startswith('心里') and Experience.resolve('我'+state).closed()):
                return line
        effect = Experience.resolve(state)
        if (not effect or not effect.closed() or effect.beneficiary
                or not state.startswith(('我听着','我读着'))
                or not topic.isalpha() or _FRAME.search(topic) or event.UNCERTAIN.search(topic)
                or set(topic).intersection('我你他她')):
            return
        # Anchor the complete object up to its first adjunct. Do not
        # inherit an actor, causation or an implicit comparison.
        tokens = words(topic)
        if not tokens:
            return
        start = 1 if tokens[0][1] == b'Adverb' else 0
        for i, (_, tag) in enumerate(tokens[start:], start):
            if i > start and tag == b'Adverb' and tokens[i-1][1] == b'Noun':
                obj = ''.join(w for w, _ in tokens[start:i])
                if len(obj) >= 2 and self.roles.current.count(obj) == 1:
                    for source in self.sources:
                        if (source.origin == 'current' and obj in source.text and not source.limits
                                and not _FRAME.search(source.text) and not event.UNCERTAIN.search(source.text)):
                            return state + '。'
                return

    def personal_act(self, line):
        """Discharge a present reaction or open offer with no factual object.

        Admit only the complete predicate. A sensory object, reported
        proposition, participant, temporal claim or reason left over after
        consuming its arguments invalidates the proof.
        """
        from .response_units import reading_object
        from .wording_review import _OWNER_REPORT
        if not line.startswith('我') or not line.endswith(('。', '！', '!')):
            return
        body = line[1:-1]
        if not self.roles.current or not body.isalpha():
            return
        # An offer to hear the addressee speak has no complement. Bind
        # both argument slots and require the infinitive, without aspect.
        want = body.removeprefix('想')
        if want != body:
            complement = reading_object(want)
            if (complement != want and _OWNER_REPORT.fullmatch(complement)
                    and len(complement) == 2 and want[0] == '听'):
                return line
        # Separate a proximal reading adjunct from the actual experience.
        # A pronoun alone cannot establish an actor or a sensory source.
        rest = reading_object(body)
        if rest == body or not rest.startswith('这'):
            return
        topic, inner, predicate = rest.partition('心里')
        if not inner or words(topic) != ((topic, b'Pronoun'),):
            return
        state = '我' + inner + predicate
        exp = Experience.resolve(state)
        if exp and exp.sensation(state):
            return state + line[-1]

    def independent(self, text):
        """After rejecting a dependency, require positive evidence for
        the survivor. The ability to parse a prefix is not proof of it."""
        for line in discourse(text):
            if present_feeling(line) or self.dependencies(line) or self.personal_act(line) == line:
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


def coordinates(text, archive):
    """A positional reading of admitted messages, also for streaming replies.

    Offsets refer to original Unicode scalars. Never interpolate the words
    themselves into system instructions. A mention or an ambiguous modifier
    calls for inspection, not permission to assert a fact.
    """
    from .fact_review import _NEG, _MODAL, _QUERY, _REPAIR
    from .speech import _QUOTES
    from .progress_event import COUNT, UNCERTAIN
    items = TurnSources.build(text, archive, negative=_NEG, conditional=_MODAL,
                              question=_QUERY, repair=_REPAIR)
    rows = []
    for source in items.sources:
        if len(rows) >= 6:
            break
        if source.origin == 'assistant' and '疑问' not in source.limits:
            continue
        marks = []
        stack = []
        for i, char in enumerate(source.text):
            if stack and char == stack[-1]:
                stack.pop()
            elif char in _QUOTES:
                stack.append(_QUOTES[char])
            elif not stack and char in '我你他她':
                marks.append([source.offset + i, char])
        flags = list(source.limits)
        if COUNT.search(source.text):
            flags.append('数量')
        if UNCERTAIN.search(source.text):
            flags.append('核实阶段')
        if any(link is source for link, _ in items.roles.occurrences):
            flags.append('动作对象')
        if source.origin == 'assistant':
            # Last visible question can focus the object of an elliptical
            # answer. Never export it as the owner's evidence.
            flags = ['上轮追问']
            marks = []
        if source.origin != 'assistant' and marks and len(source.text) <= 180:
            # Mark noun complements adjoining speaker and addressee.
            # These are candidate ownership spans, not kinship inference.
            pos = source.offset
            for clause in _clauses(source.text.rstrip('。！？!?；;')):
                start = source.text.find(clause, pos - source.offset)
                if start < 0:
                    break
                pos = source.offset + start
                tokens = words(clause) if set(clause).intersection('我你') else ()
                offset = pos
                for j, (word, _) in enumerate(tokens):
                    if word in ('我', '你') and [offset, word] in marks:
                        k = j + 1
                        if k < len(tokens) and tokens[k][0] == '的':
                            k += 1
                        if k < len(tokens) and tokens[k][1] == b'Noun':
                            marks[marks.index([offset, word])] = [offset, word, offset + sum(
                                len(term) for term, _ in tokens[j:k+1])]
                    offset += len(word)
                pos += len(clause)
        if (marks or flags) and not stack:
            rows.append([source.origin, source.turn, source.offset, flags, marks[:6]])
    from .event_links import links
    for link in links(text, archive):
        if point := link.coordinates():
            rows.append(point)
        if len(rows) >= 10:
            break
    return rows[:10]

"""Relations in one already admitted conversation. No storage or retrieval.

A term may be available as text, attributed to a speaker, or predicated of
an event. These are different obligations even for the same character span.
"""
from dataclasses import dataclass
import re

from .lexical import words
from .progress_event import DAYS, INTENT, UNCERTAIN, CLASSIFIER
from .expression import discourse
from .episode import Transfer
from .response_units import _clauses, Exchange, Experience, reading_object
from .meaning import _FRAME
from .speech import outside_quotes
from .utterance import Projection
from .wording_review import _QUOTED, _ACK, _UNCERTAIN, _REPORT


def assertions(lines):
    for text in lines:
        for sentence in discourse(text):
            if sentence.endswith(('?', '？')):
                continue
            for clause in _clauses(sentence.rstrip('。！!')):
                if clause:
                    yield clause


@dataclass(frozen=True)
class Relations:
    addressed: tuple
    delivered: tuple
    wording: tuple
    quotes: tuple
    current: str
    temporal: tuple
    sources: object
    restrictions: tuple
    distributed: tuple
    transfers: tuple

    @classmethod
    def build(cls, text, archive, sources):
        rows = [r for turn in archive.get('turns', ()) for r in turn['entries']]
        # Restrict retrospective interpretation to the actual assistant
        # channel. A user supplying a term, even verbatim, is not a receipt.
        addressed = tuple(clause.partition('你说的')[2].strip('“”「」')
                          for clause in assertions([text]) if '你说的' in clause)
        report = _QUOTED.search(text) and '说' in text and '我' in text
        recent = [r for turn in archive.get('turns', ())[-2:] for r in turn['entries']]
        temporal = tuple(intervals(recent))
        # A lone completed verb in an old sentence should not hold
        # streaming indefinitely. Keep open questions, unresolved actor
        # chains and predicates which actually recur in the new message.
        if not any(t.status in ('query', 'inherited') or t.action in text
                   or any(r['role'] == 'assistant' and t.action+'完' in r['text'] for r in recent)
                   for t in temporal):
            temporal = ()
        if temporal:
            temporal += tuple(intervals([dict(role='user', text=text)]))
        transfers = tuple(event for c in assertions([text]) if (event := Transfer.derive(c)))
        distributed = tuple(distributions(text))
        restrictions = tuple(directives(r['text'] for turn in archive.get('turns', ())[-4:]
                                        for r in turn['entries'] if r['role'] == 'user'))
        thin = '你' in text and any(r['role'] == 'assistant' and (_ACK.fullmatch(r['text'])
                   or _UNCERTAIN.fullmatch(r['text'].removeprefix('我').rstrip('。'))) for r in recent)
        # Earlier reports can be disputed indirectly, even when the
        # speaker did not repeat the words in the challenge.
        from .fact_review import _QUERY
        dispute = recent and '你' in text and _QUERY.search(text) and any(
            '我' in c and c.endswith('的') for c in _clauses(text))
        feeling_query = any(queried_states(text))
        if not (dispute or feeling_query or has_recipient(text) or thin or transfers or distributed or restrictions or sources or temporal
                or report or addressed or ('我' in text and '知道' in text)
                or any(r['role'] == 'user' and '你说的' in r['text'] for r in rows)):
            return
        # A question is a receipt for having used those words, never
        # a receipt for the event it asks about.
        wording = tuple(s for r in rows if r['role'] == 'assistant' for s in discourse(r['text']))
        delivered = tuple(s for s in wording if not _FRAME.search(outside_quotes(s)))
        return cls(addressed, delivered, wording, sources.citations if sources else tuple(sayings(text)), text, temporal, sources,
                   restrictions, distributed, transfers)

    def unsupported(self, line):
        for clause in _clauses(line.rstrip('。！!')):
            # The gloss must attach to the same assertion as the term.
            # A similar adjective elsewhere is insufficient.
            _, speech, rest = outside_quotes(clause).partition('我说的')
            if not speech:
                continue
            term, copula, gloss = rest.partition('是')
            if term and copula and gloss and not any(term.startswith(t) for t in self.addressed if t):
                if not any(term in c and gloss in c for c in map(outside_quotes, self.delivered)):
                    return True
            for term in self.addressed:
                if not term or not rest.startswith(term):
                    continue
                _, copula, complement = rest[len(term):].partition('是')
                if not any(term in c and (not copula or complement in c)
                           for c in map(outside_quotes, self.delivered)):
                    return True
        for span in _QUOTED.finditer(line):
            *_, clause = _clauses(line[:span.start()])
            if clause.endswith(('那句', '这句')) and '在意' in clause and '你' in clause:
                owner = clause[clause.rindex('你'):-2]
                if owner and len(owner) > 1 and not any(
                        owner == s.speaker and s.contains(span[0][1:-1]) for s in self.quotes):
                    return True
            before = line[:span.start()]
            # Corrections are themselves reports. A quoted error can
            # precede or follow the predicate taking responsibility for
            # it. Do not let the listener supply the assistant's words.
            if owns_literal(before, line[span.end():]):
                if not any(span[span.lastindex] in turn for turn in self.wording):
                    return True
            if before.endswith(('保留','留着')) and not Exchange(self.current, '').contains(span[0][1:-1]):
                return True
            if before.endswith('说过的') and not any(
                    before.endswith(s.speaker+'说过的') and s.contains(span[0][1:-1])
                    for s in self.quotes):
                return True
            if before.endswith(('我说过', '先前说', '之前说', '我说的是')):
                if not any(span[0][1:-1] in c for c in self.delivered):
                    return True
        return False

    def check(self, result, independent=None):
        from .sharing_review import SharingReview, _QUALIFIER
        for line in discourse(result.text):
            # Unstructured answers can also presuppose the delivery
            # of something only requested, intended or asked about.
            if '也' in line and (echo := perspective_predicate(line)) and echo in queried_states(self.current):
                return Projection('我不确定。', result.spoken)
            if has_recipient(self.current) and relative_claim(line, self.current):
                return Projection('我不确定。', result.spoken)
            for event in self.transfers:
                if event.actor != '我' and '你' + event.fronted()[1:] in outside_quotes(line):
                    return Projection('我不确定。', result.spoken)
            if any('同一'+unit in outside_quotes(line) for unit in self.distributed):
                return Projection('我不确定。', result.spoken)
            if lost_scope(line, self.restrictions):
                # Do not treat the second act as an answer to a question
                # we just discarded. Require a new, explicit first-person
                # judgment and re-run review in its own right.
                rest = result.text[len(line):]
                if (independent and line.endswith('？') and result.text.startswith(line)
                        and rest.startswith('我') and result.spoken == result.text
                        and not SharingReview._reversal(result.text)
                        and not _QUALIFIER.search(rest) and independent(rest)):
                    return self.check(Projection(rest, result.spoken))
                return Projection('我不确定。', result.spoken)
        if '说' in result.text or _QUOTED.search(result.text):
            if any(self.unsupported(line) for line in discourse(result.text)):
                return Projection('我不确定当时的原话。', result.spoken)
        for line in discourse(result.text):
            if '完' in line and any(edge.conflicts(outside_quotes(line), self.temporal)
                                   for edge in self.temporal):
                prefix = result.text[:result.text.index(line)]
                if (not prefix.endswith('。') or _QUALIFIER.search(prefix)
                        or SharingReview._reversal(result.spoken or result.text)):
                    prefix = ''
                return Projection(prefix or '我不确定。', result.spoken)
            if (self.sources and line.startswith(('这', '那')) and '收下' in line
                    and '还是' in line and '给' in self.current
                    and not any(t.asks(line) for t in self.sources.transfers)):
                return Projection('我不确定。', result.spoken)
            if line.endswith('？') and '觉得' in line:
                *presupposed, _ = _clauses(line)
                for fact in presupposed:
                    if fact.startswith('你') and fact.endswith('知道这件事'):
                        if fact[:-3].replace('你', '我') not in assertions([self.current]):
                            return Projection('我不确定。', result.spoken)
        return result


@dataclass(frozen=True)
class Saying:
    offset: int
    speaker: str
    listener: str
    literal: str

    def contains(self, term):
        # A comma alone does not close a condition. Only project a
        # complete, independently voiced clause following an address
        # or directive. Preserve any internal operators and question.
        body = self.literal.rstrip('。！!')
        if term == body:
            return True
        if not term.startswith('我') or not body.endswith('，' + term):
            return False
        context = body[:-len(term)-1]
        directive = context.rsplit('，', 1)[-1]
        return (directive.removeprefix('千万').removeprefix('先').startswith('别') and not _FRAME.search(context)
                and not INTENT.search(context) and not UNCERTAIN.search(context))


def sayings(text):
    """Derive local references before reading a candidate. No joining
    speakers across sentences or attaching the listener as the author.
    """
    from .fact_review import _MODAL, _NEG, _REPAIR
    if not outside_quotes(text) or _REPAIR.search(text):
        return
    offset = 0
    for sentence in discourse(text):
        start = text.index(sentence, offset)
        offset = start + len(sentence)
        spans = list(_QUOTED.finditer(sentence))
        if len(spans) != 1 or sentence.endswith(('？', '?')):
            continue
        span, = spans
        lead = sentence[:span.start()].rstrip('，,：:')
        suffix = sentence[span.end():].strip('。！!')
        if suffix and (span[0][-2] not in '。！!？?' or _FRAME.search(suffix)):
            continue
        if (not lead or _MODAL.search(lead)
                or INTENT.search(lead) or _NEG.search(lead) or _FRAME.search(lead)):
            continue
        *context, predicate = _clauses(lead)
        tokens = list(words(predicate))
        if tokens and tokens[-1][0] == '过':
            tokens.pop()
        verb = tokens.pop()[0] if tokens else ''
        if verb not in ('说', '讲'):
            continue
        listener = ''
        if len(tokens) > 2 and tokens[-2][0] in ('跟', '对') and tokens[-1][0] == '我':
            listener = tokens.pop()[0]
            tokens.pop()
        if tokens and tokens[-1][1] == b'Adverb' and not UNCERTAIN.search(tokens[-1][0]):
            tokens.pop()
        if context:
            # Local apposition: a single identified subject, resumed by
            # a pronoun, with no intervening candidate or new governor.
            if len(context) != 1 or len(tokens) != 1 or tokens[0][0] not in ('他', '她'):
                continue
            focus = words(context[0])
            if (len(focus) < 4 or focus[-3][0] != '是'
                    or any(t in ('我', '你','他','她') for t,_ in focus[:-2])):
                continue
            # Re-segment the identified subject under the report verb.
            # This can only nominate a speaker, never prove the content.
            tokens = words(''.join(w for w, _ in focus[-2:]) + verb)[:-1]
        if len(tokens) != 2 or tokens[0][0] != '我' or tokens[1][1] != b'Noun':
            continue
        yield Saying(start+span.start(), '你'+tokens[1][0], listener, span[0][1:-1])


def attention(line, evidence):
    """Consume a first-person attitude with exactly one textual object."""
    matches = list(_QUOTED.finditer(line))
    if len(matches) != 1 or not line.endswith('。'):
        return False
    span, = matches
    if span.end() != len(line)-1:
        return False
    term = span[0][1:-1]
    witnesses = [s for s in evidence if s.contains(term)]
    if len(witnesses) != 1 or not term:
        return False
    claim = line[:span.start()]
    *context, main = _clauses(claim)
    if context and not (len(context) == 1 and reading_object(context[0]) != context[0]
                        and reading_object(context[0]).removeprefix('你').removeprefix('这么')
                        .removeprefix('一') in ('说', '讲')):
        return False
    head, verb, target = main.partition('在意')
    if not verb or not head.startswith('我'):
        return False
    residual = head[1:].removeprefix('听着').removeprefix('反倒')
    if residual not in ('', '最', '更', '挺', '很'):
        return False
    target = target.removeprefix('的是')
    return target in (witnesses[0].speaker+'那句', witnesses[0].speaker+'这句')


def premise(line, sources):
    """Find a unique complete user predicate at an outer clause boundary.
    Only the current turn can supply an elided discourse object.
    """
    from .fact_review import _MODAL, _NEG
    if not line.startswith('你') or line.count('你') != 1 or '我' in line:
        return
    source_form = '我' + line[1:]
    for item in sources:
        if item.origin != 'current' or {'条件','更正','疑问','引用'}.intersection(item.limits):
            continue
        clauses = tuple(_clauses(item.text.rstrip('。！!')))
        context = ''.join(clauses[:-1])
        if _MODAL.search(context) or _FRAME.search(context) or _NEG.search(context):
            continue
        predicate = clauses[-1]
        if predicate == source_form or (
                source_form == predicate + '这件事' and predicate.endswith('知道')):
            yield item


def anchor(noun, sources):
    # Preserve the classifier and the full head. A noun mentioned only by
    # the worker or in an embedded suggestion cannot introduce a referent.
    for item in sources:
        if item.origin not in ('current', 'user') or item.limits:
            continue
        for clause in _clauses(item.text.rstrip('。！!')):
            if clause.endswith(noun) and not _FRAME.search(clause) and not UNCERTAIN.search(clause):
                terms = words(clause)
                if len(terms) >= 2 and terms[-1][0] == noun[1:] and terms[-2][0] == noun[0]:
                    yield item


def evaluation(line, sources):
    """A polar evaluation scopes over a scalar property of a known topic.
    Its temporal preamble, referent, and change of owner are outside it.
    No result, external actor or additional argument may go unaccounted for.
    """
    from .sharing_review import _PREMISE
    if not line.endswith('？') or outside_quotes(line) != line:
        return False
    *facts, query = _clauses(line[:-1])
    if not facts or not all(len(tuple(premise(x, sources))) == 1 for x in facts):
        return False
    focus, op, rest = query.partition('觉得')
    if not op or focus.removeprefix('你') not in ('会不会', '有没有', '是否'):
        return False
    tokens = words(rest)
    if len(tokens) < 3 or not rest.startswith(('那', '这')) or _PREMISE.search(rest):
        return False
    if tokens[0][0] in ('那', '这'):
        tokens = ((tokens[0][0]+tokens[1][0], None),) + tokens[2:]
    det, head, *degree = tokens
    measure = det[0][1:]
    if len(measure) != 1 or len(tuple(anchor(measure + head[0], sources))) != 1:
        return False
    if degree and degree[0][1] == b'Adverb' and not UNCERTAIN.search(degree[0][0]):
        degree.pop(0)
    if len(degree) != 3 or [t for t,_ in degree[1:]] != ['了','一点']:
        return False
    return degree[0][1] in (b'Verb', b'Adjective') and not UNCERTAIN.search(degree[0][0])


@dataclass(frozen=True)
class Interval:
    turn: int
    action: str
    boundary: str
    status: str

    def conflicts(self, claim, evidence):
        for actor, action, boundary in time_points(claim):
            if self.action != action:
                continue
            if actor == '我' and self.status in ('owner', 'inherited'):
                return True
            if (self.status == 'query' and self.boundary == boundary
                    and not claim.endswith(('？', '?')) and not _FRAME.search(claim)
                    and not any(e.status == 'confirmed' and e.action == action
                                and e.boundary == boundary for e in evidence)):
                return True
        return False


def time_points(text):
    for marker in ('之后', '之前', '以后', '以前'):
        lead, found, _ = text.partition(marker)
        if not found or not lead.endswith('完'):
            continue
        for actor in ('我', '你'):
            _, present, action = lead[:-1].rpartition(actor)
            if present and action.isalpha() and len(action) <= 3:
                yield actor, action, marker


def intervals(rows):
    from .fact_review import _MODAL, _QUERY
    for turn, row in enumerate(rows):
        for sentence in discourse(row['text']):
            line = outside_quotes(sentence)
            if row['role'] == 'assistant' or _QUERY.search(line):
                if _QUERY.search(line):
                    for _, verb, marker in time_points(line):
                        yield Interval(turn, verb, marker, 'query')
                continue
            if '我' not in line or _MODAL.search(line):
                continue
            inherited = False
            for clause in _clauses(line.rstrip('。！!')):
                for who, verb, marker in time_points(clause):
                    if who == '我' and not UNCERTAIN.search(clause):
                        yield Interval(turn, verb, marker, 'confirmed')
                lead, subject, rest = clause.rpartition('我')
                if subject and (lead.endswith(('给','替','向','帮','对','托')) or '我' in lead):
                    inherited = False
                    continue
                if not subject:
                    if not inherited or any(p in clause for p in '你他她'):
                        continue
                    rest = clause
                # The inherited subject is only a veto against assigning
                # a physical act to the assistant, never positive proof.
                inherited = '了' in rest and not any(w in rest for w in '你他她说问')
                for day in DAYS:
                    rest = rest.removeprefix(day)
                for aspect in ('了', '完', '的'):
                    verb, found, obj = rest.partition(aspect)
                    if (found and (obj or aspect == '的') and verb.isalpha()
                            and len(verb) <= 2 and not UNCERTAIN.search(verb)):
                        yield Interval(turn, verb, '', 'owner' if subject else 'inherited')
                        break


def editorial_choice(line, source):
    """An authored preference can take a quoted string as its object.
    The literal stays opaque. The scope of an open alternative must
    correspond to a stated intention, never an inferred completion.
    """
    matches = list(_QUOTED.finditer(line))
    if len(matches) != 1 or not line.startswith('我') or not line.endswith('。'):
        return False
    span, = matches
    if not Exchange(source, '').contains(span[0][1:-1]):
        return False
    if line[span.end():-1] not in ('', '这一句', '这句', '那句'):
        return False
    body = line[1:span.start()].removeprefix('听着').removeprefix('反倒')
    if body.startswith('觉得'):
        body = body[2:].lstrip('，')
    alternative, both, modal = body.partition('都')
    if both:
        left, negation, right = alternative.partition('不')
        if not left or not negation or left != right:
            return False
        if not any(c.startswith('我想') and left in c[2:] and not _FRAME.search(c)
                   for c in assertions([source])):
            return False
        body = modal
    from .meaning import _remove_one
    action = _remove_one(body, ('想', '更想', '愿意', '该', '应该'))
    return action != body and action.removeprefix('先') in ('保留', '留着', '留下')


@dataclass(frozen=True)
class Handoff:
    """A role, a classified object, and its potential recipient.

    The transaction is not proof of acceptance. A previously described
    use is only available as an alternative, not a fact about this item.
    """
    role: str
    reference: str
    uses: tuple
    witnesses: tuple

    @classmethod
    def derive(cls, sources):
        if not any(s.origin == 'current' and '给' in s.text and '一' in s.text for s in sources):
            return
        explicit, objects, purposes, offers = [], [], [], []
        for s in sources:
            if s.origin not in ('user', 'current') or set(s.limits) - {'涉及他人'}:
                continue
            for c in _clauses(s.text.rstrip('。！!')):
                if _FRAME.search(c) or UNCERTAIN.search(c) or not c.isalpha():
                    continue
                if s.origin == 'user':
                    _, number, obj = c.rpartition('一')
                    if number and 2 <= len(obj) <= 8:
                        objects.append((s, obj))
                    continue
                terms = words(c)
                if (len(terms) == 4 and terms[1][0] == '是' and terms[2][0] == '我'
                        and terms[0][1] == terms[3][1] == b'Noun'):
                    explicit.append((s, '你'+terms[-1][0]))
                if not c.startswith('我'):
                    continue
                left, give, right = c.partition('给')
                if not give or right[:1] not in ('他', '她'):
                    continue
                if len(right) == 1:
                    action, aspect, amount = left.partition('了')
                    if aspect and len(amount) == 2 and amount.startswith('一'):
                        offers.append((s, amount[1], right))
                else:
                    purposes.append((s, left, right[0], right[1:]))
        if len(explicit) != 1 or len(offers) != 1:
            return
        person, role = explicit[0]
        transfer, measure, pronoun = offers[0]
        matches = [(s, obj) for s, obj in objects if obj.startswith(measure)]
        if len(matches) != 1 or person.offset >= transfer.offset:
            return
        introduction, reference = matches[0]
        uses = [(s, purpose) for s, obj, who, purpose in purposes
                if who == pronoun and obj.endswith(reference[1:]) and s.offset < transfer.offset]
        yield cls(role, reference, tuple(p for _,p in uses),
                  (introduction, person, transfer, *(s for s,_ in uses)))

    def asks(self, line):
        if not line.endswith('？') or not line.startswith(('这', '那')):
            return False
        if not line[1:].startswith(self.reference):
            return False
        remainder = line[len(self.reference)+1:-1].removeprefix('后来')
        predicates = remainder.removeprefix('是').split('还是')
        if len(predicates) == 1:
            if not predicates[0].endswith('吗'):
                return False
            predicates[0] = predicates[0][:-1]
        roles = set()
        for part in predicates:
            part = part.rstrip('，,').removesuffix('了')
            if part.startswith(self.role):
                if part[len(self.role):].removeprefix('就').removeprefix('那么') != '收下':
                    return False
                roles.add('acceptance')
            elif part.removeprefix('拿去') in self.uses:
                roles.add('purpose')
            else:
                return False
        return len(roles) == len(predicates)


def distributions(text):
    # A distributive quantifier licenses a count per participant, not
    # shared identity. Compare the classifier, not another nearby number.
    if '各' not in text:
        return
    for clause in assertions([outside_quotes(text)]):
        _, each, amount = clause.partition('各')
        if not each:
            continue
        _, one, obj = amount.partition('一')
        if one and len(obj) > 1 and '同一' + obj[0] not in text:
            yield obj[0]


def directives(messages):
    for message in messages:
        if '别' not in message:
            continue
        for source in sayings(message):
            for clause in _clauses(source.literal.rstrip('。！!')):
                _, negative, action = clause.partition('别')
                if negative and len(action) > 1:
                    yield source, action


def lost_scope(line, restrictions):
    if not restrictions or '别' not in line:
        return False
    for clause in _clauses(outside_quotes(line).rstrip('。！？!?吗呢')):
        _, negative, action = clause.partition('别')
        if not negative or not action:
            continue
        if any(act == action for _, act in restrictions):
            continue
        for source, act in restrictions:
            if act.endswith(action) and len(act) > len(action):
                return True
    return False


@dataclass(frozen=True)
class Relative:
    """Argument continuity between an event and a relative clause.

    Separate the object of a current feeling from the feeling itself.
    A speaker's interpretation of an iterative as a surplus is a weaker
    link than identity. It may identify the issue, not establish quantity.
    """
    origin: object
    actor: str
    modifier: str
    action: str
    patient: str
    adjunct: str
    antecedent: object = None

    @classmethod
    def derive(cls, sources):
        previous = None
        for s in sources:
            if s.origin != 'current':
                continue
            # A different governor in an earlier clause may lower
            # the proof to a topic. It never certifies a new event.
            if set(s.limits) - {'涉及他人', '否定'} or _FRAME.search(s.text):
                previous = None
                continue
            parts = tuple(_clauses(s.text.rstrip('。！!')))
            c = parts[-1]
            before, aspect, obj = c.partition('了')
            if '的' in obj or not obj.isalpha():
                previous = s if len(parts) == 1 else None
                continue
            # The subject must be explicit on this predicate. The
            # previous sentence may locate it but cannot supply its act.
            if (aspect and before.startswith(('我', '她', '他')) and len(obj) >= 2
                    and '了' not in obj
                    and (len(parts) == 1 or before[0] in ('他', '她'))):
                subject = before[0]
                ant = previous if subject != '我' else None
                if subject == '我' or (ant and subject in ant.text and ant.text.count(subject) == 1):
                    tokens = words(c)
                    predicate = next((w for w,t in reversed(tokens) if t == b'Verb'), '')
                    if predicate and before.endswith(predicate):
                        rest = before[1:-len(predicate)]
                        modifier = rest[:1] if rest.startswith(('又', '多')) else ''
                        adjunct = rest[len(modifier):]
                        if adjunct in ('', '跟我', '向我') and not UNCERTAIN.search(rest):
                            yield cls(s, subject, modifier, predicate, obj, adjunct, ant)
            previous = s if len(parts) == 1 else None

    def bind(self, topic):
        # Keep the entire classifier and patient. Neither a common noun
        # suffix nor a shared recipient is proof of object identity.
        action, rel, obj = topic.rpartition('的')
        if not rel or not obj.startswith(('这', '那')) or not action.endswith(self.action):
            return
        if not obj[1:] or obj[1:] != self.patient.removeprefix('一'):
            return
        if obj[1].isnumeric() or len(obj) < 3:
            return
        agent = action[:-len(self.action)]
        if self.adjunct:
            agent = agent.removesuffix(self.adjunct.replace('我', '你'))
        scope = agent[-1:] if agent.endswith(('又', '多')) else ''
        if scope:
            agent = agent[:-1]
        if scope != self.modifier and (self.modifier, scope) != ('又', '多'):
            return
        if self.actor == '我':
            if agent != '你':
                return
        elif agent != self.actor:
            # A resumed name inside a possessive is only a candidate.
            # Never deliver it as an identified agent.
            if (not agent.startswith(('那', '这')) or len(agent) < 2
                    or not self.antecedent.text.startswith(agent)):
                return
            return 'topic'
        return ('full' if scope == self.modifier and not self.adjunct
                and self.actor == '我' and not self.origin.limits
                and re.fullmatch(CLASSIFIER, obj[1]) else 'topic')


def owns_literal(before, after):
    *_, lead = _clauses(before)
    report = _REPORT.search(lead)
    if report and report.end() == len(lead) and report[0].startswith('说成'):
        prefix = lead[:report.start()]
        return (prefix.startswith('我') and not _FRAME.search(prefix)
                and not UNCERTAIN.search(prefix))
    # A focused subject in the retrospective 是…的 construction must
    # own the whole predicate. A topic or intention alone is insufficient.
    if not after.startswith('是我'):
        return False
    predicate = next(_clauses(after)).rstrip('。！!；;')
    verb = predicate[2:-1].removeprefix('自己')
    return predicate.endswith('的') and bool(verb) and verb.isalpha() and not UNCERTAIN.search(verb)


def queried_states(text):
    if '?' not in text and '？' not in text:
        return
    for line in discourse(text):
        if line.endswith(('?', '？')):
            clause = line[:-1].removesuffix('吗')
            state = Experience.resolve(clause)
            if state and state.predicate and (state.closed() or clause.startswith(('我有点', '我有些'))):
                yield state.predicate


def perspective_predicate(line):
    """Verify the two sides of a role substitution as a single act.
    It cannot license facts about the other person or a second reaction.
    """
    if not line.endswith('。') or outside_quotes(line) != line:
        return False
    pieces = tuple(_clauses(line[:-1]))
    if len(pieces) != 2 or pieces[0] != '我要是你':
        return False
    degree, also, predicate = pieces[1].partition('也')
    if degree not in ('', '这会儿', '现在') or not also or not predicate.startswith(('得', '会')):
        return False
    state = predicate[1:]
    if not state.isalpha() or len(state) < 2 or UNCERTAIN.search(state):
        return False
    return state


def shared_perspective(line, sources):
    state = perspective_predicate(line)
    if not state:
        return False
    matches = []
    for source in sources:
        if source.origin != 'current' or source.limits or _FRAME.search(source.text):
            continue
        utterance = source.text.rstrip('。！!')
        experience = Experience.resolve(utterance)
        if (experience and not experience.beneficiary and experience.predicate == state
                and (experience.closed() or utterance in ('我有点'+state, '我有些'+state))
                and not set(state).intersection('我你他她')):
            matches.append(source)
    return len(matches) == 1


def has_recipient(text):
    return ('他' in text or '她' in text) and ('跟我' in text or '向我' in text)


def relative_claim(line, current):
    if outside_quotes(line) != line or not line.endswith('。'):
        return False
    parts = tuple(_clauses(line[:-1]))
    if len(parts) != 2:
        return False
    topic, body = parts
    actor, _, patient = topic.rpartition('的')
    # A third-party name or pronoun remains unproved even for a
    # plausible match. Never treat topical continuity as ownership.
    state = Experience.resolve(body)
    return (actor.startswith(('这', '那', '他', '她')) and patient.startswith(('这', '那'))
            and len(patient) >= 3 and patient[1:] in current and state and state.closed())


def relative_reaction(line, events):
    if not events or not line.endswith('。') or outside_quotes(line) != line:
        return
    parts = tuple(_clauses(line[:-1]))
    if len(parts) != 2:
        return
    topic, reaction = parts
    state = Experience.resolve(reaction)
    if not state or not state.closed() or state.beneficiary:
        return
    proofs = [proof for event in events if (proof := event.bind(topic))]
    if len(proofs) == 1:
        return line if proofs[0] == 'full' else reaction + '。'

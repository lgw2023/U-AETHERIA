"""Relations in one already admitted conversation. No storage or retrieval.

A term may be available as text, attributed to a speaker, or predicated of
an event. These are different obligations even for the same character span.
"""
from dataclasses import dataclass

from .lexical import words
from .progress_event import DAYS, INTENT, UNCERTAIN
from .expression import discourse
from .response_units import _clauses, Exchange, reading_object
from .meaning import _FRAME
from .speech import outside_quotes
from .utterance import Projection
from .wording_review import _QUOTED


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
    quotes: tuple
    current: str
    temporal: tuple

    @classmethod
    def build(cls, text, archive):
        rows = [r for turn in archive.get('turns', ()) for r in turn['entries']]
        # Restrict retrospective interpretation to the actual assistant
        # channel. A user supplying a term, even verbatim, is not a receipt.
        addressed = tuple(clause.partition('你说的')[2].strip('“”「」')
                          for clause in assertions([text]) if '你说的' in clause)
        report = _QUOTED.search(text) and '说' in text and '我' in text
        recent = [r for turn in archive.get('turns', ())[-2:] for r in turn['entries']]
        temporal = tuple(intervals(recent))
        if temporal:
            temporal += tuple(intervals([dict(role='user', text=text)]))
        if not (temporal or report or addressed or ('我' in text and '知道' in text)
                or any(r['role'] == 'user' and '你说的' in r['text'] for r in rows)):
            return
        delivered = tuple(s for r in rows if r['role'] == 'assistant'
                          for s in discourse(r['text']) if not _FRAME.search(outside_quotes(s)))
        return cls(addressed, delivered, tuple(sayings(text)), text, temporal)

    def unsupported(self, line):
        for clause in _clauses(line.rstrip('。！!')):
            # The gloss must attach to the same assertion as the term.
            # A similar adjective elsewhere is insufficient.
            lead, speech, rest = outside_quotes(clause).partition('我说的')
            if not speech:
                continue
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

    def check(self, result):
        if any(self.unsupported(line) for line in discourse(result.text)):
            return Projection('我不确定当时的原话。', result.spoken)
        for line in discourse(result.text):
            if any(edge.conflicts(outside_quotes(line), self.temporal) for edge in self.temporal):
                from .sharing_review import SharingReview, _QUALIFIER
                prefix = result.text[:result.text.index(line)]
                if (not prefix.endswith('。') or _QUALIFIER.search(prefix)
                        or SharingReview._reversal(result.spoken or result.text)):
                    prefix = ''
                return Projection(prefix or '我不确定。', result.spoken)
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
        return '别' in context and not _FRAME.search(context) and not INTENT.search(context)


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
                    or any(t in ('我','你','他','她') for t,_ in focus[:-2])):
                continue
            tokens = words(''.join(w for w,_ in focus[-2:]) + verb)[:-1]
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
            if actor == '我' and self.status == 'owner':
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
                        yield Interval(turn, verb, '', 'owner')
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

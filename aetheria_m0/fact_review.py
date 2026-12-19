"""Bounded, local review of answers about past actions. No database or network access."""
from dataclasses import dataclass
from typing import Literal
import re

from .evidence_verifier import CompactReview, GroundedReview, NamedReview
from .speech import outside_quotes
from .utterance import Projection, fields
from .progress_event import lookup, visible_phases, MOTIVE, ABSENCE, OCCASION_PREFIX
from .wording_review import WordingReview, appreciation, direct_feedback, disputed, feedback, quoted_attitude, wording_review
from .turn_sources import TurnSources
from .relation_review import Relations
from .event_links import links, constrain
from .sharing_review import _NEG, _REPAIR, SharingReview, _STORAGE, motive_review, sharing_review, sharing_statement


# Match a *short* prospective phrase. Keep its surface form, not surrounding
# names or objects. Do not treat an embedded question as reported evidence.
_PLAN = re.compile(
    r"(?<!昨)(?<!昨天)(?<!上个)(?P<phrase>(?:打算|计划|改天|回头|等会儿?|一会儿|稍后|下班|下周[一二三四五六日]?"
    r"|明[天早晚]|周末|今晚|晚上|晚点|待会儿?)(?:再|会|要|去|接着|一起|就){0,2}"
    r"(?P<verb>[\u4e00-\u9fff]{1,4}))(?=[，。！、；”」’\",.!;\s]|$)")
_QUOTE = re.compile(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"')
_QUERY = re.compile(r"[？?]|[吗么呢][。！]?$|对吧|有没有|了没")
_MODAL = re.compile(r"如果|假如|假设|要是|万一|比如|比方|举例|换你|你会怎么|帮我|写一|翻译|怎么说|怎么办")
_NAME = re.compile(r"(?:小|老|阿)[\u4e00-\u9fff](?=说|回|昨|今|已|刚|还|没|有|也|到底|在|明|确认|会|亲自)")
_DUTY = re.compile(r"我只负责([\u4e00-\u9fff]{1,6})(?=[，。！；,;!\s]|$)")
_DO = re.compile(r"我(?:到底|后来|真的)?(?:有没有|是否)([\u4e00-\u9fff]{1,4}?)(?:过|了)?[呢吗？?。]*$")
_PROMISE = re.compile(r"(?:答应|承诺)(?:了)?(?:帮忙|去)?([\u4e00-\u9fff]{1,4}?)了?(?=[，。！；,;!\s]|$)")
_HEDGE = re.compile(r"没(?:有)?(?:任何|明确|直接)?(?:消息|原话|人|信息|记录|说法|反馈|回复|答复|迹象)|"
                    r"不(?:能|好|清楚|一定|知道|代表|等于|证明|确定|见得|说明)|未必|没有.{0,5}依据|没有.{0,5}证据|没找到|没有.{1,7}的(?:消息|记录|说法)|说没说|未提|不足以|不表示|不能据此|难说|会不会|没法|无法|"
                    r"看不出|说不[准清]|可能|也许|哪怕|假如|如果|断定不了|没说|没有说|没提|没看到|误以为|不敢|并非|不是说")
_SPLIT = re.compile(r"[，,。！？!?；;：:\n]|——|但是|不过|却|但")


def _verbs(verb):
    # Only this narrow equivalence is supported, not general synonym resolution.
    return ('读', '阅读', '看') if verb in ('读', '阅读') else (verb,)


def _forms(verb):
    for word in _verbs(verb):
        yield word
        if len(word) >= 2:
            yield word[0] + '过' + word[1:]


def _asks_about(question, verb):
    for word in _forms(verb):
        if (any(word + suffix in question for suffix in ('过', '了', '没', '完', '好'))
                or any(prefix + word in question for prefix in ('没', '没有', '是否', '已经', '有没有'))
                or ('过' in word and word in question)):
            return True
    return False


def _other_account(statement, verb, actor):
    for clause in _SPLIT.split(statement):
        names = set(_NAME.findall(clause))
        if actor and len(names) == 1 and actor not in names and not re.search(r'说|告诉|转述|转告', clause):
            continue
        if not any(word in clause for word in _forms(verb)):
            continue
        if _QUERY.search(clause) or "谁" in clause:
            continue
        # Suggestions are not executions. Retain clauses containing actual
        # progress or a denial even if they also mention a proposal.
        if (re.search(r'提议|建议|打算|愿意|想让|希望|计划', clause)
                and not re.search(r'过|了|没|未|已经|之前|昨晚', clause)):
            continue
        return True
    return False


@dataclass(frozen=True)
class Review:
    phrase: str
    verb: str
    kind: Literal['plan', 'duty', 'promise'] = 'plan'

    def apply(self, draft):
        """Keep the entire original answer unless it asserts an unsupported outcome."""
        words = '|'.join(map(re.escape, _forms(self.verb)))
        assertion = re.compile(
            rf'(?:没(?:有)?|尚未|还未|从未|并未|未曾|已经|早就|已经开始|还没开始)(?:再|去|亲自|开始)?(?:{words})'
            rf'|(?:{words})(?:过|了|完了|好了|(?:出来?)?还没有)')
        prefix = ''
        for sentence in re.split(r'(?<=[。！？!?；;\n])', draft):
            plain = _QUOTE.sub('', sentence)
            if not _QUERY.search(plain) and self._unsupported(plain, assertion):
                if self.kind == 'duty':
                    return prefix + f'你说的是负责{self.phrase}，有没有{self.verb}我还不清楚。'
                if self.kind == 'promise':
                    return prefix + f'答应{self.verb}是一回事，实际进展我还不知道。'
                return prefix + f'光凭“{self.phrase}”，还说不准之前有没有{self.verb}过。'
            prefix += sentence
        return draft

    def _unsupported(self, sentence, assertion):
        if re.fullmatch(r'\s*(?:对|是|是的|没错|确实|当然|还没有|没有)[。！!]*\s*', sentence):
            return self.kind == 'plan'
        if self.kind == 'plan' and re.match(r'^\s*(?:是的|对|没错)[，,]', sentence):
            return True
        previous = ''
        for clause in _SPLIT.split(sentence):
            subject = clause
            if not re.search(r'你|您|他|她', clause) and not _NAME.search(clause):
                subject = previous
            previous = clause
            if not assertion.search(clause) or _HEDGE.search(clause):
                continue
            if self.kind == 'duty' and not re.search(r'你|您', subject):
                continue
            if self.kind == 'promise' and re.search(r'答应|承诺|愿意', clause):
                continue
            if any(word + '没' + word in clause for word in _verbs(self.verb)):
                continue
            if re.search(r'过没有|过没|没.{1,6}过也|没.{1,6}还是|有没有|没.{1,5}过与否', clause):
                continue
            return True
        return False


@dataclass(frozen=True)
class PhaseReview:
    """Two independent answers. Only the admitted author can own the event."""
    phases: tuple[str, ...]
    sources: tuple[str, ...]
    reverse: bool
    single: bool = False

    def apply(self, draft):
        record = fields(draft, {'purpose', 'absence'})
        answers = {}
        evidence = dict(zip(self.phases, self.sources, strict=True))
        occasion = OCCASION_PREFIX.match(self.sources[0])[0][:-1]
        for phase, pattern in (('purpose', MOTIVE), ('absence', ABSENCE)):
            source = evidence.get(phase)
            if self.single and not source:
                continue
            answer = draft.strip() if self.single else record[phase].strip() if record else ''
            if source:
                # Keep the complete predicate, including obligation, tense
                # and participants. No interpolation into a generated story.
                reason = pattern.fullmatch(source)['reason']
                if self.single:
                    # This is a reason, not a new speaker. Keep the
                    # original modality and do not rewrite embedded roles.
                    if set(reason).intersection('我你'):
                        return '你说过「' + source + '」'
                    if answer in (reason + '。', '因为' + reason + '。'):
                        return answer
                body = answer.rstrip('。！!')
                lead = body.removesuffix(reason).rstrip('，, ')
                event = '想去' if phase == 'purpose' else '没去'
                # Compare the full clause around the predicate, rather
                # than matching the user's name or a bag of its characters.
                # A topicalized edition and a post-verbal object are
                # equivalent only when the entire bound edition matches.
                before, found, after = lead.partition(event)
                if before.startswith((occasion + '，', occasion + ',')):
                    before = before[len(occasion)+1:]
                else:
                    after = after.removeprefix(occasion)
                if (body.endswith(reason) and found and before.startswith('你')
                        and before[1:] in _TIME[phase]
                        and after.lstrip('，, ') in _CAUSE_LINKS):
                    answers[phase] = body + '。'
                elif self.single:
                    prefix = '你当初想去' if phase == 'purpose' else '你后来没去'
                    answers[phase] = prefix + '，是因为' + reason + '。'
                else:
                    answers[phase] = '你说过「' + source + '」'
            else:
                # A missing phase does not establish a negative user
                # statement. Only an epistemic answer belongs in this slot.
                topic = '当初为什么想去' if phase == 'purpose' else '后来为什么没去'
                body = answer.rstrip('。！!')
                question, _, uncertainty = body.replace(',', '，').partition('，')
                question = question.removeprefix('你').removesuffix(occasion)
                if (question == topic and _UNKNOWN.fullmatch(uncertainty)):
                    answers[phase] = body + '。'
                else:
                    answers[phase] = topic + '，我不清楚。'
        order = ('absence', 'purpose') if self.reverse else ('purpose', 'absence')
        return ''.join(answers[k] for k in order if k in answers)


_TIME = {'purpose': ('', '当时', '当初', '原本', '一开始', '那时'),
         'absence': ('', '后来', '当时', '最后', '那天')}
_CAUSE_LINKS = ('', '是', '因为', '是因为', '的原因是')
_UNKNOWN = re.compile(r'我(?:现在|这边|还|暂时)?(?:不清楚|不知道|不确定|说不准|说不清楚|没法确认)')


@dataclass(frozen=True)
class DeliveryReview:
    content: object
    sources: TurnSources | None = None
    bindings: tuple = ()
    relations: Relations | None = None

    def guidance(self):
        """Only send a bounded task and positions to the local text worker.
        No copied speech, private IDs or model-supplied routing decisions.
        """
        if isinstance(self.content, PhaseReview):
            if self.content.single:
                return dict(mode='phase', phase=self.content.phases[0])
            return dict(mode='phases', phases=list(self.content.phases))
        if isinstance(self.content, WordingReview):
            return dict(mode='verify', targets=list(self.content.targets),
                        feedback=feedback(self.content.question),
                        **({"reference": self.content.reference} if self.content.reference else {}))
        if isinstance(self.content, SharingReview):
            if self.content.dialogue:
                return dict(mode='feedback', anchor=self.content.anchor, dialogue=True)
            if self.content.reacting:
                hint = self.content.rationale
                return dict(mode='feedback', anchor=self.content.anchor,
                            **({'rationale': hint.index} if hint else {}))
            if self.content.occasion:
                return dict(mode='share', occasion=True)
            return dict(mode='share', scopes=self.sources.hints()) if self.sources else dict(mode='share')
        if (self.bindings or self.relations) and not self.content:
            return {}
        return dict(mode='other')

    def apply(self, draft):
        return self.project(draft).text

    def project(self, draft):
        result = self._project(draft)
        if self.relations:
            def independent(text):
                return (isinstance(self.content, SharingReview)
                        and self.content._separable(text, '') and self._project(text).text == text)
            result = self.relations.check(result, independent)
        return constrain(result, self.bindings) if self.bindings else result

    def _project(self, draft):
        if isinstance(self.content, SharingReview):
            result = self.content.project(draft, self.sources)
            delivered = self._read_only(result.text)
            # No sub-review may turn a literal or a character's line into
            # an unfinished assertion. Keep only whole outer utterances.
            if delivered and not outside_quotes(delivered):
                from .expression import discourse
                delivered = ''.join(discourse(delivered)).strip() or '嗯。'
            return Projection(delivered, result.spoken)
        result = self.content.apply(draft) if self.content else draft
        return Projection(self._read_only(result), draft if (self.bindings or self.relations) and not self.content else None)

    @staticmethod
    def _read_only(result, *, implicit=False):
        # Chat generation has no write capability. A retrieval receipt
        # authorizes reading a version, never confirms a mutation.
        if not implicit and not _STORAGE.search(result):
            return result
        prefix = []
        for sentence in re.split(r'(?<=[。！？!?；;])', result):
            if _STORAGE.search(sentence) or (implicit and any(
                    _STORAGE.match("我" + clause.lstrip()) for clause in _SPLIT.split(sentence))):
                break
            prefix.append(sentence)
        else:
            return result
        kept = ''.join(prefix).strip()
        if kept.endswith(('；', ';')):
            kept = kept[:-1] + '。'
        return kept or '我没有操作记忆。'


@dataclass(frozen=True)
class OpenOccasion:
    """An empty view cannot establish what the other person never said."""
    topic: str

    def apply(self, draft):
        sentences = re.split(r'(?<=[。！？!?])', draft.strip())
        # Resolve a question against the user's topic, not against a
        # hidden list of candidates. Keep abstention and clarification
        # independent, including when a denial precedes the question.
        for sentence in sentences:
            # A speech introduction can be removed only if it carries
            # no presupposition, condition, competing topic or denial.
            sentence = re.sub(r'^(?:我)?(?:想|想先)?(?:确认|问)(?:一下)?(?:，|——)', '', sentence)
            m = re.fullmatch(r'(?:你)?(?:能|方便)?(?:说|指|问)(?:的)?是?哪(?:一)?(?:次|场|回|件事)'
                             r'(?P<topic>[一-鿿]*?)(?:呢|呀|吗)?[？?]', sentence)
            if self.topic and sentence.rstrip('？?') in ('哪场' + self.topic, '哪次' + self.topic) and sentence.endswith(('？', '?')):
                return sentence
            if m and m['topic'] in ('', '出行', '的安排', self.topic):
                return sentence
        # Keep the original epistemic answer, without statements about
        # whether the user ever mentioned something.
        for clause in re.split('[，,。！!]', draft):
            if _UNKNOWN.fullmatch(clause):
                return clause + '。'
            if re.fullmatch(r'我(?:不清楚|不知道|记不清|不确定|没记清)你(?:说|指|问)的是哪(?:一)?[次场回]', clause):
                return clause + '。'
        return '我不确定。'


class ChatDelivery(NamedReview):
    def project(self, raw):
        # Validate every part first. Only then apply the existing read-only
        # delivery policy, including when the narrator omits the subject.
        result = super().project(raw)
        if not self.semantic_roles or not result.text:
            return result
        text = DeliveryReview._read_only(result.text, implicit=True)
        if self.limit and len(text) > self.limit:
            return Projection("")
        return Projection(text, result.spoken if result.text.startswith(text) else None)


def plan_review(text, archive):
    # Select by witnessed request format even after an opt-out or cold restart.
    if "grounding" in archive:
        reviews = {r.schema: r for r in (GroundedReview, CompactReview, ChatDelivery)}
        cls = reviews.get(archive["grounding"]["schema"])
        if cls is None:
            raise ValueError("unknown_grounding")
        return cls(text, archive)
    phases = visible_phases(text, archive)
    if phases:
        return DeliveryReview(PhaseReview(phases, tuple(m['content'] for m in archive['memory']),
                                          text.find('没去') < text.find('想去')))
    single = visible_phases(text, archive, single=True)
    if single:
        return DeliveryReview(PhaseReview(single, (archive['memory'][0]['content'],), False, single=True))
    if len(text) <= 150 and not any(archive.get(k) for k in ('turns', 'memory', 'persona')):
        query = lookup(text)
        if (query and query.field == 'occasion' and not query.season and not query.anchor
                and query.phase in ('purpose', 'absence')):
            return DeliveryReview(OpenOccasion(query.cue))
    check = _content_review(text, archive)
    # A wording challenge with no named historical target still passes
    # ordinary conversation through. Apply the same event constraints.
    conversational = not check or isinstance(check, SharingReview) or (
        isinstance(check, WordingReview) and not check.targets)
    sharing = isinstance(check, SharingReview) and not (check.reacting or check.occasion) and check.current_topic
    sources = None
    if sharing or (conversational and '给' in text and '一' in text and archive.get('turns')):
        sources = TurnSources.build(text, archive, negative=_NEG, conditional=_MODAL,
                                    question=_QUERY, repair=_REPAIR)
    relations = Relations.build(text, archive, sources) if conversational else None
    bindings = tuple(links(text, archive)) if conversational else ()
    if sharing:
        return DeliveryReview(check, sources, bindings, relations)
    if bindings or relations or check or (len(text) <= 420 and re.search(r'记住|记下|保存|遗忘|忘掉|删除|停止使用|撤回|更正', text)):
        return DeliveryReview(check, bindings=bindings, relations=relations)
    return None


def _content_review(text, archive):
    """Consult only admitted owner statements. Assistant turns never settle facts."""
    # Resolve the enclosing act before interpreting the quotation.
    # A separate question keeps its normal fact or speech review.
    if (direct_feedback(text) or appreciation(text)) and not _QUERY.search(_QUOTE.sub('', text)):
        return sharing_review(text, archive)
    if disputed(text):
        return wording_review(archive, text)
    if not _QUERY.search(text):
        return sharing_review(text, archive)
    check = _question_review(text, archive)
    if check is None and feedback(text):
        return sharing_review(text, archive)
    return check or quoted_attitude(text, archive)


def _question_review(text, archive):
    # A declarative update may contain an embedded question or end in
    # an invitation. Don't displace a separate factual query in the text.
    statement = sharing_statement(text)
    if statement != text and not _QUERY.search(statement):
        return sharing_review(statement, archive)
    if len(text) > 420 or _MODAL.search(text):
        return None
    if motive := motive_review(text, archive):
        return motive
    # Keep declarative clauses before the final question. For tag questions
    # the assertion being challenged belongs to the question, not the evidence.
    parts = re.split(r'(?<=[。！？!?；\n])', text.rstrip('。！？!?\n'))
    if not parts:
        return None
    tail = parts[-1]
    split = max(tail.rfind('，'), tail.rfind(','))
    if split >= 0 and not re.fullmatch(r'(?:对|是|没错|没错的)[吧吗么]?', tail[split+1:]):
        tail = tail[split+1:]
    if not tail:
        return None
    earlier = text[:text.rfind(tail)]
    users = [entry['text'] for turn in archive.get('turns', ()) for entry in turn['entries']
             if entry['role'] == 'user']
    memories = [item['content'] for item in archive.get('memory', ())]
    # Do not silently bridge unrelated topics or combine distant occasions.
    sources = [*users, earlier]
    if asked := _DO.search(tail):
        duty = [m[1] for s in sources[-3:] for m in _DUTY.finditer(s)]
        if (len(duty) == 1 and not any(asked[1] in m for m in memories)
                and not any('我' in c and asked[1] in c and not _QUERY.search(c)
                            for s in sources for c in re.split(r'[。，？！,?!]', s))):
            return Review(duty[0], asked[1], 'duty')

    # A direct question about who executed a promised action. Do not
    # resolve the actor from the subject of the promise.
    promises = list(_PROMISE.finditer(earlier))
    if len(promises) == 1 and '谁' in tail:
        promise = promises[0]
        verb = promise[1]
        rest = earlier[:promise.start()] + earlier[promise.end():]
        if (verb in tail and '答应' not in tail and '承诺' not in tail
                and not any(_other_account(s, verb, None) for s in [*users, rest, *memories])):
            return Review(promise[0], verb, 'promise')

    candidates = []
    for index in range(max(0, len(sources) - 2), len(sources)):
        source = sources[index]
        if _MODAL.search(source):
            continue
        for match in _PLAN.finditer(source):
            verb = match['verb']
            if re.search(r'过|了|完|没|着|吗|呢|不|的|好|未', verb) or not _asks_about(tail, verb):
                continue
            candidates.append((index, match))
    if len({match['phrase'] for _, match in candidates}) != 1:
        return None
    index, match = candidates[-1]
    speakers = set(_NAME.findall(sources[index][:match.start()]))
    asked = set(_NAME.findall(tail))
    if len(asked) > 1 or (asked and speakers and not asked.intersection(speakers)):
        return None
    actor = next(iter(asked or speakers)) if len(asked or speakers) == 1 else None

    # Repetition of an identical plan does not establish completion.
    def exclude_repeat(m):
        return '' if m['phrase'] == match['phrase'] else m[0]

    sources = [_PLAN.sub(exclude_repeat, s) for s in sources]
    if any(_other_account(s, match['verb'], actor) for s in sources + memories):
        return None
    return Review(match['phrase'], match['verb'])

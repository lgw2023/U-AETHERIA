"""Conservative local review for short personal updates, using only admitted text."""
from dataclasses import dataclass
import re
import json

from .authored_basis import Basis
from .evidence_graph import Evidence
from .response_units import Exchange, Experience, choice_unit, independent_units, reaction_unit
from .response_scope import Rationale, Stimulus, dependent_assessment, independent_response, textual_stimulus
from .expression import (
    DramaticClause, Play, imagined_object, quoted_reaction, counted_interest, elicited_reaction, independent_intention, opinion_on_line,
    requested_preference, direct_pair, stage_direction, addresses_character, alternatives, described_object, dialogue_parts, event_interest,
    event_response, exchange, named_choice, stance, discourse, role_slot, curiosity_object,
)
from .meaning import _FRAME, _OBSERVATION, _AFFECT, _FEELING, present_feeling
from .speech import outside_quotes
from .progress_event import MOTIVE, ABSENCE
from .utterance import Projection, fields
from .wording_review import (
    _ATTRIBUTED, _QUALIFIER, _QUOTED, _REPORT, approved_reference, conflicting_quote,
    feedback, resumed_sharing, supported,
)


_SENSORY = re.compile(r'(?:看|瞥|望|瞧|打量|盯|听|闻|尝|感受|观察|注意)(?:见|到|过|了|着|清|遍|向|进|出|一)')
_MEMORY_VERBS = ('保存', '记住', '记下', '存好', '删除', '忘掉', '撤回')
_ENDORSEMENT = re.compile(r'你(?:能|也|还|挺|很|真|居然|这么|这么地)?(?:喜欢|欣赏|认同|接受|赞同)')
_CURIOSITY = re.compile(
    r'我(?:就|也)?(?:只是|是|有点|挺)?(?:想知道|好奇)([^，,。！!？?]{2,26})[。！!]?')
_WORDING = r'(?:这|那)(?:个|句|段|种|几个|一)?(?:说法|话|字|表达|比喻|词|形容|问题|句子)'
_RESPONSE = re.compile(
    rf'(?:(?P<quote>“[^”]+”|「[^」]+」|‘[^’]+’|"[^"]+")(?:{_WORDING})?[，,]?{_ENDORSEMENT.pattern}'
    rf'|{_ENDORSEMENT.pattern}{_WORDING})'
    r'(?:就(?:好|行)|我就(?:很)?(?:高兴|开心))[。！!]?')
_DURATION = re.compile(r'[零〇半一二两三四五六七八九十百千0-9]+(?:个)?(?:小时|分钟|个月|星期|礼拜|天|晚|周|月|年)')
_STORAGE = re.compile(
    r'(?:我(?:已经|会|可|都|替你|帮你|刚才|就|给你|一直|永远)*|已经(?:帮你|替你|给你)?)'
    r'(?:记(?:下来|下|住|好了)|保存|更正|停止使用|删除|撤回|存好|存下|记录|写进|放进记忆)|我会(?:一直|永远)?记得')
_PROPERTY = re.compile(r'(?:是|用)?([一-鿿]{2,5})(?:做|制)?的$')
_ASSESSMENT = re.compile(r'^(?:倒是|确实|肯定|还|可)?(?:比|挺|特别|蛮|很|真够|相当|太)')

_PERSONAL = re.compile(
    r'^(?:今|昨|前)天我[^，,。！？]{1,12}了|其实|就看|就听|这次|这回|上次|上回|那次|那回|当时|后来|又去|再去|路过|经过|第一次|终于|总算|'
    r'(?:半路|中途|顺路|绕[道去]|特意|拐去|临时)|我(?:站|停|坐|走|留|收|取|放|买|带|也|又|还|就|把|只|没|在|去|刚|今天|当时|有点|觉得|因为)|以前|当年|从前|旧[一-鿿]')
_SKIP = re.compile(
    r'[?？]|[吗呢][。！!]?\s*$|怎么办|怎么做|你觉得|你说说|帮我|给我|建议我|分析|写一|翻译|'
    r'换你|假如|假设|要是|如果|比如|请你|记得|还记|记住|忘掉|提醒|暂停|推荐|解释一下')
_PAST = re.compile(r'上(?:一)?[次回]|那时候|以前|原来|当初|从前|一直|第一次|之前')
_CAUSE = re.compile(r'因为|为了|之所以|难怪|才让你|是想|是要|是怕|图的|出于|好让|舍不得才|所以你')
# Concrete manner, perception, or an extra completed step. Match the
# asserted action locally, not an arbitrary noun elsewhere in the archive.
_DETAIL = re.compile(
    r'(?:推|拉|敲|拧|打开|关|跨|踏|迈|走|伸|摸|拿|掏|举|放|坐|拍|翻|收|拆|摆|搬|整理|收拾)'
    r'(?:开|上|下|住|起|进|出|过|回|好|完|到|着|了|一|门|手|脚|头|身)|'
    + _SENSORY.pattern + '|'
    r'想起|回想|忍不住|耗人|没人|再也|自然(?:也|就)|了(?:那|这)么久|最后一[一-鿿]|'
    r'改(?:了|过)?主意|归了?位|老样子|一如既往|跟以前一样')
_TOTAL = re.compile(r'(?:全(?:部)?|都|一切)[^，。？！?]{1,8}了')
_MILESTONE = re.compile(r'(?:总算|终于)(?:把)?([一-鿿]{1,8}?)(?:了|啦)?$')
_CHOICE = re.compile(r'我(?:现在|此刻|目前)?(?:仍然|依然|还是|倒是)?(?:更|会|更愿意|很|挺|也)?'
                     r'(?:选|喜欢|倾向|偏向|想)([^你他她。？]{1,20})')
_SELF = re.compile(r'我(?:差点|险些|都跟着|也跟着|自己|也|倒|还|听|挺|有点|有些|很|好|真|觉得|喜欢|会|想|更|对|不)')
_NEG = re.compile(r'没(?:有)?|不(?!舍)|并非|不是|从未|不曾|不会|不太|不怎么|并不')
_UNRELIABLE = re.compile(r'[？?]|[吗呢]$|如果|假如|猜|可能|也许|没说|说不准|听说|据说|[他她你]|说[过的：“]|[“”「」"]')
_SEPARATOR = re.compile(r'[，,。；;！!\n]')
_END = re.compile(r'[^。！？!?；;\n]+[。！？!?；;\n]*')
_OPEN = re.compile(r'(?:什么|怎么|怎样|哪|如何|有没有|有没|呢|吗)[^，,。]{0,12}[？?]$')
_QUOTED_REACTION = re.compile(
    r'“([^”]{1,12})”这(?:个|几个|[一二两三四五六七八九十]个)?(?:字|词|句子|说法)[，,]听着(?:就|真|挺|很|有点)[一-鿿]{1,5}[。！!]?')
_QUESTION_HEAD = re.compile(
    r'(?P<subject>[一-鿿]{0,10}?)(?:是?什么样(?:子|的)?|是什么|怎么样|如何|感觉怎样|感觉怎么样|后来呢)')
# A yes/no question can put the entire event in doubt. Temporal adjuncts,
# repetition and leading degree modifiers place facts outside that focus.
_RELATIVE = re.compile(
    r'(?:跟|和|像|比)?你?((?:原来|上一次|上次|上回|那次|以前|之前|当时|从前)[一-鿿]{1,12}?)的'
    r'(?=一[样致]|那|这|[一-鿿]{1,10}(?:吗|么|呢|[？?]))')
_POLAR = re.compile(r'(?:吗|(?<!什)么|有没有[^？?]*|是否[^？?]*|([一-鿿])不\1[^？?]*|([一-鿿])没\2[^？?]*)[？?]$')
_PREMISE = re.compile(
    r'上(?:一)?[次回]|那[次回]|第一次|还是|又|也这么|还这么|依旧|仍然|照旧|终于|肯定|一定|果然|'
    r'难道|对吧|对吗|特别|这么|那么|才|为什么|多久|之后|以后|之前的|完[^？?]{0,4}后|'
    r'(?:的?时候|那一刻|那会儿|[一-鿿]时)(?!间)|还[一-鿿]{1,4}着吗|每(?:次|回)|一直')
_HABIT = re.compile(r'每(?:次|回|天|晚|周)|向来|总是|一向|从来')
_RESULT = re.compile(r'(?<![那这一每几])把.{1,16}(?:[在到进出回给成了着]|完)|'
                     r'石头.{0,6}落(?:了)?地|(?:^|就|才)让你|(?:怕是|看来|想必|多半).{0,8}没少')
_CONCERN = re.compile(r'我(?:有点|有些|挺|很)?担心你(?:会不会|会|太|有点)?([一-鿿]{1,5})[。！!]?')
_INVITATION = re.compile(r'[。！!]你有(?:什么|没有什么)想问(?:我的|我)?[吗呢]?[？?]$')
_INCIDENTAL = re.compile(r'突然|忽然|一下子就|偶遇|偶然|碰巧|碰[上见]|撞见|恰好|正巧')
_CHANGE = re.compile(r'^(?:这下|这回|现在)(?:你)?(?:总算|终于)?(?:可以|能)(?:好好|安[心稳]|放心|[一-鿿]个好)')
_APPRAISAL = re.compile(r'这[一-鿿]{1,4}([一-鿿])得(?:挺|真|很|相当)(?:好|不错|妙|漂亮)[。！!]?')
_GENERIC = re.compile(r'[一-鿿]{1,6}(?:起来|上去|着)(?:总是|总)?有(?:点|种)[一-鿿]{1,8}的感觉[。！!]?')
_REPAIR = re.compile(r'说错|更正|其实是|记错|搞错|不对[，,。]')


# An observed object can anchor a question. The act of looking at it
# cannot establish a state predicated of it, even with a hedge.
_OBSERVED = re.compile(r'(?:[看望瞥瞧]一眼|[看望瞥瞧]了?看)(?:那|这)?([一-鿿]{1,10})$')
_DEGREE_GUESS = re.compile(r'(?:应该|想必|大概|肯定|估计|一定|多半)(?:也|会|还|都)?(?:挺|蛮|特别|很|有点|相当)')
_SCENE = re.compile(r'(?:应该|多半|大概|肯定|一定|估计|说不定)(?:还|会|就|已经|也)?(?:有人|没人|有很多|有不少|有一群|在那)')
_WHEN = re.compile(r'(?:你)?(.{2,16}?)(?:那里|那儿|这里|这儿)?(?:的时候|那会儿)(.+[？?])')
_SYMPATHY = re.compile(r'我(?:这边)?(?:听着)?(?:也|都|真|挺|有点)?替你(?:开心|高兴|骄傲|难过|松了?(?:一|半)?口气)[啊呀。！!]*')


def _unsafe_frame(rest):
    return any(token in rest for token in ('只要', '除非', '假设', '但是', '不过', '才会', '说反了'))


def _neutral_question(clause):
    return bool(not re.search(r'[，,：:；;。！!]', clause)
                and _POLAR.search(clause) and not _PREMISE.search(clause)
                and not _RELATIVE.search(clause)
                and not ('是不是' in clause and _FEELING.search(clause))
                and not _CAUSE.search(clause) and not _HABIT.search(clause))


def _normalize(phrase):
    # Optional aspect/quantity markers do not change what was observed.
    return re.sub(r'([看瞥望瞧])了?一?眼', r'\1一眼', phrase)


def _parts(line):
    for clause in _SEPARATOR.split(line):
        if clause and not _UNRELIABLE.search(clause):
            yield _normalize(clause.replace('我', '').strip())


def _supported(match, clause, evidence):
    word = match[0]
    negative = bool(_NEG.search(clause[:match.start()]))
    for source in evidence:
        if word in source:
            return negative == bool(_NEG.search(source[:source.index(word)]))
    return False


@dataclass(frozen=True)
class SharingReview:
    current: tuple[str, ...]
    previous: tuple[str, ...]
    reacting: bool = False
    endorsed: str | None = None
    personal: tuple[str, ...] = ()
    last_reply: str = ''
    anchor: int | None = None
    single_quote: bool = False
    current_topic: str = ''
    options: tuple[str, ...] = ()
    scene: tuple[str, ...] = ()
    occasion: bool = False
    goal: str = ''
    season: str = ''
    constraint: str = ''
    prompt: str = ''
    rationale: Rationale | None = None

    @property
    def play(self):
        outer = self.current_topic
        if (not self.reacting or not self.last_reply or not self.prompt or not outer
                or _QUALIFIER.search(outer) or _STORAGE.search(outer)
                or _REPORT.search(outer) or _PAST.search(outer)):
            return None
        return Play.resolve(outer, self.scene)

    @property
    def dialogue(self):
        return self.play is not None

    def _character(self, act):
        """A bound, quoted play has its own world, participants and time.
        Validate crossings out of that world. In particular, a character's
        own story is not checked as an update about the user.
        """
        line = act.text[1:-1]
        # A name can itself be a quotation. Resolve each occurrence
        # against an admitted name before interpreting the outer line.
        # All capability checks still see the original text.
        for mention in _QUOTED.finditer(line):
            name = mention[mention.lastindex]
            if not name.isalpha() or not any(name in s for s in self.scene):
                return False
        unquoted = _QUOTED.sub('…', line)
        if (not 1 < len(line) <= 96 or not line.endswith(('。', '！', '？', '!', '?'))
                or outside_quotes(line) != unquoted or _STORAGE.search(line)
                or any(x in line for x in ('昨天', '亲眼', '亲耳', '用户', '说过', '收到'))):
            return False
        # A possible real third party cannot inherit a role from a
        # fictional pair. Neither quoted labels nor a guessed name bind it.
        if set(line).intersection('他她') and ('我' not in line or '你' in line
                or any(set(source).intersection('他她') for source in self.scene)):
            return False
        for part in DramaticClause.split(act):
            clause = part.text
            if part.role == 'ambiguous' or _REPORT.match(clause):
                return False
            if part.role == 'narrative':
                if '你' in line and clause.endswith('我') and _SENSORY.search(clause):
                    if not any(c.endswith('的时候') for c in _SEPARATOR.split(line)):
                        return False
                if set(clause).intersection('他她') and _SENSORY.search(clause):
                    return False
                continue
            # An attributed memory or perception is different from the
            # character's own reminiscence, even as an indirect question.
            if '记得' in clause or '知道' in clause:
                return False
            for detail in _SENSORY.finditer(clause):
                prefix = clause[:detail.start()]
                prospective = prefix.endswith(('怕', '想')) or (
                    prefix.startswith('我') and '能' in prefix and not _PAST.search(prefix))
                if '了' in clause or not prospective:
                    return False
            if part.role == 'addressee':
                rest = clause.partition('你')[2]
                if (any(m.search(clause) for m in (_HABIT, _DURATION))
                        or any(x in clause for x in ('已经', '刚才', '肯定', '一定'))
                        or _FEELING.search(rest) or '把' in rest or '过' in rest):
                    return False
                if _PAST.search(clause) and '着' not in clause:
                    return False
                # A possible duration or degree is not a completed step.
                if '了' in rest and not (_ASSESSMENT.match(rest) or '多久' in rest):
                    return False
        return True

    def _line(self, voice, tail):
        """Keep one self-contained fictional line, never the stage direction.

        Permit only a direct utterance with no surrounding attribution.
        Even in a play, the system cannot confirm a memory action,
        describe a prior observation or assert the listener's state.
        """
        parts = dialogue_parts(voice, _QUOTED, self.scene)
        if not self.dialogue or not parts:
            return None
        rest = voice[parts[-1].end():] + tail
        if (self._reversal(voice + tail) or _unsafe_frame(rest) or _QUALIFIER.match(rest)
                or _NEG.match(rest) or any(not self._valid_line(q[q.lastindex]) for q in parts)):
            return None
        return ''.join(q[0] for q in parts)

    def _valid_line(self, line, *, exchange=False):
        if not line:
            return None
        if (not 1 < len(line) <= 64 or not line.endswith(('。', '！', '？', '!', '?'))
                or outside_quotes(line) != line
                or any(check.search(line) for check in
                       (_STORAGE, _PAST, _REPORT, _HABIT, _CAUSE, _DURATION))
                or any(word in line for word in ('亲眼', '亲耳', '昨天', '刚才', '已经', '肯定', '一定'))
                or (_FEELING.search(line) and '你' in line)):
            return None
        # In a bound two-character exchange, a present offer by the
        # speaker does not entail a transfer by the listener.
        if exchange and re.fullmatch(r'我(?:正)?在把[一-鿿]{1,12}(?:让|留|送)给你。', line) and not set(line[1:-2]).intersection('你我他她了过'):
            return not any(x in line for x in ('看见', '听见', '看到', '听到', '保存', '记住'))
        if exchange and line.endswith(('！', '!')) and '你别' in line:
            address, _, imperative = line[:-1].partition('你别')
            if (address in ('', '喂，', '嘿，') and imperative.isalpha()
                    and not set(imperative).intersection('你他她了过') and not _DETAIL.search(imperative)):
                return True
        if exchange and self._in_character(line):
            return True
        if _RESULT.search(line):
            return False
        for sentence in _END.findall(line):
            if (exchange and sentence.endswith(('？', '?')) and not _DETAIL.search(sentence)
                    and not any(w in sentence for w in ('听见', '看见', '收到', '记得', '知道', '当时'))
                    and all(self._dialogue_role(c) or (
                        c.startswith(('谁', '我')) and c.count('你') == 1
                        and not set(c).intersection('他她') and c.index('你') > 1)
                        for c in _SEPARATOR.split(sentence.rstrip('？?')))):
                continue
            if (exchange and sentence.startswith(('你怎么', '你想', '你愿意')) and sentence.endswith(('？', '?'))
                    and sentence[:-1].isalpha() and not set(sentence[1:]).intersection('你我他她了过')
                    and not _DETAIL.search(sentence)):
                continue
            if any(addresses_character(sentence, source) for source in self.scene):
                if (_DETAIL.search(sentence.partition('，')[0]) or _PAST.search(sentence)
                        or any(w in sentence for w in ('看见', '看到', '听见', '听到', '记得'))):
                    return False
                continue
            if not all(self._dialogue_role(c) or (exchange and stage_direction(c)) for c in _SEPARATOR.split(sentence)):
                return False
        return True

    def _in_character(self, line):
        """Second person within an explicitly requested two-line play.
        Bind the actors to the invitation. No factual testimony, memory,
        third party, completed listener action or real-world perception.
        """
        request = self.current_topic.partition('。')[2]
        if ('你' not in line or not request or not any(s in request for s in ('两', '和', '它们'))
                or set(request).intersection('你我他她') or _DETAIL.search(line)
                or set(line).intersection('他她') or any(w in line for w in (
                    '收到', '知道', '认得', '听见', '看到', '看见', '记得', '记住', '保存',
                    '记下', '说过', '刚刚', '上回', '那天', '曾经', '真的', '当时'))):
            return False
        # A vocative must be a visible name, not an inferred identity.
        clauses = re.split('[，,。！？!?；;——]', line)
        for i, clause in enumerate(clauses):
            if '你' not in clause:
                continue
            if clause.count('你') != 1:
                return False
            left, _, right = clause.partition('你')
            if (not left and right.startswith('就被') and i >= 2
                    and clauses[0] and any(clauses[0] in s for s in self.scene)
                    and clauses[1].endswith('一来') and not set(right).intersection('了过')):
                continue
            if left and (left.endswith(('着', '在')) and right.startswith('的') and '了' not in right
                         or left.endswith('让给') and not right
                         or left.startswith('怪') and right.endswith('呢')):
                continue
            return False
        return True

    @staticmethod
    def _dialogue_role(clause):
        # Inside the requested fictional line the addressee can be an
        # object or possessor. That does not support an event *by* them.
        if '你' not in clause:
            return True
        if clause.endswith(('吧', '吗', '呢')):
            return True
        before, _, after = clause.partition('你')
        if not before or '你' in after or _DETAIL.search(clause):
            return False
        return not after or (after.startswith('的') and before.startswith('我'))

    def _independent_statement(self, sentence, draft):
        """Reconsider a complete present stance after an unrelated rejection.

        A fronted time adjunct belongs to the speaker. Normalize only for
        validation, and deliver the original span. An embedded quote or
        conditional cannot supply the speaker, object or scope boundary.
        """
        text = sentence.strip()
        if not self.reacting or not text.endswith(('。', '！', '!')) or draft.count(text) != 1:
            return False
        outer = outside_quotes(draft)
        before, found, after = outer.partition(text)
        if (not found or not before.rstrip().endswith(('。', '！', '!'))
                or _QUALIFIER.search(outer) or _unsafe_frame(outer)
                or _REPORT.search(_SEPARATOR.split(before.rstrip()[:-1])[-1])
                or _NEG.match(after.lstrip())):
            return False
        body = text[:-1]
        for adverb in ('目前', '此刻', '现在'):
            if body.startswith(adverb):
                body = body[len(adverb):]
                break
        if not body.startswith('我') or not body[1:]:
            return False
        predicate = body[1:].removeprefix('确实')
        stance = '我' + predicate
        if _AFFECT.fullmatch(stance):
            return True
        choice = _CHOICE.fullmatch(stance)
        if not choice or not self._present_choice(stance) or self._unsafe(stance):
            return False
        obj = choice[1].removesuffix('的')
        return (bool(obj) and obj in self.current_topic
                and not any(check.search(body) for check in
                            (_NEG, _DETAIL, _STORAGE, _UNRELIABLE, _CAUSE, _RESULT, _PAST)))

    def _present_choice(self, phrase):
        """An attitude's object may be a proposal, not a completed act.

        Only a whole visible clause can independently support an action
        expression. This does not authorize quoting, attributing or
        treating the proposed action as an observed result.
        """
        choice = _CHOICE.fullmatch(phrase.rstrip('。！!'))
        if not self.reacting or not choice or _PAST.search(phrase):
            return False
        obj = choice[1]
        if any(check.search(obj) for check in (_CAUSE, _REPORT, _HABIT, _RESULT, _QUOTED, _STORAGE)):
            return False
        if not _DETAIL.search(obj):
            return True
        return bool(self.last_reply and self.last_reply.rstrip('。！!').endswith(obj)
                    and not _NEG.search(self.last_reply) and not _QUALIFIER.search(self.last_reply)
                    and not _QUOTED.search(self.last_reply) and not _REPORT.search(self.last_reply)
                    and not _PAST.search(self.last_reply) and self.last_reply.startswith('我')
                    and not any(actor in self.last_reply for actor in '你他她'))

    def _reaction(self, sentence):
        # Extract only a complete first-person affect predicate. Do not
        # carry a premise, a dependent clause, or an ability promise with it.
        if not self.reacting or not self.endorsed or _QUALIFIER.search(sentence):
            return None
        # A dash can introduce an elaboration, just like a new sentence.
        # Keep only the affect, never the premise or an attached explanation.
        initial, dash, _ = sentence.partition('——')
        head, sep, tail = initial.rpartition('，')
        if sep and ('你' not in head or _QUOTED.search(head)
                    or any(x in head for x in ('他', '她', '只要', '除非', '要等', '假设'))
                    or _CAUSE.search(head) or _NEG.search(head)
                    or _HABIT.search(head) or _PAST.search(head)):
            return None
        if dash:
            tail += '。'
        if not tail.startswith('我') or not tail.endswith(('。', '！', '!')):
            return None
        predicate = tail[1:-1].removeprefix('心里').removesuffix('的')
        for particle in ('也', '还', '挺', '很', '有点'):
            predicate = predicate.removeprefix(particle)
        return tail if _FEELING.fullmatch(predicate) else None

    def _response(self, sentence):
        if not self.reacting or not _ENDORSEMENT.search(sentence):
            return None
        # Only split off an independent first-person turn or a strong
        # break. Keep qualifications within the scope of their clause.
        head = re.split(r'——|[，,](?=我)', sentence, maxsplit=1)[0].strip()
        match = _RESPONSE.fullmatch(head)
        if not self.endorsed:
            return None
        if not match:
            # The same endorsed span can be the topic or the object of
            # the evaluation. Parse its boundaries before dropping a tail.
            evaluation = _ENDORSEMENT.match(head)
            if evaluation and not _QUALIFIER.search(sentence):
                span = _QUOTED.match(head, evaluation.end())
                if span and span[span.lastindex] == self.endorsed:
                    reordered = span[0] + evaluation[0] + head[span.end():]
                    if _RESPONSE.fullmatch(reordered):
                        return head if head.endswith(('。', '！', '!')) else head + '。'
            # A deictic topic plus an independent first-person evaluation.
            # Require a complete statement, not an unqualified clause cut
            # out of a longer hypothetical.
            if re.fullmatch(_ENDORSEMENT.pattern + _WORDING, head):
                _, _, opinion = sentence.partition('，')
                if (_SELF.match(opinion) and not _STORAGE.search(opinion)
                        and len(opinion) <= 32 and not _DURATION.search(opinion)
                        and not _ENDORSEMENT.search(opinion) and not self._unsafe(opinion)
                        and not re.search(r'你|他|她|如果|才怪|因为|所以|其实不|但是|[？?]', opinion)):
                    return sentence
            return None
        quote = match['quote']
        if not quote or quote[1:-1] == self.endorsed:
            return head if head.endswith(('。', '！', '!')) else head + '。'
        return None

    def _grounded(self, clause):
        # Only earlier-event clauses can borrow support from past turns.
        # Never borrow an old reaction to fill a fresh experience.
        if _PAST.search(clause):
            return self.current + self.previous
        return self.current

    def _adds_state(self, claim):
        if _SCENE.search(claim):
            return not any(claim in s for s in self.current)
        if '着' not in claim:
            return False
        for source in self.current:
            target = _OBSERVED.search(source)
            if not target or not claim.startswith(target[1]):
                continue
            state = claim[len(target[1]):]
            if re.fullmatch(r'[一-鿿]{1,6}着', state):
                return not any(claim in s and not _NEG.search(s[:s.index(claim)]) for s in self.current)
        return False

    def _unsupported_duration(self, clause):
        # Calendar arithmetic does not establish what someone did during
        # unaccounted intervals. Require the action AND duration together.
        if not _DURATION.search(clause):
            return False
        claim = clause.rstrip('。！？!?了呢啊吧呀').removeprefix('你')
        if not self.reacting and not clause.startswith('你') and not re.search(r'只|才|就|用|剩|实际|真正|一共|都在|连续|花|整整', claim):
            return False
        # Never match a substring inside someone else's action, or
        # reuse the half of a correction the speaker has disowned.
        candidates = self.personal if clause.startswith('你') else self.current
        return not any(claim == src.rstrip('了呢啊吧呀') and not _NEG.search(src)
                       and not re.search(r'打算|准备|计划|可能|想要|将要|本来|原定', src)
                       for src in candidates)

    def _grounded_question(self, clause):
        # Separate the asserted time anchor from the unknown dimension.
        # Only a current, explicit first-person action licenses that anchor.
        if not clause.endswith(('？', '?')):
            return False
        for marker in ('之后', '以后', '的时候', '那会儿'):
            event, sep, question = clause[:-1].partition(marker)
            if not sep or not question or not _QUESTION_HEAD.fullmatch(question):
                continue
            event = event.removeprefix('你').removesuffix('了')
            if len(event) < 2 or not question.startswith(('感觉', '怎么样', '如何')):
                continue
            if any(line.rstrip('了') == event and not _NEG.search(line) and not _SCOPE_EVENT.search(line)
                   for line in self.personal):
                return True
        return False

    def _copied_roles(self, sentence):
        """An identical two-party proposition reverses roles when repeated
        by the other speaker. Use overlap only to reject a possible mirror,
        never as evidence for a new fact. Quoted speech keeps its viewpoint.
        """
        def normalize(text):
            return text.replace('刚才', '').replace('刚刚', '').replace('没有', '没')

        source = normalize(self.current_topic)
        for clause in _SEPARATOR.split(normalize(outside_quotes(sentence))):
            # Test a complete proposition including both arguments, not
            # isolated pronouns, a name, or an inferred attitude.
            if len(clause) < 4 or clause[0] not in '我你' or '…' in clause:
                continue
            other = '你' if clause[0] == '我' else '我'
            if other not in clause[2:] or clause not in source:
                continue
            swapped = clause.translate(str.maketrans('我你', '你我'))
            if swapped not in source:
                return True
        return False

    def _goal_opinion(self, sentence):
        """A stated motive supports evaluation of its object or the proposal.

        Leave the action in the scope of wanting. Never recover an
        accomplished verb by trimming the end of a longer clause.
        """
        if not self.goal or not sentence.endswith(('。', '！', '!')):
            return False
        text = sentence[:-1]
        target = self.goal
        if set(target).intersection('我你他她') or _NEG.search(target):
            return False
        if self.season and text.startswith(self.season):
            text = text[len(self.season):].removeprefix('天').removeprefix('季')
        text = text.removeprefix('因为')
        if text.startswith(target + '，'):
            marker = text[len(target) + 1:].removesuffix('，我喜欢')
            rest = marker.removeprefix('这个理由').removeprefix('这理由')
            if rest == marker:
                return False
        else:
            obj = target.removeprefix('想').removeprefix('去')
            if obj.startswith(('看', '听', '找', '买')):
                obj = obj[1:]
            if len(obj) < 2:
                return False
            if text.startswith(obj):
                rest = text[len(obj):]
            elif text.startswith('为' + obj):
                activity = text.removeprefix('为' + obj)
                if not activity.startswith(('去一趟', '跑一趟')):
                    return False
                rest = activity[3:]
            else:
                return False
        return self._opinion(rest)

    @staticmethod
    def _opinion(assessment):
        degree = _ASSESSMENT.match(assessment)
        if degree:
            assessment = assessment[degree.end():]
        return assessment.removesuffix('的') in (
            '好', '好听', '特别', '具体', '有趣', '有意思', '妙', '动人', '勾人', '可爱', '单纯', '实在')

    def _curiosity(self, voice, tail):
        """A first-person attitude may have an unsafe embedded question.

        Only the original complete matrix predicate may stand alone.
        Exclude quoted, conditional, retracted and unresolved scopes.
        """
        if not self.occasion or not voice.startswith('我'):
            return None
        # An optional example following a complete indirect question
        # cannot establish prior possession or completion of the goal.
        query, dash, example = voice.rstrip('。').partition('——')
        if (self.goal and not tail and voice.endswith('。')
                and (not dash or (example.startswith('是') and '，还是' in example))
                and not self._reversal(voice) and not _QUALIFIER.search(voice)
                and not _unsafe_frame(voice) and not _STORAGE.search(voice)
                and outside_quotes(voice) == voice and not set(voice[:-1]).intersection('。；;！!')):
            if imagined_object(query, self.goal):
                return query + '。'
        head, verb, complement = voice.partition('好奇')
        predicate = head + verb + '。'
        if (not verb or not complement or complement.startswith(('怪', '心')) or not present_feeling(predicate)
                or self._reversal(voice + tail) or _unsafe_frame(voice + tail)
                or _QUALIFIER.search(voice + tail) or _QUOTED.search(voice + tail)
                or _STORAGE.search(voice + tail) or _NEG.match(complement.lstrip('，,'))
                or _NEG.match(tail) or set(complement[:-1]).intersection('。！；;!?')):
            return None
        return predicate

    def _assess_mention(self, sentence):
        """The current proposal can be liked without affirming its outcome.

        Match the object as the right edge of a visible clause. Restrict
        judgments to an assessment of that idea, never of a person.
        """
        if self.reacting or not sentence.endswith(('。', '！', '!')):
            return False
        for noun in ('念头', '想法', '主意', '名字', '说法'):
            topic, mark, rest = sentence[:-1].partition(noun)
            if not mark or not topic.endswith(('这个', '这', '那个', '那')):
                continue
            obj = topic[:-2] if topic.endswith(('这个', '那个')) else topic[:-1]
            if not (2 <= len(obj) <= 16 and obj.isalpha() and not set(obj).intersection('你我他她')):
                return False
            if not any(s.endswith(obj) and not _NEG.search(s) for s in self.current):
                return False
            assessment = rest.removeprefix('，')
            if assessment.startswith('让我'):
                # A bound mention can be the stimulus of an experience.
                # Reuse the same complete predicate and experiencer.
                return present_feeling(assessment[1:] + sentence[-1])
            assessment = assessment.removeprefix('我').removeprefix('听着')
            return self._opinion(assessment)
        return False

    def _unsafe(self, sentence):
        if present_feeling(sentence) or self._assess_mention(sentence) or self._goal_opinion(sentence):
            return False
        lead, sep, reaction = sentence.partition('，')
        if self.occasion and sep and _CURIOSITY.fullmatch(lead) and _CURIOSITY.fullmatch(
                reaction if reaction.startswith('我') else '我' + reaction):
            # A second independent question may smuggle in a premise
            # (handling an object, completion of an errand). Check its
            # own basis before letting the first question license it.
            if not self._grounded_question(reaction) and not self._grounded_question(lead):
                return True
        if self.occasion and not sentence.endswith(('？', '?')):
            # A disclosed reason supports a mention, never completion of a
            # proposed action or a new actor. Keep the speaker's response.
            topic = lead.removeprefix('听你说')
            bound = sep and any(s.endswith(topic) and not _NEG.search(s) for s in self.current)
            body = reaction if bound else sentence
            if not body.startswith('我') or set(body).intersection('你他她'):
                return True
        if sep and not self.reacting and reaction.startswith('我听着'):
            # A free topic is a premise, not part of the first-person
            # predicate. Accept only a current clause or a bound mention.
            if not any(lead == s and not _NEG.search(s) for s in self.current):
                return True
        if self.reacting:
            for quote in _QUOTED.finditer(sentence):
                before = sentence[:quote.start()]
                if (_ATTRIBUTED.search(before) or _REPORT.search(before)) and not supported(
                        quote[quote.lastindex], self.last_reply, True):
                    return True
        # Generating chat text cannot issue a memory receipt.
        if _STORAGE.search(sentence):
            return True
        # A reaction to a completed milestone is a first-person statement.
        # Bind its complement to the present utterance, not an older event.
        if sep and _SYMPATHY.fullmatch(reaction) and lead.startswith('听到'):
            milestone = lead[2:]
            if (len(milestone) >= 2 and milestone.endswith('了')
                    and any(c.endswith(milestone) and not _NEG.search(c)
                            and not _SCOPE_EVENT.search(c) and not _UNRELIABLE.search(c)
                            for c in self.current)):
                return False
        # Hearing the wording is a reaction to text, not to a physical sound.
        quoted = _QUOTED_REACTION.fullmatch(sentence.strip())
        if quoted and any(quoted[1] in src for src in self.current):
            return False
        if self.reacting and (interest := _CURIOSITY.fullmatch(sentence)) and _PREMISE.search(interest[1]):
            return True
        # Acknowledging an authenticated evaluation and offering a
        # reaction are distinct acts. Scope the acknowledgment to that
        # single object. Review the following first person clause afresh.
        if self.endorsed and self.single_quote and sep and reaction.startswith('我'):
            cue = lead.removeprefix('听到').removeprefix('听')
            attitude = _ENDORSEMENT.match(cue)
            if (attitude and cue[attitude.end():] in ('这句', '那句', '这段', '那段')
                    and len(reaction) <= 32 and not any(actor in reaction for actor in '你他她')
                    and not any(check.search(reaction) for check in
                                (_QUOTED, _REPORT, _CAUSE, _PAST, _HABIT, _QUALIFIER, _DURATION))):
                return self._unsafe(reaction)
        if (self.reacting and _ENDORSEMENT.search(sentence)
                and not (_OPEN.search(sentence) or _neutral_question(sentence)) and not self._response(sentence)):
            return True
        parts = re.split(r'[，,：:]|但是|不过', sentence)
        for index, part in enumerate(parts):
            clause = _normalize(part.strip())
            if not clause:
                continue
            if self._grounded_question(clause):
                continue
            if self._unsupported_duration(clause):
                return True
            # Parse the attitude before checking causality. Only inspect
            # the complement for additional claims, keeping its scope.
            if self._present_choice(clause):
                continue
            if re.search(r'你(?:一定|肯定|已经|显然)', clause):
                return True
            # An isolated predicate between a topic and an assessment
            # introduces a property, even when the topic itself is known.
            if (0 < index < len(parts) - 1 and _PROPERTY.fullmatch(clause)
                    and _ASSESSMENT.search(parts[index+1])
                    and not any(clause in src for src in self.current)):
                return True
            # The comparison is in doubt, its reference event is not.
            # Validate that event separately, then check the rest of the
            # question for independent assumptions rather than skipping it.
            if clause.endswith(('？', '?')) and (reference := _RELATIVE.search(clause)):
                event = reference[1]
                if not any(event in s and not _NEG.search(s) and not re.search(
                        r'想|打算|准备|计划|决定|应该|可能', s) for s in self._grounded(event)):
                    return True
                clause = clause[:reference.start()] + clause[reference.end():]
            # A time phrase can be grounded independently of the question.
            when = _WHEN.fullmatch(clause)
            if when and _neutral_question(when[2]):
                event = when[1]
                if any(event in s and not _NEG.search(s) and not re.search(
                        r'要|打算|准备|计划|想|决定|会去', s) for s in self.current):
                    continue
            if (_DEGREE_GUESS.search(clause) and not clause.startswith(('我自己', '我倒', '我也'))
                    and not _neutral_question(clause)):
                return True
            if _CHANGE.match(clause) and not _neutral_question(clause):
                return True
            chance = _INCIDENTAL.search(clause)
            if chance and not _neutral_question(clause) and not _supported(chance, clause, self.current):
                return True
            if (_GENERIC.fullmatch(clause) and not re.search(r'[你他她]|每次|一直', clause)
                    and not _FEELING.search(clause) and not _DETAIL.search(clause.replace('起来', ''))):
                continue
            if _neutral_question(clause) or clause.rstrip('。啊呢！!') in ('我听着', '我在听'):
                continue
            concern = _CONCERN.fullmatch(clause)
            if concern and _FEELING.fullmatch(concern[1]):
                continue
            if self._adds_state(clause.rstrip('。！？!?吧呀啊了呢')):
                return True
            # The companion may have her own reaction. First-person framing
            # does not excuse attributing a new fact to the owner.
            if (_SELF.match(clause) and ('你' not in clause or clause.startswith('我喜欢你说的'))
                    and not _DETAIL.search(clause) and not _PAST.search(clause)):
                continue
            if _SYMPATHY.fullmatch(clause):
                continue
            if re.fullmatch(r'我听着(?:也|都|很|挺|有点)[一-鿿]{1,6}[。！!]?', clause) and '你' not in clause:
                continue
            claim = clause.rstrip('。！？!?吧呀啊了呢').replace('你', '')
            if not claim:
                continue
            evidence = self._grounded(claim)
            if (_HABIT.search(claim) or _RESULT.search(clause)
                    or (clause.endswith(('？', '?')) and _PREMISE.search(clause) and
                        re.search(r'又|这么|那么|完.{0,4}后|之后|以后|多久|的时候', clause))):
                if not any(claim.removesuffix('吗') in source for source in evidence):
                    return True
            if (_PAST.search(claim) or _CAUSE.search(claim)) and not re.search(r'为什么|什么让|怎么会', claim):
                if not any(claim in source for source in evidence):
                    return True
            for m in _FEELING.finditer(claim):
                if not _supported(m, claim, evidence):
                    return True
            if re.search(r'还[一-鿿]{1,4}着吗[？?]$', clause):
                if not any(claim.removesuffix('吗') in source for source in evidence):
                    return True
            if _TOTAL.search(clause) and not any(claim in source for source in evidence):
                return True
            for m in _DETAIL.finditer(clause):
                if (m[0].endswith('完') and not _NEG.search(clause) and not _PAST.search(clause)
                        and not any(m[0] in s for s in self.current)
                        and _supported(m, clause, self.previous[:2])):
                    continue
                if (m[0] == '走进' and '走进去' in clause and not _NEG.search(clause)
                        and any('进去' in s and not _NEG.search(s) for s in evidence)):
                    continue
                if not _supported(m, clause, evidence):
                    return True
        return False

    def _topic_opinion(self, sentence, opening):
        # A short evaluation can stand without its speculative elaboration.
        # Anchor the *whole* topic in the user's present clause. A mention
        # cannot prove an action, a result, or anybody else's attitude.
        if not self.reacting or _QUALIFIER.search(sentence) or self._unsafe(opening):
            return False
        for cut in range(2, min(13, len(opening))):
            topic, assessment = opening[:cut], opening[cut:]
            degree = _ASSESSMENT.match(assessment)
            if not degree or assessment[degree.end():].removesuffix('的') not in ('好', '不错', '妙', '漂亮'):
                continue
            if any(pronoun in topic for pronoun in '我你他她') or _NEG.search(topic):
                return False
            return any(clause.endswith(topic) and not _NEG.search(clause) for clause in self.current)
        return False

    def _standalone(self, opening):
        if len(opening) > 24 or self._unsafe(opening):
            return False
        if re.search(r'你(?:是|会|在|想)|因为|所以|但是|如果|以为|觉得', opening):
            return False
        span = _QUOTED.search(opening)
        if (self.last_reply and span and span[span.lastindex] == self.last_reply.rstrip('。！!')
                and opening[:span.start()] in ('', '这', '那', '这个', '那个')
                and _ASSESSMENT.match(opening[span.end():])
                and not _QUALIFIER.search(opening) and not _SCOPE_EVENT.search(opening)):
            return True
        if re.fullmatch(r'(?:是我|我刚才|我自己|我也|听你这么说我)[^。！？，,]+', opening):
            return True
        # A completed milestone must match an owner's affirmative statement.
        match = _MILESTONE.search(opening)
        if not match or not any('总算' in s or '终于' in s for s in self.current):
            return False
        return any((opening in s or (match.start() == 0 and match[1] in s))
                   and not _NEG.search(s) for s in self.current)

    def _independent_question(self, sentence):
        # Keep an existing wh-question if it stands alone and its referent
        # is present. Never manufacture a question from a declarative turn.
        if not sentence.strip().endswith(('？', '?')):
            return None
        head, *tail = re.split('[，,]', sentence.strip(), maxsplit=1)
        # A temporal lead-in scopes the following question. Only salvage
        # an explicit second-person question after an independent assertion.
        if (tail and tail[0].startswith('你') and _neutral_question(tail[0])
                and not re.search(r'时$|时候$|后$|前$|既然|如果|因为|看你|那会儿|那一刻|了才$', head)
                and not re.search(r'那|这|它|他|她|也|还|所以|才', tail[0])):
            return tail[0]
        match = _QUESTION_HEAD.fullmatch(head)
        if not tail or not match or self._unsafe(head):
            return None
        subject = match['subject']
        if subject in ('里面', '里头'):
            supported = any(re.search(r'进去|进了|进门|入内', s) and not _NEG.search(s)
                            and not re.search(r'想|打算|准备|计划|决定|会|要', s) for s in self.current)
        else:
            anchor = subject.removesuffix('上')
            supported = (not subject or subject == '感觉'
                         or bool(anchor and any(anchor in s for s in self.current)))
        return head + sentence.strip()[-1] if supported else None

    def _about(self, span):
        """Bind the object of fronted curiosity to a current mention.

        Never treat a guess about using that object as part of the
        interest, nor use previous conversation to supply the object.
        """
        if not span.startswith('我对') or self._unsafe(span):
            return False
        topic = span[2:-1].removesuffix('的')
        if not topic.endswith('好奇'):
            return False
        topic = topic[:-2]
        for degree in ('有点', '有些', '挺', '很', '更'):
            topic = topic.removesuffix(degree)
        if (not 2 <= len(topic) <= 18 or not topic.isalpha() or set(topic).intersection('你我他她')
                or any(c.search(topic) for c in (_PAST, _REPORT, _NEG, _DETAIL, _CAUSE, _RESULT, _STORAGE))):
            return False
        if described_object(topic, self.current):
            return True
        for source in self.current:
            if _NEG.search(source):
                continue
            if source.endswith(topic):
                return True
            # A degree phrase can delimit a fronted object (e.g. 手柄特别长).
            for end in range(2, min(len(source), len(topic)) + 1):
                if topic.endswith(source[:end]) and _ASSESSMENT.match(source[end:]):
                    return True
        return False

    def _opening_reaction(self, draft):
        """Recover only a complete reaction or a bound topic and assessment.

        Evaluate the first utterance separately from subsequent questions.
        A retraction anywhere still defeats the extraction.
        """
        if self.reacting or self._reversal(draft) or _unsafe_frame(draft):
            return None
        first = draft.partition('。')[0]
        if _QUALIFIER.search(first) or _QUOTED.search(first):
            return None
        clauses = first.split('，', 2)
        for end in range(1, len(clauses)):
            span = '，'.join(clauses[:end]) + '。'
            if clauses[end] and not _NEG.match(clauses[end]) and (
                    present_feeling(span) or self._assess_mention(span) or self._goal_opinion(span) or self._about(span)):
                return span
        return None

    def _independent_voice(self, draft):
        """An optional continuation cannot authorize or supply the reaction.

        Take a complete first-person predicate only at the outer opening.
        Its tense, polarity and speaker must stand without the continuation.
        Never extract feelings from a quotation or a dependent subject.
        """
        # Evaluate the scope of the first complete attitude separately
        # from its elaboration. A bare reaction needs no claim about the
        # owner or endorsement of a quote. Keep its degree and subject.
        if opening := self._opening_reaction(draft):
            return opening
        opening, comma, continuation = draft.partition('，')
        if (comma and continuation and (present_feeling(opening + '。') or self._assess_mention(opening + '。'))
                and not self._reversal(continuation) and not _unsafe_frame(continuation)
                and not _QUALIFIER.search(continuation) and not _NEG.match(continuation)):
            return opening + '。'
        if (self.options and not self._reversal(draft) and not _unsafe_frame(draft)
                and not _QUALIFIER.search(outside_quotes(draft)) and not _NEG.match(continuation)
                and (choice := named_choice(draft, self.options, _QUOTED))):
            return choice.text
        if (self.reacting and comma and continuation and not _QUALIFIER.search(draft)
                and not _NEG.search(draft) and not _PAST.search(draft)
                and not _CAUSE.search(draft) and not _HABIT.search(draft)
                and not _unsafe_frame(continuation) and _AFFECT.fullmatch(opening)
                and not self._unsafe(opening)):
            return opening + '。'
        if _QUALIFIER.search(draft) or _NEG.search(draft) or _PAST.search(draft):
            return None
        first, sep, rest = draft.partition('。')
        if '，' in first:
            first, sep, rest = draft.partition('，')
            if not rest or _QUOTED.search(draft) or _CAUSE.search(draft):
                return None
            sep = '。'
        if not sep or not rest or not first.startswith('我'):
            return None
        voice = first + sep
        if self._unsafe(voice) or _QUOTED.search(voice):
            return None
        if _CAUSE.search(first) or _REPORT.search(first):
            return None
        if _SYMPATHY.fullmatch(voice) or self._reaction(voice) == voice:
            return voice
        # The current user utterance can supply the object of a present
        # preference. It cannot supply a fact about the user's preference.
        choice = _CHOICE.fullmatch(first)
        if choice and self._present_choice(first) and (
                any(c.endswith(choice[1]) for c in self.current)
                or (self.single_quote and re.fullmatch(_WORDING + r'|[这那][句段]', choice[1]))):
            return voice
        return None

    @staticmethod
    def _reversal(tail):
        return any(x in tail for x in ('反话', '讽刺', '才怪', '收回', '是假话', '说反了', '开玩笑的', '骗你的'))

    def _scene(self, text):
        """Check an irrealis complement, never another sentence or observer.

        In 'wait for us to ...' motion is a goal, not a completed trip.
        Remove only that dependent verb for the factual check, leaving
        the rest (including every other action) subject to normal review.
        """
        if not self.reacting or not self.endorsed or not text.endswith('。'):
            return False
        head, sep, body = text[:-1].partition('，')
        if head not in ('我想', '我还想', '我想象', '我在想') or not sep:
            return False
        if (not any(w in body.partition('，')[0] for w in ('也许', '或许', '可能', '说不定'))
                or any(check.search(body) for check in
                       (_STORAGE, _PAST, _HABIT, _CAUSE, _NEG, _REPORT, _QUALIFIER))
                or _unsafe_frame(body) or re.search(r'[。！？!?；;：:你他她]|已经|其实|真的|确实|现实|刚才|昨天', body)):
            return False
        scene, goal, verb = body.rpartition('等我们')
        if (not goal or '我' in scene or verb not in ('走来', '走过去', '走过来', '走近', '走到跟前')):
            return False
        return not self._unsafe(scene.rstrip('，') + '。')

    def _separate_hypothesis(self, voice, tail):
        """A new conjecture about an object can have its own consequent.

        This licenses keeping the independent present attitude only.
        A dangling condition or a change of mind still governs both acts.
        """
        interest = _CURIOSITY.fullmatch(voice)
        choice = _CHOICE.fullmatch(voice.rstrip('。！!'))
        if (self.reacting or not (interest or choice) or self._unsafe(voice)
                or any(m.search(voice) for m in (_QUALIFIER, _PAST, _REPORT, _QUOTED, _STORAGE, _PREMISE))
                or set(voice[1:]).intersection('你我他她') or _unsafe_frame(tail)
                or self._reversal(tail) or _STORAGE.search(tail)):
            return False
        condition, comma, consequent = tail.partition('，')
        if not comma or not condition.startswith(('假如', '如果', '要是')):
            return False
        # The condition may govern a future action of the same speaker.
        # Require a complete new predicate, never a condition on liking.
        if (choice and '喜欢' in voice[:choice.start(1)] and any(
                len(obj) >= 2 and any(s.endswith(obj) and not _NEG.search(s) for s in self.current)
                for obj in (choice[1], choice[1].partition('上')[0]))
                and consequent.startswith(('我会想', '我想')) and consequent.endswith('。')
                and not set(tail[2:-1]).intersection('你他她。！？!?；;')
                and not any(m.search(tail[2:]) for m in (_NEG, _QUALIFIER, _FEELING, _REPORT))
                and not any(word in consequent for word in ('喜欢', '才', '选择', '偏爱'))
                and not _DETAIL.search(voice) and not _SCOPE_EVENT.search(choice[1])):
            return True
        return (interest is not None and condition[2:].startswith('它') and len(condition) > 3 and len(consequent) > 3
                and not set(tail[:-1]).intersection('你我他她。！？!?；;')
                and not _QUALIFIER.search(tail[2:-1].removesuffix('呢'))
                and not _NEG.match(consequent) and not _FEELING.search(consequent)
                and consequent.endswith(('？', '?', '吧。')))

    def _authored(self, voice, tail):
        if (not voice or len(voice) > 180 or not outside_quotes(voice)
                or any(c in voice + tail for c in '{}[]`') or _STORAGE.search(voice + tail)
                or self._reversal(voice + tail) or _unsafe_frame(voice + tail)):
            return None
        if self.dialogue:
            script = self.play.actors(voice, tail, _QUOTED)
            if script:
                if any(x in voice + tail for x in _MEMORY_VERBS) or not all(map(self._character, script)):
                    return None
                return ''.join(a.text for a in script)
        if self.dialogue and tail:
            # The invitation selects the fictional scope. Both role slots
            # must be independent quoted lines; never deliver half a pair.
            pair = [role_slot(part, self.current_topic, _QUOTED) for part in (voice, tail)]
            if all(pair) and all(self._valid_line(q.text[1:-1], exchange=True) for q in pair):
                return ''.join(q.text for q in pair)
            return None
        if self.dialogue and not tail:
            pair = (exchange(voice, _QUOTED, self.current_topic) or
                    direct_pair(voice, _QUOTED, self.current_topic, self.scene))
            if pair and all(self._valid_line(a.text[1:-1], exchange=True) for a in pair):
                return '\n'.join(a.text for a in pair)
        if (not self.reacting and not _QUALIFIER.search(outside_quotes(voice + tail))
                and not _NEG.match(voice.partition('，')[2]) and not _NEG.match(tail)
                and not _CAUSE.search(outside_quotes(voice + tail))
                and (act := stance(voice, tail, self.current_topic))):
            return act.text
        return None

    def _response_to_words(self, result):
        """A present preference can refer to the words both sides see.
        Do not infer agreement, intention or motivation from that overlap.
        """
        from .wording_review import _PERSONAL
        speech = result.spoken
        if (not self.reacting or self.dialogue or self.rationale or not self.single_quote
                or not speech or result.text != '嗯。' or self._reversal(speech)
                or _STORAGE.search(speech) or len(speech) > 300):
            return
        first = next(discourse(self.prompt), '')
        quote = _QUOTED.search(first)
        if not quote or first[quote.end():] not in ('。', '！'):
            return
        frame = first[:quote.start()]
        if not _PERSONAL.fullmatch(frame.removesuffix('说')):
            return
        topic = quote[quote.lastindex]
        if (len(topic) < 2 or outside_quotes(self.last_reply).count(topic) != 1
                or self.prompt.count(topic) != 1
                or _QUALIFIER.search(outside_quotes(self.prompt).rstrip('？?吗呢'))):
            return
        line = next(discourse(speech), '')
        stance, sep, reason = line.partition('，')
        if (not sep or not reason.startswith('因为') or not line.endswith('。')
                or not self._closed_scope(line, speech[len(line):])
                or not present_feeling(stance.replace('那个', '这个')+'。', praise=topic)):
            return
        # Only keep what the independent preference reviewer accepts.
        # A reason has to be independently grounded, even in voice.
        if self._project_legacy(stance+'。').text == stance+'。':
            return Projection(stance+'。', speech)

    def project(self, draft, sources=None):
        result = self._review(draft, sources)
        # A conditional can belong entirely to the first act. Verify
        # both roles before separating it from a rejected subsequent
        # claim. Never promote an unreviewed predicate or a bare protasis.
        if (result.text != '嗯。' or not sources or sources.roles.corrected
                or not result.spoken or len(result.spoken) > 300
                or self._reversal(result.spoken) or _STORAGE.search(result.spoken)
                or set(result.spoken).intersection('{}[]`')):
            return result
        from .relation_review import shared_perspective
        first = next(discourse(result.spoken), '')
        tail = result.spoken[len(first):]
        if (tail and shared_perspective(first, sources.sources)
                and self._closed_scope(first.replace(',', '，').partition('，')[2], tail)
                and self._project_legacy(first).text == first
                and self._review(first, sources).text == first):
            return Projection(first, result.spoken)
        return result

    def _review(self, draft, sources):
        if sources and (result := self._bound_acts(draft, sources)):
            return result
        result = self._project_legacy(draft)
        if response := self._response_to_words(result):
            return response
        if not sources or not result.spoken or len(result.spoken) > 300:
            return result
        if (self._reversal(result.spoken) or not outside_quotes(result.spoken)
                or _STORAGE.search(result.spoken)):
            return result
        first = next(discourse(result.spoken), '')
        if (result.text != result.spoken and first and not result.text.startswith(first)
                and sources.explained(first)
                and (result.text == '嗯。' or first.startswith(result.text.rstrip('。')))
                and self._closed_scope(first, result.spoken[len(first):])):
            return Projection(first, result.spoken)
        report = sources.attributed(first)
        if report is not None:
            if (report and self._closed_scope(first, result.spoken[len(first):])
                    and self.apply(report) == report):
                return Projection(report, result.spoken)
            return Projection('嗯。', result.spoken)
        if not result.spoken.startswith(result.text) and result.text != '嗯。':
            if sources.roles.unbound(result.text):
                result = Projection('嗯。', result.spoken)
            else:
                return result
        if any(c in result.spoken for c in '{}[]`'):
            return result
        # A change of topic can be the stimulus for a complete reaction.
        # Never certify the imagined bridge, the discarded follow-up or a
        # dependent reply on that basis. Recheck the surviving predicate
        # in isolation, including polarity and operator attachment.
        if result.text == '嗯。':
            first = next(discourse(result.spoken), '')
            tail = result.spoken[len(first):]
            from .relation_review import (
                attention, evaluation, editorial_choice, relative_reaction,
            )
            if (not sources.roles.corrected and first and self._closed_scope(first, tail)
                    and (feeling := relative_reaction(first, sources.relatives))):
                # Only an independent reaction can survive a weaker
                # topical link. Never attach an explanation to a new
                # object or vouch for another act on that basis.
                if self._separable(feeling, ''):
                    if self._independent_tail(tail, sources):
                        return Projection(feeling + tail, result.spoken)
                    return Projection(feeling, result.spoken)
            if (first and self._separable(first, '') and not sources.roles.corrected
                    and tuple(discourse(tail)) == (tail,) and (
                        evaluation(tail, sources.sources) or any(t.asks(tail) for t in sources.transfers))):
                return Projection(tail, result.spoken)
            if first and (attention(first, sources.citations)
                          or editorial_choice(first, sources.roles.current)):
                scope = tail
                if _POLAR.search(tail) and tuple(discourse(tail)) == (tail,):
                    scope = tail.rstrip('？?吗呢') + '。'
                if self._closed_scope(first, scope):
                    return Projection(first, result.spoken)
            if first and self._closed_scope(first, tail):
                if sources.heard(first) or present_feeling(first, cited=True):
                    return Projection(first, result.spoken)
                focus = sources.focus(first)
                if focus and self._separable(focus, '') and self.apply(focus) == focus:
                    return Projection(focus, result.spoken)
                act = sources.reader(first)
                if act == first:
                    return Projection(first, result.spoken)
                act = act or sources.personal_act(first)
                if act and self.apply(act) == act:
                    return Projection(act, result.spoken)
            if (first and self._separable(first, '') and not _NEG.match(first)
                    and all(not _QUALIFIER.search(outside_quotes(s).rstrip('？?吗呢'))
                            and not _unsafe_frame(s) and not _NEG.match(s)
                            and s.endswith(('。', '！', '!', '？', '?', '；', ';'))
                            for s in discourse(tail))
                    and (emotion := sources.reaction(first))
                    and self._separable(emotion, '') and not _NEG.search(emotion)):
                return Projection(emotion, result.spoken)
        # A tail can inherit a referent, not evidence for a new event.
        # Check whole assertions even when the narrative reviewer accepted
        # both fields. No prefix survives a change in governing scope.
        prefix = ''
        for act in discourse(result.text):
            # A presupposition in a question can introduce a new person.
            # Re-run the full prefix review so that removing this question
            # cannot restore an unsupported claim earlier in the answer.
            if sources.roles.unbound(act):
                rest = result.spoken[len(prefix):]
                if (prefix and self._closed_scope(prefix, rest)
                        and self.project(prefix, sources).text == prefix):
                    return Projection(prefix, result.spoken)
                return Projection('嗯。', result.spoken)
            if (prefix and act.startswith('你') and act.endswith('。')
                    and not sources.bind(act[:-1]) and not sources.dependencies(act)
                    and not self._grounded_question(act)):
                from .lexical import words
                tags = words(act[:-1])
                if any(t == b'Verb' for _, t in tags):
                    rest = result.spoken[len(prefix):]
                    if (sources.independent(prefix)
                            and self._closed_scope(prefix, rest)
                            and self.apply(prefix) == prefix
                            and not _CURIOSITY.fullmatch(prefix)):
                        return Projection(prefix, result.spoken)
                    return Projection('嗯。', result.spoken)
            prefix += act
        return result

    def _independent_tail(self, line, sources):
        if not line or tuple(discourse(line)) != (line,):
            return False
        # Require a closed experience or an explicit change to a
        # separately identified object, never an implicit explanation.
        if quote := _QUOTED.match(line):
            title = quote[quote.lastindex]
            if len(title) < 2 or sum(
                    item[item.lastindex] == title
                    for s in sources.sources if s.origin in ('current', 'user')
                    for item in _QUOTED.finditer(s.text)) != 1:
                return False
        else:
            state = Experience.resolve(line[:-1])
            if not (line.endswith('。') and state and state.closed() and not state.beneficiary):
                return False
        return self._project_legacy(line).text == line and self.project(line, sources).text == line

    def _bound_acts(self, draft, sources):
        record = fields(draft, {'voice', 'continuation'})
        speech = draft.strip()
        if record:
            voice, tail = (record[k].strip() for k in ('voice', 'continuation'))
            if not voice or any(s and not s.endswith(('。', '！', '!', '？', '?')) for s in (voice, tail)):
                return None
            speech = voice + tail
        if (not speech or len(speech) > 300 or set(speech).intersection('{}[]`')
                or outside_quotes(speech) != speech or _STORAGE.search(speech)):
            return None
        acts = tuple(discourse(speech))
        if not acts or ''.join(acts) != speech or sources.dependencies(acts[0]) is None:
            return None
        if self._reversal(speech) or any(_QUALIFIER.match(a) for a in acts[1:]):
            return Projection('嗯。', speech)
        # Never separate a correction, conditional or ironic answer.
        kept = []
        for line in acts:
            links = sources.dependencies(line)
            if links is not None and not self._separable(line, ''):
                return None
            if links is None:
                # Once the draft leaves the verified conjunction, a new
                # assertion about the listener requires its own witness.
                if (line.startswith('你') and line.endswith('。') and not sources.bind(line[:-1])
                        and self._separable(speech, '')):
                    break
                # If another act has no analysis, it must not vouch for or
                # invalidate a fully proved prefix. Do not discard additional
                # material that the ordinary review already established.
                prefix = ''.join(kept)
                if prefix and speech.startswith(prefix):
                    suffix = speech[len(prefix):]
                    # A final polar question can carry a new, unproved
                    # presupposition. Test the remaining scope operators
                    # before detaching it; never deliver the stripped form.
                    if (suffix == line and line.endswith(('？', '?'))
                            and self._closed_scope(prefix, line.rstrip('？?吗呢') + '。')
                            and not self._grounded_question(line)):
                        return Projection(prefix, speech)
                    if (self._closed_scope(prefix, suffix)
                            and self._project_legacy(draft).text == '嗯。'):
                        return Projection(prefix, speech)
                return None
            if links:
                kept.append(line)
        return Projection(''.join(kept) or '嗯。', speech)

    def _project_legacy(self, draft):
        result = self._legacy(draft)
        if self.occasion or self.reacting or not self.current_topic or not result.spoken:
            return result
        record = fields(draft, {'voice', 'continuation'}) or fields(
            draft, {'basis', 'voice', 'continuation'})
        speech = (record['voice'].strip() + record['continuation'].strip()
                  if record else draft.strip())
        if (speech != result.spoken or len(speech) > 300 or not outside_quotes(speech)
                or not speech.endswith(('。', '！', '!', '？', '?'))
                or set(speech).intersection('{}[]`') or _STORAGE.search(speech)):
            return result
        first = next(discourse(speech), '')
        graph = Evidence(self.current_topic, self.last_reply)
        # Extract the support of each complete act independent of wire
        # position. A gap invalidates an implicit topic, not an explicit
        # reference to a surviving object in the current exchange.
        for line in discourse(speech):
            objects = graph.objects(line, _QUOTED)
            if not objects:
                continue
            frame = outside_quotes(line)
            valid = (self._independent_frame(frame, cited=True)
                     and all(link and self.apply(view) == view for link, view in objects))
            if line in result.text and (not valid or self._reversal(speech)):
                return Projection('嗯。', speech)
            if (valid and result.text == '嗯。' and line != first
                    and speech.count(line) == 1
                    and not _FRAME.search(outside_quotes(speech.partition(line)[0]))
                    and self._separable(speech, speech.partition(line)[-1])
                    and all(link.source == 'current' and reaction_unit(view)
                            for link, view in objects)
                    and self.apply(line) == line):
                return Projection(line, speech)
        tail = speech[len(first):]
        if (result.text == '嗯。' and tail and self._closed_scope(first, tail)
                and not _QUALIFIER.search(first) and not _NEG.search(first)
                and self._standalone_act(first, graph)):
            return Projection(first, speech)
        proof = graph.assessment(first)
        if proof and first in result.text and not all(proof):
            return Projection('嗯。', speech)
        if (proof and all(proof) and result.text == '嗯。'
                and self._separable(speech, speech[len(first):])):
            return Projection(first, speech)
        return result

    def _standalone_act(self, line, graph):
        """Test the same wording in the full and minimum evidence views.

        A topical object needs its own links. A bare experience must
        survive removal of all facts. Neither can certify its neighbour.
        """
        unit = reaction_unit(line)
        if (unit and unit.text == line and unit.supported(
                Exchange(graph.current, graph.reply), lambda _: False)):
            return True
        if not line.endswith(('。', '！', '!')) or self.apply(line) != line:
            return False
        if not self._independent_frame(line, cited=True):
            return False

        def unsafe(text):
            return any(check.search(text) for check in (
                _NEG, _UNRELIABLE, _REPORT, _QUALIFIER, _STORAGE, _FRAME))

        topic, _, response = line.partition('，')
        if not self._independent_frame(response, cited=True):
            return False
        links = graph.attention(topic, unsafe)
        if not links:
            return False
        isolated = json.dumps(dict(voice=line, continuation=''), ensure_ascii=False)
        reduced = SharingReview(tuple(edge.words for edge in links), (),
                                current_topic='。'.join(edge.words for edge in links)+'。')
        return all(view._ordinary(isolated).text == line for view in (self, reduced))

    def _closed_scope(self, first, tail):
        """Scope over complete outer acts, including separate questions.
        A conditional with no consequent or a retraction anywhere binds
        the opening, even when the worker put it in a different field.
        """
        if not self._separable(first, '') or self._reversal(tail) or _STORAGE.search(tail):
            return False
        for act in discourse(tail):
            scope = outside_quotes(act)
            if not scope or _unsafe_frame(scope):
                return False
            if independent_intention(scope, scoped=True) and not _QUALIFIER.search(scope[2:]):
                continue
            if self._separable(act, act):
                continue
            # A negated reason under a different subject is evidence
            # about that reason only. Never license the reason itself.
            reason, sep, rest = scope.partition('，')
            if not (sep and _NEG.match(reason) and _CAUSE.search(reason)
                    and set(rest).intersection('你他她') and '我' not in rest
                    and not _QUALIFIER.search(reason)
                    and all(not _QUALIFIER.match(piece) for piece in discourse(rest))):
                return False
        return True

    def _legacy(self, draft):
        # Untrusted evidence is not speech. Verify the ordinary projection
        # first, including source and capability checks. Neither receipts
        # nor subsequent history may include material used only as evidence.
        annotated = fields(draft, {'basis', 'voice', 'continuation'})
        if annotated is None:
            if draft.lstrip().startswith('basis'):
                return Projection('嗯。')
            return self._ordinary(draft)
        basis = annotated.pop('basis')
        plain = json.dumps(annotated, ensure_ascii=False)
        ordinary = self._ordinary(plain)
        if self.occasion or self.dialogue or self.rationale:
            return ordinary
        act = Basis.bind(self.prompt or self.current_topic, basis,
                         annotated['voice'].strip(), annotated['continuation'].strip())
        if act is None:
            return ordinary
        opening = next(discourse(act.voice), '')
        frame = act.frame(opening, _QUOTED)
        if frame and ordinary.text.startswith(opening):
            # A bound mention establishes words only, not a sensory
            # observation or a report by a different participant.
            if (_OBSERVATION.search(frame) or _REPORT.search(frame)
                    or set(frame.partition('…')[0]).intersection('他她')):
                return Projection('嗯。', act.speech)
        # An observation about another participant has no support
        # merely because a preceding quotation was genuine. Treat the
        # whole claim as a gap unless the current source also proves it.
        following = ordinary.text[len(opening):] if frame and ordinary.text.startswith(opening) else ''
        for unit in discourse(following):
            residual = outside_quotes(unit)
            if (set(residual).intersection('你他她') and _OBSERVATION.search(residual)
                    and unit not in act.source):
                ordinary = Projection('嗯。', act.speech)
                break
        # Find the untouched prefix first. A shortened or rewritten phrase is not a seam.
        if ordinary.text == act.speech:
            return ordinary
        prefix = '' if ordinary.text == '嗯。' else ordinary.text
        if prefix and (not act.speech.startswith(prefix) or
                       not self._separable(prefix, '')):
            return ordinary
        for candidate in discourse(act.speech):
            span = act.locate(candidate)
            if not span:
                continue
            before, line, after = span
            if not before.startswith(prefix) or not self._separable(act.speech, after):
                continue
            # A gap cannot lend a subject, a quote or a premise. The
            # surviving act must itself name its exact conversational
            # object; test the *whole* new combination with it abstracted.
            for surface, frame, loss in act.projections(line, _QUOTED):
                if not frame or not self._independent_frame(frame, cited=True):
                    continue
                if loss and (not self._separable(act.speech, loss) or _CURIOSITY.fullmatch(frame)):
                    continue
                if prefix and self.apply(prefix + frame) != prefix + frame:
                    continue
                return Projection(prefix + surface, act.speech)
            if not before and not _QUOTED.search(line) and not self.reacting:
                # An unquoted opening also has to survive both restricted
                # sources and a standalone review in the real exchange.
                isolated = json.dumps(dict(voice=line, continuation=''), ensure_ascii=False)
                limited = SharingReview(tuple(_parts(act.source)), (), current_topic=act.source)
                if (self._independent_frame(line) and self._ordinary(isolated).text == line
                        and limited._ordinary(isolated).text == line):
                    return Projection(line, act.speech)
        return ordinary

    @staticmethod
    def _independent_frame(frame, *, cited=False):
        # This review has no facts to borrow from, not even the cited
        # text. It can license a response to words, never a witness.
        if cited and present_feeling(frame, cited=True):
            return True
        owned = '我' in frame if cited else frame.startswith('我')
        if (not owned or set(frame).intersection('你他她')
                or any(test.search(frame) for test in
                       (_PAST, _HABIT, _DURATION, _REPORT, _OBSERVATION, _DETAIL, _STORAGE))):
            return False
        empty = SharingReview((), ())
        return not empty._unsafe(frame) and empty.apply(frame) == frame

    def _ordinary(self, draft):
        if self.rationale and self.rationale.sentence in draft:
            citation = self.rationale.citation(draft)
            if citation:
                return Projection(citation, draft)
            # The same sentence under the wrong speaker must not fall
            # through to the generic feedback path.
            return Projection('嗯。')
        # A response with no elaboration can be a complete record only
        # when it has exactly one grounded object and survives ordinary
        # review intact. Never repair JSON, infer a missing claim, or
        # promote a fragment of commissioned dialogue.
        if self.reacting and not (self.dialogue or self.rationale):
            single = fields(draft, {'voice'})
            if single:
                line = single['voice'].strip()
                if not choice_unit(line, self.last_reply):
                    return Projection('嗯。')
                reviewed = self._project(json.dumps(dict(voice=line, continuation='')))
                return reviewed if reviewed.intact else Projection('嗯。')
        # Resolve independent units before the legacy narrative / dialogue
        # paths. The wire fields describe order, never the source of truth.
        if self.current_topic and not (self.occasion or self.dialogue or self.reacting):
            record = fields(draft, {'voice', 'continuation'})
            if record:
                projected = self._compose(record, draft)
                if projected is not None:
                    return projected
        result = self._project(draft)
        text = result.spoken
        if (text and len(text) <= 300 and self.current_topic
                and not self.reacting and not self.occasion and not self._reversal(text)
                and not _STORAGE.search(text) and not set(text).intersection('{}[]`')):
            # A mentioned third party is not the interlocutor. This
            # channel can receive reports only via the current user.
            if re.match(r'我听[她他]说|[她他][跟对向]我说', outside_quotes(result.text)):
                return Projection('嗯。', text)
            act = independent_response(text, self.current_topic, _QUALIFIER)
            if not act:
                act = dependent_assessment(text, result.text, self.current_topic)
            if act and (result.text == '嗯。' or act.mode in ('experience', 'preference')
                        or (act.mode == 'sympathy' and act.text.startswith(result.text[:-1] + '，'))):
                return Projection(act.text, text)
            if not act and (textual_stimulus(result.text)
                            or Stimulus.unbound(result.text, self.current_topic)):
                return Projection('嗯。', text)
        return result

    def _separable(self, speech, tail):
        scope = outside_quotes(speech)
        if (not scope or self._reversal(scope) or _unsafe_frame(scope)
                or _QUALIFIER.search(scope.rstrip('？?')) or _STORAGE.search(speech)
                or any(c in speech for c in '{}[]`') or _NEG.match(tail)
                or any(op in scope for op in ('只有', '即使', '万一', '才算', '的话', '否则', '开玩笑'))):
            return False
        return True

    def _compose(self, record, draft):
        voice, tail = (record[k].strip() for k in ('voice', 'continuation'))
        speech = voice + tail
        if not voice or len(speech) > 300 or not outside_quotes(voice):
            return None
        if tail and (not outside_quotes(tail) or not tail.endswith(('。', '！', '!', '？', '?'))):
            return None
        def review(text):
            return not self._unsafe(text) and self.apply(text) == text

        units, invalid = independent_units(
            voice, tail, Exchange(self.current_topic, self.last_reply), review)
        if invalid:
            return Projection('嗯。', speech)
        if not units:
            return None
        if not self._separable(speech, tail):
            return None
        accepted = ''.join(u.text for u in units)
        # A more specific proof can bind a complement to the same
        # predicate. Prefer that whole act to its shorter closed core.
        if len(units) == 1 and len(accepted) < len(voice):
            enriched = independent_response(speech, self.current_topic, _QUALIFIER)
            if (enriched and enriched.text.startswith(accepted[:-1] + '，')
                    and voice.startswith(enriched.text)):
                return Projection(enriched.text, speech)
        # Retain a richer jointly reviewed answer only when its opening
        # is itself established. A valid later unit must not save a
        # speculative first sentence, nor license a narrative by itself.
        # A narrative follow-up needs a separate source check for claims
        # about another person. The topic of the reaction cannot supply it.
        people = set('你他她').intersection(tail)
        independent = not tail or (
            (not people or self._grounded_question(tail) or _neutral_question(tail))
            and not _QUOTED.search(tail) and self.apply(tail) == tail)
        if (voice.startswith(accepted.rstrip('。！!')) and len(accepted) < len(voice)
                and not units[0].object_text and not self._unsafe(voice)
                and self.apply(voice) == voice):
            return None  # keep a complete, already accepted experience
        if independent and accepted.startswith(voice) and not any(u.residual for u in units):
            whole = self._project(draft)
            if whole.spoken and whole.text.startswith(accepted):
                return whole
        return Projection(accepted, speech)

    def _project(self, draft):
        """Keep speech separate from protocol data and independent of its elaboration.

        Fields define composition, not trust. Each part and their joint
        interpretation are subject to the same factual and scope checks.
        A dependent continuation cannot outlive a rejected first act.
        """
        if any(key in draft for key in ('voice:', 'voice：', 'continuation:', 'continuation：')):
            return Projection('嗯。')
        if not any(c in draft for c in '{}[]`'):
            # Plain text and structured speech share the same scope.
            opening, sep, tail = draft.strip().partition('。')
            if sep and tail.strip() and self._reversal(tail.strip()):
                return Projection('嗯。', draft)
            if self.dialogue and (line := self._authored(draft, '')):
                return Projection(line, draft)
            if self.dialogue and _QUOTED.match(draft):
                return Projection(self._line(draft, '') or '嗯。', draft)
            if not self.reacting:
                return Projection(self.apply(draft), draft)
            if (sep and tail.strip().startswith(('我想', '我还想', '我在想'))
                    and self.apply(opening + sep) == opening + sep and not _STORAGE.search(opening)):
                if self._scene(tail.strip()):
                    return Projection(draft, draft)
                if self._unsafe(tail) or _STORAGE.search(tail):
                    return Projection(opening + sep if not _QUALIFIER.search(opening) else '嗯。', draft)
            return Projection(self.apply(draft), draft)
        record = fields(draft, {'voice', 'continuation'})
        if not record:
            return Projection('嗯。')
        voice, tail = (record[k].strip() for k in ('voice', 'continuation'))
        speech = voice + tail
        if self.dialogue:
            if len(speech) > 300 or any(k in speech for k in ('voice:', 'voice：', 'continuation:', 'continuation：')):
                return Projection('嗯。')
            if line := self._authored(voice, tail):
                return Projection(line, speech)
            if _QUOTED.fullmatch(voice) and _QUOTED.fullmatch(tail):
                return Projection('嗯。', speech)
        if (self.reacting and self.single_quote and not self._reversal(speech)
                and not any(pattern.search(speech) for pattern in (_STORAGE, _REPORT, _DETAIL, _PAST, _HABIT))
                and (opinion := opinion_on_line(self.prompt, self.last_reply, _QUOTED, voice, tail))):
            return Projection(opinion.text, speech)
        if (self.reacting and len(speech) <= 300 and outside_quotes(speech) == speech
                and not _STORAGE.search(speech) and not _DETAIL.search(voice)
                and not _REPORT.search(speech) and not self._reversal(speech)
                and (wish := requested_preference(self.current_topic, voice, tail, self.scene))):
            return Projection(wish.text, speech)
        if (not self.reacting and not self.occasion and len(speech) <= 300 and voice.endswith(('。', '？', '?'))
                and not _QUALIFIER.search(tail) and not self._reversal(tail) and not _unsafe_frame(tail)
                and not _NEG.match(tail) and not _STORAGE.search(speech)
                and curiosity_object(voice, self.current) and self._unsafe(voice)):
            return Projection(voice, speech)
        if self.occasion and self.current and not tail and event_interest(voice, self.current[0], self.goal, self.season, self.constraint):
            return Projection(voice, speech)
        if (self.dialogue and not tail and len(voice) <= 160 and not set(voice).intersection('{}[]`')
                and len(list(_QUOTED.finditer(voice))) == 2
                and (lines := self._line(voice, tail))):
            return Projection(lines, speech)
        # A missing final stop is not permission to pass through a broken
        # field. A separately complete attitude is still auditable.
        if (not tail and len(voice) <= 120 and not any(c in voice for c in '{}[]`：:')
                and not voice.endswith(('。', '！', '？', '!', '?', '…'))
                and (attitude := self._curiosity(voice, tail))):
            return Projection(attitude, speech)
        if (not voice or len(speech) > 300
                or any(k in speech for k in ('voice:', 'voice：', 'continuation:', 'continuation：')) or any(c in speech for c in '{}[]`')
                or any(x and not x.endswith(('。', '！', '？', '!', '?', '…'))
                       and not (self.dialogue and _QUOTED.fullmatch(x)) for x in (voice, tail))
                or any(not outside_quotes(x) for x in (voice, tail) if x)):
            return Projection('嗯。')
        if self.dialogue and _QUOTED.match(voice):
            return Projection(self._line(voice, tail) or '嗯。', speech)
        # A spatial return modifies a concrete object. A retraction of
        # speech, a correction or an unresolved operator still binds both.
        if self.options and (choice := named_choice(voice, self.options, _QUOTED)):
            scope = re.sub(r'收回(?:原位|原处|抽屉|柜子|盒子)', '', outside_quotes(speech))
            if (scope and not self._reversal(scope) and not _unsafe_frame(scope)
                    and not _QUALIFIER.search(scope) and not _NEG.match(tail)
                    and not _STORAGE.search(speech) and not _NEG.match(voice.partition('，')[2])):
                if self.apply(speech) != speech or self.apply(voice) != voice:
                    return Projection(choice.text, speech)
        # A concessive link qualifies the continuation, not necessarily
        # the preceding act. A reversal or conditional still binds both.
        scope = tail.removeprefix('不过').removeprefix('但是')
        if tail and (self._reversal(tail) or _QUALIFIER.match(scope) or _unsafe_frame(scope)):
            # A condition can have a closed consequent even when the
            # first act contains a comma or an embedded alternative.
            independent = (not self.reacting and independent_intention(scope)
                           and not self._reversal(tail) and not _unsafe_frame(scope)
                           and not _STORAGE.search(speech) and not _NEG.search(scope)
                           and not _QUALIFIER.search(scope[2:]) and not _REPORT.search(scope)
                           and voice.startswith('我') and voice.endswith('。')
                           and not _QUALIFIER.search(voice))
            if (independent or self._separate_hypothesis(voice, scope)) and self.apply(voice) == voice:
                return Projection(voice, speech)
            return Projection('嗯。', speech)
        if not self.reacting:
            # The attitude and a later assessment can share a wire
            # field. A modifier needs its own proof before separation.
            first, comma, rest = voice.partition('，')
            if (comma and rest and not _NEG.match(rest) and not _NEG.match(tail)
                    and not _unsafe_frame(speech) and not self._reversal(speech)
                    and not any(c.search(speech) for c in (_QUALIFIER, _STORAGE, _QUOTED, _CAUSE))
                    and (self._unsafe(voice) or any(x in rest for x in ('一定', '肯定')))
                    and not self._unsafe(first + '。')):
                if self.occasion:
                    if event_interest(first + '。', self.current[0], self.goal, self.season, self.constraint):
                        return Projection(first + '。', speech)
                elif (not _SCOPE_EVENT.search(self.current_topic)
                      and outside_quotes(self.current_topic) == self.current_topic
                      and self.current_topic and self.current):
                    act = counted_interest(first, self.current)
                    if act:
                        return Projection(act.text, speech)
                    if _CHOICE.fullmatch(first) and any(x in rest for x in ('一定', '肯定')):
                        return Projection('嗯。', speech)
            if (self.current_topic and not self.occasion and voice.startswith('听你说')
                    and present_feeling(voice.partition('，')[2])):
                if (_NEG.match(tail) or _unsafe_frame(speech) or self._reversal(speech + self.current_topic)
                        or _QUALIFIER.search(speech + self.current_topic) or _STORAGE.search(speech)):
                    return Projection('嗯。', speech)
                act = quoted_reaction(voice, self.current_topic)
                if not act:
                    return Projection('嗯。', speech)
                if self._unsafe(voice) or self._unsafe(tail):
                    return Projection(act.text, speech)
            # The personal index alone cannot prove assertion scope:
            # it may include a clause inside a quote or a condition.
            if (self.personal and not self.occasion and not _NEG.match(scope)
                    and not _QUALIFIER.search(speech) and not _STORAGE.search(voice)
                    and not _unsafe_frame(tail) and not self._reversal(speech)
                    and not any(check.search(self.current_topic) for check in
                                (_QUOTED, _QUALIFIER, _REPORT, _NEG))
                    and outside_quotes(self.current_topic) == self.current_topic
                    and (act := elicited_reaction(voice, _SEPARATOR.split(self.current_topic)))
                    and act.evidence[1:] in self.personal
                    and not _SCOPE_EVENT.search(act.evidence)
                    and not any(c.endswith(('说', '说过', '问', '比如', '例如', '假设'))
                                for c in _SEPARATOR.split(self.current_topic))
                    and not set(self.current_topic).intersection('：:')
                    and (self._unsafe(voice) or self._unsafe(tail))):
                return Projection(act.text, speech)
            # A daily update does not endorse a quotation. Field boundaries
            # protect a complete reaction only, never its missing premise.
            if self._unsafe(voice) or _STORAGE.search(voice):
                first = self.apply(voice)
                if first == '嗯。' and (attitude := self._curiosity(voice, tail)):
                    first = attitude
                if first == '嗯。':
                    first = self._authored(voice, tail) or first
                return Projection(first, speech)
            if not tail:
                return Projection(self.apply(voice), speech)
            if self._unsafe(tail) or _STORAGE.search(tail):
                if _NEG.match(scope) or _QUALIFIER.search(voice):
                    return Projection('嗯。', speech)
                return Projection(self.apply(voice), speech)
            return Projection(self.apply(speech), speech)
        first = self.apply(voice)
        if first != voice or _STORAGE.search(voice):
            # A safe extraction still needs the surrounding scope.
            first = self._independent_voice(speech)
            if (not first and not _STORAGE.search(voice) and self._independent_statement(tail, speech)
                    and self.apply(tail) == tail):
                first = tail
            return Projection(first or '嗯。', speech)
        if not tail:
            return Projection(first, speech)
        if self._scene(tail):
            return Projection(speech, speech)
        combined = self.apply(speech)
        if combined == speech and not _STORAGE.search(tail) and self.apply(tail) == tail:
            return Projection(speech, speech)
        # Only a self-contained reaction can survive an unrelated loss.
        if (not _QUALIFIER.search(scope) and not _unsafe_frame(scope)
                and not _NEG.match(scope)
                and not _QUALIFIER.search(voice)
                and (combined.startswith(voice) or self._independent_voice(speech) == voice)):
            return Projection(voice, speech)
        return Projection('嗯。', speech)

    def apply(self, draft):
        # A deictic response is ambiguous if the draft has introduced
        # a different quote. Never use that quote to anchor the next line.
        if self.reacting and conflicting_quote(draft, self.endorsed):
            if _ENDORSEMENT.search(draft) or re.search(r'我(?:刚才)?说的|是我(?:说|写)', draft):
                return self._independent_voice(draft) or '嗯。'
        # An indirect polar question expresses curiosity without claiming
        # an outcome. Keep it on its own when the user appreciates a question.
        if self.endorsed:
            first = _END.match(draft)
            curious = first and _CURIOSITY.fullmatch(first[0])
            if (curious and not _STORAGE.search(first[0]) and _neutral_question(curious[1] + '？')
                    and not _DETAIL.search(curious[1]) and not _PAST.search(curious[1])
                    and not re.search(r'因为|所以|之前|之后|[“「‘"]|[他她]', curious[1])):
                return first[0]
        # A shorter replacement can still contain the same number of sentences.
        kept = []
        dropped = False
        for sentence in discourse(draft):
            if self.reacting and self._copied_roles(sentence):
                dropped = True
                continue
            if (response := self._reaction(sentence)) and (dropped or self._unsafe(sentence)):
                kept.append(response)
                dropped = True
            elif response := self._response(sentence):
                kept.append(response)
                dropped |= response != sentence
            elif self._unsafe(sentence):
                if question := self._independent_question(sentence):
                    kept.append(question)
                elif not dropped:
                    opening, *tail = re.split('[，,]', sentence, maxsplit=1)
                    opinion = _APPRAISAL.fullmatch(tail[0].strip()) if tail else None
                    if not kept and tail and (voice := self._independent_voice(draft)):
                        kept.append(voice)
                    elif opinion and any(opinion[1] in s and not _NEG.search(s) for s in self.current):
                        kept.append(opinion[0])
                    elif tail and (self._standalone(opening.strip()) or self._topic_opinion(sentence, opening)):
                        kept.append(opening.strip() + '。')
                dropped = True
            elif dropped and not kept and self._independent_statement(sentence, draft):
                kept.append(sentence.strip())
            elif (not dropped or _OPEN.search(sentence.strip()) or _neutral_question(sentence.strip())
                  or _SYMPATHY.fullmatch(sentence.strip())
                  or _CONCERN.fullmatch(sentence.strip())
                  or (_SELF.match(sentence.strip()) and '你' not in sentence)):
                kept.append(sentence)
        if not dropped:
            return draft
        result = ''.join(kept).strip()
        if (not result and self.occasion and self.current and not self._reversal(draft)
                and not _unsafe_frame(draft) and not _QUALIFIER.search(draft)
                and (act := event_response(draft, self.current[0], self.goal))):
            if act.mode != 'evaluation' or self._opinion(act.text.partition('，')[2][4:-1]):
                return act.text
        if result.endswith(('；', ';')):
            result = result[:-1] + '。'
        return result or '嗯。'


_MOTIVE = re.compile(r'^我[^。！？?]{1,36}[，,]是(?:因为|为了|想要?|怕)[^。！？?]{1,36}吗[？?]?$')
_REASON = re.compile(r'原因|为了|因为|目的|所以|想要|是想|是怕|(?<!刚)才|打算|希望|好让|出于')


class UnknownMotive:
    def apply(self, draft):
        if re.search(r'多半|另有|由头|肯定|其实是|大概|八成|显然|应该是|你是想|是想|可能是|不太像', draft):
            return '原因我还不清楚。'
        if re.match(r'^(?:对|是|是的|不是|没错|当然|不对|不是的)[。！!，,]', draft):
            return '原因我还不清楚。'
        return draft


def motive_review(text, archive):
    # Narrow tag question. Never decide from a preceding observation alone.
    if not _MOTIVE.fullmatch(text):
        return None
    prior = [e['text'] for t in archive.get('turns', ()) for e in t['entries'] if e['role'] == 'user']
    prior.extend(m['content'] for m in archive.get('memory', ()))
    if any(_REASON.search(s) for s in prior):
        return None
    return UnknownMotive()


def sharing_statement(text):
    if len(text) > 150:
        return text
    # Discard the uncertain report entirely. It cannot provide evidence.
    return re.sub(r'(?:^|(?<=[，,。]))(?:我)?没(?:注意|留意|看清|听清)有没有[^，,。？！?]{1,24}[，,。]',
                  '', _INVITATION.sub('', text))


_SCOPE_EVENT = re.compile(r'打算|准备|计划|决定|想|要|将|可能|应该|说|问|愿意|答应|如果|假如|希望')


def _personal_actions(text):
    for clause in _SEPARATOR.split(text):
        # Require an explicit first-person subject, including common
        # time adjuncts. Do not erase embedded actors in reported speech.
        actor = re.match(r'^(?:这次|这回|今天|刚才|后来)?我(.+)$', clause)
        if actor and '我' not in actor[1] and not _SCOPE_EVENT.search(actor[1]):
            yield from _parts(actor[1])


def sharing_review(text, archive):
    latest = _REPAIR.split(text)[-1]
    turns = archive.get('turns', ())
    visible = [item['text'] for item in turns[-1]['entries'] if item['role'] == 'assistant'] if turns else []
    last_reply = visible[0] if len(visible) == 1 else ''
    if feedback(text):
        personal = tuple(_personal_actions(latest))
        ref = approved_reference(text, turns)
        return SharingReview(tuple(_parts(latest)), (), True, ref[1] if ref else None,
                             personal, last_reply, ref[0] if ref else None,
                             single_quote=len(list(_QUOTED.finditer(text))) == 1, prompt=text,
                             current_topic=outside_quotes(text),
                             rationale=(None if archive.get('memory') or archive.get('persona')
                                        else Rationale.find(text, turns)),
                             options=alternatives(text, _QUOTED),
                             scene=tuple(e['text'] for turn in turns[-2:] for e in turn['entries']))
    if not text or len(text) > 150:
        return None
    motive = MOTIVE.fullmatch(text)
    absence = ABSENCE.fullmatch(text)
    if motive or absence:
        # A disclosed intention or constraint is itself an update. Do not
        # make review depend on incidental words in the reason.
        return SharingReview(tuple(_parts(text)), (), occasion=True,
                             goal=motive['reason'] if motive else '',
                             constraint=absence['reason'] if absence else '',
                             season=(motive['season'] or '') if motive else '')
    if resumed_sharing(text) and not _SKIP.search(text):
        return SharingReview(tuple(_parts(text)), ())
    if (_SKIP.search(text)
            or not (_PERSONAL.search(text) or _FEELING.search(text)
                    or _OBSERVED.search(_normalize(text.rstrip('。！!'))))
            or not re.search(r'了|过|着|刚|只|以前|当时|因为|这[次回]|有点|挺|很|不|没', text)):
        return None
    # Latest explicit correction supersedes earlier candidate support.
    lines = []
    lines.extend(entry['text'] for turn in reversed(archive.get('turns', ()))
                 for entry in turn['entries'] if entry['role'] == 'user')
    lines.extend(item['content'] for item in archive.get('memory', ()))
    evidence = []
    for line in lines:
        evidence.extend(reversed(list(_parts(line))))
        if _REPAIR.search(line):
            break
    return SharingReview(tuple(_parts(text)), () if _REPAIR.search(text) else tuple(evidence),
                         personal=tuple(_personal_actions(latest)), last_reply=last_reply, current_topic=text)

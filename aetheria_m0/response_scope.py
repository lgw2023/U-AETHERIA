"""Local evidence for a reaction. No authority beyond the submitted text.

An embedded phrase can be an object of attention without being testimony.
Resolve it before interpreting verbs inside the phrase. Never use a quoted
fragment as proof that the event it describes occurred.
"""
from dataclasses import dataclass
import re

from .expression import Act, discourse
from .meaning import _remove_one, _AFFECT, _TITLE, _FEELING, present_feeling
from .speech import outside_quotes


@dataclass(frozen=True)
class Span:
    source: str
    start: int
    end: int

    @classmethod
    def locate(cls, source, item):
        if not 2 <= len(item) <= 40 or not item.isalpha() or source.count(item) != 1:
            return None
        start = source.index(item)
        end = start + len(item)
        if outside_quotes(source[:start]) != source[:start] or not outside_quotes(source):
            return None
        return cls(source, start, end)

    def context(self):
        # Keep the entire governing sentence, including a preceding
        # condition or a later qualification within that sentence.
        before = re.split('[。！!？?]', self.source[:self.start])[-1]
        after = re.split('(?<=[。！!？?])', self.source[self.end:], 1)[0]
        return before, after


def textual_stimulus(line):
    """A citation governed by a perception/report and a finite reaction.
    If this shape is present, require a binding even on the legacy path.
    """
    words = _TITLE.search(line)
    if not words:
        return False
    nominal, comma, state = line[words.end():].partition('，')
    return (comma and nominal in ('这句', '这句话', '这几个字') and present_feeling(state)
            and line[:words.start()].endswith(('到', '过', '见', '告诉我', '说')))


def response_act(line, source):
    quoted = list(_TITLE.finditer(line))
    if len(quoted) != 1 or not line.endswith(('。', '！', '!')):
        return None
    q, = quoted
    item = q[q.lastindex]
    span = Span.locate(source, item)
    if not span:
        return None
    head, tail = line[:q.start()], line[q.end():]
    before, after = span.context()
    # Confirming an interpretation of my stance isn't agreeing with
    # somebody else's claim or a report of the user's feelings.
    if tail[:-1] in ('这件事', '这一点', '这个说法', '') and head.startswith('我'):
        predicate = head[1:].removeprefix('确实').removeprefix('也')
        for degree in ('很', '挺', '特别', '有点'):
            predicate = predicate.removeprefix(degree)
        if (predicate in ('在意', '喜欢', '看重', '欣赏', '好奇', '偏爱', '关心')
                and before == '你' + predicate + '的是' and after in ('。', '！', '!', '')
                and not set(item).intersection('你我他她') and '收回' not in source):
            return Act(line, 'assistant', item, 'stance', before + item)
    # A reading of the current message may refer to words in a report.
    # The pronoun is an optional subject, never a dropped modal. Preserve
    # scope on both sides and refuse embedded or fragmentary predicates.
    nominal, comma, state = tail.partition('，')
    if (head in ('听到', '读到', '看到') and comma and nominal in ('这句', '这句话', '这几个字')
            and present_feeling(state) and not set(item).intersection('我你他她')
            and after.startswith(('，', '。', '！', '!'))
            and not any(x in before + after for x in ('如果', '假如', '要是', '才怪', '反话', '收回', '？'))):
        frame, _, actor = before.rpartition('，')
        if actor in ('', '他', '她', '我', '他们', '她们') and (
                not frame or frame.endswith(('说', '告诉我', '说了', '转述'))):
            return Act(line, 'assistant', item, 'wording', before + item + after)
    return None


def independent_response(text, source, qualifier):
    """Recover a whole, evidenced first act only. A later correction,
    dependency or broken boundary prevents independent projection.
    """
    lines = list(discourse(text))
    if not lines or ''.join(lines) != text:
        return None
    rest = outside_quotes(text[len(lines[0]):])
    # Only the interrogative operator of an independent question
    # scopes locally. A condition, a retraction or a dependent tail
    # still binds the entire response, regardless of wire fields.
    question = (len(lines) == 2 and rest.endswith(('？', '?'))
                and rest.startswith(('你', '他', '她')) and ('有没有' in rest or '什么' in rest))
    scope = rest[:-1] if question else rest
    if (qualifier.search(scope) or scope.startswith(('不', '没', '但', '可', '只有', '只要', '除非'))
            or any(x in scope for x in ('才算', '才会', '收回', '说反', '玩笑', '骗你', '并非'))):
        return None
    act = (response_act(lines[0], source) or sympathetic_act(lines[0], source, qualifier)
           or change_of_heart(lines[0], source) or attributed_reaction(lines[0], source)
           or depicted_subject(lines[0], source) or Stimulus.effect(lines[0], source)
           or changed_expectation(lines[0], source))
    if act:
        return act
    # A following reaction can be grounded directly in a change of
    # understanding supplied by the user. Do not project either a lost
    # premise or the assistant's independent imagined completion.
    if len(lines) > 2 or qualifier.search(text) or not lines[-1].endswith('。'):
        return None
    earlier, transition, outcome = source.partition('结果')
    state, comma, belief = lines[-1][:-1].partition('，')
    if (not transition or not outcome or '以为' not in earlier or not comma
            or not belief.startswith('以为') or not belief.isalpha()
            or not state.startswith('我') or not state.endswith('了一下')
            or any(x in text + source for x in ('没有以为', '才怪', '反话', '只有', '除非', '只要'))
            or outside_quotes(source) != source or outside_quotes(text) != text):
        return None
    subject = re.split('[，,。]', earlier.partition('以为')[0])[-1]
    emotion = state[1:-3].removeprefix('也').removeprefix('还').removeprefix('跟着')
    if (subject.startswith('我') and subject[1:] in ('', '刚才', '还', '刚刚', '本来')
            and _FEELING.fullmatch(emotion)):
        return Act(state + '。', 'assistant', transition + outcome, 'experience', source)
    return None


@dataclass(frozen=True)
class Observation:
    predicate: str
    object: str

    @classmethod
    def disputed(cls, previous, question):
        """Bind a perceptual predicate to an affirmative *assistant*
        clause. An embedded speaker, conditional or question won't do.
        """
        for verb in ('看过', '读过', '听过', '见过', '看见', '听见', '看到', '听到'):
            if verb not in question or previous.count(verb) != 1:
                continue
            sentence = next((s for s in discourse(previous) if verb in s), '')
            if not sentence.endswith(('。', '！', '!')) or outside_quotes(sentence).count(verb) != 1:
                return None
            subject, _, rest = sentence.partition(verb)
            if subject.removeprefix('不过').removeprefix('但是') not in ('我', '我只', '我确实', '我已经'):
                return None
            obj = re.split('[，,。！!]', rest, 1)[0].removeprefix('了').removeprefix('你说的')
            title = _TITLE.fullmatch(obj)
            if title:
                obj = title[title.lastindex]
            if (obj.isalpha() and 2 <= len(obj) <= 20 and '才怪' not in sentence
                    and not set(obj).intersection('我你他她吗呢')):
                return cls(verb, obj)
        return None

    def correction(self, draft, question):
        """A denial of access can stand without the reported content.
        A separate recantation may quote the predicate (not a whole
        historical assertion). Do not reconstruct the missing original.
        """
        lines = list(discourse(draft))
        if (not lines or ''.join(lines) != draft or not outside_quotes(draft)
                or any(w in outside_quotes(draft) for w in
                       ('如果', '要是', '反话', '只是说笑', '收回', '才怪', '开玩笑', '说反', '除非', '不过', '其实'))):
            return None
        first = lines[0]
        if not first.endswith(('。', '！', '!')):
            return None
        denial, sep, attribution = first[:-1].removeprefix('没有，').partition('，')
        prefix, _, item = denial.partition(self.predicate)
        if (prefix not in ('我没', '我没有', '我并没', '我并没有', '我未曾')
                or len(item) < 2 or not self.object.endswith(item)
                or self.predicate + item not in question):
            return None
        if sep and not attribution.startswith(('只听', '只是听', '只知道', '只是你', '只是看', '是听')):
            return None
        kept = first[:len(first)-len(attribution)-int(bool(sep))-1] + '。'
        if len(lines) > 1:
            line = lines[1]
            quote = _TITLE.search(line)
            if (quote and quote[quote.lastindex] == self.predicate
                    and line[:quote.start()] in ('说', '我说', '刚才说', '我刚才说')
                    and line[quote.end():] in ('是我说过头了。', '是我说错了。', '不准确。', '没有依据。')):
                kept += line
        return kept


def praise_response(text, praise, qualifier):
    """Only a complete evaluation of the specifically praised wording can
    stand without its elaboration. Never detach a bare emotional predicate.
    """
    if not praise or present_feeling(text, praise):
        return text
    head, sep, tail = text.partition('，')
    if (sep and head.startswith('我') and '喜欢' in head and head.endswith(('说法', '词', '名字', '句话'))
            and tail.endswith('。') and tail[:-1].isalpha()
            and not qualifier.search(tail) and not any(x in tail for x in (
                '你', '他', '她', '不', '没', '但', '才', '只', '除非', '因为', '反悔', '改口', '玩笑'))):
        return head + '。'
    return text


def modal_report(source, draft):
    """Quote a possibility as a possibility, independently of its truth.

    A real-world yes/no isn't warranted by a conversational record. Only
    project a complete metalinguistic clause with the original operator
    in scope, directly from the immediately paired user turn.
    """
    if not outside_quotes(draft) or any(w in draft + source for w in (
            '才怪', '收回', '说反', '开玩笑', '并非', '反话', '除非', '更正', '说错', '不对')):
        return None
    units = list(discourse(draft))
    if not units or ''.join(units) != draft:
        return None
    if units[0] in ('没发生过。', '没有发生过。', '没有。'):
        units.pop(0)
    if not units or not units[0].endswith(('。', '；', ';')):
        return None
    clause = units[0][:-1]
    quote = _TITLE.search(clause)
    if (not quote or clause[:quote.start()] not in ('你说的是', '你刚才说的是', '你刚才说')
            or clause[quote.end():] not in ('，那是假设', '，这是假设', '，那是猜测', '，这是一种可能')):
        return None
    item = quote[quote.lastindex]
    # Locate on the outer record: earlier quotes change offsets but
    # cannot lend their own speaker to this unquoted speculation.
    span = Span.locate(outside_quotes(source), item)
    if not span or not item.startswith(('也许', '可能', '说不定', '没准', '或许')) or len(item) < 5:
        return None
    before, after = span.context()
    if before not in ('', '可', '但', '不过', '但是'):
        return None
    follow = after.removeprefix('呢')
    if follow not in ('', '。', '！', '，你觉得呢？', '，你怎么看？'):
        if (not follow.startswith(('，你觉得', '，你还觉得', '，你认为'))
                or not follow.endswith('吗？') or not follow[2:-1].isalpha()):
            return None
    return clause + '。'


def sympathetic_act(sentence, source, qualifier):
    """The beneficiary of an emotion isn't its experiencer.

    Bind an optional duration to an explicit user-owned action in
    the same sentence as the disclosed state. No new duration, actor
    or inference of a completed plan is licensed by the reaction.
    """
    if (not sentence.endswith('。') or outside_quotes(source) != source
            or outside_quotes(sentence) != sentence):
        return None
    lead, sep, adjunct = sentence[:-1].partition('，')
    subject, benefactive, affect = lead.partition('替你')
    if not benefactive or not subject.startswith('我'):
        return None
    manner = _remove_one(subject[1:], ('听着', '听了', '读着', '读了'))
    additive = _remove_one(manner, ('也', '还', '倒'))
    degree = _remove_one(additive, ('有点', '挺', '很'))
    if degree or not (_FEELING.fullmatch(affect) or affect in ('可惜', '惋惜')):
        return None
    # An attitudinal benefactive never attributes that emotion to
    # the other person. A following reason is a separate assertion.
    if (qualifier.search(adjunct) or adjunct.startswith(('不', '没', '但', '可', '只', '要', '是因为'))
            or any(x in adjunct for x in ('除非', '只要', '才算', '才会', '收回', '说反', '玩笑', '骗你', '并非'))):
        return None
    for unit in discourse(source):
        state, _, reason = unit.rstrip('。！!').partition('，')
        # An omitted experiencer is resolved only after a first-person
        # statement and without another potential subject in this unit.
        prior, changed, feeling = state.partition('才觉得')
        if (changed and ('了' in prior or prior.endswith('后')) and prior.isalpha() and source.startswith('我')
                and not set(prior).intersection('他她你说问没不')):
            state = '我' + feeling
        if not unit.endswith(('。', '！', '!')) or not _AFFECT.fullmatch(state.replace('我其实', '我', 1)):
            continue
        verb = adjunct.removesuffix('了那么久')
        bound = (sep and verb != adjunct and 1 <= len(verb) <= 2 and verb.isalpha()
                 and reason.startswith(verb) and reason.endswith(verb + '了很久')
                 and reason.isalpha() and not set(reason).intersection('没不才问说'))
        return Act(sentence if bound else lead + '。', 'assistant', 'user', 'sympathy', unit)
    return None


def change_of_heart(sentence, source):
    """A whole trajectory with two distinct, current stimuli.

    Neither the initial affect nor the qualification stands on its own.
    The trigger has to be a complete first-person disclosure, not a
    clause embedded in a report, negation, question or future plan.
    """
    parts = sentence.rstrip('。').split('，')
    if (len(parts) != 3 or not sentence.endswith('。') or outside_quotes(source) != source
            or outside_quotes(sentence) != sentence):
        return None
    initial, stimulus, outcome = parts
    subject, link, reaction = initial.partition('为')
    if (subject not in ('我本来', '我原本', '我本来还', '我原本还')
            or not link or not reaction.endswith('了一下') or not stimulus.startswith('听你说')):
        return None
    mood = next((m for m in _FEELING.finditer(reaction) if reaction[m.end():] == '了一下'), None)
    if not mood:
        return None
    object_ = reaction[:mood.start()]
    literal = stimulus[3:]
    if (not object_.isalpha() or not literal.isalpha() or len(object_) < 2 or len(literal) < 2
            or set(object_ + literal).intersection('你我他她说问')
            or source.count(object_) != 1 or source.count(literal) != 1):
        return None
    earlier, _, later = source.partition(object_)
    if (not earlier.endswith(('选了', '是'))
            or not later.startswith(('。', '！', '，')) or '我' + literal not in later
            or any(x in earlier + later for x in ('要是', '假如', '如果', '才怪', '反话', '不是', '可能', '没说'))
            or not any(c == '我' + literal for c in re.split('[，。！]', later))):
        return None
    result = outcome.removeprefix('就').removeprefix('先')
    if not result.startswith('不那么') or not result.endswith('了'):
        return None
    if not (_FEELING.fullmatch(result[3:-1]) or result[3:-1] == '得意'):
        return None
    return Act(sentence, 'assistant', object_, 'transition', source)


def dependent_assessment(text, kept, source):
    """Keep a preference and an independent first-person criterion.

    The criterion is an embedded A-not-A question, with no positive
    assertion about the quality. Its anchor must survive verbatim.
    """
    if (not kept.startswith('我') or not kept.endswith('。') or not text.startswith(kept)
            or not source or outside_quotes(text) != text or outside_quotes(source) != source):
        return None
    _, selected, item = kept[:-1].partition('你选')
    if (not selected or not item.isalpha() or source.count('我选' + item) != 1
            or not any(c in ('我选' + item, '不过我选' + item) for c in re.split('[，。！]', source))
            or kept.partition('你选')[0] not in ('我喜欢', '我也喜欢', '我偏爱', '我有点偏爱', '我更喜欢')):
        return None
    frame, dash, tail = text[len(kept):].partition('——')
    if (not dash or not frame or not tail.endswith('。') or not tail[:-1].isalpha()
            or any(x in text + source for x in ('只要', '如果', '假如', '要是', '除非', '收回', '才怪',
                                               '其实不', '开玩笑', '说反', '反话', '不喜欢', '不选'))
            or set(frame).intersection('。！？；;?!但却')):
        return None
    topic, person, evaluation = tail[:-1].partition('我')
    if not person or evaluation.removeprefix('倒') not in ('没那么在意', '不怎么在意', '不太在意', '不在意'):
        return None
    left, neg, right = topic.partition('不')
    # Disyllabic predicates can repeat just the first syllable before
    # the negation. Neither reading decides the embedded question.
    repeat = right if left.endswith(right) else right[:1]
    if (neg and 1 <= len(right) <= 2 and left.endswith(repeat) and 2 <= len(left)-len(repeat) <= 4
            and not set(topic).intersection('你我他她谁说来去没过了才')):
        return Act(kept + tail, 'assistant', item, 'preference', '我选' + item)
    return None


@dataclass(frozen=True)
class Rationale:
    """A past reason is evidence about my speech, never about the world.

    The last question can own a different object than the preceding
    feedback. Only a unique, complete causal choice from an admitted
    assistant turn can support an attributed citation. A position is a
    generation hint; delivery requires the actual selected words.
    """
    index: int
    sentence: str

    @classmethod
    def find(cls, question, turns):
        parts = re.split('[。！？!?]', outside_quotes(question).rstrip('？?'))
        if len(parts) < 2 or not question.endswith(('？', '?')):
            return None
        tail = parts[-1]
        if (not tail.startswith(('你还记得', '你记得', '你当时', '你那时'))
                or not any(x in tail for x in ('为什么', '怎么会', '什么原因'))
                or not any(x in tail for x in ('改', '换', '选', '决定'))
                or set(tail).intersection('我他她谁…')):
            return None
        found = []
        for i, turn in enumerate(turns):
            entries = turn['entries']
            if [e['role'] for e in entries] != ['user', 'assistant']:
                continue
            text = entries[-1]['text']
            if (outside_quotes(text) != text or any(x in text for x in
                    ('假如', '如果', '要是', '除非', '才怪', '反话', '收回', '说错', '玩笑', '撤销', '更正'))):
                continue
            units = list(discourse(text))
            for position, unit in enumerate(units):
                line = unit.strip()
                reason, link, choice = line.partition('，所以')
                # Do not stop at a plausible first choice if the same
                # turn continues with a correction or a later outcome.
                if (position == len(units) - 1 and link and reason and line.endswith('。')
                        and len(line) <= 100 and text.count(line) == 1
                        and line[:-1].replace('，', '').isalpha()
                        and not set(line).intersection('你他她说问讲听看')
                        and choice.count('我') == 1 and '我' not in reason
                        and choice.rpartition('我')[2].startswith(('选', '改选', '改投', '改用', '改走', '决定', '换成'))
                        and not any(w in line for w in ('记忆', '已经', '之前', '可能', '不选', '指令'))):
                    found.append(cls(i, line))
        return found[0] if len(found) == 1 else None

    def citation(self, draft):
        # A reply can contrast several moments. The attribution has
        # to start a new clause and be closed by this exact quote.
        if (len(draft) > 500 or not outside_quotes(draft) or draft.count(self.sentence) != 1
                or any(w in draft for w in ('如果', '假设', '要是', '才怪', '反话', '说反', '并非'))
                or set(draft).intersection('{}[]`')):
            return None
        for quote in ('“' + self.sentence + '”', '「' + self.sentence + '」'):
            before, sep, after = draft.partition(quote)
            if not sep or not outside_quotes(before):
                continue
            boundary = max(before.rfind(c) for c in '。！？!?，,；;')
            lead = before[boundary+1:].strip()
            if (after.lstrip().startswith(('，', '才', '只', '的话', '不对', '是错', '并不'))
                    or any(x in before[before.rfind('。')+1:] for x in ('他说', '她说', '否认', '假装', '并不'))):
                continue
            # Identify the reporting predicate independently of the
            # adverb and the optional location of the visible record.
            attribution = _remove_one(lead.rstrip('：:'), ('归档里', '对话里', '记录里', '当时'))
            if attribution.startswith('我'):
                predicate = _remove_one(attribution[1:], ('当时', '那时', '之前', '明确', '当初'))
                if predicate in ('说的是', '说', '说过', '是这么说的', '的答复是', '的理由是', '的回答是'):
                    return lead + quote + ('。' if after.startswith('。') else '')
            if attribution in ('的理由是', '从记录里能看到当时写下的理由'):
                return lead + quote + ('。' if after.startswith('。') else '')
        return None


def attributed_reaction(line, source):
    """The partner explicitly supplied a direct quote. Preserve
    its speaker, wording and immediate evaluation together. An
    embedded first person belongs to the original speaker.
    """
    words = list(_TITLE.finditer(line))
    if len(words) != 1 or not outside_quotes(source) or not line.endswith('。'):
        return None
    quote, = words
    speaker, mention, rest = line[:quote.start()].partition('那句')
    if (not mention or rest or not speaker.isalpha() or not 2 <= len(speaker) <= 5
            or set(speaker).intersection('你我他说她') or source.count(speaker) != 1
            or source.count(quote[0]) != 1 or set(quote[0]).intersection('。！？；;')):
        return None
    before, _, after = source.partition(quote[0])
    context = re.split('[。！!？?]', before)[-1]
    if (not after.startswith(('。', '！', '!')) or not context.endswith(('原话是', '原话是：'))
            or not outside_quotes(before) or any(w in source for w in
                ('如果', '猜', '大概', '好像', '假如', '转述', '可能', '编的', '不记得', '反话', '不是'))):
        return None
    intro, _, predicate = context.partition(speaker)
    if (intro not in ('', '上回', '上次', '昨天', '刚才', '上周', '今天', '后来')
            or not predicate.startswith(('说', '告诉我', '叫我', '问我', '邀请我', '的原话是'))
            or predicate.count('，') > 1 or any(w in predicate for w in ('他', '她', '转', '听', '别人'))):
        return None
    reading, sep, elaboration = line[quote.end():-1].partition('，')
    if (not reading.startswith(('听着', '读着')) or not reading.endswith('的')
            or _remove_one(reading[2:-1], ('挺', '很', '有点', '还挺')) not in
            ('轻松', '松快', '暖', '暖和', '温柔', '亲切', '有趣', '可爱', '心酸', '难受', '踏实')
            or (sep and (not elaboration.startswith(('像', '好像')) or not elaboration.isalpha()))):
        return None
    return Act(line[:quote.end()] + reading + '。', 'assistant', speaker, 'wording', context + quote[0])


def depicted_subject(line, source):
    """Resolve a question about an image by its classifier and
    descriptive noun phrase. No past action by the user is implied.
    """
    head, verb, complement = line.partition('好奇')
    if not verb or not present_feeling(head + verb + '。') or not line.endswith('。'):
        return None
    topic, wh, attribute = complement[:-1].partition('什么')
    if not wh or attribute not in ('姿势', '架势', '表情', '样子') or not topic.startswith(('那', '这')):
        return None
    noun = topic.removesuffix('摆了').removesuffix('做了').removesuffix('是').removesuffix('到底')
    if (not noun.isalpha() or len(noun) < 4 or noun[1] not in '只个条匹头位'
            or set(noun).intersection('你我他她们过了') or source.count(noun[2:]) != 1):
        return None
    for unit in re.split('[，,。！!]', outside_quotes(source)):
        location, copula, obj = unit.partition('是')
        if (copula and location in ('正面', '背面', '上面', '图上', '画上', '封面', '里面')
                and obj.removeprefix('一').startswith(noun[1])
                and _remove_one(obj.removeprefix('一')[1:], ('特别', '很', '挺')) == noun[2:]):
            return Act(line, 'assistant', noun, 'question', unit)
    return None


@dataclass(frozen=True)
class Stimulus:
    """An aligned reference to a disclosure is weaker than a quotation.

    Matching here can license the effect on the speaker only. Never use
    it to attest the stimulus as reported fact, evidence or a quotation.
    """
    source: str
    content: str

    @classmethod
    def indirect(cls, sentence, source):
        if (outside_quotes(source) != source
                or not sentence.startswith(('听你说', '读到你说', '听你讲'))):
            return None
        item = _remove_one(sentence, ('读到你说', '听你说', '听你讲'))
        if not item.isalpha() or not 5 <= len(item) <= 48:
            return None
        normalized = []
        for unit in discourse(source):
            if not unit.startswith('我') or not unit.endswith(('。', '！', '!')):
                continue
            # Only compress a degree on the matrix attitude and a
            # temporal connective. Never skip negation or change tense.
            phrase = unit[1:-1].replace('的时候', '时')
            before, stance, complement = phrase.partition('觉得')
            if not stance or before.count('，') or not complement:
                continue
            if any(t in phrase for t in ('她', '他', '你', '问', '听说', '转述', '原话', '如果', '才怪')):
                continue
            body = before.removesuffix('有点') + stance + complement.removeprefix('，')
            if item in (body, body.removesuffix('我')):
                normalized.append(cls(unit, item))
        return normalized[0] if len(normalized) == 1 else None

    @staticmethod
    def unbound(sentence, source):
        prefix, sep, effect = sentence.partition('，')
        return (sep and prefix.startswith(('听你说', '读到你说', '听你讲'))
                and effect.startswith('我心里也跟着') and not Stimulus.indirect(prefix, source)
                and _TITLE.search(prefix) is None)

    @staticmethod
    def effect(sentence, source):
        stimulus, sep, reaction = sentence.partition('，')
        if not sep or not reaction.startswith('我心里') or not reaction.endswith('。'):
            return None
        if not present_feeling(reaction.replace('心里也跟着', '心里', 1)):
            return None
        witness = Stimulus.indirect(stimulus, source)
        if witness:
            return Act(reaction, 'assistant', witness.content, 'experience', witness.source)
        return None


def changed_expectation(sentence, source):
    """Resolve a counter-expectation as a unit, including both sides of
    its comparison. An anticipated utterance is not a report of one.
    """
    clauses = sentence.rstrip('。').split('，')
    if len(clauses) != 3 or not sentence.endswith('。') or outside_quotes(source) != source:
        return None
    expectation, stimulus, judgement = clauses
    thought, modal, prediction = expectation.partition('你会说')
    if not modal or thought not in ('我本来以为', '我原以为', '我还以为'):
        return None
    topic, degree, imagined = prediction.partition('有多')
    if (not degree or not topic.isalpha() or not 2 <= len(topic) <= 12
            or not (_FEELING.fullmatch(imagined) or imagined in ('懊恼', '沮丧', '失望'))):
        return None
    quote = _TITLE.search(stimulus)
    if (not quote or stimulus[:quote.start()] not in ('听到', '读到', '看到')
            or stimulus[quote.end():] not in ('两个字', '这个词', '这几个字')):
        return None
    word = quote[quote.lastindex]
    span = Span.locate(source, word)
    if not span or (stimulus.endswith('两个字') and len(word) != 2):
        return None
    before, after = span.context()
    # Discovery can introduce the speaker's own reported state,
    # never a third person's claim about that state.
    frame, _, state = re.split('[，,]', before)[-1].rpartition('才发现')
    disclosure = _remove_one(state, ('我其实', '我'))
    if (not state.startswith('我') or set(frame).intersection('他她你谁说问没不')
            or disclosure not in ('有点', '很', '挺', '')
            or not after.removeprefix('自己').startswith(topic)
            or any(k in before + after for k in ('要是', '如果', '才怪', '假如', '听说', '反话', '？'))):
        return None
    subject, contrast, predicate = judgement.partition('比')
    alternative, scalar, evaluation = predicate.partition('还')
    if (not contrast or not scalar or evaluation not in ('真实', '诚实', '真切', '动人', '重要', '难得')
            or not alternative.isalpha() or not 2 <= len(alternative) <= 10
            or not any(t == '没' + alternative.removesuffix('了') or
                       t.startswith('没' + alternative.removesuffix('了') + '跟')
                       for t in re.split('[，。！]', after))
            or _remove_one(subject, ('反倒觉得', '反而觉得', '我倒觉得')) != '这份' + word):
        return None
    return Act(sentence, 'assistant', word, 'perspective', before + word + after)

"""Constituents of an expressive reply, grounded only in visible text."""
from dataclasses import dataclass
import re

from .meaning import present_feeling, _FEELING
from .speech import outside_quotes


@dataclass(frozen=True)
class Act:
    text: str
    speaker: str
    target: str
    mode: str
    evidence: str


def reaction(voice, praise, explanation, owner, question, qualifier):
    """Scope negation to its predicate. A denied implication is compatible
    with liking a compliment. A denial of the feeling itself is not.
    """
    if not voice or not praise or not present_feeling(voice, praise):
        return None
    if qualifier.search(owner) or not outside_quotes(explanation):
        return None
    for clause in re.split('[，,。；;！!]', outside_quotes(explanation)):
        if not qualifier.search(clause):
            continue
        # Demand a closed propositional complement in a different domain.
        relation = next((x for x in ('并不表示', '并不意味着', '并不代表', '并不等于',
                                       '并不是在判断', '并不是在说', '并不是说', '并不是断言')
                         if clause.startswith(x)), None)
        if not relation:
            return None
        proposition = clause[len(relation):]
        if (not proposition or qualifier.search(proposition) or '我' in proposition
                or (not proposition.startswith('你') and _FEELING.search(proposition))
                or any(x in proposition for x in ('心情', '感受', '反应', '心里', '才怪'))):
            return None
        if proposition.startswith('你') and len(proposition) > 2:
            continue
        if not any(proposition[i:i+2] in explanation.split(relation, 1)[0] + owner + outside_quotes(question)
                   for i in range(len(proposition) - 1)):
            return None
    return Act(voice, 'assistant', 'praise', 'experience', praise)


def imagined_object(text, goal):
    lead, comma, body = text.partition('，')
    if not comma or lead not in ('我想知道', '我好奇', '我有点好奇'):
        return None
    # A question about the user's image of a proposed object does
    # not entail its existence. Keep every modifier of the object,
    # allowing only an indefinite determiner to be omitted.
    if goal.startswith(('想看', '想尝', '想找', '想买', '想听', '想喝', '想闻')):
        noun = re.sub('^一[件个只张本把幅碗杯首块朵座]', '', goal[2:])
        subject, frame, unknown = body.partition('在你心里')
        if (frame and subject == noun and noun.isalpha() and len(noun) >= 2
                and not set(noun).intersection('你我他她了过')
                and unknown in ('是什么样子的', '是什么样子', '是什么样的', '是什么颜色', '是什么味道')):
            return Act(text, 'assistant', noun, 'question', goal)
    return None


def resolve_determiner(obj, body):
    if len(obj) > 2 and obj.startswith('一') and body.startswith(('那', '这')):
        return '一' + body[1:]
    return body


def event_interest(text, occasion, goal, season, constraint):
    """Accept an indirect open question only if its entire subject is
    the occasion, and its complement has no room for another event.
    """
    head, verb, body = text.rstrip('。！？!?').partition('好奇')
    if not verb or not present_feeling(head + verb + '。'):
        return None
    body = body.lstrip('，,')
    # A person can be the object of a need without the errand ever
    # happening. License an open topic only, not a predicate about them.
    if constraint:
        party = constraint.partition('去接')[2]
        name = body.removesuffix('当时的情况')
        if (name != body and 2 <= len(name) <= 4 and party.endswith(name)
                and not set(party).intersection('你我他她了没不过')):
            return Act(text, 'assistant', name, 'question', constraint)
    # In a question about a hypothetical sensory quality the subject
    # may instead be the complete intended object. No actor or outcome.
    if goal.startswith(('想看', '想尝', '想找', '想买', '想听', '想喝', '想闻')):
        obj = goal[2:]
        body = resolve_determiner(obj, body)
        if (len(obj) >= 2 and body.startswith(obj) and not set(obj).intersection('你我他她了过')
                and not any(x in obj for x in ('因为', '后来', '已经', '觉得'))):
            rest = body[len(obj):]
            if season:
                rest = rest.removeprefix('在' + season + '天').removeprefix('在' + season + '季')
            rest = re.sub(r'^(?:喝|吃|听|看|闻|摸)起来', '', rest).removeprefix('会')
            if rest in ('是什么味道', '是什么样子', '是什么声音', '是什么感觉', '是什么样的', '怎么样'):
                return Act(text, 'assistant', obj, 'question', goal)
    for start in range(len(occasion)):
        topic = occasion[start:]
        if not topic.startswith(('那场', '那次', '那回')) or not body.startswith(topic):
            continue
        predicate = body[len(topic):].removeprefix('原本').removeprefix('会')
        if predicate in ('怎样', '怎么样', '是什么样子', '是什么样的', '是什么样', '如何'):
            return Act(text, 'assistant', topic, 'question', occasion)
    return None


def dialogue_parts(text, quote, scene):
    """An inserted stage direction is neither a line nor evidence.
    Recover complete utterances only for the same turn of direct speech.
    """
    matches = list(quote.finditer(text))
    if not matches or matches[0].start() or not outside_quotes(text):
        return ()
    first = matches[0]
    if len(matches) == 1:
        return (first,)
    if len(matches) != 2 or matches[1].end() != len(text):
        return ()
    second = matches[1]
    bridge = text[first.end():second.start()]
    # Only a short, third-person stage movement anchored in the scene.
    subject, mark, action = bridge.partition('把')
    if (not mark or not 2 <= len(subject) <= 6 or not any(subject in s for s in scene)
            or not subject.isalpha() or set(subject).intersection('你我他她')
            or not re.fullmatch(r'[一-鿿]{0,6}(?:头|手|脸|身子)(?:又)?(?:偏|侧|转|抬|低|摇)了(?:一点|一下)，', action)
            or set(action).intersection('你我他她不没')):
        return ()
    return first, second


def addresses_character(sentence, prior):
    """Bind a second-person question to an explicit fictional vocative.
    A question mark alone never clears a statement about the listener.
    """
    name, comma, question = sentence.partition('，')
    # An addressed prop is not an action by the listener. Require a
    # visible possessor relation, without an event predicate.
    place, link, description = name[1:].partition('的')
    noun, degree, quality = description.partition('那么')
    if (comma and name.startswith('你') and link and len(place) >= 2 and place in prior
            and noun and noun in prior.split(place, 1)[1] and degree and len(quality) == 1
            and not set(name[1:]).intersection('你我他她了过')
            and question.startswith(('能', '可以', '愿意')) and question.endswith(('吗？', '吗?'))
            and question[1:-2].isalpha() and not set(question[1:]).intersection('你他她了过')):
        return True
    if (not comma or not 1 <= len(name) <= 6 or name not in prior or not name.isalpha()
            or set(name).intersection('你我他她') or not question.startswith('你')
            or not question.endswith(('？', '?')) or not question[1:-1].isalpha()
            or set(question[1:]).intersection('你我他她了过') or not question[1:-1]):
        return False
    return question[1:].removeprefix('也').startswith(('是', '能', '会', '愿意', '想'))


def event_response(draft, occasion, goal):
    """Bind one independent opening to a particular phase, not merely to
    the event name. Never infer attendance, a decision, or the reason.
    """
    body, stop, _ = draft.partition('。')
    if not stop:
        return None
    if goal:
        topic, comma, appraisal = body.partition('，')
        if topic == goal and comma and appraisal.startswith(('这个念头', '这个想法', '这个理由')):
            return Act(body + stop, 'assistant', topic, 'evaluation', goal)
        if goal.startswith(('想看', '想找', '想买')) and len(goal) >= 4 and body == goal[2:] + '啊':
            return Act(body + stop, 'assistant', goal[2:], 'echo', goal)
        return None
    # A real absence is not a failed attempt. Do not invent effort,
    # priority, or the user's reaction to missing the occasion.
    source = re.fullmatch(r'(?:(春天|夏天|秋天|冬天))?(那[次场回])([一-鿿]+)', occasion)
    if not source:
        return None
    season, unit, event = source.groups()
    for topic in (occasion, unit + event, event):
        rest = body.removeprefix('原来是这样，').removeprefix(topic)
        if rest == body.removeprefix('原来是这样，'):
            continue
        if rest.removeprefix('就') in ('错过了', '没去') or (
                season and rest == '就留在那个' + season + '了'):
            return Act(body + stop, 'user', topic, 'absence', occasion)
    return None


def exchange(text, quote, invitation):
    """Read a pair of attributed turns as a single creative unit.
    Both speakers must be parallel count phrases in the requested cast.
    Neither the outer narration nor a lone answer is deliverable.
    """
    spans = list(quote.finditer(text))
    if len(spans) != 2 or not outside_quotes(text):
        return ()
    first, second = spans
    lead = text[:first.start()].rstrip('：:')
    bridge = text[first.end():second.start()].strip('，,：:')
    if not lead.endswith(('问', '说')) or not bridge.endswith(('答', '说', '回')):
        return ()
    speaker = lead.split('：')[-1][:-1]
    if (len(speaker) != 2 or not speaker.startswith('一') or not speaker.isalpha()
            or bridge[:-1] != '另' + speaker or '两' + speaker[1] not in invitation
            or text[second.end():] not in ('', '。')):
        return ()
    prefix = lead[:-len(speaker)-1]
    if prefix:
        label = prefix.removesuffix('我这样写：')
        if label == prefix or not label or label not in invitation:
            return ()
    return tuple(Act(m[0], who, to, 'dialogue', invitation)
                 for m, who, to in ((first, speaker, bridge[:-1]), (second, bridge[:-1], speaker)))


def stance(voice, tail, statement):
    """A response to an explicitly offered viewpoint. Do not treat an
    embedded interpretation as a premise or deliver its quotation.
    """
    first, comma, rest = voice.partition('，')
    if not comma or not rest or not statement.startswith(('我觉得', '我认为', '我倒觉得')):
        return None
    predicate = first.removeprefix('我').removeprefix('现在').removeprefix('有点')
    if not first.startswith('我') or predicate not in (
            '被这个说法说服了', '被你说服了', '同意这个说法', '喜欢这个角度',
            '不同意这个说法', '喜欢这个说法', '不太认同', '改变主意了'):
        return None
    if not outside_quotes(rest) or not outside_quotes(statement):
        return None
    return Act(first + '。', 'assistant', 'viewpoint', 'opinion', statement)


def alternatives(text, quote):
    """A choice between mentioned strings does not endorse either."""
    spans = list(quote.finditer(text))
    outer = outside_quotes(text)
    if (len(spans) != 2 or not outer or not outer.endswith(('？', '?'))
            or '…还是…' not in outer or any(x in outer for x in ('说过', '提过', '他说', '她说', '我说'))):
        return ()
    labels = tuple(m[m.lastindex] for m in spans)
    if len(set(labels)) == 2 and all(x.isalpha() and 1 <= len(x) <= 12 for x in labels):
        return labels
    return ()


def named_choice(voice, options, quote):
    head, separator, reason = voice.partition('，')
    if not separator and voice.endswith(('。', '！', '!')):
        head, separator, reason = voice[:-1], voice[-1], ''
    label = quote.search(head)
    if (not label or label.end() != len(head) or not separator or (separator == '，' and not reason)
            or head[:label.start()] not in ('我选', '我会选', '我喜欢', '我更喜欢', '我偏爱')
            or label[label.lastindex] not in options):
        return None
    return Act(head + ('。' if reason else separator), 'assistant', label[label.lastindex], 'choice', options[0] + ' / ' + options[1])


def described_object(topic, sources):
    """Resolve a restrictive relative against a counted set and its
    matching member. The same classifier must bind both noun phrases.
    """
    m = re.fullmatch(r'[那这](.)([一-鿿])着([一-鿿]{1,8})的([一-鿿]{2,8})', topic)
    if not m:
        return False
    unit, verb, value, noun = m.groups()
    return any(s.endswith(('两' + unit + noun, '几' + unit + noun)) and
               '一' + unit + verb + '的是' + value in sources[i+1:i+3]
               for i, s in enumerate(sources))


def discourse(text):
    """Yield original complete units. Sentence punctuation inside an
    attributed line does not close the enclosing speech act.
    """
    from .speech import _QUOTES
    start = 0
    stack = []
    for i, char in enumerate(text):
        if stack and char == stack[-1]:
            stack.pop()
        elif char in _QUOTES:
            stack.append(_QUOTES[char])
        elif not stack and char in '。！？!?；;\n':
            if text[start:i].strip():
                yield text[start:i+1]
            start = i + 1
    if not stack and text[start:].strip():
        yield text[start:]


def role_slot(text, invitation, quote):
    """Resolve the optional speaker of a single quoted direct utterance
    from the invitation itself. Do not extract nested or attributed fact.
    """
    spans = list(quote.finditer(text))
    if len(spans) != 1 or spans[0].end() != len(text) or not outside_quotes(text):
        return None
    span, = spans
    lead = text[:span.start()]
    if not lead:
        return Act(span[0], 'character', 'character', 'direct', invitation)
    if not lead.endswith(('：', ':')):
        return None
    # An optional introduction has no speech content of its own.
    intro, sep, label = lead[:-1].rpartition('：')
    if sep and intro not in ('好，我试着写', '我这样写', '可以', '好'):
        return None
    if not label or label[-1] not in '说喊问答':
        return None
    label = label[:-1].removesuffix('道')
    for size in range(min(8, len(label)), 1, -1):
        speaker = label[:size]
        if (speaker in invitation and speaker.isalpha() and not set(speaker).intersection('你我他她')
                and re.fullmatch(r'先?(?:[一-鿿]{1,3}地)?', label[size:])):
            return Act(span[0], speaker, 'character', 'direct', invitation)
    return None


def curiosity_object(voice, sources):
    """An embedded wh-question with no participant, possession or result.
    Bind the entire object head to this turn, not a matching prior event.
    """
    head, sep, complement = voice.rstrip('。？?').partition('好奇')
    if not sep or not present_feeling(head + sep + '。'):
        return None
    # Determine the object before interpreting tense on the subordinate
    # verb. Only the unknown contents are in question here.
    topic, predicate, what = complement.partition('装')
    if not predicate or what not in ('什么', '着什么', '的是什么'):
        return None
    topic = topic.removesuffix('都').removesuffix('原来')
    if not topic.startswith(('那', '这')) or len(topic) < 4 or not topic.isalpha():
        return None
    noun = topic[2:]
    for source in sources:
        if (source.endswith(noun) and '一' + topic[1] in source and
                not any(x in source for x in ('不', '没', '要是', '假如', '听说', '可能'))):
            return Act(voice, 'assistant', noun, 'question', source)
    return None


def direct_pair(text, quote, invitation, scene):
    """Separate adjacent character turns from an optional casting note.
    Require independent quotation boundaries and a local cast. A trailing
    repair, negation or real-world attribution governs the whole exchange.
    """
    spans = list(quote.finditer(text))
    if len(spans) != 2 or not outside_quotes(text):
        return ()
    first, second = spans
    if first.start() or text[first.end():second.start()].strip():
        return ()
    note = text[second.end():].strip()
    if note:
        # A role assignment may be followed by the author's preference.
        name, sep, comment = note.removeprefix('——').rstrip('。').partition('，')
        who = name.removesuffix('先开口').removesuffix('先说')
        if (name == who or not 1 <= len(who) <= 6 or not who.isalpha()
                or set(who).intersection('你我他她没有不') or not any(who in s for s in scene)
                or (sep and comment not in ('我偏心它', '我更喜欢它', '我喜欢它'))):
            return ()
    return tuple(Act(m[0], a, b, 'direct', invitation)
                 for m, a, b in ((first, 'A', 'B'), (second, 'B', 'A')))


def stage_direction(clause):
    """Imperative addressed to a second fictional speaker. No indication
    of a prior act, observed fact or a real-world participant is licensed.
    """
    if not clause.startswith('你') or not clause.isalpha():
        return False
    verb = clause[1:]
    if verb.startswith(('先', '只管', '也来')):
        verb = verb[2:] if verb.startswith(('只管', '也来')) else verb[1:]
        return (verb in ('说', '来', '答', '选', '走') or
                (verb.startswith(('做一', '当一')) and len(verb) >= 4
                 and not set(verb).intersection('你我他她了过着在没')))
    return False


def requested_preference(text, voice, tail, scene):
    """A choice about a fictional third party is not an assertion of
    their action. Only retain an entire optative with a visible option.
    A separate counterfactual may explore the other branch.
    """
    subject, comma, reason = voice.rstrip('。').partition('，')
    if (not text.endswith(('？', '?')) or '还是' not in text or not comma
            or not voice.endswith('。') or not subject.startswith(('我想让它', '我希望它'))
            or not reason.endswith(('就好', '就很好', '就行')) or not reason.isalpha()
            or set(reason).intersection('你他她我了过没不') or '才' in reason):
        return None
    place = re.fullmatch(r'(?:靠|待|留|停)在([一-鿿]{1,10})(?:旁边|边上|身边)就很?好', reason)
    if not place or not any(place[1] in s for s in scene):
        return None
    choice = subject[4:]
    if (not choice or not choice.isalpha() or choice not in text.split('还是')[0]
            or set(choice).intersection('你我他她了没过不')):
        return None
    if tail:
        context, contrast, branch = tail.partition('不过')
        if (not contrast or not branch.startswith(('要是', '如果', '假如'))
                or not branch.partition('，')[2].startswith(('我希望它', '我想让它'))
                or set(tail).intersection('你他她') or any(w in tail for w in
                    ('收回', '反话', '不想', '才会', '才想', '并非', '说反', '不希望', '才怪', '其实', '不对'))):
            return None
    return Act(voice, 'assistant', choice, 'wish', text)


@dataclass(frozen=True)
class DramaticClause:
    text: str
    speaker: str
    listener: str
    role: str

    @classmethod
    def split(cls, act):
        # Bind addressees inside each predicate, never across a list or
        # sentence boundary. A recipient need not perform the action.
        for clause in re.split('[，,。？！!?；;——]', act.text[1:-1]):
            if not clause:
                continue
            left, mark, right = clause.partition('你')
            if not mark:
                role = 'narrative'
            elif mark in right:
                role = 'ambiguous'
            elif left.endswith('被') and left.startswith('我'):
                role = 'agent'
            elif left.endswith('等') and not set(right).intersection('了过他她'):
                role = 'anticipated'
            elif left.startswith('我') and not right.startswith(('把', '曾', '已经')) and left.endswith(('在', '着')):
                role = 'location'
            elif left.endswith(('替', '为', '帮', '离', '跟', '和', '给', '到', '向')):
                role = 'recipient'
            elif right.startswith('的') and left:
                role = 'possessor'
            else:
                role = 'addressee'
            yield cls(clause, act.speaker, act.target, role)


LOCATION_ENDINGS = ('里', '外', '上', '下', '边')


@dataclass(frozen=True)
class Play:
    invitation: str
    scene: tuple[str, ...]

    @classmethod
    def resolve(cls, outer, scene):
        """A request for two speakers binds I/you inside direct speech.
        Quotation count and the number of wire fields have no bearing on
        this binding. No speaker identity is accepted from model metadata.
        """
        request = outer.rstrip('。！!').split('。')[-1]
        if not request.startswith(('让', '给', '请', '帮', '写', '编', '来')):
            return None
        if not any(x in request for x in ('台词', '对白', '结尾', '对话')) and not (
                request.startswith('让') and '聊' in request and request.endswith(('句', '句吧', '会儿', '会儿吧'))):
            return None
        return cls(request, scene)

    def role(self, label):
        """A stage cue can identify a participant, never supply evidence.
        Match a scene noun (or its classifier), consuming the entire cue.
        """
        role = label.rstrip('：:')
        if not role.isalpha() or set(role).intersection('我你他她不没'):
            return None
        for verb in ('开口', '回答', '问', '说', '答', '回'):
            if role.endswith(verb):
                noun = role[:-len(verb)].removesuffix('先')
                break
        else:
            return None
        location, marker, unit = noun.partition('那')
        located = (marker and len(unit) == 1 and '两' + unit in self.invitation
                   and location.endswith(LOCATION_ENDINGS)
                   and any(location in s or (location[:-1] and location[:-1] in s
                           and any(location[-1] in other for other in self.scene))
                           for s in self.scene))
        if located:
            return noun
        # Manner belongs to the stage cue, not the character's speech.
        base = noun
        if len(noun) > 4 and noun.endswith('地') and noun[-2] == noun[-3]:
            base = noun[:-4]
        if (len(base) > 2 and base[-2] in '这那'
                and '两' + base[-1] in self.invitation):
            base = base[:-2].removesuffix('的')
        if 1 <= len(base) <= 10 and any(base in source for source in (*self.scene, self.invitation)):
            return base
        return None

    def actors(self, voice, tail, quote):
        if (not any(x in self.invitation for x in ('两', '它们', '和', '与'))
                or set(self.invitation).intersection('我你他她谁')):
            return ()
        script = tail if voice in ('那就让它们自己开口。', '好。', '我试试。') else voice + tail
        spans = list(quote.finditer(script))
        if (not 2 <= len(spans) <= 4 or not outside_quotes(script)
                or script[spans[-1].end():].strip()):
            return ()
        cast = [None, None]
        start = 0
        for i, span in enumerate(spans):
            cue = script[start:span.start()].strip()
            start = span.end()
            actor = self.role(cue) if cue else str(i % 2)
            if not actor or cast[i % 2] not in (None, actor):
                return ()
            cast[i % 2] = actor
        if cast[0] == cast[1] or cast[0].isdigit() != cast[1].isdigit():
            return ()
        return tuple(Act(span[0], cast[i % 2], cast[1-i % 2], 'dramatic', self.invitation)
                     for i, span in enumerate(spans))


def elicited_reaction(voice, source):
    """Bind the textual stimulus to a whole direct assertion, swapping
    the interlocutors only at the subject position. The feeling is the
    assistant's, not an attribution to the source.
    """
    stimulus, comma, feeling = voice.partition('，')
    if not comma or not present_feeling(feeling):
        return None
    for verb in ('听到', '听说', '听', '知道', '读到', '看到'):
        prefix = verb + '你'
        if stimulus.removeprefix('我').startswith(prefix):
            predicate = stimulus.removeprefix('我')[len(prefix):]
            if predicate and '我' + predicate in source:
                return Act(voice, 'assistant', 'user statement', 'experience', '我' + predicate)
    return None


def independent_intention(tail, *, scoped=False):
    """A hypothetical with its own first-person volitional consequent
    cannot be an unfinished condition on the preceding present reaction.
    No part of the hypothesis itself is projected by this check.
    """
    if not tail.startswith(('如果', '假如', '要是')) or not tail.endswith('。'):
        return False
    premise, comma, result = tail[2:-1].partition('，')
    if not comma or len(premise) < 2 or not result.startswith(('我会想', '我想')):
        return False
    action = result.partition('想')[2]
    return (len(action) >= 2 and premise.isalpha() and action.isalpha()
            and not any(x in tail for x in ('才', '收回', '喜欢', '好奇', '选择', '偏爱'))
            and not set('你他她').intersection(result if scoped else tail)
            and not _FEELING.search(tail))


def opinion_on_line(question, previous, quote, voice, tail):
    """Resolve an explicit request for a judgment on a single visible
    line, rather than treating agreement as praise or a fact check."""
    mentioned = quote.match(question)
    if not mentioned or not previous or previous.count(mentioned[mentioned.lastindex]) != 1:
        return None
    focus = question[mentioned.end():]
    m = re.fullmatch(r'[，,]?(?:这句|这个说法|这一点)?你(?:自己)?(?:会|也)?(认同|同意|赞成|喜欢)吗[？?]', focus)
    if not m:
        return None
    position, comma, body = voice.partition('，')
    if not comma or position not in ('我' + m[1], '我不' + m[1]):
        return None
    # Retain the rationale as a whole only under an explicit generic
    # evaluation. The hypothetical first-person wish has its own scope.
    if (not body.endswith('。') or body.count('。') != 1 or not body.startswith(('隔着', '即使', '就算', '哪怕'))
            or not any(x in body for x in ('这本身就是', '这也算', '这就是'))
            or set(body + tail.removeprefix('不过')).intersection('你他她了过没不')
            or '我' in body or not body.removesuffix('。').replace('，','').isalpha()):
        return None
    if tail and not re.fullmatch('不过要是我[一-鿿]{1,10}，还是会想[一-鿿]{1,24}。', tail):
        return None
    return Act(voice, 'assistant', mentioned[0], 'judgment', previous)


def counted_interest(clause, sources):
    """A set and a member may have different surface descriptions.
    Require the classifier, head and complete modifier, in a single
    local enumeration. Never borrow attributes from another member.
    """
    for verb in ('我想看看', '我想听听', '我想摸摸', '我好奇', '我喜欢'):
        if clause.startswith(verb):
            topic = clause[len(verb):]
            break
    else:
        return None
    if len(topic) < 5 or topic[0] not in '这那' or set(topic).intersection('你我他她了过'):
        return None
    unit = topic[1]
    modifier, marker, noun = topic[2:].rpartition('的')
    if not marker:
        noun = topic[2:]
    if len(noun) < 2 or not noun.isalpha():
        return None
    for i, source in enumerate(sources):
        if noun not in source or '两' + unit not in source:
            continue
        _, _, group = source.partition('两' + unit)
        if not group.endswith(noun) or set(group).intersection('你我他她'):
            continue
        for member in sources[i+1:i+3]:
            if not member.startswith('一' + unit) or any(x in member for x in ('不', '没', '想', '可能', '如果')):
                continue
            if marker:
                if len(modifier) < 2:
                    continue
                # Align the modifier's verb and object across a single
                # aspect or indefinite classifier, never a free predicate.
                before, found, obj = member[2:].partition(modifier[0])
                obj = obj.removeprefix('着')
                if not found or not (obj == modifier[1:] or (
                        len(obj) > 1 and obj[0] in '个只条朵片颗枚张幅' and obj[1:] == modifier[1:])):
                    continue
            return Act(clause + '。', 'assistant', topic, 'attitude', member)
    return None


def quoted_reaction(voice, source):
    """Resolve a textual stimulus to an intact first-person predicate.
    The source can prepose its topic. Modality stays inside the match.
    Do not use reported speech or borrow a subject across a clause.
    """
    stimulus, comma, feeling = voice.partition('，')
    if not comma or not present_feeling(feeling) or not stimulus.startswith('听你说'):
        return None
    content = stimulus[len('听你说'):]
    if len(content) < 2 or not content.isalpha() or set(content).intersection('你我他她'):
        return None
    claim = '我' + content
    if source.count(claim) != 1 or outside_quotes(source) != source:
        return None
    sentence = next(s for s in re.split('[。！!]', source) if claim in s)
    if any(x in sentence for x in ('如果', '要是', '假如', '据说', '听说', '说我', '反话', '才怪')):
        return None
    prefix, _, rest = sentence.rpartition(claim)
    if rest:
        return None
    topic = prefix.split('，')[-1]
    if topic and (not topic.startswith('你说的') or not topic[3:].isalpha()
                  or set(topic[3:]).intersection('我你他她问说')):
        return None
    return Act(voice, 'assistant', 'user statement', 'experience', claim)

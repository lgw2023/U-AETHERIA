"""Visible utterances, independent of the model's choice of quotation marks."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from .speech import outside_quotes, subjects


def reference(archive, question):
    # A checksum for copying errors, never a lookup key. The submitted
    # operation, its verified stream and live snapshot bind the session.
    data = json.dumps([archive, question], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return sha256(data.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Mention:
    start: int
    end: int
    kind: str

    def contains(self, start, end):
        return self.start <= start < end <= self.end


# Separate an authored name from reported/tentative naming. The title
# itself is opaque. An adjacent real-world assertion is a separate act.
_TITLE = re.compile(r'(?:「([^」]+)」|“([^”]+)”|《([^》]+)》)')
_FRAME = re.compile(r'如果|假如|要是|不会|没叫|别叫|才怪|改口|收回|不是|否认|[？?]|[他她你]说|告诉|转述')
_OBSERVATION = re.compile(r'亲眼|看[见到]|听[见到]|已经|确实|肯定|真的|其实|实际上|一定')
_FIGURE = ('比喻', '打比方', '想象', '联想', '形容', '心情', '故事', '拟人')
_NAME = ('名字', '取名', '命名', '题目', '用字', '题名')
_DENY = ('没说', '没有说', '没断言', '没有断言', '没有认定', '没有断定', '不是', '也不是', '并非', '没把')


def mentions(previous, request):
    """Return only spans governed by an identifiable expressive act."""
    outer = outside_quotes(previous)
    if not outer or _FRAME.search(outer) or _OBSERVATION.search(outer):
        return ()
    spans = []
    story = ('故事' in request and '？' in request and '你' not in outer
             and any(word in request for word in ('编', '讲', '写')) and '别' not in request)
    if any(token in outer for token in ('现实', '事实', '见过', '你在', '你刚', '你昨', '你把', '你等', '你很')):
        return ()
    for part in re.finditer(r'[^。！!；;\n]+', previous):
        line = part[0]
        text = outside_quotes(line)
        if not text:
            return ()
        if story:
            spans.append(Mention(*part.span(), 'story'))
            continue
        # A title cannot absorb a neighbouring declarative clause.
        titles = list(_TITLE.finditer(line))
        if titles and line[titles[-1].end():] not in ('', '吧', '。') and '像' not in text:
            return ()
        for title in titles:
            pre = line[:title.start()]
            if any(x in pre for x in ('说', '问', '让', '同事', '朋友', '觉得', '你')):
                continue
            if '，' in pre or '：' in pre:
                continue
            if (pre in ('我叫它', '我想叫它', '叫', '叫它', '叫它们', '我想叫', '我会叫它')
                    or pre.endswith('我想到') or (not pre and '取名' in request)):
                spans.append(Mention(part.start()+title.start(), part.start()+title.end(), 'name'))
        if '像' in text and not re.search(r'不像|[他她]说|你[已正]|你.{1,8}了', text):
            for clause in re.finditer(r'[^，,]+', line):
                if '像' in clause[0] and not _TITLE.search(clause[0]):
                    spans.append(Mention(part.start()+clause.start(), part.start()+clause.end(), 'image'))
        elif text.startswith(('名字', '题目')) and '你' not in text.replace('等你', '').replace('催你', ''):
            spans.append(Mention(*part.span(), 'name'))
        elif not _TITLE.search(line) and not text.startswith(('我喜欢', '我也喜欢', '我偏爱', '至于')):
            return ()
    return tuple(spans)


def explains(previous, request, question, answer, quote):
    """A topic in a self-explanation isn't a standalone reported assertion.

    Preserve the original surface only for an exact visible mention,
    a compatible reading, and a closed explanation without other claims.
    """
    word = quote[quote.lastindex]
    if (not word.strip() or previous.count(word) != 1 or len(word) > 32
            or not answer.endswith(('。', '！', '!'))):
        return False
    if _OBSERVATION.search(outside_quotes(previous)):
        return False
    if appreciation(word, answer[:quote.start()], answer[quote.end():], previous, question):
        return True
    # A named vehicle of a metaphor can be nested in a comparison.
    # Bind both arguments and the literal to the same prior clause;
    # the mention alone cannot prove who made the comparison.
    if praise_object(question, previous) == word:
        topic, comparison, _ = answer[:quote.start()].partition('比作')
        topic = _remove_one(topic, ('这句话把', '那句话把', '这里把', '我把', '把'))
        vehicle, comma, rest = answer[quote.end():].partition('，')
        reading, _, denial = rest.rstrip('。！!').partition('，')
        if (comparison and comma and topic.isalpha() and vehicle.startswith('的') and vehicle.isalpha()
                and not set(topic + vehicle).intersection('我你他她')
                and reading in ('是打比方', '是个比喻', '只是比喻', '是在比喻')
                and (not denial or (denial.startswith(('并没有说', '没有说', '并不是说'))
                                     and denial.isalpha() and not _FRAME.search(denial)
                                     and not any(x in denial for x in ('但', '其实', '而是', '所以'))))):
            for clause in re.split('[。！!，,]', previous):
                if any(clause == topic + relation + quote[0] + vehicle
                       for relation in ('成了', '就成了', '也就成了', '像', '就像', '像是')):
                    return True
    start = previous.index(word)
    act = next((a for a in mentions(previous, request) if a.contains(start, start + len(word))), None)
    if not act:
        return False
    if word not in question and not any(q[0][1:-1] in word for q in _TITLE.finditer(question)):
        return False
    before, after = answer[:quote.start()], answer[quote.end():]
    if act.kind == 'name' and before in ('名字里的', '名字里那个', '那个', '这个'):
        before = ''
    if before not in ('', '我只是把', '我把', '只是把', '我用', '我只是用', '我用了'):
        return False
    clauses = [s for s in re.split('[，,。；;！!]', after) if s]
    if not clauses or not clauses[0].startswith(('是', '只是', '用', '在', '写的是', '指的是')):
        return False
    reading = clauses[0]
    senses = _FIGURE + _NAME if act.kind == 'name' else _FIGURE
    if (not any(s in reading for s in senses) or re.search('你|他|她|看到|听到|断言|认定|确实|已经|亲眼|其实|因为|所以|但|才怪', reading)):
        return False
    for clause in clauses[1:]:
        denial = clause.removeprefix('这句话').removeprefix('也').removeprefix('并')
        if not denial.startswith(_DENY) or re.search('但|其实|确实|所以|才怪|却|而是|反而|[：:]', denial):
            return False
    return True


def appreciation(word, before, after, previous, question):
    """A present preference takes a string as object, not a quoted claim.

    A separate explanation must carry its own hypothetical predicate,
    aligned with a modal clause in the reply. No sensory observation.
    """
    if (before not in ('我喜欢', '我也喜欢') or len(word) < 2
            or previous.count(word) != 1 or word not in question
            or not after.startswith(('这个说法', '这几个字', '这个词', '这句'))
            or _FRAME.search(outside_quotes(previous))):
        return False
    parts = re.split(r'[。；]', after, maxsplit=1)
    if len(parts) != 2:
        return False
    response, explanation = parts
    # Any elaboration of the liking must itself be a present wish.
    _, link, wish = response.partition('，')
    if link and (not wish.startswith(('是想', '想', '我想')) or _OBSERVATION.search(wish)):
        return False
    if re.search(r'[你他她。；!?！？]|才怪|其实|可是|但是|看见|听见|已经', response):
        return False
    if not explanation:
        return False
    premise, comma, denial = explanation.rstrip('。').partition('，')
    if not comma or not denial.startswith(('不是听见', '不是看见', '没有听到', '没有看到')):
        return False
    if re.search(r'[你他她。；，:：!?！？]|但|却|其实|而是|真的|已经|看到|听到|看见|听见', premise + denial[4:]):
        return False
    operator = next((op for op in ('来自我设想', '是我想象的', '是我设想的', '是我想象中')
                     if premise.count(op) == 1), None)
    if not operator:
        return False
    topic, _, content = premise.partition(operator)
    if not topic or topic not in question or topic not in previous:
        return False
    for clause in re.split('[，。；]', previous):
        if clause and content.endswith(clause) and any(m in clause for m in ('也许', '兴许', '可能', '或许')):
            subject = content.removesuffix(clause)
            return bool(subject and subject in previous)
    return False


_FEELING = re.compile(
    r'舍不得|不舍|怀念|想念|留恋|惦记|在意|挂念|放不下|难过|伤感|失落|空落落|遗憾|后悔|'
    r'高兴|开心|激动|兴奋|满足|欣慰|踏实|轻松|释然|放心|松了?(?:一口|口)气|如释重负|'
    r'感慨|感动|紧张|担心|无奈|焦虑|不安|委屈|害怕|犹豫|鼓起勇气|下定决心|累|疲惫|心酸|舒服|舒坦|痛快|难受')
# A complete subjective reaction has no external object. Open predicates
# such as "我觉得" need a complement and can never stand alone here.
_AFFECT = re.compile(r'我(?:心里)?(?:也|还)?(?:很|挺|有点|有些|真)?(?:'
                     + _FEELING.pattern + r'|想[笑哭])')


def _remove_one(text, alternatives):
    for prefix in alternatives:
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def praise_object(question, previous):
    """Resolve a present appreciation separately from its follow-up question.

    Only a direct evaluation can supply the omitted subject of a reaction.
    A mention inside a report, question or withdrawn evaluation cannot.
    """
    outer = outside_quotes(question)
    if any(w in outer for w in ('收回', '才怪', '反话', '讽刺')):
        return ''
    # A question about the speaker's possible dislike is not a denial
    # of the earlier, separate appreciation. A subsequent assertion is.
    for part in re.findall(r'[^。！!；;？?]+[？?]?', outer):
        if '不喜欢' in part and not (part.endswith(('?', '？')) and (subjects(part) or part.startswith('你是') and '还是' in part)):
            return ''
    quote = _TITLE.search(question)
    if not quote:
        return ''
    word = quote[1] or quote[2] or quote[3]
    if not word.strip() or len(word) > 40 or previous.count(word) != 1:
        return ''
    lead = question[:quote.start()]
    rest = question[quote.end():]
    sentence = re.split('[。！!?？；]', rest, maxsplit=1)[0]
    if rest[len(sentence):].startswith(('?', '？')):
        return ''
    if lead:
        # Require a first-person matrix attitude. No third-party subject.
        if not lead.startswith('我'):
            return ''
        attitude = _remove_one(lead[1:], ('特别', '真的', '很', '挺', '真', '好'))
        verb = _remove_one(attitude, ('喜欢', '欣赏'))
        if verb != attitude and verb in ('', '你说的', '你写的', '你用的', '你刚才说的', '你这个'):
            return word
    else:
        comment = _remove_one(sentence.lstrip('，, '), ('这几个字', '这两个字', '这名字', '这个词', '这句'))
        for suffix in ('这句', '这个词', '这个名字', '这几个字'):
            if comment.endswith(suffix):
                comment = comment[:-len(suffix)]
                break
        if _remove_one(comment, ('我特别', '我很', '我好', '真', '挺', '很', '我')) in (
                '好', '妙', '好听', '喜欢', '欣赏', '有意思'):
            return word
    return ''


def present_feeling(sentence, praise='', *, cited=False):
    """Recognize an entire experience with a closed predicate.

    Split off a *textual* stimulus only if the visible speaker supplied
    it. Hearing with a free object is a perception claim, never an affect.
    Inner-state metaphors require a mental locus, not just a first person.
    """
    if len(sentence) > 64 or not sentence.endswith(('。', '！', '!')):
        return False
    body = sentence[:-1]
    stimulus, comma, state = body.partition('，')
    if praise and not comma:
        # An admitted utterance can also be a demonstrative object
        # within the same clause. No free sensory object is accepted.
        predicate = _remove_one(body.removeprefix('我'), ('听到', '读到', '看到'))
        if predicate != body.removeprefix('我'):
            residual = _remove_one(predicate, ('这句话', '这几个字', '这句'))
            if residual != predicate:
                body = '我' + residual
    if comma:
        if not (praise or cited):
            return False
        trigger = _remove_one(stimulus.removeprefix('我'), ('听到', '听', '看到', '读到'))
        if trigger == stimulus.removeprefix('我'):
            return False
        # A narrower cited word must occur inside the actual object
        # of praise. It cannot license the rest of a reported sentence.
        if trigger.startswith(('你说喜欢', '你喜欢')):
            if not praise:
                return False
            obj = trigger.partition('喜欢')[2]
            if obj not in ('', '这个名字', '这个词', '这句', '这个说法'):
                span = _TITLE.fullmatch(_remove_one(obj, ('那个', '这个')))
                if not span or span[span.lastindex] not in praise:
                    return False
        elif trigger not in ('你这么说', '你这么一说', '你这样说') and not (praise and trigger == '这句喜欢'):
            return False
        body = state if state.startswith('我') else '我' + state
    elif praise and body.startswith('被夸得'):
        body = '我' + body[3:]
    if not body.startswith('我'):
        return False
    state = _remove_one(body[1:], ('现在', '此刻'))
    state = _remove_one(state, ('听着', '听了', '读了', '读着', '听得', '读得', '听完', '读完'))
    if praise and not comma:
        # A finite textual object can bind either the stimulus of a
        # feeling or the object of a reciprocal evaluation. Never infer
        # agreement with the proposition behind the wording.
        predicate, verb, obj = state.partition('喜欢')
        if verb and obj in ('这个说法', '这个词', '这个名字', '这句话'):
            if predicate.endswith('你') and _AFFECT.fullmatch('我' + predicate[:-1]):
                return True
            degree = _remove_one(predicate.removeprefix('也'), ('挺', '很', '真'))
            return not degree
    inner = state.startswith('心里')
    state = state.removeprefix('心里')
    if _AFFECT.fullmatch('我' + state.removesuffix('的')):
        return True
    state = _remove_one(state, ('也', '还', '倒', '先'))
    state = _remove_one(state, ('挺', '很', '有点', '有些', '真'))
    if state.removesuffix('的') in ('好奇', '欢喜', '期待', '想听', '惋惜', '心疼', '意外', '受用'):
        return True
    if state in ('笑了', '笑了一下', '笑起来了'):
        return True
    if inner:
        change = _remove_one(state, ('一下子', '悄悄', '轻轻', '稍微'))
        # Inner sensations can be a change of state or a reduplicated
        # quality (AA / ABB). Require the mental locus and an entire
        # predicate, never a following event, actor or reported clause.
        roots = ('亮', '暖', '轻', '软', '酸', '热', '松')
        quality = change.removesuffix('的')
        if len(quality) in (2, 3) and quality[-1] == quality[-2]:
            return quality[0] in roots and quality[-1] in (*roots, '乎', '飘', '洋', '绵', '滋', '融', '腾', '堂', '酥')
        return any(change == root + ending for root in roots
                   for ending in ('', '了', '了一下', '了一点', '了些'))
    return False


def endorsed_topic(previous, question, answer):
    """The addressee in a relative clause is not the matrix speaker."""
    topic, comma, predicate = answer.partition('，')
    if (not comma or topic not in ('你喜欢的这句', '你喜欢的那句', '你喜欢的这个词')
            or not predicate.startswith(('是', '只是')) or not any(k in predicate for k in _FIGURE + _NAME)):
        return False
    quoted = list(_TITLE.finditer(question))
    if len(quoted) != 1:
        return False
    span, = quoted
    clauses = re.split('[，,；;。！!]', predicate.rstrip('。！!'))
    if (len(clauses) > 2 or '你' in clauses[0]
            or (len(clauses) == 2 and not clauses[1].removeprefix('并').startswith(_DENY))):
        return False
    return (question[:span.start()] in ('我喜欢', '我很喜欢', '我特别喜欢')
            and previous.count(span[0][1:-1]) == 1 and not _FRAME.search(outside_quotes(previous))
            and not _OBSERVATION.search(predicate)
            and not any(_OBSERVATION.search(clause) for clause in re.split('[，。；]', previous)
                        if not any(x in clause for x in ('没法', '无法', '不能')))
            and not any(x in predicate for x in ('你说', '我说', '你一定', '你肯定', '你是', '所以', '但是')))


def promotes_question(answer, sources):
    """An exact affirmative attribution cannot be based only on a question."""
    for clause in re.split('[，。；]', answer):
        report = re.fullmatch(r'你(?:确实|明明|只)?(?:说|提到|提)(?:过|了)?(.+)', clause)
        if not report:
            continue
        content = report[1].replace('你', '我')
        matches = [line for source in sources for line in re.findall(r'[^。？！!?]+[。？！!?]?', source)
                   if content in line]
        if matches and all(line.endswith(('？', '?')) for line in matches):
            return True
    return False


def offered_example(previous, question, answer, quote):
    """A member of an explicit list of options is not an observation.

    Bind the title, the challenged word and the enumerated alternatives
    in the same proposal. The explanation must itself remain hypothetical.
    """
    title = praise_object(question, previous)
    word = quote[quote.lastindex]
    if (not title or not word.isalpha() or len(word) < 2 or question.count(word) != 1
            or quote.start() or previous.count(word) != 1 or previous.count(title) != 1
            or not answer.endswith('。') or not outside_quotes(previous)
            or re.search(r'我(?:亲眼|亲耳|确实)?(?:看见|看到|听到|听见|尝过)', outside_quotes(previous))):
        return None
    proposed, dash, options = previous.partition('——')
    clause = re.split('[。！!?？]', options)[0]
    if (not dash or title not in proposed or _OBSERVATION.search(outside_quotes(proposed))
            or not any(x in clause for x in ('或者', '或是', '还是'))
            or not any(word == option for option in re.split(r'、|，(?:或者|或是|还是)', clause))
            or set(clause).intersection('你我他她“”「」')):
        return None
    example, comma, reading = answer[quote.end():-1].partition('，')
    prefix = '只是给' + title + '举的'
    if (not comma or not example.startswith(prefix) or not example.endswith('例子')
            or len(example) > len(prefix) + 4 or not example.isalpha()):
        return None
    modal, _, rest = reading.partition('，')
    if modal not in ('是想象出来的可能性', '只是举例', '是想象', '是设想'):
        return None
    if rest and (not rest.startswith(('不是对', '并不是对')) or
                 any(w in rest for w in ('但是', '不过', '反话', '其实', '才怪', '说反', '收回'))):
        return None
    return quote[0] + example + '，' + modal + '。'

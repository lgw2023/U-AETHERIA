"""Visible utterances, independent of the model's choice of quotation marks."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from .speech import outside_quotes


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
    story = '故事' in request and '？' in request and '你' not in outer
    for part in re.finditer(r'[^。！!；;\n]+', previous):
        line = part[0]
        text = outside_quotes(line)
        if not text:
            return ()
        if story:
            spans.append(Mention(*part.span(), 'story'))
            continue
        for title in _TITLE.finditer(line):
            pre = line[:title.start()].split('，')[-1]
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
    start = previous.index(word)
    act = next((a for a in mentions(previous, request) if a.contains(start, start + len(word))), None)
    if not act:
        return False
    if word not in question and not any(question[i:i+2] in previous[act.start:act.end]
                                         for i in range(len(question)-1)):
        return False
    before, after = answer[:quote.start()], answer[quote.end():]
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

"""Identify the subject of a speech check outside quoted material.

The transport uses the same grammar. No inference from archived names,
and no lookup of text that was withheld from this turn.
"""
import json
from pathlib import Path
import re

_RULES = json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf8'))
_QUOTES = _RULES['quotes']
_PREDICATE = re.compile(_RULES['predicate'])


def outside_quotes(text):
    """Hide nested quoted material while retaining the surrounding speech act."""
    stack = []
    plain = []
    for char in text:
        if stack and char == stack[-1]:
            stack.pop()
        elif char in _QUOTES:
            stack.append(_QUOTES[char])
            if len(stack) == 1:
                plain.append('…')
        elif not stack:
            plain.append(char)
    return '' if stack else ''.join(plain)


def subjects(text):
    if len(text) > 420 or re.search(_RULES['exclude'], text):
        return ()
    line = ''.join(outside_quotes(text).split())
    if not re.search(_RULES['question'], line):
        return ()
    # One evidence request per outer question. A trailing confirmation
    # particle belongs to that question. Never promote a quote introduction.
    result = []
    for part in re.findall(r'[^。！!；;？?]+[？?]?', line):
        if not re.search(_RULES['question'], part):
            continue
        clauses = re.split('[，,]', part.rstrip('？?'))
        if len(clauses) > 1 and clauses[-1] in _RULES['tags']:
            clauses.pop()
        # A question is a sequence of speech acts, not just its final
        # clause. Fold alternatives back into the governing interpretation
        # until a new speech predicate takes ownership. A pronoun alone
        # inside an alternative is not such a predicate.
        head = len(clauses) - 1
        while head > 1 and re.match(_RULES['alternative'], clauses[head]):
            if _PREDICATE.search(clauses[head]):
                break
            head -= 1
        # Distinct possible sources are being compared if the head
        # itself reports speech. Neither is a standalone receipt check.
        if (re.match(_RULES['interpretation'], clauses[head])
                and not _PREDICATE.match(clauses[head].removeprefix('是'))):
            clauses = clauses[:head + 1]
        tail = clauses[-1]
        match = _PREDICATE.search(tail)
        # A predicate can govern an interpretation across a comma. A new
        # speaker or an independent action question takes precedence.
        if not match and re.match(_RULES['interpretation'], tail):
            # A focused speech predicate introduces its own subject.
            # Only inherit the left subject when the tail has none.
            match = _PREDICATE.match(tail.removeprefix('是'))
            if not match and len(clauses) > 1:
                lead = _PREDICATE.match(clauses[-2]) or re.match(_RULES['topicLead'], clauses[-2])
                if lead and lead[1] == '你':
                    match = lead
        # An interpretation can itself be the object of a choice.
        # Do not inherit across a competing speech subject.
        if not match and (re.match(_RULES['basis'], part) or (part.startswith(tuple(_RULES['focused']))
                and any(word in part for word in _RULES['options']))):
            result.append('assistant')
        elif match:
            result.append(_RULES['subject'][match[1]])
        elif re.match(_RULES['implicit'], tail):
            result.append('unknown')
    return tuple(result)


def focus(text):
    roles = subjects(text)
    return roles[-1] if roles else None

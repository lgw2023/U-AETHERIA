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


def focus(text):
    if len(text) > 420 or re.search(_RULES['exclude'], text):
        return None
    stack = []
    plain = []
    for char in text:
        if stack and char == stack[-1]:
            stack.pop()
        elif char in _QUOTES:
            stack.append(_QUOTES[char])
            if len(stack) == 1:
                plain.append('…')
        elif not stack and not char.isspace():
            plain.append(char)
    line = ''.join(plain)
    if stack or not re.search(_RULES['question'], line):
        return None
    # The opening attribution can introduce a quote. Inspect the
    # interrogative clause, without borrowing its missing subject.
    tail = re.split('[，,。？！?!；;]', line.rstrip('。！？!?'))[-1]
    match = _PREDICATE.search(tail)
    if match:
        return _RULES['subject'][match[1]]
    return 'unknown' if re.match(_RULES['implicit'], tail) else None

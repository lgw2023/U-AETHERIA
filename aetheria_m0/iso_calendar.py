"""Standalone extended Gregorian dates, shared by privacy and plan evidence."""
from datetime import date
import re

# Keep identifiers, longer numbers and segmented numeric keys intact.
_TOKEN = re.compile(r"(?<![a-zA-Z\d_+\-])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![a-zA-Z\d_\-])")


def days(text):
    for match in _TOKEN.finditer(text):
        try:
            day = date.fromisoformat(match.group())
        except ValueError:
            continue
        yield match, day


def without_days(text):
    """Remove only verified spans for the folded digit check."""
    start = 0
    pieces = []
    for match, _ in days(text):
        pieces.append(text[start:match.start()])
        start = match.end()
    return "".join(pieces) + text[start:]

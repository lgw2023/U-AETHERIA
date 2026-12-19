"""Resolve an unambiguous local calendar day at ingestion, never at recall."""
from datetime import datetime, time, timedelta
import re

_DAY = re.compile(r"大后天|明天|后天|今天|[下本这]?(?:周|星期)[一二三四五六日天]")
_UNCLEAR = re.compile(r"不是|昨天|下下|上周|上星期|之前|之后|以前|以后|起码|左右|大概|也许|可能|如果|或者|改到|[至到]下|\d+[月日号]|时区|时间|月底|周末")


def weekday_label(day):
    return "周" + "一二三四五六日"[day.weekday()]


def resolve(text, received_at):
    """Return (literal, local midnight) using the system calendar including DST."""
    matches = list(_DAY.finditer(text))
    if len(matches) != 1 or _UNCLEAR.search(text):
        return None
    match, = matches
    word = match.group()
    if re.match(r"前|后|起|至|到|[、或]|[一二三四五六日天]", text[match.end():]):
        return None
    day = datetime.fromtimestamp(received_at / 1000).date()
    if "周" in word or "星期" in word:
        weekday = "一二三四五六日".find(word[-1].replace("天", "日"))
        offset = weekday - day.weekday()
        if word.startswith("下"):
            offset += 7
        elif offset < 0:
            return None  # An unqualified weekday may describe a past event.
    else:
        offset = {"今天": 0, "明天": 1, "后天": 2, "大后天": 3}[word]
    target = day + timedelta(days=offset)
    midnight = datetime.combine(target, time.min).astimezone()
    if midnight.date() != target:
        return None
    return word, midnight


_CLAUSE = re.compile(r"[，,。；;！？!?\n]")
_MOVE = ("改到", "改成", "改至", "挪到", "推迟到", "提前到", "改期")


def mentions_day(text, literal):
    return any(match.group() == literal for match in _DAY.finditer(text))


def rescheduled(data):
    # Only the item's own date clause can supply an omitted change marker.
    literal = data.get("time_quote")
    if data.get("phase") == "changed":
        return True
    if data.get("phase") != "planned" or not literal:
        return False
    return any(word in data["content"] for word in _MOVE) or any(
        literal in clause and any(word in clause for word in _MOVE)
        for clause in _CLAUSE.split(data.get("quote", ""))
    )


def event_day(data, received_at):
    """Use the extracted item's day, never another clause's date."""
    quote = data["quote"]
    literal = data.get("time_quote")
    if not literal:
        result = resolve(quote, received_at)
        return result if result and result[0] in data["content"] else None
    if literal not in quote:
        return None
    result = resolve(literal, received_at)
    if not result:
        return None
    word, _ = result
    # Match the complete calendar token. A shorter suffix can change the
    # week. Preserve ambiguity within the same alternative or date range.
    for clause in _CLAUSE.split(quote):
        if literal not in clause:
            continue
        if resolve(clause, received_at) == result:
            return result
        if word not in data.get("content", ""):
            continue
        dates = list(_DAY.finditer(clause))
        if dates and dates[-1].group() == word:
            prefix = clause[:dates[-1].start()]
            if any(marker in prefix for marker in _MOVE) and not _UNCLEAR.search(prefix.replace("改到", "")):
                return result
    return None


def anchor(data, received_at):
    if (data["kind"] != "event" or data["phase"] not in ("planned", "intended", "changed")
            or data["modality"] not in ("planned", "asserted")
            or data.get("precision", "relative") != "relative"
            or data.keys() & {"valid_at", "invalid_at", "time_zone", "condition"}):
        return data
    result = event_day(data, received_at)
    if not result:
        return data
    word, midnight = result
    return dict(data, valid_at=int(midnight.timestamp() * 1000), precision="day",
                time_zone=midnight.strftime("%z"), time_quote=word)


def schedule(data, received_at):
    """Only a locally reproducible day can be a plan date instead of an embargo."""
    if data.get("precision") != "day" or "valid_at" not in data:
        return None
    relative = {k: v for k, v in data.items() if k not in ("valid_at", "precision", "time_zone")}
    if anchor(relative, received_at) != data:
        return None
    return datetime.fromtimestamp(data["valid_at"] / 1000).date().isoformat()

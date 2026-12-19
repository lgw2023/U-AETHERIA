"""Resolve an unambiguous local calendar day at ingestion, never at recall."""
from datetime import datetime, time, timedelta
import re

_DAY = re.compile(r"大后天|明天|后天|下(?:周|星期)[一二三四五六日天]?")
_UNCLEAR = re.compile(r"不是|今天|昨天|本周|这周|下下|之前|之后|以前|以后|起码|左右|大概|也许|可能|如果|或者|改到|[至到]下|\d+[月日号]|时区|时间|月底|周末")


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
    if word.startswith("下"):
        weekday = "一二三四五六日".find(word[-1].replace("天", "日"))
        if weekday < 0:
            return None  # A week is not a day. Never invent Monday.
        offset = 7 - day.weekday() + weekday
    else:
        offset = {"明天": 1, "后天": 2, "大后天": 3}[word]
    target = day + timedelta(days=offset)
    midnight = datetime.combine(target, time.min).astimezone()
    if midnight.date() != target:
        return None
    return word, midnight


def anchor(data, received_at):
    if (data["kind"] != "event" or data["phase"] not in ("planned", "intended")
            or data["modality"] not in ("planned", "asserted")
            or data.get("precision", "relative") != "relative"
            or data.keys() & {"valid_at", "invalid_at", "time_zone", "condition"}):
        return data
    result = resolve(data["quote"], received_at)
    if not result:
        return data
    word, midnight = result
    if data.get("time_quote", word) != word:
        return data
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

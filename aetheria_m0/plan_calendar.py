"""Resolve an unambiguous local calendar day at ingestion, never at recall."""
from datetime import datetime, time, timedelta
import re

_DAY = re.compile(r"大后天|明天|后天|今天|[下本这]?(?:周|星期)[一二三四五六日天]")
_UNCLEAR = re.compile(r"不是|昨天|下下|上周|上星期|之前|之后|以前|以后|起码|左右|大概|也许|可能|如果|或者|改到|[至到]下|\d+[月日号]|时区|时间|月底|周末")


def weekday_label(day):
    return "周" + "一二三四五六日"[day.weekday()]


def local_clock(timestamp):
    """One local snapshot for both the calendar day and the minute."""
    moment = datetime.fromtimestamp(timestamp / 1000)
    hour = moment.hour
    period = ("凌晨" if hour < 6 else "上午" if hour < 12 else "中午" if hour < 14
              else "下午" if hour < 18 else "晚上")
    return f"{moment.date()} {weekday_label(moment)} {period} {moment:%H:%M}"


def has_calendar_hint(text):
    return bool(_DAY.search(text) or _UNCLEAR.search(text))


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


def weekday_evidence(text):
    """One unqualified weekday and the non-calendar text, independent of today's date."""
    matches = list(_DAY.finditer(text))
    if len(matches) != 1:
        return None, text
    match, = matches
    literal = match.group()
    if not literal.startswith(("周", "星期")) or _UNCLEAR.search(text):
        return None, text
    return literal[-1].replace("天", "日"), text[:match.start()] + text[match.end():]


def shared_time(payload):
    quote, summary = payload["quote"], payload["content"]
    literal = payload.get("time_quote", "").strip()
    if literal and literal not in quote:
        return False
    if len(literal) >= 2 and literal in summary and not _DAY.search(literal):
        return True
    source = [_day_key(m.group()) for m in _DAY.finditer(quote)]
    stated = [_day_key(m.group()) for m in _DAY.finditer(summary)]
    return bool(stated and len(set(stated)) == 1 and stated[0] in source
                and (not literal or any(_day_key(m.group()) == stated[0] for m in _DAY.finditer(literal))))


def mentions_day(text, literal):
    return any(match.group() == literal for match in _DAY.finditer(text))


def _day_key(word):
    # Same-week qualifiers are optional in summaries. Keep next week
    # distinct and preserve the literal source word in the stored evidence.
    return word[1:] if word.startswith(("本", "这")) else word


def label_day(content, word, label):
    """Relabel all restatements, never a suffix such as 周五 in 下周五."""
    if word.startswith("下下") and word in content:
        return content.replace(word, label)
    target = _day_key(word)

    def render(match):
        token = match.group()
        return label if _day_key(token) == target else token

    rendered = _DAY.sub(render, content)
    return rendered if rendered != content else label + " " + content


def move_literal(data, received_at):
    """Recover only a corroborated destination from a joined day and time.

    Require the same two days and transition in source and summary. A
    detached qualifier must itself be present. Never alter either text.
    """
    literal = data.get("time_quote")
    if not isinstance(literal, str) or not literal or literal in data["quote"]:
        return literal
    match = _DAY.match(literal)
    if not match or len(_DAY.findall(literal)) != 1:
        return literal
    day, suffix = match.group(), literal[match.end():]
    if not suffix.strip() or suffix not in data["quote"] or literal not in data["content"]:
        return literal
    pair = move_days(dict(data, time_quote=day), received_at)
    return day if pair and pair[1][0] == day else literal


def longer_move(data, received_at):
    """Two independently attested calendar tokens and an identical transition.

    Use the existing day tokenizer. Its match for a two-week destination
    starts at the second week modifier. Never promote an isolated suffix
    or relax ordinary single-date resolution.
    """
    literal = data.get("time_quote")
    if not literal or data.get("phase") != "planned" or "condition" in data:
        return
    summary = data["content"]
    tokens = list(_DAY.finditer(summary))
    if len(tokens) != 2:
        return
    a, b = tokens
    if not b.group().startswith("下") or not summary[:b.start()].endswith("下"):
        return
    destination = "下" + b.group()
    if not literal.startswith(destination):
        return
    span = summary[a.start():b.end()]
    bridge = summary[a.end():b.start()-1].removesuffix("了")
    if (not bridge.endswith(_MOVE) or sum(bridge.count(k) for k in _MOVE) != 1
            or _CLAUSE.search(span) or summary.count(destination) != 1):
        return
    clauses = [c for c in _CLAUSE.split(data["quote"]) if span in c and literal in c]
    if len(clauses) != 1 or len(_DAY.findall(clauses[0])) != 2:
        return
    for text in (summary, clauses[0]):
        if _UNCLEAR.search(text.replace(destination, "").replace("改到", "")):
            return
    old = resolve(a.group(), received_at)
    next_week = resolve(b.group(), received_at)
    if old and next_week:
        target = next_week[1].date() + timedelta(weeks=1)
        midnight = datetime.combine(target, time.min).astimezone()
        if midnight.date() == target and old[1] != midnight:
            return old, (destination, midnight)


def move_days(data, received_at):
    """Corroborate a direct move when the extractor quotes the old day or both."""
    literal = data.get("time_quote")
    if not literal or data.get("phase") != "planned" or "condition" in data:
        return None

    if extended := longer_move(data, received_at):
        return extended

    def transition(clause):
        tokens = list(_DAY.finditer(clause))
        if len(tokens) != 2:
            return None
        old, new = tokens
        link = clause[old.end():new.start()].removesuffix("了")
        if link not in _MOVE:
            return None
        return old, new

    # Only one source clause may establish the move. Resolve both days
    # against the original message time, including across a batch rollover.
    matches = [(c, pair) for c in _CLAUSE.split(data["quote"])
               if literal in c and (pair := transition(c))]
    if len(matches) != 1:
        return None
    clause, (first, last) = matches[0]
    old = resolve(clause[:first.end()], received_at)
    new = resolve(clause[last.start():], received_at)
    if not old or not new or old[1] == new[1]:
        return None
    days = [_day_key(old[0]), _day_key(new[0])]
    if [_day_key(w) for w in _DAY.findall(literal)] not in ([days[0]], [days[1]], days):
        return None

    # A paraphrase may repeat the destination outside the move. A second
    # transition, a reversed pair or any other day is not corroboration.
    # A summary may put the activity or a clause boundary between the old
    # date and the move verb. The original still needs the direct transition.
    summary = data["content"]
    tokens = list(_DAY.finditer(summary))
    if [_day_key(t.group()) for t in tokens] == days:
        bridge = summary[tokens[0].end():tokens[1].start()].removesuffix("了")
        if (bridge.endswith(_MOVE) and sum(summary.count(k) for k in _MOVE) == 1
                and not _UNCLEAR.search(summary.replace("改到", ""))):
            return old, new
    confirmed = False
    for part in _CLAUSE.split(summary):
        pair = transition(part)
        if pair:
            if confirmed or [_day_key(m.group()) for m in pair] != days:
                return None
            confirmed = True
        elif any(_day_key(word) != days[1] for word in _DAY.findall(part)):
            return None
    return (old, new) if confirmed else None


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


def iso_evidence(data):
    """Require one unambiguous date in both the source and its own claim."""
    from .iso_calendar import days
    quote, summary = data["quote"], data["content"]
    matches = list(days(quote))
    if len(matches) != 1:
        return None
    match, day = matches[0]
    word = match.group()
    literal = data.get("time_quote", word)
    if (not isinstance(literal, str) or not literal.startswith(word)
            or literal not in quote or literal not in summary):
        return None
    if any(_DAY.search(s) or _UNCLEAR.search(s) for s in (quote, summary)):
        return None
    if [d for _, d in days(summary)] != [day]:
        return None
    try:
        midnight = datetime.combine(day, time.min).astimezone()
        midnight.timestamp()
    except (ValueError, OSError, OverflowError):
        return None
    if midnight.date() == day:
        return word, midnight


def quoted_slot(data, spoken):
    """Retain the literal qualifier before day anchoring shortens time_quote.
    This is provenance only, never a parsed clock or a reminder trigger.
    """
    literal = data.get("time_quote")
    if not isinstance(literal, str) or not literal or any(
            data[k].count(literal) != 1 for k in ("quote", "content")):
        return None
    resolved = iso_evidence(data) if "-" in literal else resolve(literal, spoken)
    if resolved and literal.startswith(resolved[0]):
        suffix = literal[len(resolved[0]):].strip()
        if 0 < len(suffix) <= 32:
            return suffix
    return None


def joined_clock_day(data, received_at):
    """Recover an omitted day only for the same contiguous day + HH:MM
    in both the original and its verified claim. Do not borrow a nearby date.
    """
    clock = data["time_quote"]
    if len(clock) != 5 or not clock.isascii():
        return None
    try:
        if time.fromisoformat(clock).isoformat(timespec="minutes") != clock:
            return None
    except ValueError:
        return None
    quote, content = data["quote"], data["content"]
    result = resolve(quote, received_at)
    if not result or resolve(content, received_at) != result:
        return None
    for text in (quote, content):
        if text.count(clock) != 1 or result[0] + clock not in text:
            return None
        tail = text.partition(clock)[2]
        if tail and (tail[0].isdigit() or tail[0] == ":"):
            return None
    return result


def event_day(data, received_at):
    """Use the extracted item's day, never another clause's date."""
    quote = data["quote"]
    literal = data.get("time_quote")
    if "-" in quote:
        from .iso_calendar import days
        if any(days(quote)):
            return iso_evidence(data)
    if not literal:
        result = resolve(quote, received_at)
        return result if result and mentions_day(data["content"], result[0]) else None
    if literal not in quote:
        return None
    if move := move_days(data, received_at):
        return move[1]
    result = resolve(literal, received_at)
    if not result:
        return joined_clock_day(data, received_at)
    word, _ = result
    # Match the complete calendar token. A shorter suffix can change the
    # week. Preserve ambiguity within the same alternative or date range.
    for clause in _CLAUSE.split(quote):
        if literal not in clause:
            continue
        if resolve(clause, received_at) == result:
            return result
        if not mentions_day(data.get("content", ""), word):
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


def cancellation_day(data, spoken):
    """The day before a venue can resemble a range. Require a single
    independently quoted token and no competing date or uncertainty.
    """
    result = resolve(data["quote"], spoken)
    if result:
        return result
    word = data.get("time_quote")
    if word and (result := resolve(word, spoken)) and all(
            _DAY.findall(text) == [result[0]] and word in text and not _UNCLEAR.search(text)
            for text in (data["quote"], data["content"])):
        return result

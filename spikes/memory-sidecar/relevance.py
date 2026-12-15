"""Conservative, local relevance screen on revalidated sources. No vector payloads."""
import re

from aetheria_m0 import progress_event as event


_ABSENCE = re.compile(r'没(?:有)?去|错过|没[一-鿿]成|耽搁|绊住|缺席|没赶上')
_INTENT = re.compile(r'想去|本想|原想|原打算|打算去')
_SEASON = re.compile(r'(?<![小阿老])[春夏秋冬]')
_REASON = re.compile(r'为什么|怎么|为何|为啥|什么|啥|哪|缘由|原因')
_ROLE = re.compile(r'我|[他她]|同事|同学|朋友|家人|老师|同桌|同伴|[爸妈兄姐弟妹爷奶哥叔婶舅]{2}|[小阿老][一-鿿]')
_NAMED = re.compile(r'那(?:次|场|回)([一-鿿]{2,12}?)(?=[，,。！？?]|我|为什么|为啥|怎么|后来|最后)')
_ACTION = re.compile(r'陪|带|帮|替|让|找|接|托')


def overlap(phrase, query):
    return any(phrase[i:i+2] in query for i in range(len(phrase) - 1))


_NAME = re.compile(r'[小老阿][一-鿿]')
_REVERSE = re.compile(r'哪一?(?:回|次|场)([一-鿿]{2,10}?)是')


def credit_matches(query, reason, item):
    # A short shared name is not a distinguishing anchor. Match both
    # relation and actor, and require their predicate, including its object.
    # Extract the relation from the source itself. An unfamiliar prefix
    # must never send a named query back through the overlap fallback.
    actor, mentioned = _NAME.search(reason), _NAME.search(query)
    if not actor or not mentioned or mentioned[0] != actor[0]:
        return False
    # A stated relationship is binding. An omitted one is only safe
    # with the same name AND predicate, unique across all eligible IDs.
    full = reason[:actor.end()]
    anchor = full if full in query else actor[0]
    if not query.partition(anchor)[0].endswith(('是', '由', '让', '留着')) and not query.startswith(anchor):
        return False
    if query.count(anchor) != 1:
        return False
    before, after = query.split(anchor, 1)
    predicate = reason[actor.end():].replace('了', '')
    if len(predicate) < 2 or not re.search(r'哪|什么颜色|啥颜色', query):
        return False
    description = item[1:]
    if not (overlap(description, query) or description[-1] + '子' in query
            or item[0] + description[-1] in query):
        return False
    return (after.replace('了', '').startswith(predicate)
            or (before.endswith(predicate[1:] + '是') and after.startswith(predicate[0] + '的')))


def reason_anchor(reason, query, similar):
    # Compare the cause itself, not two sentences about the same event.
    # Similarity must never supply a name, time, negation or direction.
    if overlap(reason, query):
        return True
    if not similar or _ROLE.search(reason) or _ACTION.search(reason):
        return False
    phrase = re.search(r'(?:被|因为|由于)([^，。？]{2,12}?)(?:才|耽搁|绊住|错过)', query)
    if not phrase:
        return False
    cause = phrase[1]
    if _ROLE.search(cause):
        if _ROLE.findall(cause) != ['我']:
            return False
        cause = cause.partition('我')[2]
    core = reason.lstrip('要').removeprefix('临时')
    if len(core) < 2 or not set(core).intersection(cause) or re.search('没|不|无|未', cause):
        return False
    return similar(core, cause) >= 0.70


def described_item(query, item, similar):
    """Match a moved attribute separately from the category it modifies."""
    marker = '那' + item[0]
    if query.count(marker) != 1 or len(item) < 3:
        return False
    before, after = query.split(marker)
    # The attribute must move intact. Keep the classifier and a short,
    # unqualified noun phrase. Do not match the attribute in a reason.
    if before.removesuffix('的').removesuffix('色') != item[1]:
        return False
    name = _REASON.split(after, 1)[0].rstrip('，,我')
    category = item[2:]
    if not name or len(name) > 4:
        return False
    if name == category:
        return True
    # Sharing only a suffix is weak evidence for different compound nouns.
    if not similar or (len(category) > 1 and name[0] != category[0]):
        return False
    return similar(category, name) >= 0.63


def event_name_matches(name, event_name, similar):
    if event_name in name:
        return bool(similar and similar(event_name, name) >= 0.80)
    # A generic object of a failed action may name a category rather
    # than a particular event. Keep stage and time tests outside this
    # comparison, and require uniqueness across the entire eligible set.
    action = _ABSENCE.match(name)
    if not action or not similar:
        return False
    category = name[action.end():].partition('是')[0]
    return (len(category) >= 2 and category.startswith(event_name[-1])
            and similar(event_name, category) >= 0.75)


def crossed_anchors(reason, query):
    """Negative evidence only. Do not infer an actor from a partial name."""
    # The two sides of a possible inversion must each have a unique
    # position in both texts. Ignore overlaps and ambiguous repetitions.
    spans = []
    for i in range(len(reason) - 1):
        token = reason[i:i + 2]
        if reason.count(token) == query.count(token) == 1:
            j = query.index(token)
            if any(start + 2 <= i and j + 2 <= old for start, old in spans):
                return True
            spans.append((i, j))
    return False


def direct_chain(query, reason, occasion):
    """Bind the omitted speaker only at a complete causal boundary.

    Compare the full ordered predicate. A directional marker before an
    embedded action may mark purpose, but never discard its result, person,
    or negative polarity. Do not expand a partial name.
    """
    clauses = re.split(r'[，,]', query.rstrip('？?'))
    if len(clauses) != 2 or not _ACTION.match(reason):
        return None
    statement, question = clauses
    event = re.search(r'哪一?[次场回]([一-鿿]{2,12})$', question)
    if not event or event[1] != occasion or not _ABSENCE.search(question):
        return None
    # Project only an explicit obligation from the earlier clause.
    # A later absence cannot establish fulfilment of the inner action.
    # Do not apply this transformation to voluntary or completed actions.
    statement = statement.removeprefix('我')
    phase = re.fullmatch(r'(?:原本|本来)(?:需要|要|得)([一-鿿]+)', statement)
    if phase:
        if not question.startswith(('后来', '结果')):
            return False
        statement = phase[1]
        question = question[2:]
        event = re.search(r'哪一?[次场回]([一-鿿]{2,12})$', question)
    if question[:event.start()] not in ('所以没去的是', '没去的是', '耽搁了', '错过了'):
        return False
    if not _ACTION.match(statement) or re.search(r'没|不|未|或|也许|可能|如果', statement):
        return False
    if statement == reason:
        return True
    # Only normalize one optional motion marker in the query at an
    # aligned inner predicate. Require a participant on each side.
    inner = list(_ACTION.finditer(reason, 1))
    if len(inner) != 1:
        return False
    pivot = inner[0].start()
    return (pivot >= 3 and len(reason) - pivot >= 3
            and statement == reason[:pivot] + '去' + reason[pivot:])


def cause_binding(query, reason, occasion):
    """Compare an entire causal predicate, including its participants.

    Only canonicalize fronting when the displaced constituent and the
    remaining predicate exactly reconstruct the same source. Never accept
    on bag-of-words, a single shared name or the order of two substrings.
    """
    reverse = re.search(r'哪一?[次场回]([^是，,。？?]{2,12})(?:[?？。]|$)', query)
    if reverse and not occasion.endswith(reverse[1]):
        return False
    # A fronted patient is bound by the source remainder, not by a list
    # of names or verbs. Unsupported morphology stays inconclusive.
    planned = reason.startswith(('需要', '得', '要'))
    reason = re.sub(r'^(?:需要|得|要)', '', reason)
    front = re.fullmatch(r'([一-鿿]{2,6})(是|被)我([一-鿿]{3,12})[，,](?:耽搁|错过)了?哪一?[次场回][一-鿿]{2,12}[？?]?', query)
    if front:
        patient, marker, predicate = front.groups()
        if marker == '是':
            if not predicate.endswith('的'):
                return False
            predicate = predicate[:-1]
        # Keep resultative complements. Removing one could turn a
        # different action or phase into a false match.
        return (predicate + patient == reason and reason.count(patient) == 1
                and not re.search(r'不|没|未|或|也许', reason))
    if not planned and query.removeprefix('我').startswith(('原本', '本来')):
        return False
    bound = direct_chain(query, reason, occasion)
    if bound is not None:
        return bound
    # A cause offered as a yes/no hypothesis must match the whole
    # predicate in multi-participant contexts, not a shared substring.
    cause = re.search(r'(?:是因为|由于)([一-鿿]+)吗[?？]?$', query)
    if cause and _ACTION.search(reason):
        stated = re.sub(r'^(?:需要|得|要)', '', cause[1].removeprefix('我'))
        return stated == reason
    return None


def matches(query, source, similar=None):
    # Reuse the source grammar. Unsupported sources cannot confer relevance.
    absent, intent = bool(_ABSENCE.search(query)), bool(_INTENT.search(query))
    if absent and intent:
        return False
    kept = event.KEPT.fullmatch(source)
    if kept:
        if absent or intent:
            return False
        item = event.item_name(kept)
        if not item:
            return False
        description = item[1:]
        if _NAME.search(query):
            return credit_matches(query, kept['reason'], item)
        if described_item(query, item, similar):
            return True
        # Require an explicit distinguishing descriptor or a reverse
        # question with a matching property. A shared classifier is weak.
        explicit = re.search(rf'那{re.escape(item[0])}([一-鿿]{{2,12}})(?=[，,？?]|$)', query)
        if explicit and '的' not in explicit[1] and explicit[1] != description:
            # Compare the full source noun before interpreting any
            # following question words as part of a compound noun.
            suffix = explicit[1].removeprefix(description)
            if suffix != explicit[1] and _REASON.match(suffix.removeprefix('我')):
                return True
            return False
        if description in query:
            return True
        if re.search(r'哪|什么颜色|啥颜色', query):
            return overlap(kept['reason'], query)
        return (len(description) == 2 and description[0] in query and item[0] in query
                and not re.search(rf'{item[0]}[一-鿿]{re.escape(description[1])}', query))
    if not (absent or intent):
        return False
    match = (event.ABSENCE if absent else event.MOTIVE).fullmatch(source)
    if not match:
        return False
    binding = cause_binding(query, match['reason'], match['event'])
    if binding is False or (binding is None and crossed_anchors(match['reason'], query)):
        return False
    seasons = set(_SEASON.findall(query))
    if seasons and seasons != {match['season']}:
        return False
    if not binding and not seasons and match['season'] and not reason_anchor(match['reason'], query, similar):
        return False
    # Require an event anchor in addition to a stage and time or reason.
    named = _NAMED.search(query.partition('没去')[0]) if binding else _NAMED.search(query)
    if named and named[1] not in match['event']:
        if not event_name_matches(named[1], match['event'], similar):
            return False
    if not set(match['event']).intersection(query):
        return False
    if binding:
        return True
    # A specific alternative cause overrides even an exact event/date.
    if re.search(r'(?:是因为|由于).+吗', query) and not overlap(match['reason'], query):
        return False
    inverse = _REVERSE.search(query)
    if inverse and not match['event'].endswith(inverse[1]):
        return False
    if len(_ACTION.findall(query)) > 1:
        # Keep multi-person chains in order. Treat the speaker as the
        # implied subject of their recorded reason, never as an object.
        reason = match['reason'].lstrip('要想')
        # In a reverse question the reason can directly follow the
        # event. Never delete an explicitly different actor.
        implied = inverse is not None and query[inverse.end():].startswith(reason)
        return (('我' + reason) in query or implied) and overlap(match['event'], query)
    # Do not transpose two people on either side of an action.
    for action in _ACTION.finditer(query):
        left, right = query[:action.start()], query[action.end():]
        actors = _ROLE.findall(left)
        if actors and _ROLE.search(right) and actors[-1] + action[0] not in source:
            return False
    return True


def select(query, ranked, eligible, similar=None):
    if not _REASON.search(query):
        # A yes/no query about an explicit reason still needs a full
        # event, phase, season and cause. Never relax unrelated lookups.
        if not _ABSENCE.search(query) or not _SEASON.search(query) or not _NAMED.search(query):
            return []
        compatible = []
        for key, source in eligible.items():
            record = event.ABSENCE.fullmatch(source)
            if not record or record['season'] not in _SEASON.findall(query):
                continue
            if (record['event'] == query.partition('没去')[0].removesuffix('我').split('那')[-1][1:]
                    and cause_binding(query, record['reason'], record['event'])
                    and matches(query, source, similar)):
                compatible.append(key)
        return compatible if len(compatible) == 1 and compatible[0] in ranked else []
    # Competing eligible records outside top-k count too. Never promote
    # another object simply because the top hit was withdrawn.
    compatible = [key for key, source in eligible.items() if matches(query, source, similar)]
    if not compatible and (expanded := unambiguous_short_form(query, eligible)):
        compatible = [key for key, source in eligible.items() if matches(expanded, source, similar)]
    if len(compatible) != 1 or compatible[0] not in ranked:
        return []
    return compatible


def unambiguous_short_form(query, eligible):
    """Resolve an omitted category modifier by contrast within this snapshot.

    Only shorten a class attested with multiple distinct descriptors.
    A competing head, even outside the vector results, prevents resolution.
    Return an expanded query for the normal relevance checks, never an ID.
    """
    items = []
    for source in eligible.values():
        kept = event.KEPT.fullmatch(source)
        item = kept and event.item_name(kept)
        if item and len(item) >= 3:
            items.append(item)
    alternatives = []
    for item in items:
        measure, descriptor, category = item[0], item[1], item[2:]
        if len(category) < 2:
            continue
        short = '那' + measure + descriptor + category[-1]
        if query.count(short) != 1:
            continue
        prefix, suffix = query.split(short)
        # No substitutions inside a longer name or an attributed reason.
        rest = suffix.lstrip('，,').removeprefix('我')
        if not (_REASON.match(rest) or (suffix in ('', '？', '?') and _REASON.search(prefix))):
            continue
        if _NAME.search(query) or _ROLE.findall(prefix) not in ([], ['我']):
            continue
        if sum(x[:2] == item[:2] and x[-1] == item[-1] for x in items) != 1:
            continue
        if any(x[0] == measure and x[1] != descriptor and x[2:] == category for x in items):
            alternatives.append(prefix + '那' + item + '，' + suffix)
    return alternatives[0] if len(alternatives) == 1 else None

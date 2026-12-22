"""Natural chat ranking. Only admitted local rows reach these functions."""

from dataclasses import dataclass
from datetime import date, timedelta
from heapq import nlargest
import time

from .memory_relevance import CUES, MAX_ELIGIBLE
from .plan_calendar import resolve

SMALL = 60
SHORTLIST = 16
MEMORY_TOKENS = 2800
# Search labels, never extraction rules. No subject, value or time is inferred
# from them. Exact fields and dense retrieval also work outside this vocabulary.
LABELS = {
    "preference": ("我的偏好", "我的喜好", "有什么习惯", "有哪些习惯", "有什么偏好", "平时喜欢什么"),
    "preference.food": ("早餐", "早饭", "午饭", "晚饭", "吃啥", "吃点", "喜欢吃", "美食", "肚子饿", "垫肚子"),
    "preference.drink": ("喝啥", "喝点", "喝的", "饮品", "饮料", "口渴"),
}
PLANNING = ("计划", "安排", "行程", "打算", "约定", "出行", "去哪", "出发", "目的地", "日程")
GENERIC = frozenset("喜欢 一直 之前 平时 什么 记得 打算 计划 准备 明天 今天 后天 我的 朋友".split())


@dataclass(frozen=True, slots=True)
class Fields:
    topic: str = ""
    people: tuple = ()
    actor: str = "owner"
    phase: str = ""
    day: str = ""
    terms: tuple = ()
    category: str = ""
    anchors: tuple = ()

    @classmethod
    def typed(cls, data, category=""):
        actor = data.get("actor", data.get("holder", data.get("from")))
        from .typed_memory import labels
        people = tuple(sorted(labels(data, data["_people"])))
        terms = tuple(x for k in ("action", "object", "location", "commitment", "relation")
                      if isinstance(x := data.get(k), str) and len(x) >= 2)
        day = data.get("plan_day", "")
        if data["kind"] == "open_loop" and data.get("due_from"):
            day = date.fromtimestamp(data["due_from"] / 1000).isoformat()
        from .person_anchors import grounded
        return cls(category=category, anchors=grounded(data), people=people, actor=actor["mention"] if isinstance(actor, dict) else actor,
                   phase=data.get("phase", data.get("state", "")), day=day, terms=terms)

    @property
    def plan(self):
        return self.phase in ("planned", "intended", "changed", "open", "deferred")

    def search_topics(self, content):
        if self.topic:
            yield self.topic
        if self.category == "preference" and self.actor == "owner" and not self.people:
            yield self.category
            for verb, topic in (("吃", "preference.food"), ("喝", "preference.drink"), ("读", "interest.reading")):
                if verb in content:
                    yield topic

    def working(self, today):
        if self.people or self.actor != "owner":
            return False
        if self.category == "preference" or self.topic.startswith("preference."):
            return True
        return bool(self.plan and self.day and -1 <= (date.fromisoformat(self.day) - today).days <= 7)


def pairs(text):
    return {a + b for a, b in zip(text, text[1:]) if a.isalnum() and b.isalnum()} - GENERIC


def matches_topic(topic, text):
    return (any(word in text for word in LABELS.get(topic, ()))
            or any(word in text for word in CUES.get(topic, ("", ""))[0].split()))


def inventory_vectors(encoder):
    """Semantic routes are additive. No score removes a memory from the ordinary lanes."""
    import numpy as np
    return {kind: np.stack([encoder.embed(example, query=True) for example in examples])
            for kind, examples in (
                ("plan", ("列一下我未来的日程", "最近约好的事有哪些")),
                ("preference", ("回顾一下我的喜好和习惯", "我有哪些饮食偏好")),
                ("other", ("今天天气怎么样", "聊聊天", "上次聊的故事", "给我讲个笑话")),
            )}


def window(text, now):
    today = date.fromtimestamp(now / 1000)
    if day := resolve(text, now):
        return {day[1].date().isoformat()}
    if "下周" in text and "下下周" not in text:
        start = today + timedelta(days=7 - today.weekday())
        return {(start + timedelta(days=i)).isoformat() for i in range(7)}
    return set()


def rank(index, text, objects, encoder, now, deadline, validate, query=None):
    """A single whole-query embedding. Inventory rows bypass the general shortlist."""
    from .memory_embedding import DIM
    from .reference_scope import ambiguous

    today = date.fromtimestamp(now / 1000)
    days, grams = window(text, now), pairs(text)
    names = index.names or {n for _, rows, _ in index.pages for e in rows for n in e.names}
    mentioned = {n for n in names if n in text}
    from .person_anchors import select
    resolved = select(index, text, mentioned)
    blocked = (index.conflicts - resolved.keys()) | {n for n in mentioned if ambiguous(text, n, mentioned)}
    # A verified alias is a link within a single admitted identity. Never
    # expand across the two endpoints of a relation or a colliding label.
    if mentioned - blocked:
        links = {}
        for _, entries, _ in index.pages:
            for e in entries:
                labels = e.fields.people
                if (len(labels) > 1 and len({pid for _, pid in labels}) == 1
                        and not blocked.intersection(e.names)):
                    links.setdefault(labels[0][1], set()).update(e.names)
        for group in links.values():
            if group & mentioned:
                mentioned.update(group)
    dense = encoder is not None and not objects
    intent = None
    if dense:
        import numpy as np
        vector = encoder.embed(text, query=True) if query is None else query
        anchors = getattr(encoder, "inventory", {})
        if anchors:
            intent = max(anchors, key=lambda k: float((anchors[k] @ vector).max()))
    plans = bool(days or intent == "plan" or any(w in text for w in PLANNING))
    preferences = intent == "preference" or any(matches_topic(t, text) for t in LABELS)
    lexical, semantic, inventory, other = [], [], [], []
    count = 0
    if index.keywords and len(index.keywords) != len(index.pages):
        raise ValueError("incomplete_index")
    for page, (offset, entries, matrix) in enumerate(index.pages):
        if offset != count or not 0 < len(entries) <= MAX_ELIGIBLE:
            raise ValueError("incomplete_index")
        count += len(entries)
        if dense:
            if matrix is None or matrix.shape != (len(entries), DIM):
                raise ValueError("incomplete_index")
            scores = np.einsum("ij,j->i", matrix.astype(np.float32, copy=False), vector)
            if not np.isfinite(scores).all():
                raise ValueError("invalid_scores")
        if time.monotonic() >= deadline:
            raise TimeoutError
        for i, entry in enumerate(entries):
            f, content = entry.fields, entry.item.content
            indirect = bool(entry.names and not mentioned)
            if any(name in resolved and resolved[name] != pid for name, pid in f.people):
                continue
            if entry.names and (blocked.intersection(entry.names) or
                                (mentioned and not mentioned.intersection(entry.names))):
                continue
            if objects and not all(o in content for o in objects):
                continue
            if f.people and not entry.names:
                continue
            preference = f.category == "preference" or f.topic.startswith("preference.")
            explicit = not indirect and bool(entry.names or objects or
                            (f.plan and plans and (not days or f.day in days)) or
                            (preference and preferences))
            item = (offset + i, entry)
            if explicit:
                inventory.append(entry)
            if dense:
                semantic.append((float(scores[i]), *item))
            features = index.keywords[page][i] if index.keywords else pairs(content)
            overlap = len(grams & features) + sum(len(w) for w in f.terms if w in text)
            if overlap or objects:
                lexical.append((overlap, *item))
            if index.count <= SMALL and not indirect:
                other.append(entry)
    if count != index.count:
        raise ValueError("incomplete_index")

    def best(rows):
        return tuple(row[2] for row in nlargest(SHORTLIST, rows, key=lambda r: (r[0], -r[1])))

    literal, vector_lane = best(lexical), best(semantic)
    weights = {}
    for lane in (literal, vector_lane):
        for i, entry in enumerate(lane):
            weights[entry] = weights.get(entry, 0.) + 1 / (10 + i)
    for entry in other:
        weights.setdefault(entry, 0.)
    by_key = {(e.item.memory_id, e.item.version): e for e in weights}
    ranked = validate(text, tuple(e.item for e in weights),
                      lambda _, items: [(m, v, weights[e]) for (m, v), e in by_key.items()])
    coarse = [by_key[m, v] for m, v, _ in ranked]
    if index.count > SMALL:
        coarse = coarse[:SHORTLIST]
    # Spend the budget on requested subjects and calendar ranges first.
    # Within a section ties preserve index order for a stable provider prefix.
    def priority(e):
        f = e.fields
        return (not (f.day in days), not bool(e.names), not f.working(today), -weights.get(e, 0.), f.day)
    ordered = list(dict.fromkeys(sorted(inventory, key=priority) + coarse))
    return vector_lane, literal, tuple(inventory), ordered, today


def estimate(unit):
    """Approximate the compact provider JSON, separately from the ASCII transport ceiling."""
    import json
    wire = json.dumps(unit, ensure_ascii=False, separators=(",", ":"))
    ascii_size = sum(c.isascii() for c in wire)
    return len(wire) - ascii_size + (ascii_size + 2) // 3 + 1

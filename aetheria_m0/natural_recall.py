"""Natural chat ranking. Only admitted local rows reach these functions."""

from dataclasses import dataclass
from datetime import date, timedelta
from heapq import nlargest
import time

from .memory_relevance import BENEFICIARY, CLAUSES, CUES, EXCLUDED_CLAUSE, OTHER
from .plan_calendar import resolve, weekday_evidence

LIMIT = 5
WORKING_LIMIT = 2
LANE_SIZE = 24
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
        return cls(category=category, people=people, actor=actor["mention"] if isinstance(actor, dict) else actor,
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


def postings(entries):
    """Page-local offsets only. Drop together with the authorized vector page."""
    words, topics, plans = {}, {}, []
    for i, entry in enumerate(entries):
        for gram in pairs(entry.item.content):
            words.setdefault(gram, []).append(i)
        for topic in entry.fields.search_topics(entry.item.content):
            topics.setdefault(topic, []).append(i)
        if entry.fields.plan:
            plans.append(i)
    return words, topics, plans


def matches_topic(topic, text):
    return (any(word in text for word in LABELS.get(topic, ()))
            or any(word in text for word in CUES.get(topic, ("", ""))[0].split()))


class Query:
    def __init__(self, text, index, now):
        self.today = date.fromtimestamp(now / 1000)
        from .reference_scope import ambiguous, shared_subject, personal_action
        self.names = {name for name in index.names if name in text}
        self.conflicts = index.conflicts
        self.uncertain = {n for n in self.names if ambiguous(text, n, self.names)}
        parts = [p.strip() for p in CLAUSES.split(text) if p.strip() and not EXCLUDED_CLAUSE.search(p)]
        owner, named = [], {n: [] for n in self.names}
        antecedent = None
        self.restricted_owner = False
        for part in parts:
            names = sorted((n for n in self.names if n in part), key=part.index)
            first = "我" in part or "本人" in part
            other = OTHER.search(part)
            beneficiary = BENEFICIARY.search(part)
            related = any(w in part for w in ("朋友", "同事", "家人", "室友"))
            if names:
                # Preserve a coordinated predicate. Separate independent
                # predicates even when punctuation between names is missing.
                for i, name in enumerate(names):
                    left = part.index(name)
                    right = part.index(names[i+1]) if i+1 < len(names) else len(part)
                    split = len(names) > 1 and part.index(names[1]) - part.index(names[0]) - len(names[0]) >= 3
                    named[name].append(part[left:right] if split else part)
                antecedent = names[0] if len(names) == 1 else None
                if first and shared_subject(part, names):
                    owner.append(part)
            elif antecedent and other and other.group() in ("他", "她"):
                named[antecedent].append(part.replace(other.group(), antecedent, 1))
            else:
                antecedent = None
                if first and beneficiary and not other and personal_action(part, beneficiary):
                    owner.append(part)
                    self.restricted_owner = True
                elif not (other or beneficiary or related or ("你" in part and not first) or "您" in part):
                    owner.append(part)
        self.owner = "，".join(owner)
        self.owner_parts = tuple(dict.fromkeys(owner))
        self.subjects = {n: tuple(ps) for n, ps in named.items() if ps}
        self.named = "，".join(p for p in parts if p not in owner or any(n in p for n in self.names))
        self.personal = len(owner) == len(parts) or any("我" in p or "本人" in p for p in owner)
        # A direct call to the companion can be a greeting. It must not
        # license owner preferences or override a third-person attribution.
        self.address = (len(parts) == 1 and "你" in text and len(text) <= 12
                        and not (OTHER.search(text) or BENEFICIARY.search(text))
                        and not any(w in text for w in ("朋友", "同事", "家人", "室友")))
        self.participant = None
        if len(self.names) == 1:
            name, = self.names
            clauses = self.subjects.get(name, ())
            if clauses and len(clauses[0].replace(name, "")) >= 3:
                self.participant = "，".join(clauses)
        self.question = "?" in text or "？" in text
        # Evidence before a trailing address may corroborate a first-person
        # question, but a second-person clause can never supply the topic.
        self.question_terms = set()
        if self.question and self.personal and not self.names and "我" in self.owner:
            for part in parts:
                if not (OTHER.search(part) or BENEFICIARY.search(part)):
                    self.question_terms.update(c for c in part.partition("你")[0] if c.isalnum() and c != "我")
        self.grams = pairs(self.owner)
        self.named_grams = pairs(self.named)
        self.dates = {d[1].date().isoformat() for p in parts if (d := resolve(p, now))}
        self.dates.update((self.today + timedelta(days=offset)).isoformat()
                          for word, offset in (("今天", 0), ("昨天", -1)) if word in text)

        # Resolve a week only for a calendar question with no more precise day.
        self.next_week = not self.dates and "下周" in self.owner and "下下周" not in self.owner
        self.week = False
        self.appointment = bool(self.dates and not self.names and self.personal
                                and "几点" in self.owner and any(w in self.owner for w in ("约", "定", "安排")))
        if self.next_week and any(word in self.owner for word in PLANNING):
            self.calendar_week()

    def calendar_week(self):
        self.week = True
        start = self.today + timedelta(days=7 - self.today.weekday())
        self.dates = {(start + timedelta(days=n)).isoformat() for n in range(7)}

    def calendar_intent(self, vector, encoder):
        # Only corroborate a known day or week, never invent one. Use the
        # same embedding as ranking; no second inference or per-row I/O.
        anchors = getattr(encoder, "calendar_vectors", None)
        if (not anchors or self.names or not self.personal or self.week
                or not (self.dates or self.next_week)):
            return
        positive, negative = anchors
        score = (positive @ vector).max()
        # An explicit first-person question on one exact day has more
        # evidence than an unqualified week. Keep the negative comparison.
        threshold = .60 if self.question and len(self.dates) == 1 and "我" in self.owner else .65
        if score >= threshold and score > (negative @ vector).max() + .02:
            if self.next_week:
                self.calendar_week()
            self.appointment = True

    def embedding_text(self, original):
        return self.participant or original

    def views(self, original):
        # Each matrix column belongs to exactly one subject. Reuse equal
        # columns, and cap fan-out independently of the number of records.
        owner = self.owner if self.names or self.restricted_owner else original
        yield None, owner or original
        for name, parts in self.subjects.items():
            if name not in self.conflicts:
                yield name, "，".join(parts)
                if len(parts) > 1:
                    for part in parts[:LIMIT]:
                        yield name, part
        if self.question and self.personal and not self.names and len(self.owner_parts) > 1:
            for part in self.owner_parts[:LIMIT]:
                if len(part) >= 4:
                    yield "", part

    def subject(self, entry):
        if not entry.fields.people:
            return None
        actor = entry.fields.actor
        if actor in entry.names:
            if actor in self.subjects:
                return actor
            ids = dict(entry.fields.people)
            return next((n for n in entry.names if n in self.subjects and ids.get(n) == ids.get(actor)), None)
        return next((n for n in entry.names if n in self.subjects), None)

    def candidates(self, page):
        words, topics, plans = page
        offsets = set()
        for gram in self.named_grams | self.grams:
            offsets.update(words.get(gram, ()))
        for topic, rows in topics.items():
            if matches_topic(topic, self.owner):
                offsets.update(rows)
        if self.appointment or any(word in self.named or word in self.owner for word in PLANNING):
            offsets.update(plans)
        return offsets

    def isolated_preference(self, entry, first, second):
        """A single distinct leader, only when all three lanes were empty."""
        f = entry.fields
        if (f.category != "preference" or f.actor != "owner" or f.people or not self.personal
                or self.names or entry.names or not self.question_terms):
            return False
        content = entry.item.content
        if second is not None:
            if first - second < .05:
                return False
            if first >= .55:
                return len(self.question_terms.intersection(content)) >= 3
        # A one-item index has no runner-up. Only the corroborated
        # weekday path below is available without a measured margin.
        # A weekday alone is a weak incidental bigram. For recurring
        # activities require independent topic evidence outside that span.
        if first < .50 or f.phase != "in_progress" or self.appointment:
            return False
        day, rest = weekday_evidence(self.owner)
        other, detail = weekday_evidence(content)
        if not day or day != other:
            return False
        common = self.question_terms.intersection(rest, detail)
        return len(common) >= 2 and any(common.intersection(term) for term in f.terms)

    def scores(self, entry, similarity, objects):
        f = entry.fields
        text = self.named if f.people else self.owner
        if not text or any(label in self.conflicts or label in self.uncertain for label in entry.names):
            return
        if f.people:
            name = self.subject(entry)
            if name not in self.subjects:
                return
            parts = self.subjects[name]
            text = "，".join(parts)
            scoped = len(parts[0].replace(name, "")) >= (2 if self.question else 3)
        elif f.actor == "owner" and not self.personal:
            return
        if f.plan and (f.day or self.week) and self.dates and f.day not in self.dates:
            return
        content = entry.item.content
        if objects:
            if all(o in content for o in objects):
                return 0., 1., 1.
            return
        exact = content in text or (len(text) >= 2 and text in content and text not in entry.names and text not in GENERIC)
        fields = sum(1 for word in f.terms if word in text and word not in GENERIC)
        topic = any(matches_topic(key, text) for key in f.search_topics(content))
        same_day = bool(f.day and f.day in self.dates)
        plan = f.plan and (any(word in text for word in PLANNING) or self.appointment and same_day)
        grams = pairs(content) & (pairs(text) if f.people else self.grams)
        for name in entry.names:
            grams -= pairs(name)
        # A date or a person's name by itself is insufficient. Dense scores
        # corroborate partial overlaps, or can admit a strong paraphrase alone.
        keyword = 2 * int(exact) + min(len(grams), 4) / 4
        structured = fields + int(bool(topic)) + int(plan) + 0.25 * same_day
        if f.people:
            # Whole-query similarity must not transfer a different person's
            # clause to this participant.
            # A detached vocative and its relationship question span
            # clauses. Only a confirmed owner link can use this evidence.
            relation = (self.question and len(self.names) == 1 and f.phase == "confirmed"
                        and len(f.people) == 1 and "我" in self.named and similarity >= .62)
            if not scoped and not relation:
                similarity = 0.
            # A named actor must also match the requested subject matter.
            activity = any(verb in content and matches_topic(key, text)
                           for verb, key in (("吃", "preference.food"), ("喝", "preference.drink"),
                                             ("读", "interest.reading")))
            structured += int(activity)
            # A single named question uses its own clause embedding. Another
            # speaker's clause, a bare name and namesakes cannot qualify.
            direct = self.question and scoped and f.actor in entry.names and similarity >= .55
            if not (exact or fields or activity or direct or plan and same_day
                    or similarity >= 0.60 or grams and similarity >= 0.50):
                return
        else:
            if self.names and f.category == "preference" and not (
                    similarity >= .60 or any(pairs(term) & grams for term in f.terms[-1:])):
                return
            if self.restricted_owner and not (fields or len(grams) >= 2 or similarity >= .65):
                return
            # A single incidental bigram in a summary (e.g. a shared
            # expression of enthusiasm) is weak evidence for a preference.
            # Keep genuine object overlap, topic matches and strong paraphrases.
            overlap = bool(grams)
            if f.category == "preference" and f.terms and len(grams) == 1:
                gram, = grams
                overlap = any(gram in term for term in f.terms)
            if not (exact or fields or topic or plan and (same_day or similarity >= 0.48)
                    or similarity >= 0.63 or overlap and similarity >= 0.50 or len(grams) >= 2):
                return
        return similarity, keyword, structured


def opening_vectors(encoder):
    """Contrast personal greetings with questions about sleep or mornings.
    Encode once on the worker, never one query per memory."""
    import numpy as np
    def matrix(*labels):
        return np.stack([encoder.embed(label, query=True) for label in labels])
    encoder.calendar_vectors = (
        matrix("我们下周排了什么", "那天我们定了什么事", "我的日程安排", "那件事定了吗",
               "我们那天的事怎么定", "这周约好的事情是什么", "周末那件事怎么说"),
        matrix("明天什么时候天亮", "今天星期几", "周日有啥好玩的", "明天会下雨吗", "怎么排队",
               "下周天气怎么样", "明天该吃什么", "你下周的安排", "下一周有什么新闻"))
    return (matrix("早", "早上好，刚睡醒", "醒得太早，没睡够", "你在吗"),
            matrix("早起有什么好处", "早晨天气如何", "为什么会做梦", "你睡了吗", "晚安"))


def greeting(query, vector, encoder):
    anchors = getattr(encoder, "opening_vectors", None)
    if (anchors is None or query.names or query.dates - {query.today.isoformat()}
            or (query.dates and len(query.owner) <= 2) or not (query.personal or query.address)
            or len(query.owner) > 90):
        return False
    positive, negative = anchors
    score = (positive @ vector).max()
    if not query.personal:
        return score >= .84 and score > (negative @ vector).max() + .15
    return score >= .64 and score > (negative @ vector).max() + .025


def lanes_for(index, text, objects, encoder, now, deadline):
    """Threshold per record before lane truncation, then reciprocal rank fusion."""
    from .memory_embedding import DIM
    from .memory_relevance import MAX_ELIGIBLE
    query = Query(text, index, now)
    dense = encoder is not None and not objects
    opening = False
    due = None
    if dense:
        import numpy as np
        vectors, columns = {}, {}
        for subject, phrase in query.views(text):
            if time.monotonic() >= deadline:
                raise TimeoutError
            if phrase not in vectors:
                if len(vectors) >= 2 * LIMIT + 1:
                    break
                vectors[phrase] = encoder.embed(phrase, query=True)
            columns.setdefault(subject, []).append(phrase)
        vector = next(iter(vectors.values()))
        query.calendar_intent(vector, encoder)
        opening = greeting(query, vector, encoder)
    extra = {}
    lanes = [[], [], []]
    leaders = []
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
            values = matrix.astype(np.float32, copy=False)
            sims = {p: np.einsum("ij,j->i", values, v) for p, v in vectors.items()}
            if not all(np.isfinite(v).all() for v in sims.values()):
                raise ValueError("invalid_scores")
            by_subject = {k: np.maximum.reduce([sims[p] for p in ps]) for k, ps in columns.items()}
            scores = by_subject[None]
            if query.question_terms and len(entries):
                # Compare against the full authorized index, even rows
                # below the normal candidate cutoff and across pages.
                for i in np.argpartition(scores, -min(2, len(entries)))[-2:]:
                    leaders.append((float(scores[i]), entries[i]))
                leaders = nlargest(2, leaders, key=lambda pair: pair[0])
        if time.monotonic() >= deadline:
            raise TimeoutError
        if index.keywords and not objects:
            offsets = query.candidates(index.keywords[page])
            if opening:
                offsets.update(index.keywords[page][2])
            if dense:
                offsets.update(np.flatnonzero(np.maximum.reduce(list(by_subject.values())) >= 0.50))
            candidates = sorted(offsets)
        else:
            candidates = range(len(entries))
        for pos, i in enumerate(candidates):
            if pos % 32 == 0 and time.monotonic() >= deadline:
                raise TimeoutError
            entry = entries[i]
            f = entry.fields
            if (opening and due is None and f.category == "plan" and f.plan
                    and not f.people and f.actor == "owner" and f.day == query.today.isoformat()):
                due = entry
            group = by_subject.get(query.subject(entry)) if dense else None
            similarity = float(group[i]) if group is not None else 0.
            values = query.scores(entry, similarity, objects)
            if (dense and "" in columns and not opening and not f.people and f.actor == "owner"
                    and f.category == "preference" and f.phase == "in_progress" and not entry.names):
                for phrase in columns[""]:
                    local = float(sims[phrase][i])
                    # Corroborate independent clauses with the complete owner
                    # view. No global threshold change for single questions.
                    support = max(local, .75 * similarity + .25 * local)
                    shared = set(phrase).intersection(entry.item.content) - set("我本人")
                    if values or (shared and support >= .56 and max(local, similarity) >= .60):
                        row = (support, entry, bool(values))
                        if phrase not in extra or support > extra[phrase][0]:
                            extra[phrase] = row
            if values:
                for lane, value in zip(lanes, values):
                    if value > 0:
                        lane.append((value, entry))
        for lane in lanes:
            lane[:] = nlargest(LANE_SIZE, lane, key=lambda pair: pair[0])
    if count != index.count:
        raise ValueError("incomplete_index")
    if not any(lanes) and not opening and leaders:
        first, entry = leaders[0]
        second = leaders[1][0] if len(leaders) == 2 else None
        if query.isolated_preference(entry, first, second):
            lanes[0].append((first, entry))
    covered = {entry.item for lane in lanes for _, entry in lane}
    if covered and len(covered) < LIMIT:
        for score, entry, admitted in extra.values():
            if not admitted and entry.item not in covered:
                lanes[0].append((score, entry))
                covered.add(entry.item)
                if len(covered) == LIMIT:
                    break
    fallback = due is not None and not any(lanes)
    if fallback:
        lanes[2].append((1., due))
    return tuple(tuple(e for _, e in lane) for lane in lanes), query.today, fallback

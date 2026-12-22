"""Compare literal, reviewed discriminators. Names and preferences alone are never anchors."""
from collections import defaultdict

KINDS = {"role", "event", "origin"}


def align(quote, content, name, anchors):
    """Keep an exact, adjacent role label in the candidate sent for review.
    An ancillary event may provide context for review without being asserted
    as a fact in this sibling claim. Only grounded() spans can route recall.
    """
    from .evidence_verifier import require
    role = anchors.get("role")
    attached = bool(role and quote.count(name) == content.count(name) == 1 and role + name in quote)
    if attached and role not in content:
        content = content.replace(name, role + name)
    for kind, span in anchors.items():
        require(span in content or (attached and kind == "event"))
    return content


def grounded(data):
    spans = dict(data.get("anchors", {}))
    if data.get("kind") == "relation":
        spans.setdefault("role", data.get("relation"))
    if data.get("alias"):
        spans["alias"] = data["alias"]
    return tuple((k, v) for k, v in spans.items()
                 if isinstance(v, str) and 2 <= len(v) <= 32
                 and v in data.get("quote", "") and v in data.get("content", ""))


def profiles(rows):
    result = defaultdict(set)
    for key, _, data, _ in rows:
        ids = set(data.get("_people", {}).values())
        if key and len(ids) == 1:
            result[next(iter(ids))].update(grounded(data))
    return result


def identify(candidates, catalog, anchors):
    """Intersect independent witnesses. A disjoint role or provenance
    requires a separate profile, never silently attach to the only name.
    """
    if not candidates:
        return "new", None
    remaining = set(candidates)
    hit = different = False
    for kind, value in anchors:
        known = {p for p in candidates if any(k == kind for k, _ in catalog.get(p, ()))}
        exact = {p for p in known if (kind, value) in catalog[p]}
        if exact:
            hit = True
            remaining &= exact
        elif known == candidates and kind != "alias":
            different = True
    if different:
        return ("ambiguous" if hit else "new"), None
    if len(remaining) == 1:
        return "bound", next(iter(remaining))
    return "ambiguous", None


def resolve(name, data, people, catalog, names):
    from .reference_scope import ambiguous
    quote = data.get("quote", "")
    if ambiguous(quote, name, names):
        # A separately extracted event can contain features of the
        # collision classifier. Never mask a named clause or a contrast.
        from .reference_scope import CLAUSES
        spans = data.get("anchors", {})
        role, event = spans.get("role"), spans.get("event")
        if not (role and event and role != event
                and quote.count(name) == quote.count(event) == 1
                and role + name in quote and role in data.get("content", "")
                and not any(other in quote for other in names if other != name)
                and any(event in part and name not in part for part in CLAUSES.split(quote))
                and not ambiguous(name + "，" + event, name, names)
                and not ambiguous(quote.replace(event, ""), name, names)):
            return "ambiguous", None
    status, pid = identify(people.get(name, set()), catalog, grounded(data))
    alias = data.get("alias")
    if alias and (not pid or people.get(alias, {pid}) != {pid}):
        return "ambiguous", None
    return status, pid


def select(index, text, mentioned):
    """Only consult admitted, single-person entries. Withheld summaries
    cannot contribute a discriminator to a foreground answer.
    """
    from .reference_scope import ambiguous
    if not index.conflicts:
        return {}
    groups, catalog = defaultdict(set), defaultdict(set)
    for _, entries, _ in index.pages:
        for entry in entries:
            labels = entry.fields.people
            ids = {pid for _, pid in labels}
            if len(ids) == 1:
                pid = next(iter(ids))
                catalog[pid].update(entry.fields.anchors)
                for label, _ in labels:
                    groups[label].add(pid)
    selected = {}
    for name in index.conflicts:
        ids = groups[name]
        if len(ids) < 2 or ambiguous(text, name, mentioned):
            continue
        anchors = {pair for pid in ids for pair in catalog[pid] if pair[1] in text}
        if name not in mentioned and not any(k == "alias" and v in mentioned for k, v in anchors):
            continue
        # A more specific label subsumes its own shorter suffix.
        anchors = {(k, v) for k, v in anchors if not any(
            kind == k and v != other and v in other for kind, other in anchors)}
        status, pid = identify(ids, catalog, anchors)
        if status == "bound":
            selected[name] = pid
    return selected

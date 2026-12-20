"""Request-local, version-bound choices for explicit owner reschedules."""
from . import plan_calendar, typed_memory
from .identity import Rejected
from .memory_policy import clean


def options(driver, scope, permission, binding, day):
    """Do not silently omit a competing plan when its disclosure is forbidden."""
    db = driver.db
    rows = db.execute("""
        SELECT e.memory_id,e.version,p.policy_id,p.denied,p.category,p.chat_receipt,r.receipt
        FROM memory_events e JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
        LEFT JOIN memory_version_policy p USING(memory_id,version)
        LEFT JOIN eligible_assisted_recall r ON (r.memory_id,r.version,r.recipient,r.binding_hash,
          r.permission_version)=(e.memory_id,e.version,?,?,?)
        WHERE (e.owner_id,e.character_id,e.actor_id,e.valid_at)=(?,?,?,?)
          AND e.time_precision='day' AND e.phase IN ('planned','changed')
          AND v.status='active' AND v.permission_version=? AND v.valid_from<=?
          AND (v.valid_until IS NULL OR v.valid_until>?)
        ORDER BY e.memory_id LIMIT 9
    """, (binding["chat_recipient"], binding["chat_binding"], permission,
          *scope, driver.memory.owner_actor(), day, permission, driver.clock(), driver.clock())).fetchall()
    if len(rows) > 8:
        return ()
    result = []
    for mid, version, policy, denied, category, expected, receipt in rows:
        if (not receipt or receipt != expected or denied or category != "plan"
                or not policy or policy != binding["policy_id"]):
            return ()
        key = mid, version
        try:
            group = typed_memory.closure(driver.memory, scope, permission, *key, at=driver.clock())
        except Rejected:
            return ()
        old = group[key]["payload"]
        if (len(group) != 1 or old["actor"] != "owner" or old.keys() & {"condition", "recipient", "object_person"}
                or not all(clean(old[k]) for k in ("quote", "content"))):
            return ()
        result.append((key, receipt, old["content"]))
    return tuple(result)


def prepare(driver, scope, permission, binding, proposals, bases, received):
    """Mark every dated move as pending unless one authorized choice passes."""
    pending, claims = {}, []
    policy = binding["policy"]["plan"]
    for pos, n, data, stance, _ in proposals:
        if stance != "event" or data["actor"] != "owner":
            continue
        move = plan_calendar.move_days(data, received[n - 1])
        if not move:
            continue
        day = int(move[0][1].timestamp() * 1000)
        pending[pos] = (day, ())
        if (not policy["auto"] or not policy["chat"] or bases[pos] != "explicit"
                or not all(clean(data[k]) for k in ("content", "quote"))):
            continue
        choices = options(driver, scope, permission, binding, day)
        if choices:
            pending[pos] = (day, choices)
            claims.append(dict(id=pos, original=data["quote"], claim={"content": data["content"]},
                               old_day=move[0][0], destination=move[1][0],
                               plans=[entry[2] for entry in choices]))
    return pending, claims


def resolve(pending, selected, current):
    matches = {}
    for pos, (day, choices) in pending.items():
        slot = selected.get(pos)
        if (type(slot) is int and 1 <= slot <= len(choices) and current(day) == choices):
            matches[pos] = ("conflict", choices[slot - 1][0], None)
        else:
            matches[pos] = ("ambiguous", None, None)
    return matches

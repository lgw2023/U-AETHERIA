"""Request-local, version-bound choices for explicit owner reschedules."""
from . import plan_calendar, typed_memory, projection_gate, plan_history, growth_metrics
from .identity import Rejected
from .memory_policy import clean, questionable_basis


def options(driver, scope, permission, binding, day):
    """Do not silently omit a competing plan when its disclosure is forbidden."""
    db = driver.db
    mode, day = day
    rows = db.execute("""
        SELECT e.memory_id,e.version,p.policy_id,p.denied,p.category,p.chat_receipt,r.receipt
        FROM memory_events e JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
        LEFT JOIN memory_version_policy p USING(memory_id,version)
        LEFT JOIN eligible_assisted_recall r ON (r.memory_id,r.version,r.recipient,r.binding_hash,
          r.permission_version)=(e.memory_id,e.version,?,?,?)
        WHERE (e.owner_id,e.character_id,e.actor_id)=(?,?,?) AND (? IS NULL OR e.valid_at=?)
          AND ((?='restore' AND e.phase='cancelled') OR
               (?<>'restore' AND e.time_precision='day' AND e.phase IN ('planned','changed')))
          AND v.status='active' AND v.permission_version=? AND v.valid_from<=?
          AND (v.valid_until IS NULL OR v.valid_until>?)
        ORDER BY e.memory_id LIMIT 9
    """, (binding["chat_recipient"], binding["chat_binding"], permission,
          *scope, driver.memory.owner_actor(), day, day, mode, mode, permission, driver.clock(), driver.clock())).fetchall()
    if len(rows) > 8:
        return ()
    result = []
    blocked = projection_gate.denied(db, scope)
    for mid, version, policy, denied, category, expected, receipt in rows:
        if (not receipt or receipt != expected or denied or category != "plan"
                or not policy or policy != binding["policy_id"]):
            return ()
        key = mid, version
        try:
            group = typed_memory.closure(driver.memory, scope, permission, *key, at=driver.clock())
            source, _ = typed_memory.source(driver.memory, scope, permission, group[key]["evidence"])
            if source["source_event_id"] in blocked or (mode != "restore" and not group[key].get("plan_day")):
                return ()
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
        cancel = data["phase"] == "cancelled"
        restoring = data.get("transition") == "restore"
        if restoring:
            original = None
            target = plan_calendar.event_day(data, received[n - 1])
            if not target or move or not plan_history.current_day(target[1].date(), driver.clock()):
                pending[pos] = (None, ())
                continue
        elif cancel:
            original = plan_calendar.cancellation_day(data, received[n - 1])
            if not original and (data.get("time_quote") or plan_calendar.has_calendar_hint(data["quote"])):
                pending[pos] = (None, ())
                continue
        elif move:
            original = move[0]
            if not plan_history.current_day(move[1][1].date(), driver.clock()):
                pending[pos] = (None, ())
                continue
        elif data.get("transition"):
            pending[pos] = (None, ())
            continue
        else:
            continue
        day = int(original[1].timestamp() * 1000) if original else None
        mode = "restore" if restoring else "cancel" if cancel else "move"
        day = mode, day
        pending[pos] = (day, ())
        if (not policy["auto"] or not policy["chat"] or bases[pos] != "explicit"
                or data.keys() & {"condition", "recipient", "object_person"} or questionable_basis(data)
                or not all(clean(data[k]) for k in ("content", "quote"))):
            continue
        choices = options(driver, scope, permission, binding, day)
        if choices and any(not plan_history.newer(driver.db, key[0], received[n - 1])
                           for key, _, _ in choices):
            growth_metrics.event("older_plan")
            continue
        if choices:
            pending[pos] = (day, choices)
            claims.append(dict(id=pos, original=data["quote"], claim={"content": data["content"]},
                               operation=mode,
                               old_day=original[0] if original else None, destination=None if cancel else target[0] if restoring else move[1][0],
                               plans=[entry[2] for entry in choices]))
    return pending, claims


def resolve(pending, selected, current):
    matches = {}
    for pos, (day, choices) in pending.items():
        slot = selected.get(pos)
        if (type(slot) is int and 1 <= slot <= len(choices) and current(day) == choices):
            matches[pos] = ("conflict", choices[slot - 1][0], None)
        else:
            growth_metrics.event("plan_abstain")
            matches[pos] = ("ambiguous", None, None)
    return matches


def retire(driver, scope, key, stamp):
    """Invalidate the materialized time and any invitation already reserved for this version."""
    from . import care
    db = driver.db
    setting = driver.current()
    if not setting:
        raise Rejected("authorization_changed")
    full = driver.scope_of(setting)
    if full[:2] != scope:
        raise Rejected("authorization_changed")
    care.write(db, full, "plan/" + stamp, state="cancelled")
    policy = driver.core.proactive
    event = policy.open_event()
    if event and event["reason"] == care.REASON:
        proof = care.read(db, full, "event/" + event["event_id"])
        if (proof.get("mid"), proof.get("version")) == key:
            policy.end(event, driver.clock(), "suppressed", "settings_changed")


def publish(driver, batch, scope, permission, moves, selected, current):
    """A semantic selection is necessary but cannot override the local version and policy."""
    from .memory import digest
    from .memory_policy import change, decisions
    from .memory_review_authority import review_payload
    db, memory = driver.db, driver.memory
    for cid, row in decisions(db, batch).items():
        pos = row["item_no"]
        if (pos not in selected or pos not in moves or row["decision"] != "conflict"
                or row["category"] != "plan" or not row["chat"] or row["sensitivity"] != "ordinary"):
            continue
        day, choices = moves[pos]
        key = row["memory_id"], row["version"]
        if (not choices or current(day) != choices or key != choices[selected[pos]-1][0]
                or db.execute("""SELECT count(*) FROM memory_batch_items b JOIN memory_candidates c
                    ON c.id=b.candidate_id WHERE b.memory_id=? AND b.decision='conflict'
                    AND c.status='pending'""", (key[0],)).fetchone()[0] != 1):
            continue
        db.execute("SAVEPOINT move_plan")
        try:
            item = memory.inspect(scope[1], cid)
            detail = item["typed"]
            old, new = detail["previous"], detail["payload"]
            if (item["blocks"] or item["status"] != "pending" or item["version"] != 1
                    or item["base_version"] != key[1] or not old or detail["confirm_distinct"]
                    or any(c["kind"] != "different_value" for c in item["conflicts"])
                    or new["actor"] != "owner" or new["phase"] not in ("planned", "cancelled")
                    or new["phase"] == "planned" and new.get("precision") != "day"):
                continue
            raw, _ = typed_memory.source(memory, scope, permission, detail["evidence"], cid)
            if raw["source_event_id"] in projection_gate.denied(db, scope):
                continue
            if not plan_history.corresponds(old["payload"], new, choices):
                continue
            command = change(item)
            result = memory._review_locked(scope, permission, cid, "move_" + cid, command,
                                           review_payload(cid, command, digest))
            fresh = result["memory_id"], result["memory_version"]
            if fresh != (key[0], key[1]+1) or not db.execute(
                    "SELECT 1 FROM eligible_assisted_recall WHERE memory_id=? AND version=?", fresh).fetchone():
                raise Rejected("authorization_changed")
            db.execute("UPDATE memory_version_policy SET automatic=1 WHERE memory_id=? AND version=?", fresh)
            retire(driver, scope, key, old["stamp"])
            growth_metrics.event("plan_" + day[0])
        except Rejected:
            db.execute("ROLLBACK TO move_plan")
        finally:
            db.execute("RELEASE move_plan")


def restore(driver, scope, entry, *, remove=()):
    """Append the newest surviving self-contained decision with its source clock."""
    import json
    from .identity import now_ms, new_id
    from .memory import digest
    from .memory_policy import correction_grant, published
    from .typed_memory import check
    db, memory = driver.db, driver.memory
    mid, ver = entry["memory_id"], entry["memory_version"]
    owner = scope[:2]
    setting = driver.current(scope)
    grant = driver.grant(setting)
    inherited = correction_grant(db, owner, mid)
    check(grant and grant["starts_at"] <= driver.clock() and not driver.expired(grant, driver.clock())
          and inherited and inherited["category"] == "plan")
    permission = setting["permission_version"]
    bound = json.loads(grant["binding"])
    check(driver.api_binding(ready=False)[1] == bound and digest(bound) == grant["binding_hash"])
    check(bound["policy"]["plan"]["chat"] and bound["policy_id"] == inherited["policy_id"])
    active = typed_memory.closure(memory, owner, permission, mid, ver)[mid, ver]
    blocked = projection_gate.denied(db, owner)
    latest, _ = typed_memory.source(memory, owner, permission, active["evidence"])
    check(latest["source_event_id"] not in blocked)
    if not remove:
        check(not db.execute("""SELECT 1 FROM memory_batch_items b JOIN memory_candidates c
              ON b.candidate_id=c.id WHERE b.memory_id=? AND c.status='pending'""", (mid,)).fetchone())
    prior = plan_history.approved(driver, owner, mid, permission, bound["policy_id"],
                                  blocked.union(remove), ver if remove else ver-1)
    if prior is None:
        check(remove)
        typed_memory.revoke(db, owner, mid, ver)
        db.execute("UPDATE memory_version_policy SET denied=1 WHERE memory_id=? AND version=?", (mid, ver))
        retire(driver, owner, (mid, ver), active["stamp"])
        return dict(memory_id=mid, version=ver, status="withdrawn")
    stored = json.loads(prior["qualifiers"])
    data, eid = stored["payload"], prior["source_evidence_id"]
    current = typed_memory.base(memory, owner, permission, mid, ver)
    now, actor, review = now_ms(), memory.owner_actor(), new_id()
    check(now >= current["valid_from"])
    typed_memory.revoke(db, owner, mid, ver)
    memory.supersede(owner, mid, current, now, now)
    memory.write_version(owner, mid, ver+1, prior, permission, now, None, actor, now, review,
                         "user_correction", [eid])
    typed_memory.write_payload(memory, owner, mid, ver+1, eid, data, {}, [], stored.get("plan_day"), correction="rebuild" if remove else "undo")
    result = dict(memory_id=mid, version=ver+1, status="active", derived_from=prior["version"])
    db.execute("""INSERT INTO memory_reviews(id,owner_id,character_id,request_key,request_hash,memory_id,
        action,result,created_by,created_at) VALUES (?,?,?,?,?,?,'correct',?,?,?)""",
        (review, *owner, ("withdraw_" if remove else "restore_")+entry["candidate_id"], digest(entry), mid, json.dumps(result), actor, now))
    published(memory, mid, ver+1, None, inherited)
    typed_memory.closure(memory, owner, permission, mid, ver+1, at=now,
                         receipt=(bound["chat_recipient"], bound["chat_binding"]))
    retire(driver, owner, (mid, ver), active["stamp"])
    growth_metrics.event("plan_rebuild")
    return result

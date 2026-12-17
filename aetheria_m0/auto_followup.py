"""The explicitly granted, finite local memory use behind scheduled invitations."""

from .identity import Rejected, Scope, valid_id
from .memory import digest
from .social_evidence import write_transaction

PURPOSE = "local_auto_followup"
REASON = "memory_auto_followup"
DAY = 86_400_000
PLAN_TTL = 7 * DAY
STAMP = ("permission_version", "conversation_version", "context_generation")
MESSAGES = {
    "preference.drink": "想接着聊聊饮品吗？最近喝到过什么喜欢的？",
    "preference.food": "想接着聊聊吃的吗？最近有哪道菜想推荐？",
    "interest.reading": "想接着聊聊阅读吗？最近有读到想分享的书吗？",
}
REF = {"memory_id", "memory_version"}


class AutoFollowup:
    def __init__(self, proactive, *, cooldown=DAY):
        self.proactive = proactive
        self.db = proactive.db
        self.cooldown = cooldown
        self.next_expiry = None
        self.expiry_loaded = False

    def memory(self, scope, permission, ref, now, *, metadata_only=False):
        memory = self.proactive.followup_memory(scope, permission, ref["memory_id"], ref["memory_version"], now,
                                                metadata_only=metadata_only)
        if memory["created_by"] != self.proactive.store.memory.owner_actor():
            raise Rejected("evidence_unavailable")
        return memory

    def preview(self, scope, refs, now):
        if not isinstance(refs, list) or not 1 <= len(refs) <= 3:
            raise Rejected("invalid_request")
        active, stamp, names = self.proactive.target(scope)
        settings = self.proactive.settings(scope)
        if not active:
            raise Rejected("archived")
        if not settings["enabled"] or settings["content_mode"] != "local":
            raise Rejected("followup_requires_local")
        items, topics = [], set()
        for ref in refs:
            if not isinstance(ref, dict) or ref.keys() != REF:
                raise Rejected("invalid_request")
            self.proactive.validate_followup_ref(ref["memory_id"], ref["memory_version"], valid_id)
            memory = self.memory(scope, stamp[0], ref, now)
            topic = memory["topic"]
            if topic in topics:
                raise Rejected("duplicate_followup_topic")
            if self.db.execute("""
                SELECT 1 FROM local_auto_followup_items
                WHERE (owner_id,character_id,memory_id,memory_version)=(?,?,?,?) AND event_id IS NOT NULL
            """, (*scope[:2], ref["memory_id"], ref["memory_version"])).fetchone():
                raise Rejected("auto_followup_used")
            topics.add(topic)
            items.append({**ref, "topic": topic, "content": memory["content"], "message": MESSAGES[topic],
                          "valid_until": memory["valid_until"]})
        result = {**names, "stamp": list(stamp), "settings_version": settings["version"],
                  "items": items, "duration_ms": PLAN_TTL, "maximum": len(items)}
        return {**result, "preview": digest([PURPOSE, scope, result])}

    def change(self, scope, change, request_key, now):
        if change.keys() == {"auto_followup", "preview"}:
            preview = self.preview(scope, change["auto_followup"], now)
            if change["preview"] != preview["preview"]:
                raise Rejected("stale_binding")
            self.db.execute("""
                UPDATE local_auto_followup_plans SET state='replaced'
                WHERE (owner_id,character_id)=(?,?) AND state='active'
            """, scope[:2])
            expires = now + PLAN_TTL
            self.db.execute("INSERT INTO local_auto_followup_plans VALUES (?,?,?,?,?,?,?,?,?,'active')",
                            (*scope, request_key, *preview["stamp"], now, expires))
            self.db.executemany("""
                INSERT INTO local_auto_followup_items
                  (owner_id,character_id,plan_key,position,memory_id,memory_version,topic,expires_at)
                VALUES (?,?,?,?,?,?,?,?)
            """, [(*scope[:2], request_key, position, item["memory_id"], item["memory_version"], item["topic"],
                   min(expires, item["valid_until"] or expires))
                  for position, item in enumerate(preview["items"], 1)])
            # A just-staged expiry may cause an early wake if the transaction
            # rolls back, but can never postpone a committed deadline.
            deadline = min(min(expires, item["valid_until"] or expires) for item in preview["items"])
            self.next_expiry = min(self.next_expiry, deadline) if self.next_expiry is not None else deadline
            return {"key": request_key, "expires_at": expires, "maximum": len(preview["items"])}

        if change.keys() != {"revoke_auto_followup"}:
            raise Rejected("invalid_request")
        ref = change["revoke_auto_followup"]
        if not isinstance(ref, dict) or ref.keys() not in ({"key"}, {"key", "position"}) or not valid_id(ref["key"]):
            raise Rejected("invalid_request")
        position = ref.get("position")
        if "position" in ref and (type(position) is not int or not 1 <= position <= 3):
            raise Rejected("invalid_request")
        plan = self.plan(scope, ref["key"])
        if plan is None or plan["state"] != "active" or now >= plan["expires_at"]:
            raise Rejected("version_conflict")
        if position is None:
            self.db.execute("""
                UPDATE local_auto_followup_plans SET state='revoked' WHERE (owner_id,character_id,plan_key)=(?,?,?)
            """, (*scope[:2], ref["key"]))
        else:
            updated = self.db.execute("""
                UPDATE local_auto_followup_items SET retired='revoked'
                WHERE (owner_id,character_id,plan_key,position)=(?,?,?,?) AND retired IS NULL AND expires_at>?
            """, (*scope[:2], ref["key"], position, now))
            if not updated.rowcount:
                raise Rejected("version_conflict")
        return {"key": ref["key"], "revoked": True, "position": position}

    def expire_scheduled(self, now):
        # Only Core's scheduled pass advances the deadline. A nested status
        # transaction can roll back its own expirations after reading them.
        if self.expiry_loaded and (self.next_expiry is None or self.next_expiry > now):
            return
        self.expire(now)
        self.next_expiry = self.db.execute("""
            SELECT min(expires_at) FROM (
                SELECT expires_at FROM local_auto_followup_plans WHERE state='active'
                UNION ALL
                SELECT expires_at FROM local_auto_followup_items WHERE retired IS NULL
            )
        """).fetchone()[0]
        self.expiry_loaded = True

    def expire(self, now):
        due = self.db.execute("""
            SELECT 1 FROM local_auto_followup_plans WHERE state='active' AND expires_at<=?
            UNION ALL
            SELECT 1 FROM local_auto_followup_items WHERE retired IS NULL AND expires_at<=? LIMIT 1
        """, (now, now)).fetchone()
        if due is None:
            return
        with write_transaction(self.db):
            self.db.execute("""
                UPDATE local_auto_followup_plans SET state='expired' WHERE state='active' AND expires_at<=?
            """, (now,))
            self.db.execute("""
                UPDATE local_auto_followup_items SET retired='expired' WHERE retired IS NULL AND expires_at<=?
            """, (now,))

    def plan(self, scope, key=None):
        return self.db.execute("""
            SELECT * FROM local_auto_followup_plans
            WHERE (owner_id,character_id,conversation_id)=(?,?,?) AND (? IS NULL OR plan_key=?)
            ORDER BY rowid DESC LIMIT 1
        """, (*scope, key, key)).fetchone()

    def items(self, scope, plan):
        return self.db.execute("""
            SELECT * FROM local_auto_followup_items
            WHERE (owner_id,character_id,plan_key)=(?,?,?) ORDER BY position
        """, (*scope[:2], plan["plan_key"])).fetchall()

    def live_item(self, scope, active, stamp, plan, item, now):
        if (not active or plan["state"] != "active" or stamp != tuple(plan[k] for k in STAMP)
                or not plan["authorized_at"] <= now < plan["expires_at"] or item["retired"]
                or now >= item["expires_at"]):
            return False
        try:
            return self.memory(scope, stamp[0], item, now, metadata_only=True)["topic"] == item["topic"]
        except Rejected:
            self.db.execute("""
                UPDATE local_auto_followup_items SET retired='invalid'
                WHERE (owner_id,character_id,plan_key,position)=(?,?,?,?) AND retired IS NULL
            """, (*scope[:2], plan["plan_key"], item["position"]))
            return False

    def status(self, scope, active, stamp, now, *, summary=False):
        with write_transaction(self.db):
            self.expire(now)
            plan = self.plan(scope)
            if not plan:
                return None
            items = []
            retirement = set()
            for item in self.items(scope, plan):
                live = self.live_item(scope, active, stamp, plan, item, now)
                state = ("used" if item["event_id"] else "waiting") if live else "invalid"
                result = {"position": item["position"], "state": state, "expires_at": item["expires_at"],
                          "delivery": item["delivery"], "outcome": item["outcome"],
                          "admitted_at": item["admitted_at"], "displayed_at": item["displayed_at"],
                          "settled_at": item["settled_at"]}
                if live:
                    result.update(topic=item["topic"], memory_version=item["memory_version"])
                items.append(result)
                if not live:
                    retirement.add(item["retired"] or "invalid")
            remaining = sum(item["state"] == "waiting" for item in items)
            state = plan["state"]
            if summary:
                if state == "active" and not remaining:
                    if retirement:
                        state = next(iter(retirement)) if len(retirement) == 1 else "invalid"
                    else:
                        state = "used"
                return {"state": state, "expires_at": plan["expires_at"], "remaining": remaining}
            return {"key": plan["plan_key"], "state": state, "expires_at": plan["expires_at"],
                    "remaining": remaining, "items": items}

    def admit(self, presence, event, now):
        scope = presence.scope
        plan = self.plan(scope)
        if plan is None or plan["state"] != "active":
            return None
        latest = self.db.execute("""
            SELECT max(admitted_at) FROM local_auto_followup_items
            WHERE (owner_id,character_id)=(?,?) AND event_id IS NOT NULL
        """, scope[:2]).fetchone()[0]
        if latest is not None and now < latest + self.cooldown:
            return None
        for item in self.items(scope, plan):
            if not item["event_id"] and self.live_item(scope, True, presence.stamp, plan, item, now):
                self.db.execute("""
                    UPDATE local_auto_followup_items SET event_id=?,admitted_at=?,delivery='pending'
                    WHERE (owner_id,character_id,plan_key,position)=(?,?,?,?)
                """, (event, now, *scope[:2], plan["plan_key"], item["position"]))
                return item
        return None

    def event_detail(self, event, now):
        scope = Scope(event["owner_id"], event["character_id"], event["conversation_id"])
        with write_transaction(self.db):
            self.expire(now)
            item = self.db.execute("""
                SELECT * FROM local_auto_followup_items WHERE event_id=? AND (owner_id,character_id)=(?,?)
            """, (event["event_id"], *scope[:2])).fetchone()
            if item is None:
                return None
            plan = self.plan(scope, item["plan_key"])
            active, stamp, _ = self.proactive.target(scope)
            if (plan and stamp == tuple(event[k] for k in STAMP)
                    and self.live_item(scope, active, stamp, plan, item, now)):
                return {"topic": item["topic"], "memory_version": item["memory_version"],
                        "expires_at": item["expires_at"], "plan_expires_at": plan["expires_at"]}
        return None

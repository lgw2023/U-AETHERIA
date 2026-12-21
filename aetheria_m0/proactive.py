"""Mac-local scheduled companionship and its independent delivery ledger."""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import re
import time

from . import care, named_event, typed_memory
from .memory_relevance import PROGRESS_TOPIC
from .auto_followup import AutoFollowup, MESSAGES as FOLLOWUP_MESSAGES, REASON as AUTO_FOLLOWUP, STAMP as BINDING_STAMP
from .contextual_companion import ContextualCompanion
from .social_evidence import write_transaction
from .social_companion import PHRASES
from .identity import LEGACY, Rejected, Scope, new_id, now_ms, version_check

# Reserved for the private, paired launcher. The suffix identifies the
# AppKit session through handoff, never the owner of a delivery receipt.
def metal_surface(surface):
    return bool(re.fullmatch(r"metal-[0-9a-f]{32}", surface))


TICK = 5
LEASE = 8
MAX_LATENESS = 20_000
TTL = 90_000
EVENT_LIMIT = 256
BUBBLE_PAUSE_MS = 60 * 60_000
PROGRESS_INVITATION = "想接着聊聊上次的事吗？"
EVENT_INVITATION = "想聊聊我们一起取过的那个名字吗？想安静一会儿也好。"
FOLLOWUP_TTL = 24 * 60 * 60_000
METAL_RESOURCES = {"metal/invite-presented", "metal/invite-redraw"}
VISUAL_RESOURCES = METAL_RESOURCES | {"default/待机", "default/自然微笑", "default/认真", "default/平静", "base/E01", "base/E02", "base/E07",
                    "work/E01", "work/W01", "work/E07"}
POLICY_VERSION = 1
FREQUENCIES = {"hourly": 3_600_000, "occasional": 10_800_000, "rare": 21_600_000}
MESSAGES = ("我在这里。想聊的话，随时叫我。", "今天过得怎么样？", "有空的话，要不要聊一会儿？")
# Only a complete first-person request can change a setting. Never parse
# model output, pasted dialogue, bare durations or ambiguous mood cues.
_HOUR = r"(?:(?:一|1|１)个?小时|(?:60|六十)分钟)"
_PROACTIVE = r"主动(?:消息|陪伴|搭话|问候)"
_PAUSE_CHAT = re.compile(
    r"(?:栖光[，,。！!]?)?(?:好了[，,]到这里就好[。！])?"
    r"(?:(?:今天|今晚|今晚上)?我(?:想)?(?:一个人|自己)?(?:安静|待)一?会儿?[，,。]?"
    r"(?:你?别主动来找我[。！])?)?"
    r"(?:请|麻烦)?你?(?:能不能|能|可以)?(?:帮我|替我)?把?"
    rf"(?:{_PROACTIVE}暂停{_HOUR}|暂停{_PROACTIVE}{_HOUR}|暂停{_HOUR}{_PROACTIVE}|"
    rf"(?:接下来|未来|从现在起)?{_HOUR}内?先?(?:别|不要)"
    r"(?:打扰我|主动(?:来)?找我|主动给我发消息|主动搭话)(?:[，,。]能帮我暂停一下)?)"
    r"(?:吧|好吗|吗|可以吗)?[。！？!?]?"
)


_COMPANY = r"(?:栖光[，,]?)?(?:别分析了[，,。])?(?:请|就|先)?(?:安静|静静)(?:地)?陪(?:着)?我(?:一?小?会儿?|一下)?(?:吧|就好)?"
_QUIET_COMPANY = re.compile(_COMPANY + r"[。！!]?")
_NO_REPLY = re.compile(rf"(?:{_COMPANY}[，,。])?(?:这条|这次|现在)?(?:请)?(?:先)?(?:别|不用|不要)(?:回复|回我|说话)(?:了)?[。！!]?")
_ACK = re.compile(r"(?:嗯嗯?|好的?|唔|谢谢你?)[。…]*")


def single_event(topic):
    return (topic.startswith((named_event.TOPIC + ".", PROGRESS_TOPIC + "."))
            and not topic.startswith((PROGRESS_TOPIC + ".scene.", PROGRESS_TOPIC + ".narrative.")))


def invitation(topic):
    if topic.startswith(("m2.", PROGRESS_TOPIC + ".")):
        return PROGRESS_INVITATION
    return EVENT_INVITATION if topic.startswith(named_event.TOPIC + ".") else FOLLOWUP_MESSAGES[topic]


def decline_requested(text):
    return len(text) <= 80 and bool(re.fullmatch(
        r"(?:这?件?事(?:情)?(?:已经)?解决了[，,。])?(?:请)?(?:取消这次续聊|(?:不用|不要|别)再(?:跟进|续聊|提醒我这件事)了?)[。！!]?",
        "".join(text.split())))


def chat_pause_requested(text):
    return len(text) <= 120 and bool(_PAUSE_CHAT.fullmatch("".join(text.split())))


STAGES = ["accepted", "started", "visual_committed", "completed"]
OPEN = ("pending", "claimed", "displayed")
SCOPE = {"character_id", "conversation_id"}
SETTINGS = {"proactive_status": set(), "proactive_configure": {"request_key", "expected_version", "change"},
            "proactive_receipt": {"request_key"},
            "proactive_hint_preview": {"memory_id", "memory_version"},
            "proactive_followup_preview": {"memory_id", "memory_version"},
            "proactive_auto_followup_preview": {"items"}}
SURFACE = {"proactive_presence": {"available"}, "proactive_retire": set(),
           "proactive_claim": {"event_id"}, "proactive_validate": {"event_id"}, "proactive_event": {"event_id"},
           "proactive_settle": {"event_id", "action", "stages"}}
PRESENCE_OPTIONAL = {"care_ready", "auto_followup", "cognition_idle"}
INPUTS = ({method: fields | SCOPE | {"owner_id"} for method, fields in SETTINGS.items()}
          | {method: fields | SCOPE | {"surface_id"} for method, fields in SURFACE.items()})


@dataclass
class Presence:
    scope: tuple
    stamp: tuple
    surface: str
    available: bool
    since: int
    lease_until: float
    cognition_idle: bool = False
    auto_followup: bool = False
    care_ready: bool = False


class Proactive:
    def __init__(self, store, busy, *, clock=now_ms, monotonic=time.monotonic, calendar=None, frequencies=None):
        self.store, self.db, self.busy = store, store.db, busy
        self.clock, self.monotonic = clock, monotonic
        self.calendar = calendar or self.local_calendar
        self.frequencies = FREQUENCIES if frequencies is None else frequencies
        self.context = ContextualCompanion(self)
        self.auto_followup = AutoFollowup(self)
        self.generator = None
        self.desktop = None
        self.presence = None
        self.quiet_until = {}
        self.last_sample = None
        self.ticks = 0
        self.counts = {}
        self.last_reason = None

    @staticmethod
    def local_calendar(now):
        # Re-read the system's zone after a timezone change. The cooldown is UTC.
        time.tzset()
        return datetime.fromtimestamp(now / 1000).astimezone()

    def boot(self):
        with write_transaction(self.db):
            now = self.clock()
            self.auto_followup.expire(now)
            self.db.execute("UPDATE proactive_attempts SET generation='unknown' WHERE generation IN ('admitted','generating')")
            event = self.open_event()
            if event:
                expired = now >= event["expires_at"]
                self.end(event, now, "expired" if expired else "suppressed",
                         "ttl" if expired else "core_restart")

    def metrics(self):
        return {"ticks": self.ticks, "counts": dict(self.counts), "last_reason": self.last_reason}

    def settings(self, scope):
        row = self.db.execute("SELECT * FROM proactive_settings WHERE (owner_id,character_id)=(?,?)",
                              scope[:2]).fetchone()
        if row is None:
            return dict(version=1, enabled=False, frequency="occasional", quiet_start=None, quiet_end=None,
                        paused_until=None, next_due=None, content_mode="local", grant_id=None, adaptive_pacing=False)
        result = {k: bool(row[k]) if k == "enabled" else row[k] for k in
                  ("version", "enabled", "frequency", "quiet_start", "quiet_end", "paused_until", "next_due", "content_mode", "grant_id")}
        # A role disabled by the character permission fence must not silently
        # restore its former opt-in through an older client's enable request.
        result["adaptive_pacing"] = bool(row["enabled"] and row["adaptive_pacing"])
        return result

    def target(self, scope):
        character = self.store.identity.get(scope.character_id)
        conversation = self.store.conversations.get(scope)
        active = character["state"] == conversation["state"] == "active"
        return active, (character["permission_version"], conversation["version"], conversation["context_generation"]), {
            "character": character["display_name"], "conversation": conversation["title"] or f"会话 {conversation['number']}"
        }

    def typed_invitation(self, scope, permission, mid, version, now):
        """Local preview/confirmation uses sealed metadata only, never the account or its summary."""
        memory = self.store.memory
        if memory.access(scope.character_id) != (scope[:2], permission):
            raise Rejected("evidence_unavailable")
        owner = memory.owner_actor()
        visited, limits = {}, []

        def visit(key, depth):
            typed_memory.check(depth <= 8)
            if key in visited:
                typed_memory.check(visited[key] and depth + visited[key] <= 9)
                return visited[key]
            typed_memory.check(len(visited) < 32)
            visited[key] = 0
            kind = typed_memory.version_kind(memory, scope[:2], *key)
            typed_memory.check(kind)
            table = typed_memory.TABLE[kind]
            state = "phase" if kind == "event" else "state"
            bounds = "d.due_from,d.due_until" if kind == "open_loop" else "NULL,NULL"
            row = self.db.execute(f"""
                SELECT i.topic,v.valid_from,v.valid_until,d.valid_at,d.invalid_at,d.{state},{bounds}
                FROM {table} d JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
                JOIN memory_items i ON (i.owner_id,i.character_id,i.id)=(d.owner_id,d.character_id,d.memory_id)
                JOIN memory_source_links l USING(owner_id,character_id,memory_id,version)
                JOIN memory_evidence e ON e.id=l.evidence_id AND e.id=d.source_evidence_id
                JOIN experience_sources x ON x.source_event_id=e.source_event_id
                JOIN conversations c ON c.id=x.conversation_id JOIN conversation_turns q USING(operation)
                JOIN turns t USING(operation)
                WHERE (d.owner_id,d.character_id,d.memory_id,d.version)=(?,?,?,?)
                  AND i.memory_type='summary' AND i.visibility_scope='character_private'
                  AND i.subject_actor_id=? AND d.source_speaker_id=? AND x.actor_id=?
                  AND v.permission_version=? AND e.permission_version=? AND v.sensitivity='ordinary'
                  AND v.status='active' AND c.state='active' AND q.context_generation=c.context_generation
                  AND q.withdrawn_at IS NULL AND t.state='completed' AND d.modality IN ('asserted','planned','corrected')
                  AND NOT EXISTS (SELECT 1 FROM memory_tombstones WHERE memory_id=d.memory_id)
                  AND NOT EXISTS (SELECT 1 FROM memory_invalidations WHERE (memory_id,version)=(d.memory_id,d.version))
                  AND NOT EXISTS (SELECT 1 FROM memory_suppressed_turns WHERE operation=x.operation)
            """, (*scope[:2], *key, owner, owner, owner, permission, permission)).fetchone()
            typed_memory.check(row and row[0].startswith("m2." + kind + "."))
            _, start, end, valid, invalid, phase, due, until = row
            typed_memory.check(start <= now and all(t is None or t <= now for t in (valid, due)))
            limits.extend(t for t in (end, invalid, until) if t is not None)
            allowed = {"open_loop": ("open", "deferred"), "relation": ("confirmed", "corrected"),
                       "event": ("intended", "planned", "in_progress", "changed")}
            typed_memory.check(phase in allowed[kind] or (depth > 1 and kind == "event" and phase == "completed"),
                               "followup_topic_unavailable")
            parents = self.db.execute("""SELECT parent_memory_id,parent_version FROM memory_dependencies
                WHERE (owner_id,character_id,memory_id,version)=(?,?,?,?)""", (*scope[:2], *key))
            visited[key] = 1 + max((visit(tuple(parent), depth+1) for parent in parents), default=0)
            return visited[key]

        visit((mid, version), 1)
        typed_memory.check(not limits or now < min(limits))
        return dict(topic="m2.followup", memory_type="summary", valid_until=min(limits, default=None))

    def invitation_preview(self, scope, permission, mid, version, now):
        if typed_memory.version_kind(self.store.memory, scope[:2], mid, version):
            return self.typed_invitation(scope, permission, mid, version, now)
        return self.followup_memory(scope, permission, mid, version, now, single=True)

    def followup_memory(self, scope, permission, memory_id, version, now, *, metadata_only=False, single=False):
        if single and typed_memory.version_kind(self.store.memory, scope[:2], memory_id, version):
            active, stamp, _ = self.target(scope)
            settings = self.settings(scope)
            if (not active or stamp[0] != permission or not settings["enabled"] or settings["content_mode"] != "local"
                    or not self.db.execute("""SELECT 1 FROM proactive_followups
                        WHERE (owner_id,character_id,conversation_id,memory_id,memory_version)=(?,?,?,?,?)
                        AND (permission_version,conversation_version,context_generation)=(?,?,?)
                        AND authorized_at<=? AND expires_at>?""",
                        (*scope, memory_id, version, *stamp, now, now)).fetchone()):
                raise Rejected("evidence_unavailable")
            return self.typed_invitation(scope, permission, memory_id, version, now)
        memory = self.store.memory_projection.approved(
            scope[:2], permission, self.store.memory.owner_actor(), memory_id, version, timestamp=now,
            metadata_only=metadata_only)
        if single and memory["memory_type"] == "summary" and single_event(memory["topic"]):
            if memory["topic"].startswith(PROGRESS_TOPIC + "."):
                # Don't follow a closed or overtaken balance. Check metadata
                # only, never read later accounts for the invitation.
                kind, unit, _ = memory["topic"][len(PROGRESS_TOPIC)+1:].split(".")
                if kind in ("done", "linked") or self.db.execute("""
                    SELECT 1 FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
                    WHERE (i.owner_id,i.character_id)=(?,?) AND i.topic GLOB ? AND v.status='active'
                    AND i.id<>? AND v.received_at >= (SELECT received_at FROM memory_versions
                        WHERE memory_id=? AND version=?) LIMIT 1
                """, (*scope[:2], f"{PROGRESS_TOPIC}.*.{unit}.*", memory_id, memory_id, version)).fetchone():
                    raise Rejected("followup_topic_unavailable")
            return memory
        if memory["topic"] not in FOLLOWUP_MESSAGES:
            raise Rejected("followup_topic_unavailable")
        return memory

    def followup_preview(self, scope, memory_id, version):
        active, stamp, names = self.target(scope)
        settings = self.settings(scope)
        if not active:
            raise Rejected("archived")
        if not settings["enabled"] or settings["content_mode"] != "local":
            raise Rejected("followup_requires_local")
        memory = self.invitation_preview(scope, stamp[0], memory_id, version, self.clock())
        return {**names, "stamp": list(stamp), "settings_version": settings["version"],
                "message": invitation(memory["topic"])}

    def followup(self, scope, stamp, now):
        state, row, memory = self.checked_followup(scope, stamp, now)
        return (row, memory) if state in ("waiting", "offered") else (None, None)

    def checked_followup(self, scope, stamp, now, *, metadata_only=False):
        row = self.db.execute("""
            SELECT * FROM proactive_followups WHERE (owner_id,character_id,conversation_id)=(?,?,?)
        """, scope).fetchone()
        if row is None:
            return "none", None, None
        if now >= row["expires_at"]:
            # Latch observed expiry across a wall-clock rollback and restart.
            with write_transaction(self.db):
                self.db.execute("""
                    DELETE FROM proactive_followups WHERE (owner_id,character_id,conversation_id,request_key)=(?,?,?,?)
                """, (*scope, row["request_key"]))
            return "expired", row, None
        if now < row["authorized_at"] or stamp != tuple(row[k] for k in BINDING_STAMP):
            return "invalid", row, None
        try:
            memory = self.followup_memory(scope, stamp[0], row["memory_id"], row["memory_version"], now,
                                          metadata_only=metadata_only, single=True)
        except Rejected:
            return "invalid", row, None
        return ("offered" if row["offered_event_id"] else "waiting"), row, memory

    def change_followup(self, scope, stamp, settings, change, request_key, now):
        if change.keys() == {"cancel_followup"}:
            updated = self.db.execute("""
                DELETE FROM proactive_followups WHERE (owner_id,character_id,conversation_id,request_key)=(?,?,?,?)
            """, (*scope, change["cancel_followup"]))
            if not updated.rowcount:
                raise Rejected("version_conflict")
            return
        if change.keys() != {"followup_memory", "followup_version"}:
            raise Rejected("invalid_request")
        memory_id, version = change["followup_memory"], change["followup_version"]
        if not settings["enabled"] or settings["content_mode"] != "local":
            raise Rejected("followup_requires_local")
        memory = self.invitation_preview(scope, stamp[0], memory_id, version, now)
        expires = min(now + FOLLOWUP_TTL, memory["valid_until"] or now + FOLLOWUP_TTL)
        self.db.execute("""
            INSERT OR REPLACE INTO proactive_followups VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL)
        """, (*scope, request_key, *stamp, memory_id, version, now, expires))

    @staticmethod
    def validate_followup_ref(memory_id, version, valid_id):
        if not valid_id(memory_id) or type(version) is not int or not 1 <= version < 2**63:
            raise Rejected("invalid_request")

    def live_followup(self, event, now):
        scope = Scope(event["owner_id"], event["character_id"], event["conversation_id"])
        active, stamp, _ = self.target(scope)
        if not active:
            return False
        row, _ = self.followup(scope, stamp, now)
        return bool(row and row["offered_event_id"] == event["event_id"])

    def status(self, scope):
        active, stamp, names = self.target(scope)
        last = self.db.execute("""
            SELECT * FROM proactive_events WHERE (owner_id,character_id)=(?,?) AND displayed_at IS NOT NULL
              AND (reason NOT IN ('memory_followup','memory_auto_followup') OR conversation_id=?)
            ORDER BY rowid DESC LIMIT 1
        """, scope).fetchone()
        latest = self.db.execute("""
            SELECT e.content_mode,e.status,e.outcome,e.event_id,a.generation,e.conversation_id FROM proactive_events e
            LEFT JOIN proactive_attempts a USING(event_id)
            WHERE (e.owner_id,e.character_id)=(?,?) AND (e.reason NOT IN ('memory_followup','memory_auto_followup') OR e.conversation_id=?)
            ORDER BY e.rowid DESC LIMIT 1
        """, scope).fetchone()
        model = self.generator.review(scope) if self.generator else {"available": False}
        now = self.clock()
        row, _ = self.followup(scope, stamp, now) if active else (None, None)
        followup = (dict(key=row["request_key"], expires_at=row["expires_at"],
                         state="offered" if row["offered_event_id"] else "waiting") if row else None)
        if self.generator:
            if last and last["conversation_id"] != scope.conversation_id and self.generator.has_hint(last):
                last = None
            if latest and latest["conversation_id"] != scope.conversation_id and self.generator.has_hint(latest):
                latest = None
        summary = {k:latest[k] for k in latest.keys() if k != "conversation_id"} if latest else None
        return {"care": care.status(self.db, scope, now) if getattr(self, "care", None) else {},
                "context": self.context.status(scope), "model": model, "latest": summary, **names, "active": active, "stamp": list(stamp), "settings": self.settings(scope),
                "last": self.project(last) if last else None, "now": now, "followup": followup,
                "auto_followup": self.auto_followup.status(scope, active, stamp, now)}

    def receipt(self, scope, key):
        return self.db.execute("""
            SELECT digest,result,character_id,conversation_id FROM proactive_receipts WHERE (owner_id,request_key)=(?,?)
        """, (scope.owner_id, key)).fetchone()

    def configure(self, scope, request):
        payload = {k: request[k] for k in ("expected_version", "change")}
        digest = sha256(json.dumps([*scope, payload], sort_keys=True).encode()).hexdigest()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            existing = self.receipt(scope, request["request_key"])
            if existing:
                if existing["digest"] != digest:
                    raise Rejected("id_conflict")
                return json.loads(existing["result"])
            active, stamp, _ = self.target(scope)
            if not active:
                raise Rejected("archived")
            settings = self.settings(scope)
            version_check(request["expected_version"], settings["version"])
            change = request["change"]
            if not isinstance(change, dict) or change.get("stamp") != list(stamp):
                raise Rejected("stale_binding")
            now = self.clock()
            change = {k: v for k, v in change.items() if k != "stamp"}
            if "enabled" in change:
                mode = change.pop("content_mode", "local")
                if mode == "model" and change["enabled"] is True and self.generator:
                    self.generator.authorize(scope, settings, change.pop("authorization", None))
                elif mode == "local" or (mode == "model" and change["enabled"] is False):
                    settings["content_mode"] = mode
                else:
                    raise Rejected("invalid_request")
            auto_receipt = None
            if "auto_followup" in change or "revoke_auto_followup" in change:
                if any(type(v) is not int for v in payload["change"]["stamp"]):
                    raise Rejected("invalid_request")
                auto_receipt = self.auto_followup.change(scope, change, request["request_key"], now)
            elif "care" in change and getattr(self, "care", None):
                care.configure(self.db, scope, settings, change, now)
            elif "context_action" in change:
                self.context.change(scope, stamp, change, settings["version"] + 1)
            elif "followup_memory" in change or "cancel_followup" in change:
                self.change_followup(scope, stamp, settings, change, request["request_key"], now)
            else:
                self.apply_change(settings, change, now)
                if change.get("enabled") is False and care.read(self.db, scope, "grant"):
                    care.configure(self.db, scope, settings, {"care": False}, now)
                if not settings["enabled"] or settings["content_mode"] != "local":
                    self.db.execute("DELETE FROM proactive_followups WHERE (owner_id,character_id)=(?,?)",
                                    scope[:2])
            settings["version"] += 1
            self.db.execute("""
                INSERT INTO proactive_settings(owner_id,character_id,version,enabled,frequency,quiet_start,
                    quiet_end,paused_until,next_due,content_mode,grant_id,adaptive_pacing)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(owner_id,character_id) DO UPDATE SET version=excluded.version, enabled=excluded.enabled,
                  frequency=excluded.frequency,quiet_start=excluded.quiet_start,quiet_end=excluded.quiet_end,
                  paused_until=excluded.paused_until,next_due=excluded.next_due,
                  content_mode=excluded.content_mode,grant_id=excluded.grant_id,adaptive_pacing=excluded.adaptive_pacing
            """, (*scope[:2], *(settings[k] for k in ("version", "enabled", "frequency", "quiet_start",
                                                     "quiet_end", "paused_until", "next_due", "content_mode", "grant_id",
                                                     "adaptive_pacing"))))
            event = self.open_event()
            if event and (event["owner_id"], event["character_id"]) == scope[:2]:
                self.end(event, now, "suppressed", "settings_changed")
            result = settings if auto_receipt is None else {**settings, "auto_followup": auto_receipt}
            self.db.execute("INSERT INTO proactive_receipts VALUES (?,?,?,?,?,?)",
                            (*scope, request["request_key"], digest, json.dumps(result)))
            return result

    def apply_change(self, settings, change, now):
        if change.keys() == {"pause_minutes"}:
            minutes = change["pause_minutes"]
            if type(minutes) is not int or minutes not in (0, 60, 240) or not settings["enabled"]:
                raise Rejected("invalid_request")
            settings["paused_until"] = now + minutes * 60_000 if minutes else None
            return
        if change.keys() - {"adaptive_pacing"} != {"enabled", "frequency", "quiet_start", "quiet_end"}:
            raise Rejected("invalid_request")
        enabled, frequency = change["enabled"], change["frequency"]
        adaptive = change.get("adaptive_pacing", settings["adaptive_pacing"])
        start, end = change["quiet_start"], change["quiet_end"]
        if (type(enabled) is not bool or type(adaptive) is not bool or not isinstance(frequency, str) or frequency not in self.frequencies
                or not ((start is None and end is None) or
                        (type(start) is int and type(end) is int and 0 <= start < 1440 and 0 <= end < 1440 and start != end))):
            raise Rejected("invalid_request")
        due = settings["next_due"]
        if enabled and (not settings["enabled"] or frequency != settings["frequency"]):
            due = max(due or 0, now + self.frequencies[frequency])
        settings.update(enabled=enabled, frequency=frequency, quiet_start=start, quiet_end=end, next_due=due,
                        adaptive_pacing=enabled and adaptive)
        if not enabled:
            settings["paused_until"] = None

    def extend_after_close(self, event, now):
        # This runs in the displayed event's settlement transaction. Inspect
        # only the last two actually displayed events under this exact settings
        # revision; a timeout or Continue breaks the pair. Suppressed offers
        # that never displayed are not user feedback.
        target = (event["owner_id"], event["character_id"])
        settings = self.settings(target)
        if not settings["adaptive_pacing"] or settings["version"] != event["settings_version"]:
            return
        rows = self.db.execute("""
            SELECT event_id,status,outcome FROM proactive_events
            WHERE (owner_id,character_id,permission_version,settings_version)=(?,?,?,?)
              AND displayed_at IS NOT NULL
            ORDER BY rowid DESC LIMIT 2
        """, (*target, event["permission_version"], event["settings_version"])).fetchall()
        if (len(rows) != 2 or rows[0]["event_id"] != event["event_id"]
                or any((row["status"], row["outcome"]) != ("closed", "user") for row in rows)):
            return
        deadline = now + 2 * self.frequencies[settings["frequency"]]
        self.db.execute("""
            UPDATE proactive_settings SET next_due=max(next_due,?)
            WHERE (owner_id,character_id)=(?,?) AND enabled=1 AND adaptive_pacing=1
              AND version=? AND next_due IS NOT NULL
        """, (deadline, *target, settings["version"]))

    def open_event(self):
        return self.db.execute("""
            SELECT rowid,* FROM proactive_events WHERE status IN ('pending','claimed','displayed')
        """).fetchone()

    @staticmethod
    def quiet(settings, calendar):
        start, end = settings["quiet_start"], settings["quiet_end"]
        if start is None:
            return False
        minute = calendar.hour * 60 + calendar.minute
        return start <= minute < end if start < end else minute >= start or minute < end

    def structured_intent(self, scope, decision):
        action = decision.action
        if action == "pause_proactive":
            return None, lambda target: self.pause_from_chat(target, minutes=decision.minutes)
        if action == "decline_followup":
            return None, self.decline_from_chat
        if action == "no_reply_this_turn":
            return "silent", lambda _: None
        if action == "acknowledge_quiet":
            return "acknowledge", None
        if action == "continue_quiet":
            active, stamp, _ = self.target(scope)
            if active and self.still_quiet(scope, stamp, self.monotonic()):
                return "continue", lambda _: None
        return None, None

    def quiet_turn(self, scope, text):
        """Classify only explicit requests and short unambiguous acknowledgments."""
        # A final independent instruction may follow a full message.
        # Never match across quotes or inside a clause (reported speech,
        # a conditional, or the object of a translation request).
        tail = re.split(r'[。！!？?\n]', outside_quotes(text).rstrip("。！! \t\r\n"))[-1]
        if _NO_REPLY.fullmatch("".join(tail.split())):
            return "silent"
        # The final act can be independent of another request in the
        # same sentence. A reported instruction is not addressed to us.
        from .full_message_claim import FRAMED, HYPOTHETICAL
        parts = re.split(r"[，,；;]", "".join(tail.split()))
        if len(parts) > 1 and _NO_REPLY.fullmatch(parts[-1]):
            context = ''.join(parts[:-1])
            if (context and not set(context).intersection('…他她：:？?')
                    and not any(check.search(context) for check in (FRAMED, HYPOTHETICAL))
                    and not context.endswith(('说', '问', '写', '翻译'))):
                return "silent"
        if len(text) > 64:
            return None
        text = "".join(text.split())
        if _NO_REPLY.fullmatch(text):
            return "silent"
        if _QUIET_COMPANY.fullmatch(text):
            return "acknowledge"
        if _ACK.fullmatch(text) and scope in self.quiet_until:
            active, stamp, _ = self.target(scope)
            if active and self.still_quiet(scope, stamp, self.monotonic()):
                return "continue"
        return None

    def accepted_turn(self, scope, operation, action):
        # The lease is ephemeral, scoped to this conversation generation, and
        # never extended by a replay or an acknowledgment.
        if action == "continue":
            stamp, until, _ = self.quiet_until[scope]
            self.quiet_until[scope] = (stamp, until, operation)
            return
        self.quiet_until.pop(scope, None)
        if action in ("silent", "acknowledge"):
            now = self.monotonic()
            self.quiet_until = {k: v for k, v in self.quiet_until.items() if v[1] > now}
            _, stamp, _ = self.target(scope)
            self.quiet_until[scope] = (stamp, now + 300, operation)

    def quiet_pose(self, scope, operation):
        saved = self.quiet_until.get(scope)
        if not saved or saved[2] != operation:
            return False
        active, stamp, _ = self.target(scope)
        return active and self.still_quiet(scope, stamp, self.monotonic())

    def still_quiet(self, scope, stamp, mono):
        saved = self.quiet_until.get(scope)
        return saved is not None and saved[0] == stamp and mono < saved[1]

    def gate(self, presence, settings, now, mono):
        active, stamp, _ = self.target(presence.scope)
        if not active or stamp != presence.stamp:
            return "binding_changed"
        if not settings["enabled"]:
            return "disabled"
        if (settings["paused_until"] or 0) > now:
            return "paused"
        if self.quiet(settings, self.calendar(now)):
            return "quiet_hours"
        if mono >= presence.lease_until:
            return "surface_lost"
        if metal_surface(presence.surface) and not (
                self.desktop and self.desktop.available(presence)):
            return "surface_unavailable"
        if not presence.available:
            return "surface_unavailable"
        if self.busy() or self.still_quiet(presence.scope, stamp, mono):
            return "busy"
        return self.context.gate(presence.scope)

    def end(self, event, now, status, outcome):
        if event["reason"] == care.REASON:
            if getattr(self, "care", None):
                self.care.shown(event, outcome)
            self.db.execute("UPDATE proactive_events SET message=NULL WHERE event_id=?", (event["event_id"],))
        self.db.execute("UPDATE proactive_events SET status=?,outcome=?,settled_at=? WHERE event_id=?",
                        (status, outcome, now, event["event_id"]))

    def reconcile(self, now, mono, clock_changed=False):
        event = self.open_event()
        if not event:
            return None
        if now >= event["expires_at"]:
            # Observing the event's emotion deadline also retires the underlying
            # daily state, including when the next wall-clock sample goes backwards.
            expression = self.frozen(event).get("expression")
            if expression and now >= expression["valid_until"]:
                self.store.emotion.expired((event["owner_id"], event["character_id"]), expression["policy"],
                                          expression["valid_until"], now)
            self.end(event, now, "expired", "ttl")
            return None
        p = self.presence
        valid = p and (*p.scope, p.surface) == tuple(event[k] for k in
            ("owner_id", "character_id", "conversation_id", "surface_id"))
        same_stamp = valid and p.stamp == tuple(event[k] for k in
            ("permission_version", "conversation_version", "context_generation"))
        settings = self.settings(p.scope) if same_stamp else None
        if clock_changed:
            reason = "clock_changed"
        elif not same_stamp or event["settings_version"] != settings["version"]:
            reason = "binding_changed"
        else:
            reason = self.gate(p, settings, now, mono)
        if not reason and event["reason"] == "memory_followup" and not self.live_followup(event, now):
            reason = "followup_unavailable"
        if not reason and event["reason"] == AUTO_FOLLOWUP and (
                not p.auto_followup or self.auto_followup.event_detail(event, now) is None):
            reason = "followup_unavailable"
        if not reason and not self.store.social_companion.live(event, self.frozen(event)):
            reason = "social_state_changed"
        if not reason and event["reason"] == care.REASON:
            if not getattr(self, "care", None) or not self.care.valid(event, now):
                reason = "care_invalidated"
        elif not reason and event["content_mode"] == "model":
            try:
                self.generator.current(event)
            except Rejected as exc:
                reason = str(exc)
        if reason:
            self.end(event, now, "suppressed", reason)
            return None
        return event

    def clock_changed(self, now, mono):
        last = self.last_sample
        return last is not None and (abs(now - last[0] - (mono - last[1]) * 1000) > MAX_LATENESS
                                     or mono - last[1] > LEASE)

    def tick(self):
        p = self.presence
        now = self.clock()
        self.auto_followup.expire(now)
        if not p:
            return
        mono = self.monotonic()
        jumped = self.clock_changed(now, mono)
        if jumped and self.context.binding:
            self.context.reset()
        self.last_sample = (now, mono)
        self.ticks += 1
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            event = self.reconcile(now, mono, jumped)
            settings = self.settings(p.scope)
            self.db.execute("""
                DELETE FROM proactive_followups WHERE (owner_id,character_id,conversation_id)=(?,?,?) AND expires_at<=?
            """, (*p.scope, now))
            due = settings["next_due"]
            if (settings["enabled"] and due is not None and now >= due and
                    mono < p.lease_until and not event):
                reason = self.gate(p, settings, now, mono)
                if jumped or now - due > MAX_LATENESS or p.since > due:
                    reason = "missed"
                self.schedule(p, settings, now, due, reason)
        if mono >= p.lease_until:
            self.presence = None

    def schedule(self, presence, settings, now, due, outcome):
        event = new_id()
        mode = settings["content_mode"]
        message = None
        reason = "scheduled_check_in"
        if not outcome and mode == "local":
            state, row, _ = self.checked_followup(presence.scope, presence.stamp, now, metadata_only=True)
            if (state == "invalid" and not row["offered_event_id"]
                    and presence.stamp == tuple(row[k] for k in BINDING_STAMP)):
                # An invalidated invitation must not become a generic greeting.
                self.change_followup(presence.scope, presence.stamp, settings,
                                     {"cancel_followup": row["request_key"]}, None, now)
                outcome = "followup_unavailable"
        if not outcome:
            if mode == "model":
                try:
                    self.generator.admit(event, presence, settings, now)
                except Rejected as exc:
                    outcome = str(exc)
            elif self.context.state(presence.scope)[0] == "resumed":
                reason = "resumed_interaction"
                message = "欢迎回来，有空的话聊一会儿？"
                self.context.return_until = 0
            else:
                message = MESSAGES[(due // self.frequencies[settings["frequency"]]) % len(MESSAGES)]
        frozen = {}
        expires = now + TTL
        if not outcome:
            if mode == "local" and reason == "scheduled_check_in":
                row, memory = self.followup(presence.scope, presence.stamp, now)
                if row and not row["offered_event_id"]:
                    reason = "memory_followup"
                    message = invitation(memory["topic"])
                    expires = min(expires, row["expires_at"])
                    self.db.execute("""
                        UPDATE proactive_followups SET offered_event_id=?
                        WHERE (owner_id,character_id,conversation_id)=(?,?,?)
                    """, (event, *presence.scope))
                elif presence.auto_followup:
                    item = self.auto_followup.admit(presence, event, now)
                    if item:
                        reason = AUTO_FOLLOWUP
                        message = FOLLOWUP_MESSAGES[item["topic"]]
                        expires = min(expires, item["expires_at"])
            frozen = self.store.social_companion.snapshot(presence.scope[:2], presence.stamp[0],
                                                        mode == "local" and reason == "scheduled_check_in", True)
            if "wording" in frozen:
                reason = "reviewed_relationship"
                message = PHRASES[frozen["wording"]["state"]]
            for item in frozen.values():
                expires = min(expires, item["valid_until"] or expires)
        status = "suppressed" if outcome else "pending"
        self.db.execute("UPDATE proactive_settings SET next_due=? WHERE (owner_id,character_id)=(?,?)",
                        (now + self.frequencies[settings["frequency"]], *presence.scope[:2]))
        self.db.execute("""
            INSERT INTO proactive_events(event_id,owner_id,character_id,conversation_id,permission_version,
                conversation_version,context_generation,settings_version,surface_id,policy_version,reason,message,
                due_at,created_at,expires_at,status,outcome,settled_at,content_mode)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (event, *presence.scope, *presence.stamp, settings["version"], presence.surface,
              POLICY_VERSION, reason, message, due, now, expires, status, outcome,
              now if outcome else None, mode))
        if frozen:
            self.db.execute("INSERT INTO proactive_social VALUES(?,?,NULL)", (event, json.dumps(frozen)))
        self.db.execute("""
            DELETE FROM proactive_events WHERE rowid <=
                (SELECT rowid FROM proactive_events ORDER BY rowid DESC LIMIT 1 OFFSET ?)
        """, (EVENT_LIMIT,))
        key = outcome or "triggered"
        self.last_reason = key
        self.counts[key] = self.counts.get(key, 0) + 1

    def frozen(self, event):
        row = self.db.execute("SELECT frozen FROM proactive_social WHERE event_id=?", (event["event_id"],)).fetchone()
        return json.loads(row[0]) if row else {}

    def project(self, event):
        info = {}
        if event["outcome"] == "paused_hour":
            info["paused_until"] = event["settled_at"] + BUBBLE_PAUSE_MS
        social = self.db.execute("SELECT frozen,visual FROM proactive_social WHERE event_id=?", (event["event_id"],)).fetchone()
        if social:
            frozen = json.loads(social["frozen"])
            if self.store.social_companion.live(event, frozen):
                info["social"] = {purpose:{"state":ref["state"], "version":ref["version"], "policy":ref["policy"]}
                                  for purpose, ref in frozen.items()}
            if social["visual"]:
                info["visual"] = json.loads(social["visual"])
        if event["content_mode"] == "model":
            attempt = self.db.execute("SELECT categories,generation FROM proactive_attempts WHERE event_id=?",
                                      (event["event_id"],)).fetchone()
            if attempt:
                info.update(categories=json.loads(attempt["categories"]), generation=attempt["generation"])
                if "recent_topic_hints" in info["categories"]:
                    try:
                        self.generator.check_hint_event(event)
                    except Rejected:
                        info["message"] = None
        if event["reason"] == care.REASON:
            info["care"] = True
            if event["status"] not in OPEN or not self.care.valid(event, self.clock()):
                info["message"] = None
        if event["reason"] == "memory_followup":
            if not self.live_followup(event, self.clock()):
                info["message"] = None
            elif event["message"] in (EVENT_INVITATION, PROGRESS_INVITATION):
                info["presentation"] = "reflective"
        if event["reason"] == AUTO_FOLLOWUP:
            detail = self.auto_followup.event_detail(event, self.clock())
            if detail is None:
                info["message"] = None
            else:
                info["auto_followup"] = detail
        return {k: event[k] for k in ("event_id", "character_id", "conversation_id", "policy_version",
                                       "reason", "message", "content_mode", "status", "outcome", "created_at", "expires_at",
                                       "displayed_at", "settled_at")} | info | {
            "stages": json.loads(event["stages"]) if event["stages"] else []
        }

    def delivery(self, method, scope, request):
        surface = request["surface_id"]
        now, mono = self.clock(), self.monotonic()
        p = self.presence
        jumped = self.clock_changed(now, mono) if p else False
        matching = p and p.surface == surface and p.scope == scope
        with self.db:
            if method in ("proactive_claim", "proactive_validate", "proactive_settle"):
                self.db.execute("BEGIN IMMEDIATE")
            if method == "proactive_settle" and request["action"] == "pause_hour":
                if request["stages"] != []:
                    return {}
                # Fence the displayed event and its settings against concurrent
                # edits. A repeated click reads that event's original deadline.
                row = self.surface_event(scope, surface, request["event_id"])
                if row and row["status"] == "closed" and row["outcome"] == "paused_hour":
                    return self.pause_receipt(row["event_id"], row["settled_at"])
                if not row or row["status"] != "displayed":
                    return {}
            if method == "proactive_event":
                row = self.surface_event(scope, surface, request["event_id"])
                if not row:
                    raise Rejected("not_found")
                return self.project(row)
            if method == "proactive_presence":
                if p and not matching and mono < p.lease_until:
                    return {}
                active, stamp, _ = self.target(scope)
                previous = matching and mono < p.lease_until and p.stamp == stamp
                if p and not previous:
                    if self.context.binding:
                        self.context.reset()
                    self.presence = None
                    self.reconcile(now, mono)
                if not active:
                    return {}
                candidate = Presence(scope, stamp, surface, request["available"],
                                     p.since if previous else now, mono + LEASE,
                                     request.get("cognition_idle", request["available"]),
                                     request.get("auto_followup", False), request.get("care_ready", False))
                self.presence = candidate
                event = self.reconcile(now, mono, jumped)
                result = {"event_id": event["event_id"], "status": event["status"]} if event and event["message"] else {}
                if getattr(self, "care", None) and care.active(self.db, scope, now):
                    result["care_armed"] = True
                if metal_surface(surface) and self.desktop and event:
                    result.update(self.desktop.bubble(event))
                if self.context.supported:
                    state, deadline = self.context.state(scope)
                    result.update(context_state=state, valid_until=deadline)
                return result
            if method == "proactive_retire":
                if matching:
                    if self.context.binding:
                        self.context.reset()
                    self.presence = None
                    self.reconcile(now, mono)
                return {}
            if not matching:
                return {}
            event = self.reconcile(now, mono, jumped)
            if method == "proactive_settle" and (not event or event["event_id"] != request["event_id"]):
                row = self.surface_event(scope, surface, request["event_id"])
                if (row and row["status"] == request["action"] and row["status"] in ("closed", "continued")
                        and row["outcome"] != "paused_hour"):
                    return {"status": row["status"]}
            if not event or not event["message"] or event["event_id"] != request["event_id"]:
                return {}
            if method == "proactive_claim" and event["status"] == "pending":
                self.db.execute("UPDATE proactive_events SET status='claimed' WHERE event_id=?", (event["event_id"],))
                return {**self.project(event), "status": "claimed", "social_visual_receipt":True,
                        "pause_hour_supported": True}
            if method == "proactive_validate":
                valid = event["status"] == "claimed"
                if valid and metal_surface(surface):
                    self.desktop.validate(event)
                return {"valid": valid, "valid_until": self.context.state(scope)[1]}
            if method == "proactive_settle":
                return self.settle(event, request, now)
        return {}

    def surface_event(self, scope, surface, event_id):
        return self.db.execute("""
            SELECT * FROM proactive_events WHERE event_id=? AND
                (owner_id,character_id,conversation_id,surface_id)=(?,?,?,?)
        """, (event_id, *scope, surface)).fetchone()

    @staticmethod
    def pause_receipt(event_id, settled_at):
        return {"event_id": event_id, "status": "closed", "outcome": "paused_hour",
                "paused_until": settled_at + BUBBLE_PAUSE_MS}

    def decline_from_chat(self, scope):
        """Retire only this chat's explicit invitation in the submit transaction."""
        removed = self.db.execute("""
            DELETE FROM proactive_followups WHERE (owner_id,character_id,conversation_id)=(?,?,?)
        """, scope)
        if not removed.rowcount:
            return "这个会话没有安排单次续聊。"
        settings = self.settings(scope)
        if settings["enabled"]:
            # Do not immediately replace the declined offer with a generic greeting.
            self.db.execute("""
                UPDATE proactive_settings SET version=version+1, next_due=next_due+?
                WHERE (owner_id,character_id)=(?,?)
            """, (self.frequencies[settings["frequency"]], *scope[:2]))
        event = self.open_event()
        if event and tuple(event[k] for k in Scope._fields) == tuple(scope):
            self.end(event, self.clock(), "suppressed", "settings_changed")
        return "这次续聊已取消。下一次主动问候也会跳过。"

    def pause_from_chat(self, scope, *, minutes=60):
        """Called inside the same immediate transaction as the local reply."""
        settings = self.settings(scope)
        if not settings["enabled"]:
            return "主动陪伴已关闭，不会主动发消息。"
        now = self.clock()
        until = max(settings["paused_until"] or 0, now + min(240, max(60, minutes)) * 60_000)
        if until != settings["paused_until"]:
            changed = self.db.execute("""
                UPDATE proactive_settings SET version=version+1,paused_until=?
                WHERE owner_id=? AND character_id=? AND enabled=1 AND version=?
            """, (until, *scope[:2], settings["version"]))
            if changed.rowcount != 1:
                raise Rejected("version_conflict")
            event = self.open_event()
            if event and (event["owner_id"], event["character_id"]) == scope[:2]:
                self.end(event, now, "suppressed", "settings_changed")
        return f"主动陪伴已暂停到{self.calendar(until):%m月%d日 %H:%M:%S}。想聊时随时叫我。"

    def settle(self, event, request, now):
        action, stages = request["action"], request["stages"]
        if action in care.ACTIONS and not stages and event["status"] == "displayed" and event["reason"] == care.REASON:
            return care.settle(self, self.presence.scope, event, action, now)
        if action == "pause_hour" and stages == [] and event["status"] == "displayed":
            receipt = self.pause_receipt(event["event_id"], now)
            changed = self.db.execute("""
                UPDATE proactive_settings SET version=version+1,paused_until=?
                WHERE owner_id=? AND character_id=? AND enabled=1 AND version=?
            """, (receipt["paused_until"], event["owner_id"], event["character_id"], event["settings_version"]))
            if changed.rowcount == 1:
                self.end(event, now, "closed", "paused_hour")
                return receipt
            return {}
        if action == "displayed" and stages == STAGES:
            if event["status"] not in ("claimed", "displayed"):
                return {}
            visual = request.get("visual")
            if event["status"] == "displayed":
                prior = self.db.execute("SELECT visual FROM proactive_social WHERE event_id=?",
                                        (event["event_id"],)).fetchone()
                original = json.loads(prior[0]) if prior and prior[0] else None
                if original != visual:
                    raise Rejected("id_conflict")
            metal = metal_surface(event["surface_id"])
            if visual is None and (metal or self.frozen(event)):
                raise Rejected("visual_required")
            if visual is not None:
                if (not isinstance(visual, dict) or visual.keys() != {"resource","digest","fallback"}
                        or not isinstance(visual["resource"], str) or visual["resource"] not in VISUAL_RESOURCES
                        or type(visual["fallback"]) is not bool or not isinstance(visual["digest"], str)
                        or not re.fullmatch("[a-f0-9]{64}", visual["digest"])):
                    raise Rejected("invalid_request")
                if (visual["resource"] in METAL_RESOURCES) != metal:
                    raise Rejected("invalid_request")
                if event["status"] == "claimed" and metal and not (
                        self.desktop and self.desktop.confirmed(event, visual)):
                    raise Rejected("stale_presentation")
                if event["status"] == "claimed":
                    self.db.execute("""INSERT INTO proactive_social VALUES(?,'{}',?)
                        ON CONFLICT(event_id) DO UPDATE SET visual=excluded.visual WHERE visual IS NULL""",
                                    (event["event_id"], json.dumps(visual)))
            if event["status"] == "claimed":
                self.db.execute("""
                    UPDATE proactive_events SET status='displayed', displayed_at=?, stages=? WHERE event_id=?
                """, (now, json.dumps(STAGES), event["event_id"]))
            if event["reason"] == care.REASON:
                self.care.shown(event, "displayed")
            receipt = {"status": "displayed", "displayed_at": event["displayed_at"] or now}
            if visual is not None:
                receipt.update(event_id=event["event_id"], visual=visual)
            return receipt
        if stages == [] and action in ("closed", "continued") and event["status"] == "displayed":
            self.end(event, now, action, "user")
            if action == "closed":
                self.extend_after_close(event, now)
            return {"status": action}
        if stages == [] and action == "failed" and event["status"] == "claimed":
            self.end(event, now, "suppressed", "native_unavailable")
            return {"status": "suppressed"}
        return {}

    def command(self, method, request, scope, valid_id):
        optional = {"visual"} if method == "proactive_settle" and request.get("action") == "displayed" else set()
        if method == "proactive_presence":
            optional = request.keys() & PRESENCE_OPTIONAL
            if any(type(request[field]) is not bool for field in optional):
                raise Rejected("invalid_request")
        if scope == LEGACY or request.keys() - {"id", "method"} - optional != INPUTS[method]:
            raise Rejected("invalid_request")
        if method in SETTINGS:
            if request["owner_id"] != scope.owner_id:
                raise Rejected("stale_owner")
            if method == "proactive_status":
                return self.status(scope)
            if method in ("proactive_followup_preview", "proactive_hint_preview"):
                memory_id, version = request["memory_id"], request["memory_version"]
                self.validate_followup_ref(memory_id, version, valid_id)
                if method == "proactive_hint_preview":
                    if not self.generator:
                        raise Rejected("live_unavailable")
                    return self.generator.hint_preview(scope, memory_id, version)
                return self.followup_preview(scope, memory_id, version)
            if method == "proactive_auto_followup_preview":
                return self.auto_followup.preview(scope, request["items"], self.clock())
            if not valid_id(request["request_key"]):
                raise Rejected("invalid_request")
            if method == "proactive_receipt":
                row = self.receipt(scope, request["request_key"])
                if not row or (row["character_id"], row["conversation_id"]) != scope[1:]:
                    raise Rejected("not_found")
                return json.loads(row["result"])
            change = request["change"]
            if isinstance(change, dict):
                if "followup_memory" in change:
                    self.validate_followup_ref(change["followup_memory"], change.get("followup_version"), valid_id)
                if "cancel_followup" in change and not valid_id(change["cancel_followup"]):
                    raise Rejected("invalid_request")
            return self.configure(scope, request)
        if not valid_id(request["surface_id"]) or ("event_id" in request and not valid_id(request["event_id"])):
            raise Rejected("invalid_request")
        if method == "proactive_settle" and (not isinstance(request["stages"], list) or
                request["action"] not in ("displayed", "closed", "continued", "failed", "pause_hour", *care.ACTIONS)):
            raise Rejected("invalid_request")
        if method == "proactive_presence" and type(request["available"]) is not bool:
            raise Rejected("invalid_request")
        return self.delivery(method, scope, request)


_QUOTES = {"“": "”", "「": "」", "‘": "’", '"': '"', "『": "』"}


def outside_quotes(text):
    """Hide nested quoted material while retaining the surrounding speech act."""
    stack = []
    plain = []
    for char in text:
        if stack and char == stack[-1]:
            stack.pop()
        elif char in _QUOTES:
            stack.append(_QUOTES[char])
            if len(stack) == 1:
                plain.append('…')
        elif not stack:
            plain.append(char)
    return '' if stack else ''.join(plain)

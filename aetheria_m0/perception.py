"""Core-owned local capture grants and volatile previews. Times are Unix milliseconds."""

from collections import Counter, deque
from functools import cached_property
import asyncio
import re

from .identity import Rejected, new_id, now_ms

CATEGORIES = ("frontmost_app", "idle_state", "window_metadata", "window_title")
PURPOSES = (
    "local_capture",
    "local_storage",
    "provider_processing",
    "memory_extraction",
    "proactive_use",
)
BUNDLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,199}\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9_.:-]{1,96}\Z")
PROVIDER_STATES = {
    "active",
    "permission_denied",
    "provider_unavailable",
    "sensitive_context_suppressed",
    "degraded",
    "suspended",
    "starting",
}


class PermissionService:
    def __init__(self, db, owner, *, clock=now_ms, ttl_ms=15000):
        self.db, self.owner, self.clock, self.ttl_ms = db, owner, clock, ttl_ms
        self.recent = deque(maxlen=32)
        self.providers = {}
        self.suppressions = {}
        self.leases = {}
        self.last_observed = {}
        self.suspended = set()
        self.counts = Counter()
        self.transitions = Counter()
        self.expiry_timer = None

    @cached_property
    def installation(self):
        return self.db.execute(
            "SELECT installation_id FROM perception_installations WHERE owner_id=?",
            (self.owner,),
        ).fetchone()[0]

    def purge(self):
        if self.expiry_timer is not None:
            self.expiry_timer.cancel()
            self.expiry_timer = None
        now = self.clock()
        self.recent = deque(
            (row for row in self.recent if row["expires_at"] > now), maxlen=32
        )
        if self.recent:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            deadline = min(row["expires_at"] for row in self.recent)
            self.expiry_timer = loop.call_later(
                max(0.001, (deadline - now) / 1000), self.purge
            )

    def grants(self):
        rows = {
            c: {"data_category": c, "version": 0, "status": "off"} for c in CATEGORIES
        }
        for record in self.db.execute(
            "SELECT * FROM perception_grants WHERE owner_id=?", (self.owner,)
        ):
            row = dict(record)
            if row["status"] != "revoked" and self.clock() >= row["expires_at"]:
                row["status"] = "expired"
            rows[row["data_category"]] = row
        return rows

    def rules(self):
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT bundle_id,window_identifier,rule FROM perception_rules WHERE owner_id=? ORDER BY 1,2",
                (self.owner,),
            )
        ]

    def idle_guard(self, grants):
        # Session idle alone never authorizes inspecting the frontmost app. If an
        # exclusion requires that check, depend explicitly on a separate app grant.
        if not any(r["rule"] == "exclude" for r in self.rules()):
            return 0
        app = grants["frontmost_app"]
        return app["version"] if app["status"] == "granted" else None

    def plan(self):
        grants = self.grants()
        guard = self.idle_guard(grants)
        rows = []
        for cat, row in grants.items():
            if row["status"] != "granted" or cat == "idle_state" and guard is None:
                continue
            if cat == "idle_state" and guard:
                row = {
                    **row,
                    "expires_at": min(
                        row["expires_at"], grants["frontmost_app"]["expires_at"]
                    ),
                }
            rows.append({**row, "guard_version": guard if cat == "idle_state" else 0})
        return rows

    def status(self):
        self.purge()
        return {
            "grants": self.grants(),
            "rules": self.rules(),
            "providers": self.overview(),
            "suppression_reasons": dict(self.suppressions),
            "recent": list(self.recent),
        }

    def change(self, category, action, expected, *, duration_ms=None, request_id=None):
        if request_id is not None and (
            not isinstance(request_id, str) or not IDENTIFIER.fullmatch(request_id)
        ):
            raise Rejected("invalid_request")
        with self.db:
            if request_id:
                previous = self.db.execute(
                    """SELECT * FROM perception_requests WHERE owner_id=? AND request_id=?""",
                    (self.owner, request_id),
                ).fetchone()
                if previous:
                    if (category, action, expected, duration_ms) != tuple(
                        previous[k]
                        for k in (
                            "category",
                            "action",
                            "expected_version",
                            "duration_ms",
                        )
                    ):
                        raise Rejected("version_conflict")
                    return {
                        "data_category": category,
                        "status": previous["result_status"],
                        "version": previous["result_version"],
                        "replayed": True,
                    }
            row = self._change(category, action, expected, duration_ms)
            if request_id:
                self.db.execute(
                    "INSERT INTO perception_requests VALUES (?,?,?,?,?,?,?,?)",
                    (
                        self.owner,
                        request_id,
                        category,
                        action,
                        expected,
                        duration_ms,
                        row["status"],
                        row["version"],
                    ),
                )
        if row["version"] != expected:
            self.invalidate(category)
            if category == "frontmost_app" and any(
                r["rule"] == "exclude" for r in self.rules()
            ):
                self.invalidate("idle_state")
        return row

    def change_all(self, action):
        if action not in ("revoke", "pause"):
            raise Rejected("invalid_request")
        changed = []
        with self.db:
            for category, row in self.grants().items():
                if (
                    row["status"] == "granted"
                    or action == "revoke"
                    and row["status"] in ("paused", "expired")
                ):
                    self._change(category, action, row["version"], None)
                    changed.append(category)
        for category in changed:
            self.invalidate(category)
        return {"changed": changed}

    def _change(self, category, action, expected, duration_ms):
        if category not in CATEGORIES or type(expected) is not int or expected < 0:
            raise Rejected("invalid_request")
        row = self.grants()[category]
        target = {
            "grant": "granted",
            "resume": "granted",
            "pause": "paused",
            "revoke": "revoked",
        }.get(action)
        if target is None:
            raise Rejected("invalid_request")
        if expected != row["version"]:
            raise Rejected("version_conflict")
        if row["status"] == target or row["status"] == "off" and action == "revoke":
            return row
        if (
            action == "resume"
            and row["status"] != "paused"
            or action == "pause"
            and row["status"] != "granted"
        ):
            raise Rejected("invalid_request")
        if action == "grant" and row["status"] == "paused":
            raise Rejected("invalid_request")
        expiry = row.get("expires_at", 0)
        if action == "grant":
            if type(duration_ms) is not int or not 1000 <= duration_ms <= 86400000:
                raise Rejected("invalid_request")
            expiry = self.clock() + duration_ms
        self.db.execute(
            """
            INSERT INTO perception_grants VALUES (?,?,?,?,?,'local_capture','local_core','active_login_session',?,?)
            ON CONFLICT(owner_id,data_category) DO UPDATE SET status=excluded.status,version=excluded.version,
                changed_at=excluded.changed_at,expires_at=excluded.expires_at
        """,
            (
                row.get("permission_id") or new_id(),
                self.owner,
                category,
                target,
                expected + 1,
                self.clock(),
                expiry,
            ),
        )
        return self.grants()[category]

    def invalidate(self, category):
        self.suspended.discard(category)
        self.last_observed.pop(category, None)
        self.leases.pop(category, None)
        self.providers.pop(category, None)
        self.suppressions.pop(category, None)
        self.recent = deque(
            (r for r in self.recent if r["data_category"] != category), maxlen=32
        )

    def rule(self, kind, bundle, identifier="", *, remove=False):
        if (
            kind not in ("exclude", "window_allow")
            or not isinstance(bundle, str)
            or not BUNDLE.fullmatch(bundle)
            or not isinstance(identifier, str)
            or (kind == "exclude" and identifier != "")
            or (kind == "window_allow" and not IDENTIFIER.fullmatch(identifier))
        ):
            raise Rejected("invalid_request")
        with self.db:
            if remove:
                changed = self.db.execute(
                    "DELETE FROM perception_rules WHERE owner_id=? AND bundle_id=? AND window_identifier=?",
                    (self.owner, bundle, identifier),
                ).rowcount
            else:
                if len(self.rules()) >= 128 and not any(
                    r["bundle_id"] == bundle and r["window_identifier"] == identifier
                    for r in self.rules()
                ):
                    raise Rejected("invalid_request")
                changed = self.db.execute(
                    "INSERT OR IGNORE INTO perception_rules VALUES (?,?,?,?)",
                    (self.owner, bundle, identifier, kind),
                ).rowcount
            if changed:
                self.db.execute(
                    """UPDATE perception_grants SET version=version+1,changed_at=?
                    WHERE owner_id=? AND status IN ('granted','paused')
                    AND (?='exclude' OR data_category IN ('window_metadata','window_title'))""",
                    (self.clock(), self.owner, kind),
                )
        if changed:
            for category in (
                CATEGORIES if kind == "exclude" else ("window_metadata", "window_title")
            ):
                self.invalidate(category)
        return {"changed": bool(changed)}

    def begin(self, category, version):
        row = next((r for r in self.plan() if r["data_category"] == category), None)
        if not row or row["version"] != version:
            raise Rejected("version_conflict")
        self.invalidate(category)
        lease = new_id()
        self.leases[category] = lease
        self.providers[category] = "starting"
        return {
            "lease": lease,
            "data_category": category,
            "permission_version": version,
            "permission_id": row["permission_id"],
            "expires_at": row["expires_at"],
            "guard_version": row["guard_version"],
            "check_app": category != "idle_state" or bool(row["guard_version"]),
            "rules": [
                r
                for r in self.rules()
                if r["rule"] == "exclude"
                or category in ("window_metadata", "window_title")
            ],
        }

    def end(self, config, state="provider_unavailable"):
        cat = config.get("data_category")
        if cat in self.leases and self.leases[cat] == config.get("lease"):
            self.invalidate(cat)
            self.providers[cat] = state

    def consume(self, config, frame):
        category = config.get("data_category")
        row = next((r for r in self.plan() if r["data_category"] == category), None)
        if (
            not row
            or row["guard_version"] != config.get("guard_version")
            or row["version"] != config.get("permission_version")
            or row["permission_id"] != config.get("permission_id")
            or category not in self.leases
            or self.leases[category] != config.get("lease")
        ):
            return {"accepted": False, "reason": "invalid_grant"}
        state, observed = frame.get("state"), frame.get("observed_at")
        now = self.clock()
        if (
            type(observed) is not int
            or not row["changed_at"] <= observed <= now
            or observed + self.ttl_ms <= now
        ):
            return {"accepted": False, "reason": "expired"}
        if observed < self.last_observed.get(category, 0):
            return {"accepted": False, "reason": "superseded"}
        self.last_observed[category] = observed
        if not isinstance(state, str) or state not in PROVIDER_STATES:
            return {"accepted": False, "reason": "invalid_frame"}
        self.suppressions.pop(category, None)
        if state != "active":
            if state == "sensitive_context_suppressed":
                reason = frame.get("reason")
                self.suppressions[category] = (
                    reason
                    if reason
                    in (
                        "app_unknown",
                        "window_unknown",
                        "app_excluded",
                        "unsafe_label",
                        "app_changed",
                    )
                    else "unknown"
                )
            if state == "suspended" and frame.get("lifecycle") in (
                "will_sleep",
                "did_wake",
                "session_resigned",
                "session_activated",
            ):
                self.transitions[frame["lifecycle"]] += 1
                self.suspended.add(category)
            self.recent = deque(
                (r for r in self.recent if r["data_category"] != category), maxlen=32
            )
            self.providers[category] = state
            return {"accepted": False, "reason": state}
        if category in self.suspended:
            return {"accepted": False, "reason": "suspended_lease"}
        p = frame.get("payload")
        if config.get("idle_only"):
            valid = category == "idle_state" and isinstance(p, dict) and set(p) == {"state"} and p["state"] in ("active", "idle")
        else:
            valid = valid_payload(category, p, self.rules())
        if not valid:
            self.providers[category] = "degraded"
            self.recent = deque(
                (r for r in self.recent if r["data_category"] != category), maxlen=32
            )
            return {"accepted": False, "reason": "invalid_payload"}
        self.providers[category] = state
        self.recent.append(
            {
                "observation_id": new_id(),
                "owner_id": self.owner,
                "host_installation_id": self.installation,
                "source_provider": "macos_l1",
                "source_type": category,
                "observed_at": observed,
                "received_at": now,
                "expires_at": min(row["expires_at"], observed + self.ttl_ms),
                "capture_scope": row["capture_scope"],
                "data_category": category,
                "permission_id": row["permission_id"],
                "permission_version": row["version"],
                "purpose": row["purpose"],
                "recipient": row["recipient"],
                "sensitivity": "sensitive" if category == "window_title" else "private",
                "processing_status": "accepted",
                "payload": dict(p),
            }
        )
        self.purge()
        self.counts[category] += 1
        return {"accepted": True}

    def overview(self):
        summary = {}
        grants = self.grants()
        for category, row in grants.items():
            status = row["status"]
            if (
                category == "idle_state"
                and status == "granted"
                and self.idle_guard(grants) is None
            ):
                summary[category] = "sensitive_context_suppressed"
                continue
            summary[category] = (
                self.providers.get(category, "starting")
                if status == "granted"
                else status
            )
        return summary


def valid_payload(category, p, rules):
    if not isinstance(p, dict):
        return False
    if category == "idle_state":
        return (
            set(p) == {"state", "idle_bucket_s"}
            and p["state"] in ("active", "idle")
            and type(p["idle_bucket_s"]) is int
            and 0 <= p["idle_bucket_s"] <= 86400
            and p["idle_bucket_s"] % 5 == 0
        )
    bundle = p.get("bundle_id")
    if (
        not isinstance(bundle, str)
        or not BUNDLE.fullmatch(bundle)
        or any(r["rule"] == "exclude" and r["bundle_id"] == bundle for r in rules)
    ):
        return False
    if category == "frontmost_app":
        return set(p) == {"bundle_id", "display_name"} and safe_label(
            p["display_name"], 128
        )
    if not any(
        r["rule"] == "window_allow"
        and r["bundle_id"] == bundle
        and r["window_identifier"] == p.get("window_id")
        for r in rules
    ):
        return False
    if category == "window_title":
        return set(p) == {"bundle_id", "window_id", "title"} and safe_label(
            p["title"], 160
        )
    return (
        category == "window_metadata"
        and set(p) == {"bundle_id", "window_id", "visible", "bounds"}
        and p["visible"] is True
        and isinstance(p["bounds"], list)
        and len(p["bounds"]) == 4
        and all(type(n) is int and abs(n) <= 100000 for n in p["bounds"])
        and min(p["bounds"][2:]) > 0
    )


def safe_label(value, limit):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value.isprintable()
        and "/" not in value
        and "\\" not in value
    )


def command(service, method, r):
    """Only Host's inherited Core pipe can reach this dispatcher."""
    if method == "_perception_status":
        return service.status()
    if method == "_perception_plan":
        return {"grants": service.plan()}
    if method == "_perception_change":
        if r.keys() - {
            "method",
            "id",
            "request_id",
            "category",
            "action",
            "expected_version",
            "duration_ms",
        }:
            raise Rejected("invalid_request")
        return service.change(
            r["category"],
            r["action"],
            r["expected_version"],
            duration_ms=r.get("duration_ms"),
            request_id=r.get("request_id"),
        )
    if method == "_perception_rule":
        if "remove" in r and type(r["remove"]) is not bool:
            raise Rejected("invalid_request")
        return service.rule(
            r["rule"],
            r["bundle_id"],
            r.get("window_identifier", ""),
            remove=r.get("remove") is True,
        )
    if method == "_perception_all":
        return service.change_all(r["action"])
    if method == "_perception_begin":
        return service.begin(r["category"], r["version"])
    if method == "_perception_end":
        service.end(r["binding"])
        return {}
    if method == "_perception_sample":
        return service.consume(r["binding"], r["frame"])
    raise Rejected("invalid_request")

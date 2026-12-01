"""Local idle_state → proactive_use. Raw samples never leave PermissionService."""

from .identity import Rejected

CATEGORY = "idle_state"
RETURN_MS = 60_000


class ContextualCompanion:
    def __init__(self, policy, supported=False):
        self.policy = policy
        self.db = policy.db
        self.capture = policy.store.perception
        self.supported = supported
        self.binding = None
        self.sample_clock = None
        self.return_until = 0
        self.peak = 0

    def use(self, scope):
        return self.db.execute("SELECT * FROM proactive_idle_use WHERE owner_id=? AND character_id=?",
                               scope[:2]).fetchone()

    def change(self, scope, stamp, change, version):
        use = self.use(scope)
        capture = self.capture.grants()[CATEGORY]
        if change.keys() != {"context_action", "hours", "capture_version", "installation_id"}:
            raise Rejected("invalid_request")
        if (change["installation_id"] != self.capture.installation or
                change["capture_version"] != capture["version"]):
            raise Rejected("version_conflict")
        action, hours = change["context_action"], change["hours"]
        if action == "grant":
            if not self.supported or type(hours) is not int or hours not in (1, 4, 8):
                raise Rejected("invalid_request")
            # Reuse a shorter M2.2 grant without extending its original expiry.
            duration = hours * 3_600_000
            if capture["status"] != "granted":
                verb = "resume" if capture["status"] == "paused" else "grant"
                capture = self.capture._change(CATEGORY, verb, capture["version"], duration)
            until = min(capture["expires_at"], self.policy.clock() + duration)
            self.db.execute("""INSERT OR REPLACE INTO proactive_idle_use VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                            (*scope, self.capture.installation, *stamp, capture["version"], version, "granted", until))
        elif action == "revoke_capture" and hours == 0 and use:
            self.capture._change(CATEGORY, "revoke", capture["version"], None)
        elif action in ("pause", "revoke", "off") and hours == 0 and use:
            status = {"pause": "paused", "revoke": "revoked", "off": "off"}[action]
            self.db.execute("UPDATE proactive_idle_use SET status=?,use_version=? WHERE owner_id=? AND character_id=?",
                            (status, version, *scope[:2]))
        else:
            raise Rejected("invalid_request")

    def permissions(self, scope):
        use = self.use(scope)
        if not use or use["status"] == "off":
            return "off", None
        if not self.supported:
            return "unsupported", None
        if use["status"] != "granted":
            return use["status"], None
        active, stamp, _ = self.policy.target(scope)
        if (not active or use["installation_id"] != self.capture.installation or scope.conversation_id != use["conversation_id"]
                or stamp != tuple(use[k] for k in ("permission_version", "conversation_version", "context_generation"))):
            return "binding_changed", None
        grants = self.capture.grants()
        cap = grants[CATEGORY]
        if use["expires_at"] <= self.policy.clock() or cap["status"] == "expired":
            return "expired", None
        if cap["status"] != "granted" or cap["version"] != use["capture_version"]:
            return "capture_changed", None
        guard = self.capture.idle_guard(grants)
        if guard is None:
            return "guard_missing", None
        expires = min(use["expires_at"], cap["expires_at"], grants["frontmost_app"]["expires_at"] if guard else cap["expires_at"])
        p = self.policy.presence
        settings = self.policy.settings(scope)
        if not settings["enabled"] or (settings["paused_until"] or 0) > self.policy.clock():
            return "paused", None
        if not p or p.scope != scope or p.stamp != stamp or p.lease_until <= self.policy.monotonic():
            return "waiting", None
        # Surface and its lifetime are part of the grant consumed by this collector.
        identity = (*scope, *stamp, use["use_version"], p.surface, p.since, cap["version"], guard)
        return None, (identity, dict(cap, guard_version=guard, expires_at=expires))

    def reset(self):
        self.capture.invalidate(CATEGORY)
        self.binding = self.sample_clock = None
        self.return_until = 0

    def plan(self):
        p = self.policy.presence
        permit = self.permissions(p.scope)[1] if p else None
        if self.binding and (not permit or self.binding != permit[0]):
            self.reset()
        return permit

    def state(self, scope):
        reason, permit = self.permissions(scope)
        if reason:
            return reason, 0
        if self.binding != permit[0]:
            return ("unavailable" if self.capture.providers.get(CATEGORY) == "provider_unavailable" else "waiting"), 0
        now, mono = self.policy.clock(), self.policy.monotonic()
        if not self.sample_clock or not self.capture.recent:
            return ("waiting" if self.capture.providers.get(CATEGORY) in (None, "starting", "active") else "unavailable"), 0
        wall, previous_mono = self.sample_clock
        obs = self.capture.recent[-1]
        until = min(permit[1]["expires_at"], obs["expires_at"])
        if (mono < previous_mono or abs((now-wall) - (mono-previous_mono)*1000) > 1000 or now >= until
                or (mono-previous_mono)*1000 >= self.capture.ttl_ms):
            self.return_until = 0
            return "waiting", 0
        if obs["payload"]["state"] == "idle":
            return "idle", 0
        return ("resumed" if now < self.return_until else "active"), until

    def gate(self, scope):
        state, _ = self.state(scope)
        return None if state in ("active", "resumed", "off") else "context_" + state

    def status(self, scope):
        use = self.use(scope)
        state, _ = self.state(scope)
        return dict(supported=self.supported, state=state, enabled=bool(use and use["status"] != "off"),
                    installation_id=self.capture.installation, capture_version=self.capture.grants()[CATEGORY]["version"],
                    expires_at=use["expires_at"] if use else None)

    def command(self, method, request):
        # The writer lock linearizes a loss of eligibility with sendProactive().
        # A pending event's irreversible settlement is its revocation fence.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            # A delayed new sample cannot revive an event whose last witness expired.
            if method == "_perception_sample":
                self.policy.reconcile(self.policy.clock(), self.policy.monotonic())
            result = self._command(method, request)
            self.policy.reconcile(self.policy.clock(), self.policy.monotonic())
            return result

    def _command(self, method, request):
        permit = self.plan()
        if method == "_perception_plan":
            return {"grants": [dict(permit[1], context_version=permit[0])] if permit else [],
                    "lease_remaining": max(0, self.policy.presence.lease_until - self.policy.monotonic()) if permit else None}
        if method == "_perception_begin":
            if (not permit or request.get("category") != CATEGORY or request.get("version") != permit[1]["version"]
                    or list(permit[0]) != request.get("context_version")):
                raise Rejected("invalid_grant")
            self.reset()
            config = self.capture.begin(CATEGORY, request["version"])
            self.binding = permit[0]
            return dict(config, expires_at=permit[1]["expires_at"], idle_only=True)
        binding = request.get("binding", {})
        if (not permit or self.binding != permit[0] or binding.get("data_category") != CATEGORY or
                not binding.get("lease") or self.capture.leases.get(CATEGORY) != binding["lease"]):
            return {"accepted": False, "reason": "invalid_grant"}
        if method == "_perception_end":
            self.reset()
            self.capture.providers[CATEGORY] = "provider_unavailable"
            return {}
        if method != "_perception_sample":
            raise Rejected("invalid_request")
        frame = request["frame"]
        previous, _ = self.state(self.policy.presence.scope)
        previous_expiry = self.capture.recent[-1]["expires_at"] if self.capture.recent else 0
        observed = frame.get("observed_at")
        if (type(observed) is not int or observed < self.capture.last_observed.get(CATEGORY, -1)
                or observed == self.capture.last_observed.get(CATEGORY) and frame.get("state") == "active"):
            return {"accepted": False, "reason": "superseded"}
        result = self.capture.consume(binding, frame)
        now, mono = self.policy.clock(), self.policy.monotonic()
        if result["accepted"]:
            self.sample_clock = now, mono
            if frame["payload"]["state"] == "idle":
                self.return_until = 0
            elif previous == "idle":
                self.return_until = min(now + RETURN_MS, previous_expiry, self.capture.recent[-1]["expires_at"])
            self.peak = max(self.peak, len(self.capture.recent))
        else:
            self.sample_clock = None
            self.return_until = 0
        return result

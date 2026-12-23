"""Host-scoped offline review, durable receipts and serialized live runtime replacement."""
import asyncio
from hashlib import sha256
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from .credential_binding import BINDING, GENERATION, REVIEWED_REVISION, SELECTION, available, messages_url, target
from .cognitive import ProviderRecipient
from .identity import Rejected
from .live import FIELDS, parse_route, read_route

METHODS = {"service_status", "service_receipt", "service_review", "service_apply", "service_disable"}
EDITABLE = FIELDS - {"version", "enabled", "approved_scope"}
V2_EDITABLE = EDITABLE | {"version", "thinking", "thinking_effort", "public_chars", "reply_schema", "role_schema"}
SCOPE = {"owner_id", "host_id"}
INPUTS = {
    "service_status": SCOPE,
    "service_receipt": SCOPE | {"request_key"},
    "service_review": SCOPE | {"request_key", "expected_revision", "draft"},
    "service_apply": SCOPE | {"request_key", "expected_revision", "draft", "review_key"},
    "service_disable": SCOPE | {"request_key", "expected_revision"},
}


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def document(draft, enabled=False, grant=""):
    if not isinstance(draft, dict):
        raise Rejected("invalid_request")
    if draft.get("version") == 2:
        if draft.keys() - V2_EDITABLE:
            raise Rejected("invalid_request")
    elif draft.keys() != EDITABLE:
        raise Rejected("invalid_request")
    raw = encode(dict(draft, version=draft.get("version", 1), enabled=enabled, approved_scope=grant))
    route = parse_route(raw)
    if not route.grant:
        raise Rejected("invalid_request")
    return raw, route


def projection(route, db, scope):
    if not route or not route.grant:
        return {}
    remaining = route.remaining(db)
    selected = BINDING in os.environ
    return {**route.snapshot(), "messages_url": messages_url(route.public["endpoint"]),
            "credential_available": available(route.public, scope),
            "credential_source": "keychain" if selected else "environment",
            "credential_generation": os.environ.get(GENERATION, "") if selected else "",
            "credential_target": target(scope, route.public),
            "remaining_calls": remaining, "used_calls": route.public["max_calls"] - remaining}


class ServiceSettings:
    def __init__(self, core):
        self.core = core
        self.db = core.store.db
        self.directory = core.config.state
        self.scope = dict(owner_id=core.store.identity.owner_id,
                          host_id=sha256(os.fsencode(self.directory.resolve())).hexdigest())
        self.transition = None
        self.switching = False
        self.deferred_receipt = None

    def latest(self, *, mutation=False):
        where = "AND json_extract(result, '$.target_revision') IS NOT NULL" if mutation else ""
        return self.db.execute(f"""SELECT * FROM service_operations
            WHERE owner_id=:owner_id AND host_id=:host_id {where} ORDER BY serial DESC LIMIT 1""",
                               self.scope).fetchone()

    def lookup(self, key):
        return self.db.execute("""SELECT * FROM service_operations
            WHERE owner_id=:owner_id AND host_id=:host_id AND request_key=:key""",
                               {**self.scope, "key": key}).fetchone()

    def revision(self, disk):
        row = self.latest(mutation=True)
        return f"{row['serial'] if row else 0}.{disk.revision or disk.state}"

    def runtime_status(self):
        core = self.core
        disk = read_route(self.directory) if core.live else None
        remaining = core.live.remaining(self.db) if core.live else 0
        drift = bool(disk and disk != core.live)
        status = "applying" if self.switching else "configuration_changed" if drift else core.runtime_state
        ready = (status == "ready" and core.live and core.live.enabled and not self.deferred_receipt
                 and (core.live.public["version"] != 2 or core.schema_v2))
        return disk, drift, status, remaining, bool(ready and remaining)

    def status(self):
        core = self.core
        disk, drift, status, _, can_send = self.runtime_status()
        last = self.latest()
        return {**self.scope, "adapter": core.config.adapter, "state": status,
                "natural_chat_available": bool(core.schema_v2), "connection": core.connection,
                "can_send": can_send, "disk_changed": drift,
                "revision": self.revision(disk) if disk else "", "disk": projection(disk, self.db, self.scope),
                "applied": projection(core.live, self.db, self.scope), "last": json.loads(last["result"]) if last else {}}

    def record(self, key, method, digest, result):
        with self.db:
            self.db.execute("""INSERT INTO service_operations(owner_id,host_id,request_key,method,digest,result)
                VALUES (:owner_id,:host_id,:key,:method,:digest,:result)""",
                            {**self.scope, "key": key, "method": method, "digest": digest,
                             "result": json.dumps(result)})

    def finish(self, key, result, state, reason=None):
        final = {**result, "state": state}
        if reason:
            final["reason"] = reason
        with self.db:
            self.db.execute("""UPDATE service_operations SET result=:result
                WHERE owner_id=:owner_id AND host_id=:host_id AND request_key=:key""",
                            {**self.scope, "result": json.dumps(final), "key": key})

    def complete(self, key, result, state, reason=None):
        # Disk-full/SQLite write failure after runtime establishment is recoverable
        # without running the transition twice. A cold Core uses the journal.
        self.deferred_receipt = (key, result, state, reason)
        try:
            self.flush_receipt()
        except sqlite3.Error:
            # Leave admission closed until a later RPC can persist the outcome.
            pass

    def flush_receipt(self):
        if self.deferred_receipt:
            self.finish(*self.deferred_receipt)
            self.deferred_receipt = None

    def command(self, method, request, valid_id):
        fields = {k: v for k, v in request.items() if k not in ("method", "id")}
        if fields.keys() != INPUTS[method] or any(fields[k] != v for k, v in self.scope.items()):
            raise Rejected("invalid_request")
        self.flush_receipt()
        if method == "service_status":
            return self.status()
        key = fields["request_key"]
        if not valid_id(key):
            raise Rejected("invalid_request")
        existing = self.lookup(key)
        digest = sha256(encode([method, fields])).hexdigest()
        if existing:
            if method != "service_receipt" and existing["digest"] != digest:
                raise Rejected("id_conflict")
            original = json.loads(existing["result"])
            if original["state"] == "rejected" and method != "service_receipt":
                raise Rejected(original["reason"])
            return original
        if method == "service_receipt":
            raise Rejected("not_found")
        try:
            disk, raw, route, result = self.prepare(method, fields, valid_id)
        except Rejected as exc:
            self.record(key, method, digest, dict(request_key=key, method=method, state="rejected", reason=str(exc)))
            raise
        if method == "service_review":
            result.update(state="reviewed", core_generation=self.core.generation, review=projection(route, self.db, self.scope))
            self.record(key, method, digest, result)
            return result
        result.update(state="applying", target_revision=route.revision)
        self.record(key, method, digest, result)
        self.switching = True
        self.core.retiring = True
        # No await between closing admission, settling the old attempts and
        # cancelling the driver. Its finally blocks own process cleanup.
        try:
            self.core.stop_live("service_changed", revoked=True)
        except sqlite3.Error:
            self.core.runtime_state = "persistence_failed"
            self.switching = False
            self.complete(key, result, "failed", "persistence_failed")
            raise
        finally:
            if self.core.runtime:
                self.core.runtime.cancel()
        self.transition = asyncio.create_task(self.replace(key, result, disk, raw))
        return result

    def prepare(self, method, fields, valid_id):
        if not self.core.live:
            raise Rejected("live_unavailable")
        disk = read_route(self.directory)
        revision = self.revision(disk)
        if self.switching or fields["expected_revision"] != revision:
            raise Rejected("version_conflict")
        if method == "service_disable":
            source = disk if disk.grant else self.core.live
            fields_to_keep = V2_EDITABLE if source.public.get("version") == 2 else EDITABLE
            raw, route = document({k: source.public[k] for k in fields_to_keep if k in source.public})
        else:
            raw, route = document(fields["draft"])
            if route.public.get("reply_schema") != "natural_chat_v1":
                raise Rejected("natural_chat_required")
            if route.public["version"] == 2 and not self.core.schema_v2:
                raise Rejected("live_unavailable")
        result = dict(request_key=fields["request_key"], method=method, revision=revision, grant=route.grant)
        if BINDING in os.environ:
            result.update(credential_selection=os.environ.get(SELECTION), core_generation=self.core.generation)
        if method == "service_apply":
            review = self.lookup(fields["review_key"]) if valid_id(fields["review_key"]) else None
            checked = json.loads(review["result"]) if review else {}
            if checked.get("state") != "reviewed" or checked["revision"] != revision or checked["grant"] != route.grant:
                raise Rejected("version_conflict")
            current = projection(route, self.db, self.scope)
            if any(checked.get("review", {}).get(k) != current[k] for k in
                   ("credential_source", "credential_generation", "credential_available", "credential_target")):
                raise Rejected("version_conflict")
            if BINDING in os.environ and checked.get("core_generation") != self.core.generation:
                raise Rejected("version_conflict")
            if BINDING in os.environ and not current["credential_available"]:
                raise Rejected("credential_missing")
            raw, route = document(fields["draft"], True, route.grant)
        return disk, raw, route, result

    def publish(self, expected, raw):
        fd, name = tempfile.mkstemp(prefix=".service-", dir=self.directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if read_route(self.directory) != expected:
                raise Rejected("version_conflict")
            os.replace(name, self.directory / "live-route.json")
            directory = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(name).unlink(missing_ok=True)

    async def replace(self, key, result, expected, raw):
        try:
            if self.core.runtime:
                await asyncio.gather(self.core.runtime, return_exceptions=True)
            self.publish(expected, raw)
            disk = read_route(self.directory)
            if disk.revision != result["target_revision"]:
                raise Rejected("version_conflict")
            self.core.live = self.core.config.live = disk
            self.core.recipient = ProviderRecipient.from_live(disk)
            self.core.connection = disk.state
            self.core.context = self.core.context_operation = None
            self.core.deltas.clear()
            self.core.start_runtime()
            await self.wait_ready(key, result)
        except (OSError, Rejected, sqlite3.Error) as exc:
            if not self.deferred_receipt:
                self.core.runtime_state = "apply_failed"
                self.complete(key, result, "failed", str(exc) if isinstance(exc, Rejected) else "persistence_failed")
        finally:
            self.switching = False

    async def wait_ready(self, key, result):
        try:
            await asyncio.wait_for(self.core.runtime_started.wait(), 24)
        except TimeoutError:
            self.core.runtime.cancel()
            await asyncio.gather(self.core.runtime, return_exceptions=True)
            self.core.runtime_state = "timeout"
        status = self.core.runtime_state
        if read_route(self.directory).revision != result["target_revision"]:
            status = "configuration_changed"
        ok = status == ("disabled" if result["method"] == "service_disable" else "ready")
        self.complete(key, result, "applied" if ok else "failed", None if ok else status)

    def boot(self):
        row = self.latest(mutation=True) if self.core.live else None
        result = json.loads(row["result"]) if row else {}
        pending = result.get("state") == "applying"
        if pending:
            self.core.stop_live("service_interrupted", revoked=True)
            for row_turn in self.db.execute("SELECT operation FROM turns WHERE state IN ('dispatching','running','cancelling')").fetchall():
                self.core.store.settle(row_turn["operation"], "cancelled", [], source="core", cause="service_interrupted")
        changed_while_disconnected = (self.core.live and BINDING in os.environ and
            os.environ.get(REVIEWED_REVISION) != self.revision(self.core.live) and
            not (os.environ.get(SELECTION) and result.get("credential_selection") == os.environ[SELECTION]))
        if changed_while_disconnected or (row and result["target_revision"] != self.core.live.revision):
            self.core.stop_live("configuration_changed", revoked=True)
            self.core.store.interrupted()
            self.core.runtime_state = "configuration_changed"
            if pending:
                self.finish(row["request_key"], result, "failed", "configuration_changed")
            return
        if result.get("state") == "failed":
            self.core.runtime_state = result["reason"]
            self.core.stop_live("apply_failed", revoked=True)
            self.core.store.interrupted()
            return
        self.core.start_runtime()
        if pending:
            self.switching = True
            async def recover():
                try:
                    await self.wait_ready(row["request_key"], result)
                finally:
                    self.switching = False
            self.transition = asyncio.create_task(recover())

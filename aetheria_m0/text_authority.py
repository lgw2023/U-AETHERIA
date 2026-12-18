"""Core's single-writer boundary for ordinary text send permits."""
import asyncio
from hashlib import sha256
import json
import os
import re
import sqlite3
import stat
from time import monotonic_ns, time_ns

from .adapters import terminate
from .credential_binding import BINDING, GENERATION, messages_url, target
from .history import encode, turn_snapshot_live
from .wire import ProtocolError

IDS = ("sessionId", "messageId", "turn", "attemptId")
HANDOFF_KEY = "text_worker_handoff_v1"
SOURCE = "b-deepseek-adapter-0.2.2-rc.5"
LEASE_MS = 350


class IdleTextClock:
    """Sample a stable idle offset while no ordinary turn can hold a permit."""

    def __init__(self, offset):
        self.offset = offset
        self.sample = None

    def observe(self, monotonic, wall):
        proposed = wall - monotonic
        previous = self.sample
        if previous is None or abs(proposed - previous[1]) > 1_000_000:
            self.sample = (monotonic, proposed)
        elif monotonic - previous[0] >= 500_000_000:
            self.offset = proposed
            self.sample = (monotonic, proposed)

    def dispatch(self):
        self.sample = None


def digest(data):
    return sha256(data).hexdigest()


def database_identity(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ProtocolError("external_database_drift")
    return [info.st_dev, info.st_ino]


def data_version(store):
    return store.db.execute("PRAGMA data_version").fetchone()[0]


def private_bytes(path, limit):
    """Open the current user's private regular file without following links."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > limit):
            raise ValueError("untrusted_file")
        data = stream.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError("file_length_changed")
        return data


def credential_account(core, route):
    from .service_settings import encode as encode_settings
    return digest(encode_settings(target(core.settings.scope, route)))


def credential_stamp(core, account):
    path = core.config.state / f"credential-local-{account}.json"
    try:
        return json.loads(private_bytes(path, 4096))["id"]
    except FileNotFoundError:
        return None


def credential_identity(core):
    if not core.live or not core.live.enabled or BINDING not in os.environ:
        return None, None, None
    route = core.live.public
    if json.loads(os.environ[BINDING]) != target(core.settings.scope, route):
        raise ProtocolError("credential_target_mismatch")
    generation = os.getenv(GENERATION)
    if not generation:
        raise ProtocolError("credential_generation_missing")
    account = credential_account(core, route)
    return account, credential_stamp(core, account), generation


def valid_database(core):
    if core.text_database is None:
        return True
    try:
        return (database_identity(core.config.state / "core.sqlite") == core.text_database
                and data_version(core.store) == core.text_data_version)
    except (OSError, ProtocolError):
        return False


def earliest_expiry(store, scope, metadata, deadline):
    pending = [metadata]
    seen = set()
    while pending:
        manifest = pending.pop().get("cognitive_manifest")
        if not manifest:
            continue
        limits = [deadline, manifest.get("expires_at")]
        # An anchor used only to resolve a reference is not part of the
        # outbound text. It can still impose an earlier deadline.
        for memory in manifest["included_refs"].get("memory", ()):
            for origin in memory.get("progress_sources", ()):
                row = store.db.execute("""
                    SELECT valid_until FROM memory_versions
                    WHERE (owner_id,character_id,memory_id,version)=(?,?,?,?) AND status='active'
                """, (*scope[:2], origin["memory_id"], origin["version"])).fetchone()
                if row is None:
                    raise ProtocolError("handoff_denied")
                limits.append(row[0])
        deadline = min((limit for limit in limits if limit is not None), default=None)
        for ref in manifest["included_refs"].get("conversation", ()):
            if not ref["assistant_included"] or ref["turn_id"] in seen:
                continue
            seen.add(ref["turn_id"])
            parent = store.db.execute("""
                SELECT operation FROM conversation_turns
                WHERE (owner_id,character_id,conversation_id,id)=(?,?,?,?)
            """, (*scope, ref["turn_id"])).fetchone()
            if parent and (original := store.context_for_turn(parent[0])):
                pending.append(original[1])
    return deadline


def check_clock(core, offset, expiry):
    # Keep the Core epoch for every timed source, including inherited ones.
    # No sample or correction may be taken during a turn.
    if abs(offset - core.text_clock_anchor(expiry)) > 50_000_000:
        raise ProtocolError("clock_discontinuity")


def permit(core, frame, row):
    op = row["id"]
    if (not valid_database(core) or core.retiring or core.retire_session or core.active != op
            or core.interrupt_target == op or row["turn_state"] != "running"
            or not row["attempt"] or any(frame.get(k) != v for k, v in core.target(row).items())):
        raise ProtocolError("handoff_denied")
    core.live.check(core.config.state)
    url = messages_url(core.live.public["endpoint"])
    request = frame["request"]
    if (frame.get("url") != url or not re.fullmatch(r"[0-9a-f]{32}", frame["nonce"])
            or not re.fullmatch(r"[0-9a-f]{64}", request["sha256"])
            or type(request["bytes"]) is not int or not 0 < request["bytes"] <= 64 * 1024):
        raise ProtocolError("invalid_handoff")
    binding = core.store.context_for_turn(op)
    if binding is None or binding[0].owner_id != core.store.identity.owner_id:
        raise ProtocolError("handoff_denied")
    scope, metadata = binding
    route = core.store.live_route(op)
    if (HANDOFF_KEY in metadata or metadata.get("execution_source") != SOURCE
            or route != core.live.snapshot() or not turn_snapshot_live(
                core.store, scope, metadata, dispatch=True, recipient=core.effective_recipient)):
        raise ProtocolError("handoff_denied")
    account, stamp, generation = credential_identity(core)
    if (account, stamp, generation) != core.text_credential:
        raise ProtocolError("credential_generation_changed")
    expiry = earliest_expiry(core.store, scope, metadata, None)
    now_ns, wall_ns = monotonic_ns(), time_ns()
    check_clock(core, wall_ns - now_ns, expiry)
    now_ms = wall_ns // 1_000_000
    ttl = min(LEASE_MS, int((core.deadline - now_ns / 1e9) * 1000))
    end = min(expiry, now_ms + ttl) if expiry is not None else now_ms + ttl
    if end <= now_ms:
        raise ProtocolError("handoff_expired")
    grant = dict(operation=op, scope=scope._asdict(), epoch=core.generation,
                 database=core.text_database, route_revision=core.live.revision,
                 settings_generation=core.settings.revision(core.live), grant=core.live.grant,
                 budget=route["max_calls"], url=url, credential_generation=generation,
                 credential_account=account, credential_stamp=stamp, manifest=digest(encode(metadata)),
                 request=request, nonce=frame["nonce"], expires_ms=end, **{key: frame[key] for key in IDS})
    if core.store.db.execute("UPDATE context_builds SET metadata=? WHERE session=?",
                             (json.dumps({**metadata, HANDOFF_KEY: grant}, sort_keys=True), row["session"])).rowcount != 1:
        raise ProtocolError("handoff_missing_context")
    return dict(authority=grant, issue_ns=str(now_ns), issue_ms=now_ms, ttl_ms=end - now_ms)


async def handoff(core, worker, frame):
    async with core.text_order:
        try:
            core.check_text_database()
            with core.store.db:
                core.store.db.execute("BEGIN IMMEDIATE")
                row = core.store.by_message(frame["sessionId"], frame["messageId"])
                if row is None:
                    raise ProtocolError("handoff_denied")
                data = permit(core, frame, row)
            # SQLite is free before waiting for the independent bridge reader.
            remaining = data["ttl_ms"] / 1000 - (monotonic_ns() - int(data["issue_ns"])) / 1e9
            if remaining <= 0:
                raise ProtocolError("handoff_expired")
            reply = await worker.process.bridge.call("handoff", data, timeout=remaining)
            if reply != {"accepted": True, "nonce": frame["nonce"]}:
                raise ProtocolError("handoff_rejected")
        except (EOFError, OSError, TimeoutError, ProtocolError, KeyError, ValueError, TypeError,
                sqlite3.Error, asyncio.CancelledError) as error:
            # Until the holder is reaped, a missing ACK is compatible with a
            # capability still in flight. Keep the management arbiter closed.
            await terminate(worker.process.proc)
            core.retire_session = True
            if isinstance(error, (asyncio.CancelledError, TimeoutError)):
                raise
            raise ProtocolError("text_handoff_failed") from error


def previous_delivery(store, scope, metadata, archive):
    """Derive a receipt only for the last already-admitted assistant entry.

    No search by wording, no witness reads and no state outside the message
    transaction. The normal dispatch and in-flight guards own the manifest.
    """
    from .history import last_user_seq
    turns = archive.get("turns", ())
    refs = metadata.get("cognitive_manifest", {}).get("included_refs", {}).get("conversation", ())
    if not turns or len(refs) != len(turns):
        return None
    ref = refs[-1]
    entries = turns[-1]["entries"]
    if (ref.get("slot") != len(turns) - 1 or not ref.get("assistant_included")
            or [e["role"] for e in entries] != ["user", "assistant"]
            or not entries[-1]["text"] or ref["history_seq"] != last_user_seq(store, scope)):
        return None
    row = store.db.execute("""
        SELECT h.operation,h.native_id,h.native_seq,e.source_event_id
        FROM experience_sources e JOIN conversation_history h ON h.seq=e.history_seq
        JOIN turns t ON t.operation=h.operation
        WHERE (e.owner_id,e.character_id,e.conversation_id)=(?,?,?) AND e.turn_id=?
          AND h.source='core' AND h.kind='assistant' AND t.state='completed'
          AND h.content=? AND h.native_session=t.session
    """, (*scope, ref["turn_id"], entries[-1]["text"])).fetchone()
    if not row or row["source_event_id"] not in ref["experience_refs"]:
        return None
    snapshot = store.context_for_turn(row["operation"])
    if not snapshot or snapshot[0] != scope or HANDOFF_KEY not in snapshot[1]:
        return None
    # Only the verified text worker emits native message event 3. Local
    # renderings have no event sequence. Only verified speech fields
    # qualify for a separate intact or shortened receipt.
    if row["native_seq"] == 3 and re.fullmatch("[a-f0-9]{32}", row["native_id"] or ""):
        return "original"
    if row["native_seq"] is None and re.fullmatch("review-intact-[a-f0-9]{32}", row["native_id"] or ""):
        return "original"
    if row["native_seq"] is None and re.fullmatch("review-short-[a-f0-9]{32}", row["native_id"] or ""):
        return "shortened"
    return None

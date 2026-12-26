"""IOS-14 incremental sync cursor & D31 anti-rollback progress bridge.

Distills D25 (5-tuple HMAC opaque cursor + three-axis seq/event/version
separation), D26 (single SQLite read-transaction snapshot isolation on
core.sqlite?mode=ro), D27 (digest-pinned baseline snapshot), and D31 (content-
free monotonic receiver progress reconciliation & rollback breaker) without
modifying core.sqlite or aetheria_m0/.
"""

from __future__ import annotations

from contextlib import closing
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from typing import Any

PREFIX = "/ios14/"
SNAPSHOT = PREFIX + "sync-snapshot"
PAGE = PREFIX + "sync-page"
ACK = PREFIX + "sync-ack"

EXTRA_FIELDS: dict[str, set[str]] = {
    SNAPSHOT: {"pairing_id", "local_progress", "allow_resync"},
    PAGE: {"pairing_id", "cursor", "limit", "local_progress"},
    ACK: {"pairing_id", "confirmed_seq", "state_digest"},
}
ROUTES = set(EXTRA_FIELDS)

STREAM_SCOPE = "character_sync_v1"
MAX_PAGE_SIZE = 32
CURSOR_FIELDS = frozenset(
    {
        "version",
        "owner_id",
        "character_id",
        "pairing_id",
        "stream_scope",
        "core_generation",
        "permission_version",
        "seq",
        "deletion_watermark",
        "signature",
    }
)
PROGRESS_FIELDS = frozenset({"confirmed_seq", "state_digest"})
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _is_int(value: Any, minimum: int = 0) -> bool:
    return type(value) is int and minimum <= value < 2**63


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and _ID_RE.fullmatch(value) is not None


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and _HEX64_RE.fullmatch(value) is not None


def _sha256_utf8(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("ascii")


def payload_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def compute_projection_digest(
    *,
    conversations: list[dict[str, Any]],
    history: list[dict[str, Any]],
    memories: list[dict[str, Any]],
    tombstones: list[dict[str, Any]],
) -> str:
    """Bit-exact cross-language (Python/Swift) projection digest."""
    tombstoned_ids = {row["memory_id"] for row in tombstones}
    lines: list[str] = []

    for conv in sorted(conversations, key=lambda r: r["conversation_id"]):
        lines.append(f"C:{conv['conversation_id']}:{conv['version']}:{conv['state']}")

    for item in sorted(history, key=lambda r: r["seq"]):
        st = item["state"] if item["state"] is not None else "-"
        chash = _sha256_utf8(item["content"]) if item["content"] is not None else "-"
        lines.append(
            f"H:{item['seq']}:{item['conversation_id']}:{item['operation']}:"
            f"{item['turn_id']}:{item['kind']}:{st}:{chash}"
        )

    for mem in sorted(memories, key=lambda r: r["memory_id"]):
        if mem["memory_id"] in tombstoned_ids:
            continue
        lines.append(
            f"M:{mem['memory_id']}:{mem['version']}:{mem['memory_type']}:"
            f"{mem['permission_version']}:{_sha256_utf8(mem['topic'])}:{_sha256_utf8(mem['content'])}"
        )

    for tomb in sorted(tombstones, key=lambda r: r["memory_id"]):
        lines.append(f"T:{tomb['memory_id']}:{tomb['tombstone_seq']}")

    joined = "\n".join(lines).encode("ascii")
    return hashlib.sha256(joined).hexdigest()


class IncrementalSyncCenter:
    """Owned incremental sync & anti-rollback sidecar engine for CoreBridge."""

    def __init__(self, bridge: Any, error_cls: Any) -> None:
        self.bridge = bridge
        self.error = error_cls
        self._hmac_key = secrets.token_bytes(32)
        self._compaction_watermark: dict[tuple[str, str, str], int] = {}
        self.reads: list[dict[str, Any]] = []
        self.acks: list[dict[str, Any]] = []

    def _sidecar_path(self) -> Path:
        if self.bridge._state is None:
            raise self.error("bridge_unavailable", 503)
        return Path(self.bridge._state) / "sync_progress.sqlite"

    def _open_sidecar(self) -> sqlite3.Connection:
        path = self._sidecar_path()
        existed = path.exists()
        conn = sqlite3.connect(str(path), timeout=1.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        if not existed:
            os.chmod(path, 0o600)
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA synchronous = FULL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_events (
                owner_id TEXT NOT NULL,
                character_id TEXT NOT NULL,
                core_generation TEXT NOT NULL,
                sequence_no INTEGER NOT NULL,
                event_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                entity_kind TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                entity_version INTEGER NOT NULL,
                payload_json TEXT NOT NULL,
                payload_hash TEXT NOT NULL,
                state_digest_after TEXT NOT NULL,
                PRIMARY KEY (owner_id, character_id, core_generation, sequence_no),
                UNIQUE (owner_id, character_id, core_generation, event_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_entity_heads (
                owner_id TEXT NOT NULL,
                character_id TEXT NOT NULL,
                core_generation TEXT NOT NULL,
                entity_kind TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                entity_version INTEGER NOT NULL,
                deleted INTEGER NOT NULL,
                payload_hash TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                PRIMARY KEY (owner_id, character_id, core_generation, entity_kind, entity_id)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS receiver_progress_acks (
                owner_id TEXT NOT NULL,
                character_id TEXT NOT NULL,
                pairing_id TEXT NOT NULL,
                core_generation TEXT NOT NULL,
                confirmed_seq INTEGER NOT NULL,
                state_digest TEXT NOT NULL,
                updated_at_ms INTEGER NOT NULL,
                PRIMARY KEY (owner_id, character_id, pairing_id)
            )
            """
        )
        return conn

    def set_compaction_watermark(self, owner_id: str, character_id: str, generation: str, watermark: int) -> None:
        """Test/maintenance hook advancing deletion_watermark to force resync_required on stale cursors."""
        if not _is_int(watermark, 0):
            raise ValueError("watermark must be non-negative int")
        self._compaction_watermark[(owner_id, character_id, generation)] = watermark

    def _sign_cursor(self, payload_without_sig: dict[str, Any]) -> dict[str, Any]:
        mac = hmac.new(self._hmac_key, canonical_json_bytes(payload_without_sig), hashlib.sha256).hexdigest()
        return {**payload_without_sig, "signature": mac}

    def _verify_cursor(self, cursor: Any, *, scope: dict[str, str], pairing_id: str) -> dict[str, Any]:
        if not isinstance(cursor, dict) or set(cursor) != CURSOR_FIELDS:
            raise self.error("invalid_cursor", 409)
        if (
            not _is_int(cursor["version"], 1)
            or cursor["version"] != 1
            or cursor["owner_id"] != scope["owner_id"]
            or cursor["character_id"] != scope["character_id"]
            or cursor["pairing_id"] != pairing_id
            or cursor["stream_scope"] != STREAM_SCOPE
            or not isinstance(cursor["core_generation"], str)
            or not _ID_RE.fullmatch(cursor["core_generation"])
            or not _is_int(cursor["permission_version"], 1)
            or not _is_int(cursor["seq"], 0)
            or not _is_int(cursor["deletion_watermark"], 0)
            or not _is_hex64(cursor["signature"])
        ):
            raise self.error("invalid_cursor", 409)
        unsigned = {k: v for k, v in cursor.items() if k != "signature"}
        expected_mac = hmac.new(self._hmac_key, canonical_json_bytes(unsigned), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(cursor["signature"], expected_mac):
            raise self.error("invalid_cursor", 409)
        return cursor

    def check(self, path: str, value: dict[str, Any]) -> None:
        if not _is_id(value.get("pairing_id")):
            raise self.error("invalid_request", 400)
        if path == SNAPSHOT:
            if type(value.get("allow_resync")) is not bool:
                raise self.error("invalid_request", 400)
            lp = value.get("local_progress")
            if lp is not None:
                if (
                    not isinstance(lp, dict)
                    or set(lp) != PROGRESS_FIELDS
                    or not _is_int(lp.get("confirmed_seq"), 0)
                    or not _is_hex64(lp.get("state_digest"))
                ):
                    raise self.error("invalid_request", 400)
        elif path == PAGE:
            if not _is_int(value.get("limit"), 1) or value["limit"] > MAX_PAGE_SIZE:
                raise self.error("invalid_request", 400)
            lp = value.get("local_progress")
            if (
                not isinstance(lp, dict)
                or set(lp) != PROGRESS_FIELDS
                or not _is_int(lp.get("confirmed_seq"), 0)
                or not _is_hex64(lp.get("state_digest"))
            ):
                raise self.error("invalid_request", 400)
            if not isinstance(value.get("cursor"), dict):
                raise self.error("invalid_cursor", 409)
        elif path == ACK:
            if not _is_int(value.get("confirmed_seq"), 0) or not _is_hex64(value.get("state_digest")):
                raise self.error("invalid_request", 400)

    def _read_authoritative_view(self, owner_id: str, character_id: str) -> dict[str, Any]:
        """D26: Capture all synced entities inside one SQLite read transaction on core.sqlite?mode=ro."""
        if self.bridge._state is None:
            raise self.error("core_unavailable", 503)
        core_db = Path(self.bridge._state) / "core.sqlite"
        if not core_db.is_file():
            raise self.error("core_unavailable", 503)
        with closing(sqlite3.connect(core_db.as_uri() + "?mode=ro", uri=True, timeout=1.0)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            char_row = db.execute(
                "SELECT state, permission_version FROM characters WHERE owner_id = ? AND id = ?",
                (owner_id, character_id),
            ).fetchone()
            if char_row is None:
                raise self.error("not_found", 404)
            permission_version = int(char_row["permission_version"])

            conversations = [
                {
                    "conversation_id": str(r["id"]),
                    "state": str(r["state"]),
                    "version": int(r["version"]),
                    "created_at": int(r["created_at"]),
                }
                for r in db.execute(
                    """
                    SELECT id, state, version, created_at
                      FROM conversations
                     WHERE owner_id = ? AND character_id = ?
                     ORDER BY id ASC
                    """,
                    (owner_id, character_id),
                )
            ]

            history = [
                {
                    "seq": int(r["seq"]),
                    "conversation_id": str(r["conversation_id"]),
                    "operation": str(r["operation"]),
                    "turn_id": str(r["turn_id"]),
                    "kind": str(r["kind"]),
                    "state": str(r["state"]) if r["state"] is not None else None,
                    "content": str(r["content"]) if r["content"] is not None else None,
                }
                for r in db.execute(
                    """
                    SELECT h.seq, q.conversation_id, h.operation, q.id AS turn_id,
                           h.kind, h.state, h.content
                      FROM conversation_history h
                      JOIN conversation_turns q ON q.operation = h.operation
                     WHERE q.owner_id = ? AND q.character_id = ? AND q.withdrawn_at IS NULL
                     ORDER BY h.seq ASC
                    """,
                    (owner_id, character_id),
                )
            ]

            tombstones = [
                {
                    "memory_id": str(r["memory_id"]),
                    "tombstone_seq": int(r["seq"]),
                    "created_at": int(r["created_at"]),
                }
                for r in db.execute(
                    """
                    SELECT memory_id, seq, created_at
                      FROM memory_tombstones
                     WHERE owner_id = ? AND character_id = ?
                     ORDER BY seq ASC, memory_id ASC
                    """,
                    (owner_id, character_id),
                )
            ]
            tombstoned_ids = {t["memory_id"] for t in tombstones}

            memories = [
                {
                    "memory_id": str(r["memory_id"]),
                    "version": int(r["version"]),
                    "memory_type": str(r["memory_type"]),
                    "topic": str(r["topic"]),
                    "content": str(r["content"]),
                    "permission_version": int(r["permission_version"]),
                }
                for r in db.execute(
                    """
                    SELECT v.memory_id, v.version, i.memory_type, i.topic,
                           v.content, v.permission_version
                      FROM memory_versions v
                      JOIN memory_items i
                        ON i.owner_id = v.owner_id
                       AND i.character_id = v.character_id
                       AND i.id = v.memory_id
                     WHERE v.owner_id = ? AND v.character_id = ? AND v.status = 'active'
                     ORDER BY v.memory_id ASC
                    """,
                    (owner_id, character_id),
                )
                if str(r["memory_id"]) not in tombstoned_ids
            ]

            return {
                "permission_version": permission_version,
                "conversations": conversations,
                "history": history,
                "memories": memories,
                "tombstones": tombstones,
            }

    def _reconcile_stream(self, owner_id: str, character_id: str, generation: str) -> dict[str, Any]:
        """Materialize newly committed state changes into contiguous per-generation sync_events."""
        view = self._read_authoritative_view(owner_id, character_id)
        with closing(self._open_sidecar()) as sidecar:
            sidecar.execute("BEGIN IMMEDIATE")
            existing_heads = {
                (str(r["entity_kind"]), str(r["entity_id"])): (
                    int(r["entity_version"]),
                    int(r["deleted"]),
                    str(r["payload_hash"]),
                    json.loads(str(r["payload_json"])),
                )
                for r in sidecar.execute(
                    """
                    SELECT entity_kind, entity_id, entity_version, deleted, payload_hash, payload_json
                      FROM sync_entity_heads
                     WHERE owner_id = ? AND character_id = ? AND core_generation = ?
                    """,
                    (owner_id, character_id, generation),
                )
            }
            max_row = sidecar.execute(
                """
                SELECT coalesce(max(sequence_no), 0) AS max_seq
                  FROM sync_events
                 WHERE owner_id = ? AND character_id = ? AND core_generation = ?
                """,
                (owner_id, character_id, generation),
            ).fetchone()
            seq = int(max_row["max_seq"])

            # Reconstruct live working projection from existing_heads so intermediate
            # per-event state_digest_after values match sequential client page replay 1-for-1!
            proj_convs: dict[str, dict[str, Any]] = {}
            proj_hist: dict[int, dict[str, Any]] = {}
            proj_mems: dict[str, dict[str, Any]] = {}
            proj_tombs: dict[str, dict[str, Any]] = {}
            for (ekind, eid), (_ever, edel, _ehash, epayload) in existing_heads.items():
                if ekind == "conversation":
                    proj_convs[eid] = epayload
                elif ekind == "history":
                    proj_hist[int(eid)] = epayload
                elif ekind == "memory":
                    if edel:
                        proj_tombs[eid] = epayload
                    else:
                        proj_mems[eid] = epayload

            pending_transitions: list[tuple[str, str, str, int, int, dict[str, Any]]] = []

            for conv in view["conversations"]:
                cid = conv["conversation_id"]
                ph = payload_sha256(conv)
                prev = existing_heads.get(("conversation", cid))
                if prev is None or prev[0] < conv["version"] or prev[2] != ph:
                    ver = conv["version"] if prev is None or conv["version"] > prev[0] else prev[0] + 1
                    normalized = {**conv, "version": ver}
                    pending_transitions.append(("conversation.upsert", "conversation", cid, ver, 0, normalized))

            for item in view["history"]:
                hid = str(item["seq"])
                ph = payload_sha256(item)
                if ("history", hid) not in existing_heads:
                    pending_transitions.append(("history.append", "history", hid, 1, 0, item))

            for tomb in view["tombstones"]:
                mid = tomb["memory_id"]
                prev = existing_heads.get(("memory", mid))
                if prev is None or prev[1] == 0:
                    pending_transitions.append(
                        ("memory.deleted", "memory", mid, tomb["tombstone_seq"], 1, tomb)
                    )

            tomb_set = {t["memory_id"] for t in view["tombstones"]}
            for mem in view["memories"]:
                mid = mem["memory_id"]
                if mid in tomb_set:
                    continue
                ph = payload_sha256(mem)
                prev = existing_heads.get(("memory", mid))
                if prev is None or (prev[1] == 0 and (prev[0] < mem["version"] or prev[2] != ph)):
                    pending_transitions.append(("memory.upsert", "memory", mid, mem["version"], 0, mem))

            for ev_type, ekind, eid, ever, edel, payload in pending_transitions:
                seq += 1
                ph = payload_sha256(payload)
                pjson = canonical_json_bytes(payload).decode("ascii")
                ev_seed = f"{generation}:{seq}:{ev_type}:{ekind}:{eid}:{ever}:{ph}"
                ev_id = "ev_" + hashlib.sha256(ev_seed.encode("ascii")).hexdigest()[:29]

                if ekind == "conversation":
                    proj_convs[eid] = payload
                elif ekind == "history":
                    proj_hist[int(eid)] = payload
                elif ekind == "memory":
                    if edel:
                        proj_mems.pop(eid, None)
                        proj_tombs[eid] = payload
                    else:
                        if eid not in proj_tombs:
                            proj_mems[eid] = payload

                step_digest = compute_projection_digest(
                    conversations=list(proj_convs.values()),
                    history=list(proj_hist.values()),
                    memories=list(proj_mems.values()),
                    tombstones=list(proj_tombs.values()),
                )

                sidecar.execute(
                    """
                    INSERT INTO sync_events (
                        owner_id, character_id, core_generation, sequence_no,
                        event_id, event_type, entity_kind, entity_id, entity_version,
                        payload_json, payload_hash, state_digest_after
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        owner_id,
                        character_id,
                        generation,
                        seq,
                        ev_id,
                        ev_type,
                        ekind,
                        eid,
                        ever,
                        pjson,
                        ph,
                        step_digest,
                    ),
                )
                sidecar.execute(
                    """
                    INSERT INTO sync_entity_heads (
                        owner_id, character_id, core_generation, entity_kind,
                        entity_id, entity_version, deleted, payload_hash, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (owner_id, character_id, core_generation, entity_kind, entity_id)
                    DO UPDATE SET entity_version = excluded.entity_version,
                                  deleted = excluded.deleted,
                                  payload_hash = excluded.payload_hash,
                                  payload_json = excluded.payload_json
                    """,
                    (owner_id, character_id, generation, ekind, eid, ever, edel, ph, pjson),
                )

            sidecar.execute("COMMIT")

            final_convs = sorted(proj_convs.values(), key=lambda r: r["conversation_id"])
            final_hist = sorted(proj_hist.values(), key=lambda r: r["seq"])
            final_tombs = sorted(proj_tombs.values(), key=lambda r: r["memory_id"])
            final_mems = sorted(
                [m for mid, m in proj_mems.items() if mid not in proj_tombs],
                key=lambda r: r["memory_id"],
            )
            final_digest = compute_projection_digest(
                conversations=final_convs,
                history=final_hist,
                memories=final_mems,
                tombstones=final_tombs,
            )
            watermark = min(seq, self._compaction_watermark.get((owner_id, character_id, generation), 0))
            return {
                "permission_version": view["permission_version"],
                "captured_seq": seq,
                "deletion_watermark": watermark,
                "conversations": final_convs,
                "history": final_hist,
                "memories": final_mems,
                "tombstones": final_tombs,
                "state_digest": final_digest,
            }

    def _get_ack(self, sidecar: sqlite3.Connection, owner_id: str, character_id: str, pairing_id: str) -> sqlite3.Row | None:
        return sidecar.execute(
            """
            SELECT core_generation, confirmed_seq, state_digest
              FROM receiver_progress_acks
             WHERE owner_id = ? AND character_id = ? AND pairing_id = ?
            """,
            (owner_id, character_id, pairing_id),
        ).fetchone()

    def _expected_digest_at_seq(
        self,
        sidecar: sqlite3.Connection,
        *,
        owner_id: str,
        character_id: str,
        generation: str,
        seq: int,
    ) -> str | None:
        if seq == 0:
            return compute_projection_digest(conversations=[], history=[], memories=[], tombstones=[])
        row = sidecar.execute(
            """
            SELECT state_digest_after
              FROM sync_events
             WHERE owner_id = ? AND character_id = ? AND core_generation = ? AND sequence_no = ?
            """,
            (owner_id, character_id, generation, seq),
        ).fetchone()
        return str(row["state_digest_after"]) if row is not None else None

    def dispatch(self, path: str, value: dict[str, Any], scope: dict[str, str], generation: str) -> dict[str, Any]:
        owner_id = scope["owner_id"]
        character_id = scope["character_id"]
        pairing_id = value["pairing_id"]
        state = self._reconcile_stream(owner_id, character_id, generation)

        if path == SNAPSHOT:
            allow_resync = value["allow_resync"]
            lp = value["local_progress"]
            with closing(self._open_sidecar()) as sidecar:
                ack = self._get_ack(sidecar, owner_id, character_id, pairing_id)
                if ack is not None and not allow_resync:
                    if lp is None:
                        raise self.error("rollback_detected", 409)
                    if ack["core_generation"] == generation:
                        if lp["confirmed_seq"] < int(ack["confirmed_seq"]):
                            raise self.error("rollback_detected", 409)
                        if lp["confirmed_seq"] == int(ack["confirmed_seq"]) and lp["state_digest"] != str(
                            ack["state_digest"]
                        ):
                            raise self.error("rollback_detected", 409)
                if allow_resync and ack is not None:
                    sidecar.execute("BEGIN IMMEDIATE")
                    sidecar.execute(
                        """
                        DELETE FROM receiver_progress_acks
                         WHERE owner_id = ? AND character_id = ? AND pairing_id = ?
                        """,
                        (owner_id, character_id, pairing_id),
                    )
                    sidecar.execute("COMMIT")

            next_cursor = self._sign_cursor(
                {
                    "version": 1,
                    "owner_id": owner_id,
                    "character_id": character_id,
                    "pairing_id": pairing_id,
                    "stream_scope": STREAM_SCOPE,
                    "core_generation": generation,
                    "permission_version": state["permission_version"],
                    "seq": state["captured_seq"],
                    "deletion_watermark": state["deletion_watermark"],
                }
            )
            return {
                "snapshot": {
                    "owner_id": owner_id,
                    "character_id": character_id,
                    "pairing_id": pairing_id,
                    "core_generation": generation,
                    "permission_version": state["permission_version"],
                    "captured_seq": state["captured_seq"],
                    "deletion_watermark": state["deletion_watermark"],
                    "conversations": state["conversations"],
                    "history": state["history"],
                    "memories": state["memories"],
                    "tombstones": state["tombstones"],
                    "next_cursor": next_cursor,
                    "state_digest": state["state_digest"],
                }
            }

        if path == PAGE:
            cursor = self._verify_cursor(value["cursor"], scope=scope, pairing_id=pairing_id)
            lp = value["local_progress"]
            if lp["confirmed_seq"] != cursor["seq"]:
                raise self.error("invalid_request", 400)

            with closing(self._open_sidecar()) as sidecar:
                ack = self._get_ack(sidecar, owner_id, character_id, pairing_id)
                if ack is not None and ack["core_generation"] == cursor["core_generation"]:
                    ack_seq = int(ack["confirmed_seq"])
                    if lp["confirmed_seq"] < ack_seq:
                        raise self.error("rollback_detected", 409)
                    if lp["confirmed_seq"] == ack_seq and lp["state_digest"] != str(ack["state_digest"]):
                        raise self.error("rollback_detected", 409)

                if (
                    cursor["core_generation"] != generation
                    or cursor["permission_version"] != state["permission_version"]
                    or cursor["seq"] < state["deletion_watermark"]
                    or cursor["seq"] > state["captured_seq"]
                ):
                    raise self.error("resync_required", 409)

                expected_local_digest = self._expected_digest_at_seq(
                    sidecar,
                    owner_id=owner_id,
                    character_id=character_id,
                    generation=generation,
                    seq=cursor["seq"],
                )
                if expected_local_digest is not None and lp["state_digest"] != expected_local_digest:
                    raise self.error("rollback_detected", 409)

                limit = value["limit"]
                rows = sidecar.execute(
                    """
                    SELECT sequence_no, event_id, event_type, entity_kind,
                           entity_id, entity_version, payload_json, payload_hash
                      FROM sync_events
                     WHERE owner_id = ? AND character_id = ? AND core_generation = ?
                       AND sequence_no > ?
                     ORDER BY sequence_no ASC
                     LIMIT ?
                    """,
                    (owner_id, character_id, generation, cursor["seq"], limit + 1),
                ).fetchall()

            has_more = len(rows) > limit
            sliced = rows[:limit]
            items = [
                {
                    "sequence_no": int(r["sequence_no"]),
                    "event_id": str(r["event_id"]),
                    "event_type": str(r["event_type"]),
                    "entity_kind": str(r["entity_kind"]),
                    "entity_id": str(r["entity_id"]),
                    "entity_version": int(r["entity_version"]),
                    "payload": json.loads(str(r["payload_json"])),
                    "payload_hash": str(r["payload_hash"]),
                }
                for r in sliced
            ]
            new_seq = items[-1]["sequence_no"] if items else cursor["seq"]
            next_cursor = self._sign_cursor(
                {
                    "version": 1,
                    "owner_id": owner_id,
                    "character_id": character_id,
                    "pairing_id": pairing_id,
                    "stream_scope": STREAM_SCOPE,
                    "core_generation": generation,
                    "permission_version": state["permission_version"],
                    "seq": new_seq,
                    "deletion_watermark": state["deletion_watermark"],
                }
            )
            return {
                "page": {
                    "pairing_id": pairing_id,
                    "permission_version": state["permission_version"],
                    "from_seq": cursor["seq"],
                    "captured_seq": state["captured_seq"],
                    "deletion_watermark": state["deletion_watermark"],
                    "items": items,
                    "has_more": has_more,
                    "next_cursor": next_cursor,
                }
            }

        assert path == ACK
        confirmed_seq = value["confirmed_seq"]
        state_digest = value["state_digest"]
        if confirmed_seq > state["captured_seq"] or confirmed_seq < state["deletion_watermark"]:
            raise self.error("state_conflict", 409)

        with closing(self._open_sidecar()) as sidecar:
            sidecar.execute("BEGIN IMMEDIATE")
            ack = self._get_ack(sidecar, owner_id, character_id, pairing_id)
            if ack is not None and ack["core_generation"] == generation:
                prev_seq = int(ack["confirmed_seq"])
                if confirmed_seq < prev_seq:
                    sidecar.execute("ROLLBACK")
                    raise self.error("rollback_detected", 409)
                if confirmed_seq == prev_seq and state_digest != str(ack["state_digest"]):
                    sidecar.execute("ROLLBACK")
                    raise self.error("state_conflict", 409)

            expected_digest = (
                state["state_digest"]
                if confirmed_seq == state["captured_seq"]
                else self._expected_digest_at_seq(
                    sidecar,
                    owner_id=owner_id,
                    character_id=character_id,
                    generation=generation,
                    seq=confirmed_seq,
                )
            )
            if expected_digest is None or state_digest != expected_digest:
                sidecar.execute("ROLLBACK")
                raise self.error("state_conflict", 409)

            if ack is None or ack["core_generation"] != generation:
                ack_status = "initialized"
            elif confirmed_seq == int(ack["confirmed_seq"]):
                ack_status = "confirmed"
            else:
                ack_status = "advanced"

            now_ms = int(time.time() * 1000)
            sidecar.execute(
                """
                INSERT INTO receiver_progress_acks (
                    owner_id, character_id, pairing_id, core_generation,
                    confirmed_seq, state_digest, updated_at_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (owner_id, character_id, pairing_id)
                DO UPDATE SET core_generation = excluded.core_generation,
                              confirmed_seq = excluded.confirmed_seq,
                              state_digest = excluded.state_digest,
                              updated_at_ms = excluded.updated_at_ms
                """,
                (owner_id, character_id, pairing_id, generation, confirmed_seq, state_digest, now_ms),
            )
            sidecar.execute("COMMIT")

        return {
            "ack": {
                "pairing_id": pairing_id,
                "confirmed_seq": confirmed_seq,
                "state_digest": state_digest,
                "status": ack_status,
            }
        }

    def record(
        self,
        path: str,
        value: dict[str, Any],
        scope: dict[str, str],
        result: dict[str, Any],
        *,
        dropped: bool = False,
    ) -> None:
        if path == ACK:
            if len(self.acks) < 4096:
                self.acks.append(
                    {
                        "route": path,
                        "owner_id": scope["owner_id"],
                        "character_id": scope["character_id"],
                        "pairing_id": value["pairing_id"],
                        "confirmed_seq": value["confirmed_seq"],
                        "state_digest": value["state_digest"],
                        "status": result["ack"]["status"],
                        "response_dropped": dropped,
                    }
                )
        elif len(self.reads) < 4096:
            if path == SNAPSHOT:
                snap = result["snapshot"]
                self.reads.append(
                    {
                        "route": path,
                        "owner_id": scope["owner_id"],
                        "character_id": scope["character_id"],
                        "pairing_id": value["pairing_id"],
                        "captured_seq": snap["captured_seq"],
                        "state_digest": snap["state_digest"],
                    }
                )
            else:
                pg = result["page"]
                self.reads.append(
                    {
                        "route": path,
                        "owner_id": scope["owner_id"],
                        "character_id": scope["character_id"],
                        "pairing_id": value["pairing_id"],
                        "from_seq": pg["from_seq"],
                        "item_count": len(pg["items"]),
                        "has_more": pg["has_more"],
                    }
                )

    def audit_summary(self) -> dict[str, Any]:
        ack_count = 0
        path = Path(self.bridge._state) / "sync_progress.sqlite" if self.bridge._state is not None else None
        if path is not None and path.is_file():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as sidecar:
                ack_count = int(sidecar.execute("SELECT count(*) FROM receiver_progress_acks").fetchone()[0])
        return {
            "sync_read_count": len(self.reads),
            "sync_ack_count": len(self.acks),
            "sync_persisted_pairings": ack_count,
        }

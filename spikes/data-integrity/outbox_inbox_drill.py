#!/usr/bin/env python3
"""D23 合成 Outbox/Inbox 可靠交接与结果未知对账演练。

复用 D22 共用合成小表/工作区/受控连接；发件与收件使用真实独立合成
SQLite 库，不跨库共用事务。接收侧 Inbox 与可观测效果原子去重；投递回执
错误/丢失或无证据时不得误标完成，结果 unknown 只允许查询原 operation 与
可信接收证据对账，禁止自动重放或用新 key 重做同一未知外部副作用。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import idempotent_write_drill as d22  # noqa: E402

REPORT_FORMAT = "u-aetheria.outbox-inbox-report-v1"
REPORT_VERSION = 1
SCENARIO_NAMES = (
    "receiver_dedup_conflict_and_concurrent_delivery",
    "delivery_receipt_loss_unknown_and_reconcile",
    "safe_retry_interrupt_and_unknown_no_replay",
)
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
ENVELOPE_FIELDS = {
    "event_id",
    "operation_id",
    "owner_id",
    "character_id",
    "operation_scope",
    "resource_id",
    "event_type",
    "payload_hash",
    "payload_json",
}
RECEIPT_BODY_FIELDS = {
    "receipt_version",
    "event_id",
    "operation_id",
    "owner_id",
    "character_id",
    "operation_scope",
    "resource_id",
    "event_type",
    "payload_hash",
    "effect_id",
    "status",
}
RECEIPT_FIELDS = RECEIPT_BODY_FIELDS | {"receipt_digest"}
EVENT_TYPES = ("resource.created", "resource.updated")
RECEIVER_OWNER = "owner-alpha"
RECEIVER_CHARACTER = "character-alpha"
RECEIVER_SCOPE = d22.operation_scope_for(RECEIVER_CHARACTER)
RECEIPT_VERSION = 1
TIMEOUT_LIMIT = 2.0
SCENARIO_CHECKS = {
    "receiver_dedup_conflict_and_concurrent_delivery": (
        "direct_apply_creates_inbox_and_effect_atomically",
        "duplicate_delivery_returns_same_effect_without_reapply",
        "same_event_or_operation_conflicting_content_rejected",
        "cross_scope_delivery_rejected_without_effect",
        "concurrent_delivery_applies_effect_once",
        "receiver_mid_transaction_fault_rolls_back_both",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "delivery_receipt_loss_unknown_and_reconcile": (
        "valid_delivery_completes_sender_operation_and_receipt",
        "duplicate_receipt_or_redelivery_no_second_effect",
        "invalid_receipt_not_marked_completed",
        "receipt_lost_unknown_not_completed_and_reconcile_trusted_evidence",
        "reopen_unknown_reconcile_no_replay",
        "no_evidence_unknown_unresolved_and_no_auto_replay",
        "new_key_blocked_while_unknown",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "safe_retry_interrupt_and_unknown_no_replay": (
        "safe_retry_pending_delivery_after_pre_attempt_failure",
        "receiver_interrupt_leaves_sender_unknown_not_completed",
        "unknown_operation_query_requires_auth",
        "deliver_due_skips_unknown_without_receiver_effect",
        "new_key_unknown_rejected_without_effect",
        "source_anchors_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "receiver_dedup_conflict_and_concurrent_delivery": (
        "direct_first_applied",
        "direct_duplicate",
        "event_conflicts",
        "scope_conflicts",
        "concurrent_applied",
        "concurrent_duplicate",
        "receiver_inbox_rows",
        "receiver_effect_rows",
    ),
    "delivery_receipt_loss_unknown_and_reconcile": (
        "valid_deliveries",
        "duplicate_deliveries",
        "invalid_receipts",
        "unknown_receipt_lost",
        "reconciled_completed",
        "unknown_unresolved",
        "receiver_effects",
        "sender_delivered",
        "sender_unknown",
    ),
    "safe_retry_interrupt_and_unknown_no_replay": (
        "safe_retry_pending",
        "safe_retry_delivered",
        "receiver_interrupt_unknown",
        "deliver_due_unknown_skips",
        "operation_query_unknown",
        "new_key_state_conflicts",
        "receiver_effects",
        "unknown_unresolved",
    ),
}
SCENARIO_SUMMARY_TYPES: dict[str, dict[str, type]] = {
    name: {key: int for key in keys} for name, keys in SCENARIO_SUMMARY_KEYS.items()
}
FIXED_LIMITS = [
    "synthetic_local_sender_receiver_stores_only",
    "no_cross_database_shared_transaction_or_production_exactly_once_claim",
    "controlled_fault_injection_not_network_or_real_service",
    "reports_never_include_raw_content_keys_ids_paths_sql_or_errors",
]


class DeliveryError(Exception):
    """D23 公共脱敏错误基类。"""


class DeliveryValidationError(DeliveryError):
    pass


class DeliverySafetyError(DeliveryError):
    pass


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_hex64(value: Any) -> bool:
    return type(value) is str and d22.HEX64_RE.fullmatch(value) is not None


def _error_result(code: str, http_status: int, retryable: bool = False) -> dict[str, Any]:
    return {
        "ok": False,
        "code": code,
        "http_status": http_status,
        "retryable": retryable,
    }


def _invoke_hook(fault_hook: Any | None, stage: str) -> None:
    if fault_hook is None:
        return
    try:
        fault_hook(stage)
    except KeyboardInterrupt:
        raise
    except BaseException:
        raise DeliverySafetyError("synthetic delivery aborted") from None


def _rollback_quietly(conn: sqlite3.Connection) -> None:
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass


def _guard_pair(
    sender_handle: Any,
    sender_conn: Any,
    receiver_handle: Any,
    receiver_conn: Any,
) -> tuple[dict[str, Any], dict[str, Any], sqlite3.Connection, sqlite3.Connection]:
    sender = d22.guard_connection(sender_handle, sender_conn)
    receiver = d22.guard_connection(receiver_handle, receiver_conn)
    if sender["role"] != "sender" or receiver["role"] != "receiver":
        raise DeliveryValidationError("store role mismatch")
    if sender["path"] == receiver["path"] or sender["ws"].root != receiver["ws"].root:
        raise DeliverySafetyError("source/receiver store relation invalid")
    if sender_conn.in_transaction or receiver_conn.in_transaction:
        raise DeliverySafetyError("connection must be idle")
    return sender, receiver, sender_conn, receiver_conn


def _expected_operation_id(
    owner: str, principal: str, scope: str, key_digest: str
) -> str:
    return "op-" + hashlib.sha256(
        f"{owner}|{principal}|{scope}|{key_digest}".encode("utf-8")
    ).hexdigest()[:32]


def _expected_event_id(operation_id: str, payload_hash: str) -> str:
    return "evt-" + hashlib.sha256(
        f"event|{operation_id}|{payload_hash}".encode("utf-8")
    ).hexdigest()[:32]


def _receiver_authority_ok(envelope: dict[str, Any]) -> bool:
    return bool(
        envelope.get("owner_id") == RECEIVER_OWNER
        and envelope.get("character_id") == RECEIVER_CHARACTER
        and envelope.get("operation_scope") == RECEIVER_SCOPE
    )


def _validate_envelope(envelope: Any) -> tuple[str | None, dict[str, Any] | None]:
    try:
        if type(envelope) is not dict or set(envelope) != ENVELOPE_FIELDS:
            return "schema_validation_failed", None
        values = envelope
        if not all(type(values[key]) is str for key in ENVELOPE_FIELDS):
            return "schema_validation_failed", None
        event_id = values["event_id"]
        operation_id = values["operation_id"]
        owner = values["owner_id"]
        character = values["character_id"]
        scope = values["operation_scope"]
        resource_id = values["resource_id"]
        event_type = values["event_type"]
        payload_hash = values["payload_hash"]
        payload_json = values["payload_json"]
        if (
            not d22.EVENT_ID_RE.fullmatch(event_id)
            or not d22.OPERATION_ID_RE.fullmatch(operation_id)
            or not d22.RESOURCE_ID_RE.fullmatch(resource_id)
            or event_type not in EVENT_TYPES
            or not _is_hex64(payload_hash)
        ):
            return "schema_validation_failed", None
        if (
            owner not in d22.OWNER_CHARACTERS
            or character not in d22.OWNER_CHARACTERS[owner]
            or scope != d22.operation_scope_for(character)
        ):
            return "scope_conflict", None
        try:
            parsed = cd.strict_json_loads(payload_json)
        except (ValueError, TypeError, RecursionError, UnicodeError):
            return "schema_validation_failed", None
        if (
            type(parsed) is not dict
            or set(parsed) != {"operation", "payload"}
            or type(parsed["operation"]) is not str
            or parsed["operation"] not in d22.VALID_OPERATIONS
            or type(parsed["payload"]) is not dict
            or parsed["payload"].get("resource_id") != resource_id
        ):
            return "schema_validation_failed", None
        expected_type = (
            "resource.created"
            if parsed["operation"] == "create_resource"
            else "resource.updated"
        )
        if event_type != expected_type:
            return "schema_validation_failed", None
        try:
            _normalized, _canonical_bytes, computed_hash, canonical_json = (
                d22._normalize_payload(parsed["operation"], parsed["payload"])
            )
        except (
            d22._RequestError,
            d22.ContractError,
            UnicodeError,
            RecursionError,
            ValueError,
            TypeError,
        ):
            return "schema_validation_failed", None
        if canonical_json != payload_json or computed_hash != payload_hash:
            return "schema_validation_failed", None
        return None, dict(values)
    except (UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        return "schema_validation_failed", None


def _receipt_body_digest(body: dict[str, Any]) -> str:
    try:
        canonical = json.dumps(
            body, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    except (UnicodeError, RecursionError, ValueError, TypeError):
        raise DeliverySafetyError("receipt encoding failed") from None
    return hashlib.sha256(canonical).hexdigest()


def _receipt_body(receipt: dict[str, Any]) -> dict[str, Any]:
    return {key: receipt[key] for key in RECEIPT_BODY_FIELDS}


def _receipt_canonical_body(receipt: dict[str, Any]) -> str:
    try:
        return json.dumps(
            _receipt_body(receipt),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        raise DeliverySafetyError("receipt encoding failed") from None


def _make_receipt(envelope: dict[str, Any], effect_id: str) -> dict[str, Any]:
    body = {
        "receipt_version": RECEIPT_VERSION,
        "event_id": envelope["event_id"],
        "operation_id": envelope["operation_id"],
        "owner_id": envelope["owner_id"],
        "character_id": envelope["character_id"],
        "operation_scope": envelope["operation_scope"],
        "resource_id": envelope["resource_id"],
        "event_type": envelope["event_type"],
        "payload_hash": envelope["payload_hash"],
        "effect_id": effect_id,
        "status": "applied",
    }
    return {**body, "receipt_digest": _receipt_body_digest(body)}


def _receiver_effect_id(envelope: dict[str, Any]) -> str:
    try:
        return "eff-" + hashlib.sha256(
            f"effect|{envelope['event_id']}|{envelope['operation_id']}|{envelope['payload_hash']}".encode(
                "utf-8"
            )
        ).hexdigest()[:32]
    except (UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        raise DeliverySafetyError("effect identity invalid") from None


def _validate_receipt(receipt: Any, envelope: dict[str, Any]) -> bool:
    try:
        if type(envelope) is not dict or not ENVELOPE_FIELDS.issubset(envelope):
            return False
        if type(receipt) is not dict or set(receipt) != RECEIPT_FIELDS:
            return False
        if (
            type(receipt["receipt_version"]) is not int
            or receipt["receipt_version"] != RECEIPT_VERSION
            or not all(
                type(receipt[key]) is str
                for key in RECEIPT_FIELDS
                if key != "receipt_version"
            )
        ):
            return False
        expected_effect = _receiver_effect_id(envelope)
        if (
            receipt["event_id"] != envelope["event_id"]
            or receipt["operation_id"] != envelope["operation_id"]
            or receipt["owner_id"] != envelope["owner_id"]
            or receipt["character_id"] != envelope["character_id"]
            or receipt["operation_scope"] != envelope["operation_scope"]
            or receipt["resource_id"] != envelope["resource_id"]
            or receipt["event_type"] != envelope["event_type"]
            or receipt["payload_hash"] != envelope["payload_hash"]
            or receipt["status"] != "applied"
            or receipt["effect_id"] != expected_effect
            or not d22.EFFECT_ID_RE.fullmatch(receipt["effect_id"])
            or not _is_hex64(receipt["receipt_digest"])
        ):
            return False
        body = _receipt_body(receipt)
        return receipt["receipt_digest"] == _receipt_body_digest(body)
    except (DeliveryError, UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        return False


def _fetch_receiver_evidence(
    conn: sqlite3.Connection, envelope: dict[str, Any]
) -> str | bool | None:
    """None=无证据；True=证据冲突/不完整；str=一致 evidence effect_id。"""
    try:
        inbox = conn.execute(
            "SELECT event_id,operation_id,owner_id,character_id,operation_scope,"
            "resource_id,event_type,payload_hash,payload_json,effect_id,status "
            "FROM inbox_events WHERE event_id=?",
            (envelope["event_id"],),
        ).fetchone()
        effect = conn.execute(
            "SELECT effect_id,event_id,operation_id,owner_id,character_id,"
            "operation_scope,resource_id,payload_hash,effect_value_json "
            "FROM receiver_effects WHERE event_id=?",
            (envelope["event_id"],),
        ).fetchone()
        op_owner = conn.execute(
            "SELECT event_id FROM inbox_events WHERE operation_id=?",
            (envelope["operation_id"],),
        ).fetchone()
    except (sqlite3.Error, TypeError, ValueError):
        raise DeliverySafetyError("receiver evidence query failed") from None
    if inbox is None and effect is None and op_owner is None:
        return None
    try:
        expected_effect = _receiver_effect_id(envelope)
    except DeliveryError:
        return True
    if (
        inbox is None
        or effect is None
        or type(inbox) is not tuple
        or len(inbox) != 11
        or type(effect) is not tuple
        or len(effect) != 9
        or op_owner is None
        or type(op_owner) is not tuple
        or op_owner[0] != envelope["event_id"]
        or inbox[0] != envelope["event_id"]
        or inbox[1] != envelope["operation_id"]
        or inbox[2] != envelope["owner_id"]
        or inbox[3] != envelope["character_id"]
        or inbox[4] != envelope["operation_scope"]
        or inbox[5] != envelope["resource_id"]
        or inbox[6] != envelope["event_type"]
        or inbox[7] != envelope["payload_hash"]
        or inbox[8] != envelope["payload_json"]
        or inbox[10] != "applied"
        or not d22.EFFECT_ID_RE.fullmatch(inbox[9])
        or effect[0] != inbox[9]
        or effect[1] != envelope["event_id"]
        or effect[2] != envelope["operation_id"]
        or effect[3] != envelope["owner_id"]
        or effect[4] != envelope["character_id"]
        or effect[5] != envelope["operation_scope"]
        or effect[6] != envelope["resource_id"]
        or effect[7] != envelope["payload_hash"]
        or effect[8] != envelope["payload_json"]
        or effect[0] != expected_effect
    ):
        return True
    return effect[0]


def receive_delivery(
    receiver_handle: Any,
    receiver_conn: Any,
    envelope: Any,
    *,
    fault_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    checked = d22.guard_connection(receiver_handle, receiver_conn)
    if checked["role"] != "receiver":
        raise DeliveryValidationError("receiver store required")
    if receiver_conn.in_transaction:
        raise DeliverySafetyError("connection must be idle")
    code, env = _validate_envelope(envelope)
    if code is not None or env is None:
        return _error_result(
            code or "schema_validation_failed",
            409 if code == "scope_conflict" else 400,
            False,
        )
    if not _receiver_authority_ok(env):
        return _error_result("scope_conflict", 409, False)
    try:
        d22._begin_immediate_bounded(receiver_conn)
    except d22._RequestError as exc:
        return _error_result(exc.code, exc.http_status, exc.retryable)
    except d22.ContractError:
        raise DeliverySafetyError("receiver transaction failed") from None
    try:
        evidence = _fetch_receiver_evidence(receiver_conn, env)
        if isinstance(evidence, str):
            receipt = _make_receipt(env, evidence)
            _rollback_quietly(receiver_conn)
            return {
                "ok": True,
                "code": "ok",
                "http_status": 200,
                "retryable": False,
                "applied": False,
                "duplicate": True,
                "receipt": receipt,
            }
        if evidence is True:
            scope_row = receiver_conn.execute(
                "SELECT owner_id,character_id,operation_scope FROM inbox_events "
                "WHERE event_id=? OR operation_id=? LIMIT 1",
                (env["event_id"], env["operation_id"]),
            ).fetchone()
            _rollback_quietly(receiver_conn)
            if (
                scope_row is not None
                and type(scope_row) is tuple
                and len(scope_row) == 3
                and (
                    scope_row[0] != env["owner_id"]
                    or scope_row[1] != env["character_id"]
                    or scope_row[2] != env["operation_scope"]
                )
            ):
                return _error_result("scope_conflict", 409, False)
            return _error_result("event_conflict", 409, False)
        op_row = receiver_conn.execute(
            "SELECT event_id,payload_hash,owner_id,character_id,operation_scope "
            "FROM inbox_events WHERE operation_id=?",
            (env["operation_id"],),
        ).fetchone()
        if op_row is not None:
            _rollback_quietly(receiver_conn)
            if (
                op_row[2] != env["owner_id"]
                or op_row[3] != env["character_id"]
                or op_row[4] != env["operation_scope"]
            ):
                return _error_result("scope_conflict", 409, False)
            return _error_result("event_conflict", 409, False)
        if env["event_id"] != _expected_event_id(
            env["operation_id"], env["payload_hash"]
        ):
            _rollback_quietly(receiver_conn)
            return _error_result("event_conflict", 409, False)
        _invoke_hook(fault_hook, "receiver_after_begin")
        effect_id = _receiver_effect_id(env)
        now = cd.utc_now()
        receiver_conn.execute(
            "INSERT INTO inbox_events(event_id,operation_id,owner_id,character_id,"
            "operation_scope,resource_id,event_type,payload_hash,payload_json,"
            "effect_id,status,received_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                env["event_id"],
                env["operation_id"],
                env["owner_id"],
                env["character_id"],
                env["operation_scope"],
                env["resource_id"],
                env["event_type"],
                env["payload_hash"],
                env["payload_json"],
                effect_id,
                "applied",
                now,
            ),
        )
        _invoke_hook(fault_hook, "receiver_after_inbox")
        receiver_conn.execute(
            "INSERT INTO receiver_effects(effect_id,event_id,operation_id,owner_id,"
            "character_id,operation_scope,resource_id,payload_hash,effect_value_json,"
            "applied_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                effect_id,
                env["event_id"],
                env["operation_id"],
                env["owner_id"],
                env["character_id"],
                env["operation_scope"],
                env["resource_id"],
                env["payload_hash"],
                env["payload_json"],
                now,
            ),
        )
        _invoke_hook(fault_hook, "receiver_after_effect")
        _invoke_hook(fault_hook, "receiver_before_commit")
        receiver_conn.execute("COMMIT")
        receipt = _make_receipt(env, effect_id)
        return {
            "ok": True,
            "code": "ok",
            "http_status": 201,
            "retryable": False,
            "applied": True,
            "duplicate": False,
            "receipt": receipt,
        }
    except KeyboardInterrupt:
        _rollback_quietly(receiver_conn)
        raise
    except DeliveryError:
        _rollback_quietly(receiver_conn)
        raise
    except d22.ContractError:
        _rollback_quietly(receiver_conn)
        raise DeliverySafetyError("receiver transaction failed") from None
    except sqlite3.Error:
        _rollback_quietly(receiver_conn)
        raise DeliverySafetyError("receiver transaction failed") from None
    except (UnicodeError, RecursionError, ValueError, TypeError):
        _rollback_quietly(receiver_conn)
        raise DeliverySafetyError("receiver transaction failed") from None
    except BaseException:
        _rollback_quietly(receiver_conn)
        raise DeliverySafetyError("receiver transaction aborted") from None


def _sender_outbox_row(conn: sqlite3.Connection, event_id: Any) -> dict[str, Any] | None:
    if type(event_id) is not str or not d22.EVENT_ID_RE.fullmatch(event_id):
        raise DeliveryValidationError("event id invalid")
    try:
        row = conn.execute(
            "SELECT event_id,operation_id,owner_id,principal_id,character_id,"
            "operation_scope,resource_id,event_type,payload_hash,payload_json,"
            "status,receipt_json,receipt_digest,created_at,updated_at "
            "FROM outbox_events WHERE event_id=?",
            (event_id,),
        ).fetchone()
    except (sqlite3.Error, TypeError, ValueError, UnicodeError):
        raise DeliverySafetyError("sender outbox query failed") from None
    if row is None:
        return None
    if (
        type(row) is not tuple
        or len(row) != 15
        or not all(type(row[i]) is str for i in range(10))
        or type(row[10]) is not str
        or row[10] not in ("pending", "delivered", "unknown")
        or (row[11] is not None and type(row[11]) is not str)
        or (row[12] is not None and type(row[12]) is not str)
        or not all(type(row[i]) is str for i in (13, 14))
    ):
        raise DeliverySafetyError("sender outbox row invalid")
    return {
        "event_id": row[0],
        "operation_id": row[1],
        "owner_id": row[2],
        "principal_id": row[3],
        "character_id": row[4],
        "operation_scope": row[5],
        "resource_id": row[6],
        "event_type": row[7],
        "payload_hash": row[8],
        "payload_json": row[9],
        "status": row[10],
        "receipt_json": row[11],
        "receipt_digest": row[12],
        "created_at": row[13],
        "updated_at": row[14],
    }


def _envelope_from_row(row: dict[str, Any]) -> dict[str, Any]:
    return {key: row[key] for key in ENVELOPE_FIELDS}


def _stored_receipt_valid(row: dict[str, Any], envelope: dict[str, Any]) -> bool:
    if row.get("receipt_json") is None or row.get("receipt_digest") is None:
        return False
    try:
        body = cd.strict_json_loads(row["receipt_json"])
        if type(body) is not dict:
            return False
        receipt = dict(body)
        receipt["receipt_digest"] = row["receipt_digest"]
        return _validate_receipt(receipt, envelope)
    except (ValueError, TypeError, RecursionError, UnicodeError):
        return False


def _validate_sender_event_locked(
    conn: sqlite3.Connection, event_id: Any
) -> tuple[dict[str, Any], str] | None:
    row = _sender_outbox_row(conn, event_id)
    if row is None:
        return None
    try:
        envelope = _envelope_from_row(row)
        code, env = _validate_envelope(envelope)
        if code is not None or env is None:
            raise DeliverySafetyError("sender envelope invalid")
        if row["event_id"] != _expected_event_id(
            row["operation_id"], row["payload_hash"]
        ):
            raise DeliverySafetyError("sender event identity invalid")
        op_rows = conn.execute(
            "SELECT owner_id,principal_id,character_id,operation_scope,operation_type,"
            "payload_hash,resource_id,status FROM operations WHERE operation_id=?",
            (row["operation_id"],),
        ).fetchall()
        if (
            type(op_rows) is not list
            or len(op_rows) != 1
            or type(op_rows[0]) is not tuple
            or len(op_rows[0]) != 8
        ):
            raise DeliverySafetyError("sender operation invalid")
        op_row = op_rows[0]
        if (
            not all(type(op_row[i]) is str for i in range(8))
            or op_row[0] != row["owner_id"]
            or op_row[1] != row["principal_id"]
            or op_row[2] != row["character_id"]
            or op_row[3] != row["operation_scope"]
            or op_row[4] not in d22.VALID_OPERATIONS
            or op_row[5] != row["payload_hash"]
            or op_row[6] != row["resource_id"]
            or op_row[7] not in ("accepted", "completed", "unknown")
        ):
            raise DeliverySafetyError("sender operation invalid")
        expected_event_type = (
            "resource.created"
            if op_row[4] == "create_resource"
            else "resource.updated"
        )
        if row["event_type"] != expected_event_type:
            raise DeliverySafetyError("sender event type invalid")
        expected_op_status = {
            "pending": "accepted",
            "unknown": "unknown",
            "delivered": "completed",
        }.get(row["status"])
        if expected_op_status is None or op_row[7] != expected_op_status:
            raise DeliverySafetyError("sender status pair invalid")
        ledger_rows = conn.execute(
            "SELECT owner_id,principal_id,operation_scope,key_digest,payload_hash,"
            "operation_id,resource_id FROM idempotency_ledger WHERE operation_id=?",
            (row["operation_id"],),
        ).fetchall()
        if (
            type(ledger_rows) is not list
            or len(ledger_rows) != 1
            or type(ledger_rows[0]) is not tuple
            or len(ledger_rows[0]) != 7
        ):
            raise DeliverySafetyError("sender ledger invalid")
        ledger = ledger_rows[0]
        if (
            not all(type(ledger[i]) is str for i in range(7))
            or ledger[0] != row["owner_id"]
            or ledger[1] != row["principal_id"]
            or ledger[2] != row["operation_scope"]
            or not _is_hex64(ledger[3])
            or ledger[4] != row["payload_hash"]
            or ledger[5] != row["operation_id"]
            or ledger[6] != row["resource_id"]
            or row["operation_id"]
            != _expected_operation_id(ledger[0], ledger[1], ledger[2], ledger[3])
        ):
            raise DeliverySafetyError("sender ledger invalid")
        return row, op_row[7]
    except DeliveryError:
        raise
    except sqlite3.Error:
        raise DeliverySafetyError("sender state query failed") from None
    except (UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        raise DeliverySafetyError("sender state invalid") from None


def _claim_pending_event(
    sender_conn: sqlite3.Connection, event_id: str
) -> tuple[str, Any]:
    if sender_conn.in_transaction:
        raise DeliverySafetyError("connection must be idle")
    try:
        d22._begin_immediate_bounded(sender_conn)
    except d22._RequestError as exc:
        return "busy", exc
    except d22.ContractError:
        raise DeliverySafetyError("sender claim failed") from None
    try:
        loaded = _validate_sender_event_locked(sender_conn, event_id)
        if loaded is None:
            _rollback_quietly(sender_conn)
            return "missing", None
        row, op_status = loaded
        if row["status"] != "pending" or op_status != "accepted":
            _rollback_quietly(sender_conn)
            return "not_claimable", None
        now = cd.utc_now()
        op_type = (
            "create_resource"
            if row["event_type"] == "resource.created"
            else "update_resource"
        )
        cursor = sender_conn.execute(
            "UPDATE outbox_events SET status='unknown',receipt_json=NULL,"
            "receipt_digest=NULL,updated_at=? WHERE event_id=? AND operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND resource_id=? AND event_type=? AND payload_hash=? AND payload_json=? "
            "AND status='pending' AND receipt_json IS NULL AND receipt_digest IS NULL",
            (
                now,
                row["event_id"],
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                row["resource_id"],
                row["event_type"],
                row["payload_hash"],
                row["payload_json"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "not_claimable", None
        cursor = sender_conn.execute(
            "UPDATE operations SET status='unknown',updated_at=? WHERE operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND operation_type=? AND payload_hash=? AND resource_id=? AND status='accepted'",
            (
                now,
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                op_type,
                row["payload_hash"],
                row["resource_id"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "not_claimable", None
        sender_conn.execute("COMMIT")
        return "claimed", row
    except KeyboardInterrupt:
        _rollback_quietly(sender_conn)
        raise
    except DeliveryError:
        _rollback_quietly(sender_conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(sender_conn)
        raise DeliverySafetyError("sender claim failed") from None


def _quarantine_corrupt_delivered(
    sender_conn: sqlite3.Connection, event_id: str
) -> tuple[str, Any]:
    if sender_conn.in_transaction:
        raise DeliverySafetyError("connection must be idle")
    try:
        d22._begin_immediate_bounded(sender_conn)
    except d22._RequestError:
        return "busy", None
    except d22.ContractError:
        raise DeliverySafetyError("sender quarantine failed") from None
    try:
        loaded = _validate_sender_event_locked(sender_conn, event_id)
        if loaded is None:
            _rollback_quietly(sender_conn)
            return "not_found", None
        row, op_status = loaded
        if row["status"] == "delivered":
            env = _envelope_from_row(row)
            if _stored_receipt_valid(row, env):
                _rollback_quietly(sender_conn)
                return "delivered_valid", None
        if row["status"] != "delivered":
            status = row["status"]
            _rollback_quietly(sender_conn)
            return status, None
        now = cd.utc_now()
        op_type = (
            "create_resource"
            if row["event_type"] == "resource.created"
            else "update_resource"
        )
        cursor = sender_conn.execute(
            "UPDATE outbox_events SET status='unknown',receipt_json=NULL,"
            "receipt_digest=NULL,updated_at=? WHERE event_id=? AND operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND resource_id=? AND event_type=? AND payload_hash=? AND payload_json=? "
            "AND status='delivered' AND receipt_json IS ? AND receipt_digest IS ?",
            (
                now,
                row["event_id"],
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                row["resource_id"],
                row["event_type"],
                row["payload_hash"],
                row["payload_json"],
                row["receipt_json"],
                row["receipt_digest"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "retry", None
        cursor = sender_conn.execute(
            "UPDATE operations SET status='unknown',updated_at=? WHERE operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND operation_type=? AND payload_hash=? AND resource_id=? AND status='completed'",
            (
                now,
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                op_type,
                row["payload_hash"],
                row["resource_id"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "retry", None
        sender_conn.execute("COMMIT")
        return "quarantined", None
    except KeyboardInterrupt:
        _rollback_quietly(sender_conn)
        raise
    except DeliveryError:
        _rollback_quietly(sender_conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(sender_conn)
        raise DeliverySafetyError("sender quarantine failed") from None


def _complete_claimed_event(
    sender_conn: sqlite3.Connection,
    claimed_row: dict[str, Any],
    env: dict[str, Any],
    receipt: dict[str, Any],
) -> tuple[str, Any]:
    if sender_conn.in_transaction:
        raise DeliverySafetyError("connection must be idle")
    if not _validate_receipt(receipt, env):
        return "invalid_receipt", None
    try:
        d22._begin_immediate_bounded(sender_conn)
    except d22._RequestError as exc:
        return "busy", exc
    except d22.ContractError:
        raise DeliverySafetyError("sender completion failed") from None
    try:
        loaded = _validate_sender_event_locked(sender_conn, claimed_row["event_id"])
        if loaded is None:
            _rollback_quietly(sender_conn)
            return "not_found", None
        row, op_status = loaded
        for key in (
            "event_id",
            "operation_id",
            "owner_id",
            "principal_id",
            "character_id",
            "operation_scope",
            "resource_id",
            "event_type",
            "payload_hash",
            "payload_json",
        ):
            if row[key] != claimed_row[key]:
                _rollback_quietly(sender_conn)
                return "state_conflict", None
        if row["status"] == "delivered":
            if _stored_receipt_valid(row, env):
                _rollback_quietly(sender_conn)
                return "delivered_valid", None
            _rollback_quietly(sender_conn)
            return "delivered_invalid", None
        if row["status"] == "pending":
            _rollback_quietly(sender_conn)
            return "pending", None
        if row["status"] != "unknown" or op_status != "unknown":
            _rollback_quietly(sender_conn)
            return "state_conflict", None
        canonical_body = _receipt_canonical_body(receipt)
        now = cd.utc_now()
        op_type = (
            "create_resource"
            if row["event_type"] == "resource.created"
            else "update_resource"
        )
        cursor = sender_conn.execute(
            "UPDATE outbox_events SET status='delivered',receipt_json=?,"
            "receipt_digest=?,updated_at=? WHERE event_id=? AND operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND resource_id=? AND event_type=? AND payload_hash=? AND payload_json=? "
            "AND status='unknown' AND receipt_json IS NULL AND receipt_digest IS NULL",
            (
                canonical_body,
                receipt["receipt_digest"],
                now,
                row["event_id"],
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                row["resource_id"],
                row["event_type"],
                row["payload_hash"],
                row["payload_json"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "state_conflict", None
        cursor = sender_conn.execute(
            "UPDATE operations SET status='completed',updated_at=? WHERE operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND operation_type=? AND payload_hash=? AND resource_id=? AND status='unknown'",
            (
                now,
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                op_type,
                row["payload_hash"],
                row["resource_id"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "state_conflict", None
        sender_conn.execute("COMMIT")
        return "completed", None
    except KeyboardInterrupt:
        _rollback_quietly(sender_conn)
        raise
    except DeliveryError:
        _rollback_quietly(sender_conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(sender_conn)
        raise DeliverySafetyError("sender completion failed") from None
    except (UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        _rollback_quietly(sender_conn)
        raise DeliverySafetyError("sender completion failed") from None


def _complete_unknown_from_evidence(
    sender_conn: sqlite3.Connection,
    expected_env: dict[str, Any],
    receipt: dict[str, Any],
) -> tuple[str, Any]:
    if sender_conn.in_transaction:
        raise DeliverySafetyError("connection must be idle")
    if not _validate_receipt(receipt, expected_env):
        return "invalid_receipt", None
    try:
        d22._begin_immediate_bounded(sender_conn)
    except d22._RequestError as exc:
        return "busy", exc
    except d22.ContractError:
        raise DeliverySafetyError("sender reconciliation failed") from None
    try:
        loaded = _validate_sender_event_locked(sender_conn, expected_env["event_id"])
        if loaded is None:
            _rollback_quietly(sender_conn)
            return "not_found", None
        row, op_status = loaded
        fresh_env = _envelope_from_row(row)
        if any(fresh_env[key] != expected_env[key] for key in ENVELOPE_FIELDS):
            _rollback_quietly(sender_conn)
            return "stale_evidence", None
        if row["status"] == "delivered":
            valid = _stored_receipt_valid(row, fresh_env)
            _rollback_quietly(sender_conn)
            return ("already_delivered", None) if valid else ("delivered_invalid", None)
        if row["status"] == "pending":
            _rollback_quietly(sender_conn)
            return "pending", None
        if row["status"] != "unknown" or op_status != "unknown":
            _rollback_quietly(sender_conn)
            return "state_conflict", None
        canonical_body = _receipt_canonical_body(receipt)
        now = cd.utc_now()
        op_type = (
            "create_resource"
            if row["event_type"] == "resource.created"
            else "update_resource"
        )
        cursor = sender_conn.execute(
            "UPDATE outbox_events SET status='delivered',receipt_json=?,"
            "receipt_digest=?,updated_at=? WHERE event_id=? AND operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND resource_id=? AND event_type=? AND payload_hash=? AND payload_json=? "
            "AND status='unknown' AND receipt_json IS NULL AND receipt_digest IS NULL",
            (
                canonical_body,
                receipt["receipt_digest"],
                now,
                row["event_id"],
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                row["resource_id"],
                row["event_type"],
                row["payload_hash"],
                row["payload_json"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "state_conflict", None
        cursor = sender_conn.execute(
            "UPDATE operations SET status='completed',updated_at=? WHERE operation_id=? "
            "AND owner_id=? AND principal_id=? AND character_id=? AND operation_scope=? "
            "AND operation_type=? AND payload_hash=? AND resource_id=? AND status='unknown'",
            (
                now,
                row["operation_id"],
                row["owner_id"],
                row["principal_id"],
                row["character_id"],
                row["operation_scope"],
                op_type,
                row["payload_hash"],
                row["resource_id"],
            ),
        )
        if cursor.rowcount != 1:
            _rollback_quietly(sender_conn)
            return "state_conflict", None
        sender_conn.execute("COMMIT")
        return "completed", None
    except KeyboardInterrupt:
        _rollback_quietly(sender_conn)
        raise
    except DeliveryError:
        _rollback_quietly(sender_conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(sender_conn)
        raise DeliverySafetyError("sender reconciliation failed") from None
    except (UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        _rollback_quietly(sender_conn)
        raise DeliverySafetyError("sender reconciliation failed") from None


def _delivered_result(duplicate: bool) -> dict[str, Any]:
    return {
        "ok": True,
        "code": "ok",
        "http_status": 200,
        "retryable": False,
        "delivered": True,
        "duplicate": duplicate,
        "outcome": "delivered",
    }


def _latest_event_result(
    sender_conn: sqlite3.Connection, event_id: str
) -> dict[str, Any]:
    try:
        loaded = _validate_sender_event_locked(sender_conn, event_id)
    except DeliveryValidationError:
        return _error_result("invalid_request", 400, False)
    except DeliveryError:
        raise
    if loaded is None:
        return _error_result("not_found", 404, False)
    row, _op_status = loaded
    env = _envelope_from_row(row)
    if row["status"] == "delivered":
        if _stored_receipt_valid(row, env):
            return _delivered_result(True)
        try:
            qstate, _ = _quarantine_corrupt_delivered(sender_conn, event_id)
        except DeliveryError:
            return _error_result("outcome_unknown", 409, False)
        if qstate == "delivered_valid":
            return _delivered_result(True)
        if qstate == "not_found":
            return _error_result("not_found", 404, False)
        return _error_result("evidence_invalid", 409, False)
    if row["status"] == "unknown":
        return _error_result("outcome_unknown", 409, False)
    return _error_result("delivery_retryable", 503, True)


def deliver_event(
    sender_handle: Any,
    sender_conn: Any,
    receiver_handle: Any,
    receiver_conn: Any,
    event_id: Any,
    *,
    fault_hook: Callable[[str], None] | None = None,
    receipt_mutator: Callable[[dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    _sender, _receiver, sender_conn, receiver_conn = _guard_pair(
        sender_handle, sender_conn, receiver_handle, receiver_conn
    )
    try:
        loaded = _validate_sender_event_locked(sender_conn, event_id)
    except DeliveryValidationError:
        return _error_result("invalid_request", 400, False)
    if loaded is None:
        return _error_result("not_found", 404, False)
    row, _op_status = loaded
    env = _envelope_from_row(row)
    if row["status"] == "delivered":
        return _latest_event_result(sender_conn, row["event_id"])
    if row["status"] == "unknown":
        return _error_result("outcome_unknown", 409, False)
    if fault_hook is not None:
        try:
            fault_hook("before_attempt")
        except KeyboardInterrupt:
            raise
        except BaseException:
            return _error_result("delivery_retryable", 503, True)
    try:
        claim_state, claimed_row = _claim_pending_event(sender_conn, row["event_id"])
    except DeliverySafetyError:
        raise
    if claim_state == "busy":
        exc = claimed_row
        return _error_result(
            getattr(exc, "code", "dependency_unavailable"),
            getattr(exc, "http_status", 503),
            getattr(exc, "retryable", True),
        )
    if claim_state == "missing":
        return _error_result("not_found", 404, False)
    if claim_state != "claimed" or not isinstance(claimed_row, dict):
        return _latest_event_result(sender_conn, row["event_id"])
    if fault_hook is not None:
        try:
            fault_hook("after_sender_unknown")
        except KeyboardInterrupt:
            raise
        except BaseException:
            return _error_result("outcome_unknown", 409, False)
    try:
        receiver_result = receive_delivery(
            receiver_handle, receiver_conn, env, fault_hook=fault_hook
        )
    except KeyboardInterrupt:
        raise
    except DeliveryError:
        return _error_result("outcome_unknown", 409, False)
    except BaseException:
        return _error_result("outcome_unknown", 409, False)
    if receiver_result.get("ok") is not True:
        return _error_result("outcome_unknown", 409, False)
    if fault_hook is not None:
        try:
            fault_hook("after_receiver_commit")
        except KeyboardInterrupt:
            raise
        except BaseException:
            return _error_result("outcome_unknown", 409, False)
    receipt = receiver_result.get("receipt")
    if receipt_mutator is not None:
        try:
            if type(receipt) is dict:
                receipt = receipt_mutator(dict(receipt))
            else:
                return _error_result("outcome_unknown", 409, False)
        except KeyboardInterrupt:
            raise
        except BaseException:
            return _error_result("outcome_unknown", 409, False)
    if not _validate_receipt(receipt, env):
        return _error_result("receipt_invalid", 409, False)
    if receiver_conn.in_transaction:
        return _error_result("outcome_unknown", 409, False)
    try:
        evidence = _fetch_receiver_evidence(receiver_conn, env)
    except DeliveryError:
        return _error_result("outcome_unknown", 409, False)
    if (
        evidence is None
        or evidence is True
        or evidence != receipt["effect_id"]
        or evidence != _receiver_effect_id(env)
    ):
        return _error_result("receipt_invalid", 409, False)
    try:
        complete_state, complete_detail = _complete_claimed_event(
            sender_conn, claimed_row, env, receipt
        )
    except DeliveryError:
        return _error_result("outcome_unknown", 409, False)
    if complete_state == "completed":
        return _delivered_result(False)
    if complete_state == "delivered_valid":
        return _delivered_result(True)
    if complete_state == "delivered_invalid":
        return _error_result("evidence_invalid", 409, False)
    if complete_state == "not_found":
        return _error_result("not_found", 404, False)
    if complete_state == "busy":
        exc = complete_detail
        return _error_result(
            getattr(exc, "code", "dependency_unavailable"),
            getattr(exc, "http_status", 503),
            getattr(exc, "retryable", True),
        )
    return _error_result("outcome_unknown", 409, False)


def deliver_due(
    sender_handle: Any,
    sender_conn: Any,
    receiver_handle: Any,
    receiver_conn: Any,
) -> dict[str, int]:
    _sender, _receiver, sender_conn, _receiver_conn = _guard_pair(
        sender_handle, sender_conn, receiver_handle, receiver_conn
    )
    try:
        rows = sender_conn.execute(
            "SELECT event_id FROM outbox_events WHERE status='pending' "
            "ORDER BY created_at,event_id"
        ).fetchall()
    except sqlite3.Error:
        raise DeliverySafetyError("pending outbox query failed") from None
    attempted = 0
    delivered = 0
    unknown = 0
    retryable = 0
    for row in rows:
        if type(row) is not tuple or len(row) != 1 or type(row[0]) is not str:
            raise DeliverySafetyError("pending outbox row invalid")
        attempted += 1
        result = deliver_event(
            sender_handle, sender_conn, receiver_handle, receiver_conn, row[0]
        )
        if result.get("ok") is True and result.get("delivered") is True:
            delivered += 1
        elif result.get("code") == "outcome_unknown":
            unknown += 1
        elif result.get("retryable") is True:
            retryable += 1
        else:
            unknown += 1
    return {
        "attempted": attempted,
        "delivered": delivered,
        "unknown": unknown,
        "retryable": retryable,
    }


def reconcile_unknown(
    sender_handle: Any,
    sender_conn: Any,
    receiver_handle: Any,
    receiver_conn: Any,
    event_id: Any,
) -> dict[str, Any]:
    _sender, _receiver, sender_conn, receiver_conn = _guard_pair(
        sender_handle, sender_conn, receiver_handle, receiver_conn
    )
    try:
        loaded = _validate_sender_event_locked(sender_conn, event_id)
    except DeliveryValidationError:
        return _error_result("invalid_request", 400, False)
    if loaded is None:
        return _error_result("not_found", 404, False)
    row, _op_status = loaded
    envelope = _envelope_from_row(row)
    if row["status"] == "delivered":
        if _stored_receipt_valid(row, envelope):
            return {
                "ok": True,
                "code": "ok",
                "http_status": 200,
                "retryable": False,
                "reconciled": True,
                "already_delivered": True,
                "outcome": "delivered",
            }
        try:
            qstate, _ = _quarantine_corrupt_delivered(sender_conn, row["event_id"])
        except DeliveryError:
            return _error_result("evidence_invalid", 409, False)
        if qstate == "delivered_valid":
            return {
                "ok": True,
                "code": "ok",
                "http_status": 200,
                "retryable": False,
                "reconciled": True,
                "already_delivered": True,
                "outcome": "delivered",
            }
        if qstate == "not_found":
            return _error_result("not_found", 404, False)
        if qstate != "quarantined":
            return _error_result("evidence_invalid", 409, False)
        try:
            loaded = _validate_sender_event_locked(sender_conn, row["event_id"])
        except DeliveryError:
            return _error_result("outcome_unknown", 409, False)
        if loaded is None:
            return _error_result("not_found", 404, False)
        row, _op_status = loaded
        envelope = _envelope_from_row(row)
    if row["status"] == "pending":
        return _error_result("not_unknown", 409, False)
    if row["status"] != "unknown":
        return _error_result("evidence_invalid", 409, False)
    if receiver_conn.in_transaction:
        raise DeliverySafetyError("connection must be idle")
    try:
        evidence = _fetch_receiver_evidence(receiver_conn, envelope)
    except DeliveryError:
        return _error_result("outcome_unknown", 409, False)
    if evidence is None:
        return _error_result("unknown_unresolved", 409, False)
    if evidence is True or evidence != _receiver_effect_id(envelope):
        return _error_result("evidence_conflict", 409, False)
    receipt = _make_receipt(envelope, evidence)
    if not _validate_receipt(receipt, envelope):
        return _error_result("evidence_conflict", 409, False)
    try:
        complete_state, complete_detail = _complete_unknown_from_evidence(
            sender_conn, envelope, receipt
        )
    except DeliveryError:
        return _error_result("outcome_unknown", 409, False)
    if complete_state == "completed":
        return {
            "ok": True,
            "code": "ok",
            "http_status": 200,
            "retryable": False,
            "reconciled": True,
            "already_delivered": False,
            "outcome": "delivered",
        }
    if complete_state == "already_delivered":
        return {
            "ok": True,
            "code": "ok",
            "http_status": 200,
            "retryable": False,
            "reconciled": True,
            "already_delivered": True,
            "outcome": "delivered",
        }
    if complete_state == "not_found":
        return _error_result("not_found", 404, False)
    if complete_state == "pending":
        return _error_result("not_unknown", 409, False)
    if complete_state == "delivered_invalid":
        return _error_result("evidence_invalid", 409, False)
    if complete_state == "stale_evidence":
        return _error_result("evidence_conflict", 409, False)
    if complete_state == "busy":
        exc = complete_detail
        return _error_result(
            getattr(exc, "code", "dependency_unavailable"),
            getattr(exc, "http_status", 503),
            getattr(exc, "retryable", True),
        )
    return _error_result("outcome_unknown", 409, False)


def _sender_status_counts(
    handle: dict[str, Any], conn: sqlite3.Connection
) -> dict[str, int]:
    checked = d22.guard_connection(handle, conn)
    result = {"delivered": 0, "unknown": 0, "pending": 0}
    try:
        if checked["role"] != "sender":
            raise DeliveryValidationError("sender store required")
        for status in result:
            row = conn.execute(
                "SELECT COUNT(*) FROM outbox_events WHERE status=?", (status,)
            ).fetchone()
            result[status] = int(row[0])
    except DeliveryValidationError:
        raise
    except (sqlite3.Error, TypeError, ValueError):
        raise DeliverySafetyError("sender status count failed") from None
    return result


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def _open_pair(ws):
    sender = d22.create_store(ws, "sender", role="sender")
    receiver = d22.create_store(ws, "receiver", role="receiver")
    return sender, receiver


def _new_pending_event(
    ws: lc.Workspace,
    sender_handle: dict[str, Any],
    sender_conn: sqlite3.Connection,
    *,
    key: str,
    request_id: str,
    resource_id: str,
    title: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    context = d22.make_context("owner-alpha", "principal-alpha", "character-alpha")
    write = d22.accept_write(
        sender_handle,
        sender_conn,
        context,
        idempotency_key=key,
        request_id=request_id,
        operation="create_resource",
        payload={
            "resource_id": resource_id,
            "expected_version": 0,
            "kind": "note",
            "title": title,
            "tags": ["a"],
        },
    )
    if not (write.get("ok") and write.get("created")):
        raise DeliverySafetyError("synthetic write acceptance failed")
    op_id = write["operation_id"]
    row = sender_conn.execute(
        "SELECT event_id FROM outbox_events WHERE operation_id=?", (op_id,)
    ).fetchone()
    if row is None or type(row) is not tuple or type(row[0]) is not str:
        raise DeliverySafetyError("synthetic outbox event missing")
    event_id = row[0]
    outbox = _sender_outbox_row(sender_conn, event_id)
    if outbox is None:
        raise DeliverySafetyError("synthetic outbox row missing")
    envelope = _envelope_from_row(outbox)
    code, _env = _validate_envelope(envelope)
    if code is not None:
        raise DeliverySafetyError("synthetic envelope invalid")
    return write, envelope


def _scenario_receiver_dedup(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    import threading

    ws = d22.create_contract_workspace(owned_workspaces)
    sender = receiver = sender_conn = receiver_conn = None
    receiver_conns: list[sqlite3.Connection] = []
    try:
        anchors = d22.create_workspace_anchors(ws)
        checks = {key: False for key in SCENARIO_CHECKS["receiver_dedup_conflict_and_concurrent_delivery"]}
        sender, receiver = _open_pair(ws)
        sender_conn = d22.open_connection(sender)
        receiver_conn = d22.open_connection(receiver)
        write1, envelope1 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-recv-01", request_id="req-r1",
            resource_id="note-r1", title="Receiver Note",
        )
        direct_first = receive_delivery(receiver, receiver_conn, envelope1)
        direct_dup = receive_delivery(receiver, receiver_conn, envelope1)
        direct_applied = 1 if direct_first.get("applied") and not direct_first.get("duplicate") else 0
        direct_duplicate = 1 if direct_dup.get("duplicate") and direct_dup.get("ok") else 0
        first_receipt = direct_first.get("receipt") if isinstance(direct_first, dict) else None
        same_effect = bool(
            isinstance(first_receipt, dict)
            and isinstance(direct_dup.get("receipt"), dict)
            and first_receipt.get("effect_id") == direct_dup["receipt"].get("effect_id")
        )
        # Same event conflict: different canonical payload/content (matching hash recomputed).
        bad_event = dict(envelope1)
        alt_payload = json.dumps(
            {"operation": "create_resource", "payload": {
                "resource_id": "note-r1", "expected_version": 0, "kind": "note",
                "title": "Changed", "tags": ["a"],
            }},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        )
        bad_event["payload_json"] = alt_payload
        bad_event["payload_hash"] = hashlib.sha256(alt_payload.encode("utf-8")).hexdigest()
        conflict_event = receive_delivery(receiver, receiver_conn, bad_event)
        # Same operation different event id.
        bad_op = dict(envelope1)
        bad_op["event_id"] = "evt-" + "0" * 32
        conflict_op = receive_delivery(receiver, receiver_conn, bad_op)
        # Cross-scope delivery.
        bad_scope = dict(envelope1)
        bad_scope["owner_id"] = "owner-beta"
        bad_scope["character_id"] = "character-beta"
        bad_scope["operation_scope"] = d22.operation_scope_for("character-beta")
        scope_res = receive_delivery(receiver, receiver_conn, bad_scope)
        event_conflicts = int(
            conflict_event.get("code") == "event_conflict"
        ) + int(conflict_op.get("code") == "event_conflict")
        scope_conflicts = int(scope_res.get("code") == "scope_conflict")
        # Concurrent delivery of a second event from two independent receiver connections.
        write2, envelope2 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-recv-02", request_id="req-r2",
            resource_id="note-r2", title="Concurrent Receiver",
        )
        barrier = threading.Barrier(2)
        outcomes: list[dict[str, Any] | None] = [None, None]
        errors: list[BaseException | None] = [None, None]

        def recv_worker(idx: int) -> None:
            conn = None
            try:
                conn = d22.open_connection(receiver)
                receiver_conns.append(conn)
                barrier.wait(timeout=5.0)
                outcomes[idx] = receive_delivery(receiver, conn, envelope2)
            except BaseException as exc:  # noqa: BLE001
                errors[idx] = exc
            finally:
                d22.close_connection(conn)

        threads = [threading.Thread(target=recv_worker, args=(i,)) for i in (0, 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=8.0)
        if any(t.is_alive() for t in threads) or any(e is not None for e in errors):
            raise DeliverySafetyError("concurrent receiver delivery failed")
        if any(o is None or not o.get("ok") for o in outcomes):
            raise DeliverySafetyError("concurrent receiver result invalid")
        conc_applied = sum(1 for o in outcomes if o.get("applied") is True)
        conc_dup = sum(1 for o in outcomes if o.get("duplicate") is True)
        conc_same_effect = (
            outcomes[0]["receipt"]["effect_id"] == outcomes[1]["receipt"]["effect_id"]
        )
        counts_before_fault = d22.table_counts(receiver, receiver_conn)
        # Mid-receiver transaction fault rolls back inbox+effect atomically.
        write3, envelope3 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-recv-03", request_id="req-r3",
            resource_id="note-r3", title="Fault Receiver",
        )

        def receiver_fault(stage: str) -> None:
            if stage == "receiver_after_inbox":
                raise RuntimeError("secret /private/path 123456")

        fault_raised = False
        try:
            receive_delivery(
                receiver, receiver_conn, envelope3, fault_hook=receiver_fault
            )
        except DeliverySafetyError as exc:
            fault_raised = True
            text = str(exc)
            if any(token in text for token in ("secret", "/", "123456")):
                raise DeliverySafetyError("fault error not sanitized") from None
        counts_after_fault = d22.table_counts(receiver, receiver_conn)
        retry_third = receive_delivery(receiver, receiver_conn, envelope3)
        counts_after_retry = d22.table_counts(receiver, receiver_conn)
        checks["direct_apply_creates_inbox_and_effect_atomically"] = bool(
            direct_applied == 1 and same_effect
        )
        checks["duplicate_delivery_returns_same_effect_without_reapply"] = bool(
            direct_duplicate == 1 and same_effect
        )
        checks["same_event_or_operation_conflicting_content_rejected"] = bool(
            event_conflicts == 2 and scope_conflicts == 1
        )
        checks["cross_scope_delivery_rejected_without_effect"] = bool(
            scope_conflicts == 1
        )
        checks["concurrent_delivery_applies_effect_once"] = bool(
            conc_applied == 1 and conc_dup == 1 and conc_same_effect
        )
        checks["receiver_mid_transaction_fault_rolls_back_both"] = bool(
            fault_raised
            and counts_before_fault["inbox_events"] == 2
            and counts_before_fault["receiver_effects"] == 2
            and counts_after_fault == counts_before_fault
            and retry_third.get("applied") is True
            and counts_after_retry["inbox_events"] == 3
            and counts_after_retry["receiver_effects"] == 3
        )
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
        d22.close_connection(sender_conn)
        sender_conn = None
        d22.close_connection(receiver_conn)
        receiver_conn = None
        cleanup_sender = d22.cleanup_store(sender)
        cleanup_receiver = d22.cleanup_store(receiver)
        if cleanup_sender:
            sender = None
        if cleanup_receiver:
            receiver = None
        checks["cleanup_ok"] = bool(cleanup_sender and cleanup_receiver)
        summary = {
            "direct_first_applied": int(direct_applied),
            "direct_duplicate": int(direct_duplicate),
            "event_conflicts": int(event_conflicts),
            "scope_conflicts": int(scope_conflicts),
            "concurrent_applied": int(conc_applied),
            "concurrent_duplicate": int(conc_dup),
            "receiver_inbox_rows": int(counts_after_retry["inbox_events"]),
            "receiver_effect_rows": int(counts_after_retry["receiver_effects"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        for c in receiver_conns:
            d22.close_connection(c)
        d22.close_connection(sender_conn)
        d22.close_connection(receiver_conn)
        if sender is not None:
            d22.cleanup_store(sender)
        if receiver is not None:
            d22.cleanup_store(receiver)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_receipt_loss(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws = d22.create_contract_workspace(owned_workspaces)
    sender = receiver = sender_conn = receiver_conn = None
    try:
        anchors = d22.create_workspace_anchors(ws)
        checks = {key: False for key in SCENARIO_CHECKS["delivery_receipt_loss_unknown_and_reconcile"]}
        sender, receiver = _open_pair(ws)
        sender_conn = d22.open_connection(sender)
        receiver_conn = d22.open_connection(receiver)
        context = d22.make_context("owner-alpha", "principal-alpha", "character-alpha")
        # 1) Valid delivery path.
        write1, env1 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-loss-01", request_id="req-l1",
            resource_id="note-l1", title="Valid Delivery",
        )
        d1 = deliver_event(sender, sender_conn, receiver, receiver_conn, env1["event_id"])
        d2 = deliver_event(sender, sender_conn, receiver, receiver_conn, env1["event_id"])
        due_after_done = deliver_due(sender, sender_conn, receiver, receiver_conn)
        valid_deliveries = 1 if d1.get("ok") and d1.get("delivered") and not d1.get("duplicate") else 0
        duplicate_deliveries = 1 if d2.get("ok") and d2.get("duplicate") else 0
        # 2) Invalid receipt: receiver commits but receipt is corrupted -> unknown.
        write2, env2 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-loss-02", request_id="req-l2",
            resource_id="note-l2", title="Bad Receipt",
        )

        def corrupt_receipt(receipt: dict[str, Any]) -> dict[str, Any]:
            receipt["receipt_digest"] = "0" * 64
            return receipt

        bad_receipt = deliver_event(
            sender, sender_conn, receiver, receiver_conn, env2["event_id"],
            receipt_mutator=corrupt_receipt,
        )
        invalid_receipts = 1 if bad_receipt.get("code") == "receipt_invalid" else 0
        bad_uncompleted_before_reconcile = bool(
            _sender_outbox_row(sender_conn, env2["event_id"])["status"] == "unknown"
            and d22.get_operation(
                sender, sender_conn, context, write2["operation_id"]
            ).get("operation_status") == "unknown"
        )
        # 3) Receipt lost after receiver commit -> unknown, reconcile via trusted evidence.
        write3, env3 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-loss-03", request_id="req-l3",
            resource_id="note-l3", title="Lost Receipt",
        )

        def lose_receipt(stage: str) -> None:
            if stage == "after_receiver_commit":
                raise RuntimeError("secret /private/path 999")

        lost = deliver_event(
            sender, sender_conn, receiver, receiver_conn, env3["event_id"],
            fault_hook=lose_receipt,
        )
        unknown_receipt_lost = 1 if lost.get("code") == "outcome_unknown" else 0
        # 4) No evidence case: receiver transaction rolls back via fault -> unknown unresolved.
        write4, env4 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-loss-04", request_id="req-l4",
            resource_id="note-l4", title="No Evidence",
        )

        def receive_rollback(stage: str) -> None:
            if stage == "receiver_after_inbox":
                raise RuntimeError("interrupt receiver")

        no_evidence = deliver_event(
            sender, sender_conn, receiver, receiver_conn, env4["event_id"],
            fault_hook=receive_rollback,
        )
        no_evidence_unknown = 1 if no_evidence.get("code") == "outcome_unknown" else 0
        # Reopen both stores before reconciliation.
        d22.close_connection(sender_conn)
        sender_conn = d22.open_connection(sender)
        d22.close_connection(receiver_conn)
        receiver_conn = d22.open_connection(receiver)
        rec_bad = reconcile_unknown(sender, sender_conn, receiver, receiver_conn, env2["event_id"])
        rec_lost = reconcile_unknown(sender, sender_conn, receiver, receiver_conn, env3["event_id"])
        rec_lost_again = reconcile_unknown(sender, sender_conn, receiver, receiver_conn, env3["event_id"])
        rec_missing = reconcile_unknown(sender, sender_conn, receiver, receiver_conn, env4["event_id"])
        unknown_unresolved = 1 if rec_missing.get("code") == "unknown_unresolved" else 0
        reconciled_completed = int(
            rec_bad.get("ok") and rec_bad.get("reconciled")
        ) + int(rec_lost.get("ok") and rec_lost.get("reconciled"))
        # Unknown outbox must block new-key update of same resource.
        new_key = d22.accept_write(
            sender, sender_conn, context,
            idempotency_key="key-d23-loss-05",
            request_id="req-l5",
            operation="update_resource",
            payload={"resource_id": "note-l4", "expected_version": 1, "title": "Blocked"},
        )
        new_key_blocked = 1 if new_key.get("code") == "state_conflict" else 0
        status_counts = _sender_status_counts(sender, sender_conn)
        receiver_counts = d22.table_counts(receiver, receiver_conn)
        due_unknown = deliver_due(sender, sender_conn, receiver, receiver_conn)
        checks["valid_delivery_completes_sender_operation_and_receipt"] = bool(
            valid_deliveries == 1
            and _sender_outbox_row(sender_conn, env1["event_id"])["status"] == "delivered"
        )
        checks["duplicate_receipt_or_redelivery_no_second_effect"] = bool(
            duplicate_deliveries == 1
            and due_after_done["attempted"] == 0
            and receiver_counts["receiver_effects"] == 3
        )
        checks["invalid_receipt_not_marked_completed"] = bool(
            invalid_receipts == 1
            and bad_uncompleted_before_reconcile
            and rec_bad.get("ok") is True
            and _sender_outbox_row(sender_conn, env2["event_id"])["status"] == "delivered"
        )
        checks["receipt_lost_unknown_not_completed_and_reconcile_trusted_evidence"] = bool(
            unknown_receipt_lost == 1
            and rec_lost.get("ok") is True
            and rec_lost_again.get("ok") is True
            and rec_lost_again.get("already_delivered") is True
            and reconciled_completed == 2
        )
        checks["reopen_unknown_reconcile_no_replay"] = bool(
            _sender_outbox_row(sender_conn, env3["event_id"])["status"] == "delivered"
            and receiver_counts["receiver_effects"] == 3
            and receiver_counts["inbox_events"] == 3
        )
        checks["no_evidence_unknown_unresolved_and_no_auto_replay"] = bool(
            no_evidence_unknown == 1
            and unknown_unresolved == 1
            and due_unknown["attempted"] == 0
            and _sender_outbox_row(sender_conn, env4["event_id"])["status"] == "unknown"
            and receiver_counts["receiver_effects"] == 3
        )
        checks["new_key_blocked_while_unknown"] = bool(new_key_blocked == 1)
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
        d22.close_connection(sender_conn)
        sender_conn = None
        d22.close_connection(receiver_conn)
        receiver_conn = None
        cleanup_sender = d22.cleanup_store(sender)
        cleanup_receiver = d22.cleanup_store(receiver)
        if cleanup_sender:
            sender = None
        if cleanup_receiver:
            receiver = None
        checks["cleanup_ok"] = bool(cleanup_sender and cleanup_receiver)
        summary = {
            "valid_deliveries": int(valid_deliveries),
            "duplicate_deliveries": int(duplicate_deliveries),
            "invalid_receipts": int(invalid_receipts),
            "unknown_receipt_lost": int(unknown_receipt_lost),
            "reconciled_completed": int(reconciled_completed),
            "unknown_unresolved": int(unknown_unresolved),
            "receiver_effects": int(receiver_counts["receiver_effects"]),
            "sender_delivered": int(status_counts["delivered"]),
            "sender_unknown": int(status_counts["unknown"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        d22.close_connection(sender_conn)
        d22.close_connection(receiver_conn)
        if sender is not None:
            d22.cleanup_store(sender)
        if receiver is not None:
            d22.cleanup_store(receiver)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_safe_retry_unknown(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws = d22.create_contract_workspace(owned_workspaces)
    sender = receiver = sender_conn = receiver_conn = None
    try:
        anchors = d22.create_workspace_anchors(ws)
        checks = {key: False for key in SCENARIO_CHECKS["safe_retry_interrupt_and_unknown_no_replay"]}
        sender, receiver = _open_pair(ws)
        sender_conn = d22.open_connection(sender)
        receiver_conn = d22.open_connection(receiver)
        context = d22.make_context("owner-alpha", "principal-alpha", "character-alpha")
        write1, env1 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-safe-01", request_id="req-s1",
            resource_id="note-s1", title="Safe Retry",
        )

        def before_attempt(stage: str) -> None:
            if stage == "before_attempt":
                raise RuntimeError("transport not started")

        pre_fail = deliver_event(
            sender, sender_conn, receiver, receiver_conn, env1["event_id"],
            fault_hook=before_attempt,
        )
        safe_retry_pending = 1 if pre_fail.get("code") == "delivery_retryable" else 0
        pending_state = _sender_outbox_row(sender_conn, env1["event_id"])["status"] == "pending"
        counts_after_pre = d22.table_counts(receiver, receiver_conn)
        retry_ok = deliver_event(
            sender, sender_conn, receiver, receiver_conn, env1["event_id"]
        )
        safe_retry_delivered = 1 if retry_ok.get("ok") and retry_ok.get("delivered") else 0
        # Receiver interrupt before commit -> sender unknown, no receiver effect.
        write2, env2 = _new_pending_event(
            ws, sender, sender_conn,
            key="key-d23-safe-02", request_id="req-s2",
            resource_id="note-s2", title="Interrupted Receiver",
        )

        def interrupt_receiver(stage: str) -> None:
            if stage == "receiver_after_inbox":
                raise RuntimeError("receiver interrupted")

        interrupted = deliver_event(
            sender, sender_conn, receiver, receiver_conn, env2["event_id"],
            fault_hook=interrupt_receiver,
        )
        receiver_interrupt_unknown = 1 if interrupted.get("code") == "outcome_unknown" else 0
        # Auth query of original operation shows unknown; wrong/revoked context denied.
        original_query = d22.get_operation(sender, sender_conn, context, write2["operation_id"])
        operation_query_unknown = 1 if (
            original_query.get("ok")
            and original_query.get("operation_status") == "unknown"
        ) else 0
        revoked = dict(context)
        revoked["permission_active"] = False
        denied_query = d22.get_operation(sender, sender_conn, revoked, write2["operation_id"])
        auth_denied = 1 if denied_query.get("ok") is False and denied_query.get("code") == "permission_denied" else 0
        # deliver_due must skip unknown; new key must not re-execute unknown effect.
        due = deliver_due(sender, sender_conn, receiver, receiver_conn)
        deliver_due_unknown_skips = 1 if due["attempted"] == 0 else 0
        new_key = d22.accept_write(
            sender, sender_conn, context,
            idempotency_key="key-d23-safe-03",
            request_id="req-s3",
            operation="update_resource",
            payload={"resource_id": "note-s2", "expected_version": 1, "title": "New Key"},
        )
        new_key_state_conflicts = 1 if new_key.get("code") == "state_conflict" else 0
        reconcile = reconcile_unknown(
            sender, sender_conn, receiver, receiver_conn, env2["event_id"]
        )
        unknown_unresolved = 1 if reconcile.get("code") == "unknown_unresolved" else 0
        due2 = deliver_due(sender, sender_conn, receiver, receiver_conn)
        receiver_counts = d22.table_counts(receiver, receiver_conn)
        checks["safe_retry_pending_delivery_after_pre_attempt_failure"] = bool(
            safe_retry_pending == 1
            and pending_state
            and counts_after_pre["receiver_effects"] == 0
            and safe_retry_delivered == 1
        )
        checks["receiver_interrupt_leaves_sender_unknown_not_completed"] = bool(
            receiver_interrupt_unknown == 1
            and _sender_outbox_row(sender_conn, env2["event_id"])["status"] == "unknown"
            and receiver_counts["receiver_effects"] == 1
            and receiver_counts["inbox_events"] == 1
        )
        checks["unknown_operation_query_requires_auth"] = bool(
            operation_query_unknown == 1 and auth_denied == 1
        )
        checks["deliver_due_skips_unknown_without_receiver_effect"] = bool(
            deliver_due_unknown_skips == 1
            and due2["attempted"] == 0
            and receiver_counts["receiver_effects"] == 1
        )
        checks["new_key_unknown_rejected_without_effect"] = bool(
            new_key_state_conflicts == 1
            and unknown_unresolved == 1
            and _sender_outbox_row(sender_conn, env2["event_id"])["status"] == "unknown"
            and receiver_counts["receiver_effects"] == 1
        )
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
        d22.close_connection(sender_conn)
        sender_conn = None
        d22.close_connection(receiver_conn)
        receiver_conn = None
        cleanup_sender = d22.cleanup_store(sender)
        cleanup_receiver = d22.cleanup_store(receiver)
        if cleanup_sender:
            sender = None
        if cleanup_receiver:
            receiver = None
        checks["cleanup_ok"] = bool(cleanup_sender and cleanup_receiver)
        summary = {
            "safe_retry_pending": int(safe_retry_pending),
            "safe_retry_delivered": int(safe_retry_delivered),
            "receiver_interrupt_unknown": int(receiver_interrupt_unknown),
            "deliver_due_unknown_skips": int(deliver_due_unknown_skips),
            "operation_query_unknown": int(operation_query_unknown),
            "new_key_state_conflicts": int(new_key_state_conflicts),
            "receiver_effects": int(receiver_counts["receiver_effects"]),
            "unknown_unresolved": int(unknown_unresolved),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        d22.close_connection(sender_conn)
        d22.close_connection(receiver_conn)
        if sender is not None:
            d22.cleanup_store(sender)
        if receiver is not None:
            d22.cleanup_store(receiver)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "receiver_dedup_conflict_and_concurrent_delivery":
        return bool(
            summary["direct_first_applied"] == 1
            and summary["direct_duplicate"] == 1
            and summary["event_conflicts"] == 2
            and summary["scope_conflicts"] == 1
            and summary["concurrent_applied"] == 1
            and summary["concurrent_duplicate"] == 1
            and summary["receiver_inbox_rows"] == 3
            and summary["receiver_effect_rows"] == 3
        )
    if name == "delivery_receipt_loss_unknown_and_reconcile":
        return bool(
            summary["valid_deliveries"] == 1
            and summary["duplicate_deliveries"] == 1
            and summary["invalid_receipts"] == 1
            and summary["unknown_receipt_lost"] == 1
            and summary["reconciled_completed"] == 2
            and summary["unknown_unresolved"] == 1
            and summary["receiver_effects"] == 3
            and summary["sender_delivered"] == 3
            and summary["sender_unknown"] == 1
        )
    if name == "safe_retry_interrupt_and_unknown_no_replay":
        return bool(
            summary["safe_retry_pending"] == 1
            and summary["safe_retry_delivered"] == 1
            and summary["receiver_interrupt_unknown"] == 1
            and summary["deliver_due_unknown_skips"] == 1
            and summary["operation_query_unknown"] == 1
            and summary["new_key_state_conflicts"] == 1
            and summary["receiver_effects"] == 1
            and summary["unknown_unresolved"] == 1
        )
    return False


def validate_outbox_inbox_report(report: Any) -> None:
    keys = {
        "format",
        "format_version",
        "synthetic_only",
        "test_only",
        "status",
        "scenarios",
        "redaction_policy",
        "cleanup",
        "duration_ms",
        "limits",
    }
    if type(report) is not dict or set(report) != keys:
        raise DeliveryValidationError("report fields invalid")
    if (
        type(report["format"]) is not str
        or report["format"] != REPORT_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != REPORT_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or type(report["status"]) is not str
        or report["status"] not in ("ok", "failed")
        or type(report["redaction_policy"]) is not str
        or report["redaction_policy"] != REDACTION_POLICY
        or not isinstance(report["duration_ms"], (int, float))
        or isinstance(report["duration_ms"], bool)
        or not math.isfinite(float(report["duration_ms"]))
        or report["duration_ms"] < 0
        or type(report["limits"]) is not list
        or report["limits"] != list(FIXED_LIMITS)
    ):
        raise DeliveryValidationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise DeliveryValidationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise DeliveryValidationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise DeliveryValidationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise DeliveryValidationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise DeliveryValidationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not _is_nonneg_int(summary[key]):
                raise DeliveryValidationError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise DeliveryValidationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise DeliveryValidationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise DeliveryValidationError("report cleanup invalid")
    if report["status"] != ("ok" if all_passed and cleanup["workspace_removed"] else "failed"):
        raise DeliveryValidationError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    if (
        "/" in serialized
        or "\\" in serialized
        or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(
            token in serialized
            for token in (
                "owner-alpha",
                "principal-alpha",
                "character-alpha",
                "note-",
                "key-d23",
                "Sender Note",
                "SELECT ",
                "sqlite",
            )
        )
    ):
        raise DeliveryValidationError("report contains raw content or path")


def _failure_report(exc: BaseException) -> dict[str, Any]:
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": "failed",
        "scenarios": {name: _scenario_failure(name) for name in SCENARIO_NAMES},
        "redaction_policy": REDACTION_POLICY,
        "cleanup": {
            "workspace_removed": False,
            "cleanup_scope": "current_drill_workspaces_only",
        },
        "duration_ms": 0.0,
        "limits": list(FIXED_LIMITS),
    }


def run_outbox_inbox_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("receiver_dedup_conflict_and_concurrent_delivery", _scenario_receiver_dedup),
        ("delivery_receipt_loss_unknown_and_reconcile", _scenario_receipt_loss),
        ("safe_retry_interrupt_and_unknown_no_replay", _scenario_safe_retry_unknown),
    ):
        try:
            scenarios[name] = func(owned_workspaces=owned_workspaces)
        except Exception:
            scenarios[name] = _scenario_failure(name)
    workspace_removed = bool(owned_workspaces) and all(
        not os.path.lexists(path) for path in owned_workspaces
    )
    cleanup = {
        "workspace_removed": workspace_removed,
        "cleanup_scope": "current_drill_workspaces_only",
    }
    status = (
        "ok"
        if all(scenarios[name]["passed"] is True for name in SCENARIO_NAMES)
        and workspace_removed
        else "failed"
    )
    report = {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": status,
        "scenarios": scenarios,
        "redaction_policy": REDACTION_POLICY,
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": list(FIXED_LIMITS),
    }
    validate_outbox_inbox_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_outbox_inbox_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


class CliUsageError(Exception):
    """CLI 参数错误（不回显原始参数）。"""


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D23 合成 Outbox/Inbox 交接与未知对账演练；仅自建工作区/受控连接，"
            "无外部路径/命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D23 Outbox/Inbox JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D23 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except CliUsageError:
        report = _failure_report(CliUsageError("invalid arguments"))
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    if args.command == "test":
        if getattr(args, "json", False):
            return cd.run_unittest_cli(
                HERE,
                "test_outbox_inbox_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_outbox_inbox_drill()
    except Exception:
        report = _failure_report(RuntimeError("drill"))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())

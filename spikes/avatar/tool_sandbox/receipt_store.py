"""Bounded, on-demand SQLite receipt ledger isolated from core.sqlite."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import sqlite3
import stat
import time
from typing import Any

from .json_strict import decode_strict_json, encode_strict_json

_IDENTITY_DOMAIN = b"tools-runtime/core-contract/v1\x00"
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "timed_out", "cancelled", "outcome_unknown"})


class ReceiptStoreError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def derive_invocation_key(owner_id: str, character_id: str, operation: str, tool_call_id: str) -> str:
    h = hashlib.sha256(_IDENTITY_DOMAIN)
    for part in (owner_id, character_id, operation, tool_call_id):
        encoded = part.encode("utf-8")
        h.update(len(encoded).to_bytes(4, "big") + encoded)
    return h.hexdigest()


@dataclass(frozen=True)
class ToolReceipt:
    invocation_key: str
    owner_id: str
    character_id: str
    operation: str
    tool_call_id: str
    tool_id: str
    status: str
    result: Any | None
    error_code: str | None
    replayed: bool = False


class BoundedReceiptStore:
    """Zero-daemon sidecar SQLite ledger capped by PRAGMA max_page_count."""

    def __init__(
        self,
        db_path: Path,
        *,
        max_pages: int = 64,
        max_entries: int = 128,
    ) -> None:
        if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not (8 <= max_pages <= 2048):
            raise ValueError("max_pages must be an integer in [8, 2048]")
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or not (1 <= max_entries <= 4096):
            raise ValueError("max_entries must be an integer in [1, 4096]")
        self.db_path = Path(db_path)
        self.max_pages = max_pages
        self.max_entries = max_entries
        self._ensure_initialized()

    def _verify_paths(self) -> None:
        parent = self.db_path.parent
        if parent.is_symlink():
            raise ReceiptStoreError("STORE_UNTRUSTED", "Receipt directory must not be a symlink.")
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or (info.st_mode & 0o077):
            raise ReceiptStoreError("STORE_UNTRUSTED", "Unsafe receipt directory permissions or owner.")
        if os.path.lexists(self.db_path):
            finfo = self.db_path.lstat()
            if not stat.S_ISREG(finfo.st_mode) or finfo.st_uid != os.getuid() or (finfo.st_mode & 0o077):
                raise ReceiptStoreError("STORE_UNTRUSTED", "Unsafe receipt database file.")

    def _connect(self) -> sqlite3.Connection:
        self._verify_paths()
        existed = self.db_path.exists()
        conn = sqlite3.connect(str(self.db_path), timeout=1.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            if not existed:
                os.chmod(self.db_path, 0o600)
                conn.execute("PRAGMA page_size = 4096")
            mode = conn.execute("PRAGMA journal_mode = DELETE").fetchone()[0]
            if str(mode).lower() != "delete":
                raise ReceiptStoreError("STORE_UNTRUSTED", "Unexpected journal mode.")
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute(f"PRAGMA max_page_count = {self.max_pages}")
            return conn
        except Exception:
            conn.close()
            raise

    def _ensure_initialized(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tool_receipts (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    invocation_key TEXT NOT NULL UNIQUE,
                    owner_id TEXT NOT NULL,
                    character_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    tool_call_id TEXT NOT NULL,
                    tool_id TEXT NOT NULL,
                    args_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (
                        status IN ('running', 'succeeded', 'failed', 'timed_out', 'cancelled', 'outcome_unknown')
                    ),
                    result_json TEXT,
                    error_code TEXT,
                    created_at_ms INTEGER NOT NULL,
                    finished_at_ms INTEGER
                )
                """
            )
            conn.execute("COMMIT")

    def reconcile_interrupted(self) -> int:
        """Mark leftover running rows from crashed runs as outcome_unknown (fail-closed)."""
        now_ms = int(time.time() * 1000)
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """
                UPDATE tool_receipts
                   SET status = 'outcome_unknown',
                       error_code = 'OUTCOME_UNKNOWN',
                       finished_at_ms = ?
                 WHERE status = 'running'
                """,
                (now_ms,),
            )
            conn.execute("COMMIT")
            return int(cur.rowcount)

    def claim_or_replay(
        self,
        *,
        owner_id: str,
        character_id: str,
        operation: str,
        tool_call_id: str,
        tool_id: str,
        args_sha256: str,
    ) -> tuple[str, ToolReceipt | None]:
        key = derive_invocation_key(owner_id, character_id, operation, tool_call_id)
        now_ms = int(time.time() * 1000)
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM tool_receipts WHERE invocation_key = ?",
                    (key,),
                ).fetchone()
                if row is not None:
                    if row["tool_id"] != tool_id or row["args_sha256"] != args_sha256:
                        conn.execute("ROLLBACK")
                        raise ReceiptStoreError(
                            "IDEMPOTENCY_CONFLICT",
                            "Existing invocation key bound to different tool or arguments.",
                        )
                    if row["status"] == "running":
                        conn.execute("ROLLBACK")
                        raise ReceiptStoreError("IN_FLIGHT", "Invocation is already running.")
                    if row["status"] == "outcome_unknown":
                        conn.execute("ROLLBACK")
                        raise ReceiptStoreError("OUTCOME_UNKNOWN", "Prior crashed execution has unknown outcome.")
                    result = decode_strict_json(row["result_json"]) if row["result_json"] is not None else None
                    conn.execute("COMMIT")
                    return key, ToolReceipt(
                        invocation_key=key,
                        owner_id=owner_id,
                        character_id=character_id,
                        operation=operation,
                        tool_call_id=tool_call_id,
                        tool_id=tool_id,
                        status=row["status"],
                        result=result,
                        error_code=row["error_code"],
                        replayed=True,
                    )

                self._evict_overflow_locked(conn)
                self._insert_claim_with_quota_eviction(
                    conn,
                    key=key,
                    owner_id=owner_id,
                    character_id=character_id,
                    operation=operation,
                    tool_call_id=tool_call_id,
                    tool_id=tool_id,
                    args_sha256=args_sha256,
                    now_ms=now_ms,
                )
                conn.execute("COMMIT")
                return key, None
            except ReceiptStoreError:
                raise
            except sqlite3.OperationalError as exc:
                conn.execute("ROLLBACK")
                if "full" in str(exc).lower():
                    raise ReceiptStoreError("STORAGE_CAPACITY", "Receipt quota exhausted.") from exc
                raise ReceiptStoreError("STORAGE_UNAVAILABLE", "SQLite operational failure.") from exc

    def _evict_overflow_locked(self, conn: sqlite3.Connection) -> None:
        total = conn.execute("SELECT count(*) FROM tool_receipts").fetchone()[0]
        excess = (total + 1) - self.max_entries
        if excess > 0:
            conn.execute(
                """
                DELETE FROM tool_receipts
                 WHERE seq IN (
                     SELECT seq FROM tool_receipts
                      WHERE status IN ('succeeded', 'failed', 'timed_out', 'cancelled')
                      ORDER BY seq ASC
                      LIMIT ?
                 )
                """,
                (excess,),
            )

    def _insert_claim_with_quota_eviction(
        self,
        conn: sqlite3.Connection,
        *,
        key: str,
        owner_id: str,
        character_id: str,
        operation: str,
        tool_call_id: str,
        tool_id: str,
        args_sha256: str,
        now_ms: int,
    ) -> None:
        while True:
            total = conn.execute("SELECT count(*) FROM tool_receipts").fetchone()[0]
            if total >= self.max_entries:
                raise ReceiptStoreError("STORAGE_CAPACITY", "Active non-evictable receipts reached max_entries.")
            try:
                conn.execute(
                    """
                    INSERT INTO tool_receipts (
                        invocation_key, owner_id, character_id, operation,
                        tool_call_id, tool_id, args_sha256, status, created_at_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'running', ?)
                    """,
                    (key, owner_id, character_id, operation, tool_call_id, tool_id, args_sha256, now_ms),
                )
                return
            except sqlite3.OperationalError as exc:
                if "full" not in str(exc).lower():
                    raise
                deleted = conn.execute(
                    """
                    DELETE FROM tool_receipts
                     WHERE seq IN (
                         SELECT seq FROM tool_receipts
                          WHERE status IN ('succeeded', 'failed', 'timed_out', 'cancelled')
                          ORDER BY seq ASC
                          LIMIT 4
                     )
                    """
                ).rowcount
                if not deleted:
                    raise ReceiptStoreError("STORAGE_CAPACITY", "Receipt page quota exhausted.") from exc

    def settle(
        self,
        invocation_key: str,
        *,
        status: str,
        result: Any | None = None,
        error_code: str | None = None,
    ) -> None:
        if status not in TERMINAL_STATUSES:
            raise ValueError(f"Invalid terminal status: {status}")
        result_json = encode_strict_json(result).decode("ascii") if result is not None else None
        now_ms = int(time.time() * 1000)
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    UPDATE tool_receipts
                       SET status = ?, result_json = ?, error_code = ?, finished_at_ms = ?
                     WHERE invocation_key = ?
                    """,
                    (status, result_json, error_code, now_ms, invocation_key),
                )
                conn.execute("COMMIT")
            except sqlite3.OperationalError as exc:
                conn.execute("ROLLBACK")
                if "full" not in str(exc).lower():
                    raise ReceiptStoreError("STORAGE_UNAVAILABLE", "Failed to settle receipt.") from exc
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE tool_receipts
                       SET status = 'failed', result_json = NULL, error_code = 'STORAGE_CAPACITY', finished_at_ms = ?
                     WHERE invocation_key = ?
                    """,
                    (now_ms, invocation_key),
                )
                conn.execute("COMMIT")
                raise ReceiptStoreError("STORAGE_CAPACITY", "Result exceeded SQLite page quota.") from exc

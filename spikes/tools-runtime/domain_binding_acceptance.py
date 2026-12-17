#!/usr/bin/env python3
"""Independent synthetic acceptance CLI for trusted persistent domain binding.

Runs local-only synthetic fixtures under a private 0700 directory inside this
worktree directory and removes it on exit.  The evidence JSON contains only
sanitized states, booleans, counts, synthetic process ids/exit codes and
check results: no local paths, request ids, tool ids, fingerprints, domain
identifiers, instance identifiers, peer digests, credentials or result data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TOOL_ID = "domain.tool"
PERMISSION = "domain.run"
CORE_SCOPE = "domain-scope"
CORE_OP = "domain-op"
PAGE_SIZE = 1024
CRASH_EXIT = 77


def _fingerprint(value: int = 1) -> str:
    canonical = json.dumps(
        {"value": value},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _file_sha(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, data: Any) -> None:
    abs_path = os.path.abspath(str(path))
    parent = os.path.dirname(abs_path) or "."
    os.makedirs(parent, exist_ok=True)
    payload = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    fd, tmp_path = tempfile.mkstemp(
        prefix="." + os.path.basename(abs_path) + ".",
        suffix=".tmp",
        dir=parent,
    )
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, abs_path)
        tmp_path = ""
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"ready")
        handle.flush()
        os.fsync(handle.fileno())


def _wait_for(path: Path, timeout_s: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.005)
    return path.exists()


def _append_effect(path: Path, value: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"pid": os.getpid(), "value": value}, sort_keys=True)
    fd = os.open(
        str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
    )
    try:
        os.write(fd, (line + "\n").encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def _effect_count(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open("rb") as handle:
        return sum(1 for _ in handle)


def _raw_rows(path: str | Path, table: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                f"SELECT * FROM {table} ORDER BY request_id"
            ).fetchall()
        ]
    finally:
        conn.close()


def _user_version(path: str | Path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return int(
            conn.execute("PRAGMA user_version").fetchone()[0]
        )
    finally:
        conn.close()


def _raw_domain_row(path: str | Path) -> tuple[Any, ...] | None:
    try:
        conn = sqlite3.connect(str(path))
        try:
            return conn.execute(
                "SELECT singleton, role, domain_id, state, "
                "binding_version, instance_id, peer_instance_digest "
                "FROM runtime_domain_binding"
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _domain_row_count(path: str | Path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM runtime_domain_binding"
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _has_domain_table(path: str | Path) -> bool:
    if not os.path.exists(path):
        return False
    conn = sqlite3.connect(str(path))
    try:
        return (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='runtime_domain_binding'"
            ).fetchone()
            is not None
        )
    finally:
        conn.close()


def _child(args: list[str]) -> int:
    import tools_runtime as tr
    import tools_runtime.domain_binding as db

    mode = args[0]
    if mode == "pair_crash":
        host_path, cold_path, stage, _ = args[1:5]
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        original = getattr(db, stage)

        def crash_after(*a: Any, **kw: Any) -> Any:
            result = original(*a, **kw)
            os._exit(CRASH_EXIT)
            return result

        setattr(db, stage, crash_after)
        tr.pair_runtime_domains(host, cold)
        cold.close()
        return 9

    if mode == "pair_worker":
        host_path, cold_path, barrier_path, result_path = args[1:5]
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        if not _wait_for(Path(barrier_path), 8.0):
            cold.close()
            return 4
        report = tr.pair_runtime_domains(host, cold)
        cold.close()
        _write_json(
            Path(result_path),
            {
                "status": report.get("status"),
                "action": report.get("action"),
                "error_code": report.get("error_code"),
                "busy": report.get("busy"),
                "applied": report.get("applied"),
                "binding": (
                    report.get("domain_binding") or {}
                ).get("status"),
            },
        )
        return 0

    if mode == "runtime_child":
        (
            host_path,
            cold_path,
            request_id,
            value,
            effect_path,
            result_path,
        ) = args[1:7]
        value_int = int(value)
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value_arg = int(arguments["value"])
            _append_effect(Path(effect_path), value_arg)
            return {"value": value_arg}

        runtime = tr.ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "domain-child-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic domain binding tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("domain-child-plugin")
        auth = tr.Authorization.of(PERMISSION)
        receipt = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": value_int}
            ),
            auth,
        )
        query = runtime.query_receipt(request_id, TOOL_ID, auth)
        inspect = tr.inspect_runtime_domain(host, cold)
        cold_stats = cold.stats()
        cold.close()
        _write_json(
            Path(result_path),
            {
                "status": receipt.status,
                "code": receipt.code,
                "query_state": query.state,
                "query_code": query.code,
                "effects": _effect_count(Path(effect_path)),
                "binding": inspect.get("status"),
                "domain_bound": bool(
                    (cold_stats.get("domain_binding") or {}).get(
                        "bound"
                    )
                ),
            },
        )
        return 0

    if mode == "hold_claim":
        (
            cold_path,
            request_id,
            ready_path,
            release_path,
        ) = args[1:5]
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        claim = cold.claim_reliable(
            request_id=request_id,
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        if claim.kind != "claimed":
            cold.close()
            return 8
        _touch(Path(ready_path))
        if not _wait_for(Path(release_path), 12.0):
            cold.close()
            return 4
        cold.close()
        return 0

    if mode == "crash_dual":
        (
            host_path,
            cold_path,
            request_id,
            effect_path,
            result_path,
            crash_step,
        ) = args[1:7]
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )

        def hook(step: str, rid: str) -> None:
            if step == crash_step:
                os._exit(CRASH_EXIT)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_effect(Path(effect_path), 1)
            return {"value": 1}

        runtime = tr.ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
            reliable_step_hook=hook,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "domain-crash-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic domain crash tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("domain-crash-plugin")
        receipt = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 1}
            ),
            tr.Authorization.of(PERMISSION),
        )
        cold.close()
        _write_json(
            Path(result_path),
            {
                "crash_not_triggered": True,
                "status": receipt.status,
                "code": receipt.code,
            },
        )
        return 9

    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Synthetic acceptance runner for trusted persistent domain "
            "binding of reliable dual SQLite stores."
        )
    )
    parser.add_argument(
        "--output",
        required=True,
        help="JSON evidence output path (must be a file path).",
    )
    parser.add_argument(
        "--child-timeout",
        type=float,
        default=15.0,
        help="Per-child timeout in seconds (default: 15).",
    )
    return parser


def _atomic_copy_replace(source: Path, target: Path) -> None:
    staging = Path(str(target) + ".replace-stage")
    try:
        shutil.copy2(source, staging)
        os.replace(staging, target)
    finally:
        try:
            if staging.exists():
                staging.unlink()
        except OSError:
            pass


def run_acceptance(args: argparse.Namespace) -> int:
    import tools_runtime as tr

    output_path = Path(os.path.abspath(args.output))
    temp_root = Path(
        tempfile.mkdtemp(prefix=".db-accept-", dir=str(ROOT))
    )
    os.chmod(temp_root, 0o700)
    checks: list[dict[str, Any]] = []
    failed_checks: list[str] = []
    phases: dict[str, Any] = {}
    children: list[dict[str, Any]] = []
    cleanup_errors: list[str] = []
    stores_to_close: list[Any] = []
    runtimes_to_close: list[Any] = []
    managers_to_close: list[Any] = []
    services_to_close: list[Any] = []
    cores_to_close: list[Any] = []
    temp_removed = False
    started = time.monotonic()
    current_phase = "startup"

    def check(
        condition: bool,
        name: str,
        detail: Any = None,
    ) -> bool:
        ok = bool(condition)
        checks.append(
            {
                "name": name,
                "ok": ok,
                "detail": (
                    detail if isinstance(detail, (dict, list, str, int, float, bool, type(None))) else repr(detail)
                ),
            }
        )
        if not ok:
            failed_checks.append(name)
        return ok

    def make_pair(
        name: str,
        *,
        cold_pages: int = 128,
        bind: bool = True,
        allow_legacy: bool = False,
    ) -> tuple[Any, Any]:
        host = tr.SqliteStore(
            str(temp_root / f"{name}-host.sqlite3"),
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=5.0,
        )
        cold = tr.SqliteHistoryStore(
            str(temp_root / f"{name}-cold.sqlite3"),
            page_size=PAGE_SIZE,
            max_pages=cold_pages,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=5.0,
        )
        stores_to_close.append(cold)
        if bind:
            report = tr.pair_runtime_domains(
                host, cold, allow_legacy=allow_legacy
            )
            if report.get("status") != "ok":
                raise AssertionError(
                    f"pair binding failed: {report!r}"
                )
        return host, cold

    def runtime_for(
        host: Any,
        cold: Any,
        effect_path: Path,
    ) -> Any:
        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            _append_effect(effect_path, value)
            return {"value": value}

        runtime = tr.ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        runtimes_to_close.append(runtime)
        runtime.register_plugin(
            tr.PluginSpec(
                f"domain-plugin-{len(runtimes_to_close)}",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic domain tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin(
            f"domain-plugin-{len(runtimes_to_close)}"
        )
        return runtime

    def claim_host(
        host: Any,
        rid: str,
        *,
        fp: str | None = None,
        ownership: str = "unmanaged",
        terminal: bool = True,
        outcome: str = "OK",
    ) -> None:
        fingerprint = fp or _fingerprint()
        claimed = host.claim(
            rid, TOOL_ID, fingerprint, ownership=ownership
        )
        assert claimed.kind == "claimed", claimed
        if terminal:
            host.finish_terminal(
                rid,
                TOOL_ID,
                fingerprint,
                outcome,
                ownership=ownership,
            )

    def claim_cold(
        cold: Any,
        rid: str,
        *,
        fp: str | None = None,
        ownership: str = "unmanaged",
        release: bool = True,
    ) -> bytes | None:
        fingerprint = fp or _fingerprint()
        result = cold.claim_reliable(
            request_id=rid,
            tool_id=TOOL_ID,
            fingerprint=fingerprint,
            ownership=ownership,
            manager_binding=(b"m" * 32 if ownership == "managed" else None),
            grant_binding=(b"g" * 32 if ownership == "managed" else None),
            required_permissions=(
                frozenset({PERMISSION})
                if ownership == "managed"
                else None
            ),
            source=("manager" if ownership == "managed" else "runtime"),
        )
        assert result.kind == "claimed", result
        token = result.claim_token
        if release and token is not None:
            cold.release_claim_guard(rid, token)
            return None
        return token

    def spawn(
        name: str,
        child_args: list[str],
        *,
        result_file: Path | None = None,
        expect_exit: int = 0,
    ) -> tuple[int, dict[str, Any] | None]:
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-W",
                "error::ResourceWarning",
                str(ROOT / "domain_binding_acceptance.py"),
                "--__child",
                *child_args,
            ],
            cwd=str(ROOT),
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            stdout, stderr = proc.communicate(
                timeout=float(args.child_timeout)
            )
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate()
        data = None
        if result_file is not None and result_file.exists():
            try:
                data = json.loads(
                    result_file.read_text(encoding="utf-8")
                )
            except Exception:
                data = None
        children.append(
            {
                "name": name,
                "pid": int(proc.pid),
                "exit_code": int(proc.returncode),
            }
        )
        check(
            proc.returncode == expect_exit,
            f"child.{name}.exit_code",
            {
                "exit_code": proc.returncode,
                "expected": expect_exit,
                "stderr_tail": (stderr or "")
                .replace(str(temp_root), "<temp>")[-160:],
            },
        )
        return int(proc.returncode), data

    def dir_snapshot() -> dict[str, tuple[int, str]]:
        result: dict[str, tuple[int, str]] = {}
        for dirpath, dirnames, filenames in os.walk(temp_root):
            dirnames.sort()
            for filename in sorted(filenames):
                full = os.path.join(dirpath, filename)
                rel = os.path.relpath(full, temp_root)
                result[rel] = (
                    os.path.getsize(full),
                    _file_sha(full),
                )
        return result

    def safe_report(report: dict[str, Any]) -> bool:
        secrets: list[str] = []
        for path in temp_root.rglob("*.sqlite3"):
            row = _raw_domain_row(path)
            if row is not None:
                for value in row:
                    if isinstance(value, bytes):
                        secrets.append(value.hex())
        rendered = json.dumps(report, sort_keys=True)
        return not any(
            secret and secret in rendered for secret in secrets
        )

    try:
        # ------------------------------------------------------------------
        # Phase 1: new database initialization and automatic new-pair bind.
        # ------------------------------------------------------------------
        current_phase = "new_initialization"
        host, cold = make_pair(
            "phase1", bind=False
        )
        initial = tr.inspect_runtime_domain(host, cold)
        check(
            initial.get("status") == "unbound"
            and initial.get("active") is False
            and initial.get("host_exists") is False
            and initial.get("history_exists") is True,
            "new.inspect_unbound_empty",
            {
                "status": initial.get("status"),
                "host_exists": initial.get("host_exists"),
                "history_exists": initial.get("history_exists"),
            },
        )
        effect_path = temp_root / "phase1.effects"
        runtime = runtime_for(host, cold, effect_path)
        auth = tr.Authorization.of(PERMISSION)
        first = runtime.invoke(
            tr.ToolRequest("phase1-1", TOOL_ID, {"value": 1}),
            auth,
        )
        active = tr.inspect_runtime_domain(host, cold)
        stats1 = cold.stats()
        host_row1 = host.lookup_invocation("phase1-1")
        check(
            (first.status, first.code) == ("ok", "OK")
            and _effect_count(effect_path) == 1
            and active.get("status") == "active"
            and active.get("roles_ok") is True
            and active.get("peer_match") is True
            and (stats1.get("domain_binding") or {}).get("bound")
            is True
            and (stats1.get("domain_binding") or {}).get("state")
            == "active"
            and host_row1 is not None
            and (host_row1.phase, host_row1.outcome_code)
            == ("terminal", "OK")
            and cold.lookup_reliable_status("phase1-1")
            == "terminal_summary",
            "new.runtime_auto_bind_exec_once",
            {
                "status": first.status,
                "code": first.code,
                "effects": _effect_count(effect_path),
                "binding": active.get("status"),
            },
        )
        duplicate = runtime.invoke(
            tr.ToolRequest("phase1-1", TOOL_ID, {"value": 1}),
            auth,
        )
        check(
            duplicate.code == "OK"
            and _effect_count(effect_path) == 1,
            "new.duplicate_no_reexecution",
            {
                "code": duplicate.code,
                "effects": _effect_count(effect_path),
            },
        )
        host_before = _file_sha(host.path)
        cold_before = _file_sha(cold.path)
        idem = tr.pair_runtime_domains(host, cold)
        check(
            idem.get("status") == "ok"
            and idem.get("action") == "already_bound"
            and idem.get("applied") is False
            and _file_sha(host.path) == host_before
            and _file_sha(cold.path) == cold_before,
            "new.pair_idempotent_no_write",
            {
                "status": idem.get("status"),
                "action": idem.get("action"),
            },
        )
        reports_blob = json.dumps(
            {
                "inspect": active,
                "pair": idem,
                "reconcile": tr.reconcile_dual_stores(
                    host, cold, request_ids=["phase1-1"]
                ),
            },
            sort_keys=True,
        )
        raw_rows = (
            _raw_domain_row(host.path),
            _raw_domain_row(cold.path),
        )
        secret_hexes = [
            value.hex()
            for row in raw_rows
            if row is not None
            for value in row
            if isinstance(value, bytes)
        ]
        check(
            not any(secret in reports_blob for secret in secret_hexes)
            and "phase1-1" not in json.dumps(
                {"inspect": active, "pair": idem}, sort_keys=True
            )
            and str(temp_root) not in reports_blob,
            "new.reports_sanitized",
            {"secret_fields_checked": len(secret_hexes)},
        )
        phases["new_initialization"] = {
            "binding": active.get("status"),
            "effects": _effect_count(effect_path),
            "idempotent_action": idem.get("action"),
        }

        # ------------------------------------------------------------------
        # Phase 2: same content in different domains and cross-domain reject.
        # ------------------------------------------------------------------
        current_phase = "same_content_diff_domain"
        ha, ca = make_pair("phase2-a")
        hb, cb = make_pair("phase2-b")
        fp_same = _fingerprint(2)
        for h, c in ((ha, ca), (hb, cb)):
            claim_host(h, "same-content-row", fp=fp_same)
            claim_cold(c, "same-content-row", fp=fp_same)
        dom_a = _raw_domain_row(ha.path)
        dom_b = _raw_domain_row(hb.path)
        check(
            dom_a is not None
            and dom_b is not None
            and dom_a[2] != dom_b[2],
            "cross.distinct_domains_same_content",
            {"distinct_domains": bool(dom_a and dom_b and dom_a[2] != dom_b[2])},
        )
        lock_a = Path(ca.path + ".reliable.lock")
        if lock_a.exists():
            lock_a.unlink()
        ha_before = _file_sha(ha.path)
        ca_before = _file_sha(ca.path)
        cross_preview = tr.reconcile_dual_stores(
            ha, cb, request_ids=["same-content-row"]
        )
        check(
            cross_preview.get("status") == "blocked"
            and cross_preview.get("error_code") == "STORE_UNTRUSTED"
            and cross_preview.get("domain_binding", {}).get("status")
            == "mismatch"
            and cross_preview.get("counts", {}).get("repaired") == 0
            and not Path(ca.path + ".reliable.lock").exists()
            and _file_sha(ha.path) == ha_before
            and _file_sha(ca.path) == ca_before,
            "cross.preview_blocked_zero_mutation",
            {
                "status": cross_preview.get("status"),
                "binding": cross_preview.get("domain_binding", {}).get("status"),
            },
        )
        cb_before_apply = _file_sha(cb.path)
        cb_rows_before = _raw_rows(cb.path, "cold_history")
        cross_apply = tr.reconcile_dual_stores(
            ha, cb, apply=True, request_ids=["same-content-row"]
        )
        check(
            cross_apply.get("status") == "blocked"
            and cross_apply.get("error_code") == "STORE_UNTRUSTED"
            and cross_apply.get("applied") is False
            and cross_apply.get("counts", {}).get("repaired") == 0
            and _file_sha(ha.path) == ha_before
            and _file_sha(cb.path) == cb_before_apply
            and _raw_rows(cb.path, "cold_history") == cb_rows_before,
            "cross.apply_blocked_zero_repair",
            {
                "status": cross_apply.get("status"),
                "repaired": cross_apply.get("counts", {}).get("repaired"),
            },
        )
        # Runtime and manager cross-domain rejection before side effects.
        effects_cross = temp_root / "phase2-cross.effects"
        rt_cross = runtime_for(ha, cb, effects_cross)
        cross_invoke = rt_cross.invoke(
            tr.ToolRequest(
                "cross-domain-new", TOOL_ID, {"value": 7}
            ),
            auth,
        )
        check(
            cross_invoke.status == "storage_error"
            and cross_invoke.code == "STORE_UNTRUSTED"
            and _effect_count(effects_cross) == 0
            and _raw_rows(ha.path, "tool_requests")
            == _raw_rows(ha.path, "tool_requests"),
            "cross.runtime_invoke_rejected_zero_effect",
            {
                "status": cross_invoke.status,
                "code": cross_invoke.code,
                "effects": _effect_count(effects_cross),
            },
        )
        manager_cross = tr.AsyncTaskManager(
            rt_cross,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            history_store=cb,
            history_keep_terminal=0,
        )
        managers_to_close.append(manager_cross)
        cross_managed = manager_cross.submit_task(
            tr.ToolRequest(
                "cross-managed", TOOL_ID, {"value": 8}
            ),
            auth,
        )
        check(
            cross_managed.state == "storage_error"
            and cross_managed.code == "STORE_UNTRUSTED"
            and cross_managed.accepted is False
            and _effect_count(effects_cross) == 0
            and manager_cross.query_task(
                "cross-managed", TOOL_ID, auth
            ).code
            == "STORE_UNTRUSTED",
            "cross.manager_rejected_zero_effect",
            {
                "state": cross_managed.state,
                "code": cross_managed.code,
                "effects": _effect_count(effects_cross),
            },
        )
        # Preview is read-only and the paired same-domain apply is exact.
        if lock_a.exists():
            lock_a.unlink()
        ha_preview_before = _file_sha(ha.path)
        ca_preview_before = _file_sha(ca.path)
        good_preview = tr.reconcile_dual_stores(
            ha, ca, request_ids=["same-content-row"]
        )
        check(
            good_preview.get("status") == "ok"
            and good_preview.get("read_only") is True
            and good_preview.get("counts", {}).get("repairable") == 1
            and not Path(ca.path + ".reliable.lock").exists()
            and _file_sha(ha.path) == ha_preview_before
            and _file_sha(ca.path) == ca_preview_before,
            "same.preview_repairable_readonly_no_lock",
            {
                "status": good_preview.get("status"),
                "repairable": good_preview.get("counts", {}).get("repairable"),
            },
        )
        good_apply = tr.reconcile_dual_stores(
            ha, ca, apply=True, request_ids=["same-content-row"]
        )
        good_apply2 = tr.reconcile_dual_stores(
            ha, ca, apply=True, request_ids=["same-content-row"]
        )
        check(
            good_apply.get("status") == "ok"
            and good_apply.get("applied") is True
            and good_apply.get("counts", {}).get("repaired") == 1
            and good_apply2.get("applied") is False
            and good_apply2.get("counts", {}).get("consistent") == 1
            and ca.lookup_reliable_status("same-content-row")
            == "terminal_summary",
            "same.apply_repaired_idempotent",
            {
                "first_repaired": good_apply.get("counts", {}).get("repaired"),
                "second_consistent": good_apply2.get("counts", {}).get("consistent"),
            },
        )
        # Populated unbound identical stores require explicit legacy flag.
        hpc, cpc = make_pair("phase2-pop", bind=False)
        claim_host(hpc, "pop-row", fp=fp_same)
        claim_cold(cpc, "pop-row", fp=fp_same)
        hpc_before = _file_sha(hpc.path)
        cpc_before = _file_sha(cpc.path)
        pop_blocked = tr.pair_runtime_domains(hpc, cpc)
        check(
            pop_blocked.get("status") == "blocked"
            and pop_blocked.get("error_code") == "STORE_UNTRUSTED"
            and pop_blocked.get("applied") is False
            and _file_sha(hpc.path) == hpc_before
            and _file_sha(cpc.path) == cpc_before
            and not _has_domain_table(hpc.path)
            and not _has_domain_table(cpc.path),
            "legacy.populated_requires_explicit_migration",
            {
                "status": pop_blocked.get("status"),
                "errors": pop_blocked.get("errors"),
            },
        )
        pop_ok = tr.pair_runtime_domains(
            hpc, cpc, allow_legacy=True
        )
        check(
            pop_ok.get("status") == "ok"
            and pop_ok.get("domain_binding", {}).get("active") is True
            and _raw_rows(hpc.path, "tool_requests")
            == _raw_rows(hpc.path, "tool_requests")
            and cpc.lookup_reliable_status("pop-row") == "claimed",
            "legacy.explicit_pair_preserves_rows",
            {"action": pop_ok.get("action")},
        )
        phases["same_content_diff_domain"] = {
            "cross_preview": cross_preview.get("domain_binding", {}).get("status"),
            "cross_apply_status": cross_apply.get("status"),
            "same_repaired": good_apply.get("counts", {}).get("repaired"),
            "legacy_blocked": pop_blocked.get("error_code"),
        }

        # ------------------------------------------------------------------
        # Phase 3: old v1/v2 compatibility and explicit safe migration.
        # ------------------------------------------------------------------
        current_phase = "legacy_migration"
        h_v2, c_v2 = make_pair(
            "phase3-v2", bind=False
        )
        claim_host(h_v2, "v2-consistent", fp=_fingerprint(3))
        # make consistent terminal cold row for v2 compatibility preview
        c_v2.insert(
            tr.ColdHistoryRecord(
                request_id="v2-consistent",
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(3),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                receipt_status="terminal_summary",
                receipt_code="OK",
                receipt_message=(
                    "Terminal summary after result reclamation; "
                    "result body is not stored."
                ),
                reclaimed=True,
                cancel_requested=False,
                completed_seq=None,
                source="runtime",
            )
        )
        v2_block = tr.reconcile_dual_stores(
            h_v2, c_v2, request_ids=["v2-consistent"]
        )
        h_v2_before = _file_sha(h_v2.path)
        c_v2_before = _file_sha(c_v2.path)
        check(
            v2_block.get("status") == "blocked"
            and v2_block.get("error_code") == "STORE_UNTRUSTED"
            and v2_block.get("counts", {}).get("repaired") == 0
            and _file_sha(h_v2.path) == h_v2_before
            and _file_sha(c_v2.path) == c_v2_before
            and not _has_domain_table(h_v2.path)
            and not _has_domain_table(c_v2.path),
            "legacy.v2_unbound_blocked_zero_mutation",
            {
                "status": v2_block.get("status"),
                "binding": v2_block.get("domain_binding", {}).get("status"),
            },
        )
        v2_bind = tr.pair_runtime_domains(
            h_v2, c_v2, allow_legacy=True
        )
        check(
            v2_bind.get("status") == "ok"
            and c_v2.schema_version == 2
            and tr.inspect_runtime_domain(h_v2, c_v2).get("active")
            is True
            and c_v2.lookup_reliable_status("v2-consistent")
            == "terminal_summary",
            "legacy.v2_explicit_bind_preserves_schema_and_rows",
            {
                "action": v2_bind.get("action"),
                "schema": c_v2.schema_version,
            },
        )
        # Old v1 host + v1 cold pair: explicit binding preserves v1 schema.
        v1_host_path = temp_root / "phase3-v1-host.sqlite3"
        v1_cold_path = temp_root / "phase3-v1-cold.sqlite3"
        from tools_runtime.store import _TABLE_DDL_V1

        raw = sqlite3.connect(str(v1_host_path))
        try:
            raw.execute(_TABLE_DDL_V1)
            raw.execute("PRAGMA user_version = 1")
            raw.execute(
                "INSERT INTO tool_requests "
                "(request_id, tool_id, fingerprint, phase, outcome_code) "
                "VALUES ('v1-host', ?, ?, 'terminal', 'OK')",
                (TOOL_ID, _fingerprint(4)),
            )
            raw.commit()
        finally:
            raw.close()
        h_v1 = tr.SqliteStore(str(v1_host_path))
        c_v1 = tr.SqliteHistoryStore(
            str(v1_cold_path),
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=False,
            busy_timeout_s=5.0,
        )
        stores_to_close.append(c_v1)
        c_v1.insert(
            tr.ColdHistoryRecord(
                request_id="v1-cold",
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(4),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                receipt_status="terminal_summary",
                receipt_code="OK",
                receipt_message=(
                    "Terminal summary after result reclamation; "
                    "result body is not stored."
                ),
                reclaimed=True,
                cancel_requested=False,
                completed_seq=None,
                source="runtime",
            )
        )
        v1_bind = tr.pair_runtime_domains(
            h_v1, c_v1, allow_legacy=True
        )
        v1_preview = tr.reconcile_dual_stores(
            h_v1, c_v1, request_ids=["v1-host", "v1-cold"]
        )
        v1_apply = tr.reconcile_dual_stores(
            h_v1, c_v1, apply=True, request_ids=["v1-host", "v1-cold"]
        )
        check(
            v1_bind.get("status") == "ok"
            and c_v1.schema_version == 1
            and _user_version(v1_host_path) == 1
            and v1_preview.get("status") == "ok"
            and v1_preview.get("counts", {})
            .get("skipped", {})
            .get("legacy_host_entry", 0)
            >= 1
            and v1_apply.get("counts", {}).get("repaired") == 0
            and tr.inspect_runtime_domain(h_v1, c_v1).get("active")
            is True,
            "legacy.v1_explicit_bind_keeps_schema_and_legacy_skip",
            {
                "schema": c_v1.schema_version,
                "preview_legacy": v1_preview.get("counts", {}).get("skipped"),
            },
        )
        # V1 cold binding evidence still forces both sides to validate even
        # though reliable_history is False; tampered host is rejected with
        # zero effects and no schema migration.
        v1_host_meta = _raw_domain_row(v1_host_path)
        assert v1_host_meta is not None
        raw = sqlite3.connect(str(v1_host_path))
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            raw.commit()
        finally:
            raw.close()
        v1_effects = temp_root / "phase3-v1.effects"
        rt_v1 = runtime_for(h_v1, c_v1, v1_effects)
        v1_bad_invoke = rt_v1.invoke(
            tr.ToolRequest("v1-evidence-bad", TOOL_ID, {"value": 1}),
            auth,
        )
        v1_bad_query = rt_v1.query_receipt(
            "v1-evidence-bad", TOOL_ID, auth
        )
        v1_bad_spill = rt_v1.spill_terminal_history(0)
        check(
            v1_bad_invoke.code == "STORE_UNTRUSTED"
            and v1_bad_query.code == "STORE_UNTRUSTED"
            and v1_bad_spill.get("domain_error") == "STORE_UNTRUSTED"
            and _effect_count(v1_effects) == 0
            and c_v1.schema_version == 1
            and _user_version(v1_host_path) == 1,
            "legacy.v1_evidence_enforced_without_reliable_flag",
            {
                "invoke_code": v1_bad_invoke.code,
                "query_code": v1_bad_query.code,
                "spill_error": v1_bad_spill.get("domain_error"),
                "cold_schema": c_v1.schema_version,
            },
        )
        raw = sqlite3.connect(str(v1_host_path))
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (v1_host_meta[2],),
            )
            raw.commit()
        finally:
            raw.close()
        # Schema migration preserves the persistent metadata binding.
        v1_domain_before = _raw_domain_row(v1_cold_path)
        c_v1.close()
        c_v1_migrated = tr.SqliteHistoryStore(
            str(v1_cold_path),
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=5.0,
        )
        stores_to_close.append(c_v1_migrated)
        h_v1_new_claim = h_v1.claim(
            "v1-host-migrate-new",
            TOOL_ID,
            _fingerprint(5),
        )
        h_v1_version = _user_version(v1_host_path)
        v1_domain_after = _raw_domain_row(v1_cold_path)
        check(
            c_v1_migrated.schema_version == 2
            and h_v1_new_claim.kind == "claimed"
            and h_v1_version == 2
            and v1_domain_before == v1_domain_after
            and tr.inspect_runtime_domain(h_v1, c_v1_migrated).get(
                "active"
            )
            is True,
            "legacy.schema_migration_preserves_binding",
            {
                "cold_schema": c_v1_migrated.schema_version,
                "host_user_version": h_v1_version,
            },
        )
        phases["legacy_migration"] = {
            "v2_schema": c_v2.schema_version,
            "v1_bind": v1_bind.get("status"),
            "v1_post_schema": c_v1_migrated.schema_version,
            "binding_preserved": v1_domain_before == v1_domain_after,
        }

        # ------------------------------------------------------------------
        # Phase 4: interrupted pairing recovery with real child crashes.
        # ------------------------------------------------------------------
        current_phase = "pairing_interruption"
        interrupt_details: dict[str, Any] = {}
        stages = (
            ("_write_host_prepared", "prepared", "unbound"),
            ("_write_history_prepared", "prepared", "prepared"),
            ("_write_host_active", "active", "prepared"),
        )
        for stage, expected_host_state, expected_history_state in stages:
            label = {
                "_write_host_prepared": "host_prepared",
                "_write_history_prepared": "both_prepared",
                "_write_host_active": "host_active",
            }[stage]
            h_int, c_int = make_pair(
                f"phase4-{label}", bind=False
            )
            crash_rc, _ = spawn(
                f"pair-crash-{label}",
                [
                    "pair_crash",
                    h_int.path,
                    c_int.path,
                    stage,
                    "",
                ],
                expect_exit=CRASH_EXIT,
            )
            state_after = tr.inspect_runtime_domain(h_int, c_int)
            check(
                crash_rc == CRASH_EXIT
                and state_after.get("host_state")
                == expected_host_state
                and state_after.get("history_state")
                == expected_history_state
                and state_after.get("active") is False,
                f"interrupt.{label}.state_after_crash",
                {
                    "host_state": state_after.get("host_state"),
                    "history_state": state_after.get("history_state"),
                    "status": state_after.get("status"),
                },
            )
            if label == "host_prepared":
                # The host-prepared first phase commits the target history
                # identity; another cold at a different path or new file at
                # the same path cannot resume even with allow_legacy.
                wrong_cold = tr.SqliteHistoryStore(
                    str(temp_root / "phase4-wrong-cold.sqlite3"),
                    page_size=PAGE_SIZE,
                    max_pages=128,
                    journal_reserve_pages=2,
                    insert_headroom_pages=2,
                    reliable_history=True,
                    busy_timeout_s=5.0,
                )
                stores_to_close.append(wrong_cold)
                wrong_sha = _file_sha(wrong_cold.path)
                h_int_before_wrong = _file_sha(h_int.path)
                wrong_res = tr.pair_runtime_domains(
                    h_int, wrong_cold, allow_legacy=True
                )
                check(
                    wrong_res.get("status") == "blocked"
                    and wrong_res.get("error_code")
                    == "STORE_UNTRUSTED"
                    and wrong_res.get("applied") is False
                    and _file_sha(wrong_cold.path) == wrong_sha
                    and not _has_domain_table(wrong_cold.path)
                    and _file_sha(h_int.path) == h_int_before_wrong,
                    "interrupt.host_prepared_wrong_peer_rejected_zero_write",
                    {
                        "status": wrong_res.get("status"),
                        "code": wrong_res.get("error_code"),
                    },
                )
                cold_backup = (
                    temp_root / "phase4-host-prepared-cold-backup"
                )
                shutil.copy2(c_int.path, cold_backup)
                replacement_cold = tr.SqliteHistoryStore(
                    str(temp_root / "phase4-replacement-cold.sqlite3"),
                    page_size=PAGE_SIZE,
                    max_pages=128,
                    journal_reserve_pages=2,
                    insert_headroom_pages=2,
                    reliable_history=True,
                    busy_timeout_s=5.0,
                )
                stores_to_close.append(replacement_cold)
                _atomic_copy_replace(
                    Path(replacement_cold.path), Path(c_int.path)
                )
                replacement_sha = _file_sha(c_int.path)
                replaced_res = tr.pair_runtime_domains(
                    h_int, c_int, allow_legacy=True
                )
                check(
                    replaced_res.get("status") == "blocked"
                    and replaced_res.get("error_code")
                    == "STORE_UNTRUSTED"
                    and replaced_res.get("applied") is False
                    and _file_sha(c_int.path) == replacement_sha
                    and _file_sha(h_int.path) == h_int_before_wrong,
                    "interrupt.host_prepared_same_path_replacement_rejected",
                    {
                        "status": replaced_res.get("status"),
                        "code": replaced_res.get("error_code"),
                    },
                )
                _atomic_copy_replace(cold_backup, Path(c_int.path))
            effects_int = temp_root / f"phase4-{label}.effects"
            result_before = temp_root / f"phase4-{label}-reject.json"
            h_before = _file_sha(h_int.path)
            c_before = _file_sha(c_int.path)
            _, reject_data = spawn(
                f"interrupt-reject-{label}",
                [
                    "runtime_child",
                    h_int.path,
                    c_int.path,
                    f"phase4-{label}-reject",
                    "1",
                    str(effects_int),
                    str(result_before),
                ],
                result_file=result_before,
            )
            check(
                isinstance(reject_data, dict)
                and reject_data.get("status") == "storage_error"
                and reject_data.get("code") == "STORE_UNTRUSTED"
                and reject_data.get("effects") == 0
                and _file_sha(h_int.path) == h_before
                and _file_sha(c_int.path) == c_before,
                f"interrupt.{label}.runtime_reject_zero_side_effect",
                {
                    "status": reject_data.get("status") if reject_data else None,
                    "code": reject_data.get("code") if reject_data else None,
                    "effects": reject_data.get("effects") if reject_data else None,
                },
            )
            resume = tr.pair_runtime_domains(h_int, c_int)
            check(
                resume.get("status") == "ok"
                and resume.get("action") == "resumed"
                and resume.get("applied") is True
                and tr.inspect_runtime_domain(h_int, c_int).get("active")
                is True,
                f"interrupt.{label}.explicit_resume_active",
                {
                    "status": resume.get("status"),
                    "action": resume.get("action"),
                },
            )
            effects_ok = temp_root / f"phase4-{label}-ok.effects"
            result_ok = temp_root / f"phase4-{label}-ok.json"
            _, ok_data = spawn(
                f"interrupt-restart-{label}",
                [
                    "runtime_child",
                    h_int.path,
                    c_int.path,
                    f"phase4-{label}-ok",
                    "2",
                    str(effects_ok),
                    str(result_ok),
                ],
                result_file=result_ok,
            )
            check(
                isinstance(ok_data, dict)
                and ok_data.get("status") == "ok"
                and ok_data.get("code") == "OK"
                and ok_data.get("effects") == 1
                and ok_data.get("binding") == "active"
                and ok_data.get("domain_bound") is True,
                f"interrupt.{label}.restart_runtime_after_resume",
                {
                    "status": ok_data.get("status") if ok_data else None,
                    "effects": ok_data.get("effects") if ok_data else None,
                    "binding": ok_data.get("binding") if ok_data else None,
                },
            )
            interrupt_details[label] = {
                "crash_exit": crash_rc,
                "reactivate": resume.get("action"),
                "restart_status": ok_data.get("status") if ok_data else None,
            }
        phases["pairing_interruption"] = interrupt_details

        # ------------------------------------------------------------------
        # Phase 5: concurrent pairing, concurrent calls and active guards.
        # ------------------------------------------------------------------
        current_phase = "concurrency_inflight"
        h_race, c_race = make_pair("phase5-race", bind=False)
        barrier = temp_root / "phase5.barrier"
        workers = []
        for index in range(2):
            result_path = temp_root / f"phase5-worker-{index}.json"
            env = {
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-W",
                    "error::ResourceWarning",
                    str(ROOT / "domain_binding_acceptance.py"),
                    "--__child",
                    "pair_worker",
                    h_race.path,
                    c_race.path,
                    str(barrier),
                    str(result_path),
                ],
                cwd=str(ROOT),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            workers.append((proc, result_path))
        time.sleep(0.15)
        _touch(barrier)
        worker_results: list[dict[str, Any]] = []
        for index, (proc, result_path) in enumerate(workers):
            try:
                _, stderr = proc.communicate(timeout=float(args.child_timeout))
            except subprocess.TimeoutExpired:
                proc.kill()
                _, stderr = proc.communicate()
            data = None
            if result_path.exists():
                try:
                    data = json.loads(
                        result_path.read_text(encoding="utf-8")
                    )
                except Exception:
                    data = None
            children.append(
                {
                    "name": f"pair-race-{index}",
                    "pid": int(proc.pid),
                    "exit_code": int(proc.returncode),
                }
            )
            check(
                proc.returncode == 0 and isinstance(data, dict),
                f"race.pair_worker_{index}.exit",
                {
                    "exit_code": proc.returncode,
                    "stderr_tail": (stderr or "")[-120:],
                },
            )
            if isinstance(data, dict):
                worker_results.append(data)
        h_race_state = tr.inspect_runtime_domain(h_race, c_race)
        check(
            h_race_state.get("active") is True
            and any(r.get("status") == "ok" for r in worker_results)
            and all(
                r.get("status") in ("ok", "blocked", "busy")
                and r.get("action")
                in ("created", "resumed", "already_bound", "blocked")
                for r in worker_results
            )
            and len(_raw_rows(h_race.path, "tool_requests")) == 0
            and len(_raw_rows(c_race.path, "cold_history")) == 0,
            "race.pair_workers_single_active_domain_no_rows",
            {
                "binding": h_race_state.get("status"),
                "results": [
                    [r.get("status"), r.get("action"), r.get("error_code")]
                    for r in worker_results
                ],
            },
        )
        # Same host with two different cold stores concurrently: only one
        # committed target may bind, and the unrelated cold is untouched.
        h_shared, c_shared_a = make_pair(
            "phase5-shared-a", bind=False
        )
        c_shared_b = tr.SqliteHistoryStore(
            str(temp_root / "phase5-shared-b-cold.sqlite3"),
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        stores_to_close.append(c_shared_b)
        share_sha_a = _file_sha(c_shared_a.path)
        share_sha_b = _file_sha(c_shared_b.path)
        shared_barrier = temp_root / "phase5-shared.barrier"
        shared_workers = []
        for index, cold_path in enumerate(
            (c_shared_a.path, c_shared_b.path)
        ):
            result_path = temp_root / f"phase5-shared-{index}.json"
            env = {
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-W",
                    "error::ResourceWarning",
                    str(ROOT / "domain_binding_acceptance.py"),
                    "--__child",
                    "pair_worker",
                    h_shared.path,
                    cold_path,
                    str(shared_barrier),
                    str(result_path),
                ],
                cwd=str(ROOT),
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            shared_workers.append((proc, result_path))
        time.sleep(0.15)
        _touch(shared_barrier)
        shared_results: list[dict[str, Any]] = []
        for index, (proc, result_path) in enumerate(shared_workers):
            try:
                _, stderr = proc.communicate(timeout=float(args.child_timeout))
            except subprocess.TimeoutExpired:
                proc.kill()
                _, stderr = proc.communicate()
            data = None
            if result_path.exists():
                try:
                    data = json.loads(
                        result_path.read_text(encoding="utf-8")
                    )
                except Exception:
                    data = None
            children.append(
                {
                    "name": f"shared-pair-race-{index}",
                    "pid": int(proc.pid),
                    "exit_code": int(proc.returncode),
                }
            )
            check(
                proc.returncode == 0 and isinstance(data, dict),
                f"race.shared_pair_worker_{index}.exit",
                {
                    "exit_code": proc.returncode,
                    "stderr_tail": (stderr or "")[-120:],
                },
            )
            if isinstance(data, dict):
                shared_results.append(data)
        active_a = bool(
            tr.inspect_runtime_domain(h_shared, c_shared_a).get("active")
        )
        active_b = bool(
            tr.inspect_runtime_domain(h_shared, c_shared_b).get("active")
        )
        loser = c_shared_b if active_a else c_shared_a
        check(
            active_a != active_b
            and len(shared_results) == 2
            and all(
                r.get("status") in ("ok", "blocked", "busy")
                for r in shared_results
            )
            and not _has_domain_table(loser.path)
            and _raw_rows(loser.path, "cold_history") == []
            and _file_sha(loser.path)
            == (share_sha_b if active_a else share_sha_a),
            "race.same_host_two_colds_single_target_no_pollution",
            {
                "active_target": "a" if active_a else "b",
                "results": [
                    [r.get("status"), r.get("action"), r.get("error_code")]
                    for r in shared_results
                ],
            },
        )
        # Concurrent runtime calls on a fresh empty pair auto-bind safely.
        h_conc, c_conc = make_pair("phase5-conc", bind=False)
        effects_conc = temp_root / "phase5-conc.effects"
        rt_conc = runtime_for(h_conc, c_conc, effects_conc)
        barrier_conc = threading.Barrier(2)
        conc_results: list[Any] = []
        conc_errors: list[BaseException] = []

        def call_worker(value: int) -> None:
            try:
                barrier_conc.wait(timeout=3.0)
                conc_results.append(
                    rt_conc.invoke(
                        tr.ToolRequest(
                            f"phase5-call-{value}",
                            TOOL_ID,
                            {"value": value},
                        ),
                        auth,
                    )
                )
            except BaseException as exc:
                conc_errors.append(exc)

        threads = [
            threading.Thread(target=call_worker, args=(v,))
            for v in (1, 2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10.0)
        check(
            not conc_errors
            and len(conc_results) == 2
            and all(r.status == "ok" and r.code == "OK" for r in conc_results)
            and _effect_count(effects_conc) == 2
            and tr.inspect_runtime_domain(h_conc, c_conc).get("active")
            is True,
            "race.concurrent_calls_auto_bind_exactly_once",
            {
                "results": [
                    (r.status, r.code) for r in conc_results
                ],
                "effects": _effect_count(effects_conc),
                "errors": len(conc_errors),
            },
        )
        # In-flight claim guard prevents pairing writes on an unbound store.
        h_guard, c_guard = make_pair("phase5-guard", bind=False)
        ready = temp_root / "phase5-guard.ready"
        release = temp_root / "phase5-guard.release"
        guard_proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-W",
                "error::ResourceWarning",
                str(ROOT / "domain_binding_acceptance.py"),
                "--__child",
                "hold_claim",
                c_guard.path,
                "phase5-held",
                str(ready),
                str(release),
            ],
            cwd=str(ROOT),
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            if not _wait_for(ready, 10.0):
                raise AssertionError("hold_claim child did not become ready")
            c_guard_before = _file_sha(c_guard.path)
            busy_pair = tr.pair_runtime_domains(
                h_guard, c_guard, allow_legacy=True
            )
            check(
                busy_pair.get("status") == "busy"
                and busy_pair.get("busy") is True
                and busy_pair.get("applied") is False
                and busy_pair.get("error_code")
                == "STORAGE_UNAVAILABLE"
                and _file_sha(c_guard.path) == c_guard_before
                and not _has_domain_table(c_guard.path),
                "inflight.active_guard_blocks_pairing_zero_write",
                {
                    "status": busy_pair.get("status"),
                    "code": busy_pair.get("error_code"),
                },
            )
            _touch(release)
            _, guard_err = guard_proc.communicate(
                timeout=float(args.child_timeout)
            )
            children.append(
                {
                    "name": "hold-claim-guard",
                    "pid": int(guard_proc.pid),
                    "exit_code": int(guard_proc.returncode),
                }
            )
            resumed_guard = tr.pair_runtime_domains(
                h_guard, c_guard, allow_legacy=True
            )
            check(
                guard_proc.returncode == 0
                and resumed_guard.get("status") == "ok"
                and c_guard.lookup_reliable_status("phase5-held")
                == "claimed"
                and tr.inspect_runtime_domain(h_guard, c_guard).get(
                    "active"
                )
                is True,
                "inflight.release_then_explicit_pair_preserves_claimed",
                {
                    "exit_code": guard_proc.returncode,
                    "status": resumed_guard.get("status"),
                    "claimed": c_guard.lookup_reliable_status("phase5-held"),
                },
            )
        finally:
            if guard_proc.poll() is None:
                guard_proc.kill()
                guard_proc.communicate()
        phases["concurrency_inflight"] = {
            "race_results": [
                [r.get("status"), r.get("action")] for r in worker_results
            ],
            "concurrent_effects": _effect_count(effects_conc),
            "guard_busy": busy_pair.get("status") if "busy_pair" in locals() else None,
        }

        # ------------------------------------------------------------------
        # Phase 6: replacement/missing/tamper, locked recheck, dual crashes.
        # ------------------------------------------------------------------
        current_phase = "replacement_tamper_lock"
        h_rep, c_rep = make_pair("phase6-replace")
        effects_rep = temp_root / "phase6-replace.effects"
        rt_rep = runtime_for(h_rep, c_rep, effects_rep)
        rep1 = rt_rep.invoke(
            tr.ToolRequest("rep-1", TOOL_ID, {"value": 1}), auth
        )
        # Swap both files with another active pair: old runtime expected pair
        # must reject even though the replacement pair is internally valid.
        h_other, c_other = make_pair("phase6-other")
        saved_rep = temp_root / "phase6-saved"
        saved_rep.mkdir(mode=0o700)
        shutil.copy2(h_rep.path, saved_rep / "host")
        shutil.copy2(c_rep.path, saved_rep / "cold")
        _atomic_copy_replace(Path(h_other.path), Path(h_rep.path))
        _atomic_copy_replace(Path(c_other.path), Path(c_rep.path))
        rep_swap = rt_rep.invoke(
            tr.ToolRequest("rep-2", TOOL_ID, {"value": 2}), auth
        )
        rep_swap_query = rt_rep.query_receipt("rep-1", TOOL_ID, auth)
        check(
            rep1.code == "OK"
            and rep_swap.status == "storage_error"
            and rep_swap.code == "STORE_UNTRUSTED"
            and (rep_swap_query.state, rep_swap_query.code)
            == ("storage_error", "STORE_UNTRUSTED")
            and _effect_count(effects_rep) == 1,
            "replace.both_files_other_domain_rejected_by_live_runtime",
            {
                "swap_status": rep_swap.status,
                "swap_code": rep_swap.code,
                "effects": _effect_count(effects_rep),
            },
        )
        _atomic_copy_replace(saved_rep / "host", Path(h_rep.path))
        _atomic_copy_replace(saved_rep / "cold", Path(c_rep.path))
        rep_restored = rt_rep.invoke(
            tr.ToolRequest("rep-3", TOOL_ID, {"value": 3}), auth
        )
        check(
            rep_restored.status == "ok"
            and rep_restored.code == "OK"
            and _effect_count(effects_rep) == 2,
            "replace.restore_original_pair_resumes",
            {
                "status": rep_restored.status,
                "code": rep_restored.code,
                "effects": _effect_count(effects_rep),
            },
        )
        # Missing host file: runtime/reconcile reject without recreating.
        host_backup = temp_root / "phase6-host.backup"
        os.replace(h_rep.path, host_backup)
        cold_before_missing = _file_sha(c_rep.path)
        rep_missing = rt_rep.invoke(
            tr.ToolRequest("rep-missing", TOOL_ID, {"value": 4}), auth
        )
        missing_preview = tr.reconcile_dual_stores(
            h_rep, c_rep, request_ids=["rep-1"]
        )
        missing_apply = tr.reconcile_dual_stores(
            h_rep, c_rep, apply=True, request_ids=["rep-1"]
        )
        check(
            rep_missing.status == "storage_error"
            and rep_missing.code == "STORAGE_UNAVAILABLE"
            and _effect_count(effects_rep) == 2
            and not os.path.exists(h_rep.path)
            and missing_preview.get("status") == "blocked"
            and missing_apply.get("status") == "blocked"
            and missing_apply.get("counts", {}).get("repaired") == 0
            and _file_sha(c_rep.path) == cold_before_missing,
            "missing.host_runtime_and_reconcile_zero_side_effect",
            {
                "runtime_code": rep_missing.code,
                "preview_status": missing_preview.get("status"),
                "apply_status": missing_apply.get("status"),
            },
        )
        os.replace(host_backup, h_rep.path)
        rep_after_missing = rt_rep.invoke(
            tr.ToolRequest("rep-after-missing", TOOL_ID, {"value": 5}),
            auth,
        )
        check(
            rep_after_missing.status == "ok"
            and _effect_count(effects_rep) == 3,
            "missing.restore_host_resumes",
            {
                "status": rep_after_missing.status,
                "effects": _effect_count(effects_rep),
            },
        )
        # Tampered metadata state is rejected before runtime/reconcile writes.
        host_row_meta = _raw_domain_row(h_rep.path)
        cold_row_meta = _raw_domain_row(c_rep.path)
        raw = sqlite3.connect(h_rep.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            raw.commit()
        finally:
            raw.close()
        tamper_effects_before = _effect_count(effects_rep)
        tamper_invoke = rt_rep.invoke(
            tr.ToolRequest("rep-tamper", TOOL_ID, {"value": 6}), auth
        )
        tamper_reconcile = tr.reconcile_dual_stores(
            h_rep, c_rep, apply=True, request_ids=["rep-1"]
        )
        check(
            tamper_invoke.code == "STORE_UNTRUSTED"
            and _effect_count(effects_rep) == tamper_effects_before
            and tamper_reconcile.get("status") == "blocked"
            and tamper_reconcile.get("counts", {}).get("repaired") == 0,
            "tamper.metadata_rejected_zero_side_effect",
            {
                "runtime_code": tamper_invoke.code,
                "reconcile": tamper_reconcile.get("status"),
            },
        )
        raw = sqlite3.connect(h_rep.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (host_row_meta[2],),
            )
            raw.commit()
        finally:
            raw.close()
        rep_restored2 = rt_rep.invoke(
            tr.ToolRequest("rep-restored2", TOOL_ID, {"value": 7}), auth
        )
        check(
            rep_restored2.status == "ok"
            and tr.inspect_runtime_domain(h_rep, c_rep).get("active")
            is True,
            "tamper.restore_metadata_recovers",
            {"status": rep_restored2.status},
        )
        # Wrong role/cross-store file copy rejected.
        saved_cold_rep = temp_root / "phase6-cold-saved"
        shutil.copy2(c_rep.path, saved_cold_rep)
        _atomic_copy_replace(Path(h_rep.path), Path(c_rep.path))
        role_invoke = rt_rep.invoke(
            tr.ToolRequest("rep-role", TOOL_ID, {"value": 8}), auth
        )
        _atomic_copy_replace(saved_cold_rep, Path(c_rep.path))
        check(
            role_invoke.status == "storage_error"
            and role_invoke.code == "STORE_UNTRUSTED"
            and _effect_count(effects_rep) == 4,
            "replace.role_mismatch_rejected",
            {
                "status": role_invoke.status,
                "code": role_invoke.code,
                "effects": _effect_count(effects_rep),
            },
        )
        # Read-only open/preview does not create locks or mutate files.
        h_ro, c_ro = make_pair("phase6-ro")
        fp_ro = _fingerprint(21)
        claim_host(h_ro, "ro-row", fp=fp_ro)
        claim_cold(c_ro, "ro-row", fp=fp_ro)
        ro_lock = Path(c_ro.path + ".reliable.lock")
        if ro_lock.exists():
            ro_lock.unlink()
        ro_host = tr.SqliteStore.open_existing_readonly(h_ro.path)
        ro_cold = tr.SqliteHistoryStore.open_existing(
            c_ro.path, writable=False
        )
        stores_to_close.append(ro_cold)
        ro_before = (
            _file_sha(ro_host.path),
            _file_sha(ro_cold.path),
        )
        ro_inspect = tr.inspect_runtime_domain(ro_host, ro_cold)
        ro_preview = tr.reconcile_dual_stores(
            ro_host, ro_cold, request_ids=["ro-row"]
        )
        check(
            ro_inspect.get("active") is True
            and ro_preview.get("status") == "ok"
            and ro_preview.get("counts", {}).get("repairable") == 1
            and not ro_lock.exists()
            and (
                _file_sha(ro_host.path),
                _file_sha(ro_cold.path),
            )
            == ro_before,
            "preview.readonly_no_lock_no_mutation",
            {
                "binding": ro_inspect.get("status"),
                "repairable": ro_preview.get("counts", {}).get("repairable"),
            },
        )
        # Cold-lock recheck: change cold binding after host lock read but
        # before cold repair; repair must be blocked and cold row untouched.
        h_lr, c_lr = make_pair("phase6-locked")
        fp_lr = _fingerprint(22)
        claim_host(h_lr, "lr-row", fp=fp_lr)
        claim_cold(c_lr, "lr-row", fp=fp_lr)
        cold_row_lr_before = _raw_rows(c_lr.path, "cold_history")
        original_inspect = c_lr._reconcile_inspect_row  # type: ignore[attr-defined]
        calls = {"n": 0}

        def racing_inspect(request_id: str) -> Any:
            result = original_inspect(request_id)
            calls["n"] += 1
            if calls["n"] == 2 and request_id == "lr-row":
                raw2 = sqlite3.connect(c_lr.path)
                try:
                    raw2.execute(
                        "UPDATE runtime_domain_binding "
                        "SET domain_id = ? WHERE singleton = 1",
                        (b"Z" * 32,),
                    )
                    raw2.commit()
                finally:
                    raw2.close()
            return result

        c_lr._reconcile_inspect_row = racing_inspect  # type: ignore[attr-defined]
        try:
            locked_apply = tr.reconcile_dual_stores(
                h_lr, c_lr, apply=True, request_ids=["lr-row"]
            )
        finally:
            c_lr._reconcile_inspect_row = original_inspect  # type: ignore[attr-defined]
        check(
            locked_apply.get("status") == "blocked"
            and locked_apply.get("error_code") == "STORE_UNTRUSTED"
            and locked_apply.get("counts", {}).get("repaired") == 0
            and locked_apply.get("applied") is False
            and _raw_rows(c_lr.path, "cold_history")
            == cold_row_lr_before,
            "locked_recheck.domain_change_before_cold_update_blocked",
            {
                "status": locked_apply.get("status"),
                "code": locked_apply.get("error_code"),
                "repaired": locked_apply.get("counts", {}).get("repaired"),
            },
        )
        # Dual write interruption windows after binding: real child crashes.
        dual_details: dict[str, Any] = {}
        for window_name, crash_step, expected_effects in (
            (
                "sqlite_terminal_before_cold_finish",
                "after_sqlite_terminal_before_cold_finish",
                1,
            ),
            (
                "cold_claim_before_sqlite_claim",
                "after_cold_claim_before_sqlite_claim",
                0,
            ),
        ):
            h_dw, c_dw = make_pair(f"phase6-{window_name}")
            effects_dw = temp_root / f"phase6-{window_name}.effects"
            result_dw = temp_root / f"phase6-{window_name}.json"
            rid_dw = f"dw-{window_name}"
            spawn(
                f"dual-crash-{window_name}",
                [
                    "crash_dual",
                    h_dw.path,
                    c_dw.path,
                    rid_dw,
                    str(effects_dw),
                    str(result_dw),
                    crash_step,
                ],
                expect_exit=CRASH_EXIT,
            )
            dw_binding = tr.inspect_runtime_domain(h_dw, c_dw)
            cold_status = c_dw.lookup_reliable_status(rid_dw)
            host_proj = h_dw.lookup_invocation(rid_dw)
            host_phase = (
                host_proj.phase if host_proj is not None else None
            )
            preview_dw = tr.reconcile_dual_stores(
                h_dw, c_dw, request_ids=[rid_dw]
            )
            apply_dw = tr.reconcile_dual_stores(
                h_dw, c_dw, apply=True, request_ids=[rid_dw]
            )
            effects_after_apply = _effect_count(effects_dw)
            # Restart a real child runtime on the same pair.
            effects_restart = temp_root / f"phase6-{window_name}-restart.effects"
            result_restart = temp_root / f"phase6-{window_name}-restart.json"
            _, restart_data = spawn(
                f"dual-restart-{window_name}",
                [
                    "runtime_child",
                    h_dw.path,
                    c_dw.path,
                    rid_dw,
                    "1",
                    str(effects_restart),
                    str(result_restart),
                ],
                result_file=result_restart,
            )
            if crash_step == "after_sqlite_terminal_before_cold_finish":
                ok_window = (
                    dw_binding.get("active") is True
                    and cold_status == "claimed"
                    and host_phase == "terminal"
                    and effects_after_apply == expected_effects
                    and preview_dw.get("counts", {}).get("repairable") == 1
                    and apply_dw.get("counts", {}).get("repaired") == 1
                    and c_dw.lookup_reliable_status(rid_dw)
                    == "terminal_summary"
                    and isinstance(restart_data, dict)
                    and restart_data.get("query_state") == "terminal"
                    and restart_data.get("query_code") == "OK"
                    and restart_data.get("effects") == 0
                    and restart_data.get("binding") == "active"
                )
            else:
                ok_window = (
                    dw_binding.get("active") is True
                    and cold_status == "claimed"
                    and host_phase is None
                    and effects_after_apply == expected_effects
                    and preview_dw.get("counts", {}).get("skipped", {}).get(
                        "host_missing:unmanaged", 0
                    )
                    == 1
                    and apply_dw.get("counts", {}).get("repaired") == 0
                    and c_dw.lookup_reliable_status(rid_dw) == "claimed"
                    and isinstance(restart_data, dict)
                    and restart_data.get("query_state") == "unknown"
                    and restart_data.get("query_code") == "OUTCOME_UNKNOWN"
                    and restart_data.get("effects") == 0
                    and restart_data.get("binding") == "active"
                )
            check(
                ok_window,
                f"dual_window.{window_name}.crash_bind_reconcile_restart",
                {
                    "binding": dw_binding.get("status"),
                    "cold_status": cold_status,
                    "host_phase": host_phase,
                    "restart": {
                        "query_state": restart_data.get("query_state")
                        if restart_data
                        else None,
                        "query_code": restart_data.get("query_code")
                        if restart_data
                        else None,
                        "effects": restart_data.get("effects")
                        if restart_data
                        else None,
                    },
                },
            )
            dual_details[window_name] = {
                "crash_exit": CRASH_EXIT,
                "binding": dw_binding.get("status"),
                "preview_repaired": apply_dw.get("counts", {}).get("repaired"),
                "restart_query": [
                    restart_data.get("query_state")
                    if restart_data
                    else None,
                    restart_data.get("query_code")
                    if restart_data
                    else None,
                ],
            }
        # Fixed capacity bound repair and VACUUM preserve binding.
        h_cap, c_cap = make_pair("phase6-cap", cold_pages=12)
        target_cap = "cap-target"
        tokens_cap: dict[str, bytes] = {}
        tokens_cap[target_cap] = claim_cold(
            c_cap, target_cap, fp=_fingerprint(50), release=False
        )  # type: ignore[assignment]
        for index in range(80):
            rid_cap = f"cap-{index:03d}"
            try:
                token = claim_cold(
                    c_cap, rid_cap, fp=_fingerprint(100 + index), release=False
                )
                tokens_cap[rid_cap] = token  # type: ignore[assignment]
            except tr.StoreCapacityError:
                break
        for rid_cap, token in tokens_cap.items():
            if token is not None:
                c_cap.release_claim_guard(rid_cap, token)
        claim_host(
            h_cap,
            target_cap,
            fp=_fingerprint(50),
            outcome="CANCELLED",
        )
        cap_before = c_cap.stats()
        cap_apply = tr.reconcile_dual_stores(
            h_cap, c_cap, apply=True, request_ids=[target_cap]
        )
        cap_after = c_cap.stats()
        cap_row = c_cap.lookup_record(target_cap)
        check(
            cap_before["can_accept_new"] is False
            and cap_apply.get("counts", {}).get("repaired") == 1
            and cap_after["page_count"] == cap_before["page_count"]
            and cap_after["page_count"] <= 12
            and cap_row is not None
            and cap_row.receipt_code == "CANCELLED"
            and cap_row.cancel_requested is True
            and (cap_after.get("domain_binding") or {}).get("state")
            == "active",
            "capacity.bound_repair_in_place_no_new_page",
            {
                "before_pages": cap_before["page_count"],
                "after_pages": cap_after["page_count"],
                "claims_before": cap_before["claim_rows"],
                "claims_after": cap_after["claim_rows"],
            },
        )
        vac_maint = c_cap.maintenance(vacuum=True)
        check(
            vac_maint.get("status") == "ok"
            and c_cap.lookup_reliable_status(target_cap)
            == "terminal_summary"
            and tr.inspect_runtime_domain(h_cap, c_cap).get(
                "active"
            )
            is True,
            "capacity.vacuum_preserves_binding_and_rows",
            {
                "status": vac_maint.get("status"),
                "binding": tr.inspect_runtime_domain(h_cap, c_cap).get(
                    "status"
                ),
            },
        )
        # A full unbound cold store rejects pairing before writing either side.
        h_cr, c_cr = make_pair(
            "phase6-capreject", bind=False, cold_pages=12
        )
        tokens_cr: dict[str, bytes] = {}
        for index in range(80):
            rid_cr = f"capreject-{index:03d}"
            try:
                token_cr = claim_cold(
                    c_cr,
                    rid_cr,
                    fp=_fingerprint(200 + index),
                    release=False,
                )
                tokens_cr[rid_cr] = token_cr  # type: ignore[assignment]
            except tr.StoreCapacityError:
                break
        for rid_cr, token_cr in tokens_cr.items():
            c_cr.release_claim_guard(rid_cr, token_cr)
        cr_lock = Path(c_cr.path + ".reliable.lock")
        if cr_lock.exists():
            cr_lock.unlink()
        c_cr_sha = _file_sha(c_cr.path)
        c_cr_rows = _raw_rows(c_cr.path, "cold_history")
        cap_reject = tr.pair_runtime_domains(
            h_cr, c_cr, allow_legacy=True
        )
        check(
            cap_reject.get("status") == "blocked"
            and cap_reject.get("error_code") == "STORAGE_CAPACITY"
            and cap_reject.get("applied") is False
            and not os.path.exists(h_cr.path)
            and not _has_domain_table(c_cr.path)
            and _file_sha(c_cr.path) == c_cr_sha
            and _raw_rows(c_cr.path, "cold_history") == c_cr_rows
            and not cr_lock.exists(),
            "capacity.pair_rejected_zero_side_effect",
            {
                "status": cap_reject.get("status"),
                "code": cap_reject.get("error_code"),
                "host_created": os.path.exists(h_cr.path),
            },
        )
        # ------------------------------------------------------------------
        # Phase 7: pinned expectations, lock-boundary switch injections,
        # manager query/queue/spill checks and read-only file invariants.
        # ------------------------------------------------------------------
        current_phase = "revision_lock_boundaries"
        h_pin, c_pin = make_pair("phase7-pin")
        effects_pin = temp_root / "phase7-pin.effects"
        rt_pin = runtime_for(h_pin, c_pin, effects_pin)
        pin_first = rt_pin.invoke(
            tr.ToolRequest("pin-first", TOOL_ID, {"value": 1}), auth
        )
        pin_backup_h = temp_root / "phase7-pin-host-backup"
        pin_backup_c = temp_root / "phase7-pin-cold-backup"
        shutil.copy2(h_pin.path, pin_backup_h)
        shutil.copy2(c_pin.path, pin_backup_c)
        _, c_pin_fresh = make_pair("phase7-pin-fresh", bind=False)
        os.replace(h_pin.path, temp_root / "phase7-pin-host-moved")
        _atomic_copy_replace(Path(c_pin_fresh.path), Path(c_pin.path))
        pin_fresh_sha = _file_sha(c_pin.path)
        pin_swap = rt_pin.invoke(
            tr.ToolRequest("pin-swap", TOOL_ID, {"value": 2}), auth
        )
        pin_query = rt_pin.query_receipt("pin-first", TOOL_ID, auth)
        pin_spill = rt_pin.spill_terminal_history(0)
        check(
            pin_first.status == "ok"
            and pin_swap.code == "STORE_UNTRUSTED"
            and pin_query.code == "STORE_UNTRUSTED"
            and pin_spill.get("domain_error") == "STORE_UNTRUSTED"
            and _effect_count(effects_pin) == 1
            and not os.path.exists(h_pin.path)
            and not _has_domain_table(c_pin.path)
            and _file_sha(c_pin.path) == pin_fresh_sha,
            "revision.pinned_expected_rejects_empty_rebind",
            {
                "swap": pin_swap.code,
                "query": pin_query.code,
                "effects": _effect_count(effects_pin),
            },
        )
        _atomic_copy_replace(pin_backup_h, Path(h_pin.path))
        _atomic_copy_replace(pin_backup_c, Path(c_pin.path))
        for meta_path in (h_pin.path, c_pin.path):
            raw = sqlite3.connect(meta_path)
            try:
                raw.execute("DELETE FROM runtime_domain_binding")
                raw.commit()
            finally:
                raw.close()
        pin_zero = rt_pin.invoke(
            tr.ToolRequest("pin-zero", TOOL_ID, {"value": 3}), auth
        )
        pin_zero_pair = tr.pair_runtime_domains(
            h_pin, c_pin, allow_legacy=True
        )
        check(
            pin_zero.code == "STORE_UNTRUSTED"
            and pin_zero_pair.get("status") == "blocked"
            and pin_zero_pair.get("error_code") == "STORE_UNTRUSTED"
            and pin_zero_pair.get("applied") is False
            and _effect_count(effects_pin) == 1
            and _domain_row_count(h_pin.path) == 0
            and _domain_row_count(c_pin.path) == 0,
            "revision.zero_metadata_rows_not_unbound",
            {
                "invoke_code": pin_zero.code,
                "pair_status": pin_zero_pair.get("status"),
                "pair_code": pin_zero_pair.get("error_code"),
            },
        )
        # Hook switch injections around claim/handler/terminal writes:
        # foreign stores get zero writes, outcome stays Unknown and a
        # restarted runtime never re-executes the handler.
        hook_details: dict[str, Any] = {}
        hook_cases = (
            (
                "claim-host-swap",
                "claim_committed",
                "host",
                "swap",
                "OUTCOME_UNKNOWN",
                0,
            ),
            (
                "before-handler-host-delete",
                "before_handler",
                "host",
                "delete",
                "OUTCOME_UNKNOWN",
                0,
            ),
            (
                "before-terminal-cold-swap",
                "before_terminal_write",
                "cold",
                "swap",
                "TERMINAL_WRITE_FAILED",
                1,
            ),
            (
                "after-host-terminal-cold-swap",
                "after_sqlite_terminal_before_cold_finish",
                "cold",
                "swap",
                "TERMINAL_WRITE_FAILED",
                1,
            ),
        )
        for (
            tag,
            step,
            target,
            action,
            expected_code,
            expected_effects,
        ) in hook_cases:
            h_a, c_a = make_pair(f"phase7-hook-{tag}-a")
            h_f, c_f = make_pair(f"phase7-hook-{tag}-b")
            effects_hook = temp_root / f"phase7-hook-{tag}.effects"
            backup_hook = temp_root / f"phase7-hook-{tag}.backup"
            target_path = h_a.path if target == "host" else c_a.path
            foreign_path = h_f.path if target == "host" else c_f.path
            foreign_sha = _file_sha(foreign_path)
            hook_rid = f"hook-{tag}"

            def hook_fn(
                step_arg: str,
                rid_arg: str,
                *,
                step_name: str = step,
                action_name: str = action,
                target_file: str = target_path,
                backup_file: Path = backup_hook,
                foreign_file: str = foreign_path,
                rid_name: str = hook_rid,
            ) -> None:
                if step_arg != step_name or rid_arg != rid_name:
                    return
                if action_name == "swap":
                    shutil.copy2(target_file, backup_file)
                    _atomic_copy_replace(
                        Path(foreign_file), Path(target_file)
                    )
                elif action_name == "delete":
                    os.replace(target_file, backup_file)

            def hook_handler(
                arguments: dict[str, Any], context: Any
            ) -> Any:
                value = int(arguments["value"])
                _append_effect(effects_hook, value)
                return {"value": value}

            hook_plugin = f"phase7-hook-plugin-{tag}"
            hook_runtime = tr.ToolRuntime(
                store=h_a,
                history_store=c_a,
                history_keep_terminal=0,
                cleanup_grace_s=0.05,
                reliable_step_hook=hook_fn,
            )
            runtimes_to_close.append(hook_runtime)
            hook_runtime.register_plugin(
                tr.PluginSpec(
                    hook_plugin,
                    (
                        tr.ToolSpec(
                            TOOL_ID,
                            "Synthetic hook boundary tool.",
                            {"value": tr.ParamSpec("integer")},
                            frozenset({PERMISSION}),
                            hook_handler,
                            default_timeout_s=3.0,
                        ),
                    ),
                )
            )
            hook_runtime.start_plugin(hook_plugin)
            hook_receipt = hook_runtime.invoke(
                tr.ToolRequest(
                    hook_rid, TOOL_ID, {"value": 1}
                ),
                auth,
            )
            foreign_unchanged = (
                os.path.exists(foreign_path)
                and _file_sha(foreign_path) == foreign_sha
            )
            guard_released = (
                len(getattr(c_a, "_claim_guards", {})) == 0
            )
            if action == "delete":
                deleted_gone = not os.path.exists(target_path)
            else:
                deleted_gone = True
            os.replace(backup_hook, target_path)
            restart_effects = (
                temp_root / f"phase7-hook-{tag}-restart.effects"
            )
            restarted_hook = runtime_for(
                h_a, c_a, restart_effects
            )
            restarted_hook.invoke(
                tr.ToolRequest(
                    hook_rid, TOOL_ID, {"value": 1}
                ),
                auth,
            )
            no_replay = (
                _effect_count(effects_hook) == expected_effects
                and _effect_count(restart_effects) == 0
            )
            check(
                hook_receipt.status == "unknown"
                and hook_receipt.code == expected_code
                and foreign_unchanged
                and guard_released
                and deleted_gone
                and no_replay,
                f"revision.hook_{tag}_zero_foreign_unknown_no_replay",
                {
                    "receipt": [hook_receipt.status, hook_receipt.code],
                    "effects": _effect_count(effects_hook),
                    "restart_effects": _effect_count(restart_effects),
                    "foreign_unchanged": foreign_unchanged,
                    "guard_released": guard_released,
                },
            )
            hook_details[tag] = {
                "receipt": [hook_receipt.status, hook_receipt.code],
                "effects": _effect_count(effects_hook),
                "restart_effects": _effect_count(restart_effects),
            }
        # Manager query/queue/spill paths all reject tampered binding.
        h_mgr, c_mgr = make_pair("phase7-mgr")
        effects_mgr = temp_root / "phase7-mgr.effects"
        rt_mgr = runtime_for(h_mgr, c_mgr, effects_mgr)
        manager_mgr = tr.AsyncTaskManager(
            rt_mgr,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            history_store=c_mgr,
            history_keep_terminal=0,
        )
        managers_to_close.append(manager_mgr)
        mgr_first = manager_mgr.submit_task(
            tr.ToolRequest("mgr-first", TOOL_ID, {"value": 1}), auth
        )
        mgr_done = manager_mgr.wait_task(
            "mgr-first", TOOL_ID, auth, timeout_s=3.0
        )
        mgr_meta = _raw_domain_row(h_mgr.path)
        assert mgr_meta is not None
        raw = sqlite3.connect(h_mgr.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            raw.commit()
        finally:
            raw.close()
        mgr_bad_submit = manager_mgr.submit_task(
            tr.ToolRequest("mgr-bad", TOOL_ID, {"value": 2}), auth
        )
        mgr_bad_query = manager_mgr.query_task(
            "mgr-first", TOOL_ID, auth
        )
        mgr_bad_wait = manager_mgr.wait_task(
            "mgr-first", TOOL_ID, auth, timeout_s=0.5
        )
        mgr_bad_spill = manager_mgr.spill_history(0)
        mgr_bad_rq = rt_mgr.query_receipt(
            "mgr-first", TOOL_ID, auth
        )
        check(
            mgr_first.accepted
            and (mgr_done.state, mgr_done.code) == ("terminal", "OK")
            and mgr_bad_submit.state == "storage_error"
            and mgr_bad_submit.code == "STORE_UNTRUSTED"
            and not mgr_bad_submit.accepted
            and mgr_bad_query.code == "STORE_UNTRUSTED"
            and mgr_bad_wait.code == "STORE_UNTRUSTED"
            and mgr_bad_spill.get("domain_error")
            == "STORE_UNTRUSTED"
            and mgr_bad_spill.get("spilled") == 0
            and mgr_bad_rq.code == "STORE_UNTRUSTED"
            and _effect_count(effects_mgr) == 1,
            "revision.manager_query_queue_spill_reject_tamper",
            {
                "submit": [
                    mgr_bad_submit.state,
                    mgr_bad_submit.code,
                ],
                "query": mgr_bad_query.code,
                "spill": mgr_bad_spill.get("domain_error"),
            },
        )
        raw = sqlite3.connect(h_mgr.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (mgr_meta[2],),
            )
            raw.commit()
        finally:
            raw.close()
        mgr_restored_query = manager_mgr.query_task(
            "mgr-first", TOOL_ID, auth
        )
        check(
            (mgr_restored_query.state, mgr_restored_query.code)
            == ("terminal", "OK"),
            "revision.manager_restore_recovers_query",
            {"query": [mgr_restored_query.state, mgr_restored_query.code]},
        )
        # Read-only inspect/preview leave active and unbound files/locks
        # untouched.
        h_ro, c_ro = make_pair("phase7-ro")
        for lock in (
            Path(h_ro.path + ".reliable.lock"),
            Path(c_ro.path + ".reliable.lock"),
        ):
            if lock.exists():
                lock.unlink()
        ro_before = dir_snapshot()
        ro_inspect = tr.inspect_runtime_domain(h_ro, c_ro)
        ro_preview = tr.reconcile_dual_stores(
            h_ro, c_ro, request_ids=["missing-ro-row"]
        )
        ro_after = dir_snapshot()
        check(
            ro_inspect.get("active") is True
            and ro_preview.get("read_only") is True
            and ro_preview.get("applied") is False
            and ro_before == ro_after
            and not os.path.exists(h_ro.path + ".reliable.lock")
            and not os.path.exists(c_ro.path + ".reliable.lock"),
            "revision.readonly_active_inspect_preview_no_mutation",
            {
                "binding": ro_inspect.get("status"),
                "preview": ro_preview.get("status"),
            },
        )
        h_ru, c_ru = make_pair("phase7-ro-unbound", bind=False)
        ru_lock = Path(c_ru.path + ".reliable.lock")
        if ru_lock.exists():
            ru_lock.unlink()
        ru_before = dir_snapshot()
        ru_inspect = tr.inspect_runtime_domain(h_ru, c_ru)
        ru_preview = tr.reconcile_dual_stores(
            h_ru, c_ru, request_ids=["missing-ru-row"]
        )
        ru_after = dir_snapshot()
        check(
            ru_inspect.get("status") == "unbound"
            and ru_preview.get("status") == "blocked"
            and ru_preview.get("error_code") == "STORE_UNTRUSTED"
            and ru_before == ru_after
            and not os.path.exists(h_ru.path)
            and not _has_domain_table(c_ru.path)
            and not os.path.exists(h_ru.path + ".reliable.lock")
            and not ru_lock.exists(),
            "revision.readonly_unbound_inspect_preview_no_mutation",
            {
                "inspect": ru_inspect.get("status"),
                "preview": ru_preview.get("status"),
            },
        )
        import tools_runtime.reconcile as reconcile_module

        primitive_base = {
            "authority": reconcile_module._HOST_LOCKED_AUTHORITY,
            "request_id": "missing-ro-row",
            "expected_tool_id": TOOL_ID,
            "expected_fingerprint": _fingerprint(1),
            "expected_ownership": "unmanaged",
            "expected_outcome_code": "OK",
            "expected_raw_snapshot": (0,) * 17,
        }
        primitive_required = False
        try:
            reconcile_module._apply_host_terminal_claim_locked(
                c_ro, **primitive_base
            )
        except TypeError:
            primitive_required = True
        primitive_none_rejected = False
        try:
            reconcile_module._apply_host_terminal_claim_locked(
                c_ro,
                **primitive_base,
                expected_domain_host=None,
                expected_domain_history=None,
            )
        except tr.StoreUntrustedError:
            primitive_none_rejected = True
        check(
            primitive_required and primitive_none_rejected,
            "revision.reconcile_primitive_expected_domain_required",
            {
                "required": primitive_required,
                "none_rejected": primitive_none_rejected,
            },
        )
        phases["revision_lock_boundaries"] = {
            "pinned_code": pin_swap.code,
            "zero_rows_code": pin_zero.code,
            "hooks": hook_details,
            "manager_submit": [
                mgr_bad_submit.state,
                mgr_bad_submit.code,
            ],
            "readonly_preview": ro_preview.get("status"),
            "primitive_required": primitive_required,
        }

        # Default single-store capability is unchanged (no binding required).
        single_host = tr.SqliteStore(
            str(temp_root / "single-host.sqlite3"),
            page_size=PAGE_SIZE,
            max_pages=64,
        )
        single_claim = single_host.claim(
            "single-row", TOOL_ID, _fingerprint(60)
        )
        single_v1 = tr.SqliteHistoryStore(
            str(temp_root / "single-v1.sqlite3"),
            page_size=PAGE_SIZE,
            max_pages=64,
            reliable_history=False,
        )
        stores_to_close.append(single_v1)
        single_v2 = tr.SqliteHistoryStore(
            str(temp_root / "single-v2.sqlite3"),
            page_size=PAGE_SIZE,
            max_pages=64,
            reliable_history=True,
        )
        stores_to_close.append(single_v2)
        single_v2_claim = single_v2.claim_reliable(
            request_id="single-v2-row",
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(61),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        check(
            single_claim.kind == "claimed"
            and single_v1.insert(
                tr.ColdHistoryRecord(
                    request_id="single-v1-row",
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(62),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    receipt_status="terminal_summary",
                    receipt_code="OK",
                    receipt_message=(
                        "Terminal summary after result reclamation; "
                        "result body is not stored."
                    ),
                    reclaimed=True,
                    cancel_requested=False,
                    completed_seq=None,
                    source="runtime",
                )
            )
            == "inserted"
            and single_v2_claim.kind == "claimed"
            and not _has_domain_table(single_host.path)
            and not _has_domain_table(single_v1.path)
            and not _has_domain_table(single_v2.path),
            "single_store.default_unpaired_capability_preserved",
            {
                "host": single_claim.kind,
                "v1": single_v1.schema_version,
                "v2": single_v2_claim.kind,
            },
        )
        if single_v2_claim.claim_token is not None:
            single_v2.release_claim_guard(
                "single-v2-row", single_v2_claim.claim_token
            )
        phases["replacement_tamper_lock"] = {
            "swap_code": rep_swap.code,
            "missing_code": rep_missing.code,
            "role_code": role_invoke.code,
            "locked_recheck": locked_apply.get("status"),
            "dual_windows": dual_details,
            "capacity": {
                "before_pages": cap_before["page_count"],
                "after_pages": cap_after["page_count"],
            },
        }
        phases["single_store"] = {
            "host": single_claim.kind,
            "v1_schema": single_v1.schema_version,
            "v2": single_v2_claim.kind,
        }
    except BaseException as exc:
        failed_checks.append(f"exception:{current_phase}")
        checks.append(
            {
                "name": f"exception:{current_phase}",
                "ok": False,
                "detail": {
                    "type": type(exc).__name__,
                    "message": str(exc)
                    .replace(str(temp_root), "<temp>")[:300],
                },
            }
        )
    finally:
        for core in cores_to_close:
            try:
                core.close()
            except Exception:
                pass
        for service in services_to_close:
            try:
                service.stop(timeout_s=1.0)
            except Exception as exc:
                cleanup_errors.append(
                    f"service stop: {type(exc).__name__}: {exc}"
                )
        for manager in managers_to_close:
            try:
                manager.shutdown(timeout_s=1.0)
            except Exception as exc:
                cleanup_errors.append(
                    f"manager shutdown: {type(exc).__name__}: {exc}"
                )
        for runtime in runtimes_to_close:
            try:
                runtime.close()
            except Exception:
                pass
        for store in stores_to_close:
            try:
                store.close()
            except Exception as exc:
                cleanup_errors.append(
                    f"store close: {type(exc).__name__}: {exc}"
                )
        try:
            shutil.rmtree(temp_root)
        except Exception as exc:
            if temp_root.exists():
                cleanup_errors.append(
                    f"temp cleanup: {type(exc).__name__}: {exc}"
                )
        temp_removed = not temp_root.exists()
        check(
            temp_removed and not cleanup_errors,
            "cleanup.temp_dir_removed_no_errors",
            {
                "temp_removed": temp_removed,
                "errors": cleanup_errors,
            },
        )
    elapsed = time.monotonic() - started
    status = (
        "passed"
        if not failed_checks and temp_removed and not cleanup_errors
        else "failed"
    )
    evidence = {
        "tool": "tools-runtime-domain-binding-acceptance",
        "schema_version": 1,
        "status": status,
        "elapsed_s": round(elapsed, 3),
        "checks_passed": sum(1 for item in checks if item["ok"]),
        "checks_total": len(checks),
        "failed_checks": failed_checks,
        "phases": phases,
        "children": children,
        "checks": checks,
        "cleanup": {
            "temp_dir_removed": temp_removed,
            "errors": cleanup_errors,
        },
    }
    try:
        _write_json(output_path, evidence)
    except Exception as exc:
        print(
            f"domain_binding_acceptance: failed to write evidence: "
            f"{type(exc).__name__}",
            file=sys.stderr,
        )
        return 1
    stream = sys.stdout if status == "passed" else sys.stderr
    print(
        f"domain_binding_acceptance: {status} "
        f"checks={evidence['checks_passed']}/{evidence['checks_total']} "
        f"elapsed={elapsed:.3f}s evidence={output_path}",
        file=stream,
    )
    if failed_checks:
        print(f"failed={failed_checks}", file=stream)
    return 0 if status == "passed" else 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--__child":
        return _child(argv[1:])
    parser = _build_parser()
    args = parser.parse_args(argv)
    return run_acceptance(args)


if __name__ == "__main__":
    raise SystemExit(main())

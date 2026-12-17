#!/usr/bin/env python3
"""Repeatable same-load performance benchmark with per-unit costs.

Runs fixed synthetic workloads for the reliable v2 cold-history path and a
legacy v1 comparison against local self-owned temporary SQLite files:

- reliable v2 claim/finish/lookup/stats and Runtime invoke units;
- legacy v1 terminal insert/lookup/stats and occupancy comparison;
- process CPU, peak RSS, database bytes/page counts and bytes per row;
- cleanup verification.

Writes one JSON object to --output (or stdout). All data is synthetic and
local; no network, real user data or repository evidence is written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

TOOL_ID = "perf.tool"
PERMISSION = "perf.run"


def _cpu_total() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return float(usage.ru_utime) + float(usage.ru_stime)


def _rss_bytes() -> int:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    value = int(usage.ru_maxrss)
    return value if sys.platform == "darwin" else value * 1024


def _fingerprint(value: int = 1) -> str:
    canonical = json.dumps(
        {"value": value},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _run_reliable_store(
    directory: Path,
    *,
    claims: int,
    lookups: int,
    stats_calls: int,
    page_size: int,
    max_pages: int,
) -> dict[str, Any]:
    from tools_runtime import SqliteHistoryStore

    path = directory / "reliable-v2.sqlite3"
    store = SqliteHistoryStore(
        str(path),
        page_size=page_size,
        max_pages=max_pages,
        journal_reserve_pages=8,
        insert_headroom_pages=2,
        reliable_history=True,
    )
    fp = _fingerprint()
    rid_prefix = "perf-row-"
    tokens: list[tuple[str, bytes]] = []
    cpu_start = _cpu_total()
    started = time.perf_counter()
    for index in range(claims):
        rid = f"{rid_prefix}{index:06d}"
        result = store.claim_reliable(
            request_id=rid,
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        if result.kind != "claimed" or result.claim_token is None:
            raise RuntimeError(f"claim failed at index {index}")
        tokens.append((rid, result.claim_token))
    claim_wall = time.perf_counter() - started
    claim_cpu = _cpu_total() - cpu_start

    cpu_start = _cpu_total()
    started = time.perf_counter()
    for rid, token in tokens:
        outcome = store.finish_claim(
            rid, token, outcome_code="OK"
        )
        if outcome != "updated":
            raise RuntimeError(f"finish failed: {outcome}")
    finish_wall = time.perf_counter() - started
    finish_cpu = _cpu_total() - cpu_start

    cpu_start = _cpu_total()
    started = time.perf_counter()
    for index in range(lookups):
        rid = f"{rid_prefix}{index % claims:06d}"
        record = store.lookup_record(rid)
        if record is None or record.receipt_code != "OK":
            raise RuntimeError(f"lookup failed: {rid}")
    lookup_wall = time.perf_counter() - started
    lookup_cpu = _cpu_total() - cpu_start

    cpu_start = _cpu_total()
    started = time.perf_counter()
    first_start = time.perf_counter()
    first_stats = store.stats()
    first_stats_ms = (
        time.perf_counter() - first_start
    ) * 1000.0
    for _ in range(max(0, stats_calls - 1)):
        store.stats()
    stats_wall = time.perf_counter() - started
    stats_cpu = _cpu_total() - cpu_start
    final_stats = store.stats()
    store.close()
    lookups_per_s = (
        lookups / lookup_wall if lookup_wall > 0 else 0.0
    )
    return {
        "claim_ops": claims,
        "finish_ops": claims,
        "lookup_ops": lookups,
        "stats_calls": stats_calls,
        "claim_wall_s": round(claim_wall, 6),
        "claim_cpu_s": round(claim_cpu, 6),
        "claim_per_s": round(claims / claim_wall, 1)
        if claim_wall > 0
        else None,
        "claim_us": round(claim_wall / claims * 1e6, 2),
        "claim_cpu_us": round(claim_cpu / claims * 1e6, 2),
        "finish_wall_s": round(finish_wall, 6),
        "finish_cpu_s": round(finish_cpu, 6),
        "finish_per_s": round(claims / finish_wall, 1)
        if finish_wall > 0
        else None,
        "finish_us": round(finish_wall / claims * 1e6, 2),
        "finish_cpu_us": round(finish_cpu / claims * 1e6, 2),
        "lookup_wall_s": round(lookup_wall, 6),
        "lookup_cpu_s": round(lookup_cpu, 6),
        "lookup_per_s": round(lookups_per_s, 1),
        "lookup_us": round(lookup_wall / lookups * 1e6, 2),
        "lookup_cpu_us": round(lookup_cpu / lookups * 1e6, 2),
        "stats_total_ms": round(stats_wall * 1000.0, 2),
        "stats_first_ms": round(first_stats_ms, 2),
        "stats_warm_avg_ms": round(
            max(0.0, stats_wall - first_stats_ms / 1000.0)
            / max(1, stats_calls - 1)
            * 1000.0,
            3,
        ),
        "stats_cpu_ms": round(stats_cpu * 1000.0, 2),
        "row_count": int(final_stats["row_count"]),
        "claim_rows": int(final_stats["claim_rows"]),
        "page_size": int(final_stats["page_size"]),
        "page_count": int(final_stats["page_count"]),
        "freelist_count": int(final_stats["freelist_count"]),
        "file_bytes": int(final_stats["file_bytes"]),
        "bytes_per_row": round(
            final_stats["file_bytes"] / claims, 1
        ),
        "pages_per_1000_rows": round(
            final_stats["page_count"] / claims * 1000.0, 1
        ),
    }


def _run_runtime(
    directory: Path,
    *,
    invokes: int,
    page_size: int,
    max_pages: int,
) -> dict[str, Any]:
    from tools_runtime import (
        Authorization,
        ParamSpec,
        PluginSpec,
        SqliteHistoryStore,
        ToolRequest,
        ToolRuntime,
        ToolSpec,
    )

    path = directory / "runtime-v2.sqlite3"
    store = SqliteHistoryStore(
        str(path),
        page_size=page_size,
        max_pages=max_pages,
        journal_reserve_pages=8,
        insert_headroom_pages=2,
        reliable_history=True,
    )
    calls = 0

    def handler(
        arguments: dict[str, Any], context: Any
    ) -> Any:
        nonlocal calls
        calls += 1
        return {"value": arguments["value"]}

    runtime = ToolRuntime(
        history_store=store,
        history_keep_terminal=0,
        cleanup_grace_s=0.05,
    )
    registered = runtime.register_plugin(
        PluginSpec(
            "perf-plugin",
            (
                ToolSpec(
                    TOOL_ID,
                    "Synthetic benchmark tool.",
                    {"value": ParamSpec("integer")},
                    frozenset({PERMISSION}),
                    handler,
                    default_timeout_s=2.0,
                ),
            ),
        )
    )
    if registered.code != "PLUGIN_REGISTERED":
        raise RuntimeError("plugin registration failed")
    if runtime.start_plugin("perf-plugin").code != "STARTED":
        raise RuntimeError("plugin start failed")
    auth = Authorization.of(PERMISSION)
    cpu_start = _cpu_total()
    started = time.perf_counter()
    for index in range(invokes):
        receipt = runtime.invoke(
            ToolRequest(
                f"perf-rt-{index:06d}",
                TOOL_ID,
                {"value": index},
            ),
            auth,
        )
        if (receipt.status, receipt.code) != ("ok", "OK"):
            raise RuntimeError(
                f"runtime invoke failed: {receipt.code}"
            )
    wall = time.perf_counter() - started
    cpu = _cpu_total() - cpu_start
    stats = store.stats()
    store.close()
    if calls != invokes:
        raise RuntimeError(
            f"handler calls {calls} != {invokes}"
        )
    return {
        "invoke_ops": invokes,
        "handler_calls": calls,
        "wall_s": round(wall, 6),
        "cpu_s": round(cpu, 6),
        "invoke_per_s": round(invokes / wall, 1)
        if wall > 0
        else None,
        "invoke_ms": round(wall / invokes * 1000.0, 3),
        "invoke_cpu_ms": round(
            cpu / invokes * 1000.0, 3
        ),
        "row_count": int(stats["row_count"]),
        "page_count": int(stats["page_count"]),
        "file_bytes": int(stats["file_bytes"]),
        "bytes_per_row": round(
            stats["file_bytes"] / max(1, invokes), 1
        ),
        "stats": {
            "reliable_claims_total": int(
                stats["reliable_claims_total"]
            ),
            "reliable_finishes_total": int(
                stats["reliable_finishes_total"]
            ),
            "claim_rows": int(stats["claim_rows"]),
        },
    }


def _run_v1(
    directory: Path,
    *,
    rows: int,
    lookups: int,
    stats_calls: int,
    page_size: int,
    max_pages: int,
) -> dict[str, Any]:
    from tools_runtime import ColdHistoryRecord, SqliteHistoryStore
    from tools_runtime.history_store import (
        _RECLAIMED_SUMMARY_MESSAGE,
    )

    path = directory / "legacy-v1.sqlite3"
    store = SqliteHistoryStore(
        str(path),
        page_size=page_size,
        max_pages=max_pages,
        journal_reserve_pages=8,
        insert_headroom_pages=2,
        reliable_history=False,
    )
    fp = _fingerprint()
    records = [
        ColdHistoryRecord(
            request_id=f"perf-v1-{index:06d}",
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            receipt_status="terminal_summary",
            receipt_code="OK",
            receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
            reclaimed=True,
            cancel_requested=False,
            completed_seq=None,
            source="runtime",
        )
        for index in range(rows)
    ]
    cpu_start = _cpu_total()
    started = time.perf_counter()
    for record in records:
        if store.insert(record) != "inserted":
            raise RuntimeError("v1 insert failed")
    insert_wall = time.perf_counter() - started
    insert_cpu = _cpu_total() - cpu_start
    cpu_start = _cpu_total()
    started = time.perf_counter()
    for index in range(lookups):
        resolved = store.lookup_record(
            f"perf-v1-{index % rows:06d}"
        )
        if resolved is None:
            raise RuntimeError("v1 lookup failed")
    lookup_wall = time.perf_counter() - started
    lookup_cpu = _cpu_total() - cpu_start
    started = time.perf_counter()
    first_start = time.perf_counter()
    store.stats()
    first_ms = (time.perf_counter() - first_start) * 1000.0
    for _ in range(max(0, stats_calls - 1)):
        store.stats()
    stats_wall = time.perf_counter() - started
    stats = store.stats()
    store.close()
    return {
        "insert_ops": rows,
        "lookup_ops": lookups,
        "stats_calls": stats_calls,
        "insert_wall_s": round(insert_wall, 6),
        "insert_cpu_s": round(insert_cpu, 6),
        "insert_per_s": round(rows / insert_wall, 1)
        if insert_wall > 0
        else None,
        "insert_us": round(insert_wall / rows * 1e6, 2),
        "insert_cpu_us": round(insert_cpu / rows * 1e6, 2),
        "lookup_wall_s": round(lookup_wall, 6),
        "lookup_cpu_s": round(lookup_cpu, 6),
        "lookup_per_s": round(lookups / lookup_wall, 1)
        if lookup_wall > 0
        else None,
        "lookup_us": round(lookup_wall / lookups * 1e6, 2),
        "lookup_cpu_us": round(lookup_cpu / lookups * 1e6, 2),
        "stats_total_ms": round(stats_wall * 1000.0, 2),
        "stats_first_ms": round(first_ms, 2),
        "stats_warm_avg_ms": round(
            max(0.0, stats_wall - first_ms / 1000.0)
            / max(1, stats_calls - 1)
            * 1000.0,
            3,
        ),
        "row_count": int(stats["row_count"]),
        "page_count": int(stats["page_count"]),
        "file_bytes": int(stats["file_bytes"]),
        "bytes_per_row": round(
            stats["file_bytes"] / max(1, rows), 1
        ),
        "pages_per_1000_rows": round(
            stats["page_count"] / rows * 1000.0, 1
        ),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Fixed-workload reliable v2 vs legacy v1 cold-history "
            "performance benchmark (JSON)."
        )
    )
    parser.add_argument(
        "--output", help="Optional JSON output path (stdout default)."
    )
    parser.add_argument(
        "--claims", type=int, default=1500,
        help="Claim/finish rows (default: 1500).",
    )
    parser.add_argument(
        "--lookups", type=int, default=5000,
        help="Lookup operations (default: 5000).",
    )
    parser.add_argument(
        "--stats-calls", type=int, default=30,
        help="Stats calls at full row count (default: 30).",
    )
    parser.add_argument(
        "--invoke-count", type=int, default=400,
        help="Runtime sequential invokes (default: 400).",
    )
    parser.add_argument(
        "--page-size", type=int, default=4096,
        help="SQLite page size (default: 4096).",
    )
    parser.add_argument(
        "--max-pages", type=int, default=8192,
        help="SQLite max pages (default: 8192).",
    )
    parser.add_argument(
        "--v1-rows", type=int, default=1500,
        help="Legacy v1 comparison rows (default: 1500).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(
            sys.argv[1:] if argv is None else argv
        )
    except SystemExit as exc:
        return int(exc.code or 2)
    for name, value in (
        ("claims", args.claims),
        ("lookups", args.lookups),
        ("stats_calls", args.stats_calls),
        ("invoke_count", args.invoke_count),
        ("v1_rows", args.v1_rows),
    ):
        if value < 1:
            print(f"{name} must be >= 1", file=sys.stderr)
            return 2
    if args.page_size not in (512, 1024, 2048, 4096):
        print("invalid page size", file=sys.stderr)
        return 2
    if args.max_pages < 32:
        print("max_pages must be >= 32", file=sys.stderr)
        return 2
    run_dir = Path(
        tempfile.mkdtemp(prefix=".rp", dir=str(ROOT_DIR))
    )
    os.chmod(run_dir, 0o700)
    output_path: Path | None = None
    if args.output:
        output_path = Path(args.output).expanduser()
        if not output_path.is_absolute():
            output_path = (
                Path.cwd() / output_path
            ).resolve()
        if str(output_path).startswith(
            str(run_dir.resolve()) + os.sep
        ):
            shutil.rmtree(run_dir, ignore_errors=True)
            print(
                "--output must not be inside the benchmark run directory",
                file=sys.stderr,
            )
            return 2
    started_at = time.time()
    cleanup_errors: list[str] = []
    temp_removed = False
    try:
        rss_start = _rss_bytes()
        reliable = _run_reliable_store(
            run_dir,
            claims=args.claims,
            lookups=args.lookups,
            stats_calls=args.stats_calls,
            page_size=args.page_size,
            max_pages=args.max_pages,
        )
        runtime = _run_runtime(
            run_dir,
            invokes=args.invoke_count,
            page_size=args.page_size,
            max_pages=args.max_pages,
        )
        legacy = _run_v1(
            run_dir,
            rows=args.v1_rows,
            lookups=args.lookups,
            stats_calls=args.stats_calls,
            page_size=args.page_size,
            max_pages=args.max_pages,
        )
        rss_peak = max(rss_start, _rss_bytes())
        status = "passed"
    except BaseException as exc:
        reliable = {}
        runtime = {}
        legacy = {}
        rss_start = _rss_bytes()
        rss_peak = rss_start
        status = "failed"
        cleanup_errors.append(
            f"{type(exc).__name__}: {exc}"
        )
    finally:
        try:
            shutil.rmtree(run_dir)
            temp_removed = not run_dir.exists()
        except OSError as exc:
            cleanup_errors.append(
                f"temp_cleanup:{type(exc).__name__}:{exc}"
            )
    evidence = {
        "tool": "reliable_history_perf",
        "schema_version": 1,
        "status": status,
        "parameters": {
            "claims": args.claims,
            "lookups": args.lookups,
            "stats_calls": args.stats_calls,
            "invoke_count": args.invoke_count,
            "v1_rows": args.v1_rows,
            "page_size": args.page_size,
            "max_pages": args.max_pages,
        },
        "results": {
            "reliable_v2_store": reliable,
            "reliable_v2_runtime": runtime,
            "legacy_v1_store": legacy,
        },
        "process": {
            "python": sys.version.split()[0],
            "rss_start_bytes": rss_start,
            "rss_peak_bytes": rss_peak,
            "rss_delta_bytes": rss_peak - rss_start,
        },
        "cleanup": {
            "temp_dir_removed": temp_removed,
            "errors": cleanup_errors,
        },
        "elapsed_s": round(time.time() - started_at, 3),
    }
    text = json.dumps(
        evidence,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if output_path is not None:
        try:
            output_path.parent.mkdir(
                parents=True, exist_ok=True
            )
            output_path.write_text(
                text + "\n", encoding="utf-8"
            )
        except OSError as exc:
            print(
                f"cannot write output: {exc}", file=sys.stderr
            )
            return 2
        print(
            "reliable_history_perf: "
            f"{status} elapsed={evidence['elapsed_s']:.3f}s "
            f"claim_us={reliable.get('claim_us')} "
            f"finish_us={reliable.get('finish_us')} "
            f"lookup_us={reliable.get('lookup_us')} "
            f"stats_warm_ms="
            f"{reliable.get('stats_warm_avg_ms')} "
            f"bytes_per_row={reliable.get('bytes_per_row')} "
            f"evidence={output_path}"
        )
    else:
        print(text)
    return 0 if status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

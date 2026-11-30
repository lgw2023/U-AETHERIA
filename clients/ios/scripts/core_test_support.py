"""Owned Core fixtures and durable evidence checks for IOS-04 acceptance."""

from contextlib import contextmanager, ExitStack
import hashlib
import json
from pathlib import Path
import sys


IOS_ROOT = Path(__file__).resolve().parents[1]
if str(IOS_ROOT) not in sys.path:
    sys.path.insert(0, str(IOS_ROOT))
from core_bridge import CoreBridge


def verify_core_audit(report, *, expected_submissions, dropped=False):
    """Require actual process/SQLite evidence, not just an HTTP success count."""
    for key in ("host_started", "core_ready", "operation_ids_unique",
                "all_operations_in_scope", "admitted_requests_match_ledger",
                "successful_posts_match_ledger", "history_matches_operations"):
        if report.get(key) is not True:
            raise RuntimeError(f"Core evidence failed: {key}")
    if report.get("requests_truncated") is not False:
        raise RuntimeError("Core evidence failed: request history is incomplete")
    if report.get("operation_count") != expected_submissions:
        raise RuntimeError("Core evidence failed: unexpected durable operation count")
    admissions = report.get("admissions", [])
    counts = report.get("submissions_per_operation", {})
    if (len(admissions) != expected_submissions or len(counts) != expected_submissions
            or any(count != 1 for count in counts.values())):
        raise RuntimeError("Core evidence failed: a submit was missing or repeated")
    if report.get("submit_response_dropped") is not dropped:
        raise RuntimeError("Core evidence failed: response-loss fixture did not match")
    cleanup = report.get("cleanup") or {}
    for key in ("http_closed", "host_stopped", "core_processes_stopped", "private_state_removed"):
        if cleanup.get(key) is not True:
            raise RuntimeError(f"Core cleanup failed: {key}")


def verify_probe_records(records, audits):
    """Join independently observed Swift identities/content to actual SQLite rows."""
    if [record.get("scenario") for record in records] != [
        "normal", "cancel", "recovery", "lost-submit-response"
    ]:
        raise RuntimeError("Core probe did not execute all four expected scenarios")
    rows = {row["id"]: row for audit in audits for row in audit["operations"]}
    if len(rows) != 4 or len({record.get("operation") for record in records}) != 4:
        raise RuntimeError("Core probe identities are missing or duplicated")
    for record in records:
        row = rows.get(record.get("operation"))
        if row is None or row["turn_id"] != record.get("turn_id") or record.get("submission_count") != 1:
            raise RuntimeError("Swift operation/turn does not match Core SQLite")
        authority = next(audit for audit in audits if any(item["id"] == row["id"] for item in audit["operations"]))
        if record.get("core_generation") not in authority.get("core_generations", []):
            raise RuntimeError("Swift Core generation was not observed at the authority")
        text = record.get("submitted_text")
        response = record.get("response")
        if not isinstance(text, str) or (response is not None and not isinstance(response, str)):
            raise RuntimeError("Invalid probe content evidence")
        digest = lambda value: hashlib.sha256(value.encode()).hexdigest() if value is not None else None
        if row["input_sha256"] != digest(text) or row["response_sha256"] != digest(response):
            raise RuntimeError("Swift input/response differs from Core SQLite")
        expected = "completed" if record["scenario"] in ("normal", "lost-submit-response") else "cancelled"
        if row["turn_state"] != expected:
            raise RuntimeError("Unexpected authoritative Core terminal state")
        history = [item for item in authority["history"] if item["operation"] == row["id"]]
        users = [item for item in history if item["kind"] == "user"]
        assistants = [item for item in history if item["kind"] == "assistant"]
        if len(users) != 1 or users[0]["content_sha256"] != digest(text):
            raise RuntimeError("Core history does not contain exactly one matching user message")
        if len(assistants) != (1 if expected == "completed" else 0):
            raise RuntimeError("Core history has an unexpected number of assistant messages")
        if assistants and assistants[0]["content_sha256"] != digest(response):
            raise RuntimeError("Core history response differs from Swift")


@contextmanager
def core_bridges(output):
    """Two isolated Core processes for the four native UI scenarios.

    Values remain in memory and the short-lived xctestrun only. They are never
    written into the public report. Each bridge retains a redacted SQLite audit.
    """
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    instances = []
    interrupted = False
    report = {"source": "independent-m0-host-core", "adapter": "mock", "status": "running"}
    try:
        with ExitStack() as stack:
            values = {}
            for name, dropped in (("normal", False), ("dropped-response", True)):
                bridge = CoreBridge(output_directory=output / name, drop_submit_response=dropped)
                instances.append((name, bridge, dropped))
                stack.enter_context(bridge)
                key = "AETHERIA_CORE_DROP_CONFIG" if dropped else "AETHERIA_CORE_CONFIG"
                values[key] = json.dumps(bridge.launch_configuration(), ensure_ascii=True, separators=(",", ":"))
            yield values
    except BaseException:
        interrupted = True
        report["status"] = "failed"
        raise
    finally:
        reports = []
        failures = []
        for name, bridge, dropped in instances:
            try:
                audit = bridge.audit()
                reports.append({"name": name, "audit": f"{name}/audit.json",
                                "operation_count": audit["operation_count"], "cleanup": audit["cleanup"]})
                verify_core_audit(audit, expected_submissions=1 if dropped else 3, dropped=dropped)
            except (RuntimeError, KeyError, OSError) as error:
                failures.append(str(error))
        report["bridges"] = reports
        report["evidence_verified"] = not interrupted and not failures and len(instances) == 2
        report["status"] = "passed" if report["evidence_verified"] else "failed"
        if failures:
            report["errors"] = failures
        (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        if failures and not interrupted:
            raise RuntimeError("Core fixture evidence or cleanup failed: " + "; ".join(failures))

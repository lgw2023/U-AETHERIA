"""Mac isolated Host/DSH, installed local model, loopback chat and versioned recall."""
import argparse
import asyncio
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from aetheria_m0.__main__ import request
from aetheria_m0.full_message_claim import INSTRUCTION, RULES
from aetheria_m0.identity import new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from m0.tests.cognitive_integration import conversation
from m0.tests.identity_integration import create, send, state
from m0.tests.integration import gone, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import ARCHIVE_PREFIX, Handler, provider


CASES = (
    ("reported", "小周说：\n我每天会去阳台给花浇水。", None),
    ("qualified", "我晚上会去阳台给花浇水\n但只限周末。", "我晚上会去阳台给花浇水\n但只限周末。"),
    ("independent", "我爱拍照，我晚上会去阳台给花浇水。", "我晚上会去阳台给花浇水。"),
)


async def turn(root, scope, text):
    operation = new_id()
    await send(root, scope, operation, text)
    await state(root, scope, operation, "completed")
    return operation


def memory_block(body):
    archives = [json.loads(line.removeprefix(ARCHIVE_PREFIX))
                for message in body["messages"] if message["role"] == "user"
                for part in Handler.texts(message["content"]) for line in part.splitlines()
                if line.startswith(ARCHIVE_PREFIX)]
    archive, = archives
    return archive.get("memory", [])


async def exercise_versions(root, db, endpoint, scope, owner, candidate, value, stages):
    other = await conversation(root, scope)
    char = {"character_id": scope["character_id"]}
    corrected = "我清晨会去阳台给花浇水"
    mid = None

    async def check(stage, version=None, content=None):
        before = len(endpoint.requests)
        question = "我的日常作息里，什么时候去阳台给花浇水？"
        operation = await turn(root, other, question)
        assert len(endpoint.requests) == before + 1
        body = endpoint.requests[-1]
        memory = memory_block(body)
        metadata, = db.execute("""SELECT b.metadata FROM context_builds b JOIN conversation_turns q
            ON q.context_session=b.session WHERE q.operation=? AND q.conversation_id=?""",
            (operation, other["conversation_id"])).fetchone()
        manifest = json.loads(metadata)["cognitive_manifest"]
        refs = manifest["included_refs"].get("memory", [])
        stages.append(dict(stage=stage, operation=operation, conversation=other["conversation_id"],
                           request=body, memory=memory, manifest_memory=refs))
        expected = [] if version is None else [{"type": "fact", "content": content}]
        assert memory == expected, (stage, memory, expected)
        assert [(r["memory_id"], r["version"]) for r in refs] == ([] if version is None else [(mid, version)])
        assert all(r.get("recall_receipt") and r.get("evidence") for r in refs)
        mapping = manifest["outbound_mapping"]["memory"]
        wanted = [] if version is None else [dict(memory_id=mid, version=version, outbound_path="memory[0]",
                                                 content_sha256=sha256(content.encode()).hexdigest())]
        assert mapping == wanted, (stage, mapping, wanted)
        stages[-1]["manifest_outbound_mapping"] = mapping

    async def review(target, action, version, **fields):
        return await request(root, "memory_review", **char, target_id=target, request_key=new_id(),
                             change=dict(action=action, expected_version=version, **fields))

    async def use(version, allow):
        fields = dict(**scope, owner_id=owner, memory_id=mid, memory_version=version)
        plan = await request(root, "assisted_recall_review", **fields)
        await request(root, "assisted_recall_set", **fields, review=plan["review"], allow=allow)

    await check("pending")
    mid = (await review(candidate, "accept", 1))["memory_id"]
    await check("accepted_v1")
    await use(1, True)
    await check("allowed_v1", 1, value)
    await review(mid, "correct", 1, content=corrected)
    await check("corrected_v2")
    await use(2, True)
    await check("allowed_v2", 2, corrected)
    await use(2, False)
    await check("revoked_v2")
    await use(2, True)
    await check("reallowed_v2", 2, corrected)
    await review(mid, "forget", 2)
    await check("forgotten")


async def wait_inference(root, scope, db, model_pids, stats):
    # Renewal reflects the available native surface. Never modify the production clock or quota.
    first_runtime = None
    async with asyncio.timeout(320):
        while True:
            await request(root, "proactive_presence", **scope, surface_id="native-fixture", available=True)
            runtime = await request(root, "status")
            pid = runtime["local_memory_model_pid"]
            if pid:
                if first_runtime is None:
                    first_runtime = time.monotonic()
                model_pids.add(pid)
                sample = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True)
                if sample.stdout.strip().isdigit():
                    rss = int(sample.stdout) * 1024
                    stats["rss_samples"] += 1
                    stats["max_sampled_model_rss_bytes"] = max(stats["max_sampled_model_rss_bytes"] or 0, rss)
            row = db.execute("SELECT * FROM continuous_attempts").fetchone()
            if row and row["status"] != "admitted" and not pid:
                stats["observed_model_span_seconds"] = (time.monotonic() - first_runtime
                                                       if first_runtime is not None else None)
                return dict(row)
            await asyncio.sleep(.2)


async def scenario(root, dsh, config_path, name, text, expected, endpoint, report):
    (root / "local-memory-model.json").write_bytes(config_path.read_bytes())
    chat = configure(root, endpoint, calls=16, categories=MEMORY_CATEGORIES)
    env = {**os.environ, chat["credential_ref"]: endpoint.key}
    endpoint.responder = lambda message, archive: "普通合成回复"
    baseline = len(endpoint.requests)
    owned, model_pids = set(), set()
    resources = dict(rss_samples=0, max_sampled_model_rss_bytes=None, observed_model_span_seconds=None,
                     poll_seconds=.2)
    report.update(source=text, resources=resources, recall_stages=[], chat_endpoint=chat["endpoint"])
    try:
        with host(root, dsh, env) as proc:
            first = await ready(root)
            assert first["host_pid"] == proc.pid
            owned.update(first[k] for k in ("host_pid", "core_pid", "dsh_pid"))
            _, scope = await create(root, "本机发现合成验收角色")
            owner = (await request(root, "owner"))["owner_id"]
            async def cognition(method, **kw):
                return await request(root, "cognition_" + method, **scope, owner_id=owner, **kw)
            status = await cognition("status")
            assert status["mode"] == "closed"
            await cognition("mode", mode="local", revision=status["revision"])
            plan = await cognition("local_review", maximum=1, days=1)
            assert plan["purpose"] == "local_full_message"
            report["binding"] = {k: plan[k] for k in ("provider", "model", "model_sha256", "runtime_sha256", "purpose")}
            await cognition("local_authorize", maximum=1, days=1, review=plan["review"])
            assert len(endpoint.requests) == baseline
            db_url = (root / "core.sqlite").as_uri() + "?mode=ro"
            with closing(sqlite3.connect(db_url, uri=True)) as db:
                db.row_factory = sqlite3.Row
                start = time.monotonic()
                op = await turn(root, scope, text)
                assert len(endpoint.requests) == baseline + 1
                attempt = await wait_inference(root, scope, db, model_pids, resources)
                report["chat_to_settled_seconds"] = time.monotonic() - start
                report["attempt"] = attempt
                event, source = db.execute("""SELECT x.source_event_id,h.content FROM conversation_history h
                    JOIN experience_sources x ON x.history_seq=h.seq AND x.operation=h.operation
                    WHERE h.kind='user' AND h.operation=?""", (op,)).fetchone()
                assert source == text and event == attempt["source_event_id"]
                expected_hash = sha256((INSTRUCTION + "\0" + text).encode()).hexdigest()
                assert expected_hash == attempt["input_hash"]
                result = db.execute("""SELECT r.*,s.start,s.end FROM continuous_results r
                    LEFT JOIN local_discovery_spans s USING(evidence_id) WHERE r.attempt_id=?""",
                    (attempt["attempt_id"],)).fetchone()
                metric = db.execute("SELECT model_kind,core_validated FROM local_discovery_metrics WHERE attempt_id=?",
                                    (attempt["attempt_id"],)).fetchone()
                report["result"] = dict(result) if result else None
                report["metrics"] = dict(metric) if metric else None
                report["model_sent"] = int(attempt["sent_at"] is not None)
                report["model_proposals"] = int(metric["model_kind"] == "fact") if metric else None
                report["core_validated"] = int(metric["core_validated"]) if metric else None
                assert report["model_sent"] == 1 and metric is not None, attempt
                assert len(endpoint.requests) == baseline + 1 and not endpoint.discovery_requests
                if expected is None:
                    assert not (result and result["candidate_id"]), result
                    assert not metric["core_validated"]
                    assert (metric["model_kind"], attempt["status"]) in (
                        ("no_candidate", "no_candidate"), ("fact", "invalid_output")), (dict(metric), attempt)
                else:
                    assert attempt["status"] == "candidate" and result and result["candidate_id"], attempt
                    assert metric["model_kind"] == "fact" and metric["core_validated"]
                    assert result["rules_version"] == RULES and result["model"] == plan["model"]
                    assert result["quote"] == text[result["start"]:result["end"]] == expected
                    assert result["proposed_value"] in (expected, expected.rstrip("。！!"))
                    topic, status = db.execute("SELECT topic,status FROM memory_candidates WHERE id=?",
                                               (result["candidate_id"],)).fetchone()
                    assert (topic, status) == ("schedule.routine", "pending")
                    if name == "independent":
                        current = await cognition("status")
                        await cognition("mode", mode="paused", revision=current["revision"])
                        await exercise_versions(root, db, endpoint, scope, owner, result["candidate_id"],
                                                result["proposed_value"], report["recall_stages"])
                assert (await request(root, "status"))["local_memory_model_pid"] is None
            await request(root, "stop")
            assert proc.wait(timeout=15) == 0
    finally:
        report["chat_loopback_posts"] = len(endpoint.requests) - baseline
        refs = [ref for stage in report["recall_stages"] for ref in stage["manifest_memory"]]
        report["included_version_references"] = len(refs)
        report["distinct_included_versions"] = len({(r["memory_id"], r["version"]) for r in refs})
        report["observed_model_pids"] = sorted(model_pids)
        for pid in sorted(owned | model_pids):
            await gone(pid)
        report["verified_gone_pids"] = sorted(owned | model_pids)
        report["host_socket_retired"] = not (root / "host.sock").exists()
        assert report["host_socket_retired"]


async def run(args):
    args.output.parent.mkdir(parents=True, exist_ok=True)
    config = args.model_config.resolve(strict=True)
    dsh = args.dsh.resolve(strict=True)
    report = dict(run_type=args.run_type, model_config_sha256=sha256(config.read_bytes()).hexdigest(), cases={})
    # Separate databases avoid the ten-minute interval without changing runtime behavior.
    for name, text, quote in CASES:
        case = report["cases"][name] = {}
        try:
            with tempfile.TemporaryDirectory(dir="/tmp", prefix="ua-memory-") as path, provider() as endpoint:
                await scenario(Path(path), dsh, config, name, text, quote, endpoint, case)
            case["passed"] = True
        except Exception as exc:
            case.update(passed=False, error=f"{type(exc).__name__}: {exc}")
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    report["passed"] = all(c["passed"] for c in report["cases"].values())
    report["totals"] = {}
    for field in ("model_sent", "model_proposals", "core_validated", "included_version_references",
                  "distinct_included_versions", "chat_loopback_posts"):
        values = [case.get(field) for case in report["cases"].values()]
        report["totals"][field] = sum(values) if all(v is not None for v in values) else None
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report["passed"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", type=Path, required=True)
    cli.add_argument("--model-config", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--run-type", choices=("real-model", "fixture-runtime"), default="real-model")
    raise SystemExit(0 if asyncio.run(run(cli.parse_args())) else 1)

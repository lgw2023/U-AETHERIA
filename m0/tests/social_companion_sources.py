"""Exercise daily source admission through synthetic user submissions and real local IPC."""
import argparse
import asyncio
from contextlib import closing
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from aetheria_m0.__main__ import request
from m0.tests.identity_integration import create, expect_rejected, history, seeing_delta, send, state
from m0.tests.integration import host
from m0.tests.provider import provider


async def exercise(root, config, endpoint):
    async with host(root, endpoint, config):
        _, scope = await create(root, "A24 合成角色甲")
        _, peer = await create(root, "A24 合成角色乙")
        owner = (await request(root, "owner"))["owner_id"]
        char = scope["character_id"]
        submissions = []

        async def extract(text, *, target=scope, cancel=False):
            operation = uuid4().hex
            gate = endpoint.hold(text) if cancel else None
            try:
                await send(root, target, operation, text)
                if cancel:
                    await seeing_delta(root, target, operation)
                    await request(root, "cancel", operation=operation, **target)
                terminal = "cancelled" if cancel else "completed"
                await state(root, target, operation, terminal)
            finally:
                if gate:
                    gate.set()
            event, = [r for r in await history(root, target) if r["operation"] == operation and r["kind"] == "user"]
            result = await request(root, "memory_extract", character_id=target["character_id"],
                                   allow=True, source_event_id=event["source_event_id"])
            submissions.append(dict(operation=operation, state=terminal, source=event["source_event_id"],
                                    candidate=result["candidate_id"]))
            return result["candidate_id"]

        async def approve(candidate, character=char):
            return await request(root, "memory_review", character_id=character, target_id=candidate,
                                 request_key=uuid4().hex, change={"action":"accept", "expected_version":1})

        def evaluate(memory, domain="relationship", **override):
            change = dict(action="evaluate", expected_version=0, memory_id=memory["memory_id"],
                          memory_version=memory["memory_version"], allow=True)
            if domain == "relationship":
                change["dimension"] = "familiarity"
            return dict(owner_id=owner, character_id=char, permission_version=1, request_key=uuid4().hex,
                        domain=domain, change={**change, **override})

        for text in ("我猜我们一起完成了阅读计划", "……", "我现在不想聊天", "我离线了三天",
                     "我为订阅付费了", "我最近很少来了", "我刚切换了窗口", "我回来了"):
            assert await extract(text) is None
        restricted = await extract("我们一起完成了阅读计划，密码12345")
        await expect_rejected(root, "sensitive", "memory_review", character_id=char, target_id=restricted,
                              request_key=uuid4().hex, change={"action":"accept","expected_version":1})
        preference = await approve(await extract("我喜欢茶"))
        assert (await request(root, "social_apply", **evaluate(preference)))["status"] == "no_signal"
        await expect_rejected(root, "evidence_unavailable", "social_apply", **evaluate(preference,"emotion"))

        completed = await extract("我们核对过分工，也都按约定完成了任务")
        cancelled = await extract("我们一起核对了分工，也都完成了约定的任务", cancel=True)
        assert completed == cancelled
        joint = await approve(completed)
        insufficient = await request(root, "social_apply", **evaluate(joint))
        assert insufficient == {"status":"insufficient_evidence", "candidate_id":None}
        await expect_rejected(root, "invalid_request", "social_apply", **evaluate(joint, allow=False))

        external = (await request(root, "memory_external_create", character_id=char, label="合成外部主体"))["subject_actor_id"]
        record = await approve(await extract(f"我记录对象[{external}]和你一起核对了拼图步骤"))
        await expect_rejected(root, "evidence_unavailable", "social_apply", **evaluate(record))
        foreign = await approve(await extract("我们一起完成了阅读计划", target=peer), peer["character_id"])
        await expect_rejected(root, "evidence_unavailable", "social_apply", **evaluate(foreign,"emotion"))
        snapshot = await request(root, "social_status", owner_id=owner, character_id=char)
        assert snapshot["relationship"]["version"] == snapshot["emotion"]["version"] == 0
        assert not any(item["enabled"] for item in snapshot["settings"].values())
        assert len(endpoint.requests) == len(submissions)
        with closing(sqlite3.connect((root/"core.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
            operations = db.execute("SELECT count(*) FROM operations").fetchone()[0]
            attempts = db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0]
            ordinary_live = db.execute("SELECT count(*) FROM live_admissions").fetchone()[0]
        assert operations == len(submissions) and attempts == ordinary_live == 0
        return dict(submissions=submissions, relationship=insufficient, explicit_http=len(submissions),
                    management_http=0, model_admissions=attempts, ordinary_live_admissions=ordinary_live,
                    real_provider_http=0, settings=snapshot["settings"])


async def main(config):
    config.output.mkdir(mode=0o700)
    root = config.output/"core"
    root.mkdir(mode=0o700)
    with provider() as endpoint:
        report = await exercise(root,config,endpoint)
    (config.output/"summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("node","dsh","output"):
        parser.add_argument("--"+field, type=Path, required=True)
    asyncio.run(main(parser.parse_args()))

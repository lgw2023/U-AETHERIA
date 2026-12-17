"""Local loopback only. Restart Core against the same isolated ledger per synthetic chain."""
import argparse
import asyncio
from contextlib import asynccontextmanager, closing
import json
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.core import Core
from aetheria_m0.identity import new_id, Rejected
from aetheria_m0.live import MEMORY_CATEGORIES, read_route
from aetheria_m0.memory_extraction_v3 import SCHEMA, INSTRUCTION
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.model_gateway_integration import submit, completed
from m0.tests.proactive_generation_races import Scenario
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card, source


@asynccontextmanager
async def boot(root, endpoint, dsh, char=None):
    with closing(Store(root / "core.sqlite")) as store:
        scope = scopes_card(store, char) if char else new_conversation(store)[1]
        core = Core(SimpleNamespace(adapter="live", state=root, node=shutil.which("node"), dsh=dsh,
                    provider_port=None, fixture_faults=False, persona_context=False, social_context=False), store)
        core.settings.boot()
        try:
            await asyncio.wait_for(core.runtime_started.wait(), 18)
            assert core.runtime_state == "ready" and core.schema_v2
            yield Scenario(core, endpoint, scope)
        finally:
            await core.assisted.stop()
            await core.generation_driver.stop()
            core.runtime.cancel()
            await asyncio.gather(core.runtime, return_exceptions=True)
            await core.gateway.close()


def route(root, endpoint):
    cfg = configure(root, endpoint, categories=MEMORY_CATEGORIES)
    cfg.update(version=2, model="deepseek-flash", thinking_effort="low", max_output_tokens=8192,
               role_schema="semantic_roles_v1", reply_schema="grounded_reply_v3")
    path = root / "live-route.json"
    path.write_text(json.dumps(cfg))
    cfg["approved_scope"] = read_route(root).grant
    path.write_text(json.dumps(cfg))
    return cfg


def transitions(kind, n):
    person = dict(external_id="p1", mention="阿桐")
    project = ("木刻", "赛艇", "花艺", "编曲", "星图", "陶艺", "剪纸", "速写", "舞台", "口琴", "修表", "风筝")[n]
    if kind == "event":
        actor, recipient = (person, "owner") if n % 2 else ("owner", person)
        who, other = ("阿桐", "我") if n % 2 else ("我", "阿桐")
        for state, verb in (("intended", "想教"), ("planned", "打算教"),
                            ("changed", "改到下午教") if n % 3 else ("in_progress", "正在教"),
                            ("cancelled", "取消了教") if n % 4 == 1 else ("completed", "教完了")):
            suffix = "的安排" if state == "cancelled" else ""
            yield f"{who}{verb}{other}{project}{suffix}。", dict(
                phase=state, actor=actor, action="教学", object=project, recipient=recipient)
    elif kind == "relation":
        for state, relation in zip(("confirmed", "corrected", "ended", "confirmed"),
                                   ("学员", "同伴", "前同伴", "指导员")):
            who, other = ("阿桐", "我") if n % 2 else ("我", "阿桐")
            start, end = (person, "owner") if n % 2 else ("owner", person)
            yield f"{who}是{other}在{project}班的{relation}。", {
                "from": start, "to": end, "state": state, "relation": relation,
                "direction": "mutual" if relation == "同伴" else "directed"}
    else:
        for state, action in zip(("open", "deferred", "open", "withdrawn" if n % 2 else "completed"),
                                 ("约好", "推迟了", "重新约好", "取消了" if n % 2 else "完成了")):
            yield f"我和阿桐{action}{project}练习。", dict(holder="owner", counterparty=person, commitment=project+"练习",
                                                   loop_kind="agreement", state=state)


async def call(s, method, **fields):
    return await s.core.command(dict(method=method, **s.scope._asdict(), **fields))


async def step(s, kind, text, fields, mid, revision, previous):
    speech = dict(schema="grounded_reply_v3", parts=[dict(kind="feeling", text="我有点好奇。")])
    proposal = dict(schema=SCHEMA, kind=kind, quote=text, evidence_id="source", speaker="owner",
                    modality="asserted", content=text, **fields)
    s.endpoint.responder = lambda *_: json.dumps(speech)
    op = await submit(s, text)
    await completed(s, op)
    assert s.core.store.get(op)["response"] == "我有点好奇。"
    sid = s.db.execute("""SELECT x.source_event_id FROM experience_sources x
        JOIN conversation_history h ON h.seq=x.history_seq WHERE x.operation=? AND h.kind='user'""", (op,)).fetchone()[0]
    s.endpoint.responder = lambda *_: json.dumps(proposal)
    params = dict(source_event_id=sid, start=0, end=len(text), renderer_pid=os.getpid(), request_key=new_id())
    target = dict(memory_id=mid, memory_version=revision) if mid else {}
    method = "assisted_update_preview" if mid else "assisted_preview"
    preview = await call(s, method, **params, **target)
    assert preview["used"] == revision and preview["discovery_rules"] == SCHEMA
    if not revision:
        await call(s, "assisted_authorize", review=preview["review"], max_calls=4)
        preview = await call(s, method, **params)
    before = len(s.endpoint.requests)
    await call(s, "assisted_confirm", preview=preview["preview"], **params)
    await asyncio.wait_for(s.core.assisted.task, 8)
    receipt = await call(s, "assisted_confirm", preview=preview["preview"], **params)
    assert receipt["status"] == "candidate" and receipt["sent_at"], receipt
    request, = s.endpoint.requests[before:]
    assert request == dict(model="deepseek-flash", max_tokens=8192, stream=True, system=INSTRUCTION,
                           messages=[dict(role="user", content=[dict(type="text", text=text)])],
                           thinking={"type": "enabled"}, output_config={"effort": "low"})
    cid = receipt["candidate_id"]
    item = await call(s, "memory_inspect", candidate_id=cid)
    detail = item["typed"]
    assert detail["payload"]["quote"] == text
    if mid:
        assert detail["previous"] == previous
    review = dict(stamp=detail["stamp"], payload=detail["payload"], parents=[],
                  people={"p1": previous["people"]["p1"] if mid else "new"})
    change = dict(action="update" if mid else "accept", expected_version=1, typed=review)
    result = await call(s, "memory_review", target_id=cid, request_key=new_id(), change=change)
    assert result["memory_version"] == revision + 1 and (not mid or result["memory_id"] == mid)
    assert not (await call(s, "memory_search"))["items"]
    item, = (await call(s, "memory_search", query={"include_typed": True}))["items"]
    assert item["version"] == revision + 1 and item["content"] == text
    return result["memory_id"], item["typed"]


async def chain(kind, n, dsh):
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh) as s:
                scope = s.scope
                mid = previous = None
                for i, (text, fields) in enumerate(transitions(kind, n)):
                    mid, previous = await step(s, kind, text, fields, mid, i, previous)
                    if i == 2:
                        prior = dict(memory_id=mid, memory_version=3)
                        grant = await call(s, "assisted_recall_review", **prior)
                        await call(s, "assisted_recall_set", **prior, review=grant["review"], allow=True)
                assert not s.db.execute("SELECT 1 FROM assisted_recall WHERE enabled=1").fetchone()
                assert len(endpoint.requests) == 8
            async with boot(root, endpoint, dsh, scope.character_id) as s:
                assert scope.conversation_id != s.scope.conversation_id
                row, = (await call(s, "memory_search", query={"include_typed": True}))["items"]
                assert row["typed"] == previous and row["id"] == mid and row["version"] == 4
                target = dict(memory_id=mid, memory_version=4)
                if kind == "open_loop":
                    try:
                        await call(s, "assisted_recall_review", **target)
                    except Rejected as exc:
                        assert str(exc) == "evidence_unavailable"
                    else:
                        raise AssertionError("closed loop authorized")
                else:
                    grant = await call(s, "assisted_recall_review", **target)
                    assert not grant["enabled"]
                    await call(s, "assisted_recall_set", **target, review=grant["review"], allow=True)
                    assert (await call(s, "assisted_recall_review", **target))["enabled"]
                    await call(s, "assisted_recall_set", **target, review="", allow=False)
                    assert not (await call(s, "assisted_recall_review", **target))["enabled"]
                await call(s, "memory_review", target_id=mid, request_key=new_id(),
                           change=dict(action="forget", expected_version=4))
                assert not (await call(s, "memory_search", query={"include_typed": True}))["items"]
                assert len(endpoint.requests) == 8 and not s.db.execute("PRAGMA foreign_key_check").fetchall()
                assert s.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            print(json.dumps(dict(kind=kind, case=n, versions=4, local_posts=8, restart=True,
                                  recall="closed" if kind == "open_loop" else "revoked", forgotten=True)), flush=True)


async def revocations(dsh):
    """Check the independent review, send guard, foreground priority and spent allowance."""
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh) as s:
                driver = s.core.assisted
                plain, old_budget, binding = s.driver.binding(s.scope, purpose="memory_extraction")
                review, budget, actual = driver.binding(s.scope)
                assert review != plain and old_budget == budget and binding["max_tokens"] == 256
                assert actual["max_tokens"] == 8192 and actual["raw_limit"] == 8*1024*1024
                with patch.object(s.core, "gateway", None):
                    try:
                        driver.binding(s.scope)
                    except Rejected as exc:
                        assert str(exc) == "live_unavailable"
                    else:
                        raise AssertionError("dedicated transport fallback")
                try:
                    await call(s, "assisted_authorize", review=driver.authorization_review(s.scope, plain), max_calls=4)
                except Rejected:
                    pass
                else:
                    raise AssertionError("legacy grant reused")
                for index, case in enumerate(("before", "after", "cancel", "foreground")):
                    text = f"我约了阿桐去看第{index+1}场演出。"
                    sid = source(s.core.store, s.scope, new_id(), text)
                    selection = dict(source_event_id=sid, start=0, end=len(text), renderer_pid=os.getpid(),
                                     request_key=new_id())
                    preview = await call(s, "assisted_preview", **selection)
                    assert preview["used"] == index
                    await call(s, "assisted_authorize", review=preview["review"], max_calls=4)
                    preview = await call(s, "assisted_preview", **selection)
                    endpoint.responder = lambda *_: json.dumps(dict(schema=SCHEMA, kind="none"))
                    transport = s.core.gateway.transport
                    original = transport.post
                    gate = endpoint.hold(text, before_text=True) if case in ("cancel", "foreground") else None

                    async def intercept(*args):
                        if case == "before":
                            await call(s, "assisted_disable")
                        response = await original(*args)
                        if case == "after":
                            await call(s, "assisted_disable")
                        return response

                    try:
                        with patch.object(transport, "post", intercept):
                            await call(s, "assisted_confirm", preview=preview["preview"], **selection)
                            task = driver.task
                            if gate:
                                await s.wait(lambda: endpoint.requested[text], renew=False)
                                if case == "cancel":
                                    await call(s, "assisted_cancel", request_key=selection["request_key"])
                                else:
                                    endpoint.responder = lambda *_: json.dumps(dict(schema="grounded_reply_v3",
                                                        parts=[dict(kind="feeling", text="有点惊喜。")]))
                                    op = await submit(s, "刚刚遇到了两只松鼠。")
                                    await completed(s, op)
                                    assert not gate.is_set()
                            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 8)
                    finally:
                        if gate:
                            gate.set()
                    result = await call(s, "assisted_receipt", request_key=selection["request_key"])
                    assert result["status"] in ("authorization_changed", "cancelled", "invalidated"), result
                    assert int(result["sent_at"] is not None) == endpoint.requested[text] == int(case != "before")
                    assert not s.db.execute("SELECT 1 FROM assisted_results").fetchone()
                    assert driver.spent(budget) == index+1
                    print(json.dumps(dict(race=case, sent=endpoint.requested[text], spent=index+1,
                                          status=result["status"], late_results=0)), flush=True)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsh", required=True, type=Path)
    parser.add_argument("--cases", type=int, default=12, choices=range(1, 13))
    args = parser.parse_args()
    await revocations(args.dsh)
    for n in range(args.cases):
        for kind in ("event", "relation", "open_loop"):
            await chain(kind, n, args.dsh)


if __name__ == "__main__":
    asyncio.run(main())

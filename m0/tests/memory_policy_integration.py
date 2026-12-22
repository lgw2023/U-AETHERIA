"""Role consent, batch races, publication and single-item denials on a loopback SDK."""
import asyncio
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from aetheria_m0.identity import new_id, now_ms, Rejected
from aetheria_m0.batch_protocol import SCHEMA
from m0.tests import batch_memory_integration as batch
from m0.tests.model_gateway_integration import cognition, completed, submit
from m0.tests.test_memory import source, scopes_card
from m0.tests.typed_memory_integration import call

DEFAULT = dict(preference=dict(auto=True, chat=True), plan=dict(auto=True, chat=True),
               people=dict(auto=False, chat=False))


def enable(s, categories=DEFAULT, limit=60):
    if cognition(s, "status")["mode"] == "closed":
        cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    options = dict(limit=limit, categories=categories)
    preview = cognition(s, "policy_review", **options)
    return cognition(s, "policy_authorize", review=preview["review"], **options)["batch"]


async def scenario(s, realtime=False):
    db, driver = s.db, s.core.continuous
    assert not driver.memory.dev_continuous
    assert enable(s)["limit"] == 60
    driver.clock = s.core.store.cognition_clock = now_ms
    s.delivery("presence", available=True, cognition_idle=False)
    choice = dict(source=1, stance="habit", basis="explicit", content="我睡前习惯拼模型", actor="owner",
                  object="模型", action="拼", condition="睡前", phase="in_progress")
    plan = dict(source=1, stance="event", basis="explicit", content="我明天打算参观天文台", actor="owner",
                object="天文台", action="参观", time_quote="明天", phase="planned")
    text = "好累，我睡前习惯拼模型，明天打算参观天文台。"

    async def run(message, *items, live=False, verdict="pass", answer="好呀。"):
        if live:
            s.endpoint.responder = lambda *_: answer
            op = await submit(s, message)
            await completed(s, op)
            assert (await call(s, "conversation_status"))["pending_receipt"] == op
        else:
            source(s.core.store, s.scope, new_id(), message)
        with db:
            db.execute("UPDATE memory_inbox SET quiet_since=quiet_since-45000 WHERE state='pending'")
        repairs = []
        def respond(text, archive):
            if text.startswith("上次返回"):
                assert verdict is None
                failure, text = text.split("\n", 1)
                assert "顶层结构" in failure
                repairs.append(text)
            data = json.loads(text)
            if "claim" in data[0]:
                if "plans" in data[0]:
                    if len(data[0]["plans"]) == 1:
                        assert data[0]["operation"] in ("move", "cancel", "restore")
                        return json.dumps(dict(schema="memory_fidelity_v2", reviews=[
                            dict(id=data[0]["id"], reason="同一项", verdict=verdict, target=1)]))
                    assert set(data[0]["plans"]) == {"我明天去南门送花", "我明天去北门送书"}
                    assert len(data) == 1 and "memory_id" not in text
                    return json.dumps(dict(schema="memory_fidelity_v2", reviews=[
                        dict(id=data[0]["id"], reason="同一活动", verdict="pass",
                             target=data[0]["plans"].index("我明天去北门送书") + 1)]))
                if verdict is None:
                    return "{}"
                return json.dumps(dict(schema="memory_fidelity_v2",
                                       reviews=[dict(id=r["id"], reason="verified", verdict=verdict,
                                            **(dict(named=True, unique=True, consistent=True, ordinary=True)
                                               if "identity" in r else {})) for r in data]))
            return json.dumps(dict(schema=SCHEMA, items=items), ensure_ascii=False)
        s.endpoint.responder = respond
        last = driver.batches.task
        driver.tick()
        assert last != driver.batches.task
        await asyncio.wait_for(driver.batches.task, 15)
        current = db.execute("""SELECT * FROM memory_batches WHERE state NOT IN ('review_sent','format_sent')
                                ORDER BY rowid DESC LIMIT 1""").fetchone()
        if verdict is None:
            assert len(repairs) == 2 and repairs[0] == repairs[1]
            assert db.execute("""SELECT count(*) FROM memory_batches WHERE state='format_sent' AND sent_at IS NOT NULL
                                 AND attempt_id IN (?,?)""", tuple("format%d_review_" % i + current["attempt_id"]
                                                                 for i in (1, 2))).fetchone()[0] == 2
        assert current["state"] == "done", dict(current)
        return db.execute("""SELECT i.*,c.status,c.memory_id AS saved FROM memory_batch_items i
            LEFT JOIN memory_candidates c ON c.id=i.candidate_id WHERE batch_id=? ORDER BY item_no""",
            (current["attempt_id"],)).fetchall()

    a, b = await run(text, choice, plan, live=True)
    assert a["status"] == b["status"] == "accepted"
    async def receipt():
        return (await call(s, "conversation_status"))["memory_receipts"]
    assert "pending_receipt" not in await call(s, "conversation_status")
    pair, = (await receipt()).values()
    assert [r["memory_id"] for r in pair] == [a["saved"], b["saved"]] and pair[1]["plan_day"]
    assert db.execute("SELECT count(*) FROM eligible_assisted_recall").fetchone()[0] == 2
    assert cognition(s, "status")["batch"]["sent"] == 2
    print("ordinary automatic publication and scoped chat permissions OK", flush=True)


    from aetheria_m0.memory_policy import change
    from aetheria_m0.typed_memory import closure

    async def deny(mid):
        await call(s, "assisted_recall_set", memory_id=mid, memory_version=1, allow=False, review="")

    async def review(target, command):
        return await call(s, "memory_review", target_id=target, request_key=new_id(), change=command)

    async def correct(mid):
        detail = closure(driver.memory, s.scope[:2], 1, mid, 1)[mid, 1]
        await review(mid, dict(action="correct", expected_version=1, typed=dict(
            stamp=detail["stamp"], payload=dict(detail["payload"], content=detail["payload"]["content"]+"。"),
            people={}, parents=[])))

    def active(mid):
        return db.execute("SELECT * FROM eligible_assisted_recall WHERE memory_id=?", (mid,)).fetchall()

    first, = active(b["saved"])
    await correct(b["saved"])
    second, = active(b["saved"])
    assert second["version"] == 2 and second["receipt"] != first["receipt"]
    assert all(first[k] == second[k] for k in ("recipient", "binding_hash", "permission_version"))
    mid = a["saved"]
    await deny(mid)
    detail = closure(driver.memory, s.scope[:2], 1, mid, 1)[mid, 1]
    await review(mid, dict(action="correct", expected_version=1, typed=dict(
        stamp=detail["stamp"], payload=dict(detail["payload"], content="我睡前习惯拼模型。"),
        people={}, parents=[])))
    meta = db.execute("SELECT * FROM memory_version_policy WHERE memory_id=? AND version=2", (mid,)).fetchone()
    assert meta["category"] == "preference" and meta["stance"] == "habit" and meta["denied"]
    changed = dict(choice, content="我睡前不喜欢拼模型了", stance="dislike")
    (conflict,) = await run(changed["content"], changed, live=True)
    assert conflict["decision"] == "conflict", dict(conflict)
    op, line = next((op, lines[0]) for op, lines in (await receipt()).items() if lines[0]["status"] == "conflict")
    args = dict(operation=op, candidate_id=line["candidate_id"], token=line["token"], choice="update")
    cognition(s, "resolve", **args)
    try:
        cognition(s, "resolve", **args)
    except Rejected as error:
        assert str(error) == "version_conflict"
    else:
        raise AssertionError("stale click")
    assert not db.execute("SELECT 1 FROM eligible_assisted_recall WHERE memory_id=?", (mid,)).fetchone()
    print("correction inherits metadata, explicit denial survives conflict confirmation")

    moved = dict(plan, content="天文台改到后天参观", time_quote="后天")
    echo = dict(moved, content="后天在天文台参观一整天")
    candidate, duplicate = await run("明天参观天文台改到后天，后天一整天都在那。", moved, echo, live=True)
    assert duplicate["decision"] == "duplicate" and duplicate["candidate_id"] == candidate["candidate_id"]
    assert candidate["decision"] == "conflict" and candidate["memory_id"] == b["saved"]
    op, line = next((op, r) for op, group in (await receipt()).items() for r in group
                    if r.get("candidate_id") == candidate["candidate_id"])
    assert line["plan_day"] == (datetime.now() + timedelta(days=2)).date().isoformat()
    cognition(s, "resolve", operation=op, candidate_id=line["candidate_id"], token=line["token"], choice="update")
    assert active(b["saved"])[0]["version"] == 3
    updated = closure(driver.memory, s.scope[:2], 1, b["saved"], 3)
    assert updated[b["saved"], 3]["plan_day"] == line["plan_day"]
    print("confirmed reschedule replaces previous day with reviewed date")

    later = dict(moved, content="天文台改到大后天", time_quote="大后天")
    sooner = dict(moved, content="天文台改到明天", time_quote="明天")
    options = await run("天文台改到大后天，还是改到明天？", later, sooner, live=True)
    assert len(options) == 2 and all(row["decision"] == "conflict" for row in options)
    pending = {row["candidate_id"] for row in options}
    assert all(r.get("candidate_id") not in pending for group in (await receipt()).values() for r in group)
    assert active(b["saved"])[0]["version"] == 3
    print("incompatible days stay pending without misleading one-click actions")

    person = dict(external_id="p1", mention="柏川")
    relation = dict(source=1, stance="relation", basis="third_party", content="柏川是我的同学",
                    to="owner", relation="同学", direction="mutual", state="confirmed", **{"from": person})
    third = dict(choice, actor=person, content="柏川喜欢拼模型", basis="third_party")
    policy = dict(DEFAULT, people=dict(auto=False, chat=True))
    assert enable(s, policy, 600)["limit"] == 600
    music = dict(third, content="柏川周末弹吉他", object="吉他", action="弹", condition="周末")
    r, t, u = await run("柏川是我的同学，柏川喜欢拼模型，周末弹吉他。", relation, third, music)
    assert r["status"] == t["status"] == u["status"] == "pending"

    async def approve_person(item, who="new", parent=None):
        cid = item["candidate_id"]
        command = change(driver.memory.inspect(s.scope.character_id, cid))
        command["typed"]["people"] = {"p1": who}
        if parent:
            command["typed"]["parents"] = [dict(id=parent, version=1, role="identity")]
        return (await review(cid, command))["memory_id"]

    anchor = await approve_person(r)
    pid = closure(driver.memory, s.scope[:2], 1, anchor, 1)[anchor, 1]["people"]["p1"]
    linked = await approve_person(t, pid, anchor)
    assert active(anchor) and active(linked)
    repeat, = await run("柏川是我的同学", relation)
    assert repeat["decision"] == "duplicate" and repeat["memory_id"] == anchor
    assert not repeat["candidate_id"]
    nickname = dict(third, content="柏川又叫阿柏，阿柏爱游泳", alias="阿柏", object="游泳",
                    action="爱", stance="like")
    nickname.pop("condition")
    alias, = await run(nickname["content"], nickname)
    assert alias["status"] == "pending"
    try:
        await approve_person(alias)
    except Rejected as exc:
        assert str(exc) == "subject_unresolved"
    else:
        raise AssertionError("nickname minted a second person")
    bound = await approve_person(alias, pid, anchor)
    assert active(bound)
    same = dict(nickname, actor=dict(person, mention="阿柏"), content="阿柏爱游泳")
    del same["alias"]
    restated, = await run(same["content"], same)
    assert restated["decision"] == "duplicate" and restated["memory_id"] == bound
    await deny(anchor)
    assert not active(bound)
    assert not active(linked)
    blocked = await approve_person(u, pid, anchor)
    assert not active(blocked) and not active(anchor)
    print("reviewed identity grants require every parent, withdrawal cascades")
    source(s.core.store, s.scope, new_id(), "我对腰果过敏。")
    assert db.execute("SELECT 1 FROM memory_candidates WHERE sensitivity='restricted' AND status='pending'").fetchone()
    source(s.core.store, s.scope, new_id(), "只看这一条，我的银行卡密码不要记。")
    assert db.execute("SELECT count(*) FROM memory_candidates WHERE sensitivity='restricted'").fetchone()[0] == 1
    print("relationship, third party, restricted local-only placeholder and private turn OK")

    local = dict(DEFAULT, preference=dict(auto=True, chat=False))
    usage = enable(s, local, 15)
    assert usage["used"] == 12 and usage["limit"] == 15, usage
    habit = dict(choice, condition="下雨天", object="黑胶", action="听", content="我下雨天习惯听黑胶")
    (candidate,) = await run(habit["content"], habit)
    assert candidate["status"] == "accepted"
    assert not db.execute("SELECT 1 FROM assisted_recall WHERE memory_id=?", (candidate["saved"],)).fetchone()
    qualified = dict(choice, content="我也许会去看鲸鱼", object="鲸鱼", action="看")
    (uncertain,) = await run(qualified["content"], qualified)
    assert uncertain["status"] == "pending"
    enable(s)
    await review(uncertain["candidate_id"], change(driver.memory.inspect(s.scope.character_id, uncertain["candidate_id"])))
    assert db.execute("SELECT count(*) FROM eligible_assisted_recall").fetchone()[0] == 1
    print("policy changes neither grant old local versions nor widen old pending items")
    manual = dict(DEFAULT, preference=dict(auto=False, chat=True))
    enable(s, manual)
    recent = dict(choice, content="我周末练习长笛", object="长笛", condition="周末", action="练习")
    (item,) = await run(recent["content"], recent)
    assert item["status"] == "pending"
    approved = await review(item["candidate_id"], change(driver.memory.inspect(s.scope.character_id, item["candidate_id"])))
    assert db.execute("SELECT 1 FROM eligible_assisted_recall WHERE memory_id=?", (approved["memory_id"],)).fetchone()
    enable(s, local)
    assert not db.execute("SELECT 1 FROM eligible_assisted_recall WHERE memory_id=?", (approved["memory_id"],)).fetchone()
    print("manual acceptance issues chat receipt once, narrowing retires it")

    enable(s)
    await correct(approved["memory_id"])
    assert not active(approved["memory_id"])
    flowers = dict(plan, content="我明天去南门送花", action="送", object="花")
    books = dict(plan, content="我明天去北门送书", action="送", object="书")
    one, two = await run("我明天去南门送花，明天去北门送书", flowers, books)
    assert one["saved"] and two["saved"]
    shifted = dict(books, content="送书从明天改到大后天，我去北门送书", time_quote="大后天",
                   object="去北门送书")
    update, = await run(shifted["content"], shifted)
    assert update["decision"] == "conflict" and update["memory_id"] == two["saved"]
    await deny(one["saved"])
    used = cognition(s, "status")["batch"]["used"]
    withheld, = await run(shifted["content"], shifted)
    assert withheld["decision"] == "ambiguous"
    assert cognition(s, "status")["batch"]["used"] == used + 1
    print("unique dated match, no partial shortlist after withdrawal")
    # An independent veto, malformed response or exhausted daily allowance
    # must leave the ordinary proposal reviewable and absent from chat.
    for verdict, obj in (("transient", "沙画"), (None, "版画")):
        raw = "我每周练习" + obj
        proposed = dict(choice, content=raw, object=obj, action="练习", condition="每周")
        refused, = await run(raw, proposed, verdict=verdict)
        assert refused["status"] == "pending" and not refused["saved"]
    used = cognition(s, "status")["batch"]["used"]
    enable(s, DEFAULT, used + 1)
    raw = "我每天清晨去慢跑"
    limited, = await run(raw, dict(choice, content=raw, object="慢跑", action="去", condition="每天清晨"))
    assert limited["status"] == "pending" and not limited["saved"]
    assert cognition(s, "status")["batch"]["used"] == used + 1
    enable(s)
    print("veto, malformed response and budget exhaustion never auto-publish")
    before = db.execute("SELECT count(*) FROM memory_inbox").fetchone()[0]
    for secret in ("下周一去海边。工资是虚构的四千元", "备用钥匙在屋外的长椅下", "门禁是三四九"):
        source(s.core.store, s.scope, new_id(), secret)
    assert db.execute("SELECT count(*) FROM memory_inbox").fetchone()[0] == before
    print("salary, access and mixed turns stayed off the extraction queue")
    auto = dict(DEFAULT, people=dict(auto=True, chat=True))
    enable(s, auto, 600)
    ref = dict(person, mention="方栩")
    colleague = dict(relation, content="方栩是我的同学", **{"from": ref})
    likes = dict(third, actor=ref, content="方栩喜欢拼模型", stance="like", action="喜欢")
    del likes["condition"]
    parent, child = await run("方栩是我的同学，方栩喜欢拼模型。", colleague, likes)
    assert all(r["status"] == "accepted" and active(r["saved"]) for r in (parent, child)), (dict(parent), dict(child))
    assert all(db.execute("SELECT automatic FROM memory_version_policy WHERE memory_id=?",
                          (r["saved"],)).fetchone()[0] for r in (parent, child))
    nick = dict(nickname, actor=ref, alias="小栩", content="方栩又叫小栩，小栩爱游泳")
    linked, = await run(nick["content"], nick)
    assert linked["saved"] and active(linked["saved"]), dict(linked)
    def person_id(r):
        key = r["saved"], 1
        return closure(driver.memory, s.scope[:2], 1, *key)[key]["people"]["p1"]
    assert person_id(parent) == person_id(child) == person_id(linked)
    alias_only = dict(nick, content="方栩也叫松子", action="也叫", alias="松子",
                      object="松子", stance="event")
    pure, = await run(alias_only["content"], alias_only)
    assert pure["saved"] and active(pure["saved"]) and person_id(pure) == person_id(parent), dict(pure)
    orphan = dict(alias_only, actor=dict(person, mention="江彦"), content="江彦也叫老江",
                  object="老江", alias="老江")
    unknown, = await run(orphan["content"], orphan)
    assert not unknown["saved"] and unknown["decision"] == "ambiguous"
    repeat = dict(same, actor=dict(person, mention="小栩"), content="小栩爱游泳")
    dupe, = await run(repeat["content"], repeat)
    assert dupe["decision"] == "duplicate" and dupe["memory_id"] == linked["saved"]
    changed = dict(likes, stance="dislike", action="讨厌", content="方栩讨厌拼模型")
    veto, = await run(changed["content"], changed)
    assert not veto["saved"] and veto["status"] == "pending"
    for role, drink in (("同学", "红茶"), ("同事", "美式")):
        line = dict(likes, actor=dict(ref, mention="陈明"), content=f"我{role}陈明喜欢{drink}",
                    object=drink, anchors=dict(role=role))
        item, = await run(line["content"], line)
        assert item["status"] == "accepted", dict(item)
        if role == "同学":
            school = person_id(item)
        else:
            assert school != person_id(item)
    # The extractor may omit a literal role from a short summary or
    # retain a shared event as context on a sibling preference.
    learner = dict(likes, actor=dict(ref, mention="周宁"), content="周宁是高中同学，最爱喝桂花乌龙。",
                   action="最爱喝", object="桂花乌龙", anchors=dict(role="高中同学", event="同学聚会"))
    staff = dict(learner, content="周宁最爱喝冰美式，我们组点咖啡时她一直选这个。",
                 object="冰美式", anchors=dict(role="同事", event="组点咖啡"))
    first, = await run("我高中同学周宁最爱喝桂花乌龙，每次同学聚会都点这个。", learner)
    second, = await run("我新同事周宁最爱喝冰美式，我们组点咖啡时她一直选这个。", staff)
    assert first["status"] == second["status"] == "accepted", (dict(first), dict(second))
    assert person_id(first) != person_id(second)
    bare = dict(line, content="陈明喜欢柠檬茶", object="柠檬茶")
    del bare["anchors"]
    uncertain, = await run(bare["content"], bare)
    assert not uncertain["saved"] and uncertain["decision"] == "ambiguous"
    assert not await run("阿友说我改喝可乐了", dict(choice, content="我改喝可乐了", object="可乐", basis="reported"))
    print("M10-A grounded namesakes separate, bare ambiguous, hearsay isolated")
    await deny(parent["saved"])
    assert not active(linked["saved"]) and not active(child["saved"]) and not active(pure["saved"])
    enable(s)
    print("named automatic relation, shared identity, nickname, duplicate, conflict and revocation OK")

    # One damaged row in a dense envelope must not shift sibling ids or receipts.
    enable(s, DEFAULT, 600)
    objects = ("纸雕", "陶笛", "象棋", "毛笔字", "素描", "书法篆刻", "剪纸", "竖琴", "刺绣")
    dense = [dict(choice, content="我每周练习"+word, action="练习", object=word, condition="每周")
             for word in objects]
    packed = await run("，".join(p["content"] for p in dense), *dense[:4],
                       dict(dense[0], actor=7), *dense[4:])
    assert [r["item_no"] for r in packed] == [1,2,3,4,6,7,8,9,10]
    assert len({r["saved"] for r in packed if r["status"] == "accepted"}) == 9, list(map(dict, packed))
    print("v31 dense batch, 9 independent facts saved around rejected item 5")
    from aetheria_m0 import care
    trip = dict(plan, content="我下周二下午三点去青石馆取画框", time_quote="下周二", action="取", object="画框")
    first, = await run(trip["content"], trip)
    mid = first["saved"]
    def version(n):
        return closure(driver.memory, s.scope[:2], 1, mid, n)[mid, n]
    before = version(1)
    with db:
        care.write(db, s.scope, "plan/"+before["stamp"], state="open", through=999)
    async def undo(event, n):
        item, = await run(event["content"], event, live=True)
        assert item["status"] == "accepted" and item["saved"] == mid, dict(item)
        updated = version(n)
        assert updated["payload"]["phase"] == event["phase"]
        if event["phase"] == "planned":
            assert (datetime.fromisoformat(updated["plan_day"])-datetime.fromisoformat(before["plan_day"])).days == 8
            assert care.read(db, s.scope, "plan/"+before["stamp"])["state"] == "cancelled"
        assert [r["version"] for r in active(mid)] == [n]
        op, line = next((op, line) for op, group in (await receipt()).items() for line in group
                        if line.get("candidate_id") == item["candidate_id"])
        assert line["status"] == "plan_updated"
        args = dict(operation=op, candidate_id=line["candidate_id"], token=line["token"], choice="restore")
        cognition(s, "resolve", **args)
        assert version(n+1)["plan_day"] == before["plan_day"]
        assert version(n+1)["evidence"] == before["evidence"] and [r["version"] for r in active(mid)] == [n+1]
        try:
            cognition(s, "resolve", **args)
        except Rejected:
            pass
        else:
            raise AssertionError("repeated rollback")
    await undo(dict(trip, content="我取画框从下周二下午三点改到下下周三下午四点，还是青石馆", time_quote="下下周三"), 2)
    await undo(dict(trip, content="我取消下周二下午三点去青石馆取画框的计划", phase="cancelled"), 4)
    assert db.execute("PRAGMA foreign_key_check").fetchone() is None
    failed, = await run("我取消下周二下午三点去青石馆取画框的计划", dict(trip,
        content="我取消下周二下午三点去青石馆取画框的计划", phase="cancelled"), verdict="ambiguous")
    assert failed["status"] == "pending" and active(mid)[0]["version"] == 5
    print("cross-week version and cancellation, stale offer, ambiguous verdict and repeated undo OK")
    # Keep all original receipt tokens. Rebuild across two holes in a
    # single sealed chain, including the terminal cancelled state.
    history = []
    async def step(line, day, obj, answer="好呀。", **extra):
        data = dict(trip, content=line, time_quote=day, object=obj, **extra)
        item, = await run(line, data, live=True, answer=answer)
        assert item["status"] == "accepted", dict(item)
        op, ref = next((op, r) for op, group in (await receipt()).items() for r in group
                       if r.get("candidate_id") == item["candidate_id"])
        history.append(dict(operation=op, candidate_id=item["candidate_id"], token=ref["token"], choice="withdraw"))
        return item["saved"]

    mid = await step("我下周五下午三点去松林馆取陶杯", "下周五", "陶杯", slot="下午三点")
    assert mid == await step("取陶杯从下周五改到下周六，还是松林馆", "下周六", "取陶杯", transition="move")
    from aetheria_m0.plan_calendar import resolve
    sunday = resolve("下周日", driver.clock())[1].date()
    assert mid == await step("松林馆领陶杯从下周六挪到下周日", "下周日", "领陶杯",
                             answer=f"下周日，也就是 {sunday}，去领陶杯。", transition="move")
    assert mid == await step("我取消下周日到松林馆领陶杯的计划", "下周日", "陶杯", phase="cancelled")
    assert version(4)["payload"]["phase"] == "cancelled"
    assert mid == await step(f"我明确恢复 {sunday} 16:00 去松林馆取陶杯的计划", str(sunday),
                             "陶杯", transition="restore", slot="16:00")
    expected = version(5)["plan_day"]
    chain = list(db.execute("""SELECT v.valid_from,v.valid_until,e.supersedes_version,
        json_extract(e.qualifiers,'$.timeline.operation') FROM memory_events e JOIN memory_versions v
        USING(memory_id,version) WHERE e.memory_id=? ORDER BY e.version""", (mid,)))
    assert [r[3] for r in chain] == ["create", "move", "move", "cancel", "restore"]
    assert [r[2] for r in chain] == [None, 1, 2, 3, 4]
    assert all(a[1] == b[0] for a, b in zip(chain, chain[1:]))
    assert not await run("小姚说下周日取陶杯取消了", dict(trip, content="取消下周日取陶杯",
                          phase="cancelled", time_quote="下周日", object="陶杯", basis="reported"))
    assert active(mid)[0]["version"] == 5
    from aetheria_m0 import projection_gate
    def drop(i):
        cognition(s, "resolve", **history[i])
        assert db.execute("SELECT source_event_id FROM experience_sources WHERE operation=? AND actor_id=?",
                          (history[i]["operation"], driver.memory.owner_actor())).fetchone()[0] in projection_gate.denied(db, s.scope)
    version_evidence = [r[0] for r in db.execute("SELECT source_evidence_id FROM memory_events WHERE memory_id=? ORDER BY version", (mid,))]
    drop(2)
    assert version(6)["plan_day"] == expected and version(6)["evidence"] == version_evidence[4]
    assert version(6)["payload"]["slot"] == "16:00" and expected == str(sunday)
    drop(4)
    assert version(7)["payload"]["phase"] == "cancelled"
    drop(3)
    assert version(8)["evidence"] == version_evidence[1]
    drop(1)
    assert version(9)["evidence"] == version_evidence[0]
    drop(0)
    assert not active(mid)
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    print("M10-A plan rebinding, report isolation, five withdrawals and complete retirement OK")

    original = s.core.gateway.messages
    now = datetime.now()
    midnight = int((now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()*1000)
    # Cross midnight after the actual transport guard. Keep the paid reply.
    driver.clock = lambda: midnight - 10000
    async def pending(*args):
        answer = await original(*args)
        if args[0].startswith("review_"):
            return answer
        driver.clock = lambda: midnight + 1000
        driver.memory.review(s.scope.character_id, candidate["saved"], new_id(), dict(action="forget", expected_version=1))
        return answer
    other = dict(choice, content="我睡前习惯整理邮票", object="邮票", action="整理")
    with patch.object(s.core.gateway, "messages", pending):
        (kept,) = await run(other["content"], other)
    assert kept["status"] == "accepted"
    assert cognition(s, "status")["batch"]["used"] == 1
    print("HTTP crosses midnight and unrelated forget, each call charged on its own admission day")

    # Sensitive messages can be sent for an answer but never replayed as
    # recent history. Keep both sides of the exchange in local history.
    secret = "今天聊到了工资和病历，好烦。"
    reply = "先歇一会，别急着解释。"
    later = "方便陪我聊点别的吗？"
    s.endpoint.responder = lambda *_: reply
    for message in (secret, later):
        await completed(s, await submit(s, message))
    assert db.execute("SELECT 1 FROM conversation_history WHERE content=?", (secret,)).fetchone()
    assert not s.endpoint.archives[secret].get("turns")
    assert not s.endpoint.archives[secret].get("memory")
    assert all(x not in str(s.endpoint.archives[later]) for x in (secret, reply))
    print("sensitive turn answered once and retained locally without replay")


if __name__ == "__main__":
    os.environ.pop("AETHERIA_DEV_CONTINUOUS", None)
    with patch.object(batch, "scenario", scenario):
        asyncio.run(batch.main(Path(sys.argv[1])))

"""Opt-in synthetic only. Never point the fixture generator at an existing database."""

import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import resource
import sys
from time import perf_counter

from aetheria_m0.cognitive import LiveMemoryContextRequest, ProviderRecipient, DSH_PROVIDER
from aetheria_m0.identity import now_ms
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.memory import digest
from aetheria_m0.store import Store
from aetheria_m0.typed_memory import encode, write_payload
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card

RECIPIENT = ProviderRecipient(
    DSH_PROVIDER, "deepseek-flash", 1, "local_fixture", "http://127.0.0.1:1", "a" * 64
)
ROUTE = dict(
    asdict(RECIPIENT),
    data_categories=MEMORY_CATEGORIES,
    reply_schema="grounded_reply_v3",
    role_schema="semantic_roles_v1",
)
TIERS = (511, 512, 513, 7300, 21900, 36500, 109500)
NEEDLE = "上周我在沙漠拍到了流星雨。"


def setup(store):
    scope = new_conversation(store)[1]
    with store.db as db:
        store.memory.subject(scope[:2], "owner")
        db.execute(
            "INSERT INTO extraction_grants VALUES (?,?,?,'binding','{}','fixture',8,0)",
            (scope.character_id, *scope[:2]),
        )
    return scope


def seed(
    store,
    scope,
    i,
    text,
    *,
    payload=None,
    parents=(),
    people=None,
    reviewed_object=None,
    binding="binding",
    recipient=RECIPIENT,
):
    """Bulk synthetic snapshots, one distinct source per key. Not an extraction quality test."""
    db, pair, actor, at = store.db, scope[:2], store.memory.owner_actor(), now_ms()
    k = f"{i:032x}"
    data = (
        dict(
            kind="event",
            quote=text,
            content=text,
            speaker="owner",
            evidence_id="source",
            actor="owner",
            action=text,
            **({"object": reviewed_object} if reviewed_object else {}),
            phase="completed",
            modality="asserted",
        )
        if payload is None
        else payload
    )
    topic = f"m2.{data['kind']}.{k}"
    value = data["content"]
    proof = sha256(text.encode()).hexdigest()
    db.execute("INSERT INTO operations VALUES (?,?,NULL,NULL)", (k, text))
    db.execute("INSERT INTO turns VALUES (?,?,'msg',1,NULL,'completed')", (k, k))
    db.execute("INSERT INTO conversation_turns VALUES (?,?,?,?,?,0,NULL,NULL,1)", (k, k, *scope))
    seq = db.execute(
        "INSERT INTO conversation_history VALUES (NULL,?,'user','user','core',NULL,NULL,NULL,?,NULL)",
        (k, text),
    ).lastrowid
    db.execute(
        "INSERT INTO experience_sources VALUES (?,?,?,?,?,?,?,NULL,?,?,?,?,'core_received')",
        (k, k, seq, k, *pair, actor, scope.conversation_id, k, at, at),
    )
    db.execute(
        "INSERT INTO memory_evidence VALUES (?,?,?,?,1,'character_private',?,?)", (k, *pair, k, actor, at)
    )
    db.execute(
        "INSERT INTO extraction_attempts VALUES (?,?,?,?,?,?,?,0,?,?,?,1,1,1,1,'','candidate',?,?)",
        (k, k, scope.character_id, *scope, k, len(text), proof, proof, at, at),
    )
    db.execute(
        """INSERT INTO memory_candidates VALUES (?,?,?,?,'owner','summary',?,?,'ordinary','character_private',
               1,?,?,0.5,0.5,0,1,'pending',?,0,NULL,'memory_extraction',?)""",
        (k, *pair, actor, topic, value, at, at, k, at),
    )
    db.execute(
        "INSERT INTO assisted_results VALUES (?,?,?,'fixture','memory_extraction_v3',?,?,'[]')",
        (k, k, k, text, value),
    )
    db.execute(
        """INSERT INTO memory_candidate_details VALUES (?,?,?,1,?,'memory_extraction_v3',?,NULL,0,?,?)""",
        (*pair, k, data["kind"], encode(data), digest([*scope, 1, k, k, actor, text]), at),
    )
    db.execute(
        "INSERT INTO memory_items VALUES (?,?,?,?,'summary',?,'character_private')", (k, *pair, actor, topic)
    )
    db.execute(
        """INSERT INTO memory_versions VALUES (?,?,?,1,?,'ordinary',1,?,?,?,NULL,0.5,0.5,
               'active','accepted',?,?,?)""",
        (*pair, k, value, at, at, at, k, actor, at),
    )
    db.execute("INSERT INTO memory_source_links VALUES (?,?,?,1,?)", (*pair, k, k))
    db.execute("INSERT INTO assisted_versions VALUES (?,?,?,1)", (*pair, k))
    write_payload(store.memory, pair, k, 1, k, data, people or {}, parents)
    db.execute("UPDATE memory_candidates SET status='accepted',version=2,memory_id=? WHERE id=?", (k, k))
    db.execute(
        "INSERT INTO memory_reviews VALUES (NULL,?,?,?,?,?,?,?,'accept','{}',?,?)",
        (k, *pair, k, proof, k, k, actor, at),
    )
    db.execute(
        "INSERT INTO assisted_recall VALUES (?,1,?,?,?,1,1)", (k, k, digest(asdict(recipient)), binding)
    )
    return k


def generate(path, count):
    path.touch(exist_ok=False)
    store = Store(path)
    scope = setup(store)
    # Generator-only acceleration of trigger lookups. Drop before any measurement.
    indexes = (
        "memory_items(owner_id,character_id,topic)",
        "memory_versions(memory_id,version)",
        "memory_source_links(memory_id,version,evidence_id)",
        "memory_tombstones(memory_id)",
        "memory_versions(owner_id,character_id,review_id)",
        "memory_source_links(evidence_id)",
        "memory_tombstones(owner_id,character_id,review_id)",
    )
    with store.db:
        for j, spec in enumerate(indexes):
            store.db.execute(f"CREATE INDEX fixture{j} ON {spec}")
        store.db.execute("PRAGMA cache_size=-131072")
        for i in range(1, count + 1):
            if i == 1:
                seed(store, scope, i, NEEDLE, reviewed_object="流星雨")
            else:
                seed(store, scope, i, f"我整理了第{i}卷图册。", reviewed_object=f"第{i}卷图册")
            if i % 5000 == 0:
                print(i, flush=True)
        for j in range(len(indexes)):
            store.db.execute(f"DROP INDEX fixture{j}")
    assert not store.db.execute("PRAGMA foreign_key_check").fetchone()
    assert store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    store.close()


async def capacity(path, root, precision, samples=30):
    from aetheria_m0.hybrid_recall import Recall, admit
    from aetheria_m0.schema_v2 import Decision
    import sqlite3
    import math

    count = int(path.name)
    assert path.is_file() and count in TIERS
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as guard:
        assert (
            guard.execute(
                "SELECT count(*) FROM extraction_grants WHERE binding_hash='binding' AND budget_id='fixture'"
            ).fetchone()[0]
            == 1
        )
    guard.close()
    store = Store(path)
    assert store.db.execute("SELECT count(*) FROM memory_items").fetchone()[0] == count
    assert not store.db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'fixture%'").fetchone()
    scope = scopes_card(
        store, store.db.execute("SELECT character_id FROM memory_items LIMIT 1").fetchone()[0]
    )
    store.cognitive.assisted_binding = lambda *a, **kw: ("binding",)
    request = LiveMemoryContextRequest(scope, "我去沙漠拍流星雨是在什么时候？", RECIPIENT, ROUTE)
    origin = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    engine = Recall(root, precision=precision)
    started = perf_counter()
    cold = await engine.prepare(store, request, Decision())
    cold_ms = (perf_counter() - started) * 1000
    await engine.building
    index = engine.index
    assert index and index.count == count
    elapsed = perf_counter() - started
    print(
        json.dumps(
            dict(
                tier=count,
                precision=precision,
                build_s=elapsed,
                cold_ms=cold_ms,
                cold_result=bool(cold),
                partitions=len(index.pages),
            )
        ),
        flush=True,
    )
    timings, reads, delivered, errors = [], [], 0, []
    for n in range(samples):
        start = perf_counter()
        result = await engine.prepare(store, request, Decision())
        if result and result.ranking.selected:
            (entry,) = result.ranking.selected
            assert entry.item.content == NEEDLE
            with store.db:
                store.db.execute("BEGIN")
                exact = admit(store.db, index.access, (entry.item.memory_id, 1), now_ms(), [])
                assert bytes.fromhex(exact[1]) == entry.proof
                reads.append((perf_counter() - start) * 1000)
                try:
                    projected = result.project(store, request, Decision(), now_ms())
                    if projected:
                        assert projected[0][0]["content"] == NEEDLE
                        delivered += 1
                except sqlite3.OperationalError as exc:
                    errors.append(str(exc))
        timings.append((perf_counter() - start) * 1000)

    def pct(values, q):
        return sorted(values)[math.ceil(q * len(values)) - 1] if values else None

    size = sum(
        sys.getsizeof(matrix)
        + sys.getsizeof(rows)
        + sum(
            sys.getsizeof(e)
            + sys.getsizeof(e.item)
            + sys.getsizeof(e.item.__dict__)
            + sys.getsizeof(e.proof)
            + sys.getsizeof(e.item.content)
            + sys.getsizeof(e.item.memory_id)
            + sys.getsizeof(e.anchor)
            for e in rows
        )
        for _, rows, matrix in index.pages
    )
    rss = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - origin) / 2**20
    print(
        json.dumps(
            dict(
                tier=count,
                precision=precision,
                incremental_peak_mib=rss,
                index_mib=size / 2**20,
                samples=samples,
                rank_hits=len(reads),
                projected=delivered,
                errors=errors,
                read_p50=pct(reads, 0.5),
                read_p95=pct(reads, 0.95),
                p50=pct(timings, 0.5),
                p95=pct(timings, 0.95),
                times=timings,
            )
        ),
        flush=True,
    )
    # Revoke half of the admitted set in one transaction, including the winner.
    with store.db:
        store.db.execute("UPDATE assisted_recall SET enabled=0 WHERE rowid%2=1")
    if result:
        assert not result.project(store, request, Decision(), now_ms())
    start = perf_counter()
    previous = engine.index
    revoked = await engine.prepare(store, request, Decision())
    foreground_ms = (perf_counter() - start) * 1000
    assert not revoked and engine.index is not previous
    print(
        json.dumps(
            dict(
                tier=count,
                revoked=count - count // 2,
                stale_reused=False,
                foreground_ms=foreground_ms,
            )
        ),
        flush=True,
    )
    engine.close()
    store.close()
    return (
        delivered == samples
        and pct(timings, 0.5) <= 35
        and pct(timings, 0.95) <= 100
        and size <= 256 * 2**20
        and rss <= 350
        and cold_ms <= 150
        and foreground_ms <= 150
        and max(timings) <= 150
    )


# One-shot, synthetic. Each line supplies a reviewed object, statement and natural query.
CASES = """雪人|我在院子里堆的雪人戴着草帽。|我用雪堆出来的小家伙头上顶着啥？
校服|我把毕业时的校服留给了妹妹。|离校那身学校制服最后送给谁了？
斑马线|我在斑马线旁帮忙指挥了半天交通。|我在哪里帮行人过了一上午马路？
降落伞|我第一次用降落伞是在海边。|我头一次跳伞降落的地点还记得吗？
电子秤|我把电子秤放在了浴室。|我称体重的设备现在在哪个房间？
花生酱|我做的花生酱里额外加了盐。|我磨的那瓶花生糊用什么调了味？
恐龙化石|我在博物馆给恐龙化石画了张速写。|看史前巨兽遗骸时我是怎么做记录的？
吉他|我在二手店淘到一把十二弦吉他。|我买的那把吉他有几根弦？
地球仪|我把地球仪摆在书房角落。|那个能转动的世界地图球放哪儿了？
兔子|我给新领养的兔子起名叫圆豆。|我家刚收养的长耳朵小动物叫什么？
灯笼|我用竹条给灯笼扎了骨架。|我做节庆彩灯用什么当支架？
闹钟|我把闹钟拨到了清晨五点。|我定的起床铃几点响来着？
巧克力|我在布鲁塞尔学做了巧克力。|我在哪座城市学会制作可可糖果的？
缝纫机|我用缝纫机做了一个帆布袋。|我用机器缝出来的是什么包？
铅笔盒|我把铅笔盒遗忘在实验室。|我那只装文具的盒子落在哪间屋了？
摩托车|我给摩托车重新喷了白漆。|我把摩托重新涂成了什么颜色？
冰箱|我把冰箱里的积冰清理干净了。|我给冷藏柜做过什么清洁工作？
登山杖|我在山脚买了一对登山杖。|那两根爬山用的手杖从哪里买的？
小麦|我在屋后种了一小片小麦。|我把麦子种在房子的哪一边？
红酒|我用红酒炖了牛肉。|上次炖牛肉我往里面倒了什么酒？
素描本|我在素描本第一页画了妈妈。|我画画的本子开篇是谁的肖像？
车钥匙|我在沙发缝里找到了车钥匙。|我最后从什么地方翻出汽车的钥匙？
滑板|我在公园练了两小时滑板。|我在公园玩滑板花了多长时间？
牙刷|我出差带了两支牙刷。|出门办公时我带了几把刷牙的用具？
豆腐|我用豆腐做了一盘凉菜。|我那次用豆制品做的是冷盘还是热菜？
图书证|我周四去补办了图书证。|我星期几重新办了借书卡？
收音机|我把收音机修好后送给了爷爷。|老式广播接收器修完我给了哪位长辈？
日历|我把日历挂在玄关。|那本挂历被我安置在家里什么位置？
救生衣|我在码头租了三件救生衣。|我租了几件落水后能浮起来的背心？
棋盘|我用橡木刻了一块棋盘。|那块下棋的木板是我用什么木料刻的？
草莓|我在农场摘了两篮草莓。|我在农场一共采了几篮草莓？
鼠标|我把鼠标换成左手款了。|电脑的鼠标我现在用哪只手操作？
水壶|我把水壶装满了薄荷茶。|我往随身的饮水壶里灌的什么茶？
投影仪|我把投影仪借给了隔壁的工作室。|我把放大画面投到墙上的机器借到了哪里？
盆栽|我给窗边的盆栽换了土。|我对窗户旁边那盆植物做了什么养护？
收据|我把修车的收据收进了铁盒。|我把维修汽车的付款凭条存到哪儿去了？
窗帘|我给客厅换了浅绿色窗帘。|起居室新换的遮光帘是什么颜色？
热气球|我在日出时坐上了热气球。|我乘热气球升空时太阳刚出来还是快落山？
书签|我用银杏叶做了一枚书签。|我拿哪种树叶做了夹在书里的标记？
沙漏|我买的沙漏要十五分钟才流完。|我那只靠细沙计时的玩意走完一次要多久？"""


def unseen():
    items = [line.split("|") for line in CASES.splitlines()]
    assert len(items) == 40
    for i, (obj, text, question) in enumerate(items):
        sources = {str(j): items[j][1] for j in [(i + 7 * k) % 40 for k in range(10)]}
        fields = {k: dict(object=items[int(k)][0]) for k in sources}
        yield dict(kind="paraphrase", sources=sources, fields=fields, query=question, expected=str(i))
        yield dict(
            kind="explicit",
            sources=sources,
            fields=fields,
            query=f"关于{obj}，我之前说过什么？",
            expected=str(i),
            objects=[obj],
        )
        competing = {**sources, "other": f"阿黎提过另一件关于{obj}的事。"}
        query = f"关于{obj}，之前是谁提到的？"
        fields = {**fields, "other": dict(object=obj)}
        revoked = []
        if i % 4:
            person = dict(external_id="p1", mention="阿黎")
            competing[str(i)] = f"我把{obj}交给了阿黎。"
            fields[str(i)] = dict(object=obj, recipient=person)
            if i % 4 == 1:
                competing["other"] = f"阿黎把{obj}交给了我。"
                fields["other"] = dict(actor=person, object=obj, recipient="owner")
                query = f"关于{obj}的交接，是哪个方向？"
            else:
                competing["other"] = "我把信封交给了阿黎。"
                fields["other"] = dict(object="信封", recipient=person)
                query = "我给阿黎送了什么？"
                if i % 4 == 3:
                    revoked = ["other"]
        yield dict(
            kind="competition", sources=competing, query=query, fields=fields, expected=None, excluded=revoked
        )


async def replay(cases, dsh, root):
    """Reconstruct the admitted text snapshots, never import the sidecar or its selectors."""
    import os
    import tempfile
    from unittest.mock import patch
    from aetheria_m0.hybrid_recall import Recall
    from aetheria_m0.memory_embedding import Encoder
    from aetheria_m0.identity import new_id
    from aetheria_m0.local_intent import object_query
    from m0.tests.typed_memory_integration import boot, provider, route
    from m0.tests.hybrid_recall_integration import response, completed

    encoder = Encoder(root)
    for offset in range(0, len(cases), 16):
        with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
            path = Path(tmp).resolve()
            cfg = route(path, endpoint)
            endpoint.responder = response
            with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
                async with boot(path, endpoint, dsh) as scenario:
                    host = scenario.core
                    host.hybrid_recall = engine = Recall(root)
                    engine.worker.encoder = encoder
                    original = engine.prepare

                    async def capture(*args):
                        nonlocal ranked
                        ranked = await original(*args)
                        return ranked

                    engine.prepare = capture
                    for i, case in enumerate(cases[offset : offset + 16], offset):
                        ranked = None
                        source = setup(host.store)
                        scope = scopes_card(host.store, source.character_id)
                        binding = host.assisted.binding(scope, recall=True)[0]
                        keys = {}
                        with host.store.db:
                            for j, (name, body) in enumerate(case["sources"].items()):
                                fields = case.get("fields", {}).get(name, {})
                                payload = dict(
                                    kind="event",
                                    speaker="owner",
                                    actor="owner",
                                    evidence_id="source",
                                    quote=body,
                                    content=body,
                                    modality="asserted",
                                    phase="completed",
                                    action=body,
                                )
                                payload.update(fields)
                                people = {}
                                if any(isinstance(v, dict) for v in fields.values()):
                                    pid = new_id()
                                    host.store.db.execute(
                                        """INSERT INTO memory_subjects VALUES
                                        (?,?,?,'external',NULL,?,?)""",
                                        (*source[:2], pid, pid, now_ms()),
                                    )
                                    people["p1"] = pid
                                mid = seed(
                                    host.store,
                                    source,
                                    100 * i + j + 1,
                                    body,
                                    payload=payload,
                                    people=people,
                                    binding=binding,
                                    recipient=host.effective_recipient,
                                )
                                keys[mid] = name
                                if name in case.get("excluded", ()):
                                    host.store.db.execute(
                                        "UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (mid,)
                                    )
                        op, query = new_id(), case["query"]
                        objects = tuple(case.get("objects", ()))
                        host.config.selected_objects = {op: objects} if objects else {}
                        req = LiveMemoryContextRequest(
                            scope, query, host.effective_recipient, host.live.snapshot()
                        )
                        baseline = host.store.cognitive.build_live_memory(
                            req, schema_query=object_query(query, objects)
                        )
                        await host.command(dict(method="submit", operation=op, text=query, **scope._asdict()))
                        await completed(scenario, op)
                        manifest = host.store.context_for_turn(op)[1]["cognitive_manifest"]
                        delivered = [keys[r["memory_id"]] for r in manifest["memory_versions"]]
                        received = endpoint.archives[query].get("memory", [])
                        assert received == [
                            dict(type="summary", content=case["sources"][k]) for k in delivered
                        ]
                        assert not set(case.get("excluded", ())).intersection(delivered)
                        lanes = {
                            lane: [keys[e.item.memory_id] for e in getattr(ranked.ranking, lane)]
                            if ranked
                            else []
                            for lane in ("vector", "literal", "structure", "hybrid", "selected")
                        }
                        for lane in lanes.values():
                            assert not set(case.get("excluded", ())).intersection(lane)
                        print(
                            json.dumps(
                                dict(
                                    position=i,
                                    kind=case["kind"],
                                    expected=case["expected"],
                                    **lanes,
                                    baseline=case.get(
                                        "baseline",
                                        [keys[r["memory_id"]] for r in baseline.manifest["memory_versions"]],
                                    ),
                                    delivered=delivered,
                                    received=received,
                                ),
                                ensure_ascii=False,
                            ),
                            flush=True,
                        )
                    assert len(endpoint.requests) == len(cases[offset : offset + 16])


async def continuous(dsh, root, count):
    """One real cold request and six back-to-back hot Core turns on a fresh ledger."""
    from contextlib import closing, redirect_stdout
    import os
    import tempfile
    from unittest.mock import patch
    from aetheria_m0.hybrid_recall import Prepared, Recall, epoch
    from m0.tests.hybrid_recall_integration import boot, provider, route, completed, submit, response, QUERY

    queries = (
        "沙漠里那场流星雨是我哪天拍的？",
        "我去沙漠拍流星雨的时间还记得吗？",
        "我在沙漠见到流星雨是上周的事吗？",
        "我上周在哪里拍到了流星雨？",
        "那次沙漠里的流星雨，我是何时拍到的？",
        "我说过在什么地方拍流星雨？",
    )
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        path = Path(tmp).resolve()
        cfg = route(path, endpoint)
        endpoint.responder = response
        with redirect_stdout(sys.stderr):
            generate(path / "core.sqlite", count)
        with closing(Store(path / "core.sqlite")) as store:
            char = store.db.execute("SELECT character_id FROM memory_items LIMIT 1").fetchone()[0]
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(path, endpoint, dsh, char) as s:
                host = s.core
                with s.db:
                    s.db.execute(
                        "UPDATE assisted_recall SET recipient=?,binding_hash=?",
                        (digest(asdict(host.effective_recipient)), host.assisted.binding(s.scope, recall=True)[0]),
                    )
                host.hybrid_recall = engine = Recall(root)
                prepare, times = engine.prepare, []

                async def record(*args):
                    start = perf_counter()
                    result = await prepare(*args)
                    times.append((perf_counter() - start) * 1000)
                    return result

                engine.prepare = record
                project, projections = Prepared.project, []

                def measure(prepared, *args):
                    result = project(prepared, *args)
                    projections.append((perf_counter() - started) * 1000)
                    return result

                initial = epoch(s.db)
                await completed(s, await submit(s, QUERY))
                await engine.building
                index = engine.index
                assert index and index.count == count and initial == epoch(s.db)
                print(json.dumps(dict(tier=count, cold_ms=times[0], epoch=initial)), flush=True)
                outcomes = []
                for i, query in enumerate(queries, 1):
                    with patch.object(Prepared, "project", measure):
                        started = perf_counter()
                        op = await submit(s, query)
                        await completed(s, op)
                    received = endpoint.archives[query].get("memory", [])
                    refs = host.store.context_for_turn(op)[1]["cognitive_manifest"]["memory_versions"]
                    assert not received or received == [dict(type="summary", content=NEEDLE)]
                    hit = bool(received and [r["memory_id"] for r in refs] == [f"{1:032x}"])
                    same = engine.index is index and epoch(s.db) == initial
                    outcomes.append(hit and same)
                    elapsed = projections[-1] if len(projections) == i else None
                    print(json.dumps(dict(tier=count, turn=i, ms=times[-1], hit=hit, same_index=same,
                                          epoch=epoch(s.db), submit_to_project_ms=elapsed)), flush=True)
                assert len(endpoint.requests) == len(times) == len(queries) + 1
                assert all(outcomes) and times[0] <= 150 and max(times[1:]) <= 100
                assert len(projections) == len(queries) and max(projections) <= 100
                assert sorted(times[1:])[2] <= 35 and sorted(projections)[2] <= 35
                with s.db:
                    s.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (f"{1:032x}",))
                await host.command(dict(method="hello", version=1))
                assert epoch(s.db) > initial and engine.index is None
                engine.close()


if __name__ == "__main__":
    import os

    mode, *args = sys.argv[1:]
    if mode == "generate":
        for n in TIERS:
            generate(Path(args[0]) / str(n), n)
    elif mode == "continuous":
        for n in (511, 7300):
            asyncio.run(continuous(Path(args[0]), os.environ["AETHERIA_MEMORY_ONNX_DIR"], n))
    elif mode == "capacity":
        sys.exit(not asyncio.run(capacity(Path(args[0]), os.environ["AETHERIA_MEMORY_ONNX_DIR"], args[1])))
    else:
        if mode == "frozen":
            data = Path(args[1]).read_bytes()
            assert (
                sha256(data).hexdigest() == "c820d5b6b1b5a6db184661cf02c133fa2df48bfdc755b5ade644f1f00d028fbd"
            )
            cases = json.loads(data)["rows"]
            assert len(cases) == 410
        else:
            assert mode == "unseen"
            cases = list(unseen())
        asyncio.run(replay(cases, Path(args[0]), os.environ["AETHERIA_MEMORY_ONNX_DIR"]))

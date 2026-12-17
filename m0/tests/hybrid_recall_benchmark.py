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
    store, scope, i, text, *, payload=None, parents=(), people=None, binding="binding", recipient=RECIPIENT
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
        # During INSERT only, tell the generator that the suppression set is empty.
        # Without stats SQLite walks every previous turn once per synthetic review.
        store.db.execute("ANALYZE memory_suppressed_sources")
        store.db.execute("""INSERT INTO sqlite_stat1 VALUES
                         ('memory_suppressed_sources','sqlite_autoindex_memory_suppressed_sources_1','1 1 1 1')""")
        store.db.execute("ANALYZE sqlite_schema")
        store.db.execute("PRAGMA cache_size=-131072")
        for i in range(1, count + 1):
            seed(store, scope, i, NEEDLE if i == 1 else f"我整理了第{i}卷图册。")
            if i % 5000 == 0:
                print(i, flush=True)
        store.db.execute("DELETE FROM sqlite_stat1")
        store.db.execute("ANALYZE sqlite_schema")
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
    assert not revoked and engine.index is not previous
    print(
        json.dumps(
            dict(
                tier=count,
                revoked=count - count // 2,
                stale_reused=False,
                foreground_ms=(perf_counter() - start) * 1000,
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
        and max(timings) <= 150
    )


# One-shot, synthetic. Each line supplies a reviewed object, statement and natural query.
CASES = """潜水证|去年夏天我在海岛考到了潜水证。|我学会下海潜水后，资格是哪个季节拿的？
旧钢琴|我把旧钢琴捐给了山村小学。|那架淘汰的琴送去了哪所学校？
护照|护照落在机场咖啡厅，我回去找到了。|我那次出国证件忘在哪儿了？
生日蛋糕|生日蛋糕是我亲手烤的柠檬味。|我过生辰自己做的甜点是什么口味？
露营帐篷|我给露营帐篷缝好了破洞。|上次野营的住处破了我是怎么修的？
壁画|我在社区画的壁画上有一群鲸鱼。|街坊那面墙上我画的是什么海洋动物？
咖啡机|我把咖啡机放进了办公室。|我做浓缩咖啡的设备搬到哪儿了？
手套|我织了一双红色手套寄给奶奶。|我给祖母织的那双护手的是什么颜色？
单车|我骑单车环湖花了两小时。|骑自行车绕湖一圈我用了多久？
陶杯|我烧的第一只陶杯裂开了。|初次做陶器时我的杯子出了什么问题？
书架|我用松木做了书架。|摆书用的架子我选了哪种木材？
雨衣|我爬山时借了一件黄色雨衣。|登山途中我借来挡雨的衣服是什么颜色？
画册|我在跳蚤市场买到绝版画册。|我那本已经停印的绘画集在哪买到的？
蜂蜜|我把蜂蜜寄去了成都。|那瓶蜜我邮到哪个城市去了？
相机|我用胶片相机拍了天鹅。|我拿老式照相机拍到哪种鸟？
马拉松|我第一次跑马拉松就遇到了大雨。|初次参加长跑比赛那天天气怎样？
围巾|我在火车站找回了围巾。|我丢的那条围脖是在哪儿寻回来的？
野餐|我把野餐改到了周六中午。|户外聚餐改成了哪一天？
唱片|我把最爱的唱片收在床底。|我最喜欢的黑胶放在什么地方？
瑜伽|我周一报了瑜伽课。|我哪天报名参加了练习瑜伽的课程？
望远镜|我拿望远镜看了土星环。|用观星设备我看到的是哪颗行星的光环？
兰花|我把兰花挪到北阳台。|我那盆兰草搬到了朝哪个方向的露台？
行李箱|我给行李箱换了轮子。|我的旅行箱更换了什么零件？
萨克斯|我在毕业典礼上吹了萨克斯。|离校仪式那天我演奏了哪种管乐器？
风筝|我在草原上放飞了燕子风筝。|我在大草地上放的纸鸢像什么鸟？
酸奶|我第一次自制酸奶用了羊奶。|我最早发酵乳制品时用的哪种奶？
小提琴|我给小提琴换了弓。|我的提琴上次换掉了什么配件？
游泳课|我在周三补上了游泳课。|落下的泳课我哪天补完的？
电影票|我把电影票夹进了字典。|看完影片后我把票根藏在哪本书里？
手表|我给手表换了皮质表带。|我腕上的表换了什么材质的带子？
滑雪板|我把滑雪板存放在车库。|我在雪场用的板子现在收在哪里？
乐谱|我把乐谱扫描成了电子版。|我怎么把纸质曲谱转成数字文件的？
积木|我用积木搭了一座灯塔。|我用拼搭玩具做出了什么建筑？
船票|我在码头退掉了船票。|我乘船的票是到哪里退的？
台灯|我把台灯搬到了窗台。|我桌上的照明灯被我挪去哪了？
茶叶|我用铁罐装了新买的茶叶。|新茶我用哪种容器保存？
烤箱|我把烤箱送去维修了。|我那台烘焙用的电器后来怎么处理了？
耳机|我在地铁站捡回了耳机。|我坐地铁时丢的听歌设备从哪找回的？
菜谱|我把外婆的菜谱抄进了笔记本。|我把姥姥的烹饪方法誊写到了哪里？
木雕|我在集市上卖掉了第一件木雕。|我头一个木刻作品是在哪儿卖出去的？"""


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


if __name__ == "__main__":
    import os

    mode, *args = sys.argv[1:]
    if mode == "generate":
        for n in TIERS:
            generate(Path(args[0]) / str(n), n)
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

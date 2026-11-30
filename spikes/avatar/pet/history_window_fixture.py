"""Generate scoped history without running a model. Used only by A18 acceptance."""
import json
from time import perf_counter

from aetheria_m0.cognitive import CognitiveContextRequest, ProviderRecipient
from aetheria_m0.conversation import HISTORY_ROWS, PAGE_BYTES
from aetheria_m0.history import build
from m0.tests.test_identity_conversation import new_conversation


def record(store, scope, size, index):
    op = f"a18-{scope.conversation_id[:8]}-{index}"
    kind = ("user", "assistant", "terminal")[index % 3]
    turn = f"{op}-turn"
    state = ("completed", "cancelled", "failed", "unknown")[(index // 3) % 4]
    text = f"合成 {size}/{index} 👩🏽‍💻 e\u0301\n第二行"
    if size == 93:
        kind = "user"
        text += "a"*3800
    if size == 5:
        kind = "assistant"
        padding = "🌱" * ((20, 65, 50, 35, 30)[index] * 48)
        text = f"{padding}字节边界 {index}{padding}"
    if size == 10000 and index == 9960:
        text = "我的工作日是周一"
    if index in (10, 13, 17) and size == 63:
        text += "🪴" * (16000 if index == 17 else 7000)
    store.db.execute("INSERT INTO operations VALUES (?,?,NULL,NULL)", (op, text))
    store.db.execute("""INSERT INTO conversation_turns(id,operation,owner_id,character_id,conversation_id,interrupt)
                        VALUES (?,?,?,?,?,0)""", (turn, op, *scope))
    store.db.execute("INSERT INTO turns VALUES (?,?,?,1,?,?)", (op, op, None if state == "unknown" else turn, op, state))
    if index == 17 and size == 63:
        kind = "tool_result"
    store.record(op, kind, kind, "core", content=text if kind != "terminal" else "timeout",
                 state=state if kind == "terminal" else None)
    return store.db.execute("SELECT seq FROM conversation_history WHERE operation=?", (op,)).fetchone()[0]


def fixture(store, sizes):
    _, other = new_conversation(store, "相邻作用域")
    cases = []
    for size in sizes:
        _, scope = new_conversation(store, f"历史 {size}")
        manifest = []
        with store.db:
            for i in range(size):
                manifest.append(record(store, scope, size, i))
                if i % 7 == 0:
                    record(store, other, -1, manifest[-1])
        cases.append((scope, manifest))
    return cases


def audit(store, scope, manifest):
    model_before = build(store, scope)
    fixed_input = CognitiveContextRequest(scope, "我的工作日是哪天？", ProviderRecipient.loopback(12345))
    preview = store.cognitive.build(fixed_input)
    writes = store.db.total_changes
    statements = []
    store.db.set_trace_callback(statements.append)
    start = perf_counter()
    page = store.conversations.history_window(scope, None)
    milliseconds = (perf_counter() - start) * 1000
    store.db.set_trace_callback(None)
    initial = page
    backward = []
    forward = []
    page_sizes = []
    while True:
        ids = [row["seq"] for row in page["items"]]
        encoded = len(json.dumps(page, ensure_ascii=True).encode())
        assert encoded <= PAGE_BYTES and len(ids) <= HISTORY_ROWS
        page_sizes.append((len(ids), encoded))
        backward.extend(reversed(ids))
        if not page["older"]:
            break
        page = store.conversations.history_window(scope, page["older"])
    while True:
        forward.extend(row["seq"] for row in page["items"])
        if not page["newer"]:
            break
        page = store.conversations.history_window(scope, page["newer"])
    assert backward == manifest[::-1] and forward == manifest
    assert writes == store.db.total_changes and model_before == build(store, scope)
    after = store.cognitive.build(fixed_input)
    assert preview.document == after.document and preview.metadata["hash"] == after.metadata["hash"]
    plans = {query.strip(): [r[3] for r in store.db.execute("EXPLAIN QUERY PLAN " + query)]
             for query in statements if "conversation_history" in query}
    return dict(size=len(manifest), initial_ms=milliseconds, context_hash=model_before[1]["hash"],
                cognitive_hash=preview.metadata["hash"], queries=len(statements), rows=len(initial["items"]), bytes=page_sizes[0][1],
                pages=len(page_sizes), plans=plans)

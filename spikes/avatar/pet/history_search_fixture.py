"""Scoped keyset cost, ID coverage and bounded direct location on isolated SQLite histories."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import statistics
from time import perf_counter_ns

from aetheria_m0.cognitive import CognitiveContextRequest, ProviderRecipient
from aetheria_m0.conversation import PAGE_BYTES
from aetheria_m0.core import valid_id
from aetheria_m0.history import build
from aetheria_m0.history_search import SCAN_BYTES, SCAN_ROWS, locate, search
from aetheria_m0.store import Store
from history_window_fixture import record
from m0.tests.test_identity_conversation import new_conversation


def scopes(store, size):
    _, first = new_conversation(store)
    second = store.conversations.scope(first.character_id, store.conversations.create(first.character_id)["conversation_id"])
    foreign = new_conversation(store)[1]
    manifest = []
    with store.db:
        for i in range(size):
            scope = foreign if i % 11 == 0 else first if i < size // 2 else second
            seq = record(store, scope, size, i)
            if i % 3 == 2:
                continue
            text = "相同正文 ABC%_\\ é 👩🏽‍💻" + (" 稀疏" if i % 421 == 0 else "")
            store.db.execute("UPDATE conversation_history SET content=? WHERE seq=?", (text, seq))
            message = store.db.execute("SELECT message_id FROM experience_sources WHERE history_seq=?", (seq,)).fetchone()[0]
            if scope != foreign:
                manifest.append((scope, message, text))
        store.db.execute("UPDATE conversations SET title='相同标题'")
    store.conversations.set_state(first, "archived", store.withdraw_queued)
    return first, second, manifest


def benchmark(directory, size):
    with closing(Store(directory / f"scale-{size}.sqlite")) as store:
        first, second, manifest = scopes(store, size)
        fixed = CognitiveContextRequest(second, "固定输入", ProviderRecipient.loopback(12345))
        def hashes():
            return [build(store, second)[1]["hash"], store.cognitive.build(fixed).metadata["hash"]]
        before, changes = hashes(), store.db.total_changes
        plans, metrics = {}, []
        for name, query, scope in (("dense", "ABC%_\\", None), ("sparse", "稀疏", None),
                                   ("absent", "É", None), ("single", "相同", first)):
            fields = dict(owner_id=first.owner_id, character_id=first.character_id, query=query, speaker="all")
            if scope:
                fields["conversation_id"] = scope.conversation_id
            expected = [message for s, message, text in reversed(manifest) if (not scope or s == scope) and query in text]
            got, seen, batches, timings = [], set(), [], []
            while True:
                statements = []
                if not batches:
                    store.db.set_trace_callback(statements.append)
                start = perf_counter_ns()
                result = search(store.conversations, fields, valid_id)
                timings.append((perf_counter_ns() - start)/1e6)
                store.db.set_trace_callback(None)
                if statements:
                    plans[name] = {sql:[r[3] for r in store.db.execute("EXPLAIN QUERY PLAN " + sql)]
                                   for sql in statements if "experience_sources" in sql}
                encoded = len(json.dumps(result).encode())
                assert encoded <= PAGE_BYTES and len(result["items"]) <= 20
                assert result["scanned"] <= SCAN_ROWS and result["scanned_bytes"] <= SCAN_BYTES
                got.extend(r["message_id"] for r in result["items"])
                batches.append(dict(scanned=result["scanned"], read=result["scanned_bytes"], bytes=encoded,
                                    hits=len(result["items"]), more=bool(result["next_cursor"])))
                if not result["next_cursor"]:
                    break
                fields["cursor"] = result["next_cursor"]
                signature = fields["cursor"]["signature"]
                assert signature not in seen
                seen.add(signature)
            assert got == expected
            metrics.append(dict(name=name, hits=len(got), batches=batches, ms=timings, median_ms=statistics.median(timings)))
        # Role watermark belongs to second. Target is in the archived first chat.
        fields = dict(owner_id=first.owner_id, character_id=first.character_id, query="稀疏", speaker="all")
        while True:
            batch = search(store.conversations, fields, valid_id)
            target = next((h["target"] for h in batch["items"] if h["conversation_id"] == first.conversation_id), None)
            if target:
                break
            fields["cursor"] = batch["next_cursor"]
            assert fields["cursor"]
        original = locate(store.conversations, first, {"target":target})
        page = original["page"]
        assert original["state"] == "archived" and page["as_of"] < target["as_of"]
        matched, = [row for row in page["items"] if row["message_id"] == target["message_id"]]
        assert "稀疏" in matched["content"] and matched["operation"] == target["operation"]
        for direction in ("older", "newer"):
            if page[direction]:
                assert store.conversations.history_window(first, page[direction])["items"]
        assert hashes() == before and store.db.total_changes == changes
        result = dict(size=size, metrics=metrics, plans=plans, hashes=before, changes=0,
                      target=target, located=matched, scoped_cutoff=page["as_of"])
        (directory / f"scale-{size}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    output = parser.parse_args().output
    output.mkdir(mode=0o700)
    for size in (1000, 10000):
        benchmark(output, size)

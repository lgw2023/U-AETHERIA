"""Score labelled whole messages at Store completion using only the local discovery path."""
import argparse
from contextlib import closing
import json
from pathlib import Path

from tempfile import TemporaryDirectory
from types import SimpleNamespace

from aetheria_m0.core import Core, valid_id
from aetheria_m0 import assisted_claim, cognition
from aetheria_m0.assisted_memory import hash_text
from aetheria_m0.identity import new_id
from aetheria_m0.store import Store
from m0.tests.memory_relevance_coverage import FACTS, NATURAL, NEGATIVE, OBSERVED
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


def historical():
    positives = [(topic, text) for _, topic, text in FACTS] + NATURAL + OBSERVED
    return [dict(text=text, topic=topic, kind="observation" if topic.startswith("observation.") else "owner_fact",
                 preserve=text) for topic, text in positives] + [
        dict(text=text, topic=None, kind=None, preserve=None) for text in NEGATIVE]


def evaluate(rows):
    results = []
    with closing(Store(":memory:")) as store:
        _, scope = new_conversation(store)
        # Use the real mode command; closing/reopening scopes does not backfill.
        with TemporaryDirectory() as tmp:
            driver = Core(SimpleNamespace(adapter="mock", state=Path(tmp)), store).continuous
            def command(name, **fields):
                return driver.command(scope, "cognition_" + name, {**scope._asdict(), **fields}, valid_id)
            command("mode", mode="local", revision=command("status")["revision"])
            for case in rows:
                text = case["text"]
                event = source(store, scope, new_id(), text)
                row = store.db.execute("SELECT * FROM cognition_opportunities WHERE source_event_id=?", (event,)).fetchone()
                actual = (row["kind"], row["topic"]) if row else (None, None)
                preserved = False
                if row:
                    stored = next(item["text"] for item in command("status")["items"] if item["source_event_id"] == event)
                    assert row["rules"] == cognition.RULES and not row["grant_id"]
                    preserved = stored == case["preserve"] and row["source_hash"] == hash_text(text)
                    if row["kind"] == "owner_fact":
                        selected = assisted_claim.selection(stored, 0, len(stored))
                        value = selected.rstrip("。！!")
                        response = dict(kind="fact", topic=row["topic"], quote=selected, value=value, qualifiers=[])
                        claim, _ = assisted_claim.result(json.dumps(response, ensure_ascii=False), selected)
                        preserved = preserved and claim.content == value
                    command("ignore", source_event_id=event)
                results.append(dict(text=text, expected=[case["kind"], case["topic"]], actual=list(actual),
                                    preserved=preserved))
    positives = [r for r in results if r["expected"][0]]
    discovered = [r for r in positives if r["actual"][0]]
    return dict(total=len(results), positives=len(positives), discovered=len(discovered),
                false_positives=sum(bool(r["actual"][0]) for r in results if not r["expected"][0]),
                wrong_kind_or_topic=sum(r["expected"] != r["actual"] for r in discovered),
                retained=sum(r["preserved"] for r in discovered), rows=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, help="omit for the original 28")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(json.loads(args.cases.read_bytes()) if args.cases else historical())
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print({k:v for k,v in result.items() if k != "rows"})

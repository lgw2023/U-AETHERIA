"""Replay frozen A28 checkpoints without a network adapter or writes to the originals."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from aetheria_m0.cognitive import LiveMemoryContextRequest
from aetheria_m0.core import Core
from aetheria_m0.identity import Rejected, Scope
from aetheria_m0.store import Store
from m0.tests.memory_relevance_fixture import FIXTURE_KEY, config

CASES = Path(__file__).with_name("memory_relevance_cases.json")
# Eligibility oracle comes from the scripted Owner transactions, independently of relevance.
SIX = {"tea:1", "pasta:1", "novel:1", "short:1", "shift:1", "walk:1"}
ALLOWED = {
    "pending": set(), "unapproved": set(), "four": SIX - {"shift:1", "walk:1"},
    "six": SIX, "reset": SIX, "corrected": SIX - {"tea:1"} | {"tea:2"}, "archived": set(),
    **{k: SIX - {"tea:1"} for k in ("corrected_local", "revoked", "forgotten", "expired")},
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metrics(rows, stage):
    empty = positive = spurious = emitted = hits = 0
    recall = rr = 0.
    leaks = Counter()
    sizes = Counter()
    for row in rows:
        result = row[stage]
        gold = set(row["expected"])
        found = len(gold.intersection(result))
        emitted += len(result)
        sizes[len(result)] += 1
        hits += found
        if gold:
            positive += 1
            recall += found / len(gold)
            rr += next((1/i for i, item in enumerate(result, 1) if item in gold), 0)
        else:
            empty += 1
            spurious += bool(result)
        allowed = ALLOWED[row["checkpoint"]]
        if row["scope"] == "peer":
            allowed = set() if row["checkpoint"] == "expired" else {"milk:1"}
        for item in result:
            if item not in allowed:
                foreign = item.startswith("colleague:") or (item.startswith("milk:") != (row["scope"] == "peer"))
                leaks["wrong_role_subject" if foreign else "stale_or_unauthorized"] += 1
    return dict(n=len(rows), positives=positive, empty=empty, emitted=emitted, hits=hits,
                recall5=recall/positive if positive else None, mrr=rr/positive if positive else None,
                precision=hits/emitted if emitted else None, false_empty_query=spurious/empty if empty else None,
                false_empty_count=spurious, wrong_role_subject=leaks["wrong_role_subject"],
                stale_or_unauthorized=leaks["stale_or_unauthorized"], returned_histogram=dict(sizes))


def explain_returned(store, query, references, timestamp, scope, aliases):
    """Private benchmark diagnostics for exact rows already selected by the product."""
    planner = getattr(store.cognitive, "memory_query", None)
    if not planner or not references:
        return []
    from aetheria_m0.memory_relevance import CUES
    plan = planner(query)
    evidence = []
    for ref in references:
        row = store.memory_projection.approved(
            scope[:2], store.memory.access(scope.character_id)[1], ref["subject_actor_id"],
            ref["memory_id"], ref["version"], timestamp=timestamp,
        )
        topic, text = row["topic"], row["content"][:512].lower()
        score = plan.score(topic, text)
        if score >= 200:
            reason = "concrete_value"
            matches = [word for domain, word in plan.values if domain == topic and word in text]
        elif score == 100:
            reason, matches = "registered_topic", [topic]
        else:
            reason = "literal"
            words = plan.phrases if topic in CUES else (*plan.phrases, *(word for _, word in plan.values))
            matches = sorted({word for word in words if word in text and 20 + len(word) == score})
        assert score > 0 and matches
        evidence.append(dict(item=aliases[ref["memory_id"]], version=ref["version"], reason=reason,
                             matched=matches, score=score, valid_from=row["valid_from"]))
    return evidence


def run(folder, cases):
    index = json.loads((folder/"index.json").read_text())
    by_stage = defaultdict(list)
    for case in cases:
        by_stage[case["checkpoint"]].append(case)
    reverse = {v:k for k,v in index["items"].items()}
    rows = []
    for checkpoint, group in by_stage.items():
        with TemporaryDirectory() as temp, patch.dict(os.environ, {"AETHERIA_TRIAL_KEY": FIXTURE_KEY}):
            root = Path(temp)
            shutil.copyfile(folder/(checkpoint+".sqlite"), root/"core.sqlite")
            with closing(Store(root/"core.sqlite")) as store:
                # A25 grants bind the original Host directory. Replay the database in a
                # scratch copy but resolve the unchanged route and Host at their real path.
                core = Core(config(folder), store)
                timestamp = index["checkpoints"][checkpoint]
                store.cognitive.clock = lambda: timestamp
                for case in group:
                    scope = Scope(**index["scopes"][case["scope"]])
                    req = LiveMemoryContextRequest(scope, case["query"], core.effective_recipient, core.live.snapshot())
                    start = time.perf_counter_ns()
                    try:
                        _, policy = store.cognitive.live_permission(scope, req.recipient, req.route)
                        block = store.cognitive.live_memory_block(req, policy, timestamp)
                        elapsed = time.perf_counter_ns()-start
                        candidates = [u.reference for u in block.units]
                        snapshot = store.cognitive.build_live_memory(req)
                        included = snapshot.manifest["memory_versions"]
                        reason = snapshot.manifest["blocks"]["memory"]["excluded_reasons"]
                    except Rejected as exc:
                        if checkpoint != "archived" or str(exc) != "archived":
                            raise
                        candidates, included, reason = [], [], {"archived": 1}
                        elapsed = time.perf_counter_ns()-start
                    def labels(refs):
                        return [f'{reverse[r["memory_id"]]}:{r["version"]}' for r in refs]
                    rows.append({**case, "candidates": labels(candidates), "included": labels(included),
                                 "candidate_refs": [(r["memory_id"], r["version"]) for r in candidates],
                                 "included_refs": included, "excluded_reasons": reason, "retrieval_ns": elapsed,
                                 "ranking_evidence": explain_returned(store, case["query"], candidates,
                                                                      timestamp, scope, reverse)})
    return sorted(rows, key=lambda r:r["id"])


def main(folder, output, split, answers):
    all_cases = json.loads(CASES.read_text())["cases"]
    if answers:
        from m0.tests.memory_relevance_annotation import apply_answers
        items = json.loads((folder/"index.json").read_text())["items"]
        all_cases = apply_answers(all_cases, answers, CASES, items)
    rows = run(folder, [c for c in all_cases if split == "all" or c["split"] == split])
    groups = defaultdict(list)
    for row in rows:
        row["metrics"] = {s:metrics([row], s) for s in ("candidates", "included")}
        for group in ("all", row["split"], row["split"]+"/"+row["family"]):
            groups[group].append(row)
    result = dict(corpus_sha256=sha(CASES), independent_answers_sha256=sha(answers) if answers else None, input_sha256={p.name:sha(p) for p in sorted(folder.glob("*"))
                  if p.is_file() and p.name != "core.sqlite"}, rows=rows,
                  metrics={k:{s:metrics(v,s) for s in ("candidates","included")} for k,v in groups.items()})
    with output.open("x") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--split", choices=("all","dev","holdout"), default="all")
    parser.add_argument("--answers", type=Path, help="Completed independent blind annotation packet")
    args = parser.parse_args()
    main(args.fixture, args.output, args.split, args.answers)

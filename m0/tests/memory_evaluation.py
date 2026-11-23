"""Measure the reviewed Chinese fixture vocabulary through persistence and search."""
import json
from pathlib import Path

from aetheria_m0.store import Rejected, Store
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card, source

DATASET = Path(__file__).with_name("memory_zh_cases.json")


def evaluate():
    cases = json.loads(DATASET.read_text())
    store = Store(":memory:")
    groups, found, results = {}, {}, []
    try:
        for case in cases:
            identifier = case["id"]
            group = case.get("group", identifier)
            if group in groups:
                card = groups[group]
                scope = scopes_card(store, card["character_id"])
            else:
                card, scope = new_conversation(store)
                groups[group] = card
            character = scope.character_id
            event = source(store, scope, identifier, case["input"], reply=case.get("reply", "fixture reply"),
                           kind=case.get("source_kind", "user"))
            extracted = store.memory.extract(character, event)
            candidate_id = extracted["candidate_id"]
            replay = store.memory.extract(character, event)
            duplicate = replay != extracted or (case.get("same_as") is not None
                                                 and candidate_id != found[case["same_as"]])
            found[identifier] = candidate_id
            if candidate_id is None:
                results.append({"id": identifier, "review": "no_candidate", "duplicate": duplicate})
                continue
            candidate = store.memory.inspect(character, candidate_id)
            subject = candidate["subject_actor_id"]
            kind = candidate["subject_kind"]
            expected_actor = (store.identity.owner()["actor_id"] if case.get("subject") == "owner" else
                              card["actor_id"] if case.get("subject") == "character" else None)
            wrong_subject = kind != case.get("subject") or subject != expected_actor
            evidence = any(ref["source_event_id"] == event and ref["history_seq"] and "content" not in ref
                           for ref in candidate["evidence_refs"])
            policy = case.get("review")
            outcome = "unreviewed"
            if policy == "already_accepted":
                outcome = candidate["status"]
            elif policy == "reject":
                outcome = store.memory.review(character, candidate_id, "review",
                                              {"action":"reject","expected_version":1})["status"]
            elif policy in ("accept", "bind_accept"):
                if policy == "bind_accept":
                    external = store.identity.confirm_external(character, "合成同事甲")["subject_actor_id"]
                    store.memory.review(character, candidate_id, "bind",
                                        {"action":"edit","expected_version":1,"subject_actor_id":external})
                outcome = store.memory.review(character, candidate_id, "review", {
                    "action":"accept", "expected_version":2 if policy == "bind_accept" else 1,
                })["status"]
            elif policy in ("blocked_subject", "blocked_sensitive"):
                try:
                    store.memory.review(character, candidate_id, "blocked",
                                        {"action":"accept","expected_version":1})
                    outcome = "unexpected_acceptance"
                except Rejected as error:
                    outcome = str(error)
            results.append({"id": identifier, "type": candidate["memory_type"], "subject_kind": kind,
                            "wrong_subject": wrong_subject, "duplicate": duplicate,
                            "evidence_matches": evidence, "review": outcome,
                            "explicit": bool(candidate["explicit_request"])})
        expected = {case["id"]: case for case in cases}
        proposed = [row for row in results if "type" in row]
        eligible = [case for case in cases if "expected_type" in case]
        misses = [row["id"] for row in results if "type" not in row and row["id"] in {case["id"] for case in eligible}]
        type_mismatches = sum(row["type"] != expected[row["id"]].get("expected_type") for row in proposed)
        report = {"dataset": "memory_zh_cases.json", "case_count": len(cases), "expected_candidates": len(eligible),
                  "emitted_candidates_including_repeat": len(proposed),
                  "unique_candidates": len({identifier for identifier in found.values() if identifier}),
                  "missed_candidates": misses, "type_mismatches": type_mismatches,
                  "metrics": {"wrong_subject_rate": sum(row["wrong_subject"] for row in proposed)/len(proposed),
                              "duplicate_rate": sum(row["duplicate"] for row in results)/len(results),
                              "evidence_coverage": sum(row["evidence_matches"] for row in proposed)/len(proposed),
                              "candidate_recall": (len(eligible) - len(misses))/len(eligible)},
                  "review_outcomes": {status: sum(row["review"] == status for row in results)
                                      for status in sorted({row["review"] for row in results})},
                  "cases": results}
        return report
    finally:
        store.close()


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2, sort_keys=True))

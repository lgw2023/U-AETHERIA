"""End-to-end local assessment over closed synthetic Chinese v5 data."""
from contextlib import closing
import json
from pathlib import Path

from aetheria_m0.history import build
from aetheria_m0.store import Rejected, Store
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card, source


def exercise(case):
    with closing(Store(":memory:")) as store:
        card, scope = new_conversation(store)
        peer_scope = scopes_card(store, scope.character_id)
        character, persona = scope.character_id, store.persona
        event_ids = []
        for index in range(case["sources"]):
            reply = case.get("reply")
            event = source(store, scope if index % 2 == 0 else peer_scope, f"op-{index}", case["text"],
                           kind="assistant" if reply else "user", reply=reply or "普通回复")
            event_ids.append(event)
            extracted = store.memory.extract(character, event)
            for _ in range(case.get("replays", 0)):
                if store.memory.extract(character, event) != extracted:
                    raise AssertionError("idempotent extraction changed")
        memory_candidate = extracted["candidate_id"]
        row = {"id": case["id"], "expected": case.get("expected"), "candidate": None, "outcome": "no_seed"}
        if memory_candidate is None:
            return row
        def memory_review(action, version, **fields):
            target = fields.pop("target", memory_candidate)
            return store.memory.review(character, target, "memory-" + action,
                                       {"action": action, "expected_version": version, **fields})
        if case.get("pending"):
            return {**row, "outcome":"pending_memory"}
        if case.get("rejected"):
            memory_review("reject", 1)
            return {**row, "outcome":"rejected_memory"}
        try:
            version = 1
            if case.get("external"):
                external = store.identity.confirm_external(character, "合成同事")["subject_actor_id"]
                version = memory_review("edit", 1, subject_actor_id=external)["version"]
            item = memory_review("accept", version)["memory_id"]
            proposal = persona.evaluate(character, item, 1, 1, 1)
        except Rejected as exc:
            return {**row, "outcome":str(exc)}
        candidate = proposal["candidate_id"]
        if candidate is None:
            return {**row, "outcome":proposal["status"]}
        detail = persona.inspect(character, candidate)
        refs = detail["evidence_refs"]
        expected_refs = set(event_ids)
        row.update(candidate=detail["field_id"], right_subject=detail["subject_actor_id"] == card["actor_id"],
                   covered=({ref["source_event_id"] for ref in refs} == expected_refs
                            and all((ref["memory_id"], ref["memory_version"]) == (item, 1) for ref in refs)
                            and len({ref["turn_id"] for ref in refs}) == len(expected_refs)),
                   duplicate=(persona.evaluate(character, item, 1, 1, 1)["candidate_id"] != candidate
                              or len(persona.candidates_page(character, None, 12)["items"]) != 1),
                   outcome=proposal["status"])
        def control(action, expected, **fields):
            return persona.control(character, "persona-" + action,
                                   {"action":action, "expected_persona_version":expected, **fields})
        review = {"candidate_id":candidate, "expected_candidate_version":1}
        mode = case.get("exercise")
        if mode is None:
            return row
        if mode in ("stale", "conflict"):
            field = detail["field_id"] if mode == "conflict" else "values"
            user_value = {"value":"用户明确选择", "scene":"合成场景"}
            control("edit", 1, field_id=field, value=user_value)
            try:
                control("accept", 2, **review)
            except Rejected as exc:
                row["stale_rejected"] = str(exc) == "version_conflict"
            else:
                row["stale_rejected"] = False
            if mode == "conflict":
                row["user_edit_preserved"] = persona.get(character)["fields"][field] == user_value
            return {**row, "outcome":persona.inspect(character, candidate)["status"]}
        if mode == "reject":
            control("reject", 1, **review)
            return {**row, "outcome":persona.evaluate(character, item, 1, 1, 1)["status"]}
        control("accept", 1, **review)
        saved = persona.get(character)["fields"]
        target = 1 if mode == "rollback" else 2
        if mode == "forget":
            memory_review("forget", 1, target=item)
        elif mode == "correct":
            memory_review("correct", 1, target=item, content="共同完成：拼图")
        elif mode == "revoke":
            archived = store.identity.set_state(character, "archived", 1, store.withdraw_queued)
            store.identity.set_state(character, "active", archived["version"], store.withdraw_queued)
        control("rollback", 2, target_version=target)
        head = persona.get(character)
        expected_middle = saved if mode == "rollback" else {}
        row["rollback_integrity"] = (
            (head["version"], head["parent_version"], head["restored_from"]) == (3, 2, target)
            and head["fields"] == {}
            and build(store, scope, include_persona=True)[0]["persona"]["fields"] == {}
            and persona.get(character, 2)["fields"] == expected_middle
            and not head["evidence_refs"]
        )
        if mode == "rollback":
            row["duplicate"] |= persona.evaluate(character, item, 1, 3, 1)["candidate_id"] != candidate
        return {**row, "outcome":"rolled_back"}


def evaluate():
    cases = json.loads(Path(__file__).with_name("persona_zh_cases.json").read_text())
    rows = [exercise(case) for case in cases]
    proposed = [row for row in rows if row["candidate"]]
    expected = [row for row in rows if row["expected"]]

    def ratio(rows, measure):
        return {"numerator":sum(measure(row) for row in rows), "denominator":len(rows)}

    def measured(key):
        return ratio([row for row in rows if key in row], lambda row: row[key])

    return {"cases":len(rows), "proposed":len(proposed), "expected":len(expected),
            "metrics":{"candidate_precision":ratio(proposed, lambda r: r["candidate"] == r["expected"] and r["right_subject"]),
                       "candidate_recall":ratio(expected, lambda r: r["candidate"] == r["expected"]),
                       "evidence_coverage":measured("covered"),
                       "wrong_subject_rate":ratio(proposed, lambda r: not r["right_subject"]),
                       "duplicate_evolution_rate":measured("duplicate"),
                       "stale_candidate_rejection_rate":measured("stale_rejected"),
                       "user_edit_conflict_rate":ratio([r for r in rows if "user_edit_preserved" in r],
                                                     lambda r: not r["user_edit_preserved"]),
                       "rollback_integrity":measured("rollback_integrity")},
            "results": rows}


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2, sort_keys=True, ensure_ascii=False))

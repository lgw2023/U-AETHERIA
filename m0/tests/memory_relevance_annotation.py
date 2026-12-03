"""Bind independently completed blind answers to the unchanged questions and exact versions."""
import hashlib
import json
from pathlib import Path


# Eligibility oracle comes from the scripted Owner transactions, independently of relevance.
SIX = {"tea:1", "pasta:1", "novel:1", "short:1", "shift:1", "walk:1"}
ALLOWED = {
    "pending": set(), "unapproved": set(), "four": SIX - {"shift:1", "walk:1"},
    "six": SIX, "reset": SIX, "corrected": SIX - {"tea:1"} | {"tea:2"}, "archived": set(),
    **{k: SIX - {"tea:1"} for k in ("corrected_local", "revoked", "forgotten", "expired")},
}


def allowed_versions(case):
    if case["scope"] == "peer":
        return set() if case["checkpoint"] == "expired" else {"milk:1"}
    return ALLOWED[case["checkpoint"]]


def apply_answers(cases, path, corpus, items):
    packet = json.loads(Path(path).read_bytes())
    if packet["情境集SHA256"] != hashlib.sha256(corpus.read_bytes()).hexdigest():
        raise ValueError("annotation corpus mismatch")
    dictionary = packet["版本字典"]
    known = set.union(*ALLOWED.values()) | {"milk:1"}
    if set(dictionary) != known:
        raise ValueError("annotation version dictionary mismatch")
    for alias, spec in dictionary.items():
        name, version = alias.split(":")
        if spec["MemoryItem"] != items[name] or spec["Version"] != int(version):
            raise ValueError(f"version mismatch for {alias}")
    rows = packet["情境"]
    if len(rows) != len(cases):
        raise ValueError("all questions must be annotated")
    annotated = []
    for case, answer in zip(cases, rows, strict=True):
        gold = answer["应召回"]
        allowed = allowed_versions(case)
        if (answer["编号"] != case["id"] or answer["问题"] != case["query"] or not isinstance(gold, list)
                or set(answer["可用版本"]) != allowed
                or not all(isinstance(label, str) and label in allowed for label in gold)
                or len(set(gold)) != len(gold)):
            raise ValueError(f"incomplete or mismatched answer for {case['id']}")
        annotated.append({**case, "expected": gold})
    return annotated

"""Bind independently completed blind answers to the unchanged questions and exact versions."""
import hashlib
import json
from pathlib import Path


def apply_answers(cases, path, corpus, items):
    packet = json.loads(Path(path).read_bytes())
    if packet["情境集SHA256"] != hashlib.sha256(corpus.read_bytes()).hexdigest():
        raise ValueError("annotation corpus mismatch")
    dictionary = packet["版本字典"]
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
        if (answer["编号"] != case["id"] or answer["问题"] != case["query"] or not isinstance(gold, list)
                or not all(isinstance(label, str) and label in dictionary for label in gold)
                or len(set(gold)) != len(gold)):
            raise ValueError(f"incomplete or mismatched answer for {case['id']}")
        annotated.append({**case, "expected": gold})
    return annotated

"""Role-labelled projection and a deterministic, bounded rebuild envelope."""
from hashlib import sha256
import json

VERSION = 1
ESTIMATOR_VERSION = "ascii-json-bytes-v1"
MAX_TURNS = 16
TOKEN_BUDGET = 8_192
FRAME_OVERHEAD = 512
TERMINAL = ("completed", "cancelled", "failed", "unknown")


def encode(value):
    data = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    for char in "<>&":
        data = data.replace(char, f"\\u{ord(char):04x}")
    return data.encode("ascii")


def project(store, row):
    operation = row["operation"]
    entries = []
    # Uncertain past requests remain in Core; do not present them as current actions.
    if row["state"] in {"completed", "cancelled", "failed"}:
        entries.append({"role": "user", "text": row["content"]})
    if row["state"] == "completed":
        entries.extend({"role": "assistant", "text": message["content"]} for message in store.db.execute("""
            SELECT content FROM conversation_history
            WHERE operation=? AND kind='assistant' ORDER BY seq
        """, (operation,)))
    for call in store.tools(operation):
        entries.append({"role": "tool", "name": call["tool_name"], "status": call["effect_state"]})
    return {"seq": row["seq"], "state": row["state"], "entries": entries}


def build(store):
    # Each ASCII byte counts as one estimated token. Reserve room for DSH framing;
    # this estimates the history contribution only, independent of model tokenizers.
    total = store.db.execute("""
        SELECT count(*) FROM turns WHERE state IN (?,?,?,?)
    """, TERMINAL).fetchone()[0]
    high = store.db.execute("SELECT coalesce(max(seq),0) FROM conversation_history").fetchone()[0]
    candidates = store.db.execute("""
        SELECT h.seq,h.operation,h.content,t.state FROM conversation_history h
        JOIN turns t ON t.operation=h.operation WHERE h.kind='user' AND t.state IN (?,?,?,?)
        ORDER BY h.seq DESC LIMIT ?
    """, (*TERMINAL, MAX_TURNS)).fetchall()
    result = []
    for candidate in candidates:
        group = project(store, candidate)
        if len(encode([group, *result])) + FRAME_OVERHEAD > TOKEN_BUDGET:
            break
        result.insert(0, group)
    document = {"version": VERSION, "as_of_seq": high,
                "first_seq": result[0]["seq"] if result else None,
                "last_seq": result[-1]["seq"] if result else None,
                "included_turns": len(result), "omitted_turns": total - len(result),
                "token_budget": TOKEN_BUDGET, "estimated_tokens": len(encode(result)) + FRAME_OVERHEAD,
                "turns": result}
    metadata = {key: value for key, value in document.items() if key != "turns"}
    return document, {**metadata, "hash": sha256(encode(document)).hexdigest()}

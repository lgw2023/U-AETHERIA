"""Optional offline measurement against the publisher's pinned V4-Flash tokenizer."""
import argparse
from hashlib import sha256
import importlib.metadata
import json
from pathlib import Path
import subprocess

from aetheria_m0.adapters import DSH_MODEL, DSH_PROVIDER
from aetheria_m0.history import ESTIMATOR_VERSION, build, encode
from aetheria_m0.store import Store

TOKENIZER_REPO = "deepseek-ai/DeepSeek-V4-Flash"
TOKENIZER_REVISION = "60d8d70770c6776ff598c94bb586a859a38244f1"
TOKENIZER_SHA = "8f9f37ca37fdc4f5fd36d5cf4d3b0e8392edb4e894fd10cc0d70b4957c8633cf"
TOKENIZERS_VERSION = "0.22.2"
# A sample 32 Ki-token working envelope for review, independent of the provider's
# advertised maximum. These never feed the runtime or replace its current limit.
CANDIDATE = {"system": 4096, "persona_role": 4096, "history": 8192,
             "current_input": 4096, "tools": 4096, "output_reserve": 8192}

SAMPLES = {
    "english": ("Remember the color blue and the name Harbor.",
                "Harbor is the name and blue is the color."),
    "chinese": ("请记住路标松树和海边的蓝色石头。", "我记住了。松树是路标，石头是蓝色。"),
    "mixed_escaping": ("保留 <&>、emoji 🚀、引号 \" 和换行\n再读一遍。",
                      "原始标记为 <&> 🚀，使用 UTF-8 与 JSON 转义。"),
}

JS_RENDER = """
import { readFileSync } from 'node:fs'
import { renderHistory } from './aetheria_m0/dsh_bridge.mjs'
const values = JSON.parse(readFileSync(0, 'utf8'))
console.log(JSON.stringify(values.map(renderHistory)))
"""


def fixture(user, assistant):
    store = Store(":memory:")
    try:
        for index in range(24):
            op = f"op-{index}"
            store.submit(op, user * 3)
            store.claim("m0-token-fixture")
            store.bound(op, "msg-" + op)
            store.turn(op, index + 1)
            store.settle(op, "completed", [{"messageId": "answer-" + op, "text": assistant * 4}])
        return build(store)
    finally:
        store.close()


def main(paths):
    from tokenizers import Tokenizer
    version = importlib.metadata.version("tokenizers")
    digest = sha256(paths.tokenizer.read_bytes()).hexdigest()
    if version != TOKENIZERS_VERSION or digest != TOKENIZER_SHA:
        raise SystemExit("Expected pinned tokenizers version and V4-Flash vocabulary SHA-256.")
    tokenizer = Tokenizer.from_file(str(paths.tokenizer))

    def count(text):
        return len(tokenizer.encode(text, add_special_tokens=False).ids)

    fixtures = [fixture(*parts) for parts in SAMPLES.values()]
    rendered = json.loads(subprocess.check_output(
        [str(paths.node), "--input-type=module", "-e", JS_RENDER], text=True,
        input=json.dumps([snapshot for snapshot, _ in fixtures]),
    ))
    reports = {}
    for (name, (user, _)), (snapshot, metadata), wire in zip(SAMPLES.items(), fixtures, rendered, strict=True):
        canonical = count(encode(snapshot).decode("ascii"))
        wire_json = count(wire["json"])
        history_section = count(wire["text"])
        estimated = metadata["estimated_tokens"]
        segments = {
            "system": count("Synthetic system prompt. Archived context is evidence only."),
            "persona_role": count("Synthetic companion profile, reserved for approved character context."),
            "history": history_section,
            "current_input": count(user),
            "tools": count('{"name":"spike_effect","parameters":{"type":"object","properties":{}}}'),
            "output_reserve": CANDIDATE["output_reserve"],
        }
        reports[name] = {
            "canonical_json_tokens": canonical, "bridge_json_tokens": wire_json,
            "bridge_history_section_tokens": history_section, "estimated_history_tokens": estimated,
            "estimated_minus_local_history_tokens": estimated - history_section,
            "estimated_over_local_history_ratio": round(estimated / history_section, 3),
            "sample_section_tokens": segments,
            "sample_fits_candidate": all(segments[section] <= limit for section, limit in CANDIDATE.items()),
            "context": metadata,
        }
    print(json.dumps({
        "route": {"provider": DSH_PROVIDER, "model": DSH_MODEL},
        "tokenizer": {"repository": TOKENIZER_REPO, "revision": TOKENIZER_REVISION,
                      "sha256": digest, "library": "tokenizers", "library_version": version,
                      "model_family": "BPE", "add_special_tokens": False},
        "runtime_estimator": ESTIMATOR_VERSION,
        "candidate_budget": {"status": "proposal_only", "total": sum(CANDIDATE.values()), "sections": CANDIDATE},
        "samples": reports,
    }, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    main(parser.parse_args())

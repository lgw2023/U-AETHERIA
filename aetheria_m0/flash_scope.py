"""Select applicable sections of the reviewed Flash instructions.

Only *after* the full contract has passed its usual transport checks. No
input text can become an instruction. A retry selects the same sections.
"""
import json


def sections(prompt, *starts):
    result = []
    for start in starts:
        head, marker, tail = prompt.partition("\n" + start)
        if not marker:
            raise ValueError("contract section missing")
        result.append(head)
        prompt = start + tail
    return (*result, prompt)


def fidelity(prompt, claims):
    common, moves, base, preference, plans, people, veto = sections(
        prompt, "若有 plans", "无 plans", "1. ", "2. ", "3. ", "反讽")
    return "\n".join(filter(None, (
        common, moves if any("plans" in r for r in claims) else "", base,
        preference if any(r["claim"].get("stance") in ("like", "habit", "dislike") for r in claims) else "",
        plans if any("identity" not in r and r["claim"].get("stance") not in ("like", "habit", "dislike")
                     for r in claims) else "",
        people if any("identity" in r for r in claims) else "", veto)))


def reflection(prompt, payload):
    from .evolution_contract import OBSERVE
    prompt = prompt.removesuffix("\n" + OBSERVE)
    schema, observation, correction, proposal, safety = sections(
        prompt, "summary ", "corrections ", "仅有本次", "不得输出")
    parts = [schema]
    if payload["mode"] != "brake":
        parts.append(observation)
    if payload["learned"]:
        parts.append(correction)
    if payload["completed"] and payload["mode"] == "reflect" and not payload.get("exchange"):
        parts.append(proposal)
    if payload.get("exchange") and payload["mode"] == "reflect":
        parts.append(OBSERVE)
    return "\n".join([*parts, safety])


def chapters(prompt, payload):
    intro, sample, notes, proposal, review = sections(
        prompt, "否则按", "evidence ", "仅当没有", "reviewing ")
    if payload.get("notes_only"):
        # Use the approved empty proposal array in the positive example too.
        sample = sample.partition('"proposals":')[0] + intro[intro.index('"proposals":'):intro.index('}')+1]
        proposal = ""
    if not payload.get("reviewing"):
        review = ""
    return "\n".join(filter(None, (intro, sample, notes, proposal, review)))


def select(instruction, text):
    from . import batch_fidelity, chapters as archive
    select_sections = {batch_fidelity.INSTRUCTION: fidelity, archive.INSTRUCTION: chapters,
                       archive.REFLECTION: reflection}.get(instruction)
    if select_sections is None:
        return instruction
    try:
        data = json.loads(text.rsplit("\n", 1)[-1])
        return select_sections(instruction, data)
    except (IndexError, KeyError, TypeError, AttributeError, ValueError):
        # Older transports with no structured envelope retain the full contract.
        return instruction

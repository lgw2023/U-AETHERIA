"""Load the two independently registered R04 offline walking profiles."""
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType

from loco2.assets import FrozenS05, ROOT, digest, read
from loco2.evaluate import Evaluator
from loco2.plan import Reach
from loco2.s04 import FrozenS04

from r04_assets import attach
from s04_walk import Candidate

PROFILES = Path(__file__).with_name("profiles")


def load_profile(direction, materials, gait="d16", *, allow_candidate=False):
    if direction not in ("s04", "s05") or gait not in ("d16", "d36", "d48") or (gait == "d48" and direction != "s05"):
        raise ValueError("unknown offline walking profile")
    profile = read(PROFILES / f"{direction}.json")
    gate = profile["native_gate_manifest"]
    if profile["status"] != "frozen-offline" or digest(PROFILES / gate["file"]) != gate["sha256"]:
        raise ValueError("R04 frozen gate identity mismatch")
    variant = {}
    if gait != "d16":
        source = PROFILES / f"{direction}.json"
        variant = read(PROFILES / f"{direction}-{gait}.json")
        if digest(source) != variant["base_profile_sha256"]:
            raise ValueError(f"{gait.upper()} base profile identity mismatch")
        gate = variant.get("native_gate_manifest")
        if variant["status"] == "frozen-offline":
            if not gate or digest(PROFILES / gate["file"]) != gate["sha256"]:
                raise ValueError(f"{gait.upper()} frozen gate identity mismatch")
        elif variant["status"] != "candidate" or not allow_candidate:
            raise ValueError(f"{gait.upper()} profile awaits native acceptance")
    for dependency, expected in profile["loco_inputs_sha256"].items():
        if digest(ROOT / dependency) != expected:
            raise ValueError(f"R04 dependency identity mismatch: {dependency}")
    rig = (FrozenS04 if direction == "s04" else FrozenS05)()
    identity_path = materials / (profile["increment"]["id"] + ".json")
    if digest(identity_path) != profile["increment_record_sha256"]:
        raise ValueError("R04 increment provenance does not match the profile")
    lining = variant.get("lining_reveal", "near-left")
    original_stack = attach(rig, materials, direction, profile["increment"]["png_sha256"], lining=lining)
    rig.lining_reveal = lining
    base = Reach.read(read(ROOT / profile["base"]))
    candidate = Candidate(base, profile_id=profile["id"], facing=profile["facing"],
                          lead=profile["lead"], lifts=tuple(profile["lifts_px"]),
                          transition_window=tuple(profile["transition_window"]),
                          steady_window=tuple(profile["steady_window"]),
                          near_swing_bias=profile["near_swing_bias"],
                          near_clearance=profile["near_clearance"])
    if variant:
        periods = MappingProxyType({tier: Fraction(*ratio) for tier, ratio in variant["steady_periods_s"].items()})
        stride = variant["stride_px"]
        if (tuple(periods) != ("low",) or periods["low"] <= 0 or stride != int(gait[1:])
                or variant["root_travel_px"] != [stride//4, stride, stride//4]
                or Fraction(*variant["transition_duration_over_steady"]) != Fraction(1, 2)):
            raise ValueError(f"invalid {gait.upper()} gait parameters")
        candidate = replace(candidate, profile_id=variant["id"], stride_px=stride, periods=periods)
    if rig.spec.get("projection_sign", 1) != profile["projection_sign"]:
        raise ValueError("R04 projection does not match the frozen view")
    return candidate, rig, Evaluator(rig), original_stack

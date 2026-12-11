"""Load the two independently registered R04 offline walking profiles."""
from pathlib import Path

from loco2.assets import FrozenS05, ROOT, digest, read
from loco2.evaluate import Evaluator
from loco2.plan import Reach
from loco2.s04 import FrozenS04

from r04_assets import attach
from s04_walk import Candidate

PROFILES = Path(__file__).with_name("profiles")


def load_profile(direction, materials):
    profile = read(PROFILES / f"{direction}.json")
    gate = profile["native_gate_manifest"]
    if profile["status"] != "frozen-offline" or digest(PROFILES / gate["file"]) != gate["sha256"]:
        raise ValueError("R04 frozen gate identity mismatch")
    for dependency, expected in profile["loco_inputs_sha256"].items():
        if digest(ROOT / dependency) != expected:
            raise ValueError(f"R04 dependency identity mismatch: {dependency}")
    rig = (FrozenS04 if direction == "s04" else FrozenS05)()
    identity_path = materials / (profile["increment"]["id"] + ".json")
    if digest(identity_path) != profile["increment_record_sha256"]:
        raise ValueError("R04 increment provenance does not match the profile")
    original_stack = attach(rig, materials, direction, profile["increment"]["png_sha256"])
    base = Reach.read(read(ROOT / profile["base"]))
    candidate = Candidate(base, profile_id=profile["id"], facing=profile["facing"],
                          lead=profile["lead"], lifts=tuple(profile["lifts_px"]),
                          transition_window=tuple(profile["transition_window"]),
                          steady_window=tuple(profile["steady_window"]),
                          near_swing_bias=profile["near_swing_bias"],
                          near_clearance=profile["near_clearance"])
    if rig.spec.get("projection_sign", 1) != profile["projection_sign"]:
        raise ValueError("R04 projection does not match the frozen view")
    return candidate, rig, Evaluator(rig), original_stack

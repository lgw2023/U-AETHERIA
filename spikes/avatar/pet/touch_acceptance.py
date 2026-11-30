"""Finite native tap races on an isolated, previously confirmed work-outfit profile."""
import argparse
from contextlib import ExitStack, contextmanager
import plistlib
import json
import os
from pathlib import Path
import tempfile
from threading import Event
import time
from unittest.mock import patch

from base_expression_acceptance import select
from base_expressions import ExpressionPackage
from base_motion_acceptance import apply, rgba, rows
from outfit_link import OutfitLink
from workshop import read_workshop
from quick_chat_acceptance import control, inspect, ipc, open_chat
from state_follow_acceptance import arguments
from static_outfits import StaticPackages
from workshop_acceptance import Catalog, build, domain_state, owned_host, session
from work_motion import BASE, WORK, MOTIONS, MotionPackage
from m0.tests.provider import provider


@contextmanager
def delayed(cls, method):
    original = getattr(cls, method)
    entered, release = Event(), Event()

    def read(*args, **kw):
        entered.set()
        if not release.wait(12):
            raise TimeoutError(method)
        return original(*args, **kw)

    with patch.object(cls, method, read):
        try:
            yield entered, release
        finally:
            release.set()


def touch(phase):
    return lambda row: row["kind"] == "pet_touch" and row["event"]["phase"] == phase


def exercise(opt):
    out = opt.output
    out.mkdir(parents=True, exist_ok=False)
    cases = {}

    def passed(name, **fields):
        cases[name] = fields
        (out/"cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2))
        print(name, flush=True)

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="touch-") as td, ExitStack() as stack:
        root = Path(td)
        endpoint = stack.enter_context(provider())
        args, scope = arguments(root, opt, endpoint)
        args.art_pack = opt.art_pack
        stack.enter_context(patch.dict(os.environ, {"AETHERIA_TEST_SYSTEM_REDUCE_MOTION": "0"}))
        static = StaticPackages(args.state/"static-packages")
        pack = ExpressionPackage(static, "work")
        ExpressionPackage(static, "base").install(opt.base_sample)
        MotionPackage(static, BASE).install(opt.base_sample)
        MotionPackage(static, WORK).install(opt.sample.parent/"motion/sample.json")
        binary = opt.renderer or build(args, root/"build")
        host = stack.enter_context(owned_host(args))
        core = args.core_state
        domain = domain_state(core)
        initial = rows(core)
        catalog = Catalog(args.state/"assets")
        with session(args, binary, catalog, out/"native.jsonl") as pet:
            pet.wait(lambda r: r["kind"] == "outfit_display")
            select(pet, "E07")
            baseline = rgba(pet, out/"manual.png")
            saved = pack.path.read_bytes()
            for case, replacement in (("missing", None), ("damaged", b"damaged isolated package")):
                if replacement is None:
                    pack.path.unlink()
                else:
                    pack.path.write_bytes(replacement)
                mark = pet.runtime.sequence
                pet.runtime.actions.append("gesture")
                outcome = pet.wait(lambda r: touch("failed")(r) or touch("skipped")(r), mark)
                assert not any(touch("visible")(r) for r in pet.runtime.recent(mark))
                assert rgba(pet, out/(case+".png")) == baseline
                pack.path.write_bytes(saved)
                pet.window()
                repaired = pet.send("gesture", touch("completed"))
                passed(case, outcome=outcome["event"], repair=repaired["event"])
            for fixture in ("fail", "late"):
                rejected = pet.send({"touch_draw": fixture}, touch("failed"))
                assert rejected["event"]["reason"] == "undrawn"
                assert rgba(pet, out/(fixture+".png")) == baseline
                done = pet.send("gesture", touch("completed"))
                passed(fixture, failed=rejected["event"], repaired=done["event"])

            pet.window({"manager":"open"}, "appearance_action")
            pet.window({"manager":"stage/work/E07"}, "appearance_action")
            preview = pet.window()["window_preview"]
            assert preview["shown"] == "E07" and not preview["loading"]
            pet.send("gesture", touch("completed"))
            assert pet.window()["window_preview"] == preview
            pet.window({"manager":"close"}, "appearance_action")
            passed("independent-preview", preview=preview)

            # The cancelled decode may deliver after a new expression has mounted its own ticket.
            with delayed(ExpressionPackage, "image") as (entered, release):
                after = pet.runtime.sequence
                pet.runtime.actions.append("gesture")
                assert entered.wait(4)
                pet.runtime.actions.append("outfit/neutral/work")
                chosen = pet.wait(lambda r: r["kind"] == "expression_display" and r["entry"]["id"] == "W01", after)
                release.set()
            time.sleep(1.2)
            assert not any(touch("visible")(r) for r in pet.runtime.recent(after))
            passed("late-load", new_selection=chosen["entry"], cancel=pet.wait(touch("cancelled"), after)["event"])
            assert rows(core) == initial and domain_state(core) == domain and not endpoint.requests
            for key, expected in (("work", 2820), ("base", 8360)):
                if key == "base":
                    apply(pet, key)
                with delayed(MotionPackage, "read") as (entered, release):
                    after = pet.runtime.sequence
                    pet.runtime.actions.append("outfit/play/" + key)
                    assert entered.wait(5)
                    preparing = pet.send("gesture", touch("skipped"))
                    release.set()
                    pet.wait(lambda r: r["kind"] == key + "_motion_ready", after)
                playing = pet.send("gesture", touch("skipped"))
                run = pet.wait(lambda r: r["kind"] == key + "_motion_end", after)["run"]
                assert run["result"] == "completed"
                frames = run["frames"]
                elapsed = run["end_ms"] - frames[0]["at_ms"]
                hold = run["end_ms"] - frames[-1]["at_ms"]
                phases = plistlib.loads(MotionPackage(static, MOTIONS[key]).read())["spec"]["phases"]
                assert [f["route"] for f in frames] == [p["route"] for p in phases]
                assert expected-2 <= elapsed < expected+160 and hold >= phases[-1]["ms"]-2
                assert not any(touch("accepted")(r) for r in pet.runtime.recent(after))
                passed(key+"-busy", preparing=preparing["event"], playing=playing["event"],
                       phases=len(frames), elapsed_ms=elapsed, final_hold_ms=hold)

            seq = pet.runtime.sequence
            pet.runtime.actions.append("outfit/preview/work")
            pet.wait(lambda r: r["kind"] == "outfit_display" and r["mode"] == "preview", seq)
            preview_skip = pet.send("gesture", touch("skipped"))
            pet.runtime.actions.append("outfit/cancel")
            pet.window()
            original_call = OutfitLink.call
            confirming, confirm = Event(), Event()

            def delayed_frame(link, method, fields):
                if method == "outfit_frame":
                    confirming.set()
                    assert confirm.wait(8)
                return original_call(link, method, fields)

            with patch.object(OutfitLink, "call", delayed_frame):
                seq = pet.runtime.sequence
                pet.runtime.actions.append("outfit/apply/base")
                try:
                    assert confirming.wait(6)
                    awaiting = pet.send("gesture", touch("skipped"))
                finally:
                    confirm.set()
                pet.wait(lambda r: r["kind"] == "outfit_display", seq)
            passed("preview-and-confirmation", preview=preview_skip["event"], awaiting=awaiting["event"])

            for action in ("outfit/play/base", "hide", "minimize", "close"):
                after = pet.runtime.sequence
                cancelled = pet.send({"touch_then": action}, touch("cancelled"))
                if action.startswith("outfit/play"):
                    played = pet.wait(lambda r: r["kind"] == "base_motion_end", after)["run"]
                    assert played["result"] == "completed" and len(played["frames"]) == 32
                else:
                    pet.window("restore", "restored")
                assert not any(touch("completed")(r) for r in pet.runtime.recent(after))
                passed("visible-"+action, cancel=cancelled["event"], settled=pet.window()["touch"])

            # Rebinding while an asynchronous smile is being prepared must discard its delivery.
            open_chat(pet)
            other = json.loads((opt.seed/"identity.json").read_text())["other"]
            sibling = dict(scope, conversation_id=ipc(core,"conversation_create",character_id=args.character)["conversation_id"])
            for target in (sibling, other):
                control(pet, "character", id=target["character_id"])
                inspect(pet, lambda r: not r["busy"])
                control(pet, "conversation", id=target["conversation_id"])
                with delayed(ExpressionPackage, "image") as (entered, release):
                    after = pet.runtime.sequence
                    pet.runtime.actions.append("gesture")
                    assert entered.wait(5)
                    control(pet, "bind")
                    inspect(pet, lambda r: r["scope"] == target and not r["busy"])
                    release.set()
                assert pet.wait(touch("cancelled"), after)
                assert not any(touch("visible")(r) for r in pet.runtime.recent(after))
                passed("bind-"+target["conversation_id"], touch=pet.window()["touch"])
            pet.quit()

        with session(args, binary, catalog, out/"ownership.jsonl") as pet:
            # Chat binding is persisted in this isolated profile. Start with its real current character.
            info = pet.window()
            if not info["static_outfit"]["active"]:
                apply(pet, "work")
            with delayed(ExpressionPackage, "image") as (entered, release):
                after = pet.runtime.sequence
                pet.runtime.actions.append("gesture")
                assert entered.wait(5)
                active = pet.window()["static_outfit"]["active"]
                ticket = active["ticket"]
                peer = ipc(core,"outfit_open",character_id=ticket["character_id"],profile_id=ticket["profile_id"])
                pet.wait(touch("cancelled"), after)
                release.set()
            time.sleep(1.1)
            assert not any(touch("visible")(r) for r in pet.runtime.recent(after))
            passed("lease", old=ticket["lease"], peer=peer["lease"], settled=pet.window()["touch"])
            pet.runtime.actions.append("outfit/restore")
            pet.wait(lambda r: r["kind"] == "outfit_display", after)
            pet.send("gesture", touch("completed"))
            first = pet.window()["touch"]
            time.sleep(2.1)
            second = pet.window()["touch"]
            assert first == second and not any(second[k] for k in ("active","loading","temporary","callback","timer"))
            passed("stable", before=first, after=second)
            pet.quit()
        args.state = root/"unbound"
        args.state.mkdir()
        args.character, args.conversation, args.core_state = "local-avatar", None, None
        options, media = read_workshop("DeepSeek", root=opt.art_pack)
        route = "workshop/expressions"
        good_board = media[route]
        media[route] = (b"not a PNG", "image/png")
        stack.enter_context(patch("run.read_workshop", return_value=(options, media)))
        with session(args, binary, Catalog(args.state/"assets"), out/"unbound.jsonl") as pet:
            before = rgba(pet, out/"standalone-idle.png")
            failure = pet.send("gesture", touch("failed"))
            assert rgba(pet, out/"decode-failed.png") == before
            media[route] = good_board
            passed("decode-failure", reason=failure["event"])
            done = pet.send("gesture", touch("completed"))
            assert rgba(pet, out/"standalone-return.png") == before
            assert not (args.state/"chat-binding.json").exists()
            passed("unbound", event=done["event"], rgba=before)
            pet.quit()
        assert host.poll() is None and not endpoint.requests
        passed("cleanup", provider=dict(endpoint.requested), protected_tables_equal=domain_state(core)==domain)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("seed", "sample", "base-sample", "dsh", "art-pack", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--renderer", type=Path)
    exercise(parser.parse_args())


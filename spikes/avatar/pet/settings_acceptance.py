"""Finite display-settings races and fault injection in disposable AppKit profiles."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import plistlib
import tempfile

from base_expressions import ExpressionPackage
from base_motion_acceptance import apply, play, rows
from state_follow_acceptance import arguments
from static_outfits import StaticPackages
from work_motion import BASE, WORK, MotionPackage
from workshop_acceptance import Catalog, build, domain_state, owned_host, parser, session
from m0.tests.provider import provider


def exercise(opt):
    opt.output.mkdir(parents=True, exist_ok=False)
    results = {}

    def record(name, **fields):
        results[name] = fields
        (opt.output / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
        print(name, flush=True)

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="ps-") as td, ExitStack() as stack:
        root = Path(td)
        endpoint = stack.enter_context(provider())
        args, _ = arguments(root, opt, endpoint)
        args.art_pack = opt.art_pack
        packages = StaticPackages(args.state / "static-packages")
        ExpressionPackage(packages, "base").install(opt.base_sample)
        MotionPackage(packages, BASE).install(opt.base_sample)
        MotionPackage(packages, WORK).install(opt.work_motion)
        host = stack.enter_context(owned_host(args))
        binary = build(args, root / "build")
        protected = domain_state(args.core_state)
        with session(args, binary, Catalog(args.state / "assets"), opt.output / "motion.jsonl") as pet:
            pet.wait(lambda r: r["kind"] == "outfit_display")
            assert pet.window()["motion_allowed"], "normal clock requires motion enabled"
            for outfit, duration, count in (("work", 2820, 14), ("base", 8360, 32)):
                if outfit == "base":
                    apply(pet, outfit)
                before = rows(args.core_state)
                after = pet.runtime.sequence
                play(pet, outfit, "ready")
                pet.window("position_locked", "position_locked")
                run = pet.wait(lambda r: r["kind"] == outfit + "_motion_end", after)["run"]
                frames = run["frames"]
                elapsed = run["end_ms"] - frames[0]["at_ms"]
                assert len(frames) == count and run["result"] == "completed" and duration-2 <= elapsed < duration+160
                assert rows(args.core_state) == before
                record(outfit, phases=count, elapsed_ms=elapsed, generation=run["generation"],
                       final_hold_ms=run["end_ms"]-frames[-1]["at_ms"])
            pet.window({"manager": "open"}, "appearance_action")
            pet.window({"manager": "stage/E07"}, "appearance_action")
            preview = pet.window()["window_preview"]
            assert preview["shown"] == "E07" and not preview["loading"]
            pet.runtime.actions.append("settings")
            opened = pet.window()
            assert opened["appearance_resources"]["settings_windows"] == 1
            for action in ("position_locked", "larger", "reset_layout"):
                changed = pet.window(action, action)
                assert changed["window_preview"] == preview
            record("preview", before=preview, after=changed["window_preview"], windows=changed["appearance_resources"])
            pet.quit()
            shutdown = pet.wait(lambda r: r["kind"] == "workshop_shutdown")
            assert shutdown["timer_count"] == 0
            record("shutdown", resources=shutdown["appearance_resources"], timers=shutdown["timer_count"])

        def peer(name):
            directory = root / name
            directory.mkdir(mode=0o700)
            args = parser().parse_args(["--state", str(directory)])
            args.probe = True
            args.art_pack = opt.art_pack
            return stack.enter_context(session(args, binary, Catalog(directory/"assets"), opt.output/(name+".jsonl")))

        left, right = peer("left"), peer("right")
        assert not left.window()["position_locked"] and not right.window()["position_locked"]
        assert left.window("position_locked", "position_locked")["position_locked"]
        left_file = root/"left/window.plist"
        saved = left_file.read_bytes()
        assert not right.window()["position_locked"]
        right.window("larger", "larger")
        assert left_file.read_bytes() == saved and not plistlib.loads((root/"right/window.plist").read_bytes()).get("position_locked")
        record("independent-windows", left=plistlib.loads(saved), right=plistlib.loads((root/"right/window.plist").read_bytes()))
        # Only the fixture's preference destination is replaced. Use an unwritable directory entry
        # even when the test runner owns the parent and could normally replace a read-only file.
        left_file.rename(left_file.with_suffix(".saved"))
        left_file.mkdir()
        (left_file/"keep").touch()
        failed = left.window("position_locked", "position_locked")
        assert failed["save_failed"] and not failed["position_locked"]
        (left_file/"keep").unlink()
        left_file.rmdir()
        left_file.with_suffix(".saved").rename(left_file)
        ok = left.window("top", "top")
        assert not ok["save_failed"] and not plistlib.loads(left_file.read_bytes())["position_locked"]
        record("save-failure", failed=failed["save_failed"], recovered=plistlib.loads(left_file.read_bytes()))
        left.quit()
        right.quit()
        assert host.poll() is None and not endpoint.requests and protected == domain_state(root/"core")
        record("audit", protected_tables=len(protected), provider=dict(endpoint.requested))


if __name__ == "__main__":
    command = argparse.ArgumentParser(description=__doc__)
    for name in ("output", "seed", "sample", "base-sample", "work-motion", "art-pack", "dsh"):
        command.add_argument("--"+name, type=Path, required=True)
    exercise(command.parse_args())

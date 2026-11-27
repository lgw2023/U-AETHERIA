"""Run the instrumented AppKit workshop against the locally audited Issue #36 pack."""

import argparse
import asyncio
from contextlib import contextmanager
from functools import partial
import json
import os
from pathlib import Path
import plistlib
import platform
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assets import Catalog
from pet_window import Runtime, build, owned_host, parser, renderer
from portraits import PORTRAITS, read_portrait
from workshop import CLIPS, INDEX_HASH, read_workshop
from aetheria_m0.__main__ import request
from m0.tests.integration import eventually
from pet.workshop_trace import verify_eating, verify_interruption


MOTIONS = [name for name, _, _ in CLIPS]
EXPRESSIONS = ("自然微笑", "平静", "惊讶", "害羞", "鼓腮", "闭眼轻笑", "认真", "委屈")


def provenance():
    """Record the source of an acceptance binary independently of the caller's cwd."""
    repo = Path(__file__).resolve().parents[3]
    def command(*args):
        return subprocess.check_output(args, cwd=repo, text=True).strip()
    return {"commit": command("git", "rev-parse", "HEAD"),
            "tracked_changes": bool(command("git", "status", "--porcelain", "--untracked-files=no")),
            "build": "PET_INSTRUMENTATION", "macos": platform.mac_ver()[0], "arch": platform.machine(),
            "xcode": command("xcodebuild", "-version"), "python": platform.python_version(),
            "inventory_sha256": INDEX_HASH}


class Probe:
    def __init__(self, runtime, process):
        self.runtime = runtime
        self.process = process

    def wait(self, predicate, after=0, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for row in self.runtime.recent(after):
                if predicate(row):
                    return row
            if self.process.poll() is not None:
                raise RuntimeError(f"Renderer stopped with exit {self.process.returncode}")
            time.sleep(0.04)
        raise TimeoutError(self.runtime.recent(after)[-5:])

    def send(self, action, predicate):
        after = self.runtime.sequence
        self.runtime.actions.append(action)
        return self.wait(predicate, after)

    def window(self, action="inspect", event="inspect"):
        return self.send(action, lambda r: r.get("event") == event)

    def select(self, name, playing):
        row = self.window(f"workshop/{name}", "workshop_selected")
        assert row["workshop"] == {"selection": name, "frame": 0, "playing": playing}, row

    def menu(self):
        return self.send("inspect_workshop_menu", lambda r: r["kind"] == "workshop_menu")["items"]

    def trace(self):
        return self.send("inspect_workshop_trace", lambda r: r["kind"] == "workshop_trace")["snapshot"]

    def denied(self, name):
        after = self.runtime.sequence
        self.runtime.actions.extend((f"workshop/{name}", "inspect"))
        row = self.wait(lambda r: r.get("event") == "inspect", after)
        assert all(r.get("event") != "workshop_selected" for r in self.runtime.recent(after)), row
        return row

    def quit(self):
        self.send("quit", lambda r: r["kind"] == "quit_requested")
        assert self.process.wait(timeout=8) == 0


@contextmanager
def session(args, binary, catalog, output):
    with output.open("w") as stream:
        runtime = Runtime(args, stream)
        with renderer(args, runtime, binary, catalog) as process:
            probe = Probe(runtime, process)
            probe.wait(lambda r: r["kind"] == "pet_ready", timeout=40)
            yield probe


def domain_state(core):
    """Snapshot complete rows from the five protected domains without writing Core."""
    # The Host can answer status before Core has opened and migrated its database.
    asyncio.run(eventually(lambda: request(core, "owner"), lambda owner: bool(owner.get("owner_id")),
                           "Core store did not become ready for the protected-domain snapshot"))
    with sqlite3.connect(f"{(core / 'core.sqlite').as_uri()}?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
                  if name.startswith(("memory_", "persona", "evolution_", "relationship", "emotion", "social_", "perception_", "consent"))}
        return {name: sorted(db.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr)
                for name in sorted(tables)}


def eating_timing(probe, expected_keys):
    """Measure native image assignments; control polling is not a frame clock."""
    probe.select("待机", False)
    probe.trace()
    probe.select("休闲", True)
    # Timers record to memory while the renderer is left undisturbed.
    time.sleep(4.7)
    snapshot = probe.trace()
    result = verify_eating(snapshot, expected_keys=expected_keys)
    return {**result, "cached_images": snapshot["cached_images"],
            "expression_images": snapshot["expression_images"]}


def interruption(probe):
    probe.select("待机", False)
    probe.trace()
    probe.select("休闲", True)
    probe.select("惊讶", False)
    # Observe beyond the cancelled clip's original deadline, not just its replacement receipt.
    time.sleep(4.6)
    return verify_interruption(probe.trace())

def lifecycle(probe):
    probe.select("休闲", True)
    hidden = probe.window("hide", "hide")
    assert not hidden["visible"] and hidden["workshop"]["selection"] == "待机", hidden
    assert probe.menu()["角色动作"]["休闲"] is False
    probe.denied("休闲")
    assert probe.window("restore", "restored")["visible"]
    probe.select("休闲", True)
    sleep = probe.window("notify_sleep", "system_sleep")
    assert sleep["workshop"]["selection"] == "待机", sleep
    assert probe.menu()["角色动作"]["休闲"] is False
    probe.denied("休闲")
    probe.window("notify_wake", "system_wake")
    probe.select("休闲", True)
    reduced = probe.window("reduce", "reduce")
    assert reduced["workshop"]["selection"] == "待机", reduced
    assert probe.menu()["角色动作"] == {name: name in ("待机", "等待确认") for name in ("待机", *MOTIONS)}
    probe.denied("休闲")
    probe.select("闭眼轻笑", False)
    probe.select("等待确认", False)
    assert probe.window()["workshop"]["selection"] == "等待确认"
    probe.window("reduce", "reduce")
    probe.select("休闲", True)
    paused = probe.window("still", "still")
    assert paused["workshop"] == {"selection": "待机", "frame": 0, "playing": False}, paused
    probe.denied("休闲")
    probe.window("still", "still")
    assert probe.window()["workshop"] == {"selection": "待机", "frame": 0, "playing": False}
    probe.select("向下行走", True)
    time.sleep(0.85)
    assert probe.window()["workshop"]["selection"] == "待机"
    assert probe.window("pass", "pass")["click_through"]
    assert not probe.window("restore", "restored")["click_through"]


def exercise(pack, output, models, cycles, summary):
    with TemporaryDirectory(prefix="aeth-workshop-") as temp:
        root = Path(temp)
        args = parser().parse_args(["--state", str(root), "--start-host", "mock",
                                    "--core-state", str(root / "core")])
        # Keep the isolated test panel visible while unrelated apps stay open.
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True}))
        args.probe = True
        binary = build(args, root / "build")
        catalog = Catalog(root / "assets")
        with owned_host(args):
            before = domain_state(args.core_state)
            assert before, "Core domain tables are required"
            with patch("run.read_portrait", partial(read_portrait, root=pack)), patch(
                "run.read_workshop", partial(read_workshop, root=pack)
            ):
                for model in models:
                    args.appearance = model
                    with session(args, binary, catalog, output / f"{model}.jsonl") as probe:
                        row = probe.window()
                        assert row["native_portrait"] and row["visible"], row
                        assert row["width"] == 186 and row["height"] == 248, row
                        menu = probe.menu()
                        assert menu["角色表情"] == dict.fromkeys(("待机", *EXPRESSIONS), True), menu
                        for expression in EXPRESSIONS:
                            probe.select(expression, False)
                        if model in ("GLM", "Qwen"):
                            assert "角色动作" not in menu, menu
                            probe.denied("休闲")
                        else:
                            assert menu["角色动作"] == dict.fromkeys(("待机", *MOTIONS), True), menu
                            for motion in MOTIONS:
                                probe.select(motion, motion != "等待确认")
                        if model == "DeepSeek":
                            options, _ = read_workshop(model, root=pack)
                            expected_keys = next(c["frames"] for c in options["clips"] if c["name"] == "休闲")
                            warmed_cache = None
                            for cycle in range(cycles):
                                eating = eating_timing(probe, expected_keys)
                                interrupted = interruption(probe)
                                cache = (eating["cached_images"], eating["expression_images"])
                                if warmed_cache is None:
                                    warmed_cache = cache
                                assert cache == warmed_cache, (warmed_cache, cache)
                                summary["deepseek_cycles"].append({"cycle": cycle + 1, "eating": eating,
                                                                   "interruption": interrupted})
                            lifecycle(probe)
                        probe.select("待机", False)
                        probe.quit()
                    print(f"{model}: portrait, workshop menus, selections and quit passed", flush=True)
                    summary["models"].append(model)
                args.appearance = "DeepSeek"
                with session(args, binary, catalog, output / "relaunch.jsonl") as probe:
                    row = probe.window()
                    assert row["native_portrait"] and not row["click_through"], row
                    assert row["workshop"]["selection"] == "待机", row
                    probe.quit()
            with patch("run.read_portrait", partial(read_portrait, root=root / "missing")):
                with session(args, binary, catalog, output / "no-assets.jsonl") as probe:
                    row = probe.window()
                    assert not row["native_portrait"] and row["visible"] and row["asset"] == "missing", row
                    assert not probe.menu()
                    probe.quit()
            assert before == domain_state(args.core_state), "Protected Core rows changed"
            summary["unchanged_core_tables"] = len(before)
            summary["relaunch_and_missing_assets"] = "passed"
            print(f"Relaunch, missing-pack fallback and {len(before)} unchanged Core tables passed", flush=True)


def run(pack, output, models=None, cycles=1):
    if sys.platform != "darwin":
        raise RuntimeError("The native acceptance runner requires macOS")
    if cycles < 1:
        raise ValueError("cycles must be positive")
    os.umask(0o077)
    output.mkdir(mode=0o700, exist_ok=False)
    selected = list(dict.fromkeys(models or PORTRAITS))
    summary = {**provenance(), "schema_version": 1, "status": "running", "evidence_scope": "native-image-assignment",
               "visual_review": "not_performed", "platform": platform.platform(),
               "python": platform.python_version(), "requested_models": selected, "requested_cycles": cycles,
               "models": [], "deepseek_cycles": []}
    try:
        exercise(pack, output, selected, cycles, summary)
        summary["status"] = "passed"
    except BaseException as error:
        summary.update(status="failed", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pack", required=True, type=Path, help="Local directory from the verified Draft ZIP")
    cli.add_argument("--output", required=True, type=Path, help="New private evidence directory")
    cli.add_argument("--model", action="append", choices=tuple(PORTRAITS), help="Limit model checks; repeat to select more")
    cli.add_argument("--cycles", type=int, default=1, help="DeepSeek complete-playback and interruption repetitions")
    options = cli.parse_args()
    if options.cycles < 1:
        cli.error("--cycles must be positive")
    run(options.pack, options.output, options.model, options.cycles)

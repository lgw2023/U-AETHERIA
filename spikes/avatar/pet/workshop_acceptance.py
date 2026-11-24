"""Run the instrumented AppKit workshop against the locally audited Issue #36 pack."""

import argparse
from contextlib import contextmanager
from functools import partial
import json
import os
from pathlib import Path
import plistlib
import sqlite3
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from assets import Catalog
from pet_window import Runtime, build, owned_host, parser, renderer
from portraits import PORTRAITS, read_portrait
from workshop import CLIPS, read_workshop


MOTIONS = [name for name, _, _ in CLIPS]
EXPRESSIONS = ("自然微笑", "平静", "惊讶", "害羞", "鼓腮", "闭眼轻笑", "认真", "委屈")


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
            probe.wait(lambda r: r["kind"] == "pet_ready")
            yield probe


def domain_state(core):
    """Snapshot complete rows from the five protected domains without writing Core."""
    with sqlite3.connect(f"{(core / 'core.sqlite').as_uri()}?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
                  if name.startswith(("memory_", "persona", "evolution_", "relationship", "emotion", "social_", "perception_", "consent"))}
        return {name: sorted(db.execute(f'SELECT * FROM "{name}"').fetchall(), key=repr)
                for name in sorted(tables)}


def eating_timing(probe):
    """Measure the four native eating-frame boundaries against the audited GIF."""
    started = time.monotonic()
    probe.select("休闲", True)

    def wait_for_state(selection, frame, playing, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = probe.window()
            state = row["workshop"]
            if (state["selection"], state["frame"], state["playing"]) == (selection, frame, playing):
                return time.monotonic() - started
            time.sleep(0.025)
        raise AssertionError(f"Expected workshop state {(selection, frame, playing)}, got {probe.window()['workshop']}")

    # Frame boundaries are 370 ms, 730 ms and 1090 ms from clip start.
    for frame, expected in ((1, 0.370), (2, 0.730), (3, 1.090)):
        elapsed = wait_for_state("休闲", frame, True, 1.5)
        assert abs(elapsed - expected) <= 0.220, (frame, expected, elapsed)

    # The final eating pose is intentionally held for 3420 ms.
    time.sleep(2.0)
    held = probe.window()["workshop"]
    assert held == {"selection": "休闲", "frame": 3, "playing": True}, held

    elapsed = wait_for_state("待机", 0, False, 2.2)
    assert abs(elapsed - 4.510) <= 0.350, (4.510, elapsed)

def lifecycle(probe):
    probe.select("休闲", True)
    probe.select("惊讶", False)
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
    probe.select("向下行走", True)
    time.sleep(0.85)
    assert probe.window()["workshop"]["selection"] == "待机"
    assert probe.window("pass", "pass")["click_through"]
    assert not probe.window("restore", "restored")["click_through"]


def run(pack, output):
    os.umask(0o077)
    output.mkdir(mode=0o700, exist_ok=False)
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
                for model in PORTRAITS:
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
                            eating_timing(probe)
                            lifecycle(probe)
                        probe.select("待机", False)
                        probe.quit()
                    print(f"{model}: portrait, workshop menus, selections and quit passed", flush=True)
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
            print(f"Relaunch, missing-pack fallback and {len(before)} unchanged Core tables passed", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pack", required=True, type=Path, help="Local directory from the verified Draft ZIP")
    cli.add_argument("--output", required=True, type=Path, help="New private evidence directory")
    options = cli.parse_args()
    run(options.pack, options.output)

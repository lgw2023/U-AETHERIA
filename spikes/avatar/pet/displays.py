"""Real AppKit/WindowServer fixture. Pointer probes run only on the isolated virtual display."""

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile

from acceptance import Session, by_window
from pet_window import HERE, Catalog, Runtime, build, parser, renderer
from m0.tests.integration import host
from m0.tests.identity_integration import create, send, state
from m0.tests.provider import provider


class Display:
    def __init__(self, proc):
        self.proc = proc

    async def command(self, line):
        self.proc.stdin.write((line + "\n").encode())
        await self.proc.stdin.drain()

    async def read(self, kind, timeout=8):
        async with asyncio.timeout(timeout):
            while True:
                line = await self.proc.stdout.readline()
                if not line:
                    raise RuntimeError("display fixture exited")
                row = json.loads(line)
                if row["kind"] == "input_obstructed":
                    raise RuntimeError(f"input obstructed on fixture: {row}")
                if row["kind"] == kind:
                    return row

    async def status(self, condition):
        async with asyncio.timeout(12):
            while True:
                await self.command("status")
                row = await self.read("screen")
                if condition(row):
                    return row
                await asyncio.sleep(0.1)


@asynccontextmanager
async def fixture(root):
    exe = root / "display"
    subprocess.run(
        [
            "xcrun",
            "clang++",
            "-fobjc-arc",
            "-std=c++17",
            HERE / "tests/DisplayFixture.mm",
            "-framework",
            "AppKit",
            "-framework",
            "CoreGraphics",
            "-o",
            exe,
        ],
        check=True,
    )
    proc = await asyncio.create_subprocess_exec(
        exe, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
    )
    obj = Display(proc)
    try:
        yield obj
    finally:
        if proc.returncode is None:
            await obj.command("quit")
            await asyncio.wait_for(proc.wait(), 10)


async def run(args):
    args.probe = True
    with (
        tempfile.TemporaryDirectory(prefix="pet-screens-", dir="/tmp") as temp,
        provider() as endpoint,
    ):
        root = Path(temp)
        args.core_state = root / "core"
        args.state = root
        (root / "window.plist").write_bytes(
            plistlib.dumps({"top": True, "placement": "invalid-old-preference"})
        )
        binary = build(args, root / "app")
        async with host(args.core_state, endpoint, args), fixture(root) as display:
            _, scope = await create(args.core_state, "屏幕合成角色")
            args.character = scope["character_id"]
            args.conversation = scope["conversation_id"]
            args.operation = "displays"
            await send(args.core_state, scope, args.operation, "合成窗口")
            await state(args.core_state, scope, args.operation, "completed")
            with args.output.open("x") as stream:
                rt = Runtime(args, stream)
                with renderer(args, rt, binary, Catalog(root / "assets")) as proc:
                    t = Session(rt, proc)
                    await t.see(lambda r: r.get("stage") == "core_receipt")
                    base = await t.action("inspect", by_window("inspect"))
                    assert (
                        base["transparent"]
                        and base["inside_work_area"]
                        and base["width"] == 186
                        and base["height"] == 248
                    )
                    if args.single_retina:
                        assert base["screens"] == 1 and base["scale"] == 1
                        await display.command("single2x")
                        if not (await display.read("single_mode"))["ok"]:
                            raise RuntimeError("single 2x mode unavailable")
                        try:
                            await display.status(
                                lambda r: r["count"] == 1 and r["scale"] == 2
                            )
                            retina = await t.action("inspect", by_window("inspect"))
                            assert (
                                retina["scale"] == 2
                                and retina["screens"] == 1
                                and retina["inside_work_area"]
                            )
                        finally:
                            await display.command("physical_restore")
                        await display.status(
                            lambda r: r["count"] == 1 and r["scale"] == 1
                        )
                    for i in range(args.repeat):
                        marker = rt.sequence
                        await display.command("attach")
                        assert (await display.read("mode_requested"))["ok"]
                        await display.status(
                            lambda r: r["scale"] == 2 and r["count"] >= 2
                        )
                        if i:
                            reconnected = await t.action(
                                "inspect", by_window("inspect")
                            )
                            assert (
                                reconnected["scale"] == 2
                                and reconnected["inside_work_area"]
                            )
                            await t.action("move", by_window("move"))
                        w = await t.action("move", by_window("move"))
                        if w["scale"] != 2:
                            w = await t.action("inspect", by_window("inspect"))
                        assert w["scale"] == 2 and w["inside_work_area"]
                        await t.see(
                            lambda r: (
                                r.get("stage") == "nontransparent_frame"
                                and r["width"] == 768
                            ),
                            marker,
                        )
                        await t.see(lambda r: r.get("stage") == "core_receipt", marker)
                        await display.command("resize")
                        await display.status(lambda r: r["width"] == 1280)
                        assert (await t.action("inspect", by_window("inspect")))[
                            "inside_work_area"
                        ]
                        seq = rt.sequence
                        await display.command("rearrange")
                        assert (await display.read("arranged"))["ok"]
                        await t.see(by_window("screens_changed"), seq)
                        rearranged = await t.action("inspect", by_window("inspect"))
                        assert (
                            rearranged["scale"] == 2 and rearranged["inside_work_area"]
                        )
                        if i == 0:
                            await display.command("receiver")
                            await display.status(lambda r: r["receiver_visible"])
                            await t.action("restore", by_window("restored"))
                            w = await t.action("inspect", by_window("inspect"))
                            x, y = w["x"] + w["width"] / 2, w["y"] + w["width"] * 0.7
                            point = f"{x} {y} {w['window_number']}"
                            seq = rt.sequence
                            await display.command("drag " + point)
                            await display.read("input_sent")
                            await t.see(
                                lambda r: r.get("stage") == "drag_finished", seq
                            )
                            assert not any(
                                r.get("stage") == "click_finished"
                                or str(r.get("command_id", "")).startswith("user-")
                                for r in rt.recent(seq)
                            )
                            seq = rt.sequence
                            await display.command("click " + point)
                            await display.read("input_sent")
                            await t.see(
                                lambda r: r.get("stage") == "click_finished", seq
                            )
                            await t.action("pass", by_window("pass"))
                            await display.command("click " + point)
                            await display.read("underlying_click")
                            await t.action("restore", by_window("restored"))
                            seq = rt.sequence
                            await display.command("fullscreen")
                            await display.status(lambda r: r["fullscreen"])
                            await t.see(by_window("space_changed"), seq)
                            full = await t.action("inspect", by_window("inspect"))
                            assert (
                                full["on_space"]
                                and not full["occluded"]
                                and full["floating"]
                            )
                            await display.command("fullscreen")
                            await display.status(lambda r: not r["fullscreen"])
                        await display.command("detach")
                        await display.status(lambda r: r["count"] == base["screens"])
                        w = await t.action("inspect", by_window("inspect"))
                        assert w["scale"] == 1 and w["inside_work_area"]
                        # Successful hotplug restores the saved display without a default-position write.
                        rt.record(
                            {
                                "kind": "mixed_complete",
                                "iteration": i,
                                "generation": w["generation"],
                            }
                        )

                    await t.action("quit", lambda r: r["kind"] == "quit_requested")
                    await asyncio.to_thread(proc.wait, 8)
                    rt.record({"kind": "display_suite_complete", "cycles": args.repeat})


if __name__ == "__main__":
    p = parser()
    p.add_argument(
        "--single-retina",
        action="store_true",
        help="temporarily select a physical single-display HiDPI mode, then restore it",
    )
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--output", required=True, type=Path)
    asyncio.run(run(p.parse_args()))

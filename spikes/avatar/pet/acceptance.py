"""Exercise the resident application against a real Host, DSH and WindowServer."""

import asyncio
import os
from pathlib import Path
import signal
import tempfile

from residency import until
from pet_window import Catalog, Runtime, build, parser, renderer
from run import prepare
from m0.tests.identity_integration import create, send, state
from m0.tests.integration import host, ready
from m0.tests.provider import provider


class Session:
    def __init__(self, rt, proc):
        self.rt, self.proc = rt, proc

    async def see(self, predicate, after=0, timeout=20):
        return await until(
            self.rt, self.proc, lambda r: r["seq"] > after and predicate(r), timeout
        )

    async def action(self, name, predicate):
        seq = self.rt.sequence
        self.rt.actions.append(name)
        return await self.see(predicate, seq)

    async def frame(self, action):
        return await self.action(action, lambda r: r.get("stage") == "core_receipt")


def by_window(name):
    return lambda r: r.get("kind") == "window" and r.get("event") == name


async def scenarios(args, root, rt, binary, catalog):
    pids = await asyncio.to_thread(rt.health)
    results = []
    for index in range(args.repeat):
        cold = Catalog(root / f"cold-{index}")
        rt.record({"kind": "attempt", "scenario": "cold", "iteration": index})
        with renderer(args, rt, binary, cold) as proc:
            trial = Session(rt, proc)
            first = await trial.see(
                lambda r: r["pid"] == proc.pid and r.get("stage") == "core_receipt"
            )
            results.append(
                {"scenario": "cold", "iteration": index, "end": first["seq"]}
            )
            proc.kill()
            proc.wait()
    prepare(args, catalog)
    for index in range(args.repeat):
        rt.record({"kind": "attempt", "scenario": "cache_start", "iteration": index})
        with renderer(args, rt, binary, catalog) as proc:
            trial = Session(rt, proc)
            first = await trial.see(
                lambda r: r["pid"] == proc.pid and r.get("stage") == "core_receipt"
            )
            results.append(
                {"scenario": "cache_start", "iteration": index, "end": first["seq"]}
            )
            for action in ("hide", "minimize"):
                await trial.action(
                    action,
                    lambda r: r["kind"] == "suspended" and r["active_canvases"] == 0,
                )
                rt.record(
                    {
                        "kind": "attempt",
                        "scenario": action + "_restore",
                        "iteration": index,
                    }
                )
                after = await trial.frame("restore")
                assert after["generation"] > first["generation"]
                results.append(
                    {
                        "scenario": action + "_restore",
                        "iteration": index,
                        "end": after["seq"],
                    }
                )
            rt.record(
                {"kind": "attempt", "scenario": "outfit_burst", "iteration": index}
            )
            after = await trial.frame("burst")
            successful = [
                r
                for r in rt.recent(first["seq"])
                if r["kind"] == "binding" and r["status"] == "completed"
            ]
            assert (
                successful[-1]["outfit"]
                == args.model[-1].name.removesuffix(".model3.json").lower()
            )
            assert any(
                r.get("status") == "stale_generation" for r in rt.recent(first["seq"])
            )
            results.append(
                {"scenario": "outfit_burst", "iteration": index, "end": after["seq"]}
            )
            pids = await asyncio.to_thread(rt.health)
            proc.kill()
            proc.wait()
        after = await asyncio.to_thread(rt.health)
        assert all(
            after[key] == pids[key] for key in ("host_pid", "core_pid", "dsh_pid")
        )
        rt.record({"kind": "attempt", "scenario": "crash_recovery", "iteration": index})
        with renderer(args, rt, binary, catalog) as proc:
            trial = Session(rt, proc)
            restored = await trial.see(
                lambda r: r["pid"] == proc.pid and r.get("stage") == "core_receipt"
            )
            assert restored["generation"] > first["generation"]
            assert catalog.active(args.character)[0] == successful[-1]["outfit"]
            results.append(
                {
                    "scenario": "crash_recovery",
                    "iteration": index,
                    "end": restored["seq"],
                }
            )
            await trial.action(
                "close",
                lambda r: r["kind"] == "suspended" and r["active_canvases"] == 0,
            )
            op = "window-closed-" + str(index)
            scope = {
                "character_id": args.character,
                "conversation_id": args.conversation,
            }
            await send(args.core_state, scope, op, "合成窗口已关闭")
            await state(args.core_state, scope, op, "completed")
            await trial.frame("restore")
            if index == 0:
                before = await asyncio.to_thread(rt.health)
                g = rt.sequence
                os.kill(before["core_pid"], signal.SIGKILL)
                new = await ready(
                    args.core_state, lambda info: info["core_pid"] != before["core_pid"]
                )
                await trial.see(lambda r: r.get("stage") == "core_receipt", g)
                assert (
                    new["host_pid"] == before["host_pid"]
                    and new["core_pid"] != before["core_pid"]
                )
                pids = await asyncio.to_thread(rt.health)
                results.append(
                    {
                        "scenario": "core_restart",
                        "renderer_pid": proc.pid,
                        "old_core": before["core_pid"],
                        "new_core": new["core_pid"],
                        "host_pid": new["host_pid"],
                        "new_dsh": pids["dsh_pid"],
                    }
                )
                p = await trial.action("pass", by_window("pass"))
                assert p["click_through"]
                p = await trial.action("restore", by_window("restored"))
                assert not p["click_through"]
                top = await trial.action("top", by_window("top"))
                other = await trial.action("top", by_window("top"))
                assert top["floating"] != other["floating"]
                fail = await trial.action(
                    "stall", lambda r: r.get("stage") == "frame_deadline"
                )
                fallback = await trial.action("inspect", by_window("inspect"))
                assert (
                    fallback["native_portrait"]
                    and fallback["web_hidden"]
                    and fallback["avatar"] == "static"
                )
                await trial.frame("restore")
                results.append({"scenario": "deadline", "end": fail["seq"]})
                # Detach the actual WKWebView without hiding the NSPanel. Real WebKit will either
                # withhold its frame callback or ask native to confirm a surface with no window.
                seq = rt.sequence
                detached = await trial.action(
                    "detach_web",
                    lambda r: (
                        r.get("stage") == "frame_deadline"
                        or r["kind"] == "binding"
                        and r["status"] in ("stale_generation", "failed")
                    ),
                )
                assert not any(
                    r.get("stage") in ("visible_frame", "core_receipt")
                    for r in rt.recent(seq)
                )
                results.append(
                    {
                        "scenario": "wk_detached",
                        "outcome": detached.get("stage", detached.get("status")),
                        "end": detached["seq"],
                    }
                )
                await trial.frame("reattach_web")
            await trial.action("quit", lambda r: r["kind"] == "quit_requested")
            await asyncio.to_thread(proc.wait, 8)
    return results


async def main(args):
    args.probe = True
    with (
        tempfile.TemporaryDirectory(prefix="pet-e2e-", dir="/tmp") as tmp,
        provider() as endpoint,
    ):
        root = Path(tmp)
        args.state = root
        args.core_state = root / "core"
        binary = build(args, root / "app")
        async with host(args.core_state, endpoint, args) as (_, pids):
            _, scope = await create(args.core_state, "窗口合成角色")
            args.character = scope["character_id"]
            args.conversation = scope["conversation_id"]
            args.operation = "window-start"
            await send(args.core_state, scope, args.operation, "合成首帧")
            await state(args.core_state, scope, args.operation, "completed")
            with args.output.open("x") as trace:
                rt = Runtime(args, trace)
                rt.record(
                    {
                        "kind": "stage",
                        "stage": "host_ready",
                        **await asyncio.to_thread(rt.health),
                    }
                )
                result = await scenarios(
                    args, root, rt, binary, Catalog(root / "assets")
                )
                rt.record({"kind": "scenarios_complete", "results": result})


if __name__ == "__main__":
    p = parser()
    p.add_argument("--repeat", type=int, default=5)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    if (
        not args.dsh
        or not args.node
        or not args.model
        or args.backend != "web"
        or args.repeat < 1
    ):
        p.error("requires macOS Web, --node, --dsh and a model")
    asyncio.run(main(args))

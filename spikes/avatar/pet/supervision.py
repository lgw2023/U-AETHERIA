"""Exercise the shipping launcher, AX menu and its supervised renderer process."""

import asyncio
import json
import os
import plistlib
import shutil
from pathlib import Path
import signal
import tempfile
import subprocess
import sys

from acceptance import by_window
from pet_window import HERE
from pet_window import parser
from aetheria_m0.__main__ import request
from m0.tests.integration import host, ready, gone
from m0.tests.identity_integration import create, send, state, seeing_delta
from m0.tests.provider import provider


def trace(path):
    result = []
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                result.append(json.loads(line))
            except ValueError:
                pass  # writer may be flushing the most recent line
    return result


async def event(path, predicate, after=0, timeout=25):
    async with asyncio.timeout(timeout):
        while True:
            for r in trace(path)[after:]:
                if predicate(r):
                    return r
            await asyncio.sleep(0.08)


async def controlled(exe, pid, name):
    p = await asyncio.create_subprocess_exec(exe, str(pid), name)
    code = await p.wait()
    if code:
        raise RuntimeError(f"accessibility action failed ({code}): {name}")


async def run(args):
    with (
        tempfile.TemporaryDirectory(prefix="pet-launch-", dir="/tmp") as temp,
        provider() as endpoint,
    ):
        root = Path(temp)
        core = root / "core"
        prefs = root / "pet"
        control = root / "control"
        subprocess.run(
            [
                "xcrun",
                "clang++",
                "-std=c++17",
                "-fobjc-arc",
                HERE / "tests/WindowControl.mm",
                "-framework",
                "AppKit",
                "-framework",
                "ApplicationServices",
                "-o",
                control,
            ],
            check=True,
        )
        chat = root / "ChatFixture.app"
        exe = chat / "Contents/MacOS/ChatFixture"
        exe.parent.mkdir(parents=True)
        shutil.copy2(control, exe)
        (chat / "Contents/Info.plist").write_bytes(
            plistlib.dumps(
                {
                    "CFBundleIdentifier": "org.uaetheria.test.chathandoff",
                    "CFBundleExecutable": "ChatFixture",
                    "CFBundleName": "ChatFixture",
                    "CFBundlePackageType": "APPL",
                    "CFBundleVersion": "1",
                    "LSUIElement": True,
                }
            )
        )
        subprocess.run(["codesign", "--force", "--sign", "-", chat], check=True)
        async with host(core, endpoint, args) as (_, initial):
            _, scope = await create(core, "角色窗口合成验收")
            op = "attached"
            gate = endpoint.hold("hold-pet-window")
            await send(core, scope, op, "hold-pet-window")
            await seeing_delta(core, scope, op)
            current = await request(core, "status")
            out = root / "attached.jsonl"
            command = [
                sys.executable,
                "-B",
                HERE / "pet_window.py",
                "--state",
                prefs,
                "--core-state",
                core,
                "--character",
                scope["character_id"],
                "--conversation",
                scope["conversation_id"],
                "--operation",
                op,
                "--libs",
                args.libs,
                "--trace",
                out,
                "--sample-interval",
                "1",
            ]
            command.extend(["--chat-app", chat])
            for m in args.model:
                command.extend(["--model", m])
            proc = await asyncio.create_subprocess_exec(*command)
            pid = None
            try:
                first = await event(
                    out,
                    lambda r: (
                        r.get("stage") == "core_receipt"
                        and r.get("state") == "speaking"
                    ),
                )
                pid = first["pid"]
                await controlled(control, pid, "点击穿透")
                clicked = await event(
                    out, lambda r: r.get("event") == "pass" and r["click_through"]
                )
                await controlled(control, pid, "显示并恢复交互")
                await event(
                    out,
                    lambda r: r.get("event") == "restored" and not r["click_through"],
                    clicked["seq"],
                )
                seq = len(trace(out))
                await controlled(control, pid, "点击穿透")
                await event(
                    out, lambda r: r.get("event") == "pass" and r["click_through"], seq
                )
                await controlled(
                    control,
                    pid,
                    "shortcut" if clicked["hotkey_registered"] else "app-shortcut",
                )
                await event(
                    out,
                    lambda r: r.get("event") == "restored" and not r["click_through"],
                    seq,
                )
                await controlled(control, pid, "放大")
                enlarged = await event(out, by_window("larger"))
                assert (
                    enlarged["width"] > clicked["width"]
                    and enlarged["inside_work_area"]
                )
                await controlled(control, pid, "缩小")
                smaller = await event(out, by_window("smaller"))
                assert smaller["width"] < enlarged["width"]
                await controlled(control, pid, "暂停动作")
                await event(out, by_window("still"))
                await controlled(control, pid, "隐藏角色")
                await event(
                    out,
                    lambda r: r["kind"] == "suspended" and r["active_canvases"] == 0,
                )
                os.kill(pid, signal.SIGKILL)
                await gone(pid)
                survived = await request(core, "status")
                assert all(
                    current[k] == survived[k]
                    for k in ("host_pid", "core_pid", "dsh_pid")
                )
                gate.set()
                await state(core, scope, op, "completed")
                await send(core, scope, "next-text", "窗口退出期间文字可用")
                await state(core, scope, "next-text", "completed")
                frozen = await event(
                    out,
                    lambda r: (
                        r["kind"] == "sampling"
                        and r["pid"] != pid
                        and r.get("stopped")
                        and r.get("resource_count") == 1
                        and r.get("ticks_delta") == 0
                    ),
                )
                assert not any(
                    r.get("stage") == "core_receipt" and r["pid"] == frozen["pid"]
                    for r in trace(out)
                )
                await controlled(control, frozen["pid"], "恢复动作")
                new = await event(
                    out,
                    lambda r: (
                        r.get("stage") == "core_receipt"
                        and r.get("state") == "idle"
                        and r["pid"] != pid
                    ),
                )
                pids = await request(core, "status")
                assert all(current[k] == pids[k] for k in ("host_pid", "core_pid"))
                await controlled(control, new["pid"], "置顶")
                restored_geometry = await event(
                    out,
                    lambda r: (
                        r["kind"] == "window"
                        and r.get("event") == "top"
                        and r["pid"] == new["pid"]
                    ),
                )
                assert all(
                    abs(restored_geometry[k] - smaller[k]) <= 1
                    for k in ("x", "y", "width")
                )
                await controlled(control, new["pid"], "打开外部聊天应用")
                await event(out, lambda r: r["kind"] == "chat_handoff" and r["opened"])
                async with asyncio.timeout(5):
                    while not (root / "chat-opened").exists():
                        await asyncio.sleep(0.05)
                await controlled(control, new["pid"], "状态与设置…")
                await controlled(control, new["pid"], "退出应用")
                assert await asyncio.wait_for(proc.wait(), 15) == 0
                await send(core, scope, "after-quit", "桌宠退出后")
                await state(core, scope, "after-quit", "completed")
                result = {
                    "attached": {
                        "renderer_before": pid,
                        "renderer_after": new["pid"],
                        "host_pid": pids["host_pid"],
                        "core_pid": pids["core_pid"],
                        "dsh_during_sigkill": survived["dsh_pid"],
                        "dsh_after_next_dispatch": pids["dsh_pid"],
                        "before_generation": first["generation"],
                        "after_generation": new["generation"],
                        "sigkill_returncode": next(
                            r["returncode"]
                            for r in trace(out)
                            if r["kind"] == "process_ended" and r["pid"] == pid
                        ),
                        "menu_recovered_click_through": True,
                        "keyboard_recovered_interaction": True,
                        "stopped_across_crash": True,
                        "menu_opened_settings": True,
                        "geometry_after_restart": True,
                        "external_chat_handoff": True,
                        "real_turns_completed": 3,
                        "quit_preserved_external_host": True,
                    }
                }
            finally:
                gate.set()
                if proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
        # With an owned Host, the same Quit action follows Host's normal Core/DSH teardown.
        own = root / "owned"
        owned_trace = root / "owned.jsonl"
        p = await asyncio.create_subprocess_exec(
            sys.executable,
            "-B",
            HERE / "pet_window.py",
            "--state",
            prefs,
            "--core-state",
            own,
            "--start-host",
            "dsh",
            "--dsh",
            args.dsh,
            "--node",
            args.node,
            "--provider-port",
            str(endpoint.server_port),
            "--trace",
            owned_trace,
        )
        try:
            linked = await ready(own)
            row = await event(owned_trace, lambda r: r["kind"] == "pet_ready")
            await controlled(control, row["pid"], "退出应用")
            assert await asyncio.wait_for(p.wait(), 20) == 0
            for k in ("host_pid", "core_pid", "dsh_pid"):
                await gone(linked[k])
            result["owned"] = {
                "pids": {k: linked[k] for k in ("host_pid", "core_pid", "dsh_pid")},
                "renderer_pid": row["pid"],
                "graceful_quit": True,
                "resource_missing_static": not row["has_model"],
            }
        finally:
            if p.returncode is None:
                p.terminate()
                await p.wait()
        args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    p = parser()
    p.add_argument("--output", required=True, type=Path)
    asyncio.run(run(p.parse_args()))

"""Run the real macOS renderer, Host, Core and pinned DSH with a held synthetic reply."""

import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from aetheria_m0.__main__ import request
from m0.tests.identity_integration import create, send, seeing_delta, state
from m0.tests.integration import check, host
from m0.tests.provider import provider

SPIKE = Path(__file__).resolve().parents[2] / "spikes/avatar"
sys.path.insert(0, str(SPIKE))
from assets import Catalog
from run import bridge


async def run(args):
    with tempfile.TemporaryDirectory(prefix="aeth-avatar-core-", dir="/tmp") as temp, provider() as endpoint:
        root = Path(temp)
        subprocess.run([SPIKE / "apple/build.sh", "macos", root / "app"], check=True)
        binary = root / "app/AvatarSpike.app/Contents/MacOS/AvatarSpike"
        core = root / "core"
        async with host(core, endpoint, args, cognitive=True) as (_, before):
            _, scope = await create(core, "合成视觉角色")
            gate = endpoint.hold("hold-avatar")
            await send(core, scope, "avatar-turn", "hold-avatar")
            await seeing_delta(core, scope, "avatar-turn")
            config = SimpleNamespace(
                platform="macos",
                backend="web",
                interactive=True,
                frames=30,
                display_probe=False,
                character=scope["character_id"],
                conversation=scope["conversation_id"],
                operation="avatar-turn",
                core_state=core,
                libs=args.libs,
                model=[args.model],
            )
            catalog = Catalog(root / "assets")
            for required in ("speaking", "idle"):
                with bridge(config, catalog) as (url, _, rows, _):
                    proc = await asyncio.create_subprocess_exec(binary, "-spikeURL", url)
                    try:
                        async with asyncio.timeout(40):
                            while not any(
                                r.get("state") == required and r["kind"] == "core_intent" for r in rows
                            ):
                                if proc.returncode is not None:
                                    raise RuntimeError("renderer exited")
                                await asyncio.sleep(0.1)
                        row = next(r for r in rows if r.get("state") == required)
                        check(
                            row["status"] == "completed" and row["source_linked"] and not row["lip_active"],
                            "incorrect semantic intent",
                        )
                    finally:
                        if proc.returncode is None:
                            proc.kill()
                        await proc.wait()
                    check(proc.returncode == -9, "renderer was not killed")
                if required == "speaking":
                    gate.set()
                    await state(core, scope, "avatar-turn", "completed")
                    await send(core, scope, "without-renderer", "text while renderer offline")
                    await state(core, scope, "without-renderer", "completed")
            after = await request(core, "status")
            check(
                before["core_pid"] == after["core_pid"] and before["host_pid"] == after["host_pid"],
                "authority restarted",
            )
            print(
                json.dumps(
                    {
                        "adapter": "real_dsh",
                        "core_preview": True,
                        "scoped_intents": ["speaking", "idle"],
                        "source_event_link": True,
                        "renderer_sigkill": True,
                        "same_core": True,
                        "text_without_renderer": "completed",
                        "restored_binding": catalog.active(scope["character_id"]),
                        "text_only_lip_active": False,
                    }
                )
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("node", "dsh", "libs", "model"):
        parser.add_argument("--" + name, type=Path, required=True)
    asyncio.run(run(parser.parse_args()))

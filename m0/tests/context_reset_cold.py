"""Recover original DSH terminals from a pre-A20 manifest with and without a reset."""
import argparse
import asyncio
from contextlib import closing, suppress
import json
import os
from pathlib import Path
import signal
import shutil
import sqlite3
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.conversation import RESET, RESET_PREVIEW
from aetheria_m0.live import read_route
from aetheria_m0.store import Store
from aetheria_m0.wire import ProtocolError
from m0.tests.context_reset_integration import MODES, confirmation, save, seed
from m0.tests.identity_integration import seeing_delta, send, state
from m0.tests.integration import eventually, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider
from m0.tests.social_integration import review_fault_environment


async def exercise(root, dsh, mode, reset):
    root.mkdir()
    with closing(Store(root/"core.sqlite")) as store:
        scope, _ = seed(store)
    a = scope._asdict()
    with provider() as endpoint:
        route = configure(root, endpoint, categories=MODES[mode])
        env = review_fault_environment(root/"fault", RESET, "freeze")
        key = {route["credential_ref"]: endpoint.key}
        with host(root, dsh, env | key), patch.dict(os.environ, key):
            started = await ready(root)
            pid = started["core_pid"]
            gate = endpoint.hold("旧回合")
            pending = None
            killed = False
            try:
                await send(root, a, "old", "旧回合")
                await seeing_delta(root, a, "old")
                old = await request(root, "get", **a, operation="old")
                if reset:
                    preview = await request(root, RESET_PREVIEW, **a)
                    body = confirmation(preview, "freeze")
                    pending = asyncio.create_task(request(root, RESET, **body))
                else:
                    os.kill(pid, signal.SIGSTOP)

                async def stopped():
                    return subprocess.check_output(["ps", "-o", "state=", "-p", str(pid)]).strip()
                await eventually(stopped, lambda v: v.startswith(b"T"), "fixture Core did not freeze")
                with closing(sqlite3.connect(root/"core.sqlite")) as db, db:
                    db.execute("""
                        UPDATE context_builds SET metadata=json_remove(metadata,'$.context_generation',
                            '$.cognitive_manifest.context_generation') WHERE session=?
                    """, (old["session"],))
                gate.set()
                runtime = SimpleNamespace(node=Path(shutil.which("node")), dsh=dsh, state=root, live=read_route(root),
                                          fixture_faults=False, provider_port=endpoint.server_port)
                target = dict(messageId=old["message"], turn=old["turn"], attemptId=old["attempt"], terminal=True)
                async with DSHAdapter.open(runtime, "m0-"+uuid4().hex) as witness:
                    async def lookup():
                        rows = [r async for r in witness.reconcile_session(old["session"], [target])]
                        return rows[0] if rows else {}
                    proof = await eventually(lookup, lambda r: r.get("kind") == "completed", "missing original DSH terminal")
                os.kill(pid, signal.SIGKILL)
                killed = True
                current = await ready(root, lambda s: s["core_pid"] != pid)
                final = await state(root, a, "old", "cancelled" if reset else "completed")
                assert final["response"] == (None if reset else "synthetic reply")
                assert all(final[k] == old[k] for k in ("session", "message", "turn", "attempt", "turn_id", "route"))
                if reset:
                    # Replaying the frozen method against an existing receipt may trigger the fixture again.
                    # Read status and replay the original submit to independently verify durable identity.
                    assert (await request(root, "conversation_status", **a))["context_generation"] == 2
                assert (await send(root, a, "old", "旧回合")) == final
                with closing(sqlite3.connect(root/"core.sqlite")) as db:
                    assert db.execute("SELECT count(*) FROM live_admissions").fetchone()[0] == 1
                assert len(endpoint.requests) == 1
                save(root/"summary.json", dict(mode=mode, reset=reset, original=target, proof=proof,
                    old_pid=pid, new_pid=current["core_pid"], final=final, admissions=1, loopback=1))
                print("PASS", mode, "reset", reset, flush=True)
            finally:
                gate.set()
                if not killed:
                    with suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGCONT)
                if pending:
                    with suppress(ProtocolError, OSError, EOFError, TimeoutError):
                        await pending


async def main(opts):
    os.umask(0o077)
    opts.output.mkdir()
    for mode in ("dialogue", "memory", "combined"):
        for reset in (False, True):
            await exercise(opts.output/f"{mode}-{int(reset)}", opts.dsh.resolve(), mode, reset)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    asyncio.run(main(parser.parse_args()))

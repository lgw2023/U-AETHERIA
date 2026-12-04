"""Local-only approval experiment with a supervised mock Core and a signed AppKit child."""

import asyncio
import json
import os
import re
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

from aetheria_m0.host import Host
from aetheria_m0.wire import receive, send
from authority import DENIED, Quarantined

IDENTIFIER = "org.uaetheria.spike-c2.approval"


@asynccontextmanager
async def managed_host():
    # Short, private pathname for Darwin sockaddr_un. Real Host owns the socket and Core.
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="c2-") as temp:
        state = Path(temp)
        host = Host(SimpleNamespace(state=state), ["--adapter", "mock"])
        task = asyncio.create_task(host.run())
        try:
            async with asyncio.timeout(10):
                while (
                    not host.core or not host.proc or not (state / "host.sock").exists()
                ):
                    if task.done():
                        await task
                        raise RuntimeError("Host stopped")
                    await asyncio.sleep(0.025)
                status = await host.core.call("status")
                assert status
            yield host
        finally:
            host.stopping.set()
            await asyncio.wait_for(task, 8)
            assert host.proc is None and not (state / "host.sock").exists()


async def signed_review(
    host,
    authority,
    challenge,
    helper,
    team,
    *,
    fixture_action=None,
    generation_live=None,
):
    review = authority.review(challenge)
    core = host.proc
    if not review or host.stopping.is_set() or not core or core.returncode is not None:
        return DENIED
    if not re.fullmatch("[A-Z0-9]{10}", team):
        return DENIED
    identifier = IDENTIFIER + (".fixture" if fixture_action is not None else "")
    requirement = f'anchor apple generic and identifier "{identifier}" and certificate leaf[subject.OU] = "{team}"'
    verify = await asyncio.create_subprocess_exec(
        "codesign", "--verify", "--strict", "-R", "=" + requirement, helper
    )
    if await verify.wait():
        return DENIED
    # stdout is a fresh private pipe to this child; there is no client-supplied principal field.
    child = await asyncio.create_subprocess_exec(
        helper,
        *([fixture_action] if fixture_action else []),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    stop = asyncio.create_task(host.stopping.wait())
    try:
        guest = await asyncio.create_subprocess_exec(
            helper, "--verify-running", str(child.pid), requirement
        )
        if await guest.wait():
            return DENIED
        expected = os.getenv("C2_EXPECT_RESPONSIBLE")
        if expected:
            # Darwin diagnostic only. The authorization decision uses SecCode, never this SPI.
            import ctypes

            responsible = ctypes.CDLL(
                "/usr/lib/libSystem.B.dylib"
            ).responsibility_get_pid_responsible_for_pid
            for pid in (os.getpid(), core.pid, child.pid):
                actual = responsible(pid)
                print(
                    "OS responsibility pid",
                    pid,
                    "responsible",
                    actual,
                    "app",
                    expected,
                    flush=True,
                )
                assert actual == int(expected)
        decision = asyncio.create_task(
            child.communicate(json.dumps(review).encode() + b"\n")
        )
        try:
            done, _ = await asyncio.wait(
                [decision, stop], timeout=90, return_when=asyncio.FIRST_COMPLETED
            )
            if decision not in done or stop in done:
                return DENIED
            output, _ = decision.result()
            if (
                child.returncode
                or host.stopping.is_set()
                or host.proc is not core
                or core.returncode is not None
            ):
                return DENIED
            if generation_live is not None and not await generation_live():
                return DENIED
            actor = f"uid={os.getuid()} team={team} id={identifier} pid={child.pid}"
            try:
                return authority.local_decision(
                    challenge, output.decode().strip(), actor
                )
            except Quarantined:
                return DENIED
        finally:
            decision.cancel()
            await asyncio.gather(decision, return_exceptions=True)
    finally:
        stop.cancel()
        await asyncio.gather(stop, return_exceptions=True)
        if child.returncode is None:
            child.kill()
        await child.wait()


async def check(fixture, helper, team):
    fixture.auth.clock = time.time
    async with managed_host() as host:
        reader, writer = await asyncio.open_unix_connection(
            host.config.state / "host.sock"
        )
        try:
            await send(writer, {"method": "approve", "principal": "owner"})
            assert "error" in await receive(reader)
        finally:
            writer.close()
            await writer.wait_closed()
        for action in ("cancelled", "rejected", "approved"):
            from pki import enrollment

            f = fixture
            f.qr = f.auth.issue()
            f.body.update(f.qr, csr=enrollment(f.key, f.install, f.qr["nonce"]))
            f.pending()
            args = host, f.auth, f.qr["id"], helper
            assert (
                await signed_review(*args, "0000000000", fixture_action=action)
                == DENIED
            )
            assert await signed_review(*args, team, fixture_action=action) == {
                "result": action
            }
            assert await signed_review(*args, team, fixture_action=action) == DENIED
        with f.auth.tx() as db:
            rows = db.execute(
                "SELECT principal,decided,challenge,result FROM approval ORDER BY rowid"
            ).fetchall()
            assert [r["result"] for r in rows] == ["cancelled", "rejected", "approved"]
            for row in rows:
                print(dict(row))
        print("live Host/Core", os.getpid(), host.proc.pid)
        # Move the authority clock only after the panel received its review snapshot.
        for scenario in ("expired", "shutdown"):
            f.qr = f.auth.issue()
            f.body.update(f.qr, csr=enrollment(f.key, f.install, f.qr["nonce"]))
            f.pending()
            loop = asyncio.get_running_loop()
            if scenario == "expired":
                later = loop.call_later(
                    0.18, setattr, f.auth, "clock", lambda: time.time() + 120
                )
            else:
                later = loop.call_later(0.18, host.stopping.set)
            try:
                result = await signed_review(
                    host, f.auth, f.qr["id"], helper, team, fixture_action="approved"
                )
                assert result == DENIED
            finally:
                later.cancel()
            with f.auth.tx() as db:
                assert not db.execute(
                    "SELECT id FROM pairing WHERE challenge=?", (f.qr["id"],)
                ).fetchone()
                if scenario == "expired":
                    assert (
                        db.execute(
                            "SELECT result FROM approval WHERE challenge=?",
                            (f.qr["id"],),
                        ).fetchone()[0]
                        == "expired"
                    )
            print("pending decision", scenario, "failed closed")
    print("Host socket removed; Core and all approval children reaped")


if __name__ == "__main__":
    import sys
    from test_spike import Spike

    f = Spike()
    try:
        f.setUp()
        asyncio.run(check(f, Path(sys.argv[1]), sys.argv[2]))
    finally:
        f.doCleanups()

"""macOS regression with real DSH, synthetic Provider and independent Host/Core."""
import argparse
import asyncio
from contextlib import asynccontextmanager, suppress
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

from aetheria_m0.__main__ import request
from aetheria_m0.wire import ProtocolError
from m0.tests.provider import provider


def check(condition, label):
    if not condition:
        raise AssertionError(label)


async def eventually(fetch, matches, label, timeout=22):
    try:
        async with asyncio.timeout(timeout):
            while True:
                try:
                    result = await fetch()
                    if matches(result):
                        return result
                except (EOFError, OSError, ProtocolError):
                    pass
                await asyncio.sleep(0.05)
    except TimeoutError:
        raise AssertionError(label) from None


async def gone(pid):
    async def process_exists():
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
    await eventually(process_exists, lambda exists: not exists, "owned process survived teardown", 8)


@asynccontextmanager
async def host(root, endpoint, config, *, faults=False, persona=False, social=False, emotion_windows=False,
               cognitive=False, env=None):
    args = [sys.executable, "-B", "-m", "aetheria_m0", "--state", str(root), "start",
            "--adapter", "dsh", "--node", str(config.node), "--dsh", str(config.dsh),
            "--provider-port", str(endpoint.server_port)]
    if faults:
        args.append("--fixture-faults")
    if persona:
        args.append("--persona-context")
    if social:
        args.append("--social-context")
    if emotion_windows:
        args.append("--emotion-test-windows")
    if cognitive:
        args.append("--cognitive-context-preview")
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL, env=env)
    try:
        result = await ready(root)
        check(result["host_pid"] == proc.pid, "connected to a different Host")
        ppid = lambda pid: int(subprocess.check_output(["/bin/ps", "-o", "ppid=", "-p", str(pid)]))
        check(ppid(result["core_pid"]) == proc.pid and ppid(result["dsh_pid"]) == result["core_pid"],
              "Host, Core and DSH were not distinct parent/child processes")
        yield proc, result
    finally:
        if proc.returncode is None:
            try:
                await request(root, "stop")
                await asyncio.wait_for(proc.wait(), 10)
            except (EOFError, OSError, ProtocolError):
                with suppress(ProcessLookupError):
                    proc.terminate()
                await asyncio.wait_for(proc.wait(), 10)
        check(proc.returncode in (0, -signal.SIGKILL), "Host exited abnormally")


async def ready(root, extra=lambda _: True):
    return await eventually(lambda: request(root, "status"),
                            lambda row: row["runtime"] == "ready" and (row["dsh_pid"] or row.get("route_ready")) and extra(row),
                            "runtime did not reach ready")


async def submit(root, operation, text, **fields):
    return await request(root, "submit", operation=operation, text=text, **fields)


async def state(root, operation, expected):
    return await eventually(lambda: request(root, "get", operation=operation),
                            lambda row: row["turn_state"] == expected, f"operation {operation} did not settle")


async def first_delta(root, operation):
    return await eventually(lambda: request(root, "events", operation=operation, after=0),
                            lambda row: any(delta["text"] == "synthetic" for delta in row["deltas"]),
                            "no live delta while provider was held")


async def dialogue_and_restarts(root, config):
    with provider() as endpoint:
        gates = {label: endpoint.hold(label) for label in ("hold-cancel", "hold-core", "hold-dsh", "hold-host")}
        async with host(root, endpoint, config) as (proc, first):
            marker = "m0-context-marker-c6f4"
            await submit(root, "turn-1", marker)
            done = await state(root, "turn-1", "completed")
            check(done["response"] == "synthetic reply", "wrong complete message")
            await submit(root, "cancel", "hold-cancel")
            await first_delta(root, "cancel")
            row = await submit(root, "following", "following")
            check(row["turn_state"] == "queued" and endpoint.requested["following"] == 0, "queue bypass")
            check((await request(root, "cancel", operation="cancel"))["accepted"], "target cancel failed")
            stopped = await state(root, "cancel", "cancelled")
            gates["hold-cancel"].set()
            following = await state(root, "following", "completed")
            check(stopped["response"] is None and following["session"] == done["session"]
                  and following["turn"] > stopped["turn"], "cancelled text or wrong next turn")
            check(any(marker in item for item in endpoint.history["following"]),
                  "healthy turns lost conversation context")
            check(not (await request(root, "cancel", operation="cancel"))["accepted"], "stale cancel accepted")
            check(endpoint.rosters["following"] == {"spike_effect"}, "runtime exposed an unrelated tool")

            ordinary = await submit(root, "normal-tool", "tool:normal-call")
            check(ordinary["turn_state"] == "queued", "normal tool not admitted")
            await eventually(lambda: request(root, "get", operation="normal-tool"),
                             lambda row: row["turn_state"] == "completed" and row["effect_state"] == "succeeded",
                             "normal tool did not persist receipt and terminal")
            current = first
            for component in ("core", "dsh"):
                op, text = "cut-" + component, "hold-" + component
                await submit(root, op, text)
                await first_delta(root, op)
                queued = "next-" + component
                check((await submit(root, queued, queued))["turn_state"] == "queued", "input not queued")
                os.kill(current[component + "_pid"], signal.SIGKILL)
                recovered = await ready(root, lambda row: row[component + "_pid"] != current[component + "_pid"])
                gates[text].set()
                row = await state(root, op, "unknown")
                check((await submit(root, op, text)) == row, "duplicate lost original identity")
                check((await state(root, queued, "completed"))["session"] != row["session"],
                      "queued input reused suspect native inbox")
                check(endpoint.requested[text] == 1 and endpoint.requested[queued] == 1, f"{component} request counts old={endpoint.requested[text]} queued={endpoint.requested[queued]}")
                check(recovered["host_pid"] == proc.pid, "Host did not survive crash")
                if component == "dsh":
                    check(recovered["core_pid"] == current["core_pid"], "DSH crash restarted Core")
                else:
                    await gone(current["dsh_pid"])
                current = recovered
            await submit(root, "cut-host", "hold-host")
            await first_delta(root, "cut-host")
            proc.kill()
            await proc.wait()
            await gone(current["core_pid"])
            await gone(current["dsh_pid"])
            gates["hold-host"].set()
        async with host(root, endpoint, config) as (_, restarted):
            interrupted = await request(root, "get", operation="cut-host")
            check(interrupted["turn_state"] in {"unknown", "failed"} and interrupted["response"] is None,
                  "Host teardown incorrectly completed a held turn")
            check((await submit(root, "cut-host", "hold-host")) == interrupted
                  and endpoint.requested["hold-host"] == 1, "Host restart replayed the held turn")
            await submit(root, "after-host-restart", "after-host-restart")
            await state(root, "after-host-restart", "completed")
        await gone(restarted["core_pid"])
        await gone(restarted["dsh_pid"])
    return {"three_process_parentage": True, "live_delta": True, "targeted_cancel": True,
            "same_session_context": True, "normal_tool_receipt": True, "core_sigkill": True,
            "dsh_sigkill": True, "host_sigkill_and_restart": True,
            "host_interrupted_turn_state": interrupted["turn_state"], "graceful_stop": True}


async def tool_fault(root, config, point, expected_count, expected_effect):
    text = "tool:fixed-call"
    fault = {"point": point, "callId": "fixed-call"}
    with provider() as endpoint:
        gate = endpoint.hold(text)
        async with host(root, endpoint, config, faults=True) as (_, initial):
            await submit(root, "tool", text, fault=fault)
            await eventually(lambda: request(root, "status"),
                             lambda row: row["checkpoint"] == {"id": "tool", "point": point},
                             "tool checkpoint did not occur")
            await submit(root, "next", "next")
            os.kill(initial["dsh_pid"], signal.SIGKILL)
            await ready(root, lambda row: row["dsh_pid"] != initial["dsh_pid"])
            gate.set()
            row = await state(root, "tool", "unknown")
            check(row["effect_state"] == expected_effect and row["call_id"] == fault["callId"],
                  "wrong effect status or call identity after recovery")
            path = root / "runtime" / "effects.txt"
            lines = path.read_text().splitlines() if path.exists() else []
            check(lines == ["fixed-call"] * expected_count, "wrong side effect count")
            check((await submit(root, "tool", text, fault=fault)) == row, "tool was readmitted")
            await state(root, "next", "completed")
            check((path.read_text().splitlines() if path.exists() else []) == lines
                  and endpoint.requested[text] == 1, "duplicate tool replayed")
            return {"turn_state": row["turn_state"], "effect_state": row["effect_state"],
                    "effect_count": len(lines), "evidence_seq": row["evidence_seq"], "replayed": False}


async def main(config):
    with tempfile.TemporaryDirectory(prefix="aeth-m0-", dir="/tmp") as temp:
        root = Path(temp)
        result = {"dialogue_and_lifecycle": await dialogue_and_restarts(root / "app", config),
                  "tool_faults": {}}
        for point, count, effect in [("before_effect", 0, "unknown"), ("after_effect", 1, "unknown"),
                                     ("after_receipt", 1, "succeeded")]:
            result["tool_faults"][point] = await tool_fault(root / point, config, point, count, effect)
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--node", type=Path, required=True)
    asyncio.run(main(parser.parse_args()))

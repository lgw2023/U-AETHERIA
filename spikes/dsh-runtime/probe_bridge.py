"""Run the second Spike A against an actual pinned DSH process."""
import argparse
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import time

from bridge.adapter import Adapter, launch, now_ms
from isolation import isolated_env
from probe_dsh import Endpoint, MODEL, check, provider

VERSION = "0.2.2-rc.5"
FAULTS = {"before_effect": (0, "unknown"), "after_effect": (1, "unknown"),
          "after_receipt": (1, "succeeded")}
INPUTS = {"stream", "cancel", "next", "tool"}


class SyntheticEndpoint(Endpoint):
    def __init__(self, key):
        super().__init__(key, Scenario)
        self.scenario = None
        self.call_id = None
        self.request_count = 0
        self.first_ms = None
        self.end_ms = None
        self.done = threading.Event()

    def reset(self, scenario, call_id=None):
        self.scenario = scenario
        self.call_id = call_id
        self.first_ms = self.end_ms = None
        self.first_sent.clear()
        self.release.clear()
        self.done.clear()


class Scenario(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        endpoint = self.server
        if self.path != "/v1/messages" or self.headers.get("x-api-key") != endpoint.key:
            self.send_error(403)
            return
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        endpoint.request_count += 1
        last = data["messages"][-1]["content"]
        if isinstance(last, str):
            last = [{"type": "text", "text": last}]
        last_text = {block.get("text") for block in last if block.get("type") == "text"}
        after_tool = any(block.get("type") == "tool_result" for block in last)
        if not after_tool and not (last_text & INPUTS == {endpoint.scenario}):
            self.send_error(400)
            return
        if endpoint.scenario == "tool" and not after_tool:
            names = {tool["name"] for tool in data["tools"]}
            if "spike_effect" not in names:
                self.send_error(400)
                return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def frame(kind, **data):
            payload = json.dumps({"type": kind, **data})
            self.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())
            self.wfile.flush()

        try:
            frame("message_start", message={"id": "synthetic-model-output", "model": MODEL,
                                            "usage": {"input_tokens": 10, "output_tokens": 0}})
            tool = endpoint.scenario == "tool" and not after_tool
            if tool:
                frame("content_block_start", index=0, content_block={
                    "type": "tool_use", "id": endpoint.call_id, "name": "spike_effect", "input": {},
                })
                frame("content_block_delta", index=0, delta={"type": "input_json_delta", "partial_json": "{}"})
            else:
                if after_tool:
                    # Do not end the tool turn while the persist-before-deliver gate is armed.
                    endpoint.release.wait(30)
                frame("content_block_start", index=0, content_block={"type": "text", "text": ""})
                endpoint.first_ms = now_ms()
                frame("content_block_delta", index=0, delta={"type": "text_delta", "text": "alpha"})
                endpoint.first_sent.set()
                endpoint.release.wait(30)
                frame("content_block_delta", index=0, delta={"type": "text_delta", "text": " beta"})
            frame("content_block_stop", index=0)
            frame("message_delta", delta={"stop_reason": "tool_use" if tool else "end_turn"},
                  usage={"output_tokens": 5})
            if not tool:
                endpoint.end_ms = now_ms()
            frame("message_stop")
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            endpoint.done.set()


def dialogue(argv, root, endpoint):
    session = "spike-dialogue"
    with sqlite3.connect(root / "dialogue.sqlite") as db, launch(argv, root / "dialogue", endpoint, session) as pair:
        runtime, channel = pair
        core = Adapter(db, runtime, channel, session)

        endpoint.reset("stream")
        core.submit("op-stream", "stream")
        delta = core.until("delta", "op-stream")
        check(endpoint.first_sent.wait(1), "provider first chunk was not sent")
        check(delta["text"] == "alpha" and endpoint.end_ms is None, "first text reached Core after the hold")
        check(db.execute("SELECT count(*) FROM messages").fetchone()[0] == 0, "delta persisted as history")
        time.sleep(0.05)  # Preserve a visible gap at the millisecond clock resolution.
        endpoint.release.set()
        terminal = core.until("terminal", "op-stream")
        check(endpoint.done.wait(1), "provider did not finish")
        times = [endpoint.first_ms, delta["runtimeMs"], delta["bridgeMs"], delta["coreMs"],
                 endpoint.end_ms, terminal["coreCommitMs"]]
        check(times == sorted(times) and delta["coreMs"] < endpoint.end_ms,
              f"provider/runtime/bridge/Core timestamps out of order: {times}")
        check(db.execute("SELECT text FROM messages WHERE operation='op-stream'").fetchone()[0] == "alpha beta",
              "complete message was not independently committed")
        stream = dict(zip(("provider_first_ms", "runtime_frame_ms", "bridge_write_ms",
                           "core_receive_ms", "provider_end_ms", "core_complete_ms"),
                          [value - times[0] for value in times]))
        stream["complete_messages"] = 1

        endpoint.reset("cancel")
        before = endpoint.request_count
        core.submit("op-cancel", "cancel")
        core.until("delta", "op-cancel")
        target = core.target(core.get("op-cancel"))
        check(core.submit("op-next", "next")["turn_state"] == "queued", "next operation escaped the Core queue")
        check(endpoint.request_count == before + 1, "queued turn reached Provider early")
        for key, bad in (("sessionId", "other"), ("messageId", "other"),
                         ("turn", target["turn"] + 1), ("attemptId", "other")):
            check(not channel.rpc("cancelTurn", **{**target, key: bad})["accepted"],
                  f"bridge accepted a wrong {key}")
        check(core.cancel("op-cancel"), "target cancel was not accepted")
        check(core.get("op-cancel")["turn_state"] == "cancelling", "cancel acknowledged as terminal too early")
        cancelled = core.until("terminal", "op-cancel")
        check(cancelled["kind"] == "aborted" and cancelled["cause"] == "user"
              and core.get("op-cancel")["turn_state"] == "cancelled", "no native user-aborted terminal")
        check(db.execute("SELECT count(*) FROM messages WHERE operation='op-cancel'").fetchone()[0] == 0,
              "interrupted text entered complete history")
        endpoint.release.set()
        check(endpoint.done.wait(2), "cancelled provider handler did not settle")
        check(core.get("op-next")["turn_state"] == "queued", "cancel removed the queued operation")

        endpoint.reset("next")
        core.dispatch_next()
        core.until("delta", "op-next")
        new = core.target(core.get("op-next"))
        check(new["sessionId"] == target["sessionId"] and new["turn"] == target["turn"] + 1
              and new["messageId"] != target["messageId"] and new["attemptId"] != target["attemptId"],
              "next input did not receive its own runtime turn")
        check(not channel.rpc("cancelTurn", **target)["accepted"], "late cancel reached the next turn")
        check(not core.cancel("op-cancel"), "Core accepted cancellation of the old operation")
        endpoint.release.set()
        core.until("terminal", "op-next")
        check(core.get("op-next")["turn_state"] == "completed", "queued next turn did not complete")
        runtime.shutdown()
        return stream, {"terminal": "aborted:user", "queued_preserved": True, "late_cancel_rejected": True,
                        "next_completed": True, "turns": [target["turn"], new["turn"]]}


def effects_at(root, expected_call):
    path = root / "effects.txt"
    lines = path.read_text().splitlines() if path.exists() else []
    check(all(line == expected_call for line in lines), "unexpected synthetic side-effect identity")
    return len(lines)


def cancel_running_tool(argv, root):
    session, operation, call = "spike-cancel-tool", "op-cancel-tool", "tool-cancel"
    workspace = root / "cancel-tool"
    with provider("cancel-tool", SyntheticEndpoint) as endpoint, sqlite3.connect(root / "cancel-tool.sqlite") as db:
        endpoint.reset("tool", call)
        with launch(argv, workspace, endpoint, session) as (runtime, channel):
            core = Adapter(db, runtime, channel, session)
            channel.rpc("configureFault", point="before_effect", callId=call)
            core.submit(operation, "tool")
            core.until("checkpoint", operation)
            check(core.cancel(operation), "tool-phase cancellation was not accepted")
            terminal = core.until("terminal", operation)
            check(terminal["kind"] == "aborted" and terminal["cause"] == "user", "tool-phase terminal mismatch")
            check(core.get(operation)["turn_state"] == "cancelled", "Core lost native cancelled state")
            check(effects_at(workspace, call) == 0, "cancelled tool produced a side effect")
            runtime.shutdown()
        return {"terminal": "aborted:user", "effect_count": 0}


def fault_trial(argv, root, point):
    expected_count, expected_state = FAULTS[point]
    session, operation, call = ("spike-" + point, "op-" + point, "tool-" + point)
    workspace = root / point
    with provider(point, SyntheticEndpoint) as endpoint, sqlite3.connect(root / f"{point}.sqlite") as db:
        endpoint.reset("tool", call)
        with launch(argv, workspace, endpoint, session) as (runtime, channel):
            core = Adapter(db, runtime, channel, session)
            channel.rpc("configureFault", point=point, callId=call)
            core.submit(operation, "tool")
            checkpoint = core.until("checkpoint", operation)
            check(checkpoint["point"] == point and checkpoint["callId"] == call, "wrong crash boundary")
            check(core.get(operation)["effect_state"] == "unknown", "receipt delivered before kill point")
            check(effects_at(workspace, call) == expected_count, "wrong side-effect count at kill point")
            runtime.process.kill()
            check(runtime.process.wait(timeout=10) == -9, "runtime was not forcibly killed")
            try:
                while True:
                    core.step()
            except (EOFError, ConnectionResetError):
                pass
            check(core.get(operation)["turn_state"] == "unknown", "disconnect did not mark the turn Unknown")
            endpoint.release.set()

        request_count = endpoint.request_count
        with launch(argv, workspace, endpoint, session) as (runtime, channel):
            core = Adapter(db, runtime, channel, session)
            row = core.get(operation)
            check(row["call"] == call and row["message"] == checkpoint["messageId"]
                  and row["turn"] == checkpoint["turn"] and row["turn_state"] == "unknown",
                  "original operation did not survive runtime kill")
            wrong = channel.rpc("toolReceipt", **core.target(row), callId="different")
            check(wrong["state"] == "unknown", "receipt matched a different call ID")
            wrong_message = {**core.target(row), "messageId": "different"}
            check(channel.rpc("toolReceipt", **wrong_message, callId=call)["state"] == "unknown",
                  "receipt matched a different message ID")
            reconciled = core.reconcile(operation)
            check(reconciled["effect_state"] == expected_state, "incorrect tool recovery result")
            check(reconciled["turn_state"] == "unknown", "tool receipt settled an interrupted turn")
            check(reconciled["event_seq"] == checkpoint.get("eventSeq"), "wrong durable receipt seq")
            duplicate = core.submit(operation, "tool")
            check(duplicate == reconciled and effects_at(workspace, call) == expected_count,
                  "duplicate operation replayed a side effect")
            core.restore_session()
            after_resume = channel.rpc("toolReceipt", **core.target(row), callId=call)
            check(after_resume["state"] == expected_state, "session repair promoted a false receipt")
            check(endpoint.request_count == request_count, "query, duplicate, or resume submitted model work")
            runtime.shutdown()
        return {"effect_count": expected_count, "effect_state": reconciled["effect_state"],
                "turn_state": reconciled["turn_state"],
                "receipt_event_seq": reconciled["event_seq"], "duplicate_replayed": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    args = parser.parse_args()
    argv = [str(path.resolve(strict=True)) for path in (args.node, args.dsh)]
    with tempfile.TemporaryDirectory(prefix="aetheria-bridge-") as temp:
        root = Path(temp).resolve()
        env = isolated_env(root / "version")
        version = subprocess.check_output([*argv, "--version"], cwd=root, env=env, timeout=10, text=True).strip()
        check(version == VERSION, "use the pinned npm CLI version")
        with provider("dialogue", SyntheticEndpoint) as endpoint:
            stream, cancel = dialogue(argv, root, endpoint)
        tool_cancel = cancel_running_tool(argv, root)
        faults = {point: fault_trial(argv, root, point) for point in FAULTS}
        print(json.dumps({"dsh": version, "bridge": 1, "stream_ms": stream,
                          "cancel": cancel, "tool_cancel": tool_cancel, "tool_recovery": faults}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

"""Exercise an actual DSH runtime with synthetic Messages SSE on loopback."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import threading
import time

from isolation import isolated_env
from wire import Reader, send

MODEL = "deepseek-v4-flash"


def check(condition, label):
    if not condition:
        raise RuntimeError(label)


class Endpoint(ThreadingHTTPServer):
    def __init__(self, key, handler=None):
        super().__init__(("127.0.0.1", 0), handler or Messages)
        self.key = key
        self.observed = []
        self.mode = "chat"
        self.plugin_target = None
        self.release = threading.Event()
        self.first_sent = threading.Event()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"


class Messages(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def plugin_arguments(self):
        if self.server.mode == "list":
            return {"action": "list_plugins", "limit": 100}
        return {"action": "set_plugin", "target": self.server.plugin_target, "enabled": True}

    def do_POST(self):
        if self.path != "/v1/messages" or self.headers.get("x-api-key") != self.server.key:
            self.send_error(403)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        tools = {tool["name"] for tool in request.get("tools", [])}
        self.server.observed.append(tools)
        last_content = request["messages"][-1]["content"]
        after_tool = isinstance(last_content, list) and any(
            isinstance(block, dict) and block.get("type") == "tool_result" for block in last_content
        )
        tool = {"tool": "write", "list": "plugin_manager", "enable": "plugin_manager"}.get(self.server.mode) if not after_tool else None
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def event(kind, **data):
            payload = json.dumps({"type": kind, **data})
            self.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())
            self.wfile.flush()

        try:
            event("message_start", message={"id": "synthetic-response", "model": MODEL,
                                            "usage": {"input_tokens": 10, "output_tokens": 0}})
            if tool:
                arguments = (
                    {"file_path": "approval-marker.txt", "content": "synthetic approval\n",
                     "sandbox_permissions": "workspace-write", "justification": "Synthetic fixture"}
                    if tool == "write" else self.plugin_arguments()
                )
                event("content_block_start", index=0,
                      content_block={"type": "tool_use", "id": "synthetic-" + tool, "name": tool, "input": {}})
                event("content_block_delta", index=0,
                      delta={"type": "input_json_delta", "partial_json": json.dumps(arguments)})
            else:
                event("content_block_start", index=0, content_block={"type": "text", "text": ""})
                event("content_block_delta", index=0, delta={"type": "text_delta", "text": "first"})
                self.server.first_sent.set()
                if self.server.mode in {"hold", "interrupt", "stall"}:
                    self.server.release.wait(35)
                event("content_block_delta", index=0, delta={"type": "text_delta", "text": " second"})
            event("content_block_stop", index=0)
            event("message_delta", delta={"stop_reason": "tool_use" if tool else "end_turn"},
                  usage={"output_tokens": 5})
            event("message_stop")
        except (BrokenPipeError, ConnectionResetError):
            pass


@contextmanager
def provider(label, endpoint_type=Endpoint):
    with endpoint_type(f"synthetic-{label}") as endpoint:
        thread = threading.Thread(target=endpoint.serve_forever)
        thread.start()
        try:
            yield endpoint
        finally:
            endpoint.release.set()
            endpoint.shutdown()
            thread.join()


class DSH:
    def __init__(self, argv, root, endpoint, *, configured=True, patch=None, extra_env=None, pass_fds=()):
        env = isolated_env(root)
        env.update(extra_env or {})
        env.update({"DEEPSEEK_BASE_URL": endpoint.url, "DSH_PERMISSION_MODE": "read-only"})
        if configured:
            env["DEEPSEEK_API_KEY"] = endpoint.key
        self.cwd = root / "workspace"
        self.launch_at = time.monotonic()
        self.process = subprocess.Popen(
            [*argv, "--profile", "sdk", *(["--patch", str(patch)] if patch else [])], env=env, cwd=self.cwd,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True, pass_fds=pass_fds,
        )
        self.reader = Reader(self.process.stdout.fileno())
        self.next_id = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        with self.process:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=10)

    def request(self, method, **params):
        self.next_id += 1
        send(self.process.stdin, {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        return self.next_id

    def response(self, request, timeout=20):
        return self.reader.until(lambda f: f.get("id") == request and "method" not in f, timeout)

    def rpc(self, method, **params):
        response = self.response(self.request(method, **params))
        check("result" in response, f"{method} failed (code {response.get('error', {}).get('code')})")
        return response["result"]

    def initialize(self):
        result = self.rpc("initialize", cwd=str(self.cwd), provider="deepseek-official",
                          model=MODEL, approvalRequests=True)
        check(result["serverInfo"]["name"] == "deepseek-harness-sdk-runtime", "SDK identity")
        return round((time.monotonic() - self.launch_at) * 1000, 1)

    def prompt(self, session):
        result = self.rpc("session/prompt", sessionId=session,
                          contentBlocks=[{"type": "text", "text": "Synthetic Spike A input"}])
        check(bool(result.get("messageId")), "missing durable prompt receipt")
        return result["messageId"]

    def events(self, session):
        return [f["params"]["event"] for f in self.reader.pending if f.get("method") == "session.event"
                and f["params"]["sessionId"] == session]

    def shutdown(self):
        self.rpc("shutdown")
        check(self.process.wait(timeout=10) == 0, "unclean SDK shutdown")


def approve(client, session, tool, outcome, before_response):
    client.prompt(session)
    approval = client.reader.until(lambda f: f.get("method") == "approval/request", 10)
    params = approval["params"]
    check(params["sessionId"] == session and params["toolName"] == tool, "approval attribution")
    before_response()
    send(client.process.stdin, {"jsonrpc": "2.0", "id": approval["id"], "result": {"outcome": outcome}})
    client.rpc("session/wait", sessionId=session)
    events = client.events(session)
    calls = [event["data"]["callId"] for event in events if event["type"] == "tool/call"]
    receipts = [event["data"]["message"] for event in events if event["type"] == "tool/result"]
    check(bool(calls) and calls == [receipt["toolCallId"] for receipt in receipts], "tool receipt correlation")
    check(params.get("callId") in calls, "approval lacks matching tool call ID")
    return receipts[-1]


def tool_trial(client, endpoint, session, outcome):
    endpoint.mode = "tool"
    marker = client.cwd / "approval-marker.txt"
    approve(client, session, "write", outcome,
            lambda: check(not marker.exists(), "write preceded approval"))
    expected = outcome == "allowed-once"
    check(marker.exists() == expected, "approval side effect mismatch")
    if expected:
        check(marker.read_text() == "synthetic approval\n", "unexpected marker contents")
    return {"approval_call_id": True, "correlated_receipt": True, "marker_written": expected}


def text_is_visible(frame, session):
    if frame.get("method") != "session.event" or frame["params"]["sessionId"] != session:
        return False
    event = frame["params"]["event"]
    # Only assistant content, never prompt or other log text.
    return (event["type"].startswith("assistant/") or event["type"] == "llm/chunk") and (
        "first" in json.dumps(event)
    )


def plugin_patch(root):
    return root / "dsh/profiles/sdk/cordis.patch.yml"


def provider_failure(argv, root, endpoint, *, configured):
    scenario = "stall" if configured else "missing-credential"
    patch = root / f"{scenario}.patch.yml"
    patch.write_text("- id: llm-deepseek\n  config: {streamIdleTimeoutMs: 250}\n"
                     "- id: llm-retry\n  disabled: true\n")
    endpoint.mode = scenario
    endpoint.release.clear()
    count = len(endpoint.observed)
    with DSH(argv, root / scenario, endpoint, configured=configured, patch=patch) as client:
        client.initialize()
        client.prompt(scenario)
        client.rpc("session/wait", sessionId=scenario)
        events = client.events(scenario)
        code = "TIMEOUT" if configured else "MISSING_CREDENTIAL"
        check(any(code in json.dumps(event) for event in events), f"SDK did not surface {code}")
        check(len(endpoint.observed) - count == int(configured), "unexpected request count on failure")
        client.shutdown()
    endpoint.release.set()
    return code


def run(argv, root):
    companion = root / "companion"
    work = root / "work"
    report = {}
    with provider("companion") as cp, provider("work") as wp:
        report["provider_idle_timeout"] = provider_failure(argv, root, cp, configured=True)
        report["missing_model_credential"] = provider_failure(argv, root, cp, configured=False)
        cp.release.clear()
        cp.first_sent.clear()
        with DSH(argv, work, wp) as worker:
            boot = [worker.initialize()]
            with DSH(argv, companion, cp) as init:
                boot.append(init.initialize())
                init.shutdown()
            patch = plugin_patch(companion)
            patch.write_text("- id: tool-bash\n  disabled: true\n")
            original_patch = patch.read_bytes()
            with DSH(argv, companion, cp) as client:
                boot.append(client.initialize())
                report["concurrent_runtime"] = client.process.pid != worker.process.pid
                cp.mode = "hold"
                started = time.monotonic()
                client.prompt("chat")
                check(cp.first_sent.wait(10), "loopback provider did not emit first SSE")
                try:
                    client.reader.pending.append(client.reader.until(lambda f: text_is_visible(f, "chat"), 0.6))
                    report["assistant_text_before_provider_end"] = True
                    report["first_assistant_text_ms"] = round((time.monotonic() - started) * 1000, 1)
                except TimeoutError:
                    report["assistant_text_before_provider_end"] = False
                finally:
                    cp.release.set()
                client.rpc("session/wait", sessionId="chat")
                check(any(text_is_visible(f, "chat") for f in client.reader.pending), "final synthetic text absent")
                report["completed_text_ms"] = round((time.monotonic() - started) * 1000, 1)
                worker.prompt("work")
                worker.rpc("session/wait", sessionId="work")
                check("bash" in wp.observed[-1] and "bash" not in cp.observed[-1],
                      "profiles did not isolate the plugin roster")
                report["separate_endpoints_and_tool_rosters"] = True
                def no_change():
                    check(patch.read_bytes() == original_patch, "patch changed before approval")

                cp.mode = "list"
                listing = approve(client, "list-plugins", "plugin_manager", "allowed-once", no_change)
                rows = json.loads(listing["content"][0]["text"])["entries"]
                cp.plugin_target = next(row["entryId"] for row in rows
                                        if row.get("moduleName") == "@deepseek-ai/dsh-tool-bash")
                cp.mode = "enable"
                approve(client, "deny-plugin", "plugin_manager", "rejected", no_change)
                no_change()
                result = approve(client, "allow-plugin", "plugin_manager", "allowed-once", no_change)
                check(any("restart-required" in block.get("text", "") for block in result["content"]),
                      "plugin manager did not report restart-required")
                check(patch.read_bytes() != original_patch, "approved plugin config was not saved")
                check("bash" not in cp.observed[-1], "plugin loaded before restart")
                report["plugin_approval_saved_restart_required"] = True
                report["read_only_tool_denied"] = tool_trial(client, cp, "denied", "rejected")
                report["read_only_tool_allowed"] = tool_trial(client, cp, "allowed", "allowed-once")
                cp.mode = "interrupt"
                cp.first_sent.clear()
                cp.release.clear()
                client.prompt("interrupted")
                check(cp.first_sent.wait(10), "interrupt case missed provider stream")
                response = client.response(client.request("session/cancel", sessionId="interrupted"))
                code = response.get("error", {}).get("code")
                check(code is not None, "session/cancel unexpectedly succeeded")
                report["session_cancel_rpc_error"] = code
                client.process.kill()
                check(client.process.wait(timeout=10) == -9, "forced runtime exit")
                cp.release.set()
            with DSH(argv, companion, cp) as restored:
                boot.append(restored.initialize())
                before_resume = len(cp.observed)
                restored.rpc("session/resume", sessionId="interrupted")
                restored.rpc("session/wait", sessionId="interrupted")
                check(len(cp.observed) == before_resume, "resume replayed a model request")
                report["resume_did_not_resubmit"] = True
                cp.mode = "chat"
                restored.prompt("new-chat")
                restored.rpc("session/wait", sessionId="new-chat")
                check("bash" in cp.observed[-1], "plugin edit did not load after restart")
                check(any(text_is_visible(f, "new-chat") for f in restored.reader.pending),
                      "new chat after crash did not complete")
                report["saved_patch_loaded_after_restart"] = True
                restored.shutdown()
            worker.prompt("work-after-companion-exit")
            worker.rpc("session/wait", sessionId="work-after-companion-exit")
            worker.shutdown()
            report["work_survived_companion_exit"] = True
            report["init_ms"] = {"n": len(boot), "min": min(boot), "median": statistics.median(boot),
                                 "max": max(boot)}
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsh", type=Path, required=True, help="absolute path to pinned dsh launcher or bin.js")
    parser.add_argument("--node", type=Path, help="absolute Node binary path for npm bin.js")
    args = parser.parse_args()
    paths = [args.node, args.dsh] if args.node else [args.dsh]
    argv = [str(path.resolve(strict=True)) for path in paths]
    with tempfile.TemporaryDirectory(prefix="aetheria-real-dsh-") as temp:
        print(json.dumps(run(argv, Path(temp).resolve()), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

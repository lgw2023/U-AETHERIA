"""Loopback Messages SSE fixture for the M0 integration run and manual CLI use."""
import argparse
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import uuid


ARCHIVE_PREFIX = "AETHERIA_HISTORY_V1 "


class Provider(ThreadingHTTPServer):
    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.requested = Counter()
        self.holds = {}
        self.before_text = {}
        self.history = {}
        self.rosters = {}
        self.archives = {}
        self.key = "synthetic-m0"
        self.requests = []
        self.failures = {}
        self.streams = {}
        self.responder = None
        self.discovery_requests = 0

    def hold(self, text, *, before_text=False):
        gate = threading.Event()
        gates = self.before_text if before_text else self.holds
        gates[text] = gate
        return gate


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    @staticmethod
    def texts(content):
        if isinstance(content, str):
            return [content]
        return [block.get("text", "") for block in content if block["type"] == "text"]

    def do_GET(self):
        self.server.discovery_requests += 1
        self.send_error(404)

    def do_POST(self):
        if self.path != "/v1/messages" or self.headers.get("x-api-key") != self.server.key:
            self.send_error(403)
            return
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append(data)
        users = [piece for item in data["messages"] if item["role"] == "user"
                 for piece in self.texts(item["content"])]
        plain = [piece.strip() for piece in users if piece.strip() and len(piece.strip()) < 160
                 and "\n" not in piece.strip() and not piece.strip().startswith("<")]
        text = plain[-1] if plain else users[-1]
        last = data["messages"][-1]["content"]
        tool_result = isinstance(last, list) and any(block["type"] == "tool_result" for block in last)
        archived = next((json.loads(line.removeprefix(ARCHIVE_PREFIX))
                         for piece in users for line in piece.splitlines()
                         if line.startswith(ARCHIVE_PREFIX)), None)
        call_ids = []
        if not tool_result and text.startswith("tool:"):
            call_ids = [text.removeprefix("tool:")]
        elif not tool_result and text.startswith("tool-batch:"):
            call_ids = text.removeprefix("tool-batch:").split(",")
        elif not tool_result and text == "replay-review":
            call_ids = ["batch-a"]
        if text in self.server.failures:
            status, code = self.server.failures[text]
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"type": code, "code": code, "message": code}}).encode())
            return
        if text == "fail-request":
            self.server.requested[text] += 1
            self.send_error(400)
            return
        if text.startswith(("recall:", "social:", "cognitive:")) or self.server.responder:
            self.server.archives[text] = archived
        reply = "synthetic reply"
        if self.server.responder:
            custom = self.server.responder(text, archived)
            if custom is not None:
                reply = custom
        elif text.startswith("remember:"):
            reply = "confirmed:" + text.removeprefix("remember:")
        elif text.startswith("recall:"):
            confirmed = [entry["text"].removeprefix("confirmed:") for turn in (archived or {}).get("turns", [])
                         for entry in turn["entries"] if entry["role"] == "assistant"
                         and entry["text"].startswith("confirmed:")]
            reply = "recall: " + ",".join(confirmed)
        elif text.startswith("social:"):
            relationship = (archived or {}).get("social", {}).get("relationship", {})
            reply = "trust " + relationship.get("state", {}).get("trust", "unknown")
        elif text.startswith("cognitive:"):
            items = (archived or {}).get("memory", ())
            reply = "preview " + (items[0]["content"] if items else "none")
        if not tool_result:
            self.server.requested[text] += 1
            self.server.rosters[text] = {entry["name"] for entry in data.get("tools", [])}
            self.server.history[text] = users
        self.send_response(200)
        self.send_header("request-id", uuid.uuid4().hex)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def event(kind, **fields):
            payload = json.dumps({"type": kind, **fields})
            self.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())
            self.wfile.flush()

        try:
            event("message_start", message={"id": uuid.uuid4().hex, "model": data["model"],
                                            "usage": {"input_tokens": 4, "output_tokens": 0}})
            if call_ids:
                for index, call_id in enumerate(call_ids):
                    event("content_block_start", index=index, content_block={
                        "type": "tool_use", "id": call_id, "name": "spike_effect", "input": {},
                    })
                    event("content_block_delta", index=index, delta={"type": "input_json_delta", "partial_json": "{}"})
                    event("content_block_stop", index=index)
            else:
                event("content_block_start", index=0, content_block={"type": "text", "text": ""})
                if text in self.server.before_text:
                    self.server.before_text[text].wait(35)
                if text in self.server.streams:
                    for piece in self.server.streams[text]():
                        event("content_block_delta", index=0, delta={"type": "text_delta", "text": piece})
                else:
                    first, ending = reply.split(" ", 1) if " " in reply else (reply, "")
                    event("content_block_delta", index=0, delta={"type": "text_delta", "text": first})
                    gate = self.server.holds.get(text)
                    if gate:
                        gate.wait(35)
                    if ending:
                        event("content_block_delta", index=0, delta={"type": "text_delta", "text": " " + ending})
                event("content_block_stop", index=0)
            if text == "a7-fixture-disconnect":
                return
            event("message_delta", delta={"stop_reason": "tool_use" if call_ids else "end_turn"},
                  usage={"output_tokens": 4})
            event("message_stop")
        except OSError:
            pass


@contextmanager
def provider():
    with Provider() as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield server
        finally:
            for gate in (*server.holds.values(), *server.before_text.values()):
                gate.set()
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    with Provider(parser.parse_args().port) as server:
        print(f"Synthetic Provider listening on 127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

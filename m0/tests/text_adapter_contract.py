"""Compare the durable reader with the locked public adapter on identical bytes."""
import argparse
from base64 import b64encode
import json
from pathlib import Path
import subprocess

from aetheria_m0.text_authority import SOURCE
from aetheria_m0.text_recovery import validate_stream


def event(kind, **fields):
    return dict(type=kind, **fields)


def frames(events, sep="\r\n"):
    return "".join(
        sep.join((f'event: {item["type"]}', "data: " + json.dumps(item), "", "")) for item in events
    ).encode()


def fixtures():
    start = event("message_start", message=dict(id="response", model="deepseek-v4-flash-fixture-alias",
                                                usage=dict(cache_read_input_tokens=3)))
    first = event("content_block_start", index=4, content_block=dict(type="text", text="首"))
    second = event("content_block_start", index=9, content_block=dict(type="text", text="次"))
    delta = event("content_block_delta", index=4, delta=dict(type="text_delta", text="尾"))
    close = lambda index: event("content_block_stop", index=index)
    terminal = event("message_delta", delta=dict(stop_reason="end_turn"),
                     usage=dict(output_tokens=8, cache_creation_input_tokens=5))
    stop = event("message_stop")
    normal = [start, first, second, delta, close(4), close(9),
              event("future_metadata", trace="fixture"), terminal, stop]
    yield "ordered-blocks-and-alias", 200, frames(normal), None
    yield "standalone-cr", 200, b"\xef\xbb\xbf: heartbeat\r\r" + frames(normal, "\r") + b": close\n", None
    yield "multiline-data", 200, frames(normal).replace(b'data: {"type":', b'id: x\r\ndata: {\r\ndata: "type":'), None
    yield "truncated", 200, frames(normal[:-1]), "STREAM_CLOSED"
    yield "unterminated-stop", 200, frames(normal)[:-2], "STREAM_CLOSED"
    yield "mismatched-event", 200, frames(normal).replace(b"event: message_stop", b"event: ping"), "MALFORMED_RESPONSE"
    yield "invalid-usage", 200, frames([*normal[:-2], {**terminal, "usage": {"output_tokens": -1}}, stop]), "MALFORMED_RESPONSE"
    yield "unsupported-content", 200, frames([start, event("content_block_start", index=0,
                                                         content_block=dict(type="redacted_thinking"))]), "UNSUPPORTED_CONTENT"
    yield "invalid-reasoning", 200, frames([start, event("content_block_start", index=0,
                                                        content_block=dict(type="thinking", thinking=3)),
                                           close(0), terminal, stop]), "MALFORMED_RESPONSE"
    yield "refusal", 200, frames([*normal[:-2], {**terminal, "delta": {"stop_reason": "refusal"}}, stop]), "CONTENT_REFUSED"
    error = {"type": "invalid_request_error", "message": "fixture"}
    yield "in-band-invalid", 200, frames([*normal[:-2], event("error", error=error)]), "INVALID_REQUEST"
    yield "in-band-quota", 200, frames([*normal[:-2], event("error", error={**error, "code": "insufficient_balance"})]), "QUOTA"
    yield "in-band-context", 200, frames([start, event("error", error=dict(code="context_length_exceeded"))]), "CONTEXT_WINDOW_EXCEEDED"
    yield "http-auth", 401, json.dumps({"error": error}).encode(), "AUTH"
    yield "http-rate", 429, json.dumps({"error": error}).encode(), "RATE_LIMIT"


def main(node, cli):
    for package in ("dsh", "dsh-llm-deepseek"):
        manifest = cli.resolve().parents[2] / package / "package.json"
        assert json.loads(manifest.read_bytes())["version"] == SOURCE.removeprefix("b-deepseek-adapter-")
    cases = list(fixtures())
    replay = subprocess.run(
        [node, Path(__file__).with_name("text_adapter_oracle.mjs"), cli],
        input=json.dumps([dict(status=status, body=b64encode(body).decode()) for _, status, body, _ in cases]),
        text=True, capture_output=True, timeout=25, check=True,
        env={"PATH": "/usr/bin:/bin"},
    )
    for (name, status, body, code), sdk in zip(cases, json.loads(replay.stdout), strict=True):
        assert sdk["code"] == code, (name, sdk)
        completed = code is None
        usage = sdk["usage"]
        messages = [{"messageId": "fixture-response", "text": sdk["text"]}] if completed else []
        if completed:
            assert sdk["finish"] == "stop" and sdk["prefix"] == "首次尾" and sdk["text"] == "首尾次"
            assert usage == dict(inputTokens=0, outputTokens=8, cacheReadTokens=3, cacheWriteTokens=5, totalTokens=16)
        outcome = dict(kind="completed" if completed else "error", cause=sdk["cause"], messages=messages,
                       toolCalls=[], usage=usage)
        raw = {"sse" if status == 200 else "http-error": body}
        response = {"status": status}
        assert validate_stream(raw, response, outcome), (name, outcome)
        if completed:
            assert not validate_stream(raw, response, {**outcome, "usage": {**usage, "totalTokens": 0}}), name
            assert not validate_stream(raw, response, {**outcome, "messages": [{"messageId": "fixture", "text": sdk["prefix"]}]}), name
        else:
            forged = {**outcome, "kind": "completed", "cause": None,
                      "messages": [{"messageId": "fixture", "text": "首尾次"}]}
            assert not validate_stream(raw, response, forged), name
        if name == "truncated":
            body_failure = {**outcome, "cause": "connection_failed"}
            assert not validate_stream(raw, response, body_failure)
            assert validate_stream(raw, response, body_failure, body_rejected=True)
        if completed:
            assert not validate_stream(raw, response, outcome, body_rejected=True)
        print(name, sdk["code"] or sdk["finish"], sdk["cause"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    args = parser.parse_args()
    main(args.node, args.dsh)

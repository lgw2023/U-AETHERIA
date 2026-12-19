"""Read evidence and settle through the one Store. No inference or credentials."""
import asyncio
from itertools import groupby
import json
import os
from pathlib import Path
import re
import stat

from .credential_binding import BINDING, GENERATION, messages_url
from .history import encode, turn_snapshot_live
from .identity import valid_id, new_id
from .legacy_reply import plan_review
from .schema_v2 import NATURAL_CHAT
from .wire import ProtocolError
from .text_authority import (HANDOFF_KEY, IDS, SOURCE, credential_account, credential_stamp, database_identity,
                             digest, private_bytes, valid_database)

SUFFIX_LIMITS = {"request.json": 64 * 1024, "response.json": 4096, "sse": 1024 * 1024,
                 "http-error": 64 * 1024}


def private_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("untrusted_evidence_directory")


def credible_generation(core, authority, route, *, offline):
    generation = authority["credential_generation"]
    account = authority["credential_account"]
    if account is None:
        return generation is None and (not offline or route["mode"] == "local_fixture") and BINDING not in os.environ
    if account != credential_account(core, route):
        return False
    stamp = credential_stamp(core, account)
    if offline:
        return bool(generation and generation == authority["credential_stamp"] == stamp)
    return generation == os.getenv(GENERATION) and authority["credential_stamp"] == stamp


def require(condition):
    if not condition:
        raise ValueError("invalid_stream_structure")


# These projections follow the locked public DeepSeekAdapter stream. See
# m0/tests/text_adapter_contract.py before changing SDK or witness semantics.
BLOCK_EVENTS = {"content_block_start", "content_block_delta", "content_block_stop"}
STREAM_EVENTS = BLOCK_EVENTS | {"message_start", "message_delta", "message_stop"}
USAGE_KEYS = {"input_tokens": "inputTokens", "output_tokens": "outputTokens",
              "cache_read_input_tokens": "cacheReadTokens", "cache_creation_input_tokens": "cacheWriteTokens"}
TRANSPORT_FAILURES = {"network_rejection": "connection_failed", "idle_timeout": "timeout"}
MAX_SAFE_INTEGER = (1 << 53) - 1


def object_value(value):
    require(isinstance(value, dict))
    return value


def string_value(value):
    require(isinstance(value, str))
    return value


def counter(value):
    require(type(value) in (int, float) and 0 <= value <= MAX_SAFE_INTEGER and int(value) == value)
    return int(value)


def update_usage(usage, raw):
    for key, value in object_value(raw).items():
        if key in USAGE_KEYS:
            usage[USAGE_KEYS[key]] = counter(value)


def sse_events(data):
    # eventsource-parser defers a final CR until it sees the next character.
    decoded = data.decode("utf-8-sig").removesuffix("\r")
    for frame in decoded.replace("\r\n", "\n").replace("\r", "\n").split("\n\n")[:-1]:
        fields = []
        event_type = None
        for line in frame.split("\n"):
            field, _, value = line.partition(":")
            if field == "event":
                event_type = value.removeprefix(" ") or None
            elif field == "data":
                fields.append(value.removeprefix(" "))
        if fields:
            event = object_value(json.loads("\n".join(fields)))
            kind = string_value(event["type"])
            require(event_type is None or kind == event_type)
            yield kind, event


def service_error(status, raw):
    try:
        detail = json.loads(raw or b"{}")["error"]
        kind, code, message = (value if isinstance(value, str) else ""
                               for value in (detail.get("type"), detail.get("code"), detail.get("message")))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        kind = code = message = ""
    if message in ("model_not_found", "model_unavailable", "Model Not Exist"):
        return "model_unavailable"
    if status in (401, 403) or kind in ("authentication_error", "permission_error"):
        return "authentication"
    description = " ".join((kind, code, message))
    if status == 402 or re.search(
        r"\binsufficient[\s_-]+(?:quota|balance|credits?)\b"
        r"|\b(?:quota|usage[\s_-]+limit)[\s_-]+(?:exceeded|exhausted|reached)\b"
        r"|\bexceed(?:ed|s)?[\s_-]+(?:(?:your|the)[\s_-]+)?(?:current[\s_-]+)?quota\b"
        r"|\b(?:balance|credits?)[\s_-]+(?:exhausted|depleted)\b"
        r"|\bout[\s_-]+of[\s_-]+(?:credits?|budget)\b", description, re.I | re.ASCII
    ):
        return "quota"
    if status == 429 or kind == "rate_limit_error":
        return "rate_limit"
    if (status in (400, 413) or kind == "invalid_request_error" or re.search(
        r"(?:^|[^a-z0-9])context[\s_-](?:length|window)[\s_-]"
        r"(?:exceed(?:ed|s)?|overflow(?:ed)?|limit[\s_-]exceeded)(?:$|[^a-z0-9])"
        r"|\b(?:maximum|max)(?:\s+(?:allowed|supported))?\s+context\s+(?:length|window)\b"
        r"|\b(?:request|prompt|input|messages?)\s+(?:is\s+|are\s+)?too\s+(?:large|long)"
        r"\s+for\s+(?:(?:this|the)\s+)?(?:model(?:'s)?\s+)?context(?:\s+window)?\b"
        r"|\b(?:input|prompt|request)\s+(?:is\s+)?too\s+(?:long|large)\s+for\s+(?:this|the)\s+model\b"
        r"|\b(?:input|prompt|request|messages?)\b.{0,40}"
        r"\b(?:exceed(?:s|ed)?|overflows?|is\s+larger\s+than)\b.{0,40}"
        r"\b(?:the\s+)?(?:model(?:'s)?\s+)?context(?:\s+(?:length|window))?\b",
        description, re.I | re.ASCII,
    )):
        return "unknown_service_error"
    if status is None or status >= 500 or kind in ("api_error", "overloaded_error"):
        return "server_error"
    return "unknown_service_error"


def expected_failure(outcome, cause, usage=None):
    return (outcome["kind"] == "error" and outcome["cause"] == cause
            and outcome["messages"] == [] and outcome["toolCalls"] == [] and outcome["usage"] == usage)


def validate_stream(raw, response, outcome, *, body_rejected=False):
    status = response["status"]
    if type(status) is not int or not 100 <= status <= 599:
        return False
    if not 200 <= status < 300:
        return not body_rejected and "sse" not in raw and expected_failure(outcome, service_error(status, raw.get("http-error")))
    if "sse" not in raw or "http-error" in raw:
        return False

    blocks = {}
    usage = {"inputTokens": 0, "outputTokens": 0}
    started = refused = stopped = False
    reason = None
    try:
        for kind, event in sse_events(raw["sse"]):
            if kind == "error":
                require(not stopped)
                return not body_rejected and expected_failure(outcome, service_error(None, json.dumps(event)))
            if kind not in STREAM_EVENTS:
                continue  # The pinned SDK ignores provider extension events.
            require(not stopped)
            if kind == "message_start":
                require(not started)
                message = object_value(event["message"])
                # The response's model is provider metadata (it can be an alias).
                # The requested model is checked against the authorized request.
                update_usage(usage, message["usage"])
                started = True
                continue
            require(started)
            if kind in BLOCK_EVENTS:
                index = counter(event["index"])
                if kind == "content_block_start":
                    require(index not in blocks and reason is None)
                    block = object_value(event["content_block"])
                    name = block["type"]
                    if name == "text":
                        chunks = [string_value(block["text"])]
                    elif name == "thinking":
                        string_value(block["thinking"])
                        if "signature" in block:
                            string_value(block["signature"])
                        chunks = []
                    else:
                        require(name == "tool_use" and string_value(block["id"]) and string_value(block["name"]))
                        object_value(block["input"])
                        chunks = []
                    blocks[index] = dict(block, chunks=chunks, closed=False)
                    continue
                block = blocks[index]
                require(not block["closed"])
                if kind == "content_block_stop":
                    block["closed"] = True
                    continue
                delta = object_value(event["delta"])
                name, delta_kind = block["type"], delta["type"]
                if name == "text":
                    require(delta_kind == "text_delta")
                    block["chunks"].append(string_value(delta["text"]))
                elif name == "tool_use":
                    require(delta_kind == "input_json_delta")
                    block["chunks"].append(string_value(delta["partial_json"]))
                else:
                    require(delta_kind in ("thinking_delta", "signature_delta"))
                    string_value(delta["thinking" if delta_kind == "thinking_delta" else "signature"])
            elif kind == "message_delta":
                stop = object_value(event["delta"]).get("stop_reason")
                if stop == "refusal":
                    refused = True
                elif stop is not None:
                    require(stop in ("end_turn", "stop_sequence", "max_tokens", "tool_use"))
                    reason = stop
                if "usage" in event:
                    update_usage(usage, event["usage"])
            else:
                require(refused or (reason is not None and all(b["closed"] for b in blocks.values())))
                stopped = True

        if body_rejected:
            return not stopped and expected_failure(outcome, "connection_failed")
        if not stopped:
            return outcome["cause"] in ("disconnected", "timeout") and expected_failure(outcome, outcome["cause"])
        usage["totalTokens"] = sum(usage.values())
        if refused:
            return expected_failure(outcome, "unknown_service_error", usage)
        if not blocks and reason in ("end_turn", "stop_sequence"):
            return expected_failure(outcome, "unknown_service_error")
        tools = []
        if reason != "max_tokens":
            for block in blocks.values():
                if block["type"] != "tool_use":
                    continue
                chunks = "".join(block["chunks"])
                arguments = object_value(json.loads(chunks)) if chunks else block["input"]
                if block["closed"] and block["name"] == "spike_effect" and valid_id(block["id"]):
                    if block["id"] not in {item[0] for item in tools} and len(tools) < 8:
                        tools.append((block["id"], arguments))
    except (ValueError, KeyError, TypeError, RecursionError):
        return not body_rejected and expected_failure(outcome, "unknown_service_error")

    answer = "".join("".join(block["chunks"]) for block in blocks.values() if block["type"] == "text")
    messages, calls = outcome["messages"], outcome["toolCalls"]
    if outcome["usage"] != usage:
        return False
    if reason in ("end_turn", "stop_sequence") and answer:
        return (outcome["kind"] == "completed" and outcome["cause"] is None and calls == [] and len(messages) == 1
                and messages[0]["text"] == answer and valid_id(messages[0]["messageId"]))
    if reason == "tool_use":
        return (outcome["kind"] == "error" and outcome["cause"] == "connection_failed" and messages == []
                and [(x["callId"], json.loads(x["arguments"])) for x in calls] == tools
                and all(x["name"] == "spike_effect" and x["receipt"].get("state") == "unknown"
                        and x["receipt"].get("outcome") == "failed" and x["receipt"].get("result") == "UNKNOWN_TOOL"
                        and x["receipt"].get("source") == "text-worker-journal" for x in calls))
    return expected_failure(outcome, "unknown_service_error", usage)


def verify(core, row, *, offline=False):
    op, session = row["operation"], row["session"]
    if not re.fullmatch(r"m0-[0-9a-f]{32}",session):
        return None
    try:
        scope, metadata = core.store.context_for_turn(op)
        authority = metadata.pop(HANDOFF_KEY)
        route = core.store.live_route(op)
        if (not core.live or not valid_database(core) or route is None
                or authority["route_revision"] != core.live.revision
                or authority["settings_generation"] != core.settings.revision(core.live)
                or authority["manifest"] != digest(encode(metadata)) or authority["scope"] != scope._asdict()
                or authority["grant"] != core.live.grant or route != core.live.snapshot()
                or authority["database"] != database_identity(core.config.state/"core.sqlite")
                or authority["url"] != messages_url(route["endpoint"]) or authority["budget"] != route["max_calls"]
                or not credible_generation(core, authority, route, offline=offline)
                or authority["operation"] != op or
                tuple(authority[k] for k in IDS) != (session, row["message"], row["turn"], row["attempt"])):
            return None
        root = core.live.runtime_root(core.config.state)
        for directory in (root.parent, root, root / "witness"):
            private_directory(directory)
        marker = root / "witness" / f"proof-{session}.json"
        proof = json.loads(private_bytes(marker, 128*1024))
        if proof["version"] != 1 or proof["executor"] != SOURCE or proof["authority"] != authority:
            return None
        files, outcome = proof["files"], proof["outcome"]
        if (not {"request.json"} <= files.keys() <= SUFFIX_LIMITS.keys()
                or authority["request"] != files["request.json"]
                or tuple(outcome[k] for k in IDS) != tuple(authority[k] for k in IDS)
                or outcome["state"] != "known" or outcome["userSeq"] != 2):
            return None
        raw = {}
        for suffix, expected in files.items():
            raw[suffix] = private_bytes(root/"witness"/f"{session}.{suffix}", SUFFIX_LIMITS[suffix])
            if expected != dict(bytes=len(raw[suffix]),sha256=digest(raw[suffix])):
                return None
        sent = json.loads(raw["request.json"])
        if sent["model"] != route["model"] or sent["max_tokens"] != route["max_output_tokens"]:
            return None
        if "transport_failure" in proof:
            cause = TRANSPORT_FAILURES.get(proof["transport_failure"])
            if (cause and proof["response"] is None and raw.keys() == {"request.json"}
                    and "body_rejected" not in proof and expected_failure(outcome, cause)):
                for suffix in SUFFIX_LIMITS.keys() - raw.keys():
                    if os.path.lexists(root / "witness" / f"{session}.{suffix}"):
                        return None
                return outcome, sent
            return None
        response = json.loads(raw["response.json"])
        if (response != proof["response"] or (response["request_id"] is not None
                and (not isinstance(response["request_id"],str) or not 0 < len(response["request_id"]) <= 1024))):
            return None
        if "body_rejected" in proof and proof["body_rejected"] is not True:
            return None
        if (all(isinstance(message.get("text"), str) and len(message["text"]) <= 8000
                for message in outcome["messages"])
                and validate_stream(raw, response, outcome, body_rejected=proof.get("body_rejected", False))):
            return outcome, sent
    except (OSError, ValueError, ProtocolError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return None


def reviewed_terminal(outcome, sent):
    """Project verified provider evidence, without modifying the witness.

    Use the exact admitted request on both hot completion and cold recovery.
    Do not rebuild a possibly different conversation after the request.
    """
    if outcome["kind"] != "completed":
        return outcome
    context, current = sent["messages"][0]["content"]
    archive = json.loads(context["text"].split("\nAETHERIA_HISTORY_V1 ", 1)[1])
    review = plan_review(current["text"], archive)
    if not review:
        return outcome
    # validate_stream requires exactly one matching provider message.
    message, = outcome["messages"]
    projection = review.project(message["text"])
    checked = projection.text
    if checked == message["text"]:
        return outcome
    # A local rendering must not reuse the provider's native message ID.
    # An envelope is not speech. A receipt describes only its spoken
    # fields. Malformed frames and non-speech decisions remain unknown.
    prefix = ("review-short-" if projection.shortened else
              "review-intact-" if projection.intact else "review-")
    return {**outcome, "messages": [{"messageId": prefix + new_id(), "text": checked}]}


def settle_text(core, row, *, offline=False):
    if (verified := verify(core, row, offline=offline)) is None:
        return False
    store, op = core.store, row["operation"]
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        bound = store.native_turn(op)
        snapshot = store.context_for_turn(op)
        if bound["state"] not in ("running", "unknown") or not valid_database(core) or snapshot is None:
            return False
        if not turn_snapshot_live(store, *snapshot, recipient=core.effective_recipient):
            core.discard_context_turn(op, join=True)
            return True
        try:
            # The admission and immutable route must agree, including on cold
            # replay. Never infer the protocol from the assistant's prose.
            natural = snapshot[1].get("reply_protocol") == NATURAL_CHAT
            if natural != (store.live_route(op).get("reply_schema") == NATURAL_CHAT):
                return False
            outcome = verified[0] if natural else reviewed_terminal(*verified)
        except (KeyError, ValueError, TypeError, AttributeError, IndexError, RecursionError):
            # An unusable archive cannot authorize an unchecked answer.
            return False
        for call in outcome["toolCalls"]:
            store.tool(op, call["callId"], name=call["name"], arguments=call["arguments"],
                       native_seq=call["eventSeq"], source="core", join=True)
            store.receipt(op, call["callId"], call["receipt"], text_worker=True, join=True)
        core.settle(op, outcome, source="core", join=True)
    return True


async def read_dsh(core, session, targets):
    if not re.fullmatch(r"m0-[0-9a-f]{32}",session):
        return []
    session_root = core.live.runtime_root(core.config.state)/"dsh"/"sessions"
    if not session_root.is_dir() or session_root.is_symlink() or session_root.parent.is_symlink():
        return []
    reader = Path(__file__).with_name("text_dsh_read.mjs")
    proc = await asyncio.create_subprocess_exec(
        core.config.node, str(reader), core.config.dsh, env={"PATH":"/usr/bin:/bin","HOME":str(core.config.state)},
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        output, _ = await asyncio.wait_for(proc.communicate(json.dumps(
            dict(root=str(session_root), session=session, targets=targets)).encode()), 10)
        if proc.returncode or len(output) > 128 * 1024:
            return []
        result = json.loads(output)
    except (OSError, ValueError, TimeoutError):
        return []
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if not isinstance(result,list) or len(result) > len(targets):
        return []
    return result


async def reconcile_formats(core, session_filter=None, *, offline=False):
    records = []
    rows = [row for row in core.store.reconciliation_targets(session_filter)
            if (core.store.live_route(row["operation"]) or {}).get("grant") == core.live.grant]
    for session, group in groupby(rows, key=lambda row: row["session"]):
        core.check_text_database()
        legacy = []
        for row in group:
            op = row["operation"]
            snapshot = core.store.context_for_turn(op)
            if row["state"] == "unknown" and core.store.context_reset(op):
                core.discard_context_turn(op)
                records.append([op,"core","cancelled"])
            elif snapshot and (HANDOFF_KEY in snapshot[1] or snapshot[1].get("execution_source") == SOURCE):
                settled = row["state"] == "unknown" and settle_text(core, row, offline=offline)
                records.append([op,"B",core.store.native_turn(op)["state"] if settled else row["state"]])
            else:
                legacy.append(row)
        for offset in range(0,len(legacy),24):
            batch = legacy[offset:offset+24]
            targets = [dict(messageId=row["message"],turn=row["turn"],attemptId=row["attempt"],
                            terminal=row["state"]=="unknown") for row in batch]
            results = await read_dsh(core, session, targets)
            core.check_text_database()
            for row, evidence in zip(batch, results):
                if not isinstance(evidence, dict):
                    continue
                current = core.store.native_turn(row["operation"])
                if (evidence.get("messageId") == row["message"] and type(evidence.get("turn")) is int
                        and (current["session"],current["message"],current["attempt"],current["state"])
                        == (session,row["message"],row["attempt"],row["state"])
                        and row["turn"] in (None,evidence["turn"])):
                    core.apply_evidence(row,evidence["turn"],evidence)
                    records.append([row["operation"],"DSH",core.store.native_turn(row["operation"])["state"]])
    return records

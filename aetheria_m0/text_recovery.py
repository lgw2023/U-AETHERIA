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
from .identity import valid_id
from .wire import ProtocolError
from .text_authority import (HANDOFF_KEY, IDS, SOURCE, credential_account, credential_stamp, database_identity,
                             digest, private_bytes, valid_database)

SUFFIX_LIMITS = {"request.json": 64 * 1024, "response.json": 4096, "sse": 1024 * 1024,
                 "http-error": 64 * 1024}
REQUIRED_FILES = {"request.json", "response.json"}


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


def service_error(status, raw):
    try:
        detail = json.loads(raw or b"{}")["error"]
        kind, message = detail.get("type"), detail.get("message")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        kind = message = None
    if message in ("model_not_found", "model_unavailable", "Model Not Exist"):
        return "model_unavailable"
    if status in (401, 403) or kind in ("authentication_error", "permission_error"):
        return "authentication"
    if status == 402 or kind in ("quota_exceeded", "insufficient_quota", "insufficient_balance"):
        return "quota"
    if status == 429 or kind == "rate_limit_error":
        return "rate_limit"
    if status is not None and status >= 500 or kind in ("api_error", "overloaded_error"):
        return "server_error"
    return "unknown_service_error" if status is not None else "server_error"


def validate_stream(raw, response, outcome, model):
    status = response["status"]
    if type(status) is not int or not 100 <= status <= 599:
        return False
    if outcome["kind"] == "aborted":
        return False  # Cancellation is adjudicated by the durable Core path.
    data = raw.get("sse")
    if not 200 <= status < 300:
        return (data is None and outcome["kind"] == "error"
                and outcome["cause"] == service_error(status, raw.get("http-error"))
                and not outcome["messages"] and not outcome["toolCalls"] and outcome["usage"] is None)
    if data is None or "http-error" in raw:
        return False
    opened, blocks = {}, {}
    answer, tools, usage = [], [], {"input_tokens":0,"output_tokens":0}
    started, stopped, stop = False, False, None
    malformed = False
    stream_error = None
    try:
        # SSE is over original UTF-8 bytes. CRLF is normalized only for reading.
        decoded = data.decode("utf-8").replace("\r\n","\n")
        for raw in decoded.split("\n\n")[:-1]:
            fields = [line[5:].removeprefix(" ") for line in raw.split("\n") if line.startswith("data:")]
            if not fields:
                continue
            item = json.loads("\n".join(fields))
            kind = item["type"]
            if kind == "ping":
                continue
            require(not stopped)
            if kind == "message_start":
                require(not started)
                started = True
                msg = item["message"]
                require(msg["id"] and msg["model"] == model)
                usage.update(msg.get("usage", {}))
            elif kind == "content_block_start":
                i, block = item["index"], item["content_block"]
                require(started and stop is None and i not in blocks)
                name = block["type"]
                require(name in ("text", "thinking", "tool_use"))
                opened[i] = blocks[i] = dict(block, chunks=[])
                if name == "text":
                    answer.append(block.get("text", ""))
            elif kind == "content_block_delta":
                block, delta = opened[item["index"]], item["delta"]
                delta_kind = delta["type"]
                if block["type"] == "text":
                    require(delta_kind == "text_delta")
                    answer.append(delta["text"])
                elif block["type"] == "tool_use":
                    require(delta_kind == "input_json_delta")
                    block["chunks"].append(delta["partial_json"])
                else:
                    require(delta_kind in ("thinking_delta","signature_delta"))
            elif kind == "content_block_stop":
                block = opened.pop(item["index"])
                if block["type"] == "tool_use" and block["name"] == "spike_effect":
                    args = "".join(block["chunks"])
                    parsed = json.loads(args) if args else block["input"]
                    if valid_id(block["id"]) and block["id"] not in {t[0] for t in tools} and len(tools) < 8:
                        tools.append((block["id"], parsed))
            elif kind == "message_delta":
                require(started and not opened)
                stop = item.get("delta",{}).get("stop_reason") or stop
                usage.update(item.get("usage",{}))
            elif kind == "message_stop":
                require(started and not opened and stop is not None)
                stopped = True
            elif kind == "error":
                stream_error = service_error(None, json.dumps(item))
                break
            else:
                raise ValueError("unsupported_event")
    except (ValueError, KeyError, TypeError, AssertionError):
        malformed = True

    kind, cause, messages, calls = (outcome[k] for k in ("kind","cause","messages","toolCalls"))
    if stream_error is not None:
        return kind == "error" and cause == stream_error and not messages and not calls
    if not stopped or malformed:
        # A response ending by EOF can prove a disconnection only when the
        # adapter observed EOF. A missing file or digest mismatch never enters here.
        return (kind == "error" and not messages and not calls and
                (cause == "unknown_service_error" if malformed else cause in ("disconnected","timeout")))
    expected = {to:usage[key] for key,to in (("input_tokens","inputTokens"),("output_tokens","outputTokens"),
               ("cache_read_input_tokens","cacheReadTokens"),("cache_creation_input_tokens","cacheWriteTokens"))
                if key in usage}
    expected["totalTokens"] = sum(expected.values())
    if outcome["usage"] != expected and not (not blocks and outcome["usage"] is None):
        return False
    if stop in ("end_turn","stop_sequence") and "".join(answer):
        return (kind == "completed" and cause is None and not calls and len(messages)==1 and
                messages[0]["text"] == "".join(answer) and valid_id(messages[0]["messageId"]))
    if kind != "error" or messages:
        return False
    if stop == "tool_use":
        return cause == "connection_failed" and [(x["callId"],json.loads(x["arguments"])) for x in calls] == tools and all(
            x["name"] == "spike_effect" and x["receipt"].get("state") == "unknown"
            and x["receipt"].get("outcome") == "failed" and x["receipt"].get("result") == "UNKNOWN_TOOL"
            and x["receipt"].get("source") == "text-worker-journal" for x in calls)
    return not calls and cause == "unknown_service_error"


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
                tuple(authority[k] for k in IDS) != (session,row["message"],row["turn"],row["attempt"])
                or not turn_snapshot_live(core.store, scope, metadata, recipient=core.effective_recipient)):
            return None
        root = core.live.runtime_root(core.config.state)
        for directory in (root.parent, root, root / "witness"):
            private_directory(directory)
        marker = root / "witness" / f"proof-{session}.json"
        proof = json.loads(private_bytes(marker, 128*1024))
        if proof["version"] != 1 or proof["executor"] != SOURCE or proof["authority"] != authority:
            return None
        files, outcome = proof["files"], proof["outcome"]
        if (not REQUIRED_FILES <= files.keys() <= SUFFIX_LIMITS.keys()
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
        response = json.loads(raw["response.json"])
        if (response != proof["response"] or (response["request_id"] is not None
                and (not isinstance(response["request_id"],str) or not 0 < len(response["request_id"]) <= 1024))
                or sent["model"] != route["model"] or sent["max_tokens"] != route["max_output_tokens"]):
            return None
        if (all(isinstance(message.get("text"), str) and len(message["text"]) <= 8000
                for message in outcome["messages"])
                and validate_stream(raw, response, outcome, route["model"])):
            return outcome
    except (OSError, ValueError, ProtocolError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return None


def settle_text(core, row, *, offline=False):
    if (outcome := verify(core, row, offline=offline)) is None:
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

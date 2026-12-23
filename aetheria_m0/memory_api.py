"""Single-request HTTPS transport for explicitly authorized full-message discovery."""
import asyncio
import http.client
import io
import json
import os
from pathlib import Path
import re
import ssl
from urllib.parse import urlsplit

from .model_policy import permitted
from .identity import Rejected
from .gateway_transport import current_transport

from .discovery_credentials import CONFIG, PROVIDERS, managed_mode, managed_record, model_for, read_config
from .discovery_credentials import target, valid_key

REPLY_LIMIT = 128 * 1024
_managed = None
_scope = None


def configure_handoff(scope, credential):
    global _scope, _managed
    _scope, _managed = scope, credential


def configured(state):
    if managed_mode(state):
        row = managed_record(state, _scope or {})
        return {**row["target"], "model": row["model"], "managed_revision": row["revision"],
                "managed_generation": row["generation"], "max_tokens": PROVIDERS[row["target"]["provider"]][3]}, row["state"]
    cfg = read_config(Path(state) / CONFIG)
    if cfg is None:
        provider = next((p for p, (_, ref, _, _) in PROVIDERS.items() if os.environ.get(ref)), None)
        if provider is None:
            return None, "unconfigured"
        cfg = {"provider": provider}
    if set(cfg) - {"provider", "model"}:
        raise ValueError("invalid discovery configuration")
    provider = cfg["provider"]
    if "model" in cfg and cfg["model"] is None:
        raise ValueError("invalid discovery model")
    return dict(**target({}, provider), model=model_for(provider, cfg.get("model")), max_tokens=PROVIDERS[provider][3]), "environment"


def key_for(plan):
    if "managed_revision" in plan:
        identity = target({k: plan[k] for k in ("owner_id", "host_id")}, plan["provider"])
        if (_managed and _managed["target"] == identity and _managed["revision"] == plan["managed_revision"]
                and _managed["generation"] == plan["managed_generation"] and valid_key(_managed["key"])):
            return _managed["key"]
        raise Rejected("memory_api_unconfigured")
    key = os.environ.get(plan["credential_ref"], "")
    if not key:
        raise Rejected("memory_api_unconfigured")
    return key


def status(state, scope):
    return inspect_configuration(state, scope)[0]


def inspect_configuration(state, scope):
    """Report locally readable configuration and its binding from the same read."""
    managed = managed_mode(state)
    result = {**scope, "source": "keychain" if managed else "environment",
              "credential_state": "unconfigured", "recipient": None}
    binding = None
    try:
        plan, phase = configured(state)
        if plan is None:
            return result, binding
        result["recipient"] = {k: plan[k] for k in ("provider", "model", "messages_url", "credential_ref")}
        if managed and phase != "present":
            result["credential_state"] = phase
        else:
            key_for(plan)
            result["credential_state"] = "ready"
            binding = plan
    except Rejected:
        result["credential_state"] = "missing"
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        result["credential_state"] = "invalid"
    return result, binding


def binding(state):
    """Select only an official recipient, with credentials scoped to that source."""
    try:
        plan, phase = configured(state)
        if plan is None or phase not in ("environment", "present"):
            raise Rejected("memory_api_unconfigured")
        key_for(plan)
        return plan
    except (OSError, TypeError, ValueError, KeyError, RecursionError):
        raise Rejected("memory_api_unconfigured") from None


REVIEW_EFFORT = "low"


def payload(plan, instruction, source):
    # V3 requires Messages streaming through ModelGateway, never this JSON transport.
    from .memory_extraction_v3 import SCHEMA
    if not permitted(plan) or plan.get("discovery_rules") == SCHEMA:
        raise Rejected("authorization_changed")
    messages = [{"role": "system", "content": instruction}, {"role": "user", "content": source}]
    if plan["provider"] == "openai":
        return dict(model=plan["model"], input=messages, store=False,
                    reasoning={"effort": REVIEW_EFFORT},
                    text={"format": {"type": "json_object"}}, max_output_tokens=plan["max_tokens"])
    return dict(model=plan["model"], messages=messages, stream=False, temperature=0,
                max_tokens=plan["max_tokens"], enable_thinking=True, response_format={"type": "json_object"})


def result_text(provider, data):
    if provider == "openai":
        if data["status"] != "completed":
            raise ValueError
        messages = [item for item in data["output"] if item["type"] != "reasoning"]
        message, = messages
        part, = message["content"]
        if message["type"] != "message" or message["role"] != "assistant" or part["type"] != "output_text":
            raise ValueError
        content = part["text"]
    else:
        choice, = data["choices"]
        message = choice["message"]
        if choice["finish_reason"] != "stop" or message["role"] != "assistant" or message.get("tool_calls"):
            raise ValueError
        content = message["content"]
    if not isinstance(content, str):
        raise ValueError
    return content


class BufferedReply:
    """Present one bounded, close-delimited TLS exchange to the stdlib HTTP parser."""
    def __init__(self, raw):
        self.raw = raw

    def makefile(self, mode):
        return io.BytesIO(self.raw)


async def infer(plan, instruction, source, before_send):
    transport = current_transport.get()
    key = key_for(plan)
    if not re.fullmatch(r"[!-~]+", key):
        raise Rejected("memory_api_unconfigured")
    url = urlsplit(plan["messages_url"])
    body = json.dumps(payload(plan, instruction, source), ensure_ascii=False).encode()
    try:
        async with asyncio.timeout(120):
            if transport:
                def admit():
                    if key_for(plan) != key:
                        raise Rejected("authorization_changed")
                    before_send()
                raw = await transport.post(plan["messages_url"], plan, {"Authorization": f"Bearer {key}"},
                                           body, admit, REPLY_LIMIT)
            else:
                reader, writer = await asyncio.open_connection(url.hostname, 443, ssl=ssl.create_default_context())
                try:
                    headers = (f"POST {url.path} HTTP/1.1\r\nHost: {url.hostname}\r\nAuthorization: Bearer {key}\r\n"
                               f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n")
                    # No await between the final SQLite permission check and the write.
                    before_send()
                    writer.write(headers.encode("ascii") + body)
                    await writer.drain()
                    raw = bytearray()
                    while chunk := await reader.read(16384):
                        raw.extend(chunk)
                        if len(raw) > REPLY_LIMIT:
                            raise ValueError
                    with http.client.HTTPResponse(BufferedReply(raw)) as reply:
                        reply.begin()
                        if reply.status != 200:
                            raise Rejected("memory_api_unavailable")
                        raw = reply.read()
                finally:
                    writer.close()
            data = json.loads(raw)
            if data.get("model") != plan["model"]:
                raise ValueError
            if plan["provider"] == "openai":
                if (data.get("store") is not False
                        or data.get("reasoning", {}).get("effort") != REVIEW_EFFORT):
                    raise ValueError
            return result_text(plan["provider"], data)
    except TimeoutError:
        raise Rejected("memory_api_timeout") from None
    except OSError:
        raise Rejected("memory_api_unavailable") from None
    except (EOFError, asyncio.LimitOverrunError, http.client.HTTPException, UnicodeError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise Rejected("memory_api_invalid_output") from None

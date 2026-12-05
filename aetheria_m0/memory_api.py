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

from .full_message_claim import PURPOSE
from .identity import Rejected

PROVIDERS = {
    "dashscope": ("https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
                  "huawei_dashscope", "deepseek-v4.1-flash", 4096),
    "openai": ("https://api.openai.com/v1/responses", "OPENAI_API_KEY", "gpt-6.2-sol", 4096),
}
REPLY_LIMIT = 128 * 1024


def binding(state):
    """The configuration selects a provider and model, never a credential destination."""
    try:
        path = Path(state) / "memory-api.json"
        if path.exists():
            with path.open("rb") as stream:
                raw = stream.read(4097)
            if len(raw) > 4096:
                raise ValueError
            cfg = json.loads(raw)
            if not isinstance(cfg, dict) or set(cfg) - {"provider", "model"}:
                raise ValueError
            provider = cfg["provider"]
        else:
            cfg = {}
            provider = next((p for p, (_, ref, _, _) in PROVIDERS.items() if os.environ.get(ref)), "dashscope")
        url, ref, default, limit = PROVIDERS[provider]
        model = cfg.get("model", default)
        if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,95}", model):
            raise ValueError
        if not os.environ.get(ref):
            raise Rejected("memory_api_unconfigured")
        return dict(purpose=PURPOSE, provider=provider, model=model, messages_url=url,
                    credential_ref=ref, max_tokens=limit)
    except (OSError, TypeError, ValueError, KeyError):
        raise Rejected("memory_api_unconfigured") from None


def payload(plan, instruction, source):
    messages = [{"role": "system", "content": instruction}, {"role": "user", "content": source}]
    if plan["provider"] == "openai":
        return dict(model=plan["model"], input=messages, store=False, reasoning={"effort": "high"},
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
    url = urlsplit(plan["messages_url"])
    body = json.dumps(payload(plan, instruction, source), ensure_ascii=False).encode()
    try:
        async with asyncio.timeout(120):
            reader, writer = await asyncio.open_connection(url.hostname, 443, ssl=ssl.create_default_context())
            try:
                key = os.environ.get(plan["credential_ref"], "")
                if not re.fullmatch(r"[!-~]+", key):
                    raise Rejected("memory_api_unconfigured")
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
                    return result_text(plan["provider"], json.loads(reply.read()))
            finally:
                writer.close()
    except TimeoutError:
        raise Rejected("memory_api_timeout") from None
    except OSError:
        raise Rejected("memory_api_unavailable") from None
    except (http.client.HTTPException, UnicodeError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise Rejected("memory_api_invalid_output") from None

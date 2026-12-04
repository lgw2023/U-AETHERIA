"""Core-owned, one-shot llama.cpp process for authorized complete-message discovery."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading

# The same file serves as a minimal stdin-lease supervisor when run by absolute path.
if __name__ != "__main__":
    from .identity import Rejected


_CONFIG = "local-memory-model.json"
_KEYS = {"runtime_path", "runtime_sha256", "model_path", "model_sha256", "model"}
_MAX_REPLY = 64 * 1024
_START_SECONDS = 120
_INFER_SECONDS = 120


def binding(state):
    """Describe local assets cheaply, including filesystem revisions for re-review."""
    try:
        with (Path(state) / _CONFIG).open("rb") as stream:
            encoded = stream.read(8193)
    except FileNotFoundError:
        raise Rejected("local_model_unconfigured") from None
    except OSError:
        raise Rejected("local_model_unavailable") from None
    try:
        if len(encoded) > 8192:
            raise ValueError
        spec = json.loads(encoded)
        if not isinstance(spec, dict) or set(spec) != _KEYS:
            raise ValueError
        if not isinstance(spec["model"], str) or not re.fullmatch(r"[\w][\w. /-]{0,95}", spec["model"]):
            raise ValueError
        revisions = []
        for kind in ("runtime", "model"):
            path = Path(spec[kind + "_path"])
            checksum = spec[kind + "_sha256"]
            if not path.is_absolute() or not re.fullmatch("[0-9a-f]{64}", checksum):
                raise ValueError
            path = path.resolve(strict=True)
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or not info.st_size:
                raise ValueError
            if kind == "model" and (path.suffix.lower() != ".gguf"
                                    or re.search(r"-\d{5}-of-\d{5}\.gguf$", path.name, re.I)):
                raise ValueError
            if not os.access(path, os.X_OK if kind == "runtime" else os.R_OK):
                raise ValueError
            spec[kind + "_path"] = str(path)
            revisions.append([info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns])
        revision = hashlib.sha256(json.dumps(revisions).encode()).hexdigest()
        return {**spec, "purpose": "local_full_message", "provider": "llama.cpp",
                "messages_url": "unix:private/llama-server", "local_revision": revision, "max_tokens": 512}
    except (KeyError, OSError, TypeError, ValueError, RuntimeError):
        raise Rejected("local_model_unavailable") from None


def _verify_files(expected, stop):
    try:
        for kind in ("runtime", "model"):
            with open(expected[kind + "_path"], "rb") as stream:
                if kind == "model" and stream.read(4) != b"GGUF":
                    raise Rejected("local_model_unavailable")
                stream.seek(0)
                checksum = hashlib.sha256()
                while not stop.is_set():
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    checksum.update(chunk)
                else:
                    return
                if checksum.hexdigest() != expected[kind + "_sha256"]:
                    raise Rejected("local_model_changed")
    except OSError:
        raise Rejected("local_model_unavailable") from None


def _check_binding(state, expected):
    if any(expected.get(key) != value for key, value in binding(state).items()):
        raise Rejected("local_model_changed")


def _supervise(arguments):
    """Closing Core's stdin pipe (including a hard Core exit) retires the model."""
    child = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        print(child.pid, flush=True)
        while child.poll() is None:
            readable, _, _ = select.select([sys.stdin], [], [], 0.1)
            if readable and not os.read(sys.stdin.fileno(), 1):
                break
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        # Normal exits also remove this directory in the caller. On Core death the
        # private socket and its directory would otherwise survive indefinitely.
        sock = Path(arguments[arguments.index("--host") + 1])
        if sock.parent.resolve() == Path.cwd() and sock.name == "model.sock":
            shutil.rmtree(sock.parent, ignore_errors=True)
    return child.returncode


async def _retire(process):
    process.stdin.close()
    try:
        await asyncio.wait_for(process.wait(), 4)
    except TimeoutError:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()


def _peer_pid(writer):
    endpoint = writer.get_extra_info("socket")
    if sys.platform == "darwin":
        # Darwin <sys/un.h>: SOL_LOCAL / LOCAL_PEERPID.
        return endpoint.getsockopt(0, 2)
    if hasattr(socket, "SO_PEERCRED"):
        creds = endpoint.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", creds)[0]
    raise Rejected("local_model_unavailable")


async def _request(sock, pid, route, body=b"", before_send=None):
    reader, writer = await asyncio.open_unix_connection(sock, limit=8192)
    try:
        if _peer_pid(writer) != pid:
            raise Rejected("local_model_changed")
        method = "POST" if before_send is not None else "GET"
        header = (f"{method} {route} HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n"
                  f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode("ascii")
        if before_send is not None:
            before_send()
        writer.write(header + body)
        await writer.drain()
        headers = (await reader.readuntil(b"\r\n\r\n")).split(b"\r\n")
        status = int(headers[0].split()[1])
        if status != 200:
            return status, b""
        content_length = next((int(line.partition(b":")[2].strip()) for line in headers[1:]
                               if line.lower().startswith(b"content-length:")), None)
        if content_length is None:
            # HTTP/1.0 also permits a close-delimited response.
            data = bytearray()
            while len(data) <= _MAX_REPLY:
                chunk = await reader.read(min(8192, _MAX_REPLY + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) > _MAX_REPLY:
                raise ValueError
            return status, bytes(data)
        if not 0 <= content_length <= _MAX_REPLY:
            raise ValueError
        return status, await reader.readexactly(content_length)
    finally:
        writer.close()


async def infer(state, expected, instruction, text, before_send, *, on_runtime=None):
    """Send once, after binding verification and caller's synchronous admission."""
    _check_binding(state, expected)
    stop = threading.Event()
    try:
        await asyncio.to_thread(_verify_files, expected, stop)
    finally:
        stop.set()
    _check_binding(state, expected)
    payload = json.dumps({
        "model": expected["model"], "messages": [{"role": "system", "content": instruction},
                                                  {"role": "user", "content": text}],
        "temperature": 0, "max_tokens": expected["max_tokens"], "stream": False,
        "response_format": {"type": "json_object"},
    }, ensure_ascii=False).encode("utf-8")

    def admit():
        _check_binding(state, expected)
        before_send()

    temp_root = "/tmp" if Path("/tmp").is_dir() else tempfile.gettempdir()
    with tempfile.TemporaryDirectory(prefix="ua-lm-", dir=temp_root, ignore_cleanup_errors=True) as directory:
        sock = str(Path(directory) / "model.sock")
        arguments = [expected["runtime_path"], "--model", expected["model_path"], "--host", sock,
                     "--alias", expected["model"], "--offline", "--no-webui", "--parallel", "1",
                     "--ctx-size", "8192"]
        environment = {"PATH": os.defpath, "HOME": directory, "TMPDIR": directory, "HF_HUB_OFFLINE": "1"}
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-S", str(Path(__file__).resolve()), *arguments,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=True, cwd=directory, env=environment)
        try:
            async with asyncio.timeout(_START_SECONDS):
                line = await process.stdout.readline()
                if not line.strip().isdigit():
                    raise Rejected("local_model_unavailable")
                pid = int(line)
                if on_runtime:
                    on_runtime(pid)
                while process.returncode is None:
                    try:
                        status, data = await _request(sock, pid, "/health")
                    except (FileNotFoundError, ConnectionRefusedError):
                        status = 503
                    if status == 200 and json.loads(data).get("status") == "ok":
                        break
                    if status != 503:
                        raise Rejected("local_model_unavailable")
                    await asyncio.sleep(0.05)
                else:
                    raise Rejected("local_model_unavailable")
            async with asyncio.timeout(_INFER_SECONDS):
                status, data = await _request(sock, pid, "/v1/chat/completions", payload, admit)
            if status != 200:
                raise Rejected("local_model_unavailable")
            choices = json.loads(data.decode("utf-8"))["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError
            choice = choices[0]
            message = choice["message"]
            if (choice.get("finish_reason") != "stop" or message.get("role") != "assistant"
                    or message.get("tool_calls") or not isinstance(message.get("content"), str)):
                raise ValueError
            return message["content"]
        except TimeoutError:
            raise Rejected("local_model_timeout") from None
        except OSError:
            raise Rejected("local_model_unavailable") from None
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, AttributeError, IndexError,
                KeyError, TypeError, ValueError):
            raise Rejected("local_model_invalid_output") from None
        finally:
            await _retire(process)


if __name__ == "__main__":
    raise SystemExit(_supervise(sys.argv[1:]))

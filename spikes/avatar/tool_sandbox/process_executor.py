"""Ephemeral child-process tool sandbox with out-of-band Host authorization."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import errno
import hashlib
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

from .json_strict import DEFAULT_MAX_BYTES, StrictJSONError, decode_strict_json, encode_strict_json
from .manifest import (
    MAX_TOOL_TIMEOUT_S,
    ManifestError,
    ManifestPluginBinding,
    RegisteredTool,
    load_pinned_manifest,
    valid_identifier,
    valid_permission,
)
from .receipt_store import BoundedReceiptStore, ReceiptStoreError, ToolReceipt

_WORKER_SCRIPT = Path(__file__).with_name("process_worker.py").resolve()
_SCOPE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class ToolSandboxError(RuntimeError):
    """Fail-closed error emitted before or during tool execution."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class HostAuthorization:
    """Out-of-band authorization bound by Host, never parsed from wire JSON."""

    owner_id: str
    character_id: str
    granted_permissions: frozenset[str]
    lease_expires_at_ms: int | None = None

    def validate(self, *, now_ms: int | None = None) -> None:
        if not isinstance(self.owner_id, str) or not _SCOPE_ID_RE.fullmatch(self.owner_id):
            raise ToolSandboxError("INVALID_AUTHORIZATION", "Invalid owner_id.")
        if not isinstance(self.character_id, str) or not _SCOPE_ID_RE.fullmatch(self.character_id):
            raise ToolSandboxError("INVALID_AUTHORIZATION", "Invalid character_id.")
        if not isinstance(self.granted_permissions, frozenset) or not all(
            valid_permission(p) for p in self.granted_permissions
        ):
            raise ToolSandboxError("INVALID_AUTHORIZATION", "Invalid granted_permissions.")
        if self.lease_expires_at_ms is not None:
            if isinstance(self.lease_expires_at_ms, bool) or not isinstance(self.lease_expires_at_ms, int):
                raise ToolSandboxError("INVALID_AUTHORIZATION", "Invalid lease_expires_at_ms.")
            current = int(time.time() * 1000) if now_ms is None else now_ms
            if current >= self.lease_expires_at_ms:
                raise ToolSandboxError("LEASE_EXPIRED", "Tool authorization lease has expired.")


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except PermissionError:
        if sys.platform != "darwin":
            raise
        # Darwin can report EPERM while the last killed member is exiting.
        # Only ESRCH confirms disappearance. Never re-signal a reused group.
        for _ in range(20):
            time.sleep(0.005)
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return
            except PermissionError:
                continue
            break
        raise


def _reap_process_group(proc: subprocess.Popen[bytes], *, grace_s: float = 0.15) -> None:
    pgid = proc.pid
    if proc.poll() is None:
        try:
            os.killpg(pgid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + grace_s
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.01)
    _kill_group(pgid)
    try:
        proc.wait(timeout=1.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=1.0)
    # Second unconditional group SIGKILL after leader death catches any grandchild
    # forked immediately before leader exit.
    _kill_group(pgid)


class ToolSandboxRuntime:
    """Zero-idle-daemon tool runtime executing host-pinned handlers in clean child processes."""

    def __init__(
        self,
        *,
        allowed_roots: Sequence[Path],
        receipt_store: BoundedReceiptStore | None = None,
        max_concurrent: int = 2,
        max_wire_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        if isinstance(max_concurrent, bool) or not isinstance(max_concurrent, int) or not (1 <= max_concurrent <= 8):
            raise ValueError("max_concurrent must be an integer in [1, 8]")
        if isinstance(max_wire_bytes, bool) or not isinstance(max_wire_bytes, int) or not (1024 <= max_wire_bytes <= DEFAULT_MAX_BYTES):
            raise ValueError("max_wire_bytes must be in [1024, 65536]")
        roots: list[str] = []
        for item in allowed_roots:
            p = Path(item)
            if p.is_symlink() or not p.is_dir():
                raise ValueError(f"allowed_root must be a real directory: {p}")
            roots.append(str(p.resolve()))
        if not roots:
            raise ValueError("allowed_roots must not be empty")

        self._allowed_roots = tuple(roots)
        self._store = receipt_store
        self._max_wire_bytes = max_wire_bytes
        self._semaphore = threading.BoundedSemaphore(max_concurrent)
        self._lock = threading.RLock()
        self._tools: dict[str, RegisteredTool] = {}
        self._active_pids: set[int] = set()

    def register_manifest(
        self,
        manifest_source: bytes | str | Mapping[str, Any],
        binding: ManifestPluginBinding,
    ) -> tuple[str, ...]:
        tools = load_pinned_manifest(manifest_source, binding)
        with self._lock:
            overlap = [t.tool_id for t in tools if t.tool_id in self._tools]
            if overlap:
                raise ToolSandboxError("DUPLICATE_TOOL", f"Tool already registered: {overlap[0]}")
            for tool in tools:
                self._tools[tool.tool_id] = tool
        return tuple(t.tool_id for t in tools)

    def active_child_pids(self) -> tuple[int, ...]:
        with self._lock:
            return tuple(sorted(self._active_pids))

    def list_tools(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "tool_id": t.tool_id,
                    "plugin_id": t.plugin_id,
                    "plugin_version": t.plugin_version,
                    "permissions": sorted(t.permissions),
                    "timeout_s": t.timeout_s,
                }
                for _, t in sorted(self._tools.items())
            ]

    def invoke(
        self,
        wire_payload: bytes | str | Mapping[str, Any],
        *,
        authorization: HostAuthorization,
        cancel_event: threading.Event | None = None,
        now_ms: int | None = None,
    ) -> ToolReceipt:
        if not isinstance(authorization, HostAuthorization):
            raise ToolSandboxError("INVALID_AUTHORIZATION", "Out-of-band HostAuthorization required.")
        authorization.validate(now_ms=now_ms)

        if isinstance(wire_payload, (bytes, str)):
            try:
                body = decode_strict_json(wire_payload, max_bytes=self._max_wire_bytes)
            except StrictJSONError as exc:
                raise ToolSandboxError(exc.code, str(exc)) from exc
        elif isinstance(wire_payload, Mapping):
            try:
                body = decode_strict_json(
                    encode_strict_json(dict(wire_payload), max_bytes=self._max_wire_bytes),
                    max_bytes=self._max_wire_bytes,
                )
            except StrictJSONError as exc:
                raise ToolSandboxError(exc.code, str(exc)) from exc
        else:
            raise ToolSandboxError("INVALID_MESSAGE", "Wire payload must be JSON or mapping.")

        if not isinstance(body, dict) or set(body) != {"operation", "tool_call_id", "tool_id", "arguments"}:
            raise ToolSandboxError("INVALID_MESSAGE", "Expected exact keys: operation, tool_call_id, tool_id, arguments.")
        operation = body["operation"]
        tool_call_id = body["tool_call_id"]
        tool_id = body["tool_id"]
        if (
            not isinstance(operation, str)
            or not _SCOPE_ID_RE.fullmatch(operation)
            or not isinstance(tool_call_id, str)
            or not _SCOPE_ID_RE.fullmatch(tool_call_id)
            or not valid_identifier(tool_id)
        ):
            raise ToolSandboxError("INVALID_MESSAGE", "Invalid identifier in invocation request.")

        with self._lock:
            tool = self._tools.get(tool_id)
        if tool is None:
            raise ToolSandboxError("UNKNOWN_TOOL", f"Unregistered tool: {tool_id}")

        if not tool.permissions.issubset(authorization.granted_permissions):
            raise ToolSandboxError("PERMISSION_DENIED", "Missing required tool permissions.")

        try:
            validated_args = tool.parameters.validate(body["arguments"])
            canonical_args = encode_strict_json(validated_args, max_bytes=self._max_wire_bytes)
        except (ManifestError, StrictJSONError) as exc:
            raise ToolSandboxError(exc.code, str(exc)) from exc
        args_sha256 = hashlib.sha256(canonical_args).hexdigest()

        invocation_key = ""
        if self._store is not None:
            try:
                invocation_key, replayed = self._store.claim_or_replay(
                    owner_id=authorization.owner_id,
                    character_id=authorization.character_id,
                    operation=operation,
                    tool_call_id=tool_call_id,
                    tool_id=tool_id,
                    args_sha256=args_sha256,
                )
            except ReceiptStoreError as exc:
                raise ToolSandboxError(exc.code, str(exc)) from exc
            if replayed is not None:
                return replayed
        else:
            from .receipt_store import derive_invocation_key

            invocation_key = derive_invocation_key(
                authorization.owner_id, authorization.character_id, operation, tool_call_id
            )

        if not self._semaphore.acquire(blocking=False):
            if self._store is not None:
                self._store.settle(invocation_key, status="failed", error_code="SANDBOX_BUSY")
            raise ToolSandboxError("SANDBOX_BUSY", "Maximum concurrent tool executions reached.")

        try:
            status, result, error_code = self._run_child(
                tool=tool,
                arguments=validated_args,
                cancel_event=cancel_event,
            )
            if self._store is not None:
                try:
                    self._store.settle(invocation_key, status=status, result=result, error_code=error_code)
                except ReceiptStoreError as exc:
                    raise ToolSandboxError(exc.code, str(exc)) from exc
            return ToolReceipt(
                invocation_key=invocation_key,
                owner_id=authorization.owner_id,
                character_id=authorization.character_id,
                operation=operation,
                tool_call_id=tool_call_id,
                tool_id=tool_id,
                status=status,
                result=result,
                error_code=error_code,
                replayed=False,
            )
        finally:
            self._semaphore.release()

    def _run_child(
        self,
        *,
        tool: RegisteredTool,
        arguments: Mapping[str, Any],
        cancel_event: threading.Event | None,
    ) -> tuple[str, Any | None, str | None]:
        if cancel_event is not None and cancel_event.is_set():
            return "cancelled", None, "CANCELLED"

        worker_req = encode_strict_json(
            {
                "module": tool.module_name,
                "handler": tool.handler_name,
                "allowed_roots": list(self._allowed_roots),
                "arguments": arguments,
                "max_response_bytes": self._max_wire_bytes,
            },
            max_bytes=self._max_wire_bytes,
        )

        with tempfile.TemporaryDirectory(prefix="ua-tool-") as workdir:
            os.chmod(workdir, 0o700)
            proc = subprocess.Popen(
                [sys.executable, "-B", "-S", "-E", str(_WORKER_SCRIPT)],
                cwd=workdir,
                env={},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
            with self._lock:
                self._active_pids.add(proc.pid)
            try:
                assert proc.stdin is not None and proc.stdout is not None
                try:
                    proc.stdin.write(worker_req)
                    proc.stdin.close()
                except BrokenPipeError:
                    pass

                os.set_blocking(proc.stdout.fileno(), False)
                chunks = bytearray()
                overflow = False
                timed_out = False
                cancelled = False
                deadline = time.monotonic() + min(tool.timeout_s, MAX_TOOL_TIMEOUT_S)

                with selectors.DefaultSelector() as sel:
                    sel.register(proc.stdout, selectors.EVENT_READ)
                    eof = False
                    while not eof:
                        if cancel_event is not None and cancel_event.is_set():
                            cancelled = True
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            timed_out = True
                            break
                        events = sel.select(timeout=min(0.02, remaining))
                        for _key, _mask in events:
                            try:
                                data = os.read(proc.stdout.fileno(), 8192)
                            except OSError as exc:
                                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EINTR):
                                    continue
                                eof = True
                                break
                            if not data:
                                eof = True
                                break
                            chunks.extend(data)
                            if len(chunks) > self._max_wire_bytes + 1:
                                overflow = True
                                eof = True
                                break
                        if proc.poll() is not None and not events:
                            try:
                                tail = os.read(proc.stdout.fileno(), 8192)
                                if tail:
                                    chunks.extend(tail)
                            except OSError:
                                pass
                            break

                if cancelled:
                    _reap_process_group(proc)
                    return "cancelled", None, "CANCELLED"
                if timed_out:
                    _reap_process_group(proc)
                    return "timed_out", None, "TIMEOUT"
                if overflow:
                    _reap_process_group(proc)
                    return "failed", None, "RESPONSE_TOO_LARGE"

                _reap_process_group(proc, grace_s=0.15)
                if proc.returncode != 0 or not chunks:
                    return "failed", None, "WORKER_CRASHED"

                line = bytes(chunks).strip()
                try:
                    reply = decode_strict_json(line, max_bytes=self._max_wire_bytes)
                except StrictJSONError as exc:
                    return "failed", None, exc.code

                if not isinstance(reply, dict) or not isinstance(reply.get("ok"), bool):
                    return "failed", None, "INVALID_WORKER_REPLY"
                if reply["ok"]:
                    if set(reply) != {"ok", "result"}:
                        return "failed", None, "INVALID_WORKER_REPLY"
                    return "succeeded", reply["result"], None
                code = reply.get("error_code")
                return "failed", None, code if isinstance(code, str) and code else "HANDLER_ERROR"
            finally:
                try:
                    _reap_process_group(proc, grace_s=0.05)
                finally:
                    if proc.stdout is not None:
                        proc.stdout.close()
                    with self._lock:
                        self._active_pids.discard(proc.pid)

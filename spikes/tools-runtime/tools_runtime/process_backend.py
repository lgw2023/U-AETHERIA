"""Optional local subprocess execution backend for trusted Python plugins.

This module runs host-whitelisted Python handler modules in dedicated child
processes with a strict one-line JSON protocol, bounded concurrency/size
limits and owned-process termination/reaping. It provides process-level fault
isolation for trusted code; it is not a security sandbox.
"""

from __future__ import annotations

import errno
import json
import math
import os
import selectors
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .json_strict import StrictJSONError, decode_strict_json
from .models import (
    ToolExecutionError,
    valid_identifier,
    valid_request_id,
)
from .schema import snapshot_json_result

_WORKER_SCRIPT = Path(__file__).with_name("process_worker.py").resolve()
_MAX_INT = 2_147_483_647
_READ_CHUNK = 8192


def _valid_module_name(value: Any) -> bool:
    if not isinstance(value, str) or not value or len(value) > 256:
        return False
    parts = value.split(".")
    return all(
        part.isascii()
        and part.isidentifier()
        and not part.startswith("__")
        for part in parts
    )


def _valid_handler_name(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= 128
        and value.isascii()
        and value.isidentifier()
        and not value.startswith("__")
    )


def _valid_timeout(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float):
        return math.isfinite(value) and 0 < value <= threading.TIMEOUT_MAX
    return 0 < value <= threading.TIMEOUT_MAX


def _minimal_child_env() -> dict[str, str]:
    # Do not inherit the host environment (no credentials, tokens, PATH, etc.).
    if os.name == "nt":
        system_root = os.environ.get("SYSTEMROOT")
        return {"SYSTEMROOT": system_root} if system_root else {}
    return {}


def _is_temporary_io_error(exc: OSError) -> bool:
    if isinstance(exc, (BlockingIOError, InterruptedError)):
        return True
    return exc.errno in (
        errno.EAGAIN,
        errno.EWOULDBLOCK,
        errno.EINTR,
    )


class _InputLimitError(Exception):
    pass


def _encode_request_limited(
    value: Mapping[str, Any], max_bytes: int
) -> bytes:
    encoder = json.JSONEncoder(
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    buffer = bytearray()
    try:
        for chunk in encoder.iterencode(value):
            encoded = chunk.encode("utf-8", errors="strict")
            if len(buffer) + len(encoded) + 1 > max_bytes:
                raise _InputLimitError()
            buffer.extend(encoded)
    except _InputLimitError:
        raise
    except (
        TypeError,
        ValueError,
        UnicodeEncodeError,
        OverflowError,
        RecursionError,
    ):
        raise _InputLimitError() from None
    buffer.extend(b"\n")
    if len(buffer) > max_bytes:
        raise _InputLimitError()
    return bytes(buffer)


@dataclass(frozen=True)
class ProcessPluginSpec:
    """Host-whitelisted local Python plugin binding for child execution."""

    name: str
    module: str
    handler: str
    search_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not valid_identifier(self.name):
            raise ValueError("name must be a valid identifier")
        if not _valid_module_name(self.module):
            raise ValueError("module must be a dotted Python module name")
        if not _valid_handler_name(self.handler):
            raise ValueError("handler must be a valid identifier")
        raw_paths = self.search_paths
        if isinstance(raw_paths, str) or not isinstance(
            raw_paths, (tuple, list)
        ):
            raise ValueError("search_paths must be a sequence of directories")
        normalized: list[str] = []
        for raw in raw_paths:
            if not isinstance(raw, str) or not raw or "\x00" in raw:
                raise ValueError("search path must be a non-empty path")
            path = os.path.abspath(raw)
            if not os.path.isdir(path):
                raise ValueError("search path must be an existing directory")
            normalized.append(path)
        object.__setattr__(self, "search_paths", tuple(normalized))


@dataclass(frozen=True)
class ProcessExecutorStats:
    max_processes: int
    active: int
    live_children: int
    started: int
    exited: int
    rejected_total: int
    rejected_capacity: int
    rejected_closed: int
    rejected_input_limit: int
    spawn_failures: int
    startup_failures: int
    handler_failures: int
    protocol_errors: int
    output_limit_errors: int
    stderr_limit_errors: int
    abnormal_exits: int
    terminate_requests: int
    force_kills: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_processes": self.max_processes,
            "active": self.active,
            "live_children": self.live_children,
            "started": self.started,
            "exited": self.exited,
            "rejected_total": self.rejected_total,
            "rejected_capacity": self.rejected_capacity,
            "rejected_closed": self.rejected_closed,
            "rejected_input_limit": self.rejected_input_limit,
            "spawn_failures": self.spawn_failures,
            "startup_failures": self.startup_failures,
            "handler_failures": self.handler_failures,
            "protocol_errors": self.protocol_errors,
            "output_limit_errors": self.output_limit_errors,
            "stderr_limit_errors": self.stderr_limit_errors,
            "abnormal_exits": self.abnormal_exits,
            "terminate_requests": self.terminate_requests,
            "force_kills": self.force_kills,
        }


@dataclass(frozen=True)
class ProcessExecutorShutdownReceipt:
    status: str
    code: str
    message: str
    active: int
    live_children: int
    started: int
    exited: int
    force_kills: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "active": self.active,
            "live_children": self.live_children,
            "started": self.started,
            "exited": self.exited,
            "force_kills": self.force_kills,
        }


class _ActiveRun:
    """Non-blocking cancellation/wakeup control for one owned execution slot."""

    __slots__ = (
        "_lock",
        "_cancelled",
        "_closed",
        "_wake_r",
        "_wake_w",
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cancelled = threading.Event()
        self._closed = False
        wake_r: int | None = None
        wake_w: int | None = None
        try:
            wake_r, wake_w = os.pipe()
            os.set_blocking(wake_r, False)
            os.set_blocking(wake_w, False)
        except BaseException:
            for fd in (wake_r, wake_w):
                if fd is not None:
                    try:
                        os.close(fd)
                    except BaseException:
                        pass
            self._wake_r = -1
            self._wake_w = -1
            self._closed = True
            raise
        self._wake_r = wake_r
        self._wake_w = wake_w

    def request_cancel(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._cancelled.set()
            try:
                os.write(self._wake_w, b"x")
            except OSError:
                pass

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def wake_fd(self) -> int:
        return self._wake_r

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for fd in (self._wake_r, self._wake_w):
                try:
                    os.close(fd)
                except BaseException:
                    pass


class ProcessToolHandler:
    """Callable ToolHandler bound to one host-whitelisted process plugin."""

    __slots__ = ("_executor", "_binding_name")

    def __init__(self, executor: "ProcessExecutor", binding_name: str) -> None:
        self._executor = executor
        self._binding_name = binding_name

    @property
    def binding_name(self) -> str:
        return self._binding_name

    def __call__(self, arguments: Mapping[str, Any], context: Any) -> Any:
        return self._executor._invoke_binding(
            self._binding_name, arguments, context
        )

    def __repr__(self) -> str:
        return f"ProcessToolHandler(binding_name={self._binding_name!r})"


class ProcessExecutor:
    """Owns bounded, host-whitelisted child plugin processes and their reaping."""

    def __init__(
        self,
        *,
        max_processes: int = 2,
        max_input_bytes: int = 65536,
        max_output_bytes: int = 65536,
        max_stderr_bytes: int = 16384,
        max_json_depth: int = 32,
        terminate_grace_s: float = 0.2,
        close_timeout_s: float = 2.0,
    ) -> None:
        if (
            isinstance(max_processes, bool)
            or not isinstance(max_processes, int)
            or not 1 <= max_processes <= 256
        ):
            raise ValueError(
                "max_processes must be an integer between 1 and 256"
            )
        for name, value in (
            ("max_input_bytes", max_input_bytes),
            ("max_output_bytes", max_output_bytes),
            ("max_stderr_bytes", max_stderr_bytes),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or value < 1
            ):
                raise ValueError(f"{name} must be a positive integer")
        if (
            isinstance(max_json_depth, bool)
            or not isinstance(max_json_depth, int)
            or not 1 <= max_json_depth <= 128
        ):
            raise ValueError(
                "max_json_depth must be an integer between 1 and 128"
            )
        if not _valid_timeout(terminate_grace_s):
            raise ValueError(
                "terminate_grace_s must be positive and finite within threading.TIMEOUT_MAX"
            )
        if not _valid_timeout(close_timeout_s):
            raise ValueError(
                "close_timeout_s must be positive and finite within threading.TIMEOUT_MAX"
            )
        self._max_processes = max_processes
        self._max_input_bytes = max_input_bytes
        self._max_output_bytes = max_output_bytes
        self._max_stderr_bytes = max_stderr_bytes
        self._max_json_depth = max_json_depth
        self._terminate_grace_s = float(terminate_grace_s)
        self._close_timeout_s = float(close_timeout_s)
        self._cond = threading.Condition(threading.RLock())
        self._bindings: dict[str, ProcessPluginSpec] = {}
        self._active_runs: set[_ActiveRun] = set()
        self._closing = False
        self._counters: dict[str, int] = {
            "started": 0,
            "exited": 0,
            "live_children": 0,
            "rejected_total": 0,
            "rejected_capacity": 0,
            "rejected_closed": 0,
            "rejected_input_limit": 0,
            "spawn_failures": 0,
            "startup_failures": 0,
            "handler_failures": 0,
            "protocol_errors": 0,
            "output_limit_errors": 0,
            "stderr_limit_errors": 0,
            "abnormal_exits": 0,
            "terminate_requests": 0,
            "force_kills": 0,
        }

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closing

    def bind_plugin(self, spec: ProcessPluginSpec) -> ProcessToolHandler:
        if not isinstance(spec, ProcessPluginSpec):
            raise TypeError("spec must be a ProcessPluginSpec")
        with self._cond:
            if self._closing:
                raise ValueError("process executor is closed")
            if spec.name in self._bindings:
                raise ValueError("plugin binding name is already registered")
            self._bindings[spec.name] = spec
            return ProcessToolHandler(self, spec.name)

    def _inc(self, name: str) -> None:
        with self._cond:
            self._counters[name] += 1

    def _reject(self, reason: str) -> None:
        with self._cond:
            self._counters["rejected_total"] += 1
            self._counters[reason] += 1
            self._cond.notify_all()

    def stats(self) -> ProcessExecutorStats:
        with self._cond:
            return self._stats_locked()

    def _stats_locked(self) -> ProcessExecutorStats:
        counters = self._counters
        return ProcessExecutorStats(
            max_processes=self._max_processes,
            active=len(self._active_runs),
            live_children=counters["live_children"],
            started=counters["started"],
            exited=counters["exited"],
            rejected_total=counters["rejected_total"],
            rejected_capacity=counters["rejected_capacity"],
            rejected_closed=counters["rejected_closed"],
            rejected_input_limit=counters["rejected_input_limit"],
            spawn_failures=counters["spawn_failures"],
            startup_failures=counters["startup_failures"],
            handler_failures=counters["handler_failures"],
            protocol_errors=counters["protocol_errors"],
            output_limit_errors=counters["output_limit_errors"],
            stderr_limit_errors=counters["stderr_limit_errors"],
            abnormal_exits=counters["abnormal_exits"],
            terminate_requests=counters["terminate_requests"],
            force_kills=counters["force_kills"],
        )

    def shutdown(
        self, *, timeout_s: float | None = None
    ) -> ProcessExecutorShutdownReceipt:
        return self.close(timeout_s=timeout_s)

    def close(
        self, *, timeout_s: float | None = None
    ) -> ProcessExecutorShutdownReceipt:
        if timeout_s is None:
            effective_timeout = self._close_timeout_s
        else:
            if not _valid_timeout(timeout_s):
                raise ValueError(
                    "timeout_s must be positive and finite within threading.TIMEOUT_MAX"
                )
            effective_timeout = float(timeout_s)
        with self._cond:
            self._closing = True
            runs = list(self._active_runs)
        for run in runs:
            run.request_cancel()
        deadline = time.monotonic() + effective_timeout
        with self._cond:
            while self._active_runs:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            stats = self._stats_locked()
        complete = stats.active == 0 and stats.live_children == 0
        code = "CLOSED" if complete else "CLOSE_TIMEOUT"
        message = (
            "Process executor closed cleanly."
            if complete
            else "Process executor close timed out with unfinished children."
        )
        return ProcessExecutorShutdownReceipt(
            status="ok" if complete else "timeout",
            code=code,
            message=message,
            active=stats.active,
            live_children=stats.live_children,
            started=stats.started,
            exited=stats.exited,
            force_kills=stats.force_kills,
        )

    def __enter__(self) -> "ProcessExecutor":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Invocation and transport
    # ------------------------------------------------------------------

    def _invoke_binding(
        self,
        binding_name: str,
        arguments: Mapping[str, Any],
        context: Any,
    ) -> Any:
        with self._cond:
            if self._closing:
                self._counters["rejected_total"] += 1
                self._counters["rejected_closed"] += 1
                self._cond.notify_all()
                raise ToolExecutionError("TOOL_FAILED")
            spec = self._bindings.get(binding_name)
        if spec is None:
            raise ToolExecutionError("TOOL_FAILED")

        tool_id = getattr(context, "tool_id", None)
        request_id = getattr(context, "request_id", None)
        if (
            not isinstance(arguments, Mapping)
            or not valid_request_id(request_id)
            or not valid_identifier(tool_id)
        ):
            self._reject("rejected_input_limit")
            raise ToolExecutionError("TOOL_FAILED")
        request_object = {
            "version": 1,
            "request_id": request_id,
            "tool_id": tool_id,
            "arguments": dict(arguments),
        }
        try:
            request_bytes = _encode_request_limited(
                request_object, self._max_input_bytes
            )
        except _InputLimitError:
            self._reject("rejected_input_limit")
            raise ToolExecutionError("TOOL_FAILED") from None

        try:
            run = _ActiveRun()
        except Exception:
            self._inc("spawn_failures")
            raise ToolExecutionError("TOOL_FAILED") from None
        cancellation = getattr(context, "cancellation", None)
        callback_registered = False
        process: subprocess.Popen[bytes] | None = None
        try:
            with self._cond:
                if self._closing:
                    self._counters["rejected_total"] += 1
                    self._counters["rejected_closed"] += 1
                    self._cond.notify_all()
                    raise ToolExecutionError("TOOL_FAILED")
                if len(self._active_runs) >= self._max_processes:
                    self._counters["rejected_total"] += 1
                    self._counters["rejected_capacity"] += 1
                    self._cond.notify_all()
                    raise ToolExecutionError("TOOL_FAILED")
                self._active_runs.add(run)

            if cancellation is not None and callable(
                getattr(cancellation, "add_callback", None)
            ):
                try:
                    cancellation.add_callback(run.request_cancel)
                    callback_registered = True
                except Exception:
                    callback_registered = False
            if run.is_cancelled():
                with self._cond:
                    if self._closing:
                        self._counters["rejected_total"] += 1
                        self._counters["rejected_closed"] += 1
                        self._cond.notify_all()
                raise ToolExecutionError("TOOL_FAILED")

            command = [
                sys.executable,
                "-I",
                "-B",
                str(_WORKER_SCRIPT),
                "--module",
                spec.module,
                "--handler",
                spec.handler,
                "--max-input-bytes",
                str(self._max_input_bytes),
                "--max-output-bytes",
                str(self._max_output_bytes),
                "--max-json-depth",
                str(self._max_json_depth),
            ]
            for path in spec.search_paths:
                command.extend(["--search-path", path])
            try:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    shell=False,
                    env=_minimal_child_env(),
                    close_fds=True,
                    start_new_session=(os.name == "posix"),
                    bufsize=0,
                )
            except (OSError, ValueError, subprocess.SubprocessError):
                self._inc("spawn_failures")
                raise ToolExecutionError("TOOL_FAILED") from None
            with self._cond:
                self._counters["started"] += 1
                self._counters["live_children"] += 1
                self._cond.notify_all()
            return self._run_spawned_process(
                process, run, request_bytes
            )
        finally:
            if callback_registered and cancellation is not None:
                try:
                    cancellation.remove_callback(run.request_cancel)
                except Exception:
                    pass
            run.close()
            with self._cond:
                self._active_runs.discard(run)
                self._cond.notify_all()

    def _signal_owned_group(
        self, process: subprocess.Popen[bytes], sig: int
    ) -> bool:
        sent = False
        if process.returncode is not None:
            return False
        if os.name == "posix":
            try:
                os.killpg(process.pid, sig)
                sent = True
            except (ProcessLookupError, PermissionError, OSError):
                sent = False
        if not sent:
            try:
                if process.returncode is None:
                    if sig == signal.SIGTERM:
                        process.terminate()
                    else:
                        process.kill()
                    sent = True
            except OSError:
                sent = False
        return sent

    def _terminate_and_reap(
        self, process: subprocess.Popen[bytes]
    ) -> None:
        if process.poll() is None:
            if self._signal_owned_group(process, signal.SIGTERM):
                self._inc("terminate_requests")
            try:
                process.wait(timeout=self._terminate_grace_s)
            except subprocess.TimeoutExpired:
                # The direct child has not been reaped yet, so its owned
                # process group ID cannot have been reused by the OS.
                if self._signal_owned_group(process, signal.SIGKILL):
                    self._inc("force_kills")
                # SIGKILL is used only for this owned process; wait until
                # the direct child is actually reaped before returning.
                process.wait()
        else:
            # Already exited (poll reaped it); do not signal a possibly reused
            # PID/PGID. Just ensure reaping is complete and account for it.
            process.wait()
        with self._cond:
            self._counters["live_children"] -= 1
            self._counters["exited"] += 1
            self._cond.notify_all()

    def _record_normal_exit(self, process: subprocess.Popen[bytes]) -> None:
        process.wait()
        with self._cond:
            self._counters["live_children"] -= 1
            self._counters["exited"] += 1
            self._cond.notify_all()

    def _new_selector(self) -> selectors.BaseSelector:
        return selectors.DefaultSelector()

    def _read_child_fd(
        self, name: str, fd: int, size: int
    ) -> bytes:
        return os.read(fd, size)

    def _write_child_stdin(self, fd: int, data: bytes) -> int:
        return os.write(fd, data)

    def _run_spawned_process(
        self,
        process: subprocess.Popen[bytes],
        run: _ActiveRun,
        request_bytes: bytes,
    ) -> Any:
        selector: selectors.BaseSelector | None = None
        streams_closed = False
        reaped = False
        stdout_buf = bytearray()

        def close_io() -> None:
            nonlocal selector, streams_closed
            if selector is not None:
                current = selector
                selector = None
                try:
                    current.close()
                except BaseException:
                    pass
            if not streams_closed:
                streams_closed = True
                for stream in (
                    process.stdin,
                    process.stdout,
                    process.stderr,
                ):
                    try:
                        stream.close()
                    except BaseException:
                        pass

        def ensure_reaped() -> None:
            nonlocal reaped
            if not reaped:
                self._terminate_and_reap(process)
                reaped = True

        try:
            failure: str | None = None
            try:
                selector = self._new_selector()
                stdin_fd = process.stdin.fileno()
                stdout_fd = process.stdout.fileno()
                stderr_fd = process.stderr.fileno()
                for fd in (stdin_fd, stdout_fd, stderr_fd):
                    os.set_blocking(fd, False)
                selector.register(
                    stdin_fd, selectors.EVENT_WRITE, "stdin"
                )
                selector.register(
                    stdout_fd, selectors.EVENT_READ, "stdout"
                )
                selector.register(
                    stderr_fd, selectors.EVENT_READ, "stderr"
                )
                selector.register(
                    run.wake_fd(), selectors.EVENT_READ, "wake"
                )
                stdin_registered = True
                stdout_registered = True
                stderr_registered = True

                input_view = memoryview(request_bytes)
                input_offset = 0
                stdout_eof = False
                stderr_eof = False
                stderr_bytes = 0

                def close_stdin() -> None:
                    nonlocal stdin_registered
                    if stdin_registered:
                        try:
                            selector.unregister(stdin_fd)  # type: ignore[union-attr]
                        except Exception:
                            pass
                        stdin_registered = False
                    try:
                        process.stdin.close()
                    except Exception:
                        pass

                while True:
                    if run.is_cancelled():
                        failure = "cancelled"
                        break
                    if (
                        process.poll() is not None
                        and stdout_eof
                        and stderr_eof
                    ):
                        break
                    events = selector.select(timeout=0.05)
                    for key, _ in events:
                        if failure is not None:
                            break
                        tag = key.data
                        if tag == "wake":
                            try:
                                while os.read(run.wake_fd(), 256):
                                    pass
                            except OSError:
                                pass
                            if run.is_cancelled():
                                failure = "cancelled"
                        elif tag == "stdin":
                            try:
                                chunk = input_view[
                                    input_offset : input_offset + _READ_CHUNK
                                ]
                                if not chunk:
                                    close_stdin()
                                    continue
                                written = self._write_child_stdin(
                                    stdin_fd, chunk
                                )
                                if written <= 0:
                                    raise OSError("non-positive stdin write")
                                input_offset += written
                                if input_offset >= len(input_view):
                                    close_stdin()
                            except OSError as exc:
                                if _is_temporary_io_error(exc):
                                    continue
                                if isinstance(exc, BrokenPipeError):
                                    # Child may close stdin early (for example
                                    # a startup_error response); response/exit
                                    # code still determine the outcome.
                                    close_stdin()
                                else:
                                    failure = "io_error"
                                    break
                        elif tag == "stdout":
                            try:
                                data = self._read_child_fd(
                                    "stdout", stdout_fd, _READ_CHUNK
                                )
                            except OSError as exc:
                                if _is_temporary_io_error(exc):
                                    continue
                                failure = "io_error"
                                break
                            if not data:
                                stdout_eof = True
                                if stdout_registered:
                                    try:
                                        selector.unregister(stdout_fd)
                                    except Exception:
                                        pass
                                    stdout_registered = False
                            else:
                                if (
                                    len(stdout_buf) + len(data)
                                    > self._max_output_bytes
                                ):
                                    failure = "output_limit"
                                    break
                                stdout_buf.extend(data)
                        elif tag == "stderr":
                            try:
                                data = self._read_child_fd(
                                    "stderr", stderr_fd, _READ_CHUNK
                                )
                            except OSError as exc:
                                if _is_temporary_io_error(exc):
                                    continue
                                failure = "io_error"
                                break
                            if not data:
                                stderr_eof = True
                                if stderr_registered:
                                    try:
                                        selector.unregister(stderr_fd)
                                    except Exception:
                                        pass
                                    stderr_registered = False
                            else:
                                stderr_bytes += len(data)
                                if stderr_bytes > self._max_stderr_bytes:
                                    failure = "stderr_limit"
                                    break
                    if failure is not None:
                        break
            except Exception:
                failure = "io_error"
            finally:
                close_io()

            if failure is not None or process.returncode is None:
                ensure_reaped()
                if failure == "output_limit":
                    self._inc("output_limit_errors")
                elif failure == "stderr_limit":
                    self._inc("stderr_limit_errors")
                elif failure in ("io_error", None):
                    self._inc("protocol_errors")
                # Cancellation by a runtime token is overridden by the
                # runtime's abort receipt; executor-close cancellation
                # yields uncertainty.
                raise ToolExecutionError("OUTCOME_UNKNOWN")

            bytes_out = bytes(stdout_buf)
            self._record_normal_exit(process)
            reaped = True
            try:
                return self._decode_child_response(
                    process.returncode, bytes_out
                )
            except ToolExecutionError:
                raise
            except BaseException:
                self._inc("protocol_errors")
                raise ToolExecutionError("OUTCOME_UNKNOWN") from None
        except ToolExecutionError:
            ensure_reaped()
            raise
        except BaseException:
            ensure_reaped()
            self._inc("protocol_errors")
            raise ToolExecutionError("OUTCOME_UNKNOWN") from None
        finally:
            close_io()
            ensure_reaped()

    def _decode_child_response(
        self, returncode: int, stdout_bytes: bytes
    ) -> Any:
        if returncode != 0:
            self._inc("abnormal_exits")
            raise ToolExecutionError("OUTCOME_UNKNOWN")
        if not stdout_bytes.endswith(b"\n") or stdout_bytes.count(b"\n") != 1:
            self._inc("protocol_errors")
            raise ToolExecutionError("OUTCOME_UNKNOWN")
        try:
            decoded = decode_strict_json(
                stdout_bytes,
                max_bytes=self._max_output_bytes,
                max_depth=self._max_json_depth,
            )
        except StrictJSONError:
            self._inc("protocol_errors")
            raise ToolExecutionError("OUTCOME_UNKNOWN") from None
        if (
            not isinstance(decoded, dict)
            or type(decoded.get("version")) is not int
            or decoded.get("version") != 1
        ):
            self._inc("protocol_errors")
            raise ToolExecutionError("OUTCOME_UNKNOWN")
        status = decoded.get("status")
        if status == "ok":
            if set(decoded) != {"version", "status", "result"}:
                self._inc("protocol_errors")
                raise ToolExecutionError("OUTCOME_UNKNOWN")
            try:
                return snapshot_json_result(decoded["result"])
            except Exception:
                self._inc("protocol_errors")
                raise ToolExecutionError("OUTCOME_UNKNOWN") from None
        if status in (
            "error",
            "startup_error",
            "output_limit",
            "protocol_error",
        ):
            if set(decoded) != {"version", "status"}:
                self._inc("protocol_errors")
                raise ToolExecutionError("OUTCOME_UNKNOWN")
            if status == "error":
                self._inc("handler_failures")
                raise ToolExecutionError("TOOL_FAILED")
            if status == "startup_error":
                self._inc("startup_failures")
                raise ToolExecutionError("TOOL_FAILED")
            if status == "output_limit":
                self._inc("output_limit_errors")
                raise ToolExecutionError("OUTCOME_UNKNOWN")
            self._inc("protocol_errors")
            raise ToolExecutionError("OUTCOME_UNKNOWN")
        self._inc("protocol_errors")
        raise ToolExecutionError("OUTCOME_UNKNOWN")

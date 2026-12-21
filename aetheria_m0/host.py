"""Foreground Host owns the Core process group and the private CLI socket."""
import asyncio
from contextlib import suppress
import fcntl
import os
import signal
import stat
import sys

from .perception_host import PerceptionSupervisor
from .discovery_credentials import PROVIDERS, deliver, launch_pipe, managed_mode, take_handoff
from .conversation import CONVERSATION_FIELDS
from .service_settings import INPUTS as SERVICE_INPUTS, METHODS as SERVICE_METHODS
from .core import diagnostic
from .continuous_memory import COMMANDS as COGNITION_COMMANDS
from .assisted_persona import COMMANDS as REFLECTION_COMMANDS
from .assisted_memory import FIELDS as ASSISTED_FIELDS
from .memory_overview import METHOD as OVERVIEW, FIELDS as OVERVIEW_FIELDS
from .memory_commands import COMMANDS as MEMORY_COMMANDS, FIELDS as MEMORY_FIELDS, GUARDED_FIELDS as GUARDED_MEMORY_FIELDS
from .persona_commands import COMMANDS as PERSONA_COMMANDS, FIELDS as PERSONA_FIELDS, GUARDED_FIELDS as GUARDED_PERSONA_FIELDS
from .social_companion import INPUTS as COMPANION_INPUTS
from .social_commands import COMMANDS as SOCIAL_COMMANDS, FIELDS as SOCIAL_FIELDS
from .outfits import INPUTS as OUTFIT_INPUTS
from .proactive import INPUTS as PROACTIVE_INPUTS, PRESENCE_OPTIONAL
from .presentation import WORKSHOP_METHODS
from .wire import DOMAIN_COMMANDS, FRAME, IO_TIMEOUT, Peer, ProtocolError, receive, send

SOCKET = "host.sock"
CLIENT_LIMIT = 12


def secure_root(path, *, create):
    if create:
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ProtocolError("state_directory_must_be_private")
    socket_path = path / SOCKET
    # macOS sockaddr_un has room for 103 path bytes plus the terminator.
    if len(os.fsencode(socket_path)) > 103:
        raise ProtocolError("socket_path_too_long")
    return socket_path


class Host:
    def __init__(self, config, core_args):
        self.config, self.core_args = config, core_args
        self.discovery = take_handoff()
        self.stopping = asyncio.Event()
        self.core = None
        self.proc = None
        self.core_restarts = 0
        self.handlers = set()
        self.desktop = None
        self.preview = getattr(config, "perception_preview", False)
        self.idle_only = bool(getattr(config, "idle_helper", None))
        self.perception = PerceptionSupervisor(config) if self.preview or self.idle_only else None

    async def launch_core(self):
        isolated = ["-S", "-E"] if os.environ.get("AETHERIA_HOST_PARENT_PIPE") == "1" else []
        preview = getattr(self.config, "metal_preview", None)
        module = "aetheria_m0.dev" if preview else "aetheria_m0"
        argv = [sys.executable, *isolated, "-B", "-m", module, "--state", str(self.config.state),
                "_core", *self.core_args]
        if preview:
            argv.extend(["--metal-preview", str(preview)])
        desktop_env = {}
        if self.desktop:
            # stdout is the private full-duplex projection socket, never a log.
            desktop_env["AETHERIA_FRAME_FD"] = str(os.dup(1))
        with launch_pipe(self.discovery) as (handoff_env, fds, handoff):
            extra = tuple(map(int, desktop_env.values()))
            try:
                self.proc = await asyncio.create_subprocess_exec(
                    *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    start_new_session=True, limit=FRAME,
                    env={**os.environ, **handoff_env, **desktop_env}, pass_fds=(*fds, *extra),
                )
            finally:
                for fd in extra:
                    os.close(fd)
            with suppress(BrokenPipeError):
                deliver(handoff)
        self.core = Peer(self.proc.stdout, self.proc.stdin)
        hello = await self.core.call("hello", {"version": 1})
        if hello["version"] != 1:
            raise ProtocolError("unsupported_version")
        if self.desktop and os.getenv("AETHERIA_SESSION_BYOK") == "1":
            from .desktop import first_route
            await first_route(self.core)
        if self.perception:
            await self.perception.attach(self.core)

    async def retire_core(self):
        if self.perception:
            await self.perception.detach()
        proc, peer = self.proc, self.core
        self.proc = self.core = None
        if proc is None:
            return
        if proc.returncode is None and self.stopping.is_set():
            with suppress(EOFError, OSError, ProtocolError):
                await peer.call("shutdown", timeout=1)
        if peer:
            await peer.close()
        try:
            await asyncio.wait_for(proc.wait(), 4)
        except TimeoutError:
            pass
        # A clean Core exit has already reaped DSH. On failure clean up its
        # descendants before another Core can open the same profile.
        if proc.returncode != 0:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()

    async def supervise(self):
        for attempt in range(4):
            try:
                if self.stopping.is_set():
                    return
                await self.launch_core()
                stop = asyncio.create_task(self.stopping.wait())
                try:
                    await asyncio.wait({self.core.reader, stop}, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    stop.cancel()
                    await asyncio.gather(stop, return_exceptions=True)
            except (EOFError, OSError, ProtocolError):
                pass
            finally:
                await self.retire_core()
            if self.stopping.is_set():
                return
            diagnostic("host_core_lost")
            self.core_restarts = min(attempt + 1, 3)
            await asyncio.sleep(0.2 * (attempt + 1))

    async def connection(self, reader, writer):
        task = asyncio.current_task()
        if len(self.handlers) >= CLIENT_LIMIT:
            writer.close()
            return
        self.handlers.add(task)
        try:
            request = await asyncio.wait_for(receive(reader), IO_TIMEOUT)
            method = request.get("method")
            if method == "stop":
                await send(writer, {"result": {"stopping": True}})
                self.stopping.set()
                return
            if self.stopping.is_set():
                await send(writer, {"error": "stopping"})
                return
            if method in ("perception_settings", "perception_pause") and self.preview:
                try:
                    result = await self.perception.pause() if method == "perception_pause" else await self.perception.open_settings()
                    await send(writer, {"result": result or {"opened": True}})
                except (ProtocolError, OSError, TimeoutError, EOFError):
                    await send(writer, {"error": "unavailable"})
                return
            if method == "desktop" and self.desktop:
                # Darwin LOCAL_PEERPID. Only our direct parent may drive UI actions.
                pid = writer.get_extra_info("socket").getsockopt(0, 2)
                if pid != int(os.environ["AETHERIA_DESKTOP_PID"]) or pid != os.getppid():
                    return
                action = request.get("action")
                while not self.stopping.is_set():
                    result = await asyncio.to_thread(self.desktop.handle, action, request.get("body"))
                    await send(writer, {"result": result})
                    if action != "proactive_presence":
                        return
                    # One authenticated, sequential connection for presence only.
                    try:
                        request = await asyncio.wait_for(receive(reader), 6)
                    except TimeoutError:
                        return
                    if request.get("method") != "desktop" or request.get("action") != action:
                        return
                return
            if method == "status":
                host = {"host_pid": os.getpid(), "core_restarts": self.core_restarts}
                if self.perception:
                    host["perception_helper_pids"] = self.perception.pids.copy()
                try:
                    core = await self.core.call("status") if self.core else {}
                except (EOFError, OSError, ProtocolError):
                    core = {}
                await send(writer, {"result": {"runtime": "core_unavailable", **core, **host}})
                return
            if not isinstance(method, str) or method not in COGNITION_COMMANDS.keys() | REFLECTION_COMMANDS.keys() | ASSISTED_FIELDS.keys() | OUTFIT_INPUTS.keys() | PROACTIVE_INPUTS.keys() | SERVICE_METHODS | WORKSHOP_METHODS | DOMAIN_COMMANDS | MEMORY_COMMANDS | PERSONA_COMMANDS | SOCIAL_COMMANDS | COMPANION_INPUTS.keys() | {OVERVIEW, "turn_persona_context", "turn_memory_context", "submit", "get", "cancel", "events", "stream_prefix", "presentation_intent", "presentation_receipt"}:
                await send(writer, {"error": "invalid_request"})
                return
            if not self.core:
                await send(writer, {"error": "unavailable"})
                return
            # The CLI cannot inject a request ID, shutdown, or a Core method.
            fields = {key: request[key] for key in ("operation", "owner_id", "text", "after", "generation", "fault", "outfit_id", "surface_id", "turn_id", "stages", "command_id", "core_epoch",
                      "character_id", "conversation_id", "profile", "expected_version", "display_name", "request_key",
                      "filter_state", "start_at", "cursor", "limit", "interrupt", "version", *MEMORY_FIELDS, *PERSONA_FIELDS, *SOCIAL_FIELDS)
                      if key in request}
            if method in WORKSHOP_METHODS and "outfit_scope" in request:
                fields["outfit_scope"] = request["outfit_scope"]
            if method == "submit" and "retry_of" in request:
                fields["retry_of"] = request["retry_of"]
            if method == "get" and "projection" in request:
                fields["projection"] = request["projection"]
            if method in OUTFIT_INPUTS or method in PROACTIVE_INPUTS or method in COMPANION_INPUTS:
                fields = {k: v for k, v in request.items() if k != "method"}
                expected = (OUTFIT_INPUTS.get(method) or PROACTIVE_INPUTS.get(method) or COMPANION_INPUTS[method])
                if method == "proactive_settle" and fields.get("action") == "displayed" and "visual" in fields:
                    expected = expected | {"visual"}
                if method == "proactive_presence":
                    expected = expected | (fields.keys() & PRESENCE_OPTIONAL)
                if fields.keys() != expected:
                    await send(writer, {"error": "invalid_request"})
                    return
            if method in GUARDED_PERSONA_FIELDS:
                fields = {k: v for k, v in request.items() if k != "method"}
                if fields.keys() != GUARDED_PERSONA_FIELDS[method]:
                    await send(writer, {"error": "invalid_request"})
                    return
            if method in GUARDED_MEMORY_FIELDS:
                fields = {k: v for k, v in request.items() if k != "method"}
                if fields.keys() != GUARDED_MEMORY_FIELDS[method]:
                    await send(writer, {"error": "invalid_request"})
                    return
            if method in ASSISTED_FIELDS or method in REFLECTION_COMMANDS or method in COGNITION_COMMANDS:
                methods = COGNITION_COMMANDS | REFLECTION_COMMANDS | ASSISTED_FIELDS
                expected = {"owner_id","character_id","conversation_id",*methods[method]}
                fields = {k:v for k,v in request.items() if k != "method"}
                if fields.keys() != expected:
                    await send(writer, {"error":"invalid_request"})
                    return
            if method in SERVICE_METHODS or method == OVERVIEW:
                fields = {k: v for k, v in request.items() if k != "method"}
                expected = OVERVIEW_FIELDS if method == OVERVIEW else SERVICE_INPUTS[method]
                if fields.keys() != expected:
                    await send(writer, {"error": "invalid_request"})
                    return
            if method in CONVERSATION_FIELDS:
                fields = {k: v for k, v in request.items() if k != "method"}
                if fields.keys() - CONVERSATION_FIELDS[method]:
                    await send(writer, {"error": "invalid_request"})
                    return
            try:
                result = await self.core.call(method, fields)
                if self.idle_only and (method in {"proactive_presence", "proactive_configure", "proactive_retire"}
                                       or method.endswith(("_archive", "_reset"))):
                    await self.perception.sync()
                await send(writer, {"result": result})
            except ProtocolError as exc:
                await send(writer, {"error": str(exc)})
            except (EOFError, OSError):
                await send(writer, {"error": "unavailable"})
        except (EOFError, OSError, ProtocolError):
            # Invalid and slow client connections are isolated from the Core.
            pass
        finally:
            self.handlers.discard(task)
            writer.close()

    async def run(self):
        path = secure_root(self.config.state, create=True)
        with (self.config.state / "host.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ProtocolError("host_running") from None
            if managed_mode(self.config.state):
                for _, ref, _, _ in PROVIDERS.values():
                    os.environ.pop(ref, None)
            if path.exists():
                path.unlink()
            loop = asyncio.get_running_loop()
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.add_signal_handler(sig, self.stopping.set)
            # A bundled launcher owns the sole write end. EOF also covers its abrupt exit.
            leased = os.environ.get("AETHERIA_HOST_PARENT_PIPE") == "1"
            if leased and os.getenv("AETHERIA_DESKTOP_PID") == str(os.getppid()):
                from .desktop import Desktop
                self.desktop = Desktop(self.config.state)
            if leased:
                loop.add_reader(0, self.stopping.set)
            server = await asyncio.start_unix_server(self.connection, path=path, limit=FRAME)
            os.chmod(path, 0o600)
            async with server:
                supervisor = asyncio.create_task(self.supervise())
                try:
                    await self.stopping.wait()
                finally:
                    if leased:
                        loop.remove_reader(0)
                    server.close()
                    if self.handlers:
                        await asyncio.gather(*list(self.handlers), return_exceptions=True)
                    try:
                        await supervisor
                    finally:
                        if self.perception:
                            await self.perception.close()
                        path.unlink(missing_ok=True)

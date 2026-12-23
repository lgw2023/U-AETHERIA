"""The asynchronous Adapter boundary used by Core and its replaceable implementations."""
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
import json
import os
from pathlib import Path
import socket
import time
from typing import Protocol
import uuid

from .model_policy import FLASH as DSH_MODEL
from .wire import FRAME, Peer, ProtocolError

DSH_PROVIDER = "deepseek-official"
DSH_VERSION = "0.2.2-rc.5"
BRIDGE = Path(__file__).with_name("dsh_bridge.mjs")
TEXT_WORKER = BRIDGE.with_name("text_worker.mjs")


class Adapter(Protocol):
    pid: int | None

    async def seed_history(self, history: dict) -> None: ...
    async def submit(self, text: str) -> str: ...
    async def next_event(self) -> dict: ...
    async def read_prefix(self, target: dict) -> dict | None: ...
    async def cancel(self, target: dict) -> bool: ...
    async def authorize_tool(self, target: dict) -> bool: ...
    def reconcile_session(self, session: str, targets: list[dict]) -> AsyncIterator[dict]: ...
    async def configure_fault(self, fault: dict) -> None: ...


def isolated_environment(root):
    names = {"HOME": "home", "DSH_HOME": "dsh", "DSH_AGENTS_HOME": "agents",
             "TMPDIR": "tmp", "XDG_CONFIG_HOME": "config", "XDG_CACHE_HOME": "cache",
             "XDG_DATA_HOME": "data", "XDG_STATE_HOME": "state"}
    env = {}
    for key, value in names.items():
        folder = root / value
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        env[key] = str(folder)
    return {**env, "PATH": "/usr/bin:/bin", "DSH_TELEMETRY_DISABLED": "1",
            "DSH_PERMISSION_MODE": "read-only", "DEEPSEEK_API_KEY": "synthetic-m0"}


class DSHAdapter:
    def __init__(self, proc, sdk, bridge, events, session):
        self.proc, self.sdk, self.bridge, self.events, self.session = proc, sdk, bridge, events, session
        self.pid = proc.pid

    @classmethod
    @asynccontextmanager
    async def open(cls, config, session, *, proactive=None, extraction=None, reflection=None, continuous=None,
                   text_epoch=None):
        if os.getenv("AETHERIA_TEXT_RUNTIME_ONLY") == "1" and not text_epoch:
            raise ProtocolError("sdk_unavailable")
        live = getattr(config, "live", None)
        root = config.state / "runtime"
        if live:
            live.check(config.state)
            root = live.runtime_root(config.state)
            root.parent.mkdir(mode=0o700, exist_ok=True)
            root.mkdir(mode=0o700, exist_ok=True)
        if proactive or extraction or reflection or continuous:
            event, root = proactive or extraction or reflection or continuous
            if not live:
                raise ProtocolError("route_disabled_or_changed")
        env = isolated_environment(root)
        if proactive:
            env["AETHERIA_PROACTIVE_EVENT"] = event
            env["AETHERIA_PROACTIVE_PARENT"] = str(os.getpid())
        if continuous:
            env["AETHERIA_CONTINUOUS_REQUEST"] = event
            env["AETHERIA_CONTINUOUS_PARENT"] = str(os.getpid())
        if extraction:
            env["AETHERIA_EXTRACTION_REQUEST"] = event
            env["AETHERIA_EXTRACTION_PARENT"] = str(os.getpid())
        if reflection:
            env["AETHERIA_REFLECTION_REQUEST"] = event
            env["AETHERIA_REFLECTION_PARENT"] = str(os.getpid())
        workspace = root / "workspace"
        workspace.mkdir(mode=0o700, exist_ok=True)
        package = json.loads((config.dsh.parent.parent / "package.json").read_text())
        if package.get("version") != DSH_VERSION or package.get("name") != "@deepseek-ai/dsh":
            raise ProtocolError("dsh_version")
        patch = root / "core.patch.yml"
        model_options = {"provider": DSH_PROVIDER, "model": DSH_MODEL}
        base = f"http://127.0.0.1:{config.provider_port}"
        live_patch = ""
        preload = ["--experimental-sqlite", "--import", BRIDGE.with_name("live_transport.mjs").as_uri()]
        env["AETHERIA_CONTEXT_DATABASE"] = str(config.state / "core.sqlite")
        if live:
            route = live.public
            if route.get("model") != DSH_MODEL:
                raise ProtocolError("route_disabled_or_changed")
            ref = route["credential_ref"]
            base = route["endpoint"]
            model_options = {"provider": route["provider"], "model": route["model"],
                             "maxTokens": route["max_output_tokens"], "reasoningEffort": "off"}
            if proactive or extraction or reflection or continuous:
                model_options["maxTokens"] = min(256 if extraction or reflection or continuous else 128, route["max_output_tokens"])
            # A one-entry text catalog disables official listing and its idle refresh.
            options = {"apiKeyEnv": ref, "baseURL": base, "models": [{"id": route["model"]}],
                       "modelsMaxAgeMs": 0, "streamIdleTimeoutMs": 30000, "retryPolicy": {"mode": "normal", "maxRetries": 0}}
            live_patch = "- " + json.dumps({"id": "llm-deepseek", "config": options}) + "\n"
            del env["DEEPSEEK_API_KEY"]
            witness = root / "witness"
            witness.mkdir(mode=0o700, exist_ok=True)
            from .credential_binding import BINDING, GENERATION
            if BINDING in os.environ:
                env[BINDING] = os.environ[BINDING]
                if text_epoch or proactive or extraction or reflection or continuous:
                    env[GENERATION] = os.environ.get(GENERATION, "")
            env.update({ref: os.environ[ref]}, AETHERIA_LIVE_REF=ref, AETHERIA_LIVE_MODEL=route["model"],
                       AETHERIA_LIVE_TOKENS=str(model_options["maxTokens"]), AETHERIA_LIVE_REVISION=live.revision,
                       AETHERIA_LIVE_GRANT=live.grant,
                       AETHERIA_LIVE_CONFIG=str(config.state / "live-route.json"),
                       AETHERIA_LIVE_WITNESS=str(witness / session))
        if text_epoch:
            env["AETHERIA_TEXT_EPOCH"] = text_epoch
            command = [config.node, TEXT_WORKER, config.dsh]
        else:
            patch.write_text(live_patch +
                "- {id: tool-bash, disabled: true}\n"
                "- {id: tool-plugin-manager, disabled: true}\n"
                "- {id: llm-retry, disabled: true}\n"
                "- insert:\n    - id: aetheria-m0-bridge\n"
                f"      name: {json.dumps(str(BRIDGE))}\n"
            )
            command = [config.node, *preload, config.dsh, "--profile", "sdk", "--patch", patch]
        observer = getattr(config, "observe_dedicated_write", None)
        purpose = ("proactive" if proactive else "extraction" if extraction else
                   "reflection" if reflection else "continuous" if continuous else None)
        boundary = observer(purpose, session) if observer and purpose else nullcontext()
        parent, child = socket.socketpair()
        events = asyncio.Queue(maxsize=64)
        with parent, child, boundary:
            env.update(DEEPSEEK_BASE_URL=base, AETHERIA_M0="1",
                       AETHERIA_M0_FAULTS="1" if config.fixture_faults else "0",
                       AETHERIA_SPIKE_FD=str(child.fileno()), AETHERIA_SPIKE_SESSION=session,
                       AETHERIA_SPIKE_EFFECTS=str(root / "effects.txt"))
            proc = await asyncio.create_subprocess_exec(
                *command, cwd=workspace, env=env, pass_fds=(child.fileno(),),
                stdin=asyncio.subprocess.DEVNULL if text_epoch else asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL if text_epoch else asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=FRAME,
            )
            child.close()
            sdk = None if text_epoch else Peer(proc.stdout, proc.stdin)
            bridge = None
            try:
                reader, writer = await asyncio.open_connection(sock=parent, limit=FRAME)
                bridge = Peer(reader, writer, events)
                adapter = cls(proc, sdk, bridge, events, session)
                adapter.live = live
                if live:
                    live.check(config.state)
                if text_epoch:
                    ready = await asyncio.wait_for(adapter.next_event(), 3)
                    if ready.get("event") != "workerReady" or ready.get("version") != 1:
                        raise ProtocolError("text_worker_handshake")
                    if not ready.get("credentialSelected"):
                        raise ProtocolError("credential_source_mismatch")
                else:
                    initialized = await sdk.call("initialize", {"cwd": str(workspace), **model_options}, timeout=12, sdk=True)
                    ready = await asyncio.wait_for(adapter.next_event(), 3)
                    if initialized.get("serverInfo", {}).get("name") != "deepseek-harness-sdk-runtime" or ready != {
                        "event": "ready", "version": 1,
                    }:
                        raise ProtocolError("dsh_handshake")
                    if live and not (await bridge.call("credentialSource"))["selected"]:
                        raise ProtocolError("credential_source_mismatch")
                yield adapter
            finally:
                # Cancellation may arrive while a naturally rotating session is
                # already shutting down. Join that cleanup before replacing DSH.
                cleanup = asyncio.create_task(cls.close_process(proc, sdk, bridge))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                    raise

    @staticmethod
    async def close_process(proc, sdk, bridge):
        if sdk is None:
            await terminate(proc)
            if bridge:
                await bridge.close()
            return
        if proc.returncode is None:
            try:
                await sdk.call("shutdown", timeout=1.5, sdk=True)
            except (EOFError, OSError, ProtocolError):
                pass
            try:
                await asyncio.wait_for(proc.wait(), 1.5)
            except TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await proc.wait()
        await sdk.close()
        if bridge:
            await bridge.close()

    async def seed_history(self, history):
        result = await self.bridge.call("seedHistory", {"sessionId": self.session, "history": history})
        if not result.get("accepted"):
            raise ProtocolError("history_seed_rejected")

    async def proactive_prompt(self, text, instruction, deadline):
        await self.bridge.call("admitProactive", dict(text=text, instruction=instruction, deadline=deadline))
        return await self.prompt(text)

    async def submit(self, text, *, guidance=None):
        if self.sdk is None:
            return (await self.bridge.call("submitText", {"sessionId": self.session, "text": text,
                                                          "guidance": guidance}))["messageId"]
        if self.live:
            await self.bridge.call("admitText", {"text": text})
        return await self.prompt(text)

    async def prompt(self, text):
        result = await self.sdk.call("session/prompt", {"sessionId": self.session,
                                                       "contentBlocks": [{"type": "text", "text": text}]}, sdk=True)
        return result["messageId"]

    async def next_event(self):
        # A closed transport invalidates live input; buffered authority is still queryable on disk.
        event = asyncio.create_task(self.events.get())
        try:
            readers = {self.bridge.reader}
            if self.sdk:
                readers.add(self.sdk.reader)
            done, _ = await asyncio.wait({event, *readers}, return_when=asyncio.FIRST_COMPLETED)
            if readers & done:
                raise EOFError
            return event.result()
        finally:
            if not event.done():
                event.cancel()
                await asyncio.gather(event, return_exceptions=True)

    async def read_prefix(self, target):
        prefix = await self.bridge.call("readPrefix", target)
        if prefix is not None:
            prefix["peer_skipped"] = self.bridge.skipped_deltas
        return prefix

    async def cancel(self, target):
        return (await self.bridge.call("cancelTurn", target))["accepted"]

    async def authorize_tool(self, target):
        return (await self.bridge.call("authorizeTool", target))["authorized"]

    async def reconcile_session(self, session, targets):
        opened = await self.bridge.call("openReconciliation", {"sessionId": session}, timeout=30)
        try:
            if not opened.get("available"):
                return
            offset = 0
            while offset < len(targets):
                requested = targets[offset:offset + 24]
                response = await self.bridge.call(
                    "reconcilePage", {"sessionId": session, "targets": requested},
                )
                evidence = response.get("evidence")
                if not isinstance(evidence, list) or not 1 <= len(evidence) <= len(requested):
                    raise ProtocolError("reconciliation_page")
                for target, row in zip(requested, evidence):
                    if not isinstance(row, dict) or row.get("messageId") != target["messageId"]:
                        raise ProtocolError("reconciliation_identity")
                    yield row
                offset += len(evidence)
        finally:
            await self.bridge.call("closeReconciliation", {"sessionId": session})

    async def configure_fault(self, fault):
        await self.bridge.call("configureFault", fault)


async def terminate(proc):
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    await proc.wait()


class TextWorker:
    """One on-demand worker for consecutive sessions under the same Core and route."""

    def __init__(self, config, epoch, *, gateway=None):
        self.gateway, self.attempt = gateway, None
        self.config, self.epoch = config, epoch
        self.session = self.history = self.process = self.manager = None
        self.available = asyncio.Event()
        self.used_at = None

    @property
    def pid(self):
        return self.process.pid if self.process and self.process.proc.returncode is None else None

    @property
    def idle_expired(self):
        return self.used_at is not None and time.monotonic() - self.used_at >= 60

    def seed_history(self, session, history):
        self.session, self.history = session, history

    async def submit(self, text, *, guidance=None):
        if self.process is None:
            manager = DSHAdapter.open(self.config, self.session, text_epoch=self.epoch)
            self.process = await manager.__aenter__()
            self.manager = manager
            self.available.set()
        elif self.process.session != self.session:
            result = await self.process.bridge.call("rotateText", {"sessionId": self.session})
            if result != {"rotated": True}:
                raise ProtocolError("text_worker_rotation")
            self.process.session = self.session
        await self.process.seed_history(self.history)
        self.history = None
        return await self.process.submit(text, guidance=guidance)

    async def next_event(self):
        await self.available.wait()
        return await self.process.next_event()

    async def read_prefix(self, target):
        return await self.process.read_prefix(target) if self.process else None

    def bind_attempt(self, attempt, cancel):
        self.gateway.register(attempt, cancel)
        self.attempt = attempt

    def release_attempt(self):
        if self.attempt:
            self.gateway.release(self.attempt)
            self.attempt = None

    async def close(self):
        self.release_attempt()
        self.available.clear()
        self.used_at = None
        if self.manager:
            manager = self.manager
            self.manager = self.process = None
            await manager.__aexit__(None, None, None)


class MockAdapter:
    pid = None

    def __init__(self, session):
        self.session = session
        self.number = 0
        self.events = asyncio.Queue(maxsize=64)
        self.task = None
        self.target = None

    @classmethod
    @asynccontextmanager
    async def open(cls, _config, session):
        adapter = cls(session)
        try:
            yield adapter
        finally:
            if adapter.task:
                adapter.task.cancel()
                await asyncio.gather(adapter.task, return_exceptions=True)

    async def seed_history(self, history):
        self.history = history

    async def submit(self, text):
        self.number += 1
        message = uuid.uuid4().hex
        self.task = asyncio.create_task(self.generate(message, text))
        return message

    async def generate(self, message, text):
        ids = {"sessionId": self.session, "messageId": message, "turn": self.number}
        self.target = {**ids, "attemptId": message}
        await self.events.put({"event": "turn", **ids})
        await self.events.put({"event": "attempt", **self.target, "revision": 1})
        await self.events.put({"event": "delta", **self.target, "revision": 2, "text": "mock"})
        try:
            await asyncio.sleep(60 if text == "hold" else 0.03)
            terminal = {"kind": "completed", "cause": None, "messages": [{"messageId": uuid.uuid4().hex, "text": "mock reply"}]}
        except asyncio.CancelledError:
            terminal = {"kind": "aborted", "cause": "user", "messages": []}
        await self.events.put({"event": "terminal", **ids, **terminal})
        self.target = None

    async def next_event(self):
        return await self.events.get()

    async def read_prefix(self, target):
        return {"text": "mock", "cursor": 4} if self.target == target else None

    async def cancel(self, target):
        if self.target != target or self.task.done():
            return False
        self.task.cancel()
        return True

    async def authorize_tool(self, target):
        return False

    async def reconcile_session(self, session, targets):
        for target in targets:
            yield {"messageId": target["messageId"], "state": "unknown"}

    async def configure_fault(self, fault):
        raise ProtocolError("invalid_request")

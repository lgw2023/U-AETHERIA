"""Local preview supervisor. Descriptor capabilities separate UI decisions and capture results."""

import asyncio
from contextlib import suppress
from pathlib import Path
import hashlib
import os
import platform
import sys
import tempfile
import time

from .wire import ProtocolError, receive, send

DISCONNECT = (OSError, EOFError, ProtocolError, TimeoutError)
NATIVE = Path(__file__).resolve().parents[1] / "spikes" / "perception"


class PerceptionSupervisor:
    def __init__(self, config):
        self.config = config
        self.core = None
        self.active = {}
        self.pids = {}
        self.settings = None
        self.settings_task = None
        self.directory = config.state / "perception-bin"
        self.lock = asyncio.Lock()
        self.build_lock = asyncio.Lock()
        self.deadline = None

    async def binary(self, name):
        if sys.platform != "darwin":
            raise ProtocolError("unavailable")
        if getattr(self.config, "idle_helper", None):
            if name != "Provider":
                raise ProtocolError("unavailable")
            return self.config.idle_helper
        source = NATIVE / (name + ".m")
        digest = hashlib.sha256(
            source.read_bytes()
            + platform.release().encode()
            + platform.machine().encode()
        ).hexdigest()
        self.directory.mkdir(mode=0o700, exist_ok=True)
        path = self.directory / name
        stamp = path.with_suffix(".build")
        async with self.build_lock:
            if not path.is_file() or not stamp.is_file() or stamp.read_text() != digest:
                with tempfile.TemporaryDirectory(dir=self.directory) as build:
                    built = Path(build) / name
                    proc = await asyncio.create_subprocess_exec(
                        "/usr/bin/clang",
                        "-fobjc-arc",
                        "-Werror",
                        "-framework",
                        "AppKit",
                        "-framework",
                        "ApplicationServices",
                        str(source),
                        "-o",
                        str(built),
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL,
                    )
                    try:
                        if await proc.wait() != 0:
                            raise ProtocolError("unavailable")
                    finally:
                        if proc.returncode is None:
                            proc.kill()
                            await proc.wait()
                    os.replace(built, path)
                    stamp.write_text(digest)
        return path

    async def spawn(self, name):
        return await asyncio.create_subprocess_exec(
            await self.binary(name),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=65536,
        )

    async def stop_proc(self, proc):
        if not proc:
            return

        async def reap():
            if proc.returncode is None:
                proc.stdin.close()
                try:
                    await asyncio.wait_for(proc.wait(), 0.7)
                except TimeoutError:
                    with suppress(ProcessLookupError):
                        proc.kill()
            await proc.wait()

        # Revocation may cancel a collector already retiring on an invalid grant.
        # Keep ownership of the child until EOF or the bounded kill has completed.
        reaper = asyncio.create_task(reap())
        try:
            await asyncio.shield(reaper)
        finally:
            await reaper

    async def attach(self, core):
        self.core = core
        await self.sync()

    async def detach(self):
        self.core = None
        await self.sync()

    async def sync(self):
        async with self.lock:
            if self.deadline:
                self.deadline.cancel()
                self.deadline = None
            plan = (
                await self.core.call("_perception_plan")
                if self.core
                else {"grants": []}
            )
            wanted = {g["data_category"]: g for g in plan["grants"]}
            if plan.get("lease_remaining") is not None:
                loop = asyncio.get_running_loop()
                self.deadline = loop.call_later(plan["lease_remaining"], self.check_expiry)
            retired = []
            for cat, (version, task) in tuple(self.active.items()):
                row = wanted.get(cat, {})
                if (
                    row.get("version"),
                    row.get("guard_version"), row.get("context_version"),
                ) != version or task.done():
                    self.active.pop(cat)
                    task.cancel()
                    retired.append(task)
            await asyncio.gather(*retired, return_exceptions=True)
            for cat, g in wanted.items():
                if cat not in self.active:
                    self.active[cat] = (
                        (g["version"], g["guard_version"], g.get("context_version")),
                        asyncio.create_task(self.collect(self.core, cat, g)),
                    )

    def check_expiry(self):
        async def synchronize():
            with suppress(*DISCONNECT):
                await self.sync()
        asyncio.create_task(synchronize())

    async def collect(self, core, category, grant):
        delay = 0.15
        while self.core is core:
            proc = None
            binding = None
            try:
                binding = await core.call(
                    "_perception_begin",
                    {"category": category, "version": grant["version"],
                     **({"context_version": grant["context_version"]} if "context_version" in grant else {})},
                )
                async with asyncio.timeout(
                    max(0, grant["expires_at"] / 1000 - time.time())
                ):
                    proc = await self.spawn("Provider")
                    self.pids[category] = proc.pid
                    payload = {
                        **binding,
                        "synthetic_idle": getattr(self.config, "synthetic_idle", False),
                        "observation_types": [category],
                        "interval_s": self.config.perception_interval,
                        "idle_threshold_s": self.config.perception_idle,
                        "refresh_s": max(1, self.config.perception_ttl / 2000),
                    }
                    await send(
                        proc.stdin,
                        {"method": "perception.observation.start", "payload": payload},
                    )
                    while True:
                        frame = await receive(proc.stdout)
                        result = await core.call(
                            "_perception_sample", {"binding": binding, "frame": frame}
                        )
                        if result.get("reason") == "invalid_grant":
                            return
                        delay = 0.15
            except DISCONNECT:
                pass
            finally:
                try:
                    if binding:
                        with suppress(*DISCONNECT):
                            await core.call("_perception_end", {"binding": binding})
                finally:
                    try:
                        await self.stop_proc(proc)
                    finally:
                        self.pids.pop(category, None)
            if time.time() * 1000 >= grant["expires_at"] or not binding:
                return
            await asyncio.sleep(delay)
            delay = min(5, delay * 2)

    async def open_settings(self):
        async with self.lock:
            if self.settings and self.settings.returncode is None:
                await send(self.settings.stdin, {"focus": True})
                return
            self.settings = await self.spawn("Settings")
            self.settings_task = asyncio.create_task(self.serve_settings(self.settings))

    async def serve_settings(self, proc):
        methods = {"status", "change", "rule", "all"}
        try:
            while True:
                req = await receive(proc.stdout)
                verb = req.pop("method", None)
                core = self.core
                try:
                    if verb not in methods or not core:
                        raise ProtocolError("unavailable")
                    receipt = {}
                    if verb != "status":
                        transition = await core.call("_perception_" + verb, req)
                        receipt = {
                            "receipt": {
                                "action": req.get("action", verb),
                                **{
                                    k: transition[k]
                                    for k in ("permission_id", "version", "changed")
                                    if k in transition
                                },
                            }
                        }
                        await self.sync()
                    snapshot = await core.call("_perception_status")
                    await send(proc.stdin, {"result": snapshot, **receipt})
                except DISCONNECT as exc:
                    await send(
                        proc.stdin,
                        {
                            "error": "version_conflict"
                            if str(exc) == "version_conflict"
                            else "unavailable"
                        },
                    )
        except DISCONNECT:
            pass
        finally:
            await self.stop_proc(proc)

    async def pause(self):
        if not self.core:
            raise ProtocolError("unavailable")
        result = await self.core.call("_perception_all", {"action": "pause"})
        await self.sync()
        return result

    async def close(self):
        await self.detach()
        if self.settings_task:
            self.settings_task.cancel()
            await asyncio.gather(self.settings_task, return_exceptions=True)

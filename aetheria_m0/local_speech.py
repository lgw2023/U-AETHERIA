"""One cancellable memory-only PCM writer, scoped to the isolated mock process."""
import asyncio
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from time import monotonic_ns
from uuid import uuid4
import wave
import struct


def validate(raw):
    rate = int.from_bytes(raw[:4], "little")
    pcm = raw[4:]
    if (rate not in (16000, 22050, 24000, 44100, 48000) or len(pcm) % 2
            or not rate // 10 <= len(pcm) <= 60 * rate or not any(pcm)):
        raise ValueError("invalid PCM")
    out = BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", ""))
        stream.writeframes(pcm)
    return out.getvalue()


class Writer:
    """One child, one outstanding nonce. No queue and no retry on protocol errors."""
    idle = 24

    def __init__(self):
        self.child = self.timer = self.owner = self.reaping = None

        self.preparing = None
        self.epoch = 0
        self.stats = {}

    def prepare(self, executable):
        """No text parameter. Never wait in submit or queue multiple spawns."""
        if self.owner or self.child or self.preparing and not self.preparing.done():
            return
        self.stats = dict(prepare=monotonic_ns())
        self.preparing = asyncio.create_task(self._boot(executable, self.epoch))

    async def _boot(self, executable, epoch):
        try:
            if self.reaping:
                await self.reaping
            if epoch != self.epoch:
                return
            p = await asyncio.create_subprocess_exec(
                executable, "--ready", stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            self.stats["created"] = monotonic_ns()
            self.child = p
            if epoch != self.epoch:
                self.close()
                return
            if await asyncio.wait_for(p.stdout.readexactly(4), 5) != b"RD36":
                raise ValueError("invalid readiness")
            if epoch == self.epoch:
                self.stats["ready"] = monotonic_ns()
                self.timer = asyncio.get_running_loop().call_later(self.idle, self.close)
        except (OSError, ValueError, EOFError, asyncio.TimeoutError):
            self.close()

    def close(self):
        self.epoch += 1
        if self.timer:
            self.timer.cancel()
            self.timer = None
        p, self.child = self.child, None
        if p:
            if p.returncode is None:
                try:
                    p.kill()
                except ProcessLookupError:
                    pass
            self.reaping = asyncio.create_task(p.wait())

    async def read(self, job, executable, payload):
        if self.owner or not 1 <= len(payload) <= 512:
            raise ValueError("writer busy or input out of bounds")
        self.owner = job
        try:
            if self.preparing:
                await asyncio.shield(self.preparing)
                self.preparing = None
                job.times.update(self.stats)
        except BaseException:
            self.close()
            self.owner = None
            raise
        if self.timer:
            self.timer.cancel()
            self.timer = None
        try:
            if self.reaping:
                await self.reaping
            if job.cancelled:
                return
            if self.child and self.child.returncode is not None:
                self.child = None
            job.times["reused"] = self.child is not None and "ready" not in job.times
            if not self.child:
                self.child = await asyncio.create_subprocess_exec(
                    executable, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL)
            p = job.process = self.child
            job.times["spawn"] = monotonic_ns()
            if job.cancelled:
                self.close()
                return
            nonce = bytes.fromhex(job.key)
            job.times["dispatch"] = monotonic_ns()
            p.stdin.write(struct.pack("<16sI", nonce, len(payload)) + payload)
            await p.stdin.drain()
            raw = bytearray()
            while True:
                key, rate, n = struct.unpack("<16sII", await p.stdout.readexactly(24))
                if (key != nonce or job.cancelled or p is not self.child or n > 48000
                        or rate not in (16000, 22050, 24000, 44100, 48000)
                        or len(raw) + n * 2 > 60 * rate + 4):
                    raise ValueError("unexpected PCM block")
                prefix = rate.to_bytes(4, "little")
                if not raw:
                    raw.extend(prefix)
                if raw[:4] != prefix:
                    raise ValueError("sample rate changed")
                if not n:
                    break
                raw.extend(await p.stdout.readexactly(n * 2))
                job.times.setdefault("firstBlock", monotonic_ns())
                job.times["lastBlock"] = monotonic_ns()
            job.times["complete"] = monotonic_ns()
            job.data = validate(raw)
            job.digest = sha256(job.data).hexdigest()
            job.times["verified"] = monotonic_ns()
            self.timer = asyncio.get_running_loop().call_later(self.idle, self.close)
        except BaseException:
            self.close()
            raise
        finally:
            self.owner = None


class Job:
    def __init__(self, writer, text, identity, pool=None):
        self.pool = pool or Writer()
        self.identity = identity
        self.key = uuid4().hex
        self.offset = 0
        self.data = self.error = self.process = None
        self.times = dict(queued=monotonic_ns(), length=len(text))
        self.cancelled = False
        self.task = asyncio.create_task(self.render(writer, text))

    def cancel(self):
        self.cancelled = True
        self.data = None
        if self.pool.owner is self:
            self.pool.close()

    async def render(self, writer, text):
        try:
            if self.cancelled:
                return
            self.times["start"] = monotonic_ns()
            if text == "嗯，我想一想。":
                raise FileNotFoundError()
            await asyncio.wait_for(self.pool.read(self, writer, text.encode()), 11)
        except (OSError, ValueError, EOFError, asyncio.TimeoutError) as exc:
            self.error = type(exc).__name__
        finally:
            if self.pool.reaping:
                await self.pool.reaping
            self.times["released"] = monotonic_ns()

    def packet(self):
        result = dict(job=self.key, times=self.times.copy(), error=self.error)
        if self.data:
            chunk = self.data[self.offset:self.offset + 60000]
            result.update(offset=self.offset, chunk=b64encode(chunk).decode(),
                          sha256=self.digest, size=len(self.data))
            self.offset += len(chunk)
        return result

"""One cancellable memory-only PCM writer, scoped to the isolated mock process."""
import asyncio
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from time import monotonic_ns
from uuid import uuid4
import wave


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


class Job:
    def __init__(self, writer, text, identity):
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
        if self.process and self.process.returncode is None:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass

    async def render(self, writer, text):
        try:
            if self.cancelled:
                return
            self.times["start"] = monotonic_ns()
            # A deterministic unavailable-voice fixture exercises text fallback.
            if text == "嗯，我想一想。":
                raise FileNotFoundError()
            p = self.process = await asyncio.create_subprocess_exec(
                writer, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            self.times["spawn"] = monotonic_ns()
            if self.cancelled:
                self.cancel()
            raw, _ = await asyncio.wait_for(p.communicate(text.encode()), 11)
            self.times["complete"] = monotonic_ns()
            if self.cancelled:
                return
            if p.returncode:
                raise ValueError("writer failed")
            self.data = validate(raw)
            self.digest = sha256(self.data).hexdigest()
            self.times["verified"] = monotonic_ns()
        except (OSError, ValueError, asyncio.TimeoutError) as exc:
            self.error = type(exc).__name__
        finally:
            if self.process and self.process.returncode is None:
                self.process.kill()
                await self.process.wait()
            self.times["reaped"] = monotonic_ns()

    def packet(self):
        result = dict(job=self.key, times=self.times.copy(), error=self.error)
        if self.data:
            chunk = self.data[self.offset:self.offset + 60000]
            result.update(offset=self.offset, chunk=b64encode(chunk).decode(),
                          sha256=self.digest, size=len(self.data))
            self.offset += len(chunk)
        return result

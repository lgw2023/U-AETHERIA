"""Private chat invalidations. Snapshots remain on the authenticated RPC path."""
import asyncio

from .wire import ProtocolError, send

METHOD = "chat_notices"
VERSION = 1
MAX_FRAME = 1024
QUEUE_LIMIT = 64
PREFIX_INTERVAL = .040


class Publisher:
    """One coalesced pending notification, independent of the Core RPC writer."""

    def __init__(self, epoch):
        self.epoch = epoch
        self.cursor = 0
        self.revision = 0
        self.pending = asyncio.Event()
        self.reset = False
        self.enabled = False
        self.prefix_key = None
        self.prefix_time = 0.
        self.prefix_timer = None

    def changed(self, reset=False):
        self.revision += 1
        if self.enabled:
            self.reset |= reset
            self.pending.set()

    def prefix_changed(self, key):
        if not self.enabled:
            return
        loop = asyncio.get_running_loop()
        now = loop.time()
        if key != self.prefix_key or now >= self.prefix_time + PREFIX_INTERVAL:
            self.prefix_key = key
            self.flush_prefix()
        elif self.prefix_timer is None:
            self.prefix_timer = loop.call_at(self.prefix_time + PREFIX_INTERVAL, self.flush_prefix)

    def flush_prefix(self):
        if self.prefix_timer is not None:
            self.prefix_timer.cancel()
            self.prefix_timer = None
        self.prefix_time = asyncio.get_running_loop().time()
        self.pending.set()

    async def run(self, writer):
        try:
            while True:
                await self.pending.wait()
                self.pending.clear()
                reset, self.reset = self.reset, False
                self.cursor += 1
                await send(writer, {"event": METHOD, "epoch": self.epoch,
                                    "cursor": self.cursor, "reset": reset})
        except (EOFError, OSError, TimeoutError, ProtocolError):
            # A broken shared pipe must never leave a live stream with stale state.
            writer.transport.abort()
        finally:
            self.enabled = False
            if self.prefix_timer is not None:
                self.prefix_timer.cancel()


class Subscriber:
    def __init__(self, epoch, cursor):
        self.epoch, self.cursor = epoch, cursor
        self.queue = asyncio.Queue(QUEUE_LIMIT)
        self.closed = asyncio.Event()

    def offer(self, frame):
        if self.closed.is_set():
            return
        if (frame.get("epoch") != self.epoch or type(frame.get("cursor")) is not int
                or frame["cursor"] != self.cursor + 1 or type(frame.get("reset")) is not bool
                or set(frame) != {"event", "epoch", "cursor", "reset"} or self.queue.full()):
            self.closed.set()
            return
        self.cursor = frame["cursor"]
        self.queue.put_nowait(frame)

    async def relay(self, reader, writer):
        disconnected = asyncio.create_task(reader.read(1))
        stopped = asyncio.create_task(self.closed.wait())
        queued = None
        try:
            while True:
                queued = asyncio.create_task(self.queue.get())
                done, _ = await asyncio.wait((disconnected, stopped, queued),
                                             return_when=asyncio.FIRST_COMPLETED)
                if disconnected in done or stopped in done:
                    return
                await send(writer, queued.result())
        finally:
            tasks = (disconnected, stopped, queued)
            for task in tasks:
                if task is not None:
                    task.cancel()
            await asyncio.gather(*(task for task in tasks if task is not None), return_exceptions=True)

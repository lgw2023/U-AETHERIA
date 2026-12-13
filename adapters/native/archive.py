"""Bounded off-thread transport diagnostics. An incomplete archive fails acceptance."""

import json
from queue import Full, Queue
from threading import Thread
from time import monotonic_ns


class Archive:
    def __init__(self, stream, limit=16):
        self.pending = Queue(maxsize=limit)
        self.peak = self.dropped = self.batches = 0
        self.worst = 0
        self.error = None
        self.worker = Thread(target=self._write, args=(stream,), daemon=True)
        self.worker.start()

    def offer(self, batch):
        # Called under the existing service lock. The writer never takes it.
        try:
            self.pending.put_nowait(batch)
        except Full:
            self.dropped += len(batch)
        self.peak = max(self.peak, self.pending.qsize())

    def _write(self, stream):
        while (batch := self.pending.get()) is not None:
            if self.error is not None:
                continue
            try:
                start = monotonic_ns()
                stream.write(json.dumps(batch) + "\n")
                self.batches += 1
                self.worst = max(self.worst, (monotonic_ns() - start) / 1e6)
            except Exception as exc:
                self.error = exc

    def finish(self, suffix):
        # No request handlers remain. Only shutdown can wait on the sink.
        if suffix:
            self.pending.put(suffix)
        self.pending.put(None)
        self.worker.join()
        if self.error is not None:
            raise RuntimeError("transfer archive failed") from self.error
        if self.dropped:
            raise RuntimeError(
                f"incomplete transfer archive: {self.dropped} missing records"
            )
        return dict(
            batches=self.batches,
            maxWriteMs=self.worst,
            highWater=self.peak,
            capacity=self.pending.maxsize,
            dropped=self.dropped,
        )

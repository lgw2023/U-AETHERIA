"""Exclusive spans for the serial warm path. No query, IDs or text in output."""
from collections import Counter
from contextlib import contextmanager, ExitStack
from functools import wraps
from time import perf_counter_ns, thread_time_ns
from unittest.mock import patch
import asyncio
import sqlite3

from aetheria_m0 import continuity, evolution_projection, natural_context, hybrid_recall


class Timeline:
    def __init__(self):
        self.active = False

    def switch(self, label):
        wall, cpu = perf_counter_ns(), thread_time_ns()
        previous = self.label
        elapsed = wall - self.wall
        if previous in ("dispatch", "resume"):
            self.cost[previous] += elapsed
        else:
            running = min(elapsed, max(0, cpu - self.cpu))
            self.cost[previous] += running
            self.cost["db_wait" if previous.startswith("sqlite") else "off_cpu"] += elapsed-running
        self.wall, self.cpu, self.label = wall, cpu, label
        return previous

    def start(self):
        self.cost = Counter()
        self.label = "dependencies"
        self.active = True
        self.cpu = thread_time_ns()
        self.begin = self.wall = perf_counter_ns()

    def finish(self):
        self.switch("done")
        self.active = False
        return self.wall-self.begin, dict(self.cost)

    def wrap(self, fn, label):
        @wraps(fn)
        def call(*args, **kwargs):
            if not self.active:
                return fn(*args, **kwargs)
            old = self.switch(label)
            try:
                return fn(*args, **kwargs)
            finally:
                self.switch(old)
        return call

    @contextmanager
    def instrument(self, engine):
        timer = self
        connect = sqlite3.connect

        class Connection(sqlite3.Connection):
            def execute(self, sql, *args, **kwargs):
                if not timer.active:
                    return super().execute(sql, *args, **kwargs)
                transaction = sql.lstrip().upper().startswith(("BEGIN", "COMMIT", "ROLLBACK", "END"))
                old = timer.switch("sqlite_tx" if transaction else "sqlite_step")
                try:
                    return super().execute(sql, *args, **kwargs)
                finally:
                    timer.switch(old)

        loop = asyncio.get_running_loop()
        run = loop.run_in_executor

        def submit(pool, fn, *args):
            if not timer.active or pool is not engine.foreground:
                return run(pool, fn, *args)
            old = timer.switch("dispatch")

            def work():
                label = {"natural_rank": "rank", "scene_vectors": "scene"}.get(
                    getattr(fn, "__name__", ""), "embedding")
                timer.switch(label)
                try:
                    return fn(*args)
                finally:
                    timer.switch("resume")

            async def receive(future):
                try:
                    return await future
                finally:
                    timer.switch(old)
            return receive(run(pool, work))

        with ExitStack() as stack:
            stack.enter_context(patch.object(sqlite3, "connect", lambda path: connect(path, factory=Connection)))
            stack.enter_context(patch.object(loop, "run_in_executor", submit))
            for obj, name, label in (
                (natural_context, "natural_context", "context"),
                (natural_context, "compose", "serialization"),
                (evolution_projection, "project", "companionship"),
                (continuity, "valid_at_snapshot", "dependencies"),
                (hybrid_recall.Prepared, "project", "memory"),
            ):
                stack.enter_context(patch.object(obj, name, self.wrap(getattr(obj, name), label)))
            yield

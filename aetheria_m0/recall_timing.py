"""Opt-in numeric spans. Never retain queries, database rows or source identifiers."""
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from functools import wraps
from time import perf_counter_ns, thread_time_ns

_current = ContextVar("recall_timings", default=None)


@contextmanager
def sample():
    fields = dict(queue=0, onnx=0, invalidation=0, sqlite=0, evidence=0, rebuild=0)
    token = _current.set(fields)
    try:
        yield fields
    finally:
        _current.reset(token)


def measured(name):
    def decorate(func):
        @wraps(func)
        def call(*args, **kwargs):
            fields = _current.get()
            if fields is None:
                return func(*args, **kwargs)
            start, cpu = perf_counter_ns(), thread_time_ns()
            try:
                return func(*args, **kwargs)
            finally:
                fields[name] = fields.get(name, 0) + (perf_counter_ns() - start) // 1000
                fields[name+"_cpu"] = fields.get(name+"_cpu", 0) + (thread_time_ns() - cpu) // 1000
        return call
    return decorate


def rebuilding():
    fields = _current.get()
    if fields is not None:
        fields["rebuild"] += 1


def queued(func):
    fields = _current.get()
    if fields is None:
        return func
    context = copy_context()
    start = perf_counter_ns()

    @wraps(func)
    def run(*args):
        fields["queue"] += (perf_counter_ns() - start) // 1000
        try:
            return context.run(func, *args)
        finally:
            fields["_returned"] = perf_counter_ns()
    return run


def resumed():
    fields = _current.get()
    if fields is not None and "_returned" in fields:
        fields["resume"] = (perf_counter_ns() - fields.pop("_returned")) // 1000

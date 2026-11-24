"""Measure local synthetic image bytes over SCM_RIGHTS and one-use Host handles."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
from random import Random
import resource
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic, monotonic_ns
from uuid import uuid4

FRAME_LIMIT = 128 * 1024
SAMPLES = ((640, 360), (1280, 720))


class Broker:
    """Synthetic single-owner fixture. Scope is owner, permission version and generation."""

    def __init__(self):
        self.resources = {}

    def issue(self, scope, payload, ttl=5):
        key = uuid4().hex
        self.resources[key] = (scope, monotonic() + ttl, payload)
        return key

    def redeem(self, key, scope):
        resource = self.resources.get(key)
        if resource is None:
            return None
        expected, expires, payload = resource
        if monotonic() >= expires:
            del self.resources[key]
            return None
        if expected != scope:
            return None
        del self.resources[key]
        return payload

    def clear(self):
        self.resources.clear()


def peer(fd):
    with closing(socket.socket(fileno=fd)) as channel:
        channel.settimeout(8)
        header, descriptors, flags, _ = socket.recv_fds(channel, 32, 1)
        if len(descriptors) != 1 or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
            for descriptor in descriptors:
                os.close(descriptor)
            raise ValueError("Invalid descriptor message")
        with os.fdopen(descriptors[0], "rb") as source:
            size = int(header)
            if size not in {w * h * 4 for w, h in SAMPLES} or os.fstat(source.fileno()).st_size != size:
                raise ValueError("Unexpected synthetic image size")
            print(json.dumps({"sha256": sha256(source.read(size)).hexdigest(),
                              "receiver_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}))


def via_fd(payload, directory):
    sender, receiver = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    with sender, receiver, TemporaryFile(dir=directory) as stream:
        proc = subprocess.Popen([sys.executable, "-B", __file__, "--peer", str(receiver.fileno())],
                                pass_fds=(receiver.fileno(),), stdout=subprocess.PIPE, text=True)
        with proc:
            try:
                receiver.close()
                size = str(len(payload)).encode()
                start = monotonic_ns()
                stream.write(payload)
                stream.seek(0)
                socket.send_fds(sender, [size], [stream.fileno()])
                output, _ = proc.communicate(timeout=10)
                assert proc.returncode == 0
                row = json.loads(output)
                row.update(latency_ms=(monotonic_ns() - start) / 1e6, metadata_bytes=len(size))
                return row
            finally:
                if proc.poll() is None:
                    proc.kill()


def check_cleanup(directory, payload):
    cases = {}
    scope = ("synthetic-owner", 1, 1)
    broker = Broker()
    key = broker.issue(scope, payload)
    assert broker.redeem(key, ("wrong-owner", 1, 1)) is None
    assert broker.redeem(key, ("synthetic-owner", 2, 1)) is None
    assert broker.redeem(key, ("synthetic-owner", 1, 2)) is None
    assert broker.redeem(key, scope) is payload
    assert broker.redeem(key, scope) is None
    cases["scope_and_replay"] = True
    expired = broker.issue(scope, payload, ttl=0)
    assert broker.redeem(expired, scope) is None and not broker.resources
    cases["expiry"] = True
    for event in ("cancel", "revocation", "sleep", "user_switch", "core_restart", "host_restart"):
        key = broker.issue(scope, payload)
        broker.clear()  # Inject the boundary event into the fixture, then retry the old handle.
        assert not broker.resources and broker.redeem(key, scope) is None
        cases[event] = True
    with TemporaryFile(dir=directory) as stream:
        stream.write(payload)
        stream.seek(0)
        reserved = os.dup(stream.fileno())
    with os.fdopen(reserved, "rb") as retained:
        cases["retained_fd_survives_original_close"] = retained.read() == payload
    child_code = (
        "import sys,tempfile,random; "
        "f=tempfile.TemporaryFile(dir=sys.argv[1]); "
        "f.write(random.Random(36).randbytes(int(sys.argv[2]))); f.flush(); "
        "print('ready',flush=True); sys.stdin.read()"
    )
    with subprocess.Popen([sys.executable, "-c", child_code, directory, str(len(payload))], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as proc:
        try:
            assert proc.stdout.readline() == b"ready\n"
        finally:
            proc.kill()
            proc.wait(timeout=5)
        cases["sigkill_exit"] = proc.returncode
    cases["directory_entries_after_cleanup"] = len(list(Path(directory).iterdir()))
    assert cases["directory_entries_after_cleanup"] == 0
    return cases


def probe():
    rows = []
    with TemporaryDirectory(prefix="aeth-synthetic-transport-") as directory:
        for width, height in SAMPLES:
            payload = Random(36).randbytes(width * height * 4)
            assert len(payload) > FRAME_LIMIT
            expected = sha256(payload).hexdigest()
            fd = via_fd(payload, directory)
            assert fd["sha256"] == expected
            broker = Broker()
            start = monotonic_ns()
            scope = ("synthetic-owner", 1, 1)
            key = broker.issue(scope, payload)
            assert sha256(broker.redeem(key, scope)).hexdigest() == expected
            rows.append({"width": width, "height": height, "rgba_bytes": len(payload), "fd": fd,
                         "host_handle_metadata_bytes": len(key),
                         "in_process_handle_and_hash_ms": (monotonic_ns() - start) / 1e6})
        cleanup = check_cleanup(directory, payload)
    return {"samples": rows, "cleanup": cleanup, "frame_limit_bytes": FRAME_LIMIT,
            "process_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--peer", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.peer is not None:
        peer(args.peer)
    else:
        print(json.dumps(probe(), indent=2, sort_keys=True))

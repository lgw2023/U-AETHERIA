"""Synthetic two-process private stream experiment. No lease or model input."""

import json
import socket
import struct
import subprocess
import sys
import time
from .analysis import stats


def buffers(sock):
    return [
        sock.getsockopt(socket.SOL_SOCKET, k)
        for k in (socket.SO_SNDBUF, socket.SO_RCVBUF)
    ]


def responder(fd):
    with socket.socket(fileno=fd) as conn:
        while request := conn.recv(4, socket.MSG_WAITALL):
            (n,) = struct.unpack("!I", request)
            payload = bytes(n)
            conn.sendall(request)
            cpu = time.thread_time_ns()
            start = time.monotonic_ns()
            conn.sendall(payload)
            elapsed = time.monotonic_ns() - start
            conn.sendall(struct.pack("!QQ", elapsed, time.thread_time_ns() - cpu))


def probe(capacity):
    server, client = socket.socketpair()
    if capacity:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, capacity)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, capacity)
    conf = dict(server=buffers(server), client=buffers(client))
    fd = server.fileno()
    with (
        subprocess.Popen(
            [sys.executable, "-m", __spec__.name, str(fd)], pass_fds=(fd,)
        ) as child,
        client,
    ):
        server.close()
        client.settimeout(5)
        rows = []
        for n in (841, 55535, 93207, 96655, 196608):
            for pause in (0, 20):
                send, cpu, read, slept = [], [], [], []
                for _ in range(20):
                    request = struct.pack("!I", n)
                    client.sendall(request)
                    assert client.recv(4, socket.MSG_WAITALL) == request
                    before = time.monotonic_ns()
                    if pause:
                        time.sleep(pause / 1000)
                    start = time.monotonic_ns()
                    assert len(client.recv(n, socket.MSG_WAITALL)) == n
                    read.append((time.monotonic_ns() - start) / 1e6)
                    slept.append((start - before) / 1e6)
                    a, b = struct.unpack("!QQ", client.recv(16, socket.MSG_WAITALL))
                    send.append(a / 1e6)
                    cpu.append(b / 1e6)
                rows.append(
                    dict(
                        bytes=n,
                        pauseMs=pause,
                        actualPause=stats(slept),
                        send=stats(send),
                        cpu=stats(cpu),
                        read=stats(read),
                    )
                )
    assert child.returncode == 0
    return dict(buffers=conf, rows=rows)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        responder(int(sys.argv[1]))
    else:
        print(json.dumps([probe(0), probe(131072)], indent=2))

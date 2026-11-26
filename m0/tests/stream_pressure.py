"""Exercise both lossy transports independently, using the actual bridge and Peer."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import socket

from aetheria_m0.wire import FRAME, Peer, receive, send


async def exercise(mode, baseline):
    left, right = socket.socketpair()
    right.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
    env = dict(os.environ, AETHERIA_SPIKE_FD=str(right.fileno()), AETHERIA_SPIKE_SESSION="pressure",
               AETHERIA_SPIKE_EFFECTS="/dev/null", AETHERIA_M0="1")
    proc = await asyncio.create_subprocess_exec(shutil.which("node"), Path(__file__).with_name("stream_pressure_driver.mjs"),
        pass_fds=(right.fileno(),), env=env, stdin=-1, stdout=-1)
    right.close()
    reader, writer = await asyncio.open_connection(sock=left, limit=FRAME)
    queue = asyncio.Queue(64)
    peer = Peer(reader, writer, queue) if mode == "peer" else None
    seq = 0
    frames = []

    async def call(method, **fields):
        nonlocal seq
        if peer:
            result = await peer.call(method, fields)
            while not queue.empty():
                frames.append(queue.get_nowait())
            return result
        seq += 1
        await send(writer, dict(id=seq, method=method, **fields))
        while True:
            frame = await receive(reader)
            if frame.get("id") == seq:
                return frame["result"]
            frames.append(frame)

    async def drive(**frame):
        proc.stdin.write(json.dumps(frame).encode() + b"\n")
        await proc.stdin.drain()
        assert await proc.stdout.readline() == b"done\n"

    target = dict(sessionId="pressure", messageId="message", turn=1, attemptId="first")
    try:
        await drive(attemptId="first")
        await call("cancelTurn", sessionId="other")
        assert any(f["event"] == "attempt" for f in frames)
        pieces = ["舟🌊\n"[i % 3] for i in range(4000 if mode == "bridge" else 96)]
        if not peer:
            writer.transport.pause_reading()
        await drive(attemptId="first", pieces=pieces)
        if not peer:
            writer.transport.resume_reading()
        await call("cancelTurn", sessionId="other")
        seen = [f for f in frames if f["event"] == "delta"]
        assert 0 < len(seen) < len(pieces)
        if peer:
            assert len(seen) == 48
        result = dict(path=mode, emitted=len(pieces), delivered=len(seen), lost=len(pieces)-len(seen))
        if not baseline:
            body = "".join(pieces)
            for suffix in ("", "", "续🪸"):
                if suffix:
                    await drive(attemptId="first", pieces=[suffix])
                    body += suffix
                answer = await call("readPrefix", **target)
                assert answer["text"] == body and answer["cursor"] == len(body.encode("utf-16-le")) // 2
            await drive(attemptId="second")
            assert not (await call("readPrefix", **target))
            await drive(attemptId="second", pieces=["🪸" * 8001])
            capped = await call("readPrefix", **(target | {"attemptId": "second"}))
            assert capped["text"] == "🪸" * 8000 and capped["cursor"] == 16000
            result.update(verified_prefix=True, repeated=True, old_attempt_retired=True, bounded=True)
        return result
    finally:
        if peer:
            await peer.close()
        writer.close()
        await writer.wait_closed()
        proc.terminate()
        await proc.wait()


async def main(baseline):
    for mode in ("bridge", "peer"):
        print(json.dumps(await asyncio.wait_for(exercise(mode, baseline), 10)), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--baseline", action="store_true")
    asyncio.run(main(cli.parse_args().baseline))

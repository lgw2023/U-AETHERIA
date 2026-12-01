#!/usr/bin/env python3
"""Inherited pipe fixture. The native test supplies only idle/active via its private FIFO."""
import json
import os
from pathlib import Path
import select
import sys
import time


def main():
    payload = json.loads(sys.stdin.readline())["payload"]
    assert payload["idle_only"] and payload["observation_types"] == ["idle_state"]
    path = Path(__file__).with_name("fixture.fifo")
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    state = "active"
    try:
        while time.time_ns()//1_000_000 < payload["expires_at"]:
            print(json.dumps(dict(state="active",observed_at=time.time_ns()//1_000_000,payload=dict(state=state))),
                  flush=True)
            readable, _, _ = select.select([sys.stdin,fd],[],[],5)
            if sys.stdin in readable:
                return
            if fd in readable:
                state = os.read(fd, 64).decode().strip()
                assert state in ("idle","active")
    finally:
        os.close(fd)


if __name__ == "__main__":
    main()

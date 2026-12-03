"""macOS DNS-SD, LocalOnly interface. No advertisement on Wi-Fi."""

import os
import pty
import re
import select
import ssl
import subprocess
import time
from contextlib import contextmanager
from uuid import uuid4

from gateway import call
from test_spike import Spike

SERVICE = "_uae-spike._tcp"


@contextmanager
def event(args, pattern):
    reader, writer = pty.openpty()
    proc = subprocess.Popen(["dns-sd", "-lo", *args], stdout=writer, stderr=writer)
    os.close(writer)
    try:
        until = time.monotonic() + 8
        data = b""
        while time.monotonic() < until:
            if select.select([reader], [], [], 0.25)[0]:
                data += os.read(reader, 4096)
                found = re.search(pattern, data.decode(errors="replace"))
                if found:
                    yield found
                    return
        raise RuntimeError("DNS-SD event timed out")
    finally:
        proc.terminate()
        proc.wait(timeout=3)
        os.close(reader)


def main():
    fixture = Spike()
    name = "IOS13-" + uuid4().hex
    try:
        fixture.setUp()
        other = fixture.listener(ca=type(fixture.ca)())
        with event(
            ["-R", name, SERVICE, "local", str(other[1])], "registered and active"
        ):
            with event(["-B", SERVICE, "local"], name):
                with event(
                    ["-L", name, SERVICE, "local"], r"can be reached at .*?:(\d+) \("
                ) as found:
                    port = int(found.group(1))
                    assert port == other[1]
                    try:
                        call(
                            ("127.0.0.1", port), fixture.dns, fixture.root, "status", {}
                        )
                    except ssl.SSLCertVerificationError as exc:
                        print(
                            "LocalOnly register/browse/resolve port",
                            port,
                            "TLS rejection",
                            exc.verify_code,
                        )
                    else:
                        raise AssertionError("discovery granted identity")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    main()

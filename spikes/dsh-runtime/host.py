"""Host supervisor stand-in for process ownership, request scope and recovery."""
import json
import os
import secrets
import signal
import subprocess
import sys

from isolation import HERE, isolated_env
from wire import Reader, send


class Host:
    def __init__(self, root, configured=True, authenticate=True, scope="host"):
        self.token = secrets.token_urlsafe(32)
        self.seq = 0
        os_home = root / "host"
        env = isolated_env(os_home)
        read_fd, write_fd = os.pipe()
        with os.fdopen(write_fd, "w", encoding="ascii") as inherited:
            json.dump({"token": self.token, "scope": scope}, inherited)
        try:
            self.core = subprocess.Popen(
                [sys.executable, str(HERE / "core.py"), str(root), str(read_fd),
                 "configured" if configured else "unconfigured"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=os_home / "workspace", env=env, pass_fds=(read_fd,), start_new_session=True,
            )
        finally:
            os.close(read_fd)
        try:
            self.reader = Reader(self.core.stdout.fileno())
            self.generation = self.event("core_ready")["generation"]
            if authenticate:
                if not self.hello().get("ok"):
                    raise RuntimeError("Core rejected Host handshake")
                self.runtime = self.event("runtime_ready")
        except BaseException:
            self.close(graceful=False)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def event(self, event, **fields):
        return self.reader.until(lambda f: f["event"] == event
                                 and all(f.get(k) == v for k, v in fields.items()))

    def hello(self, **overrides):
        frame = {"method": "hello", "version": 1, "seq": 0, "token": self.token,
                 "generation": self.generation, **overrides}
        send(self.core.stdin, frame)
        return self.event("response", seq=0)

    def ask(self, method, **fields):
        self.seq += 1
        frame = {"method": method, "generation": self.generation,
                 "seq": self.seq, **fields}
        send(self.core.stdin, frame)
        return self.event("response", seq=frame["seq"])

    def close(self, graceful=True):
        with self.core:
            if self.core.poll() is not None:
                return
            if graceful:
                # EOF lets Core stop the owned runtime. The deadline is enforced
                # even if Core hangs before it can consume shutdown.
                self.core.stdin.close()
                try:
                    self.core.wait(timeout=2)
                    return
                except subprocess.TimeoutExpired:
                    pass
            try:
                os.killpg(self.core.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.core.wait(timeout=2)

"""macOS resident pet launcher. Window preferences and asset bindings live in the private UI directory."""

import argparse
import asyncio
from collections import deque
from contextlib import ExitStack, contextmanager, suppress
import fcntl
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time

from portraits import add_appearance_argument
from run import HERE, bridge
from assets import Catalog

sys.path.insert(0, str(HERE.parents[1]))
from aetheria_m0.__main__ import request
from aetheria_m0.discovery_credentials import PROVIDERS, deliver, launch_pipe, managed_mode
from aetheria_m0.wire import ProtocolError


class RendererStop(threading.Event):
    """Wake the launcher for renderer exit or a stop without timed PID probes."""

    def __init__(self):
        super().__init__()
        self._changes = threading.RLock()
        self._watch = None

    def wake(self):
        with self._changes:
            if self._watch is not None:
                with suppress(BlockingIOError):
                    os.write(self._watch, b"\0")

    def set(self):
        super().set()
        self.wake()

    def wait_for_renderer(self, proc, runtime):
        with ExitStack() as stack:
            wake_reader, wake_writer = os.pipe()
            stack.callback(os.close, wake_writer)
            stack.callback(os.close, wake_reader)
            os.set_blocking(wake_writer, False)
            os.set_blocking(wake_reader, False)
            watch = select.kqueue()
            stack.callback(watch.close)
            watch.control([select.kevent(wake_reader, filter=select.KQ_FILTER_READ,
                                         flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR)], 0)
            stopped = select.kevent(proc.pid, filter=select.KQ_FILTER_PROC,
                                    flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                    fflags=select.KQ_NOTE_EXIT)
            try:
                watch.control([stopped], 0)
            except ProcessLookupError:
                proc.wait()
                return
            with self._changes:
                self._watch = wake_writer
            runtime.on_quit = self.wake
            try:
                while not self.is_set() and not runtime.quit and proc.poll() is None:
                    watch.control(None, 2)
                    with suppress(BlockingIOError):
                        os.read(wake_reader, 4096)
            finally:
                runtime.on_quit = None
                with self._changes:
                    self._watch = None


class Runtime:
    """A bounded event view for the current launch. The optional trace has no bridge or asset URLs."""

    def __init__(self, args, trace=None):
        self.args = args
        self.trace = trace
        self.events = deque(maxlen=512)
        self.actions = deque()
        self.lock = threading.Lock()
        self.last_sample = -float("inf")
        self.last_health = {}
        self.started = time.monotonic()
        self.process = None
        self.quit = False
        self.on_quit = None
        self.sequence = 0

    def record(self, data):
        with self.lock:
            self.sequence += 1
            row = dict(
                data,
                seq=self.sequence,
                elapsed_ms=round(1000 * (time.monotonic() - self.started), 2),
                wall_ms=time.time_ns() // 1_000_000,
                pid=self.process.pid if self.process else None,
            )
            row.pop("uptime_ms", None)
            self.events.append(row)
            if self.trace:
                self.trace.write(json.dumps(row, separators=(",", ":")) + "\n")
                self.trace.flush()
            if data.get("kind") == "quit_requested":
                self.quit = True
                if self.on_quit:
                    self.on_quit()

    def recent(self, after=0):
        with self.lock:
            return [r for r in self.events if r["seq"] > after]

    def health(self):
        info = {}
        if self.args.core_state:
            try:
                info = asyncio.run(request(self.args.core_state, "status"))
            except (OSError, ProtocolError, TimeoutError, EOFError):
                pass
        return {
            **({"perception": info["perception"]} if getattr(self.args, "perception_preview", False) and "perception" in info else {}),
            "host": "online" if info.get("host_pid") else "unavailable",
            "core": "online" if info.get("core_pid") else "unavailable",
            **{
                key: info.get(key)
                for key in ("host_pid", "core_pid", "dsh_pid", "runtime")
            },
        }

    def poll(self):
        health = self.health()
        now = time.monotonic()
        sample = (
            self.trace is not None
            and now - self.last_sample >= self.args.sample_interval
        )
        if sample:
            self.last_sample = now
        if sample or self.last_health != health:
            self.record({"kind": "health", **health})
            self.last_health = health
        action = self.actions.popleft() if self.actions else None
        if action:
            self.record({"kind": "control_dispatch", "action": action})
        return {"health": health, "sample": sample, "action": action}


def build(args, directory):
    env = os.environ.copy()
    if args.backend == "web":
        env.pop("CUBISM_NATIVE_ROOT", None)
    elif not env.get("CUBISM_NATIVE_ROOT") or not args.model:
        raise ValueError("Metal requires the pinned SDK and a local model")
    command = [HERE / "apple/build.sh", "macos", directory, "pet"]
    if args.probe:
        command.append("instrumentation")
    subprocess.run(command, env=env, check=True)
    return directory / "AetheriaPet.app/Contents/MacOS/AetheriaPet"


@contextmanager
def renderer(args, runtime, binary, catalog):
    args.pet_runtime = runtime
    with bridge(args, catalog) as (url, _, _, _):
        command = [
            binary,
            "-spikeURL",
            url,
            "-petPreferences",
            args.state / "window.plist",
        ]
        if args.chat_app:
            command.extend(["-petChatApp", args.chat_app])
        bundled = getattr(args, "bundled", False)
        if bundled:
            command += ["-parentPipe", "YES"]
        # Standalone developer launches can also own a live Host. Keep route keys out of AppKit/WebKit.
        renderer_env = child_environment(False) if bundled else {
            key: value for key, value in os.environ.items()
            if key not in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "huawei_dashscope") and not re.fullmatch(r"AETHERIA_[A-Z0-9_]{1,60}_KEY", key)
        }
        proc = subprocess.Popen(command, stdin=subprocess.PIPE if bundled else None, env=renderer_env)
        runtime.process = proc
        runtime.record({"kind": "process_started", "backend": args.backend})
        try:
            yield proc
        finally:
            if proc.stdin:
                proc.stdin.close()
            elif proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            runtime.record({"kind": "process_ended", "returncode": proc.returncode})


def child_environment(credentials):
    env = {name: os.environ[name] for name in ("HOME", "TMPDIR", "LANG", "USER", "LOGNAME")
           if name in os.environ}
    if credentials:
        env.update({k: v for k, v in os.environ.items() if re.fullmatch(r"AETHERIA_[A-Z0-9_]{1,60}_KEY", k)})
    return dict(env, PATH="/usr/bin:/bin", PYTHONNOUSERSITE="1")


@contextmanager
def owned_host(args):
    proc = None
    if args.start_host:
        if not args.core_state:
            raise ValueError("--start-host requires an isolated --core-state")
        bundled = getattr(args, "bundled", False)
        cmd = [
            sys.executable,
            *(["-S", "-E"] if bundled else []),
            "-B",
            "-m",
            "aetheria_m0",
            "--state",
            args.core_state,
            "start",
            "--adapter",
            args.start_host,
        ]
        if helper := getattr(args, "idle_helper", None):
            cmd.extend(["--idle-helper", str(helper)])
            if getattr(args, "synthetic_idle", False):
                cmd.append("--synthetic-idle")
        if getattr(args, "perception_preview", False):
            cmd.append("--perception-preview")
        if interval := getattr(args, "proactive_test_interval", None):
            if args.start_host != "live":
                cmd.append("--fixture-faults")
            cmd.extend(["--proactive-test-interval", str(interval)])
        if getattr(args, "cognitive_context_preview", False):
            cmd.append("--cognitive-context-preview")
        if args.start_host in ("dsh", "live"):
            if not (args.node and args.dsh):
                raise ValueError("DSH requires --node and --dsh")
            cmd.extend(["--node", args.node, "--dsh", args.dsh])
            if args.provider_port is not None:
                cmd.extend(["--provider-port", str(args.provider_port)])
        host_env = None
        if bundled:
            selected = vars(args).pop("host_credentials", None)
            host_env = dict(child_environment(selected is None), AETHERIA_HOST_PARENT_PIPE="1")
            if not managed_mode(args.core_state):
                for _, ref, _, _ in PROVIDERS.values():
                    if ref in os.environ:
                        host_env[ref] = os.environ[ref]
            if selected is not None:
                host_env.update(selected)
                selected.clear()
        discovery = vars(args).pop("discovery_credential", None) if bundled else None
        with launch_pipe(discovery) as (handoff_env, fds, handoff):
            proc = subprocess.Popen(cmd, cwd=HERE.parents[1], stdin=subprocess.PIPE if bundled else None,
                                    env={**host_env, **handoff_env} if host_env is not None else None, pass_fds=fds)
            with suppress(BrokenPipeError):
                deliver(handoff)
        if host_env is not None:
            host_env.clear()
        if discovery is not None:
            discovery.clear()
    try:
        if proc:
            end = time.monotonic() + 18
            while time.monotonic() < end:
                if getattr(args, "stop_event", None) and args.stop_event.is_set():
                    raise InterruptedError("启动已取消")
                if proc.poll() is not None:
                    raise RuntimeError("owned Host could not start")
                try:
                    if (
                        asyncio.run(request(args.core_state, "status")).get("host_pid")
                        == proc.pid
                    ):
                        break
                except (OSError, TimeoutError, ProtocolError):
                    pass
                time.sleep(0.1)
            else:
                raise TimeoutError("Host readiness")
        yield proc
    finally:
        if proc and proc.stdin:
            proc.stdin.close()
            proc.wait(timeout=20)
        elif proc and proc.poll() is None:
            # Signal exactly the Host we launched. Its normal supervisor shuts down Core/DSH.
            proc.terminate()
            proc.wait(timeout=20)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.set_defaults(
        platform="macos",
        pet=True,
        probe=False,
        interactive=True,
        frames=90,
        display_probe=False,
    )
    p.add_argument(
        "--state",
        type=Path,
        default=Path.home() / "Library/Application Support/U-AETHERIA/PetWindow",
    )
    p.add_argument("--install-base-motion", type=Path, metavar="SAMPLE_JSON")
    p.add_argument("--install-work-motion", type=Path, metavar="SAMPLE_JSON")
    p.add_argument("--install-base", type=Path, metavar="SAMPLE_JSON")
    p.add_argument("--install-work", type=Path, metavar="SAMPLE_JSON")
    add_appearance_argument(p)
    p.add_argument("--backend", choices=("web", "metal"), default="web")
    p.add_argument("--model", type=Path, action="append", default=[])
    p.add_argument("--package", type=Path, action="append", default=[])
    p.add_argument("--libs", type=Path)
    p.add_argument("--core-state", type=Path)
    p.add_argument("--character", default="local-avatar")
    p.add_argument("--conversation")
    p.add_argument("--operation")
    p.add_argument("--start-host", choices=("mock", "dsh", "live"))
    p.add_argument("--dsh", type=Path)
    p.add_argument("--node", type=Path)
    p.add_argument("--provider-port", type=int)
    p.add_argument("--cognitive-context-preview", action="store_true", help="enable cognitive context on the owned loopback DSH Host")
    p.add_argument(
        "--chat-app", type=Path, help="explicit installed macOS chat application"
    )
    p.add_argument("--perception-preview", action="store_true", help="show local L1 controls; requires individual grants")
    p.add_argument("--trace", type=Path)
    p.add_argument("--sample-interval", type=float, default=30)
    return p


def main(args):
    if args.perception_preview and not args.core_state:
        raise ValueError("--perception-preview requires a private --core-state")
    if (args.operation and not args.conversation) or (args.conversation and not args.core_state):
        raise ValueError("a bound conversation requires a Core and an operation requires a conversation")
    if args.conversation and args.character == "local-avatar":
        raise ValueError("a bound conversation requires --character with its Core character ID")
    if not 1 <= args.sample_interval <= 600:
        raise ValueError("--sample-interval must be between 1 and 600 seconds")
    if args.chat_app and (args.chat_app.suffix != ".app" or not args.chat_app.is_dir()):
        raise ValueError("chat application unavailable")
    os.umask(0o077)
    args.state.mkdir(mode=0o700, exist_ok=True, parents=True)
    st = args.state.lstat()
    if args.state.is_symlink() or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("window preferences require a private directory")
    quit_signal = RendererStop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: quit_signal.set())
    with (
        (args.state / "pet.lock").open("a") as lock,
        tempfile.TemporaryDirectory(prefix="aeth-pet-") as temp,
    ):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        catalog = Catalog(args.state / "assets")
        from static_outfits import StaticPackages
        static = StaticPackages(args.state / "static-packages")
        for outfit in ("base", "work"):
            sample = getattr(args, "install_" + outfit)
            if sample:
                static.install(outfit, sample)
        from work_motion import MOTIONS, MotionPackage
        for outfit, sample in (("base", args.install_base_motion), ("work", args.install_work_motion)):
            if sample:
                MotionPackage(static, MOTIONS[outfit]).install(sample)
        binary = build(args, Path(temp))
        with owned_host(args), (args.trace or Path(os.devnull)).open("w") as stream:
            runtime = Runtime(args, stream if args.trace else None)
            runtime.record(
                {"kind": "stage", "stage": "launcher_ready", **runtime.health()}
            )
            supervise(args, runtime, binary, catalog, quit_signal)


def supervise(args, runtime, binary, catalog, quit_signal, restart=None):
    failures = deque()
    while not runtime.quit and not quit_signal.is_set():
        with renderer(args, runtime, binary, catalog) as proc:
            quit_signal.wait_for_renderer(proc, runtime)
        if proc.returncode == 0 or runtime.quit or quit_signal.is_set():
            break
        now = time.monotonic()
        failures.append(now)
        while failures and failures[0] < now - 60:
            failures.popleft()
        if len(failures) >= 3:
            raise RuntimeError(
                "renderer repeatedly exited; last confirmed binding retained"
            )
        if restart:
            runtime = restart(runtime)
    return runtime


if __name__ == "__main__":
    main(parser().parse_args())

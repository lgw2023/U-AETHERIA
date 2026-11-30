"""Private stdin/stdout protocol between the native starter and its bundled launcher."""
import asyncio
from contextlib import nullcontext
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
CODE = HERE.parents[2]
RESOURCES = CODE.parent
CONTENTS = RESOURCES.parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(CODE)]

from dependencies import digest, inspect
from pet_window import Catalog, Runtime, owned_host, parser, supervise
from aetheria_m0.__main__ import request
from aetheria_m0.host import SOCKET, secure_root
from aetheria_m0.wire import ProtocolError

OUTPUT = threading.Lock()


def emit(kind, **fields):
    with OUTPUT:
        print(json.dumps(dict(kind=kind, **fields)), flush=True)


def private(path, create=False):
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("目录需归当前用户所有且权限为 0700，请核对所选目录")


def verify():
    manifest = json.loads((RESOURCES/"build.json").read_bytes())
    deps = manifest["dependencies"]
    actual = inspect(*(Path(deps[k]["path"]) for k in ("python", "node", "dsh")), deps["dsh"]["required"])
    if actual != deps:
        raise ValueError("本机运行时身份已变化，请用当前路径重新准备应用")
    renderer = manifest["renderer"]
    if digest(CONTENTS/renderer["path"]) != renderer["sha256"] or any(
        digest(CODE/p) != h for p, h in manifest["files"].items()
    ):
        raise ValueError("应用文件与构建清单不一致，请重新准备应用")
    return manifest


def canonical(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError("请输入资料目录的绝对路径")
    path = path.resolve()
    # Darwin volumes can accept several spellings of the same directory entry.
    if hasattr(fcntl, "F_GETPATH"):
        parent = path
        while not parent.exists():
            parent = parent.parent
        fd = os.open(parent, os.O_RDONLY)
        try:
            physical = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0", 1)[0]
        finally:
            os.close(fd)
        path = Path(os.fsdecode(physical)) / path.relative_to(parent)
    if path.is_relative_to(CONTENTS.parent) or len(os.fsencode(path / SOCKET)) > 103:
        raise ValueError("请选择应用包外的较短路径（含 /host.sock 最多 103 个编码字节）")
    return path


def profile(root, core, mode, identity):
    if not isinstance(identity, str):
        raise ValueError("配置 ID 损坏，请核对原资料路径")
    if mode not in ("owned", "attach"):
        raise ValueError("请选择连接方式")
    core = canonical(core)
    key = sha256(os.fsencode(core)).hexdigest()
    return dict(id=str(UUID(identity)), core=str(core), mode=mode, ui=str(root/"ui"/key),
                runtime_manifest="Contents/Resources/build.json")


def load(root, filename="profile.json"):
    path = root / filename
    if not path.exists() and not path.is_symlink():
        return None
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077 or st.st_uid != os.getuid():
        raise ValueError("配置权限不合格，请修复 profile.json 权限")
    try:
        data = json.loads(path.read_bytes())
        if data == profile(root, data["core"], data["mode"], data["id"]):
            return data
    except (ValueError, TypeError, KeyError, RuntimeError):
        pass
    raise ValueError("配置损坏，请核对原资料路径，再保存修复")


def save(root, data, filename="profile.json"):
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
        try:
            tmp.write(json.dumps(data, ensure_ascii=False).encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, root/filename)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def preflight(data, restoring):
    core = Path(data["core"])
    if data["mode"] == "attach":
        secure_root(core, create=False)
        state = asyncio.run(request(core, "status"))
        if not state.get("core_pid"):
            raise ValueError("已找到 Host，Core 不可用，请检查后重连")
        return
    if restoring and not (core/"core.sqlite").is_file():
        raise ValueError("原 Core 数据库缺失，请核对资料路径或恢复备份")
    secure_root(core, create=True)
    if (core/SOCKET).exists():
        try:
            asyncio.run(request(core, "status"))
        except (OSError, EOFError, ProtocolError, TimeoutError):
            pass  # Host's own exclusive lock arbitrates a stale socket and startup races.
        else:
            raise ValueError("此目录已有 Host，请选择「连接已有 Host」")
    if not (core/"core.sqlite").is_file() and any(core.iterdir()):
        raise ValueError("新建资料请选择空的私有目录，恢复资料请选择含 core.sqlite 的原目录")


class LocalRuntime(Runtime):
    def __init__(self, args, trace):
        super().__init__(args, trace)
        self.generation = uuid4().hex
        self.fence = threading.Lock()
        self.active = True

    def retire(self):
        with self.fence:
            self.active = False

    def record(self, data):
        with self.fence:
            if not self.active:
                return
            super().record(dict(data, launch_generation=self.generation))
            if data.get("kind") == "health":
                emit("health", **{k: v for k, v in data.items() if k != "kind"})

    def health(self):
        # Reuse the single existing status read in the pet control loop.
        try:
            state = asyncio.run(request(self.args.core_state, "status"))
        except (OSError, ProtocolError, EOFError, TimeoutError):
            state = {}
        route = state.get("route") or {}
        return dict(host="online" if state.get("host_pid") else "unavailable",
                    core="online" if state.get("core_pid") else "unavailable",
                    **{k: state.get(k) for k in ("host_pid", "core_pid", "dsh_pid", "runtime", "adapter")},
                    remaining_calls=route.get("remaining_calls"), grant=bool(route.get("grant")))


class Session:
    def __init__(self, root, build):
        self.root, self.build = root, build
        self.saved = None
        self.thread = self.runtime = None
        self.stop = threading.Event()
        try:
            self.saved = load(root)
            if self.saved is None and (root/"profile-backup.json").exists():
                raise ValueError("启动配置缺失，请核对原资料路径")
        except (ValueError, OSError) as exc:
            try:
                self.saved = load(root, "profile-backup.json")
            except (ValueError, OSError):
                self.saved = None
            message = "已读取最近一次配置备份。请核对原资料目录，再保存修复。" if self.saved else str(exc)
            emit("profile", profile=self.saved, error=message)
        else:
            emit("profile", profile=self.saved)

    def launch(self, command):
        if self.thread and self.thread.is_alive():
            return
        self.stop.clear()
        self.thread = threading.Thread(target=self.run, args=(command,))
        self.thread.start()

    def run(self, command):
        runtime = None
        try:
            verify()
            core = canonical(command["core"])
            if core == self.root or core.is_relative_to(self.root/"ui") or self.root.is_relative_to(core):
                raise ValueError("请选择独立的 Core 资料目录")
            data = profile(self.root, core, command["mode"], (self.saved or {}).get("id") or str(uuid4()))
            restoring = self.saved and self.saved["core"] == str(core)
            preflight(data, restoring)
            if self.stop.is_set():
                return
            ui = Path(data["ui"])
            private(ui.parent, True)
            private(ui, True)
            deps = self.build["dependencies"]
            args = parser().parse_args(["--state", str(ui), "--core-state", str(core)])
            args.node, args.dsh = (Path(deps[k]["path"]) for k in ("node", "dsh"))
            args.start_host = "live" if data["mode"] == "owned" else None
            args.art_pack = Path(self.build["art_pack"])
            args.bundled, args.stop_event = True, self.stop
            args.probe = self.build["renderer"]["mode"] == "instrumentation"
            stream = (self.root/"trace.jsonl").open("a") if args.probe else nullcontext(None)
            with stream as trace, (ui/"pet.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                save(self.root, data, "profile-backup.json")
                save(self.root, data)
                self.saved = data
                emit("saved", profile=data)
                with owned_host(args) as host_process:
                    runtime = LocalRuntime(args, trace)
                    self.runtime = runtime
                    binary = CONTENTS / self.build["renderer"]["path"]
                    def restart(previous):
                        previous.retire()
                        self.runtime = LocalRuntime(args, trace)
                        self.runtime.sequence = previous.sequence
                        return self.runtime

                    try:
                        runtime = supervise(args, runtime, binary, Catalog(ui/"assets"), self.stop, restart)
                    finally:
                        self.runtime.retire()
            save(self.root, dict(generation=runtime.generation, mode=data["mode"],
                                 owned_host_pid=host_process.pid if host_process else None,
                                 owned_host_exit=host_process.returncode if host_process else None,
                                 renderer_pid=runtime.process.pid if runtime.process else None,
                                 renderer_exit=runtime.process.returncode if runtime.process else None),
                 "connection-exit.json")
            emit("stopped", quit=bool(runtime and runtime.quit))
        except (OSError, RuntimeError, EOFError, ValueError, ProtocolError) as exc:
            errors = {"state_directory_must_be_private": "Core 目录须归当前用户所有，权限 0700",
                      "owned Host could not start": "Host 启动失败，请确认目录及运行中的 Host",
                      "Host readiness": "Host 握手超时，请检查本机资料后重连",
                      "renderer repeatedly exited; last confirmed binding retained":
                          "桌宠连续退出，已结束本次连接。可核对本机应用后重连，原绑定已保留"}
            message = errors.get(str(exc), str(exc))
            if isinstance(exc, (FileNotFoundError, ConnectionRefusedError)):
                message = "指定目录或 Host 不可用，请核对路径及 Host 状态"
            emit("stopped", error=message)
        except Exception as exc:
            emit("stopped", error=f"本机连接失败（{type(exc).__name__}），请检查资料和依赖后重试")
        finally:
            self.runtime = None

    def serve(self):
        try:
            for line in sys.stdin:
                command = json.loads(line)
                op = command.get("action")
                if op == "launch":
                    self.launch(command)
                elif op == "quit":
                    break
                elif self.runtime and op == "chat":
                    self.runtime.actions.append("local_chat")
                elif self.runtime and op == "probe" and self.runtime.args.probe:
                    self.runtime.actions.append(command["value"])
        finally:
            self.stop.set()
            if self.thread:
                self.thread.join()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        root = Path(sys.argv[1]).resolve()
        private(root)
        build = verify()
        # Packaged outfit verifiers invoke Node by name in the Finder launch environment.
        node_dir = Path(build["dependencies"]["node"]["path"]).parent
        os.environ["PATH"] = os.pathsep.join((str(node_dir), os.environ.get("PATH", os.defpath)))
        Session(root, build).serve()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        emit("repair", error=str(exc))

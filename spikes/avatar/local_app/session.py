"""Private stdin/stdout protocol between the native starter and its bundled launcher."""
import asyncio
from contextlib import nullcontext
import fcntl
from hashlib import sha256
import json
import os
import queue
import sqlite3
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
from uuid import UUID, uuid4

HERE = Path(__file__).resolve().parent
CODE = HERE.parents[2]
RESOURCES = CODE.parent
CONTENTS = RESOURCES.parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(CODE)]

import credentials
import discovery
from aetheria_m0 import discovery_credentials as discovery_config
from aetheria_m0.credential_binding import database_scope
from aetheria_m0.credential_binding import BINDING, GENERATION, REVIEWED_REVISION, SELECTION, SQLITE_FLAG
from dependencies import LOCK_RESOURCE, digest, inspect
from pet_window import RendererStop, Catalog, Runtime, owned_host, parser, supervise
from aetheria_m0.__main__ import request
from aetheria_m0.identity import Rejected
from aetheria_m0.host import SOCKET, secure_root
from aetheria_m0.wire import ProtocolError, RequestRejected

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
    actual = inspect(*(Path(deps[k]["path"]) for k in ("python", "node", "dsh")), deps["dsh"]["required"], RESOURCES / LOCK_RESOURCE)
    if actual != deps:
        raise ValueError("本机运行时身份已变化，请用当前路径重新准备应用")
    helper = manifest["idle_helper"]
    if digest(CONTENTS/helper["path"]) != helper["sha256"]:
        raise ValueError("空闲感知组件与构建清单不符")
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
            directory = os.open(root, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def select_social_profile(root, core, stop):
    # The active selection survives normal restarts. Selecting another data directory
    # rotates it, even when the user subsequently returns to the first directory.
    path = root / "social-selection.json"
    previous = json.loads(path.read_bytes()) if path.exists() else {}
    if previous.get("core") != str(core):
        previous = dict(core=str(core), selection=uuid4().hex)
        save(root, previous, path.name)
    deadline = time.monotonic() + 15
    while True:
        try:
            owner = asyncio.run(request(core, "owner"))
            break
        except RequestRejected as exc:
            if str(exc) != "unavailable" or time.monotonic() >= deadline:
                raise
            if stop.wait(.1):
                raise InterruptedError("启动已取消")
    if owner.get("social_companion") == 1:
        asyncio.run(request(core, "social_select_profile", owner_id=owner["owner_id"], selection=previous["selection"]))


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
                    **{k: state.get(k) for k in ("host_pid", "core_pid", "dsh_pid", "runtime", "adapter", "credential_loaded", "memory_api_service",
                                          "text_executor", "route_ready", "text_worker_pid", "text_worker_ready")},
                    remaining_calls=route.get("remaining_calls"), grant=bool(route.get("grant")))


class Session:
    def __init__(self, root, build):
        self.root, self.build = root, build
        self.saved = None
        self.thread = self.runtime = None
        self.stop = RendererStop()
        self.host_process = self.preview = self.editor = None
        self.discovery_preview = self.discovery_editor = self.discovery_pending = None
        self.load_reply = queue.Queue(maxsize=1)
        self.load_ticket = None
        self.probe = build["renderer"]["mode"] == "instrumentation"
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

    def load_credentials(self, data):
        ui = Path(data["ui"])
        try:
            selected = credentials.selection(data)
        except (ValueError, KeyError, sqlite3.Error):
            emit("credential_notice", message=credentials.STALE)
            return {BINDING:"null"}
        if selected is None:
            return None
        reply = self.fetch_item(selected["account"])
        env = {BINDING:json.dumps(selected["target"]), GENERATION:reply.get("generation", ""),
               REVIEWED_REVISION:selected["revision"], SELECTION:selected["review_key"]}
        # Node enabled its built-in SQLite module by default in 22.13 / 23.4.
        version = self.build["dependencies"]["node"]["version"].removeprefix("v").split(".")
        major, minor = map(int, version[:2])
        if (major == 22 and minor < 13) or (major == 23 and minor < 4):
            env[SQLITE_FLAG] = "1"
        if reply.get("state") == "ok":
            env[selected["target"]["credential_ref"]] = reply.pop("key")
        journal = self.journal(ui, selected)
        _, stamp = credentials.mutation_stamp(data["core"], selected["account"], self.probe)
        note = credentials.reconciliation(journal, reply["state"], env[GENERATION], stamp)
        emit("selection", selected=selected, state=reply["state"], recovery=note)
        return env

    def fetch_item(self, account, *, domain="text"):
        self.load_ticket = uuid4().hex
        emit("load_item", account=account, ticket=self.load_ticket, domain=domain)
        try:
            deadline = time.monotonic() + 15
            while not self.stop.is_set() and time.monotonic() < deadline:
                try:
                    reply = self.load_reply.get(timeout=.25)
                except queue.Empty:
                    continue
                if reply.get("ticket") == self.load_ticket:
                    return reply
            raise InterruptedError("启动已取消")
        finally:
            self.load_ticket = None

    def load_discovery(self, core):
        row = discovery.read(core) if discovery_config.managed_mode(core) else None
        if row and row["state"] == "present":
            reply = self.fetch_item(discovery_config.account(row["target"]), domain="discovery")
            selected = discovery.handoff(row, reply)
            emit("discovery_keychain", state=reply["state"] if selected or reply["state"] != "ok" else "conflict")
            return selected
        return None

    @staticmethod
    def journal(ui, selected):
        path = ui / ("credential-operation-" + selected["account"] + ".json")
        return json.loads(path.read_bytes()) if path.exists() else None

    def owned_connection(self):
        runtime, host = self.runtime, self.host_process
        if not runtime or not runtime.active or not host or host.poll() is not None:
            raise ValueError("仅可管理本应用当前启动的连接")
        core = runtime.args.core_state
        status = asyncio.run(request(core, "status"))
        if status.get("host_pid") != host.pid or not status.get("core_pid"):
            raise ValueError("Host 归属已变化，请重新连接")
        return runtime, status

    def current_review(self):
        runtime, status = self.owned_connection()
        core = runtime.args.core_state
        selected = credentials.checked(self.saved)
        scope = {k:selected["target"][k] for k in ("owner_id","host_id")}
        service = asyncio.run(request(core, "service_status", **scope))
        if (service["revision"] != selected["revision"] or selected["core_generation"] != status["generation"]
                or service["state"] == "applying" or service["disk_changed"]
                or self.runtime is not runtime or not runtime.active):
            raise ValueError(credentials.STALE)
        return selected, runtime.generation, status

    def stop_owned(self, generation, status):
        self.stop.set()
        self.thread.join(35)
        if self.thread.is_alive() or self.host_process or self.runtime:
            raise ValueError("自有连接仍在退出，请稍后重新核对")
        receipt = json.loads((self.root/"connection-exit.json").read_bytes())
        if (receipt["owned_host_pid"] != status["host_pid"] or receipt["generation"] != generation
                or receipt["owned_host_exit"] != 0 or receipt["renderer_exit"] != 0):
            raise ValueError("自有连接退出未确认，请重新连接后核对")
        for name in ("host_pid", "core_pid", "dsh_pid"):
            if status.get(name):
                try:
                    os.kill(status[name], 0)
                except ProcessLookupError:
                    continue
                raise ValueError("自有执行链仍在运行")

    def manage(self, command):
        op = command["action"]
        if op == "credential_preview":
            self.preview = None
            selected, generation, _ = self.current_review()
            token = uuid4().hex
            self.preview = token, generation, selected
            emit("credential_preview", token=token, selected=selected)
        elif op == "credential_stop":
            selected, generation, status = self.current_review()
            if self.preview != (command["token"], generation, selected):
                raise ValueError(credentials.STALE)
            self.preview = None
            ui = Path(self.saved["ui"])
            save(ui, selected, "credential-draft.json")
            self.stop_owned(generation, status)
            with credentials.disconnected(self.saved["core"]):
                if credentials.checked(self.saved) != selected:
                    raise ValueError(credentials.STALE)
                save(ui, selected, "credential-selection.json")
                _, stamp = credentials.mutation_stamp(self.saved["core"], selected["account"], self.probe)
            token = uuid4().hex
            self.editor = token, selected, stamp
            emit("credential_edit", token=token, selected=selected, core=self.saved["core"])
        elif op == "credential_begin":
            if not self.editor or command.get("token") != self.editor[0]:
                raise ValueError(credentials.STALE)
            _, selected, expected_stamp = self.editor
            self.editor = None
            # Bootstrap already holds host.lock until the native mutation finishes.
            if (credentials.selection(self.saved) != selected or credentials.checked(self.saved) != selected or
                    command.get("operation") not in ("save", "remove")):
                raise ValueError(credentials.STALE)
            core = Path(self.saved["core"])
            name, stamp = credentials.mutation_stamp(core, selected["account"], self.probe)
            if stamp != expected_stamp:
                raise ValueError("凭据已被后续操作修改，请重新连接核对")
            journal = dict(id=uuid4().hex, previous=command["previous"], operation=command["operation"])
            save(Path(self.saved["ui"]), journal, "credential-operation-" + selected["account"] + ".json")
            save(core, {"id":journal["id"]}, name)
            emit("credential_commit", token=command["token"], account=selected["account"], **journal)

    def manage_discovery(self, command):
        op = command["action"]
        if op == "discovery_preview":
            self.discovery_preview = None
            service, token = None, None
            if self.runtime and self.runtime.active:
                core = self.runtime.args.core_state
                if self.saved["mode"] == "owned":
                    runtime, status = self.owned_connection()
                    service = status.get("memory_api_service")
                    if service:
                        token = uuid4().hex
                        self.discovery_preview = (token, runtime.generation, core, discovery_config.selection_snapshot(core))
                else:
                    status = asyncio.run(request(core, "status"))
                    service = status.get("memory_api_service")
                emit("discovery_preview", token=token, core=str(core), service=service,
                     external=self.saved["mode"] == "attach")
            else:
                emit("discovery_preview", token=None, core=None, service=None, external=False)
            return
        if op == "discovery_stop":
            runtime, status = self.owned_connection()
            core = runtime.args.core_state
            snapshot = discovery_config.selection_snapshot(core)
            if self.discovery_preview != (command.get("token"), runtime.generation, core, snapshot):
                raise ValueError(discovery.STALE)
            self.discovery_preview = None
            self.stop_owned(runtime.generation, status)
            with credentials.disconnected(core):
                if snapshot != discovery_config.selection_snapshot(core):
                    raise ValueError(discovery.STALE)
                self.discovery_editor = dict(token=uuid4().hex, core=core, scope=database_scope(core), snapshot=snapshot)
            emit("discovery_edit", token=self.discovery_editor["token"], core=str(core))
            return
        if op == "discovery_cancel":
            if not self.discovery_pending:
                self.discovery_preview = self.discovery_editor = None
            return
        editor = self.discovery_editor
        if not editor or command.get("token") != editor["token"] or self.runtime or self.host_process:
            raise ValueError(discovery.STALE)
        core = editor["core"]
        if (self.saved["mode"] != "owned" or self.saved["core"] != str(core)
                or database_scope(core) != editor["scope"]):
            raise ValueError(discovery.STALE)
        if op == "discovery_target":
            if self.discovery_pending or editor["snapshot"] != discovery_config.selection_snapshot(core):
                raise ValueError(discovery.STALE)
            editor.pop("review", None)
            try:
                choice = discovery.selected(core, command["provider"], command["model"])
            except (ValueError, KeyError, TypeError):
                emit("discovery_target_error", token=editor["token"], request=command["request"], message="请选择受支持的发现服务，并核对模型名称。")
                return
            review = uuid4().hex
            editor.update(choice=choice, review=review)
            emit("discovery_target", token=editor["token"], request=command["request"], review=review, selected=choice)
        elif op == "discovery_begin":
            # The native starter holds the same lock as Host until the commit reply.
            operation, previous = command.get("operation"), command.get("previous")
            if (self.discovery_pending or not editor.get("review") or editor["review"] != command.get("review")
                    or editor["snapshot"] != discovery_config.selection_snapshot(core)
                    or operation not in ("configure", "save", "remove")
                    or not (previous == "" or discovery_config.valid_id(previous))):
                raise ValueError(discovery.STALE)
            choice = editor["choice"]
            row = discovery.stage(core, choice, operation, previous, save)
            if operation == "configure":
                self.discovery_editor = None
                emit("discovery_done", token=editor["token"], phase=row["state"], result="ok", operation=operation)
            else:
                self.discovery_pending = (row, operation)
                emit("discovery_commit", token=editor["token"], account=choice["account"],
                     previous=previous, operation=operation, id=row["revision"])
        elif op == "discovery_finish":
            if not self.discovery_pending:
                raise ValueError(discovery.STALE)
            pending, operation = self.discovery_pending
            self.discovery_pending = self.discovery_editor = None
            row = discovery.finish(core, pending, operation, command.get("result"), save)
            emit("discovery_done", token=editor["token"], phase=row["state"],
                 result=command.get("result"), operation=operation)

    def launch(self, command):
        if self.thread and self.thread.is_alive():
            return
        self.preview = self.editor = None
        self.discovery_preview = self.discovery_editor = self.discovery_pending = None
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
            if self.build.get("art_pack"):
                args.art_pack = Path(self.build["art_pack"])
            args.idle_helper = CONTENTS / self.build["idle_helper"]["path"]
            args.bundled, args.stop_event = True, self.stop
            args.probe = self.build["renderer"]["mode"] == "instrumentation"
            stream = (self.root/"trace.jsonl").open("a") if args.probe else nullcontext(None)
            with stream as trace, (ui/"pet.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                save(self.root, data, "profile-backup.json")
                save(self.root, data)
                self.saved = data
                emit("saved", profile=data)
                if args.start_host:
                    args.host_credentials = self.load_credentials(data)
                    args.discovery_credential = self.load_discovery(core)
                with owned_host(args) as host_process:
                    select_social_profile(self.root, core, self.stop)
                    self.host_process = host_process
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
            self.runtime = self.host_process = None

    def serve(self):
        try:
            for line in sys.stdin:
                command = json.loads(line)
                op = command.get("action")
                if op == "launch":
                    self.launch(command)
                elif op == "loaded" and command.get("ticket") == self.load_ticket:
                    self.load_reply.put_nowait(command)
                elif op.startswith("discovery_"):
                    try:
                        self.manage_discovery(command)
                    except (OSError, ValueError, KeyError, TypeError, Rejected, ProtocolError, EOFError, sqlite3.Error, RecursionError) as exc:
                        self.discovery_pending = self.discovery_editor = None
                        emit("discovery_error", message=str(exc) if isinstance(exc, ValueError) else discovery.STALE)
                elif op.startswith("credential_"):
                    try:
                        self.manage(command)
                    except (OSError, ValueError, KeyError, Rejected, ProtocolError, EOFError, sqlite3.Error) as exc:
                        emit("credential_error", message=str(exc))
                elif op == "quit":
                    break
                elif self.runtime and op == "chat":
                    self.runtime.actions.append("local_chat")
                elif self.runtime and op == "probe" and self.runtime.args.probe:
                    self.runtime.actions.append(command["value"])
                del command, line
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

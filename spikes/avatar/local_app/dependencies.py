"""Identity of the three external runtimes used by this Mac installation."""
from gzip import decompress
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


LOCK_RESOURCE = "package-lock.json.gz"


PUBLIC_PACKAGES = ("@deepseek-ai/dsh-llm-deepseek", "@deepseek-ai/dsh-credentials-local",
                   "@deepseek-ai/dsh-session-persistence-jsonl", "@deepseek-ai/cordis")


def locked_public_runtime(dsh, lockfile):
    modules = dsh.parents[3]
    lock_bytes = decompress(lockfile.read_bytes())
    lock = json.loads(lock_bytes)["packages"]
    installed = json.loads((modules / ".package-lock.json").read_bytes())["packages"]
    for location, actual in installed.items():
        expected = lock.get(location, {})
        if any(actual.get(key) != expected.get(key) for key in ("version", "resolved", "integrity")):
            raise ValueError(f"运行时依赖与项目锁不一致：{location}")
    todo = [modules / name for name in PUBLIC_PACKAGES]
    closure = {}
    while todo:
        folder = todo.pop()
        relative = str(folder.relative_to(modules.parent))
        if relative in closure:
            continue
        if relative not in installed or not installed[relative].get("integrity") or folder.is_symlink():
            raise ValueError(f"运行时依赖没有锁定完整性：{relative}")
        package = json.loads((folder / "package.json").read_bytes())
        if package["version"] != lock[relative]["version"]:
            raise ValueError(f"运行时依赖版本与项目锁不一致：{relative}")
        files = sha256()
        for path in sorted(folder.rglob("*")):
            member = path.relative_to(folder)
            if "node_modules" in member.parts:
                continue
            if path.is_symlink():
                raise ValueError(f"运行时依赖含符号链接：{relative}/{member}")
            if path.is_file():
                files.update(str(member).encode() + b"\0" + bytes.fromhex(digest(path)))
        closure[relative] = {"version": package["version"], "integrity": lock[relative]["integrity"],
                             "license": package.get("license"), "files_sha256": files.hexdigest()}
        for name in (package.get("dependencies", {}) | package.get("optionalDependencies", {})):
            parents = [folder, *folder.parents]
            options = [parent / "node_modules" / name for parent in parents if parent.is_relative_to(modules.parent)]
            resolved = next((candidate for candidate in options if (candidate / "package.json").is_file()), None)
            if resolved is not None:
                todo.append(resolved)
            elif name not in package.get("optionalDependencies", {}):
                raise ValueError(f"运行时依赖缺失：{name}")
    return {"lock_sha256": sha256(lock_bytes).hexdigest(), "packages": closure}


def inspect(python, node, dsh, pinned, lockfile=None):
    for name, path in (("Python", python), ("Node", node), ("DSH", dsh)):
        if not path.is_absolute() or not path.is_file():
            raise ValueError(f"{name} 路径失效，请重新准备应用：{path}")
    env = {"PATH": "/usr/bin:/bin"}
    def version(path):
        try:
            return subprocess.check_output([path, "--version"], text=True, timeout=8, env=env,
                                           stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"无法读取运行时版本：{path}") from exc
    py, js = version(python), version(node)
    if not py.startswith("Python 3.12."):
        raise ValueError("请使用 Python 3.12 重新准备应用")
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", js)
    if not match or tuple(map(int, match.groups())) < (22, 12, 0):
        raise ValueError("请使用 Node.js 22.12 或更高版本重新准备应用")
    meta = dsh.parent.parent / "package.json"
    package = json.loads(meta.read_bytes())
    if (package.get("name"), package.get("version")) != ("@deepseek-ai/dsh", pinned):
        raise ValueError(f"请恢复项目锁定的 DSH {pinned}")
    if (dsh.parent.parent / package["bin"]["dsh"]).resolve() != dsh.resolve():
        raise ValueError("DSH 入口与包声明不一致")
    lib = dsh.parent.parent / "lib"
    closure = sha256()
    for member in sorted(lib.rglob("*")):
        if member.is_file():
            closure.update(str(member.relative_to(lib)).encode() + b"\0" + bytes.fromhex(digest(member)))
    result = {"python": {"path": str(python), "version": py, "required": "3.12.x"},
            "node": {"path": str(node), "version": js, "required": ">=22.12.0"},
            "dsh": {"path": str(dsh), "version": pinned, "required": pinned,
                    "entry_sha256": digest(dsh), "package_sha256": digest(meta), "lib_sha256": closure.hexdigest()}}
    if lockfile is not None:
        result["public_runtime"] = locked_public_runtime(dsh, lockfile)
    return result

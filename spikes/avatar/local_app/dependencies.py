"""Identity of the three external runtimes used by this Mac installation."""
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inspect(python, node, dsh, pinned):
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
    return {"python": {"path": str(python), "version": py, "required": "3.12.x"},
            "node": {"path": str(node), "version": js, "required": ">=22.12.0"},
            "dsh": {"path": str(dsh), "version": pinned, "required": pinned,
                    "entry_sha256": digest(dsh), "package_sha256": digest(meta), "lib_sha256": closure.hexdigest()}}

"""Build only. Fetch the locked text runtime, never copy a developer node_modules."""
import base64
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256, sha512
import json
from pathlib import Path
import re
import shutil
import tarfile
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NODE = "node-v24.14.0-darwin-arm64"
NODE_SHA = "a1a54f46a750d2523d628d924aab61758a51c9dad3e0238beb14141be9615dd3"
LOCK = json.loads((ROOT/"m0/runtime/package-lock.json").read_text())["packages"]
PACKAGES = (HERE/"packages.txt").read_text().splitlines()


def fetch(path, url, verify):
    if not path.exists():
        temp = path.with_suffix(".download")
        subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "3", "--max-time", "360",
                        "-o", temp, url], check=True)
        if not verify(temp.read_bytes()):
            raise ValueError("download integrity")
        temp.replace(path)
    if not verify(path.read_bytes()):
        raise ValueError(f"cache integrity: {path.name}")
    return path


def npm(cache, package):
    row = LOCK[package]
    if not row["resolved"].startswith("https://registry.npmjs.org/"):
        raise ValueError(package)
    return fetch(cache/(sha256(package.encode()).hexdigest()+".tgz"), row["resolved"],
                 lambda data: "sha512-"+base64.b64encode(sha512(data).digest()).decode() == row["integrity"])


def dependencies(cache):
    cache.mkdir(parents=True, exist_ok=True)
    node = fetch(cache/"node.tar.gz", f"https://nodejs.org/dist/v24.14.0/{NODE}.tar.gz",
                 lambda data: sha256(data).hexdigest() == NODE_SHA)
    with ThreadPoolExecutor(6) as pool:
        return node, dict(zip(PACKAGES, pool.map(lambda name: npm(cache, name), PACKAGES), strict=True))


def extract(archive, prefix, dest, include):
    with tarfile.open(archive) as tar:
        for member in tar:
            if not member.isfile():
                continue
            path = Path(member.name).relative_to(prefix)
            if ".." in path.parts or not include(path):
                continue
            out = dest/path
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(tar.extractfile(member).read())


def excluded(name):
    return re.search(r'(^|[._-])(tests?|testing|fixtures?|examples?|benchmarks?|__pycache__)([._-]|$)',
                     name.lower()) is not None


def install(runtime, python, cache):
    node, archives = dependencies(cache)
    extract(node, NODE, runtime, lambda p: str(p) in ("bin/node", "LICENSE"))
    (runtime/"bin/node").rename(runtime/"node")
    (runtime/"bin").rmdir()
    (runtime/"node").chmod(0o755)
    for package, archive in archives.items():
        def include(path):
            if any(excluded(part) for part in path.parts):
                return False
            if package == "node_modules/@deepseek-ai/dsh":
                return str(path) in ("lib/bin.js", "package.json", "LICENSE")
            return path.suffix in (".js", ".mjs", ".cjs", ".json", ".node", ".wasm") or path.name.upper().startswith("LICENSE")
        extract(archive, "package", runtime/package, include)

    lib = python.parent.parent/"lib"
    for source, expected in [
        (python, "71075bad123652e54e536b2b1de640a17b75f21ff4ed25fbdbf3562485975afb"),
        (lib/"libpython3.12.dylib", "10906ce05364cf1b1db289ffb91b253deb6aafa97ae4c770ef90395a79041307"),
    ]:
        path = runtime/"python"/source.parent.name/source.name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)
        path.chmod(0o755)
        if source.suffix == ".dylib":
            subprocess.run(["codesign", "--remove-signature", path], check=True)
            subprocess.run(["install_name_tool", "-id", "@rpath/libpython3.12.dylib", path], check=True)
        if sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("expected uv CPython 3.12.12 macOS arm64")
    std = lib/"python3.12"
    for src in std.rglob("*"):
        rel = src.relative_to(std)
        if (not src.is_file() or src.is_symlink() or any(excluded(x) for x in rel.parts)
                or rel.parts[0] in {"site-packages", "idlelib", "ensurepip", "tkinter", "turtledemo", "venv"}
                or src.suffix != ".py" and src.name != "LICENSE.txt"):
            continue
        dst = runtime/"python/lib/python3.12"/rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.name.startswith("_sysconfigdata"):
            dst.write_text(src.read_text().replace(str(python.parent.parent), "."))
        else:
            shutil.copyfile(src, dst)
    (runtime/"python/lib/python3.12/lib-dynload").mkdir(exist_ok=True)
    return {"node": NODE, "node_sha256": NODE_SHA, "python": "3.12.12",
            "packages": {name: {k: LOCK[name].get(k) for k in ("version", "integrity", "license")} for name in PACKAGES}}

"""Install the registered DeepSeek originals inside one launcher's private UI state."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
from uuid import uuid4
import zipfile

from assets import member
from pet.qiguang_sample import require
from sample_archive import BLOCK, members, transfer
from workshop import INDEX, INDEX_HASH

REGISTRY = json.loads(Path(__file__).with_name("deepseek_sources.json").read_bytes())
TOP = "AI角色素材精选_八模型_2026-11-24"
ROOT = "deepseek-originals"
LOCK = ".deepseek-install.lock"
FILES = {r["path"]: (r["size"], r["sha256"]) for r in REGISTRY["files"]}
FILES[INDEX] = (214711, INDEX_HASH)
RECORD = (json.dumps(dict(format="deepseek-originals/1", archive="eight-model-workshop-assets-2026-11-24.zip",
                          prefix=TOP, members=163, index=dict(path=INDEX, bytes=214711, sha256=INDEX_HASH),
                          **REGISTRY), ensure_ascii=False, indent=2) + "\n").encode()
MANIFEST = "install.json"
CONTENTS = {**FILES, MANIFEST: (len(RECORD), sha256(RECORD).hexdigest())}
DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


def registered(root):
    if os.path.lexists(root):
        return True
    try:
        lock = (root.parent / LOCK).lstat()
    except FileNotFoundError:
        return False
    # A cancelled first publisher can leave an empty coordination lock.
    # The durable byte is written only after the private tree exists.
    return stat.S_ISREG(lock.st_mode) and lock.st_size > 0


@contextmanager
def startup_source(state, fallback):
    root = state / ROOT
    if not registered(root):
        yield fallback
        return
    # An existing private tree is authoritative, including damaged installations.
    with os.fdopen(os.open(state / LOCK, os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600), "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        yield root


def valid(root, name):
    size, digest = CONTENTS[name]
    try:
        with member(root, name) as stream:
            data = stream.read(size + 1)
        return len(data) == size and sha256(data).hexdigest() == digest
    except (OSError, ValueError):
        return False


@contextmanager
def publication(state, checkpoint):
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(state / LOCK, flags, 0o600), "rb+") as lock:
        require(stat.S_ISREG(os.fstat(lock.fileno()).st_mode), "安装锁类型异常")
        while True:
            checkpoint()
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(.05)
        checkpoint()
        yield lock


def publish(root, name, data):
    # Hold each destination parent by descriptor through atomic replacement.
    fd = os.open(root, DIRECTORY)
    tmp = ".install-" + uuid4().hex
    try:
        parts = Path(name).parts
        for part in parts[:-1]:
            try:
                os.mkdir(part, mode=0o700, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        with os.fdopen(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd), "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, parts[-1], src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass
        os.close(fd)


def prepare(path, stage, update, checkpoint):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        st = os.fstat(stream.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_size == REGISTRY["archive_bytes"], "ZIP 类型或字节数与登记不符")
        digest = sha256()
        while block := stream.read(BLOCK):
            checkpoint()
            digest.update(block)
        update(zip_bytes=st.st_size, zip_sha256=digest.hexdigest())
        require(digest.hexdigest() == REGISTRY["archive_sha256"], "ZIP SHA-256 与登记不符")
        # Only the pinned archive can reach the central-directory parser.
        with zipfile.ZipFile(stream) as archive:
            files, _ = members(archive, max_members=163, max_item=4 << 20)
            require(len(files) == len(archive.infolist()) == 163 and
                    all(p.startswith(TOP + "/") for p in files), "八模型归档布局不符")
            update(stage="extract", entry=TOP + "/" + INDEX)
            total = 0
            selected_bytes = 0
            for full_name, info in files.items():
                name = full_name.removeprefix(TOP + "/")
                if name not in FILES:
                    total += transfer(archive, stream, info, None, checkpoint, total, max_item=4 << 20)
                    continue
                size, _ = FILES[name]
                checkpoint()
                require(info.file_size == size, "成员长度与登记不符")
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as out:
                    total += transfer(archive, stream, info, out, checkpoint, total)
                selected_bytes += size
                require(valid(stage, name), "原件摘要与登记不符")
                if name != INDEX:
                    # ImageIO must decode the complete image to produce a new PNG.
                    subprocess.run(["/usr/bin/sips", "-s", "format", "png", str(dest), "--out", str(stage / "decoded.png")],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=10)
            require(total == 50400123 and selected_bytes == 4596691, "安装清单字节数不符")
        (stage / MANIFEST).write_bytes(RECORD)
        checkpoint()


def install(state, path, update, checkpoint):
    root = state / ROOT
    with tempfile.TemporaryDirectory(prefix="deepseek-", dir="/tmp") as directory:
        stage = Path(directory)
        prepare(path, stage, update, checkpoint)
        update(stage="wait")
        with publication(state, checkpoint) as lock:
            root.mkdir(mode=0o700, exist_ok=True)
            if not os.fstat(lock.fileno()).st_size:
                lock.write(b"1")
                lock.flush()
                os.fsync(lock.fileno())
            changed = []
            for name in CONTENTS:
                checkpoint()
                if not valid(root, name):
                    update(stage="publish", target=name)
                    publish(root, name, (stage / name).read_bytes())
                    changed.append(name)
            update(stage="check")
            for name in CONTENTS:
                checkpoint()
                require(valid(root, name), "安装读回失败 · " + name)
            checkpoint()
            return dict(installed=changed, reused=len(CONTENTS)-len(changed), source_bytes=4596691)

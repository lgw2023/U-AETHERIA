"""Optional development companion. The real pet retains its lease and receipts."""
import asyncio
from hashlib import file_digest
import importlib.util
import json
import os
from pathlib import Path
import stat

from .avatar_signal import AvatarProjection
from .core import diagnostic


def load_config(path):
    """Pin the executable, adjacent shader and private package as a single build."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                or info.st_size > 8192):
            raise ValueError("private configuration required")
        data = json.load(stream)
    if set(data) != {"binary", "package", "sha256"}:
        raise ValueError("invalid configuration")
    binary, package = Path(data["binary"]), Path(data["package"])
    files = {"binary": binary, "shader": binary.with_name("Audit.metal"), "package": package}
    for key, source in files.items():
        info = source.lstat()
        if (not source.is_absolute() or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o022 or info.st_size > 96 * 1024 * 1024):
            raise ValueError("invalid preview file")
        with source.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != data["sha256"][key]:
                raise ValueError("preview changed")
    if not os.access(binary, os.X_OK):
        raise ValueError("missing executable")
    return binary, package


def adapter():
    # Use only the module in this checkout. Never add user paths to sys.path.
    path = Path(__file__).resolve().parents[1] / "spikes/avatar-studio/adapters/metal/metal_preview.py"
    spec = importlib.util.spec_from_file_location("metal_preview", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def binding(core):
    policy = core.proactive
    p = policy.presence
    # "available" is the invitation gate. Quick Chat may be open while it is false.
    if p and policy.monotonic() < p.lease_until:
        active, stamp, _ = policy.target(p.scope)
        if active and stamp == p.stamp:
            return p.scope, p.surface, stamp
    return None


async def supervise(core, path):
    try:
        files = await asyncio.to_thread(load_config, path)
        follow = adapter().follow
        while not (presence := binding(core)):
            await asyncio.sleep(.25)
        projection = AvatarProjection(core, presence[0], 1, companion_surface=presence[1])
        task = asyncio.create_task(follow(projection, *files))
        try:
            while binding(core) == presence:
                if (await asyncio.wait({task}, timeout=.25))[0]:
                    return task.result()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    except Exception:
        # Neither child output, private paths nor user data belong in Host diagnostics.
        diagnostic("metal_preview_unavailable")

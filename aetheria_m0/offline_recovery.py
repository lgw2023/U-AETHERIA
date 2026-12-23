"""Settle durable live-text evidence under exclusive locks on an offline profile."""
import argparse
import asyncio
from contextlib import ExitStack, closing
from dataclasses import replace
import fcntl
import json
import os
from pathlib import Path
import socket
import sqlite3
import stat
from types import SimpleNamespace

from .cognitive import ProviderRecipient
from .core import Core
from .host import SOCKET, secure_root
from .live import parse_route
from .store import Store, VERSION
from .text_authority import private_bytes
from .text_recovery import reconcile_formats
from .wire import ProtocolError


def lock_profile(stack, state):
    for name in ("host.lock", "core.lock"):
        fd = os.open(state / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ProtocolError("unsafe_profile_lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


async def recover(state, node, dsh):
    secure_root(state, create=False)
    with ExitStack() as stack:
        lock_profile(stack, state)
        socket_path = state / SOCKET
        if os.path.lexists(socket_path):
            info = socket_path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                raise ProtocolError("unsafe_host_socket")
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(0.25)
                try:
                    probe.connect(str(socket_path))
                except ConnectionRefusedError:
                    socket_path.unlink()
                else:
                    raise ProtocolError("retire_host_socket_first")
        database = state / "core.sqlite"
        info = database.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ProtocolError("unsafe_database")
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as reader:
            if reader.execute("PRAGMA user_version").fetchone()[0] != VERSION:
                raise ProtocolError("unsupported_version")
        try:
            route = parse_route(private_bytes(state / "live-route.json", 64 * 1024))
        except FileNotFoundError:
            route = None
        if route and route.state == "invalid_configuration":
            raise ProtocolError("invalid_route")
        with closing(Store(database)) as store:
            if store.db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ProtocolError("database_integrity")
            store.interrupted()
            recovered = []
            if route and route.state == "credential_missing" and route.public.get("reply_schema") == "natural_chat_v1":
                # Reconstruct the reviewed recipient from the pinned record only.
                # Verification still checks current grants and non-secret generation.
                config = SimpleNamespace(state=state, node=node, dsh=dsh, adapter="live")
                core = Core(config, store)
                core.live = config.live = replace(route, state="enabled")
                core.recipient = ProviderRecipient.from_live(core.live)
                core.offline_recovery = True
                recovered = await reconcile_formats(core, offline=True)
            return {"schema": VERSION, "owner_id": store.identity.owner_id, "operations": recovered,
                    "unknown": store.db.execute("SELECT count(*) FROM turns WHERE state='unknown'").fetchone()[0]}


def main(node, dsh):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = asyncio.run(recover(args.state.expanduser().absolute(), node, dsh))
    except (OSError, sqlite3.Error, ProtocolError, ValueError, KeyError) as error:
        parser.exit(1, f"Recovery unavailable ({error.__class__.__name__}): {error}\n")
    print(json.dumps(result, sort_keys=True))

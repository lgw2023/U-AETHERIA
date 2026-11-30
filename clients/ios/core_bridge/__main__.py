"""Run an owned IOS-04 bridge until SIGINT/SIGTERM; credentials stay in a 0600 file."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import stat
import threading

from .bridge import CoreBridge, ROOT


@contextmanager
def connection_record(path, configuration):
    """Remove only this session's same-inode ordinary connection file."""
    path = Path(path)
    descriptor = None
    identity = None
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(path, flags, 0o600)
        identity = os.fstat(descriptor)
        # Retain the original descriptor through cleanup so an unlinked inode
        # cannot be recycled for a replacement file while the bridge runs.
        with os.fdopen(os.dup(descriptor), "w") as stream:
            json.dump(configuration, stream, ensure_ascii=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        yield
    finally:
        try:
            if identity is not None:
                try:
                    current = path.lstat()
                    if (stat.S_ISREG(current.st_mode)
                            and (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino)):
                        path.unlink()
                except FileNotFoundError:
                    pass
        finally:
            if descriptor is not None:
                os.close(descriptor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--connection-file", required=True, type=Path)
    parser.add_argument("--drop-submit-response", action="store_true")
    args = parser.parse_args()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_args: stop.set())
    path = args.connection_file.expanduser().absolute()
    if path.resolve() == ROOT or ROOT in path.resolve().parents:
        parser.error("connection file must be outside the checkout")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists() or path.is_symlink():
        parser.error("connection file must not already exist")
    with CoreBridge(output_directory=args.output,
                    drop_submit_response=args.drop_submit_response) as bridge:
        with connection_record(path, bridge.launch_configuration()):
            print("IOS-04 synthetic Core bridge ready; connection file created.", flush=True)
            stop.wait()


if __name__ == "__main__":
    main()
